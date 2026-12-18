// The Referee Did Not Raise the Score
// Muhammad Abdullah Shah, Flux Studio, 18 December 2026
// Compile (from paper/): typst compile --root .. loop-harness-paper.typ loop-harness-paper.pdf
#set document(title: "The Referee Did Not Raise the Score: Variance, Verdicts, and a Probation Gate That Never Fired in a Governed Self-Improving Agent Loop", author: "Muhammad Abdullah Shah")
#set page(paper: "a4", columns: 2, margin: (x: 1.7cm, top: 2.1cm, bottom: 1.9cm),
  header: context { if counter(page).get().first() > 1 [
    #set text(size: 7.5pt, fill: luma(90))
    #smallcaps[The Referee Did Not Raise the Score] #h(1fr) M. A. Shah
    #v(-4pt) #line(length: 100%, stroke: 0.4pt + luma(180))
  ]},
  footer: context [
    #set text(size: 8pt, fill: luma(90))
    #align(center)[#counter(page).display()]
  ])
#set text(font: ("Libertinus Serif", "Liberation Serif"), size: 9.6pt, lang: "en")
#set par(justify: true, leading: 0.62em, spacing: 0.85em, first-line-indent: 1em)
#show heading: set text(font: ("Liberation Sans", "DejaVu Sans"))
#show heading.where(level: 1): it => block(above: 1.1em, below: 0.55em, sticky: true)[
  #set text(size: 11pt, weight: "bold"); #counter(heading).display() #h(0.5em) #smallcaps(it.body)]
#show heading.where(level: 2): it => block(above: 0.95em, below: 0.45em, sticky: true)[
  #set text(size: 10pt, weight: "bold", style: "italic"); #counter(heading).display() #h(0.5em) #it.body]
#set heading(numbering: "1.1")
#show figure: set block(breakable: false)
#show figure.caption: it => block(inset: (x: 0.4em), width: 100%)[
  #align(left)[
  #set text(size: 8.2pt); #set par(first-line-indent: 0pt, justify: true)
  *#it.supplement #context it.counter.display(it.numbering).* #it.body]]
#set figure(placement: auto)
#show table: set text(size: 7.6pt)
#show raw: set text(font: ("Liberation Mono", "DejaVu Sans Mono"), size: 8.4pt)
#set footnote.entry(separator: line(length: 30%, stroke: 0.4pt))

#place(top, scope: "parent", float: true, clearance: 1.2em)[
  #align(center)[
    #text(size: 17pt, weight: "bold")[The Referee Did Not Raise the Score]
    #v(0.35em)
    #text(size: 11.5pt, style: "italic")[Variance, Verdicts, and a Probation Gate That Never Fired\
    in a Governed Self-Improving Agent Loop]
    #v(0.9em)
    #text(size: 11pt)[Muhammad Abdullah Shah]
    #v(0.15em)
    #text(size: 9.5pt, fill: luma(70))[Flux Studio]
    #v(0.15em)
    #text(size: 9pt, fill: luma(70))[18 December 2026]
  ]
  #v(1.1em)
  #block(inset: (x: 1.6cm))[
    #set par(first-line-indent: 0pt)
    #text(size: 9pt)[*Abstract*---Self-improving agent loops are usually reported with a before score, an after score, and a claim that the loop learned. This paper reports what happened when we built the governance layer first (a rulebook, a referee that can clear, pass, reject, or escalate proposed rules, a probation replay gate, and a governor) and then measured it against a mechanical ground truth, repeatedly, at two model tiers. The task was reproducing real Python bugs from their issues: the model writes a reproduction script, the script runs in network-off confinement against the buggy commit, and a pass requires the recorded error signature in the output. The headline result is null. Across 7 counted runs per arm with a strong actor, a judged referee scored 41/70 against 44/70 with the referee off (means 5.86 and 6.29 of 10, medians both 6, rough 95% interval for the difference about -2.1 to +1.2 tasks per run). A large positive referee effect, 2 or more tasks per run, is ruled out on this task set; a small effect is not bounded. Three findings did hold up. First, variance is the dominant term: on identical setup a cheap actor's referee-off arm scored 4/10 one day and 0/10 the next, so single-run comparisons at this scale measure actor luck. Second, verdict discrimination appeared only with a strong proposer: cheap proposals were cleared almost in bulk (14 of 15), while strong proposals produced 22 cleared, 1 passage, 5 rejected, and 1 escalated of 29, at a judge cost of 8.2% of the judged arm's tokens. Third, the probation gate never blocked anything: 51 of 51 proposals passed replay in the strong repeats, and it passed every proposal on every day it ran. We also report two measurement failures that would have corrupted the record if left standing: reasoning tokens silently consuming a completion cap and masquerading as model behaviour (strong arms at 2/10 and 1/10 that measured our wrapper, not the model), and infrastructure losses that wasted about 250,796 tokens overnight and about 105,568 more in a carry-over pilot. That pilot, testing whether governed memory compounds across rounds on same-library tasks, produced round gaps of 0, +2, 0 rather than the pre-registered growing-gap signature, on a floor-heavy pool (4 passes in 36 slots) where the referee rejected nothing, so the mechanism was starved rather than refuted. The honest summary is that governance, as built here, priced itself (verdicts, cost, failure modes) without improving outcomes, and that measuring that properly took repeats, ground truth, and a refusal to quote single runs.]
    #v(0.5em)
    #text(size: 9pt)[*Keywords*---agent evaluation, self-improving loops, LLM-as-judge, governance, variance, negative results, bug reproduction.]
  ]
  #v(0.4em)
  #line(length: 100%, stroke: 0.6pt)
]

= Introduction

Agents that modify their own persistent memory present a measurement problem. The conventional demonstration proceeds in three steps: the agent is executed, reflections on its failures are written to memory, and the agent is executed again, with an improved score presented as evidence of learning. Several confounds are typically left uncontrolled in such demonstrations. The second run differs from the first in more ways than the memory. The model is stochastic, so scores move on their own. The tasks that pass every time and the tasks that never pass contribute nothing to the comparison but inflate the denominator. And the layer that is supposed to keep bad rules out is rarely priced at all: nobody reports how often it said no, what saying no cost, or whether it ever said no to anything that mattered.


The present study started from the opposite end. Before any model was permitted to modify memory, the governance machinery and the measuring instrument were built: an append-only memory with a hash chain, a rulebook with a priority ladder, a referee with four verdicts (clear, safe passage, reject, escalate), a probation stage that replays a proposed rule against recorded cases before activation, and a governor that enforces stop rules and budgets. The loop under test cannot touch the benchmark, the evaluator, or its own scores. Only then did a model begin attempting tasks, failing, and proposing rules.


