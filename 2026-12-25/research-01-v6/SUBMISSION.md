# 好任务：为什么需要可核验、可对账、可复跑的深度研究 Skill

真实科研综述与证据综合任务需要完成六件环环相扣的工作：**问题拆解（区分前置与并行依赖）**、**检索覆盖规划**、**精确证据回链**、**冲突证据并列归因**、**有界综合结论与情景约束**，以及**基于检索缺口的研究空白**。在多源语料（9 篇以上长论文、10 条含预印本重复/更正/撤稿通告的书目记录）上，我们逐项核对 `v2–v5.1` 历史产物，定位了导致研究类 Skill 长期停滞在 71–72 分的 **6 个具体结构缺陷**：

1. **PRISMA 筛选计数无法对账**：旧版 `prisma()` 同时累加书目记录行与独立来源行，出现 `stage1_include=0` 或 `11 > 10`、`7+6=13 > 11` 等算术矛盾；
2. **主论文被重复预印本错误覆写为 `duplicate`**：按来源键写入 `dec_by` 时，后出现的重复记录（如 `R2`）会覆写同源主期刊记录（`R1`）的 `include` 决定，使报告主矩阵把已纳入期刊论文 `P1` 误标为 `duplicate`；
3. **子问题拆解退化为扁平列表**：缺乏拓扑执行波次（`Wave 1 [parallel]` -> `Wave 2 [sequential]`），且报告表格隐藏了 `facets` 与 `parallel_group`；
4. **工具调用链不透明**：`result.json` 的 `tool_log` 字段仅含 37 字节的文件指针，`report.md` 缺少按时间顺序展示参数与返回摘要的可复跑调用账本；
5. **冲突呈现与情景约束不够直观**：冲突仅用嵌套列表展示，缺乏并排对照表；任务契约中的有界方案 / 约束 / 敏感性情景未在报告中清晰独立成章；
6. **长语料摘要截断漏检与结果压缩**：9–10 篇长文压进 `all_digests.md` 时每篇仅剩 ~1,300 字符，后段表格、更正与撤稿易漏检；`RESULT_CAP=40KB` 在大契约下可能过度压缩正文叙述。

---

# 好作品：`deep-research-evidence-kit 4.0.0`

纯标准库（Python 3.8+）零外部强依赖、双模式、纯文本深度研究与文献证据综合 Skill（共 25 个 UTF-8 文本文件，总计约 284 KB，无二进制、无符号链接）。本版严格回归已验证的 `v3` 六步因果工作流（`SKILL.md` **7,706 B**，低于 8 KB 截断阈值），不引入 `v4` 的倒置单文件捆绑或噪声化正则偏倚矩阵，也不增加额外规则文档读取轮次，而是在 `rk_finalize.py` 与 `rk_prepare.py` 内部**一次性根治上述全部 6 项结构缺陷**：

## 六项根治性改进

1. **来源级筛选优先级（`include > uncertain > not_retrievable > exclude > duplicate`）**
   同时维护记录级 `dec_by` 与来源级 `dec_by_src`，杜绝重复预印本覆写主论文决定（如 `P1` 正确保持 `include` 并标注 `merged_duplicates: ['R2']`），同时消除记录遗漏误报警告。
2. **算术严格对账的 PRISMA 2020 流程表**
   分离书目记录层与独立来源层计数，保证 `records_included + records_duplicate_merged + records_excluded + records_not_retrievable + records_uncertain == records_identified`（`reconciles: true`），并以清晰的 Markdown 表格替代原始 JSON 字符串输出。
3. **拓扑检索执行 DAG 与多维分面表**
   对 `subquestions` 做拓扑排序，在 `report.md` 顶部输出 **`Search Execution DAG (Prerequisite vs Parallel Waves)`**（标明并行入口波次与前置依赖波次），并在子问题表与 `result.json["search_plan"]` 中完整保留 `facets`、`parallel_group`、`scope` 与 `stop_rule`。
