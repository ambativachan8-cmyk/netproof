# LinkedIn launch post (2026-12-07)

Posted from Vachan Ambati's personal profile as a document post with
`carousel/out/NetProof-launch-carousel.pdf`. Document title: `NetProof: can we prove an AI network change should ship?`

## Caption

AI can now write router configuration. I wanted to know what it would take to trust it.

I built NetProof, an open-source verification gate for network changes. Every proposed change, from an AI agent or an engineer, is applied to a disposable live twin of real FRRouting routers, checked against intent a human wrote, and released only with a signed, single-use human approval. Model text never reaches a verdict, and nothing is applied to a real network.

What the evidence showed, in public CI:
• A one-line OSPF cost change kept every ping green and still moved traffic onto the backup link. 16 of 17 checks passed. The path check blocked it.
• Attacking my own verifier exposed false PASS verdicts caused by protocol timers. A check is only as good as how long it watches.
• 0 false PASS across 30 mutated changes, confirmed by a slower oracle. That is robustness, not proof.
• Approvals already accept hybrid post-quantum SSH signatures (ML-DSA-44 + Ed25519). Evidence attestation is not post-quantum yet.

Limits: FRR only, small synthetic twins, about two minutes per change.

Code, evidence and reproduction steps: https://github.com/ambativachan8-cmyk/netproof

I'd value critique from network and security engineers. I'm also open to roles in network automation, NetDevOps and agentic AI for infrastructure.

#NetworkAutomation #NetDevOps #AgenticAI

## Published

- URL: https://www.linkedin.com/feed/update/urn:li:activity:7535421349436125184/
- Published 2026-12-07 from the personal profile, visibility "Anyone". Checked after publishing:
  caption, hashtags, repository link and the 7-page document all present.
