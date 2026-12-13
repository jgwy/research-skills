#!/usr/bin/env python3
"""Turn a paper PDF into a compact, page-located digest for slide planning.

Usage: paper_digest.py PAPER.pdf [--out /app/work/paper]

Writes (under --out):
  pages.txt        full text with '=== p<N> ===' page markers (grep it for exact wording and numbers)
  digest.md        title block, abstract, section headings with pages, every figure/table caption with page,
                   result sentences that carry numbers, conclusion/limitation sentences (all with page numbers)
  captions.json    [{label, kind, num, page, caption, image, crop_kind}]  (figure/table index)
  figs/            fig_<N>.png / table_<N>.png crops rendered from the PDF (only when PyMuPDF is available)
  tables/          table_<N>.csv when PyMuPDF can detect the table grid
  status.json      extractor used, page count, encrypted/scanned flags, problems
Stdlib only, plus optional PyMuPDF (fitz); falls back to pdftotext, then to OCR (pdftoppm + tesseract).
"""
import json
import os
import re
import shutil
import subprocess
import sys

CAP_RE = re.compile(r"^\s*(Figure|Fig\.?|FIG\.?|FIGURE|Table|TABLE|Extended Data Fig\.?|Supplementary Fig\.?|图|表)"
                    r"\s*([0-9]+(?:\.[0-9]+)?|S[0-9]+|[IVX]+)\s*([.:|\-—–]|\s)", re.I)
HEAD_RE = re.compile(r"^\s*((\d{1,2}(\.\d{1,2}){0,2})\.?|[IVX]{1,4}\.|[A-H]\.)\s+[A-Z][A-Za-z][^\n]{0,80}$")
KNOWN_HEADS = ("abstract", "introduction", "background", "related work", "methods", "method", "methodology",
               "materials and methods", "experimental", "experiments", "results", "results and discussion",
               "discussion", "conclusion", "conclusions", "limitations", "acknowledgments", "acknowledgements",
               "references", "supplementary", "appendix", "summary", "outlook")
NUM_RE = re.compile(r"(?<![A-Za-z])[-−]?\d+(?:[.,]\d+)?\s*(?:%|±|×|x\b|°|K\b|nm|μm|um|mm|cm|ms|s\b|Hz|kHz|MHz|GHz|eV|meV|"
                    r"kcal|kJ|mol|M\b|mM|μM|nM|GPa|MPa|kPa|Pa|V\b|mV|A\b|mA|W\b|mW|dB|fold|times|ppm|wt|at\.?|"
                    r"h\b|min|days?|years?|Å|cm-1|cm−1|σ|°C)")
CMP_WORDS = re.compile(r"\b(outperform|improv|reduc|increas|decreas|achiev|higher|lower|better|worse|accuracy|error|"
                       r"significan|compared|than|state-of-the-art|record|detect|measur|yield|efficien|speed)", re.I)
LIMIT_WORDS = re.compile(r"\b(limitation|limited|future work|however|caveat|cannot|not able|remain|assum|uncertaint|"
                         r"we note|drawback|restricted)", re.I)


