#!/usr/bin/env python3
"""Stdlib-only PPTX builder (fallback when python-pptx is not installed). Called by build_deck.py.

Edits the template package directly with zipfile + xml.etree: drops the template's sample slides, adds one slide
part per plan slide on the chosen layout, fills title/body/subtitle placeholders (geometry inherited from the
layout unless a figure needs room), copies footer and slide-number placeholders, embeds figure PNG/JPEG files,
writes editable tables, a source line, and real notes pages (creates a notes master when the template has none).
Same plan format and same build_log structure as the python-pptx path.
"""
import copy
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from xml.sax.saxutils import escape

from fitlib import choose_arrangement, est_height, fit_size, norm_bullets, png_size, text_w

NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
for _k, _v in NS.items():
    ET.register_namespace(_k, _v)
RELNS = "http://schemas.openxmlformats.org/package/2006/relationships"
CTNS = "http://schemas.openxmlformats.org/package/2006/content-types"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT = "application/vnd.openxmlformats-officedocument.presentationml."
EMU_PT = 12700
XMLNS = ('xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"' % (NS["a"], NS["r"], NS["p"]))
TITLE_T = ("title", "ctrTitle")


def q(tag):
    p, t = tag.split(":")
    return "{%s}%s" % (NS[p], t)


def rels_parse(data):
    root = ET.fromstring(data)
    return [(r.get("Id"), r.get("Type"), r.get("Target")) for r in root]


def rels_xml(rels):
    body = "".join('<Relationship Id="%s" Type="%s" Target="%s"/>' % (i, t, escape(g)) for i, t, g in rels)
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="%s">%s</Relationships>'
            % (RELNS, body)).encode()


def box_of(sp):
    off = sp.find("./p:spPr/a:xfrm/a:off", NS)
    ext = sp.find("./p:spPr/a:xfrm/a:ext", NS)
    if off is None or ext is None:
        return None
    return [int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))]


def ph_of(sp):
    ph = sp.find("./p:nvSpPr/p:nvPr/p:ph", NS)
    if ph is None:
        return None
    return {"type": ph.get("type") or "body", "idx": ph.get("idx"), "box": box_of(sp), "el": sp}


