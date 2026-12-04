# NetProof: repository instructions

AI proposes. Deterministic verification decides. Humans authorize.
Verifies network changes against `intent/intent.yaml` in a live containerlab + FRR twin.
Current state, verified results and the next milestone are in `docs/STATE.md`. Read it first.

## Layout
- `lab/`: containerlab topology plus FRR configs (5 routers, 2 hosts). Synthetic addressing only.
- `intent/intent.yaml`: the human-owned definition of correct. The code never writes it.
  `intent/approvers`: human-owned allowed-signers file (empty). Never add keys on anyone's behalf.
- `changes/NN-*.yaml`: example changes. `changes/expected.yaml` holds hand-reasoned verdicts
  (the verifier never reads it).
- `src/netproof/`: `model` (types, verdict rule), `policy` (pre-lab gate), `lab` (containerlab
  driver), `checks` (collect is live, evaluate is pure), `verify` (pipeline), `ai` and `repair`
  (untrusted proposer), `approval` (signed, evidence-bound human authorization), `audit`
  (hash-chained log), `mcp_server`, `cli`.
- `proposals/`: agent or human proposals arrive here as PRs (`proposal.yml`).
- `tests/unit` runs anywhere (fakes are SYNTHETIC). `tests/integration` needs the live twin.

## Commands
- Setup: `uv venv --python 3.12 .venv && uv pip install -e ".[dev]"` (or `pip install -e ".[dev]"`)
- Unit tests and lint: `pytest -q && ruff check src tests`
- Live twin (Linux + Docker + containerlab 0.83.0 only; this Windows laptop has no Docker):
  `NETPROOF_LAB=containerlab pytest -m lab tests/integration`, or `netproof verify changes/0*.yaml`
- The live twin runs in GitHub Actions (`ci.yml` twin job). The AI repair loop is in `ai-repair.yml`
  (manual dispatch).

## Non-negotiables (enforced by code and tests; keep it that way)
- Fail closed: PASS needs evidence and zero fails or errors (`model.decide`). Never add a PASS shortcut.
- No apply path to any real network. The MCP server has no apply, approve or authorize tool.
- Never sign approvals as a real person. Demos use throwaway keys, labelled as such.
- Policy gate: sub-commands are allowlisted per block (FRR ignores indentation, see D13).
- CI: actions pinned to SHAs, deps hash-locked (`requirements-ci.txt`), images pinned by digest.
- LLM output only ever becomes a `Change` that is re-verified. Never let model text reach a verdict.
- New scenarios get an `expected.yaml` entry reasoned out by hand, never copied from tool output.
- Never fabricate results, metrics or adoption. Evidence in `docs/evidence/` comes from real CI runs, with run URLs.
- No secrets in the repo, in logs or in PR workflows. PR workflows stay `contents: read`.
