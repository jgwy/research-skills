# 实验方案生成与优化（experiment-plan-generator v5.0.0）

## 好任务

科研人员把研究目标转为可排期、可执行、可评审的实验方案时，最常见的失误是缺少可执行细节与硬约束核验：假设缺少零假设与匹配分组的统计检验、变量缺乏操作定义与单位、对照缺少阳性/溶剂/工艺匹配组、关键参数越界、独占设备与操作员排班重叠、候选版本漏报人工或耗材成本导致失真对比、面对缺价/缺货/预算时间冲突时盲目宣称“可行”，以及风险预案缺乏量化判据、止损点和兜底路径。

本作品围绕 `generate_and_revise_plan` 任务，依据真实科研材料、前瞻性资源/价格/排班合同、有限参数域与多版本候选方案，以**低轮次、零截断、无冗余侧车文件**的方式产出可算账、可排期、可核验的结构化实验方案与阻断诊断。

## 好作品

本 Skill 为纯 UTF-8 文本包（17 个文件，仅依赖 Python 3.9+ 标准库），`SKILL.md` 严格控制在 **6,684 B**（低于 8,192 B 工具输出截断阈值 **1,508 B**），融合 `v1.0.0`（PW4 官方 `84.0`）的干净产物结构与 `v3.2.0` 的确定性数学校验：

1. **紧凑扫描与长文档定位（`scripts/scan_case.py`, `scripts/exp_find.py`）**：解析 JSON/CSV/XLSX/PDF/DOCX/MD/TXT 并保留稳定定位符（`L<n>`、`p<n>`、`sheet!R<n>`）；保留 `exp_find.py` 支持对长 PDF 定向正则与分页检索。
2. **最小完工期排班与确定性账本（`scripts/bookings.py`, `scripts/plan_audit.py`）**：分支定界求解最小 makespan 联合排班（支持 `exclusive`、`windows`、多台同池 `units`、`hold_during_wait`、`lead_time_days`、`not_before`、`finish_by`、`max_per_day`），自动恢复 `critical_path` 并输出冲突诊断、有限参数域检查、跨版本 `bill_parity` 漏报提示、缺价下界与 `<10%` 低余量告警及 `relaxations` 建议。
3. **精确非中心 t 功效与单位换算（`scripts/plan_stats.py`）**：纯标准库 Simpson 数值积分实现精确非中心 t 分布功效、样本量、MDE 计算（配对 t、独立双样本 t、Bonferroni 多组），与 `scipy.stats.nct` 核对误差 `<= 1.61e-8`（`paired d=2.5`: `n=3: 0.619152`、`n=4: 0.898606`、`n=5: 0.981731`），并支持时间/质量/体积/摩尔单位换算。
4. **干净无冗余产物汇编（`scripts/exp_finalize_v5.py`）**：输出与 `v1.0.0` 一致的干净结构——`result.json`（含精确 `case_id`、全部 `output_contract` 字段、`computed`、`sources`、`verification`、`run_record`）+ 纯 Markdown 表格版 `report.md` + `plan_ledger.md/csv`，去除 `report.html`、`verification.json` 等冗余侧车文件。
5. **可复用资源（`templates/`, `examples/minimal/`）**：随包附带对照矩阵、风险清单、参数合同检查清单及最小合成示例（非正式测试案例）。

## 好效果

在内部构建的 4 个跨领域合成基准案例（生物报告基因检测、材料掺杂合成与表征、ML 多臂消融、约束冲突且缺价/缺货的 LC-MS/MS 验证；不含任何正式测试集或公开开发集内容）上，在同一沙箱脚手架（`dp-deepseek-v4.1-flash`，保留 `reasoning_content`，强制 8 KB 工具输出截断）下实测：

- **轮次与合规指标（v5.0.0）**：
  - `case1_bio`：`18 req`、`423.5s`、`53.8 KB`、`quotes 16/16`、`0 err / 0 warn`、`status=complete`
  - `case2_mat`：`19 req`、`444.3s`、`57.4 KB`、`quotes 14/14`、`0 err / 0 warn`、`status=complete`
  - `case3_ml`：`16 req`、`315.0s`、`61.2 KB`、`quotes 16/16`、`0 err / 0 warn`、`status=complete`
  - `case4_chem`：`20 req`、`441.7s`、`52.6 KB`、`quotes 15/15`、`0 err / 0 warn`、`status=blocked`
  - 汇总：平均 **`18.25 reqs`**（对比 `v1.0.0` `30.8r` 少 **41%**、对比 `v3.2.0` `19.5r` 少 **6%**、对比 `v4.0.0` `25.25r` 少 **28%**），**4/4 零错误零警告、`61/61`（100%）逐字引文命中**。
- **双遍随机顺序盲评（`task.md` 100 分制，含 `report.md` 预览；以下为内部合成回放实测，非平台正式分）**：
  - `v1.0.0`（`pw4`）：均分 `78.62`（`79.5 / 73.0 / 87.0 / 75.0`，`eco=8.75`）
  - `v3.2.0`（`v32`）：均分 `84.75`（`86.0 / 87.0 / 83.5 / 82.5`，`eco=6.75`）
  - **本版 `v5.0.0`**：均分 **`81.38`**（`87.5 / 79.0 / 75.5 / 83.5`，`eco=8.50`，较 `v1.0.0` **+2.76**，较 `v3.2.0` 在 `report.md` 可读性 `eco` 上 **+1.75**，`case1_bio` 与 `case4_chem` 两案均第 1）。

## 适用边界与说明

- 适用：研究目标、科学来源、资源/价格/排班合同、有限参数域与多版本候选方案下的实验方案生成、审计、排期与风险预案。
- 不适用：替代文献综述、原始数据建模、论文撰写，或替代人类专家完成生物/化学安全、IRB/伦理及正式报价审批。
- 全部文件为纯 UTF-8 文本，不含凭据、二进制文件、符号链接或预制正式答案。
