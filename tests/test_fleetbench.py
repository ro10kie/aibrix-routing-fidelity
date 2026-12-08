import pytest

from harness import fleetbench as fb

# The shape benchstat v0.0.0-20261117185222-4febdb082b2c writes with -format csv,
# for a file with two packages (checked on a made-up input on 2026-12-08).
CSV = """goos: darwin
goarch: arm64
pkg: github.com/vllm-project/aibrix/pkg/plugins/gateway/algorithms
cpu: Apple M4
,raw.txt,
,sec/op,CI
FleetRouting_Full/N=16/least-request-10,1.0e-05,2%
FleetRouting_Full/N=64/least-request-10,4.0e-05,1%
FleetRouting_Full/N=128/least-request-10,8.0e-05,3%
FleetRouting_Full/N=128/prefix-cache-10,9.0e-05,3%
CandidateSelection_ByK/e2e/K=64/N=128/least-request-10,7.0e-05,2%
CandidateSelection_ByK/e2e/K=64/N=4096/least-request-10,1.8e-04,∞
geomean,5.0e-05,

,raw.txt,
,allocs/op,CI
FleetRouting_Full/N=16/least-request-10,150,0%
FleetRouting_Full/N=64/least-request-10,600,0%
FleetRouting_Full/N=128/least-request-10,1200,0%
FleetRouting_Full/N=128/prefix-cache-10,1000,0%
CandidateSelection_ByK/e2e/K=64/N=128/least-request-10,1100,0%
CandidateSelection_ByK/e2e/K=64/N=4096/least-request-10,2200,0%
geomean,700,

pkg: github.com/vllm-project/aibrix/pkg/plugins/gateway/algorithms/prefixcache
,raw.txt,
,sec/op,CI
PrefixCandidateScores/kvSync=false/N=32/estimate-10,2.0e-06,1%
PrefixCandidateScores/kvSync=true/N=32/estimate-10,3.0e-06,1%
PrefixCandidateScores/kvSync=true/N=32/full-score-10,5.0e-06,1%
geomean,3.0e-06,
"""


def test_parse_reads_units_and_strips_gomaxprocs():
    stats = fb.parse(CSV)
    assert stats[("FleetRouting_Full/N=16/least-request", "sec/op")] == fb.Stat(1.0e-05, "2%")
    assert stats[("FleetRouting_Full/N=16/least-request", "allocs/op")] == fb.Stat(150, "0%")
    assert stats[("CandidateSelection_ByK/e2e/K=64/N=4096/least-request", "sec/op")].ci == "∞"
    assert ("PrefixCandidateScores/kvSync=true/N=32/full-score", "sec/op") in stats
    assert not any(name == "geomean" for name, _ in stats)


def test_parse_keeps_a_question_mark_and_rejects_other_cis():
    assert fb.parse(",raw.txt,\n,sec/op,CI\nA-10,1,?\n")[("A", "sec/op")].ci == "?"
    with pytest.raises(ValueError):
        fb.parse(",raw.txt,\n,sec/op,CI\nA-10,1,n/a\n")


def test_parse_rejects_a_name_twice_for_one_unit():
    with pytest.raises(ValueError):
        fb.parse(",raw.txt,\n,sec/op,CI\nA-10,1,1%\nA-10,2,1%\n")


def test_full_and_byk_series():
    stats = fb.parse(CSV)
    assert list(fb.full_series(stats, "least-request")) == [16, 64, 128]
    assert list(fb.full_series(stats, "prefix-cache")) == [128]
    assert fb.byk_series(stats, "least-request")[4096].value == pytest.approx(1.8e-04)


def test_default_series_switches_to_the_stage_above_k():
    stats = fb.parse(CSV)
    s = fb.default_series(stats, "least-request")
    assert list(s) == [16, 64, 128, 4096]
    assert s[64].value == pytest.approx(4.0e-05)   # full at N = K
    assert s[128].value == pytest.approx(7.0e-05)  # the stage, not full (8.0e-05)
    allocs = fb.default_series(stats, "least-request", "allocs/op")
    assert allocs[128].value == 1100


def test_prefix_series():
    stats = fb.parse(CSV)
    assert fb.prefix_series(stats, True, "estimate")[32].value == pytest.approx(3.0e-06)
    assert fb.prefix_series(stats, False, "full-score") == {}


def _section(text, title):
    lines = text.splitlines()
    i = lines.index(f"**{title}**")
    out = []
    for l in lines[i + 4:]:  # title, blank, header, rule
        if not l.startswith("|"):
            break
        out.append(l)
    return out


def test_table_sections_ratios_and_n():
    text = fb.table(fb.parse(CSV), samples=10)
    assert "n = 10" in text
    full = _section(text, "full, least-request")
    assert full[0].startswith("| 16 | 10.0 ± 2% | 1.00× |")
    assert full[2].startswith("| 128 | 80.0 ± 3% | 8.00× |")
    assert full[2].endswith("| 1,200 |")
    default = _section(text, "default (K=64), least-request")
    assert [r.split(" | ")[0] for r in default] == ["| 16", "| 64", "| 128", "| 4096"]
    assert "70.0 ± 2% | 7.00×" in default[2]
    assert "180.0 ± ∞ | 18.00×" in default[3]
    assert _section(text, "full, prefix-cache") == ["| 128 | 90.0 ± 3% | 1.00× | – | 1,000 |"]


def test_figure_writes_a_png(tmp_path):
    path = tmp_path / "f.png"
    fb.figure(fb.parse(CSV), path)
    assert path.read_bytes()[:4] == b"\x89PNG"
