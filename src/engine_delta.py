import logging
import os
import shutil
import time

import chess
import pandas as pd
from stockfish import Stockfish

from .data_quality import accepted_only
from .expected_score import SCHEMA_VERSION, engine_reference_score, human_score_summary

_HERE = os.path.dirname(__file__)
PROCESSED_CSV = os.path.join(_HERE, "..", "data", "processed", "openings_ts.csv")
CATALOG_CSV   = os.path.join(_HERE, "..", "data", "openings_catalog.csv")
OUTPUT_CSV    = os.path.join(_HERE, "..", "data", "output", "engine_delta.csv")
OUTPUT_DIR    = os.path.join(_HERE, "..", "data", "output")

# The pinned Ubuntu package first, then any other installation.
_PACKAGED = "/usr/games/stockfish"
STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH") or (
    _PACKAGED if os.path.exists(_PACKAGED) else shutil.which("stockfish") or _PACKAGED
)
# Results are only comparable with the same version and settings. One thread makes them repeatable.
STOCKFISH_VERSION = 16
DEPTH = 20
HASH_MB = 256
THREADS = 1
ENGINE_TOTAL_WARN_S = 300.0  # warn if total evaluation exceeds 5 min

log = logging.getLogger(__name__)

REQUIRED_CATALOG_COLUMNS = {"eco", "name", "moves", "model_tier"}
REQUIRED_TS_COLUMNS = {"eco", "white", "draws", "black"}


def _require_columns(df: pd.DataFrame, required: set[str], source: str) -> None:
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"{source} missing required columns: {sorted(missing)}")


def _get_fen_from_uci_moves(uci_moves: str) -> str:
    """Replay UCI moves and return the resulting FEN.

    Accept any non-empty move sequence from the catalog so short opening definitions
    (for example one or two plies) are still evaluated instead of being dropped.
    """
    board = chess.Board()
    move_list = [uci.strip() for uci in uci_moves.split(",") if uci.strip()]
    if not move_list:
        raise ValueError(f"Move sequence is empty: {uci_moves!r}")
    for uci in move_list:
        board.push_uci(uci)
    return board.fen()


def _interpret(delta: float) -> str:
    """Describe the gap only. It does not show difficulty or misplay."""
    if delta > 0.04:
        return "human score is above the engine reference"
    elif delta < -0.04:
        return "human score is below the engine reference"
    else:
        return "human score is close to the engine reference"


def run_engine_delta() -> pd.DataFrame:
    # Load Tier-1 openings directly from the catalogue (single source of truth)
    catalog = pd.read_csv(CATALOG_CSV)
    _require_columns(catalog, REQUIRED_CATALOG_COLUMNS, CATALOG_CSV)
    tier1 = catalog[catalog["model_tier"] == 1][["eco", "name", "moves"]].copy()
    tier1 = tier1.dropna(subset=["moves"])
    openings = tier1.to_dict("records")
    log.info("Engine delta: evaluating %d Tier-1 ECOs", len(openings))

    ts = pd.read_csv(PROCESSED_CSV)
    _require_columns(ts, REQUIRED_TS_COLUMNS, PROCESSED_CSV)
    human_scores = human_score_summary(accepted_only(ts))

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    rows = []

    sf = Stockfish(
        path=STOCKFISH_PATH,
        depth=DEPTH,
        parameters={"Hash": HASH_MB, "Threads": THREADS},
        # The wrapper defaults to the side to move, which flips the sign for
        # every opening that ends on Black's turn.
        turn_perspective=False,
    )
    version = sf.get_stockfish_major_version()
    if version != STOCKFISH_VERSION:
        raise RuntimeError(
            f"Stockfish {STOCKFISH_VERSION} is required, found {version}. Another version changes every "
            "evaluation. Set STOCKFISH_PATH to the right binary, or change STOCKFISH_VERSION on purpose."
        )
    engine = f"Stockfish {version}, depth {DEPTH}, hash {HASH_MB} MB, {THREADS} thread"
    t_start = time.perf_counter()
    try:
        for opening in openings:
            eco   = opening["eco"]
            name  = opening["name"]
            moves = opening["moves"]

            try:
                fen = _get_fen_from_uci_moves(moves)
                sf.set_fen_position(fen)
                evaluation = sf.get_evaluation()

                if evaluation["type"] == "cp":
                    cp = int(evaluation["value"])
                else:  # mate
                    mate_in = int(evaluation["value"])
                    cp = 10000 if mate_in > 0 else -10000

                if eco not in human_scores.index:
                    log.warning("Skipping %s (%s): no human games", eco, name)
                    continue
                human = human_scores.loc[eco]
                reference = engine_reference_score(cp)
                delta = human["human_expected_score"] - reference

                print(f"{eco:4s} {name:30s}  cp={cp:+5d}  reference={reference:.4f}  "
                      f"human={human['human_expected_score']:.4f}  delta={delta:+.4f}")

                rows.append({
                    "eco": eco,
                    "opening_name": name,
                    "engine_cp": cp,
                    "engine_reference_score": round(reference, 6),
                    "human_win_rate": round(human["human_win_rate"], 6),
                    "human_draw_rate": round(human["human_draw_rate"], 6),
                    "human_loss_rate": round(human["human_loss_rate"], 6),
                    "human_expected_score": round(human["human_expected_score"], 6),
                    "human_games": int(human["human_games"]),
                    "delta": round(delta, 6),
                    "interpretation": _interpret(delta),
                    "engine": engine,
                    "schema_version": SCHEMA_VERSION,
                })
            except Exception as exc:
                log.warning("Skipping %s (%s): %s", eco, name, exc)
                continue
    finally:
        del sf

    total_elapsed = time.perf_counter() - t_start
    log.info("Engine delta: completed in %.1fs", total_elapsed)
    if total_elapsed > ENGINE_TOTAL_WARN_S:
        log.warning(
            "WARNING: engine_delta total time %.1fs exceeded 5 min budget",
            total_elapsed,
        )

    if not rows:
        raise RuntimeError("Engine delta: no openings could be compared; nothing written")
    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_CSV, index=False)
    print(f"\nEngine delta written \u2192 {OUTPUT_CSV}  ({len(df)} rows)")
    return df


if __name__ == "__main__":
    run_engine_delta()
