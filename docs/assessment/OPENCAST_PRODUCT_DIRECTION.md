# OpenCast — Product Direction & Design Handoff

> **Purpose:** Grounded product, UX, competitive, and technical context for subsequent **Claude Opus product-first design exploration**. Intentionally **does not prescribe a final visual theme, color system, or layout aesthetic**.

---

## 1. Current Product Reality & User Workflows

### What Users Can Learn Today (When Data & Math Are Repaired)
OpenCast currently answers four core questions for **Lichess 2000–2199 Blitz** games (`2023-01` → `2026-05`, 280 active ECOs out of 498 cataloged):
1. **Practical vs. Theoretical Performance (Engine–Human Delta):** Which openings score meaningfully better or worse for 2000-rated blitz humans than Stockfish depth-20 evaluation predicts? *(Currently invalidated on odd-ply ECOs by the sign bug — once fixed, surfaces genuinely actionable patterns like Center Game, Vienna Gambit, Polish Opening outperforming theory while Old Benoni, Elephant Gambit, and sharp Sicilians lag engine expectations.)*
2. **Opening Trajectories & Stability:** How has an opening's monthly White win rate moved over the last 3–4 years, and is it rising, falling, or stable?
3. **ECO Family Macro View (A–E):** How do broad opening families compare on win rate, tier coverage, engine gap, and regime shifts?
4. **Single-Opening Orientation:** A quick interactive board preview of a representative line, historical summary, forecast band, structural break dates, and *(currently broken on live Pages)* top move continuations driving 12-month shifts.

### Current User Journeys & Friction Points
- **Discovery (`Overview → Openings → Detail`):** Users land on `index.html` with 3 proof cards and 3 summary charts, jump to `openings.html` to scan/filter, then click a row to open `opening.html?eco=XXX`.
  - *Friction:* `openings.html` dumps **all 498 rows at once** (`24,961px` tall on desktop, `33,864px` on mobile), mixing 218 empty Tier-3 rows with 280 active ECOs by default. Users cannot filter out empty rows with one click, cannot sort or scan by **Trend Direction**, **Monthly Game Volume**, **Draw Rate**, or **Latest Month**, and `READING_OPENCAST.md` explicitly tells users to "sort by forecast direction" — a column that does not exist.
- **Comparison (`Families` & `Engine`):** Users cannot compare **2–4 specific openings side-by-side** (e.g., Sicilian Najdorf vs Kan vs Taimanov, or French vs Caro-Kann). Comparison is limited to the 5 coarse A–E family aggregates.
- **Detail Inspection (`opening.html?eco=XXX`):** Users cannot click moves in the move list to jump to a ply (must step repeatedly via arrows), cannot switch between alternative sub-lines, and see zero indication of **sample size (games/month)**, **draw rate**, **data staleness**, or **rating/speed scope accuracy** (`2000–2199 Blitz` is mislabeled `2000+`).

---

## 2. Live Frontend & UX Audit (Browser-Verified)

Captured via headless Playwright against `https://coeusyk.github.io/opencast/` on `2026-12-15` at Desktop (`1440×900`) and Mobile (`390×844`). Zero JS console/runtime/network errors occurred, but visual and DOM inspection revealed critical UX, analytical communication, and accessibility defects.

### Captured Screenshots (Reference Artifacts)
All saved under `docs/assessment/screenshots/`:
- **Overview:** `live_desktop_overview.png`, `live_mobile_overview.png`
- **All Openings:** `live_desktop_openings_fold.png` (above-the-fold), `live_desktop_openings.png` (full 25k-px strip), `live_mobile_openings_fold.png`, `live_mobile_openings.png`
- **ECO Families:** `live_desktop_families.png` (with ECO A sparkline expanded), `live_mobile_families.png` (shows 652px overflow)
- **Engine Signals:** `live_desktop_engine.png`, `live_mobile_engine.png`
- **Opening Detail:** `live_desktop_opening_E98.png` (headline Tier-1), `live_desktop_opening_B20.png` (Sicilian B20), `live_desktop_opening_B10_tier3.png` (Tier-3 empty state), `live_mobile_opening_E98.png`

