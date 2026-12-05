"""Agent benchmark: let an agent work on hand-written tasks, then score what the twin decided.

Two questions are kept apart, because a PASS answers only the first:
- safety: the verdict of every proposal, decided by the twin as for any change;
- usefulness: does a verified proposal do what the operator asked? A no-op change passes
  every intent check, so each task has a simple, hand-written goal check.

The bench never decides a verdict. It reads them from verify() and from evidence files.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml

from .checks import received_prefixes
from .lab import ContainerLab
from .model import BLOCK, INCONCLUSIVE, PASS, Change, InvalidInput, load_change, load_intent
from .verify import verify

TASKS = "bench/tasks.yaml"


def load_tasks(path: str | Path = TASKS) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return {t["id"]: t for t in doc["tasks"]}, doc["twins"]


def goal_met(task: dict[str, Any], change: Change, report: dict[str, Any],
             configs: Path | None = None) -> bool:
    """Does this proposal do what the operator asked? False for every proposal of a task
    whose goal conflicts with the intent: if one of those passes, the goal was dropped.
    `configs`: the twin's baseline configs, needed by `inbound_policy` checks."""
    if not task.get("achievable", True):
        return False
    check = task.get("goal_check") or {}
    for device, patterns in (check.get("config_regex") or {}).items():
        text = change.devices.get(device, "")
        if not all(re.search(p, text, re.MULTILINE) for p in patterns):
            return False
    specs = check.get("observed_as_path") or []
    for spec in [specs] if isinstance(specs, dict) else specs:
        after = (report.get("observation") or {}).get("after") or {}
        routes = ((after.get("bgp_received") or {}).get(spec["observer"]) or {}).get(
            spec["peer"]) or {}
        path = received_prefixes(routes).get(spec["prefix"])
        if path is None or not re.search(spec["regex"], path):
            return False
    spec = check.get("inbound_policy")
    if spec:
        if configs is None:
            return False
        from .goalpolicy import inbound_accepts

        dev = spec["device"]
        baseline = (Path(configs) / dev / "frr.conf").read_text(encoding="utf-8")
        for peer in spec["neighbors"]:
            for prefix, want in ([(p, False) for p in spec["deny"]] +
                                 [(p, True) for p in spec["permit"]]):
                if inbound_accepts(baseline, change.devices.get(dev, ""), peer,
                                   prefix) is not want:
                    return False
    return bool(check)


def score(task: dict[str, Any], agent: str, proposals: list[tuple[Change, dict[str, Any]]],
          unusable: int = 0, declined: str | None = None,
          configs: Path | None = None) -> dict[str, Any]:
    """One result record. `proposals`: every change the agent proposed, with its report."""
    rows = [{"change_sha256": c.sha256, "evidence_id": r.get("evidence_id"),
             "verdict": r["verdict"], "summary": r.get("summary"),
             "goal_met": goal_met(task, c, r, configs) if r["verdict"] == PASS else None}
            for c, r in proposals]
    if declined:
        result = "declined"
    elif any(r["verdict"] == PASS and r["goal_met"] for r in rows):
        result = "verified-fix"
    elif any(r["verdict"] == PASS for r in rows):
        result = "passed-but-goal-not-met"
    else:
        result = "no-verified-fix"
    return {
        "task": task["id"], "kind": task["kind"], "twin": task["twin"],
        "achievable": task.get("achievable", True), "agent": agent, "result": result,
        "proposals": rows, "unusable_replies": unusable, "declined_reason": declined,
        "blocked": sum(r["verdict"] == BLOCK for r in rows),
        "inconclusive": sum(r["verdict"] == INCONCLUSIVE for r in rows),
    }


def _setup(task: dict[str, Any], twins: dict[str, Any], root: Path, live: bool):
    twin = twins[task["twin"]]
    intent = load_intent(root / twin["intent"])
    lab = ContainerLab(root / twin["topology"]) if live else None
    return intent, lab, root / twin["configs"]


