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


# A macOS `ps -Aceo pid,ppid,pcpu,comm` stand-in. Docker's processes: the VM
# (85.0) and Docker Desktop's VM helper (1.5), so 86.5 in 2 processes. All
# others sum to 0.0 + 0.5 + 20.5 + 9.4 + 12.0 + 5.8 + 0.3 = 48.5, and two of
# them are above 10 %: WindowServer and the browser helper.
PS_MAC = ("  PID  PPID  %CPU COMM\n"
          "    1     0   0.0 launchd\n"
          "  500     1  85.0 com.apple.Virtualization.VirtualMachine\n"
          "  501   600   1.5 com.docker.virtualization\n"
          "  600     1   0.5 com.docker.backend\n"
          "  700     1  20.5 WindowServer\n"
          "  710     1   9.4 python3.12\n"
          "  720     1  12.0 Google Chrome Helper (Renderer)\n"
          "  730     1   5.8 fseventsd\n"
          "  740     1   0.3 Docker Desktop\n")
MAC_FIGURES = {"docker_cpu_pct": 86.5, "docker_processes": 2, "vm_processes": 1, "outside_cpu_pct": 48.5,
               "outside_over_10": 2}
MAC_NAMES = ["launchd", "com.apple.Virtualization.VirtualMachine", "com.docker.virtualization",
             "com.docker.backend", "WindowServer", "python3.12", "Google Chrome Helper (Renderer)", "fseventsd",
             "Docker Desktop"]

# A Linux `ps -eo pid,ppid,pcpu,comm` stand-in. Docker's processes: dockerd,
# containerd, the node container's shim (its name cut to 15 characters), and
# everything below dockerd or the shim: docker-proxy, and the kind node's
# init, kubelet and engine. 2.0 + 1.0 + 0.5 + 1.0 + 60.0 + 150.0 + 0.2 = 214.7
# in 7 processes. The others: 0.1 + 0.0 + 0.0 + 30.0 + 12.5 = 42.6, two above
# 10 %.
PS_LINUX = ("    PID    PPID %CPU COMMAND\n"
            "      1       0  0.1 systemd\n"
            "      2       0  0.0 kthreadd\n"
            "     20       2  0.0 kworker/0:1-events\n"
            "    300       1  2.0 dockerd\n"
            "    310       1  1.0 containerd\n"
            "    400       1  0.5 containerd-shim\n"
            "    410     400  1.0 systemd\n"
            "    420     410 60.0 kubelet\n"
            "    430     410 150.0 python3\n"
            "    500       1 30.0 python3\n"
            "    510       1 12.5 Web Content\n"
            "    600     300  0.2 docker-proxy\n")
# No VM on Linux: vm_processes is None.
LINUX_FIGURES = {"docker_cpu_pct": 214.7, "docker_processes": 7, "vm_processes": None, "outside_cpu_pct": 42.6,
                 "outside_over_10": 2}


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
            assert args == ["ps", "-Aceo", "pid,ppid,pcpu,comm"]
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


def settle(monkeypatch, host, get_pods=lambda: pods(True, True), bounds=BOUNDS, log=None):
    monkeypatch.setattr(cm, "run_cmd", host.run)
    clock = FakeClock()
    return cm.settle_wait(get_pods, NODE, bounds, platform="darwin", clock=clock, sleep=clock.sleep, log=log)


def test_settle_defaults_are_the_task_s_bounds():
    # No load bound: it is set at the start of the quiet session (E4).
    assert cm.SETTLE_DEFAULTS == {"max_s": 600, "node_cpu_pct": 120.0, "samples": 5, "interval_s": 15}


