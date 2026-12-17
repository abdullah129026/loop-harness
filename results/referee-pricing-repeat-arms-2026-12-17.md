# Referee pricing, repeat arms (2026-12-17)

Yesterday's judged-referee arms ran once each: 3/10 with the referee
on, 4/10 with it off. One run each cannot separate a referee effect
from actor luck, so today both arms repeated on identical setup:
same model (gpt-oss-20b actor, and judge where on), same task set
(patchpilot-v1), max 3 attempts, meter off, finer signatures, 40,000
whole-run token cap. Evidence is in `evidence/` (figures 10-12,
rendered from exact log text, indexed in `evidence/README.md`); raw
run records are in `runs/<run-id>/`.

## The runs

| Run | Date | Experiment | Model | Score | Attempts | Proposals | Verdicts | Activated | Tokens |
|---|---|---|---|---|---|---|---|---|---|
| `bfdb443e572e` | 2026-12-17 | 6 judged referee on, repeat | gpt-oss-20b actor+judge | 2/10 | 20 | 8 | 8 cleared, 0 passage, 0 rejected, 0 escalated | 8 | 24,561 |
| `bf1d2b1fa8b9` | 2026-12-17 | 5 referee off, repeat | gpt-oss-20b | 0/10 | 20 | 10 | none (off) | 10 | 19,603 |
| `d32061166e93` | 2026-12-16 | 6 judged referee on | gpt-oss-20b actor+judge | 3/10 | 18 | 7 | 6 cleared, 0 passage, 1 rejected, 0 escalated | 6 | 21,804 |
| `3a68eaf3d341` | 2026-12-16 | 5 referee off, finer signatures | gpt-oss-20b | 4/10 | 18 | 6 | none (off) | 6 | 15,897 |

Passes today: experiment 6 reproduced humanize-17 and humanize-122,
both on attempt 2. Packaging-638 and humanize-62, which passed on
2026-12-16, failed today. Experiment 5 reproduced nothing: all 10
tasks ended on the stop rule, same finer signature twice
(`exit_1:repro-not-observed:executed-no-signature` on all 20
attempts). Day spend 44,164 tokens, $0 on the free tier, no rate
limit hit, no interrupted runs. Experiment 6 tokens split actor
18,144 and judge 6,417.

## Reading

- The headline is variance, not the referee. On identical setup the
  referee-off arm scored 4/10 on 2026-12-16 and 0/10 on 2026-12-17;
  the judged arm scored 3/10 then 2/10. A 0-to-4 swing with nothing
  changed means any single-run comparison at this task count is
  measuring actor luck. Two-day totals read judged 5/20 against off
  4/20, well within noise. Nothing here shows the loop lifting
  outcomes, and nothing shows it hurting them either.
- Verdict behaviour is stable where scores are not. Across both
  judged runs, 15 proposals reached the judge: 14 cleared, 1 rejected
  (humanize-57 on 2026-12-16), 0 escalated, 0 passage. The judged
  referee decides instead of piling proposals up for a human, and it
  did so again today at 8/8 cleared. Whether those clearances were
  good rules remains unmeasured.
- Judge price is stable too: 6,417 tokens today, about 26% of the
  judged arm's whole-run spend, roughly 800 tokens per verdict,
  matching 2026-12-16 (5,751 tokens, about 26%, about 820 per
  verdict). That is the running price of not escalating.
- Probation blocked nothing again: 8/8 passed in the judged arm,
  10/10 in the off arm. Cumulative across the judged-referee days it
  has passed every proposal put to it. Every failure still carries
  the same mode, `executed-no-signature`, so replay scope stays
  undiscriminating and passing still means little.
- Activation is not the bottleneck anymore. The judged arm activated
  8 rules today, the off arm 10, and scores went down in both. Rules
  activating through a judged gate is priced and working; rules
  changing later attempts for the better is not shown.

## What remains

- More repeats to shrink the noise band, or a stronger actor whose
  baseline is high enough that a referee effect could show above the
  variance. The strong-tier arm is still unrun.
- A run where the learned rulebook carries into a second task set, so
  rule quality gets priced instead of verdict counts.
- A passage verdict on a real proposal, and probation replay cases a
  rule could wrongly reject.
