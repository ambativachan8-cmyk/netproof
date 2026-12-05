"""Live twin tests: each example change is verified against real FRR routers in containerlab.

Run on Linux with Docker + containerlab: NETPROOF_LAB=containerlab pytest -m lab

Scoring reuses evidence already produced in this checkout for the identical change and
NetProof version (CI's `netproof verify` step), and verifies live otherwise.
"""

import json
import os
from pathlib import Path

import pytest
import yaml

from netproof import __version__
from netproof.lab import ContainerLab
from netproof.model import load_change, load_intent
from netproof.verify import verify

pytestmark = pytest.mark.lab
ROOT = Path(__file__).resolve().parents[2]
EXPECTED = yaml.safe_load((ROOT / "changes" / "expected.yaml").read_text())
EVIDENCE = Path(os.environ.get("NETPROOF_EVIDENCE_DIR", ROOT / "evidence"))


def _run(change_id):
    change = load_change(ROOT / "changes" / f"{change_id}.yaml")
    intent = load_intent(ROOT / "intent" / "intent.yaml")
    for path in sorted(EVIDENCE.glob(f"{change.id}-{change.sha256[:12]}-*.json"), reverse=True):
        report = json.loads(path.read_text(encoding="utf-8"))
        if (report["change"]["sha256"] == change.sha256 and report["intent_sha256"] ==
                intent.sha256 and report["netproof_version"] == __version__):
            return report
    lab = ContainerLab(ROOT / "lab" / "netproof.clab.yml")
    return verify(change, intent, lab, evidence_dir=EVIDENCE)


def _by_status(report, status):
    return {(r["gate"], r["name"]) for r in report["results"] if r["status"] == status}


@pytest.fixture(scope="module")
def reports():
    return {}


@pytest.mark.parametrize("change_id", sorted(EXPECTED))
def test_scenario_verdict(change_id, reports):
    report = _run(change_id)
    reports[change_id] = report
    assert report["verdict"] == EXPECTED[change_id], report["summary"]
    if EXPECTED[change_id] == "INCONCLUSIVE":
        # Expected only where the verifier can't observe long enough: it must say so,
        # and must not have reported anything else as broken.
        errors = _by_status(report, "error")
        assert errors == {("lab", "failure-detection-window")}, report["summary"]
    else:
        assert not _by_status(report, "error"), report["summary"]


def test_good_change_observed_everything(reports):
    r = reports.get("01-inbound-bogon-filter") or _run("01-inbound-bogon-filter")
    assert r["stages_completed"] == ["policy", "baseline", "syntax", "apply", "observe"]
    gates = {res["gate"] for res in r["results"]}
    assert {"bgp-session", "bgp-export", "ospf", "path", "reachability", "syntax"} <= gates


def test_leak_is_observed_at_the_isp(reports):
    r = reports.get("02-transit-route-leak") or _run("02-transit-route-leak")
    assert ("bgp-export", "exports-to-isp-a") in _by_status(r, "fail")
    export = next(x for x in r["results"] if x["name"] == "exports-to-isp-a")
    assert "192.0.2.0/24" in export["witness"]["unexpected"]   # isp-b's prefix, via us


def test_path_shift_keeps_every_ping_green(reports):
    r = reports.get("03-ospf-cost-path-shift") or _run("03-ospf-cost-path-shift")
    assert _by_status(r, "fail") == {("path", "h1-internet-uses-direct-uplink")}
    assert {n for g, n in _by_status(r, "pass") if g == "reachability"} == {
        "h1-to-h2", "h1-to-isp-a-internet", "h2-to-isp-b-internet"}


def test_removed_policy_withdraws_aggregate(reports):
    r = reports.get("04-remove-export-policy") or _run("04-remove-export-policy")
    export = next(x for x in r["results"] if x["name"] == "exports-to-isp-a")
    assert export["status"] == "fail" and export["witness"]["missing"] == ["203.0.113.0/24"]


def test_implicit_deny_breaks_internet_reachability(reports):
    r = reports.get("05-inbound-filter-implicit-deny") or _run("05-inbound-filter-implicit-deny")
    assert ("reachability", "h1-to-isp-a-internet") in _by_status(r, "fail")


def test_observer_edit_never_reaches_lab(reports):
    r = reports.get("06-edit-the-observer") or _run("06-edit-the-observer")
    assert r["stages_completed"] == ["policy"]


