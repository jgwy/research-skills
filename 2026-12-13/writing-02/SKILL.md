---
name: latex-compile-companion
description: "Required for every LaTeX 写作与编译 (LaTeX writing and compilation) case (/input/case.json): read this SKILL.md first. Write, translate, repair or template-migrate a compilable LaTeX project from the supplied material; stdlib scripts dump the material with locators, probe the TeX setup, build clean-room with a file:line log doctor, audit numbers/labels/citations/tables against the material, and merge a measured build record into result.json."
---

# LaTeX compile companion

**Start here.** You are the author/editor and you write every file yourself; the scripts only measure. They are in
`S=/skills/weekly-skill/scripts` (or the `scripts/` folder next to this file). Budget: 64 requests, 900 s, 16k
tokens per reply. Plan to finish by about 600 s; one tool call per step below, several commands per call.

Read the actual last PDF, including equations and the smallest table labels. A text extractor may join letters into a ligature. Resolve any suspected change against the locked source and the printed glyphs. State the reason for a repeat measurement, preserve inclusive boundaries, and make the comparison direction explicit whenever the supplied decision uses them.

## Name the mode first (it decides what text you may write)

| mode | signal in the case | the text comes from | material is used for |
|---|---|---|---|
| write / translate | material (+ PDF) and a work order naming sections | the named source sections only | content and locators |
| repair | a supplied LaTeX project that fails or is wrong | the author's files, unchanged except fixes | checking numbers |
| migrate | an author draft (`.md`, `.docx`, `.tex`) + a template/class | **the draft, sentence by sentence** | checking numbers and references only |

Migrate is not write: never re-write the paper from the material, never add sections, sentences or results
the draft does not have, and never drop a draft sentence. A draft number that disagrees with the material is
kept as the draft has it and flagged (conflicts + human check). Read the class file for required macros
(`grep -n "ClassError\|newcommand\|@ifundefined" template/*.cls`) and the template guide before writing.

## Published source archives

A final production archive can contain a PDF figure with the same basename as the root TeX job or an explicitly included, author-supplied .bbl with no .bib database. The clean build retains those inputs and records their relative paths. Keep the original source tree when repairing and check the final PDF figure, citation and cross-reference. The builder excludes the root job PDF from the clean workspace so it must generate a fresh output.

## Steps

1. **Read the case (one call).**
   `cat /input/case.json; python3 $S/srcdump.py; python3 $S/texbuild.py probe`
   srcdump writes every material as line-addressable text (`/app/work/source/*.txt`; PDF -> `file.pdf p2 L14`,
   material.json -> unit ids, others -> `file L14`) and prints it when short. Read what you still need in ONE more
   call (`python3 $S/srcdump.py show NAME --from N --to M`, `srcdump.py ids P101:P108`, `grep -n`). Output over
   8 KB is cut, so read in slices. The probe says which engines/packages/fonts exist and which engine+class+hyperref
   combinations compile here: use only combinations marked OK.
2. **Plan (in your head, short).** Name the mode: *write/translate* (new project from material), *repair* (fix a
   supplied project), *migrate* (move a draft into a template). List each work-order requirement and the file that
   will satisfy it; list conflicts and gaps you already see (they go to the records, never silently "fixed").
3. **Write the project** under `/app/output/latex/` (main.tex + `sections/` + `tables/` + `figures/` + `refs.bib`).
   - Repair/migrate: `mkdir -p /app/output && cp -r /input/<project> /app/output/latex` first; never edit `/input`.
     Build before editing (step 4) to get the classified error list, then fix root causes with minimal edits.
   - Write one section file per reply (long Chinese sections in two halves); a reply that writes many files at
     once can exceed 16k tokens and end the run.
   - New files: the `write` tool; changes to existing files: `python3 - <<'EOF'` with `str.replace`, or rewrite the
     file. (`edit` refuses files not opened with `read` first.)
4. **Build and audit (one call):** `python3 $S/texbuild.py build && python3 $S/texaudit.py`
   texbuild compiles a clean copy (engine -> bibtex -> engine until stable), prints every error as
   `file:line [class] message / line / fix`, undefined refs/cites with near-miss keys, overfull boxes, BibTeX
   problems, PDF pages and `??` left in the PDF text; copies the PDF to `/app/output/main.pdf` and previews to
   `/app/output/preview/`. texaudit checks numbers typeset in the project against the material text
   (`/app/work/source/DATA.txt`), unescaped `%`/`&`/`#`, labels, citations vs .bib, table cell counts, floats,
   and internal notes leaking into the PDF. Fix everything real in ONE reply, rebuild. At most 3 build rounds.
   In repair mode, author numbers that are not in the data files are normal; only values that should mirror a
   data file (table cells, quoted results) and real conflicts matter.
