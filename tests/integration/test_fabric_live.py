"""Fabric twin (EVPN-VXLAN spine-leaf, two tenants) on real FRR.

Run on Linux with Docker + containerlab: NETPROOF_LAB=containerlab pytest -m lab

Scenario scoring reuses evidence already produced in this checkout for the identical change,
intent and NetProof version (CI's `netproof verify` step for the fabric), and verifies live
otherwise. The failover test is the evidence behind the resilience claim: it fails a spine
and observes that both tenants keep working while the ECMP check reports the lost path.
"""

import json
import os
from pathlib import Path

import pytest
import yaml

from netproof import __version__
from netproof.checks import (
    baseline_healthy,
    collect_pings,
    evaluate_control_plane,
    evaluate_pings,
    wait_for_convergence,
)
from netproof.lab import ContainerLab
from netproof.model import load_change, load_intent
from netproof.verify import verify

pytestmark = pytest.mark.lab
ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "changes" / "fabric"
EXPECTED = yaml.safe_load((SCENARIOS / "expected.yaml").read_text())
TOPOLOGY = ROOT / "lab" / "fabric" / "fabric.clab.yml"
INTENT = load_intent(ROOT / "intent" / "fabric.yaml")
EVIDENCE = Path(os.environ.get("NETPROOF_EVIDENCE_DIR", ROOT / "evidence"))
# check name -> source host, for the ping checks
INTENT_SPECS = {k: {e["name"]: e["from"] for e in INTENT.get(k, [])}
                for k in ("reachability", "isolation")}


def _run(change_id):
    change = load_change(SCENARIOS / f"{change_id}.yaml")
    for path in sorted(EVIDENCE.glob(f"{change.id}-{change.sha256[:12]}-*.json"), reverse=True):
        report = json.loads(path.read_text(encoding="utf-8"))
        if (report["change"]["sha256"] == change.sha256 and report["intent_sha256"] ==
                INTENT.sha256 and report["netproof_version"] == __version__):
            return report
    return verify(change, INTENT, ContainerLab(TOPOLOGY), evidence_dir=EVIDENCE)


def _by_status(report, status):
    return {(r["gate"], r["name"]) for r in report["results"] if r["status"] == status}


@pytest.fixture(scope="module")
def reports():
    return {}


def _get(reports, change_id):
    if change_id not in reports:
        reports[change_id] = _run(change_id)
    return reports[change_id]


@pytest.mark.parametrize("change_id", sorted(EXPECTED))
def test_fabric_scenario_verdict(change_id, reports):
    report = _get(reports, change_id)
    assert report["verdict"] == EXPECTED[change_id], report["summary"]
    # An isolation check is an error, never a pass, when its source host can't reach its own
    # peer (a dead host isolates everything). That is the only error allowed.
    unreachable = {INTENT_SPECS["reachability"][n] for g, n in _by_status(report, "fail")
                   if g == "reachability"}
    allowed = {("isolation", n) for n, src in INTENT_SPECS["isolation"].items()
               if src in unreachable}
    assert _by_status(report, "error") <= allowed, report["summary"]


def test_safe_change_observed_every_fabric_check(reports):
    r = _get(reports, "f02-uplink-cost-both-uplinks")
    assert r["stages_completed"] == ["policy", "baseline", "syntax", "apply", "observe"]
    gates = {res["gate"] for res in r["results"]}
    assert {"bgp-session", "ospf", "evpn", "resilience", "isolation", "reachability"} <= gates


def test_drained_uplink_loses_resilience_with_pings_green(reports):
    r = _get(reports, "f03-uplink-cost-one-uplink")
    assert _by_status(r, "fail") == {("resilience", "leaf1-to-leaf2-vtep")}
    assert {n for g, n in _by_status(r, "pass") if g == "reachability"} == {
        "red1-to-red2", "blue2-to-blue1"}


def test_unadvertised_vnis_split_the_stretched_subnet(reports):
    r = _get(reports, "f04-stop-advertising-vnis")
    assert ("evpn", "vni-10-leaf1") in _by_status(r, "fail")


def test_route_target_leak_is_caught_in_the_routing_table(reports):
    r = _get(reports, "f05-tenant-route-target-leak")
    assert ("isolation", "tenant-RED-leaf1") in _by_status(r, "fail")
    leak = next(x for x in r["results"] if x["name"] == "tenant-RED-leaf1")
    assert any(p.startswith("10.20.") for p in leak["witness"]["foreign"])


def test_tenant_remap_never_reaches_the_lab(reports):
    r = _get(reports, "f06-remap-tenant-l3vni")
    assert r["stages_completed"] == ["policy"]


def test_spine_failure_keeps_both_tenants_up():
    """Resilience observed, not assumed: isolate spine1 completely, then check that both
    tenants still work and stay apart, and that the ECMP check reports the lost path."""
    lab = ContainerLab(TOPOLOGY)
    lab.deploy()
    steps = {}
    try:
        before = wait_for_convergence(lab, INTENT, until=lambda o: baseline_healthy(INTENT, o),
                                      timeout=180)
        assert before is not None, "fabric baseline did not become healthy"
        steps["before"] = [r.to_dict() for r in evaluate_pings(INTENT, collect_pings(lab, INTENT))]
        assert all(r["status"] == "pass" for r in steps["before"])

        for iface in ("eth1", "eth2"):
            rc, out = lab.exec("spine1", ["ip", "link", "set", iface, "down"])
            assert rc == 0, out
        # the leaves see their spine1 links lose carrier; iBGP to spine1 drops after the
        # 9 s hold time
        after = wait_for_convergence(lab, INTENT, min_settle=15)
        assert after is not None, "fabric did not settle after the spine failure"
        results = evaluate_control_plane(INTENT, after)
        control = {(r.gate, r.name): r.status for r in results}
        pings = evaluate_pings(INTENT, collect_pings(lab, INTENT))
        steps["after_control_plane"] = [r.to_dict() for r in results]
        steps["after_pings"] = [r.to_dict() for r in pings]
        # raw state behind the resilience checks, so a surprise can be explained
        steps["after_route_lookups"] = {k: v for k, v in after["route_lookups"].items()
                                        if k.startswith("leaf")}
        for leaf in ("leaf1", "leaf2"):
            steps[f"{leaf}_links"] = lab.exec(leaf, ["ip", "-br", "link"])[1]
            steps[f"{leaf}_ospf_neighbors"] = lab.exec(
                leaf, ["vtysh", "-c", "show ip ospf neighbor"])[1]
    finally:
        lab.destroy()
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        (EVIDENCE / "fabric-spine-failure.json").write_text(json.dumps(steps, indent=2),
                                                            encoding="utf-8")

    assert all(r.status == "pass" for r in pings), [r.to_dict() for r in pings]
    assert control[("resilience", "leaf1-to-leaf2-vtep")] == "fail"
    assert control[("resilience", "leaf2-to-leaf1-vtep")] == "fail"
    assert control[("bgp-session", "leaf1-spine1-evpn")] == "fail"
    assert control[("bgp-session", "leaf1-spine2-evpn")] == "pass"
    assert control[("isolation", "tenant-RED-leaf1")] == "pass"
    assert control[("evpn", "vni-10-leaf1")] == "pass"
