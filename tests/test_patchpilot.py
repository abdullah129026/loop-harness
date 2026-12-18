"""Tests for the PatchPilot benchmark set and its Docker reproduction check.

No test here touches the network, git, or Docker: `run_repro` takes a
`run` callable, and the tests stub it with canned results while asserting
on the exact commands it was asked to run.
"""

import json
import subprocess
from pathlib import Path

import pytest

from loop_harness.patchpilot import (
    META_FIELDS,
    PatchPilotTask,
    ReproError,
    load_patchpilot_set,
    reproduced,
    run_repro,
)
from loop_harness.patchpilot_check import main as check_main
from loop_harness.tasks import Task, load_task_set

SET_PATH = Path(__file__).parent.parent / "task_sets" / "patchpilot-v1.json"
# Checked-in copy of PatchPilot's fixture_issues.json: the independent
# source the set is verified against. It lives in the repo so CI can run
# this test; the set itself must match it entry for entry.
FIXTURES = Path(__file__).parent / "fixtures" / "patchpilot-fixture-issues.json"


def fake_run_factory(script, responses=None, record=None):
    """A stub `run` that answers canned CompletedProcess results.

    `responses` maps a command's first distinctive token to a result
    tuple (returncode, stdout, stderr); anything else returns 0/empty.
    Every command is appended to `record`.
    """
    responses = responses or {}

    def run(cmd, cwd, timeout):
        record.append(list(cmd))
        for key, (rc, out, err) in responses.items():
            if key in cmd:
                return subprocess.CompletedProcess(cmd, rc, out, err)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return run


def make_entry(**overrides):
    meta = {
        "owner": "PyCQA", "repo": "pyflakes", "number": 744,
        "base_commit": "2c64ae48e2b1984a16cf25d215c9f9d21146426d",
        "fix_commit": "e0d7a6be89591f913beb740af348df8b7723e7a4",
        "fix_pr": 745,
        "error_signature": "AttributeError: 'Name' object has no attribute '_pyflakes_parent'",
        "repro_code": "from pyflakes.api import check\ncheck('x')\n",
    }
    meta.update(overrides)
    return PatchPilotTask.from_task(Task("pyflakes-744", "d", ["x"], meta=meta))


# -- the frozen set -------------------------------------------------------

def test_set_loads_ten_tasks_matching_fixture_file():
    task_set = load_patchpilot_set(SET_PATH)
    assert task_set.version == "patchpilot-v1"
    assert len(task_set) == 10
    fixtures = json.loads(FIXTURES.read_text())
    by_number = {(f["repo"], f["number"]): f for f in fixtures}
    for task in task_set.tasks:
        entry = PatchPilotTask.from_task(task)
        fixture = by_number[(entry.repo, entry.number)]
        assert entry.owner == fixture["owner"]
        assert entry.base_commit == fixture["base_commit"]
        assert entry.fix_commit == fixture["fix_commit"]
        assert entry.fix_pr == fixture["fix_pr"]
        assert entry.error_signature == fixture["error_signature"]
        assert entry.repro_code.strip()
        # The task command invokes the check module for its own id.
        assert task.command == [
            "python3", "-m", "loop_harness.patchpilot_check", "--task", task.id]
        assert task.timeout_seconds == 900


def test_pyupgrade_194_repro_matches_fixture_prose():
    """Regression: the Day 6 transcription wrote '{}' (a valid format
    string pyupgrade rewrites cleanly) where the fixture prose says a
    file containing '{'.format(a) (a lone brace, which raises the recorded
    ValueError). Day 7's first matrix run caught it: the task failed with
    repro-not-observed while the other nine reproduced. The lone brace
    was verified live against the base commit before this fix."""
    task_set = load_patchpilot_set(SET_PATH)
    task = next(t for t in task_set.tasks if t.id == "pyupgrade-194")
    entry = PatchPilotTask.from_task(task)
    assert "'{'.format(a)" in entry.repro_code
    assert "'{}'.format(a)" not in entry.repro_code


def test_set_rejects_wrong_version_or_count(tmp_path):
    data = json.loads(SET_PATH.read_text())
    data["version"] = "patchpilot-v2"
    path = tmp_path / "set.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="patchpilot-v1"):
        load_patchpilot_set(path)
    data = json.loads(SET_PATH.read_text())
    data["tasks"] = data["tasks"][:9]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="10 tasks"):
        load_patchpilot_set(path)


def test_metadata_validation():
    for field in META_FIELDS:
        meta = {f: "x" for f in META_FIELDS}
        meta.update({"number": 1, "fix_pr": 2})
        del meta[field]
        with pytest.raises(ValueError, match=field):
            PatchPilotTask.from_task(Task("t", "d", ["x"], meta=meta))
    with pytest.raises(ValueError, match="base_commit"):
        make_entry(base_commit="short")
    with pytest.raises(ValueError, match="number"):
        make_entry(number="744")


# -- signature detection ---------------------------------------------------

def test_reproduced_is_exact_substring():
    sig = "ValueError: math domain error"
    assert reproduced("Traceback...\nValueError: math domain error\n", sig)
    assert not reproduced("ValueError: some other error\n", sig)
    assert not reproduced("", sig)


# -- the Docker reproduction, stubbed --------------------------------------

