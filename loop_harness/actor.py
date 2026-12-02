"""Actor: attempts one task, produces one attempt.

Day 1 placeholder: executes the task's declared command directly in a fresh
temp dir and returns what happened. The real actor is an LLM agent that
receives a task plus a governor-released memory view and produces code,
commands, and a statement of what it did and why; it lands with the
memory/governor work (Days 4-5). The placeholder keeps the pipeline honest
end to end from Day 1 without pretending to be the agent.
"""

from __future__ import annotations

import subprocess
import tempfile
import time
from dataclasses import dataclass

from .tasks import Task


@dataclass
class Attempt:
    """What one attempt produced. `tokens`/`cost` stay None: no model calls yet."""

    task_id: str
    attempt_no: int
    exit_code: int | None
    stdout: str
    stderr: str
    wall_time_s: float
    timed_out: bool = False
    tokens: int | None = None
    cost_estimated: float | None = None


def attempt(task: Task, attempt_no: int = 1) -> Attempt:
    """Run the task's command once in a fresh empty dir. No network, no secrets."""
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="loop-harness-") as workdir:
            try:
                proc = subprocess.run(
                    task.command,
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=task.timeout_seconds,
                )
                return Attempt(
                    task_id=task.id,
                    attempt_no=attempt_no,
                    exit_code=proc.returncode,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    wall_time_s=time.monotonic() - started,
                )
            except subprocess.TimeoutExpired as exc:
                return Attempt(
                    task_id=task.id,
                    attempt_no=attempt_no,
                    exit_code=None,
                    stdout=exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
                    stderr=exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or ""),
                    wall_time_s=time.monotonic() - started,
                    timed_out=True,
                )
    except OSError as exc:
        # Command itself could not start (e.g. binary missing): a failed attempt.
        return Attempt(
            task_id=task.id,
            attempt_no=attempt_no,
            exit_code=None,
            stdout="",
            stderr=f"could not start command: {exc}",
            wall_time_s=time.monotonic() - started,
        )
