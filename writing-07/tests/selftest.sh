#!/bin/sh
# Self-test: runs the kit end to end on the synthetic example and checks that build reports status=complete.
# Usage: sh tests/selftest.sh   (from the skill directory; needs python3 only)
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
python3 "$HERE/scripts/intro_kit.py" --input "$HERE/examples/minimal/input" --work "$T/work" --out "$T/out" init > /dev/null
cp "$HERE/examples/minimal/work/ledger.txt" "$T/work/ledger.jsonl"
cp "$HERE/examples/minimal/work/draft.md" "$T/work/draft.md"
OUT=$(python3 "$HERE/scripts/intro_kit.py" --input "$HERE/examples/minimal/input" --work "$T/work" --out "$T/out" build --no-render)
echo "$OUT" | grep -q "status=complete" && echo "SELFTEST PASS ($T)" || { echo "$OUT"; echo "SELFTEST FAIL"; exit 1; }
python3 -c "import json,sys; r=json.load(open(sys.argv[1])); assert r['case_id']=='EXAMPLE-NOT-A-TEST-CASE'; assert '[1' in r['deliverable']['manuscript_markdown']; print('result.json keys:', sorted(r))" "$T/out/result.json"
