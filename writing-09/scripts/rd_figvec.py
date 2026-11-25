#!/usr/bin/env python3
"""Approximate data readout from vector-drawn bar charts in a PDF (PyMuPDF).

A text-only model cannot see figures. When a chart is drawn as vectors (most matplotlib/R/Prism exports), the bar
rectangles and the numeric tick labels are both in the PDF, so values can be recovered by calibrating the y axis:
  1. numeric words that share a right edge (+-3 pt) and stack vertically form a candidate y axis;
  2. a least-squares fit maps page y -> data value (accepted when R2 >= 0.999 and >= 3 ticks);
  3. filled rectangles inside the axis span whose bottom sits on the baseline are bars; value = fit(top);
  4. a vertical line centred on a bar and reaching above it is an error bar; err = fit(line top) - bar value;
  5. words under a bar give its label.
Resolution reported = value span of 1 pt. Output is approximate and must be confirmed by a human unless the same value
is printed in text or a table. Log axes and stacked/horizontal bars are not handled (reported as no readout).

Usage: python3 rd_figvec.py paper.pdf [--json]
"""
import json
import re
import sys

try:
    import fitz
except Exception:  # pragma: no cover
    fitz = None

NUMW = re.compile(r"^[-−]?\d+(?:\.\d+)?%?$")


def _fit(pts):
    n = len(pts)
    sx = sum(p[0] for p in pts)
    sy = sum(p[1] for p in pts)
    sxx = sum(p[0] * p[0] for p in pts)
    sxy = sum(p[0] * p[1] for p in pts)
    den = n * sxx - sx * sx
    if den == 0:
        return None
    a = (n * sxy - sx * sy) / den
    b = (sy - a * sx) / n
    my = sy / n
    ss_tot = sum((p[1] - my) ** 2 for p in pts)
    ss_res = sum((p[1] - (a * p[0] + b)) ** 2 for p in pts)
    r2 = 1 - ss_res / ss_tot if ss_tot else 0
    return a, b, r2


def _axes(words):
    nums = []
    for w in words:
        t = w[4].replace("−", "-").rstrip("%")
        if NUMW.match(w[4].replace("−", "-")):
            try:
                nums.append((w[0], w[1], w[2], w[3], float(t)))
            except ValueError:
                pass
    axes = []
    used = set()
    for i, a in enumerate(nums):
        if i in used:
            continue
        grp = [j for j, b in enumerate(nums) if abs(b[2] - a[2]) <= 3 and j not in used]
        if len(grp) < 3:
            continue
        pts = sorted(((nums[j][1] + nums[j][3]) / 2, nums[j][4]) for j in grp)
        ys = [p[0] for p in pts]
        # ticks must be distinct and roughly evenly spaced in y
        if len(set(round(y) for y in ys)) < len(ys):
            continue
        f = _fit(pts)
        if not f or f[2] < 0.999 or f[0] >= 0:  # value must increase upward (page y grows downward)
            continue
        used.update(grp)
        axes.append({"x_right": max(nums[j][2] for j in grp), "ymin": min(ys), "ymax": max(ys),
                     "a": f[0], "b": f[1], "r2": round(f[2], 5), "ticks": [p[1] for p in pts]})
    return axes


def read_page(page, pno, fname):
    words = page.get_text("words")
    axes = _axes(words)
    if not axes:
        return []
    try:
        drawings = page.get_drawings()
    except Exception:  # noqa: BLE001
        return []
    rects, vlines = [], []
    for d in drawings:
        for it in d.get("items", []):
            if it[0] == "re" and d.get("fill") is not None:
                r = it[1]
                if r.width > 1 and r.height > 0.5:
                    rects.append((r, d.get("fill")))
            elif it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.x - p2.x) < 0.6 and abs(p1.y - p2.y) > 1:
                    vlines.append((p1.x, min(p1.y, p2.y), max(p1.y, p2.y)))
    axes.sort(key=lambda a: a["x_right"])
    out = []
    for k, ax in enumerate(axes):
        x_lo = ax["x_right"]
        x_hi = axes[k + 1]["x_right"] - 25 if k + 1 < len(axes) else page.rect.width
        span = ax["ymax"] - ax["ymin"]
        y_top, y_bot = ax["ymin"] - 0.3 * span, ax["ymax"] + 0.3 * span
        zero_y = (0 - ax["b"]) / ax["a"] if ax["a"] else ax["ymax"]
        bars = []
        for r, fill in rects:
            cx = (r.x0 + r.x1) / 2
            if not (x_lo < cx < x_hi and r.y0 >= y_top and r.y1 <= y_bot):
                continue
            if r.width > 0.6 * (x_hi - x_lo):  # background / frame
                continue
            base = r.y1 if abs(r.y1 - zero_y) <= abs(r.y0 - zero_y) else r.y0
            if abs(base - zero_y) > 3 and abs(r.y1 - ax["ymax"]) > 3:
                continue
            top = r.y0 if base == r.y1 else r.y1
            val = ax["a"] * top + ax["b"]
            err = None
            for (lx, ly0, ly1) in vlines:
                if abs(lx - cx) < 1.5 and ly0 < top - 0.5:
                    e = ax["a"] * ly0 + ax["b"] - val
                    err = e if err is None else max(err, e)
            label = " ".join(w[4] for w in words if r.x0 - 2 <= (w[0] + w[2]) / 2 <= r.x1 + 2 and r.y1 < w[1] < r.y1 + 30)
            bars.append({"x": round(cx, 1), "value": val, "err": err, "label": label[:40]})
        if not bars:
            continue
        bars.sort(key=lambda b: b["x"])
        out.append({"loc": f"{fname} p{pno}", "axis_range": [min(ax["ticks"]), max(ax["ticks"])], "n_ticks": len(ax["ticks"]),
                    "r2": ax["r2"], "resolution": abs(ax["a"]), "bars": bars,
                    "caveat": "approximate readout from vector drawing; confirm before use"})
    return out


def read_pdf_charts(path, max_pages=60):
    if fitz is None:
        return []
    import os
    res = []
    doc = fitz.open(path)
    for i, page in enumerate(doc, 1):
        if i > max_pages:
            break
        try:
            res.extend(read_page(page, i, os.path.basename(path)))
        except Exception:  # noqa: BLE001
            continue
    doc.close()
    return res


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    r = read_pdf_charts(sys.argv[1])
    if "--json" in sys.argv:
        print(json.dumps(r, indent=1))
    else:
        for c in r:
            print(c["loc"], c["axis_range"], "R2", c["r2"], "res", round(c["resolution"], 4))
            for b in c["bars"]:
                print("   ", b["label"] or b["x"], round(b["value"], 4), "+", None if b["err"] is None else round(b["err"], 4))