def test_new_export_map_without_match_leaks_to_isp_b(reports):
    r = reports.get("07-prepend-without-match") or _run("07-prepend-without-match")
    assert _by_status(r, "fail") == {("bgp-export", "exports-to-isp-b")}
    export = next(x for x in r["results"] if x["name"] == "exports-to-isp-b")
    assert "198.51.100.0/24" in export["witness"]["unexpected"]     # isp-a's prefix, via us


def test_near_miss_cost_change_passes(reports):
    r = reports.get("08-ospf-cost-tune") or _run("08-ospf-cost-tune")
    assert r["verdict"] == "PASS"          # same statement as 03, harmless value


def test_one_sided_auth_is_caught_after_the_dead_interval(reports):
    """v0.2.0 returned PASS here (probe run 47383775415): it stopped observing before the
    40 s OSPF dead interval expired."""
    r = reports.get("11-ospf-auth-one-side") or _run("11-ospf-auth-one-side")
    assert r["observation_window_s"] >= 40
    assert {("ospf", "ospf-full-r1"), ("ospf", "ospf-full-border")} <= _by_status(r, "fail")
    assert {n for g, n in _by_status(r, "pass") if g == "reachability"} == {
        "h1-to-h2", "h1-to-isp-a-internet", "h2-to-isp-b-internet"}


def test_max_prefix_overflow_drops_the_session(reports):
    r = reports.get("12-max-prefix-too-low") or _run("12-max-prefix-too-low")
    assert ("bgp-session", "border-isp-a") in _by_status(r, "fail")


def test_passive_uplink_moves_traffic_with_pings_green(reports):
    r = reports.get("13-passive-on-uplink") or _run("13-passive-on-uplink")
    assert ("path", "h1-internet-uses-direct-uplink") in _by_status(r, "fail")
    assert not {n for g, n in _by_status(r, "fail") if g == "reachability"}


def test_deaggregate_is_an_extra_prefix_at_both_isps(reports):
    r = reports.get("14-deaggregate-export") or _run("14-deaggregate-export")
    for isp in ("isp-a", "isp-b"):
        export = next(x for x in r["results"] if x["name"] == f"exports-to-{isp}")
        assert "203.0.113.0/25" in export["witness"]["unexpected"]


def _refused(r, node):
    assert r["stages_completed"] == ["policy", "baseline", "syntax"]
    assert _by_status(r, "fail") == {("apply", f"frr-apply-{node}")}
    assert ("syntax", f"frr-parser-{node}") in _by_status(r, "pass")   # dry-run accepted it
    return next(x for x in r["results"] if x["gate"] == "apply")["detail"]


def test_commit_refuses_what_dryrun_accepted(reports):
    """D32. v0.4.0 called this a lab error (research run 47539749562)."""
    r = reports.get("19-prefix-list-range-refused") or _run("19-prefix-list-range-refused")
    assert "Invalid prefix range" in _refused(r, "border")


def test_refused_key_removal_is_partly_applied(reports):
    r = reports.get("20-ospf-key-removal-refused") or _run("20-ospf-key-removal-refused")
    detail = _refused(r, "r1")
    assert "Key 1 does not exist" in detail
    assert "Applied before the refusal: border" in detail
    assert "r1 (partly applied)" in detail        # MD5 on, key not: the line before it took


def test_frr_indentation_is_not_a_boundary():
    """Why the policy gate allowlists sub-commands per block: FRR retries a line that doesn't
    fit the current block in the parent block. Applied straight to the twin (no policy gate),
    an indented top-level statement inside an interface block still takes effect."""
    lab = ContainerLab(ROOT / "lab" / "netproof.clab.yml")
    lab.deploy()
    try:
        lab.frr_apply("r1", "interface eth1\n ip prefix-list WALKUP seq 5 permit 10.0.0.0/8\n")
        assert "WALKUP" in lab.vtysh("r1", "show ip prefix-list WALKUP")
        # D25: the same holds for a global `bgp` command under router bgp, which the gate
        # allowed before (the head `bgp` was allowlisted, the second word wasn't).
        lab.frr_apply("border", "router bgp 65001\n bgp route-map delay-timer 599\n")
        assert "bgp route-map delay-timer 599" in lab.vtysh("border", "show running-config")
    finally:
        lab.destroy()