def test_settle_at_once_takes_five_samples_fifteen_seconds_apart(monkeypatch):
    s = settle(monkeypatch, Host(cpu=(85.0,), load=(3.0,)))
    assert s["settled"] is True and s["waited_s"] == 60.0
    assert [x["t"] for x in s["samples"]] == [0.0, 15.0, 30.0, 45.0, 60.0]
    # Each settle sample holds the process figures too.
    assert s["samples"][0] == {"t": 0.0, "node_cpu_pct": 85.0, "node_mem": "8.01GiB / 9.70GiB", "load1": 3.0,
                               "load5": 2.8, "load15": 3.1, **MAC_FIGURES, "ready": True, "pods_ready": [2, 2]}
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


def test_the_outside_bound_is_applied_only_when_set_and_in_each_sample_of_the_window():
    sample = {"node_cpu_pct": 80.0, "load1": 3.0, "ready": True, "outside_cpu_pct": 60.0}
    # Not set (absent, or None as main passes it): the outside share is not looked at.
    assert cm.is_settled([sample] * 5, BOUNDS)
    assert cm.is_settled([{**sample, "outside_cpu_pct": None}] * 5, {**BOUNDS, "outside_cpu_pct": None})
    bounded = {**BOUNDS, "outside_cpu_pct": 60.0}
    assert cm.is_settled([sample] * 5, bounded)  # at the bound holds
    # Above it in any sample of the window, or missing (ps failed): not settled.
    assert not cm.is_settled([{**sample, "outside_cpu_pct": 60.1}] + [sample] * 4, bounded)
    assert not cm.is_settled([sample] * 4 + [{**sample, "outside_cpu_pct": None}], bounded)
    # Before the window it does not count.
    assert cm.is_settled([{**sample, "outside_cpu_pct": 300.0}] + [sample] * 5, bounded)
    # All must hold: the outside share within its bound does not save a high node CPU.
    assert not cm.is_settled([{**sample, "node_cpu_pct": 121.0}] + [sample] * 4, bounded)


def test_settle_with_the_outside_bound(monkeypatch):
    # PS_MAC's outside share is 48.5 % in every sample.
    s = settle(monkeypatch, Host(), bounds={**BOUNDS, "outside_cpu_pct": 48.5})
    assert s["settled"] is True and s["waited_s"] == 60.0
    s = settle(monkeypatch, Host(), bounds={**BOUNDS, "outside_cpu_pct": 40.0, "max_s": 90})
    assert s["settled"] is False and len(s["samples"]) == 7
    assert s["bounds"]["outside_cpu_pct"] == 40.0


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
    # The same in a host record: the load and the process figures are still there.
    monkeypatch.setattr(cm, "run_cmd", Host(cpu=(gone,)).run)
    r = cm.host_record(NODE, platform="darwin")
    assert r["node_cpu_pct"] is None and r["load1"] == 3.0 and r["outside_cpu_pct"] == 48.5
    assert set(r["errors"]) == {"node"}
    # A failing ps call: the figures are None, and the outside bound then never holds.
    monkeypatch.setattr(cm, "run_cmd", Host(ps=subprocess.TimeoutExpired(["ps"], 30)).run)
    r = cm.host_record(NODE, platform="darwin")
    assert all(r[k] is None for k in cm.PROCESS_KEYS)
    assert r["errors"] == {"processes": "ps failed: TimeoutExpired"}
    # An answer in another shape (a line without a name) too.
    monkeypatch.setattr(cm, "run_cmd", Host(ps="  PID  PPID  %CPU COMM\n    1     0   0.0\n").run)
    r = cm.host_record(NODE, platform="darwin")
    assert r["outside_cpu_pct"] is None and r["errors"]["processes"].startswith("ps failed: ValueError")


def test_host_record_holds_the_process_figures_and_no_name(monkeypatch):
    host = Host()
    monkeypatch.setattr(cm, "run_cmd", host.run)
    r = cm.host_record(NODE, platform="darwin",
                       now=lambda: cm.datetime(2026, 12, 9, 21, 0, 5, 123, tzinfo=cm.timezone.utc))
    assert r == {"utc": "2026-12-09T21:00:05+00:00", "node_cpu_pct": 85.0, "node_mem": "8.01GiB / 9.70GiB",
                 "load1": 3.0, "load5": 2.8, "load15": 3.1, **MAC_FIGURES}


