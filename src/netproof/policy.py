"""Policy gate: deterministic rules a change must satisfy before it may touch the twin.

This gate decides *whether a change is allowed to be tested at all* (scope, blast radius,
forbidden areas). Whether it is *correct* is decided later by observing the running twin.
It runs on every change, human- or AI-authored, and does not trust anything in the change
document beyond its structure.
"""

from __future__ import annotations

import re

from .model import Change, CheckResult, Intent

# Top-level FRR configuration statements a change may contain. Everything else is refused
# (hostname, passwords, logging, users, line vty, debug, write/copy, "do" exec commands...).
_TOP_LEVEL = {
    "interface": None,
    "router": {"ospf", "bgp"},
    "ip": {"prefix-list", "route"},
    "bgp": {"as-path", "community-list", "large-community-list"},
    "route-map": None,
}
_SUB_FORBIDDEN = {
    "password", "enable", "username", "line", "hostname", "log", "service", "write", "copy",
    "debug", "do", "agentx", "frr", "vrf", "end",
}
_INTERFACE_RE = re.compile(r"^(eth\d{1,3}|lo)$")
_PRINTABLE = re.compile(r"^[\x20-\x7e]*$")


def _fail(name: str, detail: str, **kw) -> CheckResult:
    return CheckResult(gate="policy", name=name, status="fail", detail=detail, **kw)


def _check_top_level(tokens: list[str], intent: Intent, protected: set[str]) -> str | None:
    """Return a reason string if the top-level statement is not allowed."""
    if tokens[0] == "no":
        tokens = tokens[1:]
        if not tokens:
            return "bare 'no'"
    head = tokens[0]
    if head not in _TOP_LEVEL:
        return f"statement '{head}' is outside the allowed change scope"
    allowed_second = _TOP_LEVEL[head]
    if allowed_second is not None and (len(tokens) < 2 or tokens[1] not in allowed_second):
        return f"'{' '.join(tokens[:2])}' is outside the allowed change scope"
    if head == "interface":
        if len(tokens) < 2 or not _INTERFACE_RE.match(tokens[1]):
            return "interface name must be ethN or lo"
        if tokens[1] in protected:
            return f"interface {tokens[1]} is a protected management interface"
    if head == "router" and tokens[1] == "bgp":
        if len(tokens) != 3 or tokens[2] != str(intent.get("local_as")):
            return f"'router bgp' must reference the local AS {intent.get('local_as')} only"
    return None


def check_policy(change: Change, intent: Intent) -> list[CheckResult]:
    results: list[CheckResult] = []
    managed = set(intent.managed_devices)
    guard = intent.guardrails
    protected = set(guard.get("protected_interfaces", []))

    out_of_scope = sorted(set(change.devices) - managed)
    if out_of_scope:
        results.append(_fail(
            "devices-in-scope",
            "change targets devices NetProof does not manage (observers or unknown devices)",
            expected=sorted(managed), observed=out_of_scope,
        ))
    else:
        results.append(CheckResult("policy", "devices-in-scope", "pass",
                                   observed=sorted(change.devices)))

    max_dev = int(guard.get("max_devices_per_change", 1))
    status = "pass" if len(change.devices) <= max_dev else "fail"
    results.append(CheckResult("policy", "blast-radius-devices", status,
                               expected=f"<= {max_dev}", observed=len(change.devices)))

    total_lines = 0
    violations: list[str] = []
    for device, text in change.devices.items():
        for lineno, line in enumerate(text.splitlines(), start=1):
            if not line.strip() or line.strip().startswith("!"):
                continue
            total_lines += 1
            where = f"{device}:{lineno}"
            if not _PRINTABLE.match(line) or len(line) > 200:
                violations.append(f"{where}: non-printable, non-ASCII or over-long line")
                continue
            tokens = line.split()
            if line[0] in " \t":
                negated = tokens[0] == "no" and len(tokens) > 1
                if tokens[0] in _SUB_FORBIDDEN or (negated and tokens[1] in _SUB_FORBIDDEN):
                    violations.append(f"{where}: '{tokens[0]}' is a forbidden statement")
            else:
                reason = _check_top_level(tokens, intent, protected)
                if reason:
                    violations.append(f"{where}: {reason}")

    max_lines = int(guard.get("max_lines_per_change", 40))
    status = "pass" if total_lines <= max_lines else "fail"
    results.append(CheckResult("policy", "blast-radius-lines", status,
                               expected=f"<= {max_lines}", observed=total_lines))
    if violations:
        results.append(_fail("allowed-statements", "change contains statements outside policy",
                             observed=violations))
    else:
        results.append(CheckResult("policy", "allowed-statements", "pass"))
    return results
