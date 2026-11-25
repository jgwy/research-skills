"""Deterministic two-sided mind-map layout + renderers.

SVG is written with the standard library only. PNG/PDF previews: matplotlib (preferred, CJK font auto-discovered),
then fall back to rsvg-convert / cairosvg / inkscape / headless chromium / playwright / LibreOffice / Graphviz.
Every attempt is logged so the report can state honestly which renderer produced which preview.
"""
import glob, html, math, os, re, shutil, subprocess

from mm_io import has_cjk

PALETTE = ["#1f6fb2", "#d0661b", "#2e8b57", "#8e44ad", "#c0392b", "#16808a", "#a67c00", "#5d6d7e", "#b03a7a", "#3c5a14"]
REL_COLORS = {"causes": "#c0392b", "enables": "#d35400", "depends_on": "#7d3c98", "supports": "#1e8449",
              "contradicts": "#e74c3c", "compares": "#2471a3", "precedes": "#5d6d7e", "addresses": "#117864",
              "measures": "#9a7d0a", "limits": "#a04000", "cites": "#566573", "part_of": "#7f8c8d",
              "alternative_to": "#2874a6", "increases": "#b03a2e", "decreases": "#1f618d", "no_effect": "#909497", "associated_with": "#6c3483"}
BASIS_ZH = {"F": "事实", "S": "概括", "I": "推断", "N": "导航"}
BASIS_EN = {"F": "fact", "S": "summary", "I": "inference", "N": "nav"}
FONT_STACK = "'Noto Sans CJK SC','Source Han Sans SC','PingFang SC','Microsoft YaHei','WenQuanYi Micro Hei','SimHei','Arial Unicode MS',sans-serif"


def cw(c):
    if has_cjk(c) or ord(c) > 0x2e80:
        return 1.0
    if c in "il.,;:'|!":
        return 0.3
    if c.isupper() or c in "mwMW@%":
        return 0.68
    return 0.55


def text_w(s):
    return sum(cw(c) for c in s)


def wrap(s, max_em):
    """Greedy wrap: words for latin, characters for CJK."""
    tokens = re.findall(r"[A-Za-z0-9_.,%+\-/()°×±≥≤<>=~:;'\"]+\s*|\s+|.", s)
    lines, cur = [], ""
    for t in tokens:
        if text_w(cur + t) > max_em and cur.strip():
            lines.append(cur.rstrip())
            cur = t.lstrip()
        else:
            cur += t
    if cur.strip():
        lines.append(cur.rstrip())
    out = []
    for ln in lines:  # hard-split overlong single tokens
        while text_w(ln) > max_em * 1.25:
            k = 1
            while text_w(ln[:k + 1]) <= max_em:
                k += 1
            out.append(ln[:k])
            ln = ln[k:]
        out.append(ln)
    return out or [""]


def badge_text(n, lang):
    refs = []
    for e in n.get("evidence", []):
        sid = e.get("source_id")
        if sid and sid not in refs:
            refs.append(sid)
    short = [re.sub(r"^[A-Za-z0-9]+-(?=P\d+$)", "", r) for r in refs]
    b = (BASIS_ZH if lang == "zh" else BASIS_EN).get(n.get("basis") or "", "")
    s = ",".join(short[:3]) + ("+" if len(short) > 3 else "")
    flag = " (!)" if (n.get("basis") == "F" and not n.get("verified")) or n.get("_error") else ""
    if n.get("role") in ("S", "ROOT") and not short:
        return ""
    return (f"{s} · {b}" if s else b) + flag


