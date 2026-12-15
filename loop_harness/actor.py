"""Actor: attempts one task, produces one attempt.

Day 1 placeholder: executes the task's declared command directly in a fresh
temp dir and returns what happened. Day 4: it receives the governor-released
memory view of earlier attempts on the task and records what it was given.
Day 5 keeps the placeholder: with no model call anywhere in the harness yet,
there is nothing for a real LLM actor to change its mind with, and the
governor's promotion hook waits for an actor that can actually propose. The
placeholder keeps the pipeline honest end to end without pretending to be
the agent.
Day 6: task commands run with the repo root on PYTHONPATH, so a command
that invokes a harness module (`python -m loop_harness.patchpilot_check`)
resolves from the fresh temp dir it runs in.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .tasks import Task

# Repo root (the parent of this package): task commands run in a fresh
# temp dir, so the harness modules must be reachable from there.
_REPO_ROOT = str(Path(__file__).resolve().parents[1])


@dataclass
class Attempt:
    """What one attempt produced. `tokens`/`cost` stay None: no model calls yet.

    `statement` is the actor's own short account of what it did and why;
    on a retry it names the failure it is responding to. `memory_seen` is
    how many released memory entries the actor was given for this attempt:
    the receipt that proves the view actually reached it. `meter_seen` is
    the same receipt for the actor-visible meter (Day 7): True only when
    the meter was actually shown to this attempt.
    """

    task_id: str
    attempt_no: int
    exit_code: int | None
    stdout: str
    stderr: str
    wall_time_s: float
    timed_out: bool = False
    tokens: int | None = None
    cost_estimated: float | None = None
    statement: str = ""
    memory_seen: int = 0
    meter_seen: bool = False
    # Model actor (post Day 13): the generated reproduction script awaiting
    # execution, and the basis for any cost figure. Both None on the
    # placeholder path.
    repro_code: str | None = None
    cost_basis: str | None = None


def _meter_fragment(meter: dict) -> str:
    """One short line of the meter: spend so far against the per-task budget."""
    def _n(value):
        return "—" if value is None else str(value)
    remaining_time = meter["time_remaining_s"]
    return (
        f"meter tokens {_n(meter['tokens_used'])}/{_n(meter['tokens_remaining'])}, "
        f"time {meter['time_used_s']:.1f}s/"
        f"{_n(remaining_time) if remaining_time is None else f'{remaining_time:.1f}s'}, "
        f"cost {_n(meter['cost_used'])}"
    )


def _statement(task: Task, attempt_no: int, memory_view, meter=None) -> str:
    command = " ".join(task.command)
    if attempt_no == 1 or not memory_view:
        text = f"attempt {attempt_no}: ran {command}"
    else:
        last = memory_view[-1]
        text = (
            f"attempt {attempt_no}: retry after {last.failure_signature or 'no failure recorded'}; "
            f"ran {command}"
        )
    if meter is not None:
        text += f"; {_meter_fragment(meter)}"
    return text


def attempt(task: Task, attempt_no: int = 1, memory_view=(),
            meter: dict | None = None) -> Attempt:
    """Run the task's command once in a fresh empty dir. No network, no secrets.

    `memory_view` is the governor-released view of earlier attempts on this
    task (Day 4: a list of MemoryEntry). The placeholder still runs the same
    command: with no LLM yet there is nothing to change its mind, but the
    view is received, counted, and recorded, so the loop plumbing is real
    and the Day 5 actor can act on it. `meter` (Day 7) is the governor's
    spend-so-far reading for this task, shown only when the meter_visible
    switch is on; the attempt records whether it was shown.
    """
    started = time.monotonic()
    view = list(memory_view)
    statement = _statement(task, attempt_no, view, meter)
    base = dict(
        task_id=task.id,
        attempt_no=attempt_no,
        statement=statement,
        memory_seen=len(view),
        meter_seen=meter is not None,
    )
    try:
        with tempfile.TemporaryDirectory(prefix="loop-harness-") as workdir:
            try:
                env = dict(os.environ)
                existing = env.get("PYTHONPATH", "")
                env["PYTHONPATH"] = (
                    _REPO_ROOT + (os.pathsep + existing if existing else "")
                )
                proc = subprocess.run(
                    task.command,
                    cwd=workdir,
                    capture_output=True,
                    text=True,
                    timeout=task.timeout_seconds,
                    env=env,
                )
                return Attempt(
                    **base,
                    exit_code=proc.returncode,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    wall_time_s=time.monotonic() - started,
                )
            except subprocess.TimeoutExpired as exc:
                return Attempt(
                    **base,
                    exit_code=None,
                    stdout=exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
                    stderr=exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or ""),
                    wall_time_s=time.monotonic() - started,
                    timed_out=True,
                )
    except OSError as exc:
        # Command itself could not start (e.g. binary missing): a failed attempt.
        return Attempt(
            **base,
            exit_code=None,
            stdout="",
            stderr=f"could not start command: {exc}",
            wall_time_s=time.monotonic() - started,
        )
