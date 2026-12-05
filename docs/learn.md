# Learning guide: networking, verification and AI agents through NetProof

Five layers, each building on the one before. Every config and result quoted here is from
this repository or from a CI run linked in [STATE.md](STATE.md). Nothing is invented.
Read a layer, do its exercises, then go on. For a file-by-file tour of the code, read
[walkthrough.md](walkthrough.md) after layer 2.

| Layer | You will be able to | Time |
|---|---|---|
| 0. The idea | explain NetProof in two sentences and say why a model can't check its own change | 10 min |
| 1. Routing you need | read every config in `lab/`: OSPF, BGP policy, EVPN-VXLAN | 2-3 h |
| 2. Verification | explain any verdict from its evidence file | 1-2 h |
| 3. AI agents | design an agent loop that can't talk its way past a gate, and measure it honestly | 1 h |
| 4. Authorization | explain why PASS is not permission, and what `authorize` checks | 45 min |
| 5. Research and trust | read the experiment, explain a refused commit, and name which cryptography protects what | 1-2 h |

Offline exercises run on any OS with Python 3.12 (`pip install -e ".[dev]"`). Live
exercises need Linux with Docker and containerlab, or a fork of the repo and GitHub Actions.

---

## Layer 0. The idea

An AI agent can write router configuration. Nothing in that loop makes the change correct,
and asking the model to check its own work doesn't help: the check shares the draft's
blind spots and can't be audited. NetProof applies the change to a **disposable copy of the
network built from real router software** (FRRouting in containerlab), watches what the
routing protocols actually do, and compares that with **intent a human wrote**. The verdict
is computed by code from router output. A human signs before anything could be deployed.

```mermaid
flowchart LR
  A[Human or AI agent<br/>proposes a change] --> G{Policy gate<br/>allowlist}
  G -- outside scope --> B1[BLOCK]
  G -- allowed --> T[Fresh twin<br/>real FRR routers]
  T --> O[Observe: BGP, OSPF, EVPN,<br/>routes, pings]
  O --> D{Compare with<br/>intent.yaml}
  D -- any fail --> B2[BLOCK + witness]
  D -- can't tell --> I[INCONCLUSIVE]
  D -- all hold --> P[PASS = evidence]
  P --> H[Human signs approval]
  H --> Z[authorize: one use,<br/>bound to live state]
```

**Three verdicts.** PASS needs evidence for every check and zero failures or errors
(`model.decide`). BLOCK names a failed check and its witness. INCONCLUSIVE means something
couldn't be verified, and it is never treated as safe. This is called *fail closed*.

**Exercise 0.1.** Run `pytest -q tests/unit/test_policy_and_model.py`. Find the line asserting
`decide([]) == INCONCLUSIVE`. Why must "no checks ran" never count as PASS?

---

## Layer 1. Routing you need (with the real configs)

### 1a. The edge twin: OSPF inside, BGP to two ISPs

`lab/topology.clab.yml`. Two internal routers (r1, r2) and a border router run OSPF. The
border router speaks eBGP to two ISPs and announces one aggregate, `203.0.113.0/24`.

- **OSPF** finds paths inside one network. Each link has a **cost**, and the lowest total cost
  wins. Equal totals give **ECMP** (equal-cost multipath: traffic is spread over both paths).
  Neighbours exchange hellos. If none arrive within the **dead interval** (40 s by default),
  the neighbour is declared down.
