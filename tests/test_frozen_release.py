"""The final release: a frozen dataset, no forecasts, and a site that is built offline from committed files."""
import filecmp
import json
import math
import re
import socket
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
import yaml

import main as pipeline
from src import data_quality, month_window, move_stats, report
from src.dashboard import builder
from src.dashboard.data_access import OUTPUT_DIR

ROOT = Path(__file__).resolve().parent.parent
PAGES = ("index", "openings", "opening", "families", "engine")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    """The site as deploy.yml builds it, without any network connection."""
    root = tmp_path_factory.mktemp("release")
    with pytest.MonkeyPatch.context() as patch:
        def refuse(*args, **kwargs):
            raise AssertionError("the build tried to open a network connection")
        patch.setattr(socket.socket, "connect", refuse)
        patch.setattr(builder, "OUTPUT_DIR", str(root / "site"))
        patch.setattr(builder, "ASSETS_DIR", str(root / "site" / "assets"))
        patch.setattr(builder, "MOVE_STATS_CSV", str(root / "move_stats.csv"))
        move_stats.run_move_stats(output_csv=root / "move_stats.csv")
        builder.run_visualizer()
    return root / "site"


@pytest.fixture(scope="module")
def records(site):
    return json.loads((site / "assets" / "openings_data.json").read_text(encoding="utf-8"))


def _published_texts(site):
    for path in sorted(site.rglob("*")):
        if path.suffix in {".html", ".json"} or path.name in {"opening.js", "nav.js", "shared.css"}:
            yield path.relative_to(site).as_posix(), path.read_text(encoding="utf-8")


@pytest.mark.parametrize("word", ["forecast", "fcst", "projected", "holt", "arima", "you should", "should adopt", "recommend"])
def test_nothing_published_forecasts_or_recommends(site, word):
    assert [name for name, text in _published_texts(site) if word in text.lower()] == []


@pytest.mark.parametrize("word", ["forecast", "recommend"])
def test_findings_do_not_forecast_or_recommend(word):
    for name in ("findings.md", "findings.json"):
        assert word not in (ROOT / "findings" / name).read_text(encoding="utf-8").lower()


def test_only_accepted_months_are_published(records):
    status = data_quality.month_status()
    accepted = set(status.index[status == "accepted"])
    used = {point["month"][:7] for r in records.values() for point in r["actuals"]}
    assert used == accepted
    assert (min(used), max(used), len(used)) == ("2023-01", "2026-03", 39)
    assert {line["month"][:7] for r in records.values() for line in r["lines_driving_trend"]} <= accepted


@pytest.mark.parametrize("page", PAGES)
def test_every_page_says_what_the_data_covers(site, page):
    text = re.sub(r"<[^>]+>", "", (site / f"{page}.html").read_text(encoding="utf-8"))
    assert "Frozen historical dataset" in text
    assert "January 2023 to March 2026" in text
    assert "April and May 2026 are stored but incomplete, and are not used" in text


@pytest.mark.parametrize("page", PAGES)
def test_scripts_and_local_files_are_part_of_the_site(site, page):
    html = (site / f"{page}.html").read_text(encoding="utf-8")
    scripts = re.findall(r'<script[^>]*\ssrc="([^"]+)"', html)
    assert scripts and all(src.startswith("assets/") for src in scripts)
    for ref in [*scripts, *re.findall(r'(?:src|href)="(assets/[^"]+)"', html)]:
        assert (site / ref).is_file(), ref


def _same(a, b):
    """Equal, except for the last digits of fitted numbers, which depend on the processor."""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    return a == b


def test_committed_site_is_what_a_fresh_build_gives(site, records):
    committed = Path(OUTPUT_DIR)
    names = {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()}
    assert {p.relative_to(committed).as_posix() for p in committed.rglob("*") if p.is_file()} == names
    data = "assets/openings_data.json"
    assert _same(records, json.loads((committed / data).read_text(encoding="utf-8")))
    assert [n for n in sorted(names - {data}) if not filecmp.cmp(site / n, committed / n, shallow=False)] == []


