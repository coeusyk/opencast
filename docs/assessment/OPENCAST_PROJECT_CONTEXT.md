# OpenCast — Project Context

> **Purpose:** Self-contained, factual baseline for subsequent engineering and design sessions (ChatGPT / Claude Opus). Reflects verified repository, GitHub, and live deployment state as of **2026-12-15**.

---

## 1. Repository Identity & Verified State

| Field | Verified Value |
|---|---|
| Repository | `https://github.com/coeusyk/opencast` (default branch: `main`, protected) |
| Live dashboard | `https://coeusyk.github.io/opencast/` (GitHub Pages via workflow) |
| Canonical remote `main` | `343db41c8adae1165cbe563223dc939c786d1644` (`2026-07-10`, `chore: auto-update 2026-07`) |
| Canonical remote `develop` | `3f5809e812630cc476a5bd01cf3b79a87f4b1954` (`2026-07-10`, `chore: auto-update 2026-07`) |
| Latest release tag | `v1.1.0` (`1af16b9`, `2026-06-11`, merged PR #51) |
| Open issues / PRs | 0 open issues (21 closed), 0 open PRs (25 closed/merged) |
| Branch divergence (`origin/main` vs `origin/develop`) | `develop` is **1 commit ahead** (`3f5809e`, bot cherry-pick of `343db41`) and **4 behind** (`1af16b9`, `b135ec2`, `f7f030f`, `343db41`). Code-only diff between `origin/main`, `origin/develop`, and local `d913f5d` is **only 2 badge lines in `README.md`** (`b135ec2`). |
| Local checkout | Branch `fix/overview-web-audit` at `d913f5d` (`2026-06-11`) with **3 uncommitted edits** (`src/dashboard/charts.py`, `src/dashboard/pages/overview.py`, `data/output/dashboard/index.html`) — preserved untouched. Local `main` is at `0a826b0` (30 commits behind `origin/main`); local `develop` is at `d913f5d`. |
| Local non-tracked tooling | `graphify-out/` (AST-only code graph: 726 nodes, 1,289 edges) and `docs/assessment/` excluded locally via `.git/info/exclude`. |
| Secondary local checkout | [location removed] — detached HEAD at `343db41` (identical to `origin/main`). |

### Historical August 2026 Work (Resolved)
The previously remembered August 2026 milestones **do not belong to OpenCast**. They belong to another project [details removed]. OpenCast has had no commits after `2026-07-10` and currently contains **zero unit or integration tests** (only a manual Playwright smoke script `scripts/mobile_qa.py`).

### Local Uncommitted Work on `fix/overview-web-audit`
Only 3 files (`+19/-16` lines in `src/`):
- `src/dashboard/charts.py`: increases Panel 2 quadrant annotation font size (`9 → 11`, bold, `opacity: 0.55 → 0.75`).
- `src/dashboard/pages/overview.py`: replaces invalid `<a><p>` with `<a><span>` in proof cards, adds `aria-label="Hero"` and `aria-labelledby` on sections, and **unintentionally** changes initial `.stat-pill` HTML text from `{n} openings tracked` to `0` (causes a flash of `0` until JS animates).
- `data/output/dashboard/index.html`: regenerated output of those edits.

---

## 2. Product Purpose, Audience & Current Capabilities

**What OpenCast is:** A fully static, zero-server chess opening analytics pipeline and web dashboard that tracks monthly win-rate series from the Lichess Opening Explorer API (`2000` blitz rating bucket), computes trend/forecast signals and Stockfish depth-20 engine-vs-human win-rate divergence, and deploys 5 static HTML pages to GitHub Pages.

**Audience (currently split across pages):**
- Primary stated audience (`README.md`, `READING_OPENCAST.md`, `overview.py`): **Intermediate-to-strong online chess players (~1800–2200 Elo)** looking for openings where practical human results outperform or underperform engine theory, plus shifting opening trends.
- Secondary copy drift (`engine.py:322–324`): frames the Engine page as *"useful for opening book construction and engine tuning."*

**Existing Published Dashboard Views (5 HTML files in `data/output/dashboard/`):**
1. **`index.html` (Overview):** Hero with stats/signal chips, 3 featured proof cards, and 3 alternating Plotly sections (Panel 1: top-5 per-family win-rate forecasts; Panel 2: Engine CP vs Human Win Rate scatter; Panel 3: Avg Human Win Rate by ECO Family bar chart).
2. **`openings.html` (All Openings):** Client-side searchable/filterable/sortable table of all 498 ECO catalog entries (filter by ECO family A–E, Tier 1/2/3, Forecast confidence high/medium/low; URL hash filter persistence).
3. **`families.html` (ECO Families):** Summary metrics bar, CSS family win-rate bar chart, 5 ECO family cards (A–E) with expandable Plotly sparklines, and a multi-family Plotly comparison chart with toggles.
4. **`engine.html` (Engine Signals):** 3 summary KPI tiles, top-12 positive/negative diverging bar chart, side-by-side divergence tables, and a server-rendered Plotly Structural Break Events scatter plot.
5. **`opening.html?eco=XXX` (Opening Detail — single query-param template):** Tier/model/confidence badges, AI analysis box, interactive `chessboard.js` + `chess.js` curated opening line viewer (controls: flip/reset/prev/next + Left/Right arrow keys), historical summary cards, Plotly actual + 3-month forecast + 95% CI + client-side OLS trend chart, Trend Signal chips, Structural Breaks badges, Lines Driving The Trend table *(currently broken/empty on live Pages)*, and Engine vs Human comparison card.

---

## 3. Architecture, Subsystems & Actual Data Flow

```text
Lichess Opening Explorer API (https://explorer.lichess.ovh/lichess)
        │  [Rust: fetcher/src/{main,client}.rs]  (Bearer LICHESS_TOKEN, 1s sleep, sequential)
        ▼
data/raw/{A-E}/{ECO}.json             (280 active ECO JSONs; 35 MB tracked in git)
        │
        ├──▶ [src/ingest.py]           ──▶ data/processed/openings_ts.csv (11,309 rows, 280 ECOs)
        │                              ──▶ data/output/long_tail_stats.csv (5-col schema, 64 Tier-2 rows)
        │
        ├──▶ [src/move_stats.py]       ──▶ data/output/move_stats.csv (gitignored; ~10.7 MB locally)
        │
        ├──▶ [src/select_openings.py]  ──▶ updates data/openings_catalog.csv (SKIPPED IN CI!)
        │
        ├──▶ [src/timeseries.py]       ◀── data/output/model_choice.json (frozen 2026-05-08)
        │                              ◀── data/output/interval_calibration.json (frozen 2026-05-08)
        │                              ──▶ data/output/forecasts.csv (12,149 rows, 280 ECOs)
        │                              ──▶ (would overwrite long_tail_stats.csv with 11-col schema if Tier-3 had rows)
        │
        ├──▶ [src/engine_delta.py]     ◀── Stockfish UCI (depth 20, hash 256MB, 1 thread) + catalog UCI moves
        │                              ──▶ data/output/engine_delta.csv (216 Tier-1 ECOs)
        │
        ├──▶ [src/report.py]           ◀── src/trend_classifier.py + GROQ_API_KEY (unset in CI → template fallback)
        │                              ──▶ findings/findings.md, findings/findings.json, findings/narratives.json (frozen 2026-05-11)
        │
        └──▶ [src/visualizer.py -> src/dashboard/builder.py]
                                       ◀── forecasts.csv, engine_delta.csv, openings_catalog.csv,
                                           findings.json, narratives.json, long_tail_stats.csv,
                                           move_stats.csv (MISSING in deploy.yml!), opening_lines.json
                                       ──▶ data/output/dashboard/{index,openings,families,engine,opening}.html
                                           + data/output/dashboard/assets/{openings_data.json,opening_lines.json,*.css,*.js}
                                       ──▶ GitHub Pages (deploy.yml)
```

### Subsystem Ownership & Key Drift vs Docs

| Subsystem | Files | Persisted State | Key Implementation Reality vs Docs |
|---|---|---|---|
| **Fetcher (Rust)** | `fetcher/src/main.rs`, `fetcher/src/client.rs`, `fetcher/Cargo.toml` | `data/raw/{A-E}/{ECO}.json` | Docs mention `models.rs` and `--eco` flag (neither exists). Queries `speeds=blitz&ratings=2000`. Writes atomically via `.tmp.json` rename, sleeps 1s per call. **No retry, no 429 backoff, no timeout.** Ignores `_meta.skipped_months` on skip check. |
| **Orchestrator** | `main.py`, `src/month_window.py`, `config.json` | Reads `config.json` | Rolling 48-month window (`max_tracked_months: 48`, floor `2023-01`). Skips any stage whose output exists unless a fetch occurred in the same process — therefore `select_openings.py` is **always skipped in CI**. |
| **Ingestion & Move Stats** | `src/ingest.py`, `src/move_stats.py` | `data/processed/openings_ts.csv`, `data/output/long_tail_stats.csv`, `data/output/move_stats.csv` | `ingest.py` drops months with `< 400` games (`config.json`, not `500` as `ARCHITECTURE.md` says), flags `< 2000` as `low_confidence` (40.9% of rows), and pulls `opening_name` from legacy 20-entry `openings.json` (leaving 260/280 ECOs named as bare ECO codes). `move_stats.py` uses `.shift(12)` by row index rather than calendar months. |
| **Catalog & Selection** | `data/openings_catalog.csv`, `src/select_openings.py`, `scripts/{build_catalog,compute_selection_flags,temp_bootstrap_openings}.py` | `data/openings_catalog.csv` (498 ECOs), `data/selection_flags.csv` (stale May 5) | 498 catalog rows: **216 Tier 1 (`ok`)**, **64 Tier 2 (`ok`)**, **218 Tier 3 (`missing`)**. `compute_selection_flags.py` and `temp_bootstrap_openings.py` use flat `RAW_DATA_DIR.glob("*.json")` and are broken against the `{A-E}/` subdirectory layout. |
| **Forecasting & Eval** | `src/timeseries.py`, `src/model_eval.py`, `src/model_selection.py`, `src/trend_classifier.py` | `forecasts.csv`, `model_choice.json`, `interval_calibration.json` | Offline eval (`model_eval.py` / `model_selection.py`) is **never run in CI** (`eval.yml` does not exist); production uses frozen May 8 artifacts (251 `holt_winters`, 29 `mean`, 0 `arima`, 0 `naive`). `trend_classifier.py` computes post-break or last-12m OLS + R² + streak; `opening.js` independently plots full-series OLS. |
| **Engine Delta** | `src/engine_delta.py` | `data/output/engine_delta.csv` | Evaluates 216 Tier-1 ECOs via `python-stockfish` (v5.2.0) depth 20 on catalog UCI moves (1–19 plies, NOT "after move 8" from `openings.json`). **Leaves `turn_perspective=True` default**, inverting signs for all 103 odd-ply openings. |
| **Narrative Generation** | `src/report.py` | `findings/{findings.md,findings.json,narratives.json}` | Uses Groq (`llama-3.1-8b-instant`) via `GROQ_API_KEY` with template fallback. CI workflow `report.yml` passes `GEMINI_API_KEY` instead, so CI always runs template fallback and leaves `narratives.json` frozen at `2026-05-11`. |
| **Dashboard Generator** | `src/visualizer.py`, `src/dashboard/{builder,data_access,charts,tokens,shell}.py`, `src/dashboard/pages/*.py`, `src/assets/*` | `data/output/dashboard/**` | Static HTML + Plotly 2.35.2 CDN + vendored jQuery 3.7.1, chess.js 0.10.3, chessboard.js 1.0.0. Schema documented in `opencast-spec.yaml` (OpenAPI 3.1). |
| **CI / Deployment** | `.github/workflows/{update,report,deploy}.yml` | Commits to `main` + cherry-picks to `develop`; deploys Pages | Chained via `gh workflow run`: `update.yml` (cron 10th of month, currently **`disabled_inactivity`**) → `report.yml` → `deploy.yml`. |

---

## 4. Technologies, Dependencies & Artifact Contracts

- **Rust (`fetcher/Cargo.toml`):** Rust edition 2021 (`rustc 1.95.0` locally), `tokio 1`, `reqwest 0.12`, `serde 1`, `serde_json 1`, `clap 4`, `csv 1` (`Cargo.lock` committed).
- **Python (`requirements.txt` — completely unpinned!):** `pandas`, `numpy`, `pmdarima`, `statsmodels`, `plotly`, `stockfish`, `python-chess`, `scipy`, `groq`, `python-dotenv`. CI uses Python `3.12` via `uv`; local `.venv` runs Python `3.13.2` (with extra local packages `google-genai`, `ollama`, `chess`).
- **System / External Services:**
  - `stockfish` (`apt-get install stockfish` in CI; Stockfish 16+ documented).
  - Lichess Opening Explorer (`https://explorer.lichess.ovh/lichess`) — now enforces `Authorization: Bearer <LICHESS_TOKEN>` (unauthenticated GET confirmed `HTTP/2 401`).
  - Groq API (`GROQ_API_KEY` — not configured in GitHub Secrets; GitHub Secrets currently has only `LICHESS_TOKEN` created `2026-04-29` and `GEMINI_API_KEY` created `2026-05-01`).
  - GitHub Actions (`ubuntu-latest`) & GitHub Pages (`github-pages` environment).
- **Key Artifact Contracts:**
  - Pipeline CSV/JSON contracts: `SCHEMAS.md` (note: lists planned/non-existent `src/opening_recommend.py` & `vex_hook.csv`, omits `openings_catalog.csv` & `findings/*`).
  - Dashboard JSON contract: `opencast-spec.yaml` (`OpeningRecord`, `ActualPoint`, `ForecastPoint`, `MoveLine`, `FamilySummary`) consumed by `openings.html`, `engine.html`, and `opening.html` via `assets/openings_data.json` (~2.1 MB formatted JSON).
  - Curated board lines: `data/opening_lines.json` (all 498 ECOs, 1 line per ECO, 8–12 plies SAN) copied to `assets/opening_lines.json`.

---

## 5. Mathematical & Statistical Concepts as Implemented

1. **Target Metric:** Monthly `white_win_rate = white / (white + draws + black)` at `speeds=blitz`, `ratings=2000` (which is the **2000–2199** Lichess bucket, `averageRating ≈ 2085`, despite UI labels saying `2000+`). Draws are excluded from the numerator (mean draw rate across 280 ECOs is `5.70%`, max `9.01%`).
2. **Tiering (`config.json`):** `min_monthly_games=400`, `min_monthly_games_tier1=1000`, `min_months_data=24`, `min_months_sparse=12`, `max_tracked_months=48`.
3. **Forecasting (`src/timeseries.py`):** 3-month horizon (`FORECAST_STEPS=3`). Supports `arima` (ADF-guided `d` + `pmdarima.auto_arima` + Ljung-Box lag-10 fallback to HW), `holt_winters` (additive trend, no seasonality, flat `±1.96 × resid_std` CI), `mean` (full-series mean), `naive` (last value), scaled by `interval_calibration.json` (`scale = clamp(0.95 / empirical_coverage, 0.5, 2.0)`).
4. **Structural Breaks (`src/timeseries.py`):** Unadjusted Chow F-test scanning every split `bp ∈ [6, n-6]` and selecting the single minimum p-value at `α = 0.01` (no Andrews sup-F unknown-breakpoint adjustment).
5. **Trend Classification (`src/trend_classifier.py`):** OLS slope on post-last-break window (if a break exists) else trailing 12 months. Thresholds: `|slope| >= 0.0003` (0.03 pp/month), `R² >= 0.15`, tail streak counter over last 6 diffs.
6. **Engine-Human Delta (`src/engine_delta.py`):**
   - Stockfish depth-20 centipawn score `cp` (bug: side-to-move perspective via default `turn_perspective=True`).
   - `p_engine = 1 / (1 + exp(-cp / 400))` *(note: `charts.py:166` instead plots base-10 `1 / (1 + 10^(-cp/400))`)*.
   - `delta = mean_months(white_win_rate) - p_engine`. Thresholds: `±0.04` in `engine_delta.py`, `±0.05` in `overview.py`, `±0.01` in `opening.js`, `±0.005` in `families.py`/`openings.py`.

---

## 6. Existing Decisions, Constraints & Development Commands

### Authoritative Project Rules & Constraints (`.cursor/rules/opencast.mdc`, `config.json`)
- Dashboard must remain **100% static** (no backend server; single `opening.html?eco=XXX` template; no `localStorage`/`sessionStorage`).
- `config.json` is intended to be the single threshold source of truth; CI pipeline runtime budget is `45 minutes` (`ci_runtime_budget_minutes`).
- Trends must originate from `trend_classifier.py` (never LLM-inferred).
- Font stack: `Satoshi` → `Inter` → `system-ui` (`Instrument Serif` display font only at ≥24px).

### Development & Validation Commands
```bash
# Rust fetcher build & checks
cd fetcher && cargo build --release && cargo test && cargo clippy --all-targets

# Run pipeline locally without triggering Lichess fetch
AUTO_FETCH_MISSING_DATA=false .venv/bin/python main.py

# Individual Python pipeline stages
.venv/bin/python -m src.ingest
.venv/bin/python -m src.move_stats
.venv/bin/python -m src.select_openings
.venv/bin/python -m src.timeseries
.venv/bin/python -m src.engine_delta
.venv/bin/python -m src.report
.venv/bin/python -c "from src.visualizer import run_visualizer; run_visualizer()"

# Offline model evaluation & selection (not wired into main.py or CI)
.venv/bin/python -m src.model_eval
.venv/bin/python -m src.model_selection

# Local static dashboard preview + Playwright mobile QA (uses system/pyenv playwright)
python3 -m http.server 8765 -d data/output/dashboard
python scripts/mobile_qa.py
```

---

## 7. Known High-Impact Limitations & Open Questions

1. **Pipeline halted & stale:** `update.yml` failed on `2026-08-10` and `2026-09-10` and is now **`disabled_inactivity`**; last real partial data is `2026-05` (only 35% normal volume; `2026-06` is 100% `zero_games`).
2. **Core analytical metric broken:** `engine_delta.py` inverts `engine_cp` sign on 103/216 odd-ply openings (invalidating headline `E98`), excludes draws from human score, and uses a different sigmoid than `charts.py`.
3. **Forecasting & structural breaks need statistical overhaul:** Simple baselines (`SES`, `12m mean`) outperform production `holt_winters` and `arima` near the binomial sampling noise floor (`~0.81 pp`); Chow break test has `10.6%` false-positive rate at nominal `1%`.
4. **Zero automated test suite** and unpinned Python dependencies.
5. **Unresolved owner questions:**
   - Whether `LICHESS_TOKEN` in GitHub Secrets is still valid or expired/rate-limited (cannot test secret directly without reading secrets / making authenticated API calls).
   - Whether to keep Groq LLM narratives (`GROQ_API_KEY` secret) or replace with strictly grounded deterministic prose.
   - Whether to expand scope to multiple rating brackets (e.g., `1600/1800/2000/2200`) and time controls (`blitz/rapid`) as the core v2 differentiator.
