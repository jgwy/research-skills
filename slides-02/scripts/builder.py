"""Build /app/output/presentation.pptx from plan.json on the actual template or starting deck (python-pptx).

Generate/adapt: open the target template, drop its sample slides, add one slide per plan entry on the layout that
fits the slide's role (title / section / content / visual / two-column), fill placeholders, add native tables and
charts, cropped PDF figures, footers cloned from the layout, and speaker notes. Edit: open the starting deck, keep
slides untouched unless the plan edits them, rewrite text in place (keeping run formatting), insert/delete/
reorder slides. The master, layouts and theme are never written to.
"""
import copy
import math
import os
import re
import shutil

from common import WORK, OUT, IN, wpath, opath, load_json, has_cjk, text_width_em

from pptx import Presentation
from pptx.util import Emu, Pt, Inches
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from lxml import etree

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NSM = {"a": A, "p": P}
FOOTER_TYPES = ("FOOTER", "SLIDE_NUMBER", "DATE")


def ph_kind(ph):
    t = str(ph.placeholder_format.type)
    for k in ("CENTER_TITLE", "SUBTITLE", "TITLE", "BODY", "OBJECT", "PICTURE", "CHART", "TABLE", "FOOTER",
              "SLIDE_NUMBER", "DATE", "VERTICAL"):
        if k in t:
            return k
    return t


def content_phs(container):
    return [p for p in container.placeholders if ph_kind(p) in ("BODY", "OBJECT", "PICTURE", "CHART", "TABLE")
            and p.placeholder_format.idx != 0]


def layout_sig(lay):
    kinds = [ph_kind(p) for p in lay.placeholders]
    return {"title": "TITLE" in kinds or "CENTER_TITLE" in kinds, "ctr": "CENTER_TITLE" in kinds,
            "sub": "SUBTITLE" in kinds, "n_content": len(content_phs(lay)), "name": (lay.name or "").lower()}


def pick_layout(prs, role, need, override=None):
    """need: 'text', 'visual', 'two', 'title', 'section'."""
    lays = list(prs.slide_layouts)
    if override is not None:
        if isinstance(override, int) and 0 <= override < len(lays):
            return lays[override]
        for l in lays:
            if str(override).lower() == (l.name or "").lower():
                return l
    best, bs = lays[0], -1e9
    for l in lays:
        s = layout_sig(l)
        n = s["name"]
        sc = 0
        if "vertical" in n or "竖排" in n:
            sc -= 100
        if need == "title":
            sc += 50 * s["ctr"] + 20 * s["sub"] + 30 * ("title slide" in n or "标题幻灯片" in n) - 10 * s["n_content"]
        elif need == "section":
            sc += 40 * ("section" in n or "节" in n) + 10 * s["title"] - 5 * s["n_content"]
        elif need == "visual":
            sc += 30 * s["title"] - 20 * s["ctr"] + 40 * ("title only" in n or "仅标题" in n) + \
                (10 if s["n_content"] == 1 else 0) - 15 * max(0, s["n_content"] - 1) - 10 * s["sub"]
        elif need == "two":
            sc += 30 * s["title"] - 20 * s["ctr"] + (40 if s["n_content"] == 2 else 0) + \
                (15 if s["n_content"] == 1 else 0) + 20 * ("two content" in n or "两栏" in n) - 30 * ("comparison" in n)
        else:  # text
            sc += 30 * s["title"] - 20 * s["ctr"] + (40 if s["n_content"] == 1 else 0) + \
                20 * ("content" in n or "内容" in n) - 10 * max(0, s["n_content"] - 1) - 10 * s["sub"] - \
                25 * ("caption" in n)
        if sc > bs:
            best, bs = l, sc
    return best


def box_of(ph, prs):
    """(left, top, width, height) in EMU for a slide/layout placeholder, inherited when not set."""
    try:
        if ph.width and ph.height:
            return int(ph.left), int(ph.top), int(ph.width), int(ph.height)
    except Exception:
        pass
    W, H = prs.slide_width, prs.slide_height
    return int(W * 0.06), int(H * 0.22), int(W * 0.88), int(H * 0.68)


def content_area(slide, prs, layout):
    cps = content_phs(layout)
    if cps:
        return [box_of(p, prs) for p in cps]
    W, H = prs.slide_width, prs.slide_height
    top = H * 0.2
    for p in layout.placeholders:
        if ph_kind(p) == "TITLE":
            l, t, w, h = box_of(p, prs)
            top = t + h + H * 0.02
    return [(int(W * 0.06), int(top), int(W * 0.88), int(H * 0.92 - top))]


