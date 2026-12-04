# Probe: v0.2.0 returned false PASS on timer-driven failures

**What this shows:** the unchanged v0.2.0 verifier returned **PASS (17/17)** for two
changes that break an OSPF adjacency. The verdicts are wrong, and they were fixed in v0.3.0.

## Why it happened

After applying a change, v0.2.0 observed the twin for about 20 s: 8 s of settling, then 3
stable polls. FRR's default OSPF dead interval is 40 s. Some changes only stop hellos from
being accepted. The neighbor then stays FULL until the dead interval expires, and v0.2.0
had stopped looking by then. The evaluator was right about what it saw; it saw too early.
Replaying these files still gives PASS (`tests/unit/test_replay_evidence.py`), because the
recorded observation really shows every adjacency FULL.

| Scenario | Change | v0.2.0 verdict | Run |
|---|---|---|---|
| 11-ospf-auth-one-side | MD5 authentication on r1's uplink only | PASS (wrong) | [47383775415](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47383775415) |
| 13-passive-on-uplink | `ip ospf passive` on r1's uplink | PASS (wrong) | [47384123119](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47384123119) |

## How the runs were made

1. Branch `probe/v0.2.0-observation-window` (commit `cbc8352`) is the v0.2.0 tag plus the
   two scenario files only. No verifier code was changed.
2. `proposal.yml` was dispatched on that branch, once per file.
3. The evidence isn't attested: attestation runs only on `main`, so it can't be approved.
   It is kept as a record of the bug.

The expected verdicts (BLOCK) were reasoned out by hand before the runs, from the configs
and the protocol timers. See the rationale in each `changes/*.yaml`.

## The fix (v0.3.0)

After the change, the verifier reads the OSPF dead intervals and BGP hold times live from
the routers, and observes for at least the longest one. A change that raises a timer above
120 s can't be observed out, so it is INCONCLUSIVE rather than PASS
(`checks.detection_window`, D18).

Files are copied unmodified from each run's `proposal-evidence` artifact.
