"""Run one PatchPilot reproduction check, as the task command and as the
GitHub Actions job step.

Usage:
    python -m loop_harness.patchpilot_check --task pyflakes-744 [--out repro-result]

Exit codes: 0 the bug reproduced (the error signature was observed),
1 it did not reproduce, 2 the check itself failed (clone, install, or
Docker missing). The exit code is the task's mechanical result; the
evaluator additionally requires the signature in the log
(`evaluate_repro`), so a clean exit without the signature can never
score a pass. Writes `result.json` and `repro.log` into --out.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import dataclasses
import json
import sys
import tempfile
from pathlib import Path

from .patchpilot import (
    PatchPilotTask,
    ReproError,
    load_patchpilot_set,
    run_repro,
    task_set_path,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run one PatchPilot reproduction check in Docker.")
    parser.add_argument("--task", required=True, help="Task id, e.g. pyflakes-744.")
    parser.add_argument("--set", default=None,
                        help="Task set JSON (default: task_sets/patchpilot-v1.json).")
    parser.add_argument("--out", default="repro-result",
                        help="Directory for result.json and repro.log.")
    parser.add_argument("--repro-b64", default=None,
                        help="Base64 reproduction script from the model "
                             "actor, replacing the recorded one.")
    args = parser.parse_args(argv)
    try:
        task_set = load_patchpilot_set(args.set or task_set_path())
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    task = next((t for t in task_set.tasks if t.id == args.task), None)
    if task is None:
        print(f"error: no task {args.task!r} in {task_set.version}", file=sys.stderr)
        return 2
    entry = PatchPilotTask.from_task(task)
    if args.repro_b64:
        # Model-actor code replaces the recorded reproduction. It runs in
        # the same Docker confinement; the signature-literal guard here is
        # the second line behind the actor interface's own check.
        try:
            code = base64.b64decode(args.repro_b64, validate=True).decode()
        except (binascii.Error, UnicodeDecodeError) as exc:
            print(f"error: --repro-b64 is not valid base64 utf-8: {exc}",
                  file=sys.stderr)
            return 2
        if len(code) > 8000:
            print("error: repro code over 8000 chars", file=sys.stderr)
            return 2
        if entry.error_signature in code:
            out_dir = Path(args.out)
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "repro.log").write_text(
                "rejected before execution: repro code contains the "
                "expected error signature literal\n")
            (out_dir / "result.json").write_text(json.dumps({
                "task_id": entry.id, "owner": entry.owner,
                "repo": entry.repo, "number": entry.number,
                "base_commit": entry.base_commit,
                "error_signature": entry.error_signature,
                "reproduced": False, "exit_code": 1, "timed_out": False,
            }, indent=2) + "\n")
            print(f"NOT REPRODUCED: {entry.error_signature} "
                  "(signature literal in repro code)")
            return 1
        entry = dataclasses.replace(entry, repro_code=code)
    try:
        with tempfile.TemporaryDirectory(prefix="loop-harness-repro-") as workdir:
            result = run_repro(entry, workdir)
    except ReproError as exc:
        print(f"error: check failed: {exc}", file=sys.stderr)
        return 2
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "repro.log").write_text(result.log)
    payload = {
        "task_id": entry.id,
        "owner": entry.owner,
        "repo": entry.repo,
        "number": entry.number,
        "base_commit": entry.base_commit,
        "error_signature": entry.error_signature,
        "reproduced": result.reproduced,
        "exit_code": result.exit_code,
        "timed_out": result.timed_out,
    }
    (out_dir / "result.json").write_text(json.dumps(payload, indent=2) + "\n")
    if result.reproduced:
        print(f"REPRODUCED: {entry.error_signature}")
        return 0
    print(f"NOT REPRODUCED: {entry.error_signature} "
          f"(exit {result.exit_code}, "
          f"{'timed out' if result.timed_out else 'no match in repro output'})")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
