# CI run 47513475449: v0.4, the edge twin and the EVPN-VXLAN fabric twin

Run: https://github.com/ambativachan8-cmyk/netproof/actions/runs/47513475449 (PR #3,
branch `v0.4-fabric`, FRR 10.7.1, containerlab 0.83.0). The files are copied unmodified
from the run's artifacts. The three audit logs were renamed so they can share this
folder:
- `twin-evidence/audit.jsonl` → `audit-edge.jsonl`;
- `twin-fabric-evidence/audit.jsonl` → `audit-fabric.jsonl`;
- `twin-integration-evidence/audit.jsonl` → `audit-integration.jsonl`.

This is a pull-request run, so the evidence isn't attested and can't be approved.

**All five jobs passed:**
- 24 of 24 verdicts match the hand-reasoned expectations: 18 in `changes/expected.yaml`
  and 6 in `changes/fabric/expected.yaml`;
- 12 of 12 fabric live tests;
- the edge twin's live integration tests.

## Fabric scenarios (`f0*.json`)

| Change | Verdict | What the routers showed |
|---|---|---|
| f01 OSPF hello 1 s / dead 4 s on both ends of leaf1-spine1 | PASS | 27/27 checks held |
| f02 cost 20 on both of leaf1's uplinks | PASS | ECMP kept: two next hops to leaf2's VTEP |
| f03 cost 100 on one of leaf1's uplinks | **BLOCK** | every ping succeeded. leaf1 reaches 10.255.1.12 over one path only (`10.1.2.0` → spine2) |
| f04 remove `advertise-all-vni` on leaf2 | **BLOCK** | both leaves lost each other from VNI 10's flood list. RED *and* BLUE pings failed, and the isolation checks are errors because their source hosts are cut off |
| f05 RED imports BLUE's route target on leaf1 | **BLOCK** | every ping succeeded, isolation pings included. VRF RED on leaf1 holds `10.20.21.0/24` and `10.20.21.12/32` |
| f06 remap RED's L3VNI | **BLOCK** | refused by the policy gate before any lab existed (0.0 s) |

The hand prediction for f04 got the verdict right but expected only RED's stretched subnet
to break. The run showed BLUE's routed traffic broke too: without `advertise-all-vni`, the
L3VNIs leave EVPN as well.

## Spine failure (`fabric-spine-failure.json`)

spine1's interfaces were set down. Both tenants kept working, and isolation held. The
leaf-spine1 sessions failed and the spine2 sessions passed. Both resilience checks
reported the lost path.

The run before this one (47512545394) showed a fail-open bug: FRR kept leaf1's dead eth1
next hop with `"fib": true` but without `"active"`, and the ECMP check counted it as a
second path. It was fixed in this commit (a next hop counts only with `"active": true`),
and the raw route lookups are recorded in the file.

## Edge scenarios (`01-*` to `18-*`)

The same 18 verdicts as v0.3 (run 47391886992), now re-verified with v0.4 code.

## Authorization (`assurance-live-state.json`)

Authorization ran against a second lab playing production, with a throwaway demo key.

| Step | Exit | Production config hash |
|---|---|---|
| out-of-band config edit on r1 | 4 (refused) | changed |
| **r1-r2 link down, config unchanged** | **4 (refused)** | `de53477d…`, identical to the verified baseline |
| link back up | 0 (authorized) | `de53477d…` |
| same approval again | 4 | |
| replay after deploy, ledger and audit log wiped | 4 | changed |

The second row is D28. Before v0.4, the config comparison alone would have authorized it.
