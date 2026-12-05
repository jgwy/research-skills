#!/usr/bin/env python3
"""One-command curve-image digitizer and editable redraw.

    python3 curve_recover.py --case /input/case.json --out /app/output [--overrides overrides.json]

Finds the plot frame, tick marks and tick labels (OCR), calibrates linear or log axes, separates the series by
colour and shape (lines, dashed lines, markers), masks legends and text boxes, writes the data table, a runnable
replot script, the redraw (SVG/PNG/PDF as the contract asks), a notes draft, result.json and a verification record.
Everything is computed from pixels; no image viewing is needed. Prints a short report with FLAGS to act on.
"""
import argparse, colorsys, csv, json, math, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
IMG_EXT = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp")


# ----------------------------------------------------------------------------------------------------------- utils
def runs(mask1d):
    """[(start, end_inclusive)] of True runs."""
    m = np.concatenate([[False], np.asarray(mask1d, bool), [False]])
    d = np.diff(m.astype(np.int8))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0] - 1))


def runs_closed(mask1d, gap=6):
    """Runs after bridging gaps of <= gap pixels (a curve or marker drawn over an axis line)."""
    r = runs(mask1d)
    out = []
    for a, b in r:
        if out and a - out[-1][1] - 1 <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def label_components(mask):
    """4-connected components without scipy dependency (scipy used when present)."""
    try:
        from scipy import ndimage
        lab, n = ndimage.label(mask, structure=np.ones((3, 3)))
        objs = ndimage.find_objects(lab)
        out = []
        for i, sl in enumerate(objs):
            if sl is None:
                continue
            sub = lab[sl] == i + 1
            ys, xs = np.nonzero(sub)
            out.append(dict(y0=sl[0].start, y1=sl[0].stop - 1, x0=sl[1].start, x1=sl[1].stop - 1, n=int(sub.sum()),
                            cy=float(ys.mean() + sl[0].start), cx=float(xs.mean() + sl[1].start), sub=sub))
        return out
    except ImportError:
        pass
    h, w = mask.shape
    seen = np.zeros_like(mask, bool)
    out = []
    for y0, x0 in zip(*np.nonzero(mask)):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]; seen[y0, x0] = True; pts = []
        while stack:
            y, x = stack.pop(); pts.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w and mask[yy, xx] and not seen[yy, xx]:
                        seen[yy, xx] = True; stack.append((yy, xx))
        p = np.array(pts)
        ya, xa = p[:, 0], p[:, 1]
        sub = np.zeros((ya.max() - ya.min() + 1, xa.max() - xa.min() + 1), bool)
        sub[ya - ya.min(), xa - xa.min()] = True
        out.append(dict(y0=int(ya.min()), y1=int(ya.max()), x0=int(xa.min()), x1=int(xa.max()), n=len(pts),
                        cy=float(ya.mean()), cx=float(xa.mean()), sub=sub))
    return out


def hexcol(rgb):
    return "#%02x%02x%02x" % tuple(int(max(0, min(255, round(c)))) for c in rgb)


import time as _time
_T0 = _time.time()


def progress(msg):
    print(f"[{_time.time() - _T0:5.1f}s] {msg}", flush=True)


def has_cjk(s):
    return any("一" <= ch <= "鿿" for ch in s)


# ------------------------------------------------------------------------------------------------------------- OCR
TESS = None if os.environ.get("CURVE_NO_TESSERACT") else shutil.which("tesseract")


def ocr(img, psm=11, whitelist=None, scale=3):
    """Return words [{text, x0,y0,x1,y1, conf}] in the crop's own pixel frame (tesseract), or [] if unavailable."""
    if TESS is None or img.size[0] < 2 or img.size[1] < 2:
        return []
    im = img.convert("L").resize((img.size[0] * scale, img.size[1] * scale), Image.LANCZOS)
    pad = Image.new("L", (im.size[0] + 40, im.size[1] + 40), 255); pad.paste(im, (20, 20))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "c.png"); pad.save(p)
        cmd = [TESS, p, "stdout", "--psm", str(psm), "-l", "eng"]
        if whitelist:
            cmd += ["-c", "tessedit_char_whitelist=" + whitelist]
        cmd += ["tsv"]
        try:
            env = dict(os.environ, OMP_THREAD_LIMIT="1")   # one thread: many small OCR calls, no CPU contention
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=env).stdout
        except Exception:
            return []
    words = []
    for line in out.splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        try:
            conf = float(f[10])
        except ValueError:
            continue
        l, t, w, h = (int(v) for v in f[6:10])
        words.append(dict(text=f[11].strip(), conf=conf, line=(f[2], f[3], f[4]),
                          x0=(l - 20) / scale, y0=(t - 20) / scale, x1=(l + w - 20) / scale, y1=(t + h - 20) / scale))
    return words


def ocr_line_text(img, scale=3):
    words = ocr(img, psm=6, scale=scale)
    return " ".join(w["text"] for w in words if w["conf"] > 20).strip()


_TEMPL = None


