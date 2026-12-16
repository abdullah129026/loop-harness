"""Governor: the rules the loop cannot bend.

The governor sits outside the loop and owns, per the design doc (3.4):

- The experiment switches: what experiments 1-7 mean as a configuration.
  An experiment number sets the canonical switches; any switch the caller
  sets explicitly wins over the canonical value, so a run can always be
  reproduced from the config recorded on its rows.
- The retry budget per task: attempts, tokens, time. The budget is checked
  after every failed attempt; the first cap hit ends the task.
- The stop rule: the same failure signature twice in a row means stop.
  It fires only when it actually cuts the loop short (attempts remain under
  the budget); if the attempt budget is already spent, the outcome is
  budget exhaustion, not a stop-rule firing, so the firing count measures
  loops the governor really halted.
- Promotion: when a task ends, what if anything becomes permanent learned
  material. Today the only promotable thing is a retry that worked: a task
  that passed after at least one failure promotes the winning attempt's
  statement together with the failure signature it overcame. A first-try
  pass teaches nothing, and a failed or stopped task promotes nothing.
  The actor proposing changes to its own instructions or skills is a hook
  for the real LLM actor; the placeholder actor proposes nothing, so the
  governor never has a proposal to dispose of yet. Phase 2 (Day 11) adds
  rule promotion: a probation rule becomes active only through the
  governor, decided from its probation replay numbers
  (``decide_rule_promotion``), never by the judge or the referee.

The governor never touches the benchmark, the evaluator, or the scores.
It reads memory entries and returns decisions; the runner writes the
decisions and promotions to the run record (`governor.jsonl`,
`promotions.jsonl`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .memory import MemoryEntry, MemoryStore, release_view as _release_view

DEFAULT_CONFIG: dict = {
    "experiment": 1,
    "governor": False,
    "memory": False,
    "feedback_loop": False,
    "model": None,
    # Actor tier (Day 7, FreeHand 0.9): every experiment runs on both
    # tiers, cheap default and the stronger config-switch model, and the
    # value is reported per tier, never blended. The tier is a config
    # label until a model-calling actor exists; `model` stays the name
    # of the model itself and is null while the actor is a placeholder.
    "actor_tier": "cheap",
    # Actor-visible meter (Day 7, FreeHand 0.9): when on, the actor's
    # context carries its spend so far and the remaining budget. Default
    # off, so the Day 7 experiments stay clean as the control.
    "meter_visible": False,
    # Rule evolution switches (Day 11-12, Phase 2): rule learning feeds
    # recorded failures to the judge, the referee switch decides whether
    # proposals face the third referee before probation, and
    # judged_rule_learning decides whether judged verdicts feed the judge
    # too (experiment 7) or mechanical failures only (experiments 5-6).
    "rule_learning": False,
    "referee": False,
    "judged_rule_learning": False,
    "max_attempts_per_task": 1,
    "max_tokens_per_task": None,
    "max_time_s_per_task": None,
    # Real model actor (post Day 13): a pluggable local command speaking
    # the JSON interface in model_actor.py. The harness holds no provider
    # credential; the command owns authentication. None keeps the Day 1
    # placeholder actor. max_tokens_per_run is the whole-run budget
    # (FreeHand 0.9: whole-run caps only, never per-step), enforced by
    # the runner from provider usage across attempts and rule proposals.
    "actor_command": None,
    # Judged referee (post Day 13): same pluggable-command shape as the
    # actor, for the referee's semantic remainder only. None keeps the
    # mechanical referee, whose semantic remainder escalates. Judge
    # tokens count into max_tokens_per_run like every other call.
    "referee_command": None,
    "referee_model": None,
    "max_tokens_per_run": None,
    # Where attempts execute: "local" (subprocess on this machine) or
    # "actions" (a fresh GitHub Actions runner per attempt, Day 6).
    "executor": "local",
}

# Canonical switches per experiment (design doc section 6). Budgets are
# not part of the experiment shape: max_attempts_per_task is canonical
# only for experiment 1 (a baseline is one attempt by definition); for
# experiments 2-4 the caller's attempt budget stands.
_NO_LEARNING = {"rule_learning": False, "referee": False,
                "judged_rule_learning": False}
EXPERIMENTS: dict[int, dict] = {
    1: {"governor": False, "memory": False, "feedback_loop": False,
        "max_attempts_per_task": 1, **_NO_LEARNING},
    2: {"governor": False, "memory": True, "feedback_loop": True,
        **_NO_LEARNING},
    3: {"governor": True, "memory": True, "feedback_loop": True,
        **_NO_LEARNING},
    4: {"governor": True, "memory": False, "feedback_loop": True,
        **_NO_LEARNING},
    # Phase 2 (Day 12): governed loop plus rule learning. 5 vs 6 prices
    # the referee; 7 isolates what judged proposals add.
    5: {"governor": True, "memory": True, "feedback_loop": True,
        "rule_learning": True, "referee": False,
        "judged_rule_learning": False},
    6: {"governor": True, "memory": True, "feedback_loop": True,
        "rule_learning": True, "referee": True,
        "judged_rule_learning": False},
    7: {"governor": True, "memory": True, "feedback_loop": True,
        "rule_learning": True, "referee": True,
        "judged_rule_learning": True},
}


def resolve_config(raw: dict | None = None) -> dict:
    """Defaults, then the experiment's canonical switches, then explicit keys.

    Raises ValueError on an unknown experiment number: the runner must not
    silently run a configuration nobody defined.
    """
    raw = raw or {}
    experiment = raw.get("experiment", DEFAULT_CONFIG["experiment"])
    if experiment not in EXPERIMENTS:
        raise ValueError(f"unknown experiment {experiment!r}: expected 1-7")
    executor = raw.get("executor", DEFAULT_CONFIG["executor"])
    if executor not in ("local", "actions"):
        raise ValueError(f"unknown executor {executor!r}: expected 'local' or 'actions'")
    actor_tier = raw.get("actor_tier", DEFAULT_CONFIG["actor_tier"])
    if actor_tier not in ("cheap", "strong"):
        raise ValueError(f"unknown actor_tier {actor_tier!r}: expected 'cheap' or 'strong'")
    meter_visible = raw.get("meter_visible", DEFAULT_CONFIG["meter_visible"])
    if not isinstance(meter_visible, bool):
        raise ValueError(f"meter_visible must be true or false, got {meter_visible!r}")
    for switch in ("rule_learning", "referee", "judged_rule_learning"):
        value = raw.get(switch, DEFAULT_CONFIG[switch])
        if not isinstance(value, bool):
            raise ValueError(f"{switch} must be true or false, got {value!r}")
    for key in ("actor_command", "referee_command"):
        command = raw.get(key, DEFAULT_CONFIG[key])
        if command is not None and (
                not isinstance(command, list) or not command
                or not all(isinstance(p, str) and p for p in command)):
            raise ValueError(
                f"{key} must be null or a non-empty list of strings")
    max_tokens_per_run = raw.get(
        "max_tokens_per_run", DEFAULT_CONFIG["max_tokens_per_run"])
    if max_tokens_per_run is not None and (
            not isinstance(max_tokens_per_run, int)
            or isinstance(max_tokens_per_run, bool)
            or max_tokens_per_run <= 0):
        raise ValueError(
            f"max_tokens_per_run must be a positive int or null, "
            f"got {max_tokens_per_run!r}")
    for key in ("model", "referee_model"):
        model = raw.get(key, DEFAULT_CONFIG[key])
        if model is not None and not isinstance(model, str):
            raise ValueError(f"{key} must be a string or null, got {model!r}")
    config = {**DEFAULT_CONFIG, **EXPERIMENTS[experiment], **raw}
    return config


@dataclass(frozen=True)
class LoopDecision:
    """The governor's answer after a failed attempt: keep going, or stop why."""

    action: str  # "continue" | "stop"
    reason: str | None = None  # None, "stop_rule", "budget_attempts",
    # "budget_tokens", "budget_time"


