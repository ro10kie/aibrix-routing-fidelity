"""An HTTP proxy that forwards only an allow-list of paths (docs/design.md,
section 5.12, V-C (a)).

On Modal, an engine's port 8000 is a public, unencrypted tunnel. vLLM runs in
development mode there, for /reset_prefix_cache, and development mode also
serves an RPC router. So vLLM listens on 127.0.0.1 only, and this proxy, on
port 8000 of the same container, forwards the paths the gateway and the
harness use, with GET, HEAD or POST. Anything else gets 403, before its body is
read, and the connection is closed. The ZMQ ports do not pass through it.

Bodies are read whole, up to MAX_BODY (413 above it), and replies are sent with
a Content-Length, so the proxy does not stream. The harness's requests are not
streamed.
"""

from __future__ import annotations

import http.client
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED_PATHS = frozenset({"/health", "/metrics", "/v1/models", "/v1/chat/completions", "/tokenize"})
ALLOWED_METHODS = frozenset({"GET", "HEAD", "POST"})
# The longest prompts here are about 10,000 tokens: well under 1 MiB of JSON.
MAX_BODY = 8 << 20
HOP_BY_HOP = frozenset({"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
                        "trailer", "trailers", "transfer-encoding", "upgrade", "content-length", "host"})
# Set by the proxy's own reply, so not copied from the engine's.
OWN = frozenset({"server", "date"})


def allowed(path: str) -> bool:
    """Whether a request target is on the allow-list. The query string is ignored."""
    return path.split("?", 1)[0] in ALLOWED_PATHS


class BodyTooLarge(Exception):
    pass


def read_body(rfile, headers, limit: int = MAX_BODY) -> bytes:
    """A request body, from its Content-Length or its chunked encoding. Raises
    BodyTooLarge, before reading it, for a body longer than `limit`."""
    if "chunked" in (headers.get("Transfer-Encoding") or "").lower():
        parts, total = [], 0
        while True:
            size = int(rfile.readline().split(b";", 1)[0].strip() or b"0", 16)
            if size == 0:
                while rfile.readline() not in (b"\r\n", b"\n", b""):  # trailers
                    pass
                return b"".join(parts)
            total += size
            if total > limit:
                raise BodyTooLarge(total)
            parts.append(rfile.read(size))
            rfile.readline()  # the CRLF after the chunk
    n = int(headers.get("Content-Length") or 0)
    if n < 0:
        raise ValueError(f"negative Content-Length {n}")
    if n > limit:
        raise BodyTooLarge(n)
    return rfile.read(n) if n else b""


def end_to_end(headers) -> list[tuple[str, str]]:
    """The headers to pass on: all but the hop-by-hop ones and the length,
    which the proxy sets itself."""
    return [(k, v) for k, v in headers.items() if k.lower() not in HOP_BY_HOP]


class AllowProxy:
    """Serve on listen_port and forward allowed requests to 127.0.0.1:upstream_port."""

    def __init__(self, listen_port: int, upstream_port: int, host: str = "0.0.0.0", timeout_s: float = 600):
        self.refused: Counter = Counter()
        self.forwarded = 0
        self.errors: Counter = Counter()
        self.lock = threading.Lock()  # one handler thread per connection
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # quiet
                pass

            def _reply(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
                self.send_response(status)
                for k, v in headers:
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _refuse(self, status: int, what: str, text: bytes) -> None:
                with proxy.lock:
                    proxy.refused[what] += 1
                self._reply(status, [("Content-Type", "text/plain"), ("Connection", "close")], text)

            def _handle(self) -> None:
                what = f"{self.command} {self.path.split('?', 1)[0]}"
                if self.command not in ALLOWED_METHODS or not allowed(self.path):
                    self._refuse(403, what, b"not allowed\n")  # its body is never read
                    return
                try:
                    body = read_body(self.rfile, self.headers)
                except (BodyTooLarge, ValueError):
                    self._refuse(413, f"{what} (body too large or malformed)", b"body not accepted\n")
                    return
                conn = http.client.HTTPConnection("127.0.0.1", upstream_port, timeout=timeout_s)
                try:
                    conn.request(self.command, self.path, body=body if body or self.command == "POST" else None,
                                 headers=dict(end_to_end(self.headers)))
                    resp = conn.getresponse()
                    data = resp.read()
                    with proxy.lock:
                        proxy.forwarded += 1
                    self._reply(resp.status, [(k, v) for k, v in end_to_end(resp.headers) if k.lower() not in OWN],
                                data)
                except (OSError, http.client.HTTPException) as e:  # the engine is down or restarting
                    with proxy.lock:
                        proxy.errors[type(e).__name__] += 1
                    self._reply(502, [("Content-Type", "text/plain")], f"upstream: {type(e).__name__}\n".encode())
                finally:
                    conn.close()

            do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _handle

        self.server = ThreadingHTTPServer((host, listen_port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]

    def start(self) -> "AllowProxy":
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def stats(self) -> dict:
        with self.lock:
            return {"forwarded": self.forwarded, "refused": dict(self.refused), "errors": dict(self.errors)}
