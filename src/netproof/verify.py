"""Verification pipeline: policy -> twin baseline -> FRR syntax -> apply -> observe -> verdict.

Every stage fails closed. The verdict is computed only from CheckResults produced here;
nothing written by a model (or a person) in the change document can influence it.
"""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import __version__
from .checks import (
    MAX_DETECTION_WINDOW,
    baseline_healthy,
    collect_pings,
    detection_window,
    evaluate_control_plane,
    evaluate_pings,
    wait_for_convergence,
)
from .lab import ApplyRefused, ContainerLab, LabError, live_state
from .model import INCONCLUSIVE, PASS, Change, CheckResult, Intent, decide
from .policy import check_policy

EVIDENCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$")


def _error(gate: str, name: str, detail: str) -> CheckResult:
    return CheckResult(gate=gate, name=name, status="error", detail=detail)


def verify(change: Change, intent: Intent, lab: ContainerLab | None, *,
           evidence_dir: str | Path | None = "evidence", keep_lab: bool = False) -> dict[str, Any]:
    started = datetime.now(UTC)
    t0 = time.monotonic()
    results: list[CheckResult] = check_policy(change, intent)
    baseline: list[CheckResult] = []
    observation: dict[str, Any] = {}
    twin: dict[str, Any] | None = None
    stages: list[str] = ["policy"]

    if any(r.status != "pass" for r in results):
        pass  # rejected before the lab is touched
    elif lab is None:
        results.append(_error("lab", "live-twin-available",
                              "no live twin configured (set NETPROOF_LAB=containerlab); "
                              "a change cannot PASS on policy checks alone"))
    else:
        try:
            twin = lab.fingerprint()
            _run_in_lab(change, intent, lab, results, baseline, observation, stages)
            # Stale-state guard: the twin definition must be the same at the end as at the
            # start, otherwise the evidence can't be tied to one baseline.
            if lab.fingerprint()["sha256"] != twin["sha256"]:
                results.append(_error("lab", "twin-unchanged-during-run",
                                      "twin definition files changed during verification"))
        except LabError as exc:
            results.append(_error("lab", "lab-execution", str(exc)))
        finally:
            if not keep_lab:
                try:
                    lab.destroy()
                except LabError as exc:
                    results.append(_error("lab", "lab-teardown", str(exc)))

    verdict = decide(results)
    report = {
        "netproof_version": __version__,
        "verdict": verdict,
        "summary": _summary(verdict, results),
        "change": change.to_dict(),
        "intent_sha256": intent.sha256,
        "stages_completed": stages,
        "results": [r.to_dict() for r in results],
        "baseline_results": [r.to_dict() for r in baseline],
        "observation": observation,
        "lab": {"topology": str(lab.topology.name), "name": lab.name,
                "images": lab.images()} if lab else None,
        "twin": twin,
        "baseline_state": observation.pop("baseline_state", None),
        "observation_window_s": observation.pop("window_s", None),
        "observation_timers": observation.pop("timers", None),
        "started_at": started.isoformat(timespec="seconds"),
        "duration_s": round(time.monotonic() - t0, 1),
        "authority": "verdict computed by deterministic checks only; human approval required "
                     "before any production use",
    }
    report["evidence_id"] = f"{change.id}-{change.sha256[:12]}-{started:%Y%m%dT%H%M%SZ}"
    if evidence_dir is not None:
        out = Path(evidence_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{report['evidence_id']}.json").write_text(
            json.dumps(report, indent=2, default=str), encoding="utf-8")
    return report


