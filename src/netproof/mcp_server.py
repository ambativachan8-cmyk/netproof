"""MCP server: lets any MCP-capable agent propose and verify changes. There is no apply tool.

Run: `netproof mcp` (stdio). Live verification needs NETPROOF_LAB=containerlab on a host with
containerlab + Docker (Codespaces or CI); without it verify_change returns INCONCLUSIVE.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from .audit import AuditLog
from .lab import ContainerLab
from .model import InvalidInput, load_change, load_intent, parse_change
from .policy import check_policy
from .verify import load_evidence, verify

ROOT = Path(os.environ.get("NETPROOF_ROOT", Path.cwd()))
INTENT = ROOT / "intent" / "intent.yaml"
TOPOLOGY = ROOT / "lab" / "netproof.clab.yml"
CHANGES = ROOT / "changes"
EVIDENCE = Path(os.environ.get("NETPROOF_EVIDENCE_DIR", ROOT / "evidence"))

server = MCPServer(
    name="netproof",
    instructions=(
        "NetProof verifies proposed network changes in a live FRR twin. AI proposes, "
        "deterministic verification decides, humans authorize. Propose changes as YAML "
        "({id, title, rationale, devices: {device: FRR config}}). Verdicts are PASS, BLOCK or "
        "INCONCLUSIVE; only PASS changes may be sent to a human for approval. No tool applies "
        "changes to any network, and no tool approves them: approval is a signed human act."),
)


def _lab() -> ContainerLab | None:
    return ContainerLab(TOPOLOGY) if os.environ.get("NETPROOF_LAB") == "containerlab" else None


@server.tool()
def get_intent() -> str:
    """Return the human-owned network intent (YAML) that every verdict is computed against."""
    return INTENT.read_text(encoding="utf-8")


@server.tool()
def list_example_changes() -> list[dict[str, str]]:
    """List the example change documents shipped with the repository."""
    out = []
    for path in sorted(CHANGES.glob("[0-9]*.yaml")):
        c = load_change(path)
        out.append({"id": c.id, "title": c.title, "yaml": path.read_text(encoding="utf-8")})
    return out


@server.tool()
def check_policy_only(change_yaml: str) -> dict[str, Any]:
    """Fast pre-check of scope and forbidden statements. Never a substitute for verify_change."""
    try:
        change = parse_change(change_yaml)
    except InvalidInput as exc:
        return {"verdict": "INVALID", "error": str(exc)}
    results = check_policy(change, load_intent(INTENT))
    return {"change_sha256": change.sha256, "results": [r.to_dict() for r in results],
            "note": "policy pre-check only; live verification still required"}


@server.tool()
def verify_change(change_yaml: str) -> dict[str, Any]:
    """Verify a proposed change in the live twin. Returns verdict, failed checks, evidence id."""
    try:
        change = parse_change(change_yaml)
    except InvalidInput as exc:
        return {"verdict": "INVALID", "error": str(exc)}
    report = verify(change, load_intent(INTENT), _lab(), evidence_dir=EVIDENCE)
    audit = AuditLog(os.environ.get("NETPROOF_AUDIT_LOG", EVIDENCE / "audit.jsonl"))
    audit.append("verified", actor="mcp-agent", evidence_id=report["evidence_id"],
                 change_sha256=change.sha256, verdict=report["verdict"])
    return {
        "verdict": report["verdict"],
        "summary": report["summary"],
        "change_sha256": report["change"]["sha256"],
        "evidence_id": report["evidence_id"],
        "failed_checks": [r for r in report["results"] if r.get("status") != "pass"],
        "next_step": "human approval required" if report["verdict"] == "PASS"
                     else "revise the change; do not apply",
    }


@server.tool()
def get_evidence(evidence_id: str) -> dict[str, Any]:
    """Return the full evidence record (all checks and raw router observations) for a verdict."""
    try:
        return load_evidence(EVIDENCE, evidence_id)
    except (ValueError, FileNotFoundError) as exc:
        return {"error": f"evidence not found: {exc}"}


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
