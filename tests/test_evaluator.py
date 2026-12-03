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