def test_run_repro_clones_installs_and_runs_network_off(tmp_path):
    entry = make_entry()
    record = []
    run = fake_run_factory(None, record=record)
    # The stubbed clone has no files of its own; the manifest is what
    # makes the install phase run.
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "pyproject.toml").write_text("[project]\nname='x'\n")
    result = run_repro(entry, tmp_path, run=run)
    assert result.reproduced is False  # stubbed repro output is empty
    assert result.exit_code == 0
    cmds = [" ".join(c) for c in record]
    assert any("git fetch --depth 1 origin 2c64ae48" in c for c in cmds)
    assert any("git checkout -q 2c64ae48" in c for c in cmds)
    # Install runs with the default network; the repro runs with --network none.
    docker_cmds = [c for c in record if c[0] == "docker"]
    assert len(docker_cmds) == 2
    install, repro = docker_cmds
    assert "pip" in install and "install" in install
    assert "--network" not in install
    assert "--network" in repro and repro[repro.index("--network") + 1] == "none"
    assert "python" in repro and "repro.py" in repro
    # Confinement flags travel on both container runs.
    for cmd in docker_cmds:
        assert "--cap-drop" in cmd and "ALL" in cmd[cmd.index("--cap-drop") + 1]
        assert "--rm" in cmd
    # The repro script written into the workspace is the frozen one.
    assert (tmp_path / "repo" / "repro.py").read_text() == entry.repro_code


def test_run_repro_detects_signature_in_output(tmp_path):
    entry = make_entry()
    record = []
    run = fake_run_factory(None, responses={
        "repro.py": (1, "", "AttributeError: 'Name' object has no attribute '_pyflakes_parent'\n"),
    }, record=record)
    result = run_repro(entry, tmp_path, run=run)
    assert result.reproduced is True
    assert result.exit_code == 1


def test_run_repro_skips_install_without_manifest(tmp_path):
    entry = make_entry()
    record = []
    run = fake_run_factory(None, record=record)
    # No pyproject/setup.py/requirements.txt in the stubbed clone.
    result = run_repro(entry, tmp_path, run=run)
    assert result.exit_code == 0
    assert not any(c[0] == "docker" and "pip" in c for c in record)


def test_run_repro_clone_failure_is_repro_error_not_a_fail(tmp_path):
    entry = make_entry()
    record = []
    run = fake_run_factory(None, responses={
        "fetch": (128, "", "fatal: remote error\n"),
    }, record=record)
    with pytest.raises(ReproError, match="clone failed"):
        run_repro(entry, tmp_path, run=run)


def test_run_repro_timeout_is_timed_out_not_repro_error(tmp_path):
    entry = make_entry()

    def run(cmd, cwd, timeout):
        if "repro.py" in cmd:
            raise subprocess.TimeoutExpired(cmd, timeout, "partial\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    result = run_repro(entry, tmp_path, run=run)
    assert result.timed_out is True
    assert result.exit_code is None


# -- the check CLI ----------------------------------------------------------

def test_check_main_exit_codes_and_result_json(tmp_path, monkeypatch):
    out = tmp_path / "out"

    def fake_repro(entry, workdir, run=None):
        from loop_harness.patchpilot import ReproResult
        return ReproResult(reproduced=True, exit_code=1, log="boom sig\n")

    monkeypatch.setattr("loop_harness.patchpilot_check.run_repro", fake_repro)
    rc = check_main(["--task", "pyflakes-744", "--set", str(SET_PATH),
                     "--out", str(out)])
    assert rc == 0
    payload = json.loads((out / "result.json").read_text())
    assert payload["reproduced"] is True
    assert payload["task_id"] == "pyflakes-744"
    assert payload["exit_code"] == 1
    assert (out / "repro.log").read_text() == "boom sig\n"


def test_check_main_not_reproduced_exits_1(tmp_path, monkeypatch):
    def fake_repro(entry, workdir, run=None):
        from loop_harness.patchpilot import ReproResult
        return ReproResult(reproduced=False, exit_code=0, log="clean\n")

    monkeypatch.setattr("loop_harness.patchpilot_check.run_repro", fake_repro)
    rc = check_main(["--task", "pyflakes-744", "--set", str(SET_PATH),
                     "--out", str(tmp_path / "out")])
    assert rc == 1


def test_check_main_check_error_exits_2(tmp_path, monkeypatch):
    def fake_repro(entry, workdir, run=None):
        raise ReproError("docker: command not found")

    monkeypatch.setattr("loop_harness.patchpilot_check.run_repro", fake_repro)
    rc = check_main(["--task", "pyflakes-744", "--set", str(SET_PATH),
                     "--out", str(tmp_path / "out")])
    assert rc == 2


def test_check_main_unknown_task_exits_2(tmp_path):
    rc = check_main(["--task", "nope", "--set", str(SET_PATH),
                     "--out", str(tmp_path / "out")])
    assert rc == 2


def test_v2_set_loads():
    from loop_harness.patchpilot import load_patchpilot_set
    task_set = load_patchpilot_set(
        SET_PATH.parent / "patchpilot-v2-pyupgrade-pyflakes.json")
    assert task_set.version == "patchpilot-v2-pyupgrade-pyflakes"
    assert len(task_set) == 18
