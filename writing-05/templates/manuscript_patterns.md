# Manuscript sentence patterns by evidence grade (zh / en)

Tags go at the end of the sentence, before the full stop: `……[C3]。` / `... [C3].` Multiple claims: `[C2, C5]`.

| grade / situation | zh pattern | en pattern |
|---|---|---|
| A own result with statistics | 结果显示，X 组的 Y 为 a（SD b，n = c），高于 Z 组（p < 0.05）[Cn]。 | X had a Y of a (SD b, n = c), higher than Z (p < 0.05) [Cn]. |
| B own result, small n / no test | 在该研究的试验条件下（条件），X 的 Y 为 a，Z 为 b（每组 n = 3，未报告统计检验）[Cn]。 | Under the tested conditions (...), Y was a for X and b for Z (n = 3 per group; no statistical test reported) [Cn]. |
| association (observational) | 横断面分析显示 X 与 Y 相关，但该设计不能确定因果方向 [Cn]。 | X was associated with Y in cross-sectional analyses; the design cannot establish causal direction [Cn]. |
| C author interpretation | 作者推测，……可能与……有关，但该机制未被直接测量 [Cn]。 | The authors suggest that ... may ...; this mechanism was not measured [Cn]. |
| C secondary citation | 据该文转引的文献 [原文献号]，……（原始文献未提供，未核实）[Cn]。 | As cited by the source (ref. [k], primary paper not supplied), ... [Cn]. |
| D gap | 材料未报告……，需人工确认 [Cn]。 | The material does not report ...; this needs confirmation [Cn]. |
| conflict | 摘要称……，而正文表 2 显示……；本文采用表 2 数据并标注该不一致 [Cn, Cm]。 | The abstract states ..., whereas Table 2 shows ...; we report Table 2 and flag the discrepancy [Cn, Cm]. |
| scope limit | 该结果仅基于……（样本/材料/人群），不宜外推至…… [Cn]。 | This rests on ... only and should not be generalised to ... [Cn]. |

## Audit / revise mode

For each draft unit D1..Dn: split into claims, check each against the sources, and record in `ledger.revisions`:

```json
{"unit": "D2", "original": "...", "revised": "... [C4]", "verdict": "partially supported: number wrong (6.4 -> 4.6)",
 "reason": "Table 3 reports 4.6 for the treated group at week 8, not 6.4", "claim_ids": ["C4"]}
```

Typical verdicts: supported (keep), wording too strong (hedge), number/unit wrong (correct from source), scope too
broad (restrict), causal language for an association (rewrite as association), secondary citation presented as the
paper's own finding (attribute), not reported in material (remove or mark as gap), fabricated / unverifiable citation
(remove; list for human confirmation).

## Never

- add a number, year, sample size, reference or DOI that is not in the material;
- translate or paraphrase inside `quote`;
- write 证明 / 导致 / proves / causes for grade C or D, or 普遍 / 公认 / consensus from one source.
