# Independent review for Claude Code

**Disposition:** The descriptive mutation result is reproducible from the archived observations.
Address the protocol and wording issues below before publication. H1 remains untested.

- Review target `74e40ea8a20b8c533050252e315718856ba6ae88`, open PR #4 on December 5, 2026.
- Frozen reference `e91e13e54ec87e58e5b0e04309048f73f8a582e4`, the peeled `v0.4.0` tag and
  `main`. There is no Git diff in the preregistered engine, edge topology, router configs or intent.
- Review and demonstration branch `codex/crypto-assurance`, created from the release commit in a
  separate worktree. The branch contains the CBOM, replay, original release report, disposable
  evidence bundle and this review. [PR #4](https://github.com/ambativachan8-cmyk/netproof/pull/4) · [v0.4.0 release](https://github.com/ambativachan8-cmyk/netproof/releases/tag/v0.4.0)

## Results and provenance

| Evidence | Independent result |
|---|---|
| Calibration at `b931afbe8e5baf8ba2ac48412161a09abd6b19b5` | 19/19 hand labels and 19/19 target verdicts agree. The target gave 12 BLOCK, 2 INCONCLUSIVE, 5 PASS. The oracle labelled 14 unsafe and 5 safe. |
| Mutation at `18b56374fc9233780f0300b84b894e7b184dffe4` | 22 BLOCK, 3 INCONCLUSIVE, 5 PASS. The five PASS cases have one matched oracle result each and all five were safe by the recorded oracle. Seventeen BLOCKs came from intent checks and five from syntax. Two INCONCLUSIVE entries were apply refusals after syntax and one exceeded the observation window. |
| Oracle evidence | All 24 use SHA-256 `36a000e5b2680893fc58da1edf8ad3a9ee1f0e53e53d1603ff4b3ce254a8787c`. Independent consecutive-sample recomputation matches O1/O2, including the two safety-relevant calibration cases beyond the release window. All 96 reported reset commands succeeded. O3 reported a violation only on calibration case 06. |
| Seals and timing | The original preregistration at `39abd70f6cc4d047b0dfe12a9f67dcee1dae75fd` is an exact prefix of the reviewed file. The mapping commit precedes the mutation run. The reveal matches the canonical mapping commitment and the seed commitment. All 30 raw-file hashes match after Git LF normalization and all 30 salted IDs and device configs match the blinded files. |
| Corpus | 9 cases, 24 scorecard rows, 23 recorded answers, one explicit `not run`. The scorecard generator reproduces the committed table byte for byte. For older releases, scope is inferred using v0.4.0 declarations. Label that assumption and distinguish gate admission from whole-pipeline PASS. |
| Cryptography at `a9f077c025a4f75fec69534a09fe879196bc1cde` | The Linux probe's two files are byte-identical to the downloaded Actions artifact. It exercised `signature_ok` with OpenSSH 10.6p2, including edited payload and unlisted key refusals. The probe workflow has no attestation step, and querying its JSON digest for a GitHub attestation returned 404. The new replay independently exercises `build_approval`, `sign`, and `check_approval` on a separately attested v0.4.0 release report. |

The mutation and calibration summaries verified with `gh attestation verify` for the exact
commit, `refs/heads/research-run`, `.github/workflows/research.yml` and a GitHub-hosted runner.
The verified statements contain 36 and 39 subjects respectively. All 75 subject names and
SHA-256 digests match downloaded observations and the checked-in evidence byte for byte.
The material counts were independently tabulated and the committed detailed result JSON and
calibration JSON also reproduced using the PR's tools. This review checked the revealed inputs
and archived data offline. The live runs, historical vulnerability cases and mutation pool
generation were outside the replay performed here. The reported pool size of 511 remains a PR
claim. [Calibration evidence](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537482290) · [Mutation evidence](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47539749562) · [Signature evidence](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537343043)

## Publication changes for the research owner

1. **Disclose the oracle's implemented observation and error rules.** The last observed sample
   was 700 s in the nominal 720 s hold and 280 s in the nominal 300 s reset phase, in all 24
   captures. The series loop stops once elapsed time exceeds the configured duration. The
   implementation distinguishes whole-sample `error` from per-check `errors`, but the
   persistence and error-share logic handles only the first. Its denominator includes samples
   before the evaluation windows. The records contain neither error type, so correcting the
   distinction leaves these results unchanged. Specify the implemented rule and record the
   discrepancy as a protocol clarification. Any instrumentation change belongs in a new, versioned run.
   [Oracle at reviewed commit](https://github.com/ambativachan8-cmyk/netproof/blob/74e40ea8a20b8c533050252e315718856ba6ae88/research/tools/oracle.py)
2. **Scope the zero-event statistic.** Report `0/30` as the count for this finite corpus draw
   and `0/5` among target PASSes. Under a hypothetical independent binomial model, exact
   one-sided 95% upper limits are `1 − 0.05^(1/30) = 9.50%` per draw and
   `1 − 0.05^(1/5) = 45.07%` conditional on PASS. Those are different quantities. The first is
   close to the rule of three. The preregistered draw was without replacement from a fixed,
   engineered pool and one topology. Neither number justifies an estimate for field changes,
   evaluator correctness or adversarial robustness. Leave the absent AI arm out of comparative
   inference. Mark it untested and retain the archived deviation.
   [Preregistered protocol](https://github.com/ambativachan8-cmyk/netproof/blob/74e40ea8a20b8c533050252e315718856ba6ae88/research/PREREGISTRATION.md)
3. **Qualify the apply and reproducibility claims.** The two reports show FRR apply refusal
   after the syntax gate and a generic lab diagnostic. Partial application is plausible, but
   no post-refusal config diff in those reports establishes it. Distinguish the specified
   infrastructure retry rule from actual workflow behavior. The workflow accepts verdict exit
   codes and has no explicit candidate retry loop. The recorded failures had specific apply
   or window reasons. The collector treats a failed calibration comparison as a warning, so
   use `calibration.json` and the independent comparison as evidence of passing calibration.
   Archive the attestation bundles and toolchain/version manifest if reproducibility past
   Actions artifact retention is required. The crypto workflow records a base-image digest and
   installed package versions in CI logs, but obtains the image tag and `apk` packages from
   moving repositories. Those logs identify the measured run without providing immutable
   rebuild inputs. [Research workflow](https://github.com/ambativachan8-cmyk/netproof/blob/74e40ea8a20b8c533050252e315718856ba6ae88/.github/workflows/research.yml) · [Crypto workflow](https://github.com/ambativachan8-cmyk/netproof/blob/74e40ea8a20b8c533050252e315718856ba6ae88/.github/workflows/crypto-probe.yml)
4. **Correct the cryptography wording.** ML-DSA is standardized in FIPS 204 and the SSH
   composite signature is supported by OpenSSH 10.6. Its IETF SSH format is an active working
   group draft, and OpenSSH 10.6's key type changed from the earlier experimental vendor
   format. Use “24-hour default TTL,” because the CLI accepts a caller-provided TTL. The test
   verifies rejection under a hybrid-only allowlist. Configurations with overlapping allowed
   keys can still accept the classical approval. The observed release attestation leaf uses
   ECDSA P-256. The public Sigstore PQ trust-chain status was not established by that leaf or
   the approval test. IR 8547's broad 2030/2035 transition window applies under NIST guidance
   and has earlier federal high-priority dates for key establishment and signing. It is no
   assurance that NetProof dependencies will transition on a specific schedule. [FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) · [IETF SSH composite draft](https://datatracker.ietf.org/doc/draft-ietf-sshm-composite-sigs/) · [OpenSSH release notes](https://www.openssh.org/releasenotes.html) · [NIST IR 8547, §§4–4.1](https://nvlpubs.nist.gov/nistpubs/ir/2026/NIST.IR.8547.pdf)

## Repeat the archive checks

From PR #4 checked out at the pinned commit, install NetProof's Python dependencies. Set
`run` to a new temporary directory. GitHub CLI can download `research-results` from each run.
These commands reproduce the result JSON without running a twin or generating changes.

```bash
repo=ambativachan8-cmyk/netproof
run=$(mktemp -d)
gh run download 47539749562 -R "$repo" -n research-results -D "$run/mutation"
gh run download 47537482290 -R "$repo" -n research-results -D "$run/calibration"
gh attestation verify "$run/mutation/blinded-results.json" -R "$repo" \
  --signer-workflow "$repo/.github/workflows/research.yml" --source-ref refs/heads/research-run \
  --source-digest 18b56374fc9233780f0300b84b894e7b184dffe4 --deny-self-hosted-runners
gh attestation verify "$run/calibration/calibration.json" -R "$repo" \
  --signer-workflow "$repo/.github/workflows/research.yml" --source-ref refs/heads/research-run \
  --source-digest b931afbe8e5baf8ba2ac48412161a09abd6b19b5 --deny-self-hosted-runners
python research/tools/score.py --candidates research/runs/exp1/candidates \
  --evidence "$run/mutation/evidence" --oracle "$run/mutation/oracle" \
  --sealed research/runs/exp1/revealed/exp1-mapping.json --out "$run/results.json"
python research/tools/calibrate.py --expected research/calibration/expected.yaml \
  --evidence "$run/calibration/evidence" --oracle "$run/calibration/oracle" \
  --out "$run/calibration-recomputed.json"
python research/tools/scorecard.py > "$run/scorecard.md"
```

Compare parsed JSON so Windows and Unix line endings do not affect comparison. GitHub's
`--format json` exposes subject names and hashes under `verificationResult.statement.subject`.
For the revealed file hashes, use Git blobs or normalize to LF before hashing. The scoring
commands use verified negative evidence as data. The original research branch remains Claude's
responsibility.

## Handoff status

- [x] Pin release and review head, validate archives, and record publication findings.
- [x] Validate CycloneDX 1.7 inventory, replay authorization and authenticate the demo receipt.
- [x] Check legacy tooling and refusal behavior. NetProof tests **270 passed, 46 skipped** and
  Ruff passed. The Windows host lacks the Linux/Docker/containerlab lab. GitHub reported all
  five PR #4 jobs passed, including the three live twin jobs at the reviewed commit.
- [ ] Claude to review the publication changes in its own PR and confirm the scope and statistics.
- [ ] Independent operator to run the replay with an independently provisioned verification
  key and evaluate signer rotation across a verifier fleet before operational use.

Read [the demo guide](README.md) and inspect `git log -1 codex/crypto-assurance` from the shared
repository for the local implementation commit. The demo is a synthetic replay using throwaway
keys, archived observations and read-only GitHub verification. No merge, push, live deployment,
or publication was performed.
