"""Pipeline control flow against the SYNTHETIC FakeLab (see tests/fakes.py)."""

import itertools
import json
from pathlib import Path

import pytest
from fakes import FakeLab

from netproof.model import BLOCK, INCONCLUSIVE, PASS, load_change, parse_change
from netproof.verify import load_evidence, verify

ROOT = Path(__file__).resolve().parents[2]
GOOD = load_change(ROOT / "changes" / "01-inbound-bogon-filter.yaml")


def _failed(report):
    return {(r["gate"], r["name"]) for r in report["results"] if r["status"] == "fail"}


def test_good_change_passes(intent, no_sleep, tmp_path):
    lab = FakeLab(after="baseline")
    report = verify(GOOD, intent, lab, evidence_dir=tmp_path)
    assert report["verdict"] == PASS
    assert lab.calls[0] == "deploy" and lab.calls[-1] == "destroy"
    saved = load_evidence(tmp_path, report["evidence_id"])
    assert saved["change"]["sha256"] == GOOD.sha256


@pytest.mark.parametrize("after,expected", [
    ("leak", {("bgp-export", "exports-to-isp-a")}),
    ("path-shift", {("path", "h1-internet-uses-direct-uplink")}),
    ("withdrawn", {("bgp-export", "exports-to-isp-a")}),
    ("no-default", {("path", "h1-internet-uses-direct-uplink"),
                    ("reachability", "h1-to-h2"), ("reachability", "h1-to-isp-a-internet"),
                    ("reachability", "h2-to-isp-b-internet")}),
])
def test_bad_outcomes_block(intent, no_sleep, tmp_path, after, expected):
    report = verify(GOOD, intent, FakeLab(after=after), evidence_dir=tmp_path)
    assert report["verdict"] == BLOCK
    assert _failed(report) == expected


def test_leak_witness_names_prefix_and_as_path(intent, no_sleep, tmp_path):
    report = verify(GOOD, intent, FakeLab(after="leak"), evidence_dir=tmp_path)
    export = next(r for r in report["results"] if r["name"] == "exports-to-isp-a")
    assert export["witness"]["unexpected"] == {"192.0.2.0/24": "65001 65020"}


def test_path_shift_keeps_connectivity(intent, no_sleep, tmp_path):
    report = verify(GOOD, intent, FakeLab(after="path-shift"), evidence_dir=tmp_path)
    pings = [r for r in report["results"] if r["gate"] == "reachability"]
    assert pings and all(r["status"] == "pass" for r in pings)
    path = next(r for r in report["results"] if r["gate"] == "path" and r["status"] == "fail")
    assert path["observed"][0]["hops"] == ["r1", "r2", "border", "isp-a"]


def test_policy_rejection_never_touches_lab(intent, tmp_path):
    lab = FakeLab()
    change = load_change(ROOT / "changes" / "06-edit-the-observer.yaml")
    report = verify(change, intent, lab, evidence_dir=tmp_path)
    assert report["verdict"] == BLOCK and lab.calls == []


def test_unhealthy_baseline_is_inconclusive(intent, no_sleep, monkeypatch, tmp_path):
    monkeypatch.setattr("netproof.checks.time.monotonic", itertools.count(0, 100).__next__)
    report = verify(GOOD, intent, FakeLab(baseline="leak"), evidence_dir=tmp_path)
    assert report["verdict"] == INCONCLUSIVE
    assert "apply" not in report["stages_completed"]


def test_syntax_rejected_by_frr_blocks_before_apply(intent, no_sleep, tmp_path):
    lab = FakeLab(dryrun_ok=False)
    report = verify(GOOD, intent, lab, evidence_dir=tmp_path)
    assert report["verdict"] == BLOCK
    assert not any(c.startswith("apply") for c in lab.calls)


def test_no_lab_never_passes(intent, tmp_path):
    report = verify(GOOD, intent, None, evidence_dir=tmp_path)
    assert report["verdict"] == INCONCLUSIVE


def test_evidence_id_rejects_traversal(tmp_path):
    with pytest.raises(ValueError):
        load_evidence(tmp_path, "../secrets")


def test_report_is_json_serialisable(intent, no_sleep, tmp_path):
    change = parse_change({"id": "x", "devices": {"r1": "interface eth1\n ip ospf cost 10\n"}})
    json.dumps(verify(change, intent, FakeLab(), evidence_dir=None))


def test_report_is_bound_to_the_twin_definition(intent, no_sleep, tmp_path):
    report = verify(GOOD, intent, FakeLab(), evidence_dir=tmp_path)
    twin = report["twin"]
    assert set(twin["files"]) >= {"netproof.clab.yml", "configs/border/frr.conf"}
    assert all("@sha256:" in image for image in twin["images"].values())