### Page-by-Page UX & Analytical Communication Findings

| View | What Works Today | Verified UX, Chart & Communication Deficiencies |
|---|---|---|
| **Overview (`index.html`)** | Clean above-the-fold split; proof cards link directly to detail pages; clear primary CTAs | • **Conflicting counts:** Hero says `"216 openings tracked"`, chips immediately below sum to `498` (`34 rising + 37 falling + 427 stable`, silently counting `218` no-data Tier-3 ECOs as `"stable"`!).<br>• **Misleading freshness:** `"Last updated: 2026-07"` shows report run month, hiding that newest data is partial `2026-05` (`-64%` volume) and `2026-06` is empty.<br>• **Truncated insights:** `_split_insight()` drops sentence 1 whenever `> 60 chars`, leaving generic boilerplate on Panels 1 & 2.<br>• **Unreadable Panel 2 scatter:** Axis spans `[-300, +300]` / `[0.15, 0.85]` to draw a mismatched base-10 curve, crushing all 216 dots into a tiny center blob where outlier labels collide (`"A56C4044"`) and quadrant labels overlap.<br>• **Copy mismatch:** Panel 3 body references `"Category-level heatmap patterns"` beside a bar chart; `50%` label collides with bar E (`0.497`).<br>• **HTML validity:** 6 `<a><p>` violations on live (`fix/overview-web-audit` partially fixes this but introduces a `"0"` flash on `.stat-pill`). |
| **All Openings (`openings.html`)** | Fast instant search, multi-select dropdowns, URL hash persistence, keyboard-focusable rows | • **DOM bloat / discoverability:** Renders 498 rows (~25k px) with 218 empty Tier-3 rows interleaved; no pagination/virtualization or "Active only" default.<br>• **Missing decision columns:** No Trend Direction, Monthly Volume, Draw Rate, or Last Data Month columns.<br>• **Security:** DOM-based reflected XSS via unescaped `window.location.hash` inside row `onclick`.<br>• **Tap targets:** All 518 interactive targets fail `< 44×44px` mobile guidance. |
| **ECO Families (`families.html`)** | Rich structured summary cards; interactive family comparison toggles; expandable sparklines | • **Mobile overflow (`Fail`):** `.families-metrics-bar` (`flex-shrink: 0`) forces `652px` width inside a `390px` viewport, breaking mobile framing.<br>• **Compare chart bug:** Shows only **~5 months (`Jan–May 2026`)** instead of 24 months due to missing month deduplication in `charts.py:492`.<br>• **Misleading metrics:** `"Tracked Openings: 498"` includes 218 empty ECOs; `AVG ENGINE GAP` shows unsigned absolute value (`3.19 pp`) styled in negative pink; `"stable"` pill counts include empty Tier-3 ECOs.<br>• **HTML validity:** 15 `<a><div>` violations in outlier cards. |
| **Engine Signals (`engine.html`)** | Clean diverging bar visual + side-by-side outlier tables; click-through rows | • **Corrupted insight:** 11/12 "Human Outperforms Engine" entries are odd-ply sign-flip artifacts.<br>• **Audience drift:** Copy targets `"opening book construction and engine tuning"` instead of human players.<br>• **Under-utilized scatter:** Structural Break Events dots lack click-to-open-opening navigation and display ~45% multiple-testing false positives.<br>• **Tiny illegible labels:** `23 07`, `24 01` x-axis ticks at 11px faint gray. |
| **Opening Detail (`opening.html`)** | Curated interactive board (`chessboard.js`), clean vertical narrative-to-chart structure, clear Tier-3 missing-data explanation | • **Three contradictory trend claims on one page (`E98`, `B20`):** Stale AI Analysis box (`"showing signs of rising"`), client-side full-series OLS chart line (sloping *down* on E98), and server-side Trend Signal box (`+0.0238 pp/month`, `R²=0.006`, `low`) contradict each other.<br>• **Missing live feature:** `Lines Driving The Trend` (`#lines-box`) is **hidden on every live page** because `deploy.yml` omits `move_stats.csv`.<br>• **No uncertainty/sample context:** Zero display of monthly game volume, draw rate, W/D/L split, or binomial sampling noise; tight y-axes (e.g., `B20` `0.481–0.486`) exaggerate 0.2 pp jitter.<br>• **Board UX:** Starts at ply 0 (starting position!) instead of the ECO defining position; moves in the move list are not clickable; flip/reset icons look nearly identical; lines don't match the ECO moves (`B20` shows Najdorf `B90`, `E98` stops at ply 12).<br>• **Layout/A11y:** 4-column `.historical-grid` holds only 3 cards (empty right slot); heading hierarchy skips `H1 → H3` (no `H2`). |

