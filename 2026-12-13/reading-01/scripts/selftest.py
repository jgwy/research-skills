#!/usr/bin/env python3
"""Known-truth self-test: builds a synthetic two-column paper PDF (PyMuPDF) and scores the parser on it.

  python3 selftest.py [--work /app/work/selftest] [--keep]

Checks (each pass/fail): header/footer removed, two columns detected, reading order (left column before right,
no line interleaving), title, authors, abstract, numbered headings with levels, ruled table grid with exact cells,
caption-anchored table label, display equation with its number and a subscript, footnote, reference count,
and the OCR route on a rasterised copy (when tesseract exists). All content is synthetic.
"""
import argparse, json, os, shutil, sys

sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LEFT = ["Alpha line one of the left column begins",
        "Alpha line two continues the same paragraph",
        "Alpha line three ends the first paragraph."]
RIGHT = ["Beta line one opens the right column with",
         "Beta line two continues the right column",
         "Beta line three closes the right paragraph."]


def build(path):
    import fitz
    doc = fitz.open()
    for pno in range(2):
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((50, 40), "Synthetic Journal of Parsing Tests, vol. 1", fontsize=8)
        pg.insert_text((540, 40), str(pno + 1), fontsize=8)
        pg.insert_text((50, 815), "https://example.org/synthetic-doi-0000", fontsize=8)
        if pno == 0:
            pg.insert_text((50, 90), "A Synthetic Two-Column Paper for Parser Checks", fontsize=18, fontname="helvetica-bold")
            pg.insert_text((50, 115), "Ann Example^1, Bo Sample^2 and Cy Test^1", fontsize=10)
            pg.insert_text((50, 130), "1 Department of Testing, Example University, Nowhere", fontsize=8)
            pg.insert_text((50, 160), "Abstract. This synthetic abstract states that the parser must keep reading order.", fontsize=10)
            y0 = 200
            pg.insert_text((50, y0), "1 Introduction", fontsize=11, fontname="helvetica-bold")
            for i, t in enumerate(LEFT):
                pg.insert_text((50, y0 + 18 + 13 * i), t[:62], fontsize=9.5)
            pg.insert_text((310, y0), "2 Methods", fontsize=11, fontname="helvetica-bold")
            for i, t in enumerate(RIGHT):
                pg.insert_text((310, y0 + 18 + 13 * i), t[:62], fontsize=9.5)
            pg.insert_text((310, y0 + 70), "2.1 Model", fontsize=10, fontname="helvetica-bold")
            pg.insert_text((330, y0 + 95), "E = m c", fontsize=10)
            pg.insert_text((362, y0 + 98), "0", fontsize=7)
            pg.insert_text((520, y0 + 95), "(1)", fontsize=10)
            for i in range(14):
                pg.insert_text((50, y0 + 70 + 13 * i), "Filler left sentence %d keeps it long." % (i + 1), fontsize=9.5)
                pg.insert_text((310, y0 + 125 + 13 * i), "Filler right sentence %d keeps it long." % (i + 1), fontsize=9.5)
            pg.insert_text((50, 790), "* Corresponding author footnote text for the synthetic paper.", fontsize=7)
        else:
            pg.insert_text((50, 80), "Table 1. Synthetic results with two groups.", fontsize=9, fontname="helvetica-bold")
            rows = [["Group", "n", "Mean"], ["Control", "12", "3.45"], ["Treated", "13", "4.10"]]
            xs = [50, 250, 400]
            for r, row in enumerate(rows):
                y = 100 + 18 * r
                pg.draw_line((48, y - 12), (545, y - 12), width=0.6)
                for c, v in enumerate(row):
                    pg.insert_text((xs[c], y), v, fontsize=9)
            pg.draw_line((48, 100 + 18 * 3 - 12), (545, 100 + 18 * 3 - 12), width=0.6)
            pg.insert_text((50, 200), "References", fontsize=11, fontname="helvetica-bold")
            for i in range(3):
                pg.insert_text((50, 220 + 14 * i), "%d. Author%d A. A synthetic reference title. J Test. 20%02d;%d:1-2." % (i + 1, i, 10 + i, i + 1), fontsize=8)
    doc.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work/selftest")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    pdf = os.path.join(a.work, "synthetic.pdf")
    build(pdf)
    import docparse as DP
    res = DP.parse_pdf(pdf, os.path.join(a.work, "out"), os.path.join(a.work, "w"))
    DP.write_outputs(res, os.path.join(a.work, "out"))
    body = [b for b in res["blocks"] if b["role"] not in ("header", "footer")]
    text = " ".join(b["text"] for b in body)
    checks = {}
    checks["header_footer_removed"] = len(res["headers_footers_removed"]) >= 4 and "Synthetic Journal" not in text
    checks["two_columns_p1"] = res["pages"][0]["columns"] == 2
    ia = text.find("Alpha line three"); ib = text.find("Beta line one")
    checks["reading_order_left_then_right"] = 0 <= ia < ib
    checks["no_interleaving"] = "Alpha line one of the left column begins Alpha line two continues" in text
    m = res["metadata"]
    checks["title"] = (m.get("title") or "").startswith("A Synthetic Two-Column Paper")
    checks["authors"] = len(m.get("authors") or []) >= 3
    checks["abstract"] = "keep reading order" in (m.get("abstract") or "")
    lv = {s["title"].split()[0]: s["level"] for s in res["sections"]}
    checks["heading_levels"] = lv.get("1") == 1 and lv.get("2") == 1 and lv.get("2.1") == 2
    t = res["tables"][0] if res["tables"] else {"cells": [], "label": ""}
    checks["table_label"] = t["label"] == "Table 1"
    checks["table_cells_exact"] = [r[:3] for r in t["cells"]] == [["Group", "n", "Mean"], ["Control", "12", "3.45"], ["Treated", "13", "4.10"]]
    eq = res["equations"][0] if res["equations"] else {}
    checks["equation_number"] = eq.get("number") == "1"
    checks["equation_subscript"] = "_{0}" in eq.get("linear", "") or "^{0}" in eq.get("linear", "")
    checks["footnote"] = any(b["role"] == "footnote" for b in res["blocks"])
    checks["references_3"] = len(res["references"]) == 3
    if shutil.which("tesseract"):
        import fitz
        src = fitz.open(pdf); out = fitz.open()
        for p in src:
            pix = p.get_pixmap(dpi=200)
            np_ = out.new_page(width=p.rect.width, height=p.rect.height)
            np_.insert_image(np_.rect, pixmap=pix)
        scan = os.path.join(a.work, "synthetic_scan.pdf")
        out.save(scan)
        r2 = DP.parse_pdf(scan, os.path.join(a.work, "out_scan"), os.path.join(a.work, "w2"))
        t2 = " ".join(b["text"] for b in r2["blocks"])
        checks["ocr_route_used"] = all(p.get("ocr") for p in r2["pages"])
        checks["ocr_reading_order"] = 0 <= t2.find("Alpha line three") < t2.find("Beta line one")
    else:
        checks["ocr_route_used"] = "skipped (no tesseract)"
    passed = sum(1 for v in checks.values() if v is True)
    total = sum(1 for v in checks.values() if isinstance(v, bool))
    print(json.dumps({"passed": passed, "total": total, "checks": checks}, indent=1))
    if not a.keep:
        shutil.rmtree(a.work, ignore_errors=True)


if __name__ == "__main__":
    main()
