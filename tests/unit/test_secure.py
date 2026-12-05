"""Approvals, stale-state protection and the audit log, attacked on purpose.

Evidence comes from the SYNTHETIC FakeLab. Keys are throwaway test keys generated per run;
no real approver key is involved.
"""

import copy
import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeLab

from netproof import approval as ap
from netproof.audit import AuditError, AuditLog
from netproof.cli import main
from netproof.lab import ContainerLab
from netproof.model import load_change, load_intent
from netproof.verify import verify

ROOT = Path(__file__).resolve().parents[2]
GOOD_PATH = ROOT / "changes" / "01-inbound-bogon-filter.yaml"
GOOD = load_change(GOOD_PATH)
LEAK = load_change(ROOT / "changes" / "02-transit-route-leak.yaml")
TWIN = ContainerLab(ROOT / "lab" / "netproof.clab.yml").fingerprint()

needs_ssh = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="needs ssh-keygen")


def _keypair(tmp_path, name):
    key = tmp_path / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)],
                   check=True, capture_output=True)
    return key, key.with_suffix(".pub").read_text().strip()


@pytest.fixture
def signer(tmp_path):
    key, pub = _keypair(tmp_path, "alice")
    signers = tmp_path / "approvers"
    signers.write_text(f'alice namespaces="netproof-approval" {pub}\n')
    return key, signers


@pytest.fixture
def pass_report(intent, no_sleep, tmp_path):
    report = verify(GOOD, intent, FakeLab(), evidence_dir=tmp_path / "ev")
    assert report["verdict"] == "PASS"
    return report


def _approve(report, intent, key, **kw):
    return ap.sign(ap.build_approval(report, intent, TWIN, "alice", **kw), key)


# ---------------------------------------------------------------- issuing an approval
@needs_ssh
def test_approve_then_authorize_once(intent, pass_report, signer, tmp_path):
    key, signers = signer
    approval = _approve(pass_report, intent, key)
    live = pass_report["baseline_state"]            # production still matches the baseline
    healthy = _live_checks(intent, pass_report)     # ... and meets the intent right now
    assert ap.check_approval(approval, GOOD_PATH.read_text(), intent, TWIN, signers,
                             live_state=live, live_checks=healthy) == []
    log = AuditLog(tmp_path / "audit.jsonl")
    log.append("authorization-granted", actor="test", approval_id=ap.approval_id(approval))
    again = ap.check_approval(approval, GOOD_PATH.read_text(), intent, TWIN, signers,
                              live_state=live, live_checks=healthy, used=log.used_approvals())
    assert again == ["approval was already used (single use)"]


def _live_checks(intent, report, *, link_down=False):
    """Production's control-plane checks, from the verified baseline's observation (a
    synthetic stand-in for a live read). link_down: r1's backup link is down in production,
    so r1 holds one OSPF adjacency, not two. Its running config is unchanged."""
    from netproof.checks import evaluate_control_plane

    obs = json.loads(json.dumps(report["observation"]["baseline"]))
    if link_down:
        obs["ospf_neighbors"]["r1"]["neighbors"].pop("10.255.0.2")
    return [r.to_dict() for r in evaluate_control_plane(intent, obs)]


@needs_ssh
def test_operational_drift_is_refused_with_the_config_unchanged(intent, pass_report, signer):
    key, signers = signer
    approval = _approve(pass_report, intent, key)
    reasons = ap.check_approval(approval, GOOD_PATH.read_text(), intent, TWIN, signers,
                                live_state=pass_report["baseline_state"],
                                live_checks=_live_checks(intent, pass_report, link_down=True))
    assert reasons == ["production does not meet intent now: ospf/ospf-full-r1 "
                       "(expected 2, observed 1)"]


