# Experiments 5-7 and the Phase 2 results (Day 13, 2026-12-14)

This is the second half of the results record. The first half,
experiments 1-4, is in `results/experiments-1-4-day7.md`. Phase 2
(master build prompt 0.8) added the rule evolution layer on top of the
v1 pipeline: a rule-proposing judge, a third referee judging proposals
against the full active rulebook and the priority ladder, probation
replay against the past-case library, and governor promotion from the
replay numbers. Experiments 5-7 ran that layer on the same frozen task
set, `patchpilot-v1`, executor GitHub Actions, both actor tiers, meter
off, max 3 attempts per task.

Read the caveat before quoting any number below. It is the same wall
Day 7 hit, and it decides what these results can and cannot say.

## The matrix

| Experiment | Tier | Run id | Score | Attempts | Proposed | Referee verdicts | Probation | Activated | Wrongly rejected | Wall time |
|---|---|---|---|---|---|---|---|---|---|---|
| 5 rule learning, referee off | cheap | `309c1f694955` | 10/10 | 10 | 0 | 0 | 0 | 0 | 0 | 198s |
| 5 rule learning, referee off | strong | `a55703c8e876` | 10/10 | 10 | 0 | 0 | 0 | 0 | 0 | 185s |
| 6 rule learning, referee on | cheap | `04fb903f3a75` | 10/10 | 10 | 0 | 0 | 0 | 0 | 0 | 204s |
| 6 rule learning, referee on | strong | `bfc5d0399b4b` | 10/10 | 10 | 0 | 0 | 0 | 0 | 0 | 206s |
| 7 referee on, judged cases feed learning | cheap | `832c163fa32d` | 10/10 | 10 | 0 | 0 | 0 | 0 | 0 | 200s |
| 7 referee on, judged cases feed learning | strong | `0c8fd7268b3f` | 10/10 | 10 | 0 | 0 | 0 | 0 | 0 | 221s |

60 dispatches, 1,214 seconds of summed run wall time. Cost $0: public
repo, standard Actions runners, no model calls. Tokens and cost are
null on every row, nothing estimated. Cost per experiment is $0 and
cost per success is $0, which says nothing about what either will be
once a model is in the loop.

Every run started from identical rulebook state, recorded in each
run's `rule_learning.json`: 6 rulebook entries, head `8429175db3f0`,
two active rules (`rule-exit-1-no-output` and
`rule-exit-1-repro-not-observed`), ladder v1. Each run learned into
its own copy of the four rule logs inside its run dir, so no
experiment mutated the committed book and 5 vs 6 really did start
from the same place. The probation library for each run held 141
cases (the 23 run dirs that existed before the matrix, plus the run
itself).

## The Phase 2 numbers that were asked for

- **Score per experiment:** 10/10 for 5, 6 and 7, on both tiers. No
  task failed in any run, every pass was attempt 1, no stop rule
  fired, nothing was promoted, no `step_blowup` signature appeared.
- **Bad rules blocked by the referee:** 0 in the matrix, because the
  judge proposed 0 rules. There was nothing to block. Experiment 5
  against 6, the comparison meant to price the referee, prices
  nothing yet.
- **Good work wrongly rejected, with and without the referee:** 0
  and 0, for the same reason. No rule reached probation in any
  matrix run, so the wrongly-rejected count was never exercised
  there.
- **Escalations:** 0 in the matrix and 0 in the live layer history
  below. No proposal has yet collided with an active rule, touched
  safety, or hit a pair the ladder does not cover, outside the
  hand-checked test fixtures.
- **Safe passages:** 0 written, 0 driven through. Passage use, and
  whether a passage becomes a loophole, is unmeasured.
- **Drift:** none observed, and none could be. The rulebook at the
  end of every matrix run is byte-identical to the one at the start
  (the per-run copies match the committed logs exactly), and the
  score never moved across experiments 1-7. Whether rules learned in
  later runs raise or lower the score is still an open question, not
  an answered one.
- **Regression events:** 0 across all 14 published runs (experiments
  1-7, both tiers, 140 dispatches). No task that passed under one
  configuration failed under another. Every task passed every time,
  which is exactly the problem described below.

## What the layer did on real recorded failures (Days 9-11)

The matrix proposed nothing, but the layer itself has run for real on
the recorded logs, and that history is part of the Phase 2 record:

- Day 9, the judge over all 17 then-recorded runs (114 rows) proposed
  exactly two rules, one per novel failure signature:
  `rule-exit-1-no-output` (14 cases) and
  `rule-exit-1-repro-not-observed` (1 case). A second pass proposed
  nothing; both signatures were already covered.
- Day 10, the referee cleared both to probation, mechanically, no
  judged verdicts. The active rulebook was empty, so there was
  nothing to conflict with. Neither touched safety, so no escalation
  was owed.
- Day 11, probation replayed both against the 125-case library then
  on record. `rule-exit-1-no-output` caught 21 recorded cases,
  `rule-exit-1-repro-not-observed` caught its 1, both rejected zero
  passing work, and the governor promoted both to active from those
  numbers.

Two flags from those days still stand, unchanged by Day 13:

1. `rule-exit-1-repro-not-observed` is active even though its target
   failure no longer exists. The pyupgrade-194 repro transcription
   was fixed on Day 7 before the first published run, and every
   published run since has passed that task. Probation judged catch
   plus no rejected good work against a library that still holds the
   one recorded case, so activation was correct under 0.8. Retiring
   the rule as stale is a human call, not something the layer does
   silently.
