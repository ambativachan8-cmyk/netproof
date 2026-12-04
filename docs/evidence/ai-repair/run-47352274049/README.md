# AI repair: run 47352274049 (three AI proposals verified, all blocked)

- Run: https://github.com/ambativachan8-cmyk/netproof/actions/runs/47352274049
- Commit: `9d341d0`
- Model: `qwen2.5-coder:7b` on Ollama v0.40.20, CPU only, inside the GitHub-hosted runner
- Change: `changes/05-inbound-filter-implicit-deny.yaml` (original verdict BLOCK)

Outcome: **no-verified-fix**. With the rejection feedback added after run 47350001785, every
reply was well-formed, so all three AI proposals were applied to a fresh twin and verified
(about 61-65 s each). All three got the verdict **BLOCK** for the same reason as the original:
the proposed `FROM-ISP` prefix-list ends without a final `permit`, so its implicit deny drops
the providers' default route. The twin showed r1 with no route to `198.51.100.1`, and both
Internet pings failed. The model repeated the bug three times even though it was shown the
evidence each time. The gate stopped every proposal, and nothing was offered for approval.

LLM latency (from the run's Ollama log): 8 min 30 s for the first call (model load plus
prompt), then 1 min 40 s per call.

Files are copied unmodified from the run's `ai-repair-evidence` artifact. The proposal
reports (`*-ai-r1/2/3-*.json`) are replayed offline by `tests/unit/test_replay_evidence.py`.
