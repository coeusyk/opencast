"""The engine-human comparison: the only place its formulas are defined.

The full contract, with provenance and limitations, is in ARCHITECTURE.md
under "Engine-human comparison contract". All values are from White's side.
"""
import math

import pandas as pd

# Version of the published analytical fields; must equal info.version in
# opencast-spec.yaml. Version 1 carried no marker and computed `delta` from
# different quantities, so deltas from the two versions are not comparable.
SCHEMA_VERSION = "2.1.0"

# Lichess winning-chances curve (lichess-org/lila pull request 11148), fitted on
# rapid games rated 2300+. A heuristic reference here, not calibrated for the
# 2000-rated blitz games it is compared with.
LICHESS_CP_COEFFICIENT = 0.00368208
CP_LIMIT = 1000


def engine_reference_score(cp: float) -> float:
    """Map a White-perspective centipawn score to a 0-1 reference score."""
    cp = max(-CP_LIMIT, min(CP_LIMIT, cp))
    return 1.0 / (1.0 + math.exp(-LICHESS_CP_COEFFICIENT * cp))


def read_engine_delta(path) -> pd.DataFrame:
    """Read engine_delta.csv, refusing files whose `delta` has another meaning."""
    df = pd.read_csv(path)
    versions = set(df["schema_version"].astype(str)) if "schema_version" in df.columns else {"none"}
    if versions != {SCHEMA_VERSION}:
        raise ValueError(f"{path}: schema version {sorted(versions)}, expected {SCHEMA_VERSION}. "
                         "Rerun src.engine_delta.")
    return df


def human_score_summary(ts: pd.DataFrame) -> pd.DataFrame:
    """Pool White's observed results over all months, per ECO.

    Pooling games weights each month by its volume. ECOs without games are left out.
    """
    sums = ts.groupby("eco")[["white", "draws", "black"]].sum()
    games = sums.sum(axis=1)
    sums, games = sums[games > 0], games[games > 0]
    return pd.DataFrame({
        "human_win_rate": sums["white"] / games,
        "human_draw_rate": sums["draws"] / games,
        "human_loss_rate": sums["black"] / games,
        "human_expected_score": (sums["white"] + 0.5 * sums["draws"]) / games,
        "human_games": games,
    })
