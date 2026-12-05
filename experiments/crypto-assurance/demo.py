"""Replay a synthetic approval signer cutover against attested, archived observations."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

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
KEY_TYPES = {"classical": "ssh-ed25519", "hybrid": "ssh-mldsa44-ed25519"}


def run(*args: str, data: bytes | None = None, check: bool = True):
    return subprocess.run(args, input=data, capture_output=True, timeout=60, check=check)


def load_report() -> dict:
    path = DIRECTORY / "source-evidence.json"
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != SOURCE_HASH:
        raise ValueError("source evidence digest does not match the release fixture")
    run("gh", "attestation", "verify", str(path), "--repo", REPO,
        "--signer-workflow", SOURCE_WORKFLOW, "--source-ref", "refs/heads/main",
        "--source-digest", BASE, "--deny-self-hosted-runners")
    return json.loads(source)


def signer_line(anchor: Path, key_type: str) -> bytes:
    # The fixture accepts one bare public key per file. The output bytes use OpenSSH syntax.
    lines = anchor.read_text(encoding="ascii").splitlines()
    fields = lines[0].split() if len(lines) == 1 else []
    if len(fields) < 2 or fields[0] != key_type:
        raise ValueError(f"{anchor.name} must contain exactly one {key_type} public key")
    return f'{APPROVER} namespaces="{approval.NAMESPACE}" {" ".join(fields[:2])}\n'.encode()


def provision_policies(trust: Path, tmp: Path) -> dict[str, Path]:
    classical = signer_line(trust / "classical.pub", KEY_TYPES["classical"])
    hybrid = signer_line(trust / "hybrid.pub", KEY_TYPES["hybrid"])
    policies = {"classical_only": classical, "overlap": classical + hybrid, "hybrid_only": hybrid}
    paths = {phase: tmp / f"{phase}.allowed" for phase in policies}
    for phase, lines in policies.items():
        paths[phase].write_bytes(lines)
    return paths


def sshsig_check(keygen: str, signed: dict, sig: Path, allowed: Path | None = None):
    sig.write_bytes(signed["signature"].encode("ascii"))
    mode = ["check-novalidate"] if allowed is None else [
        "verify", "-f", str(allowed), "-I", signed["approver"],
    ]
    return run(keygen, "-Y", *mode, "-n", approval.NAMESPACE, "-s", str(sig),
               data=approval.payload(signed), check=False)


def require_refusals(refusals: dict[str, list[str]], expected: dict[str, str]) -> None:
    for case, reason in expected.items():
        if len(refusals[case]) != 1 or reason not in refusals[case][0]:
            raise RuntimeError(f"unexpected result for {case}: {refusals[case]}")


def replay(report: dict, issuer: Path, trust: Path, legacy_keygen: str) -> dict:
    intent = load_intent(ROOT / "intent" / "intent.yaml")
    replay_time = datetime.fromisoformat(report["started_at"])
    twin = report["twin"]
    unsigned = approval.build_approval(report, intent, twin, APPROVER, now=replay_time)
    change = {field: value for field, value in report["change"].items() if field != "sha256"}
    state = report["baseline_state"]
    baseline = report["observation"]["baseline"]
    checks = [r.to_dict() for r in evaluate_control_plane(intent, baseline)]

    with tempfile.TemporaryDirectory(prefix="netproof-crypto-replay-") as directory:
        tmp = Path(directory)
        policies = provision_policies(trust, tmp)
        signed = {key: approval.sign(unsigned, issuer / key) for key in KEY_TYPES}
        classical, hybrid = signed["classical"], signed["hybrid"]
        sig = tmp / "approval.sig"

        def authorize(document, policy="hybrid_only", now=replay_time, used=None):
            return approval.check_approval(
                document, change, intent, twin, policies[policy], now=now, used=used,
                live_state=state, live_checks=checks,
            )

        modern = {
            phase: {key: not authorize(doc, phase) for key, doc in signed.items()}
            for phase in policies
        }
        if modern != {
            "classical_only": {"classical": True, "hybrid": False},
            "overlap": {"classical": True, "hybrid": True},
            "hybrid_only": {"classical": False, "hybrid": True},
        }:
            raise RuntimeError(f"unexpected modern cutover matrix: {modern}")

        legacy = {
            phase: {key: sshsig_check(legacy_keygen, doc, sig, allowed).returncode == 0
                    for key, doc in signed.items()}
            for phase, allowed in policies.items()
        }
        if not legacy["classical_only"]["classical"] or legacy["overlap"]["hybrid"]:
            raise RuntimeError(f"expected a legacy verifier without hybrid support: {legacy}")

        # A mathematically valid signature can still be refused by identity, policy or age.
        changed = hybrid | {"evidence_id": "edited-synthetic-id"}
        other = approval.sign(unsigned | {"approver": "unlisted-synthetic"}, issuer / "hybrid")
        integrity = {
            name: sshsig_check("ssh-keygen", doc, sig).returncode == 0
            for name, doc in {"classical": classical, "hybrid": hybrid,
                              "unlisted_principal": other, "edited_payload": changed}.items()
        }
        if integrity != {"classical": True, "hybrid": True,
                         "unlisted_principal": True, "edited_payload": False}:
            raise RuntimeError(f"unexpected integrity results: {integrity}")

        classical_id = approval.approval_id(classical)
        if approval.approval_id(hybrid) != classical_id:
            raise RuntimeError("re-signing an identical payload changed its approval ID")
        expiry = datetime.fromisoformat(unsigned["expires_at"])
        refusals = {
            "edited_payload": authorize(changed),
            "unlisted_principal": authorize(other),
            "classical_expired_during_overlap": authorize(classical, "overlap", now=expiry),
            "hybrid_after_classical_consumed": authorize(hybrid, used={classical_id}),
        }
        require_refusals(refusals, {
            "edited_payload": "signature invalid",
            "unlisted_principal": "signature invalid",
            "classical_expired_during_overlap": "approval expired",
            "hybrid_after_classical_consumed": "already used",
        })

    inventory = DIRECTORY / "inventory.cdx.json"
    return {
        "mode": "archived_synthetic_replay",
        "source_report": {"id": report["evidence_id"], "sha256": SOURCE_HASH, "commit": BASE,
                          "workflow": SOURCE_WORKFLOW, "ref": "refs/heads/main"},
        "inventory_sha256": hashlib.sha256(inventory.read_bytes()).hexdigest(),
        "replay_time": replay_time.isoformat(),
        "fresh_state_observed": False,
        "archived_baseline_check_count": len(checks),
        "integrity_only": integrity,
        "modern_archived_authorization": modern,
        "legacy_signature_verification_only": legacy,
        "same_approval_id_after_resigning": True,
        "refusals": refusals,
    }


def ssh_version(path: Path) -> str:
    return run(str(path), "-V").stderr.decode().strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--issuer", type=Path, required=True, help="disposable signing keys")
    parser.add_argument("--trust", type=Path, required=True, help="operator-pinned public keys")
    parser.add_argument("--legacy-ssh", type=Path, required=True, help="older ssh executable path")
    parser.add_argument("--out", type=Path, required=True, help="new unsigned JSON result file")
    args = parser.parse_args()
    try:
        issuer, trust, out = (path.resolve() for path in (args.issuer, args.trust, args.out))
        if issuer.is_relative_to(trust) or trust.is_relative_to(issuer):
            raise ValueError("issuer and operator trust directories must be separate")
        if out.is_relative_to(trust) or out.is_relative_to(issuer):
            raise ValueError("result must be outside the issuer and trust directories")
        modern_ssh, modern_keygen = shutil.which("ssh"), shutil.which("ssh-keygen")
        if (not modern_ssh or not modern_keygen
                or Path(modern_ssh).parent != Path(modern_keygen).parent):
            raise ValueError("put ssh and ssh-keygen from one modern OpenSSH installation on PATH")
        legacy_ssh = args.legacy_ssh.resolve()
        legacy_keygen = legacy_ssh.with_name(f"ssh-keygen{legacy_ssh.suffix}")
        versions = {"modern": ssh_version(Path(modern_ssh)), "legacy": ssh_version(legacy_ssh)}
        result = replay(load_report(), issuer, trust, str(legacy_keygen))
        with out.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(result | {"openssh": versions}, handle, sort_keys=True, indent=2)
            handle.write("\n")
    except subprocess.CalledProcessError as exc:
        parser.exit(1, f"verification tool failed ({exc.returncode}): "
                       f"{(exc.stderr or exc.stdout).decode(errors='replace').strip()}\n")
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"demo refused: {exc}\n")
    print(f"Unsigned replay observations saved to {out}")


if __name__ == "__main__":
    main()
