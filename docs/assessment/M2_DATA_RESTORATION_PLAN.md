# Data integrity and publication restoration: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Store every month completely, show which months are verified, and publish pages with their move tables and a plain explanation again.

**Architecture:** The Rust fetcher learns to retry and to replace a month only with a better copy. A new Python stage compares stored games with the public Lichess totals and writes one status file. Models read complete months only. Explanations are built from the published record by fixed rules.

**Tech stack:** Rust (reqwest, tokio), Python 3.12 (pandas), GitHub Actions, pytest with Playwright.

**Spec:** issues #54, #55, #56 and #57, and `ARCHITECTURE.md`, "Engine-human comparison contract".

**Status:** draft of 2026-12-15, not approved. Nothing is implemented. Starts from `develop` after #58 and #59 are merged, because it changes the same files.

## What was found

| Topic | Finding | Evidence |
|---|---|---|
| Partial months | Stored games are 5.2% to 6.2% of all rated Lichess games in every month from 2023-01 to 2026-03. April 2026 has 2.7%, May 2.0%, June and later nothing. | `data/raw/` against `https://database.lichess.org/standard/counts.txt` |
| Simple check | Share divided by the median share of the previous 12 complete months: the lowest full month has 0.94, April 0.49, May 0.37. A limit of 0.90 separates them. | Tested on the stored months from 2023-07 on |
| Effect of partial months | 43 openings drop below the 400-game floor in April and 66 in May. The spread of win rates around their own history grows from 1.10 to 1.54 and 1.84 standard deviations. | `openings_ts.csv` |
| Never repaired | The fetcher skips any month that is already in the file. | `fetcher/src/client.rs:63` |
| Index delay | The run on 2026-07-10 received zero games for June for all 280 openings. "Complete by the 10th" does not hold. | `_meta.skipped_months` on `main` |
| Failure handling | No retry, no timeout, no handling of HTTP 429. The first error ends the run, and the commit step is then skipped, so progress is lost. | `client.rs:81`, `update.yml:130` |
| Last failures | The September run failed 36 seconds into the fetch. The logs have expired, so the cause is unknown. | GitHub run 34457321524 |
| Authentication | The explorer needs a Lichess token without any scopes. The specification documents the host `explorer.lichess.org`. The fetcher uses `explorer.lichess.ovh`, and so does an example script in the Lichess repository. The probe confirms which one works. | `lichess-org/api` repository, lichess-org/lila#19610 |
| Limits | One request at a time. After a 429, wait one minute, sometimes longer. No number of requests was found in the API specification. | `lichess-org/api`, "Rate limiting" |
| Skipped months | `main.py` counts them as covered, `update.yml` does not. May 2026 is marked as skipped and stored in all 280 files. | `main.py:119`, `update.yml:87` |
| Data loss hazard | With `--min-games` above zero the early stop deletes an opening's whole file. One skip is enough for a range of one or two months. | `fetcher/src/main.rs:171-206` |
| Branch drift | The raw data commit is made on `main` only. The sync step copies just the later output commit to `develop`. | `update.yml:130-242` |
| Engine version | `ubuntu-latest` now installs Stockfish 17. The data was made with 16, which Ubuntu 24.04 packages. | CI log of #58 |
| Move tables | `deploy.yml` rebuilds the pages without `move_stats.csv`. The table can be rebuilt from committed data in about one second. | `deploy.yml:33`, `.gitignore:11` |
| "12-month" changes | 11,255 of 81,390 values (14%) compare months that are not 12 months apart, because rows are shifted and not dates. The largest distance is 40 months. | `src/move_stats.py:120` |

## Decisions needed from the owner

1. **Authenticated requests.** First a probe of about 10 requests, then the repair: 280 openings for 8 months (April to November 2026) are 2,240 requests, at least 37 minutes at the present pause of one second. Both need a valid `LICHESS_TOKEN`. Recommended: approve them separately, and decide on the repair after seeing the probe.
2. **If Lichess still returns partial months.** It is not known whether April and May were fetched too early or are incomplete at the source. Recommended: keep them stored, marked as partial and out of the models. Rebuilding them from the monthly game dumps is a much larger job and is not part of this plan.
3. **Partial and unverified months in models.** Recommended: use complete months only for trends, forecasts, human scores and move changes. Until the repair, the series then end in March 2026, and the pages say so.
4. **Engine version.** Recommended: stay on Stockfish 16 by running the pipeline on Ubuntu 24.04, and treat an upgrade as a separate change with its own comparison.
5. **Turning the schedule on again.** Recommended: only after one supervised manual run has worked from start to finish.

## Global constraints

- No authenticated request, no enabled schedule and no deployment without the owner's approval for that step.
- Tests never contact Lichess. The fetcher tests use a local server.
- A stored month is never replaced by one with fewer games.
- "Latest observed month" and "complete" stay separate statements everywhere.
- The old narratives are not restored. No page needs an API key.

