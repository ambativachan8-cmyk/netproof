# CI run 47391886992: v0.3 assurance, 18 scenarios on the live twin

Run: https://github.com/ambativachan8-cmyk/netproof/actions/runs/47391886992 (PR #2,
commit `ed38f32`, FRR 10.7.1, containerlab 0.83.0). Files are copied unmodified from the
run's `twin-evidence` artifact. This is a pull-request run, so the evidence isn't attested
and can't be approved. Attestation happens only on `main`.

**18 of 18 verdicts match the hand-reasoned `changes/expected.yaml`, and 34 of 34 live
integration tests passed.**

| Scenario | Verdict | What the routers showed |
|---|---|---|
| 01, 08, 09, 10 (safe changes) | PASS | all checks held |
| 02 to 07, 11 to 14 (unsafe changes) | BLOCK | as in earlier runs |
| 15: SPF delay 90 s + change 03's cost change | **BLOCK** | observed for 90 s (r1 `ospf-spf-delay` 90 s); path became `r1 → r2 → border → isp-a`. Before D23 this was PASS. |
| 16: SPF delay 600 s | **INCONCLUSIVE** | `failure-detection-window`: 600 s > 120 s |
| 17: MRAI 600 s + catch-all export | **INCONCLUSIVE** | `failure-detection-window`: border `bgp-mrai` 600 s |
| 18: MRAI 90 s + catch-all export | **BLOCK** | after 90 s, isp-a received `0.0.0.0/0` and `192.0.2.0/24` via `65001 65020`, and isp-b received `198.51.100.0/24` via `65001 65010`. This is the leak that the 600 s MRAI of 17 held back. |

Also in this run:
- `assurance-concurrency.json`: two verifications ran at once in separate labs
  (`netproof-43407baf`, `netproof-3741274d`). 03 gave BLOCK and 01 gave PASS. Before D24
  the same timing gave PASS for 03.
- `assurance-live-state.json`: authorization against a second lab playing production,
  with a throwaway demo key. Drift was refused, a reverted drift was authorized once, the
  same approval used again was refused, and a replay after deploy with the ledger wiped was
  refused.
- `test_frr_indentation_is_not_a_boundary`: FRR runs a nested
  `bgp route-map delay-timer` as a global command (D25).
- The second `03-...` evidence file comes from the integration test stage, which verified
  03 again.
