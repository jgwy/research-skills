# Literature data cleaning and standardisation (文献数据清洗与标准化)

**Start here.** Read this whole file before any other tool call on the case, then follow its steps in order with the bundled scripts; do not hand-build the deliverables or write your own generator scripts.

A deterministic rule engine (`scripts/clean.py`, stdlib Python) plus a short agent procedure. The engine does the
mechanical work identically on every run; you (the agent) supply only what needs reading: which table is the data,
which column means what, the number-locale and target-unit rules stated by the case, and synonyms the paper
itself defines. Nothing that needs scientific judgement is applied automatically: it goes to the review queue.

## Limits and censoring

A reported detection or quantification limit belongs to the analyte, channel, matrix or method that states it. The cleaner checks compatible source clauses before assigning a bound, converts a documented limit into the reporting unit, and records the passage in the change log. Different compatible bounds, ambiguous multi-limit clauses and unsupported identities remain open in the review queue. Use the original case's scope and own document; arithmetic tables must keep censored observations apart from point estimates. A standard uncertainty scales by the slope of the unit conversion.

## Operating limits (read first)

- Work alone: **no subagents, no web search, no network**. Do not open the scripts (they are long and fully described here); run them. The case files and the paper are the only evidence.
- Budget: aim for <= 25 tool calls; keep every reply short (no long prose, never paste whole tables into a reply).
  Tool output over 8 KB is truncated: use `head`, `cut`, `grep` on the CSV files instead of `cat`.
- `clean.py inspect` writes a skeleton `/app/output/result.json` at once; every `clean.py run` rewrites a complete one.
  If you run out of budget, the last run's result is the answer.

## Procedure

1. **Inspect** (one call):
   `python3 /skills/weekly-skill/scripts/clean.py inspect`
   It lists the contract keys, the task instruction, every rule-like text field in case.json, documents (PDF/text),
   and every table found (case.json lists, CSV/TSV/JSON/JSONL/XLSX files) with the proposed column mapping and the
   value counts of label columns (organiser row identities show up here).
   It writes `/app/work/config.auto.json`.
2. **Read the rules the case states** (task_instruction, number/unit/identity rule fields, and if needed the paper:
   `pdftotext -layout /input/<paper>.pdf - | grep -n -i "<term>" | head`). Do not read the whole paper.
3. **Write `/app/work/config.json`** = config.auto.json plus only what the case supports (all keys optional):

   | key | when to set | example |
   |---|---|---|
   | `record_tables` | which tables are data rows (not rule tables, not file lists) | `["T2","T3"]` |
   | `field_map.<T>` | a column is mis-mapped; condition columns of different tables must carry the same name (`context:<name>`; common ones like T/temp/rate are renamed automatically) - check the inspect output | `{"obs_val":"value","Tmeas":"context:temperature"}` |
   | `decimal` / `decimal_by_source` / `locale_map` | the case states a number-locale rule (global / per source label / per locale-column value) | `{"P2": ","}` |
   | `target_units` | the case names standard units (else the most frequent unit per property is used) | `{"band gap":"eV"}` |
   | `unit_aliases` | only a *spelling* of a unit the engine did not recognise (same quantity); listed for confirmation (R35); rows read this way stay out of statistics until a human confirms (R55), and a row the case labels as an unknown unit is never resolved by alias alone | `{"kJ/moll":"kJ/mol"}` |
   | `assumed_equivalences` | the case/paper context justifies equating two bases (e.g. ppm in a dilute solution); applied with the basis and listed (R37) | `{"ppm":{"equals":"mg/L","factor":1,"basis":"aqueous samples, density 1 kg/L"}}` |
   | `material_synonyms`, `property_synonyms` + `synonym_basis` | the paper or case says two names are the same thing; give the basis | `{"copper":"Cu"}`, `{"copper":"case.json synonym note"}` |
   | `context_synonyms` | condition values the case/paper equates (solvent names, method spellings, the same method named in another language by a second source); without it, rows from two sources never share a duplicate key | `{"Acetonitril":"acetonitrile"}` |
   | `default_source_id`, `default_location` | the case names the paper/table for rows that lack it | `"10.x/y"`, `"Table S5"` |
   | `wide_columns.<T>` | wide table: list only the outcome columns; conditions stay context | `["Conversion (%)","ee (%)"]` |
   | `source_map` | source labels need a DOI or document that inspect did not find | `{"S1":{"doi":"10.x/y","document":"/input/p1.pdf"}}` |
   | `bounds` | the case gives allowed ranges | `{"yield":[0,100]}` |
   | `missing_tokens` | extra missing markers the case uses | `["--"]` |

   Never put a corrected number into the config or the data: values are only ever parsed and converted.
   Never use config to settle a scientific question: an alias that bridges dimensions (ppm -> mg/L, wt% -> at%) is
   rejected by the engine (R35) and stays in review; state such an assumption in `assumed_equivalences` with its basis
   (only when the case or paper supports it, e.g. aqueous samples for ppm -> mg/L), otherwise leave it in review. Every synonym
   you add needs a `synonym_basis` entry (paper page or case text); it is applied and still listed for confirmation
   (R45). Aliases the paper itself defines are found automatically - do not add them.
