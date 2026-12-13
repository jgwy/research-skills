# literature-kg-evidence 1.4.0

Evidence-bound literature knowledge graph across two or more papers: entities and directed relations extracted by the
agent, every node and edge verified against a verbatim quote in the cited paragraph of its own paper, cross-paper
aliases merged or kept apart with recorded reasons, real graph queries executed by code, an incremental-update log,
and standard exports. Labels: [M] measured, [I] inferred.

## 中文速览

- 用途：把一批论文（组织方 JSON 段落、出版商 JATS XML、md/txt）构建成同一张知识图谱；每个节点/边都绑定 `source_id + paragraph_id + 原文短引`，由脚本逐条核对原文。
- 对齐：同一通用概念（如同名指标、方法、化学物种）跨篇合并并保留第一篇编号；各篇自己的人群、样品、结果、结论一律不合并（脚本强制）；跨篇关系只能是比较/一致/矛盾/相关，且须引用两篇原文。
- 查询：`shared`、`compare`、`path`、`from/to`、`rel=`、`conflicts`、`added S2` 等由脚本在图上执行，结果子图与证据写入 `result.json`；无结果如实标 `no_result`。
- 输出：`result.json`（图谱内联：节点、带原文证据的边、查询答案）、`kg_report.md`、`kg/graph.json|csv|graphml|ttl|cypher|mmd|dot|html` 与 PNG/SVG/PDF 预览。
- 调用：`python3 scripts/kgtool.py init` → 按 SKILL.md 写 4 个规格文件 → `python3 scripts/kgtool.py build`。

## Install and dependencies

No installation. Python 3.8+ standard library for all logic. Optional: graphviz `dot` (best previews) or matplotlib
(fallback previews); without either the graph files are still written and the report says previews are missing.
No network access is used at runtime. Installed path: `/skills/weekly-skill`; scripts also run from any directory
holding this README. Environment overrides for local use: `KG_WORK` (default `/app/work/kg`), `KG_OUT` (default
`/app/output`).

## Inputs

`/input/case.json` (case_id, task_instruction, output_contract in dict or list form) plus whatever material sits
next to it: a corpus manifest (`*manifest*.json`: source ids, DOIs, titles, authors, licence, hashes), a combined
paragraph index and/or per-paper material JSON (any nesting; paragraph id + text fields are detected), publisher
JATS XML (used for formula-tolerant quote checks), md/txt. PDF-only papers: convert with `pdftotext` into
`/app/work/material_extra/` (SKILL.md, failure handling).

## Outputs

See SKILL.md "What the build produces". `result.json` carries every output_contract key (status keys take the
contract's own enumeration), the inline graph, claims with quote + locator + check, uncertainties, alignment, queries
with answers, the incremental update and `kg_run` (checks and the human takeover point).

## Supported material, disciplines and languages

Any discipline (tested [M] on pairs of open-access papers). Case instructions in Chinese or English; labels follow the instruction language, quotes stay in the source
language. Paragraph ids of any shape (`C01-P012`, `P012` repeated in both papers, `S2-p7`).

## Files

| file | role |
|---|---|
| SKILL.md | run recipe the agent follows (spec format, rules, budget) |
| scripts/kgtool.py | CLI: init, build, query, selftest |
| scripts/kg_io.py | case/material ingestion, per-paper paragraph registry |
| scripts/kg_spec.py | spec parser, entity/relation vocabularies |
| scripts/kg_check.py | quote/number/source verification, alignment rules, canonical graph |
| scripts/kg_query.py | query engine |
| scripts/kg_export.py | JSON/CSV/GraphML/Turtle/Cypher/Mermaid/DOT/HTML exports and previews |
| docs/SCHEMA.md | entity and relation types, evidence fields, strength levels |
| docs/METHOD.md | pipeline, validation rules, alignment model, incremental update, boundaries vs other tools |
| docs/EVIDENCE.md | validation and limits |
| docs/FAILURES.md | known failure modes, with fixes |
| docs/REVISION.md | what changed in 1.4.0 |
| templates/query_templates.md | reusable query expressions by need and domain |
| examples/synthetic/ | invented two-paper example (input, spec, README with example output) |
| tests/run_selftest.sh | builds the synthetic example and asserts the result |
| tests/score_run.py | scorer: contract keys, fusion violations, queries, independent quote re-check |

## Exception handling (tested behaviour) [M unless marked]

| situation | behaviour |
|---|---|
| no corpus manifest | one source per paper id found in the material; build completes (tested on the synthetic case) |
| a paper missing / has no text | init prints `PROBLEM: S2 ... no paragraph text`; every item citing it is an ERROR; status partial |
| case.json not valid JSON | case_id recovered from the raw text, problem reported, build completes |
| output_contract as a list | every listed key filled (tested) |
| same paragraph ids in two papers | resolved inside the item's own paper; ambiguous bare ids on cross-paper lines resolved by quote, else ERROR |
| quote from the other paper | ERROR "wrong-source citation" |
| quote in another paragraph of the same paper | re-anchored, logged in the change log |
| near-verbatim quote | replaced by the exact source wording, logged |
| number not in the cited paragraph | ERROR naming the number and paragraph |
| query with no match | `no_result` with what was checked; never filled in |
| spec missing | build stops with a message; the early result.json from init stays valid (status partial) |
| PDF without text layer | [I] not parsed by init; SKILL.md tells the agent to run pdftotext/OCR into material_extra; untested |
| no network | nothing needs it [M: no network calls in scripts] |

## Limits

Extraction completeness depends on the agent's reading; a run typically cites only part of the result paragraphs, and
`UNCITED` hints list the rest. The code guarantees grounding, not completeness. Figure pixels and supplements are never
read. Results vary between runs of the same input.

## Maintenance

Version history: 1.0.0 (first version), 1.1.0 (graph
inline in result.json, alignment-conflict check, coverage step), 1.1.1 (exact-wording repair of near-verbatim quotes,
case_id recovery, docs/tests), 1.2.0/1.3.0 (docs/METHOD.md), 1.4.0 (docs/REVISION.md). Run `bash tests/run_selftest.sh` after any change.
