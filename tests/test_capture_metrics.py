import gzip
import http.server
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
        cm.main(["--context", "none", "--out", out])


def test_main_refuses_an_existing_out_and_a_partial_interval(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "there").mkdir()
    with pytest.raises(SystemExit, match="exists"):
        cm.main(["--context", "none", "--out", "there"])
    with pytest.raises(SystemExit, match="whole number"):
        cm.main(["--context", "none", "--out", "new", "--interval-ms", "70"])
