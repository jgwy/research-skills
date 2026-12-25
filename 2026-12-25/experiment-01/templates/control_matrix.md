# Confounder-to-Control Derivation Matrix (Reusable Checklist)

Use this checklist when translating a research hypothesis into executable, costed controls. Every control must appear as a real run with a count in `steps` and `model_final.json`.

| Control type | What confounder it rules out | Typical implementation | Required count check |
|---|---|---|---|
| Blank / reagent-only | Background signal, contamination, baseline drift, buffer/matrix interference | Full workflow without test analyte or sample | >= 1 per batch/plate |
| Negative / untreated | Spontaneous change or false positives without perturbation | Untreated baseline unit under identical handling | Matched to test arm batches |
| Vehicle / mock / sham | Solvent, carrier, delivery vector, mechanical handling, or sham-operation effect | Same carrier/mock procedure minus active factor | Matched to test arm |
| Process-matched comparator | Thermal, storage, annealing, freeze-thaw, session, or operator difference | Exact same preparation/conditioning steps as test arm except the variable tested | Same batch/session blocking |
| Positive / reference | Assay/instrument failure, insensitivity, false negatives, calibration drift | Known active standard, validated reference material, or baseline model | >= 1 per run/session |
| Dose / level gradient | Non-monotonicity, saturation, hook effect, uncalibrated range | >= 3 levels spanning the finite allowed domain | Within instrument linear range |
| Randomization & blinding | Order effects, plate edge effects, drift, confirmation bias | Seeded randomized run order / blinded scoring or analysis | Document seed & allocation rule |

## Common pitfalls to catch in candidate plans (V1/V2/V3)

1. **Blank-only design**: Rules out instrument offset but NOT assay failure (missing positive control) or carrier/process artifacts.
2. **Pseudoreplication**: 3 technical readings from 1 synthesis batch or 1 culture plate != 3 independent replicates. Block/test on independent units.
3. **Unmatched processing**: Test arm is calcined/incubated/filtered/frozen while comparator skips that step -> add a process-matched comparator or mark as confounding blocker.
4. **Control omitted from budget/schedule**: Prose says "every batch includes a control" while cost/hours ledger omits those runs -> encode every control run explicitly in `uses` and `steps`.
5. **Statistical test mismatch**: Using unpaired Welch t-test on batch-paired data, or omitting multiple-comparison adjustment (Bonferroni/Dunnett) when comparing >= 2 arms to one control.
