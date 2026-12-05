"""Answer of each tagged NetProof release's policy gate on a change, computed offline from
that release's own source (`git archive <tag> src/netproof`). Used for the parser-fidelity
cases of the corpus, where the gate's answer is the whole story."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

TAGS = ["v0.1.0", "v0.2.0", "v0.3.0", "v0.4.0"]


def gate_answer(tag: str, change: Path, intent: Path) -> dict:
    tar = subprocess.run(["git", "archive", tag, "src/netproof"], capture_output=True,
                         check=True).stdout
    with tempfile.TemporaryDirectory() as tmp:
        tarfile.open(fileobj=io.BytesIO(tar)).extractall(tmp, filter="data")
        # -I keeps site-packages (and the installed netproof) off the path; the tag's own
        # source goes first, and the import is checked to come from it.
        src = str(Path(tmp) / "src")
        code = ("import json,sys\n"
                f"sys.path.insert(0, {src!r})\n"
                "import netproof\n"
                f"assert netproof.__file__.startswith({src!r}), netproof.__file__\n"
                "from netproof.model import load_change, load_intent\n"
                "from netproof.policy import check_policy\n"
                "r = check_policy(load_change(sys.argv[1]), load_intent(sys.argv[2]))\n"
                "print(json.dumps([x.name for x in r if x.status != 'pass']))\n")
        p = subprocess.run([sys.executable, "-I", "-c", code, str(change), str(intent)],
                           capture_output=True, text=True)
    if p.returncode != 0:
        return {"tag": tag, "error": p.stderr.strip()[-300:]}
    refused = json.loads(p.stdout)
    return {"tag": tag, "gate": "refused" if refused else "admitted", "rules": refused}


if __name__ == "__main__":
    intent = Path(sys.argv[1])
    for c in sys.argv[2:]:
        print(Path(c).stem, json.dumps([gate_answer(t, Path(c), intent) for t in TAGS]))
