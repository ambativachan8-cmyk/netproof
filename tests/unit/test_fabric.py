"""Fabric twin checks (EVPN flood lists, ECMP to VTEPs, tenant isolation) and its policy rules.

SYNTHETIC: hand-written observations shaped like FRR 10.7.1 output recorded by the
fabric-smoke run 47510447013. Real router output is replayed from committed evidence by
test_replay_evidence.py.
"""

import copy
from pathlib import Path

import pytest

from netproof.checks import evaluate_control_plane, evaluate_pings, signature
from netproof.model import load_change, load_intent, parse_change
from netproof.policy import check_policy

ROOT = Path(__file__).resolve().parents[2]
FABRIC = load_intent(ROOT / "intent" / "fabric.yaml")
FULL = [{"nbrState": "Full/-"}]


def _route(prefix, *hops):
    return {prefix: [{"prefix": prefix, "protocol": "ospf", "selected": True, "nexthops": [
        {"ip": h, "fib": True, "active": True} for h in hops]}]}


def _vrf(*prefixes):
    return {"rib": {p: [{"selected": True}] for p in prefixes},
            "bgp": {"routes": {p: [{"valid": True}] for p in prefixes}}}


def fabric_obs():
    peers = {"10.255.1.1": {"state": "Established"}, "10.255.1.2": {"state": "Established"}}
    return {
        "bgp_summary": {}, "bgp_received": {},
        "bgp_summary_af": {"leaf1|l2vpn evpn": {"peers": copy.deepcopy(peers)},
                           "leaf2|l2vpn evpn": {"peers": copy.deepcopy(peers)}},
        "ospf_neighbors": {d: {"neighbors": {"a": FULL, "b": FULL}}
                           for d in ("leaf1", "leaf2", "spine1", "spine2")},
        "interfaces": {
            "spine1": {"eth1": {"ipAddresses": [{"address": "10.1.1.0/31"}]},
                       "eth2": {"ipAddresses": [{"address": "10.1.1.2/31"}]}},
            "spine2": {"eth1": {"ipAddresses": [{"address": "10.1.2.0/31"}]},
                       "eth2": {"ipAddresses": [{"address": "10.1.2.2/31"}]}}},
        "route_lookups": {
            "leaf1|10.255.1.12": _route("10.255.1.12/32", "10.1.1.0", "10.1.2.0"),
            "leaf2|10.255.1.11": _route("10.255.1.11/32", "10.1.1.2", "10.1.2.2")},
        "evpn_vnis": {"leaf1|10": {"remoteVteps": [{"ip": "10.255.1.12", "flood": "HER"}]},
                      "leaf2|10": {"remoteVteps": [{"ip": "10.255.1.11", "flood": "HER"}]}},
        "vrf_routes": {
            "leaf1|RED": _vrf("10.10.10.0/24", "10.10.10.1/32"),
            "leaf1|BLUE": _vrf("10.20.20.0/24", "10.20.20.1/32", "10.20.21.0/24"),
            "leaf2|RED": _vrf("10.10.10.0/24", "10.10.10.1/32"),
            "leaf2|BLUE": _vrf("10.20.21.0/24", "10.20.21.1/32", "10.20.20.0/24")},
    }


def _status(results):
    return {(r.gate, r.name): r.status for r in results}


def _failed(results):
    return {(r.gate, r.name) for r in results if r.status == "fail"}


def test_healthy_fabric_passes_every_check():
    results = evaluate_control_plane(FABRIC, fabric_obs())
    assert results and all(r.status == "pass" for r in results), _failed(results)
    gates = {r.gate for r in results}
    assert {"bgp-session", "ospf", "evpn", "resilience", "isolation"} <= gates


