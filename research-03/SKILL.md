---
name: systematic-review-protocol-kit
description: "Required for every 系统性文献综述 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Systematic review on a supplied protocol and records: boolean search strings per database, two-round screening with clause ids and reasons, computed flow counts, quality appraisal tied to quotes, evidence-linked conclusions."
---

# Systematic review: search strings, criteria, two-round screening, quality appraisal, traceable synthesis (systematic-review-protocol-kit 1.0.0)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts. Do not hand-build the deliverables and do not write your own generator scripts.

What this adds over reading the sources and writing an answer: the question turned into structured search elements and an executable boolean string per named database (fields, synonyms, limits, intent, marked as not executed live when the records were supplied); criteria ids kept verbatim and applied in two rounds with a criterion + reason per exclusion; flow counts computed by the kit from the decisions; quality appraisal per included study with domain judgements anchored to quotes and an explicit effect on the synthesis; a verbatim-checked evidence table; conclusions graded by strength; conflicts and absence-checked gaps.

## Hard limits of this run

- 64 model requests, 900 s, 16,384 tokens per reply **including reasoning**. A reply that hits the cap ends the run.
  Keep every reply below ~6,000 tokens: think briefly, then write. Write one work file per reply.
- Tool output over 8 KB is cut to its first 4 KB + last 1 KB; the scripts print less than that.
- **Use only the /input materials.** Do not use web search, the network or external APIs unless the case itself
  provides an endpoint; the record responses in /input are the retrieval results. No subagents. Do not read the
  scripts' source.
- Target: 18-30 requests and under 600 s; replies that write files stay short (no long deliberation before
  writing: the scripts check the details). Finalize prints the elapsed time; follow its TIME IS SHORT hint.
  A contract-complete draft `result.json` exists from step 1 on; each later
  step improves it. Every rk_find.py call ends with a clock line: past ~400 s make at most 1-2 more look-ups;
  past ~540 s stop reading and write evidence.json + synthesis.json from what you have, then finalize (a draft
  result.json left at the time limit is not a result). Never re-open a paragraph you have already read.

SKILL_DIR = `/skills/weekly-skill` (read-only). Work in `/app/work`; deliverables go to `/app/output`.

## Steps

1. **Prepare (1 call).**
   `python3 /skills/weekly-skill/scripts/rk_prepare.py --profile sr`
   It prints case.json compactly (question, protocol, constraints, output_contract keys), a source table (SID, parse
   status, year, DOI, linked records, flags) and a record table (RID, year, DOI, linked source, flags such as
   `duplicate_of`, `possible_version_of`, `preprint`, `no_fulltext(abstract_only)`, `year_missing`), and warnings.
   Record abstracts without full text become citable sources (anchor `ABS`). If the case print was cut, run
   `cat /app/work/case_brief.md`.
2. **Read every source once.** `cat /app/work/docs/<SID>.digest.md` (complete text when short; key sentences
   otherwise). Several short digests may share one call when their chars sum below ~6,500. Read the case's
   question/protocol/constraints as binding. Never cite a paragraph you have not seen; read a whole paragraph with
   `python3 /skills/weekly-skill/scripts/rk_find.py --show S3:p2.4` and search all sources with
   `python3 /skills/weekly-skill/scripts/rk_find.py "regex|regex" --max 3` (every call is logged in tool_log.json).
   **Search plan (1 reply + 1 call):** write `/app/work/search_plan.json` = a list of 3-6
   `{"id":"Q1","topic":"...","query":"regex|synonym|variant","scope":"all" or "S1,S4","depends_on":[],"stop_rule":"..."}`,
   one per concept block of the question/protocol (population or object, intervention or exposure, comparator, outcome, design); then run all of them in **one call**: `python3 /skills/weekly-skill/scripts/rk_find.py --plan`
   (hits per source + two snippets per query, saved to `search_runs.json`; finalize adds a coverage matrix). A query
   with 0 hits: widen it and re-run `--plan`, or record the missing evidence as a gap.
