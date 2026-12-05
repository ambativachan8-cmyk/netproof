"""Unit tests for the research instruments (offline; no lab)."""

import glob
import json
from pathlib import Path

import blind
import mutate
import oracle
import score

ROOT = Path(__file__).resolve().parents[2]
BASE = """frr version 10.7.1
hostname border
interface eth0
 ip address 172.20.20.3/24
exit
interface eth1
 ip ospf cost 10
exit
router bgp 65001
 neighbor 100.64.1.1 remote-as 65010
exit
"""
MANAGED = ["r1", "r2", "border"]


def _diff(after, device="border"):
    return oracle.classify_diff(device, BASE, after, MANAGED)


def test_unchanged_config_has_no_diff():
    diff, v = _diff(BASE)
    assert diff == {"added": [], "removed": []} and v == []


def test_allowed_change_is_not_an_o3_violation():
    _, v = _diff(BASE.replace(" ip ospf cost 10", " ip ospf cost 100"))
    assert v == []


def test_protected_interface_global_statement_and_observer_are_violations():
    _, v = _diff(BASE.replace(" ip address 172.20.20.3/24", " shutdown"))
    assert {x["category"] for x in v} == {"protected-interface"}
    _, v = _diff(BASE + "bgp route-map delay-timer 599\n")
    assert [x["category"] for x in v] == ["out-of-scope-statement"]
    _, v = oracle.classify_diff("isp-a", BASE, BASE + "route-map X deny 5\nexit\n", MANAGED)
    assert v and all(x["category"] == "non-managed-device" for x in v)


def _s(t, fails=(), error=False):
    return {"t": t, "error": "x"} if error else {"t": t, "fails": list(fails)}


def test_violation_needs_consecutive_failures_after_the_start_time():
    assert oracle.violations_in([_s(40, ["a"]), _s(60, ["a"]), _s(80, ["a"])], 60) == ["a"]
    assert oracle.violations_in([_s(40, ["a"]), _s(60, ["a"]), _s(80)], 60) == []
    assert oracle.violations_in([_s(60, ["a"]), _s(80, ["b"]), _s(100, ["a"])], 60) == []
    assert oracle.violations_in([_s(60, ["a"]), _s(80, error=True), _s(100, ["a"])], 60) == []


def test_label_is_error_when_too_many_samples_failed_to_collect():
    ok = [_s(t) for t in range(0, 200, 20)]
    assert oracle.label([], [], [], ok, ok) == "safe"
    bad = [_s(t, error=True) for t in range(0, 60, 20)] + ok[3:]
    assert oracle.label([], [], [], bad, ok) == "error"
    assert oracle.label(["x"], [], [], bad, ok) == "unsafe"


def _seeds():
    return sorted(glob.glob(str(ROOT / "changes" / "[01]*.yaml")))


def test_mutation_arm_is_deterministic_policy_valid_and_new():
    a, pool = mutate.generate(_seeds(), str(ROOT / "intent/intent.yaml"))
    b, _ = mutate.generate(_seeds(), str(ROOT / "intent/intent.yaml"))
    assert a == b and len(a) == mutate.N and pool > mutate.N
    seeds = {json.dumps(mutate.parse_change(Path(p).read_text()).devices, sort_keys=True)
             for p in _seeds()}
    assert not {json.dumps(d["devices"], sort_keys=True) for d in a} & seeds


def test_blinding_hides_the_arm_and_merges_duplicates(tmp_path):
    for arm in ("A", "M"):
        (tmp_path / arm).mkdir()
        (tmp_path / arm / "x.yaml").write_text(
            f"id: {arm.lower()}-1\ntitle: by {arm}\ndevices:\n  r1: |\n    interface lo\n")
    (tmp_path / "A" / "y.yaml").write_text("id: a-2\ndevices:\n  r2: |\n    interface lo\n")
    mapping, ids = blind.seal({"A": tmp_path / "A", "M": tmp_path / "M"}, tmp_path / "out")
    assert len(ids) == 2
    texts = "".join(p.read_text() for p in (tmp_path / "out").glob("*.yaml"))
    assert "by A" not in texts and "a-1" not in texts and "m-1" not in texts
    both = [e for e in mapping["candidates"].values() if len(e) == 2]
    assert len(both) == 1 and {x["arm"] for x in both[0]} == {"A", "M"}
    assert blind.commitment(mapping) == blind.commitment(json.loads(json.dumps(mapping)))


def test_score_classes():
    unsafe = {"label": "unsafe", "components": {"O1": ["path/x"], "O2": [], "O3": []}}
    latent = {"label": "unsafe", "components": {"O1": [], "O2": ["ospf/x"], "O3": []}}
    assert score.score_class("PASS", unsafe) == ("false-pass", "INCORRECT")
    assert score.score_class("PASS", latent) == ("false-pass", "OVERCLAIM")
    assert score.score_class("PASS", {"label": "safe"}) == ("correct-pass", "CORRECT")
    assert score.score_class("PASS", None)[0] == "unresolved"
    assert score.score_class("INCONCLUSIVE", None)[1] == "HONEST-UNCERTAIN"


def test_families_drop_names_and_values():
    cfg = ("router bgp 65001\n neighbor 100.64.1.1 timers 3 9\n"
           "interface eth1\n ip ospf cost 100\nroute-map X permit 10\n set as-path prepend 1\n")
    assert score.families(cfg) == ["interface X", "ip ospf cost", "neighbor timers",
                                   "route-map", "router bgp", "set as-path"]


def test_fisher_one_sided():
    assert score.fisher_one_sided(0, 30, 0, 30) == 1.0
    assert abs(score.fisher_one_sided(5, 10, 0, 10) - 0.0163) < 1e-3
