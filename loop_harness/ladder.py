"""Priority ladder: the settled value order, as versioned data.

Phase 2 (master build prompt 0.8): the lookup the third referee (Day 10)
applies when two rules collide. A ladder version is a set of settled
"above" pairs: (higher value, lower value). The lookup answers "above",
"below", or None when the ladder does not cover the pair at all, and an
uncovered collision escalates to the human, exactly as 0.8 requires.

The ladder holds ONLY what he settled, nothing more. Version 1 is the
three pairs from his 2026-11-21 examples: correctness of measurement above
speed, safety above convenience, health and safety above money and
property. Those pairs do not determine a total order (they say nothing, for
example, about correctness against safety), and this module does not invent
one: "health and safety" and "safety" stay two distinct values exactly as
he stated them, because merging them would be a decision for him. A new
version that merges them, adds a pair, or changes a rung needs his
signature, never a run-time decision by any agent.

Like everything else the ladder is append-only: versions are entries in a
hash-chained JSONL file, a change is a new version entry, never an edit.
The committed file is the ladder; always read the latest committed file
before appending a version, or the chain forks.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

GENESIS_PREV_HASH = "0" * 64


def _closure(pairs: tuple[tuple[str, str], ...]) -> set[tuple[str, str]]:
    """Transitive closure of the "above" pairs."""
    above = set(pairs)
    changed = True
    while changed:
        changed = False
        for a, b in list(above):
            for c, d in list(above):
                if b == c and (a, d) not in above:
                    above.add((a, d))
                    changed = True
    return above


@dataclass(frozen=True)
class LadderVersion:
    """One immutable version of the ladder.

    ``pairs`` are (higher, lower) value names, in settled order.
    ``signed_by`` names who authorized this version; a version without a
    signature is not a version. ``note`` records why the version exists.
    """

    version: int
    pairs: tuple[tuple[str, str], ...]
    signed_by: str
    note: str | None
    seq: int
    prev_hash: str
    entry_hash: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "pairs": [[higher, lower] for higher, lower in self.pairs],
            "signed_by": self.signed_by,
            "note": self.note,
            "seq": self.seq,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "LadderVersion":
        return cls(
            version=raw["version"],
            pairs=tuple((higher, lower) for higher, lower in raw["pairs"]),
            signed_by=raw["signed_by"],
            note=raw["note"],
            seq=raw["seq"],
            prev_hash=raw["prev_hash"],
            entry_hash=raw["entry_hash"],
            timestamp=raw["timestamp"],
        )

    def relation(self, a: str, b: str) -> str | None:
        """How ``a`` stands against ``b``: "above", "below", or None.

        None means the ladder does not cover this pair: the referee must
        escalate rather than decide. A value against itself has no relation.
        """
        if a == b:
            return None
        above = _closure(self.pairs)
        if (a, b) in above:
            return "above"
        if (b, a) in above:
            return "below"
        return None

    def covers(self, a: str, b: str) -> bool:
        """True when the ladder settles the order of ``a`` and ``b``."""
        return self.relation(a, b) is not None

    def values(self) -> list[str]:
        """Every value the version mentions, in first-seen order."""
        seen: list[str] = []
        for higher, lower in self.pairs:
            for value in (higher, lower):
                if value not in seen:
                    seen.append(value)
        return seen


def _entry_hash(entry: dict, prev_hash: str) -> str:
    """Hash of one entry chained to the previous entry's hash."""
    payload = {k: v for k, v in entry.items() if k not in ("entry_hash", "timestamp")}
    payload["prev_hash"] = prev_hash
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _validate_pairs(pairs) -> tuple[tuple[str, str], ...]:
    if not pairs:
        raise ValueError("a ladder version needs at least one pair")
    normalized: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pair in pairs:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"each ladder pair must be (higher, lower), got {pair!r}")
        higher, lower = pair
        for value in (higher, lower):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"ladder values must be non-empty strings, got {value!r}")
        if higher == lower:
            raise ValueError(f"a value cannot sit above itself: {higher!r}")
        if (higher, lower) in seen:
            raise ValueError(f"duplicate ladder pair: {(higher, lower)!r}")
        seen.add((higher, lower))
        normalized.append((higher, lower))
    if any(a == b for a, b in _closure(tuple(normalized))):
        raise ValueError("ladder pairs form a cycle: no value can sit above itself")
    return tuple(normalized)


class Ladder:
    """Append-only ladder, backed by a JSONL file. Only ``append_version`` writes."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._versions: list[LadderVersion] = self.versions() if self.path.exists() else []

    def __len__(self) -> int:
        return len(self._versions)

    def append_version(self, pairs, signed_by: str,
                       note: str | None = None) -> LadderVersion:
        """Append a new ladder version. A version without a signature is refused.

        Changing a rung is a new version and needs his signature: pass his
        name (or the record of his approval) as ``signed_by``.
        """
        normalized = _validate_pairs(pairs)
        if not isinstance(signed_by, str) or not signed_by.strip():
            raise ValueError(
                "a ladder version needs a signature: pass who authorized it "
                "as signed_by (a change needs his signature)"
            )
        if note is not None and not isinstance(note, str):
            raise ValueError("note must be a string or null")
        version = len(self._versions) + 1
        seq = version
        prev_hash = self._versions[-1].entry_hash if self._versions else GENESIS_PREV_HASH
        entry = LadderVersion(
            version=version,
            pairs=normalized,
            signed_by=signed_by,
            note=note,
            seq=seq,
            prev_hash=prev_hash,
            entry_hash="",
        )
        body = entry.to_dict()
        entry_hash = _entry_hash(body, prev_hash)
        entry = LadderVersion.from_dict({**body, "entry_hash": entry_hash})
        with self.path.open("a") as f:
            f.write(json.dumps(entry.to_dict()) + "\n")
        self._versions.append(entry)
        return entry

    def versions(self) -> list[LadderVersion]:
        """All versions, in order, chain-verified.

        Raises ValueError if a line is malformed, a sequence number is out
        of order, a link is broken, or a stored hash does not recompute:
        the file was edited or truncated after the fact.
        """
        if not self.path.exists():
            return []
        versions: list[LadderVersion] = []
        prev_hash = GENESIS_PREV_HASH
        for line_no, line in enumerate(self.path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                entry = LadderVersion.from_dict(raw)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"ladder file {self.path}: line {line_no} is not a valid version") from exc
            if entry.seq != len(versions) + 1 or entry.version != len(versions) + 1:
                raise ValueError(
                    f"ladder file {self.path}: line {line_no} has version {entry.version}, "
                    f"expected {len(versions) + 1} (versions were deleted or reordered)"
                )
            if entry.prev_hash != prev_hash:
                raise ValueError(
                    f"ladder file {self.path}: line {line_no} breaks the hash chain "
                    "(an earlier version was edited or removed)"
                )
            if entry.entry_hash != _entry_hash(entry.to_dict(), prev_hash):
                raise ValueError(
                    f"ladder file {self.path}: line {line_no} hash mismatch "
                    "(the version was edited after it was written)"
                )
            versions.append(entry)
            prev_hash = entry.entry_hash
        return versions

    def current(self) -> LadderVersion | None:
        """The latest version, or None if the ladder is empty."""
        versions = self.versions()
        return versions[-1] if versions else None

    def relation(self, a: str, b: str) -> str | None:
        """How ``a`` stands against ``b`` in the current version, or None."""
        current = self.current()
        return current.relation(a, b) if current is not None else None

    def covers(self, a: str, b: str) -> bool:
        """True when the current ladder settles the order of ``a`` and ``b``."""
        return self.relation(a, b) is not None
