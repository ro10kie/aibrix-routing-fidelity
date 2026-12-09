"""Capture one vLLM engine's /metrics every 50 ms for 60 s, idle and under the
harness's replay load, as M4 of docs/design.md, section 5.17 needs.

Not run without its own go-ahead: it sends requests to the kind cluster's engine.

- The script picks a Ready engine pod and opens one port-forward to its HTTP
  port (8000). Each scrape sends what the gateway's fetcher sends (amendment
  E2 of 5.17; read at main 20865462, pkg/metrics/engine_fetcher.go):
  `fetchMetricsFromURL` builds `http.NewRequestWithContext(ctx, GET, url, nil)`,
  a GET with no body and no header of its own, to
  `http://<endpoint>/<metricsPathForEngine("vllm")>`, that is `/metrics`, on a
  zero-value `http.Transport`. Go's transport then writes `Host`, the user
  agent `Go-http-client/1.1` and `Accept-Encoding: gzip` (go1.22.6,
  net/http/request.go and transport.go), in that order, and no `Accept`
  header, so the engine answers in the text format. HTTP/1.1, the connection
  kept alive between scrapes. The only difference is the Host value: here
  127.0.0.1 and the port-forward's local port, from the gateway the pod's IP
  and port.
- The exact bytes of every request are checked against that form before the
  response counts, and capture.json records the request as sent. A scrape
  that had to open a new connection is marked, and each phase counts them.
- The connection is closed after the idle phase, so the load phase's first
  scrape opens a new one: the engine (uvicorn) closes a keep-alive connection
  that sat idle for 5 s, and the wait for the first replay reply can be longer.
  If a request on a reused connection still meets a closed connection, it is
  sent once more on a new connection, as Go's transport does for a GET; each
  phase counts these retries.
- Each phase has `duration_s * 1000 / interval_ms` slots. Slot k starts at
  t0 + k * interval. As with a Go ticker, a scrape starts at most one interval
  late; a slot whose whole interval passed during a slow scrape is missed and
  recorded as missed. Missed slots do not stop the capture.
- Idle phase: one scrape first, not recorded, to check that the engine runs
  and queues no request; then the slots.
- Load phase: a thread replays salted multi-turn, shared-prefix sessions
  (harness.workload) straight to the engine through the same port-forward, one
  request at a time, round after round with a new salt, until the phase ends.
  The slots start after the first finished replay request.
- Per scrape it keeps the slot, the start and the lateness, the response time,
  whether it opened a new connection, whether it was retried, the status, the
  response headers, the bytes on the wire and their sha256, and the body
  (decoded from gzip if the engine compressed it) and its sha256.

Before the idle phase it waits, at most --settle-max-s (10 min), for a
settled host, and goes on either way (as M1's runner does with its idle wait,
bench/vm/common.sh rf_wait_idle): settled when every engine pod of the
selector is Ready, the kind node's CPU in the last 5 samples, taken 15 s
apart, is at most 120 %, and the laptop's 1-minute load is at most 5.0 at the
last sample. capture.json records the bounds, whether the host settled, how
long the wait took and every sample. At the start and the end of each phase
it records the host: the UTC time, the load averages, the kind node's CPU and
memory (docker stats) and the 5 busiest processes by name and CPU share. A
failing docker, ps or load-average call is recorded as an error, not a stop.

It stops, writing nothing, if a request it sent differs from the gateway's
form; if a scrape fails (after the one retry above) or answers other than 200; if a
response is not UTF-8 text in the text format, or is encoded other than gzip
or identity; if the idle engine is busy or finishes a request; if the replay
never finishes a request, any replay request fails, or no request finishes in
the load window; if the engine's finished-request counter goes down (a
restart) or the pod's container changes; or if a local path or this machine's
user or host name appears in what would be written.

It writes, into a new directory `--out` (a relative path inside the repository):
- idle.jsonl.xz and load.jsonl.xz: one JSON record per slot (harness.scrapechange);
- payload-load.txt: the body of the last captured load scrape, as received;
- capture.json: the pod and its image, the settings, the request as sent (its
  method, path, version, headers in order and body size) beside what the
  gateway sends, the connections opened, per phase the counts of scrapes,
  missed slots, new connections, retries, encodings and content types and the engine's
  finished requests, the replay's counts, the sha256 of each file, and the
  harness commit; the settle wait ("settle") and, per phase, the host at its
  start and end ("host").

`--out` must not exist. The first capture is bench/testdata/vllm-0.34-cpu-metrics
(no settle wait, no host record); the second goes into a directory of its own:

Usage: uv run python -m bench.capture_metrics --context kind-aibrix-rf --out bench/testdata/vllm-0.34-cpu-metrics-2 --settle-load <L>
       (L: the load bound set at the start of the quiet session, amendment E4)
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import http.client
import json
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from bench.capture_kv_batches import git_head, ready_pod
from harness.cluster import Kube, parse_prometheus
from harness.replay import send_chat
from harness.scrapechange import (CAPTURE_FILES, captured, finished_requests, has_series, header,
                                  local_paths, sha256_file, write_phase)
from harness.workload import build_sessions, interleaved_order

HTTP_PORT = 8000
# What the gateway's fetcher sends (see the module docstring). The method and
# the path: fetchMetricsFromURL's http.MethodGet, and metricsPathForEngine,
# which gives "metrics" for every engine but trtllm.
METHOD, PATH, HTTP_VERSION = "GET", "/metrics", "HTTP/1.1"
# The headers Go's transport adds after Host, in its order. Giving
# Accept-Encoding here also stops http.client from adding its own
# "Accept-Encoding: identity". http.client writes Host itself, first, as Go
# does.
REQUEST_HEADERS = {"User-Agent": "Go-http-client/1.1", "Accept-Encoding": "gzip"}
# The header names of the whole request, in the order on the wire.
REQUEST_HEADER_NAMES = ["Host", *REQUEST_HEADERS]
# Recorded in capture.json beside the request as sent.
GATEWAY_REQUEST = ("fetchMetricsFromURL at 20865462 (pkg/metrics/engine_fetcher.go): "
                   "http.NewRequestWithContext(ctx, http.MethodGet, \"http://<pod IP>:<port>/metrics\", nil) "
                   "on a zero-value http.Transport; Go writes Host, User-Agent: Go-http-client/1.1 and "
                   "Accept-Encoding: gzip, HTTP/1.1, no body, the connection kept alive")
# The gateway's fetch timeout (DefaultEngineMetricsFetcherConfig), in seconds.
SCRAPE_TIMEOUT_S = 10.0
# What the engine queues or runs; both 0 when it is idle.
RUNNING, WAITING = "vllm:num_requests_running", "vllm:num_requests_waiting"
# What a request on a reused connection raises when the engine has closed that
# connection: the request goes into a closed socket, and the answer is an end
# of file (RemoteDisconnected) or a reset; or the send itself fails
# (BrokenPipeError). RemoteDisconnected is a kind of ConnectionResetError; it
# is named for the reader.
CLOSED_BY_ENGINE = (http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError)


# --- The request ----------------------------------------------------------------

class GatewayLikeConnection(http.client.HTTPConnection):
    """An HTTP/1.1 connection to the engine that keeps the bytes of the last
    request it sent and counts the TCP connections it opened.

    http.client keeps the connection open between requests. It opens a new
    one by itself only when it knows the old one is closed: after an answer
    with `Connection: close`, or after close(). It does not notice that the
    engine closed an idle connection; scrape() handles that case. The
    request is sent with one `send` call (no body), so the bytes collected
    between `putrequest` and the response are the whole request."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.connections_opened = 0
        self.last_request = b""

    def connect(self):
        super().connect()
        self.connections_opened += 1

    def putrequest(self, *args, **kwargs):
        self.last_request = b""  # a new request starts
        super().putrequest(*args, **kwargs)

    def send(self, data):
        self.last_request += bytes(data)
        super().send(data)


