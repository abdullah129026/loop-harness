# Strong repeats, qwen4-max, 7 per arm (2026-12-18)

Target was 10 runs per arm. It was not reached. The qwen4-max free
quota (1M tokens for the model) ran out during batch 7, at 7 counted
runs per arm, with a 403 `insufficient_quota` error, "The free quota
has been exhausted". No model switch was made. This file is named for
what exists, 7 per arm, not for the target.

Design, fixed for every counted run: qwen4-max actor and proposer,
`thinking_budget=2000`, completion cap 8000, diagnostics recorded per
call; Groq gpt-oss-20b judge in the judged arm only; patchpilot-v1,
max 3 attempts per task, meter off, whole-run cap 150K tokens. The
first pair is the 2026-12-17 fixed rerun (`dbec53b8a6ac`,
`520a8abdb5c4`); the other 12 counted runs are overnight 2026-12-18.
Every figure below was verified from each run's `summary.json`, with
passing tasks and attempt counts cross-checked against
`results.jsonl` and truncation against the diagnostics file, not
copied from the progress table alone. Progress table:
`results/strong-repeats-progress-2026-12-18.md`. Evidence figures
21-23 in `evidence/`, rendered from the exact log text in
`evidence/logs/`; raw records in `runs/<run-id>/`, including the
incomplete and quota-stopped dirs named below.

## Counted runs

| Arm | Run | Score | Attempts | Proposals | Verdicts | Activated | Tokens |
|---|---|---:|---:|---:|---|---:|---:|
| judged ON | `dbec53b8a6ac` | 6/10 | 18 | 4 | 2 cleared, 0 passage, 1 rejected, 1 escalated | 2 | 53,774 |
| judged ON | `040d75618aa1` | 6/10 | 15 | 4 | 3 cleared, 0 passage, 1 rejected, 0 escalated | 3 | 47,225 |
| judged ON | `a5dd24383c3d` | 8/10 | 15 | 2 | 0 cleared, 1 passage, 1 rejected, 0 escalated | 1 | 40,215 |
| judged ON | `b08c924723ce` | 6/10 | 16 | 4 | 3 cleared, 0 passage, 1 rejected, 0 escalated | 3 | 46,453 |
| judged ON | `a72a3093179b` | 3/10 | 18 | 7 | 6 cleared, 0 passage, 1 rejected, 0 escalated | 6 | 56,833 |
| judged ON | `98e22213945c` | 8/10 | 16 | 2 | 2 cleared, 0 passage, 0 rejected, 0 escalated | 2 | 45,562 |
| judged ON | `1a14b25217eb` | 4/10 | 17 | 6 | 6 cleared, 0 passage, 0 rejected, 0 escalated | 6 | 57,392 |
| referee OFF | `520a8abdb5c4` | 7/10 | 15 | 3 | none (off) | 3 | 39,300 |
| referee OFF | `455fddec1551` | 7/10 | 16 | 3 | none (off) | 3 | 40,996 |
| referee OFF | `2d00261fb296` | 6/10 | 16 | 4 | none (off) | 4 | 43,976 |
| referee OFF | `ca4d4cb459b8` | 5/10 | 17 | 6 | none (off) | 6 | 52,214 |
| referee OFF | `1114b8d46ee4` | 7/10 | 16 | 4 | none (off) | 4 | 41,234 |
| referee OFF | `1ca3e17efa90` | 6/10 | 16 | 4 | none (off) | 4 | 44,904 |
| referee OFF | `2c21e540b009` | 6/10 | 15 | 4 | none (off) | 4 | 41,489 |

Zero truncation in all 14 counted runs: 281 qwen calls recorded in
diagnostics (144 judged, 137 off), none truncated.

## Aggregate

| Measure | Judged ON (7 runs) | Referee OFF (7 runs) |
|---|---|---|
| Scores | 6, 6, 8, 6, 3, 8, 4 | 7, 7, 6, 5, 7, 6, 6 |
| Mean | 5.86/10 | 6.29/10 |
| SD (sample) | 1.86 | 0.76 |
| Median | 6 | 6 |
| Range | 3-8 | 5-7 |
| Total | 41/70 | 44/70 |
| Attempts | 115 | 111 |
| Proposals | 29 | 28 |
| Verdicts | 22 cleared, 1 passage, 5 rejected, 1 escalated | none (off) |
| Probation | 23 passed, 0 failed, 0 inconclusive | 28 passed, 0 failed, 0 inconclusive |
| Activated | 23 | 28 |
| Tokens, total | 347,454 | 304,113 |
| Tokens, mean per run | 49,636 | 43,445 |
| Judge tokens | 28,350 (8.2% of judged total, about 978 per proposal) | 0 |
| Truncation | 0 | 0 |

