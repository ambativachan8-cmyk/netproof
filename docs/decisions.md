# Design decisions

Short records of the decisions that shape NetProof, including the ideas we rejected.
Newest last. Each one says what we gave up.

## D1. The live twin is the authority, not a model of the network
Verdicts come from routing state observed on real FRR 10.7.1 routers after the change is
applied: BGP session state, the prefixes each ISP actually received, hop-by-hop FIB lookups,
and pings. Nothing is predicted from a model of the configuration.
*Why:* this is what "it works on the router" means, and it catches behaviour that config
analysis can miss: RFC 8212 defaults, implicit denies, OSPF SPF tie-breaks, convergence.
*Gave up:* exhaustiveness. A twin only exercises the routes and flows that exist in it (see D3).

## D2. Batfish deferred from Lite
Batfish's FRR support is weaker than its IOS/EOS/Junos support, and our earlier private
prototype already had a Batfish-plus-IOS static verifier. Lite proves the live path first.
*Planned:* Batfish as an exhaustive static pre-gate (searchRoutePolicies over all
announcements) in a later increment, if it parses this FRR config without warnings.

## D3. Known coverage gap: a leak needs a route to leak
A leak shows up only if the twin's BGP table holds a route that the faulty policy would
export. The ISP simulators send real routes (a default route plus one /24 each) so transit
leaks are observable, but a policy that would leak a prefix nobody announces passes
unnoticed. Mitigations, in order: more representative announcements in the twin; Batfish
symbolic analysis (D2).

## D4. FRR's own parser is the syntax gate
`vtysh --dryrun --inputfile` validates a change with the same parser the router uses, so
NetProof never parses FRR syntax itself.

## D5. Changes are incremental snippets, applied to a fresh baseline every time
A change is FRR config applied on top of the running baseline, the way an engineer applies a
change in a maintenance window. Every verification deploys a fresh twin and must first prove
the baseline is healthy. *Gave up:* speed (about 1 to 2 minutes per change) in exchange for
results that can be attributed to the change.

## D6. Policy gate before the lab, outcome checks after
Scope rules (managed devices only, blast radius, a statement allowlist, the protected
management interface) are checked before anything runs. This stops changes that would "fix"
a check by editing the observer (an ISP router) or that touch out-of-scope config.

## D7. Convergence is detected, not assumed
After applying, NetProof runs `clear bgp * soft`, waits at least 8 seconds, then polls until
the control-plane signature is unchanged for three polls in a row (timeout means
INCONCLUSIVE). A fixed sleep would risk a false PASS: reading state before the leak
propagates.

## D8. The model is an untrusted proposer
LLM output is parsed into a change document (title, rationale, devices) and goes through
exactly the same policy gate and twin as a human change. Any other fields (for example
`"verdict": "PASS"`) are ignored. Ticket text and device output reach the model wrapped in
`<untrusted>` tags. That is defence in depth, not the control: the control is that the model
has no path to a verdict, no credentials and no apply tool.

## D9. LLM provider: any OpenAI-compatible endpoint; in CI, a local open-weights model
The client is about 50 lines of stdlib code, so any OpenAI-compatible endpoint works through
`NETPROOF_LLM_BASE_URL`, `NETPROOF_LLM_MODEL` and `NETPROOF_LLM_TOKEN`. No vendor SDK.

The first choice was GitHub Models: free, and no new secret (`GITHUB_TOKEN` with
`models: read`). It didn't work. On 2026-12-04 `https://models.github.ai/inference/chat/completions`
answered every request, authenticated or not, with HTTP 200, `text/plain`, body `OK`
(ai-repair run 47348712283). The repair loop failed closed: the original BLOCK stood, and all
three attempts were recorded as `no-usable-proposal`. I had first concluded the endpoint
worked because I checked only the status code. Lesson: validate the response body, not just
the status. The client now reports a non-JSON reply with its content type and first bytes.

`ai-repair.yml` now defaults to Ollama (MIT, pinned release, sha256-verified) serving an
open-weights model inside the runner. No key, no cost, and the prompts never leave the
runner. A small CPU model is slower and weaker than a hosted frontier model. That's
acceptable because the twin, not the model, decides. A weak model shows up as
`no-verified-fix`, never as a wrong PASS. GitHub Models stays selectable (`provider` input).

