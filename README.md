# Loop Harness

A research harness for measuring self-improving agent loops honestly. Not a
product. Its entire value is a clean pipeline and numbers that can be compared
across months.

The question it exists to answer: does a governed self-improving loop actually
beat an ungoverned one, measured against a benchmark the loop cannot touch?

## How it works

Five parts plus a test console:

1. **Actor** (`loop_harness/actor.py`) — attempts one task, gets one attempt.
   Day 1 placeholder executes the task's declared command directly. Day 4:
   it receives the governor-released memory view of earlier attempts and
   records what it was given. The placeholder is still the actor: no build
   day so far schedules a model-calling LLM actor, so the loop plumbing is
   real but the attempts do not change their minds. Day 7: it can be shown
   the meter (tokens, time, cost used so far and the remaining per-task
   budget) when the `meter_visible` switch is on, and records whether it
   was shown (`meter_seen` on every result row).
2. **Evaluator** (`loop_harness/evaluator.py`) — scores an attempt against
   the task's own reality: exit code 0 passes, anything else fails, with a
   verdict record (pass/fail, evidence, failure signature). The signature is
   a normalized fingerprint of how it failed, temp-dir paths and hex
   addresses stripped so the same failure fingerprints identically across
   runs, and the exit code plus last error line kept so different failures
   stay distinct. One more signature exists for the FreeHand shape (Day 7):
   `step_blowup:<line>` when a single attempt's output repeats one line
   twenty or more times, a polling loop with no state change toward the
   goal; traceback frames are stripped first so a RecursionError is not
   misread as a loop. Mechanical only so far; judged scores, when they exist,
   will be flagged as judged, never mixed in silently.
3. **Memory** (`loop_harness/memory.py`) — append-only attempt log, hash
   chained so edits and deletions are detected on read; frozen entries, no
   update or delete method. The actor only ever sees the governor's release
   view (earlier attempts on the same task). Shipped Day 4.
4. **Governor** (`loop_harness/governor.py`) — budgets, the stop rule,
   promotion. Shipped Day 5. An experiment number sets the canonical
   switches (1: baseline, 2: ungoverned loop, 3: governed loop, 4:
   governed loop with attempt memory off); any switch set explicitly
   wins over the canonical value. After each failed attempt the governor
   checks the per-task budget (attempts, tokens, time) and then the stop
   rule (same failure signature twice in a row means stop; it fires only
   when it cuts a loop that had attempts left). A task that passes after
   a failure promotes the winning attempt's statement plus the signature
   it overcame; first-try passes and failed tasks promote nothing. Every
   task ends with a decision record in `runs/<run-id>/governor.jsonl`,
   promotions in `promotions.jsonl`, and `stop_rule_firings` /
   `promotions` counts in `summary.json`. With the governor off, the
   loop retries until it passes or the attempt budget runs out, and no
   stop rule or promotion applies.
5. **Benchmark runner** (`loop_harness/runner.py`) — runs one experiment
   configuration over a frozen task set, retrying failed tasks while the
   config's feedback loop allows it (up to `max_attempts_per_task`), each
   retry carrying the released memory view when the `memory` switch is on.
   Score in `summary.json` is per task, not per row, so retries never
   inflate the denominator; `attempts` counts rows.
   An experiment is pure configuration: governor on/off, memory on/off,
   feedback on/off, model choice, budget.
6. **Test console** (`loop_harness/console.py`, `console.html`) — plain HTML
   served by the harness on the local machine (loopback only, no build step).
   Start a run from a form, watch it live, read any finished run in full,
   compare runs side by side. It renders whatever is in `runs/`; it never
   generates per-run pages.

Phase 2, the rule evolution layer (master build prompt 0.8), adds three
more parts, built one per day after the Day 7 results landed:

