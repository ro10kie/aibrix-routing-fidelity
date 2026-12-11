"""The live-cluster evidence for #3818's first pull request (docs/design.md, section 5.20).

The gateway built from the base and the gateway built from the head run one
after the other on the same cluster while the engines' histograms do not
change. Each gateway's own /metrics page is read through the API server's pod
proxy and reduced to the lines the change can affect (V1-C): every sample line
of a histogram family, and of its _p50, _p90 and _p99 gauges, whose `pod`
label is one of the two engine pods, with the value of `gateway_pod` masked.
The evidence passes when both states are valid and the two reductions of each
state are equal.

Subcommands, in the order of the steps of section 5.20:
    smoke     step 1: one gateway and one engine reading on whatever image runs; not a result
    read      one reading of one state (S0 or S1) under one arm (base or head)
    requests  the 20 chat completions between S0 and S1, then the wait until the engines settle
    table     the table, the four reductions and their differences, into results/

The gateway image is switched by hand between the readings, with
cluster/gateway-image.sh <tag>. The pages stay under the session directory
in runs/; only the reductions and the table are placed into results/.

A reading's directory, <session>/<state>-<arm>/, holds reading.json, each
engine's page read before the gateway (engine-<pod>.txt), every gateway page
(gateway-<n>.txt, the accepted one also as gateway.txt) and each engine's page
read again after the polling of the gateway ends (end-engine-<pod>.txt, V1-E).
The session directory also holds the record of the requests, requests.jsonl
and settle.json, which S1 needs (V1-D).

Usage:
    uv run python -m harness.gatewayexport smoke --session runs/gwexport-1
    uv run python -m harness.gatewayexport read --session runs/gwexport-1 --state S0 --arm base --tag <commit>
    uv run python -m harness.gatewayexport requests --session runs/gwexport-1
    uv run python -m harness.gatewayexport table --session runs/gwexport-1 --out results/gateway-export/<name>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from harness.cluster import Kube, _is_ready, _live, container_states, gateway_state, local_image_id
from harness.replay import REPO, gateway_port, harness_commit, send_chat
from harness.scrapeimport import GENERIC_PATTERNS, identity_patterns
from harness.verify import _digest, image_problems

# --- Constants (the cluster of section 5.20) ------------------------------------

GATEWAY_NAMESPACE = "aibrix-system"
GATEWAY_DEPLOYMENT = "aibrix-gateway-plugins"
GATEWAY_CONTAINER = "gateway-plugin"
GATEWAY_SELECTOR = "app=gateway-plugins"
GATEWAY_METRICS_PORT = 8080
ENGINE_NAMESPACE = "default"
ENGINE_SELECTOR = "app=vllm-smollm2"
ENGINE_DEPLOYMENT = "vllm-smollm2"
ENGINE_PORT = 8000
ENGINE_COUNT = 2
MODEL = "smollm2-135m"
IMAGE_REPOSITORY = "aibrix/gateway-plugins"
MASK = "GATEWAY_POD"
CONTEXT = "kind-aibrix-rf"

# The requests between S0 and S1 (V1-D): S1 counts only if the record shows these.
REQUEST_COUNT = 20
REQUEST_MAX_TOKENS = 16
ROUTING_STRATEGY = "random"

STATES = ("S0", "S1")
ARMS = ("base", "head")
# S0 is read under the base first, S1 under the head first, so each image is read first once (V1-B).
READING_ORDER = (("S0", "base"), ("S0", "head"), ("S1", "head"), ("S1", "base"))

READ_INTERVAL_S = 2.0
STABLE_TIMEOUT_S = 120.0
SETTLE_QUIET_S = 10.0
SETTLE_TIMEOUT_S = 300.0

HISTOGRAM_SUFFIXES = ("_bucket", "_sum", "_count")
PERCENTILE_SUFFIXES = ("_p50", "_p90", "_p99")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


# --- Parsing the text format ------------------------------------------------------

@dataclass(frozen=True)
class Sample:
    line: str                              # the original line, unchanged
    name: str
    labels: tuple[tuple[str, str], ...]    # (name, value) in line order, escapes resolved
    value: str                             # the value as written ("1", "+Inf", "47.0")
    spans: tuple[tuple[int, int], ...]     # where each label's raw value sits in `line`, between the quotes

    def label(self, name: str) -> str | None:
        """The value of the label named exactly `name`: `pod` never matches `gateway_pod` or `pod_key`."""
        return next((v for n, v in self.labels if n == name), None)


@dataclass(frozen=True)
class Page:
    types: dict[str, str]      # family name -> type, from the `# TYPE` lines
    samples: list[Sample]      # in page order


_METRIC_NAME = re.compile(r"[a-zA-Z_:][a-zA-Z0-9_:]*")
_LABEL_NAME = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_ESCAPES = {"\\": "\\", '"': '"', "n": "\n"}


def _skip_blanks(line: str, i: int) -> int:
    while i < len(line) and line[i] in " \t":
        i += 1
    return i


def parse_sample(line: str) -> Sample:
    """One sample line. Label values are read character by character, because a
    value may hold `,`, `}`, `=` or an escaped quote."""
    try:
        m = _METRIC_NAME.match(line)
        if not m:
            raise ValueError
        name, i = m.group(), m.end()
        labels, spans = [], []
        # Blanks may stand between the name and "{", as Go's expfmt parser allows; read as a
        # label-less sample, the line would lose its `pod` label and drop out of the reduction unseen.
        j = _skip_blanks(line, i)
        if j < len(line) and line[j] == "{":
            i = j + 1
            while True:
                i = _skip_blanks(line, i)
                if line[i] == "}":
                    i += 1
                    break
                m = _LABEL_NAME.match(line, i)
                if not m:
                    raise ValueError
                label, i = m.group(), _skip_blanks(line, m.end())
                if line[i] != "=":
                    raise ValueError
                i = _skip_blanks(line, i + 1)
                if line[i] != '"':
                    raise ValueError
                i += 1
                start, chars = i, []
                while line[i] != '"':
                    if line[i] == "\\":
                        nxt = line[i + 1]
                        chars.append(_ESCAPES.get(nxt, "\\" + nxt))
                        i += 2
                    else:
                        chars.append(line[i])
                        i += 1
                labels.append((label, "".join(chars)))
                spans.append((start, i))
                i = _skip_blanks(line, i + 1)
                if line[i] == ",":
                    i += 1
                elif line[i] == "}":
                    i += 1
                    break
                else:
                    raise ValueError
        rest = line[i:].split()
        if not rest or (i < len(line) and line[i] not in " \t"):
            raise ValueError
        # A value must be a Prometheus float, so that text in its place is never kept as a sample.
        # float() reads +Inf, -Inf and NaN as the format writes them; it also takes "1_0", which Go does not.
        if "_" in rest[0]:
            raise ValueError
        float(rest[0])
        return Sample(line, name, tuple(labels), rest[0], tuple(spans))
    except (ValueError, IndexError):
        raise ValueError(f"not a sample line: {line!r}") from None


def parse_page(text: str) -> Page:
    """The `# TYPE` lines and the sample lines of a page in the text format."""
    types, samples = {}, []
    # split("\n"), not splitlines(): splitlines also breaks at characters a label value may hold.
    for line in text.split("\n"):
        if not line.strip():
            continue
        if line.startswith("#"):
            parts = line.split()
            if len(parts) >= 4 and parts[1] == "TYPE":
                types[parts[2]] = parts[3]
            continue
        samples.append(parse_sample(line))
    return Page(types, samples)


def histogram_family(page: Page, sample: Sample) -> str | None:
    """The histogram family a sample belongs to: F for F_bucket, F_sum or F_count
    when `# TYPE F histogram` is on the page. By TYPE, never by suffix alone:
    engine pages have `# TYPE X_created gauge` families."""
    for suffix in HISTOGRAM_SUFFIXES:
        if sample.name.endswith(suffix):
            family = sample.name[:-len(suffix)]
            if page.types.get(family) == "histogram":
                return family
    return None


def histogram_families(text: str) -> list[str]:
    """The histogram families that have sample lines on a page."""
    page = parse_page(text)
    return sorted({f for s in page.samples if (f := histogram_family(page, s))})


def percentile_family(page: Page, sample: Sample) -> str | None:
    """The histogram F whose gauge F_p50, F_p90 or F_p99 this sample is, when
    both are declared on the page with those types."""
    for suffix in PERCENTILE_SUFFIXES:
        if sample.name.endswith(suffix) and page.types.get(sample.name) == "gauge":
            family = sample.name[:-len(suffix)]
            if page.types.get(family) == "histogram":
                return family
    return None


def mask_gateway_pod(sample: Sample) -> str:
    """The line with the value of the label named exactly `gateway_pod` replaced
    by MASK; nothing else in the line changes. The gateway pod has a new name
    under every image, so its name alone would make every line differ."""
    line = sample.line
    # From the right, so that earlier spans stay valid after a replacement.
    for (name, _), (start, end) in reversed(list(zip(sample.labels, sample.spans))):
        if name == "gateway_pod":
            line = line[:start] + MASK + line[end:]
    return line


# --- The reduction and the comparison (V1-C) -----------------------------------------

def reduce_gateway(text: str, engine_pods) -> list[str]:
    """The lines of a gateway page that the change can affect, masked and sorted."""
    page = parse_page(text)
    pods = set(engine_pods)
    kept = [mask_gateway_pod(s) for s in page.samples
            if (histogram_family(page, s) or percentile_family(page, s)) and s.label("pod") in pods]
    return sorted(kept)


def engine_histogram_lines(text: str) -> list[str]:
    """The sample lines of an engine page's histogram families, verbatim, in page order."""
    page = parse_page(text)
    return [s.line for s in page.samples if histogram_family(page, s)]


