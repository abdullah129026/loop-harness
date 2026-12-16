"""Governor: experiment switches, budgets, the stop rule, promotion."""

import json
from pathlib import Path

import pytest

from loop_harness.console import validate_config
from loop_harness.governor import (
    Governor,
    MemoryEntry,
    resolve_config,
)
from loop_harness.memory import MemoryStore
from loop_harness.runner import run_experiment
from loop_harness.tasks import load_task_set


def _entry(task_id="t1", attempt_no=1, signature="exit_1:boom", tokens=None,
           wall_time_s=0.1, tried="tried it", passed=False):
    return MemoryEntry(
        run_id="r", task_id=task_id, attempt_no=attempt_no, tried=tried,
        evidence="exit 1" if not passed else "exit 0",
        failure_signature=None if passed else signature,
        tokens=tokens, wall_time_s=wall_time_s, cost_estimated=None,
        seq=attempt_no, prev_hash="0" * 64, entry_hash="a" * 64,
    )


def _trivial_set():
    return load_task_set(Path(__file__).parent.parent / "task_sets" / "trivial-v1.json")


# -- experiment switches ---------------------------------------------------

def test_resolve_config_canonical_experiments():
    assert resolve_config({"experiment": 1}) == {
        "experiment": 1, "governor": False, "memory": False,
        "feedback_loop": False, "model": None, "actor_tier": "cheap",
        "meter_visible": False, "rule_learning": False, "referee": False,
        "judged_rule_learning": False,
        "max_attempts_per_task": 1,
        "max_tokens_per_task": None, "max_time_s_per_task": None,
        "actor_command": None, "referee_command": None,
        "referee_model": None, "max_tokens_per_run": None,
        "executor": "local",
    }
    exp2 = resolve_config({"experiment": 2})
    assert exp2["governor"] is False and exp2["memory"] is True
    assert exp2["feedback_loop"] is True
    exp3 = resolve_config({"experiment": 3})
    assert exp3["governor"] is True and exp3["memory"] is True
    assert exp3["feedback_loop"] is True
    exp4 = resolve_config({"experiment": 4})
    assert exp4["governor"] is True and exp4["memory"] is False
    assert exp4["feedback_loop"] is True


def test_resolve_config_explicit_switch_wins_over_canonical():
    config = resolve_config({"experiment": 3, "memory": False})
    assert config["memory"] is False  # explicit override kept
    assert config["governor"] is True  # canonical kept for the rest
    config = resolve_config({"experiment": 1, "max_attempts_per_task": 3})
    assert config["max_attempts_per_task"] == 3  # budget is the caller's


def test_resolve_config_rejects_unknown_experiment():
    with pytest.raises(ValueError, match="unknown experiment"):
        resolve_config({"experiment": 8})
    with pytest.raises(ValueError, match="unknown experiment"):
        run_experiment(_trivial_set(), config={"experiment": 0},
                       runs_dir=Path("/tmp/nope-runs"))


# -- actor tier and meter switch (Day 7, FreeHand 0.9) ----------------------

def test_resolve_config_actor_tier_and_meter_defaults():
    config = resolve_config({})
    assert config["actor_tier"] == "cheap"
    assert config["meter_visible"] is False
    assert resolve_config({"actor_tier": "strong"})["actor_tier"] == "strong"
    assert resolve_config({"meter_visible": True})["meter_visible"] is True


def test_resolve_config_rejects_bad_tier_and_meter():
    with pytest.raises(ValueError, match="actor_tier"):
        resolve_config({"actor_tier": "frontier"})
    with pytest.raises(ValueError, match="actor_tier"):
        resolve_config({"actor_tier": 1})
    with pytest.raises(ValueError, match="meter_visible"):
        resolve_config({"meter_visible": "yes"})


def test_meter_is_none_when_switch_off():
    gov = Governor(resolve_config({"meter_visible": False}))
    assert gov.meter([_entry(wall_time_s=1.5)]) is None


def test_meter_reports_spend_so_far_and_remaining_budget():
    gov = Governor(resolve_config({
        "meter_visible": True, "max_tokens_per_task": 100,
        "max_time_s_per_task": 10,
    }))
    entries = [_entry(attempt_no=1, tokens=30, wall_time_s=2.0),
               _entry(attempt_no=2, tokens=25, wall_time_s=3.0)]
    meter = gov.meter(entries)
    assert meter["tokens_used"] == 55
    assert meter["tokens_remaining"] == 45
    assert meter["time_used_s"] == 5.0
    assert meter["time_remaining_s"] == 5.0
    assert meter["cost_used"] is None  # no model calls, no cost yet


