# Paper

"The Referee Did Not Raise the Score: Variance, Verdicts, and a
Probation Gate That Never Fired in a Governed Self-Improving Agent
Loop", Muhammad Abdullah Shah, Flux Studio, 18 December 2026.
Written after the decision of 2026-12-18 to end further testing.
Source of truth for every number is `../results/`; Appendix A of the
paper maps each claim to its evidence file and run ids. Figures are
referenced from `../evidence/`, not copied.

- `loop-harness-paper.pdf`: the paper, 11 pages, two-column academic
  layout (single-column appendix), compiled with Typst.
- `loop-harness-paper.typ`: Typst source. Compile from this directory
  with `typst compile --root .. loop-harness-paper.typ
  loop-harness-paper.pdf` (the root flag lets the source reference
  figures in `../evidence/`).
- `refs.bib`: references, IEEE style.
- `loop-harness-paper.md`: the original markdown draft the Typst
  source was rewritten from, kept for provenance.
