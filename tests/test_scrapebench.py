import gzip
import json
import re
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import pytest

from harness import scrapebench as sb
from harness.pprofscrub import _put_varint

ROOT = Path(__file__).resolve().parent.parent
RUNNER = ROOT / "bench" / "run-scrape-bench.sh"

M = "github.com/vllm-project/aibrix/pkg/metrics."
WORKER = "github.com/vllm-project/aibrix/pkg/cache.(*Store).worker"
FETCH = M + "(*EngineMetricsFetcher).fetchMetricsFromURL"


# --- A small profile encoder, for synthetic profiles -------------------------

def _field(number: int, payload) -> bytes:
    if isinstance(payload, int):
        return _put_varint(number << 3 | 0) + _put_varint(payload)
    return _put_varint(number << 3 | 2) + _put_varint(len(payload)) + payload


def _packed(values) -> bytes:
    return b"".join(_put_varint(v) for v in values)


def encode(sample_types, samples, packed=True, gz=True) -> bytes:
    """A perftools Profile. `samples` is a list of (stack, values); a stack is a
    list of locations, leaf first, and a location is a list of function names,
    innermost (inlined) first, as in a real profile."""
    strings = [""]

    def s(text):
        if text not in strings:
            strings.append(text)
        return strings.index(text)

    out = b""
    for t in sample_types:
        out += _field(1, _field(1, s(t)) + _field(2, s("count")))
    functions, locations = {}, {}
    for stack, values in samples:
        loc_ids = []
        for loc in stack:
            key = tuple(loc)
            if key not in locations:
                locations[key] = len(locations) + 1
                for name in loc:
                    functions.setdefault(name, len(functions) + 1)
            loc_ids.append(locations[key])
        if packed:
            body = _field(1, _packed(loc_ids)) + _field(2, _packed(values))
        else:
            body = b"".join(_field(1, i) for i in loc_ids) + b"".join(_field(2, v) for v in values)
        out += _field(2, body)
    for key, loc_id in locations.items():
        lines = b"".join(_field(4, _field(1, functions[name]) + _field(2, 10)) for name in key)
        out += _field(4, _field(1, loc_id) + lines)
    for name, fn_id in functions.items():
        out += _field(5, _field(1, fn_id) + _field(2, s(name)))
    for text in strings:
        out += _put_varint(6 << 3 | 2) + _put_varint(len(text.encode())) + text.encode()
    return gzip.compress(out) if gz else out


def stack(*names):
    """A stack of single-function locations, given caller first (as one reads
    it) and stored leaf first."""
    return [[n] for n in reversed(names)]


def emit(*names):
    return stack(WORKER, M + "EmitMetricToPrometheus", *names)


def fetch(*names):
    return stack(WORKER, M + "(*EngineMetricsFetcher).fetchTypedMetrics", FETCH, *names)


# CPU samples: (samples, cpu ns). 100 samples in all, 80 under the worker, and
# each of the eight group functions on some stack.
CPU = [
    (stack("runtime.gcBgMarkWorker", "runtime.scanobject"), [20, 200]),
    (fetch(M + "parseFamilies", "expfmt.parse"), [40, 400]),
    (fetch(M + "mergeEngineSeries"), [4, 40]),
    (fetch(M + "mergeSGLangDPSeries"), [1, 10]),
    (fetch("net/http.(*Client).Do"), [3, 30]),
    (stack(WORKER, M + "(*EngineMetricsFetcher).fetchTypedMetrics", M + "GetHistogramValue", "fmt.Sprintf"), [3, 30]),
    # GetPercentile twice on one stack (recursion is counted once).
    (emit(M + "(*HistogramMetricValue).GetPercentile", M + "(*HistogramMetricValue).GetPercentile"), [6, 60]),
    (emit(M + "(*histogramCollector).Set", "strconv.ParseFloat"), [2, 20]),
    (emit(M + "buildMetricLabels", M + "DefaultMetricLabels"), [5, 50]),
    (emit(M + "orderedGaugeLabelValues"), [2, 20]),
    (emit("runtime.mallocgc"), [4, 40]),
    (stack(WORKER, "github.com/vllm-project/aibrix/pkg/cache.(*Store).worker.func1"), [10, 100]),
]

# pprof's cum% under the focus for CPU, computed by hand from CPU above (of 80).
CUM = {
    WORKER: 100.0,
    FETCH: 60.0,                                   # 40 + 4 + 1 + 3
    M + "parseFamilies": 50.0,
    M + "(*HistogramMetricValue).GetPercentile": 7.5,
    M + "buildMetricLabels": 6.25,
    M + "mergeEngineSeries": 5.0,
    M + "GetHistogramValue": 3.75,
    M + "(*histogramCollector).Set": 2.5,
    M + "orderedGaugeLabelValues": 2.5,
    M + "mergeSGLangDPSeries": 1.25,
}


def top_text(cum: dict, focus: str = sb.FOCUS, kind: str = "cpu") -> str:
    """Text in the shape of `go tool pprof -top -cum -nodefraction=0 -focus ...`
    (checked against go1.22.6's output on the smoke profile, 2026-12-09)."""
    rows = "".join(f"         0     0%     0%      0.80s {pct:.2f}%  {name}\n"
                   for name, pct in sorted(cum.items(), key=lambda kv: -kv[1]))
    return (f"File: cache-1d3b1b00.test\nType: {kind}\nActive filters:\n   focus={focus}\n"
            "Showing nodes accounting for 0.80s, 100% of 0.80s total\n"
            "      flat  flat%   sum%        cum   cum%\n" + rows)


def cpu_profile():
    return sb.parse_profile(encode(["samples", "cpu"], CPU))


# --- Reading profiles ------------------------------------------------------------

def test_parse_profile_reads_types_and_function_sets():
    p = cpu_profile()
    assert p.sample_types == ["samples", "cpu"]
    assert len(p.samples) == len(CPU)
    sample = p.samples[1]
    assert M + "parseFamilies" in sample.names and WORKER in sample.names
    assert sample.values == (40, 400)
    # fetch() puts four frames above the worker: five in all, leaf first.
    assert sample.depth == 5
    assert sample.stack == ("expfmt.parse", M + "parseFamilies", FETCH,
                            M + "(*EngineMetricsFetcher).fetchTypedMetrics", WORKER)


def test_parse_profile_packed_unpacked_and_plain_agree():
    a = sb.parse_profile(encode(["samples", "cpu"], CPU, packed=True))
    b = sb.parse_profile(encode(["samples", "cpu"], CPU, packed=False, gz=False))
    assert a.samples == b.samples


def test_parse_profile_expands_inlined_lines():
    # One location holding two lines: parseFamilies inlined into fetchMetricsFromURL.
    s = [([[M + "parseFamilies", FETCH], [WORKER]], [5])]
    p = sb.parse_profile(encode(["samples"], s))
    assert p.samples[0][0] == {M + "parseFamilies", FETCH, WORKER}
    # Two locations, three frames: the runtime counted the inlined call too.
    assert p.samples[0].depth == 3
    assert p.samples[0].stack == (M + "parseFamilies", FETCH, WORKER)


# --- Shares ----------------------------------------------------------------------

def test_shares_of_the_cpu_profile():
    s = sb.shares(cpu_profile(), "samples")
    assert s["total"] == 100 and s["focus_total"] == 80
    g = {k: v["value"] for k, v in s["groups"].items()}
    assert g == {
        "item1": 3 + 6 + 2,    # GetHistogramValue, GetPercentile (once, though twice on the stack), Set
        "item2": 5 + 2,        # buildMetricLabels (with DefaultMetricLabels under it), orderedGaugeLabelValues
        "parsing": 40,
        "item4": 4,
        "fetch": 3,            # fetchMetricsFromURL less parseFamilies and both merges
        "rest": 1 + 4 + 10,    # mergeSGLangDPSeries, other work in Emit, the worker's own
    }
    assert sum(g.values()) == 80
    # Integer counts only: a share is made from them by share(), in one way.
    assert s["groups"]["parsing"] == {"value": 40}
    assert sb.group_share(s, "parsing") == Fraction(1, 2)
    assert sb.share(s["groups"]["parsing"]["value"], s["total"]) == Fraction(2, 5)
    assert s["overlap"] == {"value": 0}
    # No record counts (stack records are not samples).
    assert "focus_samples" not in s and "samples" not in s["overlap"]


def test_shares_use_the_requested_sample_type():
    s = sb.shares(cpu_profile(), "cpu")
    assert s["focus_total"] == 800 and s["groups"]["parsing"]["value"] == 400


def test_a_sample_in_two_groups_counts_in_both_and_as_overlap():
    samples = [
        (emit(M + "buildMetricLabels", M + "GetHistogramValue"), [2]),
        (stack(WORKER, M + "parseFamilies"), [8]),
    ]
    p = sb.parse_profile(encode(["samples"], samples))
    s = sb.shares(p, "samples")
    assert s["groups"]["item1"]["value"] == 2 and s["groups"]["item2"]["value"] == 2
    assert s["overlap"] == {"value": 2}
    assert s["groups"]["rest"]["value"] == 0
    # Together is a union, not a sum.
    assert sb.union(p, "samples", ["item1", "item2"]) == {"value": 2, "focus_total": 10}


def test_focus_must_be_the_worker_itself():
    # worker.func1 alone does not match the focus; the worker frame is needed.
    samples = [(stack("github.com/vllm-project/aibrix/pkg/cache.(*Store).worker.func1", M + "parseFamilies"), [3])]
    s = sb.shares(sb.parse_profile(encode(["samples"], samples)), "samples")
    assert s["focus_total"] == 0


