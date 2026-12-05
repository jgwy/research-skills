# Known failure modes and fixes

| failure mode | fix |
|---|---|
| run ends before a result exists | skeleton result.json at init, partial refresh at every check, time warnings |
| time spent re-verifying after build | build writes README and reproducibility files itself; SKILL.md forbids own verification scripts |
| table values missing | PDF table pages indexed as quotable layout blocks (`layout P`); table values with their statistics, including null rows, can be quoted row by row |
| lint warnings read as content problems | uncertainties hold content issues only; lint goes to qc_report.json |
| assertions hidden behind counts and file paths | `result.assertions` lists every assertion inline (statement, triple, quote + locator, confidence) |
| quote cut inside a number accepted as verbatim | number-boundary check -> E-QUOTE (seeded fault) |
| Chinese subject/object terms collapsed to one IRI | slug + SHA-1 suffix |
| build crashed on field type slips | coercion + fallback result.json |
| heuristic false positives (May as month, "note" as negation, parallel subgroup results as duplicates, CI "95") | whole-word cues, month filter, duplicates need equal numbers, CI ignored |
| long tool output pruned; CJK pages larger in bytes | byte-bounded pages (7000 bytes) |
| one large JSON write reaches the response cap | batches of <= 10 assertions per file; later files replace same ids |
