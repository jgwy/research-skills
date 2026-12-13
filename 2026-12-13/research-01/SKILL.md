---
name: deep-research-evidence-kit
description: "Required for every 深度研究 Agent case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Deep research over supplied records + full texts: sub-questions with dependencies and search plans, logged searches, verbatim-checked evidence table, conclusions linked to source passages, conflicts side by side, gaps backed by absence searches."
---

# Deep research agent with passage-linked synthesis (deep-research-evidence-kit 1.1.0)

**Begin with the complete source set.** Run the preparation command below, inspect its source table and identify the actual output fields. A synthesized conclusion must survive a search outside the set of papers already cited. The script can locate additional numerical passages but the interpretation remains a scientific judgment.

What this adds over reading the sources and writing an answer: a decomposition tree in which each sub-question names its facets, dependencies, search order, scope and stop rule; logged search and parsing steps (tool_log.json with parameters and hit counts); a verbatim-checked evidence table (a script rejects quotes that are not in the cited paragraph or come from another source); conclusions linked one-to-one to evidence rows; conflicts detected from opposite directions on the same outcome; gaps backed by re-run absence searches; version/duplicate records counted once; status and limits stated.

Keep numeric calculations machine-readable with units and assumptions alongside them. Put the supplied source identifier and original paragraph or physical page label directly in the citation. Each recommendation should name the competing explanations, evidence overlap and what observation could change it.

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
  result.json left at the time limit is not a result). Revisit an anchor when its table context or an opposing observation changes the answer.

SKILL_DIR = `/skills/weekly-skill` (read-only). Work in `/app/work`; deliverables go to `/app/output`.

## Steps

1. **Prepare (1 call).**
   `python3 /skills/weekly-skill/scripts/rk_prepare.py --profile deep`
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
3. **Screen (1 reply): write `/app/work/screening.json`** (start from `/app/work/screening.prefill.json`:
   criteria found in case.json + one row per record/source with `kit_hint`s; fill the rows, drop `kit_hint`).
   `criteria`: copy the case's inclusion/exclusion rules with their ids verbatim; when the case gives none, derive
   IC/EC ids from its question, scope, time window, language and evidence types and say so in `basis`. Add
   `EC-DUP` (repeated record or version). Then one decision per record id **and** per source not linked to a
   record: `include | exclude | duplicate | not_retrievable | uncertain`, with `criterion` (ids) and `reason`
   (what the record or text says). An include cites the inclusion ids it meets; an exclude cites the exclusion id
   (or says which inclusion id it fails). A source that only supplies background (a definition, a metric, a
   baseline) and reports nothing on the question's object is `include` with "background only" in the reason, and
   its rows never carry an effect direction. Abstract-only records may be included as abstract-level evidence (say so).
4. **Decompose and plan (1 reply), search (2-4 calls), extract evidence (1-2 replies).**
   First write `/app/work/synthesis.json` with `question` and `subquestions` only: 3-6 sub-questions that can each
   be searched on their own, each with `facets` (object, mechanism or variable, method, time range, comparison),
   `depends_on` (sub-questions whose answers must exist first), `order`, `parallel_group` (same group = can run in
   parallel) and `search` = {"query": the regex you will run, "scope": which sources/records, "stop_rule": when to
   stop}. Avoid sub-questions that would search the same passages twice. Then run the whole plan in **one call**:
   `python3 /skills/weekly-skill/scripts/rk_find.py --plan` (runs every sub-question's `search.query` regex over its
   `scope`, prints hits per source with two snippets each, writes `search_runs.json`; finalize turns it into a
   coverage matrix). The search now brings forward table and caption hits from every matching source. Check the actual nearby cells against headers and footnotes; abstract text and a short digest can miss these observations. A query with 0 hits: widen the regex, edit synthesis.json, re-run `--plan`, or keep the
   sub-question as a gap. Read the paragraphs you will cite with `--show` (several anchors per call). Then write the
   evidence rows; `answers` = the sub-question id.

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
   - Every included source gets at least one row. Preserve the authors' limitations. Anchor design and allocation separately from outcomes. Equal group sizes alone do not establish pairing. Keep derived contrasts in claims with every operand's evidence ID.
5. **Write `/app/work/synthesis.json` (1 reply).** Shape: `/app/work/synthesis.template.json`. Keep the file under
   ~12 KB: short phrases, cite E ids instead of restating quotes or values already in the evidence rows. Common keys:
   - `question` (verbatim), `summary` (3-6 sentences: the direct answer, its strength, the main conflict, the main
     boundary), `status` and `status_reason` (never empty). `complete` = every step ran and every sub-question is
     answered or recorded as a gap, even when the evidence is thin (thin evidence is stated as a limit in
     `status_reason` and `uncertainty`); `partial` = a step or sub-question was not done (time, unreadable file,
     open verification error); `cannot_determine` = the sources cannot answer the question at all.
   - `claims` (4-7): one sentence each with `evidence` ids, `label` (fact = stated by a cited source; inference =
     your reasoning over cited rows, name them; uncertain = cannot be decided from the sources), `strength`
     (established = several consistent strong rows; suggestive = few/weak rows; contested = credible rows disagree;
     insufficient) and `scope` (object/setting/condition the claim is limited to). Wording follows strength:
     never "proves"/"clearly" for suggestive or contested evidence.
   - For each principal claim give `subquestion` and optionally `outcome_terms`: a short list of the measured outcome's literal names or abbreviations. The finalizer creates `outcome_review.csv` by scanning all parsed sources for each named quantity, or the logged sub-question query. It returns uncited table and numerical leads for broad assertions such as "only", "never" or "consistently". Read the reported anchors with rk_find.py --show. Address the missing evidence, restrict the conclusion to its real conditions, or record why the observation belongs to a different population or measurement. Keep signed differences in the orientation used in the cited source and label converted quantities separately. A cross-reference to another study is contextual evidence.
   - A quotation crossing omitted material must follow its original order. For repeated text, supply an exact paragraph anchor and enough adjoining context to identify the intended occurrence.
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
   - When the case asks for specific records, lists or decisions, put them in `contract` under the exact requested keys, in the requested types. Reuse the evidence rows' source IDs and verbatim text. Keep the source's original line label for each result, amendment and counterexample. The finalizer preserves these fields and checks their quoted passages separately from your extraction notes. Case identity, status, summary, verification and artifact metadata remain managed by the kit.
   - `subquestions`: keep them from step 4 (same ids) and add `status` (answered | partial | gap) and `answer`
     (1-2 sentences with E ids). A sub-question without rows is a gap and appears in `gaps`.

