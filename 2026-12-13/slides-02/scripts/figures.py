"""Crop a figure/table region from a PDF page to PNG, located by its caption (PyMuPDF; poppler fallback).

crop(pdf, page, ref=None, bbox=None, out=None) -> dict(png, method, bbox_pt, note)
bbox is [x0, y0, x1, y1] in PDF points (top-left origin) when given explicitly.
"""
import os
import re
import subprocess


def _cap_match(text, ref):
    if not ref:
        return False
    mnum = re.search(r"\d+(?:\.\d+)?", ref)
    num = re.escape(mnum.group(0)) + r"(?!\.\d)" if mnum else ""
    word = "table|tab\\." if ref.lower().startswith(("table", "tab", "表")) else "figure|fig\\.|图"
    return re.match(rf"^\s*(?:{word})\s*{num}\b", text.strip(), re.I) is not None


def crop(pdf, page, ref=None, bbox=None, out=None, dpi=200):
    out = out or f"/tmp/fig_p{page}.png"
    try:
        import fitz  # type: ignore
        return _crop_fitz(fitz, pdf, page, ref, bbox, out, dpi)
    except ImportError:
        return _crop_poppler(pdf, page, ref, bbox, out, min(dpi, 150))


def _crop_fitz(fitz, pdf, page, ref, bbox, out, dpi):
    doc = fitz.open(pdf)
    pg = doc[int(page) - 1]
    R = pg.rect
    note = ""
    if bbox:
        rect = fitz.Rect(*bbox)
        method = "explicit bbox"
    else:
        blocks = [b for b in pg.get_text("blocks") if b[6] == 0]
        cap = next((b for b in blocks if _cap_match(b[4], ref)), None)
        is_table = bool(ref) and ref.lower().startswith(("table", "tab", "表"))
        imgs = [fitz.Rect(i["bbox"]) for i in pg.get_image_info() if i.get("bbox")]
        imgs = [r for r in imgs if r.width > 40 and r.height > 40]
        rect = None
        method = ""
        if cap is not None:
            cy0, cy1 = cap[1], cap[3]
            # another figure/table caption above this one bounds the search (its figure is not ours)
            other = [bb[3] for bb in blocks if bb is not cap and bb[3] <= cy0 - 2
                     and re.match(r"^\s*(figure|fig\.|table|tab\.|图|表)\s*S?\d", bb[4].strip(), re.I)]
            floor_y = max(other) if other else R.y0
            below_pick = None
            if not is_table:
                above = [r for r in imgs if r.y1 <= cy0 + 6 and r.y0 >= floor_y - 6]
                if above:
                    rect = max(above, key=lambda r: r.y1)
                    for r in above:  # panels side by side in the same row belong to the same figure
                        if min(r.y1, rect.y1) - max(r.y0, rect.y0) > 0.5 * min(r.height, rect.height):
                            rect = rect | r
                    method = "raster image above caption"
                else:
                    below = [r for r in imgs if r.y0 >= cy1 - 6]
                    if below:
                        below_pick = min(below, key=lambda r: r.y0)
            if rect is None:
                # vector graphics: union of drawing paths on the caption's side, plus labels inside it
                paths = [d["rect"] for d in pg.get_drawings() if d.get("rect") is not None]
                paths = [r for r in paths if not (r.height < 2 and r.width > R.width * 0.6)]
                if is_table:
                    side = [r for r in paths if r.y0 >= cy0 - 4 and r.y0 <= cy1 + R.height * 0.5]
                else:
                    side = [r for r in paths if r.y1 <= cy0 + 6 and r.y0 >= max(cy0 - R.height * 0.75, floor_y - 2)
                            and r.width > 8 and r.height > 8]
                    if below_pick is not None and len(side) < 3:
                        # no vector figure above: the image under the caption is the figure (caption-above style)
                        side = []
                        rect = below_pick
                        method = "raster image below caption"
                if side:
                    u = fitz.Rect(side[0])
                    for r in side[1:]:
                        u |= r
                    for b in blocks:
                        br = fitz.Rect(b[:4])
                        if br.intersects(u) and len(b[4]) < 120:
                            u |= br
                    rect = u + (-14, -4, 4, 2)  # rotated axis titles sit left of the plotted paths
                    method = "vector paths near caption"
            if rect is None:
                # last resort: text-free gap between the previous paragraph and the caption
                prev = [b for b in blocks if b[3] <= cy0 - 2 and len(b[4]) > 150]
                top = max([b[3] for b in prev] + [R.y0 + 36])
                if is_table:
                    nxt = [b for b in blocks if b[1] >= cy1 + 2 and len(b[4]) > 200]
                    rect = fitz.Rect(R.x0 + 36, cy0 - 2, R.x1 - 36, min([b[1] for b in nxt] + [R.y1 - 36]))
                else:
                    rect = fitz.Rect(R.x0 + 36, top, R.x1 - 36, cy0)
                method = "gap between text and caption"
                note = "region guessed from text layout; check the preview"
            # include caption? no: caption goes to the slide as editable text
        else:
            if imgs:
                rect = max(imgs, key=lambda r: r.width * r.height)
                method = "largest raster image on page (caption not found)"
            else:
                rect = R
                method = "whole page (caption and images not found)"
            note = f"caption {ref!r} not found on page {page}"
        rect = rect + (-4, -4, 4, 4)
        rect &= R
    if rect.width < 20 or rect.height < 20:
        rect = pg.rect
        note += " region too small; whole page used"
    pix = pg.get_pixmap(clip=rect, dpi=dpi)
    pix.save(out)
    return {"png": out, "method": "pymupdf: " + method, "bbox_pt": [round(v, 1) for v in rect],
            "px": [pix.width, pix.height], "note": note.strip()}


