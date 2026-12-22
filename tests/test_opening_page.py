"""Browser checks for the engine box on the opening page when analytical fields are missing or incompatible."""
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from src.dashboard.pages.opening_template import render_opening_template
from src.expected_score import SCHEMA_VERSION

sync_api = pytest.importorskip("playwright.sync_api")

ASSETS = Path(__file__).resolve().parent.parent / "src" / "assets"
ORIGIN = "http://opencast.test"

RECORD = {
    "schema_version": SCHEMA_VERSION, "name": "Sicilian Defense", "eco_group": "B", "model_tier": 1, "data_status": "ok",
    "actuals": [{"month": f"2026-0{m}", "win_rate": 0.48} for m in range(1, 6)],
    "structural_breaks": [], "lines_driving_trend": [], "trend_direction": "stable", "trend_confidence": "low",
    "narrative": "Text about the gap.", "engine_cp": 44, "engine_reference_score": 0.5404, "human_win_rate": 0.48,
    "human_draw_rate": 0.06, "human_loss_rate": 0.46, "human_expected_score": 0.51, "human_games": 1000,
    "delta": -0.0304, "interpretation": "human score is close to the engine reference",
}


@pytest.fixture
def open_page():
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()

        def _open(record):
            def serve(route):
                path = urlsplit(route.request.url).path
                name = path.rsplit("/", 1)[-1]
                files = [ASSETS / name, ASSETS / "vendor" / name]
                if not route.request.url.startswith(ORIGIN):
                    route.abort()  # only fonts are loaded from elsewhere
                elif name == "opening.html":
                    route.fulfill(content_type="text/html", body=render_opening_template())
                elif name == "openings_data.json":
                    route.fulfill(json={"B20": record})
                elif name == "opening_lines.json":
                    route.fulfill(json={})
                elif any(f.is_file() for f in files):
                    route.fulfill(path=next(f for f in files if f.is_file()))
                else:
                    route.fulfill(status=404)

            page = browser.new_page()
            page.route("**/*", serve)
            page.goto(f"{ORIGIN}/opening.html?eco=B20")
            page.wait_for_function("document.getElementById('opening-title').textContent.includes('Sicilian')")
            page.wait_for_load_state("networkidle")
            return page

        yield _open
        browser.close()


def test_engine_box_shows_a_current_record(open_page):
    page = open_page(RECORD)
    text = page.locator("#engine-box").inner_text()
    assert "Engine reference score: 54.0%" in text
    assert "51.0%" in text
    assert "Gap: -3.04 pp" in text
    assert page.locator("#opening-narrative").is_visible()


def test_analysis_text_of_the_record_is_shown_as_plain_text(open_page):
    page = open_page({**RECORD, "narrative": "White scored 51.0% <b>here</b>."})
    assert page.locator("#opening-narrative p").inner_text() == "White scored 51.0% <b>here</b>."


def test_the_trend_line_covers_the_months_the_trend_was_fitted_to(open_page):
    # Long fall, then a rise. A line through all months would fall and contradict its own label.
    rates = [0.60, 0.56, 0.52, 0.48, 0.44, 0.45, 0.46, 0.47]
    actuals = [{"month": f"2025-{m:02d}", "win_rate": r} for m, r in enumerate(rates, start=1)]
    page = open_page({**RECORD, "actuals": actuals, "trend_direction": "rising", "trend_since": "2025-05"})
    observed, trend = page.evaluate("document.getElementById('opening-chart').data.map(t => ({name: t.name, x: t.x, y: t.y}))")
    assert (observed["name"], len(observed["x"])) == ("Observed win rate", 8)
    assert trend["name"] == "Trend (rising)"
    assert trend["x"] == ["2025-05", "2025-06", "2025-07", "2025-08"]
    assert trend["y"][-1] > trend["y"][0]


def test_opening_without_data_says_so_and_promises_nothing(open_page):
    text = open_page({**RECORD, "actuals": [], "data_status": "missing", "model_tier": 3}).locator("body").inner_text()
    assert "No game data available for this opening." in text
    assert "nothing can be said about the results of this one" in text
    assert "automatically" not in text


def test_a_later_minor_version_is_still_shown(open_page):
    assert open_page({**RECORD, "schema_version": "2.9.0"}).locator("#engine-box").is_visible()


def test_move_table_says_which_month_is_left_out(open_page):
    line = {"month": "2026-03-01", "uci": "g1f3", "san": "Nf3", "share_of_games": 0.4, "white_win_rate": 0.5,
            "delta_wr_12m": 0.01}
    seen = {"latest_tracked_month": "2026-03", "latest_observed_month": "2026-05", "data_completeness": "suspected_partial"}
    text = open_page({**RECORD, "lines_driving_trend": [line], **seen}).locator("#lines-box").inner_text()
    assert "Move lines are from 2026-03." in text
    assert "Newer games exist up to 2026-05, but that month is suspected partial and left out." in text


def test_move_shifts_of_the_first_schema_version_are_not_shown(open_page):
    # They compared wrong months and moves with a handful of games.
    line = {"month": "2026-05", "san": "Nf3", "share_of_games": 0.4, "white_win_rate": 0.5, "delta_wr_12m": -0.8}
    assert open_page({**RECORD, "lines_driving_trend": [line]}).locator("#lines-box").is_visible()
    assert not open_page({**RECORD, "lines_driving_trend": [line], "schema_version": "1.0.0"}).locator("#lines-box").is_visible()


@pytest.mark.parametrize("change", [
    {"engine_reference_score": None}, {"human_games": None}, {"delta": "n/a"},
    {"schema_version": None}, {"schema_version": "1.0.0"}, {"schema_version": "3.0.0"},
], ids=str)
def test_engine_box_is_hidden_for_missing_or_incompatible_fields(open_page, change):
    record = {k: v for k, v in {**RECORD, **change}.items() if v is not None}  # None removes the field
    page = open_page(record)
    assert not page.locator("#engine-box").is_visible()
    assert "NaN" not in page.locator("body").inner_text()
    assert page.locator("#opening-narrative").is_visible() == ("schema_version" not in change)
