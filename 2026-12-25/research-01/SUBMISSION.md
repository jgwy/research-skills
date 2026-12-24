# 好任务：为什么需要可核验的深度研究与文献证据综合 Skill

真实科研任务很少是一次检索就能回答的简单问题。研究者面对的是多源材料（论文、预印本、纠错/撤稿通告、摘要记录、表格数据与补充说明），需要完成四件关键工作：
1. **拆解问题与规划检索**：把复杂问题拆成可独立检索、带依赖关系和停止条件的子问题，避免重复查同一批材料。
2. **严防隐蔽失真**：识别表格中独有的反方向结果、重复版本/预印本与期刊论文的双重计数、更正/撤稿通告覆盖的旧数值、混合单位（`%` vs `pp`、`Wh/kg` vs `kWh/kg`、`uV/h` vs `mV/h`、`OR`/`RR` vs `RD`）误拼以及综述与原始研究的重叠引用。
3. **数值与引用可回链**：每条定量结论必须回到精确来源 ID、原生段落/表格锚点、原始正负号与逐字引文；衍生差值、合成误差、z-score 与不对称区间需要确定性计算并显式写明假设。
4. **诚实说明边界**：区分材料事实、合理推断与无法确定项（`cannot_determine`）；面对冲突结论并列呈现条件差异与决策翻转条件；研究空白必须有全库缺席检索记录；在证据不足或工具受限时如实拒答，绝不编造文献或 DOI。

在多轮工程测试中，研究类 Skill 常见的真实失分点包括：
- `SKILL.md` 超过运行环境 8 KB 工具输出截断阈值，导致 Agent 反复分段重读并耗尽轮次；
- 辅助脚本混入 Python 3.12 专有 f-string 语法，在 Python 3.10 环境直接报错中断，使部分案例停留在未完成的 `in_progress` 草稿；
- 对已排除/撤稿/重复文献记录排除依据时触发误报的 `screening` 警告，且已由 `rk_calc.py` 计算得到的数值仍触发 `claims` 缺数警告；
- 缺少跨源单位一致性护栏、自动化的 GRADE 确定性分级与降级理由、以及竞争性假设 / 决策敏感性对照表。

---

# 好作品：`deep-research-evidence-kit 3.0.0`

本作品是一个 **纯标准库（Python 3.8+）零外部强依赖、双模式、纯文本** 的深度研究与文献证据综合 Skill（共 25 个 UTF-8 文本文件，总计约 265 KB，无二进制、无符号链接）。

## 关键架构与创新点

1. **防截断紧凑指令（`SKILL.md` 7.8 KB）**
   将完整 6 步工作流、双模式规则、内联 JSON 最小结构、单位与来源溯源规范及异常处理规则压进 8 KB 以内，确保 Agent 单次加载即完整获取指令，避免分段重读和误读脚本源码；详细手册、自查表与可运行示例放在 `README.md`、`templates/rubric_checklist.md` 和 `examples/minimal/`。
2. **双模式与结构化异常处理**
   - **`offline_corpus`（默认）**：严格基于 `/input` 材料闭环执行，禁止外部联网或凭记忆补造文献/DOI，缺失全文标记为 `abstract_only` 或 `not_retrievable`。
   - **`hybrid_live`（按需）**：仅当任务显式授权/提供检索端点时启用，记录参数、时间戳、命中数与 HTTP 错误，遇到 429 限流或超时平滑降级回 `offline_corpus`。
   - 完整覆盖 `empty_search`、`invalid regex`、`pdf_parse_error`、`no_fulltext`、`duplicate_version`、`rate_limit`、`permission_denied`、`conflicting_sources` 与 `insufficient_evidence` 处置规则。
3. **跨源去重与一键批检（`rk_prepare.py` + `rk_find.py`）**
   - 支持 PDF（PyMuPDF -> `pdftotext` -> OCR 回退）、HTML/MathML、Markdown、TXT、DOCX、JSON、CSV（含无 `title` 列的目录索引表）、BibTeX、RIS。
   - 同时在 bibliographic records 与全文之间检测 DOI、arXiv ID 与文本重叠，生成 `duplicate_pairs` 并在 PRISMA 流程计数中合并去重。
   - 生成紧凑汇总包 `all_digests.md` 与 `source_catalog.json`，配合 `rk_find.py --plan` 单次运行全部子问题查询，主动上浮表格/图注数值线索并输出 `search_coverage.csv`。
