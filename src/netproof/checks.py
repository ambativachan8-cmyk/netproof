"""Live checks: collect observations from the running twin, then evaluate them against intent.

Collection talks to FRR (JSON show commands, ping). Evaluation is pure: it takes the recorded
observation and the intent and returns CheckResults, so it can be unit-tested against
captured router output and replayed from an evidence file.
"""

from __future__ import annotations

import ipaddress
import json
import time
from collections.abc import Callable
from typing import Any

from .lab import ContainerLab, LabError
from .model import CheckResult, Intent

MAX_HOPS = 10


# ---------------------------------------------------------------------------------------
# FRR JSON helpers (tolerant of small format differences between FRR releases)
# ---------------------------------------------------------------------------------------
def _bgp_peers(summary: dict[str, Any]) -> dict[str, Any]:
    if "peers" in summary:
        return summary["peers"]
    return summary.get("ipv4Unicast", {}).get("peers", {})


def _route_paths(entry: Any) -> list[dict[str, Any]]:
    if isinstance(entry, list):
        return entry
    if isinstance(entry, dict):
        return entry.get("paths", [entry])
    return []


def _as_path(path: dict[str, Any]) -> str:
    if isinstance(path.get("path"), str):
        return path["path"]
    aspath = path.get("aspath")
    if isinstance(aspath, dict):
        return str(aspath.get("string", ""))
    return ""


def received_prefixes(routes_json: dict[str, Any]) -> dict[str, str]:
    """prefix -> AS path for routes an observer accepted from a neighbor."""
    out: dict[str, str] = {}
    for prefix, entry in (routes_json.get("routes") or {}).items():
        paths = [p for p in _route_paths(entry) if p.get("valid", True)]
        if paths:
            out[prefix] = _as_path(paths[0])
    return out


def _full_neighbors(ospf_json: dict[str, Any]) -> int:
    count = 0
    for entries in (ospf_json.get("neighbors") or {}).values():
        for nbr in entries if isinstance(entries, list) else [entries]:
            state = str(nbr.get("nbrState") or nbr.get("converged") or nbr.get("state") or "")
            if state.startswith("Full"):
                count += 1
    return count


IPV4_UNICAST = "ipv4 unicast"


def _ecmp_specs(intent: Intent) -> list[dict[str, Any]]:
    return list((intent.get("resilience") or {}).get("ecmp", []) or [])


def _selected_nexthops(route_json: dict[str, Any]) -> set[str]:
    """Distinct next-hop addresses of the selected route that are installed in the FIB and
    active. A route learned from two route reflectors lists the same next hop twice; that is
    one path, not two. FRR omits "active" on a next hop whose interface lost carrier while
    it may still show "fib" (run 47512545394), so a missing flag means inactive."""
    hops: set[str] = set()
    for entries in route_json.values():
        for route in _route_paths(entries):
            if route.get("selected"):
                hops |= {str(nh.get("ip") or nh.get("interfaceName"))
                         for nh in route.get("nexthops", [])
                         if nh.get("fib") and nh.get("active") is True}
    return hops


def _remote_vteps(vni_json: dict[str, Any]) -> set[str]:
    """Remote VTEPs in a VNI's flood list, from `show evpn vni <vni> json` (FRR 10.7 lists
    objects {"ip": ..., "flood": "HER"}; the summary form lists plain strings)."""
    out: set[str] = set()
    for v in vni_json.get("remoteVteps", []) or []:
        ip = v.get("ip") if isinstance(v, dict) else v
        if ip:
            out.add(str(ip))
    return out


def _vrf_prefixes(vrf_json: dict[str, Any]) -> set[str]:
    """Every prefix in a VRF: the routing table (what forwards) and the BGP table (what was
    imported, installed or not). A leak counts in either."""
    rib = vrf_json.get("rib") or {}
    bgp = (vrf_json.get("bgp") or {}).get("routes") or {}
    return {p for p in [*rib, *bgp] if "/" in p}


