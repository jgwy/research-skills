"""Apply local, versioned edits to a raster figure and prove nothing else changed.

  python3 revise.py PLAN.json OUT_DIR > report.json

PLAN (paths relative to the plan file unless absolute):
{
 "source": "/input/current.png",                 # base image = version "original"
 "images": {"v2": "/input/reference.png"},       # optional named extra images (other versions) for copy ops
 "versions": [
  {"name": "v5", "parent": "original", "output": "figure.png",
   "operations": [ ...see below... ],
   "locks": [{"box": [l,t,r,b], "version": "original"}]}      # must stay pixel-identical to that version
 ],
 "comparison": {"versions": ["original", "v5"], "captions": ["Before (v4)", "After"],
                "output": "before_after.png", "title": "optional", "notes": ["optional lines under the title"]}
}
Operations (box = [left, top, right, bottom] source pixels, right/bottom exclusive):
 {"op": "copy", "from": "v2", "src": BOX, "box": BOX}       copy pixels from a named image/version
                                                             (src defaults to box; sizes must match unless
                                                             "resample": true)
 {"op": "fill", "box": BOX, "color": "#ffffff" | "auto"}    auto = median colour of the 2-px ring around box
 {"op": "text", "box": BOX, "text": "new", "old_text": "old",
  "align": "center" | "left" | "right", "color": "auto" | "#hex", "font": "sans" | "sans-bold" | PATH,
  "size": "match" | INT, "fill": "auto" | "#hex" | null}
        clears BOX with fill (auto = local background), renders text matched to the old ink (height and
        width of old_text rendered in the same font), aligned to the old ink box; the old ink box is
        measured inside BOX, so make BOX enclose only the old label plus a small margin.
 {"op": "patch", "image": PATH, "box": BOX, "crop": BOX?}    paste prepared art (alpha composited)
 {"op": "restore", "version": NAME, "box": BOX}              copy the same box back from an earlier version
Any op may carry "mask": grayscale PNG (white = apply) of box size or full canvas size.

Every version is checked: pixels changed outside the union of its op boxes must be 0, and every lock must hold,
otherwise the script stops with an error and writes nothing for that version. The report lists per version the
changed pixel count, changed bounds, outside-box changes, lock results and OCR of every text box after the edit.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageChops


def find_font(kind):
    if kind not in ("sans", "sans-bold"):
        return kind
    name = "DejaVuSans-Bold.ttf" if kind == "sans-bold" else "DejaVuSans.ttf"
    cands = []
    try:
        import matplotlib
        cands.append(Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf" / name)
    except Exception:
        pass
    cands += [Path("/usr/share/fonts/truetype/dejavu") / name, Path("/usr/share/fonts/dejavu") / name]
    for c in cands:
        if c.exists():
            return str(c)
    if shutil.which("fc-match"):
        r = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans:bold" if "Bold" in name else "DejaVu Sans"],
                           capture_output=True, text=True)
        if r.stdout and Path(r.stdout).exists():
            return r.stdout
    return None


def cjk_font():
    for c in ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"]:
        if Path(c).exists():
            return c
    if shutil.which("fc-match"):
        r = subprocess.run(["fc-match", "-f", "%{file}", "sans-serif:lang=zh-cn"], capture_output=True, text=True)
        if r.stdout and Path(r.stdout).exists():
            return r.stdout
    return None


def label_font(text, size):
    """Font for comparison labels: CJK-capable when the label has non-Latin characters."""
    if any(ord(ch) > 0x2E80 for ch in text):
        c = cjk_font()
        if c:
            return ImageFont.truetype(c, size)
    return font_obj(find_font("sans"), size)


def font_obj(path, size):
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def rect(v, size, what="box"):
    if len(v) != 4:
        raise ValueError(f"{what} needs four integers")
    x, y, r, b = (int(round(t)) for t in v)
    if not (0 <= x < r <= size[0] and 0 <= y < b <= size[1]):
        raise ValueError(f"{what} {v} outside canvas {size}")
    return (x, y, r, b)


def ring_median(im, box, width=2):
    a = np.asarray(im.convert("RGB")).astype(int)
    x, y, r, b = box
    H, W = a.shape[:2]
    parts = []
    if y - width >= 0: parts.append(a[y - width:y, x:r].reshape(-1, 3))
    if b + width <= H: parts.append(a[b:b + width, x:r].reshape(-1, 3))
    if x - width >= 0: parts.append(a[y:b, x - width:x].reshape(-1, 3))
    if r + width <= W: parts.append(a[y:b, r:r + width].reshape(-1, 3))
    if not parts:
        return (255, 255, 255)
    return tuple(int(v) for v in np.median(np.concatenate(parts), 0))


def ink_box(crop, bg):
    a = np.asarray(crop.convert("RGB")).astype(int)
    m = np.abs(a - np.array(bg)).max(2) > 60
    ys, xs = np.nonzero(m)
    if not len(xs):
        return None, None
    darkest = a[m].reshape(-1, 3)
    lum = darkest.sum(1)
    col = tuple(int(v) for v in np.median(darkest[lum <= np.percentile(lum, 30)], 0))
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1), col


def text_ink_bbox(text, font):
    im = Image.new("L", (int(font.size * (len(text) + 4)), int(font.size * 3)), 0)
    d = ImageDraw.Draw(im)
    d.text((font.size, font.size), text, font=font, fill=255)
    bb = im.getbbox()
    return bb, (font.size, font.size)


def render_text(after, op, parent):
    box = rect(op["box"], after.size)
    crop = parent.crop(box)
    fill = op.get("fill", "auto")
    bg = ring_median(parent, box) if fill in ("auto", None) else Image.new("RGB", (1, 1), fill).getpixel((0, 0))
    old, old_col = ink_box(crop, bg)
    fpath = find_font(op.get("font", "sans"))
    size = op.get("size", "match")
    info = {"background": "#%02x%02x%02x" % bg[:3], "old_ink_box": None, "font": fpath or "PIL default"}
    if old:
        old_abs = (box[0] + old[0], box[1] + old[1], box[0] + old[2], box[1] + old[3])
        info["old_ink_box"] = list(old_abs)
    if size == "match":
        if not old:
            raise ValueError("size=match needs old ink inside box; give size explicitly")
        ref_text = op.get("old_text") or op["text"]
        target_w, target_h = old[2] - old[0], old[3] - old[1]
        best = None
        for s in range(6, 200):
            bb, _ = text_ink_bbox(ref_text, font_obj(fpath, s))
            if not bb:
                continue
            w, h = bb[2] - bb[0], bb[3] - bb[1]
            err = abs(w - target_w) / max(target_w, 1) + 0.5 * abs(h - target_h) / max(target_h, 1)
            if best is None or err < best[0]:
                best = (err, s)
        size = best[1]
    size = int(size)
    font = font_obj(fpath, size)
    colour = op.get("color", "auto")
    if colour == "auto":
        colour = old_col or (0, 0, 0)
    elif isinstance(colour, str):
        colour = Image.new("RGB", (1, 1), colour).getpixel((0, 0))
    # clear the box
    if fill is not None:
        after.paste(Image.new("RGB", (box[2] - box[0], box[3] - box[1]), bg), box[:2])
    bb, origin = text_ink_bbox(op["text"], font)
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    ref = info["old_ink_box"] or list(box)
    align = op.get("align", "center")
    if align == "left":
        x = ref[0]
    elif align == "right":
        x = ref[2] - w
    else:
        x = (ref[0] + ref[2]) / 2 - w / 2
    if op.get("old_text"):
        # keep the baseline: align the bottom of glyphs common to both strings via the old ink box bottom
        ob, _ = text_ink_bbox(op["old_text"], font)
        y = ref[1] + (bb[1] - ob[1])
    else:
        y = (ref[1] + ref[3]) / 2 - h / 2
    draw = ImageDraw.Draw(after)
    draw.text((round(x - (bb[0] - origin[0])), round(y - (bb[1] - origin[1]))), op["text"], font=font, fill=tuple(colour[:3]))
    new_box = [round(x), round(y), round(x + w), round(y + h)]
    if not (box[0] <= new_box[0] and new_box[2] <= box[2] and box[1] <= new_box[1] and new_box[3] <= box[3]):
        info["warning"] = "new text extends beyond box; widen box (only over background) or reduce size"
    info.update({"size_px": size, "color": "#%02x%02x%02x" % tuple(colour[:3]), "new_ink_box": new_box})
    return info


def diffmask(a, b, thr=0):
    d = np.abs(np.asarray(a.convert("RGB")).astype(int) - np.asarray(b.convert("RGB")).astype(int)).max(2)
    return d > thr


def ocr_box(im, box):
    if not shutil.which("tesseract"):
        return None
    crop = im.crop(box)
    crop = crop.resize((crop.width * 3, crop.height * 3), Image.Resampling.LANCZOS)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "c.png"; crop.save(p)
        r = subprocess.run(["tesseract", str(p), "stdout", "--psm", "6", "-l", "eng"], capture_output=True, text=True)
    return " / ".join(t.strip() for t in r.stdout.splitlines() if t.strip())


def resolve(base, p):
    p = Path(p)
    return p if p.is_absolute() else base / p


def main(plan_path, out):
    plan_path = Path(plan_path); out = Path(out); out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(plan_path.read_text()); base = plan_path.parent
    def load(p):
        im = Image.open(resolve(base, p))
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA"); bgim = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bgim, im)
        return im.convert("RGB")
    original = load(cfg["source"])
    hist = {"original": original}
    for k, v in cfg.get("images", {}).items():
        hist[k] = load(v)
    report = {"source": str(cfg["source"]), "size": list(original.size), "versions": []}
    for ver in cfg["versions"]:
        name = ver["name"]
        if name in hist:
            raise ValueError(f"duplicate version name {name}")
        parent = hist[ver.get("parent", "original")]
        after = parent.copy()
        allowed = Image.new("L", after.size, 0)
        notes = []
        for op in ver["operations"]:
            kind = op["op"]
            box = rect(op["box"], after.size)
            w, h = box[2] - box[0], box[3] - box[1]
            mask = None
            if "mask" in op:
                mask = Image.open(resolve(base, op["mask"])).convert("L")
                if mask.size == after.size:
                    mask = mask.crop(box)
                if mask.size != (w, h):
                    raise ValueError("mask size must equal box or canvas")
            if kind == "text":
                info = render_text(after, op, parent); info["box"] = list(box); notes.append(info)
            else:
                if kind == "copy":
                    src_im = hist[op["from"]] if op["from"] in hist else load(op["from"])
                    sv = op.get("src", op["box"])
                    if op.get("resample"):
                        # fractional source boxes keep sub-pixel alignment when the versions differ in scale
                        fx = [float(v) for v in sv]
                        if not (0 <= fx[0] < fx[2] <= src_im.width and 0 <= fx[1] < fx[3] <= src_im.height):
                            raise ValueError(f"src {sv} outside {src_im.size}")
                        patch = src_im.resize((w, h), Image.Resampling.LANCZOS, box=tuple(fx))
                    else:
                        src = rect(sv, src_im.size, "src")
                        patch = src_im.crop(src)
                        if patch.size != (w, h):
                            raise ValueError(f"copy src {src} and box {box} differ in size; set resample")
                elif kind == "fill":
                    c = op.get("color", "auto")
                    col = ring_median(parent, box) if c == "auto" else c
                    patch = Image.new("RGB", (w, h), col)
                    notes.append({"op": "fill", "box": list(box), "color": col if isinstance(col, str) else "#%02x%02x%02x" % col})
                elif kind == "restore":
                    patch = hist[op["version"]].crop(box)
                elif kind == "patch":
                    p = Image.open(resolve(base, op["image"])).convert("RGBA")
                    if "crop" in op:
                        p = p.crop(rect(op["crop"], p.size, "crop"))
                    if p.size != (w, h):
                        if not op.get("resample"):
                            raise ValueError("patch size differs from box; set resample")
                        p = p.resize((w, h), Image.Resampling.LANCZOS)
                    bgc = after.crop(box).convert("RGBA")
                    patch = Image.alpha_composite(bgc, p).convert("RGB")
                else:
                    raise ValueError(f"unknown op {kind}")
                after.paste(patch, box[:2], mask)
            region = Image.new("L", (w, h), 255) if mask is None else mask.point(lambda v: 255 if v else 0)
            allowed.paste(ImageChops.lighter(allowed.crop(box), region), box[:2])
        ch = diffmask(parent, after)
        allow = np.asarray(allowed) > 0
        outside = int((ch & ~allow).sum())
        locks = []
        for lk in ver.get("locks", []):
            lb = rect(lk["box"], after.size, "lock")
            ref = hist[lk.get("version", "original")]
            n = int(diffmask(after.crop(lb), ref.crop(lb)).sum())
            locks.append({"box": list(lb), "version": lk.get("version", "original"), "changed_px": n})
        if outside or any(l["changed_px"] for l in locks):
            raise SystemExit(json.dumps({"error": f"protection violated in {name}", "outside_box_changes": outside,
                                         "locks": locks}, indent=1))
        ys, xs = np.nonzero(ch)
        bounds = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if len(xs) else None
        if "output" in ver:
            dest = out / ver["output"]; dest.parent.mkdir(parents=True, exist_ok=True)
            after.save(dest, format="PNG")
        rec = {"version": name, "parent": ver.get("parent", "original"), "output": ver.get("output"),
               "changed_px_vs_parent": int(ch.sum()), "changed_bounds": bounds,
               "changed_outside_op_boxes": outside, "locks": locks, "ops": notes,
               "changed_px_vs_original": int(diffmask(original, after).sum())}
        tb = [n["box"] for n in notes if "size_px" in n]
        if tb:
            rec["ocr_after"] = [{"box": b, "text": ocr_box(after, tuple(b))} for b in tb]
        report["versions"].append(rec)
        hist[name] = after
    if "comparison" in cfg:
        report["comparison"] = comparison(cfg["comparison"], hist, report, out, set(cfg.get("images", {})))
    print(json.dumps(report, ensure_ascii=False, indent=1))


def comparison(spec, hist, report, out, extra=()):
    names = spec["versions"]; caps = spec.get("captions", names)
    if len(caps) != len(names):
        raise ValueError("one caption per version")
    ims = [hist[n] for n in names]
    W, H = ims[0].size
    changed = np.zeros((H, W), bool)
    chain = [hist[n] for n in names if n not in extra]   # reference images are shown, not diffed
    for a, b in zip(chain, chain[1:]):
        changed |= diffmask(a, b)
    ys, xs = np.nonzero(changed)
    panel_w = spec.get("panel_width", min(1400, max(700, 2400 // len(ims))))
    scale = panel_w / W; ph = round(H * scale)
    font_path = find_font("sans"); f = font_obj(font_path, 26); fs = font_obj(font_path, 20)
    gap, head = 24, 50
    crops = []
    if len(xs):
        # one detail window per cluster of changes (at most 3), padded for context
        from_regions = cluster_boxes(changed)
        for bx in from_regions[:3]:
            pad = max(40, int(0.25 * max(bx[2] - bx[0], bx[3] - bx[1])))
            crops.append([max(0, bx[0] - pad), max(0, bx[1] - pad), min(W, bx[2] + pad), min(H, bx[3] + pad)])
    rows_h = []
    for c in crops:
        z = min(3.0, panel_w / (c[2] - c[0]), 600 / (c[3] - c[1]))
        rows_h.append((z, round((c[3] - c[1]) * z)))
    total_h = head + ph + sum(h + 40 for _, h in rows_h) + 20
    notes = spec.get("notes", [])
    top = (44 if spec.get("title") else 0) + 28 * len(notes)
    page = Image.new("RGB", (len(ims) * panel_w + (len(ims) + 1) * gap, total_h + top), "white")
    d = ImageDraw.Draw(page)
    y0 = 0
    if spec.get("title"):
        d.text((gap, 8), spec["title"], fill="black", font=label_font(spec["title"], 26)); y0 = 44
    for line in notes:
        d.text((gap, y0 + 2), line, fill="#333333", font=label_font(line, 20)); y0 += 28
    colours = ["#d62828", "#1f6fd1", "#2e9e44", "#8e44ad"]
    for i, (im, cap) in enumerate(zip(ims, caps)):
        x = gap + i * (panel_w + gap)
        d.text((x, y0 + 10), cap, fill="black", font=label_font(cap, 26))
        page.paste(im.resize((panel_w, ph), Image.Resampling.LANCZOS), (x, y0 + head))
        yy = y0 + head + ph + 20
        for k, (c, (z, hh)) in enumerate(zip(crops, rows_h)):
            col = colours[k % 4]
            d.rectangle((x + c[0] * scale, y0 + head + c[1] * scale, x + c[2] * scale, y0 + head + c[3] * scale), outline=col, width=3)
            d.text((x, yy), f"detail {k + 1}: x {c[0]}-{c[2]}, y {c[1]}-{c[3]} (x{z:.1f})", fill=col, font=fs)
            cr = im.crop(c).resize((round((c[2] - c[0]) * z), hh), Image.Resampling.LANCZOS)
            page.paste(cr, (x, yy + 24)); d.rectangle((x, yy + 24, x + cr.width, yy + 24 + hh), outline=col, width=2)
            yy += hh + 40
    dest = out / spec["output"]; dest.parent.mkdir(parents=True, exist_ok=True); page.save(dest)
    return {"output": spec["output"], "versions": names, "detail_windows": crops}


def cluster_boxes(mask, cell=16):
    h, w = mask.shape
    gh, gw = -(-h // cell), -(-w // cell)
    pad = np.zeros((gh * cell, gw * cell), bool); pad[:h, :w] = mask
    coarse = pad.reshape(gh, cell, gw, cell).any(axis=(1, 3))
    g = coarse.copy()
    for _ in range(3):
        n = g.copy(); n[1:] |= g[:-1]; n[:-1] |= g[1:]; n[:, 1:] |= g[:, :-1]; n[:, :-1] |= g[:, 1:]; g = n
    try:
        from scipy import ndimage
        lab, k = ndimage.label(g)
    except Exception:
        ys, xs = np.nonzero(coarse)
        return [[int(xs.min() * cell), int(ys.min() * cell), int(min(w, (xs.max() + 1) * cell)), int(min(h, (ys.max() + 1) * cell))]]
    boxes = []
    for i in range(1, k + 1):
        ys, xs = np.nonzero((lab == i) & coarse)
        if len(ys):
            boxes.append((len(ys), [int(xs.min() * cell), int(ys.min() * cell), int(min(w, (xs.max() + 1) * cell)), int(min(h, (ys.max() + 1) * cell))]))
    boxes.sort(key=lambda t: -t[0])
    return [b for _, b in boxes]


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__); sys.exit(2)
    main(sys.argv[1], sys.argv[2])
