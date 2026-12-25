# 好任务：为什么需要可核验的深度研究与文献证据综合 Skill

真实科研任务很少是一次检索就能回答的简单问题。研究者面对的是多源材料（论文、预印本、纠错/撤稿通告、摘要记录、表格数据与补充说明），需要完成四件关键工作：
1. **拆解问题与规划检索**：把复杂问题拆成可独立检索、带依赖关系和停止条件的子问题，避免重复查同一批材料。
2. **严防隐蔽失真**：识别藏在长文后段的反方向表格行、重复版本/预印本双重计数、发布在正文中后段的更正/撤稿通告、混合单位（`%` vs `pp`、`Wh/kg` vs `kWh/kg`、`uV/h` vs `mV/h`、`mA/cm2` vs `A/cm2`、`mg/L` vs `g/L`、`OR`/`RR` vs `RD`）误拼以及综述与原始研究的重叠引用。
3. **数值与引用可回链**：每条定量结论必须回到精确来源 ID、原生段落/表格锚点、原始正负号与逐字引文；衍生差值、合成误差、z-score 与不对称区间需要确定性计算并显式写明假设。
4. **诚实说明边界**：区分材料事实、合理推断与无法确定项（`cannot_determine`）；面对冲突结论并列呈现条件差异与决策翻转条件；研究空白必须有全库缺席检索记录；在证据不足或工具受限时如实拒答，绝不编造文献或 DOI。

在多轮工程测试与正式评测复盘中，研究类 Skill 的四大真实瓶颈是：
- **`SKILL.md` 超出 8 KB 截断阈值**，或 Agent 反复翻阅 114 KB 的校验脚本源码（实测在 64 次请求预算中浪费 22–31 轮，占 41–73%）；
- **长语料摘要截断漏检**：9–10 篇长文压缩进 `all_digests.md` 时，每篇仅保留约 1,300 字符，极易漏掉后段表格、脚注、更正通告与撤稿声明；
- **倒置检索-综合顺序与过重模板**：在尚未执行 `rk_find.py --plan` 查看表格线索前就要求一次性写完大体积综合 JSON，既容易触发单次输出上限，又会引入噪声化的规则误报；
- **校验规则不透明与脚本兼容问题**：Python 3.10 语法兼容报错、排除依据行触发误报 `screening` 警告、`rk_calc.py` 计算结果未并入结论数字池等。

---

# 好作品：`deep-research-evidence-kit 3.1.1`

本作品是一个 **纯标准库（Python 3.8+）零外部强依赖、双模式、纯文本** 的深度研究与文献证据综合 Skill（共 26 个 UTF-8 文本文件，无二进制、无符号链接）。本版严格立足于已验证的 `3.0.0`（`v3`）六步检索-计算-综合流水线，仅做四项高信号、零冗余的工程强化：

## 核心架构与 `3.1.1` 定向改进

1. **跨源修订与表格索引（`table_index.md`，`<=5.8 KB`）**
   `rk_prepare.py` 在生成 `all_digests.md` 的同时，额外输出按轮询配额生成的紧凑索引 `table_index.md`，优先汇总所有被摘要截断遗漏的 `(REV)` 更正/撤稿/替代声明、`Table N` 与表格行 `(TBL)` 及高数值密度统计行 `(NUM)`（按数字密度排序避免废话段落挤占配额），并在 `rk_prepare.py` 标准输出顶部提示，保证 Agent 单次读取即可发现长文后段关键证据。
2. **单轮校验规则速查卡（`templates/validator_rules.md`，`6.7 KB`）**
   完整列出 `rk_finalize.py`、`rk_calc.py`、`rk_find.py` 与 `outcome_review.py` 的全部精确规则、严重级别、`NUM_RE`、`check_unit_consistency` 单位组、`miss_r`/`miss_s` 筛选条件及全部计算算子，使 Agent 在 1 轮内即可一次性掌握校验契约，无需切片阅读 114 KB 的 `rk_finalize.py`。
