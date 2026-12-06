"""Memory store: append-only, hash-chained, and the governor's release view."""

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from loop_harness.actor import attempt
from loop_harness.memory import MemoryEntry, MemoryStore, release_view
from loop_harness.runner import run_experiment
from loop_harness.tasks import Task, load_task_set


def _append(store, task_id="t1", attempt_no=1, tried="tried it",
            signature="exit_1:boom", run_id="run1"):
    return store.append(
        run_id=run_id,
        task_id=task_id,
        attempt_no=attempt_no,
        tried=tried,
        evidence="exit 1",
        failure_signature=signature,
        tokens=None,
        wall_time_s=0.1,
        cost_estimated=None,
    )


def test_append_and_read_round_trip(tmp_path):
    store = MemoryStore(tmp_path / "memory.jsonl")
    e1 = _append(store, attempt_no=1)
    e2 = _append(store, attempt_no=2, tried="tried again", signature="exit_1:other")
    assert len(store) == 2
    assert e1.seq == 1 and e2.seq == 2
    assert e2.prev_hash == e1.entry_hash

    entries = store.entries()
    assert [e.attempt_no for e in entries] == [1, 2]
    assert entries[0].tried == "tried it"
    assert entries[1].failure_signature == "exit_1:other"
    assert entries[0].tokens is None  # no model calls, no invented numbers

    # A fresh store over the same file verifies the chain and reads the same.
    reopened = MemoryStore(tmp_path / "memory.jsonl")
    assert [e.entry_hash for e in reopened.entries()] == [e1.entry_hash, e2.entry_hash]


def test_entries_are_immutable():
    entry = MemoryEntry(
        run_id="r", task_id="t", attempt_no=1, tried="x", evidence="y",
        failure_signature=None, tokens=None, wall_time_s=0.0,
        cost_estimated=None, seq=1, prev_hash="0" * 64, entry_hash="a" * 64,
    )
    with pytest.raises(FrozenInstanceError):
        entry.tried = "rewritten history"


def test_store_has_no_mutation_api(tmp_path):
    store = MemoryStore(tmp_path / "memory.jsonl")
    assert not hasattr(store, "update")
    assert not hasattr(store, "delete")
    assert not hasattr(store, "remove")


def test_editing_an_entry_breaks_the_chain(tmp_path):
    path = tmp_path / "memory.jsonl"
    store = MemoryStore(path)
    _append(store, attempt_no=1)
    _append(store, attempt_no=2)
    lines = path.read_text().splitlines()
    lines[0] = lines[0].replace("tried it", "tried something else")
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        MemoryStore(path)


def test_deleting_an_entry_breaks_the_chain(tmp_path):
    path = tmp_path / "memory.jsonl"
    store = MemoryStore(path)
    _append(store, attempt_no=1)
    _append(store, attempt_no=2)
    lines = path.read_text().splitlines()
    path.write_text(lines[1] + "\n")  # first entry gone
    with pytest.raises(ValueError, match="seq 2, expected 1"):
        MemoryStore(path)


def test_release_view_is_earlier_attempts_on_the_same_task_only(tmp_path):
    store = MemoryStore(tmp_path / "memory.jsonl")
    _append(store, task_id="t1", attempt_no=1, signature="exit_1:boom")
    _append(store, task_id="t2", attempt_no=1, signature="exit_2:other-task")
    _append(store, task_id="t1", attempt_no=2, signature="exit_1:boom")
    view = release_view(store, "t1", attempt_no=3)
    assert [e.attempt_no for e in view] == [1, 2]
    assert all(e.task_id == "t1" for e in view)
    assert release_view(store, "t1", attempt_no=1) == []  # nothing before the first
    assert release_view(store, "t2", attempt_no=2) == [store.entries("t2")[0]]


def test_actor_receives_the_view_and_records_it():
    task = Task(id="t1", description="d", command=["python3", "-c", "import sys; sys.exit(1)"])
    first = attempt(task, attempt_no=1)
    assert first.memory_seen == 0
    assert first.statement.startswith("attempt 1: ran")

    entry = MemoryEntry(
        run_id="r", task_id="t1", attempt_no=1, tried=first.statement,
        evidence="exit 1", failure_signature="exit_1:no-output", tokens=None,
        wall_time_s=0.0, cost_estimated=None, seq=1, prev_hash="0" * 64,
        entry_hash="a" * 64,
    )
    second = attempt(task, attempt_no=2, memory_view=[entry])
    assert second.memory_seen == 1
    assert "exit_1:no-output" in second.statement  # the retry names what failed


def _trivial_set():
    return load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")


def test_loop_retries_with_memory_view(tmp_path):
    run_id, rows = run_experiment(
        _trivial_set(),
        config={"experiment": 2, "feedback_loop": True, "memory": True,
                "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs",
    )
    by_task: dict[str, list] = {}
    for r in rows:
        by_task.setdefault(r.task_id, []).append(r)
    assert [r.attempt_no for r in by_task["trivial-echo"]] == [1]  # passed at once
    assert [r.attempt_no for r in by_task["trivial-fail"]] == [1, 2, 3]
    assert [r.memory_seen for r in by_task["trivial-fail"]] == [0, 1, 2]
    assert [r.failure_signature for r in by_task["trivial-fail"]] == [
        "exit_1:no-output"] * 3

    # Memory recorded every attempt, in order, chain intact.
    store = MemoryStore(tmp_path / "runs" / run_id / "memory.jsonl")
    assert len(store) == 4
    assert [e.task_id for e in store.entries()] == [
        "trivial-echo", "trivial-fail", "trivial-fail", "trivial-fail"]

    # Score is still per task, not per row.
    import json
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["score"] == "1/2"
    assert summary["tasks"] == 2
    assert summary["attempts"] == 4


def test_loop_with_memory_off_withholds_the_view(tmp_path):
    # Day 5: with the governor on, the stop rule fires on the second
    # identical failure, so the loop is cut short at 2 attempts instead of
    # running out the 3-attempt budget.
    run_id, rows = run_experiment(
        _trivial_set(),
        config={"experiment": 4, "feedback_loop": True, "memory": False,
                "governor": True, "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs",
    )
    fail_rows = [r for r in rows if r.task_id == "trivial-fail"]
    assert [r.attempt_no for r in fail_rows] == [1, 2]  # stop rule fired
    assert all(r.memory_seen == 0 for r in rows)  # but the actor saw nothing
    # The store still audits the run; only the release was withheld.
    assert len(MemoryStore(tmp_path / "runs" / run_id / "memory.jsonl")) == 3
    import json
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["stop_rule_firings"] == 1


def test_baseline_still_single_attempt(tmp_path):
    run_id, rows = run_experiment(_trivial_set(), runs_dir=tmp_path / "runs")
    assert len(rows) == 2
    assert all(r.attempt_no == 1 and r.memory_seen == 0 for r in rows)
    assert len(MemoryStore(tmp_path / "runs" / run_id / "memory.jsonl")) == 2
