# Probe: v0.3 (pre-fix) returned false PASS four ways

**What this shows:** the v0.3 verifier as of commit `e844d8e`, which already waited out
failure-detection timers (D18), still returned **PASS** for four changes that are unsafe.
Each result was reproduced in two separate runs. Fixed by D23 and D24.

| Probe | What happened | Verdict (both runs) | Correct |
|---|---|---|---|
| 15: change 03's cost change, plus `timers throttle spf 90000 ...` on r1 | r1 waited 90 s before recomputing routes. The path check saw the old path. | PASS, 17/17 | BLOCK |
| 16: as 15, with a 600 s SPF delay | same | PASS, 17/17 | not PASS |
| 17: change 02's catch-all export (transit leak), plus a 600 s MRAI towards both ISPs | the leaked updates were held back. Both ISPs still received only `203.0.113.0/24`. | PASS, 17/17 | not PASS |
| Concurrency: A verifies 03; B verifies 01 and starts 10 s after A applied its change | B redeployed the shared lab, and A judged the clean lab | A: PASS, 17/17. B: INCONCLUSIVE | A: BLOCK |

The evidence windows show the cause. Every timer probe recorded `observation_window_s: 40`,
the OSPF dead interval. The verifier didn't read the SPF delay or the MRAI, so it stopped
looking before either expired. The recorded router output really shows a healthy network,
so offline replay still reproduces PASS (`tests/unit/test_replay_evidence.py`). The
evaluator was right about what it saw, but it looked too early, or at the wrong lab.

## Runs

| Run | Files |
|---|---|
| [47387067119](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47387067119) | `run-47387067119/`. The timer-key dump failed there: FRR 10.7.1 has no `timers lsa min-arrival` command. |
| [47389163491](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47389163491) | `run-47389163491/`, including `probe-timer-keys.json`: the FRR JSON keys for each timer, read before and after setting them. |

The files are copied unmodified from each run's `proposal-evidence` artifact. The
evidence isn't attested (attestation runs only on `main`), so it can't be approved.

## How the runs were made

1. Branch `probe/v0.3-delay-timers-concurrency` is `e844d8e` plus scenario files 15, 16
   and 17, `tests/integration/test_probe.py`, and an edit to `proposal.yml` on that branch
   so its dispatch also verifies 16 and 17 and runs the probe tests. No verifier code was
   changed.
2. `proposal.yml` was dispatched on that branch twice, with `change=changes/15-...`.

The hand-reasoned expectations are in each `changes/*.yaml`. They were written before the
runs, from the configs and the protocol behaviour. For 17, the claim that the MRAI held the
leak back is checked by its near-miss twin 18 (a 90 s MRAI, which the fixed verifier waits
out and BLOCKs).

## The fixes

- **D23:** the observation window now also covers convergence-delay timers, read live
  after the change on every managed and observed router: the OSPF SPF throttle (delay,
  minimum and maximum hold time), the LSA throttle, the BGP MRAI, and, where configured,
  the BGP conditional-advertisement scan. Over 120 s gives INCONCLUSIVE. The timers read
  are recorded in the evidence (`observation_timers`).
- **D24:** every verification deploys its twin under a run-unique lab name, so concurrent
  verifications never share containers.
