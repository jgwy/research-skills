#!/usr/bin/env python3
"""Analyse one figure image into machine-checkable readings (axes, ticks, calibration, series, legend, markers).

Usage:
  python3 fig_analyze.py IMAGE --out DIR [--id FIG_ID] [--max-samples 25] [--override overrides.json]

Writes into DIR:
  figure_analysis.json   full structured reading (every value has a pixel location and an uncertainty)
  figure_digest.md       compact text digest for a model that cannot see the image (read this, not the PNG)
  overlay.png            detected panels / ticks / tick values / traces / markers drawn on the image (audit)
  panel_<P>.png          crop of each detected panel; series_<P>_<k>.csv; markers_<P>.csv
overrides.json (optional, for corrections after reading the digest):
  {"P1": {"y": {"ticks": [[px, value], ...], "scale": "log10|linear", "reason": "..."}}}
Exit code 0 even when nothing quantitative is found: "no axes detected" is a valid, reportable finding.
"""
import argparse, csv, json, os, re, sys, time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from interval_trends import interval_report
import figlib as F  # noqa: E402

UNIT_HINT = re.compile(r"\(([^()]{1,30})\)|\[([^\[\]]{1,30})\]|\s/\s*([^\s/][^/]{0,20})$")
SCALEBAR_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(nm|µm|μm|um|mm|cm|m|Å|px)\b", re.I)
PANEL_LETTER = re.compile(r"^\(?([A-Ha-h])[\)\.]?$")
VERSION = "r02-figparse 1.1.0"


def unit_from_title(t):
    if not t:
        return None
    ms = list(UNIT_HINT.finditer(t.strip()))
    if not ms:
        return None
    return next(g for g in ms[-1].groups() if g).strip()


def detect_scale_bars(rgb, words):
    h, w, _ = rgb.shape
    lum = F.luminance(rgb)
    found = []
    for name, mask in (("dark", lum < 60), ("light", lum > 235)):
        for ln in F.find_lines(mask, True, min_frac=0.03, min_px=20):
            L = ln["end"] - ln["start"]
            if not (3 <= ln["thickness"] <= 40 and L <= 0.4 * w) or (name == "light" and ln["thickness"] < 4):
                continue
            labels = [wd for wd in words if SCALEBAR_UNIT.search(wd["text"]) and abs((wd["top"] + wd["height"] / 2) - ln["pos"]) < 80
                      and wd["left"] < ln["end"] + 40 and wd["left"] + wd["width"] > ln["start"] - 40]
            if labels:
                m = SCALEBAR_UNIT.search(labels[0]["text"])
                val = float(m.group(1)); unit = m.group(2)
                found.append({"bar_px": [ln["start"], round(ln["pos"]), ln["end"]], "length_px": L, "thickness_px": ln["thickness"],
                              "colour": name, "label": labels[0]["text"], "value": val, "unit": unit,
                              "units_per_px": val / L, "uncertainty": f"+/-1 px on {L} px = +/-{100.0 / L:.1f}%"})
    return found


def fmtv(v):
    return "nan" if v is None else f"{v:.4g}"


def find_bars(rgb, m, offx, offy, p, calx, caly, g, legend):
    """Filled rectangles of one colour = bars. Value = top edge on the calibrated y axis. Error bar = the dark
    vertical whisker through the bar's centre column (its upper and lower ends), when one is drawn."""
    lab, n = F.ndimage.label(m)
    dark = F.axis_mask(rgb)
    bars = []
    for i, sl in enumerate(F.ndimage.find_objects(lab), 1):
        if sl is None:
            continue
        h = sl[0].stop - sl[0].start; w = sl[1].stop - sl[1].start
        fill = float((lab[sl] == i).sum()) / max(h * w, 1)
        if h < 8 or w < 8 or fill < 0.85:
            continue
        # a bar stands on the baseline (x axis); legend swatches and filled markers do not
        if abs((sl[0].stop - 1 + offy) - p["y1"]) > 0.03 * (p["y1"] - p["y0"]) + 6:
            continue
        x0b, x1b = sl[1].start + offx, sl[1].stop - 1 + offx
        top, bot = sl[0].start + offy, sl[0].stop - 1 + offy
        cx = (x0b + x1b) // 2
        rec = {"colour_group": g["name"], "legend_label_by_colour": [l["label"] for l in legend if l["colour_group"] == g["name"]] or None,
               "x_px_span": [int(x0b), int(x1b)], "top_px": int(top), "base_px": int(bot)}
        if caly:
            rec["value_at_top"] = F.px_to_value(caly, top); rec["value_err"] = F.value_per_px(caly, top) * 2
            rec["value_at_base"] = F.px_to_value(caly, bot)
        # whisker: dark run in the centre column that reaches the bar top
        col = dark[:, max(0, cx - 2):cx + 3].any(axis=1)
        y_lo, y_hi = top, top
        while y_lo - 1 >= p["y0"] and col[y_lo - 1]:
            y_lo -= 1
        while y_hi + 1 <= bot and col[y_hi + 1]:
            y_hi += 1
        if top - y_lo >= 4 or y_hi - top >= 4:
            wk = {"upper_end_px": int(y_lo), "lower_end_px": int(y_hi)}
            if caly:
                wk["upper_end"] = F.px_to_value(caly, y_lo); wk["lower_end"] = F.px_to_value(caly, y_hi)
                wk["half_length_up"] = wk["upper_end"] - rec["value_at_top"]
                wk["half_length_down"] = rec["value_at_top"] - wk["lower_end"]
            wk["note"] = "error-bar type (SD / SE / CI) is not encoded in pixels: take it from caption/methods or mark not stated"
            rec["error_bar"] = wk
        if calx:
            rec["x_centre"] = F.px_to_value(calx, cx)
        bars.append(rec)
    return bars


