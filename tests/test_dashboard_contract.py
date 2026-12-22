"""The dashboard shows what the pipeline computed, under the names opencast-spec.yaml documents."""
import json
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml
from jsonschema import Draft202012Validator

from src.dashboard import data_access
from src.dashboard.charts import _build_compare_families_figure, _build_panel2_figure, _build_panel3_figure
from src.dashboard.data_access import _serialize_openings_data
from src.dashboard.pages.engine import render_engine
from src.dashboard.pages.families import render_families
from src.dashboard.pages.overview import render_overview
from src.data_quality import recency
from src.expected_score import SCHEMA_VERSION, engine_reference_score, read_engine_delta
from src.report import _forecast_directions

SPEC = yaml.safe_load((Path(__file__).resolve().parent.parent / "opencast-spec.yaml").read_text(encoding="utf-8"))

ENGINE = pd.DataFrame([{
    "eco": "B20", "opening_name": "Sicilian Defense", "engine_cp": 44, "engine_reference_score": 0.5404,
    "human_win_rate": 0.48, "human_draw_rate": 0.06, "human_loss_rate": 0.46, "human_expected_score": 0.51,
    "human_games": 1000, "delta": -0.0304, "interpretation": "human score is close to the engine reference",
    "engine": "Stockfish 16, depth 20", "schema_version": SCHEMA_VERSION,
}])
CATALOG = pd.DataFrame([
    {"eco": "B20", "name": "Sicilian Defense", "model_tier": 1, "data_status": "ok"},
    {"eco": "B99", "name": "Rare Sicilian", "model_tier": 3, "data_status": "missing"},
])
HISTORY = pd.DataFrame([
    {"eco": "B20", "opening_name": "Sicilian Defense", "month": f"2026-0{m}-01", "actual": 0.48,
     "is_forecast": False, "structural_break": False, "model_tier": 1}
    for m in range(1, 6)
])


STATUS = pd.Series({"2026-05": "accepted", "2026-06": "suspected_partial", "2026-08": "missing"})
OBSERVED = pd.DataFrame({"month": ["2026-05", "2026-06", "2026-07"], "total": [900, 450, 0]})


def _serialize(**kwargs):
    return _serialize_openings_data(HISTORY, ENGINE, CATALOG, **kwargs)


def _pages():
    data = _serialize()
    return {
        "overview": render_overview(HISTORY, ENGINE, None, openings_data=data, recency=recency(OBSERVED, STATUS)),
        "engine": render_engine(data),
        "families": render_families(HISTORY, engine_df=ENGINE, catalog=CATALOG, openings_data=data),
    }


def test_chart_reference_curve_is_the_pipeline_formula():
    curve = next(t for t in _build_panel2_figure(ENGINE).data if t.mode == "lines")
    assert {-300, 0, 300} <= set(curve.x)
    assert list(curve.y) == pytest.approx([engine_reference_score(cp) for cp in curve.x])


def test_charts_plot_human_expected_score():
    points = [t for t in _build_panel2_figure(ENGINE).data if "markers" in t.mode]
    assert [y for t in points for y in t.y] == [0.51]
    assert list(_build_panel3_figure(ENGINE).data[0].y) == [0.51]


def test_family_comparison_shows_the_configured_number_of_months():
    months = [f"{y}-{m:02d}" for y in (2023, 2024, 2025) for m in range(1, 13)]
    data = {f"{family}00": {"eco_group": family, "actuals": [{"month": m, "win_rate": 0.5} for m in months]} for family in "ABCDE"}
    for trace in _build_compare_families_figure(data).data:
        assert [x.strftime("%Y-%m") for x in trace.x] == months[-24:]


def test_opening_records_match_the_spec():
    assert SPEC["info"]["version"] == SCHEMA_VERSION
    record_spec = SPEC["components"]["schemas"]["OpeningRecord"]
    validator = Draft202012Validator({"$ref": "#/components/schemas/OpeningRecord", **SPEC})
    for eco, record in _serialize(recency={"B20": recency(OBSERVED, STATUS)}).items():
        assert [f"{eco}.{e.json_path}: {e.message}" for e in validator.iter_errors(record)] == []
        assert set(record) <= set(record_spec["properties"]), eco


def test_findings_from_another_schema_version_are_ignored(tmp_path, monkeypatch):
    path = tmp_path / "findings.json"
    monkeypatch.setattr(data_access, "FINDINGS_JSON", str(path))
    path.write_text(json.dumps({"month": "2026-07", "panels": {}}), encoding="utf-8")
    assert data_access._load_findings_json() is None
    path.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "panels": {}}), encoding="utf-8")
    assert data_access._load_findings_json() is not None


