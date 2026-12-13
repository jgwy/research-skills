"""ooxml_lite: stdlib-only (zipfile + xml.etree + re) reader/writer for .pptx templates.

Used by ppt.py when python-pptx is not importable. It opens the template package itself, so masters, layouts and
theme stay the template's own parts; it removes the template's slides, adds new slides that reference a template
layout and carry placeholders (<p:ph type/idx> matching the layout, empty spPr so position and style inherit),
pictures, text boxes, footer/slide-number placeholders and notes slides (creating a minimal notes master when the
template has none), then writes a valid package. Edits to presentation.xml are string-level so every namespace
declaration and mc:Ignorable prefix of the original is preserved.
"""
import os, re, zipfile, posixpath, copy
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
      "ct": "http://schemas.openxmlformats.org/package/2006/content-types"}
RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
CT_NOTES = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
CT_NMASTER = "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
CT_THEME = "application/vnd.openxmlformats-officedocument.theme+xml"
IMG_CT = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp",
          "tif": "image/tiff", "tiff": "image/tiff", "emf": "image/x-emf", "wmf": "image/x-wmf"}
DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
XMLNS = 'xmlns:a="%s" xmlns:r="%s" xmlns:p="%s"' % (NS["a"], NS["r"], NS["p"])
PH_KIND = {"title": "title", "ctrTitle": "title", "subTitle": "subtitle", "body": "body", "obj": "body",
           "pic": "picture", "dt": "date", "ftr": "footer", "sldNum": "sldnum", "tbl": "table", "chart": "chart",
           "clipArt": "picture", "dgm": "chart", "media": "other", "sldImg": "other", "hdr": "other"}


def q(tag):
    p, t = tag.split(":")
    return "{%s}%s" % (NS[p], t)


def ph_kind_el(ph):
    t = ph.get("type", "obj")
    k = PH_KIND.get(t, "other")
    if k == "body" and ph.get("orient") == "vert":
        return "vbody"
    if k == "title" and ph.get("orient") == "vert":
        return "vtitle"
    return k


