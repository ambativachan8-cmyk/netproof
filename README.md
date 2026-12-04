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

<!-- RESULTS -->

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
export GITHUB_TOKEN=$(gh auth token)       # GitHub Models free tier; any OpenAI-compatible
netproof repair changes/05-inbound-filter-implicit-deny.yaml   # endpoint via NETPROOF_LLM_*
netproof propose "Stop accepting RFC 1918 prefixes from our providers"
```

In CI: *Actions → ai-repair → Run workflow* ([`ai-repair.yml`](.github/workflows/ai-repair.yml)).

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
- **The LLM's repair quality is variable.** NetProof measures it rather than assuming it. See
  the AI repair evidence for real runs, including failures.
- **PASS is advice to a human reviewer, not an authorization.** Hash-bound approval and an
  audit log are the next milestone.

## Design decisions

The reasoning, including the ideas we rejected, is in [docs/decisions.md](docs/decisions.md).
In short: we used the live twin over config analysis for the first release, FRR's own parser
over a custom one, GitHub Models (free, no new secret) over a paid LLM, and MCP for agent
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
[GitHub Models](https://docs.github.com/en/github-models). The verification-in-the-loop idea
follows research such as Cornetto (ETH Zürich, [arXiv:2604.22513](https://arxiv.org/abs/2604.22513)).
Routing practice: [RFC 7454](https://datatracker.ietf.org/doc/html/rfc7454) (BGP operations and
security), [RFC 8212](https://datatracker.ietf.org/doc/html/rfc8212) (default eBGP route
propagation behaviour) and [RFC 7908](https://datatracker.ietf.org/doc/html/rfc7908) (route-leak
taxonomy).

Licensed under Apache-2.0. Synthetic lab only: never point it at networks you don't own.
