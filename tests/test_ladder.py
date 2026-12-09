"""Priority ladder: versioned settled pairs, lookup, signature rule."""

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from loop_harness.ladder import Ladder, LadderVersion

V1_PAIRS = [
    ("correctness of measurement", "speed"),
    ("safety", "convenience"),
    ("health and safety", "money and property"),
]


def _shipped_ladder_path():
    return Path(__file__).parent.parent / "ladder.jsonl"


def test_shipped_v1_ladder_loads_and_covers_the_settled_pairs():
    ladder = Ladder(_shipped_ladder_path())
    assert len(ladder) == 1
    current = ladder.current()
    assert current.version == 1
    assert current.signed_by == "Muhammad Abdullah Shah"
    assert list(current.pairs) == [tuple(p) for p in V1_PAIRS]
    assert current.values() == [
        "correctness of measurement", "speed", "safety", "convenience",
        "health and safety", "money and property",
    ]
    # Each settled pair resolves both ways.
    assert ladder.relation("correctness of measurement", "speed") == "above"
    assert ladder.relation("speed", "correctness of measurement") == "below"
    assert ladder.relation("safety", "convenience") == "above"
    assert ladder.relation("health and safety", "money and property") == "above"
    assert ladder.covers("safety", "convenience") is True


def test_uncovered_pairs_return_none_instead_of_a_guess():
    # The three pairs say nothing about correctness against safety, or
    # about money against speed: the ladder does not cover those, so the
    # referee must escalate rather than decide.
    ladder = Ladder(_shipped_ladder_path())
    assert ladder.relation("correctness of measurement", "safety") is None
    assert ladder.relation("money and property", "speed") is None
    assert ladder.relation("safety", "safety") is None  # a value vs itself
    assert ladder.covers("correctness of measurement", "safety") is False


def test_append_version_and_read_round_trip(tmp_path):
    ladder = Ladder(tmp_path / "ladder.jsonl")
    assert ladder.current() is None
    assert ladder.relation("a", "b") is None  # empty ladder covers nothing
    v1 = ladder.append_version(V1_PAIRS, signed_by="Muhammad Abdullah Shah",
                               note="v1")
    v2 = ladder.append_version(
        [("correctness of measurement", "speed"),
         ("safety", "convenience"),
         ("health and safety", "money and property"),
         ("safety", "money and property")],
        signed_by="Muhammad Abdullah Shah", note="v2: safety clarified",
    )
    assert v1.version == 1 and v2.version == 2
    assert v2.prev_hash == v1.entry_hash
    assert ladder.current() == v2
    assert len(ladder) == 2
    # Transitive closure: safety > money and property now follows from the
    # pairs even though only health-and-safety covered it in v1.
    assert ladder.relation("safety", "money and property") == "above"
    reopened = Ladder(tmp_path / "ladder.jsonl")
    assert [v.entry_hash for v in reopened.versions()] == [v1.entry_hash, v2.entry_hash]


def test_versions_are_immutable():
    version = LadderVersion(
        version=1, pairs=(("a", "b"),), signed_by="x", note=None,
        seq=1, prev_hash="0" * 64, entry_hash="a" * 64,
    )
    with pytest.raises(FrozenInstanceError):
        version.signed_by = "someone else"


def test_ladder_has_no_mutation_api(tmp_path):
    ladder = Ladder(tmp_path / "ladder.jsonl")
    assert not hasattr(ladder, "update")
    assert not hasattr(ladder, "delete")
    assert not hasattr(ladder, "remove")


def test_append_version_requires_a_signature(tmp_path):
    ladder = Ladder(tmp_path / "ladder.jsonl")
    with pytest.raises(ValueError, match="needs a signature"):
        ladder.append_version(V1_PAIRS, signed_by="")
    with pytest.raises(ValueError, match="needs a signature"):
        ladder.append_version(V1_PAIRS, signed_by="   ")
    assert len(ladder) == 0  # refused versions leave nothing behind


def test_append_version_validates_pairs(tmp_path):
    ladder = Ladder(tmp_path / "ladder.jsonl")
    with pytest.raises(ValueError, match="at least one pair"):
        ladder.append_version([], signed_by="x")
    with pytest.raises(ValueError, match="cannot sit above itself"):
        ladder.append_version([("speed", "speed")], signed_by="x")
    with pytest.raises(ValueError, match="duplicate ladder pair"):
        ladder.append_version([("a", "b"), ("a", "b")], signed_by="x")
    with pytest.raises(ValueError, match="form a cycle"):
        ladder.append_version([("a", "b"), ("b", "a")], signed_by="x")
    with pytest.raises(ValueError, match="form a cycle"):
        ladder.append_version([("a", "b"), ("b", "c"), ("c", "a")], signed_by="x")
    with pytest.raises(ValueError, match="must be non-empty strings"):
        ladder.append_version([("a", "")], signed_by="x")


def test_editing_a_version_breaks_the_chain(tmp_path):
    path = tmp_path / "ladder.jsonl"
    ladder = Ladder(path)
    ladder.append_version(V1_PAIRS, signed_by="x")
    ladder.append_version(V1_PAIRS, signed_by="x", note="v2")
    lines = path.read_text().splitlines()
    lines[0] = lines[0].replace('"speed"', '"haste"')
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        Ladder(path)


def test_deleting_a_version_breaks_the_chain(tmp_path):
    path = tmp_path / "ladder.jsonl"
    ladder = Ladder(path)
    ladder.append_version(V1_PAIRS, signed_by="x")
    ladder.append_version(V1_PAIRS, signed_by="x", note="v2")
    lines = path.read_text().splitlines()
    path.write_text(lines[1] + "\n")  # first version gone
    with pytest.raises(ValueError, match="version 2, expected 1"):
        Ladder(path)


def test_empty_ladder_reads_empty(tmp_path):
    ladder = Ladder(tmp_path / "ladder.jsonl")
    assert len(ladder) == 0
    assert ladder.versions() == []
    assert ladder.current() is None
    assert not (tmp_path / "ladder.jsonl").exists()
