#!/usr/bin/env bash
# Self-test: (1) the clean EXAMPLE ledger/draft builds with 0 errors; (2) a copy with seeded faults is caught.
# Usage: bash tests/run_selftest.sh   (from the skill root; needs python3 only). Writes to a temp dir.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
KIT="$ROOT/scripts/evidence_kit.py"
T="$(mktemp -d)"
cp -r "$ROOT/examples/minimal/input" "$T/input"
mkdir -p "$T/work" "$T/out"
python3 "$KIT" init --input "$T/input" --work "$T/work" --out "$T/out" >/dev/null
cp "$ROOT/examples/minimal/work/ledger.json" "$ROOT/examples/minimal/work/draft.md" "$T/work/"
python3 "$KIT" build --no-render --input "$T/input" --work "$T/work" --out "$T/out" > "$T/clean.log"
grep -q "status=complete errors=0" "$T/clean.log" && echo "PASS clean example builds with 0 errors" || { echo "FAIL clean"; cat "$T/clean.log"; exit 1; }
python3 - "$T/work" <<'PY'
import json, sys
w = sys.argv[1]
L = json.load(open(w + "/ledger.json"))
c = {x["id"]: x for x in L["claims"]}
c["C2"]["evidence"][0]["quote"] = "Average mass loss was 0.42 mg/cm2 for the coated coupons"   # paraphrase
c["C3"]["evidence"][0]["source_id"] = "EX-P004"                                                 # wrong anchor
c["C5"]["claim"] = "The coating causes a chloride barrier, as proven by the authors."           # causal on grade C
c["C6"]["claim"] = "Silane films are widely known to slow chloride ingress."                   # generalisation, 1 source
json.dump(L, open(w + "/ledger.json", "w"), ensure_ascii=False)
d = open(w + "/draft.md").read()
d = d.replace("0.42 mg/cm2", "0.24 mg/cm2")                                                       # changed number
d = d.replace("（0.95 mg/cm2）", "（-0.95 mg/cm2）")                                                # flipped sign
d += "\n涂层使钢的使用寿命延长了 5.5 倍。\n"                                                       # untagged invented fact
open(w + "/draft.md", "w").write(d)
PY
python3 "$KIT" check --input "$T/input" --work "$T/work" --out "$T/out" > "$T/faulty.log" || true
fail=0
for pat in "quote not found in EX-P004" "quote is not in EX-P004 but is in EX-P005" "strong/causal wording" "generalising wording" "number 0.24" "number -0.95" "without a claim tag"; do
  if grep -q "$pat" "$T/faulty.log"; then echo "PASS caught: $pat"; else echo "FAIL missed: $pat"; fail=1; fi
done
[ $fail -eq 0 ] || { cat "$T/faulty.log"; exit 1; }
echo "ALL SELF-TESTS PASSED ($T)"
