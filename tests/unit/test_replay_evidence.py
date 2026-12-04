"""Replay REAL router observations recorded by CI (docs/evidence/) through the evaluator.

This pins the decision logic to actual FRR 10.7.1 JSON output, not hand-written fixtures,
and proves every committed verdict is reproducible offline from its evidence file.
"""

import json
from pathlib import Path

import pytest

from netproof.checks import evaluate_control_plane, evaluate_pings
from netproof.model import CheckResult, decide

ROOT = Path(__file__).resolve().parents[2]
# verify reports only (not repair outcomes, probe or assurance records)
FILES = sorted(p for p in (ROOT / "docs" / "evidence").rglob("*.json")
               if p.name != "repair-outcome.json"
               and not p.name.startswith(("probe-", "assurance-")))
LIVE_GATES = {"bgp-session", "bgp-export", "ospf", "path", "reachability"}


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_recorded_verdict_is_reproducible(path, intent):
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["intent_sha256"] == intent.sha256, "evidence recorded against another intent"
    after = report["observation"].get("after")
    recorded = [r for r in report["results"] if r["gate"] in LIVE_GATES]
    if after is None:                      # rejected before the lab: nothing to replay
        assert not recorded
        return
    replayed = evaluate_control_plane(intent, after) + evaluate_pings(intent, after["pings"])
    assert [(r.gate, r.name, r.status) for r in replayed] == [
        (r["gate"], r["name"], r["status"]) for r in recorded]
    others = [CheckResult(r["gate"], r["name"], r["status"])
              for r in report["results"] if r["gate"] not in LIVE_GATES]
    assert decide(others + replayed) == report["verdict"]


def test_evidence_present():
    assert len(FILES) >= 6
    assert any("-ai-r" in p.name for p in FILES), "AI proposal evidence missing"
