#!/bin/sh
# Self-test: run the minimal example end to end in a temporary directory and check the contract.
# Usage: sh tests/selftest.sh   (needs python3 and a LaTeX engine; no network)
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
mkdir -p "$T/case"
cp "$HERE/examples/minimal/case.json" "$HERE/examples/minimal/house-rules.md" "$T/case/"
cp "$HERE/examples/minimal/manuscript.tex.txt" "$T/case/manuscript.tex"
export FMT_INPUT="$T/case/case.json" FMT_OUT="$T/out" FMT_WORK="$T/work" PYTHONDONTWRITEBYTECODE=1
K="python3 $HERE/scripts/fmtkit.py"
$K intake > "$T/intake.txt"
grep -q "ref_author_limit" "$T/intake.txt" || { echo "FAIL: spec extraction"; exit 1; }
$K build > "$T/build.txt"
grep -q "PDF ok" "$T/build.txt" || { echo "FAIL: build"; cat "$T/build.txt"; exit 1; }
grep -q "text edits 0" "$T/build.txt" || { echo "FAIL: fidelity"; exit 1; }
$K finalize > "$T/final.txt"
python3 - "$T/out/result.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
need = ["case_id", "deliverable", "preserved_facts", "evidence_map", "change_log", "status"]
miss = [k for k in need if k not in r]
assert not miss, "missing keys %s" % miss
assert "Ilves K, Marr T, Sato H, Nunez P, et al" in open(sys.argv[1].replace("result.json", "manuscript_formatted.tex")).read(), "author truncation"
print("selftest PASS: status=%s, checklist %s" % (r["status"], r["deliverable"]["checklist_summary"]))
PY