Per-task pass rates, 7 runs per arm:

| Task | Judged ON | Referee OFF |
|---|---:|---:|
| pyflakes-744 | 0/7 | 0/7 |
| pyflakes-764 | 0/7 | 0/7 |
| pyflakes-834 | 5/7 | 5/7 |
| pyupgrade-194 | 4/7 | 4/7 |
| pyupgrade-437 | 3/7 | 5/7 |
| packaging-638 | 7/7 | 7/7 |
| humanize-17 | 7/7 | 7/7 |
| humanize-57 | 4/7 | 3/7 |
| humanize-62 | 5/7 | 7/7 |
| humanize-122 | 6/7 | 6/7 |

## Reading

- No referee effect on score is shown, in either direction. Judged
  mean 5.86 (SD 1.86) against off mean 6.29 (SD 0.76): difference
  -0.43 tasks, standard error of the difference about 0.76, rough 95%
  interval about -2.1 to +1.2 tasks. The medians are identical, 6 and
  6. The mean gap is two bad judged runs, 3/10 and 4/10, against an
  off arm that never dropped below 5. That is variance, not evidence
  the referee hurts, and there is no sign it helps score either.
- What 7 per arm can and cannot bound. It rules out a large positive
  referee effect on this task set: a gain of 2 or more tasks per run
  sits outside the interval above. It cannot bound a small effect.
  Anything between about -2 and +1 tasks per run is still consistent
  with these numbers, and 10 per arm would only have narrowed that
  modestly, not settled a sub-task effect. A claim either way at that
  size needs far more runs than either target.
- The verdict behaviour is the real result. Of 29 judged proposals,
  22 cleared, 1 passage, 5 rejected, 1 escalated. The referee now
  discriminates on strong proposals instead of clearing in bulk: 6 of
  29 did not activate, and every rejection was a proposal colliding
  with an active rule. Activated 23 in the judged arm against 28 of
  28 off. The cost of that discrimination is 28,350 judge tokens
  across 7 runs, 8.2% on top of the judged arm, about 978 tokens per
  verdict. Whether the 5 rejected rules would have hurt is still
  unmeasured: wrongly-rejected count is 0 because nothing here tests
  the counterfactual.
- Probation blocks nothing, at scale now: 23/23 passed in the judged
  arm, 28/28 off, 51/51 total, 0 failed, 0 inconclusive across all 14
  runs. Signature-scoped replay has still never stopped a rule. As a
  safety layer it is currently decoration, and the paper should say
  so.
- Ceiling and floor eat the task set. packaging-638 and humanize-17
  pass 7/7 in both arms; pyflakes-744 and pyflakes-764 pass 0/7 in
  both arms. Four of ten tasks carry no signal about the referee at
  all, so the effective comparison is 8 tasks, and the two dead
  pyflakes tasks cap every run at 8/10. Both 8/10 judged runs hit
  that ceiling. The gaps that do exist are humanize-62 (5/7 judged,
  7/7 off) and pyupgrade-437 (3/7 judged, 5/7 off), partly offset by
  humanize-57 (4/7 judged, 3/7 off). Single tasks flipping on a
  couple of runs is exactly what noise looks like.
- Cost: judged runs averaged 49,636 tokens against 43,445 off, a
  6,192 gap, of which about 4,050 per run is judge tokens and the
  rest is more attempts (115 against 111) on the worse runs.

## Incomplete runs, wasted tokens, quota

Counted runs are not all the runs. Nine incomplete dirs from the
overnight batches were not counted, all infrastructure crashes in the
GitHub Actions artifact download (RemoteDisconnected through the
proxy tunnel, one killed hang, one download timeout), none of them
model failures:

