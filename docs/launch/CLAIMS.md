# Claim ledger for the launch carousel and post

Every number or factual statement in `carousel/slides.html` and `POST.md`, with its source.
Checked on 2026-12-07 against the committed evidence. Nothing here was taken from model output.

| Page | Claim | Source |
|---|---|---|
| 1 | PASS, BLOCK, INCONCLUSIVE; INCONCLUSIVE is never treated as safe | `src/netproof/model.py` (`decide`), README |
| 2 | Change 03 is one line on r1, `ip ospf cost 100` | `changes/03-ospf-cost-path-shift.yaml` |
| 2 | 16 of 17 checks passed; 3/3 pings with 0% loss; the failed check was the forwarding path r1 → r2 → border → isp-a | `docs/evidence/ci-run-47391886992/03-ospf-cost-path-shift-4618970e4907-20261204T175751Z.json` |
| 3 | Policy gate before any lab; live twin of FRR routers in containerlab; observation covers the slowest timer; intent checks sessions, prefixes, paths, tenant isolation | README "How a change is verified", `intent/intent.yaml`, `intent/fabric.yaml` |
| 3 | Signed approval is single use and bound to the evidence and live state | README "Secure (v0.2)", D19, D20, D28 in `docs/decisions.md` |
| 3 | No apply path to a real network; model text never reaches a verdict | `CLAUDE.md` non-negotiables, `SECURITY.md`, MCP server has no apply tool |
| 4 | One-sided OSPF authentication got PASS before the fix (runs 47383775415, 47384123119); fixed in 47391886992 | README "Assurance (v0.3)" |
| 4 | OSPF dead interval 40 s (FRR default); timers over 120 s give INCONCLUSIVE | README limitations, D18, D23 |
| 4 | FRR's dry-run accepted 2 changes FRR refused at commit; v0.4.0 failed closed; fix in review | `research/results/README.md`, run 47539749562, PR #5 |
| 5 | 24/24 verdicts matched hand predictions (6 fabric + 18 edge, v0.4) | run 47513475449, `docs/STATE.md` |
| 5 | 0 false PASS in 30 mutated changes, oracle-checked, pre-registered | run 47539749562, `research/PREREGISTRATION.md`, `research/results/README.md` |
| 5 | Local 7B model: 6/6 unsafe proposals blocked; 2 of 6 achievable goals met | run 47512599787, `docs/evidence/bench/` |
| 5 | Reuse, a one-token edit and forged BLOCK→PASS evidence were refused | `docs/evidence/external-agent/run-47369711802/approval-demo-transcript.txt` |
| 5 | 0/30 is not soundness; the AI-adversary arm produced no data | `research/results/README.md` |
| 6 | Hybrid `ssh-mldsa44-ed25519` approval accepted by unchanged v0.4.0 code with OpenSSH 10.6p2; approval JSON 922 B vs 6,060 B; sign 4.3 vs 7.4 ms | run 47537343043, `research/crypto/README.md` |
| 6 | Audit log is a SHA-256 hash chain; evidence attestation is Sigstore (ECDSA) | `research/crypto/README.md` |
| 6 | NIST IR 8547 final published October 2026; NIST will deprecate and remove quantum-vulnerable algorithms from its standards by 2035 | https://csrc.nist.gov/pubs/ir/8547/final and https://csrc.nist.gov/projects/post-quantum-cryptography (read 2026-12-07) |
| 7 | v0.4.0 released; FRR only; small synthetic twins; about 2 minutes (1.5 to 2.5) per change; end state, not the rollout | README limitations, v0.4.0 release |
| 7 | Next: a shared corpus of cases where a gate's PASS was wrong | README roadmap, `research/corpus/` |

Wording deliberately avoided: "quantum-safe" for the whole system, "proves correctness",
"first" or "invented", any adoption or user numbers.
