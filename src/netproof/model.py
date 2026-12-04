"""Core data types: changes, intent, check results and the verdict rule."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

PASS, BLOCK, INCONCLUSIVE = "PASS", "BLOCK", "INCONCLUSIVE"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
MAX_CHANGE_BYTES = 20_000


class InvalidInput(ValueError):
    """A change or intent document is malformed. Callers treat this as fail-closed."""


@dataclass(frozen=True)
class Change:
    """A proposed configuration change: FRR config snippets keyed by device name.

    Snippets are applied incrementally on top of the running baseline (like a
    maintenance-window change), not as full replacement configs.
    """

    id: str
    title: str
    author: str
    rationale: str
    devices: dict[str, str]

    def canonical(self) -> str:
        return json.dumps(
            {"id": self.id, "devices": {d: self.devices[d] for d in sorted(self.devices)}},
            sort_keys=True,
        )

    @property
    def sha256(self) -> str:
        """Hash of what would be applied (id + config). Title and rationale are excluded."""
        return hashlib.sha256(self.canonical().encode()).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "sha256": self.sha256}


def parse_change(data: str | dict[str, Any]) -> Change:
    if isinstance(data, str):
        if len(data.encode()) > MAX_CHANGE_BYTES:
            raise InvalidInput(f"change document exceeds {MAX_CHANGE_BYTES} bytes")
        try:
            data = yaml.safe_load(data)
        except yaml.YAMLError as exc:
            raise InvalidInput(f"change is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise InvalidInput("change must be a mapping")
    cid = data.get("id")
    if not isinstance(cid, str) or not _ID_RE.match(cid):
        raise InvalidInput("change.id must match ^[a-z0-9][a-z0-9._-]{0,79}$")
    devices = data.get("devices")
    if not isinstance(devices, dict) or not devices:
        raise InvalidInput("change.devices must be a non-empty mapping of device -> config text")
    clean: dict[str, str] = {}
    for dev, cfg in devices.items():
        if not isinstance(dev, str) or not isinstance(cfg, str) or not cfg.strip():
            raise InvalidInput("each change.devices entry must map a name to non-empty config text")
        clean[dev] = cfg if cfg.endswith("\n") else cfg + "\n"
    return Change(
        id=cid,
        title=str(data.get("title", "")),
        author=str(data.get("author", "unknown")),
        rationale=str(data.get("rationale", "")),
        devices=clean,
    )


def load_change(path: str | Path) -> Change:
    return parse_change(Path(path).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Intent:
    raw: dict[str, Any]
    text: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()

    def get(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)

    @property
    def managed_devices(self) -> list[str]:
        return list(self.raw.get("managed_devices", []))

    @property
    def guardrails(self) -> dict[str, Any]:
        return dict(self.raw.get("guardrails", {}))


def load_intent(path: str | Path) -> Intent:
    text = Path(path).read_text(encoding="utf-8")
    raw = yaml.safe_load(text)
    if not isinstance(raw, dict) or not raw.get("managed_devices"):
        raise InvalidInput("intent must be a mapping with managed_devices")
    return Intent(raw=raw, text=text)


@dataclass
class CheckResult:
    """One deterministic check. status is pass | fail | error (error = could not decide)."""

    gate: str
    name: str
    status: str
    expected: Any = None
    observed: Any = None
    detail: str = ""
    witness: Any = field(default=None)

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}


def decide(results: list[CheckResult]) -> str:
    """The verdict rule. Fail closed: PASS needs evidence and zero failures or errors.

    Any definite failure blocks, even if other checks errored: there is concrete evidence
    the change is unsafe. Otherwise any error, or no evidence at all, is INCONCLUSIVE.
    """
    if any(r.status == "fail" for r in results):
        return BLOCK
    if not results or any(r.status != "pass" for r in results):
        return INCONCLUSIVE
    return PASS