def differences(a: list[str], b: list[str]) -> tuple[list[str], list[str]]:
    """The lines a has and b lacks, and the reverse. A line twice in one and once
    in the other is a difference."""
    ca, cb = Counter(a), Counter(b)
    return sorted((ca - cb).elements()), sorted((cb - ca).elements())


def counts(reduction: list[str], engine_pods) -> dict[str, dict[str, int]]:
    """Kept lines per engine pod: histogram lines and percentile lines. A reduction
    holds only these two kinds, so the name's suffix tells them apart."""
    out = {pod: {"histogram": 0, "percentile": 0} for pod in engine_pods}
    for line in reduction:
        s = parse_sample(line)
        pod = s.label("pod")
        if pod not in out:
            continue
        kind = "percentile" if s.name.endswith(PERCENTILE_SUFFIXES) else "histogram"
        out[pod][kind] += 1
    return out


def stable(previous: list[str] | None, current: list[str], engine_pods) -> bool:
    """Two consecutive reductions are equal, and the current one has lines for every
    engine pod. A just-started gateway exports an engine's histograms only after its
    first scrape of that engine, so a page can hold one engine and not the other."""
    if previous is None or previous != current:
        return False
    return all(c["histogram"] + c["percentile"] > 0 for c in counts(current, engine_pods).values())


# --- Validity of a state ("A valid state" in section 5.20) ----------------------------
#
# A reading is the dict of its reading.json, with, as load_reading adds them:
# engine_pages {pod: text} (read before the gateway), engine_pages_end
# {pod: text} (read again after the polling of the gateway ended), gateway_page
# (the accepted page or None) and reduction (list or None). The record of the
# requests is the dict load_requests returns. Every problem string starts with
# its rule's name.

def _name(reading: dict) -> str:
    return f"{reading['state']}-{reading['arm']}"


def _identity(pods: list[dict]) -> list[tuple]:
    return sorted((p["name"], p["uid"], p["restart_count"]) for p in pods)


def engine_names(reading: dict) -> list[str]:
    """The engine pods of a reading: those listed before its gateway reading."""
    return [p["name"] for p in reading.get("pods_before") or []]


def rule_engine_pods(readings: list[dict]) -> list[str]:
    """At both readings of the state, before and after the gateway reading, both
    engine pods are Ready and are the same pods (name, UID) with the same
    restart counts."""
    problems, first = [], None
    for r in readings:
        for when in ("before", "after"):
            pods = r.get(f"pods_{when}") or []
            where = f"{_name(r)} {when}"
            if len(pods) != ENGINE_COUNT:
                problems.append(f"engine pods: {where}: {len(pods)} pods, expected {ENGINE_COUNT}")
            problems += [f"engine pods: {where}: {p['name']} not Ready" for p in pods if not p["ready"]]
            if first is None:
                first = (where, _identity(pods))
            elif _identity(pods) != first[1]:
                problems.append(f"engine pods: {where} differ from {first[0]} (name, UID or restart counts)")
    return problems


def rule_engines_unchanged(readings: list[dict]) -> list[str]:
    """Each engine's histogram sample lines, read just before each gateway reading,
    are byte-identical between the two readings of the state, and each of those
    pages has at least one: two pages without any would compare equal and show
    nothing. The pages read at the end of a reading must equal these
    (rule_engines_during_reading), so they have histogram lines too."""
    if len(readings) != 2:
        return [f"engines unchanged: {len(readings)} readings, expected 2"]
    a, b = readings
    pa, pb = a.get("engine_pages") or {}, b.get("engine_pages") or {}
    problems = []
    # Every engine pod either reading names counts, so a page that failed to read in both is still missed.
    for pod in sorted(set(pa) | set(pb) | set(engine_names(a)) | set(engine_names(b))):
        if pod not in pa or pod not in pb:
            problems += [f"engines unchanged: no page of {pod} in {_name(r)}" for r, p in ((a, pa), (b, pb))
                         if pod not in p]
            continue
        lines = []
        for r, p in ((a, pa), (b, pb)):
            try:
                lines.append(engine_histogram_lines(p[pod]))
            except ValueError as e:
                problems.append(f"engines unchanged: {pod}: the page in {_name(r)} does not parse: {e}")
            else:
                if not lines[-1]:
                    problems.append(f"engines unchanged: {pod}: the page in {_name(r)} has no histogram line")
        if len(lines) != 2:
            continue
        only_a, only_b = differences(*lines)
        if only_a or only_b:
            problems.append(f"engines unchanged: {pod}: {len(only_a)} histogram lines only in {_name(a)}, "
                            f"{len(only_b)} only in {_name(b)}")
        elif lines[0] != lines[1]:
            problems.append(f"engines unchanged: {pod}: the same histogram lines in another order")
    if not pa and not pb:
        problems.append("engines unchanged: no engine page in either reading")
    return problems


