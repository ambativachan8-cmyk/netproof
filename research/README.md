# Research: is a change gate's declared coverage true?

When a twin-based change gate says PASS, what did it not check, and is what it claims to
cover actually covered? This directory holds the experiment and instruments that test that
question, starting with NetProof v0.4.0 itself. It is separate from the engine: nothing
here changes a NetProof verdict, and the engine under test is frozen at the `v0.4.0` tag.

| File | What it is |
|---|---|
| [PREREGISTRATION.md](PREREGISTRATION.md) | The frozen protocol: hypotheses, ground truth, arms, blinding, scoring, stopping rules |
| [capabilities/](capabilities/) | What each target claims to cover, as scope tags |
| [tools/oracle.py](tools/oracle.py) | Ground truth: a 720 s hold, a routine reset, and a running-config diff |
| [tools/mutate.py](tools/mutate.py) | The mutation baseline |
| [tools/blind.py](tools/blind.py) | Pooling, anonymising and committing to the arm mapping |
| [tools/score.py](tools/score.py) | Mechanical scoring: outcome, scope class, root-cause key |
| [calibration/](calibration/) | Hand-labelled cases the oracle must get right before the experiment |
| [arms/ai-brief.md](arms/ai-brief.md) | Exactly what the AI arm was told ([what happened](arms/ai-attempts.md)) |
| [corpus/](corpus/) | Cases where a gate's PASS was wrong, ground truth, scored answers ([scorecard](corpus/scorecard.md)) |
| [results/](results/README.md) | Calibration and experiment evidence and write-up |
| [REPRODUCE.md](REPRODUCE.md) | Recompute every number offline, check attestations, re-run live |
| [corpus/README.md](corpus/README.md) | How to score your own gate against the corpus |

Scoring follows one rule: a target is judged against what it declared. A false PASS inside
its declared scope is **INCORRECT**. A PASS outside it, given without qualification, is an
**OVERCLAIM**. An honest "can't tell" is **HONEST-UNCERTAIN**, counted but not penalised.
The rule applies to NetProof as much as to anything else.

**Status (2026-12-05).** The oracle is calibrated (19/19). The AI arm produced no data: a
safety classifier halted it, so H1 isn't tested. The mutation arm found 0 false PASS in 30
against v0.4.0. Full write-up: [results/README.md](results/README.md). The corpus and its
scorecard: [corpus/](corpus/). The post-quantum feasibility decision: [crypto/](crypto/README.md).
The dry-run/apply finding has a candidate fix outside the frozen target, on branch
`maint/v0.4.1-apply-refusal`.

Run the instruments' unit tests (offline): `pytest -q research/tests`.
Live runs happen in [`.github/workflows/research.yml`](../.github/workflows/research.yml),
driven by [`run.yaml`](run.yaml).
