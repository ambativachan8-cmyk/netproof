"""Two verifications at once on one host must each judge their own change.

Before run-unique lab names, a second verification redeployed the first one's lab while it
was observing. The first one then judged a clean lab and returned PASS for change 03, which
blocks when verified alone (docs/evidence/probe-v0.3-delay-timers-concurrency/).

Same timing as that probe: B starts 10 s after A applied its change.
"""

import json
import os
import threading
import time
from pathlib import Path

import pytest

from netproof.lab import ContainerLab
from netproof.model import load_change, load_intent
from netproof.verify import verify

pytestmark = pytest.mark.lab
ROOT = Path(__file__).resolve().parents[2]
TWIN = ROOT / "lab" / "netproof.clab.yml"
EVIDENCE = Path(os.environ.get("NETPROOF_EVIDENCE_DIR", ROOT / "evidence"))


def test_concurrent_verifications_do_not_share_a_lab(tmp_path):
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
        assert applied.wait(timeout=900)
        time.sleep(10)
        out["b"] = verify(good, intent, ContainerLab(TWIN), evidence_dir=tmp_path / "b")

    threads = [threading.Thread(target=run_a), threading.Thread(target=run_b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    record = {
        "what": "two verifications at once on one host; A = 03 (hand-reasoned BLOCK), "
                "B = 01 (hand-reasoned PASS), B starts 10 s after A applied its change",
        **{k: {f: out[k.lower()][f] for f in ("verdict", "summary", "evidence_id")}
           | {"lab": out[k.lower()]["lab"]["name"]} for k in ("A", "B")},
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "assurance-concurrency.json").write_text(json.dumps(record, indent=2))
    assert out["a"]["lab"]["name"] != out["b"]["lab"]["name"]
    assert out["a"]["verdict"] == "BLOCK", out["a"]["summary"]
    assert out["b"]["verdict"] == "PASS", out["b"]["summary"]
