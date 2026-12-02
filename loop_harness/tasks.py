"""Task interface: one task, one frozen task set.

A task is the smallest unit the harness measures. Day 1 tasks are plain
shell commands run in a fresh temp dir; the Docker-based PatchPilot
reproduction tasks plug into this same interface on Day 6.

A task set, once used in a published run, never changes. New tasks mean a
new set version.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class Task:
    """One measurable task.

    `command` is argv, run in a fresh empty temp dir. The task passes when
    the command exits 0 (the mechanical check; the evaluator module that
    owns scoring lands Day 2).
    """

    id: str
    description: str
    command: list[str]
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS

    def check(self, exit_code: int) -> bool:
        """Mechanical pass/fail: exit code 0 passes. Moved to the evaluator Day 2."""
        return exit_code == 0


@dataclass(frozen=True)
class TaskSet:
    """A versioned, frozen collection of tasks."""

    version: str
    tasks: list[Task] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.tasks)


def load_task_set(path: str | Path) -> TaskSet:
    """Load and validate a task set JSON file. Raises ValueError on bad input."""
    path = Path(path)
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read task set {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"task set {path} must be a JSON object")
    version = raw.get("version")
    if not isinstance(version, str) or not version:
        raise ValueError(f"task set {path} needs a non-empty string 'version'")
    raw_tasks = raw.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError(f"task set {path} needs a non-empty 'tasks' list")
    tasks = []
    seen: set[str] = set()
    for i, item in enumerate(raw_tasks):
        if not isinstance(item, dict):
            raise ValueError(f"task set {path}: task {i} must be an object")
        task_id = item.get("id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"task set {path}: task {i} needs a non-empty string 'id'")
        if task_id in seen:
            raise ValueError(f"task set {path}: duplicate task id {task_id!r}")
        seen.add(task_id)
        description = item.get("description")
        if not isinstance(description, str) or not description:
            raise ValueError(f"task set {path}: task {task_id!r} needs a 'description'")
        command = item.get("command")
        if not isinstance(command, list) or not command or not all(
            isinstance(part, str) for part in command
        ):
            raise ValueError(
                f"task set {path}: task {task_id!r} needs a non-empty 'command' list of strings"
            )
        timeout = item.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
        if not isinstance(timeout, int) or timeout <= 0:
            raise ValueError(
                f"task set {path}: task {task_id!r} needs a positive int 'timeout_seconds'"
            )
        tasks.append(Task(task_id, description, command, timeout))
    return TaskSet(version=version, tasks=tasks)
