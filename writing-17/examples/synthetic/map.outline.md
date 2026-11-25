title: 示例（虚构材料）覆盖物与滴灌番茄土壤水分：论文结构导图
purpose: EXAMPLE ONLY。演示证据导图写法；材料与数字均为虚构
audience: 田间技术员
language: zh
mode: paper
max_nodes: 40

<!-- EXAMPLE ONLY: the material is invented for this example (examples/synthetic/material.json); no real paper.
     HTML comments explain each choice; the parser ignores them. Run: python3 scripts/mmtool.py demo /tmp/mmdemo -->

- 覆盖物能否减少滴灌番茄田土壤水分损失（虚构示例） [ROOT] {root} @S01-P001 "reduce soil water loss in drip-irrigated tomato plots"
  - 研究问题 [S] {qh}
    - 覆盖能否在不减产的前提下降低蒸发损失 [Q] {q1} @S01-P003 "lowers evaporative loss enough to cut irrigation volume without lowering yield"
    - 秸秆与黑膜两种覆盖是否有差异 [Q] {q2} @S01-P003 "whether the two mulch types differ"
  - 方法 [S] {mh}
    <!-- Setup facts keep sizes, counts and units verbatim. -->
    <!-- The source spells "Twelve": a digit 12 in the label would fail the number audit, so the label follows the source. -->
    - 处理：秸秆覆盖（5 cm 层）或黑色地膜，对照为裸土 [M] {trt} @S01-P004 "straw mulch (5 cm layer) or black plastic mulch"
    - 十二个 4 x 6 m 小区，随机分为裸土、秸秆、黑膜，各 4 个 [E] {design} @S01-P004 "Twelve plots of 4 x 6 m were assigned at random"
    - 统一滴灌：每株 3 L，隔日一次 [E] {irr} @S01-P004 "3 L per plant every second day"
    - 10 cm 深度逐时测体积含水量；单因素 ANOVA，p < 0.05 [D] {meas} @S01-P005 "logged at 10 cm depth every hour"
  - 关键结果 [S] {rh}
    <!-- Every treatment x indicator cell the table reports, one node per row, numbers copied verbatim. -->
    - 土壤含水量：裸土 18.6%，秸秆 24.1%，黑膜 22.8% [R](S) {r_m} @S01-P007
    - 产量：裸土 52.0、秸秆 61.4、黑膜 58.2 t/ha [R](S) {r_y} @S01-P007
    - 最高土温：裸土 31.4、秸秆 27.9、黑膜 35.6 °C [R](S) {r_t} @S01-P007
    <!-- +18% and +12% look like claims to check: 61.4/52.0 = 1.18 and 58.2/52.0 = 1.12, so they are consistent. -->
    - 产量较裸土：秸秆 +18%，黑膜 +12% [R] {r_yp} @S01-P008 "Yield rose by 18% under straw mulch and by 12% under plastic mulch"
    - 秸秆与黑膜含水量差异不显著（p = 0.21） [R] {r_ns} @S01-P006 "did not differ significantly (p = 0.21)"
  - 结论 [S] {ch}
    - 秸秆覆盖兼顾保水与增产，可能因其降低土温 [C] {c1} @S01-P009 "Straw mulch gave the best combination of moisture retention and yield"
  - 局限与空白 [S] {lh}
    - 单季单点试验 [L] {l1} @S01-P010 "a single season at one site"
    - 灌水量固定，无法检验覆盖能否减少灌水 [L] {l2} @S01-P010 "irrigation volume was fixed"
    - 仅测一个深度 [L] {l3} @S01-P010 "Soil moisture was measured at one depth only"
  - 使用要点 [S] {use}
    <!-- The audience branch: how to cite results correctly. Advice is (S)/(I), never (F), even with a supporting quote. -->
    - 研究问题中的减少灌水未被检验，不能引用为已证实 [K](S) {u1} @S01-P010 "we could not test whether mulching allows irrigation to be reduced"
    - 秸秆降温是作者推测的机制，引用时注明 [K](S) {u2} @S01-P009 "probably because it also kept the soil cooler"

## relations
<!-- Treatment -> indicator edges, including the null result (no_effect). -->
{r_m} -> {c1} : supports @S01-P006 "Straw mulch kept mean soil moisture highest"
{r_yp} -> {c1} : supports @S01-P009
{r_ns} -> {q2} : addresses @S01-P006 "did not differ significantly"
{r_t} -> {c1} : supports (I) || 结论中的降温机制由表 1 土温列支持，属作者推测
{l2} -> {q1} : limits @S01-P010 "we could not test whether mulching allows irrigation to be reduced"

## gaps
<!-- Conflict: no column pair of Table 1 reproduces "30%" (35.6 vs 31.4 = +13.4 %, 35.6 vs 27.9 = +27.6 %). -->
- 文称黑膜使最高土温升高 30%，表 1 中 35.6 °C 对裸土 31.4 °C 为 +13.4%、对秸秆 27.9 °C 为 +27.6%，任一列对均无法复算 | kind=conflict @S01-P008,S01-P007
- 未报告各处理的变异（SD/SE）与产量的显著性检验 | kind=missing @S01-P007

## confirm
- 黑膜升温表述需对照原始数据确认后再引用

## requirements
- 问什么 => {q1},{q2} | min=2
- 得到什么（数字照抄） => {r_m},{r_y},{r_t},{r_yp} | min=3
- 怎么做 => {trt},{design} | min=2
- 还不知道什么 => {l1},{l2},{l3} | min=2

## notes
- EXAMPLE ONLY：材料与数字为虚构，用于展示格式与规则
