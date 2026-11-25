---
name: weekly-skill
description: "Required for every 文献研究质量评价 (study quality appraisal) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Indexes papers by page/section/sentence, picks a design-specific checklist and builds a dimension-judgement-evidence-grade table: verified verbatim quotes, not_reported instead of guesses, rule-based overall grade."
---

# Study quality appraisal (design -> checklist -> judgement -> located evidence -> grade)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts (`/skills/weekly-skill/scripts/`). Do not hand-build the deliverables or write your own parser.

What the scripts provide: a sentence index with stable locators (`D02-p3-s4` = document, page, sentence;
section name kept), a design guess with its evidence, a checklist matched to the design whose items cover the four
dimensions (design, evidence sufficiency, risk of bias, reporting completeness), candidate evidence sentences per
item, a checker that proves each quote is verbatim at its locator, and a fixed rule that turns item judgements into
the overall grade. Missing information is recorded as `not_reported` with the terms searched, never filled in.

## Hard rules for this run

- Use only the files under `/input`. No subagents, no web search, no outside knowledge about the study (e.g. its
  registry entry or later corrections) unless it is in the material. Never invent a quote, page, number or design.
- Budget: 64 model requests, 900 s. Keep replies short. `appraise.py index` writes a first `result.json`;
  `appraise.py check` rewrites it: run it after every document. With many documents, appraise each in about 3
  requests (items -> one appraisal file -> check); if time runs short, finish the remaining documents with the
  design, overall grade and the 3-4 most decisive items, and say so in `review_flags`.
