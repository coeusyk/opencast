"""Refresh policy of main.py and the rules of the publication workflow. No network, no real fetcher."""

import json
import os
import re
import subprocess
import sys
import types
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import main as pipeline
from src import data_quality, month_window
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
    monkeypatch.setattr(data_quality, "QUALITY_CSV", tmp_path / "month_quality.csv")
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


def test_a_stored_month_that_is_not_accepted_is_named_for_repair(repo, capsys):
    # One early copy keeps February out although no data is missing. May is in the normal range anyway.
    for eco in ("A00", "B01"):
        put_raw(repo, eco, ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"])
    (repo / "month_quality.csv").write_text(
        "month,status\n2026-01,accepted\n2026-02,unverified\n2026-03,accepted\n2026-05,suspected_partial\n", encoding="utf-8")
    pipeline.main()
    assert "--from 2026-02 --to 2026-02 --refresh-before 2026-07-15" in capsys.readouterr().out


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


@pytest.fixture
def run_step(tmp_path):
    """Run the shell of one update.yml step as GitHub does, in a small repository with its own remote."""
    work = tmp_path / "work"

    def git(*args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args], cwd=work, check=True,
                              capture_output=True, text=True).stdout

    (work / "data" / "raw" / "A").mkdir(parents=True)
    (work / "findings").mkdir()
    (work / "src").symlink_to(ROOT / "src")
    (work / "config.json").symlink_to(ROOT / "config.json")
    (work / "data" / "raw" / "A" / "A00.json").write_text("old", encoding="utf-8")
    (work / "findings" / "findings.md").write_text("old", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "remote")], check=True)
    git("init", "-q", "-b", "develop")
    git("add", "data", "findings")
    git("commit", "-q", "-m", "start")
    git("remote", "add", "origin", str(tmp_path / "remote"))
    git("push", "-q", "origin", "develop")

    def _run(name, **env):
        step = next(s for s in next(iter(load("update.yml")["jobs"].values()))["steps"] if s["name"] == name)
        flags = ["--noprofile", "--norc", "-eo", "pipefail"] if step.get("shell") == "bash" else ["-e"]
        files = {k: tmp_path / k for k in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
        path = f"{Path(sys.executable).parent}:{os.environ['PATH']}"
        result = subprocess.run(
            ["bash", *flags, "-c", step["run"]], cwd=work / step.get("working-directory", "."), capture_output=True, text=True,
            env={"PATH": path, "HOME": str(tmp_path), "RUNNER_TEMP": str(tmp_path), "GITHUB_RUN_ID": "7",
                 "GITHUB_RUN_ATTEMPT": "1", **{k: str(v) for k, v in files.items()}, **env})
        return result, {k: v.read_text(encoding="utf-8") if v.exists() else "" for k, v in files.items()}

    _run.work, _run.git = work, git
    return _run


@pytest.mark.parametrize("outcome, pushed", [
    ("success", {"data/raw/A/A00.json", "findings/findings.md"}),
    ("failure", {"data/raw/A/A00.json"}),
    ("skipped", {"data/raw/A/A00.json"}),
])
def test_the_commit_step_pushes_raw_data_always_and_outputs_only_after_a_good_pipeline(run_step, outcome, pushed):
    (run_step.work / "data" / "raw" / "A" / "A00.json").write_text("new", encoding="utf-8")
    (run_step.work / "data" / "raw" / "A" / "A01.json.tmp").write_text("half", encoding="utf-8")
    if outcome == "success":
        (run_step.work / "findings" / "findings.md").write_text("new", encoding="utf-8")
    else:
        (run_step.work / "findings" / "findings.md").unlink()  # cleared, not rebuilt
    develop = run_step.git("rev-parse", "develop")
    result, files = run_step("Commit to a new data branch", PIPELINE_OUTCOME=outcome)
    assert result.returncode == 0, result.stderr
    branch = re.search(r"^branch=(data/update-\d{4}-\d\d-\d\d-7-1)$", files["GITHUB_OUTPUT"], re.M).group(1)
    remote = run_step.git("ls-remote", "--heads", "origin")
    assert sorted(line.split("refs/heads/")[1] for line in remote.splitlines()) == sorted([branch, "develop"])
    assert run_step.git("rev-parse", "origin/develop") == develop
    assert set(run_step.git("diff", "--name-only", "develop", f"origin/{branch}").split()) == pushed


def test_the_commit_step_pushes_nothing_when_nothing_changed(run_step):
    result, files = run_step("Commit to a new data branch", PIPELINE_OUTCOME="skipped")
    assert result.returncode == 0, result.stderr
    assert "pushed=false" in files["GITHUB_OUTPUT"]


@pytest.mark.parametrize("code", [0, 1, 3])
def test_the_fetch_step_passes_on_the_exit_code(run_step, code):
    binary = run_step.work / "fetcher" / "target" / "release" / "fetcher"
    binary.parent.mkdir(parents=True)
    binary.write_text(f'#!/bin/sh\necho "args $*"\nexit {code}\n', encoding="utf-8")
    binary.chmod(0o755)
    result, files = run_step("Fetch months", FROM="2026-04", TO="2026-11", REFRESH_BEFORE="2026-12-15", MAX_REQUESTS="900")
    assert result.returncode == code
    assert f"exit_code={code}" in files["GITHUB_OUTPUT"]
    assert "--from 2026-04 --to 2026-11 --refresh-before 2026-12-15 --max-requests 900" in result.stdout


def test_the_chosen_months_default_to_the_refresh_range_and_reject_other_text(run_step):
    result, files = run_step("Choose months", INPUT_FROM="", INPUT_TO="", INPUT_REFRESH_BEFORE="", INPUT_MAX_REQUESTS="")
    assert result.returncode == 0, result.stderr
    first, last = refresh_range()
    assert f"from={first}\nto={last}\n" in files["GITHUB_OUTPUT"]
    result, _ = run_step("Choose months", INPUT_FROM="2026-04; id", INPUT_TO="", INPUT_REFRESH_BEFORE="", INPUT_MAX_REQUESTS="")
    assert result.returncode == 1


def test_the_summary_of_an_unfinished_run_names_the_inputs_to_continue_with(run_step):
    result, files = run_step("Job summary", PUSHED="true", BRANCH_NAME="data/x", FETCH_OUTCOME="failure", FETCH_EXIT_CODE="3",
                             PIPELINE_OUTCOME="skipped", FROM="2026-04", TO="2026-11", REFRESH_BEFORE="2026-12-15")
    assert result.returncode == 0, result.stderr
    summary = files["GITHUB_STEP_SUMMARY"]
    assert "- from: `2026-04`\n- to: `2026-11`\n- refresh_before: `2026-12-15`" in summary
    assert "Open a pull request" not in summary


def test_the_summary_of_a_good_run_lists_the_months_that_are_not_accepted(run_step):
    result, files = run_step("Job summary", PUSHED="true", BRANCH_NAME="data/x", FETCH_OUTCOME="success", FETCH_EXIT_CODE="0",
                             PIPELINE_OUTCOME="success", FROM="2026-04", TO="2026-11", REFRESH_BEFORE="2026-12-15")
    assert result.returncode == 0, result.stderr
    status = data_quality.month_status()
    expected = ", ".join(f"{m} ({s})" for m, s in status.items() if s != "accepted") or "none"
    assert f"not accepted for analysis: {expected}" in files["GITHUB_STEP_SUMMARY"]


def test_the_month_range_comes_from_the_python_helper():
    text = (WORKFLOWS / "update.yml").read_text(encoding="utf-8")
    assert "refresh_range" in text