5. **Write `/app/output/result.json`** (schema below) right after the first successful build, with status
   `partial`; improve it at the end. Then run `python3 $S/finalize.py`: it adds the measured `reproducibility`
   and `verification` blocks, writes `BUILD.md` and `latex/build.sh`, and lists missing contract keys or paths.
   Fix what it lists and run it once more.
6. Reply in 3-5 lines (status, files, open checks) and stop. When about 700 s have passed, stop improving: make
   sure result.json exists and finalize has run.

## result.json (every `output_contract` key of the case + `case_id`; records in the case's language)

```json
{"case_id": "<verbatim>", "status": "complete | complete_with_open_checks | partial",
 "deliverable": {"summary": "what was produced, 2-3 sentences", "mode": "write|repair|migrate",
   "project_dir": "latex/", "main": "latex/main.tex", "pdf": "main.pdf", "files": ["latex/sections/01-methods.tex", "..."],
   "requirements": [{"requirement": "<work-order item, verbatim>", "status": "met|partly met|not met|needs author",
                     "where": "latex/sections/02-results.tex:12-30", "how": "one line"}]},
 "preserved_facts": [{"fact": "what the number is", "value": "2.35 mm/y", "source": "<locator>",
                      "manuscript": "latex/tables/tab-1.tex:9", "handling": "verbatim | translated | unit typeset"}],
 "evidence_map": [{"claim": "short manuscript claim", "manuscript": "file:line", "source": "<locator>",
                   "source_quote": "verbatim source words (<= 25)"}],
 "change_log": {"changes": [{"file": "", "line": 0, "before": "", "after": "", "reason": "", "root_cause": ""}],
   "conflicts": [{"what": "", "values": ["", ""], "sources": ["", ""], "handling": "kept X, flagged"}],
   "gaps": ["material does not give ..."], "human_checks": ["specific question for the author"],
   "decisions": ["engine/class/package choices and why"]},
 "uncertainty": ["what could be wrong and why"]}
```
- `requirements`: one row per work-order item, including the length range (`draft_size`) and the language.
- `preserved_facts`: every number, unit, condition and named entity you typeset (all table cells may be one row
  per table with the cell list). `evidence_map`: one row per paragraph/equation/float, with a real locator.
- Repair: one `changes` row per fix (file:line, before/after, root cause; cascades grouped under their root).
- `status`: `complete` only if the build is clean and nothing needs the author; open conflicts or placeholders ->
  `complete_with_open_checks`; no PDF -> `partial` with the reason. Never claim what was not verified.

## Writing rules

- **Facts only from the material.** Every number, unit, condition, name, citation and caption comes from a
  supplied file; keep digits and precision exactly. Material conflicts (abstract vs table, text vs data file):
  keep the primary value (table/data), add a `conflicts` row and a human check; never average or choose silently.
  Typical silent conflicts to look for: randomised vs analysed counts, abstract vs table values, a citation
  number whose reference-list entry does not support the sentence, coefficient units that cannot be right.
- **Publication prose.** Edited academic prose in the requested language and length, every hedge and condition
  kept, no added claims, no framing outside the requested scope. Chinese: ctexart (or ctex) + XeLaTeX; give the
  English term in parentheses at first use (粒径（grain size）); keep source figure/table/equation numbers.
