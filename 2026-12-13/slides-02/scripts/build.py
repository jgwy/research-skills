"""deck.py build [plan.json]: plan -> presentation.pptx -> checks -> PDF/PNG export -> result.json + records."""
import copy
import csv
import datetime
import glob
import json
import os
import re
import shutil
import sys
import time

from common import (IN, OUT, WORK, wpath, opath, load_json, dump_json, sha256, norm, norm_loose, numbers_in,
                    number_in_source, has_cjk, SKILL_VERSION)
import ooxml
import render

VISUAL_KEYS = ("figure", "chart", "table", "image")
CONTENT_KEYS = ("title", "subtitle", "bullets", "notes") + VISUAL_KEYS


def load_plan(path=None):
    path = path or os.path.join(WORK, "plan.json")
    plan = load_json(path)
    parts = sorted(glob.glob(os.path.join(os.path.dirname(path), "plan_part*.json")))
    for p in parts:
        extra = load_json(p)
        plan.setdefault("slides", []).extend(extra.get("slides", extra if isinstance(extra, list) else []))
    slides = plan.get("slides", [])
    if all("n" in s for s in slides):
        slides.sort(key=lambda s: s["n"])
    plan["slides"] = slides
    return plan, path


def _rules(it, plan):
    wo = it.get("workorder") or {}
    from sources import deep_get
    r = {"max_bullets": plan.get("max_bullets") or deep_get(wo, ["max_bullets", "bullets_max", "max_bullets_per_slide"]) or 6,
         "body_min": plan.get("body_pt_min") or deep_get(wo, ["body_pt_min", "min_font_pt", "min_body_pt", "min_font_size"]) or 14,
         "title_min": plan.get("title_pt_min") or 20,
         "footer": plan.get("footer") if plan.get("footer") is not None else deep_get(wo, ["footer", "footer_text"]),
         "slide_numbers": plan.get("slide_numbers", True),
         "title_pt": plan.get("title_pt") or deep_get(wo, ["title_pt", "title_font_pt", "title_size_pt", "title_font_size"]),
         "body_pt": plan.get("body_pt") or deep_get(wo, ["body_pt", "body_font_pt", "body_size_pt", "body_font_size"]),
         "source_line": plan.get("source_line", True),
         "zh": str(deep_get(wo, ["language", "lang"]) or "").lower().startswith("zh")}
    for k in ("title_pt", "body_pt"):
        try:
            r[k] = float(re.findall(r"[\d.]+", str(r[k]))[0]) if r[k] is not None else None
        except Exception:
            r[k] = None
    try:
        r["max_bullets"] = int(r["max_bullets"]); r["body_min"] = float(r["body_min"])
    except Exception:
        r["max_bullets"], r["body_min"] = 6, 14
    if isinstance(r["footer"], (dict, list)):
        r["footer"] = None
    if isinstance(r["footer"], str) and re.search(r"\b(keep|retain|preserve|inherit|unchanged|do not|don't)\b|"
                                                  r"template|保留|沿用|不变|不要|模板", r["footer"], re.I):
        # an instruction, not footer text: ignored
        r["footer"] = None
    return r


def _resolve_input(ref):
    if not ref:
        return None
    for c in (ref, os.path.join(IN, ref), os.path.join(IN, str(ref).lstrip("/")), os.path.join(WORK, ref)):
        if os.path.isfile(c):
            return c
    base = os.path.basename(ref)
    for root, _, names in os.walk(IN):
        if base in names:
            return os.path.join(root, base)
    return None


def _visual_of(spec):
    for k in VISUAL_KEYS:
        if spec.get(k):
            return k, spec[k]
    return None, None


