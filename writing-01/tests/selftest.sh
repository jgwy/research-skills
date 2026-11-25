#!/usr/bin/env bash
# Self-test: runs the whole pipeline on the SYNTHETIC example and checks that seeded errors are caught.
# Usage: bash tests/selftest.sh     (needs python3; no network; writes to a temp dir only)
set -euo pipefail
SK="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"
export W01_INPUT="$SK/examples/minimal/input" W01_WORK="$T/work" W01_OUTPUT="$T/output"
python3 -B "$SK/scripts/intake.py" "$W01_INPUT/case.json" >/dev/null
mkdir -p "$W01_WORK/draft"
cp "$SK/examples/minimal/draft/01_note.md" "$W01_WORK/draft/"
python3 -B "$SK/scripts/build.py" > "$T/clean.txt"
grep -q "errors=0" "$T/clean.txt" || { echo "FAIL: clean example should have 0 errors"; cat "$T/clean.txt"; exit 1; }
# seed: unsourced number, wrong anchor (auto-corrected, W-REANCHORED), unknown citation, unit mismatch
printf '\n## Seeded\nThe rate was 0.99 mm/y {{EX-P003}}. Twelve coupons used 240 h exposure {{EX-P003}}. See also [@R9] {{EX-P003}}. The final rate was 0.11 µm {{EX-P003}}.\n' > "$W01_WORK/draft/99_seeded.md"
python3 -B "$SK/scripts/check.py" > "$T/seeded.txt"
for code in E-NUM-UNSOURCED W-REANCHORED E-CITE-ID E-UNIT; do
  grep -q "$code" "$W01_WORK/check_report.json" || { echo "FAIL: $code not detected"; cat "$T/seeded.txt"; exit 1; }
done
python3 - "$W01_OUTPUT/result.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
for k in ("case_id", "deliverable", "preserved_facts", "evidence_map", "change_log"):
    assert k in r, k
assert r["case_id"] == "EXAMPLE-SYNTHETIC-01"
import os
assert os.path.getsize(sys.argv[1]) <= 40000, "result.json too large"
print("result.json keys OK, status", r["status"])
PY
echo "SELFTEST PASS ($T)"