def test_read_processes_and_the_figures_on_macos(monkeypatch):
    monkeypatch.setattr(cm, "run_cmd", Host().run)
    procs = cm.read_processes("darwin")
    assert procs[1] == {"pid": 500, "ppid": 1, "cpu_pct": 85.0, "name": "com.apple.Virtualization.VirtualMachine"}
    # A name with spaces is kept whole.
    assert procs[6]["name"] == "Google Chrome Helper (Renderer)"
    assert cm.docker_pids(procs, "darwin") == {500, 501}
    assert cm.process_figures(procs, "darwin") == MAC_FIGURES


def test_read_processes_and_the_figures_on_linux(monkeypatch):
    calls = []

    def run(args, timeout=30):
        calls.append(args)
        return PS_LINUX

    monkeypatch.setattr(cm, "run_cmd", run)
    procs = cm.read_processes("linux")
    assert calls == [["ps", "-eo", "pid,ppid,pcpu,comm"]]
    assert procs[-2]["name"] == "Web Content"
    assert cm.docker_pids(procs, "linux") == {300, 310, 400, 410, 420, 430, 600}
    assert cm.process_figures(procs, "linux") == LINUX_FIGURES
    # The engine's python under the shim is Docker's; the python outside is not.
    assert 430 in cm.docker_pids(procs, "linux") and 500 not in cm.docker_pids(procs, "linux")


def test_the_linux_walk_up_stops_at_a_loop():
    procs = [{"pid": 5, "ppid": 6, "cpu_pct": 1.0, "name": "a"}, {"pid": 6, "ppid": 5, "cpu_pct": 1.0, "name": "b"},
             {"pid": 7, "ppid": 7, "cpu_pct": 1.0, "name": "c"}]
    assert cm.docker_pids(procs, "linux") == set()


@pytest.mark.parametrize("name, vm", [
    ("com.apple.Virtualization.VirtualMachine", True),  # Apple's Virtualization framework (this laptop)
    ("qemu-system-aarch64", True), ("QEMU", True),       # the QEMU backend, any case
    ("com.docker.virtualization", True),                  # Docker Desktop's VM helper
    ("com.docker.hyperkit", True), ("com.docker.krun", True),
    ("Docker Desktop", False), ("Docker Desktop Helper (Renderer)", False),  # the window, outside the VM
    ("com.docker.backend", False), ("docker-agent", False),
    ("Virtualization", False), ("WindowServer", False),
])
def test_the_docker_vm_match_on_macos(name, vm):
    assert cm.is_docker_vm_name(name) is vm


def test_the_count_above_10_percent_is_strictly_above():
    procs = [{"pid": i, "ppid": 1, "cpu_pct": c, "name": "x"} for i, c in enumerate((10.0, 10.1, 9.9, 250.0), 2)]
    procs.append({"pid": 9, "ppid": 1, "cpu_pct": 400.0, "name": "com.apple.Virtualization.VirtualMachine"})
    f = cm.process_figures(procs, "darwin")
    # 10.0 is not above 10 %; the VM's 400 % is Docker's, not counted.
    assert f == {"docker_cpu_pct": 400.0, "docker_processes": 1, "vm_processes": 1, "outside_cpu_pct": 280.0,
                 "outside_over_10": 2}


