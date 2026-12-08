"""The eviction scenarios of docs/design.md, section 5.10: evict and evict-reset.

The engines must run cluster/vllm-evict (64 KV blocks each, development
endpoints on) and the gateway cluster/aibrix-kvsync-blend-v5:
    kubectl apply -k cluster/vllm-evict
    kubectl apply -k cluster/aibrix-kvsync-blend-v5 --server-side --force-conflicts
A run then:
  1. recreates both engine pods (empty caches) and waits until the gateway has
     subscribed to them;
  2. starts the subscriber (harness/subscriber.py) on both engines;
  3. builds and tokenizes every prompt of the run (no prompt whose token count
     is a multiple of the block size);
  4. warms K prefixes through the gateway, each twice;
  5. evict: sends short prompts straight to the victim's engine until the
     stopping rule holds; evict-reset: resets the victim's prefix cache;
  6. probes each prefix once through the gateway;
  7. writes the run file, with the result and validity rows (harness/evictcheck.py).
Before every request (and the reset) it waits for a quiet event stream and
checks that the subscriber has every batch the engines have sent.

Usage:
    uv run python -m harness.evict evict --seed 0 --out runs/evict
    uv run python -m harness.evict evict-reset --seed 0 --out runs/evict
    uv run python -m harness.evict table runs/evict/*.jsonl
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.request
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

from harness import blackout, evictcheck
from harness.cluster import Kube, local_image_id
from harness.replay import REPO, attach_gateway_views, gateway_port, run_meta, send_chat, write_run
from harness.scenario import pick_victim
from harness.subscriber import Subscribers
from harness.verify import config_problems
from harness.workload import Session, shared_prefix

DEPLOYMENT = "vllm-smollm2"
OVERRIDE = "num_gpu_blocks_override=64"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _post(port: int, path: str, body: dict | None, timeout: float = 60.0) -> dict:
    data = json.dumps(body).encode() if body is not None else b""
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def tokenize(port: int, model: str, messages: list[dict]) -> list[int]:
    """The engine's own tokenization of a chat request (it schedules nothing)."""
    return _post(port, "/tokenize", {"model": model, "messages": messages})["tokens"]


def fix_length(session: Session, port: int, model: str, block_size: int) -> list[int]:
    """Tokenize turn 0, lengthening the question one word at a time while its
    token count is a multiple of the block size: vLLM never reuses the last
    block of such a prompt (section 5.10)."""
    for _ in range(8):
        tokens = tokenize(port, model, session.messages_for_turn(0))
        if len(tokens) % block_size:
            return tokens
        session.user_messages[0] += " please"
    raise RuntimeError(f"could not move session {session.session_id} off a multiple of {block_size}")


def build_prompts(seed: int, kind: str, k: int, facts: int, fill_facts: int, max_fills: int):
    salt = f"{kind}-seed{seed}"
    rng = random.Random(f"{salt}-questions")

    def question(n: int) -> str:
        return f"Session {n}, question 0: which shelf holds record {rng.randint(10, 999)}?"

    warm = [Session(i, i, shared_prefix(i, facts, salt), [question(i)]) for i in range(k)]
    probe = [Session(100 + i, i, shared_prefix(i, facts, salt), [question(100 + i)]) for i in range(k)]
    fill = [Session(1000 + j, 1000 + j, shared_prefix(1000 + j, fill_facts, salt), [question(1000 + j)])
            for j in range(max_fills)]
    return warm, probe, fill


# The AIBrix commit the gateway must be built from (cluster/up.sh, docs/design.md
# section 5.9, P1). The checkout in ../aibrix may be elsewhere, so it is not used.
PINNED_COMMIT = "1d3b1b005a06f3c548f672aee8a400a1054dbc0d"


def gateway_image_problems(cfg: dict) -> list[str]:
    """The running gateway's image is the local build of the pinned commit."""
    want = local_image_id(f"aibrix/gateway-plugins:{PINNED_COMMIT}")
    got = (cfg.get("image_id") or "").rsplit("@", 1)[-1]
    if not want or want.rsplit(":", 1)[-1] != got.rsplit(":", 1)[-1]:
        return [f"gateway image {got[:19]} is not the build of {PINNED_COMMIT[:12]} ({want})"]
    return []


