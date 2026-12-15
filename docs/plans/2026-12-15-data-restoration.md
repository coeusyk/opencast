# M2: Data Integrity and Publication Restoration

**Goal:** Store months completely, use only months that can be trusted, and publish pages with move tables and a plain explanation again. Issues #54 to #57.

**Approval:** the plan was approved by the owner on 2026-12-15 with the refinements below. Authorized: implementation, pushes, pull requests to `develop`, and at most 10 authenticated Lichess requests in total, including retries. Not authorized: the historical repair (about 2,240 requests), merging these pull requests, any release to `main`, deployment, running `update.yml`, or enabling a schedule.

**Baseline:** `develop` at `50a8f20`, the merge of #58 and #59. All 60 tests pass there on Python 3.12.

## Evidence

| Topic | Finding |
|---|---|
| Stored answers | 11,480 observations (280 openings, 41 months). All have valid counts, and every month has all 280 openings. |
| Volume | Two views agree. Share of all rated Lichess games against the previous 12 accepted months: 0.94 to 1.05 up to March 2026, then 0.49 and 0.37. Median over the openings, each against its own history: 0.95 to 1.05, then 0.50 and 0.37. In April and May every single opening is below 75% of its usual share. |
| Why the ratio alone proves nothing | The stored games are one rating group and one time control, and the openings overlap: a game in B90 is also counted in B20, and C20/C30 and D70/D80 are the same positions. The sum is not a number of games. |
| When the data was collected | The repository starts on 2026-04-28, so months up to March 2026 were collected at least 28 days after they ended. April was collected within 8 days and May within 11 days. A run 10 days after the end of June received no games at all. |
| Gaps | No Tier 1 series has a gap up to March 2026. 9 of the 64 Tier 2 series do, because months under 400 games are left out. The models treated the rows as consecutive months. |
| Move table | 516 of 825 published lines compared months in which the move had fewer than 100 games. The largest "change" was -80 pp from 5 games. |
| Lichess | The explorer needs a token without scopes. One request at a time, and at least one minute of waiting after a 429 (`lichess-org/api`). |

## Probe of 15 December 2026

10 authenticated requests with the new fetcher, the whole authorized budget: rating group 2000, blitz, host `explorer.lichess.ovh`, one request at a time. All 10 returned HTTP 200 on the first attempt, after 0.3 to 1.1 seconds. Nothing was written to `data/raw/`. "Share" is the number of games divided by all rated Lichess games of the month, relative to March 2026.

| Opening | Month | Games now | Stored | Share | Result |
|---|---|---|---|---|---|
| B20 (Tier 1) | 2023-01 | 820,038 | 820,038 | | control: identical wins, draws and losses |
| B20 | 2026-03 | 623,321 | 623,321 | 1.00 | control: identical |
| B20 | 2026-04 | 607,607 | 314,418 | 0.98 | stored copy holds 52% |
| B20 | 2026-05 | 621,445 | 240,080 | 0.99 | stored copy holds 39% |
| B20 | 2026-06 | 589,258 | none | 0.98 | available now, returned no games in July |
| B20 | 2026-11 | 594,259 | none | 0.90 | 14 days after the month ended, see below |
| E16 (Tier 2) | 2026-03 | 780 | 780 | 1.00 | control: identical |
| E16 | 2026-04 | 812 | 410 | 1.04 | stored copy holds 50% |
| E16 | 2026-05 | 751 | 313 | 0.95 | stored copy holds 42% |
| E16 | 2026-06 | 725 | none | 0.97 | available now |

What this supports:

- April and May 2026 were collected too early. They are not a lasting loss at Lichess, so fetching them again repairs them. June is available too.
- The three control months are unchanged. This supports accepting the old data, although three answers cannot prove it for all 10,920.
- For B20 the missing half hardly changed the score (0.5116 stored, 0.5112 now, in April). For the small E16 it did (0.502 stored, 0.515 now, in May).

What it does not settle: November is 10% below March for B20. That can be an unfinished month or the slow decline of this opening's share, which fell from 0.79% to 0.69% of all games in three years. The 28-day rule stays, and the month has to be asked for again.

**Repair that needs separate approval:** 280 openings for April to November 2026, 2,240 requests, about 55 minutes at the measured speed. The fetcher can be stopped and continued at any point.

## Data-quality contract

The authoritative text is in `ARCHITECTURE.md`, "Data-quality contract". In short, each calendar month has one status:

| Status | Meaning |
|---|---|
| `accepted` | All checks passed. Only these months are used for trends, forecasts, human scores and 12-month move changes. |
| `suspected_partial` | Stored, but the volume or the number of openings is too low. |
| `unverified` | Stored and not suspicious, but a check could not be completed, for example because the month was collected less than 28 days after it ended or no public total is available. |
| `missing` | Closed month without stored data. |