The question addressed here is narrow: what does a referee buy, and what does it cost? After cheap-tier arms, repeated runs, strong-tier arms (7 counted runs per arm), and a carry-over pilot, the answer is negative on outcomes and positive on discrimination. The referee did not raise the score. It did discriminate, but only when the proposer was strong enough to write rules that collide with active ones. The probation gate, nominally the safety layer, never stopped a single rule. The largest effects in the record were not governance effects at all: they were run-to-run variance, a token cap consuming a reasoning model's output, and artifact downloads timing out.


This paper makes five contributions, all of them measurement contributions rather than capability claims:


+ A repeated-measures null result for referee governance on a mechanical-ground-truth task, with the interval stated and the effect size that is ruled out named (Section 5.4).
+ A variance measurement that invalidates single-run loop comparisons at this scale: a 0-to-4 swing on identical setup (Section 5.2).
+ Evidence that verdict discrimination is a property of the proposer tier, not just the judge: bulk clearance for cheap proposals, a real verdict spread for strong ones, with judge cost priced per verdict (Sections 5.2 to 5.4).
+ A negative result for signature-scoped probation replay: 51/51 passed in the strong repeats, zero blocks across every day it ran (Section 6).
+ Two disclosed measurement failures with diagnoses: the reasoning token truncation trap (Section 5.3) and infrastructure token waste large enough to exhaust a quota and shorten the design from 10 runs per arm to 7 (Section 7).


A sixth result, the carry-over pilot, is reported as a starved test rather than a refutation (Section 5.5). The distinction between "the theory failed" and "the test never engaged the mechanism" is maintained throughout.


= Related framing

Two design commitments came from prior work and shaped everything below. The first is that presets and governance can help weaker models and hurt stronger ones, so actor tier is an axis of the experiment, not a detail; the harness records tier per run and every experiment was designed to run at both tiers, following the FreeHand framing @freehand. The second is that budgets are whole-run and meter visibility is off by default, so the actor cannot optimise against a visible token meter. Both commitments are recorded in the repository README and the results write-ups, and both matter for reading the numbers: cheap and strong arms are never pooled, and token figures are provider-reported usage against a whole-run cap, not estimates.


Beyond that, this paper makes no literature claim it cannot support from its own record. The contribution is a measurement, with run identifiers, not a survey.


= The harness

== Tasks and ground truth

The main task set, #raw("patchpilot-v1"), is 10 curated real Python issues from four libraries (pyflakes, pyupgrade, packaging, humanize). For each task the model receives the issue and the expected error signature and writes a Python reproduction script. Code containing the signature as a literal is rejected before execution, so the model cannot pass by printing the answer. Scripts run only in GitHub Actions Docker confinement with the network off, against the buggy base commit. A pass requires the signature in the output, scored by the evaluator. Ground truth is mechanical: no model grades another model's success.


Each task allows at most 3 attempts. A stop rule ends a task early when the same failure signature repeats. Failure signatures are finer than pass/fail: #raw("exit_1:repro-not-observed:<mode>"), with modes for actor call failure, no code, invalid code, signature literal, wrong exception, clean exit, and executed with no signature. That refinement, added midway through the record, is itself one of the findings (Section 5.2): with one signature for every failure, the stop rule, the judge, and probation all go blind at once.


== The loop and its governance

After a failed task, the actor may propose one rule, with a structured claim, scoped to a failure condition. Proposals enter a fixed path. Mechanical checks run first and stay final: exact duplicates and direct contradictions with active rules are decided without a model. The semantic remainder, typically a different action scoped to the same condition as an active rule, goes to a judged referee when one is configured. The judge returns clear, safe passage (the proposal may activate under a named precedence), reject, or escalate. Judging fails closed: judge error, timeout, unparseable verdict, rate limit, or a budget under the judge reserve all escalate, never clear. Every judged verdict records the judge model, judge tokens, and rationale. Cleared and passage rules then face probation: replay against recorded cases in the rule's scope, checking that it catches its target signature and wrongly rejects nothing. Survivors activate into the rulebook and constrain later attempts through the governor.