class Runner:
    def __init__(self, args):
        self.args = args
        self.kube = Kube(args.context)
        self.records: list[dict] = []
        self.last_reply = time.monotonic()
        self.pods: list[str] = []

    # -- setup ----------------------------------------------------------------

    def recreate_engines(self) -> list[str]:
        before = [p.uid for p in self.kube.pods(self.args.engine_selector)]
        self.kube.run("rollout", "restart", f"deployment/{DEPLOYMENT}")
        self.kube.run("rollout", "status", "--timeout=20m", f"deployment/{DEPLOYMENT}")
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            pods = self.kube.pods(self.args.engine_selector)
            if len(pods) == 2 and not set(p.uid for p in pods) & set(before):
                ready = all(any(c["type"] == "Ready" and c["status"] == "True"
                                for c in self.kube.pod_json(p.name)["status"].get("conditions", []))
                            for p in pods)
                if ready:
                    return before
            time.sleep(2)
        raise RuntimeError("engine pods were not recreated and Ready in time")

    def engine_setup_lines(self) -> dict[str, list[str]]:
        """Per engine pod, the evidence that its KV cache has the run's size:
        the override line of its log. Empty for a pod without it."""
        return {p: [l for l in self.kube.run("logs", p, "-c", "vllm").splitlines() if OVERRIDE in l][:1]
                for p in self.pods}

    def reset_engine(self, pod: str, port: int) -> tuple[bool, str | None]:
        """Reset the pod's engine's prefix cache through its forwarded port 8000.
        Returns whether vLLM answered success, and the error if any."""
        try:
            return bool(_post(port, "/reset_prefix_cache", None).get("success")), None
        except Exception as e:  # recorded; the run is then invalid
            return False, f"{type(e).__name__}: {e}"

    def wait_subscribed(self, since: str, pods: list[str], timeout_s: float = 120) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            facts = evictcheck.log_facts(self.kube.gateway_logs(since), pods)
            if all(p in facts["subscribed"] for p in pods) and \
                    all(any(x["pod"] == p for x in facts["replayed"]) for p in pods):
                return
            time.sleep(2)
        raise RuntimeError("the gateway did not subscribe to both engines in time")

    # -- requests -------------------------------------------------------------

    def send(self, subs: Subscribers, port: int, session: Session, tokens: list[int], phase: str, via: str,
             served_by: str | None = None) -> dict:
        fetched = subs.settle(self.last_reply, self.args.quiet_s)
        sub = subs.snapshot(tokens, self.block_size)
        before = {p: self.kube.engine_counters(p) for p in self.pods}
        sent = _now()
        res = send_chat(port, self.args.model, session.messages_for_turn(0), self.args.max_tokens)
        self.last_reply = time.monotonic()
        after = {p: self.kube.engine_counters(p) for p in self.pods}
        deltas = {p: {"query_tokens": after[p]["vllm:prefix_cache_queries_total"] - before[p]["vllm:prefix_cache_queries_total"],
                      "hit_tokens": after[p]["vllm:prefix_cache_hits_total"] - before[p]["vllm:prefix_cache_hits_total"]}
                  for p in self.pods}
        rec = {"type": "request", "index": len(self.records), "phase": phase, "via": via,
               "session": session.session_id, "turn": 0, "prefix_id": session.prefix_id, **res,
               "served_by": res["target_pod"] if via == "gateway" else served_by,
               "token_count": len(tokens), "token_ids": tokens, "sub": sub,
               "settle_fetched": {p: v for p, v in fetched.items() if v}, "sent_utc": sent, "engines": deltas}
        self.records.append(rec)
        print(f"{rec['index']:3d} {phase:5s} p{session.prefix_id} {res['status']} -> {rec['served_by']} "
              f"prompt={res['prompt_tokens']} cached={res['cached_tokens']} "
              f"h={ {p[-5:]: v['h'] for p, v in sub.items()} }", flush=True)
        return rec

    # -- the run --------------------------------------------------------------

    def run(self) -> int:
        """Run the scenario. Whatever happens, the run file is written: an
        exception becomes an invalid run with the rows gathered so far."""
        a = self.args
        started = datetime.now(timezone.utc)
        since = started.isoformat(timespec="seconds")
        run: dict = {"type": "run", "kind": a.kind, "started_utc": since,
                     "args": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(a).items()}}
        sub_rows: list[dict] = []
        aborted = None
        try:
            uids_before = self.recreate_engines()
            engines = self.kube.pods(a.engine_selector)
            self.pods = [p.name for p in engines]
            override_lines = self.engine_setup_lines()
            self.wait_subscribed(since, self.pods)
            run = run_meta(self.kube, engines, a, started, a.kind)
            run.update(pinned_commit=PINNED_COMMIT, engine_uids_before=uids_before,
                       engine_override_lines=override_lines,
                       gateway_problems=config_problems(run["gateway_config"])
                       + gateway_image_problems(run["gateway_config"]),
                       snapshot_start=self.kube.cluster_snapshot(a.engine_selector))
            self.block_size = run["block_size"]
            sub_rows = self.scenario(run)
        except Exception as e:  # kept as an invalid run
            aborted = f"{type(e).__name__}: {e}"
            print(f"\nrun aborted: {aborted}", flush=True)
        return self.finish(run, sub_rows, started, since, aborted)

    def scenario(self, run: dict) -> list[dict]:
        a = self.args
        with ExitStack() as stack:
            gw, eng, subs = self.open_ports(stack)
            p = self.prepare_prompts(run, eng)
            victim, victim_prefixes = self.warm_phase(run, subs, gw, p)
            if a.kind == "evict":
                self.fill_phase(run, subs, eng, p, victim, victim_prefixes)
            else:
                subs.settle(self.last_reply, a.quiet_s)
                run["reset_utc"] = _now()
                ok, error = self.reset_engine(victim, eng[victim])
                if error:
                    run["reset_error"] = error
                if ok:
                    subs.by_pod[victim].clear("reset by the harness")
                run["reset_ok"] = ok
                print(f"\n-- reset {victim}: success={ok}; waiting {a.reset_wait_s} s --", flush=True)
                time.sleep(a.reset_wait_s)
            self.probe_phase(run, subs, gw, p)
            return subs.rows()

    # -- the steps of a scenario, shared with harness/lost.py ----------------------

    def open_ports(self, stack: ExitStack):
        """The gateway's port, each engine's port 8000, and the subscriber."""
        gw = stack.enter_context(gateway_port(self.kube))
        eng = {p: stack.enter_context(self.kube.port_forward(f"pod/{p}", 8000, "default")) for p in self.pods}
        subs = stack.enter_context(Subscribers(self.kube, self.pods))
        self.subs = subs
        return gw, eng, subs

    def prepare_prompts(self, run: dict, eng: dict, extra_fills: int = 0) -> dict:
        """Build and tokenize every prompt of the run before its first request."""
        a = self.args
        warm, probe, fill = build_prompts(a.seed, a.kind, a.prefixes, a.facts, a.fill_facts,
                                          a.max_fills + extra_fills)
        tok_port = eng[self.pods[0]]
        sessions = warm + probe + (fill if a.kind != "evict-reset" else [])
        tokens = {s.session_id: fix_length(s, tok_port, a.model, self.block_size) for s in sessions}
        shared = {str(w.prefix_id): evictcheck.shared_blocks(tokens[w.session_id], tokens[p.session_id],
                                                             self.block_size)
                  for w, p in zip(warm, probe)}
        run["shared_blocks"] = shared
        return {"warm": warm, "probe": probe, "fill": fill, "tokens": tokens, "shared": shared}

    def warm_phase(self, run: dict, subs: Subscribers, gw: int, p: dict) -> tuple[str, list[int]]:
        """Each prefix twice through the gateway; the victim holds the most."""
        a = self.args
        by_prefix = {s.prefix_id: s for s in p["warm"]}
        print("\n-- warm --", flush=True)
        order = [s.prefix_id for s in p["warm"]]
        random.Random(f"warm-order-{a.seed}").shuffle(order)
        for pid in order:
            for _ in range(2):
                self.send(subs, gw, by_prefix[pid], p["tokens"][by_prefix[pid].session_id], "warm", "gateway")
        holders = {r["prefix_id"]: r["served_by"] for r in self.records
                   if r["phase"] == "warm" and r["status"] == 200}
        victim = pick_victim(holders)
        victim_prefixes = sorted(q for q, pod in holders.items() if pod == victim)
        run.update(victim=victim, victim_prefixes=victim_prefixes,
                   holders={str(k): v for k, v in holders.items()})
        print(f"\n-- victim {victim} holds prefixes {victim_prefixes} --", flush=True)
        return victim, victim_prefixes

    def fill_phase(self, run: dict, subs: Subscribers, eng: dict, p: dict, victim: str,
                   victim_prefixes: list[int]) -> None:
        """Short prompts straight to the victim until the stopping rule holds."""
        a = self.args
        probe_by_prefix = {s.prefix_id: s for s in p["probe"]}
        stop, n = False, 0
        for s in p["fill"][: a.max_fills]:
            self.send(subs, eng[victim], s, p["tokens"][s.session_id], "fill", "engine", served_by=victim)
            n += 1
            subs.settle(self.last_reply, a.quiet_s)
            h = {pid: subs.by_pod[victim].held_blocks(p["tokens"][probe_by_prefix[pid].session_id], self.block_size)
                 for pid in victim_prefixes}
            print(f"     after fill {n}: h on victim {h}", flush=True)
            if evictcheck.stop_reached(h, {pid: p["shared"][str(pid)] for pid in victim_prefixes}):
                stop = True
                break
        run.update(fills=n, stop_reached=stop)

    def probe_phase(self, run: dict, subs: Subscribers, gw: int, p: dict) -> None:
        """Each prefix once through the gateway, in a seed-shuffled order."""
        a = self.args
        probe_by_prefix = {s.prefix_id: s for s in p["probe"]}
        print("\n-- probe --", flush=True)
        porder = [s.prefix_id for s in p["probe"]]
        random.Random(f"probe-order-{a.seed}").shuffle(porder)
        for pid in porder:
            s = probe_by_prefix[pid]
            self.send(subs, gw, s, p["tokens"][s.session_id], "probe", "gateway")
        subs.settle(self.last_reply, a.quiet_s)
        run["quiet_timeouts"] = subs.quiet_timeouts

    def checks(self, run: dict, sub_rows: list[dict], lines: list[str], end: dict) -> tuple[dict, list[str]]:
        """The run's result row and its validity problems (section 5.10)."""
        a = self.args
        result = evictcheck.result(run, self.records, sub_rows, lines, self.block_size, self.pods)
        if a.kind == "evict-reset":
            victim_sub = next(s for s in sub_rows if s["pod"] == run["victim"])
            result["all_blocks_cleared_seqs"] = [b["seq"] for b in victim_sub["batches"]
                                                 if any(e["type"] == "AllBlocksCleared" for e in b["events"])]
            result["first_probe_to_victim"] = next((r["index"] for r in self.records if r["phase"] == "probe"
                                                    and r["served_by"] == run["victim"]), None)
        return result, evictcheck.validity(run, self.records, sub_rows, lines, end, self.block_size, self.pods)

    def finish(self, run: dict, sub_rows: list[dict], started: datetime, since: str, aborted: str | None) -> int:
        a = self.args
        if not sub_rows and getattr(self, "subs", None) is not None:
            sub_rows = self.subs.rows()
        rows: list[dict] = [run, *sub_rows, *self.records]
        problems: list[str] = [f"aborted: {aborted}"] if aborted else []
        lines: list[str] = []
        try:
            end = self.kube.cluster_snapshot(a.engine_selector)
            gateway_records = [r for r in self.records if r["via"] == "gateway"]
            run["requests_without_gateway_record"] = attach_gateway_views(self.kube, gateway_records, since)
            for r in self.records:
                r.setdefault("gateway", [])
            lines = self.kube.gateway_logs(since)
            if not aborted:
                result, invalid = self.checks(run, sub_rows, lines, end)
                rows.append(result)
                problems += invalid
        except Exception as e:  # the checks themselves failed: the run is invalid
            end = {}
            problems.append(f"checks failed: {type(e).__name__}: {e}")
        rows.append({"type": "verification", "valid": not problems, "problems": problems, "snapshot_end": end})
        path = write_run(a.out, started, a.kind, rows)
        self.path = path
        log_path = path.with_suffix(".gateway.log")
        log_path.write_text("\n".join(lines) + "\n")
        counts = next((r["counts"] for r in rows if r.get("type") in ("evict_result", "lost_result")), None)
        print(f"\nresult: {json.dumps(counts)}")
        print(f"valid={not problems} problems={problems}")
        print(f"wrote {path} and {log_path.name}")
        return 0 if not problems else 1