def _foreign(prefixes: set[str], own: list[str], others: list[str]) -> list[str]:
    """Prefixes that overlap another tenant's space, or fall outside the tenant's own."""
    own_nets = [ipaddress.ip_network(n) for n in own]
    other_nets = [ipaddress.ip_network(n) for n in others]
    bad = []
    for p in sorted(prefixes):
        try:
            net = ipaddress.ip_network(p, strict=False)
        except ValueError:
            bad.append(p)
            continue
        if any(net.overlaps(o) for o in other_nets) or not any(
                net.subnet_of(o) for o in own_nets if o.version == net.version):
            bad.append(p)
    return bad


def address_owners(interfaces: dict[str, dict[str, Any]]) -> dict[str, str]:
    """IP address -> device, from 'show interface json' of every router."""
    owners: dict[str, str] = {}
    for device, ifaces in interfaces.items():
        for iface in ifaces.values():
            for addr in iface.get("ipAddresses", []) or []:
                ip = str(addr.get("address", "")).split("/")[0]
                if ip:
                    owners[ip] = device
    return owners


def walk_paths(start: str, dst: str, lookup: Callable[[str, str], dict[str, Any]],
               owners: dict[str, str]) -> list[dict[str, Any]]:
    """Follow the selected FIB route hop by hop. Returns every path (ECMP branches included).

    Each path is {"hops": [devices], "outcome": delivered|no-route|blackhole|loop|...}.
    """
    paths: list[dict[str, Any]] = []

    def step(device: str, hops: list[str]) -> None:
        hops = [*hops, device]
        if hops.count(device) > 1:
            paths.append({"hops": hops, "outcome": "loop"})
            return
        if len(hops) > MAX_HOPS:
            paths.append({"hops": hops, "outcome": "too-many-hops"})
            return
        routes = lookup(device, dst)
        selected = [r for entries in routes.values() for r in _route_paths(entries)
                    if r.get("selected")]
        if not selected:
            paths.append({"hops": hops, "outcome": "no-route"})
            return
        route = selected[0]
        # a next hop without "active": true is not used (fail closed, see _selected_nexthops)
        nexthops = [nh for nh in route.get("nexthops", []) if nh.get("active") is True]
        if route.get("protocol") in ("connected", "local") or any(
                nh.get("directlyConnected") for nh in nexthops):
            paths.append({"hops": hops, "outcome": "delivered", "via": route.get("prefix")})
            return
        if any(nh.get("blackhole") or nh.get("unreachable") for nh in nexthops) or not nexthops:
            paths.append({"hops": hops, "outcome": "blackhole", "via": route.get("prefix")})
            return
        for nh in nexthops:
            owner = owners.get(str(nh.get("ip", "")))
            if owner is None:
                paths.append({"hops": hops, "outcome": f"unknown-nexthop:{nh.get('ip')}"})
            else:
                step(owner, hops)

    step(start, [])
    return paths


