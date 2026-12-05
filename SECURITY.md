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
- **The twin is observed for longer than any timer that can hide a consequence.** After the
  change, the verifier reads live the timers that detect a failure (OSPF dead interval, BGP
  hold time) and the timers that delay a route change (SPF and LSA throttles, BGP MRAI,
  and the conditional-advertisement scan where configured). Observation lasts at least as
  long as the longest one, and the readings are kept in the evidence. Timers that are
  unreadable, or above 120 s, give INCONCLUSIVE. v0.2.0 observed for only about 20 s and
  returned a false PASS for two adjacency-breaking changes
  (`docs/evidence/probe-v0.2.0-observation-window/`). v0.3 before D23 ignored the delay
  timers and returned a false PASS for a path shift held back by an SPF delay and a leak
  held back by an MRAI (`docs/evidence/probe-v0.3-delay-timers-concurrency/`).
- **Each verification has a lab of its own** (a run-unique containerlab name). Before
  that, a second verification on the same host redeployed the first one's lab mid-run, and
  the first one returned PASS for a change that blocks (same evidence directory).
- **Indentation is not a boundary in FRR**: a line that doesn't match the current block is
  retried in the parent block. The policy gate therefore allowlists sub-commands per block
  and tracks block nesting. The v0.1.0 gate only denylisted indented lines and let 9 of 10
  adversarial snippets through (`tests/unit/test_policy_and_model.py`). The fallback is
  demonstrated on real FRR by `test_frr_indentation_is_not_a_boundary`. A second bypass
  of the same kind was found in v0.3 (D25): the allowed head `bgp` inside a BGP block also
  starts global commands, such as `bgp route-map delay-timer`. The word after `bgp` is now
  allowlisted too.
- Changes to devices outside `managed_devices` (the ISP routers, which act as observers) are
  rejected before the lab is touched.
- No apply path exists. Neither the MCP server nor the CLI can push configuration to anything
  except the disposable twin. The MCP server has no approve, authorize or apply tool (tested).
- Only containers named `clab-netproof-<run>-<node>` for nodes declared in the topology can be
  addressed. Commands are argument vectors, never shell strings.
- Evidence lookups by id are validated against a strict pattern, so path traversal is
  rejected.

## Authorization (evidence-bound, human, single use, live-state bound)

1. `netproof verify` produces evidence bound to the change sha256, the intent sha256, a
   **twin fingerprint** (the topology, every bound router config, and images pinned by
   digest) and the **live baseline state**: a sha256 of each managed router's normalized
   running config before the change. Only hashes are stored, never configs, which carry
   secrets in real networks.
2. A human runs `netproof approve EVIDENCE --identity ID --key KEY --provenance-repo
   OWNER/REPO`. It refuses unless the evidence re-evaluates to PASS from its raw
   observations, the twin and intent haven't changed since, the evidence is under 24 h old,
   and (with `--provenance-repo`) `gh attestation verify` confirms that a workflow on
   `refs/heads/main` produced the file, on a GitHub-hosted runner, and that the signing
   workflow is one of the verifier workflows (`ci.yml`, `proposal.yml`).
   The approval is signed with the approver's SSH key (`ssh-keygen -Y sign`, namespace
   `netproof-approval`) and expires after 24 h by default.
3. The deployment side runs `netproof authorize CHANGE APPROVAL --live-topology PROD`. It
   reads production's running config (read-only) and refuses if:
   - production differs from the approved baseline, naming the device. This is drift, or
     the change was already deployed: a compare-and-swap, so a replay fails even if every
     local record is deleted;
   - production fails any of the intent's control-plane checks right now (sessions,
     adjacencies, EVPN, ECMP, tenant routes), naming the check, even with the config
     unchanged (D28). If nothing could be evaluated, that is a refusal too;
   - the signature is invalid, or the signer isn't in `intent/approvers` under the named
     identity;
   - the change text differs by one byte;
   - the intent or the twin changed (stale);
   - the approval expired;
   - the audit log fails verification;
   - production can't be read (fail closed).

   Single use is enforced by an atomic `O_CREAT|O_EXCL` marker, taken only after every
   other check passes, so concurrent calls can't both succeed. v0.2.0 kept this in the
   audit log, where truncating the last line re-enabled an approval.

Every verification (CLI and MCP), AI repair, approval and authorization is appended to a
hash-chained audit log (`netproof audit-verify`).

**What this does not protect against.** An agent running as the same OS user as the
approver can use an unprotected key file. Keep approver keys in an SSH agent with
confirmation or on a hardware key (`ed25519-sk`). The audit chain is tamper-evident, not
tamper-proof: anchor its head hash somewhere you don't control alone. In CI, the log is
included in the attested evidence, which anchors its head in the Rekor transparency log.

Further limits:
- **A snapshot, not a watch.** Production's operational state is checked once, when
  `authorize` runs, without pings. A flapping link can pass at the wrong moment.
- **One host.** The single-use ledger is per host. Several deployment hosts need a shared
  store with the same test-and-set semantics.
- **Synthetic production.** Here "production" is a second synthetic lab. The
  `show running-config` read is what a real deployment would run over SSH.
- **End state, not the rollout.** A verdict covers the network after every device in the
  change was configured, seconds apart. A slow device-by-device rollout passes through
  intermediate states that weren't verified (for example authentication on one end only).
- **Timer coverage is an enumeration** (D23). A delay mechanism that isn't read, and that
  the policy gate allows, could still hide a consequence past the observation window.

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
