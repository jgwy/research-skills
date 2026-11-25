#!/bin/sh
# Reproduce result.example.json from the synthetic case without touching /input or /app (paths overridable by env).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
T=${TMPDIR:-/tmp}/litqa-example; rm -rf "$T"; mkdir -p "$T/work/litqa" "$T/out"
export LITQA_INPUT="$HERE" LITQA_WORK="$T/work" LITQA_OUT="$T/out"
python3 "$HERE/../../scripts/litqa.py" prep
python3 "$HERE/../../scripts/litqa.py" read 1 > /dev/null
cp "$HERE/ans_1.json" "$T/work/litqa/ans_1.json"
python3 "$HERE/../../scripts/litqa.py" final
echo "outputs in $T/out (result.json, answers.md, evidence_check.json)"
