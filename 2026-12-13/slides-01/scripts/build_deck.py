#!/usr/bin/env python3
"""Step 3: build the editable PPTX from a slide plan, inside the given template's master and layouts.

Usage: build_deck.py /app/work/plan.json
Plan format: see ../templates/plan_schema.md. Writes the PPTX named in plan["output"] (default
/app/output/presentation.pptx) and /app/work/build_log.json (layout, font sizes, fit warnings per slide).

What it does that a hand-written python-pptx script usually does not:
  * removes the template's sample/instruction slides cleanly (or keeps them with keep_existing_slides)
  * picks layouts by name or by slide role, fills the layout's own placeholders (title, body, subtitle), and
    deletes unused empty placeholders, so the master, theme fonts and colours are inherited, not overridden
  * copies footer / slide-number placeholders from the layout (python-pptx drops them), keeping the template footer
  * shrinks text in 2 pt steps to fit each box down to a floor (min_font_pt); reports what still overflows
  * places paper figures with the right aspect ratio in the layout's second content area or a computed panel,
    with a label + page caption, and adds a small per-slide source line ("Source: Fig. N, p.P")
  * writes speaker notes into the real notes page
Uses python-pptx when importable; otherwise (or with SLIDE_FORCE_STDLIB=1) the stdlib OOXML writer ooxml_build.py
builds the same deck directly in the template package (zipfile + xml.etree). No pip at run time.
"""
import copy
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fitlib import char_w, text_w, est_height, fit_size, png_size, norm_bullets, choose_arrangement  # noqa: E402,F401

HAVE_PPTX = False
if not os.environ.get("SLIDE_FORCE_STDLIB"):
    try:
        from pptx import Presentation
        from pptx.enum.shapes import PP_PLACEHOLDER
        from pptx.util import Emu, Pt
        from pptx.dml.color import RGBColor
        HAVE_PPTX = True
    except Exception:  # noqa: BLE001  (python-pptx may be missing; no pip at run time)
        HAVE_PPTX = False

EMU_PT = 12700
QN_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
QN_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
if HAVE_PPTX:
    BODY_TYPES = (PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT)
    TITLE_TYPES = (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.VERTICAL_TITLE)


# ---------------------------------------------------------------- text measurement
def open_template(path):
    if not path:
        prs = Presentation()
        prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
        return prs, "no template given: python-pptx default master, 16:9"
    src = path
    with zipfile.ZipFile(path) as z:
        ct = z.read("[Content_Types].xml").decode()
    if "template.main+xml" in ct:  # .potx: re-label the main part so python-pptx opens it
        tmp = tempfile.NamedTemporaryFile(suffix=".pptx", delete=False).name
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for it in zin.infolist():
                d = zin.read(it.filename)
                if it.filename == "[Content_Types].xml":
                    d = d.replace(b"presentationml.template.main+xml", b"presentationml.presentation.main+xml")
                zout.writestr(it, d)
        src = tmp
    return Presentation(src), "template %s" % path


def drop_all_slides(prs):
    lst = prs.slides._sldIdLst
    for sid in list(lst):
        prs.part.drop_rel(sid.rId)
        lst.remove(sid)


def ph_types(layout):
    return [p.placeholder_format.type for p in layout.placeholders]


