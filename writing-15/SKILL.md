---
name: thesis-revision-workbench
description: "Required for every 学位论文与长文档写作 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Versioned, source-checked revision of long manuscripts/thesis chapters: import with paragraph ids, quote and number verification, accept/reject, diff, rollback and fault receipts, editable manuscript with PDF/PNG preview, evidence map and change log."
---

# Thesis revision workbench (long-document, chapter-level edits with receipts)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Use this for every case of the long-document / thesis writing task: the case gives a manuscript split into
paragraph-id blocks (working chapters, `material.json`, Markdown, TeX or DOCX) and a workorder naming target
paragraphs to revise or annotate. The bundled CLI `scripts/revkit.py` (Python 3 stdlib; optional pandoc,
LibreOffice, pdftotext, pdftoppm, python-docx) does the bookkeeping that is hard to do reliably by hand:

- **Import receipt**: finds the manuscript, keeps original paragraph ids, hashes every block and input file,
  reports which targets were found or missing and any text conflicts between copies of the same paragraph.
- **Mechanically verified proposals**: every quotation must be an exact substring of a supplied block, reference
  or source file; every number in an annotation must appear in a verified quote or in the target paragraph;
  only workorder targets may be edited; original blocks are immutable. A refused proposal leaves the state
  unchanged and is logged.
- **Versions**: each accept makes a new version; `reject` records the reason; `cycle` performs a real rollback
  and re-application and proves by hash that the result equals the pre-rollback version.
- **Fault injection**: `faults` runs 10 deliberate invalid operations and records that each was refused with the
  state hash unchanged.
- **Consistency inventory**: abbreviations defined twice or used before definition, spelling variants,
  figure/table numbering gaps, citations missing from the reference list, units, target-paragraph numbers.
- **Export**: original-v0 record, revised Markdown, a format-preserving revised copy of the source files, DOCX,
  PDF and a PNG of the page holding the first annotation, diff, version history, evidence map (JSON + CSV),
  receipts, and a contract-complete `/app/output/result.json` with self-checks.

## Hard rules for this run

- Work only from files under `/input` (no web search, no subagents, no other skills). Budget: 64 requests,
  900 s, 16k tokens per reply. Keep every reply short; never write a long text in one turn.
- Use `revkit.py` for every state change. Do not edit files in `/app/output` by hand, and do not write your own
  generator scripts.
- Never change original paragraph text, tables, formulas, citations or headings. Your text goes into
  editorial annotations, clearly marked as new and not original research.
- No facts outside the supplied material. Do not invent experiments, results or references; do not silently
  correct a unit or number. Put doubts into `manual_confirmations` / `uncertainty`.

## Steps (about 15-22 tool calls)

`K="python3 /skills/weekly-skill/scripts/revkit.py"` (if the skill sits elsewhere, use that path).

1. **Import.** `$K init`. It prints the manuscript found, the targets with their sections, and writes a
   skeleton `result.json`. If a target is missing, do not annotate a substitute: report it (step 7) and
   continue with the targets that exist. If no manuscript was found, read `/input` (`ls -R`) and say so in
   the notes; the export still writes an honest partial result.
2. **Read each target in context.** `$K context <ID>` shows the full target, neighbours, related blocks
   (methods, results, tables sharing its terms or numbers) and the reference-list entries it cites.
   `$K show ID [ID ...]` prints full blocks; `$K find "phrase"` locates exact wording. Read the method and
   result blocks the target depends on before writing (2-4 calls per target are enough).
3. **Write the proposals** in one JSON file (`/app/work/proposals.json`, a list). For **each target write two
   candidates** with different focus (e.g. A: the scientific condition or limitation that governs the claim,
   B: a terminology or citation clarification). Template: `templates/proposal_template.json`. Each candidate:
   - `target`, `type` (`scientific_condition` | `limitation` | `clarification` | `terminology` | `source_conflict`)
   - `annotation`: 60-180 words in the manuscript's language, starting "Editorial annotation:". It must say
     something a careful reader needs at that exact place: the condition under which the target statement
     holds (sample, duration, material, test method, standard, statistical result), a limitation the authors
     report elsewhere, a mismatch between the claim and the cited reference or the reported data, or a term
     defined differently elsewhere. Name the paragraph ids it links (e.g. "see S01-P021"). Distinguish what
     the authors measured from what they interpret. State uncertainty plainly.
   - `quotes`: 2-4 exact, verbatim quotations (copy-paste, 12-300 chars) with their `block` id. At least one
     quote must come from a block other than the target (methods, results, table, limitation, reference).
   - Claims of absence ("only X is given", "not reported", "never") are the most common error: before writing one,
     `find` the key term and `show` the full methods/table blocks; tables and captions often hold what a paragraph
     omits. `propose` warns on such wording; re-check every warned candidate.
   - `rationale` (why this annotation at this target) and `uncertainty` (what the material cannot settle).
   - Every number you write must appear in one of your quotes or in the target text; otherwise propose fails.
   - Copy numbers exactly as the source writes them, with the source's own unit or none (">5k" stays ">5k",
     never "5k samples"). If a unit or qualifier is missing or ambiguous, say so in `uncertainty`; `propose`
     prints a warning when a number is followed by a word the source does not use: re-propose without it.
