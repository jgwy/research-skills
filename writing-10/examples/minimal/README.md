# Minimal example (EXAMPLE ONLY, synthetic; not a test case)

```bash
export RR_INPUT=examples/minimal/input RR_WORK=/tmp/rr_demo/work RR_OUT=/tmp/rr_demo/out
python3 scripts/rr_kit.py init
mkdir -p /tmp/rr_demo/work && cp examples/minimal/revised.md examples/minimal/plan_R1.json examples/minimal/responses_R1.md /tmp/rr_demo/work/
python3 scripts/rr_kit.py build      # -> status=completed_with_open_items, letter in /tmp/rr_demo/out/response_letter.md
```

Expected letter excerpt (illustrative):

```
### Comment R1.1
> *"Proves" and "causes" are too strong for n = 8. Please tone this down and report the statistical test used.*
**Decision:** Partially accepted
...
**Changes in the revised manuscript:**
- [R1.1-e1] Revised manuscript, Section "Results", line 5 [baseline line 5]: "blue light was associated with greater height..."
- Evidence status: statistical test — author-to-provide (not in the baseline)
```
