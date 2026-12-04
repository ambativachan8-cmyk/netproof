# Proposals

Change proposals from people or AI agents, submitted as pull requests that add a YAML file
here, in the same format as `changes/`. The `proposal` workflow verifies each one in the live
twin, using the verifier, intent and twin from the base branch, and attests the evidence.

A green check is evidence for a human reviewer, not an authorization. To authorize, a human
runs `netproof approve` on the attested evidence and the deployment side runs
`netproof authorize` (see SECURITY.md).
