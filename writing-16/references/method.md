# Method, checks and limits (research-translation-ledger)

## The idea: write once, let scripts keep the books

A rewrite for another audience fails in four ways: facts drift (numbers, baselines, conditions), claims get stronger
than the evidence, terms multiply, and nobody can review what was cut. A model is good at the writing and bad at the
bookkeeping. This skill splits the two:

1. **Ledger (init).** The material is indexed into paragraphs with stable ids (kept from `material.json`, or
   generated for PDF/text: `S p<page>-<n>`). Every sentence carrying a number or a limitation becomes a fact atom with
   priority (1 = abstract/results/discussion/tables/captions or a percentage or an explicit limitation). Abbreviations
   and their long forms are collected; numbers stated in the abstract but absent from the body are listed as possible
   inconsistencies. A result.json skeleton is written immediately.
2. **Draft (model).** The model writes the finished piece its own way (`draft.md`), following the genre card, and
   a short `notes.json` with conflicts in the material, questions for the author and material gaps. The model may
   append `[[source-id]]` to sentences without numbers that state a finding or a limitation.
3. **Link (script).** `align.py` attaches source paragraph ids to every sentence that carries significant numbers
   (the smallest set of paragraphs that contains them, ties broken by wording). Sentences without numbers keep only
   the model's own tags.
4. **Audit (script).** For every sentence:
   - each number (value + unit, Chinese 万/亿 multipliers, % vs fraction) must occur in the cited paragraphs
     (`exact`), elsewhere in the source (`miscited` WARN), in `derived_numbers` (`derived`), within 1 % of a source
     value (`rounded` WARN) or it is `NOT_IN_SOURCE` (ERROR);
   - figure/table numbers must exist in the source;
   - the best-matching source sentence (number overlap + shared terms via the term lock) is found; if it carries a
     qualifier ("up to", "may", "suggest", "approximately", "theoretical", "preliminary") and the draft sentence has
     none -> `qualifier_dropped`; causal wording absent from the source sentence -> `causal_upgrade`;
   - overclaim lexicon (证明/首次/突破/取代/彻底/革命性/prove/breakthrough/...) not backed by the cited source ->
     `possible_overclaim`.
   Whole-text checks: abbreviation first-use explained (WARN for lay audiences), term-lock `avoid` variants (ERROR),
   length window in the requested unit (ERROR beyond 5 %), at least one limitation/scope statement (ERROR),
   every `keep` id cited (ERROR), every source paragraph accounted for (WARN), placeholders (ERROR).
5. **Compile (script).** Tags are stripped into the clean deliverable (.md/.docx/.html, PDF/PNG preview). From the
   tags the script builds `evidence_map` (sentence -> ids -> verbatim quote, verified as a substring of the cited
   paragraph), `preserved_facts` (every number with treatment; priority facts not carried with their plan reason),
   `change_log` (plan actions + automatic "not used without reason" list + audit history + human checks + gaps +
   unresolved issues) and `side_by_side.md` (both directions of the paragraph comparison).

## Status values
- `completed`: draft present and zero audit ERRORs.
- `partial`: draft present with unresolved ERRORs (listed in `change_log.unresolved`) or render failures. Heuristic
  warnings never change the status; they are listed in `change_log.heuristic_flags_for_review` as prompts, not errors.
- `insufficient_evidence`: no usable draft (e.g. no readable source material).

## Checks are heuristics — what they do not catch
- A number can be correct and attached to the wrong object (e.g. a subgroup's value reported for the whole sample).
  The best-source-sentence quote in `evidence_map` makes this visible to a reviewer, not impossible.
- Qualifier and causal checks are lexical; paraphrased hedges may pass or warn spuriously.
- Spelled-out numbers ("近一半", "two-fold") are not parsed; prefer digits for facts.
- Abbreviation detection is uppercase-token based.
- Length in 汉字 counts CJK characters only (Latin terms and digits excluded); `nonspace_chars` is reported too.

## Requirements and versions
- Python 3.8+ standard library only (no pip installs). Optional tools, used when present: `pdftotext`/pypdf/PyMuPDF
  (PDF text), `soffice`/`libreoffice` (DOCX -> PDF), headless Chromium (HTML -> PDF), `pandoc` +
  xelatex, PyMuPDF (last-resort HTML -> PDF and PNG), `pdftoppm` (PNG preview), `tesseract` (OCR, manual step).
  All rendering shares one 40 s budget and runs after result.json is written, so a slow renderer never costs the
  result.
- Paths: work dir `/app/work/w17` (`--work` or `W17_WORK`), output dir `/app/output` (`--out` or `W17_OUT`).
- Version: see `VERSION.md`.

## Self-check before finishing
`python3 /skills/weekly-skill/scripts/w17.py check` must print PASS for contract fields, case_id, inline text and the
md/docx/html files. Open `side_by_side.md` and skim Part B for any "not used" row that hides a key result.
