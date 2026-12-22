"""The engine-human stage: evaluations are White's, and delta is human minus reference."""
import os

import chess
import pandas as pd
import pytest

from src import data_quality, engine_delta

# White has won a bishop for nothing. Black to move.
WHITE_AHEAD = "e2e4,e7e5,g1f3,f8a3,b1a3"
# Black has won a bishop for nothing. White to move.
BLACK_AHEAD = "e2e3,e7e5,f1a6,b7a6"


def _fen(moves):
    board = chess.Board()
    for move in moves.split(","):
        board.push_uci(move)
    return board.fen()


def _fake_stockfish(white_scores, version=16):
    """Stand-in with the real wrapper's rule: scores are the mover's unless turn_perspective is False."""

    class FakeStockfish:
        def __init__(self, path, depth, parameters, turn_perspective=True):
            self.turn_perspective = turn_perspective

        def set_fen_position(self, fen):
            self.fen = fen

        def get_evaluation(self):
            kind, value = white_scores[self.fen]
            black_to_move = not chess.Board(self.fen).turn
            return {"type": kind, "value": -value if self.turn_perspective and black_to_move else value}

        def get_stockfish_major_version(self):
            return version

    return FakeStockfish


@pytest.fixture
def run(tmp_path, monkeypatch):
    def _run(openings, results, white_scores=None, version=16):
        pd.DataFrame([
            {"eco": eco, "name": f"Opening {eco}", "moves": moves, "model_tier": 1}
            for eco, moves in openings.items()
        ]).to_csv(tmp_path / "catalog.csv", index=False)
        # February is partial: White wins every game there, which must not count.
        pd.DataFrame(
            [(eco, "2026-01", w, d, b, w / (w + d + b)) for eco, (w, d, b) in results.items()]
            + [(eco, "2026-02", 1000, 0, 0, 1.0) for eco in results],
            columns=["eco", "month", "white", "draws", "black", "white_win_rate"],
        ).to_csv(tmp_path / "ts.csv", index=False)
        pd.DataFrame({"month": ["2026-01", "2026-02"], "status": ["accepted", "suspected_partial"]}).to_csv(
            tmp_path / "month_quality.csv", index=False)
        monkeypatch.setattr(data_quality, "QUALITY_CSV", tmp_path / "month_quality.csv")
        monkeypatch.setattr(engine_delta, "CATALOG_CSV", str(tmp_path / "catalog.csv"))
        monkeypatch.setattr(engine_delta, "PROCESSED_CSV", str(tmp_path / "ts.csv"))
        monkeypatch.setattr(engine_delta, "OUTPUT_DIR", str(tmp_path))
        monkeypatch.setattr(engine_delta, "OUTPUT_CSV", str(tmp_path / "out.csv"))
        if white_scores is not None:
            by_fen = {_fen(openings[eco]): score for eco, score in white_scores.items()}
            monkeypatch.setattr(engine_delta, "Stockfish", _fake_stockfish(by_fen, version))
        engine_delta.run_engine_delta()
        return pd.read_csv(tmp_path / "out.csv").set_index("eco")

    return _run


def test_scores_are_whites_whoever_is_to_move(run):
    out = run(
        {"A00": "b2b4", "B00": "e2e4,b8c6"},
        {"A00": (50, 0, 50), "B00": (50, 0, 50)},
        {"A00": ("cp", -43), "B00": ("cp", 80)},
    )
    assert out["engine_cp"].to_dict() == {"A00": -43, "B00": 80}


def test_delta_is_human_expected_score_minus_reference(run):
    # 50 wins, 10 draws, 40 losses: expected score 0.55. At 100 cp the reference is 0.5910.
    out = run({"A00": "b2b4"}, {"A00": (50, 10, 40)}, {"A00": ("cp", 100)}).loc["A00"]
    assert out["human_expected_score"] == pytest.approx(0.55)
    assert out["engine_reference_score"] == pytest.approx(0.5910, abs=5e-5)
    assert out["delta"] == pytest.approx(-0.0410, abs=5e-5)


def test_forced_mate_keeps_its_side(run):
    out = run({"A00": "b2b4"}, {"A00": (1, 0, 1)}, {"A00": ("mate", -3)}).loc["A00"]
    assert out["engine_cp"] == -10000
    assert out["engine_reference_score"] == pytest.approx(0.0246, abs=5e-5)


def test_opening_without_human_data_has_no_row(run):
    out = run({"A00": "b2b4", "A01": "b2b3"}, {"A00": (1, 0, 1)}, {"A00": ("cp", 0), "A01": ("cp", 0)})
    assert list(out.index) == ["A00"]


def test_no_comparisons_at_all_stops_the_stage(run, tmp_path):
    with pytest.raises(RuntimeError, match="no openings"):
        run({"A00": "b2b4"}, {"B00": (1, 0, 1)}, {"A00": ("cp", 0)})
    assert not (tmp_path / "out.csv").exists()


def test_output_declares_its_version_and_engine(run):
    out = run({"A00": "b2b4"}, {"A00": (45, 10, 45)}, {"A00": ("cp", 0)})
    assert list(out.columns) == [
        "opening_name", "engine_cp", "engine_reference_score", "human_win_rate", "human_draw_rate",
        "human_loss_rate", "human_expected_score", "human_games", "delta", "interpretation",
        "engine", "schema_version",
    ]
    assert out.loc["A00", "engine"] == "Stockfish 16, depth 20, hash 256 MB, 1 thread"
    assert out.loc["A00", "schema_version"] == "2.1.0"


def test_another_engine_version_stops_the_stage(run, tmp_path):
    with pytest.raises(RuntimeError, match="Stockfish 16 is required, found 17"):
        run({"A00": "b2b4"}, {"A00": (1, 0, 1)}, {"A00": ("cp", 0)}, version=17)
    assert not (tmp_path / "out.csv").exists()


@pytest.mark.skipif(not os.path.exists(engine_delta.STOCKFISH_PATH), reason="no Stockfish binary")
def test_real_stockfish_reports_whites_side(run, monkeypatch):
    monkeypatch.setattr(engine_delta, "DEPTH", 8)
    out = run({"C40": WHITE_AHEAD, "C20": BLACK_AHEAD}, {"C40": (1, 0, 1), "C20": (1, 0, 1)})
    assert out.loc["C40", "engine_cp"] > 150
    assert out.loc["C20", "engine_cp"] < -150
