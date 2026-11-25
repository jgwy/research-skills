#!/bin/bash
# citekit self-test on the synthetic example (no network, < 5 s). Prints SELFTEST PASS or the failing check.
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/ckself.XXXXXX")
export CK_INPUT="$HERE/examples/minimal/input" CK_OUTPUT="$T/out" CK_WORK="$T/work"
python3 "$HERE/scripts/citekit.py" init > "$T/init.log" 2>&1 || { echo "FAIL init"; cat "$T/init.log"; exit 1; }
cp "$HERE/examples/minimal/decisions.example.json" "$T/work/decisions.json"
python3 "$HERE/scripts/citekit.py" build --quick > "$T/build.log" 2>&1 || { echo "FAIL build"; cat "$T/build.log"; exit 1; }
python3 - "$T" <<'PY'
import json, sys, re
t = sys.argv[1]
res = json.load(open(t + "/out/result.json"))
md = open(t + "/out/manuscript_revised.md").read()
fails = []
if res["summary"]["consistency"]["pass"] is not True: fails.append("consistency")
if res["summary"]["merged_records"] != 2: fails.append("merges=%s" % res["summary"]["merged_records"])
if "CITATION NEEDED" in md or "citation needed" in md: fails.append("placeholder not filled")
if "review of example coatings" in md.split("## References")[0]: fails.append("deleted paragraph still present")
for k in ("case_id", "deliverable", "evidence_map", "change_log", "status"):
    if k not in res: fails.append("missing key " + k)
if not re.search(r"<sup>\[4\]</sup>", md): fails.append("inserted citation not numbered 4")
print("SELFTEST " + ("PASS" if not fails else "FAIL " + ", ".join(fails)))
sys.exit(1 if fails else 0)
PY
rc=$?
# status of style requests: supported unchanged (complete); unsupported -> partial with the reason, also when a supported style is set
style_case() { # name, instruction sentence (empty = example instruction), style in decisions, expected status, text expected in status_reason
  mkdir -p "$T/$1/in" "$T/$1/work"; cp "$HERE"/examples/minimal/input/* "$T/$1/in/"
  python3 - "$HERE" "$T/$1" "$2" "$3" <<'PY'
import json, sys
here, d, instr, style = sys.argv[1:5]
c = json.load(open(here + "/examples/minimal/input/case.json"))
if instr: c["task_instruction"] = instr
json.dump(c, open(d + "/in/case.json", "w"))
x = json.load(open(here + "/examples/minimal/decisions.example.json"))
if style: x["style"] = style
else: x.pop("style")
json.dump(x, open(d + "/work/decisions.json.new", "w"))
PY
  CK_INPUT="$T/$1/in" CK_OUTPUT="$T/$1/out" CK_WORK="$T/$1/work" python3 "$HERE/scripts/citekit.py" init > /dev/null 2>&1
  mv "$T/$1/work/decisions.json.new" "$T/$1/work/decisions.json"
  CK_INPUT="$T/$1/in" CK_OUTPUT="$T/$1/out" CK_WORK="$T/$1/work" python3 "$HERE/scripts/citekit.py" build --quick > /dev/null 2>&1
  python3 - "$T/$1/out/result.json" "$1" "$4" "$5" <<'PY' || rc=1
import json, sys
r = json.load(open(sys.argv[1]))
ok = r["status"] == sys.argv[3] and sys.argv[4] in r["status_reason"]
print("style %s: %s %s" % (sys.argv[2], r["status"], "ok" if ok else "FAIL (expected %s, reason %s)" % (sys.argv[3], r["status_reason"])))
sys.exit(0 if ok else 1)
PY
}
style_case supported "" gbt7714 complete "proven"
style_case supported_ieee "Use IEEE citations." ieee complete "proven"
style_case journal_name "The study appeared in Nature; use numeric citations." vancouver complete "proven"
style_case chicago_set "Use Chicago author-date." gbt7714 partial "Chicago"
style_case chicago_unset "Use Chicago author-date." "" partial "Chicago"
style_case nature_style "Use the Nature reference style." vancouver partial "Nature"
style_case unknown_name "Format the list." acmsigplan partial "acmsigplan"
rm -rf "$T"
exit $rc