4. **确定性科学计算与数值池打通（`rk_calc.py` + `rk_finalize.py`）**
   基于安全 AST（无 `eval`）实现 `diff`、`ratio`、`pct_change`、`quadrature`、`z_score`、`interval`、`weighted_mean`、`unit_scale`、`expr`，拒绝 `NaN`/`Inf`/除零，将公式、操作数 `evidence_id`、单位与假设写入 `calculations.json` 并自动并入结论数值核验池。
5. **五重完整性护栏、GRADE 分级与决策敏感性账本**
   - **逐字引文与符号保真校验**：内部证据表及自定义 `output_contract` 字段中的 `{source, anchor, quote}` 均经归一化检查（兼容 `±` / `+/-` 排版差异，严格保留 `+`/`-` 正负号及 `...` 顺序片段）。
   - **排除/背景溯源行（`role='exclusion_reason'`）**：对撤稿、重复或超范围文献记录逐字排除依据而不计入支持性效应强度，彻底消除误报 `screening` 警告。
   - **`unit_mismatch` 单位一致性护栏**：检测同一 `(answers, field)` 下混用 `%` vs `pp`、`Wh/kg` vs `kWh/kg`、`uV/h` vs `mV/h`、`mA/cm2` vs `A/cm2`、`mg/L` vs `g/L`、`OR`/`RR` vs `RD` 并给出警告。
   - **`fabrication_guard` + `overclaim_guard` + `outcome_review.py`**：阻断任何不在 `/input` 中的 DOI/`arXiv:` 编号；警告弱/争议/不确定结论中的绝对化措辞（忽略否定句）；针对 `only`/`never`/`consistently` 等广义断言全库扫描未引用表格和数值段落。
   - **GRADE 确定性分级与数字逐项溯源（`claim_ledger.json`）**：自动计算每条结论的 `certainty_grade`（`high | moderate | low | very_low`）、`downgrades` 降级原因与 `numeric_trace`（逐个数字映射至精确 `evidence_id` 或 `calc:<id>`）。
   - **精简报告头与竞争假设敏感性表（`report.md`）**：顶部新增 Executive Verdict & Scorecard 总表，并渲染 `Competing Hypotheses & Decision Sensitivity`（缺省时由冲突与研究空白自动派生），明确指出何种新证据会翻转当前结论。
   - **可选时效版本账本（`offline.py`）**：在涉及截止日期或更正版本的任务中核查当时可得版本与修订位置。
   - **零丢失 `output_contract` 映射**：所有 `case.json` 要求的顶层字段均按原名和原类型保留，无任何截断丢失。

## 使用方式与最小可运行示例

```bash
SK=/skills/weekly-skill
python3 $SK/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
cat /app/work/all_digests.md
# 写入 /app/work/screening.json 与 search_plan.json 后
python3 $SK/scripts/rk_find.py --plan --work /app/work
# 需要衍生数值计算或单位换算时写入 calc_spec.json 后
python3 $SK/scripts/rk_calc.py /app/work/calc_spec.json --work /app/work
# 写入 /app/work/evidence.json 与 synthesis.json 后
python3 $SK/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output
```

自包含合成示例（占位数据，与任何正式评测案例无关）：
```bash
python3 examples/minimal/run_example.py
```
已验证在 Python 3.10.6 与 Python 3.12 环境中均以 `0 errors` 跑通完整流水线，并生成全部 12 个输出产物。

---

# 好效果：本地沙箱盲评对照结果

以下为 **2026-12-24 至 12-25 在 Bohrium CPU 沙箱（Python 3.10.6）中进行的独立本地合成基准测试**（`dp-deepseek-v4.1-flash`，8 KB 工具输出截断仿真，匿名随机正反双轮盲评，按原题 100 分制量表评分）。*注：以下均为本地开发/合成测试数据，不代表官方隐藏案例分数。*

## 1. 六案例配对盲评（`res01-v2` vs `res01-v3`，12/12 有效轮次）

