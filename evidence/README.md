# Evidence index

Paper evidence lives in this repo, not in screenshots on one machine.
Each figure below is an image rendered from the exact log text beside
it in `logs/` (terminal screenshots are impractical in the build
environment, so the log text itself is rendered; nothing is staged or
retyped). The raw records behind every figure are the run dirs in
`runs/`, reproducible from their own files.

Results write-ups: `results/referee-pricing-real-actor-2026-12-15.md`
(figures 1-6), `results/referee-pricing-judged-referee-2026-12-16.md`
(figures 7-9) and `results/referee-pricing-repeat-arms-2026-12-17.md`
(figures 10-12) and `results/strong-actor-qwen-2026-12-17.md`
(figures 13-16) and `results/strong-actor-qwen-fixed-rerun-2026-12-17.md`
(figures 17-20) and `results/strong-repeats-7-per-arm-2026-12-18.md`
(figures 21-23, progress in `results/strong-repeats-progress-2026-12-18.md`).

| Figure | Shows | Image | Exact log text | Raw record |
|---|---|---|---|---|
| 1 | Experiment 6 (referee on), gpt-oss-20b: 1/10, 20 attempts, 17,904 tokens, 9 escalated, 0 activated | `01-exp6-gpt-oss-20b-summary.png` | `logs/01-exp6-gpt-oss-20b-summary.txt` | `runs/addd3a6ef702/` |
| 2 | Experiment 5 (referee off), gpt-oss-20b: 2/10, 18 attempts, 16,594 tokens, 8 activated | `02-exp5-gpt-oss-20b-summary.png` | `logs/02-exp5-gpt-oss-20b-summary.txt` | `runs/902308c26b95/` |
| 3 | Referee verdicts on the 9 actor proposals, experiment 6: all escalated, reasoning recorded | `03-exp6-referee-verdicts.png` | `logs/03-exp6-referee-verdicts.txt` | `runs/addd3a6ef702/rule_learning.json`, `referee.jsonl` in run dir |
| 4 | Probation replay and activation, experiment 5: 8 passed, 8 activated, 0 wrongly rejected | `04-exp5-probation-activated.png` | `logs/04-exp5-probation-activated.txt` | `runs/902308c26b95/rule_learning.json`, `probation.jsonl` in run dir |
| 5 | Experiment 6 weaker arm, allam-2-7b: 0/10, 20 attempts, 16,141 tokens, 9 escalated | `05-exp6-allam-2-7b-summary.png` | `logs/05-exp6-allam-2-7b-summary.txt` | `runs/c89560872a8f/` |
| 6 | Green CI on main (commit e082083) and the local test suite | `06-ci-and-tests.png` | `logs/06-ci-and-tests.txt` | GitHub Actions run 49569976624 |

| 7 | Experiment 6 (judged referee on), gpt-oss-20b actor+judge: 3/10, 18 attempts, 21,804 tokens, 6 cleared, 1 rejected, 0 escalated, 6 activated | `07-exp6-judged-gpt-oss-20b-summary.png` | `logs/07-exp6-judged-gpt-oss-20b-summary.txt` | `runs/d32061166e93/` |
| 8 | Judged referee verdicts on the 7 actor proposals, experiment 6: 6 cleared, 1 rejected (humanize-57), judge model/tokens/rationale per verdict | `08-exp6-judged-referee-verdicts.png` | `logs/08-exp6-judged-referee-verdicts.txt` | `runs/d32061166e93/rule_learning.json`, `referee.jsonl` in run dir |
| 9 | Experiment 5 (referee off, finer signatures), gpt-oss-20b: 4/10, 18 attempts, 15,897 tokens, 6 activated | `09-exp5-finer-signatures-summary.png` | `logs/09-exp5-finer-signatures-summary.txt` | `runs/3a68eaf3d341/` |
| 10 | Experiment 6 repeat (judged referee on), gpt-oss-20b actor+judge, 2026-12-17: 2/10, 20 attempts, 24,561 tokens, 8 cleared, 0 escalated, 8 activated | `10-exp6-judged-repeat-summary.png` | `logs/10-exp6-judged-repeat-summary.txt` | `runs/bfdb443e572e/` |
| 11 | Judged referee verdicts on the 8 actor proposals, experiment 6 repeat: 8 cleared, judge model/tokens/rationale per verdict | `11-exp6-judged-repeat-verdicts.png` | `logs/11-exp6-judged-repeat-verdicts.txt` | `runs/bfdb443e572e/rule_learning.json`, `referee.jsonl` in run dir |
| 12 | Experiment 5 repeat (referee off), gpt-oss-20b, 2026-12-17: 0/10, 20 attempts all stop-rule, 19,603 tokens, 10 activated | `12-exp5-repeat-summary.png` | `logs/12-exp5-repeat-summary.txt` | `runs/bf1d2b1fa8b9/` |