@needs_ssh
def test_unchecked_operational_state_is_refused(intent, pass_report, signer):
    key, signers = signer
    approval = _approve(pass_report, intent, key)
    for checks, reason in [(None, "operational state of production was not checked"),
                           ([], "no operational checks could be evaluated on production")]:
        assert ap.check_approval(approval, GOOD_PATH.read_text(), intent, TWIN, signers,
                                 live_state=pass_report["baseline_state"],
                                 live_checks=checks) == [reason]


def test_block_evidence_cannot_be_approved(intent, no_sleep, tmp_path):
    report = verify(LEAK, intent, FakeLab(after="leak"), evidence_dir=tmp_path)
    with pytest.raises(ap.ApprovalError, match="not PASS"):
        ap.build_approval(report, intent, TWIN, "alice")


def test_edited_verdict_is_caught_by_re_evaluation(intent, no_sleep, tmp_path):
    report = verify(LEAK, intent, FakeLab(after="leak"), evidence_dir=tmp_path)
    forged = copy.deepcopy(report)
    forged["verdict"] = "PASS"
    for r in forged["results"]:
        r["status"] = "pass"                        # a thorough forger edits results too
    with pytest.raises(ap.ApprovalError) as exc:
        ap.build_approval(forged, intent, TWIN, "alice")
    assert any("re-evaluation" in r for r in exc.value.reasons)


def test_evidence_with_swapped_config_is_caught(intent, pass_report):
    forged = copy.deepcopy(pass_report)
    forged["change"]["devices"]["border"] += "route-map ISP-OUT permit 20\n"   # sha kept
    with pytest.raises(ap.ApprovalError, match="sha256"):
        ap.build_approval(forged, intent, TWIN, "alice")


def test_stale_evidence_is_refused(intent, pass_report):
    later = datetime.now(UTC) + timedelta(hours=25)
    with pytest.raises(ap.ApprovalError, match="re-verify"):
        ap.build_approval(pass_report, intent, TWIN, "alice", now=later)


def test_evidence_from_another_twin_is_refused(intent, pass_report):
    with pytest.raises(ap.ApprovalError, match="twin baseline changed"):
        ap.build_approval(pass_report, intent, TWIN | {"sha256": "f" * 64}, "alice")


def test_evidence_from_another_intent_is_refused(pass_report, tmp_path):
    other = tmp_path / "intent.yaml"
    other.write_text((ROOT / "intent" / "intent.yaml").read_text() + "\n# edited\n")
    with pytest.raises(ap.ApprovalError, match="different intent"):
        ap.build_approval(pass_report, load_intent(other), TWIN, "alice")


# ---------------------------------------------------------------- using an approval
@needs_ssh
@pytest.mark.parametrize("attack,reason", [
    ("edit-change", "change differs"),
    ("edit-intent", "intent changed"),
    ("edit-twin", "twin baseline changed"),
    ("expired", "approval expired"),
    ("extend-expiry", "signature invalid"),
    ("swap-change-hash", "signature invalid"),
    ("unknown-signer", "signature invalid"),
    ("no-signature", "signature invalid"),
])
def test_approval_attacks_refused(attack, reason, intent, pass_report, signer, tmp_path):
    key, signers = signer
    approval = _approve(pass_report, intent, key)
    change_text, use_intent, twin, now = GOOD_PATH.read_text(), intent, TWIN, None
    if attack == "edit-change":
        change_text = change_text.replace("seq 100 permit 0.0.0.0/0 le 24",
                                          "seq 100 permit 0.0.0.0/0 le 32")
    elif attack == "edit-intent":
        p = tmp_path / "intent.yaml"
        p.write_text((ROOT / "intent" / "intent.yaml").read_text() + "\n# edited\n")
        use_intent = load_intent(p)
    elif attack == "edit-twin":
        twin = TWIN | {"sha256": "e" * 64}
    elif attack == "expired":
        now = datetime.now(UTC) + timedelta(hours=25)
    elif attack == "extend-expiry":
        approval["expires_at"] = "2099-01-01T00:00:00+00:00"
    elif attack == "swap-change-hash":
        approval["change_sha256"] = LEAK.sha256
        approval["change_id"] = LEAK.id
        change_text = (ROOT / "changes" / "02-transit-route-leak.yaml").read_text()
    elif attack == "unknown-signer":
        mallory, _ = _keypair(tmp_path, "mallory")
        approval = _approve(pass_report, intent, mallory)
    elif attack == "no-signature":
        approval.pop("signature")
    reasons = ap.check_approval(approval, change_text, use_intent, twin, signers, now=now,
                                live_state=pass_report["baseline_state"])
    assert any(reason in r for r in reasons), reasons


