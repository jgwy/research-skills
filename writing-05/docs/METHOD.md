# Method, scope and limits — evidence-ledger-writer

## Problem chosen
Evidence-driven writing done by hand or by a language model often ends as a fluent text plus a loose source list: citations
point at a paper or a section, "quotes" are paraphrases, numbers drift during rewriting, associations become causes,
a single small study becomes "widely shown", and nothing tells the reader how strong each statement is. The skill
targets the **claim–source binding and strength calibration** step (论断—来源关联 + 证据强度 +
不确定性表达), and makes it **re-checkable by a script**.

## Pipeline
1. **Index** every input into blocks with stable ids (organizer paragraph ids are preserved), section, page, role hint
   (results / methods / discussion / table / reference entry) and a `CITES-OTHERS` flag for second-hand statements.
2. **Claim ledger** (model): atomic claims, each with verbatim evidence spans, `source_role`, `support` verdict,
   A–D `strength` + rationale, conditions, uncertainty; gaps, conflicts and human-confirmation items are first-class.
3. **Deterministic checks** (script): quote ⊂ cited block (normalised for whitespace, dashes, quotes, case; second
   chance without punctuation; similarity reported otherwise; the correct block is suggested when the quote exists
   elsewhere); numbers in claims and tagged sentences traced to the cited blocks (integers 0–10 mostly exempt; wrong-anchor vs
   not-in-any-source distinguished); strength-vs-wording lexicon (strong/causal verbs on C/D claims); generalising
   words on single-source claims; claims with `not_found`/`not_supported` cited as fact; untagged factual sentences;
   case constraints (length, sections, counts) as PASS/FAIL.
4. **Calibrated manuscript** (model) using grade-specific sentence patterns, every factual sentence tagged `[Cn]`.
5. **Build**: three-part deliverable, CSV evidence table, result.json with contract mapping, previews, report.

## Strength scale
See `reference/strength_rubric.md` (source roles, support verdicts, A–D grades, wording table). Grading uses the
weakest link: design, n/replicates, statistics, number of independent sources.

## Failure types the checker names
paraphrased quote · wrong anchor (quote exists in another block) · fabricated number · changed number ·
number anchored to the wrong block · causal wording for association · strong verb on interpretation ·
consensus from one source · gap stated as fact · conflict hidden · untagged factual sentence ·
reference-list entry used as content evidence · secondary citation presented as own result · constraint FAIL.

## Limits
- Support verdicts and strength grades are model judgements; the script checks their *consistency* with the wording
  and with the quoted text, not their scientific correctness. A human should review grades B/C borderline cases.
- Lexicon checks are heuristic (zh/en); unusual phrasings can slip through, common hedges can cause false alarms.
- Numbers are matched as values (units are not parsed); "3.4" in another context of the same block still matches.
- PDF tables lose row/column labels in text extraction; use `pdftotext -layout` for the page and name cells in `locator`.
- Reference metadata are never verified online; they are reported as "from material,
  unverified" and listed for human confirmation when used.
- Scanned PDFs need OCR (tesseract, if installed); otherwise affected claims are graded D and listed as gaps.
