# Referee pricing with a real model actor (2026-12-15)

The Day 13 summary ended on a wall: experiments 5-7 all scored 10/10
with zero proposals because the actor was the Day 1 placeholder running
the verified reproduction. This is the first measurement past that
wall. A real model now attempts the tasks, fails, proposes rules, and
the referee disposes. Evidence for every figure below is in
`evidence/` (rendered log images plus the exact log text), indexed in
`evidence/README.md`; raw run records are in `runs/<run-id>/`.

## Setup

- Actor: pluggable command interface (`loop_harness/model_actor.py`).
  The harness holds no provider credential; the operator's local
  wrapper calls Groq through a credential store and reports provider
  usage tokens. Models: `openai/gpt-oss-20b` (first arm) and
  `allam-2-7b` (weaker arm), both recorded as tier `cheap`, meter off.
- Task framing: the model receives the issue and the expected error
  signature and writes a Python reproduction script. Code containing
  the signature as a literal is rejected before execution. Scripts run
  only in the GitHub Actions Docker confinement (network off) against
  the buggy base commit; a pass requires the signature in the output,
  scored by the existing evaluator.
- Loop: governed, memory on, feedback on, max 3 attempts per task.
  The stop rule (same failure signature twice) ended most tasks at
  attempt 2, because every failure carried the same signature,
  `exit_1:repro-not-observed`.
- Rule proposals: one per failed task, proposed by the actor with a
  structured claim, entering the same referee/probation/governor path
  as judge proposals. Each run learned into its own seeded copy of
  the rule logs (2 active template rules at start), so experiment 5
  and 6 started from identical rulebook state.
- Budget: whole-run token cap per run, enforced from provider usage.
  Day total recorded: 62,411 tokens across all runs and smoke calls
  below, plus one failed smoke call whose usage was not recorded
  (about 500 tokens by analogy). Cap for the day was about 100,000.
  Cost $0, free tier.

## The runs

| Run | Experiment | Model | Score | Attempts | Proposals | Referee verdicts | Activated | Tokens |
|---|---|---|---|---|---|---|---|---|
| `addd3a6ef702` | 6 referee on | gpt-oss-20b | 1/10 | 20 | 9 | 9 escalated | 0 | 17,904 |
| `902308c26b95` | 5 referee off | gpt-oss-20b | 2/10 | 18 | 8 | none (off) | 8 | 16,594 |
| `c89560872a8f` | 6 referee on | allam-2-7b | 0/10 | 20 | 9 | 9 escalated | 0 | 16,141 |

Passes: gpt-oss-20b reproduced packaging-638 (attempt 2, experiment
6) and humanize-17 and humanize-62 (attempt 1, experiment 5).
allam-2-7b reproduced none; of its 20 attempts, 14 executed and did
not reproduce, 3 returned no code, 1 was rejected for containing the
signature literal, 2 actor calls failed. Against the scripted
baseline (10/10 every run, experiments 1-7) and the held PatchPilot
pair (7/10 earlier configuration, 3/10 with the feedback loop), a
cheap model writing reproductions from the issue alone scores 0-2/10.
The loop now discriminates; that was the point.

Interrupted runs, kept in the record and quoted nowhere above:
`a5ed4355e276` (first experiment 6 attempt; the model spent its whole
completion budget on reasoning and returned no parseable JSON four
times, then the provider rate-limited and the run stopped cleanly at
10,035 tokens), `0cc4764a911e` (experiment 5 attempt 1 killed by a
find_run race that re-found the previous run's dispatch; fixed in
commit e082083), `3f81d9172676` (allam-2-7b rejecting reasoning
parameters with HTTP 400; zero tokens spent).

## What prices the referee

Experiment 5 against 6, same model, same starting rulebook:

- Referee off: 8 actor proposals went straight to probation, all 8
  passed replay (each caught 41 recorded cases of the target
  signature, wrongly rejected 0), all 8 activated.
- Referee on: 9 actor proposals, 9 escalated to the human, 0
  cleared, 0 passages, 0 rejected, 0 activated. The allam arm
  repeated the shape exactly: 9 proposed, 9 escalated, 0 activated.

So the referee's measured effect today is total: it blocked 100% of
actor-proposed rules from activating, where probation alone blocked
0%. Whether that is protection or paralysis depends on the proposals,
and the proposals were mostly poor. The actor misunderstood the
failure it was shown (`exit_1:repro-not-observed` is the harness
saying the bug did not reproduce, not a reproducibility fault in the
environment), and proposed rules about aborting on missing modules,
capturing environment state, resetting the environment, and in one
case automatically retrying with a fresh environment, which directly
contradicts the active evidence-first rule. Activating those eight
rules in experiment 5 would have polluted the rulebook with
misdiagnoses. The referee prevented that, at the price of escalating
everything.

Why everything escalated: every proposal scoped itself to the same
condition as an active rule (`failure:exit_1:repro-not-observed`) with
a different action. Duplicate and contradiction are mechanical;
different-action-same-condition is the semantic remainder, and with no
judged referee configured it escalates by design rather than clearing
blind. Escalation rate 18/18 across both referee-on runs is therefore
a measurement of the missing judged referee, not of referee
discrimination. Clear, passage and reject verdicts remain exercised
only by the hand-checked fixtures.

Two more honest limits:

- Probation cannot judge these rules. Replay scope is the failure
  signature, and every proposal targeted the one signature all
  failures shared, so each caught all 41 recorded cases and touched
  no passing work. Probation passed rules it had no way to evaluate.
  Signature-scoped replay needs finer signatures (per task or per
  error class) before it prices anything.
- One signature for every failure also flattens the stop rule and the
  judge: the judge proposed nothing new in any run (already covered),
  and the governor stopped every failing task at attempt 2. A third
  attempt with a genuinely different approach never got to run.
  Distinguishing failure modes in the signature is the next
  instrument fix, before more runs.

## What remains

- A judged referee for the semantic remainder, flagged as judged,
  so clear/passage/reject can occur on real proposals and escalation
  rate becomes a number that can fall.
- Finer failure signatures so probation, the judge and the stop rule
  can discriminate.
- Tomorrow's budget: another roughly 100K free-tier tokens. The
  highest-value spend is experiment 6 with a judged referee on the
  same model, then the strong tier arm, not more identical runs.