def find_layout(prs, spec, role, want_two):
    lays = list(prs.slide_layouts)
    name = spec.get("layout")
    if isinstance(name, int) and 0 <= name < len(lays):
        return lays[name]
    if isinstance(name, str) and name.strip():
        n = name.strip().lower()
        for l in lays:
            if l.name.lower() == n:
                return l
        for l in lays:
            if n in l.name.lower():
                return l

    def has(l, t):
        return t in ph_types(l)

    def bodies(l):
        return [p for p in l.placeholders if p.placeholder_format.type in BODY_TYPES]

    by = {l.name.lower(): l for l in lays}
    if role in ("title", "cover"):
        for l in lays:
            if has(l, PP_PLACEHOLDER.CENTER_TITLE):
                return l
        if "title slide" in by:
            return by["title slide"]
    if role in ("section", "divider"):
        for k in ("section header", "section"):
            if k in by:
                return by[k]
    if want_two:
        for k in ("two content", "comparison"):
            if k in by:
                return by[k]
        two = [l for l in lays if len(bodies(l)) >= 2 and any(t in TITLE_TYPES for t in ph_types(l))]
        if two:
            return two[0]
    if role == "figure_only":
        for k in ("title only",):
            if k in by:
                return by[k]
    for k in ("title and content", "title, content", "content"):
        if k in by:
            return by[k]
    cands = [l for l in lays if bodies(l) and any(t in TITLE_TYPES for t in ph_types(l))]
    if cands:
        return max(cands, key=lambda l: max(p.width * p.height for p in bodies(l)))
    return lays[min(1, len(lays) - 1)]


def master_footer_text(prs):
    for p in prs.slide_master.placeholders:
        if p.placeholder_format.type == PP_PLACEHOLDER.FOOTER and p.has_text_frame and p.text_frame.text.strip():
            return p.text_frame.text.strip()
    return ""


def copy_footer_placeholders(slide, layout, footer_text, want_date=False):
    added = []
    tree = slide.shapes._spTree
    for p in layout.placeholders:
        t = p.placeholder_format.type
        if t in (PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER) or (want_date and t == PP_PLACEHOLDER.DATE):
            el = copy.deepcopy(p._element)
            tree.append(el)
            added.append(str(t))
            if t == PP_PLACEHOLDER.FOOTER:
                txb = el.find(".//" + QN_P + "txBody")
                if txb is not None and footer_text:
                    ts = [x for x in txb.iter(QN_A + "t")]
                    if ts:
                        ts[0].text = footer_text
                        for x in ts[1:]:
                            x.text = ""
                    else:
                        paras = txb.findall(QN_A + "p")
                        para = paras[0] if paras else txb.makeelement(QN_A + "p", {})
                        if not paras:
                            txb.append(para)
                        r = para.makeelement(QN_A + "r", {})
                        t_el = r.makeelement(QN_A + "t", {})
                        t_el.text = footer_text
                        r.append(t_el)
                        end = para.find(QN_A + "endParaRPr")
                        if end is not None:
                            end.addprevious(r)
                        else:
                            para.append(r)
    return added


def layout_footer_top(layout, slide_h):
    tops = [p.top for p in layout.placeholders if p.placeholder_format.type in
            (PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER, PP_PLACEHOLDER.DATE) and p.top is not None]
    return min(tops) if tops else int(slide_h * 0.93)


def set_paragraphs(tf, paras, size, sub_delta=4, bold_first=False):
    tf.word_wrap = True
    body = tf._txBody
    bp = body.find(QN_A + "bodyPr")
    if bp is not None:  # explicit sizes: switch off renderer-side autofit so PDF == PPTX
        for ch in list(bp):
            if ch.tag in (QN_A + "normAutofit", QN_A + "spAutoFit", QN_A + "noAutofit"):
                bp.remove(ch)
        bp.append(bp.makeelement(QN_A + "noAutofit", {}))
    for i, (text, lvl) in enumerate(paras):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = ""
        p.level = lvl
        r = p.add_run()
        r.text = text
        r.font.size = Pt(max(size - sub_delta * lvl, 10))
        if bold_first and i == 0:
            r.font.bold = True


def add_textbox(slide, x, y, w, h, text, size, italic=False, color="595959", align=None, bold=False, name=None):
    tb = slide.shapes.add_textbox(x, y, w, h)
    if name:
        tb.name = name
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Emu(45720)
    tf.margin_top = tf.margin_bottom = Emu(9144)
    p = tf.paragraphs[0]
    r = p.add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.italic = italic
    r.font.bold = bold
    if color:
        r.font.color.rgb = RGBColor.from_string(color)
    if align is not None:
        p.alignment = align
    return tb


def set_box(sh, x, y, w, h):
    """Placeholders often inherit geometry; set all four values so no field silently becomes 0."""
    sh.left, sh.top, sh.width, sh.height = int(x), int(y), int(w), int(h)


