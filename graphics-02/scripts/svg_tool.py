#!/usr/bin/env python3
"""svg_tool 1.0.0 - inventory, value-audit and in-place edit of an EXISTING SVG chart (stdlib only).

  python3 svg_tool.py inventory FIG.svg                 # every text string, colours, bar-like rectangles/paths
  python3 svg_tool.py audit FIG.svg --values 310,640,505     (or: --csv SOURCE.csv --col COLUMN)
        # converts bar tops back to data units from the axis tick labels found in the SVG and compares them with
        # the source values (in drawing order, left->right). Works for matplotlib-like SVGs with numeric y ticks.
  python3 svg_tool.py edit FIG.svg OUT.svg EDITS.json   # source-preserving edit: only the listed nodes change
        EDITS.json = [{"op": "text", "find": "old text", "replace": "new text", "reason": "..."},
                      {"op": "attr", "id": "elem-id", "attr": "fill", "value": "#E69F00", "reason": "..."},
                      {"op": "style", "find_fill": "#7A5C99", "value_fill": "#336633", "reason": "..."},
                      {"op": "bar_value", "bar": 0, "value": 640,  "reason": "..."},   # moves bar top + its error bar/caps
                      {"op": "italic", "find": "G. species", "reason": "..."},
                      {"op": "size_mm", "width": 70, "reason": "..."}]               # physical size, viewBox kept
        writes OUT.svg plus OUT.svg.changes.json (before/after per node, counts, sha256 of both files).
  python3 svg_tool.py preview FIG.svg OUTDIR        # PDF + 300 dpi PNG via rsvg-convert / inkscape / LibreOffice
Everything not named in EDITS.json is copied byte-for-byte (string-level replacement, no XML re-serialisation).
"""
import hashlib, json, re, sys
import xml.etree.ElementTree as ET

NS = "{http://www.w3.org/2000/svg}"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def nums(d):
    return [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e-?\d+)?", d or "")]


def inventory(path):
    root = ET.parse(path).getroot()
    texts = []
    for t in root.iter(NS + "text"):
        s = "".join(t.itertext()).strip()
        if s:
            texts.append({"text": s, "x": t.get("x"), "y": t.get("y"), "transform": t.get("transform"),
                          "style": (t.get("style") or "")[:80]})
    fills = {}
    for el in root.iter():
        st = (el.get("style") or "") + ";fill:" + (el.get("fill") or "")
        for m in re.findall(r"fill:\s*(#[0-9a-fA-F]{3,6})", st):
            fills[m.lower()] = fills.get(m.lower(), 0) + 1
    glyph_text = sum(1 for u in root.iter(NS + "use") if "#DejaVu" in (u.get("{http://www.w3.org/1999/xlink}href") or ""))
    bars = bar_shapes(root)
    print(json.dumps({"file": path, "viewBox": root.get("viewBox"), "text_elements": len(texts),
                      "text_as_paths_glyphs": glyph_text, "texts": texts, "fill_colours": fills,
                      "bar_like_shapes": len(bars), "bars": bars[:40]}, indent=1, ensure_ascii=False)[:7000])


def bar_shapes(root):
    """Axis-aligned filled rectangles (rect or 4-corner path) that are not white/background."""
    out = []
    for el in root.iter():
        st = el.get("style") or ""
        fill = (re.search(r"fill:\s*(#[0-9a-fA-F]{6})", st) or re.search(r"(#[0-9a-fA-F]{6})", el.get("fill") or "") or [None, None])[1]
        if not fill or fill.lower() in ("#ffffff",):
            continue
        if el.tag == NS + "rect":
            x, y, w, h = (float(el.get(k, 0)) for k in ("x", "y", "width", "height"))
        elif el.tag == NS + "path":
            v = nums(el.get("d"))
            if len(v) not in (8, 10) or "C" in (el.get("d") or ""):
                continue
            xs, ys = v[0::2], v[1::2]
            if len(set(round(a, 3) for a in xs)) != 2 or len(set(round(a, 3) for a in ys)) != 2:
                continue
            x, y, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
        else:
            continue
        if w <= 0 or h <= 0:
            continue
        out.append({"id": el.get("id"), "fill": fill.lower(), "x": round(x, 3), "y_top": round(y, 3),
                    "y_bottom": round(y + h, 3), "width": round(w, 3)})
    vb = [float(v) for v in (root.get("viewBox") or "0 0 1e9 1e9").split()]
    out = [b for b in out if b["width"] < 0.5 * vb[2]]  # drop figure/axes backgrounds
    return sorted(out, key=lambda b: b["x"])


