"""Evidence-bound human authorization.

A PASS is advice. Authorization is a separate, human act. The approver signs exactly one
change hash (`ssh-keygen -Y sign`, the mechanism git uses for signed commits) together with
the intent hash and the twin fingerprint that the evidence was produced against. Before
signing, the evidence is re-evaluated from its raw router observations, so an edited verdict
or edited results can't be approved. A later check refuses the approval if anything it is
bound to has moved: the change text, the intent, the twin baseline, the clock (expiry) or
its own previous use.

There is no apply path in NetProof. `check_approval` is the gate a deployment system would
call. The MCP server exposes neither of these functions, so an agent can't approve.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .checks import evaluate_control_plane, evaluate_pings
from .lab import state_digest
from .model import PASS, CheckResult, Intent, InvalidInput, decide, parse_change
from .policy import check_policy

KIND = "netproof-approval/v1"
NAMESPACE = "netproof-approval"          # ssh-keygen signature namespace
LIVE_GATES = {"bgp-session", "bgp-export", "ospf", "path", "reachability"}
MAX_EVIDENCE_AGE = timedelta(hours=24)
DEFAULT_TTL = timedelta(hours=24)
CLOCK_SKEW = timedelta(minutes=5)
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class ApprovalError(RuntimeError):
    """Approval refused. Carries every reason, not just the first."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def _ts(value: str) -> datetime:
    t = datetime.fromisoformat(value)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def evidence_problems(report: dict[str, Any], intent: Intent) -> list[str]:
    """Re-derive the verdict from the evidence instead of trusting its 'verdict' field."""
    problems: list[str] = []
    try:
        change = parse_change({k: v for k, v in report["change"].items() if k != "sha256"})
    except (InvalidInput, KeyError, TypeError) as exc:
        return [f"evidence holds no valid change: {exc}"]
    if change.sha256 != report["change"].get("sha256"):
        problems.append("change sha256 in the evidence doesn't match its config")
    if report.get("intent_sha256") != intent.sha256:
        problems.append("evidence was produced against a different intent")
    if report.get("verdict") != PASS:
        problems.append(f"evidence verdict is {report.get('verdict')}, not PASS")
    if not report.get("twin"):
        problems.append("evidence isn't bound to a twin fingerprint")
    after = (report.get("observation") or {}).get("after")
    if not after or "pings" not in after:
        return [*problems, "evidence has no post-change observation to re-evaluate"]
    replayed = evaluate_control_plane(intent, after) + evaluate_pings(intent, after["pings"])
    recorded = [r for r in report.get("results", []) if r.get("gate") in LIVE_GATES]
    if [(r.gate, r.name, r.status) for r in replayed] != [
            (r["gate"], r["name"], r["status"]) for r in recorded]:
        problems.append("recorded check results don't match a re-evaluation of the raw "
                        "observations")
    others = [CheckResult(r["gate"], r["name"], r["status"])
              for r in report.get("results", []) if r.get("gate") not in LIVE_GATES]
    if decide(others + replayed) != PASS:
        problems.append("re-evaluated verdict is not PASS")
    # Policy may have tightened since the run: re-check against the current intent.
    if any(r.status != "pass" for r in check_policy(change, intent)):
        problems.append("change no longer passes the current policy gate")
    return problems


def build_approval(report: dict[str, Any], intent: Intent, twin_now: dict[str, Any],
                   approver: str, *, now: datetime | None = None,
                   ttl: timedelta = DEFAULT_TTL) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    problems = evidence_problems(report, intent)
    twin = report.get("twin") or {}
    if twin.get("sha256") != twin_now.get("sha256"):
        problems.append("twin baseline changed since the evidence was produced (stale)")
    try:
        age = now - _ts(report["started_at"])
        if age > MAX_EVIDENCE_AGE or age < -CLOCK_SKEW:
            problems.append(f"evidence is {age} old; re-verify (limit {MAX_EVIDENCE_AGE})")
    except (KeyError, ValueError):
        problems.append("evidence has no valid timestamp")
    if not approver or any(c.isspace() for c in approver):
        problems.append("approver identity must be a non-empty token without spaces")
    state = report.get("baseline_state") or {}
    devices = state.get("devices")
    if (not isinstance(devices, dict) or not devices
            or not all(isinstance(h, str) and _HEX64.match(h) for h in devices.values())
            or state.get("sha256") != state_digest(devices)):
        problems.append("evidence has no valid live-state baseline (re-verify with "
                        "NetProof 0.3 or later)")
    elif set(devices) != set(intent.managed_devices):
        problems.append("live-state baseline doesn't cover exactly the managed devices")
    if problems:
        raise ApprovalError(problems)
    return {
        "kind": KIND,
        "evidence_id": report["evidence_id"],
        "change_id": report["change"]["id"],
        "change_sha256": report["change"]["sha256"],
        "intent_sha256": intent.sha256,
        "twin_sha256": twin["sha256"],
        "state_sha256": state["sha256"],
        "state_devices": dict(devices),
        "verdict": PASS,
        "approver": approver,
        "approved_at": now.isoformat(timespec="seconds"),
        "expires_at": (now + ttl).isoformat(timespec="seconds"),
    }


