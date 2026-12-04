"""Benchmark runner: one experiment configuration across a frozen task set.

Day 1: single attempt per task (experiment 1, the baseline shape). The
config switches are recorded with every row; they take effect as their
parts land (loop/memory/governor, Days 4-5). The runner never touches the
task set: it only reads it.

Usage:
    python -m loop_harness.runner task_sets/trivial-v1.json [--runs-dir runs]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import actor
from .evaluator import evaluate
from .results import ResultRow, append_result, new_run_id, write_summary
from .tasks import TaskSet, load_task_set

DEFAULT_CONFIG: dict = {
    "experiment": 1,
    "governor": False,
    "memory": False,
    "feedback_loop": False,
    "model": None,
    "max_attempts_per_task": 1,
}


def run_experiment(task_set: TaskSet, config: dict | None = None,
                   runs_dir: str | Path = "runs", run_id: str | None = None
                   ) -> tuple[str, list[ResultRow]]:
    """Run every task once, log each attempt, write the summary. Returns (run_id, rows).

    `run_id` is normally generated; the console passes one in so it can
    register the run as active before the thread starts.
    """
    config = {**DEFAULT_CONFIG, **(config or {})}
    run_id = run_id or new_run_id()
    rows: list[ResultRow] = []
    for task in task_set.tasks:
        att = actor.attempt(task, attempt_no=1)
        verdict = evaluate(att)
        row = ResultRow(
            run_id=run_id,
            task_set_version=task_set.version,
            config=config,
            task_id=task.id,
            attempt_no=1,
            passed=verdict.passed,
            exit_code=att.exit_code,
            wall_time_s=round(att.wall_time_s, 3),
            timed_out=att.timed_out,
            tokens=att.tokens,
            cost_estimated=att.cost_estimated,
            cost_basis="no model calls in Day 1 scaffold" if att.cost_estimated is None else None,
            judged=verdict.judged,
            failure_signature=verdict.failure_signature,
            evidence=verdict.evidence,
        )
        append_result(runs_dir, run_id, row)
        rows.append(row)
    write_summary(runs_dir, run_id, task_set.version, config, rows)
    return run_id, rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one experiment config over a task set.")
    parser.add_argument("task_set", help="Path to a task set JSON file.")
    parser.add_argument("--runs-dir", default="runs", help="Where run output goes.")
    parser.add_argument("--config", default=None,
                        help="Optional JSON file overriding the default config.")
    args = parser.parse_args(argv)
    try:
        task_set = load_task_set(args.task_set)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    config = None
    if args.config:
        try:
            config = json.loads(Path(args.config).read_text())
        except (OSError, json.JSONDecodeError) as exc:
            print(f"error: cannot read config {args.config}: {exc}", file=sys.stderr)
            return 2
    run_id, rows = run_experiment(task_set, config, args.runs_dir)
    passed = sum(1 for r in rows if r.passed)
    print(f"run {run_id}: {passed}/{len(rows)} passed on {task_set.version}")
    print(f"results in {Path(args.runs_dir) / run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
