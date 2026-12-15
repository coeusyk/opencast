import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None

STAGES = {
    "fetch"  : False,  # set True to re-fetch from Lichess
    "quality": True,
    "ingest" : True,
    "moves"  : True,
    "select" : True,
    "ts"     : True,
    "engine" : True,
    "viz"    : True,
    "report" : True,
}

PROCESSED_CSV  = "data/processed/openings_ts.csv"
MOVE_STATS_CSV = "data/output/move_stats.csv"
CATALOG_CSV    = "data/openings_catalog.csv"
FORECASTS_CSV  = "data/output/forecasts.csv"
ENGINE_CSV     = "data/output/engine_delta.csv"
DASHBOARD_HTML = "data/output/dashboard/index.html"
FINDINGS_MD    = "FINDINGS.md"

from src.month_window import effective_fetch_start

FETCH_START: str = effective_fetch_start()


def _load_env() -> None:
    """Load environment variables from .env when python-dotenv is available."""
    if load_dotenv is None:
        return
    load_dotenv(Path(".env"))
    load_dotenv()


def _skip(path: str, label: str) -> bool:
    if os.path.exists(path):
        print(f"Skipping {label}: {path} already exists")
        return True
    return False


def _month_range(start: str) -> list[str]:
    """Return every YYYY-MM from *start* up to and including the current month."""
    sy, sm = map(int, start.split("-"))
    today = date.today()
    months = []
    y, m = sy, sm
    while (y, m) <= (today.year, today.month):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return months


def _month_range_to(start: str, end: str) -> list[str]:
    """Return every YYYY-MM from *start* up to and including *end*."""
    sy, sm = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    months = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return months


def _latest_complete_month() -> str:
    """Return the latest complete month (YYYY-MM), i.e. previous month."""
    today = date.today()
    if today.month == 1:
        return f"{today.year - 1:04d}-12"
    return f"{today.year:04d}-{today.month - 1:02d}"


def get_missing_months() -> list[str]:
    """Return complete months (YYYY-MM) not fully covered in data/raw/.

    Raw data uses one ``{ECO}.json`` file per opening, stored under a
    per-group subdirectory: ``data/raw/{group}/{ECO}.json``.
    Each file contains a ``months`` dict and a ``_meta.skipped_months`` dict.
    A month is considered *covered* for an ECO if it appears in either dict.
    """
    import csv as _csv
    with open(CATALOG_CSV, newline="") as f:
        eco_codes = [
            row["eco"] for row in _csv.DictReader(f)
            if row.get("is_tracked_core", "").lower() == "true"
            or row.get("is_long_tail", "").lower() == "true"
        ]
    all_months = _month_range_to(FETCH_START, _latest_complete_month())

    raw_dir = Path("data/raw")

    # Build per-ECO coverage: months dict keys ∪ skipped_months keys
    coverage: dict[str, set] = {}
    for eco in eco_codes:
        eco_file = raw_dir / eco[0] / f"{eco}.json"
        if not eco_file.exists():
            coverage[eco] = set()
            continue
        try:
            with open(eco_file, encoding="utf-8") as f:
                data = json.load(f)
            fetched = set(data.get("months", {}).keys())
            skipped = set(data.get("_meta", {}).get("skipped_months", {}).keys())
            coverage[eco] = fetched | skipped
        except Exception:
            coverage[eco] = set()

    missing_months = []
    for month in all_months:
        if any(month not in coverage.get(eco, set()) for eco in eco_codes):
            missing_months.append(month)
    return missing_months


def _should_fetch_missing_data(missing: list[str]) -> bool:
    if STAGES.get("fetch", False):
        return True
    if not missing:
        return False

    mode = os.environ.get("AUTO_FETCH_MISSING_DATA", "").strip().lower()
    if mode in {"1", "true", "yes", "y"}:
        print("AUTO_FETCH_MISSING_DATA enabled: fetching missing months automatically.")
        return True
    if mode in {"0", "false", "no", "n"}:
        print("AUTO_FETCH_MISSING_DATA disabled: not fetching missing months.")
        return False

    if not sys.stdin.isatty():
        print(
            "Non-interactive run detected and AUTO_FETCH_MISSING_DATA is unset; "
            "not fetching missing months. Set AUTO_FETCH_MISSING_DATA=true to auto-fetch."
        )
        return False

    first, last = missing[0], missing[-1]
    answer = input(
        f"Detected {len(missing)} missing complete month(s) in data/raw/ ({first}..{last}). "
        "Fetch now? [Y/n]: "
    ).strip().lower()
    return answer in {"", "y", "yes"}


