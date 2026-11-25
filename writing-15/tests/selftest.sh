#!/bin/bash
# Self-test: full workflow on the synthetic example, then negative checks. Usage: bash tests/selftest.sh
set -u
H=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d)
export REVKIT_INPUT=$H/examples/minimal/input REVKIT_WORK=$T/work REVKIT_OUT=$T/out
K="python3 $H/scripts/revkit.py"; fail=0
$K init >/dev/null || fail=1
$K propose $H/examples/minimal/proposals.json >/dev/null || fail=1
$K accept PR1 PR3 >/dev/null && $K reject PR2 --reason r >/dev/null && $K reject PR4 --reason r >/dev/null || fail=1
$K diff >/dev/null && $K cycle >/dev/null && $K faults >/dev/null && $K consistency >/dev/null || fail=1
$K export --notes $H/examples/minimal/notes.json >/dev/null || fail=1
python3 - "$T/out/result.json" <<'PY' || fail=1
import json, sys
r = json.load(open(sys.argv[1]))
bad = [k for k, v in r["checks"].items() if not v and k not in ("editable_docx", "pdf_preview", "png_preview")]
assert r["status"] == "complete" and not bad, bad
print("positive: ok, checks", sum(r["checks"].values()), "/", len(r["checks"]))
PY
# negative: fabricated quote and untraceable number must be refused with unchanged state
echo '{"target":"EX1-P003","type":"clarification","annotation":"Editorial annotation: strength rose by 37 percent in every specimen, which the authors call decisive evidence.","quotes":[{"text":"no such sentence exists in this manuscript"}],"rationale":"neg"}' > $T/neg.json
out=$($K propose $T/neg.json); echo "$out" | grep -q "not found verbatim" && echo "$out" | grep -q "number 37" && echo "$out" | grep -q "state unchanged: True" && echo "negative: ok" || { echo "negative: FAIL"; fail=1; }
rm -rf "$T"; [ $fail = 0 ] && echo "SELFTEST PASS" || { echo "SELFTEST FAIL"; exit 1; }
