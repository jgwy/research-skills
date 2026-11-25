#!/usr/bin/env python3
"""Step 4: build the editable deck from /app/work/plan.json on the case's template (or starting deck).

- Inherits the template's masters/layouts/theme (never restyles fonts or colours; only shrinks font SIZE
  when the text would overflow its placeholder).
- generate mode: template sample slides removed, one slide per plan entry from a matching layout.
- adapt/edit mode (plan.meta.base == "starting_deck" or slides with base_slide): starting-deck slides are
  reused in place (text replaced), reordered, unused ones removed; master untouched.
- Figures: plan slide "figure": {"ref": "Fig. 7", "source": "S1", "page": 13} -> cropped from the PDF
  (PyMuPDF), or "file": "/input/..png" used directly. Failure -> visible placeholder + exception record.
- Every content slide gets a small footer "Evidence: <strength> | <source locators>" and speaker notes
  (notes + timing + sources).
Writes /app/output/presentation.pptx (or --pptx) and /app/work/build_log.json.

Usage: python3 build_deck.py [--work /app/work] [--out /app/output] [--pptx NAME.pptx]
"""
import copy, json, re, shutil, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

EMU_IN = 914400
LOG = {"exceptions": [], "slides": [], "figures": [], "font_size_adjustments": []}


def exc(kind, msg, slide=None):
    LOG["exceptions"].append({"type": kind, "slide": slide, "detail": msg})


