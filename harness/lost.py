"""The lost-event scenarios of docs/design.md, section 5.13: blackout-idle,
blackout-reveal, blackout-noreplay and halfopen.

The engines must run cluster/vllm-evict and the gateway
cluster/aibrix-kvsync-blend-v5, as for harness/evict.py:
    kubectl apply -k cluster/vllm-evict
    kubectl apply -k cluster/aibrix-kvsync-blend-v5 --server-side --force-conflicts
A run then:
  1. recreates both engine pods and starts the subscriber, as evict does;
  2. warms K prefixes through the gateway; the victim holds the most;
  3. adds the scenario's rules in the victim's network namespace
     (harness/blackout.py) and sends the fill straight to the victim;
  4. lifts the rule on 5557 and waits, at most 30 s, for the gateway to connect
     again (halfopen: waits 30 s and records what it sees);
  5. blackout-idle: waits; the others: sends one new prompt straight to the
     victim (the reveal) and waits; then probes each prefix once through the gateway;
  6. removes every rule left, and writes the run file with the result and
     validity rows (harness/lostcheck.py).

Usage:
    uv run python -m harness.lost blackout-idle --seed 0 --out runs/lost
    uv run python -m harness.lost table runs/lost/*.jsonl
"""

from __future__ import annotations

import json
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from harness import blackout, evict, evictcheck, lostcheck
from harness.blackout import PUB_PORT, Netns, delete_rule, rules_for, rules_in
from harness.replay import REPO

GATEWAY_NAMESPACE = "aibrix-system"


class Runner(evict.Runner):
    def gateway_ip(self, run: dict) -> str:
        pod = run["gateway_config"]["pod"]
        return self.kube.run("get", "pod", pod, "-o", "jsonpath={.status.podIP}", namespace=GATEWAY_NAMESPACE).strip()

    def wait_connection(self, gw_ns: Netns, victim_ip: str, want_open: bool, timeout_s: float) -> tuple[list, float | None]:
        """Poll the gateway's side for an open connection to the victim's 5557.
        Returns the last reading and the seconds until it was open (None if never
        within the timeout). With want_open False it waits the whole timeout."""
        t0 = time.monotonic()
        conns, opened = [], None
        while time.monotonic() - t0 < timeout_s:
            conns = gw_ns.connections(victim_ip, PUB_PORT)
            if opened is None and any(c["state"] == "ESTAB" for c in conns):
                opened = round(time.monotonic() - t0, 2)
                if want_open:
                    break
            time.sleep(0.5)
        return conns, opened

    def scenario(self, run: dict) -> list[dict]:
        a = self.args
        with ExitStack() as stack:
            gw, eng, subs = self.open_ports(stack)
            p = self.prepare_prompts(run, eng, extra_fills=1)
            reveal = p["fill"][a.max_fills]  # built and tokenized with the rest, never part of the fill
            victim, victim_prefixes = self.warm_phase(run, subs, gw, p)
            victim_ip = next(e["ip"] for e in run["engines"] if e["name"] == victim)
            gateway_ip = self.gateway_ip(run)
            eng_ns = Netns(victim, "default")
            gw_ns = Netns(run["gateway_config"]["pod"], GATEWAY_NAMESPACE)
            rules = rules_for(a.kind, gateway_ip)
            bl: dict = {"gateway_ip": gateway_ip, "victim_ip": victim_ip, "rules": rules, "log": [], "conn": {},
                        "rules_before": eng_ns.rules()}
            run["blackout"] = bl
            def both_sides() -> dict:
                """The gateway's connections to the victim's 5557, from each end.
                The checks read the gateway's side: the engine keeps a dead
                connection while it retransmits. The engine's side shows the
                half-open state, in which its end is gone."""
                return {"gateway": gw_ns.connections(victim_ip, PUB_PORT),
                        "engine": eng_ns.connections(gateway_ip, local_port=PUB_PORT)}

            bl["conn"]["before"] = gw_ns.connections(victim_ip, PUB_PORT)
            bl["sides"] = {"before": both_sides()}
            subs.settle(self.last_reply, a.quiet_s)
            bl["seq_at_add"] = subs.by_pod[victim].last_seq()
            print(f"\n-- blackout ({a.kind}) of {victim} for {gateway_ip} --", flush=True)
            # The stack closes in reverse order: the rules still in place are
            # deleted first (after the probes), then the namespace is listed
            # again, then the port-forwards and the subscriber close.
            stack.callback(lambda: bl.__setitem__("rules_after", eng_ns.rules()))
            added = stack.enter_context(rules_in(eng_ns, rules, bl["log"]))
            self.fill_phase(run, subs, eng, p, victim, victim_prefixes)
            subs.settle(self.last_reply, a.quiet_s)
            bl["seq_at_lift"] = subs.by_pod[victim].last_seq()
            bl["conn"]["during"] = gw_ns.connections(victim_ip, PUB_PORT)
            bl["sides"]["during"] = both_sides()
            delete_rule(eng_ns, rules[0], bl["log"], added)
            conns, opened = self.wait_connection(gw_ns, victim_ip, want_open=a.kind in lostcheck.RESET_KINDS,
                                                 timeout_s=a.reconnect_timeout_s)
            bl["conn"]["after"], bl["reconnect_s"] = conns, opened
            bl["sides"]["after"] = both_sides()
            print(f"-- lifted 5557: gateway connection {lostcheck.connection_states(conns)} "
                  f"(open after {opened} s) --", flush=True)
            if a.kind != "blackout-idle":
                self.send(subs, eng[victim], reveal, p["tokens"][reveal.session_id], "reveal", "engine",
                          served_by=victim)
                subs.settle(self.last_reply, a.quiet_s)
                bl["seq_after_reveal"] = subs.by_pod[victim].last_seq()
            print(f"-- waiting {a.after_lift_s} s --", flush=True)
            time.sleep(a.after_lift_s)
            self.probe_phase(run, subs, gw, p)
            return subs.rows()

    def checks(self, run: dict, sub_rows: list[dict], lines: list[str], end: dict) -> tuple[dict, list[str]]:
        result = lostcheck.result(run, self.records, sub_rows, lines, self.block_size, self.pods)
        invalid = evictcheck.validity(run, self.records, sub_rows, lines, end, self.block_size, self.pods,
                                      loss_pods=(run["victim"],))
        return result, invalid + lostcheck.blackout_problems(run, sub_rows, lines)


def table(paths: list[Path]) -> str:
    return lostcheck.table([(p.name, [json.loads(l) for l in p.read_text().splitlines() if l.strip()])
                            for p in paths])


def main(argv: list[str] | None = None) -> int:
    ap = evict.parser(kinds=lostcheck.KINDS, description=__doc__.split("\n\n")[0], out=REPO / "runs" / "lost")
    ap.add_argument("--reconnect-timeout-s", type=float, default=30.0,
                    help="after the lift, how long to wait for the gateway's connection to 5557")
    ap.add_argument("--after-lift-s", type=float, default=10.0,
                    help="seconds with no request after the lift (blackout-idle) or after the reveal (the others)")
    args = ap.parse_args(argv)
    if args.kind == "table":
        print(table(args.files))
        return 0
    blackout.exit_on_sigterm()
    return Runner(args).run()


if __name__ == "__main__":
    sys.exit(main())
