"""Decide which stored months may be used for analysis.

The contract, its evidence and its limits are in ARCHITECTURE.md, "Data-quality contract".
"""

import calendar
import json
import logging
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.request import urlopen

import pandas as pd

from .month_window import frozen_on, reference_date

_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = _ROOT / "data" / "raw"
QUALITY_CSV = _ROOT / "data" / "processed" / "month_quality.csv"
TOTALS_CSV = _ROOT / "data" / "reference" / "lichess_rated_games.csv"
TOTALS_URL = "https://database.lichess.org/standard/counts.txt"

MIN_RATIO = 0.90       # lowest accepted month so far 0.94, highest partial one 0.50
MAX_RATIO = 1.15       # highest month so far 1.05
MIN_COVERAGE = 0.95    # share of the tracked openings that must have a valid answer
SETTLE_DAYS = 28       # 11 days after the month were too early, 28 were enough
BASELINE_MONTHS = 12
MIN_BASELINE_MONTHS = 6
# The first commit of the repository. Data without a collection date is not older.
LEGACY_COLLECTED_ON = pd.Timestamp("2026-04-28")

log = logging.getLogger(__name__)


def _games(answer: object) -> int | None:
    """Number of games in a stored answer, or None if the answer is not valid."""
    if not isinstance(answer, dict):
        return None
    counts = [answer.get(k) for k in ("white", "draws", "black")]
    if any(type(c) is not int or c < 0 for c in counts) or sum(counts) == 0:
        return None
    return sum(counts)


