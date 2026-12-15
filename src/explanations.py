"""The analysis text of an opening, built by fixed rules from its published record.

The same record always gives the same text, and every number in it is a field of that
record. No network, clock or language model is involved. What may be said about the engine
reference is limited by ARCHITECTURE.md, "Engine-human comparison contract".
"""

import calendar


def _month(value: str) -> str:
    return f"{calendar.month_name[int(value[5:7])]} {value[:4]}"


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _results(r: dict) -> str:
    first, last = r["actuals"][0]["month"], r["actuals"][-1]
    if r.get("human_expected_score") is not None:
        return (f"White scored {_pct(r['human_expected_score'])} in {r['human_games']:,} games of 2000-rated Lichess blitz "
                f"between {_month(first)} and {_month(last['month'])}, counting a draw as half a point.")
    return f"White won {_pct(last['win_rate'])} of the 2000-rated Lichess blitz games in {_month(last['month'])}, the latest month used."


def _trend(r: dict) -> str:
    if not r.get("trend_since"):
        return "There are too few recent months to judge a trend."
    period = f"Between {_month(r['trend_since'])} and {_month(r['actuals'][-1]['month'])}"
    if r["trend_direction"] == "stable":
        return f"{period} the monthly win rate shows no clear trend."
    verb = "rose" if r["trend_direction"] == "rising" else "fell"
    return (f"{period} the monthly win rate {verb} by about {abs(r['trend_slope_per_month']) * 100:.2f} pp a month. "
            f"A straight line explains {r['trend_r_squared'] * 100:.0f}% of its variation.")


def _forecast(r: dict) -> str | None:
    point = r["forecast"][-1] if r["forecast"] else None
    if not point or None in (point["value"], point["lower"], point["upper"]):
        return None
    text = (f"The forecast win rate for {_month(point['month'])} is {_pct(point['value'])}, "
            f"with a 95% range from {_pct(point['lower'])} to {_pct(point['upper'])}")
    return f"{text} and {r['forecast_quality']} confidence." if r.get("forecast_quality") else f"{text}."


def _engine(r: dict) -> str | None:
    if r.get("delta") is None or r.get("engine_reference_score") is None:
        return None
    return (f"The engine reference score is {_pct(r['engine_reference_score'])}, and the {r['interpretation']} "
            f"({r['delta'] * 100:+.2f} pp). The reference is a rule of thumb, so the gap does not show how hard "
            "or how well played the opening is.")


def _left_out(r: dict) -> str | None:
    observed = r.get("latest_observed_month")
    if not observed or observed <= r["actuals"][-1]["month"][:7]:
        return None
    reason = (r.get("data_completeness") or "unverified").replace("_", " ")
    if reason == "accepted":
        return None
    return f"Newer games up to {_month(observed)} are stored but not used, because that month is {reason}."


def explain(record: dict) -> str:
    """Explain one record of openings_data.json."""
    if not record["actuals"]:
        months = record.get("months_available")
        if not months or record.get("mean_win_rate") is None:
            return "No usable game data is stored for this opening, so nothing can be said about its results."
        return (f"White's monthly win rate averaged {_pct(record['mean_win_rate'])} in 2000-rated Lichess blitz, "
                f"over {months} months up to {_month(record['last_month'])}. "
                "That is too little data for a trend, a forecast or an engine comparison.")
    parts = [_results(record), _trend(record), _forecast(record), _engine(record), _left_out(record)]
    return " ".join(part for part in parts if part)