def parse_request(raw: bytes) -> dict:
    """The request line, the headers in order and the body size of the bytes
    of one HTTP/1.1 request."""
    head, sep, body = raw.partition(b"\r\n\r\n")
    if not sep:
        raise SystemExit("the request sent has no end of headers")
    first, *lines = head.decode("ascii").split("\r\n")
    method, path, version = first.split(" ")
    headers = []
    for line in lines:
        name, value = line.split(":", 1)
        headers.append([name, value.strip()])
    return {"method": method, "path": path, "version": version, "headers": headers,
            "body_bytes": len(body)}


def check_request(request: dict) -> None:
    """Stop unless the request is the gateway's: GET /metrics, HTTP/1.1, the
    headers Host, User-Agent and Accept-Encoding in Go's order and with Go's
    values, nothing else, and no body."""
    names = [name for name, _ in request["headers"]]
    values = {name: value for name, value in request["headers"]}
    problems = []
    if (request["method"], request["path"], request["version"]) != (METHOD, PATH, HTTP_VERSION):
        problems.append(f"request line {request['method']} {request['path']} {request['version']}")
    if names != REQUEST_HEADER_NAMES:
        problems.append(f"headers {names}, expected {REQUEST_HEADER_NAMES}")
    problems += [f"{name}: {values.get(name)!r}" for name, want in REQUEST_HEADERS.items()
                 if values.get(name) != want]
    if request["body_bytes"]:
        problems.append(f"a body of {request['body_bytes']} bytes")
    if problems:
        raise SystemExit("the request sent is not the gateway's: " + "; ".join(problems))