def analyse_panel(rgb, p, words, lines, outdir, max_samples, override):
    pid = p["panel_id"]
    out = {"panel_id": pid, "frame_px": {k: p[k] for k in ("x0", "x1", "y0", "y1")}, "x_only": p["x_only"],
           "boxed": p["boxed"], "axes": {}, "series": [], "legend": [], "markers": {}, "notes": []}
    ov = (override or {}).get(pid, {})
    lab_heights = []
    for ax in ("x", "y", "y2"):
        al = p["axis_lines"][ax]
        if al is None:
            if ax == "y" and p["x_only"]:
                out["axes"]["y"] = {"present": False, "note": "no y axis line or tick labels: vertical values are relative/"
                                    "arbitrary units only; do not report absolute y values"}
            continue
        ticks = p["_ticks"][ax]
        ws, region = F.ocr_tick_labels(rgb, p, ax)
        labels = F.assign_labels(ws, ticks, ax, al)
        if ax == "y2" and not labels:
            out["axes"]["y2"] = {"present": False, "note": f"right frame line carries {len(ticks)} ticks but no tick labels: "
                                 "mirror of the left axis, not a second data axis"}
            continue
        lab_heights += [w["height"] for w in ws]
        pairs = [(l["px"], l["value"]) for l in labels if l["value"] is not None]
        axis = {"present": True, "line_px": al, "ticks_px": [round(t["px"], 1) for t in ticks],
                "major_ticks_px": [round(t["px"], 1) for t in ticks if t.get("major")],
                "tick_labels_ocr": labels, "source": "pixels + OCR (numeric whitelist)"}
        if ov.get(ax, {}).get("ticks"):
            pairs = [tuple(q) for q in ov[ax]["ticks"]]
            axis["source"] = "override: " + ov[ax].get("reason", "tick values supplied after visual/caption check")
        cal = F.decide_scale(pairs, ticks) if len(pairs) >= 2 else None
        if cal and ov.get(ax, {}).get("scale") in ("linear", "log10") and cal["scale"] != ov[ax]["scale"]:
            px = np.array([q for q, _ in pairs], float); v = np.array([q for _, q in pairs], float)
            coef, res = F._fit(px, v, ov[ax]["scale"] == "log10")
            cal = {"scale": ov[ax]["scale"], "a": float(coef[0]), "b": float(coef[1]), "max_residual_frac": round(res, 4),
                   "n_labels_used": len(pairs), "dropped": [], "pairs_used": [list(q) for q in pairs],
                   "scale_decision": "override: " + ov[ax].get("reason", "")}
        axis["calibration"] = cal
        if cal:
            lo_px, hi_px = (p["x0"], p["x1"]) if ax == "x" else (p["y1"], p["y0"])
            axis["visible_range"] = [F.px_to_value(cal, lo_px), F.px_to_value(cal, hi_px)]
            axis["value_per_px_mid"] = F.value_per_px(cal, (lo_px + hi_px) / 2)
            if cal["scale"] == "log10":
                axis["rel_per_px"] = abs(cal["b"]) * 2.302585  # d(ln v)/d(px): relative change of the value per pixel
            if cal["max_residual_frac"] > 0.02:
                axis["warning"] = "calibration residual > 2% of labelled range: OCR misread or broken axis; verify"
            if cal.get("dropped"):
                axis["warning"] = f"label(s) {cal['dropped']} rejected as OCR outliers"
        else:
            axis["calibration_failure"] = f"{len(pairs)} numeric tick label(s) read; >= 2 needed to calibrate"
        out["axes"][ax] = axis
    lab_h = float(np.median(lab_heights)) if lab_heights else 14.0
    # axis titles
    if out["axes"].get("x", {}).get("present"):
        xl = out["axes"]["x"]["tick_labels_ocr"]
        top = max([l["box"][3] for l in xl] + [p["y1"]]) + 0.3 * lab_h
        cand = [ln for ln in lines if top - 0.5 * lab_h < ln["top"] < p["y1"] + 9 * lab_h and ln["right"] > p["x0"] and ln["left"] < p["x1"]
                and not all(F.parse_number(w["text"]) is not None for w in ln["words"])]
        out["axes"]["x"]["title_ocr"] = " ".join(ln["text"] for ln in sorted(cand, key=lambda l: l["top"])[:1])
    if out["axes"].get("y", {}).get("present"):
        yl = out["axes"]["y"]["tick_labels_ocr"]
        edge = min([l["box"][0] for l in yl] + [p["x0"] - 0.5 * lab_h])
        out["axes"]["y"]["title_ocr_candidates"] = F.ocr_rotated_strip(rgb, (edge - 4.0 * lab_h, p["y0"], edge - 2, p["y1"]))
    if out["axes"].get("y2", {}).get("present"):
        yl = out["axes"]["y2"]["tick_labels_ocr"]
        edge = max([l["box"][2] for l in yl] + [p["x1"] + 0.5 * lab_h])
        out["axes"]["y2"]["title_ocr_candidates"] = F.ocr_rotated_strip(rgb, (edge + 2, p["y0"], edge + 4.0 * lab_h, p["y1"]))
    for ax, a in out["axes"].items():
        if not a.get("present"):
            continue
        t = a.get("title_ocr") or (a.get("title_ocr_candidates") or [{}])[0].get("text", "")
        a["title_text_best"] = t
        a["unit_ocr_guess"] = unit_from_title(t)
        a["unit_note"] = ("unit taken from the axis title by OCR; superscripts, Greek letters and minus signs are often lost "
                          "(min-1, µm, 10^-20) - confirm against caption/body text") if a["unit_ocr_guess"] else \
            "no unit found by OCR in the axis title - report 'unit not stated in image' unless caption/text gives it"
    # text inside or right next to the panel: legend entries, curve labels, panel letters
    x0, x1, y0, y1 = p["x0"], p["x1"], p["y0"], p["y1"]
    inner = [ln for ln in lines if x0 - 0.02 * rgb.shape[1] < ln["left"] < x1 + 0.02 * rgb.shape[1] and y0 - 4 * lab_h < ln["top"] < y1 - 0.5 * lab_h]
    out["in_panel_text_ocr"] = [{"text": ln["text"], "px": [round(ln["left"]), round(ln["top"])]} for ln in inner]
    letters = [ln for ln in lines if PANEL_LETTER.match(ln["text"].strip()) and y0 - 6 * lab_h < ln["top"] < y1
               and x0 - 0.12 * rgb.shape[1] < ln["left"] < x1]
    out["panel_letter_ocr"] = sorted({PANEL_LETTER.match(l["text"].strip()).group(1) for l in letters})
    calx = out["axes"].get("x", {}).get("calibration")
    caly = out["axes"].get("y", {}).get("calibration")
    caly2 = out["axes"].get("y2", {}).get("calibration")
    # only confident, real-looking words mask ink: OCR often "reads" data symbols as junk words ('HO', '@o', '©')
    real = lambda w: w["conf"] >= 75 and sum(ch.isalnum() for ch in w["text"]) >= 2 and not re.fullmatch(r"[Oo0@©®]{1,3}[!.]?", w["text"])
    word_boxes = [(w["left"] - 3, w["top"] - 3, w["left"] + w["width"] + 3, w["top"] + w["height"] + 3)
                  for ln in inner for w in ln["words"] if real(w)]
    cat_pos = []
    if not calx and p["axis_lines"].get("x") is not None:
        below = [ln for ln in lines if y1 - 2 <= ln["top"] <= y1 + 3 * lab_h and x0 <= (ln["left"] + ln["right"]) / 2 <= x1]
        first = min([ln["top"] for ln in below], default=0)
        for ln in below:
            if ln["top"] <= first + 0.8 * lab_h:  # only the first text row under the axis (the axis title sits lower)
                for w in ln["words"]:
                    if F.parse_number(w["text"]) is None and sum(ch.isalpha() for ch in w["text"]) >= 2 and w["conf"] >= 60:
                        cat_pos.append((w["left"] + w["width"] / 2, w["text"]))
    groups = F.colour_clusters(rgb, p)
    out["legend"] = F.legend_entries(rgb, inner, groups)
    legend_rows = {round(l["swatch_window_px"][1]) for l in out["legend"]}
    k = 0
    for g in groups:
        offx, offy = g["offset"]
        m = g["mask"].copy()
        for (a, b, c, d) in word_boxes:
            m[max(0, int(b - offy)):max(0, int(d - offy)), max(0, int(a - offx)):max(0, int(c - offx))] = False
        for l in out["legend"]:  # blank legend swatches
            a, b, c, d = l["swatch_window_px"]
            m[max(0, b - offy):max(0, d - offy), max(0, a - offx):max(0, c - offx)] = False
        yy, xx = np.nonzero(m)
        if len(xx) >= 30:
            it, ib = int(np.argmin(yy)), int(np.argmax(yy))
            cs = {"colour_group": g["name"], "legend": [l["label"] for l in out["legend"] if l["colour_group"] == g["name"]] or None,
                  "pixels": int(len(xx)), "x_px_span": [int(xx.min() + offx), int(xx.max() + offx)],
                  "top_px": [int(xx[it] + offx), int(yy[it] + offy)], "bottom_px": [int(xx[ib] + offx), int(yy[ib] + offy)]}
            if calx:
                cs["x_span"] = [F.px_to_value(calx, cs["x_px_span"][0]), F.px_to_value(calx, cs["x_px_span"][1])]
                cs["x_at_top"] = F.px_to_value(calx, cs["top_px"][0]); cs["x_at_bottom"] = F.px_to_value(calx, cs["bottom_px"][0])
                cs["x_err"] = F.value_per_px(calx, cs["top_px"][0]) * 2
            if caly:
                cs["y_at_top"] = F.px_to_value(caly, cs["top_px"][1]); cs["y_at_bottom"] = F.px_to_value(caly, cs["bottom_px"][1])
                cs["y_err"] = F.value_per_px(caly, cs["top_px"][1]) * 2
            out.setdefault("colour_summary", []).append(cs)
        if g["name"] != "dark" and F.ndimage is not None:
            bars = find_bars(rgb, m, offx, offy, p, calx, caly, g, out["legend"])
            if bars:
                out.setdefault("bars", []).extend(bars)
                continue  # a filled rectangle is a bar, not a curve
        traces = F.merge_traces(F.track_runs(m, min_span_frac=0.05))
        traces = [t for t in traces if (t["x"][-1] - t["x"][0]) >= 0.12 * m.shape[1]]
        for tr in sorted(traces, key=lambda t: -(t["x"][-1] - t["x"][0]))[:12]:
            k += 1
            xs = np.array(tr["x"]) + offx; ys = np.array(tr["y"]) + offy
            n = len(xs)
            idx = np.unique(np.linspace(0, n - 1, min(max_samples, n)).astype(int))
            # extrema (peaks / troughs) are scientifically important: always include them
            idx = np.unique(np.concatenate([idx, [int(np.argmin(ys)), int(np.argmax(ys))]]))
            rows = []
            for i in idx:
                row = {"x_px": int(xs[i]), "y_px": round(float(ys[i]), 1), "line_thickness_px": int(tr["t"][i])}
                if calx:
                    row["x"] = F.px_to_value(calx, xs[i]); row["x_err"] = F.value_per_px(calx, xs[i])
                if caly:
                    row["y"] = F.px_to_value(caly, ys[i]); row["y_err"] = F.value_per_px(caly, ys[i]) * max(1.0, tr["t"][i] / 2)
                if caly2:
                    row["y_right_axis"] = F.px_to_value(caly2, ys[i])
                rows.append(row)
            path = os.path.join(outdir, f"series_{pid}_{k}.csv")
            with open(path, "w", newline="") as fh:
                wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys())); wr.writeheader(); wr.writerows(rows)
            ex, ey = xs[-1], ys[-1]
            near = sorted(inner, key=lambda ln: abs(ln["left"] - ex) + abs(ln["cy"] - ey))
            near_lab = near[0]["text"] if near and abs(near[0]["left"] - ex) < 0.12 * (x1 - x0) and abs(near[0]["cy"] - ey) < 0.08 * (y1 - y0) else None
            leg = [l["label"] for l in out["legend"] if l["colour_group"] == g["name"]]
            top_i, bot_i = int(np.argmin(ys)), int(np.argmax(ys))
            ext = {"max_y_point": {"x_px": int(xs[top_i]), "y_px": float(ys[top_i])},
                   "min_y_point": {"x_px": int(xs[bot_i]), "y_px": float(ys[bot_i])}}
            for key, ii in (("max_y_point", top_i), ("min_y_point", bot_i)):
                if calx:
                    ext[key]["x"] = F.px_to_value(calx, xs[ii]); ext[key]["x_err"] = F.value_per_px(calx, xs[ii])
                if caly:
                    ext[key]["y"] = F.px_to_value(caly, ys[ii])
            # readings at the labelled x ticks inside the trace span (data points of line+marker charts usually sit there)
            at_ticks = []
            if caly and not calx and cat_pos:  # categorical x axis: read each trace at its category label positions
                for cpx, ctext in cat_pos:
                    d = np.abs(xs - cpx)
                    if d.min() <= max(6, 0.04 * (x1 - x0)):
                        sel = d <= d.min() + 2
                        ypx = float(np.median(ys[sel])); th = float(np.median(np.array(tr["t"])[sel]))
                        at_ticks.append({"x": ctext, "y": F.px_to_value(caly, ypx), "y_err": F.value_per_px(caly, ypx) * max(3.0, th / 2),
                                         "x_px": int(xs[sel][0]), "y_px": round(ypx, 1), "note": "trace end nearest the category label"})
            if calx and caly:
                lab_px = {float(px) for px, _ in (calx.get("pairs_used") or [])}
                # unlabelled major ticks (OCR missed the label): keep tick marks that fall on the label step grid
                vals = sorted({float(v) for _, v in (calx.get("pairs_used") or [])})
                step = min((b - a for a, b in zip(vals, vals[1:]) if b - a > 0), default=None)
                if step and calx.get("scale") == "linear":
                    for tpx in out["axes"]["x"].get("ticks_px", []):
                        q = (F.px_to_value(calx, tpx) - vals[0]) / step
                        if abs(q - round(q)) < 0.06:
                            lab_px.add(float(tpx))
                lab_px = sorted(lab_px)
                lab_px = [q for i, q in enumerate(lab_px) if i == 0 or q - lab_px[i - 1] > 4]
                for tpx in lab_px:
                    sel = np.abs(xs - tpx) <= 2
                    if not sel.any():
                        sel = np.abs(xs - tpx) <= min(5, float(np.abs(xs - tpx).min()) + 0.5)
                    if xs[0] - 5 <= tpx <= xs[-1] + 5 and sel.any():
                        ypx = float(np.median(ys[sel])); th = float(np.median(np.array(tr["t"])[sel]))
                        at_ticks.append({"x": round(F.px_to_value(calx, tpx), 6), "y": F.px_to_value(caly, ypx),
                                         "y_err": F.value_per_px(caly, ypx) * max(3.0, th / 2), "x_px": round(tpx), "y_px": round(ypx, 1)})
            out["series"].append({
                "series_id": f"{pid}-S{k}", "colour_group": g["name"], "rgb_mean": g["rgb_mean"], "y_at_x_tick_labels": at_ticks,
                "legend_label_by_colour": leg or None, "label_near_end": near_lab,
                "x_px_span": [int(xs[0]), int(xs[-1])], "n_columns": n, "fragments_merged": tr.get("merged_fragments", 1),
                "csv": os.path.basename(path), "start": rows[0], "end": rows[-1], "extrema": ext,
                "reliability": ("colour-separated trace" if g["name"] != "dark" else
                                "dark/monochrome trace: same-colour curves can merge or swap where they cross"),
            })
    for b in out.get("bars", []):  # category label printed under the bar (categorical x axis)
        cands = [w for ln in lines for w in ln["words"] if y1 - 2 <= w["top"] <= y1 + 4 * lab_h
                 and b["x_px_span"][0] - 0.1 * (b["x_px_span"][1] - b["x_px_span"][0]) <= w["left"] + w["width"] / 2 <= b["x_px_span"][1] + 0.1 * (b["x_px_span"][1] - b["x_px_span"][0])]
        if cands:
            top = min(w["top"] for w in cands)
            b["category_label_ocr"] = " ".join(w["text"] for w in sorted(cands, key=lambda w: w["left"]) if w["top"] <= top + lab_h)
    if len([l for l in out["legend"]]) and any(len(set(l["colour_group"] for l in out["legend"] if l["colour_group"] == g["name"])) for g in groups):
        dup = {}
        for l in out["legend"]:
            dup.setdefault(l["colour_group"], []).append(l["label"])
        for cg, labs in dup.items():
            if len(labs) > 1:
                out["notes"].append(f"legend entries {labs} map to one colour cluster {cg}: colours too similar to separate by pixel colour")
    # markers
    if F.ndimage is not None:
        sub_mask = F.axis_mask(rgb, lum_max=140, chroma_max=90)
        pad = 6
        region = np.zeros_like(sub_mask)
        region[y0 + pad:y1 - pad, x0 + pad:x1 - pad] = True
        mk = F.find_markers(sub_mask & region, word_boxes)
        if 3 <= len(mk) <= 400:
            rows = []
            for i, c in enumerate(sorted(mk, key=lambda c: c["cx"]), 1):
                row = {"marker": i, "shape": c["shape"], "cx_px": round(c["cx"], 1), "cy_px": round(c["cy"], 1), "size_px": f"{c['w']}x{c['h']}"}
                if calx:
                    row["x"] = F.px_to_value(calx, c["cx"]); row["x_err"] = F.value_per_px(calx, c["cx"]) * 1.5
                if caly:
                    row["y_left_axis"] = F.px_to_value(caly, c["cy"]); row["y_left_err"] = F.value_per_px(caly, c["cy"]) * 1.5
                if caly2:
                    row["y_right_axis"] = F.px_to_value(caly2, c["cy"])
                rows.append(row)
            path = os.path.join(outdir, f"markers_{pid}.csv")
            keys = []
            for r in rows:
                keys += [kk for kk in r if kk not in keys]
            with open(path, "w", newline="") as fh:
                wr = csv.DictWriter(fh, fieldnames=keys); wr.writeheader(); wr.writerows(rows)
            shapes = {}
            for r in rows:
                shapes[r["shape"]] = shapes.get(r["shape"], 0) + 1
            est = sum(c.get("est_count", 1) for c in mk)
            out["markers"] = {"count": len(rows), "estimated_symbols_incl_merged": est, "by_shape": shapes, "csv": os.path.basename(path),
                              "note": "symbol centroids; error 1.5 px in data units; touching symbols merge into one blob"
                                      + ("; this panel has a right axis: which symbol family uses which axis must come from"
                                         " legend/caption" if caly2 else "")}
    if F.Image is not None:
        crop = rgb[max(0, y0 - 40):min(rgb.shape[0], y1 + int(6 * lab_h)), max(0, x0 - int(8 * lab_h)):min(rgb.shape[1], x1 + int(8 * lab_h))]
        if crop.size:
            F.Image.fromarray(crop).save(os.path.join(outdir, f"panel_{pid}.png"))
    return out


