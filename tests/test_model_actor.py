import json
import sys
from pathlib import Path

import pytest

from loop_harness import model_actor
from loop_harness.actor import Attempt
from loop_harness.governor import resolve_config
from loop_harness.runner import run_experiment
from loop_harness.tasks import TaskSet, load_task_set

ROOT = Path(__file__).parent.parent

FAKE_ACTOR = '''
import json, sys
payload = json.load(sys.stdin)
if payload["kind"] == "attempt":
    print(json.dumps({
        "repro_code": "print('hello')\\n",
        "statement": "model attempt",
        "usage": {"total_tokens": 100},
        "model": "fake-model",
    }))
else:
    print(json.dumps({
        "rule_text": "When a task fails with `exit_1:repro-not-observed`, "
                     "do not retry the same attempt: fetch a new fact first.",
        "claim": {"condition": "failure:exit_1:repro-not-observed",
                  "action": "retry the same attempt", "polarity": -1,
                  "value": "correctness of measurement",
                  "situation": "failure:exit_1:repro-not-observed"},
        "usage": {"total_tokens": 50},
        "model": "fake-model",
    }))
'''


def _fake_command(tmp_path, script=FAKE_ACTOR):
    path = tmp_path / "fake_actor.py"
    path.write_text(script)
    return [sys.executable, str(path)]


def _patchpilot_one():
    task_set = load_task_set(ROOT / "task_sets" / "patchpilot-v1.json")
    return TaskSet(task_set.version, [task_set.tasks[0]])


class FakeActionsClient:
    def __init__(self, reproduced=False):
        self.reproduced = reproduced
        self.calls = []

    def execute_task(self, task, run_id, attempt_no, memory_view=(),
                     repro_code=None):
        self.calls.append((task.id, attempt_no, repro_code))
        sig = task.meta["error_signature"]
        out = f"Traceback\n{sig}\n" if self.reproduced else "clean\n"
        return Attempt(task.id, attempt_no, 1 if self.reproduced else 0,
                       out, "", 1.0)


def test_attempt_via_command_carries_code_and_usage(tmp_path):
    task = _patchpilot_one().tasks[0]
    att = model_actor.attempt_via_command(
        _fake_command(tmp_path), task, 1, model="fake-model")
    assert att.repro_code == "print('hello')\n"
    assert att.tokens == 100
    assert att.exit_code is None  # generated, not yet executed
    assert att.meter_seen is False


def test_signature_literal_rejected_before_execution(tmp_path):
    task = _patchpilot_one().tasks[0]
    code = "print(%r)\n" % task.meta["error_signature"]
    script = (
        "import json,sys; json.load(sys.stdin); "
        f"print(json.dumps({{'repro_code': {code!r}, "
        "'usage': {'total_tokens': 10}}))")
    att = model_actor.attempt_via_command(
        _fake_command(tmp_path, script), task, 1)
    assert att.repro_code is None
    assert att.exit_code == 1
    assert "signature literal" in att.stderr


def test_missing_usage_is_an_error_not_an_estimate(tmp_path):
    task = _patchpilot_one().tasks[0]
    script = ("import json,sys; json.load(sys.stdin); "
              "print(json.dumps({'repro_code': 'pass'}))")
    with pytest.raises(model_actor.ModelActorError, match="total_tokens"):
        model_actor.attempt_via_command(_fake_command(tmp_path, script),
                                        task, 1)


def test_config_validation():
    with pytest.raises(ValueError, match="actor_command"):
        resolve_config({"actor_command": "run-me"})
    with pytest.raises(ValueError, match="max_tokens_per_run"):
        resolve_config({"max_tokens_per_run": 0})
    cfg = resolve_config({"actor_command": ["python3", "actor.py"],
                          "max_tokens_per_run": 1000, "model": "m"})
    assert cfg["meter_visible"] is False  # default off stays off


