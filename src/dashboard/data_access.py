import json
import os

import pandas as pd

from ..expected_score import SCHEMA_VERSION
from ..month_window import filter_dataframe_to_tracked_window, latest_month_str
from ..move_stats import MIN_LINE_GAMES

_SRC_ROOT = os.path.dirname(os.path.dirname(__file__))
_REPO_ROOT = os.path.dirname(_SRC_ROOT)
FORECASTS_CSV = os.path.join(_REPO_ROOT, "data", "output", "forecasts.csv")
PROCESSED_CSV = os.path.join(_REPO_ROOT, "data", "processed", "openings_ts.csv")
ENGINE_CSV = os.path.join(_REPO_ROOT, "data", "output", "engine_delta.csv")
CATALOG_CSV = os.path.join(_REPO_ROOT, "data", "openings_catalog.csv")
FINDINGS_JSON = os.path.join(_REPO_ROOT, "findings", "findings.json")
NARRATIVES_JSON = os.path.join(_REPO_ROOT, "findings", "narratives.json")
LONG_TAIL_CSV = os.path.join(_REPO_ROOT, "data", "output", "long_tail_stats.csv")
MOVE_STATS_CSV = os.path.join(_REPO_ROOT, "data", "output", "move_stats.csv")
OPENING_LINES_JSON = os.path.join(_REPO_ROOT, "data", "opening_lines.json")
ICON_SOURCE_PNG = os.path.join(_SRC_ROOT, "assets", "opencast_icon.png")
CONFIG_JSON = os.path.join(_REPO_ROOT, "config.json")
OUTPUT_DIR = os.path.join(_REPO_ROOT, "data", "output", "dashboard")
ASSETS_DIR = os.path.join(OUTPUT_DIR, "assets")

FORECAST_COLUMNS = [
    "eco",
    "opening_name",
    "month",
    "actual",
    "forecast",
    "lower_ci",
    "upper_ci",
    "is_forecast",
    "structural_break",
    "model_tier",
]


# Engine-human fields copied from engine_delta.csv into each opening record.
ENGINE_FIELDS = {
    "engine_cp": int,
    "engine_reference_score": float,
    "human_win_rate": float,
    "human_draw_rate": float,
    "human_loss_rate": float,
    "human_expected_score": float,
    "human_games": int,
    "delta": float,
    "interpretation": str,
}


def _safe_read_forecasts() -> pd.DataFrame:
    try:
        df = pd.read_csv(FORECASTS_CSV)
    except Exception:
        return pd.DataFrame(columns=FORECAST_COLUMNS)

    for col in FORECAST_COLUMNS:
        if col not in df.columns:
            df[col] = None
    return filter_dataframe_to_tracked_window(df, "month")


def _load_findings_json() -> dict | None:
    """Load findings, ignoring files whose text describes another version of delta."""
    try:
        with open(FINDINGS_JSON, encoding="utf-8") as f:
            data = json.load(f)
        return data if data.get("schema_version") == SCHEMA_VERSION else None
    except Exception:
        return None


