"""Model actor: a real model attempts tasks through a pluggable command.

The harness never talks to a model provider directly and never holds a
credential. The operator configures ``actor_command``: any local command
that reads one JSON payload on stdin and writes one JSON object on
stdout. That command owns the provider call and its authentication,
however the operator stores it; the repo only defines the interface, so
anyone can plug in their own model.

Attempt payload::

    {"kind": "attempt", "model": ..., "task": {"id", "description",
     "owner", "repo", "number", "error_signature"}, "attempt_no": n,
     "memory": [{"tried", "evidence", "failure_signature"}],
     "active_rules": [rule texts], "meter": {...} or null,
     "token_budget_remaining": int or null}

Attempt reply::

    {"repro_code": "<python>", "statement": "<short account>",
     "usage": {"total_tokens": n, ...}, "model": "..."}

The actor writes a reproduction script; it does not execute anything.
Execution stays with the configured executor (GitHub Actions Docker for
PatchPilot tasks), and the evaluator still requires the recorded error
signature in the output. Code that contains the expected signature as a
literal is rejected before execution: printing the answer is not a
reproduction.

Rule-proposal payload (sent once per failed task when rule learning is
on)::

    {"kind": "propose_rule", "model": ..., "task": {...},
     "failure_signature": ..., "evidence": ...,
     "active_rules": [...], "token_budget_remaining": ...}

Reply: ``{"rule_text": ..., "claim": {"condition", "action",
"polarity", "value", "situation"}, "usage": {...}, "model": ...}``.
The proposal is recorded in the run dir and enters the rulebook through
the same judge/referee/probation path as any other proposal. The actor
proposes; it cannot activate anything.

``meter`` is present only when the meter_visible switch is on (default
off): the actor does not see its spend unless the experiment says so.
Usage tokens come from the provider response the command reports; the
runner enforces the whole-run budget from those numbers.
"""

from __future__ import annotations

import ast
import json
import subprocess
import time

from .actor import Attempt
from .tasks import Task

MAX_REPRO_CODE_CHARS = 8000
MAX_RULE_TEXT_CHARS = 1000
ACTOR_TIMEOUT_S = 240


class ModelActorError(Exception):
    """The actor command failed. ``rate_limited`` stops the whole run."""

    def __init__(self, message: str, rate_limited: bool = False):
        super().__init__(message)
        self.rate_limited = rate_limited


def _task_payload(task: Task) -> dict:
    meta = task.meta or {}
    return {
        "id": task.id,
        "description": task.description,
        "owner": meta.get("owner"),
        "repo": meta.get("repo"),
        "number": meta.get("number"),
        "error_signature": meta.get("error_signature"),
    }