def rule_engines_during_reading(reading: dict) -> list[str]:
    """V1-E (a): each engine's histogram sample lines, read again after the
    polling of the gateway page ended, are the lines read before it: the same
    lines in the same order, compared as rule_engines_unchanged compares. A
    histogram's counts only grow, so equal lines at both ends mean the engine
    did not change while the gateway was read. Only histogram sample lines are
    compared: gauges and counters may change in between."""
    start, end = reading.get("engine_pages") or {}, reading.get("engine_pages_end") or {}
    name = _name(reading)
    pods = sorted(set(start) | set(end) | set(engine_names(reading)))
    if not pods:
        return [f"engines during reading: {name}: no engine pod and no engine page"]
    problems = []
    for pod in pods:
        missing = [when for when, pages in (("start", start), ("end", end)) if pod not in pages]
        if missing:
            problems += [f"engines during reading: {name}: no page of {pod} at the {when}" for when in missing]
            continue
        lines = []
        for when, pages in (("start", start), ("end", end)):
            try:
                lines.append(engine_histogram_lines(pages[pod]))
            except ValueError as e:
                problems.append(f"engines during reading: {name}: {pod}: the page at the {when} does not parse: {e}")
        if len(lines) != 2:
            continue
        first, last = lines
        only_first, only_last = differences(first, last)
        if only_first or only_last:
            problems.append(f"engines during reading: {name}: {pod}: {len(only_first)} histogram lines only "
                            f"at the start, {len(only_last)} only at the end")
        elif first != last:
            problems.append(f"engines during reading: {name}: {pod}: the same histogram lines in another order")
    return problems


def rule_reading(reading: dict) -> list[str]:
    """The reading ran to its end: read_state records in "error" a kubectl call or a
    page that failed after the reading's directory was made."""
    return [f"reading: {_name(reading)}: {reading['error']}"] if reading.get("error") else []


def rule_image(reading: dict) -> list[str]:
    """The running gateway pod's image is aibrix/gateway-plugins:<tag of the arm>
    and its image ID's digest equals the local image ID's digest of that tag."""
    gateway = reading.get("gateway") or {}
    if "error" in gateway:
        return [f"image: {_name(reading)}: {gateway['error']}"]
    image = f"{IMAGE_REPOSITORY}:{reading['tag']}"
    expected = {"tag": reading["tag"], "image": image, "image_id": reading.get("local_image_id")}
    return [f"image: {_name(reading)}: {p}" for p in image_problems(gateway, expected)]


def rule_deployment(readings: list[dict]) -> list[str]:
    """The gateway Deployment's container, with `image` removed, is identical at
    every reading: only the image may change between the arms (V1-A)."""
    problems, first = [], None
    for r in readings:
        c = r.get("deployment_container")
        if c is None:
            problems.append(f"deployment: {_name(r)}: no container {GATEWAY_CONTAINER} recorded")
            continue
        c = {k: v for k, v in c.items() if k != "image"}  # the one field the arms change
        if first is None:
            first = (r, c)
            continue
        if c != first[1]:
            keys = sorted(k for k in set(c) | set(first[1]) if c.get(k) != first[1].get(k))
            problems.append(f"deployment: the {GATEWAY_CONTAINER} container at {_name(r)} differs from "
                            f"{_name(first[0])} in {', '.join(keys)}")
    return problems


def rule_stable(reading: dict) -> list[str]:
    """The gateway page was accepted as stable within 120 s."""
    if error := reading.get("gateway_page_error"):
        return [f"stable: {_name(reading)}: the accepted gateway page does not parse: {error}"]
    if reading.get("stable") and reading.get("gateway_page") is not None:
        return []
    n = len(reading.get("gateway_reads") or [])
    return [f"stable: {_name(reading)}: the gateway page did not become stable within "
            f"{STABLE_TIMEOUT_S:.0f} s ({n} reads)"]


def _percentile_lines(reduction: list[str]) -> int:
    return sum(1 for line in reduction if parse_sample(line).name.endswith(PERCENTILE_SUFFIXES))


def rule_s0(readings: list[dict]) -> list[str]:
    """S0, engines just recreated and no request sent: no percentile line for an
    engine pod in either arm's reduction."""
    problems = []
    for r in readings:
        if r.get("reduction") is None:
            problems.append(f"S0: {_name(r)}: no accepted gateway page to check")
        elif n := _percentile_lines(r["reduction"]):
            problems.append(f"S0: {_name(r)}: {n} percentile lines, expected none")
    return problems


def _observed(text: str) -> bool:
    """Whether an engine page has a histogram _count sample above 0. A page that
    does not parse shows nothing; the engine rules report it."""
    try:
        page = parse_page(text)
    except ValueError:
        return False
    return any(s.name.endswith("_count") and histogram_family(page, s) and float(s.value) > 0
               for s in page.samples)


def rule_s1(readings: list[dict]) -> list[str]:
    """S1, after the requests: an engine histogram has a _count above 0, and each
    arm's reduction has a percentile line."""
    problems = []
    if not any(_observed(text) for r in readings for text in (r.get("engine_pages") or {}).values()):
        problems.append("S1: no engine page has a histogram _count above 0")
    for r in readings:
        if r.get("reduction") is None:
            problems.append(f"S1: {_name(r)}: no accepted gateway page to check")
        elif not _percentile_lines(r["reduction"]):
            problems.append(f"S1: {_name(r)}: no percentile line")
    return problems


def rule_arms(readings: list[dict]) -> list[str]:
    """V1-F (a): every reading of an arm has the same tag, the two arms have
    different tags, and the two tags have different local image IDs. Without
    it, a session that read both arms under one image would pass rule_image."""
    problems = []
    for arm in ARMS:
        tags = sorted({r["tag"] for r in readings if r["arm"] == arm})
        if len(tags) > 1:
            problems.append(f"arms: {arm} is read with tags {', '.join(tags)}")
    base = {r["tag"] for r in readings if r["arm"] == "base"}
    head = {r["tag"] for r in readings if r["arm"] == "head"}
    if base & head:
        problems.append(f"arms: base and head are both read with tag {', '.join(sorted(base & head))}")
    base_ids = {_digest(r.get("local_image_id")) for r in readings if r["arm"] == "base" and r.get("local_image_id")}
    head_ids = {_digest(r.get("local_image_id")) for r in readings if r["arm"] == "head" and r.get("local_image_id")}
    if base_ids & head_ids:
        problems.append("arms: base and head have the same local image ID")
    return problems


def rule_requests(record: dict | None) -> list[str]:
    """V1-D (a), S1 only: the session's record of the requests shows the
    protocol's requests: requests.jsonl and settle.json exist, 20 requests with
    distinct prompts, each answered with status 200, settle.json counting as many
    requests as requests.jsonl has rows, routing strategy random, max_tokens 16,
    and the engines settled."""
    record = record or {}
    problems = [f"requests: {e}" for e in record.get("errors") or []]
    unreadable = record.get("unreadable") or []
    rows, meta = record.get("requests"), record.get("settle")
    if rows is None:
        if "requests.jsonl" not in unreadable:
            problems.append("requests: no requests.jsonl in the session")
    else:
        if len(rows) != REQUEST_COUNT:
            problems.append(f"requests: {len(rows)} requests in requests.jsonl, expected {REQUEST_COUNT}")
        failed = [str(r.get("index", i)) for i, r in enumerate(rows) if r.get("status") != 200]
        if failed:
            problems.append(f"requests: requests {', '.join(failed)} not answered with status 200")
        digests = [r.get("prompt_sha256") for r in rows]
        if missing := [str(r.get("index", i)) for i, r in enumerate(rows) if not digests[i]]:
            problems.append(f"requests: requests {', '.join(missing)} have no prompt digest")
        repeated = Counter(d for d in digests if d)
        if shared := [str(r.get("index", i)) for i, r in enumerate(rows) if digests[i] and repeated[digests[i]] > 1]:
            problems.append(f"requests: requests {', '.join(shared)} repeat a prompt; the prompts must be distinct")
    if meta is None:
        if "settle.json" not in unreadable:
            problems.append("requests: no settle.json in the session")
    else:
        if rows is not None and meta.get("count") != len(rows):
            problems.append(f"requests: settle.json counts {meta.get('count')!r} requests, "
                            f"requests.jsonl has {len(rows)}")
        if meta.get("routing_strategy") != ROUTING_STRATEGY:
            problems.append(f"requests: routing strategy {meta.get('routing_strategy')!r}, "
                            f"expected {ROUTING_STRATEGY!r}")
        if meta.get("max_tokens") != REQUEST_MAX_TOKENS:
            problems.append(f"requests: max_tokens {meta.get('max_tokens')!r}, expected {REQUEST_MAX_TOKENS}")
        if meta.get("settled") is not True:
            problems.append("requests: the engines did not settle")
    return problems


