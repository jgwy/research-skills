# formula-reader: method, validation, limits

## Why a tool and not a prompt

A base agent reading a paper sees formulas the way `material.json` stores them: flattened text where a fraction bar,
superscripts and subscripts are lost (`w=ab26c` for w = a b^2 / (6 c); `Gk=u¯m−u¯n∑W` for a fraction
over a sum). Retyping LaTeX from that text, or even from raw MathML by eye, produces dropped
exponents, merged symbols and wrong bracket levels. This skill makes the structural part deterministic and leaves the
model only the parts that need reading: meaning, derivation, assumptions.

## Pipeline

1. **Inventory** (`fx_prepare.py`): every `<math>` node in every XML file; canonical MathML string (ids and namespace
   prefixes removed) dedupes the same formula across the publisher XML and the formula catalogue; ids/labels are
   gathered from the node and its ancestors (`disp-formula id`, `source_id`, `label`), so the catalogue's own id
   scheme does not need to be known in advance.
2. **Regrouping**: `Δ/δ/∂/∇ + identifier` becomes one symbol; split dimensionless groups are merged; other
   adjacent capitals before a subscripted letter are flagged for review.
3. **MathML -> LaTeX** (`fxlib.MathToTex`): mi/mn/mo/mtext tokens with a Unicode->LaTeX table (Greek, operators,
   arrows, primes), mfrac (incl. zero-thickness and bevelled), msqrt/mroot, msub/msup/msubsup with base bracing,
   munder/mover/munderover (accents, limits on big operators), mfenced, menclose, mtable (array), mmultiscripts,
   semantics. Faithful to the source: odd source structure (a number split across two superscripts) is kept and
   flagged rather than silently "fixed".
4. **Checks on the LaTeX**: brace balance, `\left/\right` pairing, bracket counts; then one xelatex/pdflatex run of
   all formulas; errors are mapped back to formulas by line range.
5. **Symbols and python form** (`symbols_of`, `MathToPy`): identifier inventory with sub/superscripts (numeric
   exponents dropped, primes/stars kept); implicit products made explicit; functions (ln, log, exp, trig, sqrt) bound
   to their argument; decimals split by the source (`0 . 008`) rejoined; validity conditions after a comma kept apart.
6. **Definition finder**: text spellings of each symbol (Greek letter, subscript run together `Xab`, `X_ab`, overbar
   `u¯m`, star `N*`), searched first in the paragraph that holds the formula and its neighbours, with patterns
   `X is/denotes/represents ...`, `the noun (X)`, `the noun X`, `X = value unit`; the quote stored is the exact
   substring. Paragraph linking: token containment between the XML paragraph around the formula and each
   material paragraph.
7. **Numeric checks** (`fx_calc.py`): values converted to SI with a 7-dimension unit algebra; the expression is
   evaluated with a whitelist AST evaluator on quantities, so adding unlike dimensions or exponentiating a
   dimensioned value raises a unit error; the result is reported in the expected unit; tolerance = max(1%, 1.5 x the
   rounding half-width of the reported digits); mismatches are diagnosed (sign, 10^k, factor 2/4/pi/100).
8. **Finalize** (`fx_finalize.py`): merges auto rows with the agent's rows (agent wins), verifies every quote
   verbatim (whitespace, quote marks and dashes normalised; `...` splits allowed), corrects a source id when the quote
   is found in another paragraph (recorded), checks that every number in a claim appears in the cited text, the
   checks or the formulas, downgrades unverifiable `original_definition` rows, and computes the status.

## Validation [measured on synthetic and open-licence material]

- `selftest.py`: 35 known-answer checks (6 synthetic formulas x LaTeX/symbols/python/balance, unit parsing,
  8 calculator verdicts including sign, power of ten, unit mismatch, missing value, domain error, dimension errors).
- Real publisher MathML from two open-licence papers (about 40 display formulas in total): every display formula
  converted and compiled with xelatex without error; MathML quirks and missing definitions were flagged.

## Known limits