def request_meta(request: dict) -> dict:
    """capture.json's record of the request: as sent (parse_request), and what
    the gateway sends beside it."""
    return {**request, "checked": "every scrape's request, before its response counts",
            "gateway": GATEWAY_REQUEST}


# --- One scrape ---------------------------------------------------------------

def decode_body(wire: bytes, content_encoding: str | None) -> str:
    """The body as text: gzip is decompressed, identity passes through, any
    other encoding stops the capture. The text must be strict UTF-8."""
    enc = (content_encoding or "identity").strip().lower()
    if enc == "gzip":
        raw = gzip.decompress(wire)
    elif enc == "identity":
        raw = wire
    else:
        raise SystemExit(f"unexpected Content-Encoding {content_encoding!r}")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise SystemExit(f"the body is not UTF-8: {e}") from None


def _get(conn: GatewayLikeConnection) -> tuple[http.client.HTTPResponse, bytes]:
    """Send GET /metrics with the gateway's headers; the response and its
    bytes as they came on the wire."""
    conn.request(METHOD, PATH, headers=REQUEST_HEADERS)
    resp = conn.getresponse()
    return resp, resp.read()


def scrape(conn: GatewayLikeConnection) -> dict:
    """GET /metrics on the kept-alive connection, as the gateway sends it. The
    response time runs from just before the request to the end of reading the
    body; it includes opening a connection if one had to be opened
    (new_connection), and a failed first try if there was one (retried).

    Retry: if the connection was open from an earlier scrape (reused) and the
    request meets a connection the engine has closed (CLOSED_BY_ENGINE), the
    connection is closed here and the request is sent once more on a new
    one. Go's transport does the same for a GET on a reused connection. The
    second try is not retried, and an error on a new connection is not
    retried either: both stop the capture."""
    opened = conn.connections_opened
    reused = conn.sock is not None  # http.client sets sock to None when closed
    retried = False
    t = time.perf_counter()
    try:
        resp, wire = _get(conn)
    except CLOSED_BY_ENGINE:
        if not reused:
            raise
        conn.close()
        retried = True
        resp, wire = _get(conn)
    ms = (time.perf_counter() - t) * 1000
    check_request(parse_request(conn.last_request))
    if resp.status != 200:
        raise SystemExit(f"a scrape answered {resp.status}")
    record = {"response_ms": round(ms, 3), "new_connection": conn.connections_opened > opened,
              "retried": retried, "status": resp.status, "headers": resp.getheaders(),
              "wire_bytes": len(wire), "wire_sha256": hashlib.sha256(wire).hexdigest()}
    ctype = header(record, "content-type") or ""
    if not ctype.startswith("text/plain"):
        raise SystemExit(f"unexpected Content-Type {ctype!r}")
    body = decode_body(wire, header(record, "content-encoding"))
    record["body"] = body
    record["body_sha256"] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return record


def busy(text: str) -> bool:
    """Whether the engine runs or queues a request."""
    for name in (RUNNING, WAITING):
        if not has_series(text, name):
            raise SystemExit(f"{name} is missing from the engine's /metrics")
    values = parse_prometheus(text, (RUNNING, WAITING))
    return values[RUNNING] + values[WAITING] > 0


# --- The schedule ---------------------------------------------------------------