def build(argv):
    import builder as B
    from pptx import Presentation
    from pptx.util import Emu, Pt
    t0 = time.time()
    it = load_json(wpath("intake.json"))
    plan, plan_path = load_plan(argv[0] if argv else None)
    rules = _rules(it, plan)
    mode = (plan.get("mode") or it.get("mode") or "generate").lower()
    edit = mode.startswith("edit") or mode in ("revise", "modify", "update")
    base = it.get("starting_deck_path") if edit else (it.get("template_path") or it.get("starting_deck_path"))
    if plan.get("base"):
        base = _resolve_input(plan["base"]) or base
    exceptions = list(plan.get("exceptions", []))
    if not base:
        exceptions.append({"type": "template_missing", "detail": "no template/starting deck; python-pptx default used",
                           "handling": "deck uses default master; template conformance cannot be claimed"})
    prs = Presentation(base) if base else Presentation()
    base_info = ooxml.read_pptx(base) if base else None
    W, H = prs.slide_width, prs.slide_height
    records = []
    dropped = []
    if not edit:
        n_tpl = len(prs.slides)
        if n_tpl and not plan.get("keep_template_slides"):
            dropped = [f"template slide {i + 1}" for i in range(n_tpl)]
            B.drop_all_slides(prs)
    orig_ids = list(prs.slides._sldIdLst) if edit else []
    orig_slides = list(prs.slides) if edit else []
    order = []
    carry_deck = None
    for idx, spec in enumerate(plan["slides"], 1):
        rec = {"slide": idx, "role": spec.get("role", "content"), "title": spec.get("title", ""),
               "bullets": [], "visuals": [], "sources": spec.get("sources", []), "seconds": spec.get("seconds"),
               "notes": spec.get("notes", ""), "warnings": [], "layout": None}
        src_k = spec.get("from")
        touched = any(k in spec for k in CONTENT_KEYS)
        if edit and src_k:
            k = int(src_k)
            if not (1 <= k <= len(orig_slides)):
                exceptions.append({"type": "plan_error", "detail": f"slide {idx}: from={k} out of range"})
                continue
            slide = orig_slides[k - 1]
            order.append(orig_ids[k - 1])
            rec["from"] = k
            rec["layout"] = slide.slide_layout.name
            if not touched or spec.get("keep"):
                rec["change"] = f"kept unchanged (starting slide {k})"
                rec["title"] = (B.find_title(slide).text_frame.text if B.find_title(slide) else "")
                rec["bullets"] = [p for p in (B.find_body(slide).text_frame.text.split("\n") if B.find_body(slide) else [])]
                try:
                    rec["notes"] = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
                except Exception:
                    rec["notes"] = ""
                rec["kept"] = True
                records.append(rec)
                continue
            rec["change"] = f"edited starting slide {k}: " + ", ".join(x for x in CONTENT_KEYS if x in spec)
            _t, _b = B.find_title(slide), B.find_body(slide)
            rec["before"] = {"title": _t.text_frame.text if _t is not None else "",
                             "body": _b.text_frame.text.split("\n") if _b is not None else []}
            layout = slide.slide_layout
        else:
            vk, vs = _visual_of(spec)
            bl = B.parse_bullets(spec.get("bullets"))
            role = rec["role"].lower()
            need = "title" if role in ("title", "cover") else ("section" if role in ("section", "agenda-section") else
                   ("two" if vk and bl else ("visual" if vk else "text")))
            if role in ("closing", "end", "thanks", "questions") and not bl and not vk:
                need = "title" if spec.get("subtitle") else "section"
            layout = B.pick_layout(prs, role, need, spec.get("layout"))
            slide = prs.slides.add_slide(layout)
            order.append(prs.slides._sldIdLst[-1])
            rec["layout"] = layout.name
            rec["change"] = "new slide" + (f" (content carried from starting slide {spec.get('carry_from')})"
                                            if spec.get("carry_from") else "")
            deck_has_footer = True
            if edit:
                deck_has_footer = any(B.ph_kind(p) in ("FOOTER", "SLIDE_NUMBER") for s0 in orig_slides
                                      for p in s0.placeholders)
            if rec["role"].lower() not in ("title", "cover") and deck_has_footer:
                want = []
                if rules["slide_numbers"]:
                    want.append("SLIDE_NUMBER")
                if rules["footer"] is not False:
                    want.append("FOOTER")
                B.clone_footers(slide, layout, rules["footer"] if isinstance(rules["footer"], str) else None, want)
        # ---- fill title
        tph = B.find_title(slide)
        if "title" in spec:
            if tph is not None:
                tl, tt, tw, th = B.box_of(tph, prs)
                inh = B.inherited_size(tph, True)
                base_sz = rules["title_pt"] or inh
                if rec["role"].lower() in ("title", "cover"):
                    base_sz = max(base_sz, inh) if not rules["title_pt"] else base_sz
                sz, ok = B.fit_size([(spec["title"], 0)], base_sz, tw, th, min(rules["title_min"], base_sz), title=True)
                B.set_paragraphs(tph.text_frame, [(str(spec["title"]), 0)], size=sz if sz != inh else None)
                rec["title_pt"] = sz
                if not ok:
                    rec["warnings"].append("title may wrap beyond its box: shorten it")
            else:
                B.add_textbox(slide, (int(W * 0.05), int(H * 0.04), int(W * 0.9), int(H * 0.14)),
                              [(str(spec["title"]), 0)], 28, bold_first=True)
        # ---- subtitle (title slides)
        body = None
        subph = next((p for p in slide.placeholders if B.ph_kind(p) == "SUBTITLE"), None)
        if spec.get("subtitle") is not None:
            target = subph or B.find_body(slide)
            if target is not None:
                lines = [(x, 0) for x in str(spec["subtitle"]).split("\n") if x.strip()]
                B.set_paragraphs(target.text_frame, lines)
        # ---- body bullets
        bl = B.parse_bullets(spec.get("bullets"))
        vk, vs = _visual_of(spec)
        rec["bullets"] = [b for b, _ in bl]
        if len(bl) > rules["max_bullets"]:
            rec["warnings"].append(f"{len(bl)} bullets > max {rules['max_bullets']}")
        cps = [p for p in slide.placeholders if B.ph_kind(p) in ("BODY", "OBJECT", "PICTURE", "CHART", "TABLE")
               and p.placeholder_format.idx != 0]
        if edit and src_k:
            cps = [B.find_body(slide)] if B.find_body(slide) is not None else []
        areas = [B.box_of(p, prs) for p in cps] or B.content_area(slide, prs, layout)
        src_locs = []
        for x in spec.get("sources") or []:
            loc = (x.get("loc") if isinstance(x, dict) else str(x)) or ""
            if loc and loc not in src_locs:
                src_locs.append(loc)
        src_box = None
        if rules["source_line"] and src_locs and rec["role"].lower() not in ("title", "cover") and \
                (bl or _visual_of(spec)[0]):
            sh = int(H * 0.045)
            l0 = min(a[0] for a in areas); r0 = max(a[0] + a[2] for a in areas)
            b0 = max(a[1] + a[3] for a in areas)
            src_box = (l0, b0 - sh, r0 - l0, sh)
            areas = [(a[0], a[1], a[2], min(a[3], b0 - sh - a[1])) for a in areas]
        text_box = vis_box = None
        if bl and vk:
            if len(areas) >= 2:
                text_box, vis_box = areas[0], areas[1]
            else:
                l, t, w, h = areas[0]
                frac = float(spec.get("text_fraction", 0.42))
                gap = int(w * 0.03)
                text_box = (l, t, int(w * frac), h)
                vis_box = (l + int(w * frac) + gap, t, w - int(w * frac) - gap, h)
            if vk == "table" and isinstance(vs, dict) and B.table_min_width(vs, 14) > vis_box[2]:
                # a wide table beside the bullets would be too narrow: stack it at full
                # width under a bullet band instead
                L = min(a[0] for a in areas); R = max(a[0] + a[2] for a in areas)
                T = min(a[1] for a in areas); Bt = max(a[1] + a[3] for a in areas)
                bh = int((Bt - T) * min(0.36, 0.10 + 0.07 * len(bl)))
                text_box = (L, T, R - L, bh)
                vis_box = (L, T + bh, R - L, Bt - T - bh)
        elif bl:
            text_box = areas[0]
        elif vk:
            vis_box = areas[0] if len(areas) == 1 else (areas[0][0], areas[0][1],
                                                        areas[-1][0] + areas[-1][2] - areas[0][0], areas[0][3])
        if bl:
            holder = cps[0] if cps else None
            if holder is not None and holder.has_text_frame:
                if (holder.left, holder.top, holder.width, holder.height) != text_box:
                    holder.left, holder.top, holder.width, holder.height = [Emu(v) for v in text_box]
                inh = B.inherited_size(holder, False)
                base_sz = rules["body_pt"] or inh
                sz, ok = B.fit_size(bl, base_sz, text_box[2], text_box[3], min(rules["body_min"], base_sz))
                B.set_paragraphs(holder.text_frame, bl, size=sz if sz != inh else None)
                body = holder
            else:
                sz, ok = B.fit_size(bl, 20, text_box[2], text_box[3], rules["body_min"])
                body = B.add_textbox(slide, text_box, bl, sz)
            rec["body_pt"] = sz
            if not ok:
                rec["warnings"].append(f"body text does not fit at {rules['body_min']} pt minimum: cut words")
        if src_box:
            lab = "来源：" if rules["zh"] else "Source: "
            B.add_textbox(slide, src_box, [(lab + "; ".join(src_locs)[:160], 0)], 11)
            rec["source_line"] = lab + "; ".join(src_locs)[:160]
        # ---- visual
        if vk:
            cap_h = int(H * 0.06)
            vb = (vis_box[0], vis_box[1], vis_box[2], vis_box[3] - cap_h)
            vrec = {"kind": vk}
            try:
                if vk == "table":
                    gf, tsz = B.add_table(slide, vs, vb)
                    vrec.update(rows=len(vs.get("rows", [])), font_pt=tsz, source=vs.get("source"))
                elif vk == "chart":
                    B.add_chart(slide, vs, vb)
                    vrec.update(type=vs.get("type", "column"), series=[s.get("name") for s in vs.get("series", [])],
                                source=vs.get("source"), editable=True)
                else:
                    img = None
                    if isinstance(vs, str):
                        vs = {"file": vs}
                    if vs.get("file"):
                        img = _resolve_input(vs["file"])
                        vrec.update(file=vs["file"], method="input image file")
                    elif vs.get("from_deck"):
                        img = _deck_picture(it, int(vs["from_deck"]))
                        vrec.update(method=f"picture carried from starting slide {vs['from_deck']}")
                    else:
                        pdf = _resolve_input(vs.get("pdf")) or _first_pdf(it)
                        if pdf and vs.get("page"):
                            import figures
                            r = figures.crop(pdf, int(vs["page"]), vs.get("ref"), vs.get("bbox"),
                                             out=wpath("figs", f"slide{idx:02d}.png"))
                            img = r.get("png")
                            vrec.update(method=r["method"], bbox_pt=r["bbox_pt"], page=vs["page"],
                                        pdf=os.path.relpath(pdf, IN), note=r.get("note"))
                    if img and os.path.exists(img):
                        keep = opath("figures", f"slide{idx:02d}_" + os.path.basename(img))
                        shutil.copy(img, keep)
                        if bl and text_box and vis_box and text_box[1] == vis_box[1] and text_box[0] != vis_box[0]:
                            # a wide figure (panel strip) beside the bullets would be tiny: stack it full width
                            from common import png_size
                            try:
                                iw, ih = png_size(keep)
                            except Exception:
                                iw, ih = 0, 0
                            if iw and ih and iw / ih > 2.0:
                                L = min(text_box[0], vis_box[0]); R = max(text_box[0] + text_box[2], vis_box[0] + vis_box[2])
                                T = text_box[1]; Bt = max(text_box[1] + text_box[3], vis_box[1] + vis_box[3])
                                cur = rec.get("body_pt") or rules["body_min"]
                                for frac in (0.28, 0.34, 0.40, 0.46, 0.52):
                                    bh = int((Bt - T) * frac)
                                    sz2, ok2 = B.fit_size(bl, cur, R - L, bh, min(rules["body_min"], cur))
                                    if ok2:
                                        break
                                body.left, body.top, body.width, body.height = Emu(L), Emu(T), Emu(R - L), Emu(bh)
                                B.set_paragraphs(body.text_frame, bl, size=sz2)
                                rec["body_pt"] = sz2
                                text_box = (L, T, R - L, bh)
                                vis_box = (L, T + bh, R - L, Bt - T - bh)
                                vb = (vis_box[0], vis_box[1], vis_box[2], vis_box[3] - cap_h)
                                vrec["stacked"] = "wide figure placed under the bullets"
                        B.fit_picture(slide, keep, vb)
                        vrec["image"] = os.path.relpath(keep, OUT)
                    else:
                        vrec["error"] = "figure not found"
                        exceptions.append({"type": "figure_missing", "detail": f"slide {idx}: {vs}",
                                           "handling": "slide keeps the caption and a source pointer, no picture"})
                vrec["ref"] = vs.get("ref") if isinstance(vs, dict) else None
                caption = vs.get("caption") if isinstance(vs, dict) else None
                if caption:
                    B.add_textbox(slide, (vis_box[0], vis_box[1] + vis_box[3] - cap_h, vis_box[2], cap_h),
                                  [(str(caption), 0)], 12)
                    vrec["caption"] = caption
            except Exception as e:
                vrec["error"] = f"{type(e).__name__}: {e}"
                rec["warnings"].append(f"visual failed: {vrec['error']}")
            rec["visuals"].append(vrec)
            # remove now-unused empty content placeholders (so the visual is not covered by a prompt box)
            for p in list(cps):
                if p is not body and p.has_text_frame and not p.text_frame.text.strip():
                    B.remove_shape(p)
        else:
            for p in list(cps):
                if p is not body and p.has_text_frame and not p.text_frame.text.strip() and not (edit and src_k):
                    B.remove_shape(p)
        if not edit or not src_k:
            for p in list(slide.placeholders):
                if B.ph_kind(p) in ("SUBTITLE", "BODY", "OBJECT", "PICTURE") and p.has_text_frame and \
                        not p.text_frame.text.strip():
                    B.remove_shape(p)
        if "notes" in spec:
            B.set_notes(slide, spec["notes"])
        elif edit and src_k:
            try:
                rec["notes"] = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
            except Exception:
                pass
        if not rec["title"]:
            tp = B.find_title(slide)
            rec["title"] = tp.text_frame.text if tp is not None else ""
        records.append(rec)
    if edit:
        B.reorder(prs, order)
        removed = [k + 1 for k in range(len(orig_ids)) if all(orig_ids[k] is not o for o in order)]
        if removed:
            dropped = [f"starting slide {k} deleted" for k in removed]
    # ---- save + version
    vdir = opath("versions", "x")[:-2]
    vn = len(glob.glob(os.path.join(vdir, "presentation_v*.pptx"))) + 1
    out_pptx = opath("presentation.pptx")
    prs.save(out_pptx)
    shutil.copy(out_pptx, os.path.join(vdir, f"presentation_v{vn}.pptx"))
    shutil.copy(plan_path, os.path.join(vdir, f"plan_v{vn}.json"))
    dump_json({"plan": plan, "rules": rules}, wpath(f"plan_resolved_v{vn}.json"))
    info = ooxml.read_pptx(out_pptx)
    checks = run_checks(it, plan, rules, records, info, base_info, edit, dropped)
    # boxes for render check
    boxes = slide_boxes(out_pptx)
    st = finalize_records(it, plan, rules, records, info, checks, exceptions, dropped, vn, edit, boxes, t0)
    print(st)


