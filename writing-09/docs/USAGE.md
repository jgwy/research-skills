# Usage: results-discussion-evidence-lock

Version 0.4 (2026-11). Python 3.9+ standard library only;
optional PyMuPDF (`fitz`) for PDF text/vector charts, `pdftotext`, `tesseract` (OCR, eng + chi_sim), `pandoc`
(+ xelatex) or LibreOffice for DOCX/PDF. Every optional tool is probed and skipped when missing; the Markdown
deliverable and JSON outputs never depend on them. No network access is used.

## When it applies
Writing or revising a Results / Discussion / Limitations section (结果、讨论、局限) from material in
`/input/case.json`: figure captions, tables, statistics printouts, raw CSV/XLSX data, a paper PDF or `material.json`
paragraphs, optionally a draft to revise and a reference list. Chinese and English.

## Paths
| what | default | override |
|---|---|---|
| case | `/input/case.json` (materials resolved relative to it, then `/input`) | `--case` or `RD_CASE` |
| work dir | `/app/work` | `--work` or `RD_WORK` |
| output dir | `/app/output` | `--out` or `RD_OUT` |
Scripts never write into the skill folder; run them with `python3 -B`.

## Steps and files
| step | command | reads | writes |
|---|---|---|---|
| 1 init | `rd_init.py` (helpers in `rd_extract.py`, `rd_digest.py`) | case + materials | `work/digest.md` (+ `_02`...), `material.md` parts, `facts.jsonl`, `units.jsonl`, `figures.json`, `refs.json`, `tables.json`, `conflicts.json`, `recomputed_stats.md`, `figvec.json`, early `output/result.json` |
| lookup | `rd_find.py VALUE... [--text WORD]` | `facts.jsonl` | stdout |
| 2 ledger | `rd_ledger.py` | `work/findings.json` | `ledger.json`, `wording_guide.md` |
| 3 write | (agent) | `wording_guide.md`, templates | `work/sections/01_results.md`, `02_discussion.md` |
| 4 audit | `rd_check.py [--draft FILE]` | sections (assembled to `draft.md`), ledger, facts | `check_report.json`, `check_history.jsonl` |
| 5 finalise | `rd_finalize.py [--no-render]` | all of the above, `changes.json`, `extra.json` | output files below |

Outputs in `/app/output`: `results_discussion.md` (clean, editable), `.docx`, `.pdf`, `results_discussion_preview-1.png`,
`evidence_map.json` and `.md`, `change_log.md`, `verification_report.md`, `result.json`.

`result.json` holds `case_id` exactly as given, every `output_contract` key of the case (known keys such as
deliverable, preserved_facts, evidence_map, change_log are filled from the outputs; unknown keys from
`work/extra.json`, else a pointer to the files), `status` (complete / partial / in_progress), `uncertainty`,
`material_gaps` and `run_report` (elapsed time, audit counts first -> last, quotes verified, constraint checks).
`result.json` is capped at about 60 KB (`RD_RESULT_BYTES`): the evidence map and fact list are written in short form
with pointers to `evidence_map.json` / `verification_report.md`; the uncapped object is kept in `work/result_full.json`.

## Anchors
Write `[[R1]]` (finding), `[[D1]]` (discussion point), `[[L1]]` (limitation) or `[[F00012]]` (one fact) after a
sentence, several as `[[R1]] [[D2]]` or `[[R1,D2]]`. They feed the evidence map and are removed from the clean text.

## Self-check
`rd_check.py` exit text: `N errors, M warnings; numbers traced a/b`. A deliverable is ready when errors = 0 and
each remaining warning is either fixed or explained in `changes.json`. `verification_report.md` lists the
constraint checks (sections present, language, length limits found in the instruction) as PASS/FAIL.

## Failure handling
| situation | behaviour |
|---|---|
| material file unreadable / OCR missing | listed under warnings in the digest; the case continues with the rest |
| figure only as an image | agent cannot read values: finding tier FIG-ONLY, qualitative wording, human confirmation |
| statistics missing | NO-TEST tier, descriptive wording, limitation |
| reference list missing | no literature comparison; any citation becomes `E-CITE-UNKNOWN` |
| reported vs recomputed statistic differ | CONFLICT item in the digest, change log and result.json; both values reported |
| a script crashes | `rd_finalize.py` writes `result.json` with `status: partial` and the error; Markdown is still saved |
| rendering slow or missing tools | rendering runs after a complete no-render pass, in a 45 s subprocess (`RD_RENDER_TIMEOUT`) |
| agent runs long | `rd_watchdog.py` (started by rd_init) finalises existing sections at 560 s (with rendering) and 780 s (`RD_WATCHDOG_AT`); with no sections it saves a findings list or an evidence brief marked partial |
| time use | every script prints `[elapsed N s]` with the next action due (sections by 360 s, finalise by 480 s, then stop) |

## Limits
Bar values are read only from vector-drawn PDF charts (`rd_figvec.py`, approximate, needs confirmation); raster
figures give OCR text only. Number matching is by value at the draft's precision, so a coincidental match with an
unrelated number elsewhere in the material can pass (anchored findings narrow this: `W-NUM-OFFANCHOR`). The causal
and hedge lexicons are English and Chinese only. Tier assignment trusts the p values and design words given in
`findings.json`; it does not re-run tests except group means/SD/SEM/differences from raw tables.
