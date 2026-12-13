"""Rule-proposing judge: turn recorded failures into proposed rules.

Phase 2 (master build prompt 0.8, part 7). The judge watches evaluator
verdicts for failures no live rule covers: a novel failure signature, or
a judged-score case the mechanical checks cannot settle. From each one
it may PROPOSE a new rule: the failure it answers, the evidence behind
it, the exact rule text, and the cases it would have changed.

It proposes only. It can never activate a rule, edit the rulebook, or
judge its own proposals: the only write it makes is ``Rulebook.propose``,
which births a rule in status ``proposed``. The referee (Day 10) disposes
of it and the governor (Day 11) promotes it, or neither happens.

Coverage: a signature is covered when a rule in a live status
(``proposed``, ``probation`` or ``active``) already carries that
signature in its provenance. A proposed rule still covers its signature,
so re-running the judge over the same logs proposes nothing twice; the
rule waits in the book until the referee moves it or rejects it.

Rule text is a mechanical template, never invented content: it names the
recorded signature and prescribes the evidence-first response the
governor already enforces by hand (fetch a new fact before retrying the
same attempt). A judged case gets the confirmation template instead:
a judged verdict must be confirmed before it changes any rule. The
judge drafts the text; the referee decides whether it is a good rule.
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .rulebook import Rulebook

# Statuses in which a rule still counts as covering its signature. A
# rejected or superseded rule no longer covers it: the failure is novel
# again and the judge may propose a fresh rule for it.
LIVE_STATUSES = ("proposed", "probation", "active")

_RULE_TEXT_MECHANICAL = (
    "When a task fails with `{signature}`, do not retry the same attempt: "
    "fetch a new fact from reality about the failure before any further attempt."
)
_RULE_TEXT_JUDGED = (
    "A verdict judged as `{signature}` must be confirmed by a mechanical "
    "check or a human before it changes any rule or promotion."
)


@dataclass
class NovelFailure:
    """One failure signature no live rule covers, with its cases."""

    failure_signature: str
    count: int
    judged: bool
    tasks: list[str]
    cases: list[dict]
    evidence: str

    def to_dict(self) -> dict:
        return {
            "failure_signature": self.failure_signature,
            "count": self.count,
            "judged": self.judged,
            "tasks": self.tasks,
            "cases": self.cases,
            "evidence": self.evidence,
        }


def _slug(signature: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", signature).strip("-").lower()
    return slug or "unknown"


def rule_id_for(signature: str) -> str:
    """Deterministic rule id for a signature, so re-runs find the same id."""
    return f"rule-{_slug(signature)}"


def rule_text_for(signature: str, judged: bool) -> str:
    """The mechanical rule text for a novel failure. Template, not invention."""
    template = _RULE_TEXT_JUDGED if judged else _RULE_TEXT_MECHANICAL
    return template.format(signature=signature)


def load_verdicts(run_dirs: list[str | Path]) -> list[dict]:
    """Read the verdict rows (results.jsonl) out of one or more run dirs.

    A row is a result row as written by ``results.append_result``; the
    judge reads ``passed``, ``failure_signature``, ``evidence`` and
    ``judged`` from it, plus the run/task/attempt ids for the case list.
    Missing or unreadable files are skipped, never invented.
    """
    rows: list[dict] = []
    for run_dir in run_dirs:
        results_file = Path(run_dir) / "results.jsonl"
        if not results_file.exists():
            continue
        for line in results_file.read_text().splitlines():
            if not line.strip():
                continue
            rows.append(json.loads(line))
    return rows


def covered_signatures(rulebook: Rulebook) -> dict[str, str]:
    """failure_signature -> rule id, for every rule in a live status.

    Only each rule's latest entry counts: a rule rejected after being
    proposed no longer covers its signature.
    """
    covered: dict[str, str] = {}
    latest: dict[str, object] = {}
    for entry in rulebook.entries():
        latest[entry.rule_id] = entry
    for entry in latest.values():
        if entry.status not in LIVE_STATUSES:
            continue
        signature = entry.provenance.get("failure_signature")
        if isinstance(signature, str):
            covered.setdefault(signature, entry.rule_id)
    return covered


def novel_failures(rows: list[dict], rulebook: Rulebook,
                   include_judged: bool = True) -> list[NovelFailure]:
    """Group failed rows by signature and keep only the uncovered ones.

    Passing rows carry no signature and are ignored. A failed row with no
    signature cannot name a rule, so it is ignored too. A signature is
    novel when no live rule carries it; judged and mechanical rows with
    the same signature group together, and the group is judged when any
    of its rows was judged.
    """
    covered = covered_signatures(rulebook)
    grouped: dict[str, dict] = {}
    for row in rows:
        if row.get("passed"):
            continue
        if row.get("judged") and not include_judged:
            continue  # experiments 5-6 learn from mechanical failures only
        signature = row.get("failure_signature")
        if not isinstance(signature, str) or not signature:
            continue
        if signature in covered:
            continue
        group = grouped.setdefault(signature, {"cases": [], "judged": False})
        group["cases"].append(
            {
                "run_id": row.get("run_id"),
                "task_id": row.get("task_id"),
                "attempt_no": row.get("attempt_no"),
            }
        )
        if row.get("judged"):
            group["judged"] = True
        if "evidence" not in group:
            group["evidence"] = row.get("evidence") or ""
    failures = [
        NovelFailure(
            failure_signature=signature,
            count=len(group["cases"]),
            judged=group["judged"],
            tasks=sorted({c["task_id"] for c in group["cases"] if c["task_id"]}),
            cases=group["cases"],
            evidence=group["evidence"],
        )
        for signature, group in grouped.items()
    ]
    return sorted(failures, key=lambda f: f.failure_signature)


def review(rulebook: Rulebook, rows: list[dict],
           include_judged: bool = True) -> list[dict]:
    """Propose one rule per novel failure and report what happened.

    Returns one report entry per signature found in the rows, in
    signature order: ``proposed`` (with the new rule id and the cases the
    rule would have changed) or ``already-covered`` (with the covering
    rule id). A proposal's provenance source names the runs its own cases
    came from. The judge writes nothing else to the rulebook.
    """
    if not include_judged:
        rows = [r for r in rows if not r.get("judged")]
    covered = covered_signatures(rulebook)
    report: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        if row.get("passed"):
            continue
        signature = row.get("failure_signature")
        if not isinstance(signature, str) or not signature or signature in seen:
            continue
        seen.add(signature)
        cases = [
            {
                "run_id": r.get("run_id"),
                "task_id": r.get("task_id"),
                "attempt_no": r.get("attempt_no"),
            }
            for r in rows
            if not r.get("passed") and r.get("failure_signature") == signature
        ]
        if signature in covered:
            report.append(
                {
                    "failure_signature": signature,
                    "status": "already-covered",
                    "rule_id": covered[signature],
                    "cases": cases,
                }
            )
            continue
        judged = any(
            r.get("judged")
            for r in rows
            if not r.get("passed") and r.get("failure_signature") == signature
        )
        evidence = next(
            (r.get("evidence") or "" for r in rows if r.get("failure_signature") == signature),
            "",
        )
        case_runs = sorted({c["run_id"] for c in cases if c["run_id"]})
        entry = rulebook.propose(
            rule_id_for(signature),
            rule_text_for(signature, judged),
            {
                "failure_signature": signature,
                "evidence": evidence,
                "source": "judge:" + ",".join(case_runs),
            },
        )
        report.append(
            {
                "failure_signature": signature,
                "status": "proposed",
                "rule_id": entry.rule_id,
                "text": entry.text,
                "cases": cases,
            }
        )
    return sorted(report, key=lambda r: r["failure_signature"])


def main(argv: list[str] | None = None) -> int:
    """CLI: propose rules from recorded runs into the rulebook.

    ``python -m loop_harness.judge [--runs runs] [--rulebook rulebook.jsonl]
    [--run <run-id> ...]``. With no ``--run`` every run dir under
    ``--runs`` is read. Prints a JSON report; exit 0.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", default="runs", help="directory of run dirs")
    parser.add_argument("--rulebook", default="rulebook.jsonl",
                        help="rulebook file to propose into")
    parser.add_argument("--run", dest="runs_selected", action="append", default=[],
                        help="one run id to read (repeatable; default: all runs)")
    args = parser.parse_args(argv)

    runs_base = Path(args.runs)
    if args.runs_selected:
        run_dirs = [runs_base / run_id for run_id in args.runs_selected]
    else:
        run_dirs = sorted(p for p in runs_base.iterdir() if p.is_dir()) if runs_base.exists() else []
    rows = load_verdicts(run_dirs)
    book = Rulebook(args.rulebook)
    report = review(book, rows)
    print(json.dumps({"runs_read": len(run_dirs), "rows": len(rows), "proposals": report}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
