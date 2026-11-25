# Worked example (synthetic 4-paragraph text, EN -> ZH, bilingual)

Illustrates the format and the check/fix loop. The text is invented for this example; it is not a real case
and not a prepared answer.

Files: `case.json` + `material.json` (input), `demo_glossary.txt` (terms the model locks), `demo_batch_input.txt`
(a synthetic first draft that deliberately drops the hedge "may" in EX1-P002#2), `demo_correction.txt` (the
correction with its reason). All three are hand-made demo inputs that show the format, not outputs of a run.

```bash
cd examples/minimal
export BT_WORK=/tmp/bt-ex/work BT_OUT=/tmp/bt-ex/out
python3 ../../scripts/bt.py prepare --case case.json
python3 ../../scripts/bt.py glossary --file demo_glossary.txt
python3 ../../scripts/bt.py next --file demo_batch_input.txt   # -> 1 error: EX1-P002#2 hedge_dropped
python3 ../../scripts/bt.py check
python3 ../../scripts/bt.py fix --file demo_correction.txt
python3 ../../scripts/bt.py readback
python3 ../../scripts/bt.py finalize
```

Example output (illustrative; measured once on this synthetic text, 2026-11-03):

```
FINALIZED: translate en->zh: 7/7 units translated; numbers 11/11, units 2/2, citations 2/2 preserved;
locked terms 5/5 compliant; checker errors first draft 1 -> final 0; 1 revisions logged; 0 human-confirmation items.
```

`prepare` also flags domain-ambiguous words found in the source (here `control`: 对照 vs 控制, `capacity`:
容量 vs 能力) so the sense is chosen once and locked. In normal use the model writes the same content through
heredocs (`next <<'BT_END' ... BT_END`) instead of files.
