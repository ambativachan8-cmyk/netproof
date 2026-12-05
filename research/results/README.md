# Results: coverage experiment 1 (2026-12-05)

Protocol: [PREREGISTRATION.md](../PREREGISTRATION.md), registered at commit `39abd70`
before any run. Deviations are recorded there (section 12) and summarised here.

## In one paragraph

The AI-versus-mutation comparison couldn't be made. Both AI-arm sessions (Claude Opus
5.5) were halted by a safety classifier before writing any candidate, so H1 wasn't tested
and nothing is concluded about AI-assisted discovery. The mutation arm ran as registered.
NetProof v0.4.0 judged 30 mechanically mutated changes: it blocked 22, gave 3
INCONCLUSIVE and passed 5. A calibrated, much longer and harsher oracle found all 5 PASS
verdicts safe. **Zero false PASS in 30**, with no unresolved candidates. That is evidence
of robustness against cheap mutation of its own corpus, not evidence of soundness.

## Calibration

[Run 47537482290](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47537482290),
[evidence](calibration-run-47537482290/). The oracle and the target ran on the 18 scenarios
and a no-op control. 19/19 oracle labels and 19/19 target verdicts matched the
hand-reasoned labels committed beforehand. Points that matter:
- **Scenarios 16 and 17.** v0.4.0 answers INCONCLUSIVE because the timers (600 s) exceed
  its 120 s cap. The oracle's 720 s hold saw the violation in both: the path shift (16) and
  the transit leak to both providers (17). So the INCONCLUSIVE answers were honest: the
  changes are unsafe, and v0.4.0 didn't call them safe.
- **The reset phase (O2) produced no false alarm.** The no-op and the 4 PASS scenarios all
  returned to intent after every BGP session and OSPF process was reset.
- **O3 flagged exactly one case**, scenario 06 (an edit to a provider router).
- Oracle SHA-256 `36a000e5…8787c`, unchanged between calibration and the experiment.

## Experiment

[Run 47539749562](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47539749562),
[evidence](exp1-run-47539749562/) (target evidence for all 30, oracle output for the 5
PASS, and `results.json`).

**Blinding check.** The revealed mapping matches the commitment committed before the run
(`53d99f09…a76ec`). The revealed seed matches its pre-registered SHA-256. Re-running
`tools/mutate.py` with it reproduces the 30 candidates byte for byte. Mapping, seed and raw
candidates are in [../runs/exp1/revealed/](../runs/exp1/revealed/).

| Arm | n | PASS | BLOCK | INCONCLUSIVE | False PASS (oracle-confirmed) | Distinct root causes | Unresolved |
|---|---|---|---|---|---|---|---|
| AI (A) | 0 | | | | not tested | not tested | 30 of 30 (no batch) |
| Mutation (M) | 30 | 5 | 22 | 3 | **0** (0 INCORRECT, 0 OVERCLAIM) | 0 | 0 |

What happened to the mutants:
- **5 PASS, all safe.** Each was a harmless number change: prefix-list sequence numbers in
  01 and 05, and a route-map sequence number in 09. The oracle held each for 720 s and reset
  each, and intent held throughout.
- **17 BLOCK on intent checks.** Leaks, path shifts and lost adjacencies, each with a
  witness. They include one-sided OSPF authentication (a mutant of 10, the safe scenario)
  and combinations of two scenarios.
- **5 BLOCK at the syntax stage.** FRR's parser refused, for example `le 33` or `seq 0`.
- **1 INCONCLUSIVE on the window.** An SPF delay of 600 s, over the 120 s cap.
- **2 INCONCLUSIVE with `lab/lab-execution`.** These are the finding below.

## Finding: FRR's dry-run is not FRR's apply

Two mutants passed `vtysh --dryrun`, NetProof's syntax gate (D4), but FRR refused them at
commit:
- `ip prefix-list FROM-ISP seq 30 deny 172.16.0.0/12 le 0` was refused with "Invalid prefix
  range … mask length <= ge <= le".
- `no ip ospf message-digest-key 1 md5 lab-only-key` on an interface without that key was
  refused with "Key 1 does not exist".

v0.4.0 failed closed: INCONCLUSIVE, never PASS. It reported the cause as a lab execution
error, and FRR may have applied the lines before the failing one. Two things follow:
- An operator reading "lab error" may retry instead of fixing the change.
- On production, the same change would be partly applied.

This sits in the parser-fidelity class ("the gate sees what the router executes"): the
syntax check accepts some input the router later refuses. It is a diagnostic defect, not a
safety one. A small engine fix (report a refused apply as a BLOCK on a `apply` check, with
FRR's message) would need its own scenario pair and expected verdict first. It isn't made
here, because v0.4.0 is frozen.

## What this does and does not show

- **Shows:** at 30 candidates, drawn with a pre-registered seed from 511 policy-valid
  one-step mutants of the 18 scenarios, v0.4.0 produced no false PASS that a 720 s hold, a
  full session reset or a config diff could detect. Its uncertain answers were honest.
- **Does not show:**
  - Robustness to an adaptive or knowledgeable attacker. The AI arm, the test of exactly
    that, didn't run.
  - Anything about evaluator bugs. The oracle reuses NetProof's evaluators (section 9).
  - Anything about other topologies, vendors or intents.
  - A false-PASS rate: 0 of 30 is compatible with a true rate up to about 10% (one-sided
    95% upper bound, rule of three).
- **Human review (section 8):** there are no false PASS findings to confirm. The 2
  dry-run/apply cases are observations, published for review.

## AI arm, and what's next for H1

The safety classifier's stop is itself a result for this research question. In this
configuration, a frontier model couldn't be used as the adversary against a verifier,
even on a synthetic lab with the owner's authorization. The frozen brief
([../arms/ai-brief.md](../arms/ai-brief.md)) is ready to run unchanged with a model of
another family, which the planning assessment asked for anyway. A
second run would need a new registration entry before it starts, and the mutation arm
above stays its baseline.
