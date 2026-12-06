# Launch material (2026-12-07)

The public launch of the released v0.4.0 foundation. No engine code changed for it.

| File | What |
|---|---|
| [carousel/slides.html](carousel/slides.html) | Editable source, 7 portrait pages (1080×1350) |
| [carousel/out/NetProof-launch-carousel.pdf](carousel/out/NetProof-launch-carousel.pdf) | The PDF uploaded to LinkedIn |
| `carousel/out/slide-NN.png` | Page renders, for previews |
| [POST.md](POST.md) | Caption and the published link |
| [CLAIMS.md](CLAIMS.md) | Source for every claim in the carousel and caption |

The story, in one line per page: pings can be green while the network is wrong; NetProof
puts a live twin, human-owned intent and a signed human approval between a proposal and a
network; attacking our own verifier showed that a check is only as good as how long it
watches; the evidence, with what it doesn't show; approvals are crypto-agile, though not
post-quantum end to end; the repository and its limits.

## Render

The pages are HTML. They were rendered with Playwright (Chromium) by a small script that
also fails on text overflow, text under 28 px and pages over 140 words:

```bash
node render.mjs docs/launch/carousel   # writes out/*.png and out/carousel.pdf
```

To edit, change `slides.html`, re-render, and update `CLAIMS.md` for any new number.
