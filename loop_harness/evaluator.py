"""Evaluator: score one attempt against the task's own reality.

Mechanical scoring only for now: exit code 0 passes, anything else fails.
LLM judgment is allowed later only where no mechanical check exists, and
those scores will be flagged as judged, never mixed silently with
mechanical scores.

Output is a verdict record: pass or fail, the evidence behind it, and a
failure signature, a normalized fingerprint of how it failed. The signature
is what the governor's stop rule compares (Day 5): the same signature twice
in a row means stop. So a signature must be stable for the same failure
across runs (volatile bits like temp-dir paths and hex addresses are
stripped) and distinct for genuinely different failures (the exit code and
the last error line are kept).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .actor import Attempt

MAX_EVIDENCE_CHARS = 1000
MAX_SIGNATURE_CHARS = 200

# Step-count blowup (Day 7, FreeHand 0.9): one line repeating this often
# in a single attempt's output is a polling loop, not a varied failure.
# Twenty is a heuristic: a real traceback never repeats one non-frame
# line twenty times, a polling loop repeats its line hundreds of times.
STEP_BLOWUP_REPEAT_THRESHOLD = 20

# Volatile bits stripped from a signature so the same failure fingerprints
# the same way on every run.
_TMPDIR_RE = re.compile(r"(?:/tmp/)?loop-harness-[A-Za-z0-9_-]+")
_HEXADDR_RE = re.compile(r"0x[0-9a-fA-F]+")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Verdict:
    """The evaluator's verdict on one attempt.

    `failure_signature` is None on a pass. `judged` is False for mechanical
    scores; a judged score must set it True and say so everywhere it appears.
    """

    passed: bool
    failure_signature: str | None
    evidence: str
    judged: bool = False

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "failure_signature": self.failure_signature,
            "evidence": self.evidence,
            "judged": self.judged,
        }


def _last_error_line(attempt: Attempt) -> str:
    """Last non-empty line of stderr, else stdout, else empty."""
    for stream in (attempt.stderr, attempt.stdout):
        lines = [line.strip() for line in stream.splitlines() if line.strip()]
        if lines:
            return lines[-1]
    return ""


def normalize_signature_line(line: str) -> str:
    """Normalize one error line into a stable signature fragment."""
    line = _TMPDIR_RE.sub("<workdir>", line)
    line = _HEXADDR_RE.sub("0x…", line)
    line = _WHITESPACE_RE.sub(" ", line).strip().lower()
    return line[:MAX_SIGNATURE_CHARS]


def _strip_tracebacks(text: str) -> list[str]:
    """Drop traceback blocks from output lines before counting repeats.

    A RecursionError repeats the same frame lines hundreds of times; that
    is recursion, not polling, and must keep its own exit-code signature.
    A traceback block runs from its header to the first non-indented line
    after the frames (the exception line, which is kept: it occurs once).
    """
    kept: list[str] = []
    in_traceback = False
    for line in text.splitlines():
        if line.startswith("Traceback (most recent call last):"):
            in_traceback = True
            continue
        if in_traceback:
            if line.startswith((" ", "\t")):
                continue
            in_traceback = False
        kept.append(line)
    return kept


def step_blowup_signature(stdout: str, stderr: str) -> str | None:
    """`step_blowup:<line>` when one line repeats past the threshold.

    The FreeHand polling shape (0.9): many steps, no state change toward
    the goal, named in the verdict record instead of hiding inside a cost
    number. Traceback frames are stripped first, so a RecursionError is
    not misread as a polling loop. None when no line repeats that often.
    """
    lines = [
        normalize_signature_line(line)
        for line in _strip_tracebacks(stdout + "\n" + stderr)
    ]
    lines = [line for line in lines if line]
    if not lines:
        return None
    line, count = Counter(lines).most_common(1)[0]
    if count >= STEP_BLOWUP_REPEAT_THRESHOLD:
        return f"step_blowup:{line}"
    return None


def failure_signature(attempt: Attempt) -> str | None:
    """Fingerprint of how an attempt failed. None when it passed."""
    if attempt.timed_out:
        return step_blowup_signature(attempt.stdout, attempt.stderr) or "timeout"
    if attempt.exit_code is None:
        return "not_started"
    if attempt.exit_code == 0:
        return None
    line = normalize_signature_line(_last_error_line(attempt))
    return (
        step_blowup_signature(attempt.stdout, attempt.stderr)
        or f"exit_{attempt.exit_code}:{line or 'no-output'}"
    )


def _evidence_tail(text: str) -> str:
    """Last few lines of a stream, bounded so logs stay small."""
    lines = [line for line in text.splitlines() if line.strip()]
    tail = "\n".join(lines[-5:])
    if len(tail) > MAX_EVIDENCE_CHARS:
        tail = tail[-MAX_EVIDENCE_CHARS:]
    return tail


def evaluate(attempt: Attempt) -> Verdict:
    """Score one attempt mechanically. Never invents a pass."""
    if attempt.timed_out:
        return Verdict(
            passed=False,
            failure_signature="timeout",
            evidence=f"timed out after {attempt.wall_time_s:.1f}s",
        )
    if attempt.exit_code is None:
        evidence = _evidence_tail(attempt.stderr) or "command could not start"
        return Verdict(passed=False, failure_signature="not_started", evidence=evidence)
    if attempt.exit_code == 0:
        return Verdict(passed=True, failure_signature=None, evidence="exit 0")
    evidence = _evidence_tail(attempt.stderr) or _evidence_tail(attempt.stdout)
    evidence = f"exit {attempt.exit_code}" + (f"\n{evidence}" if evidence else " (no output)")
    return Verdict(
        passed=False,
        failure_signature=failure_signature(attempt),
        evidence=evidence,
    )


def evaluate_repro(attempt: Attempt, error_signature: str) -> Verdict:
    """Score a PatchPilot reproduction attempt.

    A pass needs more than exit 0: the recorded error signature must appear
    in the attempt output, because that is what "the bug reproduced" means.
    The check script exits 0 exactly when it saw the signature, so in the
    normal path this agrees with `evaluate`; this is the independent check
    that the Docker reproduction really happened, not just a clean exit.
    A signature that never appears fails as `repro-not-observed`, even on
    exit 0, so a fixed repo or a swallowed error can never score a pass.
    The signature carries a failure-mode suffix (2026-12-15 evidence: one
    flat signature collapsed actor no-code, invalid code, signature-literal
    rejection, call failure, wrong-exception and clean execution into one
    bucket, flattening the stop rule, judge and probation). Modes are
    mechanical, from markers the actor/executor already record.
    """
    if attempt.timed_out:
        return Verdict(
            passed=False,
            failure_signature="timeout",
            evidence=f"timed out after {attempt.wall_time_s:.1f}s",
        )
    if attempt.exit_code is None:
        evidence = _evidence_tail(attempt.stderr) or "command could not start"
        return Verdict(passed=False, failure_signature="not_started", evidence=evidence)
    combined = attempt.stdout + "\n" + attempt.stderr
    if error_signature in combined:
        return Verdict(
            passed=True,
            failure_signature=None,
            evidence=f"reproduced: {error_signature}",
        )
    evidence = _evidence_tail(attempt.stderr) or _evidence_tail(attempt.stdout)
    evidence = (
        f"exit {attempt.exit_code}: expected error signature not observed"
        + (f"\n{evidence}" if evidence else "")
    )
    return Verdict(
        passed=False,
        failure_signature=(
            step_blowup_signature(attempt.stdout, attempt.stderr)
            or f"exit_{attempt.exit_code}:repro-not-observed:"
               f"{_repro_failure_mode(attempt)}"
        ),
        evidence=evidence,
    )


def _repro_failure_mode(attempt: Attempt) -> str:
    """Which distinct failure hid inside repro-not-observed. Mechanical."""
    err = attempt.stderr
    if "actor command failed" in err:
        return "actor-call-failed"
    if "actor returned no repro_code" in err:
        return "actor-no-code"
    if "repro code does not parse" in err or "repro_code over" in err:
        return "actor-invalid-code"
    if "contains the expected error signature literal" in err:
        return "signature-literal"
    if "Traceback (most recent call last)" in err:
        return "wrong-exception"
    if attempt.exit_code == 0:
        return "clean-exit"
    return "executed-no-signature"
