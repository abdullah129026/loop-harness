# Strong actor arms, qwen4-max, fixed rerun (2026-12-17)

Earlier tonight the strong arms scored 2/10 (judged on) and 1/10
(referee off), and the diagnosis in
`results/strong-actor-qwen-2026-12-17.md` showed those scores were
invalid: reasoning tokens consumed the whole 1,500-token completion
cap, content came back empty, and the harness recorded actor-no-code.
Those runs stay in the record. They are superseded as tier evidence
by this rerun, not deleted. History that shows a measurement fault
and its fix is worth more than a clean-looking table.

The fix is `thinking_budget=2000` on the actor calls, plus recording
`finish_reason` and reasoning tokens per call so truncation can never
again masquerade as model behaviour. Two probes pinned it down
(figure 20):

- Raising the completion cap to 8,000 with low reasoning effort still
  truncated: reasoning consumed 8,000 of 8,000 completion tokens and
  no content was emitted. A bigger cap alone does not fix a reasoning
  model that reasons until the budget dies.
- `thinking_budget=2000` alone stopped reasoning at exactly 2,000
  tokens and code content returned.

Both rerun arms: qwen4-max actor and proposer on QwenCloud free
quota, judge unchanged (gpt-oss-20b on Groq) in the judged arm, same
task set (patchpilot-v1), max 3 attempts, meter off. Evidence is in
`evidence/` (figures 17-20, rendered from exact log text, indexed in
`evidence/README.md`); raw run records are in `runs/<run-id>/`.

## The runs

| Run | Date | Experiment | Actor | Score | Attempts | Proposals | Verdicts | Activated | Tokens |
|---|---|---|---|---|---|---|---|---|---|
| `dbec53b8a6ac` | 2026-12-17 | 6 judged referee on, fixed | qwen4-max | 6/10 | 18 | 4 | 2 cleared, 0 passage, 1 rejected, 1 escalated | 2 | 53,774 |
| `520a8abdb5c4` | 2026-12-17 | 5 referee off, fixed | qwen4-max | 7/10 | 15 | 3 | none (off) | 3 | 39,300 |
| `aa4e3bb474bc` | 2026-12-17 | 6 judged referee on, truncated, superseded | qwen4-max | 2/10 | 18 | 8 | 6 cleared, 2 passage, 0 rejected, 0 escalated | 8 | 45,921 |
| `5f192de8d40b` | 2026-12-17 | 5 referee off, truncated, superseded | qwen4-max | 1/10 | 20 | 10 | none (off) | 10 | 42,320 |
| `d32061166e93` | 2026-12-16 | 6 judged referee on | gpt-oss-20b | 3/10 | 18 | 7 | 6 cleared, 0 passage, 1 rejected, 0 escalated | 6 | 21,804 |
| `bfdb443e572e` | 2026-12-17 | 6 judged referee on, repeat | gpt-oss-20b | 2/10 | 20 | 8 | 8 cleared, 0 passage, 0 rejected, 0 escalated | 8 | 24,561 |
| `3a68eaf3d341` | 2026-12-16 | 5 referee off | gpt-oss-20b | 4/10 | 18 | 6 | none (off) | 6 | 15,897 |
| `bf1d2b1fa8b9` | 2026-12-17 | 5 referee off, repeat | gpt-oss-20b | 0/10 | 20 | 10 | none (off) | 10 | 19,603 |

Zero truncation in either fixed arm. All 22 qwen calls in the judged
arm and all 18 in the off arm finished with `finish_reason` stop,
none truncated, reasoning capped at 2,000 per call (figure 20).
Passes, judged arm: pyupgrade-194, packaging-638, humanize-17,
humanize-57, humanize-62, humanize-122. Off arm adds pyupgrade-437
and passes humanize-57 on attempt 1. The three pyflakes tasks failed
in both arms. Day spend on the fixed arms 93,074 tokens, $0 on free
quota, no rate limit, no interrupted runs.

## Reading

- Tier lifts, hugely. Fixed strong arms scored 6/10 and 7/10 against
  cheap arms at 3/10 and 2/10 judged, 4/10 and 0/10 off, across
  2026-12-16 and 2026-12-17. That gap sits well outside the cheap
  actor's own run-to-run swing of 0 to 4. The earlier 2/10 and 1/10
  said nothing about qwen4-max. They measured our cap.
- Referee effect is still unproven. Judged on 6/10, off 7/10, one run
  each. Tonight's cheap repeats showed a single run of this harness
  can swing by 4 tasks on identical setup, so a one-task gap is
  noise. Nothing here says the referee helps or hurts score.
- The verdict spread is real now. Four judged proposals produced
  2 cleared, 1 rejected, and 1 escalated, the first escalation in a
  live judged run. The escalation is honest failure handling: the
  judge returned a safe passage that did not name both rules, the
  situation, and the winner, so the referee escalated instead of
  clearing blind. Cheap proposals were mostly cleared in bulk. Strong
  proposals actually collide with active rules, so the referee finally
  discriminates. Judge spend 4,000 tokens, about 7% of the judged arm,
  roughly 1,000 per verdict.
- Probation blocks nothing, again: 2/2 passed in the judged arm
  (only cleared rules reach it), 3/3 in the off arm. It has passed
  every proposal on every day it ran. Signature-scoped replay still
  cannot tell a good rule from a bad one.
- Reasoning is most of the bill. Reasoning tokens were 34,440 of
  53,774 whole-run tokens in the judged arm (64%) and 27,678 of
  39,300 in the off arm (70%). The strong actor costs roughly double
  the cheap actor per arm, and most of that is thinking, not code.
  Whether a smaller thinking budget keeps the score is an open,
  cheap-to-test question.
- Repeats are still needed. One fixed run per arm establishes the
  tier gap, because the gap is large. It does not establish a referee
  effect, a stable strong-arm score, or a verdict distribution.
  Those need repeats of both fixed arms, same setup, before any of
  them goes in the paper as a number rather than an observation.