def _run_in_lab(change: Change, intent: Intent, lab: ContainerLab, results: list[CheckResult],
                baseline: list[CheckResult], observation: dict[str, Any],
                stages: list[str]) -> None:
    lab.deploy()
    obs = wait_for_convergence(lab, intent, until=lambda o: baseline_healthy(intent, o),
                               timeout=180)
    if obs is None:
        results.append(_error("lab", "baseline-healthy",
                              "twin did not reach a converged, intent-compliant baseline"))
        return
    baseline.extend(evaluate_control_plane(intent, obs))
    baseline.extend(evaluate_pings(intent, collect_pings(lab, intent)))
    observation["baseline"] = obs
    stages.append("baseline")
    if any(r.status != "pass" for r in baseline):
        results.append(_error("lab", "baseline-healthy",
                              "baseline violates intent before the change, so results "
                              "could not be attributed to it"))
        return
    # What the verdict is conditional on: the running config the change was tested against.
    # Authorization later requires production to still match it (drift / replay guard).
    observation["baseline_state"] = live_state(lab, intent.managed_devices)

    syntax_ok = True
    for device, config in change.devices.items():
        ok, out = lab.frr_dryrun(device, config)
        results.append(CheckResult("syntax", f"frr-parser-{device}", "pass" if ok else "fail",
                                   detail="" if ok else out[-800:]))
        syntax_ok &= ok
    stages.append("syntax")
    if not syntax_ok:
        return

    applied: list[str] = []
    for device, config in change.devices.items():
        try:
            lab.frr_apply(device, config)
        except ApplyRefused as exc:
            results.append(_apply_refused(lab, change, observation["baseline_state"],
                                          applied, exc))
            return
        applied.append(device)
        # Re-run BGP policy now instead of waiting on timers (ops practice after a policy
        # edit). Harmless no-op on routers without BGP, so the result is not checked.
        lab.exec(device, ["vtysh", "-c", "clear bgp * soft"])
    stages.append("apply")

    # Observe for longer than the slowest failure detector and the longest convergence
    # delay, or timer-driven failures are missed (v0.2.0 observed ~20 s, less than FRR's
    # 40 s OSPF dead interval; v0.3 before D23 ignored SPF delay and MRAI).
    window, timers = detection_window(lab, intent)
    observation["window_s"] = window
    observation["timers"] = timers
    if window > MAX_DETECTION_WINDOW:
        results.append(_error("lab", "failure-detection-window",
                              f"failure-detection or convergence-delay timers are now "
                              f"{window:.0f} s, longer than the twin observes "
                              f"({MAX_DETECTION_WINDOW:.0f} s), so failures could stay hidden",
                              ))
        return
    obs = wait_for_convergence(lab, intent, min_settle=window + 5)
    if obs is None:
        results.append(_error("lab", "post-change-convergence",
                              "control plane did not stabilise after the change"))
        return
    observation["after"] = obs
    results.extend(evaluate_control_plane(intent, obs))
    pings = collect_pings(lab, intent)
    observation["after"]["pings"] = pings
    results.extend(evaluate_pings(intent, pings))
    stages.append("observe")


def _apply_refused(lab: ContainerLab, change: Change, baseline_state: dict[str, Any],
                   applied: list[str], exc: ApplyRefused) -> CheckResult:
    """D32: the router refused the change at commit. That is the device's answer about this
    change, not a lab failure, so it fails a check (BLOCK). The detail says how much of the
    change is in place, because on production the same change would stay partly applied.
    The twin is not observed further: its state is no longer the change under test."""
    not_attempted = [d for d in change.devices if d not in applied and d != exc.node]
    try:
        now = live_state(lab, list(change.devices))["devices"]
        before = baseline_state["devices"]
        changed = [d for d in change.devices if now.get(d) != before.get(d)]
        in_place = ("running config changed on: " + (", ".join(changed) or "none")
                    + (" (partly applied)" if exc.node in changed else ""))
    except LabError as err:
        in_place = f"running config could not be read afterwards ({err})"
    detail = (f"FRR's dry-run accepted the change but {exc.node} refused it at commit. "
              f"Applied before the refusal: {', '.join(applied) or 'none'}; not attempted: "
              f"{', '.join(not_attempted) or 'none'}; {in_place}. FRR said: {exc.output[-800:]}")
    return CheckResult("apply", f"frr-apply-{exc.node}", "fail", detail=detail)


def _summary(verdict: str, results: list[CheckResult]) -> str:
    failed = [f"{r.gate}/{r.name}" for r in results if r.status == "fail"]
    errored = [f"{r.gate}/{r.name}" for r in results if r.status == "error"]
    if verdict == PASS:
        return f"all {len(results)} checks passed"
    if verdict == INCONCLUSIVE:
        return "could not verify: " + ", ".join(errored or ["no evidence"])
    return "blocked by: " + ", ".join(failed)


def load_evidence(evidence_dir: str | Path, evidence_id: str) -> dict[str, Any]:
    if not EVIDENCE_ID_RE.match(evidence_id):
        raise ValueError("invalid evidence id")
    path = Path(evidence_dir) / f"{evidence_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))
