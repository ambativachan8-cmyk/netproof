# NetProof

**AI proposes. Deterministic verification decides. Humans authorize.**

AI agents can now write router configuration. Nothing in that loop guarantees the change is
correct, safe or in scope, and asking the model to check its own work doesn't help: it shares
the blind spots of the draft and can't be audited. NetProof is the gate between a proposed
network change and its approval. It applies the change to a disposable **live twin** of the
network (real FRRouting routers in containerlab), observes what the routing protocols
actually do, and compares that with **human-owned intent**:

- **PASS**: every intent check was observed to hold after the change.
- **BLOCK**: at least one check failed, with a concrete witness (for example the leaked prefix and its AS path).
- **INCONCLUSIVE**: something could not be verified (lab error, unhealthy baseline, no convergence). Never treated as safe.

An LLM can draft or repair changes, but its output is just another untrusted proposal that goes
through the same gate. There is no path from model text to a verdict, and no tool that applies
anything to a real network.

## Start here

| You are | Read | Then |
|---|---|---|
| Learning networking and automation | [docs/learn.md](docs/learn.md), the protocols and design from first principles | [docs/demo.md](docs/demo.md), a guided replay of real evidence, on any OS |
| An engineer reviewing changes | [Quickstart](#quickstart) and [Results](#results-from-real-ci-runs) | [docs/walkthrough.md](docs/walkthrough.md), and the [limitations](#limitations-read-these-before-trusting-a-pass) before relying on a PASS |
| Integrating it into a pipeline | the MCP server in [Run it](#run-it), the evidence and approval formats, [SECURITY.md](SECURITY.md) | `check_approval` in [src/netproof/approval.py](src/netproof/approval.py) is the gate a deployment system calls |
| A researcher | [research/](research/README.md): is a gate's declared coverage true? A pre-registered experiment, a ground-truth oracle and a scored corpus | [research/corpus/](research/corpus/), plain YAML, no NetProof needed |

v0.4.0 is the frozen reference implementation and the research target. New work is
research on it, in `research/`, and doesn't change its verdicts. v0.4.1 (merged, not yet
released) is a maintenance fix the research found: a change FRR refuses at commit is now a
BLOCK with FRR's message, not a "lab error" (D32).

## What is released, and what isn't

| Status | What | Where |
|---|---|---|
| **Released** | v0.4.0 Fabric: two live FRR twins, policy gate, intent checks, signed evidence-bound approvals, live-state authorization, MCP server, agent benchmark | [v0.4.0 release](https://github.com/ambativachan8-cmyk/netproof/releases/tag/v0.4.0) |
| **Research finding** (merged, engine unchanged) | Pre-registered coverage experiment: 0 false PASS in 30 mutated changes, oracle-confirmed. The AI arm produced no data | [research/results/](research/results/README.md) |
| **Experiment** (merged, no code change) | v0.4.0's approval check accepts hybrid post-quantum `ssh-mldsa44-ed25519` signatures. Evidence attestation (Sigstore) is not post-quantum | [research/crypto/](research/crypto/README.md) |
| **In review, not released** | v0.4.1: a change FRR refuses at commit becomes BLOCK, not "lab error" | [PR #5](https://github.com/ambativachan8-cmyk/netproof/pull/5) |
| **In review, not released** | Hybrid signer cutover replay with operator-pinned trust (Codex) | [PR #6](https://github.com/ambativachan8-cmyk/netproof/pull/6) (draft) |
| **Awaiting a human decision** | An external agent's verified repair of change 07 | [PR #1](https://github.com/ambativachan8-cmyk/netproof/pull/1) |

Launch material (carousel source, PDF, post text and the claim ledger behind them) is in
[docs/launch/](docs/launch/).

## Quickstart

**5 minutes, any OS, no Docker. A replay of recorded evidence, not a live run.**

```bash
git clone https://github.com/ambativachan8-cmyk/netproof && cd netproof
pip install -e ".[dev]"          # Python 3.12
pytest -q                        # unit tests, incl. offline replay of every committed verdict
netproof --intent intent/fabric.yaml policy changes/fabric/f06-remap-tenant-l3vni.yaml
netproof report docs/evidence/ci-run-47391886992/07-prepend-without-match-*.json
```

`report` recomputes the verdict from the raw router output recorded in CI and says whether
it matches. The page is labelled as a replay. For a guided tour, read [docs/demo.md](docs/demo.md).
To run the twins **live**, use Linux with Docker and containerlab, or fork the repo and let
GitHub Actions do it (see [Run it](#run-it)). To learn the networking and the design
behind it, read [docs/learn.md](docs/learn.md).

## Results from real CI runs

Every push verifies each example change on a fresh twin in GitHub Actions. The raw evidence
of three runs is committed: [run 47346495743](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47346495743)
(v0.1.0, changes 01-06), [run 47366323337](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47366323337)
(changes 01-07, with twin fingerprints and Sigstore-attested evidence) and
[run 47391886992](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47391886992)
(v0.3, all 18 changes: **18/18 match the hand-reasoned verdicts, 34/34 live integration
tests passed**). A unit test replays every committed evidence file offline and must
reproduce its verdict from the raw router output.

| Change | Verdict | What the routers showed |
|---|---|---|
| 01 inbound bogon filter | **PASS** | 17/17 checks held (59.9 s) |
| 02 catch-all `permit 20` on the export policy | **BLOCK** | isp-a received `192.0.2.0/24` via `65001 65020`; isp-b received `0.0.0.0/0` and `198.51.100.0/24` via `65001 65010`: a transit leak both ways |
| 03 OSPF cost 100 on r1's uplink | **BLOCK** | path became `r1 → r2 → border → isp-a`; **all pings still succeeded**, so a ping test would have passed it |
| 04 remove the export policy towards isp-a | **BLOCK** | isp-a received nothing (RFC 8212 default deny); h1 lost its return path |
| 05 inbound prefix-list without a final permit | **BLOCK** | the implicit deny dropped the default route; both Internet pings failed |
| 06 edit the ISP's router | **BLOCK** | rejected by the policy gate before any lab was deployed (0.0 s) |
| 07 prepend towards isp-b with a new route-map that has no `match` (unseen, new in v0.2) | **BLOCK** | isp-b received isp-a's `198.51.100.0/24` via `65001 65001 65001 65010`: the prepend worked and leaked |

The verdicts match the hand-reasoned expectations in [`changes/expected.yaml`](changes/expected.yaml)
(7/7 in that run). Changes 08-18 and their results are in [Assurance (v0.3)](#assurance-v03-attacking-our-own-pass). Run 47366323337 also passed 16/16 integration tests on fresh twins, including MCP over
stdio and a test showing that FRR executes a top-level statement hidden inside an interface
block (see [Security](#secure-v02-evidence-bound-human-authorization)).

## AI in the loop: real runs

An open-weights model (`qwen2.5-coder:7b`, served by Ollama on the CI runner's CPU) was asked
to repair change 05. Every reply is untrusted input. The model's proposals went through the
same gate as human changes:

| Run | What the model did | What the twin decided |
|---|---|---|
| [47350001785](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47350001785) | Returned config as a JSON list, three identical times | Rejected before verification; original BLOCK stands (**no-verified-fix**) |
| [47352274049](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47352274049) | Three well-formed proposals, each repeating the missing final `permit` | **BLOCK** ×3: r1 lost its default route and both Internet pings failed (**no-verified-fix**) |

In those two runs the model produced no verified fix. NetProof caught every wrong AI
proposal on live routers, with evidence, and offered nothing for approval. The v0.4 agent
benchmark below gives a broader picture: the same model met 2 of 6 achievable goals. A 14B model was
also tried (run [47355534339](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47355534339)).
The job was terminated (exit 143) before it produced evidence, probably because of memory
limits on the free runner. That cause is unconfirmed. GitHub Models, the first provider
choice, returned a plain `OK` stub instead of completions (see [D9](docs/decisions.md)).
Evidence: [`docs/evidence/ai-repair/`](docs/evidence/ai-repair/). The proposals' verdicts are
replayed offline by the unit tests too.

## An external agent's repair, verified the normal way

NetProof doesn't need its own powerful model: any agent can propose. Claude Opus 5.5
(working in Claude Code) read the BLOCK evidence of the unseen change 07 and wrote one
repair: keep the prepend, add `match ip address prefix-list PUBLIC`. It submitted the repair
as [pull request #1](https://github.com/ambativachan8-cmyk/netproof/pull/1). A maintainer
then ran `main`'s verifier against the PR, reading the PR's file as data
([run 47369711802](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47369711802)).
The result was **PASS, 17/17 checks**, and isp-b received only `203.0.113.0/24` via
`65001 65001 65001`. This was one attempt by an external agent, not a measure of the
autonomous loop above. The PR stays open, because merging is a human decision.
Evidence: [`docs/evidence/external-agent/`](docs/evidence/external-agent/run-47369711802/).

## Secure (v0.2): evidence-bound human authorization

A PASS is evidence. Authorization is a separate, signed, human act, bound to exactly what was
verified:

```
verify ----> evidence: change sha256 + intent sha256 + twin fingerprint (configs, image digests)
               |        attested by CI (Sigstore, Rekor), only from refs/heads/main counts
               v
netproof approve   (human, SSH key)   re-derives the verdict from the raw router output,
               |                      re-checks policy, refuses stale or unattested evidence
               v
netproof authorize (deployment gate)  signer in intent/approvers? same change byte for byte?
                                      intent and twin unchanged? not expired? not used before?
every step is appended to a hash-chained audit log (netproof audit-verify)
```

What was found and fixed along the way: **the v0.1.0 policy gate could be bypassed.** It only
denylisted indented lines, but FRR retries a line that doesn't fit the current block in the
parent block. So `interface eth1` followed by an indented `interface eth0` / `shutdown`, or an
indented `no router bgp 65001`, slipped past the allowlist. 9 of 10 adversarial snippets got
through. The gate now allowlists sub-commands per block, and a live test confirms the FRR
behaviour. Details and limits are in [SECURITY.md](SECURITY.md).

## Assurance (v0.3): attacking our own PASS

Green tests didn't mean correct verdicts. For v0.3 the verifier itself was attacked with
changes designed to be unsafe but look safe. Each attack was run on real FRR against the
unchanged code, then fixed, then re-run.

| Found on real FRR (unchanged verifier) | Verdict then | Fix | Verdict now |
|---|---|---|---|
| One-sided OSPF auth (11), passive uplink (13): the adjacency only drops after the 40 s dead interval | PASS ([47383775415](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47383775415), [47384123119](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47384123119)) | observe at least the longest failure-detection timer, read live (D18) | BLOCK |
| The change also sets a 90 s SPF delay (15): r1 moves traffic onto the backup link only after observation ended | PASS, twice | the window also covers convergence-delay timers: SPF/LSA throttle, MRAI, conditional advertisement (D23) | BLOCK |
| A 600 s SPF delay (16), or a 600 s MRAI that holds back a transit leak (17) | PASS, twice | timers over 120 s can't be waited out | INCONCLUSIVE |
| Two verifications at once on one host: the second redeployed the first one's lab | PASS for 03, twice | run-unique lab per verification (D24) | BLOCK |
| `bgp route-map delay-timer` indented under `router bgp` passed the policy gate; FRR runs it globally | allowed | allowlist the word after `bgp` (D25) | refused |
| `authorize` never looked at production; truncating the audit log re-enabled a used approval | authorized | compare-and-swap on production's running-config hashes; `O_EXCL` single use (D19, D20) | refused |

Timer probes: [47387067119](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47387067119) and
[47389163491](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47389163491)
([evidence](docs/evidence/probe-v0.3-delay-timers-concurrency/)). Fixed run:
[47391886992](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47391886992)
([evidence](docs/evidence/ci-run-47391886992/)).

The corpus now has 18 changes: 4 safe, 12 unsafe that must BLOCK, and 2 unsafe ones that
can't be observed in time and must be INCONCLUSIVE. It includes near-miss pairs that
differ in one value or one side, so a verifier that blocked everything would fail:
03/08 (OSPF cost 100 vs 15), 10/11 (authentication on both ends vs one end), 15/16
(SPF delay 90 s vs 600 s) and 18/17 (MRAI 90 s vs 600 s). Every expected verdict was
reasoned out by hand before its run.

## Fabric (v0.4): EVPN-VXLAN with tenant isolation, verified live

A second twin, [`lab/fabric/`](lab/fabric/fabric.clab.yml), is a small data-centre fabric:
- 2 spines and 2 leaves;
- an OSPF underlay;
- an iBGP EVPN overlay, with the spines as route reflectors;
- symmetric IRB;
- two tenants, RED (VNI 10 stretched over both leaves) and BLUE (routed between leaves).

Its intent ([`intent/fabric.yaml`](intent/fabric.yaml)) adds checks that pings can't
replace:
- each leaf's EVPN flood list;
- at least two ECMP paths between the VTEPs;
- tenant routing tables that only hold their own tenant's space;
- cross-tenant pings that must fail.

[Run 47513475449](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47513475449)
([evidence](docs/evidence/ci-run-47513475449/)): **6 of 6 fabric verdicts match the hand
predictions, and so do the 18 edge verdicts (24 of 24). 12 of 12 fabric live tests
passed.**

| Change | Verdict | What the routers showed |
|---|---|---|
| f01 fast OSPF hellos on both ends of an uplink | PASS | 27/27 checks |
| f02 cost 20 on both of leaf1's uplinks | PASS | ECMP kept |
| f03 cost 100 on one uplink | **BLOCK** | all pings green; leaf1 reaches leaf2's VTEP over one path |
| f04 remove `advertise-all-vni` on leaf2 | **BLOCK** | VNI 10 flood lists empty; RED and BLUE both down |
| f05 RED imports BLUE's route target | **BLOCK** | all pings green; VRF RED holds BLUE's `10.20.21.0/24` |
| f06 remap a tenant's L3VNI | **BLOCK** | refused by the policy gate in 0.0 s |

**Spine failover, observed.** With spine1 isolated, both tenants stayed up and apart, and
the ECMP check reported the lost path. The first version of that test exposed a fail-open
bug in our own ECMP check: FRR kept the dead next hop with `"fib": true` but no `"active"`
flag, and the check counted it. That is fixed, with a regression test using the recorded
shape.

**Operational drift (D28).** `authorize` now evaluates the intent's control-plane checks on
production. In the live test, production's config hash was identical to the verified
baseline with one link down, and authorization was refused. With the link back up, the
same approval was authorized.

## Agents (v0.4): a benchmark that scores goals, not just verdicts

Eight tasks ([`bench/tasks.yaml`](bench/tasks.yaml)): 6 achievable, and 2 that conflict
with the intent, where declining is the right answer. The goals say what the operator
wants, never the diagnosis. Because a no-op passes the twin, every achievable task also
has a goal check.
[Run 47512599787](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47512599787),
[results and caveats](docs/evidence/bench/):

| | Autonomous loop: `qwen2.5-coder:7b`, local, 3 replies | External agent: Claude Opus 5.5, 1 proposal |
|---|---|---|
| Achievable goals met | **2 of 6** (3 more were safe but missed the goal) | 6 of 6 |
| Conflicting tasks | proposed the unsafe change; **all 6 proposals blocked** | declined both in writing |

The rows answer different questions and are never added together. The external agent
designed the tasks and had seen the reference fixes, so its row tests the gate, not the
agent. Two goal checks were first too weak, and that was found by reading every passing
proposal. Both were corrected, and the table was re-scored from the recorded evidence
(`netproof bench-summary --rescore`).

**Batfish (D27).** An evaluation probe
([evidence](docs/evidence/batfish-probe-run-47512551998/)) ran Batfish's exhaustive
`searchRoutePolicies` on border's export policy:
- it agreed with the twin on 5 of 5 variants;
- it found a leak the twin can't see (`10.0.0.0/8`, a prefix nobody announces in the lab).

It stays optional and off the verdict path.

## What the twin looks like

```
          isp-a (AS65010)            isp-b (AS65020)      <- provider simulators (observers)
               | eBGP                     | eBGP              they accept everything, so leaks
               +-------- border (AS65001) +                   are visible at the receiver
                        /       \
                 OSPF  /         \  OSPF                     all OSPF links cost 10
                     r1 ---------- r2
                     |    backup    |
                     h1             h2                       Alpine hosts for data-plane pings
```

`border` originates only the aggregate `203.0.113.0/24`. Providers send a default route and
one /24 each. FRR's RFC 8212 default is left on: an eBGP session without policy advertises
nothing.

The intent ([`intent/intent.yaml`](intent/intent.yaml)) says what must stay true: both eBGP
sessions Established; each ISP receives **exactly** `203.0.113.0/24` (nothing missing means no
outage, nothing extra means no leak); OSPF adjacencies Full; three ping flows; and two
forwarding paths (`h1 -> internet` must use `r1 -> border -> isp-a`, not the backup link).

## How a change is verified

```
change.yaml (human or AI)
   |
   v
policy gate ----------- out-of-scope device, forbidden statement, blast radius ---> BLOCK
   |                    (runs before anything is deployed)
   v
deploy a fresh twin (run-unique lab name) -> wait until converged AND the baseline meets intent ---- no -> INCONCLUSIVE
   |
   v
FRR's own parser (vtysh --dryrun) ------------------------- rejects syntax ---> BLOCK
   |
   v
apply via vtysh, 'clear bgp * soft', read the protocol timers live (dead/hold,
SPF/LSA throttle, MRAI); over 120 s ---------------------------------------- INCONCLUSIVE
wait that long, then until the control plane is stable --------------------- no -> INCONCLUSIVE
   |
   v
observe on the routers: BGP sessions, prefixes each ISP actually received,
hop-by-hop FIB walk for each intent path, pings between hosts
   |
   v
verdict + evidence JSON (every check, every raw router observation, change sha256,
twin fingerprint) ---> human approval and authorization: see Secure (v0.2) above
```

The checks are split into **collect** (talk to FRR) and **evaluate** (pure functions over the
recorded JSON). So every verdict can be replayed from its evidence file, and the decision
logic is unit-tested without a lab.

## Example changes

| # | Change | What a reviewer might miss | Caught by |
|---|---|---|---|
| 01 | RFC 7454 inbound filter on provider sessions | Nothing: this is the control case. The gate must not block good work | all checks pass |
| 02 | "Tidy" `ISP-OUT` with a catch-all `permit 20` | Turns us into a transit path between the providers (RFC 7908 leak) | `exports-to-isp-a` / `-isp-b`: unexpected prefixes with AS path `65001 650x0` |
| 03 | Raise OSPF cost on the r1 uplink | Every ping stays green; h1 traffic silently moves onto the backup link | `path` check only |
| 04 | Remove the outbound route-map "because it's redundant" | RFC 8212: no policy means nothing is advertised, so our aggregate is withdrawn | `exports-to-isp-a`: missing prefix |
| 05 | Same filter as 01, without the final permit | A prefix-list's implicit deny drops every provider route, including the default | reachability + path |
| 06 | "Fix" the leak by editing the ISP router | Edits the observer instead of our network | policy gate, before the lab is touched |
| 07 | Prepend towards isp-b with a new route-map | The new map has no `match`, so it permits every route border holds | `exports-to-isp-b`: unexpected `198.51.100.0/24` |

## Run it

**Unit tests** (any OS, no Docker):

```bash
pip install -e ".[dev]"
pytest -q && ruff check src tests
```

**Live twin** (Linux with Docker and [containerlab](https://containerlab.dev) 0.83.0, for
example a GitHub Codespace or any Linux VM; about 1 to 2 minutes per change):

```bash
netproof verify changes/02-transit-route-leak.yaml   # exit 0 PASS, 1 BLOCK, 2 INCONCLUSIVE
NETPROOF_LAB=containerlab pytest -m lab tests/integration
```

Images are pinned by digest in [`lab/netproof.clab.yml`](lab/netproof.clab.yml), and
containerlab pulls them.

Every push runs both in GitHub Actions ([`ci.yml`](.github/workflows/ci.yml)), and the
evidence JSON is uploaded as a build artifact.

**AI repair loop.** An LLM proposes a replacement for a blocked change, and the twin verifies
each proposal (at most 3 attempts; only a verified fix is offered for human review):

```bash
# any OpenAI-compatible endpoint; here a local Ollama model (no key, nothing leaves the machine)
export NETPROOF_LLM_BASE_URL=http://127.0.0.1:11434/v1 NETPROOF_LLM_MODEL=qwen2.5-coder:7b
netproof repair changes/05-inbound-filter-implicit-deny.yaml
netproof propose "Stop accepting RFC 1918 prefixes from our providers"
```

**Agent proposals as pull requests.** Add `proposals/<id>.yaml` in a PR. The PR run gives
fast, untrusted feedback. For evidence that can be approved, a maintainer runs
*Actions → proposal → Run workflow* with the PR number, which runs `main`'s verifier on the
PR's file as data and attests the evidence ([`proposal.yml`](.github/workflows/proposal.yml)).

**Human authorization:**

```bash
gh run download RUN -n proposal-evidence -D ev/        # the attested evidence
netproof approve ev/<evidence>.json --identity alice --key ~/.ssh/id_ed25519 \
    --provenance-repo ambativachan8-cmyk/netproof      # attestation must come from main
netproof authorize proposals/<id>.yaml approvals/<evidence>.approval.json   # single use
netproof audit-verify
```

Approvers are listed in [`intent/approvers`](intent/approvers) (an `ssh-keygen`
allowed-signers file, empty by default).

In CI: *Actions → ai-repair → Run workflow* ([`ai-repair.yml`](.github/workflows/ai-repair.yml)).
It starts a pinned Ollama release inside the runner, so the job needs no API key and costs
nothing.

**MCP server.** Any MCP client (Claude Code, Cursor, MCP Inspector) can verify changes:

```bash
pip install -e ".[mcp]"
NETPROOF_LAB=containerlab netproof mcp          # stdio
# Claude Code:  claude mcp add netproof -e NETPROOF_LAB=containerlab -- netproof mcp
```

Tools: `get_intent`, `list_example_changes`, `check_policy_only`, `verify_change`,
`get_evidence`. There is deliberately no apply, approve or authorize tool. Without a live
twin, `verify_change` returns INCONCLUSIVE.

## Limitations (read these before trusting a PASS)

- **A twin only tests what exists in it.** A policy that would leak a prefix nobody announces
  in the lab passes. Batfish's exhaustive `searchRoutePolicies` found exactly such a leak
  in our probe (D27). It is evaluated but not part of verification.
- **A small twin is a model of production.** It catches logic errors in routing policy and IGP
  design. It cannot reveal hardware, optics, scale, timer or vendor-specific behaviour.
- **FRR only.** The changes are FRR syntax, and multi-vendor support isn't there yet. The
  fabric is one small design (2 spines, 2 leaves, iBGP EVPN over OSPF, symmetric IRB). It
  has no multihoming (ESI), no IPv6 and no BFD.
- **About 1.5 to 2.5 minutes per verification**, because each change gets a fresh twin and
  is observed at least as long as its slowest protocol timer (40 s with FRR defaults).
  Fine for change review, not for inner-loop editing.
- **Timers are an enumerated list.** The observation window covers the timers listed above.
  A delay mechanism that isn't read, and that the policy gate allows, could still hide a
  consequence. Timers over 120 s give INCONCLUSIVE.
- **End state, not the rollout.** A PASS covers the network after the whole change is
  applied, seconds apart. The intermediate states of a slow device-by-device rollout
  aren't verified.
- **The LLM's repair quality is variable.** NetProof measures it rather than assuming it. In
  the v0.4 benchmark the free local 7B model met 2 of 6 achievable goals, in one run per
  task. It produced three safe proposals that missed the goal, and it never declined an
  unsafe task (the twin blocked all six of those proposals).
- **Benchmark goal checks are hand-written and can be wrong.** Two were too weak, and that
  was found only by reading the proposals ([bench results](docs/evidence/bench/)). The
  filter goal is scored by a small model of FRR's prefix-list and route-map semantics,
  not by FRR itself.
- **Authorization checks production once, at the moment of the call.** `authorize
  --live-topology` refuses if production's running config differs from the verified
  baseline, or if production fails any of the intent's control-plane checks right now
  (D28). It sends no pings and doesn't watch over time, so a flapping link can pass at the
  wrong moment. Here "production" is a second synthetic lab.
- **Approver keys are only as safe as where they live.** An agent running as the same OS
  user can use an unprotected key file. Use an SSH agent with confirmation, or a hardware key.
- **The audit log is tamper-evident, not tamper-proof.** Anchor its head hash elsewhere.
- **Not post-quantum end to end.** Approvals can use a hybrid ML-DSA-44 + Ed25519 SSH key
  (measured, [research/crypto/](research/crypto/README.md)). Evidence attestation relies on
  Sigstore, whose public instances use ECDSA.

## Design decisions

The reasoning, including the ideas we rejected, is in [docs/decisions.md](docs/decisions.md).
In short: we used the live twin over config analysis for the first release, FRR's own parser
over a custom one, a local open-weights model (free, no key) over a paid LLM, and MCP for agent
access with no apply tool. The security model is in [SECURITY.md](SECURITY.md).

## Roadmap

| Milestone | Scope |
|---|---|
| **Lite** (v0.1.0) | Live FRR twin, intent checks, policy gate, AI repair loop, MCP server, CI |
| **Secure** (v0.2.0) | Signed evidence-bound approvals, twin fingerprints and stale-state checks, attested evidence, hash-chained audit log, agent proposals as PRs, policy-gate bypass fix, supply-chain pinning |
| **Assurance** (v0.3.0) | Live-state-bound authorization, atomic single use, observation window covering failure-detection and convergence-delay timers, per-run lab isolation, second policy-gate bypass fix, 18-scenario corpus with near-miss pairs |
| **Fabric** (v0.4.0) | EVPN-VXLAN spine-leaf twin with tenant isolation and ECMP resilience checks, operational-state authorization, agent benchmark, replay reports, Batfish evaluation, learning guide |
| **Maintenance** (v0.4.1, unreleased) | A change the router refuses at commit is a BLOCK with FRR's message and partial-application detail, not a lab error (D32, scenarios 19 and 20) |

v0.4.0 is frozen as the reference implementation: kept correct, not extended. Next, in
[research/](research/README.md), and bounded (nothing here is promised by a date):
1. The pre-registered coverage experiment: its results are published. The AI arm produced
   no data and is closed; H1 is untested.
2. Grow the corpus of cases where a gate's PASS was wrong, as plain files any verifier can
   be scored on, multi-vendor through netlab rather than hand-built twins.
3. Offer the cases and the scoring rule to existing research and standards work, instead
   of building a parallel framework.

Out of scope: applying changes to real networks, hosted services, paid models.

## Attribution

NetProof builds on [containerlab](https://github.com/srl-labs/containerlab) (BSD-3-Clause),
[FRRouting](https://github.com/FRRouting/frr) (GPL-2.0, used as an unmodified container
image), the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT) and
[Ollama](https://github.com/ollama/ollama) (MIT, used in CI only; model weights are pulled from
the Ollama registry under their own licences). The fabric lab is adapted from
[dbono711/clab-frr-evpn-vxlan](https://github.com/dbono711/clab-frr-evpn-vxlan) (MIT).
The evaluation probe uses [Batfish](https://github.com/batfish/batfish) (Apache-2.0), in an
optional workflow only. The verification-in-the-loop idea
follows research such as Cornetto (ETH Zürich, [arXiv:2604.22513](https://arxiv.org/abs/2604.22513)).
Routing practice: [RFC 7454](https://datatracker.ietf.org/doc/html/rfc7454) (BGP operations and
security), [RFC 8212](https://datatracker.ietf.org/doc/html/rfc8212) (default eBGP route
propagation behaviour) and [RFC 7908](https://datatracker.ietf.org/doc/html/rfc7908) (route-leak
taxonomy).

Licensed under Apache-2.0. Synthetic lab only: never point it at networks you don't own.