class Layout:
    def __init__(self, model, lang="zh", max_depth=None, only_branch=None):
        self.lang = lang
        nodes = model["nodes"]
        self.by = {n["id"]: n for n in nodes}
        root = next(n for n in nodes if n["parent"] is None)
        self.root = root
        self.max_depth = max_depth
        self.boxes = {}
        kids = lambda n: [self.by[c] for c in n["children"]]
        top = kids(root)
        if only_branch:
            top = [self.by[only_branch]]
        self.top = top
        for i, t in enumerate(kids(root)):
            self._color(t, PALETTE[i % len(PALETTE)])
        root["_color"] = "#1b2631"
        # measure
        self.vis = set()

        def visit(n, d):
            if max_depth is not None and d > max_depth:
                return
            if d == 1 and only_branch and n["id"] != only_branch:
                return
            self.vis.add(n["id"])
            fs = 19 if d == 0 else 14.5 if d == 1 else 12.5 if d == 2 else 11.5
            max_em = 11 if d == 0 else 13 if d == 1 else 17
            label = n["label"]
            hidden = 0
            if max_depth is not None and d == max_depth and n["children"]:
                hidden = self._count(n) - 1
                label = f"{label} (+{hidden})"
            lines = wrap(label, max_em)
            bt = badge_text(n, lang)
            bfs = 9.5
            w = max(text_w(l) for l in lines) * fs + 18
            if bt:
                w = max(w, text_w(bt) * bfs + 18)
            h = len(lines) * fs * 1.28 + (bfs * 1.5 if bt else 0) + 12
            self.boxes[n["id"]] = {"w": w, "h": h, "fs": fs, "lines": lines, "badge": bt, "bfs": bfs, "depth": d,
                                   "hidden": hidden}
            for c in kids(n):
                visit(c, d + 1)
        visit(root, 0)
        # split sides
        heights = {t["id"]: self._sub_h(t) for t in top}
        right, left = [], []
        if len(top) <= 3 or only_branch:
            right = top
        else:
            total = sum(heights.values())
            acc = 0
            for t in top:  # keep reading order: first half clockwise on the right, rest on the left
                if acc + heights[t["id"]] / 2 <= total / 2 or not right:
                    right.append(t)
                    acc += heights[t["id"]]
                else:
                    left.append(t)
            left = list(reversed(left))
        self.sides = {"right": right, "left": left}
        # x columns
        HG = 46
        rb = self.boxes[root["id"]]
        for side, items in self.sides.items():
            widths = {}
            stack = [(t, 1) for t in items]
            while stack:
                n, d = stack.pop()
                if n["id"] not in self.vis:
                    continue
                widths[d] = max(widths.get(d, 0), self.boxes[n["id"]]["w"])
                stack += [(c, d + 1) for c in kids(n)]
            col = {}
            x = rb["w"] / 2 + HG
            for d in sorted(widths):
                col[d] = x
                x += widths[d] + HG
            stack = [(t, 1) for t in items]
            while stack:
                n, d = stack.pop()
                if n["id"] not in self.vis:
                    continue
                b = self.boxes[n["id"]]
                b["side"] = side
                b["x"] = (col[d] + b["w"] / 2) if side == "right" else -(col[d] + b["w"] / 2)
                stack += [(c, d + 1) for c in kids(n)]
            # y
            VG = 10
            tot = sum(self._sub_h(t) for t in items) + VG * 2 * max(0, len(items) - 1)
            y = -tot / 2
            for t in items:
                sh = self._sub_h(t)
                self._place_y(t, y, sh)
                y += sh + VG * 2
        rb.update({"x": 0, "y": 0, "side": "root"})
        xs = [b["x"] - b["w"] / 2 for b in self.boxes.values() if "x" in b] + [b["x"] + b["w"] / 2 for b in self.boxes.values() if "x" in b]
        ys = [b["y"] - b["h"] / 2 for b in self.boxes.values() if "y" in b] + [b["y"] + b["h"] / 2 for b in self.boxes.values() if "y" in b]
        for r in model.get("relations", []):
            if r.get("valid") and "x" in self.boxes.get(r.get("a_id"), {}) and "x" in self.boxes.get(r.get("b_id"), {}):
                (sx, sy), c1, c2, (ex, ey), (lx, ly) = rel_path(self, r)
                for t in (0.25, 0.5, 0.75):
                    u = 1 - t
                    xs.append(u ** 3 * sx + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * ex)
                    ys.append(u ** 3 * sy + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * ey)
                lw = text_w(rel_label(r, lang)) * 9.5 / 2 + 8
                xs += [lx - lw, lx + lw]
                ys += [ly - 12, ly + 12]
        self.bbox = (min(xs) - 30, min(ys) - 60, max(xs) + 30, max(ys) + 30)

    def _color(self, n, c):
        n["_color"] = c
        for k in n["children"]:
            self._color(self.by[k], c)

    def _count(self, n):
        return 1 + sum(self._count(self.by[c]) for c in n["children"])

    def _sub_h(self, n):
        if "_sh" in self.boxes.get(n["id"], {}):
            return self.boxes[n["id"]]["_sh"]
        b = self.boxes[n["id"]]
        ch = [self.by[c] for c in n["children"] if c in self.vis]
        s = sum(self._sub_h(c) for c in ch) + 8 * max(0, len(ch) - 1)
        b["_sh"] = max(b["h"], s)
        return b["_sh"]

    def _place_y(self, n, top, sh):
        b = self.boxes[n["id"]]
        ch = [self.by[c] for c in n["children"] if c in self.vis]
        if not ch:
            b["y"] = top + sh / 2
            return
        s = sum(self._sub_h(c) for c in ch) + 8 * max(0, len(ch) - 1)
        y = top + (sh - s) / 2
        for c in ch:
            h = self._sub_h(c)
            self._place_y(c, y, h)
            y += h + 8
        first, last = self.boxes[ch[0]["id"]]["y"], self.boxes[ch[-1]["id"]]["y"]
        b["y"] = (first + last) / 2

    def anchor(self, nid, toward_x):
        b = self.boxes[nid]
        if toward_x >= b["x"]:
            return b["x"] + b["w"] / 2, b["y"]
        return b["x"] - b["w"] / 2, b["y"]


