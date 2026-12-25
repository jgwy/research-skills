# 好任务：为什么需要兼顾科学深度与轮次效率的深度研究 Skill

真实科研文献综合不仅需要把材料读全、把数值算对、把引用回链到精确段落，还必须在严格的计算与轮次预算内完成四件事：
1. **问题拆解与跨源去重**：拆成可独立检索的子问题 DAG，自动识别 DOI / arXiv / 预印本与期刊论文重复对及综述重叠引用。
2. **科学综合与偏倚批判**：跨研究比较效应方向与异质性（区分同向一致、方向冲突与单位混杂），按 4 个透明维度评估方法学偏倚（选择/版本完整性、报告完整性、直接性/范围、精度与样本量），用 GRADE 风格给出确定性与降级理由。
3. **数值与防伪护栏**：衍生差值、合成误差、z-score、不对称区间和单位换算通过安全 AST 计算器确定性完成并并入结论数值核验池；严格阻断虚构 DOI / `arXiv:`、正负号反转、单位混用与弱证据绝对化措辞。
4. **预算可控、零丢字段**：一次命令串联检索计划执行、确定性计算与全量校验，避免多轮零散脚本调用或超长单次输出触及 16k token 截断上限，同时 100% 保留 `output_contract` 要求的顶层字段。

---

# 好作品：`deep-research-evidence-kit 4.0.0`

纯标准库（Python 3.8+）零外部强依赖、双模式、纯文本 Skill（26 个 UTF-8 文本文件，总计约 285 KB，无二进制、无符号链接）。

## 相对 v3.0.0 的关键升级

1. **一键编排器 `rk_run.py` + `bundle.prefill.json`**
   将 `rk_find.py --plan`、`rk_calc.py` 与 `rk_finalize.py --profile deep` 收束为单次命令调用；支持单文件 `research_bundle.json`（推荐）或超大案例自动合并 `part1_screen_plan.json` + `part2_evidence_syn.json`，显著降低工具调用轮次并规避 16k token 回复截断。
2. **Cross-Study Effect-Size & Heterogeneity Matrix（跨研究效应量与异质性矩阵）**
   按 `(subquestion, field)` 自动统计 `increase / decrease / no_effect / mixed` 方向分布与单位集合，确定性标记 `opposite_directions`、`direction_mixed`、`mixed_units`、`single_study` 或 `consistent`，导出至 `report.md` 与 `evidence_matrix.json`。
3. **4-Domain Methodological Critique & Risk-of-Bias Matrix（方法学批判与偏倚风险矩阵）**
   逐源自动评估 4 个透明维度：`selection_version`（撤稿/预印本/重复）、`reporting_completeness`（解析失败/仅摘要/作者声明缺失）、`directness_scope`（无关/综述重叠/小试窄条件）、`precision_n`（小样本 `n<=4` / 缺失误差棒或 p 值），汇总 `overall_rob` 并在顶部卡片中披露。
4. **Executive Synthesis Card + 继承全部 v3 零警告护栏**
   顶部总表一屏呈现状态、模式、总体 GRADE 确定性、偏倚汇总、异质性标记、计算/冲突/空白数量与护栏结果；完整保留 `role='exclusion_reason'` 溯源行、`unit_mismatch`、`fabrication_guard`、`overclaim_guard`、`outcome_review.py`、可选时效版本账本 `offline.py` 与 `Competing Hypotheses & Decision Sensitivity` 表。
5. **双模式与防截断 `SKILL.md`（7.3 KB）**
   默认 `offline_corpus`（严禁联网或补造数据），按需 `hybrid_live`（429/超时平滑回退）；`SKILL.md` 完整小于 8 KB 截断线，内置 16k 回复安全提示（短引文、`<=18 words`，避免超长 Python 生成脚本）。

## 使用方式

```bash
SK=/skills/weekly-skill
python3 $SK/scripts/rk_prepare.py --profile deep --input /input --work /app/work --out /app/output
cat /app/work/all_digests.md
# 写入 /app/work/research_bundle.json 后一键运行检索、计算、校验与报告生成
python3 $SK/scripts/rk_run.py /app/work/research_bundle.json --work /app/work --out /app/output
```

