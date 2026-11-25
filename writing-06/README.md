# paper-structure-logic-review

Agent Skill for structural and logic review of an academic manuscript (论文结构与逻辑优化). It finds structural
problems in six dimensions, pins each one to a paragraph/sentence id with a verbatim quote, and turns it into an
executable edit (move, merge, split, delete, narrow a claim, add a transition or limitation). It does not polish
language and does not rewrite the paper.

## Use

Inside an agent harness the agent follows `SKILL.md`. Outside it (any machine with Python 3.8+):

```bash
export SL_WORK=/tmp/sl SL_OUT=/tmp/sl_out          # defaults: /app/work/sl and /app/output
python3 scripts/prepare.py path/to/case.json        # index + signals + chunks + early result.json
cat /tmp/sl/signals.md /tmp/sl/chunk_01.md ...      # read (a human or an agent)
$EDITOR /tmp/sl/review_01.md                        # write findings in the block format of SKILL.md
python3 scripts/build.py                            # CLEAN / FIX with exact problems
python3 scripts/build.py --final                    # render all outputs
```

Input: a `case.json` (with `case_id`, `task_instruction`, `output_contract`) next to the manuscript as segmented
`material.json` (paragraph ids kept), PDF, DOCX, Markdown, LaTeX or text; or long inline text in case.json.

## Outputs (`$SL_OUT`)

| file | content |
|---|---|
| `structure_review.md` | report: summary, six-dimension coverage, current vs proposed outline, prioritised edit plan, findings with quotes/evidence/actions and accept/partly/reject boxes, claim-evidence map, question loops, gaps |
| `annotated_manuscript.md` | the manuscript with each finding anchored in place (strike = replace/delete, + = new text, -> = destination) |
| `revised_manuscript.md` | a proposed revision: every executable edit (delete, replace/narrow, insert, sentence or paragraph move/merge) applied to a copy, paragraph ids kept; edits needing judgement are listed, not guessed |
| `revision_diff.md` | before -> after table, one row per applied edit, for accept / partly accept / reject |
| `edit_plan.csv`, `claim_evidence_map.csv` | the same items as tables for tracking decisions |
| `structure_review.json` | everything, plus the sentence index of every cited id |
| `result.json` | every `output_contract` key + `case_id`, status, uncertainty |

## Method

1. `prepare.py` (deterministic): segmentation, section-role guess, word shares, misplaced-paragraph cues,
   research-question/contribution sentences, causal/absolute wording, abstract/conclusion numbers absent from the
   body, near-duplicate sentences (word-stem or CJK-bigram Jaccard), weak joins, figure/table/reference integrity,
   truncation.
2. The model reads the full text and judges each candidate, adding what scripts cannot see (logic gaps, scope).
3. `build.py` (deterministic): every quote must be verbatim at its location (whitespace/quote-normalised), ids must
   exist, move/merge need a destination, narrowing edits need the exact new sentence, all six dimensions need a
   finding or a stated check, numbers in new text must already be in the manuscript.

## Limits

- Section roles are guessed from headings and wording; segmented material often carries only leaf headings.
- Sentence splitting is heuristic (abbreviation-aware for English, punctuation-based for Chinese).
- Figures are not inspected (text-only model); scanned PDFs without a text layer are reported, not OCRed.
- The quality of the diagnosis depends on the model's reading; the scripts guarantee traceability, not truth.

## Dependencies and maintenance

Python 3 standard library only. Optional: `pdftotext` (poppler), PyMuPDF or pdfplumber for PDFs. Version 1.0
(2026-11). Self-check: run the minimal example in `examples/minimal/` (see its README); build.py must print CLEAN.
