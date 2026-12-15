# OpenCast — Architecture

## Project Goal

Forecast chess opening win rate trajectories using model-selected time-series forecasting, and compare observed human scores with an engine-derived reference score at 2000-rated blitz. Two differentiators over existing Lichess analytics projects:

1. **Per-opening model selection** on monthly win rate time series (ARIMA/Holt-Winters/mean/naive)
2. **Engine-human delta**: observed human expected score minus a reference score derived from Stockfish

**v0.4.0 release note (Track 1):** model selection artifacts added (`model_choice.json`, `interval_calibration.json`); current selection run chose 249 Holt-Winters and 29 mean models across 278 forecasted ECOs.

---

## Model Tier Classification

| Tier | Condition | Model |
|---|---|---|
| 1 | `avg_monthly_games ≥ 1000` AND `months_with_data ≥ 24` | Model-selected forecast (ARIMA / Holt-Winters / mean / naive) |
| 2 | `avg_monthly_games ≥ 500` AND `is_long_tail` | Model-selected trend (Holt-Winters / mean) |
| 3 | `avg_monthly_games ≥ 100` AND `is_long_tail` | Descriptive stats only |

---

## Data Flow

```
openings_catalog.csv  (498 ECO codes, tier flags)
        │
        ▼
  [scripts/temp_bootstrap_openings.py]
    batch selection (--eco-offset / --limit)
    per-ECO fetch dispatch + early-stop pruning
    tracks: bootstrap_fetch_complete, bootstrap_fetch_status
        │
        ▼
  [Rust Fetcher  fetcher v0.2.x]
    queries explorer.lichess.ovh month-by-month, retries transient errors
    stops the run on 401/403, on a 429 that persists, or after 5 failed months in a row
    never deletes a raw file
        │
        ▼
  data/raw/{ECO}.json          ← one consolidated file per ECO
    { "months": {...}, "_meta": { "collected": {...}, "skipped_months": {...} } }
        │
        ▼
  [src/ingest.py]  ── normalized DataFrame ──────────────▶  data/processed/openings_ts.csv
        │
      ├──▶ [src/move_stats.py]
      │       per-move monthly line analytics
      │       → data/output/move_stats.csv
      │
        ├──▶ [src/select_openings.py]
        │       tier classification → openings_catalog.csv (updated in-place)
        │       scripts/compute_selection_flags.py → data/selection_flags.csv
        │
        ├──▶ [src/timeseries.py]
      │       model-selected forecasting + Chow break detection
        │       → data/output/forecasts.csv
        │
        ├──▶ [src/engine_delta.py]
        │       Stockfish (UCI, depth 20) ◀── FEN after move 8 of each Tier-1 opening
        │       centipawn → engine reference score → delta
        │       → data/output/engine_delta.csv
        │
        ├──▶ [src/report.py]
        │       Groq API (llama-3.1-8b-instant) or templated fallback
        │       → findings/findings.md
        │       → findings/findings.json
        │       → findings/narratives.json  (per-ECO narrative, merged incrementally)
        │
        └──▶ [src/visualizer.py] (compatibility facade)
          delegates to src/dashboard/* package
          multi-page static site → data/output/dashboard/
```

**Key API constraint:** Lichess Explorer supports `since` and `until` as `YYYY-MM`
query params — monthly snapshots without touching multi-GB PGN dumps.

---

## File Structure

