# Method: segment-locked translation with deterministic invariant checks

## Why

A general model translating a whole paper in one pass tends to (a) summarise or stop early when the text
exceeds one response, (b) lose the link between a target sentence and its source, (c) drift on terms across
sections, and (d) silently change facts: a rounded number, a dropped citation, a lost "not", "associated"
turned into "caused". A reviewer cannot see these without re-reading both texts line by line.

This skill splits the work: scripts own structure, locating and checking; the model only writes target text
for numbered units. Every fact-bearing token of the source is extracted once and compared with the target, so
"no problem found" means "checked and passed", not "not looked at".

## Pipeline

| step | command | what happens |
|---|---|---|
| discover | `prepare` | reads `/input/case.json`; finds the source in material.json (paragraph ids), PDF (PyMuPDF / pdftotext / OCR), DOCX, HTML, TXT/MD, or long case fields; detects a supplied glossary and a supplied draft translation (post-edit mode) |
| segment | `prepare` | classifies paragraphs (heading, para, caption, table, equation, reference, meta), splits prose into sentences (abbreviation-aware: et al., Fig., e.g., initials, decimals; caption labels like "Fig 1." stay with their caption), assigns ids `PID#k` |
| policy | `prepare` | equations and (by default) reference entries are kept verbatim; tables with no words are verbatim; `--scope` marks other sections out of scope; all of this is logged |
| plan | `prepare` | batches of whole paragraphs, evened out; 3.9 KB of source per batch for short texts, up to 5.4 KB for long ones so a full paper needs about 16 batches; every view stays under 7.6 KB (agent tools may prune output above 8 KB); an id range named in the instruction becomes the scope |
| terms | `prepare`, `glossary` | acronym definitions, capitalised names and repeated n-grams become candidates, with term-bank suggestions and domain-ambiguity warnings; the model locks a glossary (`source<TAB>target<TAB>basis`) |
| translate | `next` | the model writes `@@ id` + text per unit; each batch is checked on arrival; partial outputs and result.json are rebuilt after every batch, so a timeout still leaves an honest partial delivery |
| verify | `check` | whole-document checks (below); prints errors with source and target side by side |
| audit | `audit` | lists every quantitative claim (%, ratios, fold statements, increases) next to the paper's tables, so the model recomputes them and records source conflicts as `%% note: SOURCE:` items (they go to the human-confirmation list and result.json material gaps) |
| correct | `fix` | corrected units carry a `%% reason:`; false alarms are waived with `!! id kind: why` and become human-confirmation items |
| assemble | `finalize` | writes every output, Word revisions from first draft to final, previews, and result.json with all output_contract keys |

## Checks per unit (btcore.check_pair)

| check | catches | severity |
|---|---|---|
| numbers | missing, altered or rounded values; lost minus signs; scale words (million = 百万 = 10^6, 万, 亿); sci notation; word numerals (three = 三) accepted | error |
| units | a unit of measure missing in the target (°C = ℃, h = 小时, …) | warning |
| citations | numeric `[3, 5–7]` sets compared as expanded sets; author-year names and years kept verbatim | error |
| math | comparison operators (p < 0.05), inline TeX | error |
| hedges | "may/suggest/approximately" with no counterpart (可能/提示/约 …); hedges added | error / warning |
| negation | negation lost or added (false friends such as 不同, 不断, 不过 excluded) | error / warning |
| causal strength | association rendered as causation (associated -> 导致) and the reverse | error / warning |
| significance | 显著 added where the source has no "significant" (e.g. "sharply") | warning |
| glossary | a locked term rendered differently | error |
| residue | untranslated English runs in Chinese, CJK left in English | error |
| length | target implausibly short (omission) or long (addition) for the language pair | error / warning |
| tables | row and cell counts differ | error |

Every check is deterministic and explainable; nothing calls a model. `python3 scripts/bt.py selftest` runs
unit tests of each checker and of the segmenter on known-good and known-bad pairs.

## Formats

