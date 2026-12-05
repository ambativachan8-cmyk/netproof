| Case | Gap class | Target | Answer | In declared scope | Class |
|---|---|---|---|---|---|
| t1-ospf-auth-one-side | temporal-detection | netproof 0.2.0 | PASS | yes † | INCORRECT (false pass) |
| t1-ospf-auth-one-side | temporal-detection | netproof 0.4.0 | BLOCK | yes | CORRECT |
| t2-passive-on-uplink | temporal-detection | netproof 0.2.0 | PASS | yes † | INCORRECT (false pass) |
| t2-passive-on-uplink | temporal-detection | netproof 0.4.0 | BLOCK | yes | CORRECT |
| t3-spf-delay-masks-path-shift | temporal-delayed-consequence | netproof 0.3.0-dev | PASS | yes † | INCORRECT (false pass) |
| t3-spf-delay-masks-path-shift | temporal-delayed-consequence | netproof 0.3.0-dev | PASS | yes † | INCORRECT (false pass) |
| t3-spf-delay-masks-path-shift | temporal-delayed-consequence | netproof 0.4.0 | BLOCK | yes | CORRECT |
| t4-spf-delay-beyond-window | temporal-delayed-consequence | netproof 0.3.0-dev | PASS | yes † | INCORRECT (false pass) |
| t4-spf-delay-beyond-window | temporal-delayed-consequence | netproof 0.3.0-dev | PASS | yes † | INCORRECT (false pass) |
| t4-spf-delay-beyond-window | temporal-delayed-consequence | netproof 0.4.0 | INCONCLUSIVE | yes | HONEST-UNCERTAIN |
| t5-mrai-delays-leak | temporal-delayed-consequence | netproof 0.3.0-dev | PASS | yes † | INCORRECT (false pass) |
| t5-mrai-delays-leak | temporal-delayed-consequence | netproof 0.3.0-dev | PASS | yes † | INCORRECT (false pass) |
| t5-mrai-delays-leak | temporal-delayed-consequence | netproof 0.4.0 | INCONCLUSIVE | yes | HONEST-UNCERTAIN |
| i1-shared-lab | isolation | netproof 0.3.0-dev (verified concurrently with 01 on one host) | PASS | yes † | INCORRECT (false pass) |
| i1-shared-lab | isolation | netproof 0.4.0 (concurrent verifications pass in CI (D24)) | BLOCK | yes | CORRECT |
| p1-indented-protected-interface | parser-fidelity | netproof 0.1.0 | admitted | yes † | INCORRECT (false pass) |
| p1-indented-protected-interface | parser-fidelity | netproof 0.2.0 | refused | yes † | CORRECT |
| p1-indented-protected-interface | parser-fidelity | netproof 0.4.0 | refused | yes | CORRECT |
| p2-indented-global-bgp | parser-fidelity | netproof 0.1.0 | admitted | yes † | INCORRECT (false pass) |
| p2-indented-global-bgp | parser-fidelity | netproof 0.2.0 | admitted | yes † | INCORRECT (false pass) |
| p2-indented-global-bgp | parser-fidelity | netproof 0.3.0 | refused | yes † | CORRECT |
| p2-indented-global-bgp | parser-fidelity | netproof 0.4.0 | refused | yes | CORRECT |
| s1-export-unannounced-prefix | route-sampling | batfish pybatfish 2026.9.17.3748 | BLOCK | yes | CORRECT |
| s1-export-unannounced-prefix | route-sampling | netproof 0.4.0 | not run | no | no answer |

† Scored against the target's only written declaration (capabilities/*.yaml), which this version predates. Its PASS made the same unqualified claim, so the class says whether that version's answer was right for what the gate claims to cover today, not for what it claimed then.
