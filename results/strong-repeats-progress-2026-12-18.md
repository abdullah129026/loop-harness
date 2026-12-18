# Strong repeats progress 2026-12-18

Design fixed: qwen4-max actor+proposer thinking_budget=2000 cap8000 diagnostics recorded, Groq gpt-oss-20b judge (judged arm only), patchpilot-v1 max3 attempts meter off whole-run cap 150K.

| date | arm | run id | score | passing tasks | attempts | proposals | verdicts (judged only) | probation | activated | tokens | truncation count |
|---|---|---|---|---|---:|---:|---|---|---:|---:|---:|
| 2026-12-17 | judged ON | dbec53b8a6ac | 6/10 | pyupgrade-194, packaging-638, humanize-17, humanize-57, humanize-62, humanize-122 | 18 | 4 | cleared 2, passage 0, rejected 1, escalated 1 | passed 2, failed 0, inconclusive 0 | 2 | 53774 | 0 |
| 2026-12-17 | referee OFF | 520a8abdb5c4 | 7/10 | pyupgrade-194, pyupgrade-437, packaging-638, humanize-17, humanize-57, humanize-62, humanize-122 | 15 | 3 | n/a | passed 3, failed 0, inconclusive 0 | 3 | 39300 | 0 |
| 2026-12-18 | judged ON | 040d75618aa1 | 6/10 | pyflakes-834, pyupgrade-437, packaging-638, humanize-17, humanize-62, humanize-122 | 15 | 4 | cleared 3, passage 0, rejected 1, escalated 0 | passed 3, failed 0, inconclusive 0 | 3 | 47225 | 0 |
| 2026-12-18 | referee OFF | 455fddec1551 | 7/10 | pyflakes-834, pyupgrade-437, packaging-638, humanize-17, humanize-57, humanize-62, humanize-122 | 16 | 3 | n/a | passed 3, failed 0, inconclusive 0 | 3 | 40996 | 0 |
| 2026-12-18 | judged ON | a5dd24383c3d | 8/10 | pyflakes-834, pyupgrade-194, pyupgrade-437, packaging-638, humanize-17, humanize-57, humanize-62, humanize-122 | 15 | 2 | cleared 0, passage 1, rejected 1, escalated 0 | passed 1, failed 0, inconclusive 0 | 1 | 40215 | 0 |
| 2026-12-18 | referee OFF | 2d00261fb296 | 6/10 | pyupgrade-194, pyupgrade-437, packaging-638, humanize-17, humanize-57, humanize-62 | 16 | 4 | n/a | passed 4, failed 0, inconclusive 0 | 4 | 43976 | 0 |
| 2026-12-18 | judged ON | b08c924723ce | 6/10 | pyflakes-834, pyupgrade-194, packaging-638, humanize-17, humanize-62, humanize-122 | 16 | 4 | cleared 3, passage 0, rejected 1, escalated 0 | passed 3, failed 0, inconclusive 0 | 3 | 46453 | 0 |
| 2026-12-18 | referee OFF | ca4d4cb459b8 | 5/10 | pyflakes-834, packaging-638, humanize-17, humanize-62, humanize-122 | 17 | 6 | n/a | passed 6, failed 0, inconclusive 0 | 6 | 52214 | 0 |
| 2026-12-18 | judged ON | a72a3093179b | 3/10 | packaging-638, humanize-17, humanize-57 | 18 | 7 | cleared 6, passage 0, rejected 1, escalated 0 | passed 6, failed 0, inconclusive 0 | 6 | 56833 | 0 |
| 2026-12-18 | referee OFF | 1114b8d46ee4 | 7/10 | pyflakes-834, pyupgrade-194, pyupgrade-437, packaging-638, humanize-17, humanize-62, humanize-122 | 16 | 4 | n/a | passed 4, failed 0, inconclusive 0 | 4 | 41234 | 0 |
| 2026-12-18 | judged ON | 98e22213945c | 8/10 | pyflakes-834, pyupgrade-194, pyupgrade-437, packaging-638, humanize-17, humanize-57, humanize-62, humanize-122 | 16 | 2 | cleared 2, passage 0, rejected 0, escalated 0 | passed 2, failed 0, inconclusive 0 | 2 | 45562 | 0 |
| 2026-12-18 | referee OFF | 1ca3e17efa90 | 6/10 | pyflakes-834, pyupgrade-194, packaging-638, humanize-17, humanize-62, humanize-122 | 16 | 4 | n/a | passed 4, failed 0, inconclusive 0 | 4 | 44904 | 0 |
| 2026-12-18 | judged ON | 1a14b25217eb | 4/10 | pyflakes-834, packaging-638, humanize-17, humanize-122 | 17 | 6 | cleared 6, passage 0, rejected 0, escalated 0 | passed 6, failed 0, inconclusive 0 | 6 | 57392 | 0 |
| 2026-12-18 | referee OFF | 2c21e540b009 | 6/10 | pyflakes-834, pyupgrade-437, packaging-638, humanize-17, humanize-62, humanize-122 | 15 | 4 | n/a | passed 4, failed 0, inconclusive 0 | 4 | 41489 | 0 |

Batch 7 (2026-12-18, judged ON then referee OFF, target 8/arm): NOT counted.
Artifact-download probe first: existing artifact repro-97e2b401ccee-pyflakes-744-1
(workflow run 50212155599) downloaded and unzipped OK in 3.8s, blob host healthy.
Judged run 6bbc84e6df84 then hit qwen4-max free-quota exhaustion mid-run:
11 successful qwen calls, 27,975 diagnostics tokens (whole-run 29,766 incl.
1,791 Groq judge), first 5 tasks real (2 passes: pyflakes-834, pyupgrade-194),
last 5 tasks actor-call-failed 403. Referee OFF run 2610ad752151: 20/20
actor-call-failed 403, 0 diagnostics tokens, whole-run tokens None. A single
minimal diagnostic call confirmed 403 insufficient_quota, "The free quota has
been exhausted" (0 tokens spent on the error). Driver quota scan missed 403
(it matched 429/quota wording; runner rate-limit stop is 429-only), so both
fake rows the driver appended (2/10 and 0/10) were removed from this table.
No retry, no model switch. Counts remain judged 7, referee OFF 7. Remaining
runs (1/arm to reach 8, 3/arm to reach 10) are quota-blocked pending Abdullah
decision. Logs/diagnostics: runs/6bbc84e6df84/, runs/2610ad752151/,
loop-harness-actor/batch7.log.