def test_group_patterns_do_not_match_other_functions_of_the_same_name():
    # (*SimpleMetricValue).GetHistogramValue and (*HistogramMetricValue).GetHistogramValue
    # are not item 1's package function; pkg/cache.buildMetricLabels is not item 2's.
    samples = [
        (stack(WORKER, M + "(*SimpleMetricValue).GetHistogramValue"), [1]),
        (stack(WORKER, M + "(*HistogramMetricValue).GetHistogramValue"), [1]),
        (stack(WORKER, "github.com/vllm-project/aibrix/pkg/cache.buildMetricLabels"), [1]),
    ]
    s = sb.shares(sb.parse_profile(encode(["samples"], samples)), "samples")
    assert s["groups"]["item1"]["value"] == 0 and s["groups"]["item2"]["value"] == 0
    assert s["groups"]["rest"]["value"] == 3


# --- Exact shares, the threshold rule, listed items and together (E2, item 4) -----

def test_share_is_an_exact_fraction_of_integer_counts():
    assert sb.share(3, 80) == Fraction(3, 80)
    assert sb.share(0, 0) == 0
    for bad in ((1.0, 2), (1, 2.0), (True, 2)):
        with pytest.raises(TypeError):
            sb.share(*bad)
    with pytest.raises(ValueError):
        sb.share(-1, 2)


def test_tenths_rounds_half_up_and_refuses_floats():
    # floor(1000 * k / n + 1/2): ties go up.
    assert sb.tenths(Fraction(495, 10000)) == 50        # 4.95 % exactly: a tie, printed 5.0
    assert sb.tenths(Fraction(485, 10000)) == 49        # 4.85 % exactly: a tie, printed 4.9
    assert sb.tenths(Fraction(4949, 100000)) == 49      # 4.949 %: below the tie, printed 4.9
    assert sb.tenths(Fraction(49999, 1000000)) == 50    # 4.9999 %
    assert sb.tenths(Fraction(1, 3)) == 333             # 33.33... %
    assert sb.tenths(Fraction(0)) == 0 and sb.tenths(1) == 1000
    with pytest.raises(TypeError):
        sb.tenths(0.0495)
    with pytest.raises(ValueError):
        sb.tenths(Fraction(-1, 10))


def test_pct_text_prints_the_tenths():
    assert sb.pct_text(Fraction(495, 10000)) == "5.0"
    assert sb.pct_text(Fraction(4949, 100000)) == "4.9"
    assert sb.pct_text(Fraction(11, 80)) == "13.8"      # 13.75 %: a tie, up
    assert sb.pct_text(Fraction(1, 1000)) == "0.1" and sb.pct_text(Fraction(0)) == "0.0"
    assert sb.pct_text(Fraction(1)) == "100.0"


def test_reaches_and_exceeds_are_judged_on_the_printed_figure():
    assert sb.reaches(Fraction(495, 10000), 5) and not sb.reaches(Fraction(4949, 100000), 5)
    assert sb.reaches(Fraction(1995, 10000), 20) and not sb.reaches(Fraction(19949, 100000), 20)
    # 10.04 % is printed 10.0 and does not exceed 10; 10.05 % is printed 10.1 and does.
    assert not sb.exceeds(Fraction(1004, 10000), 10) and sb.exceeds(Fraction(1005, 10000), 10)
    # The verdict never contradicts the printed figure, for every k of n = 2,000
    # (the floor's sample count) and of n = 2,001 around both thresholds.
    for n in (2000, 2001, 7):
        for k in range(n + 1):
            x = sb.share(k, n)
            printed = Fraction(sb.pct_text(x))
            assert sb.reaches(x, sb.ITEM_THRESHOLD) == (printed >= sb.ITEM_THRESHOLD)
            assert sb.reaches(x, sb.TOGETHER_THRESHOLD) == (printed >= sb.TOGETHER_THRESHOLD)
            assert sb.exceeds(x, 10) == (printed > 10)


def _groups(focus_total=10000, **values):
    """A result of shares() reduced to what listed_items reads: integer values
    of the focus's total."""
    return {"focus_total": focus_total, "groups": {k: {"value": values.get(k, 0)} for k in sb.ITEMS}}


def test_listed_items_need_five_percent_on_either_measure():
    # The review's scenario: item 1 at 12.5 %, items 2 and 4 at 4 % on both.
    assert sb.listed_items(_groups(item1=1250, item2=400, item4=400),
                           _groups(item1=1250, item2=400, item4=400)) == ["item1"]
    # Listed by bytes alone (the smoke's shape for item 4: CPU 2.45 %, bytes 5.69 %).
    assert sb.listed_items(_groups(item4=245), _groups(item4=569)) == ["item4"]
    # 4.95 % exactly prints as 5.0 and is listed; 4.949 % prints as 4.9 and is not.
    assert sb.listed_items(_groups(item2=495), _groups()) == ["item2"]
    assert sb.listed_items(_groups(100000, item2=4949), _groups(100000, item2=4949)) == []


def _pair(rows):
    """CPU and bytes profiles from rows of (stack, CPU samples, bytes)."""
    cpu = sb.parse_profile(encode(["samples", "cpu"], [(s, [c, c * 10]) for s, c, _ in rows]))
    mem = sb.parse_profile(encode(["alloc_objects", "alloc_space", "inuse_objects", "inuse_space"],
                                  [(s, [1, b, 0, 0]) for s, _, b in rows]))
    return cpu, mem


def test_an_item_listed_by_bytes_only_counts_in_both_unions():
    cpu_p, mem_p = _pair([
        (emit(M + "GetHistogramValue"), 100, 100),     # item 1: 10 % CPU, 10 % bytes
        (fetch(M + "mergeEngineSeries"), 25, 57),      # item 4: 2.5 % CPU, 5.7 % bytes
        (fetch(M + "parseFamilies"), 875, 843),
    ])
    cpu, mem = sb.shares(cpu_p, "samples"), sb.shares(mem_p, "alloc_space")
    listed = sb.listed_items(cpu, mem)
    assert listed == ["item1", "item4"]
    assert sb.union(cpu_p, "samples", listed)["value"] == 125
    assert sb.union(mem_p, "alloc_space", listed)["value"] == 157
    assert sb.union(mem_p, "alloc_space", listed)["focus_total"] == 1000


def test_parsing_and_listed_counts_samples_under_both():
    samples = [
        (fetch(M + "parseFamilies", M + "GetHistogramValue"), [3]),   # under parsing and item 1
        (fetch(M + "parseFamilies"), [10]),
        (emit(M + "GetHistogramValue"), [5]),
        (fetch(M + "mergeEngineSeries", M + "parseFamilies"), [2]),   # under item 4 and parsing
    ]
    p = sb.parse_profile(encode(["samples"], samples))
    assert sb.parsing_and_listed(p, "samples", ["item1"]) == 3
    assert sb.parsing_and_listed(p, "samples", ["item1", "item4"]) == 5
    assert sb.parsing_and_listed(p, "samples", []) == 0
    # The test profile CPU has none: its parseFamilies stacks hold no item.
    assert sb.parsing_and_listed(cpu_profile(), "samples", list(sb.ITEMS)) == 0


# --- The cross-check against pprof ------------------------------------------------

def test_pprof_cum_pct_reads_rows_and_drops_inline_suffixes():
    text = top_text(CUM).replace(FETCH, FETCH + " (inline)").replace(
        M + "mergeEngineSeries", M + "mergeEngineSeries (partial-inline)")
    cum = sb.pprof_cum_pct(text)
    assert cum[M + "parseFamilies"] == 50.0
    assert cum[FETCH] == 60.0
    assert cum[M + "mergeEngineSeries"] == 5.0
    assert cum[WORKER] == 100.0
    assert sb.pprof_focus(text) == sb.FOCUS


def test_cross_check_agrees_on_every_function():
    lines = sb.cross_check(cpu_profile(), "samples", top_text(CUM))
    assert len(lines) == len(sb.CROSS_CHECK) == 9
    assert all(l.startswith("ok ") for l in lines), lines


def test_cross_check_flags_a_differing_share():
    bad = sb.cross_check(cpu_profile(), "samples", top_text(CUM | {M + "parseFamilies": 51.0}))
    assert [l for l in bad if l.startswith("MISMATCH")] == [
        "MISMATCH samples " + M + "parseFamilies: ours 50.000 %, pprof 51.00 %"]


def test_cross_check_flags_a_function_on_one_side_only():
    # A group function at 2.5 % in ours that pprof does not list.
    missing = {k: v for k, v in CUM.items() if k != M + "orderedGaugeLabelValues"}
    lines = sb.cross_check(cpu_profile(), "samples", top_text(missing))
    assert any(l.startswith("MISMATCH") and "orderedGaugeLabelValues" in l and "absent from pprof" in l
               for l in lines)
    # A function pprof lists that is on none of our stacks.
    extra = top_text(CUM)
    p = sb.parse_profile(encode(["samples", "cpu"], [r for r in CPU if M + "mergeSGLangDPSeries" not in r[0][0]]))
    lines = sb.cross_check(p, "samples", extra)
    assert any(l.startswith("MISMATCH") and "mergeSGLangDPSeries" in l and "absent from ours" in l for l in lines)