def test_meter_remaining_is_none_without_a_cap():
    gov = Governor(resolve_config({"meter_visible": True}))
    meter = gov.meter([_entry(tokens=10, wall_time_s=1.0)])
    assert meter["tokens_used"] == 10
    assert meter["tokens_remaining"] is None
    assert meter["time_remaining_s"] is None
    assert meter["cost_used"] is None


# -- stop rule ---------------------------------------------------------------

def test_stop_rule_fires_on_same_signature_twice():
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 5}))
    entries = [_entry(attempt_no=1), _entry(attempt_no=2)]
    decision = gov.check(entries)
    assert decision.action == "stop"
    assert decision.reason == "stop_rule"


def test_stop_rule_needs_identical_signatures():
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 5}))
    entries = [_entry(attempt_no=1, signature="exit_1:boom"),
               _entry(attempt_no=2, signature="exit_1:different")]
    assert gov.check(entries).action == "continue"


def test_stop_rule_needs_two_failures():
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 5}))
    assert gov.check([_entry(attempt_no=1)]).action == "continue"


def test_attempt_budget_beats_stop_rule_at_the_boundary():
    # Second identical failure, but the attempt budget is already spent:
    # the outcome is budget exhaustion, not a stop-rule firing.
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 2}))
    entries = [_entry(attempt_no=1), _entry(attempt_no=2)]
    decision = gov.check(entries)
    assert decision.action == "stop"
    assert decision.reason == "budget_attempts"


# -- budgets -----------------------------------------------------------------

def test_attempt_budget_ends_the_task():
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 2}))
    entries = [_entry(attempt_no=1, signature="exit_1:a"),
               _entry(attempt_no=2, signature="exit_1:b")]
    assert gov.check(entries).reason == "budget_attempts"


def test_token_budget_ends_the_task():
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 5,
                                    "max_tokens_per_task": 100}))
    entries = [_entry(attempt_no=1, signature="exit_1:a", tokens=60),
               _entry(attempt_no=2, signature="exit_1:b", tokens=60)]
    assert gov.check(entries).reason == "budget_tokens"


def test_time_budget_ends_the_task():
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 5,
                                    "max_time_s_per_task": 1}))
    entries = [_entry(attempt_no=1, signature="exit_1:a", wall_time_s=0.6),
               _entry(attempt_no=2, signature="exit_1:b", wall_time_s=0.6)]
    assert gov.check(entries).reason == "budget_time"


def test_budgets_ignore_unset_caps():
    gov = Governor(resolve_config({"experiment": 3, "max_attempts_per_task": 5}))
    entries = [_entry(attempt_no=1, signature="exit_1:a", tokens=100000,
                      wall_time_s=999.0),
               _entry(attempt_no=2, signature="exit_1:b", tokens=100000,
                      wall_time_s=999.0)]
    assert gov.check(entries).action == "continue"  # no caps set, no stop


# -- release view ------------------------------------------------------------

def test_release_view_withheld_when_memory_off(tmp_path):
    store = MemoryStore(tmp_path / "memory.jsonl")
    store.append(run_id="r", task_id="t1", attempt_no=1, tried="x",
                 evidence="exit 1", failure_signature="exit_1:boom",
                 tokens=None, wall_time_s=0.1, cost_estimated=None)
    gov_off = Governor(resolve_config({"experiment": 4}))
    assert gov_off.release_view(store, "t1", 2) == []
    gov_on = Governor(resolve_config({"experiment": 3}))
    assert [e.attempt_no for e in gov_on.release_view(store, "t1", 2)] == [1]


# -- promotion ---------------------------------------------------------------

def test_promotion_only_for_retry_that_worked():
    gov = Governor(resolve_config({"experiment": 3}))
    promo = gov.decide_promotion("t1", [
        _entry(attempt_no=1, signature="exit_1:boom"),
        _entry(attempt_no=2, passed=True, tried="attempt 2: ran it again"),
    ])
    assert promo is not None
    assert promo.kind == "retry_success"
    assert promo.attempt_no == 2
    assert "exit_1:boom" in promo.material


def test_no_promotion_for_first_try_pass_or_failure():
    gov = Governor(resolve_config({"experiment": 3}))
    assert gov.decide_promotion("t1", [_entry(attempt_no=1, passed=True)]) is None
    assert gov.decide_promotion("t1", [
        _entry(attempt_no=1), _entry(attempt_no=2),
    ]) is None
    assert gov.decide_promotion("t1", []) is None


# -- runner integration ------------------------------------------------------

