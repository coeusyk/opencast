"""Browser checks for the openings table: URL state is data, never code, and survives a round trip."""
import functools
import http.server
import json
import shutil
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pandas as pd
import pytest

from src.dashboard.pages.opening_template import render_opening_template
from src.dashboard.pages.openings import render_openings_table

sync_api = pytest.importorskip("playwright.sync_api")

ASSETS = Path(__file__).resolve().parent.parent / "src" / "assets"


def _opening(name, tier, win_rate, delta):
    return {
        "name": name, "eco_group": None, "model_tier": tier, "data_status": "ok",
        "actuals": [{"month": "2026-01-01", "win_rate": win_rate}], "forecast": [],
        "structural_breaks": [], "delta": delta, "forecast_quality": "high",
        "narrative": "", "lines_driving_trend": [], "trend_direction": "stable",
    }


OPENINGS = {
    "A00": _opening("Polish Opening", 1, 0.50, 0.06),
    "B20": _opening("Sicilian Defense", 1, 0.48, -0.02),
    "B33": _opening("Sicilian Defense: Sveshnikov", 2, 0.47, None),
    "C20": _opening("King's Gambit", 1, 0.49, 0.01),
}


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    root = tmp_path_factory.mktemp("site")
    assets = root / "assets"
    assets.mkdir()
    for src in [*ASSETS.glob("*.*"), *(ASSETS / "vendor").glob("*.*")]:
        shutil.copy(src, assets / src.name)
    (assets / "openings_data.json").write_text(json.dumps(OPENINGS), encoding="utf-8")
    (assets / "opening_lines.json").write_text("{}", encoding="utf-8")
    empty = pd.DataFrame()
    (root / "openings.html").write_text(render_openings_table(empty, empty, empty), encoding="utf-8")
    (root / "opening.html").write_text(render_opening_template(), encoding="utf-8")

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(_QuietHandler, directory=str(root))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        instance = p.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser, site):
    context = browser.new_context()
    context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(site) else r.abort())
    page = context.new_page()
    page.executions = []
    page.expose_function("pwned", lambda: page.executions.append(page.url))
    yield page
    context.close()


def _open_table(page, site, hash_=""):
    page.goto(f"{site}/openings.html{hash_}")
    page.wait_for_selector("#openings-tbody tr")


PAYLOADS = [
    "#a';pwned();//",
    "#sort=x'+pwned()+'",
    '#sort="><img/src=x/onerror=pwned()>',
]


@pytest.mark.parametrize("payload", PAYLOADS)
@pytest.mark.parametrize("hash_normalised", [True, False])
def test_url_state_never_executes(page, site, payload, hash_normalised):
    # The page rewrites the hash through URLSearchParams before rendering rows, and that rewrite alone
    # hides an unsafe sink. Disabling it checks the row rendering itself.
    if not hash_normalised:
        page.add_init_script("history.replaceState = () => {};")
    _open_table(page, site, payload)
    page.locator("#openings-tbody tr", has_text="B20").first.click()
    page.wait_for_url("**/opening.html?*")
    assert parse_qs(urlsplit(page.url).query)["eco"] == ["B20"]
    assert page.executions == []


def test_opening_names_render_as_text(page, site):
    hostile = "<img src=x onerror=pwned()>"
    page.route("**/openings_data.json", lambda r: r.fulfill(json={"C20": _opening(hostile, 1, 0.49, 0.01)}))
    _open_table(page, site)
    assert page.locator("#openings-tbody td").nth(1).inner_text() == hostile
    assert page.locator("#openings-tbody img").count() == 0
    assert page.executions == []


@pytest.mark.parametrize("activate", ["click", "Enter", "Space", "details"])
def test_filters_survive_detail_page_and_back(page, site, activate):
    _open_table(page, site, "#q=sicilian&groups=B&tiers=1,2&sort=win_rate&asc=1")
    rows = page.locator("#openings-tbody tr")
    assert [r.split("\t")[0] for r in rows.all_inner_texts()] == ["B33", "B20"]

    if activate == "click":
        rows.first.click()
    elif activate == "details":
        rows.first.get_by_role("link", name="Details").click()
    else:
        rows.first.focus()
        page.keyboard.press(activate)
    page.wait_for_url("**/opening.html?*")
    assert parse_qs(urlsplit(page.url).query)["eco"] == ["B33"]

    page.locator("#back-to-openings").click()
    page.wait_for_url("**/openings.html#*")
    page.wait_for_selector("#openings-tbody tr")
    assert page.locator("#search-box").input_value() == "sicilian"
    assert page.locator('.ms-cb[data-filter="group"]:checked').evaluate_all("els => els.map(e => e.value)") == ["B"]
    assert page.locator('.ms-cb[data-filter="tier"]:checked').evaluate_all("els => els.map(e => e.value)") == ["1", "2"]
    assert [r.split("\t")[0] for r in rows.all_inner_texts()] == ["B33", "B20"]