# ---------------------------------------------------------------------------------------
# Collection (live)
# ---------------------------------------------------------------------------------------
def collect_control_plane(lab: ContainerLab, intent: Intent) -> dict[str, Any]:
    """Everything needed for control-plane checks, recorded verbatim for the evidence file."""
    bgp = intent.get("bgp", {}) or {}
    obs: dict[str, Any] = {"bgp_summary": {}, "bgp_received": {}, "ospf_neighbors": {},
                           "interfaces": {}, "route_lookups": {}}
    for s in bgp.get("sessions", []):
        dev, afi = s["device"], s.get("afi", IPV4_UNICAST)
        if afi == IPV4_UNICAST:
            if dev not in obs["bgp_summary"]:
                obs["bgp_summary"][dev] = lab.vtysh_json(dev, "show bgp ipv4 unicast summary")
        else:
            key = f"{dev}|{afi}"
            summaries = obs.setdefault("bgp_summary_af", {})
            if key not in summaries:
                summaries[key] = lab.vtysh_json(dev, f"show bgp {afi} summary")
    for exp in bgp.get("exports", []):
        obs["bgp_received"].setdefault(exp["observer"], {})[exp["peer"]] = lab.vtysh_json(
            exp["observer"], f"show bgp ipv4 unicast neighbors {exp['peer']} routes")
    for adj in (intent.get("ospf", {}) or {}).get("adjacencies", []):
        dev = adj["device"]
        obs["ospf_neighbors"][dev] = lab.vtysh_json(dev, "show ip ospf neighbor")
    for node in lab.nodes:
        if lab.is_router(node):
            obs["interfaces"][node] = lab.vtysh_json(node, "show interface")
    owners = address_owners(obs["interfaces"])

    def live_lookup(device: str, dst: str) -> dict[str, Any]:
        key = f"{device}|{dst}"
        if key not in obs["route_lookups"]:
            obs["route_lookups"][key] = lab.vtysh_json(device, f"show ip route {dst}")
        return obs["route_lookups"][key]

    for p in intent.get("paths", []) or []:
        walk_paths(p["from"], p["to"], live_lookup, owners)
    for e in _ecmp_specs(intent):
        live_lookup(e["device"], e["to"])
    for v in (intent.get("evpn") or {}).get("vnis", []):
        obs.setdefault("evpn_vnis", {})[f"{v['device']}|{v['vni']}"] = lab.vtysh_json(
            v["device"], f"show evpn vni {int(v['vni'])}")
    tenants = intent.get("tenants") or {}
    for dev in tenants.get("devices", []):
        for vrf in sorted(tenants.get("vrfs", {})):
            obs.setdefault("vrf_routes", {})[f"{dev}|{vrf}"] = {
                "rib": lab.vtysh_json(dev, f"show ip route vrf {vrf}"),
                "bgp": lab.vtysh_json(dev, f"show bgp vrf {vrf} ipv4 unicast"),
            }
    return obs


def collect_pings(lab: ContainerLab, intent: Intent) -> dict[str, Any]:
    pings: dict[str, Any] = {}
    for r in [*(intent.get("reachability", []) or []), *(intent.get("isolation", []) or [])]:
        rc, out = lab.exec(r["from"], ["ping", "-c", "3", "-W", "2", r["to"]], timeout=20)
        pings[r["name"]] = {"rc": rc, "output": out[-600:]}
    return pings


def signature(obs: dict[str, Any], intent: Intent) -> str:
    """A normalized digest of control-plane state, used to detect convergence."""
    summaries = {**obs["bgp_summary"], **obs.get("bgp_summary_af", {})}
    sessions = {f"{d}|{peer}": info.get("state")
                for d, summary in summaries.items()
                for peer, info in _bgp_peers(summary).items()}
    received = {f"{o}|{peer}": sorted(received_prefixes(j).items())
                for o, peers in obs["bgp_received"].items() for peer, j in peers.items()}
    ospf = {d: _full_neighbors(j) for d, j in obs["ospf_neighbors"].items()}
    paths = {p["name"]: _evaluate_walk(obs, p) for p in intent.get("paths", []) or []}
    ecmp = {e["name"]: sorted(_selected_nexthops(obs["route_lookups"].get(
        f"{e['device']}|{e['to']}", {}))) for e in _ecmp_specs(intent)}
    vteps = {k: sorted(_remote_vteps(j)) for k, j in obs.get("evpn_vnis", {}).items()}
    vrfs = {k: sorted(_vrf_prefixes(j)) for k, j in obs.get("vrf_routes", {}).items()}
    return json.dumps([sessions, received, ospf, paths, ecmp, vteps, vrfs], sort_keys=True,
                      default=str)


# Longest timer the twin will wait out. A change that sets longer timers can't be verified
# here (it could hide a failure for hours) and is INCONCLUSIVE.
MAX_DETECTION_WINDOW = 120.0

