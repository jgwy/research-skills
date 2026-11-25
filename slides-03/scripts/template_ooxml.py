"""Stdlib-only deck writer that keeps the template's masters, layouts and theme (used when python-pptx is missing).

Copies every part of the template except its slides, then writes one slide per plan entry that references a
layout of the template (placeholders inherit position and style from the layout, so fonts/colours stay the
template's). Adds figure pictures (PNG/JPEG), an evidence footer text box and, when the template has a notes
master, nothing else: speaker notes are kept in speaker_script.md (recorded as an exception by build_deck.py).
"""
import re, struct, zipfile
from pathlib import Path
from xml.sax.saxutils import escape

P_NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
HDR = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
REL = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'


def _layouts(z):
    out = []
    for n in sorted(z.namelist(), key=lambda x: int((re.findall(r"\d+", x) or [0])[-1])):
        if re.match(r"ppt/slideLayouts/slideLayout\d+\.xml$", n):
            x = z.read(n).decode("utf8", "ignore")
            name = (re.search(r'<p:cSld name="([^"]*)"', x) or [None, ""])[1]
            phs = re.findall(r'<p:ph([^>]*)/?>', x)
            types = [((re.search(r'type="(\w+)"', p) or [None, "obj"])[1], (re.search(r'idx="(\d+)"', p) or [None, None])[1]) for p in phs]
            out.append({"part": n, "name": name, "types": types})
    return out


def _pick(lays, role, has_vis, want):
    if want:
        for l in lays:
            if l["name"].lower() == str(want).lower():
                return l
    def has(l, t):
        return any(tt == t for tt, _ in l["types"])
    if role == "title":
        for l in lays:
            if has(l, "ctrTitle"):
                return l
    if has_vis:
        for l in lays:
            if "two content" in l["name"].lower():
                return l
    for l in lays:
        if "title and content" in l["name"].lower():
            return l
    for l in lays:
        if has(l, "title") and any(t in ("body", "obj") or i for t, i in l["types"]):
            return l
    return lays[0]


def _paras(lines, size=None):
    rp = f'<a:rPr lang="en-US" sz="{int(size * 100)}" dirty="0"/>' if size else '<a:rPr lang="en-US" dirty="0"/>'
    return "".join(f"<a:p><a:r>{rp}<a:t>{escape(t)}</a:t></a:r></a:p>" for t in lines) or "<a:p/>"


def _ph_sp(i, ph_xml, lines, size=None):
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="Placeholder {i}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr>{ph_xml}</p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr><a:normAutofit/></a:bodyPr><a:lstStyle/>'
            f'{_paras(lines, size)}</p:txBody></p:sp>')


def _box(i, name, x, y, w, h, lines, size, right=False):
    algn = ' algn="r"' if right else ""
    ps = "".join(f'<a:p><a:pPr{algn}/><a:r><a:rPr lang="en-US" sz="{int(size * 100)}" dirty="0"><a:solidFill><a:srgbClr val="595959"/></a:solidFill></a:rPr><a:t>{escape(t)}</a:t></a:r></a:p>' for t in lines)
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="{name}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{int(x)}" y="{int(y)}"/><a:ext cx="{int(w)}" cy="{int(h)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{ps}</p:txBody></p:sp>')


