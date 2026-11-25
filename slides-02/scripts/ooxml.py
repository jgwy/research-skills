"""Stdlib-only reader for .pptx files (zip + XML): slide size, theme, master/layouts, slides, notes, part hashes.

Used by intake (works without python-pptx) and by the preservation checks (canonical XML hashes).
"""
import hashlib
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
EMU_PER_IN = 914400


def _rels(z, part):
    d, b = posixpath.split(part)
    rp = posixpath.join(d, "_rels", b + ".rels")
    out = {}
    if rp not in z.namelist():
        return out
    for r in ET.fromstring(z.read(rp)).findall("rel:Relationship", NS):
        tgt = r.get("Target")
        if r.get("TargetMode") == "External":
            continue
        out[r.get("Id")] = (r.get("Type").rsplit("/", 1)[-1], posixpath.normpath(posixpath.join(d, tgt)))
    return out


def _texts(el):
    paras = []
    for p in el.iter("{%s}p" % NS["a"]):
        t = "".join(x.text or "" for x in p.iter("{%s}t" % NS["a"]))
        if t.strip():
            paras.append(t)
    return paras


def _ph(sp):
    ph = sp.find(".//p:nvPr/p:ph", NS)
    if ph is None:
        return None
    return {"type": ph.get("type", "body" if ph.get("idx") else "obj"), "idx": ph.get("idx", "0")}


def _xfrm(sp):
    off = sp.find(".//a:xfrm/a:off", NS)
    ext = sp.find(".//a:xfrm/a:ext", NS)
    if off is None or ext is None:
        return None
    return [int(off.get("x")), int(off.get("y")), int(ext.get("cx")), int(ext.get("cy"))]


