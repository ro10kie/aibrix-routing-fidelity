import gzip
import http.server
import subprocess
import threading

import pytest

from bench import capture_metrics as cm
from harness import scrapechange as sc


def vllm_body(running=0.0, waiting=0.0, finished=0.0) -> str:
    return ("# HELP vllm:num_requests_running Running.\n# TYPE vllm:num_requests_running gauge\n"
            f'vllm:num_requests_running{{model_name="m"}} {running}\n'
            "# HELP vllm:num_requests_waiting Waiting.\n# TYPE vllm:num_requests_waiting gauge\n"
            f'vllm:num_requests_waiting{{model_name="m"}} {waiting}\n'
            "# HELP vllm:request_success_total Count.\n# TYPE vllm:request_success_total counter\n"
            f'vllm:request_success_total{{finished_reason="stop"}} {finished}\n')


def rec(slot, text):
    return {"slot": slot, "start_s": slot * 0.05, "status": 200, "body": text,
            "headers": [["Content-Type", "text/plain; version=0.0.4; charset=utf-8"]]}


# --- the schedule ----------------------------------------------------------------------

def test_next_slot_on_time_waits_for_the_slot():
    assert cm.next_slot(now=10.01, t0=10.0, interval=0.05, prev=-1) == (0, [], 10.01)
    slot, missed, start = cm.next_slot(now=10.02, t0=10.0, interval=0.05, prev=0)
    assert (slot, missed, start) == (1, [], pytest.approx(10.05))


def test_next_slot_late_within_one_interval_starts_late():
    slot, missed, start = cm.next_slot(now=10.08, t0=10.0, interval=0.05, prev=0)
    assert (slot, missed, start) == (1, [], 10.08)


def test_next_slot_late_by_more_than_an_interval_misses_slots():
    # Slot 1 ran [0.05, 0.10) and slot 2 [0.10, 0.15); at 0.17 the scrape is slot 3.
    slot, missed, start = cm.next_slot(now=10.17, t0=10.0, interval=0.05, prev=0)
    assert (slot, missed, start) == (3, [1, 2], 10.17)


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_run_phase_records_every_slot_and_stops_at_the_last():
    clock = FakeClock()
    durations = iter([0.01, 0.12, 0.01, 0.01, 0.01, 0.01])  # the second scrape is slow

    def scrape():
        clock.t += next(durations)
        return {"status": 200}

    records = cm.run_phase(scrape, n_slots=5, interval=0.05, clock=clock, sleep=clock.sleep)
    assert [r["slot"] for r in records] == [0, 1, 2, 3, 4]
    # Slot 1's scrape ran 0.05..0.17, so slot 2 ([0.10, 0.15)) was missed; slot 3 started late.
    assert [r.get("missed", False) for r in records] == [False, False, True, False, False]
    assert records[3]["start_s"] == pytest.approx(0.17) and records[3]["late_ms"] == pytest.approx(20.0)
    assert records[4]["start_s"] == pytest.approx(0.20)


def test_run_phase_records_missed_slots_at_the_end_only_up_to_the_last():
    clock = FakeClock()

    def scrape():
        clock.t += 1.0  # far past every remaining slot
        return {"status": 200}

    records = cm.run_phase(scrape, n_slots=3, interval=0.05, clock=clock, sleep=clock.sleep)
    assert records[0]["slot"] == 0 and [r["slot"] for r in records[1:]] == [1, 2]
    assert all(r["missed"] for r in records[1:])


# --- one scrape ------------------------------------------------------------------------------

def test_decode_body_identity_gzip_and_refusals():
    assert cm.decode_body(b"a 1\n", None) == "a 1\n"
    assert cm.decode_body(b"a 1\n", "identity") == "a 1\n"
    assert cm.decode_body(gzip.compress("é 1\n".encode()), "gzip") == "é 1\n"
    with pytest.raises(SystemExit):
        cm.decode_body(b"x", "br")
    with pytest.raises(SystemExit):
        cm.decode_body(b"\xff\xfe", None)


