# LaTeX conventions (latex-compile-companion)

Short rules for sources that compile, stay editable and stay true to the case material.

## Project layout

```
latex/
  main.tex            preamble + \input of the parts; magic comment "% !TEX program = <engine>"
  sections/NN-*.tex   one file per section (\section + \label{sec:*})
  floats/tab-N.tex    one table per file (cells copied verbatim from the material)
  floats/fig-N.tex    one figure per file
  figures/            images exactly as supplied
  refs.bib            BibTeX database (keys surnameYEAR; "% src:" line above each entry)
  build.sh, BUILD.md  exact rebuild commands and environment record (written by scripts/finalize.py)
```

Preamble order: `fontenc` (pdfLaTeX only) -> geometry -> amsmath/amssymb -> graphicx -> booktabs/array/tabularx
-> natbib -> hyperref (last; cleveref after hyperref). Load each package once; a template class may already load
some (option clash).

## Traceability comments

Every paragraph, equation and float carries `% src: <material ids>` on the line above (for example
`% src: K07-P041, K07-P044`). Reconstructed content adds `% RECONSTRUCTED from <id>: <what was inferred>`;
items to verify add `% CHECK: <what>`. Comments do not print, survive editing and let a reader trace each paragraph to its source.

## Equations

- Display math: `equation` (one line), `align` (several aligned lines), `cases` / `aligned` inside `equation`
  for a system with one number. Number every equation the text refers to; `\label{eq:model}` + `\eqref{}`.
- Variables italic (`x`, `t`, `\lambda`); multi-letter names and units upright: `\mathrm{T}_{\mathrm{air}}`,
  `\mathrm{kPa}`, `12\,\mathrm{Hz}`. Thin space between number and unit.
- Flattened source math (`E=k1T2+k0 (3)`: lost sub- and superscripts) is rebuilt symbol by symbol; numbers keep their
  digits; units are typeset, not changed. Do not add terms, constants or steps the material does not give.
- Minus signs in math are `-` (typeset correctly); in text use `$-$` or `--` for ranges (`3--9`).

## Tables

- booktabs: `\toprule`, `\midrule`, `\bottomrule`, `\cmidrule(lr){2-3}` under a spanning header; no vertical
  rules, no `\hline` stacks. Caption above the table, label after the caption.
- Column count of the spec = cells per row (`\multicolumn{k}` counts as k). Numbers centred or right-aligned;
  keep the source precision and the `±` form (`13.6 $\pm$ 2.1`).
- Wide tables: `tabularx` with `X` columns and `\small`; landscape (`pdflscape`) for very wide ones; never
  `\resizebox` (it shrinks text below legibility and hides the problem).
- Notes under a table: `threeparttable` + `tablenotes` when installed, else a `\par\footnotesize` line.

## Figures

- `\includegraphics[width=0.85\linewidth]{figures/name}`, caption below the image, `\label` after `\caption`.
- Only images supplied by the case. Missing image: framed placeholder text and a gap entry.

## Citations and bibliography

- natbib numeric: `\usepackage[numbers,sort&compress]{natbib}`, `\bibliographystyle{unsrtnat}` (order of
  citation, like most journals' numeric style); plain `unsrt` when natbib is missing.
- One key per reference; `\cite{a,b}` for groups. BibTeX prints only cited entries, so a full `refs.bib` is fine.
- Never complete a reference from memory: fields come from the reference text in the material.

## Chinese documents

- XeLaTeX + `ctexart` (or `\usepackage{ctex}` with `article`); ctex picks installed fonts (`fontset=fandol` or
  the system Noto CJK). If a named font is missing, choose one from `fc-list :lang=zh` and record it.
- Mixed text: Western punctuation inside formulas, Chinese punctuation in Chinese prose; `~` before `\ref`.

## Templates

- Read the class (`\ClassError`, `\newcommand` for required fields, packages it loads), the guide and the
  example. Keep the class unmodified; fill required fields; record any deviation (missing class -> article).
- Required items that the material does not supply get `[TO BE SUPPLIED BY AUTHORS]` and a human check.

## Reproducible build

- Same engine, same passes: engine -> bibtex -> engine -> engine (texbuild.py stops when the .aux is stable).
- Record: TeX Live version, engine version, package dates/versions (from the log), fonts in the PDF,
  commands, pass count, source checksums. Clean-room builds (fresh copy, no stale .aux) are the reference.
