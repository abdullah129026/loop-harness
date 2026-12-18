"""PatchPilot benchmark set (task set v1) and its Docker reproduction check.

The set is the 10 curated issues from PatchPilot's fixture suite
(`patchpilot/scripts/fixture_issues.json`, verified 2026-11-05: at
`base_commit` the quoted error occurs, at `fix_commit` it does not).
Each entry carries the issue, the base commit (first parent of the fix
merge, so the bug is present), the fix commit, the expected error
signature, and the reproduction snippet that was verified against both
commits. The set is frozen: version `patchpilot-v1`, and once used in a
published run it never changes; new tasks mean a new set version.

The reproduction check runs the repo at `base_commit` inside Docker,
mirroring PatchPilot's own runner (Phase 3, ADR-006): install runs with
the default network so dependencies can be fetched, the repro itself
runs with `--network none`, containers are unprivileged with dropped
capabilities and CPU/memory/pids caps, and the only host path they see
is their own workspace. The image is pinned by digest and pulled fresh
on every run. A task passes only when the recorded error signature
appears in the repro output (see `evaluator.evaluate_repro`).
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .tasks import Task, TaskSet, load_task_set

PATCHPILOT_VERSION = "patchpilot-v1"
EXPECTED_TASKS = 10

# Same image PatchPilot pins (backend/app/config.py): the digest is the
# pin, the registry pull on every run is what makes it fresh.
PYTHON_IMAGE = (
    "python:3.12-slim"
    "@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b"
)
DEPS_DIR = "/work/.deps"
RUN_CPUS = "1"
RUN_MEMORY = "512m"
RUN_PIDS_LIMIT = "64"
MAX_LOG_CHARS = 20000

CLONE_TIMEOUT_S = 300
INSTALL_TIMEOUT_S = 600
REPRO_TIMEOUT_S = 300

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

# Required metadata on every PatchPilot task, in the task set JSON.
META_FIELDS = (
    "owner", "repo", "number", "base_commit", "fix_commit", "fix_pr",
    "error_signature", "repro_code",
)


class ReproError(Exception):
    """The check itself failed (clone, install, or Docker missing).

    Distinct from a failed reproduction: a `ReproError` means the attempt
    never ran, so it must never be scored as a pass or a fail.
    """


@dataclass(frozen=True)
class PatchPilotTask:
    """One benchmark issue, from a task's `meta` dict."""

    id: str
    owner: str
    repo: str
    number: int
    base_commit: str
    fix_commit: str
    fix_pr: int
    error_signature: str
    repro_code: str

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}.git"

    @classmethod
    def from_task(cls, task: Task) -> "PatchPilotTask":
        meta = task.meta
        missing = [f for f in META_FIELDS if f not in meta]
        if missing:
            raise ValueError(
                f"task {task.id!r} is missing PatchPilot metadata: {missing}"
            )
        for field in ("base_commit", "fix_commit"):
            if not isinstance(meta[field], str) or not _SHA_RE.match(meta[field]):
                raise ValueError(
                    f"task {task.id!r}: {field} must be a 40-char commit SHA"
                )
        for field in ("number", "fix_pr"):
            if not isinstance(meta[field], int) or isinstance(meta[field], bool):
                raise ValueError(f"task {task.id!r}: {field} must be an integer")
        for field in ("owner", "repo", "error_signature", "repro_code"):
            if not isinstance(meta[field], str) or not meta[field].strip():
                raise ValueError(f"task {task.id!r}: {field} must be a non-empty string")
        return cls(
            id=task.id,
            owner=meta["owner"],
            repo=meta["repo"],
            number=meta["number"],
            base_commit=meta["base_commit"],
            fix_commit=meta["fix_commit"],
            fix_pr=meta["fix_pr"],
            error_signature=meta["error_signature"],
            repro_code=meta["repro_code"],
        )


def load_patchpilot_set(path: str | Path) -> TaskSet:
    """Load and validate a frozen PatchPilot set. Raises ValueError.

    v1 is pinned exactly (version and 10 tasks). v2 sets
    (patchpilot-v2-*) carry their own count; every task still needs
    full PatchPilot metadata.
    """
    task_set = load_task_set(path)
    if task_set.version == PATCHPILOT_VERSION:
        if len(task_set) != EXPECTED_TASKS:
            raise ValueError(
                f"PatchPilot set must hold {EXPECTED_TASKS} tasks, "
                f"got {len(task_set)}"
            )
    elif not task_set.version.startswith("patchpilot-v2-"):
        raise ValueError(
            f"PatchPilot set must be version {PATCHPILOT_VERSION!r} "
            f"or patchpilot-v2-*, got {task_set.version!r}"
        )
    for task in task_set.tasks:
        PatchPilotTask.from_task(task)
    return task_set


def task_set_path() -> Path:
    """Default location of patchpilot-v1.json, next to this package."""
    return Path(__file__).resolve().parents[1] / "task_sets" / "patchpilot-v1.json"


def reproduced(log: str, error_signature: str) -> bool:
    """True when the recorded error signature appears in the repro output."""
    return error_signature in log


