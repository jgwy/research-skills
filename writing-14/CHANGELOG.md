# Changelog

## 3.1.2 (2026-11-05)
- No money amounts when the brief gives no budget (error F4).

## 3.1.1 (2026-11-05)
- Month ranges ignore spans followed by a week, day, year, hour, count or percent unit (period check and Gantt parser).

## 3.1.0 (2026-11-05)
- Guide and work-order files are read like case.json; brief feasibility, source statistics and table/risk/confirmation
  checks added.
- The Gantt chart is drawn even when months overrun the period (that overrun stays an error).
- On the first clean check finish.py writes review_sheet.md: the claims that carry numbers, comparisons or
  universal words, each next to the window of the paragraph it cites, for one reading pass.
- SKILL.md: plan inside the brief; ask for what the brief does not give; never edit the rendered outputs by hand.
- Code: the plan-as-data modules of 1.x are gone; finish.py uses render.py (Gantt, previews, contract mapping) and
  verify.py (quote check and wording patterns).

## 3.0.2 (2026-11-04)
- Workflow names (script and report file names) in a draft are an error. Dates not found in the material are warned.

## 3.0.1 (2026-11-04)
- When the draft has no evidence-map section, finish.py appends one (claim, source unit, location, verified numbers).

## 3.0.0 (2026-11-04): draft-first mode
- The model drafts the whole proposal freely in Markdown (`draft.md`), citing source unit ids; there is no
  plan-as-data. `finish.py` checks citations, source numbers in the cited unit, quotes, planned-vs-done wording,
  sections, length, period and budget, then renders md/docx/Gantt/evidence map/result.json and a background PDF preview.
- No errors on table rows holding the writer's own numbers or on quoted Chinese terms; negation-aware attribution check.

## 1.x (2026-11-03/04): plan-as-data mode
- Superseded: the model filled JSON plan parts and scripts rendered the proposal. Input discovery, citable units,
  constraint extraction, the audit page, the docx writer and the preview worker were carried over.