def remove_shape(shape):
    el = shape._element
    el.getparent().remove(el)


def place_picture(slide, path, box, caption, cap_size, log):
    x, y, w, h = box
    if caption:
        lines = max(1, math.ceil(text_w(caption, cap_size) / max(w / EMU_PT - 14, 40)))
        if lines > 3:
            log.append("figure caption is long (%d lines at %d pt): shorten it" % (lines, cap_size))
        cap_h = int(Pt(min(est_height([(caption, 0)], cap_size, w / EMU_PT, bullet=False),
                           est_height([("x" * 10, 0)], cap_size, 1e4, bullet=False) * 3)))
    else:
        cap_h = 0
    dims = png_size(path)
    if not dims:
        log.append("image size unreadable: %s" % path)
        dims = (4, 3)
    iw, ih = dims
    aw, ah = w, max(h - cap_h, int(h * 0.5))
    sc = min(aw / iw, ah / ih)
    pw, ph = int(iw * sc), int(ih * sc)
    px, py = x + (w - pw) // 2, y + (ah - ph) // 2
    pic = slide.shapes.add_picture(path, px, py, pw, ph)
    if caption:
        add_textbox(slide, x, py + ph + int(Pt(2)), w, cap_h, caption, cap_size, italic=True, name="Caption")
    return pic, (pw / EMU_PT, ph / EMU_PT)


def add_table(slide, tbl, box, log, floor):
    rows = [list(map(str, tbl.get("header", [])))] if tbl.get("header") else []
    rows += [list(map(str, r)) for r in tbl.get("rows", [])]
    if not rows:
        return None
    nc = max(len(r) for r in rows)
    rows = [r + [""] * (nc - len(r)) for r in rows]
    if len(rows) > 9 or nc > 7:
        log.append("table %dx%d is large; consider splitting or showing the original table crop" % (len(rows), nc))
    x, y, w, h = box
    size = 18 if len(rows) <= 5 else (16 if len(rows) <= 7 else 14)
    size = max(floor, min(size, int(h / EMU_PT / (len(rows) * 1.9))))
    if size * 1.9 * len(rows) > h / EMU_PT:
        log.append("table is too tall at the font floor; use fewer rows or a wider layout")
    rh = int(Pt(size * 1.9))
    gf = slide.shapes.add_table(len(rows), nc, x, y, w, rh * len(rows))
    t = gf.table
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            c = t.cell(i, j)
            c.text = v
            for p in c.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(size)
                    if i == 0 and tbl.get("header"):
                        run.font.bold = True
    return size


