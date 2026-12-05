# C03  — summary

- Mode: maintain; subfield: Descriptive statistics for scientific reports; target 7 terms.
- Collected: 7; pending: 1; evidence records: 15; independent works cited: 2.
- Network: not used (offline materials only). Model: none (re-compilation of an archived worksheet).

Processed 7 scope keys. Recorded 1 legacy redirects. Every accepted pair has an English and Chinese passage locator.

## Collected terms

| ID | 中文 | English | 使用边界 | 证据 |
|---|---|---|---|---|
| T01 | 算术平均数 | arithmetic mean | Use for numerical observations with equal weights. An extreme value can shift the result sharply. | EV-T01-01, EV-T01-02 |
| T02 | 中位数 | median | For even-sized ordinal categories without an arithmetic midpoint, specify a lower or upper convention. | EV-T02-01, EV-T02-02 |
| T03 | 众数 | mode | Ties can produce several modes. A continuous density peak is a separate application. | EV-T03-01, EV-T03-02, EV-T03-03 |
| T04 | 样本方差 | sample variance | Requires at least two observations. The divisor distinguishes this statistic from population variance. | EV-T04-01, EV-T04-02 |
| T05 | 总体方差 | population variance | Use divisor N for the population described. Label the sampling frame explicitly. | EV-T05-01, EV-T05-02 |
| T06 | 样本标准差 | sample standard deviation | Report in the units measured. A sample standard error estimates uncertainty of a statistic and answers a different question. | EV-T06-01, EV-T06-02 |
| T07 | 总体标准差 | population standard deviation | Use for a described population. The squared deviations use the population divisor. | EV-T07-01, EV-T07-02 |

## Pending

- T10 中位数绝对偏差/median absolute deviation: Missing a passage for the proposed concept in the frozen corpus. Obtain a definition and a bilingual usage locator.

## Changes

- CH-01 revise T01: The same version and operation statistics.mean pair both language editions. Their shared work counts once.
- CH-02 revise T02 (requests CR-01): The same version and operation statistics.median pair both language editions. Their shared work counts once.
- CH-03 revise T03: The same version and operation statistics.mode pair both language editions. Their shared work counts once.
- CH-04 revise T04 (requests CR-02): The same version and operation statistics.variance pair both language editions. Their shared work counts once. The legacy Chinese form 总体方差 used a different sampling frame.
- CH-05 revise T05: The same version and operation statistics.pvariance pair both language editions. Their shared work counts once.
- CH-06 revise T06: The same version and operation statistics.stdev pair both language editions. Their shared work counts once.
- CH-07 add T07 (requests CR-03): The same version and operation statistics.pstdev pair both language editions. Their shared work counts once.
- CH-08 move_to_pending T10 (requests CR-04): Missing a passage for the proposed concept in the frozen corpus. Obtain a definition and a bilingual usage locator.
- CH-09 merge T09 -> T02 (requests CR-01): Same bilingual labels after case-folding and same concept at statistics.median.

## Requests

- CR-01 [done]: T09 (Median) duplicates T02 (median) after case-folding and the same statistics.median operation; merged into T02, the earliest stable ID, with a redirect.
- CR-02 [done]: T04 carried the population label 总体方差 for the sample statistic; relabelled 样本方差 / sample variance from the statistics.variance entries in both editions.
- CR-03 [done]: Population standard deviation added as T07 from the statistics.pstdev entries in both language editions.
- CR-04 [not_done]: The frozen corpus has no passage on a median-based deviation scale; T10 stays pending. Needed: a definition passage and a bilingual usage locator.

## Limitations and unfinished parts

- Coverage is restricted to supplied excerpts for Descriptive statistics for scientific reports. Language editions of one work supply parallel usage.
- Re-compiled offline with scripts/build.py from the archived decision worksheet of the previous release (no model call in this compilation). The request_answers were written by the maintainer (actor=human) from that worksheet.