7. **Rulebook** (`loop_harness/rulebook.py`) — append-only, hash-chained
   store of the rules the loop may learn, persisting across runs
   (`rulebook.jsonl`, created on the first proposal). Every rule is an
   immutable entry: id, text, provenance (the failure and evidence behind
   it), status (`proposed`, `probation`, `active`, `rejected`,
   `superseded`), and the referee verdict that moved it. A rule change is
   a new entry superseding the old one, never an edit; `supersede`
   closes one rule and opens its replacement with the lineage linked
   across rule ids. Shipped Day 8. The rule-proposing judge (Day 9) and
   the third referee (Day 10) write through it; the governor (Day 11)
   remains the promotion authority.
8. **Priority ladder** (`loop_harness/ladder.py`, `ladder.jsonl`) — the
   settled value order as versioned data, the lookup the referee applies
   when two rules collide. A version is a set of settled "above" pairs;
   the lookup answers "above", "below", or nothing when the ladder does
   not cover the pair, and an uncovered collision escalates to the human.
   Version 1 is the three pairs he settled on 2026-11-21: correctness of
   measurement above speed, safety above convenience, health and safety
   above money and property. A new version needs his signature. The
   ladder holds only what he settled: it does not guess the order of
   pairs he never ranked. Shipped Day 8.
9. **Rule-proposing judge** (`loop_harness/judge.py`) — reads recorded
   verdicts out of `runs/*/results.jsonl`, groups failures by signature,
   and proposes one rule per signature no live rule covers, with the
   failure, the evidence, the rule text (a mechanical template: fetch a
   new fact before retrying the same attempt, or confirm a judged verdict
   before it changes anything), and the cases it would have changed.
   It proposes only: the only write is `Rulebook.propose`, so new rules
   wait in status `proposed` for the referee. Re-running it over the
   same logs proposes nothing twice. Shipped Day 9; the first run over
   the recorded logs proposed two rules, `rule-exit-1-no-output`
   (14 cases) and `rule-exit-1-repro-not-observed` (1 case).
10. **Third referee** (`loop_harness/referee.py`) - judges one proposed
   rule against the full active rulebook and the priority ladder, never
   the daily attempts. Four verdicts: cleared to probation, a
   ladder-resolved conflict with a safe passage written (both rules, the
   situation, the winner), rejected with the conflicting rule named, or
   escalated to the human (mandatory on same-priority collisions,
   ladder-uncovered pairs, and anything touching safety). Mechanical
   checks on structured claims run first; the semantic remainder goes to
   a judged referee when one is configured and escalates when none is.
   Every verdict is an append-only, hash-chained record in
   `referee.jsonl`, written before the status move it causes. Shipped
   Day 10; both Day 9 proposals cleared to probation (no active rules to
   conflict with).
11. **Probation replay** (`loop_harness/probation.py`) - a probation rule
   is replayed against the past-case regression library (every scored
   attempt in `runs/`, frozen for the replay by a hash over the exact
   cases read) before it can activate. It must catch the failure it was
   written for and must not reject previously passing work; the
   tolerance for touched cases is zero and wrongly rejected good work is
   reported as its own count. The governor promotes from the replay
   numbers, not the label: pass to `active`, rejected good work to
   `rejected`, no target case in the library stays on probation.
   Results are append-only and hash-chained in `probation.jsonl`,
   written before the promotion they cause. Shipped Day 11.

## Running it

```sh
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m loop_harness.runner task_sets/trivial-v1.json
```

Results land in `runs/<run-id>/`: one JSONL row per task attempt
(`results.jsonl`), the append-only memory log (`memory.jsonl`), a
governor decision per task (`governor.jsonl`), promotions if any
(`promotions.jsonl`), plus a `summary.json` with the headline score.

## Test console

```sh
.venv/bin/python -m loop_harness.console [--port 8123]
```

