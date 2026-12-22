# OpenCast — Technical Assessment & Finding Register

> **Baseline:** Canonical remote `origin/main` (`343db41`, `2026-07-10`) and `origin/develop` (`3f5809e`), plus local checkout delta (`fix/overview-web-audit` at `d913f5d` + 3 uncommitted files).
> **Evidence standard:** Every finding below distinguishes **Confirmed** (directly observed in code, data, tests, or live output), **Inferred** (reasoned from indirect telemetry), and **Unverified** (blocked by log expiry or non-destructive constraints).

---

## 1. Executive Summary

OpenCast has a clean, low-cost static architecture (Rust fetcher → Python analytics → static HTML/JSON on GitHub Pages) that is appropriate for an independent open-source analytics project. However, **the system is currently operationally halted, serving stale/partial data, and publishing mathematically invalid headline insights**:

1. **Operational Halt:** Monthly automation (`update.yml`) failed on `2026-08-10` and `2026-09-10` and is now **`disabled_inactivity`**. Even the "successful" `2026-07-10` run fetched **0 games** for `2026-06` across all 280 ECOs, while `2026-04` (51% volume drop) and `2026-05` (64% drop) are permanently frozen partial-month snapshots.
2. **Broken Headline Metric (`engine_delta.py`):** Leaving `Stockfish(turn_perspective=True)` at its default inverts the sign of `engine_cp` for **103 of 216 (47.7%) Tier-1 ECOs** (every odd-ply opening). Combined with excluding draws (`white/total` vs symmetric expected-score sigmoid) and using `e^(-cp/400)` while `charts.py` plots `10^(-cp/400)`, **9 of the top 10 "Human Outperforms Engine" openings and the site's #1 headline (`E98`, `+8.52 pp` → actually `+1.08 pp`) are artifacts** (Spearman rank correlation vs corrected delta = `0.6383`).
3. **Weak Forecasting Signal & Flawed Evaluation:** Reproduced true out-of-sample backtests (`278 ECOs`, `4,025` forecast origins/horizon) show simple **SES (`0.869 pp` MAE)** and **12-month Mean (`0.870 pp`)** beat production **Holt-Winters (`0.903 pp`)**, and both beat **ARIMA (`0.575 pp` vs `0.557 pp` mean)** on a stratified Tier-1 sample — sitting just above the irreducible binomial sampling noise floor (`~0.813 pp` expected MAE). Meanwhile `model_eval.py` has an off-by-one horizon indexing bug, and the unadjusted Chow scan has a **`10.6%` false-positive rate** under pure white noise at nominal `α = 0.01`.
4. **Silent Production Feature & Narrative Breakages:** `deploy.yml` rebuilds the dashboard without gitignored `move_stats.csv`, wiping `lines_driving_trend` to `[]` for all 498 ECOs on the live site. `report.yml` passes `GEMINI_API_KEY` while `report.py` reads `GROQ_API_KEY` (missing from GitHub Secrets), freezing `narratives.json` at `2026-05-11` with verified contradictions/hallucinations.
5. **Security & Test Hygiene:** Zero unit/integration tests across Rust and Python, unpinned Python dependencies, and a confirmed **DOM-based reflected XSS** in `openings.html` via unescaped `window.location.hash` inside `onclick`.

---

## 2. Pipeline Failure & Repository State Investigation

