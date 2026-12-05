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
# Sub-commands are an ALLOWLIST per configuration block. Indentation is not a boundary in
# FRR: a line that doesn't match the current block is retried in the parent block, so an
# indented " interface eth0" or " no router bgp 65001" would otherwise slip past the
# top-level rules (see tests/integration: test_frr_indentation_is_not_a_boundary).
_SUB_ALLOWED: dict[str, set[str]] = {
    "interface": {"ip", "description", "shutdown", "bandwidth", "link-detect"},
    "ospf": {"ospf", "network", "passive-interface", "area", "redistribute",
             "default-information", "timers", "auto-cost", "max-metric", "distance",
             "maximum-paths", "refresh", "compatible"},
    "bgp": {"bgp", "neighbor", "address-family", "network", "redistribute", "timers",
            "aggregate-address", "maximum-paths", "distance"},
    "bgp-af": {"network", "neighbor", "redistribute", "aggregate-address", "maximum-paths",
               "distance", "table-map", "exit-address-family"},
    # address-family l2vpn evpn (fabric twin), and a `vni N` block inside it. None of these
    # heads starts a global command (D25). VRF-to-VNI mappings (top-level `vrf`) stay out
    # of scope: they define the tenants.
    "bgp-evpn": {"neighbor", "advertise-all-vni", "advertise", "vni", "route-target", "rd",
                 "exit-address-family"},
    "bgp-evpn-vni": {"route-target", "rd", "exit-vni"},
    "route-map": {"match", "set", "on-match", "call", "continue", "description"},
}
_INTERFACE_IP = {"address", "ospf"}           # " ip ..." inside an interface block
# " bgp ..." inside a router bgp block. FRR also has global `bgp ...` commands
# (`bgp route-map delay-timer`, `bgp no-rib`, `bgp send-extra-data`, the list commands).
# An indented one is retried in the parent block and runs as a global command, so the
# second word is allowlisted too (D25).
_BGP_ROUTER_SUB = {
    "router-id", "log-neighbor-changes", "bestpath", "always-compare-med",
    "deterministic-med", "default", "cluster-id", "ebgp-requires-policy", "network",
    "graceful-restart", "fast-external-failover", "max-med", "reject-as-sets",
    "enforce-first-as", "conditional-advertisement", "minimum-holdtime",
    "suppress-duplicates", "listen", "confederation", "disable-ebgp-connected-route-check",
}
_SUB_FORBIDDEN = {
    "password", "enable", "username", "line", "hostname", "log", "service", "write", "copy",
    "debug", "do", "agentx", "frr", "vrf", "end",
}
_INTERFACE_RE = re.compile(r"^(eth\d{1,3}|lo)$")
# FRR splits on "\n" only, Python's splitlines() on many more characters. Allow nothing
# else, so both sides see the same lines.
_TEXT_RE = re.compile(r"^[\x20-\x7e\n]*$")


def _block_of(tokens: list[str]) -> str | None:
    """Configuration block a top-level statement opens (None: a one-line statement)."""
    if tokens[0] == "no":
        return None
    if tokens[0] == "interface":
        return "interface"
    if tokens[0] == "router":
        return tokens[1]                     # "ospf" or "bgp" (already allowlisted)
    if tokens[0] == "route-map":
        return "route-map"
    return None


def _check_sub(tokens: list[str], block: str | None) -> tuple[str | None, str | None]:
    """Check an indented line. Returns (reason or None, block after this line)."""
    if block is None:
        return "indented line outside a configuration block", block
    if tokens == ["exit"]:
        return None, {"bgp-af": "bgp", "bgp-evpn": "bgp", "bgp-evpn-vni": "bgp-evpn"}.get(
            block)
    head = tokens[1] if tokens[0] == "no" and len(tokens) > 1 else tokens[0]
    if head in _SUB_FORBIDDEN:
        return f"'{head}' is a forbidden statement", block
    if head not in _SUB_ALLOWED[block]:
        return f"'{head}' is not allowed inside a {block} block", block
    if block == "interface" and head == "ip":
        rest = tokens[2:] if tokens[0] == "no" else tokens[1:]
        if not rest or rest[0] not in _INTERFACE_IP:
            return f"'ip {' '.join(rest[:1])}' is not allowed inside an interface block", block
    if block == "bgp" and head == "bgp":
        rest = tokens[2:] if tokens[0] == "no" else tokens[1:]
        if not rest or rest[0] not in _BGP_ROUTER_SUB:
            return f"'bgp {' '.join(rest[:2])}' is not allowed inside a bgp block", block
    if head == "address-family" and tokens[0] != "no":
        return None, ("bgp-evpn" if tokens[1:3] == ["l2vpn", "evpn"] else "bgp-af")
    if head == "exit-address-family":
        return None, "bgp"
    if block == "bgp-evpn" and head == "vni" and tokens[0] != "no":
        return None, "bgp-evpn-vni"
    if head == "exit-vni":
        return None, "bgp-evpn"
    return None, block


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
        if len(tokens) < 3 or tokens[2] != str(intent.get("local_as")):
            return f"'router bgp' must reference the local AS {intent.get('local_as')} only"
        tenant_vrfs = set((intent.get("tenants") or {}).get("vrfs") or {})
        if len(tokens) == 5 and tokens[3] == "vrf":
            if tokens[4] not in tenant_vrfs:
                return f"'router bgp ... vrf {tokens[4]}': not a tenant VRF in the intent"
        elif len(tokens) != 3:
            return "'router bgp' takes the local AS, optionally 'vrf <tenant VRF>'"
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
        if not _TEXT_RE.match(text):
            violations.append(f"{device}: only printable ASCII and newlines are allowed")
            continue
        block: str | None = None
        for lineno, line in enumerate(text.split("\n"), start=1):
            if not line.strip() or line.strip().startswith("!"):
                continue
            total_lines += 1
            where = f"{device}:{lineno}"
            if len(line) > 200:
                violations.append(f"{where}: over-long line")
                continue
            tokens = line.split()
            if line[0] == " ":
                reason, block = _check_sub(tokens, block)
            else:
                reason = _check_top_level(tokens, intent, protected)
                block = None if reason else _block_of(tokens)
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