Open http://127.0.0.1:8123/ in a browser. Pick a task set, set the
experiment switches (including the Day 11 rule-learning and referee
switches, recorded on every run), launch, and watch the run live;
finished runs can be read in full (every attempt with its evaluator
evidence) and compared side by side in the results table. The rulebook
view shows proposals, referee verdicts, safe passages, probation results
and active rules from their logs, read only. The console binds loopback
only and validates
every input at the boundary: task set names must be one of the discovered
sets, config switches are type- and range-checked, run ids are validated
before any path is touched.

## Task sets

A task set is a versioned JSON file: `{"version": "...", "tasks": [...]}`.
Each task has an `id`, a `description`, a `command` (list of argv strings,
run in a fresh temp dir), and an optional `timeout_seconds` (default 60).
A set, once used in a published run, never changes; new tasks mean a new
set version.

`task_sets/trivial-v1.json` is the Day 1 smoke set: one passing task, one
failing task, proving the pipeline end to end.

`task_sets/patchpilot-v1.json` is the Day 6 benchmark set: the 10 curated
PatchPilot issues (pyflakes 744/764/834, pyupgrade 194/437, packaging 638,
humanize 17/57/62/122), each with the base commit, the fix commit, the
expected error signature, and the verified reproduction snippet in
`meta`. It is frozen: once used in a published run it never changes.
A task passes only when the recorded error signature appears in the
reproduction output (`evaluate_repro`); a clean exit without the
signature is a fail, never a pass.

## GitHub Actions executor

PatchPilot tasks run on a fresh Actions runner per attempt, not on this
machine: the harness dispatches `.github/workflows/patchpilot-task.yml`
(workflow_dispatch), polls the run, and downloads the `repro-<run>-<task>-<attempt>`
artifact (`result.json` + `repro.log`) back into the run record. The job
clones the issue's repo at its base commit, installs it, and runs the
repro inside Docker (network off for the repro itself, image pinned by
digest and pulled fresh every run). The attempt is scored from the
artifact, not from the job conclusion.

```sh
echo '{"executor": "actions"}' > /tmp/actions-config.json
LOOP_HARNESS_GITHUB_TOKEN=<token> .venv/bin/python -m loop_harness.runner \
  task_sets/patchpilot-v1.json --config /tmp/actions-config.json
```

The token needs repo + workflow-dispatch access to
`abdullah129026/loop-harness`; it is read from the environment by name
only and never logged. Without it the runner refuses to start an Actions
run. The console form has the same executor switch. `executor: local`
(the default) runs task commands on this machine as before.

## Experiments

Day 5: the governor switch works, and the experiment number now sets the
canonical switches (an explicit switch still wins). A failed task retries
up to `max_attempts_per_task`, each retry carrying the released memory view
when `memory` is on; with the governor on, the loop also stops on a
repeated failure signature or a spent budget (attempts, tokens, or time),
and a retry that works is promoted. The console form presets the switches
when you pick an experiment.

- Experiment 1: single attempt, no loop (baseline).
- Experiment 2: ungoverned loop (feedback on, memory on, governor off).
- Experiment 3: governed loop (same as 2, governor on).
- Experiment 4: governed loop with attempt memory off.

Day 7 (FreeHand amendments, 0.9): every experiment runs on both actor
tiers (`actor_tier`: `cheap`, the default, and `strong`, the config-switch
model), and the results are reported per tier, never as one blended number.
The tier is a config label until a model-calling actor exists; `model`
stays null on both tiers meanwhile. The `meter_visible` switch, default
off, shows the actor its spend so far and remaining per-task budget; the
console shows the switch state on every run record in the compare table.
Budgets are per task, checked after whole attempts, never per step, so
nothing in the governor can induce a polling loop.

The Day 7 results are in `results/experiments-1-4-day7.md`: the full
8-run matrix (experiments 1-4 on both tiers), verified against the raw
run logs by hand.

Day 11 adds the `rule_learning` and `referee` switches to the config and
the console form, recorded on every row.

Day 12 wires rule learning into the runner and gives experiments 5-7
their canonical shapes, all on the governed loop (experiment 3's shape
plus learning):