6. **Finalize (1 call):** `python3 /skills/weekly-skill/scripts/rk_finalize.py --profile deep`
   It verifies quotes, anchors, numbers, claim links, screening coverage, conflicts, absence searches and the
   deep sections, then writes `/app/output/result.json` (case_id + every output_contract key + status),
   `report.md` / `report.html` (the readable product), `evidence_matrix.csv`, `screening_log.csv`,
   `verification.json`, `tool_log.json`. It prints the defects.
7. **Fix and re-run (1-3 rounds).** Inspect `delivered_passages` and any reported source mismatch in `verification.json`. Edit the cited field in `synthesis.json` before re-running. For each ERROR and each WARN: correct the row or entry with a small edit (re-copy
   the quote from the paragraph, fix the source id or anchor, add the missing decision or conflict, explain absence
   hits), then run step 6 again. Stop at 0 errors or after 3 rounds; remaining items stay listed and the status
   becomes partial with the reason.
8. **Version-sensitive cases only.** Use this additional workflow when the request concerns availability at a cutoff, shifted evidence after a correction or multiple dated releases of the same work. For an ordinary fixed corpus with no version issue, deliver the finalized report after step 7. This checks each claim against the versions of its sources that
   were available at a cutoff date, with supporting and disputing excerpts. Write `/app/work/offline.json` in the
   shape of `/skills/weekly-skill/templates/offline.json`: `cutoff` (the case's cutoff or search date, else the
   latest source date; YYYY-MM-DD), one `sources` entry per cited source and one `claims` entry per claim of
   synthesis.json (`id`, `question` = its sub-question, `claim` = its sentence) with its `citations` (`id` = the
   source entry, `locator`, verbatim `quote`, `role` = supports | disputes | context).
   - Sources: for parsed papers use `"rk_source": "<SID>"` and its own anchors (e.g. `p2.4`); for a plain UTF-8 file
     use `"path"` relative to /app/work and line ids `L2`. `access` must be `"allowed"` only for material the case
     lets the recipient read; omitted or unknown access excludes its content.
   - `work` groups versions of one study only on explicit bibliographic grounds (same DOI, a stated version
     relation); `date` = when that cited version became available (YYYY-MM-DD; say where the date comes from in
     `date_source`); `withdrawn: true` only with documentary evidence.
   Run `python3 /skills/weekly-skill/scripts/offline.py /app/work/offline.json /app/output/evidence-ledger`
   (writes `/app/output/evidence-ledger/analysis.json`). For a citation with `revision_review` (its source was
   superseded), compare the old passage with the candidate passages of the current version, confirm the role, update
   the citation and run offline.py again once. Then carry the result into **synthesis.json** (never into
   /app/output/result.json, which only finalize writes): a claim whose ledger status is `unresolved` or whose
   citation reads `quote or locator mismatch` / `source unavailable as of cutoff` gets an `uncertainty` item and keeps
   `uncertain` or a weaker strength; superseded, withdrawn, undated or withheld versions go to `exceptions` with the
   action taken; add one `human_review` line naming `evidence-ledger/analysis.json`. When the case lets the
   recipient see only metadata, keep source-bearing files in /app/work and report only permitted findings. Past
   ~600 s skip this step and say so in `human_review`.
9. **Last run (1 call):** `python3 /skills/weekly-skill/scripts/rk_finalize.py --profile deep --render` (rewrites
   result.json and the reports from the work files, adds evidence_map.png and, when LibreOffice exists, report.pdf +
   report_page1.png; about 20 s). End with a 3-line summary (status, counts, main limit).

## Rules

- Never hand-edit files in /app/output: every deliverable there is written by the scripts (result.json and the
  reports by rk_finalize.py, evidence-ledger/ by offline.py). Change the work files and re-run the script instead.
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
- The decomposition, search plan, evidence table and conclusions must agree: every claim names its sub-question
  (`subquestion`), every sub-question its rows or its gap.

## Files

- `scripts/rk_prepare.py` (case brief, records, anchors, digests, draft), `scripts/rk_find.py` (search/show across
  sources, logged), `scripts/rk_finalize.py` (verification + deliverables), `scripts/rk_lib.py` (loaders: PyMuPDF if
  present, else poppler `pdftotext`, else OCR; HTML, DOCX, Markdown, JSON; Crossref/EuropePMC/CSV/BibTeX/RIS records).
- `templates/*.template.json` (shapes of the files you write), `README.md` (usage, method, outputs, limits,
  maintenance), `scripts/offline.py` with `scripts/sources.py` and `scripts/timeline.py` (step 8: cutoff-aware
  version selection and claim-citation ledger), `templates/offline.json` (its input shape), `examples/minimal/` (a synthetic example, labelled as an example).
