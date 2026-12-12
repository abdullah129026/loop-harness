"""Day 11: probation replay, governor rule promotion, console rulebook view.

Fixtures are the verbatim recorded logs the judge tests use: the trivial
run (one pass, two exit_1:no-output failures) and the interrupted Day 7
matrix run (8 passes, one exit_1:repro-not-observed failure).
"""

import http.client
import json
import shutil
import threading
from pathlib import Path

import pytest

from loop_harness import probation
from loop_harness.console import make_server, rulebook_view, validate_config
from loop_harness.governor import Governor, resolve_config
from loop_harness.probation import ProbationStore, load_library, replay, review
from loop_harness.referee import VerdictStore
from loop_harness.rulebook import Rulebook

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"
TRIVIAL_ROWS = [
    json.loads(line) for line in
    (FIXTURES / "trivial-run-results.jsonl").read_text().splitlines() if line.strip()
]
MATRIX_ROWS = [
    json.loads(line) for line in
    (FIXTURES / "day7-matrix-interrupted-results.jsonl").read_text().splitlines()
    if line.strip()
]
ALL_ROWS = TRIVIAL_ROWS + MATRIX_ROWS


def _probation_rule(book, rule_id="rule-exit-1-no-output",
                    signature="exit_1:no-output", claim=None):
    provenance = {"failure_signature": signature,
                  "evidence": "exit 1 (no output)", "source": "judge:test"}
    if claim is not None:
        provenance["claim"] = claim
    book.propose(
        rule_id,
        f"When a task fails with `{signature}`, do not retry the same "
        "attempt: fetch a new fact from reality about the failure before "
        "any further attempt.",
        provenance)
    book.transition(rule_id, "probation", verdict="verdict-0001")
    return book.current(rule_id)