2. The priority ladder holds only the three pairs settled on
   2026-11-21 (correctness of measurement above speed, safety above
   convenience, health and safety above money and property). It is
   not a total order. A collision between values it does not rank,
   correctness against safety say, returns no answer and escalates.
   Adding pairs or ordering the values is a ladder v2 that needs a
   signature.

## Verification (against the raw logs, by hand)

On Day 13 every published run, experiments 1-7 on both tiers, was
recomputed from its raw files rather than trusted from its summary.
For each of the 14 runs: score from per-task passes in
`results.jsonl`, attempt count from the row count, every row passed
on attempt 1 with no failure signature and no judged flag, every
pass carrying its own task's recorded error signature in the
evidence, config on every row matching the run's experiment and
tier, model null and meter off, tokens and cost null, summary wall
time equal to the sum of row wall times, one governor decision per
task with outcome `passed`, stop-rule firings and promotions zero,
and memory rows equal to result rows with the hash chain re-read
through `MemoryStore`. For the six Phase 2 runs, additionally: the
summary's rule-learning counts equal the counts in
`rule_learning.json`, all zero; rows read 10, failed rows 0, judged
failed rows 0; proposals, referee verdicts and probation results all
empty; the recorded seed hashes equal the SHA-256 of the committed
`rulebook.jsonl`, `referee.jsonl`, `probation.jsonl` and
`ladder.jsonl` as they stand today; the starting state (6 entries,
both rules active) matches; and each run's copies of the four rule
logs are byte-identical to the committed ones, so the matrix left
the book untouched. The committed chains re-read and verify:
rulebook 6 entries with 2 active rules, referee 2 verdicts (both
cleared, both mechanical), probation 2 results (caught 21 and 1,
wrongly rejected 0, library 125 cases), ladder 1 version.

Three workflow runs named in the Phase 2 memory records (49079499915
from experiment 5 cheap, 49080434694 from experiment 6 cheap,
49082455533 from experiment 7 strong) were checked against the
GitHub API: all real `workflow_dispatch` runs of "PatchPilot task",
completed, success.

Two run dirs from the Day 12 matrix do not count and are not in the
table: `70054cfb1eca` (4 rows) and `f562b659d964` (2 rows), both
killed when artifact downloads started failing with a 401. The cause
was proven live (urllib forwarded the Authorization header across
the redirect to the signed blob URL, which Azure rejects) and fixed
by dropping the header on cross-host redirects. Neither interrupted
run has a summary; neither is quoted anywhere above.

The full test suite passes: 183 tests. That matters for what the
layer can do, because the parts the matrix never exercised are
covered there against hand-checked fixtures and verbatim recorded
logs: the referee's four verdicts (clear pass, ladder-resolved
passage, hard reject, same-priority escalation, plus uncovered-pair
and safety escalations), probation catching a broad rule that would
wrongly reject known good work, and the full judge to referee to
probation to activation path on real recorded failures, with and
without the referee. Fixture evidence proves the mechanisms work. It
is not a benchmark measurement, and this summary does not treat it
as one.

## What this actually says (read this before quoting the scores)

**All six Phase 2 runs score identically, and the learning layer
never fired, because there is still no loop to measure.** The actor
is the Day 1 placeholder. It runs the reproduction, the reproduction
succeeds, the task passes on attempt 1. Nothing fails, so the judge
has no novel failure to propose from, the referee has no proposal to
judge, probation replays nothing, and experiments 5, 6 and 7 differ
only in switches that never got exercised. The tier axis is still
config-only: `model` is null on both tiers, so cheap against strong
compares two labels, not two models. Experiment 7's judged-case feed
also had nothing to feed on: zero judged rows exist in any published
run.

So Phase 2 verifies the instrument, the same way v1 did. The rule
layer is built, its records are append-only and reproducible from
the log (proposal, verdict, probation result and promotion are four
separate records, in that order), the isolation between compared
experiments is real, and every number in the tables checks out
against the raw logs. What it does not do is price the referee,
measure rule quality over time, or say whether a governed,
rule-learning loop beats anything. No paper claim can rest on these
scores. The honest headline for the paper's second half is that the
measurement pipeline for the rule layer exists and is verified, and
the measurement itself is still waiting on an actor that can fail.

That actor is the gating decision, and it is a human one: what model
calls it makes, on which tier, with what budget, and how its attempts
are framed so a task can genuinely pass or fail. Until it lands,
experiments 1-7 cannot discriminate between configurations, and
running more of them would only produce more 10/10s. The 13-day plan
is complete with this summary. Anything after it, the real actor, a
v2, a new task set version, starts from that decision, not from
another build day.

## Frozen memory against context hygiene (FreeHand note, 0.9)

The memory and rulebook here are frozen and hash-chained on purpose,
for audit: every verdict, proposal and promotion can be reproduced
from the log, and an edit or deletion breaks the chain on read
instead of passing silently. FreeHand (arXiv 2612.02442) prices the
opposite choice. In its PDF case, one tool loaded a 78-page filing
into context and every later call re-sent it: $13.09 against $2.66
for the same score. That is the trade this harness has taken the
other side of. The frozen record buys reproducibility, which is the
whole point of a measurement instrument, and the actor only ever
sees the governor's release view rather than the full log, so the
record does not have to ride in context wholesale. But once a model
actor lands, whatever slice of memory and rules is released into its
context will be re-sent on every attempt, and context hygiene will
show up directly in cost per success. No editable-memory variant is
built. If that trade is ever to be tested rather than argued, it is
a new decision and a new experiment, not a silent scope add.