class Pkg:
    def __init__(self, path):
        self.files = {}
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                self.files[n] = z.read(n)
        ct = self.files["[Content_Types].xml"].replace(b"presentationml.template.main+xml",
                                                        b"presentationml.presentation.main+xml")
        self.files["[Content_Types].xml"] = ct
        self.pres = ET.fromstring(self.files["ppt/presentation.xml"])
        self.prels = rels_parse(self.files["ppt/_rels/presentation.xml.rels"])
        lst0 = self.pres.find("p:sldIdLst", NS)
        self.slide_ids = [(int(e.get("id")), e.get("{%s}id" % NS["r"])) for e in (lst0 if lst0 is not None else [])]
        self.notes_master_rid = None
        sz = self.pres.find("p:sldSz", NS)
        self.SW, self.SH = int(sz.get("cx")), int(sz.get("cy"))
        # master placeholder boxes (inheritance source)
        mpart = next(n for n in sorted(self.files) if re.match(r"ppt/slideMasters/slideMaster\d+\.xml$", n))
        mroot = ET.fromstring(self.files[mpart])
        self.mbox, self.master_footer = {}, ""
        for sp in mroot.iter(q("p:sp")):
            ph = ph_of(sp)
            if ph:
                self.mbox[ph["type"]] = ph["box"]
                if ph["type"] == "ftr":
                    self.master_footer = "".join(t.text or "" for t in sp.iter(q("a:t"))).strip()
        self.layouts = []
        for n in sorted((x for x in self.files if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", x)),
                        key=lambda x: int(re.findall(r"\d+", x)[-1])):
            root = ET.fromstring(self.files[n])
            cs = root.find("p:cSld", NS)
            phs = []
            for sp in root.iter(q("p:sp")):
                ph = ph_of(sp)
                if not ph:
                    continue
                if ph["box"] is None:
                    kind = {"ctrTitle": "title", "subTitle": "body", "obj": "body"}.get(ph["type"], ph["type"])
                    ph["box"] = self.mbox.get(kind) or self.mbox.get("body")
                phs.append(ph)
            self.layouts.append({"part": n, "name": cs.get("name") if cs is not None else "", "phs": phs})

    def drop_slides(self):
        drop = {i for i, t, g in self.prels if t.endswith("/slide")}
        self.slide_ids = []
        self.prels = [r for r in self.prels if r[0] not in drop]
        for n in list(self.files):
            if re.match(r"ppt/(slides|notesSlides)/(_rels/)?(slide|notesSlide)\d+\.xml(\.rels)?$", n):
                del self.files[n]
        self.ct_remove(r"/ppt/(slides|notesSlides)/")

    def ct_remove(self, pat):
        """String edits only: re-serialising with ElementTree would emit ns0: prefixes that LibreOffice rejects."""
        t = self.files["[Content_Types].xml"].decode("utf-8")
        t = re.sub(r'<Override\b[^>]*PartName="([^"]*)"[^>]*/>',
                   lambda m: "" if re.search(pat, m.group(1)) else m.group(0), t)
        self.files["[Content_Types].xml"] = t.encode("utf-8")

    def ct_add(self, part=None, ctype=None, ext=None):
        t = self.files["[Content_Types].xml"].decode("utf-8")
        if ext:
            if re.search(r'<Default\b[^>]*Extension="%s"' % re.escape(ext), t, re.I):
                return
            t = re.sub(r"(<Types\b[^>]*>)", r'\1<Default Extension="%s" ContentType="%s"/>' % (ext, ctype), t, count=1)
        else:
            t = t.replace("</Types>", '<Override PartName="%s" ContentType="%s"/></Types>' % (part, ctype))
        self.files["[Content_Types].xml"] = t.encode("utf-8")

    def write_presentation(self):
        """Rewrite only sldIdLst / notesMasterIdLst in presentation.xml as text, keeping every other byte
        (extension namespaces, mc:Ignorable prefixes) exactly as the template had them."""
        t = self.files["ppt/presentation.xml"].decode("utf-8")
        pf = re.match(r"(?s).*?<(\w+):presentation\b", t).group(1)
        rp = re.search(r'xmlns:(\w+)="%s"' % re.escape(NS["r"]), t).group(1)
        ids = "".join('<%s:sldId id="%d" %s:id="%s"/>' % (pf, i, rp, r) for i, r in self.slide_ids)
        new = "<%s:sldIdLst>%s</%s:sldIdLst>" % (pf, ids, pf)
        t, n = re.subn(r"(?s)<%s:sldIdLst\s*/>|<%s:sldIdLst>.*?</%s:sldIdLst>" % (pf, pf, pf), new, t)
        if n == 0:
            t = re.sub(r"(<%s:sldSz\b)" % pf, new + r"\1", t, count=1)
        if self.notes_master_rid and "notesMasterIdLst" not in t:
            nm = '<%s:notesMasterIdLst><%s:notesMasterId %s:id="%s"/></%s:notesMasterIdLst>' % (
                pf, pf, rp, self.notes_master_rid, pf)
            t = re.sub(r"(</%s:sldMasterIdLst>)" % pf, r"\1" + nm, t, count=1)
        self.files["ppt/presentation.xml"] = t.encode("utf-8")

    def new_rid(self):
        n = 1
        ids = {i for i, _, _ in self.prels}
        while "rId%d" % n in ids:
            n += 1
        return "rId%d" % n


def run_xml(text, size, italic=False, color=None, bold=False):
    attrs = 'lang="en-US" sz="%d" dirty="0"' % int(size * 100)
    if italic:
        attrs += ' i="1"'
    if bold:
        attrs += ' b="1"'
    fill = '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % color if color else ""
    return '<a:r><a:rPr %s>%s</a:rPr><a:t>%s</a:t></a:r>' % (attrs, fill, escape(text))


def paras_xml(paras, size, sub_delta=4, italic=False, color=None):
    out = []
    for t, lvl in paras:
        sz = max(size - sub_delta * lvl, 10)
        ppr = '<a:pPr lvl="%d"/>' % lvl if lvl else ""
        out.append("<a:p>%s%s</a:p>" % (ppr, run_xml(t, sz, italic, color)))
    return "".join(out) or "<a:p/>"


def xfrm(box):
    if not box:
        return "<p:spPr/>"
    x, y, w, h = [int(v) for v in box]
    return '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm></p:spPr>' % (x, y, w, h)


def ph_sp(sid, name, ph, paras, size, box=None, sub_delta=4):
    """A slide placeholder bound to the layout placeholder `ph` (same type/idx attributes as the layout)."""
    attrs = ""
    el = ph.get("el")
    src = el.find("./p:nvSpPr/p:nvPr/p:ph", NS) if el is not None else None
    if src is not None:
        for k in ("type", "idx"):
            if src.get(k):
                attrs += ' %s="%s"' % (k, src.get(k))
    else:
        attrs = ' idx="%s"' % (ph.get("idx") or "1")
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            '<p:nvPr><p:ph%s/></p:nvPr></p:nvSpPr>%s<p:txBody><a:bodyPr><a:noAutofit/></a:bodyPr><a:lstStyle/>%s'
            '</p:txBody></p:sp>' % (sid, escape(name), attrs, xfrm(box), paras_xml(paras, size, sub_delta)))


