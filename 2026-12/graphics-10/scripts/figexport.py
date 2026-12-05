#!/usr/bin/env python3
"""Deterministic figure export and file inspection for journal artwork tasks.

  figexport.py probe [INPUT_DIR]          summarise case.json, the contract and every input file
  figexport.py run PLAN.json              export every planned output, measure every file, write the check table
  figexport.py inspect FILE... [--width-mm W]   measure files and print JSON

Text-only workflow: every measurement comes from bytes, metadata, Poppler/MuPDF and pixel statistics.
"""
import argparse, csv, io, json, math, os, re, runpy, shutil, subprocess, sys, time
from pathlib import Path
from xml.etree import ElementTree as ET

MM_PER_IN = 25.4
PT_PER_MM = 72 / 25.4
LOG = []  # commands and decisions, saved for the reproducibility record


def note(msg):
    LOG.append(msg)
    print("  -", msg)


def tool(name, *args, timeout=60):
    if not shutil.which(name):
        return None
    r = subprocess.run([name, *map(str, args)], capture_output=True, text=True, timeout=timeout)
    return r.stdout if r.returncode == 0 else None


# ----------------------------------------------------------------------------------------- inspection
def sniff(raw):
    if raw.startswith(b"%PDF-"):
        return "PDF"
    if raw.startswith(b"%!PS"):
        return "EPS" if b"EPSF" in raw[:40] else "PS"
    if raw[:4] == b"\xc5\xd0\xd3\xc6":
        return "EPS"
    if raw.lstrip()[:5] in (b"<?xml", b"<svg ", b"<svg\n") or b"<svg" in raw[:400]:
        return "SVG"
    return None


def svg_len_mm(v):
    m = re.fullmatch(r"\s*([+\-\d.eE]+)\s*(px|pt|pc|in|mm|cm)?\s*", v or "")
    if not m:
        return None
    return float(m[1]) * {"px": 25.4 / 96, "pt": 25.4 / 72, "pc": 25.4 / 6, "in": 25.4, "mm": 1, "cm": 10}[m[2] or "px"]


def inspect_pdf(path, rep, width_mm=None):
    import fitz
    with fitz.open(path) as doc:
        rep["pages"] = doc.page_count
        boxes, min_font, min_lw, images, text_chars = [], None, None, [], 0
        for i, pg in enumerate(doc):
            boxes.append([round(pg.rect.width / PT_PER_MM, 2), round(pg.rect.height / PT_PER_MM, 2)])
            for b in pg.get_text("dict")["blocks"]:
                for line in b.get("lines", []):
                    for s in line["spans"]:
                        if s["text"].strip():
                            text_chars += len(s["text"].strip())
                            min_font = s["size"] if min_font is None else min(min_font, s["size"])
            for d in pg.get_drawings():
                if d.get("color") is not None and d.get("width"):
                    min_lw = d["width"] if min_lw is None else min(min_lw, d["width"])
            for info in pg.get_image_info(xrefs=True):
                bw = (info["bbox"][2] - info["bbox"][0]) / PT_PER_MM
                bh = (info["bbox"][3] - info["bbox"][1]) / PT_PER_MM
                if bw <= 0 or bh <= 0:
                    continue
                item = {"page": i + 1, "pixels": [info["width"], info["height"]], "placed_mm": [round(bw, 2), round(bh, 2)],
                        "effective_ppi": round(info["width"] / (bw / MM_PER_IN), 1)}
                meta = {x[0]: x for x in pg.get_images(full=True)}.get(info.get("xref"))
                if meta:  # (xref, smask, w, h, bpc, colorspace, alt, name, filter, ...)
                    item.update(bits_per_component=meta[4], colorspace=meta[5] or "?", filter=meta[8] or "none",
                                soft_mask=bool(meta[1]))
                if width_mm:  # ppi when the whole page is scaled to the requested width
                    scale = width_mm / (pg.rect.width / PT_PER_MM)
                    item["effective_ppi_at_target_width"] = round(item["effective_ppi"] / scale, 1)
                images.append(item)
        rep["page_size_mm"] = boxes
        rep["live_text_chars"] = text_chars
        rep["min_text_size_pt"] = round(min_font, 2) if min_font is not None else None
        rep["min_stroke_width_pt"] = round(min_lw, 3) if min_lw is not None else None
        rep["raster_images"] = images
    fonts = tool("pdffonts", path)
    if fonts is not None:
        rows = []
        for line in fonts.splitlines()[2:]:
            if not line.strip():
                continue
            m = re.match(r"(.+?)\s{2,}(Type 1C|Type 1|Type 3|TrueType \(CID\)|TrueType|CID Type 0C|CID Type 0|CID TrueType|Type 0C|Type 0|OpenType)?\s+(\S+(?: \S+)?)\s+(yes|no)\s+(yes|no)\s+(yes|no)", line)
            if m:
                rows.append({"name": m[1].strip(), "type": m[2] or "?", "embedded": m[4] == "yes", "subset": m[5] == "yes"})
            else:
                rows.append({"raw": line})
        rep["fonts"] = rows
    else:
        import fitz
        with fitz.open(path) as doc:
            fl = {}
            for pg in doc:
                for f in pg.get_fonts():
                    fl[f[3]] = {"name": f[3], "type": f[2], "embedded": f[1] not in ("n/a", "")}
        rep["fonts"] = list(fl.values())
        rep["fonts_source"] = "PyMuPDF (pdffonts missing)"
    rep["fonts_all_embedded"] = all(f.get("embedded", False) for f in rep["fonts"]) if rep["fonts"] else None
    rep["type3_fonts"] = [f["name"] for f in rep["fonts"] if f.get("type") == "Type 3"]


def inspect_svg(raw, rep):
    root = ET.fromstring(raw)
    tags = [e.tag.rsplit("}", 1)[-1] for e in root.iter()]
    rep.update(width_mm=svg_len_mm(root.get("width")), height_mm=svg_len_mm(root.get("height")), viewBox=root.get("viewBox"),
               live_text=tags.count("text"), raster_elements=tags.count("image"),
               external_refs=[v for e in root.iter() for k, v in e.attrib.items() if k.endswith("href") and not v.startswith(("data:", "#"))],
               font_families=sorted({e.get("font-family") for e in root.iter() if e.get("font-family")}))


def inspect_raster(path, rep, width_mm=None):
    from PIL import Image
    with Image.open(path) as im:
        rep.update(format=im.format, pixels=list(im.size), mode=im.mode, frames=getattr(im, "n_frames", 1),
                   bands=list(im.getbands()), icc_profile_bytes=len(im.info.get("icc_profile") or b""))
        dpi = im.info.get("dpi")
        if dpi:
            rep["dpi"] = [round(float(v), 2) for v in dpi]
            rep["physical_size_mm"] = [round(im.size[i] / float(dpi[i]) * MM_PER_IN, 2) if float(dpi[i]) else None for i in (0, 1)]
        else:
            rep["dpi"] = None
        if im.format == "TIFF":
            rep["compression"] = im.info.get("compression")
        if "A" in im.getbands() or "transparency" in im.info:
            a = im.convert("RGBA").getchannel("A").getextrema()
            rep["alpha_channel"] = True
            rep["alpha_range"] = list(a)
            rep["fully_opaque"] = a == (255, 255)
        else:
            rep["alpha_channel"] = False
            rep["fully_opaque"] = True
        g = im.convert("L")
        rep["gray_range"] = list(g.getextrema())
    if width_mm:
        rep["effective_ppi_at_target_width"] = round(rep["pixels"][0] / (width_mm / MM_PER_IN), 1)


