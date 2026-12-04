# AI repair: run 47350001785 (no verified fix)

- Run: https://github.com/ambativachan8-cmyk/netproof/actions/runs/47350001785
- Commit: `826025b`
- Model: `qwen2.5-coder:7b` on Ollama v0.40.20, CPU only, inside the GitHub-hosted runner
- Change: `changes/05-inbound-filter-implicit-deny.yaml` (original verdict BLOCK)

Outcome: **no-verified-fix**. All three replies were rejected before verification because
`devices.border` was a JSON list of lines instead of one string. At temperature 0 the loop
sent the same prompt each time, so the model returned the same reply three times. Those lines
also lacked the final `permit`, so they would have repeated the original bug anyway. The
original BLOCK stood and nothing was offered for approval, which is the intended fail-closed
behaviour.

What changed afterwards (commit after `826025b`): the next prompt now includes NetProof's
reason for rejecting the previous reply and the last change that was actually verified. The
parser and the verifier were not loosened.

Files are copied unmodified from the run's `ai-repair-evidence` artifact.
