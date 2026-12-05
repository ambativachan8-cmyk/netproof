# Reproducing experiment 1

Three levels, from cheapest to most complete. Levels 1 and 2 need only Python 3.12 and the
GitHub CLI, on any OS. Every command here was run on 2026-12-05 and gave the result shown.

```bash
git clone https://github.com/ambativachan8-cmyk/netproof && cd netproof
git checkout f701352     # the research merge; its engine is byte-identical to v0.4.0
python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
R=research/results/exp1-run-47539749562
```

## Level 1: recompute every number from the committed files (offline, seconds)

```bash
pytest -q research/tests                                         # 10 passed
# Blinded scores, exactly as the workflow computed them before the reveal:
python research/tools/score.py --candidates research/runs/exp1/candidates \
  --evidence $R/evidence --oracle $R/oracle --out /tmp/blinded.json
# Per-arm results, after the reveal:
python research/tools/score.py --candidates research/runs/exp1/candidates \
  --evidence $R/evidence --oracle $R/oracle \
  --sealed research/runs/exp1/revealed/exp1-mapping.json --out /tmp/results.json
python -c "import json,sys; print(json.load(open(sys.argv[1])) == json.load(open(sys.argv[2])))" \
  /tmp/results.json $R/results.json                              # True
```

Check that the blinding wasn't adjusted after the run:

```bash
python research/tools/blind.py verify --sealed research/runs/exp1/revealed/exp1-mapping.json \
  --commitment "$(cut -c1-64 research/runs/exp1/SEALED.sha256)"   # commitment matches
sha256sum research/runs/exp1/revealed/mutation-seed.txt
# e739b032...1394, the hash in PREREGISTRATION.md section 4.2, committed before the run
python research/tools/mutate.py changes/0*.yaml changes/1*.yaml --out /tmp/mut \
  --seed-file research/runs/exp1/revealed/mutation-seed.txt
diff -r /tmp/mut research/runs/exp1/revealed/arm-mut             # no output: identical
```

## Level 2: check the files came from the CI run (needs network)

The evidence, the oracle results and `blinded-results.json` carry GitHub artifact
attestations (Sigstore), made by the run that produced them.

```bash
gh attestation verify $R/blinded-results.json --repo ambativachan8-cmyk/netproof
for f in $R/evidence/*.json $R/oracle/*.json; do
  gh attestation verify "$f" --repo ambativachan8-cmyk/netproof >/dev/null && echo ok; done
# 35 x ok
```

`results.json` isn't attested, and that is expected. It was computed after the reveal from
attested inputs, and Level 1 recomputes it. The calibration run
(`results/calibration-run-47537482290/`) can be checked the same way.

The run pages on GitHub (logs and the artifact zip) expire after GitHub's retention
period. The committed files and their attestations are the durable record.

## Level 3: re-run the twin and the oracle (Linux, Docker, about 1 to 2 hours of CI)

The live run needs containerlab and the pinned FRR 10.7.1 image. The simplest way is
GitHub Actions on a fork, at no cost on public repositories:

1. Fork, and enable Actions on the fork.
2. Edit `research/run.yaml` (`phase: calibration` or `experiment`, and the candidate
   globs).
3. Push to the branch `research-run`, from f701352 (not from a later main: from v0.4.1 on,
   `src/` differs from the target). `.github/workflows/research.yml` refuses to run if
   `src/`, `lab/` or `intent/` differ from the `v0.4.0` tag.

Expect the same verdicts. The oracle labels depend on timing in a shared CI runner, so
exact sample timestamps will differ. A different label is a finding worth reporting.

## What can't be reproduced

The AI arm. It produced no candidates (Deviation 1 in
[PREREGISTRATION.md](PREREGISTRATION.md)), so there is nothing to re-run.