@dataclass(frozen=True)
class ReproResult:
    """Outcome of one Docker reproduction run."""

    reproduced: bool
    exit_code: int | None
    log: str
    timed_out: bool = False

    def to_dict(self) -> dict:
        return {
            "reproduced": self.reproduced,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "log": self.log,
        }


def _truncate(log: str) -> str:
    if len(log) <= MAX_LOG_CHARS:
        return log
    head = MAX_LOG_CHARS // 5
    return log[:head] + "\n[log truncated]\n" + log[-(MAX_LOG_CHARS - head):]


def _run(cmd: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    """One subprocess call, the seam tests stub to avoid git/Docker."""
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=timeout)


def _docker_cmd(workspace: Path, command: list[str], network_off: bool) -> list[str]:
    """A `docker run` with the same confinement as PatchPilot's runner."""
    workspace = workspace.resolve()
    cmd = [
        "docker", "run", "--rm",
        "--cpus", RUN_CPUS,
        "--memory", RUN_MEMORY,
        "--cap-drop", "ALL",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--pids-limit", RUN_PIDS_LIMIT,
        "-v", f"{workspace}:/work:rw",
        "-w", "/work",
        "-e", f"PYTHONPATH={DEPS_DIR}",
        # Repos versioned from VCS metadata cannot detect a version in the
        # slim container (no git binary), so give them a pretend one; the
        # exact value is irrelevant to reproduction.
        "-e", "SETUPTOOLS_SCM_PRETEND_VERSION=0.0.0",
        "-e", "VCS_VERSIONING_PRETEND_VERSION=0.0.0",
    ]
    if network_off:
        cmd += ["--network", "none"]
    cmd += [PYTHON_IMAGE, *command]
    return cmd


def _clone(entry: PatchPilotTask, workdir: Path, run=_run) -> Path:
    """Clone the repo at base_commit. GitHub serves a fetch by full SHA."""
    repo_dir = workdir / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)
    for cmd in (
        ["git", "init", "-q"],
        ["git", "remote", "add", "origin", entry.clone_url],
        ["git", "fetch", "--depth", "1", "origin", entry.base_commit],
        ["git", "checkout", "-q", entry.base_commit],
    ):
        try:
            proc = run(cmd, cwd=repo_dir, timeout=CLONE_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ReproError(f"clone failed at {cmd[1]}: {exc}") from exc
        if proc.returncode != 0:
            raise ReproError(
                f"clone failed at {' '.join(cmd[:2])}: "
                f"{(proc.stderr or proc.stdout or '').strip()[-300:]}"
            )
    return repo_dir


def _install(repo_dir: Path, run=_run) -> None:
    """Install the repo into the workspace (network on, like PatchPilot)."""
    if (repo_dir / "pyproject.toml").exists() or (repo_dir / "setup.py").exists() \
            or (repo_dir / "setup.cfg").exists():
        install_cmd = ["pip", "install", "--target", DEPS_DIR, "."]
        # Deps drift: old pyupgrade (tokenize-rt>=3 era) breaks against
        # current tokenize-rt, which removed the typing aliases it
        # imports (verify gate 2026-12-18: ImportError List). Pin the
        # contemporary major when the repo metadata predates it.
        for meta_name in ("setup.cfg", "pyproject.toml", "setup.py"):
            meta = repo_dir / meta_name
            if meta.exists():
                text = meta.read_text(errors="replace")
                if "tokenize-rt" in text and "tokenize-rt>=5" not in text \
                        and "tokenize-rt>=6" not in text \
                        and "tokenize-rt >=5" not in text \
                        and "tokenize-rt >=6" not in text:
                    install_cmd.append("tokenize-rt<5")
                break
    elif (repo_dir / "requirements.txt").exists():
        install_cmd = ["pip", "install", "-r", "requirements.txt",
                       "--target", DEPS_DIR]
    else:
        return  # nothing installable: the repro runs against stdlib only
    try:
        proc = run(_docker_cmd(repo_dir, install_cmd, network_off=False),
                   cwd=repo_dir, timeout=INSTALL_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReproError(f"install failed: {exc}") from exc
    if proc.returncode != 0:
        raise ReproError(
            "install failed: "
            f"{(proc.stderr or proc.stdout or '').strip()[-300:]}"
        )


def run_repro(entry: PatchPilotTask, workdir: str | Path, run=_run) -> ReproResult:
    """Clone at base_commit, install, run the repro in Docker, check the
    signature. Raises ReproError when the check itself could not run."""
    workdir = Path(workdir)
    repo_dir = _clone(entry, workdir, run)
    _install(repo_dir, run)
    script = repo_dir / "repro.py"
    script.write_text(entry.repro_code)
    try:
        proc = run(_docker_cmd(repo_dir, ["python", "repro.py"], network_off=True),
                   cwd=repo_dir, timeout=REPRO_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        if isinstance(err, bytes):
            err = err.decode(errors="replace")
        log = _truncate(out + err)
        return ReproResult(
            reproduced=reproduced(log, entry.error_signature),
            exit_code=None, log=log, timed_out=True,
        )
    except OSError as exc:
        raise ReproError(f"docker run failed: {exc}") from exc
    log = _truncate(proc.stdout + proc.stderr)
    return ReproResult(
        reproduced=reproduced(log, entry.error_signature),
        exit_code=proc.returncode,
        log=log,
    )