def test_one_path_to_the_vtep_is_a_resilience_failure():
    obs = fabric_obs()
    obs["route_lookups"]["leaf1|10.255.1.12"] = _route("10.255.1.12/32", "10.1.2.0")
    results = evaluate_control_plane(FABRIC, obs)
    assert _failed(results) == {("resilience", "leaf1-to-leaf2-vtep")}
    r = next(r for r in results if r.name == "leaf1-to-leaf2-vtep")
    assert r.observed == {"10.1.2.0": "spine2"}


def test_a_next_hop_listed_twice_is_one_path():
    """A route learned from both route reflectors lists the same next hop twice."""
    obs = fabric_obs()
    obs["route_lookups"]["leaf1|10.255.1.12"] = _route("10.255.1.12/32", "10.1.2.0", "10.1.2.0")
    assert ("resilience", "leaf1-to-leaf2-vtep") in _failed(
        evaluate_control_plane(FABRIC, obs))


def test_missing_remote_vtep_is_an_evpn_failure():
    obs = fabric_obs()
    obs["evpn_vnis"]["leaf1|10"] = {"remoteVteps": []}
    results = evaluate_control_plane(FABRIC, obs)
    assert _failed(results) == {("evpn", "vni-10-leaf1")}


def test_foreign_tenant_route_in_a_vrf_is_a_leak():
    obs = fabric_obs()
    obs["vrf_routes"]["leaf1|RED"]["bgp"]["routes"]["10.20.21.0/24"] = [{"valid": True}]
    results = evaluate_control_plane(FABRIC, obs)
    assert _failed(results) == {("isolation", "tenant-RED-leaf1")}
    leak = next(r for r in results if r.name == "tenant-RED-leaf1")
    assert leak.witness == {"foreign": ["10.20.21.0/24"]}


def test_route_outside_every_tenant_space_is_also_foreign():
    obs = fabric_obs()
    obs["vrf_routes"]["leaf2|BLUE"]["rib"]["0.0.0.0/0"] = [{"selected": True}]
    assert _failed(evaluate_control_plane(FABRIC, obs)) == {("isolation", "tenant-BLUE-leaf2")}


def test_unrecorded_fabric_state_is_an_error_not_a_pass():
    obs = fabric_obs()
    del obs["vrf_routes"]["leaf2|RED"]
    del obs["evpn_vnis"]["leaf2|10"]
    status = _status(evaluate_control_plane(FABRIC, obs))
    assert status[("isolation", "tenant-RED-leaf2")] == "error"
    assert status[("evpn", "vni-10-leaf2")] == "error"


def test_evpn_session_is_read_from_its_address_family():
    obs = fabric_obs()
    obs["bgp_summary_af"]["leaf2|l2vpn evpn"]["peers"]["10.255.1.1"]["state"] = "Active"
    assert _failed(evaluate_control_plane(FABRIC, obs)) == {
        ("bgp-session", "leaf2-spine1-evpn")}


def test_signature_sees_fabric_state():
    a, b = fabric_obs(), fabric_obs()
    b["route_lookups"]["leaf1|10.255.1.12"] = _route("10.255.1.12/32", "10.1.2.0")
    assert signature(a, FABRIC) != signature(b, FABRIC)


OK = {"rc": 0, "output": "3 packets transmitted, 3 packets received"}
LOST = {"rc": 1, "output": "3 packets transmitted, 0 packets received"}


def _pings(**overrides):
    pings = {"red1-to-red2": OK, "blue2-to-blue1": OK, "red1-not-to-blue1": LOST,
             "red1-not-to-blue2": LOST, "blue2-not-to-red2": LOST}
    return {**pings, **overrides}


def test_isolation_pings_pass_when_tenants_cannot_reach_each_other():
    results = evaluate_pings(FABRIC, _pings())
    assert all(r.status == "pass" for r in results)
    assert {r.gate for r in results} == {"reachability", "isolation"}


def test_an_answer_across_tenants_is_a_failure():
    results = evaluate_pings(FABRIC, _pings(**{"red1-not-to-blue2": OK}))
    assert _failed(results) == {("isolation", "red1-not-to-blue2")}


