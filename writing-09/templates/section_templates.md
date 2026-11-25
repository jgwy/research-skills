# Section templates (structure only; fill from work/wording_guide.md, never copy placeholder numbers)

Anchors such as [[R1]] go after the sentence they support; rd_finalize.py removes them from the clean text.

## English

```markdown
## Results

### <Question or figure 1 topic>
<Overall test: what differed, test, statistic, P; Fig N.> [[R1]]
<Each contrast: direction, value with unit, spread type as captioned, n, test, P or CI.> [[R2]]
<The non-significant contrast, written as "did not differ significantly (P = ...)".> [[R3]]
<Caption gaps stated plainly, e.g. "The legend of Fig N does not state whether error bars are SD or SEM.">

### <Figure 2 topic>
...

## Discussion

### <Principal finding and its size>
<Principal finding in one or two sentences, without new numbers; what it means at the scale that matters (a threshold, a clinically or practically relevant size).> [[R2]]

### <Relation to previous work>
<Agrees with [1] because ...; differs from [2], possibly because <dose/model/population/duration/measurement difference>. One sentence per relation, each with its reason.> [[D1]] [[D2]]

### <Mechanism and causal boundary>
<Hedged mechanism: "This may reflect ...". Then at least two alternative explanations the design cannot exclude, and the test that would separate them.> [[D3]]

### <The non-significant or unexpected finding>
<Reported as a finding; possible reasons (power for this contrast, duration, measurement range), none tested.> [[R3]] [[D4]]

### Limitations
<Sample: n per group, losses, power for the specific contrast.> [[L1]]
<Measurement: blinding, instrument, resolution, outcome definition, values missing from the materials.> [[L2]]
<Statistics/design: pooled or pseudo-replicated correlations, multiple comparisons, reported vs recomputed values, missing tests.> [[L3]]

### Conclusions
<What the data show, what they do not show, and the next study that would settle the open point.>
```

## 中文

```markdown
## 结果

### <问题或图1主题>
<总体检验：哪项指标存在差异，检验方法、统计量、P 值；图N。> [[R1]]
<逐项比较：方向、数值与单位、误差类型（按图注）、n、检验、P 或置信区间。> [[R2]]
<未达显著的比较：“差异未达统计学显著（P = ...）”，不写“降低”“无影响”。> [[R3]]
<图注缺口直接说明，例如“图N 图注未说明误差棒代表 SD 还是 SEM”。>

## 讨论

### <主要发现及其意义>
<主要发现一两句，不引入新数字；放到有意义的尺度上（限值、临床或实际意义）。> [[R2]]

### <与既往研究的关系>
<与文献[1]一致，因为……；与文献[2]不一致，可能原因是<剂量/模型/人群/时长/测量>差异。每条关系各给理由。> [[D1]] [[D2]]

### <机制与因果边界>
<机制推测加限定：“这可能反映……”；再写至少两种本设计无法排除的替代解释，以及能区分它们的检验。> [[D3]]

### <未达显著或意外的发现>
<作为发现报告；可能原因（该比较的检验效能、时长、测量范围），均未检验。> [[R3]] [[D4]]

### 局限性
<样本：每组 n、失访/死亡、具体比较的检验效能。> [[L1]]
<测量：盲法、仪器、分辨率、指标定义、材料中缺失的数值。> [[L2]]
<统计/设计：合并或伪重复的相关分析、多重比较、报告值与重算值不一致、缺少检验。> [[L3]]

### 结论
<数据说明了什么、不能说明什么，以及解决未决问题所需的下一项研究。>
```

Wording reminders: Results never use "suggest / indicate / may / 表明 / 提示 / 说明" or causal verbs. Discussion
mechanism sentences always carry a hedge ("may", "possibly", "可能", "推测"). Cite only references in the digest.

Headings: `###` subheadings under Results (one per figure/table or question) and under Discussion (as above, titled
by content). Discussion subheadings never contain the words "result(s)" / "结果" (the audit uses headings to tell
Results from Discussion).
