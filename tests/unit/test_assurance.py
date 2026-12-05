"""Assurance: authorization bound to live state, atomic single use, verifier provenance.

These tests attack weaknesses found in v0.2.0:
- single use relied on the audit log, so truncating its last line or deleting it re-enabled
  an approval, and two concurrent `authorize` calls could both pass the check;
- authorization never looked at the live network, so drift went unnoticed;
- any workflow on main could produce evidence that `approve` accepted.

Evidence and "production" come from the SYNTHETIC FakeLab. Keys are throwaway test keys.
"""

import shutil
import subprocess
import threading
from pathlib import Path

import pytest
from fakes import FakeLab

from netproof import approval as ap
from netproof import cli
from netproof.audit import consume
from netproof.checks import collect_control_plane, evaluate_control_plane
from netproof.cli import main
from netproof.lab import ContainerLab, live_state, normalize_running_config
from netproof.verify import verify

ROOT = Path(__file__).resolve().parents[2]
GOOD_PATH = ROOT / "changes" / "01-inbound-bogon-filter.yaml"
TWIN = ContainerLab(ROOT / "lab" / "netproof.clab.yml").fingerprint()
MANAGED = ["border", "r1", "r2"]

needs_ssh = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="needs ssh-keygen")


@pytest.fixture
def setup(intent, no_sleep, tmp_path, monkeypatch):
    """A PASS evidence file, a signed approval, an approvers file and a live 'production'."""
    from netproof.model import load_change
    report = verify(load_change(GOOD_PATH), intent, FakeLab(), evidence_dir=tmp_path / "ev")
    assert report["verdict"] == "PASS"
    key = tmp_path / "alice"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "alice", "-f",
                    str(key)], check=True, capture_output=True)
    signers = tmp_path / "approvers"
    signers.write_text('alice namespaces="netproof-approval" '
                       f'{key.with_suffix(".pub").read_text().strip()}\n')
    approval = ap.sign(ap.build_approval(report, intent, TWIN, "alice"), key)
    approval_file = tmp_path / "approval.json"
    approval_file.write_text(__import__("json").dumps(approval))
    prod = FakeLab()                                    # stands in for production
    monkeypatch.setattr(cli, "_production", lambda args, intent: (
        live_state(prod, MANAGED),
        [r.to_dict() for r in evaluate_control_plane(intent, collect_control_plane(prod, intent))]))
    return {"report": report, "approval": approval, "approval_file": approval_file,
            "signers": signers, "prod": prod, "audit": tmp_path / "audit.jsonl"}


def _authorize(s, *extra):
    return main(["--audit-log", str(s["audit"]), "authorize", str(GOOD_PATH),
                 str(s["approval_file"]), "--approvers", str(s["signers"]),
                 "--live-topology", "unused-in-tests", *extra])


# ---------------------------------------------------------------- live-state binding
def test_evidence_records_hashes_of_the_live_baseline(setup):
    state = setup["report"]["baseline_state"]
    assert sorted(state["devices"]) == MANAGED
    assert all(len(h) == 64 for h in state["devices"].values())
    assert "config" not in str(state)            # hashes only: real configs carry secrets


@needs_ssh
def test_authorized_when_production_matches_the_verified_baseline(setup):
    assert _authorize(setup) == 0


@needs_ssh
def test_drifted_production_is_refused_and_named(setup, capsys):
    setup["prod"].configs["border"] += "ip route 10.99.0.0/16 blackhole\n"   # out-of-band
    assert _authorize(setup) == 4
    out = capsys.readouterr().out
    assert "border" in out and "live" in out


@needs_ssh
def test_replay_after_the_change_was_applied_is_refused_without_any_ledger(setup):
    assert _authorize(setup) == 0
    for device, config in __import__("netproof.model", fromlist=["x"]).load_change(
            GOOD_PATH).devices.items():
        setup["prod"].frr_apply(device, config)          # the operator deploys it
    setup["audit"].unlink()                              # attacker wipes all local history
    shutil.rmtree(setup["audit"].parent / "consumed")
    assert _authorize(setup) == 4                        # compare-and-swap: state moved on


