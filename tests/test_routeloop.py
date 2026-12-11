import gzip
import json
import re
import subprocess
import sys
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from harness import routeloop as rl

ROOT = Path(__file__).resolve().parents[1]
ORDER_FILE = ROOT / "bench" / "scrape" / "route-order.txt"
TEST_GO = ROOT / "bench" / "scrape" / "routeloop_test.go"
SENDER_GO = ROOT / "bench" / "scrape" / "routesender" / "main.go"

META = """measurement: M3, docs/design.md 5.18
aibrix: 20865462417ca930ba112fea19ce46ed590b743e, fetched with git archive
harness: 0123456789abcdef0123456789abcdef01234567
verdict script: harness/routeloop.py 89abcdef
go: go version go1.22.6 linux/amd64; GOTOOLCHAIN=go1.22.6, -trimpath
machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online
  an indented line: skipped
gce: n2-standard-8, us-central1-a, cpu platform Intel Ice Lake
kv critical free: the sample's usage 0.9655 is above 1 - 0.10
klog: stderr to /dev/shm/rf-m3-<window>.log on tmpfs, no reader
idle: ok
done: 2026-12-10T10:30:00Z
"""


# --- Synthetic runs ---------------------------------------------------------------

def struct_tags(path: Path, struct: str) -> tuple[str, ...]:
    text = path.read_text()
    body = text.split(f"type {struct} struct {{", 1)[1].split("\n}", 1)[0]
    return tuple(line.split('json:"', 1)[1].split('"', 1)[0]
                 for line in body.splitlines() if 'json:"' in line)