# Timers that decide how long a consequence of a change can stay invisible, by the names
# FRR 10.7 uses in its JSON output, with the divisor that turns each into seconds.
# - failure detection: a neighbor whose hellos or keepalives are now dropped stays up until
#   the OSPF dead interval or the BGP hold time expires (D18);
# - convergence delay: a route change waits for the OSPF SPF throttle (initial delay, and
#   up to the maximum hold time under churn) and, towards a BGP peer, for the minimum
#   route advertisement interval (MRAI, RFC 4271 9.2.1.1). A change can set these itself,
#   so they are read after it is applied (D23).
_TIMERS: list[tuple[str, str, set[str], int]] = [   # (command, label, JSON keys, divisor)
    ("show ip ospf interface", "ospf-dead-interval", {"timerDeadSecs"}, 1),
    ("show ip ospf", "ospf-spf-delay", {"spfScheduleDelayMsecs"}, 1000),
    ("show ip ospf", "ospf-spf-min-holdtime", {"holdtimeMinMsecs"}, 1000),
    ("show ip ospf", "ospf-spf-max-holdtime", {"holdtimeMaxMsecs"}, 1000),
    ("show ip ospf", "ospf-lsa-min-interval", {"lsaMinIntervalMsecs"}, 1000),
    ("show ip ospf", "ospf-lsa-min-arrival", {"lsaMinArrivalMsecs"}, 1000),
    ("show bgp neighbors", "bgp-hold-time",
     {"bgpTimerHoldTimeMsecs", "bgpTimerConfiguredHoldTimeMsecs"}, 1000),
    ("show bgp neighbors", "bgp-mrai", {"minBtwnAdvertisementRunsTimerMsecs"}, 1000),
]
# BGP conditional advertisement (advertise-map) is re-evaluated by a scanner, every 60 s by
# default. It counts only where configured; otherwise every verification would wait 60 s.
_CONDITIONAL_ADV = ("bgp-conditional-advertisement",
                    {"bgpTimerConfiguredConditionalAdvertisementsSec"}, 1)


def _numbers(obj: Any, keys: set[str]) -> list[float]:
    """Every numeric value stored under one of `keys`, anywhere in nested JSON."""
    found: list[float] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and isinstance(v, int | float) and not isinstance(v, bool):
                found.append(float(v))
            else:
                found.extend(_numbers(v, keys))
    elif isinstance(obj, list):
        for v in obj:
            found.extend(_numbers(v, keys))
    return found


def detection_window(lab: ContainerLab, intent: Intent) -> tuple[float, dict[str, Any]]:
    """Longest failure-detection or convergence-delay timer configured now (after the
    change), read live from every router the change may touch or the intent observes.

    Returns (seconds, the readings per device). Observing for less than this would miss
    failures and route changes that the timers hold back: one-sided OSPF authentication
    (dead interval), an SPF delay that holds a path shift, an MRAI that holds a leak.
    A timer that must exist but can't be read raises LabError (fail closed)."""
    ospf_devices = {a["device"] for a in (intent.get("ospf") or {}).get("adjacencies", [])}
    bgp_devices = {s["device"] for s in (intent.get("bgp") or {}).get("sessions", [])}
    readings: dict[str, Any] = {}
    for device in sorted(ospf_devices | bgp_devices | set(intent.managed_devices)):
        outputs: dict[str, Any] = {}
        for command, label, keys, divisor in _TIMERS:
            if command not in outputs:
                outputs[command] = lab.vtysh_json(device, command)
            values = _numbers(outputs[command], keys)
            if values:
                readings.setdefault(device, {})[label] = max(values) / divisor
            elif device in (ospf_devices if "ospf" in command else bgp_devices):
                raise LabError(f"could not read {label} from '{command}' on {device}, so "
                               "the observation window is unknown")
        if " advertise-map " in lab.running_config(device):
            label, keys, divisor = _CONDITIONAL_ADV
            values = _numbers(outputs["show bgp neighbors"], keys)
            if not values:
                raise LabError(f"could not read {label} on {device}, so the observation "
                               "window is unknown")
            readings.setdefault(device, {})[label] = max(values) / divisor
    if not readings:
        raise LabError("no failure-detection or convergence timers could be read")
    window = max(v for timers in readings.values() for v in timers.values())
    return window, readings