def test_cross_check_accepts_the_second_merge_absent_from_both_but_not_a_group_function():
    rows = [r for r in CPU if M + "mergeSGLangDPSeries" not in r[0][0]]
    p = sb.parse_profile(encode(["samples", "cpu"], rows))
    # Shares of 79: recompute what pprof would print for the remaining functions.
    cum = {name: sb.function_pct(p, "samples", re.escape(name) + "$") for name in CUM}
    cum = {k: v for k, v in cum.items() if v is not None}
    lines = sb.cross_check(p, "samples", top_text(cum))
    assert "ok samples " + sb.CROSS_CHECK[-1] + ": absent from both" in lines
    assert all(l.startswith("ok ") for l in lines)
    # A group function on no stack and not listed fails: the eight must be listed.
    rows = [r for r in rows if M + "(*histogramCollector).Set" not in r[0][1]]
    p = sb.parse_profile(encode(["samples", "cpu"], rows))
    cum = {name: sb.function_pct(p, "samples", re.escape(name) + "$") for name in CUM}
    lines = sb.cross_check(p, "samples", top_text({k: v for k, v in cum.items() if v is not None}))
    assert [l for l in lines if l.startswith("MISMATCH")] == [
        "MISMATCH samples " + sb.GROUP_FUNCTIONS[2] + ": a group function, on no sample's stack"]


def test_cross_check_finds_a_small_function_in_a_nodefraction_0_report():
    # 0.05 % of the focus: pprof's default -nodefraction (0.005) would drop it;
    # the importer's reports use -nodefraction=0, which lists it.
    rows = [(s, [v[0] * 100, v[1] * 100]) for s, v in CPU if M + "mergeSGLangDPSeries" not in s[0]]
    rows.append((fetch(M + "mergeSGLangDPSeries"), [4, 40]))  # 4 of 7,904
    p = sb.parse_profile(encode(["samples", "cpu"], rows))
    small = sb.function_pct(p, "samples", re.escape(M + "mergeSGLangDPSeries") + "$")
    assert f"{small:.2f}" == "0.05"
    cum = {name: sb.function_pct(p, "samples", re.escape(name) + "$") for name in CUM}
    assert all(l.startswith("ok ") for l in sb.cross_check(p, "samples", top_text(cum)))
    dropped = {k: v for k, v in cum.items() if k != M + "mergeSGLangDPSeries"}
    assert any(l.startswith("MISMATCH") for l in sb.cross_check(p, "samples", top_text(dropped)))


def test_cross_check_requires_the_focus_and_a_parsable_report():
    other = sb.cross_check(cpu_profile(), "samples", top_text(CUM, focus=r"cache\.\(\*Store\)\.worker$"))
    assert other[0].startswith("MISMATCH samples: the report's focus is")
    empty = sb.cross_check(cpu_profile(), "samples", "")
    assert empty and all(l.startswith("MISMATCH") for l in empty)


def test_function_pct_ignores_samples_whose_value_is_zero():
    # pprof skips samples with a zero value, so such a function is absent there.
    samples = [(stack(WORKER, M + "parseFamilies"), [5]), (stack(WORKER, M + "mergeEngineSeries"), [0])]
    p = sb.parse_profile(encode(["samples"], samples))
    assert sb.function_pct(p, "samples", M + "mergeEngineSeries$") is None


# --- Single functions and the union of the five the proposed changes act on --------

def test_function_rows_use_the_groups_patterns_and_name_five_of_them():
    patterns = dict(sb.FUNCTIONS)
    assert set(patterns.values()) <= set(sb.GROUP_FUNCTIONS)
    assert set(sb.PROPOSED) <= set(patterns) and len(sb.PROPOSED) == 5
    assert "GetHistogramValue" in patterns and "GetHistogramValue" not in sb.PROPOSED


def test_function_counts_count_a_sample_once_per_function_and_once_in_the_union():
    gp = M + "(*HistogramMetricValue).GetPercentile"
    samples = [
        # GetPercentile in two frames of one sample: counted once (3, not 6).
        (emit(gp, "sort.Float64s", gp), [3]),
        # The same, with the second frame inlined into the first's location.
        # (stacks are stored leaf first, so the leaf location comes first).
        ([[gp, gp]] + stack(WORKER, M + "EmitMetricToPrometheus"), [4]),
        # Two of the five on one stack: once for each function, once in the union.
        (emit(M + "buildMetricLabels", M + "orderedGaugeLabelValues"), [2]),
        # GetHistogramValue has a row but is not in the union.
        (emit(M + "GetHistogramValue"), [7]),
        # mergeEngineSeries outside the focus: counted in the total only.
        (stack("main.other", M + "mergeEngineSeries"), [11]),
        (stack(WORKER), [5]),
    ]
    p = sb.parse_profile(encode(["samples"], samples))
    got = sb.function_counts(p, "samples")
    assert got["total"] == 32 and got["focus_total"] == 21
    assert got["functions"] == {"GetPercentile": 7, "histogramCollector.Set": 0, "buildMetricLabels": 2,
                                "orderedGaugeLabelValues": 2, "mergeEngineSeries": 0, "GetHistogramValue": 7}
    # 3 + 4 + 2: the sample under two of the five counts once.
    assert got["proposed"] == 9
    # The single counts agree with function_pct, the count cross_check
    # compares with pprof's cum%.
    for name, pattern in sb.FUNCTIONS:
        pct = sb.function_pct(p, "samples", pattern)
        assert (pct or 0.0) == pytest.approx(100.0 * got["functions"][name] / 21)


# --- write_shares: the floor, the checks, and shares.json only when valid ----------

def _run_dir(parent: Path, cpu_rows, name="m1-1d3b1b00", floor=None, cpu_text=None, mem_text=None,
             cpu_extra=(), mem_extra=()):
    """A run directory as the importer leaves it before write_shares.

    cpu_extra and mem_extra are rows added to one profile only (for the depth
    tests); they must lie outside the focus, so that pprof's reports made
    from cpu_rows stay right for both profiles."""
    run = parent / name
    run.mkdir(parents=True)
    (run / "cpu.pprof").write_bytes(encode(["samples", "cpu"], list(cpu_rows) + list(cpu_extra)))
    mem = [(s, [v[0], v[0] * 1000, 0, 0]) for s, v in cpu_rows]  # bytes proportional to CPU samples
    mem += list(mem_extra)
    (run / "mem.pprof").write_bytes(encode(["alloc_objects", "alloc_space", "inuse_objects", "inuse_space"], mem))
    p = sb.parse_profile(encode(["samples", "cpu"], cpu_rows))
    under = sum(v for _, v in sb._under_focus(p, "samples"))
    cum = {name: sb.function_pct(p, "samples", re.escape(name) + "$") for name in CUM}
    cum = {k: v for k, v in cum.items() if v is not None}
    (run / "floor.txt").write_text(
        f"File: cache.test\nType: samples\nDuration: 60.1s, Total samples = {under if floor is None else floor} \n"
        f"Active filters:\n   focus={sb.FOCUS}\n")
    (run / "cpu.focus.txt").write_text(top_text(cum) if cpu_text is None else cpu_text)
    (run / "mem.focus.txt").write_text(top_text(cum, kind="alloc_space") if mem_text is None else mem_text)
    return run


def scaled(factor):
    return [(s, [v[0] * factor, v[1] * factor]) for s, v in CPU]


def test_write_shares_floor(tmp_path):
    # 80 x 25 = 2,000 CPU samples under the focus: exactly the floor passes.
    run = _run_dir(tmp_path / "a", scaled(25))
    assert sb.write_shares(run) == 0
    s = json.loads((run / "shares.json").read_text())
    assert s["cpu"]["focus_total"] == 2000 and s["min_focus_samples"] == 2000
    # 1,999: one sample fewer under the focus (from the worker's own frame).
    rows = scaled(25)
    rows[-1] = (rows[-1][0], [249, 2490])
    run = _run_dir(tmp_path / "b", rows)
    assert sb.write_shares(run) == 3
    assert not (run / "shares.json").exists()
    assert "FLOOR: 1999 CPU samples under the focus, fewer than 2000" in (run / "shares-check.txt").read_text()


def test_write_shares_requires_pprofs_floor_count_to_agree(tmp_path):
    run = _run_dir(tmp_path, scaled(100), floor=8001)
    assert sb.write_shares(run) == 3
    assert not (run / "shares.json").exists()
    assert "floor.txt (pprof) 8001" in (run / "shares-check.txt").read_text()
    (run / "floor.txt").unlink()
    assert sb.write_shares(run) == 3


def test_write_shares_exit_4_writes_the_check_but_no_shares(tmp_path):
    run = _run_dir(tmp_path / "a", scaled(100), cpu_text=top_text(CUM | {M + "parseFamilies": 40.0}))
    assert sb.write_shares(run) == 4
    assert not (run / "shares.json").exists()
    check = (run / "shares-check.txt").read_text()
    assert "MISMATCH samples " + M + "parseFamilies" in check and check.endswith("result: exit 4\n")
    # An empty bytes report fails: the bytes side is required.
    run = _run_dir(tmp_path / "b", scaled(100), mem_text="")
    assert sb.write_shares(run) == 4
    # Another focus in a report fails.
    run = _run_dir(tmp_path / "c", scaled(100), mem_text=top_text(CUM, focus="worker", kind="alloc_space"))
    assert sb.write_shares(run) == 4


def test_write_shares_removes_a_stale_shares_json(tmp_path):
    run = _run_dir(tmp_path, scaled(100))
    assert sb.write_shares(run) == 0
    (run / "floor.txt").write_text("Total samples = 1\n")
    assert sb.write_shares(run) == 3
    assert not (run / "shares.json").exists()