# ---------------- text sizing ----------------

def _sz_from(el, lvl):
    if el is None:
        return None
    x = el.find(f".//a:lstStyle/a:lvl{lvl}pPr/a:defRPr", NSM)
    if x is not None and x.get("sz"):
        return int(x.get("sz")) / 100
    return None


def inherited_size(ph, is_title, lvl=1):
    """Font size (pt) the placeholder inherits: layout placeholder lstStyle -> master placeholder -> txStyles."""
    try:
        lay_ph = ph._base_placeholder if hasattr(ph, "_base_placeholder") else None
    except Exception:
        lay_ph = None
    for el in ([lay_ph._element] if lay_ph is not None else []):
        s = _sz_from(el, lvl)
        if s:
            return s
    try:
        mst_ph = lay_ph._base_placeholder if lay_ph is not None else None
        if mst_ph is not None:
            s = _sz_from(mst_ph._element, lvl)
            if s:
                return s
    except Exception:
        pass
    try:
        master = ph.part.slide_layout.slide_master if hasattr(ph.part, "slide_layout") else None
        if master is not None:
            sty = "titleStyle" if is_title else "bodyStyle"
            x = master._element.find(f"p:txStyles/p:{sty}/a:lvl{lvl}pPr/a:defRPr", NSM)
            if x is not None and x.get("sz"):
                return int(x.get("sz")) / 100
    except Exception:
        pass
    return 32.0 if is_title else 20.0


def est_height_pt(paras, size, width_emu, title=False):
    """paras: list of (text, level). Estimated rendered height in pt at font size `size` (conservative: wide
    fallback fonts such as DejaVu replace missing template fonts in the renderer)."""
    usable = (width_emu / 12700 - 14.4) * 0.94
    h = 0.0
    for text, lvl in paras:
        indent = 0 if title else (20 + 22 * lvl)
        w = max(40.0, usable - indent)
        em = text_width_em(text) * size
        lines = max(1, math.ceil(em / w))
        h += lines * size * 1.18 + (0 if title else size * 0.35)
    return h + 7.2


def fit_size(paras, base, width, height, min_pt, title=False):
    s = base
    while s > min_pt and est_height_pt(paras, s, width, title) > height / 12700 * 0.95:
        s -= 1
    ok = est_height_pt(paras, s, width, title) <= height / 12700
    return s, ok


# ---------------- text writing ----------------

def parse_bullets(bullets):
    out = []
    for b in bullets or []:
        if isinstance(b, dict):
            out.append((str(b.get("text", "")), int(b.get("level", 0))))
        else:
            s = str(b)
            m = re.match(r"^(\s*)[-*•]\s+", s)
            lvl = 0
            if m:
                lvl = 1 if len(m.group(1)) >= 2 else 0
                s = s[m.end():]
            out.append((s.strip(), lvl))
    return [x for x in out if x[0]]


def set_paragraphs(tf, paras, size=None, keep_format=True):
    """Replace a text frame's paragraphs keeping the first paragraph's pPr and first run's rPr."""
    txBody = tf._txBody
    ps = txBody.findall(f"{{{A}}}p")
    pPr0 = rPr0 = None
    if keep_format and ps:
        x = ps[0].find(f"{{{A}}}pPr")
        pPr0 = copy.deepcopy(x) if x is not None else None
        r = ps[0].find(f".//{{{A}}}r/{{{A}}}rPr")
        rPr0 = copy.deepcopy(r) if r is not None else None
    for p in ps:
        txBody.remove(p)
    for text, lvl in paras:
        p = etree.SubElement(txBody, f"{{{A}}}p")
        if pPr0 is not None:
            pp = copy.deepcopy(pPr0)
            p.append(pp)
        else:
            pp = None
        if lvl:
            if pp is None:
                pp = etree.SubElement(p, f"{{{A}}}pPr")
            pp.set("lvl", str(lvl))
        elif pp is not None and "lvl" in pp.attrib:
            del pp.attrib["lvl"]
        r = etree.SubElement(p, f"{{{A}}}r")
        rp = copy.deepcopy(rPr0) if rPr0 is not None else etree.Element(f"{{{A}}}rPr")
        rp.set("lang", "zh-CN" if has_cjk(text) else rp.get("lang", "en-US"))
        if size:
            rp.set("sz", str(int(round(size * 100))))
        r.insert(0, rp)
        t = etree.SubElement(r, f"{{{A}}}t")
        t.text = text
    if not txBody.findall(f"{{{A}}}p"):
        etree.SubElement(txBody, f"{{{A}}}p")


