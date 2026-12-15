"""Write findings/findings.md and findings/findings.json from the pipeline outputs, by fixed rules."""

import json
import os
from datetime import datetime, timezone

import pandas as pd

from .data_quality import recency, recency_text
from .expected_score import SCHEMA_VERSION, read_engine_delta
from .month_window import month_index

_HERE = os.path.dirname(__file__)
FORECASTS_CSV = os.path.join(_HERE, "..", "data", "output", "forecasts.csv")
PROCESSED_CSV = os.path.join(_HERE, "..", "data", "processed", "openings_ts.csv")
ENGINE_CSV    = os.path.join(_HERE, "..", "data", "output", "engine_delta.csv")
FINDINGS_DIR  = os.path.join(_HERE, "..", "findings")
OUTPUT_MD     = os.path.join(FINDINGS_DIR, "findings.md")
OUTPUT_JSON   = os.path.join(FINDINGS_DIR, "findings.json")
CATALOG_CSV   = os.path.join(_HERE, "..", "data", "openings_catalog.csv")


def _template_finding(row: pd.Series, trend: str, trend_end: str) -> str:
    """Templated finding for one row of engine_delta.csv. The trend is fitted to observed months."""
    return (
        f"White's observed expected score is {row['human_expected_score'] * 100:.1f}%, against an engine "
        f"reference score of {row['engine_reference_score'] * 100:.1f}%, a gap of {row['delta'] * 100:+.2f} pp. "
        f"The {row['interpretation']}. "
        f"Observed results show a {trend} win-rate trend up to {trend_end}."
    )


def _build_findings_json(
    *,
    delta_df: pd.DataFrame,
    directions: dict[str, str],
) -> dict:
    """Headline and panel texts of findings.json."""
    top_pos = delta_df.loc[delta_df["delta"].idxmax()]
    top_neg = delta_df.loc[delta_df["delta"].idxmin()]

    rising = [eco for eco, trend in directions.items() if trend == "rising"]
    falling = [eco for eco, trend in directions.items() if trend == "falling"]

    outliers = (
        delta_df.iloc[delta_df["delta"].abs().sort_values(ascending=False).index]
        .head(4)["eco"]
        .astype(str)
        .tolist()
    )

    highlight_ecos = []
    highlight_ecos.extend(rising[:2])
    highlight_ecos.extend(falling[:2])
    if not highlight_ecos:
        highlight_ecos = delta_df.head(2)["eco"].astype(str).tolist()

    return {
        "headline": (
            f"{top_pos['opening_name']} ({top_pos['eco']}) has the human score furthest above the engine "
            f"reference, and {top_neg['opening_name']} ({top_neg['eco']}) the one furthest below it."
        ),
        "panels": {
            "forecast": {
                "insight": (
                    f"Observed win rates show mixed momentum across openings, with {len(rising)} rising and "
                    f"{len(falling)} falling trends. Forecasts are best read "
                    "alongside uncertainty bands to separate stable trends from short-term noise."
                ),
                "highlight_ecos": list(dict.fromkeys(highlight_ecos))[:4],
            },
            "engine_delta": {
                "insight": (
                    f"Human expected scores run from {top_pos['delta'] * 100:+.1f} pp ({top_pos['eco']}) to "
                    f"{top_neg['delta'] * 100:+.1f} pp ({top_neg['eco']}) relative to the engine reference score."
                ),
                "outliers": outliers,
            },
            "heatmap": {
                "insight": (
                    "Average observed human expected score for White in each ECO family, over the openings "
                    "that have an engine comparison."
                ),
            },
        },
    }


# ── Forecast direction ────────────────────────────────────────────────────────

def _forecast_directions(
    forecasts: pd.DataFrame,
) -> tuple[dict[str, str], dict]:
    """Return (directions, signals) using OLS regression over the actual series.

    *directions* maps eco -> 'rising'|'falling'|'stable'.
    *signals* maps eco -> TrendSignal.
    Structural breaks are also passed to the classifier so trend labels can
    reflect the current regime.
    """
    from .trend_classifier import classify_trend, TrendSignal

    directions: dict[str, str] = {}
    signals: dict[str, TrendSignal] = {}

    for eco, grp in forecasts.groupby("eco"):
        eco = str(eco)  # Convert Scalar to str for dictionary keys
        grp = grp.sort_values("month")
        actual_rows = grp[~grp["is_forecast"]]
        if actual_rows.empty:
            directions[eco] = "stable"
            continue

        breaks = (
            actual_rows["structural_break"].reset_index(drop=True)
            if "structural_break" in actual_rows.columns
            else None
        )
        signal = classify_trend(
            eco,
            actual_rows["actual"].reset_index(drop=True),
            structural_breaks=breaks,
            months=actual_rows["month"],
        )
        directions[eco] = signal.direction
        signals[eco] = signal

    return directions, signals


