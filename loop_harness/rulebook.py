"""Rulebook: the append-only, versioned store of the rules the loop may learn.

Phase 2 (master build prompt 0.8): the rule evolution layer. Every rule is
an immutable entry: an id, the rule text, its provenance (the failure and
evidence that produced it), a status, and the referee verdict that moved it
there. A rule change is a new entry superseding the old one, never an edit.

Enforcement is in code, not convention, the same shape as the memory store:

- Entries are frozen dataclasses and the store exposes only ``propose``,
  ``transition`` and ``supersede`` as writers. There is no update or delete
  method to call, by any agent including the governor's tooling.
- Each entry carries a hash chained to the previous entry. Reading verifies
  the whole chain, so an edit or a deletion in the file is detected
  (``ValueError``) rather than silently accepted.
- A rule's versions share one id and form a supersede chain: every new
  entry names the entry hash it replaces. The current state of a rule is
  its latest entry. ``supersede`` closes one rule (status ``superseded``,
  naming the rule that replaced it) and opens its replacement as a new
  proposed rule whose first entry supersedes the closed rule's last entry,
  so a lineage can be followed across rule ids.

The store enforces shape and terminality only: valid statuses, a rule id
born once, no movement out of a terminal status (``rejected``,
``superseded``), and ``superseded`` reachable only through ``supersede``,
which records what replaced the rule. Which transitions are legal in the
workflow (proposed -> probation -> active, who may move a rule) belongs
to the referee (Day 10) and the governor (Day 11), not to this store.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

GENESIS_PREV_HASH = "0" * 64

RULE_STATUSES = ("proposed", "probation", "active", "rejected", "superseded")
TERMINAL_STATUSES = ("rejected", "superseded")

_RULE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")

_PROVENANCE_KEYS = {"failure_signature", "evidence", "source", "claim"}

# A structured claim (Day 10) lets the referee check conflicts mechanically:
# the condition the rule applies in, the action it prescribes, whether it
# prescribes doing it (1) or not doing it (-1), the ladder value it serves,
# and the situation it covers. Optional: judge proposals scope themselves by
# failure signature instead, and the referee derives their claim.
_CLAIM_KEYS = {"condition", "action", "polarity", "value", "situation"}


@dataclass(frozen=True)
class RuleEntry:
    """One immutable version of one rule.

    ``version`` is 1-based per rule id. ``supersedes`` is the entry hash of
    the entry this entry replaces (same rule for a status move, the closed
    rule's last entry for a replacement's first entry). ``superseded_by``
    is set only on a rule's closing entry and names the rule that replaced
    it. ``verdict`` is the id of the record that moved the rule to this
    status (a referee verdict id, or a probation result id when the
    governor promoted or rejected it, Day 11), or None when no such
    record was involved.
    """

    rule_id: str
    version: int
    text: str
    provenance: dict
    status: str
    supersedes: str | None
    superseded_by: str | None
    verdict: str | None
    seq: int
    prev_hash: str
    entry_hash: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "version": self.version,
            "text": self.text,
            "provenance": self.provenance,
            "status": self.status,
            "supersedes": self.supersedes,
            "superseded_by": self.superseded_by,
            "verdict": self.verdict,
            "seq": self.seq,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "RuleEntry":
        return cls(
            rule_id=raw["rule_id"],
            version=raw["version"],
            text=raw["text"],
            provenance=raw["provenance"],
            status=raw["status"],
            supersedes=raw["supersedes"],
            superseded_by=raw["superseded_by"],
            verdict=raw["verdict"],
            seq=raw["seq"],
            prev_hash=raw["prev_hash"],
            entry_hash=raw["entry_hash"],
            timestamp=raw["timestamp"],
        )


def _entry_hash(entry: dict, prev_hash: str) -> str:
    """Hash of one entry chained to the previous entry's hash."""
    payload = {k: v for k, v in entry.items() if k not in ("entry_hash", "timestamp")}
    payload["prev_hash"] = prev_hash
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _validate_rule_id(rule_id: str) -> None:
    if not isinstance(rule_id, str) or not _RULE_ID_RE.match(rule_id):
        raise ValueError(
            f"rule id must be a non-empty string of letters, digits, '-' or '_', "
            f"got {rule_id!r}"
        )