class Pkg:
    def __init__(self, path):
        with zipfile.ZipFile(path) as z:
            self.parts = {n: z.read(n) for n in z.namelist()}
        self.path = path

    # ---- relationships
    def rels_name(self, part):
        d, b = posixpath.split(part)
        return posixpath.join(d, "_rels", b + ".rels")

    def rels(self, part):
        n = self.rels_name(part)
        if n not in self.parts:
            return []
        root = ET.fromstring(self.parts[n])
        out = []
        d = posixpath.dirname(part)
        for r in root:
            tgt = r.get("Target")
            mode = r.get("TargetMode")
            full = tgt if mode == "External" else posixpath.normpath(posixpath.join(d, tgt)).lstrip("/")
            if tgt.startswith("/"):
                full = tgt.lstrip("/")
            out.append({"id": r.get("Id"), "type": r.get("Type"), "target": tgt, "part": full, "mode": mode})
        return out

    def write_rels(self, part, rels):
        xml = DECL + '<Relationships xmlns="%s">' % NS["rel"]
        for r in rels:
            xml += '<Relationship Id="%s" Type="%s" Target="%s"%s/>' % (
                r["id"], r["type"], escape(r["target"], {'"': "&quot;"}), ' TargetMode="External"' if r.get("mode") == "External" else "")
        xml += "</Relationships>"
        self.parts[self.rels_name(part)] = xml.encode("utf-8")

    def rel_target(self, part, rid):
        for r in self.rels(part):
            if r["id"] == rid:
                return r["part"]
        return None

    def xml(self, part):
        return ET.fromstring(self.parts[part])

    # ---- content types
    def ct_load(self):
        root = ET.fromstring(self.parts["[Content_Types].xml"])
        self.ct_def = {e.get("Extension").lower(): e.get("ContentType") for e in root if e.tag.endswith("Default")}
        self.ct_ovr = {e.get("PartName"): e.get("ContentType") for e in root if e.tag.endswith("Override")}

    def ct_save(self):
        xml = DECL + '<Types xmlns="%s">' % NS["ct"]
        for k, v in sorted(self.ct_def.items()):
            xml += '<Default Extension="%s" ContentType="%s"/>' % (k, v)
        for k, v in sorted(self.ct_ovr.items()):
            if k.lstrip("/") in self.parts:
                xml += '<Override PartName="%s" ContentType="%s"/>' % (k, v)
        xml += "</Types>"
        self.parts["[Content_Types].xml"] = xml.encode("utf-8")

    # ---- structure
    def pres_part(self):
        for r in self.rels(""):
            if r["type"].endswith("/officeDocument"):
                return r["part"]
        return "ppt/presentation.xml"

    def rels_name_root(self):
        return "_rels/.rels"

    def slide_size(self):
        root = self.xml(self.pres_part())
        s = root.find("p:sldSz", NS)
        return (int(s.get("cx")), int(s.get("cy"))) if s is not None else (9144000, 6858000)

    def masters(self):
        pp = self.pres_part()
        root = self.xml(pp)
        out = []
        lst = root.find("p:sldMasterIdLst", NS)
        for m in (lst if lst is not None else []):
            out.append(self.rel_target(pp, m.get(q("r:id"))))
        return [m for m in out if m]

    def layouts(self):
        """Ordered list of dicts: name, part, master, placeholders [{kind,type,idx,box,el,size_pt}]."""
        res = []
        for mi, mp in enumerate(self.masters()):
            mroot = self.xml(mp)
            mph = {}
            for sp in mroot.iter(q("p:sp")):
                ph = sp.find("p:nvSpPr/p:nvPr/p:ph", NS)
                if ph is not None:
                    mph.setdefault(ph_kind_el(ph), sp)
            lst = mroot.find("p:sldLayoutIdLst", NS)
            for lid in (lst if lst is not None else []):
                lp = self.rel_target(mp, lid.get(q("r:id")))
                if not lp or lp not in self.parts:
                    continue
                lroot = self.xml(lp)
                csld = lroot.find("p:cSld", NS)
                name = csld.get("name", "") if csld is not None else ""
                phs = []
                for sp in list(lroot.iter(q("p:sp"))) + list(lroot.iter(q("p:pic"))):
                    ph = sp.find("./*/p:nvPr/p:ph", NS)
                    if ph is None:
                        continue
                    k = ph_kind_el(ph)
                    box = xfrm_box(sp)
                    if box is None and k in mph:
                        box = xfrm_box(mph[k])
                    if box is None and k in ("subtitle", "picture", "table", "chart") and "body" in mph:
                        box = xfrm_box(mph["body"])
                    sz = None
                    d = sp.find(".//a:lstStyle/a:lvl1pPr/a:defRPr", NS)
                    if d is not None and d.get("sz"):
                        sz = int(d.get("sz")) / 100.0
                    phs.append({"kind": k, "type": ph.get("type"), "idx": int(ph.get("idx", "0")), "orient": ph.get("orient"),
                                "sz": ph.get("sz"), "box": box, "size_pt": sz, "name": (sp.find("./*/p:cNvPr", NS).get("name", "") if sp.find("./*/p:cNvPr", NS) is not None else "")})
                res.append({"master": mi, "master_part": mp, "index": len(res), "name": name, "part": lp, "placeholders": phs})
        return res

    def master_sizes(self):
        res = {"title": 44.0, "body": 28.0}
        try:
            root = self.xml(self.masters()[0])
            for key, path in (("title", "p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr"), ("body", "p:txStyles/p:bodyStyle/a:lvl1pPr/a:defRPr")):
                d = root.find(path, NS)
                if d is not None and d.get("sz"):
                    res[key] = int(d.get("sz")) / 100.0
        except Exception:
            pass
        return res

    def master_placeholder_kinds(self):
        try:
            root = self.xml(self.masters()[0])
            return [ph_kind_el(ph) for ph in root.iter(q("p:ph"))]
        except Exception:
            return []

    def theme_info(self):
        out = {}
        try:
            mp = self.masters()[0]
            tp = [r["part"] for r in self.rels(mp) if r["type"].endswith("/theme")][0]
            root = self.xml(tp)
            out["theme_name"] = root.get("name")
            for tag in ("majorFont", "minorFont"):
                f = root.find(".//a:fontScheme/a:" + tag, NS)
                if f is not None:
                    out[tag] = {k: (f.find("a:" + k, NS).get("typeface") if f.find("a:" + k, NS) is not None else "") for k in ("latin", "ea", "cs")}
            cs = root.find(".//a:clrScheme", NS)
            cols = {}
            if cs is not None:
                for el in cs:
                    c = el[0] if len(el) else None
                    cols[el.tag.split("}")[1]] = (c.get("val") or c.get("lastClr")) if c is not None else None
            out["colors"] = cols
        except Exception as e:
            out["error"] = str(e)
        return out

    def slide_parts(self):
        pp = self.pres_part()
        root = self.xml(pp)
        lst = root.find("p:sldIdLst", NS)
        out = []
        for s in (lst if lst is not None else []):
            t = self.rel_target(pp, s.get(q("r:id")))
            if t:
                out.append(t)
        return out

    # ---- editing
    def remove_all_slides(self):
        pp = self.pres_part()
        self.ct_load()
        removed = 0
        rels = self.rels(pp)
        keep = []
        for r in rels:
            if r["type"] == RT + "slide":
                sp = r["part"]
                for sr in self.rels(sp):
                    if sr["type"] == RT + "notesSlide":
                        self.parts.pop(sr["part"], None); self.parts.pop(self.rels_name(sr["part"]), None)
                self.parts.pop(sp, None); self.parts.pop(self.rels_name(sp), None)
                removed += 1
            else:
                keep.append(r)
        self.write_rels(pp, keep)
        x = self.parts[pp].decode("utf-8")
        x = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>|<p:sldIdLst/>", "", x, flags=re.S)
        x = re.sub(r"<p14:sectionLst\b.*?</p14:sectionLst>", "", x, flags=re.S)
        x = re.sub(r"<p:custShowLst>.*?</p:custShowLst>", "", x, flags=re.S)
        self.parts[pp] = x.encode("utf-8")
        self.new_slides = []
        self._img_n = 0
        return removed

    def _new_rid(self, rels):
        n = 1
        ids = {r["id"] for r in rels}
        while "rId%d" % n in ids:
            n += 1
        return "rId%d" % n

    def _free_name(self, pattern):
        n = 1
        while pattern % n in self.parts:
            n += 1
        return pattern % n

    def add_media(self, path):
        ext = os.path.splitext(path)[1].lower().lstrip(".") or "png"
        if ext == "jpg":
            ext = "jpeg"
        name = self._free_name("ppt/media/tfimg%d." + ext)
        with open(path, "rb") as f:
            self.parts[name] = f.read()
        self.ct_def.setdefault(ext, IMG_CT.get(ext, "image/" + ext))
        return name

    def ensure_notes_master(self):
        pp = self.pres_part()
        for r in self.rels(pp):
            if r["type"] == RT + "notesMaster":
                return r["part"]
        # copy the slide-master theme as the notes-master theme
        mp = self.masters()[0]
        tp = [r["part"] for r in self.rels(mp) if r["type"].endswith("/theme")][0]
        tnew = self._free_name("ppt/theme/theme%d.xml")
        self.parts[tnew] = self.parts[tp]
        self.ct_ovr["/" + tnew] = CT_THEME
        nm = "ppt/notesMasters/notesMaster1.xml"
        W, H = self.slide_size()
        nw, nh = 6858000, 9144000
        self.parts[nm] = (DECL + '<p:notesMaster %s><p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg><p:spTree>'
                          '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                          '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr>'
                          '<p:spPr><a:xfrm><a:off x="685800" y="1143000"/><a:ext cx="5486400" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln w="12700"><a:solidFill><a:prstClr val="black"/></a:solidFill></a:ln></p:spPr></p:sp>'
                          '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" sz="quarter" idx="3"/></p:nvPr></p:nvSpPr>'
                          '<p:spPr><a:xfrm><a:off x="685800" y="4400550"/><a:ext cx="5486400" cy="3600450"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                          '<p:txBody><a:bodyPr vert="horz" lIns="91440" tIns="45720" rIns="91440" bIns="45720" rtlCol="0"/><a:lstStyle/><a:p><a:pPr lvl="0"/><a:r><a:rPr lang="en-US"/><a:t>Notes</a:t></a:r></a:p></p:txBody></p:sp>'
                          '</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
                          '<p:notesStyle><a:lvl1pPr marL="0" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1200" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl1pPr></p:notesStyle></p:notesMaster>'
                          % (XMLNS, int(5486400 * H / W))).encode("utf-8")
        self.write_rels(nm, [{"id": "rId1", "type": RT + "theme", "target": "../theme/" + posixpath.basename(tnew)}])
        self.ct_ovr["/" + nm] = CT_NMASTER
        rels = self.rels(pp)
        rid = self._new_rid(rels)
        rels.append({"id": rid, "type": RT + "notesMaster", "target": "notesMasters/notesMaster1.xml"})
        self.write_rels(pp, rels)
        x = self.parts[pp].decode("utf-8")
        ins = '<p:notesMasterIdLst><p:notesMasterId r:id="%s"/></p:notesMasterIdLst>' % rid
        x = re.sub(r"(</p:sldMasterIdLst>)", r"\1" + ins, x, count=1)
        self.parts[pp] = x.encode("utf-8")
        return nm

    def add_slide(self, layout):
        return LiteSlide(self, layout)

    def save(self, path):
        pp = self.pres_part()
        rels = self.rels(pp)
        ids = []
        nid = 256
        for s in self.new_slides:
            rid = self._new_rid(rels)
            rels.append({"id": rid, "type": RT + "slide", "target": posixpath.relpath(s, posixpath.dirname(pp))})
            ids.append('<p:sldId id="%d" r:id="%s"/>' % (nid, rid)); nid += 1
        self.write_rels(pp, rels)
        x = self.parts[pp].decode("utf-8")
        lst = "<p:sldIdLst>%s</p:sldIdLst>" % "".join(ids)
        if "</p:handoutMasterIdLst>" in x:
            x = x.replace("</p:handoutMasterIdLst>", "</p:handoutMasterIdLst>" + lst, 1)
        elif "</p:notesMasterIdLst>" in x:
            x = x.replace("</p:notesMasterIdLst>", "</p:notesMasterIdLst>" + lst, 1)
        else:
            x = x.replace("</p:sldMasterIdLst>", "</p:sldMasterIdLst>" + lst, 1)
        self.parts[pp] = x.encode("utf-8")
        self.ct_def.setdefault("rels", "application/vnd.openxmlformats-package.relationships+xml")
        self.ct_def.setdefault("xml", "application/xml")
        self.ct_save()
        tmp = path + ".tmp"
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", self.parts["[Content_Types].xml"])
            for n, b in self.parts.items():
                if n != "[Content_Types].xml":
                    z.writestr(n, b)
        os.replace(tmp, path)


