"""Reports describe the data they were built from, and never reuse text from an older delta."""
import json

import pandas as pd
import pytest

from src import data_quality, report
from src.expected_score import SCHEMA_VERSION


class _FakeGroq:
    """Answers the findings prompt with nothing usable and every narrative prompt with one entry."""

    def __init__(self):
        self.prompts = []
        self.chat = self.completions = self

    def create(self, messages, **kwargs):
        self.prompts.append(messages[0]["content"])
        text = "{}" if len(self.prompts) == 1 else json.dumps({"A00": "Fresh text."})
        message = type("Message", (), {"content": text})
        return type("Response", (), {"choices": [type("Choice", (), {"message": message})]})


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
    (tmp_path / "narratives.json").write_text(
        json.dumps({"per_opening": {"A00": "Old claim.", "B00": "Old claim."}}), encoding="utf-8")

    monkeypatch.setattr(report, "FORECASTS_CSV", str(tmp_path / "forecasts.csv"))
    monkeypatch.setattr(report, "PROCESSED_CSV", str(tmp_path / "ts.csv"))
    monkeypatch.setattr(report, "ENGINE_CSV", str(tmp_path / "engine.csv"))
    monkeypatch.setattr(report, "CATALOG_CSV", str(tmp_path / "missing.csv"))
    monkeypatch.setattr(report, "FINDINGS_DIR", str(tmp_path))
    for name in ("OUTPUT_MD", "OUTPUT_JSON", "NARRATIVES_JSON"):
        filename = {"OUTPUT_MD": "findings.md", "OUTPUT_JSON": "findings.json"}.get(name, "narratives.json")
        monkeypatch.setattr(report, name, str(tmp_path / filename))

    def _run(client=None):
        monkeypatch.setattr(report, "_get_groq_client", lambda: client)
        report.run_report()
        return tuple(
            (tmp_path / name).read_text(encoding="utf-8")
            for name in ("findings.md", "findings.json", "narratives.json")
        )

    return _run


def test_findings_report_the_latest_month_with_observed_games_and_its_status(run):
    markdown, findings, _ = run()
    findings = json.loads(findings)
    assert findings["latest_observed_month"] == "2026-06"
    assert findings["latest_accepted_month"] == "2026-05"
    assert findings["data_completeness"] == "suspected_partial"
    assert findings["schema_version"] == SCHEMA_VERSION
    assert "month" not in findings
    assert ("Analysis uses accepted months up to 2026-05. The latest observed month, 2026-06, is suspected partial "
            "and left out.") in markdown


def test_findings_keep_observed_and_reference_scores_apart(run):
    markdown, _, _ = run()
    assert ("White's observed expected score is 56.0%, against an engine reference score of 50.0%, "
            "a gap of +6.00 pp.") in markdown


def test_findings_make_no_unsupported_claims(run):
    text = " ".join(run()[:2]).lower()
    for claim in ("outperform", "underperform", "misplayed", "theory-dependent", "win-probability", "practical",
                  "20 tracked"):
        assert claim not in text


def test_trends_are_dated_by_their_own_series(run):
    text = " ".join(run()[:2])
    assert "stable win-rate trend up to 2026-05" in text
    assert "next three months" not in text
    assert "next horizon" not in text


def test_missing_comparison_reaches_the_prompt_as_null(run):
    client = _FakeGroq()
    run(client)
    records = client.prompts[1].split("Openings to analyse:")[1].split("RULES")[0]
    by_eco = {r["eco"]: r for r in json.loads(records)}
    assert by_eco["A00"]["delta"] == 0.06
    assert by_eco["C00"]["delta"] is None
    assert by_eco["C00"]["interpretation"] is None


def test_old_narratives_are_cleared_without_a_provider(run):
    narratives = json.loads(run()[2])
    assert narratives["schema_version"] == SCHEMA_VERSION
    assert narratives["per_opening"] == {}


def test_old_narratives_are_not_merged_into_new_ones(run):
    client = _FakeGroq()
    _, _, narratives = run(client)
    assert json.loads(narratives)["per_opening"] == {"A00": "Fresh text."}
    assert json.loads(narratives)["schema_version"] == SCHEMA_VERSION
    for claim in ("outperform", "underperform", "prediction"):
        assert all(claim not in prompt for prompt in client.prompts)