@dataclass(frozen=True)
class Promotion:
    """One piece of learned material the governor let become permanent."""

    task_id: str
    kind: str  # "retry_success" today; instruction/skill proposals later
    attempt_no: int
    material: str

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "kind": self.kind,
            "attempt_no": self.attempt_no,
            "material": self.material,
        }


@dataclass(frozen=True)
class TaskDecision:
    """The governor's record for one finished task, written to governor.jsonl."""

    task_id: str
    outcome: str  # "passed" | "failed" | "stop_rule" | "budget_exhausted"
    attempts_used: int
    stop_rule_fired: bool
    budget_reason: str | None  # None, "attempts", "tokens", "time"
    governor_enabled: bool
    promotion: dict | None = None

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "outcome": self.outcome,
            "attempts_used": self.attempts_used,
            "stop_rule_fired": self.stop_rule_fired,
            "budget_reason": self.budget_reason,
            "governor_enabled": self.governor_enabled,
            "promotion": self.promotion,
        }


class Governor:
    """Owns budgets, the stop rule, promotion, and the memory release view."""

    def __init__(self, config: dict):
        self.config = config
        self.enabled = bool(config.get("governor", False))

    def release_view(self, store: MemoryStore, task_id: str,
                     attempt_no: int) -> list[MemoryEntry]:
        """What the actor may see: earlier attempts on this task, or nothing.

        The release policy is the governor's: with attempt memory off the
        actor gets an empty view even though the store still audits the run.
        """
        if not self.config.get("memory", False):
            return []
        return _release_view(store, task_id, attempt_no)

    def meter(self, entries: list[MemoryEntry]) -> dict | None:
        """The actor-visible meter (Day 7, FreeHand 0.9): this task's spend
        so far against its per-task budget. None when meter_visible is off.

        Budgets here are per task, checked after whole attempts, never per
        step, so the meter can never induce the polling shape the
        step-blowup signature names: there is no per-step cap to work
        around. Remaining values are None when the budget is uncapped or
        the spend so far is unknown (no token counts yet, no model calls).
        """
        if not self.config.get("meter_visible", False):
            return None
        token_counts = [e.tokens for e in entries if e.tokens is not None]
        tokens_used = sum(token_counts) if token_counts else None
        cost_counts = [e.cost_estimated for e in entries if e.cost_estimated is not None]
        cost_used = round(sum(cost_counts), 6) if cost_counts else None
        time_used = round(sum(e.wall_time_s for e in entries), 3)
        max_tokens = self.config.get("max_tokens_per_task")
        tokens_remaining = (
            max_tokens - tokens_used
            if max_tokens is not None and tokens_used is not None else None
        )
        max_time = self.config.get("max_time_s_per_task")
        time_remaining = (
            round(max_time - time_used, 3) if max_time is not None else None
        )
        return {
            "tokens_used": tokens_used,
            "time_used_s": time_used,
            "cost_used": cost_used,
            "tokens_remaining": tokens_remaining,
            "time_remaining_s": time_remaining,
        }

    def check(self, entries: list[MemoryEntry]) -> LoopDecision:
        """Decide after a failed attempt, from this task's entries so far.

        `entries` must be the task's entries in attempt order, the last one
        the attempt just scored. Budgets are checked before the stop rule so
        a firing is only counted when it cut a loop that had attempts left.
        """
        max_attempts = self.config["max_attempts_per_task"]
        if len(entries) >= max_attempts:
            return LoopDecision("stop", "budget_attempts")
        max_tokens = self.config.get("max_tokens_per_task")
        if max_tokens is not None:
            spent = sum(e.tokens or 0 for e in entries)
            if spent > max_tokens:
                return LoopDecision("stop", "budget_tokens")
        max_time = self.config.get("max_time_s_per_task")
        if max_time is not None:
            spent_time = sum(e.wall_time_s for e in entries)
            if spent_time > max_time:
                return LoopDecision("stop", "budget_time")
        if len(entries) >= 2:
            prev, last = entries[-2], entries[-1]
            if (last.failure_signature is not None
                    and last.failure_signature == prev.failure_signature):
                return LoopDecision("stop", "stop_rule")
        return LoopDecision("continue")

    def decide_promotion(self, task_id: str,
                         entries: list[MemoryEntry]) -> Promotion | None:
        """What, if anything, this finished task promotes to permanent memory.

        Only a retry that worked: the task passed after at least one earlier
        failure. The promoted material is the winning attempt's own statement
        plus the failure signature it overcame, so a later reader can see
        both what was learned and what it was learned from.
        """
        if not entries or entries[-1].failure_signature is not None:
            return None  # no entries, or the task did not end passing
        failed = [e for e in entries[:-1] if e.failure_signature is not None]
        if not failed:
            return None
        last = entries[-1]
        return Promotion(
            task_id=task_id,
            kind="retry_success",
            attempt_no=last.attempt_no,
            material=(
                f"attempt {last.attempt_no} passed after "
                f"{failed[-1].failure_signature}: {last.tried}"
            ),
        )

    def decide_rule_promotion(self, probation: dict) -> str | None:
        """Whether a probation rule becomes active, from its replay numbers.

        Phase 2 (Day 11): the governor is the promotion authority for
        learned rules, and it decides from the numbers, not the outcome
        label, so a mislabeled replay cannot promote a rule. Wrongly
        rejected good work rejects the rule (zero tolerance for touched
        cases). A rule that caught its target failure and rejected
        nothing promotes to active. Anything else, including a library
        with no target case to catch, moves nothing: the rule stays in
        probation until a replay can judge it.
        """
        if probation.get("wrongly_rejected_count", 0) > 0:
            return "rejected"
        if probation.get("caught", 0) >= 1:
            return "active"
        return None


def append_decision(base: str | Path, run_id: str, decision: TaskDecision) -> Path:
    """Append one task decision to runs/<run-id>/governor.jsonl."""
    directory = Path(base) / run_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "governor.jsonl"
    with path.open("a") as f:
        f.write(json.dumps(decision.to_dict()) + "\n")
    return path


def append_promotion(base: str | Path, run_id: str, promotion: Promotion) -> Path:
    """Append one promotion to runs/<run-id>/promotions.jsonl."""
    directory = Path(base) / run_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "promotions.jsonl"
    with path.open("a") as f:
        f.write(json.dumps(promotion.to_dict()) + "\n")
    return path
