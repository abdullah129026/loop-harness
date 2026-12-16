# Referee pricing with a judged referee (2026-12-16)

Yesterday's runs priced escalation: with no judged referee, every
actor proposal hit the semantic remainder and escalated, 18/18 across
both referee-on arms. Today the judged referee exists and the same
experiment ran again. Evidence is in `evidence/` (figures 7-9,
rendered from exact log text, indexed in `evidence/README.md`); raw
run records are in `runs/<run-id>/`.

## What changed in the instrument

Two changes landed in the same build, and that matters for reading
the numbers:

- Judged referee (`loop_harness/model_referee.py`): same pluggable
  command shape as the actor, no credential in the repo. Mechanical
  checks still run first and stay final; only the semantic remainder
  reaches the judge. It fails closed: judge error, timeout,
  unparseable verdict, rate limit, or a whole-run budget under the
  judge reserve all escalate, never clear. Every judged verdict
  records `judge_model`, `judge_tokens` and the rationale, and judge
  tokens count into the whole-run budget.
- Finer failure signatures: `exit_1:repro-not-observed:<mode>` with
  modes for actor call failure, no code, invalid code, signature
  literal, wrong exception, clean exit, and executed with no
  signature. The stop rule, judge coverage and probation replay now
  discriminate by failure mode. A refined signature still overlaps
  its parent for referee purposes, so refined proposals reach the
  semantic remainder instead of mechanically clearing against the
  active parent-scoped rule.

Because both landed together, today against yesterday is not a pure
one-variable comparison. The verdict behaviour is the result; the
score movement is not cleanly attributable.

## The runs

| Run | Date | Experiment | Model | Score | Attempts | Proposals | Verdicts | Activated | Tokens |
|---|---|---|---|---|---|---|---|---|---|
| `d32061166e93` | 2026-12-16 | 6 judged referee on | gpt-oss-20b actor+judge | 3/10 | 18 | 7 | 6 cleared, 0 passage, 1 rejected, 0 escalated | 6 | 21,804 |
| `3a68eaf3d341` | 2026-12-16 | 5 referee off, finer signatures | gpt-oss-20b | 4/10 | 18 | 6 | none (off) | 6 | 15,897 |
| `addd3a6ef702` | 2026-12-15 | 6 referee on, mechanical only | gpt-oss-20b | 1/10 | 20 | 9 | 9 escalated | 0 | 17,904 |
| `902308c26b95` | 2026-12-15 | 5 referee off | gpt-oss-20b | 2/10 | 18 | 8 | none (off) | 8 | 16,594 |
| `c89560872a8f` | 2026-12-15 | 6 referee on, mechanical only | allam-2-7b | 0/10 | 20 | 9 | 9 escalated | 0 | 16,141 |

Passes today: experiment 6 reproduced packaging-638, humanize-17 and
humanize-62; experiment 5 reproduced the same three plus humanize-122.
Day spend 38,641 tokens including a 940-token judge smoke call, $0 on
the free tier, no rate limit hit, no interrupted runs. Two zero-token
launch failures happened before the arms started; they are disclosed
here and quoted nowhere. Experiment 6 tokens split actor 16,053 and
judge 5,751.

The one rejection: the humanize-57 proposal conflicted with the active
`rule-exit-1-repro-not-observed`, and the judge rejected it with that
conflict named. That is the first non-fixture rejection in the record.

## Reading

- Escalation fell from 9/9 to 0/7. Clear and reject verdicts now occur
  on real proposals, with model, tokens and rationale recorded.
  Passage has still only occurred in the smoke call and fixtures.
- 3/10 against 4/10 is within noise at this task count. Nothing here
  shows the judged referee helping or hurting the score; what it
  changed is that rules can now activate through a judged gate instead
  of piling up for a human. Both arms activated 6 rules.
- The judge cost 5,751 tokens on top of a 16,053-token arm, roughly
  26% of the arm's whole-run spend, about 820 tokens per verdict.
  That is the running price of not escalating.
- Probation still blocks nothing: 6/6 passed in both arms today,
  as 8/8 did yesterday. Finer signatures did not fix that yet,
  because every failure today still carried the same mode,
  `executed-no-signature`, so replay scope stayed undiscriminating.
- Yesterday's reading stands with one update: the referee blocked
  18/18 rules because it had no judge; with a judge it blocked 1/7
  and cleared the rest. Whether those six clearances were good rules
  is unmeasured. The next honest test is whether activated rules
  change later attempts, which needs runs that reuse a learned
  rulebook rather than reseeding each arm.

## What remains

- A passage verdict on a real proposal, and a run where the learned
  rulebook carries into a second task set so rule quality, not just
  verdict counts, gets priced.
- The strong-tier arm, still unrun.
- Probation discrimination: replay needs cases the rule could
  wrongly reject before passing means anything.