## Review focus

- A repair request returns fewer games than the stored copy: the stored copy stays. (Task 1)
- The token is invalid: the run stops at once with a clear message and does not retry 280 times. (Task 1)
- The public totals cannot be downloaded: earlier results stay, new months are "unverified", nothing new is called complete. (Task 2)
- The newest month is partial but an older one was repaired: both statuses are right, and models use the repaired one. (Task 2)
- An opening has no engine comparison or no observed month: its explanation leaves that part out and contains no "None" or "nan". (Task 5)

## Tasks

### Task 1: Fetcher that retries and repairs (#54)

**Files:** modify `fetcher/src/client.rs`, `fetcher/src/main.rs`, `.github/workflows/test.yml` (one step for the Rust tests). Tests live in the Rust files under `#[cfg(test)]` and use a `std::net::TcpListener`, so no new dependency is needed.

**Interfaces:**
- `fetch_opening_month(client: &Client, base_url: &str, data_dir: &Path, moves, month, rating, speed, eco, min_games, refresh: bool) -> Result<MonthFetchOutcome, FetchError>`
- New outcomes `Replaced` and `KeptStored`. `FetchError::Auth` for 401 and 403, `FetchError::Failed(String)` after the last retry.
- New flag `--refresh`: ask again for months that are already stored.

**Values:** request timeout 30 s. Up to 4 retries for 429, 5xx, timeouts and connection errors. Wait for 429: `Retry-After` if present, otherwise 60 s, then 120 s, 240 s, 300 s. Wait for the others: 2, 4, 8, 16 s. Default host `https://explorer.lichess.org/lichess`, changeable with `--base-url`. Waiting times are passed in, so tests run without delay.

- [ ] Write failing tests: `retries_429_then_succeeds` (429, 200 gives `Fetched` and two requests), `auth_error_is_not_retried` (401 gives `Auth` and one request), `gives_up_after_last_retry` (five 503 give `Failed`), `refresh_replaces_smaller_month` (stored 100, new 250 gives `Replaced`), `refresh_keeps_larger_month` (stored 250, new 100 gives `KeptStored` and an unchanged file), `success_clears_skip_record`.
- [ ] Run `cargo test --manifest-path fetcher/Cargo.toml`. Expected: the new tests fail.
- [ ] Implement. One failed month is reported and the run goes on with the next. `Auth` ends the run. The exit code is 1 if any month failed.
- [ ] Remove the early stop that deletes files, together with `--max-skipped-ratio`. Update `scripts/temp_bootstrap_openings.py` if it passes the flag.
- [ ] Run the tests again (expected: pass) and commit.

### Task 2: Completeness check (#55)

**Files:** create `src/completeness.py`, `tests/test_completeness.py`, `data/processed/month_status.csv`. Modify `main.py`, `src/timeseries.py`, `src/select_openings.py`, `src/engine_delta.py`, `src/move_stats.py`.

**Interfaces:**
- `parse_public_totals(text: str) -> dict[str, int]`
- `month_status(stored: dict[str, int], public: dict[str, int], previous: pd.DataFrame | None) -> pd.DataFrame` with the columns `month, stored_games, lichess_rated_games, share, ratio, status, checked_at`. `status` is `complete`, `partial` or `unverified`.
- `only_complete(df: pd.DataFrame, status: pd.DataFrame) -> pd.DataFrame`, used by every stage that models or pools months.

**Rule:** `ratio` is the share divided by the median share of the previous 12 complete months (at least 6). `complete` from 0.90. The first 6 months of the series have no reference and count as complete, as their shares lie in the normal range.

- [ ] Write failing tests with the real totals of 2025-04 to 2026-05 as literals: March is complete, April and May are partial. Also: a missing public total gives `unverified`, a failed download keeps the previous status, a repaired April becomes complete while May stays partial.
- [ ] Run `python -m pytest tests/test_completeness.py -q`. Expected: fail.
- [ ] Implement the module and run it as a stage after `ingest`. The only network call is the public text file, without a token.
- [ ] Use `only_complete` in the four stages. `openings_ts.csv` keeps every observed month.
- [ ] Run the full suite, record which published numbers change, and commit.

### Task 3: One meaning for skipped months, and workflows that keep their progress (#54)

**Files:** modify `main.py` (`get_missing_months`), `src/month_window.py`, `.github/workflows/update.yml`. Create `tests/test_missing_months.py`.

**Interfaces:** `months_to_fetch(raw_dir: Path, ecos: list[str], status: pd.DataFrame, start: str, end: str) -> list[str]` in `src/month_window.py`, used by `main.py` and `update.yml`. A month is needed when an opening does not have it or when its status is `partial`. A skip record is a note and never counts as covered.

