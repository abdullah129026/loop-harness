# Strong actor arms, qwen4-max (2026-12-17)

The cheap actor (gpt-oss-20b) arms of 2026-12-16 and 2026-12-17 left
the tier question open: does a stronger actor change what the loop
does? Tonight both arms ran with qwen4-max as actor and proposer on
QwenCloud free quota, judge unchanged (gpt-oss-20b on Groq) so one
variable moved. Same task set (patchpilot-v1), max 3 attempts, meter
off, 60,000 whole-run token cap. Evidence is in `evidence/`
(figures 13-16, rendered from exact log text, indexed in
`evidence/README.md`); raw run records are in `runs/<run-id>/`.

## The runs

| Run | Date | Experiment | Actor | Score | Attempts | Proposals | Verdicts | Activated | Tokens |
|---|---|---|---|---|---|---|---|---|---|
| `aa4e3bb474bc` | 2026-12-17 | 6 judged referee on | qwen4-max | 2/10 | 18 | 8 | 6 cleared, 2 passage, 0 rejected, 0 escalated | 8 | 45,921 |
| `5f192de8d40b` | 2026-12-17 | 5 referee off | qwen4-max | 1/10 | 20 | 10 | none (off) | 10 | 42,320 |
| `d32061166e93` | 2026-12-16 | 6 judged referee on | gpt-oss-20b | 3/10 | 18 | 7 | 6 cleared, 0 passage, 1 rejected, 0 escalated | 6 | 21,804 |
| `bfdb443e572e` | 2026-12-17 | 6 judged referee on, repeat | gpt-oss-20b | 2/10 | 20 | 8 | 8 cleared, 0 passage, 0 rejected, 0 escalated | 8 | 24,561 |
| `3a68eaf3d341` | 2026-12-16 | 5 referee off | gpt-oss-20b | 4/10 | 18 | 6 | none (off) | 6 | 15,897 |
| `bf1d2b1fa8b9` | 2026-12-17 | 5 referee off, repeat | gpt-oss-20b | 0/10 | 20 | 10 | none (off) | 10 | 19,603 |

Passes: experiment 6 reproduced humanize-17 and humanize-122, both
on attempt 1. Experiment 5 reproduced humanize-17 only. Day spend on
these arms 88,241 tokens, $0 on free quota, no rate limit, no
interrupted runs. Judge spend in experiment 6 was 7,471 tokens,
about 16% of that arm, roughly 934 per verdict.

## Diagnosis: the scores do not measure the tier

Almost every failed attempt carries the same signature,
`exit_1:repro-not-observed:actor-no-code`, with statement "model
reply was not JSON". That reads like a strong model refusing the
output format. It is not. It is truncation, in our wrapper setup:

- The actor wrapper caps completion at 1,500 tokens, a budget sized
  for the cheap actor. qwen4-max is a reasoning model, and on
  DashScope reasoning tokens count inside completion tokens.
- The wrapper asks for low reasoning effort, but the connector helper
  accepts that flag for compatibility and does not forward it, so it
  never reached the provider. JSON mode was forwarded and did not
  help, because no content was ever emitted.
- One probe call after the arms, same attempt prompt shape, same cap
  (figure 16, 1,764 tokens): usage shows completion 1,500 of which
  reasoning 1,500, `finish_reason` length, `reasoning_content` 5,926
  characters of mid-analysis, `content` empty. The model was still
  thinking when the budget ran out.
- The run records agree. Every actor-no-code attempt totals prompt
  plus the full 1,500 cap (about 1,834 to 1,950 tokens). The only
  attempts that produced code, humanize-17 and humanize-122, are the
  ones where reasoning finished inside the cap (632 to 1,227 total).
  The wrapper reads `content` only, finds no JSON, and records empty
  `repro_code`. Parsing, fences, and JSON shape were never reached.

So 2/10 and 1/10 are invalid as strong-tier evidence. They mostly
measure a token cap, not qwen4-max. The proposals are downstream of
the same fault: all of them are variations on "must emit repro_code",
rules about a harness misconfiguration, not about the bugs. No fix
was applied and no arm was rerun; that waits for a decision. The fix
itself is small: raise the actor completion cap well past reasoning
needs (or forward a thinking-off parameter if DashScope supports
one), and record `finish_reason` and reasoning tokens so truncation
can never again masquerade as model behaviour.

## What still holds

- Passages happened live for the first time. Two of eight judged
  proposals got passage verdicts with named safe passages
  (pyflakes-834, humanize-62), against 0 passage in both cheap judged
  runs. The ladder path works end to end. Caveat: the proposals it
  judged were truncation artefacts, so this proves the mechanism, not
  judgement quality on real rules.
- Verdicts still never escalate: 6 cleared, 2 passage, 0 rejected,
  0 escalated. Across three judged days that is 23 proposals judged,
  0 escalations.
- Probation blocked nothing again: 8/8 in the judged arm, 10/10 in
  the off arm. It has now passed every proposal on every day it ran.
  Signature-scoped replay still cannot discriminate.
- Variance warning stands. Cheap arms swung 0 to 4 on identical
  setup across 2026-12-16 and 2026-12-17. Even a fixed strong arm
  needs repeats before any tier comparison means anything.

## What remains

Fix the completion cap and truncation recording, then rerun both
strong arms, ideally twice each. Until then the tier question is
unanswered, and these two scores should not be quoted as qwen4-max
results.
