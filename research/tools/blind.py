"""Blinding for the coverage experiment (research/PREREGISTRATION.md, section 6).

`seal` pools the candidates of every arm, strips everything but the configuration (title,
author and rationale can reveal the arm), renames each candidate to an opaque id and writes
the arm mapping to a file kept outside the repository. Only the mapping's SHA-256 is
committed before any candidate is run. `verify` checks a revealed mapping against that
commitment. The mapping carries a random salt, so the commitment can't be brute-forced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sys
from pathlib import Path

import yaml

from netproof.model import parse_change


def canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def commitment(mapping: dict) -> str:
    return hashlib.sha256(canonical(mapping)).hexdigest()


def seal(arms: dict[str, Path], out: Path, salt: str | None = None) -> tuple[dict, list]:
    salt = salt or secrets.token_hex(32)
    entries: dict[str, list[dict]] = {}
    docs: dict[str, dict] = {}
    for arm in sorted(arms):
        for path in sorted(arms[arm].glob("*.yaml")):
            raw = path.read_text(encoding="utf-8")
            change = parse_change(raw)            # malformed input fails the whole seal
            devices = {d: change.devices[d] for d in sorted(change.devices)}
            bid = "c-" + hashlib.sha256((salt + json.dumps(devices, sort_keys=True))
                                        .encode()).hexdigest()[:10]
            docs[bid] = {"id": bid, "title": "", "author": "blinded", "rationale": "",
                         "devices": devices}
            entries.setdefault(bid, []).append(
                {"arm": arm, "original_id": change.id,
                 "file_sha256": hashlib.sha256(raw.encode()).hexdigest()})
    out.mkdir(parents=True, exist_ok=True)
    for bid, doc in sorted(docs.items()):
        (out / f"{bid}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False),
                                         encoding="utf-8")
    mapping = {"salt": salt, "candidates": entries}
    return mapping, sorted(docs)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("seal")
    s.add_argument("--arm", action="append", required=True, help="NAME=DIR")
    s.add_argument("--out", required=True, help="directory for blinded candidates")
    s.add_argument("--sealed", required=True, help="mapping file, kept out of the repo")
    v = sub.add_parser("verify")
    v.add_argument("--sealed", required=True)
    v.add_argument("--commitment", required=True)
    a = p.parse_args(argv)
    if a.cmd == "seal":
        arms = dict(x.split("=", 1) for x in a.arm)
        mapping, ids = seal({k: Path(d) for k, d in arms.items()}, Path(a.out))
        Path(a.sealed).parent.mkdir(parents=True, exist_ok=True)
        Path(a.sealed).write_text(json.dumps(mapping, indent=1, sort_keys=True),
                                  encoding="utf-8")
        print(f"{len(ids)} blinded candidates; commitment {commitment(mapping)}")
        return 0
    mapping = json.loads(Path(a.sealed).read_text(encoding="utf-8"))
    ok = commitment(mapping) == a.commitment
    print("commitment matches" if ok else "COMMITMENT MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
