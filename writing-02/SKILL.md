---
name: academic-language-polishing
description: "Required for every 学术语言润色 (academic language polishing) case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Academic language polishing (学术语言润色/英文润色/中文润色/语言修改): sentence-level minimal edits with original/revised/type/reason for every change, glossary-driven term consistency, and script gates that keep numbers, units, citations, figure/table pointers, negation and hedge strength unchanged."
---

# Academic language polishing: minimal edits, conserved meaning, every change explained

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

Use this skill whenever a case asks to polish, proofread, copy-edit or improve the language of supplied academic
text (English or Chinese; journal article, abstract, thesis, grant, reviewer response; plain text, Markdown, LaTeX,
DOCX or material.json paragraphs). Do not use it to answer content questions about a paper: polishing changes wording,
never content.

Budget: 64 model requests, 900 s. This recipe takes about 10-20 tool calls and 3-8 minutes. The scripts do the
bookkeeping (segmentation, gates, change log, glossary sweep, DOCX/PDF, result.json); your job is the editing.
`SK=/skills/weekly-skill` (if that path does not exist, use the directory that contains this SKILL.md).
Do not read, test or patch the scripts, the lexicon or the resources to understand the gates: a SOFT finding you judge to be a false alarm gets an `ACK:` line, a HARD one gets the exact token restored, a sweep that looks wrong gets a corrected block in edits_fix*.md. everything you need is in this file and
in the scripts' printed verdicts. Do not dump material.json yourself: the digest and batch files contain the text. The model is text-only: never
open the PNG/PDF previews (they are for human readers); check text files instead.

## Recipe

1. **Prepare** (1 call): `python3 $SK/scripts/prepare.py`
   It reads /input/case.json and every supplied file, takes the paragraphs named in the instruction (all body
   paragraphs if none are named), splits them into sentences with ids like `C01-P003.S02`, writes the early
   `/app/output/result.json` skeleton, and prints a digest: mode, language, genre, glossary (and conflicts), term drift,
   undefined abbreviations, style-guide excerpt and the batch files. Read the digest and the case instruction once;
   note the target genre, audience and every required extra (term table, bilingual terms, author queries).
2. **Edit, one batch per call pair**: `cat /app/work/pl/batch_01.md`, then write `/app/work/pl/edits_01.md`
   (one write call, heredoc or file write). Repeat for every batch. Each batch lists sentences with ids and lint
   hints (hints are candidates found by regex; judge each one, ignore false alarms).
   Edit block format, one block per sentence you change (omit unchanged sentences):
   ```
   @@ C01-P003.S02
   NEW: <the full revised sentence>
   TYPE: grammar, terminology
   WHY: <one short, checkable reason>
   FLAG: <optional: a query for the author>
   ```
   - Merge two sentences: `@@ C01-P003.S02+S03`. Split one: put both sentences in NEW.
   - A suspected factual or statistical error (impossible p value, sum that does not add up, wrong unit, figure number
     that does not exist, contradiction with another paragraph): do NOT fix it. Leave the value as it is and write a
     `FLAG:` line (a block may have FLAG without NEW).
   - TYPE labels: grammar, agreement, tense, article, preposition, spelling, punctuation, word_choice, collocation,
     terminology, abbreviation, register, concision, clarity, sentence_split, sentence_merge, translationese, format,
     cohesion, consistency, strength (see `resources/edit_types.md`).
   - Write WHY in the language of the case instruction (Chinese instruction -> Chinese reasons), max ~25 words.
3. **Term table** (only if the case asks for a glossary/term table or bilingual terms; 1 call): write
   `/app/work/pl/terms.csv` with header `term,preferred_form,variants_found,note` (note = English/Chinese counterpart,
   first-use definition, or decision on a glossary conflict). The script merges it with the supplied glossary.