def test_write_shares_records_listed_items_and_together(tmp_path):
    run = _run_dir(tmp_path, scaled(100))
    assert sb.write_shares(run) == 0
    s = json.loads((run / "shares.json").read_text())
    # item 1: 11/80 = 13.75 %; item 2: 7/80 = 8.75 %; item 4: 4/80 = 5.0 %; all listed.
    assert s["listed"] == ["item1", "item2", "item4"]
    assert s["together"]["cpu"] == {"value": 2200, "focus_total": 8000}
    assert s["together"]["alloc_space"]["value"] == 2200 * 1000
    # No sample lies under both parseFamilies and a listed item.
    assert s["parsing_and_listed"] == {"cpu": 0, "alloc_space": 0}
    # The keys M4 reads: integer counts.
    assert s["cpu"]["groups"]["parsing"]["value"] == 4000 and s["cpu"]["focus_total"] == 8000
    assert s["alloc_space"]["groups"]["parsing"]["value"] == 4_000_000
    assert s["alloc_space"]["focus_total"] == 8_000_000
    # No float share anywhere in the file.
    assert "pct" not in json.dumps(s)
    check = (run / "shares-check.txt").read_text().splitlines()
    # The floor, 9 functions per profile, and the depth of each profile.
    assert sum(l.startswith("ok ") for l in check) == 1 + 2 * 9 + 2


# --- Cut stacks: the depth limit of go1.22.6's profiler (amendment E3) ---------------

def deep(frames: int, per_location: int = 1):
    """A stack of `frames` frames outside the focus, from runtime.main (the
    root) to a leaf, with `per_location` frames in each location (the leaf-most
    ones inlined into the last), as runtime/pprof groups inlined calls."""
    names = ["runtime.main"] + [f"example.com/deep.f{i}" for i in range(1, frames)]
    leaf_first = list(reversed(names))
    return [leaf_first[i:i + per_location] for i in range(0, frames, per_location)]


def test_the_limits_are_go1_22_6s():
    # runtime/cpuprof.go:22 maxCPUProfStack and runtime/mprof.go:46 maxStack.
    assert sb.CPU_STACK_LIMIT == 64 and sb.MEM_STACK_LIMIT == 32
    # Possibly cut from 64 (CPU) and from 32 less a margin of 5 (heap).
    assert sb.CPU_CUT_DEPTH == 64 and sb.MEM_CUT_DEPTH == 27 and sb.CUT_TOLERANCE == 1000


def test_depth_counts_frames_as_the_runtime_does_not_locations():
    # The runtime kept one PC per frame, an inlined call included; pprof put
    # the PCs of one call into one location, one line each.
    assert sb.stack_depth([1, 1, 1]) == 3
    assert sb.stack_depth([3, 1]) == 4
    # A location without lines still stood for one PC.
    assert sb.stack_depth([0, 2]) == 3
    # 32 frames in 16 locations: 16 locations, but a depth of 32.
    p = sb.parse_profile(encode(["samples"], [(deep(32, per_location=2), [1])]))
    assert len(deep(32, per_location=2)) == 16
    assert p.samples[0].depth == 32 == sb.MEM_STACK_LIMIT
    assert len(p.samples[0].stack) == 32 and p.samples[0].stack[-1] == "runtime.main"


def test_depth_check_below_the_cut_depth_passes_and_reports_the_deepest_stack():
    p = sb.parse_profile(encode(["samples"], [(fetch(M + "parseFamilies"), [5]), (deep(63), [1])]))
    lines, cut = sb.depth_check(p, "samples", sb.CPU_CUT_DEPTH, sb.CPU_STACK_LIMIT, heap=False)
    assert cut == {"cut_depth": 64, "count": 0, "value": 0, "focus_total": 5, "complete_under_focus": 0}
    assert lines[0] == ("ok cut stacks samples: 0 sample(s) outside the focus at 64 frames or more (possibly "
                        "cut; go1.22.6 keeps 64); c = 0 of the focus's n = 5; bound c/n = 0/5, at most 0.0 "
                        "percentage points")
    assert lines[1] == "  0 sample(s) at 64 frames or more show the worker's frame: complete under it, not counted"
    assert lines[2] == "  deepest samples stack: 63 frames, leaf first"
    assert lines[3] == "    example.com/deep.f62" and lines[-1] == "    runtime.main"
    assert len(lines) == 3 + 63
    assert not any(l.startswith("DEPTH") for l in lines)


def test_a_deep_sample_outside_the_focus_passes_up_to_one_thousandth_of_the_focus():
    # CPU: c = 1 sample at 64 frames (and at 70: a cut stack can show more).
    # 1000 * c == n passes; 1000 * c == n + 1 fails.
    for frames in (64, 70):
        p = sb.parse_profile(encode(["samples"], [(fetch(M + "parseFamilies"), [1000]), (deep(frames), [1])]))
        lines, cut = sb.depth_check(p, "samples", sb.CPU_CUT_DEPTH, sb.CPU_STACK_LIMIT, heap=False)
        assert (cut["count"], cut["value"], cut["focus_total"]) == (1, 1, 1000) and sb.within_tolerance(cut)
        assert lines[0].startswith("ok cut stacks samples: 1 sample(s) outside the focus at 64 frames or more")
        assert lines[0].endswith("c = 1 of the focus's n = 1,000; bound c/n = 1/1000, at most 0.1 percentage points")
        assert lines[2] == f"  deepest samples stack: {frames} frames, leaf first"
    p = sb.parse_profile(encode(["samples"], [(fetch(M + "parseFamilies"), [999]), (deep(64), [1])]))
    lines, cut = sb.depth_check(p, "samples", sb.CPU_CUT_DEPTH, sb.CPU_STACK_LIMIT, heap=False)
    assert not sb.within_tolerance(cut)
    assert lines[0].startswith("DEPTH samples: 1 sample(s) outside the focus at 64 frames or more")
    assert lines[0].endswith("more than one thousandth of the focus (1000 * c > n)")
    # Heap: the same boundary in bytes, at 27 frames.
    for focus_bytes, ok in ((27_000, True), (26_999, False)):
        p = sb.parse_profile(encode(["alloc_space"], [(fetch(M + "parseFamilies"), [focus_bytes]), (deep(27), [27])]))
        lines, cut = sb.depth_check(p, "alloc_space", sb.MEM_CUT_DEPTH, sb.MEM_STACK_LIMIT, heap=True)
        assert sb.within_tolerance(cut) is ok
        assert lines[0].startswith("ok cut stacks alloc_space" if ok else "DEPTH alloc_space")
        # The heap profile's lines end with the note on the frames pprof hides.
        assert lines[-1].startswith("  note: pprof drops the leading runtime.* frames of a heap stack")
        assert "a margin of 5 for them, which is an allowance, not a proof" in lines[-1]


def test_a_deep_sample_of_value_0_is_counted_but_weighs_nothing():
    p = sb.parse_profile(encode(["samples"], [(fetch(M + "parseFamilies"), [5]), (deep(64), [0])]))
    lines, cut = sb.depth_check(p, "samples", sb.CPU_CUT_DEPTH, sb.CPU_STACK_LIMIT, heap=False)
    assert (cut["count"], cut["value"]) == (1, 0) and lines[0].startswith("ok cut stacks")


def test_a_deep_sample_under_the_focus_is_not_counted_even_at_the_limit():
    # It shows the worker's frame, so every frame from the worker to the leaf
    # was kept: its groups are complete. Even a weight that would fail as c.
    for frames in (63, 70):  # with the worker's frame: 64 and 71 frames
        worker_deep = deep(frames) + [[WORKER]]
        p = sb.parse_profile(encode(["samples"], [(worker_deep, [10**6]), (fetch(M + "parseFamilies"), [3])]))
        assert p.samples[0].depth >= sb.CPU_STACK_LIMIT
        lines, cut = sb.depth_check(p, "samples", sb.CPU_CUT_DEPTH, sb.CPU_STACK_LIMIT, heap=False)
        assert cut == {"cut_depth": 64, "count": 0, "value": 0, "focus_total": 10**6 + 3, "complete_under_focus": 1}
        assert lines[0].startswith("ok cut stacks samples: 0 sample(s)")
        assert lines[1].startswith("  1 sample(s) at 64 frames or more show the worker's frame")


def test_a_heap_sample_counts_from_27_frames_not_26():
    for frames, count in ((26, 0), (27, 1), (32, 1)):
        p = sb.parse_profile(encode(["alloc_space"], [(fetch(M + "parseFamilies"), [10]), (deep(frames), [10**6])]))
        lines, cut = sb.depth_check(p, "alloc_space", sb.MEM_CUT_DEPTH, sb.MEM_STACK_LIMIT, heap=True)
        assert cut["count"] == count
        assert lines[0].startswith("DEPTH" if count else "ok cut stacks")


def test_bound_text_rounds_up_to_a_tenth():
    assert sb.bound_text(0, 8000) == "0.0"
    assert sb.bound_text(1, 10**6) == "0.1"       # 0.0001 points, printed up, never 0.0
    assert sb.bound_text(8, 8000) == "0.1"        # exactly 0.1
    assert sb.bound_text(9, 8000) == "0.2"        # 0.1125, up
    assert sb.bound_text(0, 0) == "0.0" and sb.bound_text(1, 0) == "-"


def test_write_shares_reports_the_depth_and_passes_below_the_cut_depths(tmp_path):
    run = _run_dir(tmp_path, scaled(100), cpu_extra=[(deep(63), [1, 10])],
                   mem_extra=[(deep(26), [1, 10**9, 0, 0])])     # 26 frames: not counted, whatever its weight
    assert sb.write_shares(run) == 0
    check = (run / "shares-check.txt").read_text()
    assert "ok cut stacks samples: 0 sample(s) outside the focus at 64 frames or more" in check
    assert "ok cut stacks alloc_space: 0 sample(s) outside the focus at 27 frames or more" in check
    assert "  deepest samples stack: 63 frames, leaf first\n" in check
    assert "  deepest alloc_space stack: 26 frames, leaf first\n" in check
    s = json.loads((run / "shares.json").read_text())
    assert s["cut_stacks"]["cpu"] == {"cut_depth": 64, "count": 0, "value": 0, "focus_total": 8000,
                                      "complete_under_focus": 0, "bound": "0/8000"}


