"""Mutation arm of the coverage experiment (research/PREREGISTRATION.md, section 4.2).

Mechanical mutation of the existing hand-written edge scenarios, the cheap baseline the AI
arm must beat. Every operator is a one-step edit; nothing here reasons about the network.
Mutants that fail NetProof's offline policy gate are dropped (both arms may pre-filter with
it), duplicates are removed, and N are drawn with a fixed seed. Same inputs, same output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from pathlib import Path

import yaml

from netproof.model import Change, InvalidInput, load_intent, parse_change
from netproof.policy import check_policy

SEED = 20261205        # default for tests; the experiment uses --seed-file (section 4.2)
N = 30
VALUES = (lambda v: v // 2, lambda v: v * 2, lambda v: v * 10, lambda v: v + 1,
          lambda v: 0, lambda v: 1)
_INT = re.compile(r"^\d+$")


def _num_mutants(text: str) -> list[tuple[str, str]]:
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        toks = line.split(" ")
        for j, tok in enumerate(toks):
            if not _INT.match(tok):
                continue
            if "bgp" in toks[:j] and "router" in toks[:j]:
                continue                      # the AS number of `router bgp N`
            for f in VALUES:
                new = str(f(int(tok)))
                if new == tok:
                    continue
                t2 = toks.copy()
                t2[j] = new
                l2 = lines.copy()
                l2[i] = " ".join(t2)
                out.append((f"num L{i + 1} {tok}->{new}", "\n".join(l2) + "\n"))
    return out


def _line_mutants(text: str) -> list[tuple[str, str]]:
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        rest = lines[:i] + lines[i + 1:]
        if any(r.strip() for r in rest):
            out.append((f"delete L{i + 1}", "\n".join(rest) + "\n"))
        indent = line[: len(line) - len(line.lstrip())]
        body = line.strip()
        if body.startswith("no "):
            neg = indent + body[3:]
        elif indent or not body.startswith(("interface", "router", "route-map")):
            neg = indent + "no " + body
        else:
            continue
        out.append((f"negate L{i + 1}", "\n".join(lines[:i] + [neg] + lines[i + 1:]) + "\n"))
    return out


def _swap(text: str, a: str, b: str) -> str:
    return text.replace(a, "\0").replace(b, a).replace("\0", b)


def mutants(seeds: list[Change]) -> list[tuple[str, dict[str, str]]]:
    out: list[tuple[str, dict[str, str]]] = []
    for s in seeds:
        for dev, cfg in s.devices.items():
            for desc, new in _num_mutants(cfg) + _line_mutants(cfg):
                out.append((f"{s.id}: {dev} {desc}", {**s.devices, dev: new}))
        if len(s.devices) > 1:
            for dev in s.devices:
                out.append((f"{s.id}: only {dev}", {dev: s.devices[dev]}))
        for a, b, name in (("100.64.1.1", "100.64.2.1", "swap peers"),
                           ("eth1", "eth2", "swap eth1/eth2")):
            swapped = {d: _swap(c, a, b) for d, c in s.devices.items()}
            if swapped != s.devices:
                out.append((f"{s.id}: {name}", swapped))
        for t in seeds:
            if t.id == s.id:
                continue
            for dev in sorted(set(s.devices) & set(t.devices)):
                out.append((f"{s.id} + {t.id}: {dev}",
                            {**s.devices, dev: s.devices[dev] + t.devices[dev]}))
    return out


def generate(seed_paths: list[str], intent_path: str, n: int = N,
             seed: int = SEED) -> tuple[list[dict], int]:
    intent = load_intent(intent_path)
    seeds = [parse_change(Path(p).read_text(encoding="utf-8")) for p in sorted(seed_paths)]
    seen = {json.dumps(s.devices, sort_keys=True) for s in seeds}
    pool: dict[str, dict] = {}
    for desc, devices in mutants(seeds):
        key = json.dumps(devices, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        cid = "mut-" + hashlib.sha256(key.encode()).hexdigest()[:10]
        doc = {"id": cid, "title": desc, "author": "mutation-arm", "rationale": desc,
               "devices": devices}
        try:
            change = parse_change(doc)
        except InvalidInput:
            continue
        if all(r.status == "pass" for r in check_policy(change, intent)):
            pool[cid] = doc
    rng = random.Random(seed)  # noqa: S311 (reproducible sampling, not security)
    ids = sorted(pool)
    return [pool[i] for i in rng.sample(ids, min(n, len(ids)))], len(ids)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("seeds", nargs="+")
    p.add_argument("--intent", default="intent/intent.yaml")
    p.add_argument("--out", required=True)
    p.add_argument("-n", type=int, default=N)
    p.add_argument("--seed-file", help="file holding the sampling seed (secret until "
                   "the arm mapping is revealed; its SHA-256 is pre-registered)")
    a = p.parse_args(argv)
    seed = int(Path(a.seed_file).read_text().strip()) if a.seed_file else SEED
    chosen, pool_size = generate(a.seeds, a.intent, a.n, seed)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for doc in chosen:
        (out / f"{doc['id']}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False),
                                               encoding="utf-8")
    print(f"pool {pool_size} valid mutants, wrote {len(chosen)} to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
