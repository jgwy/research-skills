"""Locate an axis rectangle and recover missing tick anchors from source pixels."""
import math, os, re, shutil, subprocess, sys, tempfile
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
        self.dark = (self.val < 0.78) & (self.chroma < 0.15)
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
        if not hrow or not vcol:
            raise ValueError("No axis spines or tinted panel; supply plot_box.")
        # Select the intersecting bottom/left pair: ticks can protrude past the
        # joint by a few pixels, and lettering outside the frame may span a page.
        horizontals=[r for r in hrow if r[0]>=max(16,.25*self.W)]
        verticals=[r for r in vcol if r[0]>=max(16,.22*self.H)]
        matches=[]
        for w,y,l,r in horizontals:
            for h,x,t,b in verticals:
                delta=abs(l-x)+abs(b-y)
                if abs(l-x)<=max(12,.035*w) and abs(b-y)<=max(12,.035*h):
                    matches.append((w*h/(1+delta*.025),y,x,r,t))
        if matches:
            _,y,x,right,top=max(matches)
            self.x0,self.y0,self.x1,self.y1=x,top,right,y
            self.axis_bottom_line=(y,y)
            self.axis_left_line=(x,x)
            self.spines={"left":True,"bottom":True,"right":False,"top":False}
            self.log.append("Calibrated rectangle from intersecting left and bottom spines")
            return
        hmax = max(h[0] for h in hrow); vmax = max(v[0] for v in vcol)
        hl = [h for h in hrow if h[0] > 0.6 * hmax and h[0] > 0.25 * self.W]
        vl = [v for v in vcol if v[0] > 0.6 * vmax and v[0] > 0.25 * self.H]
        if not hl or not vl:
            raise ValueError("No axis spines or tinted panel; supply plot_box.")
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
            for x in range(max(0,self.x0-2-gap0), min(self.W,self.x1+3+gap0)):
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
            for y in range(max(0,self.y0-2-gap0), min(self.H,self.y1+3+gap0)):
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

