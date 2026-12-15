#!/usr/bin/env python3
"""Synthetic Modbus TCP client and server for the idle-timeout probe. Python stdlib only.

Implements function code 0x03 (read holding registers) and nothing else. This is a test
harness, not a Modbus implementation. Every event is printed as one JSON line with a
CLOCK_MONOTONIC timestamp, which network namespaces share, so client and server logs
line up.
"""
import argparse
import json
import socket
import struct
import threading
import time


def log(ev: str, **kw) -> None:
    kw = {"t": round(time.monotonic(), 3), "ev": ev, **kw}
    print(json.dumps(kw), flush=True)


def keepalive(s: socket.socket, idle: int, intvl: int, cnt: int) -> None:
    s.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, idle)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, intvl)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, cnt)


def recv_exact(s: socket.socket, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


# ---------------------------------------------------------------- server (the "PLC")

def serve(args: argparse.Namespace) -> None:
    ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    ls.bind((args.bind, 502))
    ls.listen(16)
    active: set[str] = set()
    lock = threading.Lock()
    log("server_listen", max_conns=args.max_conns, ka_idle=args.ka_idle)

    def handle(c: socket.socket, peer: str) -> None:
        reason = "closed by peer"
        try:
            while True:
                hdr = recv_exact(c, 7)
                if hdr is None:
                    break
                tid, _pid, length, uid = struct.unpack(">HHHB", hdr)
                pdu = recv_exact(c, length - 1)
                if pdu is None:
                    break
                if pdu[0] == 0x03:
                    _start, qty = struct.unpack(">HH", pdu[1:5])
                    regs = [int(time.monotonic()) & 0xFFFF] + [0] * (qty - 1)
                    body = bytes([0x03, 2 * qty]) + struct.pack(f">{qty}H", *regs)
                else:
                    body = bytes([pdu[0] | 0x80, 0x01])  # illegal function
                c.sendall(struct.pack(">HHHB", tid, 0, len(body) + 1, uid) + body)
        except OSError as exc:
            reason = repr(exc)
        finally:
            with lock:
                active.discard(peer)
                n = len(active)
            c.close()
            log("server_conn_closed", peer=peer, reason=reason, active=n)

    while True:
        c, addr = ls.accept()
        peer = f"{addr[0]}:{addr[1]}"
        with lock:
            n = len(active)
            full = bool(args.max_conns) and n >= args.max_conns
            if not full:
                active.add(peer)
        if full:
            # Connection table full: reset the new session (emulates a device with a
            # small, fixed number of Modbus TCP connections).
            c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            c.close()
            log("server_refused", peer=peer, active=n)
            continue
        if args.ka_idle:
            keepalive(c, args.ka_idle, args.ka_intvl, args.ka_cnt)
        log("server_accept", peer=peer, active=n + 1)
        threading.Thread(target=handle, args=(c, peer), daemon=True).start()


# ---------------------------------------------------------------- client (the "SCADA master")

def client(args: argparse.Namespace) -> None:
    end = time.monotonic() + args.duration
    s: socket.socket | None = None
    tid = 0
    log("client_start", interval=args.interval, timeout=args.timeout, ka_idle=args.ka_idle)
    while time.monotonic() < end:
        if s is None:
            try:
                s = socket.create_connection((args.host, 502), timeout=args.timeout)
                if args.ka_idle:
                    keepalive(s, args.ka_idle, args.ka_intvl, args.ka_cnt)
                log("client_connect", local=f"{s.getsockname()[0]}:{s.getsockname()[1]}")
            except OSError as exc:
                log("client_connect_fail", err=repr(exc))
                s = None
                time.sleep(args.retry)
                continue
        tid = (tid + 1) & 0xFFFF
        req = struct.pack(">HHHBBHH", tid, 0, 6, 1, 0x03, 0, 10)
        t0 = time.monotonic()
        try:
            s.settimeout(args.timeout)
            s.sendall(req)
            hdr = recv_exact(s, 7)
            if hdr is None:
                raise ConnectionError("closed by peer")
            rtid, _pid, length, _uid = struct.unpack(">HHHB", hdr)
            body = recv_exact(s, length - 1)
            if body is None:
                raise ConnectionError("closed by peer")
            if rtid != tid or body[0] != 0x03:
                raise ConnectionError(f"bad response tid={rtid} fc={body[0]}")
            log("poll_ok", tid=tid, rtt_ms=round((time.monotonic() - t0) * 1000, 2),
                value=struct.unpack(">H", body[2:4])[0])
        except (OSError, ConnectionError) as exc:
            kind = ("timeout" if isinstance(exc, TimeoutError)
                    else "reset" if isinstance(exc, ConnectionResetError) else "error")
            log("poll_fail", tid=tid, kind=kind, err=repr(exc),
                waited_s=round(time.monotonic() - t0, 3))
            s.close()
            s = None
            time.sleep(args.retry)
            continue
        time.sleep(args.interval)
    log("client_end")


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="mode", required=True)
    for name in ("server", "client"):
        sp = sub.add_parser(name)
        sp.add_argument("--ka-idle", type=int, default=0, help="TCP keepalive idle s (0 = off)")
        sp.add_argument("--ka-intvl", type=int, default=5)
        sp.add_argument("--ka-cnt", type=int, default=3)
        if name == "server":
            sp.add_argument("--bind", required=True)
            sp.add_argument("--max-conns", type=int, default=0, help="0 = unlimited")
        else:
            sp.add_argument("--host", required=True)
            sp.add_argument("--interval", type=float, required=True, help="s between polls")
            sp.add_argument("--duration", type=float, required=True)
            sp.add_argument("--timeout", type=float, default=5.0, help="response timeout s")
            sp.add_argument("--retry", type=float, default=1.0, help="s before reconnecting")
    args = p.parse_args()
    serve(args) if args.mode == "server" else client(args)


if __name__ == "__main__":
    main()