def _time(value) -> datetime | None:
    """A time the commands wrote (_now), or None. A time without a zone is read as UTC."""
    try:
        t = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def rule_order(readings: list[dict], record: dict | None = None) -> list[str]:
    """V1-B: S0 is read under the base and then the head, then the requests are
    sent and the engines settle, then S1 is read under the head and then the
    base. The commands take any state and arm in any order, so the order is
    checked on the times they wrote: the readings' start times follow
    READING_ORDER, and every time in the record of the requests falls after the
    last S0 reading ended and before the first S1 reading started."""
    rank = {key: i for i, key in enumerate(READING_ORDER)}
    present = sorted((r for r in readings if (r["state"], r["arm"]) in rank),
                     key=lambda r: rank[(r["state"], r["arm"])])
    problems, timed = [], []
    for r in present:
        if _time(r.get("started_utc")) is None:
            problems.append(f"order: {_name(r)}: no start time")
        else:
            timed.append(r)
    for prev, cur in zip(timed, timed[1:]):
        if not _time(prev["started_utc"]) < _time(cur["started_utc"]):
            problems.append(f"order: {_name(cur)} started at {cur['started_utc']}, not after "
                            f"{_name(prev)} ({prev['started_utc']})")
    if not record:
        return problems
    rows, meta = record.get("requests") or [], record.get("settle")
    times = [("the start of the requests", (meta or {}).get("started_utc"))] if meta is not None else []
    times += [(f"request {r.get('index', i)}", r.get("utc")) for i, r in enumerate(rows)]
    times += [("the end of the wait for the engines", meta.get("finished_utc"))] if meta is not None else []
    s0 = [r for r in present if r["state"] == "S0"]
    s1 = [r for r in present if r["state"] == "S1"]
    after = _time(s0[-1].get("finished_utc")) if s0 else None
    before = _time(s1[0].get("started_utc")) if s1 else None
    if s0 and after is None:
        problems.append(f"order: {_name(s0[-1])}: no finish time")
    untimed = [what for what, value in times if _time(value) is None]
    early = [what for what, value in times if after is not None and (t := _time(value)) is not None and t <= after]
    late = [what for what, value in times if before is not None and (t := _time(value)) is not None and t >= before]
    if untimed:
        problems.append(f"order: no time for {', '.join(untimed)}")
    if early:
        problems.append(f"order: {', '.join(early)} not after {_name(s0[-1])} ended "
                        f"({s0[-1]['finished_utc']})")
    if late:
        problems.append(f"order: {', '.join(late)} not before {_name(s1[0])} started ({s1[0]['started_utc']})")
    return problems


def state_valid(readings: list[dict], all_readings: list[dict] | None = None,
                requests: dict | None = None) -> tuple[bool, list[str]]:
    """Every rule for one state. rule_deployment, rule_arms and rule_order run
    over all_readings (every reading of the session) when given: a change of the
    Deployment, of an arm's tag or of the order anywhere in the session makes
    every state invalid. requests is the session's record of the requests
    (load_requests); S1 is invalid without a record that shows the protocol's
    requests. S0 needs no record, but the times of one that exists must come
    after the S0 readings."""
    problems = []
    states = {r["state"] for r in readings}
    arms = sorted(r["arm"] for r in readings)
    if len(states) != 1 or arms != sorted(ARMS):
        return False, [f"readings: expected one reading per arm of one state, got "
                       f"{', '.join(_name(r) for r in readings) or 'none'}"]
    state = states.pop()
    problems += rule_engine_pods(readings)
    problems += rule_engines_unchanged(readings)
    for r in readings:
        problems += rule_reading(r)
    for r in readings:
        problems += rule_engines_during_reading(r)
    for r in readings:
        problems += rule_image(r)
    everything = all_readings if all_readings is not None else readings
    problems += rule_deployment(everything)
    problems += rule_arms(everything)
    problems += rule_order(everything, requests)
    for r in readings:
        problems += rule_stable(r)
    if state == "S0":
        problems += rule_s0(readings)
    else:
        problems += rule_s1(readings)
        problems += rule_requests(requests)
    return not problems, problems


# --- Reading the cluster --------------------------------------------------------------

def engine_listing(kube: Kube) -> list[dict]:
    """The live engine pods as kubectl lists them."""
    return _live(json.loads(kube.run("get", "pods", "-l", ENGINE_SELECTOR, "-o", "json",
                                     namespace=ENGINE_NAMESPACE))["items"])


def pod_entries(listing: list[dict]) -> list[dict]:
    """Name, UID, readiness and restart count of each pod of a listing. The count is
    summed over the pod's containers, like cluster.Pod.restarts: each container's
    count only grows, so for the same UID an equal sum means no container restarted."""
    return sorted(({"name": p["metadata"]["name"], "uid": p["metadata"]["uid"], "ready": _is_ready(p),
                    "restart_count": sum(s["restart_count"] for s in container_states(p).values())}
                   for p in listing), key=lambda p: p["name"])


def engine_pods(kube: Kube) -> list[dict]:
    """The live engine pods: name, UID, readiness and restart count (pod_entries)."""
    return pod_entries(engine_listing(kube))


def engine_images(listing: list[dict]) -> dict[str, list[str]]:
    """Each pod's container images as the pod's spec gives them, by pod name.
    For the table's line of the cluster; no rule reads it."""
    return {p["metadata"]["name"]: [c.get("image") for c in (p.get("spec") or {}).get("containers") or []]
            for p in listing}


NODE_INFO = ("kubeletVersion", "osImage", "containerRuntimeVersion", "architecture")


def node_info(kube: Kube) -> dict:
    """The cluster's node: its name and the NODE_INFO fields of its status.nodeInfo.
    The cluster has one node; with another number, "error" says how many were
    found and "nodes" holds each. A read that fails is recorded under "error" too:
    no rule reads this, so it never stops a reading."""
    try:
        items = json.loads(kube.run("get", "nodes", "-o", "json"))["items"]
        nodes = [{"name": (n.get("metadata") or {}).get("name"),
                  **{k: ((n.get("status") or {}).get("nodeInfo") or {}).get(k) for k in NODE_INFO}}
                 for n in items]
    except (*READ_ERRORS, ValueError, KeyError, TypeError, AttributeError) as e:
        return {"error": _error(e)}
    if len(nodes) != 1:
        return {"error": f"found {len(nodes)} nodes, expected 1", "nodes": nodes}
    return nodes[0]


def gateway_pod(kube: Kube) -> dict:
    """The gateway's one live pod (cluster.gateway_state), or a dict with "error"."""
    items = json.loads(kube.run("get", "pods", "-l", GATEWAY_SELECTOR, "-o", "json",
                                namespace=GATEWAY_NAMESPACE))["items"]
    return gateway_state(items)


def deployment_container(kube: Kube) -> dict | None:
    """The gateway Deployment's container, without `image`. Read from the Deployment,
    not the pod: what V1-A holds fixed is what the cluster was told to run."""
    dep = json.loads(kube.run("get", "deployment", GATEWAY_DEPLOYMENT, "-o", "json", namespace=GATEWAY_NAMESPACE))
    containers = dep.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
    c = next((c for c in containers if c.get("name") == GATEWAY_CONTAINER), None)
    if c is None:
        return None
    return {k: v for k, v in c.items() if k != "image"}