4. **内联可复跑工具调用账本（`report.md` + `result.json`）**
   在 `report.md` 渲染 **`Tool-Call Provenance & Reproducibility Ledger`** 表格（步骤号、工具名、关键参数、返回摘要）与完整复跑命令序列；在 `result.json["tool_log"]` 内联精简 `steps` 数组（最多 16 步）与完整文件引用 `tool_log.json`。
5. **并排冲突对照表与有界方案/约束情景**
   将 `## Conflicting evidence` 升级为并排 Markdown 表格（`id | topic | status | side A | side B | methodological explanation`）；新增 **`## Bounded Proposal & Constraint Scenarios`** 清晰呈现方案、约束与决策敏感性条件（同时保留 `Executive Summary`、`GRADE` 确定性分级、`numeric_trace` 与竞争假设敏感性表）。
6. **隐蔽证据索引 `table_index.md`（`<=5.8 KB`）与 `RESULT_CAP=65K`**
   `rk_prepare.py` 额外生成按轮询配额与数值密度排序的 `table_index.md`，优先汇总摘要截断后遗漏的 `(REV)` 更正/撤稿/替代通告、`(TBL)` 表格与 `(NUM)` 统计行；`RESULT_CAP` 从 `40 KB` 放宽至 `65 KB`；收敛 `grade_certainty` 范围降级正则，避免对常规 peer-reviewed 范围限定误降级；并禁止在 `rk_finalize.py` 成功写出产物前纯文本提前结束。

## 双模式、完整性护栏与使用方式

- **`offline_corpus`（默认）** / **`hybrid_live`（按需）**：完整覆盖 `empty_search`、`invalid regex`、`pdf_parse_error`、`no_fulltext`、`duplicate_version`、`rate_limit`、`permission_denied`、`conflicting_sources` 与 `insufficient_evidence`。
- **五重护栏**：逐字引文与正负号保真校验、`delivered_passages` 独立核验、`fabrication_guard`（阻断 `/input` 外 DOI/`arXiv:`）、`overclaim_guard`、`unit_mismatch` 单位一致性护栏（`%` vs `pp`、`Wh/kg` vs `kWh/kg`、`uV/h` vs `mV/h`、`mA/cm2` vs `A/cm2`、`mg/L` vs `g/L`、`OR`/`RR` vs `RD`）及 `outcome_review.py` 全库未引表格/数值审查。

```bash
SK=/skills/weekly-skill
python3 $SK/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
# 并行读取（互不截断）
cat /app/work/table_index.md
cat /app/work/all_digests.md
# 写入 screening.json 与含 DAG depends_on/parallel_group 的 search_plan.json 后
python3 $SK/scripts/rk_find.py --plan --work /app/work
# 衍生计算或单位换算写入 calc_spec.json 后
python3 $SK/scripts/rk_calc.py /app/work/calc_spec.json --work /app/work
# 写入 evidence.json 与 synthesis.json 后
python3 $SK/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output
```

自包含合成示例（占位数据，与正式评测案例无关）：
```bash
python3 examples/minimal/run_example.py
```
已在 Python 3.10.6 与 Python 3.12 环境通过全部编译与端到端运行测试（`0 errors`，12 项产物齐备）。

---

# 好效果：正式演进与 16 项量表配对盲评验证

## 1. 正式评测历史（账号 `4703415`，官方最终分）

| 版本 | 尝试 ID | 核心特征 | 官方最终分 |
|---|---|---|---:|
| `v2.0.0` | `180575` | Python 3.10 修复、7.1 KB `SKILL.md`、`rk_calc.py`、DOI/夸大护栏、GitHub 链接 | **71.00** |
| **`v3.0.0`** | `180686` | `role='exclusion_reason'`、计算池并入、GRADE 与敏感性表、`unit_mismatch` | **71.3333** *(当前最佳)* |
| `v4.0.0` | `181093` | 单文件 `rk_run.py` 提前综合 + 启发式 RoB（已弃用回退） | 68.6667 |
| `v3.1.1` (`v5.1`) | `181456` | `table_index.md` + 额外 `validator_rules.md` 读档 | 70.3333 |

## 2. 6 项缺陷修复验证（零 LLM 单元测试 & 9 篇长文压力验证）