def _validate_text(text: str) -> None:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("rule text must be a non-empty string")


def _validate_provenance(provenance: dict) -> None:
    if not isinstance(provenance, dict):
        raise ValueError("provenance must be a dict")
    unknown = set(provenance) - _PROVENANCE_KEYS
    if unknown:
        raise ValueError(f"provenance has unknown keys: {sorted(unknown)}")
    if "failure_signature" not in provenance or "evidence" not in provenance:
        raise ValueError("provenance needs 'failure_signature' and 'evidence'")
    signature = provenance["failure_signature"]
    if signature is not None and not isinstance(signature, str):
        raise ValueError("provenance 'failure_signature' must be a string or null")
    if not isinstance(provenance["evidence"], str) or not provenance["evidence"].strip():
        raise ValueError("provenance 'evidence' must be a non-empty string")
    source = provenance.get("source")
    if source is not None and not isinstance(source, str):
        raise ValueError("provenance 'source' must be a string or null")
    claim = provenance.get("claim")
    if claim is not None:
        if not isinstance(claim, dict):
            raise ValueError("provenance 'claim' must be a dict or null")
        unknown_claim = set(claim) - _CLAIM_KEYS
        if unknown_claim:
            raise ValueError(f"claim has unknown keys: {sorted(unknown_claim)}")
        for key in ("condition", "action", "value", "situation"):
            value = claim.get(key)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"claim '{key}' must be a non-empty string or null")
        if claim.get("polarity") not in (None, 1, -1):
            raise ValueError("claim 'polarity' must be 1, -1 or null")


