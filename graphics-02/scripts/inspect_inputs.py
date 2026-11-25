#!/usr/bin/env python3
"""inspect_inputs 1.1.0 - one-call survey of /input for a figure case, plus an honest early result.json.

  python3 inspect_inputs.py [/input/case.json] [--out /app/output] [--work /app/work]

Prints (compactly, < 7 KB): case fields, output_contract, workorder(s), every file with size; for tables the
columns, row count, empty cells and the first rows (with their file row numbers); for PDFs the page count and the
figure-legend lines (full text saved to /app/work/text/<name>.txt for grep); for SVGs a hint to run svg_tool.py.
Writes /app/output/result.json with every contract field present and status "in_progress" so that a cap hit still
leaves a valid, honest file.
"""
import csv, io, json, os, re, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from figkit import contract_names, load_table, read_raw, scan_blocks  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
case_path = args[0] if args else "/input/case.json"
out_dir = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "/app/output"
work = sys.argv[sys.argv.index("--work") + 1] if "--work" in sys.argv else "/app/work"
root = os.path.dirname(case_path)
os.makedirs(out_dir, exist_ok=True)
os.makedirs(os.path.join(work, "text"), exist_ok=True)

case = json.load(open(case_path, encoding="utf-8"))
contract = contract_names(case.get("output_contract")) or ["case_id", "status", "editable_source", "export_artifact",
                                           "content_map", "compliance_checks", "exceptions"]
print("== case.json (%s)" % case_path)
s = json.dumps(case, ensure_ascii=False, indent=1)
print(s[:2200] + ("\n... (truncated, %d chars)" % len(s) if len(s) > 2200 else ""))
print("== output_contract:", contract)

files = []
for dp, dn, fn in os.walk(root):
    for f in sorted(fn):
        files.append(os.path.join(dp, f))
print("== files under %s" % root)
for f in files:
    print("  %8d  %s" % (os.path.getsize(f), f))

for f in files:
    ext = os.path.splitext(f)[1].lower()
    base = os.path.basename(f)
    if f == case_path:
        continue
    if ext == ".json" and ("workorder" in base.lower() or "order" in base.lower() or "/artifacts/" in f):
        try:
            s = json.dumps(json.load(open(f, encoding="utf-8")), ensure_ascii=False, indent=1)
        except Exception as ex:
            s = "unreadable json: %s" % ex
        print("== workorder/artifact %s\n%s" % (f, s[:2000]))
    elif ext in (".csv", ".tsv", ".xlsx", ".xlsm"):
        sheets = [None]
        if ext in (".xlsx", ".xlsm"):
            try:
                import openpyxl
                sheets = openpyxl.load_workbook(f, read_only=True).sheetnames
            except Exception:
                try:  # stdlib: sheet names from the workbook XML
                    import zipfile, xml.etree.ElementTree as ET
                    wbx = ET.fromstring(zipfile.ZipFile(f).read("xl/workbook.xml"))
                    sheets = [e.get("name") for e in wbx.iter() if e.tag.endswith("}sheet")] or [None]
                except Exception:
                    sheets = [None]
        for sh in sheets[:12]:
            try:
                meta = {}
                raw = read_raw({"path": f, "sheet": sh}, meta)
                blocks = scan_blocks(raw, meta.get("sheet"))
            except Exception as ex:
                print("== table %s [%s]: %s" % (base, sh, ex))
                continue
            print("== table %s%s: %d non-empty rows, %d block(s)" % (base, (" sheet=%r" % sh) if sh else "",
                  sum(1 for _, r in raw if any(str(v).strip() for v in r if v is not None)), len(blocks)))
            for b in blocks[:8]:
                if b.get("note"):
                    print("   [text] %s" % b["title"])
                    continue
                print("   [block %s] %s" % (b["range"], b["title"] or "(no title row)"))
                print("     header (%d row%s): %s" % (b["header_rows"], "s" if b["header_rows"] > 1 else "",
                      json.dumps(b["header"], ensure_ascii=False)[:400]))
                print("     %d data rows, shape=%s, numeric cols=%d, blank cells=%d; first: %s" % (
                      b["n_rows"], b["shape"], len(b["numeric_cols"]), b["blank_cells"],
                      json.dumps([str(v) for v in b["first_row"]], ensure_ascii=False)[:240]))
                sg = dict(b["suggest"], path=f)
                print("     data_source: %s" % json.dumps(sg, ensure_ascii=False)[:400])
            if len(blocks) > 8:
                print("   ... %d more blocks" % (len(blocks) - 8))
    elif ext == ".pdf":
        txt = os.path.join(work, "text", os.path.splitext(base)[0] + ".txt")
        try:
            subprocess.run(["pdftotext", "-layout", f, txt], timeout=50, check=True)
            body = open(txt, encoding="utf-8", errors="replace").read()
        except Exception:
            body = ""
            try:
                import fitz
                d = fitz.open(f)
                body = "\f".join(p.get_text() for p in d)
                open(txt, "w", encoding="utf-8").write(body)
            except Exception as ex:
                print("== pdf %s: no text extractor (%s)" % (base, ex))
        pages = body.count("\f") + 1 if body else 0
        print("== pdf %s pages=%d chars=%d -> %s" % (base, pages, len(body), txt))
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        print("   first lines:", " / ".join(lines[:3])[:400])
        hits = [ln for ln in lines if re.search(r"\b(Fig\.?|Figure|Extended Data Fig|Supplementary Fig|Table)\s*\d", ln)]
        for ln in hits[:25]:
            print("   >", ln[:200])
        if len(hits) > 25:
            print("   ... %d more figure/table mentions (grep %s)" % (len(hits) - 25, txt))
    elif ext == ".svg":
        print("== svg %s: existing drawing -> python3 scripts/svg_tool.py inventory %s  (and audit --values ...)" % (base, f))
    elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        print("== image %s: not read here; use the source data/SVG, or OCR (tesseract) for text" % base)

res_path = os.path.join(out_dir, "result.json")
if not os.path.exists(res_path):
    res = {}
    for k in contract:
        res[k] = None
    res["case_id"] = case.get("case_id")
    if "status" in res or "status" in contract:
        res["status"] = "in_progress"
    for k in contract:
        if res.get(k) is None:
            res[k] = "pending: not produced yet (run stopped before this field was filled)"
    res["_note"] = "early placeholder written by inspect_inputs.py; finalize.py overwrites it"
    json.dump(res, open(res_path, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("== wrote placeholder", res_path)