def textbox(sid, name, box, text, size, italic=False, color="595959"):
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect">'
            '<a:avLst/></a:prstGeom><a:noFill/></p:spPr><p:txBody><a:bodyPr wrap="square" lIns="45720" tIns="9144" '
            'rIns="45720" bIns="9144"><a:noAutofit/></a:bodyPr><a:lstStyle/><a:p>%s</a:p></p:txBody></p:sp>'
            % (sid, escape(name), box[0], box[1], box[2], box[3], run_xml(text, size, italic, color)))


def pic_xml(sid, rid, box, name):
    x, y, w, h = [int(v) for v in box]
    return ('<p:pic><p:nvPicPr><p:cNvPr id="%d" name="%s"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>'
            '<p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
            '</a:prstGeom></p:spPr></p:pic>' % (sid, escape(name), rid, x, y, w, h))


def table_xml(sid, box, rows, header, size):
    x, y, w, _ = [int(v) for v in box]
    nc = max(len(r) for r in rows)
    cw = w // nc
    rh = int(size * 1.9 * EMU_PT)
    grid = "".join('<a:gridCol w="%d"/>' % cw for _ in range(nc))
    trs = []
    for i, r in enumerate(rows):
        cells = "".join('<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p>%s</a:p></a:txBody><a:tcPr/></a:tc>'
                        % run_xml(v, size, bold=(i == 0 and header)) for v in r + [""] * (nc - len(r)))
        trs.append('<a:tr h="%d">%s</a:tr>' % (rh, cells))
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="%d" name="Table %d"/><p:cNvGraphicFramePr>'
            '<a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
            '<p:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></p:xfrm><a:graphic><a:graphicData '
            'uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1" bandRow="1"/>'
            '<a:tblGrid>%s</a:tblGrid>%s</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'
            % (sid, sid, x, y, cw * nc, rh * len(rows), grid, "".join(trs)))


def choose_layout(pkg, spec, role, visual, bullets):
    lays = pkg.layouts
    name = spec.get("layout")
    if isinstance(name, int) and 0 <= name < len(lays):
        return lays[name]
    if isinstance(name, str) and name.strip():
        n = name.strip().lower()
        for l in lays:
            if l["name"].lower() == n:
                return l
        for l in lays:
            if n in l["name"].lower():
                return l
    by = {l["name"].lower(): l for l in lays}

    def types(l):
        return [p["type"] for p in l["phs"]]
    if role in ("title", "cover"):
        for l in lays:
            if "ctrTitle" in types(l):
                return l
    if role in ("section", "divider") and "section header" in by:
        return by["section header"]
    if visual and not bullets and "title only" in by:
        return by["title only"]
    if "title and content" in by:
        return by["title and content"]
    cands = [l for l in lays if "title" in types(l) and any(t in ("body", "obj") for t in types(l))]
    if cands:
        return max(cands, key=lambda l: max(p["box"][2] * p["box"][3] for p in l["phs"] if p["type"] in ("body", "obj")
                                            and p["box"]))
    return lays[min(1, len(lays) - 1)]


