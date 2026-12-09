"""Rulebook store: append-only, hash-chained, with supersede chains."""

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from loop_harness.rulebook import Rulebook, RuleEntry

PROVENANCE = {
    "failure_signature": "exit_1:boom",
    "evidence": "attempt 2 failed with exit_1:boom on trivial-fail",
    "source": "judge",
}


def _propose(book, rule_id="rule-a", text="never retry the same signature twice"):
    return book.propose(rule_id, text, dict(PROVENANCE))


def test_propose_and_read_round_trip(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    e1 = _propose(book)
    e2 = _propose(book, "rule-b", "cap the whole run, never one step")
    assert len(book) == 2
    assert e1.seq == 1 and e2.seq == 2
    assert e1.status == "proposed" and e1.version == 1
    assert e2.prev_hash == e1.entry_hash
    assert e1.supersedes is None and e1.superseded_by is None and e1.verdict is None

    entries = book.entries()
    assert [e.rule_id for e in entries] == ["rule-a", "rule-b"]
    assert entries[0].provenance == PROVENANCE
    assert book.current("rule-a") == e1
    assert book.current("missing") is None

    # A fresh store over the same file verifies the chain and reads the same.
    reopened = Rulebook(tmp_path / "rulebook.jsonl")
    assert [e.entry_hash for e in reopened.entries()] == [e1.entry_hash, e2.entry_hash]


def test_entries_are_immutable():
    entry = RuleEntry(
        rule_id="r", version=1, text="t", provenance=dict(PROVENANCE),
        status="proposed", supersedes=None, superseded_by=None, verdict=None,
        seq=1, prev_hash="0" * 64, entry_hash="a" * 64,
    )
    with pytest.raises(FrozenInstanceError):
        entry.text = "rewritten history"


def test_store_has_no_mutation_api(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    assert not hasattr(book, "update")
    assert not hasattr(book, "delete")
    assert not hasattr(book, "remove")


def test_editing_an_entry_breaks_the_chain(tmp_path):
    path = tmp_path / "rulebook.jsonl"
    book = Rulebook(path)
    _propose(book)
    _propose(book, "rule-b", "cap the whole run")
    lines = path.read_text().splitlines()
    lines[0] = lines[0].replace("never retry", "always retry")
    path.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        Rulebook(path)


def test_deleting_an_entry_breaks_the_chain(tmp_path):
    path = tmp_path / "rulebook.jsonl"
    book = Rulebook(path)
    _propose(book)
    _propose(book, "rule-b", "cap the whole run")
    lines = path.read_text().splitlines()
    path.write_text(lines[1] + "\n")  # first entry gone
    with pytest.raises(ValueError, match="seq 2, expected 1"):
        Rulebook(path)


def test_propose_validates_inputs(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    with pytest.raises(ValueError, match="rule id"):
        book.propose("", "text", dict(PROVENANCE))
    with pytest.raises(ValueError, match="rule id"):
        book.propose("bad id!", "text", dict(PROVENANCE))
    with pytest.raises(ValueError, match="non-empty string"):
        book.propose("rule-a", "   ", dict(PROVENANCE))
    with pytest.raises(ValueError, match="provenance needs"):
        book.propose("rule-a", "text", {"evidence": "only evidence"})
    with pytest.raises(ValueError, match="non-empty string"):
        book.propose("rule-a", "text", {"failure_signature": None, "evidence": "  "})
    with pytest.raises(ValueError, match="unknown keys"):
        book.propose("rule-a", "text", {**PROVENANCE, "surprise": 1})
    _propose(book)
    with pytest.raises(ValueError, match="already exists"):
        _propose(book)  # a rule id is born once


def test_transition_walks_statuses_and_records_the_verdict(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    proposed = _propose(book)
    probation = book.transition("rule-a", "probation", verdict="verdict-1")
    assert probation.version == 2
    assert probation.status == "probation"
    assert probation.verdict == "verdict-1"
    assert probation.supersedes == proposed.entry_hash
    assert probation.text == proposed.text  # a move keeps the rule text
    assert probation.provenance == proposed.provenance
    active = book.transition("rule-a", "active", verdict="verdict-2")
    assert active.version == 3 and active.status == "active"
    assert active.supersedes == probation.entry_hash
    assert book.current("rule-a") == active
    assert [e.status for e in book.entries("rule-a")] == ["proposed", "probation", "active"]
    assert book.active_rules() == [active]


def test_transition_rejects_bad_moves(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _propose(book)
    with pytest.raises(ValueError, match="unknown rule status"):
        book.transition("rule-a", "sleeping")
    with pytest.raises(ValueError, match="unknown rule"):
        book.transition("rule-z", "probation")
    with pytest.raises(ValueError, match="already proposed"):
        book.transition("rule-a", "proposed")
    with pytest.raises(ValueError, match="only through supersede"):
        book.transition("rule-a", "superseded")
    book.transition("rule-a", "rejected", verdict="verdict-9")
    with pytest.raises(ValueError, match="is rejected; it cannot move again"):
        book.transition("rule-a", "probation")


def test_supersede_chain_across_rule_ids(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    a = _propose(book, "rule-a", "never retry the same signature twice")
    book.transition("rule-a", "active")
    closing, opening = book.supersede(
        "rule-a", "rule-b", "never retry the same signature twice without a new fact",
        dict(PROVENANCE),
    )
    assert closing.status == "superseded"
    assert closing.superseded_by == "rule-b"
    assert closing.version == 3
    assert opening.rule_id == "rule-b" and opening.version == 1
    assert opening.status == "proposed"
    assert opening.supersedes == closing.entry_hash
    assert book.current("rule-a") == closing
    assert book.current("rule-b") == opening
    # The chain is followable: rule-b's first entry names rule-a's last.
    assert opening.supersedes == book.entries("rule-a")[-1].entry_hash

    # A second supersede extends the lineage: rule-b -> rule-c.
    closing_b, opening_c = book.supersede(
        "rule-b", "rule-c", "never retry without a new fact, ever", dict(PROVENANCE),
    )
    assert closing_b.superseded_by == "rule-c"
    assert opening_c.supersedes == closing_b.entry_hash
    assert book.current("rule-b").status == "superseded"
    # Superseded rules are closed: neither end can move again.
    with pytest.raises(ValueError, match="is superseded; it cannot move again"):
        book.transition("rule-a", "probation")
    with pytest.raises(ValueError, match="already superseded"):
        book.supersede("rule-a", "rule-d", "text", dict(PROVENANCE))


def test_supersede_rejects_bad_calls(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _propose(book, "rule-a")
    _propose(book, "rule-b")
    with pytest.raises(ValueError, match="unknown rule"):
        book.supersede("rule-z", "rule-c", "text", dict(PROVENANCE))
    with pytest.raises(ValueError, match="needs a new id"):
        book.supersede("rule-a", "rule-b", "text", dict(PROVENANCE))


def test_active_rules_only_lists_active(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    _propose(book, "rule-a")
    _propose(book, "rule-b")
    _propose(book, "rule-c")
    book.transition("rule-a", "probation")
    book.transition("rule-a", "active")
    book.transition("rule-b", "rejected")
    assert [e.rule_id for e in book.active_rules()] == ["rule-a"]


def test_empty_rulebook_reads_empty(tmp_path):
    book = Rulebook(tmp_path / "rulebook.jsonl")
    assert len(book) == 0
    assert book.entries() == []
    assert book.active_rules() == []
    # No file is created until the first rule is proposed.
    assert not (tmp_path / "rulebook.jsonl").exists()


def test_shipped_ladder_file_is_not_a_rulebook():
    # Sanity: the repo's ladder.jsonl must not parse as a rulebook.
    path = Path(__file__).parent.parent / "ladder.jsonl"
    with pytest.raises(ValueError, match="not a valid entry"):
        Rulebook(path)