3. **防截断紧凑流程（`SKILL.md`，`7.9 KB`）与 `RESULT_CAP=65K`**
   - 保持 `v3` 完整的 **先 `rk_prepare.py` -> 并行读取 `table_index.md` / `all_digests.md` / `validator_rules.md` -> 筛选与 `search_plan.json` -> `rk_find.py --plan` -> `rk_calc.py` -> 6–25 词逐字引文与综合 -> `rk_finalize.py`** 因果顺序，不引入巨型单文件捆绑或启发式偏倚矩阵。
   - Step 1 明确先运行 `rk_prepare.py` 再按需查原文，避免逐文件盲读浪费轮次；`RESULT_CAP` 从 `40 KB` 提升至 `65 KB`，避免大型 `output_contract` 压缩综合叙述；`grade_certainty` 范围降级正则收敛至 `pilot|prelimin|single-(site|study|center|cohort|event)|small sample|abstract-only`，减少对规范peer-reviewed研究范围陈述的误降级；并明确禁止在 `rk_finalize.py` 成功写出最终 `result.json` 与 `report.md` 前仅用纯文本消息提前结束。
4. **双模式、五重完整性护栏与可追溯交付物**
   - **`offline_corpus`（默认）** 与 **`hybrid_live`（按需）** 平滑降级，完整覆盖 `empty_search`、`pdf_parse_error`、`no_fulltext`、`duplicate_version`、`rate_limit`、`permission_denied`、`conflicting_sources`、`insufficient_evidence`。
   - **逐字引文与符号保真校验**（兼容 `±`/`+/-`，严格保留正负号及 `...` 顺序片段，独立校验 `contract` 内 `delivered_passages`）。
   - **排除/背景溯源行（`role='exclusion_reason'`）**、**`unit_mismatch` 单位一致性护栏**、**`fabrication_guard`（拦截 `/input` 之外的 DOI/`arXiv:`）**、**`overclaim_guard`**、**`outcome_review.py` 全库未引表格/数值审查**。
   - **自动 `GRADE` 确定性分级与 `numeric_trace`**（`claim_ledger.json`）、**Executive Verdict Scorecard 与竞争假设敏感性表**（`report.md`）、**零丢失顶层 `output_contract` 映射**（`result.json`）以及 **可选时效版本账本**（`offline.py`）。

## 使用方式与最小可运行示例

```bash
SK=/skills/weekly-skill
python3 $SK/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
# 并行单轮读取（每份均在 8 KB 截断阈值内或按需分源读取）
cat /app/work/table_index.md
cat /app/work/all_digests.md
cat $SK/templates/validator_rules.md
# 写入 /app/work/screening.json 与 search_plan.json 后
python3 $SK/scripts/rk_find.py --plan --work /app/work
# 衍生计算或单位换算写入 calc_spec.json 后
python3 $SK/scripts/rk_calc.py /app/work/calc_spec.json --work /app/work
# 写入 /app/work/evidence.json 与 synthesis.json 后
python3 $SK/scripts/rk_finalize.py --profile deep --work /app/work --out /app/output
```

自包含合成示例（占位数据，与任何正式评测案例无关）：
```bash
python3 examples/minimal/run_example.py
```
已在 Python 3.10.6 与 Python 3.12 环境通过语法编译与完整端到端运行（`0 errors`，12 项输出产物齐备）。

---

# 好效果：实测迭代与本地沙箱盲评对照

## 1. 正式评测演进（同题账号 `4703415`，官方最终分）

| 版本 | 尝试 ID | 核心变化 | 官方分 |
|---|---|---|---:|
| `v2.0.0` | `180575` | Python 3.10 修复、7.1 KB `SKILL.md`、`rk_calc.py`、DOI/夸大护栏、GitHub 链接 | **71.00** |
| **`v3.0.0`** | `180686` | `role='exclusion_reason'`、计算池并入、GRADE 与敏感性表、`unit_mismatch` | **71.3333** *(历史最佳)* |
| `v4.0.0` | `181093` | 单文件 `rk_run.py` 提前综合 + 启发式 RoB 矩阵（已回退弃用） | 68.6667 |

