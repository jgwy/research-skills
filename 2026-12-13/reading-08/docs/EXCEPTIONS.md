# Exception handling: tested behaviour

Tested locally with npkit 1.2.1 (synthetic inputs in a temporary directory; commands
`init` then `build`). [M] = measured in that test or in a development run; [code] = by reading the code.

| situation | what the kit does | result.json | evidence |
|---|---|---|---|
| no material file (case.json only) | init notes "no material file besides case.json/task.md" | status `input_error`, reason given, all contract keys present | [M] |
| material.json with no text blocks | note "material files present but no readable text in them: material.json" | `input_error` with that reason | [M] |
| PDF without text layer (image-only page) | detects < 100 chars/page, runs OCR (pdftoppm + tesseract, time-boxed 150 s), records "OCR used"; if still no text -> | `input_error` "no readable source text: PDF ... has almost no text layer" | [M] |
| OCR text present | quotes are matched against OCR text; note warns of recognition errors | normal statuses; note in uncertainties | [code] |
| no network | the kit makes no network calls; metadata only from the material | absent fields null + `not_reported` | [code]; [M] |
| Chinese instruction, English source | statements kept in the source language, `gloss` in Chinese; report headings in Chinese | normal | [M] |
| Chinese source | verbatim matching and offsets work on CJK text; term IRIs get a hash suffix so terms stay distinct | normal | [M] |
| unknown output_contract keys (e.g. nanopublications, provenance, evidence_map, quality_report, export_files, notes) | filled by name: assertions / provenance / evidence list / QC / exports / full result | every key present | [M] |
| conflicting numbers in two places (40 mg vs 45 mg) | two assertions, one per location; agent adds a `conflict` uncertainty naming both ids | `answered`, conflict listed | [M] synthetic |
| quote not in the cited paragraph | `E-QUOTE`, names the paragraph that does contain it | `partial` until fixed | [M] selftest |
| quote cut inside a number (12 from 125) | `E-QUOTE` | `partial` until fixed | [M] selftest |
| number in a statement absent from the source | `E-NUM` | `partial` until fixed | [M] selftest |
| conclusion asked for but not in the material | assertion with `support: not_found`, no evidence | listed under uncertainties as `not_found` | [code] |
| figure-only evidence | caption/text cited, evidence `indirect`, "figure not inspected" | normal | [code] (text-only model assumed) |
| malformed batch JSON | `E-JSON` with the failing line; overwrite that file | `partial` until fixed | [M] |
| model slips in field types (list quote, numeric gloss, list basis, dict uncertainties) | coerced; export wrapped so a valid result.json is always written | valid | [M] |
| run killed mid-way (budget or provider failure) | skeleton at init, partial refresh at every `check` | valid `partial` result with all keys | [M] interrupted runs left valid partial results |
