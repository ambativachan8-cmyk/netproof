"""Test doubles. SYNTHETIC: hand-written FRR-shaped JSON, not router output.

Real router output from CI runs is replayed from the committed evidence files by
tests/unit/test_replay_evidence.py. These fakes exist to exercise control flow cheaply.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

_IFACES = {
    "r1": {"lo": "10.255.0.1/32", "eth1": "10.0.1.0/31", "eth2": "10.0.3.0/31",
           "eth3": "203.0.113.1/26"},
    "r2": {"lo": "10.255.0.2/32", "eth1": "10.0.2.0/31", "eth2": "10.0.3.1/31",
           "eth3": "203.0.113.65/26"},
    "border": {"lo": "10.255.0.3/32", "eth1": "10.0.1.1/31", "eth2": "10.0.2.1/31",
               "eth3": "100.64.1.0/31", "eth4": "100.64.2.0/31"},
    "isp-a": {"lo": "198.51.100.1/32", "eth1": "100.64.1.1/31"},
    "isp-b": {"lo": "192.0.2.1/32", "eth1": "100.64.2.1/31"},
}


def _via(prefix: str, proto: str, ip: str) -> dict[str, Any]:
    return {prefix: [{"prefix": prefix, "protocol": proto, "selected": True,
                      "nexthops": [{"ip": ip, "active": True, "fib": True}]}]}


def _conn(prefix: str) -> dict[str, Any]:
    return {prefix: [{"prefix": prefix, "protocol": "connected", "selected": True,
                      "nexthops": [{"directlyConnected": True, "active": True}]}]}


def baseline_state() -> dict[str, Any]:
    full = [{"nbrState": "Full/-"}]
    ours = {"valid": True, "path": "65001"}
    return {
        "interfaces": {d: {i: {"ipAddresses": [{"address": a}]} for i, a in ifs.items()}
                       for d, ifs in _IFACES.items()},
        "bgp_summary": {"border": {"ipv4Unicast": {"peers": {
            "100.64.1.1": {"state": "Established"}, "100.64.2.1": {"state": "Established"}}}}},
        "bgp_received": {
            ("isp-a", "100.64.1.0"): {"routes": {"203.0.113.0/24": [dict(ours)]}},
            ("isp-b", "100.64.2.0"): {"routes": {"203.0.113.0/24": [dict(ours)]}},
        },
        "ospf": {"r1": {"neighbors": {"10.255.0.3": full, "10.255.0.2": full}},
                 "r2": {"neighbors": {"10.255.0.3": full, "10.255.0.1": full}},
                 "border": {"neighbors": {"10.255.0.1": full, "10.255.0.2": full}}},
        "routes": {
            ("r1", "198.51.100.1"): _via("0.0.0.0/0", "ospf", "10.0.1.1"),
            ("r2", "198.51.100.1"): _via("0.0.0.0/0", "ospf", "10.0.2.1"),
            ("border", "198.51.100.1"): _via("198.51.100.0/24", "bgp", "100.64.1.1"),
            ("isp-a", "198.51.100.1"): _conn("198.51.100.1/32"),
            ("r1", "203.0.113.70"): _via("203.0.113.64/26", "ospf", "10.0.3.1"),
            ("r2", "203.0.113.70"): _conn("203.0.113.64/26"),
        },
        "ping_ok": True,
    }


def variant(name: str) -> dict[str, Any]:
    s = baseline_state()
    if name == "leak":
        s["bgp_received"][("isp-a", "100.64.1.0")]["routes"]["192.0.2.0/24"] = [
            {"valid": True, "path": "65001 65020"}]
    elif name == "path-shift":
        s["routes"][("r1", "198.51.100.1")] = _via("0.0.0.0/0", "ospf", "10.0.3.1")
    elif name == "withdrawn":
        s["bgp_received"][("isp-a", "100.64.1.0")] = {"routes": {}}
    elif name == "no-default":
        s["routes"][("r1", "198.51.100.1")] = {}
        s["ping_ok"] = False
    elif name != "baseline":
        raise ValueError(name)
    return s


def _boot_configs() -> dict[str, str]:
    """The repo's router configs stand in for what `show running-config` returns."""
    return {n: (ROOT / "lab" / "configs" / n / "frr.conf").read_text(encoding="utf-8")
            for n in ("r1", "r2", "border", "isp-a", "isp-b")}


