"""The cost of a wrong route (docs/design.md, section 5.11), run on Modal.

One container per GPU runs vLLM 0.34.0 with Qwen2.5-7B-Instruct and, inside the
same container, the client of harness/ttft.py against localhost. No tunnel is
opened. The function returns every timed request with the engine's settings,
and the laptop writes them to a run file, checks validity and builds the table
and figures.

Usage:
    uv run python -m harness.modal_ttft run --gpu L4 --out runs/ttft
    uv run python -m harness.modal_ttft run --gpu A100-80GB --out runs/ttft
    uv run python -m harness.modal_ttft report runs/ttft/<L4 run>.json runs/ttft/<A100 run>.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import modal

from harness import ttft

REPO = Path(__file__).resolve().parent.parent
MODEL = "Qwen/Qwen2.5-7B-Instruct"
REVISION = "a09a35458c702b33eeacc393d103063234e8bc28"  # huggingface.co, 2026-12-07
SERVED = "qwen2.5-7b"
IMAGE_REF = "vllm/vllm-openai:v0.34.0@sha256:20fdb089454afbb324efa4110a2c025ff7b27cc1a086e07aa580b18df8ad1ce1"
LENGTHS = (512, 1024, 2048, 4096, 8192)
PAIRS = 30
KV_EVENTS = {"enable_kv_cache_events": True, "publisher": "zmq",
             "endpoint": "tcp://*:5557", "replay_endpoint": "tcp://*:5558"}

APP = modal.App("arf-ttft")
IMAGE = (modal.Image.from_registry(IMAGE_REF)
         .entrypoint([])
         .run_commands("ln -sf \"$(command -v python3)\" /usr/local/bin/python")
         .add_local_python_source("harness"))
HF_CACHE = modal.Volume.from_name("arf-hf-cache", create_if_missing=True)


def engine_args() -> list[str]:
    return ["vllm", "serve", MODEL, "--revision", REVISION, "--served-model-name", SERVED, "--port", "8000",
            "--max-model-len", "10240", "--enable-prompt-tokens-details", "--enable-per-request-metrics",
            "--kv-events-config", json.dumps(KV_EVENTS)]


CPU, MEMORY_MIB = 8, 32768


def measure_in_container(gpu_label: str, lengths=LENGTHS, pairs=PAIRS, seed: int = 0, gap_s: float = 1.0) -> dict:
    """Start vLLM, check it, and time the requests of section 5.11. Returns what
    was measured even when something fails, with the reason and the engine log."""
    import re
    import subprocess
    import urllib.request

    run = {"gpu": ttft.smi(), "gpu_label": gpu_label, "cpu": CPU, "memory_mib": MEMORY_MIB,
           "engine_args": engine_args(), "image": IMAGE_REF, "model": MODEL, "revision": REVISION,
           "lengths": list(lengths), "pairs": pairs, "seed": seed, "gap_s": gap_s, "requests": [],
           "metrics_per_length": {}, "smi_per_length": {}}
    log = open("/tmp/vllm.log", "w")
    # Development mode serves /server_info, the engine's effective settings. No
    # tunnel is opened, so it is reachable only inside the container.
    env = {**os.environ, "VLLM_SERVER_DEV_MODE": "1"}
    proc = subprocess.Popen(engine_args(), stdout=log, stderr=subprocess.STDOUT, env=env)
    port = 8000
    try:
        t0 = time.monotonic()
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"vLLM exited {proc.returncode}")
            try:
                if urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=5).status == 200:
                    break
            except Exception:
                pass
            if time.monotonic() - t0 > 1800:
                raise RuntimeError("vLLM did not become healthy in 30 minutes")
            time.sleep(5)
        run["startup_s"] = round(time.monotonic() - t0, 1)
        try:
            HF_CACHE.commit()
        except Exception as e:  # recorded; the measurement does not depend on it
            run["volume_commit_error"] = f"{type(e).__name__}: {e}"
        text = ttft.get_text(port, "/metrics")
        info = dict(re.findall(r'(\w+)="([^"]*)"', next(
            (l for l in text.splitlines() if l.startswith("vllm:cache_config_info{")), "")))
        logtext = open("/tmp/vllm.log").read()
        settings = ttft.engine_settings(port)
        run.update(block_size=int(info.get("block_size", 0) or 0), num_gpu_blocks=info.get("num_gpu_blocks"),
                   cache_config_info=info, engine_settings=settings,
                   max_num_batched_tokens=settings.get("max_num_batched_tokens"),
                   attention_backend=sorted(set(re.findall(r"Using ([\w.]+) (?:attention )?backend", logtext))),
                   cpu_count=os.cpu_count())
        run["preflight_problems"] = ttft.preflight(port, SERVED, run, gpu_label)
        if run["preflight_problems"]:
            raise RuntimeError(f"preflight: {run['preflight_problems']}")
        ttft.run_lengths(port, SERVED, run, lengths, pairs, seed, gap_s)
    except Exception as e:  # what was measured is kept
        run["aborted"] = f"{type(e).__name__}: {e}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
        run["engine_log_tail"] = open("/tmp/vllm.log").read()[-6000:]
    return run


_COMMON = dict(image=IMAGE, cpu=CPU, memory=MEMORY_MIB, timeout=90 * 60, volumes={"/root/.cache/huggingface": HF_CACHE})


@APP.function(gpu="L4", **_COMMON)
def measure_l4(seed: int = 0) -> dict:
    return measure_in_container("L4", seed=seed)


@APP.function(gpu="A100-80GB", **_COMMON)
def measure_a100(seed: int = 0) -> dict:
    return measure_in_container("A100-80GB", seed=seed)


FUNCTIONS = {"L4": "measure_l4", "A100-80GB": "measure_a100"}


def run_on(gpu: str, out: Path, seed: int) -> Path:
    """Run one GPU's measurement. The raw result is written before anything is
    computed from it, so that nothing paid for is lost to a later error."""
    started = datetime.now(timezone.utc)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{started.strftime('%Y%m%dT%H%M%SZ')}-ttft-{gpu}.json"
    from harness.replay import harness_commit  # local only: the container does not need it
    result: dict = {"gpu_label": gpu, "started_utc": started.isoformat(timespec="seconds"),
                    "harness": harness_commit()}
    try:
        with modal.enable_output(), APP.run():
            print(f"Modal app {APP.app_id}; if this script dies: uv run modal app stop {APP.app_id}", flush=True)
            result["app_id"] = APP.app_id
            result.update(globals()[FUNCTIONS[gpu]].remote(seed=seed))
    except BaseException as e:  # kept as an invalid run
        result["aborted"] = f"{type(e).__name__}: {e}"
    result["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    path.write_text(json.dumps(result, indent=1))
    for key, default in (("requests", []), ("lengths", list(LENGTHS)), ("pairs", PAIRS)):
        result.setdefault(key, default)
    try:
        result["problems"] = ([f"aborted: {result['aborted']}"] if result.get("aborted") else []) \
            + ttft.validity(result, gpu)
        result["summary"] = ttft.summarize(result)
    except Exception as e:  # the raw result is already on disk
        result["problems"] = result.get("problems", []) + [f"checks failed: {type(e).__name__}: {e}"]
        result.setdefault("summary", [])
    path.write_text(json.dumps(result, indent=1))
    print(f"valid={not result['problems']} problems={result['problems'][:5]}\nwrote {path}")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--gpu", choices=sorted(FUNCTIONS), required=True)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--out", type=Path, default=REPO / "runs" / "ttft")
    rep = sub.add_parser("report")
    rep.add_argument("files", nargs="+", type=Path)
    rep.add_argument("--figures", type=str, default=None, help="path prefix for the two PNG figures")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        path = run_on(a.gpu, a.out, a.seed)
        return 0 if not json.loads(path.read_text())["problems"] else 1
    runs = [json.loads(p.read_text()) for p in a.files]
    print(ttft.table(runs))
    if a.figures:
        for p in ttft.figures(runs, a.figures):
            print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