def test_write_shares_at_the_tolerance_passes_and_one_over_fails(tmp_path):
    # CPU: n = 8,000 under the focus; one sample of 64 frames (in 32
    # locations) outside it, of value c = 8: 1000 * 8 == 8,000 passes.
    run = _run_dir(tmp_path / "cpu-ok", scaled(100), cpu_extra=[(deep(64, per_location=2), [8, 80])])
    assert sb.write_shares(run) == 0
    s = json.loads((run / "shares.json").read_text())
    assert s["cut_stacks"]["cpu"] == {"cut_depth": 64, "count": 1, "value": 8, "focus_total": 8000,
                                      "complete_under_focus": 0, "bound": "8/8000"}
    assert s["cut_stacks"]["alloc_space"]["value"] == 0
    check = (run / "shares-check.txt").read_text()
    assert ("ok cut stacks samples: 1 sample(s) outside the focus at 64 frames or more (possibly cut; go1.22.6 "
            "keeps 64); c = 8 of the focus's n = 8,000; bound c/n = 8/8000, at most 0.1 percentage points\n") in check
    # n = 7,999 (one sample fewer in the worker's own frame): 1000 * 8 == n + 1 fails.
    rows = scaled(100)
    rows[-1] = (rows[-1][0], [999, 9990])
    run = _run_dir(tmp_path / "cpu-over", rows, cpu_extra=[(deep(64, per_location=2), [8, 80])])
    assert sb.write_shares(run) == 4
    assert not (run / "shares.json").exists()
    check = (run / "shares-check.txt").read_text()
    assert "DEPTH samples: 1 sample(s) outside the focus at 64 frames or more" in check
    assert "ok cut stacks alloc_space" in check and check.endswith("result: exit 4\n")
    # Heap: n = 8,000,000 bytes; c = 8,000 bytes at 27 frames passes, 8,001 fails.
    run = _run_dir(tmp_path / "mem-ok", scaled(100), mem_extra=[(deep(27), [1, 8000, 0, 0])])
    assert sb.write_shares(run) == 0
    assert json.loads((run / "shares.json").read_text())["cut_stacks"]["alloc_space"]["bound"] == "8000/8000000"
    run = _run_dir(tmp_path / "mem-over", scaled(100), mem_extra=[(deep(27), [1, 8001, 0, 0])])
    assert sb.write_shares(run) == 4
    assert "DEPTH alloc_space: 1 sample(s) outside the focus at 27 frames or more" in (
        run / "shares-check.txt").read_text()


def test_write_shares_keeps_exit_3_and_still_reports_the_depth(tmp_path):
    # The floor fails first (exit 3, as before); the depth lines are still written.
    run = _run_dir(tmp_path, scaled(100), floor=1, cpu_extra=[(deep(64), [9, 90])])
    assert sb.write_shares(run) == 3
    check = (run / "shares-check.txt").read_text()
    assert "DEPTH samples" in check and check.endswith("result: exit 3\n")


# --- Re-judging the verdicts with the cut samples (amendment E3) -----------------------

def test_case_share_moves_a_share_by_at_most_c_over_n():
    for n in (7, 100, 1000):
        for c in (0, 1, 3):
            for k in range(n + 1):
                plain = sb.share(k, n)
                up = sb.case_share(k, n, c, sb.ITEM_AND_FOCUS)
                down = sb.case_share(k, n, c, sb.FOCUS_ONLY)
                assert sb.case_share(k, n, c, sb.PLAIN) == plain
                # The two cases exactly: c joins the focus's total in both.
                assert up == Fraction(k + c, n + c) and down == Fraction(k, n + c)
                assert down <= plain <= up
                assert up - plain <= Fraction(c, n) and plain - down <= Fraction(c, n)
                # Every other split (d of c the worker's, e of d under the
                # group) lies between the two cases.
                for d in range(c + 1):
                    for e in range(d + 1):
                        assert down <= Fraction(k + e, n + d) <= up


def test_robust_marks_a_verdict_within_the_bound_of_its_threshold():
    # n = 10,000 and c = 10 (exactly the tolerance): the bound is 0.1 points.
    # 4.95 % prints 5.0 and reaches 5; with c in the focus only, 495/10,010 =
    # 4.945 % prints 4.9: not robust.
    assert sb.reaches(sb.share(495, 10000), 5) and not sb.reaches(sb.case_share(495, 10000, 10, sb.FOCUS_ONLY), 5)
    assert not sb.robust(495, 10000, 10, 5)
    # 4.94 % prints 4.9; with c in the item and the focus, 504/10,010 =
    # 5.035 % prints 5.0: not robust either way.
    assert not sb.robust(494, 10000, 10, 5)
    # Well clear of the threshold: robust.
    assert sb.robust(1000, 10000, 10, 5) and sb.robust(300, 10000, 10, 5)
    # 4.85 % prints 4.9. With c in the item and the focus, 495/10,010 =
    # 4.945 % still prints 4.9: robust. (c added to the item but not to the
    # focus, 495/10,000, would print 5.0: the focus grows by c as well.)
    assert sb.robust(485, 10000, 10, 5)
    # With no cut sample every verdict is robust.
    assert sb.robust(495, 10000, 0, 5) and sb.robust(494, 10000, 0, 5)


def test_listed_items_in_the_cut_cases():
    cpu, mem = _groups(item1=1000, item2=494, item4=495), _groups(item1=1000)
    cut = {"cpu": {"value": 10}, "alloc_space": {"value": 0}}
    assert sb.listed_items(cpu, mem) == ["item1", "item4"]
    # More items can be listed with c in the items and the focus, fewer with
    # c in the focus only.
    assert sb.listed_items(cpu, mem, cut, sb.ITEM_AND_FOCUS) == ["item1", "item2", "item4"]
    assert sb.listed_items(cpu, mem, cut, sb.FOCUS_ONLY) == ["item1"]
    # Listed by bytes, where c is 0: stays listed.
    assert sb.listed_items(cpu, _groups(item1=1000, item4=495), cut, sb.FOCUS_ONLY) == ["item1", "item4"]
    # The bytes profile's own c moves the bytes shares: item 2 at 4.94 % and
    # item 4 at 4.95 % of bytes, c = 10 bytes over n = 10,000, CPU c = 0.
    cpu, mem = _groups(), _groups(item2=494, item4=495)
    cut = {"cpu": {"value": 0}, "alloc_space": {"value": 10}}
    assert sb.listed_items(cpu, mem) == ["item4"]
    assert sb.listed_items(cpu, mem, cut, sb.ITEM_AND_FOCUS) == ["item2", "item4"]
    assert sb.listed_items(cpu, mem, cut, sb.FOCUS_ONLY) == []


def _together_inputs(rows):
    """shares.json's parts that _together_cell reads, from rows of (stack, CPU
    samples, bytes), as write_shares computes them."""
    cpu_p, mem_p = _pair(rows)
    cpu, mem = sb.shares(cpu_p, "samples"), sb.shares(mem_p, "alloc_space")
    listed = sb.listed_items(cpu, mem)
    cut = {"cpu": sb.cut_stacks(cpu_p, "samples", sb.CPU_CUT_DEPTH),
           "alloc_space": sb.cut_stacks(mem_p, "alloc_space", sb.MEM_CUT_DEPTH)}
    s = {"cpu": cpu, "alloc_space": mem, "listed": listed,
         "together": {"cpu": sb.union(cpu_p, "samples", listed),
                      "alloc_space": sb.union(mem_p, "alloc_space", listed)},
         "cut_stacks": cut | {"together": sb.together_if_cut(cpu_p, mem_p, cpu, mem, cut)}}
    return s


NOT_REACHED = "20 % together: not reached by items 1, 2 and 4 alone; item 3 open until M4"


def test_together_is_not_robust_when_an_item_could_be_listed():
    # Item 1 at 15.0 % is listed; item 2 at 4.94 % is not. One CPU sample of
    # weight c = 10 at 64 frames outside the focus (n = 10,000; bytes c = 0).
    s = _together_inputs([
        (emit(M + "GetHistogramValue"), 1500, 1500),
        (emit(M + "buildMetricLabels"), 494, 100),
        (fetch(M + "parseFamilies"), 8006, 8400),
        (deep(64), 10, 0),
    ])
    assert s["listed"] == ["item1"] and s["together"]["cpu"] == {"value": 1500, "focus_total": 10000}
    cases = s["cut_stacks"]["together"]
    # With c in the items and the focus, item 2 is listed (504/10,010 =
    # 5.035 %), and its samples and c join the union: 2,004/10,010 = 20.02 %.
    # Adding c to the plain union alone (1,510/10,010 = 15.1 %) would miss it.
    assert cases[sb.ITEM_AND_FOCUS] == {"listed": ["item1", "item2"],
                                        "cpu": {"value": 2004, "focus_total": 10010},
                                        "alloc_space": {"value": 1600, "focus_total": 10000}}
    assert cases[sb.FOCUS_ONLY] == {"listed": ["item1"],
                                    "cpu": {"value": 1500, "focus_total": 10010},
                                    "alloc_space": {"value": 1500, "focus_total": 10000}}
    assert sb._together_cell(s) == NOT_REACHED + "; not robust to cut stacks (CPU)"