def xfrm_box(sp):
    x = sp.find("./p:spPr/a:xfrm", NS)
    if x is None:
        return None
    o, e = x.find("a:off", NS), x.find("a:ext", NS)
    if o is None or e is None:
        return None
    return [int(o.get("x")), int(o.get("y")), int(e.get("cx")), int(e.get("cy"))]


def _runs(text, size=None, italic=False):
    attrs = ' lang="%s"' % ("zh-CN" if re.search(r"[　-鿿]", text) else "en-US")
    if size:
        attrs += ' sz="%d"' % int(round(size * 100))
    if italic:
        attrs += ' i="1"'
    return '<a:r><a:rPr%s dirty="0"/><a:t>%s</a:t></a:r>' % (attrs, escape(text))


def paras_xml(items, size=None, italic=False, level_step=2, min_size=10):
    """items: list of (text, level)."""
    out = ""
    for text, lvl in items:
        sz = max(size - level_step * lvl, min_size) if size else None
        ppr = '<a:pPr lvl="%d"/>' % lvl if lvl else ""
        out += "<a:p>%s%s</a:p>" % (ppr, _runs(text, sz, italic) if text else '<a:endParaRPr lang="en-US" dirty="0"/>')
    return out or '<a:p><a:endParaRPr lang="en-US" dirty="0"/></a:p>'