```
opencast/
│
├── fetcher/                   ← Rust binary (v0.2.x)
│   ├── src/
│   │   ├── main.rs            ← CLI entry: ECO/month loop, run summary
│   │   ├── client.rs          ← one month: request, retry, validate, store
│   │   └── models.rs          ← serde structs for API response
│   └── Cargo.toml             ← version 0.2.0
│
├── scripts/
│   ├── build_catalog.py           ← build/refresh full ECO catalog
│   ├── compute_selection_flags.py ← tier flags + pruning → selection_flags.csv
│   ├── temp_bootstrap_openings.py ← batch bootstrap fetch (--eco-offset / --limit)
│   └── migrate_raw.py             ← legacy raw format migration helper
│
├── data/
│   ├── raw/                   ← one consolidated JSON per ECO (gitignored)
│   │                             { months: {...}, _meta: { collected: {...}, skipped_months: {...} } }
│   ├── processed/
│   │   └── openings_ts.csv    ← (month, eco, opening_name, rating, white, draws, black, total)
│   ├── openings_catalog.csv   ← 498 ECO codes, tier flags, bootstrap tracking fields
│   ├── selection_flags.csv    ← per-ECO coverage/tier diagnostics
│   └── output/
│       ├── forecasts.csv      ← ARIMA / HW forecasts with confidence intervals
│       ├── move_stats.csv     ← per-move monthly share/win-rate trend metrics
│       ├── engine_delta.csv   ← human expected score vs engine reference score per opening
│       └── dashboard/         ← multi-page static site (served as GitHub Pages root)
│           ├── index.html     ← overview: headline insights + 3 panels
│           ├── openings.html  ← sortable/filterable table of all openings
│           ├── families.html  ← ECO family summary (A–E)
│           ├── opening.html   ← single per-opening template (use ?eco=B20)
│           └── assets/
│               ├── shared.css ← design tokens, nav, table, widget styles
│               └── nav.js     ← active-link highlight script
│
├── findings/
│   ├── findings.md            ← narrative findings report (auto-generated)
│   └── findings.json          ← structured findings payload (Groq or templated)
│   └── narratives.json        ← per-ECO narrative text (merged incrementally)
│
├── src/
│   ├── __init__.py
│   ├── ingest.py              ← consolidated raw JSON → openings_ts.csv
│   ├── move_stats.py          ← per-move monthly analytics → move_stats.csv
│   ├── select_openings.py     ← per-ECO tier classification → openings_catalog.csv
│   ├── timeseries.py          ← model-selected forecasting + break detection
│   ├── engine_delta.py        ← Stockfish eval → delta computation (Tier 1 only)
│   ├── report.py              ← Groq LLM → findings.md + findings.json + narratives.json
│   ├── visualizer.py          ← public compatibility facade for dashboard generation
│   ├── dashboard/
│   │   ├── __init__.py
│   │   ├── builder.py         ← orchestration entrypoint (run_visualizer)
│   │   ├── data_access.py     ← dashboard paths + loaders + serialization
│   │   ├── charts.py          ← Plotly panel builders
│   │   ├── tokens.py          ← shared dashboard design tokens
│   │   ├── shell.py           ← shared HTML shell + nav
│   │   └── pages/
│   │       ├── __init__.py
│   │       ├── overview.py    ← index.html renderer
│   │       ├── openings.py    ← openings.html renderer
│   │       ├── families.py    ← families.html renderer
│   │       └── opening_template.py ← opening.html renderer
│   └── assets/
│       ├── shared.css         ← design tokens + component styles (source)
│       ├── nav.js             ← active-nav script (source)
│       └── opening.js         ← per-opening client logic (source)
│
├── openings.json              ← seed opening definitions (legacy bootstrap input)
├── main.py                    ← orchestrator: runs all pipeline stages in order
├── requirements.txt
├── ARCHITECTURE.md            ← this file
└── README.md                  ← project overview + pipeline documentation
```

---

## Module Specifications

### `fetcher/` — Rust binary (v0.2.x)

**Responsibility:** Pull monthly win rate snapshots from the Lichess Opening Explorer
for each configured opening and persist a consolidated raw JSON per ECO.

**Interface:**
```
CLI    : --from 2023-01 --to 2026-04 --rating 2000 --speed blitz --min-games 0
           --refresh-before YYYY-MM-DD --max-requests 0
           --base-url https://explorer.lichess.ovh/lichess --data-dir ../data/raw
           --request-log <PATH>
ENV    : LICHESS_TOKEN, OPENCAST_ECO_LIMIT, OPENCAST_ECO_ONLY
OUTPUT : writes/updates data/raw/{group}/{ECO}.json (format below and in SCHEMAS.md)
EXIT   : 0 all done, 1 finished with failed months, 2 token or argument problem,
         3 stopped early (rate limit, request limit, 5 failed months in a row)
```

`--to` must be before the current UTC month, because an open month is always partial. Without `--refresh-before`, a stored month is never asked for again. With it, stored months whose last successful check is older than that date (00:00 UTC) or unknown are asked for again, so a month fetched too early can be repaired. Running the same command again continues where the last run stopped. `--max-requests` is a hard limit on HTTP requests of one run, retries included. `--request-log` writes one JSON line per request (`at, eco, month, attempt, status, games, outcome, elapsed_ms`) and never the token or a header.