| 13 | Experiment 6 strong actor (judged referee on, gpt-oss-20b judge), qwen4-max actor, 2026-12-17: 2/10, 18 attempts, 45,921 tokens, 6 cleared, 2 passage, 0 escalated, 8 activated; failures mostly actor-no-code | `13-exp6-qwen-strong-summary.png` | `logs/13-exp6-qwen-strong-summary.txt` | `runs/aa4e3bb474bc/` |
| 14 | Judged referee verdicts on the 8 actor proposals, experiment 6 strong actor: 6 cleared, 2 passage (first live passages), judge model/tokens/rationale per verdict | `14-exp6-qwen-strong-verdicts.png` | `logs/14-exp6-qwen-strong-verdicts.txt` | `runs/aa4e3bb474bc/rule_learning.json`, `referee.jsonl` in run dir |
| 15 | Experiment 5 strong actor (referee off), qwen4-max actor, 2026-12-17: 1/10, 20 attempts, 42,320 tokens, 10 activated | `15-exp5-qwen-strong-summary.png` | `logs/15-exp5-qwen-strong-summary.txt` | `runs/5f192de8d40b/` |
| 16 | Diagnosis probe for actor-no-code: reasoning tokens consume the full 1,500 completion cap, content empty, finish_reason length; truncation, not model behaviour | `16-qwen-actor-no-code-diagnosis.png` | `logs/16-qwen-actor-no-code-diagnosis.txt` | probe call 2026-12-17, 1,764 tokens |

| 17 | Experiment 6 strong actor FIXED rerun (judged referee on, gpt-oss-20b judge), qwen4-max thinking_budget=2000, 2026-12-17: 6/10, 18 attempts, 53,774 tokens, 2 cleared, 1 rejected, 1 escalated (first live escalation), 2 activated, zero truncation | `17-exp6-qwen-fixed-summary.png` | `logs/17-exp6-qwen-fixed-summary.txt` | `runs/dbec53b8a6ac/` |
| 18 | Judged referee verdicts on the 4 actor proposals, experiment 6 fixed rerun: 2 cleared, 1 rejected, 1 escalated, judge model/tokens/rationale per verdict | `18-exp6-qwen-fixed-verdicts.png` | `logs/18-exp6-qwen-fixed-verdicts.txt` | `runs/dbec53b8a6ac/rule_learning.json`, `referee.jsonl` in run dir |
| 19 | Experiment 5 strong actor FIXED rerun (referee off), qwen4-max thinking_budget=2000, 2026-12-17: 7/10, 15 attempts, 39,300 tokens, 3 activated, zero truncation | `19-exp5-qwen-fixed-summary.png` | `logs/19-exp5-qwen-fixed-summary.txt` | `runs/520a8abdb5c4/` |
| 20 | Fix probes: cap 8000 plus low effort still truncated 8000/8000 reasoning; thinking_budget=2000 stops reasoning at exactly 2000, code returned; both rerun arms zero truncation | `20-qwen-thinking-budget-fix.png` | `logs/20-qwen-thinking-budget-fix.txt` | probe calls 2026-12-17, diagnostics in both run dirs |

| 21 | Strong repeats aggregate, qwen4-max, 7 counted runs per arm, 2026-12-18 (target 10/arm, quota exhausted): judged mean 5.86 SD 1.86 total 41/70, off mean 6.29 SD 0.76 total 44/70, truncation 0 | `21-strong-repeats-aggregate.png` | `logs/21-strong-repeats-aggregate.txt` | 14 counted run dirs named in the log |
| 22 | Per-task pass rates 7 runs/arm (ceiling packaging-638 and humanize-17 7/7 both, floor pyflakes-744 and pyflakes-764 0/7 both), verdicts 22 cleared 1 passage 5 rejected 1 escalated, probation 51/51 | `22-strong-repeats-per-task-verdicts.png` | `logs/22-strong-repeats-per-task-verdicts.txt` | 14 counted run dirs named in figure 21 log |
| 23 | Incomplete crash dirs and wasted tokens (about 250,796 qwen), quota stop 403 insufficient_quota at 7/arm, quota accounting vs 1M, download retry and timeout fix, 209 tests passed | `23-strong-repeats-quota-crashes.png` | `logs/23-strong-repeats-quota-crashes.txt` | incomplete dirs `1b6f1ceca062`, `3dc95f530b92`, `a39830ba5b64`, `d2eaacc5ab20`, `d7c54fa5c819`, `f88e8aabf007`, `b970141468f4`, `5977d585bd6e`, `97e2b401ccee`; quota dirs `6bbc84e6df84`, `2610ad752151` |

| 24 | v2 pilot per-round, qwen3.8-max carry-over, 1 pair, 2026-12-18: judged 0/6, 2/6, 1/6 total 3/18 tokens 117,270; off 0/6, 0/6, 1/6 total 1/18 tokens 121,533; gaps 0, +2, 0, no growing-gap signature | `24-v2-pilot-per-round.png` | `logs/24-v2-pilot-per-round.txt` | `runs/v2-pilot-judged/`, `runs/v2-pilot-off/` |
| 25 | v2 pilot verdicts and transfer: 15 cleared, 1 passage, 0 rejected of 16; probation inconclusive 1 per arm; activated judged 15 vs off 17; module invocation 28/37 and 33/40, bare binary 0 | `25-v2-pilot-verdicts-transfer.png` | `logs/25-v2-pilot-verdicts-transfer.txt` | rule_learning.json in pilot run dirs |
| 26 | v2 pilot infra losses: 7 partial rounds discarded, about 105,568 qwen tokens wasted, dispatch task_set fix, download retry hardened | `26-v2-pilot-infra-losses.png` | `logs/26-v2-pilot-infra-losses.txt` | `results/v2-pilot-progress-2026-12-18.json` |

Interrupted runs are also in `runs/` and named in the results
write-up: `a5ed4355e276` (rate-limited), `0cc4764a911e` (find_run
race, fixed in e082083), `3f81d9172676` (provider HTTP 400 on
reasoning parameters, zero tokens).

No image or log here contains a credential: the harness holds no
provider key, and every figure was checked for secret material
before pushing.
