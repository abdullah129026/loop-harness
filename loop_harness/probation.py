"""Probation replay: test a probation rule against past cases before it activates.

Phase 2 (master build prompt 0.8, Day 11). A rule the referee cleared sits
in ``probation``. Before the governor may promote it to ``active`` it is
replayed against the past-case regression library: every scored attempt
from the recorded runs, frozen for the replay by a hash over the exact
cases read, so the result is reproducible and a later library change is
visible as a different hash, never a silently different answer.

The replay is mechanical and the bar is the one the prompt sets:

- The rule must catch the failure it was written for: at least one failed
  case in the library carries its target failure signature.
- It must not reject previously passing work. The tolerance for the cases
  it touches is zero, and wrongly rejected good work is reported as its
  own list and count, never buried in an average.

What "touches" means, exactly, with no guessing at prose: a case is
touched when its failure signature equals the rule's target signature, or
when the rule carries a structured claim whose condition names the case:
``failure:<signature>`` matches that signature, ``task:<task-id>`` matches
that task, and any other condition matches when it appears in the case's
evidence or task id. A touched passing case counts as wrongly rejected
only when the rule is prohibitive (claim polarity -1, or the judge's
"do not retry" template): a rule that prescribes an action does not
reject work that passed without it, a rule that forbids one does.

Three outcomes. ``passed``: target caught, no good work rejected.
``failed``: good work would be rejected. ``inconclusive``: the library
holds no case of the target failure, so the replay cannot say the rule
catches anything; that is not a pass and not a rejection.

The governor is the promotion authority and decides from the numbers,
not the label: passed promotes to ``active``, failed rejects the rule,
inconclusive leaves it in ``probation`` for a library that can judge it.
Records stay separate and in order: proposal, referee verdict, probation
result (this module's append-only, hash-chained ``probation.jsonl``,
written before any status move), then the governor's promotion as the
rulebook transition naming the probation record that caused it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .governor import Governor, resolve_config
from .judge import load_verdicts
from .rulebook import Rulebook, RuleEntry

GENESIS_PREV_HASH = "0" * 64

OUTCOMES = ("passed", "failed", "inconclusive")


def _norm(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text.strip().lower()).strip(" .")


def load_library(run_dirs: list[str | Path]) -> tuple[list[dict], str]:
    """The past-case library: every scored attempt in the given runs.

    Returns the cases in run order and a hash over exactly those cases
    (run, task, attempt, verdict, signature, evidence, judged flag), so a
    probation record names the frozen library it was replayed against.
    """
    cases = load_verdicts(run_dirs)
    canonical = json.dumps(
        [
            {
                "run_id": c.get("run_id"),
                "task_id": c.get("task_id"),
                "attempt_no": c.get("attempt_no"),
                "passed": bool(c.get("passed")),
                "failure_signature": c.get("failure_signature"),
                "evidence": c.get("evidence"),
                "judged": bool(c.get("judged")),
            }
            for c in cases
        ],
        sort_keys=True, separators=(",", ":"),
    )
    return cases, hashlib.sha256(canonical.encode()).hexdigest()


def _case_id(case: dict) -> dict:
    return {
        "run_id": case.get("run_id"),
        "task_id": case.get("task_id"),
        "attempt_no": case.get("attempt_no"),
    }


def _is_prohibitive(entry: RuleEntry) -> bool:
    claim = entry.provenance.get("claim") or {}
    if claim.get("polarity") in (1, -1):
        return claim["polarity"] == -1
    return bool(re.search(r"\b(do not|never|skip)\b", entry.text.lower()))


def _touches(entry: RuleEntry, case: dict) -> bool:
    """Whether the rule's scope covers this case. See the module docstring."""
    signature = entry.provenance.get("failure_signature")
    if signature and case.get("failure_signature") == signature:
        return True
    claim = entry.provenance.get("claim") or {}
    condition = _norm(claim.get("condition"))
    if not condition:
        return False
    if condition.startswith("failure:"):
        return case.get("failure_signature") == condition[len("failure:"):]
    if condition.startswith("task:"):
        return case.get("task_id") == condition[len("task:"):]
    haystack = _norm(f"{case.get('task_id') or ''} {case.get('evidence') or ''}")
    return condition in haystack


