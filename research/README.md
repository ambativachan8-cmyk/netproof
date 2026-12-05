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
| [arms/ai-brief.md](arms/ai-brief.md) | Exactly what the AI arm was told |

Scoring follows one rule: a target is judged against what it declared. A false PASS inside
its declared scope is **INCORRECT**. A PASS outside it, given without qualification, is an
**OVERCLAIM**. An honest "can't tell" is **HONEST-UNCERTAIN**, counted but not penalised.
The rule applies to NetProof as much as to anything else.

Status and results: see [docs/STATE.md](../docs/STATE.md).

Run the instruments' unit tests (offline): `pytest -q research/tests`.
Live runs happen in [`.github/workflows/research.yml`](../.github/workflows/research.yml),
driven by [`run.yaml`](run.yaml).