def inspect(path, width_mm=None):
    path = Path(path)
    raw = path.read_bytes()
    rep = {"file": str(path), "bytes": len(raw), "MB": round(len(raw) / 1048576, 3), "extension": path.suffix.lower()}
    kind = sniff(raw)
    try:
        if kind == "PDF":
            rep["format"] = "PDF"
            inspect_pdf(path, rep, width_mm)
        elif kind == "SVG":
            rep["format"] = "SVG"
            inspect_svg(raw, rep)
        elif kind in ("EPS", "PS"):
            rep["format"] = kind
            m = re.search(rb"%%BoundingBox:\s*(-?\d+)\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)", raw[:4000])
            if m:
                x0, y0, x1, y1 = map(int, m.groups())
                rep["bbox_mm"] = [round((x1 - x0) / PT_PER_MM, 2), round((y1 - y0) / PT_PER_MM, 2)]
        else:
            inspect_raster(path, rep, width_mm)
    except Exception as e:  # report, never crash the batch
        rep["inspection_error"] = f"{type(e).__name__}: {e}"
    ext_ok = {"PDF": {".pdf"}, "SVG": {".svg"}, "EPS": {".eps", ".ps"}, "PS": {".ps"}, "TIFF": {".tif", ".tiff"},
              "PNG": {".png"}, "JPEG": {".jpg", ".jpeg"}}.get(rep.get("format"))
    if ext_ok is not None:
        rep["extension_matches_content"] = rep["extension"] in ext_ok
    return rep


# ----------------------------------------------------------------------------------------- export
SANS = ("sans", "arial", "helvetica", "dejavu sans", "liberation sans", "noto sans", "calibri", "verdana", "segoe", "roboto", "open sans", "source sans")
SERIF = ("times", "serif", "georgia", "cambria", "garamond", "liberation serif", "dejavu serif", "noto serif")
MONO = ("mono", "courier", "consolas", "menlo")


def base14_family(fam):
    f = (fam or "").lower()
    if any(k in f for k in MONO):
        return "Courier"
    if any(k in f for k in SANS):
        return "Helvetica"
    if any(k in f for k in SERIF):
        return "Times New Roman"
    return None


def _num(v, default=0.0):
    m = re.match(r"\s*([+\-]?[\d.]+(?:[eE][+\-]?\d+)?)", v or "")
    return float(m[1]) if m else default


def _dash_segments(points, pattern, closed=False):
    """Split a polyline into dash segments following an SVG dash pattern (user units)."""
    if closed and points and points[0] != points[-1]:
        points = points + [points[0]]
    pat = [p for p in pattern if p > 0] or [1]
    if len(pat) % 2:
        pat = pat * 2
    segs, idx, left, on = [], 0, pat[0], True
    cur = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        L = math.hypot(x1 - x0, y1 - y0); t = 0.0
        while L > 0 and t < L - 1e-9:
            step = min(left, L - t)
            xa, ya = x0 + (x1 - x0) * t / L, y0 + (y1 - y0) * t / L
            xb, yb = x0 + (x1 - x0) * (t + step) / L, y0 + (y1 - y0) * (t + step) / L
            if on:
                if not cur:
                    cur = [(xa, ya)]
                cur.append((xb, yb))
            t += step; left -= step
            if left <= 1e-9:
                if on and cur:
                    segs.append(cur); cur = []
                idx = (idx + 1) % len(pat); left = pat[idx]; on = not on
    if on and cur:
        segs.append(cur)
    return "".join("M" + " L".join(f"{x:.4f},{y:.4f}" for x, y in sg) for sg in segs)


def _path_points(d):
    """Points of a path made only of M/L/H/V/Z commands (absolute or relative); None for curves."""
    toks = re.findall(r"[MmLlHhVvZz]|[+\-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+\-]?\d+)?", d)
    if re.search(r"[CcSsQqTtAa]", d):
        return None
    pts, cmd, x, y, i, closed = [], None, 0.0, 0.0, 0, False
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t; i += 1
            if cmd in "Zz":
                closed = True
            continue
        if cmd in "MLml":
            dx, dy = float(toks[i]), float(toks[i + 1]); i += 2
            x, y = (x + dx, y + dy) if cmd.islower() else (dx, dy)
            if cmd in "Mm" and pts:
                return None  # several subpaths: leave untouched
            pts.append((x, y))
            if cmd == "M": cmd = "L"
            if cmd == "m": cmd = "l"
        elif cmd in "Hh":
            v = float(toks[i]); i += 1; x = x + v if cmd == "h" else v; pts.append((x, y))
        elif cmd in "Vv":
            v = float(toks[i]); i += 1; y = y + v if cmd == "v" else v; pts.append((x, y))
        else:
            return None
    return pts, closed


def _advance(text, el, size, parent_el=None):
    """Advance width of a text chunk in the base-14 face MuPDF substitutes (user units)."""
    import fitz
    fam = (el.get("font-family") or (parent_el.get("font-family") if parent_el is not None else "") or "").lower()
    bold = "bold" in ((el.get("font-weight") or (parent_el.get("font-weight") if parent_el is not None else "") or "")).lower()
    face = "cour" if any(k in fam for k in MONO) else ("tiro" if any(k in fam for k in SERIF) and not any(k in fam for k in SANS) else "helv")
    face = {"helv": "hebo", "tiro": "tibo", "cour": "cobo"}[face] if bold else face
    w = 0.0
    for ch in text:
        try:
            w += fitz.get_text_length(ch, fontname=face, fontsize=size) if ord(ch) < 256 else 0.556 * size
        except Exception:
            w += 0.556 * size
    return w