- Experiment 5: rule learning on, referee off. Proposals go straight to
  probation; rules activate after probation only.
- Experiment 6: rule learning on, referee on. Proposals face the third
  referee before probation. 5 vs 6 prices the referee.
- Experiment 7: referee on, and rule learning is fed from judged cases
  as well as mechanical ones (`judged_rule_learning`); 5-6 learn from
  mechanical failures only.

After a rule-learning run's attempts are scored, the judge proposes from
that run's failures, the referee (or its recorded absence) disposes,
probation replays against the past-case library, and the governor
promotes from the replay numbers (`loop_harness/rule_learning.py`).
Each run learns into its own copy of the rule logs inside the run dir,
seeded from the committed logs, so compared experiments start from the
same rulebook state and no experiment mutates the committed book. The
starting state and every proposal, verdict and probation result land in
`runs/<run-id>/rule_learning.json`; the counts ride in `summary.json`.
The standalone commands (`python -m loop_harness.judge`,
`python -m loop_harness.referee`, `python -m loop_harness.probation`)
still run the layer by hand against the committed logs.

The Day 13 Phase 2 results are in
`results/experiments-5-7-phase2-day13.md`: experiments 5-7 on both
tiers, verified against the raw run logs by hand, with the Days 9-11
live layer history and the placeholder-actor caveat stated plainly.
All six runs scored 10/10 with zero proposals, so the referee is not
priced yet; that waits on a real model-calling actor.

## Real model actor (post Day 13)

The placeholder actor cannot fail, so it cannot price the referee. The
model actor (`loop_harness/model_actor.py`) fixes that without putting
any provider credential in this repo: the operator configures
`actor_command`, a local command that reads one JSON payload on stdin
and writes one JSON object on stdout. That command owns the provider
call and its authentication, however the operator stores it.

- Attempt: the harness sends the task (issue, expected error
  signature), the governor-released memory view, the active rules, and
  the meter only when `meter_visible` is on (default off). The command
  replies with `repro_code`, a short `statement`, and provider
  `usage.total_tokens`. Code containing the expected signature as a
  literal is rejected before execution.
- Execution: model-written code runs only in the GitHub Actions Docker
  confinement (network off), via the workflow's `repro_code_b64`
  input. It never runs as a local subprocess; the runner refuses that
  configuration.
- Rule proposals: once per failed task (rule learning on), the command
  is asked for one proposed rule with a structured claim. Proposals are
  recorded in `actor_proposals.jsonl` in the run dir and enter the
  rulebook through the same referee, probation and governor path as
  judge proposals. The actor proposes; it cannot activate anything.
- Budget: `max_tokens_per_run` is a whole-run cap (FreeHand 0.9),
  enforced by the runner from provider usage across attempts and
  proposals. A run that hits it stops cleanly, records
  `stopped_reason`, and keeps the full task set as its score
  denominator. A provider rate limit stops the run the same way; it is
  never retried into.
- Records: `actor_attempts.jsonl` in the run dir holds the exact code
  proposed per attempt; `summary.json` carries `whole_run_tokens`,
  `actor_proposal_tokens` and the cap. `model` and `actor_tier` are on
  every row's config, so results report per tier, never blended.

First pricing runs (2026-12-15) are written up in
`results/referee-pricing-real-actor-2026-12-15.md`, with figures and
exact log text indexed in `evidence/README.md`: experiment 6
(referee on) escalated 9/9 actor proposals and activated none,
experiment 5 (referee off) activated 8/8 after probation, scores
1/10 and 2/10 against the placeholder's 10/10. Judged-referee runs
(2026-12-16) are in `results/referee-pricing-judged-referee-2026-12-16.md`:
experiment 6 with a model judge scored 3/10, cleared 6 proposals,
rejected 1, escalated 0, at 5,751 judge tokens; experiment 5 with
finer signatures scored 4/10. Figures 7-9 in `evidence/README.md`.

