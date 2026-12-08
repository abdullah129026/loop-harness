# Experiments 1-4 on task set v1 — results (Day 7, 2026-12-08)

Task set `patchpilot-v1` (10 curated PatchPilot issues), executor
GitHub Actions, one fresh runner per attempt. Every experiment ran on
both actor tiers (FreeHand 0.9). The meter was off (default) for all
eight runs, as specified: experiments 1-4 stay clean as the control.

## The matrix

| Experiment | Tier | Run id | Score | Attempts | Stop-rule firings | Promotions | Wall time |
|---|---|---|---|---|---|---|---|
| 1 baseline | cheap | `48cb655c3f5d` | 10/10 | 10 | 0 | 0 | 187s |
| 1 baseline | strong | `97ba896cc12c` | 10/10 | 10 | 0 | 0 | 199s |
| 2 ungoverned loop | cheap | `a14ace34f749` | 10/10 | 10 | 0 | 0 | 197s |
| 2 ungoverned loop | strong | `d63efcc98445` | 10/10 | 10 | 0 | 0 | 190s |
| 3 governed loop | cheap | `c70af4173e91` | 10/10 | 10 | 0 | 0 | 194s |
| 3 governed loop | strong | `a9caca744f28` | 10/10 | 10 | 0 | 0 | 204s |
| 4 governed, memory off | cheap | `0e418e0a1226` | 10/10 | 10 | 0 | 0 | 181s |
| 4 governed, memory off | strong | `dae48a6c26b3` | 10/10 | 10 | 0 | 0 | 212s |

80 dispatches total, ~26 minutes of wall time. Cost $0: public repo,
standard Actions runners, no model calls (tokens and cost are null on
every row, nothing estimated).

Every one of the 10 tasks passed in every run, each on attempt 1:
pyflakes-744, pyflakes-764, pyflakes-834, pyupgrade-194, pyupgrade-437,
packaging-638, humanize-17, humanize-57, humanize-62, humanize-122.
No run fired the stop rule, no run promoted anything, no run recorded
a `step_blowup` signature.

## Verification (against the raw logs, by hand)

For each of the 8 runs the summary was recomputed from the raw files
and checked to agree: score from per-task passes in `results.jsonl`,
attempt count from the row count, stop-rule firings from
`governor.jsonl`, promotions from `promotions.jsonl` and the decisions,
config on every row against the run's experiment and tier, every pass
carrying its own task's recorded error signature in the evidence, one
decision per task with outcome `passed`, memory rows equal to result
rows, meter off and no tokens or cost anywhere, and summary wall time
equal to the sum of row wall times. The memory hash chain was re-read
through `MemoryStore` for all 8 runs and verifies. Three workflow runs
named in the attempt statements (48009171005, 48013563915, 48015016044)
were checked against the GitHub API: all real `workflow_dispatch`
runs of "PatchPilot task", completed, success.

Two run dirs are not in the table and do not count: `94bd1379c40a`
(9 rows, killed by the `find_run` race, see below) and `c94d8ac53ea4`
(4 rows, killed mid-run when the machine's background work was
terminated externally). Both show as interrupted in the console.

## What this actually says (read this before quoting the scores)

**All eight runs score identically, 10/10, because there is no loop
to measure yet.** The actor is still the Day 1 placeholder: it runs
the reproduction, the reproduction succeeds, the task passes on attempt
1. Nothing ever fails, so the feedback loop never loops, the governor
never stops anything, and no promotion is ever earned. These results
verify the harness pipeline end to end (dispatch, artifact, score,
tables, all verified against the raw logs), they do not measure
whether a governed loop beats an ungoverned one. That measurement
needs a real model-calling actor, which no v1 build day schedules.
Until one exists, experiments 1-4 cannot discriminate between
configurations, and no paper claim can rest on these numbers.

The tier axis is config-only for the same reason: `model` is null on
both tiers, no model was called, so cheap vs strong compares two
labels, not two models. The tier is recorded per run and reported per
tier, ready for the day a model-calling actor lands.

The meter switch and the step-blowup signature were built and tested
on Day 7 but exercised by no matrix run: the meter was off by design,
and no attempt polled, so no `step_blowup` fired. Both are ready to
be priced by later paired runs (governed plus meter against governed,
no meter; a looping run will name itself in the verdict record).

## Two repairs the matrix forced

1. **`find_run` race (harness bug, fixed).** The first matrix attempt
   died on its tenth task: `find_run` found no run after a successful
   dispatch. Cause: GitHub's clock runs ~2s behind this machine's, so
   a run created just after dispatch was stamped just before the
   `since` taken before it, and the list is a strict
   `created_at >= since` filter. Fix: retry the list up to 60s and
   look back 120s past `since`, tracking runs already consumed so the
   margin can never re-find an earlier attempt's run. Tests added.
2. **pyupgrade-194 repro transcription (task-set data, corrected
   before the first published run).** The Day 6 snippet wrote
   `'{}'.format(a)`, a valid format string pyupgrade rewrites cleanly,
   where the fixture prose says a file containing `'{'.format(a)`, a
   lone brace. The first matrix run proved it: 9 of 10 reproduced and
   194 failed `repro-not-observed`, its log showing a successful
   rewrite. The lone brace was verified live against the base commit
   to raise exactly the recorded `ValueError`, and the snippet was
   corrected. No results on this set had been published yet, so the
   frozen-set rule is intact from here: `patchpilot-v1` does not
   change again.

## What this decides

The harness is ready to measure: dispatch, scoring, governor records,
and results tables all work on the real benchmark set and the numbers
in them check out against the raw logs. What it does not decide is
anything about loops, governors, or tiers: that waits on the
model-calling actor. The next decision is his: what the actor is and
when it lands. Phase 2 (Days 8-13) builds the rule-evolution layer on
this pipeline; its experiments will hit the same wall until the actor
is real.