def wait_for_convergence(
    lab: ContainerLab, intent: Intent, *, min_settle: float = 8, interval: float = 3,
    stable_rounds: int = 3, timeout: float = 150,
    until: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    """Poll until the control-plane signature is unchanged for `stable_rounds` polls.

    Returns the final observation, or None on timeout (the caller fails closed).
    `until` adds a condition that must also hold (used to wait for a healthy baseline).
    """
    time.sleep(min_settle)
    deadline = time.monotonic() + timeout
    last, same = None, 0
    while time.monotonic() < deadline:
        try:
            obs = collect_control_plane(lab, intent)
        except LabError:
            obs = None
        if obs is not None:
            sig = signature(obs, intent)
            same = same + 1 if sig == last else 1
            last = sig
            if same >= stable_rounds and (until is None or until(obs)):
                return obs
        time.sleep(interval)
    return None


# ---------------------------------------------------------------------------------------
# Evaluation (pure)
# ---------------------------------------------------------------------------------------
def _evaluate_walk(obs: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    owners = address_owners(obs["interfaces"])

    def replay(device: str, dst: str) -> dict[str, Any]:
        key = f"{device}|{dst}"
        if key not in obs["route_lookups"]:
            raise KeyError(key)
        return obs["route_lookups"][key]

    return walk_paths(spec["from"], spec["to"], replay, owners)


def evaluate_control_plane(intent: Intent, obs: dict[str, Any]) -> list[CheckResult]:
    results: list[CheckResult] = []
    bgp = intent.get("bgp", {}) or {}

    for s in bgp.get("sessions", []):
        afi = s.get("afi", IPV4_UNICAST)
        summary = (obs["bgp_summary"].get(s["device"], {}) if afi == IPV4_UNICAST else
                   obs.get("bgp_summary_af", {}).get(f"{s['device']}|{afi}", {}))
        peer = _bgp_peers(summary).get(s["peer"])
        state = peer.get("state") if peer else "absent"
        results.append(CheckResult(
            "bgp-session", s["name"], "pass" if state == "Established" else "fail",
            expected="Established", observed=state))

    for e in bgp.get("exports", []):
        got = received_prefixes(obs["bgp_received"].get(e["observer"], {}).get(e["peer"], {}))
        want = set(e["prefixes"])
        extra = sorted(set(got) - want)
        missing = sorted(want - set(got))
        problems = []
        if extra:
            problems.append(f"leak: {e['observer']} receives prefixes outside intent")
        if missing:
            problems.append(f"outage: {e['observer']} no longer receives required prefixes")
        results.append(CheckResult(
            "bgp-export", f"exports-to-{e['observer']}", "fail" if problems else "pass",
            expected=sorted(want), observed=sorted(got), detail="; ".join(problems),
            witness={"unexpected": {p: got[p] for p in extra}, "missing": missing}
            if problems else None))

    for a in (intent.get("ospf", {}) or {}).get("adjacencies", []):
        n = _full_neighbors(obs["ospf_neighbors"].get(a["device"], {}))
        results.append(CheckResult(
            "ospf", f"ospf-full-{a['device']}", "pass" if n == a["full_neighbors"] else "fail",
            expected=a["full_neighbors"], observed=n))

    for p in intent.get("paths", []) or []:
        try:
            walked = _evaluate_walk(obs, p)
        except KeyError as exc:
            results.append(CheckResult("path", p["name"], "error",
                                       detail=f"route lookup {exc} was not recorded"))
            continue
        ok = (len(walked) == 1 and walked[0]["outcome"] == "delivered"
              and walked[0]["hops"] == p["expect"])
        results.append(CheckResult(
            "path", p["name"], "pass" if ok else "fail", expected=p["expect"],
            observed=walked,
            detail="" if ok else "forwarding path differs from intent (or ECMP/unreachable)"))
    results.extend(_evaluate_fabric(intent, obs))
    return results


def _evaluate_fabric(intent: Intent, obs: dict[str, Any]) -> list[CheckResult]:
    """EVPN flood lists, ECMP to remote VTEPs and tenant isolation (intent sections evpn,
    resilience and tenants; absent in the edge twin's intent)."""
    results: list[CheckResult] = []
    owners = address_owners(obs.get("interfaces", {}))
    for v in (intent.get("evpn") or {}).get("vnis", []):
        key = f"{v['device']}|{v['vni']}"
        name = f"vni-{v['vni']}-{v['device']}"
        if key not in obs.get("evpn_vnis", {}):
            results.append(CheckResult("evpn", name, "error", detail=f"{key} was not recorded"))
            continue
        got = _remote_vteps(obs["evpn_vnis"][key])
        missing = sorted(set(v["remote_vteps"]) - got)
        results.append(CheckResult(
            "evpn", name, "fail" if missing else "pass", expected=sorted(v["remote_vteps"]),
            observed=sorted(got),
            detail=f"VNI {v['vni']} on {v['device']} has no flood-list entry for "
                   f"{', '.join(missing)}: broadcast and ARP for the subnet can't reach it"
            if missing else "", witness={"missing": missing} if missing else None))

    for e in _ecmp_specs(intent):
        key = f"{e['device']}|{e['to']}"
        if key not in obs["route_lookups"]:
            results.append(CheckResult("resilience", e["name"], "error",
                                       detail=f"route lookup {key} was not recorded"))
            continue
        hops = sorted(_selected_nexthops(obs["route_lookups"][key]))
        ok = len(hops) >= int(e["min_paths"])
        results.append(CheckResult(
            "resilience", e["name"], "pass" if ok else "fail",
            expected=f">= {e['min_paths']} equal-cost paths",
            observed={h: owners.get(h, "?") for h in hops},
            detail="" if ok else f"{e['device']} reaches {e['to']} over {len(hops)} path(s): "
                                 "one failure away from losing it"))

    tenants = intent.get("tenants") or {}
    spaces: dict[str, list[str]] = tenants.get("vrfs", {}) or {}
    for dev in tenants.get("devices", []):
        for vrf in sorted(spaces):
            key = f"{dev}|{vrf}"
            name = f"tenant-{vrf}-{dev}"
            if key not in obs.get("vrf_routes", {}):
                results.append(CheckResult("isolation", name, "error",
                                           detail=f"{key} was not recorded"))
                continue
            others = [n for other, nets in spaces.items() if other != vrf for n in nets]
            prefixes = _vrf_prefixes(obs["vrf_routes"][key])
            leaked = _foreign(prefixes, spaces[vrf], others)
            results.append(CheckResult(
                "isolation", name, "fail" if leaked else "pass",
                expected=f"only routes inside {spaces[vrf]}", observed=sorted(prefixes),
                detail=f"VRF {vrf} on {dev} holds routes outside its tenant space"
                if leaked else "", witness={"foreign": leaked} if leaked else None))
    return results


def evaluate_pings(intent: Intent, pings: dict[str, Any]) -> list[CheckResult]:
    results = []
    for r in intent.get("reachability", []) or []:
        p = pings.get(r["name"])
        if p is None:
            results.append(CheckResult("reachability", r["name"], "error", detail="not run"))
            continue
        last = p["output"].strip().splitlines()[-2:] if p["output"].strip() else []
        results.append(CheckResult(
            "reachability", r["name"], "pass" if p["rc"] == 0 else "fail",
            expected=f"{r['from']} reaches {r['to']}", observed=" | ".join(last)))
    # A ping that must fail proves isolation only if its source host demonstrably works:
    # a dead host or a broken lab "isolates" everything (fail closed).
    alive = {r["from"] for r in intent.get("reachability", []) or []
             if (pings.get(r["name"]) or {}).get("rc") == 0}
    for r in intent.get("isolation", []) or []:
        p = pings.get(r["name"])
        if p is None:
            results.append(CheckResult("isolation", r["name"], "error", detail="not run"))
            continue
        last = p["output"].strip().splitlines()[-2:] if p["output"].strip() else []
        if p["rc"] == 0:
            status, detail = "fail", f"{r['from']} reached {r['to']} across tenants"
        elif r["from"] not in alive:
            status, detail = "error", (f"{r['from']} has no working reachability check, so "
                                       "a failed ping proves nothing")
        else:
            status, detail = "pass", ""
        results.append(CheckResult(
            "isolation", r["name"], status, expected=f"{r['from']} does not reach {r['to']}",
            observed=" | ".join(last), detail=detail))
    return results


def baseline_healthy(intent: Intent, obs: dict[str, Any]) -> bool:
    return all(r.status == "pass" for r in evaluate_control_plane(intent, obs))