def _first_pdf(it):
    for s in it.get("sources", []):
        if s.get("kind") == "pdf":
            return os.path.join(IN, s["file"])
    return None


def _deck_picture(it, k):
    sp = it.get("starting_deck_path")
    if not sp:
        return None
    from pptx import Presentation
    prs = Presentation(sp)
    s = list(prs.slides)[k - 1]
    pics = [sh for sh in s.shapes if sh.shape_type is not None and "PICTURE" in str(sh.shape_type)]
    if not pics:
        return None
    pic = max(pics, key=lambda x: x.width * x.height)
    out = wpath("figs", f"deck_s{k}.{pic.image.ext}")
    open(out, "wb").write(pic.image.blob)
    return out


def slide_boxes(pptx_path):
    from pptx import Presentation
    prs = Presentation(pptx_path)
    res = []
    for s in prs.slides:
        bx = []
        def add(sh):
            try:
                if sh.width is not None and sh.height is not None and sh.left is not None:
                    bx.append([int(sh.left), int(sh.top), int(sh.left + sh.width), int(sh.top + sh.height)])
            except Exception:
                pass
        for sh in s.shapes:
            add(sh)
        for sh in list(s.slide_layout.shapes) + list(s.slide_layout.slide_master.shapes):
            add(sh)
        res.append(bx)
    return res