Example config (the command is the operator's own wrapper):

```json
{"experiment": 6, "executor": "actions",
 "actor_command": ["python3", "/path/to/my_actor.py"],
 "model": "openai/gpt-oss-20b", "actor_tier": "cheap",
 "max_attempts_per_task": 3, "max_tokens_per_run": 45000}
```

## Judged referee (post Day 13)

The 2026-12-15 runs escalated 18/18 actor proposals: every proposal
scoped to the same condition as an active rule with a different action,
which is the semantic remainder mechanical checks cannot settle. The
judged referee (`loop_harness/model_referee.py`) is the same pluggable
shape as the actor: `referee_command` reads one `judge_rule` JSON
payload (proposed rule, full active rulebook, ladder) and replies with
a verdict (`cleared`, `passage`, `rejected`, `escalated`), reasoning,
any safe passages, and provider `usage.total_tokens`. Mechanical
finals (safety, same-priority, uncovered pair, duplicate, ladder
rejection) never reach the judge. It fails closed: judge error,
timeout, unparseable or invalid verdict, rate limit, or a whole-run
budget under the judge reserve all escalate, never clear. Every judged
verdict record carries `judge_model`, `judge_tokens` and the rationale,
and judge tokens count into `max_tokens_per_run` and
`summary.json`'s `whole_run_tokens` (`judged_referee_tokens` broken
out). Without `referee_command` the semantic remainder still escalates.

Failure signatures also gained a mode suffix after 2026-12-15:
`exit_1:repro-not-observed:<mode>` where mode is one of
`actor-call-failed`, `actor-no-code`, `actor-invalid-code`,
`signature-literal`, `wrong-exception`, `clean-exit`,
`executed-no-signature`. One flat signature had collapsed all of those,
flattening the stop rule, the judge and probation replay. The referee
treats a refined signature as overlapping its parent, so an active
parent-scoped rule still sends refined proposals to the semantic
remainder instead of clearing them as disjoint.

Example judged config (same wrapper can serve both commands):

```json
{"experiment": 6, "executor": "actions",
 "actor_command": ["python3", "/path/to/my_actor.py"],
 "referee_command": ["python3", "/path/to/my_actor.py"],
 "model": "openai/gpt-oss-20b", "referee_model": "openai/gpt-oss-20b",
 "actor_tier": "cheap",
 "max_attempts_per_task": 3, "max_tokens_per_run": 45000}
```


## Rules that never bend

- The loop under test can never touch the benchmark, the evaluator, or its
  own scores.
- Memory is append-only. Corrections are new entries, never edits.
- Judged scores are flagged as judged in every table and export.
- No invented numbers: an estimate says estimated and names its basis.
- API keys never in code, logs, or the repo. The harness holds no
  provider credential at all: the actor command owns authentication.
- Tests green before any push.

## Build plan

7 build days, one per daily run. Day 1: scaffold, task interface, runner
skeleton, results logging, trivial task set. Day 2: evaluator. Day 3: test
console. Day 4: memory. Day 5: governor. Day 6: PatchPilot benchmark set
v1 wired to GitHub Actions. Day 7: experiments 1-4 on task set v1, both
actor tiers, with the meter switch and the step-blowup signature;
results summary in `results/experiments-1-4-day7.md`.

Phase 2 (Days 8-13, master build prompt 0.8): the rule evolution layer.
Day 8: rulebook store and priority ladder. Day 9: rule-proposing judge
(two real proposals from the recorded logs, both waiting on the referee).
Day 10: third referee (both Day 9 proposals cleared to probation; no active rules to conflict with). Day 11: probation replay and console switches.
Day 12: experiments 5-7 on task set v1, both actor tiers. Day 13:
Phase 2 results summary in `results/experiments-5-7-phase2-day13.md`,
verified against the raw logs. The 13-day plan is complete; the next
step is a decision, not a build day: the real model-calling actor,
without which experiments 1-7 cannot discriminate between
configurations.