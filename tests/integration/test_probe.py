"""PROBE ONLY (branch probe/v0.3-delay-timers-concurrency, never merged).

Records how the unchanged v0.3 verifier behaves when
1. two verifications run at the same time on one host (CLI + MCP server, or two agents);
2. and which FRR 10.7.1 JSON keys expose convergence-delay timers (SPF throttle, LSA
   min-arrival, MRAI, coalesce time), before and after setting them.
No assertions on verdicts: the outcome is the evidence.
"""

import json
import os
import re
import threading
import time
from pathlib import Path

import pytest

from netproof.lab import ContainerLab, LabError
from netproof.model import load_change, load_intent
from netproof.verify import verify

pytestmark = pytest.mark.lab
ROOT = Path(__file__).resolve().parents[2]
TWIN = ROOT / "lab" / "netproof.clab.yml"
EVIDENCE = Path(os.environ.get("NETPROOF_EVIDENCE_DIR", ROOT / "evidence"))


def test_probe_concurrent_verifications(tmp_path):
    intent = load_intent(ROOT / "intent" / "intent.yaml")
    unsafe = load_change(ROOT / "changes" / "03-ospf-cost-path-shift.yaml")   # BLOCK
    good = load_change(ROOT / "changes" / "01-inbound-bogon-filter.yaml")     # PASS
    lab_a = ContainerLab(TWIN)
    applied = threading.Event()
    real_apply = lab_a.frr_apply

    def apply_and_signal(device, config):
        out = real_apply(device, config)
        applied.set()
        return out

    lab_a.frr_apply = apply_and_signal
    out: dict = {}

    def run_a():
        out["a"] = verify(unsafe, intent, lab_a, evidence_dir=tmp_path / "a")

    def run_b():
        applied.wait(timeout=900)
        time.sleep(10)          # a second verification starts while A is observing
        out["b"] = verify(good, intent, ContainerLab(TWIN), evidence_dir=tmp_path / "b")

    threads = [threading.Thread(target=run_a), threading.Thread(target=run_b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    record = {
        "what": "two verifications at once on one host; A = 03 (hand-reasoned BLOCK), "
                "B = 01 (hand-reasoned PASS), B starts 10 s after A applied its change",
        "A": {k: out["a"][k] for k in ("verdict", "summary", "evidence_id")},
        "B": {k: out["b"][k] for k in ("verdict", "summary", "evidence_id")},
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "probe-concurrency.json").write_text(json.dumps(record, indent=2))
    print(json.dumps(record, indent=2))


_KEY = re.compile(r"(?i)(timer|delay|hold|interval|throttle|spf|arrival|adv|coalesce|msec|secs)")


def _flatten(obj, prefix=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _flatten(v, f"{prefix}.{k}" if prefix else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _flatten(v, f"{prefix}[{i}]")
    else:
        yield prefix, obj


def _dump(lab, node, commands):
    found = {}
    for cmd in commands:
        rc, text = lab.exec(node, ["vtysh", "-c", f"{cmd} json"])
        try:
            data = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError:
            found[cmd] = {"rc": rc, "raw": text[:300]}
            continue
        found[cmd] = {"rc": rc, "keys": {k: v for k, v in _flatten(data)
                                         if _KEY.search(k.rsplit(".", 1)[-1])}}
    return found


def test_probe_timer_json_keys():
    lab = ContainerLab(TWIN)
    lab.deploy()
    commands = ["show ip ospf", "show ip ospf interface", "show bgp neighbors",
                "show bgp ipv4 unicast summary"]
    try:
        deadline = time.monotonic() + 120
        while True:
            try:
                lab.running_config("border")
                break
            except LabError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(3)
        time.sleep(15)
        routers = [n for n in lab.nodes if lab.is_router(n)]
        before = {n: _dump(lab, n, commands) for n in routers}
        applied = {}
        for node, snippet in [
                ("r1", "router ospf\n timers throttle spf 90000 91000 92000\n"),
                ("r1", "router ospf\n timers throttle lsa all 4000\n"),
                ("border", "router bgp 65001\n"
                           " neighbor 100.64.1.1 advertisement-interval 600\n"),
                ("border", "router bgp 65001\n bgp coalesce-time 300000\n")]:
            try:
                lab.frr_apply(node, snippet)
                applied[f"{node}: {snippet!r}"] = "ok"
            except LabError as exc:
                applied[f"{node}: {snippet!r}"] = str(exc)[-300:]
        time.sleep(5)
        after = {n: _dump(lab, n, commands) for n in ("r1", "border")}
    finally:
        lab.destroy()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "probe-timer-keys.json").write_text(json.dumps(
        {"applied": applied, "before": before, "after_setting_timers": after}, indent=2,
        default=str))
    print(json.dumps({"after_setting_timers": after}, indent=1, default=str)[:20000])