## D10. MCP server exposes verify, never apply
Tools: `get_intent`, `list_example_changes`, `check_policy_only`, `verify_change`,
`get_evidence`. Without a live twin, `verify_change` returns INCONCLUSIVE rather than a
policy-only PASS.

## D11. Fail closed everywhere
PASS needs at least one check, zero failures and zero errors. Any definite failure means
BLOCK. Lab errors, an unhealthy baseline, non-convergence or a missing twin mean INCONCLUSIVE.

## D12. The management network must not carry routed traffic
Debugging the first twin run showed that containerlab gives every node a kernel default route
out of `eth0` (the management network, admin distance 0). It beat the OSPF and BGP defaults,
so routed traffic was handed to the management network. OSPF, BGP and the exports all looked
healthy. Only forwarding was wrong: the baseline never became intent-compliant, so every
verification timed out as INCONCLUSIVE rather than passing, and a raw state dump
(`lab-smoke.yml`) showed `K>* 0.0.0.0/0 via 172.20.20.1, eth0` as the selected route on r1. The
routers now delete that route at deploy time, the lab equivalent of a management VRF. Two
lessons: check forwarding, not just protocol state, and let fail-closed timeouts surface
lab faults instead of masking them.

## D13. The policy gate allowlists sub-commands per block (bypass found in v0.1.0)
The v0.1.0 gate checked top-level statements against an allowlist but indented lines only
against a denylist, on the assumption that indentation scopes a command. It doesn't in FRR: a
line that doesn't match the current block is retried in the parent block.
`test_frr_indentation_is_not_a_boundary` shows it on real FRR. An indented `ip prefix-list`
inside an interface block creates the prefix-list. So `interface eth1` + `interface eth0` +
`shutdown`, an indented `no router bgp 65001`, or `exit` into exec mode passed the gate (9 of
10 adversarial snippets). The gate now tracks block nesting and allowlists the sub-command
heads valid in each block. Change text must be printable ASCII plus `\n`, so the gate and
FRR split lines the same way. Lesson: model the parser you are guarding, not the syntax you
expect.

## D14. Authorization is a signed human act bound to hashes, not a flag
Rejected: an "approved: true" field, a PR merge as approval, or an approve tool on the MCP
server. All of those can be produced by the same actor that wrote the change. An approval is
an SSH signature (`ssh-keygen -Y`, the same mechanism git uses for commit signing; no new
dependency, and asymmetric, so the verifying side holds no secret) over the change sha256,
the intent sha256 and the twin fingerprint. Before signing, the verdict is re-derived from the
raw router observations, so an edited verdict or edited results can't be approved.
`authorize` is single use (recorded in the audit log) and refuses anything that has moved
since.

## D15. Stale-state protection = twin fingerprint + intent hash + expiry
A PASS is only meaningful against the baseline it ran on. The fingerprint hashes the
topology, every bound router config and the images, which are now pinned by digest. It is
checked at the start and end of a run (a change mid-run means INCONCLUSIVE), when approving,
and when authorizing. Evidence older than 24 h can't be approved, and approvals expire after
24 h. Not covered: drift between the declared baseline and live production. That needs a
production read, which is outside a lab-only project. (Superseded by D19: the production read is done
against a second synthetic lab.)

## D16. Evidence provenance from Sigstore attestations, only from main
Evidence files are plain JSON, so anyone can edit one. CI attests them with
`actions/attest-build-provenance`, which is free for public repositories and recorded in the
Rekor transparency log. `approve --provenance-repo` runs `gh attestation verify --source-ref
refs/heads/main --deny-self-hosted-runners`, so evidence from a PR's own workflow run, which
the PR could have modified, is never approvable.

