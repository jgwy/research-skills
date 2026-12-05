"""Stdlib-only PPTX builder, used when python-pptx is not importable.

Generate/adapt: copies the template package, removes its slides, adds slides that reference the template's own
layouts (title + body placeholders, native tables, pictures). Edit: copies the starting deck; kept slides are not
touched, edited slides get their title/body text replaced in place by string surgery on the slide
XML (first paragraph/run properties kept), new slides are added on the deck's layouts, unlisted slides removed,
order rewritten in presentation.xml. Charts degrade to native tables. Speaker notes are embedded only when the
package already has a notes master; otherwise they go to speaker_notes.md. All degradations are reported.
"""
import os
import re
import shutil
import time
import zipfile
from xml.sax.saxutils import escape

from common import IN, OUT, wpath, opath, load_json, has_cjk, png_size
import build as BL
import ooxml

PNS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
RT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _para(text, lvl=0, sz=None):
    lang = "zh-CN" if has_cjk(text) else "en-US"
    s = f' sz="{int(sz * 100)}"' if sz else ""
    pp = f'<a:pPr lvl="{lvl}"/>' if lvl else ""
    return f'<a:p>{pp}<a:r><a:rPr lang="{lang}"{s}/><a:t>{escape(text)}</a:t></a:r></a:p>'


def _ph_sp(sid, name, ph, paras):
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{sid}" name="{name}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr>{ph}</p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>{"".join(paras) or "<a:p/>"}'
            f'</p:txBody></p:sp>')


def _table(sid, box, header, rows, sz=14):
    l, t, w, h = box
    allr = ([header] if header else []) + rows
    nc = max(len(r) for r in allr)
    cw = w // nc
    rh = int(sz * 2 * 12700)
    grid = "".join(f'<a:gridCol w="{cw}"/>' for _ in range(nc))
    trs = ""
    for i, r in enumerate(allr):
        tcs = ""
        for c in range(nc):
            v = escape(str(r[c]) if c < len(r) else "")
            b = ' b="1"' if (i == 0 and header) else ""
            tcs += f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="{sz * 100}"{b}/><a:t>{v}</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>'
        trs += f'<a:tr h="{rh}">{tcs}</a:tr>'
    return (f'<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="{sid}" name="Table {sid}"/><p:cNvGraphicFramePr>'
            f'<a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>'
            f'<p:xfrm><a:off x="{l}" y="{t}"/><a:ext cx="{w}" cy="{rh * len(allr)}"/></p:xfrm><a:graphic>'
            f'<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr firstRow="1" bandRow="1"/>'
            f'<a:tblGrid>{grid}</a:tblGrid>{trs}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')


def _pic(sid, rid, box, img):
    l, t, w, h = box
    iw, ih = png_size(img)
    if iw and ih:
        s = min(w / iw, h / ih)
        pw, ph = int(iw * s), int(ih * s)
        l, t, w, h = l + (w - pw) // 2, t + (h - ph) // 2, pw, ph
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="{sid}" name="Picture {sid}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/>'
            f'</p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch>'
            f'</p:blipFill><p:spPr><a:xfrm><a:off x="{l}" y="{t}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')


def build(argv):
    t0 = time.time()
    it = load_json(wpath("intake.json"))
    plan, plan_path = BL.load_plan(argv[0] if argv else None)
    rules = BL._rules(it, plan)
    mode = (plan.get("mode") or it.get("mode") or "generate").lower()
    edit = mode.startswith("edit") or mode in ("revise", "modify", "update")
    exceptions = list(plan.get("exceptions", []))
    out = opath("presentation.pptx")
    base = it.get("starting_deck_path") if edit else (it.get("template_path") or it.get("starting_deck_path"))
    if not base:
        raise SystemExit("fallback needs a template or starting deck .pptx")
    records, dropped, notes_ok = _assemble(base, out, plan, it, exceptions, edit, rules)
    exceptions.append({"type": "tool_missing", "detail": "python-pptx not importable; stdlib OOXML builder used",
                       "handling": "charts rendered as native tables; text-fit by estimate only"
                       + ("" if notes_ok else "; speaker notes in speaker_notes.md (package has no notes master)")})
    info = ooxml.read_pptx(out)
    base_info = ooxml.read_pptx(base)
    import glob
    vdir = opath("versions", "x")[:-2]
    vn = len(glob.glob(os.path.join(vdir, "presentation_v*.pptx"))) + 1
    shutil.copy(out, os.path.join(vdir, f"presentation_v{vn}.pptx"))
    shutil.copy(plan_path, os.path.join(vdir, f"plan_v{vn}.json"))
    checks = BL.run_checks(it, plan, rules, records, info, base_info, edit, dropped)
    boxes = [[] for _ in info["slides"]]
    print(BL.finalize_records(it, plan, rules, records, info, checks, exceptions, dropped, vn, edit, boxes, t0))