**Requests:** one at a time with a 1 second pause, 10 second connect timeout and 30 second total timeout. Transient errors (429, 5xx, timeouts, connection errors, and a 200 whose body is cut off, is not JSON, lacks whole counts for `white`, `draws` and `black`, or has `moves` adding up to more than the total) are retried up to 4 times. The wait is 2, 4, 8, 16 seconds, and after a 429 it is `Retry-After` (at least 60 seconds) or 60, 120, 240, 300 seconds. A `Retry-After` above 900 seconds, a 429 after all retries, a 401 or 403 (token missing, expired or invalid), the request limit, and 5 failed months in a row stop the run. Another 4xx fails that month only.

**Storing:** a month is replaced only by a valid answer with at least as many games. A zero-game answer or an error never touches a stored month. A refresh that keeps the stored copy only sets `checked_at` and `checked_games` in `_meta.collected`. Files are written to a temporary file, flushed with `sync_all`, then renamed. A file that cannot be parsed is reported as failed and not written. The fetcher never deletes a raw file.

**Crates:**
| Crate | Purpose |
|---|---|
| `tokio` | Async runtime |
| `reqwest` | HTTP client |
| `serde` / `serde_json` | JSON deserialization |
| `clap` | CLI argument parsing |
| `chrono` | UTC timestamps, `Retry-After` dates, `--refresh-before` |

**Tests:** `cargo test --manifest-path fetcher/Cargo.toml` runs against a local server on 127.0.0.1 and never contacts Lichess.

---

### `scripts/temp_bootstrap_openings.py` — Bootstrap orchestrator

**Responsibility:** Activate and fetch ECO batches from the catalog, track completion,
and prune failed/low-coverage openings.

**Interface:**
```
CLI : --apply --eco-offset N --limit M --dry-run
```

**Per-ECO workflow:**
1. Call Rust fetcher subprocess for the ECO
2. Classify result: `tier1`, `tier2`, `pruned_tier3`, `no_file`, `error`, …
3. Mark terminal statuses immediately in `openings_catalog.csv`:
   - `bootstrap_fetch_complete`, `bootstrap_fetched_until`, `bootstrap_fetch_status`
4. Cleanup: remove empty/below-min marker raw files

**Terminal statuses** (not re-fetched on reruns): `pruned_tier3`, `no_file`, `error_terminal`

**Fetcher exit codes:** the script runs the fetcher with `check=True`, so it stops when the fetcher ends with 1 (some months failed) or 3 (stopped early). Rerunning it continues where it stopped.

---

### `src/ingest.py` — Python

**Responsibility:** Parse consolidated raw JSONs into a single normalized time series CSV.

**Interface:**
```
INPUT  : data/raw/{group}/{ECO}.json  (months + _meta)
OUTPUT : data/processed/openings_ts.csv
```

**Output schema:**
```
month | eco | opening_name | rating_bracket | white | draws | black | total | white_win_rate
```

**Key logic:**
- Loop all raw JSON files, read `months` array
- Compute `white_win_rate = white / (white + draws + black)`
- Drop rows where `total < 500` — statistically unreliable months
- Flag months where `total < 2000` with a `low_confidence` boolean column

---

### `src/select_openings.py` — Python

**Responsibility:** Compute per-ECO selection flags and model tiers from time series
data and merge them into `data/openings_catalog.csv`.

**Interface:**
```
INPUT  : data/processed/openings_ts.csv
         data/openings_catalog.csv
OUTPUT : data/openings_catalog.csv (updated in-place)
         data/selection_flags.csv
```

**Selection rules:**
- `is_tracked_core = True` if `avg_monthly_games ≥ 1000` AND `months_with_data ≥ 24`
- `is_long_tail = True` if `avg_monthly_games ≥ 100` AND NOT `is_tracked_core`
- `model_tier = 1` if `is_tracked_core`
- `model_tier = 2` if `is_long_tail` AND `avg_monthly_games ≥ 500`
- `model_tier = 3` if `is_long_tail` AND `avg_monthly_games < 500`

---

### `src/timeseries.py` — Python (primary differentiator)