## D17. Agent proposals arrive as pull requests; trusted runs are dispatched from main
`pull_request_target` would run the base branch's verifier automatically, but GitHub
restricts it on public repositories by default (the first proposal run failed at startup),
and relaxing that policy is the wrong trade. Instead, PR runs give fast, untrusted feedback,
and a maintainer dispatches `proposal.yml` on `main` with the PR number. That run treats the
PR's files as data and attests the evidence. This also answers whether NetProof needs its own
strong model: it doesn't. An external agent (here Claude in Claude Code) proposed the repair
for change 07, and NetProof verified it like any other change (PASS, run 47369711802). The
in-repo repair loop stays as a measured, optional component.

## D18. Observe for at least the longest failure-detection timer
v0.2.0 observed for about 20 s after a change. That is less than FRR's default 40 s OSPF dead
interval, and on real FRR it returned PASS for one-sided OSPF authentication and a passive
uplink (probe runs 47383775415 and 47384123119). Both keep the neighbor FULL until the dead
interval expires.

A fixed longer sleep would be wrong for any network with other timers. The verifier
therefore reads the OSPF dead intervals and BGP hold times live from the routers the intent
observes, after the change (a change can raise them), and observes at least that long.
Unreadable timers are INCONCLUSIVE, and so are timers over 120 s: a change could set an
18-hour dead interval to hide a failure.

Cost: about 40 s more per verification with default timers. That is the honest price of
soundness. Production networks that run BFD or fast hellos get a shorter window
automatically.

## D19. Authorization is a compare-and-swap on live state
A verdict is conditional on the state it was tested against. Evidence now records a sha256
of each managed router's normalized running config, taken from the twin's baseline before
the change. The approval signs those hashes. `authorize --live-topology` reads production's
running config (read-only, `show running-config`) and requires an exact match.

This one check does two jobs:
- **Drift.** An out-of-band edit is refused, with the device named.
- **Replay.** Once the change is deployed, production no longer matches the approved
  baseline, so replaying the approval fails even if every local record is deleted. Like an
  ETag or a compare-and-swap, the approval is valid only for the exact state it was
  verified against.

Only hashes are stored, because real running configs carry secrets (BGP passwords, SNMP
communities). Here "production" is a second synthetic lab.

Limitation: the comparison covers configuration, not dynamic state, such as a link down in
production. Operational-state checks are the next step.

## D20. Single use is an O_EXCL test-and-set, not an audit-log lookup
v0.2.0 checked "already used" by reading the audit log and appended to it later.
Truncating the last line re-enabled the approval (reproduced locally), and two concurrent
calls could both pass the check. Consumption now creates a marker file with
`O_CREAT|O_EXCL`, which is atomic in the kernel, after every other check has passed. Exactly
one caller wins (tested with 16 threads).

The ledger is per host. Several deployment hosts would need a shared store with a unique
key. D19 still blocks replay after deploy.

## D21. Approvable evidence must be signed by a verifier workflow
`approve --provenance-repo` accepted an attestation from any workflow on main. It now
requires `--signer-workflow` to be `ci.yml` or `proposal.yml`. This was checked against
real attestations: each evidence file verifies only against the workflow that produced it.

(An earlier version of that check seemed to accept every workflow. The bug was in my shell
test: `$(...)` inside the echo reset `$?`.)

## D22. The benchmark needs safe changes and near-miss pairs, not more unsafe ones
With one safe scenario out of seven, a verifier that blocked everything would have scored
6/7. Seven scenarios were added: 3 safe and 4 unsafe. Two pairs differ only in a value or a
single side:
- 03 and 08: OSPF cost 100 vs 15.
- 10 and 11: authentication on both ends vs one end.

Every expected verdict is reasoned out by hand before the run. Batfish was considered as a
static pre-gate and deferred. Batfish reads `frr.conf` only as part of its Cumulus Linux format, as concatenated per-device files (batfish.readthedocs.io/en/latest/formats.html), so its fidelity for plain FRR is unproven here. The
bug found in this milestone was temporal (timers), which static analysis can't see. The
live twin remains the source of truth.

## D23. The window must also cover timers that delay a consequence, not only detect one
D18 waited out failure-detection timers. It didn't cover timers that hold back a route
change, and a change can set those itself. On real FRR, v0.3 before this fix returned PASS
for three unsafe changes, twice each (probe runs 47387067119 and 47389163491):
- **15:** change 03's path shift plus a 90 s SPF delay on r1. r1 kept its old routes until
  after observation ended.