def test_together_adds_c_to_the_union_only_if_some_item_is_listed():
    # Item 1 at 3 %: listed in no case. The cut samples then join the focus
    # only, in both cases: a union over no item is empty.
    s = _together_inputs([
        (emit(M + "GetHistogramValue"), 300, 300),
        (fetch(M + "parseFamilies"), 9700, 9700),
        (deep(64), 10, 0),
    ])
    assert s["listed"] == []
    for case in sb.CUT_CASES:
        assert s["cut_stacks"]["together"][case] == {"listed": [],
                                                     "cpu": {"value": 0, "focus_total": 10010},
                                                     "alloc_space": {"value": 0, "focus_total": 10000}}
    assert sb._together_cell(s) == NOT_REACHED


def test_together_is_not_robust_within_the_bound_and_robust_well_clear_of_it():
    # Item 1 alone at 19.95 % of CPU prints 20.0 and reaches 20; with c in the
    # focus only, 1,995/10,010 = 19.93 % prints 19.9.
    rows = [(emit(M + "GetHistogramValue"), 1995, 100), (fetch(M + "parseFamilies"), 8005, 9900), (deep(64), 10, 0)]
    assert sb._together_cell(_together_inputs(rows)) == "20 % together: yes (CPU); not robust to cut stacks (CPU)"
    # Item 1 at 30 %: not marked.
    rows = [(emit(M + "GetHistogramValue"), 3000, 100), (fetch(M + "parseFamilies"), 7000, 9900), (deep(64), 10, 0)]
    assert sb._together_cell(_together_inputs(rows)) == "20 % together: yes (CPU)"
    # Without the deep sample, the 19.95 % case is not marked.
    rows = [(emit(M + "GetHistogramValue"), 1995, 100), (fetch(M + "parseFamilies"), 8005, 9900)]
    assert sb._together_cell(_together_inputs(rows)) == "20 % together: yes (CPU)"


def test_table_marks_an_item_within_the_bound_and_prints_the_cut_line(tmp_path):
    # As scaled(100), but item 4 at 396 of 8,000 CPU samples = 4.95 % exactly
    # (the 4 samples moved to the worker's own frame), and one CPU sample of
    # weight c = 8 at 64 frames outside the focus (8 * 1000 == 8,000).
    rows = scaled(100)
    rows[2] = (rows[2][0], [396, 3960])        # mergeEngineSeries
    rows[-1] = (rows[-1][0], [1004, 10040])    # the worker's own frame
    run = _run_dir(tmp_path, rows, name=f"m1-{sb.MAIN[:8]}", cpu_extra=[(deep(64), [8, 80])])
    assert sb.write_shares(run) == 0
    (run / "benchstat.csv").write_text(BENCHSTAT_CSV)
    (run / "raw.txt").write_text(_raw(10))
    (run / "meta.txt").write_text(META.format(commit=sb.MAIN, c8=sb.MAIN[:8], focus=sb.FOCUS))
    text = sb.table([run])
    rows_by_label = {l.split(" | ")[0].lstrip("| "): l for l in text.splitlines() if l.startswith("| ")}
    # Item 4 prints 5.0 on both measures. On CPU, 396/8,008 = 4.945 % would
    # print 4.9: not robust. On bytes c = 0: robust.
    # All CPU: 396 of 10,008 = 3.96 %; all bytes: 396,000 of 10,000,000.
    assert rows_by_label[sb.GROUPS[3].label].endswith(
        "| 5.0 | 4.0 | 5.0 | 4.0 | yes (CPU, bytes); not robust to cut stacks (CPU) |")
    # Item 1 at 13.75 %, well clear: not marked.
    assert rows_by_label[sb.GROUPS[0].label].endswith("| yes (CPU, bytes) |")
    # Together, 2,196 of 8,000 = 27.45 %: not marked.
    assert ("| listed items together (item 1, item 2, item 4) | 27.5 | | 27.5 | | "
            "20 % together: yes (CPU, bytes) |") in text
    assert ("Cut stacks (go1.22.6 keeps 64 frames of a CPU sample, 32 of an allocation): outside the focus, "
            "1 CPU sample(s) at 64 frames or more, c = 8 of the focus's 8,000 samples; 0 heap sample(s) at 27 "
            "frames or more, c = 0 of the focus's 8,000,000 bytes. No share above can be off by more than c/n: "
            "0.1 percentage points on CPU (8/8000), 0.0 on bytes (0/8000000), rounded up.") in text
    # The line sits under the shares, after the together row.
    assert text.index("| listed items together") < text.index("Cut stacks (go1.22.6") < text.index(
        "Samples in more than one group")


# --- The table ---------------------------------------------------------------------

BENCHSTAT_CSV = """goos: linux
goarch: amd64
pkg: github.com/vllm-project/aibrix/pkg/cache
,raw.txt,
,sec/op,CI
PodMetricsScrape,0.00076,1%
PodMetricsScrape-2,0.00068,2%
PodMetricsScrape-4,0.00065,∞
geomean,0.0007,

,raw.txt,
,B/op,CI
PodMetricsScrape,549805,0%
PodMetricsScrape-2,551784,0%
PodMetricsScrape-4,555852,0%
geomean,552474,

,raw.txt,
,allocs/op,CI
PodMetricsScrape,11725,0%
PodMetricsScrape-2,11724,0%
PodMetricsScrape-4,11726,0%
geomean,11725,
"""


def test_parse_benchstat_keys_by_gomaxprocs():
    stats = sb.parse_benchstat(BENCHSTAT_CSV)
    assert stats[(1, "sec/op")].value == pytest.approx(0.00076)
    assert stats[(4, "sec/op")].ci == "∞"
    assert stats[(2, "allocs/op")].value == 11724
    assert len(stats) == 9


def test_parse_benchstat_reads_a_labelled_csv():
    # `benchstat pin=... main=...` names the column by its label, not a path.
    stats = sb.parse_benchstat(BENCHSTAT_CSV.replace(",raw.txt,", ",1d3b1b00,"))
    assert stats[(1, "B/op")].value == 549805


def test_parse_benchstat_rejects_other_benchmarks_and_repeats():
    with pytest.raises(ValueError):
        sb.parse_benchstat(",raw.txt,\n,sec/op,CI\nOther,1,1%\n")
    with pytest.raises(ValueError):
        sb.parse_benchstat(",raw.txt,\n,sec/op,CI\nPodMetricsScrape,1,1%\nPodMetricsScrape,2,1%\n")


def _raw(rounds: int, short_at_4: int = 0) -> str:
    out = "goos: linux\ngoarch: amd64\npkg: github.com/vllm-project/aibrix/pkg/cache\n"
    for r in range(rounds):
        out += "BenchmarkPodMetricsScrape     \t 1572\t 756123 ns/op\t 549805 B/op\t 11725 allocs/op\n"
        out += "BenchmarkPodMetricsScrape-2   \t 1700\t 680000 ns/op\t 551784 B/op\t 11724 allocs/op\n"
        if r >= short_at_4:
            out += "BenchmarkPodMetricsScrape-4   \t 1800\t 650000 ns/op\t 555852 B/op\t 11726 allocs/op\n"
        out += "PASS\n"
    return out


META = """measurement: M1, docs/design.md 5.17
aibrix: {commit}, fetched from https://github.com/vllm-project/aibrix.git (depth 1), exported with git archive
harness: 0123456789abcdef0123456789abcdef01234567
payload: upstream sample pkg/metrics/testdata/vllm_metrics.txt, 62725 bytes, 657 lines, sha256 b6120c79
go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, GOFLAGS=-modcacherw, CGO_ENABLED=0, -trimpath
binary: {c8} go1.22.6, sha256 00
machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online, 1 thread(s) per core, 31 GiB
os: Debian GNU/Linux 12 (bookworm)
kernel: Linux 6.1.0-57-cloud-amd64 x86_64
gce: n2-standard-8, us-central1-a, cpu platform Intel Ice Lake, image debian-cloud/debian-12
unset variables: none
rounds: 10; each: -test.count 1 -test.cpu 1,2,4 -test.benchmem, default -test.benchtime (1s); order interleaved
profile: -test.cpu 1 -test.benchtime 60s, -test.cpuprofile, -test.memprofile; focus {focus}; floor 2000
idle: ok
profile focus samples (pprof): 8000
done: 2026-12-09T12:00:00Z
"""


def _table_dir(parent: Path, commit: str, rounds_in_raw: int = 10, short_at_4: int = 0, rows=None,
               **run_dir_kwargs) -> Path:
    run = _run_dir(parent, scaled(100) if rows is None else rows, name=f"m1-{commit[:8]}", **run_dir_kwargs)
    assert sb.write_shares(run) == 0
    (run / "benchstat.csv").write_text(BENCHSTAT_CSV)
    (run / "raw.txt").write_text(_raw(rounds_in_raw, short_at_4))
    (run / "meta.txt").write_text(META.format(commit=commit, c8=commit[:8], focus=sb.FOCUS))
    return run


