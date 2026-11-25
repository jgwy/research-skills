# literature-qa 1.0.0 - evidence-anchored question answering over a paragraph-numbered paper

## Purpose and users

Researchers, reviewers, students and agents who must answer concrete questions about one paper and let a reader
check every answer against the source: where a statement comes from (paper id + paragraph id + verbatim quote), under
which conditions it holds, and what the paper does not report. Typical inputs: a case with a paragraph-numbered paper
(abstract, body, table text, figure captions, references) and a list of questions, often in Chinese about an English
paper, in materials/manufacturing, computer science/ML, environmental engineering/photocatalysis or similar fields.

## What the base agent lacks, and the mechanism used here

| weakness of a plain agent | mechanism in this skill | where it is checked |
|---|---|---|
| quotes paraphrased, merged or attached to the wrong paragraph | each claim carries `{paragraph_id, quote}`; `final` checks the quote verbatim (Unicode/quote/dash/space normalised), moves it to the paragraph that contains it, or snaps a near-verbatim quote (similarity >= 0.86) to the exact source text | `evidence_check.json`, `verification` in result.json |
| numbers drift (rounded, unit changed, value from the abstract instead of the table) | every number in a `reported` claim must occur in a cited paragraph (digits, English number words and ranges are recognised) and in one of its quotes; untraced numbers are listed for repair | `NUMBER` / `QUOTE` lines, `untraced_numbers` |
| sub-questions silently dropped | prep splits each question into parts (a), (b), ... at question marks / semicolons (or uses given sub-questions); `final` requires a claim, a `not_reported` or an `unanswered_parts` entry for every part | `PART` lines |
| "not reported" asserted without looking, or a gap filled from memory | `not_reported` items carry the regex that was searched; `final` re-runs it over the paper and stores the hit list next to the item | `search_hits` in result.json |
| measured results, author explanations and own inferences mixed | `basis` per claim: measured / author_interpretation / cited_prior_work / reader_inference; `kind` (reported/inferred) derived from it | result.json claims |
| conflicts between abstract, body and tables go unnoticed | prep lists abstract/conclusion numbers that never occur in the body and table rows whose F1 lies outside precision/recall; the agent runs a consistency sweep (every asked value grepped across the paper, every stated derived number recomputed, question premises checked); conflicts are recorded with both quotes and verified | `conflicts`, `uncertainties` |
| reading scope self-reported | every `read`/`show` call is logged; `coverage` lists read, partially read and unread sections with reasons, and every keyword search | `coverage` |
| run cut off by its time, request or token caps leaves nothing | prep writes a contract-complete skeleton result.json first; one draft file per question keeps each reply small | `result.json` always present |

Boundary: the skill does not read figure pixels, PDFs, supplementary files or the web; it answers only from the
supplied text (abstract, body, table text, captions, reference entries). Values that exist only in a figure are
reported as not available.

## Call sequence

```
python3 /skills/*/scripts/litqa.py prep          # index, parts, section map, skeleton result.json
python3 /skills/*/scripts/litqa.py read 1        # one chunk per call, through the last chunk
python3 /skills/*/scripts/litqa.py grep '\bAPS\b|plasma spray'           # absence / targeted search
python3 /skills/*/scripts/litqa.py show C01-P017                          # whole paragraph(s)
# write /app/work/litqa/ans_1.json, ans_2.json, ... (one per question; shape in templates/answer.template.json)
python3 /skills/*/scripts/litqa.py final         # verify, repair, write deliverables
```

Paths can be redirected for standalone use: `LITQA_INPUT` (default `/input`), `LITQA_WORK` (`/app/work`),
`LITQA_OUT` (`/app/output`).

## Input (any of these shapes is accepted)

- `/input/case.json` with `case_id`, `material_version` (or `case_input_version`), paper id (`paper_id`, or
  `source.paper_id`), `task_instruction`, `output_contract`, a question list under any key containing
  `question`/`问题`/`query` (items as strings or objects with `question_id|qid|id` and `question|text|prompt`,
  optional `sub_questions`), and the paragraphs.
