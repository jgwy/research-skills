# Minimal example (synthetic, illustrative)

`case/` is a synthetic case written for this example (a cantilever deflection formula; the text is invented, not
taken from any paper). It has the same shape as a typical case: `case.json`, `material.json` (paragraphs with ids,
formula flattened in the text as `δ=PL33EI`) and `artifacts/source-formulas.json` (MathML strings; publisher XML is read the same way).

```bash
S=/skills/weekly-skill/scripts            # or the local path of this skill
python3 $S/fx_prepare.py --input examples/minimal/case --work /tmp/ex/work --out /tmp/ex/out
python3 $S/fx_show.py --formula F01 --work /tmp/ex/work --out /tmp/ex/out
cp examples/minimal/calc.example.json /tmp/ex/work/calc.json
python3 $S/fx_calc.py --spec /tmp/ex/work/calc.json --work /tmp/ex/work
cp examples/minimal/interp.example.json /tmp/ex/work/interp.json
python3 $S/fx_finalize.py --work /tmp/ex/work --out /tmp/ex/out
```

Illustrative output (EXAMPLE ONLY, not a formal case result):

```
F01 (1) [display] $\delta =\frac{PL^{3}}{3EI}$  | 5/5 symbols with text definition | para EX01-P001
- \delta | delta | [EX01-P001] "the tip deflection of the cantilever is δ"
- L | L | [EX01-P001] "L is the beam length (0.50 m)" unit~m value~0.50
- I | I | [EX01-P001] "I is the second moment of area (8.0×10^-9 m^4)" unit~m^4 value~8.0×10^-9
N1 F01 consistent computed=2.60417 mm expected=2.6 rel=0.001603
U1 F01 dimensionally_consistent dims=m | m
status=answered (every listed formula converted, variables tabulated, derivation/limits stated; ...)
DONE (first pass): result.json is complete and safe in /tmp/ex/out. AUDIT ROUND now (SKILL.md step 7, ...)
```

In a real case the agent then adds checks for statements no check covers yet (text vs table values, stated
percentages, t / p / effect sizes from mean, SD and n with `t_pooled`, `p_t`, `cohen_d`), writes only new items to
`interp_3.json` and finalizes once more; the second finalize prints `DONE: ... STOP NOW`.

What the example shows: the flattened text `δ=PL33EI` would be ambiguous (PL^33? P L^3 / 3?); the MathML gives
`\delta=\frac{PL^{3}}{3EI}`; every variable row carries a verbatim quote and its paragraph; the deflection is
re-computed from the stated values with unit conversion (GPa, m^4, N -> mm) and agrees with the reported 2.6 mm.
