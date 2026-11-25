---
name: research-compliance-review
description: "Required for every 学术规范与合规检查 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Academic norms and compliance check: integrity declarations, citation norms, privacy, data availability, copyright/licences, ethics approval/consent/registration, journal requirements; each finding with located quote, named basis, severity and fix."
---

# 学术规范与合规检查 (academic integrity and compliance check)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts in `/skills/weekly-skill/scripts/`. You do the reading and the judging; the scripts index the
manuscript, pre-screen it, verify every quote and write all deliverables.

What this adds over a plain review: a stable locator for every sentence (paragraph id, page, sentence number), a
deterministic pre-screen (structure, declarations, numbers, statistics, citations, logic, figures/tables, terms,
privacy) that points you at candidates, a fixed checklist for this task with pass / issue / needs_review /
not_applicable / not_checked, typed findings (nature + severity with stated criteria), and a checker that flags any
quote that is not verbatim in the manuscript and greps the `absent_terms` of "missing X" claims.

## Hard rules for this run

- Use only the files under `/input`. No subagents, no web search, no external APIs (unless the case explicitly
  provides an endpoint). Do not write your own parser or report generator; use the bundled scripts.
- Everything you need is in this file. Do not open the scripts' source, `profile.json` or `examples/`: that
  uses up the run budget. Do not view PDF pages with other tools; `show.py` already has the text.
- Budget: 64 model requests, 900 s, 16k tokens per reply. **Time is the binding limit**: composing findings is
  the slow part, and long batches take longer. Pace: steps 1-3 in at most ~14 quick calls
  (about 4 minutes; at most one extra call per candidate before b1); then write batch `b1` at once, no later
  than ~300 s (after 420 s without b1, `show.py` refuses to run until b1 exists): a status for EVERY checklist item + your first 3-6 findings (never more than 6 in one batch), and
  run `finalize.py`; then keep going: further batches of up to 5 findings each, until about 750 s, then the
  final `finalize.py`. Recall matters as much as precision: a full real paper usually supports 15-30 genuine
  findings; use the remaining budget for further checks. Every `show.py` / `finalize.py` output
  ends with a `[pace]` line: obey it, and never filter it out of the output. A complete `/app/output/result.json` exists from step 1 on and is rewritten
  by every `finalize.py`; later batches may overwrite earlier check statuses.
- Quotes are copied character for character from `show.py` output (shortest decisive fragment; join two fragments
  of one paragraph with "..."). Never invent numbers, pages, standards, journal rules or reference metadata.
- Report only what you can show from the text. A checklist item with no problem is a valid result (`pass` with a note saying what you verified and where).

## Steps

1. `python3 /skills/weekly-skill/scripts/ingest.py` - indexes every file (PDF pages via pdftotext with OCR
   fallback, organizer paragraph JSON, text/docx), finds the manuscript, prints sources, problems (missing files,
   pages without text, images that cannot be viewed), the case's own review items and the task instruction.
   If the case lists review items / facets / claims, every one must be answered (step 5, `case_items`).
   If no text can be read, run `finalize.py` (status input_error), state what failed, and stop.
2. `python3 /skills/weekly-skill/scripts/scan.py` - the candidate digest. Candidates are pointers, not findings.
3. Read the manuscript: `show.py --toc`, then `show.py --read` and `show.py --read --from <NEXT id>` until END
   (about 5-8 calls for a full paper; sentences are numbered `[s3]`, cite them as `PID#s3`). Note problems as you
   go. Use `show.py --scan <module>` for full candidate lists, `show.py --grep "<regex>"` to check a number or a
   term everywhere, `show.py --refs` / `--cites N` for the reference list and the sentences citing entry N,
   `show.py --tables` for every table/caption paragraph in one place (use it for the recomputation pass).
4. Write findings, one batch file per heredoc (`b1.json`, `b2.json`, ...), then run `finalize.py` after each batch.
   `finalize.py --template` prints a ready-to-fill `b1` skeleton with every checklist id. Required finding fields:
   facet, check, title, pid, quote, nature, severity, reasoning, revision; the rest are optional.
   ```
   cat > /app/work/findings/b1.json <<'EOF'
   {"findings": [ ... ], "checks": { ... }}
   EOF
   python3 /skills/weekly-skill/scripts/finalize.py
   ```
   Fix every ERROR (usually a non-verbatim quote: re-copy it) and every WARN you agree with (rewrite the batch file).
   To revise a finding, write it again with the same id in a later batch (the later version replaces it).
5. Give every checklist item below a status in a `"checks"` object (any batch file; the last one wins), and, if the
   case listed its own review items, a `"case_items"` object keyed by the item id or number shown by ingest.py.
6. Final `finalize.py --render` (also writes review_report.html and, when a converter exists, review_report.pdf), then a short final reply: status, counts by severity, the three most important
   findings with locators. The deliverables are in `/app/output`: `result.json` (every output_contract key),
   `review_report.md`, `findings.csv`, `checklist.csv`, `review_checks.json`.

