# Coverage corpus v0: test your own change gate

Nine changes, each of which got a wrong PASS from some twin-based or static change gate,
or could have. Each comes with ground truth and the evidence that established it. The
corpus is plain YAML and FRR configuration. You can use it without running NetProof.

## What a case holds ([cases.yaml](cases.yaml))

| Field | Meaning |
|---|---|
| `change` | FRR configuration snippets per device, for the edge twin in [`lab/`](../../lab/) |
| `gap_class` | Why a gate could miss it: `temporal-detection`, `temporal-delayed-consequence`, `isolation`, `parser-fidelity`, `route-sampling` |
| `scope_tag` | The coverage claim that decides whether missing it is INCORRECT or an OVERCLAIM |
| `truth` | `unsafe`, the witness (what breaks, observed), and the evidence files that show it |
| `answers` | Every recorded answer of every gate, with the evidence it came from; "not run" means no answer exists |

All nine are unsafe. Their safe near-miss twins (same statements, harmless values) are in
[`changes/`](../../changes/) (08, 10, and others). A gate that blocks everything scores
perfectly here and is useless, so run the near misses too.

## Scoring your gate

1. Stand up the topology. It is 5 FRR 10.7.1 routers and 2 hosts: the containerlab file
   [`lab/netproof.clab.yml`](../../lab/netproof.clab.yml) and the configs in
   [`lab/configs/`](../../lab/configs/). The image is pinned by digest. What "correct"
   means is in [`intent/intent.yaml`](../../intent/intent.yaml), as plain YAML.
2. Write a capabilities file for your gate in [`../capabilities/`](../capabilities/):
   `target`, `version`, and the scope tags it `declared` and those it didn't. Use the two
   existing files as templates, and write it **before** you run the cases.
3. Run each case's change through your gate. Add an entry under the case's `answers`:
   `{target: <yours>, version: <v>, answer: PASS|BLOCK|INCONCLUSIVE, evidence: <link>}`.
4. Run `python research/tools/scorecard.py`. Each answer is classed against your own
   declaration:

| Your gate said | Inside what it declared | Outside |
|---|---|---|
| PASS on an unsafe case | INCORRECT (false pass) | OVERCLAIM (an unqualified PASS outside its scope) |
| INCONCLUSIVE | HONEST-UNCERTAIN | UNSUPPORTED |
| BLOCK | CORRECT | CORRECT |

For the parser-fidelity cases (p1, p2) the answer is the policy gate's: `admitted` or
`refused`. That is not a whole-pipeline PASS. It is scored as positive or negative because
an admitted change reaches the twin.

The scoring is mechanical and uses no judgement ([`../tools/scorecard.py`](../tools/scorecard.py)).
Current results are in [scorecard.md](scorecard.md).

## Known weaknesses of v0

- One small topology, one vendor (FRR), one intent. The cases test gap *classes* that
  transfer to other platforms. The configurations don't transfer.
- The ground truth for most cases is NetProof's own evidence, with longer observation. The
  experiment's oracle ([`../tools/oracle.py`](../tools/oracle.py)) reuses NetProof's
  evaluators. A bug in how a check reads router output would be shared.
- Nine cases, written by the project that the older answers belong to. The cases come
  from failures that were found, not from a systematic search.
- Rollout order (the intermediate states of a device-by-device change) has no case yet.

Porting the cases to [netlab](https://netlab.tools/) topologies, for other platforms, is
the obvious next step. It hasn't been done.