def _templates():
    """Digit glyphs rendered with matplotlib's default font, normalised to 16x24 (fallback OCR, no tesseract)."""
    global _TEMPL
    if _TEMPL is not None:
        return _TEMPL
    _TEMPL = {}
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import logging
        logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
        from matplotlib import font_manager
        fams = [f for f in ("DejaVu Sans", "Liberation Sans", "Arial", "Helvetica")
                if f in {x.name for x in font_manager.fontManager.ttflist}]
        for fam in fams:
            for ch in "0123456789":
                fig = plt.figure(figsize=(0.6, 0.8), dpi=100)
                fig.text(0.5, 0.5, ch, fontsize=40, family=fam, ha="center", va="center")
                fig.canvas.draw()
                a = np.asarray(fig.canvas.buffer_rgba())[:, :, 0] < 128
                plt.close(fig)
                ys, xs = np.nonzero(a)
                if ys.size:
                    g = Image.fromarray((a[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype(np.uint8))
                    _TEMPL.setdefault(ch, []).append(np.asarray(g.resize((16, 24), Image.BILINEAR)) / 255.0)
    except Exception:
        pass
    return _TEMPL


def glyph_ocr(img):
    """Read a tick label made of digits, '.', '-' and superscript exponents by template matching."""
    a = np.asarray(img.convert("L")) < 150
    if a.sum() < 4:
        return ""
    comps = sorted(label_components(a), key=lambda c: c["x0"])
    comps = [c for c in comps if c["n"] >= 2]
    if not comps:
        return ""
    hs = [c["y1"] - c["y0"] + 1 for c in comps]
    H = max(hs)
    base = max(c["y1"] for c in comps if c["y1"] - c["y0"] + 1 >= 0.7 * H)
    T = _templates()
    out = []
    for c in comps:
        h, w = c["y1"] - c["y0"] + 1, c["x1"] - c["x0"] + 1
        sup = c["y1"] < base - 0.35 * H
        if h <= 0.3 * H and w <= 0.35 * H and c["y1"] >= base - 1:
            ch = "."
        elif h <= 0.3 * H and w >= 1.5 * h:
            ch = "-"
        else:
            g = np.asarray(Image.fromarray((c["sub"] * 255).astype(np.uint8)).resize((16, 24), Image.BILINEAR)) / 255.0
            if w <= 0.3 * h:
                ch = "1"
            else:
                best = min(((np.abs(g - t).mean(), k) for k, ts in T.items() for t in ts), default=(1, "?"))
                ch = best[1]
        out.append(("^" if sup and (not out or out[-1][0] != "^") else "") + ch if sup else ch)
    txt = "".join(out)
    if not txt.startswith("10^"):   # superscripts only exist in 10^n labels; elsewhere a raised '-' is a minus sign
        txt = txt.replace("^", "")
    return txt


NUM_RE = re.compile(r"^[−\-–+]?\d+(?:[.,]\d+)?(?:[eE][−\-+]?\d+)?%?$")


def parse_num(s):
    if re.match(r"^[−\-–]?0\d+$", s):   # "02" = "0.2" with the decimal point lost by OCR
        s = s.replace("0", "0.", 1)
    s = s.replace("−", "-").replace("–", "-").replace(",", ".").replace("O", "0").replace("o", "0").rstrip("%")
    try:
        return float(s)
    except ValueError:
        return None


# ------------------------------------------------------------------------------------------------- frame and ticks
class Recover:
    def __init__(self, img_path, ov):
        self.path = img_path
        self.ov = ov
        im = Image.open(img_path)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA"); bg = Image.new("RGBA", im.size, "white"); im = Image.alpha_composite(bg, im)
        self.im = im.convert("RGB")
        self.a = np.asarray(self.im).astype(float)
        self.H, self.W = self.a.shape[:2]
        mx, mn = self.a.max(2), self.a.min(2)
        self.val = mx / 255.0
        self.sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
        self.chroma = (mx - mn) / 255.0
        self.dark = (self.val < 0.45) & (self.chroma < 0.15)
        self.flags, self.log = [], []

    def _set_box_lines(self, spines):
        self.spines = spines
        self.axis_bottom_line = (self.y1 + 1, self.y1 + 1)
        self.axis_left_line = (self.x0 - 1, self.x0 - 1)

    def _panel(self):
        """Spineless styles (ggplot/seaborn): the plot area is a uniform non-white panel."""
        q = (self.a // 8).astype(int)
        key = q[:, :, 0] * 1024 + q[:, :, 1] * 32 + q[:, :, 2]
        vals, cnt = np.unique(key, return_counts=True)
        order = np.argsort(-cnt)
        for i in order[:4]:
            k = vals[i]
            rgb = np.array([k // 1024, (k // 32) % 32, k % 32]) * 8 + 4
            if rgb.min() > 245 or cnt[i] < 0.15 * key.size or (rgb.max() - rgb.min()) > 40:
                continue
            m = key == k
            rows = np.nonzero(m.mean(1) > 0.3)[0]; cols = np.nonzero(m.mean(0) > 0.3)[0]
            if rows.size < 20 or cols.size < 20:
                continue
            if m[rows.min():rows.max() + 1, cols.min():cols.max() + 1].mean() < 0.6:
                continue   # a filled region, not a rectangular panel
            self.y0, self.y1, self.x0, self.x1 = int(rows.min()), int(rows.max()), int(cols.min()), int(cols.max())
            self.bg = self.a[m].mean(0)
            self._set_box_lines({"bottom": False, "left": False, "top": False, "right": False})
            self.panel = hexcol(self.bg)
            self.log.append(f"plot area from a uniform panel colour {self.panel}")
            return True
        return False

    # frame: the longest dark horizontal and vertical lines
    def frame(self):
        self.bg = np.array([255.0, 255.0, 255.0])
        if "plot_box" in self.ov:
            self.x0, self.y0, self.x1, self.y1 = [int(v) for v in self.ov["plot_box"]]
            self._set_box_lines({"bottom": False, "left": False, "top": False, "right": False})
            return
        if self._panel():
            return
        d = self.dark
        hrow = []
        for y in range(self.H):
            r = runs_closed(d[y])
            if r:
                s, e = max(r, key=lambda t: t[1] - t[0]); hrow.append((e - s + 1, y, s, e))
        vcol = []
        for x in range(self.W):
            r = runs_closed(d[:, x])
            if r:
                s, e = max(r, key=lambda t: t[1] - t[0]); vcol.append((e - s + 1, x, s, e))
        hmax = max(h[0] for h in hrow); vmax = max(v[0] for v in vcol)
        hl = [h for h in hrow if h[0] > 0.6 * hmax and h[0] > 0.25 * self.W]
        vl = [v for v in vcol if v[0] > 0.6 * vmax and v[0] > 0.25 * self.H]
        if not hl or not vl:
            raise SystemExit("FATAL: no axis lines or plot panel found; pass plot_box [x0,y0,x1,y1] in overrides")
        bottom = max(hl, key=lambda h: h[1]); left = min(vl, key=lambda v: v[1])
        # take the inner edge of thick spines
        by = bottom[1]
        while by - 1 >= 0 and d[by - 1, (bottom[2] + bottom[3]) // 2]:
            by -= 1
        lx = left[1]
        while lx + 1 < self.W and d[(left[2] + left[3]) // 2, lx + 1]:
            lx += 1
        tops = [h for h in hl if h[1] < by - 0.3 * (left[3] - left[2])]
        rights = [v for v in vl if v[1] > lx + 0.3 * (bottom[3] - bottom[2])]
        self.spines = {"bottom": True, "left": True, "top": bool(tops), "right": bool(rights)}
        self.y1 = by - 1
        self.x0 = lx + 1
        self.y0 = (min(tops, key=lambda h: h[1])[1] + 1) if tops else left[2]
        if tops:
            ty = min(tops, key=lambda h: h[1])[1]
            while d[ty + 1, (bottom[2] + bottom[3]) // 2]:
                ty += 1
            self.y0 = ty + 1
        if rights:
            rx = max(rights, key=lambda v: v[1])[1]
            while d[(left[2] + left[3]) // 2, rx - 1]:
                rx -= 1
            self.x1 = rx - 1
        else:
            self.x1 = bottom[3]
        self.axis_bottom_line = (by, bottom[1])  # inner edge, outer edge rows
        self.axis_left_line = (left[1], lx)

    def ticks(self, axis):
        """Tick centres on the bottom (x) or left (y) axis: [(pixel, length)]."""
        d = self.dark
        res = []
        if axis == "x":
            yo = self.axis_bottom_line[1] + 1  # first row below the outer edge
            yi = self.axis_bottom_line[0] - 1
            out_len = np.zeros(self.W, int); in_len = np.zeros(self.W, int)
            gap0 = 3 if getattr(self, "panel", None) else 0   # panel styles leave a small gap before the ticks
            for x in range(self.x0 - 2 - gap0, self.x1 + 3 + gap0):
                k = 0
                while gap0 and k < gap0 and yo + k < self.H and not d[yo + k, x]:
                    k += 1
                if gap0 and k == gap0:
                    k = 0
                    out_len[x] = 0
                    continue
                k0 = k
                while yo + k < self.H and d[yo + k, x] and k < 30 + k0:
                    k += 1
                out_len[x] = k
                k = 0
                while yi - k > self.y0 and d[yi - k, x] and k < 30:
                    k += 1
                in_len[x] = k
            out_len[out_len >= 25] = 0; in_len[in_len >= 25] = 0   # spines / curves, not ticks
            L = out_len if (out_len >= 2).sum() >= (in_len >= 2).sum() else in_len
            self.tick_dir = getattr(self, "tick_dir", {}); self.tick_dir[axis] = "out" if L is out_len else "in"
            for s, e in runs(L >= 2):
                if e - s <= 4:
                    res.append(((s + e) / 2.0, int(L[s:e + 1].max())))
        else:
            xo = self.axis_left_line[0] - 1
            xi = self.axis_left_line[1] + 1
            out_len = np.zeros(self.H, int); in_len = np.zeros(self.H, int)
            gap0 = 3 if getattr(self, "panel", None) else 0
            for y in range(self.y0 - 2 - gap0, self.y1 + 3 + gap0):
                k = 0
                while gap0 and k < gap0 and xo - k >= 0 and not d[y, xo - k]:
                    k += 1
                if gap0 and k == gap0:
                    out_len[y] = 0
                    continue
                k0 = k
                while xo - k >= 0 and d[y, xo - k] and k < 30 + k0:
                    k += 1
                out_len[y] = k
                k = 0
                while xi + k < self.x1 and d[y, xi + k] and k < 30:
                    k += 1
                in_len[y] = k
            out_len[out_len >= 25] = 0; in_len[in_len >= 25] = 0   # spines / curves, not ticks
            L = out_len if (out_len >= 2).sum() >= (in_len >= 2).sum() else in_len
            self.tick_dir = getattr(self, "tick_dir", {}); self.tick_dir[axis] = "out" if L is out_len else "in"
            for s, e in runs(L >= 2):
                if e - s <= 4:
                    res.append(((s + e) / 2.0, int(L[s:e + 1].max())))
        return res

    # --------------------------------------------------------------------------------------------- labels -> values
    def tick_labels(self, axis, major):
        """OCR the label strip, return [(pixel, value_or_None, raw_text)] matched to major ticks."""
        if axis == "x":
            top = self.axis_bottom_line[1] + 2
            strip = self.im.crop((max(0, self.x0 - 40), top, min(self.W, self.x1 + 40), min(self.H, top + 34)))
            off = (max(0, self.x0 - 40), top)
        else:
            right = self.axis_left_line[0] - 2
            strip = self.im.crop((max(0, right - 90), max(0, self.y0 - 14), right, min(self.H, self.y1 + 14)))
            off = (max(0, right - 90), max(0, self.y0 - 14))
        words = ocr(strip, psm=11)
        # merge words on the same line that touch (e.g. "1" "0" or "10" "-2")
        words = sorted(words, key=lambda w: (round((w["y0"] + w["y1"]) / 8), w["x0"]))
        items = []
        for w in words:
            cx = (w["x0"] + w["x1"]) / 2 + off[0]; cy = (w["y0"] + w["y1"]) / 2 + off[1]
            items.append(dict(text=w["text"], cx=cx, cy=cy, x0=w["x0"] + off[0], x1=w["x1"] + off[0],
                              y0=w["y0"] + off[1], y1=w["y1"] + off[1], conf=w["conf"]))
        strip_items = items
        # per-tick OCR inside the label band (more reliable than one strip, esp. for 10^n labels)
        bands = self._bands(axis)
        ps = sorted(p for p, _ in major)
        half = (np.median(np.diff(ps)) / 2.0) if len(ps) > 1 else 30
        out = []
        for p, _ in major:
            w = None
            if bands:
                b0 = bands[0]
                if axis == "x":
                    box = (int(p - half + 1), b0[0] - 2, int(p + half - 1), b0[1] + 3)
                else:
                    hh = min(half - 1, 16)
                    box = (b0[0] - 3, int(p - hh), b0[1] + 2, int(p + hh))
                box = (max(0, box[0]), max(0, box[1]), min(self.W, box[2]), min(self.H, box[3]))
                for sc in ((3, 4) if TESS else ()):
                    ws = [q for q in ocr(self.im.crop(box), psm=7, scale=sc) if re.search(r"\d", q["text"])]
                    if ws:
                        txt = "".join(q["text"] for q in sorted(ws, key=lambda q: q["x0"]))
                        w = dict(text=txt, cx=p, cy=p, conf=min(q["conf"] for q in ws), box=box)
                        break
                if w is None and (TESS is None or self.ov.get("glyph_ocr")):
                    txt = glyph_ocr(self.im.crop(box))
                    if re.search(r"\d", txt):
                        w = dict(text=txt, cx=p, cy=p, conf=50.0, box=box)
            if w is None:
                if axis == "x":
                    cand = [it for it in strip_items if abs(it["cx"] - p) < 18]
                    cand.sort(key=lambda it: abs(it["cx"] - p))
                else:
                    cand = [it for it in strip_items if abs(it["cy"] - p) < 12]
                    cand.sort(key=lambda it: -it["x1"])
                w = cand[0] if cand else None
            out.append((p, w))
        return out, items

    def calibrate(self, axis):
        key = axis + "cal"
        if key in self.ov:  # [[pixel, value], ...]
            pairs = [(float(p), float(v)) for p, v in self.ov[key]]
            scale = self.ov.get(axis + "scale", "linear")
            return self._fit(axis, pairs, scale, "override")
        tk = self.ticks(axis)
        if len(tk) < 2:
            self.flags.append(f"{axis}: fewer than 2 tick marks found; give {axis}cal in overrides")
            return None
        lens = np.array([t[1] for t in tk])
        major = [t for t in tk if t[1] >= 0.75 * lens.max()]
        minor = [t for t in tk if t[1] < 0.75 * lens.max()]
        # inward ticks at the frame corners are hidden by the spines: add them back when the spacing predicts one
        if len(major) >= 3:
            ps = sorted(p for p, _ in major); st = np.median(np.diff(ps))
            if np.all(np.abs(np.diff(ps) - st) < 2.5):
                lo, hi = (self.x0 - 1, self.x1 + 1) if axis == "x" else (self.y0 - 1, self.y1 + 1)
                L0 = max(t[1] for t in major)
                for k in range(1, 6):  # the frame end lies on the tick grid: restore hidden ticks up to it
                    if abs((ps[0] - k * st) - lo) <= 2.0:
                        major += [(float(ps[0] - j * st), L0) for j in range(1, k)] + [(float(lo), L0)]; break
                for k in range(1, 6):
                    if abs((ps[-1] + k * st) - hi) <= 2.0:
                        major += [(float(ps[-1] + j * st), L0) for j in range(1, k)] + [(float(hi), L0)]; break
                major.sort()
        setattr(self, "_major_" + axis, major)
        labs, items = self.tick_labels(axis, major)
        self.log.append(f"{axis}: {len(major)} major ticks, {len(minor)} minor; labels " +
                        ", ".join(f"{p:.0f}:{(w or {}).get('text', '?')}" for p, w in labs))
        # try plain numbers first
        pairs, raw = [], []
        for p, w in labs:
            if w is None:
                continue
            raw.append((p, w["text"]))
            self._label_boxes = getattr(self, "_label_boxes", {}); self._label_boxes[(axis, p)] = w.get("box")
            v = parse_num(w["text"]) if NUM_RE.match(w["text"].replace("O", "0")) else None
            if v is not None:
                pairs.append((p, v))
        scale_ov = self.ov.get(axis + "scale")
        # 10^n labels (log axis): texts beginning with "10" and longer than 2 chars, or all "10"
        texts = [t for _, t in raw]
        pow10 = sum(1 for t in texts if re.match(r"^1[0O]", t) and len(t) >= 3) >= max(2, len(texts) // 2)
        if pow10 or scale_ov == "log" and not self._looks_linear(pairs):
            pp = self._pow10_pairs(raw, axis)
            if pp:
                return self._fit(axis, pp, "log", "ocr 10^n labels")
        if len(pairs) >= 2:
            lin = self._consistent(pairs)
            lg = []
            pos = [(p, v) for p, v in pairs if v > 0]
            if len(pos) >= 3:
                lg = [(p, 10 ** v) for p, v in self._consistent([(p, math.log10(v)) for p, v in pos], quiet=True)]
            if scale_ov == "log" or (scale_ov is None and len(lg) > len(lin) and len(lg) >= 3):
                pairs, scale = (lg or pos), "log"
            else:
                pairs, scale = lin, (scale_ov or "linear")
            return self._fit(axis, pairs, scale, "ocr tick labels")
        self.flags.append(f"{axis}: tick labels not readable ({texts}); give {axis}cal [[pixel,value],...] in overrides")
        return None

    def _looks_linear(self, pairs):
        if len(pairs) < 3:
            return False
        p = np.array(pairs)
        r = np.polyfit(p[:, 0], p[:, 1], 1, full=True)[1]
        return r.size == 0 or r[0] < 1e-6 * max(1, (p[:, 1] ** 2).sum())

    def _scale_guess(self, pairs, minor, major):
        v = np.array([q for _, q in pairs]); p = np.array([q for q, _ in pairs])
        if len(v) >= 3 and (v > 0).all():
            lin = np.polyfit(p, v, 1, full=True)[1]; lg = np.polyfit(p, np.log10(v), 1, full=True)[1]
            lin = lin[0] / np.var(v) if lin.size else 0; lg = lg[0] / np.var(np.log10(v)) if lg.size else 0
            if lg < lin * 0.1:
                return "log"
        return "linear"

    def _consistent(self, pairs, quiet=False):
        """Drop OCR misreads: keep the largest subset that is collinear in (pixel, value)."""
        if len(pairs) <= 2:
            return pairs
        best = pairs
        best_n = 0
        for i in range(len(pairs)):
            for j in range(i + 1, len(pairs)):
                (p1, v1), (p2, v2) = pairs[i], pairs[j]
                if p1 == p2 or v1 == v2:
                    continue
                k = (v2 - v1) / (p2 - p1)
                inl = [(p, v) for p, v in pairs if abs(v1 + k * (p - p1) - v) <= 0.02 * abs(k) * abs(p2 - p1) + 1e-12]
                if len(inl) > best_n:
                    best, best_n = inl, len(inl)
        dropped = [q for q in pairs if q not in best]
        if dropped and not quiet:
            self.log.append(f"dropped inconsistent tick readings {dropped}")
        return best

    def _pow10_pairs(self, raw, axis):
        """Parse exponents of '10^n' labels; enforce a constant exponent step along the axis."""
        ex = []
        boxes = getattr(self, "_label_boxes", {})
        for p, t in raw:
            if "°" in t or "*" in t or "?" in t:   # a superscript OCR could not read: exponent unknown
                t = re.sub(r"[°*?].*$", "", t)
            t2 = t.replace("O", "0").replace("o", "0").replace("−", "-").replace("–", "-")
            t2 = re.sub(r"[^0-9\-^]", "", t2)
            m = re.match(r"^10\^?(-?\d+)-?$", t2)
            e = None
            if m:
                s = m.group(1)
                e = int(s)
                if s.startswith("-") is False and len(s) >= 2 and s[0] == "7":  # superscript minus read as 7
                    e = -int(s[1:])
            elif t2 == "10":
                e = None
            # second reader: glyph templates see superscript minus signs that OCR drops
            ge = None
            if boxes.get((axis, p)):
                gm = re.match(r"^10\^(-?\d)", glyph_ocr(self.im.crop(boxes[(axis, p)])))
                if gm:
                    ge = int(gm.group(1))
            ex.append((p, e, t, ge))
        known = [(p, e) for p, e, _, _ in ex if e is not None]
        gknown = [(p, g) for p, _, _, g in ex if g is not None]
        ps = [p for p, _, _, _ in ex]
        if len(ps) < 2:
            return None
        order = np.argsort(ps)
        ps_sorted = [ps[i] for i in order]
        # step direction: values grow to the right (x) or upwards (y, pixel decreasing)
        step = 1 if axis == "x" else -1
        votes = {}
        for src, wt in ((known, 1), (gknown, 2)):
            for p, e in src:
                idx = ps_sorted.index(p)
                off = e - step * idx
                votes[off] = votes.get(off, 0) + wt
        if not votes:
            self.flags.append(f"{axis}: log labels found but no exponent readable; give {axis}cal in overrides")
            return None
        off = max(votes, key=votes.get)
        if votes[off] < 0.6 * sum(votes.values()):
            self.flags.append(f"{axis}: 10^n exponent readings disagree (ocr {known}, glyph {gknown}); check {axis}cal")
        pairs = [(p, 10.0 ** (off + step * i)) for i, p in enumerate(ps_sorted)]
        self.log.append(f"{axis}: 10^n labels -> exponents {[off + step * i for i in range(len(ps_sorted))]}")
        return pairs

    def _fit(self, axis, pairs, scale, how, major=None):
        p = np.array([q for q, _ in pairs], float); v = np.array([q for _, q in pairs], float)
        if scale == "log":
            v = np.log10(v)
        k, b = np.polyfit(p, v, 1)
        resid = np.abs(p - (v - b) / k)
        cal = dict(axis=axis, scale=scale, slope=float(k), offset=float(b), pairs=[list(map(float, q)) for q in pairs],
                   max_resid_px=float(resid.max()), method=how)
        allt = getattr(self, "_major_" + axis, None) or []
        tv = []
        for q, _ in allt:
            val = b + k * q
            if scale == "log":
                tv.append(float(10 ** round(val)) if abs(val - round(val)) < 0.03 else float(f"{10 ** val:.3g}"))
            else:
                step = np.median(np.abs(np.diff(sorted(v)))) if len(v) > 1 else 1
                dec = max(0, -int(math.floor(math.log10(step))) + 1) if step > 0 else 3
                tv.append(float(round(val, dec)))
        cal["major_ticks"] = [[float(q), t] for (q, _), t in zip(allt, tv)]
        if resid.max() > 2.0:
            self.flags.append(f"{axis}: calibration residual {resid.max():.1f}px (check tick readings)")
        self.log.append(f"{axis}: {scale} fit from {len(pairs)} ticks ({how}), max residual {resid.max():.2f}px")
        return cal

    @staticmethod
    def to_val(cal, px):
        v = cal["offset"] + cal["slope"] * np.asarray(px, float)
        return 10 ** v if cal["scale"] == "log" else v

    @staticmethod
    def to_px(cal, val):
        val = np.asarray(val, float)
        v = np.log10(val) if cal["scale"] == "log" else val
        return (v - cal["offset"]) / cal["slope"]

    # ---------------------------------------------------------------------------------------------- titles / text
    def _bands(self, axis):
        """Ink bands outward from the axis: [(start, end)] in pixel rows (x axis) or columns (y axis)."""
        ink = self.val < 0.6
        if axis == "x":
            start = self.axis_bottom_line[1] + 1
            prof = ink[start:, max(0, self.x0 - 30):min(self.W, self.x1 + 30)].any(1)
            bands = [(s + start, e + start) for s, e in runs(prof)]
        else:
            end = self.axis_left_line[0] - 1
            prof = ink[max(0, self.y0 - 10):min(self.H, self.y1 + 10), :end + 1].any(0)[::-1]
            bands = [(end - e, end - s) for s, e in runs(prof)]
        # merge bands split by small gaps (superscripts, letters like "i"), outward order
        merged = []
        for b in bands:
            if merged:
                gap = (b[0] - merged[-1][1]) if axis == "x" else (merged[-1][0] - b[1])
                if gap <= 4:
                    merged[-1] = (min(merged[-1][0], b[0]), max(merged[-1][1], b[1])); continue
            merged.append(b)
        major = getattr(self, "_major_" + axis, None) or []
        tlen = max([t[1] for t in major] + [9]) + 2
        if merged and (merged[0][1] - merged[0][0]) <= tlen:
            near = (merged[0][0] - (self.axis_bottom_line[1] + 1)) if axis == "x" else ((self.axis_left_line[0] - 1) - merged[0][1])
            if near <= 2:
                merged = merged[1:]
        # label pieces split by wide character gaps (e.g. "0" "." "6" at high dpi): a band whose ink sits only
        # around the tick positions belongs to the tick labels, a title band does not
        if len(major) >= 2 and len(merged) >= 2:
            ps = np.array(sorted(t[0] for t in major)); sp = np.median(np.diff(ps))
            while len(merged) >= 2:
                b = merged[1]
                if axis == "x":
                    prof = ink[b[0]:b[1] + 1, :].any(0); idx = np.nonzero(prof)[0]
                else:
                    prof = ink[:, b[0]:b[1] + 1].any(1); idx = np.nonzero(prof)[0]
                if idx.size == 0:
                    break
                near_t = np.min(np.abs(idx[:, None] - ps[None, :]), 1) <= 0.3 * sp
                covered = np.mean([np.any(np.abs(idx - p) <= 0.3 * sp) for p in ps])
                if near_t.mean() > 0.9 and covered >= 0.6:
                    merged[0] = (min(merged[0][0], b[0]), max(merged[0][1], b[1])); merged.pop(1)
                else:
                    break
        return merged

    def axis_titles(self):
        out = {}
        if "xlabel" in self.ov:
            out["xlabel"] = self.ov["xlabel"]
        else:
            b = self._bands("x")
            out["xlabel"] = ""
            if len(b) >= 2:
                crop = self.im.crop((max(0, self.x0 - 30), max(0, b[1][0] - 3), min(self.W, self.x1 + 30), min(self.H, b[1][1] + 4)))
                out["xlabel"] = ocr_line_text(crop)
        if "ylabel" in self.ov:
            out["ylabel"] = self.ov["ylabel"]
        else:
            b = self._bands("y")
            out["ylabel"] = ""
            if len(b) >= 2:
                crop = self.im.crop((max(0, b[1][0] - 3), max(0, self.y0 - 10), min(self.W, b[1][1] + 4), min(self.H, self.y1 + 10)))
                out["ylabel"] = ocr_line_text(crop.rotate(-90, expand=True))
        if "title" in self.ov:
            out["title"] = self.ov["title"]
        else:
            t = ""
            top = max(2, self.y0 - 4)
            ink = (self.val[:top, self.x0:self.x1] < 0.5) & (self.chroma[:top, self.x0:self.x1] < 0.15)
            if self.y0 > 14 and ink.any(1).sum() >= 6:
                ws = [w for w in ocr(self.im.crop((self.x0, 0, self.x1, top)), psm=6) if w["conf"] >= 70]
                t = " ".join(w["text"] for w in ws)
            out["title"] = t if len(re.sub(r"[^A-Za-z]", "", t)) >= 3 else ""
        return out

    def _best_text_line(self, crop, prefer="bottom"):
        words = ocr(crop, psm=11)
        words = [w for w in words if w["conf"] > 30 and re.search(r"[A-Za-z]", w["text"])]
        if not words:
            return ""
        # group by line (y centre)
        lines = {}
        for w in words:
            key = round((w["y0"] + w["y1"]) / 2 / 6)
            lines.setdefault(key, []).append(w)
        best = max(lines.values(), key=lambda ws: sum(len(w["text"]) for w in ws))
        best.sort(key=lambda w: w["x0"])
        return " ".join(w["text"] for w in best)

    def text_boxes_in_plot(self, region=None, strict=False, passes=((3, 11), (3, 6))):
        """OCR words inside the plot area (coloured ink whitened first): legend entries and annotations."""
        x0, y0, x1, y1 = region or (self.x0, self.y0, self.x1 + 1, self.y1 + 1)
        x0, y0 = int(max(0, x0)), int(max(0, y0)); x1, y1 = int(min(self.W, x1)), int(min(self.H, y1))
        a = self.a[y0:y1, x0:x1].copy()
        a[(self.sat[y0:y1, x0:x1] > 0.3) & (self.chroma[y0:y1, x0:x1] > 0.15)] = 255
        if getattr(self, "bg", np.array([255.0]))[0] < 245:   # panel styles: panel colour -> white for OCR
            a[np.abs(a - self.bg).max(2) < 30] = 255
        crop = Image.fromarray(a.astype(np.uint8))
        out = []
        for sc, psm in passes:
            for w in ocr(crop, psm=psm, scale=sc):
                t = re.sub(r"^[—–=~_\-|]+(?=[A-Za-z])", "", w["text"])   # a legend swatch read as a dash
                if t != w["text"]:
                    w = dict(w, text=t, x0=w["x1"] - (w["x1"] - w["x0"]) * len(t) / max(1, len(w["text"])))
                if w["conf"] < 55 or len(re.sub(r"[^A-Za-z0-9]", "", t)) < 1:
                    continue
                if len(re.sub(r"[^A-Za-z0-9]", "", t)) == 1 and (w["conf"] < 75 or not re.fullmatch(r"[A-Za-z0-9]", t)):
                    continue
                h = w["y1"] - w["y0"]
                if h < 5 or h > 40:
                    continue
                d = dict(text=t, x0=w["x0"] + x0, x1=w["x1"] + x0, y0=w["y0"] + y0, y1=w["y1"] + y0,
                         line=(sc,) + w["line"], conf=w["conf"])
                # real text: enough neutral dark pixels in the box, letters/digits not just strokes
                bx = (int(d["x0"]), int(d["y0"]), int(d["x1"]) + 1, int(d["y1"]) + 1)
                txt_px = ((self.val[bx[1]:bx[3], bx[0]:bx[2]] < 0.55) & (self.chroma[bx[1]:bx[3], bx[0]:bx[2]] < 0.15)).mean() \
                    if bx[2] > bx[0] and bx[3] > bx[1] else 0
                if txt_px < 0.06 or (strict and (w["conf"] < 75 or (len(re.sub(r"[^A-Za-z0-9]", "", t)) < 2 and w["conf"] < 80))):
                    continue
                dup = [o for o in out if min(o["x1"], d["x1"]) - max(o["x0"], d["x0"]) > 0 and
                       min(o["y1"], d["y1"]) - max(o["y0"], d["y0"]) > 0]
                if dup:
                    o = dup[0]
                    if d["conf"] > o["conf"] and len(d["text"]) >= len(o["text"]):
                        out[out.index(o)] = d
                    continue
                out.append(d)
        return out


# ------------------------------------------------------------------------------------------------------- series
def classify_pixels(R):
    """Ink classes inside the plot box: list of (rgb, mask)."""
    x0, y0, x1, y1 = R.x0 + 1, R.y0 + 1, R.x1 - 1, R.y1 - 1
    sub = R.a[y0:y1 + 1, x0:x1 + 1]
    sat = R.sat[y0:y1 + 1, x0:x1 + 1]; val = R.val[y0:y1 + 1, x0:x1 + 1]
    chroma = R.chroma[y0:y1 + 1, x0:x1 + 1]
    colored = (sat > 0.28) & (chroma > 0.15)
    black = (val < 0.38) & (chroma <= 0.15)
    classes = []
    if colored.sum() > 30:
        px = sub[colored]
        hsv = np.array([colorsys.rgb_to_hsv(*(c / 255.0)) for c in px[:: max(1, len(px) // 20000)]])
        # hue histogram (circular) peaks
        hist, edges = np.histogram(hsv[:, 0], bins=72, range=(0, 1))
        hist = hist.astype(float)
        sm = np.convolve(np.concatenate([hist[-2:], hist, hist[:2]]), np.ones(3) / 3, "same")[2:-2]
        peaks = [i for i in range(72) if sm[i] >= sm[i - 1] and sm[i] >= sm[(i + 1) % 72] and sm[i] > 0.02 * sm.sum()]
        # merge close peaks
        merged = []
        for i in sorted(peaks, key=lambda i: -sm[i]):
            if all(min(abs(i - j), 72 - abs(i - j)) > 3 for j in merged):
                merged.append(i)
        allhsv = np.array([colorsys.rgb_to_hsv(*(c / 255.0)) for c in px])
        hue_full = np.zeros(colored.shape); hue_full[colored] = allhsv[:, 0]
        valf = np.zeros(colored.shape); valf[colored] = allhsv[:, 2]
        for i in merged:
            hc = (i + 0.5) / 72
            dh = np.minimum(np.abs(hue_full - hc), 1 - np.abs(hue_full - hc))
            m = colored & (dh < 0.045)
            # split by brightness if the hue hosts two clearly different values (e.g. dark vs light blue)
            vv = valf[m]
            if m.sum() < 25:
                continue
            groups = [m]
            if vv.size > 100:
                hist_v, e = np.histogram(vv, bins=20, range=(0, 1))
                pk = [k for k in range(1, 19) if hist_v[k] > hist_v[k - 1] and hist_v[k] >= hist_v[k + 1] and hist_v[k] > 0.12 * vv.size]
                if len(pk) >= 2 and (pk[-1] - pk[0]) >= 6:
                    cut = (e[pk[0]] + e[pk[-1] + 1]) / 2
                    groups = [m & (valf < cut), m & (valf >= cut)]
            for g in groups:
                if g.sum() >= 25:
                    sg = sat[g]
                    rgb = np.median(sub[g][sg >= np.percentile(sg, 60)], axis=0)  # core colour, not anti-aliased rim
                    classes.append((rgb, g))
    if black.sum() > 30:
        vb = val[black]
        classes.append((np.median(sub[black][vb <= np.percentile(vb, 50)], axis=0), black))
    return classes, (x0, y0)


def mask_regions(R, masks):
    m = np.zeros((R.y1 - R.y0 - 1, R.x1 - R.x0 - 1), bool)
    for (a, b, c, d) in masks:
        a, c = int(max(R.x0 + 1, a)), int(min(R.x1 - 1, c)); b, d = int(max(R.y0 + 1, b)), int(min(R.y1 - 1, d))
        if c >= a and d >= b:
            m[b - R.y0 - 1:d - R.y0, a - R.x0 - 1:c - R.x0] = True
    return m


def find_boxes(R):
    """Axis-aligned rectangles drawn inside the plot (legend frames, annotation boxes): [(x0,y0,x1,y1)]."""
    ink = (np.abs(R.a - R.bg).max(2) > 40) if R.bg.min() < 245 else (R.val < 0.9)
    boxes = []
    X0, Y0, X1, Y1 = R.x0 + 2, R.y0 + 2, R.x1 - 2, R.y1 - 2
    hs = []
    for y in range(Y0, Y1):
        for s, e in runs(ink[y, X0:X1]):
            if e - s >= 25:
                hs.append((y, s + X0, e + X0))
    for i, (ya, sa, ea) in enumerate(hs):
        for yb, sb, eb in hs:
            if yb - ya < 10 or abs(sa - sb) > 3 or abs(ea - eb) > 3:
                continue
            l, r = max(sa, sb), min(ea, eb)
            col_l = ink[ya:yb + 1, max(0, l - 1):l + 3].any(1).mean()
            col_r = ink[ya:yb + 1, r - 2:r + 2].any(1).mean()
            if col_l > 0.9 and col_r > 0.9:
                boxes.append((min(sa, sb), ya, max(ea, eb), yb))
                break
    # dedupe (thick borders give nested duplicates)
    out = []
    for b in sorted(boxes, key=lambda b: -(b[2] - b[0]) * (b[3] - b[1])):
        if not any(o[0] - 4 <= b[0] and o[1] - 4 <= b[1] and o[2] + 4 >= b[2] and o[3] + 4 >= b[3] for o in out):
            out.append(b)
    return out


def track_lines(mask, max_gap=12, dash_gap=30):
    """Column-wise run centres -> continuous tracks. Returns list of dict(xs, ys, half, gaps)."""
    h, w = mask.shape
    tracks, active = [], []
    for x in range(w):
        col = runs(mask[:, x])
        cents = [((s + e) / 2.0, (e - s + 1) / 2.0, s, e) for s, e in col]
        used = set()
        # match active tracks by predicted y
        for t in sorted(active, key=lambda t: -len(t["xs"])):
            if x - t["xs"][-1] > dash_gap:
                continue
            if len(t["ys"]) >= 2 and t["xs"][-1] - t["xs"][-2] <= 3:
                pred = t["ys"][-1] + (t["ys"][-1] - t["ys"][-2]) / max(1, t["xs"][-1] - t["xs"][-2]) * (x - t["xs"][-1])
            else:
                pred = t["ys"][-1]
            best, bd = None, None
            for k, (c, hw, s, e) in enumerate(cents):
                if k in used:
                    continue
                dist = 0 if s - 2 <= pred <= e + 2 else min(abs(pred - s), abs(pred - e))
                tol = 6 + 0.6 * (x - t["xs"][-1]) + 0.5 * abs(t["ys"][-1] - pred)
                if dist <= tol and (bd is None or dist < bd):
                    best, bd = k, dist
            if best is not None:
                c, hw, s, e = cents[best]
                used.add(best)
                # a tall run is a steep stroke crossing this column: its centre is the curve position, unless
                # another track also predicts into it (a same-colour crossing), then stay near the prediction
                if e - s > 8:
                    others = [o for o in active if o is not t and o["xs"][-1] >= x - 3 and s <= o["ys"][-1] <= e]
                    if others:
                        c = float(np.clip(pred, s, e))
                t["xs"].append(x); t["ys"].append(c); t["half"].append(hw)
        for k, (c, hw, s, e) in enumerate(cents):
            if k not in used:
                nt = dict(xs=[x], ys=[c], half=[hw])
                tracks.append(nt); active.append(nt)
        active = [t for t in active if x - t["xs"][-1] <= dash_gap]
    return tracks


def merge_tracks(tracks, min_len=8):
    """Join fragments end-to-start when the gap is short and the slope agrees (dashed lines, crossings)."""
    tr = [t for t in tracks if len(t["xs"]) >= 3]
    tr.sort(key=lambda t: t["xs"][0])
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(tr):
            best, bscore = None, None
            for j, b in enumerate(tr):
                if j == i or b["xs"][0] <= a["xs"][-1]:
                    continue
                gap = b["xs"][0] - a["xs"][-1]
                if gap > 40:
                    continue
                ka = (a["ys"][-1] - a["ys"][max(0, len(a["ys"]) - 6)]) / max(1, a["xs"][-1] - a["xs"][max(0, len(a["xs"]) - 6)])
                pred = a["ys"][-1] + ka * gap
                dy = abs(b["ys"][0] - pred)
                if dy > 5 + 0.4 * gap:
                    continue
                score = dy + 0.3 * gap
                if bscore is None or score < bscore:
                    best, bscore = j, score
            if best is not None:
                b = tr[best]
                # only merge if b's best predecessor is a too (avoid stealing)
                a["gaps"] = a.get("gaps", []) + [(a["xs"][-1], b["xs"][0])] + b.get("gaps", [])
                a["xs"] += b["xs"]; a["ys"] += b["ys"]; a["half"] += b["half"]
                tr.pop(best)
                changed = True
                break
    return [t for t in tr if len(t["xs"]) >= min_len]


def dilate(mask, r=1, disk=False):
    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if disk and dx * dx + dy * dy > r * r + 0.5:
                continue
            sh = np.zeros_like(mask)
            ys = slice(max(0, dy), mask.shape[0] + min(0, dy)); yd = slice(max(0, -dy), mask.shape[0] + min(0, -dy))
            xs = slice(max(0, dx), mask.shape[1] + min(0, dx)); xd = slice(max(0, -dx), mask.shape[1] + min(0, -dx))
            sh[yd, xd] = mask[ys, xs]
            out |= sh
    return out


def marker_components(mask):
    """Blobs of one colour; a 1-px dilation re-joins hollow markers cut by a crossing line."""
    comps = label_components(dilate(mask, 1))
    out = []
    for c in comps:
        sub = c["sub"] & mask[c["y0"]:c["y1"] + 1, c["x0"]:c["x1"] + 1]
        if sub.sum() < 6:
            continue
        ys, xs = np.nonzero(sub)
        c = dict(c, sub=sub, n=int(sub.sum()), y0=c["y0"] + int(ys.min()), y1=c["y0"] + int(ys.max()),
                 x0=c["x0"] + int(xs.min()), x1=c["x0"] + int(xs.max()))
        c["sub"] = sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        c["cx"] = (c["x0"] + c["x1"]) / 2.0; c["cy"] = (c["y0"] + c["y1"]) / 2.0
        out.append(c)
    return out


def classify_class(mask):
    """'markers' when the ink is many similar compact blobs, else 'line'."""
    comps = marker_components(mask)
    if len(comps) < 4:
        return eroded_markers(mask) or ("line", comps)
    sizes = np.array([max(c["x1"] - c["x0"], c["y1"] - c["y0"]) + 1 for c in comps])
    med = np.median(sizes)
    compact = [c for c in comps if 0.6 * med <= max(c["x1"] - c["x0"], c["y1"] - c["y0"]) + 1 <= 1.6 * med
               and 0.6 <= (c["x1"] - c["x0"] + 1) / (c["y1"] - c["y0"] + 1) <= 1.6]
    big = [c for c in comps if max(c["x1"] - c["x0"], c["y1"] - c["y0"]) + 1 > 4 * max(med, 6)]
    def elong(c):
        ys, xs = np.nonzero(c["sub"])
        if len(xs) < 4:
            return 1.0
        ev = np.linalg.eigvalsh(np.cov(np.vstack([xs, ys])) + 1e-6 * np.eye(2))
        return float(np.sqrt(ev[1] / max(ev[0], 1e-6)))
    if np.median([elong(c) for c in comps]) > 2.0:  # dashes: elongated along the path
        return "line", comps
    if med <= 6 and len(compact) >= 6:  # tiny dots packed along a path: a dotted line, not markers
        cx = np.array([c["cx"] for c in compact]); cy = np.array([c["cy"] for c in compact])
        nn = [np.sort(np.hypot(cx - a, cy - b))[1] for a, b in zip(cx, cy)]
        if np.median(nn) < 3.5 * med:
            return "line", comps
    if med <= 22 and len(compact) >= 0.6 * len(comps) and len(compact) >= 4 and not big:
        # markers cut by the plot frame (e.g. a point at x = 0): complete the centre from the visible part
        H, W = mask.shape
        for c in comps:
            if any(c is k for k in compact):
                continue
            w_, h_ = c["x1"] - c["x0"] + 1, c["y1"] - c["y0"] + 1
            if not (0.3 * med <= min(w_, h_) and max(w_, h_) <= 1.3 * med):
                continue
            c = dict(c)
            if c["x0"] <= 1 and w_ < 0.85 * med: c["cx"] = c["x1"] - (med - 1) / 2.0
            elif c["x1"] >= W - 2 and w_ < 0.85 * med: c["cx"] = c["x0"] + (med - 1) / 2.0
            elif c["y0"] <= 1 and h_ < 0.85 * med: c["cy"] = c["y1"] - (med - 1) / 2.0
            elif c["y1"] >= H - 2 and h_ < 0.85 * med: c["cy"] = c["y0"] + (med - 1) / 2.0
            else:
                continue
            c["partial"] = True
            compact.append(c)
        return "markers", compact
    if len(compact) >= 6 and big:
        return "markers+line", compact
    return eroded_markers(mask) or ("line", comps)


def eroded_markers(mask):
    """Filled markers joined by a same-colour line: erosion removes the thin line and keeps the marker cores."""
    for r in (2, 3):
        er = ~dilate(~mask, r)
        cores = [c for c in label_components(er) if c["n"] >= 3]
        if len(cores) >= 4:
            sz = np.array([max(c["x1"] - c["x0"], c["y1"] - c["y0"]) + 1 for c in cores]); md = np.median(sz)
            good = [c for c in cores if 0.5 * md <= max(c["x1"] - c["x0"], c["y1"] - c["y0"]) + 1 <= 1.8 * md]
            if len(good) >= 0.8 * len(cores) and md <= 16:
                out = []
                for c in good:
                    core = c["sub"]   # the eroded core keeps the marker's shape class and is free of the line
                    c = dict(c, x0=max(0, c["x0"] - r), x1=c["x1"] + r, y0=max(0, c["y0"] - r), y1=c["y1"] + r)
                    c["cx"] = (c["x0"] + c["x1"]) / 2.0; c["cy"] = (c["y0"] + c["y1"]) / 2.0
                    c["sub"] = mask[c["y0"]:c["y1"] + 1, c["x0"]:c["x1"] + 1]
                    c["shape_sub"] = core
                    out.append(c)
                return "markers+line", out
    return None


def marker_shape(c):
    sub = c.get("shape_sub", c["sub"]); h, w = sub.shape
    if "shape_sub" in c or (h >= 5 and w >= 5 and sub[h // 2 - 1:h // 2 + 2, w // 2 - 1:w // 2 + 2].mean() > 0.6):  # filled
        fill = sub.mean()
        widths = sub.sum(1)
        wpos = float(np.argmax(widths)) / max(1, h - 1)
        if fill > 0.88:
            return "s", False, fill
        if fill > 0.66:
            return "o", False, fill
        if wpos > 0.65:
            return "^", False, fill
        if wpos < 0.35:
            return "v", False, fill
        return "D", False, fill
    fill = sub.sum() / float(h * w)
    k = max(1, min(h, w) // 4)
    corners = sub[:k, :k].mean() + sub[:k, -k:].mean() + sub[-k:, :k].mean() + sub[-k:, -k:].mean()
    hollow = sub[h // 2 - 1:h // 2 + 2, w // 2 - 1:w // 2 + 2].mean() < 0.3 if h >= 5 and w >= 5 else False
    if corners / 4 > 0.5:
        shape = "s"
    elif sub[:k, w // 2 - 1:w // 2 + 2].mean() > 0.3 and sub[-k:, :k].mean() > 0.3 and sub[:k, :k].mean() < 0.3:
        shape = "^"
    elif sub[h // 2 - 1:h // 2 + 2, :k].mean() > 0.3 and sub[:k, :k].mean() < 0.2 and corners / 4 < 0.15 and fill < 0.55:
        shape = "D" if not hollow else "o"
    else:
        shape = "o"
    return shape, bool(hollow), fill


# ------------------------------------------------------------------------------------------------------- legend
def read_legend(R, words, classes, off):
    """Pair legend words with the swatch colour to their left. Returns (entries, legend_bbox)."""
    # rows by geometry (tesseract line ids differ between OCR passes)
    rows = []
    for w in sorted(words, key=lambda w: (w["y0"] + w["y1"]) / 2):
        cy = (w["y0"] + w["y1"]) / 2; hh = w["y1"] - w["y0"]
        if rows and abs(cy - rows[-1]["cy"]) < 0.45 * max(hh, rows[-1]["h"]):
            rows[-1]["ws"].append(w)
        else:
            rows.append(dict(cy=cy, h=hh, ws=[w]))
    entries = []
    textmask = [(w["x0"] - 1, w["y0"] - 1, w["x1"] + 1, w["y1"] + 1) for w in words]
    for row in rows:
        ws = sorted(row["ws"], key=lambda w: w["x0"])
        groups, cur = [], [ws[0]]
        for w in ws[1:]:
            if w["x0"] - cur[-1]["x1"] > 1.2 * max(8, (w["y1"] - w["y0"])):
                groups.append(cur); cur = [w]
            else:
                cur.append(w)
        groups.append(cur)
        for g in groups:
            text = " ".join(w["text"] for w in g)
            gx0 = g[0]["x0"]; gy0 = min(w["y0"] for w in g); gy1 = max(w["y1"] for w in g)
            cy = (gy0 + gy1) / 2.0; th = gy1 - gy0
            # swatch zone: left of the text, same row
            zx0 = int(max(R.x0 + 1, gx0 - 6 * th - 8)); zx1 = int(gx0 - 2)
            zy0 = int(cy - 0.8 * th); zy1 = int(cy + 0.8 * th)
            best = None
            for ci, (rgb, m) in enumerate(classes):
                ys, xs = np.nonzero(m)
                xs = xs + off[0]; ys = ys + off[1]
                sel = (xs >= zx0) & (xs <= zx1) & (ys >= zy0) & (ys <= zy1)
                for t in textmask:
                    sel &= ~((xs >= t[0]) & (xs <= t[2]) & (ys >= t[1]) & (ys <= t[3]))
                band = max(3, 0.4 * th)
                outer = (np.abs(ys - cy) > band + 1) & (np.abs(ys - cy) <= 0.75 * th + 4) & \
                    (xs >= zx0) & (xs <= zx1)
                sel &= np.abs(ys - cy) <= band                 # swatches sit on the text's centre line
                cols_out = set(xs[outer].tolist())
                # distinct columns with ink on the centre line and none just above/below (a crossing curve has)
                n = len([x for x in set(xs[sel].tolist()) if x not in cols_out]) if th > 0 else 0
                if n < 4:
                    n = len(set(xs[sel].tolist())) // 3       # weak fallback (markers taller than the band)
                if sel.any():  # a swatch stops on both sides; a curve passing behind the legend continues
                    L_, R_ = xs[sel].min(), xs[sel].max()
                    band_all = np.abs(ys - cy) <= band + 2
                    cont = band_all & (((xs >= L_ - 14) & (xs <= L_ - 3)) | ((xs >= R_ + 3) & (xs <= min(R_ + 14, gx0 - 3))))
                    if R_ < gx0 - 3 * th - 6:
                        n = n // 3   # too far from its text
                    if len(set(xs[cont].tolist())) >= 4:
                        n = n // 3
                if n >= 4 and int(sel.sum()) >= 6 and (best is None or n > best[1]):
                    sx = xs[sel]; sy = ys[sel]
                    best = (ci, n, (int(sx.min()), int(sy.min()), int(sx.max()), int(sy.max())))
            if best is not None:
                entries.append(dict(name=text, cls=best[0], swatch=best[2], text_box=(gx0, gy0, max(w["x1"] for w in g), gy1)))
    if len(entries) >= 3:   # a legend is a column of aligned entries; drop stray text that happened to sit on a curve
        mx = np.median([e["text_box"][0] for e in entries])
        entries = [e for e in entries if abs(e["text_box"][0] - mx) <= 15]
    elif len(entries) == 2 and abs(entries[0]["text_box"][0] - entries[1]["text_box"][0]) > 15:
        # keep the one whose swatch is a short horizontal mark (legend-like) — prefer the higher-confidence position: top/right
        entries = sorted(entries, key=lambda e: -(e["swatch"][2] - e["swatch"][0]) / max(1, e["swatch"][3] - e["swatch"][1] + 1))[:1]
    bbox = None
    if entries:
        xs0 = [min(e["swatch"][0], e["text_box"][0]) for e in entries]; xs1 = [e["text_box"][2] for e in entries]
        ys0 = [min(e["swatch"][1], e["text_box"][1]) for e in entries]; ys1 = [max(e["swatch"][3], e["text_box"][3]) for e in entries]
        bbox = (min(xs0) - 8, min(ys0) - 6, max(xs1) + 8, max(ys1) + 6)
    return entries, bbox


# --------------------------------------------------------------------------------------------------- main logic
def fill_marker_holes(R, series, classes, off, M, xcal):
    """Regularly spaced markers with a gap: look for the hidden/partial marker in its own colour and add it
    (flagged as estimated); report holes that stay empty."""
    for s in series:
        if s["kind"] != "markers" or len(s["px"]) < 5:
            continue
        pts = sorted(s["px"]); xs_ = np.array([p[0] for p in pts]); dx = np.median(np.diff(xs_))
        if not (dx > 3 and np.mean(np.abs(np.diff(xs_) - dx) < 0.25 * dx) > 0.7):
            continue
        holes = []
        for (a, ya), (b, yb) in zip(pts, pts[1:]):
            k = int(round((b - a) / dx))
            if k >= 2 and abs((b - a) - k * dx) < 0.3 * dx:
                holes += [(a + j * dx, ya + (yb - ya) * j / k) for j in range(1, k)]
        n_inner = len(holes)
        edge = []
        if xs_[0] - dx >= R.x0 - 0.45 * dx:
            edge.append((xs_[0] - dx, pts[0][1] - (pts[1][1] - pts[0][1])))
        if xs_[-1] + dx <= R.x1 + 0.45 * dx:
            edge.append((xs_[-1] + dx, pts[-1][1] + (pts[-1][1] - pts[-2][1])))
        edge_set = set(edge)
        holes += edge
        m = classes[s["cls"]][1] & ~M
        ms = s["msize_px"]; found, missing, covered = [], [], []
        for hx, hy in holes:
            x0 = int(hx - 0.45 * ms - off[0]); x1 = int(hx + 0.45 * ms - off[0]) + 1
            y0 = int(hy - 3 * ms - off[1]); y1 = int(hy + 3 * ms - off[1]) + 1
            x0, y0 = max(0, x0), max(0, y0); x1, y1 = min(m.shape[1], x1), min(m.shape[0], y1)
            sub = m[y0:y1, x0:x1] if x1 > x0 and y1 > y0 else np.zeros((0, 0), bool)
            if sub.sum() >= 5:
                ys, xs = np.nonzero(sub)
                # nearest pixel group to the prediction
                yy = ys + y0 + off[1]
                sel = np.abs(yy - hy) <= np.min(np.abs(yy - hy)) + ms
                ytop, ybot = yy[sel].min(), yy[sel].max()
                cy = (ytop + ybot) / 2.0 if (ybot - ytop + 1) >= 0.7 * ms else (ytop + ms / 2.0 if abs(ytop + ms / 2 - hy) < abs(ybot - ms / 2 - hy) else ybot - ms / 2.0)
                found.append((float(hx), float(cy)))
            else:
                # covered by another series' marker drawn on top: take that marker's position, flagged as estimated
                cover = [(o["name"], q) for o in series if o is not s and o["kind"] == "markers"
                         for q in o["px"] if abs(q[0] - hx) < 0.6 * ms
                         and abs(q[1] - hy) < (6 if (hx, hy) in edge_set else 2.5) * ms]
                if cover:
                    nm, q = min(cover, key=lambda t: abs(t[1][0] - hx) + abs(t[1][1] - hy))
                    covered.append((float(q[0]), float(q[1])))
                    s["notes"].append(f"marker at x = {float(R.to_val(xcal, q[0])):.4g} hidden under a '{nm}' marker; "
                                      "its position is taken from that marker (estimated)")
                elif (hx, hy) not in edge_set:   # past the ends the data may simply stop
                    missing.append(hx)
        if found or covered:
            s["px"] = sorted(s["px"] + found + covered)
            s.setdefault("estimated", []).extend(found + covered)
        if found:
            hv = ", ".join(f"{float(R.to_val(xcal, f[0])):.4g}" for f in found)
            s["notes"].append(f"{len(found)} partly hidden marker(s) completed from visible pixels at x = {hv} (lower confidence)")
        if missing:
            hv = ", ".join(f"{float(R.to_val(xcal, h)):.4g}" for h in missing)
            s["notes"].append(f"regular spacing predicts a marker near x = {hv}, but none is visible (hidden?)")
            R.flags.append(f"series '{s['name']}': expected marker(s) not visible near x = {hv}")


def extract(R):
    R.frame()
    R.log.append(f"image {R.W}x{R.H}; plot box x {R.x0}..{R.x1}, y {R.y0}..{R.y1}; spines {R.spines}")
    xcal = R.calibrate("x"); ycal = R.calibrate("y")
    titles = R.axis_titles()
    boxes = find_boxes(R)
    progress("frame, axes and titles done; reading in-plot text")
    words = R.text_boxes_in_plot()

    def add_words(regions, passes, strict=True):
        for reg in regions:
            reg = (max(R.x0 + 2, reg[0]), max(R.y0 + 2, reg[1]), min(R.x1 - 1, reg[2]), min(R.y1 - 1, reg[3]))
            if reg[2] - reg[0] < 8 or reg[3] - reg[1] < 8:
                continue
            for w in R.text_boxes_in_plot(reg, strict=strict, passes=passes):
                dup = [k for k in words if min(k["x1"], w["x1"]) - max(k["x0"], w["x0"]) > 0 and min(k["y1"], w["y1"]) - max(k["y0"], w["y0"]) > 0]
                if dup:
                    k = dup[0]
                    if w["conf"] > k["conf"] and len(w["text"]) >= len(k["text"]):
                        words[words.index(k)] = w
                    continue
                words.append(w)
    add_words([(b[0] + 1, b[1] + 1, b[2], b[3]) for b in boxes], ((3, 6), (4, 6), (3, 11)), strict=False)  # framed text
    classes, off = classify_pixels(R)
    entries, lbox = read_legend(R, words, classes, off)
    if len(entries) < len(classes):   # legend entries missing: OCR the plot in overlapping tiles
        tw, th = (R.x1 - R.x0) / 3.0, (R.y1 - R.y0) / 3.0
        add_words([(R.x0 + i * tw - 0.15 * tw, R.y0 + j * th - 0.15 * th, R.x0 + (i + 1) * tw + 0.15 * tw,
                    R.y0 + (j + 1) * th + 0.15 * th) for i in range(3) for j in range(3)], ((3, 6), (3, 11), (2, 11)))
        entries, lbox = read_legend(R, words, classes, off)
    if lbox:  # re-read a wider window around the legend: entries missed by the full-plot OCR
        lh = max(12, int(np.median([e["text_box"][3] - e["text_box"][1] for e in entries]) * 2.2))
        reg = (max(R.x0 + 2, lbox[0] - 4 * lh), max(R.y0 + 2, lbox[1] - 2 * lh), min(R.x1 - 1, lbox[2] + 2 * lh), min(R.y1 - 1, lbox[3] + 2 * lh))
        extra = R.text_boxes_in_plot(reg)
        known = [(w["x0"], w["y0"], w["x1"], w["y1"]) for w in words]
        for w in extra:
            if not any(min(k[2], w["x1"]) - max(k[0], w["x0"]) > 0 and min(k[3], w["y1"]) - max(k[1], w["y0"]) > 0 for k in known):
                w["line"] = ("L",) + tuple(w["line"]); words.append(w)
        entries, lbox = read_legend(R, words, classes, off)
    masks = list(R.ov.get("mask", []))
    legend_frame = None
    if lbox:
        # grow to the legend frame if one encloses it
        for b in boxes:
            if b[0] <= lbox[0] + 10 and b[1] <= lbox[1] + 10 and b[2] >= lbox[2] - 10 and b[3] >= lbox[3] - 10:
                legend_frame = b; break
        masks.append(tuple(legend_frame) if legend_frame else lbox)
    occl = []
    for b in boxes:
        if legend_frame and b == legend_frame:
            continue
        if lbox and b[0] <= lbox[0] + 10 and b[1] <= lbox[1] + 10 and b[2] >= lbox[2] - 10 and b[3] >= lbox[3] - 10:
            continue
        masks.append((b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2)); occl.append(b)
    legend_ids = {id(e) for e in entries}
    for w in words:  # annotation text not inside the legend
        inside_legend = lbox and lbox[0] <= w["x0"] and w["x1"] <= lbox[2] and lbox[1] <= w["y0"] and w["y1"] <= lbox[3]
        if not inside_legend:
            masks.append((w["x0"] - 3, w["y0"] - 3, w["x1"] + 3, w["y1"] + 3))
            if not any(b[0] <= w["x0"] and w["x1"] <= b[2] and b[1] <= w["y0"] and w["y1"] <= b[3] for b in occl):
                occl.append((int(w["x0"]), int(w["y0"]), int(w["x1"]), int(w["y1"])))
    if not entries:
        for b in boxes:
            inside = []
            for ci, (rgb, m) in enumerate(classes):
                ys, xs = np.nonzero(m); xs = xs + off[0]; ys = ys + off[1]
                sel = (xs > b[0]) & (xs < b[2]) & (ys > b[1]) & (ys < b[3])
                if sel.sum() >= 6:
                    inside.append((float(np.median(ys[sel])), hexcol(rgb)))
            if len(inside) >= 1:
                R.flags.append(f"box {tuple(int(v) for v in b)} holds colours {[c for _, c in sorted(inside)]} top to bottom "
                               "(probably the legend, names not read): name the series in that order from the source/task text")
    M = mask_regions(R, masks)
    series = []
    names_used = {}
    for ci, (rgb, m) in enumerate(classes):
        mm = m & ~M
        if mm.sum() < 20:
            continue
        kind, comps = classify_class(mm)
        leg = [e for e in entries if e["cls"] == ci]
        is_black = (max(rgb) - min(rgb)) < 60 and max(rgb) < 120
        base_name = leg[0]["name"] if leg else None
        if kind in ("markers", "markers+line"):
            pts = sorted(((c["cx"], c["cy"]) for c in comps), key=lambda p: p[0])
            shapes = [marker_shape(c) for c in comps]
            shp = max(set(s[0] for s in shapes), key=[s[0] for s in shapes].count)
            hollow = sum(s[1] for s in shapes) > len(shapes) / 2
            size = float(np.median([max(c["x1"] - c["x0"], c["y1"] - c["y0"]) + 1 for c in comps]))
            # flag merged/overlapping markers: unusually big blobs
            allc = marker_components(mm)
            merged = [c for c in allc if max(c["x1"] - c["x0"], c["y1"] - c["y0"]) + 1 > 1.6 * size and c["n"] < 400]
            series.append(dict(cls=ci, rgb=rgb, kind="markers", px=[(p[0] + off[0], p[1] + off[1]) for p in pts],
                               marker=shp, hollow=hollow, msize_px=size, name=base_name, legend=bool(leg),
                               notes=([f"{len(merged)} blob(s) larger than one marker (overlap?) near x px " +
                                       ", ".join(str(int(c['cx'] + off[0])) for c in merged)] if merged else [])))
            if kind == "markers":
                continue
            # remove marker pixels, keep the line part
            for c in comps:
                y0_, x0_ = max(0, c["y0"]), max(0, c["x0"])
                sh = c["sub"].shape
                mm[y0_:y0_ + sh[0], x0_:x0_ + sh[1]] &= ~c["sub"]
            mk_px = np.array(pts)
        else:
            mk_px = None
        tracks = merge_tracks(track_lines(mm))
        width = mm.shape[1]
        tracks = [t for t in tracks if (t["xs"][-1] - t["xs"][0]) >= max(15, 0.03 * width)]
        tracks.sort(key=lambda t: -(t["xs"][-1] - t["xs"][0]))
        if mk_px is not None and len(mk_px) >= 2:
            # a line that only joins the markers is drawing style, not data
            keep = []
            for t in tracks:
                yi = np.interp(t["xs"], mk_px[:, 0], mk_px[:, 1])
                if np.median(np.abs(np.array(t["ys"]) - yi)) < max(3.0, 0.5 * series[-1]["msize_px"]):
                    series[-1]["connected"] = True
                else:
                    keep.append(t)
            tracks = keep
        if len(leg) >= 2 and tracks:
            # several legend entries share this colour family: assign tracks by their core colour
            def core(pxs):
                cols = np.array([R.a[int(round(y)), int(round(x))] for x, y in pxs])
                return np.median(cols, axis=0)
            sw = []
            for e in leg:
                x0_, y0_, x1_, y1_ = e["swatch"]
                reg = R.a[y0_:y1_ + 1, x0_:x1_ + 1].reshape(-1, 3); sat_ = R.sat[y0_:y1_ + 1, x0_:x1_ + 1].reshape(-1)
                sw.append(np.median(reg[sat_ >= np.percentile(sat_, 70)], axis=0))
            groups = {}
            for t in tracks:
                c = core([(x + off[0], y + off[1]) for x, y in zip(t["xs"], t["ys"])])
                j = int(np.argmin([np.linalg.norm(c - q) for q in sw]))
                groups.setdefault(j, []).append(t)
            new_tracks = []
            for j, ts in groups.items():
                xs_, ys_, hf_ = [], [], []
                for t in ts:
                    xs_ += t["xs"]; ys_ += t["ys"]; hf_ += t["half"]
                o = np.argsort(xs_, kind="stable")
                new_tracks.append(dict(xs=[xs_[i] for i in o], ys=[ys_[i] for i in o], half=[hf_[i] for i in o],
                                       gaps=sum((t.get("gaps", []) for t in ts), []), entry=leg[j]["name"]))
            tracks = new_tracks
        for k, t in enumerate(tracks):
            if t.get("entry"):
                xs = np.array(t["xs"]) + off[0]; ys = np.array(t["ys"]) + off[1]
                series.append(dict(cls=ci, rgb=core(list(zip(xs, ys))), kind="line", px=list(zip(xs.tolist(), ys.tolist())),
                                   dashed=False, half=float(np.median(t["half"])), gaps=[], name=t["entry"], legend=True,
                                   notes=["separated from a similar colour by its core colour; check crossings"]))
                continue
            xs = np.array(t["xs"]) + off[0]; ys = np.array(t["ys"]) + off[1]
            gaps = t.get("gaps", [])
            dx_ = np.diff(t["xs"])
            inner = dx_[dx_ > 2]
            # dashed: many short, regular breaks along the track (occlusion gaps are few and long)
            dashed = len(inner) >= 4 and np.median(inner) < 25 and len(inner) >= 0.004 * (t["xs"][-1] - t["xs"][0])
            name = base_name if (base_name and len(tracks) == 1) else (
                f"{base_name} ({k + 1})" if base_name else None)
            series.append(dict(cls=ci, rgb=rgb, kind="line", px=list(zip(xs.tolist(), ys.tolist())), dashed=dashed,
                               half=float(np.median(t["half"])), gaps=[(g[0] + off[0], g[1] + off[0]) for g in gaps],
                               name=name, legend=bool(leg), notes=[]))
    if res_x := xcal:
        fill_marker_holes(R, series, classes, off, M, res_x)
    # names for unnamed series
    for i, s in enumerate(series):
        if s["name"] is None:
            s["name"] = f"{'black' if max(s['rgb']) < 120 and max(s['rgb']) - min(s['rgb']) < 60 else hexcol(s['rgb'])} {s['kind']} {i + 1}"
            s["unnamed"] = True
    # legend entries that found no series
    named = {s["name"] for s in series}
    for e in entries:
        if not any(s["name"].startswith(e["name"]) for s in series):
            R.flags.append(f"legend entry '{e['name']}' matched no extracted series")
    # line-style of legend swatches (dashed swatch has a gap)
    ov_names = R.ov.get("names", {})
    for s in series:
        if s["name"] in ov_names:
            s["name"] = ov_names[s["name"]]; s.pop("unnamed", None)
    drop = set(R.ov.get("drop", []))
    series = [s for s in series if s["name"] not in drop]
    mk = [m for m in series if m["kind"] == "markers" and not m.get("unnamed")]
    for s in series:
        if s.get("unnamed"):
            hint = ""
            if s["kind"] == "line" and mk:
                lx = np.array([p[0] for p in s["px"]]); ly = np.array([p[1] for p in s["px"]])
                dists = []
                for m in mk:
                    d = [abs(np.interp(px, lx, ly) - py) for px, py in m["px"] if lx.min() <= px <= lx.max()]
                    dists.append((np.median(d) if d else 1e9, m["name"]))
                dists.sort()
                if dists[0][0] < 4 and (len(dists) == 1 or dists[1][0] > 3 * dists[0][0] + 2):
                    hint = f" (it runs through the markers of '{dists[0][1]}', median {dists[0][0]:.1f}px: likely its fit/guide line)"
                    s["near"] = dists[0][1]
            R.flags.append(f"series '{s['name']}' has no legend entry{hint}: name it (overrides 'names') or keep and explain")
    # in-plot annotations (text outside the legend), kept for the redraw
    annots = []
    for b in occl:
        ws = [w for w in words if b[0] - 2 <= w["x0"] and w["x1"] <= b[2] + 2 and b[1] - 2 <= w["y0"] and w["y1"] <= b[3] + 2
              and not (lbox and lbox[0] <= w["x0"] and w["x1"] <= lbox[2] and lbox[1] <= w["y0"] and w["y1"] <= lbox[3])]
        if ws:
            ws.sort(key=lambda w: (round(w["y0"] / 8), w["x0"]))
            boxed = any(tuple(b) == tuple(bb) for bb in boxes)
            annots.append(dict(text=" ".join(w["text"] for w in ws), cx=(b[0] + b[2]) / 2.0, cy=(b[1] + b[3]) / 2.0, boxed=boxed))
    return dict(xcal=xcal, ycal=ycal, titles=titles, entries=entries, legend_box=lbox, legend_frame=legend_frame,
                occlusions=occl, series=series, annotations=annots)


# ------------------------------------------------------------------------------------------------------ outputs
def thin(points, nmax):
    if len(points) <= nmax:
        return points
    idx = np.unique(np.linspace(0, len(points) - 1, nmax).round().astype(int))
    return [points[i] for i in idx]


def to_data(R, res, nmax):
    xcal, ycal = res["xcal"], res["ycal"]
    rows = []
    for s in res["series"]:
        pts = s["px"]
        if s["kind"] == "line":
            # split at real gaps (occlusions) and thin each segment, keeping ends
            segs, cur = [], [pts[0]]
            occ = res.get("occlusions", [])
            def occluded(p, q):
                return any(b[0] - 3 <= q[0] and p[0] <= b[2] + 3 and b[1] - 3 <= min(p[1], q[1]) + 3 and
                           max(p[1], q[1]) - 3 <= b[3] + 3 for b in occ)
            for p, q in zip(pts, pts[1:]):
                gap = q[0] - p[0]
                if gap > 3 and occluded(p, q):
                    segs.append(cur); cur = [q]
                elif gap > (40 if s.get("dashed") else 15):
                    segs.append(cur); cur = [q]
                else:
                    cur.append(q)
            segs.append(cur)
            tot = sum(len(g) for g in segs)
            s["segments"] = len(segs)
            pts_out = []
            for si, g in enumerate(segs):
                n = max(2, int(round(nmax * len(g) / max(1, tot))))
                pts_out += [(p[0], p[1], si + 1) for p in thin(g, n)]
        else:
            pts_out = [(p[0], p[1], 1) for p in pts]
            s["segments"] = 1
        xv = R.to_val(xcal, [p[0] for p in pts_out]); yv = R.to_val(ycal, [p[1] for p in pts_out])
        s["data"] = [(float(a), float(b), int(p[2]), float(p[0]), float(p[1])) for a, b, p in zip(xv, yv, pts_out)]
        rows += [(s["name"],) + d for d in s["data"]]
    return rows


def sig(v, cal, px_unc):
    """Round to the precision the pixel scale supports."""
    if cal["scale"] == "log":
        return float(f"{v:.3g}")
    step = abs(cal["slope"]) * max(px_unc, 0.5)
    dec = max(0, int(-math.floor(math.log10(step))) + 1) if step > 0 else 4
    return round(v, min(dec, 8))


def parse_columns(task_text, data_name):
    """Column names requested for the data file, e.g. '列为 `series,x,y`' or 'columns: a, b, c'."""
    cands = re.findall(r"`([A-Za-z_][\w\-/()% ]*(?:\s*,\s*[A-Za-z_][\w\-/()% ]*){2,})`", task_text)
    near = [c for c in cands]
    if data_name:
        idx = task_text.find(data_name)
        if idx >= 0:
            after = [c for c in cands if task_text.find(c) >= idx]
            near = after or cands
    if near:
        return [c.strip() for c in near[0].split(",")]
    return None


def contract_files(case):
    oc = case.get("output_contract", {}) or {}
    files = {}
    for k, v in oc.items():
        val = v.get("value") if isinstance(v, dict) else v
        if isinstance(val, str) and "." in val:
            files[k] = val
    return files


SCRIPT_TMPL = r'''#!/usr/bin/env python3
"""Editable redraw of a digitized curve image. Edit STYLE or the CSV and rerun:  python3 {script_name}
Data: {data_name} (image-derived, approximate values)."""
import csv, os, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, {data_name!r})
COLS = {cols!r}           # series, x, y column names in the CSV
STYLE = {style}
AXES = {axes}
OUTPUTS = {outputs!r}

plt.rcParams["svg.fonttype"] = "none"   # keep SVG text as editable text
plt.rcParams["pdf.fonttype"] = 42

def load():
    data = {{}}
    with open(DATA, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                x = float(row[COLS[1]]); y = float(row[COLS[2]])
            except (ValueError, KeyError):
                continue
            seg = row.get("segment") or "1"
            data.setdefault(row[COLS[0]], []).append((x, y, seg))
    return data

def main():
    data = load()
    fig, ax = plt.subplots(figsize=AXES["figsize"], dpi=AXES["dpi"])
    for name, st in STYLE.items():
        pts = data.get(name, [])
        if not pts:
            continue
        gid = "series-" + "".join(ch if ch.isalnum() else "-" for ch in name)
        if st["kind"] == "markers":
            ax.plot([p[0] for p in pts], [p[1] for p in pts], linestyle=st.get("ls", "none"), color=st["color"], marker=st["marker"],
                    markersize=st["ms"], markerfacecolor="none" if st["hollow"] else st["color"],
                    markeredgecolor=st["color"], markeredgewidth=1.2, label=name if st["legend"] else None, gid=gid)
        else:
            first = True
            for seg in sorted(set(p[2] for p in pts), key=lambda s: int(s) if str(s).isdigit() else 0):
                sp = [p for p in pts if p[2] == seg]
                ax.plot([p[0] for p in sp], [p[1] for p in sp], color=st["color"], linestyle=st["ls"], linewidth=st["lw"],
                        label=name if (first and st["legend"]) else None, gid=gid)
                first = False
    ax.set_xscale(AXES["xscale"]); ax.set_yscale(AXES["yscale"])
    ax.set_xlim(*AXES["xlim"]); ax.set_ylim(*AXES["ylim"])
    if AXES.get("xticks"): ax.set_xticks(AXES["xticks"])
    if AXES.get("yticks"): ax.set_yticks(AXES["yticks"])
    ax.set_xlim(*AXES["xlim"]); ax.set_ylim(*AXES["ylim"])
    ax.set_xlabel(AXES["xlabel"]); ax.set_ylabel(AXES["ylabel"])
    if AXES.get("title"): ax.set_title(AXES["title"])
    if AXES.get("grid"): ax.grid(True, color="0.88", linewidth=0.6)
    for a in AXES.get("annotations", []):   # in-plot text read by OCR: check the wording
        ax.text(a["x"], a["y"], a["text"], ha="center", va="center", fontsize=9,
                bbox=dict(boxstyle="square", fc="white", ec="0.3") if a.get("boxed") else None)
    for side in ("top", "right"):
        ax.spines[side].set_visible(AXES["spines"].get(side, True))
    if any(st["legend"] for st in STYLE.values()):
        ax.legend(loc=AXES["legend_loc"], frameon=AXES.get("legend_frame", True))
    fig.tight_layout()
    for out in OUTPUTS:
        fig.savefig(os.path.join(HERE, out) if not os.path.isabs(out) else out, dpi=AXES["dpi"])
    print("wrote", ", ".join(OUTPUTS))

if __name__ == "__main__":
    main()
'''


def legend_loc(R, lbox):
    if not lbox:
        return "best"
    cx = (lbox[0] + lbox[2]) / 2; cy = (lbox[1] + lbox[3]) / 2
    fx = (cx - R.x0) / max(1, R.x1 - R.x0); fy = (cy - R.y0) / max(1, R.y1 - R.y0)
    v = "upper" if fy < 0.4 else ("lower" if fy > 0.6 else "center")
    h = "left" if fx < 0.4 else ("right" if fx > 0.6 else "center")
    if v == "center" and h == "center":
        return "center"
    return f"{v} {h}" if v != "center" else f"center {h}"


def grid_present(R):
    """Light gray full-length lines inside the plot at tick positions."""
    g = (R.val > 0.7) & (R.val < 0.96) & (R.sat < 0.1)
    rows = g[R.y0 + 2:R.y1 - 1, R.x0 + 2:R.x1 - 1]
    return bool((rows.mean(1) > 0.5).sum() >= 2 or (rows.mean(0) > 0.5).sum() >= 2)


def tickvals(cal):
    if cal["scale"] != "linear":
        return None
    return sorted(set([t for _, t in cal.get("major_ticks", [])] or [v for _, v in cal["pairs"]]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--image", default=None, help="input image (default: first image in the case)")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default=None, help="work dir for the record and overlay (default: /app/work or OUT/../work)")
    ap.add_argument("--overrides", default=None, help="JSON with fixes: xcal/ycal [[px,val],...], xscale/yscale, plot_box, "
                    "mask [[x0,y0,x1,y1],...], names {old:new}, drop [names], xlabel, ylabel, title, columns [..], max_points")
    a = ap.parse_args()
    case = {}
    case_dir = Path("/input")
    if a.case and Path(a.case).exists():
        case = json.loads(Path(a.case).read_text(encoding="utf-8")); case_dir = Path(a.case).parent
    ov = json.loads(Path(a.overrides).read_text()) if a.overrides else {}
    task_text = ""
    tf = case.get("task_file") or str(case_dir / "task.md")
    for cand in (tf, str(case_dir / Path(tf).name), str(case_dir / "task.md")):
        if cand and Path(cand).exists():
            task_text = Path(cand).read_text(encoding="utf-8", errors="replace"); break
    img = a.image
    if not img:
        files = [f.get("path") if isinstance(f, dict) else f for f in case.get("input_files", [])]
        files = [str(case_dir / Path(f).name) if not Path(f).exists() else f for f in files if f]
        imgs = [f for f in files if f.lower().endswith(IMG_EXT)]
        if not imgs:
            imgs = sorted(str(p) for p in case_dir.iterdir() if p.suffix.lower() in IMG_EXT)
        if not imgs:
            sys.exit("FATAL: no input image; pass --image")
        if len(imgs) > 1:
            print("NOTE: several images; using", imgs[0], "(run again with --image for the others)")
        img = imgs[0]
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    work = Path(a.work) if a.work else (Path("/app/work") if Path("/app/work").exists() else out.parent / "work")
    work.mkdir(parents=True, exist_ok=True)

    progress(f"reading {img}")
    R = Recover(img, ov)
    res = extract(R)
    progress("series extracted; writing outputs")
    if res["xcal"] is None or res["ycal"] is None:
        print("\n".join(R.log)); print("FLAGS:"); print("\n".join(" - " + f for f in R.flags))
        sys.exit(2)

    cf = contract_files(case)
    by_ext = {}
    for k, v in cf.items():
        by_ext.setdefault(Path(v).suffix.lower(), []).append((k, v))
    data_name = (by_ext.get(".csv") or [(None, "data.csv")])[0][1]
    cols = ov.get("columns") or parse_columns(task_text, data_name) or ["series", "x", "y"]
    nmax = int(ov.get("max_points", 200))
    rows = to_data(R, res, nmax)

    # uncertainty per axis (half pixel + half stroke), in data units at mid-axis
    def unc(cal, px_mid, halfw):
        a1 = R.to_val(cal, px_mid); a2 = R.to_val(cal, px_mid + 0.5 + halfw)
        return abs(float(a2 - a1))
    halfw = np.median([s.get("half", 1.0) for s in res["series"]]) if res["series"] else 1.0
    ux = unc(res["xcal"], (R.x0 + R.x1) / 2, 0); uy = unc(res["ycal"], (R.y0 + R.y1) / 2, halfw)
    # on log axes the resolution is a constant relative error
    rel = {ax: (10 ** (abs(c["slope"]) * (0.5 + hw)) - 1) for ax, c, hw in (("x", res["xcal"], 0), ("y", res["ycal"], halfw))
           if c["scale"] == "log"}
    res["rel_unc"] = rel

    # data file(s)
    extra_cols = ["segment", "x_px", "y_px", "quality"]
    est = {(float(p[0]), float(p[1])) for s in res["series"] for p in s.get("estimated", [])}
    with open(out / data_name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(cols[:3] + cols[3:] + extra_cols if len(cols) <= 3 else cols + extra_cols)
        for name, xv, yv, seg, xp, yp in rows:
            row = [name, sig(xv, res["xcal"], 0.5), sig(yv, res["ycal"], 0.5)]
            if len(cols) > 3:
                row += [""] * (len(cols) - 3)
            w.writerow(row + [seg, round(xp, 1), round(yp, 1), "estimated" if (xp, yp) in est else "ok"])
    for ext in (".xlsx",):
        for k, v in by_ext.get(ext, []):
            try:
                import openpyxl
                wb = openpyxl.Workbook(); ws = wb.active; ws.title = "data"; ws.append(cols[:3] + extra_cols)
                for name, xv, yv, seg, xp, yp in rows:
                    ws.append([name, xv, yv, seg, xp, yp])
                wb.save(out / v)
            except ImportError:
                R.flags.append("openpyxl missing: xlsx not written")
    for k, v in by_ext.get(".json", []):
        if k not in ("result",) and v != "result.json":
            (out / v).write_text(json.dumps({"series": {s["name"]: [[d[0], d[1]] for d in s["data"]] for s in res["series"]}},
                                            ensure_ascii=False, indent=1), encoding="utf-8")

    # style + replot script
    xc, yc = res["xcal"], res["ycal"]
    xlim = sorted(R.to_val(xc, [R.x0 - 0.5, R.x1 + 0.5]).tolist()); ylim = sorted(R.to_val(yc, [R.y1 + 0.5, R.y0 - 0.5]).tolist())
    def snap(lim, cal):
        ticks = sorted(set([v for _, v in cal["pairs"]] + [t for _, t in cal.get("major_ticks", [])]))
        outl = []
        for v in lim:
            near = min(ticks, key=lambda t: abs((math.log10(t) if cal["scale"] == "log" else t) -
                                                 (math.log10(v) if cal["scale"] == "log" else v)))
            span = abs(R.to_px(cal, near) - R.to_px(cal, v))
            if span <= 2.5:
                outl.append(near)
            elif cal["scale"] == "linear" and len(ticks) >= 2:
                q = abs(ticks[1] - ticks[0]) / 20.0   # round to 1/20 of the tick step
                outl.append(float(f"{round(v / q) * q:.6g}"))
            else:
                outl.append(float(f"{v:.3g}"))
        return outl
    xlim = snap(xlim, xc); ylim = snap(ylim, yc)
    style = {}
    for s in res["series"]:
        st = dict(kind=s["kind"], color=hexcol(s["rgb"]), legend=bool(s.get("legend")))
        if s["kind"] == "markers":
            st.update(marker=s["marker"], hollow=s["hollow"], ms=round(s["msize_px"] * 72 / 100 * 0.85, 1),
                      ls="-" if s.get("connected") else "none")
        else:
            st.update(ls="--" if s.get("dashed") else "-", lw=round(max(0.8, 2 * s["half"] * 72 / 100), 1))
        style[s["name"]] = st
    dpi = 100
    fmt_outputs = []
    script_name = None
    for ext in (".svg", ".png", ".pdf", ".jpg", ".tif", ".tiff", ".eps"):
        for k, v in by_ext.get(ext, []):
            fmt_outputs.append(v)
    for k, v in by_ext.get(".py", []):
        script_name = v
    if not fmt_outputs:
        fmt_outputs = ["redraw.svg", "redraw.png"]
    axes = dict(figsize=[round(R.W / dpi, 2), round(R.H / dpi, 2)], dpi=dpi, xscale=xc["scale"], yscale=yc["scale"],
                xlim=xlim, ylim=ylim, xticks=tickvals(xc), yticks=tickvals(yc),
                xlabel=res["titles"].get("xlabel", ""), ylabel=res["titles"].get("ylabel", ""),
                title=res["titles"].get("title", ""), grid=grid_present(R), spines=R.spines,
                legend_loc=legend_loc(R, res["legend_box"]), legend_frame=bool(res["legend_frame"]),
                annotations=[dict(text=a["text"], x=float(f"{float(R.to_val(xc, a['cx'])):.4g}"),
                                  y=float(f"{float(R.to_val(yc, a['cy'])):.4g}"), boxed=a["boxed"]) for a in res.get("annotations", [])])
    for k in ("xlabel", "ylabel", "title"):
        if not axes[k] and k != "title":
            R.flags.append(f"{k} not read by OCR: set it in overrides ('{k}') from the task text or source")
    script_txt = SCRIPT_TMPL.format(script_name=script_name or "replot.py", data_name=data_name, cols=cols[:3],
                                    style=json.dumps(style, indent=4, ensure_ascii=False).replace("true", "True").replace("false", "False"),
                                    axes=json.dumps(axes, ensure_ascii=False).replace("true", "True").replace("false", "False").replace("null", "None"),
                                    outputs=fmt_outputs)
    sp = (out / script_name) if script_name else (work / "replot.py")
    sp.write_text(script_txt, encoding="utf-8")
    if not script_name:  # the script expects the CSV next to it
        shutil.copy(out / data_name, work / data_name)
        script_txt2 = script_txt.replace("OUTPUTS = " + repr(fmt_outputs), "OUTPUTS = " + repr([str(out / o) for o in fmt_outputs]))
        sp.write_text(script_txt2, encoding="utf-8")
    r = subprocess.run([sys.executable, str(sp)], capture_output=True, text=True, cwd=str(sp.parent))
    if r.returncode != 0:
        R.flags.append("replot script failed: " + r.stderr.strip()[-400:])

    # verification: recovered points mapped back onto the source ink
    ver = verify(R, res)
    overlay(R, res, work / "overlay.png")

    # notes / report draft
    md_items = by_ext.get(".md", [])
    zh = has_cjk(task_text)
    notes_txt = notes(R, res, img, data_name, cols, ux, uy, ver, zh, sp, fmt_outputs)
    for k, v in md_items:
        (out / v).write_text(notes_txt, encoding="utf-8")
    (work / "notes_draft.md").write_text(notes_txt, encoding="utf-8")

    # record + result.json
    record = dict(image=str(img), image_size=[R.W, R.H], plot_box=[R.x0, R.y0, R.x1, R.y1], xcal=xc, ycal=yc,
                  titles=res["titles"], legend=[dict(name=e["name"], swatch=e["swatch"]) for e in res["entries"]],
                  occlusions=res["occlusions"], uncertainty=dict(x=ux, y=uy), verification=ver, flags=R.flags, log=R.log,
                  series=[dict(name=s["name"], kind=s["kind"], color=hexcol(s["rgb"]), n_points=len(s["data"]),
                               x_range=[min(d[0] for d in s["data"]), max(d[0] for d in s["data"])],
                               segments=s.get("segments", 1), dashed=s.get("dashed", False), notes=s.get("notes", []))
                          for s in res["series"]],
                  overrides=ov, command=" ".join([os.path.basename(sys.executable)] + sys.argv))
    (work / "recovery_record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    result = {"case_id": case.get("case_id", "")}
    for k, v in (case.get("output_contract") or {}).items():
        if isinstance(v, dict) and v.get("type") == "path":
            result[k] = v.get("value")
        elif k not in result:
            result[k] = v.get("value") if isinstance(v, dict) else v
    result.update({"status": "completed", "source_image": str(img), "x_axis": {"scale": xc["scale"], "range": xlim, "label": axes["xlabel"]},
                   "y_axis": {"scale": yc["scale"], "range": ylim, "label": axes["ylabel"]},
                   "series": [dict(name=s["name"], kind=s["kind"], points=len(s["data"]),
                                   x_range=[sig(min(d[0] for d in s["data"]), xc, 0.5), sig(max(d[0] for d in s["data"]), xc, 0.5)])
                              for s in res["series"]],
                   "digitization_uncertainty": {a: (f"±{res['rel_unc'][a]:.1%} (relative, log axis)" if a in res["rel_unc"] else float(f"{u:.2g}"))
                                                for a, u in (("x", ux), ("y", uy))},
                   "values_are_approximate": True,
                   "replot_command": f"python3 {sp.name}" if script_name else None,
                   "flags": R.flags})
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # report
    print("\n".join(R.log))
    for s in record["series"]:
        print(f"series '{s['name']}': {s['kind']}, {s['n_points']} pts, x {s['x_range'][0]:.4g}..{s['x_range'][1]:.4g}, "
              f"segments {s['segments']}{', dashed' if s['dashed'] else ''} {'; '.join(s['notes'])}")
    print(f"axes: x {xc['scale']} {xlim} '{axes['xlabel']}' | y {yc['scale']} {ylim} '{axes['ylabel']}' | legend at {axes['legend_loc']}")
    print(f"occlusions/text masked: {res['occlusions']}")
    print(f"verify: {ver['summary']}")
    print("wrote:", ", ".join(sorted(p.name for p in out.iterdir())), "| record:", work / "recovery_record.json")
    print("FLAGS:" if R.flags else "FLAGS: none")
    for f in R.flags:
        print(" -", f)


def verify(R, res):
    """Fraction of recovered points that land on ink of the series colour (within 2 px) in the source image."""
    out = {}
    lines = []
    for s in res["series"]:
        target = np.array(s["rgb"])
        dist = np.sqrt(((R.a - target) ** 2).sum(2))
        ink = dist < 70
        hit = 0
        pts = [(d[3], d[4]) for d in s["data"]]
        r = int(s.get("msize_px", 4) / 2 + 1) if s["kind"] == "markers" else 2
        for x, y in pts:
            xi, yi = int(round(x)), int(round(y))
            if ink[max(0, yi - r):yi + r + 1, max(0, xi - r):xi + r + 1].any():
                hit += 1
        # back-projection of the calibrated values (round trip)
        xb = R.to_px(res["xcal"], [d[0] for d in s["data"]]); yb = R.to_px(res["ycal"], [d[1] for d in s["data"]])
        rt = float(np.max(np.abs(np.array(xb) - [p[0] for p in pts])) + np.max(np.abs(np.array(yb) - [p[1] for p in pts])))
        out[s["name"]] = dict(on_ink=round(hit / max(1, len(pts)), 3), roundtrip_px=round(rt, 3))
        lines.append(f"{s['name']} {hit}/{len(pts)} on ink")
        if hit / max(1, len(pts)) < 0.9:
            R.flags.append(f"series '{s['name']}': only {hit}/{len(pts)} points on source ink; check colour split")
    out["summary"] = "; ".join(lines)
    return out


def overlay(R, res, path):
    try:
        from PIL import ImageDraw
        im = R.im.copy(); dr = ImageDraw.Draw(im)
        for s in res["series"]:
            for d in s["data"]:
                x, y = d[3], d[4]
                dr.ellipse((x - 2, y - 2, x + 2, y + 2), outline=(255, 0, 255))
        dr.rectangle((R.x0, R.y0, R.x1, R.y1), outline=(0, 200, 255))
        for b in res["occlusions"]:
            dr.rectangle(tuple(b), outline=(255, 140, 0))
        im.save(path)
    except Exception as e:  # pragma: no cover
        R.flags.append(f"overlay not written: {e}")


def notes(R, res, img, data_name, cols, ux, uy, ver, zh, script_path, figs):
    xc, yc = res["xcal"], res["ycal"]
    def calrow(c):
        return ", ".join(f"{p:.1f}px→{v:g}" for p, v in c["pairs"])
    ser = []
    for s in res["series"]:
        xs = [d[0] for d in s["data"]]
        ys = [d[1] for d in s["data"]]
        gap = ""
        if s.get("segments", 1) > 1:
            gap = (f"；{s['segments']} 段（中间断开处未插值）" if zh else f"; {s['segments']} segments (breaks not interpolated)")
        if s.get("dashed"):
            gap += ("；虚线，短间隙已连接" if zh else "; dashed line, dash gaps bridged")
        extra = ("；" if zh else "; ") + "; ".join(s["notes"]) if s.get("notes") else ""
        kind = {"line": "线" if zh else "line", "markers": "数据点" if zh else "markers"}[s["kind"]]
        ser.append(f"| {s['name']} | {kind} | {len(xs)} | {sig(min(xs), xc, .5):g} – {sig(max(xs), xc, .5):g} | "
                   f"{sig(min(ys), yc, .5):g} – {sig(max(ys), yc, .5):g} | {hexcol(s['rgb'])} | "
                   f"{ver.get(s['name'], {}).get('on_ink', 0):.0%}{gap}{extra} |")
    occ = res["occlusions"]
    if zh:
        L = [f"# 曲线数据恢复与重绘说明", "",
             f"所有数值均由图像 `{Path(img).name}`（{R.W}×{R.H} px）逐像素读取，为**近似值**，不是原始测量数据。", "",
             "## 坐标标定", "",
             f"- 绘图区（像素，原点左上）：x {R.x0}–{R.x1}，y {R.y0}–{R.y1}。",
             f"- 横轴：{xc['scale']} 坐标，{len(xc['pairs'])} 个主刻度（刻度线像素中心 ↔ 刻度标签数值，标签经 OCR 读取）：{calrow(xc)}；拟合最大残差 {xc['max_resid_px']:.2f} px。",
             f"- 纵轴：{yc['scale']} 坐标，{len(yc['pairs'])} 个主刻度：{calrow(yc)}；拟合最大残差 {yc['max_resid_px']:.2f} px。",
             f"- 轴标题：x = “{res['titles'].get('xlabel', '')}”，y = “{res['titles'].get('ylabel', '')}”。", "",
             "## 提取方法", "",
             "- 按颜色（色相/明度）把绘图区内的墨迹分成若干类；网格线（浅灰）、坐标轴、图例区域和图内文字框被排除。",
             "- 连续曲线：逐像素列取同色像素段的中心，按连续性跟踪成曲线；陡峭段取靠近预测位置的一端。数据点（标记）：取每个标记连通域的中心。",
             f"- 曲线按像素列均匀抽样（保留端点），每条至多约 200 点；表中附 `segment`、`x_px`、`y_px` 以便复核。",
             "", "## 各系列结果", "",
             "| 系列 | 类型 | 点数 | x 范围 | y 范围 | 颜色 | 落在原图墨迹上的比例 / 备注 |", "|---|---|---|---|---|---|---|"] + ser + [
             "", "## 精度估计", "",
             "- 读数分辨率约为半个像素加半个线宽：" + "，".join(
                 (f"{a} 约 ±{res['rel_unc'][a]:.1%}（对数轴，相对误差）" if a in res.get("rel_unc", {}) else f"{a} 约 ±{u:.2g}（数据单位）")
                 for a, u in (("x", ux), ("y", uy))) + "。",
             "- 这只是数字化误差，不包含原始实验误差；在曲线交叉、重叠或线条很陡的位置误差更大。", "",
             "## 遮挡、缺口与待确认", ""]
        L += [f"- 图内文字/框区域（像素 x0,y0,x1,y1）：{', '.join(str(tuple(int(v) for v in b)) for b in occ)}；其中的曲线段被遮挡，未插值补齐。" if occ else "- 未检测到遮挡曲线的文字框。"]
        L += [f"- {f}" for f in R.flags] or ["- 无自动检查告警。"]
        L += ["", "## 复现", "", f"- 数据：`{data_name}`；重绘脚本 `{script_path.name}`（读取 CSV，修改 STYLE/AXES 后重新运行即可得到 {', '.join(figs)}）。",
              ] + (["- SVG 中文字保持为可编辑文本，每个系列为独立的组（gid = series-名称）。"] if any(f.endswith(".svg") for f in figs) else [])
    else:
        L = ["# Curve data recovery and redraw notes", "",
             f"All values were read from the pixels of `{Path(img).name}` ({R.W}x{R.H} px). They are **approximate** image-derived values, not the original measurements.", "",
             "## Axis calibration", "",
             f"- Plot area (pixels, origin top-left): x {R.x0}-{R.x1}, y {R.y0}-{R.y1}.",
             f"- x axis: {xc['scale']}, {len(xc['pairs'])} major ticks (tick-mark pixel centre <-> OCR-read label): {calrow(xc)}; max fit residual {xc['max_resid_px']:.2f} px.",
             f"- y axis: {yc['scale']}, {len(yc['pairs'])} major ticks: {calrow(yc)}; max fit residual {yc['max_resid_px']:.2f} px.",
             f"- Axis titles: x = \"{res['titles'].get('xlabel', '')}\", y = \"{res['titles'].get('ylabel', '')}\".", "",
             "## Extraction", "",
             "- Ink inside the plot area was split into classes by colour (hue/brightness); light-gray grid, axes, the legend area and in-plot text boxes were excluded.",
             "- Lines: per pixel column the centre of each same-colour run, tracked by continuity; steep parts use the run end nearest the prediction. Markers: centroid of each marker blob.",
             "- Lines are sampled evenly in pixel x (ends kept), up to about 200 points each; `segment`, `x_px`, `y_px` columns allow re-checking.",
             "", "## Series", "",
             "| series | type | points | x range | y range | colour | points on source ink / notes |", "|---|---|---|---|---|---|---|"] + ser + [
             "", "## Uncertainty", "",
             "- Reading resolution is about half a pixel plus half the stroke width: " + ", ".join(
                 (f"{a} about ±{res['rel_unc'][a]:.1%} (log axis, relative)" if a in res.get("rel_unc", {}) else f"{a} about ±{u:.2g} (data units)")
                 for a, u in (("x", ux), ("y", uy))) + ".",
             "- This is digitization error only, not experimental error; it is larger where curves cross, overlap or are steep.", "",
             "## Occlusions, gaps and open points", ""]
        L += [f"- In-plot text/boxes (pixel x0,y0,x1,y1): {', '.join(str(tuple(int(v) for v in b)) for b in occ)}; curve parts under them are left as gaps, not interpolated." if occ else "- No text box covering a curve was detected."]
        L += [f"- {f}" for f in R.flags] or ["- No automatic check raised a flag."]
        L += ["", "## Reproduce", "", f"- Data: `{data_name}`; redraw script `{script_path.name}` (reads the CSV; edit STYLE/AXES and rerun to regenerate {', '.join(figs)}).",
              ] + (["- SVG text stays editable text; each series is its own group (gid = series-<name>)."] if any(f.endswith(".svg") for f in figs) else [])
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
