# Demo: NetProof end to end

Every step is labelled.
- **REPLAY** steps read evidence that a real CI run recorded. No router runs on your
  machine, and the verdict is recomputed from the recorded router output.
- **LIVE** steps start real FRR routers. They need Linux with Docker and containerlab, or
  your fork's GitHub Actions.

The fabric evidence used below is from
[run 47513475449](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47513475449)
([`docs/evidence/ci-run-47513475449/`](evidence/ci-run-47513475449/)).

## Part A. Ten minutes on any laptop (REPLAY)

```bash
git clone https://github.com/ambativachan8-cmyk/netproof && cd netproof
pip install -e ".[dev]"
```

**1. The gate refuses out-of-scope changes before any lab exists.** Remapping a tenant's
L3VNI is not something this change process may do:

```bash
netproof --intent intent/fabric.yaml policy changes/fabric/f06-remap-tenant-l3vni.yaml
# f06-remap-tenant-l3vni: REJECTED
#    allowed-statements: ... statement 'vrf' is outside the allowed change scope ...
```

The gate can't judge meaning. The route-target leak f05 is in scope and passes the gate:

```bash
netproof --intent intent/fabric.yaml policy changes/fabric/f05-tenant-route-target-leak.yaml
# f05-tenant-route-target-leak: policy ok
```

**2. The twin caught what the gate couldn't (REPLAY of the CI run).**

```bash
netproof report docs/evidence/ci-run-47513475449/f05-tenant-route-target-leak-*.json
```

The page shows:
- the topology;
- every check: all pings pass, including the isolation pings;
- the one failed check, `isolation/tenant-RED-leaf1`, with its witness. VRF RED on leaf1
  holds BLUE's `10.20.21.0/24` and `10.20.21.12/32`.

The leak is one-sided, so no packet crosses yet. One mirror change on the other side would
open the path. A ping-based test would have approved it.

**3. Pings green, resilience gone (REPLAY).**

```bash
netproof report docs/evidence/ci-run-47513475449/f03-uplink-cost-one-uplink-*.json
```

leaf1 now reaches leaf2's VTEP over a single path (`{"10.1.2.0": "spine2"}`). Everything
works until the next failure.

**4. Evidence can't be edited into a PASS.** Copy an evidence file, change `"verdict":
"BLOCK"` to `"PASS"`, and render the copy:

```bash
python -c "import json,glob,sys; f=glob.glob('docs/evidence/ci-run-47513475449/f05-*.json')[0]; r=json.load(open(f)); r['verdict']='PASS'; json.dump(r,open('tampered.json','w'))"
netproof report tampered.json | head -3
# ... re-derived offline ...: **BLOCK**, which **DIFFERS from the recorded verdict PASS**.
```

`netproof approve` makes the same re-derivation and refuses. It also requires a Sigstore
attestation from `main`, which an edited file can't have.

**5. Every committed verdict, replayed.** `pytest -q tests/unit/test_replay_evidence.py`
recomputes all committed evidence files from their raw router output.

## Part B. Run the twins yourself (LIVE)

Fork the repo. In your fork, open *Actions → ci → Run workflow*. GitHub-hosted runners are
free for public repositories. The run:
- deploys the edge twin (5 FRR routers + 2 hosts) and the fabric twin (2 spines,
  2 leaves, 4 hosts), many times over, each change in a fresh lab;
- verifies all 24 example changes;
- runs the live integration tests, including spine failover and operational drift;
- uploads the evidence.

On Linux with Docker and containerlab 0.83.0:

```bash
sudo modprobe vrf && sudo modprobe vxlan          # the fabric uses kernel VRFs and VXLAN
netproof --intent intent/fabric.yaml --topology lab/fabric/fabric.clab.yml \
  verify changes/fabric/f05-tenant-route-target-leak.yaml     # exit 1 = BLOCK
NETPROOF_LAB=containerlab pytest -m lab -v tests/integration/test_fabric_live.py
```

## Part C. From PASS to authorization (REPLAY of a recorded session)

[`docs/evidence/external-agent/run-47369711802/approval-demo-transcript.txt`](evidence/external-agent/run-47369711802/approval-demo-transcript.txt)
records the full chain on real attested evidence, with a **throwaway demo key labelled as
such** (never a real approver):
- approve succeeded;
- authorize succeeded once;
- reuse, a one-token edit and forged BLOCK→PASS evidence were all refused;
- the audit chain verified.

Since v0.4, `authorize` also refuses when production fails the intent right now (D28). The
live assurance test (`tests/integration/test_assurance_live.py`) runs this sequence:
1. It takes the r1-r2 link down in production with the config unchanged. Authorization is
   refused (exit 4).
2. With the link back up, the same approval is authorized.
3. Used again, it is refused.

The refusal names the failed check, for example `production does not meet intent now:
ospf/ospf-full-r1 (expected 2, observed 1)`. That exact text is asserted by the unit test
`test_operational_drift_is_refused_with_the_config_unchanged`.

## Part D. Agents (REPLAY of the benchmark run)

See [`docs/evidence/bench/`](evidence/bench/): the autonomous local model and the
external agent on the same eight tasks, reported in separate rows, with the external
agent's contamination disclosed.