4. **Check** (1 call): `python3 $SK/scripts/apply.py`
   It applies all edits and runs the gates on each edited sentence (see below). A SOFT finding that is a false alarm
   (e.g. 'a lot of' -> 'many', a hedge word used in a non-hedging sense) is accepted by adding a line
   `ACK: <why meaning and strength are unchanged>` to that block (HARD findings cannot be acknowledged: restore the
   exact token). If the verdict is FIX, write
   `/app/work/pl/edits_fix.md` with corrected blocks for the listed ids (same format; `edits_fix*.md` always overrides the
   numbered edits files for the same id, regardless of which file you touched last). Forbidden variants from non-conflicting glossary rows are replaced
   automatically in every sentence (logged as `terminology` edits and gated), so you need not chase each occurrence;
   terms without a supplied glossary, and conflicting glossary rows, are your job.
5. **Read-back pass** (2-3 calls; always do it): when apply.py says CLEAN it writes `/app/work/pl/readback.md`, the
   whole scoped text as it now stands, sentence by sentence (`*` = already edited). `cat` it and read it once as the
   target journal's copy-editor, sentence by sentence, against the checklist below. Write `/app/work/pl/edits_fix2.md`
   with a block for every sentence that still has a problem (NEW = the full corrected sentence, starting from the
   current text; TYPE lists the new change types (merged with the first edit's); WHY must describe the WHOLE change from the ORIGINAL sentence to this NEW one, because it replaces the earlier WHY: a reason that mentions a form not in the final sentence is a defect a reviewer will see), or the single
   line `NONE`. Run `apply.py` again (fix any gate it reports in `edits_fix3.md`). Read-back checklist:
   - a purpose or participle clause whose implied subject is not the grammatical subject ("To study X, MRI was used",
     "Using MRI, the volume was measured"): make the agent the subject ("To study X, we used MRI ..." or "We used MRI
     to ...") in journal/thesis/grant text; keep the passive only if the target style guide forbids "we";
   - quantity words with the wrong noun class ("a large amount of particles" -> "large amounts of particles" /
     "a high particle content"; "less samples" -> "fewer samples"); uncountable nouns pluralized;
   - incomplete comparisons ("absorbs more water than ethanol" -> "than it does ethanol" / "for water than for ethanol");
   - tense: own methods and results in past tense, established facts and what a figure/table shows in present;
     imperative lab-notebook sentences ("Weigh the jars ...") rewritten as past-tense passive or "we" sentences;
   - Chinese-pattern openers and fillers left in place ("In recent years, with the development of", "It can be seen
     that", "plays an important role" without content, "so as to", "carry out");
   - the same concept named two ways inside the scope (test piece / specimen / sample block used for one object):
     unify, or keep both only when they name different objects (say which in WHY);
   - a technical term that looks like a literal translation and not the field's usual term (e.g. "heat conduction coefficient" for
     thermal conductivity, "bacteria body" for bacterial cell): do not replace silently; FLAG it with the
     conventional term you would expect, and replace only when the conventional term is certain and unambiguous;
   - edits from the first pass that went too far: a synonym swap with no error behind it ("Earlier work found" ->
     "Previous studies found"), a changed claim strength, or a sentence reordered without need: restore the author's words.
   - Chinese text: residual colloquial words, "进行……的" padding, missing subjects, half-width punctuation, and
     terms that drift between paragraphs.
   - WHY lines that do not match the edit (says "add the" but added "a"): every WHY must name exactly what changed.
   Do not touch a sentence that passes the checklist: the read-back fixes residual errors, it is not a second rewrite.
6. **Case-specific extras** (only if the instruction asks for something beyond polished text + change log + term
   table, e.g. per-paragraph bilingual term lists, a polished English title, a cover note): write each as a file in
   `/app/work/pl/extra/` (.md/.csv); they are copied to /app/output and embedded in result.json.
7. **Final** (1 call): optionally write `/app/work/pl/notes.md` (5-10 lines: genre/register decisions, glossary
   choices, what was deliberately not changed and why), then `python3 $SK/scripts/apply.py --final`.
   It reverts any edit that still breaks a gate (logged as a human-confirmation item) and writes everything below.
   Run it once; do not edit result.json afterwards (re-run --final only if you changed an edits file).
   If elapsed time passes ~600 s, skip remaining batches' polishing depth and go straight to `--final`: unedited
   sentences simply stay as they were.
8. Finish with a 3-5 line summary (files, counts, open items). Do not rewrite result.json by hand unless a script failed.

## Editing rules (what a good polisher does)

Fix what is wrong, keep what the author meant.
- **Fix real errors, not style preferences**: agreement, tense consistency (methods/results past; established facts
  present), articles, prepositions, singular/plural, collocations, dangling modifiers, comma splices, run-on
  sentences, misused words (affect/effect, which/that), spelling, punctuation and number-unit spacing per the style guide.
- **Minimal edit**: change the smallest span that fixes the problem. Do not swap synonyms for variety, do not reorder
  clauses unless the sentence is ungrammatical or unclear, do not rewrite whole paragraphs. A sentence that is correct
  stays untouched.
  Minimal is not timid: change every sentence a journal copy-editor would change (unidiomatic or translated
  phrasing, awkward word order, nonstandard statistical phrasing, undefined abbreviations, inconsistent terms); the
  target is text that reads as written by a fluent peer in the target genre.
- **Never change**: numbers, units, ranges, statistics (t, p, n, CI), citation markers ([3], [93-97], Smith et al.
  2017, \cite{}), figure/table/equation pointers, math and LaTeX commands, gene/chemical/species names, sample codes,
  registration and ethics ids, quoted text.
- **Keep claim strength**: may/might/suggest/appear stay hedged; "associated with" never becomes "caused/led to";
  "did not significantly improve" keeps its negation and scope; quantifiers (all/most/some/only/每/均/部分) and
  conditions (if/when/under) stay. "significant" in a statistical sense is not interchangeable with "substantial".
  Overclaims written by the author ("conclusively demonstrated", "首次揭示", "for the first time"): keep the
  claim verb in the polished text and FLAG it with the softer wording as a suggestion for the author. Change the
  strength in the text only when the instruction explicitly asks you to calibrate claims (then TYPE `strength` +
  reason + FLAG). Hedges and estimate words (about, approximately, may, 大约, 约, 可能) are never deleted, and
  no intensifier ("decisively", "vastly", 极其) or logical connective ("conversely", "consequently", 进而 where the
  original had none) is added: each adds a claim the author did not make.
  When you remove a colloquial or repeated intensifier, keep its degree with a formal word of the same strength
  ("super important" -> "highly important", not "important"; 特别特别重要 -> 极为重要, not 重要/较为重要); dropping or
  softening the degree is a strength change and needs TYPE `strength` + FLAG like any other.
- **Keep scope words**: "sampled", "in the present cohort", "on our test set", 所测, 本组, 受试 bound a number to its
  sample; dropping them widens the claim. The glossary governs how this manuscript names things; it does not rewrite
  how a cited work named its own concepts: where a sentence reports another study, keep that study's term and say so in WHY.
- **Apply every glossary note** printed by prepare.py (e.g. "首次出现需说明" / "define at first use": give the full
  name at the first mention, such as 糖化血红蛋白（HbA1c） or glycated haemoglobin (HbA1c), only when the expansion is standard
  and unambiguous; otherwise FLAG it).
- **Standard statistical phrasing** is a legitimate fix when the meaning is identical: zh "未见统计学显著性差别" ->
  "差异无统计学意义"; en "showed no significance difference" -> "did not differ significantly". The STAT TERM gate
  will fire; add `ACK: same statistical meaning`. Never relabel a statistic (e.g. Z -> t, or a plain letter -> a Greek symbol) when its value looks
  inconsistent with that label: FLAG it instead.
- **Terminology**: one form per concept across the whole scope. A supplied glossary wins over the draft; when glossary
  rows conflict, choose the form used in the title or the majority of the text, apply it everywhere, and FLAG the
  conflict. Define each abbreviation at first use (abstract and main text separately in journal style); do not
  redefine later. Keep capitalization/hyphenation of terms consistent (blood flow vs blood-flow, HbA1c vs HBA1c).
- **Register by genre** (details in `resources/style_profiles.md`):
  journal article / abstract: impersonal or "we", past tense for own results, no colloquial intensifiers or
  promotional words; thesis: fuller explanation allowed, consistent first person per institution rules; grant: confident
  but verifiable, future tense for plans, no unverifiable "first/world-leading"; reviewer response: polite, specific,
  point-by-point, never defensive. Chinese 学术语体: 去口语（特别特别、咱们、弄清楚、蛮好）、去宣传化（首次、填补空白、
  国际领先）, 规范全角标点, 术语统一, 删冗余“进行……的”结构, keep numbers and statistics untouched.
- **Chinglish / translationese** (`resources/chinglish.md`): "Aiming at X, a method was proposed" -> start with the
  real subject; "which makes it possible to realize" -> "which enables"; "on the base of" -> "on the basis of"; uncountable nouns (research,
  information, equipment, evidence) are not pluralized; reduce stacked nominalizations ("carry out the measurement
  of" -> "measure"); vary overused connectors (moreover/furthermore) only when they are wrong, not for style.
- **Translation + polishing** cases (zh->en or en->zh asked by the instruction): NEW holds the target-language
  sentence; numbers/citations/pointers are still gated; write a FLAG for any source sentence you cannot render without
  guessing.

## The gates (scripts/plcore.py) and what the outputs contain

- HARD (edit reverted at --final): any change in the multiset of numbers+units, citation markers, figure/table/
  equation pointers, math spans, LaTeX commands; loss of a negation.
- SOFT (reverted unless TYPE has `strength`, then logged as a human-confirmation item): hedge/booster balance,
  causal vs associative wording, quantifiers, statistical terms, added negation.
- Glossary sweep: forbidden variants of non-conflicting rows are replaced everywhere and logged.
- Sweeps over the whole revised text: glossary forbidden variants left, auto-detected spelling drift (hyphen/space/
  case/US-UK), abbreviations used before definition or defined twice, residual lint hits before -> after.

`/app/output/`: `polished.md` (+ `polished.docx`, `polished.pdf`, PNG preview) = the complete polished text;
`polished_<draft name>` = a .md/.txt/.tex draft rebuilt in its own format (LaTeX commands are gated, so it stays compilable);
`revision_record.md` = per paragraph original, revised and a table id | original | revised | type | reason | gate;
`change_log.csv` (with word-level diff); `glossary.csv` (term, preferred form, occurrences before->after, variants
left, conflicts); `qa_report.json` (gate results, facts preserved n/n, drift and abbreviation checks before/after);
`editor_notes.md`; `result.json` carries the product itself, readable without opening any file: `deliverable.polished_text`
(the complete polished text by section) and `polished_paragraphs`; `change_log.sentence_revisions` (every edited
sentence: original, revised, change_type, reason, what_changed, gate) + author queries + unresolved items;
`evidence_map` (per edited sentence: source locator, verbatim source sentence, polished sentence, check result;
plus the ids kept verbatim); `preserved_facts` (each number/citation/pointer with its context in the polished text
and status), plus `status` and `human_confirmation`.

## Exceptions

- No text found / unreadable encoding: prepare.py says so; inspect `/input` with `ls -la` and `file`; if the text is
  truly missing set status `input_error` in result.json and explain. Mixed encodings are decoded utf-8 -> gb18030 -> latin-1.
- Overlong input (> ~25 batches): polish the scoped paragraphs in order, state in notes.md which were not reached, and
  finalize; partial work is still delivered with status `partial`.
- Target genre unclear: default to journal-article register and say so in notes.md.
- Mixed Chinese/English/Japanese text: edit only the language the case asks to polish; keep other-language spans
  verbatim (they are protected by the same gates).
- Script failure: fall back to writing `polished.md`, a Markdown revision table and result.json yourself with the same
  keys; record the failure in result.json.

Files: `scripts/prepare.py`, `scripts/apply.py`, `scripts/plcore.py` (gates, lint, glossary), `scripts/render.py`
(+ `cli.py`), `resources/` (lexicon.json, edit_types.md, style_profiles.md, chinglish.md, glossary_format.md),
`examples/` (synthetic example, not a test case), `tests/` (selftest, synthetic case generator, scorer). Details and limits: `README.md`;
method and checks: `docs/` (METHOD, VALIDATION, EXCEPTIONS).
