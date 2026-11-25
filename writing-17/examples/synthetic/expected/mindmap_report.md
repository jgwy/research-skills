# 示例（虚构材料）覆盖物与滴灌番茄土壤水分：论文结构导图

> 本文件为思维导图的说明与核验报告；导图本体见下方“文件”表。所有节点均标注来源段落与依据类型（事实/概括/推断）。

## 1. 用途与范围

- 用途: EXAMPLE ONLY。演示证据导图写法；材料与数字均为虚构
- 目标读者: 田间技术员
- 导图类型: paper
- 材料: -  (case EXAMPLE-S01)
- 状态: **completed**

## 2. 文件（可编辑源 + 渲染预览）

| file | 说明 |
|---|---|
| mindmap.svg | 矢量预览 |
| mindmap.png | 位图预览 |
| mindmap.pdf | PDF 预览 |
| mindmap.md | Markdown 大纲 (markmap 可直接渲染) |
| mindmap.opml | OPML 大纲 (幕布/OmniOutliner/Workflowy 等可导入) |
| mindmap.mm | FreeMind/Freeplane (属性、备注、带标签的关系箭头) |
| mindmap.xmind | XMind (含节点备注、来源标签、关系线) |
| mindmap.mmd | Mermaid mindmap 源码 |
| mindmap.dot | Graphviz DOT (含跨分支关系) |
| mindmap.drawio | draw.io (保留布局, 可拖拽编辑) |
| evidence_map.csv | 证据映射表 (节点/关系→段落→原文引文→核验结果) |
| map.outline.md | 导图源文本 (单一事实源; 改它后重建) |
| mindmap.json | 规范化模型 (节点/关系/证据/检查) |

## 3. 图例与定义

- 依据类型: **事实(F)** = 原文逐字引文已由脚本核验; **概括(S)** = 对所引段落的归纳; **推断(I)** = 制图者推理, 虚线框, 附理由; **导航(N)** = 分类标题。
- 角标 `P012 · 事实` = 来源段落 id · 依据类型; 红框 (!) = 引文未通过核验。
- 跨分支关系为虚线箭头, 方向 A→B, 类型见下表; 点状虚线 = 推断关系。

## 4. 导图大纲（含来源）


### 覆盖物能否减少滴灌番茄田土壤水分损失（虚构示例）

#### 研究问题
- 覆盖能否在不减产的前提下降低蒸发损失 `〔S01-P003 · 事实〕`
- 秸秆与黑膜两种覆盖是否有差异 `〔S01-P003 · 事实〕`

#### 方法
- 处理：秸秆覆盖（5 cm 层）或黑色地膜，对照为裸土 `〔S01-P004 · 事实〕`
- 十二个 4 x 6 m 小区，随机分为裸土、秸秆、黑膜，各 4 个 `〔S01-P004 · 事实〕`
- 统一滴灌：每株 3 L，隔日一次 `〔S01-P004 · 事实〕`
- 10 cm 深度逐时测体积含水量；单因素 ANOVA，p < 0.05 `〔S01-P005 · 事实〕`

#### 关键结果
- 土壤含水量：裸土 18.6%，秸秆 24.1%，黑膜 22.8% `〔S01-P007 · 概括〕`
- 产量：裸土 52.0、秸秆 61.4、黑膜 58.2 t/ha `〔S01-P007 · 概括〕`
- 最高土温：裸土 31.4、秸秆 27.9、黑膜 35.6 °C `〔S01-P007 · 概括〕`
- 产量较裸土：秸秆 +18%，黑膜 +12% `〔S01-P008 · 事实〕`
- 秸秆与黑膜含水量差异不显著（p = 0.21） `〔S01-P006 · 事实〕`

#### 结论
- 秸秆覆盖兼顾保水与增产，可能因其降低土温 `〔S01-P009 · 事实〕`

