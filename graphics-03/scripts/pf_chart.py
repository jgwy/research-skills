"""pf_chart: small data panels (bar / heatmap) drawn with the same plain SVG primitives, values read from the
case's own CSV so every bar or cell traces to a file row. Standard library only."""
import csv
import os


def load_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = "\t" if sample.count("\t") > sample.count(",") else ","
        return list(csv.DictReader(f, delimiter=delim))


def num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def nice_ticks(lo, hi, n=5):
    if hi == lo:
        hi = lo + 1
    span = hi - lo
    step = 10 ** int(("%e" % (span / n)).split("e")[1])
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= n:
            step *= m
            break
    t0 = (lo // step) * step
    out, t = [], t0
    while t <= hi + 1e-9:
        if t >= lo - 1e-9:
            out.append(round(t, 10))
        t += step
    return out


def draw_panel(svg, p, x, y, w, h, scale, rep, g=1.0):
    kind = p.get("type", "bar")
    title = p.get("title", "")
    rows = p.get("rows")
    src = p.get("data")
    if src and not os.path.exists(src):
        base = os.environ.get("PF_INPUT", "/input")
        for cand in (os.path.join(base, src), os.path.join(base, src.replace("/input/", "", 1).lstrip("/"))):
            if os.path.exists(cand):
                src = cand
                break
    if rows is None and src and os.path.exists(src):
        rows = load_rows(src)
        filt = p.get("filter") or {}
        rows = [r for r in rows if all(str(r.get(k, "")) == str(v) for k, v in filt.items())]
        if p.get("order"):
            idx = {k: i for i, k in enumerate(p["order"])}
            rows = sorted([r for r in rows if r.get(p["x"]) in idx], key=lambda r: idx[r.get(p["x"])])
    rows = rows or []
    log = rep.setdefault("panels", [])
    entry = {"type": kind, "title": title, "data": src, "n_rows": len(rows), "values": []}
    log.append(entry)
    svg.open_group("panel-%d" % len(log), ' data-source="%s"' % (src or "inline"))
    frame_i = len(svg.cur)
    svg.rect(x, y, w, h, fill="#ffffff", stroke="#999999", sw=0.8, rx=4)
    import pf_layout
    tl = pf_layout.wrap_text(title, 12 * g, w - 24, max_lines=2)
    for i, ln in enumerate(tl):
        svg.text(x + 10, y + 18 * g + i * 15 * g, ln, size=12 * g, anchor="start", bold=True)
    shift = (len(tl) - 1) * 15 * g  # plot area starts below a wrapped title
    y += shift
    h -= shift
    if not rows:
        svg.text(x + w / 2, y + h / 2, "no data rows", size=11 * g, fill="#b2182b")
        entry["error"] = "no rows"
        svg.close_group()
        return h + shift
    if kind == "heatmap":
        xs, ys, vk = p["x"], p["y"], p["value"]
        cols = list(dict.fromkeys(r[xs] for r in rows))
        rws = list(dict.fromkeys(r[ys] for r in rows))
        cell_w = (w - 90 * g) / max(1, len(cols))
        cell_h = min(22 * g, (h - 60 * g) / max(1, len(rws)))
        for i, rv in enumerate(rws):
            svg.text(x + 82 * g, y + 40 * g + i * cell_h + cell_h * 0.65, rv, size=10 * g, anchor="end",
                     italic=bool(p.get("row_italic")))
            for j, cv in enumerate(cols):
                v = next((num(r[vk]) for r in rows if r[xs] == cv and r[ys] == rv), None)
                fill = scale.color(v) if (scale and v is not None) else "#eeeeee"
                svg.rect(x + 86 * g + j * cell_w, y + 30 * g + i * cell_h, cell_w - 1, cell_h - 1, fill=fill, stroke="#ffffff", sw=0.5)
                entry["values"].append([rv, cv, v])
        for j, cv in enumerate(cols):
            svg.text(x + 86 * g + (j + 0.5) * cell_w, y + 30 * g + len(rws) * cell_h + 14 * g, cv, size=10 * g)
        svg.text(x + 86 * g + len(cols) * cell_w / 2, y + 30 * g + len(rws) * cell_h + 30 * g, p.get("xlabel", xs), size=10 * g, fill="#444")
        svg.text(x + 86 * g, y + 30 * g + len(rws) * cell_h + 46 * g, "colour: %s (legend scale)" % p.get("value_label", vk), size=9 * g,
                 anchor="start", fill="#555")
        used = 30 * g + len(rws) * cell_h + 58 * g
        if used < h:  # shrink the frame to the heatmap's content
            import re
            svg.cur[frame_i] = re.sub(r'height="[\d.]+"', 'height="%.1f"' % (used + shift), svg.cur[frame_i], count=1)
            h = used
        svg.close_group()
        return max(h, 80 * g + len(rws) * cell_h) + shift
    xk, yk, ek = p["x"], p["y"], p.get("err")
    vals = [(r[xk], num(r[yk]), num(r.get(ek)) if ek else None) for r in rows]
    vals = [v for v in vals if v[1] is not None]
    lo = min([0] + [v[1] - (v[2] or 0) for v in vals])
    hi = max([0] + [v[1] + (v[2] or 0) for v in vals])
    ticks = nice_ticks(lo, hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    ax0, ax1 = x + 48 * g, x + w - 10
    ay0, ay1 = y + h - 40 * g, y + 32 * g

    def Y(v):
        return ay0 - (v - lo) / ((hi - lo) or 1) * (ay0 - ay1)
    svg.line(ax0, ay1, ax0, ay0, stroke="#333333", sw=1)
    for t in ticks:
        svg.line(ax0 - 4, Y(t), ax0, Y(t), stroke="#333333", sw=1)
        svg.text(ax0 - 6, Y(t) + 3.5, "%g" % t, size=9 * g, anchor="end")
    svg.line(ax0, Y(0), ax1, Y(0), stroke="#333333", sw=1)
    svg.text(x + 12, (ay0 + ay1) / 2, p.get("ylabel", yk)[:18], size=9 * g, anchor="start", fill="#444")
    bw = (ax1 - ax0) / max(1, len(vals))
    for i, (lab, v, err) in enumerate(vals):
        bx = ax0 + i * bw + bw * 0.15
        fill = scale.color(v) if (scale and p.get("color_by_scale", True)) else p.get("color", "#6baed6")
        top, bot = (Y(v), Y(0)) if v >= 0 else (Y(0), Y(v))
        svg.rect(bx, top, bw * 0.7, max(0.5, bot - top), fill=fill, stroke="#333333", sw=0.6)
        if err:
            cx = bx + bw * 0.35
            svg.line(cx, Y(v - err), cx, Y(v + err), stroke="#111111", sw=1)
            svg.line(cx - 4, Y(v + err), cx + 4, Y(v + err), stroke="#111111", sw=1)
            svg.line(cx - 4, Y(v - err), cx + 4, Y(v - err), stroke="#111111", sw=1)
        svg.text(bx + bw * 0.35, ay0 + 14 * g, str(lab)[:10], size=9 * g, italic=bool(p.get("x_italic")))
        entry["values"].append([lab, v, err])
    svg.close_group()
    return h + shift