可运行合成示例（占位数据）：
```bash
python3 examples/minimal/run_example.py
```

---

# 好效果：多轮本地沙箱盲评验证（Bohrium CPU Python 3.10.6）

以下为 **2026-12-24 至 12-25 在 Bohrium CPU 沙箱（Python 3.10.6）进行的独立本地合成基准测试**（`dp-deepseek-v4.1-flash`，8 KB 工具输出截断仿真，6 个案例 × 正反双轮匿名盲评 = 12/12 轮次）。*注：全部数据为本地开发测试记录，不代表官方隐藏案例分数。*

## 1. 六案例配对盲评：`res01-v3`（此前线上 PB）vs `res01-v4.0`（本版核心引擎）

| 版本 | 完成率 | 完成案例均分 /100 | 实际效果 /40 | 使用增益 /25 | 创新增益 /15 | 可靠体验 /10 | 生态贡献 /10 | 平均请求数 | 峰值请求数 | 平均错误 | 平均警告 | 伪造 ID |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `res01-v3` | 6/6 | 86.00 *(6/6 均分 87.25)* | 37.67 | 20.42 | 11.71 | 8.88 | 8.58 | 45.5 | 59 | 0.00 | 0.00 | 0 |
| **`res01-v4.0`** | 5/6\* | **91.10 (+5.10)** | — | — | — | — | — | **35.8** | **45** | **0.00** | **0.00** | **0** |

*逐案例均分（v3 -> v4.0）：*
- `c1`（矛盾+表格独有+重复 DOI）：`84.50 (54r) -> 93.00 (35r)` (**+8.50**, **-19r**)
- `c2`（噪声残缺+诚实拒答）：`87.00 (40r) -> 92.50 (39r)` (**+5.50**, -1r)
- `c3`（定量权衡+纠错+计算）：`83.00 (59r) -> 91.50 (38r)` (**+8.50**, **-21r**)
- `c4`（方法比较+综述去重+空白）：`87.00 (40r) -> 91.50 (45r)` (**+4.50**)
- `c5`（10 篇文献压力测试）：`88.50 (40r) -> 87.00 (22r)` (-1.50, **-18r**)
- `c6`（混合单位 meta 分析）：\*单次试验中代理尝试写超长 `build_bundle.py` 触发 16k token 回复截断（超时未完）；已在最终 `SKILL.md` 中加入短引文与禁止超长生成脚本护栏（并保留 `part1`/`part2` 自动合并回退）。

## 2. 同期对比的其他候选架构（保留完整负结果记录）

- **拆文件版 `v4.1`（强制 `part1 + part2`）**：6/6 完成、0 错误/0 警告，但平均请求数升至 `57.2`（峰值 `64`），盲评 `87.21` vs `v3` `88.12`（`-0.91`），**未采用**。
- **极简重构版 `v4-lean`（16 文件 / 112 KB `rk_kit.py`）**：5/6 完成（`c4` 单次提前停止），完成 5 案例均分 **`88.75` vs `v3` `83.95`（`+4.80`，5/5 全胜）**，但平均请求数仍为 `45.5`（峰值 `64`），且未复用已在真实 Harbor 线上验证的 `v3` 全量解析器，作为备选记录。

## 已知边界

- `offline_corpus` 模式下覆盖率与空白结论仅适用于给定语料；纯图片表格（无可选文本/OCR）需人工复核。
- 自动化的 GRADE 与 RoB 启发式评级用于辅助透明复核，不能替代领域专家对研究设计可比性与因果机制的最终判断。
- 尽管 `v4.0` 平均请求数已从 `45.5` 降至 `35.8`（峰值 `59 -> 45`），复杂多源任务仍可能接近较高推理开销；最终版已内建紧凑引文与 `part1`/`part2` 兜底以防 16k 回复截断。