**Responsibility:** Fit models on monthly win rate series and forecast 3 months
ahead. Dispatches to different model tiers based on opening data volume.

**Interface:**
```
INPUT  : data/processed/openings_ts.csv
         data/openings_catalog.csv
OUTPUT : data/output/forecasts.csv
```

**Output schema:**
```
eco | opening_name | month | actual | forecast | lower_ci | upper_ci | is_forecast | structural_break | model_tier
```

**Tier structure:**

| Tier | Model | Extras | Condition |
|---|---|---|---|
| 1 | ARIMA (auto, AIC) | Chow break test + Ljung-Box | `model_tier == 1` |
| 2 | Holt-Winters (`trend='add'`, no seasonality) | CI = ±1.96 × residual std | `model_tier == 2` |
| 3 | Skipped | Descriptive stats only (logged) | `model_tier == 3` |

**Libraries:** `pmdarima`, `statsmodels`, `pandas`, `numpy`

---

### Model Selection & Diagnostic Fallback

**Problem:** ARIMA order selection via AIC can produce an ARIMA(0,0,0) white-noise
model even when the time series exhibits autocorrelated structure. This occurs
especially on shorter or high-variance series where AIC favors parsimony. Publishing
such misspecified forecasts undermines confidence in the predictions.

**Detection:** After fitting the ARIMA model, `timeseries.py` runs the Ljung-Box
test on residuals (`statsmodels.stats.diagnostic.acorr_ljungbox`, lags=10, α=0.05).
- If p-value < 0.05, residuals are autocorrelated → model is misspecified
- If p-value ≥ 0.05, residuals are white noise → model is valid

**Three-case dispatch** (implemented in Tier-1 loop, ~line 190–240):

1. **ARIMA(0,0,0) + p < 0.05 (true misspecification)**
   - Action: Fall back to Holt-Winters (Tier-2 model)
   - Output: `model_tier_override = "tier1_hw_fallback"`, `forecast_quality = "low"`
   - Rationale: (0,0,0) is white noise; if test rejects, underlying structure exists;
     HW captures trend/level without requiring MA/AR tuning
   - Example: ECO A16 (Sicilian, 1.g3) had ARIMA(0,0,0) with Ljung-Box p=0.005;
     fallback applied; forecast quality flagged as `low`

2. **ARIMA(p≥1 or q≥1) + p < 0.05 (partial capture)**
   - Action: Keep ARIMA forecast but mark quality as low
   - Output: `model_tier_override = None`, `forecast_quality = "low"`
   - Rationale: AR/MA coefficients exist but residuals still autocorrelated;
     likely short-run dynamics not fully captured; signal uncertainty to downstream consumers
   - Example: ECO B22 (Sicilian Closed, 2.Nc3) had ARIMA(0,0,1) with p=0.047;
     kept ARIMA but marked `forecast_quality = "low"`

3. **Any ARIMA order + p ≥ 0.05 (no conflict)**
   - Action: Normal path
   - Output: `model_tier_override = None`, `forecast_quality = "normal"`
   - Rationale: Residuals white noise; model specification is sound

**Output schema extension:**
```
... existing columns ...
| forecast_quality | model_tier_override
```
- `forecast_quality ∈ {"normal", "low"}` — signals forecast reliability
- `model_tier_override ∈ {None, "tier1_hw_fallback"}` — explains non-standard model choice

**Validation:** Real run (2026-04 snapshot) processed 11,940 forecast rows:
- 86 rows triggered tier1_hw_fallback (e.g., A16, E97)
- 129 rows marked forecast_quality=low (e.g., B22)
- Remaining 11,725 rows returned forecast_quality=normal

---

### `src/engine_delta.py` — Python (secondary differentiator)

**Responsibility:** Evaluate the final position of each opening's catalog moves (1 to 19 plies) with Stockfish, convert the score to a reference score, and compare it with observed human results.

**Interface:**
```
INPUT  : data/openings_catalog.csv (moves, model_tier)
         data/processed/openings_ts.csv (monthly White wins, draws, losses)
OUTPUT : data/output/engine_delta.csv (columns in SCHEMAS.md)
```

**Tier filtering:** Only evaluates ECOs with `model_tier == 1`.

