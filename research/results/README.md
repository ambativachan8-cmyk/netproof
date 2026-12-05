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
- As implemented, the "720 s hold" samples every 20 s from 0 to 700 s, and the reset
  phase samples from 0 to 280 s (protocol clarifications, section 12).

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
error. FRR may have applied other lines of the change: vtysh doesn't stop a file at a
refused line, and border had already accepted its half of the second change. Two things
follow:
- An operator reading "lab error" may retry instead of fixing the change.
- On production, the same change would be partly applied.

This sits in the parser-fidelity class ("the gate sees what the router executes"): the
syntax check accepts some input the router later refuses. It is a diagnostic defect, not a
safety one. The registered scoring counts all 3 INCONCLUSIVE answers as HONEST-UNCERTAIN,
and that count stands. Read with this finding, only the window case is uncertainty in the
usual sense. In the other two, the router had already answered "no", and v0.4.0 reported
that as a lab failure.

**Correction, outside the frozen target.** A candidate fix is on the branch
`maint/v0.4.1-apply-refusal` (decision D32 there). vtysh exits 13
(`CMD_WARNING_CONFIG_FAILED`) when a daemon refuses configuration. That becomes a BLOCK on
an `apply` check, with FRR's message, the devices applied before the refusal, and where the
running config changed. Every other failure stays INCONCLUSIVE. Scenarios 19 and 20 are
these two mutants, with hand-reasoned expected verdicts. Both were BLOCK on the live twin
([run 47546536096](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47546536096)).
The first changed nothing. The second left r1 partly applied: MD5 on, no key. v0.4.0, the
target of this experiment, is unchanged.

## What this does and does not show

- **Shows:** at 30 candidates, drawn with a pre-registered seed from 511 policy-valid
  one-step mutants of the 18 scenarios, v0.4.0 produced no false PASS that a 720 s hold, a
  full session reset or a config diff could detect. Its uncertain answers were honest.
- **Does not show:**
  - Robustness to an adaptive or knowledgeable attacker. The AI arm, the test of exactly
    that, didn't run.
  - Anything about evaluator bugs. The oracle reuses NetProof's evaluators (section 9).
  - Anything about other topologies, vendors or intents.
  - A false-PASS rate. 0 of 30 is a count for this draw from a fixed pool. Under an
    idealised independent binomial model, the one-sided 95% upper limit is 9.5% per draw.
    The question an operator asks is "when it says PASS, how often is it wrong?". There
    are only 5 PASS verdicts, and the limit conditional on a PASS is **45%**. Neither
    number estimates behaviour on real changes.
- **Human review (section 8):** there are no false PASS findings to confirm. The 2
  dry-run/apply cases are observations, published for review.

## AI arm

H1 is untested. Nothing here supports or refutes the claim that an AI adversary finds
gaps that mutation doesn't. The stop says only that this configuration (a Claude Code
subagent given [the brief](../arms/ai-brief.md)) didn't produce a batch. It is not
evidence about what AI-assisted discovery can or can't find.

On 2026-12-05 the maintainer directed that the halted task is not retried, reworded, or
handed to another model to get past the recorded stop. Any later AI-arm study would be a
new experiment with its own pre-registration and a fresh decision, not a continuation of
this one. The mutation arm above would be a natural baseline for it.

## Related work (checked 2026-12-05)

- **Timepiece**, Alberdingk Thijm, Beckett, Gupta and Walker,
  ["Modular Control Plane Verification via Temporal Invariants"](https://arxiv.org/abs/2204.10303).
  It verifies control-plane properties as they evolve over time, the formal side of the
  `temporal-*` classes here. NetProof measures the same risk empirically on running
  routers instead.
- **Chameleon**, Schneider, Schmid, Vissicchio and Vanbever,
  ["Taming the transient while reconfiguring BGP"](https://chameleon.ethz.ch/). It keeps
  BGP invariants during a reconfiguration. That is the `rollout-order` scope NetProof
  declares it doesn't cover.
- **Self-evolving network verifiers**, Protogeros, Schneider and Vanbever,
  [arXiv 2608.11340](https://arxiv.org/abs/2608.11340) (August 2026). It extends a
  verifier's model in a loop checked against emulated routers. The oracle there plays the
  role the twin plays here, and the corpus is the kind of disagreement such a loop learns
  from.
- **Cornetto** ([nsg-ethz/cornetto](https://github.com/nsg-ethz/cornetto), MIT), a
  benchmark for LLM-driven configuration repair. It scores repairs, while this corpus scores
  the gate that judges them.
- **draft-zhao-nmrg-ai-agent-for-ndt-01** (individual Internet-Draft, 2026-11-02, not
  adopted by NMRG). Its Simulation Evidence Record has "Validation Scope" and "Evidence
  Limitations" (section 3.2.1), "State Freshness" (3.3), and section 6 asks for evaluation
  of revalidation. The scope tags and scorecard here are one concrete form of those
  fields. NetProof's operational-state check at authorization (D28) is an implemented
  revalidation.
- **Batfish** (static analysis) is scored as a second target in the corpus. netlab's
  [validation tests](https://netlab.tools/topology/validate/) wait and retry before
  checking. They face the same "observed long enough?" question as the `temporal-*` cases.
