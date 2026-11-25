#!/usr/bin/env python3
"""ga_build.py - build a graphical abstract from a JSON spec, deterministically.

Usage:
  python3 ga_build.py --spec /app/work/ga_spec.json [--out /app/output] [--sources /app/work/sources]
                      [--case /input/case.json] [--tag v1]

One spec in, the same figure out (no randomness). Writes into --out:
  graphical_abstract[_<tag>].svg   layered, named, text-editable SVG (the editable source; ids carry data-source)
  graphical_abstract[_<tag>].png   raster export at the spec dpi (matplotlib; fallbacks: cairosvg, rsvg-convert,
                                   inkscape, magick, or pdftoppm/gs from the PDF)
  graphical_abstract[_<tag>].pdf   vector export with embedded fonts (matplotlib; fallback: stdlib PDF writer)
  ga_spec[_<tag>].json             copy of the spec actually used (rebuild input)
  build_report[_<tag>].json        layout, text-overflow, font, pixel, colour and source-trace checks
  caption.md                       caption / legend text (what goes in the caption, not on the figure)
  result.json                      contract-complete result (all output_contract fields + case_id)

Stdlib only for the SVG, trace and result; matplotlib / PIL are optional and guarded.
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

VERSION = "ga_build 1.4.0"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ga_trace  # noqa: E402

# Okabe-Ito colour-blind-safe palette (ordered so neighbours also differ in grey level)
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#F0E442", "#CC79A7", "#56B4E9", "#D55E00", "#000000"]
ROLE_TINT = {"question": "#FDF1E3", "problem": "#FDF1E3", "background": "#FDF1E3",
             "method": "#E8F1FA", "approach": "#E8F1FA", "design": "#E8F1FA",
             "result": "#E9F6F0", "results": "#E9F6F0", "finding": "#E9F6F0", "findings": "#E9F6F0",
             "conclusion": "#F4ECF5", "impact": "#F4ECF5", "implication": "#F4ECF5"}
ROLE_ACCENT = {"question": "#B35C00", "problem": "#B35C00", "background": "#B35C00",
               "method": "#005A8C", "approach": "#005A8C", "design": "#005A8C",
               "result": "#00704F", "results": "#00704F", "finding": "#00704F", "findings": "#00704F",
               "conclusion": "#7D3C78", "impact": "#7D3C78", "implication": "#7D3C78"}
REL_STYLE = {  # type -> (dash, head, legend label)
    "activates": ("", "arrow", "activates / increases"),
    "increases": ("", "arrow", "activates / increases"),
    "causes": ("", "arrow", "causes / leads to"),
    "leads_to": ("", "arrow", "causes / leads to"),
    "produces": ("", "arrow", "produces / converts to"),
    "converts": ("", "arrow", "produces / converts to"),
    "flow": ("", "arrow", "process step"),
    "inhibits": ("", "tbar", "inhibits / decreases"),
    "decreases": ("", "tbar", "inhibits / decreases"),
    "binds": ("10,7", "none", "binds / interacts"),
    "interacts": ("10,7", "none", "binds / interacts"),
    "associates": ("4,6", "none", "associated (not causal)"),
    "correlates": ("4,6", "none", "associated (not causal)"),
    "measures": ("10,7", "arrow", "measured by / readout"),
    "proposed": ("4,6", "arrow", "proposed link (hypothesis)"),
    "hypothesised": ("4,6", "arrow", "proposed link (hypothesis)"),
    "transports": ("", "open", "moves / transports to"),
}
FONT_FAMILY = "DejaVu Sans, Arial, Helvetica, sans-serif"
CJK_RE = re.compile(r"[⺀-鿿가-힯＀-￯]")


SUP = str.maketrans("0123456789-", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b")
UNIT_POW_RE = re.compile(r"(?<![A-Za-z0-9])(mm|cm|dm|km|nm|um|\u00b5m|\u03bcm|m)([23])(?![A-Za-z0-9])")


SUP_BACK = {ord(v): k for k, v in zip("0123456789-", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b")}


def typo(s):
    """Typographic normalisation for rendered text only (the spec keeps the author's string): +/- -> plus-minus,
    -> -> arrow, <= / >= -> inequality signs, unit powers mm3 -> mm superscript 3, 10^6 -> 10 superscript 6."""
    s = str(s)
    s = s.replace("+/-", "\u00b1").replace("-->", "\u2192").replace("->", "\u2192")
    s = s.replace("<=", "\u2264").replace(">=", "\u2265")
    s = re.sub(r"(?<=[\w)]) x (?=\d)|(?<=\d)x(?=\d)", lambda m_: m_.group(0).replace("x", "\u00d7"), s)
    s = UNIT_POW_RE.sub(lambda m_: m_.group(1) + m_.group(2).translate(SUP), s)
    s = re.sub(r"(\d ?)u(g|L|l|M|mol|m)\b", "\\1\u00b5\\2", s)  # 40 uL -> 40 microlitre (micro units after a number)
    s = re.sub(r"10\^\(?(-?\d+)\)?", lambda m_: "10" + m_.group(1).translate(SUP), s)
    return s


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def slug(s, n=40):
    s = re.sub(r"[^A-Za-z0-9]+", "-", str(s)).strip("-").lower()
    return (s or "x")[:n]


def text_width(s, size):
    """Heuristic advance width (DejaVu Sans is wide: ~0.58 em average for Latin, 1 em for CJK)."""
    w = 0.0
    for ch in str(s):
        if CJK_RE.match(ch):
            w += 1.0
        elif ch in "il.,:;'|!":
            w += 0.30
        elif ch in "mwMW@%":
            w += 0.88
        elif ch.isupper():
            w += 0.68
        elif ch == " ":
            w += 0.32
        else:
            w += 0.58
    return w * size


def wrap(s, size, width):
    """Greedy wrap by words (CJK by character). Returns list of lines."""
    s = str(s or "").strip()
    if not s:
        return []
    tokens = re.findall(r"[⺀-鿿]|[^\s⺀-鿿-]+-(?=[^\s\d])|[^\s⺀-鿿]+|\s+", s)  # break after a hyphen, not inside a word
    lines, cur = [], ""
    for t in tokens:
        if t.isspace():
            if cur:
                cur += " "
            continue
        cand = cur + t
        if text_width(cand.rstrip(), size) <= width or not cur.strip():
            cur = cand
        else:
            lines.append(cur.rstrip())
            cur = t
    if cur.strip():
        lines.append(cur.rstrip())
    out = []
    wrap.hard = False
    for ln in lines:  # hard-split words longer than the width
        while text_width(ln, size) > width and len(ln) > 4:
            wrap.hard = True
            k = max(3, int(len(ln) * width / text_width(ln, size)) - 1)
            out.append(ln[:k] + "-")
            ln = ln[k:]
        out.append(ln)
    return out


wrap.hard = False


def cap_hint(s, min_size, width, max_lines):
    """How much text fits, for FAIL messages: lets the agent shorten in one step instead of guessing."""
    per_line = max(4, int(width / (text_width("abcdefghij klmnopqrstuvwxyz", min_size) / 27.0)))
    return "about %d characters fit here (%d line(s) x ~%d), it has %d" % (per_line * max_lines * 0.92, max_lines, per_line, len(str(s)))


def fit_text(s, size, min_size, width, max_lines):
    """Shrink font until the wrapped text fits max_lines; returns (lines, size, fits)."""
    sz = size
    while True:
        lines = wrap(s, sz, width)
        if (len(lines) <= max_lines and not wrap.hard) or sz <= min_size:  # shrink rather than split a word
            fits = len(lines) <= max_lines
            if not fits:
                lines = lines[:max_lines]
                if lines:
                    last = lines[-1]
                    while last and text_width(last + "...", sz) > width:
                        last = last[:-1]
                    lines[-1] = last.rstrip() + "..."
            return lines, sz, fits
        sz = max(min_size, sz - 2)


def nice_ticks(lo, hi, n=4):
    if hi <= lo:
        hi = lo + 1
    span = hi - lo
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), default=raw)
    t0 = math.floor(lo / step) * step
    ticks = []
    t = t0
    while True:
        ticks.append(round(t, 10))
        if t >= hi - step * 1e-9:
            break
        t += step
    return ticks, step


def fmt_num(v, fmt=None):
    if fmt:  # accepts "{:.1f}", ".1f" / ",.0f" (format spec) and "%.1f"
        f = str(fmt).strip()
        for attempt in (lambda: f.format(v) if "{" in f else None,
                        lambda: (f % v) if f.startswith("%") else None,
                        lambda: format(v, f.lstrip(":"))):
            try:
                out = attempt()
            except Exception:
                out = None
            if out and re.search(r"\d", out):
                return out
    if isinstance(v, (int,)) or (isinstance(v, float) and float(v).is_integer() and abs(v) < 1e6):
        return str(int(v))
    return ("%.3g" % v) if abs(v) < 0.01 or abs(v) >= 1e4 else ("%.2f" % v).rstrip("0").rstrip(".")


class Canvas:
    """Primitive recorder. Every primitive belongs to a layer and has an id; renders to SVG, matplotlib, PDF."""

    def __init__(self, W, H):
        self.W, self.H = W, H
        self.items = []
        self.ids = set()

    def _id(self, base):
        b = slug(base, 60)
        i, k = b, 2
        while i in self.ids:
            i = "%s-%d" % (b, k)
            k += 1
        self.ids.add(i)
        return i

    def add(self, kind, layer, eid, src=None, **kw):
        it = dict(kind=kind, layer=layer, id=self._id(eid), src=src or "")
        it.update(kw)
        self.items.append(it)
        return it

    def rect(self, layer, eid, x, y, w, h, fill="none", stroke="none", sw=0, rx=0, src=None, dash=""):
        return self.add("rect", layer, eid, src, x=x, y=y, w=w, h=h, fill=fill, stroke=stroke, sw=sw, rx=rx, dash=dash)

    def ellipse(self, layer, eid, cx, cy, rx, ry, fill="none", stroke="none", sw=0, src=None):
        return self.add("ellipse", layer, eid, src, cx=cx, cy=cy, rx=rx, ry=ry, fill=fill, stroke=stroke, sw=sw)

    def poly(self, layer, eid, pts, fill="none", stroke="none", sw=0, closed=True, dash="", src=None):
        return self.add("poly", layer, eid, src, pts=[(round(a, 1), round(b, 1)) for a, b in pts], fill=fill,
                        stroke=stroke, sw=sw, closed=closed, dash=dash)

    def text(self, layer, eid, x, y, lines, size, color="#222222", weight="normal", anchor="start", src=None,
             box=None, italic=False, lh=1.22, rotate=0, role=""):
        if isinstance(lines, str):
            lines = [lines]
        lines = [typo(ln) for ln in lines]
        return self.add("text", layer, eid, src, x=x, y=y, lines=list(lines), size=size, color=color, weight=weight,
                        anchor=anchor, box=box, italic=italic, lh=lh, rotate=rotate, role=role)


# ----------------------------------------------------------------------------------------------- icons
def draw_icon(cv, kind, cx, cy, s, color, eid, src):
    """Simple, recognisable, editable vector icons. s = icon box size."""
    k = (kind or "generic").lower()
    L = "layer-entities"
    dark = "#333333"
    r = s / 2
    if k in ("cell", "bacterium", "bacteria", "neuron"):
        if k in ("bacterium", "bacteria"):
            cv.rect(L, eid + "-body", cx - r, cy - r * 0.45, s, r * 0.9, fill=color, stroke=dark, sw=2, rx=r * 0.45, src=src)
        else:
            cv.ellipse(L, eid + "-membrane", cx, cy, r, r * 0.78, fill=color, stroke=dark, sw=2, src=src)
            cv.ellipse(L, eid + "-nucleus", cx + r * 0.15, cy, r * 0.32, r * 0.28, fill="#FFFFFF", stroke=dark, sw=1.5, src=src)
    elif k in ("molecule", "compound", "small_molecule", "ligand", "metabolite", "drug"):
        pts = [(cx + r * 0.8 * math.cos(math.radians(a)), cy + r * 0.8 * math.sin(math.radians(a))) for a in range(30, 390, 60)]
        cv.poly(L, eid + "-ring", pts, fill=color, stroke=dark, sw=2.5, src=src)
        cv.ellipse(L, eid + "-atom", pts[0][0] + r * 0.25, pts[0][1] - r * 0.15, r * 0.16, r * 0.16, fill=dark, src=src)
    elif k in ("protein", "enzyme", "receptor", "antibody", "complex"):
        for i, (dx, dy) in enumerate([(-0.35, 0.1), (0.3, 0.15), (0.0, -0.3)]):
            cv.ellipse(L, eid + "-dom%d" % i, cx + dx * r, cy + dy * r, r * 0.5, r * 0.42, fill=color, stroke=dark, sw=2, src=src)
    elif k in ("gene", "dna", "rna", "sequence", "genome"):
        a = [(cx - r + i * s / 16, cy + r * 0.35 * math.sin(i * math.pi / 4)) for i in range(17)]
        b = [(cx - r + i * s / 16, cy - r * 0.35 * math.sin(i * math.pi / 4)) for i in range(17)]
        cv.poly(L, eid + "-strand1", a, stroke=color, sw=5, closed=False, src=src)
        cv.poly(L, eid + "-strand2", b, stroke=dark, sw=3, closed=False, src=src)
    elif k in ("material", "crystal", "lattice", "nanoparticle", "film", "catalyst"):
        g = 3
        for i in range(g):
            for j in range(g):
                cv.ellipse(L, eid + "-site%d%d" % (i, j), cx - r * 0.6 + i * r * 0.6, cy - r * 0.6 + j * r * 0.6,
                           r * 0.2, r * 0.2, fill=color if (i + j) % 2 == 0 else "#FFFFFF", stroke=dark, sw=1.5, src=src)
    elif k in ("device", "electrode", "battery", "chip", "sensor", "instrument", "reactor"):
        cols = [color, "#DDDDDD", color, "#999999"]
        for i in range(4):
            cv.rect(L, eid + "-layer%d" % i, cx - r, cy - r * 0.6 + i * r * 0.3, s, r * 0.3, fill=cols[i], stroke=dark, sw=1.5, src=src)
    elif k in ("sample", "tube", "solution", "blood", "serum", "specimen"):
        cv.rect(L, eid + "-tube", cx - r * 0.3, cy - r, r * 0.6, s * 0.95, fill="#FFFFFF", stroke=dark, sw=2, rx=r * 0.3, src=src)
        cv.rect(L, eid + "-liquid", cx - r * 0.3, cy - r * 0.1, r * 0.6, r * 1.05, fill=color, stroke=dark, sw=1, rx=r * 0.3, src=src)
    elif k in ("plant", "crop", "seedling", "leaf"):
        cv.poly(L, eid + "-stem", [(cx, cy + r), (cx, cy - r * 0.7)], stroke="#2E6B2E", sw=4, closed=False, src=src)
        cv.ellipse(L, eid + "-leaf1", cx - r * 0.38, cy - r * 0.1, r * 0.4, r * 0.18, fill=color, stroke=dark, sw=1.5, src=src)
        cv.ellipse(L, eid + "-leaf2", cx + r * 0.38, cy - r * 0.45, r * 0.4, r * 0.18, fill=color, stroke=dark, sw=1.5, src=src)
        cv.rect(L, eid + "-soil", cx - r * 0.8, cy + r * 0.8, r * 1.6, r * 0.2, fill="#B08A5A", stroke=dark, sw=1, src=src)
    elif k in ("fungus", "hyphae", "network", "neuron_network", "graph", "microbiome", "community"):
        segs = [((0, 0.8), (0, 0)), ((0, 0), (-0.6, -0.5)), ((0, 0), (0.6, -0.4)), ((-0.6, -0.5), (-0.9, -0.1)),
                ((-0.6, -0.5), (-0.4, -0.9)), ((0.6, -0.4), (0.9, -0.8)), ((0.6, -0.4), (0.85, 0.2)), ((0, 0.8), (-0.7, 0.6))]
        for i, ((a1, b1), (a2, b2)) in enumerate(segs):
            cv.poly(L, eid + "-edge%d" % i, [(cx + a1 * r, cy + b1 * r), (cx + a2 * r, cy + b2 * r)], stroke=dark, sw=3, closed=False, src=src)
        for i, (a1, b1) in enumerate([(0, 0), (-0.6, -0.5), (0.6, -0.4), (0, 0.8)]):
            cv.ellipse(L, eid + "-node%d" % i, cx + a1 * r, cy + b1 * r, r * 0.16, r * 0.16, fill=color, stroke=dark, sw=1.5, src=src)
    elif k in ("organism", "mouse", "animal", "patient", "human", "cohort"):
        cv.ellipse(L, eid + "-body", cx, cy + r * 0.25, r * 0.85, r * 0.5, fill=color, stroke=dark, sw=2, src=src)
        cv.ellipse(L, eid + "-head", cx + r * 0.75, cy - r * 0.25, r * 0.3, r * 0.3, fill=color, stroke=dark, sw=2, src=src)
    elif k in ("tissue", "organ", "tumor", "tumour", "organoid"):
        cv.rect(L, eid + "-tissue", cx - r, cy - r * 0.75, s, r * 1.5, fill=color, stroke=dark, sw=2, rx=r * 0.4, src=src)
        for i in range(3):
            cv.ellipse(L, eid + "-c%d" % i, cx - r * 0.5 + i * r * 0.5, cy, r * 0.17, r * 0.17, fill="#FFFFFF", stroke=dark, sw=1, src=src)
    elif k in ("data", "model", "algorithm", "computer", "simulation", "software", "dataset"):
        cv.rect(L, eid + "-screen", cx - r, cy - r * 0.7, s, r * 1.15, fill="#FFFFFF", stroke=dark, sw=2.5, rx=6, src=src)
        for i, hh in enumerate([0.3, 0.6, 0.45, 0.8]):
            cv.rect(L, eid + "-bar%d" % i, cx - r * 0.7 + i * r * 0.38, cy + r * 0.3 - r * hh, r * 0.25, r * hh, fill=color, src=src)
        cv.rect(L, eid + "-stand", cx - r * 0.3, cy + r * 0.5, r * 0.6, r * 0.12, fill=dark, src=src)
    elif k in ("virus", "pathogen", "particle"):
        cv.ellipse(L, eid + "-capsid", cx, cy, r * 0.6, r * 0.6, fill=color, stroke=dark, sw=2, src=src)
        for i in range(8):
            a = i * math.pi / 4
            cv.poly(L, eid + "-spike%d" % i, [(cx + r * 0.6 * math.cos(a), cy + r * 0.6 * math.sin(a)),
                                               (cx + r * 0.92 * math.cos(a), cy + r * 0.92 * math.sin(a))],
                    stroke=dark, sw=3, closed=False, src=src)
    else:  # generic process / concept box
        cv.rect(L, eid + "-box", cx - r, cy - r * 0.6, s, r * 1.2, fill=color, stroke=dark, sw=2, rx=12, src=src)


def light(hexc, f=0.55):
    hexc = hexc.lstrip("#")
    r, g, b = (int(hexc[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02X%02X%02X" % tuple(int(c + (255 - c) * f) for c in (r, g, b))


def lum(hexc):
    hexc = hexc.lstrip("#")
    r, g, b = (int(hexc[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.299 * r + 0.587 * g + 0.114 * b


# ----------------------------------------------------------------------------------------------- arrows
def arrow(cv, eid, p0, p1, rtype, color="#333333", sw=3.5, src=None, curve=0.0, layer="layer-relations", path=None):
    dash, head, _ = REL_STYLE.get(rtype, ("", "arrow", rtype))
    (x0, y0), (x1, y1) = p0, p1
    if path:
        pts = [tuple(q) for q in path]
    elif curve:
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy) or 1
        cx, cy = mx - dy / L * curve, my + dx / L * curve
        pts = [((1 - t) ** 2 * x0 + 2 * (1 - t) * t * cx + t * t * x1, (1 - t) ** 2 * y0 + 2 * (1 - t) * t * cy + t * t * y1)
               for t in [i / 16 for i in range(17)]]
    else:
        pts = [(x0, y0), (x1, y1)]
    ax, ay = pts[-2]
    ang = math.atan2(y1 - ay, x1 - ax)
    hl = 9 + sw * 2.6
    if head in ("arrow", "open"):  # shorten the line so it ends under the head
        pts[-1] = (x1 - math.cos(ang) * hl * 0.8, y1 - math.sin(ang) * hl * 0.8)
    if dash:  # dashes as explicit segments (some SVG converters drop stroke-dasharray)
        on, off = [float(v) * max(1.0, sw / 3.5) for v in dash.split(",")[:2]]
        dense = []
        for (xa, ya), (xb, yb) in zip(pts[:-1], pts[1:]):
            n = max(1, int(math.hypot(xb - xa, yb - ya) / 2))
            dense += [(xa + (xb - xa) * i / n, ya + (yb - ya) * i / n) for i in range(n)]
        dense.append(pts[-1])
        seg, acc, si, drawing = [dense[0]], 0.0, 0, True
        for q0, q1 in zip(dense[:-1], dense[1:]):
            acc += math.hypot(q1[0] - q0[0], q1[1] - q0[1])
            if drawing:
                seg.append(q1)
            if acc >= (on if drawing else off):
                if drawing and len(seg) > 1:
                    cv.poly(layer, eid + "-dash%d" % si, [seg[0], seg[-1]] if len(seg) < 3 else seg, stroke=color, sw=sw, closed=False, src=src)
                    si += 1
                drawing, acc, seg = not drawing, 0.0, [q1]
        if drawing and len(seg) > 1:
            cv.poly(layer, eid + "-dash%d" % si, seg, stroke=color, sw=sw, closed=False, src=src)
    else:
        cv.poly(layer, eid + "-line", pts, stroke=color, sw=sw, closed=False, src=src)
    if head == "arrow":
        hw = hl * 0.55
        cv.poly(layer, eid + "-head", [(x1, y1),
                                        (x1 - hl * math.cos(ang) + hw * math.sin(ang), y1 - hl * math.sin(ang) - hw * math.cos(ang)),
                                        (x1 - hl * math.cos(ang) - hw * math.sin(ang), y1 - hl * math.sin(ang) + hw * math.cos(ang))],
                fill=color, stroke=color, sw=1, src=src)
    elif head == "open":
        hw = hl * 0.55
        cv.poly(layer, eid + "-head", [(x1 - hl * math.cos(ang) + hw * math.sin(ang), y1 - hl * math.sin(ang) - hw * math.cos(ang)),
                                        (x1, y1),
                                        (x1 - hl * math.cos(ang) - hw * math.sin(ang), y1 - hl * math.sin(ang) + hw * math.cos(ang))],
                stroke=color, sw=sw, closed=False, src=src)
    elif head == "tbar":
        hw = hl * 0.7
        cv.poly(layer, eid + "-tbar", [(x1 + hw * math.sin(ang), y1 - hw * math.cos(ang)),
                                        (x1 - hw * math.sin(ang), y1 + hw * math.cos(ang))],
                stroke=color, sw=sw + 1.5, closed=False, src=src)


# ----------------------------------------------------------------------------------------------- layout
_UNIT_RE = re.compile(r"\(([^()]*(?:nM|uM|µM|mM|mg|g|kg|mm|cm|µm|um|nm|min|h|s|d|%|°C|mL|L|fold|kDa|Da|mol)[^()]*)\)\s*$")
_POS_W = re.compile(r"\b(activat\w*|induc\w*|promot\w*|increas\w*|stimulat\w*|enhanc\w*|drives?)\b", re.I)
_NEG_W = re.compile(r"\b(inhibit\w*|block\w*|repress\w*|suppress\w*|decreas\w*|reduc\w*|degrad\w*|destroy\w*)\b", re.I)


def semantic_checks(spec, issues):
    """Science-grammar checks the renderer cannot see: one quantity per chart axis, relation glyph vs its label."""
    for i, p in enumerate(spec.get("panels") or []):
        pid = "panel-%d" % (i + 1)
        ch = p.get("chart") or {}
        units = set()
        for s_ in ch.get("series") or []:
            m = _UNIT_RE.search(str((s_ or {}).get("label", ""))) if isinstance(s_, dict) else None
            if m:
                units.add(m.group(1).strip())
        if len(units) > 1:
            issues.append(("data", "fail", "chart in %s mixes quantities with different units on one axis %s: bar lengths "
                           "are not comparable. Plot one quantity (one unit) per chart; move the others to highlights, "
                           "bullets, a second results panel or the caption" % (pid, sorted(units))))
        for r in p.get("relations") or []:
            lab, t = str(r.get("label") or ""), str(r.get("type") or "")
            if _POS_W.search(lab) and t in ("inhibits", "binds", "associates", "measures"):
                issues.append(("relations", "warn", "%s: %s->%s is labelled '%s' but drawn as '%s'; the glyph must match "
                               "the stated effect (activates / produces / proposed)" % (pid, r.get("from"), r.get("to"), lab, t)))
            elif _NEG_W.search(lab) and t in ("activates", "binds", "associates"):
                issues.append(("relations", "warn", "%s: %s->%s is labelled '%s' but drawn as '%s'; a negative effect is "
                               "'inhibits'" % (pid, r.get("from"), r.get("to"), lab, t)))


def build(spec, issues):
    semantic_checks(spec, issues)
    cv_spec = spec.get("canvas", {}) or {}
    dpi = int(cv_spec.get("dpi", 300))
    if cv_spec.get("width_mm") and cv_spec.get("height_mm"):
        W = int(round(float(cv_spec["width_mm"]) / 25.4 * dpi))
        H = int(round(float(cv_spec["height_mm"]) / 25.4 * dpi))
    else:
        W = int(cv_spec.get("width_px", 2400))
        H = int(cv_spec.get("height_px", 1200))
    if W * H > 60e6 or W < 400 or H < 200:
        issues.append(("canvas", "warn", "canvas %dx%d px out of range; clamped" % (W, H)))
        W, H = max(400, min(W, 9000)), max(200, min(H, 6000))
    k = min(W / 2400.0, H / 1200.0, 1.6)
    mm_based = bool(cv_spec.get("width_mm") and cv_spec.get("height_mm"))
    # print-sized canvases (mm): 7 pt floor at the export dpi; pixel canvases (screen / TOC images): scale with size
    floor = 7 * dpi / 72.0 if (mm_based and W >= 1600) else max(11.0, 18 * k)
    F = {"title": 56 * k, "sub": 32 * k, "head": 40 * k, "body": 32 * k, "label": 30 * k, "small": 26 * k,
         "min": max(floor, 18 * k)}
    for key in ("title", "head", "body", "label", "small"):
        F[key] = max(F[key], F["min"] if key != "title" else F["min"] * 1.4)
    cv = Canvas(W, H)
    m = 36 * k
    cv.rect("layer-background", "background", 0, 0, W, H, fill="#FFFFFF")

    # groups and colours
    groups = spec.get("groups") or {}
    gcol = {}
    for i, (gid, g) in enumerate(groups.items()):
        g = g if isinstance(g, dict) else {"label": str(g)}
        gcol[gid] = g.get("color") or PALETTE[i % len(PALETTE)]
    used_groups, used_rel = [], []

    def colour_of(gid, default="#BBBBBB"):
        if gid and gid in gcol:
            if gid not in used_groups:
                used_groups.append(gid)
            return gcol[gid]
        if gid:
            issues.append(("legend", "warn", "group '%s' used but not declared in groups" % gid))
        return default

    # title band
    y = m
    title_lines, tsz, ok = fit_text(spec.get("title", "Graphical abstract"), F["title"], F["min"] * 1.3, W - 2 * m, 2)
    if not ok:
        issues.append(("text_fit", "fail", "title cut with '...' on the figure; shorten it to <= 2 lines"))
    cv.text("layer-text", "title", m, y + tsz, title_lines, tsz, weight="bold", color="#111111", src=spec.get("title_source"),
            box=(m, y, W - 2 * m, tsz * 1.25 * len(title_lines)), role="title")
    y += tsz * 1.22 * len(title_lines) + 6 * k
    if spec.get("subtitle"):
        sl, ssz, ok = fit_text(spec["subtitle"], F["sub"], F["min"], W - 2 * m, 1)
        if not ok:
            issues.append(("text_fit", "fail", "subtitle cut with '...'; one short line"))
        cv.text("layer-text", "subtitle", m, y + ssz, sl, ssz, color="#555555", src=spec.get("subtitle_source"),
                box=(m, y, W - 2 * m, ssz * 1.3), role="subtitle")
        y += ssz * 1.3
    top = y + 14 * k

    # bottom band: legend + footer
    footer = spec.get("footer") or ""
    fsz = F["small"]
    foot_h = fsz * 1.5 if footer else 0
    legend_h = 2 * F["small"] * 1.55 + 16 * k
    bottom = H - m - foot_h - legend_h

    panels = spec.get("panels") or []
    n = max(1, len(panels))
    if not (3 <= len(panels) <= 6):
        issues.append(("structure", "warn", "%d panels; a graphical abstract normally has 3-5 (question, method, results, conclusion)" % len(panels)))
    gap = 64 * k
    # panel widths: a chart needs more width than a text or icon panel (weight 1.25 vs 1.0; spec "width_weight"
    # on a panel overrides), so axes, bars and category labels are not squeezed while text panels sit half empty
    wts = []
    for p in panels:
        try:
            wt = float(p.get("width_weight")) if p.get("width_weight") is not None else (1.25 if p.get("chart") else 1.0)
        except Exception:
            wt = 1.0
        wts.append(min(2.5, max(0.5, wt)))
    wts = wts or [1.0]
    avail_w = W - 2 * m - (n - 1) * gap
    pws = [avail_w * wt / sum(wts) for wt in wts]
    pxs = [m + sum(pws[:i]) + i * gap for i in range(len(pws))]
    ph = bottom - top
    ent_pos = {}  # entity id -> (cx, cy, s, panel index)
    rel_jobs = []
    panel_boxes = []
    for pi, p in enumerate(panels):
        role = str(p.get("role", "")).lower()
        tint = p.get("tint") or ROLE_TINT.get(role, "#F3F3F3")
        acc = p.get("accent") or ROLE_ACCENT.get(role, "#444444")
        px, pw = pxs[pi], pws[pi]
        pid = "panel-%d-%s" % (pi + 1, slug(role or p.get("heading", "panel"), 20))
        panel_boxes.append((pid, px, top, pw, ph))
        cv.rect("layer-panels", pid, px, top, pw, ph, fill=tint, stroke=acc, sw=2.5 * k, rx=22 * k, src=p.get("source"))
        # header: number badge + heading
        bx = px + 20 * k
        br = 24 * k
        hy = top + 20 * k
        cv.ellipse("layer-panels", pid + "-badge", bx + br, hy + br, br, br, fill=acc)
        cv.text("layer-text", pid + "-badge-num", bx + br, hy + br + F["head"] * 0.36, [str(pi + 1)], F["head"] * 0.95,
                color="#FFFFFF", weight="bold", anchor="middle", role="badge")
        hx = bx + 2 * br + 14 * k
        hw = px + pw - 18 * k - hx
        hl, hsz, ok = fit_text(p.get("heading", role.title()), F["head"], F["min"], hw, 2)
        if not ok:
            issues.append(("text_fit", "fail", "panel %d heading cut with '...'; use 1-3 words" % (pi + 1)))
        cv.text("layer-text", pid + "-heading", hx, hy + hsz * 0.95, hl, hsz, weight="bold", color=acc,
                box=(hx, hy - 4, hw, max(2 * br, hsz * 1.22 * len(hl)) + 8), src=p.get("heading_source") or p.get("source"), role="heading")
        cy = hy + max(2 * br, hsz * 1.22 * len(hl)) + 16 * k
        inner_x, inner_w = px + 22 * k, pw - 44 * k
        # bullets (measured first: a text-only panel places them right under its statement)
        bullets = p.get("bullets") or []
        b_lines = []
        for bi, b in enumerate(bullets[:4]):
            bt = b.get("text") if isinstance(b, dict) else str(b)
            bl, bsz, ok = fit_text(bt, F["label"], F["min"], inner_w - 26 * k, 3)
            if not ok:
                issues.append(("text_fit", "fail", "panel %d bullet %d cut with '...' on the figure; %s" % (
                    pi + 1, bi + 1, cap_hint(bt, F["min"], inner_w - 26 * k, 3))))
            b_lines.append((bl, bsz, b.get("source") if isinstance(b, dict) else None))
        b_h = sum(bsz * 1.22 * len(bl) + 8 * k for bl, bsz, _ in b_lines)

        def draw_bullets(by):
            for bi, (bl, bsz, bsrc) in enumerate(b_lines):
                cv.ellipse("layer-text", pid + "-bullet-dot%d" % (bi + 1), inner_x + 7 * k, by + bsz * 0.6, 5 * k, 5 * k, fill=acc)
                cv.text("layer-text", pid + "-bullet%d" % (bi + 1), inner_x + 24 * k, by + bsz * 0.95, bl, bsz, color="#222222",
                        box=(inner_x + 24 * k, by - 4, inner_w - 24 * k, bsz * 1.22 * len(bl) + 8), src=bsrc, role="bullet")
                by += bsz * 1.22 * len(bl) + 8 * k
        # key statement
        text_only = not (p.get("entities") or p.get("chart"))
        hls = [h for h in (p.get("highlights") or []) if isinstance(h, dict) and h.get("value") not in (None, "")][:3]
        if hls and not text_only:
            issues.append(("layout", "warn", "panel %d: highlights are drawn only in panels without entities or a chart; "
                           "%d highlight(s) left off" % (pi + 1, len(hls))))
            hls = []
        if text_only:
            def statement_at(size0):
                if not p.get("text"):
                    return [], F["body"], 0.0, True
                tl_, tsz_, ok_ = fit_text(p["text"], size0, F["min"], inner_w, int(p.get("max_text_lines", 7)))
                return tl_, tsz_, tsz_ * 1.22 * len(tl_), ok_
            tl, tsz2, blk, ok = statement_at(F["head"] * 0.95)
            if not ok:
                issues.append(("text_fit", "fail", "panel %d text cut with '...'; %s (details go in the caption)" % (
                    pi + 1, cap_hint(p["text"], F["min"], inner_w, int(p.get("max_text_lines", 7))))))
            # highlight cards: one key number each (value large, label below), traced like every other number
            vsz = max(F["min"] * 1.6, F["head"] * 1.45)
            cards = []
            for hi, h in enumerate(hls):
                vt = str(h.get("value"))
                vl, vsz_i, ok1 = fit_text(vt, vsz, F["min"] * 1.3, inner_w - 24 * k, 1)
                ll, lsz, ok2 = fit_text(str(h.get("label", "")), F["label"], F["min"], inner_w - 24 * k, 2)
                if not (ok1 and ok2):
                    issues.append(("text_fit", "fail", "panel %d highlight %d cut; value <= ~8 characters, label %s" % (
                        pi + 1, hi + 1, cap_hint(str(h.get("label", "")), F["min"], inner_w - 24 * k, 2))))
                ch_ = vsz_i * 1.15 + lsz * 1.22 * len(ll) + 26 * k
                cards.append((h, vl, vsz_i, ll, lsz, ch_))
            tgap = 26 * k
            total = blk + sum(c_[5] + tgap for c_ in cards) + ((tgap + b_h) if b_lines else 0)
            free = top + ph - 18 * k - cy - total
            if free < 0 and tl and tsz2 > F["body"]:  # make room by setting the statement at body size
                tl2, tsz3, blk2, ok3 = statement_at(F["body"])
                if ok3:
                    free += blk - blk2
                    tl, tsz2, blk = tl2, tsz3, blk2
            if free < 0:
                issues.append(("layout", "fail", "panel %d: statement, highlights and bullets need %.0f px more than the panel "
                               "has; drop a bullet or a highlight" % (pi + 1, -free)))
            cy = cy + max(0.0, free * 0.42)
            if tl:
                cv.text("layer-text", pid + "-statement", inner_x, cy + tsz2 * 0.95, tl, tsz2, color="#1E1E1E", weight="bold",
                        box=(inner_x, cy - 4, inner_w, blk + 8), src=p.get("text_source") or p.get("source"), role="statement")
                cy += blk + tgap
            for hi, (h, vl, vsz_i, ll, lsz, ch_) in enumerate(cards):
                hid = "%s-highlight%d" % (pid, hi + 1)
                src_h = h.get("source") or (("derived: " + str(h["derived_from"])) if h.get("derived_from") else p.get("source"))
                cv.rect("layer-data", hid + "-card", inner_x, cy, inner_w, ch_, fill="#FFFFFF", stroke=acc, sw=2 * k, rx=14 * k, src=src_h)
                cx_ = inner_x + inner_w / 2
                cv.text("layer-text", hid + "-value", cx_, cy + 10 * k + vsz_i * 0.95, vl, vsz_i, color=acc, weight="bold",
                        anchor="middle", src=src_h, role="highlight_value",
                        box=(inner_x + 6 * k, cy + 6 * k, inner_w - 12 * k, vsz_i * 1.2))
                cv.text("layer-text", hid + "-label", cx_, cy + 14 * k + vsz_i * 1.15 + lsz * 0.95, ll, lsz, color="#222222",
                        anchor="middle", src=src_h, role="highlight_label",
                        box=(inner_x + 6 * k, cy + 10 * k + vsz_i * 1.15, inner_w - 12 * k, lsz * 1.22 * len(ll) + 6))
                cy += ch_ + tgap
            if b_lines:
                draw_bullets(cy)
            body_bottom = cy
        else:
            if p.get("text"):
                max_lines = int(p.get("max_text_lines", 5))
                tl, tsz2, ok = fit_text(p["text"], F["body"], F["min"], inner_w, max_lines)
                if not ok:
                    issues.append(("text_fit", "fail", "panel %d text truncated at %d lines; %s (details go in the caption)" % (
                        pi + 1, max_lines, cap_hint(p["text"], F["min"], inner_w, max_lines))))
                cv.text("layer-text", pid + "-statement", inner_x, cy + tsz2 * 0.95, tl, tsz2, color="#1E1E1E",
                        box=(inner_x, cy - 4, inner_w, tsz2 * 1.22 * len(tl) + 8), src=p.get("text_source") or p.get("source"), role="statement")
                cy += tsz2 * 1.22 * len(tl) + 18 * k
            # bullets at the bottom
            body_bottom = top + ph - 18 * k - b_h
            draw_bullets(body_bottom + 6 * k)
        # chart and entities share the body
        ents = p.get("entities") or []
        chart = p.get("chart")
        body_h = body_bottom - cy
        if body_h < 80 * k and (ents or chart):
            issues.append(("layout", "fail", "panel %d has no room for entities/chart (body %.0f px); shorten text or bullets" % (pi + 1, body_h)))
            body_h = max(body_h, 80 * k)
        if chart and ents:
            ent_h = min(body_h * 0.42, len(ents) * 120 * k)
            chart_box = (inner_x, cy + ent_h + 10 * k, inner_w, body_h - ent_h - 10 * k)
        elif chart:
            ent_h = 0
            chart_box = (inner_x, cy, inner_w, body_h)
        else:
            ent_h = body_h
            chart_box = None
        if ents:
            layout_entities(cv, p, pi, pid, ents, (inner_x, cy, inner_w, ent_h), F, k, colour_of, ent_pos, issues)
        for ri, r in enumerate(p.get("relations") or []):
            rel_jobs.append((pi, ri, r))
        if chart_box:
            draw_chart(cv, chart, pid, chart_box, F, k, colour_of, issues)
    # flow arrows between panels
    for pi in range(n - 1):
        x0 = pxs[pi] + pws[pi] + 6 * k
        x1 = x0 + gap - 12 * k
        yc = top + ph * 0.5
        cv.poly("layer-relations", "flow-%d-to-%d" % (pi + 1, pi + 2),
                [(x0, yc - 14 * k), (x1 - 20 * k, yc - 14 * k), (x1 - 20 * k, yc - 30 * k), (x1, yc),
                 (x1 - 20 * k, yc + 30 * k), (x1 - 20 * k, yc + 14 * k), (x0, yc + 14 * k)], fill="#7A7A7A",
                src="reading order: panel %d -> panel %d" % (pi + 1, pi + 2))
    # relations
    gutter_n = {}
    for pi, ri, r in rel_jobs:
        a, b = r.get("from"), r.get("to")
        if a not in ent_pos or b not in ent_pos:
            issues.append(("relations", "fail", "relation %s -> %s refers to an unknown entity id" % (a, b)))
            continue
        rt = str(r.get("type", "activates")).lower()
        if rt not in REL_STYLE:
            issues.append(("relations", "warn", "relation type '%s' not in the legend vocabulary; drawn as arrow" % rt))
        lab = REL_STYLE.get(rt, ("", "arrow", rt))[2]
        if lab not in used_rel:
            used_rel.append(lab)
        if ent_pos[a][3] != ent_pos[b][3]:
            issues.append(("relations", "warn", "relation %s -> %s crosses panels and was not drawn (it would cut through "
                           "labels); put both entities in the same panel, e.g. the drug above its target" % (a, b)))
            continue
        order = [e.get("id") for e in (panels[pi].get("entities") or [])]
        skip = (a in order and b in order and abs(order.index(a) - order.index(b)) > 1)
        if skip:
            gutter_n[pi] = gutter_n.get(pi, 0) + 1
        draw_relation(cv, r, ent_pos[a], ent_pos[b], rt, F, k, issues, gutter=gutter_n.get(pi, 0) if skip else 0)
    # legend
    draw_legend(cv, spec, groups, gcol, used_groups, used_rel, (m, bottom + 12 * k, W - 2 * m, legend_h - 12 * k), F, k, issues)
    if footer:
        fl, fs, ok = fit_text(footer, fsz, F["min"], W - 2 * m, 1)
        if not ok:
            issues.append(("text_fit", "fail", "footer cut with '...'; one short line (sources), details go in the caption"))
        cv.text("layer-footer", "footer-source", m, H - m - fs * 0.25, fl, fs, color="#555555", src="spec.footer",
                box=(m, H - m - fs * 1.3, W - 2 * m, fs * 1.4), role="footer")
    return cv, dict(W=W, H=H, dpi=dpi, F=F, panels=panel_boxes, used_groups=used_groups, used_rel=used_rel, px_canvas=not mm_based)


def _entity_text(e, F, lw, lsz0, nsz0):
    label = e.get("label", e.get("id", "?"))
    ll, lsz, ok = fit_text(label, lsz0, F["min"], lw, 3)
    hard = wrap.hard
    nl, nsz, ok2 = ([], nsz0, True)
    if e.get("note"):
        nl, nsz, ok2 = fit_text(e["note"], nsz0, F["min"], lw, 2)
        hard = hard or wrap.hard
    th = lsz * 1.22 * len(ll) + (nsz * 1.22 * len(nl) if nl else 0)
    _entity_text.hard = hard
    return ll, lsz, nl, nsz, th, ok and ok2


def _place_entity(cv, e, ei, pi, cx, cyy, s, lx, lw, text, F, k, colour_of, ent_pos, right, issues):
    ll, lsz, nl, nsz, th, ok = text
    eid = "ent-%s" % slug(e.get("id", "e%d" % ei), 30)
    if not ok:
        issues.append(("text_fit", "fail", "entity '%s' label/note cut with '...' on the figure; label: 3 lines x ~%d characters, note: 2 lines x ~%d; shorten or move to the caption" % (
            e.get("label"), int(lw / (text_width("abcdefghij klmnopqrstuvwxyz", F["min"]) / 27.0)), int(lw / (text_width("abcdefghij klmnopqrstuvwxyz", F["min"]) / 27.0)))))
    col = colour_of(e.get("group"), "#CFCFCF")
    draw_icon(cv, e.get("kind"), cx, cyy, s, col if e.get("group") else light("#888888", 0.6), eid, e.get("source"))
    ty = cyy - th / 2
    cv.text("layer-text", eid + "-label", lx, ty + lsz * 0.95, ll, lsz, weight="bold", color="#1A1A1A",
            box=(lx, ty - 4, lw, lsz * 1.22 * len(ll) + 8), src=e.get("source"), role="entity")
    if nl:
        cv.text("layer-text", eid + "-note", lx, ty + lsz * 1.22 * len(ll) + nsz * 0.95, nl, nsz, color="#444444",
                box=(lx, ty + lsz * 1.22 * len(ll) - 4, lw, nsz * 1.22 * len(nl) + 8), src=e.get("source"), italic=True, role="entity_note")
    ent_pos[e.get("id")] = (cx, cyy, s, pi, right)


def layout_entities(cv, p, pi, pid, ents, box, F, k, colour_of, ent_pos, issues):
    x, y, w, h = box
    ne = len(ents)
    cols = 1 if ne <= 5 or w < 420 * k else 2
    order_ = [e.get("id") for e in ents]
    skips = [r for r in (p.get("relations") or []) if r.get("from") in order_ and r.get("to") in order_
             and abs(order_.index(r.get("from")) - order_.index(r.get("to"))) > 1]
    if cols == 1 and skips:  # reserve a left gutter for elbow arrows between non-neighbours (arrowhead fits inside it)
        gut = gutter_width(k) + 7 * k * (len(skips) - 1)
        x, w = x + gut, w - gut
    if cols == 1:
        # column flow: block heights from the real text, gaps sized for the relation labels between neighbours
        rels = {}
        for r in p.get("relations") or []:
            rels.setdefault((r.get("from"), r.get("to")), r)
            rels.setdefault((r.get("to"), r.get("from")), r)
        ids = [e.get("id") for e in ents]
        dropped_notes = False
        for attempt in range(6):
            shrink = [1.0, 0.85, 0.72, 0.62, 0.62, 0.5][attempt]
            if attempt >= 4 and any(e.get("note") for e in ents):
                ents = [dict(e, note=None) for e in ents]
                dropped_notes = True
            s = max(36 * k, min((150 if ne <= 2 else 110) * k * shrink, w * 0.3))
            lx_off = s + 20 * k
            lw = w - lx_off - 6 * k
            texts, any_hard = [], False
            for e in ents:
                texts.append(_entity_text(e, F, lw, F["label"] * (1 if attempt < 2 else 0.9), F["small"] * (1 if attempt < 2 else 0.9)))
                any_hard = any_hard or _entity_text.hard
            if any_hard and attempt < 3:  # a word would be split mid-word: try smaller icons (wider text column) first
                continue
            blocks = [max(s, t[4]) for t in texts]
            gaps = []
            for i in range(ne - 1):
                r = rels.get((ids[i], ids[i + 1]))
                if r is None:
                    gaps.append(14 * k)
                    continue
                g = 40 * k
                if r.get("label"):
                    lwr = max(160 * k, w - s / 2 - 18 * k)
                    nl_ = len(wrap(r["label"], F["small"], lwr)[:2])
                    g = max(g, nl_ * F["small"] * 1.22 + 16 * k)
                gaps.append(g)
            total = sum(blocks) + sum(gaps)
            if total > h and attempt >= 4 and gaps and sum(blocks) + 0.6 * sum(gaps) <= h:
                f = (h - sum(blocks)) / sum(gaps)  # tighten gaps (labels stay readable down to 60%)
                gaps = [g * f for g in gaps]
                total = h
            if total <= h:
                break
        if dropped_notes and total <= h:
            issues.append(("layout", "warn", "panel %d: entity notes left off the figure to avoid collisions (they stay in "
                           "content_map; put them in the caption)" % (pi + 1)))
        if total > h:
            issues.append(("layout", "fail", "panel %d: %d entities need %.0f px but only %.0f px are free; drop notes, "
                           "shorten labels or move an entity to another panel" % (pi + 1, ne, total, h)))
        extra = max(0.0, h - total)
        pad = extra / (ne + 1) if ne > 1 else extra / 2
        pad = min(pad, 60 * k) if ne > 1 else pad
        yy = y + (h - min(h, total) - pad * (ne - 1)) / 2 if ne > 1 else y + extra / 2
        cx = x + s / 2 + 6 * k
        for i, e in enumerate(ents):
            cyy = yy + blocks[i] / 2
            _place_entity(cv, e, i, pi, cx, cyy, s, x + lx_off, lw, texts[i], F, k, colour_of, ent_pos, x + w, issues)
            yy += blocks[i] + (gaps[i] + pad if i < ne - 1 else 0)
        return
    rows = int(math.ceil(ne / cols))
    cell_w, cell_h = w / cols, h / rows
    s = max(36 * k, min(110 * k, cell_h * 0.55, cell_w * 0.3))
    if cell_h < 60 * k:
        issues.append(("layout", "warn", "panel %d: %d entities crowded (row height %.0f px)" % (pi + 1, ne, cell_h)))
    for ei, e in enumerate(ents):
        r_, c_ = (ei // cols, ei % cols)
        ex, ey = x + c_ * cell_w, y + r_ * cell_h
        cx = ex + s / 2 + 6 * k
        lx = cx + s / 2 + 14 * k
        lw = ex + cell_w - lx - 6 * k
        _place_entity(cv, e, ei, pi, cx, ey + cell_h / 2, s, lx, lw, _entity_text(e, F, lw, F["label"], F["small"]),
                      F, k, colour_of, ent_pos, x + w, issues)


def gutter_width(k):
    """Room left of an entity column for an elbow arrow: its last horizontal leg must be longer than the arrowhead."""
    return (9 + 3.0 * k * 2.6) * 1.5 + 10 * k


def draw_relation(cv, r, A, B, rt, F, k, issues, gutter=0):
    ax, ay, asz, api, a_right = A
    bx, by, bsz, bpi, _ = B
    eid = "rel-%s-%s-%s" % (slug(r.get("from"), 16), rt, slug(r.get("to"), 16))
    dx, dy = bx - ax, by - ay
    L = math.hypot(dx, dy) or 1
    pad_a, pad_b = asz * 0.55 + 4, bsz * 0.55 + 6
    curve = 0.0
    if gutter and api == bpi and abs(dx) < 1:
        # non-adjacent entities in one column: route an elbow through the left gutter so the line never crosses
        # the icons or labels in between; its label would land on those, so it goes to the caption instead
        gx = min(ax - asz * 0.5, bx - bsz * 0.5) - gutter_width(k) * 0.8 - 7 * k * (gutter - 1)
        a0 = (ax - asz * 0.5 - 2 * k, ay)
        b1 = (bx - bsz * 0.5 - 2 * k, by)
        arrow(cv, eid, a0, b1, rt, color=r.get("color", "#333333"), sw=3.0 * k, src=r.get("source"),
              path=[a0, (gx, ay), (gx, by), b1])
        if r.get("label"):
            issues.append(("relations", "warn", "label '%s' of the non-adjacent relation %s -> %s is not printed (it would "
                           "cover the entity in between); list the chain in causal order or put it in the caption"
                           % (r.get("label"), r.get("from"), r.get("to"))))
        return
    if api == bpi and abs(dx) < 1:
        ax_ = ax
        p0 = (ax_, ay + (pad_a if dy > 0 else -pad_a))
        p1 = (bx, by - (pad_b if dy > 0 else -pad_b))
        if curve:
            p0 = (ax - asz * 0.5, ay)
            p1 = (bx - bsz * 0.5 - 4, by)
    else:
        p0 = (ax + dx / L * pad_a, ay + dy / L * pad_a)
        p1 = (bx - dx / L * pad_b, by - dy / L * pad_b)
    if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 12 * k:
        issues.append(("relations", "warn", "relation %s too short to draw clearly" % eid))
    arrow(cv, eid, p0, p1, rt, color=r.get("color", "#333333"), sw=3.5 * k, src=r.get("source"), curve=curve)
    lab = r.get("label")
    if lab:
        mx, my = (p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2
        lw_max = max(160 * k, a_right - (p0[0] + 12 * k)) if abs(dx) < 1 else 260 * k
        ll, lsz, ok = fit_text(lab, F["small"], F["min"], lw_max, 2)
        if not ok:
            issues.append(("text_fit", "fail", "relation label '%s' cut with '...'; use 1-3 words" % lab))
        if abs(dx) < 1:  # vertical arrow: label to the right of the line
            cv.text("layer-text", eid + "-label", mx + 12 * k, my - (len(ll) - 1) * lsz * 0.6 + lsz * 0.35, ll, lsz,
                    color="#333333", italic=True, src=r.get("source"), role="relation_label")
        else:
            cv.text("layer-text", eid + "-label", mx, my - 10 * k - (len(ll) - 1) * lsz * 1.22, ll, lsz, color="#333333",
                    italic=True, anchor="middle", src=r.get("source"), role="relation_label")


def draw_chart(cv, ch, pid, box, F, k, colour_of, issues):
    x, y, w, h = box
    L = "layer-data"
    cid = pid + "-chart"
    series = ch.get("series") or []
    if series and any(isinstance(s_, dict) and "values" in s_ for s_ in series):
        return draw_multi(cv, ch, pid, box, F, k, colour_of, issues)
    if not series:
        issues.append(("data", "fail", "chart in %s has no series" % pid))
        return
    vals = []
    for s in series:
        try:
            vals.append(float(s.get("value")))
        except Exception:
            issues.append(("data", "fail", "non-numeric value %r for '%s'" % (s.get("value"), s.get("label"))))
            vals.append(float("nan"))
    good = [v for v in vals if v == v]
    if not good:
        return
    errs = []
    for s in series:
        try:
            errs.append(abs(float(s.get("err", 0) or 0)))
        except Exception:
            errs.append(0.0)
    ttl = ch.get("title")
    ty = y
    if ttl:
        tl, tsz, ok = fit_text(ttl, F["label"], F["min"], w, 2)
        if not ok:
            issues.append(("text_fit", "fail", "chart title in %s cut with '...'; shorten it" % pid))
        cv.text("layer-text", cid + "-title", x, y + tsz * 0.95, tl, tsz, weight="bold", color="#1A1A1A",
                box=(x, y - 4, w, tsz * 1.22 * len(tl) + 8), src=ch.get("source"), role="chart_title")
        ty += tsz * 1.22 * len(tl) + 8 * k
    note = ch.get("note")
    nh = 0
    if note:
        nl, nsz, ok = fit_text(note, F["small"], F["min"], w, 3)
        if not ok:
            issues.append(("text_fit", "fail", "chart note in %s cut with '...' on the figure; %s; keep it short (n, error type) and move the rest to the caption" % (pid, cap_hint(note, F["min"], w, 3))))
        nh = nsz * 1.22 * len(nl) + 6 * k
        cv.text("layer-text", cid + "-note", x, y + h - nh + nsz * 0.95, nl, nsz, color="#444444", italic=True,
                box=(x, y + h - nh - 4, w, nh + 6), src=ch.get("source"), role="chart_note")
    ctype = (ch.get("type") or "auto").lower()
    if ctype == "auto":
        ctype = "hbar" if (len(series) > 4 or max(len(str(s.get("label", ""))) for s in series) > 9) else "bar"
    if ctype == "bar":  # vertical bars whose labels cannot fit under them in 2 lines: draw horizontally instead
        slot_est = (w - 110 * k) / max(1, len(series))
        if any(len(wrap(str(s.get("label", "")), F["min"], slot_est - 6 * k)) > 2 or wrap.hard for s in series):
            ctype = "hbar"
            issues.append(("data", "warn", "bar labels in %s too long for vertical bars; drawn as horizontal bars (type hbar)" % pid))
    unit = ch.get("unit", "")
    axis_label = ch.get("axis_label") or ch.get("y_label") or ""
    if unit and unit not in axis_label and "(" not in axis_label:  # a label with its own (unit) is kept
        axis_label = (axis_label + " (%s)" % unit).strip()
    if not unit:
        issues.append(("data", "warn", "chart in %s has no unit; set chart.unit (use \"\" only for unitless ratios and say so in note)" % pid))
    lo = min(0.0, min(v - e for v, e in zip(vals, errs) if v == v)) if not ch.get("log") else None
    hi = max(v + e for v, e in zip(vals, errs) if v == v)
    if ch.get("axis_min") is not None:
        lo = float(ch["axis_min"])
    if ch.get("axis_max") is not None:
        hi = float(ch["axis_max"])
    if lo is None:
        lo = 0.0
    if lo > 0 and ch.get("axis_min") is not None and ctype in ("bar", "hbar"):
        issues.append(("data", "warn", "bar axis does not start at 0 (axis_min=%s): bar length no longer proportional" % lo))
    lo0, hi0 = lo, hi
    ticks, step = nice_ticks(lo, hi, 4)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    gy0, gy1 = ty, y + h - nh
    fmt = ch.get("value_format")
    val_sz = F["small"]
    if ctype == "hbar":
        need = max(text_width(str(s_.get("label", "")), F["small"]) for s_ in series) + 10 * k
        lab_w = min(w * 0.55, max(w * 0.28, need))
        ax0 = x + lab_w + 8 * k
        ax1 = x + w - 70 * k  # room for value labels
        top_ = gy0 + 4 * k
        asz0 = max(F["min"], F["small"] * 0.95)
        al, asz, al_ok = fit_text(axis_label, asz0, F["min"], w, 2) if axis_label else ([], asz0, True)
        bot = gy1 - F["small"] * 2.6 - (F["small"] * 1.3 if axis_label else 0) - asz * 1.22 * max(0, len(al) - 1)
        rowh = (bot - top_) / len(series)
        bh = min(rowh * 0.66, 60 * k)

        for nt in (4, 3, 2):  # fewer ticks when their labels would collide
            tk, _ = nice_ticks(lo0, hi0, nt)
            lo, hi = min(lo0, tk[0]), max(hi0, tk[-1])
            sp = (ax1 - ax0) / max(1, len(tk) - 1)
            if sp > 1.2 * max(text_width(fmt_num(t), F["small"] * 0.9) for t in tk):
                break
        ticks = tk

        def X(v):
            return ax0 + (v - lo) / (hi - lo) * (ax1 - ax0)
        for t in ticks:
            cv.poly(L, cid + "-grid-%s" % fmt_num(t), [(X(t), top_), (X(t), bot)], stroke="#D0D0D0", sw=1.2 * k, closed=False)
            cv.text("layer-text", cid + "-tick-%s" % fmt_num(t), X(t), bot + F["small"] * 1.1, [fmt_num(t)], max(F["min"], F["small"] * 0.9),
                    color="#444444", anchor="middle", role="tick")
        cv.poly(L, cid + "-axis-x", [(ax0, bot), (ax1, bot)], stroke="#333333", sw=2 * k, closed=False)
        cv.poly(L, cid + "-axis-zero", [(X(0) if lo <= 0 <= hi else ax0, top_), (X(0) if lo <= 0 <= hi else ax0, bot)],
                stroke="#333333", sw=2 * k, closed=False)
        if axis_label:  # kept inside the chart box: centred under the axis when it fits, else shifted / wrapped
            if not al_ok:
                issues.append(("text_fit", "fail", "axis label '%s' in %s does not fit the chart width; put the unit only "
                               "(e.g. 'mg/L') and the quantity in the chart title" % (axis_label, pid)))
            tw = max(text_width(a_, asz) for a_ in al) if al else 0
            acx = max(x + tw / 2, min((ax0 + ax1) / 2, x + w - tw / 2))
            cv.text("layer-text", cid + "-axis-label", acx, bot + F["small"] * 2.4, al, asz, color="#222222", anchor="middle",
                    role="axis_label", src=ch.get("source"), box=(acx - tw / 2 - 2, bot + F["small"] * 1.4, tw + 4, asz * 1.22 * len(al) + asz * 0.3))
        for i, (s, v, e) in enumerate(zip(series, vals, errs)):
            if v != v:
                continue
            cy0 = top_ + i * rowh + (rowh - bh) / 2
            sid = cid + "-bar-%s" % slug(s.get("label", i), 24)
            col = colour_of(s.get("group"), "#888888")
            x_a, x_b = sorted([X(max(lo, 0) if lo <= 0 else lo), X(v)])
            cv.rect(L, sid, x_a, cy0, max(1.0, x_b - x_a), bh, fill=col, stroke="#333333", sw=1.2 * k, src=s.get("source"))
            if e:
                cv.poly(L, sid + "-err", [(X(v - e), cy0 + bh / 2), (X(v + e), cy0 + bh / 2)], stroke="#111111", sw=2 * k, closed=False, src=s.get("source"))
                for xe in (X(v - e), X(v + e)):
                    cv.poly(L, sid + "-errcap", [(xe, cy0 + bh * 0.25), (xe, cy0 + bh * 0.75)], stroke="#111111", sw=2 * k, closed=False)
            vt = s.get("value_text") or fmt_num(v, fmt)
            cv.text("layer-text", sid + "-value", X(v + e) + 8 * k, cy0 + bh / 2 + val_sz * 0.35, [vt], val_sz, color="#111111",
                    weight="bold", src=s.get("source"), role="value")
            ml = max(1, min(3, int(rowh * 1.15 / (F["min"] * 1.22))))  # the label may use the gap between bars
            ll, lsz, ok = fit_text(s.get("label", ""), F["small"], F["min"], lab_w - 6 * k, ml)
            if not ok:
                issues.append(("text_fit", "fail", "chart category '%s' cut with '...'; %s; use a shorter label and explain in the legend/caption" % (s.get("label"), cap_hint(s.get("label", ""), F["min"], lab_w - 6 * k, ml))))
            cv.text("layer-text", sid + "-label", x + lab_w, cy0 + bh / 2 - (len(ll) - 1) * lsz * 0.61 + lsz * 0.35, ll, lsz,
                    color="#1A1A1A", anchor="end", src=s.get("source"), role="category",
                    box=(x, cy0 + bh / 2 - len(ll) * lsz * 0.61 - 6, lab_w + 2, len(ll) * lsz * 1.22 + 12))
    else:  # vertical bars
        lab_h = F["small"] * 2.6
        ax0 = x + 70 * k + (F["small"] * 1.4 if axis_label else 0)
        ax1 = x + w - 6 * k
        top_ = gy0 + val_sz * 1.4
        bot = gy1 - lab_h

        def Y(v):
            return bot - (v - lo) / (hi - lo) * (bot - top_)
        for t in ticks:
            cv.poly(L, cid + "-grid-%s" % fmt_num(t), [(ax0, Y(t)), (ax1, Y(t))], stroke="#D0D0D0", sw=1.2 * k, closed=False)
            cv.text("layer-text", cid + "-tick-%s" % fmt_num(t), ax0 - 8 * k, Y(t) + F["small"] * 0.32, [fmt_num(t)], max(F["min"], F["small"] * 0.9),
                    color="#444444", anchor="end", role="tick")
        cv.poly(L, cid + "-axis-y", [(ax0, top_), (ax0, bot)], stroke="#333333", sw=2 * k, closed=False)
        y0v = Y(0) if lo <= 0 <= hi else bot
        cv.poly(L, cid + "-axis-zero", [(ax0, y0v), (ax1, y0v)], stroke="#333333", sw=2 * k, closed=False)
        if axis_label:
            cv.text("layer-text", cid + "-axis-label", x + F["small"] * 0.9, (top_ + bot) / 2, [axis_label], max(F["min"], F["small"] * 0.95),
                    color="#222222", anchor="middle", rotate=-90, role="axis_label", src=ch.get("source"))
        nb = len(series)
        slot = (ax1 - ax0) / nb
        bw = min(slot * 0.62, 120 * k)
        for i, (s, v, e) in enumerate(zip(series, vals, errs)):
            if v != v:
                continue
            cx = ax0 + slot * (i + 0.5)
            sid = cid + "-bar-%s" % slug(s.get("label", i), 24)
            col = colour_of(s.get("group"), "#888888")
            y_a, y_b = sorted([y0v, Y(v)])
            cv.rect(L, sid, cx - bw / 2, y_a, bw, max(1.0, y_b - y_a), fill=col, stroke="#333333", sw=1.2 * k, src=s.get("source"))
            if e:
                cv.poly(L, sid + "-err", [(cx, Y(v - e)), (cx, Y(v + e))], stroke="#111111", sw=2 * k, closed=False, src=s.get("source"))
                for ye in (Y(v - e), Y(v + e)):
                    cv.poly(L, sid + "-errcap", [(cx - bw * 0.2, ye), (cx + bw * 0.2, ye)], stroke="#111111", sw=2 * k, closed=False)
            vt = s.get("value_text") or fmt_num(v, fmt)
            cv.text("layer-text", sid + "-value", cx, Y(v + e if v >= 0 else v - e) - 8 * k if v >= 0 else Y(v - e) + val_sz * 1.1,
                    [vt], val_sz, color="#111111", weight="bold", anchor="middle", src=s.get("source"), role="value")
            ll, lsz, ok = fit_text(s.get("label", ""), F["small"], F["min"], slot - 6 * k, 2)
            if not ok:
                issues.append(("text_fit", "fail", "bar label '%s' cut with '...'; shorten it or use type hbar" % s.get("label")))
            cv.text("layer-text", sid + "-label", cx, bot + lsz * 1.05, ll, lsz, color="#1A1A1A", anchor="middle",
                    src=s.get("source"), role="category", box=(cx - slot / 2, bot, slot, lab_h + 4))


MARKERS = ["circle", "square", "triangle", "diamond", "circle", "square"]
LINE_DASH = ["", "12,7", "4,6", "16,6,4,6", "", "12,7"]


def _marker(cv, eid, shape, cx, cy, r, col, src):
    L = "layer-data"
    if shape == "circle":
        cv.ellipse(L, eid, cx, cy, r, r, fill=col, stroke="#222222", sw=1.5, src=src)
    elif shape == "square":
        cv.rect(L, eid, cx - r * 0.9, cy - r * 0.9, r * 1.8, r * 1.8, fill=col, stroke="#222222", sw=1.5, src=src)
    elif shape == "triangle":
        cv.poly(L, eid, [(cx, cy - r * 1.1), (cx + r, cy + r * 0.8), (cx - r, cy + r * 0.8)], fill=col, stroke="#222222", sw=1.5, src=src)
    else:
        cv.poly(L, eid, [(cx, cy - r * 1.15), (cx + r, cy), (cx, cy + r * 1.15), (cx - r, cy)], fill=col, stroke="#222222", sw=1.5, src=src)


def draw_multi(cv, ch, pid, box, F, k, colour_of, issues):
    """Grouped bars or lines: chart.categories + series[{label, group, values[], errs[]?, sources[]?|source}]."""
    x, y, w, h = box
    L = "layer-data"
    cid = pid + "-chart"
    cats = [str(c) for c in (ch.get("categories") or [])]
    series = ch.get("series") or []
    n = max(len(s_.get("values") or []) for s_ in series)
    if not cats:
        cats = [str(i + 1) for i in range(n)]
        issues.append(("data", "warn", "multi-series chart in %s has no categories; numbered 1..%d" % (pid, n)))
    vals, errs = [], []
    for s_ in series:
        vs = list(s_.get("values") or [])
        if len(vs) != len(cats):
            issues.append(("data", "fail", "series '%s' has %d values for %d categories" % (s_.get("label"), len(vs), len(cats))))
        row, erow = [], []
        for i in range(len(cats)):
            v = vs[i] if i < len(vs) else None
            try:
                row.append(float(v))
            except Exception:
                row.append(float("nan"))
                if v not in (None, "", "NA", "na", "n/a"):
                    issues.append(("data", "fail", "non-numeric value %r in series '%s'" % (v, s_.get("label"))))
            ee = (s_.get("errs") or s_.get("err") or [])
            try:
                erow.append(abs(float(ee[i])) if isinstance(ee, list) and i < len(ee) and ee[i] not in (None, "", "NA") else 0.0)
            except Exception:
                erow.append(0.0)
        vals.append(row)
        errs.append(erow)
    allv = [v - e for r, er in zip(vals, errs) for v, e in zip(r, er) if v == v] + [v + e for r, er in zip(vals, errs) for v, e in zip(r, er) if v == v]
    if not allv:
        issues.append(("data", "fail", "multi-series chart in %s has no numeric values" % pid))
        return
    ctype = (ch.get("type") or "grouped_bar").lower()
    is_line = ctype in ("line", "lines", "time_course")
    ty = y
    if ch.get("title"):
        tl, tsz, ok = fit_text(ch["title"], F["label"], F["min"], w, 2)
        if not ok:
            issues.append(("text_fit", "fail", "chart title in %s cut with '...'; shorten it" % pid))
        cv.text("layer-text", cid + "-title", x, y + tsz * 0.95, tl, tsz, weight="bold", color="#1A1A1A",
                box=(x, y - 4, w, tsz * 1.22 * len(tl) + 8), src=ch.get("source"), role="chart_title")
        ty += tsz * 1.22 * len(tl) + 8 * k
    nh = 0
    if ch.get("note"):
        nl, nsz, ok = fit_text(ch["note"], F["small"], F["min"], w, 3)
        if not ok:
            issues.append(("text_fit", "fail", "chart note in %s cut with '...' on the figure; %s; keep it short (n, error type) and move the rest to the caption" % (pid, cap_hint(ch["note"], F["min"], w, 3))))
        nh = nsz * 1.22 * len(nl) + 6 * k
        cv.text("layer-text", cid + "-note", x, y + h - nh + nsz * 0.95, nl, nsz, color="#444444", italic=True,
                box=(x, y + h - nh - 4, w, nh + 6), src=ch.get("source"), role="chart_note")
    unit = ch.get("unit", "")
    axis_label = ch.get("axis_label") or ch.get("y_label") or ""
    if unit and unit not in axis_label and "(" not in axis_label:  # a label with its own (unit) is kept
        axis_label = (axis_label + " (%s)" % unit).strip()
    if not unit:
        issues.append(("data", "warn", "chart in %s has no unit" % pid))
    lo = min(0.0, min(allv)) if not is_line else min(allv)
    hi = max(allv)
    if ch.get("axis_min") is not None:
        lo = float(ch["axis_min"])
    if ch.get("axis_max") is not None:
        hi = float(ch["axis_max"])
    if is_line and ch.get("axis_min") is None:
        lo = min(0.0, lo) if lo >= 0 and lo < 0.35 * hi else lo - (hi - lo) * 0.08
    ticks, _ = nice_ticks(lo, hi, 4)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])
    ticks = [t for t in ticks if lo - 1e-9 <= t <= hi + 1e-9]
    val_sz = max(F["min"], F["small"] * 0.85)
    lab_h = F["small"] * 2.7
    ax0 = x + 70 * k + (F["small"] * 1.4 if axis_label else 0)
    ax1 = x + w - 8 * k
    if is_line:  # direct labels at the line ends
        endw = max(text_width("%s %s" % (s_.get("label", ""), fmt_num(max([v for v in r if v == v] or [0]), ch.get("value_format"))), val_sz)
                   for s_, r in zip(series, vals))
        end_full = endw + 18 * k <= 0.28 * w
        if not end_full:
            endw = max(text_width(fmt_num(max([v for v in r if v == v] or [0]), ch.get("value_format")), val_sz) for r in vals)
        ax1 = x + w - min(0.28 * w, endw + 18 * k)
    top_ = ty + val_sz * 1.5
    bot = y + h - nh - lab_h - (F["small"] * 1.3 if ch.get("x_label") else 0)

    def Y(v):
        return bot - (v - lo) / (hi - lo) * (bot - top_)
    for t in ticks:
        cv.poly(L, cid + "-grid-%s" % fmt_num(t), [(ax0, Y(t)), (ax1, Y(t))], stroke="#D0D0D0", sw=1.2 * k, closed=False)
        cv.text("layer-text", cid + "-tick-%s" % fmt_num(t), ax0 - 8 * k, Y(t) + F["small"] * 0.32, [fmt_num(t)], max(F["min"], F["small"] * 0.9),
                color="#444444", anchor="end", role="tick")
    cv.poly(L, cid + "-axis-y", [(ax0, top_), (ax0, bot)], stroke="#333333", sw=2 * k, closed=False)
    y0v = Y(0) if lo <= 0 <= hi else bot
    cv.poly(L, cid + "-axis-x", [(ax0, y0v if not is_line else bot), (ax1, y0v if not is_line else bot)], stroke="#333333", sw=2 * k, closed=False)
    if axis_label:
        cv.text("layer-text", cid + "-axis-label", x + F["small"] * 0.9, (top_ + bot) / 2, [axis_label], max(F["min"], F["small"] * 0.95),
                color="#222222", anchor="middle", rotate=-90, role="axis_label", src=ch.get("source"))
    if ch.get("x_label"):
        cv.text("layer-text", cid + "-x-label", (ax0 + ax1) / 2, y + h - nh - F["small"] * 0.3, [ch["x_label"]], max(F["min"], F["small"] * 0.95),
                color="#222222", anchor="middle", role="axis_label", src=ch.get("source"))
    nc, ns = len(cats), len(series)
    slot = (ax1 - ax0) / nc
    fmt = ch.get("value_format")
    omitted = False
    # a line chart over numeric x is drawn on a true numeric scale, so uneven
    # sampling such as 1, 3, 10 is not shown as evenly spaced; "x_scale": "category" in the chart keeps even spacing
    xnum = None
    if is_line and nc >= 2 and str(ch.get("x_scale", "auto")).lower() != "category":
        try:
            xnum = [float(re.sub(r"^[^0-9+\-.]*|[^0-9.]*$", "", c)) for c in cats]
        except Exception:
            xnum = None
        if xnum and (len(set(xnum)) != nc or any(b <= a for a, b in zip(xnum[:-1], xnum[1:]))):
            xnum = None
    xpos = [ax0 + slot * (ci + 0.5) for ci in range(nc)]
    cat_w = [slot - 4 * k] * nc
    if xnum:
        pad = min(slot * 0.5, 0.1 * (ax1 - ax0))
        span = xnum[-1] - xnum[0]
        xpos = [ax0 + pad + (v - xnum[0]) / span * (ax1 - ax0 - 2 * pad) for v in xnum]
        for ci in range(nc):
            nb = [abs(xpos[ci] - xpos[j]) for j in (ci - 1, ci + 1) if 0 <= j < nc]
            cat_w[ci] = max(min(nb) - 4 * k, text_width("0000", F["small"]))
    for ci, c in enumerate(cats):
        cx = xpos[ci]
        ll, lsz, ok = fit_text(c, F["small"], F["min"], cat_w[ci], 2)
        if not ok:
            issues.append(("text_fit", "fail", "category '%s' cut with '...'; %s; shorten it and explain in the legend/caption" % (c, cap_hint(c, F["min"], cat_w[ci], 2))))
        cv.text("layer-text", cid + "-cat-%s" % slug(c, 20), cx, bot + lsz * 1.05, ll, lsz, color="#1A1A1A", anchor="middle",
                role="category", box=(cx - cat_w[ci] / 2 - 2 * k, bot, cat_w[ci] + 4 * k, lab_h + 4), src=ch.get("source"))
    end_labels = []
    for si, s_ in enumerate(series):
        col = colour_of(s_.get("group"), PALETTE[si % len(PALETTE)])
        srcs = s_.get("sources") if isinstance(s_.get("sources"), list) else [s_.get("source")] * nc
        sid = cid + "-%s" % slug(s_.get("label", "s%d" % si), 20)
        pts = []
        for ci in range(nc):
            v, e = vals[si][ci], errs[si][ci]
            if v != v:
                continue
            src = srcs[ci] if ci < len(srcs) else s_.get("source")
            vt = fmt_num(v, fmt)
            if is_line:
                px_ = xpos[ci]
                pts.append((px_, Y(v), v, e, src, ci))
            else:
                inner = slot * 0.8
                bw = inner / ns
                bx = ax0 + slot * ci + slot * 0.1 + bw * si
                y_a, y_b = sorted([y0v, Y(v)])
                cv.rect(L, sid + "-bar-%s" % slug(cats[ci], 16), bx, y_a, bw * 0.92, max(1.0, y_b - y_a), fill=col,
                        stroke="#333333", sw=1.2 * k, src=src)
                mx = bx + bw * 0.46
                if e:
                    cv.poly(L, sid + "-err-%s" % slug(cats[ci], 16), [(mx, Y(v - e)), (mx, Y(v + e))], stroke="#111111", sw=2 * k, closed=False, src=src)
                    for ye in (Y(v - e), Y(v + e)):
                        cv.poly(L, sid + "-cap-%s" % slug(cats[ci], 16), [(mx - bw * 0.2, ye), (mx + bw * 0.2, ye)], stroke="#111111", sw=2 * k, closed=False)
                if text_width(vt, val_sz) <= bw * 1.05:
                    cv.text("layer-text", sid + "-value-%s" % slug(cats[ci], 16), mx, (Y(v + e) - 6 * k) if v >= 0 else (Y(v - e) + val_sz),
                            [vt], val_sz, color="#111111", weight="bold", anchor="middle", src=src, role="value")
                else:
                    omitted = True
        if is_line and pts:
            dash = LINE_DASH[si % len(LINE_DASH)]
            # draw the polyline (dashed per series for grey-scale print)
            if dash:
                _dashed(cv, sid + "-line", [(p_[0], p_[1]) for p_ in pts], dash, col, 3.5 * k, s_.get("source"))
            else:
                cv.poly(L, sid + "-line", [(p_[0], p_[1]) for p_ in pts], stroke=col, sw=3.5 * k, closed=False, src=s_.get("source"))
            for (px_, py_, v, e, src, ci) in pts:
                if e:
                    cv.poly(L, sid + "-err-%d" % ci, [(px_, Y(v - e)), (px_, Y(v + e))], stroke=col, sw=2 * k, closed=False, src=src)
                _marker(cv, sid + "-pt-%d" % ci, MARKERS[si % len(MARKERS)], px_, py_, 9 * k, col, src)
            lp = pts[-1]
            vt = fmt_num(lp[2], fmt)
            end_labels.append([lp[1] + val_sz * 0.35, lp[0] + 14 * k, sid, "%s %s" % (s_.get("label", ""), vt) if end_full else vt,
                               col if lum(col) < 0.6 else "#111111", lp[4]])
            omitted = omitted or len(pts) > 1
    if end_labels:  # direct end labels: push apart vertically so close final values do not overprint
        end_labels.sort(key=lambda t: t[0])
        for i in range(1, len(end_labels)):
            if end_labels[i][0] - end_labels[i - 1][0] < val_sz * 1.15:
                end_labels[i][0] = end_labels[i - 1][0] + val_sz * 1.15
        over = end_labels[-1][0] - (bot + val_sz * 0.35)
        if over > 0:
            for t in end_labels:
                t[0] -= over
        for yv, xv, sid_, txt, colr, src_ in end_labels:
            cv.text("layer-text", sid_ + "-value-last", xv, yv, [txt], val_sz, color=colr, weight="bold", src=src_, role="value")
    if omitted:
        issues.append(("data", "warn", "not every value is printed in %s (bars too narrow / line interior points); all values are in "
                       "content_map, add key ones to the caption" % pid))


def _dashed(cv, eid, pts, dash, col, sw, src):
    on, off = [float(v) * max(1.0, sw / 3.5) for v in dash.split(",")[:2]]
    dense = []
    for (xa, ya), (xb, yb) in zip(pts[:-1], pts[1:]):
        m = max(1, int(math.hypot(xb - xa, yb - ya) / 2))
        dense += [(xa + (xb - xa) * i / m, ya + (yb - ya) * i / m) for i in range(m)]
    dense.append(pts[-1])
    seg, acc, si, drawing = [dense[0]], 0.0, 0, True
    for q0, q1 in zip(dense[:-1], dense[1:]):
        acc += math.hypot(q1[0] - q0[0], q1[1] - q0[1])
        if drawing:
            seg.append(q1)
        if acc >= (on if drawing else off):
            if drawing and len(seg) > 1:
                cv.poly("layer-data", eid + "-d%d" % si, seg, stroke=col, sw=sw, closed=False, src=src)
                si += 1
            drawing, acc, seg = not drawing, 0.0, [q1]
    if drawing and len(seg) > 1:
        cv.poly("layer-data", eid + "-d%d" % si, seg, stroke=col, sw=sw, closed=False, src=src)


def draw_legend(cv, spec, groups, gcol, used_groups, used_rel, box, F, k, issues):
    x, y, w, h = box
    L = "layer-legend"
    items = []
    for gid in [g for g in groups if g in used_groups]:
        g = groups.get(gid)
        g = g if isinstance(g, dict) else {"label": str(g or gid)}
        items.append(("swatch", gid, g.get("label", gid), gcol[gid]))
    for lab in used_rel:
        rt = next(t for t, v in REL_STYLE.items() if v[2] == lab) if any(v[2] == lab for v in REL_STYLE.values()) else lab
        items.append(("rel", rt, lab, None))
    for ex in spec.get("legend_notes") or []:
        items.append(("note", "", ex if isinstance(ex, str) else ex.get("text", ""), None))
    unused = [g for g in groups if g not in used_groups]
    if unused:
        issues.append(("legend", "warn", "declared groups never used (left out of legend): %s" % ", ".join(unused)))
    cv.text("layer-legend", "legend-title", x, y + F["small"] * 1.0, ["Legend:"], F["small"], weight="bold", color="#222222", role="legend")
    cx, cy = x + text_width("Legend:", F["small"]) * 1.15 + 24 * k, y
    rowh = F["small"] * 1.55
    sz = F["small"]
    for i, (kind, key, lab, col) in enumerate(items):
        lw = text_width(lab, sz)
        need = (46 * k if kind != "note" else 0) + lw + 34 * k
        if cx + need > x + w:
            cx, cy = x + text_width("Legend:", F["small"]) * 1.15 + 24 * k, cy + rowh
            if cy + rowh > y + h + 2:
                issues.append(("legend", "fail", "legend overflows its band; %d item(s) dropped" % (len(items) - i)))
                break
        lid = "legend-%s-%s" % (kind, slug(key or lab, 24))
        if kind == "swatch":
            cv.rect(L, lid + "-swatch", cx, cy + sz * 0.2, 36 * k, sz * 0.85, fill=col, stroke="#333333", sw=1.2 * k)
            tx = cx + 46 * k
        elif kind == "rel":
            arrow(cv, lid + "-sample", (cx, cy + sz * 0.62), (cx + 38 * k, cy + sz * 0.62), key, sw=3 * k, layer=L)
            tx = cx + 50 * k
        else:
            tx = cx
        cv.text("layer-legend", lid + "-text", tx, cy + sz * 0.95, [lab], sz, color="#222222", role="legend")
        cx = tx + lw + 34 * k


# ----------------------------------------------------------------------------------------------- SVG
LAYERS = ["layer-background", "layer-panels", "layer-relations", "layer-entities", "layer-data", "layer-text",
          "layer-legend", "layer-footer"]


def to_svg(cv, meta, spec):
    W, H = cv.W, cv.H
    dpi = meta["dpi"]
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
           'width="%.2fmm" height="%.2fmm" viewBox="0 0 %d %d" font-family="%s">' % (W / dpi * 25.4, H / dpi * 25.4, W, H, FONT_FAMILY),
           '<title>%s</title>' % esc(spec.get("title", "Graphical abstract")),
           '<desc>Generated by %s from ga_spec.json. Every element id is stable; data-source holds its source locator. '
           'Edit text directly or edit the spec and rebuild.</desc>' % VERSION]
    for layer in LAYERS:
        out.append('<g id="%s" inkscape:groupmode="layer" inkscape:label="%s">' % (layer, layer.replace("layer-", "")))
        for it in cv.items:
            if it["layer"] != layer:
                continue
            ds = ' data-source="%s"' % esc(it["src"]) if it.get("src") else ""
            k = it["kind"]
            if k == "rect":
                out.append('<rect id="%s" x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" fill="%s" stroke="%s" stroke-width="%.1f"%s%s/>' % (
                    it["id"], it["x"], it["y"], it["w"], it["h"], it["rx"], it["fill"], it["stroke"], it["sw"],
                    ' stroke-dasharray="%s"' % it["dash"] if it.get("dash") else "", ds))
            elif k == "ellipse":
                out.append('<ellipse id="%s" cx="%.1f" cy="%.1f" rx="%.1f" ry="%.1f" fill="%s" stroke="%s" stroke-width="%.1f"%s/>' % (
                    it["id"], it["cx"], it["cy"], it["rx"], it["ry"], it["fill"], it["stroke"], it["sw"], ds))
            elif k == "poly":
                tag = "polygon" if it["closed"] else "polyline"
                pts = " ".join("%.1f,%.1f" % p for p in it["pts"])
                out.append('<%s id="%s" points="%s" fill="%s" stroke="%s" stroke-width="%.1f" stroke-linecap="round" stroke-linejoin="round"%s%s/>' % (
                    tag, it["id"], pts, it["fill"] if it["closed"] else "none", it["stroke"], it["sw"],
                    ' stroke-dasharray="%s"' % it["dash"] if it.get("dash") else "", ds))
            elif k == "text":
                anchor = {"start": "start", "middle": "middle", "end": "end"}[it["anchor"]]
                tr = ' transform="rotate(%d %.1f %.1f)"' % (it["rotate"], it["x"], it["y"]) if it.get("rotate") else ""
                st = ' font-style="italic"' if it.get("italic") else ""
                out.append('<text id="%s" x="%.1f" y="%.1f" font-family="%s" font-size="%.1f" font-weight="%s" fill="%s" text-anchor="%s"%s%s%s>' % (
                    it["id"], it["x"], it["y"], FONT_FAMILY, it["size"], it["weight"], it["color"], anchor, st, tr, ds))
                for li, ln in enumerate(it["lines"]):
                    if li == 0:
                        out.append('<tspan x="%.1f">%s</tspan>' % (it["x"], esc(ln)))
                    else:
                        out.append('<tspan x="%.1f" dy="%.1f">%s</tspan>' % (it["x"], it["size"] * it["lh"], esc(ln)))
                out.append('</text>')
        out.append('</g>')
    out.append('</svg>')
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------------------------- exports
def mpl_render(cv, meta, png_path, pdf_path, issues):
    """Render the same primitives with matplotlib; measure every text box (real overflow check)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import patches
        from matplotlib import font_manager
    except Exception as e:  # noqa
        return None, "matplotlib unavailable: %s" % e
    W, H, dpi = cv.W, cv.H, meta["dpi"]
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["svg.fonttype"] = "none"
    family = ["DejaVu Sans"]
    has_cjk = any(CJK_RE.search(" ".join(it.get("lines", []))) for it in cv.items if it["kind"] == "text")
    font_note = "DejaVu Sans (embedded TrueType)"
    if has_cjk:
        names = {f.name for f in font_manager.fontManager.ttflist}
        cjk = next((n for n in ("Noto Sans CJK SC", "Noto Sans CJK JP", "Source Han Sans SC", "WenQuanYi Zen Hei",
                                "SimHei", "Microsoft YaHei", "PingFang SC", "Arial Unicode MS") if n in names), None)
        if cjk:
            family = [cjk, "DejaVu Sans"]
            font_note = "%s for CJK + DejaVu Sans (embedded)" % cjk
        else:
            issues.append(("fonts", "fail", "CJK text present but no CJK font found; glyphs may render as boxes"))
    matplotlib.rcParams["font.family"] = family
    fig = plt.figure(figsize=(W / dpi, H / dpi), dpi=dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    pt = 72.0 / dpi  # 1 canvas px in points
    z = {l: i for i, l in enumerate(LAYERS)}
    texts = []

    def ls(d):
        if not d:
            return "solid"
        nums = [float(v) for v in d.split(",")]
        return (0, [v * pt / max(pt, 1e-9) / 3 for v in nums])
    for it in cv.items:
        zo = z[it["layer"]]
        k = it["kind"]
        if k == "rect":
            fc = None if it["fill"] == "none" else it["fill"]
            ec = None if it["stroke"] == "none" else it["stroke"]
            if it["rx"]:
                pp = patches.FancyBboxPatch((it["x"] + it["rx"], it["y"] + it["rx"]), max(0.1, it["w"] - 2 * it["rx"]),
                                            max(0.1, it["h"] - 2 * it["rx"]), boxstyle="round,pad=%.2f" % it["rx"],
                                            fc=fc or "none", ec=ec or "none", lw=it["sw"] * pt, zorder=zo)
            else:
                pp = patches.Rectangle((it["x"], it["y"]), it["w"], it["h"], fc=fc or "none", ec=ec or "none", lw=it["sw"] * pt, zorder=zo)
            ax.add_patch(pp)
        elif k == "ellipse":
            ax.add_patch(patches.Ellipse((it["cx"], it["cy"]), 2 * it["rx"], 2 * it["ry"],
                                         fc="none" if it["fill"] == "none" else it["fill"],
                                         ec="none" if it["stroke"] == "none" else it["stroke"], lw=it["sw"] * pt, zorder=zo))
        elif k == "poly":
            xs = [p[0] for p in it["pts"]]
            ys = [p[1] for p in it["pts"]]
            if it["closed"]:
                ax.add_patch(patches.Polygon(list(zip(xs, ys)), closed=True, fc="none" if it["fill"] == "none" else it["fill"],
                                             ec="none" if it["stroke"] == "none" else it["stroke"], lw=it["sw"] * pt, zorder=zo))
            else:
                ax.plot(xs, ys, color=it["stroke"], lw=it["sw"] * pt, zorder=zo, solid_capstyle="round",
                        linestyle="--" if it.get("dash") else "-")
        elif k == "text":
            ha = {"start": "left", "middle": "center", "end": "right"}[it["anchor"]]
            for li, ln in enumerate(it["lines"]):
                yy = it["y"] + li * it["size"] * it["lh"]
                xx = it["x"]
                if it.get("rotate"):
                    t = ax.text(xx, yy, ln, fontsize=it["size"] * pt, color=it["color"], fontweight=it["weight"],
                                ha="center", va="center", rotation=-it["rotate"], zorder=zo + 10)
                else:
                    t = ax.text(xx, yy, ln, fontsize=it["size"] * pt, color=it["color"], fontweight=it["weight"],
                                ha=ha, va="baseline", style="italic" if it.get("italic") else "normal", zorder=zo + 10)
                texts.append((it, t))
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    overflow, outside = [], []
    bboxes = []
    for it, t in texts:
        bb = t.get_window_extent(renderer=rend)
        x0, x1 = bb.x0, bb.x1
        y0, y1 = H - bb.y1, H - bb.y0  # display -> canvas (dpi matches 1 px per unit)
        bboxes.append((it, (x0, y0, x1, y1)))
        if x0 < -1 or y0 < -1 or x1 > W + 1 or y1 > H + 1:
            outside.append(it["id"])
        if it.get("box"):
            bx, by, bw, bh = it["box"]
            if x0 < bx - 3 or x1 > bx + bw + 3:
                overflow.append((it["id"], round(max(bx - x0, x1 - bx - bw), 1)))
    # pairwise overlap of text boxes (different elements)
    overlaps = []
    for i in range(len(bboxes)):
        a_it, a = bboxes[i]
        for j in range(i + 1, len(bboxes)):
            b_it, b = bboxes[j]
            if a_it is b_it:
                continue
            ix = min(a[2], b[2]) - max(a[0], b[0])
            iy = min(a[3], b[3]) - max(a[1], b[1])
            if ix > 2 and iy > 2:
                overlaps.append((a_it["id"], b_it["id"]))
    out = {"renderer": "matplotlib %s" % matplotlib.__version__, "fonts": font_note,
           "text_overflow": overflow, "text_outside_canvas": sorted(set(outside)), "text_overlaps": sorted(set(overlaps))[:20]}
    fig.savefig(png_path, dpi=dpi)
    fig.savefig(pdf_path)
    plt.close(fig)
    return out, None


def try_cmd(cmd, timeout=40):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return r.returncode == 0
    except Exception:
        return False


def svg_fallback_png(svg_path, png_path, W, H):
    try:
        import cairosvg  # raises OSError when libcairo is missing
        cairosvg.svg2png(url=svg_path, write_to=png_path, output_width=W, output_height=H)
        return "cairosvg"
    except Exception:
        pass
    if shutil.which("rsvg-convert") and try_cmd(["rsvg-convert", "-w", str(W), "-h", str(H), "-o", png_path, svg_path]):
        return "rsvg-convert"
    if shutil.which("inkscape") and try_cmd(["inkscape", svg_path, "--export-type=png", "--export-filename=" + png_path, "-w", str(W)]):
        return "inkscape"
    for im in ("magick", "convert"):
        if shutil.which(im) and try_cmd([im, "-density", "300", svg_path, "-resize", "%dx%d!" % (W, H), png_path]):
            return im
    return None


def stdlib_pdf(cv, meta, pdf_path):
    """Minimal vector PDF writer (Helvetica core font; text stays selectable). Fallback only."""
    W, H, dpi = cv.W, cv.H, meta["dpi"]
    s = 72.0 / dpi
    ops = []

    def col(c):
        c = c.lstrip("#")
        return " ".join("%.3f" % (int(c[i:i + 2], 16) / 255) for i in (0, 2, 4))

    def P(x, y):
        return x * s, (H - y) * s
    for it in cv.items:
        k = it["kind"]
        if k == "rect" or k == "ellipse" or k == "poly":
            fill = it.get("fill", "none")
            stroke = it.get("stroke", "none")
            if k == "rect":
                x, y = P(it["x"], it["y"] + it["h"])
                path = "%.2f %.2f %.2f %.2f re" % (x, y, it["w"] * s, it["h"] * s)
            elif k == "ellipse":
                pts = [P(it["cx"] + it["rx"] * math.cos(a / 24 * 2 * math.pi), it["cy"] + it["ry"] * math.sin(a / 24 * 2 * math.pi)) for a in range(24)]
                path = "%.2f %.2f m " % pts[0] + " ".join("%.2f %.2f l" % p for p in pts[1:]) + " h"
            else:
                pts = [P(*p) for p in it["pts"]]
                path = "%.2f %.2f m " % pts[0] + " ".join("%.2f %.2f l" % p for p in pts[1:]) + (" h" if it["closed"] else "")
                if not it["closed"]:
                    fill = "none"
            paint = ("B" if stroke != "none" else "f") if fill != "none" else ("S" if stroke != "none" else "n")
            ops.append("q %s %s %.2f w %s %s Q" % (col(fill) + " rg" if fill != "none" else "", col(stroke) + " RG" if stroke != "none" else "",
                                                    max(0.1, it.get("sw", 0) * s), path, paint))
        elif k == "text":
            for li, ln in enumerate(it["lines"]):
                ln = ln.replace("\u2192", "->").replace("\u2264", "<=").replace("\u2265", ">=").replace("\u2070", "^0")
                ln = re.sub("[\u2074-\u2079\u207b]+", lambda m_: "^" + m_.group(0).translate(SUP_BACK), ln)
                t = ln.encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                sz = it["size"] * s
                w = text_width(ln, it["size"]) * s * 0.92
                x, y = P(it["x"], it["y"] + li * it["size"] * it["lh"])
                if it["anchor"] == "middle":
                    x -= w / 2
                elif it["anchor"] == "end":
                    x -= w
                font = "/F2" if it["weight"] == "bold" else "/F1"
                ops.append("BT %s rg %s %.2f Tf %.2f %.2f Td (%s) Tj ET" % (col(it["color"]), font, sz, x, y, t))
    content = "\n".join(ops).encode("latin-1", "replace")
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>" % (W * s, H * s),
            None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"]
    buf = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs):
        offs.append(len(buf))
        if o is None:
            buf += b"%d 0 obj << /Length %d >> stream\n" % (i + 1, len(content)) + content + b"\nendstream endobj\n"
        else:
            buf += ("%d 0 obj %s endobj\n" % (i + 1, o)).encode()
    x = len(buf)
    buf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        buf += b"%010d 00000 n \n" % o
    buf += b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    open(pdf_path, "wb").write(bytes(buf))
    return "stdlib PDF writer (Helvetica core fonts, not embedded)"


def png_info(path):
    try:
        with open(path, "rb") as f:
            head = f.read(33)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        import struct
        w, h = struct.unpack(">II", head[16:24])
        return {"width_px": w, "height_px": h}
    except Exception:
        return None


def pixel_checks(png, meta):
    """Pixel inspection: blank page, ink per panel, ink touching the outer edge, grey-level separability."""
    res = {}
    try:
        from PIL import Image
        im = Image.open(png).convert("L")
        W, H = im.size
        small = im.resize((max(1, W // 4), max(1, H // 4)))
        px = small.load()
        sw, sh = small.size

        def ink(x0, y0, x1, y1):
            x0, y0, x1, y1 = [int(v / 4) for v in (x0, y0, x1, y1)]
            n = d = 0
            for yy in range(max(0, y0), min(sh, y1)):
                for xx in range(max(0, x0), min(sw, x1)):
                    n += 1
                    d += px[xx, yy] < 235
            return d / n if n else 0.0
        res["ink_total"] = round(ink(0, 0, W, H), 4)
        res["ink_per_panel"] = {pid: round(ink(x, y, x + w, y + h), 4) for pid, x, y, w, h in meta["panels"]}
        band = max(4, int(min(W, H) * 0.006))
        res["ink_on_outer_edge"] = round(max(ink(0, 0, W, band), ink(0, H - band, W, H), ink(0, 0, band, H), ink(W - band, 0, W, H)), 4)
        res["tool"] = "PIL"
    except Exception as e:
        res["tool"] = "unavailable (%s)" % str(e)[:80]
    return res


def pdf_fonts(pdf):
    if shutil.which("pdffonts"):
        try:
            r = subprocess.run(["pdffonts", pdf], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
            rows = r.stdout.decode("utf-8", "replace").splitlines()[2:]
            fonts = []
            for row in rows:
                parts = row.split()
                if len(parts) >= 5:
                    emb = [p for p in parts if p in ("yes", "no")]
                    fonts.append({"name": parts[0], "embedded": emb[0] == "yes" if emb else None})
            return fonts
        except Exception:
            return None
    try:
        data = open(pdf, "rb").read()
        names = sorted(set(re.findall(rb"/BaseFont\s*/([A-Za-z0-9+\-_,]+)", data)))
        emb = bool(re.search(rb"/FontFile[23]?", data))
        return [{"name": n.decode(), "embedded": emb} for n in names]
    except Exception:
        return None


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def svg_inspect(svg_path):
    import xml.etree.ElementTree as ET
    ns = "{http://www.w3.org/2000/svg}"
    t = ET.parse(svg_path).getroot()
    layers = [g.get("id") for g in t.findall(ns + "g")]
    n_text = len(t.findall(".//" + ns + "text"))
    ids = [e.get("id") for e in t.iter() if e.get("id")]
    return {"parses": True, "layers": layers, "text_elements": n_text, "elements_with_id": len(ids),
            "duplicate_ids": len(ids) - len(set(ids)), "has_raster_image": t.find(".//" + ns + "image") is not None}


# ----------------------------------------------------------------------------------------------- main

def _norm_req(t):
    return re.sub(r"[^a-z0-9]+", " ", str(t).lower()).strip()


def workorder_requirements(case_path):
    """Explicit requirement strings from every workorder JSON next to case.json (keys naming required items)."""
    root = os.path.dirname(os.path.abspath(case_path)) or "/input"
    items = []
    for dp, _dn, fns in os.walk(root):
        for fn in sorted(fns):
            if not fn.lower().endswith(".json") or fn == os.path.basename(case_path):
                continue
            if not re.search(r"work.?order|figure|request|brief", fn.lower()):
                continue
            try:
                obj = json.load(open(os.path.join(dp, fn), encoding="utf-8"))
            except Exception:
                continue

            def walk(o, key=""):
                if isinstance(o, dict):
                    for k, v in o.items():
                        walk(v, k)
                elif isinstance(o, list):
                    if re.search(r"requir|element|must|panel|include", key.lower()):
                        items.extend(str(x) for x in o if isinstance(x, (str, int, float)))
                    for x in o:
                        if isinstance(x, (dict, list)):
                            walk(x, key)
            walk(obj)
    seen, out = set(), []
    for it in items:
        if _norm_req(it) and _norm_req(it) not in seen:
            seen.add(_norm_req(it))
            out.append(it)
    return out


def requirement_coverage(spec, case_path):
    """Map each workorder requirement to the spec's `requirements` entries; resolve the ids they cite."""
    wo = workorder_requirements(case_path)
    reqs = [r for r in (spec.get("requirements") or []) if isinstance(r, dict)]
    ids = {"chart", "legend", "caption", "title", "subtitle", "footer", "highlights", "bullets", "exceptions", "export",
           "canvas", "groups", "relations", "edit", "v2", "caption_only"}
    for i, p in enumerate(spec.get("panels") or []):
        ids.update({"panel%d" % (i + 1), "panels/%d" % i, str(p.get("role", "")).lower()})
        for e in p.get("entities") or []:
            ids.add(str(e.get("id")))
        for r in p.get("relations") or []:
            ids.add("%s->%s" % (r.get("from"), r.get("to")))
    ids.update(str(g) for g in (spec.get("groups") or {}))
    rows = []
    for w in wo:
        nw = _norm_req(w)
        hit = None
        for r in reqs:
            nr = _norm_req(r.get("item", ""))
            if nr and (nr == nw or nr in nw or nw in nr or nr[:30] == nw[:30]):
                hit = r
                break
        if not hit:
            rows.append({"requirement": w, "status": "unmapped", "covered_by": [], "detail": "no spec.requirements entry"})
            continue
        refs = hit.get("covered_by") or []
        refs = [refs] if isinstance(refs, str) else list(refs)
        bad = [x for x in refs if str(x) not in ids and not str(x).startswith(("panels/", "chart", "caption"))]
        if hit.get("exception") and not refs:
            rows.append({"requirement": w, "status": "exception", "covered_by": [], "detail": hit["exception"]})
        elif refs and not bad:
            rows.append({"requirement": w, "status": "covered", "covered_by": refs, "detail": hit.get("note", "")})
        else:
            rows.append({"requirement": w, "status": "unresolved", "covered_by": refs,
                         "detail": "unknown ids %s" % bad if bad else "covered_by is empty"})
    return rows

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--sources", default="/app/work/sources")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--tag", default="")
    ap.add_argument("--no-result", action="store_true", help="do not (re)write result.json")
    a = ap.parse_args()
    t0 = time.time()
    try:
        spec = json.load(open(a.spec, encoding="utf-8"))
    except Exception as e:
        print("SPEC ERROR: %s (fix the JSON and rerun)" % e)
        sys.exit(2)
    os.makedirs(a.out, exist_ok=True)
    suf = ("_" + slug(a.tag, 12)) if a.tag else ""
    base = os.path.join(a.out, "graphical_abstract" + suf)
    issues = []
    cv, meta = build(spec, issues)
    svg_path, png_path, pdf_path = base + ".svg", base + ".png", base + ".pdf"
    open(svg_path, "w", encoding="utf-8").write(to_svg(cv, meta, spec))
    spec_copy = os.path.join(a.out, "ga_spec%s.json" % suf)
    if os.path.abspath(spec_copy) != os.path.abspath(a.spec):
        shutil.copyfile(a.spec, spec_copy)
    exp = {}
    mres, err = mpl_render(cv, meta, png_path, pdf_path, issues)
    if mres:
        exp.update(mres)
        # one automatic repair pass: shrink texts that overflow their boxes, rebuild
        if mres["text_overflow"]:
            exp["repair_pass"] = "overflow in %d text(s); widths re-estimated with +12%% margin and rebuilt" % len(mres["text_overflow"])
            global text_width
            _tw = text_width

            def text_width(s, size, _f=_tw):  # noqa: F811
                return _f(s, size) * 1.12
            issues2 = []
            cv, meta = build(spec, issues2)
            issues = issues2
            open(svg_path, "w", encoding="utf-8").write(to_svg(cv, meta, spec))
            mres, err = mpl_render(cv, meta, png_path, pdf_path, issues)
            exp.update(mres or {})
    else:
        exp["renderer"] = err
        r = svg_fallback_png(svg_path, png_path, meta["W"], meta["H"])
        exp["pdf_renderer"] = stdlib_pdf(cv, meta, pdf_path)
        if not r:
            for tool, cmd in (("pdftoppm", ["pdftoppm", "-png", "-r", str(meta["dpi"]), "-singlefile", pdf_path, base]),
                              ("gs", ["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=png16m", "-r%d" % meta["dpi"], "-sOutputFile=" + png_path, pdf_path])):
                if shutil.which(tool) and try_cmd(cmd):
                    r = tool + " (from fallback PDF)"
                    break
        exp["png_renderer"] = r or "none"
        if not r:
            issues.append(("export", "fail", "no PNG renderer available (matplotlib, cairosvg, rsvg-convert, inkscape, magick, pdftoppm, gs all missing)"))
    # export checks
    checks = []

    def C(name, ok, detail, level=None):
        checks.append({"check": name, "result": level or ("pass" if ok else "fail"), "detail": detail})
    try:
        si = svg_inspect(svg_path)
    except Exception as e:
        si = {"parses": False, "error": str(e)}
    C("svg_parses_and_layered", si.get("parses") and len(si.get("layers", [])) >= 6 and not si.get("duplicate_ids"),
      "layers=%s; %s text elements; %s ids; duplicate ids=%s; raster images embedded=%s" % (
          si.get("layers"), si.get("text_elements"), si.get("elements_with_id"), si.get("duplicate_ids"), si.get("has_raster_image")))
    pinfo = png_info(png_path) if os.path.exists(png_path) else None
    C("png_export", bool(pinfo) and pinfo["width_px"] == meta["W"] and pinfo["height_px"] == meta["H"],
      "%s; expected %dx%d px at %d dpi (%.1f x %.1f mm)" % (pinfo, meta["W"], meta["H"], meta["dpi"], meta["W"] / meta["dpi"] * 25.4, meta["H"] / meta["dpi"] * 25.4))
    pf = pdf_fonts(pdf_path) if os.path.exists(pdf_path) else None
    C("pdf_export_fonts_embedded", bool(pf) and all(f.get("embedded") for f in pf),
      "fonts=%s" % pf, level=None if (pf and all(f.get("embedded") for f in pf)) else ("warn" if os.path.exists(pdf_path) else "fail"))
    minpx = min(it["size"] for it in cv.items if it["kind"] == "text")
    minpt = minpx * 72.0 / meta["dpi"]
    if meta.get("px_canvas"):  # a canvas given in pixels (screen / TOC image) is read at its native pixel size
        okf = minpx >= 11.0
        C("min_font_size", okf, "pixel canvas %dx%d: smallest text %.1f px at native size (screen minimum 11 px; print size "
          "not specified by the workorder)" % (meta["W"], meta["H"], minpx), level=None if okf else "warn")
    else:
        C("min_font_size", minpt >= 6.0, "smallest text %.1f px = %.1f pt at %d dpi (print minimum 6-7 pt)" % (
            minpx, minpt, meta["dpi"]), level=None if minpt >= 6.0 else "warn")
    if "text_overflow" in exp:
        C("text_overflow_measured", not exp["text_overflow"], "texts wider than their box after render: %s" % (exp["text_overflow"] or "none"))
        C("text_inside_canvas", not exp["text_outside_canvas"], "outside canvas: %s" % (exp["text_outside_canvas"] or "none"))
        C("text_overlap_measured", not exp["text_overlaps"], "overlapping text pairs: %s" % (exp["text_overlaps"] or "none"),
          level=None if not exp["text_overlaps"] else "warn")
    else:
        C("text_overflow_measured", True, "not measured (no matplotlib); widths estimated heuristically", level="warn")
    px = pixel_checks(png_path, meta) if pinfo else {"tool": "no png"}
    if "ink_total" in px:
        blank = [p for p, v in px["ink_per_panel"].items() if v < 0.02]
        C("pixels_not_blank", px["ink_total"] > 0.03 and not blank, "ink total %.3f; per panel %s" % (px["ink_total"], px["ink_per_panel"]))
        C("pixels_margin_clear", px["ink_on_outer_edge"] < 0.02, "ink fraction on outer edge band %.3f" % px["ink_on_outer_edge"],
          level=None if px["ink_on_outer_edge"] < 0.02 else "warn")
    else:
        C("pixels_inspected", False, "pixel inspection unavailable: %s" % px.get("tool"), level="warn")
    gl = [(g, lum(c)) for g, c in ((g, (spec.get("groups") or {}).get(g, {}).get("color") if isinstance((spec.get("groups") or {}).get(g), dict) else None) for g in meta["used_groups"]) if c]
    cols = []
    groups = spec.get("groups") or {}
    for i, g in enumerate(groups):
        gd = groups[g] if isinstance(groups[g], dict) else {}
        if g in meta["used_groups"]:
            cols.append((g, gd.get("color") or PALETTE[i % len(PALETTE)]))
    close = [(a[0], b[0]) for i, a in enumerate(cols) for b in cols[i + 1:] if abs(lum(a[1]) - lum(b[1])) < 0.06]
    C("colour_grey_separability", not close, "group colours %s; pairs too close in grey level: %s (values and labels are printed, so "
      "colour is never the only channel)" % (cols, close or "none"), level=None if not close else "warn")
    C("legend_complete", bool(meta["used_groups"] or meta["used_rel"]) or not (spec.get("groups")),
      "legend lists %d colour group(s) %s and %d relation style(s) %s" % (len(meta["used_groups"]), meta["used_groups"], len(meta["used_rel"]), meta["used_rel"]))
    for name, level, detail in issues:
        C("layout:" + name, level == "pass", detail, level=level)
    # trace every on-figure number and entity against the source text
    trace = ga_trace.trace_spec(spec, a.sources)
    nf = [t for t in trace["numbers"] if t["status"] in ("not_found", "derived_unverified")]
    C("numbers_traced_to_source", not nf, "%d/%d on-figure numbers found verbatim in the sources; not found: %s" % (
        len(trace["numbers"]) - len(nf), len(trace["numbers"]), [t["text"] for t in nf] or "none"),
      level=None if not nf else "fail")
    ef = [t for t in trace["entities"] if t["status"] == "not_found"]
    C("entities_traced_to_source", not ef, "%d/%d entity labels located in the sources; not located: %s" % (
        len(trace["entities"]) - len(ef), len(trace["entities"]), [t["text"] for t in ef] or "none"),
      level=None if not ef else "warn")
    roles = [str(p.get("role", "")).lower() for p in spec.get("panels") or []]
    miss = [r for r in ("question", "method", "results", "conclusion") if not any(r[:5] in x for x in roles)]
    C("four_elements_present", not miss, "panel roles %s; missing: %s" % (roles, miss or "none"),
      level=None if not miss else "warn")
    req_rows = requirement_coverage(spec, a.case)
    open_rows = [r for r in req_rows if r["status"] in ("unmapped", "unresolved")]
    C("workorder_requirements_covered", not open_rows,
      "%d workorder requirement(s): %d covered, %d recorded as exception, %d open%s" % (
          len(req_rows), sum(r["status"] == "covered" for r in req_rows), sum(r["status"] == "exception" for r in req_rows),
          len(open_rows), (": " + "; ".join("'%s' (%s)" % (r["requirement"][:60], r["detail"]) for r in open_rows)) if open_rows else ""),
      level=None if not open_rows else "warn")
    report = {"tool": VERSION, "requirements": req_rows, "built_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "seconds": round(time.time() - t0, 1),
              "spec": os.path.abspath(a.spec), "spec_sha256": sha(a.spec), "tag": a.tag or "v1",
              "canvas": {"width_px": meta["W"], "height_px": meta["H"], "dpi": meta["dpi"],
                         "width_mm": round(meta["W"] / meta["dpi"] * 25.4, 1), "height_mm": round(meta["H"] / meta["dpi"] * 25.4, 1)},
              "files": {"svg": svg_path, "png": png_path if pinfo else None, "pdf": pdf_path if os.path.exists(pdf_path) else None,
                        "spec_copy": spec_copy},
              "sha256": {p: sha(p) for p in (svg_path, png_path, pdf_path) if os.path.exists(p)},
              "export": exp, "svg": si, "pixels": px, "checks": checks, "trace": trace,
              "element_count": len(cv.items)}
    rp = os.path.join(a.out, "build_report%s.json" % suf)
    json.dump(report, open(rp, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    # caption
    cap = spec.get("caption")
    if cap:
        with open(os.path.join(a.out, "caption%s.md" % suf), "w", encoding="utf-8") as f:
            f.write("# Caption (%s)\n\n%s\n" % (a.tag or "v1", cap if isinstance(cap, str) else "\n".join(cap)))
    if not a.no_result:
        import ga_result
        ga_result.write_result(a.case, a.out, spec, report)
    nfail = sum(1 for c in checks if c["result"] == "fail")
    try:
        el = time.time() - float(open("/app/work/.ga_t0").read().strip())
        msg = "elapsed %.0f s of the 900 s run budget" % el
        if el > 540:
            msg += " -> FINALISE NOW: no more layout fixing; record remaining issues in spec.exceptions, do step 5 and stop"
        print(msg)
    except Exception:
        pass
    nwarn = sum(1 for c in checks if c["result"] == "warn")
    print("BUILT %s  %dx%d px @%d dpi  renderer=%s  checks: %d pass, %d warn, %d fail" % (
        os.path.basename(svg_path), meta["W"], meta["H"], meta["dpi"], exp.get("renderer"), len(checks) - nfail - nwarn, nwarn, nfail))
    for c in checks:
        if c["result"] != "pass":
            print("  [%s] %s: %s" % (c["result"].upper(), c["check"], c["detail"][:300]))
    print("report: %s" % rp)


if __name__ == "__main__":
    main()