4. **Propose and decide individually.** `$K propose /app/work/proposals.json`. Fix any refused candidate
   (the reason is printed; refused candidates leave no trace in the state) and propose it again. Then, per
   target, accept the stronger candidate and reject the other with a specific reason:
   `$K accept PR1 PR3` and `$K reject PR2 --reason "..."` (one `reject` call per proposal).
5. **Version receipts.** `$K diff` (v0 -> current), `$K cycle` (real rollback + reapply, hash-checked),
   `$K faults` (deliberate invalid operations, state unchanged). One call each.
6. **Consistency.** `$K consistency`. Read its output, then check the scientific side yourself for the target
   chapters: is each term or abbreviation used with one meaning, do the numbers in the targets agree with the
   tables and results, do cited references match the claims, are there conflicting statements across chapters?
   A mechanical inventory alone is not verification: record what you actually checked and found.
7. **Notes.** Write `/app/work/notes.json` from `templates/notes_template.json`: `summary` (plus `summary_zh`,
   one Chinese sentence), `terminology`, `scientific_conditions`, `consistency` (findings with block ids),
   `source_conflicts`, `manual_confirmations` (at least the items you flagged in annotations), `unresolved`,
   `uncertainty`, `material_gaps`, `limits`, and optional extra `evidence` rows (`claim`, `quote`,
   `source_location`); export re-verifies every quote.
8. **Export.** `$K export --notes /app/work/notes.json`. It prints failing self-checks; fix the cause
   (e.g. a target without an accepted annotation) and export again. Finish with a 5-line summary of what was
   changed, where the files are, and what needs human confirmation.

If time runs short (more than ~700 s used or ~50 requests), skip to step 8 immediately: `export` without notes
still writes a complete, honest result.

## Output (all under /app/output)

| file | content |
|---|---|
| `result.json` | `case_id`, `deliverable` (paths, final version + hash, annotation texts, target coverage), `preserved_facts` (verbatim-preservation checks), `evidence_map`, `change_log`, `consistency_review`, `manual_confirmations`, `uncertainty`, `workflow_receipts`, `checks`, `limits`, `status` |
| `manuscript_revised.md` / `.docx` / `.pdf` / `_preview-N.png` | editable revised manuscript and real rendered previews (page N holds the first annotation) |
| `revised_source/` | the original file(s) with annotations inserted and every other byte unchanged |
| `manuscript_original_v0.md` | the imported original, for comparison |
| `diff_v0_to_final.md`, `version_history.json` | block-level diff, every version, proposal and decision |
| `evidence_map.json` / `.csv` | annotation -> verified quote -> block id |
| `receipts/` | import, consistency, rollback cycle, fault injection, exceptions |

## Exceptions and how they are handled

| situation | handling |
|---|---|
| target id not in the manuscript | reported in the import receipt, `checks.all_targets_found=false`, manual confirmation added; never substituted |
| two copies of a paragraph differ (e.g. chapter file vs JSON) | `copy_conflicts` in the receipt and `source_conflicts` in result.json; originals untouched |
| quotation not found / number not traceable | proposal refused with the reason, state unchanged |
| cited reference does not match the claim, or reference missing from the list | annotate or flag as manual confirmation; never rewrite the citation |
| unsupported or unreadable input format | `init` falls back to PDF/plain-text paragraphs, or exits with a failed receipt and a partial result.json |
| no DOCX/PDF converter | HTML preview, reason recorded in `limits` |
| budget nearly exhausted | run `export` at once; result.json is contract-complete at every stage |

More detail: `docs/METHOD.md` (method, limits, failure modes), `docs/CHECKLIST.md` (consistency checklist),
`examples/minimal/` (a tiny synthetic run; outputs there are examples, not case results).