def _run_fetch_for_missing_months(missing: list[str]) -> bool:
    if not missing:
        print("Fetch: all expected files present, nothing to do.")
        return False

    lichess_token = os.environ.get("LICHESS_TOKEN", "").strip()
    if not lichess_token:
        print(
            "Fetch aborted: LICHESS_TOKEN is not set. Add it to .env or export it in your shell, "
            "then run again."
        )
        return False

    first, last = missing[0], missing[-1]
    print(f"--- Stage: fetch ({len(missing)} months missing, {first}-{last}) ---")
    fetcher_bin = Path("target/debug/fetcher")
    if not fetcher_bin.exists():
        print("Building fetcher...")
        subprocess.run(["cargo", "build"], cwd="fetcher", check=True)

    try:
        subprocess.run(
            [str(fetcher_bin), "--from", first, "--to", last],
            cwd="fetcher",
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"Fetch failed with exit code {exc.returncode}.")
        print(
            "If you see HTTP 401 Unauthorized, your LICHESS_TOKEN is missing, expired, or invalid. "
            "Regenerate token and retry."
        )
        return False

    return True


def _skip_or_force(path: str, label: str, force: bool) -> bool:
    if force and os.path.exists(path):
        print(f"Recomputing {label}: ignoring existing {path} due to fresh fetch")
        return False
    return _skip(path, label)


def main():
    _load_env()

    missing = get_missing_months()
    fetched = False
    attempted_fetch = False
    if _should_fetch_missing_data(missing):
        attempted_fetch = True
        fetched = _run_fetch_for_missing_months(missing)

    if missing and attempted_fetch and not fetched:
        print(
            "Aborting run because fetch was requested but did not complete successfully."
        )
        return

    if missing and not fetched:
        print(
            "Warning: missing complete month data detected but fetch was skipped. "
            "Downstream outputs may be stale."
        )

    force_recompute = fetched

    if STAGES["quality"]:  # always: it takes a second and every later stage depends on it
        print("--- Stage: data quality ---")
        from src.data_quality import refresh_public_totals, run_data_quality
        refresh_public_totals()
        run_data_quality()

    if STAGES["ingest"] and not _skip_or_force(PROCESSED_CSV, "ingest", force_recompute):
        print("--- Stage: ingest ---")
        from src.ingest import ingest
        ingest()

    if STAGES["moves"] and not _skip_or_force(MOVE_STATS_CSV, "move stats", force_recompute):
        print("--- Stage: move stats ---")
        from src.move_stats import run_move_stats
        run_move_stats()

    if STAGES["select"] and not _skip_or_force(CATALOG_CSV, "select", force_recompute):
        print("--- Stage: select ---")
        from src.select_openings import run_select_openings
        run_select_openings()

    if STAGES["ts"] and not _skip_or_force(FORECASTS_CSV, "timeseries", force_recompute):
        print("--- Stage: timeseries ---")
        from src.timeseries import run_timeseries
        run_timeseries()

    if STAGES["engine"] and not _skip_or_force(ENGINE_CSV, "engine delta", force_recompute):
        print("--- Stage: engine delta ---")
        from src.engine_delta import run_engine_delta
        run_engine_delta()

    if STAGES["report"] and os.path.exists(FORECASTS_CSV) and os.path.exists(ENGINE_CSV):
        print("--- Stage: report ---")
        from src.report import run_report
        run_report()

    if STAGES["viz"] and not _skip_or_force(DASHBOARD_HTML, "visualizer", force_recompute):
        print("--- Stage: visualizer ---")
        from src.visualizer import run_visualizer
        run_visualizer()


if __name__ == "__main__":
    main()
