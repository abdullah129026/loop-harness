from loop_harness.patchpilot import ReproResult
from loop_harness.verify_candidate import verify

CAND = {
    "id": "pyupgrade-1", "owner": "asottile", "repo": "pyupgrade",
    "number": 1, "base_commit": "a" * 40, "fix_commit": "b" * 40,
    "fix_pr": 2, "error_signature": "ValueError: boom",
    "repro_code": "print('x')\n",
}


def _runner(base_hit, fix_hit):
    def run(entry, workdir):
        hit = base_hit if entry.base_commit == "a" * 40 else fix_hit
        return ReproResult(reproduced=hit, exit_code=1 if hit else 0,
                           log="ValueError: boom" if hit else "clean")
    return run


def test_verified_when_base_hits_and_fix_clean():
    out = verify(CAND, run=_runner(True, False))
    assert out["verified"] is True


def test_not_verified_when_fix_still_hits():
    out = verify(CAND, run=_runner(True, True))
    assert out["verified"] is False


def test_not_verified_when_base_misses():
    out = verify(CAND, run=_runner(False, False))
    assert out["verified"] is False


def test_probe_rejects_signature_literal():
    out = verify(CAND, repro_override="print('ValueError: boom')",
                 run=_runner(True, False))
    assert out["reproduced"] is False
    assert "literal" in out["reason"]