- **16:** the same with 600 s.
- **17:** change 02's transit leak plus a 600 s MRAI towards both providers. The leaked
  updates were held back.

The window is now the longest of: OSPF dead interval, SPF delay and SPF hold times, LSA
throttle and minimum arrival, BGP hold time, MRAI, and, where `advertise-map` is
configured, the conditional-advertisement scan. All are read live after the change, from
every managed and observed router, and recorded in the evidence. A timer that should be
there but can't be read is INCONCLUSIVE, and so is a window over 120 s.

The JSON key names come from FRR 10.7.1 output (`probe-timer-keys.json`), not from
documentation. Near-miss twins check that the fix restores the right verdict rather than
blocking everything: 15 (SPF 90 s) and 18 (MRAI 90 s) are waited out and BLOCK; 16 and 17
(600 s) are INCONCLUSIVE.

Rejected: forbidding timer statements in the policy gate. Timer tuning is legitimate
(fast hellos, SPF damping), and a syntactic rule misses defaults and other ways of setting
a timer. Reading the effective values covers both.

Limitation: this is an enumeration. A delay mechanism that isn't listed, and that the
policy gate allows, could still hide a consequence. The policy gate keeps the reachable
set small: `coalesce-time` is refused, and since D25 so is `bgp route-map delay-timer`.

## D24. Every verification gets a lab of its own
All verifications deployed the same containerlab name. A second verification on the same
host (a CLI run next to the MCP server, or two agent sessions) redeployed the first one's
lab while it was observing. In the probe, the first verification then judged a clean lab
and returned PASS for change 03, which blocks when verified alone, in both runs.

`ContainerLab.deploy()` now deploys a copy of the topology under a run-unique name
(`netproof-<8 hex>`), records that name in the evidence, and removes the copy on destroy.
The twin fingerprint is still taken from the original topology and its bound configs.

Rejected: a host-wide lock. It serializes verifications, so an agent's second call waits
minutes, and it doesn't stop another tool from redeploying a lab with the same name.
Separate names isolate the runs and let them proceed in parallel. "Production" for
`authorize` keeps its name (`deploy(isolate=False)`), because it is read by name.

## D25. A head allowlist must not admit global commands (second D13-class bypass)
Writing D23, I checked whether `bgp route-map delay-timer` (route-map changes wait up to
600 s) was refused. At top level it was. Indented under `router bgp 65001`, it passed,
because the gate allowlisted the head `bgp` inside a BGP block. FRR has global `bgp ...`
commands as well as router ones, and it retries an unmatched line in the parent block
(D13). So ` bgp route-map delay-timer 600`, ` bgp no-rib` and similar ran as global
commands. The gate now also allowlists the word after `bgp` in a BGP block. A live test
applies the nested delay-timer straight to the twin, without the gate, and confirms that
FRR takes it.

The rule for allowlists: an allowed head must not start any global command. The other
block allowlists were reviewed by hand for this, and no other head was found that starts a
global command. That review is not exhaustive.

## D26. CI runs independent verifications in parallel, and skips the twin for docs-only PRs
Profile of run 47391886992 (twin job 33 min): the 18 sequential verifications took 1599 s
(80%), the live integration tests 326 s (16%), and all installs and image pulls 25 s. A
verification mostly waits on protocol timers, so caching dependencies couldn't help, and
running verifications side by side could. D24 made that safe.

`netproof verify --jobs 4` runs four at a time, each in its own lab. The live tests that
don't score scenario evidence run on a second runner. Pull requests that change only
`docs/`, `*.md` or `LICENSE` skip the twin. Pushes to main always run it, because that is
where release verification and attestation happen.

Measured on run 47399772449, same code otherwise:
- verify step 1599 s → 468 s;
- whole run 33 m 15 s → 9 m 16 s;
- the sum of per-change times was unchanged (1595 s → 1601 s);
- all 18 verdicts and observation windows were identical, and 34/34 tests passed.

