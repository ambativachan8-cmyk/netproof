"""Crypto-agility probe for NetProof approvals (research/crypto/README.md).

Question: can NetProof v0.4.0's approval check use a post-quantum hybrid signature without
any code change, and what does it cost? Approvals are SSHSIG signatures made and checked by
`ssh-keygen -Y` (src/netproof/approval.py); the algorithm comes from the approver's key and
the allowed-signers file, not from NetProof. This script signs one approval payload with
each key type the local ssh-keygen supports, runs NetProof's own `signature_ok` on it,
repeats three refusal checks, and measures sizes and times. Separately, it measures the raw
primitives (Ed25519, ML-DSA-44/65/87) with `cryptography`, where available.

Nothing here is used by NetProof. Throwaway keys only, generated in a temporary directory.
"""

from __future__ import annotations

import base64
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from netproof import approval as ap

ROUNDS = 20
APPROVAL = {   # shape of a real approval (approval.build_approval); values are synthetic
    "kind": ap.KIND, "change_id": "07-prepend-repair", "change_sha256": "a" * 64,
    "intent_sha256": "b" * 64, "twin_sha256": "c" * 64, "state_sha256": "d" * 64,
    "evidence_id": "07-prepend-repair-aaaaaaaaaaaa-20261205T000000Z",
    "approver": "demo-approver", "approved_at": "2026-12-05T00:00:00+00:00",
    "expires_at": "2026-12-06T00:00:00+00:00",
}


def _ms(samples: list[float]) -> float:
    return round(statistics.median(samples) * 1000, 2)


def ssh_version() -> str:
    p = subprocess.run(["ssh", "-V"], capture_output=True, text=True)
    return (p.stderr or p.stdout).strip()


def keygen(tmp: Path, ktype: str, name: str) -> tuple[Path, str] | None:
    key = tmp / f"{name}-{ktype}"
    p = subprocess.run(["ssh-keygen", "-q", "-t", ktype, "-N", "", "-C", name, "-f", str(key)],
                       capture_output=True, text=True)
    if p.returncode != 0:
        return None
    return key, key.with_suffix(".pub").read_text().strip()


def probe_ssh(ktype: str) -> dict:
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        made = keygen(tmp, ktype, "demo-approver")
        if made is None:
            return {"key_type": ktype, "supported": False}
        key, pub = made
        signers = tmp / "approvers"
        signers.write_text(f'demo-approver namespaces="{ap.NAMESPACE}" {pub}\n')
        sign_t, verify_t = [], []
        signed = None
        for _ in range(ROUNDS):
            t0 = time.perf_counter()
            signed = ap.sign(dict(APPROVAL), key)
            sign_t.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            ok = ap.signature_ok(signed, signers)
            verify_t.append(time.perf_counter() - t0)
            assert ok, "valid signature refused"
        armored = signed["signature"]
        blob = base64.b64decode("".join(armored.strip().splitlines()[1:-1]))
        # Refusals: a one-token edit, a signer not in the file, a key of another type.
        edited = signed | {"change_sha256": "e" + signed["change_sha256"][1:]}
        other_key, _ = keygen(tmp, ktype, "intruder")
        intruder = ap.sign(dict(APPROVAL), other_key)
        ed_key, ed_pub = keygen(tmp, "ed25519", "ed-approver")
        ed_only = tmp / "ed-approvers"
        ed_only.write_text(f'demo-approver namespaces="{ap.NAMESPACE}" {ed_pub}\n')
        return {
            "key_type": ktype, "supported": True,
            "public_key_line_bytes": len(pub),
            "sshsig_blob_bytes": len(blob), "armored_signature_bytes": len(armored),
            "approval_json_bytes": len(json.dumps(signed)),
            "sign_ms_median": _ms(sign_t), "verify_ms_median": _ms(verify_t),
            "accepts_valid": True,
            "refuses_one_token_edit": not ap.signature_ok(edited, signers),
            "refuses_unlisted_signer": not ap.signature_ok(intruder, signers),
            "refuses_other_algorithm_key": not ap.signature_ok(signed, ed_only)
            if ktype != "ed25519" else None,
        }


def probe_primitives() -> list[dict]:
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519, mldsa
    except ImportError:
        return []
    msg = ap.payload(APPROVAL)
    kinds = [("Ed25519", ed25519.Ed25519PrivateKey)]
    kinds += [(f"ML-DSA-{n}", getattr(mldsa, f"MLDSA{n}PrivateKey")) for n in (44, 65, 87)]
    out = []
    for name, cls in kinds:
        sk = cls.generate()
        pk = sk.public_key()
        s_t, v_t = [], []
        for _ in range(ROUNDS * 10):
            t0 = time.perf_counter()
            sig = sk.sign(msg)
            s_t.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            pk.verify(sig, msg)
            v_t.append(time.perf_counter() - t0)
        from cryptography.hazmat.primitives import serialization as ser
        raw = pk.public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
        out.append({"algorithm": name, "public_key_bytes": len(raw), "signature_bytes": len(sig),
                    "sign_ms_median": _ms(s_t), "verify_ms_median": _ms(v_t)})
    return out


def main() -> int:
    types = sys.argv[1:] or ["ed25519", "mldsa44-ed25519"]
    try:
        import cryptography
        crypto_version = cryptography.__version__
    except ImportError:
        crypto_version = None
    result = {
        "platform": platform.platform(), "python": platform.python_version(),
        "openssh": ssh_version(), "cryptography": crypto_version,
        "rounds": ROUNDS, "ssh": [probe_ssh(t) for t in types],
        "primitives": probe_primitives(),
    }
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
