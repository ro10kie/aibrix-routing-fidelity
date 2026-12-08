"""Blackouts of the gateway's connections to an engine (docs/design.md, section 5.13).

Rules go into the victim engine pod's network namespace on the kind node and
match only the gateway pod's IP, so the harness's subscriber, which reaches the
engine through a port-forward from 127.0.0.1, is not touched.

- reset: INPUT ... -s <gateway> --dport <port> -j REJECT --reject-with tcp-reset.
  The gateway's next packet to the port is answered with a reset, and its
  reconnections are refused while the rule stays.
- halfopen: OUTPUT ... -d <gateway> --sport 5557 -j REJECT --reject-with tcp-reset.
  The publisher's next send to the gateway is reset inside the engine's own
  namespace; no packet reaches the gateway.

The gateway's side of the connection is read with ss in the gateway pod's
namespace: the engine's side can keep a dead connection while it retransmits.
"""

from __future__ import annotations

import signal
import subprocess
from contextlib import contextmanager
from datetime import datetime, timezone

NODE = "aibrix-rf-control-plane"
PUB_PORT, REPLAY_PORT = 5557, 5558


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def reset_rule(gateway_ip: str, port: int) -> list[str]:
    return ["INPUT", "-p", "tcp", "-s", gateway_ip, "--dport", str(port), "-j", "REJECT",
            "--reject-with", "tcp-reset"]


def halfopen_rule(gateway_ip: str) -> list[str]:
    return ["OUTPUT", "-p", "tcp", "-d", gateway_ip, "--sport", str(PUB_PORT), "-j", "REJECT",
            "--reject-with", "tcp-reset"]


def rules_for(kind: str, gateway_ip: str) -> list[list[str]]:
    """The rules of each scenario of section 5.13 (the 5558 rule of blackout-noreplay included)."""
    if kind in ("blackout-idle", "blackout-reveal"):
        return [reset_rule(gateway_ip, PUB_PORT)]
    if kind == "blackout-noreplay":
        return [reset_rule(gateway_ip, PUB_PORT), reset_rule(gateway_ip, REPLAY_PORT)]
    if kind == "halfopen":
        return [halfopen_rule(gateway_ip)]
    raise ValueError(f"no blackout for {kind}")


def listed_rules(iptables_s: str) -> list[str]:
    """The rules of `iptables -S`, without the chain policies and chain declarations."""
    return [l.strip() for l in iptables_s.splitlines() if l.startswith("-A ")]


def rule_listed(rule: list[str], listed: list[str], gateway_ip: str) -> bool:
    """Whether `iptables -S` shows the rule. iptables prints the source or
    destination as a /32 and adds the tcp match module."""
    chain = rule[0]
    port_flag = "--dport" if "--dport" in rule else "--sport"
    port = rule[rule.index(port_flag) + 1]
    addr_flag = "-s" if "-s" in rule else "-d"
    for line in listed:
        parts = line.split()
        if (parts[1] == chain and f"{addr_flag} {gateway_ip}/32" in line and f"{port_flag} {port}" in line
                and "-j REJECT" in line and "tcp-reset" in line):
            return True
    return False


def _split(addr: str) -> tuple[str, str]:
    """host and port of an ss address. The gateway's sockets are IPv6 with
    IPv4-mapped addresses ([::ffff:10.244.0.106]:5557), so the prefix is dropped."""
    host, _, port = addr.rpartition(":")
    host = host.strip("[]")
    return host.removeprefix("::ffff:"), port


def connections(ss_tn: str, peer_ip: str, peer_port: int | None = None, local_port: int | None = None) -> list[dict]:
    """TCP connections from `ss -tan` whose peer is peer_ip (and peer_port, if
    given) and whose local port is local_port (if given), with their state and
    both addresses."""
    out = []
    for line in ss_tn.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue
        state, local, peer = parts[0], parts[3], parts[4]
        host, port = _split(peer)
        if host != peer_ip or (peer_port is not None and port != str(peer_port)):
            continue
        if local_port is not None and _split(local)[1] != str(local_port):
            continue
        out.append({"state": state, "local": local, "peer": peer})
    return out


def node_sh(node: str, script: str) -> str:
    out = subprocess.run(["docker", "exec", node, "sh", "-c", script], capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(f"on {node}: {script!r} failed ({out.returncode}): {out.stderr.strip() or out.stdout.strip()}")
    return out.stdout


class Netns:
    """A pod's network namespace on the kind node, entered through its sandbox's PID."""

    def __init__(self, pod: str, namespace: str, node: str = NODE):
        self.node, self.pod, self.namespace = node, pod, namespace
        sandbox = node_sh(node, f"crictl pods --name '^{pod}$' --namespace '^{namespace}$' --state ready -q").split()
        if len(sandbox) != 1:
            raise RuntimeError(f"{namespace}/{pod}: expected one ready sandbox, found {sandbox}")
        self.pid = int(node_sh(node, f"crictl inspectp -o go-template --template '{{{{.info.pid}}}}' {sandbox[0]}"))

    def run(self, *cmd: str) -> str:
        return node_sh(self.node, f"nsenter -n -t {self.pid} " + " ".join(cmd))

    def rules(self) -> list[str]:
        return listed_rules(self.run("iptables", "-S"))

    def add(self, rule: list[str]) -> None:
        self.run("iptables", "-I", *rule)

    def delete(self, rule: list[str]) -> None:
        self.run("iptables", "-D", *rule)

    def connections(self, peer_ip: str, peer_port: int | None = None, local_port: int | None = None) -> list[dict]:
        return connections(self.run("ss", "-tan"), peer_ip, peer_port, local_port)


@contextmanager
def rules_in(netns: Netns, rules: list[list[str]], log: list[dict]):
    """Add the rules, and delete every one of them on the way out, whatever
    happens. Each step goes into `log` with its time and the listed rules."""
    added: list[list[str]] = []
    try:
        for rule in rules:
            # Recorded before the insert: an insert that times out may still
            # have taken effect, and the cleanup must then delete it.
            added.append(rule)
            netns.add(rule)
            log.append({"utc": _now(), "step": "add", "rule": rule, "listed": netns.rules()})
        yield added
    finally:  # a rule lifted early (delete_rule) is no longer in `added`
        for rule in added:
            try:
                netns.delete(rule)
                log.append({"utc": _now(), "step": "delete", "rule": rule, "listed": netns.rules()})
            except Exception as e:  # recorded; the run is then invalid
                log.append({"utc": _now(), "step": "delete failed", "rule": rule, "error": f"{type(e).__name__}: {e}"})


def delete_rule(netns: Netns, rule: list[str], log: list[dict], added: list[list[str]]) -> None:
    """Delete one rule before the others (the lift of 5557 while 5558 stays)."""
    netns.delete(rule)
    added.remove(rule)
    log.append({"utc": _now(), "step": "delete", "rule": rule, "listed": netns.rules()})


def exit_on_sigterm() -> None:
    """Turn SIGTERM into SystemExit, so that a terminated run still leaves
    through its `finally` blocks and deletes its rules."""
    def stop(signum, frame):
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, stop)