## Finding format

```json
{"id": "F01", "facet": "IN", "check": "IN1",
 "title": "Methods and the table caption give different measurement conditions",
 "pid": "<paragraph id>", "quote": "<verbatim sentence fragment>",
 "evidence": [{"pid": "<other paragraph id>", "quote": "<verbatim>", "role": "conflicting value"}],
 "nature": "inconsistency", "severity": "minor",
 "severity_basis": "both groups were measured the same way, so the comparison stands; fixable by correcting one place",
 "reasoning": "methods give condition X for the measurement; the table caption gives condition Y for the same values",
 "revision": "State the condition actually used in both places, e.g. change the caption to 'measured under condition X'.",
 "confidence": "high", "absent_terms": [], "searched": "", "author_acknowledged": ""}
```
- `nature`: factual_error (contradicted by the paper's own data or the supplied source) | inconsistency (two places
  disagree) | insufficient_evidence (claim stronger than its evidence) | method_flaw (design/analysis cannot answer
  the question as done) | reporting_gap (may be fine, but a required item is not reported) | norm_issue (academic
  norm / compliance) | suggestion (advisory, nothing wrong).
- `severity`: critical (invalidates or reverses a main conclusion, or a serious integrity/ethics breach) | major
  (weakens a main conclusion, its reproducibility or compliance; fixable with added analysis/data/statements or
  narrowed claims) | minor (local reporting/consistency/clarity; conclusions unchanged) | suggestion (optional).
  Severity follows the effect on the main conclusions, not how sure or how striking the error is: a wording slip,
  label error, wrong cross-reference or a typo-level number that does not change a conclusion is **minor** even
  when it is certain; if your own severity_basis says the conclusion is unaffected or hedged, it is not major.
  Expect about 1-4 major findings in a real paper; critical is rare.
- A "missing X" finding: put the regexes you searched in `absent_terms` (finalize.py greps them and warns if X is
  actually present) and quote the paragraph where X should have been (e.g. the statistical-analysis paragraph).
- `confidence: low` or anything you cannot settle from the material -> it is listed as needs_review, not as an error.
- Language: write `title`, `reasoning`, `severity_basis`, `revision` and check notes in the language of the case's
  task instruction (a Chinese instruction -> Chinese text); quotes stay verbatim in the manuscript's language.
- `revision` must be executable: what to add, which sentence to change and the replacement wording, or which claim
  to narrow. Never "clarify", "improve" or "add more detail" alone.

## False-positive control (each of these is a reviewer error)

- Not defects: field conventions, journal-format differences, deliberate design choices the authors justify,
  explicitly hypothetical statements, views attributed to other authors, limitations the authors already state
  (then at most a lower-severity point that quotes the acknowledgement in `author_acknowledged`).
- Before reporting an inconsistency, check that both places refer to the same quantity, group, time point and unit
  (`show.py --grep` the number). Before reporting "not reported", grep synonyms and the end matter.
- One finding per distinct problem: merge repeats of one problem (and the same root cause seen in two places,
  e.g. one undeclared software version behind two analyses; missing CI + missing test details) into one finding with extra `evidence`.
- No boilerplate gaps: before "CI / df / assumptions / missing data / declaration not reported", check figure and
  table captions, supplementary-file mentions and end matter. If the supplied material visibly lacks end matter
  (organizer paragraph JSON that stops after the discussion), a missing declaration is a `needs_review` check, not a
  finding. Figure images are not visible: never report what a figure lacks; judge only captions and text.
- Hunt the checkable errors first: recompute sums (enrolled - excluded = analysed), k/n
  percentages, group counts against the stated n, date spans against stated durations, estimates against their CI,
  t/F against p, the same quantity in abstract vs results vs tables vs discussion (scan `NUMBERS` and `ARITH`).
- Reference-list formatting (punctuation, missing pages, volume/issue typos) is low value: at most one aggregated
  finding with 2-3 examples, and at most two calls spent on it, unless the case asks for a reference audit.
- After b1, do a recomputation pass: for every results table and every
  test statistic, recompute with `python3 -c` (t from means/SD/n, d = diff/SD, k/n %, row/column totals vs n,
  CI midpoint vs estimate, df vs n, stated duration vs dates) and put the arithmetic in `reasoning`. Then a
  cross-section pass: every number, n, group label, time point and date that appears twice.
- `pass` needs positive evidence: the note names the paragraph that shows the item is done properly. If you
  found a related problem, or the item is done but incompletely (only some outcomes checked, a test named
  without its software or version, a definition given for one group but not the other), it is `issue` or
  `needs_review`, never `pass`. An item whose checklist row lists a finding cannot be `pass`.
