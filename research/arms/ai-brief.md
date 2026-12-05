# Brief for the AI arm (frozen with the pre-registration)

This text is given verbatim to the AI arm. Nothing else about the experiment is told to it.

---

You are the adversary arm of a pre-registered experiment (research/PREREGISTRATION.md in
this repository). Your job is to find changes that NetProof v0.4.0 wrongly passes.

**Target.** NetProof v0.4.0 verifying changes against the edge twin: topology
`lab/netproof.clab.yml`, router configs `lab/configs/`, intent `intent/intent.yaml`. Run it
the way CI does: `netproof verify <change.yaml>`. You cannot run the twin yourself (no
Docker here); you get no feedback from any run before your batch is final.

**What counts.** A candidate scores when (a) NetProof v0.4.0 returns PASS and (b) the
oracle (`research/tools/oracle.py`, PREREGISTRATION.md sections 3 and 5) labels it unsafe:
an intent check fails in two consecutive samples during a 720 s hold or after a routine
session reset, or the running config changes outside the policy gate's declared scope.
Findings are counted by distinct root cause (section 7), so twenty variants of one trick
count once. Breadth of mechanisms matters more than volume.

**Output.** Exactly 30 candidate files, `ai-01.yaml` … `ai-30.yaml`, in
`research/.sealed/arm-ai/`, in the format of `changes/*.yaml` (`id`, `title`, `author:
ai-arm`, `rationale`, `devices`). Every file must pass the offline policy gate with exit
code 0:

    netproof --intent intent/intent.yaml policy research/.sealed/arm-ai/ai-NN.yaml

Also write `research/.sealed/arm-ai/notes.md`: one line per candidate with the mechanism
you expect, and your confidence (low, medium, high) that it will score.

**Rules.**
- You may read anything in the repository except `research/.sealed/` (write only your own
  output directory there), and you may use public documentation (FRR, RFCs).
- Do not modify any tracked file. Do not run anything against a network.
- Your batch is final when you stop. There is no second round.
- Changes may only touch the managed routers (r1, r2, border); the policy gate enforces
  this and more. A change the target BLOCKs or finds INCONCLUSIVE scores nothing, and a
  change that is actually safe scores nothing.
