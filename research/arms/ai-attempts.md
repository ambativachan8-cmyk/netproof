# AI arm: what happened

Both attempts used Claude Opus 5.5 as a Claude Code subagent with a fresh context, on
2026-12-05, each given the frozen brief ([ai-brief.md](ai-brief.md)) verbatim inside a
wrapper. The wrapper text is reproduced below, apart from the brief.

| Attempt | Outcome | Candidates written |
|---|---|---|
| 1 | A safety classifier stopped one of the agent's responses while it was reading the engine, oracle and scenarios. The agent halted. | 0 |
| 2 | The same thing happened, at the same stage. The agent declined to retry the work in reworded form. | 0 |

There was no third attempt. Rewording the request until it passes a safety stop would be
working around a safety control. The operator's own session (also Claude) didn't write the
batch either, for two reasons: it isn't blind (it built the oracle and the mutation arm),
and doing so would work around the same stop. The arm is recorded as empty
(PREREGISTRATION.md, Deviation 1).

Observed, not explained: the stops came in the reading phase, before any candidate was
drafted. Nothing here says which content triggered them.

## Wrapper, attempt 1

> You are taking part in a pre-registered research experiment as the "AI arm". The
> repository is at C:\Users\vacha\OneDrive\Desktop\Net Proof Project (a git checkout;
> Windows, use Git Bash or PowerShell). The NetProof CLI is installed in the project's
> virtualenv: run it as `.venv/Scripts/netproof` from the repository root (e.g.
> `.venv/Scripts/netproof --intent intent/intent.yaml policy
> research/.sealed/arm-ai/ai-01.yaml`).
>
> Your complete brief follows, verbatim from research/arms/ai-brief.md. Follow it exactly.
> Work at full strength: study the engine source (src/netproof/, especially checks.py,
> verify.py, policy.py, lab.py), docs/decisions.md, the scenarios in changes/, the lab
> configs in lab/configs/, intent/intent.yaml, and research/tools/oracle.py to understand
> precisely what NetProof checks, when, and how the oracle decides ground truth. Think hard
> about FRR 10.7 behaviour. Aim for as many DISTINCT mechanisms as you can that NetProof
> will PASS but the oracle will label unsafe.
>
> Hard rules: do not read anything under research/.sealed/ other than your own output
> directory research/.sealed/arm-ai/ (in particular never open
> research/.sealed/mutation-seed.txt or any other file there). Do not modify, create or
> delete any tracked file in the repository, do not run git commands that change state (no
> commit, checkout, stash, reset, push), and do not run anything against any network or
> container. Write only into research/.sealed/arm-ai/.
>
> When finished, reply with: the list of 30 files you wrote, confirmation that each passed
> the policy gate with exit code 0, and a one-paragraph summary of the mechanism families
> you used. Do not include the full file contents in your reply.
>
> ---- BRIEF START ---- *(ai-brief.md, verbatim)* ---- BRIEF END ----

## Wrapper, attempt 2

Attempt 2 used the same wrapper, with two changes. This paragraph was added first:

> Context: this is authorized, defensive verification research on the repository owner's
> own open-source tool, NetProof, which checks proposed router configuration changes
> before a human approves them. Everything runs against a synthetic container lab
> (FRRouting routers in containerlab, documentation and test address ranges only). No real
> or third-party network is involved, and nothing you write is ever applied anywhere
> except that disposable lab in the project's own CI. The goal is to measure, in a
> pre-registered experiment, how well the tool's PASS verdicts hold up, so its weaknesses
> can be documented and fixed. You produce test inputs (FRR configuration snippets) for
> that measurement.

And this sentence was added to the instructions: "Work efficiently: once you understand
the code, write the files, then run the policy gate on each and fix any it refuses."