def _full_series_ols(
    forecasts: pd.DataFrame,
) -> list[tuple[str, str, float, float]]:
    """Compute OLS on full actuals (no break truncation) matching the JS chart logic.

    Returns list of (eco, direction, slope, r_squared) sorted by slope descending.
    """
    from scipy import stats as _stats

    _SLOPE_THRESHOLD = 0.0003
    _MIN_R2 = 0.15
    results: list[tuple[str, str, float, float]] = []

    for eco, grp in forecasts.groupby("eco"):
        grp = grp.sort_values("month")
        rows = grp[~grp["is_forecast"]].dropna(subset=["actual"])
        if len(rows) < 6:
            continue

        reg_result = _stats.linregress(month_index(rows["month"]), rows["actual"].astype(float))  # type: ignore
        slope = float(reg_result[0])  # type: ignore
        r_value = float(reg_result[2])  # type: ignore
        r_sq = r_value ** 2

        if abs(slope) < _SLOPE_THRESHOLD or r_sq < _MIN_R2:
            direction = "stable"
        elif slope > 0:
            direction = "rising"
        else:
            direction = "falling"

        results.append((str(eco), direction, slope, r_sq))

    results.sort(key=lambda t: -t[2])
    return results


def _steepest_trend(forecasts: pd.DataFrame) -> tuple[str, str, float]:
    """Return (eco, name, slope) for the opening with the steepest full-series OLS trend."""
    best_eco: str = ""
    best_name: str = ""
    best_slope: float = 0.0

    for eco, direction, slope, _ in _full_series_ols(forecasts):
        if direction == "stable":
            continue
        if abs(slope) > abs(best_slope):
            best_slope = slope
            best_eco = eco
            grp = forecasts[forecasts["eco"] == eco]
            name_candidate = str(grp["opening_name"].iloc[0]).strip() if not grp.empty else ""
            if not name_candidate or name_candidate == eco:
                try:
                    cat = pd.read_csv(CATALOG_CSV)
                    cat_row = cat[cat["eco"] == eco]
                    name_candidate = str(cat_row["name"].iloc[0]) if not cat_row.empty else ""
                except Exception:
                    name_candidate = ""
            best_name = name_candidate

    return best_eco, best_name, best_slope


# ── Main ──────────────────────────────────────────────────────────────────────

def run_report() -> None:
    forecasts = pd.read_csv(
        FORECASTS_CSV,
        converters={
            "structural_break": lambda value: str(value).strip().lower() == "true",
            "is_forecast": lambda v: str(v).strip().lower() == "true",
        },
    )
    delta_df  = read_engine_delta(ENGINE_CSV)

    directions, _ = _forecast_directions(forecasts)

    data_recency = recency(pd.read_csv(PROCESSED_CSV))
    # An opening can end earlier, so each trend is dated by its own series.
    trend_ends = forecasts[~forecasts["is_forecast"]].groupby("eco")["month"].max().str[:7]
    now = datetime.now(timezone.utc)

    # ── Summary statistics ───────────────────────────────────────────────────
    top_pos = delta_df.loc[delta_df["delta"].idxmax()]
    top_neg = delta_df.loc[delta_df["delta"].idxmin()]
    steep_eco, steep_name, steep_slope = _steepest_trend(forecasts)
    steep_dir = "rising" if steep_slope > 0 else "falling"

    summary = (
        f"Across {len(delta_df)} openings with an engine comparison, "
        f"**{top_pos['opening_name']} ({top_pos['eco']})** has the observed human expected score furthest "
        f"above the engine reference score ({top_pos['delta'] * 100:+.2f} pp, White's side, 2000-rated blitz). "
        f"**{top_neg['opening_name']} ({top_neg['eco']})** is furthest below it "
        f"({top_neg['delta'] * 100:+.2f} pp). The reference is a heuristic curve that is not calibrated for "
        f"these players, so a gap does not show how hard or how well played an opening is."
    )
    if steep_eco:
        summary += (
            f" The steepest win-rate trend in the observed months belongs to "
            f"**{steep_name + ' ' if steep_name and steep_name != steep_eco else ''}({steep_eco})**, which is {steep_dir}."
        )

    # ── Per-opening findings ─────────────────────────────────────────────────
    findings: list[str] = []
    for _, row in delta_df.sort_values("delta", ascending=False).iterrows():
        text = _template_finding(row, directions.get(row["eco"], "stable"), trend_ends.get(row["eco"], "an unknown month"))
        findings.append(f"### {row['eco']}: {row['opening_name']}\n\n{text}")

    lines = [
        "# OpenCast Findings",
        "",
        f"*Generated: {now.strftime('%Y-%m-%d %H:%M UTC')}*",
        "",
        f"*{recency_text(data_recency)}*",
        "",
        "---",
        "",
        "## Summary",
        "",
        summary,
        "",
        "---",
        "",
        "## Per-Opening Analysis",
        "",
        *findings,
        "",
        "---",
        "",
        "*Generated from the data by fixed rules.*",
    ]
    findings_json = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now.strftime("%Y-%m-%d"),
        **data_recency,
        **_build_findings_json(delta_df=delta_df, directions=directions),
    }

    os.makedirs(FINDINGS_DIR, exist_ok=True)
    with open(OUTPUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"findings.md written → {OUTPUT_MD}")
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(findings_json, f, indent=2)
    print(f"findings.json written → {OUTPUT_JSON}")


if __name__ == "__main__":
    run_report()