def _bul(spec):
    out = []
    for b in spec.get("bullets") or []:
        s = b.get("text", "") if isinstance(b, dict) else str(b)
        lvl = (b.get("level", 0) if isinstance(b, dict) else (1 if s.startswith("  ") else 0))
        out.append((re.sub(r"^\s*[-*]\s+", "", s).strip(), lvl))
    return [x for x in out if x[0]]


def _replace_text(sp, paras, size=None):
    """Replace the paragraphs of one <p:sp> string, keeping bodyPr/lstStyle and the first pPr/rPr."""
    m = re.search(r"(<p:txBody>)(.*?)(</p:txBody>)", sp, re.S)
    if not m:
        return sp
    inner = m.group(2)
    keep = "".join(re.findall(r"<a:bodyPr(?:/>|.*?</a:bodyPr>)", inner, re.S)[:1] or ["<a:bodyPr/>"])
    keep += "".join(re.findall(r"<a:lstStyle(?:/>|.*?</a:lstStyle>)", inner, re.S)[:1])
    ppr = re.search(r"<a:pPr(?:[^>]*/>|[^>]*>.*?</a:pPr>)", inner, re.S)
    rpr = re.search(r"<a:rPr(?:[^>]*/>|[^>]*>.*?</a:rPr>)", inner, re.S)
    out = []
    for text, lvl in paras:
        pp = ppr.group(0) if ppr else ""
        pp = re.sub(r' lvl="\d+"', "", pp)
        if lvl:
            pp = pp.replace("<a:pPr", f'<a:pPr lvl="{lvl}"', 1) if pp else f'<a:pPr lvl="{lvl}"/>'
        rp = rpr.group(0) if rpr else '<a:rPr lang="en-US"/>'
        if size:
            rp = re.sub(r' sz="\d+"', "", rp).replace("<a:rPr", f'<a:rPr sz="{int(size * 100)}"', 1)
        out.append(f"<a:p>{pp}<a:r>{rp}<a:t>{escape(text)}</a:t></a:r></a:p>")
    return sp[:m.start(2)] + keep + "".join(out or ["<a:p/>"]) + sp[m.end(2):]


def _set_xfrm(sp, box):
    l, t, w, h = box
    x = f'<a:xfrm><a:off x="{l}" y="{t}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm>'
    if re.search(r"<p:spPr\s*/>", sp):
        return re.sub(r"<p:spPr\s*/>", f"<p:spPr>{x}</p:spPr>", sp, count=1)
    if re.search(r"<p:spPr>.*?<a:xfrm", sp, re.S):
        return re.sub(r"<a:xfrm.*?</a:xfrm>", x, sp, count=1, flags=re.S)
    return re.sub(r"<p:spPr([^>]*)>", lambda m: f"<p:spPr{m.group(1)}>{x}", sp, count=1)


def _notes_xml(text, slide_name):
    paras = "".join(_para(t) for t in str(text).split("\n") if t.strip()) or "<a:p/>"
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:notes {PNS}><p:cSld><p:spTree>'
            f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/>'
            f'</p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'
            f'{paras}</p:txBody></p:sp></p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>')


