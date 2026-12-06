"""Run one arm of the #3728 verification (docs/design.md, section 5.7).

The gateway must already run the arm's image with the verification's
configuration:
    kubectl apply -k cluster/aibrix-kvsync-blend-v5 --server-side --force-conflicts
    cluster/gateway-image.sh <tag>
The arm then:
  1. recreates both engine pods of cluster/vllm (empty caches, restart back-off from zero);
  2. runs V1, V2, V4, V5, V6, V7 on them, seeds 0, 1, 2 each;
  3. switches to cluster/vllm-sidecar for V8, and back;
  4. switches to cluster/vllm-stormservice for V3, and back.
A run that fails or whose verification row is not valid is kept, and the
scenario is repeated with the next seed (3, then 4), at most twice. Each run
and its outcome are listed in <out>/arm.jsonl.

Usage:
    uv run python -m harness.arm --gateway-image <tag> --out runs/arm-b
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from harness.cluster import Kube
from harness.verify import config_problems

REPO = Path(__file__).resolve().parent.parent
SEEDS = (0, 1, 2)
SPARE_SEEDS = (3, 4)
ENGINES = "app=vllm-smollm2"
STORMSERVICE_ENGINES = "app=vllm-smollm2-ss"

# (label, scenario arguments, engine setup), in the order of section 5.7.
SCENARIOS = [
    ("V1", ["restart_container"], "vllm"),
    ("V2", ["crash_engine"], "vllm"),
    ("V4", ["burst"], "vllm"),
    ("V5", ["idle"], "vllm"),
    ("V6", ["load", "--rate", "2"], "vllm"),
    ("V7", ["pause_engine"], "vllm"),
    ("V8", ["restart_container", "--fault-container", "sidecar"], "sidecar"),
    ("V3", ["inplace_image_update", "--engine-selector", STORMSERVICE_ENGINES], "stormservice"),
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sh(*cmd: str) -> None:
    print(f"$ {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True, cwd=REPO)


def kubectl(context: str, *args: str) -> None:
    sh("kubectl", "--context", context, "-n", "default", *args)


def run_validity(path: Path | None) -> tuple[bool, str]:
    """Whether a run file has a valid verification row, and why not."""
    if path is None:
        return False, "no run file"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    v = next((r for r in rows if r.get("type") == "verification"), None)
    if v is None:
        return False, "no verification row"
    if v["valid"]:
        return True, ""
    return False, "; ".join(([] if v.get("checks_ok") else ["scenario checks failed"]) + v.get("problems", []))


def seeds_to_run(outcomes: list[bool]) -> list[int]:
    """The seeds a scenario still needs, given the validity of the runs so far
    (in order: seeds 0, 1, 2, then spares)."""
    invalid = outcomes.count(False)
    planned = list(SEEDS) + list(SPARE_SEEDS[:min(invalid, len(SPARE_SEEDS))])
    return planned[len(outcomes):]


class Arm:
    def __init__(self, args):
        self.args = args
        self.out = args.out
        self.manifest = self.out / "arm.jsonl"
        self.context = args.context

    def check_gateway(self) -> None:
        """The gateway runs the arm's image with the configuration of section 5.7,
        which every run checks again (harness/verify.py, config_problems)."""
        cfg = Kube(self.context).gateway_config()
        image = f"aibrix/gateway-plugins:{self.args.gateway_image}"
        problems = ([] if cfg["image"] == image else [f"gateway runs {cfg['image']}"]) + config_problems(cfg)
        if problems:
            raise SystemExit(f"the gateway is not set up for this arm: {'; '.join(problems)}; "
                             f"expected {image} with cluster/aibrix-kvsync-blend-v5")

    def setup(self, engines: str) -> None:
        if engines == "vllm":
            kubectl(self.context, "rollout", "restart", "deployment/vllm-smollm2")
            kubectl(self.context, "rollout", "status", "--timeout=20m", "deployment/vllm-smollm2")
        elif engines == "sidecar":
            kubectl(self.context, "apply", "-k", "cluster/vllm-sidecar")
            kubectl(self.context, "rollout", "status", "--timeout=20m", "deployment/vllm-smollm2")
        elif engines == "stormservice":
            sh("cluster/vllm-stormservice/up.sh")

    def teardown(self, engines: str) -> None:
        if engines == "sidecar":
            kubectl(self.context, "apply", "-f", "cluster/vllm/vllm.yaml")
            kubectl(self.context, "rollout", "status", "--timeout=20m", "deployment/vllm-smollm2")
        elif engines == "stormservice":
            sh("cluster/vllm-stormservice/down.sh")

    def run_one(self, label: str, scenario: list[str], seed: int) -> dict:
        selector = STORMSERVICE_ENGINES if "--engine-selector" in scenario else ENGINES
        kubectl(self.context, "wait", "--for=condition=Ready", "pod", "-l", selector, "--timeout=20m")
        before = set(self.out.glob("*.jsonl"))
        cmd = ["uv", "run", "python", "-m", "harness.scenario", *scenario, "--seed", str(seed),
               "--gateway-image", self.args.gateway_image, "--ready-timeout-s", "900", "--out", str(self.out)]
        started = _now()
        print(f"\n######## {label} seed {seed}: {' '.join(cmd)}", flush=True)
        code = subprocess.run(cmd, cwd=REPO).returncode
        new = sorted(set(self.out.glob("*.jsonl")) - before - {self.manifest})
        path = new[-1] if new else None
        valid, why = run_validity(path)
        entry = {"label": label, "scenario": scenario, "seed": seed, "started_utc": started, "exit": code,
                 "file": path.name if path else None, "valid": valid, "why": why}
        with self.manifest.open("a") as f:
            f.write(json.dumps(entry) + "\n")
        print(f"######## {label} seed {seed}: exit {code}, valid {valid} {why}", flush=True)
        return entry

    def run(self) -> int:
        self.out.mkdir(parents=True, exist_ok=True)
        self.check_gateway()
        current = None
        for label, scenario, engines in SCENARIOS:
            if self.args.only and label not in self.args.only:
                continue
            if engines != current:
                if current:
                    self.teardown(current)
                self.setup(engines)
                current = engines
            outcomes: list[bool] = []
            while seeds := seeds_to_run(outcomes):
                outcomes.append(self.run_one(label, scenario, seeds[0])["valid"])
        if current:
            self.teardown(current)
        print(f"\nwrote {self.manifest}")
        return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--gateway-image", required=True, help="the arm's aibrix/gateway-plugins tag")
    ap.add_argument("--out", type=Path, required=True, help="directory for this arm's run files")
    ap.add_argument("--context", default="kind-aibrix-rf")
    ap.add_argument("--only", nargs="*", help="run only these scenarios (V1 ... V8)")
    return Arm(ap.parse_args(argv)).run()


if __name__ == "__main__":
    sys.exit(main())
