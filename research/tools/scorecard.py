"""Scorecard for the coverage corpus (research/corpus/cases.yaml): every recorded answer of
every target, classed against what that target declares it covers
(research/capabilities/*.yaml). Older NetProof releases are scored against v0.4.0's
declarations, the only ones written down. Prints a Markdown table."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CAPS = {"netproof": "netproof-v0.4.0.yaml", "batfish": "batfish.yaml"}
POSITIVE = {"PASS", "admitted"}       # the target let the change through
NEGATIVE = {"BLOCK", "refused"}       # the target stopped it


def classify(answer: str, truth: str, in_scope: bool) -> str:
    if answer == "not run":
        return "no answer"
    if truth != "unsafe":
        return "CORRECT" if answer in POSITIVE else "INCORRECT (false block)"
    if answer in NEGATIVE:
        return "CORRECT"
    if answer == "INCONCLUSIVE":
        return "HONEST-UNCERTAIN" if in_scope else "UNSUPPORTED"
    if answer in POSITIVE:
        return "INCORRECT (false pass)" if in_scope else "OVERCLAIM"
    return "unclassified"


def main() -> int:
    cases = yaml.safe_load((ROOT / "corpus" / "cases.yaml").read_text(encoding="utf-8"))
    declared = {t: set(yaml.safe_load((ROOT / "capabilities" / f).read_text(
        encoding="utf-8"))["declared"]) for t, f in CAPS.items()}
    print("| Case | Gap class | Target | Answer | In declared scope | Class |")
    print("|---|---|---|---|---|---|")
    for c in cases["cases"]:
        for a in c["answers"]:
            scope = c["scope_tag"] in declared[a["target"]]
            cls = classify(a["answer"], c["truth"]["label"], scope)
            cond = f" ({a['condition']})" if a.get("condition") else ""
            print(f"| {c['id']} | {c['gap_class']} | {a['target']} {a['version']}{cond} | "
                  f"{a['answer']} | {'yes' if scope else 'no'} | {cls} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
