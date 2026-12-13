---
name: formula-reader
description: "Required for every 公式解析与数学推理 case (/input/case.json): read this SKILL.md first and follow its steps with its bundled scripts; do not solve the case by hand. Formula parsing for research papers: publisher MathML/TeX/PDF formulas to verified LaTeX, source-linked variable tables (definition, unit, range, basis), derivation steps with assumptions and limits, unit-aware numeric re-computation that flags sign/unit/magnitude errors; writes result.json with verified quotes."
---

# Formula reader (formula-reader 2.1.0)

**Start a reproducible check.** For each substituted value and each reported target, include the exact source paragraph ID and a short verbatim quote containing the signed reading and its unit. Keep a scientific-notation target as a string to retain its printed resolution. For a claimed inverse root, check the original equation by substitution and list branch inequalities in `domain`, for example `["z >= 0", "q - z > 0"]`. The calculator preserves failed inequalities, invalid real powers and missing source values as separate findings. When a conversion involves °C declare `temperature` as `absolute` or `difference` on the value. For a Celsius output use `result_temperature`. If a table supplies its unit only in a header, cite the header separately. A verified signed token alone does not establish the variable assignment. Resolve that assignment in the variable table.

**Tabular measurements.** For a CSV/TSV reading or reported target use the material-relative source locator `data.csv#row=2&column=voltage_mV`. Count logical records including the header as row 1. Alternatively cite the filename and quote the complete original record when it identifies one row and one matching numeric cell. The finalizer reads the unit from a supported header suffix, bracket or parenthesis and reports the file, row, column and signed reading. Repeated values require the column locator. A file-only citation or an unresolved cell remains unverified. Keep values from other columns and report editions separate.

**Computable MathML.** The converter evaluates explicit-base logarithms from their subscript, including a supplied symbolic base. Numeric substitution requires a positive argument, a positive base distinct from one, and dimensionless logarithm inputs. Paired scalar absolute-value fences retain the magnitude of a negative quantity. Matrix determinants require a separate matrix calculation.

Use the original equations and the supplied materials throughout. Start with the preparation command below and write the first interpretation before auditing numerical details.

Turns the formulas of a supplied paper into checkable objects: exact LaTeX (converted deterministically from the
publisher MathML, not retyped), a variable table where every row points back to a paragraph and says whether the
meaning is stated in the source, inferred from context, or common knowledge, derivation steps with their
assumptions, and numeric / dimensional re-computation. Every quote is verified verbatim by a script.

SKILL_DIR is the directory of this file (normally `/skills/weekly-skill`). Never write inside it; work in
`/app/work`, deliver in `/app/output`.

## Hard limits (the run is capped at 64 model requests, 900 s, 16k tokens per reply)

- Model output is slow (tens of tokens per second including thinking): 900 s is ~25k tokens for the whole run.
  Plan: first pass (steps 1-6) by ~300 s and ~18 requests, then one audit round (step 7), done by ~700 s and
  <= 40 requests. Each reply < 4k tokens. Never write a whole interpretation in one turn,
  never generate JSON with your own python scripts, never debug or read the skill's scripts/docs.
- Do NOT spawn subagents, do NOT use web search, do NOT call `read_image` (the model is text-only).
- Safety net: after step 1 a watcher re-finalizes `result.json` within ~5 s whenever an `interp*.json` or the
  numeric checks change. Write the most important content first (interp_1.json), so a cut-off run still delivers it.

## What the tools do and what you do

The scripts do only what is hard to do by hand: exact LaTeX from the publisher MathML, a symbol table with verified
verbatim quotes, a unit-aware calculator, quote/location verification and the deliverable files. They add NO claims
and NO uncertainties of their own: `claims`, `uncertainties`, `task_answers` and `summary` in result.json are exactly
what you write in interp*.json, after verification (an item whose quote or source cannot be verified is dropped).
So the quality of the analysis is yours: choose the checks that matter, state findings precisely, and write every
conflict, gap and not-reported item you find.

## Steps

1. **Prepare (1 call).** `python3 /skills/weekly-skill/scripts/fx_prepare.py --input /input --work /app/work --out /app/output`
   It inventories /input (case.json, material.json, XML such as `artifacts/publisher-source.xml` and
   `artifacts/source-formulas.xml`, PDFs, .tex), converts every MathML formula to LaTeX, numbers them (display
   `F01..`, inline `I01..`), links each to its paragraph, lists its symbols with python names and auto-found
   definitions (verbatim quotes), writes the draft result and prints the INDEX and the task instruction. The task
   instruction decides which formulas and questions matter most.