def draw_overlay(rgb, res, path):
    if F.Image is None:
        return False
    im = F.Image.fromarray(rgb).convert("RGB")
    d = F.ImageDraw.Draw(im)
    for p in res["panels"]:
        f = p["frame_px"]
        d.rectangle([f["x0"], f["y0"], f["x1"], f["y1"]], outline=(255, 0, 255), width=3)
        d.text((f["x0"] + 6, f["y0"] + 6), p["panel_id"], fill=(255, 0, 255))
        for ax, a in p["axes"].items():
            if not a.get("present"):
                continue
            for t in a.get("ticks_px", []):
                if ax == "x":
                    d.line([t, f["y1"] - 10, t, f["y1"] + 10], fill=(0, 160, 255), width=2)
                else:
                    xx = f["x0"] if ax == "y" else f["x1"]
                    d.line([xx - 10, t, xx + 10, t], fill=(0, 160, 255), width=2)
            for l in a.get("tick_labels_ocr", []):
                pos = (l["px"], f["y1"] + 14) if ax == "x" else ((f["x0"] + 12) if ax == "y" else (f["x1"] - 60), l["px"])
                d.text(pos, f"={l['text']}", fill=(0, 150, 0))
        for s in p["series"]:
            d.text((s["x_px_span"][1] - 40, s["end"]["y_px"] - 14), s["series_id"], fill=(200, 0, 0))
    for sb in res.get("scale_bars", []):
        x0, y, x1 = sb["bar_px"]
        d.rectangle([x0, y - 6, x1, y + 6], outline=(255, 120, 0), width=2)
    im.save(path)
    return True