@needs_ssh
def test_signer_must_be_the_named_approver(intent, pass_report, signer, tmp_path):
    key, signers = signer
    bob_key, bob_pub = _keypair(tmp_path, "bob")
    signers.write_text(signers.read_text() + f'bob namespaces="netproof-approval" {bob_pub}\n')
    approval = ap.sign(ap.build_approval(pass_report, intent, TWIN, "alice"), bob_key)
    reasons = ap.check_approval(approval, GOOD_PATH.read_text(), intent, TWIN, signers)
    assert any("signature invalid" in r for r in reasons)    # bob can't sign as alice


def test_cli_refuses_unattested_evidence_by_default(pass_report, tmp_path):
    ev = tmp_path / "ev" / f"{pass_report['evidence_id']}.json"
    rc = main(["--audit-log", str(tmp_path / "a.jsonl"), "approve", str(ev),
               "--identity", "alice", "--key", "unused"])
    assert rc == 4


def test_cli_requires_attestation_from_main(pass_report, tmp_path, monkeypatch):
    from netproof import cli
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 1, "", "no matching attestation")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    ev = tmp_path / "ev" / f"{pass_report['evidence_id']}.json"
    rc = main(["--audit-log", str(tmp_path / "a.jsonl"), "approve", str(ev), "--identity",
               "alice", "--key", "unused", "--provenance-repo", "o/r"])
    assert rc == 4
    cmd = seen["cmd"]
    assert cmd[:3] == ["gh", "attestation", "verify"]
    assert cmd[cmd.index("--repo") + 1] == "o/r"
    assert cmd[cmd.index("--source-ref") + 1] == "refs/heads/main"


def test_repo_approvers_file_lists_nobody_yet():
    lines = (ROOT / "intent" / "approvers").read_text().splitlines()
    assert all(not ln.strip() or ln.startswith("#") for ln in lines)


# ---------------------------------------------------------------- audit log
def test_audit_chain_detects_edit_delete_and_reorder(tmp_path):
    log = AuditLog(tmp_path / "audit.jsonl")
    for n in range(4):
        log.append("verified", actor="test", n=n)
    assert log.verify_chain() == []
    lines = log.path.read_text().splitlines()

    edited = [json.loads(x) for x in lines]
    edited[1]["data"]["n"] = 99
    log.path.write_text("\n".join(json.dumps(e) for e in edited) + "\n")
    assert any("modified" in p for p in log.verify_chain())

    log.path.write_text("\n".join(lines[:1] + lines[2:]) + "\n")          # delete entry 2
    assert log.verify_chain()
    log.path.write_text("\n".join([lines[1], lines[0], *lines[2:]]) + "\n")  # reorder
    assert log.verify_chain()

    with pytest.raises(AuditError):
        log.append("authorization-granted", actor="test")                  # fail closed


def test_mcp_has_no_approval_or_apply_tool():
    pytest.importorskip("mcp")
    import asyncio

    from mcp.client.client import Client

    from netproof import mcp_server

    async def names():
        async with Client(mcp_server.server) as client:
            return {t.name for t in (await client.list_tools()).tools}

    tools = asyncio.run(names())
    assert not {t for t in tools if any(w in t for w in ("approve", "authori", "apply", "sign"))}