**Stockfish interface:** UCI subprocess via `python-stockfish` wrapper, depth 20, hash 256MB, `turn_perspective=False`. The wrapper's default reports scores for the side to move, so this argument is required. The engine version is written to the `engine` column because results depend on it.

---

### Engine-human comparison contract

This section is the authority for what the comparison means. The formulas are defined once, in `src/expected_score.py`, and used by the pipeline, the charts and the reports. The contract version is `SCHEMA_VERSION` there, and equals `info.version` in `opencast-spec.yaml`.

All values are from White's side.

| Field | Kind | Definition |
|---|---|---|
| `engine_cp` | engine | Stockfish centipawns, positive when White is better, whoever is to move. A forced mate is stored as 10000 or -10000. |
| `engine_reference_score` | derived, heuristic | `1 / (1 + exp(-0.00368208 * cp))`, with `cp` limited to plus or minus 1000. |
| `human_win_rate`, `human_draw_rate`, `human_loss_rate` | observed | White's results divided by games, pooled over all tracked months. |
| `human_expected_score` | observed | `(wins + 0.5 * draws) / games`, pooled the same way, so a month counts in proportion to its games. |
| `delta` | comparison | `human_expected_score - engine_reference_score`, stored as a fraction. 0.01 is one percentage point. |

`human_expected_score` is measured. `engine_reference_score` is not: it is called a reference, never an expectation, a prediction or a probability.

**Labels.** Above +0.04 the human score is "above the engine reference", below -0.04 it is "below", and otherwise it is "close to" it. The labels describe the gap and do not explain it.

**Missing data.** An opening without human games has no row in the CSV and `null` in the dashboard JSON. Months under `min_monthly_games` are left out before pooling. `latest_observed_month` is the newest month with games in `openings_ts.csv`, never a month from the forecast output. A single opening can end earlier, so trend statements are dated by that opening's own series. It is not a statement about completeness, which is published separately as `data_completeness: "unverified"` because no stage checks it yet. April and May 2026, for example, hold about half and a third of the usual number of games.