def _load_narratives_json() -> dict:
    try:
        with open(NARRATIVES_JSON, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "per_opening" not in data:
            return {"per_opening": {}}
        return data
    except Exception:
        return {"per_opening": {}}


def _load_runtime_config() -> dict:
    try:
        with open(CONFIG_JSON, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _config_int(key: str, default: int) -> int:
    raw = _load_runtime_config().get(key, default)
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return default


def _config_float(key: str, default: float) -> float:
    raw = _load_runtime_config().get(key, default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _top_lines_for_opening(move_stats_df: pd.DataFrame | None, eco: str, limit: int = 3) -> list[dict]:
    if move_stats_df is None or move_stats_df.empty or "eco" not in move_stats_df.columns:
        return []

    sub = move_stats_df[move_stats_df["eco"].astype(str) == str(eco)].copy()
    if sub.empty or "month" not in sub.columns:
        return []

    latest_month = latest_month_str(sub["month"].unique())
    if not latest_month:
        return []
    latest = sub[sub["month"].astype(str).str[:7] == latest_month].copy()
    if latest.empty:
        return []

    for col in ("games", "white_win_rate", "share_of_games", "delta_share_12m", "delta_wr_12m", "delta_wr_12m_se"):
        if col not in latest.columns:
            latest[col] = None

    latest["games"] = pd.to_numeric(latest["games"], errors="coerce").fillna(0)
    latest["white_win_rate"] = pd.to_numeric(latest["white_win_rate"], errors="coerce")
    latest["share_of_games"] = pd.to_numeric(latest["share_of_games"], errors="coerce").fillna(0.0)
    latest["delta_share_12m"] = pd.to_numeric(latest["delta_share_12m"], errors="coerce")
    latest["delta_wr_12m"] = pd.to_numeric(latest["delta_wr_12m"], errors="coerce")
    latest["delta_wr_12m_se"] = pd.to_numeric(latest["delta_wr_12m_se"], errors="coerce")

    cfg = _load_runtime_config()
    min_share = float(cfg.get("move_line_min_share", 0.005))

    latest = latest[(latest["games"] >= MIN_LINE_GAMES) & (latest["share_of_games"] >= min_share)].copy()
    if latest.empty:
        return []

    # Only the part of a win-rate change beyond its 95% sampling error counts,
    # otherwise the rarest moves win by chance.
    beyond_noise = (latest["delta_wr_12m"].abs() - 1.96 * latest["delta_wr_12m_se"]).clip(lower=0)
    latest["trend_score"] = (
        latest["share_of_games"] * 0.65
        + latest["delta_share_12m"].abs().fillna(0.0) * 8.0
        + beyond_noise.fillna(0.0) * 20.0
    )

    top = latest.sort_values(["trend_score", "games"], ascending=[False, False]).head(limit)

    rows: list[dict] = []
    for _, r in top.iterrows():
        rows.append(
            {
                "month": latest_month,
                "uci": str(r.get("uci", "")),
                "san": str(r.get("san", "")),
                "games": int(r.get("games", 0)) if pd.notna(r.get("games")) else 0,
                "white_win_rate": float(r["white_win_rate"]) if pd.notna(r.get("white_win_rate")) else None,
                "share_of_games": float(r.get("share_of_games", 0.0)),
                "delta_share_12m": float(r["delta_share_12m"]) if pd.notna(r.get("delta_share_12m")) else None,
                "delta_wr_12m": float(r["delta_wr_12m"]) if pd.notna(r.get("delta_wr_12m")) else None,
            }
        )

    return rows


def _serialize_openings_data(
    forecasts: pd.DataFrame,
    engine_df: pd.DataFrame,
    catalog: pd.DataFrame,
    narratives: dict | None = None,
    long_tail_df: pd.DataFrame | None = None,
    move_stats_df: pd.DataFrame | None = None,
    trend_signals: dict | None = None,
    recency: dict[str, dict] | None = None,
) -> dict[str, dict]:
    fallback_narrative = "No analysis available yet."
    # Narratives quote deltas, so text written for another schema version is withheld.
    per_opening = {}
    if narratives and narratives.get("schema_version") == SCHEMA_VERSION:
        per_opening = narratives.get("per_opening", {})

    ecos = catalog["eco"].astype(str).tolist() if (not catalog.empty and "eco" in catalog.columns) else []
    if not ecos and not forecasts.empty and "eco" in forecasts.columns:
        ecos = sorted(forecasts["eco"].dropna().astype(str).unique().tolist())

    serialized: dict[str, dict] = {}

    for eco in ecos:
        fc_eco = forecasts[forecasts["eco"] == eco].copy()
        if not fc_eco.empty:
            fc_eco = fc_eco.sort_values("month")

        cat_row = catalog[catalog["eco"] == eco] if not catalog.empty else pd.DataFrame()
        name = (
            str(cat_row["name"].iloc[0])
            if (not cat_row.empty and "name" in cat_row.columns)
            else (str(fc_eco["opening_name"].iloc[0]) if not fc_eco.empty else eco)
        )

        model_tier = None
        if not cat_row.empty and "model_tier" in cat_row.columns:
            try:
                model_tier = int(cat_row["model_tier"].iloc[0])
            except Exception:
                model_tier = None

        actuals_rows = fc_eco[fc_eco["is_forecast"] == False] if not fc_eco.empty else pd.DataFrame()
        forecast_rows = fc_eco[fc_eco["is_forecast"] == True] if not fc_eco.empty else pd.DataFrame()

        actuals = []
        for _, row in actuals_rows.iterrows():
            if pd.notna(row.get("actual")):
                actuals.append({"month": str(row["month"]), "win_rate": float(row["actual"])})

        forecast = []
        for _, row in forecast_rows.iterrows():
            forecast.append(
                {
                    "month": str(row["month"]),
                    "value": float(row["forecast"]) if pd.notna(row.get("forecast")) else None,
                    "lower": float(row["lower_ci"]) if pd.notna(row.get("lower_ci")) else None,
                    "upper": float(row["upper_ci"]) if pd.notna(row.get("upper_ci")) else None,
                }
            )

        forecast_quality = None
        model_name = None
        if not forecast_rows.empty and "forecast_quality" in forecast_rows.columns:
            qual = forecast_rows["forecast_quality"].dropna().astype(str)
            if not qual.empty:
                forecast_quality = str(qual.iloc[0]).lower()
        if not forecast_rows.empty and "model_name" in forecast_rows.columns:
            names = forecast_rows["model_name"].dropna().astype(str)
            if not names.empty:
                model_name = str(names.iloc[0])

        structural_breaks = []
        if not fc_eco.empty and "structural_break" in fc_eco.columns:
            structural_breaks = sorted(
                fc_eco[fc_eco["structural_break"] == True]["month"].astype(str).dropna().unique().tolist()
            )

        ed_row = engine_df[engine_df["eco"] == eco] if not engine_df.empty else pd.DataFrame()
        engine_fields = {
            field: None if ed_row.empty or pd.isna(ed_row[field].iloc[0]) else cast(ed_row[field].iloc[0])
            for field, cast in ENGINE_FIELDS.items()
        }

        narrative = per_opening.get(eco, fallback_narrative)

        lt_stats: dict = {}
        if model_tier == 3 and long_tail_df is not None and not long_tail_df.empty:
            lt_row = long_tail_df[long_tail_df["eco"] == eco]
            if not lt_row.empty:
                r = lt_row.iloc[0]
                lt_stats = {
                    "last_month": str(r.get("last_month", "")),
                    "last_win_rate": float(r["last_win_rate"]) if pd.notna(r.get("last_win_rate")) else None,
                    "mean_win_rate": float(r["mean_win_rate"]) if pd.notna(r.get("mean_win_rate")) else None,
                    "std_win_rate": float(r["std_win_rate"]) if pd.notna(r.get("std_win_rate")) else None,
                    "ma3": float(r["ma3"]) if pd.notna(r.get("ma3")) else None,
                    "trend_direction": str(r.get("trend_direction", "flat")),
                    "months_available": int(r["months_available"]) if pd.notna(r.get("months_available")) else None,
                }

        data_status = "ok"
        if not cat_row.empty and "data_status" in cat_row.columns:
            data_status = str(cat_row["data_status"].iloc[0])

        seen = (recency or {}).get(eco, {})
        sig = (trend_signals or {}).get(eco)
        latest_tracked_month = latest_month_str(row["month"] for row in actuals)
        lines_driving_trend = _top_lines_for_opening(move_stats_df, eco)
        if model_tier == 3:
            forecast_quality = None
            model_name = None
        serialized[eco] = {
            "schema_version": SCHEMA_VERSION,
            "name": name,
            "eco_group": eco[0] if eco else None,
            "model_tier": model_tier,
            "data_status": data_status,
            "actuals": actuals,
            "latest_tracked_month": latest_tracked_month,
            "latest_observed_month": seen.get("latest_observed_month"),
            "data_completeness": seen.get("data_completeness"),
            "forecast": forecast,
            "structural_breaks": structural_breaks,
            **engine_fields,
            # Cached 1.x pages hide their engine box only when this field is null.
            "p_engine": None,
            "narrative": str(narrative) if narrative is not None else fallback_narrative,
            "trend_direction": sig.direction if sig else "stable",
            "trend_slope_per_month": sig.slope_per_month if sig else 0.0,
            "trend_r_squared": sig.r_squared if sig else 0.0,
            "trend_confidence": sig.confidence if sig else "low",
            "trend_streak_months": sig.sustained_months if sig else 0,
            "forecast_quality": forecast_quality,
            "model_name": model_name,
            "lines_driving_trend": lines_driving_trend,
            **lt_stats,
        }

    return serialized