@needs_ssh
def test_live_state_unavailable_fails_closed(setup, monkeypatch):
    def broken(args, intent):
        raise cli.LabError("ssh to border timed out")
    monkeypatch.setattr(cli, "_production", broken)
    assert _authorize(setup) == 4


@needs_ssh
def test_operational_drift_is_refused_and_named(setup, capsys):
    """Same running config, different state: r1's backup link is down in production (D28).
    v0.3 authorized this: it compared configuration only."""
    setup["prod"].state["ospf"]["r1"]["neighbors"].pop("10.255.0.2")
    assert _authorize(setup) == 4
    assert "ospf/ospf-full-r1" in capsys.readouterr().out


@needs_ssh
def test_authorize_requires_a_live_state_check(setup):
    rc = main(["--audit-log", str(setup["audit"]), "authorize", str(GOOD_PATH),
               str(setup["approval_file"]), "--approvers", str(setup["signers"])])
    assert rc == 4


def test_evidence_without_live_baseline_cannot_be_approved(setup, intent):
    old = dict(setup["report"])
    old.pop("baseline_state")                            # v0.2.0 evidence has none
    with pytest.raises(ap.ApprovalError, match="live-state baseline"):
        ap.build_approval(old, intent, TWIN, "alice")


def test_running_config_normalization_keeps_meaning_and_drops_noise():
    raw = ("Building configuration...\n\nCurrent configuration:\n!\nfrr version 10.7.1\n"
           "hostname r1  \n!\ninterface eth1\n ip ospf cost 10\nexit\n!\nend\n")
    assert normalize_running_config(raw) == (
        "frr version 10.7.1\nhostname r1\ninterface eth1\n ip ospf cost 10\nexit\nend\n")


# ---------------------------------------------------------------- atomic single use
@needs_ssh
def test_reuse_refused_after_audit_tail_truncated(setup):
    assert _authorize(setup) == 0
    lines = setup["audit"].read_text().splitlines(keepends=True)
    setup["audit"].write_text("".join(lines[:-1]))       # chain still verifies
    assert _authorize(setup) == 4


@needs_ssh
def test_reuse_refused_after_audit_log_deleted(setup):
    assert _authorize(setup) == 0
    setup["audit"].unlink()
    assert _authorize(setup) == 4


def test_concurrent_consumption_succeeds_exactly_once(tmp_path):
    results: list[bool] = []
    barrier = threading.Barrier(16)

    def worker():
        barrier.wait()
        results.append(consume(tmp_path / "consumed", "abc123"))

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count(True) == 1


def test_consume_rejects_path_tricks(tmp_path):
    with pytest.raises(ValueError):
        consume(tmp_path, "../escape")


# ---------------------------------------------------------------- verifier provenance
def test_attestation_must_come_from_a_verifier_workflow(monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        ok = cmd[cmd.index("--signer-workflow") + 1].endswith("/proposal.yml")
        return subprocess.CompletedProcess(cmd, 0 if ok else 1, "", "")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    assert cli._attested("ev.json", "o/r", "refs/heads/main")
    pinned = [c[c.index("--signer-workflow") + 1] for c in calls]
    assert pinned == ["github.com/o/r/.github/workflows/ci.yml",
                      "github.com/o/r/.github/workflows/proposal.yml"]
    assert all(c[c.index("--source-ref") + 1] == "refs/heads/main" for c in calls)
    assert all("--deny-self-hosted-runners" in c for c in calls)


def test_attestation_from_any_other_workflow_is_refused(monkeypatch):
    monkeypatch.setattr(cli.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", ""))
    assert not cli._attested("ev.json", "o/r", "refs/heads/main")
