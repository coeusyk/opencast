import json
import os
import subprocess
import sys
from datetime import datetime, timezone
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

from src.month_window import effective_fetch_start, frozen_on, latest_complete_month, refresh_range

FETCH_START: str = effective_fetch_start()

# What the fetcher's exit code means (0 is success).
FETCHER_EXIT_MEANING = {
    1: "finished, but some months failed",
    2: "token or argument problem (the token is missing, expired or invalid, or --to is not a closed month)",
    3: "stopped early (rate limit, request limit, or 5 failed months in a row)",
}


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


def _today_utc():
    return datetime.now(timezone.utc).date()


def _tracked_ecos() -> list[str]:
    import csv as _csv
    with open(CATALOG_CSV, newline="") as f:
        return [
            row["eco"] for row in _csv.DictReader(f)
            if row.get("is_tracked_core", "").lower() == "true"
            or row.get("is_long_tail", "").lower() == "true"
        ]


def get_missing_months() -> list[str]:
    """Return complete months (YYYY-MM) that at least one tracked opening has no stored data for.

    Raw data uses one ``{ECO}.json`` file per opening, stored under a
    per-group subdirectory: ``data/raw/{group}/{ECO}.json``.
    A month counts as stored only if it is a key of ``months``. A note in
    ``_meta.skipped_months`` (zero games, below the minimum) never counts as stored.
    """
    eco_codes = _tracked_ecos()
    all_months = _month_range_to(FETCH_START, latest_complete_month())

    raw_dir = Path("data/raw")
    stored: dict[str, set] = {}
    for eco in eco_codes:
        eco_file = raw_dir / eco[0] / f"{eco}.json"
        try:
            with open(eco_file, encoding="utf-8") as f:
                stored[eco] = set(json.load(f).get("months", {}).keys())
        except Exception:
            stored[eco] = set()

    return [m for m in all_months if any(m not in stored[eco] for eco in eco_codes)]


def _should_fetch(window: list[str]) -> bool:
    """Whether to ask Lichess for the months in *window* (the refresh range)."""
    if STAGES.get("fetch", False):
        return True
    if not window:
        return False

    mode = os.environ.get("AUTO_FETCH_MISSING_DATA", "").strip().lower()
    if mode in {"1", "true", "yes", "y"}:
        print("AUTO_FETCH_MISSING_DATA enabled: fetching the refresh range automatically.")
        return True
    if mode in {"0", "false", "no", "n"}:
        print("AUTO_FETCH_MISSING_DATA disabled: not fetching.")
        return False

    if not sys.stdin.isatty():
        print(
            "Non-interactive run detected and AUTO_FETCH_MISSING_DATA is unset; "
            "not fetching. Set AUTO_FETCH_MISSING_DATA=true to fetch."
        )
        return False

    first, last = window[0], window[-1]
    requests = len(_tracked_ecos()) * len(window)
    answer = input(
        f"Ask Lichess again for the last {len(window)} closed month(s) ({first}..{last}), "
        f"about {requests} requests? [y/N]: "
    ).strip().lower()
    return answer in {"y", "yes"}


def _months_to_repair(missing: list[str], before: str) -> list[str]:
    """Months before *before* that lack data for some opening or were not accepted for analysis.

    One opening with an early copy is enough to keep a month out, and then no data is missing.
    """
    from src.data_quality import QUALITY_CSV, month_status
    status = month_status() if QUALITY_CSV.exists() else {}
    return sorted(m for m in {*missing, *(m for m, s in status.items() if s != "accepted")} if m < before)


def _print_repair_hint(older: list[str]) -> None:
    """Older months are never fetched automatically: say which ones need it and how to repair them."""
    first, last = older[0], older[-1]
    span = len(_month_range_to(first, last))
    per_month = len(_tracked_ecos())
    print(
        f"{len(older)} older month(s) are missing, incomplete or not accepted for analysis: {', '.join(older)}. "
        "They are not fetched automatically."
    )
    print(
        f"Repairing them takes about {per_month} requests per month, up to {per_month * span} for {first}..{last}. "
        "With LICHESS_TOKEN set, run:"
    )
    print("    cd fetcher")
    print(f"    cargo run --release -- --from {first} --to {last} --refresh-before {_today_utc().isoformat()}")


def _run_fetch(first: str, last: str) -> int:
    """Run the fetcher for the refresh range. Returns its exit code (0 means all done)."""
    if not os.environ.get("LICHESS_TOKEN", "").strip():
        print(
            "Fetch aborted: LICHESS_TOKEN is not set. Add it to .env or export it in your shell, "
            "then run again."
        )
        return 2

    print(f"--- Stage: fetch ({first}..{last}) ---")
    # Always build: an old binary does not know the current flags, and cargo does nothing when it is up to date.
    subprocess.run(["cargo", "build"], cwd="fetcher", check=True)

    cmd = [
        "target/debug/fetcher", "--from", first, "--to", last,
        "--refresh-before", _today_utc().isoformat(),
    ]
    return subprocess.run(cmd, cwd="fetcher").returncode


def _skip_or_force(path: str, label: str, force: bool) -> bool:
    if force and os.path.exists(path):
        print(f"Recomputing {label}: ignoring existing {path} due to fresh fetch")
        return False
    return _skip(path, label)


def main():
    _load_env()

    frozen = frozen_on()
    missing = [] if frozen else get_missing_months()
    first, last = refresh_range()
    fetched = False
    if frozen:
        print(f"The dataset is frozen as of {frozen} (config.json, frozen_on). Nothing is fetched or refreshed.")
    elif _should_fetch(_month_range_to(first, last)):
        code = _run_fetch(first, last)
        if code != 0:
            meaning = FETCHER_EXIT_MEANING.get(code, "unexpected exit code")
            print(
                f"Fetcher ended with exit code {code}: {meaning}. "
                "Months stored so far are kept and the later stages are not run. "
                "Run the same command again to continue."
            )
            sys.exit(code)
        fetched = True
    elif any(m >= first for m in missing):
        print(
            "Warning: recent months have missing data but fetch was skipped. "
            "Downstream outputs may be stale."
        )

    force_recompute = fetched

    if STAGES["quality"]:  # always: it takes a second and every later stage depends on it
        print("--- Stage: data quality ---")
        from src.data_quality import refresh_public_totals, run_data_quality
        if not frozen:
            refresh_public_totals()
        run_data_quality()

    older = [] if frozen else _months_to_repair(missing, first)
    if older:
        _print_repair_hint(older)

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