def add_textbox(slide, box, paras, size, bold_first=False, align=None, color=None):
    l, t, w, h = box
    tb = slide.shapes.add_textbox(Emu(l), Emu(t), Emu(w), Emu(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, (text, lvl) in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        r = p.add_run()
        r.text = text
        r.font.size = Pt(size)
        if bold_first and i == 0:
            r.font.bold = True
        if align is not None:
            p.alignment = align
    return tb


# ---------------- footers ----------------

def clone_footers(slide, layout, footer_text=None, want=("FOOTER", "SLIDE_NUMBER")):
    tree = slide.shapes._spTree
    have = {ph_kind(p) for p in slide.placeholders}
    ids = [int(x.get("id")) for x in tree.iter(f"{{{P}}}cNvPr") if x.get("id", "").isdigit()]
    nid = max(ids + [1]) + 1
    added = []
    for lp in layout.placeholders:
        k = ph_kind(lp)
        if k not in want or k in have:
            continue
        el = copy.deepcopy(lp._element)
        c = el.find(f".//{{{P}}}cNvPr")
        c.set("id", str(nid)); nid += 1
        if k == "FOOTER" and footer_text:
            ps = el.findall(f".//{{{A}}}p")
            if ps:
                body = ps[0].getparent()
                for p in ps:
                    body.remove(p)
                p = etree.SubElement(body, f"{{{A}}}p")
                r = etree.SubElement(p, f"{{{A}}}r")
                etree.SubElement(r, f"{{{A}}}rPr").set("lang", "zh-CN" if has_cjk(footer_text) else "en-US")
                etree.SubElement(r, f"{{{A}}}t").text = footer_text
        if k == "SLIDE_NUMBER" and el.find(f".//{{{A}}}fld") is None:
            ps = el.findall(f".//{{{A}}}p")
            body = ps[0].getparent() if ps else None
            if body is not None:
                for p in ps:
                    body.remove(p)
                p = etree.SubElement(body, f"{{{A}}}p")
                f = etree.SubElement(p, f"{{{A}}}fld"); f.set("id", "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}")
                f.set("type", "slidenum"); etree.SubElement(f, f"{{{A}}}t").text = "‹#›"
        tree.append(el)
        added.append(k)
    return added


# ---------------- visuals ----------------

def fit_picture(slide, img_path, box):
    l, t, w, h = box
    try:
        from PIL import Image  # type: ignore
        with Image.open(img_path) as im:
            iw, ih = im.size
    except Exception:
        from common import png_size
        iw, ih = png_size(img_path)
    if not iw or not ih:
        pic = slide.shapes.add_picture(img_path, Emu(l), Emu(t), height=Emu(h))
        return pic
    scale = min(w / iw, h / ih)
    pw, ph = int(iw * scale), int(ih * scale)
    pic = slide.shapes.add_picture(img_path, Emu(l + (w - pw) // 2), Emu(t + (h - ph) // 2), Emu(pw), Emu(ph))
    return pic


CHART_TYPES = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
               "stacked": XL_CHART_TYPE.COLUMN_STACKED, "line": XL_CHART_TYPE.LINE_MARKERS,
               "pie": XL_CHART_TYPE.PIE, "scatter": XL_CHART_TYPE.XY_SCATTER}


def add_chart(slide, spec, box):
    l, t, w, h = box
    typ = str(spec.get("type", "column")).lower()
    ct = CHART_TYPES.get(typ, XL_CHART_TYPE.COLUMN_CLUSTERED)
    series = spec.get("series") or []
    if typ == "scatter":
        cd = XyChartData()
        for s in series:
            ser = cd.add_series(str(s.get("name", "")))
            for x, y in zip(s.get("x", []), s.get("values", s.get("y", []))):
                ser.add_data_point(float(x), float(y))
    else:
        cd = CategoryChartData()
        cd.categories = [str(c) for c in spec.get("categories", [])]
        for s in series:
            cd.add_series(str(s.get("name", "")), [None if v is None else float(v) for v in s.get("values", [])])
    gf = slide.shapes.add_chart(ct, Emu(l), Emu(t), Emu(w), Emu(h), cd)
    ch = gf.chart
    ch.font.size = Pt(int(spec.get("font_pt", 12)))
    ch.has_legend = len(series) > 1 or typ == "pie"
    if ch.has_legend:
        ch.legend.position = XL_LEGEND_POSITION.BOTTOM
        ch.legend.include_in_layout = False
    if spec.get("title"):
        ch.has_title = True
        ch.chart_title.text_frame.text = str(spec["title"])
    else:
        ch.has_title = False
    if spec.get("data_labels", True) and typ != "scatter":
        pl = ch.plots[0]
        pl.has_data_labels = True
        dl = pl.data_labels
        dl.number_format = spec.get("number_format", "General")
        dl.number_format_is_linked = False
        dl.font.size = Pt(int(spec.get("font_pt", 12)) - 1)
    if typ not in ("pie",):
        try:
            if spec.get("unit") or spec.get("y_title"):
                ch.value_axis.has_title = True
                ch.value_axis.axis_title.text_frame.text = str(spec.get("y_title") or spec.get("unit"))
            if spec.get("x_title"):
                ch.category_axis.has_title = True
                ch.category_axis.axis_title.text_frame.text = str(spec["x_title"])
            ch.value_axis.has_major_gridlines = True
        except Exception:
            pass
    return gf


def table_min_width(spec, size):
    """EMU width the table needs at `size` pt so that no word is split (same model as add_table)."""
    header = [str(x) for x in spec.get("header") or spec.get("columns") or []]
    rows = [[("" if c is None else str(c)) for c in r] for r in spec.get("rows") or []]
    allrows = ([header] if header else []) + rows
    ncols = max([len(r) for r in allrows] + [1])
    cell = lambda r, c: r[c] if c < len(r) else ""
    word = [max(max((text_width_em(x) for x in cell(r, c).split()), default=1) for r in allrows) * 1.1 + 1.2
            for c in range(ncols)]
    return sum(word) * size * 12700


def add_table(slide, spec, box, base_pt=None):
    header = [str(x) for x in spec.get("header") or spec.get("columns") or []]
    rows = [[("" if c is None else str(c)) for c in r] for r in spec.get("rows") or []]
    nrows = len(rows) + (1 if header else 0)
    ncols = max([len(header)] + [len(r) for r in rows] + [1])
    l, t, w, h = box
    allrows = ([header] if header else []) + rows
    cell = lambda r, c: r[c] if c < len(r) else ""
    # longest single word per column must fit on one line; whole cell text preferred on one line
    # cell margins (0.1 in each side = 14.4 pt) plus a 10% safety for wide fallback fonts
    word = [max(max((text_width_em(x) for x in cell(r, c).split()), default=1) for r in allrows) * 1.1 + 1.2
            for c in range(ncols)]
    full = [max(text_width_em(cell(r, c)) for r in allrows) * 1.1 + 1.2 for c in range(ncols)]
    size = int(spec.get("font_pt") or base_pt or (18 if nrows <= 6 else 16 if nrows <= 9 else 14 if nrows <= 13 else 12))
    while size > 10:
        need_rows = nrows * size * 1.9 * 12700
        if sum(word) * size * 12700 <= w and need_rows <= h:
            break
        size -= 1
    # widths: full text if it fits, else proportional between word-min and full
    tot_full = sum(full) * size * 12700
    if tot_full <= w:
        widths = [f * size * 12700 for f in full]
        tw = int(sum(widths))
        widths = [int(x * min(w, max(tw, w * 0.6)) / tw) for x in widths]
    else:
        mins = [x * size * 12700 for x in word]
        extra = max(0, w - sum(mins))
        gap = [max(0.0, f * size * 12700 - m) for f, m in zip(full, mins)]
        g = sum(gap) or 1
        widths = [int(m + extra * d / g) for m, d in zip(mins, gap)]
    tw = sum(widths)
    row_hs = _table_row_heights(allrows, ncols, widths, size)
    if tw < w and sum(row_hs) > nrows * int(Pt(size * 1.9)):
        # wrapped cells: use the whole box width before shrinking the font
        widths = [int(x * w / tw) for x in widths]
        tw = sum(widths)
        row_hs = _table_row_heights(allrows, ncols, widths, size)
    while size > 10 and sum(row_hs) > h:
        # wrapped cells make rows taller than one line: shrink until the table fits its box (never below 10 pt)
        size -= 1
        widths, tw = _table_widths(word, full, size, w)
        row_hs = _table_row_heights(allrows, ncols, widths, size)
        if tw < w and sum(row_hs) > nrows * int(Pt(size * 1.9)):
            widths = [int(x * w / tw) for x in widths]
            tw = sum(widths)
            row_hs = _table_row_heights(allrows, ncols, widths, size)
    gf = slide.shapes.add_table(nrows, ncols, Emu(l + max(0, (w - tw) // 2)), Emu(t), Emu(tw),
                                Emu(sum(row_hs)))
    tbl = gf.table
    for c in range(ncols):
        tbl.columns[c].width = Emu(widths[c])
    for r, row in enumerate(allrows):
        tbl.rows[r].height = Emu(row_hs[r])
        for c in range(ncols):
            ce = tbl.cell(r, c)
            ce.text = cell(row, c)
            for p in ce.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(size)
                    if r == 0 and header:
                        run.font.bold = True
            ce.margin_top = ce.margin_bottom = Emu(int(Pt(size * 0.2)))
    return gf, size


def _table_widths(word, full, size, w):
    tot_full = sum(full) * size * 12700
    if tot_full <= w:
        widths = [f * size * 12700 for f in full]
        tw = int(sum(widths))
        widths = [int(x * min(w, max(tw, w * 0.6)) / tw) for x in widths]
    else:
        mins = [x * size * 12700 for x in word]
        extra = max(0, w - sum(mins))
        gap = [max(0.0, f * size * 12700 - m) for f, m in zip(full, mins)]
        g = sum(gap) or 1
        widths = [int(m + extra * d / g) for m, d in zip(mins, gap)]
    return widths, sum(widths)


def _wrapped_lines(text, avail_em):
    """Greedy word wrap estimate (CJK characters break anywhere)."""
    lines, cur = 1, 0.0
    for tok in re.findall(r"[\u3000-\u9fff\uff00-\uffef]|[^\s\u3000-\u9fff\uff00-\uffef]+|\s+", text or ""):
        tw = text_width_em(tok)
        if tok.isspace():
            cur += tw
            continue
        if cur > 0 and cur + tw > avail_em:
            lines += 1
            cur = 0.0
        while tw > avail_em > 0:
            lines += 1
            tw -= avail_em
        cur += tw
    return lines


def _table_row_heights(allrows, ncols, widths, size):
    """Row height in EMU from the wrapped line count of the fullest cell (10% wider fallback fonts assumed)."""
    out = []
    for row in allrows:
        n = 1
        for c in range(ncols):
            txt = row[c] if c < len(row) else ""
            avail = max(1.0, (widths[c] / 12700.0 - 14.4) / (size * 1.1))
            n = max(n, _wrapped_lines(txt, avail))
        out.append(int(Pt(size * (1.22 * n + 0.68))))
    return out


def remove_shape(shape):
    el = shape._element
    el.getparent().remove(el)


# ---------------- deck-level ops ----------------

def drop_all_slides(prs):
    lst = prs.slides._sldIdLst
    for sid in list(lst):
        prs.part.drop_rel(sid.rId)
        lst.remove(sid)


def reorder(prs, order_ids):
    """order_ids: list of sldId elements in the wanted order; others are removed."""
    lst = prs.slides._sldIdLst
    keep = set(id(x) for x in order_ids)
    for sid in list(lst):
        lst.remove(sid)
        if id(sid) not in keep:
            prs.part.drop_rel(sid.rId)
    for sid in order_ids:
        lst.append(sid)


def find_title(slide):
    for p in slide.placeholders:
        if ph_kind(p) in ("TITLE", "CENTER_TITLE"):
            return p
    return None


def find_body(slide):
    cands = [p for p in slide.placeholders if ph_kind(p) in ("BODY", "OBJECT", "SUBTITLE") and p.has_text_frame]
    if cands:
        return max(cands, key=lambda p: (p.width or 0) * (p.height or 0))
    tb = [s for s in slide.shapes if s.has_text_frame and not s.is_placeholder and s.text_frame.text.strip()]
    return max(tb, key=lambda s: (s.width or 0) * (s.height or 0)) if tb else None


def set_notes(slide, notes):
    if notes is None:
        return
    tf = slide.notes_slide.notes_text_frame
    tf.text = str(notes)
