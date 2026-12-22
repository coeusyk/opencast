# Issues and pull requests of the first milestone

Filed on 2026-12-15. The text on GitHub is the current one. This file keeps the index, what was not filed, and corrections to the assessment documents in this folder.

## Filed

| Item | Subject | State when filed |
|---|---|---|
| #52 | Openings table loses filters on back and builds rows from HTML strings | addressed by #58 |
| #53 | Engine-human delta has the wrong sign when Black is to move | addressed by #59 |
| #54 | Monthly fetch fails on the first error and never repairs partial months | planned |
| #55 | Check the completeness of each month and publish the result | planned |
| #56 | Deployment drops the move-level trend drivers | planned |
| #57 | Deterministic explanations on opening pages | planned |
| #58 | Pull request: harden openings rows and keep filters on back | open, to `develop` |
| #59 | Pull request: correct and define the engine-human comparison | open, to `develop` |

The plan for #54 to #57 is `M2_DATA_RESTORATION_PLAN.md` in this folder.

## Not filed yet

**Forecast evaluation scores the wrong months.** `src/model_eval.py` is one step off, so errors reported for one, two and three months ahead belong to two, three and four. The evaluated models also differ from the ones that run in production. The structural-break scan does not correct for testing many months, and the Engine page still says breaks "often mark when a new engine line entered widespread human play", which nothing supports.

**The Families page is too wide on phones.** At 390 pixels it is 262 pixels wider than the screen.

## Corrections to the assessment documents

The four `OPENCAST_*.md` files are kept as they were written. These claims from the assessment were checked and are not accurate:

- **Openings page and XSS.** Unsafe construction of HTML from dynamic values was confirmed. Exploitation on the deployed page was not reproduced, because the hash is rewritten before the rows are drawn. The change in #58 is security hardening and a navigation fix.
- **Links around paragraphs on the overview.** `<a><p>` is valid HTML. The change to `<span>` is optional.
- **Win, draw and loss estimates of Stockfish as a reference.** Not suitable: they expect 92% draws in these positions, while the observed share is 5.6%.

## Uncommitted edits on `fix/overview-web-audit`

They are untouched in the original checkout. The section labels (`aria-labelledby`) are included in #59. The stat pills that start at zero and the label "Hero" were left out on purpose. The larger chart labels no longer apply, because those labels were replaced.
