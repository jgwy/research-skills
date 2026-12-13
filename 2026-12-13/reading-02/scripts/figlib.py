#!/usr/bin/env python3
"""figlib: pixel-level reading of one scientific figure for a text-only or vision-limited agent.

What it does (all deterministic, no network, no model calls):
  load_image      PNG/JPEG/TIFF via Pillow, or a pure-Python PNG decoder when Pillow is missing
  classify        chart vs photo/schematic vs composite, with the numeric evidence used
  find_frames     plot frames (x-axis/y-axis line pairs, optional right axis) = panels
  find_ticks      major/minor tick marks along every axis line, in pixels
  ocr_words       Tesseract words with pixel boxes (CLI), incl. rotated strips for vertical axis titles
  calibrate_axis  tick-label OCR -> pixel->value fit, linear vs log chosen by residual, outliers dropped
  trace_series    colour clustering + column-run tracking -> curves; connected components -> markers
  draw_overlay    PNG overlay of what was detected, so a human (or a vision model) can audit it

Every number this module emits carries its pixel location and a stated uncertainty. It never invents
a value that was not read from pixels or OCR; when a step fails it records why and moves on.
Dependencies: numpy (required); Pillow, scipy, tesseract CLI (optional, degrade gracefully).
"""
import json, math, os, re, shutil, struct, subprocess, tempfile, zlib

import numpy as np

try:
    from PIL import Image, ImageDraw
except Exception:  # pragma: no cover - exercised only on images without Pillow
    Image = None
    ImageDraw = None
try:
    from scipy import ndimage
except Exception:  # pragma: no cover
    ndimage = None

# ----------------------------------------------------------------------------- image IO

def _png_decode(path):
    """Minimal PNG decoder (8-bit, non-interlaced; gray, RGB, palette, gray+alpha, RGBA)."""
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    pos, idat, plte = 8, b"", None
    while pos < len(data):
        ln, typ = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + ln]
        if typ == b"IHDR":
            w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", chunk)
        elif typ == b"PLTE":
            plte = np.frombuffer(chunk, np.uint8).reshape(-1, 3)
        elif typ == b"IDAT":
            idat += chunk
        pos += 12 + ln
    if depth != 8 or inter:
        raise ValueError(f"PNG depth {depth} / interlace {inter} not supported by fallback decoder")
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(idat)
    stride = w * ch
    out = np.zeros((h, stride), np.uint8)
    prev = np.zeros(stride, np.int32)
    i = 0
    for y in range(h):
        f = raw[i]; line = np.frombuffer(raw, np.uint8, stride, i + 1).astype(np.int32); i += stride + 1
        if f == 0:
            cur = line
        elif f == 2:
            cur = (line + prev) & 255
        else:
            cur = np.zeros(stride, np.int32)
            for x in range(stride):
                a = cur[x - ch] if x >= ch else 0
                b = prev[x]
                c = prev[x - ch] if x >= ch else 0
                if f == 1:
                    p = a
                elif f == 3:
                    p = (a + b) >> 1
                else:
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    p = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                cur[x] = (line[x] + p) & 255
        out[y] = cur; prev = cur
    arr = out.reshape(h, w, ch)
    if ctype == 3:
        return plte[arr[:, :, 0]]
    if ch == 1:
        return np.repeat(arr, 3, axis=2)
    if ch == 2:
        return np.repeat(arr[:, :, :1], 3, axis=2)
    return arr[:, :, :3]


def load_image(path):
    """Return (rgb uint8 HxWx3, info dict). Alpha is composited on white."""
    info = {"path": path, "loader": None}
    if Image is not None:
        im = Image.open(path)
        info.update(format=im.format, mode=im.mode, dpi=im.info.get("dpi"))
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im)
        rgb = np.asarray(im.convert("RGB"), dtype=np.uint8)
        info["loader"] = "Pillow"
    else:
        rgb = _png_decode(path)
        info["loader"] = "fallback-png-decoder"
    info["height"], info["width"] = int(rgb.shape[0]), int(rgb.shape[1])
    return rgb, info


def save_png(arr, path):
    if Image is None:
        return False
    Image.fromarray(arr).save(path)
    return True

# ----------------------------------------------------------------------------- helpers

def luminance(rgb):
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]).astype(np.float32)


def chroma(rgb):
    r = rgb.astype(np.int16)
    return (r.max(axis=2) - r.min(axis=2)).astype(np.int16)


def runs_1d(v):
    """Start/end (exclusive) of True runs in a 1-D boolean array."""
    d = np.diff(np.concatenate([[0], v.astype(np.int8), [0]]))
    return np.flatnonzero(d == 1), np.flatnonzero(d == -1)


def group_consecutive(idx, gap=1):
    groups, cur = [], []
    for i in idx:
        if cur and i - cur[-1] > gap:
            groups.append(cur); cur = []
        cur.append(int(i))
    if cur:
        groups.append(cur)
    return groups

# ----------------------------------------------------------------------------- classification

