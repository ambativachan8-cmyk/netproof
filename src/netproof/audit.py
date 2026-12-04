"""Append-only, hash-chained audit log (JSON lines).

Every entry carries the hash of the previous one, so editing, deleting or reordering past
entries breaks the chain and `verify_chain` reports where. That makes it tamper-evident,
not tamper-proof: someone who can rewrite the whole file can rebuild a consistent chain.
Publish the head hash somewhere you don't control alone (a CI artifact, a ticket) to anchor
it. Single writer assumed. Truncating the tail leaves a valid chain, so single use of an
approval is NOT enforced by this log but by `consume` (and the live-state binding).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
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


_ID_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")


def consume(ledger: str | Path, approval_id: str) -> bool:
    """Atomically mark an approval as used. True for exactly one caller, ever.

    Creating a file with O_CREAT|O_EXCL is a test-and-set that the kernel makes atomic, so
    two concurrent `authorize` calls can't both succeed (reading the audit log first and
    writing later could). It also survives the audit log being truncated or deleted. It is
    per host: several deployment hosts need a shared ledger with the same semantics (for
    example a database unique key), and the live-state binding covers replays after apply.
    """
    if not _ID_RE.match(approval_id):
        raise ValueError("invalid approval id")
    path = Path(ledger)
    path.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path / approval_id, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(datetime.now(UTC).isoformat(timespec="seconds") + "\n")
    return True
