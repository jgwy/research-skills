"""Read a raster figure through text: size, words with boxes, ink blocks, colours and version differences.

  python3 probe.py info IMG [--ocr-scale 2]          size, background, OCR lines with boxes, ink blocks
  python3 probe.py diff OLD NEW [--thr 24]           where two versions differ: regions, boxes, text in each
  python3 probe.py find IMG "phrase"                 OCR boxes of a phrase (case-insensitive)
  python3 probe.py box IMG L T R B                   colours and OCR text of one rectangle (source pixels)

Boxes are [left, top, right, bottom] in source pixels, right/bottom exclusive. Needs Pillow + numpy; tesseract
(CLI) and scipy are used when present. Output is JSON on stdout.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

try:
    from scipy import ndimage
except Exception:  # scipy optional
    ndimage = None


def load(path):
    im = Image.open(path)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    return im.convert("RGB")


def background(arr):
    edge = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])
    vals, counts = np.unique(edge // 4 * 4, axis=0, return_counts=True)
    return [int(v) for v in vals[counts.argmax()]]


def hexcol(c):
    return "#%02x%02x%02x" % tuple(int(v) for v in c[:3])


def colours(arr, n=4):
    q = (arr.reshape(-1, 3) // 16 * 16 + 8)
    vals, counts = np.unique(q, axis=0, return_counts=True)
    order = counts.argsort()[::-1][:n]
    tot = counts.sum()
    return ["%s %d%%" % (hexcol(vals[i]), round(100 * counts[i] / tot)) for i in order]


def ocr(im, scale=2, psm=11):
    """Words with boxes in source pixels: a pass on the image and a pass on a binarised copy (dark ink only,
    which reads labels on coloured fills), merged. psm 11 = sparse text (figures)."""
    if not shutil.which("tesseract"):
        return None
    a = ocr_pass(im, scale, psm)
    g = im.convert("L").point(lambda v: 0 if v < 150 else 255)
    b = ocr_pass(g, scale, psm)
    if a is None or b is None:
        return a or b
    def overlap(p, q):
        ix = min(p[2], q[2]) - max(p[0], q[0]); iy = min(p[3], q[3]) - max(p[1], q[1])
        return ix > 0 and iy > 0 and ix * iy > 0.3 * min((p[2]-p[0])*(p[3]-p[1]), (q[2]-q[0])*(q[3]-q[1]))
    merged = list(a)
    for w in b:
        hit = [m for m in merged if overlap(m["box"], w["box"])]
        if not hit:
            w["key"] = ("bin",) + w["key"]; merged.append(w)
        elif all(m["conf"] < w["conf"] for m in hit) and len(hit) == 1:
            w["key"] = hit[0]["key"]; merged[merged.index(hit[0])] = w
    return merged


def ocr_pass(im, scale, psm):
    big = im.resize((im.width * scale, im.height * scale), Image.Resampling.LANCZOS) if scale != 1 else im
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "x.png"
        big.save(p)
        try:
            out = subprocess.run(["tesseract", str(p), "stdout", "--psm", str(psm), "-l", "eng", "tsv"],
                                 capture_output=True, text=True, timeout=120).stdout
        except Exception:
            return None
    words = []
    for line in out.splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 12 or not f[11].strip():
            continue
        conf = float(f[10])
        if conf < 30:
            continue
        x, y, w, h = (int(int(v) / scale) for v in f[6:10])
        words.append({"text": f[11].strip(), "conf": round(conf), "box": [x, y, x + max(w, 1), y + max(h, 1)],
                      "key": (int(f[2]), int(f[3]), int(f[4]))})
    return words


def lines(words):
    groups = {}
    for w in words:
        groups.setdefault(w["key"], []).append(w)
    res = []
    for ws in groups.values():
        ws.sort(key=lambda w: w["box"][0])
        # split a tesseract line when the horizontal gap is large (figures put unrelated labels on one row)
        cur = [ws[0]]
        for w in ws[1:]:
            h = max(cur[-1]["box"][3] - cur[-1]["box"][1], 8)
            if w["box"][0] - cur[-1]["box"][2] > 2.5 * h:
                res.append(cur); cur = [w]
            else:
                cur.append(w)
        res.append(cur)
    out = []
    for ws in res:
        box = [min(w["box"][0] for w in ws), min(w["box"][1] for w in ws),
               max(w["box"][2] for w in ws), max(w["box"][3] for w in ws)]
        out.append({"text": " ".join(w["text"] for w in ws), "box": box,
                    "conf": round(sum(w["conf"] for w in ws) / len(ws))})
    out.sort(key=lambda l: (l["box"][1] // 20, l["box"][0]))
    return out


def label(mask):
    if ndimage is not None:
        lab, n = ndimage.label(mask)
        return lab, n
    # simple flood fill fallback on the (already coarse) mask
    lab = np.zeros(mask.shape, int); n = 0
    for y, x in zip(*np.nonzero(mask)):
        if lab[y, x]:
            continue
        n += 1; stack = [(y, x)]; lab[y, x] = n
        while stack:
            cy, cx = stack.pop()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < mask.shape[0] and 0 <= nx < mask.shape[1] and mask[ny, nx] and not lab[ny, nx]:
                    lab[ny, nx] = n; stack.append((ny, nx))
    return lab, n


def regions(mask, cell=8, grow=2, min_px=20):
    """Group a full-resolution boolean mask into rectangles (coarse grid + dilation)."""
    h, w = mask.shape
    gh, gw = -(-h // cell), -(-w // cell)
    pad = np.zeros((gh * cell, gw * cell), bool); pad[:h, :w] = mask
    coarse = pad.reshape(gh, cell, gw, cell).any(axis=(1, 3))
    grown = coarse.copy()
    for _ in range(grow):
        g = grown.copy()
        g[1:] |= grown[:-1]; g[:-1] |= grown[1:]; g[:, 1:] |= grown[:, :-1]; g[:, :-1] |= grown[:, 1:]
        grown = g
    lab, n = label(grown)
    out = []
    for k in range(1, n + 1):
        ys, xs = np.nonzero((lab == k) & coarse)
        if not len(ys):
            continue
        box = [int(xs.min() * cell), int(ys.min() * cell), int(min(w, (xs.max() + 1) * cell)), int(min(h, (ys.max() + 1) * cell))]
        sub = mask[box[1]:box[3], box[0]:box[2]]
        px = int(sub.sum())
        if px < min_px:
            continue
        ys2, xs2 = np.nonzero(sub)
        tight = [box[0] + int(xs2.min()), box[1] + int(ys2.min()), box[0] + int(xs2.max()) + 1, box[1] + int(ys2.max()) + 1]
        out.append({"box": tight, "changed_px": px})
    out.sort(key=lambda r: -r["changed_px"])
    return out


def text_in(im, box, scale=3):
    crop = im.crop(tuple(box))
    ws = ocr(crop, scale=scale, psm=6)
    if ws is None:
        return None
    return " / ".join(l["text"] for l in lines(ws))


def cmd_info(path, scale=2):
    im = load(path); arr = np.asarray(im).astype(np.int16)
    bg = np.array(background(arr))
    ink = np.abs(arr - bg).max(2) > 40
    blocks = regions(ink, cell=max(4, min(im.size) // 150), grow=3, min_px=200)[:40]
    for b in blocks:
        x0, y0, x1, y1 = b["box"]
        b["colours"] = colours(np.asarray(im)[y0:y1, x0:x1], 3)
    ws = ocr(im, scale=scale)
    res = {"file": str(path), "size": list(im.size), "mode": Image.open(path).mode, "background": hexcol(bg),
           "ink_blocks_largest_first": blocks,
           "text_lines": lines(ws) if ws is not None else "tesseract unavailable: use box/colours and diff only"}
    print(json.dumps(res, ensure_ascii=False, indent=1))


def cmd_diff(a, b, thr=24):
    print(json.dumps(diff_data(a, b, thr), ensure_ascii=False, indent=1))


def diff_data(a, b, thr=24):
    A, B = load(a), load(b)
    res = {"old": str(a), "new": str(b), "old_size": list(A.size), "new_size": list(B.size)}
    scale = None
    if A.size != B.size:
        sx, sy = B.width / A.width, B.height / A.height
        res["scale_new_over_old"] = [round(sx, 4), round(sy, 4)]
        if abs(sx - sy) / sx > 0.01:
            res["note"] = ("Sizes and aspect ratios differ: not a rescaled copy. Locate the target object in each "
                           "version separately (find / info / box) and map coordinates yourself.")
            return res
        # same layout exported at another resolution: compare on the new canvas
        A = A.resize(B.size, Image.Resampling.LANCZOS); scale = (sx + sy) / 2
        thr = max(thr, 60)
        res["note_resample"] = ("Old version was resampled by %.4f to the new canvas for comparison (threshold %d). "
                                "Boxes are in NEW pixels; old_box = box / scale in OLD pixels. Copy from the old file "
                                "with src=old_box, box=new box, resample=true." % (scale, thr))
    xa, xb = np.asarray(A).astype(np.int16), np.asarray(B).astype(np.int16)
    d = np.abs(xa - xb).max(2)
    mask = d > thr
    res["pixels_differing_gt_thr"] = int(mask.sum())
    res["pixels_differing_any"] = int((d > 0).sum())
    res["note"] = ("Low-level differences below thr are treated as encoding noise; real edits are the regions. "
                   "Each region lists OCR text in both versions so you can tell which object changed.")
    regs = regions(mask)
    if scale:  # resampling leaves small edge residues; keep the substantial regions
        regs = [r for r in regs if r["changed_px"] >= max(300, 0.02 * regs[0]["changed_px"])] if regs else regs
    regs = regs[:15]
    for r in regs:
        bx = r["box"]
        r["old_text"] = text_in(A, bx)
        r["new_text"] = text_in(B, bx)
        r["old_colours"] = colours(xa[bx[1]:bx[3], bx[0]:bx[2]].astype(np.uint8), 3)
        r["new_colours"] = colours(xb[bx[1]:bx[3], bx[0]:bx[2]].astype(np.uint8), 3)
        if scale:
            r["old_box_in_old_pixels"] = [int(round(v / scale)) for v in bx]
    res["regions_largest_first"] = regs
    if scale:
        res["scale"] = scale
    return res


def cmd_find(path, phrase):
    print(json.dumps(find_data(path, phrase), ensure_ascii=False, indent=1))


def find_data(path, phrase):
    im = load(path)
    ws = ocr(im, scale=2)
    if ws is None:
        return {"phrase": phrase, "error": "tesseract unavailable", "hits": []}
    ls = lines(ws)
    p = phrase.lower()
    hits = [l for l in ls if p in l["text"].lower()]
    if not hits:
        hits = [{"text": w["text"], "box": w["box"]} for w in ws if p.split()[0] in w["text"].lower()]
    return {"phrase": phrase, "hits": hits}


def cmd_box(path, box):
    im = load(path); arr = np.asarray(im)
    x0, y0, x1, y1 = box
    sub = arr[y0:y1, x0:x1]
    border = np.concatenate([sub[0], sub[-1], sub[:, 0], sub[:, -1]])
    ink = np.abs(sub.astype(int) - np.median(border, 0)).max(2) > 40
    ys, xs = np.nonzero(ink)
    res = {"box": box, "colours": colours(sub, 5), "border_median": hexcol(np.median(border, 0)),
           "ink_bbox": [x0 + int(xs.min()), y0 + int(ys.min()), x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1] if len(xs) else None,
           "text": text_in(im, box)}
    if len(ys):
        # text height estimate: tallest run of ink rows
        rows = ink.any(1)
        res["ink_rows"] = int(rows.sum())
    print(json.dumps(res, ensure_ascii=False, indent=1))


def main(argv):
    if len(argv) < 2:
        print(__doc__); return 2
    c = argv[0]
    if c == "info":
        sc = int(argv[argv.index("--ocr-scale") + 1]) if "--ocr-scale" in argv else 2
        cmd_info(argv[1], sc)
    elif c == "diff":
        thr = int(argv[argv.index("--thr") + 1]) if "--thr" in argv else 24
        cmd_diff(argv[1], argv[2], thr)
    elif c == "find":
        cmd_find(argv[1], argv[2])
    elif c == "box":
        cmd_box(argv[1], [int(v) for v in argv[2:6]])
    else:
        print(__doc__); return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
