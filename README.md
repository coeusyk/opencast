# OpenCast

![Status](https://img.shields.io/badge/status-frozen-lightgrey?style=flat-square)
![Data](https://img.shields.io/badge/data-2023--01_to_2026--03-lightgrey?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)

OpenCast is a frozen record of chess opening results on Lichess. It covers 280 openings, month by month, from January 2023 to March 2026, in blitz games of the 2000 rating group. For 216 of them it also sets White's score next to a reference score derived from Stockfish.

The dataset is final and nothing is collected any more. The dashboard is at <https://coeusyk.github.io/opencast/>.

## What the data covers

| | |
|---|---|
| Used for every published number | 39 months, January 2023 to March 2026. Every month passed the [completeness checks](ARCHITECTURE.md#data-quality-contract) |
| Stored, never used | April and May 2026. They were collected too early and hold about 49% and 37% of the usual games |
| Not stored | June 2026 and later |
| Openings with data | 280 of the 498 entries in the ECO catalog |
| Openings with an engine comparison | 216, each with at least 1,000 games a month on average |
| Source | Lichess opening explorer, rating group 2000, blitz |

The status of each month and the reason for it are in [`data/processed/month_quality.csv`](data/processed/month_quality.csv).

The raw answers in `data/raw/` hold the wins, draws and losses of each opening and month, and up to 12 next moves. They hold no games. The openings overlap, because a game in the Najdorf is also a game in the Sicilian, so the counts of different openings must not be added up.

## What the numbers mean

**Win rate** is the share of games White won in a month. Draws do not count as wins. The trend of an opening is a straight line through its last months. It describes those months and says nothing about later ones.

**Engine delta** is White's observed expected score, where a draw counts half, minus a reference score. The reference converts a Stockfish 16 evaluation at depth 20 with a curve that Lichess fitted to rapid games between players rated 2300 and above. It was never calibrated for 2000-rated blitz.

The delta is a descriptive number. It has not been validated as a measure of how difficult an opening is, and it does not show why a gap exists. It should not be used to choose an opening. Across the 216 openings, White's human score hardly follows the engine's evaluation (correlation -0.16), so a large delta mostly means that the engine has a strong opinion.

**Possible breaks** are months where a scan found the largest change in an opening's win-rate line. The scan is not corrected for trying many months. On simulated series of 39 months without any change it still reported a break in 11% of them.

[READING_OPENCAST.md](READING_OPENCAST.md) explains each page of the dashboard.

## Why there are no forecasts

Earlier versions published three-month forecasts. A backtest in December 2026 found that the production model missed by 0.90 percentage points on average, while the plain average of the last 12 months missed by 0.87. Sampling noise alone accounts for roughly 0.81. The backtest included the two incomplete months, so the exact values are approximate. The forecasts were removed from the dashboard and the findings.

The forecasting code and its last output are kept as research material: `src/timeseries.py`, `src/model_eval.py`, `src/model_selection.py` and `data/output/forecasts.csv`. The dashboard reads only the observed months from that file.

## Reproducing the results

Everything except the engine scores can be rebuilt from this repository, without a token or a request to Lichess. Python 3.12 and [uv](https://docs.astral.sh/uv/) are needed.

```bash
git clone https://github.com/coeusyk/opencast.git
cd opencast
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements.lock

# The published site, from the committed tables (a few seconds)
python -m src.move_stats
python -c "from src.visualizer import run_visualizer; run_visualizer()"
python -m http.server --directory data/output/dashboard
```

To rebuild the tables from the raw data as well, delete the derived files first. `main.py` skips a stage whose output exists.

```bash
rm data/processed/*.csv data/output/forecasts.csv data/output/long_tail_stats.csv
rm -r data/output/dashboard
python main.py
```

This takes well under a minute and gives the committed files again. Only the date in `findings/` changes. To recalculate the engine scores, also delete `data/output/engine_delta.csv`. That stage accepts only Stockfish 16 (`stockfish=16-1build1` on Ubuntu 24.04, or set `STOCKFISH_PATH`).

`frozen_on` in `config.json` is the reference date for the whole pipeline. Without it, months would drop out of the 48-month window as time passes.

Tests:

```bash
python -m playwright install chromium
python -m pytest
cargo test --manifest-path fetcher/Cargo.toml
```

One test builds the site without a network connection and compares it with the committed one.

## Repository

| Path | Content |
|---|---|
| `data/raw/` | Lichess answers, one file per opening |
| `data/processed/` | Monthly results and the status of each month |
| `data/output/` | Engine comparison, long-tail statistics, research forecasts |
| `data/output/dashboard/` | The published site |
| `findings/` | Summary text for all compared openings |
| `src/`, `main.py` | Analysis pipeline and site generator |
| `fetcher/` | The Rust program that collected the data |
| `docs/plans/` | Decisions and verification of the last releases |

[ARCHITECTURE.md](ARCHITECTURE.md) has the method in detail, [SCHEMAS.md](SCHEMAS.md) and [opencast-spec.yaml](opencast-spec.yaml) the file formats.

Two workflows are left. `test.yml` checks pull requests. `deploy.yml` publishes the committed dataset from `main` when it is started by hand.

## If development resumes

OpenCast was closed after a review found no use for it that existing tools do not already serve, and a forecast that did not beat a simple average. A reason to reopen it would be a concrete question that this monthly record can answer and the [Lichess open database](https://database.lichess.org/) cannot answer more easily, or repeated requests for newer data.

Resuming would start with these steps:

1. Remove `frozen_on` from `config.json`. `main.py` then offers to fetch the last three closed months and names the older ones that need repair.
2. Fetch April to November 2026 again, about 2,240 requests with a Lichess token. A probe of 10 requests in December 2026 found April, May and June available at normal volume.
3. Restore a collection workflow from the history. The last one is `.github/workflows/update.yml` at commit `e187559`. It never ran on GitHub.

Known gaps that were left open are listed in [docs/plans/2026-12-22-frozen-release.md](docs/plans/2026-12-22-frozen-release.md).

## License

The code is under the [MIT license](LICENSE). The bundled chart library, plotly.js 2.35.2, is MIT licensed by Plotly, Inc.
