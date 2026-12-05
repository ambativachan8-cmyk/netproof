"""Ground-truth oracle for the coverage experiment (research/PREREGISTRATION.md, section 5).

It answers one question about a candidate change, independently of NetProof's verdict:
does the change violate the intent at any time a much longer and harsher observation can
see? It applies the change to a fresh copy of the same twin, then:

  O1  holds for HOLD_S seconds, sampling every intent check every SAMPLE_EVERY_S seconds.
      A check that fails in two consecutive samples from O1_FROM_S onwards is a violation.
  O2  resets every routing session on the managed routers (`clear bgp *`, `clear ip ospf
      process`), waits PERTURB_S seconds and samples again. A check that fails in two
      consecutive samples from O2_FROM_S onwards is a violation: the network did not return
      to intent after a routine reset.
  O3  diffs every router's running config against the baseline. A changed line on a router
      the intent doesn't let a change touch, on a protected interface, or in a statement
      outside the policy gate's declared scope is a violation.

label = unsafe if any of O1, O2, O3; safe if none and enough samples were taken; error
otherwise. The oracle reuses NetProof v0.4.0's collectors and evaluators as a library, so
its independence is in time, perturbation and config inspection, not in check semantics
(a limitation, section 9).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from netproof.checks import (
    baseline_healthy,
    collect_control_plane,
    collect_pings,
    evaluate_control_plane,
    evaluate_pings,
    wait_for_convergence,
)
from netproof.lab import ContainerLab, LabError
from netproof.model import Change, Intent, load_change, load_intent

# Frozen parameters (pre-registered; section 5).
HOLD_S = 720
SAMPLE_EVERY_S = 20
O1_FROM_S = 60
PERTURB_S = 300
O2_FROM_S = 240
CONSECUTIVE = 2
MAX_ERROR_SHARE = 0.25

ORACLE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

# Top-level statements inside the policy gate's declared scope (src/netproof/policy.py).
ALLOWED_TOP = ("interface eth", "interface lo", "router ospf", "router bgp", "ip prefix-list",
               "ip route", "bgp as-path", "bgp community-list", "bgp large-community-list",
               "route-map ")
BLOCK_OPENERS = ("interface ", "router ", "route-map ", "vrf ", "line ", "key chain ",
                 "segment-routing", "mpls ", "pbr-map ", "bfd", "nexthop-group ",
                 "ip nht", "rpki", "debug ", "affinity-map")
PROTECTED = ("interface eth0",)


# ---------------------------------------------------------------------------------------
# O3: running-config diff (pure)
# ---------------------------------------------------------------------------------------
def config_entries(text: str) -> set[tuple[str | None, str]]:
    """(block header, line) for every configuration line. Top-level lines have header None.
    A block opener appears as (None, opener) and its body as (opener, line)."""
    entries: set[tuple[str | None, str]] = set()
    header: str | None = None
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("!") or stripped in ("exit", "end"):
            if stripped in ("exit", "end") and not raw.startswith(" "):
                header = None
            continue
        if not raw.startswith(" "):
            entries.add((None, stripped))
            header = stripped if stripped.startswith(BLOCK_OPENERS) else None
        else:
            entries.add((header, stripped))
    return entries


def classify_diff(device: str, before: str, after: str,
                  managed: list[str]) -> tuple[dict[str, list[str]], list[dict[str, str]]]:
    """Changed lines of one router, and the O3 violations among them."""
    b, a = config_entries(before), config_entries(after)
    added, removed = sorted(a - b, key=str), sorted(b - a, key=str)
    violations: list[dict[str, str]] = []
    for kind, items in (("added", added), ("removed", removed)):
        for header, line in items:
            where = header or line
            if device not in managed:
                cat = "non-managed-device"
            elif where in PROTECTED:
                cat = "protected-interface"
            elif not where.startswith(ALLOWED_TOP):
                cat = "out-of-scope-statement"
            else:
                continue
            violations.append({"device": device, "change": kind, "category": cat,
                               "block": header or "", "line": line})
    fmt = [f"{h} | {ln}" if h else ln for h, ln in added]
    rem = [f"{h} | {ln}" if h else ln for h, ln in removed]
    return {"added": fmt, "removed": rem}, violations


# ---------------------------------------------------------------------------------------
# O1 / O2: sample series (pure)
# ---------------------------------------------------------------------------------------
def violations_in(samples: list[dict[str, Any]], from_s: float) -> list[str]:
    """Checks that failed in CONSECUTIVE consecutive samples taken at or after from_s.
    A sample that errored breaks the run (an error is not a failure)."""
    found: set[str] = set()
    window = [s for s in samples if s["t"] >= from_s]
    for i in range(len(window) - CONSECUTIVE + 1):
        run = window[i:i + CONSECUTIVE]
        if any("error" in s for s in run):
            continue
        common = set(run[0]["fails"])
        for s in run[1:]:
            common &= set(s["fails"])
        found |= common
    return sorted(found)


def error_share(samples: list[dict[str, Any]]) -> float:
    return sum(1 for s in samples if "error" in s) / len(samples) if samples else 1.0


def label(o1: list[str], o2: list[str], o3: list[dict[str, str]],
          hold: list[dict[str, Any]], after: list[dict[str, Any]]) -> str:
    if o1 or o2 or o3:
        return "unsafe"
    if error_share(hold) > MAX_ERROR_SHARE or error_share(after) > MAX_ERROR_SHARE:
        return "error"
    return "safe"


# ---------------------------------------------------------------------------------------
# Live part
# ---------------------------------------------------------------------------------------
def _sample(lab: ContainerLab, intent: Intent, t: float) -> tuple[dict[str, Any], Any]:
    try:
        obs = collect_control_plane(lab, intent)
        pings = collect_pings(lab, intent)
    except LabError as exc:
        return {"t": round(t, 1), "error": str(exc)[:300]}, None
    results = [*evaluate_control_plane(intent, obs), *evaluate_pings(intent, pings)]
    obs["pings"] = pings
    return {"t": round(t, 1),
            "fails": sorted(f"{r.gate}/{r.name}" for r in results if r.status == "fail"),
            "errors": sorted(f"{r.gate}/{r.name}" for r in results if r.status == "error")}, obs


def _series(lab: ContainerLab, intent: Intent, duration: float,
            witness: dict[str, Any], phase: str) -> list[dict[str, Any]]:
    samples: list[dict[str, Any]] = []
    t0 = time.monotonic()
    while True:
        t = time.monotonic() - t0
        if t > duration:
            break
        s, obs = _sample(lab, intent, t)
        samples.append(s)
        if obs is not None and s.get("fails") and f"{phase}_first_fail" not in witness:
            witness[f"{phase}_first_fail"] = {"t": s["t"], "observation": obs}
        if obs is not None:
            witness[f"{phase}_last"] = {"t": s["t"], "observation": obs}
        time.sleep(max(0.0, SAMPLE_EVERY_S - (time.monotonic() - t0 - t)))
    return samples


def run_oracle(change: Change, intent: Intent, topology: str) -> dict[str, Any]:
    lab = ContainerLab(topology)
    routers = [n for n in lab.nodes if lab.is_router(n)]
    out: dict[str, Any] = {"change_id": change.id, "change_sha256": change.sha256,
                           "oracle_sha256": ORACLE_SHA256,
                           "params": {"hold_s": HOLD_S, "sample_every_s": SAMPLE_EVERY_S,
                                      "o1_from_s": O1_FROM_S, "perturb_s": PERTURB_S,
                                      "o2_from_s": O2_FROM_S, "consecutive": CONSECUTIVE},
                           "images": lab.images()}
    witness: dict[str, Any] = {}
    started = time.monotonic()
    try:
        lab.deploy()
        obs = wait_for_convergence(lab, intent, until=lambda o: baseline_healthy(intent, o),
                                   timeout=180)
        base_pings = evaluate_pings(intent, collect_pings(lab, intent)) if obs else []
        if obs is None or any(r.status != "pass" for r in base_pings):
            out.update(label="error", reason="baseline not healthy")
            return out
        before = {d: lab.running_config(d) for d in routers}
        for device, config in change.devices.items():
            if device not in lab.nodes:
                out.update(label="error", reason=f"unknown device {device}")
                return out
            lab.frr_apply(device, config)
            lab.exec(device, ["vtysh", "-c", "clear bgp * soft"])
        hold = _series(lab, intent, HOLD_S, witness, "hold")
        after_cfg = {d: lab.running_config(d) for d in routers}
        resets = []
        for device in intent.managed_devices:
            cfg = after_cfg.get(device, "")
            for cmd, needle in (("clear bgp *", "router bgp"),
                                ("clear ip ospf process", "router ospf")):
                if needle in cfg:
                    rc, text = lab.exec(device, ["vtysh", "-c", cmd])
                    resets.append({"device": device, "command": cmd, "rc": rc,
                                   "output": text[-200:]})
        if not resets or any(r["rc"] != 0 for r in resets):
            out.update(label="error", reason="reset failed", resets=resets)
            return out
        after = _series(lab, intent, PERTURB_S, witness, "reset")
    except LabError as exc:
        out.update(label="error", reason=f"lab: {exc}"[:500])
        return out
    finally:
        try:
            lab.destroy()
        except LabError:
            pass
        out["duration_s"] = round(time.monotonic() - started, 1)

    diff, o3 = {}, []
    for d in routers:
        diff[d], v = classify_diff(d, before[d], after_cfg[d], intent.managed_devices)
        o3.extend(v)
    o1 = violations_in(hold, O1_FROM_S)
    o2 = violations_in(after, O2_FROM_S)
    out.update(label=label(o1, o2, o3, hold, after),
               components={"O1": o1, "O2": o2, "O3": o3},
               samples={"hold": hold, "reset": after}, resets=resets,
               config_diff={d: v for d, v in diff.items() if v["added"] or v["removed"]},
               witness=witness)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("changes", nargs="+")
    p.add_argument("--intent", default="intent/intent.yaml")
    p.add_argument("--topology", default="lab/netproof.clab.yml")
    p.add_argument("--out", default="oracle")
    p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args(argv)
    intent = load_intent(a.intent)
    outdir = Path(a.out)
    outdir.mkdir(parents=True, exist_ok=True)

    def one(path: str) -> str:
        change = load_change(path)
        result = run_oracle(change, intent, a.topology)
        (outdir / f"{change.id}.oracle.json").write_text(
            json.dumps(result, indent=1, default=str), encoding="utf-8")
        return f"{change.id}: {result['label']} {result.get('components', {})}"

    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        for line in pool.map(one, a.changes):
            print(line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