- Quotes are copied character for character from `items` / `show` / `grep` output (a fragment of the sentence
  is fine; join two fragments of neighbouring sentences with `...`).

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py` then `python3 .../appraise.py index`.
   Index prints each document (full text from PDF/XML/HTML/text, or `abstract_only` records from Crossref /
   Europe PMC responses with no full text), pages, sentences, sections found, design guess and alternatives.
   Read the case instruction: which documents, which checklist or dimensions it asks for, which output fields.
   Index counts each study once: records in exports that share a DOI or title with an indexed document are listed
   as `DUPLICATE` (section `duplicate_exports`) and are not appraised again. `OTHER INPUT` lines are files that are
   not papers (e.g. earlier ratings, reader comments): read them with `show.py --file` and check
   every claim they make (step 3, `opinion_checks`).
2. For each document: `python3 .../appraise.py items --doc D01` (add `--checklist observational` etc. if the
   design guess is wrong; `--k 4` for more candidates). Read candidates; when needed use
   `appraise.py show --doc D01 --sid D01-p2-s7 --ctx 2` or `appraise.py grep --doc D01 'allocat|conceal'`.
3. Write `/app/work/appraisals/D01.json` with one heredoc:
   ```json
   {"doc": "D01", "title": "...", "doi": "...", "design": "stepped-wedge cluster trial", "checklist": "rct",
    "design_evidence": [{"sid": "D07-p4-s21", "quote": "a stepped-wedge cluster design"}],
    "items": [
     {"id": "B2", "judgement": "some_concerns", "bias_status": "possible",
      "evidence": [{"sid": "D07-p5-s8", "quote": "capsules matched in taste and colour"}],
      "rationale": "participants masked; masking of staff not stated"},
     {"id": "B3", "judgement": "not_reported", "bias_status": "insufficient_evidence", "evidence": [],
      "searched": "<terms> in full text", "rationale": "nothing found"}],
    "overall": "some_concerns", "key_concerns": ["..."], "strengths": ["..."],
    "review_flags": ["items a human must re-check and why"],
    "opinion_checks": [{"source": "<file>::<path to the opinion>", "reviewer": "<id as given>", "claim": "<one claim, paraphrased>",
                        "item": "B2", "verdict": "supported|contradicted|mixed|cannot_verify",
                        "evidence": [{"sid": "D07-p5-s8", "quote": "verbatim text"}],
                        "reason": "what the text shows vs what the opinion says"}]}
   ```
   One `opinion_checks` row per claim (one row per separate statement), plus a row with `"item": "overall"` when the
   opinion states a summary verdict (`check` warns about statements left out). The verdict follows the located text, never the number of reviewers who
   said it; a claim the material cannot decide is `cannot_verify` with the terms searched in `reason`. When two
   opinions disagree, say which one the text supports and change your own item judgement only on evidence.
   Judge every checklist item (ids from `items`; add your own item ids for case-specific checkpoints with a
   `category` of design / evidence / bias / reporting and a `question`). Then `python3 .../appraise.py check`
   and fix every `ERROR` (non-verbatim quote, missing evidence) and the warnings you agree with.
4. After all documents: write `/app/work/notes.json`
   `{"conclusion": "...", "comparison": "which studies are most / least reliable and why", "checklist_notes": "what the checklist missed for these papers (proposed item changes)", "limitations": ["..."]}`
   and run `appraise.py check` a last time. Final reply: 3-5 lines (grades per document, main concerns).

## Judgement scales and grading rule

Item judgement: `low` (the safeguard is shown to be in place), `some_concerns` (partial, unclear, minor problem
stated), `high` (the safeguard is shown to be missing, or a stated problem that can change the result),
`not_reported` (searched, nothing reported; say what you searched), `not_applicable` (say why).
Bias presence: `present` (a quote shows the problem), `possible` (indirect sign, partial reporting), `no_signal`
(the safeguard is described), `insufficient_evidence` (not reported or text unavailable).

Overall (computed by `check`, from bias items): `high` if any bias item is high or >= 3 are some_concerns /
not_reported; `some_concerns` if any is some_concerns / not_reported; `low` if all are low;
a document supplied only as an abstract is `insufficient_evidence (not assessable)`, with the provisional rule
result shown next to it (abstain rather than grade missing methods as high risk). If you
disagree, give your grade in `overall` with `override_reason` (the report then shows your grade as final and the
rule result next to it); a stated `overall` that differs from the rule without `override_reason` is an ERROR, so
the outputs never carry two grades for one study.

Silence is not evidence: an item the text does not report is `not_reported` (it counts toward some_concerns in the
rule), never `high`; `high` needs a quoted sentence that shows the problem itself.

Evidence priority: Methods / Results / tables over Abstract; the authors' own limitation statements count as
evidence of a problem; a claim in the Discussion is not evidence that a safeguard was used. An abstract-only
document cannot support `low` for a bias item (checker warns); prefer `not_reported` with
`"searched": "abstract only"`.

Reading the domains: apply each checklist item as worded and quote the sentence that decides it. Keep apart what was
planned, what was done and what was reported; a word in a title or heading is not evidence that a safeguard was used.
A safeguard counts (`low`) only when its method is described; a stated problem is `high` when it could plausibly change
the direction or size of the main result, `some_concerns` when that cannot be told. When `check` warns that a cited
table is not in the file, say that its values could not be verified. Judge the conclusion against the design in item
D1; funding and interest statements go to R3 and affect a bias item only with a quote that shows how.

## Exceptions

| situation | handling |
|---|---|
| no full text (abstract only) | appraise what the abstract states; bias items mostly `not_reported`; overall may be `insufficient_evidence`; flag for full-text review |
| PDF page without text layer | ingest OCRs a few pages; OCR text is lower confidence; untreated pages are listed in sources problems |
| table or figure not parseable | say which value could not be read; judge from text only; flag |
| design unclear or mixed | choose the closest checklist, name the alternative, add case-specific items |
| preprint or non-English text | note the version / language in `review_flags`; quote in the original language |
| key evidence missing | `not_reported` + `searched`; never assume the safeguard was used |
| same study in several exports / files | appraised once (the full text if any); others listed in `duplicate_exports` |
| supplied opinions or ratings disagree | each claim checked in `opinion_checks` (supported / contradicted / mixed / cannot_verify) with a quote |

## Output (`/app/output/`)

`result.json` (all `output_contract` keys + `case_id`; named sections `summary`, `duplicate_exports`, `supplied_opinions`, `results` (per-document
appraisal with design, checklist, overall rule result and reason, every item row), `evidence` (verification
count, locator format, scales), `status`, `uncertainties`, kit-built `sources` and `change_records`), `appraisal_report.md` (one table per document),
`appraisal_table.csv`, `review_sheet.csv` (blank reviewer-2 columns for agreement, adjudication and checklist
change proposals). Recompute with `appraise.py check`. See `README.md` for the checklists and an example.
