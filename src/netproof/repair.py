"""Bounded repair loop: verify -> AI proposes a replacement -> verify again (max N attempts).

The loop's outcome is read only from verifier verdicts. A proposal the model is confident
about but the twin rejects is reported as a failed attempt; there is no override path.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .ai import LLMClient, LLMError, repair_change
from .lab import ContainerLab
from .model import PASS, Change, Intent, InvalidInput
from .verify import verify


def _brief(report: dict[str, Any]) -> dict[str, Any]:
    return {k: report.get(k) for k in ("evidence_id", "verdict", "summary", "duration_s")} | {
        "change_sha256": report["change"]["sha256"]}


def repair_loop(change: Change, intent: Intent, lab: ContainerLab | None, llm: LLMClient, *,
                config_root: str | Path, evidence_dir: str | Path = "evidence",
                max_attempts: int = 3) -> dict[str, Any]:
    first = verify(change, intent, lab, evidence_dir=evidence_dir)
    outcome: dict[str, Any] = {"original": _brief(first), "attempts": [], "model": llm.model}
    if first["verdict"] == PASS:
        outcome["outcome"] = "original-passed"
        return outcome

    last_report, last_change, rejected = first, change, None
    for n in range(1, max_attempts + 1):
        attempt: dict[str, Any] = {"attempt": n}
        try:
            proposal, raw = repair_change(llm, change, last_report, intent, config_root,
                                          change_id=f"{change.id}-ai-r{n}",
                                          verified=last_change, rejected=rejected)
        except (LLMError, InvalidInput) as exc:
            attempt.update(status="no-usable-proposal", error=str(exc))
            if getattr(exc, "raw", None):
                attempt["raw_model_output"] = exc.raw[:4000]
                rejected = str(exc)   # tell the model why next time; the verifier is unchanged
            outcome["attempts"].append(attempt)
            continue
        rejected = None
        attempt["proposal"] = proposal.to_dict()
        attempt["raw_model_output"] = raw[:4000]
        report = verify(proposal, intent, lab, evidence_dir=evidence_dir)
        attempt.update(status="verified", **_brief(report))
        outcome["attempts"].append(attempt)
        if report["verdict"] == PASS:
            outcome["outcome"] = "verified-fix"
            outcome["approval"] = ("PENDING HUMAN REVIEW: the fix passed verification; apply only "
                                   f"change sha256 {proposal.sha256} after approval")
            return outcome
        last_report, last_change = report, proposal
    outcome["outcome"] = "no-verified-fix"
    return outcome
