import json
from pathlib import Path

from loop_harness.runner import run_experiment
from loop_harness.results import read_results
from loop_harness.tasks import load_task_set


def test_end_to_end_on_trivial_set(tmp_path):
    task_set = load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")
    run_id, rows = run_experiment(task_set, runs_dir=tmp_path / "runs")
    assert len(rows) == 2
    by_task = {r.task_id: r for r in rows}
    assert by_task["trivial-echo"].passed is True
    assert by_task["trivial-fail"].passed is False
    assert by_task["trivial-echo"].exit_code == 0
    assert by_task["trivial-fail"].exit_code == 1
    assert all(r.tokens is None for r in rows)  # no model calls yet

    # Rows were persisted and the summary agrees with them.
    persisted = read_results(tmp_path / "runs", run_id)
    assert len(persisted) == 2
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["score"] == "1/2"
    assert summary["passed"] == 1
    assert summary["task_set_version"] == "trivial-v1"
    assert summary["config"]["experiment"] == 1


def test_config_overrides_are_recorded(tmp_path):
    task_set = load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")
    _, rows = run_experiment(task_set, config={"experiment": 2, "feedback_loop": True},
                             runs_dir=tmp_path / "runs")
    assert rows[0].config["experiment"] == 2
    assert rows[0].config["feedback_loop"] is True
    assert rows[0].config["governor"] is False  # default kept
