---
name: literature-translation
description: "文献翻译 (阅读03, literature translation, 论文翻译, 英译中/中译英, 双语对照, 术语表, 译文核验) of a paper in /input/case.json + material.json/PDF/DOCX. Paragraph- and sentence-locked EN<->ZH translation keyed to source ids, an enforced glossary, scripted checks of numbers, units, citations, formulas, hedges, negation and causal wording; writes full translation, aligned bilingual md/docx, glossary, QA checklist and result.json."
---

# Bilingual academic translation (segment-locked, checker-verified)

**Bound-preserving translation.** The translation checker aligns named inequalities by variable and numeric threshold before comparing the operator. Inspect bound_direction issues against the cited source and correct lost strictness or reversed direction. Reordering independent conditions preserves their meaning. Other prose qualifiers still need contextual review.

Scripts do the bookkeeping; you write the translation. `bt.py` splits the source into units with ids
(`C01-P012#3` = paragraph C01-P012, sentence 3), shows them in batches, checks every unit you write against
the source (numbers, units, citations, formulas, hedges, negation, causal strength, locked terms, omissions,
untranslated residue) and assembles every deliverable plus `result.json`. Everything it prints stays under 6 KB.

Paths: `BT=/skills/weekly-skill/scripts/bt.py` (if the skill is elsewhere, use this file's directory + `scripts/bt.py`).
Work files go to `/app/work/bt`, deliverables to `/app/output`. Python 3 stdlib only; no network.

## Recipe (5 steps, about N+6 tool calls for N batches; target <= 30 requests and <= 540 s; hard caps 64 requests, 900 s, 16384 tokens per reply)

The script sizes batches so a full paper needs about 16 batches (short texts keep 3.9 KB batches). Each reply
writes one batch or one fix block, nothing else; no long deliberation in a reply.

1. Read `/input/case.json` only (direction, scope, required forms, supplied glossary/draft); do not open
   material.json, the PDF or the work files by hand: `prepare` reads every supplied file and prints the sections,
   scope, supplied glossary (with its conflicts) and batch 1. Then:
   `python3 $BT prepare` (options: `--scope` = regex on section names or paragraph ids when only part is asked;
   an id range named in the instruction (X01-P014 至 X01-P022, plus single ids named beside it) is applied
   automatically and printed as the first NOTE; check it, and pass `--scope` only to override it; `--src/--tgt en|zh`; `--mode revise` for same-language polishing; `--translate-refs` if references must
   be translated). It prints the sections, term candidates, ambiguous words and batch 1.
2. In ONE bash call, lock the glossary and submit batch 1:
   ```
   python3 $BT glossary <<'GL'
   atomic layer deposition	原子层沉积	standard term
   ALD	keep
   GL
   python3 $BT next <<'BT_END'
   @@ C01-P001
   <full translation of that unit>
   @@ C01-P002#1
   ...
   BT_END
   ```
   Glossary lines are `source<TAB>target<TAB>basis`; `keep` keeps the source form; `a|b` allows variants;
   `source<TAB>-` removes a term. Change terms only through this command (a later `glossary` call replaces the
   same source term); never edit files under /app/work or /app/output by hand.
   Lock 10-30 NOUN terms that recur or carry meaning (method names, measured quantities, materials, acronyms).
   Never lock verbs, adjectives or words used in several senses (loading, dense, treated): a lock forces the
   same rendering everywhere and makes prose stiff. Pick the standard term of Chinese journals (原子层沉积).
3. Each `next` saves your batch, reports errors for it, and prints the next batch. Keep calling `next` with the
   next batch. Write every id shown, in order, no commentary. Quality first: read each paragraph whole and write
   it as a Chinese journal editor would (natural word order, formal register: 由此可见 not 你看; translate
   ordinary English words such as off-the-shelf); restructure freely inside a paragraph by putting the merged
   text on its first unit and `=` on the others; repair source fragments so every sentence has a predicate.
   `[equation]` units may arrive garbled from PDF extraction (k=AexpEaRT): write the readable formula
   (k = A·exp(−Ea/(RT))  (1)). Source errors (typos, implausible values, missing sections or figures) go on
   `%% note: SOURCE: ...`; other doubts on `%% note: ...` (both become human-confirmation items). Write notes as final, factual
   statements (what, where, why), never thinking aloud; `%% note: -` under an `@@ id` in `fix` withdraws that
   unit's earlier notes.
4. `python3 $BT check` -> fix all errors in ONE call:
   ```
   python3 $BT fix <<'BT_END'
   @@ X01-P044#3
   <corrected full unit>
   %% reason: negation 'did not differ' was lost
   !! X01-P031#2 hedge_added: 'can' expresses possibility here, 可能 keeps the strength
   BT_END
   ```
   `!!` waives a false alarm (it is listed for human confirmation). A flag is a question, not an order: fix real
   losses, but never make a sentence worse to silence the checker ("could be stored" = 可以储存, not 可能储存);
   waive instead. Waive only errors; warnings need no action unless they show a real problem (显著 for
   "sharply", added hedges, polarity). New batches always go through `next`, never `fix`.
   In the SAME call, run `python3 $BT audit`: it lists every quantitative claim of the paper next to its tables.
   Recompute the claims (percent changes, ratios, fold statements) and record each conflict in the next
   `fix` as `@@ <id>` + `%% note: SOURCE: <claim> vs <table values>: <arithmetic>` (no text line). Authors value
   these checks most; do not alter the translation for them.
5. `python3 $BT finalize` -> writes all files and result.json (all output_contract keys + case_id), PDF/PNG
   previews (40 s cap). Then stop and give a 3-line summary. Do not hand-edit result.json, do not rebuild
   deliverables by hand and do not read the scripts' source (tables already become native md/docx tables). Need another change
   after finalize? `fix` (or `glossary`) and `finalize` again, in ONE bash call. The model cannot view images:
   check previews with `pdftotext -l 1 /app/output/translation.pdf - | head`, never with read_image.

Budget guard (hard finish rule): if a view says `FINALIZE NOW` (about 36 script calls or 480 s), run `finalize`
as your next call and stop; untranslated units are reported as pending (status partial), never silently dropped.
If a view says `BUDGET`, skip `check`/`audit`/`fix` and run `finalize` right after the last batch. Otherwise use
one `check` and one `fix` call (a second `fix` only for errors that remain). Every `next` already refreshes all
outputs and result.json, so a valid result exists from batch 1 on. Never read state.json, the work files or the
material to get ahead, and never write several batches in one call: one `next` per batch is the fastest path.
After the budget is reached, `check`/`audit`/`fix` are refused: stop with the summary.
`status --show` reprints the current batch.

## Translation rules (the checker enforces the starred ones)

- * Translate everything shown: no summarising, no omissions, no additions. Headings, captions, table cells and
  footnotes too; reference entries are kept verbatim unless `--translate-refs`.
- * Numbers, ranges, signs, units, p/n/R² values, [n] citations, author-year citations, formulas and symbols are
  copied exactly (1.5 million = 150万 is fine; 16.7% -> 17% is not).
- * Same claim strength: may/suggest/approximately keep a hedge (可能/提示/约); no/not/without keep a negation;
  "associated with" stays 相关/关联, never 导致; "significant" -> 显著 only when the source means it.
- * Locked glossary terms are used everywhere; first use of an acronym: 原子层沉积（ALD）.
- EN->ZH: full-width Chinese punctuation, 图1/表1, keep Latin species/gene names and units in Latin,
  author names in Latin (Olsen等). ZH->EN: past tense for methods and results, articles, SI spacing (5 mm).
- Do not invent facts or fill gaps the source leaves; flag them with `%% note: SOURCE: ...`.
- Citation markers may be written [5]; the deliverables normalise extraction artefacts like [[5]] to [5].
- Full conventions: `docs/TRANSLATION_STYLE.md`. Design, checks and outputs: `docs/METHOD.md`.

## Outputs in /app/output

`translation.md/.docx/.html` (full target text), `bilingual.md/.docx/.html` (one row per sentence: id, source,
target, flags), `tracked_changes.docx` (real Word revisions: first draft -> final, or draft -> post-edit),
`alignment.tsv/.jsonl` (CAT-tool import), `glossary.tsv` (locked terms with occurrence/compliance counts),
`qa_report.md/.json` (first draft vs final error counts, facts preserved), `change_log.md` (policy, glossary
decisions, every revision with its reason, human-confirmation list), `*.pdf` + `*_p1.png` previews,
`result.json`: every `output_contract` key + `case_id`. For the reading contract (`status`, `result`, `claims`,
`uncertainties`): `status` uses the case's own enum (answered / partial / ...), `result` holds the coverage,
file list and full translated text, `claims` has one entry per translated unit (source_id = paragraph id,
location = sentence id, evidence = source sentence), `uncertainties` is the human-confirmation list.

## Resources

- `scripts/bt.py` (CLI; helpers in `btbase.py` state/batches/parsing and `btout.py` deliverables), `scripts/btcore.py` (segmentation and checks), `scripts/btio.py` (input discovery:
  material.json, PDF, DOCX, HTML, TXT, supplied glossary or draft), `scripts/btrender.py` (docx/previews),
  `scripts/caseio.py` (case loader).
- `resources/term_bank.txt`: EN->ZH suggestions by domain, incl. words whose sense depends on the field
  (stress 应力/应激, yield 屈服/产率, matrix 基体/矩阵). Suggestions only; the paper decides.
- `docs/EVIDENCE.md` (validation and limits), `docs/METHOD.md`,
  `docs/TRANSLATION_STYLE.md`, `examples/minimal/README.md` (a 4-paragraph worked example
  with synthetic demo inputs `examples/minimal/demo_batch_input.txt` and `demo_correction.txt` showing the format).
- Self-test: `python3 $BT selftest`.
