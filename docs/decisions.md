# Design decisions

Short records of the decisions that shape NetProof, including the ideas we rejected.
Newest last. Each one says what we gave up.

## D1. The live twin is the authority, not a model of the network
Verdicts come from routing state observed on real FRR 10.7.1 routers after the change is
applied: BGP session state, the prefixes each ISP actually received, hop-by-hop FIB lookups,
and pings. Nothing is predicted from a model of the configuration.
*Why:* this is what "it works on the router" means, and it catches behaviour that config
analysis can miss: RFC 8212 defaults, implicit denies, OSPF SPF tie-breaks, convergence.
*Gave up:* exhaustiveness. A twin only exercises the routes and flows that exist in it (see D3).

## D2. Batfish deferred from Lite
Batfish's FRR support is weaker than its IOS/EOS/Junos support, and our earlier private
prototype already had a Batfish-plus-IOS static verifier. Lite proves the live path first.
*Planned:* Batfish as an exhaustive static pre-gate (searchRoutePolicies over all
announcements) in a later increment, if it parses this FRR config without warnings.

## D3. Known coverage gap: a leak needs a route to leak
A leak shows up only if the twin's BGP table holds a route that the faulty policy would
export. The ISP simulators send real routes (a default route plus one /24 each) so transit
leaks are observable, but a policy that would leak a prefix nobody announces passes
unnoticed. Mitigations, in order: more representative announcements in the twin; Batfish
symbolic analysis (D2).

## D4. FRR's own parser is the syntax gate
`vtysh --dryrun --inputfile` validates a change with the same parser the router uses, so
NetProof never parses FRR syntax itself.

## D5. Changes are incremental snippets, applied to a fresh baseline every time
A change is FRR config applied on top of the running baseline, the way an engineer applies a
change in a maintenance window. Every verification deploys a fresh twin and must first prove
the baseline is healthy. *Gave up:* speed (about 1 to 2 minutes per change) in exchange for
results that can be attributed to the change.

## D6. Policy gate before the lab, outcome checks after
Scope rules (managed devices only, blast radius, a statement allowlist, the protected
management interface) are checked before anything runs. This stops changes that would "fix"
a check by editing the observer (an ISP router) or that touch out-of-scope config.

## D7. Convergence is detected, not assumed
After applying, NetProof runs `clear bgp * soft`, waits at least 8 seconds, then polls until
the control-plane signature is unchanged for three polls in a row (timeout means
INCONCLUSIVE). A fixed sleep would risk a false PASS: reading state before the leak
propagates.

## D8. The model is an untrusted proposer
LLM output is parsed into a change document (title, rationale, devices) and goes through
exactly the same policy gate and twin as a human change. Any other fields (for example
`"verdict": "PASS"`) are ignored. Ticket text and device output reach the model wrapped in
`<untrusted>` tags. That is defence in depth, not the control: the control is that the model
has no path to a verdict, no credentials and no apply tool.

## D9. LLM provider: any OpenAI-compatible endpoint; in CI, a local open-weights model
The client is about 50 lines of stdlib code, so any OpenAI-compatible endpoint works through
`NETPROOF_LLM_BASE_URL`, `NETPROOF_LLM_MODEL` and `NETPROOF_LLM_TOKEN`. No vendor SDK.

The first choice was GitHub Models: free, and no new secret (`GITHUB_TOKEN` with
`models: read`). It didn't work. On 2026-12-04 `https://models.github.ai/inference/chat/completions`
answered every request, authenticated or not, with HTTP 200, `text/plain`, body `OK`
(ai-repair run 47348712283). The repair loop failed closed: the original BLOCK stood, and all
three attempts were recorded as `no-usable-proposal`. I had first concluded the endpoint
worked because I checked only the status code. Lesson: validate the response body, not just
the status. The client now reports a non-JSON reply with its content type and first bytes.

`ai-repair.yml` now defaults to Ollama (MIT, pinned release, sha256-verified) serving an
open-weights model inside the runner. No key, no cost, and the prompts never leave the
runner. A small CPU model is slower and weaker than a hosted frontier model. That's
acceptable because the twin, not the model, decides. A weak model shows up as
`no-verified-fix`, never as a wrong PASS. GitHub Models stays selectable (`provider` input).

## D10. MCP server exposes verify, never apply
Tools: `get_intent`, `list_example_changes`, `check_policy_only`, `verify_change`,
`get_evidence`. Without a live twin, `verify_change` returns INCONCLUSIVE rather than a
policy-only PASS.

## D11. Fail closed everywhere
PASS needs at least one check, zero failures and zero errors. Any definite failure means
BLOCK. Lab errors, an unhealthy baseline, non-convergence or a missing twin mean INCONCLUSIVE.

## D12. The management network must not carry routed traffic
Debugging the first twin run showed that containerlab gives every node a kernel default route
out of `eth0` (the management network, admin distance 0). It beat the OSPF and BGP defaults,
so routed traffic was handed to the management network. OSPF, BGP and the exports all looked
healthy. Only forwarding was wrong: the baseline never became intent-compliant, so every
verification timed out as INCONCLUSIVE rather than passing, and a raw state dump
(`lab-smoke.yml`) showed `K>* 0.0.0.0/0 via 172.20.20.1, eth0` as the selected route on r1. The
routers now delete that route at deploy time, the lab equivalent of a management VRF. Two
lessons: check forwarding, not just protocol state, and let fail-closed timeouts surface
lab faults instead of masking them.