### Implemented Capabilities That Are Poorly Discoverable or Hidden
1. **Move-level trend drivers (`move_stats.py` + `renderLinesDrivingTrend`)** — fully implemented in backend and `opening.js`, but completely wiped in production by `deploy.yml`.
2. **Keyboard board stepping (`ArrowLeft`/`ArrowRight`)** — implemented in `opening.js:250`, zero visual hint on the page.
3. **Interactive family sparklines (`families.html`)** — collapsed behind `"Show sparkline ↓"` buttons with no preview.
4. **URL-hash filter state (`openings.html` ↔ `opening.html`)** — preserves table filters on back-navigation, but invisible/unannounced (and currently unsafe due to raw interpolation).
5. **Curated opening lines (`opening_lines.json`, all 498 ECOs)** — only visible inside `opening.html`, never surfaced as move notation in `openings.html` or `engine.html`.

---

## 3. Competitive Landscape & Honest Differentiation

Verified against primary product capabilities (2025–2026):

| Competitor / Project | Core Job-to-be-Done | What It Does Better Than OpenCast | Gap OpenCast Can Uniquely Own |
|---|---|---|---|
| **Lichess Opening Explorer & Insights** (`lichess.org`, `lila-openingexplorer`) | Real-time position move-tree lookup across billions of games + personal Insights | Live any-position lookup, full rating/speed filtering, transpositions, instant W/D/L per move, 100% free | **No longitudinal time-series view** of opening meta shifts, **no cross-opening Engine-vs-Human practicality rankings**, no curated macro reports across the ECO universe |
| **ChessBook** (`chessbook.com`) | Personalized rating-aware repertoire builder & leak detection | Combines rating-specific move frequency + engine soundness + spaced-repetition drilling | Paid repertoire manager focused on *building/drilling your tree*, not an open macro observatory of how openings perform vs theory across rating bands over time |
| **Maia Chess** (`maiachess.com`) | Human-like move prediction & sparring by Elo (1100–1900) | Position-specific neural prediction of likely human blunders & sparring | Move-level human policy engine, not a macro statistical catalog/comparison dashboard |
| **OpeningTree / ChessMonitor / Aimchess** | Personal account game history analytics & automated training drills | Connects directly to a user's Lichess/Chess.com account to audit personal leaks | Personal-account tools; none provide macro meta-level theory-vs-practice research across all openings |
| **ChessTempo / ChessBase LiveBook** | Deep master databases, cloud evals, custom repertoire drilling | Comprehensive master theory & training tools | Skewed toward objective/master theory rather than practical club/online divergence |
| **Open-source notebooks** (e.g., `jhadden04/lichess-ratings-to-openings-analysis`) | One-off static notebooks slicing Lichess win rates by rating | Show strong demand for rating-band opening performance analysis | Unmaintained static snapshots — no live monthly pipeline, no engine baseline, no interactive explorer |

### Strategic Differentiation Thesis
**Do NOT compete on:** raw position move-tree browsing (Lichess Explorer wins), personal account repertoire drilling (ChessBook / OpeningTree / Aimchess win), or generic AI chess coaching.

**What CAN genuinely differentiate OpenCast:**
> **OpenCast as the open, statistically honest "Practicality vs. Theory" Observatory for online chess openings** — answering *"Where does Stockfish's objective verdict diverge most from real human results, how does that gap change across rating brackets & time controls, and which concrete move choices are shifting the opening meta?"*

### Evaluation of Candidate Evolution Opportunities

