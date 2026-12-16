"""Judged referee: a real model judges the semantic remainder, pluggably.

Same interface shape as the model actor: the operator configures
``referee_command``, any local command reading one JSON payload on stdin
and writing one JSON object on stdout. That command owns the provider
call and its authentication; the repo holds no credential and no
provider mechanics, so anyone can plug in their own judge.

Payload::

    {"kind": "judge_rule", "model": ..., "proposed_rule": {...},
     "active_rules": [{...}], "ladder": {...},
     "token_budget_remaining": int or null, "max_output_tokens": 600}

Reply::

    {"verdict": "cleared"|"passage"|"rejected"|"escalated",
     "reasoning": "...", "conflicting_rule_id": id or null,
     "safe_passages": [{"conflicting_rule", "situation", "winner"}],
     "usage": {"total_tokens": n}, "model": "..."}

Mechanical checks run first in ``referee.review``; this judge is asked
only about the semantic remainder, and its verdict is validated there.
Fail closed here too: a command failure, a rate limit, missing usage or
an exhausted whole-run budget returns an ``escalated`` verdict with the
reason, never a clear, and after a rate limit no further judge calls are
made in the run. Tokens are provider usage, counted by the caller into
the whole-run budget; they are never estimated.
"""

from __future__ import annotations

from .model_actor import ModelActorError, _usage_tokens, call_actor_command

# A judge call only starts when the remaining whole-run budget can
# plausibly cover the rulebook prompt plus a bounded verdict reply.
JUDGE_TOKEN_RESERVE = 1400
JUDGE_MAX_OUTPUT_TOKENS = 600
JUDGE_TIMEOUT_S = 240


class CommandJudgedReferee:
    """Callable for ``referee.review(judged_referee=...)`` over a command.

    ``budget_remaining`` is a callable returning the whole-run tokens
    left before judge spend (attempts and proposals already counted by
    the runner), or None for no cap. This judge subtracts its own spend.
    """

    def __init__(self, command: list[str], model: str | None = None,
                 budget_remaining=None):
        self.command = command
        self.model = model
        self._budget_remaining = budget_remaining
        self.total_tokens = 0
        self.calls = 0
        self._stopped: str | None = None

    def remaining(self) -> int | None:
        if self._budget_remaining is None:
            return None
        left = self._budget_remaining()
        return None if left is None else left - self.total_tokens

    def __call__(self, proposed: dict, active: list[dict],
                 ladder: dict) -> dict:
        if self._stopped is not None:
            return self._escalate(f"judge stopped earlier: {self._stopped}")
        remaining = self.remaining()
        if remaining is not None and remaining < JUDGE_TOKEN_RESERVE:
            return self._escalate(
                f"whole-run token budget has {remaining} left, under the "
                f"{JUDGE_TOKEN_RESERVE} judge reserve; not calling the judge")
        payload = {
            "kind": "judge_rule",
            "model": self.model,
            "proposed_rule": proposed,
            "active_rules": active,
            "ladder": ladder,
            "token_budget_remaining": remaining,
            "max_output_tokens": JUDGE_MAX_OUTPUT_TOKENS,
        }
        self.calls += 1
        try:
            reply = call_actor_command(self.command, payload,
                                       timeout_s=JUDGE_TIMEOUT_S)
            tokens = _usage_tokens(reply)
        except ModelActorError as exc:
            if exc.rate_limited:
                self._stopped = f"rate limited: {exc}"
            return self._escalate(f"judge command failed: {exc}")
        self.total_tokens += tokens
        # Verdict shape itself is validated in referee.review; pass the
        # reply through with model and tokens attached for the record.
        return {
            "verdict": reply.get("verdict"),
            "reasoning": reply.get("reasoning"),
            "conflicting_rule_id": reply.get("conflicting_rule_id"),
            "safe_passages": reply.get("safe_passages") or [],
            "model": reply.get("model") or self.model,
            "tokens": tokens,
        }

    def _escalate(self, reason: str) -> dict:
        return {"verdict": "escalated", "reasoning": reason,
                "conflicting_rule_id": None, "safe_passages": [],
                "model": self.model, "tokens": 0}
