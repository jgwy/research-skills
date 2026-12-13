#!/usr/bin/env python3
"""docparse: one PDF -> structured, locator-keyed parse (Markdown + JSON + CSV tables + block index).

  python3 docparse.py FILE.pdf --out-dir /app/output/parsed --work /app/work/parse [--ocr auto|force|off] [--pages 1-5]

Pipeline: pdflines (text layer or OCR) -> header/footer removal -> column detection -> caption-anchored tables
-> figure regions -> equation zones -> reading order -> blocks -> document roles (title, authors, affiliations,
abstract, keywords, headings with levels, captions, footnotes, references) -> independent coverage check against
poppler's pdftotext. Every block has an id 'p<page>-b<nn>' and a bbox in PDF points (origin top-left).
"""
import argparse, csv, json, os, re, shutil, subprocess, sys, time
from collections import Counter

sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave __pycache__
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pdflines as PL  # noqa: E402
import layout as LY  # noqa: E402
import tables as TB  # noqa: E402
import docroles as DR  # noqa: E402
import eqspan as EQ  # noqa: E402
import logical as LG  # noqa: E402

FIG_CAP = re.compile(r"^\s*(Supplementary\s+|Extended\s+Data\s+)?(Fig\.?|Figure|FIGURE|Scheme|Chart|Plate|图)\s*([A-Z]?[0-9]+[A-Za-z]?)", re.I)


def parse_range(spec, n):
    if not spec:
        return list(range(n))
    out = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        a = int(a); b = int(b) if b else a
        out += list(range(a - 1, min(b, n)))
    return [p for p in out if 0 <= p < n]


def inside(l, r, tol=1.0):
    return l["x0"] >= r[0] - tol and l["x1"] <= r[2] + tol and l["y0"] >= r[1] - tol and l["y1"] <= r[3] + tol


def overlap_frac(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    return ix * iy / area


def figure_regions(gfx, w, h, lines):
    regs = [list(b) for b in gfx["images"] if 0.01 * w * h < (b[2] - b[0]) * (b[3] - b[1]) < 0.5 * w * h]  # page-size images = scans
    # vector graphics: cluster drawing rectangles
    rects = [r for r in gfx["rects"] if (r[2] - r[0]) * (r[3] - r[1]) < 0.6 * w * h]
    clusters = []
    for r in rects:
        for c in clusters:
            if r[0] < c[2] + 6 and r[2] > c[0] - 6 and r[1] < c[3] + 6 and r[3] > c[1] - 6:
                c[0], c[1], c[2], c[3] = min(c[0], r[0]), min(c[1], r[1]), max(c[2], r[2]), max(c[3], r[3])
                c[4] += 1
                break
        else:
            clusters.append([r[0], r[1], r[2], r[3], 1])
    for c in clusters:
        if c[4] >= 4 and (c[2] - c[0]) * (c[3] - c[1]) > 0.02 * w * h:
            body_in = sum(1 for l in lines if inside(l, c) and len(l["text"]) > 60)
            if body_in < 3:
                regs.append(c[:4])
    return regs


def _alnum(s):
    s = PL.fix_ligatures(s).lower()
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)
    return re.sub(r"[^0-9a-z\u00c0-\u024f\u0370-\u03ff\u4e00-\u9fff]+", "", s)


def mark_cells(cells, region_lines):
    """Re-insert ^{sup}/_{sub} markup (lost by word-level extraction) into table cells, token by token."""
    mp = {}
    for l in region_lines:
        for tok in l.get("marked", "").split():
            if "^{" in tok or "_{" in tok:
                plain = re.sub(r"\^\{([^}]*)\}|_\{([^}]*)\}", lambda m: m.group(1) or m.group(2) or "", tok)
                if plain and plain != tok:
                    mp[plain] = tok
    if not mp:
        return None
    out = []
    for r in cells:
        out.append([" ".join(mp.get(t, t) for t in (v or "").split()) for v in r])
    return out


def coverage_check(path, pno, our_text, k=10):
    """Independent check against poppler pdftotext: share of its words (letters/digits only, line-end hyphenation
    joined) that occur in our extraction of the page (order- and spacing-independent: measures dropped text).
    Returns (coverage, sample of reference words absent from our text)."""
    if not shutil.which("pdftotext"):
        return None, []
    try:
        ref = subprocess.run(["pdftotext", "-f", str(pno), "-l", str(pno), "-raw", path, "-"], capture_output=True,
                             text=True, timeout=20).stdout
    except Exception:
        return None, []
    oa = _alnum(our_text)
    ref = re.sub(r"-\s*\n\s*", "", PL.fix_ligatures(ref))
    toks = [t for t in (_alnum(w) for w in ref.split()) if len(t) >= 2]
    if len(toks) < 15:
        return None, []
    # word level, order-independent: measures dropped or garbled text (figure-internal labels count as dropped)
    hit, miss = 0, []
    toks = [t for t in toks if len(t) >= 4]
    for t in toks:
        if t in oa:
            hit += 1
        elif t not in miss and len(miss) < 20:
            miss.append(t)
    return round(hit / max(1, len(toks)), 3), miss


