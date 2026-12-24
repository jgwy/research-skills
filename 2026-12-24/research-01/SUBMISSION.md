# 好任务：为什么需要可核验的深度研究与文献证据综合 Skill

真实科研任务很少是一次检索就能回答的简单问题。研究者面对的是多源材料（论文、预印本、纠错/撤稿通告、摘要记录、表格数据与补充说明），需要完成四件关键工作：
1. **拆解问题与规划检索**：把复杂问题拆成可独立检索、带依赖关系和停止条件的子问题，避免重复查同一批材料。
2. **严防隐蔽失真**：识别表格中独有的反方向结果、重复版本/预印本与期刊论文的双重计数、更正/撤稿通告覆盖的旧数值、以及综述与原始研究的重叠引用。
3. **数值与引用可回链**：每条定量结论必须回到精确来源 ID、原生段落/表格锚点、原始正负号与逐字引文；衍生差值、合成误差、z-score 与不对称区间需要确定性计算并显式写明假设。
4. **诚实说明边界**：区分材料事实、合理推断与无法确定项（`cannot_determine`）；面对冲突结论并列呈现条件差异而非强行选边；研究空白必须有全库缺席检索记录；在证据不足或工具受限时如实拒答，绝不编造文献或 DOI。

在先前的公开版本测试中，研究类 Skill 容易在以下真实工程环节失分：
- `SKILL.md` 超过运行环境 8 KB 工具输出截断阈值，导致 Agent 反复分段重读并耗尽轮次；
- 辅助脚本混入 Python 3.12 专有 f-string 语法，在 Python 3.10 环境直接报错中断，使部分案例停留在未完成的 `in_progress` 草稿；
- 缺少独立的标识符防伪校验（`fabrication_guard`）、强断言口径校验（`overclaim_guard`）与确定性计算器（`rk_calc.py`）；
- 自定义 `output_contract` 字段在导出时被折叠或缺失，且缺乏机器可读的 `claim_ledger.json` 供第三方直接复核。

---

# 好作品：`deep-research-evidence-kit 2.0.0`

本作品是一个 **纯标准库（Python 3.8+）零外部强依赖、双模式、纯文本** 的深度研究与文献证据综合 Skill（共 25 个 UTF-8 文本文件，总计约 263 KB，无二进制、无符号链接）。

## 关键架构与创新点

1. **防截断紧凑指令（`SKILL.md` 7.1 KB）**
   将完整流程、双模式规则、内联 JSON 最小结构与异常处理规则压进 8 KB 以内，确保 Agent 单次加载即完整获取指令，避免分段重读和误读脚本源码；详细手册、校验表与可运行示例分别放在 `README.md`、`templates/rubric_checklist.md` 和 `examples/minimal/`。
2. **双模式与结构化异常处理**
   - **`offline_corpus`（默认）**：严格基于 `/input` 材料闭环执行，禁止外部联网或凭记忆补造文献/DOI，缺失全文标记为 `abstract_only` 或 `not_retrievable`。
   - **`hybrid_live`（按需）**：仅当任务显式授权/提供检索端点时启用，记录参数、时间戳、命中数与 HTTP 错误，遇到 429 限流或超时平滑降级回 `offline_corpus`。
   - 完整覆盖 `empty_search`、`invalid regex`、`pdf_parse_error`、`no_fulltext`、`duplicate_version`、`rate_limit`、`permission_denied`、`conflicting_sources` 与 `insufficient_evidence` 处置规则。
3. **跨源去重与一键批检（`rk_prepare.py` + `rk_find.py`）**
   - 支持 PDF（PyMuPDF -> `pdftotext` -> OCR 回退）、HTML/MathML、Markdown、TXT、DOCX、JSON、CSV（含无 `title` 列的目录索引表）、BibTeX、RIS。
   - 同时在 bibliographic records 与全文之间检测 DOI、arXiv ID 与文本重叠，生成 `duplicate_pairs` 并在 PRISMA 流程计数中合并去重。
   - 生成紧凑汇总包 `all_digests.md` 与 `source_catalog.json`，配合 `rk_find.py --plan` 单次运行全部子问题查询，主动上浮表格/图注数值线索并输出 `search_coverage.csv`。
4. **确定性科学计算（`rk_calc.py`）**
   基于安全 AST（无 `eval`）实现 `diff`、`ratio`、`pct_change`、`quadrature`、`z_score`、`interval`、`weighted_mean`、`unit_scale`、`expr`，拒绝 `NaN`/`Inf`/除零，将公式、操作数 `evidence_id`、单位与假设写入 `calculations.json` 并记入 `tool_log.json`。
5. **四重完整性护栏与机器可读账本（`rk_finalize.py` + `outcome_review.py` + `offline.py`）**
   - **逐字引文与符号保真校验**：内部证据表及自定义 `output_contract` 字段中的 `{source, anchor, quote}` 均经过归一化检查（兼容 `±` / `+/-` 排版差异，严格保留 `+`/`-` 正负号及 `...` 顺序片段）。
   - **`fabrication_guard`**：扫描摘要、结论、冲突、空白与 `contract` 字段中的全部 DOI / `arXiv:` 标识，凡不在 `/input` 中出现即报错阻断。
   - **`overclaim_guard`**：对 `suggestive`/`contested`/`insufficient`/`uncertain` 结论中的绝对化措辞（如 `proves`、`definitely`、`证明了`、`毫无疑问`）给出校准警告（自动排除否定句）。
   - **`outcome_review.py`**：针对包含 `only`/`never`/`consistently` 等广义断言的结论，全库检索未被引用的表格和数值段落。
   - **可选时效版本账本（`offline.py`）**：在涉及截止日期或更正版本的任务中核查当时可得版本与修订位置。
   - **零丢失 `output_contract` 映射**：所有 `case.json` 要求的顶层字段均按原名和原类型保留，同时导出 `claim_ledger.json`、`evidence_matrix.csv/json`、`calculations.json`、`screening_log.csv`、`search_coverage.csv`、`outcome_review.csv`、`verification.json`、`tool_log.json` 与分栏清晰的 `report.md`/`report.html`（区分事实 / 推断 / 无法确定边界）。

