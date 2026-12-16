"""Judged referee command: verdicts, budget, fail-closed."""

import json
import sys
from pathlib import Path

import pytest

from loop_harness.governor import resolve_config
from loop_harness.ladder import Ladder
from loop_harness.model_referee import CommandJudgedReferee
from loop_harness.referee import VerdictStore, review
from loop_harness.rulebook import Rulebook

REPO = Path(__file__).resolve().parents[1]
SHIPPED_LADDER = REPO / "ladder.jsonl"

FAKE_JUDGE = '''
import json, sys
payload = json.load(sys.stdin)
assert payload["kind"] == "judge_rule"
print(json.dumps({
    "verdict": "rejected",
    "reasoning": "retrying undoes the fetch-a-fact rule",
    "conflicting_rule_id": "rule-parent",
    "safe_passages": [],
    "usage": {"total_tokens": 321},
    "model": "fake-judge",
}))
'''


def _command(tmp_path, script=FAKE_JUDGE):
    path = tmp_path / "fake_judge.py"
    path.write_text(script)
    return [sys.executable, str(path)]


def _book(tmp_path):
    """Active parent-signature rule; refined-signature proposal.

    Same situation family, different action: the semantic remainder,
    exactly the shape that escalated 18/18 on 2026-12-15.
    """
    book = Rulebook(tmp_path / "rulebook.jsonl")
    book.propose(
        "rule-parent",
        "When a task fails with `exit_1:repro-not-observed`, do not retry "
        "the same attempt: fetch a new fact from reality first.",
        {"failure_signature": "exit_1:repro-not-observed",
         "evidence": "e", "source": "t"})
    book.transition("rule-parent", "probation")
    book.transition("rule-parent", "active")
    book.propose(
        "rule-retry",
        "When a task fails with "
        "`exit_1:repro-not-observed:wrong-exception`, retry in a fresh "
        "environment.",
        {"failure_signature": "exit_1:repro-not-observed:wrong-exception",
         "evidence": "e", "source": "actor:t",
         "claim": {
             "condition":
                 "failure:exit_1:repro-not-observed:wrong-exception",
             "action": "retry in a fresh environment", "polarity": 1,
             "value": "speed",
             "situation":
                 "failure:exit_1:repro-not-observed:wrong-exception"}})
    return book


def test_refined_signature_reaches_judge_not_mechanical_clear(tmp_path):
    book = _book(tmp_path)
    judge = CommandJudgedReferee(_command(tmp_path), model="fake-judge",
                                 budget_remaining=lambda: 50_000)
    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     "rule-retry", judged_referee=judge)
    assert verdict.verdict == "rejected"
    assert verdict.judged is True
    assert verdict.judge_model == "fake-judge"
    assert verdict.judge_tokens == 321
    assert "retrying undoes" in verdict.reasoning
    assert judge.total_tokens == 321
    assert book.current("rule-retry").status == "rejected"
    # Record round-trips through the hash chain with judge fields.
    entries = VerdictStore(tmp_path / "referee.jsonl").entries()
    assert entries[0].judge_tokens == 321


def test_refined_signature_escalates_without_judge(tmp_path):
    book = _book(tmp_path)
    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"), "rule-retry")
    assert verdict.verdict == "escalated"
    assert "no judged referee" in verdict.reasoning


@pytest.mark.parametrize("script", [
    "import sys; sys.exit(3)",                                  # crash
    "print('not json')",                                        # unparseable
    "import json,sys; json.load(sys.stdin); "
    "print(json.dumps({'verdict': 'cleared', 'reasoning': 'ok'}))",  # no usage
    "import json,sys; json.load(sys.stdin); print(json.dumps({"
    "'verdict': 'passage', 'reasoning': 'trust me', "
    "'conflicting_rule_id': 'rule-parent', 'safe_passages': [], "
    "'usage': {'total_tokens': 10}, 'model': 'fake-judge'}))",   # invalid
])
def test_bad_judge_fails_closed_to_escalated(tmp_path, script):
    book = _book(tmp_path)
    judge = CommandJudgedReferee(_command(tmp_path, script),
                                 budget_remaining=lambda: 50_000)
    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     "rule-retry", judged_referee=judge)
    assert verdict.verdict == "escalated"
    assert verdict.judged is True
    assert book.current("rule-retry").status == "proposed"


def test_judge_exception_fails_closed(tmp_path):
    book = _book(tmp_path)

    def boom(*args):
        raise RuntimeError("provider down")

    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     "rule-retry", judged_referee=boom)
    assert verdict.verdict == "escalated"
    assert "judged referee failed" in verdict.reasoning


def test_budget_reserve_skips_judge_call(tmp_path):
    book = _book(tmp_path)
    judge = CommandJudgedReferee(_command(tmp_path),
                                 budget_remaining=lambda: 500)
    verdict = review(book, Ladder(SHIPPED_LADDER),
                     VerdictStore(tmp_path / "referee.jsonl"),
                     "rule-retry", judged_referee=judge)
    assert verdict.verdict == "escalated"
    assert "budget" in verdict.reasoning
    assert judge.calls == 0
    assert judge.total_tokens == 0


def test_rate_limit_stops_further_judge_calls(tmp_path):
    script = ("import json,sys; json.load(sys.stdin); "
              "print(json.dumps({'error': '429 rate limited', "
              "'status': 429})); sys.exit(1)")
    judge = CommandJudgedReferee(_command(tmp_path, script),
                                 budget_remaining=lambda: 50_000)
    first = judge({}, [], {})
    second = judge({}, [], {})
    assert first["verdict"] == second["verdict"] == "escalated"
    assert judge.calls == 1


def test_referee_config_validation():
    with pytest.raises(ValueError, match="referee_command"):
        resolve_config({"referee_command": "run-me"})
    cfg = resolve_config({"experiment": 6,
                          "referee_command": ["python3", "judge.py"],
                          "referee_model": "m"})
    assert cfg["referee"] is True
    assert cfg["referee_model"] == "m"
    assert json.dumps(cfg)  # config stays serializable for summary.json
