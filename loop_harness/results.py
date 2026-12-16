"""Results logging: every run writes its rows, then a summary.

A run lives in `runs/<run-id>/`:
- `results.jsonl`: one JSON row per task attempt, appended as it happens.
- `summary.json`: the headline numbers for the run, written when it ends.

No invented numbers: `tokens` and `cost_estimated` are null until a model
call exists, and a cost estimate always names its basis in `cost_basis`.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class ResultRow:
    run_id: str
    task_set_version: str
    config: dict
    task_id: str
    attempt_no: int
    passed: bool
    exit_code: int | None
    wall_time_s: float
    timed_out: bool
    tokens: int | None = None
    cost_estimated: float | None = None
    cost_basis: str | None = None
    judged: bool = False
    failure_signature: str | None = None
    evidence: str | None = None
    memory_seen: int = 0
    meter_seen: bool = False
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


def run_dir(base: str | Path, run_id: str) -> Path:
    path = Path(base) / run_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def append_result(base: str | Path, run_id: str, row: ResultRow) -> Path:
    """Append one result row. Returns the results file path."""
    directory = run_dir(base, run_id)
    results_file = directory / "results.jsonl"
    with results_file.open("a") as f:
        f.write(json.dumps(asdict(row)) + "\n")
    return results_file


def write_summary(base: str | Path, run_id: str, task_set_version: str, config: dict,
                  rows: list[ResultRow], *, stop_rule_firings: int = 0,
                  promotions: int = 0,
                  rule_learning: dict | None = None,
                  tasks_total: int | None = None,
                  actor_proposal_tokens: int = 0,
                  judged_referee_tokens: int = 0,
                  stopped_reason: str | None = None) -> Path:
    """Write summary.json: score, attempts, tokens, time, cost. Returns its path.

    Score is per task (a task passes if any of its attempts passed), not per
    row: a loop run has more rows than tasks, and counting rows would let
    retries inflate the denominator.
    """
    task_ids = {r.task_id for r in rows}
    passed_tasks = {r.task_id for r in rows if r.passed}
    passed = len(passed_tasks)
    total_time = round(sum(r.wall_time_s for r in rows), 3)
    total_tokens = sum(r.tokens for r in rows if r.tokens is not None)
    total_cost = sum(r.cost_estimated for r in rows if r.cost_estimated is not None)
    # Denominator is the whole task set when the runner says so: a run
    # stopped early by its whole-run budget must not shrink the score.
    denominator = tasks_total if tasks_total is not None else len(task_ids)
    summary = {
        "run_id": run_id,
        "task_set_version": task_set_version,
        "config": config,
        "tasks": denominator,
        "tasks_attempted": len(task_ids),
        "passed": passed,
        "score": f"{passed}/{denominator}" if denominator else "0/0",
        "attempts": len(rows),
        # Whole-run token accounting (model actor): attempt tokens plus
        # rule-proposal tokens, against the configured cap. Nulls when
        # no model call happened.
        "actor_proposal_tokens": actor_proposal_tokens or None,
        "judged_referee_tokens": judged_referee_tokens or None,
        "whole_run_tokens": (
            total_tokens + actor_proposal_tokens + judged_referee_tokens
            if any(r.tokens is not None for r in rows)
            or actor_proposal_tokens or judged_referee_tokens
            else None),
        "max_tokens_per_run": config.get("max_tokens_per_run"),
        "stopped_reason": stopped_reason,
        "stop_rule_firings": stop_rule_firings,
        "promotions": promotions,
        # Day 12: rule-learning counts for experiments 5-7, null when the
        # switch was off. Full record in rule_learning.json in the run dir.
        "rule_learning": rule_learning,
        "total_wall_time_s": total_time,
        "total_tokens": total_tokens if any(r.tokens is not None for r in rows) else None,
        "total_cost_estimated": total_cost if any(r.cost_estimated is not None for r in rows) else None,
        "cost_basis": next((r.cost_basis for r in rows if r.cost_basis), None),
    }
    directory = run_dir(base, run_id)
    summary_file = directory / "summary.json"
    summary_file.write_text(json.dumps(summary, indent=2) + "\n")
    return summary_file


def read_results(base: str | Path, run_id: str) -> list[dict]:
    """Read back a run's rows (used by tests and, from Day 3, the console)."""
    results_file = Path(base) / run_id / "results.jsonl"
    if not results_file.exists():
        return []
    return [json.loads(line) for line in results_file.read_text().splitlines() if line.strip()]
