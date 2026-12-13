#!/usr/bin/env python3
"""Self-check of the cleaning deliverables. Prints PASS/WARN/FAIL lines and exits 1 on any FAIL.

  python3 check_output.py [--case /input/case.json] [--out /app/output]

Checks: contract keys and case_id, status value, row coverage (every input row appears once in cleaned_table),
no invented numbers (a standardised value always has a raw value), missing values stay empty, every change has a
known rule id, every duplicate points at an existing representative, claims carry kind/evidence/source_id/location.
"""
import argparse
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULE_IDS = {r["id"] for r in json.load(open(os.path.join(HERE, "..", "resources", "rules.json"), encoding="utf-8"))["rules"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    fails, warns = [], []
    case = json.load(open(a.case, encoding="utf-8"))
    rp = os.path.join(a.out, "result.json")
    try:
        res = json.load(open(rp, encoding="utf-8"))
    except Exception as e:
        print("FAIL result.json unreadable: %s" % e)
        sys.exit(1)
    contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
    for k in contract:
        if k not in res:
            fails.append("contract key missing: %s" % k)
        elif res[k] in (None, "", {}) and k not in ("uncertainties", "claims"):
            warns.append("contract key empty: %s" % k)
        elif isinstance(res[k], dict) and res[k].get("see") == "result":
            warns.append("contract key '%s' only points to result (fill it via agent_notes.json contract_fields)" % k)
    if res.get("case_id") != case.get("case_id"):
        fails.append("case_id %r != %r" % (res.get("case_id"), case.get("case_id")))
    if res.get("status") not in ("answered", "partial", "insufficient_evidence", "input_error"):
        warns.append("status %r is not one of answered|partial|insufficient_evidence|input_error" % res.get("status"))
    ct = os.path.join(a.out, "cleaned_table.csv")
    if res.get("status") != "input_error":
        if not os.path.exists(ct):
            fails.append("cleaned_table.csv missing")
        else:
            rows = list(csv.DictReader(open(ct, encoding="utf-8")))
            ids = [r["row_id"] for r in rows]
            n_in = (res.get("result") or {}).get("summary", {}).get("input_rows")
            if n_in is not None and n_in != len(rows):
                fails.append("row coverage: %s input rows vs %d cleaned rows" % (n_in, len(rows)))
            if len(set(ids)) != len(ids):
                fails.append("duplicate row_id in cleaned_table")
            for r in rows:
                has_val = r["value"] != "" or r["value_min"] != ""
                if has_val and r["value_raw"] == "" and "R25" not in r["rule_ids"]:
                    fails.append("row %s has a standardised value but no raw value (invented?)" % r["row_id"])
                if r["value_kind"] in ("missing", "below_detection", "unparsed") and has_val:
                    fails.append("row %s: %s value was filled" % (r["row_id"], r["value_kind"]))
                for rid in filter(None, r["rule_ids"].split(";")):
                    if rid not in RULE_IDS:
                        fails.append("row %s: unknown rule id %s" % (r["row_id"], rid))
                if r["dup_status"] == "duplicate" and r["duplicate_of"] not in ids:
                    fails.append("row %s duplicate_of %s not found" % (r["row_id"], r["duplicate_of"]))
            print("INFO cleaned rows=%d, in stats=%d, duplicates=%d, review-linked=%d" % (
                len(rows), sum(r["include_in_stats"] == "1" for r in rows), sum(r["dup_status"] == "duplicate" for r in rows),
                sum(any(x in r["rule_ids"] for x in ("R13", "R23", "R28", "R32", "R33", "R34", "R42", "R52", "R53", "R60", "R61")) for r in rows)))
        cl = os.path.join(a.out, "change_log.csv")
        if os.path.exists(cl):
            for c in csv.DictReader(open(cl, encoding="utf-8")):
                if c["rule_id"] not in RULE_IDS:
                    fails.append("change %s has unknown rule %s" % (c["change_id"], c["rule_id"]))
        else:
            fails.append("change_log.csv missing")
        for f in ("review_queue.csv", "stats_table.csv", "report.md", "field_mapping.json"):
            if not os.path.exists(os.path.join(a.out, f)):
                fails.append("%s missing" % f)
    for i, c in enumerate(res.get("claims") or []):
        if not isinstance(c, dict) or not all(k in c for k in ("kind", "evidence", "source_id", "location")):
            warns.append("claim %d lacks kind/evidence/source_id/location" % i)
            break
    if not res.get("uncertainties") and res.get("status") == "answered":
        warns.append("no uncertainties listed - is nothing unresolved? (say so explicitly if true)")
    for w in warns:
        print("WARN", w)
    for f in fails[:40]:
        print("FAIL", f)
    print("RESULT", "FAIL" if fails else "PASS", "(%d fails, %d warnings)" % (len(fails), len(warns)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
