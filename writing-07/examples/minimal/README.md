# Minimal example (SYNTHETIC, not a test case)

A toy "rain-gauge filter" paper invented for illustration. Run from the skill directory:

```bash
python3 scripts/intro_kit.py --input examples/minimal/input --work /tmp/ex/work --out /tmp/ex/out init
cp examples/minimal/work/ledger.txt /tmp/ex/work/ledger.jsonl
cp examples/minimal/work/draft.md /tmp/ex/work/draft.md
python3 scripts/intro_kit.py --input examples/minimal/input --work /tmp/ex/work --out /tmp/ex/out build --no-render
```

`output_excerpt.md` shows what build produces (illustrative output, generated from these synthetic files).
The ledger is stored as `ledger.txt` here; at run time the kit reads `/app/work/ledger.jsonl`.
