# Method

The skill addresses one sub-problem of Results & Discussion writing: **every number and every claim must be checkable**
(读得准, 说得住, 核得了), and the boundary between Results and Discussion must hold (分得清). A draft written without
checks often rounds or invents numbers, confuses SD and SEM, writes non-significant contrasts as effects, turns
correlations into causes, interprets inside Results, cites literature that is not in the material and writes generic
limitations. The skill moves the bookkeeping into deterministic scripts and leaves the prose to the model.

## Pipeline
1. **Source-locked fact base** (`rd_init.py`). Every file is converted to text units with a locator (material.json
   paragraph id such as `X01-P032`, PDF page/block, table row, case.json field). Every number becomes a fact
   (`F00001`...) with raw form, value, decimals, unit, kind (p, n, CI, spread, statistic, percent) and context.
   Captions are parsed for error-bar meaning (SD / SEM / CI / undefined), n, tests and significance markers; gaps
   (undefined error bars, no n, no test) are listed. Raw tables with a grouping column are re-summarised
   (`rd_stats.py`: n, missing, mean, SD, SEM, median, range, difference and % change vs the first group, one-way
   ANOVA F, Kruskal-Wallis H with tie correction, Pearson r between numeric columns); a reported mean difference,
   F, H or r that disagrees with the recomputation beyond rounding (and 1 %) becomes a CONFLICT for the author. For vector PDF
   charts, `rd_figvec.py` calibrates the y axis from tick labels and reads bar tops and error-bar ends (approximate).
1b. **Source-consistency scan** (`rd_consistency.py`, stdlib). Before any writing, the materials are checked
   against themselves: the figures/tables in scope (named by the instruction or the supplied files); in-scope
   figures with no caption (only a body sentence such as "Fig N shows ..." cites them); listed files that are
   absent; impossible statistics (p outside [0, 1], |r| > 1, negative SD); a (t, p) pair that another place prints
   with t and p exchanged (abstract vs table); several stated sample sizes (enrolled vs analysed); and identical
   value strings printed for two different table rows. Each becomes a CHECK item at the top of the digest and the
   first entries of the human-confirmation list, and the text must handle it in one plain clause.
2. **Findings ledger with evidence tiers** (`rd_ledger.py`). The agent lists findings with test, p/CI, error bar and
   fact ids. The script assigns a tier from p/CI and design (SIG-EXP, SIG-OBS, NS, NO-TEST, FIG-ONLY, DESCR) and
   emits allowed and banned wording per finding (`wording_guide.md`), checks that each value text matches its fact,
   that discussion literature exists in the reference list and that limitations cover >= 2 specific categories.
3. **Anchored drafting.** Sections are written with `[[id]]` anchors; anchors tie sentences to findings, discussion
   points, limitations or facts.
4. **Audit** (`rd_check.py`). Per sentence: numbers are masked for figure labels, citations, gene/protein names (IL-6),
   years and ordinals (integers 0-10 found nowhere are only counted), then matched to the anchored finding's facts first and to the whole fact base second
   (rounding to the draft's precision; percent-aware: "83%" matches only percent facts, % changes or fractions).
   Unmatched numbers are tested as differences/ratios/% changes of anchored values (W-NUM-DERIVED) or reported as
   E-NUM-UNTRACED. Claim checks use the tiers: E-SIG-UNSUPPORTED, E-NS-AS-EFFECT, E-CAUSAL-ASSOC, W-TREND.
   Section checks: W-RESULTS-INTERP / -CAUSAL / -CITE, W-DISC-UNANCHORED, W-SPECULATION (mechanism without hedge),
   W-OVERCLAIM. Coverage: W-FIG-MISSING, W-NEG-MISSING, W-FINDING-UNUSED. Citations: E-CITE-UNKNOWN.
   Error bars: W-ERRBAR. Limitations: W-LIMITS.
5. **Finalise** (`rd_finalize.py`). Removes anchors; builds the evidence map (sentence -> finding -> fact locator ->
   verbatim quote, each quote verified as a substring of its source unit after whitespace normalisation; only facts
   whose value appears in the sentence are listed); a change log with recorded edits, a sentence-level diff
   against any supplied draft, audit history (first -> last), human-confirmation items, gaps and open issues;
   constraint checks parsed from the instruction (sections, language, length ranges); DOCX/PDF/PNG rendering;
   and `result.json` mapped onto whatever `output_contract` keys the case declares.

## What the skill adds
- Numbers are looked up, not trusted: numbers in the final text are matched to located source values or to simple
  computations (integers 0-10 and masked labels exempt), and the trace is shipped (evidence map, preserved_facts).
- Mean differences, F, H and r are recomputed from raw tables, so a printout/raw-data conflict in them is surfaced.
- Internal inconsistencies of the source (impossible P values, t/p swapped between abstract and table, enrolled vs
  analysed n, duplicated table rows, missing captions) are detected deterministically and handled in the text.
- Claim strength is computed from the evidence (tier -> wording table) rather than left to style.
- Negative results, figures never mentioned and missing limitations are detected by coverage checks.
- Approximate bar values from vector PDF charts give access to figure data without reading images, labelled as approximate.

## Checking the checker
`examples/minimal/` is a known-good input for the audit: its README lists the expected counts. When a rule in
`rd_check.py` is changed, rerun it there and on a copy with a seeded error (a changed number, a non-significant result
written as an effect, a causal verb for an association) and check that only the seeded sentence is flagged.

## Known limits
See `docs/USAGE.md` (Limits). The audit is lexical: it catches the listed failure patterns, not every possible
misstatement, and a human reader should still read the evidence map. Validation:
`docs/EVIDENCE.md`.