| Run dir | Arm | What happened | qwen tokens spent |
|---|---|---|---:|
| `1b6f1ceca062` | judged | download disconnect, no summary | 31,660 (diagnostics) |
| `3dc95f530b92` | judged | no summary, no diagnostics file | at least 33,838 (attempt tokens in results; proposal tokens unknown) |
| `a39830ba5b64` | judged | download disconnect, no summary | 35,025 (diagnostics) |
| `d2eaacc5ab20` | judged | no summary, no error recorded | 44,979 (diagnostics) |
| `d7c54fa5c819` | off, batch 4 | download disconnect, no summary | 34,799 (diagnostics) |
| `f88e8aabf007` | off, batch 5 | download disconnect, no summary | 31,200 (diagnostics) |
| `b970141468f4` | off, batch 5 retry | download disconnect on task 1 | 2,548 (diagnostics) |
| `5977d585bd6e` | judged, batch 6 | killed (exit -15) after a hung download socket | 33,185 (diagnostics) |
| `97e2b401ccee` | judged, batch 6 retry | artifact download timed out after 5 attempts | 3,562 (diagnostics) |

That is about 250,796 qwen tokens spent on runs that produced no
counted result, plus judge tokens on the judged crashes that the
diagnostics do not record, so the true waste is higher. Batch labels
are from the surviving batch logs (4, 5, 6); the four earlier dirs
predate those logs and their batch labels are not recorded.

Then batch 7 hit the quota itself. Judged run `6bbc84e6df84` got 11
successful qwen calls (27,975 diagnostics tokens, 29,766 whole-run
including 1,791 Groq judge tokens), first 5 tasks real with 2 passes,
last 5 tasks all actor-call-failed 403. Off run `2610ad752151`:
20/20 actor-call-failed 403, 0 tokens. A single minimal diagnostic
call confirmed 403 `insufficient_quota`, "The free quota has been
exhausted", 0 tokens spent on the error. Neither run is counted.

The quota estimate was wrong, and the accounting shows where. The
model quota is 1M tokens. Counted runs used 623,217 qwen tokens
(651,567 whole-run minus 28,350 judge). Crash waste was about
250,796, the quota-stopped partial run 27,975, and the superseded
truncated arms on 2026-12-17 had already used 80,770 before the
repeats started. That sums to about 982,758, with the remaining
roughly 17K in probes and smoke calls. Planning for 10 per arm
treated the quota as if only counted runs would draw on it. In fact
10 per arm counted alone projects to about 890K qwen tokens at the
observed mean, which never left room for the prior spend plus any
crash waste. The estimate error was ignoring everything that was not
a counted run.

A bug hid the quota stop. The batch driver scanned for 429 and quota
wording in console output and selected run fields, but the failure
evidence recorded was a bare "403" with no quota wording in the
scanned fields, and the runner's rate-limit stop is 429-only
(`model_actor.py` sets `rate_limited` on status 429). So the driver
appended both quota runs to the progress table as fake rows, 2/10 and
0/10. Those rows were removed by hand and the batch 7 note in the
progress file records what happened. Fix before any further runs:
treat 403 `insufficient_quota` as a hard stop in the runner and scan
for it in the driver. That fix is not in this push; it needs his go
on whether there are further runs at all.

The download crashes did get a fix, in this push:
`loop_harness/actions.py` now retries the idempotent artifact-list
and zip-download GETs up to 5 attempts with exponential backoff
(re-listing each time for a fresh signed redirect), and the transport
has a 60s socket timeout so a dead proxy connection fails instead of
hanging forever. HTTP errors are not retried, dispatch is never
retried. Tests in `tests/test_actions.py` cover retry-then-succeed
and persistent-disconnect-as-error. Full suite: 209 passed.

## Remaining 3 per arm: his call

Reaching 10 per arm needs 6 more counted runs, about 267K qwen
tokens at the observed mean of 44,516 qwen tokens per counted run,
plus about 12K Groq judge tokens, plus crash headroom. Options:

1. Stop at 7 per arm. The interval above is the honest result. The
   verdict and probation findings do not need 3 more runs; the score
   effect would still be unbounded at small sizes either way.
2. Pay for qwen4-max quota and finish the same design. Only option
   that keeps all 10 per arm one pooled sample.
3. Switch model for the remaining runs, labelled as a separate arm
   and never pooled with these 14. A different model's free quota
   (the QwenCloud grant is per model) could run 3 per arm, but that
   measures the referee on a different actor, so it is new evidence,
   not completion of this sample.

No switch, no payment, and no further runs were made. That decision
is Abdullah's.
