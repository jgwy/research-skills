# Genre cards (read only the card you need)

Each card: default length when the brief gives none, section skeleton, must-keep list, typical failure to avoid.
Section headings may be translated; keep the order unless the brief gives its own structure (the brief always wins).

## public_article — 科普文章 / 公众号 / popular-science piece
- Default length: 1200-1800 汉字 (zh) / 800-1200 words (en).
- Reader: curious adult; no field knowledge; reads on a phone; wants "what is it, why
  should I care, how sure are we".
- Skeleton: `# 标题` (concrete, no hype) -> 导语 (an everyday problem the work addresses, 2-3 sentences) ->
  `## 问题出在哪` (the limitation in plain words, one source number) -> `## 研究者怎么做` (method as a process the
  reader can picture; one analogy max) -> `## 测出来的效果` (main numbers with baseline + test condition, figure
  origin) -> `## 还不能说什么` (limitations, scope, what was not tested) -> `## 小结` (one paragraph; strength equal to
  the source) -> optional `资料来源` line (paper title, journal, year, DOI exactly as in case.source).
- Must keep: main result with baseline and condition; sample/test type (test type, n if given); at least
  one limitation; source attribution.
- Avoid: "科学家证明/突破/颠覆/将取代", invented scenarios presented as facts ("未来每家每户…"), unexplained
  abbreviations, market numbers not in the material.

- Statistics for lay readers (health and social studies): describe a 95% confidence interval by what it tells the
  reader ("the estimate is uncertain within roughly this range; because the whole range is above 1, the difference is
  unlikely to be chance"), never as "95% of repeated studies fall in it". A hazard or risk ratio above 1 is a
  relative increase versus the stated reference group, not versus the overall rate. Crude proportions from the
  tables (cases / N) may be added as labelled `derived_numbers` only if they point the same way as the adjusted
  result or the text explains the difference in the source's own terms; otherwise leave them out.

## project_application — 项目申报材料 / 成果转化项目书 / grant-style pitch
- Default length: 1500-2500 汉字.
- Reader: review panel; wants feasibility, evidence, what is new, risks.
- Skeleton: `## 项目背景` -> `## 研究依据（公开成果，注明出处）` (published results with numbers; say clearly whose
  results they are) -> `## 实施方案` (marked 拟/计划; targets as plans, never as achieved) -> `## 特色与创新` (only what
  the source supports) -> `## 预期应用与限制` (applications the source demonstrates; others as hypotheses) ->
  `## 风险分析` -> `## 需申请人补充的信息` (applicant evidence, budget, team, IP status: usually missing).
- Must keep: separation "published result" vs "planned work"; numbers with conditions; risks; gaps.
- Avoid: presenting the authors' results as the applicant's; inventing budgets, partners, patents, market sizes.

## policy_brief — 政策简报 / 决策参考
- Default length: 800-1500 汉字 / 600-900 words.
- Reader: official or manager; 2 minutes; wants the bottom line, confidence level, options.
- Skeleton: `## 要点` (3 bullets, each with strength label) -> `## 背景` -> `## 研究发现` (numbers + conditions) ->
  `## 证据强度与局限` -> `## 可考虑的行动` (options, each tied to evidence; "material does not support X" when so) ->
  `## 资料来源`.
- Must keep: confidence wording, scope of the evidence (lab vs field, sample), what the evidence does NOT show.
- Avoid: recommendations stronger than the evidence; causal language for correlations.

## tech_report — 技术报告 / 产业转化说明 / engineer-facing summary
- Default length: 1500-3000 汉字.
- Reader: engineer in industry; wants process parameters, materials, performance numbers with test standards,
  applicability limits.
- Skeleton: `## 摘要` -> `## 技术原理` -> `## 工艺要点` (materials, parameters as reported) -> `## 性能数据` (a Markdown
  table copying source values/units, with figure/table origin) -> `## 适用范围与限制` -> `## 实施建议（基于原文）` ->
  `## 未报告/需验证事项`.
- Must keep: units, test method names, sample geometry, parameter values, table origin.
- Avoid: converting units without declaring it; filling gaps with typical industry values.

## plain_summary — 通俗摘要 / lay summary / plain-language abstract (zh or en)
- Default length: 300-500 汉字 / 200-300 words.
- Skeleton: one paragraph each: why it matters -> what was done -> what was found (1-2 numbers with baseline) ->
  what it means and its limits. No headings unless asked.
- Must keep: the main number with condition; one limitation.

## press_release — 新闻稿
- Default length: 800-1200 汉字. Skeleton: headline, lead (who/what/where, attributed), body (result, method, quote
  ONLY if the material contains one — never invent quotes), limitations, background, source line.
- Avoid: fabricated quotes, dates, institutions, funding not in the material.

## presentation — 讲稿 / 路演 / slide text
- Default: 6-10 slides or 3-5 minutes speech. Write `## Slide n: title` + bullets + speaker note; every number tagged.
- Must keep: one slide on limitations; source slide.

## bilingual — 双语版本
- Write paired paragraphs (`**中文**` then `**English**`) or the requested direction only; both versions follow the
  same term lock (add an English column to `term_lock.target`, e.g. "富锌涂层 / zinc-rich coating").
- Numbers, units and qualifiers identical in both languages.

## Audience depth table

| audience | jargon | numbers per paragraph | analogies | method detail | what they need most |
|---|---|---|---|---|---|
| general public / students | none unexplained | 1 | 1-2 total | process picture | why it matters, how sure |
| policy makers / managers | minimal | 1-2 | rare | one sentence | bottom line, confidence, options |
| industry engineers | field terms ok, define new ones | many, tabled | none | parameters | performance + limits |
| review panel | field terms ok | key ones | none | feasibility | evidence vs plan, risks |
| scientists in other fields | define field terms | key ones | rare | design + controls | validity, scope |
