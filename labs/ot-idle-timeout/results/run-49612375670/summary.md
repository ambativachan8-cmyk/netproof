Kernel: 7.0.0-1018-aws

| scenario | fw idle | loose | polls ok | polls failed (kind) | client connects | PLC refused | fw INVALID drops | PLC sockets at end | longest gap s | outage after 1st failure s | recovered |
|---|---|---|---|---|---|---|---|---|---|---|---|
| s1_fast_poll | 20 | 0 | 30 | 0 (-) | 1 | 0 | 0 | 0 | 2.0 | 0 | None |
| s2_slow_poll | 20 | 0 | 4 | 3 (timeout 3) | 4 | 0 | 33 | 4 | 36.0 | 1.0 | True |
| s3_client_keepalive | 20 | 0 | 5 | 0 (-) | 1 | 0 | 0 | 0 | 30.0 | 0 | None |
| s4_slow_poll_conn_limit | 20 | 0 | 1 | 95 (timeout 1, reset 94) | 95 | 94 | 10 | 1 | 0.0 | 95.1 | False |
| s5_server_keepalive_limit | 20 | 0 | 5 | 0 (-) | 1 | 0 | 0 | 0 | 30.0 | 0 | None |
| s6_server_ka_above_timer | 20 | 0 | 4 | 18 (timeout 3, reset 15) | 19 | 15 | 47 | 1 | 41.0 | 6.0 | True |
| s7_linux_default_loose | 20 | 1 | 5 | 0 (-) | 1 | 0 | 4 | 1 | 30.0 | 0 | None |