def test_governed_run_stops_on_repeat_and_records_it(tmp_path):
    run_id, rows = run_experiment(
        _trivial_set(),
        config={"experiment": 3, "max_attempts_per_task": 5},
        runs_dir=tmp_path / "runs",
    )
    fail_rows = [r for r in rows if r.task_id == "trivial-fail"]
    assert [r.attempt_no for r in fail_rows] == [1, 2]  # stop rule, not budget
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["stop_rule_firings"] == 1
    assert summary["promotions"] == 0
    assert summary["score"] == "1/2"
    decisions = [json.loads(line) for line in
                 (tmp_path / "runs" / run_id / "governor.jsonl").read_text().splitlines()]
    by_task = {d["task_id"]: d for d in decisions}
    assert by_task["trivial-fail"]["outcome"] == "stop_rule"
    assert by_task["trivial-fail"]["stop_rule_fired"] is True
    assert by_task["trivial-fail"]["attempts_used"] == 2
    assert by_task["trivial-echo"]["outcome"] == "passed"
    assert not (tmp_path / "runs" / run_id / "promotions.jsonl").exists()


def test_ungoverned_run_ignores_the_stop_rule(tmp_path):
    run_id, rows = run_experiment(
        _trivial_set(),
        config={"experiment": 2, "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs",
    )
    fail_rows = [r for r in rows if r.task_id == "trivial-fail"]
    assert [r.attempt_no for r in fail_rows] == [1, 2, 3]  # full budget used
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["stop_rule_firings"] == 0
    decisions = [json.loads(line) for line in
                 (tmp_path / "runs" / run_id / "governor.jsonl").read_text().splitlines()]
    by_task = {d["task_id"]: d for d in decisions}
    assert by_task["trivial-fail"]["outcome"] == "budget_exhausted"
    assert by_task["trivial-fail"]["budget_reason"] == "attempts"
    assert by_task["trivial-fail"]["governor_enabled"] is False


def _flaky_set(tmp_path):
    """A task set with one task that fails once, then passes: the retry that
    worked. The counter file lives next to the script, outside the fresh
    temp dir each attempt runs in, so the count survives across attempts."""
    script = tmp_path / "flaky.py"
    script.write_text(
        "import sys\n"
        "from pathlib import Path\n"
        "counter = Path(__file__).with_name('flaky.count')\n"
        "n = int(counter.read_text()) + 1 if counter.exists() else 1\n"
        "counter.write_text(str(n))\n"
        "sys.exit(0 if n >= 2 else 1)\n"
    )
    task_set_path = tmp_path / "flaky-v1.json"
    task_set_path.write_text(json.dumps({
        "version": "flaky-v1",
        "tasks": [{"id": "flaky", "description": "Fails once, then passes.",
                   "command": ["python3", str(script)], "timeout_seconds": 30}],
    }))
    return load_task_set(task_set_path)


def test_governed_retry_that_works_is_promoted(tmp_path):
    run_id, rows = run_experiment(
        _flaky_set(tmp_path),
        config={"experiment": 3, "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs",
    )
    assert [r.attempt_no for r in rows] == [1, 2]
    assert rows[-1].passed is True
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["score"] == "1/1"
    assert summary["promotions"] == 1
    promotions = [json.loads(line) for line in
                  (tmp_path / "runs" / run_id / "promotions.jsonl").read_text().splitlines()]
    assert len(promotions) == 1
    assert promotions[0]["kind"] == "retry_success"
    assert "exit_1:no-output" in promotions[0]["material"]


def test_ungoverned_retry_that_works_is_not_promoted(tmp_path):
    run_id, rows = run_experiment(
        _flaky_set(tmp_path),
        config={"experiment": 2, "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs",
    )
    assert rows[-1].passed is True  # the loop still retries and passes
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["promotions"] == 0  # promotion is a governor decision
    assert not (tmp_path / "runs" / run_id / "promotions.jsonl").exists()


# -- console boundary ----------------------------------------------------------

def test_console_accepts_budget_keys_and_rejects_bad_ones():
    assert validate_config({"max_tokens_per_task": 500}) == {"max_tokens_per_task": 500}
    assert validate_config({"max_time_s_per_task": None}) == {"max_time_s_per_task": None}
    for bad in ({"max_tokens_per_task": 0}, {"max_tokens_per_task": -1},
                {"max_tokens_per_task": "100"}, {"max_tokens_per_task": True},
                {"max_time_s_per_task": 0}):
        with pytest.raises(ValueError):
            validate_config(bad)


def test_executor_validated():
    from loop_harness.governor import resolve_config
    assert resolve_config({})["executor"] == "local"
    assert resolve_config({"executor": "actions"})["executor"] == "actions"
    with pytest.raises(ValueError, match="executor"):
        resolve_config({"executor": "ec2"})
