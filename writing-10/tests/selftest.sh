#!/bin/bash
# Self-test: run the kit end to end on the synthetic minimal example in a temporary directory.
# Pass = status complete or completed_with_open_items, letter and manuscript inline, all locations verified, tracked DOCX accept-all equals the revised text.
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
TMP=$(mktemp -d)
export RR_INPUT="$HERE/examples/minimal/input" RR_WORK="$TMP/work" RR_OUT="$TMP/out"
python3 "$HERE/scripts/rr_kit.py" init >/dev/null
cp "$HERE/examples/minimal/revised.md" "$HERE/examples/minimal/plan_R1.json" "$HERE/examples/minimal/responses_R1.md" "$TMP/work/"
python3 "$HERE/scripts/rr_kit.py" build | head -3
python3 - "$TMP/out/result.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1])); v = r["verification"]
ok = not v["errors"] and r["status"] in ("complete", "completed_with_open_items") and v["all_locations_verified"] and v["tracked_docx_accept_all_equals_revised"] and all(len(r["deliverable"].get(k) or "") > 200 for k in ("response_letter_markdown", "revised_manuscript_markdown"))
print("SELFTEST", "PASS" if ok else "FAIL", {k: v[k] for k in ("edits_applied", "all_locations_verified", "tracked_docx_accept_all_equals_revised")})
sys.exit(0 if ok else 1)
PY