def _pic(i, rid, x, y, w, h, name):
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="{i}" name="{escape(name)}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            f'<p:spPr><a:xfrm><a:off x="{int(x)}" y="{int(y)}"/><a:ext cx="{int(w)}" cy="{int(h)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')


def _table(i, x, y, w, tbl):
    header = [str(c) for c in tbl.get("header") or []]
    rows = [[str(c) for c in r] for r in tbl.get("rows") or []]
    data = ([header] if header else []) + rows
    ncol = max(len(r) for r in data)
    sz = 1400 if len(data) <= 6 and ncol <= 4 else (1200 if len(data) <= 9 else 1000)
    rh = int(sz / 100 * 12700 * 2.0)
    need = []  # column widths proportional to content (longest cell capped, longest word as the floor)
    for j in range(ncol):
        cells = [r[j] for r in data if j < len(r)]
        need.append(max(min(max([len(c) for c in cells] + [1]), 22), max([len(t) for c in cells for t in c.split()] + [1]), 3))
    widths = [int(w * n / sum(need)) for n in need]
    while sz > 1000 and any(max([len(t) for c in [r[j] for r in data if j < len(r)] for t in c.split()] + [1]) * sz / 100 / 72 * 0.62 * 914400
                            > widths[j] - 0.24 * 914400 for j in range(ncol)):
        sz -= 100  # no word broken mid-word if a smaller size avoids it (floor 10 pt)
    rh = int(sz / 100 * 12700 * 2.0)
    cw = int(w / ncol)
    grid = "".join(f'<a:gridCol w="{wj}"/>' for wj in widths)
    trs = ""
    for ri, r in enumerate(data):
        tcs = ""
        for j in range(ncol):
            t = escape(r[j] if j < len(r) else "")
            b = ' b="1"' if ri == 0 and header else ""
            tcs += (f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="{sz}"{b} dirty="0"/>'
                    f'<a:t>{t}</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>')
        trs += f'<a:tr h="{rh}">{tcs}</a:tr>'
    return (f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{i}" name="data-table"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
            f'<p:xfrm><a:off x="{int(x)}" y="{int(y)}"/><a:ext cx="{cw * ncol}" cy="{rh * len(data)}"/></p:xfrm>'
            f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1" bandRow="1"/>'
            f'<a:tblGrid>{grid}</a:tblGrid>{trs}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')


GRP = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/>'
       '<a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')
NOTES_MASTER = (HDR + f'<p:notesMaster {P_NS}><p:cSld><p:spTree>{GRP}'
                '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="685800" y="4400550"/><a:ext cx="5486400" cy="3600450"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
                '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
                '</p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" '
                'accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/></p:notesMaster>')


def _notes_slide(text):
    paras = "".join(f'<a:p><a:r><a:rPr lang="en-US" dirty="0"/><a:t>{escape(t)}</a:t></a:r></a:p>' for t in (text or "").split("\n")) or "<a:p/>"
    return (HDR + f'<p:notes {P_NS}><p:cSld><p:spTree>{GRP}'
            '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder 1"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
            f'<p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>{paras}</p:txBody></p:sp></p:spTree></p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>')


def _img_size(path):
    b = Path(path).read_bytes()[:64 * 1024]
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", b[16:24])
    i = 2
    while i < len(b) - 9:  # JPEG SOFn
        if b[i] == 0xFF and b[i + 1] in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0] if b[i] == 0xFF else 1
    return None