### 2.1 Verified Git & GitHub State
- **`origin/main` (`343db41`) vs `origin/develop` (`3f5809e`):** `develop` is 1 commit ahead (`3f5809e` — bot cherry-pick of `343db41` executed by `update.yml:229–242`) and 4 behind (`1af16b9` PR #51 merge, `b135ec2` README badges, `f7f030f` July raw fetch, `343db41` July processed commit). Because `update.yml` cherry-picks only the `process` commit onto `develop` (skipping `f7f030f` raw fetch and manual `main` commits), `main` and `develop` diverge structurally on every monthly run.
- **Workflow states (`gh api repos/coeusyk/opencast/actions/workflows`):**
  - `update.yml`: **`disabled_inactivity`** (GitHub Actions 60-day inactivity cutoff after last commit `2026-07-10`).
  - `report.yml`, `deploy.yml`: `active` (`workflow_dispatch` only).
- **August 2026 history:** Confirmed **not in OpenCast**. It belongs to another project [details removed].

### 2.2 Aug 10 & Sep 10 Failure Analysis (Confirmed vs Plausible)
| Evidence | July 10 (`29071308625`) | Aug 10 (`31355967644`) | Sep 10 (`34457321524`) |
|---|---|---|---|
| Result | `fetch`: success (6m26s), `process`: success (5m47s) | `fetch`: **failure (1m25s)**, `process`: skipped | `fetch`: **failure (1m29s)**, `process`: skipped |
| Step breakdown | Logs expired (`HTTP 410`) | Logs expired (`HTTP 410`) | Steps 1–5 succeeded (`Build Rust fetcher`: 46s); **Step 6 `Fetch missing months (incremental)` ran 36s (`08:51:11Z → 08:51:47Z`) then exited code 1** |
| Raw data written | `f7f030f`: wrote `"2026-06": "zero_games"` into `_meta.skipped_months` for all 280 ECOs (**0 games fetched**) | None | None |

- **What is CONFIRMED:**
  1. Both Aug 10 and Sep 10 compiled the Rust fetcher cleanly and failed inside `update.yml:48–128` (`Fetch missing months (incremental)`), after **~36 seconds of execution** on Sep 10 (and nearly identical total duration on Aug 10: 85s vs 89s).
  2. Unauthenticated `GET https://explorer.lichess.ovh/lichess?...` confirmed **`HTTP/2 401 Authorization Required`** (`2026-12-15`); Lichess tightened Explorer API authentication and rate limits in 2026.
  3. `update.yml:81–109` inspects ONLY `data["months"].keys()`, **ignoring `_meta.skipped_months`**, and `fetcher/src/client.rs:63` ALSO ignores `_meta.skipped_months`. Because historical skipped months exist back to `2023-04` (plus all 280 ECOs had `2026-06` skipped), `update.yml` passes a multi-year range (`--from 2023-04 --to 2026-07/08`) causing the fetcher to hammer Lichess with hundreds of unnecessary re-queries.
  4. `fetcher/src/client.rs:84–88` and `fetcher/src/main.rs:188` have **zero retry, zero `429 Retry-After` / exponential backoff, and zero request timeout**. A single non-2xx status or transient network error aborts the entire job with exit code 1 and loses all in-flight progress.
- **What is PLAUSIBLE (unverifiable due to GitHub 90-day log retention → `HTTP 410`):**
  - Because Step 6 ran for **36 seconds** (matching ~30–35 sequential requests at `1s` sleep in `client.rs:123`, or a ~30s connection timeout), the immediate abort was most likely **HTTP `429 Too Many Requests` (rate-limit burst)** or a transient **`5xx`/timeout** mid-fetch rather than an instant first-request `401` (though a `30s` TCP/Cloudflare timeout before `401`/`502` cannot be ruled out without testing `LICHESS_TOKEN`).

---

## 3. Data Integrity & Analytical Correctness Audit

### 3.1 Data Collection & Catalog Integrity
- **Partial-month lock-in (`Confirmed`):** Monthly game totals in `origin/main:data/processed/openings_ts.csv`:
  - `2025-10` to `2026-03`: **4.53M – 5.17M games/month** across `275–280` ECOs.
  - `2026-04`: **2.42M games (`-51%`)**, `232` ECOs (48 ECOs dropped below 400 games).
  - `2026-05`: **1.81M games (`-64%`)**, `209` ECOs (71 ECOs dropped).
  - `2026-06`: **0 games** (`zero_games` across all 280 ECOs), yet `findings.json` reports `"month": "2026-07"`.
  - Root cause: `client.rs:63` skips any month already present in `months` regardless of completeness/staleness, permanently freezing under-indexed months (`2026-04`, `2026-05`). Additionally, when `2026-05` was later fetched on June 11 after being marked `zero_games` on June 1, `client.rs` never removed `"2026-05"` from `_meta.skipped_months` — it appears in **both** `months` and `skipped_months`.
- **Rating bracket mislabeling (`Confirmed`):** `client.rs:75` sends `ratings=2000`. Checking `data/raw/B/B20.json` confirms top moves have `averageRating` `2060–2090` — the **2000–2199** bucket, NOT `2000+` (which requires `ratings=2000,2200,2500`). Charts (`charts.py:200,251`), UI (`opening.js:599`), and docs (`ARCHITECTURE.md:354`) mislabel it `2000+`.
- **ECO Catalog duplicates & prefix double-counting (`Confirmed`):**
  - 3 exact duplicate FEN pairs in `data/openings_catalog.csv` inherited from legacy `openings.json`: `B12` (T1) = `B10` (T3) (`e2e4,c7c6`), `C20` (T1) = `C30` (T1) (`e2e4,e7e5,f2f4`), `D70` (T1) = `D80` (T1) (`d2d4,g8f6,c2c4,g7g6,b1c3,d7d5`). Also `C44` is mapped to `e2e4,e7e5` (actually `C20`) and `D00` to London System (`D02`).
  - **83 of 216 Tier-1 ECOs** are strict move-prefixes of other Tier-1 ECOs (e.g., `B20` `1.e4 c5` contains games of 43 other Tier-1 Sicilian ECOs; `C44` `1.e4 e5` contains 39 child ECOs). Because Lichess Explorer returns cumulative subtree counts, family averages and counts double-count games heavily.
- **Name loss in `ingest.py` (`Confirmed`):** `src/ingest.py:34–37` maps ECO names from 20-entry `openings.json` instead of `openings_catalog.csv`, leaving **260 of 280 ECOs (10,489/11,309 rows)** with `opening_name == eco` in `openings_ts.csv` and `forecasts.csv`.
- **Unreachable Tier 3 & skipped selection (`Confirmed`):** `ingest.py` filters out `< 400` games/month before `select_openings.py` checks `< 400` for Tier 3, AND `main.py:237` skips `select_openings.py` whenever `openings_catalog.csv` exists (always true in CI). All 218 Tier-3 ECOs have `data_status == "missing"` (0 rows).
- **Interior calendar gaps & `shift(12)` bug (`Confirmed`):** 9 of 280 ECOs have interior missing months in `openings_ts.csv` (up to 12 missing months in `E66`, 10 in `A89`). `select_openings.py:43`, `timeseries.py:65`, `trend_classifier.py:89`, and `move_stats.py:120` (`.shift(12)`) treat row index as contiguous monthly time, distorting slopes, breaks, and 12-month move deltas whenever months are dropped.

### 3.2 Forecasting & Structural Break Reproduction

**Reproduction Methodology:** Ran read-only expanding-window rolling-origin evaluation on `origin/main:data/processed/openings_ts.csv` (`2023-01`..`2026-05`, `278` ECOs with `≥ 30` months, `start_offset=24`, **4,025 forecast origins per horizon**) using **corrected** out-of-sample indexing (`y[t + h - 1]` for `h ∈ {1,2,3}`), plus a stratified 31-ECO Tier-1 sample including `pmdarima.auto_arima`, plus a 500-trial Monte Carlo simulation of `_detect_breaks` under a stationary white-noise null (`n=41`, `α=0.01`).

#### Table A — Reproduced True Out-of-Sample Accuracy (278 ECOs, `h = 1..3`)

| Model | h=1 MAE (pp) | h=2 MAE (pp) | h=3 MAE (pp) | Avg MAE (pp) | Avg RMSE (pp) | Uncal. 95% Cov. | Calib. 95% Cov. (`interval_calibration.json`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Simple Exp. Smoothing (SES)** | 0.8474 | 0.8621 | 0.8965 | **0.8686** | 1.2819 | 91.01% | — |
| **Trailing 12m Mean** | 0.8450 | 0.8668 | 0.8979 | **0.8699** | 1.2840 | 89.84% | 91.43% |
| **Expanding Full Mean** *(prod `mean`)* | 0.8450 | 0.8674 | 0.9025 | **0.8716** | **1.2777** | 90.77% | — |
| **Damped Holt-Winters** | 0.8606 | 0.8779 | 0.9168 | 0.8851 | 1.3123 | 89.85% | — |
| **Holt-Winters (add trend)** *(prod 251/280)* | 0.8724 | 0.8962 | 0.9405 | 0.9030 | 1.3380 | 89.54% | 91.40% |
| **Naive (last value)** | 1.1432 | 1.1502 | 1.1961 | 1.1632 | 1.7266 | 81.48% | 88.02% |
| *Theoretical Binomial Sampling Noise Floor* | — | — | — | *~0.813* *(0.798 × 1.019 pp SE)* | *1.019* *(1σ SE)* | — | — |

#### Table B — Stratified Tier-1 Sample Including ARIMA (31 Tier-1 ECOs, True `h = 1..3`)
`mean_12m`: **0.5574 pp** < `ses`: **0.5665 pp** < `hw_damped`: **0.5707 pp** < **`arima`: 0.5746 pp** < **`holt_winters`: 0.5867 pp** < `mean_all`: `0.5923 pp` < `naive`: `0.7314 pp`.

**Confirmed Forecasting & Statistical Defects:**
1. **Off-by-one horizon indexing (`src/model_eval.py:173`):** `y[train_end + horizon]` evaluates actual steps `h = 2, 3, 4` while labeling them `h = 1, 2, 3` (`y[:train_end]` ends at `train_end - 1`, so `h=1` is `y[train_end]`).
2. **Train/serve model mismatch (`model_eval.py` vs `timeseries.py`):** `model_eval.py:63` evaluates **12-month trailing mean** and `auto_arima(d=None)`, whereas `timeseries.py:160,342` executes **full-series mean** and ADF-forced `d ∈ {0,1}`.
3. **Broken selection logic & frozen artifacts (`model_selection.py` + `model_choice.json`):** Even in the May 8 `model_eval_summary.csv`, `mean` beat both `arima` and `holt_winters` on all 3 horizons (`0.885/0.894/0.924` vs `0.909/0.904/0.925` vs `0.911/0.932/0.966`). Yet the May 8 `model_choice.json` assigned **all 216 Tier-1 ECOs to `holt_winters`** (`249 HW`, `29 mean`, `0 ARIMA`, `0 naive`), and the current `model_selection.py:72–99` never evaluates `mean` in Tier 1 (falling back to worst-performing `naive` at `1.16 pp`!). Moreover, `model_eval.py`/`model_selection.py` never run in CI, freezing `model_choice.json` and `interval_calibration.json` since `2026-05-08`.
4. **Flawed confidence intervals:** `holt_winters`, `mean`, and `naive` emit **constant-width CIs across `h=1,2,3`** from 1-step in-sample residuals (`±1.96 × resid_std`), ignoring multi-step error growth, heteroskedastic game counts (`40.9%` of rows have `< 2000` games), and `[0,1]` bounds. Linear calibration `0.95 / coverage` (`model_selection.py:143`) is non-quantile and still leaves calibrated coverage under-covered (`86.8%–92.2%` vs nominal `95%`).
5. **Unadjusted Chow structural-break false positives (`src/timeseries.py:85–96`):** Scanning ~29 breakpoints and taking $\min p < 0.01$ without Andrews (1993) sup-F critical values produces an empirical **`10.6%` false-positive rate (53/500)** under pure white noise (10.6× nominal!). Against `51/216` (`23.6%`) detected breaks on `origin/main`, ~45% of published "regime changes" are expected false positives.
6. **Fundamental signal-to-noise reality:** Monthly opening win rates at 2000 blitz have a mean binomial 1σ sampling error of `1.019 pp` (median `0.856 pp`, expected pure-noise MAE `~0.813 pp`). Because SES/12m-mean MAE (`0.869 pp`) is within `~0.06 pp` of pure binomial noise, **extrapolative additive-trend forecasting (HW/ARIMA) adds variance rather than predictive skill**.

### 3.3 Engine–Human Delta Mathematical Audit & Recomputation

**Confirmed Critical Defects in `src/engine_delta.py` & `src/dashboard/charts.py`:**
1. **Side-to-move sign inversion (`src/engine_delta.py:81–85`):** `python-stockfish 5.2.0` defaults to `turn_perspective=True`, so `get_evaluation()` returns Stockfish scores from **Black's perspective** whenever the catalog move string has an **odd** ply count (`103/216` Tier-1 ECOs: mean `engine_cp = -21.8`, mean `delta = +0.96 pp`; vs `113` even-ply White-to-move ECOs: mean `engine_cp = +41.3`, mean `delta = -3.80 pp`).
2. **Incompatible outcome metrics (omitted draws):** `human_win_rate_2000 = white / total` excludes draws (mean `5.70%`, max `9.01%`), while `p_engine = 1 / (1 + e^(-cp/400))` is centered at `0.50` (expected score $P(\text{win}) + 0.5 P(\text{draw})$). This injects a systematic **`-0.5 × draw_rate` negative bias** (mean **`-2.85 pp`**, up to `-4.50 pp`).
3. **Conflicting sigmoid formulas:** `engine_delta.py:51` computes `1 / (1 + exp(-cp/400))` (too flat — `+100 cp → 56.2%`), while `charts.py:166` plots base-10 `1 / (1 + 10^(-cp/400))` (`+100 cp → 64.0%`). Neither uses Lichess's empirical win-chance curve `1 / (1 + exp(-0.00368208 * cp))` (`+100 cp → 59.1%`) or Stockfish's native `UCI_ShowWDL` WDL probabilities.
4. **Inconsistent evaluation ply depth & unweighted monthly mean:** Catalog move strings range from **1 ply** (`1.b4`, `1.c4`) to **19 plies** (not "after move 8" as documented), and `ts.groupby("eco")["white_win_rate"].mean()` ignores varying monthly game volumes (max unweighted-vs-weighted diff `0.14 pp`, small compared to the sign/draw errors).

**Recomputed Impact (216 Tier-1 ECOs — Current Published vs Sign-Corrected Expected Score with Lichess Sigmoid):**
- Spearman rank correlation between published `delta` and corrected `delta`: **`0.6383`**.
- **Headline `E98` (17 plies, Black to move):** Published **`+8.52 pp`** (`#1` positive outlier) → Corrected **`+1.08 pp`** (noise).
- **`D09` Albin Countergambit (9 plies, Black to move):** Published **`+6.06 pp`** (`#4`) → Corrected **`-1.79 pp`** (sign flipped!).
- **True top positive human outperformers (chess-coherent!):** `C21` Center Game (`+9.36 pp`), `C22` Center Game Berger (`+7.60 pp`), `C25` Vienna Gambit (`+7.49 pp`, previously `-0.06 pp`), `A00` Polish Opening (`+6.22 pp`, previously `-2.77 pp`!), `C33` King's Gambit Accepted (`+5.06 pp`).
- **Consistency proof (`B48` vs `B47` vs `B41` Sicilian Taimanov/Kan, all `+55 cp` for White):** Previously `B48` (11 plies) was `-1.76 pp` while `B47` (10 plies) was `-8.43 pp`; after sign + draw correction, `B48` (`-7.71 pp`), `B47` (`-7.63 pp`), and `B41` (`-7.57 pp`) agree within `0.14 pp`.

### 3.4 Generated Narratives Audit (`src/report.py`, `report.yml`, `findings/narratives.json`)
- **Broken CI wiring:** `report.yml:14` injects `GEMINI_API_KEY` (only `GEMINI_API_KEY` and `LICHESS_TOKEN` exist in GitHub Secrets), while `report.py:52` reads `GROQ_API_KEY`. CI permanently runs templated fallback for `findings.json` and leaves `narratives.json` untouched (**frozen since `2026-05-11`**).
- **Verified hallucinations & direct contradictions on live site:**
  - `A44` (live `#1` negative outlier `-11.02 pp`, `falling`): narrative claims *"showing no clear trend, with a minor gap"*.
  - `E98` (live `stable`, `low` conf): narrative claims *"showing signs of rising... adopt this opening"*.
  - `B20` (live `stable`, `-4.46 pp`): narrative claims *"shows signs of falling... good choice for players who want to test their skills against a strong engine"*.
  - `A08` (live `rising`, delta `+0.0164`): narrative claims *"stable... A 1.63% increase in win rate is negligible"* (confusing engine delta with win-rate change and citing stale May `0.016265`).
- **Missing invalidation & minor bugs:** No per-ECO data hash or source-month stamp in `narratives.json`; `report.py:332` hardcodes `"Across the 20 tracked openings"`; `report.py:354` uses local `datetime.now()` labeled `"UTC"`; `report.py:329` writes empty `"()"` when all series are stable.

---

## 4. Engineering Quality, Security, Testing & Operations

### 4.1 Local Verification & Static Check Results (`2026-12-15`)

| Check / Command | Environment | Exit | Observed Result |
|---|---|---:|---|
| `cd fetcher && cargo test` | `cargo 1.95.0` / `rustc 1.95.0` | `0` | Compiled `fetcher v0.2.0` cleanly; **`running 0 tests` (`0 passed, 0 failed`)** |
| `cd fetcher && cargo clippy --all-targets` | `cargo 1.95.0` | `0` | Zero warnings |
| `ruff` / `mypy` | `.venv` (`Python 3.13.2`) & system | N/A | **Not installed** (`.ruff_cache` & `.mypy_cache` exist from June 2026 local IDE runs, but no config files `pyproject.toml`/`ruff.toml`/`mypy.ini` exist in repo) |
| `pytest` discovery | System `pytest 8.4.0` | N/A | **0 test files** in repository (`find . -iname "*test*"` returned empty) |
| Live Playwright inspection | Pyenv Playwright + Chromium | `0` | 0 console/page/network errors across 12 page×viewport runs; confirmed `linesBoxVisible=false` on all opening pages, `652px` mobile overflow on `families.html`, `aWithBlock` violations (6 on overview, 15 on families), heading skip `H1→H3` on `opening.html` |

### 4.2 Architecture, Contracts, Security & Performance
- **DOM-based Reflected XSS (`Confirmed`, High severity):** `src/dashboard/pages/openings.py:398–404` interpolates raw `window.location.hash.slice(1)` directly into inline `onclick="location.href='...'"` and `onkeydown="..."` without JS/HTML escaping, and inserts unescaped `r.name` into `tbody.innerHTML`. Crafted hash `#a');alert(1);//` triggers script execution on any row click.
- **Supply-chain / CDN hygiene (`Confirmed`, Medium):** Plotly CDN (`cdn.plot.ly/plotly-2.35.2.min.js`) loaded without Subresource Integrity (`integrity`/`crossorigin`). `requirements.txt` has **zero version pins** (CI installs latest floating packages via `uv`, risking silent `pmdarima`/`numpy`/`pandas` ABI breaks — note local `.venv` has `pandas 3.0.2` / `numpy 2.4.4` while CI may resolve different versions). GitHub Actions uses mutable major tags (`@v4`/`@v5`, currently triggering Node.js 20 deprecation annotations).
- **Secrets hygiene (`Confirmed`, OK locally, broken in CI):** `.env` is gitignored (not tracked). No hardcoded secrets found in source.
- **Deployment / Pipeline duplication (`Confirmed`, High):**
  - `deploy.yml` runs `run_visualizer()` on a clean checkout lacking gitignored `move_stats.csv` → silently overwrites `openings_data.json` with empty `lines_driving_trend: []` on every live Pages deploy!
  - `update.yml` runs `main.py` (which runs `report.py` without secrets + `visualizer.py`), commits `dashboard/` and `findings/`, then triggers `report.yml` (runs `report.py` again with wrong secret), then triggers `deploy.yml` (runs `visualizer.py` again without `move_stats.csv` and without committing!).
- **Schema collisions & dead scripts (`Confirmed`, Medium):**
  - `long_tail_stats.csv` written with 5 columns by `ingest.py` (for Tier-2) vs 11 columns by `timeseries.py` (for Tier-3, never reached); `data_access.py:252` expects the 11-column schema.
  - `scripts/compute_selection_flags.py` and `scripts/temp_bootstrap_openings.py` glob flat `data/raw/*.json`, broken since migration to `data/raw/{A-E}/{ECO}.json`.
  - Four conflicting "significant delta" thresholds (`±4pp`, `±5pp`, `±1pp`, `±0.5pp`) and duplicated `FAMILY_COLORS` dicts across 3 Python files + inline JS, separate from `tokens.py::ECO_COLORS`.
  - Double font loading: `shell.py:143–144` `<link>` AND `shared.css:2–3` `@import` load the exact same Google Fonts & Fontshare stylesheets twice on every page.
- **Storage & performance (`Confirmed`, Medium):** Git object store is `~51 MiB` (`35 MB` raw JSON + `15 MB` outputs, `openings_data.json` is `~2.1 MB` indented JSON fetched with `cache: "no-store"` on every `openings.html`, `engine.html`, and `opening.html` page load!). `process` job took `5m47s` on July 10 (well within the 45-min budget because `model_eval.py` and `ARIMA` never ran; enabling full ARIMA + rolling eval in CI would require careful budgeting).
- **Architectural Fit Verdict:** Static generation + GitHub Pages + Python analytics is **the right architecture** for OpenCast's scale (~500 ECOs, monthly cadence, $0 hosting). The Rust fetcher adds build/toolchain overhead (~46s per CI run) for what is a single-threaded 1-req/s HTTP loop (`client.rs` makes zero use of async concurrency); keeping Rust is fine if hardened with retries/backoff/tests, or consolidating into Python `httpx` would eliminate dual-language maintenance for negligible speed difference (since Lichess rate-limiting dominates wall time).

---

## 5. Prioritized Finding Register

| ID | Class | Sev | Finding & Exact Evidence | Impact | Conf. | Repro | Recommended Action |
|---|---|---|---|---|---|---|---|
| **F-01** | Confirmed defect | **P0** | **Stockfish `turn_perspective=True` sign inversion** (`src/engine_delta.py:81–85`) | Inverts `engine_cp` on 103/216 odd-ply Tier-1 ECOs; invalidates headline `E98` (`+8.52 → +1.08 pp`) and 11/12 "Human Outperforms" rows (`ρ=0.638`) | High | Reproduced | Pass `turn_perspective=False` (or normalize via `board.turn`), add unit test asserting odd/even ply sign invariance |
| **F-02** | Confirmed defect | **P0** | **Engine-human delta excludes draws & uses mismatched sigmoids** (`src/ingest.py:153`, `src/engine_delta.py:51`, `src/dashboard/charts.py:166`) | Systematic `-2.85 pp` mean bias (up to `-4.5 pp`); chart reference curve (`10^(-cp/400)`) disagrees with computed `p_engine` (`e^(-cp/400)`) by up to `13.8 pp` | High | Reproduced | Compute expected score `(W + 0.5*D)/total` (game-weighted), unify on Stockfish `UCI_ShowWDL` or Lichess sigmoid (`0.00368208`) across backend and charts |
| **F-03** | Operational blocker | **P0** | **Fetcher lacks retry/429 backoff/timeout; `update.yml` & `client.rs` ignore `_meta.skipped_months`; `update.yml` `disabled_inactivity`** (`fetcher/src/client.rs:63,84`, `.github/workflows/update.yml:81–109`) | Monthly ingestion failed Aug 10 & Sep 10 (~36s into fetch) and is now auto-disabled; re-queries multi-year history on every run | High (code/state); Med (exact Aug/Sep HTTP code due to 410 log expiry) | Verified (code + API + 401 probe) | Add bounded retry + `Retry-After` exponential backoff + timeouts in `client.rs`; check/manage `_meta.skipped_months` consistently; verify `LICHESS_TOKEN`; re-enable workflow |
| **F-04** | Confirmed defect | **P0** | **Partial-month snapshots (`2026-04`, `2026-05`) locked in permanently; `2026-06` `zero_games` bumped site to `2026-07`** (`fetcher/src/client.rs:63,97–105`, `update.yml:111–138`, `findings/findings.json`) | `-51%` and `-64%` volume drops corrupt recent win rates/trends; 71 ECOs vanish in May; site claims `2026-07` freshness with 0 June games | High | Verified in `origin/main` | Add rolling re-fetch window for last 2–3 months (or volume completeness check vs trailing median); clear `skipped_months` on fill; abort `process` / don't advance `month` when 0 real months fetched |
| **F-05** | Confirmed defect | **P0** | **`deploy.yml` wipes `lines_driving_trend` to `[]` on live Pages** (`.github/workflows/deploy.yml:36`, `src/dashboard/builder.py:43–47`) | Entire implemented Track 2 move-driver table disappears on every live deploy (`280` populated in `origin/main` vs `0` live) | High | Verified live | Run `src.move_stats` inside `deploy.yml` (or deploy pre-built artifact directly without rebuilding missing inputs) |
| **F-06** | Confirmed defect | **P1** | **DOM-based reflected XSS & unescaped `innerHTML` in `openings.html`** (`src/dashboard/pages/openings.py:398–413`) | URL hash injection executes arbitrary JS on row click; unescaped `r.name` in `innerHTML` | High | Verified in code | Replace inline `onclick`/`innerHTML` string concat with DOM API (`textContent`, `addEventListener`, validated `URLSearchParams`) |
| **F-07** | Confirmed defect | **P1** | **`report.yml` passes `GEMINI_API_KEY` instead of `GROQ_API_KEY`; frozen/hallucinating `narratives.json`** (`.github/workflows/report.yml:14`, `src/report.py:52`, `findings/narratives.json`) | Narratives frozen since `2026-05-11`; live site displays direct factual contradictions (`A44`, `E98`, `B20`, `A08`, `C50`, `D09`) | High | Verified live | Either wire `GROQ_API_KEY` + data-hash invalidation + strict post-generation numeric verification, or replace with deterministic grounded prose |
| **F-08** | Confirmed defect | **P1** | **Forecasting evaluation off-by-one bug, train/serve mismatch, broken selection & frozen May 8 choice** (`src/model_eval.py:63,75,173`, `src/model_selection.py:72–99`, `src/timeseries.py:160,342`) | Evaluates `h=2,3,4` as `h=1,2,3`; wrong model definitions; production runs HW (`0.903 pp`) when simpler SES/12m-mean (`0.869 pp`) wins; Tier-1 ignores `mean` | High | Reproduced | Fix `y[t + h - 1]`, unify model implementations, select best baseline (SES / damped HW / trailing mean) honestly, replace linear CI scaling with conformal quantiles |
| **F-09** | Confirmed defect | **P1** | **Compare Families chart shows ~5 months instead of 24** (`src/dashboard/charts.py:492–495`) | `all_months` not deduplicated (5× per month across A–E), slicing `[-24:]` to Jan–May 2026 | High | Verified live screenshot | Deduplicate months with `set(...)` before sorting and slicing `[-compare_months:]` |
| **F-10** | Confirmed defect | **P1** | **`families.html` mobile horizontal overflow (`652px` in `390px` viewport)** (`src/dashboard/pages/families.py:543–552`) | Severe mobile layout breakage (`.families-metrics-bar` overflows 262px right) | High | Verified Playwright | Remove `flex-shrink: 0` / set `max-width: 100%` and responsive 2×2 grid on `≤768px` |
| **F-11** | Analytical limitation | **P1** | **Unadjusted Chow structural-break test has `10.6%` false-positive rate** (`src/timeseries.py:85–96`) | ~45% of reported "regime changes" (51/216 ECOs) expected to be noise under stationary null | High | Reproduced (Monte Carlo) | Apply Andrews (1993) sup-F critical values or PELT/BIC change-point penalty + require practical effect-size minimum (e.g. `≥ 1.0 pp` shift) |
| **F-12** | Confirmed defect | **P1** | **Zero test suite & unpinned Python dependencies** (`requirements.txt`, `fetcher/`, `src/`) | Silent analytical, contract, and CI regressions ship undetected | High | Verified (`0` tests) | Add `pytest` + Rust `#[test]` baseline covering invariants (F-01..F-11), add CI check workflow (`pytest`, `ruff`, `cargo test`), pin dependencies (`uv.lock`) |
| **F-13** | Confirmed defect | **P2** | **ECO catalog duplicates (3 FEN pairs), prefix double-counting (83/216 T1), and `ingest.py` legacy name lookup (260/280 ECOs)** (`data/openings_catalog.csv`, `openings.json`, `src/ingest.py:34–37`) | Duplicate `C20/C30`, `D70/D80`, `B12/B10`; broken Caro-Kann `B10` missing page; raw CSVs lack opening names | High | Verified in `origin/main` | Align catalog to `lichess-org/chess-openings` canonical ECOs; read names from catalog in `ingest.py`; clearly mark/separate parent vs leaf ECOs in aggregates |
| **F-14** | Confirmed defect | **P2** | **`select_openings.py` skipped in CI; `long_tail_stats.csv` 5-col vs 11-col schema clash; dead `scripts/*.py`** (`main.py:237`, `src/ingest.py:163`, `src/timeseries.py:572`, `scripts/compute_selection_flags.py:48`) | Tier flags frozen since May 5; Tier-3 unreachable; helper scripts broken on `{A-E}/` subdirectories | High | Verified in code | Run selection explicitly without file-exists skip; unify single owner/schema for `long_tail_stats.csv`; fix or remove dead scripts |
| **F-15** | Confirmed defect | **P2** | **Rating bracket mislabeled `2000+` (actually `2000–2199`), 4 inconsistent delta thresholds, missing-data ECOs counted as "stable"** (`charts.py`, `overview.py`, `families.py`, `opening.js`) | Misleads users (`427 stable` includes `218` empty Tier-3 ECOs; `216` vs `280` vs `498` tracked counts conflict across pages) | High | Verified live | Fix labels to `2000–2199 Blitz`, exclude `data_status == "missing"` from `"stable"` counts, centralize delta thresholds in `config.json` |
| **F-16** | Maintainability improvement | **P2** | **CI branch divergence (`update.yml` cherry-pick to `develop`), duplicate stage execution, git repo bloat (`51 MiB`)** (`.github/workflows/{update,report,deploy}.yml`) | `main`/`develop` diverge every month; `report.py` & `visualizer.py` run twice per release; `openings_data.json` (~2.1 MB) fetched with `no-store` | High | Verified | Stop bot cherry-picking onto `develop`; consolidate `update → report → deploy` cleanly; minify `openings_data.json` + enable cache/ETag; evaluate moving raw/output history out of main branch if size grows |
| **F-17** | Confirmed defect | **P2** | **UX/A11y defects: Overview insight truncation (`_split_insight`), colliding Panel 2 labels, `H1→H3` skip on `opening.html`, `a>p`/`a>div` invalid HTML, double font loads, missing SRI, unpaginated 498-row table, `fix/overview-web-audit` `"0"` pill flash** (`overview.py`, `families.py`, `openings.py`, `opening_template.py`, `shell.py`, `shared.css`) | Degraded readability, accessibility violations, wasted network requests, 25k-px table scroll | High | Verified Playwright | Fix in pre-redesign stabilization and fold structural IA/table/chart redesign into Opus design workstream |
| **F-18** | Analytical limitation | **P2** | **Monthly 2000-blitz win rates sit near binomial sampling noise floor (`~0.81 pp`), limiting point-forecast differentiation** (Reproduced Section 3.2) | 3-month point forecasts add little practical value over trailing averages/SES; chart y-axis zooms (e.g. B20 `48.1%–48.5%`) dramatize noise | High | Reproduced | Reframe forecasting as secondary stability/trend signal with explicit sample-size & binomial error bars; invest differentiation in multi-bracket practicality & move-level meta shifts |
| **F-19** | Suspected defect requiring further evidence | **P1** | **Exact root cause of Aug 10 / Sep 10 HTTP error (429 vs 401 vs 5xx/timeout) and current validity of GitHub Secret `LICHESS_TOKEN`** | Cannot confirm without authenticated test run or fresh CI log | Med | Blocked (`HTTP 410` logs; no secret read) | Run one controlled `workflow_dispatch` test (after adding logging + retries in `client.rs`) or verify token locally |
| **F-20** | Unsupported or low-value proposal | **Low** | **More complex time-series models (Prophet, LSTMs, Transformers, seasonal SARIMAX) for 41-point noisy monthly series** | Worse overfitting & CI cost with zero gain over `0.81 pp` binomial noise floor | High | Supported by repro | **Reject.** Keep simple regularized/empirical-Bayes or SES/damped-HW baselines with honest uncertainty |