def engine_page(kube: Kube, pod: str) -> str:
    return kube.run("get", "--raw", f"/api/v1/namespaces/{ENGINE_NAMESPACE}/pods/{pod}:{ENGINE_PORT}/proxy/metrics",
                    namespace=ENGINE_NAMESPACE)


def gateway_page(kube: Kube, pod: str) -> str:
    return kube.run("get", "--raw",
                    f"/api/v1/namespaces/{GATEWAY_NAMESPACE}/pods/{pod}:{GATEWAY_METRICS_PORT}/proxy/metrics",
                    namespace=GATEWAY_NAMESPACE)


READ_ERRORS = (subprocess.CalledProcessError, subprocess.TimeoutExpired)


def _error(e: Exception) -> str:
    stderr = getattr(e, "stderr", None)
    if isinstance(stderr, bytes):
        stderr = stderr.decode(errors="replace")
    return f"{type(e).__name__}: {(stderr or str(e)).strip()[:300]}"


ENGINE_PAGE = "engine-"          # engine-<pod>.txt: read before the gateway
ENGINE_PAGE_END = "end-engine-"  # end-engine-<pod>.txt: read again after it (V1-E); never matched by engine-*.txt


def read_engine_pages(kube: Kube, pods: list[str], out: Path | None,
                      prefix: str = ENGINE_PAGE) -> tuple[dict[str, str], dict[str, str]]:
    """Each engine's page; written to out/<prefix><pod>.txt when out is given.
    Returns the pages and the read errors, by pod."""
    pages, errors = {}, {}
    for pod in pods:
        try:
            pages[pod] = engine_page(kube, pod)
        except READ_ERRORS as e:
            errors[pod] = _error(e)
            continue
        if out is not None:
            (out / f"{prefix}{pod}.txt").write_text(pages[pod])
    return pages, errors


def poll_gateway(kube: Kube, pod: str, pods: list[str], out: Path) -> tuple[list[dict], int | None]:
    """Read the gateway page every 2 s until two consecutive reductions are stable,
    for at most 120 s on a monotonic clock (one kubectl read can itself take up
    to its own timeout). Every page is kept as gateway-<n>.txt. Returns the reads
    and the number of the accepted page, or None."""
    reads, previous = [], None
    start = time.monotonic()
    n = 0
    while True:
        n += 1
        utc = _now()
        try:
            text = gateway_page(kube, pod)
        except READ_ERRORS as e:
            reads.append({"n": n, "utc": utc, "error": _error(e)})
            previous = None
        else:
            (out / f"gateway-{n}.txt").write_text(text)
            try:
                current = reduce_gateway(text, pods)
            except ValueError as e:
                # Kept as a failed read: the page stays on disk, and the comparison starts again.
                reads.append({"n": n, "utc": utc, "file": f"gateway-{n}.txt", "error": _error(e)})
                previous = None
            else:
                reads.append({"n": n, "utc": utc, "file": f"gateway-{n}.txt", "kept_lines": len(current)})
                if stable(previous, current, pods):
                    (out / "gateway.txt").write_text(text)
                    return reads, n
                previous = current
        if time.monotonic() - start + READ_INTERVAL_S > STABLE_TIMEOUT_S:
            return reads, None
        time.sleep(READ_INTERVAL_S)


def read_state(kube: Kube, session: Path, state: str, arm: str, tag: str) -> int:
    """One reading of one state under one arm, written to <session>/<state>-<arm>/."""
    out = session / f"{state}-{arm}"
    if out.exists():
        raise SystemExit(f"{out} exists; a reading is never overwritten (a repeated state starts a new session)")
    harness = harness_commit()  # this repository's commit, when the command starts; for the table, no rule
    started = _now()
    # 1. Who runs: the engine pods, the gateway pod and its image, the Deployment's container, the node.
    listing = engine_listing(kube)
    before, images = pod_entries(listing), engine_images(listing)
    gateway = gateway_pod(kube)
    if "error" in gateway:
        raise SystemExit(f"cannot read the gateway: {gateway['error']}; nothing written")
    image = f"{IMAGE_REPOSITORY}:{tag}"
    local_id = local_image_id(image)
    container = deployment_container(kube)
    node = node_info(kube)
    out.mkdir(parents=True)
    names = [p["name"] for p in before]
    engine_errors, end_errors, reads, accepted, after, error = {}, {}, [], None, None, None
    try:
        # 2. The engines, just before the gateway.
        _, engine_errors = read_engine_pages(kube, names, out)
        # 3. The gateway, until its reduction is stable.
        reads, accepted = poll_gateway(kube, gateway["pod"], names, out)
        # 4. The engines again, accepted or not, for "the same at the end of a reading as at its start" (V1-E).
        _, end_errors = read_engine_pages(kube, names, out, prefix=ENGINE_PAGE_END)
        # 5. The engine pods again, for "the same pods at both readings".
        after = engine_pods(kube)
    except (*READ_ERRORS, ValueError) as e:
        # The directory exists now and a re-run refuses it, so the reading is recorded with
        # its error rather than left without reading.json behind a traceback.
        error = _error(e)
    reading = {
        "state": state, "arm": arm, "tag": tag, "image": image, "context": kube.context,
        "started_utc": started, "finished_utc": _now(),
        "pods_before": before, "pods_after": after, "engine_page_errors": engine_errors,
        "engine_page_errors_end": end_errors,
        "gateway": gateway, "local_image_id": local_id, "deployment_container": container,
        "gateway_reads": reads, "stable": accepted is not None,
        "accepted": f"gateway-{accepted}.txt" if accepted is not None else None,
        # Not read by any rule: what the table names about the code and the cluster.
        "harness": harness, "node": node, "engine_images": images,
    }
    if error is not None:
        reading["error"] = error
    (out / "reading.json").write_text(json.dumps(reading, indent=1) + "\n")
    loaded = load_reading(out)
    # The rules that this reading alone can break: one that fails means the reading cannot count,
    # so it is seen at once (exit 3), before the image is switched or the requests are sent.
    problems = (rule_reading(loaded) + rule_image(loaded) + rule_stable(loaded)
                + rule_engines_during_reading(loaded) + rule_engine_pods([loaded]))
    if state == "S0" and loaded["reduction"] is not None:
        problems += rule_s0([loaded])
    print(f"{out.name}: gateway {gateway['pod']}, image {image}, {len(reads)} gateway reads, "
          f"{'stable' if accepted is not None else 'NOT stable'}")
    if loaded["reduction"] is not None:
        for pod, c in counts(loaded["reduction"], names).items():
            print(f"  {pod}: {c['histogram']} histogram lines, {c['percentile']} percentile lines")
    errors = ([f"engine page of {pod} at the start: {e}" for pod, e in engine_errors.items()]
              + [f"engine page of {pod} at the end: {e}" for pod, e in end_errors.items()])
    for p in problems + errors:
        print(f"  problem: {p}")
    if "error" in node:
        print(f"  note: node: {node['error']} (recorded; not a rule)")
    print(f"wrote {out}")
    return 3 if problems else 0