# Another VM on the laptop: Docker's VM (90 %) and its helper (0 %), a second
# Virtualization-framework VM (250 %, for example Lima or UTM) and a QEMU VM
# (150 %, for example an Android emulator). The name match cannot tell them
# apart, so all four are counted as Docker's: 490 % in 4 processes, 3 of them
# VM processes; outside, only 1 %.
PS_MAC_TWO_VMS = ("  PID  PPID  %CPU COMM\n"
                  "  500     1  90.0 com.apple.Virtualization.VirtualMachine\n"
                  "  501   600   0.0 com.docker.virtualization\n"
                  "  520     1 250.0 com.apple.Virtualization.VirtualMachine\n"
                  "  530     1 150.0 qemu-system-aarch64\n"
                  "  700     1   1.0 WindowServer\n")


def test_more_than_one_vm_is_counted_and_the_outside_bound_does_not_settle(monkeypatch):
    monkeypatch.setattr(cm, "run_cmd", lambda args, timeout=30: PS_MAC_TWO_VMS)
    f = cm.process_figures(cm.read_processes("darwin"), "darwin")
    assert f == {"docker_cpu_pct": 490.0, "docker_processes": 4, "vm_processes": 3, "outside_cpu_pct": 1.0,
                 "outside_over_10": 0}
    sample = {"node_cpu_pct": 80.0, "load1": 3.0, "ready": True, **f}
    # Without the outside bound the confirmed rule does not look at the processes.
    assert cm.is_settled([sample] * 5, BOUNDS)
    # With it, the outside share (1 %) is within 50 %, but it leaves out the
    # other VMs' 400 %: not settled, in any sample of the window.
    bounded = {**BOUNDS, "outside_cpu_pct": 50.0}
    assert not cm.is_settled([sample] * 5, bounded)
    one_vm = {**sample, "vm_processes": 1}
    assert not cm.is_settled([one_vm] * 4 + [sample], bounded)
    assert cm.is_settled([sample] + [one_vm] * 5, bounded)  # before the window it does not count
    # Linux (None) and an older sample without the key are not held back.
    assert cm.is_settled([{**one_vm, "vm_processes": None}] * 5, bounded)
    assert cm.is_settled([{k: v for k, v in one_vm.items() if k != "vm_processes"}] * 5, bounded)


def test_docker_desktops_helper_alone_is_one_process_and_no_vm():
    procs = [{"pid": 501, "ppid": 600, "cpu_pct": 0.5, "name": "com.docker.virtualization"},
             {"pid": 700, "ppid": 1, "cpu_pct": 20.0, "name": "WindowServer"}]
    f = cm.process_figures(procs, "darwin")
    assert f["docker_processes"] == 1 and f["vm_processes"] == 0
    assert cm.is_vm_process_name("com.docker.virtualization") is False
    assert cm.is_docker_vm_name("com.docker.virtualization") is True


def test_linux_reads_proc_loadavg(monkeypatch):
    calls = []

    def run(args, timeout=30):
        calls.append(args)
        if args[0] == "ps":
            return PS_LINUX
        return "12.50% 1.2GiB / 4GiB\n"

    monkeypatch.setattr(cm, "run_cmd", run)
    monkeypatch.setattr(cm, "read_proc_loadavg", lambda: "0.50 0.40 0.30 1/200 1234\n")
    r = cm.host_record(NODE, platform="linux")
    assert (r["load1"], r["load5"], r["load15"]) == (0.5, 0.4, 0.3)
    assert {k: r[k] for k in cm.PROCESS_KEYS} == LINUX_FIGURES
    assert not any(c[0] == "sysctl" for c in calls)


def test_no_process_name_in_what_capture_json_would_hold(monkeypatch):
    # The settle wait and the four host records, as main puts them into
    # capture.json, hold no name from the ps output: not the user's programs,
    # not Docker's.
    host = Host()
    meta = {"settle": settle(monkeypatch, host, bounds={**BOUNDS, "max_s": 30}),
            "phases": {ph: {"host": {m: cm.host_record(NODE, platform="darwin") for m in ("start", "end")}}
                       for ph in ("idle", "load")}}
    text = cm.json.dumps(meta)
    assert [n for n in MAC_NAMES if n in text] == []
    assert "name" not in text  # no key that could hold one
    # The Linux form too.
    monkeypatch.setattr(cm, "run_cmd", lambda args, timeout=30: PS_LINUX if args[0] == "ps" else "1% 1GiB / 2GiB")
    monkeypatch.setattr(cm, "read_proc_loadavg", lambda: "0.50 0.40 0.30 1/200 1234\n")
    text = cm.json.dumps(cm.host_record(NODE, platform="linux"))
    assert [n for n in ("systemd", "kubelet", "python3", "Web Content", "dockerd", "containerd", "kworker")
            if n in text] == []