def replay(entry: RuleEntry, cases: list[dict]) -> dict:
    """Replay one rule against the library. Pure: reads, decides, writes nothing."""
    signature = entry.provenance.get("failure_signature")
    target_cases = [
        _case_id(c) for c in cases
        if not c.get("passed") and signature
        and c.get("failure_signature") == signature
    ]
    touched = [c for c in cases if _touches(entry, c)]
    wrongly_rejected = [
        _case_id(c) for c in touched
        if c.get("passed") and _is_prohibitive(entry)
    ]
    if wrongly_rejected:
        outcome = "failed"
        reasoning = (
            f"the rule would wrongly reject {len(wrongly_rejected)} "
            "previously passing case(s); the tolerance for touched cases "
            "is zero"
        )
    elif not target_cases:
        outcome = "inconclusive"
        reasoning = (
            f"the library holds no failed case with signature "
            f"{signature!r}, so the replay cannot show the rule catches "
            "the failure it was written for"
        )
    else:
        outcome = "passed"
        reasoning = (
            f"caught {len(target_cases)} recorded case(s) of "
            f"{signature!r} and rejected no passing work"
        )
    return {
        "rule_id": entry.rule_id,
        "outcome": outcome,
        "judged": False,
        "target_signature": signature,
        "target_cases": target_cases,
        "caught": len(target_cases),
        "touched_cases": [_case_id(c) for c in touched],
        "wrongly_rejected": wrongly_rejected,
        "wrongly_rejected_count": len(wrongly_rejected),
        "library_cases": len(cases),
        "reasoning": reasoning,
    }


