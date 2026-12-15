# Firewall idle timeout vs long-lived Modbus TCP sessions

An experiment, not part of NetProof verification. It measures what happens when a
stateful firewall's idle timer expires on a quiet, long-lived Modbus TCP session, the
failure described in Ryan Huff's
[Modbus TCP and DNP3 explained for network engineers](https://ryanthomashuff.com/modbus-tcp-dnp3-explained/).

```
cli (master)  --  fw (Linux iptables + conntrack)  --  plc (Modbus server)
192.0.2.10        192.0.2.1 | 198.51.100.1             198.51.100.20
```

- Three network namespaces on one Linux host. Documentation addresses only (RFC 5737).
- `modbus_probe.py`: a stdlib-only Modbus TCP client and server (function code 0x03 only).
  The client polls, waits 5 s for a response, and reconnects 1 s after a failure.
- The firewall allows only master-to-PLC sessions on TCP 502 and drops `INVALID` packets.
  Its established-TCP idle timer is **scaled down to 20 s** (production firewalls are
  typically on the order of an hour). Slow polls are every 30 s, so every quiet gap is
  longer than the timer.
- `nf_conntrack_tcp_loose=0` makes a mid-stream packet with no session `INVALID`, like most
  stateful firewalls. Scenario s7 keeps the Linux default (`1`) for contrast.
- A "one-connection PLC" is emulated: the server resets any new session while it already
  holds one.

Run: `sudo bash run.sh` (Linux, root). In CI: `.github/workflows/ot-idle-probe.yml` runs on
a push to the `ot-idle-probe` branch.

## Results

[Run 49612375670](https://github.com/ambativachan8-cmyk/netproof/actions/runs/49612375670),
ubuntu-24.04 runner, kernel 7.0.0-1018-aws. Raw logs, firewall counters and the PLC's open
sockets are in `results/run-49612375670/`. Each scenario ran once.

| scenario | polls ok | polls failed | PLC refused | fw INVALID drops | PLC sockets left open | result |
|---|---|---|---|---|---|---|
| s1 poll every 2 s | 30 | 0 | 0 | 0 | 0 | never idle long enough, no failures |
| s2 poll every 30 s | 4 | 3 timeouts | 0 | 33 | 4 | every poll after a quiet gap timed out, then a reconnect worked; the PLC never saw a close |
| s3 s2 + client keepalive 10 s | 5 | 0 | 0 | 0 | 0 | keepalive below the timer kept the session |
| s4 s2 + one-connection PLC | 1 | 1 timeout + 94 resets | 94 | 10 | 1 | not recovered in the 95 s after the first failure; the PLC still held the dead session |
| s5 s4 + PLC keepalive 10 s | 5 | 0 | 0 | 0 | 0 | keepalive below the timer, on the PLC side, also kept it |
| s6 s4 + PLC keepalive 25 s | 4 | 3 timeouts + 15 resets | 15 | 47 | 1 | keepalive above the timer doesn't keep the session, but kills the dead one after ~41 s idle; recovery 6 s after each failure |
| s7 s2 with Linux default `tcp_loose=1` | 5 | 0 | 0 | 4 | 1 | conntrack re-adopted each mid-stream poll as NEW (5 NEW = 1 SYN + 4), so the failure never shows |

Notes:
- "PLC sockets left open" counts ESTABLISHED sessions on the server one second after the
  client exited. The client's final FIN is dropped when the session was idle longer than the
  timer (s2, s4, s6, s7), so it stays open on the server.
- s7's 4 INVALID drops are that final FIN and its retransmits: loose mode re-adopts ACK
  segments, not FINs.

## Limits

- Linux conntrack stands in for a commercial firewall; vendor behaviour differs.
- Timers are scaled (20 s firewall, 30 s polls). The mechanism doesn't depend on the scale;
  the minutes do.
- The one-connection PLC is emulated. Real devices vary: some refuse, some reset, some evict
  the oldest session.
- Modbus TCP only. DNP3 is not tested here.
- One run per scenario.
