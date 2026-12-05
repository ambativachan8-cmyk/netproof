"""Thin driver for the containerlab twin: deploy, destroy, run commands inside nodes.

Only containers of *this* lab can be addressed (clab-<lab>-<node> for nodes declared in the
topology file). Commands are passed as argument vectors, never through a shell.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shlex
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import yaml

# Path *inside the router container* (not on the host) where change snippets are staged.
STAGED_CHANGE = "/tmp/netproof-change.conf"  # noqa: S108


# containerlab deploys share host state (the management network); run them one at a time
# within a process. Everything after the deploy runs in parallel.
_DEPLOY_LOCK = threading.Lock()


class LabError(RuntimeError):
    """The twin could not be driven. Callers turn this into an INCONCLUSIVE verdict."""


# FRR lib/command.h: the daemon received the configuration and refused it. vtysh exits
# with it from --inputfile. A lost daemon connection is not reported this way (vtysh
# returns CMD_SUCCESS or CMD_ERR_NO_DAEMON = 16), so this code means the router answered.
CMD_WARNING_CONFIG_FAILED = 13


class ApplyRefused(LabError):
    """FRR refused the change at commit, although its dry-run accepted it (D32).

    A LabError subclass, so any caller that doesn't handle it still fails closed
    (INCONCLUSIVE). verify() handles it: the router's refusal is a BLOCK."""

    def __init__(self, node: str, output: str):
        super().__init__(f"FRR on {node} refused the change at commit: {output[-800:]}")
        self.node = node
        self.output = output


# Lines in `show running-config` output that carry no configuration.
_RUNNING_CONFIG_NOISE = {"Building configuration...", "Current configuration:", "!"}


def normalize_running_config(raw: str) -> str:
    """Canonical form of FRR's `show running-config`: comment separators, banners, blank
    lines and trailing spaces removed; order and indentation kept (they carry meaning)."""
    lines = [ln.rstrip() for ln in raw.splitlines()]
    return "".join(f"{ln}\n" for ln in lines if ln.strip() and ln.strip() not in
                   _RUNNING_CONFIG_NOISE)


def state_digest(devices: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(devices, sort_keys=True).encode()).hexdigest()


def live_state(lab: Any, devices: list[str]) -> dict[str, Any]:
    """Read-only snapshot of what is actually running: a sha256 per device of its normalized
    running config. Only hashes are kept: real running configs carry secrets (BGP
    passwords, SNMP communities), and a hash is enough to prove "unchanged"."""
    per_device = {d: hashlib.sha256(lab.running_config(d).encode()).hexdigest()
                  for d in sorted(devices)}
    return {"devices": per_device, "sha256": state_digest(per_device)}


def _clab_cmd() -> list[str]:
    if os.environ.get("NETPROOF_CLAB"):
        return shlex.split(os.environ["NETPROOF_CLAB"])
    needs_sudo = hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("sudo")
    return ["sudo", "containerlab"] if needs_sudo else ["containerlab"]


