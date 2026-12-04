# Security model

NetProof sits between whoever proposes a network change (a person or an AI agent) and
whoever approves it. Its job is to make sure an unsafe change can't look safe.

## Trust boundaries

| Input | Trusted? | How it is handled |
|---|---|---|
| `intent/intent.yaml` | Yes (human-owned, code-reviewed) | Defines correctness. Never written by NetProof or the model. |
| Change documents (human or AI) | No | Schema-validated and size-limited. Policy gate first: managed devices only, blast-radius limits, statement allowlist, ASCII only, protected mgmt interface. |
| LLM output | No | Parsed into a change document; only `title`, `rationale` and `devices` are read; then verified like any other change. |
| Ticket text, device output shown to the LLM | No | Wrapped in `<untrusted>` tags, and attempts to close the wrapper are neutralised. Defence in depth only. |
| Router output read by the verifier | Lab data | Parsed as JSON; a parse failure means INCONCLUSIVE. |

## Guarantees enforced in code (and tested)

- The verdict is computed only from deterministic check results (`model.decide`). There is
  no code path from model text to a verdict (`tests/unit/test_ai_and_mcp.py`).
- Fail closed: no evidence, a lab error, an unhealthy baseline or non-convergence gives
  INCONCLUSIVE, never PASS.
- Changes to devices outside `managed_devices` (the ISP routers, which act as observers) are
  rejected before the lab is touched.
- No apply path exists. Neither the MCP server nor the CLI can push configuration to anything
  except the disposable twin.
- Only containers named `clab-netproof-<node>` for nodes declared in the topology can be
  addressed. Commands are argument vectors, never shell strings.
- Evidence lookups by id are validated against a strict pattern, so path traversal is
  rejected.

## Lab isolation

All addresses are RFC 1918, RFC 6598 or documentation ranges (RFC 5737). The twin runs in
disposable containers on a CI runner or a developer machine. It never connects to employer or
customer networks, and nothing in this repository should be pointed at production devices.

## CI

- Pull-request workflows run with `contents: read` and no secrets.
- The AI workflow is manual (`workflow_dispatch`) and its token has `models: read` plus
  `contents: read`. With the default local provider the token isn't passed to NetProof at all.
  Workflow inputs reach scripts through environment variables, not template expansion.
- containerlab and Ollama are installed from pinned releases and their sha256 is verified.
  The Ollama server listens on 127.0.0.1 inside the runner only.

## Not yet implemented (see the roadmap)

Hash-bound approval (approve exactly the sha256 that passed), an append-only audit log, and
separating the verifier's runtime from the agent's. Until then, a PASS is advice to a human
reviewer, not an authorization.

## Reporting

Please report vulnerabilities privately through GitHub security advisories on this
repository.
