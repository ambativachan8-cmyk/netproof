"""Concurrent verifications must not share a lab.

Two verifications on one host (a CLI run and the MCP server, or two agent sessions) used the
same containerlab name. The second `deploy --reconfigure` recreated the first one's
containers while it was observing, so the first verdict described a lab its change was no
longer in (docs/evidence/probe-v0.3-concurrency/). Every deploy now gets a run-unique name.

No Docker here: containerlab and docker calls are captured, not run.
"""

import subprocess
from pathlib import Path

import yaml

from netproof import lab as labmod
from netproof.lab import ContainerLab

ROOT = Path(__file__).resolve().parents[2]
TOPOLOGY = ROOT / "lab" / "netproof.clab.yml"


class _Recorder:
    def __init__(self):
        self.calls: list[list[str]] = []
        self.files: dict[str, str] = {}

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        if "-t" in cmd:
            path = Path(cmd[cmd.index("-t") + 1])
            if path.is_file():
                self.files[str(path)] = path.read_text(encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")


def _labs(monkeypatch):
    rec = _Recorder()
    monkeypatch.setattr(labmod.subprocess, "run", rec)
    monkeypatch.setenv("NETPROOF_CLAB", "containerlab")
    return rec


def test_each_deploy_gets_its_own_lab_name_and_containers(monkeypatch):
    rec = _labs(monkeypatch)
    a, b = ContainerLab(TOPOLOGY), ContainerLab(TOPOLOGY)
    a.deploy()
    b.deploy()
    assert a.name != b.name
    assert a.name.startswith("netproof-") and b.name.startswith("netproof-")
    assert a.container("r1") != b.container("r1")
    files = [c[c.index("-t") + 1] for c in rec.calls]
    assert len(set(files)) == 2 and str(TOPOLOGY) not in files
    a.destroy()
    b.destroy()


def test_run_copy_differs_from_the_topology_only_in_its_name(monkeypatch):
    rec = _labs(monkeypatch)
    lab = ContainerLab(TOPOLOGY)
    before = lab.fingerprint()
    lab.deploy()
    (copy_text,) = rec.files.values()
    copy, original = yaml.safe_load(copy_text), yaml.safe_load(TOPOLOGY.read_text())
    assert copy.pop("name") == lab.name
    original.pop("name")
    assert copy == original
    assert lab.fingerprint() == before        # evidence stays bound to the original twin
    lab.destroy()


def test_destroy_removes_the_run_copy_even_when_containerlab_fails(monkeypatch):
    rec = _labs(monkeypatch)
    lab = ContainerLab(TOPOLOGY)
    lab.deploy()
    run_file = Path(rec.calls[0][rec.calls[0].index("-t") + 1])
    assert run_file.is_file()

    def failing(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "boom")

    monkeypatch.setattr(labmod.subprocess, "run", failing)
    try:
        lab.destroy()
    except labmod.LabError:
        pass
    assert not run_file.exists()


def test_production_keeps_its_name(monkeypatch):
    """`authorize --live-topology` reads an existing lab by the name in its file."""
    rec = _labs(monkeypatch)
    prod = ContainerLab(TOPOLOGY)
    prod.deploy(isolate=False)
    assert prod.name == "netproof"
    assert rec.calls[0][rec.calls[0].index("-t") + 1] == str(TOPOLOGY.resolve())


def test_parallel_verify_keeps_input_order_and_verdicts(no_sleep, monkeypatch, tmp_path):
    """`netproof verify --jobs N` runs verifications side by side, each in its own lab.
    Output, audit entries and the exit code are the same as a sequential run."""
    from fakes import FakeLab

    from netproof import cli
    from netproof.audit import AuditLog

    monkeypatch.setattr(cli, "_lab", lambda args: FakeLab())
    files = [ROOT / "changes" / f for f in (
        "01-inbound-bogon-filter.yaml", "06-edit-the-observer.yaml", "08-ospf-cost-tune.yaml")]
    results = {}
    for jobs in ("1", "3"):
        audit = tmp_path / jobs / "audit.jsonl"
        rc = cli.main(["--audit-log", str(audit), "--evidence-dir", str(tmp_path / jobs),
                       "verify", "--jobs", jobs, *map(str, files)])
        entries = AuditLog(audit).entries()
        results[jobs] = (rc, [(e["data"]["evidence_id"][:2], e["data"]["verdict"])
                              for e in entries])
        assert not AuditLog(audit).verify_chain()
    assert results["1"] == results["3"] == (1, [("01", "PASS"), ("06", "BLOCK"),
                                                ("08", "PASS")])