- **对既有 `c7` workdir 零改动重跑 `v4.0.0 rk_finalize.py`**：**`errors 0 | warnings 0`**，主论文 `P1` 由误标 `duplicate` 修复为 **`include (merged=['R2'])`**，PRISMA 对账由 `11>10` 修复为 **`7+1+2 = 10 (reconciles=True)`**，DAG 波次、并排冲突表、情景约束与 9 步内联工具账本全部正确渲染。
- **9 篇长文隐蔽证据召回（关键表 3 反方向行/更正/撤稿/跨实验室表 2 均位于 3,500 字符后）**：`all_digests.md`（10,116 B）命中 **0/7**，**`table_index.md`（2,970 B）命中 7/7**。

## 3. 本地沙箱配对盲评对照（`dp-deepseek-v4.1-flash`，Python 3.10.6，8 KB 截断仿真）

*注：以下均为本地独立合成案例的匿名正反双轮盲评数据，不代表官方隐藏案例分数；且本轮 16 项量表评审提示词显式惩罚 `task.md` 对应的 6 类缺陷（PRISMA 算术矛盾、主论文误标、扁平子问题、缺内联工具日志、缺并排冲突与情景约束），因此分差 `+14.50` 反映了对公开量表缺陷的针对性修复幅度，而非官方隐藏分涨幅保证。*

| 案例 | 版本 | 请求数 | 耗时 | 状态 | Err/Wrn | PRISMA 对账 | `c7` 召回 | 盲评均分 /100 |
|---|---|---:|---:|---|---:|---|---|---:|
| `c1`（矛盾+表格独有+重复） | `v3.0.0` | 54 | 427.8 s | `complete` | 0/0 | False/None | — | 75.00 |
| `c1`（矛盾+表格独有+重复） | **`v4.0.0`** | **49** | **289.4 s** | `complete` | **0/0** | **True** | — | **91.00 (+16.00)** |
| `c2`（噪声残缺+诚实拒答） | `v3.0.0` | 40 | 300.9 s | `cannot_determine` | 0/0 | False/None | — | 70.50 |
| `c2`（噪声残缺+诚实拒答） | **`v4.0.0`** | 48 | **238.4 s** | `cannot_determine` | **0/0** | **True** | — | **87.50 (+17.00)** |
| `c5`（10 篇文献压力测试） | `v3.0.0` | 40 | 327.6 s | `complete` | 0/0 | False/None | — | 73.50 |
| `c5`（10 篇文献压力测试） | **`v4.0.0`** | 64 | 460.9 s | `complete` | **0/0** | **True** | — | **84.00 (+10.50)** |
| `c7`（9 篇长文隐蔽表格/更正/撤稿） | `v3.0.0` | 62 | 862.1 s | `complete` | 0/0 | False/None | 7/7 | 76.00 |
| `c7`（9 篇长文隐蔽表格/更正/撤稿） | **`v4.0.0`** | 64 | **429.0 s** | `complete` | **0/0** | **True** | **7/7** | **90.50 (+14.50)** |

- **汇总（4/4 完成、8/8 单轮全胜、0 伪造 ID、0 错误、0 警告）**：
  - `v3.0.0`：`73.75`（`eff=30.50, gain=17.00, inn=10.00, rel=8.38, eco=7.88`，平均 `49.0` reqs / `479.6 s`）
  - **`v4.0.0`**：**`88.25 (+14.50)`**（`eff=36.62, gain=20.75, inn=12.62, rel=8.88, eco=9.38`，平均 `56.2` reqs / **`354.4 s` [-26%]**）

## 已知边界

- `offline_corpus` 模式下，所有覆盖率与空白结论仅适用于输入语料，不代表全学科文献完备性。
- 纯图片表格（无可选文本或 OCR 输出）仍需人工复核。
- 本地 4 案例中 `v4.0.0` 在两个大语料案例触及 64 请求（均以 `complete`、`0 errors / 0 warnings` 正常完成，平均耗时反降 26%）；引文逐字匹配、单位一致性与 GRADE 规则不能替代科研人员的专业判断。
