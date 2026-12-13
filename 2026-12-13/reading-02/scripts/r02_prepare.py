#!/usr/bin/env python3
"""Step 1 of the figure/table reading workflow: inventory the case, read every supplied image with pixel tools,
parse every literal table verbatim, and write an honest DRAFT result.json immediately.

Usage: python3 r02_prepare.py [--input /input] [--work /app/work] [--out /app/output]
Runtime: < 40 s for one image + tables (Tesseract OCR dominates). Prints a compact summary (< 4 KB).
Writes:
  OUT/result.json                       draft with every output_contract key + case_id (status 'partial' until finalize)
  OUT/figures/<image-stem>/...          figure_analysis.json, figure_digest.md, overlay.png, panel crops, series/marker CSVs
  OUT/tables/<paragraph_id>.csv/.json   verbatim cells + parsed numbers/units/uncertainty per table
  WORK/prep.json                        everything above in one file (input for r02_finalize.py)
  WORK/interpretation.template.json     the only file the agent has to fill (copy to WORK/interpretation.json)
"""
import argparse, csv, glob, hashlib, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tablelib as T  # noqa: E402
from native_tables import native_table_items
from urllib.parse import quote

CJK = re.compile(r"[一-鿿]")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_json(p):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception as e:  # malformed file: report, do not crash
        return {"_load_error": f"{type(e).__name__}: {e}"}


def find_file(root, rel):
    cand = [os.path.join(root, rel), os.path.join(root, os.path.basename(rel))]
    cand += glob.glob(os.path.join(root, "**", os.path.basename(rel)), recursive=True)
    for c in cand:
        if os.path.isfile(c):
            return c
    return None


def fig_number(name):
    m = re.search(r"fig(?:ure)?[\s_\-]*0*(\d+)", name, re.I)
    return m.group(1) if m else None


def short(s, n=240):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n - 3] + "..."


def first_sentence(s):
    s = " ".join((s or "").split())
    m = re.match(r"(.{20,300}?[\.。])(\s|$)", s)
    return m.group(1) if m else s[:300]


