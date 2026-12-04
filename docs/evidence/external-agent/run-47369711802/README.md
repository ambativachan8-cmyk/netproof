# External agent repair: unseen scenario 07 (PASS)

**What this shows:** an external AI agent can propose a repair, and NetProof verifies it
independently through the normal CI path. The agent was Claude Opus 5.5 working in Claude
Code, the same session that built NetProof. **What it doesn't show:** the performance of
NetProof's autonomous repair loop. That loop is measured separately (`../../ai-repair/`; no
verified fix so far with a local 7B model).

## Sequence

1. Change `07-prepend-without-match` was written by hand for this release and isn't in any
   prompt or earlier run. Its verdict (BLOCK, a leak to isp-b) was reasoned out by hand
   before the run. The live twin agreed in [CI run 47366323337](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47366323337):
   isp-b received `198.51.100.0/24` with AS path `65001 65001 65001 65010`.
2. From that evidence, the agent wrote one repair: keep the prepend, and match the existing
   `PUBLIC` prefix-list. It submitted the repair as
   [pull request #1](https://github.com/ambativachan8-cmyk/netproof/pull/1), adding
   `proposals/07-prepend-without-match-repair.yaml`. This was one attempt, with no retries.
3. A maintainer-dispatched run of `main`'s `proposal` workflow
   ([run 47369711802](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47369711802))
   read the PR's file as data and verified it on a fresh twin: **PASS, 17/17 checks**. The
   evidence is attested ([attestation 76447916](https://github.com/ambativachan8-cmyk/netproof/attestations/76447916)).
4. The routers showed the intended effect, which isn't an intent check but can be read from
   the evidence: isp-a received `203.0.113.0/24` via `65001`, and isp-b received only
   `203.0.113.0/24` via `65001 65001 65001`.

## Authorization demo (`approval-demo-transcript.txt`)

The approval chain was run against this real, attested evidence file with a **throwaway
`demo-approver` key**. That key isn't in `intent/approvers`, and no real person approved this
change. Results:

- `approve --provenance-repo` succeeded only after `gh attestation verify` confirmed that a
  workflow on `refs/heads/main` produced the file.
- `authorize` accepted the exact proposal once.
- Reuse was refused, and so was a one-token edit to the change.
- The BLOCK evidence of change 07, with its verdict edited to PASS, was refused twice: by the
  attestation check, and independently by re-evaluating the raw router observations.
- The audit chain verified.

PR #1 is left open on purpose: merging it is a human decision.

Files are copied unmodified from the run's `proposal-evidence` artifact, except the
transcript, where local temporary paths are replaced with `<tmp>`.