def classify(rgb):
    """Chart vs photo/schematic. Charts are mostly flat white with few colours and long straight dark lines."""
    h, w, _ = rgb.shape
    lum = luminance(rgb)
    near_white = float((lum > 235).mean())
    q = (rgb // 32).reshape(-1, 3).astype(np.int32)
    codes = q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]
    hist = np.bincount(codes, minlength=512) / codes.size
    colours_used = int((hist > 0.001).sum())
    gy = np.abs(np.diff(lum, axis=0)); gx = np.abs(np.diff(lum, axis=1))
    weak_texture = float(((gy[:, :-1] > 4) & (gy[:, :-1] < 30)).mean() + ((gx[:-1] > 4) & (gx[:-1] < 30)).mean()) / 2
    # gradient-rich photo regions on a coarse grid
    cells, photo_cells = 0, 0
    cs = max(16, min(h, w) // 12)
    for y in range(0, h - cs + 1, cs):
        for x in range(0, w - cs + 1, cs):
            cell = lum[y:y + cs, x:x + cs]
            cells += 1
            if (cell < 235).mean() > 0.6 and cell.std() > 18 and len(np.unique((cell // 8).astype(np.int32))) > 14:
                photo_cells += 1
    photo_frac = photo_cells / max(cells, 1)
    return {
        "near_white_fraction": round(near_white, 3),
        "quantised_colours_used": colours_used,
        "weak_gradient_fraction": round(weak_texture, 3),
        "photo_like_cell_fraction": round(photo_frac, 3),
    }

# ----------------------------------------------------------------------------- frames, axes, ticks

def axis_mask(rgb, lum_max=110, chroma_max=70):
    return (luminance(rgb) < lum_max) & (chroma(rgb) < chroma_max)


def find_lines(mask, horizontal=True, min_frac=0.12, min_px=60):
    """Long straight runs. Returns list of dicts with pos (row/col centre), start, end, thickness."""
    m = mask if horizontal else mask.T
    n, length = m.shape
    thr = max(min_px, int(min_frac * length))
    cand = []
    for i in range(n):
        row = m[i]
        if row.sum() < thr:
            continue
        s, e = runs_1d(row)
        k = np.argmax(e - s)
        if e[k] - s[k] >= thr:
            cand.append((i, int(s[k]), int(e[k])))
    lines = []
    for g in group_consecutive([c[0] for c in cand], gap=1):
        rows = [c for c in cand if c[0] in g]
        lines.append({"pos": float(np.mean(g)), "start": min(r[1] for r in rows), "end": max(r[2] for r in rows),
                      "thickness": len(g)})
    return lines


# ----------------------------------------------------------------------------- OCR

NUM_RE = re.compile(r"^[\(\[]?[-−–]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?[\)\]]?$")


def tesseract_available():
    return shutil.which("tesseract") is not None


_RAPID = None


def _rapidocr():
    """Optional fallback OCR engine (rapidocr_onnxruntime ships its models; no network). None if not installed."""
    global _RAPID
    if _RAPID is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _RAPID = RapidOCR()
        except Exception:
            _RAPID = False
    return _RAPID or None


def ocr_engine_name():
    return "tesseract CLI" if tesseract_available() else ("rapidocr (fallback)" if _rapidocr() else "none")


def _ocr_rapid(img, x0, y0, scale):
    eng = _rapidocr()
    if not eng:
        return []
    try:
        res, _ = eng(img)
    except Exception:
        return []
    out = []
    for box, text, conf in res or []:
        xs = [p[0] for p in box]; ys = [p[1] for p in box]
        out.append({"text": str(text).strip(), "conf": float(conf) * 100, "left": min(xs) / scale + x0, "top": min(ys) / scale + y0,
                    "width": (max(xs) - min(xs)) / scale, "height": (max(ys) - min(ys)) / scale})
    return out


def ocr_words(rgb, psm=11, scale=2, region=None, whitelist=None):
    """Words with boxes in ORIGINAL image pixel coordinates (horizontal text only)."""
    if Image is None:
        return []
    x0, y0 = 0, 0
    img = rgb
    if region is not None:
        x0, y0, x1, y1 = [int(v) for v in region]
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(rgb.shape[1], x1), min(rgb.shape[0], y1)
        img = rgb[y0:y1, x0:x1]
    if img.size == 0:
        return []
    im = Image.fromarray(img)
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
    if not tesseract_available():
        return _ocr_rapid(np.asarray(im), x0, y0, scale)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "o.png"); im.save(p)
        try:
            cmd = ["tesseract", p, "stdout", "--psm", str(psm)]
            if whitelist:
                cmd += ["-c", "tessedit_char_whitelist=" + whitelist]
            out = subprocess.run(cmd + ["tsv"], capture_output=True, text=True, timeout=60).stdout
        except Exception:
            return []
    words = []
    for line in out.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 12 or not parts[11].strip():
            continue
        conf = float(parts[10])
        if conf < 0:
            continue
        l, t, w, h = [int(v) / scale for v in parts[6:10]]
        words.append({"text": parts[11].strip(), "conf": conf, "left": l + x0, "top": t + y0, "width": w, "height": h})
    return words


def ocr_rotated_strip(rgb, region):
    """OCR a vertical axis title. Returns the joined text of both 90 and 270 degree attempts, best first."""
    if not tesseract_available() or Image is None:
        return []
    x0, y0, x1, y1 = [int(max(0, v)) for v in region]
    sub = rgb[y0:y1, x0:x1]
    if sub.size == 0:
        return []
    cands = []
    for rot in (90, 270):
        im = Image.fromarray(sub).rotate(rot, expand=True)
        im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "o.png"); im.save(p)
            try:
                out = subprocess.run(["tesseract", p, "stdout", "--psm", "6"], capture_output=True, text=True,
                                     timeout=60).stdout
            except Exception:
                out = ""
        txt = " ".join(out.split())
        score = sum(ch.isalpha() for ch in txt) - 3 * sum(ch in "|_~" for ch in txt)
        cands.append({"rotation_ccw": rot, "text": txt, "score": score})
    cands.sort(key=lambda c: -c["score"])
    return cands


def parse_number(s):
    t = s.strip().replace("−", "-").replace("–", "-").strip("()[]")
    t = t.replace(",", ".") if t.count(",") == 1 and "." not in t else t.replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None

# ----------------------------------------------------------------------------- calibration

def _fit(px, val, log):
    y = np.log10(val) if log else np.asarray(val, float)
    A = np.vstack([np.ones_like(px), px]).T
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    pred = A @ coef
    span = (y.max() - y.min()) or 1.0
    resid = float(np.max(np.abs(pred - y)) / span)  # as fraction of the labelled range
    return coef, resid


def calibrate(pairs, allow_log=True, inlier_frac=0.01, only=None):
    """Robust pixel->value fit. pairs: [(px, value)]. Every pair of labels proposes a line (linear and, when all values
    are > 0, log10); the model with most inliers (residual < 1% of the labelled value range) wins, then is refit on its
    inliers. Rejected labels are reported as OCR outliers. Returns None if fewer than 2 usable labels."""
    pairs = sorted({(round(float(p), 1), float(v)) for p, v in pairs if v is not None})
    if len(pairs) < 2:
        return None
    best = None
    scales = (False, True) if allow_log and all(v > 0 for _, v in pairs) else (False,)
    if only == "log10":
        pairs = [(p, v) for p, v in pairs if v > 0]
        if len(pairs) < 2:
            return None
        scales = (True,)
    elif only == "linear":
        scales = (False,)
    for log in scales:
        P = np.array([p for p, _ in pairs]); V = np.array([v for _, v in pairs])
        Y = np.log10(V) if log else V
        span = (Y.max() - Y.min()) or 1.0
        for i in range(len(pairs)):
            for j in range(i + 1, len(pairs)):
                if P[i] == P[j] or Y[i] == Y[j]:
                    continue
                b_ = (Y[j] - Y[i]) / (P[j] - P[i]); a_ = Y[i] - b_ * P[i]
                # residual measured in pixels: tolerant to label-centre error, strict on misread values
                tol_px = 2.0 + inlier_frac * (P.max() - P.min())
                inl = np.abs((a_ + b_ * P - Y) / b_) <= tol_px
                if inl.sum() < 2:
                    continue
                Pi, Yi = P[inl], Y[inl]
                if len(set(Pi)) < 2:
                    continue
                order = np.argsort(Pi)
                if not (np.all(np.diff(Yi[order]) > 0) or np.all(np.diff(Yi[order]) < 0)):
                    continue
                coef, resid = _fit(Pi, V[inl], log)
                key = (int(inl.sum()), -resid)
                if best is None or key > best[0]:
                    best = (key, log, coef, resid, inl.copy())
    if best is None:
        return None
    _, log, coef, resid, inl = best
    used = [list(pairs[k]) for k in range(len(pairs)) if inl[k]]
    out = {"scale": "log10" if log else "linear", "a": float(coef[0]), "b": float(coef[1]),
           "max_residual_frac": round(float(resid), 4), "n_labels_used": int(inl.sum()),
           "dropped": [list(pairs[k]) for k in range(len(pairs)) if not inl[k]], "pairs_used": used}
    if out["n_labels_used"] < 3:
        out["warning"] = "only 2 labels: scale type and residual cannot be checked"
    return out


def px_to_value(cal, px):
    y = cal["a"] + cal["b"] * px
    return 10 ** y if cal["scale"] == "log10" else y


def value_per_px(cal, px):
    """Data units spanned by one pixel at position px (local resolution)."""
    return abs(px_to_value(cal, px + 0.5) - px_to_value(cal, px - 0.5))


def tick_spacing_profile(ticks):
    """Linear axes have uniform tick spacing; log axes repeat a shrinking pattern inside each decade."""
    pos = [t["px"] for t in ticks]
    if len(pos) < 4:
        return {"n": len(pos), "pattern": "too few ticks"}
    d = np.diff(pos)
    cv = float(np.std(d) / np.mean(d))
    return {"n": len(pos), "spacing_cv": round(cv, 3),
            "pattern": "uniform (linear-consistent)" if cv < 0.15 else "non-uniform (log or broken axis?)"}


# ----------------------------------------------------------------------------- series

def colour_clusters(rgb, frame, min_pixels=150, pad=4):
    """Distinct ink colours inside a panel: saturated colours by RGB-cube peaks (merged when < 70 apart),
    plus one 'dark' group for black/grey ink. Returns groups with a boolean mask in panel-crop coordinates."""
    x0, x1, y0, y1 = frame["x0"], frame["x1"], frame["y0"], frame["y1"]
    sub = rgb[y0 + pad:y1 - pad, x0 + pad:x1 - pad].astype(np.int16)
    if sub.size == 0:
        return []
    mx, mn = sub.max(axis=2), sub.min(axis=2)
    sat = mx - mn
    coloured = (sat > 70) | ((mx < 145) & (sat >= 26))  # dark chromatic line inks also form their own cluster
    groups = []
    if coloured.sum() >= min_pixels:
        px = sub[coloured]
        codes = (px[:, 0] // 32) * 64 + (px[:, 1] // 32) * 8 + (px[:, 2] // 32)
        hist = np.bincount(codes, minlength=512)
        centres = []
        for c in np.argsort(-hist):
            if hist[c] < max(20, min_pixels // 5):
                break
            sel = codes == c
            mean = px[sel].mean(axis=0)
            for cl in centres:
                if np.sqrt(((cl["mean"] - mean) ** 2).sum()) < 70:
                    cl["n"] += int(hist[c]); break
            else:
                centres.append({"mean": mean, "n": int(hist[c])})
        # anti-aliased edges are blends of a colour with white: fold them into the parent colour
        centres.sort(key=lambda c: -c["n"])
        kept = []
        for c in centres:
            for parent in kept:
                A = parent["mean"] - 255.0; B = c["mean"] - 255.0
                alpha = float((A @ B) / max(A @ A, 1e-9))
                if 0.15 < alpha < 0.95 and np.sqrt(((alpha * A - B) ** 2).sum()) < 30:
                    parent["n"] += c["n"]; break
                A2, B2 = parent["mean"], c["mean"]  # blend with black (dark anti-aliasing)
                beta = float((A2 @ B2) / max(A2 @ A2, 1e-9))
                if 0.3 < beta < 0.95 and np.sqrt(((beta * A2 - B2) ** 2).sum()) < 25:
                    parent["n"] += c["n"]; break
            else:
                kept.append(c)
        centres = [c for c in kept if c["n"] >= min_pixels]
        if centres:
            M = np.array([c["mean"] for c in centres])
            flat = sub.reshape(-1, 3).astype(float)
            d = ((flat[:, None, :] - M[None]) ** 2).sum(axis=2)
            near = d.argmin(axis=1).reshape(sat.shape)
            dmin = np.sqrt(d.min(axis=1)).reshape(sat.shape)
            for i, c in enumerate(centres):
                A = M[i] - 255.0
                fl = flat - 255.0
                alpha = np.clip((fl @ A) / max(A @ A, 1e-9), 0, 1.2)
                blend_d = np.sqrt(((fl - alpha[:, None] * A[None]) ** 2).sum(axis=1)).reshape(sat.shape)
                m = ((sat > 40) | ((mx < 145) & (sat >= 26))) & (near == i) & ((dmin < 80) | ((blend_d < 30) & (alpha.reshape(sat.shape) > 0.3)))
                if m.sum() >= min_pixels:
                    rgbm = [int(v) for v in sub[m].mean(axis=0)]
                    groups.append({"name": "rgb(%d,%d,%d)" % tuple(rgbm), "rgb_mean": rgbm, "pixels": int(m.sum()), "mask": m})
    dark = (mx < 90) & (sat < 26)
    if dark.sum() >= min_pixels:
        groups.append({"name": "dark", "rgb_mean": [int(v) for v in sub[dark].mean(axis=0)], "pixels": int(dark.sum()), "mask": dark})
    for gp in groups:
        gp["offset"] = (x0 + pad, y0 + pad)
    return groups


def track_runs(mask, max_jump=None, min_span_frac=0.12):
    """Column-wise runs -> continuous traces. Returns list of traces [(x, y_centre, run_len)]."""
    h, w = mask.shape
    traces, active = [], []
    jump = max_jump or max(6, h // 25)
    for x in range(w):
        s, e = runs_1d(mask[:, x])
        cents = [((a + b - 1) / 2.0, b - a) for a, b in zip(s, e) if b - a <= h // 3]
        new_active = []
        taken = set()
        for tr in active:
            if not cents:
                continue
            last_x, last_y, slope = tr["x"][-1], tr["y"][-1], tr.get("slope", 0.0)
            pred = last_y + slope * (x - last_x)
            j = int(np.argmin([abs(c[0] - pred) for c in cents]))
            if j not in taken and abs(cents[j][0] - pred) <= jump and x - last_x <= 8:
                taken.add(j)
                tr["x"].append(x); tr["y"].append(cents[j][0]); tr["t"].append(cents[j][1])
                if len(tr["x"]) >= 5:
                    tr["slope"] = (tr["y"][-1] - tr["y"][-5]) / max(1, tr["x"][-1] - tr["x"][-5])
                new_active.append(tr)
        for tr in active:
            if tr not in new_active and x - tr["x"][-1] <= 8:
                new_active.append(tr)
        for j, c in enumerate(cents):
            if j not in taken:
                tr = {"x": [x], "y": [c[0]], "t": [c[1]]}
                traces.append(tr); new_active.append(tr)
        active = new_active
    keep = [t for t in traces if (t["x"][-1] - t["x"][0]) >= min_span_frac * w and len(t["x"]) >= 10]
    return keep


def components(mask):
    if ndimage is None:
        return []
    lab, n = ndimage.label(mask)
    objs = ndimage.find_objects(lab)
    out = []
    for i, sl in enumerate(objs, 1):
        if sl is None:
            continue
        comp = lab[sl] == i
        area = int(comp.sum())
        hh, ww = comp.shape
        filled = ndimage.binary_fill_holes(comp)
        out.append({"y0": sl[0].start, "x0": sl[1].start, "h": hh, "w": ww, "area": area,
                    "filled_area": int(filled.sum()),
                    "cy": float(np.mean(np.nonzero(filled)[0]) + sl[0].start), "cx": float(np.mean(np.nonzero(filled)[1]) + sl[1].start)})
    return out


def marker_shape(c):
    fill = c["filled_area"] / max(1, c["w"] * c["h"])
    hollow = c["area"] < 0.6 * c["filled_area"]
    if hollow:
        return "open (hollow) marker, likely open circle/square"
    if fill > 0.88:
        return "filled square"
    if fill > 0.68:
        return "filled circle"
    if fill > 0.4:
        return "filled triangle/diamond"
    return "irregular (possible overlap of markers or text)"


def find_markers(mask, words_boxes, min_d=6, max_d=60):
    """Symbol-sized components. Blobs up to 3x the median single-symbol size are kept as 'merged' with an estimated
    symbol count (area / median single area), so overlapping symbols are counted instead of silently dropped."""
    comps = components(mask)
    singles, big = [], []
    for c in comps:
        if any(b[0] <= c["cx"] <= b[2] and b[1] <= c["cy"] <= b[3] for b in words_boxes):
            continue
        if min_d <= c["w"] <= max_d and min_d <= c["h"] <= max_d and 0.6 <= c["w"] / c["h"] <= 1.6:
            c["shape"] = marker_shape(c); singles.append(c)
        elif min_d <= min(c["w"], c["h"]) and max(c["w"], c["h"]) <= 3 * max_d and max(c["w"], c["h"]) / min(c["w"], c["h"]) <= 3:
            big.append(c)
    if singles:
        med = float(np.median([c["filled_area"] for c in singles]))
        medsz = float(np.median([max(c["w"], c["h"]) for c in singles]))
        for c in big:
            if max(c["w"], c["h"]) <= 3 * medsz and c["filled_area"] >= 1.3 * med:
                c["shape"] = f"merged symbols (~{max(2, round(c['filled_area'] / med))})"
                c["est_count"] = max(2, round(c["filled_area"] / med))
                singles.append(c)
    return singles


# ----------------------------------------------------------------------------- axes (axis-first design)

def ticks_along(mask, line, horizontal):
    """Short perpendicular marks on either side of a straight line. Returns (side, ticks)."""
    th = line["thickness"]
    L = max(12, min(45, int(0.03 * (mask.shape[0] if horizontal else mask.shape[1]))))
    pos, a, b = int(round(line["pos"])), int(line["start"]), int(line["end"])
    m = mask if horizontal else mask.T
    n = m.shape[0]
    half = th // 2 + 1
    sides = {"below/right": m[min(n, pos + half): min(n, pos + half + L), a:b + 1],
             "above/left": m[max(0, pos - half - L): max(0, pos - half), a:b + 1][::-1]}
    best = ("none", [])
    for side, band in sides.items():
        if band.shape[0] < 4:
            continue
        lengths = np.argmin(np.vstack([band, np.zeros((1, band.shape[1]), bool)]), axis=0)
        cols = np.flatnonzero(lengths >= 4)
        ticks = []
        for g in group_consecutive(cols):
            if len(g) > max(10, 3 * th):
                continue
            # a tick is short: the band must be empty a little further out (rejects curves/text touching the line)
            ticks.append({"px": float(np.mean(g)) + a, "len": int(lengths[g].max()), "width": len(g)})
        ticks = [t for t in ticks if t["len"] < L - 1 or len(ticks) < 3]
        if len(ticks) > len(best[1]):
            best = (side, ticks)
    side, ticks = best
    if ticks:
        lens = np.array([t["len"] for t in ticks])
        cut = (lens.max() + lens.min()) / 2 if lens.max() - lens.min() >= 3 else lens.min() - 1
        for t in ticks:
            t["major"] = bool(t["len"] > cut)
    return side, ticks


def find_axes(rgb):
    """Axis candidates = thin straight dark lines that carry >= 3 tick marks. Lines without ticks are 'borders'."""
    mask = axis_mask(rgb)
    h, w = mask.shape
    axes, borders = [], []
    for horizontal in (True, False):
        maxth = max(8, int(0.008 * (h if horizontal else w)))
        for ln in find_lines(mask, horizontal, min_frac=0.10, min_px=60):
            if ln["thickness"] > maxth:
                continue
            side, ticks = ticks_along(mask, ln, horizontal)
            rec = dict(ln, orient="h" if horizontal else "v", tick_side=side, ticks=ticks)
            if len(ticks) >= 3:
                d = np.diff([t["px"] for t in ticks])
                rec["tick_spacing_cv"] = round(float(np.std(d) / max(np.mean(d), 1e-9)), 3)
                axes.append(rec)
            else:
                borders.append(rec)
    return axes, borders, mask


def assemble_panels(axes, borders, shape):
    """Group axes into panels: each tick-bearing horizontal axis is an x axis; attach y (left) and y2 (right)."""
    h, w = shape[:2]
    H = [a for a in axes if a["orient"] == "h"]
    V = [a for a in axes if a["orient"] == "v"]
    Vall = V + [b for b in borders if b["orient"] == "v"]
    Hall = H + [b for b in borders if b["orient"] == "h"]
    panels, used_v = [], set()
    # corner tolerance: markers or thick curves at the origin can hide the last few px of an axis line
    ctol = max(8, int(0.02 * min(h, w)))
    tol = lambda a, b: max(ctol, 3 * (a["thickness"] + b["thickness"]))
    for x in sorted(H, key=lambda a: a["pos"]):
        p = {"x": x, "y": None, "y2": None}
        for v in Vall:
            if abs(v["pos"] - x["start"]) <= tol(v, x) and x["pos"] - tol(v, x) <= v["end"] <= x["pos"] + tol(v, x) + 40:
                if p["y"] is None or (v in V and p["y"] not in V):
                    p["y"] = v
            if abs(v["pos"] - x["end"]) <= tol(v, x) and x["pos"] - tol(v, x) <= v["end"] <= x["pos"] + tol(v, x) + 40:
                if p["y2"] is None or (v in V and p["y2"] not in V):
                    p["y2"] = v
        panels.append(p)
    # tick-bearing vertical axes not yet used (e.g. bar charts with a tick-less categorical x axis)
    for v in V:
        if any(p["y"] is v or p["y2"] is v for p in panels):
            continue
        base = [hh for hh in Hall if abs(hh["start"] - v["pos"]) <= tol(v, hh) and abs(hh["pos"] - v["end"]) <= tol(v, hh) + 40]
        panels.append({"x": base[0] if base else None, "y": v, "y2": None})
    out = []
    for p in panels:
        x, y, y2 = p["x"], p["y"], p["y2"]
        x0 = (y["pos"] if y else x["start"]) if (x or y) else 0
        x1 = x["end"] if x else (y2["pos"] if y2 else w - 1)
        y1 = x["pos"] if x else y["end"]
        if y:
            y0 = y["start"]
        else:  # x-only panel (e.g. spectra): extend up to the axis above it, or the image top
            above = [q["x"]["pos"] for q in panels if q is not p and q["x"] and q["x"]["pos"] < y1 - 20
                     and not (q["x"]["end"] < x0 or q["x"]["start"] > x1)]
            y0 = int(max(above) + 0.06 * h) if above else 0
        rec = {"x0": int(round(x0)), "x1": int(round(x1)), "y0": int(round(y0)), "y1": int(round(y1)),
               "axis_lines": {k: ({"pos": v["pos"], "start": v["start"], "end": v["end"], "thickness": v["thickness"],
                                   "tick_side": v.get("tick_side"), "has_ticks": v in axes} if v else None)
                              for k, v in (("x", x), ("y", y), ("y2", y2))},
               "_ticks": {k: (v["ticks"] if v and v in axes else []) for k, v in (("x", x), ("y", y), ("y2", y2))},
               "x_only": y is None and y2 is None}
        top = [b for b in Hall if abs(b["pos"] - rec["y0"]) <= 8 and abs(b["start"] - rec["x0"]) <= 12]
        rec["boxed"] = bool(top)
        out.append(rec)
    # drop candidates that are really curves or tick-bearing top borders inside a panel that has a left y axis
    strong = [r for r in out if r["axis_lines"]["y"] is not None]
    def inside(r, q):
        xa = r["axis_lines"]["x"]
        if xa is None or r is q:
            return False
        ov = min(xa["end"], q["x1"]) - max(xa["start"], q["x0"])
        return ov > 0.3 * (xa["end"] - xa["start"]) and q["y0"] - 12 <= xa["pos"] <= q["y1"] - 6
    out = [r for r in out if r in strong or not any(inside(r, q) for q in strong)]
    # de-duplicate
    ded = []
    for r in out:
        if not any(abs(r["x0"] - q["x0"]) < 12 and abs(r["y1"] - q["y1"]) < 12 for q in ded):
            ded.append(r)
    ded.sort(key=lambda r: (r["y0"] // 60, r["x0"]))
    for i, r in enumerate(ded, 1):
        r["panel_id"] = f"P{i}"
    return ded


def ocr_tick_labels(rgb, panel, which, label_h_guess=None):
    """OCR the strip next to one axis with a numeric whitelist. Returns numeric words in image coordinates."""
    h, w, _ = rgb.shape
    al = panel["axis_lines"][which]
    if al is None:
        return [], None
    th = al["thickness"]
    if which == "x":
        band = int(min(0.09 * h, 200))
        region = (al["start"] - 60, al["pos"] + th, al["end"] + 60, al["pos"] + th + band)
    elif which == "y":
        band = int(min(0.22 * w, 360))
        region = (al["pos"] - band, al["start"] - 30, al["pos"] - th, al["end"] + 30)
    else:
        band = int(min(0.22 * w, 360))
        region = (al["pos"] + th, al["start"] - 30, al["pos"] + band, al["end"] + 30)
    words = []
    for psm in (11, 6):
        raw = ocr_words(rgb, psm=psm, scale=3 if max(h, w) < 1500 else 2, region=region)
        p10 = decode_pow10(raw, which)
        if len(p10) >= 3 and len(p10) >= len(words):
            words = p10
            continue
        ws = raw
        ws = merge_split_numbers([dict(x, text=x["text"].strip("-\u2014\u2013|")) for x in ws if x["text"].strip("-\u2014\u2013|")])
        ws = [x for x in ws if parse_number(x["text"]) is not None]
        if len(ws) > len(words):
            words = ws
    return words, region


EXP_MAP = {"°": "0", "o": "0", "O": "0", "!": "1", "l": "1", "I": "1", "|": "1", "i": "1", "?": None}


def decode_pow10(words, which):
    """Tick labels written as 10^n lose the superscript in OCR ('103', '10°', '10!', '10-1'). If >= 3 words start with
    '10' and are evenly spaced along the axis, they are decades: exponents are assigned by position (values grow up /
    right), anchored on the exponents that OCR read cleanly. Returns words with 'value' = 10**n, or [] if not decades."""
    cand = []
    for wd in words:
        t = wd["text"].strip().rstrip("-:.,")
        m = re.fullmatch(r"10([-\u2212\u2013]?)(.{1,2})", t)
        if not m:
            continue
        suf = "".join(EXP_MAP.get(ch, ch) if ch in EXP_MAP else ch for ch in m.group(2) if EXP_MAP.get(ch, "x") is not None)
        e = None
        if re.fullmatch(r"\d{1,2}", suf or "x"):
            e = -int(suf) if m.group(1) else int(suf)
        pos = wd["top"] + wd["height"] / 2 if which != "x" else wd["left"] + wd["width"] / 2
        cand.append((pos, e, wd))
    if len(cand) < 3:
        return []
    cand.sort(key=lambda c: c[0])
    d = np.diff([c[0] for c in cand])
    if np.mean(d) <= 0 or np.std(d) / np.mean(d) > 0.15:
        return []
    step = -1 if which != "x" else 1  # image y grows downward: decades decrease going down
    votes = {}
    for k, (_, e, _) in enumerate(cand):
        if e is not None:
            votes[e - step * k] = votes.get(e - step * k, 0) + 1
    if not votes:
        return []
    base, nv = max(votes.items(), key=lambda kv: kv[1])
    if nv < 2:
        return []
    out = []
    for k, (_, e, wd) in enumerate(cand):
        ex = base + step * k
        out.append(dict(wd, text=f"10^{ex}", value=10.0 ** ex, ocr_raw=wd["text"], pow10=True))
    return out


def merge_split_numbers(words):
    """OCR sometimes splits '1250' into '125' + '0': join numeric fragments on one row with a gap < 0.6 x height."""
    if not words:
        return []
    mh = max(1.0, float(np.median([w["height"] for w in words])))
    ws = sorted(words, key=lambda w: (round((w["top"] + w["height"] / 2) / (1.5 * mh)), w["left"]))
    out = []
    for w in ws:
        if out:
            p = out[-1]
            same_row = abs((p["top"] + p["height"] / 2) - (w["top"] + w["height"] / 2)) < 0.5 * max(p["height"], w["height"])
            gap = w["left"] - (p["left"] + p["width"])
            if same_row and 0 <= gap < 0.6 * max(p["height"], w["height"]) and re.fullmatch(r"[\d.]+", p["text"] + w["text"]) \
                    and parse_number(p["text"]) is not None and parse_number(w["text"]) is not None:
                p.update(text=p["text"] + w["text"], width=w["left"] + w["width"] - p["left"], conf=min(p["conf"], w["conf"]))
                continue
        out.append(dict(w))
    return out


def assign_labels(words, ticks, which, axis_line):
    """Pair numeric words with tick positions. For x labels the nearest row to the axis is used."""
    if not words:
        return []
    if which == "x":
        top = min(wd["top"] for wd in words)
        hgt = np.median([wd["height"] for wd in words])
        row = [wd for wd in words if wd["top"] <= top + 0.8 * hgt]
        centres = [(wd["left"] + wd["width"] / 2, wd) for wd in row]
    else:
        # nearest column of labels to the axis line
        if which == "y":
            edge = max(wd["left"] + wd["width"] for wd in words)
            col = [wd for wd in words if wd["left"] + wd["width"] >= edge - 2.5 * np.median([x["height"] for x in words])]
        else:
            edge = min(wd["left"] for wd in words)
            col = [wd for wd in words if wd["left"] <= edge + 2.5 * np.median([x["height"] for x in words])]
        centres = [(wd["top"] + wd["height"] / 2, wd) for wd in col]
    majors = [t for t in ticks if t.get("major")]
    tpx = [t["px"] for t in (majors if len(majors) >= 2 else ticks)]
    spacing = float(np.median(np.diff(sorted(tpx)))) if len(tpx) >= 2 else 50.0
    out = []
    for c, wd in centres:
        snap = None
        if tpx:
            j = int(np.argmin([abs(t - c) for t in tpx]))
            if abs(tpx[j] - c) <= max(0.35 * spacing, 4):
                snap = tpx[j]
        out.append({"px": float(snap if snap is not None else c), "label_centre_px": round(float(c), 1),
                    "value": wd["value"] if "value" in wd else parse_number(wd["text"]), "ocr_raw": wd.get("ocr_raw"), "text": wd["text"], "ocr_conf": wd["conf"],
                    "snapped_to_tick": snap is not None,
                    "box": [round(wd["left"]), round(wd["top"]), round(wd["left"] + wd["width"]), round(wd["top"] + wd["height"])]})
    out.sort(key=lambda o: o["px"])
    return out


def decide_scale(pairs, ticks):
    """Linear vs log10 from (a) label fit residuals and (b) the minor-tick pattern.
    Log axes put minor ticks at 2..9 x 10^k: predicted tick values have near-integer mantissas and spacing shrinks
    inside each decade; linear axes have uniform spacing."""
    ev = {}
    lin = calibrate(pairs, only="linear")
    logc = calibrate(pairs, only="log10") if sum(v > 0 for _, v in pairs) >= 2 else None
    tpx = sorted(t["px"] for t in ticks)
    if len(tpx) >= 4:
        d = np.diff(tpx)
        ev["all_tick_spacing_cv"] = round(float(np.std(d) / np.mean(d)), 3)
    if logc and len(tpx) >= 4:
        vals = [px_to_value(logc, t) for t in tpx]
        mant = [v / 10 ** math.floor(math.log10(v)) for v in vals if v > 0]
        ev["log_minor_mantissa_hit_rate"] = round(float(np.mean([abs(m - round(m)) < 0.15 for m in mant])), 2)
    choice, why = None, []
    if lin and logc and logc["n_labels_used"] != lin["n_labels_used"] and max(logc["n_labels_used"], lin["n_labels_used"]) >= 3:
        if logc["n_labels_used"] > lin["n_labels_used"]:
            choice = "log10"; why.append(f"{logc['n_labels_used']} tick labels fit log10 vs {lin['n_labels_used']} fit linear")
        else:
            choice = "linear"; why.append(f"{lin['n_labels_used']} tick labels fit linear vs {logc['n_labels_used']} fit log10")
    if choice is None and lin and logc and len(pairs) >= 3:
        if logc["max_residual_frac"] + 0.005 < lin["max_residual_frac"]:
            choice = "log10"; why.append(f"label fit residual log {logc['max_residual_frac']:.3f} < linear {lin['max_residual_frac']:.3f}")
        elif lin["max_residual_frac"] + 0.005 < logc["max_residual_frac"]:
            choice = "linear"; why.append(f"label fit residual linear {lin['max_residual_frac']:.3f} < log {logc['max_residual_frac']:.3f}")
    if choice is None and "all_tick_spacing_cv" in ev:
        if ev["all_tick_spacing_cv"] < 0.12:
            choice = "linear"; why.append(f"uniform tick spacing (cv {ev['all_tick_spacing_cv']})")
        elif logc and ev.get("log_minor_mantissa_hit_rate", 0) >= 0.7:
            choice = "log10"; why.append(f"non-uniform ticks at 2..9 x 10^k (mantissa hit rate {ev['log_minor_mantissa_hit_rate']})")
    if choice is None:
        choice = "linear" if lin else None
        why.append("default linear: too little evidence to test for log; verify")
    cal = logc if choice == "log10" else lin
    if cal:
        cal = dict(cal); cal["scale_decision"] = "; ".join(why); cal["scale_evidence"] = ev
        if cal["n_labels_used"] < 3:
            cal["warning"] = "calibrated from 2 labels only: residual cannot be checked"
    return cal


def merge_traces(traces, max_gap=60, max_dy=14):
    """Join fragments of one curve that tracking split (crossings, text gaps). Greedy, left to right."""
    ts = sorted(traces, key=lambda t: t["x"][0])
    merged = []
    for t in ts:
        best, bd = None, None
        for m in merged:
            gap = t["x"][0] - m["x"][-1]
            if -3 <= gap <= max_gap:
                k = min(8, len(m["x"]) - 1)
                slope = (m["y"][-1] - m["y"][-1 - k]) / max(1, m["x"][-1] - m["x"][-1 - k]) if k > 0 else 0
                dy = abs(t["y"][0] - (m["y"][-1] + slope * max(gap, 0)))
                if dy <= max_dy and (bd is None or dy < bd):
                    best, bd = m, dy
        if best is not None:
            keep = [i for i, x in enumerate(t["x"]) if x > best["x"][-1]]
            for key in ("x", "y", "t"):
                best[key] += [t[key][i] for i in keep]
            best["merged_fragments"] = best.get("merged_fragments", 1) + 1
        else:
            merged.append({"x": list(t["x"]), "y": list(t["y"]), "t": list(t["t"])})
    return merged


def text_lines(words):
    """Group OCR words into lines: same centre line (within 0.6 x height), then split on gaps > 2.5 x height."""
    rows = []
    for w in sorted(words, key=lambda w: w["top"] + w["height"] / 2):
        cy = w["top"] + w["height"] / 2
        for r in rows:
            if abs(r["cy"] - cy) < 0.6 * max(r["h"], w["height"]):
                r["ws"].append(w); break
        else:
            rows.append({"cy": cy, "h": w["height"], "ws": [w]})
    lines = []
    for r in rows:
        cur = None
        for w in sorted(r["ws"], key=lambda w: w["left"]):
            if cur and w["left"] - cur["right"] < 2.5 * max(cur["h"], w["height"]):
                cur["words"].append(w); cur["right"] = w["left"] + w["width"]; cur["text"] += " " + w["text"]
            else:
                cur = {"words": [w], "left": w["left"], "right": w["left"] + w["width"], "cy": r["cy"], "h": w["height"],
                       "top": w["top"], "text": w["text"]}
                lines.append(cur)
    return lines


def legend_entries(rgb, lines, groups):
    """A legend entry = a short coloured swatch (line or symbol) immediately left of a text line.
    groups: [{'name','rgb_mean'}]; returns [{'label','colour_group','swatch_px'}]."""
    if not groups:
        return []
    out = []
    means = np.array([g["rgb_mean"] for g in groups], float)
    for ln in lines:
        label = ln["text"].strip().lstrip("-\u2014\u2013_=~ ").strip()
        if not label or all(parse_number(t) is not None for t in label.split()):
            continue
        h = max(8, ln["h"])
        x0, x1 = int(max(0, ln["left"] - 6 * h)), int(max(0, ln["left"] - 1))
        if re.match(r"^[-\u2014\u2013_=~]", ln["text"].strip()):  # OCR read the swatch itself as a dash glyph
            fw = ln["words"][0]
            x0, x1 = int(fw["left"]), int(fw["left"] + max(0.45 * fw["width"], 0.8 * h) if len(fw["text"].strip()) > 1 else fw["left"] + fw["width"])
        y0, y1 = int(max(0, ln["cy"] - 0.7 * h)), int(min(rgb.shape[0], ln["cy"] + 0.7 * h))
        win = rgb[y0:y1, x0:x1].astype(float)
        if win.size == 0:
            continue
        sat = win.max(axis=2) - win.min(axis=2)
        lum = win @ np.array([0.299, 0.587, 0.114])
        ink2 = (sat > 70) | ((win.max(axis=2) < 145) & (sat >= 26)) | ((lum < 90) & (sat < 26))
        if ink2.sum() < max(10, 1.2 * h):
            continue
        rows_used = np.flatnonzero(ink2.any(axis=1)); cols_used = np.flatnonzero(ink2.any(axis=0))
        # stroke: wider than tall; symbol: compact; anything spanning the full window height is text/axis, not a swatch
        if len(rows_used) > 1.2 * h or len(cols_used) < 0.6 * h:
            continue
        flat = win.reshape(-1, 3); ink = ink2.reshape(-1)
        d = ((flat[ink][:, None, :] - means[None]) ** 2).sum(axis=2)
        lab = np.bincount(d.argmin(axis=1), minlength=len(groups))
        k = int(lab.argmax())
        if lab[k] < 0.6 * ink.sum():
            continue
        out.append({"label": label, "colour_group": groups[k]["name"], "rgb_mean": groups[k]["rgb_mean"],
                    "swatch_window_px": [x0, y0, x1, y1], "ink_pixels": int(ink.sum())})
    return out


# ----------------------------------------------------------------------------- photos / schematics: layout and colour

NAMED = {"red": (200, 40, 40), "green": (40, 160, 60), "blue": (40, 70, 200), "yellow": (230, 210, 40), "orange": (240, 140, 30),
         "purple": (130, 50, 150), "pink": (230, 130, 160), "brown": (130, 80, 40), "cyan": (40, 190, 210),
         "black": (20, 20, 20), "gray": (128, 128, 128), "white": (250, 250, 250)}


def region_layout(rgb, white=235, min_gutter_frac=0.012, fill=0.97):
    """Split the image at near-white gutters (columns, then rows) into sub-images; classify each region."""
    lum = luminance(rgb)
    h, w = lum.shape
    def gutters(axis):
        frac = (lum > white).mean(axis=axis)
        idx = np.flatnonzero(frac >= fill)
        n = w if axis == 0 else h
        return [g for g in group_consecutive(idx) if len(g) >= max(4, min_gutter_frac * n) and g[0] > 0.03 * n and g[-1] < 0.97 * n]
    regions = []
    vg = gutters(0)
    xs = [0] + [int(np.mean(g)) for g in vg] + [w]
    for i in range(len(xs) - 1):
        sub = lum[:, xs[i]:xs[i + 1]]
        frac = (sub > white).mean(axis=1)
        hg = [g for g in group_consecutive(np.flatnonzero(frac >= fill)) if len(g) >= max(4, min_gutter_frac * h) and g[0] > 0.03 * h and g[-1] < 0.97 * h]
        ys = [0] + [int(np.mean(g)) for g in hg] + [h]
        for j in range(len(ys) - 1):
            x0, x1, y0, y1 = xs[i], xs[i + 1], ys[j], ys[j + 1]
            reg = rgb[y0:y1, x0:x1]
            if reg.size == 0 or (luminance(reg) > white).mean() > 0.985:
                continue
            st = classify(reg)
            kind = "continuous-tone (photo/render)" if st["photo_like_cell_fraction"] > 0.12 else "flat-colour drawing/diagram"
            regions.append({"region_px": [x0, y0, x1, y1], "kind": kind, **st})
    ink = lambda r: float((luminance(rgb[r["region_px"][1]:r["region_px"][3], r["region_px"][0]:r["region_px"][2]]) <= white).sum())
    total = sum(ink(r) for r in regions) or 1.0
    if len(regions) > 1 and min(ink(r) for r in regions) < 0.12 * total:
        # tiny fragments (arrows, labels): fall back to the column split only
        regions = [r for r in regions if ink(r) >= 0.12 * total] or regions
    for k, r in enumerate(regions, 1):
        r["region_id"] = f"R{k}"
        r["ink_share"] = round(ink(r) / total, 3)
    return {"n_regions": len(regions), "split": "near-white gutters", "regions": regions}


def colour_composition(rgb, min_frac=0.003):
    """Share and centroid of named colours among non-white pixels. Chromatic pixels (chroma > 35) are named by hue
    (red 345-15, orange 15-40, yellow 40-70, green 70-165, cyan 165-200, blue 200-255, purple 255-290, pink/magenta
    290-345; dark low-value reds/oranges -> brown); achromatic pixels by lightness (black < 60, gray < 235)."""
    h, w, _ = rgb.shape
    step = max(1, int(np.sqrt(h * w / 400000)))
    sub = rgb[::step, ::step].astype(np.float32)
    flat = sub.reshape(-1, 3)
    yy, xx = np.mgrid[0:sub.shape[0], 0:sub.shape[1]]
    yy = yy.reshape(-1) * step / h; xx = xx.reshape(-1) * step / w
    mx, mn = flat.max(axis=1), flat.min(axis=1); c = mx - mn
    lum = flat @ np.array([0.299, 0.587, 0.114], np.float32)
    r, g, b = flat[:, 0], flat[:, 1], flat[:, 2]
    cc = np.maximum(c, 1e-6)
    hue = np.where(mx == r, ((g - b) / cc) % 6, np.where(mx == g, (b - r) / cc + 2, (r - g) / cc + 4)) * 60
    names = np.full(len(flat), "", dtype=object)
    chrom = c > 35
    bins = [(345, 360, "red"), (0, 15, "red"), (15, 40, "orange"), (40, 70, "yellow"), (70, 165, "green"), (165, 200, "cyan"),
            (200, 255, "blue"), (255, 290, "purple"), (290, 345, "pink/magenta")]
    for lo, hi, n in bins:
        names[chrom & (hue >= lo) & (hue < hi)] = n
    names[chrom & np.isin(names, ["red", "orange"]) & (mx < 140)] = "brown"
    names[~chrom & (lum < 60)] = "black"
    names[~chrom & (lum >= 60) & (lum < 235)] = "gray"
    tot = len(flat)
    out = []
    for n in sorted(set(names) - {""}):
        m = names == n
        f = m.sum() / tot
        if f >= min_frac:
            cx, cy = float(xx[m].mean()), float(yy[m].mean())
            x0, x1 = np.percentile(xx[m], [5, 95]); y0, y1 = np.percentile(yy[m], [5, 95])
            out.append({"colour": n, "fraction_of_image": round(float(f), 4), "centroid_xy_frac": [round(cx, 2), round(cy, 2)],
                        "bbox_xy_frac_5_95pct": [round(float(x0), 2), round(float(y0), 2), round(float(x1), 2), round(float(y1), 2)],
                        "where": ("left" if cx < 0.4 else "right" if cx > 0.6 else "centre") + "/" + ("top" if cy < 0.4 else "bottom" if cy > 0.6 else "middle")})
    return sorted(out, key=lambda r: -r["fraction_of_image"])
