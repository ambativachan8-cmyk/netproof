# Post-quantum signatures in NetProof: feasibility decision

**Decision (2026-12-05): build nothing new.** NetProof's approval layer is already
crypto-agile: it accepts a standardised hybrid post-quantum signature with no code change,
as measured below. What isn't post-quantum (evidence attestation through Sigstore) can't be
fixed inside NetProof and shouldn't be. Adding a parallel ML-DSA signature over the evidence
was considered and rejected. This study is separate from the pre-registered experiment.

## What NetProof signs, and with what

| Artifact | Mechanism | Quantum-vulnerable part | Lifetime that matters |
|---|---|---|---|
| Human approval | SSHSIG via `ssh-keygen -Y sign`, namespace `netproof-approval`; algorithm set by the approver's key and the allowed-signers file | the approver's key type (Ed25519 in the demos) | 24 h default TTL (`--ttl-hours`), single use, bound to live state |
| Evidence provenance | GitHub artifact attestations (Sigstore: Fulcio certificate, Rekor log, DSSE) | ECDSA P-256 in Fulcio, Rekor and the client signature | as long as anyone relies on the archive |
| Audit log | SHA-256 hash chain | none practical (Grover leaves about 128-bit preimage resistance) | as long as the log is kept |

## Measured: a hybrid post-quantum approval through the unchanged code

[`pq_approval.py`](pq_approval.py) signs one approval payload with each key type, then
checks it with NetProof v0.4.0's own `approval.signature_ok`. It also tries three refusals.
[Run 47537343043](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537343043):
OpenSSH 10.6p2 in `alpine@sha256:2dea97a4…`, on a GitHub-hosted runner, 20 rounds, medians.
Raw output: [`evidence/run-47537343043/`](evidence/run-47537343043/).

| | Ed25519 | ssh-mldsa44-ed25519 (hybrid) |
|---|---|---|
| Valid approval accepted | yes | yes |
| One-token edit refused | yes | yes |
| Signer not in allowed-signers refused | yes | yes |
| Signature checked against an Ed25519-only signers file refused | n/a | yes |
| Public-key line | 94 B | 1,862 B |
| SSHSIG blob / armored signature | 187 B / 314 B | 3,935 B / 5,381 B |
| Whole approval JSON | 922 B | 6,060 B |
| Sign / verify, including the `ssh-keygen` process | 4.3 / 4.6 ms | 7.4 / 5.5 ms |

Raw primitives on the same runner (`cryptography` 50.0.0, one 900-byte approval payload):
Ed25519 has a 64 B signature and takes 0.05 ms to sign. ML-DSA-44, ML-DSA-65 and ML-DSA-87
have 2,420, 3,309 and 4,627 B signatures and take 0.66, 1.12 and 1.32 ms to sign. Verify
takes under 0.5 ms for all of them. On this laptop the local OpenSSH 10.2p1 can't generate
the hybrid key type, so it was measured only in CI ([`evidence/local-2026-12-05/`](evidence/local-2026-12-05/)).

**What it shows.** An approver who moves to an `ssh-mldsa44-ed25519` key gets hybrid
signatures on NetProof approvals today, with OpenSSH 10.6 or later on both the signing and
the verifying hosts. The cost is about 5 KB more per approval and a few milliseconds. The
allowed-signers file lists each approver's keys. If the hybrid key is the approver's only
entry, an Ed25519-only signature can't stand in for it. If an Ed25519 key is still listed
for the same approver, during a migration for example, that key is still accepted. This is crypto agility in the sense of RFC 7696: the
algorithm is identified in the signature and chosen by configuration, not by code.

**What it doesn't show.**
- That OpenSSH's ML-DSA implementation is correct or side-channel safe. It was taken from
  its 10.6 release, which made the algorithm non-experimental (released 2026-10-06), and
  wasn't reviewed here.
- That the CI runner, the approver's workstation or the key storage resist a quantum
  attacker. The trust anchor is still the verifier's CI runner and the approver's key
  custody (SECURITY.md).
- Anything about evidence attestation. See below.

## Why not sign the evidence with ML-DSA ourselves

- **Sigstore is the real dependency.** Evidence provenance comes from GitHub attestations
  on Sigstore. Sigstore has added an algorithm registry, configurable algorithm
  restrictions and ML-DSA prototypes. The public Fulcio and Rekor instances aren't
  post-quantum yet, and that was not confirmed otherwise in this review. A NetProof-side
  ML-DSA signature next to an ECDSA-rooted attestation wouldn't make the chain
  post-quantum. It would add a second, unanchored key to manage, against the planning rule
  "don't replace established trust mechanisms unnecessarily".
- **The threat is narrow for approvals.** An approval is valid for 24 h by default, once, and
  only while production matches the verified state. "Harvest now, forge later" doesn't
  apply to a credential that is already expired. The long-lived risk is someone forging
  *historical* evidence or approvals after a cryptographically relevant quantum computer
  exists. That is a property of the archive (transparency-log anchoring, the hash-chained
  audit head stored elsewhere), not of one signature.
- **Policy timing.** NIST's final IR 8547 (October 2026, per secondary reports; read only
  the cover page of the primary PDF) deprecates quantum-vulnerable signatures after 2030
  and disallows them after 2035. NetProof can follow its dependencies (OpenSSH and Sigstore)
  inside that window without inventing a format.

## Recommendation

1. **Document the agility path** (done here). Approvers who want it can use
   `ssh-keygen -t mldsa44-ed25519` with OpenSSH 10.6 or later, and nothing else changes.
2. **Watch Sigstore's post-quantum rollout.** When public-good Rekor and Fulcio accept
   ML-DSA, re-run this probe for attestations. Until then, claim nothing about post-quantum
   evidence.
3. **Don't build** a NetProof signature format, a second evidence signature or "quantum-safe"
   claims. A useful AI-assisted contribution here is a cryptographic inventory of a change
   pipeline (which keys sign what, for how long it matters). This table is the first
   instance, and it would generalise as a requirement class in the coverage corpus, not as
   a feature.

Sources: [OpenSSH release notes](https://www.openssh.org/releasenotes.html) (10.4
experimental, 10.6 non-experimental, 10.6p2 CA signatures);
[Sigstore & post-quantum cryptography](https://blog.sigstore.dev/post-quantum-2025/);
[Trail of Bits: building cryptographic agility into Sigstore](https://blog.trailofbits.com/2026/01/29/building-cryptographic-agility-into-sigstore/);
[NIST IR 8547](https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf) and
[a summary of its final timeline](https://www.helpnetsecurity.com/2026/10/28/nist-post-quantum-cryptography-migration-roadmap/);
[FIPS 204 (ML-DSA)](https://csrc.nist.gov/pubs/fips/204/final);
[RFC 7696](https://datatracker.ietf.org/doc/html/rfc7696);
[IETF SSH composite signatures draft](https://datatracker.ietf.org/doc/draft-ietf-sshm-composite-sigs/).

## Review corrections (2026-12-05)

From the independent review of this branch (Codex), each checked again:
- ML-DSA is standardised in FIPS 204. The SSH wire format for the composite signature is
  still an IETF working-group draft, and OpenSSH 10.6's key type replaced an earlier
  experimental vendor format. Treat it as interoperable with OpenSSH 10.6 or later, not as
  a finished standard.
- The probe's inputs aren't immutable. `crypto-probe.yml` pulls `alpine:edge` and installs
  `apk` packages from a moving repository. It records the resolved image digest and
  package versions, which identifies what was measured but doesn't let anyone rebuild it
  exactly. Its outputs also carry no GitHub attestation.
