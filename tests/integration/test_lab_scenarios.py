"""Live twin tests: each example change is verified against real FRR routers in containerlab.

Run on Linux with Docker + containerlab: NETPROOF_LAB=containerlab pytest -m lab
"""

import os
from pathlib import Path

import pytest
import yaml

from netproof.lab import ContainerLab
from netproof.model import load_change, load_intent
from netproof.verify import verify

pytestmark = pytest.mark.lab
ROOT = Path(__file__).resolve().parents[2]
EXPECTED = yaml.safe_load((ROOT / "changes" / "expected.yaml").read_text())
EVIDENCE = Path(os.environ.get("NETPROOF_EVIDENCE_DIR", ROOT / "evidence"))


def _run(change_id):
    lab = ContainerLab(ROOT / "lab" / "netproof.clab.yml")
    intent = load_intent(ROOT / "intent" / "intent.yaml")
    return verify(load_change(ROOT / "changes" / f"{change_id}.yaml"), intent, lab,
                  evidence_dir=EVIDENCE)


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
