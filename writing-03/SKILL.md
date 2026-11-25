---
name: template-fit
description: "Required for every 学术格式与模板适配 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Re-typesets a LaTeX, Word, Markdown or material.json manuscript into a journal/thesis template or format rules: source-located spec with conflicts, template applied, PDF compiled and measured item by item, content fidelity proven."
---

# template-fit: academic template adaptation with measured checks

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled toolkit. Do not hand-build the deliverable, do not write your own checker scripts.

`K` = `python3 /skills/weekly-skill/scripts/fmtkit.py` (or `scripts/fmtkit.py` next to this file).
Python 3 stdlib; uses xelatex/pdflatex, poppler, PyMuPDF and pandoc when installed and degrades when not.

What the toolkit adds over doing it by hand:
- **Spec with sources.** Every format value (paper, columns, margins, font, size, spacing, heading numbering,
  caption positions, table rules, reference pattern and author limit, header/footer, TOC, embedding) is read from
  the template preamble, its comments, its example entries and the requirement files, with `file:line` or
  `file:$.json.path`. Values that disagree between sources are listed as conflicts with a precedence rule.
- **Deterministic adaptation.** Template preamble and front block, numbered headings, captions moved
  above/below, `\hline` tables -> booktabs three-line, reference list restyled with the template's own example
  entry as the field pattern (author truncation, order of first citation), supplied font files registered.
- **Measured, not asserted.** The compiled PDF is measured (page size, text block = margins, columns, body
  font and size, baseline pitch = line spacing, embedded fonts, `??`, header/footer, numbered headings, TOC) and
  every content unit is compared source vs output (word diff, number multiset, equations, captions, footnotes,
  citations, labels; numbers re-found in the PDF text).

## Budget: about 10-16 tool calls, finish by ~400 s

Caps are 64 requests / 900 s / 16k tokens per reply; bash calls time out at 60 s; tool output over 8 KB is cut.
Never spawn subagents, never use web search, never read the toolkit's source code, never try to view PNGs
(the model is text-only). Keep every reply short; write files with bash heredocs.

## Steps

1. `K intake` - classifies `/input` (manuscript, template, requirement files, fonts, images), prints the
   resolved spec with sources, conflicts, missing items, the reference pattern and the manuscript inventory.
   Writes `/app/work/decisions.json` (prefilled) and an early `/app/output/result.json`.
2. ONE bash call that `cat`s the template file(s) and requirement file(s) in full and `head -c 3000` of the
   manuscript, so you know the rules yourself (also the case's `task_instruction`). Do not page through
   long material: intake already inventoried it.
3. Edit `/app/work/decisions.json` only where the intake spec is wrong or incomplete (one bash call with
   `python3 - <<'EOF'` that loads, changes and saves it). Fields:
   - `spec`: decided values (keys as printed by intake: `paper, columns, margin_*_mm, column_gap_mm, body_font,
     body_size_pt, line_spacing, table_caption, figure_caption, table_rules, ref_author_limit, toc, header,
     footer, secnumdepth, ...`). Add a rule intake missed; never invent a value no file states.
   - `reasons`: for every conflict, replace the `AUTO ...` text with the rule you applied and why (which source
     wins and on what ground; the default order is in `references/method.md`). Keep the losing value visible:
     finalize reports it.
   - `ref_pattern`: field pattern for journal articles, e.g. `{authors} ({year}) {title}. \textit{{journal}}
     {volume}({issue}): {pages}.` (placeholders: authors title journal volume issue year pages); `ref_keep_first`
     (authors kept when truncating, if the rule says e.g. "a maximum of two authors per entry, et al. beyond that");
     `ref_reorder_by_citation` (numeric styles).
   - `front`: `title, authors, affiliations, abstract, keywords, short_title` only when the manuscript's own
     text must be split differently; `short_title` for running heads (must be a truncation of the real title).
   - `heading_shift` (1 = paper sections become thesis sections under one chapter), `unnumbered_headings`,
     `preamble_extra` (LaTeX lines for a rule the generator does not cover, e.g. a `\titleformat`).
4. Non-LaTeX manuscripts only (`material.json`, `.docx`, `.md`, PDF-only): `K scaffold` -> faithful LaTeX source in
   `/app/work/source.tex` (paragraph ids kept as `% src:` comments; `[n]` -> `\cite`, "Figure n" -> `\ref`,
   tables -> booktabs cells verbatim). It prints equations rebuilt from flattened text: fix only those LaTeX
   lines in `/app/work/source.tex` if a symbol is wrong (one bash call), keep the `RECONSTRUCTED` comment.
   PDF-only manuscripts: the scaffold drops running heads, page numbers and the TOC page, keeps footnotes,
   extracts the PDF's own figure images, rebuilds tables cell by cell and equations from the layout text (both
   flagged `RECONSTRUCTED`). Check them in ONE call against `pdftotext -layout -f P -l P <pdf> -` of the page
   named in the comment (sub/superscripts are flattened in PDF text, e.g. `k2m` for k_m^2), fix the LaTeX lines,
   and list each fix in notes `changes`. Build then reports `pdf_source_coverage` (source PDF text vs delivered PDF).