def canon_hash(data):
    """Hash of XML with whitespace between tags and the XML declaration removed (serialiser-independent)."""
    try:
        s = data.decode("utf-8")
    except UnicodeDecodeError:
        return hashlib.sha256(data).hexdigest()
    s = re.sub(r"<\?xml[^>]*\?>", "", s)
    s = re.sub(r">\s+<", "><", s).strip()
    s = s.replace(' standalone="yes"', "")
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def read_pptx(path, with_text=True):
    z = zipfile.ZipFile(path)
    names = z.namelist()
    pres = ET.fromstring(z.read("ppt/presentation.xml"))
    sz = pres.find("p:sldSz", NS)
    cx, cy = int(sz.get("cx")), int(sz.get("cy"))
    prels = _rels(z, "ppt/presentation.xml")
    info = {"file": path, "slide_size_in": [round(cx / EMU_PER_IN, 3), round(cy / EMU_PER_IN, 3)],
            "slide_size_emu": [cx, cy], "aspect": "16:9" if abs(cx / cy - 16 / 9) < 0.02 else
            ("4:3" if abs(cx / cy - 4 / 3) < 0.02 else f"{cx / cy:.3f}"),
            "masters": [], "layouts": [], "slides": [], "theme": {}}
    # theme
    for n in names:
        if re.match(r"ppt/theme/theme\d+\.xml$", n):
            t = ET.fromstring(z.read(n))
            maj = t.find(".//a:majorFont/a:latin", NS)
            mnr = t.find(".//a:minorFont/a:latin", NS)
            eamaj = t.find(".//a:majorFont/a:ea", NS)
            colors = {}
            cs = t.find(".//a:clrScheme", NS)
            if cs is not None:
                for c in cs:
                    tag = c.tag.split("}")[1]
                    v = c.find("a:srgbClr", NS)
                    s = c.find("a:sysClr", NS)
                    colors[tag] = v.get("val") if v is not None else (s.get("lastClr") if s is not None else "")
            info["theme"] = {"part": n, "major_font": maj.get("typeface") if maj is not None else "",
                             "minor_font": mnr.get("typeface") if mnr is not None else "",
                             "ea_major_font": eamaj.get("typeface") if eamaj is not None else "", "colors": colors}
            break
    # layouts in master order
    for rid, (typ, part) in prels.items():
        if typ != "slideMaster":
            continue
        m = ET.fromstring(z.read(part))
        mi = {"part": part, "shapes": [], "layouts": []}
        for sp in m.iter("{%s}sp" % NS["p"]):
            ph = _ph(sp)
            tx = _texts(sp)
            if ph is None or (ph["type"] in ("ftr", "dt", "sldNum") and tx):
                mi["shapes"].append({"ph": ph["type"] if ph else None, "text": " / ".join(tx)[:80]})
        size = {}
        for key, xp in (("title", "p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr"),
                        ("body", "p:txStyles/p:bodyStyle/a:lvl1pPr/a:defRPr"),
                        ("body2", "p:txStyles/p:bodyStyle/a:lvl2pPr/a:defRPr")):
            el = m.find(xp, NS)
            if el is not None and el.get("sz"):
                size[key] = int(el.get("sz")) / 100
        mi["text_sizes_pt"] = size
        mrels = _rels(z, part)
        lids = [e.get("{%s}id" % NS["r"]) for e in m.findall("p:sldLayoutIdLst/p:sldLayoutId", NS)]
        for lrid in lids:
            if lrid not in mrels:
                continue
            lpart = mrels[lrid][1]
            L = ET.fromstring(z.read(lpart))
            cs = L.find("p:cSld", NS)
            phs = []
            for sp in L.iter("{%s}sp" % NS["p"]):
                ph = _ph(sp)
                if ph:
                    ph["box_in"] = [round(v / EMU_PER_IN, 2) for v in _xfrm(sp)] if _xfrm(sp) else None
                    phs.append(ph)
            for pic in L.iter("{%s}pic" % NS["p"]):
                ph = _ph(pic)
                if ph:
                    phs.append(ph)
            lay = {"index": len(info["layouts"]), "name": cs.get("name", "") if cs is not None else "",
                   "part": lpart, "placeholders": phs}
            info["layouts"].append(lay)
            mi["layouts"].append(lay["index"])
        info["masters"].append(mi)
    # slides
    sids = [e.get("{%s}id" % NS["r"]) for e in pres.findall("p:sldIdLst/p:sldId", NS)]
    for i, rid in enumerate(sids, 1):
        if rid not in prels:
            continue
        part = prels[rid][1]
        data = z.read(part)
        S = ET.fromstring(data)
        srels = _rels(z, part)
        layout_part = next((p for t, p in srels.values() if t == "slideLayout"), "")
        lay_name = next((l["name"] for l in info["layouts"] if l["part"] == layout_part), "")
        title, body, others = "", [], []
        n_pic = n_chart = n_table = 0
        for sp in S.iter("{%s}sp" % NS["p"]):
            ph = _ph(sp)
            tx = _texts(sp)
            if ph and ph["type"] in ("title", "ctrTitle"):
                title = " ".join(tx)
            elif ph and ph["type"] in ("sldNum", "dt", "ftr"):
                continue
            else:
                (body if ph else others).extend(tx)
        n_pic = len(list(S.iter("{%s}pic" % NS["p"])))
        for gf in S.iter("{%s}graphicFrame" % NS["p"]):
            uri = gf.find(".//a:graphicData", NS)
            u = uri.get("uri", "") if uri is not None else ""
            if u.endswith("/chart"):
                n_chart += 1
            elif u.endswith("/table"):
                n_table += 1
                for tc in gf.iter("{%s}tc" % NS["a"]):
                    t = " ".join(_texts(tc))
                    if t:
                        others.append(t)
        notes = ""
        np_ = next((p for t, p in srels.values() if t == "notesSlide"), None)
        if np_ and np_ in names:
            N = ET.fromstring(z.read(np_))
            for sp in N.iter("{%s}sp" % NS["p"]):
                ph = _ph(sp)
                if ph and ph["type"] == "body":
                    notes = "\n".join(_texts(sp))
        info["slides"].append({"n": i, "part": part, "layout": lay_name, "title": title, "body": body,
                               "other_text": others, "pictures": n_pic, "charts": n_chart, "tables": n_table,
                               "notes": notes, "hash": canon_hash(data)})
    info["design_hashes"] = {n: canon_hash(z.read(n)) for n in names
                             if re.match(r"ppt/(slideMasters|slideLayouts|theme)/[^/]+\.xml$", n)}
    return info


def fonts_used(path):
    """Explicit latin/ea typefaces set on runs in slides (theme fonts are '+mj-lt'/'+mn-lt')."""
    z = zipfile.ZipFile(path)
    faces = {}
    for n in z.namelist():
        if re.match(r"ppt/slides/slide\d+\.xml$", n):
            for m in re.finditer(rb'<a:(?:latin|ea|cs) typeface="([^"]+)"', z.read(n)):
                f = m.group(1).decode()
                if not f.startswith("+"):
                    faces.setdefault(f, []).append(n.rsplit("/", 1)[-1])
    return faces