def load_observations(raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """One row per opening and month with a valid answer: eco, month, games, collected_on."""
    rows = []
    for path in sorted(Path(raw_dir).rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            months, collected = data["months"], data.get("_meta", {}).get("collected", {})
        except (ValueError, KeyError) as exc:
            log.warning("Unreadable raw file %s: %s", path.name, exc)
            continue
        for month, answer in months.items():
            games = _games(answer)
            if games is None:
                log.warning("Invalid answer for %s %s", path.stem, month)
                continue
            entry = collected.get(month, {})
            # A later check that kept the stored copy confirms it at that date.
            stamp = entry.get("checked_at") or entry.get("collected_at")
            rows.append((data.get("eco", path.stem), month[:7], games, pd.Timestamp(stamp).tz_localize(None).normalize() if stamp else pd.NaT))
    return pd.DataFrame(rows, columns=["eco", "month", "games", "collected_on"])


def assess_months(obs: pd.DataFrame, public_totals: dict[str, int], today: date) -> pd.DataFrame:
    """One row per closed calendar month from the first stored one, with its status and the reasons."""
    games = obs.pivot(index="month", columns="eco", values="games")
    closed = pd.period_range(games.index.min(), pd.Period(today, "M") - 1, freq="M").astype(str)
    first_seen = obs.groupby("eco")["month"].min()
    # Share of all rated games. The openings overlap, so a share is only
    # compared with the same share in other months and is never a coverage.
    shares = games.div(pd.Series(public_totals, dtype=float).reindex(games.index), axis=0)

    accepted: list[str] = []
    rows = []
    for month in closed:
        if month not in games.index:
            rows.append({"month": month, "status": "missing", "reasons": "not_stored", "openings": 0})
            continue
        stored = games.loc[month].dropna()
        expected = int((first_seen <= month).sum())
        in_month = obs[obs["month"] == month]
        dates = in_month["collected_on"].fillna(LEGACY_COLLECTED_ON)
        baseline = accepted[-BASELINE_MONTHS:]
        if len(baseline) < MIN_BASELINE_MONTHS:  # start of the series: compare with its first year
            baseline = list(games.index[:BASELINE_MONTHS])
        reference = shares.loc[baseline]
        volume_ratio = shares.loc[month].sum(min_count=1) / reference.sum(axis=1, min_count=1).median()
        opening_ratio = (shares.loc[month] / reference.median()).median()

        suspect, open_checks = [], []
        if len(stored) < MIN_COVERAGE * expected:
            suspect.append("openings_missing")
        if volume_ratio < MIN_RATIO:
            suspect.append("low_volume")
        if opening_ratio < MIN_RATIO:
            suspect.append("low_opening_volume")
        if pd.isna(volume_ratio) or pd.isna(opening_ratio):
            open_checks.append("no_public_total")
        if volume_ratio > MAX_RATIO or opening_ratio > MAX_RATIO:
            open_checks.append("high_volume")
        if dates.min() < pd.Period(month, "M").end_time.normalize() + timedelta(days=SETTLE_DAYS):
            open_checks.append("collected_early")

        status = "suspected_partial" if suspect else "unverified" if open_checks else "accepted"
        if status == "accepted":
            accepted.append(month)
        undated = in_month["collected_on"].isna()
        rows.append({
            "month": month, "status": status, "reasons": ";".join(suspect + open_checks),
            "basis": "legacy" if undated.all() else "mixed" if undated.any() else "recorded",
            "openings": len(stored), "openings_expected": expected, "stored_games": int(stored.sum()),
            "public_rated_games": public_totals.get(month),
            "volume_ratio": round(volume_ratio, 4), "opening_ratio": round(opening_ratio, 4),
        })
    columns = ["month", "status", "reasons", "basis", "openings", "openings_expected", "stored_games",
               "public_rated_games", "volume_ratio", "opening_ratio"]
    out = pd.DataFrame(rows, columns=columns)
    whole = ["openings_expected", "stored_games", "public_rated_games"]
    return out.astype({c: "Int64" for c in whole})


def parse_public_totals(text: str) -> dict[str, int]:
    found = re.findall(r"standard_rated_(\d{4}-\d{2})\.pgn\.zst\s+(\d+)", text)
    return {month: int(games) for month, games in sorted(found)}


def load_public_totals() -> dict[str, int]:
    table = pd.read_csv(TOTALS_CSV)
    return dict(zip(table["month"], table["rated_games"].astype(int)))


def refresh_public_totals() -> bool:
    """Download the public list of rated games per month. Needs no token. Keeps the stored copy on failure."""
    try:
        with urlopen(TOTALS_URL, timeout=20) as response:
            totals = parse_public_totals(response.read().decode("utf-8"))
        if not totals:
            raise ValueError("no monthly totals found")
    except (OSError, ValueError) as exc:
        log.warning("Public totals not refreshed, the stored copy is used: %s", exc)
        return False
    TOTALS_CSV.parent.mkdir(parents=True, exist_ok=True)
    kept = {m: n for m, n in totals.items() if m >= "2023-01"}
    pd.DataFrame(kept.items(), columns=["month", "rated_games"]).to_csv(TOTALS_CSV, index=False)
    return True


def run_data_quality(today: date | None = None) -> pd.DataFrame:
    out = assess_months(load_observations(), load_public_totals(), today or reference_date())
    out.to_csv(QUALITY_CSV, index=False)
    print(f"Month quality written -> {QUALITY_CSV.name}: {out['status'].value_counts().to_dict()}")
    return out


def month_status() -> pd.Series:
    """Status per month (YYYY-MM)."""
    if not QUALITY_CSV.exists():
        raise RuntimeError("month_quality.csv is missing. Create it with: python -m src.data_quality")
    return pd.read_csv(QUALITY_CSV).set_index("month")["status"]


def recency(observed: pd.DataFrame, status: pd.Series | None = None) -> dict:
    """Newest month with games, newest accepted one, and the status of the newest month with games.

    The status is that of the month in the whole dataset, also when *observed* holds one opening.
    """
    status = month_status() if status is None else status
    months = sorted(observed.loc[observed["total"] > 0, "month"].astype(str).str[:7].unique())
    accepted = [m for m in months if status.get(m) == "accepted"]
    return {
        "latest_observed_month": months[-1] if months else None,
        "latest_accepted_month": accepted[-1] if accepted else None,
        "data_completeness": status.get(months[-1], "unverified") if months else None,
    }


def _month_names(months: list[str]) -> str:
    """['2026-04', '2026-05'] -> 'April and May 2026'. The year is written once per run of equal years."""
    names = [f"{calendar.month_name[int(m[5:7])]} {m[:4]}" for m in months]
    names = [n[:-5] if i + 1 < len(names) and names[i + 1][-4:] == n[-4:] else n for i, n in enumerate(names)]
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def coverage_text(status: pd.Series | None = None) -> str:
    """What the published numbers cover, and which stored months they leave out."""
    status = month_status() if status is None else status
    accepted = sorted(status.index[status == "accepted"])
    unused = sorted(status.index[status.isin(["suspected_partial", "unverified"])])
    text = "Frozen historical dataset, no longer updated. " if frozen_on() else ""
    if not accepted:
        return f"{text}No month has been accepted for analysis."
    first, last = _month_names(accepted[:1]), _month_names(accepted[-1:])
    text += f"All results cover {len(accepted)} months of 2000-rated Lichess blitz, {first} to {last}."
    if unused:
        text += f" {_month_names(unused)} {'is' if len(unused) == 1 else 'are'} stored but incomplete, and {'is' if len(unused) == 1 else 'are'} not used."
    return text


def accepted_only(df: pd.DataFrame, month_col: str = "month") -> pd.DataFrame:
    """Rows of accepted months. The others stay gaps: they are neither closed up nor filled."""
    status = month_status()
    accepted = status.index[status == "accepted"]
    return df[df[month_col].astype(str).str[:7].isin(accepted)].copy()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if "--refresh-totals" in sys.argv:
        refresh_public_totals()
    run_data_quality()