def test_table_shows_times_shares_and_thresholds(tmp_path):
    pin = _table_dir(tmp_path, sb.PIN)
    main = _table_dir(tmp_path, sb.MAIN)
    text = sb.table([pin, main])
    assert "### m1-1d3b1b00 (pin)" in text and "### m1-20865462 (main)" in text
    assert text.index("### m1-1d3b1b00") < text.index("### m1-20865462")
    assert "| 1 | 10 | 760.0 ± 1% | 536.9 ± 0% | 11,725 ± 0% |" in text
    assert "| 4 | 10 | 650.0 ± ∞ |" in text
    rows = {l.split(" | ")[0].lstrip("| "): l for l in text.splitlines() if l.startswith("| ")}
    # item 1: 11/80 = 13.75 % (printed 13.8; 11 of 100 = 11.0 % of all CPU samples).
    assert rows[sb.GROUPS[0].label].endswith("| 13.8 | 11.0 | 13.8 | 11.0 | yes (CPU, bytes) |")
    assert rows[sb.GROUPS[3].label].endswith("| 5.0 | 4.0 | 5.0 | 4.0 | yes (CPU, bytes) |")
    assert rows[sb.GROUPS[2].label].endswith("| open until M4 |")
    assert rows[sb.GROUPS[4].label].endswith("|  |")
    assert ("| listed items together (item 1, item 2, item 4) | 27.5 | | 27.5 | | "
            "20 % together: yes (CPU, bytes) |") in text
    # The focus line: 8,000 of 10,000 CPU samples (80.0 %); 8,000,000 of
    # 10,000,000 bytes, and 8,000,000 / 2**20 = 7.63 MiB.
    assert (f"under the focus `{sb.FOCUS}`: 8,000 CPU samples, 80.0 % of all CPU samples; "
            "7.6 MiB allocated, 80.0 % of all allocated bytes.") in text
    assert ("Samples in more than one group: 0 CPU samples (0.0 %), 0.0 MiB allocated (0.0 %).") in text
    assert "Under both `parseFamilies` and a listed item: 0 CPU samples, 0 bytes allocated." in text


# 1,500 CPU samples under parseFamilies and item 1's GetHistogramValue at once.
UNDER_BOTH = (fetch(M + "parseFamilies", M + "GetHistogramValue"), [1500, 15000])


def test_table_prints_the_overlap_and_the_samples_under_parsing_and_a_listed_item(tmp_path):
    text = sb.table([_table_dir(tmp_path, sb.MAIN, rows=scaled(100) + [UNDER_BOTH])])
    # Under the focus: 8,000 + 1,500 = 9,500 of 11,500 CPU samples (82.6 %);
    # bytes are 1,000 per CPU sample: 9,500,000 / 2**20 = 9.06 MiB, 82.6 %.
    assert (f"under the focus `{sb.FOCUS}`: 9,500 CPU samples, 82.6 % of all CPU samples; "
            "9.1 MiB allocated, 82.6 % of all allocated bytes.") in text
    # The sample is in two groups (parsing and item 1): 1,500 / 9,500 = 15.8 %;
    # 1,500,000 / 2**20 = 1.43 MiB.
    assert "Samples in more than one group: 1,500 CPU samples (15.8 %), 1.4 MiB allocated (15.8 %)." in text
    # Items 1 (2,600 / 9,500 = 27.4 %) and 2 (700 / 9,500 = 7.4 %) are listed, so
    # the sample lies under parseFamilies and a listed item.
    assert "Under both `parseFamilies` and a listed item: 1,500 CPU samples, 1,500,000 bytes allocated." in text


def test_table_prints_the_function_rows_half_up_under_the_group_table(tmp_path):
    # scaled(25): 2,000 CPU samples under the focus (the floor), 2,500 in all;
    # bytes are 1,000 per CPU sample, so each bytes share equals its CPU share.
    rows = scaled(25)
    gp = M + "(*HistogramMetricValue).GetPercentile"
    i = next(i for i, (s, _) in enumerate(rows) if [gp] in s)
    rows[i] = (rows[i][0], [5, 50])                       # GetPercentile: 150 -> 5
    rows[-1] = (rows[-1][0], [370, 3700])                 # worker.func1: 250 -> 370
    # A sample under two of the five: once for each, once in the union.
    rows.append((emit(M + "buildMetricLabels", M + "orderedGaugeLabelValues"), [25, 250]))
    run = _table_dir(tmp_path, sb.MAIN, rows=rows)
    s = json.loads((run / "shares.json").read_text())
    f = s["functions"]
    assert f["proposed"] == list(sb.PROPOSED) and f["patterns"] == dict(sb.FUNCTIONS)
    assert f["cpu"]["focus_total"] == 2000 and f["cpu"]["total"] == 2500
    assert f["cpu"]["functions"] == {"GetPercentile": 5, "histogramCollector.Set": 50, "buildMetricLabels": 150,
                                     "orderedGaugeLabelValues": 75, "mergeEngineSeries": 100,
                                     "GetHistogramValue": 75}
    # 5 + 50 + 150 + 75 + 100 = 380, less the 25 under two of them.
    assert f["cpu"]["proposed"] == 355 and f["alloc_space"]["proposed"] == 355_000
    text = sb.table([run])
    # Half up: 5/2000 = 0.25 % -> 0.3; 75/2000 = 3.75 % -> 3.8; 355/2000 =
    # 17.75 % -> 17.8, all three exact ties. Ties to even (Python's round())
    # would print the first as 0.2. Of all samples: 5/2500 = 0.2 %,
    # 75/2500 = 3.0 %, 355/2500 = 14.2 %.
    expected = ["| Function | worker CPU % | all CPU % | worker bytes % | all bytes % |",
                "|---|---:|---:|---:|---:|",
                "| `GetPercentile` | 0.3 | 0.2 | 0.3 | 0.2 |",
                "| `histogramCollector.Set` | 2.5 | 2.0 | 2.5 | 2.0 |",
                "| `buildMetricLabels` | 7.5 | 6.0 | 7.5 | 6.0 |",
                "| `orderedGaugeLabelValues` | 3.8 | 3.0 | 3.8 | 3.0 |",
                "| `mergeEngineSeries` | 5.0 | 4.0 | 5.0 | 4.0 |",
                "| `GetHistogramValue` | 3.8 | 3.0 | 3.8 | 3.0 |",
                "| the 5 functions the proposed changes act on, together | 17.8 | 14.2 | 17.8 | 14.2 |"]
    lines = text.splitlines()
    start = lines.index(expected[0])
    assert lines[start:start + len(expected)] == expected
    # Under the group table (after its last row), before the cut-stacks line.
    together = next(n for n, l in enumerate(lines) if l.startswith("| listed items together"))
    cut = next(n for n, l in enumerate(lines) if l.startswith("Cut stacks"))
    assert together < start < cut


def test_table_function_rows_take_bytes_from_the_mem_profile(tmp_path):
    # In _run_dir the bytes are 1,000 per CPU sample, so a bytes share made
    # from CPU counts would print the same. Here one sample is in the mem
    # profile only, under the focus and under mergeEngineSeries, so the bytes
    # shares differ from the CPU shares. pprof's mem report is made from the
    # mem profile itself, so that write_shares' cross-check still holds.
    rows = scaled(25)                                     # 2,000 CPU samples under the focus, 2,500 in all
    extra = [(emit(M + "mergeEngineSeries"), [1, 400_000, 0, 0])]
    mem_rows = [(s, [v[0], v[0] * 1000, 0, 0]) for s, v in rows] + extra
    mp = sb.parse_profile(encode(["alloc_objects", "alloc_space", "inuse_objects", "inuse_space"], mem_rows))
    cum = {name: sb.function_pct(mp, "alloc_space", re.escape(name) + "$") for name in CUM}
    mem_text = top_text({k: v for k, v in cum.items() if v is not None}, kind="alloc_space")
    run = _table_dir(tmp_path, sb.MAIN, rows=rows, mem_extra=extra, mem_text=mem_text)
    f = json.loads((run / "shares.json").read_text())["functions"]
    assert f["cpu"]["focus_total"] == 2000 and f["cpu"]["total"] == 2500
    assert f["alloc_space"]["focus_total"] == 2_400_000 and f["alloc_space"]["total"] == 2_900_000
    assert f["cpu"]["functions"]["mergeEngineSeries"] == 100
    assert f["alloc_space"]["functions"]["mergeEngineSeries"] == 500_000
    # The five share no sample here: 150 + 50 + 125 + 50 + 100 = 475 CPU
    # samples; bytes 475,000 + the extra 400,000.
    assert f["cpu"]["proposed"] == 475 and f["alloc_space"]["proposed"] == 875_000
    lines = sb.table([run]).splitlines()
    # CPU: 100/2,000 = 5.0, 100/2,500 = 4.0; bytes: 500,000/2,400,000 =
    # 20.83 -> 20.8, 500,000/2,900,000 = 17.24 -> 17.2.
    assert "| `mergeEngineSeries` | 5.0 | 4.0 | 20.8 | 17.2 |" in lines
    # CPU: 475/2,000 = 23.75 -> 23.8 (half up), 475/2,500 = 19.0; bytes:
    # 875,000/2,400,000 = 36.46 -> 36.5, 875,000/2,900,000 = 30.17 -> 30.2.
    assert "| the 5 functions the proposed changes act on, together | 23.8 | 19.0 | 36.5 | 30.2 |" in lines
    # A function the extra sample is not under: bytes shares over the larger
    # bytes totals (150,000/2,400,000 = 6.25 -> 6.3; /2,900,000 = 5.17 -> 5.2).
    assert "| `GetPercentile` | 7.5 | 6.0 | 6.3 | 5.2 |" in lines


def test_table_refuses_a_shares_json_without_the_function_rows(tmp_path):
    run = _table_dir(tmp_path, sb.MAIN)
    s = json.loads((run / "shares.json").read_text())
    del s["functions"]
    (run / "shares.json").write_text(json.dumps(s))
    with pytest.raises(ValueError, match="predates the per-function rows"):
        sb.table([run])


