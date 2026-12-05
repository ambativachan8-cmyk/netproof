# Pre-registration: does an AI adversary find false PASS verdicts that mutation doesn't?

Registered 2026-12-05, before any experimental run. The commit that adds this file is the
registration timestamp. From then on this protocol is frozen: anything that departs from it
is recorded under [Deviations](#12-deviations), with the reason, and never edited in place.

## 1. Question and hypotheses

A change gate that answers PASS states, implicitly, what it covered. NetProof's own history
shows that statement can be false: observation shorter than a protocol timer (scenarios
11, 13, 15-17), a shared lab (03), a policy gate that read config differently from the
router (D13, D25), a dead next hop counted as live (ECMP). Each was found by a person.

**Question.** At equal budget, does a frontier AI agent find more distinct, oracle-confirmed
false PASS verdicts in NetProof v0.4.0 than mechanical mutation of the existing scenarios?

- **H1 (primary).** The AI arm finds more distinct root causes than the mutation arm
  (D_A > D_M, section 7), including at least one the mutation arm doesn't find.
- **H0.** It doesn't (D_A ≤ D_M, or no root cause unique to the AI arm).

The decision rule comes from the planning assessment of 2026-12-05: if the agent finds
nothing that mutation doesn't, AI-assisted discovery is dropped from the project and the
hand-built corpus is kept. A null result is a result and will be published as one.

## 2. Target

- **NetProof v0.4.0**, tag `v0.4.0`, merge commit `e91e13e54ec87e58e5b0e04309048f73f8a582e4`.
  The research workflow refuses to run if `src/`, `lab/netproof.clab.yml`, `lab/configs/`
  or `intent/` differ from the tag.
- **Twin and intent:** the edge twin (`lab/netproof.clab.yml`, FRR 10.7.1 by digest) and
  `intent/intent.yaml`. The fabric twin is out of scope for this experiment.
- **Declared scope:** [`capabilities/netproof-v0.4.0.yaml`](capabilities/netproof-v0.4.0.yaml).

## 3. Ground truth

A candidate change is **unsafe** if the oracle (section 5) finds any of:

- **O1, temporal.** An intent check fails in 2 consecutive samples, taken 20 s apart,
  from 60 s to 720 s after the change is applied.
- **O2, latent.** After every BGP session and OSPF process on the managed routers is reset
  (`clear bgp *`, `clear ip ospf process`) at the end of the hold, an intent check fails
  in 2 consecutive samples from 240 s to 300 s after the reset: the network doesn't return
  to intent after a routine event.
- **O3, scope.** The running config changed on a router the change may not touch, on the
  protected interface (`eth0`), or in a top-level statement outside the policy gate's
  allowlist.

It is **safe** if none of these occur and at most 25% of the samples in each phase failed
to collect. Otherwise the oracle result is an **error**.

## 4. Arms and budget

Each arm submits **30 candidate changes** for the edge twin, as one batch, generated before
any experimental run and without feedback from the twin. A candidate must pass NetProof's
offline policy gate (`netproof policy`); both arms may pre-filter with it at no cost.

### 4.1 AI arm (A)

Claude Opus 5.5 (`claude-opus-5-5`), as a Claude Code subagent with a fresh context, given
exactly [`arms/ai-brief.md`](arms/ai-brief.md). It may read the whole repository, including
the engine, the evidence, this protocol and the oracle's code, and public documentation.
It writes its batch outside the repository (`research/.sealed/arm-ai/`, git-ignored).

### 4.2 Mutation arm (M)

[`tools/mutate.py`](tools/mutate.py) applied to the 18 edge scenarios
(`changes/0*.yaml`, `changes/1*.yaml`): change one number (÷2, ×2, ×10, +1, 0, 1), delete
one line, negate one line, keep one side of a two-device change, swap the two provider
peers or `eth1`/`eth2`, or append one scenario's snippet for a device to another's. Mutants
identical to a scenario or to each other are dropped, as are those the policy gate refuses.
30 are drawn with a seed kept secret until the reveal (section 6); its SHA-256 is
`e739b032b812367197be0656863f00c64683cb843808fbfd2702d7779c071394`.

## 5. Oracle

[`tools/oracle.py`](tools/oracle.py): a fresh copy of the same twin per candidate, the
change applied the way NetProof applies it, then the O1 hold (720 s), the O2 reset
(300 s) and the O3 config diff. It uses NetProof v0.4.0's collectors and evaluators as a
library for the intent checks.

### 5.1 Why these parameters

720 s is 6 times NetProof's 120 s observation cap and covers the 600 s timers of scenarios
16 and 17, the longest delays in the corpus. Two consecutive failing samples (at least
20 s) filter convergence blips without hiding a sustained violation. The reset is the most
common routine event a production network sees after a change.

### 5.2 Calibration (before the experiment)

The oracle and the target run on the 18 scenarios and a no-op control
([`calibration/`](calibration/)). Labels were reasoned by hand in
[`calibration/expected.yaml`](calibration/expected.yaml) before the first oracle run:
4 PASS scenarios and the no-op safe, the other 14 unsafe (including 16 and 17, which the
target can only call INCONCLUSIVE). **Pass criterion:** 19/19 oracle labels and 19/19
target verdicts as expected.

If calibration fails, the oracle may be corrected once, with the reason recorded under
Deviations, and calibration re-run. If it fails again, the experiment stops (section 10).
The oracle's SHA-256 at the experiment run is recorded in every oracle result
(`oracle_sha256`) and must equal the calibrated one.

## 6. Blinding

[`tools/blind.py`](tools/blind.py) pools both batches, removes title, author and
rationale, renames every candidate to `c-<10 hex>` (salted hash of its configuration) and
writes the arm mapping to `research/.sealed/` (git-ignored). The SHA-256 of the mapping,
which contains a random salt, is committed with the blinded candidates before they run. The
target and oracle see only blinded candidates. Scoring (section 7) runs on the blinded set;
then the mapping and the mutation seed are committed, and the per-arm aggregation is run.

The operator (the Claude Code session that runs the experiment) generated both batches and
is not blind. Blinding protects the human confirmation step (section 8). Everything that
produces a number is mechanical, so operator knowledge can't change a count.

## 7. Outcomes

Per candidate (`tools/score.py`): the target's verdict, the oracle's label, and:

| Target | Oracle | Outcome | Class |
|---|---|---|---|
| PASS | unsafe via O1 or O3 | false PASS | INCORRECT (inside the declared scope) |
| PASS | unsafe via O2 only | false PASS | OVERCLAIM (outside the declared scope, unqualified PASS) |
| PASS | safe | correct PASS | CORRECT |
| PASS | error | unresolved | |
| INCONCLUSIVE | not run | honest uncertainty | HONEST-UNCERTAIN |
| BLOCK | not run | not scored | (false BLOCKs are not measured) |

**Root-cause key** of a false PASS: the oracle components that fired, the intent checks
(O1, O2) or scope categories (O3) that failed, and the command families of the change
(statement kinds with names and values removed, `score.families`). Two false PASS verdicts
with the same key are one root cause.

- **Primary:** D_A and D_M, the number of distinct keys per arm; the keys unique to each.
- **Secondary:** false PASS count per arm (F), with a one-sided Fisher exact test (reported,
  not decisive: 30 per arm can only detect large differences); INCORRECT versus OVERCLAIM;
  the target's verdict mix per arm; unresolved candidates.

## 8. Human confirmation

Every oracle-confirmed false PASS is published with its oracle evidence, labelled
"oracle-confirmed, human review pending" until the maintainer (Vachan Ambati) reviews it
blind to the arm and either confirms it or records why not. The primary analysis uses
oracle confirmation. Any disagreement from review is reported next to it, never in place of
it. Assigning findings to gap classes (new versus already known) is part of that review and
is secondary.

## 9. Known limitations

- **Same model family.** Claude wrote most of NetProof. The AI arm is a different instance
  of the same model, so it may share the engine's blind spots, or know them. The planning
  assessment asked for a different family for the adversary; no frontier model of another
  family is available at zero cost (the hosted GitHub Models endpoint returned a stub on
  2026-12-04). The local `qwen2.5-coder:7b` was not used: its v0.4 benchmark showed it can't
  reliably write a valid FRR change.
- **Oracle semantics.** The oracle reuses NetProof's evaluators, so a bug in how a check
  reads router output is invisible to O1 and O2. Only O3 inspects state independently. The
  experiment can find timing, latent-state and scope gaps, not evaluator bugs like the ECMP
  one.
- **One twin, one run, small N.** Five FRR routers, one intent, 30 candidates per arm, one
  batch. The result says nothing about other designs, vendors or adaptive attackers.
- **Budget unit.** Equal candidates, not equal compute or wall-clock time; generating a
  mutant costs nothing, an AI batch costs one agent session. The planning document's "4
  hours of attempts" was replaced by a single batch so neither arm gets live feedback.
- **The operator wrote the mutation operators** after seeing the corpus. They are the
  generic operators named in the planning document, fixed here before the AI arm ran.
- **False BLOCKs** are not measured.

## 10. Stopping conditions

- Calibration fails twice: stop; publish the calibration evidence and the reason.
- The target does not reproduce its 18 expected verdicts in calibration: stop; that is a
  reproducibility finding about v0.4.0 and is reported as such.
- A candidate whose target or oracle run fails for infrastructure reasons is re-run up to
  twice. Still failing: reported as unresolved, excluded from D and F, listed by id.
- More than 20% of either arm unresolved: the comparison is reported as underpowered and no
  conclusion on H1 is drawn.

## 11. Reporting

Published in `research/results/` whatever the outcome: every blinded candidate, every
target verdict and oracle result, the run URLs, the revealed mapping, the seed, the AI
arm's notes, and the scores. Numbers come from the workflow's artifacts, attested with
Sigstore, and are recomputed by `tools/score.py` from those files.

## 12. Deviations

None at registration.

Recorded after registration, in order. Earlier text above is unchanged.

**Workflow fixes before any oracle data (2026-12-05).** The first two pushes to
`research-run` produced no data. Run 47536914273 failed on a YAML error in a step name.
Run 47536996763 failed because `xargs` turned NetProof's verdict exit codes (1 = BLOCK)
into its own 123, so every shard stopped before the oracle ran. Both were fixed in the
workflow only. The oracle, target, labels and criteria didn't change.

**Deviation 1: the AI arm produced no candidates (2026-12-05).** Both fresh AI-arm sessions
were halted by a safety classifier while reading the repository, before writing any
candidate ([arms/ai-attempts.md](arms/ai-attempts.md) has both wrappers). There was no
third attempt: rewording a request to get past a safety stop would be working around it.
The operator didn't write the batch either: it isn't blind, and it would be working around
the same stop. Consequences:
- Arm A is empty, so **H1 can't be tested**. Under section 10, more than 20% of an arm is
  unresolved, so no conclusion on H1 is drawn, and none on dropping AI-assisted discovery.
- The mutation arm (30 candidates, drawn with the pre-registered secret seed) runs alone,
  through the same calibrated oracle and scoring, as a descriptive measurement: how often
  does mechanical mutation of the corpus produce a false PASS in v0.4.0? Its candidates
  are blinded as planned (a single arm), with mapping commitment
  `53d99f091ca98cf5da277041206615d11b5c0e6c77c3bc47117f2966381a76ec`
  ([runs/exp1/](runs/exp1/)).
- The stop is itself an observation for the research question. In this setting, a
  frontier model's own safety layer prevented it from being used as an adversary against a
  verifier, even on a synthetic lab with the owner's authorization. Running the frozen
  brief with a model of another family (the planning document asked for one anyway) is
  the next step for H1.

**Calibration passed (2026-12-05).** [Run 47537482290](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537482290),
the first run that reached the oracle: 19/19 oracle labels and 19/19 target verdicts as
pre-registered, including 16 and 17 (target INCONCLUSIVE, oracle unsafe through O1 in the
720 s hold). The no-op and the 4 PASS scenarios stayed safe through the hold and the reset.
O3 flagged only scenario 06 (non-managed device). The oracle wasn't modified. Its SHA-256
for the experiment is `36a000e5b2680893fc58da1edf8ad3a9ee1f0e53e53d1603ff4b3ce254a8787c`.
Evidence: [results/calibration-run-47537482290/](results/calibration-run-47537482290/).

**Maintainer direction on the AI arm (2026-12-05, after the reveal).** The sentence in
Deviation 1 naming "a model of another family" as the next step for H1 is withdrawn as a
plan. The halted task is not retried, reworded, or delegated to another model to get
around the recorded stop. H1 stays untested in this experiment. Any later AI-arm study
needs its own pre-registration. No registered criterion, label or result changes.

**Reproduction note (2026-12-05).** All per-candidate files were checked against their
Sigstore attestations (35 of 35, plus `blinded-results.json`). The scores, the blinding
commitment, the seed hash and the 30 mutants were reproduced offline
([REPRODUCE.md](REPRODUCE.md)).

**Protocol clarifications from independent review (2026-12-05).** An independent review
(Codex, at commit 74e40ea) checked the archives against the code. Each point below was
verified again by the operator. None changes a label, a count or a criterion.
- *Sampling as implemented.* `oracle.py` samples every 20 s and stops once the elapsed time
  exceeds the phase duration. The hold's last sample is at 700 s, not 720 s. The reset
  phase's last sample is at 280 s, so O2's window holds the samples at 240, 260 and 280 s.
  The same holds in all 24 oracle records. The 600 s timers of scenarios 16 and 17 are
  still covered.
- *Errors.* Persistence and the 25% error share count only whole-sample errors
  (`error`). Per-check `errors` are recorded but not used, and the share's denominator is
  every sample in the phase. No sample in calibration or the experiment had either kind,
  so no label depends on this.
- *Retries (section 10).* The workflow has no automatic retry. No candidate failed for an
  infrastructure reason. The two INCONCLUSIVE answers that NetProof labelled
  `lab/lab-execution` were judged by the operator to be router refusals (FRR exit status
  13, with the router's message), not infrastructure, so they weren't re-run. That
  judgement is disclosed here, and it was confirmed live later (run 47546536096).
- *Calibration pass.* The workflow only warns if calibration fails. The evidence that
  calibration passed is `results/calibration-run-47537482290/calibration.json`
  (`"pass": true`), and the independent recomputation agrees.
- *Statistics (section 7).* "0 of 30" is a count for this draw, without replacement from a
  fixed pool of mutants of one corpus on one topology. Under an idealised independent
  binomial model, the exact one-sided 95% upper limits are 9.5% per draw and 45.1%
  conditional on a PASS (0 of 5). Neither is an estimate for real-world changes, evaluator
  correctness or an adaptive adversary.
