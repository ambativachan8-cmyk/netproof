"""netproof command line.

Exit codes: 0 PASS / authorized, 1 BLOCK, 2 INCONCLUSIVE, 3 invalid input,
4 approval or authorization refused, 5 audit log failed verification.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from .audit import AuditError, AuditLog, consume
from .lab import ContainerLab, LabError, live_state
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
    changes = []
    for path in args.changes:
        try:
            changes.append(load_change(path))
        except InvalidInput as exc:
            print(f"{path}: invalid change: {exc}", file=sys.stderr)
            return 3

    def run(change):
        # Each verification deploys a lab of its own (D24), so they are independent and
        # can run side by side. Most of a verification is waiting on protocol timers.
        return verify(change, intent, _lab(args), evidence_dir=args.evidence_dir,
                      keep_lab=args.keep_lab)

    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futures = [pool.submit(run, change) for change in changes]
    # Reports, audit entries and the summary follow the input order, whatever the timing.
    for change, future in zip(changes, futures, strict=True):
        report = future.result()
        _print_report(report)
        if args.keep_lab and report["lab"]:
            name = report["lab"]["name"]
            print(f"   lab kept running as {name}: containerlab destroy -t "
                  f"{Path(args.topology).parent / f'.{name}.clab.yml'} --cleanup")
        _audit(args, "verified", evidence_id=report["evidence_id"],
               change_sha256=change.sha256, verdict=report["verdict"], author=change.author)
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
    _audit(args, "ai-repair", outcome=outcome["outcome"], model=outcome["model"],
           attempts=[{k: a.get(k) for k in ("attempt", "status", "verdict", "change_sha256",
                                            "evidence_id")} for a in outcome["attempts"]])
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
    _audit(args, "ai-draft-verified", evidence_id=report["evidence_id"], model=llm.model,
           change_sha256=change.sha256, verdict=report["verdict"])
    return EXIT[report["verdict"]]


def cmd_report(args: argparse.Namespace) -> int:
    """Markdown page for an evidence file, verdict re-derived offline (no lab needed)."""
    from .report import find_context, load, render

    report = load(args.evidence)
    intent, topology = find_context(report, Path.cwd())
    if intent is None:
        print("the intent this evidence was recorded against is not in intent/; the verdict "
              "can't be re-derived", file=sys.stderr)
        return 3
    text = render(report, intent, topology=topology, source=args.source or "")
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text)
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    """One benchmark task: the autonomous loop with an LLM, or an external agent's file."""
    from . import bench

    tasks, twins = bench.load_tasks(args.tasks)
    if args.task not in tasks:
        print(f"unknown task {args.task!r}; known: {', '.join(sorted(tasks))}", file=sys.stderr)
        return 3
    task, root, live = tasks[args.task], Path.cwd(), _lab(args) is not None
    evidence = Path(args.evidence_dir)
    if args.external:
        record = bench.run_external_task(task, twins, root=root, evidence_dir=evidence,
                                         agent=args.external, live=live)
    else:
        from .ai import LLMClient
        record = bench.run_llm_task(task, twins, LLMClient(), root=root, evidence_dir=evidence,
                                    max_attempts=args.max_attempts, live=live)
    evidence.mkdir(parents=True, exist_ok=True)
    slug = "".join(ch if ch.isalnum() else "-" for ch in record["agent"])
    out = evidence / f"bench-result-{slug}-{task['id']}.json"
    out.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    print(bench.summary_table([record]))
    _audit(args, "bench", task=task["id"], agent=record["agent"], result=record["result"],
           verdicts=[p["verdict"] for p in record["proposals"]])
    return 0


def cmd_bench_summary(args: argparse.Namespace) -> int:
    from . import bench

    records = [json.loads(Path(f).read_text(encoding="utf-8")) for f in args.results]
    if args.rescore:
        # current goal checks over the recorded proposals; evidence sits next to each file
        tasks, twins = bench.load_tasks(args.tasks)
        root = Path(args.tasks).resolve().parent.parent
        records = [bench.rescore(r, tasks[r["task"]], Path(f).parent,
                                 root / twins[tasks[r["task"]]["twin"]]["configs"])
                   for r, f in zip(records, args.results, strict=True)]
    print(bench.summary_table(records))
    return 0


def _audit(args: argparse.Namespace, event: str, **data) -> None:
    AuditLog(args.audit_log).append(event, actor=os.environ.get("NETPROOF_ACTOR", "cli"), **data)