NOTES_MASTER = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:notesMaster %s><p:cSld><p:spTree>'
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1" '
                'noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="381000" y="685800"/><a:ext cx="6096000" cy="3429000"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr></p:sp>'
                '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/>'
                '</p:cNvSpPr><p:nvPr><p:ph type="body" sz="quarter" idx="3"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm>'
                '<a:off x="685800" y="4400550"/><a:ext cx="5486400" cy="3600450"/></a:xfrm><a:prstGeom prst="rect">'
                '<a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/>'
                '</a:p></p:txBody></p:sp></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" '
                'accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
                'accent6="accent6" hlink="hlink" folHlink="folHlink"/><p:notesStyle><a:lvl1pPr marL="0" algn="l">'
                '<a:defRPr sz="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/>'
                '<a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl1pPr></p:notesStyle>'
                '</p:notesMaster>' % XMLNS)


def ensure_notes_master(pkg):
    for i, t, g in pkg.prels:
        if t.endswith("/notesMaster"):
            return "ppt/" + g.replace("../", "") if not g.startswith("/") else g.lstrip("/")
    themes = [n for n in pkg.files if re.match(r"ppt/theme/theme\d+\.xml$", n)]
    k = max(int(re.findall(r"\d+", n)[-1]) for n in themes) + 1
    tname = "ppt/theme/theme%d.xml" % k
    pkg.files[tname] = pkg.files[sorted(themes)[0]]
    pkg.ct_add("/" + tname, "application/vnd.openxmlformats-officedocument.theme+xml")
    nm = "ppt/notesMasters/notesMaster1.xml"
    pkg.files[nm] = NOTES_MASTER.encode()
    pkg.files["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = rels_xml([("rId1", R + "theme", "../theme/theme%d.xml" % k)])
    pkg.ct_add("/" + nm, CT + "notesMaster+xml")
    rid = pkg.new_rid()
    pkg.prels.append((rid, R + "notesMaster", "notesMasters/notesMaster1.xml"))
    pkg.notes_master_rid = rid
    return nm


def notes_xml(text):
    paras = "".join("<a:p>%s</a:p>" % run_xml(t, 12) for t in text.split("\n") if t.strip()) or "<a:p/>"
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:notes %s><p:cSld><p:spTree><p:nvGrpSpPr>'
            '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/><p:sp><p:nvSpPr>'
            '<p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" '
            'noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
            '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/>'
            '</p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/>'
            '<a:lstStyle/>%s</p:txBody></p:sp></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
            '</p:notes>' % (XMLNS, paras)).encode()


