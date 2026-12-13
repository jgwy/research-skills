# Academic translation conventions (EN <-> ZH)

Use these unless the case instruction or a supplied style/glossary says otherwise (the case always wins).

## Both directions

- Faithful and complete: every sentence, heading, caption, table cell and footnote. No summary, no added
  explanation in the text (put explanations in `%% note:`).
- Facts are invariant: numbers, ranges (15–20%), signs, units, statistics (p, n, t, F, R², CI), citation markers,
  formulas, gene/protein/species names, chemical formulas, sample ids, software and instrument names.
- Claim strength is invariant: keep hedges, negations, modality (can/may/must), and the difference between
  association and causation. "significant" means statistical significance only when the source says so.
- Give each distinct scientific concept a consistent rendering across headings, captions and body text. Use a complete noun phrase when a shorter term has multiple meanings.
- Keep sentence boundaries where possible; merging two short units is allowed with `=`, splitting is not.

## English -> Chinese

- Punctuation: full-width （），、；：。“” in Chinese text; keep half-width inside numbers, formulas, citations
  ([1–5]), units and Latin names.
- Spacing: no spaces between Chinese characters and numbers is acceptable; keep a space between a number and a
  Latin unit symbol when the source has one (6 kJ). ℃ or °C both accepted; keep what the journal style needs.
- Figures/tables: Fig 1 -> 图1, Table 2 -> 表2, Eq. (3) -> 式(3), Supplementary Fig S1 -> 补充图S1.
- Acronyms: first occurrence 全称（ACR）, later the acronym or the Chinese term consistently.
- Author-year citations keep Latin names: Olsen等（2019）; "et al." -> 等.
- Verbs: avoid upgrading "rise sharply" to 显著 (reads as statistically significant); use 大幅/明显.
- "we" in methods: 我们 or impersonal 本文/本研究, consistently.
- Latin species and gene names stay in Latin (italic in the docx when formatting allows).

## Chinese -> English

- Methods and results in past tense; established facts in present tense.
- Articles and plurals made explicit; avoid Chinglish calques (进行研究 -> studied, not "carried out research on").
- Units with SI spacing (5 mm, 37 °C), % without space (8%), thousands with commas (3,480).
- 万/亿: 150万 -> 1.5 million; 3亿 -> 300 million. Check every conversion (the checker compares values).
- 显著: confirm statistical meaning before writing "significant" (the checker asks for confirmation).
- Chinese names: family name first as in the source citation style; keep pinyin as given.

## Post-editing and revision

- Change only what is wrong or unclear; every change carries `%% reason:` (accuracy, terminology, fluency,
  style, fact error in draft). Preferential rewrites without a reason are not made.
- A suspected error in the source itself is not corrected silently: translate faithfully and add a note.

## Two measurements with a shared term

The term bank suggests 电导率 for *conductivity*. In a paper on heat and charge transport, locking the isolated word can mislabel a heat measurement. The glossary matches longer phrases first. For the following example, paste these tab-separated entries into the usual glossary step.

```text
thermal conductivity	热导率	heat transport
electrical conductivity	电导率	charge transport
```

**Source**

> At 300 K, the film had a thermal conductivity of 16 W/(m·K) [8] and an electrical conductivity of 520 S/m [11].

**Translation with the clauses reversed**

> 在 300 K 下，该薄膜的电导率为 520 S/m [11]，热导率为 16 W/(m·K) [8]。

Read each translated clause back against the same source unit. The condition of 300 K applies to both values.

| Property | Chinese term | Value and unit | Reference |
| --- | --- | --- | --- |
| Heat transport | 热导率 | 16 W/(m·K) | [8] |
| Charge transport | 电导率 | 520 S/m | [11] |

Both translated terms can appear in a sentence even when their values have traded places. Check each row as a whole, especially after reordering clauses. For a later caption headed only *Conductivity*, use its units and axis labels to resolve the sense. If those are missing and the surrounding text leaves both interpretations open, flag that caption with a unit-level note for the editor.

The film, measurements and citation numbers are illustrative.
