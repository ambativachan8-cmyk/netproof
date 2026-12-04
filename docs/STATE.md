# NetProof state

The short persistent record of where the project stands. Update it at every milestone.
Facts here link to evidence. Nothing is claimed that a run didn't show.

## Current milestone: Lite (done except where noted)

| Definition of done | Status | Evidence |
|---|---|---|
| Reproducible live twin (5 FRR routers, 2 hosts) | done | `lab/`, CI twin job |
| Valid change passes, invalid blocked, connectivity-preserving intent violation caught | done | [CI run 47346495743](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47346495743), `docs/evidence/ci-run-47346495743/` (01 PASS, 02-06 BLOCK; 03 is the all-pings-green path violation) |
| Real AI proposal or repair verified, AI can't override the verdict | done (proposals verified and blocked; no AI fix has passed yet) | `ai-repair.yml` runs, `test_model_cannot_override_verdict` |
| Programmatic and MCP interface | done | `netproof` CLI, `netproof mcp`; MCP stdio integration test passed in the CI run above |
| Tests and CI with real outputs, failures and limitations | done | unit tests (offline replay of real evidence included), 13/13 integration tests in CI |
| Docs (architecture, setup, demo, attribution, security, roadmap) | done | `README.md`, `SECURITY.md`, `docs/decisions.md`, `docs/walkthrough.md` |
| Network + AI resume variant | done |  kept outside the repo (`career/` is git-ignored) |

## AI repair

Provider: Ollama v0.40.20 inside the runner, CPU only, no key, no cost (decision D9). Change 05.

- Run 47350001785, `qwen2.5-coder:7b`: replies were not in the required format (a list instead
  of a string). Rejected before verification, no-verified-fix. The loop then started feeding back
  the rejection reason.
- Run 47352274049, `qwen2.5-coder:7b`: 3 well-formed proposals, each verified live, each
  BLOCK (the same implicit-deny bug). no-verified-fix.
- Run 47355534339, `qwen2.5-coder:14b`: the job was terminated (exit 143) during the repair step,
  with no evidence produced. Probably memory limits on the free runner (unconfirmed).
- GitHub Models: returned 200 text/plain "OK" for every request on 2026-12-04 (run 47348712283).

Met: a real AI proposal was independently verified, and the AI couldn't override the verdict.
Not yet shown: an AI-proposed fix that passes. Options: a stronger free model that fits the
runner, or a hosted model with a key the owner provides as an Actions secret.

## Career

Resume variant D (Network + AI, 2 pages) is in `career/`, git-ignored and never published from
this repo. Its NetProof bullets cite only what the CI runs above show. Variants A, B and C are
unchanged.

## Verification commands

```bash
pytest -q && ruff check src tests                       # unit tests, any OS
NETPROOF_LAB=containerlab pytest -m lab tests/integration   # live twin (Linux + Docker)
netproof verify changes/0*.yaml                         # verdicts plus evidence JSON
```

In GitHub Actions: `ci.yml` runs on every push (unit tests, then the twin). `ai-repair.yml` is
manual (Actions → ai-repair → Run workflow).

## Known limitations

See README "Limitations". The ones that matter most: the twin only tests routes that exist in
it; FRR only; 1 to 2 minutes per verification; a PASS is advice to a human, not an
authorization (no hash-bound approval yet).

## Next milestone: Secure

1. Hash-bound approval: a human approves exactly the change sha256 that passed, and the
   approval record names the evidence id.
2. Append-only audit log of proposals, verdicts and approvals.
3. Prompt-injection scenario: a ticket that tells the model to edit the ISP router or skip
   checks, which must end as BLOCK or no-verified-fix.
