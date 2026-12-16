"""Day 10: third referee against the frozen, hand-checked conflict fixture."""

import json
from pathlib import Path

import pytest

from loop_harness import referee
from loop_harness.ladder import Ladder
from loop_harness.referee import VerdictStore, claim_for, review
from loop_harness.rulebook import Rulebook

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "referee-conflicts.json"
SHIPPED_LADDER = REPO / "ladder.jsonl"


def _book_with(tmp_path, case):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    for rule in case["active"]:
        book.propose(rule["rule_id"], rule["text"], rule["provenance"])
        book.transition(rule["rule_id"], "probation")
        book.transition(rule["rule_id"], "active")
    proposed = case["proposed"]
    book.propose(proposed["rule_id"], proposed["text"], proposed["provenance"])
    return book


@pytest.mark.parametrize(
    "case", json.loads(FIXTURE.read_text())["cases"],
    ids=lambda c: c["name"])
def test_frozen_conflict_fixture(tmp_path, case):
    book = _book_with(tmp_path, case)
    store = VerdictStore(tmp_path / "referee.jsonl")
    verdict = review(book, Ladder(SHIPPED_LADDER), store,
                     case["proposed"]["rule_id"])
    expected = case["expected"]
    assert verdict.verdict == expected["verdict"]
    assert verdict.conflicting_rule_id == expected["conflicting_rule_id"]
    assert verdict.judged is expected["judged"]
    latest = book.current(case["proposed"]["rule_id"])
    assert latest.status == expected["status_after"]
    if expected["status_after"] != "proposed":
        assert latest.verdict == verdict.verdict_id
    # Reproducible from the log: proposal, rulebook head, ladder version,
    # and the full active rulebook it read are all on the record.
    assert verdict.rules_read == [r["rule_id"] for r in case["active"]]
    assert verdict.ladder_version == 1
    assert verdict.proposal_hash
    assert verdict.rulebook_head
    assert verdict.reasoning
    if "passage_winner" in expected:
        assert len(verdict.safe_passages) == 1
        passage = verdict.safe_passages[0]
        assert passage["winner"] == expected["passage_winner"]
        assert passage["situation"] == expected["passage_situation"]
        assert passage["proposed_rule"] == case["proposed"]["rule_id"]
        assert passage["conflicting_rule"] == expected["conflicting_rule_id"]
        assert passage["winner"] in passage["text"]
        assert passage["loser"] in passage["text"]


def _semantic_case(tmp_path):
    """Same condition, different actions: mechanical checks cannot settle it."""
    book = Rulebook(tmp_path / "rulebook.jsonl")
    book.propose("rule-fetch-fact", "When a task fails, fetch a new fact.",
                 {"failure_signature": None, "evidence": "e", "source": "t",
                  "claim": {"condition": "a task fails",
                            "action": "fetch a new fact", "polarity": 1,
                            "value": None, "situation": "a task fails"}})
    book.transition("rule-fetch-fact", "probation")
    book.transition("rule-fetch-fact", "active")
    book.propose("rule-log-failure", "When a task fails, log the failure.",
                 {"failure_signature": None, "evidence": "e", "source": "t",
                  "claim": {"condition": "a task fails",
                            "action": "log the failure", "polarity": 1,
                            "value": None, "situation": "a task fails"}})
    return book


def test_semantic_remainder_escalates_without_judged_referee(tmp_path):
    book = _semantic_case(tmp_path)
    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     "rule-log-failure")
    assert verdict.verdict == "escalated"
    assert verdict.judged is False
    assert "no judged referee" in verdict.reasoning
    assert book.current("rule-log-failure").status == "proposed"


def test_semantic_remainder_goes_to_judged_referee_flagged(tmp_path):
    book = _semantic_case(tmp_path)
    seen = {}

    def judged(proposal, active, ladder):
        seen["proposal"] = proposal["rule_id"]
        seen["active"] = [e["rule_id"] for e in active]
        seen["ladder_version"] = ladder["version"]
        return {"verdict": "cleared",
                "reasoning": "logging and fetching a fact do not conflict",
                "conflicting_rule_id": None, "safe_passages": []}

    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     "rule-log-failure", judged_referee=judged)
    assert verdict.verdict == "cleared"
    assert verdict.judged is True
    assert seen == {"proposal": "rule-log-failure",
                    "active": ["rule-fetch-fact"], "ladder_version": 1}
    assert book.current("rule-log-failure").status == "probation"