def _crop_poppler(pdf, page, ref, bbox, out, dpi):
    base = out[:-4]
    note = ""
    words = []
    try:
        x = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-bbox", pdf, "-"],
                           capture_output=True, text=True, timeout=40).stdout
        pw = float(re.search(r'<page width="([\d.]+)" height="([\d.]+)"', x).group(1))
        ph = float(re.search(r'<page width="([\d.]+)" height="([\d.]+)"', x).group(2))
        words = [(float(a), float(b), float(c), float(d), w) for a, b, c, d, w in
                 re.findall(r'xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)<', x)]
    except Exception:
        pw, ph = 612.0, 792.0
    method = "poppler"
    if not bbox:
        num = re.sub(r"\D", "", ref or "")
        y = None
        for i, w in enumerate(words[:-1]):
            if re.match(r"^(Figure|Fig\.|Table)$", w[4], re.I) and words[i + 1][4].strip(":.") == num:
                y = w[1]
                break
        if y is None:
            bbox = [0, 0, pw, ph]
            note = "caption not found; whole page"
        elif (ref or "").lower().startswith("tab"):
            bbox = [30, y - 2, pw - 30, min(ph, y + ph * 0.35)]
            method += ": below table caption (guess)"
        else:
            bbox = [30, max(0, y - ph * 0.45), pw - 30, y]
            method += ": above caption (guess)"
            note = "region guessed; check the preview"
    s = dpi / 72.0
    x0, y0, x1, y1 = bbox
    cmd = ["pdftoppm", "-f", str(page), "-l", str(page), "-r", str(dpi), "-png", "-singlefile",
           "-x", str(int(x0 * s)), "-y", str(int(y0 * s)), "-W", str(int((x1 - x0) * s)), "-H", str(int((y1 - y0) * s)),
           pdf, base]
    subprocess.run(cmd, capture_output=True, timeout=40)
    if not os.path.exists(base + ".png"):
        return {"png": None, "method": method, "bbox_pt": bbox, "note": "pdftoppm failed"}
    return {"png": base + ".png", "method": method, "bbox_pt": [round(v, 1) for v in bbox], "note": note}
