"""Day 12: experiments 5-7 shapes and the per-run rule-learning pipeline."""

import json
import shutil
from pathlib import Path

import pytest

from loop_harness import judge
from loop_harness.console import validate_config
from loop_harness.governor import resolve_config
from loop_harness.rule_learning import run_rule_learning
from loop_harness.rulebook import Rulebook
from loop_harness.runner import run_experiment
from loop_harness.tasks import load_task_set

REPO = Path(__file__).parent.parent


def _trivial_set():
    return load_task_set(REPO / "task_sets" / "trivial-v1.json")


def _seed(tmp_path):
    seed = tmp_path / "seed"
    seed.mkdir()
    shutil.copyfile(REPO / "ladder.jsonl", seed / "ladder.jsonl")
    return seed


# -- canonical shapes ------------------------------------------------------

def test_experiments_5_6_7_canonical_shapes():
    exp5 = resolve_config({"experiment": 5})
    assert exp5["governor"] is True and exp5["memory"] is True
    assert exp5["feedback_loop"] is True
    assert exp5["rule_learning"] is True and exp5["referee"] is False
    assert exp5["judged_rule_learning"] is False
    exp6 = resolve_config({"experiment": 6})
    assert exp6["rule_learning"] is True and exp6["referee"] is True
    assert exp6["judged_rule_learning"] is False
    exp7 = resolve_config({"experiment": 7})
    assert exp7["rule_learning"] is True and exp7["referee"] is True
    assert exp7["judged_rule_learning"] is True
    # Experiments 1-4 never learn rules.
    for experiment in (1, 2, 3, 4):
        config = resolve_config({"experiment": experiment})
        assert config["rule_learning"] is False
        assert config["referee"] is False
        assert config["judged_rule_learning"] is False


def test_judged_rule_learning_validation():
    with pytest.raises(ValueError, match="judged_rule_learning"):
        resolve_config({"judged_rule_learning": "yes"})
    assert validate_config({"experiment": 7}) == {"experiment": 7}
    assert validate_config({"judged_rule_learning": True}) == {
        "judged_rule_learning": True}
    with pytest.raises(ValueError, match="judged_rule_learning"):
        validate_config({"judged_rule_learning": "on"})
    with pytest.raises(ValueError, match="experiment"):
        validate_config({"experiment": 8})


# -- judge judged filter ---------------------------------------------------

def _judged_row():
    return {"run_id": "r1", "task_id": "t1", "attempt_no": 1,
            "passed": False, "failure_signature": "judged:weak-answer",
            "evidence": "judged weak", "judged": True}


def test_judge_mechanical_only_skips_judged_cases(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    assert judge.review(book, [_judged_row()], include_judged=False) == []
    assert judge.novel_failures(
        [_judged_row()], book, include_judged=False) == []
    report = judge.review(book, [_judged_row()], include_judged=True)
    assert report[0]["status"] == "proposed"
    assert "confirmed by a mechanical check" in report[0]["text"]


# -- pipeline end to end ---------------------------------------------------

def test_experiment_5_referee_off_activates_after_probation(tmp_path):
    seed = _seed(tmp_path)
    run_id, rows = run_experiment(
        _trivial_set(),
        config={"experiment": 5, "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs", rule_seed_dir=seed)
    run_dir = tmp_path / "runs" / run_id
    report = json.loads((run_dir / "rule_learning.json").read_text())
    assert report["referee"] is False
    assert report["starting_state"]["rulebook_entries"] == 0
    assert report["counts"]["proposed"] == 1
    assert report["counts"]["referee_cleared"] == 0
    assert report["referee_verdicts"] == []  # no verdict invented
    assert report["counts"]["probation_passed"] == 1
    assert report["counts"]["activated"] == 1
    assert report["counts"]["wrongly_rejected"] == 0
    assert report["final_status"] == {"rule-exit-1-no-output": "active"}
    summary = json.loads((run_dir / "summary.json").read_text())
    assert summary["rule_learning"] == report["counts"]
    assert summary["config"]["experiment"] == 5
    # Isolation: the seed (committed) logs were never written.
    assert not (seed / "rulebook.jsonl").exists()
    assert (run_dir / "rulebook.jsonl").exists()


def test_experiment_6_referee_on_clears_then_activates(tmp_path):
    seed = _seed(tmp_path)
    run_id, _ = run_experiment(
        _trivial_set(),
        config={"experiment": 6, "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs", rule_seed_dir=seed)
    report = json.loads(
        (tmp_path / "runs" / run_id / "rule_learning.json").read_text())
    assert report["counts"]["proposed"] == 1
    assert report["counts"]["referee_cleared"] == 1
    assert report["counts"]["activated"] == 1
    verdict = report["referee_verdicts"][0]
    assert verdict["verdict"] == "cleared" and verdict["judged"] is False
    # Records in order: proposal, verdict, probation, promotion.
    book = Rulebook(tmp_path / "runs" / run_id / "rulebook.jsonl")
    statuses = [e.status for e in book.entries()]
    assert statuses == ["proposed", "probation", "active"]
    assert book.entries()[1].verdict == verdict["verdict_id"]


def test_starting_state_recorded_and_covered_signature_proposes_nothing(
        tmp_path):
    seed = _seed(tmp_path)
    book = Rulebook(seed / "rulebook.jsonl")
    book.propose("rule-exit-1-no-output", "already learned",
                 {"failure_signature": "exit_1:no-output",
                  "evidence": "exit 1 (no output)", "source": "test"})
    book.transition("rule-exit-1-no-output", "probation")
    book.transition("rule-exit-1-no-output", "active")
    run_id, _ = run_experiment(
        _trivial_set(),
        config={"experiment": 6, "max_attempts_per_task": 3},
        runs_dir=tmp_path / "runs", rule_seed_dir=seed)
    report = json.loads(
        (tmp_path / "runs" / run_id / "rule_learning.json").read_text())
    assert report["starting_state"]["rules_by_status"] == {
        "active": ["rule-exit-1-no-output"]}
    assert report["starting_state"]["rulebook_entries"] == 3
    assert report["counts"]["proposed"] == 0
    assert report["counts"]["already_covered"] == 1
    assert report["counts"]["activated"] == 0


def test_experiment_7_learns_from_judged_cases_6_does_not(tmp_path):
    seed = _seed(tmp_path)
    for experiment, expected in ((6, 0), (7, 1)):
        run_dir = tmp_path / "runs" / f"run{experiment}"
        run_dir.mkdir(parents=True)
        (run_dir / "results.jsonl").write_text(
            json.dumps(_judged_row()) + "\n")
        config = resolve_config({"experiment": experiment})
        report = run_rule_learning(run_dir, config, seed_dir=seed,
                                   library_dirs=[run_dir])
        assert report["judged_failed_rows"] == 1
        assert report["counts"]["proposed"] == expected