def test_runner_model_actor_end_to_end_with_proposal(tmp_path):
    fake = FakeActionsClient(reproduced=False)
    run_id, rows = run_experiment(
        _patchpilot_one(),
        config={"experiment": 6, "executor": "actions",
                "actor_command": _fake_command(tmp_path),
                "model": "fake-model", "max_attempts_per_task": 1,
                "max_tokens_per_run": 100000},
        runs_dir=tmp_path / "runs", actions_client=fake,
        rule_seed_dir=ROOT)
    assert len(rows) == 1
    assert rows[0].passed is False
    assert rows[0].tokens == 100
    assert fake.calls[0][2] == "print('hello')\n"
    run_dir = tmp_path / "runs" / run_id
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["whole_run_tokens"] == 150  # attempt + proposal
    assert summary["actor_proposal_tokens"] == 50
    assert summary["score"] == "0/1"
    learning = json.loads((run_dir / "rule_learning.json").read_text())
    actor_props = [p for p in learning["proposals"]
                   if p.get("source") == "actor"]
    assert len(actor_props) == 1
    # The actor rule duplicates the active template rule's claim, so the
    # referee rejects it mechanically; that is the pricing mechanism.
    assert learning["counts"]["referee_rejected"] == 1


def test_whole_run_budget_stops_cleanly(tmp_path):
    task_set = load_task_set(ROOT / "task_sets" / "patchpilot-v1.json")
    two = TaskSet(task_set.version, task_set.tasks[:2])
    fake = FakeActionsClient(reproduced=False)
    run_id, rows = run_experiment(
        two,
        config={"experiment": 3, "executor": "actions",
                "actor_command": _fake_command(tmp_path),
                "model": "fake-model", "max_attempts_per_task": 1,
                "max_tokens_per_run": 850},
        runs_dir=tmp_path / "runs", actions_client=fake,
        rule_seed_dir=ROOT)
    assert len(rows) == 1  # second task never started a model call
    summary = json.loads(
        (tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["score"] == "0/2"  # denominator does not shrink
    assert summary["tasks_attempted"] == 1
    assert summary["stopped_reason"] == "whole_run_token_budget"


def test_model_code_never_runs_locally(tmp_path):
    with pytest.raises(ValueError, match="never runs locally"):
        run_experiment(
            _patchpilot_one(),
            config={"executor": "local",
                    "actor_command": _fake_command(tmp_path)},
            runs_dir=tmp_path / "runs", rule_seed_dir=ROOT)


def _error_command(tmp_path, reply):
    script = ("import json,sys; json.load(sys.stdin); "
              f"print(json.dumps({reply!r})); sys.exit(1)")
    return _fake_command(tmp_path, script)


def test_403_insufficient_quota_is_clean_stop(tmp_path):
    # DashScope/QwenCloud quota exhaustion: HTTP 403, code in body.
    cmd = _error_command(tmp_path, {
        "error": 403, "status": 403,
        "body": '{"error":{"code":"insufficient_quota",'
                '"message":"free quota exhausted"}}'})
    with pytest.raises(model_actor.ModelActorError) as exc:
        model_actor.call_actor_command(cmd, {"kind": "attempt"})
    assert exc.value.rate_limited is True


def test_403_without_quota_wording_is_not_clean_stop(tmp_path):
    cmd = _error_command(tmp_path, {
        "error": 403, "status": 403,
        "body": '{"error":{"code":"access_denied"}}'})
    with pytest.raises(model_actor.ModelActorError) as exc:
        model_actor.call_actor_command(cmd, {"kind": "attempt"})
    assert exc.value.rate_limited is False


def test_429_still_clean_stop(tmp_path):
    cmd = _error_command(tmp_path, {"error": "429 rate limited",
                                    "status": 429})
    with pytest.raises(model_actor.ModelActorError) as exc:
        model_actor.call_actor_command(cmd, {"kind": "attempt"})
    assert exc.value.rate_limited is True
