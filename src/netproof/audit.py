"""Append-only, hash-chained audit log (JSON lines).

Every entry carries the hash of the previous one, so editing, deleting or reordering past
entries breaks the chain and `verify_chain` reports where. That makes it tamper-evident,
not tamper-proof: someone who can rewrite the whole file can rebuild a consistent chain.
Publish the head hash somewhere you don't control alone (a CI artifact, a ticket) to anchor
it. Single writer assumed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

GENESIS = "0" * 64


class AuditError(RuntimeError):
    pass


def _hash(entry: dict[str, Any]) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                     default=str).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for n, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise AuditError(f"line {n}: not JSON") from exc
        return out

    def verify_chain(self) -> list[str]:
        problems: list[str] = []
        try:
            entries = self.entries()
        except AuditError as exc:
            return [str(exc)]
        prev = GENESIS
        for n, e in enumerate(entries, 1):
            if e.get("seq") != n:
                problems.append(f"entry {n}: sequence number {e.get('seq')}")
            if e.get("prev") != prev:
                problems.append(f"entry {n}: chain broken (prev hash mismatch)")
            if e.get("hash") != _hash(e):
                problems.append(f"entry {n}: content was modified")
            prev = e.get("hash", "")
        return problems

    def head(self) -> str:
        entries = self.entries()
        return entries[-1]["hash"] if entries else GENESIS

    def append(self, event: str, actor: str, **data: Any) -> dict[str, Any]:
        """Refuses to extend a broken chain (fail closed)."""
        problems = self.verify_chain()
        if problems:
            raise AuditError("audit log failed verification: " + "; ".join(problems[:3]))
        entries = self.entries()
        entry = {"seq": len(entries) + 1,
                 "ts": datetime.now(UTC).isoformat(timespec="seconds"),
                 "event": event, "actor": actor, "data": data,
                 "prev": entries[-1]["hash"] if entries else GENESIS}
        entry["hash"] = _hash(entry)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True, default=str) + "\n")
        return entry

    def used_approvals(self) -> set[str]:
        return {e["data"].get("approval_id") for e in self.entries()
                if e.get("event") == "authorization-granted"}
