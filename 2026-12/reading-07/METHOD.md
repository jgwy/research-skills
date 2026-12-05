# Method notes: rule priority, conflict handling, dirty-data catalogue

## Pipeline order (= rule priority; a lower id never waits for a higher one)
1. Discovery: every list-of-records in case.json, every CSV/TSV/JSON/JSONL/XLSX file next to it; identical tables are
   read once. Documents (PDF, text, Markdown) are kept for source location. Each table gets an id T1..Tn.
2. Fields (R10-R13): header -> canonical field by synonym, then by token; a second column claiming a field becomes a
   context column and is listed as a collision. Unmatched columns are kept as condition context (they take part in
   the duplicate key, so an unknown column can only prevent a merge, never cause one). Label-like columns (ids,
   tools, notes, organiser labels) are provenance and never part of the key.
3. Numbers (R20-R28): missing tokens -> empty; below-detection tokens -> censored; locale (per row > per source >
   global > inferred); ambiguous separators go to review with both readings; ranges keep both ends, no midpoint.
4. Units (R30-R34): dimensional analysis on SI base exponents plus tags for mass/atom/volume/mole fractions and angle.
   Conversion only when dimensions match exactly; affine scales (°C, °F) only as standalone units; result rounded to
   the input's significant figures (unrounded value logged). Target unit: case rule > most frequent unit.
5. Names (R40-R42): normalised keys merge spelling variants; synonym seeds, case-stated synonyms and aliases the
   paper itself defines ("Long name (ABBR)") merge with a recorded basis; everything else similar is a suggestion.
6. Bounds (R60-R61), then duplicates (R50-R54), then source location (R70-R71).

## Duplicate vs repeat vs conflict (decision table)
| same source | same material+property | condition columns | value | decision |
|---|---|---|---|---|
| yes | yes | equal (unit-aware) and location equal | equal after normalisation | R50 duplicate record: merge for statistics |
| yes | yes | equal | different | R52 conflict: keep both, attach document check |
| yes | yes | equal | equal only at coarser precision / one missing / unit unknown | R53 candidate |
| yes | yes | one side missing a condition or a different location | equal | R53 candidate |
| any | yes | different | any | R54 repeat measurement: separate rows |
| no | yes | any | any | separate rows (different study) |

"Literal conversion cannot adjudicate science": two values that disagree are never averaged, picked or corrected
by the tool; the document check only reports which literal appears on which page.

## Rule vs human boundary
Automatic = reversible, logged, and fully determined by the input text plus a stated rule (locale, unit table,
stated synonym). Human = anything that needs knowledge outside the row (whether two names are one species, which of
two values is right, whether ppm means mg/L for this matrix, what an unknown unit means).

## Dirty-data catalogue (transferable)
| dirt | example | handled by |
|---|---|---|
| decimal comma / thousands point | `1.234,5`, `0,57` | R22 (+R23 when ambiguous) |
| ambiguous thousands | `2,750` | R23 review |
| scientific notation variants | `4.7×10^-5`, `4.7 x 10-5`, `4.7E-5` | R24 |
| ranges, qualifiers, ± | `40–65`, `<0.5`, `~300`, `5.2 ± 0.3`, `5.23(4)` | R25-R27 |
| censored bounds | `> 150`, `< LOQ` with the limit stated in Methods | R26/R21: bound column, no point value, out of point statistics |
| 'n.d.' meaning | not detected vs not determined | R21 reads the row's paper; label + review |
| number next to another unit | `365` (row in mg/L) matching `365 nm` in Methods | R70 collision -> located_ambiguous |
| unit inside value or header | `25 °C`, `Density (g/cm3)` | R11, R12 |
| unit spelling | `kJ mol-1`, `kJ/mol`, `kJ mol⁻¹`, `mg/l` | R30 |
| prefix/compound units | `mS cm-1` vs `S/m`, `J g-1` vs `kJ/kg` | R31 |
| incompatible bases | wt% vs at%, ppm vs mg/L | R33 review |
| mojibake | `Î¼m`, `Â°C` | R00 |
| missing / not detected | `N/A`, `-`, `n.d.`, `<LOD` | R20, R21 |
| name variants | `pmma`/`PMMA`, `copper`/`Cu`, `Tg` | R40, R41 |
| ion / oxidation state | `Fe(III)` vs `Fe` | R42 review |
| same value from two tools | different column names | R10 + R50 |
| value typo | `34.7` vs `3.47` | R52 + document check, R61 |

## Maintenance
Version 1.2.0 (clean.py 3.2.1: row-identity detection, gaps listed for review, built-in verification A1-A7 / B1-B6; 3.2.x adds line-level evidence matching, n.d. meaning from the paper, censored values as bounds (stated LOQ/LOD used), alias-read units, censored and empty rows held out of statistics). Add units/synonyms/fields in `resources/*.json` (each file states its format). New rules: implement
in `scripts/clean.py`, add the id with applies/escalates text to `resources/rules.json`; `check_output.py` fails on
an undocumented rule id. Re-run the example (`examples/README.md`) after any change and compare the printed digest.