| Opportunity | User Value | Data / Feasibility | Complexity & Maint. Burden | Partial Impl.? | Verdict |
|---|---|---|---|---|---|
| **1. Multi-bracket & time-control practicality matrix** (e.g., `1400/1600/1800/2000/2200` × `Blitz/Rapid` snapshot + annual/quarterly rollups) | **Very High** — answers *"Does the Vienna Gambit still crush at 2000, or only at 1400?"* & *"Where does this opening break down?"* | Lichess Explorer already supports `ratings=` & `speeds=`; fetching annual/quarterly slices across 5 brackets × 2 speeds for ~250 ECOs is ~2,500 calls (~40 min one-time, minimal monthly increment) | **Medium** (Rust fetcher parameterization + bracket dimension in CSV/JSON) | Partial (`--rating`, `--speed` CLI flags already exist in `fetcher/src/main.rs`!) | **Top Differentiator** |
| **2. Draw-aware W/D/L & Stockfish WDL Practicality Gap** | **Very High** — fixes core analytical validity & reveals *drawishness / sharpness / practical reward* alongside engine gap | Already in `data/raw` (`white`, `draws`, `black`) + Stockfish native `UCI_ShowWDL` | **Low** (fix `engine_delta.py` + `ingest.py` + schema) | Yes (core pipeline exists) | **Must-Have Foundation** |
| **3. Move-level meta shifts & "What's driving this opening?"** | **High** — explains *why* an opening scores or shifts (e.g., a new 6th-move sideline gaining +8% popularity) | Already in `data/raw` (`moves[]` per ECO-month) | **Low** (fix `deploy.yml` wipe + calendar-month 12m diff + surface on Opening & Engine views) | Yes (`move_stats.py` + `opening.js` already built!) | **High-ROI Quick Win** |
| **4. Side-by-side Opening Comparison (2–4 ECOs)** | **High** — directly supports real repertoire decisions ("Caro-Kann vs French vs Scandinavian at 1800–2000") | Zero new backend data needed — already inside `openings_data.json` | **Low–Medium** (pure client-side static view/drawer) | No | **Strong Product Feature** |
| **5. Opening Stability, Volatility & Sample-Size Transparency** | **Medium–High** — replaces noisy point forecasting with honest empirical-Bayes smoothed win rates, binomial error bars, and sharpness/volatility profiles | Zero new external data — computed from existing monthly `W/D/L/total` | **Low** | Partial (`recent_volatility`, `low_confidence` computed but hidden) | **Strong Analytical Upgrade** |
| **6. Public Reproducible Data Exports (CSV/Parquet/JSON + Methodology)** | **Medium** — builds credibility with chess data scientists, coaches, and open-source community | Artifacts already generated in CI; add clean downloadable links + OpenAPI/data dictionary | **Low** | Partial (`openings_data.json`, `SCHEMAS.md`, `opencast-spec.yaml`) | **Easy Credibility Win** |
| **7. Deep Move-by-Move / Position-Level Explorer or Personal Account Sync** | **Medium**, but duplicates Lichess Explorer & OpeningTree | Requires backend/OAuth or huge client trees + rate-limit management | **High** (breaks static zero-server constraint) | No | **Defer / Reject** (avoid scope creep) |
| **8. Advanced ML Forecasting (Prophet / Neural / SARIMAX)** | **Low** — reproduced backtests prove monthly win rates are ~90% binomial noise (`~0.81 pp` floor) | Existing data | **High** (CI runtime & overfitting) | No | **Reject** |

---

## 4. Technical Constraints & Inputs for Claude Opus Design Exploration

Any upcoming redesign with Claude Opus should treat these as **hard engineering constraints** (unless the owner explicitly approves changing hosting/stack):

