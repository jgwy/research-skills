# nanopub-assertion-builder (npkit 1.4.1)

Turns the key conclusions of a scientific paper into **atomic, evidence-bound, machine-readable assertions**
(nanopublication-style): each assertion = statement + subject / relation / object from a controlled vocabulary +
qualifiers + modality, bound to a verbatim source span with paragraph, sentence and character offsets, with
provenance metadata whose origin is recorded, exported as TriG / N-Quads / JSON-LD / CSV and a result.json.

## 中文快速上手
- 用途：把论文关键结论拆成"可单独判真假"的断言，每条绑定原文逐字片段（段落号 + 句号 + 字符区间），记录来源元数据（每个值注明出处，缺失即标"未报告"），导出可直接解析的纳米出版物（TriG/N-Quads/JSON-LD）与 CSV。
- 运行：`python3 scripts/npkit.py init` → `show 1..N`（PDF 表格页用 `layout P`）→ 把断言按批写入 `/app/work/assertions/batch1.json …` → `check`（逐字、数字、受控关系、对冲语、否定、因果/相关、二手引用、重复、必做段落覆盖）→ `build`。
- 输出：`result.json` 中 `result.assertions` 逐条列出断言、三元组、引文与定位、置信度及依据；`claims` 为完整记录；`uncertainties` 只放内容问题（冲突、未报告、无法判断）。
- 适用：中英文论文（指令为中文时，断言保留原文语言并附中文 `gloss`）；material.json、PDF（含 OCR 回退）、DOCX、JATS/XML、纯文本。
- 限制：模型只读文本（图片证据经图注/正文，标为间接）；URI 为临时命名空间，未签名发布；检查器是启发式的，可能误报。

## Install and dependencies
Python >= 3.8, standard library only. Optional: poppler `pdftotext`/`pdftoppm` (PDF text, table layout),
`tesseract` (scanned PDFs, eng+chi_sim), `rdflib` (build re-parses the TriG when present). No network access is
used or needed (no network calls in the code).

## Inputs / outputs
- Input dir: `case.json` (`case_id`, `task_instruction`, `output_contract`, optional `source`, optional
  `organizer_supplied_scope` with required paragraph ids) + material (material.json with any block schema, PDF,
  DOCX, XML, text). Defaults `/input`, `/app/work`, `/app/output`; override with `--input/--work/--out`.
- Outputs: `result.json` (every contract key + case_id, status answered | partial | insufficient_evidence |
  input_error with reason), `nanopub_report.md/.html`, `nanopubs.trig/.nq/.jsonld`, `assertions.csv`,
  `evidence.csv`, `qc_report.json`, `README.md`, `reproducibility/` (batches, metadata, source index).

## Configuration
- Relation vocabulary: `reference/relations.json` (36 relations, groups, definitions; add entries to extend).
- Hedge / negation / causal / association cue lists: `cue_words` in the same file (English + Chinese).
- Rules and codes: `reference/RULES.md`; field dictionary: `reference/FIELDS.md`.

## Supported material and languages
English and Chinese instructions and sources; any discipline. Formats: material.json, PDF (text layer or OCR), DOCX, JATS/NXML, Markdown/TXT, CSV tables.

## Resources for reuse
`examples/` (synthetic case + 20 sample assertions), `tests/faults.json` (18 seeded faults with expected codes),
`tests/run_selftest.py`, `tests/score_output.py` (structural scorer for any nanopub-style result.json),
`docs/EXCEPTIONS.md`, `docs/FAILURES.md`, `docs/EVIDENCE.md`,
`docs/METHOD.md`, `docs/USAGE.md`.

## Limits
Assertions are authored by the agent; the kit verifies form and evidence, not scientific truth. Figures are not
read as images. Nanopub URIs are temporary (`http://purl.org/nanopub/temp/`), not signed or published.

## Maintenance
Version in `scripts/np_util.py`. Self-test: `python3 tests/run_selftest.py`. Known failure modes
and fixes: `docs/FAILURES.md`. Recent changes: 1.3.7 provenance from the material's `source` block, predicates for the
source's own verbs, W-TRIPLE; 1.4.0 W-ABSTRACT-ONLY with `link_evidence`, W-OVERHEDGE, W-UNCOVERED; 1.4.1 Roman-numeral
table labels.
