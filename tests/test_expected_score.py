"""The engine-human comparison formulas, checked against hand-worked values."""
import pandas as pd
import pytest

from src.expected_score import engine_reference_score, human_score_summary


def _months(*rows):
    df = pd.DataFrame(rows, columns=["eco", "month", "white", "draws", "black"])
    df["total"] = df["white"] + df["draws"] + df["black"]
    return df


@pytest.mark.parametrize("cp, expected", [(0, 0.5), (100, 0.5910), (-100, 0.4090), (300, 0.7511)])
def test_reference_score_follows_the_lichess_curve(cp, expected):
    assert engine_reference_score(cp) == pytest.approx(expected, abs=5e-5)


def test_reference_score_is_limited_at_ten_pawns():
    assert engine_reference_score(1000) == pytest.approx(0.9754, abs=5e-5)
    assert engine_reference_score(10000) == engine_reference_score(1000)
    assert engine_reference_score(-10000) == engine_reference_score(-1000)


def test_draws_count_half():
    row = human_score_summary(_months(("A00", "2026-01", 10, 20, 70))).loc["A00"]
    assert row["human_win_rate"] == pytest.approx(0.10)
    assert row["human_draw_rate"] == pytest.approx(0.20)
    assert row["human_loss_rate"] == pytest.approx(0.70)
    assert row["human_expected_score"] == pytest.approx(0.20)


def test_months_are_weighted_by_games():
    ts = _months(("A00", "2026-01", 900, 0, 0), ("A00", "2026-02", 0, 0, 100))
    row = human_score_summary(ts).loc["A00"]
    assert row["human_expected_score"] == pytest.approx(0.9)
    assert row["human_games"] == 1000


def test_openings_without_games_are_absent():
    summary = human_score_summary(_months(("A00", "2026-01", 0, 0, 0), ("B00", "2026-01", 1, 0, 1)))
    assert list(summary.index) == ["B00"]
