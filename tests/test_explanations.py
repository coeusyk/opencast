"""The analysis text says what the record says, and leaves out what it does not know."""
import json
import re
from pathlib import Path

import pytest

from src.explanations import explain

PUBLISHED = Path(__file__).resolve().parent.parent / "data" / "output" / "dashboard" / "assets" / "openings_data.json"

FULL = {
    "actuals": [{"month": "2023-01", "win_rate": 0.50}, {"month": "2026-03", "win_rate": 0.49}],
    "trend_since": "2025-04", "trend_direction": "falling", "trend_slope_per_month": -0.0012, "trend_r_squared": 0.62,
    "forecast": [{"month": "2026-04", "value": 0.485, "lower": 0.47, "upper": 0.5},
                 {"month": "2026-06", "value": 0.48, "lower": 0.46, "upper": 0.5}], "forecast_quality": "medium",
    "human_expected_score": 0.5105, "human_games": 1234567, "engine_reference_score": 0.5404, "delta": -0.0299,
    "interpretation": "human score is close to the engine reference",
    "latest_observed_month": "2026-05", "data_completeness": "suspected_partial",
}


def _without(*fields, **changes):
    return {k: v for k, v in {**FULL, **changes}.items() if k not in fields}


def test_full_record():
    assert explain(FULL) == (
        "White scored 51.0% in 1,234,567 games of 2000-rated Lichess blitz between January 2023 and March 2026, "
        "counting a draw as half a point. "
        "Between April 2025 and March 2026 the monthly win rate fell by about 0.12 pp a month. "
        "A straight line explains 62% of its variation. "
        "The forecast win rate for June 2026 is 48.0%, with a 95% range from 46.0% to 50.0% and medium confidence. "
        "The engine reference score is 54.0%, and the human score is close to the engine reference (-2.99 pp). "
        "The reference is a rule of thumb, so the gap does not show how hard or how well played the opening is. "
        "Newer games up to May 2026 are stored but not used, because that month is suspected partial."
    )


def test_without_an_engine_comparison_the_engine_is_not_mentioned():
    text = explain(_without(human_expected_score=None, human_games=None, engine_reference_score=None, delta=None))
    assert text.startswith("White won 49.0% of the 2000-rated Lichess blitz games in March 2026, the latest month used.")
    assert "engine" not in text and "None" not in text


def test_no_clear_trend_is_said_plainly():
    text = explain(_without(trend_direction="stable", trend_slope_per_month=-0.0012))
    assert "Between April 2025 and March 2026 the monthly win rate shows no clear trend." in text
    assert "0.12" not in text


def test_too_few_months_for_a_trend():
    text = explain(_without(trend_since=None, trend_direction="stable"))
    assert "There are too few recent months to judge a trend." in text


def test_missing_forecast_is_left_out():
    assert "forecast" not in explain(_without(forecast=[]))
    assert "forecast" not in explain(_without(forecast=[{"month": "2026-04", "value": None, "lower": None, "upper": None}]))


@pytest.mark.parametrize("change", [
    {"latest_observed_month": "2026-03", "data_completeness": "accepted"},
    {"latest_observed_month": None, "data_completeness": None},
], ids=["all used", "unknown"])
def test_nothing_is_said_about_unused_games_when_there_are_none(change):
    assert "not used" not in explain(_without(**change))


def test_opening_without_data():
    assert explain({"actuals": []}) == (
        "No usable game data is stored for this opening, so nothing can be said about its results.")


def test_opening_with_too_little_data():
    text = explain({"actuals": [], "months_available": 5, "mean_win_rate": 0.47, "last_month": "2026-03"})
    assert "averaged 47.0% in 2000-rated Lichess blitz, over 5 months up to March 2026" in text
    assert "too little data for a trend" in text


def test_every_published_opening_is_explained_from_its_own_record():
    for eco, record in json.loads(PUBLISHED.read_text(encoding="utf-8")).items():
        text = record["narrative"]
        assert text == explain(record), eco
        assert not re.search(r"\b(None|nan|null|inf)\b", text), eco
        assert not re.search(r"outperform|misplayed|theory|probab|should play|easier|because players", text), eco
        assert ("engine" in text) == (record["delta"] is not None), eco