def build(plan, base, out_path, figs, footers, notes=None, covers=None):
    """figs: {slide_no: png_path}; footers: {slide_no: text}. Returns (n_slides, log list)."""
    slides = plan.get("slides", [])
    log = []
    with zipfile.ZipFile(base) as z:
        names = z.namelist()
        pres = z.read("ppt/presentation.xml").decode("utf8")
        prels = z.read("ppt/_rels/presentation.xml.rels").decode("utf8")
        ct = z.read("[Content_Types].xml").decode("utf8")
        m = re.search(r'<p:sldSz cx="(\d+)" cy="(\d+)"', pres)
        W, H = (int(m.group(1)), int(m.group(2))) if m else (12192000, 6858000)
        lays = _layouts(z)
        drop = {n for n in names if re.match(r"ppt/(slides|notesSlides)/(_rels/)?(slide|notesSlide)\d+\.xml(\.rels)?$", n)}
        notes = notes or {}
        nm = re.search(r'Type="[^"]*/notesMaster"[^>]*Target="([^"]+)"', prels) or re.search(r'Target="([^"]+)"[^>]*Type="[^"]*/notesMaster"', prels)
        nm_part = ("ppt/" + nm.group(1).lstrip("/").replace("../", "")) if nm else None
        new_nm = {}
        if notes and not nm_part:
            th = sorted([n for n in names if re.match(r"ppt/theme/theme\d+\.xml$", n)])
            k = len(th) + 1
            nm_part = "ppt/notesMasters/notesMaster1.xml"
            new_nm[nm_part] = NOTES_MASTER.encode("utf8")
            new_nm[f"ppt/theme/theme{k}.xml"] = z.read(th[0]) if th else b""
            new_nm["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = (HDR + f'<Relationships {REL}><Relationship Id="rId1" Type="{R}theme" Target="../theme/theme{k}.xml"/></Relationships>').encode("utf8")
        # remove old slide relationships / ids / content-type overrides
        old_rids = re.findall(r'<Relationship [^>]*Id="(rId\d+)"[^>]*Type="[^"]*/slide"[^>]*/>', prels)
        old_rids += re.findall(r'<Relationship [^>]*Type="[^"]*/slide"[^>]*Id="(rId\d+)"[^>]*/>', prels)
        prels = re.sub(r'<Relationship [^>]*Type="[^"]*/slide"[^>]*/>', "", prels)
        pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>|<p:sldIdLst/>", "", pres, flags=re.S)
        ct = re.sub(r'<Override PartName="/ppt/(slides|notesSlides)/[^"]*"[^>]*/>', "", ct)
        if 'Extension="png"' not in ct:
            ct = ct.replace("</Types>", '<Default Extension="png" ContentType="image/png"/></Types>')
        if 'Extension="jpeg"' not in ct:
            ct = ct.replace("</Types>", '<Default Extension="jpeg" ContentType="image/jpeg"/></Types>')
        used = [int(x) for x in re.findall(r'Id="rId(\d+)"', prels)] or [0]
        nxt = max(used) + 1
        ids, new_rels, parts = [], [], {}
        for k, s in enumerate(slides, 1):
            role = str(s.get("role", "")).lower()
            png = figs.get(s.get("no"))
            has_tbl = isinstance(s.get("table"), dict) and bool(s["table"].get("rows"))
            lay = _pick(lays, role, bool(png) or has_tbl, s.get("layout"))
            shapes, sid = [], 2
            title_ph = next((t for t in lay["types"] if t[0] in ("title", "ctrTitle")), ("title", None))
            shapes.append(_ph_sp(sid, f'<p:ph type="{title_ph[0]}"/>', [s.get("title", "")])); sid += 1
            bodies = [t for t in lay["types"] if t[0] in ("body", "obj", "subTitle") or (t[0] == "obj")]
            bodies = [t for t in lay["types"] if t[0] not in ("title", "ctrTitle", "dt", "ftr", "sldNum", "pic", "chart", "tbl")]
            bullets = [str(b) for b in (s.get("bullets") or [])]
            if bodies and bullets:
                t, idx = bodies[0]
                attr = (f' type="{t}"' if t not in ("obj",) else "") + (f' idx="{idx}"' if idx else "")
                shapes.append(_ph_sp(sid, f"<p:ph{attr}/>", bullets, 18 if (png or has_tbl) else 24)); sid += 1
            elif bullets:
                shapes.append(_box(sid, "body-text", W * .06, H * .25, W * (.40 if png else .88), H * .6, ["• " + b for b in bullets], 18)); sid += 1
            rels = [f'<Relationship Id="rId1" Type="{R}slideLayout" Target="../slideLayouts/{Path(lay["part"]).name}"/>']
            if png:
                media = f"ppt/media/fig_s{k:02d}{Path(png).suffix.lower().replace('.jpg', '.jpeg')}"
                parts[media] = Path(png).read_bytes()
                rels.append(f'<Relationship Id="rId2" Type="{R}image" Target="../media/{Path(media).name}"/>')
                tb_ = s.get("table") if isinstance(s.get("table"), dict) and s["table"].get("rows") else None
                bx, by, bw, bh = (W * .48, H * .58, W * .48, H * .32) if tb_ else (W * .48, H * .24, W * .48, H * .62)
                sz = _img_size(png)
                if sz:
                    sc = min(bw / sz[0], bh / sz[1])
                    w, h = sz[0] * sc, sz[1] * sc
                    bx, by, bw, bh = bx + (bw - w) / 2, by + (bh - h) / 2, w, h
                shapes.append(_pic(sid, "rId2", bx, by, bw, bh, f"figure {(s.get('figure') or {}).get('ref', '')}")); sid += 1
            tbl = s.get("table") if isinstance(s.get("table"), dict) and s["table"].get("rows") else None
            if tbl:
                shapes.append(_table(sid, W * .48, H * .24 if png else H * .26, W * .48, tbl)); sid += 1
            if footers.get(s.get("no")):
                shapes.append(_box(sid, "evidence-footer", W * .42, H * .915, W * .56, H * .06, [footers[s.get("no")]], 9, right=True)); sid += 1
            for cx in covers or []:
                shapes.append(cx.replace('id="9000"', f'id="{sid}"')); sid += 1
            xml = (HDR + f"<p:sld {P_NS}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id=\"1\" name=\"\"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>"
                   '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
                   + "".join(shapes) + "</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>")
            parts[f"ppt/slides/slide{k}.xml"] = xml.encode("utf8")
            if s.get("no") in notes and nm_part:
                rels.append(f'<Relationship Id="rId9" Type="{R}notesSlide" Target="../notesSlides/notesSlide{k}.xml"/>')
                parts[f"ppt/notesSlides/notesSlide{k}.xml"] = _notes_slide(notes[s.get("no")]).encode("utf8")
                parts[f"ppt/notesSlides/_rels/notesSlide{k}.xml.rels"] = (HDR + f'<Relationships {REL}><Relationship Id="rId1" Type="{R}notesMaster" Target="../notesMasters/{Path(nm_part).name}"/>'
                                                                          f'<Relationship Id="rId2" Type="{R}slide" Target="../slides/slide{k}.xml"/></Relationships>').encode("utf8")
                ct = ct.replace("</Types>", f'<Override PartName="/ppt/notesSlides/notesSlide{k}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/></Types>')
            parts[f"ppt/slides/_rels/slide{k}.xml.rels"] = (HDR + f"<Relationships {REL}>" + "".join(rels) + "</Relationships>").encode("utf8")
            rid = f"rId{nxt}"; nxt += 1
            new_rels.append(f'<Relationship Id="{rid}" Type="{R}slide" Target="slides/slide{k}.xml"/>')
            ids.append(f'<p:sldId id="{255 + k}" r:id="{rid}"/>')
            ct = ct.replace("</Types>", f'<Override PartName="/ppt/slides/slide{k}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/></Types>')
            log.append({"no": s.get("no"), "action": f"new slide from layout '{lay['name']}' (stdlib OOXML)", "layout": lay["name"], "figure_png": png})
        if new_nm:
            rid = f"rId{nxt}"; nxt += 1
            new_rels.append(f'<Relationship Id="{rid}" Type="{R}notesMaster" Target="notesMasters/notesMaster1.xml"/>')
            pres = re.sub(r"(</p:sldMasterIdLst>)", r'\1<p:notesMasterIdLst><p:notesMasterId r:id="' + rid + '"/></p:notesMasterIdLst>', pres, count=1)
            th_new = [n for n in new_nm if "theme" in n][0]
            ct = ct.replace("</Types>", '<Override PartName="/ppt/notesMasters/notesMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"/>'
                            f'<Override PartName="/{th_new}" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/></Types>')
            parts.update(new_nm)
        prels = prels.replace("</Relationships>", "".join(new_rels) + "</Relationships>")
        anchor = "</p:notesMasterIdLst>" if "</p:notesMasterIdLst>" in pres else "</p:sldMasterIdLst>"
        pres = pres.replace(anchor, anchor + "<p:sldIdLst>" + "".join(ids) + "</p:sldIdLst>", 1)
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as o:
            o.writestr("[Content_Types].xml", ct)
            for n in names:
                if n in drop or n in ("[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"):
                    continue
                o.writestr(n, z.read(n))
            o.writestr("ppt/presentation.xml", pres)
            o.writestr("ppt/_rels/presentation.xml.rels", prels)
            for n, b in parts.items():
                o.writestr(n, b)
    return len(slides), log
