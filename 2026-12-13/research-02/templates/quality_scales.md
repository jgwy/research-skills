# Quality appraisal scales (systematic-review-protocol-kit)

Each included study is scored on the domains of the scale that fits its design. Every domain gets a score
0, 1 or 2 with the anchor below, a short `basis` and evidence ids (`quality:<domain>` rows) or a locator.
`rk_finalize.py` adds the scores, computes the percentage and the grade, and checks the stated `overall`.

| score | anchor (all scales) |
|---|---|
| 2 | the paper reports the item and it is adequate (quote or locator given) |
| 1 | reported but partly adequate (e.g. small n, one site, one seed, partial reporting) |
| 0 | not reported (judgement `unclear`) or reported and inadequate (judgement `high` risk) |

Grade: high >= 75 % of the maximum, moderate 50-74 %, low < 50 %. Effect on synthesis: only high and moderate
studies can make a claim `established` (two or more needed); a claim resting on low studies is `suggestive` at
most; a low study on one side of a conflict is named as a possible explanation.

## P: primary experimental or field study (laboratory, field trial, clinical, controlled comparison)

| domain | 2 = adequate |
|---|---|
| design_control | a concurrent control/comparator, randomised or blocked allocation stated |
| replication | replicates/sites/seeds and n stated and >= 3 |
| measurement | outcome method, instrument and units stated; same method across arms |
| duration_or_scope | duration, range or setting enough for the claim made |
| confounding | key covariates held fixed or reported (dose, baseline, environment) |
| statistics | variance, CI or test reported for the main comparison |
| reporting | all planned outcomes reported, numbers in tables or text, data/code available |
| conflict_of_interest | funding/competing interests stated |

## C: computational or machine-learning experiment

| domain | 2 = adequate |
|---|---|
| baselines | fair baselines tuned with the same budget; comparison is controlled |
| datasets | several datasets or settings; splits stated |
| seeds_variance | repeated runs/seeds with spread reported |
| metric_definition | metric defined (e.g. how an error metric is aggregated), computed the same way for all arms |
| ablation | the factor of interest is varied in isolation (ablation or sweep) |
| reproducibility | hyperparameters, code or checkpoints available |
| claim_scope | conclusions limited to the tested architectures/datasets |

## R: review, meta-analysis or synthesis

| domain | 2 = adequate |
|---|---|
| protocol | registered or stated protocol and question |
| search | databases, strings and dates reported |
| selection | criteria and two-reviewer screening reported |
| risk_of_bias | included studies appraised with a named tool |
| synthesis_method | pooling model, heterogeneity and sensitivity analyses stated |
| publication_bias | assessed (funnel plot, test) |

## O: observational or modelling study

| domain | 2 = adequate |
|---|---|
| sample | population/data source and size stated |
| exposure_outcome | exposure and outcome defined and measured independently |
| confounding | adjustment for main confounders |
| validation | model validated against independent data |
| sensitivity | sensitivity or uncertainty analysis |
| reporting | numbers and limitations stated |

Adapt a domain only with a stated reason in `tool` (e.g. "C scale; seeds_variance not applicable: single
deterministic run reported as such").
