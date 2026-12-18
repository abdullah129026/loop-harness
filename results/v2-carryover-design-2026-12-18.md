# Loop Harness v2 design: carry-over plus same-library

Date: 2026-12-18. Status: design only, no code, no runs. Approved direction:
Abdullah, 2026-12-18, actor model qwen3.8-max.

## Why v2 exists

v1 (patchpilot-v1, 10 mixed-library PR reproduction tasks, fresh rulebook
every run) answered its question across Dec 15 to 18:

- Referee verdicts discriminate on strong proposals: 22 clear, 1 passage,
  5 reject, 1 escalate of 29 judged proposals at 7 runs per arm.
- Referee score effect: none detected, judged 41/70 vs off 44/70, medians
  identical. A gain of 2 or more tasks per run is ruled out.
- Probation blocked nothing in 51 of 51 cases across arms and tiers.
- Two tasks pass 7/7 in both arms, two fail 0/7 in both. Effective test
  size is 8 tasks with a hard cap of 8/10.

v1 cannot test the actual thesis. Rules activate mid-run, only a few tasks
remain, and each task is from a different library, so a rule learned on
humanize cannot help on pyflakes. The mechanism is starved by design.

## Thesis under test

Governed memory beats ungoverned memory over a sequence. When rules carry
over across rounds of same-library tasks, the judged arm's rulebook stays
cleaner (bad rules rejected or escalated before activation), so later
rounds score higher than the off arm, whose rulebook accumulates every
proposal including wrong ones. The predicted signature is not a round 1
gap. It is a growing gap in rounds 2 and 3, plus transfer evidence:
rules activated in round 1 visibly shaping attempts in later rounds.

Null result is also a publishable answer: if carry-over plus same-library
still shows no gap, governance value is verdict quality and auditability,
not score, and the paper says so.

## Task set: same-library, mechanically sourced

What exists today, verified in repo: exactly 10 curated tasks
(`task_sets/patchpilot-v1.json`, source fixture
`tests/fixtures/patchpilot-fixture-issues.json`, verified 2026-11-05).
Split: humanize 4, pyflakes 3, pyupgrade 2, packaging 1. That is not
enough same-library tasks for sequences. New sourcing is required, and it
must keep v1's ground truth standard: at base_commit the quoted error
occurs, at fix_commit it does not, checked mechanically in the same
Docker confinement (`loop_harness/patchpilot.py`, pinned image, network
none for the repro).

Sourcing method, mechanical end to end:

1. Candidate pool from GitHub: closed issues in the target repo linked to
   a merged fix PR, where the issue or PR text contains a concrete error
   signature (exception type plus message fragment).
2. For each candidate, extract base_commit (first parent of fix merge),
   fix_commit, error_signature, and a candidate repro snippet. Snippet
   sources in order of preference: code block in the issue, test added by
   the fix PR adapted to a standalone script, neither means discard.
3. Verification gate, same as v1 fixture verification: run snippet at
   base_commit, signature must appear; run at fix_commit, signature must
   not appear. Both checks in confinement. Fail either, discard. No
   human judgement call keeps a task alive.
4. Difficulty screen using v1 lesson: discard tasks the actor would pass
   or fail always. Screen is empirical, one probe attempt per candidate
   task during pilot prep, keep tasks with mixed outcomes across arms or
   attempts. Always-pass and always-fail tasks measure nothing.
5. Freeze as a new versioned set, `patchpilot-v2-<library>`, never edited
   after first published run. New tasks mean a new version, same rule
   as v1.

Library choice, open for Abdullah, with recommendation:

- humanize: 4 tasks already curated, but pass rates are high (humanize-17
  7/7 both arms, humanize-122 6/7). Ceiling risk. Small repo, candidate
  pool may be thin.
- pyflakes: 3 curated, but pyflakes-744 and pyflakes-764 fail 0/7 both
  arms. Floor risk. Active repo, pool likely deep.
- pyupgrade: 2 curated, mid difficulty (4/7 and 3-5/7). Active repo,
  one maintainer, consistent issue style. Recommended first pick.
- packaging: 1 curated, passes 7/7. Deep pool, ceiling risk on simple
  TypeError tasks.

Recommendation: pyupgrade primary, pyflakes fallback if the verified
pool comes in under target. Target pool: at least 18 verified tasks,
so sequences can draw fresh tasks per round without repeats. If no
single library yields 18, fall back to two libraries with shared failure
mode (pyflakes plus pyupgrade, both AST tooling) and say so in the
write-up. That fallback weakens the transfer claim and must be labelled.

Transfer plausibility check before building: rules from v1 pyupgrade runs
should be inspected. If past proposals are generic ("emit repro_code")
rather than library-specific, same-library transfer may still be weak and
the pilot will show it cheaply.

## Sequence design

One sequence is the unit of experiment, replacing the single run.

- Rounds per sequence: 3.
- Tasks per round: 6, drawn without replacement from the frozen pool,
  same task order for the paired judged and off sequence.
- Rulebook: fresh and empty at sequence start. Rules activated in round
  1 are active from round 2 task 1. Rules activated in round 2 are
  active in round 3. This is the only structural change from v1, plus
  same-library tasks.
- Arms: judged (referee on, Groq gpt-oss-20b judge, unchanged) vs off
  (every proposal activates after probation, as v1). Actor and proposer:
  qwen3.8-max in both arms. One variable between arms: governance.
