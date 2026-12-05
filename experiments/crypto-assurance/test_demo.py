import shutil
import subprocess

import pytest
from demo import APPROVER, KEY_TYPES, load_report, provision_policies, signer_line, sshsig_check

from netproof import approval


def test_archive_integrity_is_required_before_attestation(tmp_path, monkeypatch):
    import demo

    source = demo.DIRECTORY / "source-evidence.json"
    (tmp_path / source.name).write_bytes(source.read_bytes() + b"\n")
    monkeypatch.setattr(demo, "DIRECTORY", tmp_path)
    with pytest.raises(ValueError, match="source evidence digest"):
        load_report()


def test_cutover_policy_contains_only_hybrid_anchor(tmp_path):
    trust = tmp_path / "operator-trust"
    trust.mkdir()
    (trust / "classical.pub").write_text("ssh-ed25519 classical\n", encoding="ascii")
    (trust / "hybrid.pub").write_text("ssh-mldsa44-ed25519 hybrid\n", encoding="ascii")
    paths = provision_policies(trust, tmp_path)
    classical = f'{APPROVER} namespaces="{approval.NAMESPACE}" ssh-ed25519 classical\n'
    hybrid = f'{APPROVER} namespaces="{approval.NAMESPACE}" ssh-mldsa44-ed25519 hybrid\n'
    assert paths["classical_only"].read_text(encoding="ascii") == classical
    assert paths["overlap"].read_text(encoding="ascii") == classical + hybrid
    assert paths["hybrid_only"].read_text(encoding="ascii") == hybrid


@pytest.mark.parametrize("anchor_text", [
    "ssh-ed25519 classical\n",
    "ssh-mldsa44-ed25519 hybrid\nssh-ed25519 extra\n",
])
def test_hybrid_anchor_input_refuses_classical_or_multiple_keys(tmp_path, anchor_text):
    anchor = tmp_path / "hybrid.pub"
    anchor.write_text(anchor_text, encoding="ascii")
    with pytest.raises(ValueError, match="exactly one ssh-mldsa44-ed25519 public key"):
        signer_line(anchor, KEY_TYPES["hybrid"])


def test_valid_signature_with_expected_principal_requires_pinned_key(tmp_path):
    keygen = shutil.which("ssh-keygen")
    if keygen is None:
        pytest.skip("OpenSSH ssh-keygen is required for the signature check")
    pinned = tmp_path / "pinned"
    other = tmp_path / "other"
    for key in (pinned, other):
        subprocess.run([keygen, "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
    allowed = tmp_path / "operator.allowed"
    allowed.write_bytes(signer_line(pinned.with_suffix(".pub"), KEY_TYPES["classical"]))

    body = {"approver": APPROVER, "evidence_id": "disposable-fixture"}
    valid = approval.sign(body, pinned)
    unpinned = approval.sign(body, other)
    sig = tmp_path / "verification.sig"
    assert sshsig_check(keygen, valid, sig).returncode == 0
    assert sshsig_check(keygen, unpinned, sig).returncode == 0
    assert sshsig_check(keygen, valid | {"evidence_id": "edited"}, sig).returncode != 0
    assert approval.signature_ok(valid, allowed)
    assert not approval.signature_ok(unpinned, allowed)