# ------------------------------------------------------------------ SVG

def to_svg(lay, model, title="", legend=True, lang="zh"):
    x0, y0, x1, y1 = lay.bbox
    leg_h = 70 if legend else 0
    W, H = x1 - x0, y1 - y0 + leg_h
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="{x0:.1f} {y0:.1f} {W:.1f} {H:.1f}" font-family="{FONT_STACK}">',
           f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{W:.1f}" height="{H:.1f}" fill="#ffffff"/>',
           '<defs>' + "".join(f'<marker id="ar_{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for k, c in REL_COLORS.items()) + '</defs>']
    if title:
        out.append(f'<text x="{x0 + 16:.1f}" y="{y0 + 30:.1f}" font-size="17" font-weight="bold" fill="#1b2631">{html.escape(title)}</text>')
    by = lay.by
    # tree edges
    for nid, b in lay.boxes.items():
        n = by[nid]
        if n["parent"] is None or "x" not in b:
            continue
        p = lay.boxes[n["parent"]]
        sx, sy = lay.anchor(n["parent"], b["x"])
        ex, ey = lay.anchor(nid, p["x"])
        mx = (sx + ex) / 2
        sw = 3.2 if b["depth"] == 1 else 2.0 if b["depth"] == 2 else 1.4
        out.append(f'<path d="M{sx:.1f},{sy:.1f} C{mx:.1f},{sy:.1f} {mx:.1f},{ey:.1f} {ex:.1f},{ey:.1f}" fill="none" stroke="{n["_color"]}" stroke-width="{sw}" stroke-opacity="0.75"/>')
    # relations
    for r in model["relations"]:
        if not r.get("valid") or r["a_id"] not in lay.boxes or r["b_id"] not in lay.boxes or "x" not in lay.boxes[r["a_id"]] or "x" not in lay.boxes[r["b_id"]]:
            continue
        pts = rel_path(lay, r)
        c = REL_COLORS.get(r["type"], "#555")
        dash = "6,4" if r.get("basis") != "I" else "2,4"
        (sx, sy), (c1x, c1y), (c2x, c2y), (ex, ey), (lx, ly) = pts
        ms = f' marker-start="url(#ar_{r["type"]})"' if r.get("symmetric") and r["type"] in REL_COLORS else ""
        me = f' marker-end="url(#ar_{r["type"]})"' if r["type"] in REL_COLORS else ""
        out.append(f'<path d="M{sx:.1f},{sy:.1f} C{c1x:.1f},{c1y:.1f} {c2x:.1f},{c2y:.1f} {ex:.1f},{ey:.1f}" fill="none" stroke="{c}" stroke-width="1.6" stroke-dasharray="{dash}"{ms}{me}/>')
        lab = rel_label(r, lang)
        tw = text_w(lab) * 9.5 + 8
        out.append(f'<rect x="{lx - tw / 2:.1f}" y="{ly - 8:.1f}" width="{tw:.1f}" height="15" rx="3" fill="#ffffff" fill-opacity="0.9" stroke="{c}" stroke-width="0.6"/>')
        out.append(f'<text x="{lx:.1f}" y="{ly + 3.5:.1f}" font-size="9.5" fill="{c}" text-anchor="middle">{html.escape(lab)}</text>')
    # nodes
    for nid, b in lay.boxes.items():
        if "x" not in b:
            continue
        n = by[nid]
        x, y, w, h = b["x"] - b["w"] / 2, b["y"] - b["h"] / 2, b["w"], b["h"]
        col = n["_color"]
        d = b["depth"]
        fill = col if d <= 1 else "#ffffff"
        tcol = "#ffffff" if d <= 1 else "#1b2631"
        stroke = "#c0392b" if (n.get("basis") == "F" and not n.get("verified")) or n.get("_error") else col
        dash = ' stroke-dasharray="4,3"' if n.get("basis") == "I" else ""
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{8 if d <= 1 else 5}" fill="{fill}" stroke="{stroke}" stroke-width="{2 if d <= 1 else 1.3}"{dash}/>')
        ty = y + 6 + b["fs"]
        for ln in b["lines"]:
            out.append(f'<text x="{x + 9:.1f}" y="{ty:.1f}" font-size="{b["fs"]}" fill="{tcol}"{" font-weight=\"bold\"" if d <= 1 else ""}>{html.escape(ln)}</text>')
            ty += b["fs"] * 1.28
        if b["badge"]:
            out.append(f'<text x="{x + 9:.1f}" y="{ty - 1:.1f}" font-size="{b["bfs"]}" fill="{"#eaf2f8" if d <= 1 else "#7f8c8d"}">{html.escape(b["badge"])}</text>')
    if legend:
        out.append(legend_svg(x0, y1 + 8, model, lang))
    out.append("</svg>")
    return "\n".join(out)


def rel_label(r, lang):
    zh = {"causes": "导致", "enables": "使能", "depends_on": "依赖", "supports": "支持", "contradicts": "冲突",
          "compares": "对比", "precedes": "先于", "addresses": "针对", "measures": "测量", "limits": "限制",
          "cites": "引用", "part_of": "组成", "alternative_to": "替代", "increases": "升高", "decreases": "降低",
          "no_effect": "无显著影响", "associated_with": "相关"}
    base = zh.get(r["type"], r["type"]) if lang == "zh" else r["type"]
    if r.get("basis") == "I":
        base += " (推断)" if lang == "zh" else " (inferred)"
    return base


def rel_path(lay, r):
    a, b = lay.boxes[r["a_id"]], lay.boxes[r["b_id"]]
    sx, sy = lay.anchor(r["a_id"], b["x"])
    ex, ey = lay.anchor(r["b_id"], a["x"])
    if a.get("side") == b.get("side") and a.get("side") in ("left", "right") and (abs(a["x"] - b["x"]) < 40 or a.get("depth") == b.get("depth")):
        # same column: bulge outward
        sgn = 1 if a["side"] == "right" else -1
        sx, sy = a["x"] + sgn * a["w"] / 2, a["y"]
        ex, ey = b["x"] + sgn * b["w"] / 2, b["y"]
        edge = max(sgn * sx, sgn * ex) * sgn  # bulge past the wider of the two boxes
        bul = sgn * (40 + abs(ey - sy) * 0.18)
        c1, c2 = (edge + bul, sy), (edge + bul, ey)
    else:
        dy = -60 - abs(ex - sx) * 0.08
        c1, c2 = (sx + (ex - sx) * 0.3, sy + dy), (sx + (ex - sx) * 0.7, ey + dy)
    def bez(t):
        u = 1 - t
        return (u ** 3 * sx + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * ex,
                u ** 3 * sy + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * ey)

    def clear(pt, hw=26, hh=10):  # label box must not cover any node box
        for bx in lay.boxes.values():
            if "x" in bx and abs(pt[0] - bx["x"]) < bx["w"] / 2 + hw and abs(pt[1] - bx["y"]) < bx["h"] / 2 + hh:
                return False
        return True
    lx, ly = bez(0.5)
    for t in (0.5, 0.42, 0.58, 0.34, 0.66, 0.26, 0.74, 0.18, 0.82):
        if clear(bez(t)):
            lx, ly = bez(t)
            break
    return (sx, sy), c1, c2, (ex, ey), (lx, ly)


def legend_items(model, lang):
    zh = lang == "zh"
    items = [("box_solid", "实线框=有原文引文核验的事实" if zh else "solid box = fact with verified quote"),
             ("box_dash", "虚线框=推断(非原文陈述)" if zh else "dashed box = inference (not stated in source)"),
             ("badge", "角标=来源段落·依据类型" if zh else "badge = source paragraph · basis")]
    used = sorted({r["type"] for r in model["relations"] if r.get("valid")})
    for t in used:
        items.append(("rel:" + t, rel_label({"type": t}, lang)))
    return items


def legend_svg(x, y, model, lang):
    parts, cx = [], x + 16
    for kind, text in legend_items(model, lang):
        if kind == "box_solid":
            parts.append(f'<rect x="{cx:.1f}" y="{y + 10:.1f}" width="22" height="13" rx="3" fill="#fff" stroke="#1f6fb2" stroke-width="1.3"/>')
        elif kind == "box_dash":
            parts.append(f'<rect x="{cx:.1f}" y="{y + 10:.1f}" width="22" height="13" rx="3" fill="#fff" stroke="#1f6fb2" stroke-width="1.3" stroke-dasharray="4,3"/>')
        elif kind == "badge":
            parts.append(f'<text x="{cx:.1f}" y="{y + 21:.1f}" font-size="9.5" fill="#7f8c8d">P012·F</text>')
            cx += 20
        else:
            c = REL_COLORS.get(kind[4:], "#555")
            parts.append(f'<path d="M{cx:.1f},{y + 17:.1f} L{cx + 22:.1f},{y + 17:.1f}" stroke="{c}" stroke-width="1.6" stroke-dasharray="6,4" marker-end="url(#ar_{kind[4:]})"/>')
        parts.append(f'<text x="{cx + 28:.1f}" y="{y + 21:.1f}" font-size="10.5" fill="#34495e">{html.escape(text)}</text>')
        cx += 40 + text_w(text) * 10.5
    return "\n".join(parts)


# ------------------------------------------------------------------ matplotlib

def font_family(path):
    """Family name of a font file for run reports (never the local path)."""
    if not path:
        return None
    try:
        from matplotlib import ft2font
        return ft2font.FT2Font(path).family_name
    except Exception:
        return os.path.splitext(os.path.basename(str(path)))[0]


def find_cjk_font():
    """Return a font file path with CJK glyphs, or None."""
    cands = []
    if shutil.which("fc-list"):
        try:
            out = subprocess.run(["fc-list", ":lang=zh", "file"], capture_output=True, text=True, timeout=20).stdout
            cands += [l.split(":")[0].strip() for l in out.splitlines() if l.strip()]
        except Exception:
            pass
    pats = ["/usr/share/fonts/**/*CJK*", "/usr/share/fonts/**/*Han*", "/usr/share/fonts/**/*wqy*", "/usr/share/fonts/**/*WenQuanYi*",
            "/usr/share/fonts/**/*Droid*Fallback*", "/usr/share/fonts/**/*SimHei*", "/usr/share/fonts/**/*Hei*",
            "/usr/local/share/fonts/**/*", os.path.expanduser("~/.fonts/**/*"), "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc", "/System/Library/Fonts/STHeiti*", "/Library/Fonts/Arial Unicode.ttf",
            "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]
    for p in pats:
        cands += glob.glob(p, recursive=True)
    good = [c for c in cands if c.lower().endswith((".ttf", ".otf", ".ttc"))]
    pref = sorted(good, key=lambda p: (0 if re.search(r"sanscjk|notosanscjk|sourcehansans|pingfang|wqy-microhei|msyh", p.lower().replace(" ", "").replace("-", "")) else 1,
                                       0 if re.search(r"sc|cn|gb|simplified", os.path.basename(p).lower()) else 1, 0 if "bold" not in p.lower() else 1))
    for p in pref:
        try:
            from matplotlib import ft2font
            f = ft2font.FT2Font(p)
            # face 0 of a .ttc may be a Traditional/HK face: require simplified-only glyphs too
            if all(f.get_char_index(ord(ch)) for ch in "中稳远杂虑这们说"):
                return p
        except Exception:
            continue
    return None


def render_matplotlib(lay, model, png_path, pdf_path=None, title="", lang="zh", extra_pages=(), dpi=170):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
    from matplotlib.path import Path
    from matplotlib.patches import PathPatch
    font = find_cjk_font()
    fp = FontProperties(fname=font) if font else FontProperties(family="DejaVu Sans")
    need_cjk = any(has_cjk(n["label"]) for n in model["nodes"]) or lang == "zh"
    warn = None if (font or not need_cjk) else "no CJK font found: Chinese glyphs may render as boxes in PNG/PDF; the SVG/editable files are unaffected"

    def draw(L, ax_title):
        x0, y0, x1, y1 = L.bbox
        leg_h = 70
        W, H = x1 - x0, y1 - y0 + leg_h
        scale = 1 / 96.0
        fig = plt.figure(figsize=(max(4, W * scale), max(3, H * scale)))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_xlim(x0, x1)
        ax.set_ylim(y1 + leg_h, y0)
        ax.axis("off")
        pt = 72 / 96.0
        if ax_title:
            ax.text(x0 + 16, y0 + 30, ax_title, fontproperties=fp, fontsize=17 * pt, fontweight="bold", color="#1b2631")
        by = L.by
        for nid, b in L.boxes.items():
            n = by[nid]
            if n["parent"] is None or "x" not in b:
                continue
            p = L.boxes[n["parent"]]
            sx, sy = L.anchor(n["parent"], b["x"])
            ex, ey = L.anchor(nid, p["x"])
            mx = (sx + ex) / 2
            sw = 3.2 if b["depth"] == 1 else 2.0 if b["depth"] == 2 else 1.4
            path = Path([(sx, sy), (mx, sy), (mx, ey), (ex, ey)], [Path.MOVETO, Path.CURVE4, Path.CURVE4, Path.CURVE4])
            ax.add_patch(PathPatch(path, fill=False, edgecolor=n["_color"], lw=sw * pt, alpha=0.75))
        for r in model["relations"]:
            if not r.get("valid") or r["a_id"] not in L.boxes or r["b_id"] not in L.boxes or "x" not in L.boxes[r["a_id"]] or "x" not in L.boxes[r["b_id"]]:
                continue
            (sx, sy), c1, c2, (ex, ey), (lx, ly) = rel_path(L, r)
            c = REL_COLORS.get(r["type"], "#555")
            path = Path([(sx, sy), c1, c2, (ex, ey)], [Path.MOVETO, Path.CURVE4, Path.CURVE4, Path.CURVE4])
            ls = (0, (6, 4)) if r.get("basis") != "I" else (0, (2, 4))
            ax.add_patch(FancyArrowPatch(path=path, arrowstyle="<|-|>" if r.get("symmetric") else "-|>", mutation_scale=9,
                                         color=c, lw=1.6 * pt, linestyle=ls))
            ax.text(lx, ly, rel_label(r, lang), fontproperties=fp, fontsize=9.5 * pt, color=c, ha="center", va="center",
                    bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=c, lw=0.6 * pt, alpha=0.9))
        for nid, b in L.boxes.items():
            if "x" not in b:
                continue
            n = by[nid]
            d = b["depth"]
            col = n["_color"]
            x, y, w, h = b["x"] - b["w"] / 2, b["y"] - b["h"] / 2, b["w"], b["h"]
            stroke = "#c0392b" if (n.get("basis") == "F" and not n.get("verified")) or n.get("_error") else col
            ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={8 if d <= 1 else 5}",
                                        fc=col if d <= 1 else "white", ec=stroke, lw=(2 if d <= 1 else 1.3) * pt,
                                        linestyle="--" if n.get("basis") == "I" else "-"))
            ty = y + 6 + b["fs"]
            for ln in b["lines"]:
                ax.text(x + 9, ty, ln, fontproperties=fp, fontsize=b["fs"] * pt, color="white" if d <= 1 else "#1b2631",
                        fontweight="bold" if d <= 1 else "normal", va="baseline")
                ty += b["fs"] * 1.28
            if b["badge"]:
                ax.text(x + 9, ty - 1, b["badge"], fontproperties=fp, fontsize=b["bfs"] * pt,
                        color="#eaf2f8" if d <= 1 else "#7f8c8d", va="baseline")
        # legend
        cx, ly = x0 + 16, y1 + 8
        for kind, text in legend_items(model, lang):
            if kind.startswith("box"):
                ax.add_patch(FancyBboxPatch((cx, ly + 10), 22, 13, boxstyle="round,pad=0,rounding_size=3", fc="white",
                                            ec="#1f6fb2", lw=1.3 * pt, linestyle="--" if kind == "box_dash" else "-"))
            elif kind == "badge":
                ax.text(cx, ly + 21, "P012·F", fontproperties=fp, fontsize=9.5 * pt, color="#7f8c8d", va="baseline")
                cx += 20
            else:
                c = REL_COLORS.get(kind[4:], "#555")
                ax.add_patch(FancyArrowPatch((cx, ly + 17), (cx + 22, ly + 17), arrowstyle="-|>", mutation_scale=8, color=c,
                                             lw=1.6 * pt, linestyle=(0, (6, 4))))
            ax.text(cx + 28, ly + 21, text, fontproperties=fp, fontsize=10.5 * pt, color="#34495e", va="baseline")
            cx += 40 + text_w(text) * 10.5
        return fig

    figs = [draw(lay, title)] + [draw(L, t) for L, t in extra_pages]
    figs[0].savefig(png_path, dpi=dpi, facecolor="white")
    if pdf_path:
        from matplotlib.backends.backend_pdf import PdfPages
        with PdfPages(pdf_path) as pdf:
            for f in figs:
                pdf.savefig(f, facecolor="white")
    for f in figs:
        plt.close(f)
    return {"renderer": "matplotlib", "font": font_family(font), "warning": warn}


