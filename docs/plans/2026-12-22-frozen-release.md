# Frozen release

**Goal:** Leave OpenCast behind as a correct historical resource that can be rebuilt offline and needs no upkeep.

**Approval:** the owner accepted the closure on 2026-12-22, after a review found no use for further development. Authorized: preparing and pushing one closing branch and opening its pull request. Each of these needs a separate decision: merging, deploying, archiving the repository, deleting branches, closing the superseded pull requests, and any authenticated Lichess request.

**Base:** the branch of #63 (`e187559`), which already contains #60, #61 and #62, merged with `main` at `343db41`.

## Decisions

| Topic | Decision and reason |
|---|---|
| Target branch | `main`. Only `main` can deploy, and the raw data there has the same months and counts as on this branch. A pull request to `develop` would add 280 raw files to the diff without any change in their data. |
| Conflicts with `main` | Seven files conflicted, all generated: `openings_data.json`, `engine.html`, `families.html`, `index.html`, `long_tail_stats.csv`, `findings.json` and `findings.md`. They were built again from the merged sources. |
| Forecasts | Removed from the site, its data file and the findings. The research code and its last output stay in the repository. |
| Contract version | Stays at 2.1.0. No 2.x record was ever published, and a new number would require running Stockfish 16 again for all openings without changing a result. |
| Freeze | One setting, `frozen_on` in `config.json`. It stops all fetching and fixes the reference date of the completeness checks and of the 48-month window. |
| `update.yml` | Deleted. It needs a token and has no purpose for a frozen dataset. |
| Dependencies | Pinned in `requirements.lock` to the versions the release was tested with. `requirements.txt` keeps the open ranges. |
| plotly.js | Vendored (2.35.2, basic build), because the page loaded it from an external server. |

Four faults were found on the way and fixed, because they would have been published:

- On 14 of the 53 openings with a trend, the dashed line sloped against its own label. It was fitted to all months, while the label describes the last ones.
- The families comparison chart was meant to show 24 months and showed 5.
- The families page was wider than a phone screen.
- The figure labelled "Weighted Avg Win Rate" on that page is a plain mean over the families. It is now called "Mean Family Win Rate".

## Superseded pull requests

This branch contains every commit of #60, #61, #62 and #63. After it is merged into `main` with a merge commit, `develop` can be fast-forwarded to `main`. GitHub then marks the four pull requests as merged, because their commits are in their base branch. A squash merge would lose that link, and they would have to be closed by hand with a reference to this one.

## Known gaps left open

- April and May 2026 are stored incomplete, and June to November 2026 are missing. The repair would take about 2,240 authenticated requests.
- The reference curve is not calibrated for 2000-rated blitz. The deltas have not been tested against any measure of difficulty.
- The scan for breaks is not corrected for trying many months. It reported a break in 221 of 2,000 simulated series without one.
- Three pairs of catalog entries are the same position (B10/B12, C20/C30, D70/D80), so one position can appear under two codes.
- `model_choice.json` is older than the rule in `src/model_selection.py`. This affects only the unpublished forecasts.
- The web fonts come from external servers. Without them the pages use system fonts.

## Verification

- **Offline rebuild:** a copy of the repository without its derived files was rebuilt with `python main.py` in a network namespace without any connection, with fetching switched on and a dummy token set. It took 10 seconds. The four derived tables and the whole site were byte-identical to the committed ones.
- **Data:** the 280 raw files have the same `months` on `main`, on #63 and on this branch. The 498 records of `openings_data.json` differ from #63 only by the three removed fields and the rewritten text of the 280 openings with data.
- **Tests:** see the pull request for the final counts of the Python and Rust suites.
- **Browser:** all pages were opened at 1440 and 390 pixels, with six openings that cover every tier and the case without data. There were no script errors, failed requests or horizontal overflow. No chart goes past March 2026.

## Remaining steps for the owner

1. Merge the closing pull request into `main` with a merge commit.
2. Run "Deploy Dashboard" on `main` and check the live site. Until then it shows the old, wrong engine comparison.
3. Fast-forward `develop` to `main` and delete the merged branches.
4. Delete the repository secrets, which nothing uses any more.
5. Archive the repository last. An archived repository is read-only, so a later correction would need it to be unarchived first.