def parse_pdf(path, out_dir, work, ocr="auto", pages=None, time_budget=600):
    t0 = time.time()
    os.makedirs(out_dir, exist_ok=True); os.makedirs(work, exist_ok=True)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.splitext(os.path.basename(path))[0])[:60]
    doc, info = PL.open_pdf(path)
    res = {"file": path, "stem": stem, "backend": info["backend"], "pages_total": info["pages"], "encrypted": info["encrypted"],
           "pdf_metadata": info.get("metadata", {}), "errors": [], "warnings": []}
    if doc is None:
        res["errors"].append(info.get("error") or "cannot open PDF")
        res["status"] = "input_error"
        return res
    if info["encrypted"]:
        res["warnings"].append("PDF is encrypted (opened with empty user password; permissions may restrict copying)")
    plist = parse_range(pages, info["pages"])
    raw_pages, gfxs, quals, sizes = [], [], [], []
    for pno in plist:
        if time.time() - t0 > time_budget:
            res["warnings"].append("time budget reached: pages after %d not parsed" % (pno))
            break
        ls, gfx, q = PL.page_lines(path, doc, info, pno, force_ocr=(ocr == "force"), workdir=work) if ocr != "off" else \
            (lambda r: (r[0], r[1], {"page": pno + 1, "text_chars": sum(len(l["text"]) for l in r[0]), "garble": 0, "ocr": False,
                                     "ocr_conf": None, "note": "OCR disabled"}))(PL.lines_pymupdf(doc, pno) if info["backend"] == "pymupdf" else ([], {"images": [], "hrules": [], "vrules": [], "rects": []}))
        raw_pages.append(ls); gfxs.append(gfx); quals.append(q); sizes.append(PL.page_size(doc, info, pno))
    hf = LY.mark_headers_footers(raw_pages, sizes)
    allbody = [l for pl in raw_pages for l in pl if not l.get("role")]
    bsize = LY.body_size(allbody)
    res["body_font_size"] = bsize
    blocks_all, tables_all, figures_all, page_info = [], [], [], []
    prev_table = None
    for idx, pno in enumerate(plist[:len(raw_pages)]):
        try:
            w, h = sizes[idx]
            for l in raw_pages[idx]:
                if l.get("rotated") and not l.get("role"):
                    l["role"] = "margin_note"  # vertical side labels / watermarks
            lines = LY.merge_same_baseline(raw_pages[idx])
            gfx = gfxs[idx]
            cols = LY.detect_columns(lines, w)
            LY.assign_columns(lines, cols)
            # --- tables
            page_tables = []
            caps = [l for l in lines if not l.get("role") and TB.TAB_CAP.match(l["text"]) and
                    (l["bold"] or TB.CONT_RE.match(l["text"][TB.TAB_CAP.match(l["text"]).end():].lstrip(" .:—-")) or re.match(r"^\s*(Table|TABLE|表)\s*([A-Z]?[0-9]+[A-Za-z]?|[IVX]+)\s*[.:|—\-]", l["text"]) or
                     re.match(r"^\s*(Table|TABLE)\s*[A-Z]?[0-9]+\s*$", l["text"]) or
                     (re.match(r"^\s*表\s*[0-9]+[\s.:：、]", l["text"]) and len(l["text"]) < 80))]
            for cl in caps:
                if cl.get("role"):
                    continue
                # caption text may wrap: collect following lines of the caption paragraph
                capb = {"bbox": [cl["x0"], cl["y0"], cl["x1"], cl["y1"]], "col": cl["col"]}
                cap_lines = [cl]
                for l in sorted([l for l in lines if l["y0"] > cl["y0"] and abs(l["x0"] - cl["x0"]) < 3 * cl["size"] and not l.get("role")], key=lambda l: l["y0"]):
                    if l["y0"] - cap_lines[-1]["y1"] < 0.6 * l["size"] and abs(l["size"] - cl["size"]) < 0.6:
                        cap_lines.append(l)
                    else:
                        break
                capb["bbox"] = [min(l["x0"] for l in cap_lines), cl["y0"], max(l["x1"] for l in cap_lines), cap_lines[-1]["y1"]]
                region, how = TB.find_region(capb, lines, gfx["hrules"], w, h, cols)
                if region[3] - region[1] < 6:
                    continue
                for l in cap_lines:
                    l["role"] = "table_caption_line"
                words = PL.words_pymupdf(doc, pno, clip=None) if info["backend"] == "pymupdf" and not quals[idx].get("ocr") else \
                    [(l["x0"], l["y0"], l["x1"], l["y1"], l["text"]) for l in lines if l.get("role") in (None, "table_caption_line")]
                cands = []
                if info["backend"] == "pymupdf":
                    g = TB.fitz_grid(doc[pno], None, near=region)
                    if g:
                        cands.append(g)
                g2 = TB.build_grid(words, region, gfx["hrules"], bsize)
                if g2:
                    cands.append(g2)
                grid = TB.pick_best(cands, words, region) if cands else None
                if grid and grid.get("bbox"):
                    region = (min(region[0], grid["bbox"][0]), min(region[1], grid["bbox"][1]), max(region[2], grid["bbox"][2]), max(region[3], grid["bbox"][3]))
                notes = TB.table_notes(lines, region, bsize)
                extra = grid.get("extra_notes") if grid else None
                if grid and grid["cells"]:
                    grid["cells_marked"] = mark_cells(grid["cells"], [l for l in lines if inside(l, region, 1.5)])
                for l in lines:
                    if not l.get("role") and inside(l, region, 1.5):
                        l["role"] = "table_cell"
                for l in notes:
                    l["role"] = "table_note"
                label = TB.TAB_CAP.match(cl["text"]).group(0).strip()
                cap_text = LY.join_lines([l["text"] for l in cap_lines])
                t = {"label": label, "caption": cap_text, "page": pno + 1, "pages": [pno + 1],
                     "bbox": [round(v, 1) for v in region], "region_rule": how, "notes": (extra or []) + join_note_lines([l["text"] for l in notes]),
                     "cells": grid["cells"] if grid else [], "cells_marked": grid.get("cells_marked") if grid else None,
                     "spans": grid["spans"] if grid else [],
                     "header_rows": grid["header_rows"] if grid else 0, "method": grid["method"] if grid else "none",
                     "warnings": (grid["warnings"] if grid else ["no cells recovered: the table may be an image; read it from OCR or mark it unreadable"]),
                     "token_coverage": grid.get("token_coverage") if grid else None, "anchor_y": cl["y0"], "col": cl["col"], "continued": bool(TB.CONT_RE.search(cap_text[:60]))}
                page_tables.append(t)
            # captionless ruled table at the top of the page = continuation of the previous page's table
            if prev_table is not None and info["backend"] == "pymupdf":
                top_rules = [r for r in gfx["hrules"] if r[1] < 0.35 * h]
                claimed = [t["bbox"] for t in page_tables]
                if len(top_rules) >= 2 and not any(overlap_frac([top_rules[0][0], top_rules[0][1] - 1, top_rules[0][2], top_rules[0][1] + 1], c) > 0 for c in claimed):
                    body_lines = [l for l in lines if not l.get("role")]
                    ys = sorted(r[1] for r in top_rules)
                    region = (min(r[0] for r in top_rules) - 1, ys[0] - 0.5, max(r[2] for r in top_rules) + 1, ys[-1] + 0.5)
                    above = [l for l in lines if l["y1"] < region[1] and l.get("role") not in ("header", "footer")]
                    if any(overlap_frac(region, t["bbox"]) > 0.05 for t in page_tables):
                        above = [1]
                    if not above and prev_table["bbox"][3] > 0.7 * sizes[max(0, idx - 1)][1]:
                        grid = TB.fitz_grid(doc[pno], region) or TB.build_grid(PL.words_pymupdf(doc, pno), region, gfx["hrules"], bsize)
                        ncol_prev0 = max((len(r) for r in prev_table["cells"]), default=0)
                        if grid and grid["cells"] and abs(max(len(r) for r in grid["cells"]) - ncol_prev0) <= 1 and max(len(r) for r in grid["cells"]) >= 2:
                            for l in lines:
                                if not l.get("role") and inside(l, region, 1.5):
                                    l["role"] = "table_cell"
                            ncol_prev = max((len(r) for r in prev_table["cells"]), default=0)
                            ncol = max(len(r) for r in grid["cells"])
                            prev_table["pages"].append(pno + 1)
                            prev_table["cross_page"] = True
                            body = grid["cells"][1:] if grid["cells"] and prev_table["cells"] and grid["cells"][0] == prev_table["cells"][0] else grid["cells"]
                            sources=prev_table.setdefault("row_sources",[{"page":prev_table["page"],"block_id":prev_table.get("block_id"),"source_row":j+1} for j in range(len(prev_table["cells"]))])
                            skip=len(grid["cells"])-len(body)
                            sources.extend({"page":pno+1,"block_id":None,"source_row":j+skip+1} for j in range(len(body)))
                            if ncol == ncol_prev:
                                prev_table["cells"] += body
                            else:
                                prev_table["cells"] += body
                                prev_table["warnings"].append("continuation on p%d has %d columns vs %d: check alignment" % (pno + 1, ncol, ncol_prev))
                            prev_table.setdefault("continuation_bboxes", []).append([round(v, 1) for v in region])
            # --- figures
            fregs = figure_regions(gfx, w, h, [l for l in lines if not l.get("role")])
            for l in lines:
                if not l.get("role") and any(inside(l, r, 2) for r in fregs) and (l["size"] < bsize - 0.4 or len(l["text"]) < 45) \
                        and not FIG_CAP.match(l["text"]):
                    l["role"] = "figure_text"
            # columns again without table cells / figure text (they fake extra columns)
            if page_tables or fregs:
                cols2 = LY.detect_columns([l for l in lines if not l.get("role")], w)
                if cols2 != cols:
                    cols = cols2
                    LY.assign_columns(lines, cols)
                    for t in page_tables:
                        t["col"] = -1 if len(cols) > 1 and (t["bbox"][2] - t["bbox"][0]) > 0.6 * (cols[-1][1] - cols[0][0]) else 0
            # --- equations, order, blocks
            LY.mark_equation_zones(lines, cols)
            anchors = []
            for k, t in enumerate(page_tables):
                anchors.append({"page": pno + 1, "x0": t["bbox"][0], "y0": t["anchor_y"] - 0.01, "x1": t["bbox"][2], "y1": t["bbox"][3],
                                "text": "[%s]" % t["label"], "marked": "[%s]" % t["label"], "size": bsize, "font": "", "bold": False,
                                "italic": False, "mathy": 0, "src": "text", "conf": None, "spans": [], "role": "table_anchor_%d" % k,
                                "col": t["col"], "oy": t["anchor_y"]})
            noise = [l for l in lines if l.get("role") == "ocr_noise"]
            if noise:
                res.setdefault("ocr_noise", []).extend({"page": pno + 1, "text": l["text"][:60], "conf": l["conf"]} for l in noise[:20])
            body_lines = [l for l in lines if l.get("role") in (None, "header", "footer", "table_note", "margin_note") or str(l.get("role")).startswith("table_anchor")]
            for l in body_lines:
                if l.get("role") == "table_note":
                    l["role"] = None
                    l["_tnote"] = True
            ordered = LY.reading_order(body_lines + anchors, cols)
            # move header lines first and footer lines last for display
            ordered = [l for l in ordered if l.get("role") == "header"] + [l for l in ordered if l.get("role") not in ("header", "footer")] + \
                      [l for l in ordered if l.get("role") == "footer"]
            blocks = LY.build_blocks(ordered, bsize, pno + 1, h)
            if len(cols) == 2:
                wa, wb = cols[0][1] - cols[0][0], cols[1][1] - cols[1][0]
                if min(wa, wb) < 0.6 * max(wa, wb):  # asymmetric layout: the narrow column is a sidebar (journal metadata)
                    side = 0 if wa < wb else 1
                    for b in blocks:
                        if b["col"] == side and b["role"] in ("paragraph", "footnote", "heading"):
                            b["role"] = "sidebar"
            n = 0
            for b in blocks:
                n += 1
                b["id"] = "p%d-b%02d" % (pno + 1, n)
                if str(b["role"]).startswith("table_anchor"):
                    t = page_tables[int(b["role"].rsplit("_", 1)[1])]
                    b["role"] = "table"
                    t["block_id"] = b["id"]
                    b["text"] = "[%s] %s" % (t["label"], t["caption"][:200])
            blocks_all.extend(blocks)
            for t in page_tables:
                tables_all.append(t)
            if page_tables:
                prev_table = page_tables[-1]
            elif any(l.get("role") is None for l in lines):
                # a page with body text and no table breaks the continuation chain only if the table did not end at the bottom
                prev_table = prev_table if prev_table and prev_table["bbox"][3] > 0.75 * sizes[max(0, idx - 1)][1] and not page_tables else None
            page_info.append({"page": pno + 1, "width": round(w, 1), "height": round(h, 1), "columns": len(cols),
                              "column_ranges": [[round(a, 1), round(b, 1)] for a, b in cols], "figure_regions": [[round(v, 1) for v in r] for r in fregs],
                              "n_blocks": len(blocks), **quals[idx]})
        except Exception as e:  # never lose a page: fall back to plain line order
            res["warnings"].append("page %d layout analysis failed (%s); plain top-to-bottom text used" % (pno + 1, e))
            w, h = sizes[idx]
            lines = [l for l in raw_pages[idx]]
            for l in lines:
                l["col"] = 0
                if l.get("role") not in ("header", "footer"):
                    l["role"] = None
                l.pop("eqz", None)
            blocks = LY.build_blocks(sorted(lines, key=lambda l: (l["y0"], l["x0"])), bsize, pno + 1, h)
            for n, b in enumerate(blocks, 1):
                b["id"] = "p%d-b%02d" % (pno + 1, n)
            blocks_all.extend(blocks)
            page_info.append({"page": pno + 1, "width": round(w, 1), "height": round(h, 1), "columns": 1, "column_ranges": [], "figure_regions": [],
                              "n_blocks": len(blocks), **quals[idx], "note": "layout analysis failed; plain order"})
    res["pages"] = page_info
    res["headers_footers_removed"] = hf
    try:
        res["dehyphenation_by_vocabulary"] = LG.vocab_dehyphenate(blocks_all)
        res["url_repairs"] = LG.repair_urls(doc, info, blocks_all)
    except Exception as e:
        res["warnings"].append("URL repair skipped (%s)" % e)
    DR.assign_document_roles(blocks_all, bsize, sizes[0] if sizes else (612, 792), res)
    # figures from captions
    for b in blocks_all:
        if b["role"] == "caption" and FIG_CAP.match(b["text"]):
            m = FIG_CAP.match(b["text"])
            pi = next((p for p in page_info if p["page"] == b["page"]), None)
            reg = None
            if pi and pi["figure_regions"]:
                reg = min(pi["figure_regions"], key=lambda r: min(abs(r[3] - b["bbox"][1]), abs(r[1] - b["bbox"][3])))
            figures_all.append({"label": m.group(0).strip().rstrip(".:"), "caption": b["text"], "page": b["page"], "caption_block": b["id"],
                                "caption_bbox": b["bbox"], "graphic_bbox": reg,
                                "graphic": "embedded image/vector region found" if reg else "no graphic region detected on this page (vector art, missing, or on another page)"})
        elif b["role"] == "caption" and TB.TAB_CAP.match(b["text"]):
            pass
    res["figures"] = figures_all
    tables_all = TB.merge_explicit_continuations(tables_all)
    for k, t in enumerate(tables_all):
        t["id"] = "T%d" % (k + 1)
        # a table DOI printed under the grid (PLOS "...t001") is an identifier, not a data row
        while t["cells"] and len([c for c in t["cells"][-1] if c.strip()]) == 1 and LG.CAPID_RE.match(next(c for c in t["cells"][-1] if c.strip())):
            t["notes"].append("Identifier: " + next(c for c in t["cells"][-1] if c.strip()).strip())
            t["cells"] = t["cells"][:-1]
            if t.get("cells_marked"):
                t["cells_marked"] = t["cells_marked"][:-1]
        try:
            LG.fold_spacer_columns(t)
        except Exception as e:
            t["warnings"].append("spacer-column check skipped (%s)" % e)
        t["n_rows"] = len(t["cells"]); t["n_cols"] = max((len(r) for r in t["cells"]), default=0)
        t.pop("anchor_y", None)
    res["tables"] = tables_all
    merged = []
    for b in blocks_all:
        if merged and b["role"] == "equation" and merged[-1]["role"] == "equation" and b["page"] == merged[-1]["page"] and \
                -2 < b["bbox"][1] - merged[-1]["bbox"][3] < 1.5 * b["size"] and b["col"] == merged[-1]["col"]:
            m = merged[-1]
            m["lines"] += b["lines"]; m["text"] += " " + b["text"]; m["marked"] += " " + b["marked"]
            m["bbox"] = [min(m["bbox"][0], b["bbox"][0]), min(m["bbox"][1], b["bbox"][1]), max(m["bbox"][2], b["bbox"][2]), max(m["bbox"][3], b["bbox"][3])]
            continue
        merged.append(b)
    blocks_all[:] = merged
    res["equations"] = []
    for b in blocks_all:
        if b["role"] != "equation":
            continue
        num = None
        rest = []
        for l in b["lines"]:
            m = re.fullmatch(r"\(\s*([0-9]+[a-z]?)\s*\)", l["text"].strip())
            if m:
                num = m.group(1)
            else:
                rest.append(l)
        if num is None:
            m = LY.EQNUM_RE.search(b["text"])
            if m:
                num = m.group(1)
        prose = [l for l in rest if len(re.findall(r"[A-Za-z]{4,}", l["text"])) >= 5 and not re.search(r"[=<>≤≥∑∫]", l["text"])]
        if prose and len(prose) < len(rest):
            rest = [l for l in rest if l not in prose]  # a sentence line swept into the zone is not part of the formula
            b["prose_lines"] = LY.join_lines([l["marked"] for l in prose])
        lin = LY.linearize_equation({"lines": rest or b["lines"]})
        if num and lin.rstrip().endswith("(%s)" % num):
            lin = lin.rstrip()[: -len("(%s)" % num)].rstrip()
        b["equation_number"] = num
        b["linear"] = lin
        warn = []
        if PL.garble_ratio(b["text"]) > 0:
            warn.append("unmapped glyphs in the equation font")
        if any(ch in b["text"] for ch in "\u00bc\u00fe\u00f0\u00de") or re.search(r"\d:\d{3}", b["text"]):
            warn.append("math-font glyph encoding suspected (e.g. ':' for '.', '=' for '/'); verify symbols against the rendered page")
        if len(rest) > 1:
            warn.append("multi-line/stacked layout rebuilt as (numerator)/(denominator); check against the PDF")
        # an unnumbered "equation" that is mostly words or a URL is prose (e.g. "N x N (https://...")
        if num is None and (re.search(r"https?://|www\.", b["text"]) or
                            len(re.findall(r"[A-Za-z]{4,}", b["text"])) >= 6 and not re.search(r"[=<>≤≥∑∫]", b["text"])):
            b["role"] = "paragraph"; b.pop("linear", None); b.pop("equation_number", None)
            continue
        rb = []
        if info["backend"] == "pymupdf" and b.get("src") != "ocr":
            try:
                rb = EQ.rebuild(doc[b["page"] - 1], b["bbox"])
            except Exception:
                rb = []
        # the glyph rebuild may find a right-end tag that the line pass missed (number sitting beside a stacked fraction)
        if rb and len(rb) == 1 and num is None and rb[0]["number"]:
            num = rb[0]["number"]
            b["equation_number"] = num
        if rb and (len(rb) > 1 or rb[0]["number"] == num):
            for e in rb:
                w2 = [x for x in warn if not x.startswith("multi-line")] + e["warnings"]
                w2.append("2-D layout rebuilt from glyph positions (limits, accents, scripts, fractions); verify against the PDF")
                res["equations"].append({"number": e["number"], "page": b["page"], "block_id": b["id"], "bbox": e["bbox"],
                                         "linear": e["linear"], "linear_lines": lin,
                                         "raw_lines": [l["marked"] for l in b["lines"]], "warnings": w2})
            b["linear"] = "  ;  ".join("%s%s" % (e["linear"], ("  (%s)" % e["number"]) if e["number"] else "") for e in rb)
            if len(rb) > 1:
                b["equation_number"] = None
            continue
        res["equations"].append({"number": num, "page": b["page"], "block_id": b["id"], "bbox": b["bbox"], "linear": lin,
                                 "raw_lines": [l["marked"] for l in b["lines"]], "warnings": warn})
    # coverage check
    covs = []
    for p in page_info:
        if p.get("ocr"):
            continue
        our = " ".join(b["text"] for b in blocks_all if b["page"] == p["page"]) + " " + " ".join(
            " ".join(" ".join(r) for r in t["cells"]) + " " + " ".join(t["notes"]) for t in tables_all if t["page"] == p["page"])
        our += " " + " ".join(h["text"] for h in hf if h["page"] == p["page"])
        cov, miss = coverage_check(path, p["page"], our)
        p["coverage_vs_pdftotext"] = cov
        if cov is not None:
            covs.append(cov)
            if cov < 0.97:
                p["coverage_missing_sample"] = miss
    res["coverage_mean"] = round(sum(covs) / len(covs), 3) if covs else None
    try:
        res["caption_identifiers"] = LG.mark_caption_ids(blocks_all)
        res["continuations"] = LG.link_continuations(blocks_all)
        res["logical_paragraphs"] = LG.logical_paragraphs(blocks_all, LY.join_lines)
    except Exception as e:
        res["warnings"].append("logical paragraph linking skipped (%s)" % e)
    res["blocks"] = blocks_all
    try:
        res["layout_checks"] = layout_checks(res)
    except Exception as e:
        res["warnings"].append("layout self-checks skipped (%s)" % e)
    res["elapsed_s"] = round(time.time() - t0, 1)
    return res