2. **Read (2-3 calls).** Cards: `python3 /skills/weekly-skill/scripts/fx_show.py --formula F01 F02 F03 F04`
   (up to 4 per call; for many formulas read the ones the task names plus a quick look at the rest in INDEX).
   Paragraphs: `fx_show.py C01-P012 C01-P013`, `fx_show.py --grep 'nomenclature|where'`,
   `fx_show.py --numbers 'MPa|mm|K'` (sentences with values + units for substitution).
   If INDEX says **NO MathML/TeX formula found**, see "No formula objects" below.
3. **interp_1.json (1 write, < 3k tokens).** Shape in `/app/work/interp.template.json`. For every display formula:
   `meaning` (one sentence, language of the task instruction); `variables` only for symbols without an auto
   definition and for auto rows that are wrong, one string per row:
   `"P": "the applied load | N | 0-200 N | original_definition | X01-P004 | P is the applied load"`
   (fields: definition | unit | value_or_range | basis | source_id | verbatim quote). Plus `assumptions_and_limits`
   (stated assumptions, approximations, validity ranges, boundary conditions) and a 3-5 sentence `summary`.
4. **Numeric and unit checks (1 write + 1 run).** Write `/app/work/calc.json`, run `python3 /skills/weekly-skill/scripts/fx_calc.py`:
   ```json
   {"checks": [{"id": "N1", "formula": "F01", "purpose": "recompute reported value",
       "values": {"L": {"value": 0.50, "unit": "m", "source_id": "X01-P004"}, "P": {"value": 100, "unit": "N", "source_id": "X01-P009"}},
       "expected": {"value": 2.6, "unit": "mm", "source_id": "X01-P009"}}],
    "dimchecks": [{"id": "U1", "formula": "F01", "units": {"delta": "mm", "P": "N", "L": "m", "E": "GPa", "I": "m^4"}}]}
   ```
   - Highest-value checks: every percentage, ratio or fold change the text states that can be recomputed from the
     paper's tables or other stated numbers. List them with `fx_show.py --claims` (one call), then add one
     `"expr"` check per statement (no `formula` needed; e.g. `"expr": "(b-a)/a*100"` with a, b quoted from the
     table and `expected` = the stated percentage), plus recomputation of reported results through the paper's
     own formula. `expected` is always a number the paper prints (same value as printed, any SI prefix); a
     quantity you only want to compute gets no `expected`. Aim for 6-15 checks; they are cheap and each verified or refuted statement is a finding.
   - Before calling a stated percentage or ratio a conflict, try every plausible baseline the paper offers (each
     control or reference row, before/after, absolute vs relative) as extra checks; it is a conflict only if none
     reproduces the stated value. Report which baseline reproduces it, and give the non-reproducing alternatives
     `"role": "alternative"` so they are not reported as conflicts. Never insert values the paper does not
     state (e.g. densities); a quantity you cannot source makes the check `not_computable`.
   - A definition quoted verbatim from the source ("X is the ...") is `original_definition`, not `context_inference`.
   - Units: when the defining sentence gives none but a table header, axis label or results sentence does, give that
     unit and say where it comes from (e.g. "kPa (Table 3 header; context_inference)"); "not stated" only when no
     place in the material gives it. Every input value must be printed in its cited paragraph
     (finalize labels other inputs `_with_unsourced_inputs`); never assume a round demo value (e.g. a 100 N load).
   - 2-6 checks: recompute values the paper REPORTS (`expected` = a number printed in the cited paragraph or table;
     finalize verifies it and labels anything else `..._vs_unsourced_value`, i.e. self-consistency only). If no
     reported result can be recomputed, say so; do not invent an expected value. One `dimcheck` per formula whose
     symbol units are stated.
     Use only stated values (cite them). A needed value that is not reported: keep the check, it returns
     `not_computable` with the missing names (that is the honest result; never fill 0).
   - Units: SI symbols with prefixes, `^` or plain exponents (`W/(m2 K)`, `kg m-3`, `g/cm^3`, `%`, `deg`); an
     unknown unit is reported as a warning (dimension check skipped), do not experiment with spellings.
   - `"expr"` (python with the card's names) when the auto form is not evaluable (sum, piecewise, several equations)
     or when adjacent letters form one symbol (`PD_max`).
   - Statistics (dimensionless helpers usable in any `expr`): `t_pooled(m1,s1,n1,m2,s2,n2)`,
     `t_welch(...)`, `df_welch(s1,n1,s2,n2)`, `p_t(t, df)` (two-sided), `p_z(z)`, `t_crit(df, 0.95)`,
     `cohen_d(m1,s1,n1,m2,s2,n2)`. Use them to recompute reported t / p / effect sizes / confidence intervals from a
     table's mean, SD and n (e.g. `"expr": "p_t(t_pooled(a,sa,na,b,sb,nb), na+nb-2)"`, `expected` = the printed p).
     Paired tests cannot be recomputed from group SDs alone: say so instead of forcing a check.
   - Verdicts: consistent / approximately_consistent / mismatch (sign, power-of-ten, factor diagnosis) /
     unit_mismatch / unit_inconsistent / no_real_result / not_computable. A mismatch is a finding: do not tune inputs.
5. **interp_2.json (1 write, < 3k tokens).** `derivation` for EVERY display formula: at least where it comes from
   (stated, cited, standard theory) and the steps that connect its symbols (e.g. which law, which geometric
   relation, which approximation), each marked `original_definition` when the paper states it, else
   `common_knowledge` / `context_inference`; full steps for the formulas that the paper derives or chains
   (each: statement, justification, assumptions, `depends_on` formula ids, quote when stated, basis);
   `claims` (5-10 key findings: structure issues, symbol conflicts, check results, gaps; verbatim `evidence`,
   `source_id`, `location`, `basis`); `task_answers` (one per explicit question of the task instruction);
   Keep result content single-language (the task instruction's language) and do not repeat the same step or
   assumption under several formulas: reference it with `depends_on`. Physical statements you add (e.g. what
   happens with wrong units) must be checked with fx_calc first or left out.
   `uncertainties` (only issues you verified in the material; never report a tool artefact or an extraction
   problem you did not see). Formulas are merged by `fid` across files, so interp_2 needs only `fid` + the new fields.
   A `conflict` claim needs both values quoted and the comparison computed by fx_calc (convert units first:
   750 kPa = 0.75 MPa). Card lines "text refers to: Eq (k) into (j) then into (i)" mark derivation chains the
   paper states: give those steps. Do not use flattened formula text (e.g. `2xy3ab` for a fraction) as a quote for structure; quote the
   defining sentence and cite the MathML id for structure.
   JSON rules: field names exactly as in the template (`statement`, `evidence`, `source_id`, `location`, `basis`);
   LaTeX inside JSON strings needs doubled backslashes (`"\\frac{a}{b}"`); finalize repairs common slips and
   reports any file it cannot parse, so never rewrite a file through python to fix escaping.
6. **Finalize (1 call).** `python3 /skills/weekly-skill/scripts/fx_finalize.py` verifies every quote verbatim, traces
   numbers in claims to the source or a check, compiles the LaTeX (formulas.pdf + PNG preview), sets the status and
   writes report.md / variables.csv / evidence_map.csv. On `FAILED` items fix only those entries (copy quotes from
   fx_show output; drop untraceable numbers) and re-run, at most twice. On `DONE (first pass)` do step 7; on `DONE` stop with a 3-line summary.
7. **Audit round (once, only when finalize prints `DONE (first pass)`; 3-5 requests).** The first pass is already
   delivered, so this round can only add findings. Sweep the material for statements no check covers yet:
   (a) every number the text repeats from a table (copy slips, stray digits, swapped values);
   (b) every stated percentage, ratio, fold change or "more than double", against every plausible baseline;
   (c) statistics: t / p / effect size / CI recomputed from mean, SD and n with the helpers above; p outside 0-1 or a
       t that does not match its p is a finding;
   (d) counts: randomised vs analysed vs withdrawn, group sizes vs percentages;
   (e) a table row or value the text does not explain: test whether it equals a quantity you computed elsewhere
       before calling it unexplained.
   Append 4-10 checks to calc.json, run fx_calc.py, then write `/app/work/interp_3.json` with ONLY new `claims` and
   `uncertainties` (never restate interp_1/2 items; finalize drops duplicates), run fx_finalize.py, and stop at `DONE`.

Every script prints the elapsed time; after 600 s go straight to step 6 with what you have.

### No formula objects (INDEX: NO MathML/TeX formula found)

The formula objects are missing from the input (formulas may survive only as flattened text). Do not reconstruct
missing formulas, do not reverse-engineer them from results, never fill unknowns with 0. In interp_1.json:
`text_formulas` for formulas that do appear as flattened text (verbatim `quote`, `source_id`, your `latex_reading`,
and the `ambiguity` the flattened text leaves), `task_answers` for what the material states explicitly (reported
metrics and conditions, with quotes), `uncertainties` for every missing object (formula, raw data, per-item values),
`status`: `partial` if explicit items were answered, else `insufficient_evidence`. Recomputation (fx_calc with
`expr`) only from a formula and values the text states verbatim; otherwise report `not_computable`.

## Rules that decide correctness

- **Recognise exactly.** The MathML-derived LaTeX is the reference: keep sub/superscripts, bracket levels, Greek
  letters, primes, equation labels and units as converted. The flattened text in material.json loses structure
  (e.g. `w=ab26c` is `w=\frac{ab^{2}}{6c}`): never parse formulas from it when MathML exists. Card
  warnings matter: `adjacent identifiers` (is `PD` one symbol or P times D?), a number split across scripts, an
  unbalanced fence, odd tokens (e.g. a stray function name). Resolve them from the text and report what you decide.
- **Explain with a basis.** A definition is `original_definition` only with a verbatim quote that defines it.
  Standard meanings you add (g = gravitational acceleration) are `common_knowledge`. A symbol nowhere defined is
  `undefined` and goes to uncertainties; a nomenclature list that the material mentions but does not include is a
  gap, not a licence to guess.
- **Derive in steps.** Each step is one transformation a reader can check, names the equations it uses and the
  assumption that makes it valid (steady state, small angles, constant properties, neglected radiation ...).
- **Compute back.** Substitute stated values with units; report computed value, reported value, relative
  difference and verdict. A mismatch is a finding (state the likely cause: sign, unit prefix, power of ten, rounding,
  missing factor), not something to hide. Validity ranges (`2×10^5 < Re < 8×10^5`) are boundary conditions: check
  whether reported operating points lie inside.
- **Status.** `answered` = every display formula converted, tabulated and interpreted (open items listed);
  `partial` = some formulas not interpreted or the material lacks part of what the task asks; `insufficient_evidence`
  = no formula representation / nothing answerable; `input_error` = required files missing or unreadable.
  fx_finalize computes it; you may only lower it (`"status"` in interp.json).

## Exception handling

| situation | what the tools do | what you write |
|---|---|---|
| no MathML/TeX (only flattened text or images) | INDEX says so; status <= partial | answer explicit items; list missing formula objects; no reconstruction |
| PDF only | pdftotext pages become paragraphs `<file>#pageN`; numbered formula-like lines listed | treat as flattened text: structure unverifiable, say so |
| formula image only | not readable (text-only model, no OCR of math) | input_limit uncertainty |
| MathML quirk (split number, stray token, unbalanced bracket) | card warning, LaTeX kept faithful | note it; give corrected reading in `latex_note` only if unambiguous |
| multi-letter symbol split into letters | `adjacent identifiers` warning; known dimensionless groups (Nu, Ra, Re ...) merged automatically | decide from text, use `expr` in calc.json |
| symbol undefined / unit missing | auto row `undefined` / unit "not stated" | keep it; uncertainty |
| value needed for substitution not reported | check returns `not_computable` | report missing inputs, no reverse-engineering |
| log of negative, division by zero | `no_real_result` | report the domain problem |
| conflicting values or definitions | both quoted | `conflict` claim + uncertainty |
| XML parse error | recovered parse or problem listed | input_limit uncertainty |

## Files

- `scripts/fx_prepare.py` step 1 driver; `scripts/fxlib.py` MathML->LaTeX / symbols / python form / unit algebra
- `scripts/fx_show.py` paragraphs, regex search, value sentences, formula cards (output capped at 3.5 KB)
- `scripts/fx_calc.py` numeric substitution and dimension checks; `scripts/fx_finalize.py` verify + deliver;
  `scripts/fx_watch.py` background re-finalize on every interp/calc change (started by fx_prepare)
- `scripts/selftest.py` known-answer tests of the converter, symbol finder and calculator (run it after edits)
- `docs/USAGE.md` inputs, outputs, field definitions, symbol conventions; `docs/METHOD.md` algorithms and limits
- `examples/minimal/` a synthetic case and how to run it (its outputs are illustrative, NOT formal case results)
