import json

import pytest

from loop_harness.tasks import TaskSet, load_task_set


def write_set(tmp_path, data):
    path = tmp_path / "set.json"
    path.write_text(json.dumps(data))
    return path


def valid_set():
    return {
        "version": "test-v1",
        "tasks": [
            {"id": "a", "description": "first", "command": ["echo", "a"]},
            {"id": "b", "description": "second", "command": ["echo", "b"], "timeout_seconds": 5},
        ],
    }


def test_loads_valid_set(tmp_path):
    task_set = load_task_set(write_set(tmp_path, valid_set()))
    assert task_set.version == "test-v1"
    assert len(task_set) == 2
    assert task_set.tasks[0].timeout_seconds == 60  # default
    assert task_set.tasks[1].timeout_seconds == 5


def test_rejects_missing_version(tmp_path):
    data = valid_set()
    del data["version"]
    with pytest.raises(ValueError, match="version"):
        load_task_set(write_set(tmp_path, data))


def test_rejects_empty_tasks(tmp_path):
    with pytest.raises(ValueError, match="tasks"):
        load_task_set(write_set(tmp_path, {"version": "v", "tasks": []}))


def test_rejects_duplicate_ids(tmp_path):
    data = valid_set()
    data["tasks"][1]["id"] = "a"
    with pytest.raises(ValueError, match="duplicate"):
        load_task_set(write_set(tmp_path, data))


def test_rejects_bad_command(tmp_path):
    data = valid_set()
    data["tasks"][0]["command"] = "echo a"  # must be a list
    with pytest.raises(ValueError, match="command"):
        load_task_set(write_set(tmp_path, data))


def test_rejects_unreadable_file(tmp_path):
    with pytest.raises(ValueError):
        load_task_set(tmp_path / "missing.json")


def test_meta_passthrough_and_validation(tmp_path):
    data = valid_set()
    data["tasks"][0]["meta"] = {"error_signature": "boom", "n": 1}
    task_set = load_task_set(write_set(tmp_path, data))
    assert task_set.tasks[0].meta == {"error_signature": "boom", "n": 1}
    assert task_set.tasks[1].meta == {}
    data["tasks"][0]["meta"] = "not-a-dict"
    with pytest.raises(ValueError, match="meta"):
        load_task_set(write_set(tmp_path, data))
