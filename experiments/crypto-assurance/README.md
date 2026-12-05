# Approval signer migration on NetProof v0.4.0

The experiment answers an operational question: **Can an operator replace an Ed25519 approval
signer with an OpenSSH ML-DSA-44 + Ed25519 signer while keeping NetProof's existing authorization
checks and refusing approvals under the old key?** The replay uses a real synthetic edge-twin
PASS report from the v0.4.0 release. The candidate changes the disposable approval signer's
trust configuration. The underlying network change remains the one verified by release CI.

## Reproduce

From the repository root, use Python 3.11+, NetProof's existing Python dependencies, GitHub CLI
with read access to the source attestation, and OpenSSH 10.6p2 or later with `ssh` and `ssh-keygen`
from one installation first on `PATH`. Run in a shell with `python` and `gh` available.

```bash
python -m pip install -e .
mkdir -p evidence
python experiments/crypto-assurance/demo.py --out evidence/crypto-assurance-replay
```

The output directory must be new. Each run uses
different disposable keys and timings. The demo makes one read-only GitHub provenance request.
Temporary signing keys are created outside the output and cleaned up on exit. Repeat the
recorded Codex analysis with the following prompt and check the resulting JSON with `--proposal`.

> Given `inventory.cdx.json`, propose the single approval-signature migration that can be
> evaluated with NetProof v0.4.0. Return JSON containing `asset`, `from` (the baseline algorithm
> name), `to` (the candidate `bom-ref`), `consumers` (sorted directly affected application
> `bom-ref`s), and `candidate_components` (sorted component `bom-ref`s). Use inventory facts
> only. Omit commands, rollout claims and changes to other trust paths.

[`proposal.json`](proposal.json) is the Codex-produced answer. The evaluator reconstructs the
expected fields from the checked-in inventory and restricts the target to the approval profile.
An incomplete consumer list was refused before provenance verification or signing. No model is
called at replay time. This is one assisted proposal and a deterministic acceptance check.

The demo pins the SHA-256 of [`source-evidence.json`](source-evidence.json), its `ci.yml` workflow,
`refs/heads/main`, a GitHub-hosted runner and source commit
`e91e13e54ec87e58e5b0e04309048f73f8a582e4`. `build_approval` re-evaluates the report and policy.
`check_approval` uses the attested baseline running-state hashes and nine re-derived baseline
control-plane checks. The clock is held at capture time to replay a historical approval. This
provides deterministic authorization at that snapshot. Fresh state, rollout and the CLI's
atomic consumption of an approval are exercised separately by NetProof's existing live tests.
[Release CI run 47535965371](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47535965371)

### Verify the saved result

```bash
cd experiments/crypto-assurance
ssh-keygen -Y verify -f recorded/receipt.allowed -I synthetic-evidence \
  -n netproof-crypto-demo -s recorded/receipt.sig < recorded/receipt.json
gh attestation verify source-evidence.json --repo ambativachan8-cmyk/netproof \
  --signer-workflow ambativachan8-cmyk/netproof/.github/workflows/ci.yml \
  --source-ref refs/heads/main --source-digest e91e13e54ec87e58e5b0e04309048f73f8a582e4 \
  --deny-self-hosted-runners
```

The receipt lists SHA-256 digests of the approval, its allowed-signers file, the source report,
the inventory and the proposal. Compare those digests after verifying the receipt signature.
The checked-in receipt key is a fixture anchor. In an operational system the verifier would
obtain its trust anchor independently of the evidence producer. The GitHub attestation covers
the source report and uses its own GitHub/Sigstore trust chain. The separately signed receipt
covers the local migration replay. Changing the receipt bytes caused signature verification
to fail.

### Observed compatibility and overhead

| Profile | Approval JSON | Armored SSHSIG | Median sign | Median verify |
|---|---:|---:|---:|---:|
| Ed25519 | 1,248 B | 314 B | 53.24 ms | 64.46 ms |
| ML-DSA-44 + Ed25519 | 6,386 B | 5,381 B | 51.14 ms | 76.46 ms |