class LiteSlide:
    def __init__(self, pkg, layout):
        self.pkg, self.layout = pkg, layout
        self.part = pkg._free_name("ppt/slides/slide%d.xml")
        self.parts_reserved = self.part
        pkg.parts[self.part] = b""  # reserve the name
        self.shapes = []
        self.rels = [{"id": "rId1", "type": RT + "slideLayout", "target": posixpath.relpath(layout["part"], "ppt/slides")}]
        self.nid = 2
        self.notes = None
        pkg.new_slides.append(self.part)

    def _id(self):
        self.nid += 1
        return self.nid

    def _ph_attr(self, ph):
        a = ""
        if ph.get("type"):
            a += ' type="%s"' % ph["type"]
        if ph.get("orient"):
            a += ' orient="%s"' % ph["orient"]
        if ph.get("sz"):
            a += ' sz="%s"' % ph["sz"]
        if ph.get("idx"):
            a += ' idx="%d"' % ph["idx"]
        return a

    def add_placeholder_text(self, ph, items, size=None, box=None, name=None):
        sid = self._id()
        sppr = "<p:spPr/>" if box is None else '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm></p:spPr>' % tuple(box)
        self.shapes.append('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph%s/></p:nvPr></p:nvSpPr>%s'
                           '<p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody></p:sp>' % (
                               sid, escape(name or ph.get("name") or "Placeholder %d" % sid, {'"': "&quot;"}), self._ph_attr(ph), sppr, paras_xml(items, size)))

    def add_footer(self, ph, text):
        sid = self._id()
        if ph["kind"] == "sldnum":
            body = '<a:p><a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum"><a:rPr lang="en-US"/><a:t>%d</a:t></a:fld></a:p>' % (len(self.pkg.new_slides))
        else:
            body = paras_xml([(text, 0)])
        self.shapes.append('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph%s/></p:nvPr></p:nvSpPr><p:spPr/>'
                           '<p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody></p:sp>' % (sid, escape(ph.get("name") or "Footer"), self._ph_attr(ph), body))

    def add_textbox(self, box, items, size, italic=False, name="TextBox"):
        sid = self._id()
        self.shapes.append('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s %d"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
                           '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
                           '<p:txBody><a:bodyPr wrap="square" rtlCol="0"><a:noAutofit/></a:bodyPr><a:lstStyle/>%s</p:txBody></p:sp>' % (
                               sid, name, sid, box[0], box[1], box[2], box[3], paras_xml(items, size, italic)))

    def add_picture(self, path, box, ph=None):
        media = self.pkg.add_media(path)
        rid = "rId%d" % (len(self.rels) + 1)
        self.rels.append({"id": rid, "type": RT + "image", "target": "../media/" + posixpath.basename(media)})
        sid = self._id()
        nvpr = "<p:nvPr><p:ph%s/></p:nvPr>" % self._ph_attr(ph) if ph else "<p:nvPr/>"
        locks = '<a:picLocks noGrp="1" noChangeAspect="1"/>' if ph else '<a:picLocks noChangeAspect="1"/>'
        self.shapes.append('<p:pic><p:nvPicPr><p:cNvPr id="%d" name="Picture %d" descr="%s"/><p:cNvPicPr>%s</p:cNvPicPr>%s</p:nvPicPr>'
                           '<p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
                           '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>' % (
                               sid, sid, escape(os.path.basename(path), {'"': "&quot;"}), locks, nvpr, rid, box[0], box[1], box[2], box[3]))

    def set_notes(self, text):
        self.notes = text

    def finish(self):
        pkg = self.pkg
        xml = (DECL + '<p:sld %s><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
               '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
               '%s</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>') % (XMLNS, "".join(self.shapes))
        pkg.parts[self.part] = xml.encode("utf-8")
        pkg.ct_ovr["/" + self.part] = CT_SLIDE
        if self.notes is not None:
            nm = pkg.ensure_notes_master()
            npart = pkg._free_name("ppt/notesSlides/notesSlide%d.xml")
            body = paras_xml([(l, 0) for l in self.notes.split("\n")])
            pkg.parts[npart] = ((DECL + '<p:notes %s><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                                '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
                                '<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/>'
                                '<p:txBody><a:bodyPr/><a:lstStyle/>%s</p:txBody></p:sp></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>') % (XMLNS, body)).encode("utf-8")
            pkg.write_rels(npart, [{"id": "rId1", "type": RT + "notesMaster", "target": "../notesMasters/" + posixpath.basename(nm)},
                                   {"id": "rId2", "type": RT + "slide", "target": "../slides/" + posixpath.basename(self.part)}])
            pkg.ct_ovr["/" + npart] = CT_NOTES
            self.rels.append({"id": "rId%d" % (len(self.rels) + 1), "type": RT + "notesSlide", "target": "../notesSlides/" + posixpath.basename(npart)})
        pkg.write_rels(self.part, self.rels)