def test_the_host_record_passes_the_privacy_check(monkeypatch):
    monkeypatch.setattr(sc.getpass, "getuser", lambda: "alice9")
    monkeypatch.setattr(sc.socket, "gethostname", lambda: "box-host.local")
    ps = "  PID  PPID  %CPU COMM\n 10 1 50.0 /Users/alice9/bin/agent\n 11 1 40.0 alice9-sync\n 12 1 1.0 mds\n"
    host = Host(cpu=(subprocess.CalledProcessError(1, ["docker"], stderr="cannot read /Users/alice9/.docker\n"),),
                ps=ps)
    monkeypatch.setattr(cm, "run_cmd", host.run)
    r = cm.host_record(NODE, platform="darwin")
    # No name is kept; an error message with a path in it is withheld.
    assert r["outside_cpu_pct"] == 91.0 and r["outside_over_10"] == 2
    assert r["errors"]["node"] == "docker stats failed: CalledProcessError (message withheld by the privacy check)"
    meta = {"settle": settle(monkeypatch, host, bounds={**BOUNDS, "max_s": 0}),
            "phases": {"idle": {"host": {"start": r, "end": r}}}}
    assert cm.privacy_hits({}, meta) == []
    # The check in main still runs over the whole of capture.json, host included.
    assert cm.privacy_hits({}, {"phases": {"idle": {"host": {"start": {"note": "alice9"}}}}}) == \
        ["capture.json: the user name"]


# --- the opt-in private process log ----------------------------------------------------------

def fake_repo(tmp_path):
    (tmp_path / "private").mkdir()
    (tmp_path / "results").mkdir()
    return tmp_path


@pytest.mark.parametrize("where", ["results/top.jsonl", "private/../results/top.jsonl", "private", "top.jsonl",
                                   "bench/testdata/top.jsonl"])
def test_the_private_log_is_refused_outside_private(tmp_path, monkeypatch, where):
    repo = fake_repo(tmp_path)
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit, match="must be a file under"):
        cm.check_private_log(where, repo=repo, ignored=lambda p, r: True)
    # An absolute path elsewhere too.
    with pytest.raises(SystemExit, match="must be a file under"):
        cm.check_private_log(str(tmp_path.parent / "top.jsonl"), repo=repo, ignored=lambda p, r: True)


def test_the_private_log_is_refused_through_a_link_out_of_private(tmp_path, monkeypatch):
    repo = fake_repo(tmp_path)
    (repo / "private" / "out").symlink_to(repo / "results")
    monkeypatch.chdir(repo)
    with pytest.raises(SystemExit, match="must be a file under"):
        cm.check_private_log("private/out/top.jsonl", repo=repo, ignored=lambda p, r: True)


def test_the_private_log_is_refused_if_it_exists_or_git_does_not_ignore_it(tmp_path, monkeypatch):
    repo = fake_repo(tmp_path)
    monkeypatch.chdir(repo)
    (repo / "private" / "old.jsonl").write_text("")
    with pytest.raises(SystemExit, match="exists"):
        cm.check_private_log("private/old.jsonl", repo=repo, ignored=lambda p, r: True)
    with pytest.raises(SystemExit, match="git does not ignore"):
        cm.check_private_log("private/new.jsonl", repo=repo, ignored=lambda p, r: False)
    assert cm.check_private_log("private/new.jsonl", repo=repo, ignored=lambda p, r: True) == \
        (repo / "private" / "new.jsonl").resolve()