# ---------------------------------------------------------------- main build
def build(plan):
    prs, tnote = open_template(plan.get("template"))
    SW, SH = prs.slide_width, prs.slide_height
    if not plan.get("keep_existing_slides"):
        drop_all_slides(prs)
    floor = int(plan.get("min_font_pt", 16))
    title_floor = max(floor + 4, 22)
    # source lines, captions and table captions are text on the slide too: never below the case's floor
    aux_pt = int(plan.get("aux_pt") or floor)
    footer_text = plan.get("footer")
    if isinstance(footer_text, str) and re.search(r"\b(keep|retain|preserve|inherit|unchanged|do not|don't)\b|"
                                                  r"template|保留|沿用|不变|不要|模板", footer_text, re.I):
        footer_text = None  # a rule about the footer, not footer text
    footer_text = footer_text or master_footer_text(prs)
    logs = {"template": tnote, "slide_size_in": [round(SW / 914400, 2), round(SH / 914400, 2)], "slides": [],
            "footer_text": footer_text, "min_font_pt": floor}
    for n, spec in enumerate(plan.get("slides", []), 1):
        arr_note = None
        role = (spec.get("role") or "content").lower()
        bullets = norm_bullets(spec.get("bullets"))
        fig = spec.get("figure") or None
        figs = spec.get("figures") or ([fig] if fig else [])
        figs = [f for f in figs if f and f.get("path")]
        tbl = spec.get("table")
        chart = spec.get("chart")
        if sum(map(bool, (figs, tbl, chart))) > 1:
            raise ValueError(f"Slide {n} has competing visual objects. Use a single chart, table or figure group.")
        visual = bool(figs or tbl or chart)
        want_two = visual and bool(bullets) and role not in ("title", "cover")
        layout = find_layout(prs, spec, role, want_two)
        slide = prs.slides.add_slide(layout)
        log = []
        # title
        tshape = slide.shapes.title
        title = (spec.get("title") or "").strip()
        tsize = None
        if tshape is not None:
            if title:
                tw, th = tshape.width / EMU_PT, tshape.height / EMU_PT
                start = 40 if role in ("title", "cover") else 32
                tsize, ok = fit_size([(title, 0)], tw, th, start, title_floor)
                set_paragraphs(tshape.text_frame, [(title, 0)], tsize)
                if not ok:
                    log.append("title may overflow at %d pt: shorten it" % tsize)
            else:
                remove_shape(tshape)
                tshape = None
        elif title:
            add_textbox(slide, Emu(int(SW * 0.05)), Emu(int(SH * 0.05)), Emu(int(SW * 0.9)), Emu(int(SH * 0.15)),
                        title, 32, color=None, bold=True)
            log.append("layout has no title placeholder: title added as text box")
        phs = [p for p in slide.placeholders if p.placeholder_format.type not in TITLE_TYPES]
        sub = [p for p in phs if p.placeholder_format.type == PP_PLACEHOLDER.SUBTITLE]
        bodies = sorted([p for p in phs if p.placeholder_format.type in BODY_TYPES], key=lambda p: (p.left, p.top))
        pics = [p for p in phs if p.placeholder_format.type == PP_PLACEHOLDER.PICTURE]
        used = set()
        # subtitle / title-slide body
        subtitle = spec.get("subtitle") or ""
        if role in ("title", "cover") and not subtitle and bullets:
            subtitle = "\n".join(t for t, _ in bullets)
            bullets = []
        if subtitle:
            tgt = sub[0] if sub else (bodies[0] if bodies else None)
            if tgt is not None:
                paras = [(s.strip(), 0) for s in subtitle.split("\n") if s.strip()]
                size, ok = fit_size(paras, tgt.width / EMU_PT, tgt.height / EMU_PT, 24, max(floor - 2, 12), 0)
                set_paragraphs(tgt.text_frame, paras, size, 0)
                used.add(id(tgt))
                if tgt in bodies:
                    bodies.remove(tgt)
                if not ok:
                    log.append("subtitle may overflow")
            else:
                add_textbox(slide, Emu(int(SW * 0.1)), Emu(int(SH * 0.55)), Emu(int(SW * 0.8)), Emu(int(SH * 0.25)),
                            subtitle, 20, color=None)
        # content area if layout lacks bodies
        top_y = (tshape.top + tshape.height + int(Pt(6))) if tshape is not None else int(SH * 0.18)
        foot_top = layout_footer_top(layout, SH)
        src_h = int(Pt(est_height([("Source", 0)], int(plan.get("source_pt", aux_pt)), 1e4, bullet=False) + 1))
        bottom_y = foot_top - src_h - int(Pt(4))
        left_x = tshape.left if tshape is not None else int(SW * 0.05)
        right_x = (tshape.left + tshape.width) if tshape is not None else int(SW * 0.95)
        area = (left_x, top_y, right_x - left_x, max(bottom_y - top_y, int(SH * 0.3)))
        text_box_shape = bodies[0] if bodies else None
        vis_box = None
        arrangement = spec.get("arrangement") or "auto"
        if arrangement == "auto":
            asp = None
            if figs and os.path.exists(figs[0]["path"]):
                d = png_size(figs[0]["path"])
                asp = (d[0] * (len(figs) if len(figs) > 1 else 1)) / float(d[1]) if d else None
            if figs and bullets:
                # pick the arrangement that gives the figure the most area while the bullets still fit
                dims = [png_size(f["path"]) for f in figs[:3] if os.path.exists(f["path"])]
                if len(bodies) >= 2:
                    x0, x1 = min(b.left for b in bodies), max(b.left + b.width for b in bodies)
                    y0 = min(b.top for b in bodies)
                    y1 = min(max(b.top + b.height for b in bodies), bottom_y)
                    tw_, vw_ = bodies[0].width, bodies[1].width
                elif text_box_shape is not None:
                    x0, x1 = text_box_shape.left, text_box_shape.left + text_box_shape.width
                    y0, y1 = text_box_shape.top, min(text_box_shape.top + text_box_shape.height, bottom_y)
                    tw_ = int((x1 - x0) * float(spec.get("text_fraction", 0.45)))
                    vw_ = (x1 - x0) - tw_ - int(Pt(10))
                else:
                    x0, x1, y0, y1 = area[0], area[0] + area[2], area[1], area[1] + area[3]
                    tw_ = int(area[2] * 0.45)
                    vw_ = area[2] - tw_ - int(Pt(10))
                arrangement, ainfo = choose_arrangement(bullets, dims, ((x1 - x0) / EMU_PT, (y1 - y0) / EMU_PT),
                                                        tw_ / EMU_PT, vw_ / EMU_PT, floor)
                arr_note = "%s (figure area side %s pt2, top %s pt2)" % (
                    arrangement, ainfo.get("side_area_pt2"), ainfo.get("top_area_pt2"))
            elif chart:
                arrangement = "figure-top" if len(bullets) <= 2 else "side"
            elif visual and len(bullets) <= 1:
                arrangement = "figure-top"
            elif tbl and not figs and len(tbl.get("header") or []) > 3:
                arrangement = "figure-top"
            else:
                arrangement = "side"
        if visual:
            if arrangement == "figure-top" and len(bodies) >= 2:
                # merge the layout's content areas into one full-width area
                x0 = min(b.left for b in bodies)
                y0 = min(b.top for b in bodies)
                x1 = max(b.left + b.width for b in bodies)
                y1 = max(b.top + b.height for b in bodies)
                for b in bodies[1:]:
                    remove_shape(b)
                bodies = bodies[:1]
                set_box(bodies[0], x0, y0, x1 - x0, y1 - y0)
                text_box_shape = bodies[0]
            if arrangement == "figure-top" or not bullets:
                if text_box_shape is not None and bullets:
                    # figure on top, take-away line(s) under it inside the first body placeholder
                    bx, by, bw, bh = text_box_shape.left, text_box_shape.top, text_box_shape.width, text_box_shape.height
                    bh = min(bh, bottom_y - by)
                    need = est_height(bullets, max(floor, 18), bw / EMU_PT)
                    tb_h = int(min(max(Pt(need), Pt(40)), bh * 0.45))
                    vis_box = (bx, by, bw, bh - tb_h)
                    set_box(text_box_shape, bx, by + bh - tb_h, bw, tb_h)
                elif text_box_shape is not None:
                    vis_box = (text_box_shape.left, text_box_shape.top, text_box_shape.width,
                               min(text_box_shape.height, bottom_y - text_box_shape.top))
                    remove_shape(text_box_shape)
                    bodies.remove(text_box_shape)
                    text_box_shape = None
                else:
                    vis_box = area
            else:
                if len(bodies) >= 2:
                    other = bodies[1]
                    vis_box = (other.left, other.top, other.width, other.height)
                    remove_shape(other)
                    bodies.remove(other)
                elif text_box_shape is not None:
                    bx, by, bw, bh = text_box_shape.left, text_box_shape.top, text_box_shape.width, text_box_shape.height
                    frac = float(spec.get("text_fraction", 0.45))
                    tw = int(bw * frac)
                    set_box(text_box_shape, bx, by, tw, bh)
                    vis_box = (bx + tw + int(Pt(10)), by, bw - tw - int(Pt(10)), bh)
                else:
                    tw = int(area[2] * 0.45)
                    vis_box = (area[0] + tw + int(Pt(10)), area[1], area[2] - tw - int(Pt(10)), area[3])
            # keep visuals above the source line / footer
            vx, vy, vw, vh = vis_box
            vis_box = (vx, vy, vw, max(min(vh, bottom_y - vy), int(SH * 0.2)))
        # bullets
        bsize = None
        if bullets:
            if text_box_shape is None:
                w = (vis_box[0] - area[0] - int(Pt(10))) if (visual and vis_box and vis_box[0] > area[0]) else area[2]
                h = area[3] if not (visual and arrangement == "figure-top") else int(area[3] * 0.25)
                y = area[1] if not (visual and arrangement == "figure-top") else area[1] + area[3] - h
                text_box_shape = slide.shapes.add_textbox(area[0], y, w, h)
                log.append("no body placeholder: bullets in a text box")
            w_pt = text_box_shape.width / EMU_PT
            h_pt = min(text_box_shape.height, bottom_y - text_box_shape.top) / EMU_PT
            bsize, ok = fit_size(bullets, w_pt, h_pt, int(spec.get("font_pt", 24 if visual else 28)), floor)
            set_paragraphs(text_box_shape.text_frame, bullets, bsize)
            used.add(id(text_box_shape))
            if not ok:
                log.append("OVERFLOW: bullets do not fit at the %d pt floor; cut words or split the slide" % floor)
            if len(bullets) > int(plan.get("max_bullets", 6)):
                log.append("%d bullets > max %s" % (len(bullets), plan.get("max_bullets", 6)))
        # visuals
        pic_info = []
        if visual and vis_box:
            if figs:
                n_f = len(figs)
                vx, vy, vw, vh = vis_box
                gap = int(Pt(8))
                for k, f in enumerate(figs[:3]):
                    if not os.path.exists(f["path"]):
                        log.append("MISSING IMAGE %s: figure not placed" % f["path"])
                        continue
                    if n_f > 1 and vw > vh * 1.3:
                        cw = (vw - gap * (n_f - 1)) // n_f
                        box = (vx + k * (cw + gap), vy, cw, vh)
                    elif n_f > 1:
                        chh = (vh - gap * (n_f - 1)) // n_f
                        box = (vx, vy + k * (chh + gap), vw, chh)
                    else:
                        box = vis_box
                    cap = f.get("caption") or f.get("label") or ""
                    if f.get("label") and cap and not cap.startswith(f["label"]):
                        cap = "%s: %s" % (f["label"], cap)
                    if f.get("page"):
                        cap += " (paper p.%s)" % f["page"]
                    cs_ = int(plan.get("caption_pt", aux_pt))
                    if f.get("label") and text_w(cap, cs_) > 2 * max(box[2] / EMU_PT - 14, 40):
                        # a caption longer than two lines at the floor steals the figure's area: keep label + page
                        log.append("caption of %s shortened to label + page (full caption in the evidence map)" % f["label"])
                        cap = f["label"] + (" (paper p.%s)" % f["page"] if f.get("page") else "")
                    if f.get("schematic"):
                        cap = "[Schematic] " + cap
                    _, sz = place_picture(slide, f["path"], box, cap, int(plan.get("caption_pt", aux_pt)), log)
                    pic_info.append({"path": f["path"], "size_pt": [round(sz[0]), round(sz[1])]})
                    if sz[0] < 150 or sz[1] < 90:
                        log.append("figure %s rendered small (%dx%d pt)" % (f.get("label", ""), sz[0], sz[1]))
            elif chart:
                from paper_chart import add_chart
                destination = plan.get("output") or "/app/output/presentation.pptx"
                chart_info = add_chart(slide, chart, vis_box, floor, n, destination)
                pic_info.append({"chart":chart_info})
            elif tbl:
                tsz = add_table(slide, tbl, vis_box, log, floor)
                if tbl.get("caption"):
                    add_textbox(slide, vis_box[0], vis_box[1] + vis_box[3] - int(Pt(est_height([("T", 0)], aux_pt, 1e4, bullet=False) + 1)), vis_box[2],
                                int(Pt(est_height([("T", 0)], aux_pt, 1e4, bullet=False) + 1)), tbl["caption"], aux_pt, italic=True, name="Caption")
                pic_info.append({"table_font_pt": tsz})
        # remove unused empty placeholders (picture placeholders, spare bodies)
        for p in list(slide.placeholders):
            t = p.placeholder_format.type
            if t in TITLE_TYPES or id(p) in used:
                continue
            if p.has_text_frame and p.text_frame.text.strip():
                continue
            remove_shape(p)
        # source line
        srcs = spec.get("sources") or []
        if isinstance(srcs, str):
            srcs = [srcs]
        if srcs and not spec.get("hide_source_line") and role not in ("title", "cover"):
            zh_deck = str(plan.get("language") or "").lower().startswith(("zh", "chinese", "中"))
            txt = ("来源：" if zh_deck else "Source: ") + "; ".join(srcs)
            if plan.get("source_prefix"):
                txt = plan["source_prefix"] + "; ".join(srcs)
            spt = int(plan.get("source_pt", aux_pt))
            avail = (right_x - left_x) / EMU_PT - 14
            if text_w(txt, spt) > avail:
                log.append("source line cut to one line at %d pt: cite fewer locations (full list in the evidence map)" % spt)
                while ";" in txt and text_w(txt, spt) > avail:
                    txt = txt.rsplit(";", 1)[0]
            add_textbox(slide, left_x, foot_top - src_h - int(Pt(2)), right_x - left_x, src_h, txt,
                        spt, name="Source line")
        added = copy_footer_placeholders(slide, layout, footer_text, bool(plan.get("show_date")))
        notes = spec.get("notes") or ""
        if notes:
            slide.notes_slide.notes_text_frame.text = notes
        logs["slides"].append({"n": n, "layout": layout.name, "role": role, "title_pt": tsize, "body_pt": bsize,
                               "visuals": pic_info, "footer_placeholders": added, "warnings": log, "arrangement": arr_note})
    out = plan.get("output") or "/app/output/presentation.pptx"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cp = prs.core_properties
    cp.title = (plan.get("deck_title") or (plan.get("slides") or [{}])[0].get("title") or "")[:200]
    cp.subject = "Academic presentation generated from a paper; per-slide evidence map in the run record"
    prs.save(out)
    logs["output"] = out
    return logs


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    plan = json.load(open(sys.argv[1], encoding="utf-8"))
    if not HAVE_PPTX and any(slide.get("chart") for slide in plan["slides"]):
        raise RuntimeError("Native charts require python-pptx. Use an attributed table only when permitted.")
    if HAVE_PPTX:
        logs = build(plan)
        logs["engine"] = "python-pptx"
    else:
        import ooxml_build
        logs = ooxml_build.build(plan)
        logs["engine"] = "stdlib OOXML writer (python-pptx not available)"
    work = os.environ.get("SLIDE_WORK", "/app/work")
    os.makedirs(work, exist_ok=True)
    json.dump(logs, open(os.path.join(work, "build_log.json"), "w"), indent=1, ensure_ascii=False)
    hp = os.path.join(work, "build_history.json")
    try:
        hist = json.load(open(hp))
    except Exception:  # noqa: BLE001
        hist = []
    import time
    hist.append({"time": time.strftime("%H:%M:%S"), "slides": len(logs["slides"]),
                 "warnings": sum(len(s["warnings"]) for s in logs["slides"]), "note": plan.get("revision_note", "")})
    json.dump(hist, open(hp, "w"), indent=1)
    nw = 0
    for s in logs["slides"]:
        flag = "; ".join(s["warnings"])
        nw += len(s["warnings"])
        print("slide %2d [%s] title %s pt, body %s pt, visuals %d%s" % (s["n"], s["layout"], s["title_pt"], s["body_pt"],
                                                                   len(s["visuals"]), (" | WARN " + flag) if flag else ""))
    print("saved %s (%d slides, %d warnings); footer '%s'; engine: %s; next: check_deck.py" % (
        logs["output"], len(logs["slides"]), nw, logs["footer_text"], logs["engine"]))


if __name__ == "__main__":
    main()
