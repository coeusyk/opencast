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

- [ ] **Move tables (#56)**, branch `feat/restore-move-tables`: `src/move_stats.py`, `src/dashboard/builder.py`, `deploy.yml`.
- [ ] **Fetcher, refresh policy, engine version and publication model (#54)**, branch `feat/fetcher-resilience`, independent of the others: `fetcher/`, `main.py`, `src/month_window.py`, `src/engine_delta.py`, `update.yml`.
- [ ] **Data quality and eligibility (#55)**, branch `feat/data-quality`, built on the move tables: `src/data_quality.py` and every stage that models or pools months, plus regenerated outputs.
- [ ] **Deterministic explanations (#57)**, branch `feat/explanations`, built on data quality: `src/explanations.py`, `src/report.py`, the dashboard.
- [ ] **Probe** of at most 10 authenticated requests with the new fetcher, without writing to `data/raw/`.
- [ ] One final review of the whole change, then the pull requests.

## Outside this plan

Evaluation of the forecasts, the structural-break method, duplicate catalog entries, an engine upgrade, language-model text, and any redesign.

## Progress and verification

- **Move tables:** 13 new tests, all seen failing or guarding existing behaviour before the change. All 566 published lines now compare the right months with at least 100 games on both sides. A build from committed files contains the tables, and stops when the table is missing.