- Attempts per task: max 3, stop rule unchanged, meter off, whole-run
  token cap per round set from pilot measurements.
- Pairing: judged and off sequences in a pair share task draw and order.
  Alternate which arm runs first across pairs to spread time drift.
- Probation: keep as is for comparability, expect it to block nothing.
  Its redesign is a separate decision, not smuggled into v2.

## Success criteria, pre-registered

Written before any v2 run. No moving these after seeing data.

Primary, score: judged minus off mean tasks passed in round 3, paired by
sequence. Counts as support for the thesis if the gap is at least
1 task per 6 in round 3 and the round 1 gap is smaller than the round 3
gap (growing gap signature). Counts against if round 3 gap is zero or
negative at full count. Anything between is inconclusive and reported
as inconclusive.

Secondary, verdicts: clear, passage, reject, escalate counts and rates
per proposal, judge tokens per proposal. Expected from v1: roughly
75 percent clear, 15 to 20 percent reject, escalation rare. A verdict
distribution collapsing to all-clear means proposals are too weak to
govern, a design failure, reported as such.

Transfer evidence, required for any improvement claim: at least some
round 2 and 3 attempts must observably use carried rules, checked from
attempt prompts and rulebook state, and pass rate on tasks whose failure
signature matches a carried rule must be reported separately. Score gap
without transfer evidence is not attributed to governance.

Rulebook quality: count of activated rules per arm at sequence end, and
how many activated rules in the off arm would have been rejected under
judged verdicts where comparable. This measures the pollution mechanism
directly.

## Pilot first

Before any full count: 1 sequence per arm, 3 rounds, 6 tasks per round,
18 task attempts sets per arm. Pilot answers three questions only:

1. Does the sourcing pipeline yield at least 18 verified tasks?
2. Do carried rules visibly transfer (attempts reference or follow them)?
3. What does a sequence actually cost in tokens and wall time?

Pilot success means proceed to full count decision with real numbers.
Pilot failure on transfer means redesign before spending quota. Pilot
scores are reported but never pooled into the full count.

Full count, proposed, decided after pilot: 6 paired sequences per arm
(12 sequences, 36 rounds). At v1 strong-arm variance this detects a
round 3 gap around 1.5 tasks per 6. Ten pairs if pilot variance is
worse than v1. No commitment beyond pilot until pilot data exists.

## Model and quota

Actor and proposer: qwen3.8-max, fresh 1M free quota, expires
2027-03-19. Judge: Groq gpt-oss-20b, unchanged from v1, so verdict
behaviour stays comparable.

Mandatory before first run: thinking_budget probe for qwen3.8-max, same
protocol that fixed qwen4-max. Cap 8000, probe whether reasoning eats
the completion budget, set thinking_budget so content returns, record
finish_reason and reasoning tokens on every call. The Dec 17 truncation
failure must be impossible to repeat silently. Assume nothing carries
over from qwen4-max behaviour until the probe proves it.

Token budget estimate, from v1 strong arms (about 43K to 50K tokens per
10-task run, reasoning 64 to 70 percent): a 6-task round roughly 30K
tokens, a 3-round sequence roughly 90K, pilot pair roughly 180K.
Full count at 6 pairs roughly 1.08M, which exceeds one model quota.
Options at decision time: 5 pairs, smaller rounds, or labelled second
model for later pairs never pooled silently. Budget crash headroom
explicitly: v1 overnight lost about 251K tokens to infrastructure
failures. Plan quota as counted runs plus 30 percent headroom, minimum.

Fixes included before v2 runs:

- 403 quota-stop: quota exhaustion returns 403 insufficient_quota, v1
  driver only stopped on 429, producing fake rows that were removed and
  disclosed. v2 driver must treat 403 insufficient_quota as clean stop.
  Proposed in v1 write-up, not yet implemented, included here as a
  precondition.
- Artifact-download retry plus 60s transport timeout: already applied
  mid-batch Dec 18 with tests, 209 passing. Keep, and log every infra
  death with tokens wasted.

## Honest limits

- Same-library tasks from public repos may be in model training data.
  Scores partly measure memory. Carry-over gap between arms is still
  interpretable, absolute scores are not.
- Actor equals proposer. A model proposing rules from its own failures
  is not independent. Judge separation (Groq) helps verdicts only.
- Binary pass/fail discards partial progress signal.
- 6 tasks per round is a coarse ruler, one task is 17 percent of a
  round. Pairing and repeats carry the statistical weight.
- If the verified pool forces the two-library fallback, transfer claims
  weaken and must be labelled as such.
- qwen3.8-max is a different model from qwen4-max. v2 numbers are never
  pooled with v1 strong arms. Tier comparisons across versions are
  indicative only.

## Open choices for Abdullah

1. Library: pyupgrade recommended, pyflakes fallback, or your pick.
2. Pilot size: 1 pair as proposed, or 2 pairs for a sturdier read
   before committing.
3. Full count target after pilot: 6 pairs proposed, subject to quota.
4. Probation: keep as is for comparability, or redesign before v2.
5. Whether sourcing pipeline build counts against the new-projects cap
   discussion or sits inside Loop Harness as planned. Recommendation:
   inside, it is test infrastructure for the existing project.
