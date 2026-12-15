import json
import os
import logging
import re as _re
from pathlib import Path

import numpy as np
import pandas as pd

from .data_quality import accepted_only
from .month_window import earliest_tracked_month, latest_complete_month, month_index

_HERE = os.path.dirname(__file__)
RAW_DIR = os.path.join(_HERE, "..", "data", "raw")
PROCESSED_DIR = os.path.join(_HERE, "..", "data", "processed")
OPENINGS_JSON = os.path.join(_HERE, "..", "openings.json")
CATALOG_CSV   = os.path.join(_HERE, "..", "data", "openings_catalog.csv")
OUTPUT_CSV    = os.path.join(PROCESSED_DIR, "openings_ts.csv")
LONG_TAIL_CSV = os.path.join(_HERE, "..", "data", "output", "long_tail_stats.csv")

RATING_BRACKET = 2000
LOW_CONFIDENCE_THRESHOLD = 2000

log = logging.getLogger(__name__)

_ECO_RE = _re.compile(r"^[A-E]\d{2}$")


def _load_min_games() -> int:
    config_path = os.path.join(_HERE, "..", "config.json")
    with open(config_path, encoding="utf-8") as f:
        return int(json.load(f).get("min_monthly_games", 500))


def _load_name_map() -> dict:
    with open(OPENINGS_JSON) as f:
        openings = json.load(f)
    return {o["eco"]: o["name"] for o in openings}


def _require_months_payload(file_data: dict, fpath: Path) -> dict:
    months = file_data.get("months")
    if not isinstance(months, dict):
        log.warning("Skipping malformed raw file %s: missing months dict", fpath)
        return {}

    skipped_months = file_data.get("_meta", {}).get("skipped_months", {})
    if isinstance(skipped_months, dict) and skipped_months:
        log.info("%s: %d skipped month(s) recorded in raw metadata", fpath.stem, len(skipped_months))

    return months


def _compute_long_tail_stats(df: pd.DataFrame) -> pd.DataFrame:
    """Compute descriptive stats for long-tail openings from catalog."""
    if not os.path.exists(CATALOG_CSV):
        return pd.DataFrame(columns=["eco", "name", "last_year_win_rate",
                                     "total_games_last_year", "trend_direction"])

    catalog = pd.read_csv(CATALOG_CSV)
    long_tail_ecos = set(
        catalog.loc[catalog["is_long_tail"] == True, "eco"]
    )

    if not long_tail_ecos:
        return pd.DataFrame(columns=["eco", "name", "last_year_win_rate",
                                     "total_games_last_year", "trend_direction"])

    name_map = catalog.set_index("eco")["name"].to_dict()

    rows = []
    for eco in sorted(long_tail_ecos):  # a set has another order in every run
        grp = df[df["eco"] == eco].sort_values("month")
        if grp.empty:
            continue

        position = month_index(grp["month"])
        last12 = grp[position > position[-1] - 12]
        last_year_win_rate    = float(last12["white_win_rate"].mean())
        total_games_last_year = int(last12["total"].sum())

        # Slope for trend direction
        y = last12["white_win_rate"].values.astype(float)
        if len(y) >= 2:
            x = month_index(last12["month"])
            slope = float(np.polyfit(x, y, 1)[0])
        else:
            slope = 0.0

        if slope > 0.001:
            trend_direction = "rising"
        elif slope < -0.001:
            trend_direction = "falling"
        else:
            trend_direction = "stable"

        rows.append({
            "eco":                  eco,
            "name":                 name_map.get(eco, eco),
            "last_year_win_rate":   round(last_year_win_rate, 6),
            "total_games_last_year": total_games_last_year,
            "trend_direction":      trend_direction,
        })

    return pd.DataFrame(rows)


def ingest() -> pd.DataFrame:
    name_map = _load_name_map()
    min_games = _load_min_games()
    os.makedirs(PROCESSED_DIR, exist_ok=True)

    month_floor = earliest_tracked_month(latest_complete_month())
    rows = []
    for fpath in sorted(Path(RAW_DIR).rglob("*.json")):
        try:
            with open(fpath, encoding="utf-8") as f:
                file_data = json.load(f)
        except Exception:
            log.warning("Skipping unreadable raw file %s", fpath)
            continue

        months = _require_months_payload(file_data, fpath)
        if not months:
            continue

        eco = file_data.get("eco", fpath.stem)
        if not _ECO_RE.match(str(eco)):
            log.warning("Skipping raw file %s: invalid ECO code %r", fpath, eco)
            continue

        for month, data in sorted(months.items()):
            if str(month)[:7] < month_floor:
                continue
            if not isinstance(data, dict):
                log.warning("Skipping malformed month payload for %s %s", eco, month)
                continue
            white = data.get("white", 0)
            draws = data.get("draws", 0)
            black = data.get("black", 0)
            total = white + draws + black

            if total < min_games:
                continue

            rows.append({
                "month": month,
                "eco": eco,
                "opening_name": name_map.get(eco, eco),
                "rating_bracket": RATING_BRACKET,
                "white": white,
                "draws": draws,
                "black": black,
                "total": total,
                "white_win_rate": white / total,
                "low_confidence": total < LOW_CONFIDENCE_THRESHOLD,
            })

    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_CSV, index=False)
    print(f"Ingested {len(df)} rows -> {OUTPUT_CSV}")

    # Write long-tail stats
    os.makedirs(os.path.dirname(LONG_TAIL_CSV), exist_ok=True)
    long_tail_df = _compute_long_tail_stats(accepted_only(df))
    long_tail_df.to_csv(LONG_TAIL_CSV, index=False)
    print(f"Long-tail stats written -> {LONG_TAIL_CSV}  ({len(long_tail_df)} rows)")

    return df


if __name__ == "__main__":
    ingest()
