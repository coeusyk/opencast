# OpenCast Schemas

The dataset is frozen, so these files no longer change. Nothing below is collected or updated any more.

This document is the release contract for **pipeline-generated CSV/JSON artifacts**. If one of these schemas changes, update the owning module and the dashboard or CI consumer that reads it.

> **Dashboard data contract:** Per-opening and per-family shapes consumed by the static dashboard (`assets/openings_data.json` and client-side aggregations) are documented in [`opencast-spec.yaml`](opencast-spec.yaml) (OpenAPI 3.1). Update that file when `data_access.py` changes serialized dashboard fields — not this document.

## CSV Artifacts

| Artifact | Owner | Required Columns | Notes |
|---|---|---|---|
| `data/processed/openings_ts.csv` | `src/ingest.py` | `month, eco, opening_name, rating_bracket, white, draws, black, total, white_win_rate, low_confidence` | One row per ECO-month. Rows below the configured minimum monthly game count are excluded. |
| `data/processed/month_quality.csv` | `src/data_quality.py` | `month, status, reasons, basis, openings, openings_expected, stored_games, public_rated_games, volume_ratio, opening_ratio` | One row per closed calendar month from the first stored one. `status` is `accepted`, `suspected_partial`, `unverified` or `missing`. Rules and limits: ARCHITECTURE.md, "Data-quality contract". Stages that model or pool months must read their rows through `accepted_only()`. |
| `data/reference/lichess_rated_games.csv` | `src/data_quality.py` | `month, rated_games` | All rated standard games on Lichess per month, from `database.lichess.org/standard/counts.txt`. Committed so that the checks run offline. |
| `data/output/move_stats.csv` | `src/move_stats.py` | `eco, month, uci, san, games, white_win_rate, share_of_games, delta_share_12m, delta_wr_12m, delta_wr_12m_se` | One row per ECO-month-move, accepted months only. Not committed: rebuild it from `data/raw/` with `python -m src.move_stats`. The changes compare the same calendar month a year earlier. They are blank when that month is not accepted or the move is not among the (at most 12) moves Lichess listed in it. `delta_wr_12m` and its standard error also need 100 games with the move in both months. |
| `data/output/forecasts.csv` | `src/timeseries.py` | `eco, opening_name, month, actual, forecast, lower_ci, upper_ci, is_forecast, structural_break, model_tier, forecast_quality, model_tier_override, model_name` | Research output. The dashboard reads only the rows with `is_forecast = False`, for the observed series and the detected breaks. Historical rows keep `actual`; forecast rows keep the interval columns. Accepted months only. Months in between that are left out have no row, and `model_tier_override` is then `gaps_mean`. |
| `data/output/engine_delta.csv` | `src/engine_delta.py` | `eco, opening_name, engine_cp, engine_reference_score, human_win_rate, human_draw_rate, human_loss_rate, human_expected_score, human_games, delta, interpretation, engine, schema_version` | Tier-1 only, from White's side. Openings with malformed moves or no human games have no row. `delta` is `human_expected_score - engine_reference_score` as a fraction. Definitions and limits: ARCHITECTURE.md, "Engine-human comparison contract". Readers must use `read_engine_delta()`, which refuses any other `schema_version`. |
| `data/output/model_eval_summary.csv` | `src/model_eval.py` | `eco, model_name, horizon, mae_pp, rmse_pp, coverage_95, n_samples` | Offline evaluation output for Track 1 model selection. |
| `data/output/model_selection.csv` | `src/model_selection.py` | `eco, model_tier, recommended_model, confidence, mae_pp, coverage_95, reason` | Audit artifact for model-choice decisions and fallback rationale. |

## JSON Artifacts

| Artifact | Owner | Required Shape | Notes |
|---|---|---|---|
| `data/raw/{group}/{ECO}.json` | `fetcher/` | `{eco, months: {YYYY-MM: <Lichess answer>}, _meta: {collected: {YYYY-MM: {collected_at, checked_at, games, rating, speed, source}}, skipped_months: {YYYY-MM: {reason, checked_at}}}}` | One file per opening, gitignored. A month holds the Lichess answer as received, with `white`, `draws` and `black` as whole numbers. `collected_at` and `checked_at` are RFC 3339 UTC. When a refresh keeps the stored copy, only `checked_at` and `checked_games` change. `reason` is `zero_games` or `below_min_games` and is written only for months without stored data; older files hold a plain string instead, and readers must accept both. A skip note never stops a later request. |
| `data/output/model_choice.json` | `src/model_selection.py` | `{eco: {tier, model}}` | Per-ECO offline model choice. |
| `data/output/interval_calibration.json` | `src/model_selection.py` | `{model_name: {horizon: scale_factor}}` | Per-model, per-horizon interval-width calibration. |
| `findings/findings.json` | `src/report.py` | `{schema_version, generated_at, latest_observed_month, latest_accepted_month, data_completeness, headline, panels}` | `latest_observed_month` replaced `month`, which held the date of the run. `latest_accepted_month` is the newest month used. `data_completeness` is the status of the newest observed month. |
| `data/opening_lines.json` | hand-maintained | `{eco: {lines: [{id, name, starting_fen, moves_san}]}}` | Curated opening lines for the interactive board. |
## Schema Version

`schema_version` covers the analytical meaning of the engine-human fields and equals `info.version` in `opencast-spec.yaml`. Version 2.0.0 changed how `delta` is calculated, so a delta from an unmarked (version 1) artifact is not comparable with a current one. Version 2.1.0 added the fields that keep observed and accepted months apart. Minor versions only add fields, and the opening page accepts every 2.x record. The final release removed `forecast`, `forecast_quality` and `model_name` without a new major version, because no 2.x record had been published before. Any further change to the meaning of a published field needs a new major version, in `src/expected_score.py` and the spec together.

## Operational Rules

- Generated files should fail fast when required columns are missing.
- New schema fields must be added in the owning producer first, then documented here, then consumed by downstream code.
- If a stage cannot finish for one ECO, it should log the failure and continue with the remaining openings rather than aborting the whole pipeline.