def value_scale(root, bars):
    """(units per pt, error) from numeric y tick labels left of the bars."""
    cands = []
    for t in root.iter(NS + "text"):
        s = "".join(t.itertext()).strip().replace("\u2212", "-")
        try:
            v = float(s)
        except ValueError:
            continue
        tr = t.get("transform") or ""
        m = re.search(r"translate\(\s*([-\d.e]+)[ ,]+([-\d.e]+)", tr)
        x, y = (float(m.group(1)), float(m.group(2))) if m else (float(t.get("x", 0)), float(t.get("y", 0)))
        cands.append((round(x), v, y))
    left = min(b["x"] for b in bars)
    cols = {}
    for x, v, y in cands:
        if x < left:
            cols.setdefault(x, []).append((v, y))
    if not cols:
        return None
    col = max(cols.values(), key=len)
    (v1, y1), (v2, y2) = col[0], col[-1]
    return (v2 - v1) / (y2 - y1)


def fmt(v):
    return ("%.6f" % v).rstrip("0").rstrip(".")


def fix_bar(text, bar_index, value):
    """Moves the top of bar #bar_index (left->right) to `value` and shifts its vertical error bar and cap markers
    by the same amount. Returns (new_text, change list)."""
    root = ET.fromstring(text.encode("utf-8"))
    bars = bar_shapes(root)
    slope = value_scale(root, bars)
    if slope is None or bar_index >= len(bars):
        return text, [{"error": "no y scale or bar index out of range (%d bars)" % len(bars)}]
    b = bars[bar_index]
    old_top = b["y_top"]
    new_top = b["y_bottom"] + value / slope
    dy = new_top - old_top
    x0, x1 = b["x"] - 0.01, b["x"] + b["width"] + 0.01
    changes = []
    err_ends = []

    def shift_path(m):
        d = m.group(2)
        v = [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e-?\d+)?", d)]
        if len(v) < 4 or len(v) % 2 or re.search(r"[CcQqAaHhVv]", d):
            return m.group(0)
        xs, ys = v[0::2], v[1::2]
        is_bar = (abs(min(xs) - b["x"]) < 0.01 and abs(max(xs) - min(xs) - b["width"]) < 0.01
                  and abs(max(ys) - b["y_bottom"]) < 0.01 and abs(min(ys) - old_top) < 0.01)
        vertical = max(xs) - min(xs) < 0.01 and x0 < xs[0] < x1 and len(xs) == 2
        if not (is_bar or vertical):
            return m.group(0)
        if is_bar:
            ys2 = [new_top if abs(y - old_top) < 0.01 else y for y in ys]
            kind = "bar"
        else:
            ys2 = [y + dy for y in ys]
            kind = "error_bar_line"
            err_ends.extend(ys)
        nd = " ".join(("M" if i == 0 else "L") + " %s %s" % (fmt(x), fmt(y)) for i, (x, y) in enumerate(zip(xs, ys2)))
        if d.strip().endswith(("z", "Z")):
            nd += " z"
        changes.append({"element": kind, "before": d.strip()[:120], "after": nd[:120]})
        return m.group(1) + nd + m.group(3)

    text = re.sub(r'(<path\b[^>]*?\bd=")([^"]*)("[^>]*>)', shift_path, text)

    def shift_use(m):
        x, y = float(m.group(2)), float(m.group(4))
        near = any(abs(y - e_) < 0.5 for e_ in err_ends) if err_ends else abs(y - old_top) < 0.3 * (b["y_bottom"] - old_top)
        if x0 < x < x1 and near:
            changes.append({"element": "cap_marker", "before": "x=%s y=%s" % (m.group(2), m.group(4)),
                            "after": "y=%s" % fmt(y + dy)})
            return m.group(1) + m.group(2) + m.group(3) + fmt(y + dy) + m.group(5)
        return m.group(0)
    text = re.sub(r'(<use\b[^>]*?\bx=")([-\d.e]+)("[^>]*?\by=")([-\d.e]+)(")', shift_use, text)
    changes.insert(0, {"bar": bar_index, "old_value": round((old_top - b["y_bottom"]) * slope, 4), "new_value": value,
                       "dy_pt": round(dy, 4)})
    return text, changes


