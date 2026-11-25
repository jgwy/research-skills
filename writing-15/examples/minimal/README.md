# Minimal example (synthetic, invented data)

Run from this directory (paths are redirected with environment variables so nothing touches /app):

```bash
export REVKIT_INPUT=$PWD/input REVKIT_WORK=/tmp/revkit-ex/work REVKIT_OUT=/tmp/revkit-ex/out
K="python3 ../../scripts/revkit.py"
$K init
$K context EX1-P007
$K propose proposals.json          # 4 candidates, 2 per target
$K accept PR1 PR3
$K reject PR2 --reason "PR1 covers the criterion and adds the statistics"
$K reject PR4 --reason "No issue to annotate; PR3 is substantive"
$K diff && $K cycle && $K faults && $K consistency
$K export --notes notes.json
```

Example output (abridged, illustrative):

```
IMPORT OK revkit 1.0.0 case=EX1 workorder=EX1-WORKORDER mode=complete_source_chapters
targets found: ['EX1-P003', 'EX1-P007']  missing: []
PROPOSED PR1 for EX1-P007 (pending). quotes: [('EX1-P005', 'exact'), ...]
ACCEPTED PR1 -> v1 (ANN-EX1-P007-1 inserted after EX1-P007)
CYCLE: v2 -rollback-> v3 (=v1) -reapply PR3-> v4 ; final == pre-rollback: True
FAULTS: 10/10 refused with unchanged state -> receipts/fault_injection.json
EXPORT v4 status=complete annotations=['ANN-EX1-P003-1', 'ANN-EX1-P007-1'] ...
checks failing: none
```

`../../tests/selftest.sh` runs exactly this and asserts every self-check, plus two negative cases.