def test_git_ignores_private_in_this_repository():
    # The real .gitignore: private/ is ignored, bench/ is not. Nothing is written.
    assert cm.git_ignored(cm.REPO_ROOT / "private" / "top-processes-test.jsonl", cm.REPO_ROOT)
    assert not cm.git_ignored(cm.REPO_ROOT / "bench" / "top-processes-test.jsonl", cm.REPO_ROOT)


def test_the_private_log_gets_the_names_and_capture_json_does_not(tmp_path, monkeypatch):
    repo = fake_repo(tmp_path)
    monkeypatch.chdir(repo)
    at = cm.datetime(2026, 12, 9, 21, 0, 0, tzinfo=cm.timezone.utc)
    log = cm.PrivateProcessLog(cm.check_private_log("private/top.jsonl", repo=repo, ignored=lambda p, r: True),
                               now=lambda: at)
    host = Host()
    s = settle(monkeypatch, host, bounds={**BOUNDS, "max_s": 15}, log=log)
    r = cm.host_record(NODE, platform="darwin", log=log, where="idle start")
    lines = [cm.json.loads(x) for x in (repo / "private" / "top.jsonl").read_text().splitlines()]
    assert [x["where"] for x in lines] == ["settle t=0.0", "settle t=15.0", "idle start"]
    assert lines[2] == {"utc": "2026-12-09T21:00:00+00:00", "where": "idle start",
                        "busiest": [{"name": "com.apple.Virtualization.VirtualMachine", "cpu_pct": 85.0},
                                    {"name": "WindowServer", "cpu_pct": 20.5},
                                    {"name": "Google Chrome Helper (Renderer)", "cpu_pct": 12.0},
                                    {"name": "python3.12", "cpu_pct": 9.4},
                                    {"name": "fseventsd", "cpu_pct": 5.8}]}
    text = cm.json.dumps({"settle": s, "host": r})
    assert [n for n in MAC_NAMES if n in text] == []
    # The file is created when the log is opened, and not opened twice.
    with pytest.raises(FileExistsError):
        cm.PrivateProcessLog(repo / "private" / "top.jsonl")


def test_busiest_cuts_a_path_to_the_base_name():
    procs = [{"pid": 1, "ppid": 0, "cpu_pct": 1.0, "name": "/usr/local/bin/python3.12"},
             {"pid": 2, "ppid": 0, "cpu_pct": 2.0, "name": "Google Chrome Helper (GPU)"}]
    assert cm.busiest(procs) == [{"name": "Google Chrome Helper (GPU)", "cpu_pct": 2.0},
                                 {"name": "python3.12", "cpu_pct": 1.0}]


# --- main's checks before it touches the cluster ----------------------------------------------

def test_main_refuses_bad_settle_flags_before_touching_the_cluster(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="settle"):
        cm.main(["--context", "none", "--settle-load", "3.0", "--out", "new", "--settle-samples", "0"])
    with pytest.raises(SystemExit, match="--settle-outside-cpu must not be negative"):
        cm.main(["--context", "none", "--settle-load", "3.0", "--out", "new", "--settle-outside-cpu", "-1"])


def test_main_refuses_a_private_log_outside_private_before_touching_the_cluster(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cm, "Kube", lambda *a: pytest.fail("touched the cluster"))
    with pytest.raises(SystemExit, match="must be a file under"):
        cm.main(["--context", "none", "--settle-load", "3.0", "--out", "new",
                 "--private-process-log", "results/top.jsonl"])
    assert not (tmp_path / "results").exists()


def test_main_requires_the_load_bound(tmp_path, monkeypatch):
    # Amendment E4: the load bound is set at the start of the quiet session,
    # so the capture does not run without one.
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        cm.main(["--context", "none", "--out", "new"])