def load_reading(path: Path) -> dict:
    """reading.json with the engine pages, the accepted gateway page and its reduction."""
    reading = json.loads((path / "reading.json").read_text())
    # The page files are the record of which engines were read; a page that failed to read has none.
    # end-engine-*.txt does not match engine-*.txt: the second read never stands for the first.
    reading["engine_pages"] = {f.name[len(ENGINE_PAGE):-len(".txt")]: f.read_text()
                               for f in sorted(path.glob(f"{ENGINE_PAGE}*.txt"))}
    reading["engine_pages_end"] = {f.name[len(ENGINE_PAGE_END):-len(".txt")]: f.read_text()
                                   for f in sorted(path.glob(f"{ENGINE_PAGE_END}*.txt"))}
    accepted = path / "gateway.txt"
    reading["gateway_page"] = accepted.read_text() if reading.get("stable") and accepted.exists() else None
    reading["reduction"] = None
    if reading["gateway_page"] is not None:
        try:
            reading["reduction"] = reduce_gateway(reading["gateway_page"], engine_names(reading))
        except ValueError as e:
            # The table marks the state invalid (rule_stable) instead of stopping at a traceback.
            reading["gateway_page_error"] = str(e)
    return reading


# --- The requests between S0 and S1 ------------------------------------------------------

def prompt(i: int) -> list[dict]:
    # Distinct prompts (section 5.20). Under the random router their content does not
    # matter to the routing; short ones keep each request quick on the CPU engines.
    return [{"role": "user", "content": f"Request {i}: name one thing that is the colour of the number {i}."}]


def prompt_digest(messages: list[dict]) -> str:
    """The sha256 of a request's messages: enough for the record to show that
    the prompts were distinct (section 5.20)."""
    return hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()


def settle(kube: Kube, pods: list[str]) -> dict:
    """Wait until each engine's histogram sample lines have stayed unchanged for
    10 s, reading every 2 s, for at most 300 s. The same lines that the rule
    "the engines did not change" compares."""
    start = time.monotonic()
    last, since, reads = None, None, 0
    while True:
        reads += 1
        try:
            lines = {pod: engine_histogram_lines(engine_page(kube, pod)) for pod in pods}
        except (*READ_ERRORS, ValueError):
            # A read that fails, or a page that does not parse, shows no engine unchanged:
            # the quiet window starts again at the next good read.
            lines = None
        now = time.monotonic()
        if lines is not None and lines == last:
            if now - since >= SETTLE_QUIET_S:
                return {"settled": True, "waited_s": round(now - start, 1), "reads": reads}
        else:
            last, since = lines, now
        if now - start + READ_INTERVAL_S > SETTLE_TIMEOUT_S:
            return {"settled": False, "waited_s": round(now - start, 1), "reads": reads}
        time.sleep(READ_INTERVAL_S)


def send_requests(kube: Kube, session: Path, count: int, max_tokens: int, routing_strategy: str) -> int:
    """The requests between S0 and S1, one after another, then the wait for the
    engines to settle. The requests go through a port-forward to the Envoy
    Service; the protocol's "no port-forward" is about the readings."""
    path, settle_path = session / "requests.jsonl", session / "settle.json"
    if path.exists() or settle_path.exists():
        raise SystemExit(f"{path} or {settle_path} exists; the requests are sent once per session")
    session.mkdir(parents=True, exist_ok=True)
    harness = harness_commit()  # this repository's commit, when the command starts; for the table, no rule
    pods = [p["name"] for p in engine_pods(kube)]
    started = _now()
    rows = []
    # Each row is written and flushed as its request returns: a run that stops part-way leaves
    # its real count, which fails rule_requests, and the file blocks a second run in this session.
    with gateway_port(kube) as port, path.open("x") as f:
        for i in range(count):
            messages, sent = prompt(i), _now()
            res = send_chat(port, MODEL, messages, max_tokens, routing_strategy=routing_strategy)
            row = {"index": i, "utc": sent, "prompt_sha256": prompt_digest(messages), "status": res["status"],
                   "latency_s": res["latency_s"], "target_pod": res["target_pod"], "error": res["error"]}
            f.write(json.dumps(row) + "\n")
            f.flush()
            rows.append(row)
            print(f"{i:3d} {res['status']} -> {res['target_pod']} {res['latency_s']} s")
    failed = [r["index"] for r in rows if r["status"] != 200]
    meta = {"started_utc": started, "count": count, "max_tokens": max_tokens, "model": MODEL,
            "routing_strategy": routing_strategy, "engine_pods": pods, "failed": failed, "harness": harness}
    if failed:
        settle_path.write_text(json.dumps({**meta, "settled": False, "why": "requests failed",
                                           "finished_utc": _now()}, indent=1) + "\n")
        print(f"requests {failed} did not return 200; the engines were not waited for")
        return 3
    result = settle(kube, pods)
    settle_path.write_text(json.dumps({**meta, **result, "finished_utc": _now()}, indent=1) + "\n")
    print(f"engines {'settled' if result['settled'] else 'did NOT settle'} after {result['waited_s']} s; "
          f"wrote {path} and {settle_path}")
    return 0 if result["settled"] else 3


# --- The smoke (step 1) --------------------------------------------------------------------

def smoke(kube: Kube, session: Path) -> int:
    """One gateway reading and one engine reading on whatever image runs. It shows
    whether the proxy path works, what a just-started engine exports and how many
    lines the reduction keeps. Not a result."""
    out = session / "smoke"
    if out.exists():
        raise SystemExit(f"{out} exists")
    gateway = gateway_pod(kube)
    if "error" in gateway:
        raise SystemExit(f"cannot read the gateway: {gateway['error']}; nothing written")
    engines = engine_pods(kube)
    names = [p["name"] for p in engines]
    out.mkdir(parents=True)
    pages, errors = read_engine_pages(kube, names, out)
    text = gateway_page(kube, gateway["pod"])
    (out / "gateway.txt").write_text(text)
    reduction = reduce_gateway(text, names)
    page = parse_page(text)
    # Which gateway histogram families carry an engine pod: any that is not an
    # engine's own (a gateway request-path histogram) would differ between arms in S1.
    with_pod = sorted({f for s in page.samples if (f := histogram_family(page, s)) and s.label("pod") in names})
    summary = {
        "note": "a smoke of docs/design.md, section 5.20, step 1: not a result",
        "utc": _now(), "gateway": gateway, "engines": engines, "engine_page_errors": errors,
        "reduction_counts": counts(reduction, names),
        "gateway_histogram_families_with_an_engine_pod": with_pod,
        "engine_histogram_families": {pod: histogram_families(t) for pod, t in pages.items()},
        "engine_histogram_lines": {pod: len(engine_histogram_lines(t)) for pod, t in pages.items()},
    }
    (out / "smoke.json").write_text(json.dumps(summary, indent=1) + "\n")
    print("SMOKE, not a result (docs/design.md, section 5.20, step 1)")
    print(f"gateway pod {gateway['pod']}, image {gateway['image']}")
    for pod, c in summary["reduction_counts"].items():
        print(f"reduction, {pod}: {c['histogram']} histogram lines, {c['percentile']} percentile lines")
    print(f"gateway histogram families with an engine pod: {', '.join(with_pod) or 'none'}")
    for pod, families in summary["engine_histogram_families"].items():
        print(f"engine {pod}: {summary['engine_histogram_lines'][pod]} histogram lines in "
              f"{len(families)} families: {', '.join(families) or 'none'}")
    for pod, e in errors.items():
        print(f"engine {pod}: not read: {e}")
    print(f"any engine histogram line: {any(summary['engine_histogram_lines'].values())}")
    print("first lines of the reduction:")
    for line in reduction[:10]:
        print(f"  {line}")
    print(f"wrote {out}")
    return 0


# --- The table ----------------------------------------------------------------------------

PLACED_PAGES = re.compile(r"^((end-)?engine-.*|gateway(-\d+)?)\.txt$")


