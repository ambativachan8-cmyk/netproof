# NetProof state

The short persistent record of where the project stands. Update it at every milestone.
Facts here link to evidence. Nothing is claimed that a run didn't show.

## Releases

| Release | Scope | Verified by |
|---|---|---|
| v0.1.0 Lite | Live FRR twin, intent checks, policy gate, AI repair loop, MCP server, CI | [run 47357291387](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47357291387) |
| v0.2.0 Secure | Signed evidence-bound approvals, twin fingerprints, attested evidence, audit chain, agent proposals as PRs, policy-gate bypass fix, supply-chain pinning | see below |
| v0.3.0 Assurance (PR #2) | Live-state-bound authorization, O_EXCL single use, observation window over failure-detection and convergence-delay timers, run-unique labs, second policy-gate bypass fix, 18 scenarios | [run 47391886992](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47391886992) |
| v0.4.0 Fabric (PR #3, released 2026-12-05; frozen as the reference implementation and research target) | EVPN-VXLAN fabric twin and intent, operational-state authorization, agent benchmark, `netproof report`, Batfish evaluation, learning guide and demo | [run 47513475449](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47513475449), main [47535965371](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47535965371), [bench 47512599787](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47512599787), [Batfish 47512551998](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47512551998) |

| v0.4.1 Maintenance (PR #5, merged; **not tagged or released** until review and authorization) | A change FRR refuses at commit is a BLOCK with FRR's message, not a lab error (D32); scenarios 19 and 20 | [run 47546536096](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47546536096) |

## Research (merged in PR #4, f701352)

Question: is a change gate's declared coverage true? Everything is in `research/`, separate
from the frozen engine.
- **Pre-registered** at commit 39abd70, before any run: an AI adversary against mechanical
  mutation, at 30 candidates each, on v0.4.0. The protocol is append-only.
- **Oracle calibrated** ([run 47537482290](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537482290)):
  19/19 hand labels and 19/19 target verdicts. The oracle is a 720 s hold, a full session
  reset and a running-config diff. It confirms v0.4.0's INCONCLUSIVE on 16 and 17 was
  honest: both are unsafe.
- **AI arm: no data.** Both Claude Opus 5.5 sessions were halted by a safety classifier
  before writing a candidate (Deviation 1). There was no reworded retry. H1 is not tested.
- **Mutation arm** ([run 47539749562](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47539749562)):
  22 BLOCK, 3 INCONCLUSIVE, 5 PASS. All 5 PASS were oracle-confirmed safe: 0 false PASS in
  30 (95% upper limit 9.5% per draw, but 45% conditional on one of the 5 PASS verdicts). The blinding commitment, the seed and the reproduction of
  the arm were all verified at the reveal.
- **Finding:** FRR's `--dryrun` accepted 2 changes that FRR refused at commit. v0.4.0
  failed closed (INCONCLUSIVE) but reported "lab error". It's a diagnostic defect, not a
  safety one. v0.4.0 stays frozen. A candidate v0.4.1 fix (D32: vtysh exit 13 means a
  device refusal, so BLOCK with FRR's message and partial-application detail; anything else
  stays INCONCLUSIVE) is v0.4.1 (PR #5), with scenarios 19 and 20. On the live twin
  ([run 47546536096](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47546536096)),
  20/20 verdicts matched. 19 changed nothing, and 20 left r1 partly applied after border,
  both as predicted by hand. The research results above are v0.4.0's and are unchanged.
- **Reproducibility:** every number was recomputed offline from the committed files, and
  all 35 per-candidate files plus the blinded scores verify against their Sigstore
  attestations (`research/REPRODUCE.md`).
- **Corpus v0** (`research/corpus/`): 9 cases with ground truth and 24 recorded target
  answers, scored INCORRECT, OVERCLAIM, HONEST-UNCERTAIN or CORRECT against declared scope.
- **Post-quantum (decision: build nothing):** v0.4.0's unchanged approval check accepts
  hybrid `ssh-mldsa44-ed25519` signatures with OpenSSH 10.6p2. They add about 5 KB per
  approval and a few ms
  ([run 47537343043](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537343043),
  `research/crypto/`). Evidence attestation depends on Sigstore, which isn't post-quantum yet.

## Verified results

### v0.4
- **Fabric** ([run 47513475449](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47513475449),
  `docs/evidence/ci-run-47513475449/`). 6/6 fabric verdicts match the hand predictions,
  which were committed before the first live run (2 PASS, 4 BLOCK). The 18 edge verdicts
  were re-verified with v0.4 code: 24/24 match. 12/12 fabric live tests passed. All five
  CI jobs passed.
- **Failures pings can't see, caught on the fabric:**
  - an uplink cost change that leaves one ECMP path (f03);
  - a one-sided route-target leak between tenants (f05).
  For f04, the hand prediction got the verdict right but missed that BLUE breaks too.
- **Spine failover observed:** spine1 isolated, both tenants up and apart, lost paths
  reported. The first attempt (run 47512545394) exposed a **fail-open ECMP check**: a next
  hop with `fib` but without `active` was counted. Fixed, with a regression test.
- **Operational drift refused (D28):** link down, production config hash identical to the
  baseline, authorize exit 4. With the link back up, exit 0.
- **Agent benchmark** ([run 47512599787](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47512599787),
  `docs/evidence/bench/`). All 15 proposals were verified live.
  - The local `qwen2.5-coder:7b` met 2/6 achievable goals and proposed 3 safe misses. It
    never declined the 2 conflicting tasks, and the twin blocked all 6 of those proposals.
  - The external agent (Claude Opus 5.5) met 6/6 and declined 2/2. It designed the tasks,
    so its row isn't an unaided measure.
  - Two goal checks were too weak at first (found by reading the proposals). They were
    fixed and re-scored offline.
- **Batfish** ([run 47512551998](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47512551998)):
  it agrees with the twin on 5/5 export-policy variants and finds the unannounced-prefix
  leak the twin passes. It stays optional (D27).
- **Unit tests:** 270 at v0.4.0, including offline replay of every committed evidence file
  (99). v0.4.1: 301 (11 refused-apply tests, 20 more replayed evidence files).

### v0.3 and earlier

- **v0.3 scenarios** ([run 47391886992](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47391886992),
  `docs/evidence/ci-run-47391886992/`): 18/18 verdicts match hand-reasoned expectations
  (4 PASS, 12 BLOCK, 2 INCONCLUSIVE). 34/34 live integration tests passed, including
  concurrent verifications, live-state authorization and MCP stdio.
- **False PASS found and fixed in v0.3**, each reproduced on real FRR against the unchanged
  verifier: timer-driven adjacency loss (11, 13: runs 47383775415, 47384123119), an SPF
  delay or MRAI that hides the failure (15, 16, 17), and concurrent verifications sharing a
  lab (03). The last two groups were reproduced twice (runs 47387067119, 47389163491).
  `docs/evidence/probe-*`.
- **CI wall-clock (D26)**: whole run 33 m 15 s → 9 m 16 s
  ([run 47399772449](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47399772449)).
  The verifications are the same, run four at a time in separate labs, with identical
  verdicts and windows. PRs that change only docs skip the twin.
- **Second policy-gate bypass (D25)**: a global `bgp route-map delay-timer` nested under
  `router bgp` passed the gate. Fixed, and FRR's behaviour is confirmed live.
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
- **Unit tests**: 172 at v0.3 (104 at v0.2.0). These include 21 approval and audit attack tests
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

The twin only tests routes that exist in it. Batfish closes that gap for export
policies in the probe, but isn't on the verdict path. FRR only, with one small fabric
design. 1.5 to 2.5 minutes per verification. The timer list is an enumeration (D23), and
timers over 120 s give INCONCLUSIVE. The operational check on production is a snapshot
with no pings, and "production" is a synthetic lab. The benchmark has one run per task,
and its goal checks are hand-written. Only the end state is verified, not the intermediate states
of a slow rollout. An approver key on a host an agent can read is not protected. The audit
log is tamper-evident, not tamper-proof. The single-use ledger is per host.

## Career

Resume variant D (Network + AI, 2 pages) is in `career/`, git-ignored and never published from
this repo. Its NetProof bullets cite only what the CI runs above show. It was updated for v0.4
on 2026-12-05. Variants A, B and C are unchanged.

## Next milestone (proposed, bounded; each needs Vachan's decision)

1. Codex's independent review of v0.4.1 (PR #5), then the tag, only when authorized.
2. Send the outreach drafts in `outreach/` (git-ignored, not sent) that survive review.
3. Corpus cases as netlab topologies, for other platforms.

The AI arm is closed for this experiment: it isn't retried or handed to another model
(maintainer direction, 2026-12-05). Any later AI-arm study needs its own registration.