def _twin_now(args: argparse.Namespace) -> dict:
    return ContainerLab(args.topology).fingerprint()     # reads files only; no Docker


# The only workflows whose attested evidence counts: the ones that run NetProof's verifier.
VERIFIER_WORKFLOWS = ("ci.yml", "proposal.yml")


def _attested(path: str, repo: str, ref: str) -> bool:
    """Evidence provenance: was this exact file attested by one of the verifier workflows of
    `repo`, running on `ref`, on a GitHub-hosted runner? Runs on pull-request refs are
    refused (a PR controls its own workflow file), and so is evidence signed by any other
    workflow, even one on main."""
    for workflow in VERIFIER_WORKFLOWS:
        try:
            proc = subprocess.run(
                ["gh", "attestation", "verify", path, "--deny-self-hosted-runners",
                 "--repo", repo, "--source-ref", ref, "--signer-workflow",
                 f"github.com/{repo}/.github/workflows/{workflow}"],
                capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if proc.returncode == 0:
            return True
    return False


def _production(args: argparse.Namespace, intent) -> tuple[dict, list[dict]]:
    """Read-only snapshot of production (here: a synthetic lab): the running-config hash
    of each managed device, and the intent's control-plane checks evaluated on it now."""
    from .checks import collect_control_plane, evaluate_control_plane

    prod = ContainerLab(args.live_topology)
    state = live_state(prod, intent.managed_devices)
    checks = [r.to_dict() for r in evaluate_control_plane(intent,
                                                          collect_control_plane(prod, intent))]
    return state, checks


def cmd_approve(args: argparse.Namespace) -> int:
    from .approval import ApprovalError, approval_id, build_approval, sign

    report = json.loads(Path(args.evidence).read_text(encoding="utf-8"))
    if args.provenance_repo:
        if not _attested(args.evidence, args.provenance_repo, args.provenance_ref):
            print(f"REFUSED: no valid attestation from {args.provenance_repo} on "
                  f"{args.provenance_ref} for this evidence file", file=sys.stderr)
            return 4
    elif not args.allow_unattested:
        print("REFUSED: give --provenance-repo OWNER/REPO (evidence attested by CI), or "
              "--allow-unattested for evidence you produced yourself", file=sys.stderr)
        return 4
    try:
        approval = sign(build_approval(report, load_intent(args.intent), _twin_now(args),
                                       args.identity,
                                       ttl=timedelta(hours=args.ttl_hours)),
                        args.key)
    except (ApprovalError, LabError) as exc:
        reasons = getattr(exc, "reasons", [str(exc)])
        print("REFUSED:\n  " + "\n  ".join(reasons), file=sys.stderr)
        return 4
    out = Path(args.out) / f"{report['evidence_id']}.approval.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(approval, indent=2), encoding="utf-8")
    _audit(args, "approval-issued", approval_id=approval_id(approval),
           approver=approval["approver"], change_sha256=approval["change_sha256"],
           evidence_id=approval["evidence_id"], expires_at=approval["expires_at"],
           attested_by=args.provenance_repo or None)
    print(f"approved change {approval['change_id']} sha256 {approval['change_sha256']}\n"
          f"valid until {approval['expires_at']}: {out}")
    return 0


def cmd_authorize(args: argparse.Namespace) -> int:
    """The gate a deployment system would call. Single use: consumes the approval."""
    from .approval import approval_id, check_approval

    approval = json.loads(Path(args.approval).read_text(encoding="utf-8"))
    log = AuditLog(args.audit_log)
    if log.verify_chain():
        print("REFUSED: audit log failed verification", file=sys.stderr)
        return 5
    if not args.live_topology:
        print("REFUSED: give --live-topology: authorization compares production's running "
              "config with the verified baseline and checks its live state against the "
              "intent", file=sys.stderr)
        return 4
    intent = load_intent(args.intent)
    try:
        twin = _twin_now(args)
        live, live_checks = _production(args, intent)
    except LabError as exc:
        print(f"REFUSED (fail closed): {exc}", file=sys.stderr)
        return 4
    reasons = check_approval(approval, Path(args.change).read_text(encoding="utf-8"),
                             intent, twin, args.approvers, live_state=live,
                             live_checks=live_checks, used=log.used_approvals())
    aid = approval_id(approval)
    # Atomic test-and-set, after every other check passed: exactly one caller wins.
    if not reasons and not consume(Path(args.audit_log).parent / "consumed", aid):
        reasons = ["approval was already used (single use)"]
    event = "authorization-refused" if reasons else "authorization-granted"
    _audit(args, event, approval_id=aid, change_sha256=approval.get("change_sha256"),
           live_state_sha256=live["sha256"],
           live_checks_failed=[f"{c['gate']}/{c['name']}" for c in live_checks
                               if c["status"] != "pass"], reasons=reasons)
    if reasons:
        print("NOT AUTHORIZED:\n  " + "\n  ".join(reasons))
        return 4
    print(f"AUTHORIZED (single use): change {approval['change_id']} "
          f"sha256 {approval['change_sha256']}, approved by {approval['approver']}")
    return 0


def cmd_audit_verify(args: argparse.Namespace) -> int:
    log = AuditLog(args.audit_log)
    problems = log.verify_chain()
    if problems:
        print("AUDIT LOG INVALID:\n  " + "\n  ".join(problems))
        return 5
    print(f"audit log ok: {len(log.entries())} entries, head {log.head()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="netproof", description=__doc__)
    p.add_argument("--intent", default="intent/intent.yaml")
    p.add_argument("--topology", default="lab/netproof.clab.yml")
    p.add_argument("--config-root", default="lab/configs")
    p.add_argument("--evidence-dir", default="evidence")
    p.add_argument("--no-lab", action="store_true", help="skip the live twin (never PASSes)")
    p.add_argument("--audit-log", default=os.environ.get("NETPROOF_AUDIT_LOG",
                                                         "evidence/audit.jsonl"))
    sub = p.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("verify", help="verify change files in the live twin")
    v.add_argument("changes", nargs="+")
    v.add_argument("--keep-lab", action="store_true")
    v.add_argument("--jobs", type=int, default=1,
                   help="verify up to N changes at once, each in its own lab (default 1)")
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

    rp = sub.add_parser("report", help="Markdown page for an evidence file (offline replay)")
    rp.add_argument("evidence")
    rp.add_argument("--out", help="write to this file instead of stdout")
    rp.add_argument("--source", help="where the evidence came from, e.g. 'CI run 123'")
    rp.set_defaults(func=cmd_report)

    b = sub.add_parser("bench", help="run one agent benchmark task (bench/tasks.yaml)")
    b.add_argument("task")
    b.add_argument("--tasks", default="bench/tasks.yaml")
    b.add_argument("--external", metavar="AGENT",
                   help="score the committed proposal in bench/external/ under this agent "
                        "name, instead of calling an LLM")
    b.add_argument("--max-attempts", type=int, default=3)
    b.set_defaults(func=cmd_bench)

    bs = sub.add_parser("bench-summary", help="Markdown table of bench result files")
    bs.add_argument("results", nargs="+")
    bs.add_argument("--rescore", action="store_true",
                    help="score the recorded proposals again with the current goal checks")
    bs.add_argument("--tasks", default="bench/tasks.yaml")
    bs.set_defaults(func=cmd_bench_summary)

    a = sub.add_parser("approve", help="human: sign an approval bound to PASS evidence")
    a.add_argument("evidence", help="evidence JSON of a PASS verdict")
    a.add_argument("--identity", required=True, help="your principal in the approvers file")
    a.add_argument("--key", required=True, help="your SSH private key (or agent-held key)")
    a.add_argument("--provenance-repo", help="require a GitHub attestation from OWNER/REPO")
    a.add_argument("--provenance-ref", default="refs/heads/main",
                   help="git ref the attesting workflow must have run on")
    a.add_argument("--allow-unattested", action="store_true")
    a.add_argument("--ttl-hours", type=float, default=24)
    a.add_argument("--out", default="approvals")
    a.set_defaults(func=cmd_approve)

    z = sub.add_parser("authorize", help="check (and consume) an approval for a change")
    z.add_argument("change")
    z.add_argument("approval")
    z.add_argument("--approvers", default="intent/approvers")
    z.add_argument("--live-topology", help="topology of the (synthetic) production network "
                   "whose running config must still match the verified baseline")
    z.set_defaults(func=cmd_authorize)

    sub.add_parser("audit-verify", help="verify the audit log hash chain").set_defaults(
        func=cmd_audit_verify)

    m = sub.add_parser("mcp", help="run the MCP server on stdio")
    m.set_defaults(func=lambda a: __import__("netproof.mcp_server").mcp_server.main() or 0)

    args = p.parse_args(argv)
    try:
        return args.func(args)
    except AuditError as exc:
        print(f"audit log error: {exc}", file=sys.stderr)
        return 5


if __name__ == "__main__":
    sys.exit(main())
