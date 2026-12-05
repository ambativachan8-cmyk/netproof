"""Readable reports from evidence files, with the verdict re-derived offline.

`netproof report EVIDENCE.json` renders one evidence file as Markdown (GitHub, an editor or
a CI step summary display it). The verdict on the page is not copied from the file: it is
computed again from the raw router observations recorded in it, with the same evaluation
functions the live verifier uses, and the page says whether the two agree. No router is
contacted, so the page is always labelled as a replay of recorded evidence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .checks import evaluate_control_plane, evaluate_pings
from .model import PASS, CheckResult, Intent, decide

# Gates whose results come from live observation and can be recomputed from the evidence.
LIVE_GATES = {"bgp-session", "bgp-export", "ospf", "path", "reachability", "evpn",
              "resilience", "isolation"}


def replay(report: dict[str, Any], intent: Intent) -> tuple[str, list[CheckResult]]:
    """Recompute the verdict from the recorded observations. Raises ValueError if the
    evidence was recorded against another intent."""
    if report.get("intent_sha256") != intent.sha256:
        raise ValueError("evidence was recorded against another intent")
    after = (report.get("observation") or {}).get("after")
    observed: list[CheckResult] = []
    if after is not None:
        observed = evaluate_control_plane(intent, after) + evaluate_pings(
            intent, after.get("pings", {}))
    others = [CheckResult(r["gate"], r["name"], r["status"], detail=r.get("detail", ""))
              for r in report["results"] if r["gate"] not in LIVE_GATES]
    return decide(others + observed), others + observed


def _short(value: Any, limit: int = 90) -> str:
    if value is None or value == "":
        return ""
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    text = text.replace("|", "\\|").replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _diagram(topology: Path | None) -> str:
    """The comment block at the top of the topology file (its ASCII diagram)."""
    if topology is None or not topology.is_file():
        return ""
    lines = []
    for line in topology.read_text(encoding="utf-8").splitlines():
        if not line.startswith("#"):
            break
        lines.append(line[2:] if line.startswith("# ") else line[1:])
    return "\n".join(lines).strip()


def render(report: dict[str, Any], intent: Intent, *, topology: Path | None = None,
           source: str = "") -> str:
    recorded = report["verdict"]
    try:
        replayed, _ = replay(report, intent)
        agreement = ("matches the recorded verdict" if replayed == recorded else
                     f"**DIFFERS from the recorded verdict {recorded}**")
    except ValueError as exc:
        replayed, agreement = "not recomputed", str(exc)
    change = report["change"]
    out = [
        f"# {change['id']}: **{recorded}**",
        "",
        f"> **Replay of recorded evidence, not a live run.** Recorded "
        f"{report.get('started_at')} by NetProof {report.get('netproof_version')} in lab "
        f"`{(report.get('lab') or {}).get('name')}`"
        f"{f' ({source})' if source else ''}. No router was contacted to make this page. "
        f"Verdict re-derived offline from the raw router output in the file: "
        f"**{replayed}**, which {agreement}.",
        "",
        f"**Summary:** {report.get('summary')}",
        "",
        "## The proposed change",
        "",
        f"*{change.get('title')}*, by `{change.get('author')}`, sha256 `{change['sha256'][:16]}…`",
        "",
    ]
    if change.get("rationale"):
        out += [f"> {change['rationale'].strip()}", ""]
    for device, config in change["devices"].items():
        out += [f"`{device}`:", "```", config.rstrip(), "```", ""]
    diagram = _diagram(topology)
    if diagram:
        out += ["## The twin", "", "```", diagram, "```", ""]
    window = report.get("observation_window_s")
    out += ["## What the verifier did", "",
            "Stages completed: " + " → ".join(report.get("stages_completed", [])) +
            f" ({report.get('duration_s')} s).", ""]
    if window is not None:
        timers = report.get("observation_timers") or {}
        longest = sorted(((v, f"{d} {k}") for d, t in timers.items() for k, v in t.items()),
                         reverse=True)[:3]
        out += [f"Observed for at least {window:g} s after applying the change: the longest "
                "failure-detection or convergence-delay timer read live from the routers "
                f"({', '.join(f'{name} = {v:g} s' for v, name in longest)}).", ""]
    mark = {"pass": "✅ pass", "fail": "❌ **fail**", "error": "⚠️ error"}
    out += ["## Checks", "", "| result | gate | check | expected | observed |",
            "|---|---|---|---|---|"]
    for r in report["results"]:
        out.append(f"| {mark.get(r['status'], r['status'])} | {r['gate']} | {r['name']} | "
                   f"{_short(r.get('expected'))} | {_short(r.get('observed'))} |")
    bad = [r for r in report["results"] if r["status"] != "pass"]
    if bad:
        out += ["", "## Why", ""]
        for r in bad:
            out.append(f"- **{r['gate']}/{r['name']}**: {r.get('detail') or r['status']}")
            if r.get("witness"):
                out.append(f"  - witness: `{_short(r['witness'], 300)}`")
    twin = report.get("twin") or {}
    out += ["", "## What this evidence is bound to", "",
            f"- change sha256 `{change['sha256']}`",
            f"- intent sha256 `{report.get('intent_sha256')}`",
            f"- twin fingerprint `{twin.get('sha256')}` (topology, router configs, image digests)"]
    for device, digest in ((report.get("baseline_state") or {}).get("devices") or {}).items():
        out.append(f"- running config of `{device}` before the change: sha256 `{digest[:16]}…`")
    out += ["", "## The approval boundary", ""]
    if recorded == PASS:
        out += ["This PASS is evidence, not permission. Nothing was deployed. A human approver "
                "signs it with their own key (`netproof approve`, which re-derives this verdict "
                "and refuses unattested or stale evidence), and the deployment system calls "
                "`netproof authorize` once. That call refuses if the change, the intent or the "
                "twin changed, if production's running config differs from the hashes above, or "
                "if production doesn't meet the intent right now."]
    else:
        out += [f"Nothing to approve: `netproof approve` refuses {recorded} evidence. "
                "A new or repaired change has to go through the whole pipeline again."]
    return "\n".join(out) + "\n"


def load(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def find_context(report: dict[str, Any], root: Path) -> tuple[Intent | None, Path | None]:
    """The intent file (by sha256) and topology file (by name) an evidence file was recorded
    with, looked up in a checkout of the repository."""
    from .model import load_intent

    intent = next((i for i in (load_intent(p) for p in sorted((root / "intent").glob("*.yaml")))
                   if i.sha256 == report.get("intent_sha256")), None)
    name = (report.get("lab") or {}).get("topology")
    topology = next(iter(sorted((root / "lab").rglob(name))), None) if name else None
    return intent, topology
