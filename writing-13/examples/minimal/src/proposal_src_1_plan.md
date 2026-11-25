# EXAMPLE ONLY - written for the synthetic toy material in ../input; shows the format, not a real proposal.
@meta
title: （示例）秸秆覆盖量对坡地表层土壤水分损失途径的影响研究
language: zh

@claim C1
kind: published
source: EX-P001
quote: topsoil moisture during dry spells increased by 12% relative to bare plots (n = 5 per group)
statement: 原作者报道，5 t/ha秸秆覆盖使旱期表层土壤含水量较裸地小区提高12%（每组n = 5）。

@claim C2
kind: published
source: EX-P002
quote: the mulch did not change this loss pathway
statement: 原作者观察到坡地小区仍以地表径流为主要失水途径，覆盖未改变该途径。

@claim C3
kind: published
source: EX-P003
quote: We did not test mulch rates other than 5 t/ha, nor multi-year effects
statement: 原文未测试5 t/ha以外的覆盖量，也未做多年观测。

@claim C4
kind: cited
source: EX-P004
quote: infiltration capacity, not evaporation, limits topsoil water retention
statement: 原文引用文献[3]指出，坡地表层持水受入渗能力而非蒸发限制。

@question Q1
text: 秸秆覆盖量如何改变坡地由入渗能力控制的表层水分损失途径？

@goal G1
text: 建立覆盖量—表层含水量关系，并检验径流主导的失水途径是否随覆盖量改变。

@goal G2
text: 识别坡地失水途径的主导因素，为覆盖管理提供可检验依据。

@wp WP1
goal: G1
months: 1-4
units: 30
content: 拟设置不同覆盖量的坡地小区并做旱期土壤水分监测
method: 以裸地小区为对照，每组n = 5，与原文条件一致
input: 秸秆与坡地小区
output: 含水量—覆盖量数据集

@wp WP2
goal: G2
months: 3-6
units: 20
content: 拟对径流与入渗分量进行观测并归类失水途径
method: 径流收集与入渗测定
input: WP1小区观测数据
output: 失水途径分解表

@milestone M1
wp: WP1
month: 4
check: 完成全部覆盖量组旱期含水量数据

@milestone M2
wp: WP2
month: 6
check: 提交失水途径分解报告

@metric K1
goal: G1
indicator: 各覆盖量组表层含水量相对裸地的变化及其离散度
method: 旱期定点测定，每组n = 5，报告均值与标准差
criterion: 若最高覆盖量组均值高于对照且两组均值差大于两组标准差之和，判为支持；否则判为未获支持

@metric K2
goal: G2
indicator: 径流占失水比例随覆盖量的变化
method: 径流与入渗分量测定
criterion: 若径流占比随覆盖量单调下降（Spearman ρ < 0），判为覆盖可改变失水途径；否则转查入渗限制因素

@risk R1
wp: WP1
risk: 高覆盖量下秸秆被径流冲移
fallback: 加设固定措施并记录可行覆盖窗口

@risk R2
wp: WP2
risk: 径流与入渗分量难以分离
fallback: 增设对照小区并由两人独立判读

@risk R3
wp: WP1
risk: 样本离散过大
fallback: 增加每组样本数并报告置信区间

@confirm H1
item: 申请人自有前期成果与设备条件（材料未提供）
reason: 研究基础段只能引用原作者结果
owner: 申请人

@confirm H2
item: 真实资助指南与篇幅、预算口径（材料未提供）
reason: 本稿依示例工作单
owner: 申请人

@gap X1
item: 原文未报告多年效应与其他覆盖量
impact: G1只做单季观测；多年效应不纳入本计划

@change D1
action: 原文结果写为文献依据而非申请人前期成果
reason: 材料来自外部作者
