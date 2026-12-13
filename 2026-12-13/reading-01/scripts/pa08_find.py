#!/usr/bin/env python3
"""Look things up in the parse (use this instead of writing your own PDF code).

  python3 pa08_find.py grep "REGEX" [--role paragraph|heading|caption|table|equation|reference|footnote|abstract] [--page N] [--max 12]
  python3 pa08_find.py show p3-b04 [p3-b05 ...]      full text of blocks (verbatim, for quoting)
  python3 pa08_find.py table T2                       one table as Markdown + notes + warnings
  python3 pa08_find.py page 5                         page outline: every block id, role, column, first words
  python3 pa08_find.py section "Methods"              blocks of the section whose title matches
  python3 pa08_find.py refs "Smith|2019"              reference entries matching
  python3 pa08_find.py raw 5                          poppler 'pdftotext -layout' text of page 5 (cross-check only)
  python3 pa08_find.py ocr 3 [X0 Y0 X1 Y1] [--dpi 400] [--psm 6]   re-OCR a scanned page region (PDF points)
Options: --doc STEM (when the case has several PDFs), --out /app/output. Output is capped at ~3500 chars.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys

sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
CAP = 3500


def load(out, stem=None):
    fs = sorted(glob.glob(os.path.join(out, "parsed", "*.structure.json")))
    if not fs:
        sys.exit("no parse found under %s/parsed; run pa08_prepare.py first" % out)
    if stem:
        fs = [f for f in fs if os.path.basename(f).startswith(stem)] or fs
    return json.load(open(fs[0], encoding="utf-8")), fs


def emit(lines):
    s, n = "", 0
    for l in lines:
        if len(s) + len(l) + 1 > CAP:
            s += "\n[... %d more lines cut; narrow the query]" % (len(lines) - n)
            break
        s += l + "\n"; n += 1
    print(s.rstrip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["grep", "show", "table", "page", "section", "refs", "raw", "ocr"])
    ap.add_argument("--dpi", type=int, default=400)
    ap.add_argument("--psm", default="6")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--role", default=None)
    ap.add_argument("--page", type=int, default=None)
    ap.add_argument("--max", type=int, default=12)
    ap.add_argument("--doc", default=None)
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    d, fs = load(a.out, a.doc)
    if len(fs) > 1 and not a.doc:
        print("(several documents: %s; using %s; pass --doc STEM)" % (", ".join(os.path.basename(f).split(".")[0] for f in fs), d["stem"]))
    blocks = d.get("blocks", [])
    L = []
    if a.cmd == "grep":
        rx = re.compile(" ".join(a.args), re.I)
        n = 0
        for b in blocks:
            if a.role and b["role"] != a.role or a.page and b["page"] != a.page:
                continue
            m = rx.search(b["text"])
            if m:
                s = max(0, m.start() - 160); e = min(len(b["text"]), m.end() + 200)
                L.append("[%s] p%d %s sec=%s: ...%s..." % (b["id"], b["page"], b["role"], b.get("section"), b["text"][s:e]))
                n += 1
                if n >= a.max:
                    break
        for t in d.get("tables", []):
            if a.role and a.role!="table":continue
            provenance=t.get("row_sources",[])
            for i,row in enumerate(t["cells"]):
                location=provenance[i] if i<len(provenance) else {"page":t["page"],"block_id":t.get("block_id"),"source_row":i+1}
                if (not a.page or a.page==location['page']) and rx.search(" ".join(row)):
                    L.append(f"[{t['id']}:r{i+1}] {t['label']} p{location['page']} {location.get('block_id') or ''} source row {location['source_row']}: "+" | ".join(row))
                    if len(L)>=a.max:break
            if rx.search(t["caption"]) and (not a.page or a.page==t["page"]):
                L.append(f"[{t['id']}] {t['caption']} p{t['page']}")
        if not L:
            L.append("no match")
    elif a.cmd == "show":
        bm = {b["id"]: b for b in blocks}
        for bid in a.args:
            b = bm.get(bid)
            if not b:
                L.append("[%s] not found" % bid); continue
            L.append("[%s] page %d col %s role %s section %s bbox %s src %s%s" % (b["id"], b["page"], b["col"], b["role"], b.get("section"),
                                                                                 [round(v) for v in b["bbox"]], b.get("src"), (" conf %s low-conf words %s" % (b.get("conf"), b.get("low_conf_words"))) if b.get("src") == "ocr" else ""))
            L.append(b["text"])
            if b["marked"] != b["text"]:
                L.append("(with sup/sub markup) " + b["marked"])
            if b.get("continues") or b.get("continued_by"):
                L.append("(paragraph %s: %s%s; a quote across the break cites %s)" % (b.get("para"), ("continues " + b["continues"]) if b.get("continues") else "",
                         ("; continues in " + b["continued_by"]) if b.get("continued_by") else "", b.get("para")))
    elif a.cmd == "table":
        import tables as TB
        for t in d.get("tables", []):
            if t["id"] in a.args or t["label"].lower().replace(" ", "") in [x.lower().replace(" ", "") for x in a.args]:
                L.append("%s | %s | pages %s | bbox %s | %dx%d | header rows %d | %s | csv %s" % (t["id"], t["label"], t["pages"], t["bbox"], t["n_rows"], t["n_cols"],
                                                                                         t["header_rows"], t["method"], t.get("csv")))
                L.append("caption: " + t["caption"])
                L += TB.to_markdown(t.get("cells_marked") or t["cells"], t["header_rows"]).splitlines()
                if t.get("cells_marked"):
                    L.append("(^{...} = superscript, _{...} = subscript; plain cell text is in the CSV)")
                for nt in t.get("notes", []):
                    L.append("note: " + nt)
                for w in t["warnings"]:
                    L.append("WARNING: " + w)
                if t.get("spans"):
                    L.append("spanning/merged cells: %s" % json.dumps(t["spans"][:12], ensure_ascii=False))
    elif a.cmd == "page":
        p = int(a.args[0])
        pi = next((x for x in d.get("pages", []) if x["page"] == p), None)
        if pi:
            L.append("page %d: %d column(s) %s, chars %s, OCR %s, coverage %s %s" % (p, pi["columns"], pi["column_ranges"], pi["text_chars"], pi.get("ocr"),
                                                                                pi.get("coverage_vs_pdftotext"), pi.get("note") or ""))
        for b in blocks:
            if b["page"] == p:
                L.append("[%s] col%s %-10s y%4d %s" % (b["id"], b["col"], b["role"], b["bbox"][1], b["text"][:110]))
    elif a.cmd == "section":
        rx = re.compile(" ".join(a.args), re.I)
        secs = [s for s in d.get("sections", []) if rx.search(s["title"])]
        if not secs:
            L.append("no section title matches; sections: " + " | ".join(s["title"][:40] for s in d.get("sections", [])))
        else:
            sid = secs[0]["id"]
            kids = {sid}
            for s in d.get("sections", []):
                if s.get("parent") in kids:
                    kids.add(s["id"])
            L.append("section %s '%s' (level %d, p%d)" % (sid, secs[0]["title"], secs[0]["level"], secs[0]["page"]))
            for b in blocks:
                if b.get("section") in kids:
                    L.append("[%s] p%d %s: %s" % (b["id"], b["page"], b["role"], b["text"][:300]))
    elif a.cmd == "refs":
        rx = re.compile(" ".join(a.args) or ".", re.I)
        for r in d.get("references", []):
            if rx.search(r["text"]):
                L.append("[%s] p%d %s: %s" % (r["id"], r["page"], r["block_id"], r["text"][:300]))
    elif a.cmd == "raw":
        p = int(a.args[0])
        src = d.get("file")
        pi = next((x for x in d.get("pages", []) if x["page"] == p), {})
        if pi.get("ocr"):
            L.append("page %d is a scan (no text layer): use 'pa08_find.py page %d' (OCR blocks) or 'pa08_find.py ocr %d X0 Y0 X1 Y1'" % (p, p, p))
        elif shutil.which("pdftotext") and src and os.path.exists(src):
            L = subprocess.run(["pdftotext", "-layout", "-f", str(p), "-l", str(p), src, "-"], capture_output=True, text=True, timeout=30).stdout.splitlines()
        else:
            L.append("pdftotext not available")
    elif a.cmd == "ocr":
        # re-OCR one page region (PDF points, origin top-left) at higher dpi; one call, no custom code needed
        import pdflines as PL
        p = int(a.args[0])
        box = [float(x) for x in a.args[1:5]] if len(a.args) >= 5 else None
        if not PL.ocr_available():
            L.append("tesseract not available: report the region as unreadable")
        else:
            doc, info = PL.open_pdf(d.get("file"))
            import fitz
            page = doc[p - 1]
            clip = fitz.Rect(*box) if box else page.rect
            pix = page.get_pixmap(dpi=a.dpi, clip=clip)
            wd = a.work if os.path.isdir(a.work) else a.out
            png = os.path.join(wd, "pa08_ocr_%d.png" % os.getpid())
            pix.save(png)
            PL.preprocess_png(png)
            r = subprocess.run(["tesseract", png, "stdout", "-l", PL.ocr_langs(), "--psm", a.psm, "tsv"], capture_output=True, timeout=50)
            r.stdout = r.stdout.decode("utf-8", "replace")
            rows = [x.split("\t") for x in r.stdout.splitlines()[1:]]
            lines, confs = {}, {}
            for c in rows:
                if len(c) >= 12 and c[0] == "5" and c[11].strip():
                    k = (c[2], c[3], c[4])
                    lines.setdefault(k, []).append(c[11]); confs.setdefault(k, []).append(float(c[10]))
            for k in lines:
                cf = confs[k]
                low = [w for w, q in zip(lines[k], cf) if q < 60]
                L.append("[conf %3.0f] %s%s" % (sum(cf) / len(cf), " ".join(lines[k]), ("   low-confidence: " + ", ".join(low)) if low else ""))
            L.append("(re-OCR of page %d %s at %d dpi, psm %s; quote OCR text with block_id 'page %d' only if it is not in the parse)" % (
                p, [round(v) for v in clip], a.dpi, a.psm, p))
            try:
                os.remove(png)
            except OSError:
                pass
    emit(L)


if __name__ == "__main__":
    main()
