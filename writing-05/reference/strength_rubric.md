# Evidence strength rubric and wording rules (v1.0)

Every claim in `ledger.json` carries three independent labels. Keep them separate: a claim can be fully
*supported* by the text and still be *weak* evidence.

## 1. source_role: what kind of statement the source makes

| source_role | meaning | typical location |
|---|---|---|
| `own_result` | measured or observed by the source's authors in this study | Results, tables, figure captions |
| `method` | how the study was done (materials, n, conditions, tests) | Methods |
| `author_interpretation` | the authors' explanation, mechanism, speculation, implication | Discussion, Conclusion, Abstract |
| `secondary_citation` | the source reports someone else's finding ("X was shown [12]") | Introduction, Discussion with inline refs |
| `background` | general statement without data or citation | Introduction |
| `metadata` | title, authors, year, journal, DOI, funding | front matter, reference list |
| `derived` | a number computed by you from source numbers (give `derivation`) | - |
| `planned` | proposed / future work, not a finding | Discussion "future work", or your own plan |

A `secondary_citation` must be written as second-hand ("据 Smith 等引述，……[C4]" / "as cited by ...") and is never
stronger than C, because the primary paper was not read. Its bibliographic data come from the source's reference list
and are marked unverified.

## 2. support: does the quoted text carry the claim as worded?

| support | rule |
|---|---|
| `supported` | the quote states the claim with the same direction, magnitude, scope and conditions |
| `partial` | the quote supports a narrower or weaker version (fewer conditions, one sample group, qualitative only): reword the claim down or say which part is unsupported |
| `conflicting` | another block (or another source) says something incompatible: keep both quotes, explain in `conflict_note` |
| `not_supported` | the source contradicts the claim or says something different |
| `not_found` | nothing in the material addresses it (a gap; never fill it from memory) |

Typical partial cases: abstract states a general effect but the table shows it in one subgroup only; the claim
drops the test condition (temperature, dose, population); the claim says "all" where the source tested
three samples.

## 3. strength: how strong is the evidence behind the claim

| grade | criteria (all that apply) | allowed wording (en) | allowed wording (zh) |
|---|---|---|---|
| **A** strong | own quantitative result with replication (n >= 3 per group or repeated runs) **and** a statistical test, CI or SD reported; or several independent sources agree | shows, found, X was higher than Y (with the number and condition) | 结果显示、测得、X 高于 Y（附数值与条件） |
| **B** moderate | own result but limited: small n, no statistical test, single condition / material / site, one study only | in this study / under the tested conditions, X was observed; was associated with | 在该研究的试验条件下观察到、与……相关 |
| **C** weak | author interpretation or proposed mechanism; qualitative observation; secondary citation; abstract-only claim not found in the body; extrapolation beyond tested range | suggests, may, the authors propose, is consistent with | 提示、可能、作者推测、与……一致 |
| **D** insufficient | not found, contradicted, or only in unreadable / unavailable material | do not assert; list as a gap or human-confirmation item | 不作断言；列为材料缺口或待人工确认 |

Grade by the weakest link: a number from a table with n = 3 and no test is B, not A. Correlational designs are never
written causally regardless of grade; controlled single-factor experiments may use causal wording only for the
manipulated factor and only within the tested conditions.

## 4. Mandatory wording checks (enforced by `evidence_kit.py check`)

1. Grade C/D claims may not use strong or causal verbs (`prove`, `demonstrate`, `cause`, `导致`, `证明` ...).
2. Generalising words (`widely`, `consensus`, `普遍`, `公认` ...) need evidence from more than one source.
3. Every number in a claim must appear in that claim's cited block(s); derived numbers need `derivation`.
4. A sentence that cites a `not_supported` / `not_found` claim must say so (未报告 / 待确认 / not reported ...).
5. Each factual sentence in the manuscript carries at least one `[Cn]` tag.

## 5. Quote rules

- Copy the minimal verbatim span (one sentence or a table row) that carries the claim; keep the source language.
- `source_id` is the block id exactly as printed in `sources.md` (e.g. `S1-P012`).
- `locator` adds what the id does not say: table row/column, figure panel, sentence number.
- Paraphrases are rejected by the checker; whitespace, hyphen, quote-mark and case differences are tolerated.
