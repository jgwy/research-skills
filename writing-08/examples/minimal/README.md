# Minimal example (SYNTHETIC, invented data)

Input: `input/case.json` (+ `material.json`, `config.json`, `run.txt`, `notes.txt`), all invented toy content.
`work/`: the element ledger and the section text written for it.

```bash
S=/skills/weekly-skill/scripts          # or ./scripts from this skill folder
python3 -B $S/me_init.py --case examples/minimal/input/case.json --work /tmp/ex/work --out /tmp/ex/out
# read /tmp/ex/work/digest.md; the shipped ledger and sections stand in for what the writer makes:
mkdir -p /tmp/ex/work/sections
cp examples/minimal/work/elements.json /tmp/ex/work/
cp examples/minimal/work/sections/*.md /tmp/ex/work/sections/
python3 -B $S/me_ledger.py --work /tmp/ex/work
python3 -B $S/me_finalize.py --work /tmp/ex/work --out /tmp/ex/out
```

What me_init.py reports on this input (first line, and the CONFLICT lines of `digest.md`; v1.1.0):

```
me_init: case_id=EX01-SYNTH lang=en mode=write profiles=['general'] files=4 units=9 facts=13 params=11 conflicts=2
         agreements=4 coverage gaps=8
- CONFLICT paddle_rpm: 34 [config.json:L1] (brine) vs 47 [run.txt:L2] (rig=cube-rig bath=A status=done)
- CONFLICT paddle_rpm: 34 [config.json:L1] (brine) vs 47 [run.txt:L3] (rig=cube-rig bath=B status=done)
```

Excerpt of `methods_experiments.md` written by me_finalize.py from the shipped ledger and sections (EXAMPLE ONLY; the
run prints `status=complete errors=0 numbers traced 12/12 locators verified 31/31`):

```
### 2.5 Parameters
The paddle speed is 34 rpm in the settings file but 47 rpm in both batches of the session sheet [to be confirmed:
which speed was used]. The salt content of 18 % and the bath temperature of 11 C agree in both files.

| ID | Parameter | Value | Unit | Applies to | Source | Status |
|---|---|---|---|---|---|---|
| P1 | paddle speed | 34 (settings) vs 47 (session) | rpm | both baths | config.json:L1; run.txt:L2; run.txt:L3 | CONFLICT - confirm |
```

`result.json` then holds `case_id`, `deliverable` (format, files, full text), `preserved_facts` (parameter rows
with sources + number audit), `evidence_map` (sentence -> element -> locator, verified), `change_log` (actions,
author questions, conflicts, gaps), `status`.
