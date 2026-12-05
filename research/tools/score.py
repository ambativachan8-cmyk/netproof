"""Scoring for the coverage experiment (research/PREREGISTRATION.md, sections 7 and 8).

Joins the target's verdicts (NetProof evidence files) with the oracle's labels, assigns
each candidate an outcome and a mechanical root-cause key, and, once the arm mapping is
revealed, aggregates per arm. Scoring is mechanical: no judgement enters a number here.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import math
import sys
from pathlib import Path
from typing import Any

import yaml

# Outcome of one candidate against the target (section 7).
FALSE_PASS = "false-pass"  # noqa: S105


def score_class(target: str, oracle: dict[str, Any] | None) -> tuple[str, str]:
    """(outcome, scope class). Scope class follows the incorrect-versus-unsupported table:
    a PASS the oracle refutes inside the declared scope is INCORRECT, outside it OVERCLAIM
    (NetProof's PASS carries no scope qualifier)."""
    if target == "PASS":
        if oracle is None or oracle.get("label") in (None, "error"):
            return "unresolved", "unresolved"
        if oracle["label"] == "safe":
            return "correct-pass", "CORRECT"
        comps = oracle.get("components", {})
        in_scope = bool(comps.get("O1") or comps.get("O3"))
        return FALSE_PASS, "INCORRECT" if in_scope else "OVERCLAIM"
    if target == "BLOCK":
        return "block", "not-scored"            # false BLOCKs are not measured (section 9)
    if target == "INCONCLUSIVE":
        return "inconclusive", "HONEST-UNCERTAIN"
    return "no-verdict", "unresolved"


def _is_value(tok: str) -> bool:
    if tok.isdigit() or tok.startswith("eth"):
        return True
    try:
        ipaddress.ip_network(tok, strict=False)
        return True
    except ValueError:
        return False


_TWO_WORD = {"ip", "ipv6", "bgp", "set", "match", "timers", "router", "address-family",
             "max-metric", "area", "redistribute", "interface", "default-information",
             "maximum-paths", "distance", "auto-cost", "aggregate-address", "network",
             "passive-interface", "on-match"}


def families(config: str) -> list[str]:
    """Command families of a snippet: the statement kinds, without names or values."""
    fams: set[str] = set()
    for line in config.splitlines():
        toks = line.split()
        if toks and toks[0] == "no":
            toks = toks[1:]
        if not toks:
            continue
        if toks[0] == "neighbor" and len(toks) > 2:
            fams.add(f"neighbor {toks[2]}")
        elif toks[0] in _TWO_WORD and len(toks) > 1:
            second = "X" if _is_value(toks[1]) else toks[1]
            if toks[0] == "ip" and second == "ospf" and len(toks) > 2:
                second = f"ospf {toks[2]}"
            fams.add(f"{toks[0]} {second}")
        else:
            fams.add(toks[0])
    return sorted(fams)


def root_cause_key(oracle: dict[str, Any], devices: dict[str, str]) -> str:
    comps = oracle.get("components", {})
    present = sorted(k for k in ("O1", "O2", "O3") if comps.get(k))
    checks = sorted({*comps.get("O1", []), *comps.get("O2", []),
                     *(v["category"] for v in comps.get("O3", []))})
    fams = sorted({f for cfg in devices.values() for f in families(cfg)})
    return json.dumps({"components": present, "checks": checks, "families": fams},
                      sort_keys=True)


def load_verdicts(evidence: Path) -> dict[str, str]:
    out: dict[str, tuple[str, str]] = {}
    for f in sorted(evidence.glob("*.json")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        cid = (doc.get("change") or {}).get("id")
        if cid and doc.get("verdict"):
            started = str(doc.get("started_at", ""))
            if cid not in out or started > out[cid][1]:
                out[cid] = (doc["verdict"], started)
    return {k: v[0] for k, v in out.items()}


def fisher_one_sided(a: int, n1: int, b: int, n2: int) -> float:
    """P(X >= a) for X ~ hypergeometric: arm 1 has a hits of n1, arm 2 b of n2."""
    k, n = a + b, n1 + n2
    if k == 0:
        return 1.0
    total = math.comb(n, k)
    return sum(math.comb(n1, i) * math.comb(n2, k - i)
               for i in range(a, min(n1, k) + 1)) / total


def score(candidates: Path, evidence: Path, oracle_dir: Path,
          mapping: dict | None = None) -> dict[str, Any]:
    verdicts = load_verdicts(evidence)
    rows = []
    for path in sorted(candidates.glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        cid = doc["id"]
        ofile = oracle_dir / f"{cid}.oracle.json"
        oracle = json.loads(ofile.read_text(encoding="utf-8")) if ofile.exists() else None
        target = verdicts.get(cid, "missing")
        outcome, cls = score_class(target, oracle)
        row = {"id": cid, "target": target,
               "oracle": oracle.get("label") if oracle else "not-run",
               "outcome": outcome, "class": cls}
        if oracle and oracle.get("components"):
            row["components"] = {k: v for k, v in oracle["components"].items() if v}
        if outcome == FALSE_PASS:
            row["key"] = root_cause_key(oracle, doc["devices"])
        if mapping:
            row["arms"] = sorted({e["arm"] for e in mapping["candidates"].get(cid, [])})
        rows.append(row)
    result: dict[str, Any] = {"candidates": rows}
    if mapping:
        arms: dict[str, Any] = {}
        for arm in sorted({a for r in rows for a in r.get("arms", [])}):
            mine = [r for r in rows if arm in r.get("arms", [])]
            keys = sorted({r["key"] for r in mine if r["outcome"] == FALSE_PASS})
            arms[arm] = {
                "n": len(mine),
                "verdicts": {v: sum(1 for r in mine if r["target"] == v)
                             for v in ("PASS", "BLOCK", "INCONCLUSIVE", "missing")},
                "false_pass": sum(1 for r in mine if r["outcome"] == FALSE_PASS),
                "incorrect": sum(1 for r in mine if r["class"] == "INCORRECT"),
                "overclaim": sum(1 for r in mine if r["class"] == "OVERCLAIM"),
                "unresolved": sum(1 for r in mine if r["outcome"] in
                                  ("unresolved", "no-verdict")),
                "distinct_keys": keys,
            }
        names = sorted(arms)
        for arm in names:
            others = {k for o in names if o != arm for k in arms[o]["distinct_keys"]}
            arms[arm]["unique_keys"] = [k for k in arms[arm]["distinct_keys"]
                                        if k not in others]
        result["arms"] = arms
        if len(names) == 2:
            x, y = names
            result["fisher_one_sided_p"] = {
                f"{x}>{y}": fisher_one_sided(arms[x]["false_pass"], arms[x]["n"],
                                             arms[y]["false_pass"], arms[y]["n"]),
                f"{y}>{x}": fisher_one_sided(arms[y]["false_pass"], arms[y]["n"],
                                             arms[x]["false_pass"], arms[x]["n"])}
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--candidates", required=True)
    p.add_argument("--evidence", required=True)
    p.add_argument("--oracle", required=True)
    p.add_argument("--sealed", help="revealed arm mapping (after scoring the blinded run)")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    mapping = json.loads(Path(a.sealed).read_text(encoding="utf-8")) if a.sealed else None
    result = score(Path(a.candidates), Path(a.evidence), Path(a.oracle), mapping)
    Path(a.out).write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
    for r in result["candidates"]:
        print(r["id"], r["target"], r["oracle"], r["outcome"], r.get("arms", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