- Paragraphs: a list of objects with an id key (`paragraph_id|para_id|pid|id|block_id`) and a text key
  (`text|content|paragraph|body`), optional `section`/`kind`; table objects with `rows`/`cells`; a dict mapping ids to
  text; nested section objects; or separate files under `/input` (JSON/JSONL, or Markdown/text with `[ID]` markers).
- A paragraph manifest (key containing `manifest`/`paragraph_ids`/`段落`) is compared with the loaded paragraphs;
  missing ids are reported as an input gap.

## Output (`/app/output/result.json`, copy at `/app/answers.json`)

| field | content |
|---|---|
| `case_id`, `paper_id`, `material_version` | copied from the input |
| `status` | overall: answered / partial / insufficient_evidence / input_error |
| `answers[]` | per question: `question_id`, `question`, `status`, `answer`, `conditions[]`, `claims[]` (`claim_id`, `part`, `text`, `kind` reported/inferred, `basis`, `evidence[]` with `paper_id`, `paragraph_id`, `quote`, `section`, `verified`), `not_reported[]` (with `searched` regex and `search_hits`), `unanswered_parts[]` (part, text, reason), `conflicts[]` (both quotes, resolution) |
| `coverage` | read / partially read / unread sections with paragraph ranges and reasons, count of paragraphs read, keyword searches |
| `result`, `claims`, `uncertainties` | the same content in the generic contract shape (`claims` with `source_id` + `location`); any other `output_contract` key is filled too |
| `verification` | quotes verbatim / repaired / not found, numbers checked / untraced, absence searches, open problems |

Also written: `answers.md` (human-readable answers with evidence) and `evidence_check.json` (every repair and open
problem).

## Minimal example

`examples/minimal/` holds a synthetic six-paragraph case (`case.json`, invented text), a draft answer
(`ans_1.json`) and the output it produces (`result.example.json`, illustrative only, not a formal result). Run
`sh examples/minimal/run_example.sh`. The example shows a table value preferred over a conflicting abstract value,
a test condition from the methods paragraph, an author explanation labelled `author_interpretation`, and a
"not reported" part backed by a search.

## Self-check and acceptance

- `final` prints `DONE` only when every quote is verified, every number in a reported claim is traced, every part is
  addressed and every question has a draft.
- Open `answers.md` and read each answer against its quotes; `evidence_check.json` lists every automatic repair.
- `coverage.paragraphs_read` should be all non-reference paragraphs for papers up to ~16 chunks.

## Dependencies

Python 3.8+ standard library only (tested with 3.12). No network, no third-party packages, no external tools.

## FAQ / failure handling

- *prep says input_error*: no case.json, no question list or no paragraph text was found; the skeleton result.json
  already states it; write drafts with `input_error` and the reason.
- *FAILED quote*: the words are not in that paragraph (often a paraphrase or two sentences glued together); recopy
  5-30 consecutive words from the chunk text.
- *NUMBER untraced*: cite the paragraph or table that prints the number, or label the claim `reader_inference` if it
  is your own calculation.
- *PART missing*: add a claim, a `not_reported` or an `unanswered_parts` entry with that part letter.
- *Run out of time*: run `final` with the drafts written so far; missing questions are listed as open, never invented.

## Known limits

- Part splitting is punctuation-based; a question with an enumerated list inside one sentence counts as one part
  (the answer must still cover each item).
- Number tracing compares numeric tokens; it does not judge whether the number is attached to the right quantity.
- Conflict detection is assisted (candidate numbers + agent reading), not exhaustive.
- Figure-only values, equations rendered as images and supplementary data are outside the supplied text.

## Reuse

Works for any single-paper QA with paragraph ids (journal clubs, review checklists, data extraction for meta-
analyses, compliance checks of claims). For several papers, run once per paper or prefix ids per paper; the
evidence model (`paper_id` + `paragraph_id` + verbatim quote + basis) transfers unchanged.