# ---------------------------------------------------------------- read-side helpers used by ppt.py
def slide_texts(pkg, part):
    """[(kind, [(level, text, fonts)])] per shape, title text, pictures [(media part)], notes text, layout name."""
    root = pkg.xml(part)
    title, texts, fonts, pics = "", [], set(), []
    for sp in root.iter(q("p:sp")):
        ph = sp.find("p:nvSpPr/p:nvPr/p:ph", NS)
        kind = ph_kind_el(ph) if ph is not None else "text"
        for p in sp.iter(q("a:p")):
            t = "".join(x.text or "" for x in p.iter(q("a:t"))).strip()
            ppr = p.find("a:pPr", NS)
            lvl = int(ppr.get("lvl", "0")) if ppr is not None else 0
            for rpr in p.iter(q("a:rPr")):
                if rpr.get("sz"):
                    fonts.add("%spt" % (int(rpr.get("sz")) / 100.0))
                lat = rpr.find("a:latin", NS)
                if lat is not None and lat.get("typeface") and not lat.get("typeface").startswith("+"):
                    fonts.add(lat.get("typeface"))
            if t:
                if kind == "title" and not title:
                    title = t
                texts.append(("  " * lvl) + t)
    rels = {r["id"]: r for r in pkg.rels(part)}
    for pic in root.iter(q("p:pic")):
        b = pic.find(".//a:blip", NS)
        if b is not None and b.get(q("r:embed")) in rels:
            pics.append(rels[b.get(q("r:embed"))]["part"])
    layout, notes = "", ""
    for r in rels.values():
        if r["type"].endswith("/slideLayout") and r["part"] in pkg.parts:
            c = pkg.xml(r["part"]).find("p:cSld", NS)
            layout = c.get("name", "") if c is not None else ""
        if r["type"].endswith("/notesSlide") and r["part"] in pkg.parts:
            nroot = pkg.xml(r["part"])
            for sp in nroot.iter(q("p:sp")):
                ph = sp.find("p:nvSpPr/p:nvPr/p:ph", NS)
                if ph is not None and ph.get("type") == "body":
                    notes = "\n".join("".join(x.text or "" for x in p.iter(q("a:t"))) for p in sp.iter(q("a:p")))
    return {"title": title, "text": texts, "fonts": sorted(fonts), "pictures": pics, "layout": layout, "notes": notes}


