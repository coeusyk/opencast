"""Refresh policy of main.py and the rules of the publication workflow. No network, no real fetcher."""

import json
import re
import sys
import types
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import main as pipeline
from src import month_window
from src.month_window import REFRESH_MONTHS, refresh_range

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


# ---------- refresh_range ----------


def test_refresh_range_is_the_last_three_closed_months():
    assert REFRESH_MONTHS == 3
    assert refresh_range(date(2026, 7, 15)) == ("2026-04", "2026-06")
    assert refresh_range(date(2026, 7, 1)) == ("2026-04", "2026-06")
    assert refresh_range(date(2026, 12, 31)) == ("2026-09", "2026-11")


@pytest.mark.parametrize(
    "today, expected",
    [
        (date(2027, 1, 10), ("2026-10", "2026-12")),
        (date(2027, 2, 10), ("2026-11", "2027-01")),
        (date(2027, 3, 10), ("2026-12", "2027-02")),
        (date(2027, 4, 1), ("2027-01", "2027-03")),
    ],
)
def test_refresh_range_across_a_year_boundary(today, expected):
    assert refresh_range(today) == expected


def test_refresh_range_never_starts_before_the_fetch_start(monkeypatch):
    monkeypatch.setattr(month_window, "load_config", lambda: {"fetch_start": "2026-05", "max_tracked_months": 48})
    assert refresh_range(date(2026, 7, 15)) == ("2026-05", "2026-06")


# ---------- main.py: what counts as stored, what is fetched ----------


CATALOG = "eco,is_tracked_core,is_long_tail\nA00,true,false\nB01,false,true\nC00,false,false\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data" / "raw").mkdir(parents=True)
    (tmp_path / "data" / "openings_catalog.csv").write_text(CATALOG, encoding="utf-8")
    fetcher = tmp_path / "fetcher" / "target" / "debug"
    fetcher.mkdir(parents=True)
    (fetcher / "fetcher").write_text("", encoding="utf-8")
    monkeypatch.setattr(pipeline, "FETCH_START", "2026-01")
    monkeypatch.setattr(pipeline, "latest_complete_month", lambda: "2026-06")
    monkeypatch.setattr(pipeline, "refresh_range", lambda: ("2026-04", "2026-06"))
    monkeypatch.setattr(pipeline, "_today_utc", lambda: date(2026, 7, 15))
    for key in pipeline.STAGES:
        monkeypatch.setitem(pipeline.STAGES, key, False)
    monkeypatch.delenv("AUTO_FETCH_MISSING_DATA", raising=False)
    monkeypatch.setenv("LICHESS_TOKEN", "secret-token-value")
    return tmp_path


def put_raw(root, eco, months, skipped=None):
    p = root / "data" / "raw" / eco[0] / f"{eco}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"eco": eco, "months": {m: {"white": 1, "draws": 0, "black": 0} for m in months}}
    if skipped is not None:
        doc["_meta"] = {"skipped_months": skipped}
    p.write_text(json.dumps(doc), encoding="utf-8")


def fake_run(monkeypatch, returncode=0):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0 if cmd[0] == "cargo" else returncode)

    monkeypatch.setattr(pipeline.subprocess, "run", run)
    return calls