def run(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:  # noqa: BLE001
        return 1, "", str(e)


def norm_label(kind, num):
    k = kind.lower()
    if k.startswith(("tab", "表")):
        return "table", "Table %s" % num
    if "extended" in k:
        return "figure", "Extended Data Fig. %s" % num
    if "supplementary" in k:
        return "figure", "Supplementary Fig. %s" % num
    return "figure", "Fig. %s" % num


def extract_fitz(path, out, status):
    import fitz  # noqa: F401
    doc = fitz.open(path)
    if doc.needs_pass:
        if not doc.authenticate(""):
            status["problems"].append("PDF is password-protected; empty password failed")
            return None, None
        status["encrypted"] = "opened with empty password"
    pages, blocks_all = [], []
    for i, page in enumerate(doc):
        pages.append(page.get_text("text"))
        blocks_all.append(page.get_text("dict")["blocks"])
    status["extractor"] = "pymupdf"
    return doc, (pages, blocks_all)


def in_col(r, col):
    ov = min(r.x1, col.x1) - max(r.x0, col.x0)
    return r.width > 0 and ov / r.width > 0.6


def block_text(b):
    if b.get("type", 0) != 0:
        return ""
    return " ".join("".join(s["text"] for s in ln["spans"]) for ln in b["lines"]).strip()


def block_size(b):
    sz = [s["size"] for ln in b.get("lines", []) for s in ln["spans"] if s["text"].strip()]
    return max(sz) if sz else 0


def crop_figures(doc, blocks_all, out, captions):
    import fitz
    figdir = os.path.join(out, "figs")
    os.makedirs(figdir, exist_ok=True)
    tabdir = os.path.join(out, "tables")
    seen = set()
    # running headers: short text lines in the top 12% of a page whose digit-free text recurs on >= 3 pages
    import re as _re
    head_count, head_blocks = {}, []
    for pno, page in enumerate(doc):
        H0 = page.rect.height
        for b in blocks_all[pno]:
            t = block_text(b)
            if t and len(t) < 140 and b["bbox"][3] < 0.12 * H0:
                k = _re.sub(r"[\d\s]+", "", t.lower())
                if k:
                    head_count[k] = head_count.get(k, 0) + 1
                    head_blocks.append((pno, k, b["bbox"][3]))
    head_y = {}
    for pno, k, y1 in head_blocks:
        if head_count.get(k, 0) >= 3:
            head_y[pno] = max(head_y.get(pno, 0), y1)
    for pno, page in enumerate(doc):
        W, H = page.rect.width, page.rect.height
        blocks = [b for b in blocks_all[pno] if b.get("type", 0) == 0]
        try:
            imgs = [fitz.Rect(i["bbox"]) for i in page.get_image_info()]
        except Exception:  # noqa: BLE001
            imgs = []
        try:
            # zero-height rules are "empty" rects to PyMuPDF and vanish in unions: give them 1 pt of thickness
            draws = [fitz.Rect(d["rect"].x0 - 0.5, d["rect"].y0 - 0.5, d["rect"].x1 + 0.5, d["rect"].y1 + 0.5)
                     for d in page.get_drawings() if d["rect"].width > 3 or d["rect"].height > 3]
        except Exception:  # noqa: BLE001
            draws = []
        hz, fz = 0.065 * H, 0.94 * H  # running header / footer zones
        graphics = [r for r in imgs + draws if r.y1 > hz and r.y0 < fz]
        page_tabs = None
        for b in blocks:
            t = block_text(b)
            m = CAP_RE.match(t)
            if not m:
                continue
            kind, label = norm_label(m.group(1), m.group(2))
            key = (label, pno)
            cap = next((c for c in captions if c["label"] == label and c["page"] == pno + 1), None)
            if cap is None or key in seen or cap.get("image"):
                continue
            seen.add(key)
            cb = fitz.Rect(b["bbox"])
            full = cb.width > 0.55 * W
            col = fitz.Rect(0, 0, W, H) if full else (
                fitz.Rect(0, 0, W / 2, H) if cb.x1 <= W / 2 + 20 else fitz.Rect(W / 2, 0, W, H))
            # An aligned image that crosses the page midpoint can have a short,
            # left-aligned caption. Its rectangle supplies stronger evidence than caption width.
            aligned = [r for r in imgs if r.width > 0.14 * W and r.height > 0.045 * H
                       and -2 <= cb.y0-r.y1 <= 36 and abs(cb.x0-r.x0) < 20]
            if kind=="figure" and aligned:
                fixed = max(aligned, key=lambda r:r.width*r.height)
                if fixed.x0 < W/2 < fixed.x1:
                    full = True
                    col = fitz.Rect(max(0,fixed.x0-8),0,min(W,fixed.x1+8),H)
                    cap["panel_bounds"] = [round(v, 2) for v in fixed]
            body = [fitz.Rect(o["bbox"]) for o in blocks if o is not b and len(block_text(o)) > 160]
            if kind == "figure":
                top = hz
                for r in body:
                    if r.y1 <= cb.y0 + 1 and in_col(r, col) and r.width > 0.3 * col.width:
                        top = max(top, r.y1)
                for o in blocks:  # another figure's caption above (often full width) also bounds this figure
                    r = fitz.Rect(o["bbox"])
                    if o is not b and r.y1 <= cb.y0 + 1 and CAP_RE.match(block_text(o)) and \
                            min(r.x1, col.x1) - max(r.x0, col.x0) > 0.3 * col.width:
                        top = max(top, r.y1)
                band = fitz.Rect(col.x0, top, col.x1, cb.y0)
                g = [r for r in graphics if r.y1 <= cb.y0 + 4 and r.y0 >= top - 4 and in_col(r, col)
                     and r.width < W * 0.98]
                if g:
                    clip = fitz.Rect(g[0])
                    for r in g[1:]:
                        clip |= r
                    for o in blocks:  # include short text labels inside the graphic band
                        r = fitz.Rect(o["bbox"])
                        if r.y0 >= clip.y0 - 2 and r.y0 > hz and r.y1 <= cb.y0 + 1 and in_col(r, col) and len(block_text(o)) <= 160:
                            clip |= r
                    ck = "raster" if any(r in clip for r in imgs) else "vector"
                elif band.height > 60:
                    # A rectangular text region alone is poor evidence for an image.
                    if not any(r.intersects(band) for r in graphics):
                        cap["note"] = "Caption found without matching graphics on this page. Cite text or supply a verified panel."
                        continue
                    clip, ck = band, "band-guess"
                else:
                    continue
            else:  # tables: caption above (most journals) or below (many conference styles)
                clip, ck = None, None
                if page_tabs is None:
                    try:
                        page_tabs = page.find_tables().tables
                    except Exception:  # noqa: BLE001
                        page_tabs = []
                best = None
                for tb in page_tabs:
                    r = fitz.Rect(tb.bbox)
                    if not (in_col(r, col) or in_col(cb, fitz.Rect(r.x0 - 5, 0, r.x1 + 5, H))):
                        continue
                    gap = r.y0 - cb.y1 if r.y0 >= cb.y1 - 2 else cb.y0 - r.y1
                    if -2 <= gap < 45 and (best is None or gap < best[0]):
                        best = (gap, r, tb)
                if best:
                    clip, ck = best[1] | cb, "table-grid"
                    cap["_grid"] = [round(v, 1) for v in best[1]] + [round(best[0], 1)]
                    try:
                        import csv
                        os.makedirs(tabdir, exist_ok=True)
                        tp = os.path.join(tabdir, "table_%s.csv" % cap["num"])
                        with open(tp, "w", newline="", encoding="utf-8") as fh:
                            csv.writer(fh).writerows([[("" if c is None else str(c)) for c in r]
                                                      for r in best[2].extract()])
                        cap["table_csv"] = tp
                    except Exception:  # noqa: BLE001
                        pass
                else:
                    rules = sorted([r for r in draws if r.height < 3.5 and r.width > 0.25 * col.width and in_col(r, col)],
                                   key=lambda r: r.y0)
                    below = [r for r in rules if r.y0 >= cb.y1 - 2]
                    above = [r for r in rules if r.y1 <= cb.y0 + 2][::-1]
                    cands = []
                    for seq, down in ((below, True), (above, False)):
                        if not seq or (seq[0].y0 - cb.y1 if down else cb.y0 - seq[0].y1) > 40:
                            continue
                        grp = [seq[0]]
                        for r in seq[1:]:
                            if abs(r.x0 - grp[0].x0) > 20 or abs(r.x1 - grp[0].x1) > 20:
                                continue  # not this table's rule (figure gridline, other column)
                            if abs(r.y0 - grp[-1].y0) < 0.3 * H:
                                grp.append(r)
                            else:
                                break
                        span = abs(grp[-1].y0 - grp[0].y0)
                        if len(grp) >= 2 and span > 15:
                            cands.append((span, grp))
                    if cands:
                        grp = max(cands, key=lambda c: c[0])[1]
                        clip = fitz.Rect(cb)
                        for r in grp:
                            clip |= r
                        ck = "table-rules"
                if clip is None:
                    # Older PDFs may encode every table rule as a very thin bitmap.
                    # Find horizontal frame boundaries, including side-by-side panels.
                    rules = [r for r in imgs if r.height < 2 and r.width > .1*W and
                             cb.y1 <= r.y0 <= cb.y1+.38*H and r.x1>cb.x0 and r.x0<cb.x1]
                    ends = []
                    for start in rules:
                        if start.y0 - cb.y1 > 30:
                            continue
                        lower = [r for r in rules if abs(r.x0-start.x0)<3 and abs(r.x1-start.x1)<3 and r.y0>start.y1+25]
                        if lower:
                            bottom = max(lower, key=lambda r:r.y1)
                            if not any(cb.y1 < t.y0 < bottom.y0 and t.height>22 and t.width>.5*W for t in body):
                                ends.append(start|bottom)
                    if not ends:
                        continue
                    clip, ck = fitz.Rect(cb), "bitmap-ruled-table"
                    for region in ends:
                        clip |= region
                    if clip.x0 < W/2 < clip.x1:
                        full = True
                    if len(b.get("lines",[]))>1:
                        # Preserve group titles that share an extraction block with the caption.
                        cb = fitz.Rect(b["lines"][0]["bbox"])
                # grow across contiguous rules / grid pieces (find_tables may return only part of a ruled table)
                pieces = [r for r in draws if r.height < 3.5 and (in_col(r, col) or in_col(clip, fitz.Rect(r.x0 - 5, 0, r.x1 + 5, H)))]
                pieces += [fitz.Rect(t.bbox) for t in page_tabs]
                if ck != "table-grid":
                    pieces = []
                down = clip.y1 > cb.y1 + 2
                for _ in range(60):
                    grew = False
                    for r in pieces:
                        if r in clip or r.height > 0.6 * H:
                            continue
                        if down and clip.y1 - 1 <= r.y0 <= clip.y1 + 14 and r.y0 > cb.y1:
                            clip |= r; grew = True
                        elif not down and clip.y0 - 14 <= r.y1 <= clip.y0 + 1 and r.y1 < cb.y0:
                            clip |= r; grew = True
                    if not grew:
                        break
            side = None
            if kind == "table" and clip.height - cb.height > 25:
                if cb.y1 <= clip.y0 + cb.height + 2:      # caption above the table
                    clip.y0, side = cb.y1 + 1, "above"
                elif cb.y0 >= clip.y1 - cb.height - 2:    # caption below
                    clip.y1, side = cb.y0 - 1, "below"
            clip = (clip + (-4, -4, 4, 4)) & page.rect
            if head_y.get(pno) and clip.y0 < head_y[pno] + 6 < clip.y1 - 30:
                clip.y0 = head_y[pno] + 6  # never carry the running header into a crop
                cap["header_trimmed"] = True
            if side == "above":
                clip.y0 = max(clip.y0, cb.y1 + 0.5)
            elif side == "below":
                clip.y1 = min(clip.y1, cb.y0 - 0.5)
            if kind == "figure":
                clip.y1 = min(clip.y1, cb.y0 - 0.5)
                if cap.get("panel_bounds"):
                    panel = fitz.Rect(cap["panel_bounds"])
                    # A hairline link decoration in the preceding paragraph can extend a
                    # candidate clip above a self-contained raster. Keep its text out.
                    for r in body:
                        if r.y1 <= panel.y0 and r.y1 > clip.y0 and in_col(r, col):
                            clip.y0 = min(panel.y0, r.y1 + 2)
            if not full:
                clip.x0, clip.x1 = max(clip.x0, col.x0), min(clip.x1, col.x1 - 3 if col.x0 == 0 else col.x1)
            if clip.height < 30 or clip.width < 30:
                continue
            name = ("fig_%s.png" if kind == "figure" else "table_%s.png") % cap["num"]
            if "Extended" in label or "Supplementary" in label:
                name = name.replace("fig_", "fig_S")
            pth = os.path.join(figdir, name)
            try:
                pix = page.get_pixmap(clip=clip, dpi=170)
                pix.save(pth)
                cap.update(image=pth, crop_kind=ck, crop_px=[pix.width, pix.height],
                           clip_pdf_points=[round(v,2) for v in clip])
                if cap.get("panel_bounds") and ck=="raster":
                    # Low-contrast structure at an embedded figure's boundaries is evidence.
                    cap["extent_policy"] = "retained matched page artwork including light background"
                else:
                    trim_whitespace(pth, cap)
            except Exception as e:  # noqa: BLE001
                cap["crop_error"] = str(e)[:120]


def trim_whitespace(pth, cap):
    """Cut uniform white margins off a crop (more slide area for the graphic); skipped without PIL."""
    try:
        from PIL import Image, ImageChops
        im = Image.open(pth).convert("RGB")
        diff = ImageChops.difference(im, Image.new("RGB", im.size, (255, 255, 255)))
        diff = diff.point(lambda v: 255 if v > 24 else 0)
        bb = diff.getbbox()
        if bb:
            pad = 8
            bb = (max(bb[0] - pad, 0), max(bb[1] - pad, 0), min(bb[2] + pad, im.width), min(bb[3] + pad, im.height))
            if (bb[2] - bb[0]) * (bb[3] - bb[1]) < 0.92 * im.width * im.height:
                im.crop(bb).save(pth)
                cap["crop_px"] = [bb[2] - bb[0], bb[3] - bb[1]]
                cap["whitespace_trimmed"] = True
    except Exception:  # noqa: BLE001
        pass


def crop_with_poppler(pdf, out, captions, status):
    """Fallback without PyMuPDF: caption boxes from `pdftotext -bbox-layout`, crops rendered by `pdftoppm`.
    Graphics are invisible here, so a figure crop is the band between the last long text block above the caption
    and the caption (marked band-guess); a table crop is the band on the side of the caption with no body text."""
    if not (shutil.which("pdftotext") and shutil.which("pdftoppm")):
        status["problems"].append("no PyMuPDF and no poppler: figures cannot be cropped")
        return
    tmp = os.path.join(out, "bbox.html")
    rc, _, err = run(["pdftotext", "-bbox-layout", "-l", "40", pdf, tmp], timeout=50)
    if rc != 0 or not os.path.exists(tmp):
        status["problems"].append("pdftotext -bbox-layout failed: %s" % err[:120])
        return
    html = open(tmp, encoding="utf-8", errors="replace").read()
    figdir = os.path.join(out, "figs")
    os.makedirs(figdir, exist_ok=True)
    num = lambda m, k: float(re.search(k + r'="([-0-9.]+)"', m).group(1))  # noqa: E731
    for pno, pg in enumerate(re.split(r"<page ", html)[1:]):
        W, H = num(pg[:120], "width"), num(pg[:120], "height")
        blocks = []
        for bm in re.finditer(r"<block ([^>]*)>(.*?)</block>", pg, re.S):
            words = re.findall(r">([^<]*)</word>", bm.group(2))
            a = bm.group(1)
            blocks.append(([num(a, "xMin"), num(a, "yMin"), num(a, "xMax"), num(a, "yMax")], " ".join(words)))
        for (bx, t) in blocks:
            m = CAP_RE.match(t)
            if not m:
                continue
            kind, label = norm_label(m.group(1), m.group(2))
            cap = next((c for c in captions if c["label"] == label and c["page"] == pno + 1 and not c.get("image")), None)
            if cap is None:
                continue
            full = bx[2] - bx[0] > 0.55 * W
            c0, c1 = (0, W) if full else ((0, W / 2) if bx[2] <= W / 2 + 20 else (W / 2, W))
            incol = lambda r: (min(r[2], c1) - max(r[0], c0)) / max(r[2] - r[0], 1) > 0.6  # noqa: E731
            body = [r for r, tt in blocks if r != bx and ((len(tt) > 160 and incol(r)) or (
                CAP_RE.match(tt) and min(r[2], c1) - max(r[0], c0) > 0.3 * (c1 - c0)))]
            if kind == "figure":
                top = max([r[3] for r in body if r[3] <= bx[1] + 1] + [0.065 * H])
                y0, y1 = top + 2, bx[1] - 1
            else:
                below = min([r[1] for r in body if r[1] >= bx[3] - 1] + [H * 0.94])
                above = max([r[3] for r in body if r[3] <= bx[1] + 1] + [0.065 * H])
                if below - bx[3] >= bx[1] - above:
                    y0, y1 = bx[3] + 1, min(below - 1, bx[3] + 0.6 * H)
                else:
                    y0, y1 = above + 1, bx[1] - 1
            if y1 - y0 < 40:
                continue
            name = ("fig_%s" if kind == "figure" else "table_%s") % cap["num"]
            dpi = 150
            sc = dpi / 72.0
            rc, _, _ = run(["pdftoppm", "-r", str(dpi), "-f", str(pno + 1), "-l", str(pno + 1), "-x", str(int(c0 * sc)),
                            "-y", str(int(y0 * sc)), "-W", str(int((c1 - c0) * sc)), "-H", str(int((y1 - y0) * sc)),
                            "-png", "-singlefile", pdf, os.path.join(figdir, name)], timeout=30)
            if rc == 0 and os.path.exists(os.path.join(figdir, name + ".png")):
                # deterministic verdict: a band that is very tall, or that holds body text or another caption, is
                # not trusted as a figure; the slide then cites the caption instead of showing a wrong picture
                inner = [tt for r, tt in blocks if r[1] >= y0 - 1 and r[3] <= y1 + 1 and incol(r)]
                bad = (y1 - y0) > 0.55 * H or any(CAP_RE.match(tt) for tt in inner) or \
                    sum(len(tt) for tt in inner if len(tt) > 120) > 300
                cap.update(image=os.path.join(figdir, name + ".png"), crop_kind="band-guess (no PyMuPDF)",
                           crop_px=[int((c1 - c0) * sc), int((y1 - y0) * sc)], use=not bad)


def find_captions(pages):
    """Captions, not in-text mentions: prefer 'Figure 3.' / 'FIG. 3:' / 'Table 2 |' forms (strong) over a bare
    'Figure 3 Title' (weak); skip 'Fig. 3 shows' / 'Fig. 3 (left)' style mentions."""
    found = {}
    for pno, txt in enumerate(pages):
        lines = txt.split("\n")
        for i, ln in enumerate(lines):
            m = CAP_RE.match(ln)
            if not m:
                continue
            kind, label = norm_label(m.group(1), m.group(2))
            rest = re.sub(r"\s+", " ", " ".join(x.strip() for x in lines[i:i + 6])).strip()
            after = ln[m.end(2):]
            strong = bool(re.match(r"^\s*[.:|\u2014\u2013]", after)) and not re.match(r"^\s*\.\s*\d", after)
            if not strong:
                if re.match(r"^\s*(\(|,|;|and\b|to\b|in\b|of\b|shows?\b|is\b|are\b|we\b|illustrat|depict|present|demonstrat|summari|list|report|compar|give)", after, re.I):
                    continue
                if not re.match(r"^\s+[A-Z\u4e00-\u9fff]", after) and not re.match(r"^\s*$", after):
                    continue
            kw = m.group(1)
            strong = (2 if strong else 0) + (1 if kw.isupper() and len(kw) > 3 else 0)
            prev = found.get(label)
            if prev is None or strong > prev["strong"]:
                found[label] = {"label": label, "kind": kind, "num": m.group(2), "page": pno + 1,
                                "caption": rest[:420], "strong": strong}
    caps = sorted(found.values(), key=lambda c: (c["page"], c["kind"], c["label"]))
    for c in caps:
        c.pop("strong")
    return caps


def headings_from_blocks(blocks_all):
    sizes = []
    for bl in blocks_all:
        for b in bl:
            for ln in b.get("lines", []):
                for s in ln["spans"]:
                    if len(s["text"].strip()) > 3:
                        sizes.append(round(s["size"], 1))
    body = max(set(sizes), key=sizes.count) if sizes else 10
    heads = []
    for pno, bl in enumerate(blocks_all):
        for b in bl:
            t = block_text(b)
            if not t or len(t) > 90:
                continue
            bold = any("Bold" in s.get("font", "") or (s.get("flags", 0) & 16) for ln in b.get("lines", [])
                       for s in ln["spans"])
            low = re.sub(r"^[\dIVX.\s]+", "", t).strip().lower().rstrip(".:")
            if (block_size(b) >= body + 0.9 or (bold and HEAD_RE.match(t))) or low in KNOWN_HEADS or HEAD_RE.match(t):
                if CAP_RE.match(t) or re.match(r"^[\d.,\s%±]+$", t):
                    continue
                heads.append((pno + 1, t))
    return heads


def headings_from_text(pages):
    heads = []
    for pno, txt in enumerate(pages):
        for ln in txt.split("\n"):
            s = ln.strip()
            low = re.sub(r"^[\dIVX.\s]+", "", s).strip().lower().rstrip(".:")
            if (low in KNOWN_HEADS and len(s) < 60) or (HEAD_RE.match(s) and len(s) < 70):
                heads.append((pno + 1, s))
    return heads


def sentences(pages):
    out = []
    for pno, txt in enumerate(pages):
        t = re.sub(r"-\n(?=[a-z])", "", txt)
        t = re.sub(r"\s*\n\s*", " ", t)
        for s in re.split(r"(?<=[.!?。])\s+(?=[A-Z0-9(一-鿿])", t):
            s = s.strip()
            if 25 <= len(s) <= 420:
                out.append((pno + 1, s))
    return out


CLAIM_VERB = re.compile(r"\b(we (?:have |also )?(show|demonstrate|find|found|introduced|report|observe|present|propose|introduce|achieve|obtain|establish|"
                        r"provide|develop)|achiev|outperform|first|improv|reduc|enabl|reveal|confirm|indicat|leads? to|"
                        r"results? (show|demonstrate|indicate)|significan)", re.I)
RESULT_HEAD = re.compile(r"(?i)result|experiment|evaluat|analys|test|implication|application|comparison|benchmark|"
                         r"observ|detect|validation|ablation|performance|discussion|case stud|findings")
SKIP_HEAD = re.compile(r"(?i)introduc|related|background|method|material|setup|implementation|acknowledg|reference|"
                       r"appendix|supplement|author|funding|data availab|code availab|conflict|abstract")


HEAD_PREFIX = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2})*\.?|[IVX]+\.)\s+(?:[A-Z][A-Z-]+\s+)+(?=[A-Z][a-z])")
POINTER = re.compile(r"(?i)^\W*(see|cf\.?|refer to|as (shown|described|discussed) in|(more )?details?\b[^.]{0,30}\b(in|see))\b[^.]{0,40}"
                     r"\b(sec(tion)?s?|fig(ure)?s?|tables?|appendix|eqs?|equations?|supplement\w*)\b")