def next_slot(now: float, t0: float, interval: float, prev: int) -> tuple[int, list[int], float]:
    """The next slot after `prev`, the slots missed before it, and when the
    scrape starts.

    The next slot is prev + 1, started at its time or now if later (at most
    one interval late). If its whole interval has already passed, the slot is
    the one `now` falls in, and the slots in between are missed. This is how a
    Go ticker behaves: a late tick is delivered, ticks during a long receive
    are dropped."""
    slot = prev + 1
    if now >= t0 + (slot + 1) * interval:
        slot = max(slot, int((now - t0) // interval))
    return slot, list(range(prev + 1, slot)), max(now, t0 + slot * interval)


def run_phase(scrape_fn, n_slots: int, interval: float, clock=time.perf_counter, sleep=time.sleep) -> list[dict]:
    """Scrape once per slot for n_slots slots. Returns one record per slot,
    scraped or missed, in slot order. clock and sleep are parameters so a test
    can drive the schedule."""
    t0 = clock()
    records: list[dict] = []
    prev = -1
    while True:
        slot, missed, start = next_slot(clock(), t0, interval, prev)
        records += [{"slot": k, "missed": True} for k in missed if k < n_slots]
        if slot >= n_slots:
            return records
        wait = start - clock()
        if wait > 0:
            sleep(wait)
        began = clock()
        record = scrape_fn()
        record["slot"] = slot
        record["start_s"] = round(began - t0, 6)
        record["late_ms"] = round((began - (t0 + slot * interval)) * 1000, 3)
        records.append(record)
        prev = slot


# --- Checks -----------------------------------------------------------------------

def decreases(values: list[float | None]) -> list[int]:
    """Indexes i where values[i] is below values[i - 1]: a counter that went
    down, which means the engine restarted. A missing value counts as a fault."""
    return [i for i in range(1, len(values))
            if values[i] is None or values[i - 1] is None or values[i] < values[i - 1]]


def identity(pod: dict) -> dict:
    """The engine container's identity and image, from `kubectl get pod -o json`."""
    statuses = pod.get("status", {}).get("containerStatuses", [])
    c = next((s for s in statuses if s.get("name") == "vllm"), statuses[0] if statuses else {})
    return {"uid": pod["metadata"]["uid"], "container_id": c.get("containerID"),
            "restart_count": c.get("restartCount"), "image": c.get("image"), "image_id": c.get("imageID"),
            "started_at": (c.get("state", {}).get("running") or {}).get("startedAt")}


def same_engine(a: dict, b: dict) -> bool:
    """The same pod and the same container, not restarted."""
    return all(a[k] == b[k] for k in ("uid", "container_id", "restart_count"))


def privacy_hits(records_by_phase: dict[str, list[dict]], meta: dict) -> list[str]:
    """Local paths or this machine's names in any body, header value or the meta."""
    hits = []
    for phase, records in records_by_phase.items():
        for r in records:
            if r.get("missed"):
                continue
            texts = [r["body"]] + [f"{k}: {v}" for k, v in r["headers"]]
            for text in texts:
                hits += [f"{phase} slot {r['slot']}: {h}" for h in local_paths(text)]
    hits += [f"capture.json: {h}" for h in local_paths(json.dumps(meta))]
    return hits


def phase_meta(records: list[dict], started_utc: str) -> dict:
    """capture.json's summary of one phase."""
    cap = captured(records)
    slots = sorted(cap)
    finished = [finished_requests(cap[s]["body"]) for s in slots]
    return {
        "started_utc": started_utc,
        "scrapes": len(slots),
        "missed_slots": sum(1 for r in records if r.get("missed")),
        "new_connections": sum(1 for s in slots if cap[s].get("new_connection")),
        "retries": sum(1 for s in slots if cap[s].get("retried")),
        "content_encodings": dict(Counter(header(cap[s], "content-encoding") or "none" for s in slots)),
        "content_types": dict(Counter(header(cap[s], "content-type") or "none" for s in slots)),
        "finished_requests": {"first": finished[0], "last": finished[-1],
                              "difference": None if None in (finished[0], finished[-1]) else finished[-1] - finished[0],
                              "window_s": cap[slots[-1]]["start_s"] - cap[slots[0]]["start_s"]},
    }


def check_phases(idle: list[dict], load: list[dict]) -> None:
    """The checks on the captured phases (see the module docstring)."""
    for phase, records in (("idle", idle), ("load", load)):
        cap = captured(records)
        if len(cap) < 2:
            raise SystemExit(f"{phase}: fewer than 2 scrapes captured")
        bad = decreases([finished_requests(cap[s]["body"]) for s in sorted(cap)])
        if bad:
            raise SystemExit(f"{phase}: the finished-request counter is missing or fell at {len(bad)} scrapes")
    idle_cap = captured(idle)
    if any(busy(r["body"]) for r in idle_cap.values()):
        raise SystemExit("idle: the engine ran or queued a request")
    first, last = (finished_requests(idle_cap[s]["body"]) for s in (min(idle_cap), max(idle_cap)))
    if first != last:
        raise SystemExit(f"idle: the engine finished {last - first} requests")
    load_cap = captured(load)
    first, last = (finished_requests(load_cap[s]["body"]) for s in (min(load_cap), max(load_cap)))
    if last - first <= 0:
        raise SystemExit("load: no request finished in the window")


# --- The load ------------------------------------------------------------------------

def replay(port: int, model: str, settings: dict, salt: str, stop: threading.Event, warm: threading.Event,
           log: list[dict]) -> None:
    """Send the replay's sessions one request at a time until stop is set; set
    warm on the first finished request. Each request is logged with its start,
    end and status; a failed request ends the replay (the capture then stops)."""
    rnd = 0
    while not stop.is_set():
        sessions = build_sessions(settings["sessions"], settings["prefixes"], settings["turns"],
                                  settings["facts"], settings["seed"], prefix_salt=f"{salt}-{rnd}")
        for sid, turn in interleaved_order(sessions, settings["turns"]):
            if stop.is_set():
                return
            s = sessions[sid]
            t = time.perf_counter()
            r = send_chat(port, model, s.messages_for_turn(turn), settings["max_tokens"])
            log.append({"start": t, "end": time.perf_counter(), "status": r["status"]})
            if r["status"] != 200:
                return
            s.assistant_replies.append(r["reply"])
            warm.set()
        rnd += 1


# --- The host: a settled start, and a record at each phase's start and end -------------
#
# The first capture ran on a busy laptop: the kind node had started 2 min
# before, and in the load phase the node took 785 % CPU and the laptop's
# 1-minute load was 8 to 9 (results/scrape/m4-20865462/meta.txt). The second
# capture waits for a settled host first and records the host's state itself.
#
# The bounds come from watching the idle kind node on 2026-12-09: after a
# start it peaked near 385 % CPU about 70 s in, the engines were Ready at
# about 80 s, and from about 110 s on it stayed at 72-90 % CPU (one sample
# 98 %) and 8.0-8.2 of 9.7 GiB memory, with the laptop's 1-minute load at
# 2.4-3.8 while other work ran on it. So 120 % CPU leaves room above a
# settled idle node and still rejects its start-up. The load bound has no
# default: amendment E4 sets it at the start of the quiet session, from the
# load the quiet laptop shows with the settled node, so --settle-load must be
# given.

SETTLE_DEFAULTS = {"max_s": 600, "node_cpu_pct": 120.0, "samples": 5, "interval_s": 15}
# How many processes the host record keeps.
TOP_PROCESSES = 5
# What a failed command or a parse error raises: kubectl, docker, ps or sysctl
# missing (OSError), exiting non-zero or timing out (SubprocessError), or an
# answer in another shape (ValueError, IndexError, KeyError).
HOST_ERRORS = (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError)


def run_cmd(args: list[str], timeout: float = 30) -> str:
    """Run a command and return what it printed; raise if it fails. The tests
    replace this function with a stand-in."""
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout).stdout


def read_proc_loadavg() -> str:
    """Linux's load averages file. The tests replace this function."""
    with open("/proc/loadavg") as f:
        return f.read()


def error_text(what: str, e: Exception) -> str:
    """A failed call as one line for capture.json. A command's own message
    (its last line on stderr) is kept unless the privacy check finds a path or
    this machine's name in it."""
    msg = f"{what} failed: {type(e).__name__}"
    stderr = getattr(e, "stderr", None)
    if isinstance(stderr, str) and stderr.strip():
        msg += f": {stderr.strip().splitlines()[-1]}"
    elif not isinstance(e, subprocess.SubprocessError):
        msg += f": {e}"
    if local_paths(msg):
        return f"{what} failed: {type(e).__name__} (message withheld by the privacy check)"
    return msg


def load_averages(platform: str = "") -> tuple[float, float, float]:
    """The 1-, 5- and 15-minute load averages. macOS: `sysctl -n vm.loadavg`,
    which prints "{ 2.41 2.80 3.10 }". Linux: the first three fields of
    /proc/loadavg."""
    platform = platform or sys.platform
    if platform == "darwin":
        fields = run_cmd(["sysctl", "-n", "vm.loadavg"]).replace("{", " ").replace("}", " ").split()
    elif platform.startswith("linux"):
        fields = read_proc_loadavg().split()
    else:
        raise ValueError(f"no load averages on {platform}")
    l1, l5, l15 = (float(x) for x in fields[:3])
    return l1, l5, l15


def node_stats(node: str) -> tuple[float, str]:
    """The kind node's CPU share in percent and its memory use, from one
    `docker stats --no-stream` reading of the node's container. It prints
    "85.23% 8.01GiB / 9.70GiB"; the CPU share is of one core, so a node using
    four cores shows 400 %."""
    out = run_cmd(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}", node]).strip()
    cpu, mem = out.split(" ", 1)
    return float(cpu.rstrip("%")), mem.strip()


def process_name(name: str) -> str:
    """A process name without a path (the base name), and withheld if the
    privacy check finds this machine's user or host name in it. ps -c (macOS)
    and comm (Linux) usually give the base name already; a name with a "/"
    is cut after its last "/" all the same."""
    base = name.strip().rsplit("/", 1)[-1]
    return "(withheld by the privacy check)" if local_paths(base) else base


def top_processes(platform: str = "", n: int = TOP_PROCESSES) -> list[dict]:
    """The n busiest processes by CPU share, names only. macOS:
    `ps -Aceo pcpu,comm -r` (all processes, the executable's name, sorted by
    CPU); Linux: `ps -eo pcpu,comm --sort=-pcpu`. The first line is the
    header; each other line is the CPU share and the name, which can hold
    spaces."""
    platform = platform or sys.platform
    if platform == "darwin":
        out = run_cmd(["ps", "-Aceo", "pcpu,comm", "-r"])
    elif platform.startswith("linux"):
        out = run_cmd(["ps", "-eo", "pcpu,comm", "--sort=-pcpu"])
    else:
        raise ValueError(f"no process list on {platform}")
    procs = []
    for line in out.splitlines()[1:]:
        if not line.strip():
            continue
        cpu, name = line.split(None, 1)
        procs.append({"name": process_name(name), "cpu_pct": float(cpu)})
    return procs[:n]


def host_sample(node: str, platform: str = "") -> dict:
    """The load averages and the node's CPU and memory. A failing call leaves
    its values None and adds its message under "errors"."""
    sample: dict = {"node_cpu_pct": None, "node_mem": None, "load1": None, "load5": None, "load15": None}
    errors = {}
    try:
        sample["node_cpu_pct"], sample["node_mem"] = node_stats(node)
    except HOST_ERRORS as e:
        errors["node"] = error_text("docker stats", e)
    try:
        sample["load1"], sample["load5"], sample["load15"] = load_averages(platform)
    except HOST_ERRORS as e:
        errors["load"] = error_text("load averages", e)
    if errors:
        sample["errors"] = errors
    return sample


def host_record(node: str, platform: str = "", now=lambda: datetime.now(timezone.utc)) -> dict:
    """The host at one moment: the UTC time, host_sample() and the busiest
    processes. Recorded at the start and the end of each phase."""
    record = {"utc": now().isoformat(timespec="seconds"), **host_sample(node, platform), "top_processes": None}
    try:
        record["top_processes"] = top_processes(platform)
    except HOST_ERRORS as e:
        record.setdefault("errors", {})["processes"] = error_text("ps", e)
    return record


def all_ready(pods: dict) -> tuple[int, int]:
    """How many of the selector's pods are Ready and not being deleted, and
    how many pods there are, from `kubectl get pods -o json`."""
    items = pods.get("items", [])
    ready = sum(1 for p in items
                if not p["metadata"].get("deletionTimestamp")
                and any(c.get("type") == "Ready" and c.get("status") == "True"
                        for c in p.get("status", {}).get("conditions", [])))
    return ready, len(items)


def is_settled(samples: list[dict], bounds: dict) -> bool:
    """Settled: the last sample has every pod Ready and a 1-minute load at
    most the bound, and each of the last `samples` samples has the node's CPU
    at most the bound. A missing value (a failed call) is never settled."""
    last = samples[-bounds["samples"]:]
    if len(last) < bounds["samples"]:
        return False
    if any(s["node_cpu_pct"] is None or s["node_cpu_pct"] > bounds["node_cpu_pct"] for s in last):
        return False
    final = samples[-1]
    return final["ready"] and final["load1"] is not None and final["load1"] <= bounds["load1"]


def settle_wait(get_pods, node: str, bounds: dict, platform: str = "",
                clock=time.monotonic, sleep=time.sleep) -> dict:
    """Sample the host every bounds["interval_s"] seconds until it is settled
    (is_settled) or the next sample would fall after bounds["max_s"]; then
    return either way. Sample k is due at k * interval after the start, so
    with 5 samples 15 s apart the earliest a host can settle is at 60 s.
    get_pods returns `kubectl get pods -l <selector> -o json` as a dict;
    clock and sleep are parameters so a test can drive the wait."""
    t0 = clock()
    samples: list[dict] = []
    k = 0
    while True:
        wait = t0 + k * bounds["interval_s"] - clock()
        if wait > 0:
            sleep(wait)
        sample = {"t": round(clock() - t0, 1), **host_sample(node, platform)}
        try:
            ready, total = all_ready(get_pods())
            sample["ready"] = total > 0 and ready == total
            sample["pods_ready"] = [ready, total]
        except HOST_ERRORS as e:
            sample["ready"] = False
            sample.setdefault("errors", {})["pods"] = error_text("kubectl get pods", e)
        samples.append(sample)
        if is_settled(samples, bounds):
            settled = True
            break
        # The next sample starts when it is due, or at once if this one ran
        # past that (a slow kubectl or docker call); stop if that is after
        # the maximum, so slow calls cannot stretch the wait.
        if max((k + 1) * bounds["interval_s"], clock() - t0) > bounds["max_s"]:
            settled = False
            break
        k += 1
    return {"bounds": {**bounds, "node": node}, "settled": settled,
            "waited_s": round(clock() - t0, 1), "samples": samples}


def settle_line(settle: dict) -> str:
    """One line for the terminal."""
    last = settle["samples"][-1]
    return (f"settle: {'settled' if settle['settled'] else 'not settled, going on'} after "
            f"{settle['waited_s']:.0f} s ({len(settle['samples'])} samples; last: node CPU "
            f"{last['node_cpu_pct']} %, load {last['load1']}, pods Ready {last['ready']})")


# --- main ------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--context", required=True)
    ap.add_argument("--namespace", default="default")
    ap.add_argument("--selector", default="app=vllm-smollm2")
    ap.add_argument("--model", default="smollm2-135m")
    ap.add_argument("--out", required=True, help="a new directory, relative, inside the repository")
    ap.add_argument("--interval-ms", type=int, default=50)
    ap.add_argument("--duration-s", type=int, default=60)
    ap.add_argument("--sessions", type=int, default=12)
    ap.add_argument("--prefixes", type=int, default=3)
    ap.add_argument("--turns", type=int, default=4)
    ap.add_argument("--facts", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=16)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--lead-timeout-s", type=float, default=180.0, help="the longest wait for the first replay reply")
    # The settle wait before the idle phase (see "The host" above).
    ap.add_argument("--node", default="aibrix-rf-control-plane", help="the kind node's container, for docker stats")
    ap.add_argument("--settle-max-s", type=float, default=SETTLE_DEFAULTS["max_s"])
    ap.add_argument("--settle-node-cpu", type=float, default=SETTLE_DEFAULTS["node_cpu_pct"],
                    help="the highest node CPU, in percent of one core, in each of the last samples")
    ap.add_argument("--settle-load", type=float, required=True,
                    help="the highest 1-minute load average at the last sample; no default: set at "
                         "the start of the quiet session (amendment E4)")
    ap.add_argument("--settle-samples", type=int, default=SETTLE_DEFAULTS["samples"])
    ap.add_argument("--settle-interval-s", type=float, default=SETTLE_DEFAULTS["interval_s"])
    args = ap.parse_args(argv)

    out = Path(args.out)
    if out.is_absolute() or ".." in out.parts:
        raise SystemExit("--out must be a relative path inside the repository")
    if out.exists():
        raise SystemExit(f"{out} exists")
    if args.interval_ms <= 0 or args.duration_s <= 0 or (args.duration_s * 1000) % args.interval_ms:
        raise SystemExit("--duration-s must be a whole number of intervals")
    n_slots = args.duration_s * 1000 // args.interval_ms
    interval = args.interval_ms / 1000
    settings = {k: getattr(args, k) for k in ("sessions", "prefixes", "turns", "facts", "max_tokens", "seed")}

    if args.settle_samples < 1 or args.settle_interval_s <= 0 or args.settle_max_s < 0:
        raise SystemExit("--settle-samples must be at least 1, --settle-interval-s positive "
                         "and --settle-max-s not negative")
    bounds = {"max_s": args.settle_max_s, "node_cpu_pct": args.settle_node_cpu, "load1": args.settle_load,
              "samples": args.settle_samples, "interval_s": args.settle_interval_s}

    kube = Kube(args.context, args.namespace)
    # Wait for a settled host, then go on either way; capture.json says which.
    settle = settle_wait(lambda: json.loads(kube.run("get", "pods", "-l", args.selector, "-o", "json")),
                         args.node, bounds)
    print(settle_line(settle), file=sys.stderr)
    pod_obj = ready_pod(json.loads(kube.run("get", "pods", "-l", args.selector, "-o", "json")))
    pod = pod_obj["metadata"]["name"]
    before = identity(pod_obj)
    harness = git_head()  # before the capture writes its own files into bench/
    salt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    stop, warm = threading.Event(), threading.Event()
    log: list[dict] = []
    thread = None
    host = {"idle": {}, "load": {}}  # per phase: the host at its start and end
    with kube.port_forward(f"pod/{pod}", HTTP_PORT, args.namespace) as port:
        conn = GatewayLikeConnection("127.0.0.1", port, timeout=SCRAPE_TIMEOUT_S)
        try:
            host["idle"]["start"] = host_record(args.node)
            if busy(scrape(conn)["body"]):
                raise SystemExit("the engine is not idle")
            # Every scrape's request is checked in scrape(); this one is recorded.
            request = parse_request(conn.last_request)
            idle_started = datetime.now(timezone.utc).isoformat(timespec="seconds")
            idle = run_phase(lambda: scrape(conn), n_slots, interval)
            host["idle"]["end"] = host_record(args.node)
            # Close the connection: it would sit idle while the replay warms
            # up, longer than the engine keeps an idle connection open (5 s).
            # The load phase's first scrape then opens a new one, marked
            # new_connection.
            conn.close()

            thread = threading.Thread(target=replay, args=(port, args.model, settings, salt, stop, warm, log),
                                      daemon=True)
            thread.start()
            if not warm.wait(args.lead_timeout_s):
                raise SystemExit(f"the replay finished no request in {args.lead_timeout_s} s: {log[-1:]}")
            host["load"]["start"] = host_record(args.node)
            load_started = datetime.now(timezone.utc).isoformat(timespec="seconds")
            w0 = time.perf_counter()
            load = run_phase(lambda: scrape(conn), n_slots, interval)
            w1 = time.perf_counter()
            host["load"]["end"] = host_record(args.node)
            connections_opened = conn.connections_opened
        finally:
            stop.set()
            if thread is not None:
                thread.join(timeout=125)  # longer than send_chat's 120 s timeout
            conn.close()
    after = identity(kube.pod_json(pod))

    if thread.is_alive():
        raise SystemExit("the replay did not stop")
    failed = [r for r in log if r["status"] != 200]
    if failed:
        raise SystemExit(f"{len(failed)} replay requests failed: {failed[:3]}")
    if not same_engine(before, after):
        raise SystemExit(f"the engine changed during the capture: {before} -> {after}")
    check_phases(idle, load)

    load_meta = phase_meta(load, load_started)
    load_meta["replay"] = {"sent": len(log), "ok": sum(1 for r in log if r["status"] == 200),
                           "finished_in_window": sum(1 for r in log if w0 <= r["end"] <= w1)}
    meta = {
        "pod": f"{args.namespace}/{pod}", "selector": args.selector, "model": args.model,
        "image": before["image"], "image_id": before["image_id"], "restart_count": before["restart_count"],
        "started_at": before["started_at"],
        "interval_ms": args.interval_ms, "duration_s": args.duration_s, "slots": n_slots,
        "request": request_meta(request),
        "connections_opened": connections_opened,
        "path": "kubectl port-forward to pod port 8000, the connection kept alive",
        "settle": settle,
        "phases": {"idle": {**phase_meta(idle, idle_started), "host": host["idle"]},
                   "load": {**load_meta, "host": host["load"]}},
        "replay": {**settings, "concurrency": 1, "salt": salt},
        "harness": harness,
    }
    hits = privacy_hits({"idle": idle, "load": load}, meta)
    if hits:
        raise SystemExit(f"found what could name this machine, nothing written: {hits[:5]}")

    out.mkdir(parents=True)
    write_phase(out / "idle.jsonl.xz", idle)
    write_phase(out / "load.jsonl.xz", load)
    load_cap = captured(load)
    (out / "payload-load.txt").write_bytes(load_cap[max(load_cap)]["body"].encode("utf-8"))
    meta["files"] = {name: sha256_file(out / name) for name in CAPTURE_FILES}
    (out / "capture.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps({k: v for k, v in meta.items() if k != "request"}, indent=2))


if __name__ == "__main__":
    main()