def audit(path, values, ticks=None):
    root = ET.parse(path).getroot()
    bars = bar_shapes(root)
    # y tick labels: numeric texts sharing (almost) the same x, left of the bars
    cands = []
    for t in root.iter(NS + "text"):
        s = "".join(t.itertext()).strip().replace("−", "-")
        try:
            v = float(s)
        except ValueError:
            continue
        tr = t.get("transform") or ""
        m = re.search(r"translate\(\s*([-\d.e]+)[ ,]+([-\d.e]+)", tr)
        x, y = (float(m.group(1)), float(m.group(2))) if m else (float(t.get("x", 0)), float(t.get("y", 0)))
        cands.append((round(x), v, y))
    if not bars:
        print(json.dumps({"error": "no bar-like shapes found"}))
        return
    left = min(b["x"] for b in bars)
    cols = {}
    for x, v, y in cands:
        if x < left:
            cols.setdefault(x, []).append((v, y))
    if not cols:
        print(json.dumps({"error": "no numeric y tick labels found left of the bars"}))
        return
    col = max(cols.values(), key=len)
    (v1, y1), (v2, y2) = col[0], col[-1]
    # text baseline sits ~ one third of the font size below the tick; the offset cancels in the slope
    slope = (v2 - v1) / (y2 - y1)
    zero_y = y1 - v1 / slope
    rows = []
    bottom = max(b["y_bottom"] for b in bars)
    off = bottom - zero_y
    for i, b in enumerate(bars):
        drawn = (b["y_top"] - b["y_bottom"]) * slope
        src = values[i] if i < len(values) else None
        dev = None if src is None else abs(drawn - src) / (abs(v2 - v1) or 1)
        rows.append({"bar": i, "id": b["id"], "fill": b["fill"], "drawn_value": round(drawn, 4), "source_value": src,
                     "match": None if dev is None else dev < 0.01})
    if len(values) != len(bars):
        print("WARNING: %d source values given for %d bars - check the order/count" % (len(values), len(bars)))
    print(json.dumps({"file": path, "tick_scale_units_per_pt": slope, "baseline_offset_pt": round(off, 2),
                      "source_values_given": len(values),
                      "bars": rows, "n_mismatch": sum(1 for r in rows if r["match"] is False)}, indent=1))


