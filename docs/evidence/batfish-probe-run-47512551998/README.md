# Batfish evaluation probe (D27)

Raw output of [`scripts/batfish_probe.py`](../../../scripts/batfish_probe.py) from
[run 47512551998](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47512551998)
(`batfish/allinone@sha256:54cb0ed9…`, pybatfish 2026.9.17.3748). An experiment, not part
of verification: nothing here decides a verdict.

Question: does border's export policy permit **any** input route other than
`203.0.113.0/24`? (`searchRoutePolicies`, action permit, `complementPrefix=True`). This
covers every possible route, not only the routes that exist in the twin.

| Variant (border's config plus one change) | Twin verdict | Batfish: leak found | Example input it found |
|---|---|---|---|
| baseline | (compliant) | no | |
| 02 catch-all `permit 20` | BLOCK | **yes** | `10.0.0.0/8` |
| 07 prepend route-map without `match` | BLOCK | **yes** | `10.0.0.0/8` |
| 07 as repaired in PR #1 (`match PUBLIC`) | PASS | no | |
| 14 deaggregate (`permit 203.0.113.0/25`) | BLOCK | **yes** | `203.0.113.0/25` |
| gap: permit `10.0.0.0/8 le 32` towards isp-a | **PASS** (no such route in the twin) | **yes** | `10.0.0.0/8` |

The results were the same for both input formats:
- `frr-conf-as-is`: Batfish detected it as `CISCO_IOS`, `PARTIALLY_UNRECOGNIZED`. The OSPF
  lines were unrecognised, and a blackhole static route was dropped with a red-flag
  warning. Prefix-lists and route-maps parsed.
- `cumulus-concatenated` (hostname + interfaces + ports.conf + frr.conf):
  `CUMULUS_CONCATENATED`, with one unrecognised line (`default-information originate`).

What this does **not** show: OSPF, EVPN or the fabric (not tested). Import policies.
BGP session or multi-router behaviour. Whether Batfish's FRR model matches FRR on
constructs this config doesn't use.

The first run, [47511853401](https://github.com/ambativachan8-cmyk/netproof/actions/runs/47511853401),
asked an invalid question (a `!` negation in the prefix constraint, which Batfish rejected
for every variant). The probe was fixed and re-run. Only the second run's output is here.