# ---------------------------------------------------------------- figures
def crop_figure(pdf, ref, page, outpng):
    try:
        import fitz
    except Exception:
        return render_page_fallback(pdf, page, outpng)
    doc = fitz.open(str(pdf))
    m = re.search(r"(?:fig(?:ure)?|table|tab|图|表)\.?\s*([SA]?\d+|[IVXL]+)\b", ref or "", re.I)
    num = m.group(1) if m else (re.findall(r"\d+", ref or "") or [None])[0]
    is_table = bool(re.match(r"\s*(table|tab\.|表)", ref or "", re.I))
    pat = re.compile(r"^\s*(?:" + (r"table|tab\.?|表" if is_table else r"fig(?:ure)?\.?|图") + r")\s*" + (re.escape(num) if num else r"\d+") + r"(?![\dA-Za-z])", re.I)
    pages = [page - 1] if page and 1 <= page <= len(doc) else []
    pages += [i for i in range(len(doc)) if i not in pages]
    for pi in pages:
        pg = doc[pi]
        blocks = [b for b in pg.get_text("blocks") if b[6] == 0]
        cap = next((b for b in blocks if pat.match(b[4].replace("\n", " "))), None)
        if not cap:
            continue
        W, H = pg.rect.width, pg.rect.height
        cx0, cy0, cx1, cy1 = cap[:4]
        two_col = (cx1 - cx0) < 0.55 * W
        if two_col:
            colx0, colx1 = (0.03 * W, 0.52 * W) if cx0 < 0.45 * W else (0.48 * W, 0.97 * W)
        else:
            colx0, colx1 = 0.03 * W, 0.97 * W

        if (cx1 - cx0) < 0.4 * W:  # narrow caption: wrapped figure, keep to the caption's width
            colx0, colx1 = max(colx0, cx0 - 25), min(colx1, cx1 + 25)
        colw = colx1 - colx0

        def is_prose(bk):
            t = bk[4].strip()
            words = re.findall(r"[A-Za-z\u4e00-\u9fff]{2,}", t)
            letters = sum(ch.isalpha() for ch in t)
            if letters <= 0.6 * max(1, len(t.replace(" ", ""))):
                return False
            if (bk[2] - bk[0]) > 0.6 * colw and len(words) >= 6:
                return True
            # a paragraph of a two-column body beside/above a full-width figure
            if is_table:
                return False
            lines = [x for x in t.split("\n") if x.strip()]
            avg = sum(len(x) for x in lines) / max(1, len(lines))
            return (bk[2] - bk[0]) > 0.35 * W and len(words) >= 15 and len(lines) >= 2 and avg >= 40

        incol = [bk for bk in blocks if bk is not cap and bk[0] < colx1 and bk[2] > colx0]

        def overlaps_cap(bk):
            ov = min(bk[2], cx1) - max(bk[0], cx0)
            return ov > 0.3 * (cx1 - cx0)

        def below():
            after = sorted([bk for bk in incol if bk[1] > cy0 and overlaps_cap(bk)], key=lambda bk: bk[1])
            seen_np, t, btm = False, cy1 + 1, H * 0.95
            for bk in after:
                if is_prose(bk):
                    if seen_np:
                        btm = bk[1] - 2
                        break
                    if bk[1] - t > 60:  # a gap: something non-text (graphic) sits between
                        btm = bk[1] - 2
                        seen_np = True
                        break
                    t = bk[3] + 1  # caption continuation line
                elif not seen_np and re.match(r"\s*[a-z(]", bk[4]) and bk[1] - t < 30 and len(bk[4].split()) <= 12:
                    t = bk[3] + 1  # short caption tail (a lower-case continuation of the caption)
                else:
                    seen_np = True
            return t, btm, seen_np

        def above():
            before = sorted([bk for bk in incol if bk[3] <= cy0 + 1 and overlaps_cap(bk)], key=lambda bk: -bk[3])
            t, btm = H * 0.05, cy0 - 1
            for bk in before:
                if is_prose(bk):
                    t = bk[3] + 1
                    break
            return t, btm, (btm - t) > 40

        if is_table:
            top, bottom, ok = below()
            if not ok or bottom - top < 30:
                top, bottom, ok = above()
        else:
            top, bottom, ok = above()
            if not ok:
                top, bottom, ok = below()
        region = fitz.Rect(colx0, top, colx1, bottom)
        rects = [fitz.Rect(bk[:4]) for bk in incol if not is_prose(bk)]
        try:
            rects += [fitz.Rect(info["bbox"]) for info in pg.get_image_info()]
        except Exception:
            pass
        try:
            rects += [fitz.Rect(d["rect"]) for d in pg.get_drawings()]
        except Exception:
            pass
        inside = [r for r in rects if r.intersects(region) and r.width > 1 and r.height > 1]
        if inside:
            u = fitz.Rect(inside[0])
            for r in inside[1:]:
                u |= r
            u = fitz.Rect(u.x0 - 4, u.y0 - 4, u.x1 + 4, u.y1 + 4) & region
            if u.height > 30 and u.width > 50:
                region = u
        small = region.height < 40 or region.width < 60
        if small and is_table:
            continue
        if not is_table and (small or _mostly_text(pg, region, blocks)):
            # Journals often print the caption on the page facing the figure: the area next to the caption is body
            # text, so look for a caption-less graphics block on the next / previous page instead.
            alt = _facing_graphic(doc, pi, pat, cy0)
            if alt is not None:
                pj, region = alt
                pg = doc[pj]
                pix = pg.get_pixmap(matrix=fitz.Matrix(2.0, 2.0), clip=region, alpha=False)
                pix.save(str(outpng))
                return {"ok": True, "page": pj + 1, "caption_page": pi + 1, "bbox_pt": [round(v, 1) for v in region],
                        "px": [pix.width, pix.height], "method": "graphics block on the page facing the caption"}
            continue
        pix = pg.get_pixmap(matrix=fitz.Matrix(2.5, 2.5), clip=region, alpha=False)
        samples = pix.samples
        step = max(1, len(samples) // 20000)
        dark = sum(1 for k in range(0, len(samples), step * 3) if samples[k] < 200) / max(1, len(samples) // (step * 3))
        if dark < 0.005:
            continue
        pix.save(str(outpng))
        return {"ok": True, "page": pi + 1, "bbox_pt": [round(v, 1) for v in region], "px": [pix.width, pix.height],
                "ink_fraction": round(dark, 3), "method": "pymupdf caption-anchored crop"}
    return {"ok": False, "reason": f"caption '{ref}' not found or crop empty"}



def _graphic_rects(pg, min_side=12):
    rects = []
    try:
        rects += [fitz_rect(info["bbox"]) for info in pg.get_image_info()]
    except Exception:
        pass
    try:
        rects += [fitz_rect(d["rect"]) for d in pg.get_drawings()]
    except Exception:
        pass
    return [r for r in rects if r.width >= min_side and r.height >= min_side]


def fitz_rect(b):
    import fitz
    return fitz.Rect(b)


def _area_union(rects, clip):
    """Approximate area of the union of rects inside clip (grid sampling, 4 pt cells)."""
    if not rects:
        return 0.0
    step = 4.0
    nx, ny = max(1, int(clip.width / step)), max(1, int(clip.height / step))
    rs = [r & clip for r in rects if r.intersects(clip)]
    if not rs:
        return 0.0
    hit = 0
    for i in range(nx):
        x = clip.x0 + (i + 0.5) * step
        for j in range(ny):
            y = clip.y0 + (j + 0.5) * step
            if any(r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1 for r in rs):
                hit += 1
    return hit * step * step


def _mostly_text(pg, region, blocks):
    """True when the crop region is body text with (almost) no graphics: the figure is elsewhere."""
    try:
        import fitz
        g = _area_union(_graphic_rects(pg), region)
        t = _area_union([fitz.Rect(b[:4]) for b in blocks if len(b[4].split()) >= 8], region)
        a = max(1.0, region.width * region.height)
        return g < 0.12 * a and t > 0.35 * a
    except Exception:
        return False


def _facing_graphic(doc, pi, cap_pat, cap_y=None):
    """Graphics cluster on the page facing the caption (previous page first when the caption sits in the top half
    of its page, next page first otherwise) that carries no figure caption of its own."""
    import fitz
    H0 = doc[pi].rect.height
    order = (pi - 1, pi + 1) if (cap_y is not None and cap_y < 0.5 * H0) else (pi + 1, pi - 1)
    for pj in order:
        if not (0 <= pj < len(doc)):
            continue
        pg = doc[pj]
        W, H = pg.rect.width, pg.rect.height
        blocks = [b for b in pg.get_text("blocks") if b[6] == 0]
        other_cap = [b for b in blocks if re.match(r"^\s*(fig(?:ure)?\.?|图)\s*\d+", b[4], re.I) and not cap_pat.match(b[4].replace("\n", " "))
                     and len(b[4].split()) >= 6]
        if other_cap:
            continue
        rs = [r for r in _graphic_rects(pg, 20) if r.y0 > 0.04 * H and r.y1 < 0.96 * H and (r.width < 0.98 * W or r.height < 0.98 * H)]
        if not rs:
            continue
        u = fitz.Rect(rs[0])
        for r in rs[1:]:
            u |= r
        u = fitz.Rect(u.x0 - 4, u.y0 - 4, u.x1 + 4, u.y1 + 4) & pg.rect
        if u.width * u.height >= 0.2 * W * H and u.width > 0.3 * W and _area_union(rs, u) > 0.25 * u.width * u.height:
            return pj, u
    return None

def render_page_fallback(pdf, page, outpng):
    if not shutil.which("pdftoppm") or not page:
        return {"ok": False, "reason": "no PyMuPDF and no pdftoppm/page: cannot extract figure"}
    stem = str(outpng)[:-4]
    try:
        subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-r", "110", "-png", "-singlefile", str(pdf), stem], timeout=40, check=True)
        return {"ok": True, "page": page, "method": "pdftoppm full-page snapshot (no crop)"}
    except Exception as e:
        return {"ok": False, "reason": f"pdftoppm failed: {e}"}


def to_png(path, work):
    p = Path(path)
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff"):
        return str(p), None
    dst = Path(work) / "fig" / (p.stem + ".png")
    for cmd in (["rsvg-convert", "-o", str(dst), str(p)], ["convert", str(p), str(dst)],
                ["inkscape", str(p), "--export-filename=" + str(dst)]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, timeout=40, check=True, capture_output=True)
                return str(dst), None
            except Exception:
                pass
    try:
        import cairosvg
        cairosvg.svg2png(url=str(p), write_to=str(dst))
        return str(dst), None
    except Exception:
        pass
    return None, f"cannot rasterise {p.name} for PPTX (no converter)"


def resolve_figure(fig, insp, work, slide_no):
    if not isinstance(fig, dict) or not (fig.get("ref") or fig.get("file")):
        return None, None
    if str(fig.get("ref", "")).lower() in ("none", "n/a", "") and not fig.get("file"):
        return None, None
    (Path(work) / "fig").mkdir(parents=True, exist_ok=True)
    if fig.get("file"):
        f = Path(fig["file"])
        if not f.exists():
            cand = [x for x in insp.get("images", []) if Path(x).name == f.name]
            f = Path(cand[0]) if cand else f
        if f.exists():
            png, err = to_png(f, work)
            if png:
                LOG["figures"].append({"slide": slide_no, "file": str(f), "used": png, "method": "provided file"})
                return png, None
            return None, err
        return None, f"figure file {fig['file']} not found"
    sid = fig.get("source")
    srcs = insp.get("sources", [])
    src = next((s for s in srcs if s["source_id"] == sid), srcs[0] if srcs else None)
    if not src or not src["path"].lower().endswith(".pdf"):
        return None, "figure source is not a PDF"
    out = Path(work) / "fig" / f"slide{slide_no:02d}_{re.sub(r'[^A-Za-z0-9]+', '', fig['ref'])}.png"
    try:
        page = int(fig.get("page")) if fig.get("page") else None
    except Exception:
        page = None
    r = crop_figure(src["path"], fig["ref"], page, out)
    r.update({"slide": slide_no, "ref": fig["ref"], "source": src["source_id"]})
    LOG["figures"].append(r)
    if r.get("ok"):
        return str(out), None
    return None, r.get("reason")


# ---------------------------------------------------------------- pptx helpers
def eff_box(sh, slide=None):
    """Effective (left, top, width, height) of a shape; placeholders inherit from layout then master."""
    try:
        box = [sh.left, sh.top, sh.width, sh.height]
    except Exception:
        box = [None] * 4
    if all(v for v in box[2:]) and box[0] is not None:
        return box
    if getattr(sh, "is_placeholder", False) and slide is not None:
        try:
            idx = sh.placeholder_format.idx
            typ = ph_type(sh)
            lay = slide.slide_layout
            cands = [p for p in lay.placeholders if p.placeholder_format.idx == idx] + \
                    [p for p in lay.slide_master.placeholders if ph_type(p) == typ or (typ in ("OBJECT", "BODY") and ph_type(p) == "BODY")]
            for c in cands:
                if c.width and c.height:
                    return [c.left or 0, c.top or 0, c.width, c.height]
        except Exception:
            pass
    return box


def apply_box(sh, box):
    sh.left, sh.top, sh.width, sh.height = [int(v) for v in box]


def ph_type(ph):
    try:
        return str(ph.placeholder_format.type).split(".")[-1].split(" ")[0].upper()
    except Exception:
        return ""


def pick_layout(prs, want, role, has_fig):
    lays = [l for m in prs.slide_masters for l in m.slide_layouts]
    if want:
        for l in lays:
            if l.name.lower() == str(want).lower():
                return l
        for l in lays:
            if str(want).lower() in l.name.lower():
                return l

    def types(l):
        return [ph_type(p) for p in l.placeholders]

    def find(pred):
        return next((l for l in lays if pred(l)), None)

    if role == "title":
        return find(lambda l: "CENTER_TITLE" in types(l)) or find(lambda l: "title slide" in l.name.lower()) or lays[0]
    if role in ("section", "transition"):
        s = find(lambda l: "section" in l.name.lower())
        if s:
            return s
    if has_fig:
        two = find(lambda l: "two content" in l.name.lower()) or find(lambda l: sum(t in ("OBJECT", "BODY") for t in types(l)) == 2 and "TITLE" in types(l))
        if two:
            return two
        to = find(lambda l: "title only" in l.name.lower())
        if to:
            return to
    return (find(lambda l: "title and content" in l.name.lower())
            or find(lambda l: "TITLE" in types(l) and any(t in ("OBJECT", "BODY") for t in types(l)))
            or find(lambda l: "TITLE" in types(l)) or lays[0])


def fit_size(text_lines, width_in, height_in, sizes, cj):
    """Largest font size (pt) whose estimated wrapped height fits the box."""
    for sz in sizes:
        cw = sz / 72.0 * (0.52 if not cj else 0.58)  # inches per latin char (CJK counted 1.8 units)
        cap = max(4, int((width_in - 0.45) * 0.92 / cw))
        lines = 0
        for t in text_lines:
            u = C.text_units(t) + 2
            lines += max(1, -(-int(u) // cap))
        if lines * sz / 72.0 * 1.22 + 0.1 * len(text_lines) * sz / 72.0 <= height_in * 0.95:
            return sz, lines
    return sizes[-1], None


def set_text(tf, items, size=None, levels=None):
    tf.clear()
    tf.word_wrap = True
    for i, t in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = t
        if levels and levels[i]:
            p.level = levels[i]
        if size:
            from pptx.util import Pt
            for r in p.runs:
                r.font.size = Pt(size)


def remove_shape(sh):
    el = sh._element
    el.getparent().remove(el)


def add_textbox(slide, x, y, w, h, text, size, gray=True, align_right=False):
    from pptx.util import Pt, Emu
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    tb = slide.shapes.add_textbox(Emu(int(x)), Emu(int(y)), Emu(int(w)), Emu(int(h)))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.text = text
    for p in tf.paragraphs:
        if align_right:
            p.alignment = PP_ALIGN.RIGHT
        for r in p.runs:
            r.font.size = Pt(size)
            if gray:
                r.font.color.rgb = RGBColor(0x59, 0x59, 0x59)
    tb.name = "evidence-footer" if align_right else "figure-caption"
    return tb


def add_picture_fit(slide, png, box):
    from pptx.util import Emu
    x, y, w, h = box
    try:
        from PIL import Image
        with Image.open(png) as im:
            iw, ih = im.size
    except Exception:
        iw, ih = None, None
        try:
            import struct
            with open(png, "rb") as f:
                head = f.read(24)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                iw, ih = struct.unpack(">II", head[16:24])
        except Exception:
            pass
    if iw and ih:
        sc = min(w / iw, h / ih)
        pw, phh = iw * sc, ih * sc
        x, y, w, h = x + (w - pw) / 2, y + (h - phh) / 2, pw, phh
    pic = slide.shapes.add_picture(png, Emu(int(x)), Emu(int(y)), Emu(int(w)), Emu(int(h)))
    return pic, (iw, ih)


CHAR_EM = 0.62  # average glyph width in em for the renderer's fallback sans fonts (DejaVu digits are ~0.64 em)


def _col_widths(data, ncol, w, sz, header=True):
    """Column widths (EMU) for font size sz: every column first gets room for its longest word (no word broken
    mid-word), the rest of the width goes to columns with long cells. None when the words alone do not fit."""
    em_in = sz / 72.0 * CHAR_EM
    words, longs = [], []
    for j in range(ncol):
        wl, ll = 1.0, 1.0
        for i, r in enumerate(data):
            if j >= len(r):
                continue
            f = 1.12 if (i == 0 and header) else 1.0  # bold header
            c = str(r[j])
            ll = max(ll, C.text_units(c) * f)
            wl = max([wl] + [C.text_units(t) * f for t in c.split()])
        words.append(wl)
        longs.append(ll)
    mins = [(wl * em_in + 0.24) * EMU_IN for wl in words]
    if sum(mins) > w:
        return None
    extra = w - sum(mins)
    want = [max(0.0, (ll - wl) * em_in * EMU_IN) for wl, ll in zip(words, longs)]
    tot = sum(want)
    if tot <= 0:
        return [int(m + extra / ncol) for m in mins]
    return [int(m + extra * min(1.0, wa / tot) if tot > extra else m + wa + (extra - tot) / ncol) for m, wa in zip(mins, want)]


def table_row_height(data, ncol, w, sz, widths=None):
    """Row height (EMU) that LibreOffice will really need: wrapped lines of the longest cell + cell margins."""
    widths = widths or [w / max(1, ncol)] * ncol
    cw = sz / 72.0 * CHAR_EM
    lines = 1
    for r in data:
        for j, c in enumerate(r[:ncol]):
            colw_in = max(0.2, widths[j] / EMU_IN - 0.2)
            lines = max(lines, -(-int(C.text_units(str(c)) * cw * 10) // max(1, int(colw_in * 10))))
    return int((lines * sz * 1.25 / 72.0 + 0.16) * EMU_IN)


def add_native_table(slide, tbl, box, cj, grow=False):
    """Editable PPTX table from plan values (header + rows). Column widths follow the content; the font is the
    largest size (up to 18 pt when grow=True, i.e. the table is alone in its column, else 14 pt) at which no word is
    broken and the rows fit the box; 10 pt is the floor."""
    from pptx.util import Emu, Pt
    header = [str(c) for c in tbl.get("header") or []]
    rows = [[str(c) for c in r] for r in tbl.get("rows") or []]
    ncol = max([len(header)] + [len(r) for r in rows])
    data = ([header] if header else []) + rows
    x, y, w, h = box
    nrow = len(data)
    top = 18 if grow else (14 if nrow <= 6 and ncol <= 4 else 12)
    sz, widths = None, None
    for cand in range(top, 9, -1):
        wd = _col_widths(data, ncol, w, cand, bool(header))
        if wd and sum(table_row_height([r], ncol, w, cand, wd) for r in data) <= h * 0.92:
            sz, widths = cand, wd
            break
    if sz is None:  # even 10 pt breaks a word or overflows: keep 10 pt, record it
        sz = 10
        widths = _col_widths(data, ncol, w, 10, bool(header)) or [w / ncol] * ncol
        exc("table_cramped", f"table '{str(tbl.get('caption', ''))[:40]}' does not fit cleanly at 10 pt: fewer columns or shorter headers", None)
    rhs = [table_row_height([r], ncol, w, sz, widths) for r in data]  # per-row heights: no padded short rows
    gf = slide.shapes.add_table(nrow, ncol, Emu(int(x)), Emu(int(y)), Emu(int(w)), Emu(int(sum(rhs))))
    for j, cw_ in enumerate(widths):
        gf.table.columns[j].width = Emu(int(cw_))
    for r, rh in zip(gf.table.rows, rhs):
        r.height = Emu(int(rh))
    gf.name = "data-table"
    t = gf.table
    for i, r in enumerate(data):
        for j in range(ncol):
            cell = t.cell(i, j)
            cell.text = r[j] if j < len(r) else ""
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(sz)
                    run.font.bold = (i == 0 and bool(header))
    return gf


def delete_all_slides(prs):
    lst = prs.slides._sldIdLst
    for sid in list(lst):
        prs.part.drop_rel(sid.rId)
        lst.remove(sid)


VERIFIED = {}


def loc_text(s):
    parts = []
    for j, e in enumerate(s.get("evidence") or [], 1):
        l = e.get("loc") or ""
        vp = VERIFIED.get((s.get("no"), j))
        if vp:  # replace the claimed page by the page where the quote was verified
            l = re.sub(r"p\.?\s*\d+", f"p.{vp}", l) if re.search(r"p\.?\s*\d+", l) else f"p.{vp} {l}".strip()
        src = e.get("source") or ""
        t = f"{src} {l}".strip()
        if t and t not in parts:
            parts.append(t)
    fig = s.get("figure") or {}
    if isinstance(fig, dict) and fig.get("ref") and str(fig.get("ref")).lower() not in ("none", "n/a"):
        f = f"{fig.get('ref')}"
        if not any(f in p for p in parts):
            parts.append(f)
    return "; ".join(parts)[:150]


def fill_slide(prs, slide, s, meta, png, fig_err, reuse=False):
    from pptx.util import Pt
    W, H = prs.slide_width, prs.slide_height
    role = str(s.get("role", "")).lower()
    title = s.get("title", "")
    bullets = [b for b in (s.get("bullets") or []) if str(b).strip()]
    levels = [1 if str(b).startswith(("- ", "  ")) else 0 for b in bullets]
    bullets = [re.sub(r"^(- |\s+)", "", str(b)) for b in bullets]
    cj = C.is_cjk(title + "".join(bullets))
    phs = list(slide.placeholders)
    tph = next((p for p in phs if ph_type(p) in ("TITLE", "CENTER_TITLE")), None)
    if tph is None and slide.shapes.title is not None:
        tph = slide.shapes.title
    bodies = [p for p in phs if p is not tph and ph_type(p) in ("BODY", "OBJECT", "SUBTITLE")]
    others = [p for p in phs if p is not tph and p not in bodies]
    if reuse:
        # reused starting-deck slide: text-bearing non-placeholder shapes count as bodies too
        if tph is None:
            cands = [sh for sh in slide.shapes if sh.has_text_frame]
            if cands:
                tph = cands[0]
        if not bodies:
            bodies = [sh for sh in slide.shapes if sh.has_text_frame and sh is not tph and sh.name not in ("evidence-footer", "figure-caption")]
        for sh in list(slide.shapes):  # old footers/captions from a previous build
            if sh.name in ("evidence-footer", "figure-caption"):
                remove_shape(sh)
    if tph is not None:
        tb = eff_box(tph, slide)
        tw = (tb[2] or W * 0.85) / EMU_IN
        th = (tb[3] or H * 0.15) / EMU_IN
        sizes = [40, 36, 32, 30, 28, 26, 24, 22, 20] if role == "title" else [36, 32, 30, 28, 26, 24, 22, 20]
        sz, _ = fit_size([title], tw, th * 0.92, sizes, cj)
        set_text(tph.text_frame, [title], size=sz)  # explicit: inherited title sizes (often 44 pt) overflow upwards
        if sz < 28:
            LOG["font_size_adjustments"].append({"slide": s.get("no"), "shape": "title", "size_pt": sz})
    else:
        exc("template_conflict", "layout has no title placeholder; title added as text box", s.get("no"))
        add_textbox(slide, W * 0.05, H * 0.05, W * 0.9, H * 0.15, title, 28, gray=False)
    if role == "title":
        sub = bullets or [x for x in (meta.get("subtitle"), meta.get("presenter"), meta.get("occasion")) if x]
        if bodies:
            bb = eff_box(bodies[0], slide)
            bw = (bb[2] or W * 0.7) / EMU_IN
            bh = (bb[3] or H * 0.25) / EMU_IN
            ssz, _ = fit_size(sub, bw, bh * 0.85, [24, 22, 20, 18, 16, 14, 12], C.is_cjk("".join(sub)))
            set_text(bodies[0].text_frame, sub, size=ssz)
            for b in bodies[1:]:
                remove_shape(b)
        elif sub:
            add_textbox(slide, W * 0.1, H * 0.6, W * 0.8, H * 0.2, "\n".join(sub), 20, gray=False)
        for o in others:
            if not o.has_text_frame or not o.text_frame.text.strip():
                remove_shape(o)
        return
    text_box = None
    pic_box = None
    tbl = s.get("table") if isinstance(s.get("table"), dict) and s["table"].get("rows") else None
    both = bool(tbl and png)
    if tbl and not png:
        fig_err = None
        png = "__TABLE__"
    if bodies:
        b0 = bodies[0]
        text_box = eff_box(b0, slide)
        if not all(text_box[2:]):
            text_box = [W * 0.06, H * 0.22, W * 0.88, H * 0.66]
        apply_box(b0, text_box)
        if png or fig_err:
            if len(bodies) >= 2:
                b1 = bodies[1]
                pic_box = eff_box(b1, slide)
                if not all(pic_box[2:]):
                    pic_box = [text_box[0] + text_box[2] * 0.5, text_box[1], text_box[2] * 0.5, text_box[3]]
                remove_shape(b1)
            else:
                if bullets:
                    x, y, w, h = text_box
                    tf = 0.40 if W / H > 1.5 else 0.46  # 4:3 slides need a wider text column
                    pic_box = [x + w * (tf + 0.02), y, w * (0.98 - tf), h]
                    text_box = [x, y, w * tf, h]
                    apply_box(b0, text_box)
                else:
                    pic_box = list(text_box)
        if png == "__TABLE__" and bullets and pic_box and text_box and pic_box[0] > text_box[0]:
            ncol_t = max([len(tbl.get("header") or [])] + [len(r) for r in tbl.get("rows") or []])
            if ncol_t >= 4:  # wide table: give it ~62% of the span so headers are not broken mid-word
                x0, x1 = text_box[0], pic_box[0] + pic_box[2]
                span = x1 - x0
                text_box = [x0, text_box[1], span * 0.35, text_box[3]]
                pic_box = [x0 + span * 0.38, pic_box[1], span * 0.62, pic_box[3]]
                apply_box(b0, text_box)
        for b in bodies[2:]:
            remove_shape(b)
        if bullets:
            sizes = [24, 22, 20, 18, 16, 14, 12] if (png or fig_err) else [28, 26, 24, 22, 20, 18, 16, 14, 12]
            sz, _ = fit_size(bullets, text_box[2] / EMU_IN, text_box[3] / EMU_IN * 0.88, sizes, cj)
            set_text(b0.text_frame, bullets, size=sz, levels=levels)  # explicit: inherited level-1 size is often 32 pt
            if sz < 24:
                LOG["font_size_adjustments"].append({"slide": s.get("no"), "shape": "body", "size_pt": sz})
            if sz <= 12:
                exc("text_overflow_risk", "body text needed <= 12 pt; consider shortening bullets", s.get("no"))
        else:
            remove_shape(b0)
    else:
        tb = eff_box(tph, slide) if tph is not None else None
        top = (tb[1] + tb[3]) if tb and tb[3] else H * 0.2
        area = [W * 0.05, top + H * 0.02, W * 0.9, H * 0.9 - top]
        if png or fig_err:
            wide = png == "__TABLE__" and max([len(tbl.get("header") or [])] + [len(r) for r in tbl.get("rows") or []]) >= 4
            tf_, pf_ = (0.35, 0.62) if wide else (0.45, 0.53)
            pic_box = [area[0] + area[2] * (1 - pf_), area[1], area[2] * pf_, area[3]] if bullets else area
            area = [area[0], area[1], area[2] * tf_, area[3]] if bullets else area
        if bullets:
            sz, _ = fit_size(bullets, area[2] / EMU_IN, area[3] / EMU_IN, [24, 22, 20, 18, 16, 14, 12], cj)
            tb = add_textbox(slide, *area, "\n".join("• " + b for b in bullets), sz, gray=False)
            tb.name = "body-text"
    for o in others:
        if not o.has_text_frame or not o.text_frame.text.strip():
            remove_shape(o)
    if pic_box:
        x, y, w, h = pic_box
        cap_h = H * 0.06
        fig = s.get("figure") or {}
        if both:  # table on top, figure below in the same column, only if the figure still gets legible space
            gf = add_native_table(slide, tbl, (x, y, w, h * 0.6), cj)
            y2 = y + gf.height + H * 0.03
            room = h - (y2 - y) - cap_h
            if room >= EMU_IN * 2.2:
                pic, size = add_picture_fit(slide, png, (x, y2, w, room))
                pic.name = f"figure {fig.get('ref', '')}".strip()
                add_textbox(slide, x, pic.top + pic.height + H * 0.005, w, cap_h,
                            f"{fig.get('ref', '')} ({fig.get('source', '')} p.{fig.get('page', '?')})", 10)
            else:
                exc("figure_dropped_for_space", f"{fig.get('ref')} not placed: the table leaves {room / EMU_IN:.1f} in; put the figure on its own slide", s.get("no"))
                add_textbox(slide, x, y2, w, cap_h, f"See {fig.get('ref', '')} ({fig.get('source', '')} p.{fig.get('page', '?')})", 10)
        elif png == "__TABLE__":
            add_native_table(slide, tbl, (x, y, w, h - cap_h), cj, grow=True)
            if tbl.get("caption"):
                add_textbox(slide, x, y + h - cap_h, w, cap_h, str(tbl["caption"])[:150], 10)
        elif png:
            pic, size = add_picture_fit(slide, png, (x, y, w, h - cap_h))
            pic.name = f"figure {fig.get('ref', '')}".strip()
            cap = f"{fig.get('ref', '')} — {fig.get('caption', '')}".strip(" —")
            src = f" ({fig.get('source', '')} p.{fig.get('page', '?')})" if fig.get("ref") else ""
            maxc = max(40, int(w / EMU_IN * 13))  # about two lines at 10 pt
            ct = cap + src
            if len(ct) > maxc:  # never show a cut-off caption: fall back to the short reference
                ct = f"{fig.get('ref', '')}{src}".strip()
            add_textbox(slide, x, pic.top + pic.height + H * 0.005, w, cap_h, ct, 10)
        else:
            from pptx.enum.shapes import MSO_SHAPE
            from pptx.util import Emu
            ph = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(int(x)), Emu(int(y)), Emu(int(w)), Emu(int(h - cap_h)))
            ph.fill.background()
            ph.text_frame.text = f"[{fig.get('ref', 'Figure')} not embedded: {fig_err}. See source {fig.get('source', '')} p.{fig.get('page', '?')}]"
            for p in ph.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(12)
            ph.name = "figure-placeholder"
            exc("missing_figure", f"{fig.get('ref')}: {fig_err}", s.get("no"))
    # evidence footer (bottom right, small)
    lt = loc_text(s)
    num = f"{s.get('no', '')}/{meta.get('_n', '')}"
    zh = C.is_cjk(meta.get("language", "")) or str(meta.get("language", "")).lower().startswith("zh")
    if lt or s.get("strength"):
        txt = f"Evidence: {s.get('strength', 'n/a')} | {lt} | {num}" if lt else f"Evidence: {s.get('strength')} | {num}"
        if zh:
            txt = f"证据强度: {s.get('strength', 'n/a')} | 来源: {lt} | {num}"
    else:
        txt = num
    add_textbox(slide, W * 0.42, H * 0.915, W * 0.56, H * 0.06, txt, 9, align_right=True)


def set_notes(slide, s, meta):
    notes = (s.get("notes") or "").strip()
    extra = []
    if s.get("_t0") is not None:
        a, b = int(s["_t0"]), int(s["_t0"] + float(s.get("seconds") or 0))
        notes = f"[{a // 60}:{a % 60:02d}-{b // 60}:{b % 60:02d}] " + notes
    if s.get("_qa"):
        extra.append("[Likely questions]\n" + "\n".join(s["_qa"]))
    if s.get("seconds"):
        extra.append(f"[Time] ~{int(float(s['seconds']))} s")
    lt = loc_text(s)
    if lt:
        extra.append(f"[Sources] {lt}")
    if s.get("strength"):
        extra.append(f"[Evidence strength] {s['strength']}")
    if s.get("transition"):
        extra.append(f"[Transition] {s['transition']}")
    try:
        slide.notes_slide.notes_text_frame.text = notes + ("\n\n" + "\n".join(extra) if extra else "")
    except Exception as e:
        exc("notes_failed", repr(e)[:150], s.get("no"))


def annotate_timing_qa(slides, work):
    """Cumulative time stamps for every slide's notes; Q&A summary (question -> slide) on the last slide's notes."""
    t = 0.0
    for s in slides:
        s["_t0"] = t
        t += float(s.get("seconds") or 0)
    qa = C.load_json(Path(work) / "qa.json", {}) or {}
    qs = qa.get("questions") or []
    if slides and qs:
        def short(a):
            a = re.sub(r"\s+", " ", str(a or "")).strip()
            m = re.match(r"(.{20,220}?[.。!?])(\s|$)", a)
            if m:
                return m.group(1)
            return (a[:200].rsplit(" ", 1)[0] + " …") if len(a) > 200 else a
        slides[-1]["_qa"] = [f"Q{k}: {str(q.get('q') or q.get('question', ''))[:100]} A: {short(q.get('answer'))} (slide {','.join(str(x) for x in (q.get('slides') or []))})"
                             for k, q in enumerate(qs[:8], 1)]


def build_python_pptx(plan, insp, work, out_path):
    from pptx import Presentation
    meta = plan.get("meta", {})
    slides = plan.get("slides", [])
    meta["_n"] = len(slides)
    pc = C.load_json(Path(work) / "plan_check.json", {}) or {}
    for v in pc.get("verified", []):
        if v.get("found") and "slide" in v:
            VERIFIED[(v["slide"], v["evidence"])] = v.get("found_page")
    annotate_timing_qa(slides, work)
    tpl = (insp.get("templates") or [None])[0]
    deck = (insp.get("starting_decks") or [None])[0]
    adapt = str(meta.get("base", "")).lower() == "starting_deck" or any(s.get("base_slide") for s in slides)
    if adapt and deck:
        base = deck["path"]
    elif tpl:
        base = tpl["path"]
    elif deck:
        base = deck["path"]
        exc("template_missing", "no template file found; used the provided deck as the style base")
    else:
        base = None
        exc("template_missing", "no template or deck supplied; python-pptx default template used")
    prs = Presentation(base) if base else Presentation()
    LOG["base_file"] = base
    covers, clog = C.template_text_covers(base, meta.get("template_text")) if base else ([], [])
    if clog:
        LOG["template_text_covers"] = clog
    LOG["mode"] = "adapt" if (adapt and deck) else "generate"
    orig = list(prs.slides)
    orig_ids = list(prs.slides._sldIdLst)
    used = set()
    new_order = []
    if LOG["mode"] == "generate":
        delete_all_slides(prs)
    for s in slides:
        no = s.get("no")
        png, ferr = resolve_figure(s.get("figure"), insp, work, int(no or 0))
        if ferr:
            LOG["figures"].append({"slide": no, "error": ferr})
        bs = s.get("base_slide")
        if LOG["mode"] == "adapt" and bs and 1 <= int(bs) <= len(orig) and int(bs) not in used:
            sl = orig[int(bs) - 1]
            used.add(int(bs))
            prof = next((x for x in (deck or {}).get("slides", []) if x.get("no") == int(bs)), {})
            old = " | ".join(prof.get("texts", []))[:160]
            fill_slide(prs, sl, s, meta, png, ferr, reuse=True)
            new_order.append(orig_ids[int(bs) - 1])
            action = f"edited starting-deck slide {bs} (was: '{old}') -> now slide {no}: '{str(s.get('title', ''))[:100]}'"
        else:
            has_tbl = isinstance(s.get("table"), dict) and bool(s["table"].get("rows"))
            lay = pick_layout(prs, s.get("layout"), str(s.get("role", "")).lower(), bool(png or ferr or has_tbl))
            sl = prs.slides.add_slide(lay)
            fill_slide(prs, sl, s, meta, png, ferr)
            new_order.append(prs.slides._sldIdLst[-1])
            action = f"new slide from layout '{lay.name}'"
        for cx in covers:  # slide-level cover over master text that names another occasion (master untouched)
            from pptx.oxml import parse_xml
            el = parse_xml(cx.replace('id="9000"', f'id="{sl.shapes._next_shape_id}"'))
            sl.shapes._spTree.append(el)
        set_notes(sl, s, meta)
        LOG["slides"].append({"no": no, "action": action, "layout": sl.slide_layout.name, "figure_png": png})
    if LOG["mode"] == "adapt":
        lst = prs.slides._sldIdLst
        for k, sid in enumerate(orig_ids, 1):
            if k not in used:
                prof = next((x for x in (deck or {}).get("slides", []) if x.get("no") == k), {})
                LOG["slides"].append({"removed_starting_slide": k, "was": " | ".join(prof.get("texts", []))[:160]})
                prs.part.drop_rel(sid.rId)
                lst.remove(sid)
        for sid in new_order:
            lst.remove(sid)
            lst.append(sid)
    prs.save(out_path)
    return len(prs.slides)


def build_stdlib(plan, insp, work, pptx_path):
    """python-pptx unavailable: edit the template's OOXML directly (stdlib), else write a minimal deck."""
    meta = plan.get("meta", {})
    slides = plan.get("slides", [])
    meta["_n"] = len(slides)
    pc = C.load_json(Path(work) / "plan_check.json", {}) or {}
    for v in pc.get("verified", []):
        if v.get("found") and "slide" in v:
            VERIFIED[(v["slide"], v["evidence"])] = v.get("found_page")
    base = ((insp.get("templates") or insp.get("starting_decks") or [None])[0] or {}).get("path")
    figs, foots = {}, {}
    for s in slides:
        png, ferr = resolve_figure(s.get("figure"), insp, work, int(s.get("no") or 0))
        if png and png.lower().endswith((".png", ".jpg", ".jpeg")):
            figs[s.get("no")] = png
        elif ferr or (png and not figs.get(s.get("no"))):
            exc("missing_figure", f"{(s.get('figure') or {}).get('ref')}: {ferr or 'unsupported image type'}", s.get("no"))
        lt = loc_text(s)
        if str(s.get("role", "")).lower() != "title":
            foots[s.get("no")] = (f"Evidence: {s.get('strength', 'n/a')} | {lt} | " if lt else "") + f"{s.get('no')}/{len(slides)}"
    annotate_timing_qa(slides, work)
    notes = {}
    for s in slides:
        extra = []
        if s.get("_qa"):
            extra.append("[Likely questions]\n" + "\n".join(s["_qa"]))
        if s.get("seconds"):
            extra.append(f"[Time] ~{int(float(s['seconds']))} s")
        lt = loc_text(s)
        if lt:
            extra.append(f"[Sources] {lt}")
        if s.get("strength"):
            extra.append(f"[Evidence strength] {s['strength']}")
        if s.get("transition"):
            extra.append(f"[Transition] {s['transition']}")
        a, b = int(s["_t0"]), int(s["_t0"] + float(s.get("seconds") or 0))
        notes[s.get("no")] = f"[{a // 60}:{a % 60:02d}-{b // 60}:{b % 60:02d}] " + (s.get("notes") or "").strip() + ("\n\n" + "\n".join(extra) if extra else "")
    if base:
        try:
            import template_ooxml
            covers, clog = C.template_text_covers(base, meta.get("template_text"))
            if clog:
                LOG["template_text_covers"] = clog
            n, log = template_ooxml.build(plan, base, str(pptx_path), figs, foots, notes, covers=covers)
            LOG["slides"] = log
            LOG["base_file"] = base
            LOG["mode"] = "generate (stdlib OOXML on template)"
            LOG["engine"] = "stdlib OOXML editor (python-pptx unavailable; template masters/layouts/theme kept)"
            if any(s.get("base_slide") for s in slides):
                exc("adapt_degraded", "python-pptx missing: starting-deck slides regenerated from its layouts instead of edited in place")
            return n
        except Exception as e:
            exc("template_ooxml_failed", repr(e)[:200])
    import minimal_pptx
    n = minimal_pptx.build(plan, pptx_path)
    LOG["engine"] = "stdlib minimal writer (python-pptx unavailable; template NOT inherited)"
    exc("template_not_inherited", "deck written by the stdlib minimal writer without the template masters")
    return n


def main():
    args = C.parse_args([("--pptx", {"default": "presentation.pptx"})])
    work, out = Path(args.work), Path(args.out)
    insp = C.load_json(work / "inspect.json", {})
    plan = C.load_json(work / "plan.json")
    if not plan:
        print("ERROR: plan.json missing/invalid")
        sys.exit(1)
    out.mkdir(parents=True, exist_ok=True)
    pptx_path = out / args.pptx
    try:
        n = build_python_pptx(plan, insp, work, pptx_path)
        LOG["engine"] = "python-pptx"
    except ImportError:
        n = build_stdlib(plan, insp, work, pptx_path)
    LOG["pptx"] = str(pptx_path)
    LOG["n_slides"] = n
    (work / "build_log.json").write_text(json.dumps(LOG, ensure_ascii=False, indent=1), encoding="utf8")
    figs_ok = sum(1 for f in LOG["figures"] if f.get("ok") or f.get("method") == "provided file")
    print(f"BUILT {pptx_path} slides={n} engine={LOG['engine']} mode={LOG.get('mode')} base={LOG.get('base_file')}")
    print(f"figures embedded={figs_ok}, font-size adjustments={len(LOG['font_size_adjustments'])}")
    for f in LOG["figures"]:
        if f.get("ok"):
            print(f"  fig slide {f['slide']}: {f.get('ref')} p.{f.get('page')} {f.get('px')} ink={f.get('ink_fraction')} ({f.get('method')})")
    for e in LOG["exceptions"]:
        print("EXCEPTION:", json.dumps(e, ensure_ascii=False))
    print("Next: render_check.py")


if __name__ == "__main__":
    try:
        main()
    finally:
        _n = C.elapsed_note(__import__("os").environ.get("TALK_WORK", "/app/work"))
        if _n:
            print(_n)