class Handler(http.server.BaseHTTPRequestHandler):
    seen: list = []       # the headers of each request, in order, as (name, value)
    lines: list = []      # the request line of each request
    clients: set = set()  # the client address of each connection
    body = vllm_body().encode()
    compress = True
    close = False         # answer with Connection: close
    drop = False          # answer, then close the connection without saying so
    mute = False          # close the connection without answering
    ctype = "text/plain; version=0.0.4; charset=utf-8"
    protocol_version = "HTTP/1.1"  # keep-alive, as the engine

    def do_GET(self):
        Handler.seen.append(list(self.headers.items()))
        Handler.lines.append(self.requestline)
        Handler.clients.add(self.client_address)
        if self.mute or self.drop:
            # The server closes the connection after this request, as an
            # engine closes an idle keep-alive connection.
            self.close_connection = True
        if self.mute:
            return
        out = gzip.compress(self.body) if self.compress else self.body
        self.send_response(200)
        self.send_header("Content-Type", self.ctype)
        if self.compress:
            self.send_header("Content-Encoding", "gzip")
        if self.close:
            self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    Handler.seen, Handler.lines, Handler.clients = [], [], set()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def test_scrape_sends_the_gateway_headers_and_decodes_gzip(server):
    port = server.server_address[1]
    conn = cm.GatewayLikeConnection("127.0.0.1", port, timeout=5)
    try:
        first, second = cm.scrape(conn), cm.scrape(conn)
        sent = conn.last_request
    finally:
        conn.close()
    # What the engine received: Go's request line and headers, in Go's order,
    # and nothing else (no Accept, no Connection, no Content-Length).
    assert Handler.lines == ["GET /metrics HTTP/1.1"] * 2
    assert Handler.seen[0] == [("Host", f"127.0.0.1:{port}"), ("User-Agent", "Go-http-client/1.1"),
                               ("Accept-Encoding", "gzip")]  # not http.client's own "identity"
    assert Handler.seen[1] == Handler.seen[0]
    # The bytes as sent. A go1.22.6 client sending fetchMetricsFromURL's request
    # wrote the same bytes (compared once by hand, not part of this suite).
    assert sent == (f"GET /metrics HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                    "User-Agent: Go-http-client/1.1\r\nAccept-Encoding: gzip\r\n\r\n").encode()
    # One connection, kept alive.
    assert conn.connections_opened == 1 and len(Handler.clients) == 1
    assert first["new_connection"] and not second["new_connection"]
    assert first["body"] == vllm_body() and first["status"] == 200
    assert first["wire_bytes"] == len(gzip.compress(vllm_body().encode()))
    assert sc.header(first, "content-encoding") == "gzip"
    assert second["body_sha256"] == first["body_sha256"]


def test_scrape_marks_a_new_connection_when_the_engine_closed_the_last(server, monkeypatch):
    monkeypatch.setattr(Handler, "close", True)
    conn = cm.GatewayLikeConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        records = [cm.scrape(conn) for _ in range(3)]
    finally:
        conn.close()
    # After an answer with Connection: close, http.client opens a new
    # connection by itself; nothing is retried.
    assert [r["new_connection"] for r in records] == [True, True, True]
    assert [r["retried"] for r in records] == [False, False, False]
    assert conn.connections_opened == 3 and len(Handler.clients) == 3


def test_scrape_after_close_opens_a_new_connection(server):
    # What main does after the idle phase.
    conn = cm.GatewayLikeConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        first = cm.scrape(conn)
        conn.close()
        second = cm.scrape(conn)
    finally:
        conn.close()
    assert first["new_connection"] and second["new_connection"] and not second["retried"]
    assert conn.connections_opened == 2


def test_scrape_retries_once_when_the_engine_closed_a_reused_connection(server, monkeypatch):
    # The engine answers, then closes the connection without Connection: close,
    # so http.client still holds it open and sends the next request into it.
    monkeypatch.setattr(Handler, "drop", True)
    conn = cm.GatewayLikeConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        records = [cm.scrape(conn) for _ in range(3)]
    finally:
        conn.close()
    # The first scrape opens the connection; each later one meets the closed
    # connection, is sent once more on a new one, and is marked and counted.
    assert [r["retried"] for r in records] == [False, True, True]
    assert [r["new_connection"] for r in records] == [True, True, True]
    assert conn.connections_opened == 3 and all(r["body"] == vllm_body() for r in records)
    assert cm.phase_meta([{**r, "slot": i, "start_s": i * 0.05} for i, r in enumerate(records)],
                         "2026-12-10T00:00:00+00:00")["retries"] == 2


def test_scrape_does_not_retry_a_new_connection_or_a_second_try(server, monkeypatch):
    # A new connection that the engine closes without answering stops the scrape.
    monkeypatch.setattr(Handler, "mute", True)
    conn = cm.GatewayLikeConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        with pytest.raises(cm.CLOSED_BY_ENGINE):
            cm.scrape(conn)
        assert conn.connections_opened == 1
    finally:
        conn.close()
    # On a reused connection: one retry on a new connection, and when that
    # fails too, the scrape stops.
    monkeypatch.setattr(Handler, "mute", False)
    conn = cm.GatewayLikeConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        cm.scrape(conn)
        monkeypatch.setattr(Handler, "mute", True)
        with pytest.raises(cm.CLOSED_BY_ENGINE):
            cm.scrape(conn)
        assert conn.connections_opened == 2
    finally:
        conn.close()


def test_scrape_serves_an_uncompressed_answer(server, monkeypatch):
    monkeypatch.setattr(Handler, "compress", False)
    conn = cm.GatewayLikeConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        record = cm.scrape(conn)
    finally:
        conn.close()
    assert record["body"] == vllm_body() and sc.header(record, "content-encoding") is None
    assert Handler.seen[0][2] == ("Accept-Encoding", "gzip")  # asked for gzip all the same


GATEWAY = (b"GET /metrics HTTP/1.1\r\nHost: 127.0.0.1:8000\r\n"
           b"User-Agent: Go-http-client/1.1\r\nAccept-Encoding: gzip\r\n\r\n")


def test_parse_request_reads_the_line_the_headers_in_order_and_the_body():
    r = cm.parse_request(GATEWAY)
    assert r == {"method": "GET", "path": "/metrics", "version": "HTTP/1.1",
                 "headers": [["Host", "127.0.0.1:8000"], ["User-Agent", "Go-http-client/1.1"],
                             ["Accept-Encoding", "gzip"]],
                 "body_bytes": 0}
    cm.check_request(r)
    with pytest.raises(SystemExit, match="no end of headers"):
        cm.parse_request(b"GET /metrics HTTP/1.1\r\nHost: x\r\n")


@pytest.mark.parametrize("raw, why", [
    (GATEWAY.replace(b"GET ", b"POST "), "request line"),
    (GATEWAY.replace(b"/metrics", b"/prometheus/metrics"), "request line"),
    (GATEWAY.replace(b"HTTP/1.1", b"HTTP/1.0"), "request line"),
    (GATEWAY.replace(b"gzip", b"identity"), "Accept-Encoding"),
    (GATEWAY.replace(b"Go-http-client/1.1", b"Python-urllib/3.12"), "User-Agent"),
    (GATEWAY.replace(b"\r\n\r\n", b"\r\nAccept: */*\r\n\r\n"), "headers"),
    (GATEWAY.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n"), "headers"),
    (b"GET /metrics HTTP/1.1\r\nUser-Agent: Go-http-client/1.1\r\nHost: 127.0.0.1:8000\r\n"
     b"Accept-Encoding: gzip\r\n\r\n", "headers"),  # Go's order: Host first
    (GATEWAY + b"x", "body"),
])
def test_check_request_refuses_what_the_gateway_does_not_send(raw, why):
    with pytest.raises(SystemExit, match=why):
        cm.check_request(cm.parse_request(raw))


def test_request_meta_records_the_request_beside_the_gateway_s():
    m = cm.request_meta(cm.parse_request(GATEWAY))
    assert m["headers"][0] == ["Host", "127.0.0.1:8000"] and m["body_bytes"] == 0
    assert "fetchMetricsFromURL at 20865462" in m["gateway"] and "Accept-Encoding: gzip" in m["gateway"]
    assert cm.privacy_hits({}, {"request": m}) == []


def test_scrape_refuses_another_content_type(server, monkeypatch):
    monkeypatch.setattr(Handler, "ctype", "application/openmetrics-text")
    conn = cm.GatewayLikeConnection("127.0.0.1", server.server_address[1], timeout=5)
    try:
        with pytest.raises(SystemExit):
            cm.scrape(conn)
    finally:
        conn.close()


def test_busy_reads_running_and_waiting():
    assert not cm.busy(vllm_body())
    assert cm.busy(vllm_body(running=1.0))
    assert cm.busy(vllm_body(waiting=2.0))
    with pytest.raises(SystemExit):
        cm.busy("vllm:num_requests_running 0.0\n")


# --- records and checks ----------------------------------------------------------------------

def test_write_and_read_phase_keep_bodies_byte_for_byte(tmp_path):
    bodies = ['a{model="é ü"} 1\n', "no final newline 1", "carriage\r\nreturn 1\n", "sep arator 1\n"]
    records = [rec(i, b) for i, b in enumerate(bodies)] + [{"slot": 4, "missed": True}]
    sc.write_phase(tmp_path / "p.jsonl.xz", records)
    back = sc.read_phase(tmp_path / "p.jsonl.xz")
    assert back == records
    assert [r["body"].encode() for r in back[:4]] == [b.encode() for b in bodies]


def test_identity_and_same_engine():
    pod = {"metadata": {"uid": "u1"},
           "status": {"containerStatuses": [
               {"name": "sidecar", "containerID": "c0", "restartCount": 0},
               {"name": "vllm", "containerID": "c1", "restartCount": 0, "image": "img", "imageID": "id",
                "state": {"running": {"startedAt": "2026-12-01T00:00:00Z"}}}]}}
    a = cm.identity(pod)
    assert a == {"uid": "u1", "container_id": "c1", "restart_count": 0, "image": "img", "image_id": "id",
                 "started_at": "2026-12-01T00:00:00Z"}
    assert cm.same_engine(a, dict(a))
    assert not cm.same_engine(a, {**a, "restart_count": 1})
    assert not cm.same_engine(a, {**a, "container_id": "c2"})


def test_decreases_flags_a_fall_and_a_missing_value():
    assert cm.decreases([1.0, 1.0, 2.0]) == []
    assert cm.decreases([3.0, 1.0, 2.0]) == [1]
    assert cm.decreases([1.0, None, 2.0]) == [1, 2]


def test_check_phases_passes_and_stops():
    idle = [rec(i, vllm_body(finished=7.0)) for i in range(3)]
    load = [rec(i, vllm_body(running=1.0, finished=7.0 + i)) for i in range(3)]
    cm.check_phases(idle, load)
    with pytest.raises(SystemExit, match="idle: the engine finished"):
        cm.check_phases(idle[:2] + [rec(2, vllm_body(finished=8.0))], load)
    with pytest.raises(SystemExit, match="ran or queued"):
        cm.check_phases(idle[:2] + [rec(2, vllm_body(waiting=1.0, finished=7.0))], load)
    with pytest.raises(SystemExit, match="no request finished"):
        cm.check_phases(idle, [rec(i, vllm_body(running=1.0, finished=7.0)) for i in range(3)])
    with pytest.raises(SystemExit, match="missing or fell"):
        cm.check_phases(idle, load[:2] + [rec(2, vllm_body(finished=1.0))])


def test_phase_meta_counts():
    records = [{**rec(0, vllm_body(finished=1.0)), "new_connection": True, "retried": True},
               {"slot": 1, "missed": True},
               {**rec(2, vllm_body(finished=4.0)), "new_connection": False, "retried": False}]
    m = cm.phase_meta(records, "2026-12-10T00:00:00+00:00")
    assert (m["scrapes"], m["missed_slots"], m["new_connections"], m["retries"]) == (2, 1, 1, 1)
    assert m["content_encodings"] == {"none": 2}
    assert m["finished_requests"]["difference"] == 3.0
    assert m["finished_requests"]["window_s"] == pytest.approx(0.1)


def test_privacy_hits_in_bodies_headers_and_meta():
    clean = {"idle": [rec(0, vllm_body())], "load": [rec(0, vllm_body()), {"slot": 1, "missed": True}]}
    assert cm.privacy_hits(clean, {"pod": "default/vllm-0"}) == []
    dirty = {"idle": [rec(0, vllm_body() + 'x{path="/home/u/m"} 1\n')], "load": []}
    assert cm.privacy_hits(dirty, {}) == ["idle slot 0: /home/"]
    header = {"idle": [{**rec(0, vllm_body()), "headers": [["X-Dir", "/var/folders/a"]]}], "load": []}
    assert cm.privacy_hits(header, {}) == ["idle slot 0: /var/folders/"]
    assert cm.privacy_hits(clean, {"note": "/tmp/x"}) == ["capture.json: /tmp/"]


# --- the replay and main's guards ---------------------------------------------------------------

def test_replay_warms_on_the_first_reply_and_stops_on_a_failure(monkeypatch):
    calls = []

    def fake_send(port, model, messages, max_tokens):
        calls.append(messages)
        return {"status": 200 if len(calls) < 3 else 500, "reply": "ok"}

    monkeypatch.setattr(cm, "send_chat", fake_send)
    stop, warm, log = threading.Event(), threading.Event(), []
    settings = {"sessions": 2, "prefixes": 1, "turns": 2, "facts": 2, "max_tokens": 4, "seed": 0}
    cm.replay(1, "m", settings, "salt", stop, warm, log)
    assert warm.is_set()
    assert [r["status"] for r in log] == [200, 200, 500]


def test_replay_runs_rounds_until_stopped(monkeypatch):
    stop = threading.Event()
    calls = []

    def fake_send(port, model, messages, max_tokens):
        calls.append(messages[0]["content"])
        if len(calls) == 5:  # into the second round of 4 requests
            stop.set()
        return {"status": 200, "reply": "ok"}

    monkeypatch.setattr(cm, "send_chat", fake_send)
    settings = {"sessions": 2, "prefixes": 1, "turns": 2, "facts": 2, "max_tokens": 4, "seed": 0}
    cm.replay(1, "m", settings, "salt", stop, threading.Event(), [])
    assert len(calls) == 5
    # Each round gets a new salt, so its prefix is new to the engine.
    assert calls[0] != calls[4]


@pytest.mark.parametrize("out", ["/abs/dir", "../outside"])
def test_main_refuses_an_out_outside_the_repository(out):
    with pytest.raises(SystemExit, match="relative path"):
        cm.main(["--context", "none", "--settle-load", "3.0", "--out", out])


def test_main_refuses_an_existing_out_and_a_partial_interval(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "there").mkdir()
    with pytest.raises(SystemExit, match="exists"):
        cm.main(["--context", "none", "--settle-load", "3.0", "--out", "there"])
    with pytest.raises(SystemExit, match="whole number"):
        cm.main(["--context", "none", "--settle-load", "3.0", "--out", "new", "--interval-ms", "70"])


# --- the host: settle wait and host record (stand-ins for docker, ps, sysctl, kubectl, time) ------

PS_MAC = (" %CPU COMM\n"
          " 85.0 com.docker.virtualization\n"
          " 20.5 WindowServer\n"
          "  9.4 /usr/local/bin/python3.12\n"
          "  7.4 Google Chrome Helper (Renderer)\n"
          "  5.8 fseventsd\n"
          "  2.9 mds\n")


class Host:
    """A stand-in for the commands the host record runs. `cpu` is the node's
    CPU per docker call, in order (the last value repeats); a value that is
    an exception is raised instead. `load` is the 1-minute load per sysctl
    call, in the same way."""

    def __init__(self, cpu=(85.0,), load=(3.0,), ps=PS_MAC):
        self.cpu, self.load, self.ps = list(cpu), list(load), ps
        self.calls = []

    @staticmethod
    def _next(values):
        v = values.pop(0) if len(values) > 1 else values[0]
        if isinstance(v, Exception):
            raise v
        return v

    def run(self, args, timeout=30):
        self.calls.append(args)
        if args[0] == "docker":
            assert args[:3] == ["docker", "stats", "--no-stream"] and args[-1] == "aibrix-rf-control-plane"
            return f"{self._next(self.cpu)}% 8.01GiB / 9.70GiB\n"
        if args[0] == "sysctl":
            assert args == ["sysctl", "-n", "vm.loadavg"]
            return f"{{ {self._next(self.load)} 2.80 3.10 }}\n"
        if args[0] == "ps":
            if isinstance(self.ps, Exception):
                raise self.ps
            return self.ps
        raise AssertionError(f"unexpected command {args}")


def pods(*ready, deleting=()):
    """`kubectl get pods -o json` with one pod per entry of `ready`."""
    items = []
    for i, r in enumerate(ready):
        meta = {"name": f"vllm-{i}", **({"deletionTimestamp": "x"} if i in deleting else {})}
        items.append({"metadata": meta,
                      "status": {"conditions": [{"type": "Ready", "status": "True" if r else "False"}]}})
    return {"items": items}


BOUNDS = {**cm.SETTLE_DEFAULTS, "load1": 5.0}  # the tests' load bound; the real one is given at the run
NODE = "aibrix-rf-control-plane"


def settle(monkeypatch, host, get_pods=lambda: pods(True, True), bounds=BOUNDS):
    monkeypatch.setattr(cm, "run_cmd", host.run)
    clock = FakeClock()
    return cm.settle_wait(get_pods, NODE, bounds, platform="darwin", clock=clock, sleep=clock.sleep)


def test_settle_defaults_are_the_task_s_bounds():
    # No load bound: it is set at the start of the quiet session (E4).
    assert cm.SETTLE_DEFAULTS == {"max_s": 600, "node_cpu_pct": 120.0, "samples": 5, "interval_s": 15}


def test_settle_at_once_takes_five_samples_fifteen_seconds_apart(monkeypatch):
    s = settle(monkeypatch, Host(cpu=(85.0,), load=(3.0,)))
    assert s["settled"] is True and s["waited_s"] == 60.0
    assert [x["t"] for x in s["samples"]] == [0.0, 15.0, 30.0, 45.0, 60.0]
    assert s["samples"][0] == {"t": 0.0, "node_cpu_pct": 85.0, "node_mem": "8.01GiB / 9.70GiB", "load1": 3.0,
                               "load5": 2.8, "load15": 3.1, "ready": True, "pods_ready": [2, 2]}
    assert s["bounds"] == {**BOUNDS, "node": NODE}


def test_settle_after_some_samples(monkeypatch):
    # The node's start-up peak: 385 % and 300 %, then 72-98 % (2026-12-09).
    # The last 5 samples are all <= 120 % from sample 6 (t = 90 s) on, but
    # the 1-minute load is 6.0 there, and one pod is not Ready until sample 3.
    cpu = (385.0, 300.0, 90.0, 72.0, 98.0, 85.0, 88.0, 80.0)
    load = (7.0, 7.0, 6.5, 6.0, 6.0, 6.0, 6.0, 4.9)
    ready = iter([pods(True, False)] * 3 + [pods(True, True)] * 10)
    s = settle(monkeypatch, Host(cpu=cpu, load=load), get_pods=lambda: next(ready))
    assert s["settled"] is True and s["waited_s"] == 105.0 and len(s["samples"]) == 8
    assert [x["ready"] for x in s["samples"][:4]] == [False, False, False, True]
    assert s["samples"][0]["pods_ready"] == [1, 2]


def test_settle_needs_every_pod_ready_and_not_being_deleted():
    assert cm.all_ready(pods(True, True)) == (2, 2)
    assert cm.all_ready(pods(True, True, deleting=(1,))) == (1, 2)
    assert cm.all_ready({"items": []}) == (0, 0)
    sample = {"node_cpu_pct": 80.0, "load1": 3.0, "ready": True}
    assert cm.is_settled([sample] * 5, BOUNDS)
    assert not cm.is_settled([sample] * 4, BOUNDS)  # fewer samples than the window
    assert not cm.is_settled([sample] * 4 + [{**sample, "ready": False}], BOUNDS)
    assert not cm.is_settled([sample] * 4 + [{**sample, "load1": 5.01}], BOUNDS)
    assert cm.is_settled([sample] * 4 + [{**sample, "load1": 5.0, "node_cpu_pct": 120.0}], BOUNDS)
    # A high CPU sample inside the window, or a missing one, is not settled.
    assert not cm.is_settled([{**sample, "node_cpu_pct": 121.0}] + [sample] * 4, BOUNDS)
    assert not cm.is_settled([{**sample, "node_cpu_pct": None}] + [sample] * 4, BOUNDS)
    assert cm.is_settled([{**sample, "node_cpu_pct": 121.0}] + [sample] * 5, BOUNDS)


def test_settle_never_within_the_max_goes_on_with_settled_false(monkeypatch):
    s = settle(monkeypatch, Host(cpu=(150.0,)))
    # Samples at 0, 15, ..., 600 s; the next would fall after the 600 s max.
    assert s["settled"] is False and s["waited_s"] == 600.0 and len(s["samples"]) == 41
    s = settle(monkeypatch, Host(cpu=(85.0,)), bounds={**BOUNDS, "max_s": 50})
    assert s["settled"] is False and s["waited_s"] == 45.0 and len(s["samples"]) == 4


def test_settle_slow_calls_do_not_stretch_the_wait(monkeypatch):
    # Each kubectl call takes 100 s, so samples fall at 0, 100, 200, ... s
    # (each starts at once, the previous one having run past its due time).
    # The sample at 600 s is still within the maximum; it ends at 700 s, past
    # it, so the wait stops there: at most the maximum plus one sample.
    clock = FakeClock()

    def slow_pods():
        clock.sleep(100)
        return pods(True, True)

    monkeypatch.setattr(cm, "run_cmd", Host(cpu=(150.0,)).run)
    s = cm.settle_wait(slow_pods, NODE, BOUNDS, platform="darwin", clock=clock, sleep=clock.sleep)
    assert s["settled"] is False
    assert [x["t"] for x in s["samples"]] == [0.0, 100.0, 200.0, 300.0, 400.0, 500.0, 600.0]
    assert s["waited_s"] == 700.0


def test_settle_records_a_failing_kubectl_call_as_not_ready(monkeypatch):
    def broken():
        raise subprocess.CalledProcessError(1, ["kubectl"], stderr="The connection was refused\n")

    s = settle(monkeypatch, Host(), get_pods=broken, bounds={**BOUNDS, "max_s": 15})
    assert s["settled"] is False and len(s["samples"]) == 2
    assert s["samples"][0]["ready"] is False
    assert s["samples"][0]["errors"] == {"pods": "kubectl get pods failed: CalledProcessError: "
                                                 "The connection was refused"}


def test_a_failing_docker_call_is_recorded_not_a_stop(monkeypatch):
    gone = subprocess.CalledProcessError(1, ["docker"], stderr="Error response from daemon: No such container\n")
    host = Host(cpu=(gone, FileNotFoundError(2, "No such file or directory: 'docker'"), 85.0))
    s = settle(monkeypatch, host, bounds={**BOUNDS, "max_s": 15})
    first, second = s["samples"]
    assert first["node_cpu_pct"] is None and first["node_mem"] is None and first["load1"] == 3.0
    assert first["errors"] == {"node": "docker stats failed: CalledProcessError: "
                                       "Error response from daemon: No such container"}
    assert second["errors"]["node"].startswith("docker stats failed: FileNotFoundError")
    assert s["settled"] is False
    # The same in a host record: the load and the processes are still there.
    monkeypatch.setattr(cm, "run_cmd", Host(cpu=(gone,)).run)
    r = cm.host_record(NODE, platform="darwin")
    assert r["node_cpu_pct"] is None and r["load1"] == 3.0 and len(r["top_processes"]) == 5
    assert set(r["errors"]) == {"node"}
    # A failing ps call too.
    monkeypatch.setattr(cm, "run_cmd", Host(ps=subprocess.TimeoutExpired(["ps"], 30)).run)
    r = cm.host_record(NODE, platform="darwin")
    assert r["top_processes"] is None and r["errors"] == {"processes": "ps failed: TimeoutExpired"}


def test_host_record_keeps_the_five_busiest_by_base_name(monkeypatch):
    host = Host()
    monkeypatch.setattr(cm, "run_cmd", host.run)
    r = cm.host_record(NODE, platform="darwin",
                       now=lambda: cm.datetime(2026, 12, 9, 21, 0, 5, 123, tzinfo=cm.timezone.utc))
    assert r == {"utc": "2026-12-09T21:00:05+00:00", "node_cpu_pct": 85.0, "node_mem": "8.01GiB / 9.70GiB",
                 "load1": 3.0, "load5": 2.8, "load15": 3.1,
                 "top_processes": [{"name": "com.docker.virtualization", "cpu_pct": 85.0},
                                   {"name": "WindowServer", "cpu_pct": 20.5},
                                   {"name": "python3.12", "cpu_pct": 9.4},
                                   {"name": "Google Chrome Helper (Renderer)", "cpu_pct": 7.4},
                                   {"name": "fseventsd", "cpu_pct": 5.8}]}
    assert ["ps", "-Aceo", "pcpu,comm", "-r"] in host.calls


def test_process_names_with_a_path_are_reduced_to_the_base_name():
    assert cm.process_name("/usr/local/bin/python3.12") == "python3.12"
    assert cm.process_name("/Users/someone/.local/bin/tool ") == "tool"
    assert cm.process_name("Google Chrome Helper (GPU)") == "Google Chrome Helper (GPU)"


def test_linux_reads_proc_loadavg_and_sorted_ps(monkeypatch):
    calls = []

    def run(args, timeout=30):
        calls.append(args)
        if args[0] == "ps":
            return "%CPU COMMAND\n 99.0 /opt/vllm/bin/python\n 1.0 kworker/0:1-events\n"
        return "12.50% 1.2GiB / 4GiB\n"

    monkeypatch.setattr(cm, "run_cmd", run)
    monkeypatch.setattr(cm, "read_proc_loadavg", lambda: "0.50 0.40 0.30 1/200 1234\n")
    r = cm.host_record(NODE, platform="linux")
    assert (r["load1"], r["load5"], r["load15"]) == (0.5, 0.4, 0.3)
    assert r["top_processes"] == [{"name": "python", "cpu_pct": 99.0}, {"name": "0:1-events", "cpu_pct": 1.0}]
    assert ["ps", "-eo", "pcpu,comm", "--sort=-pcpu"] in calls and not any(c[0] == "sysctl" for c in calls)


def test_the_host_record_passes_the_privacy_check(monkeypatch):
    monkeypatch.setattr(sc.getpass, "getuser", lambda: "alice9")
    monkeypatch.setattr(sc.socket, "gethostname", lambda: "box-host.local")
    ps = " %CPU COMM\n 50.0 /Users/alice9/bin/agent\n 40.0 alice9-sync\n 30.0 box-host-helper\n 1.0 mds\n"
    host = Host(cpu=(subprocess.CalledProcessError(1, ["docker"], stderr="cannot read /Users/alice9/.docker\n"),),
                ps=ps)
    monkeypatch.setattr(cm, "run_cmd", host.run)
    r = cm.host_record(NODE, platform="darwin")
    # The path is cut to the base name; names holding the user or host name
    # are withheld; so is an error message with a path in it.
    assert [p["name"] for p in r["top_processes"]] == ["agent", "(withheld by the privacy check)",
                                                       "(withheld by the privacy check)", "mds"]
    assert r["errors"]["node"] == "docker stats failed: CalledProcessError (message withheld by the privacy check)"
    meta = {"settle": settle(monkeypatch, host, bounds={**BOUNDS, "max_s": 0}),
            "phases": {"idle": {"host": {"start": r, "end": r}}}}
    assert cm.privacy_hits({}, meta) == []
    # The check in main still runs over the whole of capture.json, host included.
    assert cm.privacy_hits({}, {"phases": {"idle": {"host": {"start": {"note": "alice9"}}}}}) == \
        ["capture.json: the user name"]


def test_main_refuses_bad_settle_flags_before_touching_the_cluster(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="settle"):
        cm.main(["--context", "none", "--settle-load", "3.0", "--out", "new", "--settle-samples", "0"])


def test_main_requires_the_load_bound(tmp_path, monkeypatch):
    # Amendment E4: the load bound is set at the start of the quiet session,
    # so the capture does not run without one.
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        cm.main(["--context", "none", "--out", "new"])