5. `K build` - assembles `/app/output/<name>_formatted.tex`, compiles (2-3 passes, bibtex if needed), measures
   the PDF and prints the checklist (`pass` / `FAIL` / `check`) and the fidelity report.
   - Fix every `FAIL` once: spec/decision problems in `decisions.json` then `K build`; a local LaTeX issue in the
     output `.tex` (edit with `python3 - <<'EOF'` + `str.replace`) then `K build --no-assemble`.
   - A `FAIL` that cannot be met (font neither installed nor supplied, rule impossible in the template) is not
     fixed by faking: leave it, it becomes a gap and a human check.
   - Known TeX-install gaps are repaired by the build itself and reported (missing `pzdr.tfm` for hyperref under
     XeTeX, missing `siunitx`, optional packages such as `titling`). Do not probe or patch the TeX installation
     yourself; if another package is missing, remove only that `\usepackage` line and list it as a gap.
   - Text edits / missing numbers in the fidelity report must be zero unless the change is a format change
     (heading number now generated, caption moved, an ALL-CAPS heading set in sentence case because a rule asks for it: the kit does this itself and lists it; never re-impose capitals the rules forbid). Never reword, merge, shorten or "improve" content.
6. ONE bash call: write `/app/work/notes.json`, then `K finalize`.
   `{"summary": "...", "decisions": ["conflict X: applied Y because Z", ...], "human_checks": ["..."],
   "gaps": ["..."], "uncertainty": ["..."], "changes": ["anything you changed by hand, with reason"]}`.
   `human_checks`: only items the kit has not already printed (it lists its own: placeholders, conflicts, fonts);
   never restate or translate a kit item.
   Finalize writes `result.json` (case_id + every output_contract key + status; `deliverable` leads with the
   finished manuscript's title, the delivered files, a one-line-per-rule spec conformance table and the formatted
   text itself), `DELIVERY.md`, `checklist.md`,
   `format_spec.json`, `evidence_map.json` (each requirement: rule text + source line -> decided value -> output lines -> measured; each content unit: source line -> output line), `changes.diff`, `build.sh`, `verify.sh` + `tools/` (re-measure the PDF), `inputs/`, preview PNGs. Then answer in 3-6 lines and stop.
   Never edit `result.json` by hand; put extra fields in notes `result_extra`.

## Core rules

- **Content is frozen.** Formatting only: every sentence, number, unit, equation, caption, footnote, citation
  and reference entry stays (references may be restyled field by field, never re-authored). A unit the template
  has no slot for (e.g. acknowledgements, data statement) is kept as an unnumbered section and reported.
- **Spec values come from files.** If no file states a value (e.g. no line spacing given), the class default
  applies and finalize lists it under `not_found_in_spec`; say so, do not guess a journal's house style.
- **Conflicts are decided and disclosed** with both sources; ambiguous ones go to `human_checks`.
- **Fonts:** the required font must be the one in the PDF. If it is not installed but font files are supplied
  in `/input`, the toolkit loads them by path; if neither, a fallback is used and reported as a gap.
- **Never run latex yourself in `/app/output`** (one pass leaves `??` in the delivered PDF); always rebuild with `K build`.
- **Deliver both:** editable source (`.tex`, plus `.docx` if the target is Word) and the compiled PDF with
  embedded fonts, previews, and the rebuild script.
- Missing material (figure file absent, reference unparseable, placeholder without content) stays visible as
  `[TO BE SUPPLIED: ...]` and is listed; never fabricate.

## Word targets

If the manuscript is `.docx` and the template is `.docx`/`.dotx` (intake prints `target=docx` and NEXT says
`wordfit`): run `K wordfit` instead of steps 4-5. It imports the template's style definitions and page setup into
the manuscript package (so images, footnotes, comments, revisions and fields survive), turns bold-only numbered
pseudo-headings into real Heading styles, applies Caption/Title/Normal styles, removes direct formatting that
overrides the template, renders the PDF with LibreOffice, measures it, and checks that every paragraph, table cell
and OOXML unit is unchanged. Then step 6 (notes + finalize). If the manuscript is LaTeX/material but Word output is
required, run steps 1-5 and then `K docx` (pandoc with the Word template as reference document + LibreOffice PDF).
Do not hand-patch the Word XML afterwards: a style the kit cannot apply goes to `human_checks`, not to a script of
your own (hand-patching Word XML is slow and easily runs past the time cap).

## Files

- `scripts/fmtkit.py` CLI; `fk_word.py` Word-to-Word template fitting; `fk_spec.py` spec extraction and conflicts; `fk_tex.py` LaTeX inventory, transforms,
  reference parsing/formatting; `fk_pdf.py` PDF measurement; `fk_common.py` helpers.
- `references/method.md` how each check is measured and its tolerance; known limits.
- `tests/selftest.sh` end-to-end self-test on the minimal example (spec, build, fidelity, contract keys).
- `README.md` usage, dependencies, supported inputs (English and Chinese format rules: 字号, 行距, 页边距, 三线表,
  GB/T 7714, 图/表题位置, 目录, 页眉页脚), maintenance. `examples/minimal/` a tiny case and an
  illustrative (not real) result.
