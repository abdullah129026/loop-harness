# Paper

Draft of 2026-12-18, written after the decision to end further testing.
Source of truth for every number is `../results/`; Appendix A of the
paper maps each claim to its evidence file and run ids. Figures are
referenced from `../evidence/`, not copied.

- `loop-harness-paper.md`: full draft, LaTeX-ready structure (YAML
  frontmatter, numbered sections, tables, figure references). No PDF
  is committed because no native PDF toolchain (pandoc/LaTeX/typst) is
  available in the build environment; render with pandoc once available,
  for example `pandoc loop-harness-paper.md -o loop-harness-paper.pdf`.
  Do not substitute an HTML print-to-PDF.
