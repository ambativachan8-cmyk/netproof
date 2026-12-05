"""Compare an oracle calibration run with the hand-reasoned labels
(research/calibration/expected.yaml). Exit 0 only if every label and verdict matches."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml
from score import load_verdicts


def compare(expected: dict, verdicts: dict[str, str], oracle_dir: Path) -> list[dict]:
    rows = []
    for cid, want in expected.items():
        f = oracle_dir / f"{cid}.oracle.json"
        got = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        rows.append({"id": cid, "target_expected": want["target"],
                     "target": verdicts.get(cid, "missing"),
                     "oracle_expected": want["oracle"], "oracle": got.get("label", "not-run"),
                     "components": {k: v for k, v in got.get("components", {}).items() if v}})
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--expected", default="research/calibration/expected.yaml")
    p.add_argument("--evidence", required=True)
    p.add_argument("--oracle", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    expected = yaml.safe_load(Path(a.expected).read_text(encoding="utf-8"))
    rows = compare(expected, load_verdicts(Path(a.evidence)), Path(a.oracle))
    ok = all(r["target"] == r["target_expected"] and r["oracle"] == r["oracle_expected"]
             for r in rows)
    Path(a.out).write_text(json.dumps({"pass": ok, "rows": rows}, indent=1), encoding="utf-8")
    for r in rows:
        print(f"{r['id']:34} target {r['target']:12} (exp {r['target_expected']:12}) "
              f"oracle {r['oracle']:7} (exp {r['oracle_expected']})")
    print("CALIBRATION", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