def audit(path, template_layout_names=None):
    """Inheritance audit of a saved deck without python-pptx."""
    pkg = Pkg(path)
    lays = {l["part"]: l for l in pkg.layouts()}
    res = {"ok": True, "slides": [], "masters": len(pkg.masters()), "layouts_available": len(lays), "reader": "ooxml_lite"}
    for i, sp in enumerate(pkg.slide_parts(), 1):
        root = pkg.xml(sp)
        lp = [r["part"] for r in pkg.rels(sp) if r["type"].endswith("/slideLayout")]
        lay = lays.get(lp[0]) if lp else None
        lay_keys = {(p["type"], p["idx"]) for p in lay["placeholders"]} if lay else set()
        lay_types = {p["type"] for p in lay["placeholders"]} if lay else set()
        used, inh = 0, 0
        for ph in root.iter(q("p:ph")):
            used += 1
            key = (ph.get("type"), int(ph.get("idx", "0")))
            if key in lay_keys or (ph.get("type") in lay_types and ph.get("type") not in (None, "obj", "body")):
                inh += 1
        fonts = sorted({lat.get("typeface") for lat in root.iter(q("a:latin")) if lat.get("typeface") and not lat.get("typeface").startswith("+")})
        row = {"slide": i, "layout": lay["name"] if lay else None,
               "layout_in_template": (lay["name"] in template_layout_names) if (lay and template_layout_names) else None,
               "placeholders": used, "inherited_placeholders": inh, "explicit_font_faces": fonts}
        if fonts or (template_layout_names and lay and lay["name"] not in template_layout_names) or lay is None:
            res["ok"] = False
        res["slides"].append(row)
    return res