class FakeLab:
    """Implements the ContainerLab surface used by verify(). State flips on frr_apply."""

    def __init__(self, after: str = "baseline", *, baseline: str = "baseline",
                 dryrun_ok: bool = True):
        self.topology = ROOT / "lab" / "netproof.clab.yml"
        self.nodes = {n: "quay.io/frrouting/frr:10.7.1" for n in _IFACES} | {
            "h1": "alpine:3.20", "h2": "alpine:3.20"}
        self._baseline = baseline
        self.state = variant(baseline)
        self._after = after
        self._dryrun_ok = dryrun_ok
        self.calls: list[str] = []
        self.name = "netproof-fake"
        self.configs = _boot_configs()
        # seconds: FRR default OSPF dead interval, lab BGP hold time, FRR default SPF
        # throttle (initial delay, maximum hold time), lab MRAI towards the providers
        # (LSA timers and the conditional-advertisement scan: FRR defaults)
        self.timers = {"dead": 40, "hold": 9, "spf": 0, "spf_min": 0.05, "spf_max": 5,
                       "lsa_interval": 5, "lsa_arrival": 1, "mrai": 0, "cond_adv": 60}
        self.timers_after_apply: dict[str, int] | None = None

    def images(self) -> dict[str, str]:
        return dict(self.nodes)

    def fingerprint(self) -> dict:
        # the real twin definition files from the repo (no Docker needed to hash them)
        from netproof.lab import ContainerLab
        return ContainerLab(self.topology).fingerprint()

    def is_router(self, node: str) -> bool:
        return "frr" in self.nodes[node]

    def deploy(self) -> None:
        self.calls.append("deploy")
        self.state = variant(self._baseline)
        self.configs = _boot_configs()

    def running_config(self, node: str) -> str:
        from netproof.lab import normalize_running_config
        return normalize_running_config(self.configs[node])

    def destroy(self) -> None:
        self.calls.append("destroy")

    def frr_dryrun(self, node: str, config: str) -> tuple[bool, str]:
        self.calls.append(f"dryrun:{node}")
        return self._dryrun_ok, "" if self._dryrun_ok else "% Unknown command: bogus"

    def frr_apply(self, node: str, config: str) -> str:
        self.calls.append(f"apply:{node}")
        self.state = variant(self._after)
        self.configs[node] += config
        if self.timers_after_apply is not None:
            self.timers = self.timers_after_apply
        return ""

    def exec(self, node: str, argv: list[str], timeout: int = 30) -> tuple[int, str]:
        if argv[0] == "ping":
            ok = self.state["ping_ok"]
            return (0, "3 packets transmitted, 3 packets received") if ok else (
                1, "3 packets transmitted, 0 packets received")
        return 0, ""

    def vtysh(self, node: str, command: str) -> str:
        return ""

    def vtysh_json(self, node: str, command: str) -> Any:
        s = self.state
        if command == "show interface":
            return copy.deepcopy(s["interfaces"][node])
        if command == "show bgp ipv4 unicast summary":
            return copy.deepcopy(s["bgp_summary"][node])
        if command.startswith("show bgp ipv4 unicast neighbors"):
            peer = command.split()[5]
            return copy.deepcopy(s["bgp_received"][(node, peer)])
        if command == "show ip ospf interface":
            if "dead" not in self.timers:
                return {}
            return {"interfaces": {"eth1": {"timerDeadSecs": self.timers["dead"]},
                                   "eth2": {"timerDeadSecs": 40}}}
        if command == "show ip ospf":
            names = {"spf": "spfScheduleDelayMsecs", "spf_min": "holdtimeMinMsecs",
                     "spf_max": "holdtimeMaxMsecs", "lsa_interval": "lsaMinIntervalMsecs",
                     "lsa_arrival": "lsaMinArrivalMsecs"}
            return {names[k]: v * 1000 for k, v in self.timers.items() if k in names}
        if command == "show bgp neighbors":
            if node != "border":
                return {}                                    # no BGP on r1 and r2
            names = {"hold": "bgpTimerHoldTimeMsecs", "mrai": "minBtwnAdvertisementRunsTimerMsecs"}
            peer = {names[k]: v * 1000 for k, v in self.timers.items() if k in names}
            if "cond_adv" in self.timers:
                peer["bgpTimerConfiguredConditionalAdvertisementsSec"] = self.timers["cond_adv"]
            return {"100.64.1.1": peer}
        if command == "show ip ospf neighbor":
            return copy.deepcopy(s["ospf"][node])
        if command.startswith("show ip route "):
            return copy.deepcopy(s["routes"].get((node, command.split()[3]), {}))
        raise AssertionError(f"unexpected command {command!r}")
