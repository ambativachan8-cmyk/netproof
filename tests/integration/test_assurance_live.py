"""Authorization bound to live state, on real FRR.

A second, independently deployed lab plays "production" (synthetic, same configs). The
twin verifies change 01, a THROWAWAY demo key approves it, and `netproof authorize` is run
against production's running config:

  drift (out-of-band edit)          -> refused, device named
  link down, config unchanged       -> refused, failing intent check named (D28)
  drift reverted                    -> authorized
  same approval again               -> refused (single use)
  change deployed; ledger and audit
  log wiped; same approval again    -> refused (production moved on: compare-and-swap)

NetProof has no apply path. The test itself plays the operator who deploys to production.
The step results are written to the evidence directory (attested by CI).
"""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from netproof.checks import baseline_healthy, wait_for_convergence
from netproof.cli import main
from netproof.lab import ContainerLab, LabError, live_state
from netproof.model import load_change, load_intent
from netproof.verify import verify

pytestmark = pytest.mark.lab
ROOT = Path(__file__).resolve().parents[2]
TWIN = ROOT / "lab" / "netproof.clab.yml"
PROD = ROOT / "lab" / "prod.clab.yml"            # generated, git-ignored
CHANGE = ROOT / "changes" / "01-inbound-bogon-filter.yaml"
EVIDENCE = Path(os.environ.get("NETPROOF_EVIDENCE_DIR", ROOT / "evidence"))


def _wait_for_configs(lab, devices, timeout=90):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return live_state(lab, devices)
        except LabError:
            if time.monotonic() > deadline:
                raise
            time.sleep(3)


@pytest.fixture
def production():
    doc = yaml.safe_load(TWIN.read_text(encoding="utf-8"))
    doc["name"] = "netproof-prod"
    PROD.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    prod = ContainerLab(PROD)
    prod.deploy(isolate=False)      # "production" keeps its name: authorize reads it by name
    try:
        yield prod
    finally:
        prod.destroy()
        PROD.unlink()


def test_authorization_is_bound_to_live_production_state(production, tmp_path):
    intent = load_intent(ROOT / "intent" / "intent.yaml")
    managed = intent.managed_devices
    steps: list[dict] = []
    prod_state = _wait_for_configs(production, managed)

    report = verify(load_change(CHANGE), intent, ContainerLab(TWIN),
                    evidence_dir=tmp_path / "ev")
    assert report["verdict"] == "PASS", report["summary"]
    # Two labs booted independently from the same configs show the same running config:
    # the hash is a usable identity for "what is running".
    assert prod_state == report["baseline_state"]

    key = tmp_path / "demo-approver"                  # THROWAWAY key, never a real person
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C",
                    "demo-approver (throwaway)", "-f", str(key)], check=True)
    signers = tmp_path / "approvers"
    signers.write_text('demo-approver namespaces="netproof-approval" '
                       f'{key.with_suffix(".pub").read_text().strip()}\n')
    audit = tmp_path / "audit" / "audit.jsonl"
    evidence_file = tmp_path / "ev" / f"{report['evidence_id']}.json"
    assert main(["--audit-log", str(audit), "approve", str(evidence_file), "--identity",
                 "demo-approver", "--key", str(key), "--allow-unattested",
                 "--out", str(tmp_path)]) == 0
    approval = tmp_path / f"{report['evidence_id']}.approval.json"

    def authorize(step):
        rc = main(["--audit-log", str(audit), "authorize", str(CHANGE), str(approval),
                   "--approvers", str(signers), "--live-topology", str(PROD)])
        steps.append({"step": step, "exit_code": rc,
                      "live_state_sha256": live_state(production, managed)["sha256"]})
        return rc

    production.frr_apply("r1", "interface eth3\n description drifted-out-of-band\n")
    assert authorize("out-of-band edit on r1 (drift)") == 4
    production.frr_apply("r1", "interface eth3\n description lan-h1\n")
    assert live_state(production, managed) == prod_state

    # Operational drift (D28): the backup link r1-r2 goes down in production. The running
    # config is unchanged, so v0.3 authorized here; the live intent checks refuse it.
    rc, out = production.exec("r1", ["ip", "link", "set", "eth2", "down"])
    assert rc == 0, out
    assert wait_for_convergence(production, intent, min_settle=5) is not None
    assert live_state(production, managed) == prod_state          # same config ...
    assert authorize("r1-r2 link down in production (operational drift)") == 4
    rc, out = production.exec("r1", ["ip", "link", "set", "eth2", "up"])
    assert rc == 0, out
    assert wait_for_convergence(production, intent, min_settle=5, timeout=120,
                                until=lambda o: baseline_healthy(intent, o)) is not None
    assert authorize("drift reverted") == 0
    assert authorize("same approval again") == 4

    for device, config in load_change(CHANGE).devices.items():
        production.frr_apply(device, config)          # the operator deploys the change
    shutil.rmtree(audit.parent)                       # attacker wipes ledger and audit log
    assert authorize("replay after deploy, with ledger and audit log wiped") == 4

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "assurance-live-state.json").write_text(json.dumps({
        "what": "authorize against a second (synthetic) lab playing production; "
                "throwaway demo-approver key; exit 0 = authorized, 4 = refused",
        "evidence_id": report["evidence_id"],
        "verified_baseline_state": report["baseline_state"],
        "production_state_at_start": prod_state,
        "steps": steps}, indent=2), encoding="utf-8")