class ContainerLab:
    def __init__(self, topology: str | Path):
        self.topology = Path(topology).resolve()
        doc = yaml.safe_load(self.topology.read_text(encoding="utf-8"))
        self.base_name: str = doc["name"]
        self.name: str = self.base_name      # set to a run-unique name by deploy()
        defaults = doc["topology"].get("defaults", {})
        self.nodes: dict[str, str] = {
            n: (spec or {}).get("image", defaults.get("image", ""))
            for n, spec in doc["topology"]["nodes"].items()
        }
        self.binds: list[str] = sorted({
            b.split(":", 1)[0] for spec in doc["topology"]["nodes"].values()
            for b in (spec or {}).get("binds", [])})

    def fingerprint(self) -> dict[str, Any]:
        """Hash of everything that defines the twin's baseline: the topology file, every
        host file bound into a node (router configs) and the image references (pinned by
        digest). Evidence and approvals are bound to it, so a changed baseline makes them
        stale."""
        base = self.topology.parent
        files: dict[str, str] = {}
        for rel in [self.topology.name, *self.binds]:
            path = (base / rel).resolve()
            if not path.is_file() or base.resolve() not in path.parents:
                raise LabError(f"twin file '{rel}' is missing or outside the lab directory")
            files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        body = json.dumps({"files": files, "images": self.nodes}, sort_keys=True)
        return {"sha256": hashlib.sha256(body.encode()).hexdigest(), "files": files,
                "images": dict(self.nodes)}

    # -- lifecycle -----------------------------------------------------------------
    def _run_file(self) -> Path:
        """Topology file handed to containerlab: the original, or a run-unique copy."""
        if self.name == self.base_name:
            return self.topology
        return self.topology.with_name(f".{self.name}.clab.yml")

    def _clab(self, *args: str, timeout: int = 300) -> str:
        cmd = [*_clab_cmd(), *args, "-t", str(self._run_file())]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LabError(f"containerlab failed to run: {exc}") from exc
        if proc.returncode != 0:
            raise LabError(f"containerlab {' '.join(args)} failed: {proc.stderr[-2000:]}")
        return proc.stdout

    def deploy(self, *, isolate: bool = True) -> None:
        """Deploy the twin. By default under a name of its own (netproof-<random>): two
        verifications on one host (CLI and MCP server, two agents) must never share
        containers, or one redeploys or destroys the other's lab while it is observing.
        The copy differs from the topology file only in its name, and the twin fingerprint
        is still taken from the original file and its binds."""
        self.name = f"{self.base_name}-{secrets.token_hex(4)}" if isolate else self.base_name
        if isolate:
            doc = yaml.safe_load(self.topology.read_text(encoding="utf-8"))
            doc["name"] = self.name
            self._run_file().write_text(yaml.safe_dump(doc, sort_keys=False),
                                        encoding="utf-8")
        with _DEPLOY_LOCK:
            self._clab("deploy", "--reconfigure")

    def destroy(self) -> None:
        try:
            self._clab("destroy", "--cleanup")
        finally:
            run_file = self._run_file()
            if run_file != self.topology:
                for leftover in (run_file, run_file.with_name(run_file.name + ".bak")):
                    leftover.unlink(missing_ok=True)

    def images(self) -> dict[str, str]:
        return dict(self.nodes)

    def is_router(self, node: str) -> bool:
        return "frr" in self.nodes.get(node, "")

    # -- commands inside nodes -------------------------------------------------------
    def container(self, node: str) -> str:
        if node not in self.nodes:
            raise LabError(f"unknown lab node '{node}'")
        return f"clab-{self.name}-{node}"

    def exec(self, node: str, argv: list[str], timeout: int = 30) -> tuple[int, str]:
        cmd = ["docker", "exec", self.container(node), *argv]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LabError(f"exec on {node} failed: {exc}") from exc
        return proc.returncode, proc.stdout + proc.stderr

    def vtysh(self, node: str, command: str) -> str:
        rc, out = self.exec(node, ["vtysh", "-c", command])
        if rc != 0:
            raise LabError(f"vtysh '{command}' on {node} returned {rc}: {out[-500:]}")
        return out

    def vtysh_json(self, node: str, command: str) -> Any:
        out = self.vtysh(node, command + " json")
        try:
            return json.loads(out) if out.strip() else {}
        except json.JSONDecodeError as exc:
            raise LabError(f"non-JSON output from '{command}' on {node}: {out[:300]}") from exc

    def running_config(self, node: str) -> str:
        """Normalized running config (read-only)."""
        text = normalize_running_config(self.vtysh(node, "show running-config"))
        if "hostname" not in text:
            raise LabError(f"running config of {node} looks incomplete")
        return text

    def put_file(self, node: str, text: str, dest: str) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False) as fh:
            fh.write(text)
            local = fh.name
        try:
            proc = subprocess.run(["docker", "cp", local, f"{self.container(node)}:{dest}"],
                                  capture_output=True, text=True, timeout=30)
        finally:
            os.unlink(local)
        if proc.returncode != 0:
            raise LabError(f"copy to {node} failed: {proc.stderr}")

    def frr_dryrun(self, node: str, config: str) -> tuple[bool, str]:
        """Validate a snippet with FRR's own parser without applying it."""
        self.put_file(node, config, STAGED_CHANGE)
        rc, out = self.exec(node, ["vtysh", "--dryrun", "--inputfile", STAGED_CHANGE])
        ok = rc == 0 and "% " not in out and "Unknown command" not in out
        return ok, out.strip()

    def frr_apply(self, node: str, config: str) -> str:
        self.put_file(node, config, STAGED_CHANGE)
        rc, out = self.exec(node, ["vtysh", "--inputfile", STAGED_CHANGE])
        if rc == CMD_WARNING_CONFIG_FAILED:
            raise ApplyRefused(node, out.strip())
        if rc != 0:
            raise LabError(f"apply on {node} returned {rc}: {out[-500:]}")
        return out.strip()
