"""vLLM engines on Modal GPUs, reachable from the laptop's cluster through TCP
tunnels (docs/design.md, section 5.9, P4a (a)).

Each engine runs in its own Modal container with one GPU. The container exposes
three ports through modal.forward(port, unencrypted=True): HTTP (8000), the KV
event PUB socket (5557) and its replay socket (5558). The tunnels' public
host:port pairs are published in a modal.Dict, from which the laptop builds a
stand-in pod per engine (harness/modal_spike.py).

The container also takes commands through the same Dict:
- "kill": kill vLLM's whole process group (the container stays; vLLM starts again);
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
# `python` on PATH in a registry image; the vLLM image installs python3.
IMAGE = (modal.Image.from_registry("vllm/vllm-openai:v0.34.0")
         .entrypoint([])
         .run_commands("ln -sf \"$(command -v python3)\" /usr/local/bin/python"))
STATE = modal.Dict.from_name("arf-engine-state", create_if_missing=True)
TIMEOUT_S = 100 * 60
MAX_UNASKED_RESTARTS = 3

KV_EVENTS = {"enable_kv_cache_events": True, "publisher": "zmq",
             "endpoint": "tcp://*:5557", "replay_endpoint": "tcp://*:5558"}


def vllm_args(model: str, served_name: str, max_model_len: int, extra: list[str]) -> list[str]:
    return ["vllm", "serve", model, "--served-model-name", served_name, "--port", "8000",
            "--max-model-len", str(max_model_len), "--kv-events-config", json.dumps(KV_EVENTS),
            "--enable-prompt-tokens-details", *extra]


@APP.function(image=IMAGE, gpu="L4", timeout=TIMEOUT_S)
def serve(name: str, model: str, served_name: str, max_model_len: int = 2048, extra: list[str] | None = None) -> dict:
    """Run one engine until told to stop. Returns what happened to it."""
    import os
    import signal
    import subprocess

    args = vllm_args(model, served_name, max_model_len, extra or [])
    events: list[dict] = []

    def start():
        return subprocess.Popen(args, start_new_session=True)  # its own process group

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
                       "restarts": 0, "unasked": 0}
        proc = start()
        restarts = unasked = 0
        while True:
            command = STATE.pop(f"{name}:command", None)
            if command == "stop":
                end(proc, signal.SIGTERM)
                events.append({"t": time.time(), "event": "stopped"})
                break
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
            time.sleep(1)
    STATE.pop(name, None)
    return {"name": name, "gpu": gpu, "restarts": restarts, "events": events}