class Rulebook:
    """Append-only rulebook for the whole project, backed by a JSONL file.

    Unlike the memory store (one file per run), the rulebook persists across
    runs: rules learned in one run are the starting point of the next. Only
    ``propose``, ``transition`` and ``supersede`` write.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._entries: list[RuleEntry] = self.entries() if self.path.exists() else []

    def __len__(self) -> int:
        return len(self._entries)

    def _append_entry(self, *, rule_id: str, version: int, text: str,
                      provenance: dict, status: str, supersedes: str | None,
                      superseded_by: str | None,
                      verdict: str | None) -> RuleEntry:
        seq = len(self._entries) + 1
        prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_PREV_HASH
        entry = RuleEntry(
            rule_id=rule_id,
            version=version,
            text=text,
            provenance=provenance,
            status=status,
            supersedes=supersedes,
            superseded_by=superseded_by,
            verdict=verdict,
            seq=seq,
            prev_hash=prev_hash,
            entry_hash="",
        )
        body = entry.to_dict()
        entry_hash = _entry_hash(body, prev_hash)
        entry = RuleEntry.from_dict({**body, "entry_hash": entry_hash})
        with self.path.open("a") as f:
            f.write(json.dumps(entry.to_dict()) + "\n")
        self._entries.append(entry)
        return entry

    def propose(self, rule_id: str, text: str, provenance: dict) -> RuleEntry:
        """Born a rule: first entry, status ``proposed``.

        A rule id is born once. Later changes are new entries via
        ``transition`` (same rule) or ``supersede`` (replacement rule).
        """
        _validate_rule_id(rule_id)
        _validate_text(text)
        _validate_provenance(provenance)
        if self.current(rule_id) is not None:
            raise ValueError(
                f"rule {rule_id!r} already exists; change it with transition() "
                f"or supersede()"
            )
        return self._append_entry(
            rule_id=rule_id, version=1, text=text, provenance=dict(provenance),
            status="proposed", supersedes=None, superseded_by=None, verdict=None,
        )

    def transition(self, rule_id: str, status: str,
                   verdict: str | None = None) -> RuleEntry:
        """Move a rule to a new status: a new entry superseding its latest.

        ``verdict`` is the referee verdict id that moved it, when one did.
        ``superseded`` is not a transition: use ``supersede`` so the record
        names what replaced the rule.
        """
        if status not in RULE_STATUSES:
            raise ValueError(
                f"unknown rule status {status!r}: expected one of {RULE_STATUSES}"
            )
        if status == "superseded":
            raise ValueError(
                "a rule becomes 'superseded' only through supersede(), "
                "which records what replaced it"
            )
        if verdict is not None and not isinstance(verdict, str):
            raise ValueError("verdict must be a string or null")
        latest = self.current(rule_id)
        if latest is None:
            raise ValueError(f"unknown rule {rule_id!r}")
        if latest.status in TERMINAL_STATUSES:
            raise ValueError(
                f"rule {rule_id!r} is {latest.status}; it cannot move again"
            )
        if latest.status == status:
            raise ValueError(f"rule {rule_id!r} is already {status}")
        return self._append_entry(
            rule_id=rule_id, version=latest.version + 1, text=latest.text,
            provenance=latest.provenance, status=status,
            supersedes=latest.entry_hash, superseded_by=None, verdict=verdict,
        )

    def supersede(self, old_rule_id: str, new_rule_id: str, text: str,
                  provenance: dict) -> tuple[RuleEntry, RuleEntry]:
        """Replace one rule with another, as two entries in one call.

        The old rule gets a closing entry (status ``superseded``, naming the
        replacement); the new rule is born proposed, its first entry
        superseding the old rule's closing entry. Returns (closing, opening).
        """
        _validate_rule_id(new_rule_id)
        _validate_text(text)
        _validate_provenance(provenance)
        latest = self.current(old_rule_id)
        if latest is None:
            raise ValueError(f"unknown rule {old_rule_id!r}")
        if latest.status in TERMINAL_STATUSES:
            raise ValueError(
                f"rule {old_rule_id!r} is already {latest.status}; "
                f"it cannot be superseded again"
            )
        if self.current(new_rule_id) is not None:
            raise ValueError(
                f"rule {new_rule_id!r} already exists; a replacement needs a new id"
            )
        closing = self._append_entry(
            rule_id=old_rule_id, version=latest.version + 1, text=latest.text,
            provenance=latest.provenance, status="superseded",
            supersedes=latest.entry_hash, superseded_by=new_rule_id, verdict=None,
        )
        opening = self._append_entry(
            rule_id=new_rule_id, version=1, text=text, provenance=dict(provenance),
            status="proposed", supersedes=closing.entry_hash,
            superseded_by=None, verdict=None,
        )
        return closing, opening

    def entries(self, rule_id: str | None = None) -> list[RuleEntry]:
        """All entries (or one rule's), in write order, chain-verified.

        Raises ValueError if a line is malformed, a sequence number is out
        of order, a link is broken, or a stored hash does not recompute:
        the file was edited or truncated after the fact.
        """
        if not self.path.exists():
            return []
        entries: list[RuleEntry] = []
        prev_hash = GENESIS_PREV_HASH
        for line_no, line in enumerate(self.path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                entry = RuleEntry.from_dict(raw)
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError(f"rulebook file {self.path}: line {line_no} is not a valid entry") from exc
            if entry.seq != len(entries) + 1:
                raise ValueError(
                    f"rulebook file {self.path}: line {line_no} has seq {entry.seq}, "
                    f"expected {len(entries) + 1} (entries were deleted or reordered)"
                )
            if entry.prev_hash != prev_hash:
                raise ValueError(
                    f"rulebook file {self.path}: line {line_no} breaks the hash chain "
                    "(an earlier entry was edited or removed)"
                )
            if entry.entry_hash != _entry_hash(entry.to_dict(), prev_hash):
                raise ValueError(
                    f"rulebook file {self.path}: line {line_no} hash mismatch "
                    "(the entry was edited after it was written)"
                )
            entries.append(entry)
            prev_hash = entry.entry_hash
        return [e for e in entries if rule_id is None or e.rule_id == rule_id]

    def current(self, rule_id: str) -> RuleEntry | None:
        """A rule's latest entry, or None if the rule does not exist."""
        for entry in reversed(self.entries()):
            if entry.rule_id == rule_id:
                return entry
        return None

    def active_rules(self) -> list[RuleEntry]:
        """The latest entry of every rule currently active, in rule order."""
        latest: dict[str, RuleEntry] = {}
        for entry in self.entries():
            latest[entry.rule_id] = entry
        return [e for e in latest.values() if e.status == "active"]
