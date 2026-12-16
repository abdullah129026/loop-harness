"""Rule learning for one run: judge, referee (or not), probation.

Phase 2 (master build prompt 0.8, Day 12). Experiments 5-7 run the
governed loop with rule learning on. After the run's attempts are
scored, this module feeds the run's recorded failures through the
layer the earlier days built:

1. The judge proposes one rule per novel failure signature
   (mechanical failures only, unless ``judged_rule_learning`` is on:
   experiment 7).
2. With the referee on (experiments 6-7), each proposal faces the
   third referee against the active rulebook and the ladder; cleared
   and passage rules move to probation, rejected rules stop,
   escalations stay proposed for the human. With the referee off
   (experiment 5) proposals move straight to probation: rules activate
   after probation only, and the report records that no verdict exists
   rather than inventing one. That absence is exactly what 5 vs 6
   prices.
3. Probation replays each probation rule against the past-case
   library; the governor promotes or rejects from the replay numbers.

Isolation: each run learns into its own copy of the rule logs
(``rulebook.jsonl``, ``referee.jsonl``, ``probation.jsonl``,
``ladder.jsonl`` inside the run dir), seeded from the committed logs.
Experiments being compared must start from the same rulebook state;
letting experiment 5's learning mutate the book experiment 6 starts
from would contaminate the comparison. The starting state (entry
count, head hash, rules by status, seed file hashes) is recorded in
``rule_learning.json`` in the run dir, with every proposal, verdict,
probation result and final status, so the run's learning is
reproducible from its own record. The committed rulebook is never
written by an experiment run.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from . import judge, probation, referee
from .model_referee import CommandJudgedReferee
from .governor import Governor
from .ladder import Ladder
from .probation import ProbationStore, load_library
from .referee import VerdictStore
from .rulebook import Rulebook

SEED_FILES = ("rulebook.jsonl", "referee.jsonl", "probation.jsonl",
              "ladder.jsonl")


def _sha256(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rules_by_status(book: Rulebook) -> dict[str, list[str]]:
    latest: dict[str, object] = {}
    for entry in book.entries():
        latest[entry.rule_id] = entry
    by_status: dict[str, list[str]] = {}
    for entry in latest.values():
        by_status.setdefault(entry.status, []).append(entry.rule_id)
    return {status: sorted(ids) for status, ids in sorted(by_status.items())}


def run_rule_learning(run_dir: str | Path, config: dict,
                      seed_dir: str | Path = ".",
                      library_dirs: list[str | Path] | None = None,
                      budget_remaining=None) -> dict:
    """Run judge -> referee/skip -> probation for one finished run.

    ``seed_dir`` holds the committed rule logs to copy in as the
    starting state. ``library_dirs`` are the run dirs forming the
    past-case library for probation replay; default is the run itself
    plus every sibling run dir, in name order. Returns the report,
    also written to ``<run_dir>/rule_learning.json``.
    """
    run_dir = Path(run_dir)
    seed_dir = Path(seed_dir)
    for name in SEED_FILES:
        seed = seed_dir / name
        target = run_dir / name
        if seed.exists() and not target.exists():
            shutil.copyfile(seed, target)

    book = Rulebook(run_dir / "rulebook.jsonl")
    entries = book.entries()
    starting_state = {
        "seed_dir": str(seed_dir),
        "seed_sha256": {name: _sha256(seed_dir / name) for name in SEED_FILES},
        "rulebook_entries": len(entries),
        "rulebook_head": entries[-1].entry_hash if entries else None,
        "rules_by_status": _rules_by_status(book),
    }

    rows = judge.load_verdicts([run_dir])
    # Actor proposals (model actor, recorded per failed task) enter the
    # book first, with their structured claim for the referee's
    # mechanical checks. The judge then covers any novel signature the
    # actor did not propose on; covered signatures propose nothing twice.
    actor_proposals: list[dict] = []
    proposals_file = run_dir / "actor_proposals.jsonl"
    if proposals_file.exists():
        for line in proposals_file.read_text().splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            rule_id = "actor-" + judge.rule_id_for(
                f"{raw.get('task_id')}-{raw.get('failure_signature')}"
            )[len("rule-"):]
            if book.current(rule_id) is not None:
                actor_proposals.append({
                    "failure_signature": raw.get("failure_signature"),
                    "status": "already-covered", "rule_id": rule_id,
                    "source": "actor", "cases": []})
                continue
            provenance = {
                "failure_signature": raw.get("failure_signature"),
                "evidence": raw.get("evidence") or "",
                "source": f"actor:{run_dir.name}",
            }
            if isinstance(raw.get("claim"), dict):
                provenance["claim"] = raw["claim"]
            entry = book.propose(rule_id, raw["rule_text"], provenance)
            actor_proposals.append({
                "failure_signature": raw.get("failure_signature"),
                "status": "proposed", "rule_id": entry.rule_id,
                "text": entry.text, "source": "actor",
                "task_id": raw.get("task_id"),
                "tokens": raw.get("tokens"), "cases": []})
    proposals = actor_proposals + judge.review(
        book, rows,
        include_judged=bool(config.get("judged_rule_learning", False)))
    proposed_ids = [p["rule_id"] for p in proposals
                    if p["status"] == "proposed"]

    verdicts: list[dict] = []
    judged_referee = None
    if config.get("referee", False):
        ladder = Ladder(run_dir / "ladder.jsonl")
        store = VerdictStore(run_dir / "referee.jsonl")
        if config.get("referee_command"):
            judged_referee = CommandJudgedReferee(
                config["referee_command"],
                model=config.get("referee_model"),
                budget_remaining=budget_remaining)
        for rule_id in proposed_ids:
            verdicts.append(referee.review(
                book, ladder, store, rule_id,
                judged_referee=judged_referee).to_dict())
    else:
        # Referee off: straight to probation, no verdict record. The
        # transition carries verdict=None; the report says why.
        for rule_id in proposed_ids:
            book.transition(rule_id, "probation", verdict=None)

    if library_dirs is None:
        library_dirs = sorted(
            p for p in run_dir.parent.iterdir() if p.is_dir())
    cases, library_hash = load_library(library_dirs)
    probation_store = ProbationStore(run_dir / "probation.jsonl")
    governor = Governor(config)
    probation_results: list[dict] = []
    for rule_id in proposed_ids:
        current = book.current(rule_id)
        if current is not None and current.status == "probation":
            record = probation.review(
                book, probation_store, cases, library_hash, rule_id,
                governor=governor)
            probation_results.append(record.to_dict())

    final_status = {
        rule_id: (book.current(rule_id).status
                  if book.current(rule_id) else None)
        for rule_id in proposed_ids
    }
    report = {
        "run_id": run_dir.name,
        "experiment": config.get("experiment"),
        "actor_tier": config.get("actor_tier"),
        "rule_learning": True,
        "referee": bool(config.get("referee", False)),
        "judged_referee": (
            {"model": config.get("referee_model"),
             "calls": judged_referee.calls,
             "tokens": judged_referee.total_tokens}
            if judged_referee is not None else None),
        "judged_rule_learning": bool(
            config.get("judged_rule_learning", False)),
        "starting_state": starting_state,
        "rows_read": len(rows),
        "failed_rows": sum(1 for r in rows if not r.get("passed")),
        "judged_failed_rows": sum(
            1 for r in rows if not r.get("passed") and r.get("judged")),
        "proposals": proposals,
        "referee_verdicts": verdicts,
        "probation_results": probation_results,
        "library_cases": len(cases),
        "library_hash": library_hash,
        "final_status": final_status,
        "counts": {
            "proposed": len(proposed_ids),
            "already_covered": sum(
                1 for p in proposals if p["status"] == "already-covered"),
            "referee_cleared": sum(
                1 for v in verdicts if v["verdict"] == "cleared"),
            "referee_passage": sum(
                1 for v in verdicts if v["verdict"] == "passage"),
            "referee_rejected": sum(
                1 for v in verdicts if v["verdict"] == "rejected"),
            "referee_escalated": sum(
                1 for v in verdicts if v["verdict"] == "escalated"),
            "referee_judged": sum(1 for v in verdicts if v["judged"]),
            "judged_referee_tokens": (
                judged_referee.total_tokens if judged_referee else 0),
            "probation_passed": sum(
                1 for r in probation_results if r["outcome"] == "passed"),
            "probation_failed": sum(
                1 for r in probation_results if r["outcome"] == "failed"),
            "probation_inconclusive": sum(
                1 for r in probation_results
                if r["outcome"] == "inconclusive"),
            "activated": sum(
                1 for s in final_status.values() if s == "active"),
            "wrongly_rejected": sum(
                r["wrongly_rejected_count"] for r in probation_results),
        },
    }
    (run_dir / "rule_learning.json").write_text(
        json.dumps(report, indent=2) + "\n")
    return report
