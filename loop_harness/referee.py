"""Third referee: judge a proposed rule against the full active rulebook.

Phase 2 (master build prompt 0.8, part 8), the project's differentiator.
The referee receives one proposed rule plus the FULL active rulebook and
the priority ladder. It judges the rulebook, never the daily attempts.
Its verdict is one of four:

- ``cleared``: no conflict, cleared for probation.
- ``passage``: conflict, resolved by the priority ladder, with a
  safe-passage rule written that states exactly when each rule wins.
- ``rejected``: conflict the ladder settles against the proposal (or a
  duplicate of an active rule), with the conflicting rule named.
- ``escalated``: to the human. Mandatory when the collision is between
  values of the same priority, when the ladder does not cover the pair,
  or when the proposed rule touches safety.

Deterministic checks run first wherever the conflict is mechanical.
Mechanical means structured: each rule carries a claim (condition,
action, polarity, value, situation) in its provenance, or one is derived
from its failure signature (judge proposals) or its "when ...,"
condition clause. Duplicate scope and direct contradiction on the same
condition are settled from claims and the ladder lookup, never from
guessing at prose. What claims cannot settle (same condition, different
actions; a rule with no derivable condition) is the semantic remainder:
an LLM referee may be passed in as ``judged_referee`` for exactly that,
and its verdicts are flagged ``judged``, never mixed silently with
mechanical ones. With no judged referee configured, the semantic
remainder escalates rather than clearing blind. The judged path is a
pluggable command (``model_referee.py``, same JSON in/out shape as the
model actor; the repo holds no credential or provider mechanics). It
fails closed: a judge error, timeout, unparseable or invalid verdict
escalates, never clears, and the verdict record carries the judge model,
its provider tokens and its rationale. The CLI still runs mechanical
checks only and says so when it escalates for that reason.

The referee cannot edit or delete any rule. Its only writes are its own
verdict record (``referee.jsonl``, append-only and hash-chained like
everything else) and the status move that verdict causes through
``Rulebook.transition``: cleared/passage to ``probation``, rejected to
``rejected``, escalated leaves the rule ``proposed`` for the human.
Proposal, verdict, probation results, governor promotion stay four
separate records, in that order. Every verdict records the proposal's
entry hash, the rulebook head it read, the ladder version, the active
rules it read, the conflicts it found, and its reasoning, so the
decision is reproducible from the log. A safe passage names the two
rules, the situation, and the winner; a passage missing any of the
three is refused, not shipped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .ladder import Ladder, LadderVersion
from .rulebook import Rulebook, RuleEntry

GENESIS_PREV_HASH = "0" * 64

VERDICTS = ("cleared", "passage", "rejected", "escalated")
SAFETY_VALUES = ("safety", "health and safety")


def _norm(text: str | None) -> str | None:
    if text is None:
        return None
    return re.sub(r"\s+", " ", text.strip().lower()).strip(" .") or None


@dataclass(frozen=True)
class Claim:
    """The structured shape the mechanical checks run on."""

    condition: str | None
    action: str | None
    polarity: int
    value: str | None
    situation: str | None

    def to_dict(self) -> dict:
        return {
            "condition": self.condition,
            "action": self.action,
            "polarity": self.polarity,
            "value": self.value,
            "situation": self.situation,
        }


def claim_for(entry: RuleEntry, ladder: LadderVersion) -> Claim:
    """A rule's claim: explicit in provenance, else derived, never invented.

    Judge proposals scope by failure signature, and their template texts
    name the action, so both derive exactly. A free-text rule with a
    "when <condition>, ..." opening derives its condition; anything else
    has no condition, which puts it in the semantic remainder rather
    than pretending a mechanical check ran. The value is the claim's,
    or an exact ladder value name appearing in the text, or None.
    """
    raw = entry.provenance.get("claim") or {}
    signature = entry.provenance.get("failure_signature")
    text = entry.text
    lowered = text.lower()

    condition = _norm(raw.get("condition"))
    if condition is None and isinstance(signature, str) and signature:
        condition = f"failure:{signature}"
    if condition is None:
        match = re.match(r"\s*when\s+(.+?)[,:]", lowered)
        if match:
            condition = _norm(match.group(1))

    action = _norm(raw.get("action"))
    polarity = raw.get("polarity")
    if action is None:
        if "do not retry the same attempt" in lowered:
            action, polarity = "retry the same attempt", -1
        elif "must be confirmed" in lowered:
            action, polarity = "confirm judged verdict before rule change", 1
        else:
            action = _norm(text)
            polarity = -1 if re.search(r"\b(do not|never|skip)\b", lowered) else 1
    if polarity not in (1, -1):
        polarity = -1 if re.search(r"\b(do not|never|skip)\b", lowered) else 1

    value = _norm(raw.get("value"))
    if value is None:
        for candidate in sorted(ladder.values(), key=len, reverse=True):
            if candidate in lowered:
                value = candidate
                break

    situation = _norm(raw.get("situation")) or condition
    return Claim(condition, action, polarity, value, situation)


def touches_safety(entry: RuleEntry, claim: Claim) -> bool:
    """True when the proposed rule touches safety: escalation is mandatory."""
    return claim.value in SAFETY_VALUES or bool(
        re.search(r"\bsafety\b", entry.text.lower())
    )


def _passage(proposed_id: str, other_id: str, situation: str, winner: str) -> dict:
    """A safe passage: the two rules, the situation, and the winner.

    An exception with edges: the winner wins in the named situation, the
    loser applies everywhere else. All three names are required.
    """
    if not situation or winner not in (proposed_id, other_id):
        raise ValueError("a safe passage names both rules, the situation, and the winner")
    loser = other_id if winner == proposed_id else proposed_id
    return {
        "proposed_rule": proposed_id,
        "conflicting_rule": other_id,
        "situation": situation,
        "winner": winner,
        "loser": loser,
        "text": (
            f"In the situation '{situation}', {winner} wins over {loser}. "
            f"Outside that situation, {loser} applies as written."
        ),
    }


def _overlap(a: str | None, b: str | None) -> bool:
    """Equal scopes, or one a refinement of the other.

    Failure signatures gained mode suffixes (``...:repro-not-observed:
    wrong-exception``); an active rule scoped to the parent signature
    still covers the refined failure, so the pair must reach the
    semantic remainder instead of clearing mechanically as disjoint.
    """
    if a is None or b is None:
        return False
    return a == b or a.startswith(b + ":") or b.startswith(a + ":")


def _conflicts(proposed: RuleEntry, proposed_claim: Claim,
               active: list[RuleEntry], ladder: LadderVersion) -> list[dict]:
    """Mechanical conflict checks against every active rule, in book order."""
    found: list[dict] = []
    for other in active:
        claim = claim_for(other, ladder)
        overlap = (_overlap(proposed_claim.condition, claim.condition)
                   or _overlap(proposed_claim.situation, claim.situation))
        if not overlap:
            if proposed_claim.condition is None or claim.condition is None:
                found.append({
                    "rule_id": other.rule_id,
                    "kind": "semantic",
                    "detail": "no derivable condition on one side, so disjoint "
                              "scope cannot be proven mechanically",
                })
            continue
        situation = proposed_claim.situation or proposed_claim.condition or ""
        if proposed_claim.action != claim.action:
            found.append({
                "rule_id": other.rule_id,
                "kind": "semantic",
                "detail": f"same situation '{situation}', different actions: "
                          "compatible or conflicting is a semantic question",
            })
            continue
        if proposed_claim.polarity == claim.polarity:
            found.append({
                "rule_id": other.rule_id,
                "kind": "duplicate",
                "detail": f"duplicate scope: same condition, action and "
                          f"polarity as active rule {other.rule_id}",
            })
            continue
        # Direct contradiction on the same condition: the ladder decides.
        if proposed_claim.value is None or claim.value is None:
            found.append({
                "rule_id": other.rule_id,
                "kind": "escalate-uncovered",
                "detail": f"contradiction with {other.rule_id} in "
                          f"'{situation}', but one side names no ladder "
                          "value, so the ladder does not cover the pair",
            })
        elif proposed_claim.value == claim.value:
            found.append({
                "rule_id": other.rule_id,
                "kind": "escalate-same-priority",
                "detail": f"contradiction with {other.rule_id} in "
                          f"'{situation}' between values of the same "
                          f"priority ({proposed_claim.value})",
            })
        else:
            relation = ladder.relation(proposed_claim.value, claim.value)
            if relation == "above":
                found.append({
                    "rule_id": other.rule_id,
                    "kind": "passage",
                    "detail": f"contradiction with {other.rule_id} in "
                              f"'{situation}' resolved by the ladder: "
                              f"{proposed_claim.value} above {claim.value}",
                    "safe_passage": _passage(
                        proposed.rule_id, other.rule_id, situation,
                        proposed.rule_id),
                })
            elif relation == "below":
                found.append({
                    "rule_id": other.rule_id,
                    "kind": "reject",
                    "detail": f"contradiction with {other.rule_id} in "
                              f"'{situation}' settled by the ladder against "
                              f"the proposal: {claim.value} above "
                              f"{proposed_claim.value}",
                })
            else:
                found.append({
                    "rule_id": other.rule_id,
                    "kind": "escalate-uncovered",
                    "detail": f"contradiction with {other.rule_id} in "
                              f"'{situation}'; the ladder does not cover "
                              f"{proposed_claim.value} against {claim.value}",
                })
    return found


@dataclass(frozen=True)
class RefereeVerdict:
    """One immutable referee verdict, reproducible from its own record."""

    verdict_id: str
    rule_id: str
    verdict: str
    judged: bool
    reasoning: str
    conflicting_rule_id: str | None
    safe_passages: list
    conflicts: list
    rules_read: list
    proposal_hash: str
    rulebook_entries: int
    rulebook_head: str
    ladder_version: int
    ladder_hash: str
    seq: int
    prev_hash: str
    entry_hash: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    judge_model: str | None = None
    judge_tokens: int | None = None

    def to_dict(self) -> dict:
        return {
            "verdict_id": self.verdict_id,
            "rule_id": self.rule_id,
            "verdict": self.verdict,
            "judged": self.judged,
            "reasoning": self.reasoning,
            "conflicting_rule_id": self.conflicting_rule_id,
            "safe_passages": self.safe_passages,
            "conflicts": self.conflicts,
            "rules_read": self.rules_read,
            "proposal_hash": self.proposal_hash,
            "rulebook_entries": self.rulebook_entries,
            "rulebook_head": self.rulebook_head,
            "ladder_version": self.ladder_version,
            "ladder_hash": self.ladder_hash,
            "judge_model": self.judge_model,
            "judge_tokens": self.judge_tokens,
            "seq": self.seq,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "RefereeVerdict":
        return cls(
            verdict_id=raw["verdict_id"], rule_id=raw["rule_id"],
            verdict=raw["verdict"], judged=raw["judged"],
            reasoning=raw["reasoning"],
            conflicting_rule_id=raw["conflicting_rule_id"],
            safe_passages=raw["safe_passages"], conflicts=raw["conflicts"],
            rules_read=raw["rules_read"], proposal_hash=raw["proposal_hash"],
            rulebook_entries=raw["rulebook_entries"],
            rulebook_head=raw["rulebook_head"],
            ladder_version=raw["ladder_version"],
            ladder_hash=raw["ladder_hash"],
            judge_model=raw.get("judge_model"),
            judge_tokens=raw.get("judge_tokens"), seq=raw["seq"],
            prev_hash=raw["prev_hash"], entry_hash=raw["entry_hash"],
            timestamp=raw["timestamp"],
        )


def _entry_hash(entry: dict, prev_hash: str) -> str:
    payload = {k: v for k, v in entry.items() if k not in ("entry_hash", "timestamp")}
    # Judge fields joined the record after verdicts already existed;
    # absent/null judge fields hash as they did before, so old logs
    # still verify. A judged verdict's model and tokens do enter its hash.
    for key in ("judge_model", "judge_tokens"):
        if payload.get(key) is None:
            payload.pop(key, None)
    payload["prev_hash"] = prev_hash
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class VerdictStore:
    """Append-only referee verdicts, hash-chained. Only ``append`` writes."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._entries: list[RefereeVerdict] = self.entries() if self.path.exists() else []

    def __len__(self) -> int:
        return len(self._entries)

    def append(self, **fields) -> RefereeVerdict:
        seq = len(self._entries) + 1
        prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_PREV_HASH
        entry = RefereeVerdict(
            verdict_id=f"verdict-{seq:04d}", seq=seq, prev_hash=prev_hash,
            entry_hash="", **fields,
        )
        body = entry.to_dict()
        entry = RefereeVerdict.from_dict(
            {**body, "entry_hash": _entry_hash(body, prev_hash)})
        with self.path.open("a") as f:
            f.write(json.dumps(entry.to_dict()) + "\n")
        self._entries.append(entry)
        return entry

    def entries(self) -> list[RefereeVerdict]:
        """All verdicts in write order, chain-verified on every read."""
        if not self.path.exists():
            return []
        entries: list[RefereeVerdict] = []
        prev_hash = GENESIS_PREV_HASH
        for line_no, line in enumerate(self.path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                entry = RefereeVerdict.from_dict(json.loads(line))
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError(
                    f"verdict file {self.path}: line {line_no} is not a valid verdict"
                ) from exc
            if entry.seq != len(entries) + 1:
                raise ValueError(
                    f"verdict file {self.path}: line {line_no} has seq "
                    f"{entry.seq}, expected {len(entries) + 1} "
                    "(verdicts were deleted or reordered)")
            if entry.prev_hash != prev_hash or \
                    entry.entry_hash != _entry_hash(entry.to_dict(), prev_hash):
                raise ValueError(
                    f"verdict file {self.path}: line {line_no} breaks the "
                    "hash chain (a verdict was edited or removed)")
            entries.append(entry)
            prev_hash = entry.entry_hash
        return entries


def _validate_judged(raw, proposed: RuleEntry, active: list[RuleEntry]) -> dict:
    """A judged verdict is data from a model: validate it before trusting it."""
    if not isinstance(raw, dict):
        raise ValueError("judged referee must return a dict verdict")
    verdict = raw.get("verdict")
    if verdict not in VERDICTS:
        raise ValueError(f"judged verdict must be one of {VERDICTS}, got {verdict!r}")
    reasoning = raw.get("reasoning")
    if not isinstance(reasoning, str) or not reasoning.strip():
        raise ValueError("judged verdict needs non-empty reasoning")
    active_ids = {e.rule_id for e in active}
    conflicting = raw.get("conflicting_rule_id")
    if conflicting is not None and conflicting not in active_ids:
        raise ValueError(f"judged verdict names unknown conflicting rule {conflicting!r}")
    passages = raw.get("safe_passages") or []
    if not isinstance(passages, list):
        raise ValueError("judged safe_passages must be a list")
    checked = []
    for passage in passages:
        if not isinstance(passage, dict):
            raise ValueError("each judged safe passage must be a dict")
        other = passage.get("conflicting_rule")
        situation = passage.get("situation")
        winner = passage.get("winner")
        if other not in active_ids or not isinstance(situation, str) \
                or not situation.strip() or winner not in (proposed.rule_id, other):
            raise ValueError(
                "a judged safe passage names both rules, the situation, "
                "and the winner, or it does not ship")
        checked.append(_passage(proposed.rule_id, other, situation.strip(), winner))
    if verdict == "passage" and not checked:
        raise ValueError("a passage verdict needs at least one safe passage")
    model = raw.get("model")
    if model is not None and not isinstance(model, str):
        raise ValueError("judged verdict model must be a string or null")
    tokens = raw.get("tokens")
    if tokens is not None and (not isinstance(tokens, int)
                               or isinstance(tokens, bool) or tokens < 0):
        raise ValueError("judged verdict tokens must be a non-negative int or null")
    return {"verdict": verdict, "reasoning": reasoning.strip(),
            "conflicting_rule_id": conflicting, "safe_passages": checked,
            "model": model, "tokens": tokens}


def review(rulebook: Rulebook, ladder: Ladder, verdicts: VerdictStore,
           rule_id: str, judged_referee=None) -> RefereeVerdict:
    """Judge one proposed rule; log the verdict; move the rule it decides.

    Mechanical checks first. A safety touch, a same-priority collision,
    an uncovered pair, a duplicate, and a ladder-settled rejection are
    mechanical finals: the judged referee is never asked to override
    them. The judged referee sees only the semantic remainder. The
    verdict record is written before the status move, so the records
    stay in order: proposal, verdict, probation, promotion.
    """
    proposed = rulebook.current(rule_id)
    if proposed is None:
        raise ValueError(f"unknown rule {rule_id!r}")
    if proposed.status != "proposed":
        raise ValueError(
            f"rule {rule_id!r} is {proposed.status}; the referee judges "
            "proposed rules only")
    ladder_version = ladder.current()
    if ladder_version is None:
        raise ValueError("the ladder is empty; the referee needs a signed version")
    active = rulebook.active_rules()
    proposed_claim = claim_for(proposed, ladder_version)
    conflicts = _conflicts(proposed, proposed_claim, active, ladder_version)
    kinds = {c["kind"] for c in conflicts}
    passages = [c["safe_passage"] for c in conflicts if c["kind"] == "passage"]
    details = "; ".join(c["detail"] for c in conflicts)
    judged = False
    judge_model = None
    judge_tokens = None

    if touches_safety(proposed, proposed_claim):
        verdict = "escalated"
        conflicting = conflicts[0]["rule_id"] if conflicts else None
        reasoning = ("the proposed rule touches safety, so escalation to "
                     "the human is mandatory"
                     + (f"; mechanical findings: {details}" if details else
                        "; no conflicting active rule"))
        passages = []
    elif kinds & {"escalate-same-priority", "escalate-uncovered"}:
        verdict = "escalated"
        conflicting = next(c["rule_id"] for c in conflicts
                           if c["kind"].startswith("escalate"))
        reasoning = details
        passages = []
    elif kinds & {"duplicate", "reject"}:
        verdict = "rejected"
        conflicting = next(c["rule_id"] for c in conflicts
                           if c["kind"] in ("duplicate", "reject"))
        reasoning = details
        passages = []
    elif "semantic" in kinds and judged_referee is None:
        verdict = "escalated"
        conflicting = next(c["rule_id"] for c in conflicts
                           if c["kind"] == "semantic")
        reasoning = (details + "; no judged referee is configured for the "
                     "semantic remainder, so this escalates instead of "
                     "clearing blind")
        passages = []
    elif "semantic" in kinds:
        judged = True
        raw = None
        try:
            raw = judged_referee(
                proposed.to_dict(),
                [e.to_dict() for e in active],
                ladder_version.to_dict(),
            )
            outcome = _validate_judged(raw, proposed, active)
        except Exception as exc:  # fail closed: never clear on a bad judge
            # The call may still have spent tokens; log what is known.
            if isinstance(raw, dict):
                if isinstance(raw.get("model"), str):
                    judge_model = raw["model"]
                if isinstance(raw.get("tokens"), int) \
                        and not isinstance(raw.get("tokens"), bool) \
                        and raw["tokens"] >= 0:
                    judge_tokens = raw["tokens"]
            verdict = "escalated"
            conflicting = next(c["rule_id"] for c in conflicts
                               if c["kind"] == "semantic")
            reasoning = (f"mechanical findings: {details}; judged referee "
                         f"failed ({type(exc).__name__}: {exc}); escalating "
                         "instead of clearing blind")
            passages = []
        else:
            verdict = outcome["verdict"]
            conflicting = outcome["conflicting_rule_id"]
            judge_model = outcome["model"]
            judge_tokens = outcome["tokens"]
            reasoning = (f"mechanical findings: {details}; "
                         f"judged: {outcome['reasoning']}")
            passages = passages + outcome["safe_passages"]
            if verdict == "cleared" and passages:
                verdict = "passage"
                conflicting = conflicting or passages[0]["conflicting_rule"]
            if verdict in ("rejected", "escalated"):
                passages = []
    elif passages:
        verdict = "passage"
        conflicting = passages[0]["conflicting_rule"]
        reasoning = details
    else:
        verdict = "cleared"
        conflicting = None
        reasoning = (f"no conflict with the {len(active)} active rule(s) "
                     "read; cleared for probation")

    entries = rulebook.entries()
    record = verdicts.append(
        rule_id=rule_id, verdict=verdict, judged=judged, reasoning=reasoning,
        conflicting_rule_id=conflicting, safe_passages=passages,
        conflicts=conflicts, rules_read=[e.rule_id for e in active],
        proposal_hash=proposed.entry_hash,
        rulebook_entries=len(entries),
        rulebook_head=entries[-1].entry_hash if entries else GENESIS_PREV_HASH,
        ladder_version=ladder_version.version,
        ladder_hash=ladder_version.entry_hash,
        judge_model=judge_model, judge_tokens=judge_tokens,
    )
    if verdict in ("cleared", "passage"):
        rulebook.transition(rule_id, "probation", verdict=record.verdict_id)
    elif verdict == "rejected":
        rulebook.transition(rule_id, "rejected", verdict=record.verdict_id)
    # Escalated: the rule stays proposed. The human seat is not the
    # referee's to fill, and no agent breaks the tie for him.
    return record


def main(argv: list[str] | None = None) -> int:
    """CLI: referee proposed rules, mechanical checks only.

    ``python -m loop_harness.referee [--rulebook rulebook.jsonl]
    [--ladder ladder.jsonl] [--verdicts referee.jsonl] [--rule <id> ...]``.
    With no ``--rule`` every proposed rule is judged, in book order.
    Prints a JSON report; exit 0. The semantic remainder escalates:
    no judged referee is configured on the CLI.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rulebook", default="rulebook.jsonl")
    parser.add_argument("--ladder", default="ladder.jsonl")
    parser.add_argument("--verdicts", default="referee.jsonl")
    parser.add_argument("--rule", dest="rules", action="append", default=[],
                        help="one proposed rule id to judge (repeatable; "
                             "default: all proposed)")
    args = parser.parse_args(argv)

    book = Rulebook(args.rulebook)
    ladder = Ladder(args.ladder)
    store = VerdictStore(args.verdicts)
    if args.rules:
        rule_ids = args.rules
    else:
        latest: dict[str, RuleEntry] = {}
        for entry in book.entries():
            latest[entry.rule_id] = entry
        rule_ids = [e.rule_id for e in latest.values() if e.status == "proposed"]
    report = [review(book, ladder, store, rule_id).to_dict()
              for rule_id in rule_ids]
    print(json.dumps({"verdicts": report}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
