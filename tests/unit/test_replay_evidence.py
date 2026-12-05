"""Replay REAL router observations recorded by CI (docs/evidence/) through the evaluator.

This pins the decision logic to actual FRR 10.7.1 JSON output, not hand-written fixtures,
and proves every committed verdict is reproducible offline from its evidence file. Each file
is replayed against the intent it was recorded with (edge or fabric twin).
"""

import json
from pathlib import Path

import pytest

from netproof.model import load_intent
from netproof.report import LIVE_GATES, render, replay

ROOT = Path(__file__).resolve().parents[2]
INTENTS = {i.sha256: i for i in (load_intent(ROOT / "intent" / n)
                                 for n in ("intent.yaml", "fabric.yaml"))}
# verify reports only (not repair or bench outcomes, probe or assurance records)
FILES = sorted(p for p in (ROOT / "docs" / "evidence").rglob("*.json")
               if p.name != "repair-outcome.json"
               and not p.name.startswith(("probe-", "assurance-", "bench-result-", "fabric-",
                                          "batfish-")))


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_recorded_verdict_is_reproducible(path):
    report = json.loads(path.read_text(encoding="utf-8"))
    intent = INTENTS.get(report["intent_sha256"])
    assert intent is not None, "evidence recorded against an intent that is not in the repo"
    verdict, results = replay(report, intent)
    recorded = [r for r in report["results"] if r["gate"] in LIVE_GATES]
    replayed = [r for r in results if r.gate in LIVE_GATES]
    if report["observation"].get("after") is None:     # rejected before the lab
        assert not recorded
    assert [(r.gate, r.name, r.status) for r in replayed] == [
        (r["gate"], r["name"], r["status"]) for r in recorded]
    assert verdict == report["verdict"]
    assert "matches the recorded verdict" in render(report, intent)


def test_evidence_present():
    assert len(FILES) >= 6
    assert any("-ai-r" in p.name for p in FILES), "AI proposal evidence missing"


def test_report_flags_an_edited_verdict():
    path = next(p for p in FILES if p.name.startswith("02-transit-route-leak"))
    report = json.loads(path.read_text(encoding="utf-8"))
    report["verdict"] = "PASS"                      # forged
    page = render(report, INTENTS[report["intent_sha256"]])
    assert "**DIFFERS from the recorded verdict PASS**" in page
