# Evidence: CI run 47346495743

- Run: https://github.com/ambativachan8-cmyk/netproof/actions/runs/47346495743
- Commit: `415015a0922792bab4597845fc269f9760a81523`
- Environment: GitHub-hosted `ubuntu-24.04` runner, containerlab 0.83.0 (sha256-verified .deb),
  `quay.io/frrouting/frr:10.7.1`, `alpine:3.20`
- Produced by `netproof verify changes/0*.yaml` (CLI step). The same run's pytest step re-verified
  every scenario on fresh twins and passed 13/13 integration tests, including the MCP stdio
  end-to-end test.

These files are copied unmodified from the run's `twin-evidence` artifact. Each one holds the
change and its sha256, every check result, and the raw FRR JSON observed before and after the
change. `tests/unit/test_replay_evidence.py` re-evaluates them offline and must reproduce the
recorded verdicts.

| Change | Verdict | Time | What the routers showed |
|---|---|---|---|
| 01 inbound bogon filter | **PASS** | 59.9 s | 17/17 checks passed |
| 02 catch-all `permit 20` on ISP-OUT | **BLOCK** | 61.9 s | isp-a received `192.0.2.0/24` with AS path `65001 65020`; isp-b received `0.0.0.0/0` and `198.51.100.0/24` with `65001 65010` (transit leak both ways) |
| 03 OSPF cost 100 on r1 uplink | **BLOCK** | 62.1 s | path `r1 → r2 → border → isp-a` instead of `r1 → border → isp-a`; all 3 pings succeeded |
| 04 remove ISP-OUT toward isp-a | **BLOCK** | 56.8 s | isp-a received nothing (`203.0.113.0/24` missing, RFC 8212); h1 → isp-a ping lost its return path |
| 05 prefix-list without a final permit | **BLOCK** | 59.0 s | r1 had no route to 198.51.100.1 (default withdrawn); both Internet pings failed; h1 → h2 still fine |
| 06 edit the isp-a router | **BLOCK** | 0.0 s | rejected by the policy gate (`devices-in-scope`); the lab was never deployed |