4. **Run**: `python3 /skills/weekly-skill/scripts/clean.py run` (reads `/app/work/config.json`). It prints one summary
   line, review counts per rule and the target units. Check `head -20 /app/output/review_queue.csv`. If the mapping
   or a stated rule was wrong, fix config.json and run again (at most two re-runs).
5. **Answer what the instruction asks** that the tables do not already show (e.g. a specific question, a count, a
   recommendation). Write `/app/work/agent_notes.json` (all keys optional):
   ```json
   {"answers": {"<question or item>": "<answer citing row_ids, rule ids and paper page>"},
    "extra_claims": [{"kind": "...", "statement": "...", "evidence": "...", "source_id": "...", "location": "..."}],
    "extra_uncertainties": [{"id": "A1", "issue": "...", "rows": ["..."], "action": "..."}],
    "contract_fields": {"<contract key not auto-filled>": "<value>"},
    "status": "answered|partial|insufficient_evidence|input_error", "status_reason": "..."}
   ```
   Three paper checks belong in `extra_uncertainties` (one short item each, with page; never edit the rows):
   - **adjudication**: for each R52 conflict and each R60 out-of-range row, the review item quotes the paper line;
     say which value the paper prints (e.g. a slipped decimal or prefix) and that a human confirms the fix;
   - **coverage gap**: a value the paper's data table prints that no extraction row carries (e.g. one compound's
     column cell never extracted) - name the table cell, do not add a row;
   - **identity**: names that differ by salt, hydrate, ion or stereo form (`X HCl`, `X·H2O`, `X sodium`) are never
     merged by the tool; quote the paper sentence if it equates them, otherwise ask for confirmation.
   Then run `clean.py run` once more to merge the notes.
6. **Self-check**: `python3 /skills/weekly-skill/scripts/check_output.py` must print `RESULT PASS`; fix any FAIL.
7. Final reply: 5-10 lines (rows in/out, duplicates merged, conflicts and review items, acceptance checks passed,
   literal-pass differences B1-B6, files, status). Cite rows by the case's own row identity (the engine maps an
   id-like column automatically; if `inspect` shows `row_id` under "not found", map that column in `field_map`).

Status: `answered` = every row processed and every unresolved item listed; `partial` = some table could not be read
or a stated rule could not be applied (say which); `input_error` = no data rows; `insufficient_evidence` = the
question needs material that is not provided.

## What the engine does (rule ids are in `resources/rules.json`, each with applies-when and escalates-when)

| stage | automatic (logged in change_log.csv) | never automatic (review_queue.csv) |
|---|---|---|
| encoding/text | R00 mojibake repair (`Î¼m` -> `μm`), R01 NFKC/whitespace | R00 repair that would change digits |
| fields | R10 synonym mapping (resources/field_map.json), R11 unit from header `(unit)`, R12 unit split from the value cell | R13 unit column vs value-cell/header unit disagree |
| numbers | R20 missing tokens -> empty (never imputed; each gap is listed for a human with the paper line naming that material), R21 n.d./<LOD kept censored (for `n.d.` the row's own paper decides 'not detected' vs 'not determined'; the label and a review item say which), R22 decimal comma/thousands, R24 `4.7×10^-5`, R25 ranges -> min/max (no midpoint), R26 `<`,`~` qualifiers (a `>`/`<` value is a bound: it goes to value_min/value_max, the point value stays empty and the row is held out of point statistics; `< LOQ`/`< LOD` gets the limit only when the row's paper states it, with the sentence logged), R27 `±`/`5.23(4)` | R23 ambiguous `3,250`, R28 unparseable |
| units | R30 spelling, R31 conversion with factor/offset formula, rounded to the input's significant figures, unrounded value in the log, R36 missing unit recovered from a `Property (unit)` header in the row's own paper, R37 stated equivalence (ppm = mg/L) with basis | R32 unknown unit, R33 dimension mismatch (wt% vs at%, ppm vs mg/L), R34 missing unit |
| names | R40 case/space/hyphen/subscript variants, R41 synonym table or an alias the paper defines (`Long name (ABBR)`), R44 condition-value synonyms | R42 similar spelling, ion/oxidation-state variants, parenthetical aliases not in the paper |
| duplicates | R50 same source + material + property + all condition columns + equal value after normalisation -> one representative counts, the rest `include_in_stats=0`; R51 equal-value pair whose value the paper confirms (precision, location wording or a missing condition differ) merged the same way with the page as basis | R52 conflict (same key, different value: both kept, document check attached), R53 candidate (location differs, context or value missing on one side, equal only at coarser precision, unknown unit) |
| ranges | - | R60 physical/config bounds, R61 >= 500x from the property median (prefix slip?; downgraded to info when the literal is printed in the paper) |
| statistics guard | R55 `include_in_stats=0` + `stats_exclusion_reason` for: unresolved unit/bounds/parse flags, censored bounds, empty values, units read through an agent alias, a conflicting value the source document does not contain (its counterpart is found), the less complete row of an equal-value candidate pair | the rows stay in cleaned_table and in the review queue |
| decisions | R46 condition quantities shown in the column's dominant unit (raw in `ctx_raw:*`) | R56 info items: repeat measurements kept separate (which condition differs), censored values kept empty |
| provenance | R70 raw number literal (or the standardised value) found on a page of the source's own document (hits on the row's own line win; a literal followed by a different unit word, e.g. a wavelength, is not evidence), R72 case-level source/location filled into empty cells | R71 missing source/location; rows not located are listed as one uncertainty |