def edit(src, dst, edits_path):
    raw = open(src, "rb").read()
    text = raw.decode("utf-8")
    edits = json.load(open(edits_path, encoding="utf-8"))
    log = []
    for e in edits:
        op = e.get("op")
        before = text
        if op == "text":
            pat = ">" + e["find"] + "<"
            n = text.count(pat)
            text = text.replace(pat, ">" + e["replace"] + "<")
            if n == 0:  # matplotlib also stores text in comments / aria; try attribute-free match
                n = text.count(e["find"])
                text = text.replace(e["find"], e["replace"])
        elif op == "attr":
            m = re.search(r'(<[^>]*\bid="%s"[^>]*>)' % re.escape(e["id"]), text)
            n = 0
            if m:
                tag = m.group(1)
                if re.search(r'\b%s="[^"]*"' % e["attr"], tag):
                    new = re.sub(r'\b%s="[^"]*"' % e["attr"], '%s="%s"' % (e["attr"], e["value"]), tag)
                else:
                    new = tag.replace("<", "<", 1).rstrip("/>").rstrip(">") + ' %s="%s"' % (e["attr"], e["value"]) + ("/>" if tag.endswith("/>") else ">")
                text = text.replace(tag, new, 1)
                n = 1
        elif op == "style":
            f = e["find_fill"]
            n = len(re.findall(r"fill:\s*%s" % re.escape(f), text, flags=re.I)) + text.count('fill="%s"' % f)
            text = re.sub(r"fill:\s*%s" % re.escape(f), "fill: %s" % e["value_fill"], text, flags=re.I)
            text = text.replace('fill="%s"' % f, 'fill="%s"' % e["value_fill"])
        elif op == "bar_value":
            text, ch = fix_bar(text, int(e["bar"]), float(e["value"]))
            n = sum(1 for c in ch if c.get("element"))
            e = dict(e, geometry_changes=ch)
        elif op == "italic":
            n = 0
            def _it(m):
                nonlocal n
                n += 1
                st = m.group(2)
                return m.group(1) + (st.rstrip("; ") + "; font-style: italic") + m.group(3)
            text = re.sub(r'(<text\b[^>]*?\bstyle=")([^"]*)("[^>]*>%s</text>)' % re.escape(e["find"]), _it, text)
        elif op == "size_mm":
            m = re.search(r'<svg\b[^>]*>', text)
            tag = m.group(0)
            vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', tag).group(1).split()]
            w_pt = float(e["width"]) / 25.4 * 72
            h_pt = w_pt * vb[3] / vb[2] if not e.get("height") else float(e["height"]) / 25.4 * 72
            new = re.sub(r'\bwidth="[^"]*"', 'width="%spt"' % fmt(w_pt), tag)
            new = re.sub(r'\bheight="[^"]*"', 'height="%spt"' % fmt(h_pt), new)
            text = text.replace(tag, new, 1)
            n = 1
        else:
            n = 0
        log.append({"edit": e, "occurrences_changed": n, "status": "applied" if n else "NOT FOUND"})
    out = text.encode("utf-8")
    ET.fromstring(out)  # still well-formed?
    open(dst, "wb").write(out)
    rec = {"source": src, "source_sha256": sha(raw), "output": dst, "output_sha256": sha(out),
           "bytes_before": len(raw), "bytes_after": len(out), "edits": log}
    json.dump(rec, open(dst + ".changes.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(json.dumps(rec, indent=1, ensure_ascii=False)[:5000])


def preview(svg, outdir):
    """SVG -> PDF + 300 dpi PNG with the first available converter (rsvg-convert, inkscape, LibreOffice+pdftoppm)."""
    import os, shutil, subprocess
    os.makedirs(outdir, exist_ok=True)
    stem = os.path.join(outdir, os.path.splitext(os.path.basename(svg))[0])
    done = []
    try:
        if shutil.which("rsvg-convert"):
            subprocess.run(["rsvg-convert", "-f", "pdf", "-o", stem + ".pdf", svg], timeout=50, check=True)
            subprocess.run(["rsvg-convert", "-d", "300", "-p", "300", "-o", stem + ".png", svg], timeout=50, check=True)
            done.append("rsvg-convert")
        elif shutil.which("inkscape"):
            subprocess.run(["inkscape", svg, "--export-filename=" + stem + ".pdf"], timeout=55, check=True)
            subprocess.run(["inkscape", svg, "--export-dpi=300", "--export-filename=" + stem + ".png"], timeout=55, check=True)
            done.append("inkscape")
        elif shutil.which("soffice") or shutil.which("libreoffice"):
            exe = shutil.which("soffice") or shutil.which("libreoffice")
            subprocess.run([exe, "--headless", "--convert-to", "pdf", "--outdir", outdir, svg], timeout=55,
                           check=True, capture_output=True)
            done.append("libreoffice")
            if shutil.which("pdftoppm"):
                subprocess.run(["pdftoppm", "-r", "300", "-png", "-singlefile", stem + ".pdf", stem], timeout=40, check=True)
                done.append("pdftoppm")
    except Exception as ex:
        done.append("FAILED: %s" % ex)
    made = [f for f in (stem + ".pdf", stem + ".png") if os.path.exists(f)]
    print(json.dumps({"svg": svg, "converters": done, "outputs": made,
                      "note": "preview of the edited SVG; fonts are substituted by the converter if the SVG's font is absent"}))


if __name__ == "__main__":
    a = sys.argv
    if len(a) >= 3 and a[1] == "inventory":
        inventory(a[2])
    elif len(a) >= 3 and a[1] == "audit":
        vals = []
        if "--values" in a:  # accepts "1,2,3" or "1 2 3" or "1, 2, 3"
            for tok in a[a.index("--values") + 1:]:
                if tok.startswith("--"):
                    break
                vals += [float(v) for v in tok.replace(",", " ").split()]
        if "--csv" in a and "--col" in a:  # values straight from the source table, in file order
            import csv as _csv
            with open(a[a.index("--csv") + 1], encoding="utf-8-sig", newline="") as f:
                vals = [float(r[a[a.index("--col") + 1]]) for r in _csv.DictReader(f)]
        if not vals:
            sys.exit("audit needs --values v1,v2,... or --csv FILE --col COLUMN (source values in bar order)")
        audit(a[2], vals)
    elif len(a) >= 4 and a[1] == "preview":
        preview(a[2], a[3])
    elif len(a) >= 5 and a[1] == "edit":
        edit(a[2], a[3], a[4])
    else:
        print(__doc__)
        sys.exit(2)