def _paren_bal(t):
    return sum(1 if ch in "([" else -1 if ch in ")]" else 0 for ch in (t or ""))


def layout_checks(res):
    """Deterministic self-checks on the finished parse, recorded in structure.json and result.json:
    (1) interleaved columns: >= 3 consecutive one-line, unfinished paragraph blocks on a page that alternate between
        two x positions (the signature of two columns read line by line);
    (2) table cells with unbalanced parentheses (text of one cell wrapped into another);
    (3) equation numbering: duplicates and gaps in the numeric sequence."""
    out = {}
    runs, run = [], []

    def close():
        if len(run) >= 3 and len({round(b["bbox"][0] / 20) for b in run}) >= 2:
            runs.append({"page": run[0]["page"], "blocks": [b["id"] for b in run]})
    for b in res.get("blocks", []):
        short = b["role"] == "paragraph" and b.get("n_lines", 1) <= 1 and not b["text"].rstrip().endswith((".", ":", "?", "!"))
        if short and (not run or run[-1]["page"] == b["page"]):
            run.append(b)
            continue
        close()
        run = [b] if short else []
    close()
    out["interleaved_columns"] = {"passed": not runs, "suspect_runs": runs[:10],
                                  "rule": ">=3 consecutive one-line unfinished paragraph blocks alternating between x positions"}
    bad = []
    for t in res.get("tables", []):
        for ri, row in enumerate(t.get("cells") or []):
            for ci, v in enumerate(row):
                if v and _paren_bal(v) != 0:
                    bad.append({"table": t["id"], "label": t["label"], "row": ri + 1, "col": ci + 1, "text": v[:80]})
    out["table_cell_parentheses"] = {"passed": not bad, "unbalanced_cells": bad[:12],
                                     "rule": "every cell has balanced () and []; an unbalanced cell is either printed so in the PDF or wrapped text assigned to a neighbour (check with raw N)"}
    nums = [e.get("number") for e in res.get("equations", [])]
    ints = [int(n) for n in nums if n and str(n).isdigit()]
    dup = sorted({n for n in ints if ints.count(n) > 1})
    gaps = [k for k in range(min(ints), max(ints) + 1) if k not in ints] if ints else []
    out["equation_numbering"] = {"passed": not dup and not gaps, "numbers": [n for n in nums if n], "unnumbered": sum(1 for n in nums if not n),
                                 "duplicates": dup, "missing_in_sequence": gaps,
                                 "rule": "numbered display equations form 1..n without duplicates or gaps (appendix/sub-numbers like 3a, A1 are listed, not checked)"}
    return out