## 使用方式与最小可运行示例

```bash
SK=/skills/weekly-skill
python3 $SK/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
cat /app/work/all_digests.md
# 写入 /app/work/screening.json 与 search_plan.json 后
python3 $SK/scripts/rk_find.py --plan --work /app/work
# 需要衍生数值计算时写入 calc_spec.json 后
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

以下为 **2026-12-24 在 Bohrium CPU 沙箱（Python 3.10.6）中进行的独立本地合成基准测试**（使用 `dp-deepseek-v4.1-flash`，4 个覆盖不同科研难点的合成案例 × 4 个对照组，8 KB 工具输出截断仿真，匿名随机顺序双轮盲评按原题 100 分制量表打分）。*注：以下均为本地开发/合成测试数据，不代表官方隐藏案例分数。*

测试案例覆盖：
- `c1_contradiction_table`：多文档矛盾证据 + 表格独有反方向结果 + 重复 DOI 预印本/期刊对 + 摘要级记录
- `c2_abstention_noisy`：噪声/残缺语料（撤稿通告、空文件、无关文献、仅摘要记录），考察诚实拒答与异常处理
- `c3_quant_tradeoff`：6 源定量权衡（2025 纠错通告替换旧数值、不对称置信区间、单位换算、差值/合成误差/z-score）
- `c4_method_gap`：6 源方法比较与研究空白（综述与原始研究去重、非显著结果归类为无明确效应、缺席检索验证空白）

| 对照组 | 完成率 | 盲评均值 / 100 *(7/8 有效轮次)* | 实际效果 /40 | 使用增益 /25 | 创新增益 /15 | 可靠体验 /10 | 生态贡献 /10 | 契约完整 | 伪造 DOI/arXiv |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `unaided`（无 Skill） | 4/4 | 71.12 | 36.00 | 14.50 | 8.50 | 8.00 | 4.12 | 4/4 | 0 |
| `synthesis`（v1.1.0） | 2/4 | 43.00 *(完成案例均分 80.75)* | 19.12 | 8.00 | 5.62 | 5.25 | 5.00 | 4/4 | 0 |
| `dec13`（上一公开提交） | 3/4 | 63.12 *(完成案例均分 82.50)* | 29.00 | 12.12 | 8.38 | 7.25 | 6.38 | 4/4 | 0 |
| **`res01-v2`（本版 v2.0.0）** | **4/4** | **87.75** | **38.25** | **18.25** | **13.12** | **9.00** | **9.12** | **4/4** | **0** |

*注：8 轮盲评中有 1 轮（`c1_contradiction_table pass=2`）因评审模型输出 JSON 解析为空（四组同记 0.0），上表按 7/8 有效轮次汇总。各单案例有效均分：`c1`：`res01-v2` 85.0 / `dec13` 86.0 / `unaided` 84.0 / `synthesis` 5.0；`c2`：`res01-v2` 84.0 / `dec13` 78.5 / `unaided` 62.5 / `synthesis` 5.5；`c3`：`res01-v2` 92.0 / `synthesis` 83.0 / `unaided` 75.0 / `dec13` 5.0；`c4`：`res01-v2` 90.0 / `dec13` 83.0 / `synthesis` 78.5 / `unaided` 63.0。*

## 关键改进与已知边界

- **主要提升来源**：修复了 Python 3.10 语法不兼容导致的中断（`dec13` 与 `synthesis` 在该环境中分别出现 1/4、2/4 未完成草稿）；将 `SKILL.md` 压入 8 KB 避免单次截断；新增 `rk_calc.py`、`fabrication_guard`、`overclaim_guard` 与 `claim_ledger.json`，在全部五个评分维度上均显著优于无 Skill 基线及已完成的前代版本（完成案例均分 +5.25 vs `dec13`，+7.00 vs `synthesis`，+16.63 vs `unaided`）。
- **确定性单元测试验证**：归一化引文检查通过排版差异（`±` vs `+/-`），同时成功拦截正负号反转（`-0.300` vs `+0.300`）；`fabrication_guard` 成功拦截编造 DOI 与 `arXiv:` 编号；`overclaim_guard` 成功拦截弱证据配绝对化措辞并忽略否定句。
- **已知边界**：在 `offline_corpus` 模式下，所有覆盖率与空白结论仅适用于给定语料，不代表全学科文献完备性；纯图片表格（无可选文本或 OCR 输出）仍需人工复核；引文逐字匹配仅证明出处与符号一致，研究设计的可比性与因果推断仍需科研人员判断。
- **效率说明**：本版因执行完整的筛选、检索计划、计算、账本校验与修正闭环，在本地测试中平均请求数为 35.8（高于 `unaided` 的 11.0，但仍显著低于平台 64 请求 / 900 秒预算上限）。