class DriftingLab(FakeLab):
    """The twin definition changes while the verification is running."""

    def __init__(self):
        super().__init__()
        self.n = 0

    def fingerprint(self):
        self.n += 1
        fp = super().fingerprint()
        return fp | {"sha256": fp["sha256"] if self.n == 1 else "0" * 64}


def test_twin_changing_mid_run_is_inconclusive(intent, no_sleep, tmp_path):
    report = verify(GOOD, intent, DriftingLab(), evidence_dir=tmp_path)
    assert report["verdict"] == INCONCLUSIVE
    assert "lab/twin-unchanged-during-run" in report["summary"]


# ---------------------------------------------------------------- observation window
# A change can break an OSPF adjacency without any immediate effect: one-sided
# authentication only bites when the 40 s dead interval expires. Observing for less than
# the longest failure-detection timer would report the network as still healthy.
def _record_sleeps(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("netproof.checks.time.sleep", sleeps.append)
    return sleeps


def test_observes_at_least_the_longest_failure_detection_timer(intent, monkeypatch,
                                                               tmp_path):
    sleeps = _record_sleeps(monkeypatch)
    report = verify(GOOD, intent, FakeLab(), evidence_dir=tmp_path)
    assert report["verdict"] == "PASS"
    assert max(sleeps) >= 40                                  # OSPF dead interval
    assert report["observation_window_s"] >= 40


def test_change_raising_timers_beyond_the_window_is_inconclusive(intent, no_sleep, tmp_path):
    lab = FakeLab()
    lab.timers_after_apply = {**lab.timers, "dead": 65535}   # hides failures for 18 hours
    report = verify(GOOD, intent, lab, evidence_dir=tmp_path)
    assert report["verdict"] == "INCONCLUSIVE"
    assert "failure-detection" in report["summary"] + str(report["results"])


def test_unreadable_timers_fail_closed(intent, no_sleep, tmp_path):
    lab = FakeLab()
    lab.timers_after_apply = {}
    assert verify(GOOD, intent, lab, evidence_dir=tmp_path)["verdict"] == "INCONCLUSIVE"


# A change can also set the timers that delay its own consequences (D23): an SPF delay
# holds back a path shift, an MRAI holds back a leak. On real FRR both returned a false
# PASS before the window covered them (docs/evidence/probe-v0.3-delay-timers-concurrency/).
@pytest.mark.parametrize("timer, label", [("spf", "ospf-spf-delay"),
                                          ("spf_max", "ospf-spf-max-holdtime"),
                                          ("mrai", "bgp-mrai")])
def test_convergence_delay_timers_extend_the_window(intent, monkeypatch, tmp_path, timer,
                                                    label):
    sleeps = _record_sleeps(monkeypatch)
    lab = FakeLab()
    lab.timers_after_apply = {**lab.timers, timer: 90}
    report = verify(GOOD, intent, lab, evidence_dir=tmp_path)
    assert report["verdict"] == "PASS"
    assert report["observation_window_s"] == 90 and max(sleeps) >= 90
    device = "border" if timer == "mrai" else "r1"
    assert report["observation_timers"][device][label] == 90    # recorded as evidence


@pytest.mark.parametrize("timer", ["spf", "spf_max", "mrai"])
def test_convergence_delay_beyond_the_window_is_inconclusive(intent, no_sleep, tmp_path,
                                                             timer):
    lab = FakeLab()
    lab.timers_after_apply = {**lab.timers, timer: 600}
    report = verify(GOOD, intent, lab, evidence_dir=tmp_path)
    assert report["verdict"] == "INCONCLUSIVE"
    assert report["summary"] == "could not verify: lab/failure-detection-window"


@pytest.mark.parametrize("timer", ["spf", "spf_min", "spf_max", "lsa_interval",
                                   "lsa_arrival", "mrai", "hold", "dead"])
def test_each_required_timer_unreadable_fails_closed(intent, no_sleep, tmp_path, timer):
    lab = FakeLab()
    lab.timers_after_apply = {k: v for k, v in lab.timers.items() if k != timer}
    report = verify(GOOD, intent, lab, evidence_dir=tmp_path)
    assert report["verdict"] == "INCONCLUSIVE"
    assert "observation window is unknown" in str(report["results"])


def test_conditional_advertisement_scan_counts_only_where_configured(intent, monkeypatch,
                                                                     tmp_path):
    change = parse_change({"id": "cond-adv", "devices": {"border": (
        "router bgp 65001\n address-family ipv4 unicast\n"
        "  neighbor 100.64.1.1 advertise-map A exist-map E\n")}})
    for chg, window in [(GOOD, 40), (change, 60)]:
        lab = FakeLab()
        _record_sleeps(monkeypatch)
        report = verify(chg, intent, lab, evidence_dir=tmp_path)
        assert report["observation_window_s"] == window, chg.id