@pytest.fixture
def later(monkeypatch):
    """Run as if it were a few years later."""
    class Later(date):
        @classmethod
        def today(cls):
            return cls(2031, 5, 20)
    monkeypatch.setattr(month_window, "date", Later)
    monkeypatch.setattr(data_quality, "date", Later)


def test_no_month_drops_out_of_the_dataset_as_time_passes(later):
    # Ingestion and the move table keep the last 48 months, counted from here.
    assert month_window.earliest_tracked_month(month_window.latest_complete_month()) <= "2023-01"
    assert month_window.effective_fetch_start() == "2023-01"


def test_month_quality_does_not_depend_on_the_day_it_is_computed(later, tmp_path, monkeypatch):
    committed = data_quality.QUALITY_CSV
    monkeypatch.setattr(data_quality, "QUALITY_CSV", tmp_path / "month_quality.csv")
    data_quality.run_data_quality()
    assert (tmp_path / "month_quality.csv").read_bytes() == committed.read_bytes()


def test_findings_are_what_a_fresh_report_gives(later, tmp_path, monkeypatch):
    monkeypatch.setattr(report, "FINDINGS_DIR", str(tmp_path))
    for target, name in (("OUTPUT_MD", "findings.md"), ("OUTPUT_JSON", "findings.json")):
        monkeypatch.setattr(report, target, str(tmp_path / name))
    report.run_report()
    for name in ("findings.md", "findings.json"):
        assert (tmp_path / name).read_bytes() == (ROOT / "findings" / name).read_bytes(), name


def test_latest_stored_month_counts_months_with_too_few_games_for_analysis(records):
    stored = data_quality.load_observations().groupby("eco")["month"].max().to_dict()
    assert {eco: r["latest_observed_month"] for eco, r in records.items() if r["latest_observed_month"]} == stored


def test_overview_and_findings_name_the_same_steepest_trend(site):
    card = re.search(r"Steepest fitted trend.*?eco=([A-E]\d\d)", (site / "index.html").read_text(encoding="utf-8"), re.S)
    text = re.search(r"steepest .*? belongs to \*\*.*?\(([A-E]\d\d)\)\*\*", (ROOT / "findings" / "findings.md").read_text(encoding="utf-8"))
    assert card.group(1) == text.group(1)


def test_the_frozen_pipeline_contacts_nobody(later, monkeypatch, capsys):
    def refuse(*args, **kwargs):
        raise AssertionError("a frozen run must not fetch")
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    monkeypatch.setenv("LICHESS_TOKEN", "secret-token-value")
    monkeypatch.setattr(pipeline.subprocess, "run", refuse)
    monkeypatch.setattr(data_quality, "urlopen", refuse)
    for stage in pipeline.STAGES:
        monkeypatch.setitem(pipeline.STAGES, stage, stage == "quality")
    monkeypatch.setattr(data_quality, "run_data_quality", lambda: pd.DataFrame())
    pipeline.main()
    out = capsys.readouterr().out
    assert "frozen" in out
    assert "cargo run" not in out  # no advice to repair months


def test_only_tests_and_the_deployment_are_automated():
    workflows = {p.name: yaml.safe_load(p.read_text(encoding="utf-8")) for p in (ROOT / ".github" / "workflows").glob("*.yml")}
    triggers = {name: set(wf.get("on", wf.get(True))) for name, wf in workflows.items()}  # YAML 1.1 reads `on` as True
    assert triggers == {"deploy.yml": {"workflow_dispatch"}, "test.yml": {"pull_request"}}
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        assert "secrets." not in path.read_text(encoding="utf-8")
    # A skipped step would end as a success while the old site stays online.
    assert [step["name"] for step in workflows["deploy.yml"]["jobs"]["deploy"]["steps"] if "if" in step] == []