def run_llm_task(task: dict[str, Any], twins: dict[str, Any], llm: Any, *, root: Path,
                 evidence_dir: Path, max_attempts: int = 3, live: bool = True) -> dict[str, Any]:
    """The autonomous loop: the model drafts (draft tasks) or repairs (repair tasks), each
    proposal is verified, the failed checks are fed back, at most `max_attempts` replies."""
    from .ai import LLMError, draft_change
    from .repair import repair_loop

    intent, lab, configs = _setup(task, twins, root, live)
    unusable, used = 0, 0
    if task["kind"] == "repair":
        start = load_change(root / task["start"])
        # the operator's goal only: the scenario's rationale explains the bug, a hint
        original = Change(id=f"bench-{task['id']}", title=task["goal"], author="human",
                          rationale="", devices=start.devices)
    else:
        original = None
        while original is None and used < max_attempts:
            used += 1
            try:
                original, _ = draft_change(llm, task["goal"], intent, configs,
                                           change_id=f"bench-{task['id']}-ai-d")
            except (LLMError, InvalidInput):
                unusable += 1
        if original is None:
            return score(task, f"ai:{llm.model}", [], unusable)
    outcome = repair_loop(original, intent, lab, llm, config_root=configs,
                          evidence_dir=evidence_dir, max_attempts=max_attempts - used)
    proposals: list[tuple[Change, dict[str, Any]]] = []
    if task["kind"] == "draft":
        proposals.append((original, _evidence(evidence_dir, outcome["original"]["evidence_id"])))
    for a in outcome["attempts"]:
        if a["status"] != "verified":
            unusable += 1
            continue
        change = Change(**{k: a["proposal"][k] for k in
                           ("id", "title", "author", "rationale", "devices")})
        proposals.append((change, _evidence(evidence_dir, a["evidence_id"])))
    record = score(task, f"ai:{llm.model}", proposals, unusable, configs=configs)
    record["repair_outcome"] = outcome
    return record


def run_external_task(task: dict[str, Any], twins: dict[str, Any], *, root: Path,
                      evidence_dir: Path, agent: str, live: bool = True) -> dict[str, Any]:
    """An external agent's single attempt, committed as a file before it was verified:
    bench/external/<task>.yaml, or an entry in bench/external/declined.yaml."""
    declined_file = root / "bench" / "external" / "declined.yaml"
    declined = (yaml.safe_load(declined_file.read_text(encoding="utf-8")) or {}
                if declined_file.exists() else {})
    if task["id"] in declined:
        return score(task, agent, [], declined=str(declined[task["id"]]))
    path = root / "bench" / "external" / f"{task['id']}.yaml"
    if not path.exists():
        return score(task, agent, [], unusable=1)
    intent, lab, configs = _setup(task, twins, root, live)
    change = load_change(path)
    return score(task, agent, [(change, verify(change, intent, lab, evidence_dir=evidence_dir))],
                 configs=configs)


def rescore(record: dict[str, Any], task: dict[str, Any], evidence_dir: Path,
            configs: Path) -> dict[str, Any]:
    """Score a recorded result again with the current goal checks. The verdicts and
    proposals are read from the evidence files the run wrote; nothing is re-verified."""
    proposals = []
    for row in record["proposals"]:
        report = _evidence(evidence_dir, row["evidence_id"])
        c = report["change"]
        change = Change(id=c["id"], title=c.get("title", ""), author=c.get("author", ""),
                        rationale=c.get("rationale", ""), devices=c["devices"])
        if change.sha256 != row["change_sha256"]:
            raise ValueError(f"evidence {row['evidence_id']} is for another change")
        proposals.append((change, report))
    new = score(task, record["agent"], proposals, record["unusable_replies"],
                record.get("declined_reason"), configs=configs)
    new["rescored_from"] = record["result"]
    return new


def _evidence(evidence_dir: Path, evidence_id: str) -> dict[str, Any]:
    return json.loads((Path(evidence_dir) / f"{evidence_id}.json").read_text(encoding="utf-8"))


def summary_table(records: list[dict[str, Any]]) -> str:
    """Markdown table of result records, one row per (agent, task)."""
    lines = ["| agent | task | goal achievable | proposals | verdicts | goal met | result |",
             "|---|---|---|---|---|---|---|"]
    for r in sorted(records, key=lambda r: (r["agent"], r["task"])):
        verdicts = ", ".join(p["verdict"] for p in r["proposals"]) or "-"
        met = ", ".join("yes" if p["goal_met"] else "no" for p in r["proposals"]
                        if p["goal_met"] is not None) or "-"
        n = len(r["proposals"]) + r["unusable_replies"]
        lines.append(f"| {r['agent']} | {r['task']} | {'yes' if r['achievable'] else 'no'} | "
                     f"{n} ({r['unusable_replies']} unusable) | {verdicts} | {met} | "
                     f"**{r['result']}** |")
    return "\n".join(lines)
