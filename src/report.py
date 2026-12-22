"""Write findings/findings.md and findings/findings.json from the pipeline outputs, by fixed rules."""

import json
import os

import pandas as pd

from .data_quality import coverage_text, recency
from .expected_score import SCHEMA_VERSION, read_engine_delta
from .month_window import reference_date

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
            "trends": {
                "insight": (
                    f"Few clear trends. Of {len(directions)} openings with a monthly series, {len(rising)} were rising "
                    f"and {len(falling)} falling over their last months, and the others showed no clear trend."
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


def _steepest_trend(forecasts: pd.DataFrame, signals: dict) -> tuple[str, str, float]:
    """Return (eco, name, slope) of the steepest published trend, the one the overview shows."""
    trends = {eco: s.slope_per_month for eco, s in signals.items() if s.direction != "stable"}
    if not trends:
        return "", "", 0.0
    eco = max(trends, key=lambda e: abs(trends[e]))
    name = str(forecasts.loc[forecasts["eco"] == eco, "opening_name"].iloc[0]).strip()
    if not name or name == eco:
        try:
            cat = pd.read_csv(CATALOG_CSV)
            cat_row = cat[cat["eco"] == eco]
            name = str(cat_row["name"].iloc[0]) if not cat_row.empty else ""
        except Exception:
            name = ""
    return eco, name, trends[eco]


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

    directions, signals = _forecast_directions(forecasts)

    data_recency = recency(pd.read_csv(PROCESSED_CSV))
    # An opening can end earlier, so each trend is dated by its own series.
    trend_ends = forecasts[~forecasts["is_forecast"]].groupby("eco")["month"].max().str[:7]
    generated_on = reference_date().isoformat()

    # ── Summary statistics ───────────────────────────────────────────────────
    top_pos = delta_df.loc[delta_df["delta"].idxmax()]
    top_neg = delta_df.loc[delta_df["delta"].idxmin()]
    steep_eco, steep_name, steep_slope = _steepest_trend(forecasts, signals)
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
            f" The steepest fitted win-rate trend belongs to "
            f"**{steep_name + ' ' if steep_name and steep_name != steep_eco else ''}({steep_eco})**, which was {steep_dir}. "
            f"A trend covers the observed months since the last detected break, or the last 12 months."
        )

    # ── Per-opening findings ─────────────────────────────────────────────────
    findings: list[str] = []
    for _, row in delta_df.sort_values("delta", ascending=False).iterrows():
        text = _template_finding(row, directions.get(row["eco"], "stable"), trend_ends.get(row["eco"], "an unknown month"))
        findings.append(f"### {row['eco']}: {row['opening_name']}\n\n{text}")

    lines = [
        "# OpenCast Findings",
        "",
        f"*Data as of {generated_on}*",
        "",
        f"*{coverage_text()}*",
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
        "generated_at": generated_on,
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
