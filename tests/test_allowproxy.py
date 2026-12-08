"""The allow-list proxy in front of vLLM on Modal (harness/allowproxy.py)."""

import http.client
import io
import json
import threading
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from harness.allowproxy import AllowProxy, allowed, end_to_end, read_body


def headers(**kv) -> Message:
    m = Message()
    for k, v in kv.items():
        m[k.replace("_", "-")] = v
    return m


def test_allowed_paths_only_and_query_ignored():
    for p in ("/health", "/metrics", "/v1/models", "/v1/chat/completions", "/tokenize", "/metrics?x=1"):
        assert allowed(p)
    for p in ("/reset_prefix_cache", "/collective_rpc", "/sleep", "/server_info", "/v1/completions",
              "/", "/health/", "/v1/chat/completions/x"):
        assert not allowed(p)


def test_read_body_content_length_and_chunked():
    assert read_body(io.BytesIO(b"hello world"), headers(Content_Length="5")) == b"hello"
    chunked = b"4\r\nWiki\r\n6;ext=1\r\npedia \r\n0\r\nX-T: 1\r\n\r\n"
    assert read_body(io.BytesIO(chunked), headers(Transfer_Encoding="chunked")) == b"Wikipedia "
    assert read_body(io.BytesIO(b""), headers()) == b""


def test_end_to_end_drops_hop_by_hop_and_length():
    h = headers(Connection="keep-alive", Content_Length="3", Transfer_Encoding="chunked", Host="x",
                Content_Type="application/json", Request_Id="r1")
    assert dict(end_to_end(h)) == {"Content-Type": "application/json", "Request-Id": "r1"}


class Upstream(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: list = []

    def log_message(self, *a):
        pass

    def _answer(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        Upstream.seen.append((self.command, self.path, body))
        out = json.dumps({"path": self.path, "body": body.decode()}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Upstream", "yes")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = _answer


def test_proxy_forwards_allowed_and_refuses_the_rest():
    up = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    proxy = AllowProxy(0, up.server_address[1], host="127.0.0.1").start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=10)
        c.request("POST", "/v1/chat/completions", body=b'{"a":1}', headers={"Content-Type": "application/json"})
        r = c.getresponse()
        data = json.loads(r.read())
        assert r.status == 200 and r.getheader("X-Upstream") == "yes"
        assert data == {"path": "/v1/chat/completions", "body": '{"a":1}'}
        # The same connection is kept alive for the next request.
        c.request("GET", "/metrics")
        r = c.getresponse()
        assert r.status == 200 and json.loads(r.read())["path"] == "/metrics"
        # A chunked request body reaches the engine whole.
        c.putrequest("POST", "/tokenize")
        c.putheader("Transfer-Encoding", "chunked")
        c.endheaders()
        c.send(b"3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n")
        r = c.getresponse()
        assert json.loads(r.read())["body"] == "abcde"
        c.request("POST", "/reset_prefix_cache", body=b"")
        r = c.getresponse()
        assert r.status == 403 and r.read() == b"not allowed\n"
        c.request("POST", "/collective_rpc", body=b"{}")
        r = c.getresponse()
        r.read()
        assert r.status == 403
        assert not any(p in ("/reset_prefix_cache", "/collective_rpc") for _, p, _ in Upstream.seen)
        assert proxy.stats()["refused"] == {"POST /reset_prefix_cache": 1, "POST /collective_rpc": 1}
        assert proxy.stats()["forwarded"] == 3
    finally:
        proxy.stop()
        up.shutdown()


def test_proxy_answers_502_when_the_engine_is_down():
    proxy = AllowProxy(0, 1, host="127.0.0.1").start()  # nothing listens on port 1
    try:
        c = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=10)
        c.request("GET", "/health")
        r = c.getresponse()
        r.read()
        assert r.status == 502 and proxy.stats()["errors"]
    finally:
        proxy.stop()


def test_read_body_refuses_a_body_over_the_limit_before_reading_it():
    import pytest
    from harness.allowproxy import BodyTooLarge
    with pytest.raises(BodyTooLarge):
        read_body(io.BytesIO(b""), headers(Content_Length=str(10 ** 12)), limit=100)
    with pytest.raises(BodyTooLarge):
        read_body(io.BytesIO(b"80\r\n" + b"x" * 128 + b"\r\n0\r\n\r\n"), headers(Transfer_Encoding="chunked"), limit=100)
    with pytest.raises(ValueError):
        read_body(io.BytesIO(b"abc"), headers(Content_Length="-1"))


def test_proxy_refuses_other_methods_and_large_bodies_without_reading_them():
    up = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=up.serve_forever, daemon=True).start()
    proxy = AllowProxy(0, up.server_address[1], host="127.0.0.1").start()
    Upstream.seen.clear()
    try:
        c = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=10)
        c.request("PUT", "/v1/chat/completions", body=b"{}")
        r = c.getresponse()
        r.read()
        assert r.status == 403 and r.getheader("Connection") == "close"
        # A declared length far above the limit, with no body sent: answered at once.
        c = http.client.HTTPConnection("127.0.0.1", proxy.port, timeout=10)
        c.putrequest("POST", "/v1/chat/completions")
        c.putheader("Content-Length", str(10 ** 12))
        c.endheaders()
        r = c.getresponse()
        r.read()
        assert r.status == 413
        assert Upstream.seen == []
        assert proxy.stats()["refused"] == {"PUT /v1/chat/completions": 1,
                                            "POST /v1/chat/completions (body too large or malformed)": 1}
    finally:
        proxy.stop()
        up.shutdown()