def is_junk_claim(t):
    """Cross-reference lines and formula debris from PDF extraction are not claims."""
    if POINTER.search(t) and len(t) < 90:
        return True
    if re.search(r"[\x00-\x08\x0b-\x1f\ue000-\uf8ff]", t):
        return True
    toks = t.split()
    words = [w for w in toks if re.match(r"^[(\"']?[A-Za-z][a-z]{2,}", w)] + re.findall(r"[\u4e00-\u9fff]{2,}", t)
    return len(re.findall(r"[=∑∏∫√∞→≤≥|]", t)) >= 4 or (len(toks) > 6 and len(words) < 0.3 * len(toks))


def claim_numbers(t):
    """Numbers of a claim sentence; citations [12,13], years and section/figure/equation numbers removed; a trailing
    % is kept (strong token)."""
    t = re.sub(r"\[[\d,\s–-]+\]", " ", t)
    t = re.sub(r"(?i)\b(sec(tion)?s?|fig(ure)?s?|tables?|appendix|eqs?|equations?|chapter|ref)\b\.?\s*\(?[\d.]*\d\)?", " ", t)
    out = set()
    for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)(\s?%)?", t):
        x = m.group(1)
        if re.match(r"^(19|20)\d\d$", x):
            continue
        if len(x.replace(".", "")) >= 2 or "." in x or m.group(2):
            out.add(x + ("%" if m.group(2) else ""))
    return sorted(out)


