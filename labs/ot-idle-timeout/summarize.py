#!/usr/bin/env python3
"""Summarise the probe's raw logs into summary.json and summary.md. Reads only the files
run.sh wrote; every number here is computed from those logs."""
import json
import re
import sys
from pathlib import Path


def events(path: Path) -> list[dict]:
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append({"ev": "unparsed", "line": line})
    return out


def invalid_drops(path: Path) -> int:
    for line in path.read_text().splitlines():
        if "ctstate INVALID" in line:
            return int(line.split()[0])
    return -1


def plc_sockets(path: Path) -> int:
    lines = [ln for ln in path.read_text().splitlines() if re.search(r":502\b", ln)]
    return len(lines)


def scenario(out: Path, meta: dict) -> dict:
    name = meta["scenario"]
    cli = events(out / f"{name}.client.jsonl")
    srv = events(out / f"{name}.server.jsonl")
    ok = [e for e in cli if e["ev"] == "poll_ok"]
    fails = [e for e in cli if e["ev"] == "poll_fail"]
    start = next(e["t"] for e in cli if e["ev"] == "client_start")
    end = next((e["t"] for e in cli if e["ev"] == "client_end"), cli[-1].get("t", start))
    times = [start] + [e["t"] for e in ok]
    gaps = [round(b - a, 1) for a, b in zip(times, times[1:])]
    first_fail = fails[0]["t"] if fails else None
    recovered_at = next((e["t"] for e in ok if first_fail and e["t"] > first_fail), None)
    kinds: dict[str, int] = {}
    for e in fails:
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    return {
        **meta,
        "polls_ok": len(ok),
        "polls_failed": len(fails),
        "fail_kinds": kinds,
        "connects": sum(e["ev"] == "client_connect" for e in cli),
        "server_accepts": sum(e["ev"] == "server_accept" for e in srv),
        "server_refused": sum(e["ev"] == "server_refused" for e in srv),
        "server_closed": [e.get("reason") for e in srv if e["ev"] == "server_conn_closed"],
        "fw_invalid_drops": invalid_drops(out / f"{name}.fw_counters.txt"),
        "plc_established_sockets_at_end": plc_sockets(out / f"{name}.plc_sockets.txt"),
        "longest_gap_between_good_polls_s": max(gaps) if gaps else round(end - start, 1),
        "outage_after_first_failure_s": (round(recovered_at - first_fail, 1) if recovered_at
                                         else round(end - first_fail, 1) if first_fail else 0),
        "recovered": bool(recovered_at) if first_fail else None,
        "run_s": round(end - start, 1),
    }


def main() -> None:
    out = Path(sys.argv[1])
    rows = [scenario(out, json.loads(p.read_text())) for p in sorted(out.glob("*.meta.json"))]
    (out / "summary.json").write_text(json.dumps(rows, indent=2))
    head = ("| scenario | fw idle | loose | polls ok | polls failed (kind) | client connects | "
            "PLC refused | fw INVALID drops | PLC sockets at end | longest gap s | "
            "outage after 1st failure s | recovered |")
    md = [f"Kernel: {(out / 'kernel.txt').read_text().strip()}", "", head,
          "|" + "---|" * (head.count("|") - 1)]
    for r in rows:
        kinds = ", ".join(f"{k} {v}" for k, v in r["fail_kinds"].items()) or "-"
        md.append(f"| {r['scenario']} | {r['fw_idle_s']} | {r['tcp_loose']} | {r['polls_ok']} | "
                  f"{r['polls_failed']} ({kinds}) | {r['connects']} | {r['server_refused']} | "
                  f"{r['fw_invalid_drops']} | {r['plc_established_sockets_at_end']} | "
                  f"{r['longest_gap_between_good_polls_s']} | {r['outage_after_first_failure_s']} | "
                  f"{r['recovered']} |")
    (out / "summary.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