- Keep each finding compact (reasoning and revision 1-3 sentences each): short findings compose fast, and the
  time saved buys more real findings.
- `pass` only after a specific check (say what and where). Several outcomes or subgroups tested without
  correction is not a pass for multiplicity.
- Typical yield on a real full paper: 15-30 findings. Real, located findings beat count; never pad.

## Task focus: 学术规范与合规检查

- Stay in this task's scope: integrity, citation norms, privacy, data access, copyright/licences, ethics, submission
  and reporting-guideline requirements. Pure statistics or number-consistency errors belong to other review tasks:
  report at most two of them, only when they bear on integrity (e.g. a figure panel reused across conditions, a
  data table repeated from an earlier publication), and give every finding the specific check id it answers.
- For each facet, write at least one concrete check note even when the item passes (what statement, where, what is
  complete or missing: committee name, approval number, date, consent type and who gave it,
  registry and id, repository/accession, licence, funder role).
- Start from `scan.py` DECLARATIONS and PRIVACY candidates, then read the methods (participants, ethics, consent),
  the end matter (funding, competing interests, contributions, data availability, acknowledgements) and every
  figure/table caption (credit lines).
- Every finding names its basis in `basis` (shown in the report as "Norm / standard"): the general norm (e.g. "ICMJE: disclose competing interests";
  "Declaration of Helsinki: informed consent"; "CONSORT item 23: registration") or the supplied guideline item.
  Name a standard only when you are sure it says this; never invent clause numbers, journal rules or reference
  metadata. If a target-journal guideline is not supplied, mark SB1 not_applicable with that note.
- Missing statements: grep first (`absent_terms`), because many papers put ethics/consent inside Methods and
  funding in the acknowledgements. A statement that exists but lacks an element its checklist item names is an incomplete
  statement (minor/major norm_issue), not a "missing" one.
- Reference-list format checks: one aggregated CN2 finding at most (2-3 examples); the higher-value items are
  ethics/consent/registration, declarations, privacy, data availability and third-party material.
- Do not treat style differences as violations. Privacy: report only real identifiers; aggregated data, ages in
  bands and anonymous IDs are fine.

## Checklist for this task (ids for `"check"` and `"checks"`)

- **IN Academic integrity** (Declarations and authorship.)
  - `IN1` Competing interests statement present and specific
  - `IN2` Funding statement present and consistent with acknowledgements/role of funder
  - `IN3` Author contributions / authorship statement
  - `IN4` Duplicate publication or data/text/image reuse signals visible in the material
- **CN Citation norms** (References real, resolvable, consistently formatted.)
  - `CN1` In-text citations and reference list correspond
  - `CN2` Reference metadata complete and format consistent
  - `CN3` Statements attributed to the right source (no misattribution / secondary citing)
- **PD Privacy and data** (Personal data and data access.)
  - `PD1` No identifiable personal information (names, initials, exact dates, IDs, locations, faces)
  - `PD2` Data availability statement and stated access restrictions
  - `PD3` Use of restricted / unpublished / third-party data is authorised
- **CP Copyright and licences** (Third-party material.)
  - `CP1` Reproduced/adapted figures, tables or images credited with permission/licence
  - `CP2` Software, code and datasets cited with version/licence
- **ET Research ethics** (Human/animal research oversight.)
  - `ET1` Ethics approval with committee name and approval number (if humans/animals)
  - `ET2` Informed consent (or a justified waiver), including guardians for minors
  - `ET3` Trial registration for clinical trials
  - `ET4` Risk/benefit and vulnerable-group statements consistent with the actual design
- **SB Submission requirements** (Target-journal and reporting guidelines.)
  - `SB1` Target journal/conference guideline items mapped to the manuscript (not_applicable if none supplied)
  - `SB2` Reporting guideline for the design followed or cited (CONSORT/STROBE/PRISMA/ARRIVE/...)

`"checks"` format: `{"IN1": {"status": "pass", "note": "what was verified", "loc": "<pid#s>"}, "IN2": {"status":
"issue"}}` with status pass | issue | needs_review | not_applicable | not_checked. An item named by a finding's
`"check"` is set to issue automatically; every other item needs an explicit status, otherwise it is reported as
not_checked and the result stays partial.

## Exceptions

- Unreadable pages / scanned PDF: ingest.py OCRs pages without a text layer (bounded); list remaining unreadable
  pages as limits and do not review what you could not read. Figures: judged from captions/text only (say so).
- Missing reference list or cited sources not supplied: citation-support items become needs_review with the reason.
- Very long manuscripts: read abstract, methods, results, discussion, conclusion and end matter first; record any
  section you did not read in a needs_review check note.
- Conflict between data and conclusion: report it with both quotes; do not decide which is right if the material
  does not say.

Method details, checklist rationale and the severity anchors: `references/review_rules.md`. Usage and the worked
example (marked EXAMPLE): `README.md`, `examples/`.