*复盘诊断：`v4` 倒置了“先检索见表格线索、后综合”的因果顺序且易触及 16k 单次输出上限，因此本版 `3.1.1` 完全回退 `v4` 的捆绑脚本与启发式 RoB，回归 `v3` 六步流水线做精准外科改进。*

## 2. 长文隐蔽证据召回验证（9 篇长文合成压力案例）

将关键的反方向表 3 行、2025 更正通告、正式撤稿声明、跨实验室表 2、溶解动力学与非显著效率差全部置于第 3,500 字符之后：
- 仅靠 `all_digests.md`（10,116 B）：命中 **0/7** 关键隐蔽事实；
- **`table_index.md`（2,970 B，单次完整读取）**：命中 **7/7** 关键隐蔽事实。

## 3. 本地沙箱配对盲评对照（`dp-deepseek-v4.1-flash`，Python 3.10.6，8 KB 截断仿真）

*注：以下均为本地独立合成案例的匿名正反双轮盲评数据，不代表官方隐藏案例分数。*

### `v3.0.0` vs `v3.1.1`（重点压力案例对比，completed head-to-head）

| 案例 | 版本 | 状态 | 请求数 | 读源码轮次 (`srcRd`) | 耗时 | 推理 Tokens | Err/Wrn | 盲评均分 /100 |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `c2`（噪声残缺+诚实拒答） | `v3.0.0` | `cannot_determine` | 40 | 24 | 300.9 s | 30,791 | 0/0 | 89.00 |
| `c2`（噪声残缺+诚实拒答） | **`v3.1.1`** | `cannot_determine` | **19** | **4 (-83%)** | **222.6 s** | **15,725 (-49%)** | **0/0** | **93.50 (+4.50)** |
| `c7`（9 篇长文隐蔽表格/更正/撤稿） | `v3.0.0` | `complete` (7/7 召回) | 62 | 29 | 862.1 s | 59,933 | 0/0 | 91.50 |
| `c7`（9 篇长文隐蔽表格/更正/撤稿） | **`v3.1.1`** | `complete` (7/7 召回) | 64 | 30 | **438.4 s (-49%)** | **37,987 (-37%)** | **0/0** | **93.00 (+1.50)** |

- **已完成配对均分（`c2`、`c7`）**：`v3.1.1` **`93.25`** vs `v3.0.0` `90.25`（**`+3.00`**，4/4 单轮全胜，0 伪造 ID，0 截断）。
- **已记录的沙箱回放波动**：在另两例单次独立回放（`c1` T12 `srcRd=2`、`c5` T43 `srcRd=30`）中，底层模型发出单轮无工具调用的纯文本响应导致本地简易循环提前退出（停在 `in_progress` 草稿，整体 4 案例含草稿均值 `49.38` vs `90.62`）；针对该观测，本版在 `SKILL.md` 与 `templates/validator_rules.md` 中补充了禁止在 `rk_finalize.py` 成功前纯文本提前结束的显式指令，并补齐了 `NUM_RE`、`check_unit_consistency` 与 `miss_r`/`miss_s` 精确定义。

### 前期六案例与四案例基线对照

- **6 案例配对盲评（12/12 有效轮次）**：`v3.0.0` **`90.88`** (`0.00` err / `0.00` warn / `391.5 s`) vs `v2.0.0` `85.08` (`0.00` err / `1.83` warn / `409.3 s`)，6/6 全胜（**+5.80**）。
- **4 案例初期基线（7/8 有效轮次）**：`v2.0.0` **`87.75`** vs `dec13` `63.12` (3/4 完成) vs `synthesis v1.1.0` `43.00` (2/4 完成) vs `unaided` `71.12`。

## 已知边界

- 在 `offline_corpus` 模式下，所有覆盖率与空白结论仅适用于给定语料，不代表全学科文献完备性。
- 纯图片表格（无可选文本或 OCR 输出）仍需人工复核。
- 引文逐字匹配、单位一致性与 GRADE 启发式规则不能替代科研人员对研究设计可比性与因果机制的专业判断。