def table(paths: list[Path]) -> str:
    """One markdown row per run file, from its result and verification rows.
    The counts of an invalid run are left out: section 5.10 classifies nothing then."""
    cols = ["file", "kind", "seed", "valid", "victim", "victim prefixes", "fills (stop)", "types 1-2",
            "view, victim pod", "view, control pod", "mis-routes", "lag", "unclassified", "victim groups",
            "reset: first probe to victim, AllBlocksCleared seq", "problems"]
    rows = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for p in paths:
        data = [json.loads(line) for line in p.read_text().splitlines()]
        run = next(d for d in data if d["type"] == "run")
        res = next((d for d in data if d["type"] == "evict_result"), {"counts": {}})
        ver = next((d for d in data if d["type"] == "verification"), {})
        valid = bool(ver.get("valid"))
        c = res["counts"] if valid else {}
        fills = f"{run.get('fills', '-')} ({run.get('stop_reached', '-')})" if run["kind"] == "evict" else "-"
        reset = (f"{res.get('first_probe_to_victim')}, {res.get('all_blocks_cleared_seqs')}"
                 if run["kind"] == "evict-reset" else "-")
        prefixes = f"{len(run.get('victim_prefixes') or [])}" + (" (no control)" if res.get("no_control") else "")
        cells = [p.name, run["kind"], run["args"]["seed"], valid, (run.get("victim") or "")[-5:], prefixes, fills,
                 c.get("type"), c.get("view_victim_pod"), c.get("view_control_pod"), c.get("misroute"),
                 c.get("lag"), c.get("unclassified"), c.get("group"), reset, "; ".join(ver.get("problems") or [])]
        rows.append("| " + " | ".join("-" if v is None else str(v) for v in cells) + " |")
    return "\n".join(rows)


def parser(kinds: tuple[str, ...] = ("evict", "evict-reset"), description: str | None = None,
           out: Path = REPO / "runs" / "evict") -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=description or __doc__.split("\n\n")[0])
    ap.add_argument("kind", choices=[*kinds, "table"])
    ap.add_argument("files", nargs="*", type=Path, help="table: run files")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--prefixes", type=int, default=8)
    ap.add_argument("--facts", type=int, default=40, help="sentences in each warmed system prompt")
    ap.add_argument("--fill-facts", type=int, default=13, help="sentences in each fill system prompt")
    ap.add_argument("--max-fills", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=16)
    ap.add_argument("--quiet-s", type=float, default=0.5)
    ap.add_argument("--reset-wait-s", type=float, default=10.0)
    ap.add_argument("--model", default="smollm2-135m")
    ap.add_argument("--engine-selector", default="app=vllm-smollm2")
    ap.add_argument("--context", default="kind-aibrix-rf")
    ap.add_argument("--out", type=Path, default=out)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.kind == "table":
        print(table(args.files))
        return 0
    blackout.exit_on_sigterm()
    return Runner(args).run()


if __name__ == "__main__":
    sys.exit(main())
