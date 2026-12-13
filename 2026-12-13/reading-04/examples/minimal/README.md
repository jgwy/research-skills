# Minimal example (SYNTHETIC; not a test case, not an answer)

Two invented papers about an invented coating "W". Run, from any directory:

```bash
S=/path/to/multi-doc-compare            # this skill folder
python3 $S/scripts/mdc_prepare.py --input $S/examples/minimal/input --work /tmp/mdc/work --out /tmp/mdc/out
# write /tmp/mdc/work/plan.json, cells_S-A.json, cells_S-B.json, synthesis.json (see example_output_excerpt.json)
python3 $S/scripts/mdc_finalize.py --work /tmp/mdc/work --out /tmp/mdc/out --input $S/examples/minimal/input
```

`example_output_excerpt.json` shows (EXAMPLE ONLY) what the cells and claims look like for this toy pair: the
corrosion values are NOT pooled because paper A reports a mass-loss rate in mm/year after 500 h neutral salt spray
and paper B a corrosion current density in uA/cm2 after 1000 h cyclic fog (metric, unit and condition all differ).