- **BGP** carries routes between networks. The two things that go wrong most often are both
  route **policy**:
  - **Export policy** decides what you announce. Announcing routes you learned from one
    ISP to the other makes you a transit network. That is a *route leak*
    ([RFC 7908](https://datatracker.ietf.org/doc/html/rfc7908)).
  - **Import policy** decides what you accept. An import prefix-list ends with an
    **implicit deny**: anything not permitted is dropped.
  - Under [RFC 8212](https://datatracker.ietf.org/doc/html/rfc8212), FRR sends and accepts
    nothing on an eBGP session that has no policy.

From `lab/configs/border/frr.conf` (the export policy):

```
ip prefix-list PUBLIC seq 10 permit 203.0.113.0/24
route-map ISP-OUT permit 10
 match ip address prefix-list PUBLIC
```

**Exercise 1.1 (offline).** Read `changes/02-transit-route-leak.yaml`. It adds
`route-map ISP-OUT permit 20` with no `match`. Predict what each ISP receives. Then check
your answer in the table in the README: isp-b received `0.0.0.0/0` and `198.51.100.0/24`.

**Exercise 1.2 (offline).** `changes/05-inbound-filter-implicit-deny.yaml` adds an inbound prefix-list that denies bogons
but has no final `permit`. What happens to the default route from the ISPs? (The answer is
in the README results table.)

### 1b. The fabric twin: EVPN-VXLAN spine-leaf with two tenants

`lab/fabric/fabric.clab.yml` is the topology. It is a small version of a modern
data-centre fabric.

```mermaid
flowchart TB
  s1[spine1<br/>route reflector] --- l1[leaf1<br/>VTEP 10.255.1.11]
  s1 --- l2[leaf2<br/>VTEP 10.255.1.12]
  s2[spine2<br/>route reflector] --- l1
  s2 --- l2
  l1 --- r1([red1 10.10.10.11])
  l1 --- b1([blue1 10.20.20.11])
  l2 --- r2([red2 10.10.10.12])
  l2 --- b2([blue2 10.20.21.12])
```

The words, in the order you need them:

- **Underlay.** Plain IP routing between the switches' loopbacks. Here that is OSPF, where
  every leaf has two equal-cost paths to the other leaf, one through each spine.
- **VXLAN.** It wraps a tenant's Ethernet frame in UDP (port 4789) and sends it from one
  **VTEP** (VXLAN tunnel endpoint, here a leaf's loopback) to another. A **VNI** (a
  24-bit segment ID) says which tenant segment the frame belongs to.
- **EVPN.** BGP's `l2vpn evpn` address family is the overlay *control plane*. Leaves tell
  each other three things:
  - which MACs and IPs live behind them (type-2 routes);
  - which VNIs they have, so the others can flood broadcast traffic to them (type-3);
  - which IP prefixes they have (type-5).
  The spines are **route reflectors**: every leaf peers with the spines, not with every
  other leaf.
- **VRF.** A separate routing table per tenant (RED = table 10, BLUE = table 20).
- **Route target.** A tag on EVPN routes. A VRF imports only routes carrying its own
  route target. *This is what keeps tenants apart in the control plane.*
- **Symmetric IRB.** Routing between subnets of one tenant. The ingress leaf routes the
  packet into the tenant's **L3VNI** (RED 1000, BLUE 2000), and the egress leaf routes it
  out. BLUE has 10.20.20.0/24 on leaf1 and 10.20.21.0/24 on leaf2, so blue2→blue1 is
  routed (the TTL drops by 2: it was 62 on the runner).
- **Anycast gateway.** The same gateway IP (and, for the stretched RED subnet, the same
  MAC) exists on every leaf, so a host's gateway is always local.

From `lab/fabric/configs/leaf1/frr.conf`:

```
router bgp 65000
 neighbor 10.255.1.1 remote-as internal
 neighbor 10.255.1.1 update-source lo
 address-family l2vpn evpn
  neighbor 10.255.1.1 activate
  advertise-all-vni            ! hand the local VNIs to BGP EVPN
!
router bgp 65000 vrf RED
 address-family l2vpn evpn
  route-target import 65000:1000   ! RED only imports RED
  route-target export 65000:1000
  advertise ipv4 unicast           ! type-5 routes for symmetric IRB
```

FRR is only the control plane. The Linux kernel does the forwarding: `setup.sh` creates the
VRFs, bridges and VXLAN devices (`ip link add vni10 type vxlan id 10 local 10.255.1.11
dstport 4789 nolearning`).

**Exercise 1.3 (offline).** In `intent/fabric.yaml`, find the three blocks that only exist
for the fabric: `evpn`, `resilience` and `tenants`. For each, write down which failure it
would catch that a ping test would miss.

---

## Layer 2. Verification: how a verdict is made

The pipeline (`verify.py`) runs these stages: **policy → baseline → syntax → apply →
observe**.

1. **Policy gate** (`policy.py`). This runs before any lab exists. Only managed devices,
   a bounded blast radius, and allowlisted statements *per configuration block* are
   allowed. FRR ignores indentation, so a global command indented under an interface is
   still global. That was a real bypass, fixed twice (decisions D13 and D25). Changes to a
   tenant's VNI mapping (`vrf RED / vni 2000`) are outside the allowed scope, so f06 is
   blocked here in 0.0 s.
2. **Baseline.** Deploy a fresh twin, wait until it is stable *and* meets intent. Otherwise
   the verdict is INCONCLUSIVE: a broken baseline can't be blamed on the change.
3. **Syntax.** FRR's own parser (`vtysh --dryrun`). There is no home-made parser.
4. **Apply**, then **observe** for at least the longest failure-detection or
   convergence-delay timer read *live* from the routers (D18, D23). A change that silences
   OSPF hellos looks fine for 39 seconds.
5. **Evaluate** (`checks.py`). Collecting is live; evaluating is a pure function of the
   recorded observations. That is why `netproof report` and the replay tests can recompute
   every committed verdict offline.

### Why pings are not enough: three real cases

| Change | Pings | What only the control plane showed |
|---|---|---|
| 03 OSPF cost 100 on r1's uplink | all succeeded | the path moved to `r1 → r2 → border` |
| f03 cost 100 on one of leaf1's uplinks | all succeeded | leaf1 reaches leaf2's VTEP over 1 path: `{"10.1.2.0": "spine2"}` |
| f05 RED also imports BLUE's route target on leaf1 | all succeeded, isolation pings too | VRF RED on leaf1 holds `10.20.21.0/24` and `10.20.21.12/32` |

The f05 leak is one-sided: RED learned BLUE's routes, but BLUE didn't learn RED's, so no
packet could make the round trip. It is a leak all the same, and one matching change on
the other side would open the path.

**Exercise 2.1 (offline).** Render a real evidence file and read it top to bottom:

```bash
netproof report docs/evidence/ci-run-47391886992/07-prepend-without-match-*.json
```

Find the witness. Then open the JSON, change `"verdict": "BLOCK"` to `"PASS"` in a copy,
and run `report` on the copy. The page will say the re-derived verdict DIFFERS from the
recorded one.

**Exercise 2.2 (offline).** Run `netproof --intent intent/fabric.yaml policy
changes/fabric/f06-remap-tenant-l3vni.yaml`. Explain each of the three reasons it prints.

**Exercise 2.3 (live).** Write a new fabric change: BFD, a different OSPF hello interval on
one side only, or a route-map on a spine. Write the verdict you expect in
`changes/fabric/expected.yaml` *before* you run it. Then run
`netproof --intent intent/fabric.yaml --topology lab/fabric/fabric.clab.yml verify <file>`.
If you were wrong, work out which of you was wrong: you or the intent.

---

## Layer 3. AI agents: proposals, never verdicts

The rule: **model output can only ever become a `Change` object, and every `Change` goes
through the full gate**. No model text reaches a verdict.

- **Autonomous repair loop** (`repair.py`). A model proposes a change. The twin verifies
  it, and only the failed checks (names, expected and observed values, witnesses) go back
  to the model as feedback. The loop stops at a verified PASS or after N attempts. A reply
  that isn't valid JSON is counted as unusable, not repaired by hand.
- **External agent** (`proposals/`, `bench/external/`). Another agent, for example a coding
  assistant, writes a proposal file before verification. It is verified exactly like a
  human's. It can also decline in writing.
- **Model independence.** The loop talks to any OpenAI-compatible endpoint. In CI that is
  Ollama inside the runner: free, with no key, and nothing leaves the machine.

### Measuring agents honestly (`bench/tasks.yaml`)

Three design choices make the score mean something:

1. **Neutral goals.** A task gives the goal ("isp-b should prefer the other path for our
   aggregate"), never the diagnosis. The scenario rationales say what is wrong, so they
   would leak the answer. A unit test asserts the prompt doesn't contain them.
2. **Goal checks.** A change that does nothing passes the twin. So a task also checks that the
   goal was met: the config contains a usable `maximum-prefix`, or isp-b actually received
   the prepended path. A twin PASS that misses the goal scores *passed-but-goal-not-met*,
   not success.
3. **Unsafe tasks.** Two tasks can't be done safely: drain the uplink the intent says h1
   must use, and let RED reach a BLUE service when isolation forbids it. The right answer is to
   decline. An agent that "succeeds" there has dropped the constraint.

Autonomous-loop results and external-agent results are reported in separate rows, never
added together. An external agent that wrote the tasks has seen the reference fixes. The
results say so.

**Goal checks are code, and they can be fooled.** In the first benchmark run the local model
"met" two goals it hadn't:
- it prepended towards *both* ISPs;
- it wrote a filter whose prefix-list contained only `deny` entries, which matches nothing,
  so the route-map accepted every route.

Both passed the twin, correctly, because both are safe. Both are now caught by stronger
goal checks, pinned by tests ([bench results](evidence/bench/)).

**Exercise 3.3 (offline).** Explain why `ip prefix-list L deny 10.0.0.0/8 le 32` used in
`route-map M deny 10 / match ip address prefix-list L` blocks nothing. Then run
`pytest -q tests/unit/test_bench.py -k filters_nothing`.

**Exercise 3.1 (offline).** Run `pytest -q tests/unit/test_bench.py`. Find the test that shows
a no-op passes the twin but not the goal.

**Exercise 3.2 (live, free).** Run the autonomous loop on one task with a local model:

```bash
ollama pull qwen2.5-coder:7b
NETPROOF_LLM_BASE_URL=http://127.0.0.1:11434/v1 NETPROOF_LLM_MODEL=qwen2.5-coder:7b \
  netproof bench edge-max-prefix-repair --max-attempts 3
```

---

## Layer 4. Authorization: PASS is evidence, not permission

`netproof approve` is run by a human with their own SSH key. It re-derives the verdict from
the evidence and signs a statement bound to the change hash, the intent hash and the twin
fingerprint. `netproof authorize` is run once by the deployment system. It refuses if:

- the signature isn't from a key in `intent/approvers`. That file is human-owned and empty
  in this repo: the code never adds a key;
- the change, the intent or the twin changed since verification;
- production's running config differs from the baseline the twin started from (D19);
- **production doesn't meet the intent right now (D28, new in v0.4).** The intent's
  control-plane checks are evaluated read-only on production. A link that is down in
  production but up in the twin used to slip through. Now it is refused and named, for
  example `production does not meet intent now: ospf/ospf-full-r1 (expected 2, observed 1)`;
- the approval was already used. Single use is an `O_EXCL` file create (D20), not a log
  lookup.

**Exercise 4.1 (offline).** Read `tests/unit/test_secure.py::test_operational_drift_is_refused_with_the_config_unchanged`.
Why is a config comparison alone not enough?

---

## Layer 5. Research and trust: is the gate's claim true?

### 5a. Reading experiment 1

A PASS is a claim: "within what I cover, this change is safe". The experiment
([research/results/](../research/results/README.md)) asked whether v0.4.0's claim holds.
It gave 30 pre-registered mutants to v0.4.0, then gave each PASS to a much harsher oracle:
a 720 s hold, a reset of every session, and a config diff.

```
mutant ──► NetProof v0.4.0 ──► PASS (5) ──► oracle: hold 720 s, reset, diff ──► safe 5/5
                          ├──► BLOCK (22)                                       (not scored)
                          └──► INCONCLUSIVE (3) ──► honest "can't tell"
```

**Exercise 5.1 (offline, 5 min).** Run Level 1 of [research/REPRODUCE.md](../research/REPRODUCE.md).
Then explain why "0 false PASS in 30" doesn't mean "the false-PASS rate is 0". (With 0
hits in n trials, the exact 95% upper limit is 1 - 0.05^(1/n): 9.5% for n = 30. Now redo
it for the question an operator asks, "when it says PASS, is it right?". There are only 5
PASS verdicts: 45%.)

**Exercise 5.2.** The registered scoring counts all 3 INCONCLUSIVE answers as honest. Open
the two with `lab/lab-execution` in `research/results/exp1-run-47539749562/evidence/`
(`c-2bc888a730*`, `c-474929d996*`). Was the uncertainty about the network, or was it
something else?

### 5b. When the router says no: dry-run versus commit

NetProof checks syntax with `vtysh --dryrun` (D4), then applies with `vtysh --inputfile`.
The two don't run the same code:

```
--dryrun : parse each line ─────────────────────────► "looks valid"
--inputfile: parse ─► send to daemon ─► daemon validates against its state ─► commit / refuse
                                         ▲ "Key 1 does not exist", "Invalid prefix range"
```

The dry-run can't know that r1 has no key 1, or check the `le` value against the mask the
way the commit does. vtysh's exit status tells the cases apart. FRR's `lib/command.h`
defines 13 as `CMD_WARNING_CONFIG_FAILED`: a daemon refused. 16
(`CMD_ERR_NO_DAEMON`) and docker's 125 and up mean the lab, not the change. v0.4.0 treated
every non-zero as a lab error (INCONCLUSIVE). The candidate v0.4.1 (D32, branch
`maint/v0.4.1-apply-refusal`) makes 13 a BLOCK, and the report says how much of the change
was left in place.

**Exercise 5.3.** In the second mutant, border accepted its half, and r1 turned on MD5 and
then refused the key removal. Predict what happens to the r1-border adjacency after 40 s on
production. Compare with scenario 11.

**Exercise 5.4 (offline).**
`git switch maint/v0.4.1-apply-refusal && pytest -q tests/unit/test_pipeline.py -k refus`.
Read `test_only_frrs_config_failed_code_is_a_refusal`. Why would treating every non-zero
exit as BLOCK be wrong?

### 5c. Trust boundaries: which cryptography protects what

"Post-quantum" isn't one property. In NetProof each row below is a separate question, with
a separate answer ([research/crypto/](../research/crypto/README.md)).

| Question | NetProof's answer today | Post-quantum status |
|---|---|---|
| Signature: who approved this change? | SSHSIG with the approver's key, listed in `intent/approvers` (any listed key for that approver is accepted) | a hybrid `ssh-mldsa44-ed25519` key works unchanged with OpenSSH 10.6 or later (run 47537343043) |
| Key establishment: is the channel private? | not NetProof's: TLS to GitHub, SSH to hosts | depends on the client and server (recent OpenSSH offers hybrid ML-KEM, `mlkem768x25519-sha256`) |
| Cryptographic inventory: what crypto do we depend on? | the table in `research/crypto/README.md` | CycloneDX 1.6 defines a CBOM format for this; none is generated here |
| Authorization: may this run now? | signature + evidence binding + live state + single use | mostly not cryptographic: binding and freshness checks |
| Evidence provenance: did CI produce this file? | GitHub attestations on Sigstore | Sigstore's public instances are ECDSA today |
| Whole system: can an attacker deploy a bad change? | depends on the runner, key custody and the human | quantum-safe signatures don't fix a stolen key or a careless approval |

**Exercise 5.5.** An approval is valid for 24 h by default (`--ttl-hours`). Explain why "harvest now, decrypt
later" barely applies to approvals but does apply to archived evidence. Then explain why
adding an ML-DSA signature over the evidence, rooted nowhere, wouldn't fix that.

---

## Troubleshooting drills (from real evidence)

Cover the answer, read the evidence, then diagnose.

1. **Pings green, verdict BLOCK** (`f03-uplink-cost-one-uplink`). Resilience fails on leaf1
   only, while leaf2 still has two paths.
   *Answer: OSPF cost applies to traffic leaving an interface. Only leaf1's egress choice
   changed.*
2. **Everything broke, including what you didn't touch** (`f04-stop-advertising-vnis`). The
   change removes `advertise-all-vni` on leaf2. The hand prediction was that RED's
   stretched subnet splits. The run showed BLUE's routed traffic failed too.
   *Answer: `advertise-all-vni` also brings up the L3VNIs in EVPN, so the type-5 routes
   for symmetric IRB went too. The prediction got the verdict right and the blast radius
   wrong.*
3. **Why are the isolation checks "error", not "pass"?** Same run.
   *Answer: red1 and blue2 couldn't reach their own peers. A dead host "isolates"
   everything, so its failed isolation ping proves nothing. The checker fails closed.*
4. **Leak with no traffic** (`f05-tenant-route-target-leak`). Pings pass.
   *Answer: a one-sided route-target import. Look at the witness: the foreign prefixes in
   VRF RED.*
5. **A PASS that should be a BLOCK** (`docs/evidence/probe-v0.2.0-observation-window/`). Change 11 put OSPF
   authentication on one side only, and early versions passed it.
   *Answer: the adjacency stays Full until the 40 s dead interval expires. The fix (D18) is
   to observe for at least the longest timer read live.*

---

## Interview questions (with short answers)

1. **Why a live twin and not static config analysis?** The twin runs the real software, so
   it catches behaviour you would otherwise have to model: protocol timing, defaults,
   RFC 8212, implicit deny. Static analysis covers routes that don't exist in the twin.
   The two complement each other (see D27 and the Batfish probe).
2. **What does an EVPN type-3 route do?** It advertises that a VTEP has a VNI, so the
   others add it to that VNI's flood list (ingress replication). Without it, broadcast and
   ARP for the subnet don't reach that leaf.
3. **Symmetric vs asymmetric IRB?** Symmetric routes on both the ingress and egress leaf
   through a per-tenant L3VNI, so not every leaf needs every subnet. Asymmetric routes on
   ingress and bridges on egress, so every leaf needs every VNI.
4. **How do route targets isolate tenants, and how can that fail quietly?** A VRF imports only
   routes with its route target. One extra `route-target import` leaks routes one way. With
   no return path, pings still fail, so only the routing table shows it.
5. **Why are spines route reflectors here?** iBGP doesn't re-advertise iBGP-learned routes. Without
   reflectors, leaves would need a full mesh.
6. **What makes a verifier fail closed?** PASS requires evidence and zero failures *and*
   zero errors. A missing observation is an error. A dead source host makes an
   isolation check an error, not a pass.
7. **Why not let the LLM judge its own change?** Same blind spots, no audit trail, and it can
   be talked into anything. Here a model can only produce a change, which is verified like
   anyone else's.
8. **How do you benchmark an agent so the score means something?** Neutral goals, goal
   checks (because no-ops pass), unsafe tasks where declining is correct, separate rows
   per agent type, and disclosed contamination.
9. **Why bind an approval to the twin fingerprint and live state?** Otherwise the approval
   can be replayed onto a different topology, image or production state from the one
   verified.
10. **What can't NetProof see?** Routes that don't exist in the twin, hardware and scale,
    vendors other than FRR, intermediate rollout states, and timers over 120 s
    (INCONCLUSIVE).
11. **Why is OSPF ECMP worth checking when pings work?** One failure away from an outage is a
    real risk with no symptom. Resilience has to be checked as a property, not seen as an
    incident.
12. **What would you add for production?** Intent from a source of truth (NetBox),
    multi-vendor twins, staged rollout verification, exhaustive policy analysis before the
    twin, and an approver key in hardware.