def round_res(v, res, scale=None):
    """Round a pixel reading to its resolution (log axes: 3 significant digits)."""
    import math
    if v is None:
        return "-"
    if scale == "log10" or not res or res <= 0:
        return f"{v:.3g}"
    d = max(0, min(6, -int(math.floor(math.log10(res)))))
    return f"{v:.{d}f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input"); ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.work, exist_ok=True); os.makedirs(a.out, exist_ok=True)
    checks, uncert, claims, log = [], [], [], []

    def check(name, ok, detail=""):
        checks.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})

    # ---------------------------------------------------------------- case + contract
    case_path = find_file(a.input, "case.json")
    case = load_json(case_path) if case_path else {"_load_error": "case.json not found"}
    case_id = case.get("case_id", "UNKNOWN")
    contract = case.get("output_contract") or {"case_id": "", "status": "", "result": "", "claims": "", "uncertainties": ""}
    zh = bool(CJK.search(json.dumps(case.get("task_instruction", ""), ensure_ascii=False)))
    L = (lambda z, e: z) if zh else (lambda z, e: e)
    check("case.json loaded", "_load_error" not in case, case_path or "missing")
    scope = case.get("organizer_supplied_scope") or {}
    sp = find_file(a.input, "organizer-supplied-scope.json")
    if sp:
        s2 = load_json(sp)
        if isinstance(s2, dict) and "_load_error" not in s2:
            scope = {**s2, **scope} if scope else s2
    req_images = scope.get("required_actual_image_files") or []
    req_tables = scope.get("required_literal_source_table_ids") or []

    # ---------------------------------------------------------------- material
    mats = [p for p in glob.glob(os.path.join(a.input, "**", "*.json"), recursive=True)
            if os.path.basename(p) not in ("case.json", "organizer-supplied-scope.json")]
    items, mat_files = [], []
    for p in sorted(mats, key=lambda p: (os.path.basename(p) != "material.json", p)):
        its = T.find_items(load_json(p))
        if its:
            for it in its:
                it["file"] = os.path.relpath(p, a.input)
            items += its; mat_files.append(os.path.relpath(p, a.input))
    pdfs = glob.glob(os.path.join(a.input, "**", "*.pdf"), recursive=True)
    if not items and pdfs:  # fallback: page-level items from the PDF text layer
        for pdf in pdfs:
            try:
                txt = subprocess.run(["pdftotext", "-layout", pdf, "-"], capture_output=True, text=True, timeout=40).stdout
            except Exception:
                txt = ""
            pages = [pg for pg in txt.split("\f")]
            if sum(len(pg.strip()) for pg in pages) < 50:  # scanned PDF without a text layer: OCR up to 8 pages
                log.append(f"{os.path.basename(pdf)} has no text layer; OCR fallback (pdftoppm 200 dpi + tesseract, <= 8 pages)")
                pages = []
                tmpd = os.path.join(a.work, "pdf_ocr"); os.makedirs(tmpd, exist_ok=True)
                try:
                    subprocess.run(["pdftoppm", "-r", "200", "-l", "8", "-png", pdf, os.path.join(tmpd, "p")], timeout=25, check=False)
                    for png in sorted(glob.glob(os.path.join(tmpd, "p*.png"))):
                        if time.time() - t0 > 35:
                            log.append("OCR fallback stopped at 35 s; remaining pages not read"); break
                        o = subprocess.run(["tesseract", png, "stdout", "--psm", "3"], capture_output=True, text=True, timeout=20).stdout
                        pages.append(o)
                except Exception as e:
                    log.append(f"OCR fallback failed: {type(e).__name__}")
                uncert.append({"item": os.path.basename(pdf), "type": "needs_human_review", "reason": L(
                    "PDF 无文字层，文本由 OCR 得到，引文可能有识别错误", "PDF has no text layer; text comes from OCR and may contain recognition errors")})
            for i, page in enumerate(pages, 1):
                if page.strip():
                    items.append({"paragraph_id": f"{os.path.basename(pdf)}#page{i}", "text": page, "record": {}, "type": "pdf-page",
                                  "file": os.path.relpath(pdf, a.input)})
        mat_files += [os.path.relpath(p, a.input) for p in pdfs]
    native, issues = native_table_items(a.input, {it["paragraph_id"] for it in items})
    items.extend(native)
    mat_files.extend(it["file"] for it in native)
    uncert.extend({"item": "native source table", "type": "needs_human_review", "reason": message} for message in issues)
    check("material items found", bool(items), f"{len(items)} items from {mat_files}")
    by_id = {it["paragraph_id"]: it for it in items}
    figcaps = {}
    for it in items:
        m = T.FIG_RE.match(it["text"] or "")
        if m or "figure" in it["type"].lower() or "caption" in it["type"].lower():
            lab = (m.group(1) if m else (it["record"].get("label") or "")).strip()
            num = re.search(r"(S?\d+)", lab)
            if num:
                figcaps.setdefault(num.group(1), it)

    # ---------------------------------------------------------------- images
    figures = []
    for spec in req_images or [{"file": os.path.relpath(p, a.input)} for p in sorted(glob.glob(os.path.join(a.input, "**", "*.png"), recursive=True))]:
        rel = spec.get("file") if isinstance(spec, dict) else str(spec)
        path = find_file(a.input, rel)
        fig = {"file": rel, "found": bool(path), "sha256_expected": spec.get("sha256") if isinstance(spec, dict) else None}
        if not path:
            check(f"image {rel} present", False, "listed in scope but not found under input")
            uncert.append({"item": rel, "type": "input_error", "reason": L("清单内图片文件缺失，无法解析", "listed image file is missing")})
            figures.append(fig); continue
        fig["sha256_actual"] = sha256(path)
        fig["sha256_match"] = (fig["sha256_expected"] == fig["sha256_actual"]) if fig["sha256_expected"] else None
        check(f"image {rel} sha256", fig["sha256_match"] is not False, f"expected {str(fig['sha256_expected'])[:12]} actual {fig['sha256_actual'][:12]}")
        stem = os.path.splitext(os.path.basename(rel))[0]
        fdir = os.path.join(a.out, "figures", stem)
        try:
            cmd = [sys.executable, os.path.join(HERE, "fig_analyze.py"), path, "--out", fdir, "--id", rel]
            ovp = os.path.join(a.work, "overrides.json")
            if os.path.exists(ovp):  # agent corrections of misread tick labels: {"<image file>": {"P1": {"y": {...}}}}
                ov = load_json(ovp)
                sub = ov.get(rel) or ov.get(os.path.basename(rel)) if isinstance(ov, dict) else None
                if sub:
                    json.dump(sub, open(os.path.join(a.work, f"override_{stem}.json"), "w"))
                    cmd += ["--override", os.path.join(a.work, f"override_{stem}.json")]
                    log.append(f"pixel analysis of {rel} re-run with agent overrides: {json.dumps(sub)[:300]}")
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
            fa = load_json(os.path.join(fdir, "figure_analysis.json"))
            fig["analysis_ok"] = "_load_error" not in fa
            if not fig["analysis_ok"]:
                fig["analysis_error"] = (r.stderr or "")[-600:]
        except subprocess.TimeoutExpired:
            fa, fig["analysis_ok"], fig["analysis_error"] = {}, False, "pixel analysis timed out (45 s)"
        check(f"image {rel} pixel analysis", fig.get("analysis_ok", False), fig.get("analysis_error", "")[:200])
        num = fig_number(stem)
        cap = figcaps.get(num) if num else None
        fig["figure_label_guess"] = f"Fig {num}" if num else None
        fig["caption"] = {"paragraph_id": cap["paragraph_id"], "text": cap["text"]} if cap else None
        if not cap:
            uncert.append({"item": rel, "type": "not_reported", "reason": L("材料中未找到与该图片对应的图注", "no caption for this image found in material")})
        fig["body_mentions"] = T.mentions(items, f"Fig {num}") if num else []
        fig["analysis_dir"] = os.path.relpath(fdir, a.out)
        if fa and "_load_error" not in fa:
            fig["pixel_verdict"] = fa.get("verdict"); fig["verdict_basis"] = fa.get("verdict_basis")
            fig["quantitative_fields_applicable"] = fa.get("quantitative_fields_applicable")
            fig["image_size_px"] = [fa["image"]["width"], fa["image"]["height"]]
            fig["ocr_text"] = short(fa["ocr"]["all_text"], 600)
            fig["scale_bars"] = fa.get("scale_bars", [])
            fig["layout"] = fa.get("layout")
            fig["colour_composition"] = fa.get("colour_composition")
            # caption colour words vs pixels (a check a text-only model cannot do itself)
            if cap and fa.get("colour_composition") is not None:
                comp = {c["colour"].split("/")[0]: c for c in fa["colour_composition"]}
                alias = {"grey": "gray", "magenta": "pink", "violet": "purple", "dark": None}
                xc = []
                for wd in sorted(set(re.findall(r"\b(red|green|blue|yellow|orange|purple|violet|pink|magenta|brown|cyan|black|gr[ae]y)\b", cap["text"], re.I))):
                    key = alias.get(wd.lower(), wd.lower())
                    hit = comp.get(key)
                    xc.append({"caption_word": wd, "pixels_found": bool(hit), "fraction_of_image": hit["fraction_of_image"] if hit else 0.0,
                               "where": hit["where"] if hit else None, "bbox_xy_frac": hit["bbox_xy_frac_5_95pct"] if hit else None})
                    claims.append({"kind": "caption_pixel_crosscheck", "statement": L(
                        f"图注提到颜色“{wd}”：像素中{'存在' if hit else '未检出'}该颜色" + (f"（占图像 {hit['fraction_of_image']:.1%}，位于 {hit['where']}）" if hit else ""),
                        f"Caption colour word '{wd}': {'present' if hit else 'not found'} in pixels" + (f" ({hit['fraction_of_image']:.1%} of image, {hit['where']})" if hit else "")),
                        "evidence": f"caption: ...{wd}...; pixel colour composition", "source_id": rel,
                        "location": {"image": rel, "bbox_xy_frac": hit["bbox_xy_frac_5_95pct"] if hit else None, "caption_paragraph_id": cap["paragraph_id"]},
                        "basis": "pixel_measurement", "origin": "r02_prepare"})
                    if not hit:
                        uncert.append({"item": f"{rel} colour '{wd}'", "type": "conflict", "reason": L("图注提到的颜色在像素中未检出（可能为灰度图或配色不同）", "caption colour not found in pixels")})
                fig["caption_colour_crosscheck"] = xc
            fig["panels"] = []
            for p in fa.get("panels", []):
                pp = {"panel_id": p["panel_id"], "frame_px": p["frame_px"], "panel_letter_ocr": p.get("panel_letter_ocr"),
                      "axes": {}, "legend": [{"label": l["label"], "colour": l["colour_group"]} for l in p.get("legend", [])],
                      "series": [], "markers": p.get("markers") or None, "notes": p.get("notes", [])}
                for ax, d in p["axes"].items():
                    if not d.get("present"):
                        pp["axes"][ax] = {"present": False, "note": d.get("note")}
                        uncert.append({"item": f"{rel} {p['panel_id']}.{ax}", "type": "undeterminable",
                                       "reason": d.get("note")})
                        continue
                    cal = d.get("calibration") or {}
                    pp["axes"][ax] = {"present": True, "title_ocr": d.get("title_text_best"), "unit_ocr_guess": d.get("unit_ocr_guess"),
                                      "scale": cal.get("scale"), "scale_decision": cal.get("scale_decision"),
                                      "tick_labels": [l["text"] for l in d.get("tick_labels_ocr", [])],
                                      "visible_range": d.get("visible_range"), "resolution_per_px": d.get("value_per_px_mid"),
                                      "calibration_residual_frac": cal.get("max_residual_frac"), "rejected_labels": cal.get("dropped"),
                                      "calibrated": bool(cal), "failure": d.get("calibration_failure"), "warning": d.get("warning")}
                    if not cal:
                        uncert.append({"item": f"{rel} {p['panel_id']}.{ax}", "type": "undeterminable",
                                       "reason": L("刻度标签不足，无法像素标定：", "axis not calibrated: ") + str(d.get("calibration_failure"))})
                    if not d.get("unit_ocr_guess"):
                        uncert.append({"item": f"{rel} {p['panel_id']}.{ax} unit", "type": "not_reported",
                                       "reason": L("轴标题中未识别到单位（不等同于无量纲），需结合图注/正文", "no unit read in axis title (not the same as dimensionless)")})
                pp["colour_summary"] = p.get("colour_summary", [])
                for s in p.get("series", [])[:12]:
                    pp["series"].append({k: s.get(k) for k in ("series_id", "colour_group", "legend_label_by_colour", "label_near_end",
                                                           "x_px_span", "csv", "start", "end", "extrema", "reliability", "y_at_x_tick_labels")})
                pp["bars"] = p.get("bars", [])
                # one flat, editable data table per figure: bar tops, error-bar ends, curve readings at labelled x ticks
                dp_rows = []
                for b in pp["bars"]:
                    lab = "/".join(b.get("legend_label_by_colour") or []) or (f"category '{b['category_label_ocr']}' (OCR under bar)" if b.get("category_label_ocr") else "unlabelled (map via category axis text)")
                    dp_rows.append([p["panel_id"], "bar", b["colour_group"], lab, b.get("x_centre", ""), b.get("value_at_top", ""), b.get("value_err", ""),
                                    (b.get("error_bar") or {}).get("lower_end", ""), (b.get("error_bar") or {}).get("upper_end", ""), f"bar x_px {b['x_px_span']} top_px {b['top_px']}"])
                    if b.get("value_at_top") is not None:
                        eb = b.get("error_bar") or {}
                        claims.append({"kind": "data_point", "statement": L(
                            f"{rel} {p['panel_id']} 柱（{b['colour_group']}，图例 {lab}）顶端约 {b['value_at_top']:.4g}±{b['value_err']:.2g}" + (f"，误差线约 {eb['lower_end']:.4g}–{eb['upper_end']:.4g}（类型图中未标）" if eb.get("upper_end") is not None else "，未检出误差线") + (f"；柱底绘于 {b['value_at_base']:.4g}（非零基线）" if abs(b.get('value_at_base') or 0) > 0.02 * abs(b['value_at_top'] or 1) else ""),
                            f"{rel} {p['panel_id']} bar ({b['colour_group']}, legend {lab}) top ~{b['value_at_top']:.4g}+/-{b['value_err']:.2g}" + (f", error bar ~{eb['lower_end']:.4g}-{eb['upper_end']:.4g} (type not stated in image)" if eb.get("upper_end") is not None else ", no error bar detected") + (f"; bar base drawn at {b['value_at_base']:.4g} (non-zero baseline)" if abs(b.get('value_at_base') or 0) > 0.02 * abs(b['value_at_top'] or 1) else "")),
                            "evidence": f"pixel bar top_px {b['top_px']} on calibrated y axis", "source_id": rel,
                            "location": {"image": rel, "panel": p["panel_id"], "x_px_span": b["x_px_span"], "top_px": b["top_px"]},
                            "basis": "pixel_measurement", "origin": "r02_prepare"})
                matched = any(s.get("legend_label_by_colour") for s in p.get("series", [])) or bool(pp["bars"])
                for s in p.get("series", [])[:12]:
                    lab = "/".join(s.get("legend_label_by_colour") or []) or "unmatched"
                    if matched and lab == "unmatched" and s["colour_group"] == "dark":
                        continue  # dark edge/outline traces of coloured curves; still listed in the digest
                    for r in s.get("y_at_x_tick_labels") or []:
                        dp_rows.append([p["panel_id"], "curve@x_tick", s["colour_group"], lab, r["x"], r["y"], r["y_err"], "", "", f"{s['series_id']} px ({r['x_px']},{r['y_px']})"])
                if dp_rows:
                    dpath = os.path.join(a.out, fig["analysis_dir"], "data_points.csv")
                    with open(dpath, "w", newline="", encoding="utf-8") as fh:
                        w = csv.writer(fh); w.writerow(["panel", "object", "colour_group", "legend_label", "x", "y", "y_err", "err_bar_low", "err_bar_high", "pixel_location"])
                        w.writerows(dp_rows)
                    fig.setdefault("data_points_csv", []).append(os.path.relpath(dpath, a.out))
                fig["panels"].append(pp)
            if fa.get("warnings"):
                for w in fa["warnings"]:
                    uncert.append({"item": rel, "type": "needs_human_review", "reason": w})
            # auto claims: image type + caption
            claims.append({"kind": "figure_type", "statement": L(f"像素分析判定该图为：{fa.get('verdict')}", f"Pixel analysis classifies the image as: {fa.get('verdict')}"),
                           "evidence": fa.get("verdict_basis"), "source_id": rel, "location": {"image": rel, "region": "whole image"},
                           "basis": "pixel_measurement", "origin": "r02_prepare"})
        if cap:
            claims.append({"kind": "caption_fact", "statement": L(f"该图对应 {fig['figure_label_guess']} 图注", f"The image corresponds to the {fig['figure_label_guess']} caption"),
                           "evidence": first_sentence(cap["text"]), "source_id": cap["paragraph_id"],
                           "location": {"paragraph_id": cap["paragraph_id"]}, "basis": "direct_text", "origin": "r02_prepare"})
        figures.append(fig)
    for f in figures:
        for p in f.get("panels", []):
            for ax, d in p["axes"].items():
                if d.get("calibrated"):
                    claims.append({"kind": "axis_reading", "statement": L(
                        f"{f['file']} {p['panel_id']} {ax}轴：{d['scale']} 刻度，可见范围约 {round_res(d['visible_range'][0], d['resolution_per_px'], d['scale'])}–{round_res(d['visible_range'][1], d['resolution_per_px'], d['scale'])}，"
                        f"刻度标签 {d['tick_labels']}，标题OCR“{d['title_ocr']}”", f"{f['file']} {p['panel_id']} {ax} axis: {d['scale']}, visible range "
                        f"~{round_res(d['visible_range'][0], d['resolution_per_px'], d['scale'])}-{round_res(d['visible_range'][1], d['resolution_per_px'], d['scale'])}, tick labels {d['tick_labels']}, title OCR '{d['title_ocr']}'"),
                        "evidence": f"tick labels OCR {d['tick_labels']}; fit residual {d['calibration_residual_frac']}; {d['scale_decision']}",
                        "source_id": f["file"], "location": {"image": f["file"], "panel": p["panel_id"], "frame_px": p["frame_px"], "axis": ax},
                        "basis": "pixel_measurement", "origin": "r02_prepare"})

    # ---------------------------------------------------------------- tables
    tables = []
    detected = [it["paragraph_id"] for it in items if T.LABEL_RE.match(it["text"] or "") or "table" in it["type"].lower()]
    want = list(dict.fromkeys((req_tables or detected) + [it["paragraph_id"] for it in native]))
    tdir = os.path.join(a.out, "tables"); os.makedirs(tdir, exist_ok=True)
    for pid in want:
        it = by_id.get(pid)
        if not it:
            check(f"table {pid} present", False, "listed id not found in material")
            uncert.append({"item": pid, "type": "input_error", "reason": L("清单内表格段落缺失", "listed table paragraph missing")})
            continue
        t = T.parse_table(it)
        t["file"] = it.get("file")
        if it.get("record", {}).get("source_lines"):
            t["source_row_lines"] = it["record"]["source_lines"]
        filename_id = quote(str(pid), safe="")

        if t["structure_confidence"] == "none":
            uncert.append({"item": pid, "type": "needs_human_review", "reason": t["notes"][0]})
        with open(os.path.join(tdir, f"{filename_id}.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh); w.writerow(t["header"]); w.writerows(t["rows"])
        t["csv"] = f"tables/{filename_id}.csv"
        t["text_mentions"] = T.mentions(items, t["label"]) if t["label"] else []
        t["percent_crosschecks"] = []
        for mnt in t["text_mentions"]:
            for pc in T.percent_crosscheck(by_id[mnt["paragraph_id"]]["text"], t):
                pc["paragraph_id"] = mnt["paragraph_id"]; t["percent_crosschecks"].append(pc)
        units_missing = [c["header_verbatim"] for c in t["columns"][1:] if not c["unit"] and not T.is_statistic_column(c["header_verbatim"])]
        if units_missing and not any(r.get("row_unit") for r in t["parsed_rows"]):
            uncert.append({"item": f"{pid} ({t['label']})", "type": "not_reported", "reason": L(
                f"以下列在表头和行标签中均未给出单位：{units_missing}；不按无量纲处理", f"no unit stated for columns {units_missing}; not treated as dimensionless")})
        for an in t.get("anomalies", []):
            uncert.append({"item": f"{pid} ({t['label']}) column '{an['column']}'", "type": "conflict", "reason": an["detail"]})
        for r in t["parsed_rows"]:
            for c in r["cells"]:
                if c.get("flag") == "probable_lost_superscript":
                    uncert.append({"item": f"{pid} row {r['row_index']} '{c['raw']}'", "type": "needs_human_review", "reason": c["note"]})
        json.dump(t, open(os.path.join(tdir, f"{filename_id}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        tables.append(t)
        check(f"table {pid} parsed", t["structure_confidence"] != "none" and t["n_rows"] > 0,
              f"{t['label']} {t['format']} {t['n_rows']}x{t['n_cols']}")
        claims.append({"kind": "table_structure", "statement": L(
            f"{t['label'] or pid}（{short(t['caption'], 80)}）：{t['n_rows']} 行 × {t['n_cols']} 列，表头 {t['header']}",
            f"{t['label'] or pid} ({short(t['caption'], 80)}): {t['n_rows']} rows x {t['n_cols']} columns, header {t['header']}"),
            "evidence": " | ".join(c for hr in (t.get("header_rows") or [t["header"]]) for c in hr if c.strip()), "source_id": pid, "location": {"paragraph_id": pid, "table": t["label"], "part": "header"},
            "basis": "direct_text", "origin": "r02_prepare"})
        for r in t["parsed_rows"]:
            cells = [c["raw"] for c in r["cells"]]
            if r.get("is_group_header") or not any(cells[1:]):
                continue
            claims.append({"kind": "table_value", "statement": L(
                f"{t['label']} " + (f"[{r['group']}] " if r.get("group") else "") + f"行“{r['row_label_effective']}”" + ("（续行，行名沿用上一行）" if r.get("row_label_inherited") else "") + "：" + "；".join(f"{c['column']} = {c['raw']}" for c in r["cells"][1:] if c["raw"]),
                f"{t['label']} " + (f"[{r['group']}] " if r.get("group") else "") + f"row '{r['row_label_effective']}'" + (" (continuation row, label inherited)" if r.get("row_label_inherited") else "") + ": " + "; ".join(f"{c['column']} = {c['raw']}" for c in r["cells"][1:] if c["raw"])),
                "evidence": " | ".join(cells), "source_id": pid,
                "location": {"paragraph_id": pid, "table": t["label"], "row_index": r["row_index"], "row_label": r["row_label"], "group": r.get("group")},
                "basis": "direct_text", "origin": "r02_prepare"})
    extra = [d for d in detected if d not in want]
    if req_tables and extra:
        log.append(f"tables present in material but not in the required list (not parsed as mandatory): {extra}")
    check("all required tables parsed", all(any(t["paragraph_id"] == p and t["n_rows"] > 0 for t in tables) for p in want),
          f"{len(tables)}/{len(want)}")

    # ---------------------------------------------------------------- unprovided figures (gaps, never reconstructed)
    supplied = {fig_number(os.path.basename(f["file"])) for f in figures}
    gaps = []
    for num, it in sorted(figcaps.items(), key=lambda kv: int(re.sub(r"\D", "", kv[0]) or 0)):
        if num not in supplied:
            gaps.append({"figure": f"Fig {num}", "caption_paragraph_id": it["paragraph_id"], "caption_excerpt": short(it["text"], 160),
                         "status": L("仅有图注文字，未提供像素：不读取、不推造其坐标/数据点/误差线", "caption only, pixels not supplied: no axes/points/error bars are read or reconstructed")})
    if gaps:
        uncert.append({"item": ", ".join(g["figure"] for g in gaps), "type": "not_provided", "reason": L(
            "这些图只在材料中以图注出现，组织方未提供图片；按题面不属于必做对象，仅列为缺口", "captions only; images not supplied; listed as gaps by scope")})

    status = "partial"
    result = {
        "task_scope": {"required_images": [f["file"] for f in figures], "required_table_ids": want, "material_files": mat_files,
                       "scope_note": scope.get("task") or scope.get("completion")},
        "figures": figures, "tables": [{k: v for k, v in t.items() if k not in ("rows",)} for t in tables],
        "unprovided_figures": gaps, "checks": checks,
        "reading_path": L("像素/OCR（fig_analyze.py）→ 轴标定（刻度标签稳健拟合，线性/对数判别）→ 序列/图例/标记提取 → 表格逐字解析 → 图注/正文交叉核对 → 结论分级（直接可读/合理推断/无法确定）",
                          "pixels/OCR -> axis calibration (robust tick-label fit, linear/log test) -> series/legend/markers -> verbatim tables -> caption/text cross-check -> graded conclusions"),
        "interpretation": None,
        "run_report": {"tool": "r02-figparse 1.1.0 (r02_prepare)", "prepare_seconds": round(time.time() - t0, 1)},
        "change_log": [{"step": "r02_prepare", "action": "draft written: inventory, pixel analysis, verbatim tables, auto claims", "time_s": round(time.time() - t0, 1)}] + [{"step": "r02_prepare", "action": x} for x in log],
    }
    for i, c in enumerate(claims, 1):
        c["claim_id"] = f"A{i:03d}"
    res = {"case_id": case_id, "status": status, "result": result, "claims": claims, "uncertainties": uncert}
    for k in contract:
        res.setdefault(k, None)
    json.dump(res, open(os.path.join(a.out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"case": case, "contract_keys": list(contract), "zh": zh, "items": [{k: v for k, v in it.items() if k != "record"} for it in items],
               "result": res}, open(os.path.join(a.work, "prep.json"), "w", encoding="utf-8"), ensure_ascii=False)
    tmpl = {
        "_instructions": "Fill and save as interpretation.json; then run r02_finalize.py. Quotes must be copied verbatim from the cited paragraph.",
        "figures": [{"file": f["file"], "what_the_image_shows": "", "panels": [{"panel_id": p["panel_id"], "panel_label_in_caption": "",
                     "x_axis": {"quantity": "", "unit": "", "unit_source": "axis title OCR | caption | body text | not stated"},
                     "y_axis": {"quantity": "", "unit": "", "unit_source": ""}, "series_mapping": [{"series_id": "", "label": "", "basis": ""}]}
                     for p in f.get("panels", [])],
                     "not_applicable": (["axes", "units", "legend", "data points", "error bars", "scale bar"] if not f.get("quantitative_fields_applicable")
                                        else ["<only elements absent from this chart, e.g. error bars, significance marks, scale bar>"]),
                     "extracted_data": f.get("data_points_csv") or []}
                    for f in figures],
        "claims": [{"kind": "trend|comparison|figure_content|table_insight|conflict", "statement": "", "evidence": "verbatim quote <= 40 words",
                    "source_id": "paragraph_id or image file", "location": {}, "basis": "directly_readable|reasonable_inference|undeterminable",
                    "condition": "", "value": None, "unit": "", "uncertainty": ""}],
        "uncertainties": [{"item": "", "type": "not_reported|undeterminable|conflict|needs_human_review", "reason": ""}],
        "summary": "",
    }
    json.dump(tmpl, open(os.path.join(a.work, "interpretation.template.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ---------------------------------------------------------------- compact console summary (< 4 KB)
    out = [f"case {case_id} | lang {'zh' if zh else 'en'} | contract keys {list(contract)} | {round(time.time() - t0, 1)} s"]
    for f in figures:
        out.append(f"IMAGE {f['file']} sha_ok={f.get('sha256_match')} verdict={f.get('pixel_verdict')} quant={f.get('quantitative_fields_applicable')}"
                   f" caption={f['caption']['paragraph_id'] if f.get('caption') else None} mentions={[m['paragraph_id'] for m in f.get('body_mentions', [])][:6]}")
        for p in f.get("panels", []):
            out.append(f"  {p['panel_id']} " + "; ".join(f"{ax}:{d.get('scale') or ('uncalibrated' if d.get('present') else 'ABSENT')} {d.get('tick_labels', '')} unit={d.get('unit_ocr_guess')}"
                                                       for ax, d in p["axes"].items()) + f"; series {len(p['series'])}; legend {len(p['legend'])}")
        if f.get("layout"):
            out.append(f"  layout: " + "; ".join(f"{r['region_id']} {r['region_px']} {r['kind']}" for r in f["layout"]["regions"][:6]))
        if f.get("caption_colour_crosscheck"):
            out.append("  caption colours vs pixels: " + "; ".join(f"{x['caption_word']}={'yes ' + str(x['where']) if x['pixels_found'] else 'NOT FOUND'}" for x in f["caption_colour_crosscheck"]))
        out.append(f"  digest: {f.get('analysis_dir')}/figure_digest.md")
    for t in tables:
        pcs = sum(1 for pc in t["percent_crosschecks"] if pc["candidate_cell_pairs"])
        out.append(f"TABLE {t['paragraph_id']} {t['label']} {t['format']} {t['n_rows']}x{t['n_cols']} units={[c['unit'] for c in t['columns']]}"
                   f" mentions={[m['paragraph_id'] for m in t['text_mentions']][:5]} pct-checks {pcs}/{len(t['percent_crosschecks'])}")
    out.append(f"GAPS (captions only): {[g['figure'] for g in gaps]}")
    fails = [c for c in checks if c["result"] == "FAIL"]
    out.append(f"CHECKS: {len(checks) - len(fails)}/{len(checks)} PASS" + ("; FAIL: " + "; ".join(f"{c['check']} ({c['detail']})" for c in fails) if fails else ""))
    out.append(f"draft {a.out}/result.json written ({len(claims)} auto claims, {len(uncert)} uncertainties). Next: read digest, fill "
               f"{a.work}/interpretation.template.json -> interpretation.json, run r02_finalize.py")
    print("\n".join(out)[:3900])


if __name__ == "__main__":
    main()
