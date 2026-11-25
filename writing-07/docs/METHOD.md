# Method

## Problem
A base agent asked to write an introduction from a paper tends to (1) open with filler ("has attracted increasing
attention"), (2) summarise cited works one by one instead of comparing them, (3) state a gap that no cited work
supports ("no study has ever ..."), (4) list contributions larger than the results, and (5) attach citation numbers
that do not match what the cited sentence said. None of this is visible to a reviewer without re-reading the paper.

## Approach: write against a ledger, then let a checker bind every sentence
1. **Citation-context map and seeds** (`init`, `refs`, `seeds`, `ctx`). The reference list is parsed; every in-text marker (`[3]`,
   `[n-m]`, `[n,m]`, author-year) is resolved to the verbatim sentence and block id that cites it. This is the
   only evidence the material holds about a cited work, so related-work claims are written from it (second-hand,
   attributed). Each citing sentence becomes a seed `S<k>`; a ledger line `"from":["S7"]` copies its verbatim text,
   block and reference numbers, so the writer never retypes quotes. Works never cited in the text are flagged title-only. Reference lists in text/PDF input are split by
   their running numbers across pages; section headings are recovered from Markdown/numbered headings and PDF lines.
2. **Ledger** (`/app/work/ledger.jsonl`): typed items. `B` background and `W` related work carry reference numbers
   and a verbatim quote; `W` items carry the same comparison fields (group, setting, method, finding, limitation);
   `GAP` items name the items they are derived from and the contributions that answer them; `K` contributions quote
   the paper's own results and name the figure/table.
3. **Checks** (`check`, `build`): quotes matched against real block ids (a near match only warns); reference numbers exist; the quoted
   block cites that reference (warning); gap derivation and valid optional gap -> contribution links; contribution
   evidence not from the introduction alone; the numbers of an item (years and trivial ones aside) occur in its quotation; overclaim words ("first", "novel", 首次, 填补空白) only when a quote says so; generic filler phrases;
   untagged sentences about other studies; coverage of the works the source paper cites in its own introduction (reported);
   requested length and explicitly requested sections; process language ("the material", "材料") in the text; limits of
   cited works must come from a citing sentence, be marked as author judgement, or be "not stated".
4. **Rendering** (`build`): tags become the material's own citation numbers (compressed ranges) or author-year;
   the cited reference entries are appended verbatim. `result.json` carries the full text (whole and by section) and,
   for every claim, the rendered sentence, its citations, the reference entries and the verbatim source sentence with
   its block id and match result; every number carries the source sentence that reports it. Author questions and source conflicts follow the manuscript in `deliverable.md`, also in
   `author_questions.md`, and flag every map row citing the questioned reference. Verification tables (related-work matrix, gap derivation,
   contribution alignment, sentence-level citation map, coverage, metadata gaps) go to `deliverable.md` and
   `result.json`.

## Writing and checking are separate
The model writes; the kit only verifies and renders. Errors are fixed by appending a corrected ledger line or by
editing the draft, then building again. `status` is `complete` only with zero errors and all constraints passing.

## New capabilities

| capability | what a base agent does without it |
|---|---|
| Citation-context map: each reference -> the verbatim sentence(s) that cite it | cites by reference titles |
| Claim-level binding (tag -> ledger item -> verbatim quote -> reference) with machine checks | none, or ad hoc substring checks on chosen quotes |
| Related work as a comparison matrix (same dimensions per work, grouped by route) | prose grouping; dimensions vary between works |
| Gap derivation (gap <- named works and basis -> contribution that answers it) | gap stated in prose with no traceable basis |
| Contribution-evidence alignment (own result quote, Fig/Table, scope) and correction of author overclaims | copies supplied claims |
| Reference audit (cited-but-missing, placeholder DOI, duplicates, title vs citing sentence) | not done |
| Robust input: material.json, Markdown/TXT, text PDF, scanned PDF (OCR) | reads whatever it finds |
| Time discipline (skeleton result at init, t+Ns on every command, paging under 7 KB) | may time out with no output |

## Boundary vs existing tools

- **General chat model** (the same model without the skill): it can write fluent introductions. It
  does not bind citations to what the source says about each work. The skill adds no
  knowledge. It constrains and verifies; prose quality still comes from the model.
- **Reference managers** (Zotero, EndNote and their AI review-draft features): they store and format metadata and can
  draft a review from abstracts. They do not know which sentence of *this* paper cites which work. They do not check
  that a draft's claim matches that sentence, and they do not tie contributions to the paper's own tables. The kit
  keeps the material's numbering and copies entries verbatim; it does not format to a journal style beyond numeric
  and author-year.
- **Literature-search/RAG tools**: they find new papers. This skill deliberately uses no network and adds no outside
  works: coverage means coverage of the works the paper itself cites.
- **What the skill cannot do**: read the cited papers (claims about them are second-hand, and labelled so), verify
  metadata online, judge whether a paraphrase is faithful in meaning (its checks are lexical), or see figures (the
  model is text-only; captions are used).

## Failure handling
No reference list -> no invented references, the paper's own statements without numbers, human confirmation item.
Introduction missing -> background from discussion/method citing sentences, title-only works limited to their titles.
Author notes or drafts -> corrections recorded as revisions (original, revised, reason).
Unknown target style -> material numbering kept, flagged for confirmation. Missing renderers -> HTML preview, noted.
Time short -> build immediately; the result is marked partial with the reason.

Scanned PDF -> OCR (pdftoppm + tesseract) of up to 12 pages, noted as OCR text. Citation numbers missing from the
list, placeholder DOIs, duplicates -> reference audit -> human confirmation. Full table: README, "Exceptions".

## Checks and limits
See `docs/VALIDATION.md`.