- [ ] Write failing tests: a month with only a skip record is needed, a complete month is not, a partial month is, the result is ordered and unique.
- [ ] Implement, replace the copy inside `update.yml`, and pass `--refresh`.
- [ ] `update.yml`: run on `ubuntu-24.04`, commit fetched data even when the fetch step failed (`if: always()` with a check for changes), then end the job as failed. Copy both commits to `develop`, not only the second. Correct the comment about the 10th.
- [ ] Run `python -m pytest -q` (expected: pass) and commit. The workflow itself is verified in Task 7.

### Task 4: Move tables in the published site (#56)

**Files:** modify `.github/workflows/deploy.yml`, `src/move_stats.py`, `src/dashboard/builder.py`. Create `tests/test_move_stats.py`.

- [ ] Write failing tests: with a month missing in between, `delta_share_12m` and `delta_wr_12m` compare the same calendar month of the previous year, and are empty when that month is not stored. `run_visualizer` raises an error naming `move_stats.csv` when the file is missing.
- [ ] Implement the change by joining on `month - 12 months` instead of shifting rows.
- [ ] Add `python -m src.move_stats` before the build in `deploy.yml`, and pin the runner to `ubuntu-24.04`.
- [ ] Run the suite, build from a fresh clone, check that `lines_driving_trend` is filled, and commit.

### Task 5: Deterministic explanations (#57)

**Files:** create `src/explanations.py`, `tests/test_explanations.py`. Modify `src/dashboard/data_access.py`, `src/report.py`, `.github/workflows/report.yml`.

**Interfaces:** `explain(record: dict) -> str | None` takes one record of `openings_data.json` and returns two to four sentences: the observed trend with its last month, the engine comparison with both scores and the gap, the strongest move change, and the data status. `data_access` uses it for `narrative`. `_template_finding` in `report.py` is replaced by it, so that there is one set of sentences.

- [ ] Write failing tests with three fixed records (with comparison, without comparison, no observed months) and their exact expected text. Also, for every generated record: each number in the text equals a rounded value of the record, and none of the claims listed in `test_pages_do_not_make_unsupported_claims` occurs.
- [ ] Implement. The function uses no clock, network or random value.
- [ ] Remove the API key from `report.yml`. The model-written text stays in the code as an option that is off by default, and no page depends on it.
- [ ] Run the suite and commit.

### Task 6: Show the checked status (#55)

**Files:** modify `src/report.py`, `src/dashboard/builder.py`, `src/dashboard/pages/overview.py`, `src/assets/opening.js`, `src/expected_score.py`, `opencast-spec.yaml`, `ARCHITECTURE.md`, `SCHEMAS.md`, `READING_OPENCAST.md`, and the tests of these pages.

- [ ] Write failing tests: with May partial and March complete, the overview shows "Latest observed month: 2026-05" and "Complete through: 2026-03". Without a status file it shows "Completeness: not verified".
- [ ] Add `latest_complete_month` to the findings and records. `data_completeness` becomes `checked` or `unverified`.
- [ ] This is an addition, so the schema version becomes 2.1.0. `opening.js` then compares the major version only. A test covers 2.0.0, 2.1.0 and 3.0.0.
- [ ] Remove `p_engine: null`, which is needed for one release only, if 2.0.0 has been published by then.
- [ ] Rebuild the outputs, run the suite and commit.

### Task 7: Probe, repair and first publication (needs the owner at every step)

- [ ] **Probe, after approval.** Ask for 3 openings (a frequent, a middle and a rare one) for 2026-03, 2026-04 and 2026-06, without writing to `data/raw/`. Compare with the stored games. March should agree. If April has grown to a normal share, the repair is likely to work. If not, decision 2 applies.
- [ ] **Repair, after approval.** On a data branch: `fetcher --from 2026-04 --to 2026-11 --refresh`. Run the completeness stage. Expected for a good source: ratio of at least 0.90 for every month.
- [ ] Run the pipeline with Stockfish 16, compare the results before and after, and open a pull request that contains only data.
- [ ] **After that merge and approval,** start `update.yml` by hand, watch it to the end, then `deploy.yml`. Check the published `openings_data.json` for filled move tables and explanations.
- [ ] Enable the schedule only when the owner confirms.

## Order and delivery

Tasks 1 to 6 need no token and can be finished and reviewed before any live request. Task 4 is the smallest and goes first. Then one pull request for Task 2, one for Tasks 1 and 3 (Task 3 reads the status file of Task 2), one for Task 5 and one for Task 6. Task 7 comes last.

Verification for each pull request: `cargo test --manifest-path fetcher/Cargo.toml`, `python -m pytest -rs` on Python 3.12, and a clean CI run.

Not included: evaluation of the forecasts (one step off in `src/model_eval.py`), the structural-break method, the mobile width of the Families page and any redesign.

## Execution record

- **Approved revision and approval reference:** none yet.
- **Slice progress and verification evidence:** not started.
- **Outstanding work and next action:** owner approval of this plan and answers to the five decisions.
- **Integrated verification and final review status:** not started.