def _visual_shapes(i, vk, vs, box, it, files, rels, exceptions):
    shapes, vrec = [], []
    if vk in ("table", "chart"):
        if vk == "chart":
            cats = vs.get("categories", [])
            header = [vs.get("unit", "")] + [s.get("name", "") for s in vs.get("series", [])]
            rows = [[c] + [str(s.get("values", [])[j]) if j < len(s.get("values", [])) else "" for s in vs.get("series", [])]
                    for j, c in enumerate(cats)]
        else:
            header, rows = vs.get("header") or vs.get("columns") or [], vs.get("rows") or []
        n = len(rows) + 1
        sz = 18 if n <= 6 else 16 if n <= 9 else 14 if n <= 13 else 12
        shapes.append(_table(10, box, header, rows, sz))
        vrec.append({"kind": vk, "source": vs.get("source"), "note": "native table" + (" (chart degraded to table)" if vk == "chart" else "")})
    elif vk in ("figure", "image"):
        vs = vs if isinstance(vs, dict) else {"file": vs}
        img = BL._resolve_input(vs.get("file")) if vs.get("file") else None
        if not img and vs.get("page"):
            import figures
            pdf = BL._resolve_input(vs.get("pdf")) or BL._first_pdf(it)
            r = figures.crop(pdf, int(vs["page"]), vs.get("ref"), vs.get("bbox"), out=wpath("figs", f"fb{i:02d}.png"))
            img = r.get("png")
        if img and img.lower().endswith(".png") and os.path.exists(img):
            media = f"ppt/media/fb_image{i}.png"
            files[media] = open(img, "rb").read()
            shutil.copy(img, opath("figures", f"slide{i:02d}.png"))
            rels.append(f'<Relationship Id="rId9" Type="{RT}/image" Target="../media/fb_image{i}.png"/>')
            shapes.append(_pic(11, "rId9", box, img))
            vrec.append({"kind": "figure", "ref": vs.get("ref"), "image": f"figures/slide{i:02d}.png"})
        else:
            exceptions.append({"type": "figure_missing", "detail": f"slide {i}: {vs}", "handling": "omitted"})
            vrec.append({"kind": "figure", "error": "figure not found"})
    if isinstance(vs, dict) and vs.get("caption"):
        l, t, w, h = box
        shapes.append(f'<p:sp><p:nvSpPr><p:cNvPr id="12" name="Caption"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
                      f'<p:spPr><a:xfrm><a:off x="{l}" y="{t + h}"/><a:ext cx="{w}" cy="{int(h * 0.1) + 200000}"/></a:xfrm>'
                      f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr><p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>'
                      f'{_para(str(vs["caption"]), 0, 12)}</p:txBody></p:sp>')
    return shapes, vrec


def _src_line(spec, box, zh):
    locs = []
    for x in spec.get("sources") or []:
        loc = (x.get("loc") if isinstance(x, dict) else str(x)) or ""
        if loc and loc not in locs:
            locs.append(loc)
    if not locs:
        return ""
    l, t, w, h = box
    txt = ("来源：" if zh else "Source: ") + "; ".join(locs)[:160]
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="13" name="Source line"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{l}" y="{t}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/>'
            f'</a:prstGeom></p:spPr><p:txBody><a:bodyPr wrap="square"/><a:lstStyle/>{_para(txt, 0, 11)}</p:txBody></p:sp>')