def test_a_dead_source_host_proves_no_isolation():
    """Fail closed: if red1 can't reach its own tenant, its failed cross-tenant pings
    say nothing about isolation."""
    status = _status(evaluate_pings(FABRIC, _pings(**{"red1-to-red2": LOST})))
    assert status[("reachability", "red1-to-red2")] == "fail"
    assert status[("isolation", "red1-not-to-blue1")] == "error"
    assert status[("isolation", "blue2-not-to-red2")] == "pass"


def test_fabric_scenarios_policy():
    for path in sorted((ROOT / "changes" / "fabric").glob("f*.yaml")):
        change = load_change(path)
        failed = _failed(check_policy(change, FABRIC))
        if change.id == "f06-remap-tenant-l3vni":
            assert failed == {("policy", "allowed-statements")}
        else:
            assert failed == set(), (change.id, failed)


def _gate(devices, intent=FABRIC):
    return {r.name for r in check_policy(parse_change({"id": "t", "devices": devices}), intent)
            if r.status == "fail"}


@pytest.mark.parametrize("snippet", [
    "router bgp 65000 vrf GREEN\n",                                   # not a tenant VRF
    "router bgp 65000 vrf\n",
    "router bgp 65000 view x\n",
    "vrf BLUE\n vni 1000\n",                                           # tenant definition
    "router bgp 65000\n address-family l2vpn evpn\n  vni 10\n   bgp route-map delay-timer 9\n",
    "router bgp 65000\n address-family l2vpn evpn\n  hostname x\n",
    "router bgp 65000\n address-family l2vpn evpn\n  ip prefix-list X seq 5 permit any\n",
    "interface br10\n ip address 10.10.10.2/24\n",                     # tenant gateway
])
def test_fabric_gate_refuses(snippet):
    assert "allowed-statements" in _gate({"leaf1": snippet})


@pytest.mark.parametrize("snippet", [
    "router bgp 65000\n address-family l2vpn evpn\n  vni 10\n   route-target import 65000:10\n"
    "  exit-vni\n  advertise-all-vni\n exit-address-family\n",
    "router bgp 65000 vrf BLUE\n address-family l2vpn evpn\n  route-target export 65000:2000\n",
    "router bgp 65000\n no address-family l2vpn evpn\n",
])
def test_fabric_gate_allows(snippet):
    assert _gate({"leaf1": snippet}) == set()


def test_edge_intent_has_no_tenant_vrfs(intent):
    assert "allowed-statements" in _gate({"border": "router bgp 65001 vrf RED\n"}, intent)


def test_a_next_hop_without_the_active_flag_is_not_a_path():
    """Regression for a false pass seen live (run 47512545394, spine1 isolated): FRR kept
    leaf1's eth1 next hop with "fib": true but without "active", and the ECMP check counted
    it. The next-hop entry below has the shape recorded in that run."""
    obs = fabric_obs()
    route = obs["route_lookups"]["leaf1|10.255.1.12"]["10.255.1.12/32"][0]
    route["nexthops"] = [{"ip": "10.1.1.0", "interfaceName": "eth1", "fib": True},
                         {"ip": "10.1.2.0", "interfaceName": "eth2", "fib": True,
                          "active": True}]
    result = next(r for r in evaluate_control_plane(FABRIC, obs)
                  if r.name == "leaf1-to-leaf2-vtep")
    assert result.status == "fail" and result.observed == {"10.1.2.0": "spine2"}


def test_path_walk_ignores_inactive_next_hops():
    from netproof.checks import walk_paths

    routes = {"r1": {"10.9.9.9/32": [{"selected": True, "protocol": "ospf", "nexthops": [
        {"ip": "10.0.0.2", "fib": True}]}]}}
    paths = walk_paths("r1", "10.9.9.9", lambda dev, dst: routes[dev], {"10.0.0.2": "r2"})
    assert paths == [{"hops": ["r1"], "outcome": "blackhole", "via": None}]
