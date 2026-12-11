"""Summary of the validation on GPU engines (docs/design.md 5.12; WORKLOG.md,
2026-12-08, "Validation on GPU engines").

The nine runs of `uv run python -m harness.modal_validate runs --out
runs/gpu-validate` (restart, evict and evict-reset, seeds 0-2, two vLLM
engines on Modal L4 GPUs behind stand-in pods), and the nine laptop CPU runs
that `modal_validate table` compares them with. Every headline number is
computed here by the functions that reported it (harness.modal_validate's
read_rows, run_valid, kind_of, outcome and table), and kept only when it
equals what WORKLOG.md reports; otherwise the difference is recorded and the
number is left out. The WORKLOG lines are found by their text inside the
entry (common.Worklog) and cited at WORKLOG.md's commit, so entries added
above it change nothing.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from harness import modal_validate as mv
from harness.wrapup import common
from harness.wrapup.common import REPO, Stop, Worklog

EXPERIMENT = "gpu-validation"

GPU_RUNS = [
    "runs/gpu-validate/20261208T022121Z-scenario-modal_kill.jsonl",
    "runs/gpu-validate/20261208T022443Z-scenario-modal_kill.jsonl",
    "runs/gpu-validate/20261208T022800Z-scenario-modal_kill.jsonl",
    "runs/gpu-validate/20261208T022957Z-evict.jsonl",
    "runs/gpu-validate/20261208T023329Z-evict.jsonl",
    "runs/gpu-validate/20261208T023653Z-evict.jsonl",
    "runs/gpu-validate/20261208T024027Z-evict-reset.jsonl",
    "runs/gpu-validate/20261208T024320Z-evict-reset.jsonl",
    "runs/gpu-validate/20261208T024608Z-evict-reset.jsonl",
]
SESSION = "runs/gpu-validate/20261208T024909Z-gpu-session.json"
# The session's console log; read only for the engines' startup line with the vLLM version.
SESSION_LOG = "runs/gpu-validate/session.log"
ENGINE_START = "Initializing a V1 LLM engine (v"
# The start of the engine image's digest that WORKLOG gives (W_SETUP).
IMAGE_DIGEST = "20fdb089"
SAVED_TABLE = "runs/gpu-validate/table.md"
# The laptop runs WORKLOG's table compares with (its "--laptop <those files>").
LAPTOP_RUNS = [
    "runs/evict/20261207T214922Z-evict.jsonl",
    "runs/evict/20261207T215131Z-evict.jsonl",
    "runs/evict/20261207T215347Z-evict.jsonl",
    "runs/evict/20261207T215616Z-evict-reset.jsonl",
    "runs/evict/20261207T215817Z-evict-reset.jsonl",
    "runs/evict/20261207T220004Z-evict-reset.jsonl",
    "runs/arm-h2/20261206T065054Z-scenario-restart_container.jsonl",
    "runs/arm-h2/20261206T065159Z-scenario-restart_container.jsonl",
    "runs/arm-h2/20261206T065304Z-scenario-restart_container.jsonl",
]
RUN_FILES = GPU_RUNS + [SESSION, SESSION_LOG, SAVED_TABLE] + LAPTOP_RUNS

ENTRY = "## 2026-12-08 — Validation on GPU engines: the laptop's results hold on two L4s"

# WORKLOG's own text for each fact, found inside ENTRY.
W_VALID = "All nine runs were valid, so no spare seed was used"
W_RESTART = "No stale request in 3 of 3 runs. The gateway logged the `H` pattern"
W_ROUTED = "In seed 2 it routed none there"
W_EVICT = "In 24 of 24 probes, the gateway's score equalled the engine's hit"
W_RESET = "In each run exactly one probe diverged: the first one routed to the reset pod (index 16)"
W_SETUP = "- Two vLLM 0.34.0 engines (`vllm/vllm-openai:v0.34.0`, pinned by digest `sha256:20fdb089"
W_CLUSTER = "Gateway at the pin `1d3b1b00` (local `:nightly`, the pinned build)"
W_HARNESS = "- Harness commit `ed13139`, unchanged during the runs"
W_LAPTOP_RESTART = "- `restart`: arm `H` of section 5.7, V1, at `c0aa8a82`."
W_TABLE_CMD = "modal_validate table --laptop <those files> --gpu runs/gpu-validate/*.jsonl"
W_COST = "**Cost** (Modal's billing report for the two apps)"
W_COST_END = "- Total $1.13."

# What WORKLOG reports at those lines.
WORKLOG_VALID = "9 of 9"
WORKLOG_RESTART = {"stale": [0, 0, 0], "pattern": [["H"], ["H"], ["H"]]}
# The routed-after counts of seeds 0, 1 and 2 (W_ROUTED's line): seed 2 routed none to the restarted pod.
WORKLOG_ROUTED = [4, 4, 0]
# The merge of #3774 (the #3728 fix), an ancestor of the pin 1d3b1b00: `git log --oneline 1d3b1b005a06`
# in the AIBrix checkout lists it.
FIX_MERGE = "4aa5a934"
WORKLOG_UNSUBSCRIBED_S = [1.0, 1.4, 1.8]
WORKLOG_SUBSCRIBED_RANGE_S = (51, 61)
WORKLOG_EVICT = "24 of 24"
WORKLOG_RESET = {"over_per_run": 1, "first_index": 16, "other_matched": 21}


def _utc(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _first(rows: list[dict], kind: str) -> dict:
    return next((r for r in rows if r.get("type") == kind), {})


def summarize(repo: Path = REPO) -> dict:
    paths = common.resolve_run_files(RUN_FILES, repo)
    by_name = {p.relative_to(repo).as_posix(): p for p in paths}
    gpu = [by_name[n] for n in GPU_RUNS]
    laptop = [by_name[n] for n in LAPTOP_RUNS]
    rows = {p: mv.read_rows(p) for p in gpu + laptop}
    session = json.loads(by_name[SESSION].read_text(encoding="utf-8"))
    wl = Worklog.read(repo)

    def line(snippet: str) -> int:
        return wl.line(snippet, ENTRY)

    def ref(*snippets: str) -> str:
        return wl.cite(*snippets, entry=ENTRY)

    headline: list[dict] = []
    differences: list[str] = []
    derived: list[dict] = []

    def keep(item: dict, got, want, what: str) -> None:
        if got == want:
            headline.append(item)
        else:
            differences.append(f"{what}: the run files give {got!r}, {item['worklog']} reports {want!r}; "
                               "left out of the headline.")

    def kind_runs(paths: list[Path], kind: str) -> list[list[dict]]:
        out = [rows[p] for p in paths if mv.kind_of(rows[p]) == kind]
        return sorted(out, key=lambda r: r[0]["args"].get("seed"))

    # 1. Validity: run_valid on each GPU run file; the session's run list has seeds 0-2 only.
    valid = [mv.run_valid(rows[p])[0] for p in gpu]
    # A run counts only if it is valid: items 2-4 and the derived timings read the valid runs alone,
    # and an invalid one is named here.
    counted = [p for p, ok in zip(gpu, valid) if ok]
    if invalid := [p.name for p, ok in zip(gpu, valid) if not ok]:
        differences.append("Not valid (harness.modal_validate.run_valid), so left out of every count below: "
                           + ", ".join(invalid) + ".")
    seeds = sorted((r["kind"], r["seed"]) for r in session.get("runs", []))
    plan = sorted((k, s) for k in mv.SCENARIOS for s in (0, 1, 2))
    got_valid = f"{sum(valid)} of {len(valid)}" if seeds == plan else f"{sum(valid)} of {len(valid)}, session runs {seeds}"
    keep({"text": "runs valid on two vLLM engines on Modal NVIDIA L4 GPUs (restart, evict, evict-reset; "
                  "seeds 0-2 each); no spare seed used",
          "value": WORKLOG_VALID, "runs": len(gpu),
          "source": "harness.modal_validate.run_valid(harness.modal_validate.read_rows(p)) for each GPU run file; "
                    "seeds from the session file's runs list",
          "worklog": ref(W_VALID)},
         got_valid, WORKLOG_VALID, "Valid GPU runs")

    # 2. Restart: stale requests and the gateway's log pattern.
    restart = kind_runs(counted, "restart")
    outs = [mv.outcome(r) for r in restart]
    got = {"stale": [o["stale"] for o in outs], "pattern": [o["pattern"] for o in outs]}
    routed = [o["routed_after"] for o in outs]
    unrouted = [r[0]["args"].get("seed") for r, o in zip(restart, outs) if o["routed_after"] == 0]
    unrouted_scores = [x for r, o in zip(restart, outs) if o["routed_after"] == 0 for x in o["stale_scores"]]
    caveat = ""
    if routed == WORKLOG_ROUTED and unrouted_scores and all(x == 0 for x in unrouted_scores):
        n = len(unrouted_scores)
        caveat = (f" (seed {', '.join(map(str, unrouted))}: no request reached the restarted pod; its "
                  f"{n} stale score{'s were' if n != 1 else ' was'} 0)")
    else:
        differences.append(f"Requests routed to the restarted pod after its restart: the run files give {routed}, "
                           f"stale scores where none was routed {unrouted_scores}; {ref(W_ROUTED)} reports "
                           f"{WORKLOG_ROUTED} and zero scores.")
    keep({"text": f"stale requests after a restart, in every run, with the gateway at the pin, which contains the "
                  f"fix (#3774, {FIX_MERGE}): it unsubscribed the restarted pod before any request was routed to "
                  f"it, then subscribed and replayed{caveat}",
          "value": 0, "runs": len(restart),
          "source": "harness.modal_validate.outcome(rows)['stale'], ['pattern'], ['routed_after'] and "
                    "['stale_scores'] for the three restart run files",
          "worklog": wl.ref(line(W_RESTART), *((line(W_ROUTED),) if caveat else ()))},
         got, WORKLOG_RESTART, "Restart on L4, stale requests and pattern")

    # 3. Eviction: probes whose gateway score equalled the engine's hit.
    evict = kind_runs(counted, "evict")
    outs = [mv.outcome(r) for r in evict]
    match = sum((o["types"] or {}).get("match", 0) for o in outs)
    total = sum(sum((o["types"] or {}).values()) for o in outs)
    bad = sum((o["misroute"] or 0) + (o["lag"] or 0) for o in outs)
    got_evict = f"{match} of {total}" if bad == 0 else f"{match} of {total}, mis-route or lag {bad}"
    keep({"text": "eviction probes matched (gateway score equal to the engine's hit); no mis-route, no lag",
          "value": WORKLOG_EVICT, "runs": len(evict),
          "source": "harness.modal_validate.outcome(rows)['types'], ['misroute'], ['lag'] for the three evict run files",
          "worklog": ref(W_EVICT)},
         got_evict, WORKLOG_EVICT, "Eviction on L4, matched probes")

    # 4. Reset of an idle engine: one over-estimate per run, at the first probe routed to the reset pod.
    reset = kind_runs(counted, "evict-reset")
    outs = [mv.outcome(r) for r in reset]
    over = [(o["types"] or {}).get("over", 0) for o in outs]
    matched = sum((o["types"] or {}).get("match", 0) for o in outs)
    firsts = {(o["first_probe_to_victim"], o["first_probe_kind"]) for o in outs}
    got_reset = {"over_per_run": over[0] if len(over) == 3 and len(set(over)) == 1 else over,
                 "first_index": next(iter(firsts))[0] if len(firsts) == 1 and next(iter(firsts))[1] == "over"
                 else sorted(firsts, key=str),
                 "other_matched": matched}
    keep({"text": "over-estimate per run after a reset of an idle engine's cache, in every run: the first probe "
                  "routed to the reset pod (index 16); the other 21 probes matched",
          "value": 1, "runs": len(reset),
          "source": "harness.modal_validate.outcome(rows)['types'], ['first_probe_to_victim'], ['first_probe_kind'] "
                    "for the three evict-reset run files",
          "worklog": ref(W_RESET)},
         got_reset, WORKLOG_RESET, "Reset on L4, divergent probes")

    # The comparison table: modal_validate.table on the same files as the saved one and WORKLOG's.
    table = mv.table(laptop, gpu)
    saved = by_name[SAVED_TABLE].read_text(encoding="utf-8")
    if saved.rstrip("\n") != table:
        differences.append(f"harness.modal_validate.table on these run files differs from {SAVED_TABLE}.")
    if table not in wl.text:
        differences.append("harness.modal_validate.table on these run files is not, verbatim, the table of "
                           f"{ref(W_TABLE_CMD)}'s entry.")

    # The laptop's classes (WORKLOG's "the laptop's classifications hold").
    def classes(paths: list[Path]) -> dict:
        out = {}
        for k in mv.SCENARIOS:
            os_ = [mv.outcome(r) for r in kind_runs(paths, k)]
            if k == "restart":
                out[k] = [o["stale"] == 0 for o in os_]
            elif k == "evict":
                out[k] = [o["types"] == {"match": 8} and o["misroute"] == 0 and o["lag"] == 0 for o in os_]
            else:
                out[k] = [o["types"] == {"match": 7, "over": 1} and o["first_probe_kind"] == "over" for o in os_]
        return out
    lap, gp = classes(laptop), classes(gpu)
    if lap != gp:
        differences.append(f"The laptop runs and the GPU runs do not fall into the same classes: laptop {lap}, GPU {gp}.")

    # Derived: the restart timings, arithmetic on stored fields (no harness function prints them).
    unsub, sub, before_ready = [], [], []
    for r in restart:
        fault = _first(r, "fault")
        pat = (_first(r, "verification").get("patterns") or {})[fault["pod"]]
        unsub.append((_utc(pat["unsubscribed_utc"]) - _utc(fault["container_started_utc"])).total_seconds())
        sub.append((_utc(pat["subscribed_utc"]) - _utc(pat["unsubscribed_utc"])).total_seconds())
        before_ready.append((_utc(fault["ready_utc"]) - _utc(pat["subscribed_utc"])).total_seconds())
    restart_line = ref(W_RESTART)
    derived.append({
        "text": "Restart: the gateway logged Unsubscribed " + ", ".join(f"{s:.3f}" for s in unsub)
                + " s after the stand-in container's start (seeds 0, 1, 2; WORKLOG: "
                + ", ".join(f"{s:.1f}" for s in WORKLOG_UNSUBSCRIBED_S) + " s)",
        "method": "verification.patterns[fault.pod].unsubscribed_utc minus fault.container_started_utc "
                  "(whole seconds) in each restart run file",
        "worklog": restart_line})
    if [round(s, 1) for s in unsub] != WORKLOG_UNSUBSCRIBED_S:
        differences.append(f"Unsubscribed delays: the run files give {[round(s, 1) for s in unsub]} s, "
                           f"{restart_line} reports {WORKLOG_UNSUBSCRIBED_S} s.")
    derived.append({
        "text": "Restart: Subscribed and Replayed " + ", ".join(f"{s:.2f}" for s in sub)
                + " s after Unsubscribed (seeds 0, 1, 2; WORKLOG: 51 to 61 s)",
        "method": "verification.patterns[fault.pod].subscribed_utc minus unsubscribed_utc in each restart run file",
        "worklog": restart_line})
    if (round(min(sub)), round(max(sub))) != WORKLOG_SUBSCRIBED_RANGE_S:
        differences.append(f"Subscribed delays: the run files give {round(min(sub))} to {round(max(sub))} s, "
                           f"{restart_line} reports {WORKLOG_SUBSCRIBED_RANGE_S[0]} to {WORKLOG_SUBSCRIBED_RANGE_S[1]} s.")
    if any(s > 0 for s in before_ready):
        differences.append(
            f"Wording, not a number ({restart_line}): the entry says Subscribed and Replayed came 'once it was "
            "Ready'. In the run files subscribed_utc is " + ", ".join(f"{s:.2f}" for s in before_ready)
            + " s before the fault row's ready_utc (seeds 0, 1, 2). ready_utc is when the harness's poll saw "
              "the pod Ready (harness.faults._wait_pod), an upper bound on the pod's Ready time.")

    # Provenance: the AIBrix build and the harness commit of the GPU runs.
    images = {r[0]["gateway_config"].get("image") for r in (rows[p] for p in gpu)}
    image_ids = {(r[0]["gateway_config"].get("image_id") or "").rsplit("@", 1)[-1] for r in (rows[p] for p in gpu)}
    pinned = {r[0].get("pinned_commit") for r in (rows[p] for p in gpu) if mv.kind_of(r) != "restart"}
    checked = all(r[0].get("gateway_problems") == [] for r in (rows[p] for p in gpu) if mv.kind_of(r) != "restart")
    expected = {(r[0].get("expected_gateway") or {}).get("image_id") for r in (rows[p] for p in gpu)
                if mv.kind_of(r) == "restart"}
    aibrix = sorted(c for c in pinned if c)
    if len(aibrix) != 1 or not checked or len(image_ids) != 1 or expected != image_ids:
        differences.append(f"The GPU runs' gateway is not one checked build: pinned {sorted(map(str, pinned))}, "
                           f"gateway_problems empty {checked}, image ids {sorted(image_ids)}, restart files' "
                           f"expected image ids {sorted(map(str, expected))}.")
    differences.append(
        f"The gateway's image is recorded as {', '.join(sorted(map(str, images)))} (image id "
        f"{', '.join(i[:19] + '…' for i in sorted(image_ids))}): its tag holds no commit. The commit "
        f"{aibrix[0][:8] if aibrix else '?'} comes from the evict and evict-reset files' pinned_commit, whose "
        "gateway_problems check (harness.evict.gateway_image_problems at the run commit) found the running image "
        "to be the local build of that commit; the restart files record the same image id in expected_gateway. "
        f"aibrix_commit (the fork checkout's HEAD) records the same commit. {ref(W_CLUSTER)} names "
        f"the gateway as the pin 1d3b1b00 (local :nightly, the pinned build), which contains the merge of #3774, "
        f"{FIX_MERGE}; the laptop's restart runs it is compared with ran the fix at the pull request's head.")
    harness = sorted({r[0]["harness"]["commit"] for r in (rows[p] for p in gpu)})
    changed = [r[0]["harness"].get("changed") for r in (rows[p] for p in gpu)]
    if any(changed) or harness != ["ed13139543d020b24d97812aed1d584cc85e9a59"]:
        differences.append(f"Harness: the run files give {harness}, changed {changed}; "
                           f"{ref(W_HARNESS)} reports ed13139, unchanged.")

    # Hardware from the session file; the vLLM version and image digest are WORKLOG's.
    engines = session.get("engines") or {}
    facts = {(e["gpu"], e["cache"].get("block_size"), e["cache"].get("num_gpu_blocks")) for e in engines.values()}
    if len(facts) != 1:
        raise Stop(2, f"{SESSION}: the engines differ in GPU or cache: {sorted(facts)}")
    gpu_text, block_size, blocks = facts.pop()
    model, driver, memory = (gpu_text.split(", ") + ["?", "?"])[:3]
    hardware = (f"{len(engines)} vLLM engines on Modal, one {model} each (driver {driver}, {memory}), "
                f"{blocks} KV blocks of {block_size} tokens per engine; the gateway and the stand-in pods on "
                "the laptop's local kind cluster")
    hardware_source = (f"{SESSION}: engines.<e>.gpu (model, driver, memory), engines.<e>.cache.block_size and "
                       f".num_gpu_blocks; Modal and the kind cluster: {ref(W_SETUP, W_CLUSTER)}")
    starts = [x.split(ENGINE_START, 1)[1].split(")", 1)[0]
              for x in by_name[SESSION_LOG].read_text(encoding="utf-8", errors="replace").splitlines()
              if ENGINE_START in x]
    versions = sorted(set(starts))
    if versions == ["0.34.0"]:
        version_text = (f"The engine version 0.34.0 is in {SESSION_LOG}, the session's console log: its "
                        f"{len(starts)} engine startup lines all name v0.34.0. ")
    else:
        version_text = (f"{SESSION_LOG}'s engine startup lines name the versions {versions}, not only 0.34.0. ")
    digest_in = [n for n in GPU_RUNS + [SESSION, SESSION_LOG]
                 if IMAGE_DIGEST in by_name[n].read_text(encoding="utf-8", errors="replace")]
    digest_text = (f"The digest is in none of the GPU run files or the session's files; it is "
                   if not digest_in else f"The digest is in {', '.join(digest_in)}; it is also ")
    differences.append(
        f"vLLM 0.34.0 and the image digest sha256:{IMAGE_DIGEST}… ({ref(W_SETUP)}) are not in the .jsonl files or "
        f"in the session's .json file. {version_text}{digest_text}"
        "harness/modal_engines.py's IMAGE_REF at the recorded harness commit ed13139.")


    def build(kind: str) -> str:
        """The laptop runs' gateway image tag (or pinned commit) and harness commit, for one kind."""
        rs = [rows[p] for p in laptop if (mv.kind_of(rows[p]) == "restart") == (kind == "restart")]
        tags = {r[0]["gateway_config"].get("image", "").rsplit(":", 1)[-1] for r in rs}
        pins = {r[0].get("pinned_commit") for r in rs if r[0].get("gateway_problems") == []} - {None}
        hs = {r[0]["harness"]["commit"] for r in rs}
        gw = ", ".join(f"pinned_commit {c[:8]} (image tag {', '.join(sorted(tags))})" for c in sorted(pins)) \
            if pins else f"image tag {', '.join(t[:8] for t in sorted(tags))}"
        return f"gateway {gw}, harness {', '.join(h[:8] for h in sorted(hs))}"
    differences.append(
        f"The table command at {ref(W_TABLE_CMD)} has the placeholder '--laptop <those files>'. "
        "They are the six runs/evict/2026*-evict*.jsonl files (the glob runs/evict/*.jsonl also takes "
        "runs/evict/runs.jsonl, and modal_validate.table then fails) and three runs/arm-h2 restart files; "
        f"{ref(W_LAPTOP_RESTART)} names arm H at c0aa8a82 but not its directory (runs/arm-h2, not runs/arm-h). The "
        f"laptop runs' builds: the restart files {build('restart')}; the evict and "
        f"evict-reset files {build('evict')}. `aibrix` and `harness` here list the GPU runs only.")
    cost = ref(W_COST, W_COST_END)
    differences.append(f"Cost (smoke $0.30, runs $0.83, total $1.13; {cost}): not in the run files; it came "
                       "from Modal's billing report and cannot be recomputed.")

    return {
        "experiment": EXPERIMENT,
        "finding": "The laptop's restart, eviction and reset results hold on two vLLM engines on NVIDIA L4 GPUs "
                   "(block size 64), with the gateway at the pin, which contains the fix. Limits: only that gateway "
                   "ran, not the base without the fix, so the base's stale window after a restart was not "
                   "reproduced on GPUs; the restart was a stand-in's (docs/design.md 5.9 P4a and 5.12): vLLM's "
                   "process group on Modal was killed, and the stand-in pod that carries the engine's labels and "
                   "forwards its ports restarted its container in place once the engine stopped answering, so the "
                   "engine was not a container of the restarted pod; whether async scheduling was on was not read",
        "headline": headline,
        "runs": len(gpu),
        "aibrix": aibrix,
        "harness": harness,
        "hardware": hardware,
        "hardware_source": hardware_source,
        "run_files": [common.run_file_entry(p, repo) for p in paths],
        "command": common.command(EXPERIMENT),
        "differences": differences,
        "derived": derived,
    }