def test_a_skip_note_does_not_count_as_stored(repo):
    # A00 has two stored months, one zero-game note; B01 has everything.
    put_raw(repo, "A00", ["2026-01", "2026-03"], skipped={"2026-05": "zero_games", "2026-06": {"reason": "zero_games"}})
    put_raw(repo, "B01", ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"])
    assert pipeline.get_missing_months() == ["2026-02", "2026-04", "2026-05", "2026-06"]


def test_a_stored_month_counts_as_stored(repo):
    for eco in ("A00", "B01"):
        put_raw(repo, eco, ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"])
    assert pipeline.get_missing_months() == []


def test_the_fetcher_gets_the_refresh_range_and_todays_date(repo, monkeypatch, capsys):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    calls = fake_run(monkeypatch)
    pipeline.main()
    # An old binary exists in the fixture, yet the fetcher is always built first so that it knows the flags.
    assert len(calls) == 2
    assert calls[0][0] == ["cargo", "build"] and calls[0][1]["cwd"] == "fetcher"
    cmd, kwargs = calls[1]
    assert cmd[1:] == ["--from", "2026-04", "--to", "2026-06", "--refresh-before", "2026-07-15"]
    assert cmd[0].endswith("target/debug/fetcher")
    assert kwargs["cwd"] == "fetcher"
    assert "secret-token-value" not in capsys.readouterr().out


def test_older_missing_months_are_printed_with_the_repair_command_and_not_fetched(repo, monkeypatch, capsys):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    calls = fake_run(monkeypatch)
    pipeline.main()
    out = capsys.readouterr().out
    fetches = [c for c, _ in calls if c[0] != "cargo"]
    assert len(fetches) == 1 and "2026-01" not in fetches[0]
    assert "2026-01" in out and "2026-03" in out
    assert "cd fetcher" in out
    assert "--from 2026-01 --to 2026-03 --refresh-before 2026-07-15" in out
    assert "2 requests per month" in out  # two tracked openings in the test catalog
    assert "secret-token-value" not in out


def test_nothing_is_fetched_without_the_switch_in_a_non_interactive_run(repo, monkeypatch):
    calls = fake_run(monkeypatch)
    pipeline.main()
    assert calls == []


@pytest.mark.parametrize("answer, fetches", [("", 0), ("n", 0), ("yes", 1), ("y", 1), ("Y", 1)])
def test_the_prompt_defaults_to_no_and_names_the_request_count(repo, monkeypatch, answer, fetches):
    monkeypatch.setattr(pipeline.sys.stdin, "isatty", lambda: True, raising=False)
    prompts = []
    monkeypatch.setattr("builtins.input", lambda p="": prompts.append(p) or answer)
    calls = fake_run(monkeypatch)
    pipeline.main()
    assert "[y/N]" in prompts[0]
    assert "about 6 requests" in prompts[0]  # two tracked openings times three months
    assert len([c for c, _ in calls if c[0] != "cargo"]) == fetches


@pytest.mark.parametrize("code", [1, 2, 3])
def test_a_nonzero_fetcher_exit_code_stops_before_the_later_stages(repo, monkeypatch, capsys, code):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    monkeypatch.setitem(pipeline.STAGES, "ingest", True)
    ran = []
    monkeypatch.setitem(sys.modules, "src.ingest", types.SimpleNamespace(ingest=lambda: ran.append("ingest")))
    fake_run(monkeypatch, returncode=code)
    with pytest.raises(SystemExit) as exc:
        pipeline.main()
    assert exc.value.code == code
    assert ran == []
    out = capsys.readouterr().out
    assert f"exit code {code}" in out
    assert "secret-token-value" not in out


def test_a_clean_fetch_goes_on_to_the_later_stages(repo, monkeypatch):
    monkeypatch.setenv("AUTO_FETCH_MISSING_DATA", "true")
    monkeypatch.setitem(pipeline.STAGES, "ingest", True)
    ran = []
    monkeypatch.setitem(sys.modules, "src.ingest", types.SimpleNamespace(ingest=lambda: ran.append("ingest")))
    fake_run(monkeypatch, returncode=0)
    pipeline.main()
    assert ran == ["ingest"]


# ---------- workflows ----------


def load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def triggers(wf):
    return wf.get("on", wf.get(True))  # YAML 1.1 reads a bare `on` as True


def run_blocks(wf):
    for job in wf["jobs"].values():
        for step in job["steps"]:
            if "run" in step:
                yield step["run"]


def all_workflow_texts():
    return {p.name: p.read_text(encoding="utf-8") for p in WORKFLOWS.glob("*.yml")}


def test_report_workflow_is_gone_and_nothing_refers_to_it():
    assert not (WORKFLOWS / "report.yml").exists()
    for name, text in all_workflow_texts().items():
        assert "report.yml" not in text, name


def test_update_runs_only_on_manual_dispatch():
    wf = load("update.yml")
    assert set(triggers(wf)) == {"workflow_dispatch"}
    inputs = triggers(wf)["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"from", "to", "refresh_before", "max_requests"}
    assert inputs["max_requests"]["default"] == "900"
    for key in ("from", "to", "refresh_before"):
        assert inputs[key].get("default", "") == ""
        assert inputs[key].get("required", False) is False


def test_no_workflow_has_a_schedule():
    for name in all_workflow_texts():
        assert "schedule" not in (triggers(load(name)) or {}), name


def test_update_runner_engine_and_limits():
    wf = load("update.yml")
    job = next(iter(wf["jobs"].values()))
    assert len(wf["jobs"]) == 1
    assert job["runs-on"] == "ubuntu-24.04"
    assert job["timeout-minutes"] == 180
    assert wf["permissions"] == {"contents": "write"}
    assert wf["concurrency"]["cancel-in-progress"] is False
    text = (WORKFLOWS / "update.yml").read_text(encoding="utf-8")
    assert "stockfish=16-1build1" in text
    assert "ubuntu-latest" not in text
    env = {**wf.get("env", {}), **job.get("env", {})}
    assert env["STOCKFISH_PATH"] == "/usr/games/stockfish"
    assert '3.12' in text


def test_no_cherry_pick_no_workflow_trigger_no_push_to_main_or_develop():
    for name, text in all_workflow_texts().items():
        assert "cherry-pick" not in text, name
        assert "gh workflow run" not in text, name
        for line in text.splitlines():
            if "git push" in line:
                assert not re.search(r"\b(main|develop)\b", line), (name, line)
            assert not re.search(r"HEAD:(refs/heads/)?(main|develop)\b", line), (name, line)


def test_the_update_job_pushes_only_a_new_data_branch():
    text = (WORKFLOWS / "update.yml").read_text(encoding="utf-8")
    assert "data/update-" in text
    pushes = [l.strip() for l in text.splitlines() if "git push" in l]
    assert pushes and all('"$BRANCH"' in l for l in pushes), pushes
    # A re-run of the same run id must not collide with the branch of the first attempt.
    assert re.search(r'BRANCH="data/update-\$\(date -u \+%F\)-\$\{GITHUB_RUN_ID\}-\$\{GITHUB_RUN_ATTEMPT\}"', text)
    assert "pull-requests" not in text and "gh pr" not in text


def test_inputs_never_reach_a_shell_script_directly():
    for name in all_workflow_texts():
        for block in run_blocks(load(name)):
            assert "${{ inputs" not in block and "${{inputs" not in block, name
            assert "github.event.inputs" not in block, name


def test_the_lichess_token_is_in_one_step_only_and_no_llm_keys():
    wf = load("update.yml")
    text = (WORKFLOWS / "update.yml").read_text(encoding="utf-8")
    with_token = [s for j in wf["jobs"].values() for s in j["steps"] if "LICHESS_TOKEN" in str(s.get("env", {}))]
    assert len(with_token) == 1
    assert text.count("secrets.LICHESS_TOKEN") == 1
    assert "GROQ" not in text.upper() and "GEMINI" not in text.upper()
    assert "LICHESS_TOKEN" not in str(wf.get("env", {}))
    assert "echo $LICHESS_TOKEN" not in text and 'echo "$LICHESS_TOKEN"' not in text


def test_raw_data_is_pushed_even_when_the_fetch_or_the_pipeline_fails():
    wf = load("update.yml")
    steps = next(iter(wf["jobs"].values()))["steps"]
    by_name = {s["name"]: s for s in steps}
    push = next(s for s in steps if "data/update-" in s.get("run", ""))
    assert "always()" in push["if"]
    pipeline_step = next(s for s in steps if "main.py" in s.get("run", ""))
    assert "if" not in pipeline_step or "always()" not in pipeline_step["if"]
    order = [s["name"] for s in steps]
    assert order.index(pipeline_step["name"]) < order.index(push["name"])
    assert any("fetch" in n.lower() for n in by_name)
    assert "AUTO_FETCH_MISSING_DATA=false" in pipeline_step["run"]


def test_the_month_range_comes_from_the_python_helper():
    text = (WORKFLOWS / "update.yml").read_text(encoding="utf-8")
    assert "refresh_range" in text