def _shown(path: Path) -> str:
    """A path as the table may print it: relative to the repository, else its name only."""
    try:
        return Path(path).resolve().relative_to(REPO.resolve()).as_posix()
    except ValueError:
        return Path(path).name


def load_session(session: Path) -> dict[tuple[str, str], dict]:
    missing = [f"{s}-{a}" for s, a in READING_ORDER if not (session / f"{s}-{a}" / "reading.json").exists()]
    if missing:
        raise SystemExit(f"{session}: no reading {', '.join(missing)}")
    readings = {}
    for s, a in READING_ORDER:
        r = load_reading(session / f"{s}-{a}")
        if (r["state"], r["arm"]) != (s, a):
            raise SystemExit(f"{session / f'{s}-{a}'} holds the reading of {r['state']}-{r['arm']}")
        readings[(s, a)] = r
    return readings


def load_requests(session: Path) -> dict:
    """The session's record of the requests: the rows of requests.jsonl and the
    dict of settle.json, each None when its file is missing or cannot be read;
    the errors of the files that could not be read, and their names under
    "unreadable", so that a file that exists is never reported as missing."""
    record, errors, unreadable = {"requests": None, "settle": None}, [], []
    path, settle_path = session / "requests.jsonl", session / "settle.json"
    if path.exists():
        try:
            rows = [(n, json.loads(line)) for n, line in enumerate(path.read_text().splitlines(), 1)
                    if line.strip()]
        except json.JSONDecodeError as e:
            errors.append(f"requests.jsonl is not JSON lines: {e}")
            unreadable.append(path.name)
        else:
            if bad := [str(n) for n, row in rows if not isinstance(row, dict)]:
                errors.append(f"requests.jsonl lines {', '.join(bad)} are not JSON objects")
                unreadable.append(path.name)
            else:
                record["requests"] = [row for _, row in rows]
    if settle_path.exists():
        try:
            meta = json.loads(settle_path.read_text())
        except json.JSONDecodeError as e:
            errors.append(f"settle.json is not JSON: {e}")
            unreadable.append(settle_path.name)
        else:
            if isinstance(meta, dict):
                record["settle"] = meta
            else:
                errors.append("settle.json is not a JSON object")
                unreadable.append(settle_path.name)
    record["errors"], record["unreadable"] = errors, unreadable
    return record


def evaluate(readings: dict[tuple[str, str], dict], requests: dict | None = None) -> dict[str, dict]:
    """For each state: valid or not, the problems, and the differences between the
    arms' reductions. requests is the session's record of the requests (load_requests)."""
    everything = [readings[k] for k in READING_ORDER]
    result = {}
    for state in STATES:
        pair = [readings[(s, a)] for s, a in READING_ORDER if s == state]
        valid, problems = state_valid(pair, everything, requests)
        base, head = readings[(state, "base")]["reduction"], readings[(state, "head")]["reduction"]
        diff = differences(base, head) if base is not None and head is not None else None
        result[state] = {"valid": valid, "problems": problems, "differences": diff}
    return result


def _requests_line(record: dict) -> str | None:
    rows = record.get("requests")
    if rows is None:
        return None
    ok = sum(1 for r in rows if r.get("status") == 200)
    by_pod = Counter(r.get("target_pod") for r in rows)
    meta = record.get("settle") or {}
    served = ", ".join(f"{pod} {n}" for pod, n in sorted(by_pod.items(), key=lambda kv: str(kv[0])))
    settled = (f"; engines unchanged for {SETTLE_QUIET_S:.0f} s after {meta.get('waited_s')} s"
               if meta.get("settled") else "; engines did not settle")
    return (f"- requests between S0 and S1: {len(rows)}, {ok} with status 200, max_tokens "
            f"{meta.get('max_tokens')}, routing strategy {meta.get('routing_strategy')}; served by {served}{settled}")


NOT_RECORDED = "not recorded"
CHANGED = "with uncommitted changes in harness/ or cluster/"


def _node_fields(node: dict) -> str:
    return "kubelet " + ", ".join(str(node.get(k) or "n/a") for k in NODE_INFO)


def _node_text(node) -> str:
    """A reading's node as the table prints it: its NODE_INFO fields, or what was
    found instead of one node. A read that failed prints only the error's kind:
    kubectl's stderr can name local paths, and its full text stays in reading.json."""
    if not isinstance(node, dict):
        return NOT_RECORDED
    if "error" not in node:
        return _node_fields(node)
    if "nodes" not in node:  # the read failed (node_info's _error: "<kind>: <text>")
        kind = str(node["error"]).split(":", 1)[0]
        return f"node not read ({kind})" if kind.isidentifier() else "node not read"
    found = ", ".join(f"{n.get('name')} ({_node_fields(n)})" for n in node.get("nodes") or [])
    return f"{node['error']}: {found}" if found else node["error"]


def _engine_image_text(images) -> str:
    """A reading's engine images as the table prints them: once if every engine pod
    runs the same, otherwise by pod."""
    if not isinstance(images, dict):
        return NOT_RECORDED
    if not images:
        return "no engine pod"
    per_pod = {pod: ", ".join(str(i) for i in imgs) or "no container" for pod, imgs in sorted(images.items())}
    if len(set(per_pod.values())) == 1:
        return next(iter(per_pod.values()))
    return ", ".join(f"{pod} {text}" for pod, text in per_pod.items())


def _once_or_by_reading(texts: dict[str, str]) -> str:
    """One text if every reading gives the same, otherwise each reading's, in reading order."""
    if len(set(texts.values())) == 1:
        return next(iter(texts.values()))
    return "by reading: " + ", ".join(f"{name} [{text}]" for name, text in texts.items())


def _cluster_line(readings: dict[tuple[str, str], dict]) -> str:
    """The line of the cluster: the kube context, the node and the engines' image.
    Not a rule: no state's validity depends on it."""
    first = readings[READING_ORDER[0]]
    names = [f"{s}-{a}" for s, a in READING_ORDER]
    node = _once_or_by_reading({n: _node_text(readings[k].get("node")) for n, k in zip(names, READING_ORDER)})
    image = _once_or_by_reading({n: _engine_image_text(readings[k].get("engine_images"))
                                 for n, k in zip(names, READING_ORDER)})
    return (f"- cluster: kube context {first.get('context')}; node: {node}; engines: Deployment "
            f"{ENGINE_DEPLOYMENT} ({ENGINE_NAMESPACE}), model {MODEL}, image {image}")


def _harness_text(harness) -> str:
    """One record's harness commit (replay.harness_commit) as the table prints it."""
    if not isinstance(harness, dict) or "commit" not in harness:
        return NOT_RECORDED
    if not harness["commit"]:
        return "commit not known (git failed)"
    if harness.get("changed") is None:
        return f"{harness['commit']}, changes not known"
    return f"{harness['commit']} {CHANGED}" if harness["changed"] else harness["commit"]


def _harness_line(readings: dict[tuple[str, str], dict], record: dict) -> str:
    """The commit of this repository that wrote each record of the session: the four
    readings and settle.json. Once if every record has the same commit and none a
    change in harness/ or cluster/, otherwise each record's. Not a rule."""
    records = {f"{s}-{a}": readings[(s, a)].get("harness") for s, a in READING_ORDER}
    records["settle.json"] = (record.get("settle") or {}).get("harness")
    clean = all(isinstance(h, dict) and isinstance(h.get("commit"), str) and h["commit"] and h.get("changed") is False
                for h in records.values())
    commits = {h["commit"] for h in records.values()} if clean else set()
    if clean and len(commits) == 1:
        return (f"- harness: commit {commits.pop()} in every record of the session (the four readings and "
                "settle.json), none with uncommitted changes in harness/ or cluster/")
    return "- harness, by record: " + "; ".join(f"{name} {_harness_text(h)}" for name, h in records.items())


