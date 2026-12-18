"""Benchmark runner: one experiment configuration across a frozen task set.

Day 5: the governor is wired in. When the config's governor switch is on,
each failed attempt goes through the governor: budgets (attempts, tokens,
time) and the stop rule (same failure signature twice in a row) decide
whether the loop continues, and a task that passes after a failure gets a
promotion decision. Every task ends with a decision record in
`governor.jsonl`; promotions land in `promotions.jsonl`. With the governor
off, the loop behaves as Day 4 did (retry until pass or the attempt budget
runs out) and no stop rule or promotion applies. The runner never touches
the task set: it only reads it.

Usage:
    python -m loop_harness.runner task_sets/trivial-v1.json [--runs-dir runs]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import actor, model_actor
from .actions import ActionsClient, ActionsError
from .evaluator import evaluate, evaluate_repro
from .governor import (
    DEFAULT_CONFIG,
    Governor,
    TaskDecision,
    append_decision,
    append_promotion,
    resolve_config,
)
from .memory import MemoryStore
from .results import ResultRow, append_result, new_run_id, run_dir, write_summary
from .rule_learning import run_rule_learning
from .rulebook import Rulebook
from .tasks import TaskSet, load_task_set

# Whole-run budget reserves (model actor): an attempt or proposal only
# starts when the remaining budget can plausibly cover prompt plus a
# bounded reply. The cap itself is whole-run only (FreeHand 0.9); these
# reserves stop the run cleanly instead of starting a call it cannot
# finish inside the budget.
ATTEMPT_TOKEN_RESERVE = 800
PROPOSAL_TOKEN_RESERVE = 600


def run_experiment(task_set: TaskSet, config: dict | None = None,
                   runs_dir: str | Path = "runs", run_id: str | None = None,
                   actions_client: ActionsClient | None = None,
                   rule_seed_dir: str | Path = ".",
                   learning_library_dirs: list[str | Path] | None = None
                   ) -> tuple[str, list[ResultRow]]:
    """Run every task, retrying failed ones while the config's loop allows it.

    Returns (run_id, rows). `run_id` is normally generated; the console
    passes one in so it can register the run as active before the thread
    starts. `actions_client` is injectable for tests; when the executor is
    "actions" and none is given, one is built from the environment token.
    With executor "actions", every task must carry PatchPilot reproduction
    metadata; a plain command task under that executor is an error, never
    a silent local run.
    """
    config = resolve_config(config)
    run_id = run_id or new_run_id()
    governor = Governor(config)
    if config["executor"] == "actions":
        for task in task_set.tasks:
            if "error_signature" not in task.meta:
                raise ValueError(
                    f"executor 'actions' cannot run task {task.id!r}: "
                    "no PatchPilot reproduction metadata"
                )
        actions_client = actions_client or ActionsClient.from_env()
        if config.get("task_set_path"):
            actions_client.task_set = config["task_set_path"]
    if config.get("actor_command") and config["executor"] != "actions" \
            and any("error_signature" in task.meta
                    for task in task_set.tasks):
        # Model-written code executes only in the Actions Docker
        # confinement, never as a local subprocess.
        raise ValueError(
            "actor_command on PatchPilot tasks requires executor "
            "'actions': model code never runs locally")
    # Active rules are governor-released learned material for the actor.
    active_rules: list[str] = []
    seed_book = Path(rule_seed_dir) / "rulebook.jsonl"
    if config.get("actor_command") and seed_book.exists():
        active_rules = [e.text for e in Rulebook(seed_book).active_rules()]
    memory = MemoryStore(run_dir(runs_dir, run_id) / "memory.jsonl")
    spent_tokens = 0
    proposal_tokens = 0
    stopped_reason: str | None = None

    def budget_remaining() -> int | None:
        cap = config.get("max_tokens_per_run")
        return None if cap is None else cap - spent_tokens - proposal_tokens
    rows: list[ResultRow] = []
    decisions: list[TaskDecision] = []
    for task in task_set.tasks:
        remaining = budget_remaining()
        if stopped_reason is not None or (
                remaining is not None and remaining < ATTEMPT_TOKEN_RESERVE):
            if stopped_reason is None:
                stopped_reason = "whole_run_token_budget"
            decision = TaskDecision(
                task_id=task.id, outcome="not_run", attempts_used=0,
                stop_rule_fired=False, budget_reason="tokens",
                governor_enabled=governor.enabled, promotion=None)
            append_decision(runs_dir, run_id, decision)
            decisions.append(decision)
            continue
        task_entries = []
        outcome: str | None = None
        stop_rule_fired = False
        budget_reason: str | None = None
        for attempt_no in range(1, config["max_attempts_per_task"] + 1):
            if attempt_no > 1:
                remaining = budget_remaining()
                if remaining is not None \
                        and remaining < ATTEMPT_TOKEN_RESERVE:
                    stopped_reason = "whole_run_token_budget"
                    outcome = "budget_exhausted"
                    budget_reason = "tokens"
                    break
            view = governor.release_view(memory, task.id, attempt_no)
            # The meter is built from this task's entries so far, only
            # when the switch is on; the Actions executor has no actor
            # context to show it to, so its attempts record meter_seen
            # False and the switch state is still on the row's config.
            meter = governor.meter(task_entries)
            att = None
            if config.get("actor_command"):
                try:
                    generated = model_actor.attempt_via_command(
                        config["actor_command"], task, attempt_no,
                        memory_view=view, meter=meter,
                        active_rules=active_rules,
                        model=config.get("model"),
                        token_budget_remaining=budget_remaining())
                except model_actor.ModelActorError as exc:
                    # A provider failure is a failed attempt with the
                    # evidence recorded; a rate limit stops the run
                    # cleanly instead of retrying into the limit.
                    from .actor import Attempt as _Attempt
                    generated = _Attempt(
                        task_id=task.id, attempt_no=attempt_no, exit_code=1,
                        stdout="", stderr=f"actor command failed: {exc}",
                        wall_time_s=0.0,
                        statement=f"attempt {attempt_no}: actor command failed",
                        memory_seen=len(view), meter_seen=meter is not None)
                    if exc.rate_limited:
                        stopped_reason = "actor_rate_limited"
                spent_tokens += generated.tokens or 0
                # Audit record: the exact code the model proposed.
                with (run_dir(runs_dir, run_id)
                      / "actor_attempts.jsonl").open("a") as f:
                    f.write(json.dumps({
                        "task_id": task.id, "attempt_no": attempt_no,
                        "model": config.get("model"),
                        "actor_tier": config.get("actor_tier"),
                        "tokens": generated.tokens,
                        "statement": generated.statement,
                        "repro_code": generated.repro_code,
                    }) + "\n")
                if generated.repro_code:
                    try:
                        executed = actions_client.execute_task(
                            task, run_id, attempt_no, memory_view=view,
                            repro_code=generated.repro_code)
                    except ActionsError as exc:
                        print(f"error: {exc}", file=sys.stderr)
                        raise
                    executed.tokens = generated.tokens
                    executed.cost_estimated = generated.cost_estimated
                    executed.cost_basis = generated.cost_basis
                    executed.statement = generated.statement
                    executed.meter_seen = generated.meter_seen
                    executed.repro_code = generated.repro_code
                    att = executed
                else:
                    att = generated
            elif config["executor"] == "actions":
                try:
                    att = actions_client.execute_task(
                        task, run_id, attempt_no, memory_view=view)
                except ActionsError as exc:
                    print(f"error: {exc}", file=sys.stderr)
                    raise
            else:
                att = actor.attempt(task, attempt_no=attempt_no, memory_view=view,
                                    meter=meter)
            if "error_signature" in task.meta:
                verdict = evaluate_repro(att, task.meta["error_signature"])
            else:
                verdict = evaluate(att)
            entry = memory.append(
                run_id=run_id,
                task_id=task.id,
                attempt_no=attempt_no,
                tried=att.statement,
                evidence=verdict.evidence,
                failure_signature=verdict.failure_signature,
                tokens=att.tokens,
                wall_time_s=round(att.wall_time_s, 3),
                cost_estimated=att.cost_estimated,
            )
            task_entries.append(entry)
            row = ResultRow(
                run_id=run_id,
                task_set_version=task_set.version,
                config=config,
                task_id=task.id,
                attempt_no=attempt_no,
                passed=verdict.passed,
                exit_code=att.exit_code,
                wall_time_s=round(att.wall_time_s, 3),
                timed_out=att.timed_out,
                tokens=att.tokens,
                cost_estimated=att.cost_estimated,
                cost_basis=att.cost_basis or (
                    "no model calls in Day 1 scaffold"
                    if att.cost_estimated is None else None),
                judged=verdict.judged,
                failure_signature=verdict.failure_signature,
                evidence=verdict.evidence,
                memory_seen=att.memory_seen,
                meter_seen=att.meter_seen,
            )
            append_result(runs_dir, run_id, row)
            rows.append(row)
            if stopped_reason is not None and not verdict.passed:
                outcome = "failed"
                break
            if verdict.passed:
                outcome = "passed"
                break
            if not config["feedback_loop"]:
                outcome = "failed"
                break
            if governor.enabled:
                loop = governor.check(task_entries)
                if loop.action == "stop":
                    if loop.reason == "stop_rule":
                        outcome = "stop_rule"
                        stop_rule_fired = True
                    else:
                        outcome = "budget_exhausted"
                        budget_reason = {
                            "budget_attempts": "attempts",
                            "budget_tokens": "tokens",
                            "budget_time": "time",
                        }[loop.reason]
                    break
        else:
            # Ungoverned loop ran out of attempts: the budget, not a
            # decision, ended the task.
            outcome = "budget_exhausted"
            budget_reason = "attempts"
        promotion = (governor.decide_promotion(task.id, task_entries)
                     if governor.enabled else None)
        if promotion is not None:
            append_promotion(runs_dir, run_id, promotion)
        decision = TaskDecision(
            task_id=task.id,
            outcome=outcome,
            attempts_used=len(task_entries),
            stop_rule_fired=stop_rule_fired,
            budget_reason=budget_reason,
            governor_enabled=governor.enabled,
            promotion=promotion.to_dict() if promotion is not None else None,
        )
        append_decision(runs_dir, run_id, decision)
        decisions.append(decision)
        # One actor rule proposal per failed task (rule learning on,
        # budget allowing). Recorded in the run dir; rule_learning
        # proposes it into the book for referee/probation/governor.
        if (config.get("actor_command") and config["rule_learning"]
                and outcome != "passed" and task_entries
                and stopped_reason is None):
            remaining = budget_remaining()
            if remaining is None or remaining >= PROPOSAL_TOKEN_RESERVE:
                last = task_entries[-1]
                try:
                    proposal = model_actor.propose_rule_via_command(
                        config["actor_command"], task,
                        last.failure_signature or "unknown",
                        last.evidence, active_rules=active_rules,
                        model=config.get("model"),
                        token_budget_remaining=remaining)
                except model_actor.ModelActorError as exc:
                    if exc.rate_limited:
                        stopped_reason = "actor_rate_limited"
                    proposal = None
                if proposal is not None:
                    proposal_tokens += proposal["tokens"]
                    with (run_dir(runs_dir, run_id)
                          / "actor_proposals.jsonl").open("a") as f:
                        f.write(json.dumps(proposal) + "\n")
    learning_counts = None
    if config["rule_learning"]:
        # Day 12: judge -> referee (or skip) -> probation over this
        # run's failures, into the run's own seeded copy of the rule
        # logs, before the summary lands so a finished run's summary
        # already carries its learning counts.
        report = run_rule_learning(
            run_dir(runs_dir, run_id), config, seed_dir=rule_seed_dir,
            library_dirs=learning_library_dirs,
            budget_remaining=budget_remaining)
        learning_counts = report["counts"]
    write_summary(
        runs_dir, run_id, task_set.version, config, rows,
        stop_rule_firings=sum(d.stop_rule_fired for d in decisions),
        promotions=sum(d.promotion is not None for d in decisions),
        rule_learning=learning_counts,
        tasks_total=len(task_set),
        actor_proposal_tokens=proposal_tokens,
        judged_referee_tokens=(learning_counts or {}).get(
            "judged_referee_tokens", 0),
        stopped_reason=stopped_reason,
    )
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
    try:
        run_id, rows = run_experiment(task_set, config, args.runs_dir)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    passed_tasks = {r.task_id for r in rows if r.passed}
    print(f"run {run_id}: {len(passed_tasks)}/{len(task_set)} passed on {task_set.version} "
          f"({len(rows)} attempts)")
    print(f"results in {Path(args.runs_dir) / run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