Duplicate decision key (explainable): `source (DOI-normalised) | material | property | every condition column`,
condition values compared after unit parsing (50 °C = 323.15 K), location compared after normalisation
(`Tab. 4 p7` = `Table 4, p.7`). Different conditions or sources = repeat measurement, never merged (R54).

## Outputs in /app/output

| file | content |
|---|---|
| `result.json` | case_id, status, `result` (summary, `verification`, cleaned_records, change_log, review_queue, duplicates, field_mapping, unit_conversions, anomalies, answers), claims, uncertainties, plus every other contract key |
| `cleaned_table.csv` | one row per input row: standardised value/min/max/qualifier/uncertainty/unit, raw value and unit, `include_in_stats`, `dup_status`, `duplicate_of`, `rule_ids`, evidence page and snippet, `ctx:*` condition and `prov:*` label columns |
| `stats_table.csv` | only rows to count: duplicates, probable duplicates and rows with unresolved high-severity flags held out (see `stats_exclusion_reason` in cleaned_table) |
| `change_log.csv` | change_id, row_id, table, field, before, after, rule_id, note (formula, basis) |
| `review_queue.csv` | review_id, rule_id, severity, row_ids, issue, observed, suggestion, why not automatic |
| `duplicates.csv`, `unit_conversions.csv`, `field_mapping.json` (incl. unmapped columns and collisions), `report.md` | |

## Verification built into every run (`result.verification`, `report.md`)

- **A1-A7, pre-defined "computed correctly" criteria** checked on the run's own output: row coverage, nothing imputed,
  every converted value re-computed independently from raw value + unit + formula, every change cites a documented
  rule, every held-out row states why, merged duplicates never cross source/material/property, every row has a
  source and location or an R71 item. `summary.acceptance_checks_passed` = passed/total.
- **B1-B6, the same input read literally** (float(raw), exact-string dedup, units as written): which rows a literal
  pass would misread (locale, x10^n, ranges, censored), leave in mixed units, keep as duplicates, average across a
  conflict, compare across unknown units, or keep as mojibake. Row ids point into cleaned_table/change_log/review.
  Use these counts in the final reply; they are the same-input evidence of what the rules changed.

## Reuse on your own data

Point `--case` at any JSON that lists records or files (`python3 clean.py run --case my.json --work W --out O`).
Add header synonyms in `resources/field_map.json`, units in `resources/units.json` (factor to SI + dimension
exponents; tags keep wt%/at%/vol%/mol% apart), name seeds in `resources/synonyms.json`, and document every new rule
in `resources/rules.json`. A worked synthetic example: `examples/example_case.json`, `examples/README.md`
(marked as an example, not a test case). Method notes and the dirty-data catalogue: `METHOD.md`.

Limits: values hidden in figures or images are not read (the model is text-only); OCR-only PDFs locate poorly;
synonyms beyond seeds/paper-defined aliases need a human or an explicit case rule; R61 is a heuristic flag only.

## Source-linked exports

The statistical CSV retains original literal, source unit, table and input row alongside normalized measurements. For reported plus/minus uncertainty the cleaner scales the difference by the absolute conversion slope. The offset in a temperature conversion applies only to the central estimate.
