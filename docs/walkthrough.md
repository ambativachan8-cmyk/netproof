# Walkthrough: how NetProof works, file by file

Read this once with the code open. After it you should be able to explain every verdict
NetProof produces, and why the design is the way it is.

## 1. The one-sentence model
A change is just text. NetProof never trusts text: it applies the text to a throwaway
network made of real routers and checks what those routers *do*, against a list of things a
human said must stay true.

## 2. Follow one change through the code

Take `changes/03-ospf-cost-path-shift.yaml` (raise the OSPF cost on r1's uplink):

1. **`model.parse_change`** validates the YAML (id format, non-empty config per device, 20 KB
   cap) and computes `sha256` over the id and config only. The title and rationale are prose
   and are excluded, because prose can't change what gets applied.
2. **`policy.check_policy`** asks whether the change is *allowed to be tested*. `r1` is in
   `managed_devices`. One device is within the blast radius. `interface eth1` is an allowed
   top-level statement and `eth1` isn't the protected management interface. Pass.
3. **`verify._run_in_lab`**:
   - `lab.deploy()` runs `containerlab deploy --reconfigure`: a fresh twin every time.
   - `checks.wait_for_convergence(..., until=baseline_healthy)` polls until the control plane
     signature is stable for three polls in a row *and* the baseline meets the intent.
     Otherwise INCONCLUSIVE: if the baseline is broken, a later failure can't be blamed on
     the change.
   - `lab.frr_dryrun()` runs `vtysh --dryrun --inputfile`, so FRR's own parser checks syntax.
   - `lab.frr_apply()` runs `vtysh --inputfile` (the same mechanism `frr-reload.py` uses),
     then `clear bgp * soft` so BGP policy re-runs immediately.
   - Wait for convergence again, then collect the observations.
4. **`checks.evaluate_control_plane`** compares the observations with the intent:
   - The BGP sessions are still Established, so pass.
   - Each ISP still receives exactly `203.0.113.0/24`, so pass.
   - Every router still has its Full OSPF adjacencies, so pass.
   - The **path** walk from r1 towards 198.51.100.1: r1's selected route is now
     `0.0.0.0/0 via 10.0.3.1`. `address_owners` maps that IP to r2, so the walk continues on r2,
     then border (BGP route via 100.64.1.1), then isp-a (connected). The walked path is
     `[r1, r2, border, isp-a]`, but the intent says `[r1, border, isp-a]`. **Fail.**
5. **`checks.evaluate_pings`**: all three pings succeed. That's the point of this scenario:
   connectivity is preserved but the intent is violated.
6. **`model.decide`**: one fail, so BLOCK. The evidence JSON stores every check result and
   every raw FRR JSON response, so anyone can replay the decision.

## 3. Why each design choice (likely interview questions)

**Why not just ask the LLM to review the change?** Its review is probabilistic, shares the
blind spots of the draft, and can't be audited. Routing behaviour is deterministic, so check
it deterministically. The LLM is useful for drafting and repairing, and every draft goes back
through the gate.

**Why a live twin instead of Batfish?** Batfish models the configuration. The twin runs the
real routing code, so it catches emergent behaviour: the RFC 8212 default (scenario 04), the
prefix-list implicit deny (05), SPF tie-breaks (03), and lab or ops artefacts such as the
management default route (decision D12). The cost is coverage: a twin tests only the routes
that exist in it. Batfish's symbolic analysis covers *all* routes, which is why it's on the
roadmap as a complementary pre-gate, not a replacement.

**Why observe exports at the ISP, not on the border?** `advertised-routes` on the border shows
what the border *thinks* it sent. The ISP's received table shows what actually arrived after
both sides' policies. Verify at the receiver.

**Why a FIB walk and not traceroute?** It's deterministic, it doesn't depend on ICMP
rate-limits or TTL handling, and it shows ECMP branches explicitly. Pings cover the data plane
separately.

**Why does an unhealthy baseline give INCONCLUSIVE rather than BLOCK?** Because the change
didn't cause it. Blaming the change would be a false accusation, and passing it would be a
false assurance. INCONCLUSIVE says "fix the twin first".

**Why does `clear bgp * soft` matter?** FRR batches route-map changes behind a delay timer. If
you read state too early, you see the *old* policy and could PASS a leak. Soft clear plus
stability polling closes that window (decision D7).

**What stops an AI from "fixing" a leak by editing the ISP router?** The policy gate: only
`managed_devices` can change (scenario 06, rejected before deployment). This is the
network-change version of a coding agent editing the tests to make them pass.

**What if the model writes `"verdict": "PASS"` in its output?** `ai.parse_proposal` reads only
`title`, `rationale` and `devices`. The verdict comes from `model.decide` over check results.
There's a unit test for exactly this (`test_model_cannot_override_verdict`).

**How would this scale?** Verify only the devices and flows a change touches, run twins in
parallel in CI, keep fresh-twin isolation per change, and add the Batfish pre-gate so cheap
exhaustive checks run before the expensive live ones.

**What can't it catch?** Hardware, optics, scale, real traffic load, vendor-specific
behaviour (it's FRR only), timers in production, and anything not described by intent. A PASS
is evidence for a human approver, not an authorization.

**Why isn't a PASS enough to deploy?** A PASS says the twin, as defined at that moment,
behaved correctly with that exact text. Authorization has to bind to all three: the change
hash, the intent hash and the twin fingerprint. It has to come from someone other than the
proposer (an SSH signature from a key in `intent/approvers`), and it has to be single use. Change
any of them and `authorize` refuses. That's decision D14.

**How do you know the evidence wasn't edited?** Two independent checks. `approve` re-derives
the verdict from the raw router JSON instead of reading the `verdict` field. With
`--provenance-repo`, it also requires a Sigstore attestation, made by a workflow on `main`, for
that exact file. A forged BLOCK→PASS file fails both (see
`docs/evidence/external-agent/run-47369711802/approval-demo-transcript.txt`).

**Does NetProof need its own LLM?** No. Any agent can propose; NetProof only verifies. Claude,
working as an external agent, repaired the unseen change 07 through a pull request, and the
base branch's verifier passed it (D17). The in-repo repair loop is optional and measured
separately. With a local 7B model it hasn't produced a passing fix.

**What did you get wrong?** The v0.1.0 policy gate assumed indentation scopes FRR commands.
It doesn't: FRR retries an unmatched line in the parent block, so 9 of 10 adversarial
snippets passed the gate. The fix allowlists sub-commands per block, and a live test now
demonstrates the FRR behaviour (D13).

## 4. Debugging story worth telling
The first CI run never produced a healthy baseline. A raw state dump showed that OSPF and BGP
were perfect, but every router had a *kernel* default route out of the containerlab management
interface (admin distance 0), which beat the routing-protocol defaults. Traffic was going out
the management network. The fix is to delete that route at deploy time (the lab equivalent
of a management VRF). The lessons: check forwarding, not just protocol state, and fail closed,
so a broken lab shows up as INCONCLUSIVE instead of a false PASS.

## 5. Files at a glance
| File | Responsibility |
|---|---|
| `src/netproof/model.py` | Change/Intent types, change hash, the verdict rule `decide` |
| `src/netproof/policy.py` | Pre-lab gate: scope, blast radius, statement allowlist, mgmt protection |
| `src/netproof/lab.py` | containerlab lifecycle, `docker exec`, vtysh dry-run and apply. No shell strings |
| `src/netproof/checks.py` | Collect (live FRR JSON) and evaluate (pure). FIB walk. Convergence detection |
| `src/netproof/verify.py` | Pipeline orchestration, fail-closed handling, evidence file |
| `src/netproof/ai.py` | OpenAI-compatible client, prompts with untrusted wrapping, proposal parsing |
| `src/netproof/repair.py` | Bounded repair loop (max 3); outcome read only from verdicts |
| `src/netproof/approval.py` | Signed, evidence-bound approvals; stale-state and single-use checks |
| `src/netproof/audit.py` | Hash-chained, append-only audit log |
| `src/netproof/mcp_server.py` | MCP tools for agents. No apply, approve or authorize tool |
| `src/netproof/cli.py` | `netproof verify / policy / repair / propose / mcp` |
