# M1: Engine-Human Comparison Contract and Openings Navigation Fix

**Goal:** Correct the engine-human comparison, give it one explicit contract shared by pipeline, dashboard, reports and docs, and make URL state on the openings table safe.

**Architecture:** A small module, `src/expected_score.py`, owns the only centipawn-to-score formula and the only human expected-score calculation. `engine_delta.py` and `charts.py` both import it. Renamed CSV and JSON fields make an old artifact fail loudly instead of being read under the new meaning.

**Base:** `origin/develop` at `3f5809e`. Task 1 is on `fix/openings-navigation` (#58), tasks 2 to 8 are on `fix/engine-human-comparison` (#59). The two branches are independent and share only the test workflow.

**Approved revision and approval reference:** this revision, approved by the owner on 2026-12-15: Lichess curve, neutral wording with rankings kept, renamed fields without a deprecation period, and local commits on the fix branch. No push or pull request is authorized. Refined by the owner the same day: the engine quantity is named `engine_reference_score`, artifacts carry a schema version, and the latest observed month is reported separately from completeness. After the local work the owner accepted the result in principle, asked for the release preparation recorded under "Progress and verification", and authorized issues, pushes and the two pull requests to `develop`. Merging, deployment, scheduled runs and authenticated Lichess requests are not authorized.

## Evidence behind the decisions

Measured on the 216 Tier-1 openings at depth 20, with Stockfish 16 (reported by the Ubuntu-packaged binary on the development machine) and Stockfish 18, using `chess.engine` as an independent reader of the engine. These are the exploratory figures the decisions were based on. The pipeline's own results differ slightly and replace them: E98 is +1.08 pp, D09 is -1.79 pp, the correlation between human and engine score is -0.16, the engine term explains 63% of the variance, and the mean delta for the three curves is -0.03, -0.97 and -2.60 pp. `ARCHITECTURE.md` uses the pipeline's figures.

| Question | Result |
|---|---|
| Is the published evaluation from the wrong side? | Yes, for all 103 Black-to-move openings. Their published `engine_cp` is within 6.9 cp of the side-to-move score on average, and correlates at -0.95 with the White-perspective score. |
| Do rankings change? | Spearman correlation between published and corrected delta is 0.63. E98 goes from +8.52 pp (ranked first) to about +1.2 pp. D09 goes from +6.06 pp to about -0.6 pp. |
| Does sampling error matter? | Barely. The median standard error of human expected score is 0.10 pp, with at least 40,782 games per opening. |
| Do the partial months 2026-04 and 2026-05 matter here? | Barely. Dropping them moves human expected score by at most 0.065 pp. |
| Does the curve matter? | Rankings: little (0.985 and 0.984 against the other two logistic slopes). Magnitudes: a lot. The mean delta is -0.16, -1.15 or -2.89 pp depending on slope. |
| Does the engine version matter? | Yes. Stockfish 16 and 18 differ by a median of 0.55 pp and at most 3.59 pp. About 10% of the plus or minus 4 pp labels change. |
| Does human score follow the engine score? | No. The correlation is -0.13. The engine term alone explains 62% of the variance in delta. |
| Are engine WDL estimates a usable reference? | Not for this population. The engine expects draws in 92% of these positions and humans draw 5.6%. A44 would read -41 pp. |

## Contract

All values are from White's perspective.

- `engine_cp`: Stockfish centipawns at depth 20, positive when White is better. A forced mate is stored as 10000 or -10000.
- `engine_reference_score`: `1 / (1 + exp(-0.00368208 * cp))` with `cp` limited to plus or minus 1000, following the Lichess winning-chances curve. The change that introduced the coefficient (lichess-org/lila pull request 11148, July 2022) states that it was fitted on 75,000 positions from rapid games rated 2300 and above, and that the fitted value moves towards 0.002 as ratings fall. It is a heuristic reference and not a prediction calibrated for 2000-rated blitz, so it is called a reference score and never an expected score.
- `human_win_rate`, `human_draw_rate`, `human_loss_rate`: White's results divided by games, pooled over all tracked months.
- `human_expected_score`: `(wins + 0.5 * draws) / games`, pooled the same way. Months with more games therefore count for more.
- `delta`: `human_expected_score - engine_reference_score`, stored as a fraction and shown in percentage points.
- `schema_version`: `2.0.0`, written into every CSV row, every opening record, `findings.json` and `narratives.json`. Version 1 had no marker and computed `delta` as an unweighted win rate minus a 1/400 logistic of the mover's score. The two versions of `delta` must never be mixed or compared.
- `latest_observed_month`: the newest month with any observations. It says nothing about completeness, which is reported separately as `data_completeness: "unverified"` until the pipeline can check it. May 2026 is observed, not verified as complete.
- No human games means no row, and `null` in the dashboard JSON. It never means zero.
- Delta is a heuristic gap. It does not measure difficulty, practicality or how often an opening is misplayed. "Practicality" has no definition in OpenCast yet, and nothing may be published under that name until it does.

## Compatibility

| Old | New | Reason |
|---|---|---|
| `p_engine` | `engine_reference_score` | It was never a win probability. |
| `human_win_rate_2000` (CSV) | `human_win_rate`, plus draw, loss and expected-score columns | Now pooled over games. The old unweighted mean differs by at most 0.14 pp. |
| `delta` | `delta` (same sign and unit, corrected operands) | Every consumer wants the same quantity. |
| `engine_cp` | `engine_cp` (perspective now fixed and documented) | The documented meaning never changed, only the bug. |
| `month` in `findings.json` | `latest_observed_month` and `data_completeness` | The old value was the date of the run, not of the data. |

`opencast-spec.yaml` moves to 2.0.0. All known consumers are in this repository. Reading an `engine_delta.csv` without the new columns raises an error.

## Tasks

Every task is test first. Run one file with `.venv/bin/python -m pytest tests/<file> -q`.

- [x] **1. Openings table navigation** (`src/dashboard/pages/openings.py`, `tests/test_openings_navigation.py`, `requirements-dev.txt`). Independent of everything below and can be released alone.
- [x] **2. Shared formulas.** Create `src/expected_score.py` with `engine_reference_score(cp: float) -> float`, the `SCHEMA_VERSION` constant and `human_score_summary(ts: pd.DataFrame) -> pd.DataFrame` (indexed by `eco`). `tests/test_expected_score.py` checks hand-worked values: cp 0 gives 0.5; cp 100 gives 0.5910; scores for cp and -cp sum to 1; mate equals the 1000 cp limit; 10 wins, 20 draws and 70 losses give 0.20; months of 900 and 100 games are weighted 9 to 1; an opening with zero games is absent.
- [x] **3. Engine stage.** `src/engine_delta.py` uses `turn_perspective=False` and the Task 2 functions, and records the engine version. `tests/test_engine_delta.py` covers White-to-move and Black-to-move positions with a fake engine that honours `turn_perspective`, the sign and unit of delta, openings without human data, and the CSV columns. One test runs the real Stockfish binary at low depth on a position and its colour-mirrored twin and expects opposite signs. It is skipped when no binary exists.
- [x] **4. Dashboard.** `charts.py` draws the reference curve with the Task 2 function. `data_access.py`, `builder.py`, `overview.py`, `engine.py`, `families.py` and `opening.js` use the new fields and neutral wording. `tests/test_dashboard_contract.py` checks that the chart curve equals the pipeline value at several cp, that the panels contain data, that the serialized JSON matches `opencast-spec.yaml`, and that an old-format CSV is rejected.
- [x] **5. Reports and narratives.** `report.py` takes its month from the data and not from the clock, uses neutral wording, and stamps `narratives.json` with the contract version. Narratives without the current stamp are neither shown nor merged. `tests/test_report.py` covers the month, the stamp and the absence of the retired claims.
- [x] **6. Documentation.** Extend `ARCHITECTURE.md` (contract and decision), `SCHEMAS.md` (columns), `READING_OPENCAST.md` (interpretation), `opencast-spec.yaml` (2.0.0) and the affected lines of `README.md`.
- [x] **7. Regenerate** engine delta, findings and dashboard from the existing data, with Stockfish 16 and with `GROQ_API_KEY` empty. Do not rerun ingest or forecasting. Record the before and after rankings.
- [x] **8. Final check.** Full test run, browser check of the built site, one independent read-only review, then fixes.

## Delivery boundaries

Two pull requests to `develop`. No merge, deployment, pipeline run, authenticated Lichess request or LLM call.

## Outside this plan

Fetcher retries, partial-month repair, move-level drivers in deployment, forecast evaluation, duplicate catalog entries (C20/C30 and D70/D80 produce identical rows), unified delta thresholds, and any redesign.

## Progress and verification

- Task 1: 11 browser tests pass. Before the change 8 failed and 3 passed. The 3 that passed are the hostile-URL cases on the page as shipped, where rewriting the hash already neutralised the payload. The commit also applies to `main` alone, and its tests pass there.
- Tasks 2 to 6: done test first. The 49 tests on this branch pass on Python 3.12 locally and in CI, including one check against the real Stockfish 16 binary. #58 has 11 tests. A trial merge of both branches passed all 60.
- Task 7: done with Stockfish 16. Spearman correlation between old and new delta is 0.64. 100 of 103 Black-to-move evaluations changed sign and no White-to-move evaluation did. All 498 dashboard records validate against `opencast-spec.yaml`. Trend and move fields differ from the previous build only by floating-point rounding (at most 2e-14).
- Task 8: all pages were opened at 1280 and 390 pixels without script errors. One independent read-only review returned nine findings. Eight are fixed. Two of them were completed during release preparation: the latest observed month is read from the processed observations, and the opening page hides the engine box for missing or incompatible fields, including on a cached 1.x page. One (the API key in `report.yml`) predates this work and belongs to the next milestone. The fixes were checked with tests and not reviewed a second time.
- Release preparation also found that 9 of the 216 openings end in April 2026 while their findings dated the trend to May. Each trend is now dated by its own series. The section labels (`aria-labelledby`) from the earlier overview audit are included.

**Outstanding work and next action:** owner review and merge of #58 and #59. Data restoration follows in #54 to #57.
