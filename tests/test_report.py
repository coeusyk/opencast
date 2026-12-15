"""Reports describe the data they were built from, and need nothing else."""
import json
import re

import pandas as pd
import pytest

from src import data_quality, report
from src.expected_score import SCHEMA_VERSION


@pytest.fixture
def run(tmp_path, monkeypatch):
    pd.DataFrame([
        {"eco": eco, "opening_name": f"Opening {eco}", "engine_cp": 0, "engine_reference_score": 0.5,
         "human_win_rate": 0.5, "human_draw_rate": 0.06, "human_loss_rate": 0.44,
         "human_expected_score": 0.5 + delta, "human_games": 100, "delta": delta,
         "interpretation": "human score is above the engine reference", "engine": "Stockfish 16, depth 20",
         "schema_version": SCHEMA_VERSION}
        for eco, delta in (("A00", 0.06), ("B00", -0.05))
    ]).to_csv(tmp_path / "engine.csv", index=False)
    pd.DataFrame([
        {"eco": eco, "opening_name": f"Opening {eco}", "month": f"2026-{m:02d}-01",
         "actual": 0.5 if m <= 5 else None, "forecast": 0.5 if m > 5 else None,
         "is_forecast": m > 5, "structural_break": False}
        for eco in ("A00", "B00", "C00") for m in range(1, 9)  # C00 has no engine comparison
    ]).to_csv(tmp_path / "forecasts.csv", index=False)
    # D00 was observed in June but is not forecast. July has a row without any games.
    pd.DataFrame([
        {"eco": "A00", "month": "2026-05", "total": 900}, {"eco": "D00", "month": "2026-06", "total": 450},
        {"eco": "A00", "month": "2026-07", "total": 0},
    ]).to_csv(tmp_path / "ts.csv", index=False)
    pd.DataFrame({"month": ["2026-05", "2026-06"], "status": ["accepted", "suspected_partial"]}).to_csv(
        tmp_path / "month_quality.csv", index=False)
    monkeypatch.setattr(data_quality, "QUALITY_CSV", tmp_path / "month_quality.csv")

    monkeypatch.setattr(report, "FORECASTS_CSV", str(tmp_path / "forecasts.csv"))
    monkeypatch.setattr(report, "PROCESSED_CSV", str(tmp_path / "ts.csv"))
    monkeypatch.setattr(report, "ENGINE_CSV", str(tmp_path / "engine.csv"))
    monkeypatch.setattr(report, "CATALOG_CSV", str(tmp_path / "missing.csv"))
    monkeypatch.setattr(report, "FINDINGS_DIR", str(tmp_path))
    monkeypatch.setattr(report, "OUTPUT_MD", str(tmp_path / "findings.md"))
    monkeypatch.setattr(report, "OUTPUT_JSON", str(tmp_path / "findings.json"))

    def _run():
        report.run_report()
        return tuple((tmp_path / name).read_text(encoding="utf-8") for name in ("findings.md", "findings.json"))

    return _run


def test_findings_report_the_latest_month_with_observed_games_and_its_status(run):
    markdown, findings = run()
    findings = json.loads(findings)
    assert findings["latest_observed_month"] == "2026-06"
    assert findings["latest_accepted_month"] == "2026-05"
    assert findings["data_completeness"] == "suspected_partial"
    assert findings["schema_version"] == SCHEMA_VERSION
    assert "month" not in findings
    assert ("Analysis uses accepted months up to 2026-05. The latest observed month, 2026-06, is suspected partial "
            "and left out.") in markdown


def test_findings_keep_observed_and_reference_scores_apart(run):
    markdown, _ = run()
    assert ("White's observed expected score is 56.0%, against an engine reference score of 50.0%, "
            "a gap of +6.00 pp.") in markdown


def test_findings_make_no_unsupported_claims(run):
    text = " ".join(run()).lower()
    for claim in ("outperform", "underperform", "misplayed", "theory-dependent", "win-probability", "practical",
                  "20 tracked"):
        assert claim not in text


def test_trends_are_dated_by_their_own_series(run):
    text = " ".join(run())
    assert "stable win-rate trend up to 2026-05" in text
    assert "next three months" not in text
    assert "next horizon" not in text


def test_report_is_repeatable_and_needs_no_key_or_network(run, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "unused")

    def no_network(*args, **kwargs):
        raise AssertionError("the report must not use the network")
    monkeypatch.setattr("socket.socket.connect", no_network)

    def undated(text):
        return re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", "", text)
    first, second = run(), run()
    assert undated(first[0]) == undated(second[0])
    assert first[1] == second[1]
    assert "C00" not in first[0]  # no engine comparison, so no statement about a gap
