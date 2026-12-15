"""Which months may be used for analysis. The contract is in ARCHITECTURE.md, "Data-quality contract"."""
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src import data_quality as dq

ROOT = Path(__file__).resolve().parent.parent
MONTHS = [f"2025-{m:02d}" for m in range(1, 13)]
TOTALS = {f"{y}-{m:02d}": 1_000_000 for y in (2025, 2026) for m in range(1, 13)}
ECOS = [f"A{i:02d}" for i in range(20)]
TODAY = date(2026, 4, 15)


def _obs(months, games=1000, collected="2026-12-01", ecos=ECOS):
    collected_on = pd.Timestamp(collected) if collected else pd.NaT
    return pd.DataFrame([{"eco": e, "month": m, "games": games, "collected_on": collected_on} for m in months for e in ecos])


def _assess(*frames, totals=TOTALS, today=TODAY):
    return dq.assess_months(pd.concat(frames, ignore_index=True), totals, today).set_index("month")


def test_complete_month_is_accepted():
    out = _assess(_obs(MONTHS), _obs(["2026-01"], games=950))
    assert out.loc["2026-01", "status"] == "accepted"
    assert out.loc["2026-01", "volume_ratio"] == pytest.approx(0.95)


def test_low_volume_is_suspected_partial():
    out = _assess(_obs(MONTHS), _obs(["2026-01"], games=890))
    assert out.loc["2026-01", "status"] == "suspected_partial"
    assert "low_volume" in out.loc["2026-01", "reasons"]


def test_one_large_opening_cannot_hide_a_loss_in_the_others():
    # Openings overlap and differ in size, so the sum alone is not enough.
    big = _obs(MONTHS, games=1_000_000, ecos=["B00"])
    out = _assess(_obs(MONTHS), big, _obs(["2026-01"], games=500), _obs(["2026-01"], games=1_000_000, ecos=["B00"]))
    assert out.loc["2026-01", "volume_ratio"] > 0.98
    assert out.loc["2026-01", "status"] == "suspected_partial"
    assert out.loc["2026-01", "reasons"] == "low_opening_volume"


def test_a_quiet_month_on_lichess_is_not_mistaken_for_a_partial_one():
    out = _assess(_obs(MONTHS), _obs(["2026-01"], games=700), totals=TOTALS | {"2026-01": 700_000})
    assert out.loc["2026-01", "status"] == "accepted"


def test_missing_openings_make_a_month_suspect():
    out = _assess(_obs(MONTHS), _obs(["2026-01"], ecos=ECOS[:18]))
    assert out.loc["2026-01", "status"] == "suspected_partial"
    assert "openings_missing" in out.loc["2026-01", "reasons"]


def test_normal_volume_is_not_enough_when_collected_too_early():
    out = _assess(_obs(MONTHS), _obs(["2026-01"], collected="2026-02-27"), _obs(["2026-02"], collected="2026-03-28"))
    assert out.loc["2026-01", "status"] == "unverified"  # 27 days after 31 January
    assert out.loc["2026-01", "reasons"] == "collected_early"
    assert out.loc["2026-02", "status"] == "accepted"    # 28 days after 28 February


def test_unusually_high_volume_is_unverified():
    out = _assess(_obs(MONTHS), _obs(["2026-01"], games=1200))
    assert out.loc["2026-01", "status"] == "unverified"
    assert out.loc["2026-01", "reasons"] == "high_volume"


def test_without_a_public_total_a_month_is_unverified():
    totals = {m: n for m, n in TOTALS.items() if m != "2026-01"}
    out = _assess(_obs(MONTHS), _obs(["2026-01"]), totals=totals)
    assert out.loc["2026-01", "status"] == "unverified"
    assert out.loc["2026-01", "reasons"] == "no_public_total"


def test_closed_months_without_data_are_missing_and_the_open_month_is_not_listed():
    out = _assess(_obs(MONTHS), _obs(["2026-02"]))
    assert out.loc["2026-01", "status"] == "missing"
    assert out.loc["2026-03", "status"] == "missing"
    assert "2026-04" not in out.index


def test_partial_months_do_not_lower_the_standard_for_later_ones():
    halves = [_obs([m], games=500) for m in ("2026-01", "2026-02", "2026-03")]
    assert list(_assess(_obs(MONTHS), *halves).status[-3:]) == ["suspected_partial"] * 3