def _mupdf_text_and_dash_fixes(root):
    """Work around MuPDF SVG gaps: dashes drawn solid, baseline-shift ignored, tspan size leaking into the
    following text, rotated <text> with tspans misplaced. Geometry is preserved; only the encoding changes."""
    fixes = []
    ns = "{http://www.w3.org/2000/svg}"
    parent = {c: p for p in root.iter() for c in p}
    n_dash = n_bs = n_rot = n_anchor = 0
    for el in list(root.iter()):
        tag = el.tag.rsplit("}", 1)[-1]
        style = {k.strip(): v.strip() for k, v in (q.split(":", 1) for q in el.get("style", "").split(";") if ":" in q)}
        dash = style.get("stroke-dasharray", el.get("stroke-dasharray"))
        if dash and dash != "none" and tag in ("line", "polyline", "polygon", "path"):
            pat = [_num(v) for v in re.split(r"[ ,]+", dash.strip()) if v]
            if tag == "line":
                pts, closed = [(_num(el.get("x1")), _num(el.get("y1"))), (_num(el.get("x2")), _num(el.get("y2")))], False
            elif tag in ("polyline", "polygon"):
                nums = [float(v) for v in re.findall(r"[+\-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+\-]?\d+)?", el.get("points", ""))]
                pts, closed = list(zip(nums[0::2], nums[1::2])), tag == "polygon"
            else:
                r = _path_points(el.get("d", ""))
                if r is None:
                    continue
                pts, closed = r
            d = _dash_segments(pts, pat, closed)
            for k in ("x1", "y1", "x2", "y2", "points", "stroke-dasharray", "stroke-dashoffset"):
                el.attrib.pop(k, None)
            style.pop("stroke-dasharray", None); style.pop("stroke-dashoffset", None)
            if el.get("style") is not None:
                el.set("style", ";".join(f"{k}:{v}" for k, v in style.items()))
            el.tag = ns + "path" if el.tag.startswith(ns) else "path"
            el.set("d", d); el.set("fill", "none")
            n_dash += 1
        if tag == "text":
            base = _num(el.get("font-size"), 4.0)
            kids = list(el)
            if kids:
                # wrap every tail in its own tspan so a child's size/shift cannot leak into it
                for i, c in enumerate(kids):
                    shift = 0.0
                    bs = c.get("baseline-shift")
                    if bs:
                        shift = {"sub": 0.3 * base, "super": -0.4 * base}.get(bs, None)
                        if shift is None:
                            shift = -base * _num(bs) / 100 if bs.strip().endswith("%") else -_num(bs)
                        c.attrib.pop("baseline-shift")
                        c.set("dy", f"{shift:.4f}")
                        n_bs += 1
                    if c.tail and c.tail.strip():
                        t = ET.Element(c.tag)
                        for k in ("font-family", "font-weight", "font-style", "font-size", "fill"):
                            if el.get(k):
                                t.set(k, el.get(k))
                        if shift:
                            t.set("dy", f"{-shift:.4f}")
                        t.text = c.tail; c.tail = None
                        el.insert(list(el).index(c) + 1, t)
                    elif shift and i + 1 < len(kids):
                        nxt = kids[i + 1]
                        nxt.set("dy", f"{_num(nxt.get('dy')) - shift:.4f}")
                anchor = el.get("text-anchor") or {k.strip(): v.strip() for k, v in (q.split(":", 1) for q in el.get("style", "").split(";") if ":" in q)}.get("text-anchor")
                if anchor in ("middle", "end"):
                    w = _advance(el.text or "", el, base)
                    for c in el:
                        w += _advance(c.text or "", c, _num(c.get("font-size"), base), el)
                    x = _num(el.get("x"))
                    el.set("x", f"{x - (w / 2 if anchor == 'middle' else w):.4f}")
                    el.set("text-anchor", "start")
                    for c in el:
                        c.attrib.pop("text-anchor", None)
                    n_anchor += 1
                if el.get("transform"):
                    p = parent.get(el)
                    if p is not None:
                        g = ET.Element(ns + "g" if el.tag.startswith(ns) else "g")
                        g.set("transform", el.attrib.pop("transform"))
                        idx = list(p).index(el); p.remove(el); g.append(el); p.insert(idx, g)
                        n_rot += 1
    if n_dash: fixes.append(f"{n_dash} dashed strokes expanded into dash segments")
    if n_bs: fixes.append(f"{n_bs} baseline shifts converted to dy offsets")
    if n_anchor: fixes.append(f"{n_anchor} centred/end-anchored multi-part labels re-anchored from measured advance widths")
    if n_rot: fixes.append(f"{n_rot} transformed text elements wrapped in groups")
    return fixes


def normalise_svg(raw):
    """Materialise inherited font properties on every text run (MuPDF loses group-level fonts) and map
    families to the closest built-in face so sans text stays sans."""
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    root = ET.fromstring(raw)
    changed = []

    def walk(el, inh):
        vals = dict(inh)
        style = {k.strip(): v.strip() for k, v in (p.split(":", 1) for p in el.get("style", "").split(";") if ":" in p)}
        for key in ("font-family", "font-weight", "font-style", "font-size"):
            v = style.get(key, el.get(key))
            if v and v != "inherit":
                vals[key] = v
        if el.tag.rsplit("}", 1)[-1] in ("text", "tspan"):
            for key, v in vals.items():
                if key == "font-size" and (el.get(key) or style.get(key)):
                    continue
                if key == "font-family":
                    mapped = base14_family(v)
                    if mapped and mapped.lower() not in v.lower().split(",")[0]:
                        changed.append(f"{v} -> {mapped}")
                    v = mapped or v
                el.set(key, v)
                if key in style:
                    style.pop(key)
            if el.get("style") is not None:
                el.set("style", ";".join(f"{k}:{v}" for k, v in style.items()))
        for c in el:
            walk(c, vals)
    walk(root, {})
    fixes = _mupdf_text_and_dash_fixes(root)
    if fixes:
        note("MuPDF fallback pre-processing: " + "; ".join(fixes))
    if changed:
        note("SVG font families mapped to built-in faces for the MuPDF renderer: " + ", ".join(sorted(set(changed))))
    return ET.tostring(root, encoding="utf-8"), root


def rsvg_pdf(src, out_pdf):
    """Render SVG to a vector PDF with librsvg + cairo through ctypes (full SVG support: tspans, rotation,
    dashes, baseline shifts, CSS). Returns False when the libraries are missing."""
    import ctypes, ctypes.util
    try:
        rsvg = ctypes.CDLL(ctypes.util.find_library("rsvg-2") or "librsvg-2.so.2")
        cairo = ctypes.CDLL(ctypes.util.find_library("cairo") or "libcairo.so.2")
    except OSError:
        return False
    class GError(ctypes.Structure):
        _fields_ = [("domain", ctypes.c_uint32), ("code", ctypes.c_int), ("message", ctypes.c_char_p)]
    class Rect(ctypes.Structure):
        _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double), ("width", ctypes.c_double), ("height", ctypes.c_double)]
    vp = ctypes.c_void_p
    rsvg.rsvg_handle_new_from_file.restype = vp
    rsvg.rsvg_handle_new_from_file.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.POINTER(GError))]
    rsvg.rsvg_handle_render_document.restype = ctypes.c_int
    rsvg.rsvg_handle_render_document.argtypes = [vp, vp, ctypes.POINTER(Rect), ctypes.POINTER(ctypes.POINTER(GError))]
    cairo.cairo_pdf_surface_create.restype = vp
    cairo.cairo_pdf_surface_create.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
    cairo.cairo_create.restype = vp
    cairo.cairo_create.argtypes = [vp]
    for f in ("cairo_destroy", "cairo_surface_finish", "cairo_surface_destroy", "cairo_show_page"):
        getattr(cairo, f).argtypes = [vp]
    err = ctypes.POINTER(GError)()
    h = rsvg.rsvg_handle_new_from_file(str(Path(src).resolve()).encode(), ctypes.byref(err))
    if not h:
        note("librsvg could not parse the SVG: " + (err.contents.message.decode() if err else "unknown error"))
        return False
    root = ET.fromstring(Path(src).read_bytes())
    w, hgt = svg_len_mm(root.get("width")), svg_len_mm(root.get("height"))
    vb = [float(v) for v in re.split(r"[ ,]+", (root.get("viewBox") or "").strip()) if v]
    if not (w and hgt):
        if len(vb) == 4:
            w = w or vb[2] * 25.4 / 96; hgt = hgt or (w * vb[3] / vb[2])
        else:
            return False
    W, H = w * PT_PER_MM, hgt * PT_PER_MM
    surf = cairo.cairo_pdf_surface_create(str(out_pdf).encode(), W, H)
    cr = cairo.cairo_create(surf)
    ok = rsvg.rsvg_handle_render_document(h, cr, ctypes.byref(Rect(0, 0, W, H)), ctypes.byref(err))
    cairo.cairo_show_page(cr); cairo.cairo_destroy(cr); cairo.cairo_surface_finish(surf); cairo.cairo_surface_destroy(surf)
    return bool(ok) and Path(out_pdf).is_file() and Path(out_pdf).stat().st_size > 0


MUPDF_LIMITS = [(r"stroke-dasharray", "dashed strokes are drawn solid"), (r"baseline-shift", "sub/superscript baseline shifts are ignored"),
                (r"<text[^>]*rotate\(|transform=\"rotate\([^\"]*\)\"[^>]*>\s*[^<]*<tspan", "rotated text containing tspans is misplaced"),
                (r"<style", "CSS style sheets are only partly supported")]


