import json
from pathlib import Path

from loop_harness.actor import Attempt
from loop_harness.evaluator import Verdict, evaluate, failure_signature


def load_cases():
    path = Path(__file__).parent / "fixtures" / "evaluator-cases.json"
    return json.loads(path.read_text())


def make_attempt(case):
    raw = case["attempt"]
    return Attempt(
        task_id="fixture",
        attempt_no=1,
        exit_code=raw["exit_code"],
        stdout=raw["stdout"],
        stderr=raw["stderr"],
        wall_time_s=1.5,
        timed_out=raw["timed_out"],
    )


def test_fixture_cases():
    """Every hand-checked fixture case scores exactly as recorded."""
    for case in load_cases():
        verdict = evaluate(make_attempt(case))
        expected = case["expected"]
        assert verdict.passed is expected["passed"], case["name"]
        assert verdict.failure_signature == expected["failure_signature"], case["name"]
        assert verdict.judged is expected["judged"], case["name"]


def test_same_failure_same_signature_different_run():
    """Two runs of the same failure (different temp dir, different address)
    fingerprint identically; the governor's stop rule depends on this."""
    first = Attempt("t", 1, 2, "", "OSError: [Errno 2] /tmp/loop-harness-aaa111/x.py\n", 0.5)
    second = Attempt("t", 2, 2, "", "OSError: [Errno 2] /tmp/loop-harness-bbb222/x.py\n", 0.6)
    assert failure_signature(first) == failure_signature(second)
    assert failure_signature(first) == "exit_2:oserror: [errno 2] <workdir>/x.py"


def test_different_failures_different_signatures():
    """Different failures must not collapse into one signature, or the
    governor would stop a loop that is actually making progress."""
    one = Attempt("t", 1, 1, "", "AssertionError: bad value\n", 0.5)
    two = Attempt("t", 2, 1, "", "KeyError: 'missing'\n", 0.5)
    assert failure_signature(one) != failure_signature(two)


def test_pass_has_no_signature_and_evidence_names_exit():
    verdict = evaluate(Attempt("t", 1, 0, "ok\n", "", 0.2))
    assert verdict.passed is True
    assert verdict.failure_signature is None
    assert verdict.evidence == "exit 0"


def test_timeout_evidence_names_wall_time():
    verdict = evaluate(Attempt("t", 1, None, "", "", 12.3, timed_out=True))
    assert verdict.passed is False
    assert verdict.failure_signature == "timeout"
    assert "12.3s" in verdict.evidence


def test_evidence_is_bounded():
    long_stderr = "\n".join(f"line {i} " + "x" * 500 for i in range(50))
    verdict = evaluate(Attempt("t", 1, 1, "", long_stderr, 0.5))
    assert len(verdict.evidence) <= 1000 + len("exit 1\n")


def test_verdict_serializes_for_results_log():
    verdict = evaluate(Attempt("t", 1, 1, "", "boom\n", 0.5))
    data = verdict.to_dict()
    assert data == {
        "passed": False,
        "failure_signature": "exit_1:boom",
        "evidence": "exit 1\nboom",
        "judged": False,
    }
    assert isinstance(Verdict(**data), Verdict)


# -- evaluate_repro (Day 6: PatchPilot reproduction checks) ---------------

import pytest

from loop_harness.evaluator import evaluate_repro

SIG = "ValueError: math domain error"


def test_repro_pass_needs_signature_in_output():
    attempt = Attempt("t", 1, 1, "", "Traceback\nValueError: math domain error\n", 0.5)
    verdict = evaluate_repro(attempt, SIG)
    assert verdict.passed is True
    assert verdict.failure_signature is None
    assert "reproduced" in verdict.evidence


def test_repro_clean_exit_without_signature_is_not_a_pass():
    # A fixed repo exits 0 but shows no error: never a pass.
    attempt = Attempt("t", 1, 0, "ok\n", "", 0.5)
    verdict = evaluate_repro(attempt, SIG)
    assert verdict.passed is False
    assert verdict.failure_signature == "exit_0:repro-not-observed:clean-exit"


def test_repro_other_failure_without_signature():
    attempt = Attempt("t", 1, 1, "", "KeyError: 'x'\n", 0.5)
    verdict = evaluate_repro(attempt, SIG)
    assert verdict.passed is False
    assert verdict.failure_signature == \
        "exit_1:repro-not-observed:executed-no-signature"
    assert "not observed" in verdict.evidence


def test_repro_timeout_and_not_started():
    verdict = evaluate_repro(Attempt("t", 1, None, "", "", 9.0, timed_out=True), SIG)
    assert verdict.failure_signature == "timeout"
    verdict = evaluate_repro(Attempt("t", 1, None, "", "could not start", 0.1), SIG)
    assert verdict.failure_signature == "not_started"


# -- step-count blowup (Day 7, FreeHand 0.9) ---------------------------------

POLL_LINE = "waiting for result...\n"


def test_step_blowup_names_repeated_polling():
    attempt = Attempt("t", 1, 1, POLL_LINE * 25, "", 30.0)
    verdict = evaluate(attempt)
    assert verdict.passed is False
    assert verdict.failure_signature == "step_blowup:waiting for result..."
    assert failure_signature(attempt) == "step_blowup:waiting for result..."


def test_step_blowup_needs_the_threshold():
    attempt = Attempt("t", 1, 1, POLL_LINE * 19, "", 30.0)
    assert failure_signature(attempt) == "exit_1:waiting for result..."


def test_step_blowup_ignores_traceback_frames():
    # A RecursionError repeats the same frame lines hundreds of times;
    # that is recursion, not a polling loop, and keeps its own signature.
    frames = ("  File \"/x/f.py\", line 3, in f\n    return f()\n") * 25
    stderr = "Traceback (most recent call last):\n" + frames + \
        "RecursionError: maximum recursion depth exceeded\n"
    attempt = Attempt("t", 1, 1, "", stderr, 0.5)
    assert failure_signature(attempt) == \
        "exit_1:recursionerror: maximum recursion depth exceeded"


def test_step_blowup_on_timeout():
    attempt = Attempt("t", 1, None, POLL_LINE * 40, "", 30.0, timed_out=True)
    assert failure_signature(attempt) == "step_blowup:waiting for result..."


def test_step_blowup_pass_is_still_a_pass():
    # A passing attempt that happens to repeat a line is a pass.
    verdict = evaluate(Attempt("t", 1, 0, POLL_LINE * 25, "", 0.5))
    assert verdict.passed is True
    assert verdict.failure_signature is None


def test_repro_step_blowup_without_signature():
    attempt = Attempt("t", 1, 1, POLL_LINE * 30, "", 30.0)
    verdict = evaluate_repro(attempt, SIG)
    assert verdict.passed is False
    assert verdict.failure_signature == "step_blowup:waiting for result..."


@pytest.mark.parametrize("stderr,mode", [
    ("actor command failed: boom", "actor-call-failed"),
    ("actor returned no repro_code", "actor-no-code"),
    ("repro code does not parse: invalid syntax", "actor-invalid-code"),
    ("rejected before execution: repro code contains the expected "
     "error signature literal", "signature-literal"),
    ("Traceback (most recent call last):\nKeyError: 'x'", "wrong-exception"),
])
def test_repro_failure_modes_are_distinct_signatures(stderr, mode):
    # 2026-12-15: these five shapes all hid inside one flat signature.
    verdict = evaluate_repro(Attempt("t", 1, 1, "", stderr, 0.5), SIG)
    assert verdict.failure_signature == f"exit_1:repro-not-observed:{mode}"
