# Research task

Systematic reviews can count a journal article, its preprint and an index copy more than once. Separate reports may reuse a sample, and one experiment can produce several analyses. The reviewer needs to see the distinct reports, eligible observations, reasons for exclusion and the precise limits of each measurement.

# How to use the work

Start with SKILL.md. For a small register and local text, record both screening stages and each study's findings, limitations and design-specific appraisal once. Run `scripts/review_rows.py` with that draft. It uses the register identifiers, reads the original labelled passages and produces a structured answer, an editable review and two tables. For revision histories and multiple overlapping cohorts, `scripts/cohorts.py` preserves work families and cutoff-specific evidence. The full workflow covers more complex formats and structured searches.

# Observed result and limitations

On a closed historical review, a single 5.3 KB analyst draft produced a seven-record screening log, five distinct reports across years, three eligible experimental datasets and six source passages with original line references. The earlier workflow had required a separate case-specific program to deliver its supporting files. The example measures the amount of material authored for export. It gives no timing guarantee.

In a separate example with six archival versions of three gravitational-wave catalog papers, the cohort ledger identified two observation periods. It separated a revision from 39 to 44 events under changed selection criteria from 35 candidates in the subsequent period. The study relationships still require scientific review. Neither an identifier match nor an excerpt alone can settle every question of independence.