#### 局限与空白
- 单季单点试验 `〔S01-P010 · 事实〕`
- 灌水量固定，无法检验覆盖能否减少灌水 `〔S01-P010 · 事实〕`
- 仅测一个深度 `〔S01-P010 · 事实〕`

#### 使用要点
- 研究问题中的减少灌水未被检验，不能引用为已证实 `〔S01-P010 · 概括〕`
- 秸秆降温是作者推测的机制，引用时注明 `〔S01-P009 · 概括〕`

#### 跨分支关系
- 土壤含水量：裸土 18.6%，秸秆 24.1%，黑膜 22.8% → **支持** → 秸秆覆盖兼顾保水与增产，可能因其降低土温 `〔S01-P006〕`
- 产量较裸土：秸秆 +18%，黑膜 +12% → **支持** → 秸秆覆盖兼顾保水与增产，可能因其降低土温 `〔S01-P009〕`
- 秸秆与黑膜含水量差异不显著（p = 0.21） → **针对** → 秸秆与黑膜两种覆盖是否有差异 `〔S01-P006〕`
- 最高土温：裸土 31.4、秸秆 27.9、黑膜 35.6 °C → **支持 (推断)** → 秸秆覆盖兼顾保水与增产，可能因其降低土温
- 灌水量固定，无法检验覆盖能否减少灌水 → **限制** → 覆盖能否在不减产的前提下降低蒸发损失 `〔S01-P010〕`

## 5. 证据映射

| node/relation | basis | source | quote (verbatim) | check |
|---|---|---|---|---|
| 覆盖物能否减少滴灌番茄田土壤水分损失（虚构示例） | F | S01-P001 | reduce soil water loss in drip-irrigated tomato plots | exact |
| 覆盖能否在不减产的前提下降低蒸发损失 | F | S01-P003 | lowers evaporative loss enough to cut irrigation volume without lowering yield | exact |
| 秸秆与黑膜两种覆盖是否有差异 | F | S01-P003 | whether the two mulch types differ | exact |
| 处理：秸秆覆盖（5 cm 层）或黑色地膜，对照为裸土 | F | S01-P004 | straw mulch (5 cm layer) or black plastic mulch | exact |
| 十二个 4 x 6 m 小区，随机分为裸土、秸秆、黑膜，各 4 个 | F | S01-P004 | Twelve plots of 4 x 6 m were assigned at random | exact |
| 统一滴灌：每株 3 L，隔日一次 | F | S01-P004 | 3 L per plant every second day | exact |
| 10 cm 深度逐时测体积含水量；单因素 ANOVA，p < 0.05 | F | S01-P005 | logged at 10 cm depth every hour | exact |
| 土壤含水量：裸土 18.6%，秸秆 24.1%，黑膜 22.8% | S | S01-P007 | - | ref_only |
| 产量：裸土 52.0、秸秆 61.4、黑膜 58.2 t/ha | S | S01-P007 | - | ref_only |
| 最高土温：裸土 31.4、秸秆 27.9、黑膜 35.6 °C | S | S01-P007 | - | ref_only |
| 产量较裸土：秸秆 +18%，黑膜 +12% | F | S01-P008 | Yield rose by 18% under straw mulch and by 12% under plastic mulch | exact |
| 秸秆与黑膜含水量差异不显著（p = 0.21） | F | S01-P006 | did not differ significantly (p = 0.21) | exact |
| 秸秆覆盖兼顾保水与增产，可能因其降低土温 | F | S01-P009 | Straw mulch gave the best combination of moisture retention and yield | exact |
| 单季单点试验 | F | S01-P010 | a single season at one site | exact |
| 灌水量固定，无法检验覆盖能否减少灌水 | F | S01-P010 | irrigation volume was fixed | exact |
| 仅测一个深度 | F | S01-P010 | Soil moisture was measured at one depth only | exact |
| 研究问题中的减少灌水未被检验，不能引用为已证实 | S | S01-P010 | we could not test whether mulching allows irrigation to be reduced | exact |
| 秸秆降温是作者推测的机制，引用时注明 | S | S01-P009 | probably because it also kept the soil cooler | exact |
| 土壤含水量：裸土 18.6%，秸秆 24.1%，黑膜 22.8% -[supports]-> 秸秆覆盖兼顾保水与增产，可 | F | S01-P006 | Straw mulch kept mean soil moisture highest | exact |
| 产量较裸土：秸秆 +18%，黑膜 +12% -[supports]-> 秸秆覆盖兼顾保水与增产，可能因其降低土温 | S | S01-P009 | - | ref_only |
| 秸秆与黑膜含水量差异不显著（p = 0.21） -[addresses]-> 秸秆与黑膜两种覆盖是否有差异 | F | S01-P006 | did not differ significantly | exact |
| 最高土温：裸土 31.4、秸秆 27.9、黑膜 35.6 °C -[supports]-> 秸秆覆盖兼顾保水与增产，可能 | I | - | - | no_evidence |
| 灌水量固定，无法检验覆盖能否减少灌水 -[limits]-> 覆盖能否在不减产的前提下降低蒸发损失 | F | S01-P010 | we could not test whether mulching allows irrigation to be reduced | exact |

