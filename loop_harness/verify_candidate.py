"""Verify a sourced candidate task in Docker confinement.

Runs the candidate's recorded repro at base_commit (signature must
appear) and at fix_commit (signature must not appear), using the
same run_repro confinement as scored attempts. With --repro-b64, runs
only base_commit with the supplied script instead: the difficulty
probe path, where a model-written repro is checked against the
signature. Candidate JSON is base64-carried as a workflow input, so
unverified candidates never need to land in a frozen task set first.

Exit 0: verified (or probe reproduced). 1: not verified / not
reproduced. 2: check itself failed. Writes result.json + logs.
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

from .patchpilot import PatchPilotTask, ReproError, run_repro

REQUIRED = ("id", "owner", "repo", "number", "base_commit",
            "fix_commit", "fix_pr", "error_signature", "repro_code")


def _entry(candidate: dict) -> PatchPilotTask:
    missing = [f for f in REQUIRED if f not in candidate]
    if missing:
        raise ValueError(f"candidate missing fields: {missing}")
    return PatchPilotTask(
        id=candidate["id"], owner=candidate["owner"],
        repo=candidate["repo"], number=candidate["number"],
        base_commit=candidate["base_commit"],
        fix_commit=candidate["fix_commit"], fix_pr=candidate["fix_pr"],
        error_signature=candidate["error_signature"],
        repro_code=candidate["repro_code"])


def verify(candidate: dict, repro_override: str | None = None,
           run=run_repro) -> dict:
    entry = _entry(candidate)
    if repro_override is not None:
        if entry.error_signature in repro_override:
            return {"candidate_id": entry.id, "mode": "probe",
                    "reproduced": False,
                    "reason": "signature literal in repro code"}
        entry = dataclasses.replace(entry, repro_code=repro_override)
        with tempfile.TemporaryDirectory(prefix="verify-probe-") as wd:
            result = run(entry, wd)
        return {"candidate_id": entry.id, "mode": "probe",
                "reproduced": result.reproduced,
                "exit_code": result.exit_code, "log": result.log}
    with tempfile.TemporaryDirectory(prefix="verify-base-") as wd:
        base = run(entry, wd)
    fix_entry = dataclasses.replace(entry, base_commit=entry.fix_commit)
    with tempfile.TemporaryDirectory(prefix="verify-fix-") as wd:
        fix = run(fix_entry, wd)
    return {
        "candidate_id": entry.id, "mode": "verify",
        "verified": bool(base.reproduced and not fix.reproduced),
        "base_reproduced": base.reproduced,
        "fix_reproduced": fix.reproduced,
        "base_exit_code": base.exit_code,
        "fix_exit_code": fix.exit_code,
        "base_log": base.log, "fix_log": fix.log,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-b64", required=True)
    parser.add_argument("--repro-b64", default=None)
    parser.add_argument("--out", default="verify-result")
    args = parser.parse_args(argv)
    try:
        candidate = json.loads(
            base64.b64decode(args.candidate_b64, validate=True))
        repro = None
        if args.repro_b64:
            repro = base64.b64decode(
                args.repro_b64, validate=True).decode()
            if len(repro) > 8000:
                raise ValueError("repro code over 8000 chars")
    except (binascii.Error, UnicodeDecodeError, ValueError,
            json.JSONDecodeError) as exc:
        print(f"error: bad candidate input: {exc}", file=sys.stderr)
        return 2
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        payload = verify(candidate, repro)
    except (ReproError, ValueError) as exc:
        payload = {"candidate_id": candidate.get("id"),
                   "verified": False, "error": str(exc)}
        (out_dir / "result.json").write_text(
            json.dumps(payload, indent=2) + "\n")
        print(f"error: check failed: {exc}", file=sys.stderr)
        return 2
    (out_dir / "result.json").write_text(
        json.dumps(payload, indent=2) + "\n")
    ok = payload.get("verified", payload.get("reproduced", False))
    print(f"{'VERIFIED' if ok else 'NOT VERIFIED'}: "
          f"{payload['candidate_id']} mode={payload['mode']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