def _assemble(base, out, plan, it, exceptions, edit, rules):
    zin = zipfile.ZipFile(base)
    names = zin.namelist()
    tinfo = ooxml.read_pptx(base)
    files = {n: zin.read(n) for n in names}
    lays = tinfo["layouts"]
    W, H = tinfo["slide_size_emu"]
    notes_master = next((n for n in names if re.match(r"ppt/notesMasters/notesMaster\d+\.xml$", n)), None)

    def find_layout(kind):
        for l in lays:
            t = [p["type"] for p in l["placeholders"]]
            if kind == "title" and "ctrTitle" in t:
                return l
            if kind == "content" and "title" in t and sum(1 for x in t if x in ("body", "obj")) == 1:
                return l
            if kind == "only" and t and set(t) <= {"title", "dt", "ftr", "sldNum"}:
                return l
        return lays[0]
    pres = files["ppt/presentation.xml"].decode("utf-8")
    prels = files["ppt/_rels/presentation.xml.rels"].decode("utf-8")
    ct = files["[Content_Types].xml"].decode("utf-8")
    # existing slides: part -> (rid, sldId element)
    entries = {}
    for s in tinfo["slides"]:
        el = re.search(r'<Relationship [^>]*Target="%s"[^>]*/>' % re.escape(s["part"].replace("ppt/", "")), prels)
        rid = re.search(r'Id="([^"]+)"', el.group(0)).group(1) if el else None
        sid = re.search(r'<p:sldId [^>]*r:id="%s"\s*/>' % re.escape(rid or "@@"), pres)
        entries[s["n"]] = {"part": s["part"], "rid": rid, "rel": el.group(0) if el else "", "sld": sid.group(0) if sid else ""}
    if 'Extension="png"' not in ct:
        ct = ct.replace("<Default ", '<Default Extension="png" ContentType="image/png"/><Default ', 1)
    ids = [int(x) for x in re.findall(r'<p:sldId id="(\d+)"', pres)] or [255]
    rids = [int(x) for x in re.findall(r'Id="rId(\d+)"', prels)] or [0]
    nums = [int(x) for x in re.findall(r"ppt/slides/slide(\d+)\.xml", " ".join(names))] or [0]
    next_num, next_id, next_rid = max(nums) + 1, max(ids) + 1, max(rids) + 1
    used, order, records, notes_ok = set(), [], [], bool(notes_master)
    for i, spec in enumerate(plan["slides"], 1):
        role = spec.get("role", "content")
        vk, vs = BL._visual_of(spec)
        bl = _bul(spec)
        rec = {"slide": i, "role": role, "title": spec.get("title", ""), "bullets": [b for b, _ in bl], "visuals": [],
               "sources": spec.get("sources", []), "seconds": spec.get("seconds"), "notes": spec.get("notes", ""),
               "warnings": [], "layout": None}
        k = spec.get("from") if edit else None
        touched = any(x in spec for x in BL.CONTENT_KEYS)
        if k and int(k) in entries:
            k = int(k)
            e = entries[k]
            used.add(k)
            order.append(e["sld"])
            src = tinfo["slides"][k - 1]
            rec["layout"] = src["layout"]
            if not touched or spec.get("keep"):
                rec.update(title=src["title"], bullets=src["body"], notes=src["notes"], kept=True, **{"from": k},
                           change=f"kept unchanged (starting slide {k})")
                records.append(rec)
                continue
            rec["from"] = k
            rec["before"] = {"title": src["title"], "body": src["body"]}
            rec["change"] = f"edited starting slide {k}: " + ", ".join(x for x in BL.CONTENT_KEYS if x in spec) + " (stdlib)"
            xml = files[e["part"]].decode("utf-8")
            sps = re.findall(r"<p:sp>.*?</p:sp>|<p:sp .*?</p:sp>", xml, re.S)
            tsp = next((x for x in sps if re.search(r'<p:ph[^>]*type="(?:title|ctrTitle)"', x)), None)
            bsp = [x for x in sps if re.search(r"<p:ph", x) and not re.search(r'type="(?:title|ctrTitle|sldNum|ftr|dt)"', x)]
            bsp = bsp[0] if bsp else None
            if "title" in spec and tsp:
                xml = xml.replace(tsp, _replace_text(tsp, [(str(spec["title"]), 0)]))
            if not rec["title"]:
                rec["title"] = src["title"]
            lay = next((l for l in lays if l["name"] == src["layout"]), None)
            bph = next((p for p in (lay or {}).get("placeholders", []) if p["type"] in ("body", "obj")), None)
            area = [int(v * 914400) for v in bph["box_in"]] if bph and bph.get("box_in") else \
                [int(W * 0.06), int(H * 0.22), int(W * 0.88), int(H * 0.66)]
            sh = int(H * 0.045)
            src_xml = _src_line(spec, (area[0], area[1] + area[3] - sh, area[2], sh), rules.get("zh"))
            area = [area[0], area[1], area[2], area[3] - sh]
            rels_extra = []
            if bl and bsp:
                new = _replace_text(bsp, bl)
                if vk:
                    new = _set_xfrm(new, (area[0], area[1], int(area[2] * 0.42), area[3]))
                xml = xml.replace(bsp, new)
            vis_box = (area[0] + int(area[2] * 0.45), area[1], int(area[2] * 0.55), int(area[3] * 0.88)) if (vk and bl) \
                else (area[0], area[1], area[2], int(area[3] * 0.88))
            add = src_xml
            if vk:
                shp, vrec = _visual_shapes(i, vk, vs, vis_box, it, files, rels_extra, exceptions)
                add += "".join(shp)
                rec["visuals"] = vrec
            xml = xml.replace("</p:spTree>", add + "</p:spTree>", 1)
            files[e["part"]] = xml.encode("utf-8")
            if rels_extra:
                rp = f"ppt/slides/_rels/{os.path.basename(e['part'])}.rels"
                r = files.get(rp, b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>').decode("utf-8")
                rid9 = f"rIdFb{i}"
                rx = rels_extra[0].replace('Id="rId9"', f'Id="{rid9}"')
                files[e["part"]] = files[e["part"]].replace(b'r:embed="rId9"', f'r:embed="{rid9}"'.encode())
                files[rp] = r.replace("</Relationships>", rx + "</Relationships>").encode("utf-8")
            relp0 = f"ppt/slides/_rels/{os.path.basename(e['part'])}.rels"
            nref = re.search(r'Target="\.\./notesSlides/([^"]+)"', files.get(relp0, b"").decode("utf-8", "replace"))
            if "notes" in spec and nref and f"ppt/notesSlides/{nref.group(1)}" in files:
                npth = f"ppt/notesSlides/{nref.group(1)}"
                nx = files[npth].decode("utf-8")
                nsp = next((x for x in re.findall(r"<p:sp>.*?</p:sp>", nx, re.S) if re.search(r'<p:ph[^>]*type="body"', x)), None)
                if nsp and "<p:txBody>" in nsp:
                    files[npth] = nx.replace(nsp, _replace_text(nsp, [(t, 0) for t in str(spec["notes"]).split("\n") if t.strip()])).encode("utf-8")
                else:
                    rec["warnings"].append("notes not embedded (stdlib path); see speaker_notes.md")
            elif "notes" in spec and notes_master:
                holder = [ct]
                _add_notes(files, e["part"], spec["notes"], notes_master, holder)
                ct = holder[0]
            elif "notes" in spec:
                rec["warnings"].append("notes not embedded (stdlib path); see speaker_notes.md")
            records.append(rec)
            continue
        # ---- new slide
        lay = find_layout("title" if role in ("title", "cover") else ("only" if vk and not bl else "content"))
        body_ph = next((p for p in lay["placeholders"] if p["type"] in ("body", "obj", "subTitle")), None)
        ttl = str(spec.get("title", ""))
        shapes = [_ph_sp(2, "Title", f'<p:ph type="{"ctrTitle" if role in ("title", "cover") else "title"}"/>',
                         [_para(ttl, 0, rules.get("title_pt"))])]
        if role in ("title", "cover") and spec.get("subtitle"):
            bl = [(x, 0) for x in str(spec["subtitle"]).split("\n") if x.strip()]
        area = [int(v * 914400) for v in body_ph["box_in"]] if body_ph and body_ph.get("box_in") else \
            [int(W * 0.06), int(H * 0.22), int(W * 0.88), int(H * 0.66)]
        if role not in ("title", "cover"):
            sh = int(H * 0.045)
            shapes.append(_src_line(spec, (area[0], area[1] + area[3] - sh, area[2], sh), rules.get("zh")))
            area = [area[0], area[1], area[2], area[3] - sh]
        rels = [f'<Relationship Id="rId1" Type="{RT}/slideLayout" Target="../slideLayouts/{os.path.basename(lay["part"])}"/>']
        vis_box = (area[0], area[1], area[2], int(area[3] * 0.88))
        if bl and body_ph:
            box = area if not vk else [area[0], area[1], int(area[2] * 0.42), area[3]]
            ptype = "subTitle" if body_ph["type"] == "subTitle" else None
            ph = f'<p:ph type="subTitle" idx="{body_ph["idx"]}"/>' if ptype else f'<p:ph idx="{body_ph["idx"]}"/>'
            sp = _ph_sp(3, "Body", ph, [_para(b, l, rules.get("body_pt")) for b, l in bl])
            if vk or role not in ("title", "cover"):
                sp = _set_xfrm(sp, box)
            shapes.append(sp)
            if vk:
                vis_box = (area[0] + int(area[2] * 0.45), area[1], int(area[2] * 0.55), int(area[3] * 0.88))
        if vk:
            shp, vrec = _visual_shapes(i, vk, vs, vis_box, it, files, rels, exceptions)
            shapes += shp
            rec["visuals"] = vrec
        slide_xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><p:sld {PNS}><p:cSld><p:spTree>'
                     f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
                     f'{"".join(shapes)}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')
        part = f"ppt/slides/slide{next_num}.xml"
        files[part] = slide_xml.encode("utf-8")
        files[f"ppt/slides/_rels/slide{next_num}.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships '
            'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(rels) + "</Relationships>").encode()
        ct = ct.replace("</Types>", f'<Override PartName="/{part}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/></Types>')
        rid = f"rId{next_rid}"
        prels = prels.replace("</Relationships>", f'<Relationship Id="{rid}" Type="{RT}/slide" Target="slides/slide{next_num}.xml"/></Relationships>')
        order.append(f'<p:sldId id="{next_id}" r:id="{rid}"/>')
        if spec.get("notes") and notes_master:
            holder = [ct]
            _add_notes(files, part, spec["notes"], notes_master, holder)
            ct = holder[0]
        next_num += 1; next_id += 1; next_rid += 1
        rec.update(layout=lay["name"], change="new slide (stdlib builder)")
        records.append(rec)
    # remove unused original slides (generate: all template slides; edit: unlisted ones)
    dropped = []
    for k, e in entries.items():
        if k in used:
            continue
        dropped.append(("starting slide %d deleted" if edit else "template slide %d") % k)
        prels = prels.replace(e["rel"], "") if e["rel"] else prels
        ct = ct.replace(f'<Override PartName="/{e["part"]}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>', "")
        files.pop(e["part"], None)
        relp = f"ppt/slides/_rels/{os.path.basename(e['part'])}.rels"
        r = files.pop(relp, b"").decode("utf-8", "replace")
        for nm in re.findall(r'Target="\.\./notesSlides/([^"]+)"', r):
            files.pop(f"ppt/notesSlides/{nm}", None)
            files.pop(f"ppt/notesSlides/_rels/{nm}.rels", None)
            ct = ct.replace(f'<Override PartName="/ppt/notesSlides/{nm}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>', "")
    lst = "<p:sldIdLst>" + "".join(order) + "</p:sldIdLst>"
    if re.search(r"<p:sldIdLst>.*?</p:sldIdLst>", pres, re.S):
        pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", lambda m: lst, pres, count=1, flags=re.S)
    elif "<p:sldIdLst/>" in pres:
        pres = pres.replace("<p:sldIdLst/>", lst)
    else:
        pres = re.sub(r"(</p:sldMasterIdLst>(?:<p:notesMasterIdLst>.*?</p:notesMasterIdLst>)?(?:<p:handoutMasterIdLst>.*?</p:handoutMasterIdLst>)?)",
                      lambda m: m.group(1) + lst, pres, count=1, flags=re.S)
    files["ppt/presentation.xml"] = pres.encode("utf-8")
    files["ppt/_rels/presentation.xml.rels"] = prels.encode("utf-8")
    files["[Content_Types].xml"] = ct.encode("utf-8")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", files.pop("[Content_Types].xml"))
        for n, d in files.items():
            z.writestr(n, d)
    return records, dropped, notes_ok


def _add_notes(files, slide_part, text, notes_master, ct_holder):
    base = os.path.basename(slide_part)
    n = re.sub(r"\D", "", base)
    npart = f"ppt/notesSlides/notesSlide_fb{n}.xml"
    files[npart] = _notes_xml(text, base).encode("utf-8")
    files[f"ppt/notesSlides/_rels/notesSlide_fb{n}.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{RT}/notesMaster" Target="../notesMasters/{os.path.basename(notes_master)}"/>'
        f'<Relationship Id="rId2" Type="{RT}/slide" Target="../slides/{base}"/></Relationships>').encode()
    rp = f"ppt/slides/_rels/{base}.rels"
    r = files[rp].decode("utf-8")
    r = r.replace("</Relationships>", f'<Relationship Id="rIdNotesFb" Type="{RT}/notesSlide" Target="../notesSlides/notesSlide_fb{n}.xml"/></Relationships>')
    files[rp] = r.encode("utf-8")
    ct_holder[0] = ct_holder[0].replace("</Types>", f'<Override PartName="/{npart}" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/></Types>')
