"""vLLM engines on Modal GPUs, reachable from the laptop's cluster through TCP
tunnels (docs/design.md, section 5.9, P4a (a)).

Each engine runs in its own Modal container with one GPU. The container exposes
three ports through modal.forward(port, unencrypted=True): HTTP (8000), the KV
event PUB socket (5557) and its replay socket (5558). The tunnels' public
host:port pairs are published in a modal.Dict, from which the laptop builds a
stand-in pod per engine (harness/modal_spike.py).

With proxy on (the default), vLLM listens on 127.0.0.1:8001 and port 8000 is
an allow-list proxy (harness/allowproxy.py), so that nothing outside the paths
the gateway and the harness use is reachable through the public tunnel; with
dev_reset, vLLM runs in development mode for /reset_prefix_cache
(docs/design.md, section 5.12, V-C).

The container also takes commands through the same Dict:
- "kill": kill vLLM's whole process group (the container stays; vLLM starts again);
- "reset": POST /reset_prefix_cache to vLLM on localhost (needs dev_reset); the
  reply is put in the Dict under "<name>:reset";
- "stop": stop vLLM and end the container.
A vLLM that exits without being told to is started again at most three times in
a row; then the container ends, so a crash loop does not keep a GPU busy.

The tunnels are unencrypted and public for as long as the container runs, and
vLLM's ZMQ sockets have no authentication: containers are started only for a
run, stopped at its end, and bounded by the function's timeout.
"""

from __future__ import annotations

import json
import time

import modal

APP = modal.App("arf-engines")
# vLLM 0.34.0's image is built on CUDA 13.0; Modal's hosts have driver 610.57.04
# with CUDA 13.3 (modal.com/docs/guide/cuda, read 2026-12-07). Modal expects
# `python` on PATH in a registry image; the vLLM image installs python3. The
# image is pinned by digest, as in harness/modal_ttft.py; the spike ran the tag.
IMAGE_REF = "vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1"
IMAGE = (modal.Image.from_registry(IMAGE_REF)
         .entrypoint([])
         .run_commands("ln -sf \"$(command -v python3)\" /usr/local/bin/python")
         .add_local_python_source("harness"))
STATE = modal.Dict.from_name("arf-engine-state", create_if_missing=True)
# Long enough for a session of the validation (section 5.12): about 15 runs of
# a few minutes each, with the engines' start-ups. The session starts no run
# with less than 25 minutes of it left (harness/modal_validate.py).
TIMEOUT_S = 180 * 60
MAX_UNASKED_RESTARTS = 3

KV_EVENTS = {"enable_kv_cache_events": True, "publisher": "zmq",
             "endpoint": "tcp://*:5557", "replay_endpoint": "tcp://*:5558"}


VLLM_PORT_BEHIND_PROXY = 8001


def vllm_args(model: str, served_name: str, max_model_len: int, extra: list[str], revision: str | None = None,
              proxy: bool = False) -> list[str]:
    where = ["--host", "127.0.0.1", "--port", str(VLLM_PORT_BEHIND_PROXY)] if proxy else ["--port", "8000"]
    return ["vllm", "serve", model, *(["--revision", revision] if revision else []),
            "--served-model-name", served_name, *where,
            "--max-model-len", str(max_model_len), "--kv-events-config", json.dumps(KV_EVENTS),
            "--enable-prompt-tokens-details", *extra]


def reset_on_localhost(port: int = VLLM_PORT_BEHIND_PROXY) -> dict:
    """POST /reset_prefix_cache to vLLM; the reply, or the error."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(f"http://127.0.0.1:{port}/reset_prefix_cache", data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return {"status": r.status, "reply": r.read().decode(errors="replace")[:500]}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "reply": e.read().decode(errors="replace")[:500]}
    except Exception as e:  # recorded; the harness treats it as a failed reset
        return {"status": None, "error": f"{type(e).__name__}: {e}"}


@APP.function(image=IMAGE, gpu="L4", timeout=TIMEOUT_S)
def serve(name: str, model: str, served_name: str, max_model_len: int = 2048, extra: list[str] | None = None,
          revision: str | None = None, dev_reset: bool = False, proxy: bool = True) -> dict:
    """Run one engine until told to stop. Returns what happened to it."""
    import os
    import signal
    import subprocess

    from harness.allowproxy import AllowProxy

    if dev_reset and not proxy:
        raise ValueError("development mode only behind the allow-list proxy")
    args = vllm_args(model, served_name, max_model_len, extra or [], revision, proxy)
    env = {**os.environ, **({"VLLM_SERVER_DEV_MODE": "1"} if dev_reset else {})}
    events: list[dict] = []
    front = AllowProxy(8000, VLLM_PORT_BEHIND_PROXY).start() if proxy else None

    def start():
        return subprocess.Popen(args, start_new_session=True, env=env)  # its own process group

    def end(proc, sig) -> None:
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=30)

    gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
                         capture_output=True, text=True).stdout.strip()
    with modal.forward(8000, unencrypted=True) as http, \
            modal.forward(5557, unencrypted=True) as pub, \
            modal.forward(5558, unencrypted=True) as replay:
        STATE[name] = {"http": list(http.tcp_socket), "pub": list(pub.tcp_socket),
                       "replay": list(replay.tcp_socket), "gpu": gpu, "since": time.time(),
                       "restarts": 0, "unasked": 0, "args": args, "dev_reset": dev_reset, "proxy": proxy}
        proc = start()
        restarts = unasked = 0
        published = 0.0
        while True:
            command = STATE.pop(f"{name}:command", None)
            if command == "stop":
                end(proc, signal.SIGTERM)
                events.append({"t": time.time(), "event": "stopped"})
                break
            if command == "reset":
                reply = reset_on_localhost() if dev_reset else {"status": None, "error": "dev_reset is off"}
                reply["utc_s"] = time.time()
                STATE[f"{name}:reset"] = reply
                events.append({"t": time.time(), "event": "reset", **reply})
            exited = proc.poll() is not None
            if command == "kill" or exited:
                if command == "kill":
                    end(proc, signal.SIGKILL)
                    unasked = 0
                    events.append({"t": time.time(), "event": "killed"})
                else:
                    end(proc, signal.SIGKILL)  # whatever of its group is left
                    unasked += 1
                    events.append({"t": time.time(), "event": f"exited {proc.returncode}"})
                    if unasked > MAX_UNASKED_RESTARTS:
                        events.append({"t": time.time(), "event": "crash loop; container ends"})
                        break
                restarts += 1
                info = dict(STATE.get(name) or {})
                info.update(restarts=restarts, unasked=unasked, last_restart=time.time())
                STATE[name] = info
                proc = start()
            if front and time.monotonic() - published >= 10:
                published = time.monotonic()
                info = dict(STATE.get(name) or {})
                if info.get("proxy_stats") != front.stats():
                    info["proxy_stats"] = front.stats()
                    STATE[name] = info
            time.sleep(1)
    STATE.pop(name, None)
    if front:
        front.stop()
    return {"name": name, "gpu": gpu, "restarts": restarts, "events": events, "args": args,
            "proxy_stats": front.stats() if front else None}
