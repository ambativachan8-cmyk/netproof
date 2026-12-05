"""Scorecard for the coverage corpus (research/corpus/cases.yaml): every recorded answer of
every target, classed against what that target declares it covers
(research/capabilities/*.yaml, one file per target, found by its `target:` field). An
answer from a version with no declaration of its own is scored against the target's
declaration and marked with a dagger; for NetProof that means releases before v0.4.0,
which declared nothing. Prints a Markdown table.

To score another gate, add a capabilities file for it and its answers to cases.yaml."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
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


def load_declarations() -> dict[str, dict]:
    caps: dict[str, dict] = {}
    for path in sorted((ROOT / "capabilities").glob("*.yaml")):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        caps[doc["target"]] = {"version": str(doc["version"]), "declared": set(doc["declared"])}
    return caps


def main() -> int:
    cases = yaml.safe_load((ROOT / "corpus" / "cases.yaml").read_text(encoding="utf-8"))
    caps = load_declarations()
    borrowed = False
    print("| Case | Gap class | Target | Answer | In declared scope | Class |")
    print("|---|---|---|---|---|---|")
    for c in cases["cases"]:
        for a in c["answers"]:
            cap = caps[a["target"]]
            scope = c["scope_tag"] in cap["declared"]
            cls = classify(a["answer"], c["truth"]["label"], scope)
            mark = ""
            if a["answer"] != "not run" and not cap["version"].startswith(str(a["version"])):
                mark, borrowed = " †", True
            cond = f" ({a['condition']})" if a.get("condition") else ""
            print(f"| {c['id']} | {c['gap_class']} | {a['target']} {a['version']}{cond} | "
                  f"{a['answer']} | {'yes' if scope else 'no'}{mark} | {cls} |")
    if borrowed:
        print()
        print("† Scored against the target's only written declaration "
              "(capabilities/*.yaml), which this version predates. Its PASS made the same "
              "unqualified claim, so the class says whether that version's answer was right "
              "for what the gate claims to cover today, not for what it claimed then.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
