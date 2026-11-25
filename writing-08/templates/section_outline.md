# Section outline (adapt headings to the case; keep all six elements)

Write the files `work/sections/01_design.md`, `02_data.md`, `03_procedure.md`, `04_setup.md`, `05_parameters.md`,
`06_controls.md`, `07_repro_limits.md` (merge or split as the case needs; files are joined in name order).
Use the heading level the case asks for; default `##` for sections, `###` for subsections.

## English

```
## 2 Methods and Experimental Setup
### 2.1 Study design and overview            -> design, arms/conditions, phases [[S1]] [[C01-P003]]
### 2.2 Data / participants and splits       -> source, version, size, eligibility, preprocessing, split, use of each subset
{{DATASET_TABLE}}
### 2.3 Procedure                            -> one paragraph: stages in order, data used by each [[S1]] [[S2]]
{{STEPS_TABLE}}
### 2.4 Experimental setup                   -> training / validation / test (or measurement) flows separately;
                                                hardware, software + versions, environment, seeds, repetitions
### 2.5 Parameters                           -> one paragraph on the key values and how they were chosen
{{PARAM_TABLE}}
### 2.6 Controls, metrics and statistics     -> baseline/control + version + same budget?; metrics; statistics
{{CONTROL_TABLE}}
### 2.7 Reproducibility and limitations      -> code/data/environment/commands; then each limitation =
                                                concrete failure scenario + scope ("when X, Y no longer holds")
{{REPRO_CHECKLIST}}
### 2.8 Items for author confirmation
{{QUESTIONS}}
```

Gap marker: `[to be confirmed: the column temperature is not reported]`.
Conflict wording: "The stage-2 stirring rate is 90 rpm in the settings file but 110 rpm in the
session log [to be confirmed: which value produced the reported results] [[P7]]."

## 中文

```
## 2 方法与实验设计
### 2.1 研究设计与总体流程                    -> 设计类型、分组/条件、阶段 [[S1]]
### 2.2 数据/受试者与划分                     -> 来源、版本、规模、纳入排除、预处理、划分方式、各子集用途
{{DATASET_TABLE}}
### 2.3 方法步骤                              -> 一段话：各阶段顺序与所用数据 [[S1]] [[S2]]
{{STEPS_TABLE}}
### 2.4 实验设置                              -> 训练/验证/测试（或测量/分析）流程分开写；硬件、软件版本、环境、随机种子、重复次数
### 2.5 参数与来源                            -> 关键取值及其选择依据（一段）
{{PARAM_TABLE}}
### 2.6 对照、指标与统计                      -> 对照/基线及版本、是否同条件同预算；评价指标；统计方法与显著性水平
{{CONTROL_TABLE}}
### 2.7 可复现性与限制条件                    -> 代码/数据/环境/命令；每条限制 = 具体失效场景 + 适用范围
{{REPRO_CHECKLIST}}
### 2.8 待作者确认事项
{{QUESTIONS}}
```

缺口标记：`[待作者确认：材料未报告离心机转速]`。冲突写法："样品干燥温度设定为 60 °C（初稿写为 80 °C，
与材料不符，已按材料改正）[[P3]]。"

## Limitation patterns (concrete, not boilerplate)
- Scope: "Results apply to ... (population / data / languages / hardware); they are not tested for ...".
- Failure scenario: "If X (condition), Y (step / estimate) breaks because Z (mechanism from the materials)".
- Measurement: "Outcome X was measured only at ..., so changes before ... cannot be detected".
- Comparison: "Baseline B ran with ... (different budget / version), so the difference may reflect ...".
