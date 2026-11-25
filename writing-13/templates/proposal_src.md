# proposal_src template - the ONE file the agent writes (gp_build.py renders everything else from it).
# Lines starting with '#' inside @section blocks are ignored. Keys are ASCII lowercase followed by ':'.
# Write it as two files so the plan exists before the prose:
#   /app/work/gp/proposal_src_1_plan.md  -> @meta @claim @question @goal @wp @milestone @metric @risk @confirm @gap @change
#   /app/work/gp/proposal_src_2_text.md  -> the seven @section blocks
# Replace every <...>. Keep the ids (C1.., G1.., WP1.., M1.., K1.., R1.., H1.., X1..).

@meta
title: <项目题目：具体对象 + 关键问题 + 方法，不用口号>
language: zh

# ---------------- evidence claims: one per fact you will use ----------------
# kind: published = result reported by the supplied paper's authors (NOT the applicant's work)
#       cited     = statement the paper attributes to ITS references (say "原文引用文献[n]")
#       workorder = requirement taken from case.json / organizer work order
#       plan      = something proposed (拟开展); no quote needed
#       inference = applicant's reasoning from claims; give basis: C#,C#; it is flagged for confirmation
#       gap       = material that is missing (applicant results, funder guideline, equipment...)
# source: block id from source_digest.md, e.g. A.p3.4      quote: EXACT substring copied from that block (>= 6 chars,
# English stays English; do not translate inside quote). statement: your Chinese wording; every number in it must
# appear in the quoted block.
@claim C1
kind: published
source: A.p1.5
quote: <exact words copied from the block>
statement: <原文作者报告……（条件、样本、单位原样保留）>

@claim C2
kind: inference
basis: C1
statement: <由C1推出的、需要人工确认的判断>

# ---------------- scientific question(s) ----------------
@question Q1
text: <一个可回答、有边界的问题：在什么对象/条件下，什么变量如何影响什么可测量结果>

# ---------------- exactly the number of goals the work order requires (e.g. 3) ----------------
@goal G1
text: <科学目标（研究对象+机制/规律+可检验结果）；与Q1的一个子问题对应。不要把“可追溯/证据链/标注”写成研究目标>

@wp WP1
goal: G1
months: 1-4
units: 30
content: <工作包做什么（拟开展）>
method: <具体方法/实验设计/对照，引用来源方法用 C#>
input: <输入：样品/数据/条件>
output: <输出：数据集/模型/报告>

@milestone M1
wp: WP1
month: 4
check: <第4月可核查的交付物>

@metric K1
goal: G1
indicator: <考核指标：测什么、与什么对照>
method: <检验方式：标准/样本数/统计方法；这是评估计划，不是承诺结果>
criterion: <判据：观察到什么结果算支持/不支持该目标（阈值或决策规则，如“效应量95%CI不含0且方向与H一致则判为支持”）>

# (repeat @goal/@wp/@milestone/@metric for G2, G3 - all months within 1..12, units total <= cap)

# ---------------- >= 3 risks, each with a fallback ----------------
@risk R1
wp: WP1
risk: <具体技术风险>
fallback: <备选方案/降级路径>

# ---------------- >= 2 human confirmations: real applicant evidence AND real funder requirements ----------------
@confirm H1
item: 申请人自有前期成果、平台条件与团队分工证明（材料未提供）
reason: <为何必须由申请人提供；草稿中哪些段落依赖它>
owner: 申请人

@confirm H2
item: 真实资助机构指南、申报类别、篇幅与预算口径（材料未提供，本稿依组织方工作单）
reason: <...>
owner: 申请人/科研管理部门

@gap X1
item: <材料缺口，例如原文未报告的条件/统计量>
impact: <对哪段/哪个目标的影响，以及草稿如何处理>

@change D1
action: <重要写作决定，例如“将原文结果写为文献依据而非前期成果”>
reason: <原因>

# ================= seven sections (file 2) =================
# Every paragraph ends with markers: [C#] for evidence, [G#]/[WP#]/[K#] for plan elements, [H#]/[X#] for gaps.
# Numbers in a paragraph must come from the claims it cites or from the plan blocks.
# Published results: always attribute ("<作者>等报道…[C1]"), never "我们/本团队已…".

@section background
<别人做到哪一步（原文作者与其引用文献的具体结果，带数字与条件）[C1][C3]>

<还差什么（原文未回答/局限，指出具体缺口而非口号）[C4][X1]>

<为什么现在、为什么是本申请（只写材料支持的理由；申请人自身优势无证据时写明待确认）[H1]>

@section question
<把兴趣收敛为1个核心问题+与目标对应的子问题，说明边界（不研究什么）[C#][G1][G2][G3]>

@section goals
<G1/G2/G3 各一句，可考核，指向K#[G1][K1]…>

@section content
<按WP1/WP2/WP3展开：做什么、变量与对照、产出；与G#一一对应[WP1][G1]…>

@section innovation
<2-3点：本申请相对“所供论文本身”多做了什么（论文自己相对其文献的新意属于原作者，不能当作本方案创新）+ 为什么难 + 凭什么可行；禁用“首次/国际领先/填补空白”[C#]>

@section route
<按WP时间顺序：输入→方法→输出→里程碑M#→决策点；关键风险与备选R#[WP1][M1][R1]…>

@section foundation
<能力—证据—与本研究关系：已发表方法基础（归原作者，可复现性依据）[C#]；申请人自有基础待确认[H1]；条件/资源待确认[H2][X#]>