Rejected: a matrix job per scenario. It isolates more strongly, but it splits the evidence
and the audit chain across runners and needs a merge job before attestation. Also
rejected: reusing evidence across commits. A release must be verified and attested fresh
on main.

## D27. Batfish: evaluated, complementary, optional, not on the verdict path
The twin can only test routes that exist in it (D3). A policy that would leak a prefix
nobody announces in the lab passes. We asked whether Batfish's `searchRoutePolicies`, which
reasons about every possible input route, closes that gap for our FRR configs. Probe:
`scripts/batfish_probe.py`, run 47512551998, evidence in
`docs/evidence/batfish-probe-run-47512551998/`.

Result: on border's export policy, Batfish agreed with the twin on all five variants. It
found leaks in 02, 07 and 14, and none in the baseline or in PR #1's repair. It also
found the leak the twin can't see: a `permit 10.0.0.0/8 le 32` that the twin passes
because no such route exists in the lab. Both input formats gave the same answers. Read
as-is, FRR config is detected as Cisco IOS and the OSPF lines are dropped. In the
Cumulus-concatenated format only one line was unrecognised.

Decision: Batfish complements the twin. It doesn't replace it, and it is not added to the
verification path in v0.4:
- it covers a route policy in isolation, not sessions, timers, OSPF, EVPN or kernel
  forwarding, which is where most of NetProof's findings came from;
- it needs a 1+ GB service image and a client library outside the hash-locked set;
- its model of FRR is a translation, and the as-is parse already shows silent drops.