在 4 个基础案例上新增 2 个更难压力案例：`c5`（10 篇文献压力语料：含 2 对重复 DOI、1 篇撤稿、1 篇无关、1 篇仅摘要及高温反方向表格）与 `c6`（混合单位 meta 分析：`Wh/kg` vs `kWh/kg`、`%` 相对变化 vs `pp` 绝对变化、`OR` vs `RD`、`uV/h` vs `mV/h` 及 2025 纠错通告）。

| 版本 | 完成率 | 盲评均值 /100 | 实际效果 /40 | 使用增益 /25 | 创新增益 /15 | 可靠体验 /10 | 生态贡献 /10 | 平均耗时 | 平均错误 | 平均警告 | 伪造 ID |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `res01-v2`（上一版 v2.0.0） | 6/6 | 85.08 | 37.12 | 20.21 | 11.38 | 7.79 | 8.58 | 409.3 s | 0.00 | 1.83 | 0 |
| **`res01-v3`（本版 v3.0.0）** | **6/6** | **90.88 (+5.80)** | **38.62** | **21.38** | **12.67** | **9.00** | **9.21** | **391.5 s** | **0.00** | **0.00** | **0** |

*逐案例正反双轮均分（6/6 全胜，11/12 单轮胜出）：*
- `c1`（矛盾+表格独有+重复 DOI）：`83.50 -> 93.00` (**+9.50**)
- `c2`（噪声残缺+诚实拒答）：`87.00 -> 91.50` (**+4.50**)
- `c3`（定量权衡+纠错通告+计算）：`84.00 -> 89.75` (**+5.75**)
- `c4`（方法比较+综述去重+研究空白）：`84.00 -> 91.50` (**+7.50**)
- `c5`（10 篇文献压力测试）：`84.50 -> 91.00` (**+6.50**)
- `c6`（混合单位 meta 分析）：`87.50 -> 88.50` (**+1.00**)

## 2. 前期四案例基线对照参考（7/8 有效轮次）

| 对照组 | 完成率 | 盲评均值 /100 | 契约完整 | 伪造 ID |
|---|---:|---:|---:|---:|
| `unaided`（无 Skill） | 4/4 | 71.12 | 4/4 | 0 |
| `synthesis`（v1.1.0，含 Python 3.10 语法兼容缺陷） | 2/4 | 43.00 *(完成均分 80.75)* | 4/4 | 0 |
| `dec13`（含 Python 3.10 语法兼容缺陷） | 3/4 | 63.12 *(完成均分 82.50)* | 4/4 | 0 |
| `res01-v2`（v2.0.0） | 4/4 | 87.75 | 4/4 | 0 |

## 关键改进与已知边界

- **主要提升来源**：修复了 `v2` 实测中出现的所有警告来源（排除溯源行消除 `screening` 误报、计算输出并入结论数值池消除 `claims` 误报、`unit_mismatch` 护栏防混单位），将 6 案例平均警告从 `1.83` 降至 **`0.00`**；新增的 GRADE 确定性分级、`numeric_trace` 与竞争假设敏感性表同步提升了 `actual_effect`、`innovation` 与 `reliability` 全部维度（均值 **+5.80**，平均耗时缩短 **17.8 s**）。
- **确定性单元测试验证**：归一化引文检查通过排版差异（`±` vs `+/-`）并拦截正负号反转；`fabrication_guard` 拦截虚构 DOI/`arXiv:`；`overclaim_guard` 拦截弱证据配绝对化措辞并忽略否定句；`unit_mismatch` 拦截 `%`/`pp` 与 `Wh/kg`/`kWh/kg` 混用；`grade_certainty` 准确执行降级逻辑。
- **已知边界**：在 `offline_corpus` 模式下，所有覆盖率与空白结论仅适用于给定语料，不代表全学科文献完备性；纯图片表格（无可选文本或 OCR 输出）仍需人工复核；引文逐字匹配与 GRADE 启发式规则不能替代科研人员对研究设计可比性与因果机制的专业判断。本地 6 案例测试中 `res01-v3` 平均请求数为 45.5（高于 `v2` 的 36.2，但仍处于平台 64 请求 / 900 秒预算内）。