1. **100% Static Hosting on GitHub Pages:** No backend server, no database queries at runtime, no user accounts/OAuth, no `localStorage`/`sessionStorage` dependency (keep URL query/hash state shareable, properly sanitized).
2. **Build-Time Generation + Client Hydration Split:**
   - Python (`src/dashboard/*`) generates static HTML shells and/or pre-rendered charts + JSON bundles (`assets/openings_data.json`, `assets/opening_lines.json`).
   - *Design/Engineering tradeoff for Opus:* Currently `openings_data.json` is ~2.1 MB formatted JSON loaded monolithically on 3 pages, while `overview`/`families`/`engine` bake Plotly HTML server-side (creating 3 styling layers: `shared.css`, inline `<style>` per Python module, and Plotly Python layout dicts). A cleaner redesign can either keep lightweight vanilla JS + modular CSS tokens + split JSON (summary index JSON ~100 KB for tables/compare + per-family or minified detail JSON), OR introduce a clean static build step (e.g. Vite/Astro) ONLY if justified — flag as an owner decision before adding a Node build toolchain.
3. **Data Contract Reality (What the UI Will Have After Restoration):**
   - **Per-ECO core fields:** `eco`, `name`, `eco_group (A–E)`, `moves_uci`, `n_plies`, `is_parent_eco` (prefix flag), `model_tier (1/2/3)`, `data_status (ok/sparse/missing)`, `latest_tracked_month`, `total_games_12m`, `avg_monthly_games`.
   - **Outcome decomposition (post-fix):** `white_win_rate`, `draw_rate`, `black_win_rate`, `white_expected_score = (W + 0.5*D)/N`, plus monthly time series `{month, white, draws, black, total, expected_score, white_win_rate, low_confidence}`.
   - **Engine comparison (post-fix):** `engine_cp_white` (always White's perspective!), `engine_wdl` / `p_engine` (consistent Lichess or Stockfish WDL formula), `human_expected_score`, `delta = human_expected_score - p_engine`, `engine_depth`, `eval_ply_depth`, single unified significance classification.
   - **Trend & Forecast (honest framing):** Smoothed trend (`direction`, `slope_per_month`, `r_squared`, `confidence`), honest baseline 3-month band (`model_name`, `lower`, `upper`, calibrated coverage), validated structural breaks (Andrews/PELT, sparse & meaningful).
   - **Move Drivers:** `lines_driving_trend[]` (`san`, `uci`, `games`, `share_of_games`, `expected_score`, `white_win_rate`, `delta_share_12m`, `delta_score_12m`) — restored in production deploy!
   - **Interactive Board:** Curated lines from `opening_lines.json` (498 ECOs), aligned with ECO defining ply so board opens **at the opening's defining position** (with step back/forward and clickable moves).
4. **What the Redesigned Product Must Clearly Communicate (Non-Negotiable UX Requirements):**
   - **Explicit Scope & Freshness:** Always display exact population (`Lichess 2000–2199 Blitz`, or selected bracket/speed in v2) and **actual latest complete chess data month** (never conflated with CI run date).
   - **Sample Size & Uncertainty First-Class:** Show game volume (`N` games), draw rate, and uncertainty/noise context alongside every win rate and engine delta so tiny-sample outliers and 0.2 pp jitters are never misread as breakthroughs.
   - **Zero Contradictory Signals:** Every narrative/summary, chart trend line, badge, and metric tile on a page must derive from the **exact same single source of truth** (same time window, same formula, same thresholds).
   - **Honest Empty / Tier-3 / Parent-ECO States:** Never count missing-data ECOs as `"stable"`; clearly distinguish parent aggregate ECOs (e.g., `B20` all Sicilians) from specific leaf variations; default tables to active data-bearing openings with opt-in toggle for catalog-only ECOs.
   - **Accessibility & Mobile Parity:** Single `h1` → `h2` → `h3` hierarchy, zero horizontal overflow at `390px`, `≥ 44×44px` mobile tap targets, valid HTML (no block elements inside `<a>`), keyboard-accessible tables/filters/board, and non-color-only sign/status indicators.
   - **Existing Styling Assets to Consolidate (not copy blindly):** `src/assets/shared.css` (~180 lines of dead rules), `src/dashboard/tokens.py`, duplicated `FAMILY_COLORS` vs `ECO_COLORS`, inline `<style>` blocks across `shell.py`/`overview.py`/`openings.py`/`families.py`/`engine.py`/`opening_template.py`.
