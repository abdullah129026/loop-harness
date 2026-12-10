"""Rule-proposing judge: novel-failure detection and proposals.

Fixtures are verbatim copies of real recorded run logs, nothing synthetic:
- ``day7-matrix-interrupted-results.jsonl`` is runs/94bd1379c40a/results.jsonl,
  the Day 7 matrix run interrupted by SIGTERM: 9 rows, one real failure,
  pyupgrade-194 ``exit_1:repro-not-observed`` (the transcription bug Day 7
  fixed before the first published run on the set).
- ``trivial-run-results.jsonl`` is runs/181f1044d3bf/results.jsonl, a
  governed trivial-v1 run: 3 rows, two real failures on trivial-fail,
  ``exit_1:no-output``.

The one exception is the judged-case test: no judged verdict exists in any
recorded log yet (every row so far is mechanical), so that test flips
``judged`` on a copy of a real fixture row and says so.
"""

import json
from pathlib import Path

from loop_harness.judge import (
    covered_signatures,
    load_verdicts,
    novel_failures,
    review,
    rule_id_for,
    rule_text_for,
)
from loop_harness.rulebook import Rulebook

FIXTURES = Path(__file__).parent / "fixtures"
DAY7 = FIXTURES / "day7-matrix-interrupted-results.jsonl"
TRIVIAL = FIXTURES / "trivial-run-results.jsonl"


def _load_both():
    rows = []
    for path in (DAY7, TRIVIAL):
        rows.extend(json.loads(line) for line in path.read_text().splitlines())
    return rows


def test_fixtures_are_real_recorded_logs():
    day7 = [json.loads(line) for line in DAY7.read_text().splitlines()]
    assert len(day7) == 9
    assert [r["task_id"] for r in day7] == [
        "pyflakes-744", "pyflakes-764", "pyflakes-834", "pyupgrade-194",
        "pyupgrade-437", "packaging-638", "humanize-17", "humanize-57",
        "humanize-62",
    ]
    fails = [r for r in day7 if not r["passed"]]
    assert len(fails) == 1
    assert fails[0]["failure_signature"] == "exit_1:repro-not-observed"
    assert fails[0]["run_id"] == "94bd1379c40a"


def test_load_verdicts_reads_run_dirs(tmp_path):
    run_dir = tmp_path / "abc123"
    run_dir.mkdir()
    (run_dir / "results.jsonl").write_text(DAY7.read_text())
    rows = load_verdicts([run_dir])
    assert len(rows) == 9
    assert rows[3]["task_id"] == "pyupgrade-194"
    # A run dir without a results file contributes nothing, silently.
    assert load_verdicts([tmp_path / "no-such-run"]) == []


def test_novel_failures_from_day7_logs(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    failures = novel_failures(_load_both(), book)
    assert [f.failure_signature for f in failures] == [
        "exit_1:no-output",
        "exit_1:repro-not-observed",
    ]
    repro = failures[1]
    assert repro.count == 1
    assert repro.judged is False
    assert repro.tasks == ["pyupgrade-194"]
    assert repro.cases == [
        {"run_id": "94bd1379c40a", "task_id": "pyupgrade-194", "attempt_no": 1}
    ]
    assert "expected error signature not observed" in repro.evidence
    noop = failures[0]
    assert noop.count == 2
    assert noop.tasks == ["trivial-fail"]
    assert [c["attempt_no"] for c in noop.cases] == [1, 2]


def test_passing_runs_propose_nothing(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    passing = [r for r in _load_both() if r["passed"]]
    assert novel_failures(passing, book) == []
    assert review(book, passing) == []


def test_review_proposes_one_rule_per_novel_signature(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    report = review(book, _load_both())
    assert [r["status"] for r in report] == ["proposed", "proposed"]
    assert [r["rule_id"] for r in report] == [
        "rule-exit-1-no-output",
        "rule-exit-1-repro-not-observed",
    ]
    assert report[1]["cases"] == [
        {"run_id": "94bd1379c40a", "task_id": "pyupgrade-194", "attempt_no": 1}
    ]
    assert len(report[0]["cases"]) == 2

    entries = book.entries()
    assert len(entries) == 2
    assert all(e.status == "proposed" for e in entries)
    repro = book.current("rule-exit-1-repro-not-observed")
    assert repro.provenance["failure_signature"] == "exit_1:repro-not-observed"
    assert "expected error signature not observed" in repro.provenance["evidence"]
    assert repro.provenance["source"] == "judge:94bd1379c40a"
    assert repro.text == rule_text_for("exit_1:repro-not-observed", False)
    assert "fetch a new fact from reality" in repro.text
    # The judge proposes only: nothing in the book moved past proposed,
    # and no verdict id is attached (the referee owns verdicts).
    assert all(e.verdict is None for e in entries)


def test_rerun_proposes_nothing_twice(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    rows = _load_both()
    first = review(book, rows)
    assert [r["status"] for r in first] == ["proposed", "proposed"]
    second = review(book, rows)
    assert [r["status"] for r in second] == ["already-covered", "already-covered"]
    assert [r["rule_id"] for r in second] == [r["rule_id"] for r in first]
    assert len(book) == 2


def test_rejected_rule_stops_covering(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    review(book, _load_both())
    book.transition("rule-exit-1-no-output", "rejected", verdict="verdict-1")
    failures = novel_failures(_load_both(), book)
    assert [f.failure_signature for f in failures] == ["exit_1:no-output"]
    assert covered_signatures(book) == {
        "exit_1:repro-not-observed": "rule-exit-1-repro-not-observed"
    }


def test_rule_ids_and_text_are_deterministic():
    assert rule_id_for("exit_1:no-output") == "rule-exit-1-no-output"
    assert rule_id_for("step_blowup:polling loop") == "rule-step-blowup-polling-loop"
    assert rule_text_for("exit_1:boom", False) == (
        "When a task fails with `exit_1:boom`, do not retry the same attempt: "
        "fetch a new fact from reality about the failure before any further attempt."
    )
    assert "mechanical check or a human" in rule_text_for("exit_1:boom", True)


def test_judged_case_gets_the_confirmation_template(tmp_path):
    # No judged verdict exists in any recorded log yet, so this derives one
    # from a real fixture row by flipping judged on a copy; it is labeled
    # as derived, not presented as a recorded judged verdict.
    rows = _load_both()
    judged = [dict(r) for r in rows if not r["passed"]]
    judged[0]["judged"] = True  # the pyupgrade-194 repro row, from the real fixture
    book = Rulebook(tmp_path / "rulebook.jsonl")
    failures = novel_failures(judged, book)
    repro = next(f for f in failures if f.failure_signature == "exit_1:repro-not-observed")
    assert repro.judged is True
    report = review(book, judged)
    repro_report = next(r for r in report if r["failure_signature"] == "exit_1:repro-not-observed")
    assert "must be confirmed by a mechanical check or a human" in repro_report["text"]


def test_judge_has_no_activation_api():
    import loop_harness.judge as judge

    for name in ("activate", "transition", "promote", "reject", "supersede"):
        assert not hasattr(judge, name), f"judge must not expose {name}()"