def build(plan):
    tpath = plan.get("template")
    if not tpath:
        raise SystemExit("stdlib writer needs a template .pptx (python-pptx is missing, so no default master is "
                         "available); report status failed/partial with this reason")
    pkg = Pkg(tpath)
    if not plan.get("keep_existing_slides"):
        pkg.drop_slides()
    floor = int(plan.get("min_font_pt", 16))
    title_floor = max(floor + 4, 22)
    footer_text = plan.get("footer") or pkg.master_footer
    SW, SH = pkg.SW, pkg.SH
    logs = {"template": "template %s" % tpath, "slide_size_in": [round(SW / 914400, 2), round(SH / 914400, 2)],
            "slides": [], "footer_text": footer_text, "min_font_pt": floor}
    used_ids = [i for i, _ in pkg.slide_ids]
    next_id = max(used_ids + [255]) + 1
    existing = [int(re.findall(r"\d+", n)[-1]) for n in pkg.files if re.match(r"ppt/slides/slide\d+\.xml$", n)]
    snum = max(existing + [0])
    media_n = len([n for n in pkg.files if n.startswith("ppt/media/")])
    nm_part = None
    for n_s, spec in enumerate(plan.get("slides", []), 1):
        arr_note = None
        role = (spec.get("role") or "content").lower()
        bullets = norm_bullets(spec.get("bullets"))
        figs = spec.get("figures") or ([spec["figure"]] if spec.get("figure") else [])
        figs = [f for f in figs if f and f.get("path")]
        tbl = spec.get("table")
        visual = bool(figs or tbl)
        lay = choose_layout(pkg, spec, role, visual, bullets)
        log, shapes, srels = [], [], [("rId1", R + "slideLayout", "../slideLayouts/" + os.path.basename(lay["part"]))]
        sid = [1]

        def nid():
            sid[0] += 1
            return sid[0]
        phs = lay["phs"]
        tph = next((p for p in phs if p["type"] in TITLE_T), None)
        title = (spec.get("title") or "").strip()
        tsize = None
        tbox = tph["box"] if tph else None
        if tph and title:
            start = 40 if role in ("title", "cover") else 32
            tsize, ok = fit_size([(title, 0)], tbox[2] / EMU_PT, tbox[3] / EMU_PT, start, title_floor)
            shapes.append(ph_sp(nid(), "Title 1", tph, [(title, 0)], tsize))
            if not ok:
                log.append("title may overflow at %d pt: shorten it" % tsize)
        elif title:
            tbox = [int(SW * 0.05), int(SH * 0.05), int(SW * 0.9), int(SH * 0.15)]
            shapes.append(textbox(nid(), "Title", tbox, title, 32, color=None))
        bodies = sorted([p for p in phs if p["type"] in ("body", "obj") and p.get("box")], key=lambda p: (p["box"][0], p["box"][1]))
        sub = next((p for p in phs if p["type"] == "subTitle"), None)
        subtitle = spec.get("subtitle") or ""
        if role in ("title", "cover") and not subtitle and bullets:
            subtitle, bullets = "\n".join(t for t, _ in bullets), []
        if subtitle:
            tgt = sub or (bodies[0] if bodies else None)
            paras = [(s.strip(), 0) for s in subtitle.split("\n") if s.strip()]
            if tgt:
                size, ok = fit_size(paras, tgt["box"][2] / EMU_PT, tgt["box"][3] / EMU_PT, 24, max(floor - 2, 12), 0)
                shapes.append(ph_sp(nid(), "Subtitle", tgt, paras, size, sub_delta=0))
                if tgt in bodies:
                    bodies.remove(tgt)
        ftr = [p for p in phs if p["type"] in ("ftr", "sldNum", "dt")]
        foot_top = min([p["box"][1] for p in ftr if p.get("box")] or [int(SH * 0.93)])
        src_h = 16 * EMU_PT
        bottom_y = foot_top - src_h - 4 * EMU_PT
        lx = tbox[0] if tbox else int(SW * 0.05)
        rx = (tbox[0] + tbox[2]) if tbox else int(SW * 0.95)
        top_y = (tbox[1] + tbox[3] + 6 * EMU_PT) if tbox else int(SH * 0.18)
        area = [lx, top_y, rx - lx, max(bottom_y - top_y, int(SH * 0.3))]
        body = bodies[0] if bodies else None
        tb_box = list(body["box"]) if body else None
        if tb_box:
            tb_box[3] = min(tb_box[3], bottom_y - tb_box[1])
        vis_box = None
        if visual:
            asp = None
            if figs and os.path.exists(figs[0]["path"]):
                d = png_size(figs[0]["path"])
                asp = d[0] * max(1, len(figs)) / float(d[1]) if d else None
            arr = spec.get("arrangement") or "auto"
            base = tb_box or area
            if arr == "auto" and figs and bullets:
                dims = [png_size(f["path"]) for f in figs[:3] if os.path.exists(f["path"])]
                frac0 = float(spec.get("text_fraction", 0.45))
                tw_ = base[2] * frac0
                arr, ainfo = choose_arrangement(bullets, dims, (base[2] / EMU_PT, base[3] / EMU_PT), tw_ / EMU_PT,
                                                (base[2] - tw_) / EMU_PT - 10, floor)
                arr_note = "%s (figure area side %s pt2, top %s pt2)" % (
                    arr, ainfo.get("side_area_pt2"), ainfo.get("top_area_pt2"))
            elif arr == "auto":
                arr = "figure-top" if (len(bullets) <= 1 or (asp and asp > 1.8 and len(bullets) <= 3)) else "side"
            if not bullets:
                vis_box = list(base)
            elif arr == "figure-top":
                need = est_height(bullets, max(floor, 18), base[2] / EMU_PT)
                th = int(min(max(need * EMU_PT, 40 * EMU_PT), base[3] * 0.45))
                vis_box = [base[0], base[1], base[2], base[3] - th]
                tb_box = [base[0], base[1] + base[3] - th, base[2], th]
            else:
                frac = float(spec.get("text_fraction", 0.45))
                tw = int(base[2] * frac)
                vis_box = [base[0] + tw + 10 * EMU_PT, base[1], base[2] - tw - 10 * EMU_PT, base[3]]
                tb_box = [base[0], base[1], tw, base[3]]
        bsize = None
        if bullets:
            if tb_box is None:
                tb_box = list(area)
            bsize, ok = fit_size(bullets, tb_box[2] / EMU_PT, tb_box[3] / EMU_PT, int(spec.get("font_pt", 24 if visual else 28)), floor)
            if body:
                shapes.append(ph_sp(nid(), "Content Placeholder 2", body, bullets, bsize, box=tb_box))
            else:
                shapes.append(ph_sp(nid(), "Content", {"type": "body", "idx": "1"}, bullets, bsize, box=tb_box))
            if not ok:
                log.append("OVERFLOW: bullets do not fit at the %d pt floor; cut words or split the slide" % floor)
        pic_info = []
        if visual and vis_box:
            if figs:
                vx, vy, vw, vh = vis_box
                gap = 8 * EMU_PT
                nf = min(len(figs), 3)
                for k, f in enumerate(figs[:3]):
                    if not os.path.exists(f["path"]):
                        log.append("MISSING IMAGE %s: figure not placed" % f["path"])
                        continue
                    if nf > 1 and vw > vh * 1.3:
                        cw = (vw - gap * (nf - 1)) // nf
                        box = [vx + k * (cw + gap), vy, cw, vh]
                    elif nf > 1:
                        ch = (vh - gap * (nf - 1)) // nf
                        box = [vx, vy + k * (ch + gap), vw, ch]
                    else:
                        box = list(vis_box)
                    cap = f.get("caption") or f.get("label") or ""
                    if f.get("label") and cap and not cap.startswith(f["label"]):
                        cap = "%s: %s" % (f["label"], cap)
                    if f.get("page"):
                        cap += " (paper p.%s)" % f["page"]
                    if f.get("schematic"):
                        cap = "[Schematic] " + cap
                    cs = int(plan.get("caption_pt", plan.get("aux_pt") or plan.get("min_font_pt", 16)))
                    cap_h = int(min(est_height([(cap, 0)], cs, box[2] / EMU_PT, bullet=False), cs * 1.18 * 3 + 12) * EMU_PT) if cap else 0
                    dims = png_size(f["path"]) or (4, 3)
                    ah = max(box[3] - cap_h, int(box[3] * 0.5))
                    sc = min(box[2] / dims[0], ah / dims[1])
                    pw, ph = int(dims[0] * sc), int(dims[1] * sc)
                    px, py = box[0] + (box[2] - pw) // 2, box[1] + (ah - ph) // 2
                    media_n += 1
                    ext = "png" if f["path"].lower().endswith(".png") else "jpeg"
                    mname = "ppt/media/fig%d.%s" % (media_n, ext)
                    pkg.files[mname] = open(f["path"], "rb").read()
                    pkg.ct_add(ctype="image/png" if ext == "png" else "image/jpeg", ext=ext)
                    rid = "rId%d" % (len(srels) + 2)
                    srels.append((rid, R + "image", "../media/" + os.path.basename(mname)))
                    shapes.append(pic_xml(nid(), rid, [px, py, pw, ph], "Picture %d" % k))
                    if cap:
                        shapes.append(textbox(nid(), "Caption", [box[0], py + ph + 2 * EMU_PT, box[2], cap_h], cap, cs, italic=True))
                    pic_info.append({"path": f["path"], "size_pt": [round(pw / EMU_PT), round(ph / EMU_PT)]})
                    if pw / EMU_PT < 150 or ph / EMU_PT < 90:
                        log.append("figure %s rendered small" % f.get("label", ""))
            elif tbl:
                rows = ([list(map(str, tbl["header"]))] if tbl.get("header") else []) + [list(map(str, r)) for r in tbl.get("rows", [])]
                if rows:
                    size = 18 if len(rows) <= 5 else (16 if len(rows) <= 7 else 14)
                    size = max(min(size, int(vis_box[3] / EMU_PT / (len(rows) * 1.9))), 10)
                    if size < floor:
                        log.append("table font %d pt below floor %d pt" % (size, floor))
                    shapes.append(table_xml(nid(), vis_box, rows, bool(tbl.get("header")), size))
                    if tbl.get("caption"):
                        shapes.append(textbox(nid(), "Caption", [vis_box[0], vis_box[1] + vis_box[3] - 16 * EMU_PT,
                                                                 vis_box[2], 16 * EMU_PT], tbl["caption"], int(plan.get("aux_pt") or plan.get("min_font_pt", 16)), italic=True))
                    pic_info.append({"table_font_pt": size})
        srcs = spec.get("sources") or []
        if isinstance(srcs, str):
            srcs = [srcs]
        if srcs and role not in ("title", "cover") and not spec.get("hide_source_line"):
            txt = (plan.get("source_prefix") or ("来源：" if str(plan.get("language") or "").lower().startswith(("zh", "chinese", "中")) else "Source: ")) + "; ".join(srcs)
            shapes.append(textbox(nid(), "Source line", [lx, foot_top - src_h - 2 * EMU_PT, rx - lx, src_h], txt[:220],
                                  int(plan.get("source_pt", plan.get("aux_pt") or plan.get("min_font_pt", 16)))))
        added = []
        for p in ftr:
            if p["type"] == "dt" and not plan.get("show_date"):
                continue
            el = copy.deepcopy(p["el"])
            el.find("./p:nvSpPr/p:cNvPr", NS).set("id", str(nid()))
            if p["type"] == "ftr" and footer_text:
                txb = el.find("p:txBody", NS)
                for para in txb.findall("a:p", NS):
                    txb.remove(para)
                txb.append(ET.fromstring('<a:p xmlns:a="%s">%s</a:p>' % (NS["a"], run_xml(footer_text, 12)
                                                                        .replace(' sz="1200"', ""))))
            shapes.append(ET.tostring(el, encoding="unicode"))
            added.append(p["type"])
        snum += 1
        spart = "ppt/slides/slide%d.xml" % snum
        notes = spec.get("notes") or ""
        if notes:
            nm_part = nm_part or ensure_notes_master(pkg)
            npart = "ppt/notesSlides/notesSlide%d.xml" % snum
            pkg.files[npart] = notes_xml(notes)
            pkg.files["ppt/notesSlides/_rels/notesSlide%d.xml.rels" % snum] = rels_xml(
                [("rId1", R + "notesMaster", "../notesMasters/" + os.path.basename(nm_part)),
                 ("rId2", R + "slide", "../slides/slide%d.xml" % snum)])
            pkg.ct_add("/" + npart, CT + "notesSlide+xml")
            srels.append(("rId%d" % (len(srels) + 2), R + "notesSlide", "../notesSlides/notesSlide%d.xml" % snum))
        body_xml = "".join(s if isinstance(s, str) else ET.tostring(s, encoding="unicode") for s in shapes)
        # serialised placeholder copies carry their own namespace declarations; that is valid XML
        sxml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<p:sld %s><p:cSld><p:spTree><p:nvGrpSpPr>'
                '<p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>%s</p:spTree></p:cSld>'
                '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>' % (XMLNS, body_xml))
        ET.fromstring(sxml.encode())  # well-formedness check
        pkg.files[spart] = sxml.encode()
        pkg.files["ppt/slides/_rels/slide%d.xml.rels" % snum] = rels_xml(srels)
        pkg.ct_add("/" + spart, CT + "slide+xml")
        rid = pkg.new_rid()
        pkg.prels.append((rid, R + "slide", "slides/slide%d.xml" % snum))
        pkg.slide_ids.append((next_id, rid))
        next_id += 1
        logs["slides"].append({"n": n_s, "layout": lay["name"], "role": role, "title_pt": tsize, "body_pt": bsize,
                               "visuals": pic_info, "footer_placeholders": added, "warnings": log, "arrangement": arr_note})
    pkg.write_presentation()
    pkg.files["ppt/_rels/presentation.xml.rels"] = rels_xml(pkg.prels)
    out = plan.get("output") or "/app/output/presentation.pptx"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", pkg.files["[Content_Types].xml"])
        for n, d in pkg.files.items():
            if n != "[Content_Types].xml":
                z.writestr(n, d)
    os.replace(tmp, out)
    logs["output"] = out
    return logs
