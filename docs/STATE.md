# NetProof state

The short persistent record of where the project stands. Update it at every milestone.
Facts here link to evidence. Nothing is claimed that a run didn't show.

## Releases

| Release | Scope | Verified by |
|---|---|---|
| v0.1.0 Lite | Live FRR twin, intent checks, policy gate, AI repair loop, MCP server, CI | [run 47357291387](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47357291387) |
| v0.2.0 Secure | Signed evidence-bound approvals, twin fingerprints, attested evidence, audit chain, agent proposals as PRs, policy-gate bypass fix, supply-chain pinning | see below |

## Verified results

- **Scenarios** ([run 47366323337](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47366323337),
  `docs/evidence/ci-run-47366323337/`): 01 PASS; 02-07 BLOCK, 7/7 matching hand-reasoned
  expectations. 16/16 integration tests passed, including MCP stdio and
  `test_frr_indentation_is_not_a_boundary`.
- **Unseen scenario 07** (prepend route-map without `match`): predicted BLOCK by hand,
  observed BLOCK (isp-b received `198.51.100.0/24` via `65001 65001 65001 65010`).
- **External-agent repair of 07** ([PR #1](https://github.com/ambativachan8-cmyk/netproof/pull/1),
  [run 47369711802](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47369711802)):
  PASS 17/17, attested from main. The PR is open, awaiting a human decision.
- **Authorization chain on that real evidence**, with a throwaway demo approver key: approve
  succeeded; authorize succeeded once; reuse, a one-token edit and forged BLOCK→PASS evidence
  were all refused; the audit chain verified
  (`docs/evidence/external-agent/run-47369711802/approval-demo-transcript.txt`).
- **Autonomous AI repair loop** (local `qwen2.5-coder:7b`, change 05): no verified fix in two
  runs. Its proposals were verified live and blocked. A 14B run was terminated (exit 143)
  before producing evidence. GitHub Models returned a stub "OK" on 2026-12-04.
  `docs/evidence/ai-repair/`.
- **Unit tests**: 104. These include 21 approval and audit attack tests
  (`test_secure.py`), 19 forbidden-statement and policy-bypass cases, and offline replay of
  all 19 committed evidence files.

## Verification commands

```bash
pytest -q && ruff check src tests                           # unit tests, any OS
NETPROOF_LAB=containerlab pytest -m lab tests/integration   # live twin (Linux + Docker)
netproof verify changes/0*.yaml && netproof audit-verify
gh attestation verify EVIDENCE.json --repo ambativachan8-cmyk/netproof --source-ref refs/heads/main
```

In GitHub Actions: `ci.yml` runs on every push (unit tests, then the twin, then attestation on
main). `proposal.yml` runs on proposal PRs (untrusted feedback), or by dispatch with a PR
number (trusted, attested). `ai-repair.yml` is manual.

## Known limitations

The twin only tests routes that exist in it. FRR only. 1 to 2 minutes per verification.
Authorization is bound to the declared baseline, not live production (no drift check). An
approver key on a host an agent can read is not protected. The audit log is tamper-evident,
not tamper-proof.

## Career

Resume variant D (Network + AI, 2 pages) is in `career/`, git-ignored and never published from
this repo. Its NetProof bullets cite only what the CI runs above show. Variants A, B and C are
unchanged.

## Next milestone (proposed)

1. Drift check: compare a read-only snapshot of production against the twin baseline before
   `authorize` (still lab-only here: a second twin plays "production").
2. Bench: a scenario corpus with hand-labelled ground truth, and repeated agent runs with and
   without the gate.
3. Batfish exhaustive pre-gate for routes that don't exist in the twin.
