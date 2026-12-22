# OpenCast — Prioritized Engineering & Product Roadmap

> **Guiding Principle:** Restore operational reliability and analytical truthfulness **before** visual redesign or feature expansion. Never build a polished interface on top of sign-inverted engine deltas, partial months, or zero tests.

---

## 1. Consolidated Finding Classification

| Category | Findings (IDs from `OPENCAST_TECHNICAL_ASSESSMENT.md`) |
|---|---|
| **Operational blocker** | **F-03** (`update.yml` `disabled_inactivity`, fetcher lacks retry/backoff/timeout, `skipped_months` ignored in CI & Rust) |
| **Confirmed defect** | **F-01** (Stockfish odd-ply sign inversion), **F-02** (omitted draws & base-e vs base-10 sigmoid mismatch), **F-04** (partial `2026-04`/`2026-05` locked in & `2026-06` false-success `2026-07` bump), **F-05** (`deploy.yml` wipes `lines_driving_trend`), **F-06** (DOM XSS in `openings.html`), **F-07** (`report.yml` wrong API secret & frozen hallucinating `narratives.json`), **F-08** (`model_eval.py` off-by-one, train/serve mismatch, broken selection), **F-09** (Compare Families chart 5m vs 24m dedup bug), **F-10** (`families.html` 652px mobile overflow), **F-12** (zero tests & unpinned deps), **F-13** (catalog duplicate FENs & `ingest.py` legacy 20-entry name map), **F-14** (`select_openings.py` skipped in CI, `long_tail_stats.csv` schema clash, broken helper scripts), **F-15** (`2000+` mislabel, 4 delta thresholds, 218 empty ECOs counted as "stable"), **F-17** (UX/A11y/HTML validity/double fonts/missing SRI/`0` pill flash) |
| **Suspected defect requiring further evidence** | **F-19** (exact HTTP status of Aug/Sep failures & current validity of GitHub Secret `LICHESS_TOKEN` — blocked by 90-day log expiry `HTTP 410`) |
| **Analytical limitation** | **F-11** (unadjusted Chow scan `10.6%` false-positive rate), **F-18** (monthly 2000-blitz win rates sit near `~0.81 pp` binomial noise floor) |
| **Maintainability improvement** | **F-16** (`main`/`develop` bot cherry-pick divergence, duplicate CI stage execution, 51 MiB git artifact growth, unminified `openings_data.json`) |
| **Product opportunity** | Multi-bracket & time-control practicality matrix (`1400–2200` × `Blitz/Rapid`), side-by-side opening comparison (2–4 ECOs), restored move-driver analytics, W/D/L sharpness & stability profiles, public data exports |
| **Already addressed** | Curated interactive board (`opening_lines.json` covers all 498 ECOs), mobile board `ResizeObserver` fix (`a105d41`/`868054f`), rolling 48-month window module (`src/month_window.py`, `faa6d08`), OpenAPI 3.1 contract (`opencast-spec.yaml`, `#47`) |
| **Unsupported or low-value proposal** | **F-20** (advanced ML/neural/Prophet forecasting on 41-point noisy win rates), building a server-backed repertoire trainer / personal game sync platform duplicating Lichess Explorer / OpeningTree / ChessBook |

---

## 2. Phased Milestone Roadmap

### Phase A — Immediate Restoration & Truthfulness (Stop Publishing Wrong Numbers)

