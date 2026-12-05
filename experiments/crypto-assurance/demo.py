"""Synthetic, offline authorization replay with a GitHub-verified input report."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from time import perf_counter

from netproof import approval
from netproof.checks import evaluate_control_plane
from netproof.model import load_intent

DIRECTORY = Path(__file__).resolve().parent
ROOT = DIRECTORY.parents[1]
REPO = "ambativachan8-cmyk/netproof"
BASE = "e91e13e54ec87e58e5b0e04309048f73f8a582e4"
SOURCE_HASH = "8cc34b939e96fde6a7e557996e9568865ad7dd02206682099d989893e7e6dec7"
SOURCE_WORKFLOW = f"{REPO}/.github/workflows/ci.yml"
APPROVER = "synthetic-approver"
EVIDENCE_SIGNER = "synthetic-evidence"
EVIDENCE_NAMESPACE = "netproof-crypto-demo"
HYBRID = "mldsa44-ed25519"
ROUNDS = 20


def run(*args: str, data: bytes | None = None, check: bool = True):
    return subprocess.run(args, input=data, capture_output=True, timeout=60, check=check)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(record: dict) -> bytes:
    return (json.dumps(record, sort_keys=True, indent=2) + "\n").encode("utf-8")


def check_proposal(plan: dict, inventory: dict) -> None:
    # Scope is a local policy choice, independent of the model and inventory producer.
    components = {row["bom-ref"]: row for row in inventory["components"]}
    dependencies = {row["ref"]: set(row["dependsOn"]) for row in inventory["dependencies"]}
    baseline, candidate = "approval-signature", "hybrid-approval"
    consumers = sorted(
        ref for ref, deps in dependencies.items()
        if baseline in deps and components[ref]["type"] == "application"
    )
    expected = {
        "asset": baseline, "from": components[baseline]["name"], "to": candidate,
        "consumers": consumers, "candidate_components": sorted(dependencies[candidate]),
    }
    if plan != expected:
        raise ValueError("proposal does not match the approval migration and its dependencies")


def demo_key(tmp: Path, label: str, key_type: str, identity: str, namespace: str):
    key = tmp / label
    run("ssh-keygen", "-q", "-t", key_type, "-N", "", "-C", "disposable-demo", "-f", str(key))
    pub = key.with_suffix(".pub").read_text(encoding="ascii").split()[:2]
    if pub[0] != f"ssh-{key_type}":
        raise RuntimeError(f"expected ssh-{key_type}, generated {pub[0]}")
    allowed = key.with_suffix(".allowed")
    allowed.write_bytes(f'{identity} namespaces="{namespace}" {" ".join(pub)}\n'.encode())
    return key, allowed


def measure_signatures(unsigned, key, allowed):
    sign_times, verify_times = [], []
    for _ in range(ROUNDS):
        start = perf_counter()
        signed = approval.sign(unsigned, key)
        signed_at = perf_counter()
        if not approval.signature_ok(signed, allowed):
            raise RuntimeError("approval signature failed to verify with its own key")
        sign_times.append((signed_at - start) * 1000)
        verify_times.append((perf_counter() - signed_at) * 1000)
    return signed, {
        "approval_bytes": len(encode(signed)),
        "signature_bytes": len(signed["signature"].encode()),
        "sign_ms_median": round(median(sign_times), 2),
        "verify_ms_median": round(median(verify_times), 2),
    }


def signature_matches(data, sig_file, allowed):
    return run(
        "ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", EVIDENCE_SIGNER,
        "-n", EVIDENCE_NAMESPACE, "-s", str(sig_file), data=data, check=False,
    ).returncode == 0


def demo(proposal_path: Path, output: Path) -> None:
    proposal_bytes = proposal_path.read_bytes()
    plan = json.loads(proposal_bytes)
    bom_bytes = (DIRECTORY / "inventory.cdx.json").read_bytes()
    check_proposal(plan, json.loads(bom_bytes))
    ssh, keygen = shutil.which("ssh"), shutil.which("ssh-keygen")
    if not ssh or not keygen or Path(ssh).parent != Path(keygen).parent:
        raise ValueError("put ssh and ssh-keygen from one OpenSSH installation first on PATH")
    ssh_version = run("ssh", "-V").stderr.decode().strip()
    source_path = DIRECTORY / "source-evidence.json"
    source_bytes = source_path.read_bytes()
    if digest(source_bytes) != SOURCE_HASH:
        raise ValueError("source evidence digest does not match the release fixture")
    run("gh", "attestation", "verify", str(source_path), "--repo", REPO,
        "--signer-workflow", SOURCE_WORKFLOW, "--source-ref", "refs/heads/main",
        "--source-digest", BASE, "--deny-self-hosted-runners")

    report = json.loads(source_bytes)
    intent = load_intent(ROOT / "intent" / "intent.yaml")
    replay_time = datetime.fromisoformat(report["started_at"])
    twin = report["twin"]
    unsigned = approval.build_approval(report, intent, twin, APPROVER, now=replay_time)
    change = {field: value for field, value in report["change"].items() if field != "sha256"}
    state = report["baseline_state"]
    baseline = report["observation"]["baseline"]
    checks = [r.to_dict() for r in evaluate_control_plane(intent, baseline)]

    with tempfile.TemporaryDirectory(prefix="netproof-crypto-demo-") as key_dir:
        tmp = Path(key_dir)
        old_key, old_allowed = demo_key(tmp, "old", "ed25519", APPROVER, approval.NAMESPACE)
        new_key, new_allowed = demo_key(tmp, "hybrid", HYBRID, APPROVER, approval.NAMESPACE)
        old, old_metrics = measure_signatures(unsigned, old_key, old_allowed)
        new, new_metrics = measure_signatures(unsigned, new_key, new_allowed)

        def authorize(signed, allowed=new_allowed, live_checks=checks, now=replay_time):
            return approval.check_approval(signed, change, intent, twin, allowed,
                                           live_state=state, live_checks=live_checks, now=now)

        refusals = {
            "classical_under_hybrid_policy": authorize(old),
            "hybrid_under_classical_policy": authorize(new, old_allowed),
            "signed_payload_changed": authorize(new | {"evidence_id": "altered"}),
            "missing_operational_checks": authorize(new, live_checks=[]),
            "expired": authorize(new, now=replay_time + timedelta(hours=24)),
        }
        expected_reasons = {
            "classical_under_hybrid_policy": "signature invalid",
            "hybrid_under_classical_policy": "signature invalid",
            "signed_payload_changed": "signature invalid",
            "missing_operational_checks": "no operational checks",
            "expired": "approval expired",
        }
        if authorize(old, old_allowed) or authorize(new):
            raise RuntimeError("a valid approval was refused under its own policy")
        for case, reason in expected_reasons.items():
            if len(refusals[case]) != 1 or reason not in refusals[case][0]:
                raise RuntimeError(f"unexpected authorization result for {case}: {refusals[case]}")

        evidence_key, evidence_allowed = demo_key(
            tmp, "evidence", HYBRID, EVIDENCE_SIGNER, EVIDENCE_NAMESPACE,
        )
        artifacts = {
            "approval.json": encode(new),
            "approval.allowed": new_allowed.read_bytes(),
        }
        receipt = encode({
            "kind": "synthetic-netproof-crypto-assurance-replay/v1",
            "source_evidence": {
                "sha256": SOURCE_HASH, "source_commit": BASE, "workflow": SOURCE_WORKFLOW,
                "ref": "refs/heads/main", "github_attestation_verified": True,
                "id": report["evidence_id"], "network_verdict_replayed": report["verdict"],
            },
            "inventory_sha256": digest(bom_bytes), "proposal_sha256": digest(proposal_bytes),
            "validated_proposal": plan,
            "authorization": {
                "replay_time": replay_time.isoformat(), "operational_checks": len(checks),
                "classical_accepted": True, "hybrid_accepted": True, "refusals": refusals,
            },
            "measurements": {
                "openssh": ssh_version, "rounds": ROUNDS,
                "ed25519": old_metrics, HYBRID: new_metrics,
            },
            "sha256": {name: digest(data) for name, data in artifacts.items()},
        })
        signature = run("ssh-keygen", "-Y", "sign", "-f", str(evidence_key), "-n",
                        EVIDENCE_NAMESPACE, data=receipt).stdout
        sig_file = tmp / "receipt.sig"
        sig_file.write_bytes(signature)
        if not signature_matches(receipt, sig_file, evidence_allowed):
            raise RuntimeError("receipt signature did not verify")
        if signature_matches(receipt + b"\n", sig_file, evidence_allowed):
            raise RuntimeError("receipt verifier accepted edited bytes")

        # A fresh output directory keeps results from different runs from mixing.
        output.mkdir()
        for name, data in (artifacts | {
            "receipt.json": receipt, "receipt.sig": signature,
            "receipt.allowed": evidence_allowed.read_bytes(),
        }).items():
            (output / name).write_bytes(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal", type=Path, default=DIRECTORY / "proposal.json")
    parser.add_argument("--out", required=True, type=Path, help="new output directory")
    args = parser.parse_args()
    try:
        demo(args.proposal, args.out)
    except subprocess.CalledProcessError as exc:
        parser.exit(1, f"verification tool failed ({exc.returncode}): "
                       f"{(exc.stderr or exc.stdout).decode(errors='replace').strip()}\n")
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"demo refused: {exc}\n")
    print(f"Synthetic receipt and public verification material saved to {args.out}")


if __name__ == "__main__":
    main()
