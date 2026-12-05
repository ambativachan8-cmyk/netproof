"""Batfish evaluation probe (D22, D27): can Batfish analyse NetProof's FRR route policies?

Runs against a Batfish service on localhost (batfish/allinone, see batfish-probe.yml). For
each variant of border's config (the baseline plus one change snippet) and each input
format, it records the parse status and asks searchRoutePolicies whether the export
policy permits any route other than our aggregate 203.0.113.0/24, for ANY possible input
route, not only routes that exist in the twin. Output: one JSON file (the evidence).

This is an experiment, not part of the verification path. Nothing here decides a verdict.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

from pybatfish.client.session import Session
from pybatfish.datamodel.route import BgpRouteConstraints

ROOT = Path(__file__).resolve().parents[1]
BASE = (ROOT / "lab" / "configs" / "border" / "frr.conf").read_text()

# name -> (snippet appended to border's config, export policy to search, what the twin said)
VARIANTS = {
    "baseline": ("", "ISP-OUT", "intent-compliant baseline"),
    "02-transit-route-leak": ("route-map ISP-OUT permit 20\n", "ISP-OUT", "BLOCK"),
    "07-prepend-without-match": (
        "route-map ISP-B-OUT permit 10\n set as-path prepend 65001 65001\n", "ISP-B-OUT",
        "BLOCK"),
    "07-repaired-pr1": (
        "route-map ISP-B-OUT permit 10\n match ip address prefix-list PUBLIC\n"
        " set as-path prepend 65001 65001\n", "ISP-B-OUT", "PASS"),
    "14-deaggregate-export": (
        "ip prefix-list PUBLIC seq 20 permit 203.0.113.0/25\n", "ISP-OUT", "BLOCK"),
    # The coverage gap (D3): no 10/8 route is in border's BGP table, so the twin can't see
    # this leak and returns PASS. An exhaustive policy search should find it.
    "gap-leak-unannounced-prefix": (
        "ip prefix-list INTERNAL seq 10 permit 10.0.0.0/8 le 32\n"
        "route-map ISP-OUT permit 15\n match ip address prefix-list INTERNAL\n",
        "ISP-OUT", "PASS (not observable in the twin)"),
}


def border_config(snippet: str) -> str:
    body = BASE.replace("\nend\n", "\n") + snippet
    return body if body.endswith("\n") else body + "\n"


def cumulus_concatenated(frr: str) -> str:
    """Batfish's Cumulus format: hostname, /etc/network/interfaces, ports.conf, frr.conf."""
    interfaces = ("# This file describes the network interfaces\n"
                  "auto lo\niface lo inet loopback\n  address 10.255.0.3/32\n\n"
                  "auto eth1\niface eth1\n  address 10.0.1.1/31\n\n"
                  "auto eth2\niface eth2\n  address 10.0.2.1/31\n\n"
                  "auto eth3\niface eth3\n  address 100.64.1.0/31\n\n"
                  "auto eth4\niface eth4\n  address 100.64.2.0/31\n\n")
    ports = "# ports.conf --\n"
    return f"border\n{interfaces}{ports}{frr}"


FORMATS = {"frr-conf-as-is": lambda frr: frr, "cumulus-concatenated": cumulus_concatenated}


def frame(df) -> list[dict]:
    return json.loads(df.to_json(orient="records", default_handler=str))


def probe(bf: Session, fmt: str, variant: str) -> dict:
    snippet, policy, twin = VARIANTS[variant]
    out: dict = {"format": fmt, "variant": variant, "policy": policy, "twin_verdict": twin}
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "configs"
        cfg.mkdir()
        (cfg / "border.cfg").write_text(FORMATS[fmt](border_config(snippet)))
        bf.init_snapshot(tmp, name=f"{fmt}-{variant}", overwrite=True)
    out["file_parse_status"] = frame(bf.q.fileParseStatus().answer().frame())
    out["parse_warnings"] = frame(bf.q.parseWarning().answer().frame())[:40]
    out["init_issues"] = frame(bf.q.initIssues().answer().frame())[:40]
    out["node_format"] = frame(bf.q.nodeProperties(
        properties="Configuration_Format").answer().frame())
    # Any input route outside our aggregate that the export policy permits is a leak.
    try:
        found = bf.q.searchRoutePolicies(
            nodes="border", policies=policy, action="permit",
            inputConstraints=BgpRouteConstraints(prefix=["203.0.113.0/24:24-24"],
                                                 complementPrefix=True),
        ).answer().frame()
        out["permitted_outside_aggregate"] = frame(found)[:10]
        out["leak_found"] = len(found) > 0
    except Exception as exc:          # record the failure as a finding, don't hide it
        out["search_error"] = f"{type(exc).__name__}: {exc}"
    return out


def main(path: str) -> int:
    bf = Session(host="localhost")
    bf.set_network("netproof-probe")
    results = []
    for fmt in FORMATS:
        for variant in VARIANTS:
            try:
                results.append(probe(bf, fmt, variant))
            except Exception:
                results.append({"format": fmt, "variant": variant,
                                "error": traceback.format_exc()[-2000:]})
            r = results[-1]
            print(fmt, variant, "leak_found=", r.get("leak_found"), "twin=",
                  VARIANTS[variant][2], r.get("search_error", "") or r.get("error", "")[-200:])
    Path(path).write_text(json.dumps(results, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "batfish-probe.json"))