If it is added later, its findings may only *add* a BLOCK (a permitted route outside the
intent's export list), never turn a twin result into PASS, and a parse warning on any
statement the change touches makes the result INCONCLUSIVE. The probe workflow stays
manual (`batfish-probe.yml`). A simpler alternative was considered: generating extra
synthetic routes in the ISP simulators to widen what the twin sees. It is cheaper but
still a sample, not exhaustive, so it doesn't close the gap.

## D28. Authorization also checks production's operational state, not only its config
D19 compared production's running config with the verified baseline. A link that is down
in production but up in the twin passed that check: the config is the same, but the
network isn't. `authorize --live-topology` now also evaluates the intent's control-plane
checks (sessions, adjacencies, EVPN, ECMP, tenant routes) on production, read-only, using
the same pure evaluation functions as the twin. Any non-pass refuses and names the check:
`production does not meet intent now: ospf/ospf-full-r1 (expected 2, observed 1)`. If
nothing could be evaluated, that is a refusal too (fail closed). Live: the assurance
integration test takes r1's eth2 down in production. Authorization is refused. With the
link back up, the same approval is authorized.

Not done: pings in production (they would send traffic) and a timed observation window
(it would delay every deployment). This is a snapshot, so a flapping link can still pass
it at the wrong moment.

## D29. Fabric twin: OSPF underlay, iBGP EVPN with spine route reflectors, symmetric IRB
The goal was a modern data-centre scenario that verifies on free CI runners on the first
attempt. We started from a proven reference (dbono711/clab-frr-evpn-vxlan, MIT, its
`evpn_ibgp_over_ospf_symmetric_irb` variant) instead of an eBGP-unnumbered design that
would need several blind CI iterations. One diagnostic run (47510447013) proved the
runner's kernel has VRF and VXLAN support, and the data plane worked first time: RED
bridged, BLUE routed (TTL 62), RED→BLUE dropped.

New intent blocks, each a check that pings can't replace:
- `evpn.vnis`: each leaf's flood list contains the other VTEP (type-3 routes).
- `resilience.ecmp`: each leaf reaches the other VTEP over at least two FIB next hops.
- `tenants.vrfs`: each tenant VRF holds only prefixes in its own address space. This is the
  control-plane leak check. A one-sided route-target leak creates no working path, so
  pings stay green (f05).
- `isolation`: pings that must fail, counted only while the same source host passes a
  reachability check. A dead host "isolates" everything.

The policy gate gained EVPN blocks (`address-family l2vpn evpn`, `vni`) and accepts
`router bgp AS vrf X` only for tenant VRFs named in the intent. Remapping a tenant's
L3VNI (`vrf RED / vni 2000`) stays outside the allowed scope (f06).

## D30. The agent benchmark scores goals, not twin verdicts
A no-op passes the twin. The scenario rationales give away the diagnosis. So:
- task goals are written neutrally and a unit test checks the prompt doesn't contain the
  diagnosis;
- each achievable task has a goal check, either a config regex or an observed fact such as
  the AS path isp-b received. A twin PASS that misses the goal is
  `passed-but-goal-not-met`;
- two tasks conflict with intent (`achievable: false`). Declining is the only correct
  result there, and a PASS means the agent dropped the goal;
- the autonomous loop (local model, feedback from failed checks, N attempts) and an
  external agent (one proposal per task, committed before verification) are reported
  separately. The external agent here designed the tasks and had seen the reference
  fixes. That is disclosed with its results, which test the gate on an informed agent's
  proposals rather than measure an agent's unaided skill.

Rejected: an LLM judge for goal completion. It would put model text back on the verdict
path.

Correction after the first run (47512599787): two goal checks were too weak, and two of
the local model's "verified fixes" were not fixes.
- The prepend check looked only at isp-b, and the model prepended towards both ISPs.
- The filter check matched config text, and the model's filter accepted every route.

The twin can't observe that filter, because no simulated provider announces those ranges
(D3). So the filter goal is now scored by `goalpolicy.py`, a small model of FRR's
prefix-list and route-map semantics evaluated on sample prefixes. Anything outside the
model fails the goal. The prepend goal also checks isp-a. Results were re-scored from the
recorded evidence, and the step-summary number was superseded. Lesson: a goal check is
code too, and it needs the same adversarial reading as the verifier.

## D31. Readable reports are re-derived, never copied
`netproof report EVIDENCE.json` renders one evidence file as Markdown for people who
won't read JSON. The verdict on the page is recomputed from the raw router output in the
file with the live evaluation functions, and the page says whether it matches the
recorded one. It is labelled as a replay of recorded evidence, so nobody can mistake it for
a live run. Markdown, not an HTML app: GitHub renders it, there is nothing to host, and it
adds no new dependency.

## D32. A change the router refuses at commit is a BLOCK, not a lab error (v0.4.1)
Research experiment 1 (run 47539749562) found two changes that FRR 10.7.1's dry-run
accepted (D4) and its commit refused:
- a prefix-list range `le 0` on a /12 ("Invalid prefix range");
- removing an OSPF key the interface doesn't have ("Key 1 does not exist").

v0.4.0 raised a generic lab error, so both came out INCONCLUSIVE with `lab/lab-execution`.
That failed closed, but it told the operator "the lab broke" when the router had refused
the change, and it hid that the change can be left partly applied.

Three cases, told apart by vtysh's exit status from `--inputfile`:
- **Device refusal.** Exit 13 is `CMD_WARNING_CONFIG_FAILED` (FRR `lib/command.h`): a
  daemon received the configuration and refused it. Same change, same image, same answer,
  so it says something about the change. Now a **fail** on `apply/frr-apply-<device>`,
  which is a BLOCK, with FRR's message. That is the verdict the syntax gate would have
  given had the dry-run caught it.
- **Partial application.** vtysh can apply lines of a file other than the refused one,
  and devices are applied in order. The apply check reports the devices applied before the
  refusal, those not attempted, and the devices whose running config now differs from the
  baseline ("partly applied" if the refusing device itself changed). The twin isn't observed after
  a refusal: its state is no longer the change under test.
- **Infrastructure failure.** Any other non-zero status (a lost daemon is
  `CMD_ERR_NO_DAEMON` = 16; docker exec failures are 125 and up) stays a `LabError`, so
  INCONCLUSIVE. `ApplyRefused` subclasses `LabError`, so a caller that doesn't handle it
  still fails closed.

This never turns anything into a PASS. *Not done:* deciding whether a refusal is harmless.
A refused change is never deployable as written. Scenarios 19 and 20 reproduce the two
research cases on the live twin. v0.4.0 stays tagged as the research target.