Two experiment shapes price the referee. Experiment 5 runs with the referee off: proposals go straight to probation. Experiment 6 runs with the referee on. Both arms start from identical seeded rulebook state (2 active template rules in the first real-actor runs), so the only intended difference is the gate. Earlier scripted experiments 1 to 7 verified the pipeline end to end and scored 10/10 with zero proposals, because the placeholder actor ran the verified reproduction and nothing ever failed. Those runs are pipeline evidence only; no claim in this paper rests on them, and the results write-up says so in terms (#raw("results/experiments-1-4-day7.md")).


== Actors, tiers, and credentials

The actor is a pluggable command interface. The harness holds no provider credential; an operator-side wrapper calls the provider through a credential store and reports provider usage tokens. Cheap tier: #raw("openai/gpt-oss-20b") as actor and, where configured, judge, plus one weaker arm on #raw("allam-2-7b"). Strong tier: #raw("qwen4-max") as actor and proposer, judge unchanged (#raw("gpt-oss-20b")), so one variable moved. The carry-over pilot used #raw("qwen3.8-max") as actor and proposer with the same judge. Meter visibility was off in every counted run. Whole-run token caps were enforced from provider usage. All runs cost \$0 on free tiers or free quota.#footnote[Free quota here denotes provider-allocated token allowances at zero monetary cost; Section 7 accounts for their consumption.] The quota is what ended the strong repeats at 7 per arm instead of 10 (Section 7).


== Evidence discipline

Every figure in #raw("evidence/") is rendered from exact log text stored beside it, indexed in #raw("evidence/README.md"), with raw records in #raw("runs/<run-id>/"). Interrupted, crashed, superseded, and quota-stopped runs are kept in the record, named in the write-ups, and excluded from counted aggregates with the reason stated. Scores quoted in the strong repeats were verified from each run's #raw("summary.json"), cross-checked against #raw("results.jsonl") and the diagnostics file, not copied from a progress table. This discipline is what made the two measurement failures in Sections 5.3 and 7 diagnosable at all.


= Hypotheses

We state the hypotheses as they were held at the time, including the ones the data did not support.


H1 (governance improves outcomes). A judged referee, by keeping misdiagnosed or conflicting rules out of the rulebook, raises the score against the referee-off arm, or at minimum does not lower it while reducing rulebook pollution.


H2 (discrimination). The referee's verdicts discriminate between good and bad proposals: some clear, some are rejected, escalation is the exception rather than the default, and the price per verdict is small against the arm's token spend.


H3 (probation as safety layer). Signature-scoped replay catches rules that would wrongly reject recorded work before they activate.


H4 (tier interaction). Following the FreeHand framing, governance effects differ by actor tier; a stronger proposer writes rules worth governing, and a stronger actor leaves less headroom for governance to add score.


H5 (compounding, v2). Governed memory beats ungoverned memory over a sequence of same-library tasks: the judged-minus-off gap grows across rounds as carried rules accumulate, with observable transfer (a rule from an earlier round visibly shaping a later attempt) preceding any improvement claim. The success signature was pre-registered before the pilot ran: round 3 gap at least 1 task per 6 and larger than round 1 (#raw("results/v2-carryover-design-2026-12-18.md")).


= Results

== First real actor: escalation is not discrimination

The first measurement past the scripted wall ran on 2026-12-15 (#raw("results/referee-pricing-real-actor-2026-12-15.md"), figures 1 to 6). With #raw("gpt-oss-20b") as actor, referee on scored 1/10 (run #raw("addd3a6ef702"), 20 attempts, 17,904 tokens) and referee off scored 2/10 (run #raw("902308c26b95"), 18 attempts, 16,594 tokens). A weaker arm, #raw("allam-2-7b"), scored 0/10 (run #raw("c89560872a8f"), 16,141 tokens). Against the scripted 10/10 and a held earlier pair (7/10 in an earlier configuration, 3/10 with the feedback loop), a cheap model writing reproductions from the issue alone scores 0 to 2 of 10. The instrument therefore discriminated between configurations, which was the purpose of the exercise.


The referee's measured effect that day was total, and it was not discrimination. Referee off: 8 proposals went to probation, all 8 passed replay, all 8 activated. Referee on: 9 proposals, 9 escalated to the human, 0 activated. The weaker arm repeated the shape exactly: 9 proposed, 9 escalated, 0 activated. Escalation rate 18/18 across both referee-on runs.


Inspection of the proposals indicates that blocking them was not obviously incorrect. The actor misunderstood the failure it was shown: #raw("exit_1:repro-not-observed") is the harness saying the bug did not reproduce, not a reproducibility fault in the environment. It proposed rules about aborting on missing modules, capturing environment state, resetting the environment, and in one case automatically retrying with a fresh environment, which directly contradicts the active evidence-first rule. Activating the eight referee-off rules would have polluted the rulebook with misdiagnoses. The referee prevented that, at the price of escalating everything.


The mechanism matters for H2. Every proposal scoped itself to the same condition as an active rule with a different action. Duplicate and contradiction are mechanical; different-action-same-condition is the semantic remainder, and with no judged referee configured it escalates by design rather than clearing blind. So 18/18 measured the missing judge, not referee judgement. Two further limits were visible already: probation could not judge these rules, because every proposal targeted the one signature all failures shared, so each caught all 41 recorded cases and touched no passing work; and one signature for every failure flattened the stop rule, ending most tasks at attempt 2, so a third attempt with a genuinely different approach never ran. Day spend was 62,411 recorded tokens, \$0.


Interrupted runs that day are named in the write-up and quoted nowhere in the aggregates: #raw("a5ed4355e276") (reasoning consumed the completion budget, no parseable JSON four times, then rate limit, stopped cleanly at 10,035 tokens), #raw("0cc4764a911e") (a dispatch race, fixed in commit e082083), and #raw("3f81d9172676") (provider HTTP 400 on reasoning parameters, zero tokens). The first of those was an early sighting of the truncation trap that later invalidated the strong arms.


== Judged referee and repeats: variance is the headline

On 2026-12-16 the judged referee landed, together with finer failure signatures (#raw("results/referee-pricing-judged-referee-2026-12-16.md"), figures 7 to 9). Both changes in one build means day-against-day is not a pure one-variable comparison; the verdict behaviour is the result, the score movement is not cleanly attributable. Judged arm: 3/10 (run #raw("d32061166e93"), 18 attempts, 21,804 tokens, 7 proposals, 6 cleared, 1 rejected, 0 escalated, 6 activated). Referee off: 4/10 (run #raw("3a68eaf3d341"), 15,897 tokens, 6 proposals, 6 activated). The single rejection, the humanize-57 proposal conflicting with an active rule with the conflict named, was the first non-fixture rejection in the record. Escalation fell from 9/9 to 0/7. The judge cost 5,751 tokens on top of a 16,053-token actor spend, roughly 26% of the arm, about 820 tokens per verdict. Probation still blocked nothing: 6/6 passed in both arms, because every failure still carried the same mode, #raw("executed-no-signature"), so replay scope stayed undiscriminating.


One run each cannot separate a referee effect from actor luck, so on 2026-12-17 both arms repeated on identical setup (#raw("results/referee-pricing-repeat-arms-2026-12-17.md"), figures 10 to 12). Judged: 2/10 (run #raw("bfdb443e572e"), 24,561 tokens, 8 proposals, 8 cleared, 8 activated). Off: 0/10 (run #raw("bf1d2b1fa8b9"), 19,603 tokens, 10 proposals, 10 activated, all 20 attempts ending on the stop rule with the same finer signature).


The headline is variance, not the referee. On identical setup the referee-off arm scored 4/10 then 0/10; the judged arm scored 3/10 then 2/10. A 0-to-4 swing with nothing changed means any single-run comparison at this task count is measuring actor luck. Two-day totals read judged 5/20 against off 4/20, well within noise. Nothing showed the loop lifting outcomes, and nothing showed it hurting them either.


Verdict behaviour was stable where scores were not. Across both judged runs, 15 proposals reached the judge: 14 cleared, 1 rejected, 0 escalated, 0 passage. Judge price was stable too: 6,417 tokens on the repeat, about 26% of the arm, roughly 800 per verdict, matching the day before. Probation blocked nothing again, 8/8 judged and 10/10 off. Activation was not the bottleneck: the judged arm activated 8 rules, the off arm 10, and scores went down in both. Rules activating through a judged gate was priced and working; rules changing later attempts for the better was not shown.


For H2, the cheap tier already contains the seed of the strong-tier finding: 14 of 15 cleared is bulk clearance, not discrimination. A judge that clears almost everything functions as a toll rather than a filter. The strong tier was required to determine whether this reflected the judge or the proposals.


#figure(scope: "parent", placement: auto, image("../evidence/10-exp6-judged-repeat-summary.png", width: 88%), caption: [Judged repeat arm #raw("bfdb443e572e"): 2/10, 8 cleared, 0 escalated. The referee-off repeat the same day scored 0/10 after 4/10 the day before on identical setup.]) <fig1>


== Strong tier, first attempt: the truncation trap

The tier question (H4) was still open: does a stronger actor change what the loop does? On the evening of 2026-12-17 both arms ran with #raw("qwen4-max") as actor and proposer, judge unchanged (#raw("results/strong-actor-qwen-2026-12-17.md"), figures 13 to 16). Judged scored 2/10 (run #raw("aa4e3bb474bc"), 45,921 tokens, 8 proposals, 6 cleared, 2 passage, 8 activated). Off scored 1/10 (run #raw("5f192de8d40b"), 42,320 tokens, 10 proposals, 10 activated). Taken at face value, the strong model performed worse than the cheap one. In fact, those scores measured the wrapper, not the model.


Almost every failed attempt carried the signature #raw("exit_1:repro-not-observed:actor-no-code") with the statement "model reply was not JSON". That reads like a strong model refusing the output format. It was truncation. The actor wrapper capped completion at 1,500 tokens, a budget sized for the cheap actor. #raw("qwen4-max") is a reasoning model, and on its provider reasoning tokens count inside completion tokens. The wrapper asked for low reasoning effort, but the connector helper accepted that flag for compatibility and did not forward it, so it never reached the provider. A probe call after the arms, same prompt shape, same cap (figure 16, 1,764 tokens), showed completion 1,500 of which reasoning 1,500, #raw("finish_reason") length, 5,926 characters of mid-analysis reasoning, and empty content. The model was still thinking when the budget ran out. The run records agreed: every actor-no-code attempt totalled prompt plus the full 1,500 cap (about 1,834 to 1,950 tokens); the only attempts that produced code were the ones where reasoning finished inside the cap (632 to 1,227 total). The wrapper read content only, found no JSON, and recorded empty code. Parsing was never reached.


So 2/10 and 1/10 are invalid as strong-tier evidence, and the proposals were downstream of the same fault: variations on "must emit repro\_code", rules about a harness misconfiguration, not about the bugs. Two things still held. Passages happened live for the first time, 2 of 8 judged proposals with named safe passages (pyflakes-834, humanize-62), against 0 passage in both cheap judged runs, which proves the ladder mechanism end to end, with the caveat that the proposals judged were truncation artefacts. And verdicts still never escalated: 23 proposals judged across three judged days, 0 escalations. Probation blocked nothing again, 8/8 and 10/10.


This failure is treated at length because it is the most transferable result in the paper. A reasoning model plus a completion cap sized for a non-reasoning model produces empty content, a plausible-looking failure signature, rules proposed about the wrong problem, and a score table that invites exactly the wrong conclusion about model tier. Nothing in the score table itself indicates the fault. The diagnostic signals were the signature distribution (almost every failure identical), per-attempt token totals sitting exactly at the cap, and a probe that recorded #raw("finish_reason") and reasoning tokens. Any harness that does not record those two fields per call can publish this artefact as a finding.


#figure(scope: "parent", placement: auto, image("../evidence/16-qwen-actor-no-code-diagnosis.png", width: 88%), caption: [The probe that invalidated the first strong arms: reasoning 1,500 of 1,500 completion tokens, content empty, #raw("finish_reason") length.]) <fig2>


The fix was not a bigger cap. Raising completion to 8,000 with low reasoning effort still truncated: reasoning consumed 8,000 of 8,000 and no content was emitted. A reasoning model that reasons until the budget is exhausted will consume any cap it is given. The fix was an explicit thinking budget: #raw("thinking_budget=2000") stopped reasoning at exactly 2,000 tokens and code content returned. Per-call recording of #raw("finish_reason") and reasoning tokens was added at the same time, so truncation can never again masquerade as model behaviour (#raw("results/strong-actor-qwen-fixed-rerun-2026-12-17.md"), figure 20).


The fixed rerun, same evening: judged 6/10 (run #raw("dbec53b8a6ac"), 18 attempts, 53,774 tokens, 4 proposals, 2 cleared, 1 rejected, 1 escalated, 2 activated), off 7/10 (run #raw("520a8abdb5c4"), 15 attempts, 39,300 tokens, 3 proposals, 3 activated). Zero truncation: all 22 qwen calls in the judged arm and all 18 in the off arm finished with #raw("finish_reason") stop. Tier lifts, hugely: 6 and 7 against cheap arms at 3 and 2 judged, 4 and 0 off, a gap well outside the cheap actor's own 0-to-4 swing. The referee effect was still unproven at one run each, and the cheap repeats had just shown a single run can swing by 4 tasks, so a one-task gap was noise.


But the verdict spread was real. Four judged proposals produced 2 cleared, 1 rejected, and 1 escalated, the first escalation in a live judged run. The escalation was honest failure handling: the judge returned a safe passage that did not name both rules, the situation, and the winner, so the referee escalated instead of clearing blind. Cheap proposals were mostly cleared in bulk. Strong proposals actually collide with active rules, so the referee finally discriminated. Judge spend was 4,000 tokens, about 7% of the judged arm, roughly 1,000 per verdict, a much smaller share than the cheap tier's 26%, because the actor got more expensive while the judge did not. Reasoning was most of the bill: 34,440 of 53,774 whole-run tokens in the judged arm (64%) and 27,678 of 39,300 in the off arm (70%). The strong actor cost roughly double the cheap actor per arm, and most of that was thinking, not code.


The truncated runs stay in the record, superseded as tier evidence, not deleted. A record that shows a measurement fault and its fix is worth more than a clean-looking table.


== Strong repeats, 7 per arm: the null result, bounded

One fixed run per arm establishes a large tier gap. It does not establish a referee effect. The design therefore repeated both fixed arms toward a target of 10 counted runs per arm. The target was not reached: the #raw("qwen4-max") free quota, 1M tokens for the model, ran out during batch 7 at 7 counted runs per arm, with a 403 #raw("insufficient_quota") error. No model switch was made, because switching models mid-sample would have pooled two actors into one number. The write-up is named for what exists (#raw("results/strong-repeats-7-per-arm-2026-12-18.md"), figures 21 to 23).


Design was fixed for every counted run: #raw("qwen4-max") actor and proposer, #raw("thinking_budget=2000"), completion cap 8000, diagnostics per call, #raw("gpt-oss-20b") judge in the judged arm only, #raw("patchpilot-v1"), max 3 attempts, meter off, whole-run cap 150K tokens. The first pair is the 2026-12-17 fixed rerun; the other 12 counted runs are overnight 2026-12-18. Zero truncation in all 14 counted runs: 281 qwen calls in diagnostics (144 judged, 137 off), none truncated.


#figure(scope: "parent", placement: auto, table(columns: (auto, auto, auto, auto, auto, 1fr, auto, auto), align: left, inset: 4pt, stroke: 0.4pt + luma(180),
table.header([*Arm*], [*Run*], [*Score*], [*Attempts*], [*Proposals*], [*Verdicts*], [*Activated*], [*Tokens*]),
[judged], [#raw("dbec53b8a6ac")], [6/10], [18], [4], [2 cleared, 1 rejected, 1 escalated], [2], [53,774],
[judged], [#raw("040d75618aa1")], [6/10], [15], [4], [3 cleared, 1 rejected], [3], [47,225],
[judged], [#raw("a5dd24383c3d")], [8/10], [15], [2], [1 passage, 1 rejected], [1], [40,215],
[judged], [#raw("b08c924723ce")], [6/10], [16], [4], [3 cleared, 1 rejected], [3], [46,453],
[judged], [#raw("a72a3093179b")], [3/10], [18], [7], [6 cleared, 1 rejected], [6], [56,833],
[judged], [#raw("98e22213945c")], [8/10], [16], [2], [2 cleared], [2], [45,562],
[judged], [#raw("1a14b25217eb")], [4/10], [17], [6], [6 cleared], [6], [57,392],
[off], [#raw("520a8abdb5c4")], [7/10], [15], [3], [none (off)], [3], [39,300],
[off], [#raw("455fddec1551")], [7/10], [16], [3], [none (off)], [3], [40,996],
[off], [#raw("2d00261fb296")], [6/10], [16], [4], [none (off)], [4], [43,976],
[off], [#raw("ca4d4cb459b8")], [5/10], [17], [6], [none (off)], [6], [52,214],
[off], [#raw("1114b8d46ee4")], [7/10], [16], [4], [none (off)], [4], [41,234],
[off], [#raw("1ca3e17efa90")], [6/10], [16], [4], [none (off)], [4], [44,904],
[off], [#raw("2c21e540b009")], [6/10], [15], [4], [none (off)], [4], [41,489],
), caption: [Counted strong-tier runs, 7 per arm. Verdicts are shown for the judged arm; the referee-off arm has no verdicts by construction.]) <tab1>


Aggregate: judged scores 6, 6, 8, 6, 3, 8, 4 (mean 5.86, sample SD 1.86, median 6, range 3 to 8, total 41/70, 115 attempts, 29 proposals, 23 activated, 347,454 tokens). Off scores 7, 7, 6, 5, 7, 6, 6 (mean 6.29, SD 0.76, median 6, range 5 to 7, total 44/70, 111 attempts, 28 proposals, 28 activated, 304,113 tokens). Judge tokens 28,350, 8.2% of the judged total, about 978 per proposal.


No referee effect on score is shown, in either direction. Difference -0.43 tasks, standard error of the difference about 0.76, rough 95% interval about -2.1 to +1.2 tasks. The medians are identical. The mean gap is two bad judged runs, 3/10 and 4/10, against an off arm that never dropped below 5. That is variance, not evidence the referee hurts, and there is no sign it helps score either. H1 is not supported.


What 7 runs per arm can and cannot bound should be stated plainly, because "no significant difference" is often misread as "no difference". It rules out a large positive referee effect on this task set: a gain of 2 or more tasks per run sits outside the interval. It cannot bound a small effect. Anything between about -2 and +1 tasks per run is still consistent with these numbers, and 10 per arm would only have narrowed that modestly, not settled a sub-task effect. A claim either way at that size needs far more runs than either target. This paper does not establish that governance is useless; it establishes that no large gain was present in this setup, and that the burden of evidence for a small gain rests with whoever proposes to spend the additional runs.


The verdict behaviour is the real result, and it answers the question left open by the cheap tier. Of 29 judged proposals, 22 cleared, 1 passage, 5 rejected, 1 escalated. Six of 29 did not activate, and every rejection was a proposal colliding with an active rule. Activated 23 in the judged arm against 28 of 28 off. So bulk clearance at the cheap tier was substantially the proposals' fault: when the proposer writes specific rules, they collide, and the referee discriminates. H2 is supported at the strong tier and not at the cheap tier, which is itself a tier interaction (H4) in the opposite place from where we expected to find one. The cost of that discrimination is 28,350 judge tokens across 7 runs, 8.2% on top of the judged arm, about 978 tokens per verdict. Whether the 5 rejected rules would have hurt is still unmeasured: the wrongly-rejected count is 0 because nothing here tests the counterfactual. Discrimination is priced; its value is not.


Ceiling and floor effects consume much of the task set. packaging-638 and humanize-17 passed 7/7 in both arms; pyflakes-744 and pyflakes-764 passed 0/7 in both arms. Four of ten tasks carry no signal about the referee at all, so the effective comparison is 8 tasks, and the two dead pyflakes tasks cap every run at 8/10. Both 8/10 judged runs hit that ceiling. Per-task gaps that do exist, humanize-62 (5/7 judged, 7/7 off) and pyupgrade-437 (3/7 judged, 5/7 off), partly offset by humanize-57 (4/7 judged, 3/7 off), are single tasks flipping on a couple of runs, which is exactly what noise looks like. A task set in which 40% of tasks are saturated in one direction or the other is a blunt instrument, and that bluntness is part of why a small referee effect cannot be bounded here.


Cost: judged runs averaged 49,636 tokens against 43,445 off, a 6,192 gap, of which about 4,050 per run is judge tokens and the rest is more attempts (115 against 111) on the worse runs. Governance, as built, costs roughly a seventh more tokens per run for no measured score change. This is the pricing answer to the original question.


#figure(scope: "parent", placement: auto, image("../evidence/21-strong-repeats-aggregate.png", width: 88%), caption: [Strong repeats aggregate: judged mean 5.86 (SD 1.86), total 41/70; off mean 6.29 (SD 0.76), total 44/70; zero truncation in 281 recorded calls.]) <fig3>


== Carry-over pilot: a starved mechanism

The v1 design reseeds each arm, so it prices verdicts, not rule quality over time. The v2 design asked the compounding question (H5): sequences of 3 rounds, 6 same-library tasks per round, fresh rulebook per sequence, rules carried across rounds, paired task draw and order between arms, success pre-registered as a growing judged-minus-off gap with observable transfer before any improvement claim (#raw("results/v2-carryover-design-2026-12-18.md")).


Sourcing same-library tasks was its own result. Closed issues with a traceback signature and snippet, cross-referenced to a merged fix PR, verified in confinement with the signature required at the base commit and absent at the fix commit. Pyupgrade alone did not reach 18 verified tasks; per the design fallback the pool is two libraries, pyupgrade 12 plus pyflakes 6, labelled as such, which weakens transfer claims (#raw("results/v2-pool-report-2026-12-18.md")). Sourcing rejected 43 of 63 pyupgrade candidates and 72 of 78 pyflakes candidates; the verification gate rejected wrong-rewrite issues, a fix still crashing on Python 3.12, and snippets or flags that did not reproduce. A difficulty screen warned the pool was floor-heavy before the pilot ran: attempt 1 passed 0 of 18, attempt 2 with failure evidence passed 2 of 18. The main failure modes were guessing the wrong triggering snippet, calling the #raw("pyupgrade") binary that is not on PATH in confinement, and not knowing the required #raw("--pyXX-plus") flag. With approval, both arms were given the CLI invocation shape equally (module invocation, flag shape, write the snippet under /tmp, print stderr), shape only, never the task-specific flag value or snippet. The exact prompt addition is recorded in the pilot write-up.


The pilot ran 1 sequence per arm on #raw("qwen3.8-max"), judge unchanged, seed 20261218, judged arm first (#raw("results/v2-pilot-2026-12-18.md"), figures 24 to 26). Judged rounds: 0/6 (run #raw("5227edb53fc0"), 25,679 tokens), 2/6 (run #raw("b4898828dabb"), 37,857), 1/6 (run #raw("809e58df5476"), 53,734), total 3/18, sequence tokens 117,270 including 13,333 judge tokens. Off rounds: 0/6 (run #raw("482ec91b0abc"), 28,579), 0/6 (run #raw("95304ea6e1bd"), 38,576), 1/6 (run #raw("c360664086d3"), 54,378), total 1/18, sequence tokens 121,533. Round gaps judged minus off: 0, +2, 0. That is not the pre-registered growing-gap signature (round 3 gap at least 1 and larger than round 1). One pair proves nothing either way, and pilot scores are not pooled into any full count.


The reason we call this starved rather than refuted is in the verdict and pass counts. Both arms were floor-heavy even with the CLI shape: 4 passes in 36 task slots. The remaining failure was guessing the triggering snippet from the signature alone. Judged proposals numbered 16: 15 cleared, 1 passage, 0 rejected, 0 escalated. Round 1 verdicts were mechanical only, because a fresh rulebook has nothing to conflict with; semantic judging started in round 2 (9 judged, 8 cleared, 1 passage). With no rejection, governed and ungoverned rulebooks barely diverged: activated 15 judged against 17 off, the difference being one probation inconclusive in each arm plus proposal count. Whether a filter helps cannot be measured when nothing objectionable reaches the filter and the actor fails for a different reason. Transfer evidence was weak and generic: carried rules were mostly "verify the expected signature actually appears in output" and AST-version warnings, not library-specific technique. Module invocation appeared in 28 of 37 judged attempts and 33 of 40 off attempts, bare binary in none, but that is inseparable from the CLI-shape prompt both arms received. In the cleanest example, judged round 2 pyupgrade-437 passed on attempt 1 with correct module invocation and printed stderr under a round 1 rule about verifying the signature in output, while the off arm failed the same task in 3 attempts with the same invocation shape and a trivial #raw("x = 1") snippet. The difference was snippet choice, not invocation or rule following. No improvement claim is made from this pilot.


Cost also answered a design question. Sequence cost was about 120K tokens, not the 90K estimate, because attempts per round ran 11 to 15 and carried rules lengthen prompts each round. A full count at 6 pairs projects about 1.44M qwen tokens plus infrastructure headroom, well over one model quota. Truncation was zero in all 112 recorded qwen calls across counted rounds, so the Section 5.3 fix held on a second model.


The decision taken on 2026-12-18 was to end further testing rather than commit to 6 pairs on this pool. The reasoning is recorded here because it is part of the result: more runs of a starved test measure the floor more precisely. A real compounding test needs tasks the actor sometimes passes and rules that sometimes deserve rejection. This pool provided neither.


#figure(scope: "parent", placement: auto, image("../evidence/24-v2-pilot-per-round.png", width: 88%), caption: [Carry-over pilot, 1 pair: judged 0/6, 2/6, 1/6; off 0/6, 0/6, 1/6; gaps 0, +2, 0. Not the pre-registered growing-gap signature.]) <fig4>


= Probation: the gate that never fired

H3 is not supported at any tier, on any day, under either coarse or finer signatures. The counts, day by day from the write-ups: 2026-12-15, 8/8 passed in the referee-off arm, each rule catching 41 recorded cases of the shared signature and wrongly rejecting 0. 2026-12-16, 6/6 in both arms. 2026-12-17 cheap repeats, 8/8 judged and 10/10 off. Truncated strong arms, 8/8 and 10/10. Fixed strong arms, 2/2 judged (only cleared rules reach probation) and 3/3 off. Strong repeats, 23/23 judged and 28/28 off, 51/51 total, 0 failed, 0 inconclusive across 14 counted runs. Carry-over pilot, 15 of 16 judged and 17 of 18 off passed, 1 inconclusive per arm (the generic signature-literal rule), 0 failed.


The mechanism is not mysterious. Probation replay is scoped by failure signature. When every failure carries the same signature, or the same finer mode (#raw("executed-no-signature") on all 20 attempts of the cheap off repeat, for example), replay scope contains the target cases and no passing work the rule could wrongly reject. A rule scoped to that signature catches everything in scope by construction. Passing then means the rule is consistent with a set it cannot fail. Finer signatures did not fix this, because the failures themselves did not diversify: the actor kept failing the same way.


As a safety layer, signature-scoped probation is, in its present form, decorative. What would make it real is replay cases a rule could wrongly reject: passing attempts inside the rule's scope, near-miss signatures, and rules scoped more broadly than the failures that spawned them. None of those existed in this record. Until they do, probation counts should not be quoted as safety evidence in any loop paper, including this one. The referee, despite its null score effect, rejected 5 of 29 proposals at the strong tier. Probation rejected zero of 51.


= Infrastructure as a confound

Counted runs are not all the runs, and the uncounted ones cost real quota. In the strong repeats, nine incomplete run dirs from the overnight batches were not counted, all infrastructure crashes in the GitHub Actions artifact download (remote disconnects through the proxy tunnel, one killed hang, one download timeout), none of them model failures. Their recorded qwen token spend sums to about 250,796 tokens on runs that produced no counted result, plus judge tokens on the judged crashes that diagnostics do not record, so the true waste is higher. Then batch 7 hit the quota itself: judged run #raw("6bbc84e6df84") completed 5 real tasks with 2 passes before the last 5 tasks all failed with 403 quota errors (27,975 diagnostics tokens), and off run #raw("2610ad752151") failed 20 of 20 actor calls with 403 at 0 tokens. Neither is counted.


The quota accounting shows where the planning estimate went wrong. The model quota is 1M tokens. Counted runs used 623,217 qwen tokens (651,567 whole-run minus 28,350 judge). Crash waste was about 250,796, the quota-stopped partial 27,975, and the superseded truncated arms had already used 80,770 before the repeats started. That sums to about 982,758, with roughly 17K in probes and smoke calls. Planning for 10 per arm treated the quota as if only counted runs would draw on it. In fact 10 per arm counted alone projects to about 890K qwen tokens at the observed mean, which never left room for prior spend plus crash waste. The estimate error was ignoring everything that was not a counted run. Any future design on a fixed quota needs crash headroom budgeted as a line item; in this record it would have needed to be about 30% or more.


Two bugs hid parts of this. The batch driver scanned for rate-limit and quota wording in selected fields, but the recorded failure evidence was a bare "403" with no quota wording in the scanned fields, and the runner's rate-limit stop was 429-only, so both quota runs were appended to the progress table as fake rows, 2/10 and 0/10. Those rows were removed by hand and disclosed. The fix, treating 403 #raw("insufficient_quota") as a hard stop, landed before the v2 pilot, with tests (baseline 209 passed, then 217). The download crashes got a fix in the same period: idempotent artifact-list and zip-download GETs retry up to 5 attempts with exponential backoff and a fresh signed redirect each time, transport socket timeout 60s, HTTP errors not retried, dispatch never retried; the pilot later hardened retry to 10 attempts with backoff capped at 60s. Even so, the pilot discarded 7 partial rounds, about 105,568 qwen tokens wasted: a dispatch that omitted the task set so the workflow defaulted to the v1 set (1,276 tokens; fixed with a test, 218 passed), two runtime restarts that killed the driver mid-round (0 and 22,759 tokens), and four artifact-download timeouts (36,581, 18,186, 6,913, and 19,853 tokens). One contamination note is disclosed in the pilot write-up: the first discarded judged round 3 partial sat in the probation library during its first retry. Probation blocked nothing regardless.


The lesson generalises beyond this harness. Confinement through a remote CI system provides safety and mechanical ground truth, and charges for it in download failures that consume model quota on uncounted work. In this record, infrastructure waste (about 356K tokens across the strong repeats and the pilot) exceeded the entire judge spend by an order of magnitude. A loop paper that reports judge cost precisely and infrastructure waste not at all has its accounting inverted.


#figure(scope: "parent", placement: auto, image("../evidence/23-strong-repeats-quota-crashes.png", width: 88%), caption: [Incomplete crash dirs, about 250,796 wasted qwen tokens, quota stop at 7 per arm, and the accounting against the 1M token quota.]) <fig5>


= Discussion

== What the null result does and does not say

The strong repeats rule out a large positive referee effect on this task set and bound nothing small. That is a weaker statement than "referees do not help" and a stronger one than "inconclusive". It is also the statement the design could actually support. Proving a one-task effect against the observed variance would need far more runs than the 10 per arm originally targeted, let alone the 7 the quota allowed. The practical reading for a builder is about price: the judged arm cost about 6,192 more tokens per run than the off arm (49,636 against 43,445), roughly a seventh more, for no measured score change and 6 of 29 proposals kept out of the rulebook. If rulebook hygiene is worth that price in a given system, it should be paid knowingly, not in expectation of score gains.


== Discrimination needs a proposer worth governing

The tier interaction we found was not the one H4 predicted. Governance did not visibly help the cheap tier or hurt the strong tier on score. Instead, the referee's verdict distribution changed with proposer quality: 14 of 15 cleared at the cheap tier, 22 cleared, 1 passage, 5 rejected, 1 escalated of 29 at the strong tier, and 15 cleared, 1 passage, 0 rejected of 16 in the pilot, where a fresh rulebook left little to collide with. A referee can only discriminate among proposals that differ in ways that matter. Cheap proposals were generic misdiagnoses that mostly did not collide with active rules in a way the judge would reject; strong proposals were specific enough to conflict. Evaluating a judge on weak proposals therefore understates its discrimination, and evaluating it only on verdict counts, without a counterfactual test of the rejected rules, overstates its value. We did the first at the cheap tier and could not do the second at all. Both gaps are named here so the next design can close them.


== Variance first, claims second

The simplest result in this paper is also the one with the widest application. Identical setup, same model, same tasks: 4/10 then 0/10. Judged arm: 3/10 then 2/10. Strong judged arm across 7 runs: 3 to 8, SD 1.86, while the off arm sat at SD 0.76. Any loop comparison reported as one run against one run at 10 tasks is, on this evidence, reporting noise. Repeats are not a statistical luxury; they are the difference between measuring the loop and measuring the day. The same applies to task-set composition: with 4 of 10 tasks saturated (7/7 or 0/7 in both arms), the effective instrument was 8 tasks with a ceiling of 8, and both perfect-looking 8/10 runs were ceiling hits.


== The two failures that matter most

Two engineering lessons follow from this record: the truncation trap and quota accounting. Record #raw("finish_reason") and reasoning tokens on every call to a reasoning model, and treat a failure signature that suddenly dominates the distribution as a harness bug until proven otherwise. The strong arms at 2/10 and 1/10 would have entered a table as a tier result; the probe that caught it cost 1,764 tokens. And budget quota for everything that draws on it: counted runs, crashes, partials, superseded arms, probes. Our counted runs were 623K of a 1M quota; the design still ran out. Both failures share a shape: the accounting that was easy to see (scores, counted tokens) appeared sound, while the accounting that mattered (reasoning tokens inside the cap, uncounted token spend) went unrecorded until it produced a failure.


== Why testing ended here

Ending testing on 2026-12-18 was a decision, not a quota accident, although quota forced the shape of it. The remaining options were to pay for more #raw("qwen4-max") quota and finish 10 per arm, switch models for the remaining runs as a separate labelled arm, source an easier mixed-difficulty pool and rerun the carry-over design at 6 pairs (about 1.44M tokens plus headroom), or stop and write. Ten per arm would have narrowed the interval modestly without bounding a sub-task effect. A model switch measures a different actor. A new pool is a new design competing with other deadlines. The record as it stands already contains a bounded null, a variance measurement, a discrimination result with its price, a dead probation gate, and two diagnosed measurement failures. That constitutes a complete account. More runs of the same designs would have refined the numbers without materially changing the conclusions.


= Limitations

This is one task family (bug reproduction from issues), one main task set of 10 with 4 saturated tasks, two cheap models and two strong models from related families, and one judge model. The judge and the cheap actor were the same model (#raw("gpt-oss-20b")) in the cheap arms, so cheap-tier verdicts are a model judging its own tier's proposals; in the strong arms the judge was weaker than the proposer, which may cap discrimination quality. Rule quality was never priced directly: no run reused a learned rulebook on a fresh task set in the v1 design, and the v2 pilot that carried rules across rounds was floor-heavy with zero rejections. The counterfactual value of the 5 rejected strong-tier rules is unmeasured. Scores are binary per task, which hides partial progress. The strong repeats stopped at 7 per arm against a target of 10, for quota reasons that are themselves reported, and the interval in Section 5.4 is rough, computed from run-level means and SDs, not a task-level model. Infrastructure losses were excluded from counted aggregates; if download failures correlate with anything about a run, that exclusion could bias results, and we have no evidence either way beyond the failure mode being transport-level. The pilot is one pair and proves nothing alone. Costs are tokens on free tiers; dollar costs at paid prices would change the pricing conclusion's magnitude, not its sign. Finally, the actor received the expected error signature, which makes the task easier than open-ended debugging and harder to game than free-form repair; results may not transfer to patch-writing loops.


= Conclusion

We built the governance layer first and measured it against mechanical ground truth, repeatedly, at two tiers. The referee did not raise the score: 41/70 judged against 44/70 off at 7 runs per arm, medians identical, large gains ruled out, small effects unbounded. It did discriminate, but only when the proposer was strong enough to write rules that collide: 6 of 29 strong proposals kept out, at 8.2% token overhead, against 14 of 15 cheap proposals cleared in bulk. Probation never blocked anything, 51/51, and should not be quoted as a safety layer in this form. Variance dominated single runs, a token cap briefly impersonated a model tier, and infrastructure waste exceeded judge spend by an order of magnitude. A carry-over pilot starved its own mechanism and is reported as such.


None of this establishes that governance is worthless. It establishes that governance has a price, that the price is now measured for one concrete design, and that the score benefit that would justify the price was not in evidence. Loops that claim to learn should be held to the same standard: repeats, ground truth, verdict counts, waste accounting, and intervals instead of before-and-after scores. On that standard, the loop studied here did not learn its way to a better score. It established, precisely, what its governance cost and what it did not buy. For a measuring instrument, that is a result.


#page(columns: 1)[
#block(above: 0em, below: 0.55em, sticky: true)[#text(font: ("Liberation Sans", "DejaVu Sans"), size: 11pt, weight: "bold")[#smallcaps[Appendix A. Claims map]]]

Every quantitative claim in this paper traces to a results file in this repository. Run ids are given so any number can be checked against #raw("runs/<run-id>/") and the evidence index.


#figure(placement: none, table(columns: (1.4fr, 1.2fr, 1fr), align: left, inset: 4pt, stroke: 0.4pt + luma(180),
table.header([*Claim*], [*Evidence file*], [*Runs / figures*]),
[Scripted experiments 1 to 7 scored 10/10, zero proposals, pipeline only], [#raw("results/experiments-1-4-day7.md"), #raw("results/experiments-5-7-phase2-day13.md")], [8 matrix runs named in file],
[Cheap first arms: judged-off 2/10, referee-on 1/10, weaker arm 0/10; 18/18 escalated; probation 8/8; 41 recorded cases], [#raw("results/referee-pricing-real-actor-2026-12-15.md")], [#raw("addd3a6ef702"), #raw("902308c26b95"), #raw("c89560872a8f"); figures 1 to 6],
[Judged referee: 3/10 vs 4/10; 6 cleared, 1 rejected; judge 5,751 tokens, about 26%, about 820 per verdict; probation 6/6 both arms], [#raw("results/referee-pricing-judged-referee-2026-12-16.md")], [#raw("d32061166e93"), #raw("3a68eaf3d341"); figures 7 to 9],
[Cheap repeats: judged 2/10, off 0/10 after 4/10; two-day 5/20 vs 4/20; 14 of 15 cleared; judge about 26%, about 800 per verdict; probation 8/8 and 10/10], [#raw("results/referee-pricing-repeat-arms-2026-12-17.md")], [#raw("bfdb443e572e"), #raw("bf1d2b1fa8b9"); figures 10 to 12],
[Truncated strong arms 2/10 and 1/10 invalid; probe reasoning 1,500/1,500, content empty; first live passages 2 of 8; probation 8/8 and 10/10], [#raw("results/strong-actor-qwen-2026-12-17.md")], [#raw("aa4e3bb474bc"), #raw("5f192de8d40b"); figures 13 to 16],
[Cap 8,000 still truncated 8,000/8,000; #raw("thinking_budget=2000") fix; fixed arms 6/10 and 7/10, zero truncation; verdicts 2 cleared, 1 rejected, 1 escalated; reasoning 64% and 70% of tokens], [#raw("results/strong-actor-qwen-fixed-rerun-2026-12-17.md")], [#raw("dbec53b8a6ac"), #raw("520a8abdb5c4"); figures 17 to 20],
[Strong repeats 7 per arm: 41/70 vs 44/70, means 5.86 and 6.29, SDs 1.86 and 0.76, medians 6 and 6, interval about -2.1 to +1.2; verdicts 22/1/5/1 of 29; judge 28,350 tokens, 8.2%, about 978 per proposal; probation 51/51; ceiling and floor tasks 7/7 and 0/7], [#raw("results/strong-repeats-7-per-arm-2026-12-18.md")], [14 counted runs in Section 5.4 table; figures 21 to 23],
[Crash waste about 250,796 tokens, 9 incomplete dirs; quota accounting 623,217 + 250,796 + 27,975 + 80,770 about 982,758 of 1M; fake progress rows disclosed; download retry fix, 209 tests], [#raw("results/strong-repeats-7-per-arm-2026-12-18.md")], [Incomplete and quota dirs named in file; figure 23],
[V2 design and pre-registered growing-gap signature], [#raw("results/v2-carryover-design-2026-12-18.md")], [Design only, no runs],
[V2 pool: 18 verified, pyupgrade 12 + pyflakes 6; sourcing rejects 43/63 and 72/78; difficulty screen 0/18 then 2/18], [#raw("results/v2-pool-report-2026-12-18.md")], [#raw("task_sets/patchpilot-v2-pyupgrade-pyflakes.json")],
[V2 pilot: judged 0, 2, 1 = 3/18; off 0, 0, 1 = 1/18; gaps 0, +2, 0; 4 passes in 36 slots; verdicts 15 cleared, 1 passage, 0 rejected of 16; activated 15 vs 17; sequence cost about 120K; 6 pairs about 1.44M; truncation 0 in 112 calls], [#raw("results/v2-pilot-2026-12-18.md")], [#raw("5227edb53fc0"), #raw("b4898828dabb"), #raw("809e58df5476"), #raw("482ec91b0abc"), #raw("95304ea6e1bd"), #raw("c360664086d3"); figures 24 to 26],
[Pilot infra waste about 105,568 tokens, 7 partial rounds; dispatch fix, 218 tests], [#raw("results/v2-pilot-2026-12-18.md"), #raw("results/v2-pilot-progress-2026-12-18.json")], [Partials under #raw("runs/v2-pilot-infra/"); figure 26],
[FreeHand framing, tier axis, whole-run budgets, meter off], [#raw("results/experiments-5-7-phase2-day13.md"), #raw("README.md")], [arXiv:2612.02442 as cited there],
), caption: [Claims map. Every quantitative claim in this paper, its evidence file in the repository, and the run identifiers or figures against which it can be checked.]) <tab2>


#block(above: 1.1em, below: 0.55em, sticky: true)[#text(font: ("Liberation Sans", "DejaVu Sans"), size: 11pt, weight: "bold")[#smallcaps[Appendix B. Reproducibility notes]]]

The harness holds no provider credential; actor and judge are pluggable commands whose operator-side wrappers own authentication, so reproducing the model arms requires the reader's own provider access. Task sets are in #raw("task_sets/"). Confinement runs through the GitHub Actions workflows in #raw(".github/workflows/"). The repository containing code, results, and evidence is cited as @repo. Evidence figures are rendered from the exact log text in #raw("evidence/logs/") and indexed in #raw("evidence/README.md") with the raw record for each figure. Test suite at the time of writing: 218 passed locally. No new runs and no API calls were made in preparing this paper; it is written entirely from the existing record, per the decision of 2026-12-18 to end testing and write the paper.


#block(above: 1.1em, below: 0.55em, sticky: true)[#text(font: ("Liberation Sans", "DejaVu Sans"), size: 11pt, weight: "bold")[#smallcaps[References]]]
#bibliography("refs.bib", style: "ieee", title: none)
]
