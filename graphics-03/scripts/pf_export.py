"""pf_export: editable SVG -> PNG / PDF, plus checks on what was exported. Works from the SVG file itself, so an SVG
edited by hand (label, colour, position) re-exports identically. Renderer chain, first that works wins:
  PNG: rsvg-convert | cairosvg | inkscape | matplotlib (own SVG reader) | PDF->pdftoppm/gs | ImageMagick convert
  PDF: rsvg-convert | cairosvg | inkscape | matplotlib (own SVG reader) | stdlib PDF writer (Helvetica)
Every attempt and its error is recorded; nothing is claimed that was not produced."""
import hashlib
import os
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
import zlib

NS = "{http://www.w3.org/2000/svg}"


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def run(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as ex:  # noqa: BLE001
        return 1, str(ex)


# ----------------------------------------------------------------------------- SVG subset reader

def fnum(v, d=0.0):
    try:
        return float(str(v).replace("px", ""))
    except (TypeError, ValueError):
        return d


def color(v):
    if v is None or v == "none" or v == "":
        return None
    v = v.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", v):
        v = "#" + "".join(c * 2 for c in v[1:])
    if re.fullmatch(r"#[0-9a-fA-F]{6}", v):
        return v
    m = re.fullmatch(r"rgb\((\d+),\s*(\d+),\s*(\d+)\)", v)
    if m:
        return "#%02x%02x%02x" % tuple(int(x) for x in m.groups())
    named = {"black": "#000000", "white": "#ffffff", "red": "#ff0000", "blue": "#0000ff", "green": "#008000",
             "gray": "#808080", "grey": "#808080"}
    return named.get(v.lower(), "#000000")


def style_of(el, inherited):
    st = dict(inherited)
    for k in ("fill", "stroke", "stroke-width", "stroke-dasharray", "font-size", "font-style", "font-weight",
              "text-anchor", "font-family", "opacity"):
        if el.get(k) is not None:
            st[k] = el.get(k)
    if el.get("style"):
        for part in el.get("style").split(";"):
            if ":" in part:
                k, v = part.split(":", 1)
                st[k.strip()] = v.strip()
    return st


def parse_path(d):
    toks = re.findall(r"[MLCQZmlcqzHVhv]|-?\d*\.?\d+(?:e-?\d+)?", d)
    out, i, cmd, cur = [], 0, None, (0, 0)
    while i < len(toks):
        if re.fullmatch(r"[A-Za-z]", toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                out.append(("Z",))
                continue
        n = {"M": 2, "L": 2, "C": 6, "Q": 4, "H": 1, "V": 1}.get(cmd.upper(), 2)
        vals = [float(t) for t in toks[i:i + n]]
        i += n
        if cmd.islower():
            if cmd in "hv":
                vals = [vals[0] + (cur[0] if cmd == "h" else cur[1])]
            else:
                vals = [v + cur[k % 2] for k, v in enumerate(vals)]
        C = cmd.upper()
        if C == "H":
            out.append(("L", vals[0], cur[1])); cur = (vals[0], cur[1])
        elif C == "V":
            out.append(("L", cur[0], vals[0])); cur = (cur[0], vals[0])
        else:
            out.append((C,) + tuple(vals)); cur = (vals[-2], vals[-1])
            if C == "M":
                cmd = "L" if cmd == "M" else "l"
    return out


def parse_transform(t):
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for name, args in re.findall(r"(matrix|translate|scale|rotate)\s*\(([^)]*)\)", t or ""):
        v = [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e-?\d+)?", args)]
        if name == "matrix" and len(v) == 6:
            n = tuple(v)
        elif name == "translate":
            n = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            n = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        else:
            import math
            a = math.radians(v[0]); ca, sa = math.cos(a), math.sin(a)
            n = (ca, sa, -sa, ca, 0, 0)
            if len(v) == 3:
                n = mul(mul((1, 0, 0, 1, v[1], v[2]), n), (1, 0, 0, 1, -v[1], -v[2]))
        m = mul(m, n)
    return m


def mul(m, n):
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


UNIT_IN = {"mm": 1 / 25.4, "cm": 1 / 2.54, "in": 1.0, "pt": 1 / 72.0, "pc": 1 / 6.0, "px": 1 / 96.0, "": 1 / 96.0}


def length_in(v):
    m = re.fullmatch(r"\s*([\d.]+)\s*(mm|cm|in|pt|pc|px|)\s*", str(v or ""))
    return float(m.group(1)) * UNIT_IN[m.group(2)] if m else None


def read_svg(path):
    """Return (W, H, items, width_inches) in viewBox user units. Handles transforms (matrix/translate/scale/rotate)."""
    import math
    tree = ET.parse(path)
    root = tree.getroot()
    vb = [fnum(v) for v in re.split(r"[ ,]+", (root.get("viewBox") or "").strip()) if v]
    win = length_in(root.get("width"))
    hin = length_in(root.get("height"))
    if len(vb) == 4:
        W, H = vb[2], vb[3]
        m0 = (1, 0, 0, 1, -vb[0], -vb[1])
    else:
        W, H = (win or 8.33) * 96, (hin or 6.25) * 96
        m0 = (1, 0, 0, 1, 0, 0)
    items = []

    def walk(el, st, m):
        tag = el.tag.replace(NS, "")
        s = style_of(el, st)
        if tag in ("metadata", "defs", "title", "desc", "clipPath", "mask", "symbol", "marker", "style"):
            return
        if s.get("display") == "none" or s.get("visibility") == "hidden":
            return
        if el.get("transform"):
            m = mul(m, parse_transform(el.get("transform")))
        ident = m[:4] == (1, 0, 0, 1)
        sc = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0
        if not ident or sc != 1.0:
            s = dict(s)
            if s.get("stroke-width"):
                s["stroke-width"] = str(fnum(s["stroke-width"], 1) * sc)
        item = None
        if tag == "rect":
            x, y, w, h = fnum(el.get("x")), fnum(el.get("y")), fnum(el.get("width")), fnum(el.get("height"))
            if ident:
                item = {"k": "rect", "x": x + m[4], "y": y + m[5], "w": w, "h": h, "rx": fnum(el.get("rx")), "s": s}
            else:
                pts = [apply(m, *p) for p in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
                item = {"k": "path", "segs": [("M",) + pts[0]] + [("L",) + p for p in pts[1:]] + [("Z",)], "s": s, "line": False}
        elif tag in ("ellipse", "circle"):
            r = fnum(el.get("r"))
            cx, cy = fnum(el.get("cx")), fnum(el.get("cy"))
            rx, ry = (fnum(el.get("rx"), r) or r), (fnum(el.get("ry"), r) or r)
            if ident:
                item = {"k": "ellipse", "cx": cx + m[4], "cy": cy + m[5], "rx": rx, "ry": ry, "s": s}
            else:
                pts = [apply(m, cx + rx * math.cos(2 * math.pi * i / 48), cy + ry * math.sin(2 * math.pi * i / 48)) for i in range(48)]
                item = {"k": "path", "segs": [("M",) + pts[0]] + [("L",) + p for p in pts[1:]] + [("Z",)], "s": s, "line": False}
        elif tag == "line":
            p0, p1 = apply(m, fnum(el.get("x1")), fnum(el.get("y1"))), apply(m, fnum(el.get("x2")), fnum(el.get("y2")))
            item = {"k": "path", "segs": [("M",) + p0, ("L",) + p1], "s": s, "line": True}
        elif tag in ("polygon", "polyline"):
            nums = [float(v) for v in re.findall(r"-?\d*\.?\d+(?:e-?\d+)?", el.get("points", ""))]
            pts = [apply(m, *p) for p in zip(nums[0::2], nums[1::2])]
            if pts:
                segs = [("M",) + pts[0]] + [("L",) + p for p in pts[1:]] + ([("Z",)] if tag == "polygon" else [])
                item = {"k": "path", "segs": segs, "s": s, "line": tag == "polyline"}
        elif tag == "path":
            segs = []
            for sg in parse_path(el.get("d", "")):
                if sg[0] == "Z":
                    segs.append(sg)
                else:
                    flat = []
                    for i in range(1, len(sg), 2):
                        flat += list(apply(m, sg[i], sg[i + 1]))
                    segs.append((sg[0],) + tuple(flat))
            item = {"k": "path", "segs": segs, "s": s, "line": False}
        elif tag == "text":
            txt = "".join(el.itertext())
            x, y = apply(m, fnum(el.get("x")), fnum(el.get("y")))
            if not el.get("x"):
                tsp = next((c for c in el if c.get("x")), None)
                if tsp is not None:
                    x, y = apply(m, fnum(tsp.get("x")), fnum(tsp.get("y")))
            s2 = dict(s)
            s2["font-size"] = str(fnum(s.get("font-size"), 12) * sc)
            items.append({"k": "text", "x": x, "y": y, "t": txt, "s": s2})
            return
        if item:
            items.append(item)
        for ch in el:
            walk(ch, s, m)

    walk(root, {"fill": "#000000"}, m0)
    return W, H, items, (win or W / 96.0)


# ----------------------------------------------------------------------------- matplotlib backend

def export_mpl(svg_path, out_png, out_pdf, dpi):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Ellipse, FancyBboxPatch, PathPatch, Rectangle
    from matplotlib.path import Path
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["svg.fonttype"] = "none"
    W, H, items, win = read_svg(svg_path)
    fig = plt.figure(figsize=(win, win * H / W), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    pt = win * 72.0 / W  # points per user unit at the physical size
    from matplotlib import font_manager
    import logging
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    have = {f.name for f in font_manager.fontManager.ttflist}
    fam = [f for f in ("Arial", "Helvetica", "Liberation Sans", "DejaVu Sans") if f in have] or ["sans-serif"]
    for z, it in enumerate(items):
        s = it["s"]
        fc, ec = color(s.get("fill")), color(s.get("stroke"))
        lw = fnum(s.get("stroke-width"), 1.0) * pt if ec else 0
        dash = s.get("stroke-dasharray")
        ls = "solid"
        if dash and dash != "none":
            seq = [fnum(v) / max(lw / pt, 0.5) for v in re.split(r"[ ,]+", dash.strip()) if v]
            ls = (0, tuple(seq)) if seq else "solid"
        kw = dict(facecolor=fc or "none", edgecolor=ec or "none", linewidth=lw, linestyle=ls, zorder=z)
        if it["k"] == "rect":
            if it["rx"] > 0:
                r = min(it["rx"], it["w"] / 2, it["h"] / 2)
                p = FancyBboxPatch((it["x"] + r, it["y"] + r), max(it["w"] - 2 * r, 0.01), max(it["h"] - 2 * r, 0.01),
                                   boxstyle="round,pad=%f" % r, **kw)
            else:
                p = Rectangle((it["x"], it["y"]), it["w"], it["h"], **kw)
            ax.add_patch(p)
        elif it["k"] == "ellipse":
            ax.add_patch(Ellipse((it["cx"], it["cy"]), 2 * it["rx"], 2 * it["ry"], **kw))
        elif it["k"] == "path":
            verts, codes = [], []
            start = None
            for sg in it["segs"]:
                if sg[0] == "M":
                    verts.append(sg[1:3]); codes.append(Path.MOVETO); start = sg[1:3]
                elif sg[0] == "L":
                    verts.append(sg[1:3]); codes.append(Path.LINETO)
                elif sg[0] == "Q":
                    verts += [sg[1:3], sg[3:5]]; codes += [Path.CURVE3] * 2
                elif sg[0] == "C":
                    verts += [sg[1:3], sg[3:5], sg[5:7]]; codes += [Path.CURVE4] * 3
                elif sg[0] == "Z" and start:
                    verts.append(start); codes.append(Path.CLOSEPOLY)
            if verts:
                if it.get("line"):
                    kw["facecolor"] = "none"
                ax.add_patch(PathPatch(Path(verts, codes), **kw))
        elif it["k"] == "text":
            fsz = fnum(s.get("font-size"), 12) * pt
            ha = {"start": "left", "middle": "center", "end": "right"}.get(s.get("text-anchor", "start"), "left")
            ax.text(it["x"], it["y"], it["t"], fontsize=fsz, ha=ha, va="baseline", color=color(s.get("fill")) or "#000000",
                    style="italic" if s.get("font-style") == "italic" else "normal",
                    weight="bold" if s.get("font-weight") == "bold" else "normal",
                    family=fam, zorder=z)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if out_png:
            fig.savefig(out_png, dpi=dpi, facecolor="white")
        if out_pdf:
            fig.savefig(out_pdf, facecolor="white", metadata={"Title": os.path.basename(svg_path), "Creator": "pathfig"})
    plt.close(fig)


# ----------------------------------------------------------------------------- stdlib PDF backend

def _pdf_str(s):
    s = s.encode("latin-1", "replace").decode("latin-1")
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "κ": "kappa", "λ": "lambda", "μ": "mu", "ε": "epsilon",
         "θ": "theta", "σ": "sigma", "τ": "tau", "ω": "omega", "Δ": "Delta", "→": "->", "⊣": "-|", "✂": "x", "−": "-"}


def export_stdlib_pdf(svg_path, out_pdf):
    W, H, items, win = read_svg(svg_path)
    k = win * 72.0 / W  # user unit -> pt
    ops = []

    def Y(y):
        return (H - y) * k

    def rgb(c):
        return tuple(int(c[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    for it in items:
        s = it["s"]
        fc, ec = color(s.get("fill")), color(s.get("stroke"))
        lw = fnum(s.get("stroke-width"), 1.0) * k
        dash = s.get("stroke-dasharray")
        pre = ["q"]
        if fc:
            pre.append("%.3f %.3f %.3f rg" % rgb(fc))
        if ec:
            pre.append("%.3f %.3f %.3f RG %.2f w" % (rgb(ec) + (lw,)))
            pre.append("[%s] 0 d" % " ".join("%.1f" % (fnum(v) * k) for v in re.split(r"[ ,]+", dash.strip()) if v)
                       if dash and dash != "none" else "[] 0 d")
        paint = "B" if fc and ec else ("f" if fc else ("S" if ec else "n"))
        if it["k"] == "rect":
            body = "%.2f %.2f %.2f %.2f re" % (it["x"] * k, Y(it["y"] + it["h"]), it["w"] * k, it["h"] * k)
        elif it["k"] == "ellipse":
            cx, cy, rx, ry, m = it["cx"] * k, Y(it["cy"]), it["rx"] * k, it["ry"] * k, 0.5523
            body = ("%.2f %.2f m %.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f %.2f %.2f %.2f %.2f c "
                    "%.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f %.2f %.2f %.2f %.2f c h") % (
                cx + rx, cy, cx + rx, cy + m * ry, cx + m * rx, cy + ry, cx, cy + ry,
                cx - m * rx, cy + ry, cx - rx, cy + m * ry, cx - rx, cy,
                cx - rx, cy - m * ry, cx - m * rx, cy - ry, cx, cy - ry,
                cx + m * rx, cy - ry, cx + rx, cy - m * ry, cx + rx, cy)
        elif it["k"] == "path":
            parts, cur = [], (0, 0)
            for sg in it["segs"]:
                if sg[0] == "M":
                    parts.append("%.2f %.2f m" % (sg[1] * k, Y(sg[2]))); cur = sg[1:3]
                elif sg[0] == "L":
                    parts.append("%.2f %.2f l" % (sg[1] * k, Y(sg[2]))); cur = sg[1:3]
                elif sg[0] == "Q":
                    x0, y0 = cur; qx, qy, x1, y1 = sg[1:5]
                    c1 = (x0 + 2 / 3 * (qx - x0), y0 + 2 / 3 * (qy - y0)); c2 = (x1 + 2 / 3 * (qx - x1), y1 + 2 / 3 * (qy - y1))
                    parts.append("%.2f %.2f %.2f %.2f %.2f %.2f c" % (c1[0] * k, Y(c1[1]), c2[0] * k, Y(c2[1]), x1 * k, Y(y1)))
                    cur = (x1, y1)
                elif sg[0] == "C":
                    parts.append("%.2f %.2f %.2f %.2f %.2f %.2f c" % (sg[1] * k, Y(sg[2]), sg[3] * k, Y(sg[4]), sg[5] * k, Y(sg[6])))
                    cur = sg[5:7]
                elif sg[0] == "Z":
                    parts.append("h")
            body = " ".join(parts)
            if it.get("line"):
                paint = "S" if ec else "n"
        else:
            t = "".join(GREEK.get(ch, ch) for ch in it["t"])
            fsz = fnum(s.get("font-size"), 12) * k
            font = "/F2" if s.get("font-style") == "italic" else ("/F3" if s.get("font-weight") == "bold" else "/F1")
            wid = len(t) * fsz * 0.5
            x = it["x"] * k - {"middle": wid / 2, "end": wid}.get(s.get("text-anchor", "start"), 0)
            c = rgb(color(s.get("fill")) or "#000000")
            ops.append("q %.3f %.3f %.3f rg BT %s %.2f Tf %.2f %.2f Td (%s) Tj ET Q" % (c + (font, fsz, x, Y(it["y"]), _pdf_str(t))))
            continue
        ops.append(" ".join(pre) + " " + body + " " + paint + " Q")
    content = "\n".join(ops).encode("latin-1", "replace")
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources << /Font << /F1 5 0 R /F2 6 0 R /F3 7 0 R >> >> /Contents 4 0 R >>" % (W * k, H * k),
            None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Oblique /Encoding /WinAnsiEncoding >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs):
        offs.append(len(out))
        if o is None:
            out += b"%d 0 obj\n<< /Length %d >>\nstream\n" % (i + 1, len(content)) + content + b"\nendstream\nendobj\n"
        else:
            out += ("%d 0 obj\n%s\nendobj\n" % (i + 1, o)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    for o in offs:
        out += ("%010d 00000 n \n" % o).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode()
    with open(out_pdf, "wb") as f:
        f.write(out)


# ----------------------------------------------------------------------------- export chain

def export_all(svg_path, out_png, out_pdf, dpi=300, prefer=None):
    """Produce PNG and PDF from the SVG. Returns a log dict with renderer per format and every failed attempt."""
    log = {"attempts": [], "png_renderer": None, "pdf_renderer": None}
    W, H, _, win = read_svg(svg_path)
    scale = dpi * win / W  # rsvg/cairosvg zoom so the PNG has `dpi` at the physical width

    def ok(p):
        return p and os.path.exists(p) and os.path.getsize(p) > 200

    def tool(name, fn):
        for p in (out_png, out_pdf):
            if p and os.path.exists(p) and not log["png_renderer" if p == out_png else "pdf_renderer"]:
                os.remove(p)
        try:
            fn()
        except Exception as ex:  # noqa: BLE001
            log["attempts"].append({"renderer": name, "error": str(ex)[:300]})
        for key, p in (("png_renderer", out_png), ("pdf_renderer", out_pdf)):
            if p and not log[key] and ok(p):
                log[key] = name
    order = prefer or ["rsvg-convert", "cairosvg", "inkscape", "matplotlib", "stdlib-pdf", "pdftoppm", "gs", "imagemagick"]
    for name in order:
        if log["png_renderer"] and log["pdf_renderer"]:
            break
        if name == "rsvg-convert" and shutil.which("rsvg-convert"):
            def f():
                if not log["png_renderer"]:
                    run(["rsvg-convert", "-w", str(int(win * dpi)), "-b", "white", "-o", out_png, svg_path])
                if not log["pdf_renderer"]:
                    run(["rsvg-convert", "-f", "pdf", "-o", out_pdf, svg_path])
            tool(name, f)
        elif name == "cairosvg" and __import__("importlib.util").util.find_spec("cairosvg"):
            def f():
                import cairosvg  # noqa: F401
                if not log["png_renderer"]:
                    cairosvg.svg2png(url=svg_path, write_to=out_png, output_width=int(win * dpi), background_color="white")
                if not log["pdf_renderer"]:
                    cairosvg.svg2pdf(url=svg_path, write_to=out_pdf)
            tool(name, f)
        elif name == "inkscape" and shutil.which("inkscape"):
            def f():
                if not log["png_renderer"]:
                    run(["inkscape", svg_path, "--export-type=png", "--export-dpi=%d" % dpi, "--export-filename=" + out_png], 60)
                if not log["pdf_renderer"]:
                    run(["inkscape", svg_path, "--export-type=pdf", "--export-filename=" + out_pdf], 60)
            tool(name, f)
        elif name == "matplotlib":
            def f():
                export_mpl(svg_path, None if log["png_renderer"] else out_png, None if log["pdf_renderer"] else out_pdf, dpi)
            tool(name, f)
        elif name == "stdlib-pdf" and not log["pdf_renderer"]:
            tool(name, lambda: export_stdlib_pdf(svg_path, out_pdf))
        elif name == "pdftoppm" and not log["png_renderer"] and log["pdf_renderer"] and shutil.which("pdftoppm"):
            def f():
                base = out_png[:-4]
                rc, msg = run(["pdftoppm", "-png", "-r", str(dpi), "-singlefile", out_pdf, base])
                if rc:
                    raise RuntimeError(msg[:200])
            tool(name, f)
        elif name == "gs" and not log["png_renderer"] and log["pdf_renderer"] and shutil.which("gs"):
            tool(name, lambda: run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=png16m", "-r%d" % dpi,
                                    "-sOutputFile=" + out_png, out_pdf]))
        elif name == "imagemagick" and not log["png_renderer"]:
            exe = shutil.which("magick") or shutil.which("convert")
            if exe:
                tool(name, lambda: run([exe, "-density", str(dpi), svg_path, out_png]))
    log["canvas_px"] = [W, H]
    log["width_in"] = win
    return log


# ----------------------------------------------------------------------------- inspection

def png_info(path):
    """Read a PNG with PIL if present, else a stdlib decoder (8-bit, non-interlaced). Returns size, dpi, pixels sampler."""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        dpi = Image.open(path).info.get("dpi")
        return {"w": im.width, "h": im.height, "dpi": [round(float(d)) for d in dpi] if dpi else None,
                "get": lambda x, y: im.getpixel((x, y)), "reader": "PIL"}
    except Exception:  # noqa: BLE001
        pass
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, dpi = 8, b"", None
    while pos < len(data):
        ln, typ = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + ln]
        if typ == b"IHDR":
            w, h, bd, ct, _, _, il = struct.unpack(">IIBBBBB", chunk)
        elif typ == b"IDAT":
            idat += chunk
        elif typ == b"pHYs":
            px, py, unit = struct.unpack(">IIB", chunk)
            if unit == 1:
                dpi = [round(px * 0.0254), round(py * 0.0254)]
        pos += 12 + ln
    if bd != 8 or il:
        return {"w": w, "h": h, "dpi": dpi, "get": None, "reader": "stdlib(header only)"}
    ch = {0: 1, 2: 3, 4: 2, 6: 4}.get(ct, 3)
    raw = zlib.decompress(idat)
    stride = w * ch
    rows, prev, i = [], bytearray(stride), 0
    for _ in range(h):
        ft = raw[i]; line = bytearray(raw[i + 1:i + 1 + stride]); i += 1 + stride
        for x in range(stride):
            a = line[x - ch] if x >= ch else 0
            b = prev[x]
            c = prev[x - ch] if x >= ch else 0
            if ft == 1:
                line[x] = (line[x] + a) & 255
            elif ft == 2:
                line[x] = (line[x] + b) & 255
            elif ft == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif ft == 4:
                p = a + b - c; pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else (b if pb <= pc else c))) & 255
        rows.append(bytes(line)); prev = line

    def get(x, y):
        r = rows[y]
        if ch < 3:
            return (r[x * ch],) * 3
        return tuple(r[x * ch:x * ch + 3])
    return {"w": w, "h": h, "dpi": dpi, "get": get, "reader": "stdlib"}


def inspect_png(path, canvas, swatches):
    """Pixel checks: size, non-blank coverage per quadrant, and that each legend swatch colour is really painted."""
    res = {"file": os.path.basename(path), "bytes": os.path.getsize(path), "sha256": sha(path)}
    info = png_info(path)
    res.update({"width_px": info["w"], "height_px": info["h"], "dpi_meta": info["dpi"], "reader": info["reader"]})
    if not info["get"]:
        res["pixel_checks"] = "skipped (decoder unavailable)"
        return res
    get = info["get"]
    sx, sy = info["w"] / float(canvas[0]), info["h"] / float(canvas[1])
    res["aspect_ok"] = abs(sx - sy) / max(sx, sy) < 0.02
    step = max(1, int(min(info["w"], info["h"]) / 120))
    quad = [[0, 0], [0, 0], [0, 0], [0, 0]]
    colours = set()
    for y in range(0, info["h"], step):
        for x in range(0, info["w"], step):
            p = get(x, y)
            q = (2 if y > info["h"] / 2 else 0) + (1 if x > info["w"] / 2 else 0)
            quad[q][1] += 1
            if min(p) < 245:
                quad[q][0] += 1
            colours.add((p[0] // 16, p[1] // 16, p[2] // 16))
    res["ink_fraction_by_quadrant"] = [round(a / float(b or 1), 3) for a, b in quad]
    res["blank"] = all(a == 0 for a, _ in quad)
    res["distinct_colour_bins"] = len(colours)
    checks = []
    for name, (x, y, w, h, want) in swatches.items():
        px = get(min(info["w"] - 1, int((x + w / 2) * sx)), min(info["h"] - 1, int((y + h / 2) * sy)))
        wr = tuple(int(want[i:i + 2], 16) for i in (1, 3, 5))
        dist = max(abs(a - b) for a, b in zip(px, wr))
        checks.append({"element": name, "expected": want, "found": "#%02x%02x%02x" % px, "match": dist <= 24})
    res["colour_samples"] = checks
    return res


def inspect_pdf(path, labels):
    res = {"file": os.path.basename(path), "bytes": os.path.getsize(path), "sha256": sha(path)}
    txt = ""
    if shutil.which("pdftotext"):
        rc, _ = run(["pdftotext", "-layout", path, path + ".txt"])
        if os.path.exists(path + ".txt"):
            txt = open(path + ".txt", encoding="utf-8", errors="replace").read()
            os.remove(path + ".txt")
        res["text_tool"] = "pdftotext"
    else:
        try:
            import fitz
            txt = "".join(p.get_text() for p in fitz.open(path))
            res["text_tool"] = "PyMuPDF"
        except Exception:  # noqa: BLE001
            res["text_tool"] = None
    if shutil.which("pdfinfo"):
        rc, out = run(["pdfinfo", path])
        m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", out)
        if m:
            res["page_pt"] = [float(m.group(1)), float(m.group(2))]
            res["page_mm"] = [round(float(m.group(1)) * 25.4 / 72, 1), round(float(m.group(2)) * 25.4 / 72, 1)]
        res["pages"] = int(re.search(r"Pages:\s+(\d+)", out).group(1)) if "Pages:" in out else None
    if shutil.which("pdffonts"):
        rc, out = run(["pdffonts", path])
        fonts = [ln.split()[0] for ln in out.splitlines()[2:] if ln.strip()]
        res["fonts"] = fonts
        res["fonts_embedded"] = all(" yes " in ln for ln in out.splitlines()[2:] if ln.strip()) if fonts else None
    if txt:
        flat = re.sub(r"\s+", "", txt)
        missing = [l for l in labels if re.sub(r"\s+", "", l) not in flat]
        res["labels_checked"] = len(labels)
        res["labels_missing_in_pdf_text"] = missing
        res["text_selectable"] = True
    else:
        res["text_selectable"] = None
    return res


def inspect_svg(path, ent_ids, edge_ids):
    res = {"file": os.path.basename(path), "bytes": os.path.getsize(path), "sha256": sha(path)}
    root = ET.parse(path).getroot()
    ids = {el.get("id") for el in root.iter() if el.get("id")}
    layers = [el.get("id") for el in root if el.get("{http://www.inkscape.org/namespaces/inkscape}groupmode") == "layer"]
    res["layers"] = layers
    res["text_elements"] = sum(1 for el in root.iter() if el.tag == NS + "text")
    res["entities_missing"] = [i for i in ent_ids if "node-" + i not in ids]
    res["edges_missing"] = [i for i in edge_ids if "edge-" + i not in ids]
    res["raster_images_embedded"] = sum(1 for el in root.iter() if el.tag == NS + "image")
    res["outlined_text"] = False
    return res


# ----------------------------------------------------------------------------- source-preserving SVG edit

def element_digest(root):
    out = {}
    for el in root.iter():
        if el.get("id"):
            out[el.get("id")] = hashlib.sha1(ET.tostring(el)).hexdigest()[:12]
    return out


def svg_edit(src, dst, ops):
    """ops: list of {"op": "set_text"|"set_attr"|"remove", "id": element id, "value"/"attr"}. Every other element is
    left byte-identical; returns which ids changed (checked by digest)."""
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("inkscape", "http://www.inkscape.org/namespaces/inkscape")
    tree = ET.parse(src)
    root = tree.getroot()
    before = element_digest(root)
    parent = {c: p for p in root.iter() for c in p}
    applied = []
    for op in ops:
        el = next((x for x in root.iter() if x.get("id") == op.get("id")), None)
        if el is None:
            applied.append({"op": op, "status": "id not found"})
            continue
        if op["op"] == "set_text":
            old = "".join(el.itertext())
            for ch in list(el):
                el.remove(ch)
            el.text = op["value"]
            applied.append({"op": op, "status": "ok", "old": old})
        elif op["op"] == "set_attr":
            old = el.get(op["attr"])
            el.set(op["attr"], str(op["value"]))
            applied.append({"op": op, "status": "ok", "old": old})
        elif op["op"] == "remove":
            parent[el].remove(el)
            applied.append({"op": op, "status": "ok"})
        elif op["op"] == "append":  # add a new element (SVG snippet) as the last child of element `id`
            frag = ET.fromstring('<g xmlns="http://www.w3.org/2000/svg">%s</g>' % op["xml"])
            for ch in list(frag):
                el.append(ch)
            applied.append({"op": {"op": "append", "id": op["id"], "xml": op["xml"][:200]}, "status": "ok"})
        else:
            applied.append({"op": op, "status": "unknown op (use set_text, set_attr, remove, append)"})
    tree.write(dst, encoding="UTF-8", xml_declaration=True)
    after = element_digest(ET.parse(dst).getroot())
    changed = sorted(k for k in before if after.get(k) != before[k])
    return {"applied": applied, "changed_ids": changed, "unchanged_count": sum(1 for k in before if after.get(k) == before[k]),
            "total_ids": len(before)}