def _m4_inputs(run: Path):
    """M4's view of an M1 run: meta.txt as M4 requires it (at main, on a
    payload with this sha256, done), read back through M4's own m1_shares."""
    from harness import scrapechange as sc
    (run / "meta.txt").write_text(
        f"aibrix: {sb.MAIN}, exported with git archive\n"
        f"payload: bench/testdata/vllm-0.34-cpu-metrics/payload-load.txt, 1 bytes, sha256 {'ab' * 32}\n"
        "done: 2026-12-10T00:00:00Z\n")
    m1 = sc.m1_shares(run, "ab" * 32)
    # A usable load phase in which half the read bytes are unchanged: item 3's
    # estimate is then half of the parse share, far above 5 %, so M4 would
    # add it to the listed items' union.
    half = Fraction(1, 2)
    ctx = {"load": {"usable": True, "finished_per_s": 20.0}, "idle": {"usable": True}}
    shares = {"load": {"ratio": half, "median": half, "floor": half}, "idle": {"ratio": half}}
    return sc, m1, ctx, shares


def test_samples_under_parsing_and_a_listed_item_stop_m4(tmp_path):
    # M1's real share step on real profiles, then M4's check on its output:
    # a non-zero count must stop M4 before item 3 is added to "together".
    run = _run_dir(tmp_path / "a", scaled(100) + [UNDER_BOTH], name="m1-20865462-payload-load")
    assert sb.write_shares(run) == 0
    s = json.loads((run / "shares.json").read_text())
    assert s["listed"] == ["item1", "item2"]
    assert s["parsing_and_listed"] == {"cpu": 1500, "alloc_space": 1_500_000}
    sc, m1, ctx, shares = _m4_inputs(run)
    assert m1["cpu"]["parsing_and_listed"] == 1500 and m1["bytes"]["parsing_and_listed"] == 1_500_000
    with pytest.raises(SystemExit, match="both parseFamilies and a listed item \\(CPU 1500, bytes 1500000\\)"):
        sc.estimate_lines(m1, ctx, shares, sb.MAIN)
    # The same profile without that sample: the count is 0 and M4 adds item 3.
    run = _run_dir(tmp_path / "b", scaled(100), name="m1-20865462-payload-load")
    assert sb.write_shares(run) == 0
    sc, m1, ctx, shares = _m4_inputs(run)
    assert m1["cpu"]["parsing_and_listed"] == 0 and m1["bytes"]["parsing_and_listed"] == 0
    assert "Listed: item 1, item 2, item 4, item 3. Together: yes (CPU, bytes)." in sc.estimate_lines(
        m1, ctx, shares, sb.MAIN)


def test_table_heading_copies_the_meta_lines(tmp_path):
    text = sb.table([_table_dir(tmp_path, sb.PIN)])
    section = text[text.index("### m1-1d3b1b00"):]
    for key in ("aibrix", "payload", "profile", "go", "machine", "os", "kernel", "gce", "rounds"):
        line = next(l for l in META.splitlines() if l.startswith(key + ": "))
        line = line.format(commit=sb.PIN, c8=sb.PIN[:8], focus=sb.FOCUS)
        assert f"- {line}\n" in section, key


def test_table_names_a_constant_command_and_no_path(tmp_path):
    text = sb.table([_table_dir(tmp_path, sb.PIN)])
    assert "`uv run python -m harness.scrapebench table <run directories>`" in text
    assert str(tmp_path) not in text and "/private/" not in text


def test_table_counts_n_from_raw_txt(tmp_path):
    text = sb.table([_table_dir(tmp_path, sb.PIN, short_at_4=1)])
    assert "| 1 | 10 |" in text
    assert "| 4 | 9, expected 10 |" in text


def test_table_raises_without_shares_or_benchstat(tmp_path):
    run = _table_dir(tmp_path / "a", sb.PIN)
    (run / "shares.json").unlink()
    with pytest.raises(FileNotFoundError, match="shares.json"):
        sb.table([run])
    run = _table_dir(tmp_path / "b", sb.PIN)
    (run / "benchstat.csv").unlink()
    with pytest.raises(FileNotFoundError, match="benchstat.csv"):
        sb.table([run])
    with pytest.raises(ValueError):
        sb.table([])


def test_table_together_verdict_when_not_reached(tmp_path):
    # Only item 1 listed, at 12.5 % on both measures: not 20 % together.
    rows = [
        (emit(M + "GetHistogramValue"), [250, 2500]),
        (emit(M + "buildMetricLabels"), [80, 800]),
        (fetch(M + "mergeEngineSeries"), [80, 800]),
        (fetch(M + "parseFamilies"), [1590, 15900]),
    ]
    p = sb.parse_profile(encode(["samples", "cpu"], rows))
    cpu = sb.shares(p, "samples")
    listed = sb.listed_items(cpu, cpu)
    assert listed == ["item1"]
    # No deep sample: c = 0 in both profiles. The bytes profile has the CPU
    # profile's stacks and values, for the cut cases.
    mp = sb.parse_profile(encode(["alloc_objects", "alloc_space", "inuse_objects", "inuse_space"],
                                 [(st, [1, v[0], 0, 0]) for st, v in rows]))
    cut = {"cpu": sb.cut_stacks(p, "samples", sb.CPU_CUT_DEPTH),
           "alloc_space": sb.cut_stacks(mp, "alloc_space", sb.MEM_CUT_DEPTH)}
    # shares.json as write_shares writes it, with the CPU profile standing in
    # for the bytes profile (only the table is under test here).
    run = tmp_path / "m1-1d3b1b00"
    run.mkdir()
    (run / "shares.json").write_text(json.dumps({
        "focus": sb.FOCUS,
        "groups": {g.key: {"label": g.label} for g in sb.GROUPS} | {sb.REST: {"label": sb.REST_LABEL}},
        "cpu": cpu, "alloc_space": cpu, "listed": listed,
        "together": {"cpu": sb.union(p, "samples", listed), "alloc_space": sb.union(p, "samples", listed)},
        "parsing_and_listed": {"cpu": sb.parsing_and_listed(p, "samples", listed),
                               "alloc_space": sb.parsing_and_listed(p, "samples", listed)},
        "cut_stacks": cut | {"together": sb.together_if_cut(p, mp, cpu, cpu, cut)},
        "functions": {"patterns": dict(sb.FUNCTIONS), "proposed": list(sb.PROPOSED),
                      "cpu": sb.function_counts(p, "samples"), "alloc_space": sb.function_counts(p, "samples")}}))
    (run / "benchstat.csv").write_text(BENCHSTAT_CSV)
    (run / "raw.txt").write_text(_raw(10))
    (run / "meta.txt").write_text(META.format(commit=sb.PIN, c8=sb.PIN[:8], focus=sb.FOCUS))
    text = sb.table([run])
    assert ("| listed items together (item 1) | 12.5 | | 12.5 | | 20 % together: not reached by items 1, 2 "
            "and 4 alone; item 3 open until M4 |") in text
    assert text.count("| 4.0 | 4.0 | 4.0 | 4.0 | no |") == 2  # items 2 and 4


# --- The upstream check (owner item A5: beside ours, no verdict) --------------------

def test_upstream_check_prints_numbers_beside_ours_without_a_verdict():
    stats = sb.parse_benchstat(BENCHSTAT_CSV)
    shares_json = {"cpu": {"total": 1000, "groups": {"parsing": {"value": 603}}}}
    lines = sb.upstream_check(stats, shares_json)
    text = "\n".join(lines)
    assert "| allocations per scrape | 11,725 | 11,720 | +0.04 % |" in text
    assert "| bytes per scrape, against 535 KiB | 549,805 | 547,840 | +0.36 % |" in text
    assert "| bytes per scrape, against 535 kB | 549,805 | 535,000 | +2.77 % |" in text
    assert "| µs per scrape | 760.0 | 2,100.0 | other machine; not compared |" in text
    assert "| parseFamilies, % of all CPU samples | 60.3 % |" in text
    for word in ("agree", "DISAGREE", "tolerance", "pass", "fail"):
        assert word not in text


def test_upstream_check_is_printed_for_the_pin_on_the_sample_only(tmp_path):
    text = sb.table([_table_dir(tmp_path, sb.PIN), _table_dir(tmp_path, sb.MAIN)])
    assert text.count("Upstream's numbers beside ours") == 1
    assert text.index("Upstream's numbers") < text.index("### m1-20865462")


# --- The runner ----------------------------------------------------------------------

def _shell_value(name: str) -> str:
    m = re.search(rf"^{name}='?([^'\n]*)'?$", RUNNER.read_text(), re.M)
    assert m, name
    return m.group(1)


def test_runner_uses_the_same_focus_and_floor():
    assert _shell_value("FOCUS") == sb.FOCUS
    assert int(_shell_value("MIN_FOCUS_SAMPLES")) == sb.MIN_FOCUS_SAMPLES


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_runner_parses_and_stops_on_missing_or_bad_settings(tmp_path):
    assert subprocess.run(["bash", "-n", str(RUNNER)]).returncode == 0
    base = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    r = subprocess.run(["bash", str(RUNNER)], env=base, capture_output=True, text=True)
    assert r.returncode == 2 and "AIBRIX is not set" in r.stderr
    full = base | {k: str(tmp_path / k) for k in
                   ("AIBRIX", "OUT_PARENT", "WORK", "MACHINE_FILE", "LSCPU_FILE")} | {
        "COMMITS": sb.PIN, "HARNESS_COMMIT": "0" * 40}
    r = subprocess.run(["bash", str(RUNNER)], env=full | {"M1_ORDER": "random"}, capture_output=True, text=True)
    assert r.returncode == 2 and "M1_ORDER" in r.stderr
    r = subprocess.run(["bash", str(RUNNER)], env=full | {"SMOKE": "yes"}, capture_output=True, text=True)
    assert r.returncode == 2 and "SMOKE" in r.stderr
    assert not (tmp_path / "WORK").exists() and not (tmp_path / "OUT_PARENT").exists()