def test_a_repaired_month_is_accepted_while_a_later_one_stays_partial():
    out = _assess(_obs(MONTHS), _obs(["2026-01"], games=1000), _obs(["2026-02"], games=400))
    assert list(out.status[-3:]) == ["accepted", "suspected_partial", "missing"]


def test_undated_data_counts_as_collected_when_the_repository_began():
    # First commit on 2026-04-28: 28 days after March ended, but before April ended.
    months = MONTHS + ["2026-01", "2026-02", "2026-03", "2026-04"]
    out = _assess(_obs(months, collected=None), today=date(2026, 6, 1))
    assert out.loc["2026-03", "status"] == "accepted"
    assert out.loc["2026-03", "basis"] == "legacy"
    assert out.loc["2026-04", "reasons"] == "collected_early"


def test_reading_raw_files_drops_invalid_answers_and_uses_the_latest_check(tmp_path):
    good = {"white": 5, "draws": 1, "black": 4, "moves": []}
    (tmp_path / "A").mkdir()
    (tmp_path / "A" / "A00.json").write_text(json.dumps({
        "eco": "A00",
        "months": {"2026-01": good, "2026-02": {"white": 5, "black": 4}, "2026-03": good | {"draws": -1}, "2026-04": good},
        "_meta": {"collected": {"2026-01": {"collected_at": "2026-02-05T00:00:00Z", "checked_at": "2026-03-10T00:00:00Z"}}},
    }), encoding="utf-8")
    (tmp_path / "A" / "A01.json").write_text("{broken", encoding="utf-8")
    obs = dq.load_observations(tmp_path).set_index("month")
    assert list(obs.index) == ["2026-01", "2026-04"]
    assert obs.loc["2026-01", "games"] == 10
    assert obs.loc["2026-01", "collected_on"] == pd.Timestamp("2026-03-10")
    assert pd.isna(obs.loc["2026-04", "collected_on"])


def test_public_totals_are_parsed_from_the_lichess_list():
    text = "lichess_db_standard_rated_2026-05.pgn.zst 90887615\nlichess_db_standard_rated_2026-04.pgn.zst 89962564\n"
    assert dq.parse_public_totals(text) == {"2026-04": 89962564, "2026-05": 90887615}


def test_a_failed_download_keeps_the_stored_totals(tmp_path, monkeypatch):
    path = tmp_path / "totals.csv"
    path.write_text("month,rated_games\n2026-01,5\n", encoding="utf-8")
    monkeypatch.setattr(dq, "TOTALS_CSV", path)

    def offline(*args, **kwargs):
        raise OSError("offline")
    monkeypatch.setattr(dq, "urlopen", offline)
    assert dq.refresh_public_totals() is False
    assert dq.load_public_totals() == {"2026-01": 5}


def test_accepted_only_keeps_accepted_months(tmp_path, monkeypatch):
    path = tmp_path / "month_quality.csv"
    monkeypatch.setattr(dq, "QUALITY_CSV", path)
    rows = pd.DataFrame({"month": ["2026-02-01", "2026-03", "2026-04", "2026-05"], "v": [1, 2, 3, 4]})
    with pytest.raises(RuntimeError, match="python -m src.data_quality"):
        dq.accepted_only(rows)
    pd.DataFrame({"month": ["2026-02", "2026-03", "2026-04"], "status": ["accepted", "suspected_partial", "unverified"]}).to_csv(path, index=False)
    assert list(dq.accepted_only(rows).v) == [1]  # a month without a status is not accepted either


def test_committed_history_is_accepted_up_to_march_2026():
    obs = dq.load_observations(ROOT / "data" / "raw")
    out = dq.assess_months(obs, dq.load_public_totals(), date(2026, 7, 1)).set_index("month").status
    assert set(out[:"2026-03"]) == {"accepted"}
    assert len(out[:"2026-03"]) == 39


def test_committed_copies_from_before_the_repair_are_not_accepted():
    # Only answers without a collection date, so that this holds after the repair as well.
    obs = dq.load_observations(ROOT / "data" / "raw")
    out = dq.assess_months(obs[obs.collected_on.isna()], dq.load_public_totals(), date(2026, 7, 1)).set_index("month").status
    assert "accepted" not in set(out["2026-04":])
