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

## Results from a real CI run

Six example changes, each verified on a fresh twin in GitHub Actions
([run 47346495743](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47346495743),
commit `415015a`). The raw evidence is committed in
[`docs/evidence/ci-run-47346495743/`](docs/evidence/ci-run-47346495743/), and a unit test
replays every file offline and must reproduce the recorded verdict.

| Change | Verdict | What the routers showed |
|---|---|---|
| 01 inbound bogon filter | **PASS** | 17/17 checks held (59.9 s) |
| 02 catch-all `permit 20` on the export policy | **BLOCK** | isp-a received `192.0.2.0/24` via `65001 65020`; isp-b received `0.0.0.0/0` and `198.51.100.0/24` via `65001 65010`: a transit leak both ways |
| 03 OSPF cost 100 on r1's uplink | **BLOCK** | path became `r1 → r2 → border → isp-a`; **all pings still succeeded**, so a ping test would have passed it |
| 04 remove the export policy towards isp-a | **BLOCK** | isp-a received nothing (RFC 8212 default deny); h1 lost its return path |
| 05 inbound prefix-list without a final permit | **BLOCK** | the implicit deny dropped the default route; both Internet pings failed |
| 06 edit the ISP's router | **BLOCK** | rejected by the policy gate before any lab was deployed (0.0 s) |

The verdicts match the hand-reasoned expectations in [`changes/expected.yaml`](changes/expected.yaml)
(6/6). The same run passed 13/13 integration tests on fresh twins, including the MCP stdio
end-to-end test.

## AI in the loop: real runs

An open-weights model (`qwen2.5-coder:7b`, served by Ollama on the CI runner's CPU) was asked
to repair change 05. Every reply is untrusted input. The model's proposals went through the
same gate as human changes:

| Run | What the model did | What the twin decided |
|---|---|---|
| [47350001785](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47350001785) | Returned config as a JSON list, three identical times | Rejected before verification; original BLOCK stands (**no-verified-fix**) |
| [47352274049](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47352274049) | Three well-formed proposals, each repeating the missing final `permit` | **BLOCK** ×3: r1 lost its default route and both Internet pings failed (**no-verified-fix**) |

So far no model has produced a verified fix. The point is that NetProof caught every wrong AI
proposal on live routers, with evidence, and offered nothing for approval. A 14B model was
also tried (run [47355534339](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47355534339)).
The job was terminated (exit 143) before it produced evidence, probably because of memory
limits on the free runner. That cause is unconfirmed. GitHub Models, the first provider
choice, returned a plain `OK` stub instead of completions (see [D9](docs/decisions.md)).
Evidence: [`docs/evidence/ai-repair/`](docs/evidence/ai-repair/). The proposals' verdicts are
replayed offline by the unit tests too.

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
deploy a fresh twin -> wait until converged AND the baseline meets intent ---- no -> INCONCLUSIVE
   |
   v
FRR's own parser (vtysh --dryrun) ------------------------- rejects syntax ---> BLOCK
   |
   v
apply via vtysh, 'clear bgp * soft', wait until the control plane is stable -- no -> INCONCLUSIVE
   |
   v
observe on the routers: BGP sessions, prefixes each ISP actually received,
hop-by-hop FIB walk for each intent path, pings between hosts
   |
   v
verdict + evidence JSON (every check, every raw router observation, change sha256)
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

## Run it

**Unit tests** (any OS, no Docker):

```bash
pip install -e ".[dev]"
pytest -q && ruff check src tests
```

**Live twin** (Linux with Docker and [containerlab](https://containerlab.dev) 0.83.0, for
example a GitHub Codespace or any Linux VM; about 1 to 2 minutes per change):

```bash
docker pull quay.io/frrouting/frr:10.7.1 && docker pull alpine:3.20
netproof verify changes/02-transit-route-leak.yaml   # exit 0 PASS, 1 BLOCK, 2 INCONCLUSIVE
NETPROOF_LAB=containerlab pytest -m lab tests/integration
```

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
`get_evidence`. There is deliberately no apply tool. Without a live twin, `verify_change`
returns INCONCLUSIVE.

## Limitations (read these before trusting a PASS)

- **A twin only tests what exists in it.** A policy that would leak a prefix nobody announces
  in the lab passes. Exhaustive policy analysis (Batfish `searchRoutePolicies`) is on the
  roadmap.
- **A small twin is a model of production.** It catches logic errors in routing policy and IGP
  design. It cannot reveal hardware, optics, scale, timer or vendor-specific behaviour.
- **FRR only.** The changes are FRR syntax, and multi-vendor support isn't there yet.
- **About 1 to 2 minutes per verification**, because each change gets a fresh twin so results
  can be attributed to the change. Fine for change review, not for inner-loop editing.
- **The LLM's repair quality is variable.** NetProof measures it rather than assuming it. The
  free local 7B model hasn't produced a passing fix yet (see the runs above).
- **PASS is advice to a human reviewer, not an authorization.** Hash-bound approval and an
  audit log are the next milestone.

## Design decisions

The reasoning, including the ideas we rejected, is in [docs/decisions.md](docs/decisions.md).
In short: we used the live twin over config analysis for the first release, FRR's own parser
over a custom one, a local open-weights model (free, no key) over a paid LLM, and MCP for agent
access with no apply tool. The security model is in [SECURITY.md](SECURITY.md).

## Roadmap

| Milestone | Scope |
|---|---|
| **Lite** (this release) | Live FRR twin, intent checks, policy gate, AI repair loop, MCP server, CI |
| **Secure** | Hash-bound approvals (approve exactly the sha256 that passed), append-only audit log, prompt-injection scenario from a ticket, governance mapping |
| **Bench** | Scenario corpus with hand-labelled ground truth, repeated LLM runs with and without the gate, published raw results |
| **Fabric** | EVPN-VXLAN spine-leaf twin with tenant isolation and failover checks, where FRR and Batfish support it |
| Later | Batfish exhaustive pre-gate, NetBox as source of intent, multi-vendor (Nokia SR Linux), drift detection |

## Attribution

NetProof builds on [containerlab](https://github.com/srl-labs/containerlab) (BSD-3-Clause),
[FRRouting](https://github.com/FRRouting/frr) (GPL-2.0, used as an unmodified container
image), the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT) and
[Ollama](https://github.com/ollama/ollama) (MIT, used in CI only; model weights are pulled from
the Ollama registry under their own licences). The verification-in-the-loop idea
follows research such as Cornetto (ETH Zürich, [arXiv:2604.22513](https://arxiv.org/abs/2604.22513)).
Routing practice: [RFC 7454](https://datatracker.ietf.org/doc/html/rfc7454) (BGP operations and
security), [RFC 8212](https://datatracker.ietf.org/doc/html/rfc8212) (default eBGP route
propagation behaviour) and [RFC 7908](https://datatracker.ietf.org/doc/html/rfc7908) (route-leak
taxonomy).

Licensed under Apache-2.0. Synthetic lab only: never point it at networks you don't own.
