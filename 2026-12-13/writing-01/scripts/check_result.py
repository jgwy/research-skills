#!/usr/bin/env python3
"""Check /app/output/result.json against the case's output_contract (optional helper).

Reports: JSON parses, case_id equals the case, every output_contract key present and non-empty, files named in
result.json exist in /app/output, manuscript.docx opens (python-docx, when installed) and its heading styles.
usage: python3 -B /skills/weekly-skill/scripts/check_result.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402


def main():
    case = C.read_json(os.path.join(C.INPUT, "case.json"), {}) or {}
    path = os.path.join(C.OUTPUT, "result.json")
    try:
        r = json.load(open(path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print("FAIL result.json: %s" % e)
        return 1
    ok = True
    if r.get("case_id") != case.get("case_id"):
        print("FAIL case_id %r != %r" % (r.get("case_id"), case.get("case_id")))
        ok = False
    for k in (case.get("output_contract") or {}):
        if k == "case_id":
            continue
        if k not in r or r[k] in (None, "", [], {}):
            print("FAIL contract key missing or empty: %s" % k)
            ok = False
    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)
        elif isinstance(o, str) and len(o) < 120 and o.lower().endswith((".md", ".docx", ".pdf", ".csv", ".json", ".png")):
            yield o
    for f in sorted(set(walk(r))):
        p = f if os.path.isabs(f) else os.path.join(C.OUTPUT, f)
        if not os.path.exists(p):
            print("WARN file named in result.json not found: %s" % f)
    dx = os.path.join(C.OUTPUT, "manuscript.docx")
    if os.path.exists(dx):
        try:
            import docx  # noqa: F401
            d = docx.Document(dx)
            hs = [(p.style.name, p.text[:50]) for p in d.paragraphs if p.style.name.startswith(("Heading", "Title"))]
            print("docx headings: " + "; ".join("%s=%s" % h for h in hs[:12]))
        except ImportError:
            print("docx present (python-docx not installed; not opened)")
        except Exception as e:  # noqa: BLE001
            print("FAIL manuscript.docx does not open: %s" % e)
            ok = False
    print("result.json contract: %s (%d bytes)" % ("OK" if ok else "FAIL", os.path.getsize(path)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