def _source_text():
    try:
        return open(wpath("source.txt"), encoding="utf-8").read()
    except Exception:
        return ""


def run_checks(it, plan, rules, records, info, base_info, edit, dropped):
    checks = []
    want = it.get("total_slides")
    n = len(info["slides"])
    try:
        want_i = int(re.findall(r"\d+", str(want))[0]) if want is not None else None
    except Exception:
        want_i = None
    checks.append({"check": "slide_count", "result": "pass" if want_i in (None, n) else "fail",
                   "detail": f"{n} slides; work order asks {want}"})
    if base_info:
        bh, oh = base_info["design_hashes"], info["design_hashes"]
        diff = [k for k in bh if bh[k] != oh.get(k)]
        added = [k for k in oh if k not in bh]
        checks.append({"check": "template_master_layouts_theme_unchanged", "result": "pass" if not diff else "fail",
                       "detail": (f"all {len(bh)} master/layout/theme parts of the input are canonical-XML identical in the output"
                                  if not diff else f"changed design parts: {diff[:6]}")
                       + (f"; added (notes master theme): {added}" if added else "")})
        if info["slide_size_emu"] != base_info["slide_size_emu"]:
            checks.append({"check": "slide_size", "result": "fail", "detail": "slide size changed"})
        else:
            checks.append({"check": "slide_size", "result": "pass", "detail": f"{info['aspect']} kept"})
    if dropped and not edit:
        checks.append({"check": "template_sample_slides_removed", "result": "pass", "detail": "; ".join(dropped)})
    if edit and base_info:
        bad = []
        for r, s in zip(records, info["slides"]):
            if r.get("kept"):
                orig = base_info["slides"][r["from"] - 1]["hash"]
                if orig != s["hash"]:
                    bad.append(r["slide"])
        kept = [r["slide"] for r in records if r.get("kept")]
        checks.append({"check": "preserved_slides_identical", "result": "pass" if not bad else "fail",
                       "detail": f"kept slides {kept} canonical-XML identical to the starting deck" if not bad else
                       f"slides {bad} changed although marked keep"})
    # fonts
    faces = ooxml.fonts_used(opath("presentation.pptx"))
    th = (info.get("theme") or {})
    allowed = {th.get("major_font"), th.get("minor_font"), th.get("ea_major_font")}
    extra = {f: v for f, v in faces.items() if f not in allowed}
    checks.append({"check": "fonts_inherit_template", "result": "pass" if not extra else "warn",
                   "detail": f"text uses theme fonts ({th.get('major_font')}/{th.get('minor_font')})" if not extra else
                   f"explicit fonts not in theme: {list(extra)[:5]} (from starting deck or added)"})
    # notes / sources / numbers / text fit
    src = _source_text()
    srcn = norm(src)
    srcl = norm_loose(src)
    no_notes, no_src, unq, unnum, fitw, kept_no_notes = [], [], [], [], [], []
    for r in records:
        if r.get("kept"):
            if not str(r.get("notes") or "").strip():
                kept_no_notes.append(r["slide"])
            continue
        notes = str(r.get("notes") or "")
        if len(notes.split()) < 12 and len(re.findall(r"[㐀-鿿]", notes)) < 25:
            no_notes.append(r["slide"])
        srcs = r.get("sources") or []
        if r["role"].lower() not in ("title", "cover", "closing", "questions", "thanks", "end", "agenda", "outline") and not srcs:
            no_src.append(r["slide"])
        for s in srcs:
            q = s.get("quote") if isinstance(s, dict) else None
            if q:
                ok = norm(q) in srcn or norm_loose(q) in srcl
                s["verified"] = bool(ok)
                if not ok:
                    unq.append((r["slide"], q[:60]))
        text = " ".join([str(r.get("title", ""))] + list(r.get("bullets", [])))
        for v in r.get("visuals", []):
            pass
        nums = numbers_in(text) + _visual_numbers(plan["slides"][r["slide"] - 1] if r["slide"] - 1 < len(plan["slides"]) else {})
        derived = " ".join(str(x) for x in (plan["slides"][r["slide"] - 1].get("derived") or [])) \
            if r["slide"] - 1 < len(plan["slides"]) else ""
        bad = sorted({x for x in nums if not number_in_source(x, srcn) and x not in derived})
        if bad:
            unnum.append((r["slide"], bad[:8]))
            r["unverified_numbers"] = bad
        if r["warnings"]:
            fitw.append((r["slide"], r["warnings"]))
    checks.append({"check": "speaker_notes", "result": "pass" if not no_notes else "fail",
                   "detail": ("every new/edited slide has speaker notes" + (f" (preserved slides {kept_no_notes} have none in the starting deck)" if kept_no_notes else "")) if not no_notes else f"missing/short notes on {no_notes}"})
    if kept_no_notes:
        checks.append({"check": "kept_slides_notes", "result": "info",
                       "detail": f"preserved slides {kept_no_notes} had no notes in the starting deck; left untouched by rule"})
    checks.append({"check": "per_slide_source_locators", "result": "pass" if not no_src else "fail",
                   "detail": "every content slide cites at least one locator" if not no_src else f"no sources on {no_src}"})
    checks.append({"check": "quotes_verbatim_in_source", "result": "pass" if not unq else "fail",
                   "detail": "all evidence quotes found verbatim (normalised) in the source text" if not unq else
                   f"quotes not found: {unq[:6]}"})
    checks.append({"check": "numbers_traceable", "result": "pass" if not unnum else "warn",
                   "detail": "every number on slides/charts/tables occurs in the source" if not unnum else
                   f"numbers not found verbatim in source (fix, or list in the slide's 'derived' with the formula): {unnum[:8]}"})
    checks.append({"check": "text_fit_and_density", "result": "pass" if not fitw else "warn",
                   "detail": f"all text fits its box at >= {rules['body_min']:g} pt; <= {rules['max_bullets']} bullets" if not fitw else
                   f"{fitw[:6]}"})
    # timing
    dur = it.get("duration_minutes")
    secs = [r.get("seconds") for r in records if isinstance(r.get("seconds"), (int, float))]
    try:
        dur_s = float(re.findall(r"[\d.]+", str(dur))[0]) * 60 if dur is not None else None
    except Exception:
        dur_s = None
    if dur_s and secs:
        tot = sum(secs)
        ok = abs(tot - dur_s) <= 0.15 * dur_s
        checks.append({"check": "timing", "result": "pass" if ok else "warn",
                       "detail": f"planned {tot:.0f} s vs {dur_s:.0f} s slot ({len(secs)}/{len(records)} slides timed)"})
    lang = str(it.get("language") or "")
    if lang.lower().startswith("zh") or "chinese" in lang.lower() or "中文" in lang:
        nz = [r["slide"] for r in records if not r.get("kept") and not has_cjk(" ".join([r["title"]] + r["bullets"]))]
        checks.append({"check": "language", "result": "pass" if not nz else "fail",
                       "detail": "slide text in Chinese" if not nz else f"slides without Chinese text: {nz}"})
    vis_err = [(r["slide"], v.get("error")) for r in records for v in r["visuals"] if v.get("error")]
    checks.append({"check": "visuals_inserted", "result": "pass" if not vis_err else "fail",
                   "detail": f"{sum(len(r['visuals']) for r in records)} visual(s), aspect ratio kept, inside content area"
                   if not vis_err else f"errors: {vis_err}"})
    return checks