**Where the curve comes from.** It is the Lichess winning-chances curve. [lichess-org/lila pull request 11148](https://github.com/lichess-org/lila/pull/11148) (July 2022) states that the coefficient was fitted with `scipy.optimize.curve_fit` on 75,000 positions from rapid games rated 2300 and above. The limit of 1000 centipawns is also Lichess's.

**Limits of the curve.**
- It was fitted on stronger players, in slower games, over all phases of the game. Here it is applied to 2000-rated blitz and to opening positions only.
- The same pull request notes that the fitted coefficient moves towards 0.002 as ratings fall. The curve is therefore probably too steep for this population, which makes gaps look larger for positions the engine scores far from zero.
- Stockfish has changed the scale of its centipawns since 2022, so the engine version matters as well.

**What delta can and cannot support.** Measured in December 2026 on the 216 openings in `engine_delta.csv`, except the comparison of engine setups, which used separate runs at depth 20:
- Human expected score hardly follows the engine score in these positions (correlation -0.16), and the engine term alone explains 63% of the variance in delta. A large gap mostly means that the engine has a strong opinion.
- The order of openings hardly depends on the slope of the curve (rank correlation of at least 0.98 with each of the two slopes used before). The size of the gaps does: the mean delta is -0.03 pp with `exp(-cp/400)`, -0.97 pp with the Lichess curve and -2.60 pp with `10^(-cp/400)`.
- Engine setup matters. Stockfish 16 and 18 differ by a median of 0.55 pp and by up to 3.6 pp. Stockfish 16 driven by another library at the same depth differs from the pipeline by 7 centipawns on average, about as much as the two versions differ from each other. The pipeline itself is repeatable: two runs on different machines gave the same centipawn magnitude for all 216 openings.
- Sampling error is small (median standard error 0.10 pp). An error bar based on it alone would suggest far too much precision.
- Delta does not measure difficulty, practicality or misplay. OpenCast has no definition of practicality yet, and nothing may be published under that name until it has one.

**Decision: Lichess curve, not Stockfish's own win/draw/loss estimate.** `UCI_ShowWDL` describes engine play. For these positions it expects draws in 92% of games on average, while the observed share is 5.6%, and it would put the Old Benoni (A44) 41 pp below the reference. The earlier `exp(-cp/400)` curve had no documented source, and the chart drew a third curve, `10^(-cp/400)`.

**Decision: version 2.0.0 without a transition period.** In version 1, `delta` was an unweighted win rate that ignored draws, minus a curve applied to the side to move's centipawn score, so the engine input had the wrong sign whenever Black was to move. Keeping both meanings under similar names would invite mixing them. `p_engine` and `human_win_rate_2000` are gone, every artifact carries `schema_version`, and `engine_delta.csv` files and narratives from another version are refused or withheld. Deltas from the two versions must not be compared.

---

### `src/report.py` — Python (Groq-powered)

**Responsibility:** Generate findings.md, findings.json, and narratives.json using
Groq's `llama-3.1-8b-instant` model, with a templated fallback when the API is unavailable.

**Interface:**
```
INPUT  : data/output/forecasts.csv
         data/output/engine_delta.csv
OUTPUT : findings/findings.md
         findings/findings.json
         findings/narratives.json  (per-ECO, merged incrementally)
```

**Groq model:** `llama-3.1-8b-instant`
- RPM: 30, RPD: 14,400
- TPM: 6,000, TPD: 500,000

**Rate-limit strategy:**
- Call 1: Main `findings.json` with condensed data (top-5/bottom-5 delta + forecast summary)
- Calls 2+: Per-opening narratives in batches of `NARRATIVE_BATCH_SIZE=8` openings
- 22-second sleep between narrative batches to stay within 6K TPM
- Exponential backoff on 429 errors (up to 3 retries)

**`findings.json` schema:**
```json
{
  "schema_version": "2.0.0",
  "generated_at": "YYYY-MM-DD",
  "latest_observed_month": "YYYY-MM",
  "data_completeness": "unverified",
  "headline": "...",
  "panels": {
    "forecast": { "insight": "...", "highlight_ecos": ["ECO1"] },
    "engine_delta": { "insight": "...", "outliers": ["ECO1"] },
    "heatmap": { "insight": "..." }
  }
}
```

**`narratives.json` contract (per-opening, used by visualizer):**
```json
{ "schema_version": "2.0.0", "generated_at": "...", "latest_observed_month": "...", "data_completeness": "unverified",
  "per_opening": { "B20": "narrative text ...", ... } }
```
Narratives and findings quote deltas. The dashboard ignores either file without the current `schema_version`. The opening page does the same in the browser: it hides the engine box and the analysis text when the record has another version, and the engine box when a number is missing. Records also carry `p_engine: null`, so that a 1.x page still in a browser cache hides its engine box. The report stage replaces an outdated `narratives.json` with an empty one. An opening without an engine comparison is passed to the prompt as `null`, never as a zero gap.

---

### `src/visualizer.py` + `src/dashboard/*` — Python

**Responsibility:** Generate a multi-page static HTML site from output CSVs.
`src/visualizer.py` is a stable public facade; implementation lives in `src/dashboard/`.

**Interface:**
```
INPUT  : data/output/forecasts.csv
         data/output/engine_delta.csv
         data/openings_catalog.csv
         findings/findings.json          (optional; graceful degradation if absent)
         findings/narratives.json        (optional)
OUTPUT : data/output/dashboard/
```

**Page structure:**

| File | Purpose |
|---|---|
| `index.html` | Overview: headline insights from findings.json + 3 Plotly panels |
| `openings.html` | Searchable/sortable/filterable table of all openings |
| `families.html` | ECO family summary (A–E) with avg win rate |
| `opening.html` | Per-opening detail: Plotly forecast, engine box, AI narrative (?eco=B20) |
| `assets/shared.css` | Design tokens, nav, table, widget component styles |
| `assets/nav.js` | Active-link highlight script |
| `assets/opening.js` | Per-opening interactive view logic |

**Internal package structure (`src/dashboard/`):**

| Module | Purpose |
|---|---|
| `builder.py` | Orchestrates all dashboard outputs and static asset copy steps |
| `data_access.py` | Shared path constants, JSON/CSV loaders, openings-data serialization |
| `charts.py` | Plotly figure construction for overview/families panels |
| `tokens.py` | Shared design tokens and Plotly typography helpers |
| `shell.py` | Shared page shell and navigation fragments |
| `pages/*` | Per-page renderers (`overview`, `openings`, `families`, `opening_template`) |

---

### `main.py` — Orchestrator

**Responsibility:** Run all pipeline stages in order with stage-skipping if output
already exists.

**Stage flags:**
```python
STAGES = {
    "fetch"   : False,  # set True to re-fetch from Lichess
    "ingest"  : True,
    "select"  : True,
    "ts"      : True,
    "engine"  : True,
    "viz"     : True,
    "report"  : True,
}
```

**Refresh policy:** a month counts as stored only if it is a key of `months`; a note in `_meta.skipped_months` never counts. When fetching (`STAGES["fetch"]`, `AUTO_FETCH_MISSING_DATA=true`, or a prompt in an interactive run), `main.py` calls the fetcher for `src/month_window.py::refresh_range()`, the last 3 closed months (UTC, never before `effective_fetch_start`), with `--refresh-before` set to today in UTC, so running the command again on the same day continues where it stopped. A month is collected about 10, 40 and 70 days after it ended, so a normal run costs at most one request per tracked opening and month, 840 for 280 openings, and cannot turn into an unplanned backfill. Older missing months are never fetched automatically. `main.py` prints which ones are missing and the repair command (`cd fetcher`, then `cargo run --release -- --from X --to Y --refresh-before <today>`) with its cost. A nonzero fetcher exit code (1 some months failed, 2 token or argument problem, 3 stopped early) is explained, the stored progress is kept and the later stages are not run.

**Publication model:** `.github/workflows/update.yml` runs by hand only (`workflow_dispatch`, inputs `from`, `to`, `refresh_before`, `max_requests`), on `ubuntu-24.04` with `stockfish=16-1build1`. It fetches, recomputes with `AUTO_FETCH_MISSING_DATA=false python main.py`, and pushes `data/` and `findings/` to a new branch `data/update-<UTC date>-<run id>-<attempt>`. If the fetch fails or stops early, or the pipeline fails, the raw data fetched so far is still pushed to that branch and the job ends as failed; a run dispatched on that branch continues. The workflow never pushes to `main` or `develop`, never opens a pull request and never starts another workflow. A person opens the pull request to `develop`, reviews the month quality, releases to `main` and dispatches `deploy.yml`. The report comes from the report stage of `main.py`, so there is no separate report workflow. There is no schedule at present, because the workflow is disabled and a schedule would start as soon as it is enabled for a supervised manual run.

---

### `openings.json` — Seed Config

**Schema:**
```json
[
  {
    "eco": "B20",
    "name": "Sicilian Defense",
    "fen_move8": "<FEN string after 8 moves of mainline>",
    "mainline_moves": "e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3"
  }
]
```

Used by `ingest.py` for opening names. The full catalog is driven by `data/openings_catalog.csv` (498 ECO codes), which also supplies the moves that `engine_delta.py` evaluates.

---

## Dependencies

### Rust (`Cargo.toml`)
```toml
[dependencies]
tokio = { version = "1", features = ["full"] }
reqwest = { version = "0.12", features = ["json"] }
serde = { version = "1", features = ["derive"] }
serde_json = "1"
clap = { version = "4", features = ["derive"] }
```

### Python (`requirements.txt`)
```
pandas
numpy
pmdarima
statsmodels
plotly
stockfish
python-chess
scipy
groq
python-dotenv
```

---

## Known Constraints

| Constraint | Mitigation |
|---|---|
| Lichess Explorer throttles aggressive requests | 1s sleep in Rust fetcher |
| Months with < 500 games give unreliable win rates | Drop in ingest.py |
| ARIMA requires ≥ 24 data points per opening | Fetch from 2023-01 → 2026-04 (40 months) |
| Stockfish must be installed locally | Document path config in README |
| Opening Explorer FENs must match mainline exactly | Validate FENs in openings.json against Lichess Explorer UI |
| Opening catalogue coverage | openings_catalog.csv drives all pipeline stages; openings absent from it are silently ignored |
| Engine delta CI budget | Total Stockfish evaluation must complete in < 5 min; warning logged if exceeded |
| Timeseries per-ECO budget | Each ECO must complete in < 60s; warning logged if exceeded |
| Groq TPM limit (6K/min) | Per-opening narrative batches of 8, 22s sleep between batches |
| GitHub Pages root path | deploy.yml uploads `data/output/dashboard/`; `index.html` is the Pages entry point |