def join_note_lines(texts):
    """Table-note lines: a line that does not start a new note (marker a/b/*/dagger/Note/superscript) and follows a line
    without a closing full stop continues the previous note (wrapped line)."""
    out = []
    for t in texts:
        if out and not re.match(r"^\s*(\^\{|[a-z]\s|[a-z][\)\.]\s|[*\u2020\u2021\u00a7]|Notes?\b|Abbreviations?\b|Sources?\b)", t) and \
                not out[-1].rstrip().endswith((".", ":", ";")):
            out[-1] = LY.join_lines([out[-1], t])
        else:
            out.append(t)
    return out


# ------------------------------------------------------------------ writers
def write_outputs(res, out_dir):
    stem = res["stem"]
    os.makedirs(os.path.join(out_dir, "tables"), exist_ok=True)
    tabs = {t.get("block_id"): t for t in res.get("tables", [])}
    md = ["<!-- Parsed by literature-document-parsing skill. Anchors [pN-bMM] = page N, block MM (see %s.blocks.csv). -->" % stem, ""]
    meta = res.get("metadata", {})
    if meta.get("title"):
        md.append("# %s  [%s]" % (meta["title"], meta.get("title_block")))
    if meta.get("authors"):
        md.append("\n**Authors:** " + "; ".join(meta["authors"]))
    for a in meta.get("affiliations", []):
        md.append("\n**Affiliation:** " + a)
    if meta.get("doi"):
        md.append("\n**DOI:** " + meta["doi"])
    blist = res.get("blocks", [])
    order = sorted(range(len(blist)), key=lambda i: (blist[i]["page"], 1 if blist[i]["role"] == "footnote" else 0, i))  # footnotes at page end
    lpar = {p["blocks"][0]: p for p in res.get("logical_paragraphs", [])}
    eq_by_block = {}
    for e in res.get("equations", []):
        eq_by_block.setdefault(e["block_id"], []).append(e)
    for b in (blist[i] for i in order):
        r = b["role"]
        if r in ("header", "footer", "title", "authors", "affiliation"):
            continue
        anc = " [%s]" % b["id"]
        txt = b["marked"]
        if r == "heading":
            md.append("\n" + "#" * min(6, 1 + b.get("level", 1)) + " " + txt + anc)
        elif r == "table":
            t = tabs.get(b["id"])
            if t:
                rest = t["caption"][len(t["label"]):].strip()
                md.append("\n**%s**%s%s%s (page %s, method: %s)\n" % (t["label"], "" if rest[:1] in ".:|" else " ", rest, anc,
                                                                    ",".join(map(str, t["pages"])), t["method"]))
                md.append(TB.to_markdown(t.get("cells_marked") or t["cells"], t["header_rows"]) if t["cells"] else "_(no cells recovered)_")
                for nline in t["notes"]:
                    md.append("\n> " + nline)
        elif r == "equation":
            if b.get("prose_lines"):
                md.append("\n%s" % b["prose_lines"])
            # one display line per numbered equation; the number is printed once, outside the math (a block that
            # holds two numbered equations is split, each cited as Eq(n))
            eqs = eq_by_block.get(b["id"]) or [{"linear": b.get("linear", txt), "number": b.get("equation_number")}]
            for e in eqs:
                lin = re.sub(r"\s*\(\s*%s\s*\)\s*$" % re.escape(str(e["number"])), "", e["linear"] or "") if e.get("number") else (e["linear"] or "")
                md.append("\n$$ %s $$%s%s" % (lin.strip(), ("  (%s)" % e["number"]) if e.get("number") else "",
                                              (" [%s, Eq(%s)]" % (b["id"], e["number"])) if e.get("number") else anc))
        elif r == "caption":
            md.append("\n*" + txt + "*" + anc)
        elif r == "caption_id":
            md.append("\n*(identifier of the item above: %s)*%s" % (txt, anc))
        elif r == "figure":
            continue
        else:
            prefix = {"abstract": "", "footnote": "[footnote] ", "margin_note": "[margin] ", "sidebar": "[sidebar] ", "reference": "", "keywords": "",
                      "front_matter": "[front matter] "}.get(r, "")
            flag = " {OCR conf %.0f}" % b["conf"] if b.get("src") == "ocr" and b.get("conf") is not None else ""
            if b.get("continues"):
                continue  # rendered with the first segment of its logical paragraph
            if r == "paragraph" and any(re.sub(r"\s+", "", b["text"]) and re.sub(r"\s+", "", b["text"]) in re.sub(r"\s+", "", " ".join(t["notes"]))
                                        for t in res.get("tables", []) if b["page"] in t["pages"]):
                continue  # table-note lines already printed under their table
            if b["id"] in lpar:
                p = lpar[b["id"]]
                # one logical paragraph cut by a column/page break or an inserted figure/table: rendered once, all anchors kept
                md.append("\n" + prefix + p["marked"] + " [%s]" % "; ".join(p["blocks"]))
                continue
            md.append("\n" + prefix + txt + anc + flag)
            continue
    md_path = os.path.join(out_dir, stem + ".parsed.md")
    open(md_path, "w", encoding="utf-8").write("\n".join(md) + "\n")
    # tables
    tpaths = []
    for t in res.get("tables", []):
        p = os.path.join(out_dir, "tables", "%s_%s.csv" % (stem, t["id"]))
        with open(p, "w", newline="", encoding="utf-8") as f:
            wr = csv.writer(f)
            for row in t["cells"]:
                wr.writerow(row)
        t["csv"] = os.path.relpath(p, os.path.dirname(out_dir.rstrip("/")))
        if t.get("row_sources") and len(t["pages"])>1:
            lp=os.path.join(out_dir,"tables",f"{stem}_{t['id']}_row_sources.csv")
            with open(lp,"w",newline="",encoding="utf-8") as index:
                writer=csv.writer(index);writer.writerow(["merged_row","page","block_id","source_row"])
                for i,source in enumerate(t["row_sources"][:len(t["cells"])],1):
                    writer.writerow([i,source["page"],source.get("block_id"),source["source_row"]])
            t["row_source_csv"]=os.path.relpath(lp,os.path.dirname(out_dir.rstrip("/")))
        t["html"] = TB.to_html(t["cells"], t["spans"], t["header_rows"]) if len(t["cells"]) <= 80 else None
        tpaths.append(p)
    # block index
    bp = os.path.join(out_dir, stem + ".blocks.csv")
    with open(bp, "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["block_id", "page", "column", "role", "section", "x0", "y0", "x1", "y1", "source", "paragraph", "continues", "text"])
        for b in res.get("blocks", []):
            wr.writerow([b["id"], b["page"], b["col"], b["role"], b.get("section") or "", *[round(v) for v in b["bbox"]],
                         b.get("src"), b.get("para") or "", b.get("continues") or "", b["marked"][:400]])
    # structure json (lines dropped to keep it small)
    slim = dict(res)
    slim["blocks"] = [{k: v for k, v in b.items() if k not in ("lines",)} for b in res.get("blocks", [])]
    sp = os.path.join(out_dir, stem + ".structure.json")
    json.dump(slim, open(sp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return {"markdown": md_path, "structure": sp, "blocks_csv": bp, "tables_csv": tpaths}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--out-dir", default="/app/output/parsed")
    ap.add_argument("--work", default="/app/work/parse")
    ap.add_argument("--ocr", default="auto", choices=["auto", "force", "off"])
    ap.add_argument("--pages", default=None)
    a = ap.parse_args()
    res = parse_pdf(a.pdf, a.out_dir, a.work, a.ocr, a.pages)
    files = write_outputs(res, a.out_dir) if res.get("blocks") is not None else {}
    print(json.dumps({"files": files, "pages": len(res.get("pages", [])), "blocks": len(res.get("blocks", [])),
                      "tables": len(res.get("tables", [])), "figures": len(res.get("figures", [])),
                      "equations": len(res.get("equations", [])), "references": len(res.get("references", [])),
                      "coverage_mean": res.get("coverage_mean"), "errors": res.get("errors"), "elapsed_s": res.get("elapsed_s")}, indent=1))


if __name__ == "__main__":
    main()