def table(session: Path, out: Path | None = None) -> str:
    """The table as Markdown: for each reading, the image ID and the lines kept per
    engine pod; for each state, validity and the differences between the arms."""
    session = Path(session)
    readings = load_session(session)
    record = load_requests(session)
    states = evaluate(readings, record)
    command = (f"uv run python -m harness.gatewayexport table --session {_shown(session)}"
               + (f" --out {_shown(out)}" if out is not None else ""))
    lines = [
        f"# The gateway's export of engine histograms, base and head ({session.name})",
        "",
        f"Made by `{command}` from the four readings of the session. docs/design.md, section 5.20.",
        "",
        f"- base: `{IMAGE_REPOSITORY}:{readings[('S0', 'base')]['tag']}`",
        f"- head: `{IMAGE_REPOSITORY}:{readings[('S0', 'head')]['tag']}`",
        _cluster_line(readings),
        _harness_line(readings, record),
    ]
    if (req := _requests_line(record)) is not None:
        lines.append(req)
    # One row per reading, in reading order; the engine pods are the same in every valid state.
    lines += ["", "| state | image | read at (UTC) | running image ID | histogram lines per engine pod | "
              "percentile lines per engine pod |", "|---|---|---|---|---|---|"]
    for s, a in READING_ORDER:
        r = readings[(s, a)]
        image_id = f"sha256:{_digest(r['gateway'].get('image_id'))}" if r["gateway"].get("image_id") else "n/a"
        if r["reduction"] is None:
            kept = ["no accepted page"] * 2
        else:
            c = counts(r["reduction"], engine_names(r))
            kept = [", ".join(f"{pod} {c[pod][kind]}" for pod in c) for kind in ("histogram", "percentile")]
        lines.append(f"| {s} | {a} | {r.get('started_utc', 'n/a')} | {image_id} | {kept[0]} | {kept[1]} |")
    lines += ["", "| state | valid | differences between base and head | problems |", "|---|---|---|---|"]
    for state in STATES:
        st = states[state]
        diff = "n/a" if st["differences"] is None else str(sum(map(len, st["differences"])))
        problems = "; ".join(p.replace("|", "\\|") for p in st["problems"]) or "none"
        lines.append(f"| {state} | {'yes' if st['valid'] else 'no'} | {diff} | {problems} |")
    passes = all(st["valid"] and st["differences"] is not None and not any(st["differences"])
                 for st in states.values())
    lines += [
        "",
        "Notes:",
        "- A reading is the gateway's /metrics page read through the API server's pod proxy, "
        "once two reads 2 s apart gave the same reduction with lines for both engine pods. The "
        "reduction keeps the sample lines of each histogram family and of its _p50, _p90 and "
        f"_p99 gauges whose `pod` label is an engine pod, with `gateway_pod` set to {MASK}, sorted.",
        "- A difference is a line that one arm's reduction has and the other lacks, in the same state.",
        "- The reductions are placed beside this table; the pages stay in the session directory under runs/.",
        "",
        f"**Evidence {'passes' if passes else 'does not pass'}**: both states valid and no difference "
        f"in either: {'yes' if passes else 'no'}.",
    ]
    return "\n".join(lines) + "\n"


def _difference_text(diff: tuple[list[str], list[str]]) -> str:
    only_base, only_head = diff
    return ("# only in base\n" + "".join(f"{line}\n" for line in only_base)
            + "# only in head\n" + "".join(f"{line}\n" for line in only_head))


def placed_files(session: Path, out: Path) -> dict[str, str]:
    """The files the table command places, by name: the table, the four reductions
    and the differences per state, if any. Never a page."""
    readings = load_session(session)
    states = evaluate(readings, load_requests(session))
    files = {"table.md": table(session, out)}
    for s, a in READING_ORDER:
        reduction = readings[(s, a)]["reduction"]
        if reduction is not None:
            files[f"{s}-{a}.txt"] = "".join(f"{line}\n" for line in reduction)
    for state in STATES:
        diff = states[state]["differences"]
        if diff is not None and any(diff):
            files[f"{state}-differences.txt"] = _difference_text(diff)
    return files


def privacy_hits(files: dict[str, str]) -> list[str]:
    """`file:line: what` for every path, laptop user or host, or git identity found."""
    patterns = GENERIC_PATTERNS + identity_patterns(REPO)
    return [f"{name}:{n}: {what}" for name, text in files.items()
            for n, line in enumerate(text.split("\n"), 1) for what, rx in patterns if rx.search(line)]


def write_table(session: Path, out: Path) -> list[str]:
    session, out = Path(session), Path(out)
    if out.exists():
        raise SystemExit(f"{out} exists; a results directory is never overwritten")
    if out.resolve().is_relative_to(session.resolve()):
        raise SystemExit(f"{out} is inside the session {session}: the pages stay there, the results go elsewhere")
    files = placed_files(session, out)
    if pages := [n for n in files if PLACED_PAGES.match(n)]:
        raise SystemExit(f"refusing to place pages: {', '.join(pages)}")
    if hits := privacy_hits(files):
        raise SystemExit("privacy check found, nothing written:\n" + "\n".join(hits))
    out.mkdir(parents=True)
    for name, text in files.items():
        (out / name).write_text(text)
    return sorted(files)


# --- CLI ---------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("smoke", help="step 1: one gateway and one engine reading; not a result")
    p.add_argument("--session", type=Path, required=True)
    p.add_argument("--context", default=CONTEXT)

    p = sub.add_parser("read", help="one reading of one state under one arm")
    p.add_argument("--session", type=Path, required=True)
    p.add_argument("--state", choices=STATES, required=True)
    p.add_argument("--arm", choices=ARMS, required=True)
    p.add_argument("--tag", required=True, help=f"the arm's {IMAGE_REPOSITORY} tag (its commit)")
    p.add_argument("--context", default=CONTEXT)

    p = sub.add_parser("requests", help="the chat completions between S0 and S1, then the wait")
    p.add_argument("--session", type=Path, required=True)
    p.add_argument("--count", type=int, default=REQUEST_COUNT)
    p.add_argument("--max-tokens", type=int, default=REQUEST_MAX_TOKENS)
    # random, not prefix-cache (V1-D (a)). At the base, with the remote tokenizer on, as on this
    # cluster, the prefix-cache router makes a remote tokenizer for the model on the first request
    # it routes. With no tokenizer endpoint configured, it points at one of the model's ready
    # pods, picked at random (prefixcache/tokenizer_pool.go, findEndpointForModel), and posts
    # there each routed request's prompt and a health probe every 30 s. That can
    # change that engine's http histograms between two readings of S1. A random request makes
    # no tokenizer. The table counts S1 only with random, 20 requests and max_tokens 16
    # (rule_requests).
    p.add_argument("--routing-strategy", default=ROUTING_STRATEGY)
    p.add_argument("--context", default=CONTEXT)

    p = sub.add_parser("table", help="the table and the reductions, into a new results directory")
    p.add_argument("--session", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)

    args = ap.parse_args(argv)
    if args.command == "table":
        for name in write_table(args.session, args.out):
            print(args.out / name)
        return 0
    kube = Kube(args.context, ENGINE_NAMESPACE)
    if args.command == "smoke":
        return smoke(kube, args.session)
    if args.command == "read":
        return read_state(kube, args.session, args.state, args.arm, args.tag)
    return send_requests(kube, args.session, args.count, args.max_tokens, args.routing_strategy)


if __name__ == "__main__":
    sys.exit(main())
