# Watering frequency, soil moisture and basil growth: a 6-month plan (SYNTHETIC EXAMPLE)

## 1 Background and gap
A small greenhouse pilot found that basil watered every 2 days reached a mean height of 21 cm after 30 days, against 17 cm when watered every 4 days, with 6 pots per group [notes:L1]. The pilot note itself states that soil moisture was not logged [notes:L3], so it cannot say whether moisture or watering frequency drives growth. Two candidate gaps were weighed: whether moisture mediates the effect (testable with sensors in six months) and whether the effect persists beyond 30 days (needs a longer season). This plan takes the first.

## 2 Problem definition
One question, RQ1: does logged soil moisture explain the height difference between the two schedules? It is rejected if adding moisture to the model leaves the watering effect unchanged.

## 3 Objectives
O1 estimates the watering effect on day-30 height with and without moisture as a covariate, using the every-4-days group as control, 12 pots per group. The threshold (the watering coefficient shrinks by at least half) is an assumption for the supervisor to confirm (H1).

| Research question | Objective | Route step / WP | Milestone (month) | Indicator and criterion |
|---|---|---|---|---|
| RQ1 moisture mediation | O1 | WP1 sensors, WP2 trial, WP3 models | MS1 calibrated (M1), MS2 logs complete (M4), MS3 report (M6) | watering coefficient shrinks by >= 50 percent with moisture in the model |

## 4 Technical route
Sensors are installed and calibrated, the growth trial logs height and moisture weekly, and the analysis compares models with and without moisture. Height is measured with a ruler at the same time of day; moisture is read before watering.

## 5 Stage plan
| WP | Content | Months | Output |
|---|---|---|---|
| WP1 | Set-up and sensor calibration | M1–M1 | calibration sheet |
| WP2 | Growth trial | M2–M4 | height and moisture logs |
| WP3 | Analysis and report | M5–M6 | report |

The chain WP1 → WP2 → WP3 is the critical path (6 months).

| Budget item | WP | Units | Basis |
|---|---|---|---|
| Moisture sensors | WP1 | 4 | assumed price, to confirm |
| Pots, soil and seeds | WP2 | 4 | assumed price, to confirm |
| Printing | WP3 | 1 | assumed |
| Total | | 9 | cap 10, 1 unit reserve |

## 6 Risks and fallbacks
| Category | Risk | Trigger | Fallback | Decision month |
|---|---|---|---|---|
| Data | Sensor drift | weekly check off by more than 5 percent | manual gravimetric moisture | M2 |
| Method | Moisture and watering collinear | correlation above 0.9 in month-3 data | add a randomised third watering arm | M3 |
| Schedule | Slow germination | under 80 percent germinated by week 2 | use seedlings | M2 |
| Compliance | Greenhouse rules unknown | no written approval by month 1 | growth chamber | M1 |

## 7 Expected outcomes and assessment
A short report with effect estimates and the raw logs, assessed by re-running the analysis script on the shared data.

## Appendix: human confirmations and material problems
- H1: the 50 percent threshold; H2: greenhouse space for 24 pots; H3: who approves the plan.
- The pilot reports heights but no moisture; this is the gap, not a finding.
