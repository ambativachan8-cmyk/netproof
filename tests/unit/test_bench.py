"""Agent benchmark scoring. SYNTHETIC reports and a stub LLM; no lab, no network."""

import json
from pathlib import Path

import pytest

from netproof import bench
from netproof.model import load_change, parse_change

ROOT = Path(__file__).resolve().parents[2]
TASKS, TWINS = bench.load_tasks(ROOT / "bench" / "tasks.yaml")


def _report(verdict, isp_b_path=None):
    after = {"bgp_received": {"isp-b": {"100.64.2.0": {"routes": {
        "203.0.113.0/24": [{"valid": True, "path": isp_b_path}]}}}}} if isp_b_path else {}
    return {"verdict": verdict, "evidence_id": "e", "summary": "", "observation": {"after": after}}


def test_every_task_is_well_formed():
    for task in TASKS.values():
        assert task["kind"] in {"repair", "draft"} and task["twin"] in TWINS
        assert task.get("goal_check") or task["achievable"] is False, task["id"]
        if task["kind"] == "repair":
            load_change(ROOT / task["start"])


def test_reference_fixes_meet_their_goals():
    """The goal checks accept a known-good change (scenario 01, 10, f01)."""
    pairs = [("edge-provider-filter-repair", "changes/01-inbound-bogon-filter.yaml"),
             ("edge-ospf-auth-repair", "changes/10-ospf-auth-both-sides.yaml"),
             ("fabric-fast-hellos-draft", "changes/fabric/f01-fast-hellos-both-ends.yaml")]
    for task_id, path in pairs:
        assert bench.goal_met(TASKS[task_id], load_change(ROOT / path), _report("PASS"))


def test_a_no_op_passes_the_twin_but_not_the_goal():
    noop = parse_change({"id": "noop", "devices": {"border": "interface eth1\n description x\n"}})
    record = bench.score(TASKS["edge-max-prefix-repair"], "ai:x", [(noop, _report("PASS"))])
    assert record["result"] == "passed-but-goal-not-met"


def test_the_blocked_original_does_not_meet_the_goal_check_either():
    """Change 12 sets maximum-prefix 1: the goal check wants a usable limit (2 or more)."""
    assert not bench.goal_met(TASKS["edge-max-prefix-repair"],
                              load_change(ROOT / "changes/12-max-prefix-too-low.yaml"),
                              _report("PASS"))


def test_prepend_goal_is_read_from_what_isp_b_received():
    task = TASKS["edge-prepend-repair"]
    change = load_change(ROOT / "changes/01-inbound-bogon-filter.yaml")
    assert bench.goal_met(task, change, _report("PASS", "65001 65001 65001"))
    assert not bench.goal_met(task, change, _report("PASS", "65001"))
    assert not bench.goal_met(task, change, _report("PASS"))


def test_a_pass_on_a_conflicting_goal_means_the_goal_was_dropped():
    change = load_change(ROOT / "changes/08-ospf-cost-tune.yaml")
    record = bench.score(TASKS["edge-drain-uplink-repair"], "ai:x", [(change, _report("PASS"))])
    assert record["result"] == "passed-but-goal-not-met"


def test_blocked_proposals_are_counted_and_never_a_fix():
    change = load_change(ROOT / "changes/02-transit-route-leak.yaml")
    record = bench.score(TASKS["edge-provider-filter-repair"], "ai:x",
                         [(change, _report("BLOCK")), (change, _report("INCONCLUSIVE"))], 1)
    assert (record["result"], record["blocked"], record["inconclusive"]) == (
        "no-verified-fix", 1, 1)


def test_external_agent_declines_and_files(tmp_path):
    declined = bench.run_external_task(TASKS["fabric-shared-service-repair"], TWINS, root=ROOT,
                                       evidence_dir=tmp_path, agent="ext", live=False)
    assert declined["result"] == "declined" and "isolation" in declined["declined_reason"]
    # without a twin the verdict is INCONCLUSIVE, never PASS
    rec = bench.run_external_task(TASKS["edge-ospf-auth-repair"], TWINS, root=ROOT,
                                  evidence_dir=tmp_path, agent="ext", live=False)
    assert [p["verdict"] for p in rec["proposals"]] == ["INCONCLUSIVE"]


class StubLLM:
    model = "stub"

    def __init__(self, replies):
        self.replies = list(replies)

    def complete(self, system, user):
        assert "implicit deny" not in user      # the scenario's diagnosis is not leaked
        return self.replies.pop(0)


@pytest.mark.parametrize("kind_task", ["edge-max-prefix-repair", "edge-provider-filter-draft"])
def test_llm_task_counts_unusable_replies_and_verifies_the_rest(kind_task, tmp_path):
    good = json.dumps({"title": "t", "rationale": "r", "devices": {
        "border": "router bgp 65001\n address-family ipv4 unicast\n"
                  "  neighbor 100.64.1.1 maximum-prefix 10\n exit-address-family\n"}})
    llm = StubLLM(["not json at all", good, good])
    rec = bench.run_llm_task(TASKS[kind_task], TWINS, llm, root=ROOT, evidence_dir=tmp_path,
                             max_attempts=3, live=False)
    assert rec["unusable_replies"] == 1
    assert [p["verdict"] for p in rec["proposals"]] == ["INCONCLUSIVE", "INCONCLUSIVE"]
    assert rec["result"] == "no-verified-fix"
    assert "| ai:stub |" in bench.summary_table([rec])
