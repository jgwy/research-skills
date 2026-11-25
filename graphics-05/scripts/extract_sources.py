#!/usr/bin/env python3
"""extract_sources.py - turn every input file into searchable text with page markers, and summarise the case.

Usage: python3 extract_sources.py [--input /input] [--out /app/work/sources]
Writes <out>/<file>.txt ('=== page N ===' markers for PDFs) and <out>/INDEX.json, prints a short summary:
case.json keys, the figure workorder (full, if present), table headers, and per-file page/char counts.
PDF: pdftotext -> PyMuPDF -> pdfplumber -> pypdf. DOCX/XLSX/PPTX: stdlib zip XML. Images: tesseract OCR if present
(the model cannot view images). Every tool is optional; failures are listed, never fatal.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import zipfile

TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".tex", ".bib", ".ris", ".svg", ".py", ".r"}


def run(cmd, timeout=45):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return r.returncode, r.stdout.decode("utf-8", "replace")
    except Exception as e:
        return 1, str(e)


def pdf_text(p):
    if shutil.which("pdftotext"):
        import tempfile
        tmp = os.path.join(tempfile.mkdtemp(), "t.txt")
        rc, _ = run(["pdftotext", "-layout", p, tmp])
        if rc == 0 and os.path.exists(tmp):
            pages = open(tmp, encoding="utf-8", errors="replace").read().split("\f")
            if pages and not pages[-1].strip():
                pages = pages[:-1]
            if sum(len(x.strip()) for x in pages) > 50:
                return pages, "pdftotext"
    try:
        import fitz
        d = fitz.open(p)
        return [pg.get_text() for pg in d], "pymupdf"
    except Exception:
        pass
    try:
        import pdfplumber
        with pdfplumber.open(p) as d:
            return [(pg.extract_text() or "") for pg in d.pages], "pdfplumber"
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        return [(pg.extract_text() or "") for pg in PdfReader(p).pages], "pypdf"
    except Exception:
        pass
    return [], "no PDF text tool"


def zip_xml_text(p, members_re, para_tag):
    out = []
    with zipfile.ZipFile(p) as z:
        names = sorted([n for n in z.namelist() if re.match(members_re, n)],
                       key=lambda n: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", n)])
        for n in names:
            x = z.read(n).decode("utf-8", "replace")
            x = re.sub(r"</%s>" % para_tag, "\n", x)
            x = re.sub(r"<[^>]+>", "", x)
            out.append(x)
    return out


def xlsx_text(p):
    try:
        import openpyxl
        wb = openpyxl.load_workbook(p, data_only=True, read_only=True)
        pages = []
        for ws in wb.worksheets:
            rows = ["\t".join("" if v is None else str(v) for v in r) for r in ws.iter_rows(values_only=True)]
            pages.append("sheet %s\n" % ws.title + "\n".join(rows))
        return pages, "openpyxl"
    except Exception:
        pass
    with zipfile.ZipFile(p) as z:
        ss = []
        if "xl/sharedStrings.xml" in z.namelist():
            ss = [re.sub(r"<[^>]+>", "", m) for m in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8", "replace"), re.S)]
        pages = []
        for n in sorted(x for x in z.namelist() if x.startswith("xl/worksheets/sheet")):
            x = z.read(n).decode("utf-8", "replace")
            rows = []
            for row in re.findall(r"<row[^>]*>(.*?)</row>", x, re.S):
                cells = []
                for attrs, v in re.findall(r"<c([^>]*)>(?:.*?<v>(.*?)</v>)?.*?</c>", row, re.S):
                    cells.append(ss[int(v)] if 't="s"' in attrs and v.isdigit() and int(v) < len(ss) else v)
                rows.append("\t".join(cells))
            pages.append("sheet %s\n" % n + "\n".join(rows))
        return pages, "stdlib xlsx"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/work/sources")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    index, problems = [], []
    workorders, tables = [], []
    case = None
    for root, dirs, files in os.walk(a.input):
        dirs.sort()
        for fn in sorted(files):
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, a.input)
            ext = os.path.splitext(fn)[1].lower()
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", rel)
            pages, tool = [], ""
            try:
                if ext == ".pdf":
                    pages, tool = pdf_text(p)
                elif ext == ".docx":
                    pages, tool = zip_xml_text(p, r"word/document\.xml$", "w:p"), "stdlib docx"
                elif ext == ".pptx":
                    pages, tool = zip_xml_text(p, r"ppt/slides/slide\d+\.xml$", "a:p"), "stdlib pptx"
                elif ext in (".xlsx", ".xlsm"):
                    pages, tool = xlsx_text(p)
                elif ext in (".html", ".htm"):
                    t = open(p, encoding="utf-8", errors="replace").read()
                    t = re.sub(r"(?is)<(script|style).*?</\1>", "", t)
                    pages, tool = [re.sub(r"<[^>]+>", " ", t)], "html strip"
                elif ext in TEXT_EXT or ext == "":
                    pages, tool = [open(p, encoding="utf-8", errors="replace").read()], "text"
                elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"):
                    if shutil.which("tesseract"):
                        rc, out = run(["tesseract", p, "-", "-l", "eng"], timeout=55)
                        pages, tool = ([out], "tesseract OCR") if rc == 0 else ([], "tesseract failed")
                    else:
                        tool = "image (no OCR tool; the model cannot view images)"
                else:
                    tool = "skipped (binary type %s)" % ext
            except Exception as e:
                problems.append("%s: %s" % (rel, e))
            chars = sum(len(x) for x in pages)
            if pages:
                with open(os.path.join(a.out, safe + ".txt"), "w", encoding="utf-8") as f:
                    for i, pg in enumerate(pages, 1):
                        f.write("=== page %d ===\n%s\n" % (i, pg))
            if ext == ".pdf" and chars < 200:
                problems.append("%s: PDF has almost no text layer (%d chars); scanned? OCR with tesseract if present" % (rel, chars))
            index.append({"file": rel, "bytes": os.path.getsize(p), "pages": len(pages), "chars": chars, "tool": tool,
                          "text": (safe + ".txt") if pages else None})
            if fn == "case.json":
                try:
                    case = json.load(open(p, encoding="utf-8"))
                except Exception as e:
                    problems.append("case.json does not parse: %s" % e)
            if ext == ".json" and fn != "case.json" and re.search(r"work.?order|figure|spec|request|brief", fn, re.I):
                workorders.append((rel, open(p, encoding="utf-8", errors="replace").read()))
            if ext in (".csv", ".tsv", ".xlsx", ".xlsm") and pages:
                tables.append((rel, pages[0].splitlines()[:6]))
    json.dump(index, open(os.path.join(a.out, "INDEX.json"), "w"), indent=1)
    print("== files (%d) -> %s" % (len(index), a.out))
    for r in index:
        print("  %-60s %8d B  pages=%-3d chars=%-7d %s" % (r["file"][:60], r["bytes"], r["pages"], r["chars"], r["tool"]))
    if case is not None:
        print("== case.json keys: %s" % list(case.keys()))
        for k, v in case.items():
            s = json.dumps(v, ensure_ascii=False)
            print("  %s: %s" % (k, s[:700] + (" ...[cut, %d chars]" % len(s) if len(s) > 700 else "")))
    for rel, txt in workorders:
        print("== workorder %s (%d chars)" % (rel, len(txt)))
        print(txt[:2500] + ("\n...[cut: read the file for the rest]" if len(txt) > 2500 else ""))
    for rel, head in tables:
        print("== table %s first rows:" % rel)
        for h in head:
            print("  " + h[:200])
    if problems:
        print("== problems:")
        for p in problems:
            print("  " + p)


if __name__ == "__main__":
    main()
