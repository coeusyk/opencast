"""Refresh policy of main.py for a dataset that is still collected. No network, no real fetcher.

The published dataset is frozen, see test_frozen_release.py. These rules apply again once frozen_on is removed.
"""

import json
import sys
import types
from datetime import date
from types import SimpleNamespace

import pytest

import main as pipeline
from src import data_quality, month_window
from src.month_window import REFRESH_MONTHS, refresh_range


# ---------- refresh_range ----------


def test_refresh_range_is_the_last_three_closed_months():
    assert REFRESH_MONTHS == 3
    assert refresh_range(date(2026, 7, 15)) == ("2026-04", "2026-06")
    assert refresh_range(date(2026, 7, 1)) == ("2026-04", "2026-06")
    assert refresh_range(date(2026, 12, 31)) == ("2026-09", "2026-11")


@pytest.mark.parametrize(
    "today, expected",
    [
        (date(2027, 1, 10), ("2026-10", "2026-12")),
        (date(2027, 2, 10), ("2026-11", "2027-01")),
        (date(2027, 3, 10), ("2026-12", "2027-02")),
        (date(2027, 4, 1), ("2027-01", "2027-03")),
    ],
)
def test_refresh_range_across_a_year_boundary(today, expected):
    assert refresh_range(today) == expected


def test_refresh_range_never_starts_before_the_fetch_start(monkeypatch):
    monkeypatch.setattr(month_window, "load_config", lambda: {"fetch_start": "2026-05", "max_tracked_months": 48})
    assert refresh_range(date(2026, 7, 15)) == ("2026-05", "2026-06")


# ---------- main.py: what counts as stored, what is fetched ----------


CATALOG = "eco,is_tracked_core,is_long_tail\nA00,true,false\nB01,false,true\nC00,false,false\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data" / "raw").mkdir(parents=True)
    (tmp_path / "data" / "openings_catalog.csv").write_text(CATALOG, encoding="utf-8")
    fetcher = tmp_path / "fetcher" / "target" / "debug"
    fetcher.mkdir(parents=True)
    (fetcher / "fetcher").write_text("", encoding="utf-8")
    monkeypatch.setattr(data_quality, "QUALITY_CSV", tmp_path / "month_quality.csv")
    monkeypatch.setattr(pipeline, "frozen_on", lambda: None)
    monkeypatch.setattr(pipeline, "FETCH_START", "2026-01")
    monkeypatch.setattr(pipeline, "latest_complete_month", lambda: "2026-06")
    monkeypatch.setattr(pipeline, "refresh_range", lambda: ("2026-04", "2026-06"))
    monkeypatch.setattr(pipeline, "_today_utc", lambda: date(2026, 7, 15))
    for key in pipeline.STAGES:
        monkeypatch.setitem(pipeline.STAGES, key, False)
    monkeypatch.delenv("AUTO_FETCH_MISSING_DATA", raising=False)
    monkeypatch.setenv("LICHESS_TOKEN", "secret-token-value")
    return tmp_path


def put_raw(root, eco, months, skipped=None):
    p = root / "data" / "raw" / eco[0] / f"{eco}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"eco": eco, "months": {m: {"white": 1, "draws": 0, "black": 0} for m in months}}
    if skipped is not None:
        doc["_meta"] = {"skipped_months": skipped}
    p.write_text(json.dumps(doc), encoding="utf-8")


def fake_run(monkeypatch, returncode=0):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0 if cmd[0] == "cargo" else returncode)

    monkeypatch.setattr(pipeline.subprocess, "run", run)
    return calls


