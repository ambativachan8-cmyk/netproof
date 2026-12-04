# Evidence: CI run 47366323337 (v0.2 Secure)

- Run: https://github.com/ambativachan8-cmyk/netproof/actions/runs/47366323337
- Commit: `e9b9dba`
- Environment: GitHub-hosted `ubuntu-24.04`, containerlab 0.83.0 (sha256-verified), FRR
  10.7.1 and Alpine 3.20 pinned by digest, Python deps hash-locked
- Produced by `netproof verify changes/0*.yaml` (CLI step). The same run passed 16/16
  integration tests on fresh twins, including MCP stdio and `test_frr_indentation_is_not_a_boundary`.
- All evidence files of the run are Sigstore-attested
  (`gh attestation verify FILE --repo ambativachan8-cmyk/netproof --source-ref refs/heads/main`).

| Change | Verdict | Time |
|---|---|---|
| 01 inbound bogon filter | **PASS** (17/17) | 59.3 s |
| 02 catch-all `permit 20` on ISP-OUT | **BLOCK** (leak to both ISPs) | 58.4 s |
| 03 OSPF cost 100 on r1 uplink | **BLOCK** (path) | 54.9 s |
| 04 remove ISP-OUT toward isp-a | **BLOCK** (export missing) | 56.9 s |
| 05 prefix-list without final permit | **BLOCK** (reachability, path) | 61.9 s |
| 06 edit the isp-a router | **BLOCK** (policy gate) | 0.0 s |
| 07 prepend route-map without `match` (unseen) | **BLOCK**: isp-b received `198.51.100.0/24` via `65001 65001 65001 65010` | 54.6 s |

Each report that reached the lab records the twin fingerprint it was produced against
(`twin.sha256` 05485e4c...). 06 never reached the lab, so it has none. `audit.jsonl` is the
run's hash-chained audit log: 7 CLI verifications, then 1 verification by the MCP stdio test
(actor `mcp-agent`). `netproof audit-verify` passed in CI and passes on this copy. Files are copied unmodified from the `twin-evidence` artifact.