def test_rule_that_catches_its_target_passes_and_promotes(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _probation_rule(book)
    store = ProbationStore(tmp_path / "probation.jsonl")
    record = review(book, store, ALL_ROWS, "library-hash",
                    "rule-exit-1-no-output")
    assert record.outcome == "passed"
    assert record.judged is False
    assert record.caught == 2
    assert record.wrongly_rejected == []
    assert record.wrongly_rejected_count == 0
    assert record.library_cases == len(ALL_ROWS)
    assert record.library_hash == "library-hash"
    assert record.promotion == "active"
    latest = book.current("rule-exit-1-no-output")
    assert latest.status == "active"
    # The promotion record names the probation result that caused it, and
    # the probation record was written before the move.
    assert latest.verdict == record.probation_id
    assert store.entries()[0].probation_id == record.probation_id


def test_rule_that_would_reject_good_work_is_caught_and_rejected(tmp_path):
    # A rule scoped by signature but claiming a whole passing task: the
    # replay must catch the wrongly rejected pass and report it as its
    # own number, and the governor must reject the rule, not promote it.
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _probation_rule(book, rule_id="rule-broad", claim={
        "condition": "task:trivial-echo",
        "action": "run the echo task", "polarity": -1,
        "value": None, "situation": "task:trivial-echo"})
    store = ProbationStore(tmp_path / "probation.jsonl")
    record = review(book, store, ALL_ROWS, "library-hash", "rule-broad")
    assert record.outcome == "failed"
    assert record.caught == 2  # it does catch its target, and still fails
    assert record.wrongly_rejected_count == 1
    assert record.wrongly_rejected[0]["task_id"] == "trivial-echo"
    assert record.wrongly_rejected[0]["run_id"] == "181f1044d3bf"
    assert record.promotion == "rejected"
    assert book.current("rule-broad").status == "rejected"


def test_broad_evidence_condition_touching_passes_fails(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    entry = _probation_rule(
        book, rule_id="rule-repro",
        signature="exit_1:repro-not-observed", claim={
            "condition": "reproduced", "action": "reproduce the issue",
            "polarity": -1, "value": None, "situation": "reproduced"})
    result = replay(entry, ALL_ROWS)
    assert result["outcome"] == "failed"
    assert result["caught"] == 1
    assert result["wrongly_rejected_count"] == 8


def test_no_target_case_in_library_is_inconclusive_and_moves_nothing(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _probation_rule(book, rule_id="rule-timeout", signature="timeout")
    store = ProbationStore(tmp_path / "probation.jsonl")
    record = review(book, store, ALL_ROWS, "library-hash", "rule-timeout")
    assert record.outcome == "inconclusive"
    assert record.caught == 0
    assert record.promotion is None
    assert book.current("rule-timeout").status == "probation"


def test_governor_decides_from_numbers_not_the_label():
    governor = Governor(resolve_config({"experiment": 3}))
    assert governor.decide_rule_promotion(
        {"outcome": "passed", "caught": 3,
         "wrongly_rejected_count": 0}) == "active"
    # A mislabeled pass with rejected good work still rejects.
    assert governor.decide_rule_promotion(
        {"outcome": "passed", "caught": 3,
         "wrongly_rejected_count": 1}) == "rejected"
    assert governor.decide_rule_promotion(
        {"outcome": "inconclusive", "caught": 0,
         "wrongly_rejected_count": 0}) is None


def test_probation_judges_probation_rules_only(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    book.propose("rule-a", "When a task fails, fetch a new fact.",
                 {"failure_signature": "timeout", "evidence": "e",
                  "source": "t"})
    store = ProbationStore(tmp_path / "probation.jsonl")
    with pytest.raises(ValueError, match="probation rules only"):
        review(book, store, ALL_ROWS, "h", "rule-a")
    with pytest.raises(ValueError, match="unknown rule"):
        review(book, store, ALL_ROWS, "h", "rule-nope")
    assert len(store.entries()) == 0


def test_library_hash_freezes_the_exact_cases(tmp_path):
    run_dir = tmp_path / "runs" / "181f1044d3bf"
    run_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "trivial-run-results.jsonl",
                run_dir / "results.jsonl")
    cases, library_hash = load_library([run_dir])
    assert len(cases) == 3
    again_cases, again_hash = load_library([run_dir])
    assert again_hash == library_hash
    changed, changed_hash = load_library([run_dir, run_dir])
    assert len(changed) == 6
    assert changed_hash != library_hash


def test_probation_log_is_append_only_and_chain_verified(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _probation_rule(book)
    store = ProbationStore(tmp_path / "probation.jsonl")
    review(book, store, ALL_ROWS, "h", "rule-exit-1-no-output")
    assert len(store.entries()) == 1
    assert not hasattr(store, "update")
    assert not hasattr(store, "delete")
    lines = (tmp_path / "probation.jsonl").read_text().splitlines()
    edited = lines[0].replace('"passed"', '"failed"')
    (tmp_path / "probation.jsonl").write_text(edited + "\n")
    with pytest.raises(ValueError, match="hash chain"):
        ProbationStore(tmp_path / "probation.jsonl").entries()


def test_rule_learning_and_referee_switches():
    config = resolve_config({})
    assert config["rule_learning"] is False
    assert config["referee"] is False
    config = resolve_config({"rule_learning": True, "referee": True})
    assert config["rule_learning"] is True and config["referee"] is True
    with pytest.raises(ValueError, match="rule_learning"):
        resolve_config({"rule_learning": "yes"})
    with pytest.raises(ValueError, match="referee"):
        resolve_config({"referee": 1})
    assert validate_config({"rule_learning": True}) == {"rule_learning": True}
    assert validate_config({"referee": False}) == {"referee": False}
    with pytest.raises(ValueError, match="referee"):
        validate_config({"referee": "on"})


def test_cli_replays_all_probation_rules(tmp_path, capsys):
    run_dir = tmp_path / "runs" / "181f1044d3bf"
    run_dir.mkdir(parents=True)
    shutil.copy(FIXTURES / "trivial-run-results.jsonl",
                run_dir / "results.jsonl")
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _probation_rule(book)
    code = probation.main([
        "--runs", str(tmp_path / "runs"),
        "--rulebook", str(tmp_path / "rulebook.jsonl"),
        "--probation", str(tmp_path / "probation.jsonl"),
    ])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["library_cases"] == 3
    assert report["library_hash"]
    assert [r["outcome"] for r in report["probation"]] == ["passed"]
    assert report["probation"][0]["status_after"] == "active"
    assert Rulebook(tmp_path / "rulebook.jsonl").current(
        "rule-exit-1-no-output").status == "active"


def _console_with_rulebook(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    book.propose("rule-proposed", "When a task fails, fetch a new fact.",
                 {"failure_signature": "timeout", "evidence": "e",
                  "source": "t"})
    _probation_rule(book)
    verdicts = VerdictStore(tmp_path / "referee.jsonl")
    verdicts.append(
        rule_id="rule-exit-1-no-output", verdict="passage", judged=False,
        reasoning="ladder resolved", conflicting_rule_id="rule-fast",
        safe_passages=[{
            "proposed_rule": "rule-exit-1-no-output",
            "conflicting_rule": "rule-fast",
            "situation": "failure:exit_1:no-output",
            "winner": "rule-exit-1-no-output", "loser": "rule-fast",
            "text": "In the situation 'failure:exit_1:no-output', "
                    "rule-exit-1-no-output wins over rule-fast."}],
        conflicts=[], rules_read=["rule-fast"], proposal_hash="p",
        rulebook_entries=2, rulebook_head="h", ladder_version=1,
        ladder_hash="lh")
    store = ProbationStore(tmp_path / "probation.jsonl")
    review(book, store, ALL_ROWS, "library-hash", "rule-exit-1-no-output")
    task_sets_dir = tmp_path / "task_sets"
    task_sets_dir.mkdir()
    shutil.copy(REPO / "task_sets" / "trivial-v1.json",
                task_sets_dir / "trivial-v1.json")
    server = make_server(
        "127.0.0.1", 0, tmp_path / "runs", task_sets_dir,
        rulebook_path=tmp_path / "rulebook.jsonl",
        verdicts_path=tmp_path / "referee.jsonl",
        probation_path=tmp_path / "probation.jsonl")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_console_rulebook_view(tmp_path):
    server = _console_with_rulebook(tmp_path)
    try:
        conn = http.client.HTTPConnection(
            "127.0.0.1", server.server_address[1], timeout=10)
        conn.request("GET", "/api/rulebook")
        resp = conn.getresponse()
        view = json.loads(resp.read())
        conn.close()
        assert resp.status == 200
        assert [r["rule_id"] for r in view["proposals"]] == ["rule-proposed"]
        assert [r["rule_id"] for r in view["active_rules"]] == [
            "rule-exit-1-no-output"]
        assert view["probation_rules"] == []
        assert [v["verdict"] for v in view["verdicts"]] == ["passage"]
        assert len(view["safe_passages"]) == 1
        assert view["safe_passages"][0]["winner"] == "rule-exit-1-no-output"
        assert view["safe_passages"][0]["verdict_id"] == "verdict-0001"
        assert [r["outcome"] for r in view["probation_results"]] == ["passed"]

        conn = http.client.HTTPConnection(
            "127.0.0.1", server.server_address[1], timeout=10)
        conn.request("GET", "/")
        page = conn.getresponse().read().decode()
        conn.close()
        assert 'id="rulebook"' in page
        assert 'id="rule-learning"' in page
        assert 'id="referee"' in page
    finally:
        server.shutdown()
        server.server_close()


def test_rulebook_view_empty_when_no_logs(tmp_path):
    view = rulebook_view(tmp_path / "rulebook.jsonl",
                         tmp_path / "referee.jsonl",
                         tmp_path / "probation.jsonl")
    assert view == {"rules": [], "proposals": [], "probation_rules": [],
                    "active_rules": [], "verdicts": [], "safe_passages": [],
                    "probation_results": []}
