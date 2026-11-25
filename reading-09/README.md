# paper-structured-notes

Turns one research paper into structured reading notes that follow the paper's own section order, keep the
conditions under which each finding holds, and tie every key note to a paragraph (or page block) with a verbatim
quote that a script has checked. Built for the task「文献总结与结构化笔记」; usable on any paper.

## 中文快速上手

1. 输入：`/input/case.json` + 论文材料（带段落编号的 material.json、PDF、docx、md/txt 均可，章节标注可有可无）。
2. 运行：`python3 scripts/notes_prepare.py --input /input --work /app/work --out /app/output`，按 SKILL.md 读完
   digest 和全部 chunk，写 `notes_card.json` 与 `notes_sections.json`，再运行 `scripts/notes_finalize.py`。
3. 输出（`/app/output`）：`notes.md`（按原文章节顺序的笔记）、`result.json`（论文卡片、章节笔记、知识点、逐条
   claims 及锚点/原文引文/核验结果、不确定项）、`evidence_map.csv`、`knowledge_points.csv`、`section_map.csv`、
   `paper_card_row.csv`（多篇论文可直接拼表比较）、`source_units.json`（锚点索引：每个锚点 -> 页码、章节、原文）。
4. 机器核验：锚点存在、引文逐字出现在所引段落、数字可在所引段落中找到、卡片字段与章节覆盖完整。
   人工复核：意译是否忠实、所选结论是否最重要、推断章节边界是否正确。
5. 未报告、无法判断、材料冲突一律写入 `uncertainties`，不补造。

## What you get

| need (task wording) | how | file |
|---|---|---|
| 对得上 aligned with the paper | section map from the paper's labels / PDF headings / agent outline; one note per section in paper order | `section_map.csv`, `notes.md` |
| 留得住 nothing essential lost | fixed card fields incl. `conditions` and `limitations`; every finding carries its condition | `result.json.result.paper_card` |
| 找得回 traceable | anchor + page + verbatim quote per claim, machine-checked; shipped anchor index | `evidence_map.csv`, `source_units.json` |
| 用得上 reusable | JSON + CSV, merged knowledge points with aliases, one comparison row per paper | `knowledge_points.csv`, `paper_card_row.csv` |

## Install and dependencies

No install step: copy the folder (the commands assume `/skills/weekly-skill`; any other path works). Python >= 3.8 standard
library. Optional, used when present: PyMuPDF (PDF blocks with font size), poppler `pdftotext` (fallback),
`pdftoppm` + `tesseract` (eng+chi_sim OCR for scanned PDFs), `python-docx` not required (docx read from XML).
No network access is used at run time. No configuration file; all paths are command-line flags.

## Supported inputs

- Disciplines: any (tested on clinical, engineering and data-science papers).
- Languages: English and Chinese papers; notes follow the task instruction's language; quotes stay verbatim.
- Formats: JSON with paragraph objects in any nesting (ids/sections/kinds/pages detected by key name), PDF
  (text layer, two-column, scanned via OCR), docx, Markdown/plain text. JSON + PDF together: JSON ids are
  anchors, PDF supplies page numbers and, when the JSON has no section labels, the headings.

## Limits

- Figures are not read as images (a text-only model is assumed); captions and text about figures are used.
- PDF block anchors (`p<page>.<n>`) depend on the extractor version; `source_units.json` ships the exact index.
- Number tracing is lexical: a correct unit conversion by the agent is reported as a failure, by design.
- Section maps for unlabelled material without a PDF are first guessed, then replaced by the agent's outline.
- One paper per run is the tested case; multi-paper packs run as one stream.

## Files

`SKILL.md` (agent recipe) · `scripts/` (prepare, finalize, show, lib) · `templates/notes.template.json` (note
shapes) · `templates/paper_note_template.md` (reusable note layout) · `templates/review_checklist.md` (human
review checklist) · `docs/USAGE.md` (fields, anchors, troubleshooting) · `docs/METHOD.md` (how it works, boundary
vs other tools) · `docs/EVIDENCE.md` (validation and limits) · `docs/FAILURES.md` (known failure modes
and safeguards) · `examples/minimal/` (synthetic end-to-end example).

## Maintenance

Version 1.2.4. Changes: 1.0.0 first release; 1.1.0 outline rule for unlabelled material; 1.2.0
primary anchor = quoted paragraph, anchor index shipped; 1.2.1 response-cap rule; 1.2.4 claim origin, structured
conflicts, hedge check and material gaps. Regression check after any change:
`python3 examples/minimal/make_example.py /tmp/ex` must end with `status=answered ... DONE`.