Nothing is deleted because of its status. Excluded months stay gaps in the calendar. They are neither closed up nor filled.

**Legacy data.** Months stored before collection dates were recorded are judged by the same checks. Their collection date is taken as not before 2026-04-28, from the repository history. Under this rule January 2023 to March 2026 are accepted, and April and May 2026 are suspected partial.

## Refresh policy

- A monthly run asks again for the last 3 closed months. At monthly intervals each month is then collected about 10, 40 and 70 days after it ended. 11 days were shown to be too early and 28 days to be enough.
- Anything older is only fetched by an explicit command with a date range. This keeps a monthly run below 840 requests and prevents an unplanned backfill.
- A stored month is replaced only by a valid answer with at least as many games.

## Work and pull requests

- [x] **Move tables (#56)**, branch `feat/restore-move-tables`: `src/move_stats.py`, `src/dashboard/builder.py`, `deploy.yml`.
- [x] **Fetcher, refresh policy, engine version and publication model (#54)**, branch `feat/fetcher-resilience`, written independently and then joined with the others, so that it merges last without conflicts: `fetcher/`, `main.py`, `src/month_window.py`, `src/engine_delta.py`, `update.yml`.
- [x] **Data quality and eligibility (#55)**, branch `feat/data-quality`, built on the move tables: `src/data_quality.py` and every stage that models or pools months, plus regenerated outputs.
- [x] **Deterministic explanations (#57)**, branch `feat/explanations`, built on data quality: `src/explanations.py`, `src/report.py`, the dashboard.
- [x] **Probe** of at most 10 authenticated requests with the new fetcher, without writing to `data/raw/`.
- [x] One final review of the whole change, then the pull requests.

## Outside this plan

Evaluation of the forecasts, the structural-break method, duplicate catalog entries, an engine upgrade, language-model text, and any redesign.

## Progress and verification

- **Move tables:** 13 new tests, all seen failing or guarding existing behaviour before the change. All 566 published lines now compare the right months with at least 100 games on both sides. A build from committed files contains the tables, and stops when the table is missing.
- **Data quality:** 39 months accepted, April and May 2026 suspected partial, June to November 2026 missing. No tier changes. The outputs were built again from accepted months, with these effects:
  - Forecasts start after March 2026 instead of May. 9 Tier 2 series with gaps use the mean with low confidence. The models of the other 271 stay the same.
  - Trend labels change for 73 of 280 openings (now 29 rising, 24 falling, 227 stable), and openings with a structural break go from 51 to 37. Both came in part from the two partial months.
  - All 216 engine scores are identical. Deltas move by 0.01 pp in the median and 0.07 pp at most, no label changes, and the order is the same (rank correlation 0.99996).
  - 725 move lines are published instead of 566, because March 2026 has enough games where May did not.
- **Explanations:** all 280 openings with data have a text of 269 to 672 characters, built from their own record. A test rebuilds every published text and compares it. The other 218 say that no games are stored. The language-model code, `narratives.json` and the `groq` package are removed. The overview no longer counts openings without data as stable (227 instead of 445).
- **Fetcher and publication:** 34 Rust tests against a local server cover connection errors, retries, 429 with and without Retry-After, 401 and 403, cut-off and invalid bodies, interrupted runs, and that a stored month is never replaced by a smaller or failed answer. 41 Python tests cover the refresh range, the repair message and the workflow file. They execute the shell of the steps that choose the months, fetch (with a stand-in for the fetcher), commit and write the summary, in a scratch repository with its own remote. The workflow as a whole has not run on GitHub. It stays unproven until a supervised run.
- **Final review:** one independent read-only review of the joined change found nothing critical and two important points, both fixed. A resumed workflow run would have asked for other months than the first run, so the job summary now names the exact inputs to continue with. A stored month that is not accepted was never named for repair, so `main.py` and the job summary now list such months. Smaller points fixed as well: the fetcher's temporary file no longer ends in `.json`, the opening page hides move shifts of the first schema version, the fetch step has its own time limit below that of the job, and the bootstrap script rebuilds the fetcher when any source file is newer. The fixes were tested, not reviewed again.
- **Known from the review, not changed:** no test waits for the 10 s and 30 s limits of the fetcher. The reviewer checked the 30 s limit by hand. The `select` stage is skipped whenever `data/openings_catalog.csv` exists, so tiers and the list of fetched openings do not follow new data.
- **Found on the way, not changed:** the model choice file is older than the rule in `src/model_selection.py`, see ARCHITECTURE.md, "Data-quality contract", "Model choice".