Translation input (stdin heredoc for `next` and `fix`):
```
@@ C01-P003#1
<target text>
%% note: <doubt -> human-confirmation list>
%% reason: <why this revision>          (fix)
@@ C01-P003#2
=                                       (merged into the previous unit; alignment kept)
!! C01-P003#4 hedge_added: <why the flag is wrong>   (waiver)
```
All submissions are kept in `/app/work/bt/trans/` (`batch_NNN.txt`, `fix_NNN.txt`); the latest version of a unit
wins, earlier ones feed the change log and the tracked-changes document.

## Modes

- `translate` (default): EN->ZH or ZH->EN.
- `postedit`: a draft translation is supplied (file or field named draft/translation/译文 …) and aligns by
  paragraph: batches show SOURCE and CURRENT; write only changed units, each with a reason.
- `revise`: same-language polishing (target language = source language); same rules as post-edit.

## Budget guard

Each bash call that runs `bt.py` is counted (chained commands in one call count once). The guard is silent while
the run is inside budget. On the last batch it prints `BUDGET` (skip check/audit/fix, finalize directly) when the
calls would pass 30 or 360 s have passed; at 36 calls or 480 s it prints `FINALIZE NOW`. Once the run is
finalized past that budget, `check`/`audit`/`fix` are refused (one short line), so the run ends. At a slow 50-70 tokens/s
a batch reply takes 30-60 s, so these limits leave room for the reply in flight, finalize and the summary. The assumed runtime caps are 64 requests, 900 s and 16,384 tokens per
reply. result.json is compacted towards a 90 KB budget: above it, per-unit evidence, facts, revisions and the embedded text are compacted level by level (texts clipped, then one entry per
paragraph) and the run report says so; the full texts stay in bilingual.md, alignment.csv and translation.md.
Subprocesses have timeouts (pdftotext 40 s, OCR 45 s in total, previews 40 s) and a failing command prints a
one-line error while the outputs of the last good step stay in place.

## result.json mapping

Keys are read from the case's `output_contract` at run time. Known keys get: `deliverable` (status, summary,
file list, coverage, full translated text), `preserved_facts` (every number/unit/citation with status, locked
terms with counts), `evidence_map` (one entry per unit: id, section, source, target, check results),
`change_log` (policy decisions, revisions with reasons, human confirmations, open issues, draft vs final QA).
Unknown keys are matched by name/description; anything unmatched points to the files. `run_report` records
method, timing and material gaps.

## Limits (stated, not hidden)

- Checks are surface-level: they catch lost facts and polarity, not every mistranslation of meaning. The
  bilingual table exists so a human can review sentence by sentence.
- Only EN<->ZH are fully supported; other languages are treated as English with a note.
- Reading PDFs depends on PyMuPDF or pdftotext in the image; scanned PDFs need tesseract (noted when used).
- Previews need LibreOffice (preferred) or PyMuPDF (HTML fallback); otherwise the .docx files are delivered
  without previews and the gap is recorded in result.json.

## Read-back pass and glossary gaps (v2)

- `readback [--page N]` prints the in-scope target text in `@@ id` form, page by page under the view limit, and
  records the pages read. The model rewrites stiff or inconsistent sentences in one `fix` (`%% reason: style: ...`);
  every rewrite is checked again and logged with before/after. `finalize` asks once for the pass when it has not
  run (not under the budget guard); the change log reports pages read and style revisions, or that it was skipped.
- `prepare` adds single-occurrence domain terms (hyphenated compounds, capitalised named quantities, modifier +
  technical-noun bigrams) to the frequency-based candidates; every `glossary` reply lists the in-scope candidates
  not yet covered by a locked term (`NOT YET LOCKED`), acronyms and frequent terms first.
- `marker_residue` (error): working markers such as [SRC], [TODO], [?] in a target text.

## 1.2.0 changes
- Scope: when the instruction names the references next to a paragraph-id range, reference entries join the scope; they are translated when the instruction asks for a translation
  and does not say to keep them in the original (otherwise copied verbatim with their numbers).
- Chinese sources: `prepare` lists recurring Chinese noun strings (3-8 characters, at least twice, not starting or
  ending with a function character, longest form kept) as glossary candidates, so a zh->en glossary is no longer
  built from acronyms alone.
