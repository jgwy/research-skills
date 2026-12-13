# Statistical comparisons with an inspectable denominator

## The task

A conclusion about a group difference depends on the independent unit, the comparison family and the amount of information in each group. Repeated readings from one specimen, unequal variances or post-hoc choices can change how a reader interprets an effect.

## Using the work

Provide a table with the outcome, group or pair identifiers, units and the research question. Start with `python3 scripts/da.py start` and profile the observations. Use `scripts/da.py compare` with its sensitivity option for a group comparison, or the paired workflow for linked units. Review group counts, effect sizes, intervals and the multiplicity adjustment in the exported tables before writing the scientific interpretation. The finalizer places the analysis record and artifact manifest next to the requested result. The design still determines whether an inferential comparison is warranted.

## Observed effect

In a four-case development comparison, the selected toolkit averaged 39.22/40 on results, compared with 37.56 for its predecessor and 33.31 for an unassisted agent. Two of seven unassisted runs reached the time limit. One test case had informed the revision, so the pooled result includes development evidence. The December platform result was 68.00/100. [Platform result 146195](https://play.bohrium.com/api/attempts/146195)

## Independent measurement units

When several readings belong to the same independent unit, define that unit with `compare --unit-id FIELD` and repeat the option for a composite key. Every included unit contributes one within-unit mean; the unit ledger traces it back to every original data row. A unit assigned to multiple groups requires a paired or repeated-measures treatment. This equal-unit estimand is appropriate only when the research question concerns the average independent unit; a station-weighted marginal mean answers a different question.

For a real earthquake archive with 182 station records, a contrast specified per earthquake obtained independent group sizes 13 and 10 rather than 80 and 102 station readings. The group means changed from 0.1254 and 0.1769 to 0.1069 and 0.1667 g. These figures describe two weighting schemes; neither establishes a causal effect of magnitude. These measurements are from a matched practical exercise; the revised release has no official score.
