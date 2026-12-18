# Loop Harness v2 pool report: sourcing, verification, difficulty

Date: 2026-12-18. Stage 2 part 1. No pilot runs yet.

## Preconditions done

- 403 insufficient_quota clean-stop: `call_actor_command` now treats
  403 with quota wording (DashScope shape) as rate-limited clean stop,
  same as 429. Bare 403 without quota wording stays ordinary failure.
  Tests added. Baseline 209 passed, now 217 passed.
- qwen3.8-max thinking_budget probe: cap 8000, thinking_budget=2000,
  attempt-shaped prompt. finish_reason stop, reasoning 765 tokens,
  content returned with repro code, total 1,163 tokens. Budget 2000
  adopted, same as qwen4-max. All 36 difficulty probe calls also
  finished stop, none truncated.

## Sourcing

Pipeline: `tools/source_tasks.py`. Closed issues with traceback
signature and snippet (issue code block, else fix-PR test literal),
cross-referenced merged fix PR, base is first parent of fix merge,
flags from issue text or fix-PR test diff. Verification gate:
`loop_harness/verify_candidate.py` plus patchpilot-verify workflow,
recorded repro in GitHub Actions Docker confinement, signature must
appear at base_commit and not at fix_commit.

Pyupgrade alone did not reach 18 verified. Per design fallback, pool
is two-library pyupgrade plus pyflakes (both AST tooling), labelled:
transfer claims weaken. Frozen set:
`task_sets/patchpilot-v2-pyupgrade-pyflakes.json`, 18 tasks.

Verified 18: pyupgrade 12 (52, 164, 182, 194, 215, 246, 303, 306,
437, 449, 461, 706), pyflakes 6 (401, 421, 674, 744, 764, 834).
194, 437, 744, 764, 834 carried from v1 and re-verified in the gate.

Rejected at sourcing, pyupgrade: 43 of 63 screened (no traceback
signature 26, no snippet, no cross-referenced merged fix PR, fix PR
not merged). Pyflakes: 72 rejected of 78 screened.
Rejected at verification gate include wrong-rewrite issues where the
signature is a runtime error after rewrite, not a CLI crash
(407, 489, 567, 766), fix still crashing on Python 3.12 (284),
snippet or flags not reproducing (134, 312, 465, 528, 144, 145, 206,
338). Deps drift found and pinned: old pyupgrade breaks against
current tokenize-rt, install now pins tokenize-rt<5 for pre-5 metadata.

## Difficulty screen, warning

One qwen3.8-max attempt per task, executed in confinement:
attempt 1 passed 0 of 18 (17 measured, 1 artifact download failed).
Attempt 2 with failure evidence in memory: passed 2 of 18
(pyupgrade-194, pyflakes-834). Probe tokens 30,378 + 31,162.

Distribution is floor-heavy, not mixed. Main failure modes: actor
guesses the wrong triggering snippet from signature alone, and calls
the `pyupgrade` binary, which is not on PATH in confinement
(recorded repros use `sys.executable -m pyupgrade`), and does not
know the required --pyXX-plus flag. Those last two are exactly the
kind of rule carry-over could teach across rounds, which is the v2
thesis, but round scores near floor make a growing gap hard to
measure. Pilot decision should weigh this: proceed as designed and
let transfer show itself, or give the actor the CLI invocation shape
in the task prompt for both arms equally before pilot.

## Commits

5d5f327 sourcing pipeline, verify gate, 403 fix. 20e59c0 deps pin and
flag inference. Set freeze and this report in the follow-up push.
