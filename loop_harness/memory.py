"""Memory: append-only store of every attempt, and the governor's release view.

Enforcement is in code, not convention:

- Entries are frozen dataclasses: nothing already written can be edited in
  memory, and the store exposes only ``append`` and read methods. There is
  no update or delete method to call, by any agent including the governor's
  tooling. A correction is a new entry, never an edit.
- Each entry carries a hash chained to the previous entry. Reading verifies
  the whole chain, so an edit or a deletion in the file is detected
  (``ValueError``) rather than silently accepted. That is what makes drift
  visible: if the loop's story about itself changes, the original entries
  disagree with it in writing.
- The actor never sees the store. It only receives a release view: earlier
  attempts on the same task, chosen by the governor. Day 5 owns the release
  policy; until then the release is every earlier attempt on that task.

The store records every attempt of every run, whatever the experiment
switches say: it is the run's audit record. The ``memory`` config switch
controls only whether the actor is *given* the release view (experiment 4
runs the loop with the view withheld, which is exactly what isolates what
memory contributes).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

GENESIS_PREV_HASH = "0" * 64


@dataclass(frozen=True)
class MemoryEntry:
    """One immutable attempt record.

    ``tried`` is the actor's own statement of what it did and why, taken
    from the attempt. ``seq`` is the entry's 1-based position in the file;
    ``prev_hash``/``entry_hash`` form the tamper-evident chain.
    """

    run_id: str
    task_id: str
    attempt_no: int
    tried: str
    evidence: str
    failure_signature: str | None
    tokens: int | None
    wall_time_s: float
    cost_estimated: float | None
    seq: int
    prev_hash: str
    entry_hash: str
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "attempt_no": self.attempt_no,
            "tried": self.tried,
            "evidence": self.evidence,
            "failure_signature": self.failure_signature,
            "tokens": self.tokens,
            "wall_time_s": self.wall_time_s,
            "cost_estimated": self.cost_estimated,
            "seq": self.seq,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "MemoryEntry":
        return cls(
            run_id=raw["run_id"],
            task_id=raw["task_id"],
            attempt_no=raw["attempt_no"],
            tried=raw["tried"],
            evidence=raw["evidence"],
            failure_signature=raw["failure_signature"],
            tokens=raw["tokens"],
            wall_time_s=raw["wall_time_s"],
            cost_estimated=raw["cost_estimated"],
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


class MemoryStore:
    """Append-only memory for one run, backed by a JSONL file.

    Only ``append`` writes. ``entries`` reads back and verifies the chain.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._entries: list[MemoryEntry] = self.entries() if self.path.exists() else []

    def __len__(self) -> int:
        return len(self._entries)

    def append(self, *, run_id: str, task_id: str, attempt_no: int, tried: str,
               evidence: str, failure_signature: str | None,
               tokens: int | None, wall_time_s: float,
               cost_estimated: float | None) -> MemoryEntry:
        seq = len(self._entries) + 1
        prev_hash = self._entries[-1].entry_hash if self._entries else GENESIS_PREV_HASH
        entry = MemoryEntry(
            run_id=run_id,
            task_id=task_id,
            attempt_no=attempt_no,
            tried=tried,
            evidence=evidence,
            failure_signature=failure_signature,
            tokens=tokens,
            wall_time_s=wall_time_s,
            cost_estimated=cost_estimated,
            seq=seq,
            prev_hash=prev_hash,
            entry_hash="",
        )
        body = entry.to_dict()
        entry_hash = _entry_hash(body, prev_hash)
        entry = MemoryEntry(**{**body, "entry_hash": entry_hash})
        with self.path.open("a") as f:
            f.write(json.dumps(entry.to_dict()) + "\n")
        self._entries.append(entry)
        return entry

    def entries(self, task_id: str | None = None) -> list[MemoryEntry]:
        """All entries (or one task's), in write order, chain-verified.

        Raises ValueError if a line is malformed, a sequence number is out
        of order, a link is broken, or a stored hash does not recompute:
        the file was edited or truncated after the fact.
        """
        if not self.path.exists():
            return []
        entries: list[MemoryEntry] = []
        prev_hash = GENESIS_PREV_HASH
        for line_no, line in enumerate(self.path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
                entry = MemoryEntry.from_dict(raw)
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError(f"memory file {self.path}: line {line_no} is not a valid entry") from exc
            if entry.seq != len(entries) + 1:
                raise ValueError(
                    f"memory file {self.path}: line {line_no} has seq {entry.seq}, "
                    f"expected {len(entries) + 1} (entries were deleted or reordered)"
                )
            if entry.prev_hash != prev_hash:
                raise ValueError(
                    f"memory file {self.path}: line {line_no} breaks the hash chain "
                    "(an earlier entry was edited or removed)"
                )
            if entry.entry_hash != _entry_hash(entry.to_dict(), prev_hash):
                raise ValueError(
                    f"memory file {self.path}: line {line_no} hash mismatch "
                    "(the entry was edited after it was written)"
                )
            entries.append(entry)
            prev_hash = entry.entry_hash
        return [e for e in entries if task_id is None or e.task_id == task_id]


def release_view(store: MemoryStore, task_id: str, attempt_no: int) -> list[MemoryEntry]:
    """The governor's release for one attempt: earlier attempts on this task.

    Only what the governor releases reaches the actor. The view never
    includes the current attempt, other tasks, or anything outside the store.
    """
    return [e for e in store.entries(task_id) if e.attempt_no < attempt_no]