def call_actor_command(command: list[str], payload: dict,
                       timeout_s: int = ACTOR_TIMEOUT_S) -> dict:
    """Run the actor command once; return its validated JSON reply dict."""
    try:
        proc = subprocess.run(
            command, input=json.dumps(payload), capture_output=True,
            text=True, timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        raise ModelActorError(
            f"actor command timed out after {timeout_s}s") from exc
    except OSError as exc:
        raise ModelActorError(f"actor command could not start: {exc}") from exc
    try:
        reply = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ModelActorError(
            "actor command did not return JSON "
            f"(exit {proc.returncode}): {proc.stdout[:200]!r}") from exc
    if not isinstance(reply, dict):
        raise ModelActorError("actor command reply must be a JSON object")
    if proc.returncode != 0 or "error" in reply:
        status = reply.get("status") or reply.get("error")
        # Quota exhaustion is a clean stop, whatever status the
        # provider wraps it in: Groq uses 429, DashScope/QwenCloud
        # returns 403 insufficient_quota (2026-12-18 overnight batch,
        # where treating it as an ordinary failure produced fake
        # scored rows). A bare 403 without quota wording is not a
        # quota stop; it stays an ordinary command failure.
        error_text = " ".join(
            str(reply.get(key, "")) for key in ("error", "body", "status")
        ).lower()
        rate_limited = (
            status == 429
            or "429" in str(reply.get("error", ""))
            or "insufficient_quota" in error_text
            or (status == 403 and "quota" in error_text)
        )
        raise ModelActorError(
            f"actor command failed (exit {proc.returncode}): "
            f"{str(reply.get('error'))[:200]}",
            rate_limited=rate_limited,
        )
    return reply


def _usage_tokens(reply: dict) -> int:
    usage = reply.get("usage") or {}
    total = usage.get("total_tokens")
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        raise ModelActorError(
            "actor reply needs usage.total_tokens as a non-negative int; "
            "the whole-run budget is enforced from provider usage, "
            "never estimated")
    return total


def attempt_via_command(command: list[str], task: Task, attempt_no: int,
                        memory_view=(), meter: dict | None = None,
                        active_rules=(), model: str | None = None,
                        token_budget_remaining: int | None = None) -> Attempt:
    """Ask the model for one reproduction attempt. Does not execute it.

    Returns an Attempt carrying ``repro_code`` for the executor, or a
    failed Attempt (exit 1, no code) when the generated code is invalid
    or contains the expected signature literal. Raises ModelActorError
    when the command itself fails.
    """
    started = time.monotonic()
    view = list(memory_view)
    payload = {
        "kind": "attempt",
        "model": model,
        "task": _task_payload(task),
        "attempt_no": attempt_no,
        "memory": [
            {"tried": e.tried, "evidence": e.evidence,
             "failure_signature": e.failure_signature}
            for e in view
        ],
        "active_rules": list(active_rules),
        "meter": meter,
        "token_budget_remaining": token_budget_remaining,
    }
    reply = call_actor_command(command, payload)
    tokens = _usage_tokens(reply)
    statement = reply.get("statement")
    if not isinstance(statement, str) or not statement.strip():
        statement = f"attempt {attempt_no}: model actor proposed a reproduction"
    base = dict(
        task_id=task.id,
        attempt_no=attempt_no,
        wall_time_s=time.monotonic() - started,
        tokens=tokens,
        cost_estimated=0.0,
        cost_basis="provider usage tokens; free-tier call, $0",
        statement=statement.strip()[:500],
        memory_seen=len(view),
        meter_seen=meter is not None,
    )
    code = reply.get("repro_code")
    if not isinstance(code, str) or not code.strip():
        return Attempt(**base, exit_code=1, stdout="",
                       stderr="actor returned no repro_code")
    if len(code) > MAX_REPRO_CODE_CHARS:
        return Attempt(**base, exit_code=1, stdout="",
                       stderr=f"repro_code over {MAX_REPRO_CODE_CHARS} chars; rejected")
    signature = (task.meta or {}).get("error_signature")
    if signature and signature in code:
        return Attempt(
            **base, exit_code=1, stdout="",
            stderr="rejected before execution: repro code contains the "
                   "expected error signature literal")
    try:
        ast.parse(code)
    except SyntaxError as exc:
        return Attempt(**base, exit_code=1, stdout="",
                       stderr=f"repro code does not parse: {exc}")
    return Attempt(**base, exit_code=None, stdout="", stderr="",
                   repro_code=code)


def propose_rule_via_command(command: list[str], task: Task,
                             failure_signature: str, evidence: str,
                             active_rules=(), model: str | None = None,
                             token_budget_remaining: int | None = None) -> dict:
    """Ask the model to propose one rule from a recorded failure."""
    payload = {
        "kind": "propose_rule",
        "model": model,
        "task": _task_payload(task),
        "failure_signature": failure_signature,
        "evidence": evidence,
        "active_rules": list(active_rules),
        "token_budget_remaining": token_budget_remaining,
    }
    reply = call_actor_command(command, payload)
    tokens = _usage_tokens(reply)
    text = reply.get("rule_text")
    if not isinstance(text, str) or not text.strip() \
            or len(text) > MAX_RULE_TEXT_CHARS:
        raise ModelActorError("actor rule proposal needs rule_text "
                              f"(1-{MAX_RULE_TEXT_CHARS} chars)")
    claim = reply.get("claim")
    if claim is not None and not isinstance(claim, dict):
        raise ModelActorError("actor rule claim must be an object or null")
    if isinstance(claim, dict):
        claim = {k: claim.get(k) for k in
                 ("condition", "action", "polarity", "value", "situation")}
        for key in ("condition", "action", "value", "situation"):
            if not isinstance(claim[key], str) or not claim[key].strip():
                claim[key] = None
        if claim["polarity"] not in (1, -1):
            claim["polarity"] = -1
    return {
        "task_id": task.id,
        "failure_signature": failure_signature,
        "evidence": evidence,
        "rule_text": text.strip(),
        "claim": claim,
        "tokens": tokens,
        "model": reply.get("model") or model,
    }
