#!/usr/bin/env bash
# Self-test on the SYNTHETIC example: the reader indexes the material, the grounding check passes the clean
# example manuscript and flags seeded defects. Usage: bash tests/selftest.sh (python3, no network, temp dir only)
set -euo pipefail
SK="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"
export W01_INPUT="$SK/examples/minimal/input" W01_WORK="$T/work" W01_OUTPUT="$T/output"
mkdir -p "$W01_OUTPUT"
python3 -B "$SK/scripts/read_material.py" > "$T/digest.txt"
grep -q "EX-P003" "$T/digest.txt" || { echo "FAIL: reader did not print unit ids"; exit 1; }
[ -z "$(ls -A "$W01_OUTPUT")" ] || { echo "FAIL: reader wrote to the output dir"; exit 1; }
python3 -B "$SK/scripts/ground.py" "$SK/examples/minimal/manuscript.md" > "$T/clean.txt"
grep -q "(0 with numbers not in the material)" "$T/clean.txt" || { echo "FAIL: clean example has unsourced numbers"; cat "$T/clean.txt"; grep -A3 "numbers not" "$W01_WORK/grounding_sheet.md"; exit 1; }
cp "$SK/examples/minimal/manuscript.md" "$T/seeded.md"
printf '\n## Seeded\nThe rate fell to 0.09 mm/y at 60 um. Thicker coatings therefore protected the steel because they sealed every pore.\n' >> "$T/seeded.md"
python3 -B "$SK/scripts/ground.py" "$T/seeded.md" > "$T/seeded.txt"
grep -q "0.09" "$W01_WORK/grounding_sheet.md" || { echo "FAIL: seeded number not flagged"; exit 1; }
grep -q "therefore" "$W01_WORK/grounding_sheet.md" || { echo "FAIL: seeded causal wording not flagged"; exit 1; }
echo "SELFTEST PASS ($T)"
