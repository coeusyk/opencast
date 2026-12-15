"""The deployed site is built from committed files only, and must contain the move tables."""
import json
import re
from pathlib import Path

import pytest
import yaml

from src import move_stats
from src.dashboard import builder

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def build(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "OUTPUT_DIR", str(tmp_path / "site"))
    monkeypatch.setattr(builder, "ASSETS_DIR", str(tmp_path / "site" / "assets"))
    monkeypatch.setattr(builder, "MOVE_STATS_CSV", str(tmp_path / "move_stats.csv"))
    return tmp_path


def test_build_from_committed_data_contains_the_move_tables(build):
    moves = move_stats.run_move_stats(output_csv=build / "move_stats.csv")
    builder.run_visualizer()
    records = json.loads((build / "site" / "assets" / "openings_data.json").read_text(encoding="utf-8"))
    newest = moves[moves["month"] == moves.groupby("eco")["month"].transform("max")]
    expected = set(newest[(newest["games"] >= 100) & (newest["share_of_games"] >= 0.005)]["eco"])
    assert len(expected) > 200
    assert {eco for eco, r in records.items() if r["lines_driving_trend"]} == expected
    for page in ("index", "openings", "opening", "families", "engine"):
        assert (build / "site" / f"{page}.html").stat().st_size > 0


@pytest.mark.parametrize("content", [None, "eco,month,uci,san,games\n"], ids=["missing", "empty"])
def test_build_stops_without_the_move_table(build, content):
    if content:
        (build / "move_stats.csv").write_text(content, encoding="utf-8")
    with pytest.raises(RuntimeError, match="python -m src.move_stats"):
        builder.run_visualizer()


def test_deploy_workflow_makes_the_move_table_before_the_build():
    steps = yaml.safe_load((ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8"))["jobs"]["deploy"]["steps"]
    commands = "\n".join(s.get("run", "") for s in steps)
    assert re.search(r"python -m src\.move_stats.*run_visualizer\(\)", commands, re.S)
