"""Left-out months stay gaps: trends use calendar distance and no model treats rows as consecutive months."""
import numpy as np
import pandas as pd
import pytest

from src import data_quality, timeseries
from src.month_window import month_index, monthly
from src.trend_classifier import classify_trend


def _months(*parts):
    return [f"{y}-{m:02d}" for y, start, end in parts for m in range(start, end + 1)]


def test_month_index_counts_calendar_months():
    idx = month_index(["2025-11", "2025-12-01", "2026-03"])
    assert list(idx - idx[0]) == [0, 1, 4]


def test_monthly_series_shows_gaps_as_missing_values():
    out = monthly(["2025-12", "2026-03"], [0.4, 0.5])
    assert list(out.index) == ["2025-12", "2026-01", "2026-02", "2026-03"]
    assert out.isna().tolist() == [False, True, True, False]


def test_slope_is_per_calendar_month():
    months = _months((2025, 1, 4), (2025, 9, 12))  # half of the year is left out
    values = pd.Series([0.40 + 0.01 * (int(m[-2:]) - 1) for m in months])
    signal = classify_trend("B20", values, months=months)
    assert signal.slope_per_month == pytest.approx(0.01)
    assert signal.direction == "rising"


def test_recent_window_is_twelve_calendar_months():
    # An old fall, a gap and a recent rise. The old months are outside the last year.
    months = _months((2024, 1, 6), (2025, 7, 12))
    values = pd.Series([0.60, 0.58, 0.56, 0.54, 0.52, 0.50] + [0.50, 0.51, 0.52, 0.53, 0.54, 0.55])
    signal = classify_trend("B20", values, months=months)
    assert signal.slope_per_month == pytest.approx(0.01)
    assert signal.since == "2025-07"


def test_window_starts_at_the_last_break():
    months = _months((2025, 1, 12))
    breaks = pd.Series([m == "2025-05" for m in months])
    signal = classify_trend("B20", pd.Series(np.linspace(0.4, 0.5, 12)), structural_breaks=breaks, months=months)
    assert signal.since == "2025-05"


def test_streak_does_not_cross_a_gap():
    months = _months((2025, 1, 4), (2025, 7, 8))
    values = pd.Series([0.40, 0.42, 0.44, 0.46, 0.50, 0.52])
    assert classify_trend("B20", values, months=months).sustained_months == 1


@pytest.fixture
def forecast(tmp_path, monkeypatch):
    monkeypatch.setattr(timeseries, "CATALOG_CSV", str(tmp_path / "catalog.csv"))
    monkeypatch.setattr(timeseries, "PROCESSED_CSV", str(tmp_path / "ts.csv"))
    monkeypatch.setattr(timeseries, "OUTPUT_CSV", str(tmp_path / "forecasts.csv"))
    monkeypatch.setattr(timeseries, "LONG_TAIL_CSV", str(tmp_path / "long_tail.csv"))
    monkeypatch.setattr(timeseries, "MODEL_CHOICE_JSON", str(tmp_path / "none.json"))
    monkeypatch.setattr(timeseries, "INTERVAL_CALIBRATION_JSON", str(tmp_path / "none.json"))
    monkeypatch.setattr(data_quality, "QUALITY_CSV", tmp_path / "month_quality.csv")
    rng = np.random.default_rng(1)

    def _run(months, not_accepted=(), tier=2):
        pd.DataFrame({"eco": ["B20"], "model_tier": [tier]}).to_csv(tmp_path / "catalog.csv", index=False)
        pd.DataFrame({"eco": "B20", "opening_name": "Sicilian", "month": months, "total": 900,
                      "white_win_rate": 0.5 + rng.normal(0, 0.01, len(months))}).to_csv(tmp_path / "ts.csv", index=False)
        status = ["suspected_partial" if m in not_accepted else "accepted" for m in months]
        pd.DataFrame({"month": months, "status": status}).to_csv(tmp_path / "month_quality.csv", index=False)
        return timeseries.run_timeseries()

    return _run


@pytest.mark.parametrize("tier", [1, 2])
def test_partial_months_do_not_enter_the_forecast(forecast, tier):
    months = _months((2024, 1, 12), (2025, 1, 12), (2026, 1, 5))
    out = forecast(months, not_accepted=("2026-04", "2026-05"), tier=tier)
    assert out[~out.is_forecast].month.max() == "2026-03"
    assert list(out[out.is_forecast].month) == ["2026-04", "2026-05", "2026-06"]


@pytest.mark.parametrize("tier", [1, 2])
def test_a_series_with_gaps_gets_a_model_without_spacing(forecast, tier):
    months = _months((2024, 1, 12), (2025, 1, 5), (2025, 8, 12), (2026, 1, 12))
    out = forecast(months, tier=tier)
    assert set(out.model_name) == {"mean"}
    assert set(out.forecast_quality) == {"low"}
    assert "2025-06" not in set(out.month)  # not filled


def test_a_series_without_gaps_keeps_its_model(forecast):
    assert set(forecast(_months((2024, 1, 12), (2025, 1, 12))).model_name) == {"holt_winters"}