def test_a_skip_note_does_not_count_as_stored(repo):
    # A00 has two stored months, one zero-game note; B01 has everything.
    put_raw(repo, "A00", ["2026-01", "2026-03"], skipped={"2026-05": "zero_games", "2026-06": {"reason": "zero_games"}})
    put_raw(repo, "B01", ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"])
    assert pipeline.get_missing_months() == ["2026-02", "2026-04", "2026-05", "2026-06"]


def test_a_stored_month_counts_as_stored(repo):
    for eco in ("A00", "B01"):
        put_raw(repo, eco, ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"])
    assert pipeline.get_missing_months() == []


def test_the_fetcher_gets_the_refresh_range_and_todays_date(repo, monkeypatch, capsys):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    calls = fake_run(monkeypatch)
    pipeline.main()
    # An old binary exists in the fixture, yet the fetcher is always built first so that it knows the flags.
    assert len(calls) == 2
    assert calls[0][0] == ["cargo", "build"] and calls[0][1]["cwd"] == "fetcher"
    cmd, kwargs = calls[1]
    assert cmd[1:] == ["--from", "2026-04", "--to", "2026-06", "--refresh-before", "2026-07-15"]
    assert cmd[0].endswith("target/debug/fetcher")
    assert kwargs["cwd"] == "fetcher"
    assert "secret-token-value" not in capsys.readouterr().out


def test_older_missing_months_are_printed_with_the_repair_command_and_not_fetched(repo, monkeypatch, capsys):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    calls = fake_run(monkeypatch)
    pipeline.main()
    out = capsys.readouterr().out
    fetches = [c for c, _ in calls if c[0] != "cargo"]
    assert len(fetches) == 1 and "2026-01" not in fetches[0]
    assert "2026-01" in out and "2026-03" in out
    assert "cd fetcher" in out
    assert "--from 2026-01 --to 2026-03 --refresh-before 2026-07-15" in out
    assert "2 requests per month" in out  # two tracked openings in the test catalog
    assert "secret-token-value" not in out


def test_a_stored_month_that_is_not_accepted_is_named_for_repair(repo, capsys):
    # One early copy keeps February out although no data is missing. May is in the normal range anyway.
    for eco in ("A00", "B01"):
        put_raw(repo, eco, ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"])
    (repo / "month_quality.csv").write_text(
        "month,status\n2026-01,accepted\n2026-02,unverified\n2026-03,accepted\n2026-05,suspected_partial\n", encoding="utf-8")
    pipeline.main()
    assert "--from 2026-02 --to 2026-02 --refresh-before 2026-07-15" in capsys.readouterr().out


def test_nothing_is_fetched_without_the_switch_in_a_non_interactive_run(repo, monkeypatch):
    calls = fake_run(monkeypatch)
    pipeline.main()
    assert calls == []


@pytest.mark.parametrize("answer, fetches", [("", 0), ("n", 0), ("yes", 1), ("y", 1), ("Y", 1)])
def test_the_prompt_defaults_to_no_and_names_the_request_count(repo, monkeypatch, answer, fetches):
    monkeypatch.setattr(pipeline.sys.stdin, "isatty", lambda: True, raising=False)
    prompts = []
    monkeypatch.setattr("builtins.input", lambda p="": prompts.append(p) or answer)
    calls = fake_run(monkeypatch)
    pipeline.main()
    assert "[y/N]" in prompts[0]
    assert "about 6 requests" in prompts[0]  # two tracked openings times three months
    assert len([c for c, _ in calls if c[0] != "cargo"]) == fetches


@pytest.mark.parametrize("code", [1, 2, 3])
def test_a_nonzero_fetcher_exit_code_stops_before_the_later_stages(repo, monkeypatch, capsys, code):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    monkeypatch.setitem(pipeline.STAGES, "ingest", True)
    ran = []
    monkeypatch.setitem(sys.modules, "src.ingest", types.SimpleNamespace(ingest=lambda: ran.append("ingest")))
    fake_run(monkeypatch, returncode=code)
    with pytest.raises(SystemExit) as exc:
        pipeline.main()
    assert exc.value.code == code
    assert ran == []
    out = capsys.readouterr().out
    assert f"exit code {code}" in out
    assert "secret-token-value" not in out


def test_a_clean_fetch_goes_on_to_the_later_stages(repo, monkeypatch):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    monkeypatch.setitem(pipeline.STAGES, "ingest", True)
    ran = []
    monkeypatch.setitem(sys.modules, "src.ingest", types.SimpleNamespace(ingest=lambda: ran.append("ingest")))
    fake_run(monkeypatch, returncode=0)
    pipeline.main()
    assert ran == ["ingest"]
