# intro-related-work-writer

Writes, or repairs, the **Introduction and Related Work** of a paper from supplied material. Every sentence stays
checkable:
- background built from a concrete problem;
- related work grouped by route and compared on the same dimensions;
- a research gap derived from the cited works;
- contributions tied to the paper's own results.

The case controls the requested scope: one paragraph, selected sections, a full introduction, or a contribution revision. The kit applies no fixed heading or claim-count quota. Each claim carries its reference and the verbatim source sentence. Version 3.3.0 (2026-11-06).

## 中文快速上手

- 适用：写引言、整理相关工作、补引用、核对贡献、推导研究空白。
- 输入：`/input/case.json` 加论文材料，可以是 material.json、PDF（含扫描件，自动 OCR）、DOCX 或 Markdown/TXT。
- 运行：Agent 按 `SKILL.md` 依次执行 `init → refs → seeds → own → design →` 写 ledger `→ check →` 写 draft `→ build`，约 14–20 次调用。
- 输出（在 `/app/output`）：
  - 可编辑稿 `introduction_related_work.md/.docx`，以及 PDF/PNG 预览；
  - 核对表 `deliverable.md`：正文之后先列作者待确认问题与材料内部冲突，再列相关工作比较矩阵、空白推导、贡献—证据对照、逐句引用映射；
  - `author_questions.md`：作者问题（关联到引用它的句子）与材料冲突；
  - `result.json`：全文分节，每条论断附引用、文献条目、原文逐字句子和核对结果。
- 原则：
  - 只用材料内信息，不联网，不编造文献；
  - 文中引文编号保持材料原编号；
  - 材料不足、冲突和元数据缺失写入人工确认项。

## When it fires

Any `/input/case.json` task that asks for 引言, 研究背景, 相关工作, 研究现状, 研究空白, 贡献, 补引用 or 核对贡献. Also
an English introduction, related-work or literature-review section, gap statement or contribution list.

## Inputs, outputs, formats

- **Input:** `case.json` (task_instruction, output_contract, optional organiser blocks) plus the paper in any of
  these forms:
  - `material.json` (paragraph ids, reference list);
  - PDF with a text layer, or a scanned PDF (OCR, eng+chi_sim);
  - DOCX;
  - Markdown or TXT (headings and the numbered reference list are recovered);
  - notes or drafts to check, and CSV.
- **Output:** `introduction_related_work.md/.docx/.html/.pdf/_page-1.png`, `deliverable.md`, `author_questions.md`, `evidence_map.csv`
  (every sentence, with its author-query flag), `related_work_matrix.csv`, `verification_report.md` and `result.json` (every output_contract key plus case_id).
- **Citation styles:** numeric (default; keeps the material's own numbering, compresses ranges) and author-year
  (when the case asks, or `"citation_style":"author-year"` in `meta.json`).
- **Languages:** Chinese or English text, following the instruction. Source quotes stay in the source language.
- **Disciplines:** any; nothing in the kit is field-specific.

## Install and dependencies

No installation is needed: Python >= 3.8, standard library only. Optional tools are auto-detected, and each missing
one is reported, never fatal:
- `pdftotext` for PDF text;
- `pdftoppm` + `tesseract` for OCR;
- `pandoc` for DOCX;
- LibreOffice, Chromium or `xelatex` for the PDF preview;
- `pdftoppm` for the PNG preview.

Paths default to `/input`, `/app/work` and `/app/output`. Override them with `--input/--work/--out` or with
`IK_INPUT/IK_WORK/IK_OUT`.

## Exceptions (`sh tests/exceptions.sh` runs nine scenarios, one of them the unmodified example)

| situation | behaviour |
|---|---|
| empty or missing reference list | `NO REFERENCE LIST`: no references invented; statements without numbers; human-confirmation item |
| no material at all | skeleton `result.json`, `status: partial`, gap recorded |
| number cited in text but absent from the list | reference audit: "cited in the text but absent from the reference list" |
| placeholder DOI, duplicate entry, title unrelated to its citing sentence | reference audit; human confirmation when cited |
| PDF without a text layer | OCR fallback (up to 12 pages, within 150 s), noted as OCR text; without tesseract: gap recorded |
| author-year style requested | citations rendered `(Alpha et al., 2001)` |
| Chinese instruction, English source | Chinese text; quotes verbatim in English |
| unknown target journal/style | material numbering kept; human-confirmation item |
| conflicting inputs (author notes vs results) | SKILL rule: the results win; the agent logs the correction in `revisions` |
| overclaims, unknown tags, process language in the draft | checker errors; `status: partial` until fixed |
| no network | never needed; metadata marked "not verified online" |
| time short | `build` at any point yields a valid `result.json` with an honest status |

## Reuse

- The kit (`scripts/`) works on its own:
  `python3 scripts/intro_kit.py --input DIR --work W --out O init|refs|seeds|ctx|own|check|build`.
- `examples/minimal/` is a synthetic example (case, ledger, draft, output excerpt).
- `tests/selftest.sh` and `tests/exceptions.sh` are the regression tests.

## Limits

- Statements about cited works rest on how the paper describes them; the cited papers are not read.
- Checks are lexical (quotes, numbers, tags, word lists). They do not prove a paraphrase is faithful in meaning, so
  the writer remains responsible.
- Reference-metadata parsing is heuristic. The verbatim entry is always kept.

## Files

- `SKILL.md`: the agent recipe.
- `scripts/`: the kit.
- `docs/METHOD.md`: method and boundary vs other tools.
- `docs/VALIDATION.md`: what is checked, what is not, known failure modes.
- `examples/`, `tests/`.