3. **Screen (1 reply): write `/app/work/screening.json`** (start from `/app/work/screening.prefill.json`:
   criteria found in case.json + one row per record/source with `kit_hint`s; fill the rows, drop `kit_hint`).
   `criteria`: the protocol's inclusion/exclusion clauses with their ids verbatim (derive ids such as IC1/EC1 only
   when the protocol has none, and say so in `basis`); add `EC-DUP` for repeated records/versions and a
   `priority` note (exclusion beats inclusion; the first failing clause is recorded). Then one decision per
   record id **and** per source not linked to a record, with `stage1` (title/abstract round: from the record
   title/abstract only) and `stage2` (full-text round: include | exclude | not_retrievable | duplicate),
   `criterion` (the clause id that decided it) and `reason`; a full-text exclusion names the paragraph (`pid`).
   An include cites the inclusion ids it meets (never an exclusion id); an exclude cites the exclusion clause (or
   says which inclusion clause it fails). A study that fails any inclusion clause is excluded even when it is useful
   background; it may be mentioned in the discussion as context, never counted as included.
   A claim is `established` only when at least two cited studies are appraised low risk / high quality in `quality`.
4. **Extract evidence (1-2 replies)**, including quality evidence: rows with `field` = `quality:<domain>` (e.g.
   quality:replication, quality:randomisation, quality:measurement, quality:duration, quality:reporting,
   quality:search_and_bias for syntheses) quoting what the paper says about it.

   **Evidence rows** (`/app/work/evidence.json`, shape `/app/work/evidence.template.json`; 12-20 rows; with many
   rows split into `evidence_1.json`, `evidence_2.json`, one per reply): `{"id":"E1","source":"S3","pid":"p1.4",
   "quote":"...","field":"...","value":"...","answers":"...","direction":"...","strength":"...","note":"..."}`.
   - `quote` = 6-25 consecutive words copied exactly from that paragraph (keep numbers, units, symbols as printed;
     `...` only joins two exact fragments of the same paragraph). `pid` = the anchor before the first `|` in the
     digest line. The script checks every quote verbatim and catches quotes from the wrong source.
   - `value` = the finding as the source reports it (number + unit + condition + comparator; keep "may"/"suggests").
     `field` = a comparison field used the same way for every source (e.g. design, object, setting, condition,
     effect, mechanism, limitation). `direction` = increase | decrease | no_effect | mixed | n/a, for the same
     outcome so the kit can detect opposite findings (state the outcome as measured, e.g. "error rate", and keep one
     convention: a lower error and a better score are the same finding, not a conflict). `strength` = strong | moderate | weak (design, n, duration,
     peer review; an abstract-only record or a preprint is at most moderate).
   - Every included source gets at least one row; record limitations the authors state.
5. **Write `/app/work/synthesis.json` (1 reply).** Shape: `/app/work/synthesis.template.json`. Keep the file under
   ~12 KB: short phrases, cite E ids instead of restating quotes or values already in the evidence rows. Common keys:
   - `question` (verbatim), `summary` (3-6 sentences: the direct answer, its strength, the main conflict, the main
     boundary), `status` and `status_reason` (never empty). `complete` = every step ran and every part of the
     task is answered or recorded as a gap, even when the evidence is thin (thin evidence is stated as a limit in
     `status_reason` and `uncertainty`); `partial` = a step or part was not done (time, unreadable file, open
     verification error); `cannot_determine` = the sources cannot answer the question at all.
   - `claims` (4-7): one sentence each with `evidence` ids, `label` (fact = stated by a cited source; inference =
     your reasoning over cited rows, name them; uncertain = cannot be decided from the sources), `strength`
     (established = several consistent strong rows; suggestive = few/weak rows; contested = credible rows disagree;
     insufficient) and `scope` (object/setting/condition the claim is limited to). Wording follows strength:
     never "proves"/"clearly" for suggestive or contested evidence.
   - `conflicts`: every pair of rows with opposite findings on the same outcome, both `sides` with evidence ids,
     an `explanation` naming the differing condition, design, metric or time with both values (or "unexplained"),
     and `status`. Do not pick one side silently and do not reduce a conflict to "controversial".
   - `gaps` (2-4): each a specific missing piece of evidence, `kind`, `basis` (which sub-question/field/condition has
     no or only weak rows, which sources were checked) and `searched` = a regex the kit re-runs over every source;
     when it reports hits, read them and say in `hits_explained` why they do not close the gap. "Not found in these
     sources" is never written as "nobody has studied it".
   - `uncertainty` (bias, small n, single setting, version differences, abstract-only, year basis...), `exceptions`
     (only real ones: no_fulltext, duplicate/version, parse_failure, off_topic, empty_search, conflicting metadata,
     with the action taken), `human_review` (what a person should check first).
   - `contract` (optional): text for an output_contract key whose meaning the standard sections do not cover.
   - `pico`: population/object, intervention/exposure, comparator, outcomes, study designs, time window, language.
   - `search_strings`: one per database named in the protocol (else per record source): `{database, string,
     fields, limits, intent, executed}`; the string is a real boolean query (synonym groups joined by OR inside
     brackets, concepts joined by AND, field tags, date/language limits); `executed` says whether it was run live
     (here normally: "not executed; records supplied by the case").
   - `quality`: one entry per included study `{source, tool, domains:[{domain, judgement: low|some|high|unclear,
     evidence:[E..] or basis}], overall, effect_on_synthesis}`; name the checklist and adapt it to the design;
     "unclear" when the paper does not report the item (never "low risk" by default).

6. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/rk_finalize.py --profile sr`
   It verifies quotes, anchors, numbers, claim links, screening coverage, conflicts, absence searches and the
   sr sections, then writes `/app/output/result.json` (case_id + every output_contract key + status),
   `report.md` / `report.html` (the readable product), `evidence_matrix.csv`, `screening_log.csv`,
   `verification.json`, `tool_log.json`. It prints the defects.
7. **Fix and re-run (1-3 rounds).** For each ERROR and each WARN: correct the row or entry with a small edit (re-copy
   the quote from the paragraph, fix the source id or anchor, add the missing decision or conflict, explain absence
   hits), then run step 6 again. Stop at 0 errors or after 3 rounds; remaining items stay listed and the status
   becomes partial with the reason. Make the **last** run
   `python3 /skills/weekly-skill/scripts/rk_finalize.py --profile sr --render` (adds evidence_map.png
   and, when LibreOffice exists, report.pdf + report_page1.png; about 20 s). End with a 3-line summary (status,
   counts, main limit).

## Rules

- Facts come only from the supplied sources and records. Never invent a study, DOI, author, year, number, quote or
  tool result. Material missing, undeterminable and run failure are reported separately, never filled.
- Every substantive conclusion links to a verified evidence row (source + anchor + verbatim quote).
- Criteria are written before decisions and applied the same way to every record; every record and source gets a
  decision with a criterion id and reason. Versions of one study (preprint + journal, duplicate records) count
  once: say which version is used and compare their numbers if they differ.
- Conflicting findings are shown side by side with the condition that may explain them. A conflict is two
  sources disagreeing on the same outcome under comparable conditions; metric-direction wording is not a conflict.
- Give each number the context its source gives it (where and how it was obtained, table/figure). Name authors only as
  the `cite as` column of the prepare table gives them (from the records), never from memory; otherwise use the SID.
  A passage in which a source reports other papers' results (introduction, related work) is not that source's own
  finding: say "Sn, citing earlier work" or cite the original source when it is in the set.
- Separate what a source states (fact), what you infer (inference) and what cannot be decided (uncertain).
- Conclusions stay inside the evidence: corpus size, designs, settings and years bound every statement.
- Strength calibration: `established` needs at least two independent sources pointing the same way (one pooled
  analysis is not enough alone); a single setting, small n, a preprint or an abstract-only record makes it
  `suggestive` at most. Each number keeps its own source: never merge values from different studies into one
  series as if they came from a single study.
- A review in the set may overlap with primary studies in the set: say so in `uncertainty` instead of counting
  the same data twice.
- A side of a conflict is stated as the source states it (a non-significant result is "no clear effect", not a
  reduction or an increase). Causal or reconciling sentences that no source states are `inference`, never fact.
- What the sources cannot decide goes into `cannot_determine` (e.g. conditions outside the measured range);
  `human_review` items name the right source.
- Criteria are not relaxed during screening; a record that fails a clause is excluded with that clause id even
  when it is interesting, and is then used only as context.

## Files

- `scripts/rk_prepare.py` (case brief, records, anchors, digests, draft), `scripts/rk_find.py` (search/show across
  sources, logged), `scripts/rk_finalize.py` (verification + deliverables), `scripts/rk_lib.py` (loaders: PyMuPDF if
  present, else poppler `pdftotext`, else OCR; HTML, DOCX, Markdown, JSON; Crossref/EuropePMC/CSV/BibTeX/RIS records).
- `templates/*.template.json` (shapes of the files you write), `README.md` (usage, method, outputs, limits,
  maintenance), `examples/minimal/` (a synthetic example, labelled as an example).