def digest(res, compact=False):
    L = [f"# Figure digest: {res['figure_id']} ({res['image']['width']}x{res['image']['height']} px, {VERSION})",
         f"- verdict: **{res['verdict']}** - {res['verdict_basis']}",
         f"- quantitative fields applicable: {res['quantitative_fields_applicable']}",
         f"- OCR ({res['ocr']['engine']}, {res['ocr']['n_words']} words): {res['ocr']['all_text'][:300]}"]
    if res.get("layout"):
        L.append(f"- layout: {res['layout']['n_regions']} region(s) split at white gutters: " + "; ".join(
            f"{r['region_id']} x{r['region_px'][0]}-{r['region_px'][2]} y{r['region_px'][1]}-{r['region_px'][3]} {r['kind']}" for r in res["layout"]["regions"][:8]))
    if res.get("colour_composition"):
        L.append("- colours (share of image, position): " + "; ".join(f"{c['colour']} {c['fraction_of_image']:.1%} {c['where']}" for c in res["colour_composition"][:8]))
    for sb in res.get("scale_bars", []):
        L.append(f"- scale bar: '{sb['label']}' over {sb['length_px']} px -> {sb['units_per_px']:.4g} {sb['unit']}/px ({sb['uncertainty']})")
    if res.get("interval_trends"):
        L.append("- Signed interval evidence: interval_trends.json. A change in y, a rate per original x unit and a rate per log decade answer different questions.")
        for trace in res["interval_trends"][:10]:
            reading=trace["analysis"]
            for kind in ("largest_drop_delta_y", "largest_drop_dy_per_x", "largest_drop_dy_per_decade", "largest_rise_delta_y"):
                if kind in reading:
                    v=reading[kind]
                    L.append(f"  {trace['series_id']} {kind}: {v['ranges']} ({v['signed_value']:.4g}; {v['ordering']})")
    for p in res["panels"]:
        f = p["frame_px"]
        L.append(f"\n## Panel {p['panel_id']}: x {f['x0']}-{f['x1']} px, y {f['y0']}-{f['y1']} px; panel letters OCR {p['panel_letter_ocr']}"
                 f"{'; x-axis only (no y axis)' if p['x_only'] else ''}")
        for ax, a in p["axes"].items():
            if not a.get("present"):
                L.append(f"- {ax}: ABSENT - {a.get('note')}"); continue
            cal = a.get("calibration")
            labs = ", ".join(f"{l['text']}@{l['px']:.0f}" for l in a.get("tick_labels_ocr", []))
            head = f"- {ax}: title OCR '{a.get('title_text_best', '')}', unit guess {a.get('unit_ocr_guess')}; ticks {len(a['ticks_px'])}; labels [{labs}]"
            if cal:
                L.append(head + f"; scale **{cal['scale']}** ({cal.get('scale_decision')}); residual {cal['max_residual_frac']:.2%};"
                         f" range {fmtv(a['visible_range'][0])}..{fmtv(a['visible_range'][1])}; "
                         + (f"~{a['rel_per_px']:.2%} of value per px" if cal['scale'] == 'log10' else f"~{a['value_per_px_mid']:.3g} per px")
                         + (f"; WARNING {a['warning']}" if a.get("warning") else ""))
            else:
                L.append(head + f"; NOT calibrated: {a.get('calibration_failure')}")
        if p["legend"]:
            L.append("- legend (swatch colour -> label): " + "; ".join(f"{l['label']} = {l['colour_group']}" for l in p["legend"]))
        if p["in_panel_text_ocr"]:
            L.append("- text in/near panel: " + " | ".join(t["text"] for t in p["in_panel_text_ocr"][:30])[:260])
        for cs in (p.get("colour_summary", []) if (compact is False or not p["series"]) else []):
            f4 = lambda k: fmtv(cs.get(k)) if k in cs else "-"
            L.append(f"- colour {cs['colour_group']} legend={cs['legend']}: x {f4('x_span') if False else (fmtv(cs['x_span'][0]) + '..' + fmtv(cs['x_span'][1]) if 'x_span' in cs else cs['x_px_span'])}; "
                     f"highest point x={f4('x_at_top')} y={f4('y_at_top')}; lowest point x={f4('x_at_bottom')} y={f4('y_at_bottom')}"
                     f" (+/-{f4('x_err')} in x)")
        ser = p["series"] if compact is False else p["series"][:compact]
        for s in ser:
            st, en, ex = s["start"], s["end"], s["extrema"]
            fx = lambda r: f"({fmtv(r.get('x'))}, {fmtv(r.get('y'))})" if "x" in r else f"px({r['x_px']},{r['y_px']})"
            L.append(f"- {s['series_id']} {s['colour_group']} leg={s['legend_label_by_colour']} lab={s['label_near_end']}: "
                     f"{fx(st)}->{fx(en)}; maxY {fx(ex['max_y_point'])} minY {fx(ex['min_y_point'])}"
                     + ("" if s["colour_group"] != "dark" else " [mono]"))
            if s.get("y_at_x_tick_labels"):
                L.append(f"  y at x-tick labels (x: y+/-err): " + "; ".join(
                    (f"{r['x']:.3g}" if isinstance(r['x'], (int, float)) else f"'{r['x']}'") + f": {r['y']:.4g}+/-{r['y_err']:.2g}" for r in s["y_at_x_tick_labels"]))
        if len(ser) < len(p["series"]):
            L.append(f"- (+{len(p['series']) - len(ser)} more series: figure_analysis.json / series_{p['panel_id']}_*.csv)")
        for b in p.get("bars", []):
            eb = b.get("error_bar")
            L.append(f"- BAR {b['colour_group']} leg={b['legend_label_by_colour']} category OCR '{b.get('category_label_ocr')}' x_px {b['x_px_span']}: top = {fmtv(b.get('value_at_top'))}+/-{fmtv(b.get('value_err'))}"
                     f" (base drawn at {fmtv(b.get('value_at_base'))}; a base above 0 means a truncated axis)"
                     + (f"; error bar {fmtv(eb.get('lower_end'))}..{fmtv(eb.get('upper_end'))} (up {fmtv(eb.get('half_length_up'))}, down {fmtv(eb.get('half_length_down'))})" if eb else "; no error bar found"))
        if p["markers"]:
            L.append(f"- markers: {p['markers']['count']} blobs (~{p['markers'].get('estimated_symbols_incl_merged')} symbols) {p['markers']['by_shape']} -> {p['markers']['csv']} (centroids, +/-1.5 px; touching symbols merge)")
        for n in p["notes"]:
            L.append(f"- note: {n}")
    if res.get("warnings"):
        L.append("\n## Warnings\n" + "\n".join(f"- {w}" for w in res["warnings"]))
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image"); ap.add_argument("--out", required=True); ap.add_argument("--id", default=None)
    ap.add_argument("--max-samples", type=int, default=25); ap.add_argument("--override", default=None)
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.out, exist_ok=True)
    rgb, info = F.load_image(a.image)
    override = json.load(open(a.override)) if a.override else None
    res = {"tool": VERSION, "figure_id": a.id or os.path.basename(a.image), "image": info, "warnings": []}
    res["image_stats"] = F.classify(rgb)
    words = F.ocr_words(rgb, psm=11, scale=2 if max(rgb.shape[:2]) < 2600 else 1)
    lines = F.text_lines([w for w in words if w["conf"] > 30])
    res["ocr"] = {"engine": F.ocr_engine_name(), "n_words": len(words),
                  "all_text": " ".join(ln["text"] for ln in lines)}
    if F.ocr_engine_name() == "none":
        res["warnings"].append("no OCR engine: tick labels/titles not read; supply tick values via --override")
    axes, borders, _ = F.find_axes(rgb)
    res["axis_candidates"] = [{k: v for k, v in ax.items() if k != "ticks"} | {"n_ticks": len(ax["ticks"])} for ax in axes]
    panels = F.assemble_panels(axes, borders, rgb.shape)
    res["panels"] = [analyse_panel(rgb, p, words, lines, a.out, a.max_samples, override) for p in panels]
    trend_sets = []
    for panel in res["panels"]:
        log_axis = (panel.get("axes",{}).get("x",{}).get("calibration") or {}).get("scale") == "log10"
        for trace in panel.get("series",[]):
            pts = [{"x": v.get("x"), "y": v.get("y"), "y_error": v.get("y_err"),
                    "locator": {"file":res["figure_id"],"x_px":v.get("x_px"),"y_px":v.get("y_px")}}
                   for v in trace.get("y_at_x_tick_labels",[])]
            if len(pts)>=2:
                measured = interval_report(pts,log_axis)
                if measured["intervals"]:
                    trend_sets.append({"panel":panel["panel_id"],"series_id":trace["series_id"],"legend":trace.get("legend_label_by_colour"),"analysis":measured})
    res["interval_trends"] = trend_sets
    with open(os.path.join(a.out, "interval_trends.json"),"w") as stream:
        json.dump(trend_sets,stream,indent=2,ensure_ascii=False)
    res["scale_bars"] = detect_scale_bars(rgb, words)
    calibrated = [p for p in res["panels"] if any(ax.get("calibration") for ax in p["axes"].values())]
    st = res["image_stats"]
    if calibrated:
        res["verdict"] = "quantitative chart"
        res["verdict_basis"] = f"{len(res['panels'])} panel(s) with tick-bearing axes, {len(calibrated)} calibrated from tick labels"
    elif res["panels"]:
        res["verdict"] = "chart-like axes without readable numeric ticks"
        res["verdict_basis"] = "tick-bearing axis lines found but fewer than 2 numeric tick labels per axis were read"
    elif res["scale_bars"]:
        res["verdict"] = "micrograph/photo with scale bar"
        res["verdict_basis"] = "no tick-bearing axis; a labelled scale bar was found"
    elif st["photo_like_cell_fraction"] > 0.12:
        res["verdict"] = "photograph / continuous-tone image (no quantitative axes)"
        res["verdict_basis"] = (f"no tick-bearing axis or scale bar; {st['photo_like_cell_fraction']:.0%} of grid cells are "
                                f"continuous-tone texture")
    else:
        res["verdict"] = "schematic / diagram (no quantitative axes)"
        res["verdict_basis"] = f"no tick-bearing axis or scale bar; flat-colour drawing ({st['near_white_fraction']:.0%} near-white)"
    res["quantitative_fields_applicable"] = bool(calibrated or res["scale_bars"])
    if not calibrated:  # photos / schematics: layout + colour facts a text-only model can cite
        res["layout"] = F.region_layout(rgb)
        res["colour_composition"] = F.colour_composition(rgb)
    for p in res["panels"]:
        for axn, ax in p["axes"].items():
            if ax.get("warning"):
                res["warnings"].append(f"{p['panel_id']}.{axn}: {ax['warning']}")
    draw_overlay(rgb, res, os.path.join(a.out, "overlay.png"))
    res["elapsed_s"] = round(time.time() - t0, 1)
    json.dump(res, open(os.path.join(a.out, "figure_analysis.json"), "w"), indent=1, default=float)
    dg = digest(res)
    for c in (12, 8, 6, 4, 2, 0):  # agent tools often truncate output > 8 KB; keep the digest < 6 KB
        if len(dg) <= 6000:
            break
        dg = digest(res, compact=c)
    open(os.path.join(a.out, "figure_digest.md"), "w").write(dg[:6000] + ("\n[truncated: see figure_analysis.json]\n" if len(dg) > 6000 else ""))
    open(os.path.join(a.out, "figure_digest_full.md"), "w").write(digest(res))
    print(dg[:6000])


if __name__ == "__main__":
    main()