20 rounds per profile on Windows with portable MSYS2 OpenSSH 10.6p2 and OpenSSL 4.1.1.
Timing includes subprocess startup and, for verification, the temporary signature file.
These medians describe this machine and sample. PR #4's Linux runner measured 4.26/4.61 ms
for Ed25519 and 7.36/5.50 ms for hybrid signing/verification over its smaller fixture.
The newer toolchain verified both profiles. The installed Git for Windows OpenSSH 10.2p1
refused the recorded hybrid approval. With the hybrid-only signer file active, old Ed25519
approvals for that principal stopped authorizing. A rollout has to account for outstanding
approvals and every verifier installation. Restoring the old signer file restores reliance on
the old key. The modified payload, expired approval and missing operational checks were also
refused. [Recorded receipt](recorded/receipt.json) · [PR #4 Linux probe](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537343043)

## Inventory and trust dependencies

[`inventory.cdx.json`](inventory.cdx.json) is a manually sourced, schema-validated CycloneDX 1.7
CBOM for these paths. The `approval-signature` node models the synthetic Ed25519 baseline.
The release delegates actual algorithm choice to the configured signer's key.

| Path | Enforced by | Migration gap or dependency |
|---|---|---|
| Network correctness | FRR twin observations, frozen intent, deterministic checks | Twin fidelity, topology coverage, evaluator accuracy, observation freshness |
| Approval and operational authorization | OpenSSH SSHSIG in `netproof-approval`, operator-controlled keys and allowlist, intent/twin/change/live-state checks, expiry and single use | Modern OpenSSH on issuers and all verifiers, key custody, policy distribution, clock, per-host consumption, archived signer history |
| Evidence provenance | GitHub Actions OIDC, workflow ACLs and GitHub-hosted runner, DSSE/SLSA, Sigstore signing and transparency | The verified release leaf is ECDSA P-256 with an ECDSA/SHA-384 certificate signature. Public Sigstore PQ deployment was not confirmed. Long-lived verification depends on independently managed trust roots, transparency and archival policy. |
| Audit and content integrity | SHA-256 digests and local hash chain | Custody and external anchoring of the trusted head, plus retention of evidence bytes |
| Management key establishment and endpoint authentication | Current run path uses local Docker exec/vtysh | A future remote adapter needs separate proof of negotiated KEX, host authentication, client authorization and policy enforcement. |

[CycloneDX CBOM](https://cyclonedx.org/capabilities/cbom/) · [CycloneDX 1.7 schema](https://github.com/CycloneDX/specification/blob/1.7/schema/bom-1.7.schema.json) · [GitHub attestation verification](https://cli.github.com/manual/gh_attestation_verify) · [Sigstore algorithm policy](https://github.com/sigstore/sigstore/blob/main/POLICY.md)

## Scope decisions and reuse

- **Use inventory as input.** cdxgen offers crypto discovery and CycloneDX export. CBOMkit
  supports CBOM ingestion and analysis. Both are Apache-2.0. The CycloneDX Python library is
  also Apache-2.0
  and supports 1.7. The hand-authored fixture validates against the official schema, so the
  program needs no new package. The engineering contribution is verifying a proposed consumer
  migration against actual approval behavior. Existing scanners can feed future inventories.
  [cdxgen](https://github.com/cdxgen/cdxgen/blob/master/docs/ADVANCED.md) · [CBOMkit](https://github.com/cbomkit/cbomkit) · [CycloneDX Python library](https://github.com/CycloneDX/cyclonedx-python-lib)
- **Reuse OpenSSH.** FIPS 204 standardizes ML-DSA. The SSH composite format remains IETF
  working-group draft -01. OpenSSH portable supplies the complete SSHSIG implementation under
  permissive component licenses. OpenSSL 3.5 (Apache-2.0) and liboqs (MIT project code, separate
  component licenses) offer PQ primitives. The Python demo delegates those operations to OpenSSH.
  [FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) · [IETF SSH composite draft](https://datatracker.ietf.org/doc/draft-ietf-sshm-composite-sigs/) · [OpenSSH license](https://github.com/openssh/openssh-portable/blob/master/LICENCE) · [OpenSSL 3.5](https://openssl-library.org/post/2025-04-08-openssl-35-final-release/) · [liboqs license](https://github.com/open-quantum-safe/liboqs/blob/main/LICENSE.txt)
- **Defer the remote connection.** RFC 10042 specifies SSH ML-KEM hybrid KEX, including
  `mlkem768x25519-sha256`. FIPS 203 covers ML-KEM. The algorithm appeared in OpenSSH 10.2p1
  and 10.6p2 client capability listings.
  A standalone handshake would exercise OpenSSH alone because the release's twin uses no remote
  SSH or gNMI path. The demo's result covers approval signatures. The highest-value follow-up is an
  independent operator-controlled signer rotation using imported inventory, a verifier fleet and
  separate archival trust. A future management adapter can supply negotiation evidence.
  [RFC 10042](https://www.rfc-editor.org/info/rfc10042) · [FIPS 203](https://csrc.nist.gov/pubs/fips/203/final) · [gNMI](https://github.com/openconfig/gnmi)

The migration follows the separation of policy, algorithm selection and compatibility described
in [RFC 7696](https://www.rfc-editor.org/rfc/rfc7696) and [NIST CSWP 39upd1](https://doi.org/10.6028/NIST.CSWP.39-upd1).
