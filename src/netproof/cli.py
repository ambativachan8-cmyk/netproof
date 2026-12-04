"""netproof command line. Exit codes: 0 PASS, 1 BLOCK, 2 INCONCLUSIVE, 3 invalid input."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .lab import ContainerLab
from .model import BLOCK, INCONCLUSIVE, PASS, InvalidInput, load_change, load_intent
from .policy import check_policy
from .verify import verify

EXIT = {PASS: 0, BLOCK: 1, INCONCLUSIVE: 2}


def _lab(args: argparse.Namespace) -> ContainerLab | None:
    if args.no_lab or os.environ.get("NETPROOF_LAB", "containerlab") != "containerlab":
        return None
    return ContainerLab(args.topology)


def _print_report(report: dict) -> None:
    print(f"\n== {report['change']['id']}  [{report['verdict']}]  ({report['duration_s']}s)")
    print(f"   {report['summary']}")
    for r in report["results"]:
        mark = {"pass": "ok  ", "fail": "FAIL", "error": "ERR "}[r["status"]]
        line = f"   {mark} {r['gate']:<13} {r['name']}"
        if r["status"] != "pass" and r.get("detail"):
            line += f"  -- {r['detail'][:160]}"
        print(line)
    print(f"   evidence: {report['evidence_id']}.json")


def cmd_verify(args: argparse.Namespace) -> int:
    intent = load_intent(args.intent)
    worst = 0
    rows = []
    for path in args.changes:
        try:
            change = load_change(path)
        except InvalidInput as exc:
            print(f"{path}: invalid change: {exc}", file=sys.stderr)
            return 3
        report = verify(change, intent, _lab(args), evidence_dir=args.evidence_dir,
                        keep_lab=args.keep_lab)
        _print_report(report)
        rows.append((change.id, report["verdict"], report["summary"]))
        worst = max(worst, EXIT[report["verdict"]])
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path and args.step_summary:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("| change | verdict | summary |\n|---|---|---|\n")
            fh.writelines(f"| {c} | **{v}** | {s} |\n" for c, v, s in rows)
    return worst


def cmd_policy(args: argparse.Namespace) -> int:
    intent = load_intent(args.intent)
    worst = 0
    for path in args.changes:
        change = load_change(path)
        results = check_policy(change, intent)
        bad = [r for r in results if r.status != "pass"]
        print(f"{change.id}: {'policy ok' if not bad else 'REJECTED'}")
        for r in bad:
            print(f"   {r.name}: {r.detail} {r.observed}")
        worst = max(worst, 1 if bad else 0)
    return worst


def cmd_repair(args: argparse.Namespace) -> int:
    from .ai import LLMClient
    from .repair import repair_loop

    outcome = repair_loop(load_change(args.change), load_intent(args.intent), _lab(args),
                          LLMClient(), config_root=args.config_root,
                          evidence_dir=args.evidence_dir, max_attempts=args.max_attempts)
    text = json.dumps(outcome, indent=2, default=str)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    return 0 if outcome["outcome"] in ("verified-fix", "original-passed") else 1


def cmd_propose(args: argparse.Namespace) -> int:
    from .ai import LLMClient, draft_change

    intent = load_intent(args.intent)
    llm = LLMClient()
    change, raw = draft_change(llm, args.request, intent, args.config_root)
    print(f"AI draft ({llm.model}), sha256 {change.sha256}:")
    print(json.dumps(change.devices, indent=1))
    report = verify(change, intent, _lab(args), evidence_dir=args.evidence_dir)
    _print_report(report)
    return EXIT[report["verdict"]]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="netproof", description=__doc__)
    p.add_argument("--intent", default="intent/intent.yaml")
    p.add_argument("--topology", default="lab/netproof.clab.yml")
    p.add_argument("--config-root", default="lab/configs")
    p.add_argument("--evidence-dir", default="evidence")
    p.add_argument("--no-lab", action="store_true", help="skip the live twin (never PASSes)")
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", help="verify change files in the live twin")
    v.add_argument("changes", nargs="+")
    v.add_argument("--keep-lab", action="store_true")
    v.add_argument("--step-summary", action="store_true", help="append table to GitHub summary")
    v.set_defaults(func=cmd_verify)

    pol = sub.add_parser("policy", help="policy gate only (no lab)")
    pol.add_argument("changes", nargs="+")
    pol.set_defaults(func=cmd_policy)

    r = sub.add_parser("repair", help="verify, then let an LLM propose verified repairs")
    r.add_argument("change")
    r.add_argument("--max-attempts", type=int, default=3)
    r.add_argument("--out")
    r.set_defaults(func=cmd_repair)

    d = sub.add_parser("propose", help="LLM drafts a change from a request, then verify it")
    d.add_argument("request")
    d.set_defaults(func=cmd_propose)

    m = sub.add_parser("mcp", help="run the MCP server on stdio")
    m.set_defaults(func=lambda a: __import__("netproof.mcp_server").mcp_server.main() or 0)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