#### Milestone M1: Pipeline Recovery, Data Integrity & Core Math Fix *(Recommended First Batch for Opus)*
- **Scope:** F-01, F-02, F-03, F-04, F-05, F-06, F-19.
- **Concrete work:**
  1. **Branch hygiene (owner-approved):** Reconcile `main`, `develop`, and salvage valid a11y fixes from `fix/overview-web-audit` (dropping the `"0"` stat-pill regression).
  2. **Engine–human delta fix (`src/engine_delta.py`, `src/ingest.py`, `src/dashboard/charts.py`):**
     - Pass `turn_perspective=False` to `Stockfish(...)` (and verify White-perspective sign against `chess.Board.turn`).
     - Compute game-weighted human **expected score** `(white + 0.5 * draws) / total` alongside `white_win_rate`, `draw_rate`, `black_win_rate`, and `total_games`.
     - Standardize centipawn-to-expected-score conversion across `engine_delta.py` and `charts.py` (either Stockfish native `UCI_ShowWDL` or Lichess empirical `1 / (1 + exp(-0.00368208 * cp))` — pick one, never mix base-e and base-10).
  3. **Fetcher & incremental freshness hardening (`fetcher/src/{client,main}.rs`, `.github/workflows/update.yml`):**
     - Add per-request timeout (e.g. 30s), bounded retries with `Retry-After` / exponential backoff on `429`/`5xx`/network errors, fail-fast clear error on `401`/`403`, and skip empty `LICHESS_TOKEN` header cleanly.
     - Add `--refresh-recent-months N` (default `2`) so partially indexed months (`2026-04`, `2026-05`, and future recent months) are refreshed until Lichess volume stabilizes; delete month key from `_meta.skipped_months` when real data arrives; honor `_meta.skipped_months` for older historical months so CI stops re-querying `2023-04..`.
     - Guard `update.yml` so a zero-new-data fetch does not bump site `month` or run redundant processing; re-enable `update.yml` and validate `LICHESS_TOKEN` with a controlled manual run.
  4. **Deployment & XSS hotfixes (`.github/workflows/deploy.yml`, `src/dashboard/pages/openings.py`):**
     - Ensure `deploy.yml` generates `move_stats.csv` (or deploys built output directly) so `lines_driving_trend` appears live.
     - Eliminate reflected XSS and unescaped `innerHTML` in `openings.py`.
- **Effort:** Medium (~2–3 focused sessions).
- **Acceptance Criteria:**
  - Odd-ply and even-ply ECOs both produce White-perspective `engine_cp` (`E98` `cp_white ≈ +63`, `B48` matches `B47`/`B41` within ~0.2 pp); `charts.py` curve matches `engine_delta.py` identically.
  - `fetch` handles simulated `429`/`5xx` with retry and succeeds incrementally for `2026-04`..`2026-11`, restoring full ~4.5–5M monthly game volume.
  - Live `openings_data.json` has `> 200` ECOs with non-empty `lines_driving_trend`.
  - Crafted `#a');alert(1);//` hash on `openings.html` executes zero scripts.

#### Milestone M2: Narrative Trustworthiness, Quick Live UX Fixes & Test/CI Gate
- **Scope:** F-07, F-09, F-10, F-12, F-14, F-15 (core data/threshold consistency), F-16 (CI cleanup).
- **Concrete work:**
  1. **Narratives (`src/report.py`, `.github/workflows/report.yml`):** Fix secret mismatch (either configure `GROQ_API_KEY` + per-ECO data-hash invalidation + numeric sanity gate, or switch to deterministic grounded prose and retire unverified LLM summaries). Fix hardcoded `"20 tracked openings"`, UTC timestamps, and empty-steepest guard.
  2. **Urgent live dashboard bugs:** Fix `charts.py:492` 24-month deduplication, `families.py` `.families-metrics-bar` mobile overflow (`390px`), `overview.py` `_split_insight` truncation & Panel 3 `"heatmap"` copy, `"2000–2199 Blitz"` labeling, exclude missing-data Tier-3 ECOs from `"stable"` counts, and centralize delta thresholds in `config.json`.
  3. **Test & CI quality gate:** Add `pytest` unit/contract test suite covering ingestion, engine sign/draw invariants, forecasting indexing, schema contracts (`opencast-spec.yaml`), and XSS escaping; add Rust `#[test]` unit tests for `client.rs` retry/skip logic; pin Python dependencies (`requirements.txt` or `uv.lock`); add a PR CI check workflow (`pytest`, `ruff`, `cargo test`); remove `update.yml` auto-cherry-pick to `develop` to end branch divergence; upgrade Actions past Node.js 20 deprecation.
- **Effort:** Medium (~2 sessions). **Depends on:** M1.

---

### Phase B — Analytical Rigor & Data Model Cleanup (Near-Term Improvements)