## 6. 材料缺口、冲突与人工确认

- [conflict] 文称黑膜使最高土温升高 30%，表 1 中 35.6 °C 对裸土 31.4 °C 为 +13.4%、对秸秆 27.9 °C 为 +27.6%，任一列对均无法复算 (S01-P008, S01-P007)
- [missing] 未报告各处理的变异（SD/SE）与产量的显著性检验 (S01-P007)
- [需人工确认] 黑膜升温表述需对照原始数据确认后再引用

## 7. 自动核验结果

| check | result | detail |
|---|---|---|
| every content node cites a source location | PASS | 17/17 |
| every (F) fact has a verbatim quote verified against the material | PASS | 0 unverified |
| no number in a label is missing from its cited source | PASS |  |
| no duplicate nodes | PASS |  |
| every cross-link has a type and evidence or an inference reason | PASS | 5 relations |
| node count within budget | PASS | 24 nodes, depth 2 |
| rendered PNG preview exists | PASS | matplotlib |
| rendered PDF preview exists | PASS | matplotlib |
| editable sources written (.xmind .mm .opml .md .mmd .dot .drawio) | PASS |  |
| case requirement: 问什么 | PASS | nodes q1,q2 (min 2) |
| case requirement: 得到什么（数字照抄） | PASS | nodes r_m,r_y,r_t,r_yp (min 3) |
| case requirement: 怎么做 | PASS | nodes trt,design (min 2) |
| case requirement: 还不知道什么 | PASS | nodes l1,l2,l3 (min 2) |

- 统计: 24 nodes / 17 content / depth 2 / 6 branches / 5 relations; basis F=13 S=5 I=0 N=6; 已核验引文节点 14/17; auto-repairs 0
- 材料覆盖: 9/13 units cited; 未引用的章节: EXAMPLE ONLY: synthetic minimal example Everything in this folder is invented for demonstration: `material.json` is a made-up mulch field trial (not a real paper, all numbers fictional) and `case.json` is a made-up case. It shows the interface only.

## 8. 修改记录

- build #1, 0.8 s since init; renderers {'png_by': 'matplotlib', 'pdf_by': 'matplotlib', 'font': '<installed CJK font>'}
- EXAMPLE ONLY：材料与数字为虚构，用于展示格式与规则

## 9. 如何继续编辑

修改 `map.outline.md`（每行一个节点: `- 标签 [角色](依据) {id} @来源 "原文引文"`），再运行 `python3 <skill>/scripts/mmtool.py build` 即可重新核验并重新生成全部格式；也可直接在 XMind/Freeplane/draw.io 中打开对应文件修改。
