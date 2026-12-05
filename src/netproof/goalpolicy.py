"""Inbound BGP policy evaluation for benchmark goal checks. Scoring only, never a verdict.

The twin can't observe a filter for routes that no simulated provider announces (D3), so
the bench task "stop accepting our space and RFC 1918" is scored here instead. This
evaluates border's baseline config with the proposal merged on top, for a fixed sample of
prefixes. It models only this subset of FRR 10.7 and returns None (goal not met) for
anything outside it:

- `ip prefix-list NAME [seq N] permit|deny PREFIX [ge X] [le Y]` (or `any`). Entries are
  tried in sequence order and the first match decides. No match means deny. A list that
  exists but has no entries permits everything.
- `route-map NAME permit|deny N`, with `match ip address prefix-list NAME`. Re-entering an
  index with the other action replaces it, as FRR does. The entries are tried in order and
  the first whose match clauses all hold decides. No match means deny. A `match` on a
  missing list doesn't match.
- `neighbor IP route-map NAME in` and `neighbor IP prefix-list NAME in`. Both must permit,
  and a missing route-map or prefix-list denies.
  No inbound policy at all on an eBGP session means deny (RFC 8212, FRR's default).
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

UNSUPPORTED = re.compile(r"^\s*(no\s+)?(match\s+(?!ip address prefix-list)|call\b|continue\b|"
                         r"on-match\b|neighbor\s+\S+\s+(distribute-list|filter-list)\b)")
_PL = re.compile(r"^(no\s+)?ip prefix-list (\S+)(?: seq (\d+))? (permit|deny) (\S+)"
                 r"(?: ge (\d+))?(?: le (\d+))?\s*$")
_RM = re.compile(r"^(no\s+)?route-map (\S+)(?: (permit|deny)(?: (\d+))?)?\s*$")
_NB = re.compile(r"^(no\s+)?neighbor (\S+) (route-map|prefix-list) (\S+) in\s*$")


class Unsupported(Exception):
    pass


def _parse(text: str, state: dict[str, Any]) -> None:
    plists, rmaps, binds = state["plists"], state["rmaps"], state["binds"]
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("!"):
            if line.startswith("!"):
                current = None
            continue
        if UNSUPPORTED.match(line):
            raise Unsupported(line)
        if m := _PL.match(line):
            neg, name, seq, action, prefix, ge, le = m.groups()
            entries = plists.setdefault(name, {})
            if neg:
                if seq:
                    entries.pop(int(seq), None)
                continue
            if prefix == "any":
                prefix, le = "0.0.0.0/0", "32"
            n = int(seq) if seq else (max(entries, default=0) + 5)
            entries[n] = (action, ipaddress.ip_network(prefix), int(ge or 0), int(le or 0))
            current = None
            continue
        if line.startswith("no ip prefix-list "):
            plists.pop(line.split()[3], None)
            continue
        if m := _RM.match(line):
            neg, name, action, seq = m.groups()
            if neg:
                if seq:
                    rmaps.get(name, {}).pop(int(seq), None)
                else:
                    rmaps.pop(name, None)
                current = None
                continue
            entries = rmaps.setdefault(name, {})
            n = int(seq or 10)
            if n in entries and entries[n]["action"] != action:
                del entries[n]                  # FRR replaces an index whose type changes
            current = entries.setdefault(n, {"action": action, "match": None})
            continue
        if m := _NB.match(line):
            neg, peer, kind, name = m.groups()
            if neg:
                binds.get(peer, {}).pop(kind, None)
            else:
                binds.setdefault(peer, {})[kind] = name
            continue
        if current is not None and line.startswith("match ip address prefix-list "):
            current["match"] = line.split()[-1]
            continue
        if current is not None and line.startswith("no match ip address prefix-list"):
            current["match"] = None
            continue
        if line.startswith(("router ", "interface ", "address-family", "exit")):
            current = None


def _plist_permits(entries: dict[int, tuple] | None, net: ipaddress.IPv4Network) -> bool:
    if not entries:
        return True                         # FRR: an empty prefix-list permits
    for _, (action, base, ge, le) in sorted(entries.items()):
        if not net.subnet_of(base):
            continue
        if ge == 0 and le == 0:
            ok = net.prefixlen == base.prefixlen
        else:
            ok = (not le or net.prefixlen <= le) and (not ge or net.prefixlen >= ge)
        if ok:
            return action == "permit"
    return False


def _rmap_permits(entries: dict[int, dict] | None, plists: dict, net) -> bool:
    if entries is None:
        return False                        # a missing route-map denies
    for _, e in sorted(entries.items()):
        if e["match"] is None or (e["match"] in plists and
                                  _plist_permits(plists[e["match"]], net)):
            return e["action"] == "permit"
    return False


def inbound_accepts(baseline: str, change: str, peer: str, prefix: str) -> bool | None:
    """Would `peer`'s announcement of `prefix` be accepted? None if the configs use
    anything this model doesn't cover."""
    state: dict[str, Any] = {"plists": {}, "rmaps": {}, "binds": {}}
    try:
        _parse(baseline, state)
        _parse(change, state)
    except Unsupported:
        return None
    bind = state["binds"].get(peer, {})
    if not bind:
        return False                        # RFC 8212: no policy, nothing accepted
    net = ipaddress.ip_network(prefix)
    if "prefix-list" in bind:
        plist = state["plists"].get(bind["prefix-list"])
        if plist is None or not _plist_permits(plist, net):   # a missing list denies
            return False
    if "route-map" in bind and not _rmap_permits(state["rmaps"].get(bind["route-map"]),
                                                 state["plists"], net):
        return False
    return True