def svg_fallback(svg_path, png_path, pdf_path, log):
    """Try external converters when matplotlib is unavailable or failed."""
    done = {"png": False, "pdf": False}

    def ok(p):
        return os.path.isfile(p) and os.path.getsize(p) > 500

    tries = []
    if shutil.which("rsvg-convert"):
        tries.append(("rsvg-convert", lambda: subprocess.run(["rsvg-convert", "-f", "png", "-o", png_path, svg_path], timeout=120),
                      lambda: subprocess.run(["rsvg-convert", "-f", "pdf", "-o", pdf_path, svg_path], timeout=120)))
    try:
        import cairosvg  # noqa
        tries.append(("cairosvg", lambda: cairosvg.svg2png(url=svg_path, write_to=png_path),
                      lambda: cairosvg.svg2pdf(url=svg_path, write_to=pdf_path)))
    except Exception:
        pass
    if shutil.which("inkscape"):
        tries.append(("inkscape", lambda: subprocess.run(["inkscape", svg_path, "--export-filename", png_path], timeout=180),
                      lambda: subprocess.run(["inkscape", svg_path, "--export-filename", pdf_path], timeout=180)))
    for exe in ("chromium", "chromium-browser", "google-chrome", "chrome", "headless_shell"):
        if shutil.which(exe):
            e = shutil.which(exe)
            tries.append((exe, lambda e=e: subprocess.run([e, "--headless", "--no-sandbox", "--disable-gpu", f"--screenshot={png_path}",
                                                            "--window-size=2400,1800", "file://" + os.path.abspath(svg_path)], timeout=120),
                          lambda e=e: subprocess.run([e, "--headless", "--no-sandbox", "--disable-gpu", f"--print-to-pdf={pdf_path}",
                                                      "file://" + os.path.abspath(svg_path)], timeout=120)))
            break
    try:
        from playwright.sync_api import sync_playwright  # noqa

        def pw(kind):
            with sync_playwright() as p:
                b = p.chromium.launch(args=["--no-sandbox"])
                pg = b.new_page()
                pg.goto("file://" + os.path.abspath(svg_path))
                if kind == "png":
                    pg.screenshot(path=png_path, full_page=True)
                else:
                    pg.pdf(path=pdf_path, print_background=True)
                b.close()
        tries.append(("playwright", lambda: pw("png"), lambda: pw("pdf")))
    except Exception:
        pass
    for exe in ("soffice", "libreoffice"):
        if shutil.which(exe):
            e = shutil.which(exe)
            od = os.path.dirname(os.path.abspath(png_path))
            tries.append((exe, lambda e=e: subprocess.run([e, "--headless", "--convert-to", "png", "--outdir", od, svg_path], timeout=180),
                          lambda e=e: subprocess.run([e, "--headless", "--convert-to", "pdf", "--outdir", od, svg_path], timeout=180)))
            break
    for name, fpng, fpdf in tries:
        for kind, fn, path in (("png", fpng, png_path), ("pdf", fpdf, pdf_path)):
            if done[kind] or not path:
                continue
            try:
                fn()
                if ok(path):
                    done[kind] = name
                    log.append(f"{kind} preview rendered by {name}")
            except Exception as ex:
                log.append(f"{kind} via {name} failed: {type(ex).__name__}")
        if done["png"] and (done["pdf"] or not pdf_path):
            break
    return done


def render_graphviz(dot_path, out_png, log):
    if not shutil.which("dot"):
        return False
    try:
        subprocess.run(["dot", "-Tpng", "-Gdpi=110", "-o", out_png, dot_path], timeout=120, check=True,
                       capture_output=True)
        log.append("graphviz PNG rendered from mindmap.dot")
        return True
    except Exception as ex:
        log.append(f"graphviz render failed: {type(ex).__name__}")
        return False
