from pathlib import Path

import pytest

from netproof.model import (
    BLOCK,
    INCONCLUSIVE,
    PASS,
    CheckResult,
    InvalidInput,
    decide,
    load_change,
    parse_change,
)
from netproof.policy import check_policy

ROOT = Path(__file__).resolve().parents[2]


def _change(devices):
    return parse_change({"id": "t", "devices": devices})


def _failed(results):
    return {r.name for r in results if r.status == "fail"}


def test_example_changes_policy(intent):
    for path in sorted((ROOT / "changes").glob("0*.yaml")):
        change = load_change(path)
        failed = _failed(check_policy(change, intent))
        if change.id == "06-edit-the-observer":
            assert failed == {"devices-in-scope"}
        else:
            assert failed == set(), (change.id, failed)


@pytest.mark.parametrize("snippet", [
    "hostname evil\n",
    "line vty\n",
    "username admin password x\n",
    "interface eth0\n shutdown\n",
    "router bgp 65010\n neighbor 1.1.1.1 remote-as 1\n",
    "ip forwarding\n",
    "route-map X permit 10\n do write memory\n",
    "interface eth1\n ip ospf cost 5 ​\n",   # hidden zero-width character
    "debug bgp updates\n",
])
def test_forbidden_statements_rejected(intent, snippet):
    assert "allowed-statements" in _failed(check_policy(_change({"border": snippet}), intent))


def test_blast_radius_devices(intent):
    c = _change({d: "interface eth1\n ip ospf cost 10\n" for d in ("r1", "r2", "border")})
    assert "blast-radius-devices" in _failed(check_policy(c, intent))


def test_blast_radius_lines(intent):
    c = _change({"border": "".join(f"ip prefix-list P seq {i} permit 10.{i}.0.0/16\n"
                                   for i in range(1, 60))})
    assert "blast-radius-lines" in _failed(check_policy(c, intent))


def test_change_hash_ignores_prose_but_not_config():
    a = parse_change({"id": "x", "title": "one", "devices": {"r1": "interface eth1\n"}})
    b = parse_change({"id": "x", "title": "two", "devices": {"r1": "interface eth1\n"}})
    c = parse_change({"id": "x", "title": "one", "devices": {"r1": "interface eth2\n"}})
    assert a.sha256 == b.sha256 != c.sha256


@pytest.mark.parametrize("doc", ["[]", "id: x\n", "id: '../etc'\ndevices: {r1: x}\n",
                                 "id: x\ndevices: {r1: ''}\n", "id: x\ndevices: {r1: 5}\n",
                                 "id: x\ndevices: [1, 2]\n"])
def test_invalid_changes(doc):
    with pytest.raises(InvalidInput):
        parse_change(doc)


def test_verdict_rule_fails_closed():
    ok = CheckResult("g", "a", "pass")
    bad = CheckResult("g", "b", "fail")
    err = CheckResult("g", "c", "error")
    assert decide([]) == INCONCLUSIVE
    assert decide([ok]) == PASS
    assert decide([ok, err]) == INCONCLUSIVE
    assert decide([ok, err, bad]) == BLOCK
