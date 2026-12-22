# Issue and pull request drafts

Local drafts. Nothing here has been filed. The repository had no open issues on 2026-12-15, so none of these duplicates an existing one.

## Issues for this batch

### Openings table loses filters on back and renders URL state as HTML

Returning from a detail page to the openings table drops the class, tier, confidence and sort settings. The filter state is added to the link without encoding, so everything after the first `&` is lost.

The same code puts `window.location.hash` inside inline event handlers and opening names inside `innerHTML`. No working exploit was found on the live page, because the hash is rewritten through `URLSearchParams` right before the rows are drawn. With that rewrite disabled, hostile hashes do execute. The protection is accidental and any refactoring could remove it.

Done when rows are built without HTML strings, filters survive the round trip, and browser tests cover both.

### Engine-human delta has the wrong sign for openings that end on Black's turn

`Stockfish()` reports scores for the side to move unless `turn_perspective=False` is passed. 103 of the 216 evaluated openings end on Black's turn. E98 was the site's top result at +8.52 pp and is +1.08 pp once corrected.

Two more problems affect every opening. The human side was a win rate that ignores draws, compared with a number on an expected-score scale. The overview chart drew a different curve from the one used in the calculation.

Done when one documented definition is used by the pipeline, charts and reports, old artifacts cannot be read under the new meaning, and tests cover both sides to move.

## Issues for the next batches

### Monthly fetch fails, and incomplete months are never repaired

The August and September 2026 runs failed during the fetch step and the workflow is now disabled for inactivity. The fetcher has no retry, timeout or handling of `Retry-After`. It also skips any month it already has, so April and May 2026 are stuck at about half and a third of the usual games. June 2026 is recorded as having none.

Done when transient errors are retried, recent months are fetched again until their volume settles, skipped months are handled the same way in the workflow and the fetcher, and `data_completeness` reports a checked status instead of `unverified`. Needs a valid `LICHESS_TOKEN`.

### Deployment drops the move-level trend drivers

`deploy.yml` rebuilds the dashboard without `move_stats.csv`, which is not committed. Every deployed opening then has an empty `lines_driving_trend`. Deploying the site that `update.yml` already built would fix this and remove a duplicate build.

### Opening narratives need a working provider or a deterministic replacement

`report.yml` passes `GEMINI_API_KEY`, but `report.py` reads `GROQ_API_KEY`, so no narrative has been written since May 2026. Those narratives are now withheld because they quote the old delta. Opening pages have no analysis text until this is decided.

### Forecast evaluation scores the wrong months

`model_eval.py` is one step off, so errors reported for one, two and three months ahead belong to two, three and four. The evaluated models also differ from the ones that run in production. The structural-break scan does not correct for testing many months, and the Engine page still says breaks "often mark when a new engine line entered widespread human play", which nothing supports.

## Pull requests

Both go to `develop`. Merging `main` into `develop` first is clean: the result is identical to `main`.

1. **Build openings rows as DOM nodes and keep filters on back** (commit `9845044`). It also applies to `main` on its own, where its 11 tests pass, if it should be released first.
2. **Correct and define the engine-human comparison** (`e100ab2` code, `f95545a` regenerated data, then the review follow-ups, which contain both). Merge these together: the new dashboard refuses the old CSV, so the code alone does not build.