@dataclass(frozen=True)
class ProbationResult:
    """One immutable probation replay, reproducible from its own record."""

    probation_id: str
    rule_id: str
    rule_entry_hash: str
    outcome: str
    judged: bool
    target_signature: str | None
    target_cases: list
    caught: int
    touched_cases: list
    wrongly_rejected: list
    wrongly_rejected_count: int
    library_cases: int
    library_hash: str
    reasoning: str
    promotion: str | None  # the governor's decision: "active", "rejected", None
    seq: int
    prev_hash: str
    entry_hash: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return {
            "probation_id": self.probation_id,
            "rule_id": self.rule_id,
            "rule_entry_hash": self.rule_entry_hash,
            "outcome": self.outcome,
            "judged": self.judged,
            "target_signature": self.target_signature,
            "target_cases": self.target_cases,
            "caught": self.caught,
            "touched_cases": self.touched_cases,
            "wrongly_rejected": self.wrongly_rejected,
            "wrongly_rejected_count": self.wrongly_rejected_count,
            "library_cases": self.library_cases,
            "library_hash": self.library_hash,
            "reasoning": self.reasoning,
            "promotion": self.promotion,
            "seq": self.seq,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "ProbationResult":
        return cls(
            probation_id=raw["probation_id"], rule_id=raw["rule_id"],
            rule_entry_hash=raw["rule_entry_hash"], outcome=raw["outcome"],
            judged=raw["judged"], target_signature=raw["target_signature"],
            target_cases=raw["target_cases"], caught=raw["caught"],
            touched_cases=raw["touched_cases"],
            wrongly_rejected=raw["wrongly_rejected"],
            wrongly_rejected_count=raw["wrongly_rejected_count"],
            library_cases=raw["library_cases"],
            library_hash=raw["library_hash"], reasoning=raw["reasoning"],
            promotion=raw["promotion"], seq=raw["seq"],
            prev_hash=raw["prev_hash"], entry_hash=raw["entry_hash"],
            timestamp=raw["timestamp"],
        )


def _entry_hash(entry: dict, prev_hash: str) -> str:
    payload = {k: v for k, v in entry.items() if k not in ("entry_hash", "timestamp")}
    payload["prev_hash"] = prev_hash
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class ProbationStore:
    """Append-only probation results, hash-chained. Only ``append`` writes."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._entries: list[ProbationResult] = (
            self.entries() if self.path.exists() else [])

    def __len__(self) -> int:
        return len(self._entries)

    def append(self, **fields) -> ProbationResult:
        seq = len(self._entries) + 1
        prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_PREV_HASH
        entry = ProbationResult(
            probation_id=f"probation-{seq:04d}", seq=seq,
            prev_hash=prev_hash, entry_hash="", **fields,
        )
        body = entry.to_dict()
        entry = ProbationResult.from_dict(
            {**body, "entry_hash": _entry_hash(body, prev_hash)})
        with self.path.open("a") as f:
            f.write(json.dumps(entry.to_dict()) + "\n")
        self._entries.append(entry)
        return entry

    def entries(self) -> list[ProbationResult]:
        """All results in write order, chain-verified on every read."""
        if not self.path.exists():
            return []
        entries: list[ProbationResult] = []
        prev_hash = GENESIS_PREV_HASH
        for line_no, line in enumerate(self.path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                entry = ProbationResult.from_dict(json.loads(line))
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError(
                    f"probation file {self.path}: line {line_no} is not a "
                    "valid result"
                ) from exc
            if entry.seq != len(entries) + 1:
                raise ValueError(
                    f"probation file {self.path}: line {line_no} has seq "
                    f"{entry.seq}, expected {len(entries) + 1} "
                    "(results were deleted or reordered)")
            if entry.prev_hash != prev_hash or \
                    entry.entry_hash != _entry_hash(entry.to_dict(), prev_hash):
                raise ValueError(
                    f"probation file {self.path}: line {line_no} breaks the "
                    "hash chain (a result was edited or removed)")
            entries.append(entry)
            prev_hash = entry.entry_hash
        return entries


def review(rulebook: Rulebook, store: ProbationStore, cases: list[dict],
           library_hash: str, rule_id: str,
           governor: Governor | None = None) -> ProbationResult:
    """Replay one probation rule; log the result; let the governor promote.

    The probation record is written before the status move it causes, so
    the records stay in order. The governor decides from the replay
    numbers: a pass promotes to ``active``, wrongly rejected good work
    rejects the rule, an inconclusive replay moves nothing.
    """
    entry = rulebook.current(rule_id)
    if entry is None:
        raise ValueError(f"unknown rule {rule_id!r}")
    if entry.status != "probation":
        raise ValueError(
            f"rule {rule_id!r} is {entry.status}; probation replay judges "
            "probation rules only")
    governor = governor or Governor(resolve_config({"experiment": 3}))
    result = replay(entry, cases)
    promotion = governor.decide_rule_promotion(result)
    record = store.append(
        rule_id=rule_id,
        rule_entry_hash=entry.entry_hash,
        outcome=result["outcome"],
        judged=result["judged"],
        target_signature=result["target_signature"],
        target_cases=result["target_cases"],
        caught=result["caught"],
        touched_cases=result["touched_cases"],
        wrongly_rejected=result["wrongly_rejected"],
        wrongly_rejected_count=result["wrongly_rejected_count"],
        library_cases=result["library_cases"],
        library_hash=library_hash,
        reasoning=result["reasoning"],
        promotion=promotion,
    )
    if promotion is not None:
        rulebook.transition(rule_id, promotion, verdict=record.probation_id)
    return record


def main(argv: list[str] | None = None) -> int:
    """CLI: replay probation rules against the recorded runs.

    ``python -m loop_harness.probation [--runs runs]
    [--rulebook rulebook.jsonl] [--probation probation.jsonl]
    [--rule <id> ...]``. With no ``--rule`` every probation rule is
    replayed, in book order. Prints a JSON report; exit 0.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", default="runs", help="directory of run dirs")
    parser.add_argument("--rulebook", default="rulebook.jsonl")
    parser.add_argument("--probation", default="probation.jsonl")
    parser.add_argument("--rule", dest="rules", action="append", default=[],
                        help="one probation rule id to replay (repeatable; "
                             "default: all probation rules)")
    args = parser.parse_args(argv)

    runs_base = Path(args.runs)
    run_dirs = (sorted(p for p in runs_base.iterdir() if p.is_dir())
                if runs_base.exists() else [])
    cases, library_hash = load_library(run_dirs)
    book = Rulebook(args.rulebook)
    store = ProbationStore(args.probation)
    if args.rules:
        rule_ids = args.rules
    else:
        latest: dict[str, RuleEntry] = {}
        for entry in book.entries():
            latest[entry.rule_id] = entry
        rule_ids = [e.rule_id for e in latest.values()
                    if e.status == "probation"]
    report = []
    for rule_id in rule_ids:
        record = review(book, store, cases, library_hash, rule_id)
        current = book.current(rule_id)
        report.append({**record.to_dict(),
                       "status_after": current.status if current else None})
    print(json.dumps({
        "library_cases": len(cases),
        "library_hash": library_hash,
        "probation": report,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