def test_engine_fields_are_null_without_a_comparison():
    data = _serialize()
    assert data["B20"]["human_expected_score"] == 0.51
    assert data["B20"]["engine_reference_score"] == 0.5404
    for field in ("engine_cp", "engine_reference_score", "human_win_rate", "human_draw_rate", "human_loss_rate",
                  "human_expected_score", "human_games", "delta", "interpretation"):
        assert data["B99"][field] is None


def test_engine_csv_from_another_schema_version_is_rejected(tmp_path):
    path = tmp_path / "engine_delta.csv"
    ENGINE.to_csv(path, index=False)
    assert read_engine_delta(path).loc[0, "delta"] == -0.0304
    for stale in (ENGINE.drop(columns="schema_version"), ENGINE.assign(schema_version="1.0.0")):
        stale.to_csv(path, index=False)
        with pytest.raises(ValueError, match="schema version"):
            read_engine_delta(path)


def test_records_carry_the_text_explained_from_them():
    signals = _forecast_directions(HISTORY)[1]
    data = _serialize(trend_signals=signals, recency={"B20": recency(OBSERVED, STATUS)})
    assert data["B20"]["trend_since"] == "2026-01"
    assert "between January 2026 and May 2026" in data["B20"]["narrative"]
    assert "June 2026 are stored but not used, because that month is suspected partial" in data["B20"]["narrative"]
    assert data["B99"]["narrative"].startswith("No usable game data is stored")


def test_observed_and_accepted_months_are_kept_apart():
    # June has games but is partial, July has none.
    assert recency(OBSERVED, STATUS) == {
        "latest_observed_month": "2026-06", "latest_accepted_month": "2026-05", "data_completeness": "suspected_partial"}
    assert recency(OBSERVED, STATUS.drop("2026-06"))["data_completeness"] == "unverified"
    assert set(recency(OBSERVED.iloc[:0], STATUS).values()) == {None}
    record = _serialize(recency={"B20": recency(OBSERVED, STATUS)})["B20"]
    assert (record["latest_tracked_month"], record["latest_observed_month"], record["data_completeness"]) == (
        "2026-05", "2026-06", "suspected_partial")


def test_overview_sections_are_labelled_by_their_headings():
    html = _pages()["overview"]
    labels = re.findall(r'<section class="analysis-section[^"]*" aria-labelledby="([^"]+)"', html)
    assert len(labels) == html.count('<section class="analysis-section') == len(set(labels)) == 3
    for label in labels:
        assert f'<h2 class="section-title" id="{label}">' in html


def test_old_cached_pages_find_no_engine_comparison():
    # The 1.x detail page showed its engine box unless p_engine was null, and an absent field read as "NaN%".
    assert all(record["p_engine"] is None for record in _serialize().values())


def test_latest_observed_month_is_not_presented_as_complete():
    html = _pages()["overview"]
    assert "Analysis up to: 2026-05" in html
    assert "Latest observed month: 2026-06 (suspected partial)" in html
    assert "Last updated" not in html


def test_the_site_reads_only_the_observed_part_of_the_forecast_file(tmp_path, monkeypatch):
    rows = [("2026-05", 0.48, None, False), ("2026-06", None, 0.61, True)]
    pd.DataFrame([{"eco": "B20", "opening_name": "Sicilian Defense", "month": m, "actual": a, "forecast": f, "lower_ci": f,
                   "upper_ci": f, "is_forecast": p, "structural_break": False, "model_tier": 1, "forecast_quality": "high",
                   "model_name": "mean"} for m, a, f, p in rows]).to_csv(tmp_path / "forecasts.csv", index=False)
    monkeypatch.setattr(data_access, "FORECASTS_CSV", str(tmp_path / "forecasts.csv"))
    history = data_access._read_history()
    assert list(history["month"]) == ["2026-05"]
    assert not {"forecast", "lower_ci", "upper_ci", "forecast_quality", "model_name"} & set(history.columns)


def test_openings_without_data_are_not_counted_as_stable():
    pages = _pages()
    assert "1 stable" in pages["overview"]  # B20, not B99
    assert 'title="1 stable"' in pages["families"]


@pytest.mark.parametrize("claim", [
    "outperform", "underperform", "overperform", "misplayed", "theory-heavy", "Theory-dependent",
    "practical play", "win probability", "Engine Advantage", "regime change", "widespread human play", "driving the trend",
])
def test_pages_do_not_make_unsupported_claims(claim):
    for name, html in _pages().items():
        assert claim.lower() not in html.lower(), name
    script = (Path(__file__).resolve().parent.parent / "src/assets/opening.js").read_text(encoding="utf-8")
    assert claim.lower() not in script.lower()