def _visual_numbers(spec):
    out = []
    ch = spec.get("chart")
    if isinstance(ch, dict):
        for s in ch.get("series", []):
            for v in s.get("values", []) or []:
                if v is not None:
                    out.append(_fmt(v))
    tb = spec.get("table")
    if isinstance(tb, dict):
        for row in tb.get("rows", []):
            for c in row:
                out.extend(numbers_in(str(c)))
    return out


def _fmt(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def finalize_records(it, plan, rules, records, info, checks, exceptions, dropped, vn, edit, boxes, t0):
    out_pptx = opath("presentation.pptx")
    # previous version diff
    changes = []
    prev = None
    if vn > 1:
        try:
            prev = ooxml.read_pptx(opath("versions", f"presentation_v{vn - 1}.pptx"))
        except Exception:
            prev = None
    for s in info["slides"]:
        if prev and s["n"] <= len(prev["slides"]):
            ps = prev["slides"][s["n"] - 1]
            if ps["hash"] != s["hash"]:
                d = []
                if ps["title"] != s["title"]:
                    d.append(f"title: '{ps['title'][:50]}' -> '{s['title'][:50]}'")
                if ps["body"] != s["body"]:
                    d.append(f"body {len(ps['body'])}->{len(s['body'])} paragraphs")
                if ps["notes"] != s["notes"]:
                    d.append("notes changed")
                if (ps["pictures"], ps["charts"], ps["tables"]) != (s["pictures"], s["charts"], s["tables"]):
                    d.append("visuals changed")
                changes.append(f"slide {s['n']}: " + ("; ".join(d) or "formatting/geometry changed"))
        elif prev:
            changes.append(f"slide {s['n']}: added")
    if prev and len(prev["slides"]) > len(info["slides"]):
        changes.append(f"slides {len(info['slides']) + 1}-{len(prev['slides'])}: removed")
    # export
    write_changelog(it, records, checks, dropped, vn, edit, changes,
                    os.path.relpath(it.get("starting_deck_path") if edit else (it.get("template_path") or ""), IN))
    st = render.start_export(out_pptx)
    write_outputs(it, plan, rules, records, info, checks, exceptions, dropped, vn, edit, changes, None, t0)
    dump_json({"boxes": boxes, "titles": [s["title"] for s in info["slides"]], "size": info["slide_size_emu"],
               "theme_fonts": [info["theme"].get("major_font"), info["theme"].get("minor_font"),
                               info["theme"].get("ea_major_font")], "vn": vn, "changes": changes},
              wpath("render_ctx.json"))
    dump_json({"plan": plan, "rules": rules, "records": records, "checks": checks, "exceptions": exceptions,
               "dropped": dropped, "edit": edit}, wpath("build_state.json"))
    return finish_export(max_wait=max(5, 45 - (time.time() - t0)))


def finish_export(max_wait=40):
    it = load_json(wpath("intake.json"))
    bs = load_json(wpath("build_state.json"))
    ctx = load_json(wpath("render_ctx.json"))
    st = render.wait_export(max_wait)
    checks = [c for c in bs["checks"] if not c["check"].startswith(("render_", "export_"))]
    exceptions = [e for e in bs["exceptions"] if e.get("type") != "export_failed"]
    info = ooxml.read_pptx(opath("presentation.pptx"))
    export = None
    if st["state"] == "done":
        pdf = opath("presentation.pdf")
        shutil.copy(st["pdf"], pdf)
        rc, per, fonts, subst = render.render_checks(pdf, ctx["boxes"], ctx["titles"], ctx["size"], ctx["theme_fonts"])
        checks += rc
        pngs = render.previews(pdf, len(ctx["titles"]))
        export = {"pdf": "/app/output/presentation.pdf", "pdf_sha256": sha256(pdf), "pages": len(ctx["titles"]),
                  "renderer": f"LibreOffice headless ({os.path.basename(st.get('soffice', 'soffice'))}), "
                              f"{st.get('seconds')} s",
                  "png_previews": [os.path.relpath(p, OUT) for p in pngs], "pdf_fonts": fonts[:12],
                  "font_substitutions": subst, "render_per_slide": per}
        if subst:
            exceptions.append({"type": "font_missing_in_renderer", "detail": f"{subst} not installed where the PDF "
                               "was rendered; LibreOffice substituted a fallback font", "handling":
                               "PPTX keeps the template fonts (correct on machines that have them); PDF metrics may differ slightly"})
    elif st["state"] == "running":
        checks.append({"check": "export_pdf", "result": "pending", "detail": "LibreOffice still converting: run "
                       "`python3 /skills/weekly-skill/scripts/deck.py finalize`"})
    elif st["state"] == "no_renderer":
        checks.append({"check": "export_pdf", "result": "fail", "detail": "no LibreOffice/soffice found: PDF export impossible here"})
        exceptions.append({"type": "export_failed", "detail": "no renderer (soffice) in this environment",
                           "handling": "PPTX delivered and checked structurally; PDF/PNG previews missing"})
    else:
        checks.append({"check": "export_pdf", "result": "fail", "detail": f"export {st['state']}: {st.get('log', '')[-300:]}"})
        exceptions.append({"type": "export_failed", "detail": f"LibreOffice export {st['state']}",
                           "handling": "PPTX delivered; retry with deck.py finalize or report"})
    write_outputs(it, bs["plan"], bs["rules"], bs["records"], info, checks, exceptions, bs["dropped"], ctx["vn"],
                  bs["edit"], ctx["changes"], export, None)
    fails = [c for c in checks if c["result"] in ("fail",)]
    warns = [c for c in checks if c["result"] in ("warn", "pending")]
    lines = [f"v{ctx['vn']} built: {len(info['slides'])} slides; export={st['state']}"]
    for r in bs["records"]:
        flag = ""
        if r.get("warnings"):
            flag += " WARN:" + "; ".join(r["warnings"])
        if r.get("unverified_numbers"):
            flag += f" UNVERIFIED NUMBERS:{r['unverified_numbers']}"
        bad_q = [s.get("quote", "")[:40] for s in r.get("sources", []) if isinstance(s, dict) and s.get("verified") is False]
        if bad_q:
            flag += f" QUOTE NOT FOUND:{bad_q}"
        lines.append(f"  s{r['slide']} [{r.get('layout')}] {r['role']}: {str(r['title'])[:60]}"
                     f" ({len(r['bullets'])}b, {len(r['visuals'])}v, body {r.get('body_pt', '-')}pt){flag}")
    for c in fails + warns:
        lines.append(f"  {c['result'].upper()} {c['check']}: {c['detail'][:300]}")
    lines.append("result.json status=" + load_json(opath("result.json"))["status"])
    return "\n".join(lines)


def write_outputs(it, plan, rules, records, info, checks, exceptions, dropped, vn, edit, changes, export, t0):
    out_pptx = opath("presentation.pptx")
    content_map = []
    for r in records:
        content_map.append({
            "slide": r["slide"], "role": r["role"], "claim_title": r["title"], "bullets": r["bullets"],
            "visuals": r["visuals"], "sources": r.get("sources", []), "seconds": r.get("seconds"),
            "speaker_notes": r.get("notes", ""), "layout": r.get("layout"), "change": r.get("change"),
            "unverified_numbers": r.get("unverified_numbers", []), "warnings": r.get("warnings", [])})
    fails = [c for c in checks if c["result"] == "fail"]
    pending = [c for c in checks if c["result"] == "pending"]
    if export and not fails:
        status = "complete"
    elif export or pending:
        status = "partial" if fails else ("complete_pending_export" if pending else "partial")
    else:
        status = "partial"
    res = {k: None for k in it["output_contract"]}
    res.update({
        "case_id": it["case_id"],
        "status": status,
        "editable_source": {"path": "/app/output/presentation.pptx", "sha256": sha256(out_pptx),
                            "slides": len(info["slides"]), "mode": "edit" if edit else (plan.get("mode") or it.get("mode")),
                            "base": os.path.relpath(it.get("starting_deck_path") if edit else (it.get("template_path") or ""), IN)
                            if (it.get("template_path") or it.get("starting_deck_path")) else "python-pptx default",
                            "template_fonts": {k: info["theme"].get(k) for k in ("major_font", "minor_font", "ea_major_font")},
                            "slide_size": info["aspect"], "layouts_used": sorted({r.get("layout") or "" for r in records}),
                            "removed": dropped, "version": f"v{vn}", "versions_dir": "/app/output/versions/",
                            "plan": "/app/output/plan.md", "notes": "speaker notes embedded in the PPTX notes pages"},
        "export_artifact": export or {"pdf": None, "state": "pending or failed; see compliance_checks"},
        "content_map": content_map,
        "compliance_checks": checks,
        "exceptions": exceptions,
        "storyline": plan.get("storyline"),
        "audience": it.get("audience"), "duration_minutes": it.get("duration_minutes"),
        "uncertainty": plan.get("uncertainty") or [],
        "change_log": "/app/output/CHANGELOG.md",
        "records": {"claim_source_map": "/app/output/claim_source_map.csv", "plan": "/app/output/plan.md",
                    "speaker_notes": "/app/output/speaker_notes.md", "check_report": "/app/output/check_report.json",
                    "previews": "/app/output/previews/"},
        "generator": SKILL_VERSION + " (python-pptx on the supplied template; LibreOffice export)",
    })
    for k in it["output_contract"]:
        if res.get(k) is None and k in (plan.get("result_fields") or {}):
            res[k] = plan["result_fields"][k]
    # contract fields under another name point at the record that holds them; a field with no record stays null
    for pat, val in (("(^|_)(change|version|revision|edit)s?(_|$)|(^|_)change_?log", {"file": res["change_log"], "slide_changes": [
                         {"slide": r["slide"], "change": r["change"]} for r in records if r.get("change")]}),
                     ("uncertain", res["uncertainty"]), ("(^|_)(evidence|trace|citation|source_map)", {
                         "file": res["records"]["claim_source_map"], "see": "content_map[].sources"}),
                     ("speaker|presenter|lecture|talk_script|slide_notes|^notes?$|^script$", {"file": res["records"]["speaker_notes"], "see": "content_map[].speaker_notes"}),
                     ("outline|storyline|slide_plan", {"file": res["records"]["plan"], "storyline": res["storyline"]})):
        for k in it["output_contract"]:
            if res.get(k) is None and re.search(pat, k, re.I):
                res[k] = val
    dump_json(res, opath("result.json"))
    dump_json({"checks": checks, "exceptions": exceptions}, opath("check_report.json"))
    with open(opath("claim_source_map.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["slide", "role", "claim_title", "locator", "evidence_quote", "quote_verified", "visual"])
        for r in records:
            vis = "; ".join(f"{v.get('kind')}:{v.get('ref') or v.get('source') or ''}" for v in r["visuals"])
            for s in (r.get("sources") or [{}]):
                s = s if isinstance(s, dict) else {"loc": str(s)}
                w.writerow([r["slide"], r["role"], r["title"], s.get("loc", ""), s.get("quote", ""),
                            s.get("verified", ""), vis])
    with open(opath("plan.md"), "w", encoding="utf-8") as f:
        sl = plan.get("storyline") or {}
        f.write(f"# Slide plan ({it['case_id']}, v{vn})\n\nAudience: {it.get('audience')}; duration: "
                f"{it.get('duration_minutes')} min; slides: {len(records)}; mode: {'edit' if edit else plan.get('mode') or it.get('mode')}\n\n")
        if sl:
            f.write("## Storyline\n\n" + "\n".join(f"- **{k}**: {v}" for k, v in sl.items()) + "\n\n")
        f.write("## Slides\n\n| # | role | claim (title) | visual | sources | s |\n|---|---|---|---|---|---|\n")
        for r in records:
            vis = ", ".join(f"{v.get('kind')} {v.get('ref') or v.get('source') or ''}" for v in r["visuals"])
            locs = "; ".join((s.get("loc", "") if isinstance(s, dict) else str(s)) for s in r.get("sources") or [])
            f.write(f"| {r['slide']} | {r['role']} | {str(r['title']).replace('|', '/')} | {vis} | {locs} | {r.get('seconds') or ''} |\n")
    with open(opath("speaker_notes.md"), "w", encoding="utf-8") as f:
        for r in records:
            f.write(f"## Slide {r['slide']}: {r['title']}\n\n{r.get('notes', '')}\n\n")


def write_changelog(it, records, checks, dropped, vn, edit, changes, base):
    with open(opath("CHANGELOG.md"), "a", encoding="utf-8") as f:
        if True:
            f.write(f"\n## v{vn} ({datetime.datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC)\n\n")
            f.write(f"- built from plan_v{vn}.json on {base}; copy: versions/presentation_v{vn}.pptx "
                    "(roll back by copying it over presentation.pptx)\n")
            if dropped:
                f.write(f"- removed: {', '.join(dropped)}\n")
            for r in records:
                if r.get("change") and (edit or vn == 1):
                    f.write(f"- slide {r['slide']}: {r['change']}\n")
                    if r.get("before"):
                        bt = r["before"]
                        f.write(f"  - before: title '{bt['title']}'; body: {' | '.join(bt['body'])[:400]}\n")
                        f.write(f"  - after: title '{r['title']}'; body: {' | '.join(r['bullets'])[:400]}\n")
            for c in changes:
                f.write(f"- diff vs v{vn - 1}: {c}\n")
            failed = [c['check'] for c in checks if c['result'] == 'fail']
            f.write(f"- build-time checks failing: {failed or 'none'}\n")
