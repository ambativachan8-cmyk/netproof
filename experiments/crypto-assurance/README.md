# Rotate a NetProof approval signer across OpenSSH versions

This synthetic replay tests an Ed25519 to ML-DSA-44 + Ed25519 cutover for one approval
principal. It uses NetProof v0.4.0's existing approval and authorization code and an
archived FRR twin report from release CI. The checked-in [cutover result](recorded/cutover.json)
is an unsigned local observation. The independent provenance check applies to the release
report and its GitHub Actions identity. [Release CI](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47535965371)

## Reproduce

Use Python 3.11+, GitHub CLI with read access to the attestation, and two OpenSSH
installations. Put a hybrid-capable `ssh` and `ssh-keygen` first on `PATH`. Pass the path
to an older `ssh` with its sibling `ssh-keygen`. The measured test used MSYS2 OpenSSH
10.6p2 and Git for Windows OpenSSH 10.2p1 on the same Windows host. Equivalent installations
can run the replay. Validate actual signature compatibility before deploying. [OpenSSH release notes](https://www.openssh.org/releasenotes.html) · [MSYS2 package](https://packages.msys2.org/packages/openssh?repo=msys&variant=x86_64)

For the exact Windows setup, the older executables came from Git for Windows
`2.53.0.windows.2`. The newer executables and their runtime came from these MSYS2 x86-64
archives. `ssh.exe`, `ssh-keygen.exe`, `msys-2.0.dll` and `msys-crypto-4.dll` were kept in
one private tools directory, first on the replay's `PATH`.

| MSYS2 archive | SHA-256 |
|---|---|
| `openssh-10.6p2-3-x86_64.pkg.tar.zst` | `e985cb85e42bf11d41bc5d1eb1ceced07e2d4f34214a31d94770107735769566` |
| `msys2-runtime-3.6.12-1-x86_64.pkg.tar.zst` | `c0dbaa624e29be6d08cf5c65609dca6c749431109e4572bf446a3ca9b4c4fd7c` |
| `libopenssl-4.1.1-2-x86_64.pkg.tar.zst` | `e232866ef266293ad0ec35e8281a783a91edba95427395454b21405d5615b361` |

From the repository root, install NetProof and make disposable signing keys as the fixture
issuer. In a real rotation, the issuer presents key fingerprints over an authenticated
channel, and the operator checks them and pins the public keys in verifier-owned storage.
The local copy below simulates that separate provisioning step. The replay reads the
operator's public-key directory and derives the temporary OpenSSH allowed-signers files
from it. The output contains results and report digests only.

```bash
python -m pip install -e '.[dev]'
fixture=$(mktemp -d)
mkdir "$fixture/issuer" "$fixture/operator-trust"
ssh-keygen -q -t ed25519 -N '' -f "$fixture/issuer/classical"
ssh-keygen -q -t mldsa44-ed25519 -N '' -f "$fixture/issuer/hybrid"
ssh-keygen -lf "$fixture/issuer/classical.pub"
ssh-keygen -lf "$fixture/issuer/hybrid.pub"
# Operator pins these disposable public keys after checking their fingerprints.
cp "$fixture/issuer/classical.pub" "$fixture/issuer/hybrid.pub" "$fixture/operator-trust/"
legacy_ssh='/absolute/path/to/older/bin/ssh'
# On the test host: legacy_ssh='C:/Program Files/Git/usr/bin/ssh.exe'
python experiments/crypto-assurance/demo.py \
  --issuer "$fixture/issuer" --trust "$fixture/operator-trust" \
  --legacy-ssh "$legacy_ssh" --out "$fixture/cutover.json"
cat "$fixture/cutover.json"
python -m pytest -q tests experiments/crypto-assurance/test_demo.py
ruff check src tests experiments/crypto-assurance
```

Compare the resulting matrix with the recorded result. Dispose of the fixture directory after
the run. The release evidence digest and source identity can also be verified directly:

```bash
gh attestation verify experiments/crypto-assurance/source-evidence.json \
  --repo ambativachan8-cmyk/netproof \
  --signer-workflow ambativachan8-cmyk/netproof/.github/workflows/ci.yml \
  --source-ref refs/heads/main --source-digest e91e13e54ec87e58e5b0e04309048f73f8a582e4 \
  --deny-self-hosted-runners
```

### What the verifier checks

| Requirement | Check and observation |
|---|---|
| Evidence integrity and provenance | A pinned SHA-256 must match the archived report bytes. GitHub CLI verifies the attestation for that artifact, workflow, ref, commit and runner. Editing report bytes fails the digest check. |
| Approval payload integrity | OpenSSH `check-novalidate` checks the signature against the embedded key and namespace. An edited approval fails. A correctly signed approval using an unlisted principal passes this integrity check. |
| Authorized signer identity | NetProof requires the principal and key to match the operator-derived allowed-signers file. The unlisted principal and a valid signature from a different key under the expected principal are refused. |
| Approved signature algorithm | The cutover policy is built from one pinned `ssh-mldsa44-ed25519` public key for the demo principal. The provisioning check rejects a classical key or multiple keys in that input. OpenSSH validates the key and signature. The Ed25519 approval has sound integrity with its own key and is refused under hybrid-only policy. |

The replay sets `fresh_state_observed` to `false`. Its clock is frozen at the report's
capture time. The running-state hashes and nine baseline checks come from the same archived
report and satisfy the replay's state preconditions by construction. The modern matrix uses
`check_approval` with those preconditions. The legacy matrix checks SSHSIG compatibility
only. The release's separate live FRR integration test passed across actual lab state changes.
The cutover does not consume an approval or run a router command.
[Release live authorization job](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47535965371/job/145723470831)

## What happens during a mixed-version rotation

| Verifier and policy | Ed25519 | Hybrid |
|---|---|---|
| 10.6p2, classical only | Accept | Refuse |
| 10.6p2, overlap | Accept | Accept |
| 10.6p2, hybrid only | Refuse | Accept |
| 10.2p1, classical only or overlap | Accept | Refuse |
| 10.2p1, hybrid only | Refuse | Refuse |

1. Inventory the signer, every verifier and their configured signing and verification keys.
   Upgrade and test the issuer and every verifier before relying on hybrid approvals.
   The measured 10.2p1 build lists hybrid SSH key exchange and still cannot verify this
   hybrid approval signature. Check the actual signature path rather than a KEX listing.
2. If overlap is needed, give it a deadline. An unexpired, unused classical approval
   continues to authorize during overlap on the modern verifier. The expiry case in the
   replay is refused even with both keys present. Drain or reissue pending approvals against
   freshly verified state, and preserve the consumption ledger. Re-signing identical bytes
   leaves the approval ID unchanged. The check refused a hybrid approval after the same
   payload had been marked consumed under the classical key.
3. Distribute the hybrid-only policy from operator-controlled configuration. Confirm that
   every verifier observes the intended policy before relying on classical-key refusal.
   Keep archival signer history separate from the active allowlist. Restoring the classical
   line would restore reliance on the classical key for any approval that still meets the
   other authorization checks.

### Preserved signature measurements

| Profile | Approval JSON | Armored SSHSIG | Median sign | Median verify |
|---|---:|---:|---:|---:|
| Ed25519 | 1,248 B | 314 B | 53.24 ms | 64.46 ms |
| ML-DSA-44 + Ed25519 | 6,386 B | 5,381 B | 51.14 ms | 76.46 ms |

These are the original 20-round Windows medians from `9989733`, including OpenSSH process
startup and the temporary verification signature file. The cutover replay keeps them as
historical observations. The independent Linux probe uses a smaller fixture and a different
runtime. [Preserved measurements](recorded/measurements.json) · [Linux CI probe](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537343043)

## Inventory and scope

The schema-validated [CycloneDX 1.7 inventory](inventory.cdx.json) identifies the two
applications depending on the approval signature and the candidate's two components. The
original proposal fields are exactly the output of dependency lookups in that inventory.
The demo uses the dependency graph and explicit operator policy directly. Finding
undocumented crypto uses or interpreting ambiguous vendor migration constraints could be
useful model tasks, but would need independent labels and a scanner or rules baseline.
There is no evidence of model value on this task, so the model step has been retired.
[CycloneDX CBOM](https://cyclonedx.org/capabilities/cbom/) · [cdxgen discovery](https://github.com/cdxgen/cdxgen/blob/master/docs/ADVANCED.md) · [CBOMkit](https://github.com/cbomkit/cbomkit)

| Trust path | Remaining dependency |
|---|---|
| Network correctness | Twin fidelity, scope, evaluators and fresh observations |
| Approval and operational authorization | Key custody, pinned principals, policy distribution, verifier version, clock and per-host consumption |
| Release evidence provenance | GitHub Actions identity, Sigstore trust roots and archival policy. The verified release evidence uses an ECDSA P-256 leaf. |
| Audit and content integrity | Custody and external anchoring of the trusted audit head, plus retention of evidence bytes |
| Remote key establishment | The twin uses local Docker exec and vtysh. A future adapter would need separate negotiation and endpoint-authentication evidence. |

ML-DSA is standardized in FIPS 204. The SSH composite signature format remains an IETF
working-group draft. RFC 10042 is **Informational** and describes SSH hybrid ML-KEM key
exchange. These have different security roles. The measured assurance is limited to the
approval migration. [FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) · [IETF composite draft](https://datatracker.ietf.org/doc/draft-ietf-sshm-composite-sigs/) · [RFC 10042](https://datatracker.ietf.org/doc/rfc10042/)

## Handoff to Claude

Review `8d25bd0867e0fa32c8531b2b91af67b219379437` against baseline
`9989733cce84cef504b89394d22a4af935c4edb1`. The lineage retains the original measurements and
the [independent PR #4 review](PR4-REVIEW.md). The active demo drops the bundled trust anchor
and receipt signature, removes the duplicate proposal step, labels archive-derived state,
reverts the shared state note, and measures both overlap and cutover on two verifier versions.
A second run with newly provisioned keys reproduced the result JSON byte for byte. Local
verification completed with 275 tests passed, 46 live-lab skips, and Ruff clean. The cutover
matrix is a local result. Release CI supplies the separate live-state verification.
Use the reproduction above for independent review, then reconcile project state in the owning
workstream if appropriate.