#### Milestone M3: Honest Statistical Modeling & Clean ECO Catalog
- **Scope:** F-08, F-11, F-13, F-14 (catalog/long-tail unification), F-18.
- **Concrete work:**
  1. **Fix `model_eval.py` & `model_selection.py`:** Fix `y[train_end + horizon - 1]`; unify exact model implementations between eval and `timeseries.py`; include `SES`, `trailing_12m_mean`, `damped_hw`, `holt_winters`, and `naive` (dropping expensive `auto_arima` unless it beats `SES`/`mean` on out-of-sample tests); replace linear `0.95/coverage` scaling with horizon-specific conformal quantile intervals; clamp intervals to `[0, 1]`; incorporate binomial sampling variance `p(1-p)/n` into uncertainty/confidence badges; run eval/selection on a scheduled cadence (e.g., quarterly or on demand) rather than leaving May 2026 frozen.
  2. **Fix structural break detection:** Replace unadjusted min-p Chow scan with Andrews (1993) sup-F critical values (or BIC-penalized change-point detection) + minimum practical effect size (`≥ 1.0 pp`) on calendar-time axes (handling missing-month gaps).
  3. **Clean ECO catalog & ingestion:** Sync `data/openings_catalog.csv` against canonical `lichess-org/chess-openings` (eliminating `B12/B10`, `C20/C30`, `D70/D80` duplicates and `C44`/`D00` misclassifications); read `opening_name` from `openings_catalog.csv` in `ingest.py`; tag parent/prefix ECOs (`is_parent_eco`) so family aggregates don't double-count; fix `move_stats.py` to compute true 12-calendar-month diffs; unify `long_tail_stats.csv` single owner/schema; fix or prune broken `scripts/*.py` (`compute_selection_flags.py`, `temp_bootstrap_openings.py`, `migrate_raw.py`).
- **Effort:** Medium (~2–3 sessions). **Depends on:** M1, M2.

---

### Phase C — Product Redesign & High-Value Differentiation (Evolution)

#### Milestone M4: Product-First Dashboard Redesign *(Claude Opus Design Workstream)*
- **Scope:** F-17 + full UX/IA overhaul informed by `OPENCAST_PRODUCT_DIRECTION.md`.
- **Concrete work:** Establish unified design system & tokens (eliminate `shared.css` / inline `<style>` / `FAMILY_COLORS` conflicts and double font loads), redesign Overview / Openings / Families / Engine / Opening Detail information hierarchy, surface sample sizes, draw rates, freshness, uncertainty, and restored move-driver tables clearly, upgrade Opening Board (start at defining ply, clickable move list), add **client-side 2–4 Opening Comparison**, minify/split `openings_data.json` with proper HTTP caching, and add SRI + WCAG AA accessibility.
- **Dependencies & Parallelism:** **Visual exploration, IA wireframes, and interactive prototypes can run in parallel with M2/M3** once M1 locks the corrected `OpeningRecord` JSON contract (`opencast-spec.yaml` v2). Final integration lands after M3.

#### Milestone M5: Multi-Bracket & Time-Control Practicality Observatory *(Primary v2 Differentiator)*
- **Scope:** Extend Rust fetcher + pipeline from single `2000` blitz slice to **multiple Lichess rating brackets (`1400`, `1600`, `1800`, `2000`, `2200`) and time controls (`blitz`, `rapid`)** — using quarterly/annual rollups for non-primary brackets to stay comfortably within Lichess rate limits and GitHub Actions budgets. Add downloadable CSV/JSON public artifacts & clear methodology page.
- **Dependencies:** M1, M3, M4.

---

## 3. Parallel Workstreams Summary

```text
Engineering Track:   [ M1: Restoration & Math Fix ] ──▶ [ M2: Narratives, Live Bugs & Tests ] ──▶ [ M3: Stats & Catalog Rigor ] ──▶ [ M5: Multi-Bracket v2 ]
                                    │                                                                            │
                                    ▼ (locks corrected opencast-spec.yaml v2)                                    ▼
Opus Design Track:         [ M4a: IA, Design System & Interactive Prototypes (parallel) ] ───────────────▶ [ M4b: Production Frontend Integration ]
```