def payload(approval: dict[str, Any]) -> bytes:
    body = {k: v for k, v in approval.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def _ssh_keygen(args: list[str], data: bytes) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(["ssh-keygen", "-Y", *args], input=data, capture_output=True,
                              timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApprovalError([f"ssh-keygen unavailable: {exc}"]) from exc


def sign(approval: dict[str, Any], key_path: str | Path) -> dict[str, Any]:
    """Sign with the approver's own SSH key (use an agent or hardware-backed key)."""
    proc = _ssh_keygen(["sign", "-f", str(key_path), "-n", NAMESPACE], payload(approval))
    if proc.returncode != 0 or b"BEGIN SSH SIGNATURE" not in proc.stdout:
        raise ApprovalError([f"signing failed: {proc.stderr.decode(errors='replace')[-300:]}"])
    return approval | {"signature": proc.stdout.decode()}


def signature_ok(approval: dict[str, Any], allowed_signers: str | Path) -> bool:
    sig = approval.get("signature")
    if not isinstance(sig, str) or not Path(allowed_signers).is_file():
        return False
    with tempfile.TemporaryDirectory() as tmp:
        sig_path = Path(tmp) / "approval.sig"
        sig_path.write_text(sig, encoding="utf-8")
        proc = _ssh_keygen(["verify", "-f", str(allowed_signers), "-I",
                            str(approval.get("approver", "")), "-n", NAMESPACE,
                            "-s", str(sig_path)], payload(approval))
    return proc.returncode == 0


def check_approval(approval: dict[str, Any], change_doc: dict[str, Any] | str, intent: Intent,
                   twin_now: dict[str, Any], allowed_signers: str | Path, *,
                   live_state: dict[str, Any] | None = None,
                   live_checks: list[dict[str, Any]] | None = None, used: set[str] | None = None,
                   now: datetime | None = None) -> list[str]:
    """Reasons the approval does NOT authorize this change now. Empty list = authorized.

    `live_state` is a fresh read-only snapshot of production (`lab.live_state`). It must
    equal the baseline the change was verified against: a compare-and-swap. Drift means the
    verdict no longer describes production; a change already applied means a replay.

    `live_checks` are the intent's control-plane checks evaluated on production now (read
    only). The PASS was observed on a baseline that met the intent, so it says nothing about
    a production network that doesn't: a link down, a session lost, a missing route. Same
    configuration, different state (D28)."""
    now = now or datetime.now(UTC)
    reasons: list[str] = []
    if approval.get("kind") != KIND or approval.get("verdict") != PASS:
        return ["not a NetProof approval of a PASS verdict"]
    if not signature_ok(approval, allowed_signers):
        reasons.append("signature invalid, or the signer isn't listed in the approvers file")
    try:
        change = parse_change(change_doc)
    except InvalidInput as exc:
        return [*reasons, f"change is invalid: {exc}"]
    if change.sha256 != approval.get("change_sha256") or change.id != approval.get("change_id"):
        reasons.append("change differs from the one that was approved")
    if intent.sha256 != approval.get("intent_sha256"):
        reasons.append("intent changed since approval (stale)")
    if twin_now.get("sha256") != approval.get("twin_sha256"):
        reasons.append("twin baseline changed since approval (stale)")
    approved_state = approval.get("state_devices")
    if not isinstance(approved_state, dict) or not approved_state:
        reasons.append("approval isn't bound to a live-state baseline")
    elif live_state is None:
        reasons.append("live state of production was not checked")
    else:
        live = live_state.get("devices") or {}
        for device in sorted(set(approved_state) | set(live)):
            if live.get(device) != approved_state.get(device):
                reasons.append(f"live state of {device} differs from the verified baseline "
                               "(drift, or the change is already applied)")
    if live_checks is None:
        reasons.append("operational state of production was not checked")
    elif not live_checks:
        reasons.append("no operational checks could be evaluated on production")
    else:
        for c in live_checks:
            if c.get("status") != "pass":
                why = (c.get("detail") or
                       f"expected {c.get('expected')}, observed {c.get('observed')}")
                reasons.append(f"production does not meet intent now: {c.get('gate')}/"
                               f"{c.get('name')} ({why})"[:300])
    try:
        if now >= _ts(approval["expires_at"]):
            reasons.append("approval expired")
        if _ts(approval["approved_at"]) > now + CLOCK_SKEW:
            reasons.append("approval is dated in the future")
    except (KeyError, ValueError):
        reasons.append("approval has invalid timestamps")
    if used is not None and approval_id(approval) in used:
        reasons.append("approval was already used (single use)")
    return reasons


def approval_id(approval: dict[str, Any]) -> str:
    return hashlib.sha256(payload(approval)).hexdigest()[:16]
