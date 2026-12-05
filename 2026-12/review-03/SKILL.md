---
name: argument-logic-review
description: "Required for every 论文逻辑与论证审查 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Logic and argument review: claim-evidence ledger, overclaim and causal-from-association checks, reasoning gaps, cross-section coherence (aims delivered, abstract vs body, methods vs results); verbatim located findings with severity basis and sentence-level rewrites."
---

# 论文逻辑与论证审查 (manuscript logic and argument review)

**Start here.** Read this whole file before any other tool call on the case, then follow the steps in order with
the bundled scripts in `/skills/weekly-skill/scripts/`. You do the reading and the judging; the scripts index the
manuscript, pre-screen it, verify every quote and write all deliverables.

What this adds over a plain review: a stable locator for every sentence (paragraph id, page, sentence number), a
deterministic pre-screen (structure, declarations, numbers, statistics, citations, logic, figures/tables, terms,
privacy) that points you at candidates, a fixed checklist for this task with pass / issue / needs_review /
not_applicable / not_checked, typed findings (nature + severity with stated criteria), and a checker that rejects any
quote that is not verbatim in the manuscript and greps every "missing X" claim before it is reported.

## Hard rules for this run

- Use only the files under `/input`. No subagents, no web search, no external APIs (unless the case explicitly
  provides an endpoint). Do not write your own parser or report generator; use the bundled scripts.
- Everything you need is in this file. Do not open the scripts' source, `profile.json` or `examples/`: in testing
  that alone used up whole runs. Do not view PDF pages with other tools; `show.py` already has the text.
- Budget: 64 model requests, 900 s, 16k tokens per reply. **Time is the binding limit**: a turn in which you
  compose findings takes 1-3 minutes, and long batches take longer. Pace: steps 1-3 in at most ~14 quick calls
  (about 4 minutes; at most one extra call per candidate before b1); then write batch `b1` at once, no later
  than ~300 s (after 420 s without b1, `show.py` refuses to run until b1 exists): a status for EVERY checklist item + your first 3-6 findings (never more than 6 in one batch), and
  run `finalize.py`; then keep going: further batches of up to 5 findings each, until about 750 s, then the
  final `finalize.py`. Recall matters as much as precision: a full real paper usually supports 15-30 genuine
  findings, and an idle remaining budget is lost score. Every `show.py` / `finalize.py` output
  ends with a `[pace]` line: obey it, and never filter it out of the output. A complete `/app/output/result.json` exists from step 1 on and is rewritten
  by every `finalize.py`; later batches may overwrite earlier check statuses.
- Quotes are copied character for character from `show.py` output (shortest decisive fragment; join two fragments
  of one paragraph with "..."). Never invent numbers, pages, standards, journal rules or reference metadata.
- The supplied manuscript is a real paper: there are no planted errors to find. Report only what you can show from
  the text. A checklist item with no problem is a valid result (`pass` with a note saying what you verified and where).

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
   Also write the `"ledger"` list (claim_evidence_ledger, see Task focus) in a batch file: entries `{"id": "L01", "pid": ..., "quote": <verbatim>, ...fields named in Task focus..., "note": ...}`; finalize.py verifies each quote.
6. Final `finalize.py --render` (also writes review_report.html and, when a converter exists, review_report.pdf), then a short final reply: status, counts by severity, the three most important
   findings with locators. The deliverables are in `/app/output`: `result.json` (every output_contract key),
   `review_report.md`, `findings.csv`, `checklist.csv`, `review_checks.json`.

## Finding format

```json
{"id": "F01", "facet": "CL", "check": "CL1",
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

## False-positive control (each of these costs points)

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
- Hunt the checkable errors first, they score best: recompute sums (enrolled - excluded = analysed), k/n
  percentages, group counts against the stated n, date spans against stated durations, estimates against their CI,
  t/F against p, the same quantity in abstract vs results vs tables vs discussion (scan `NUMBERS` and `ARITH`).
- Reference-list formatting (punctuation, missing pages, volume/issue typos) is low value: at most one aggregated
  finding with 2-3 examples, and at most two calls spent on it, unless the case asks for a reference audit.
- After b1, do a recomputation pass (it finds the errors other reviewers miss): for every results table and every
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

## Task focus: 论文逻辑与论证审查

- First build the claim ledger (5-12 entries): the core claims from abstract, introduction (what is promised),
  results and discussion/conclusion, each with `claim_type` author_claim / cited_view / hypothesis, the evidence
  locations (pids) that support it, and `support` supported / partially_supported / overstated / unsupported. Then
  report findings only where the chain breaks.
- Do not report as contradictions: a deliberate control condition, an explicitly hypothetical scenario, a cited
  author's view the paper argues against, or a limitation the authors already acknowledge (then lower the severity
  and quote the acknowledgement in `author_acknowledged`).
- The revision must be sentence-level: give the replacement wording (e.g. "was associated with" for "led to"),
  the evidence to add, or the conclusion to narrow. Severity basis: does it affect a main conclusion, is it fixable
  by rewording vs new analysis, does it affect reproducibility.
- Check across sections: aims sentences (scan logic.aims_hypotheses) against results; abstract conclusion
  sentences against discussion; methods group/measure names against results tables.

## Checklist for this task (ids for `"check"` and `"checks"`)

- **CL Claim extraction** (The core claims with their qualifiers.)
  - `CL1` Core claims listed from abstract, introduction, results, discussion and conclusion
  - `CL2` Author claims separated from cited views and hypotheticals
- **EV Evidence support** (Each claim has evidence of matching strength.)
  - `EV1` Each core claim has evidence from this study or a cited work
  - `EV2` Wording strength matches the evidence (no overclaim, hedges kept)
  - `EV3` Cited support plausibly matches (needs_review when the cited work is not supplied)
- **RC Reasoning chain** (Premises to conclusion without gaps.)
  - `RC1` No jumps or unstated assumptions between result and conclusion
  - `RC2` Alternative explanations considered
  - `RC3` Correlation not presented as causation
  - `RC4` No circular reasoning or generalisation beyond the sample/conditions
- **SC Section coherence** (Sections agree and deliver.)
  - `SC1` Aims/questions from the introduction are delivered in methods and results
  - `SC2` Abstract conclusions match the body
  - `SC3` Methods and results use the same definitions, groups and measures
  - `SC4` Figures/tables match the text that describes them
- **OT Other required categories** (Quick pass over the remaining categories.)
  - `OT1` Numbers that carry a claim are consistent (fact check)
  - `OT2` Statistics behind key claims are reported (statistical reporting)
  - `OT3` Declarations that bear on the claims (data availability, competing interests)

`"checks"` format: `{"CL1": {"status": "pass", "note": "what was verified", "loc": "<pid#s>"}, "CL2": {"status":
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
