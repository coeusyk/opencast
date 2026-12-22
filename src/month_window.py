"""Rolling month window helpers — source of truth: config.json max_tracked_months."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

_HERE = os.path.dirname(__file__)
_CONFIG_PATH = os.path.join(_HERE, "..", "config.json")


def load_config() -> dict:
    try:
        with open(_CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def max_tracked_months() -> int:
    try:
        return max(1, int(load_config().get("max_tracked_months", 48)))
    except (TypeError, ValueError):
        return 48


def frozen_on() -> date | None:
    """The day the dataset was frozen (config.json, frozen_on), or None while it is still collected."""
    value = load_config().get("frozen_on")
    return date.fromisoformat(value) if value else None


def reference_date() -> date:
    """The day the dataset is judged from. A frozen dataset must give the same result in any later year."""
    return frozen_on() or date.today()


def latest_complete_month() -> str:
    """Latest month assumed to have complete Lichess data (the calendar month before reference_date())."""
    today = reference_date()
    if today.month == 1:
        return f"{today.year - 1:04d}-12"
    return f"{today.year:04d}-{today.month - 1:02d}"


def _shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    """Shift calendar month by offset (negative = into the past)."""
    total = year * 12 + (month - 1) + offset
    return total // 12, total % 12 + 1


# A month is collected about 10, 40 and 70 days after it ended, so a normal run asks again for the last 3 closed months.
REFRESH_MONTHS = 3


def refresh_range(today: date | None = None) -> tuple[str, str]:
    """First and last month a normal run asks for: the last REFRESH_MONTHS closed months.

    "Closed" is judged in UTC, like the fetcher, which refuses a month that is still open.
    Never earlier than effective_fetch_start().
    """
    today = today or datetime.now(timezone.utc).date()
    ly, lm = _shift_month(today.year, today.month, -1)
    fy, fm = _shift_month(ly, lm, -(REFRESH_MONTHS - 1))
    last = f"{ly:04d}-{lm:02d}"
    return max(f"{fy:04d}-{fm:02d}", effective_fetch_start(latest_month=last)), last


def earliest_tracked_month(latest_month: str, *, window: int | None = None) -> str:
    """First YYYY-MM in an inclusive rolling window ending at latest_month."""
    n = window if window is not None else max_tracked_months()
    y, m = map(int, str(latest_month)[:7].split("-"))
    ey, em = _shift_month(y, m, -(n - 1))
    return f"{ey:04d}-{em:02d}"


def effective_fetch_start(*, latest_month: str | None = None) -> str:
    """Earliest month to fetch: max(config fetch_start, rolling window floor)."""
    cfg = load_config()
    configured = str(cfg.get("fetch_start", "2023-01"))[:7]
    anchor = (latest_month or latest_complete_month())[:7]
    floor = earliest_tracked_month(anchor)
    return max(configured, floor)


def latest_month_str(months) -> str | None:
    """Return the latest YYYY-MM from an iterable of month strings."""
    cleaned = sorted({str(m)[:7] for m in months if m is not None and str(m).strip()})
    return cleaned[-1] if cleaned else None


def month_index(months) -> "np.ndarray":
    """Calendar position of each month, so that left-out months keep their distance."""
    text = [str(m)[:7] for m in months]
    return np.array([int(m[:4]) * 12 + int(m[5:7]) for m in text], dtype=int)


def has_gaps(months) -> bool:
    """True if sorted *months* are not consecutive."""
    return bool((np.diff(month_index(months)) != 1).any())


def monthly(months, values) -> "pd.Series":
    """Values on a complete monthly index (YYYY-MM). Left-out months are NaN."""
    series = pd.Series(list(values), index=pd.PeriodIndex([str(m)[:7] for m in months], freq="M"), dtype=float).sort_index()
    out = series.reindex(pd.period_range(series.index.min(), series.index.max(), freq="M"))
    out.index = out.index.astype(str)
    return out


def filter_dataframe_to_tracked_window(
    df: "pd.DataFrame",
    month_col: str = "month",
    *,
    latest_month: str | None = None,
    window: int | None = None,
) -> "pd.DataFrame":
    """Keep only rows whose month falls in the rolling tracked window."""
    if df.empty or month_col not in df.columns:
        return df
    anchor = latest_month or latest_month_str(df[month_col])
    if not anchor:
        return df
    floor = earliest_tracked_month(anchor, window=window)
    months = df[month_col].astype(str).str[:7]
    return df[months >= floor].copy()
