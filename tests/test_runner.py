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


# -- actions executor (Day 6) ----------------------------------------------

from loop_harness.actor import Attempt


class FakeActionsClient:
    """Returns canned Attempts; records what the runner asked for."""

    def __init__(self, attempts):
        self.attempts = attempts  # {(task_id, attempt_no): Attempt}
        self.calls = []

    def execute_task(self, task, run_id, attempt_no, memory_view=()):
        self.calls.append((task.id, attempt_no))
        return self.attempts[(task.id, attempt_no)]


def _patchpilot_task_set():
    return load_task_set(Path(__file__).parent.parent / "task_sets" / "patchpilot-v1.json")


def _repro_attempt(task_id, sig, reproduced=True):
    out = f"Traceback\n{sig}\n" if reproduced else "clean\n"
    return Attempt(task_id, 1, 1 if reproduced else 0, out, "", 240.0)


def test_actions_executor_scores_from_signature(tmp_path):
    task_set = _patchpilot_task_set()
    task = task_set.tasks[0]  # pyflakes-744
    from loop_harness.tasks import TaskSet as TS
    single = TS(task_set.version, [task])
    sig = task.meta["error_signature"]
    fake = FakeActionsClient({(task.id, 1): _repro_attempt(task.id, sig, True)})
    run_id, rows = run_experiment(
        single, config={"executor": "actions"},
        runs_dir=tmp_path / "runs", actions_client=fake)
    assert len(rows) == 1
    assert rows[0].passed is True
    assert rows[0].evidence == f"reproduced: {sig}"
    assert fake.calls == [(task.id, 1)]


def test_actions_executor_clean_exit_without_signature_fails(tmp_path):
    from loop_harness.tasks import TaskSet as TS
    task_set = _patchpilot_task_set()
    task = task_set.tasks[0]
    fake = FakeActionsClient({(task.id, 1): _repro_attempt(task.id, "", False)})
    _, rows = run_experiment(
        TS(task_set.version, [task]), config={"executor": "actions"},
        runs_dir=tmp_path / "runs", actions_client=fake)
    assert rows[0].passed is False
    assert rows[0].failure_signature == "exit_0:repro-not-observed:clean-exit"


def test_actions_executor_refuses_plain_tasks(tmp_path):
    import pytest as _pytest
    task_set = load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")
    with _pytest.raises(ValueError, match="no PatchPilot reproduction metadata"):
        run_experiment(task_set, config={"executor": "actions"},
                       runs_dir=tmp_path / "runs",
                       actions_client=FakeActionsClient({}))


def test_unknown_executor_rejected(tmp_path):
    import pytest as _pytest
    task_set = load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")
    with _pytest.raises(ValueError, match="executor"):
        run_experiment(task_set, config={"executor": "ec2"},
                       runs_dir=tmp_path / "runs")


# -- meter switch (Day 7, FreeHand 0.9) --------------------------------------

def test_meter_visible_reaches_the_actor_and_is_recorded(tmp_path):
    task_set = load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")
    run_id, rows = run_experiment(task_set, config={"meter_visible": True},
                                  runs_dir=tmp_path / "runs")
    assert all(r.meter_seen is True for r in rows)
    assert all(r.config["meter_visible"] is True for r in rows)
    persisted = read_results(tmp_path / "runs", run_id)
    assert all(row["meter_seen"] is True for row in persisted)
    # The meter reading is in the actor's own statement, in memory.jsonl.
    memory = [json.loads(line) for line in
              (tmp_path / "runs" / run_id / "memory.jsonl").read_text().splitlines()]
    assert memory and all("meter tokens" in entry["tried"] for entry in memory)


def test_meter_off_by_default(tmp_path):
    task_set = load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")
    _, rows = run_experiment(task_set, runs_dir=tmp_path / "runs")
    assert rows[0].config["meter_visible"] is False
    assert all(r.meter_seen is False for r in rows)


def test_actor_tier_is_recorded_on_every_row(tmp_path):
    task_set = load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")
    _, rows = run_experiment(task_set, config={"actor_tier": "strong"},
                             runs_dir=tmp_path / "runs")
    assert all(r.config["actor_tier"] == "strong" for r in rows)