def main_claims(abstract, pages, heads, conc, refs_page):
    """Candidate main claims for the coverage check: abstract claim sentences, conclusion claim sentences and
    result-type section headings, each with its page and its numbers."""
    out = []
    flat = [re.sub(r"\s+", " ", p) for p in pages]

    def page_of(sent):
        key = sent[:40]
        for i, p in enumerate(flat):
            if key in p:
                return i + 1
        return 1
    sents = [x.strip() for x in re.split(r"(?<=[.!?。])\s+(?=[A-Z0-9\u4e00-\u9fff])", abstract or "") if len(x.strip()) > 40]
    for x in sents[1:] if len(sents) > 3 else sents:
        if re.search(r"et al\.|Received|@|Universit|Institut|Collaboration\)|doi|DOI", x):
            continue  # byline / bibliographic text, not a claim
        if is_junk_claim(x):
            continue
        if CLAIM_VERB.search(x) or claim_numbers(x):
            out.append(("abstract", page_of(x), x))
    for p, x in conc:
        x = HEAD_PREFIX.sub("", x)
        if is_junk_claim(x):
            continue
        if (CLAIM_VERB.search(x) or claim_numbers(x)) and len([o for o in out if o[0] == "conclusion"]) < 5:
            out.append(("conclusion", p, x))
    seen = set()
    for p, h in heads:
        if refs_page and p > refs_page:
            continue
        if RESULT_HEAD.search(h) and not SKIP_HEAD.search(h) and h not in seen and p > 1:
            seen.add(h)
            out.append(("heading", p, h))
    res, k = [], 0
    for src, p, t in out[:18]:
        k += 1
        for a, b in (("\ufb00", "ff"), ("\ufb01", "fi"), ("\ufb02", "fl"), ("\ufb03", "ffi"), ("\ufb04", "ffl")):
            t = t.replace(a, b)  # ligatures split words in the coverage match
        res.append({"id": "C%d" % k, "source": src, "page": p, "text": t[:400], "numbers": [] if src == "heading" else claim_numbers(t)})
    return res


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    pdf = args[0]
    out = args[args.index("--out") + 1] if "--out" in args else "/app/work/paper"
    os.makedirs(out, exist_ok=True)
    status = {"pdf": pdf, "extractor": None, "problems": [], "encrypted": False, "scanned": False}
    pages, blocks_all, doc = None, None, None
    try:
        if os.environ.get("SLIDE_FORCE_STDLIB"):
            raise ImportError("forced stdlib path")
        doc, res = extract_fitz(pdf, out, status)
        if res:
            pages, blocks_all = res
    except ImportError:
        status["problems"].append("PyMuPDF not available; text via pdftotext, figure crops are caption-band guesses; the USE / NO IMAGE verdicts in the figure list are final")
    except Exception as e:  # noqa: BLE001
        status["problems"].append("PyMuPDF failed: %s" % str(e)[:200])
    if pages is None and shutil.which("pdftotext"):
        src = pdf
        if shutil.which("qpdf"):
            dec = os.path.join(out, "decrypted.pdf")
            rc, _, _ = run(["qpdf", "--decrypt", pdf, dec])
            if rc in (0, 3) and os.path.exists(dec):
                src = dec
        rc, txt, err = run(["pdftotext", src, "-"])
        if rc == 0:
            pages = txt.split("\f")
            if pages and not pages[-1].strip():
                pages = pages[:-1]
            status["extractor"] = "pdftotext"
        else:
            status["problems"].append("pdftotext failed: %s" % err[:200])
    if pages is not None and sum(len(p.strip()) for p in pages) < 200 * max(1, len(pages)) * 0.2:
        status["scanned"] = True
        status["problems"].append("little or no text layer: treating as scanned, trying OCR")
        if shutil.which("pdftoppm") and shutil.which("tesseract"):
            ocr_pages = []
            tmp = os.path.join(out, "ocr")
            os.makedirs(tmp, exist_ok=True)
            run(["pdftoppm", "-r", "150", "-l", "20", "-png", pdf, os.path.join(tmp, "p")], timeout=50)
            for f in sorted(os.listdir(tmp)):
                rc, txt, _ = run(["tesseract", os.path.join(tmp, f), "-", "-l", "eng+chi_sim"], timeout=25)
                ocr_pages.append(txt if rc == 0 else "")
            if any(p.strip() for p in ocr_pages):
                pages, blocks_all = ocr_pages, None
                status["extractor"] = "ocr-tesseract (verify every number against the PDF)"
        else:
            status["problems"].append("OCR tools missing")
    if pages is None:
        status["problems"].append("no text could be extracted; the deck must say so instead of inventing content")
        json.dump(status, open(os.path.join(out, "status.json"), "w"), indent=1)
        print(json.dumps(status, indent=1))
        return
    status["pages"] = len(pages)
    with open(os.path.join(out, "pages.txt"), "w", encoding="utf-8") as fh:
        for i, p in enumerate(pages):
            fh.write("=== p%d ===\n%s\n" % (i + 1, p))
    caps = find_captions(pages)
    if doc is not None and blocks_all is not None:
        try:
            crop_figures(doc, blocks_all, out, caps)
        except Exception as e:  # noqa: BLE001
            status["problems"].append("figure cropping failed: %s" % str(e)[:200])
    elif not status.get("scanned"):
        try:
            crop_with_poppler(pdf, out, caps, status)
        except Exception as e:  # noqa: BLE001
            status["problems"].append("poppler cropping failed: %s" % str(e)[:200])
    # one table grid belongs to one caption: when two captions on a page matched the same grid (side-by-side or
    # stacked tables) the owner cannot be told reliably, so
    # none of them gets a CSV or an image; their values must be read from pages.txt
    grids = {}
    for c in caps:
        if c.get("_grid"):
            grids.setdefault((c["page"], tuple(c["_grid"][:4])), []).append(c)
    for group in grids.values():
        if len(group) > 1:
            for c in group:
                tp = c.pop("table_csv", None)
                if tp and os.path.exists(tp):
                    os.remove(tp)
                c["use"] = False
                c["note"] = "table grid shared by %s: values only from pages.txt" % "/".join(x["label"] for x in group)
    for c in caps:
        c.pop("_grid", None)
    json.dump(caps, open(os.path.join(out, "captions.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    heads = headings_from_blocks(blocks_all) if blocks_all else headings_from_text(pages)
    sents = sentences(pages)
    full = "\n".join(pages)
    # abstract
    m = re.search(r"(?is)\babstract\b[\s.:—-]*(.{200,2200}?)(?:\n\s*\n|\b(?:1\.?\s+)?Introduction\b|Keywords)", full)
    abstract = re.sub(r"\s+", " ", m.group(1)).strip() if m else re.sub(r"\s+", " ", pages[0][:1500])
    abstract = re.split(r"\b(?:I\.|1\.?)?\s*(?:INTRODUCTION|Introduction)\b", abstract)[0].strip()
    title_block = re.sub(r"\s+", " ", pages[0][:400]).strip()
    res = [(p, s) for p, s in sents if NUM_RE.search(s) and CMP_WORDS.search(s)]
    lim = [(p, s) for p, s in sents if LIMIT_WORDS.search(s)]
    conc = []
    cpage = None
    for pat in (r"conclu", r"summary|outlook|concluding", r"^\W*(\d+\.?|[IVX]+\.)?\s*discussion\W*$"):
        cpage = next((p for p, h in heads if re.search(pat, h, re.I)), None)
        if cpage:
            break
    if cpage:
        conc = [(p, s) for p, s in sents if p >= cpage]
        chead = re.sub(r"\s+", " ", next(h for p, h in heads if p == cpage and re.search(pat, h, re.I))).strip()
        # text above the heading on its page belongs to earlier sections
        k0 = next((k for k, (p, s) in enumerate(conc) if p == cpage and chead in s), None)
        if k0 is not None:
            tail = conc[k0][1].split(chead, 1)[1].strip()
            conc = ([(cpage, tail)] if len(tail) >= 25 else []) + conc[k0 + 1:]
        for k, (p, s) in enumerate(conc):
            m_end = re.search(r"\b(?:\d{1,2}\.?\s+)?(References|REFERENCES|Bibliography|BIBLIOGRAPHY|Acknowledg\w+|ACKNOWLEDG\w+)\b", s)
            if m_end:  # the reference list and acknowledgements after the section are not conclusions
                head = s[:m_end.start()].strip()
                conc = conc[:k] + ([(p, head)] if len(head) >= 25 else [])
                break
        conc = conc[:12]
    refs_page = next((p for p, h in heads if re.search(r"^\W*(references|bibliography)\W*$", h, re.I)), None)
    if refs_page:
        res = [x for x in res if x[0] < refs_page or x[0] == refs_page]
        lim = [x for x in lim if x[0] <= refs_page]
    hj, seenh = [], set()
    for p_, h_ in heads:
        m_ = re.match(r"^\s*((\d{1,2}(\.\d{1,2}){0,2})|[IVX]{1,4}|[A-H])\.?\s+\S", h_)
        if m_ and h_ not in seenh:
            seenh.add(h_)
            hj.append({"num": m_.group(1), "page": p_, "text": h_[:90]})
    json.dump(hj, open(os.path.join(out, "headings.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    claims = main_claims(abstract, pages, heads, conc, refs_page)
    json.dump(claims, open(os.path.join(out, "claims.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    L = ["# Paper digest (auto-extracted; page numbers are PDF pages; verify wording in pages.txt)", "",
         "Extractor: %s; pages: %d; problems: %s" % (status["extractor"], len(pages), status["problems"] or "none"), "",
         "## First-page text (title / authors)", title_block, "", "## Abstract", abstract, "",
         "## Section headings (page)"]
    seen = set()
    for p, h in heads:
        if h not in seen:
            seen.add(h)
            L.append("- p%d: %s" % (p, h[:90]))
    L += ["", "## Figures and tables (label | page | image verdict | caption). Take the verdict as final: put a USE path",
          "## in plan figure.path; for NO IMAGE cite the caption (or rebuild a small table from pages.txt). Never open",
          "## or analyse image files yourself."]
    for c in caps:
        if c.get("image") and c.get("use", True):
            img = "USE %s" % c["image"]
        elif c.get("image"):
            img = "NO IMAGE (crop unreliable)"
            c["image_rejected"] = c.pop("image")
        else:
            img = "NO IMAGE (not extractable)"
        extra = " | csv: %s" % c["table_csv"] if c.get("table_csv") else ""
        if c.get("note"):
            extra += " | %s" % c["note"]
        L.append("- %s | p%d | %s%s | %s" % (c["label"], c["page"], img, extra, c["caption"][:300]))
    L += ["", "## Main-claim candidates (each must be on a slide; check_deck.py verifies; ids for plan.coverage)"]
    for c in claims:
        L.append("- %s [%s, p%s]: %s" % (c["id"], c["source"], c["page"], c["text"][:230]))
    L += ["", "## Result sentences with numbers (page) -- the only numbers a slide may quote, verbatim"]
    for p, s in res[:45]:
        L.append("- p%d: %s" % (p, s[:330]))
    L += ["", "## Conclusion / discussion sentences (page)"]
    for p, s in conc:
        L.append("- p%d: %s" % (p, s[:330]))
    L += ["", "## Limitation / caveat sentences (page)"]
    for p, s in lim[:15]:
        L.append("- p%d: %s" % (p, s[:300]))
    json.dump(caps, open(os.path.join(out, "captions.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    with open(os.path.join(out, "digest.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")
    status["captions"] = len(caps)
    status["crops"] = sum(1 for c in caps if c.get("image"))
    status["digest_chars"] = len("\n".join(L))
    json.dump(status, open(os.path.join(out, "status.json"), "w"), indent=1)
    print("digest: %s (%d chars), pages.txt, captions.json (%d captions, %d crops); problems: %s" % (
        os.path.join(out, "digest.md"), status["digest_chars"], len(caps), status["crops"], status["problems"] or "none"))


if __name__ == "__main__":
    main()