---

## 4. Recommended First Actionable Implementation Batch for Claude Opus

**Batch 1 = Milestone M1 (Restoration & Truthfulness)** — strictly scoped, zero visual redesign, high immediate impact:

1. **Git/Branch Sync (after owner approval):** Decide fate of `fix/overview-web-audit` (keep valid `aria-labelledby`/`a>span` edits, drop `stat-pill` `"0"` regression), reconcile `main` & `develop`.
2. **Engine Delta Correction (`src/engine_delta.py`, `src/ingest.py`, `src/dashboard/charts.py`):** Fix `turn_perspective=False`, switch comparison to game-weighted expected score `(W + 0.5*D)/total`, unify sigmoid formula between `engine_delta.py` and `charts.py`, and add unit tests verifying odd/even ply sign invariance and draw handling.
3. **Fetcher & CI Recovery (`fetcher/src/{client,main}.rs`, `.github/workflows/{update,deploy}.yml`):** Add HTTP timeout + `429`/`5xx` exponential backoff retries + `_meta.skipped_months` handling + 2-month rolling refresh window; fix `deploy.yml` so `move_stats.csv` is generated before `run_visualizer()`; remove bot cherry-pick to `develop`; re-enable `update.yml` and verify `LICHESS_TOKEN`.
4. **Security Hotfix (`src/dashboard/pages/openings.py`):** Eliminate reflected DOM XSS (`onclick` hash interpolation & unescaped `r.name` in `innerHTML`).

**Why Batch 1 first:** Every downstream analytical step, narrative, and Opus UI design depends on having live, uncorrupted data and mathematically valid `engine_delta` + `move_stats` contracts.

---

## 5. Unresolved Owner Decisions Needed Before Implementation

| # | Decision | Options | Recommendation |
|---|---|---|---|
| **D-1** | **Engine-to-probability calibration** | (a) Stockfish native `UCI_ShowWDL` (gives exact W/D/L probabilities directly from Stockfish 16+!) vs (b) Lichess empirical logistic `1/(1 + exp(-0.00368208*cp))` | **(a) Stockfish `UCI_ShowWDL`** for exact win/draw/loss comparison (matching human W/D/L directly), with Lichess sigmoid as fallback/chart reference |
| **D-2** | **Narratives strategy (`report.py`)** | (a) Deterministic data-grounded templates (zero hallucinations, zero API keys, instant) vs (b) Fix `GROQ_API_KEY` in GitHub Secrets + strict data-hash invalidation + numeric verification guard | **(a) Deterministic grounded summaries** for reliability until a real value-add LLM use case exists (or (b) only with automated grounding checks) |
| **D-3** | **Local `fix/overview-web-audit` branch & `develop` workflow** | Keep `develop` as manual PR branch (stop bot cherry-picking from `main`) vs single-branch `main` + feature PRs | **Stop bot cherry-picking onto `develop`** (or adopt `main` + short-lived PR branches); salvage valid a11y edits from `fix/overview-web-audit` and discard the `"0"` stat-pill edit |
| **D-4** | **Rust fetcher vs Python consolidation** | Keep Rust fetcher (harden with retries/tests) vs replace with Python `httpx` | **Keep Rust fetcher for Batch 1** (already compiles cleanly, only needs ~40 lines of retry/backoff/skip fixes); revisit only if dual-language maintenance hurts later |
| **D-5** | **Frontend architecture for Opus M4 redesign** | Stay pure Python-templated static HTML + modular CSS/vanilla JS vs introduce static bundler (Vite/Astro) | **Stay zero-Node static HTML + clean CSS tokens + modular vanilla JS** (keeps CI simple & fast unless Opus design requires complex client state) |
| **D-6** | **Multi-bracket v2 expansion scope (M5)** | Expand to `1400/1600/1800/2000/2200` × `Blitz/Rapid` vs stay single-bracket `2000–2199 Blitz` | **Plan for multi-bracket/time-control** in M4's UI architecture (bracket/speed selectors) and implement ingestion in M5 — this is OpenCast's strongest moat |