def svg_to_pdf_bytes(src, work):
    """SVG -> vector PDF. Backends in order: CairoSVG, librsvg (ctypes), MuPDF (last resort, known gaps)."""
    import fitz
    out = Path(work) / (Path(src).stem + "_svg_master.pdf")
    try:
        import cairosvg
        cairosvg.svg2pdf(url=str(src), write_to=str(out))
        note("SVG -> PDF with CairoSVG (vector, live text, embedded fonts)")
        return out.read_bytes()
    except Exception:
        pass
    if rsvg_pdf(src, out):
        note("SVG -> PDF with librsvg + cairo (vector, live text, embedded fonts)")
        return out.read_bytes()
    raw_text = Path(src).read_text(encoding="utf-8", errors="replace")
    gaps = [msg for pat, msg in MUPDF_LIMITS if re.search(pat, raw_text) and "style" in pat]
    raw, root = normalise_svg(Path(src).read_bytes())
    with fitz.open("svg", raw) as d:
        pdf = d.convert_to_pdf()
    note("SVG -> PDF with MuPDF fallback (CairoSVG and librsvg unavailable)"
         + ("; MuPDF limits that affect THIS file: " + "; ".join(gaps) + ". Report them as unresolved content differences." if gaps else ""))
    return pdf


def matplotlib_master(src, out_pdf, width_mm, height_mm, min_font, min_line, max_font=None, scripts_min=False):
    """Run an author's matplotlib script unchanged (in a copy of its folder), then resize its figure to the
    target geometry, raise text and strokes below the minimums, embed TrueType fonts and save a vector PDF."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.figure import Figure
    from matplotlib.text import Text
    from matplotlib.lines import Line2D
    from matplotlib.collections import Collection
    from matplotlib.patches import Patch
    from matplotlib.spines import Spine
    src = Path(src).resolve()
    work = Path(out_pdf).resolve().parent / ("src_" + src.stem)
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(src.parent, work, ignore=shutil.ignore_patterns("*.tif", "*.tiff"))
    saved = []
    orig_savefig = Figure.savefig
    Figure.savefig = lambda self, *a, **k: saved.append(a[0] if a else k.get("fname"))
    plt.show = lambda *a, **k: None
    cwd = os.getcwd()
    os.chdir(work)
    sys.argv = [str(work / src.name)]
    try:
        runpy.run_path(str(work / src.name), run_name="__main__")
    finally:
        os.chdir(cwd)
        Figure.savefig = orig_savefig
    figs = [plt.figure(n) for n in plt.get_fignums()]
    if not figs:
        raise SystemExit("the script created no matplotlib figure")
    if len(figs) > 1:
        note(f"script created {len(figs)} figures; exporting the last one (pass --figure to choose)")
    fig = figs[-1]
    note(f"author's script ran unchanged; its own savefig calls were suppressed: {saved}")
    w_in, h_in = fig.get_size_inches()
    note(f"original figure size {w_in:.2f} x {h_in:.2f} in ({w_in*25.4:.1f} x {h_in*25.4:.1f} mm)")
    if height_mm is None:
        height_mm = width_mm * h_in / w_in
    fig.set_size_inches(width_mm / MM_PER_IN, height_mm / MM_PER_IN)
    raised_f, capped_f = 0, 0
    for ax in fig.axes:  # make tick labels real Text objects at their current size
        for axis in (ax.xaxis, ax.yaxis):
            size = axis.get_ticklabels()[0].get_fontsize() if axis.get_ticklabels() else matplotlib.rcParams["xtick.labelsize"]
            size = float(size) if not isinstance(size, str) else matplotlib.font_manager.FontProperties(size=size).get_size_in_points()
            new = size
            if min_font and new < min_font: new = min_font
            if max_font and new > max_font: new = max_font
            axis.set_tick_params(labelsize=new)
    for t in fig.findobj(Text):
        txt = t.get_text()
        if not txt.strip():
            continue
        size = t.get_fontsize()
        floor = min_font or 0
        if scripts_min and min_font and re.search(r"\$[^$]*[_^][^$]*\$", txt):
            floor = min_font / 0.7  # mathtext sets sub/superscripts at ~70 % of the base size
        if floor and size < floor - 1e-9:
            t.set_fontsize(floor); raised_f += 1
        elif max_font and size > max(max_font, floor) + 1e-9:
            t.set_fontsize(max(max_font, floor)); capped_f += 1
    raised_l = 0
    if min_line:
        for o in fig.findobj(Line2D):
            if 0 < o.get_linewidth() < min_line and o.get_linestyle() not in ("None", ""):
                o.set_linewidth(min_line); raised_l += 1
            if o.get_marker() not in (None, "None", "") and 0 < o.get_markeredgewidth() < min_line:
                o.set_markeredgewidth(min_line)
        for o in fig.findobj(Collection):
            lw = o.get_linewidths()
            if len(lw) and any(0 < x < min_line for x in lw):
                o.set_linewidths([max(x, min_line) if x > 0 else x for x in lw]); raised_l += 1
        for o in fig.findobj(Spine):
            if 0 < o.get_linewidth() < min_line:
                o.set_linewidth(min_line); raised_l += 1
        for ax in fig.axes:
            ax.tick_params(width=max(min_line, matplotlib.rcParams["xtick.major.width"]))
    note(f"text objects raised to the {min_font} pt minimum: {raised_f}; capped at {max_font} pt: {capped_f}; strokes raised to {min_line} pt: {raised_l}")
    try:
        fig.set_layout_engine("constrained")
    except Exception:
        fig.tight_layout()
    matplotlib.rcParams.update({"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none"})
    fig.savefig(out_pdf, format="pdf")  # exact figure size, no bbox_inches='tight' (keeps the page size)
    plt.close("all")
    note(f"vector master written with TrueType (Type 42) fonts: {out_pdf}")
    return width_mm, height_mm


MASTERS = {}


def vector_master(src, width_mm, height_mm, page, work, min_font=None, min_line=None, background=None, max_font=None, scripts_min=False):
    key = (str(src), width_mm, height_mm, page, min_font, min_line, background, max_font, scripts_min)
    if key not in MASTERS:
        MASTERS[key] = _vector_master(src, width_mm, height_mm, page, work, min_font, min_line, background, max_font, scripts_min)
    return MASTERS[key]


def _vector_master(src, width_mm, height_mm, page, work, min_font=None, min_line=None, background=None, max_font=None, scripts_min=False):
    """Return a one-page vector PDF (bytes) at exactly width x height mm, plus its height."""
    import fitz
    src = Path(src)
    kind = sniff(src.read_bytes()[:600]) if src.suffix.lower() != ".py" else "PY"
    if kind == "PY":
        out = Path(work) / f"{src.stem}_master.pdf"
        _, height_mm = matplotlib_master(src, out, width_mm, height_mm, min_font, min_line, max_font, scripts_min)
        pdf = out.read_bytes()
    elif kind == "SVG":
        pdf = svg_to_pdf_bytes(src, work)
    elif kind == "PDF":
        pdf = src.read_bytes()
    elif kind in ("EPS", "PS"):
        out = Path(work) / f"{src.stem}_eps.pdf"
        if not shutil.which("gs"):
            raise SystemExit("EPS source needs Ghostscript (gs)")
        subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dEPSCrop", "-sDEVICE=pdfwrite", f"-sOutputFile={out}", str(src)], check=True)
        note(f"EPS converted with Ghostscript pdfwrite: gs -dEPSCrop -sDEVICE=pdfwrite {src}")
        pdf = out.read_bytes()
    else:
        return None, height_mm
    with fitz.open("pdf", pdf) as doc:
        pg = doc[page - 1]
        sw, sh = pg.rect.width, pg.rect.height
        if height_mm is None:
            height_mm = width_mm * sh / sw
        W, H = width_mm * PT_PER_MM, height_mm * PT_PER_MM
        if abs(W - sw) < 0.05 and abs(H - sh) < 0.05 and doc.page_count == 1 and not background:
            return pdf, height_mm
        scale = min(W / sw, H / sh)
        if abs(sh / sw - H / W) > 0.005:
            note(f"source aspect {sh/sw:.4f} differs from target {H/W:.4f}: fitted without stretching, centred with white margins")
        with fitz.open() as res:
            p = res.new_page(width=W, height=H)
            if background:
                from PIL import ImageColor
                p.draw_rect(p.rect, color=None, fill=[v / 255 for v in ImageColor.getrgb(background)])
            w, h = sw * scale, sh * scale
            p.show_pdf_page(fitz.Rect((W - w) / 2, (H - h) / 2, (W + w) / 2, (H + h) / 2), doc, page - 1)
            note(f"page {page} placed as vector content on a {width_mm:.2f} x {height_mm:.2f} mm page (scale {scale:.4f})")
            return res.tobytes(garbage=3, deflate=True), height_mm


def rasterize(pdf_bytes, px_w, px_h):
    import fitz
    from PIL import Image
    with fitz.open("pdf", pdf_bytes) as doc:
        pg = doc[0]
        pix = pg.get_pixmap(matrix=fitz.Matrix(px_w / pg.rect.width, px_h / pg.rect.height), alpha=True)
        im = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGBA")
    if im.size != (px_w, px_h):
        im = im.resize((px_w, px_h), Image.Resampling.LANCZOS)
    return im


def finish_raster(im, spec, dest):
    from PIL import Image
    mode = (spec.get("mode") or "RGB").upper()
    bg = spec.get("background", "white")
    if im.mode != "RGBA":
        im = im.convert("RGBA")
    keep_alpha = spec.get("transparent", False)
    if not keep_alpha:
        im = Image.alpha_composite(Image.new("RGBA", im.size, bg), im)
    if mode in ("RGB", "RGBA"):
        out = im if (keep_alpha and mode == "RGBA") else im.convert("RGB")
    elif mode in ("L", "GRAY", "GREY", "GRAYSCALE"):
        out = im.convert("L")
    elif mode in ("1", "BW", "BITMAP", "LINEART"):
        thr = int(spec.get("threshold", 128))
        out = im.convert("L").point(lambda v: 255 if v >= thr else 0).convert("1", dither=Image.Dither.NONE)
    elif mode == "CMYK":
        icc = spec.get("icc_profile")
        if icc and Path(icc).is_file():
            from PIL import ImageCms
            srgb = ImageCms.createProfile("sRGB")
            out = ImageCms.profileToProfile(im.convert("RGB"), srgb, icc, outputMode="CMYK")
            out.info["icc_profile"] = Path(icc).read_bytes()
            note(f"CMYK conversion through ICC profile {icc}")
        else:
            out = im.convert("RGB").convert("CMYK")
            note("CMYK by naive conversion (no ICC profile given): colour appearance not managed")
    else:
        raise SystemExit(f"unsupported mode {mode}")
    dpi = float(spec["dpi"])
    fmt = Path(dest).suffix.lower()
    kw = {"dpi": (dpi, dpi)}
    if fmt in (".tif", ".tiff"):
        comp = (spec.get("compression") or "lzw").lower()
        kw["compression"] = {"lzw": "tiff_lzw", "none": None, "zip": "tiff_adobe_deflate", "deflate": "tiff_adobe_deflate",
                             "packbits": "packbits", "group4": "group4", "ccitt": "group4"}.get(comp, comp)
        if kw["compression"] == "group4" and out.mode != "1":
            raise SystemExit("Group 4 compression needs mode 1")
        if kw["compression"] is None:
            kw.pop("compression")
        if out.info.get("icc_profile"):
            kw["icc_profile"] = out.info["icc_profile"]
        out.save(dest, format="TIFF", **kw)
    elif fmt == ".png":
        out.save(dest, format="PNG", optimize=True, **kw)
    elif fmt in (".jpg", ".jpeg"):
        q = int(spec.get("jpeg_quality", 95))
        out.convert("RGB" if out.mode not in ("L", "CMYK") else out.mode).save(dest, format="JPEG", quality=q, subsampling=0, **kw)
        if spec.get("max_mb"):
            while Path(dest).stat().st_size > spec["max_mb"] * 1048576 and q > 60:
                q -= 5
                out.convert("RGB").save(dest, format="JPEG", quality=q, subsampling=0, **kw)
            note(f"JPEG quality {q}")
    else:
        raise SystemExit(f"unsupported raster extension {fmt}")
    return out


def export_one(spec, outdir, work):
    from PIL import Image
    dest = Path(outdir) / spec["file"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = Path(spec["source"])
    width = float(spec["width_mm"])
    height = float(spec["height_mm"]) if spec.get("height_mm") else None
    page = int(spec.get("page", 1))
    fmt = dest.suffix.lower()
    t0 = time.time()
    pdf, height = vector_master(src, width, height, page, work, spec.get("min_font_pt"), spec.get("min_line_pt"),
                                spec.get("background") if fmt == ".pdf" and spec.get("pdf_background") else None,
                                spec.get("max_font_pt"), spec.get("scripts_min", False))
    spec["_height_mm"] = height
    if pdf is None:  # raster source
        with Image.open(src) as im0:
            im0.load()
            sw, sh = im0.size
            if height is None:
                height = width * sh / sw
                spec["_height_mm"] = height
            dpi = float(spec.get("dpi") or 300)
            pw, ph = math.ceil(width / MM_PER_IN * dpi - 1e-9), math.ceil(height / MM_PER_IN * dpi - 1e-9)
            note(f"raster source {src.name} {sw}x{ph and sh} px resampled to {pw}x{ph} px; upsampling factor {pw/sw:.2f} "
                 f"({'adds no detail' if pw > sw else 'downsampling'})")
            im = im0.convert("RGBA").resize((pw, ph), Image.Resampling.LANCZOS)
        if fmt == ".pdf":
            import fitz
            with fitz.open() as res:
                p = res.new_page(width=width * PT_PER_MM, height=height * PT_PER_MM)
                b = io.BytesIO(); im.convert("RGB").save(b, format="PNG")
                p.insert_image(p.rect, stream=b.getvalue())
                res.save(dest)
            note("PDF from a raster source wraps a bitmap: it is not vector artwork")
        else:
            finish_raster(im, spec, dest)
    elif fmt == ".pdf":
        Path(dest).write_bytes(pdf)
    elif fmt == ".svg":
        import fitz
        with fitz.open("pdf", pdf) as d:
            Path(dest).write_text(d[0].get_svg_image(text_as_path=False), encoding="utf-8")
        note("SVG written from the vector master with MuPDF (text kept as text)")
    elif fmt in (".eps", ".ps"):
        tmp = Path(work) / (dest.stem + "_tmp.pdf"); tmp.write_bytes(pdf)
        if not shutil.which("gs"):
            raise SystemExit("EPS output needs Ghostscript (gs)")
        subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=eps2write", f"-sOutputFile={dest}", str(tmp)], check=True)
        note(f"EPS written with Ghostscript eps2write")
    else:
        dpi = float(spec["dpi"])
        pw, ph = math.ceil(width / MM_PER_IN * dpi - 1e-9), math.ceil(height / MM_PER_IN * dpi - 1e-9)
        im = rasterize(pdf, pw, ph)
        finish_raster(im, spec, dest)
        Path(work, dest.stem + "_vector_master.pdf").write_bytes(pdf)
    note(f"exported {dest.name} from {src} ({time.time()-t0:.1f} s)")
    return dest


# ----------------------------------------------------------------------------------------- checks
def fmt_num(v, unit=""):
    if v is None:
        return "not measured"
    if isinstance(v, float):
        v = round(v, 2)
    return f"{v}{(' ' + unit) if unit else ''}"


def build_checks(rep, spec):
    """Rows of (check, required, measured, pass, note) for one file against one spec."""
    rows = []
    def add(check, req, meas, ok, n=""):
        rows.append({"file": Path(rep["file"]).name, "check": check, "required": req, "measured": meas,
                     "pass": (None if ok is None else bool(ok)), "note": n})
    fmt = rep.get("format")
    want_fmt = {".pdf": "PDF", ".tif": "TIFF", ".tiff": "TIFF", ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG",
                ".svg": "SVG", ".eps": "EPS"}.get(Path(spec["file"]).suffix.lower())
    add("format", want_fmt, fmt, fmt == want_fmt)
    if rep.get("inspection_error"):
        add("readable", "file opens", rep["inspection_error"], False)
        return rows
    W = float(spec["width_mm"]); H = spec.get("height_mm") or spec.get("_height_mm")
    if fmt == "PDF":
        if "pages" in spec or True:
            add("page count", spec.get("pages", 1), rep["pages"], rep["pages"] == spec.get("pages", 1))
        for i, (pw, ph) in enumerate(rep["page_size_mm"]):
            ok = abs(pw - W) <= 0.5 and (H is None or abs(ph - float(H)) <= 0.5)
            add(f"page {i+1} size", f"{W:g} x {float(H):.2f} mm" if H else f"{W:g} mm wide", f"{pw:.2f} x {ph:.2f} mm", ok)
        emb = rep.get("fonts_all_embedded")
        add("fonts embedded", "all embedded", "no fonts (text outlined or absent)" if emb is None else
            ("all embedded" if emb else "not embedded: " + ", ".join(f["name"] for f in rep["fonts"] if not f.get("embedded"))),
            True if emb is None and not spec.get("live_text") else emb)
        types = sorted({f.get("type", "?") for f in rep.get("fonts", [])})
        if spec.get("no_type3", True):
            add("font types (no Type 3)", "TrueType/Type 1/CID, no Type 3", ", ".join(types) or "none", not rep["type3_fonts"],
                "" if not rep["type3_fonts"] else "Type 3 fonts: " + ", ".join(rep["type3_fonts"]))
        if spec.get("live_text", True):
            add("live (selectable) text", "present", f"{rep['live_text_chars']} characters", rep["live_text_chars"] > 0)
        if spec.get("no_raster", True):
            n = len(rep["raster_images"])
            add("embedded raster images", "none (vector artwork)", n, n == 0)
        if spec.get("min_font_pt"):
            mf = rep.get("min_text_size_pt")
            add("smallest text size", f">= {spec['min_font_pt']} pt", fmt_num(mf, "pt"), None if mf is None else mf >= spec["min_font_pt"] - 0.05,
                "sub/superscripts are set smaller than their base text" if mf is not None and mf < spec["min_font_pt"] else "")
        if spec.get("min_line_pt"):
            ml = rep.get("min_stroke_width_pt")
            add("thinnest stroke", f">= {spec['min_line_pt']} pt", fmt_num(ml, "pt"), None if ml is None else ml >= spec["min_line_pt"] - 0.005)
    elif fmt in ("TIFF", "PNG", "JPEG"):
        dpi_req = float(spec.get("dpi") or 0)
        px = rep["pixels"]; dpi = rep.get("dpi")
        Hf = float(H) if H else None
        need_w = math.ceil(W / MM_PER_IN * dpi_req - 1e-9) if dpi_req else None
        add("pixel width", f">= {need_w} px ({W:g} mm at {dpi_req:g} dpi)" if need_w else "-", px[0], px[0] >= need_w if need_w else None)
        if Hf and dpi_req:
            need_h = math.ceil(Hf / MM_PER_IN * dpi_req - 1e-9)
            add("pixel height", f">= {need_h} px ({Hf:.2f} mm at {dpi_req:g} dpi)", px[1], px[1] >= need_h - 1)
        if dpi_req:
            add("resolution metadata", f">= {dpi_req:g} dpi", "missing" if not dpi else f"{dpi[0]:g} x {dpi[1]:g} dpi",
                bool(dpi) and min(dpi) >= dpi_req - (0.5 if fmt == "PNG" else 0.01), "PNG stores dots per metre; 0.5 dpi rounding tolerated" if fmt == "PNG" else "")
        if dpi:
            pw_mm, ph_mm = rep["physical_size_mm"]
            add("physical size from metadata", f"{W:g} x {Hf:.2f} mm" if Hf else f"{W:g} mm wide", f"{pw_mm} x {ph_mm} mm",
                abs(pw_mm - W) <= 0.5 and (Hf is None or abs(ph_mm - Hf) <= 0.5))
        if Hf:
            add("aspect ratio (h/w)", f"{Hf/W:.4f}", f"{px[1]/px[0]:.4f}", abs(px[1] / px[0] - Hf / W) < 0.005)
        mode_req = (spec.get("mode") or "").upper()
        if mode_req:
            alias = {"GRAY": "L", "GREY": "L", "GRAYSCALE": "L", "BW": "1", "BITMAP": "1", "LINEART": "1"}
            mr = alias.get(mode_req, mode_req)
            add("colour mode", mr, rep["mode"], rep["mode"] == mr)
        if not spec.get("transparent", False):
            add("alpha channel / opacity", "no alpha channel, opaque", "alpha channel present" if rep["alpha_channel"] else "no alpha channel",
                not rep["alpha_channel"], f"alpha range {rep.get('alpha_range')}" if rep["alpha_channel"] else "")
        if fmt == "TIFF" and spec.get("compression"):
            want = {"lzw": "tiff_lzw", "zip": "tiff_adobe_deflate", "deflate": "tiff_adobe_deflate", "none": "raw",
                    "group4": "group4", "packbits": "packbits"}.get(spec["compression"].lower(), spec["compression"])
            add("compression", spec["compression"].upper(), rep.get("compression"), rep.get("compression") == want)
        if fmt == "TIFF":
            add("frames/pages", 1, rep.get("frames"), rep.get("frames") == 1)
        if spec.get("icc_profile") or spec.get("require_icc"):
            add("ICC profile", "embedded", f"{rep['icc_profile_bytes']} bytes", rep["icc_profile_bytes"] > 0)
        add("not blank", "dark content present", f"gray range {rep['gray_range']}", rep["gray_range"][0] < 200)
    if spec.get("max_mb"):
        add("file size", f"<= {spec['max_mb']} MB", f"{rep['MB']} MB", rep["MB"] <= float(spec["max_mb"]))
    if rep.get("extension_matches_content") is not None:
        add("extension matches content", "yes", "yes" if rep["extension_matches_content"] else "no", rep["extension_matches_content"])
    return rows


def content_similarity(a_pdf_or_img, b_img_path, size=600):
    """Correlation of grayscale thumbnails: output raster vs its vector master (same geometry)."""
    try:
        import numpy as np
        from PIL import Image
        b = Image.open(b_img_path).convert("L")
        a = a_pdf_or_img.convert("L").resize(b.size) if not isinstance(a_pdf_or_img, (str, Path)) else Image.open(a_pdf_or_img).convert("L").resize(b.size)
        h = round(size * b.height / b.width)
        x = np.asarray(a.resize((size, h)), float).ravel(); y = np.asarray(b.resize((size, h)), float).ravel()
        if x.std() == 0 or y.std() == 0:
            return None
        return float(np.corrcoef(x, y)[0, 1])
    except Exception:
        return None


SYN = {"file": ("file", "filename", "name", "path", "deliverable", "文件"), "check": ("check", "item", "property", "requirement_name", "检查项", "项目"),
       "required": ("required", "requirement", "spec", "limit", "expected", "要求", "要求值"), "measured": ("measured", "actual", "value", "实测", "实测值"),
       "pass": ("pass", "ok", "passed", "result", "status", "outcome", "是否通过", "结果"), "note": ("note", "notes", "remediation", "comment", "action", "备注", "说明")}


def canon(col):
    c = col.strip().lower()
    for k, names in SYN.items():
        if c in names:
            return k
    return None


def cell(r, col, style="word"):
    k = canon(col)
    v = r.get(k) if k else r.get(col, "")
    if k == "pass":
        return {True: "pass", False: "fail", None: "not measured"}[v] if style == "word" else {True: "yes", False: "no", None: "n/a"}[v]
    return "" if v is None else v


def write_table(rows, path, columns=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower()
    cols = columns or ["file", "check", "required", "measured", "pass", "note"]
    if "check" not in [canon(c) for c in cols]:  # no column for the check name: prefix it to the requirement
        rows = [dict(r, required=f"{r['check']}: {r['required']}") for r in rows]
    if ext == ".csv":
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(cols)
            for r in rows:
                w.writerow([cell(r, c, "yesno") for c in cols])
    elif ext in (".md", ".txt"):
        lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for r in rows:
            lines.append("| " + " | ".join(str(cell(r, c)).replace("|", "/") for c in cols) + " |")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_result(plan, outdir, rows, table_file):
    case_path = Path(plan.get("case_json", "/input/case.json"))
    if not case_path.is_file():
        return None
    case = json.loads(case_path.read_text(encoding="utf-8"))
    res_path = outdir / "result.json"
    old = {}
    if res_path.is_file():
        try:
            old = json.loads(res_path.read_text(encoding="utf-8"))
        except Exception:
            old = {}
    res = {"case_id": case.get("case_id", plan.get("case_id"))}
    missing = []
    for key, spec in (case.get("output_contract") or {}).items():
        val = spec.get("value") if isinstance(spec, dict) else spec
        res[key] = val
        if spec.get("type", "path") == "path" and val and not (outdir / val).is_file():
            missing.append(val)
    fails = [r for r in rows if r["pass"] is False and not str(r["file"]).startswith("/input")]
    res["status"] = "partial" if (missing or fails) else "completed"
    res["checks_summary"] = {"checks": len(rows), "passed": sum(r["pass"] is True for r in rows),
                             "failed": sum(r["pass"] is False for r in rows), "not_measured": sum(r["pass"] is None for r in rows),
                             "failed_on_deliverables": [f"{r['file']}: {r['check']}" for r in fails]}
    if table_file:
        res["check_table"] = table_file
    for k, v in old.items():  # keep fields the agent added (e.g. notes, issues)
        res.setdefault(k, v)
    res_path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    if missing:
        print("result.json written; contract files not yet present: " + ", ".join(missing))
    return res_path


# ----------------------------------------------------------------------------------------- commands
def source_rows(path, specs, reports, only_bitmaps=False):
    """Facts about a master/source file that limit what any export can deliver."""
    rep = inspect(path, float(specs[0]["width_mm"]) if specs else None); reports.setdefault(str(path), rep)
    rows = []
    def add(check, req, meas, ok, n=""):
        rows.append({"file": str(path), "check": check, "required": req, "measured": meas, "pass": ok, "note": n})
    if not only_bitmaps:
        add("source format", "-", rep.get("format"), None)
        if rep.get("format") == "PDF":
            add("source pages", "-", rep["pages"], None)
            for i, (w, h) in enumerate(rep["page_size_mm"]):
                add(f"source page {i+1} size", "-", f"{w} x {h} mm", None,
                    f"scaled to {specs[0]['width_mm']:g} mm wide: factor {specs[0]['width_mm']/w:.4f}" if specs else "")
            fonts = ", ".join(f"{f.get('name')} [{f.get('type')}{'' if f.get('embedded') else ', NOT embedded'}]" for f in rep.get("fonts", []))
            add("source fonts", "embedded; no Type 3 for vector deliverables", fonts or "none",
                None if not rep.get("type3_fonts") and rep.get("fonts_all_embedded") is not False else False,
                "Type 3 = glyphs stored as PDF drawing procedures instead of a real font program (matplotlib's default pdf.fonttype 3); many journals reject them. They survive any vector re-export of this PDF; only a re-export from the plotting source with TrueType (pdf.fonttype 42) fixes them. Harmless in raster outputs, where text is rasterised" if rep.get("type3_fonts") else "")
        elif rep.get("pixels"):
            add("source pixels", "-", f"{rep['pixels'][0]} x {rep['pixels'][1]} px, {rep.get('mode')}, dpi {rep.get('dpi')}", None)
    for spec in specs or [{}]:
        if not spec.get("dpi"):
            continue
        if rep.get("format") == "PDF":
            for im in rep.get("raster_images", []):
                if im["page"] != int(spec.get("page", 1)):
                    continue
                e = im.get("effective_ppi_at_target_width", im["effective_ppi"])
                desc = f", {im.get('colorspace', '?')} {im.get('bits_per_component', '?')} bit/component, filter {im.get('filter', '?')}" if "colorspace" in im else ""
                add(f"embedded bitmap, page {im['page']} (limits {spec['file']})", f">= {spec['dpi']:g} ppi of real detail at {spec['width_mm']:g} mm",
                    f"{im['pixels'][0]} x {im['pixels'][1]} px{desc}, placed {im['placed_mm'][0]} x {im['placed_mm'][1]} mm ({im['effective_ppi']} ppi in the master) = {e} ppi at final size", e >= float(spec["dpi"]),
                    "" if e >= float(spec["dpi"]) else "the export reaches the pixel count only by upsampling, which adds no detail; ask the author for the original image")
        elif rep.get("pixels"):
            e = rep["pixels"][0] / (float(spec["width_mm"]) / MM_PER_IN)
            add(f"source raster resolution (limits {spec['file']})", f">= {spec['dpi']:g} ppi at {spec['width_mm']:g} mm", f"{e:.1f} ppi", e >= float(spec["dpi"]),
                "" if e >= float(spec["dpi"]) else "upsampling meets the pixel count but adds no detail")
    return rows


def cmd_probe(args):
    inp = Path(args.input)
    case = json.loads((inp / "case.json").read_text()) if (inp / "case.json").is_file() else {}
    print("case_id:", case.get("case_id"))
    print("output_root:", case.get("output_root", "/app/output"))
    print("output_contract:")
    for k, v in (case.get("output_contract") or {}).items():
        print(f"  {k}: {v.get('value')} (required={v.get('required')})")
    tm = inp / "task.md"
    if tm.is_file():
        t = tm.read_text(encoding="utf-8", errors="replace")
        nums = sorted(set(re.findall(r"\d+(?:\.\d+)?\s*(?:mm|cm|dpi|ppi|pt|MB|KB|px|英寸|inch)", t)))
        print("numbers with units in task.md:", ", ".join(nums))
    print("input files:")
    for p in sorted(inp.rglob("*")):
        if p.is_file() and p.name not in ("case.json",):
            if p.suffix.lower() in (".md", ".txt", ".json", ".csv", ".py", ".yaml", ".yml", ".tsv", ".r", ".m", ".ipynb", ".xy", ".dat"):
                t = p.read_text(encoding="utf-8", errors="replace")
                lines = t.splitlines()
                print(f"  {p}: text, {len(lines)} lines" + (" (first 60 shown)" if len(lines) > 60 else ""))
                print("    | " + "\n    | ".join(l[:200] for l in lines[:60]))
                continue
            rep = inspect(p, args.width_mm)
            keep = {k: rep[k] for k in rep if k not in ("file", "extension")}
            if "fonts" in keep:
                keep["fonts"] = [f"{f.get('name')} [{f.get('type')}{', embedded' if f.get('embedded') else ', NOT embedded'}]" for f in keep["fonts"]]
            print(f"  {p}: " + json.dumps(keep, ensure_ascii=False))
    print("Next: write /app/work/plan.json (see SKILL.md) and run: python3 " + str(Path(__file__).resolve()) + " run /app/work/plan.json")


def cmd_run(args):
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    outdir = Path(plan.get("output_root", "/app/output"))
    work = Path(plan.get("work_dir", "/app/work")); work.mkdir(parents=True, exist_ok=True)
    outdir.mkdir(parents=True, exist_ok=True)
    rows, reports, sims = [], {}, {}
    for spec in plan["outputs"]:
        print(f"[export] {spec['file']}")
        try:
            dest = export_one(spec, outdir, work)
        except SystemExit as e:
            note(f"EXPORT FAILED for {spec['file']}: {e}"); continue
        except Exception as e:
            note(f"EXPORT FAILED for {spec['file']}: {type(e).__name__}: {e}"); continue
    for spec in plan["outputs"]:
        dest = outdir / spec["file"]
        if not dest.is_file():
            rows.append({"file": spec["file"], "check": "file exists", "required": "yes", "measured": "missing", "pass": False, "note": ""})
            continue
        rep = inspect(dest, float(spec["width_mm"])); reports[spec["file"]] = rep
        rows += build_checks(rep, spec)
        mpdf = work / (dest.stem + "_vector_master.pdf")
        if rep.get("format") in ("TIFF", "PNG", "JPEG") and mpdf.is_file():
            ref = rasterize(mpdf.read_bytes(), 800, max(1, round(800 * rep["pixels"][1] / rep["pixels"][0])))
            from PIL import Image
            ref = Image.alpha_composite(Image.new("RGBA", ref.size, "white"), ref)
            s = content_similarity(ref, dest)
            sims[spec["file"]] = s
            rows.append({"file": spec["file"], "check": "content matches vector master", "required": "correlation >= 0.95",
                         "measured": fmt_num(s), "pass": None if s is None else s >= 0.95, "note": "grayscale thumbnails at 800 px width"})
    sources_done = set()
    for item in plan.get("inspect_inputs", []):
        p = Path(item["file"])
        against = next((s for s in plan["outputs"] if s["file"] == item.get("against")), None)
        if item.get("role", "rejected" if against else "source") == "source" or against is None:
            continue
        spec = dict(against); spec.update({k: v for k, v in item.items() if k not in ("file", "against", "role")})
        rep = inspect(p, float(spec["width_mm"])); reports[str(p)] = rep
        r = build_checks(rep, spec)
        if rep.get("pixels"):
            r.append({"check": "effective resolution at final width", "required": f">= {spec.get('dpi')} ppi at {spec['width_mm']} mm",
                      "measured": f"{rep.get('effective_ppi_at_target_width')} ppi", "pass": (rep.get("effective_ppi_at_target_width") or 0) >= float(spec.get("dpi") or 0), "note": ""})
        for row in r:
            row["file"] = str(p)
        rows += r
        if rep.get("format") == "PDF":
            rows += source_rows(p, [against], reports, only_bitmaps=True)
        sources_done.add(str(p))
    srcs = {}
    for spec in plan["outputs"]:
        srcs.setdefault(str(spec["source"]), []).append(spec)
    for item in plan.get("inspect_inputs", []):
        if item.get("role") == "source" or not item.get("against"):
            srcs.setdefault(str(item["file"]), [])
    for src, specs in srcs.items():
        if src not in sources_done and Path(src).is_file() and Path(src).suffix.lower() != ".py":
            rows += source_rows(Path(src), specs, reports)
    tbl = plan.get("check_table")
    if tbl:
        tp = outdir / tbl["file"]
        if tp.suffix.lower() == ".json":
            cols = tbl.get("columns")
            if cols and "check" not in [canon(c) for c in cols]:
                rows_j = [dict(r, required=f"{r['check']}: {r['required']}") for r in rows]
            else:
                rows_j = rows
            out_rows = [{c: cell(r, c) if canon(c) != "pass" else r["pass"] for c in cols} for r in rows_j] if cols else rows
            payload = {"case_id": plan.get("case_id"), "summary": {"checks": len(rows), "passed": sum(r["pass"] is True for r in rows),
                       "failed": sum(r["pass"] is False for r in rows), "not_measured": sum(r["pass"] is None for r in rows)},
                       "checks": out_rows, "measured_files": reports}
            tp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        else:
            write_table(rows, tp, tbl.get("columns"))
        print(f"[checks] written to {tp}")
    rp = write_result(plan, outdir, rows, tbl["file"] if tbl else None)
    if rp:
        print(f"[result] {rp} (contract keys filled; add your own fields after writing the notes file)")
    if plan.get("reproduce_dir", "reproduce"):
        rd = outdir / plan.get("reproduce_dir", "reproduce")
        rd.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(__file__).resolve(), rd / "figexport.py")
        (rd / "plan.json").write_text(json.dumps({k: v for k, v in plan.items() if not k.startswith("_")}, ensure_ascii=False, indent=2), encoding="utf-8")
        (rd / "README.txt").write_text("Re-run the export and the checks (Python 3 with PyMuPDF and Pillow; Poppler pdffonts optional):\n"
                                       "  python3 figexport.py run plan.json\n"
                                       "Measure any file:\n  python3 figexport.py inspect FILE --width-mm WIDTH\n\nTransformation log of this run:\n"
                                       + "\n".join("  - " + l for l in LOG) + "\n", encoding="utf-8")
        print(f"[reproduce] {rd}: figexport.py, plan.json, README.txt (self-contained re-run)")
    record = {"plan": plan, "log": LOG, "checks": rows, "measured_files": reports,
              "tools": {k: bool(shutil.which(k)) for k in ("pdffonts", "pdfimages", "gs", "tesseract")}, "python": sys.version.split()[0]}
    (work / "export_record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    fails = [r for r in rows if r["pass"] is False]
    print(f"\nSUMMARY: {len(rows)} checks, {sum(r['pass'] is True for r in rows)} pass, {len(fails)} fail, {sum(r['pass'] is None for r in rows)} not measured")
    for r in fails:
        print(f"  FAIL {r['file']} | {r['check']} | required {r['required']} | measured {r['measured']} | {r['note']}")
    print("Log:"); [print("  " + l) for l in LOG]
    print(f"Record: {work/'export_record.json'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe"); p.add_argument("input", nargs="?", default="/input"); p.add_argument("--width-mm", type=float)
    r = sub.add_parser("run"); r.add_argument("plan")
    i = sub.add_parser("inspect"); i.add_argument("files", nargs="+"); i.add_argument("--width-mm", type=float)
    a = ap.parse_args()
    if a.cmd == "probe":
        cmd_probe(a)
    elif a.cmd == "run":
        cmd_run(a)
    else:
        print(json.dumps([inspect(f, a.width_mm) for f in a.files], ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