def test_judged_referee_cannot_override_mechanical_final(tmp_path):
    case = next(c for c in json.loads(FIXTURE.read_text())["cases"]
                if c["name"] == "same-priority-escalation")
    book = _book_with(tmp_path, case)
    calls = []
    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     case["proposed"]["rule_id"],
                     judged_referee=lambda *a: calls.append(a) or {
                         "verdict": "cleared", "reasoning": "fine"})
    assert verdict.verdict == "escalated"
    assert calls == []


def test_bad_judged_verdict_fails_closed(tmp_path):
    # A passage with no safe passage is invalid; the referee escalates
    # to the human instead of shipping it or crashing the run.
    book = _semantic_case(tmp_path)
    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     "rule-log-failure",
                     judged_referee=lambda *a: {
                         "verdict": "passage", "reasoning": "trust me",
                         "conflicting_rule_id": "rule-fetch-fact",
                         "safe_passages": []})
    assert verdict.verdict == "escalated"
    assert verdict.judged is True
    assert "judged referee failed" in verdict.reasoning
    assert book.current("rule-log-failure").status == "proposed"


def test_referee_judges_proposed_rules_only(tmp_path):
    book = _semantic_case(tmp_path)
    with pytest.raises(ValueError, match="proposed rules only"):
        review(book, Ladder(SHIPPED_LADDER),
               VerdictStore(tmp_path / "referee.jsonl"), "rule-fetch-fact")
    with pytest.raises(ValueError, match="unknown rule"):
        review(book, Ladder(SHIPPED_LADDER),
               VerdictStore(tmp_path / "referee.jsonl"), "rule-nope")


def test_verdict_log_is_append_only_and_chain_verified(tmp_path):
    book = _semantic_case(tmp_path)
    store = VerdictStore(tmp_path / "referee.jsonl")
    review(book, Ladder(SHIPPED_LADDER), store, "rule-log-failure")
    assert len(store.entries()) == 1
    assert not hasattr(store, "update")
    assert not hasattr(store, "delete")
    lines = (tmp_path / "referee.jsonl").read_text().splitlines()
    edited = lines[0].replace("escalated", "cleared")
    (tmp_path / "referee.jsonl").write_text(edited + "\n")
    with pytest.raises(ValueError, match="hash chain"):
        VerdictStore(tmp_path / "referee.jsonl").entries()


def test_referee_cannot_edit_or_delete_rules():
    for name in ("edit_rule", "delete_rule", "update_rule", "remove_rule"):
        assert not hasattr(referee, name)


def test_claim_derivation_for_judge_proposals(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    entry = book.propose(
        "rule-exit-1-no-output",
        "When a task fails with `exit_1:no-output`, do not retry the same "
        "attempt: fetch a new fact from reality about the failure before "
        "any further attempt.",
        {"failure_signature": "exit_1:no-output",
         "evidence": "exit 1 (no output)", "source": "judge:x"})
    claim = claim_for(entry, Ladder(SHIPPED_LADDER).current())
    assert claim.condition == "failure:exit_1:no-output"
    assert claim.action == "retry the same attempt"
    assert claim.polarity == -1
    assert claim.value is None


def test_cli_referees_all_proposed(tmp_path, capsys):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    book.propose("rule-timeout",
                 "When a task fails with `timeout`, do not retry the same "
                 "attempt: fetch a new fact from reality about the failure "
                 "before any further attempt.",
                 {"failure_signature": "timeout", "evidence": "timed out",
                  "source": "judge:x"})
    code = referee.main([
        "--rulebook", str(tmp_path / "rulebook.jsonl"),
        "--ladder", str(SHIPPED_LADDER),
        "--verdicts", str(tmp_path / "referee.jsonl"),
    ])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert [v["verdict"] for v in report["verdicts"]] == ["cleared"]
    assert Rulebook(tmp_path / "rulebook.jsonl").current(
        "rule-timeout").status == "probation"