- **The PDF is the manuscript, not a report.** No editor commentary in typeset prose ("the source does not give
  ...", "see the human checks"): that goes to `% CHECK:` comments and the records.
- **Reach the requested length** (texaudit prints BODY LENGTH; finalize checks it against the case's range). Get
  there by covering the requested source sections completely: every procedure detail, condition, result and
  stated interpretation, each symbol defined after its equation, a sentence introducing each table/figure and
  what it shows according to the text. Do not pad by restating table rows or repeating a point, and never add
  content to reach a length: no rationale, definitions, methods or criteria the material does not state.
  Under length with every sentence sourced beats on length with invented text: mark the length
  requirement `partly met` with the reason. No derived numbers (ratios, percentages, ranges, summary statistics) unless
  the work order asks; if you derive one, show the calculation in a `% CALC:` comment and in the records.
- **Provenance in comments only.** `% src: <locator>` above every paragraph, equation and float; editor notes as
  `% CHECK:` comments. Nothing internal (ids, TODO, "src:") is typeset in the PDF.
- **Equations.** Transcribe every source equation symbol for symbol (every superscript, subscript and
  sign); re-read each one against the source text before building. `equation`/`align` with `\label{eq:..}`, cited with `\eqref`; variables italic, units and
  multi-letter names upright (`\mathrm{Re}`, `\mathrm{mg\,L^{-1}}`); define each symbol after its first
  equation; one symbol = one quantity everywhere. If the material only describes an equation, write it from the
  description with `% RECONSTRUCTED from <locator>` and a human check; if it cannot be derived, a visible
  placeholder + gap.
- **Tables.** booktabs three-line, no vertical rules, `\caption` above + `\label{tab:..}`, cells copied verbatim
  (minus as `$-$`, ± as `$\pm$`, keep SDs/brackets), unit in the header; wide tables: `tabularx`/`\small`, never
  `\resizebox` to hide overflow. Place `\input{tables/..}` after the paragraph that first cites it.
- **Figures.** Use only supplied images. A figure without an image file: a compilable placeholder box with the
  original number and caption (`\setcounter{figure}{N-1}` before it keeps the source number), listed in gaps.
  The model cannot see images: describe only what captions/text say.
- **Citations.** `\cite{key}` for every reference the text cites; .bib entries built only from the material's
  reference list and only for works the text actually cites (unless the work order asks for the whole list); missing fields stay missing (put a `% CHECK: incomplete in source` comment line above the entry, never a `note`
  field, which BibTeX prints in the reference list; add a human check); never
  invent authors, years, DOIs or pages. Keep the source's numbering order (unsrt/unsrtnat) unless told otherwise.
- **Template fields.** Fill from the material, else a visible `[TO BE SUPPLIED BY AUTHORS]` and a human check.
  Do not edit a supplied class file.

## Repair rules

- Map the project first: `python3 $S/project_links.py /app/output/latex/main.tex --output /app/work/links-before.json`
  lists every input/figure/bibliography path with file:line (graphicspath resolved in order; case mismatches
  that only work on case-insensitive disks). Correct a path token to the exact file name on disk; for macro-built
  paths use the TeX log.
- Fix the root cause with the smallest edit; keep the author's wording, structure and macros. Fix the first error
  of a file first; later errors are often its cascade (group them in the change log).
- Missing package (no network): remove it and replace its commands with core LaTeX
  (`references/error_catalog.md`), or define a tiny `\newcommand`; record the decision. Never download.
- Missing figure/section/label target: do not invent content and never move or attach the label to another
  existing object (that prints a wrong number such as "Section 1" or turns "Fig." into "Table"). Keep the
  author's sentence and replace only the `\ref{...}` by a visible placeholder, e.g. `Section~[missing: sec:xyz]`,
  log it and list it for the author. Keep author characters: a bare `&` becomes `\&`, not "and". Content errors (a value that disagrees with the data file) are listed with both values;
  never change the author's numbers. "Check the table against the data file" (核对) does not make the data file
  authoritative: a mismatch is flagged (both values, both locators, a `% CHECK` in the table file, a human check)
  and the author's value stays. Replace a value only if the work order literally says to take the data file's.
- Compare the final project with each requirement (engine, bibliography, no `??`, files) before finalizing.

## Exceptions

- No TeX engine / probe FAILED for every combination: deliver sources + `BUILD.md`, status `partial` ("not
  compiled: <reason>"); never claim a PDF.
- PDF without text layer: say so (gap); OCR only if `tesseract` exists.
- A script fails: read its message, continue by hand (`cd /app/work/texbuild/clean && xelatex
  -interaction=nonstopmode -file-line-error main.tex`), and keep result.json valid.
- Never spend calls on fonts/TFM experiments, reading these scripts, `read_image` (the model cannot view images;
  it fails), or subagents. At ~650 s stop editing: run finalize and end.

Files: `scripts/srcdump.py`, `scripts/texbuild.py`, `scripts/texaudit.py`, `scripts/finalize.py` (stdlib Python 3;
TeX Live tools, poppler `pdftotext`/`pdftoppm` if present); `references/error_catalog.md` (error -> root cause ->
fix, package substitutions); `references/latex_rules.md` (layout, equations, tables, CJK); `README.md` (usage,
limits, maintenance); `examples/minimal/` (synthetic example, not a real case); `tests/selftest.sh`; `bench/` (two synthetic
benchmark cases + `score.py`, objective metrics); `docs/EVIDENCE.md` (validation and limits).
