#!/bin/bash
# Self-test: build the synthetic example in a temp dir and check the outputs. Usage: bash tests/run_selftest.sh
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
SK=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
mkdir -p "$T/work/kg" "$T/output"
cp "$SK"/examples/synthetic/graph.kg*.md "$T/work/"
export KG_WORK="$T/work/kg" KG_OUT="$T/output"
python3 "$SK/scripts/kgtool.py" init --case "$SK/examples/synthetic/input/case.json" > "$T/init.log"
python3 "$SK/scripts/kgtool.py" build --case "$SK/examples/synthetic/input/case.json" | tee "$T/build.log"
python3 - "$T/output/result.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
for k in ("case_id", "status", "result", "claims", "uncertainties"):
    assert k in r, k
assert r["status"] == "answered", r["status"]
g = r.get("graph") or r["result"]
n = {x["id"]: x for x in g["nodes"]}
assert n["S1.o1"]["members"] == ["S1.o1", "S2.o1"], "metric merge"
assert "S2.p1" in n and "S1.p1" in n, "specimens stay distinct"
qs = r.get("queries") or r["result"]["queries"]
assert sum(1 for q in qs if q["status"] == "answered") >= 3
print("SELFTEST PASS")
PY
rm -rf "$T"
