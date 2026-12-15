"""Move table: 12-month changes compare the same calendar month and need enough games."""
import json
import math

import pandas as pd
import pytest

from src import data_quality, move_stats
from src.dashboard.data_access import _top_lines_for_opening


def _move(uci, games, win_share):
    white = round(games * win_share)
    return {"uci": uci, "san": uci, "white": white, "draws": 0, "black": games - white}


def _run(tmp_path, monkeypatch, months, partial=()):
    """months: {"YYYY-MM": [moves]} for one opening."""
    monkeypatch.setattr(data_quality, "QUALITY_CSV", tmp_path / "month_quality.csv")
    status = ["suspected_partial" if m in partial else "accepted" for m in months]
    pd.DataFrame({"month": list(months), "status": status}).to_csv(tmp_path / "month_quality.csv", index=False)
    monkeypatch.setattr(move_stats, "latest_complete_month", lambda: "2026-05")
    payload = {}
    for month, moves in months.items():
        payload[month] = {side: sum(m[side] for m in moves) for side in ("white", "draws", "black")} | {"moves": moves}
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "B20.json").write_text(json.dumps({"eco": "B20", "months": payload}), encoding="utf-8")
    out = move_stats.run_move_stats(tmp_path / "raw", tmp_path / "moves.csv")
    return out.set_index(["uci", "month"])


def test_change_compares_the_same_calendar_month(tmp_path, monkeypatch):
    # 14 months with a gap. Counting rows back from 2026-03 would land on another month.
    months = {f"2025-{m:02d}": [_move("e2e4", 1000, 0.40 + m / 100)] for m in range(1, 13) if m != 7}
    months |= {"2024-12": [_move("e2e4", 1000, 0.10)], "2026-03": [_move("e2e4", 1000, 0.50)]}
    out = _run(tmp_path, monkeypatch, months)
    assert out.loc[("e2e4", "2026-03"), "delta_wr_12m"] == pytest.approx(0.50 - 0.43)


def test_no_change_without_the_month_a_year_earlier(tmp_path, monkeypatch):
    months = {f"2025-{m:02d}": [_move("e2e4", 1000, 0.5)] for m in range(1, 13) if m != 3}
    out = _run(tmp_path, monkeypatch, months | {"2026-03": [_move("e2e4", 1000, 0.5)]})
    assert pd.isna(out.loc[("e2e4", "2026-03"), "delta_wr_12m"])
    assert pd.isna(out.loc[("e2e4", "2026-03"), "delta_share_12m"])


def test_partial_months_are_neither_shown_nor_compared_with(tmp_path, monkeypatch):
    months = {m: [_move("e2e4", 1000, 0.5)] for m in ("2025-02", "2025-03", "2026-02", "2026-03", "2026-04")}
    out = _run(tmp_path, monkeypatch, months, partial=("2025-03", "2026-04"))
    assert [m for _, m in out.index] == ["2025-02", "2026-02", "2026-03"]
    assert pd.notna(out.loc[("e2e4", "2026-02"), "delta_wr_12m"])
    assert pd.isna(out.loc[("e2e4", "2026-03"), "delta_wr_12m"])


def test_a_move_not_listed_a_year_earlier_has_no_change(tmp_path, monkeypatch):
    # Lichess lists at most 12 moves, so an absent move is unknown and not zero.
    out = _run(tmp_path, monkeypatch, {
        "2025-03": [_move("e2e4", 1000, 0.5)],
        "2026-03": [_move("e2e4", 1000, 0.5), _move("d2d4", 1000, 0.5)],
    })
    assert pd.isna(out.loc[("d2d4", "2026-03"), "delta_share_12m"])
    assert out.loc[("e2e4", "2026-03"), "delta_share_12m"] == pytest.approx(-0.5)


@pytest.mark.parametrize("before,now,shown", [(100, 100, True), (99, 1000, False), (1000, 99, False)])
def test_win_rate_change_needs_100_games_in_both_months(tmp_path, monkeypatch, before, now, shown):
    out = _run(tmp_path, monkeypatch, {
        "2025-03": [_move("e2e4", before, 0.4), _move("d2d4", 5000, 0.5)],
        "2026-03": [_move("e2e4", now, 0.6), _move("d2d4", 5000, 0.5)],
    })
    row = out.loc[("e2e4", "2026-03")]
    assert pd.notna(row["delta_wr_12m"]) == shown
    assert pd.notna(row["delta_share_12m"])


def test_standard_error_of_the_change(tmp_path, monkeypatch):
    out = _run(tmp_path, monkeypatch, {"2025-03": [_move("e2e4", 400, 0.5)], "2026-03": [_move("e2e4", 100, 0.5)]})
    assert out.loc[("e2e4", "2026-03"), "delta_wr_12m_se"] == pytest.approx(math.sqrt(0.25 / 400 + 0.25 / 100))


def _line(uci, games, share, change, se):
    return {"eco": "B20", "month": "2026-03", "uci": uci, "san": uci, "games": games, "white_win_rate": 0.5,
            "share_of_games": share, "delta_share_12m": 0.0, "delta_wr_12m": change, "delta_wr_12m_se": se}


def test_lines_are_not_ranked_by_changes_within_sampling_error():
    table = pd.DataFrame([
        _line("main", 5000, 0.60, 0.001, 0.010), _line("second", 3000, 0.30, 0.002, 0.013),
        _line("noise", 120, 0.02, 0.10, 0.064), _line("real", 900, 0.05, 0.12, 0.023),
        _line("tiny", 99, 0.03, None, None),
    ])
    assert [l["uci"] for l in _top_lines_for_opening(table, "B20")] == ["real", "main", "second"]


def test_an_opening_with_only_rare_moves_has_no_lines():
    assert _top_lines_for_opening(pd.DataFrame([_line("tiny", 99, 0.5, None, None)]), "B20") == []