def nearest(values, num, den):
    """An independent nearest rank for the fixtures: sorted, k = ceil(num n / den)."""
    v = sorted(values)
    k = -(-num * len(v) // den)
    return v[k - 1]


def latencies(spec, n):
    """spec (a, b): half the values a, half b, so p50 = a and p99 = b."""
    a, b = spec
    return [a] * (n // 2) + [b] * (n - n // 2)


class RunDir:
    """Writes a run directory as the runner would, from per-window specs."""

    def __init__(self, path: Path, smoke: bool = False):
        self.path = path
        self.smoke = smoke
        self.tests, self.senders, self.runners = [], [], []
        self.check_lines: list[str] = []
        self.stamps: dict[str, str] = {}
        self.clock = 1_700_000_000_000_000_000
        self.positions = {line[:4]: line[4] for line in rl.order_lines()}
        self.meta = META + ("smoke: yes, not a result\n" if smoke else "")

    def window(self, case, rnd, cpus, pods, k, arm, position, *, rerun=False, n_dec=40,
               lat=(200_000, 400_000), noop=(50_000, 80_000), n_noop=20, count_s=None,
               of_target=1.0, lag_p99=5_000, result="ok", reason="", test=None,
               sender=None, runner=None):
        wid = f"{case}-r{rnd}-c{cpus}-p{pods}-w{k}" + ("-rerun" if rerun else "")
        count_s = count_s or (5 if case == "selfcheck" else 40)
        seed = 100000 * rl.CASE_CODES[case] + rnd * 10000 + cpus * 1000 + pods
        self.clock += 60_000_000_000
        decs = latencies(lat, n_dec)
        noops = latencies(noop, n_noop)
        rows = []
        for i, (kind, value) in enumerate([(1, v) for v in decs] + [(2, v) for v in noops]):
            t_sched = 7_200_000_000 + 1000 * i
            t_send = t_sched + 500
            t_ack = t_send + value
            delay = 1000 if kind == 1 else 0
            rows.append(f"{i},{kind},{i % 4096},0,{t_sched},{t_send},{t_send + 1000},"
                        f"{t_send + 2000},{t_ack - 1000},{t_ack},{delay}")
        self.stamps[wid] = ",".join(rl.STAMP_HEADER) + "\n" + "".join(r + "\n" for r in rows)
        n = len(rows) + 100
        t = {f: 0 for f in rl.TEST_FIELDS}
        t.update(window=wid, case=case, round=rnd, cpus=cpus, pods=pods, arm=arm,
                 position=position, seed=seed, count_s=count_s, gomaxprocs=cpus,
                 cpus_allowed="1-3", klog="stderr-file-tmpfs-no-reader", t0_real_ns=self.clock,
                 n=n, received=n, finished=n, end_received=True, end_count=n, writer_replies=n,
                 resolved_strategies={}, guard_a_rel_ns=7_050_000_000,
                 guard_b_rel_ns=(7.25 + count_s) * 1e9, cores=0.5, cg_nr_periods=400,
                 cg_nr_throttled=4, cpu_max=f"{cpus}00000 100000", gc_cycles=10,
                 sched_latency_p99_upper_ns=65536, scrapes_per_s=pods * 20.0 * of_target,
                 target_per_s=pods * 20.0, of_target=of_target, rejections={},
                 close_rel_ns=-1 if arm == "on" else 5_050_000_000, payload_model="m",
                 payload_sha256="abc", prompt_pool_sha256="def",
                 checks={c: "ok" for c in ("k2", "k4", "k7", "k9", "k10", "k11")})
        t.update(test or {})
        s = {f: 0 for f in rl.SENDER_FIELDS}
        s.update(window=wid, seed=seed, rate=16 * pods, count_s=count_s, n=n, n_decisions=n_dec,
                 n_noops=n_noop, sent=n, acked=n, overload=False, overload_reason="",
                 counted_decisions=n_dec, counted_noops=n_noop, lag_p99_ns=lag_p99,
                 dec_p50_ns=nearest(decs, 50, 100) if decs else -1,
                 dec_p99_ns=nearest(decs, 99, 100) if decs else -1,
                 dec_max_ns=max(decs) if decs else -1, k11="ok", k12="ok")
        s.update(sender or {})
        r = {f: 0 for f in rl.RUNNER_FIELDS}
        r.update(window=wid, arm=arm, t0_real_ns=self.clock, a_start_rel_ns=7_050_000_000,
                 b_start_rel_ns=7_250_000_000 + count_s * 1_000_000_000, band_a_ok=True,
                 band_b_ok=True, clk_tck=100, cpu0_busy_ticks=200, cpu0_total_ticks=1000,
                 redis_run_delay_ns=1_000_000 if arm == "on" else 500_000,
                 prefix_cache_route_lines=n_dec)
        r.update(runner or {})
        self.tests.append(t)
        self.senders.append(s)
        self.runners.append(r)
        values = {c: ("void" if result == "void" and c == "K11" else "ok") for c in rl.WINDOW_CHECKS}
        self.check_lines.append(f"window {wid} arm={arm} " + " ".join(
            f"{c}={v}" for c, v in values.items()) + f" result={result} reason={reason or result}")
        return s

    def cell_round(self, case, rnd, cpus, pods, *, on=(200_000, 400_000), off1=(200_000, 400_000),
                   off2=None, rerun=False, void=(), position=None, cell_line=True,
                   on_kw=None, off_kw=None, **kw):
        """Three windows; on, off1, off2 are the latency specs of the on window and
        of the off windows in time order. void: the k of windows that void."""
        if position is None:
            position = self.positions[(case, rnd, cpus, pods)]
        off2 = off2 or off1
        offs = iter([off1, off2])
        senders = {}
        for k in (1, 2, 3):
            is_on = k == position
            arm = ("p1" if case == "p1" else "on") if is_on else "off"
            extra = dict(kw)
            extra.update((on_kw if is_on else off_kw) or {})
            result = "void" if k in void else "ok"
            senders[k] = (arm, self.window(case, rnd, cpus, pods, k, arm, position, rerun=rerun,
                                           lat=on if is_on else next(offs), result=result,
                                           **extra))
        ident = f"{case}-r{rnd}-c{cpus}-p{pods}" + ("-rerun" if rerun else "")
        on_s = next(s for a, s in senders.values() if a != "off")
        off_s = [s for a, s in senders.values() if a == "off"]
        k12x = "ok"
        if case != "p1" and on_s["lag_p99_ns"] - max(s["lag_p99_ns"] for s in off_s) > 20_000:
            k12x = "void"
        ok = k12x == "ok" and not void
        if cell_line:
            self.check_lines.append(f"cell {ident} K12x={k12x} result={'ok' if ok else 'void'} "
                                    f"reason={'ok' if ok else 'void'}")
        if case == "p1" and rnd == 1 and cell_line:
            d1 = 2 * on_s["dec_p99_ns"] - off_s[0]["dec_p99_ns"] - off_s[1]["dec_p99_ns"]
            result = ("pass" if d1 >= 4_000_000 else "fail") if ok else "void"
            self.check_lines.append(f"gate {ident} d1_ns={d1} result={result}")
        return ident

    def write(self) -> Path:
        p = self.path
        (p / "stamps").mkdir(parents=True)
        (p / "meta.txt").write_text(self.meta)
        (p / "order.txt").write_text(rl.order_text())
        for name, records in (("raw-test.jsonl", self.tests), ("raw-sender.jsonl", self.senders),
                              ("raw-runner.jsonl", self.runners)):
            (p / name).write_text("".join(json.dumps(r) + "\n" for r in records))
        (p / "checks.txt").write_text("".join(line + "\n" for line in self.check_lines))
        for wid, text in self.stamps.items():
            with gzip.open(p / "stamps" / f"{wid}.csv.gz", "wt") as f:
                f.write(text)
        return p


def full_run(path: Path, *, effect_cells=(), p1_on=(200_000, 4_400_000), n_dec=2000,
             of_target=None, secondary_cells=()) -> RunDir:
    """A whole session: the self-check, 5 P1 rounds, 4 cells x 5 rounds. Off
    windows have p50 0.2 ms and p99 0.4 ms; on windows the same unless the cell
    is in effect_cells (p99 0.6 ms) or secondary_cells (p50 0.3 ms)."""
    run = RunDir(path)
    run.cell_round("selfcheck", 1, 1, 4)
    for rnd in range(1, 6):
        run.cell_round("p1", rnd, 1, 16, on=p1_on, n_dec=n_dec)
    for rnd in range(1, 6):
        for cell in rl.CELLS:
            on = (200_000, 400_000)
            if cell in effect_cells:
                on = (200_000, 600_000)
            if cell in secondary_cells:
                on = (300_000, 420_000)
            targets = (of_target or {}).get(cell, 1.0)
            run.cell_round("main", rnd, *cell, on=on, n_dec=n_dec,
                           on_kw={"of_target": targets})
    return run


# --- Percentiles, medians, the sign test --------------------------------------------

def test_nearest_rank():
    v = list(range(1, 101))
    assert rl.nearest_rank(v, 50, 100) == 50
    assert rl.nearest_rank(v, 99, 100) == 99
    assert rl.nearest_rank([7], 99, 100) == 7
    assert rl.nearest_rank([], 50, 100) is None
    big = list(range(1, 2001))
    assert rl.nearest_rank(big, 99, 100) == 1980      # k = ceil(0.99 x 2000)
    assert rl.nearest_rank(list(range(1, 2002)), 99, 100) == 1981  # ceil(1980.99)
    assert rl.nearest_rank(list(range(1, 20001)), 999, 1000) == 19980
    assert rl.nearest_rank([1, 2, 3], 1, 1) == 3     # the maximum


def test_median_is_exact():
    assert rl.median([5, 1, 3, 2, 4]) == 3
    assert rl.median([1, 2]) == Fraction(3, 2)
    assert rl.median([Fraction(1, 3), Fraction(2, 3)]) == Fraction(1, 2)
    assert rl.median([]) is None


def test_sign_test():
    assert rl.sign_test(10, 10) == 1
    p = rl.sign_test(15, 5)
    assert p == Fraction(2 * sum(__import__("math").comb(20, k) for k in range(6)), 2 ** 20)
    assert abs(float(p) - 0.0414) < 0.0001
    assert rl.sign_test(20, 0) == Fraction(2, 2 ** 20)
    assert rl.sign_test(0, 20) == Fraction(2, 2 ** 20)
    assert rl.sign_test(0, 0) == 1


# --- S3-N (b) -------------------------------------------------------------------------

N = [(2000, 2000, 2000)] * 5


def rounds(on, off1, off2=None, count=5):
    off2 = off1 if off2 is None else off2
    return [(on, off1, off2)] * count


def test_an_effect():
    v = rl.judge("p99", rounds(1500, 1000), N)
    assert v.status == rl.EFFECT and v.reasons == []
    assert v.median_d == 500 and v.median_q == Fraction(3, 2) and v.max_aa == 0


def test_q_exactly_1_10_counts():
    assert rl.judge("p99", rounds(1100, 1000), N).status == rl.EFFECT
    v = rl.judge("p99", rounds(1099, 1000), N)
    assert v.status == rl.NO_EFFECT and "median q_r under 1.10" in v.reasons


def test_share_d_exactly_a_tenth_of_a_point_counts():
    on, off = Fraction(1, 1000), Fraction(0)
    assert rl.judge("share1", rounds(on, off)).status == rl.EFFECT
    v = rl.judge("share2", rounds(Fraction(999, 1000000), off))
    assert v.status == rl.NO_EFFECT and "median d_r under 0.1 percentage points" in v.reasons


def test_one_round_not_above_both_offs():
    # Round 5: on equals its second off window; everything else would be an effect.
    values = rounds(1500, 1000, count=4) + [(1100, 1000, 1100)]
    v = rl.judge("p99", values, N)
    assert v.status == rl.NO_EFFECT
    assert "on not above both off windows in every round" in v.reasons


def test_median_d_equal_to_max_aa_is_no_effect():
    # Round 1: offs 950 and 1050 (aa 100, base 1000), on 1100: d 100. Others: d 100, aa 0.
    values = [(1100, 950, 1050)] + rounds(1100, 1000, count=4)
    v = rl.judge("p99", values, N)
    assert v.median_d == 100 and v.max_aa == 100 and v.median_q == Fraction(11, 10)
    assert v.status == rl.NO_EFFECT and v.reasons == ["median d_r not above max aa_r"]
    assert v.max_d == 100
    values = [(1101, 950, 1050)] + rounds(1101, 1000, count=4)
    assert rl.judge("p99", values, N).status == rl.EFFECT


def test_four_rounds_are_not_judged():
    v = rl.judge("p99", rounds(1500, 1000, count=4), N[:4])
    assert v.status == rl.NOT_JUDGED and "4 of 5 complete rounds" in v.reasons
    assert rl.judge("p99", [], []).status == rl.NOT_JUDGED


@pytest.mark.parametrize("quantity,at_limit,over", [
    ("p99", 2000, 1999),
    ("p50", 40, 39),
])
def test_the_n_rule_at_and_over_its_limit(quantity, at_limit, over):
    values = rounds(1500, 1000)
    assert rl.judge(quantity, values, [(at_limit,) * 3] * 5).status == rl.EFFECT
    ns = [(at_limit,) * 3] * 4 + [(at_limit, at_limit, over)]
    v = rl.judge(quantity, values, ns)
    assert v.status == rl.NOT_JUDGED
    assert v.reasons == [f"n(1 - q) < 20 in 1 windows (lowest n {over})"]


def test_shares_are_exempt_from_the_n_rule():
    values = rounds(Fraction(1, 10), Fraction(0))
    assert rl.judge("share1", values, [(1, 1, 1)] * 5).status == rl.EFFECT


def test_p99_noise_at_and_over_a_fifth():
    # aa 200 on base 1000: exactly 1/5, judged.
    at = [(1300, 900, 1100)] + rounds(1300, 1000, count=4)
    v = rl.judge("p99", at, N)
    assert v.status == rl.EFFECT and v.max_ratio == Fraction(1, 5)
    over = [(1300, 900, 1101)] + rounds(1300, 1000, count=4)
    v = rl.judge("p99", over, N)
    assert v.status == rl.NOT_JUDGED and v.reasons[0].startswith("max aa_r/base_r")


def test_p50_noise_at_and_over_a_tenth():
    at = [(1200, 950, 1050)] + rounds(1200, 1000, count=4)
    assert rl.judge("p50", at, N).status == rl.EFFECT
    over = [(1200, 950, 1051)] + rounds(1200, 1000, count=4)
    assert rl.judge("p50", over, N).status == rl.NOT_JUDGED


def test_share_noise_at_and_over_a_tenth_of_a_point():
    on = Fraction(1, 100)
    at = [(on, Fraction(0), Fraction(1, 1000))] + rounds(on, Fraction(0), count=4)
    assert rl.judge("share1", at).status == rl.EFFECT
    over = [(on, Fraction(0), Fraction(1001, 1000000))] + rounds(on, Fraction(0), count=4)
    v = rl.judge("share1", over)
    assert v.status == rl.NOT_JUDGED and v.reasons[0].startswith("max aa_r")


def test_a_value_on_the_losing_side_never_prints_as_its_threshold():
    # q 1.0996 is under 1.10 and prints so with 4 places; at 3 it would read 1.100.
    assert rl._q_text(Fraction(10996, 10000)) == "1.0996"
    assert rl._q_text(Fraction(109996, 100000)) == "1.1000 (exactly 27499/25000)"
    assert rl._q_text(Fraction(11, 10)) == "1.1000"
    over = [(on := Fraction(1, 100), Fraction(0), Fraction(1001, 1000000))] + rounds(on, Fraction(0), count=4)
    assert rl.judge("share1", over).reasons == ["max aa_r 0.100 % (exactly 1001/1000000) above 0.100 %"]
    # aa 22228 on base 111114: 0.200046..., over 1/5 but 0.2000 at 4 places.
    v = rl.judge("p99", [(130000, 100000, 122228)] + rounds(130000, 100000, count=4), N)
    assert v.status == rl.NOT_JUDGED and v.max_ratio > Fraction(1, 5)
    assert v.reasons[0].startswith("max aa_r/base_r 0.2000 (exactly ")


def test_rounding_is_symmetric_about_zero():
    assert rl._fixed(Fraction(-5, 2), 0) == "-3" and rl._fixed(Fraction(5, 2), 0) == "3"
    assert rl.ms(-500) == "-0.001" and rl.ms(500) == "0.001"
    assert rl.ms(-400) == "0.000" and rl.us(-500) == "-0.5"


def test_n1_figures():
    values = [(1300, 900, 1100), (1300, 1000, 1050), (1300, 1000, 1000),
              (1300, 990, 1000), (1300, 1000, 1030)]
    v = rl.judge("p99", values, N)
    assert v.aa == [200, 50, 0, 10, 30]
    assert v.median_aa == 30 and v.max_aa == 200
    assert v.max_ratio == Fraction(200, 1000)
    assert v.max_d == 1300 - Fraction(990 + 1000, 2)


def test_negative_d_is_reported_as_negative():
    v = rl.judge("p99", rounds(900, 1000), N)
    assert v.status == rl.NO_EFFECT and v.median_d == -100
    assert rl.band(v, True).startswith("negligible") and "negative" in rl.band(v, True)


# --- Bands, floor, service, labels, P1 ------------------------------------------------

def verdict_with_d(d):
    return rl.judge("p99", rounds(1_000_000 + d, 1_000_000), N)


def test_bands_and_the_floor():
    assert rl.band(verdict_with_d(99_999), True).startswith("negligible")
    assert rl.band(verdict_with_d(99_999), False) == "not resolvable (harness floor)"
    assert rl.band(verdict_with_d(100_000), True).startswith("0.1-1 ms")
    assert rl.band(verdict_with_d(100_000), False).startswith("0.1-1 ms")
    assert rl.band(verdict_with_d(999_999), True).startswith("0.1-1 ms")
    assert rl.band(verdict_with_d(1_000_000), True).startswith("visible")
    assert rl.band(rl.judge("p99", [], []), True) is None
    assert rl.floor_ok(99_999) and not rl.floor_ok(100_000) and not rl.floor_ok(None)


def test_mostly_service_time():
    assert rl.mostly_service(Fraction(100), Fraction(51))
    assert not rl.mostly_service(Fraction(100), Fraction(50))
    assert not rl.mostly_service(Fraction(-100), Fraction(0))
    assert not rl.mostly_service(None, Fraction(1))


def on_rounds(*of_target):
    """Cell-rounds whose only window is an on window with the given of_target."""
    return [rl.CellRound(f"main-r{i}-c2-p32", "main", i, 2, 32, False, {2: rl.Window(
        f"main-r{i}-c2-p32-w2", "main", i, 2, 32, 2, False, {"of_target": s}, {}, {}, None,
        arm="on")}) for i, s in enumerate(of_target, 1)]


def test_loop_label_at_its_two_boundaries():
    # Exact fractions: no float equals 0.99 or 0.9. Exactly 99 % keeps up,
    # exactly 90 % does not count as under 90 %.
    keeps, under = Fraction(99, 100), Fraction(9, 10)
    tiny = Fraction(1, 10 ** 9)
    assert rl.loop_label(on_rounds(keeps, keeps, 1)) == rl.KEEPS
    assert rl.loop_label(on_rounds(keeps - tiny, 1, 1)) == rl.PARTLY
    assert rl.loop_label(on_rounds(under, under - tiny)) == rl.PARTLY
    assert rl.loop_label(on_rounds(under - tiny, under - tiny)) == rl.DOES_NOT
    assert rl.loop_label([]) is None


def test_p1_rule():
    assert rl.p1_passes(rl.judge("p99", rounds(3_000_000, 1_000_000), N))
    assert rl.p1_passes(rl.judge("p99", rounds(3_000_000, 1_000_000)[:4] +
                                 [(3_000_000, 1_000_000, 1_000_000)], N))
    # d exactly 2 ms passes; just under fails; an effect is needed.
    assert rl.p1_passes(rl.judge("p99", rounds(12_000_000, 10_000_000), N))
    assert not rl.p1_passes(rl.judge("p99", rounds(11_999_999, 10_000_000), N))
    assert not rl.p1_passes(rl.judge("p99", rounds(3_000_000, 1_000_000, count=4), N[:4]))


# --- Outcomes (6.5) -------------------------------------------------------------------

EFF = rl.judge("p99", rounds(1500, 1000), N)
NOE = rl.judge("p99", rounds(1000, 1000), N)
NJ = rl.judge("p99", [], [])
CELLS = rl.CELLS
LABELS = {(1, 16): rl.KEEPS, (1, 32): rl.DOES_NOT, (2, 32): rl.PARTLY, (2, 64): rl.DOES_NOT}


def primary(*statuses):
    return dict(zip(CELLS, statuses))


def secondary(effect_at=None):
    return {(c, q): (EFF if (c, q) == effect_at else NOE) for c in CELLS for q in rl.SECONDARY}


def test_o5_when_p1_fails_even_with_effects():
    assert rl.select_outcomes(False, primary(EFF, EFF, EFF, EFF), secondary(), LABELS) == [("O5", None)]


def test_o5_when_no_primary_case_is_judged():
    assert rl.select_outcomes(True, primary(NJ, NJ, NJ, NJ), secondary(((1, 16), "p50")),
                              LABELS) == [("O5", None)]


def test_o1_o2_mixed_and_partly():
    out = rl.select_outcomes(True, primary(EFF, EFF, EFF, NJ), secondary(), LABELS)
    assert out == [("O2", (1, 16)), ("O1", (1, 32)), ("O2", (2, 32))]


def test_a_primary_effect_takes_precedence_over_secondary():
    out = rl.select_outcomes(True, primary(NOE, EFF, NOE, NOE), secondary(((1, 16), "share1")), LABELS)
    assert out == [("O1", (1, 32))]


def test_o4_and_o3():
    assert rl.select_outcomes(True, primary(NOE, NJ, NOE, NOE), secondary(((2, 64), "share2")),
                              LABELS) == [("O4", None)]
    assert rl.select_outcomes(True, primary(NOE, NJ, NOE, NOE), secondary(), LABELS) == [("O3", None)]


# --- The order and the field lists (I2, I13) -------------------------------------------

def test_order_lines():
    lines = rl.order_lines()
    assert len(lines) == 26
    assert lines[0][:4] == ("selfcheck", 1, 1, 4)
    assert lines[1][:4] == ("p1", 1, 1, 16)
    assert [l[:4] for l in lines[2:6]] == [("main", 1, 1, 16), ("main", 1, 1, 32),
                                            ("main", 1, 2, 32), ("main", 1, 2, 64)]
    assert [l[:4] for l in lines[22:]] == [("p1", r, 1, 16) for r in (2, 3, 4, 5)]
    assert all(1 <= l[4] <= 3 for l in lines)
    text = rl.order_text()
    assert text.startswith("# order seed 20261209\n") and text.count("\n") == 27
    assert rl.seed_of("selfcheck", 1, 1, 4) == 211004
    assert rl.seed_of("p1", 1, 1, 16) == 111016
    assert rl.seed_of("main", 3, 2, 64) == 32064


def test_order_cli_prints_the_order():
    out = subprocess.run([sys.executable, "-m", "harness.routeloop", "order", "--seed", "20261209"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert out == rl.order_text(20261209)


def test_the_committed_order_is_regenerated():
    if not ORDER_FILE.exists():
        pytest.skip("bench/scrape/route-order.txt not written yet (integration)")
    assert ORDER_FILE.read_text() == rl.order_text(rl.ORDER_SEED)


def test_test_fields_match_the_go_struct():
    if not TEST_GO.exists():
        pytest.skip("bench/scrape/routeloop_test.go not written yet (integration)")
    assert struct_tags(TEST_GO, "rfRouteResult") == rl.TEST_FIELDS


def test_sender_fields_match_the_go_struct():
    if not SENDER_GO.exists():
        pytest.skip("bench/scrape/routesender/main.go not written yet (integration)")
    assert struct_tags(SENDER_GO, "senderResult") == rl.SENDER_FIELDS


def test_order_txt_must_match_its_seed(tmp_path):
    (tmp_path / "order.txt").write_text(rl.order_text().replace("main 1 1 16 2", "main 1 1 16 1"))
    with pytest.raises(ValueError, match="differs"):
        rl.read_order(tmp_path / "order.txt")
    (tmp_path / "order.txt").write_text(rl.order_text(7))
    with pytest.raises(ValueError, match="seed 7"):
        rl.read_order(tmp_path / "order.txt")


# --- Loading --------------------------------------------------------------------------

def small_run(path, **kw):
    run = RunDir(path, **kw)
    run.cell_round("selfcheck", 1, 1, 4)
    run.cell_round("p1", 1, 1, 16)
    run.cell_round("main", 1, 1, 16)
    return run


def test_load_a_small_run(tmp_path):
    loaded = rl.load(small_run(tmp_path / "m3-20865462").write())
    assert len(loaded.windows) == 9
    w = loaded.windows["main-r1-c1-p16-w2"]
    assert w.arm == "on"  # order.txt: main 1 1 16 position 2
    assert w.dec.n == 40 and w.dec.p50 == 200_000 and w.dec.p99 == 400_000
    assert w.dec.share1 == 0 and w.noop.n == 20
    assert w.dec.parts["service"] == (197_000, 397_000)
    assert w.dec.parts["delay"] == (1000, 1000) and w.noop.parts["delay"] == (0, 0)
    assert loaded.cell_rounds["main-r1-c1-p16"].complete


def test_kind_stats_leaves_out_rows_without_a_reply():
    def row(i, latency):
        t_send = 7_200_000_500 + 1000 * i
        t_ack = t_send + latency
        return (i, 1, 0, 0, t_send - 500, t_send, t_send + 1000, t_send + 2000, t_ack - 1000,
                t_ack, 1000)
    acked = [row(0, 200_000), row(1, 400_000), row(3, 300_000)]
    t_sched = 7_200_002_000
    lost = (2, 1, 0, rl.UNACKED, t_sched, t_sched + 500, -1, -1, -1, -1, -1)
    s = rl.kind_stats(acked[:2] + [lost] + acked[2:])
    assert (s.n, s.unacked) == (3, 1)
    assert s.values == [200_000, 300_000, 400_000]
    assert (s.p50, s.p99, s.max) == (300_000, 400_000, 400_000)
    assert s.parts["lag"] == (500, 500) and s.parts["delay"] == (1000, 1000)
    assert s.parts["service"] == (297_000, 397_000)
    assert s == replace(rl.kind_stats(acked), unacked=1)


def test_checks_take_a_dash_only_in_a_stopped_window(tmp_path):
    keys = " ".join(f"{c}=-" for c in rl.WINDOW_CHECKS[2:])
    stop = f"window p1-r1-c1-p16-w1 arm=off K1=ok K2=stop {keys} result=stop reason=K2: x\n"
    (tmp_path / "checks.txt").write_text(stop)
    assert rl.read_checks(tmp_path / "checks.txt").windows["p1-r1-c1-p16-w1"].values["K3"] == "-"
    (tmp_path / "checks.txt").write_text(stop.replace("result=stop", "result=void"))
    with pytest.raises(ValueError, match="not ok, void or stop"):
        rl.read_checks(tmp_path / "checks.txt")


def test_load_refuses_a_missing_field(tmp_path):
    run = small_run(tmp_path / "r")
    del run.tests[3]["of_target"]
    with pytest.raises(ValueError, match="of_target"):
        rl.load(run.write())
    run = small_run(tmp_path / "s")
    del run.runners[0]["sync_ns"]
    with pytest.raises(ValueError, match="sync_ns"):
        rl.load(run.write())


def test_load_refuses_a_duplicate_id(tmp_path):
    run = small_run(tmp_path / "r")
    run.senders.append(dict(run.senders[0]))
    with pytest.raises(ValueError, match="appears twice"):
        rl.load(run.write())
    run = small_run(tmp_path / "s")
    run.check_lines.append(run.check_lines[0])
    with pytest.raises(ValueError, match="appears twice"):
        rl.load(run.write())


def test_load_refuses_a_wrong_position(tmp_path):
    run = RunDir(tmp_path / "r")
    run.cell_round("main", 1, 1, 16, position=1)  # order.txt says 2
    with pytest.raises(ValueError, match="position 1, order.txt gives 2"):
        rl.load(run.write())


def test_load_refuses_a_wrong_arm(tmp_path):
    run = small_run(tmp_path / "r")
    run.runners[6]["arm"] = "on"
    with pytest.raises(ValueError, match="raw-runner.jsonl says arm on"):
        rl.load(run.write())


def test_load_refuses_a_sender_n_mismatch(tmp_path):
    run = small_run(tmp_path / "r")
    run.senders[4]["n"] += 1
    with pytest.raises(ValueError, match="the sender's n"):
        rl.load(run.write())


def test_load_refuses_stamps_that_disagree_with_the_sender(tmp_path):
    run = small_run(tmp_path / "r")
    run.senders[7]["dec_p99_ns"] += 1
    with pytest.raises(ValueError, match="decision p99"):
        rl.load(run.write())
    run = small_run(tmp_path / "s")
    run.senders[7]["counted_decisions"] += 1
    with pytest.raises(ValueError, match="stamps hold"):
        rl.load(run.write())


def test_load_refuses_a_negative_difference_the_sender_missed(tmp_path):
    run = small_run(tmp_path / "r")
    wid = run.tests[7]["window"]
    lines = run.stamps[wid].splitlines()
    f = lines[1].split(",")
    f[6] = str(int(f[5]) - 1)  # t_recv before t_send
    lines[1] = ",".join(f)
    run.stamps[wid] = "\n".join(lines) + "\n"
    with pytest.raises(ValueError, match="negative"):
        rl.load(run.write())


def test_load_refuses_a_cell_line_its_windows_do_not_give(tmp_path):
    run = small_run(tmp_path / "r")
    run.check_lines = [l.replace("cell main-r1-c1-p16 K12x=ok", "cell main-r1-c1-p16 K12x=void")
                       for l in run.check_lines]
    with pytest.raises(ValueError, match="K12x=void, recomputed ok"):
        rl.load(run.write())


def test_cross_window_k12_is_recomputed(tmp_path):
    run = RunDir(tmp_path / "r")
    run.cell_round("main", 1, 1, 16, on_kw={"lag_p99": 25_001})  # 20,001 above the offs
    loaded = rl.load(run.write())
    cr = loaded.cell_rounds["main-r1-c1-p16"]
    assert cr.line.k12x == "void" and not cr.complete
    run = RunDir(tmp_path / "s")
    run.cell_round("main", 1, 1, 16, on_kw={"lag_p99": 25_000})  # exactly 20,000: ok
    assert rl.load(run.write()).cell_rounds["main-r1-c1-p16"].complete


def test_cross_window_k12_takes_the_larger_off_window(tmp_path):
    def window(lag):
        return rl.Window("w", "main", 1, 1, 16, 1, False, {}, {"lag_p99_ns": lag}, {}, None)
    on = window(30_000)
    for a, b in ((5_000, 30_000), (30_000, 5_000)):
        # 25,000 above the smaller off window, 0 above the larger one: ok.
        assert rl.cross_window_k12(on, window(a), window(b)) == "ok"
    for a, b in ((5_000, 9_999), (9_999, 5_000)):
        # 20,001 above the larger off window: void.
        assert rl.cross_window_k12(on, window(a), window(b)) == "void"
    # Through load: the on window 25 us above the first off window, level with the
    # second; the cell line says ok.
    run = RunDir(tmp_path / "r")
    run.cell_round("main", 1, 1, 16)
    lags = {2: 30_000, 3: 30_000}  # order.txt: main 1 1 16 position 2 (the on window)
    for s in run.senders[-3:]:
        s["lag_p99_ns"] = lags.get(int(s["window"][-1]), s["lag_p99_ns"])
    cr = rl.load(run.write()).cell_rounds["main-r1-c1-p16"]
    assert cr.on.sender["lag_p99_ns"] == 30_000 and cr.line.k12x == "ok" and cr.complete


def test_the_gate_is_recomputed(tmp_path):
    run = RunDir(tmp_path / "r")
    run.cell_round("p1", 1, 1, 16, on=(200_000, 2_400_000))  # 2 d_1 = 4,000,000: pass
    loaded = rl.load(run.write())
    assert loaded.checks.gates[0].result == "pass"
    assert rl.gate_d1(loaded.cell_rounds["p1-r1-c1-p16"]) == 4_000_000
    run = RunDir(tmp_path / "s")
    run.cell_round("p1", 1, 1, 16, on=(200_000, 2_399_999))
    assert rl.load(run.write()).checks.gates[0].result == "fail"
    run = RunDir(tmp_path / "t")
    run.cell_round("p1", 1, 1, 16, on=(200_000, 2_400_000))
    run.check_lines[-1] = run.check_lines[-1].replace("d1_ns=4000000", "d1_ns=2000000")
    with pytest.raises(ValueError, match="d1_ns=2000000, recomputed 4000000"):
        rl.load(run.write())


def test_complete_rounds_with_reruns(tmp_path):
    run = RunDir(tmp_path / "r")
    run.cell_round("main", 1, 1, 16, void=(1,))                 # void, re-run complete
    run.cell_round("main", 1, 1, 16, rerun=True, on=(200_000, 500_000))
    run.cell_round("main", 2, 1, 16, void=(3,))                 # void, re-run void too
    run.cell_round("main", 2, 1, 16, rerun=True, void=(2,))
    run.cell_round("main", 3, 1, 16)                            # complete
    run.cell_round("main", 4, 1, 16, cell_line=False)           # no cell line: not complete
    loaded = rl.load(run.write())
    got = rl.complete_rounds(loaded, "main", 1, 16)
    assert [cr.id for cr in got] == ["main-r1-c1-p16-rerun", "main-r3-c1-p16"]
    assert got[0].on.dec.p99 == 500_000


def test_load_refuses_a_rerun_of_a_complete_cell_round(tmp_path):
    run = RunDir(tmp_path / "r")
    run.cell_round("main", 1, 1, 16)
    run.cell_round("main", 1, 1, 16, rerun=True)
    with pytest.raises(ValueError, match="main-r1-c1-p16-rerun: a re-run of a complete cell-round"):
        rl.load(run.write())
    run = RunDir(tmp_path / "s")  # the re-run void: no refusal, the original counts
    run.cell_round("main", 1, 1, 16)
    run.cell_round("main", 1, 1, 16, rerun=True, void=(1,))
    got = rl.complete_rounds(rl.load(run.write()), "main", 1, 16)
    assert [cr.id for cr in got] == ["main-r1-c1-p16"]


def test_smoke_positions(tmp_path):
    # SMOKE cells 1:4 then 2:8 in round 1 take the positions of the first and
    # second main lines of round 1 (2 and 2); P1 and the self-check as in the file.
    run = RunDir(tmp_path / "r", smoke=True)
    run.cell_round("selfcheck", 1, 1, 4, count_s=5)
    run.cell_round("p1", 1, 1, 16, count_s=5)
    run.cell_round("main", 1, 1, 4, position=2, count_s=5)
    run.cell_round("main", 1, 2, 8, position=2, count_s=5)
    loaded = rl.load(run.write())
    assert loaded.smoke and rl.main_cells(loaded) == [(1, 4), (2, 8)]
    # The other order of cells: 2:8 first takes position 2, 1:4 second ... also 2;
    # round 2's lines are 2, 3, 3, 3 so the second cell there must take 3.
    run = RunDir(tmp_path / "s", smoke=True)
    run.cell_round("main", 2, 2, 8, position=2, count_s=5)
    run.cell_round("main", 2, 1, 4, position=3, count_s=5)
    assert rl.load(run.write()).windows["main-r2-c1-p4-w3"].arm == "on"
    run = RunDir(tmp_path / "t", smoke=True)
    run.cell_round("main", 2, 2, 8, position=2, count_s=5)
    run.cell_round("main", 2, 1, 4, position=2, count_s=5)
    with pytest.raises(ValueError, match="order.txt gives 3"):
        rl.load(run.write())


def test_a_non_smoke_run_refuses_another_count(tmp_path):
    run = RunDir(tmp_path / "r")
    run.cell_round("main", 1, 1, 16, count_s=5)
    with pytest.raises(ValueError, match="count_s 5, expected 40"):
        rl.load(run.write())


def test_band_flags_are_counted_not_raised(tmp_path):
    run = small_run(tmp_path / "m3-x")
    run.runners[4]["band_a_ok"] = False
    run.runners[5]["band_b_ok"] = False
    run.runners[6]["band_b_ok"] = False
    text = rl.table(run.write()).read_text()
    assert "block A outside [7.0, 7.2] s: 1 of 6 windows; block B outside its band: 2 of 6" in text


# --- The whole table ----------------------------------------------------------------------

def test_a_full_run_with_an_effect_where_the_loop_does_not_keep_up(tmp_path):
    run = full_run(tmp_path / "results" / "scrape" / "m3-20865462", effect_cells=[(1, 32)],
                   of_target={(1, 32): 0.8, (2, 32): 0.95})
    out = rl.table(run.write())
    text = out.read_text()
    up = (out.parent / "upstream.md").read_text()
    loaded = rl.load(out.parent)
    a = rl.analyse(loaded)
    assert a.p1_pass and a.p1.median_d == 4_000_000
    assert a.primary[(1, 32)].status == rl.EFFECT
    assert a.primary[(1, 16)].status == rl.NO_EFFECT
    assert a.labels == {(1, 16): rl.KEEPS, (1, 32): rl.DOES_NOT, (2, 32): rl.PARTLY,
                        (2, 64): rl.KEEPS}
    assert a.outcomes == [("O1", (1, 32))]
    assert a.floors[(1, 16)] == 50_000
    # No local path; the header; the smoke label absent; the #3651 line beside a band.
    assert str(tmp_path) not in text and str(tmp_path) not in up
    assert "table results/scrape/m3-20865462`" in text
    assert "- kv critical free: the sample's usage 0.9655" in text
    assert "- machine: Intel(R) Xeon(R) CPU @ 2.60GHz, 4 CPUs online" in text
    assert "an indented line" not in text and "smoke" not in text.lower()
    assert "- 1 CPU, 32 pods: 0.1-1 ms: up to about 5 % of the 19 ms TTFT (median d_r 200.0 µs" in text
    assert f"  - {rl.LINE_3651}" in text
    assert "mostly service time" in text  # the service part carries the whole d_r
    assert "- 2 CPUs, 32 pods: partly (M2: keeps up); differs from M2's (keeps up)" in text
    assert "- 2 CPUs, 64 pods: keeps up (M2: does not keep up); differs" in text
    assert "- P1: **pass**" in text
    assert "first higher 0, last higher 0, ties 20 (dropped); two-sided sign test p = 1 " in text
    # Pooled over 5 on windows of 2,000 decisions: n 10,000.
    assert "| 1 CPU, 32 pods | on | 5 | 10000 | 0.600 | 0.600 |" in text
    assert "| 1 CPU, 32 pods | off | 10 | 20000 | 0.400 | 0.400 |" in text
    assert "n/a (a window under 20,000)" in text
    assert "selfcheck" not in text
    # upstream.md: preface and O1's sentence with the table's numbers.
    assert "## O1: effect where the loop does not keep up (1 CPU, 32 pods)" in up
    assert ("With the loop scraping 32 pods under a 1-CPU quota, routing decisions had p99 at "
            "least 0.600 ms against 0.400 ms with its scrapes failing") in up
    assert "each ext_proc message waited 0.080 ms at p99 against 0.080 ms (reported, not judged)" in up
    assert "AIBrix `20865462`, n2-standard-8, go1.22.6" in up
    assert "median: 1.000 ms with the loop on, 0.500 ms off" in up


def test_the_table_has_gc_beside_verdicts_noop_p999_and_the_spinner(tmp_path):
    run = full_run(tmp_path / "m3-20865462")
    for t in run.tests:
        if t["arm"] == "p1":
            t.update(spin_bursts=808, spin_ns=808 * 5_000_100, spin_late_max_ns=900_000)
    run.tests[0].update(harness_heap_bytes=12_000_000)
    run.runners[0].update(warmup_sync_ns=3_000_000)
    text = rl.table(run.write()).read_text()
    assert text.count("| GC cycles, on / off | GC pause upper bound (ms), on / off | "
                      "GC assist CPU (s), on / off |") == 2
    assert "| keeps up | 10 / 10 | 0.000 / 0.000 | 0.000 / 0.000 |" in text
    noop = text.split("## No-op messages")[1].split("##")[0]
    assert "p99.9 (ms), n >= 20,000 |" in noop
    spins = [ln for ln in text.splitlines() if ln.startswith("- spinner p1-r")]
    assert len(spins) == 5 and all(ln.endswith(
        ": 808 bursts (expected 808), 5.000 ms spun per burst, latest wake-up 0.900 ms after its "
        "start; 5 ms every 50 ms as specified: yes (recorded only)") for ln in spins)
    assert "of it the harness's, at least (MB)" in text and "warm-up sync (ms)" in text
    assert "RF_GO_ALLOCS" in text


def test_a_full_run_o2_o3_o4_and_o5(tmp_path):
    a = rl.analyse(rl.load(full_run(tmp_path / "a", effect_cells=[(2, 32)]).write()))
    assert a.outcomes == [("O2", (2, 32))]
    up = rl.render_upstream(rl.load(tmp_path / "a"), a)
    assert "where it keeps up (the loop-on windows reached 100.000 % to 100.000 % of the target)" in up

    run = full_run(tmp_path / "b", secondary_cells=[(1, 16)])
    a = rl.analyse(rl.load(run.write()))
    assert a.secondary[((1, 16), "p50")].status == rl.EFFECT
    assert a.outcomes == [("O4", None)]
    up = rl.render_upstream(rl.load(tmp_path / "b"), a)
    assert "1 CPU, 16 pods, decision p50: 0.300 ms with the loop on against 0.200 ms off" in up

    a = rl.analyse(rl.load(full_run(tmp_path / "c").write()))
    assert a.outcomes == [("O3", None)]
    up = rl.render_upstream(rl.load(tmp_path / "c"), a)
    assert "at most 0.000 ms higher in any round" in up

    # P1 under 2 ms: O5, with no preface.
    a = rl.analyse(rl.load(full_run(tmp_path / "d", effect_cells=[(1, 32)],
                                    p1_on=(200_000, 2_000_000)).write()))
    assert not a.p1_pass and a.outcomes == [("O5", None)]
    up = rl.render_upstream(rl.load(tmp_path / "d"), a)
    assert "## O5: nothing is posted" in up and "## Preface" not in up


def o3_run(path: Path, on_p99) -> RunDir:
    """As full_run with no effect cells, but each main cell's on-window p99 is
    on_p99(cell, round) in ns (off windows 0.4 ms)."""
    run = RunDir(path)
    run.cell_round("selfcheck", 1, 1, 4)
    for rnd in range(1, 6):
        run.cell_round("p1", rnd, 1, 16, on=(200_000, 4_400_000), n_dec=2000)
    for rnd in range(1, 6):
        for cell in rl.CELLS:
            run.cell_round("main", rnd, *cell, on=(200_000, on_p99(cell, rnd)), n_dec=2000)
    return run


def o3_draft(path: Path, on_p99) -> tuple[rl.Analysis, str]:
    a = rl.analyse(rl.load(o3_run(path, on_p99).write()))
    assert a.outcomes == [("O3", None)]
    return a, rl.render_upstream(rl.load(path), a)


def test_o3_marks_a_cell_short_only_of_the_ratio(tmp_path):
    # 1 CPU, 32 pods: 0.42 ms on against 0.4 ms off in every round, ratio 1.05.
    a, up = o3_draft(tmp_path / "a", lambda cell, rnd: 420_000 if cell == (1, 32) else 400_000)
    assert a.primary[(1, 32)].reasons == ["median q_r under 1.10"]
    assert all(a.primary[c].reasons != ["median q_r under 1.10"] for c in rl.CELLS if c != (1, 32))
    o3 = up.split("## O3: no effect resolved")[1]
    assert "at most 0.020 ms higher in any round" in o3
    assert o3.count("Check the wording before use") == 1
    assert ("Check the wording before use: in 1 CPU, 32 pods, on was above both off windows in "
            "every round and the median d_r above max aa_r; only the median ratio was under 1.10. "
            "The sentence above does not describe this cell; word it by hand.") in o3


def test_o3_marks_a_largest_difference_that_is_not_positive(tmp_path):
    # Every on window 0.38 ms against 0.4 ms off: every d_r is -0.02 ms.
    a, up = o3_draft(tmp_path / "a", lambda cell, rnd: 380_000)
    o3 = up.split("## O3: no effect resolved")[1]
    assert "at most -0.020 ms higher in any round" in o3
    assert o3.count("Check the wording before use") == 1
    assert ("Check the wording before use: the largest d_r over the judged cells is -0.020 ms, so "
            "\"at most -0.020 ms higher\" is not a positive difference.") in o3


def test_o3_text_is_plain_when_neither_note_applies(tmp_path):
    # 1 CPU, 16 pods: 0.42 ms on in rounds 1 and 2 only, so the largest d_r is
    # positive and no cell is short only of the ratio.
    a, up = o3_draft(tmp_path / "a",
                     lambda cell, rnd: 420_000 if cell == (1, 16) and rnd <= 2 else 400_000)
    assert all(a.primary[c].reasons != ["median q_r under 1.10"] for c in rl.CELLS)
    o3 = up.split("## O3: no effect resolved")[1]
    assert "Check the wording before use" not in o3
    assert "at most 0.020 ms higher in any round" in o3
    lines = [ln for ln in o3.strip().splitlines() if ln]
    assert lines[0].startswith("Within the hops M3 times, we found no difference in routing latency "
                               "beyond the noise between two loop-off windows: ")
    assert lines[0].endswith("(reported, not judged).")


def test_a_full_run_under_2000_decisions_is_not_judged(tmp_path):
    a = rl.analyse(rl.load(full_run(tmp_path / "a", n_dec=1998).write()))
    assert all(v.status == rl.NOT_JUDGED for v in a.primary.values())
    assert a.secondary[((1, 16), "p50")].status != rl.NOT_JUDGED
    assert a.outcomes == [("O5", None)]


def test_the_harness_floor_turns_negligible_into_not_resolvable(tmp_path):
    # One cell with a no-op p50 of 0.1 ms in the off windows of round 3.
    run2 = RunDir(tmp_path / "b")
    run2.cell_round("p1", 1, 1, 16, on=(200_000, 4_400_000), n_dec=2000)
    for rnd in range(1, 6):
        run2.cell_round("main", rnd, 1, 16, n_dec=2000,
                        off_kw={"noop": (100_000, 120_000)} if rnd == 3 else None)
    loaded = rl.load(run2.write())
    a = rl.analyse(loaded)
    assert a.floors[(1, 16)] == 100_000
    text = rl.render_table(loaded, a)
    assert "- 1 CPU, 16 pods: not resolvable (harness floor)" in text


def test_a_smoke_run_is_labelled_and_not_judged(tmp_path):
    run = RunDir(tmp_path / "m3-smoke", smoke=True)
    run.cell_round("selfcheck", 1, 1, 4, count_s=5)
    run.cell_round("p1", 1, 1, 16, count_s=5)
    run.cell_round("main", 1, 1, 4, position=2, count_s=5)
    out = rl.table(run.write())
    assert "**A smoke run: not a result.**" in out.read_text()
    up = (out.parent / "upstream.md").read_text()
    assert "**A smoke run: not a result.**" in up and "O5" in up


def test_main_usage():
    assert rl.main([]) == 2
    assert rl.main(["order", "--seed", "x"]) == 2
