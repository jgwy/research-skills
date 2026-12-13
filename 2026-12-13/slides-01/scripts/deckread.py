#!/usr/bin/env python3
"""Stdlib PPTX reader for the checker: slides, layouts, shapes with effective geometry, text runs, notes.

load_deck(path) -> {"SW", "SH", "slides": [{"layout", "title", "shapes": [...], "notes"}]}
Each shape: {"name", "kind" (sp/pic/table), "ph_type" or None, "box" [x, y, w, h] EMU or None,
             "paras": [(text, level, size_pt or None)], "font_named": int, "text"}
Placeholder geometry missing on the slide is inherited from the layout (same idx, else same type), then the master.
"""
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile

NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
TYPE_NORM = {"ctrTitle": "title", "subTitle": "body", "obj": "body", None: "body"}


def _rels(z, part):
    rp = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    if rp not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(rp)):
        out[r.get("Id")] = (r.get("Type").rsplit("/", 1)[-1],
                            posixpath.normpath(posixpath.join(posixpath.dirname(part), r.get("Target"))))
    return out


def _box(el, path):
    x = el.find(path, NS)
    if x is None:
        return None
    off, ext = x.find("a:off", NS), x.find("a:ext", NS)
    if off is None or ext is None:
        return None
    return [int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))]


def _phs(root):
    res = []
    for sp in root.iter("{%s}sp" % NS["p"]):
        ph = sp.find("./p:nvSpPr/p:nvPr/p:ph", NS)
        if ph is not None:
            res.append((ph.get("type"), ph.get("idx"), _box(sp, "./p:spPr/a:xfrm")))
    return res


def _inherit(t, idx, layout_phs, master_phs):
    for lt, li, lb in layout_phs:
        if idx is not None and li == idx and lb:
            return lb
    for lt, li, lb in layout_phs:
        if (lt or "body") == (t or "body") and lb:
            return lb
    for mt, mi, mb in master_phs:
        if TYPE_NORM.get(mt, mt) == TYPE_NORM.get(t, t) and mb:
            return mb
    return None


def _paras(txbody):
    out, named = [], 0
    if txbody is None:
        return out, named
    for p in txbody.findall("a:p", NS):
        ppr = p.find("a:pPr", NS)
        lvl = int(ppr.get("lvl", 0)) if ppr is not None else 0
        txt, sz = "", None
        for r in p:
            if r.tag in ("{%s}r" % NS["a"], "{%s}fld" % NS["a"]):
                t = r.find("a:t", NS)
                txt += (t.text or "") if t is not None else ""
                rpr = r.find("a:rPr", NS)
                if rpr is not None:
                    if rpr.get("sz"):
                        sz = int(rpr.get("sz")) / 100.0 if sz is None else min(sz, int(rpr.get("sz")) / 100.0)
                    if rpr.find("a:latin", NS) is not None or rpr.find("a:ea", NS) is not None:
                        named += 1
            elif r.tag == "{%s}br" % NS["a"]:
                txt += "\n"
        out.append((txt, lvl, sz))
    return out, named


def load_deck(path):
    z = zipfile.ZipFile(path)
    pres = ET.fromstring(z.read("ppt/presentation.xml"))
    sz = pres.find("p:sldSz", NS)
    prels = _rels(z, "ppt/presentation.xml")
    deck = {"SW": int(sz.get("cx")), "SH": int(sz.get("cy")), "slides": []}
    lst = pres.find("p:sldIdLst", NS)
    for sid in (lst if lst is not None else []):
        part = prels[sid.get("{%s}id" % NS["r"])][1]
        root = ET.fromstring(z.read(part))
        srels = _rels(z, part)
        lpart = next((t for k, t in srels.values() if k == "slideLayout"), None)
        lroot = ET.fromstring(z.read(lpart)) if lpart else None
        lname = lroot.find("p:cSld", NS).get("name") if lroot is not None else ""
        mpart = next((t for k, t in _rels(z, lpart).values() if k == "slideMaster"), None) if lpart else None
        lphs = _phs(lroot) if lroot is not None else []
        mphs = _phs(ET.fromstring(z.read(mpart))) if mpart else []
        shapes, title = [], ""
        tree = root.find("p:cSld/p:spTree", NS)
        for el in tree:
            tag = el.tag.split("}")[1]
            if tag not in ("sp", "pic", "graphicFrame"):
                continue
            nv = el.find(".//p:cNvPr", NS)
            name = nv.get("name") if nv is not None else ""
            ph = el.find(".//p:nvPr/p:ph", NS)
            ptype = (ph.get("type") or "body") if ph is not None else None
            if tag == "graphicFrame":
                box = _box(el, "./p:xfrm")
                cells = [("".join(t.text or "" for t in tc.iter("{%s}t" % NS["a"])), 0, None)
                         for tc in el.iter("{%s}tc" % NS["a"])]
                shapes.append({"name": name, "kind": "table", "ph_type": None, "box": box, "paras": cells,
                               "font_named": 0, "text": " ".join(c[0] for c in cells)})
                continue
            box = _box(el, "./p:spPr/a:xfrm")
            if box is None and ph is not None:
                box = _inherit(ph.get("type"), ph.get("idx"), lphs, mphs)
            paras, named = _paras(el.find("p:txBody", NS))
            text = "\n".join(p[0] for p in paras).strip()
            shapes.append({"name": name, "kind": "pic" if tag == "pic" else "sp", "ph_type": ptype, "box": box,
                           "paras": paras, "font_named": named, "text": text})
            if ptype in ("title", "ctrTitle") and text:
                title = text
        notes = ""
        npart = next((t for k, t in srels.values() if k == "notesSlide"), None)
        if npart and npart in z.namelist():
            nroot = ET.fromstring(z.read(npart))
            for sp in nroot.iter("{%s}sp" % NS["p"]):
                ph = sp.find(".//p:nvPr/p:ph", NS)
                if ph is not None and ph.get("type") == "body":
                    notes = "\n".join("".join(t.text or "" for t in p.iter("{%s}t" % NS["a"]))
                                      for p in sp.iter("{%s}p" % NS["a"])).strip()
        deck["slides"].append({"part": part, "layout": lname, "title": title, "shapes": shapes, "notes": notes})
    return deck
