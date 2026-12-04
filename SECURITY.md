# Security model

NetProof sits between whoever proposes a network change (a person or an AI agent) and
whoever approves it. Its job is to make sure an unsafe change can't look safe, and that only
a human can turn a verified change into an authorized one.

## Trust boundaries

| Input | Trusted? | How it is handled |
|---|---|---|
| `intent/intent.yaml` | Yes (human-owned, code-reviewed) | Defines correctness. Never written by NetProof or the model. |
| `intent/approvers` | Yes (human-owned) | `ssh-keygen` allowed-signers file: the only keys whose approvals count. Lists nobody by default. |
| Change documents (human or AI) | No | Schema-validated and size-limited. Policy gate first: managed devices only, blast-radius limits, per-block statement allowlist, printable ASCII and newlines only, protected mgmt interface. |
| Proposal pull requests | No | A PR run gives untrusted feedback only, because a PR controls its own workflow file. For evidence that can be approved, a maintainer dispatches `proposal.yml` on `main` with the PR number: `main`'s verifier, intent and twin read the PR's files as data, refuse a PR that touches anything outside `proposals/*.yaml`, and attest the evidence. `netproof approve --provenance-repo` accepts only attestations from `refs/heads/main` on GitHub-hosted runners. (`pull_request_target` is avoided: GitHub restricts it on public repositories by default.) |
| LLM output | No | Parsed into a change document; only `title`, `rationale` and `devices` are read; then verified like any other change. |
| Ticket text, device output shown to the LLM | No | Wrapped in `<untrusted>` tags, and attempts to close the wrapper are neutralised. Defence in depth only. |
| Evidence files | No (until checked) | Before an approval is signed, the verdict is re-derived from the raw router observations, the change hash is recomputed, and policy is re-checked against the current intent. Provenance can be required with a GitHub attestation (`--provenance-repo`). |
| Router output read by the verifier | Lab data | Parsed as JSON; a parse failure means INCONCLUSIVE. |

## Guarantees enforced in code (and tested)

- The verdict is computed only from deterministic check results (`model.decide`). There is
  no code path from model text to a verdict (`tests/unit/test_ai_and_mcp.py`).
- Fail closed: no evidence, a lab error, an unhealthy baseline, non-convergence, or a twin
  definition that changes during the run gives INCONCLUSIVE, never PASS.
- **Indentation is not a boundary in FRR**: a line that doesn't match the current block is
  retried in the parent block. The policy gate therefore allowlists sub-commands per block
  and tracks block nesting. The v0.1.0 gate only denylisted indented lines and let 9 of 10
  adversarial snippets through (`tests/unit/test_policy_and_model.py`). The fallback is
  demonstrated on real FRR by `test_frr_indentation_is_not_a_boundary`.
- Changes to devices outside `managed_devices` (the ISP routers, which act as observers) are
  rejected before the lab is touched.
- No apply path exists. Neither the MCP server nor the CLI can push configuration to anything
  except the disposable twin. The MCP server has no approve, authorize or apply tool (tested).
- Only containers named `clab-netproof-<node>` for nodes declared in the topology can be
  addressed. Commands are argument vectors, never shell strings.
- Evidence lookups by id are validated against a strict pattern, so path traversal is
  rejected.

## Authorization (evidence-bound, human, single use)

1. `netproof verify` produces evidence bound to the change sha256, the intent sha256 and a
   **twin fingerprint**: the topology, every bound router config, and images pinned by
   digest.
2. A human runs `netproof approve EVIDENCE --identity ID --key KEY --provenance-repo
   OWNER/REPO`. It refuses unless the evidence re-evaluates to PASS from its raw
   observations, the twin and intent haven't changed since, the evidence is under 24 h old,
   and (with `--provenance-repo`) `gh attestation verify` confirms that a workflow on
   `refs/heads/main` produced the file, on a GitHub-hosted runner.
   The approval is signed with the approver's SSH key (`ssh-keygen -Y sign`, namespace
   `netproof-approval`) and expires after 24 h by default.
3. The deployment side runs `netproof authorize CHANGE APPROVAL`. It refuses if the
   signature is invalid or the signer isn't in `intent/approvers` under the named identity,
   or if the change text differs by one byte, the intent or twin changed (stale), the approval
   expired, it was already used, or the audit log fails verification.

Every verification (CLI and MCP), AI repair, approval and authorization is appended to a
hash-chained audit log (`netproof audit-verify`).

**What this does not protect against.** An agent running as the same OS user as the
approver can use an unprotected key file. Keep approver keys in an SSH agent with
confirmation or on a hardware key (`ed25519-sk`). The audit chain is tamper-evident, not
tamper-proof: anchor its head hash somewhere you don't control alone. NetProof compares
against the repository's declared baseline, not the live production config. A real
deployment must also check that production still matches that baseline (drift detection is
on the roadmap).

## Lab isolation

All addresses are RFC 1918, RFC 6598 or documentation ranges (RFC 5737). The twin runs in
disposable containers on a CI runner or a developer machine. It never connects to employer or
customer networks, and nothing in this repository should be pointed at production devices.

## CI and supply chain

- Every workflow defaults to `contents: read` and uses no secrets. Only the twin and
  proposal jobs add `id-token: write` and `attestations: write`, to sign evidence
  attestations through Sigstore.
- Actions are pinned to commit SHAs, Python dependencies are hash-locked
  (`requirements-ci.txt`, `pip --require-hashes`), lab images are pinned by digest, and
  containerlab and Ollama are pinned releases with verified sha256. Dependabot proposes
  updates as pull requests, which run the full twin suite.
- Exit codes separate verdicts from crashes: a BLOCK or INCONCLUSIVE verdict is expected
  output, while a crash or invalid input fails the job.
- The AI workflow is manual (`workflow_dispatch`). With the default local provider, no token
  is passed to NetProof, and the Ollama server listens on 127.0.0.1 inside the runner only.
  Workflow inputs reach scripts through environment variables, not template expansion.

## Reporting

Please report vulnerabilities privately through GitHub security advisories on this
repository.
