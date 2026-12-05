# v0.4.1 candidate on the live edge twin: run 47546536096

[Run 47546536096](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47546536096),
`workflow_dispatch` of `ci.yml` on `maint/v0.4.1-apply-refusal` at 1017836. All five jobs
passed. These are the `twin-evidence` artifact files, unchanged.

- **20/20 verdicts match `changes/expected.yaml`.** Scenarios 01-18 have the same verdicts
  as under v0.4.0 (4 PASS, 12 BLOCK, 2 INCONCLUSIVE).
- **19** (prefix-list `le 0` on a /12): BLOCK on `apply/frr-apply-border` with "Invalid
  prefix range". The running config changed on no device: mgmtd rejected the whole commit,
  route-map lines included.
- **20** (r1 removes a key it doesn't have): BLOCK on `apply/frr-apply-r1` with "Key 1 does
  not exist". border was applied first. r1 is partly applied: MD5 authentication is on and
  there is no key. Both match the hand prediction written before the run.

Both changes came out INCONCLUSIVE (`lab/lab-execution`) under v0.4.0, in research run
47539749562.
