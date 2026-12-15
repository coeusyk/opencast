import json
import logging
from pathlib import Path

import pandas as pd

from .data_quality import accepted_only
from .month_window import earliest_tracked_month, latest_complete_month, filter_dataframe_to_tracked_window

_HERE = Path(__file__).resolve().parent
RAW_DIR = _HERE.parent / "data" / "raw"
OUTPUT_CSV = _HERE.parent / "data" / "output" / "move_stats.csv"

# Games a move needs in a month before its win rate is compared or shown.
# With 100 games one standard error of a win rate is 5 percentage points.
MIN_LINE_GAMES = 100

log = logging.getLogger(__name__)


def _require_months_dict(file_data: dict, fpath: Path) -> dict:
    months = file_data.get("months")
    if not isinstance(months, dict):
        log.warning("Skipping malformed raw file %s: missing months dict", fpath)
        return {}
    return months


def run_move_stats(raw_dir: Path = RAW_DIR, output_csv: Path = OUTPUT_CSV) -> pd.DataFrame:
    """Build per-move monthly stats from accepted months. Columns: see SCHEMAS.md.

    The 12-month changes compare a month with the same month a year earlier and
    are empty when that month or the move in it is not stored. The win-rate
    change also needs MIN_LINE_GAMES games in both months.
    """
    month_floor = earliest_tracked_month(latest_complete_month())
    rows: list[dict] = []

    for fpath in sorted(raw_dir.rglob("*.json")):
        try:
            with fpath.open(encoding="utf-8") as f:
                file_data = json.load(f)
        except Exception:
            log.warning("Skipping unreadable raw file %s", fpath)
            continue

        eco = str(file_data.get("eco", fpath.stem))
        months = _require_months_dict(file_data, fpath)
        if not months:
            continue

        for month, payload in sorted(months.items()):
            if str(month)[:7] < month_floor:
                continue
            if not isinstance(payload, dict):
                log.warning("Skipping malformed move payload for %s %s", eco, month)
                continue

            month_white = int(payload.get("white", 0) or 0)
            month_draws = int(payload.get("draws", 0) or 0)
            month_black = int(payload.get("black", 0) or 0)
            month_total = month_white + month_draws + month_black
            if month_total <= 0:
                continue

            moves = payload.get("moves", [])
            if not isinstance(moves, list):
                log.warning("Skipping %s %s: moves payload is not a list", eco, month)
                continue

            for mv in moves:
                if not isinstance(mv, dict):
                    continue

                uci = str(mv.get("uci", "") or "").strip()
                san = str(mv.get("san", "") or "").strip()
                if not uci or not san:
                    continue

                white = int(mv.get("white", 0) or 0)
                draws = int(mv.get("draws", 0) or 0)
                black = int(mv.get("black", 0) or 0)
                games = white + draws + black
                if games <= 0:
                    continue

                rows.append(
                    {
                        "eco": eco,
                        "month": str(month),
                        "uci": uci,
                        "san": san,
                        "games": games,
                        "white_win_rate": white / games,
                        "share_of_games": games / month_total,
                    }
                )

    output_csv.parent.mkdir(parents=True, exist_ok=True)

    if not rows:
        empty = pd.DataFrame(
            columns=[
                "eco",
                "month",
                "uci",
                "san",
                "games",
                "white_win_rate",
                "share_of_games",
                "delta_share_12m",
                "delta_wr_12m",
                "delta_wr_12m_se",
            ]
        )
        empty.to_csv(output_csv, index=False)
        print(f"Move stats written -> {output_csv}  (0 rows)")
        return empty

    df = accepted_only(pd.DataFrame(rows))
    df["month_dt"] = pd.to_datetime(df["month"], format="%Y-%m", errors="coerce")
    df = df.dropna(subset=["month_dt"]).copy()

    # Join on the date, not on the row: a month can be missing, and Lichess lists
    # at most 12 moves, so a move absent a year earlier is unknown and not zero.
    earlier = df[["eco", "uci", "month_dt", "games", "white_win_rate", "share_of_games"]].copy()
    earlier["month_dt"] += pd.DateOffset(years=1)
    df = df.merge(earlier, on=["eco", "uci", "month_dt"], how="left", suffixes=("", "_before"))
    df = df.sort_values(["eco", "uci", "month_dt"]).reset_index(drop=True)
    enough = df[["games", "games_before"]].min(axis=1, skipna=False) >= MIN_LINE_GAMES
    df["delta_share_12m"] = df["share_of_games"] - df["share_of_games_before"]
    df["delta_wr_12m"] = (df["white_win_rate"] - df["white_win_rate_before"]).where(enough)
    variance = sum(df[f"white_win_rate{s}"] * (1 - df[f"white_win_rate{s}"]) / df[f"games{s}"] for s in ("", "_before"))
    df["delta_wr_12m_se"] = (variance ** 0.5).where(enough)

    out = filter_dataframe_to_tracked_window(
        df[
            [
                "eco",
                "month",
                "uci",
                "san",
                "games",
                "white_win_rate",
                "share_of_games",
                "delta_share_12m",
                "delta_wr_12m",
                "delta_wr_12m_se",
            ]
        ].copy(),
        "month",
    )
    out.to_csv(output_csv, index=False)
    print(f"Move stats written -> {output_csv}  ({len(out)} rows)")
    return out


if __name__ == "__main__":
    run_move_stats()