See USAGE.md. Content MathML and formula images are not interpreted; the definition finder misses
"A, B and C are ... respectively" lists; offsets between temperature scales are not handled.

## Change log

- 1.0.0 (2026-11-11): first release.
- 1.1.0 (2026-11-12): background re-finalize watcher (fx_watch.py); lenient JSON loading (single backslashes before
  LaTeX commands repaired, reported in provenance.json_repairs); key aliases for claims/answers/uncertainties
  (`claim` -> `statement` etc.) and unknown top-level keys kept in result.agent_notes; numeric checks whose expected
  value is not found in the cited source are relabelled `<verdict>_vs_unsourced_value`; pipe-string variable rows;
  text_formulas for material without MathML; unit parser accepts `W/(m. K)`, `m2K`, `1/s`, `−`.
- 1.2.0 (2026-11-12): automatic definitions accepted only from the formula's own paragraph or neighbours and when the
  clause is a definition (not "is the same ...", "the finding that ..."); other candidates kept as unreviewed notes;
  a symbol defined at one formula is carried over to the others; one uncertainty per formula lists its undefined
  symbols (no per-symbol boilerplate); numeric check inputs not printed in their cited paragraph are labelled
  `_with_unsourced_inputs`; cards list the paper's equation chains ("Eq (4) into (3) then into (2)").
- 1.3.0 (2026-11-12): shipped examples and selftest use synthetic formulas only; `the noun (X)` pattern needs a space
  before the parenthesis (no `C(t)` false hits); an equation label in a paragraph outweighs symbol overlap when linking
  a catalogue-only formula; units in parentheses validated by the unit parser (`(1/h)`); Euler's `e^{...}` is not a symbol.
- 1.4.0 (2026-11-12): `fx_show.py --claims` lists stated percentages / ratios / fold changes for text-vs-table
  cross-checks; output/calc/ ships calc.json, calc_results.json, formulas.json and RERUN.md (re-runnable checks);
  auto check claims cite their input paragraphs; SKILL.md requires a derivation entry for every display formula.
- 1.5.0 (2026-11-12): neutral not_computable reasons (no instruction text in outputs); check uncertainties name the
  check purpose when no formula id; SKILL.md: try every plausible baseline before calling a stated percentage a
  conflict, never insert unstated values, verbatim definitions are original_definition.
- 1.6.0/1.7.0 (2026-11-12): traceability of reported values accepts SI-prefix restatements (2 kJ/mol = 2000 J/mol);
  checks marked `"role": "alternative"` (rejected baselines) are not turned into conflict uncertainties; `%` evaluates
  as 0.01; units with nested parentheses (`J/(mol K)`) found in definitions; SKILL.md: expected values only as
  printed, single-language results, no duplicated steps, physical side remarks must be checked first.
- 1.8.0 (2026-11-12): degC/K conversions of printed temperatures count as sourced inputs; elided definitions
  ("where X the ...", "..., and Y the ...") found; a trailing "and Y" no longer leaks into the previous definition;
  adjectives (constant, zero, ...) are not definitions; DONE line tells the agent to stop; SKILL.md unit rule
  (table header / axis units with their location instead of "not stated").
- 1.8.1 (2026-11-12): `X(t)` with a single variable in parentheses is read as function notation in the python form (no false dimension errors on `C(t) = ...`).
- 2.0.0 (2026-11-12): lean output. Once an agent interpretation exists, result.json carries only the agent's verified
  claims, uncertainties and answers; automatic structure/check claims and automatic uncertainties are no longer
  injected (they remain only in the draft written before any interpretation). Unverifiable agent claims are dropped
  from result.json and listed in provenance.dropped_unverifiable_claims.
- 2.1.0: statistics helpers in the evaluator (t_pooled, t_welch, df_welch, p_t, p_z, t_crit, cohen_d; pure python, known-answer selftests); an audit round after the first complete pass (finalize prints `DONE (first pass)` while time remains); duplicate claims/uncertainties across interp files merged and recorded in change_records.
- 2.0.1 (2026-11-12): dimension checks evaluate with distinct symbol values (no division by zero on differences such as T2 - T1).
