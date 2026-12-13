#!/usr/bin/env python3
"""Raster figure text correction and Chinese/English retypesetting.

  g04.py fonts [--rules font_rules.json]          installed font files per role (cmap-checked)
  g04.py scan IMAGE [--find TEXT ...] [--out J]   OCR lines with pixel boxes; --find locates literals
  g04.py apply PLAN.json                          erase old text, typeset new text, write figure + check
  g04.py verify PLAN.json                         OCR readback, pixel diff outside edits, merge into check
  g04.py replace IMAGE --pair "OLD=>NEW" ...      token fix at every occurrence: plan + apply + verify
  g04.py edit IMAGE --line "OLD=>NEW" --delete "TEXT"  rewrite/delete whole strings: plan + apply + verify
  g04.py translate IMAGE --terms terms.json       glossary translation of every label: plan + apply + verify
  g04.py skeleton IMAGE                           plan with one edit per OCR line (fill text, then apply)
  g04.py finish [--case /input/case.json]         write result.json from the output contract

Requires Pillow + numpy; tesseract and fontTools are used when present.
"""
import argparse, difflib, json, os, re, shutil, subprocess, sys, unicodedata
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- fonts
ROLE_QUERIES = {
    "latin_sans": ["Arial", "Liberation Sans", "Helvetica", "DejaVu Sans"],
    "latin_sans_bold": ["Arial:style=Bold", "Liberation Sans:style=Bold", "DejaVu Sans:style=Bold"],
    "latin_sans_italic": ["Arial:style=Italic", "Liberation Sans:style=Italic", "DejaVu Sans:style=Oblique"],
    "latin_serif": ["Times New Roman", "Liberation Serif", "DejaVu Serif"],
    "latin_serif_bold": ["Times New Roman:style=Bold", "Liberation Serif:style=Bold", "DejaVu Serif:style=Bold"],
    "latin_serif_italic": ["Times New Roman:style=Italic", "Liberation Serif:style=Italic", "DejaVu Serif:style=Italic"],
    "cjk_sans": ["Noto Sans CJK SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "SimHei"],
    "cjk_sans_bold": ["Noto Sans CJK SC:style=Bold", "Source Han Sans SC:style=Bold", "WenQuanYi Zen Hei"],
    "cjk_serif": ["Noto Serif CJK SC", "Source Han Serif SC", "SimSun", "AR PL SungtiL GB"],
    "cjk_serif_bold": ["Noto Serif CJK SC:style=Bold", "Source Han Serif SC:style=Bold", "Noto Serif CJK SC"],
    "math": ["DejaVu Sans", "Noto Sans Math", "STIX Two Math"],
}
PROBE = {"latin": "AaBb019()=+−αβθε", "cjk": "中文字体校正图"}


def cmap_chars(path, index=0):
    try:
        from fontTools.ttLib import TTFont
        with TTFont(path, fontNumber=index, lazy=True) as f:
            return set((f.getBestCmap() or {}).keys())
    except Exception:
        return None


def fc_match(query):
    if not shutil.which("fc-match"):
        return None
    lang = ":lang=zh-cn" if any(k in query for k in ("CJK", "Han", "Hei", "Sun", "Sung", "WenQuanYi")) else ""
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}|%{index}|%{family}|%{style}", query + lang],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        f, i, fam, sty = out.split("|", 3)
        return {"file": f, "index": int(i or 0), "family": fam.split(",")[0], "style": sty.split(",")[0]}
    except Exception:
        return None


def resolve_fonts():
    roles = {}
    for role, queries in ROLE_QUERIES.items():
        for q in queries:
            m = fc_match(q)
            if not m:
                continue
            fam = q.split(":")[0].lower()
            exact = fam in m["family"].lower()
            want = "cjk" if role.startswith("cjk") else "latin"
            cm = cmap_chars(m["file"], m["index"])
            ok = cm is None or all(ord(c) in cm for c in PROBE[want] if want == "cjk" or c.isascii())
            if ok and ("bold" not in role or "bold" in m["style"].lower() or q == queries[-1]):
                m["query"] = q; m["exact_family"] = exact
                roles[role] = m
                break
    return roles


def cmd_fonts(a):
    roles = resolve_fonts()
    out = {"roles": roles}
    if a.rules:
        out["rules"] = json.loads(Path(a.rules).read_text())
    print(json.dumps(out, ensure_ascii=False, indent=1))


def is_cjk(ch):
    o = ord(ch)
    return (0x2E80 <= o <= 0x9FFF) or (0xF900 <= o <= 0xFAFF) or (0xFF00 <= o <= 0xFFEF) or (0x3000 <= o <= 0x303F)


def load_font(spec, size):
    return ImageFont.truetype(spec["file"], max(4, int(round(size))), index=spec.get("index", 0))


def font_for(spec_or_path):
    if isinstance(spec_or_path, dict):
        return spec_or_path
    if isinstance(spec_or_path, str) and os.path.isfile(spec_or_path.split(":")[0]):
        p, _, i = spec_or_path.partition(":")
        return {"file": p, "index": int(i or 0)}
    raise SystemExit(f"font not found: {spec_or_path} (give a role from `fonts` or an existing file[:index])")


# ---------------------------------------------------------------- text runs
def split_runs(text, latin, cjk, cmaps):
    """Split text into runs; CJK chars (and chars missing from the latin font) use the CJK font."""
    runs = []
    for ch in text:
        use_cjk = is_cjk(ch)
        if not use_cjk and cmaps["latin"] is not None and ord(ch) not in cmaps["latin"] and not ch.isspace():
            use_cjk = True
        if use_cjk and cmaps["cjk"] is not None and ord(ch) not in cmaps["cjk"] and cmaps.get("math") and ord(ch) in cmaps["math"]:
            key = "math"
        else:
            key = "cjk" if use_cjk else "latin"
        if runs and runs[-1][0] == key:
            runs[-1][1] += ch
        else:
            runs.append([key, ch])
    return runs


def measure_line(text, fonts, size, cmaps):
    """Return (width_advance, ink_box relative to origin at baseline (0,0)) for one line."""
    x = 0.0; box = None
    for key, s in split_runs(text, fonts["latin"], fonts["cjk"], cmaps):
        f = load_font(fonts[key], size)
        b = f.getbbox(s, anchor="ls")
        bb = (x + b[0], b[1], x + b[2], b[3])
        box = bb if box is None else (min(box[0], bb[0]), min(box[1], bb[1]), max(box[2], bb[2]), max(box[3], bb[3]))
        x += f.getlength(s)
    return x, box or (0, 0, 0, 0)


def draw_line(draw, origin, text, fonts, size, cmaps, fill):
    x, y = origin
    for key, s in split_runs(text, fonts["latin"], fonts["cjk"], cmaps):
        f = load_font(fonts[key], size)
        draw.text((x, y), s, font=f, fill=fill, anchor="ls")
        x += f.getlength(s)


def missing_glyphs(text, fonts, cmaps):
    miss = []
    for key, s in split_runs(text, fonts["latin"], fonts["cjk"], cmaps):
        cm = cmaps.get(key)
        if cm is None:
            continue
        miss += [c for c in s if not c.isspace() and ord(c) not in cm]
    return miss


# ---------------------------------------------------------------- background and ink
def interp_background(arr, box, mode):
    """Estimate the background inside box from its border (rows above/below or columns left/right)."""
    x0, y0, x1, y1 = box
    H, W = arr.shape[:2]
    top = arr[max(0, y0 - 3):y0, x0:x1].mean(axis=0) if y0 > 0 else arr[y0, x0:x1]
    bot = arr[y1:min(H, y1 + 3), x0:x1].mean(axis=0) if y1 < H else arr[y1 - 1, x0:x1]
    lef = arr[y0:y1, max(0, x0 - 3):x0].mean(axis=1) if x0 > 0 else arr[y0:y1, x0]
    rig = arr[y0:y1, x1:min(W, x1 + 3)].mean(axis=1) if x1 < W else arr[y0:y1, x1 - 1]
    h, w = y1 - y0, x1 - x0
    tv = np.linspace(0, 1, h)[:, None, None]
    th = np.linspace(0, 1, w)[None, :, None]
    vert = top[None] * (1 - tv) + bot[None] * tv
    horz = lef[:, None] * (1 - th) + rig[:, None] * th
    if mode == "vertical":
        return vert, "vertical"
    if mode == "horizontal":
        return horz, "horizontal"
    # auto: interpolate between the smoother pair of borders (a border cut by a glyph or line is rough),
    # then continue features that enter on both opposite sides of the box (a line passing behind the text)
    def rough(v):
        return float(np.abs(np.diff(v, n=2, axis=0)).max(axis=-1).mean()) if len(v) > 2 else 0.0
    rv, rh = rough(top) + rough(bot), rough(lef) + rough(rig)
    thr = 30
    if rv <= rh:
        bg = vert.copy(); name = "vertical"
        dl = np.abs(lef - vert[:, 0]).max(axis=1) > thr
        dr = np.abs(rig - vert[:, -1]).max(axis=1) > thr
        same = np.abs(lef - rig).max(axis=1) < thr
        rows = dl & dr & same
        if rows.any():
            bg[rows] = horz[rows]; name += "+row-continuation"
    else:
        bg = horz.copy(); name = "horizontal"
        dt = np.abs(top - horz[0]).max(axis=1) > thr
        db = np.abs(bot - horz[-1]).max(axis=1) > thr
        same = np.abs(top - bot).max(axis=1) < thr
        cols = dt & db & same
        if cols.any():
            bg[:, cols] = vert[:, cols]; name += "+column-continuation"
    return bg, name


def ink_mask(region, bg, thr=40):
    d = np.abs(region.astype(float) - bg).max(axis=2)
    return d > thr


def dilate(mask, r):
    out = mask.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(mask, dy, 0), dx, 1)
    return out


def bbox_of(mask):
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


# ---------------------------------------------------------------- apply
def fit_size(text, fonts, cmaps, target_h, target_w=None):
    best = None
    for s10 in range(60, 3000, 5):
        s = s10 / 10
        _, b = measure_line(text, fonts, s, cmaps)
        h = b[3] - b[1]
        if h >= target_h:
            best = s
            break
    best = best or 300
    if target_w:
        _, b = measure_line(text, fonts, best, cmaps)
        w = b[2] - b[0]
        if w > 0 and abs(w - target_w) / target_w > 0.06:
            # height fit disagrees with width (different face); split the difference toward width
            best = best * (0.5 + 0.5 * target_w / w)
    return best


def wrap_text(text, fonts, size, cmaps, max_w):
    if measure_line(text, fonts, size, cmaps)[1][2] - measure_line(text, fonts, size, cmaps)[1][0] <= max_w:
        return [text]
    # candidate break points: spaces, after CJK chars, after punctuation; prefer most balanced 2-line split
    cands = [i for i in range(1, len(text)) if text[i - 1] == " " or text[i] == " " or is_cjk(text[i - 1]) and (is_cjk(text[i]) or text[i] in "（(")
             or text[i - 1] in "，、：:/"]
    best = None
    for i in cands:
        a, b = text[:i].rstrip(), text[i:].lstrip()
        if not a or not b:
            continue
        wa = measure_line(a, fonts, size, cmaps)[1]; wb = measure_line(b, fonts, size, cmaps)[1]
        m = max(wa[2] - wa[0], wb[2] - wb[0])
        if best is None or m < best[0]:
            best = (m, [a, b])
    return best[1] if best else [text]


def free_span(arr, box, thr=50):
    """Walk left/right from the box along its middle rows until the background colour changes (a shape border,
    line or other ink). Returns (left, right) of the free horizontal span containing the box."""
    x0, y0, x1, y1 = box
    H, W = arr.shape[:2]
    rows = [max(0, min(H - 1, r)) for r in ((y0 + y1) // 2, y0 + (y1 - y0) // 4, y1 - (y1 - y0) // 4)]
    lefts, rights = [], []
    for r in rows:
        ref = arr[r, max(0, x0 - 3)]
        x = x0 - 1
        while x > 0 and np.abs(arr[r, x] - ref).max() < thr:
            ref = 0.9 * ref + 0.1 * arr[r, x]; x -= 1
        lefts.append(x)
        ref = arr[r, min(W - 1, x1 + 2)]
        x = x1
        while x < W - 1 and np.abs(arr[r, x] - ref).max() < thr:
            ref = 0.9 * ref + 0.1 * arr[r, x]; x += 1
        rights.append(x)
    return max(lefts), min(rights)


def cmd_apply(a):
    plan_path = Path(a.plan).resolve()
    plan = json.loads(plan_path.read_text())
    base = plan_path.parent
    src = Image.open((base / plan["source"]).resolve()).convert("RGB")
    arr = np.asarray(src).astype(float)
    out = arr.copy()
    roles = resolve_fonts()
    items = []
    draw_jobs = []
    skipped = []
    for e in plan["edits"]:
        if e.get("action", "replace") != "delete" and not e.get("text") and "lines" not in e:
            skipped.append(e["id"]); continue
        box = [int(v) for v in e["box"]]
        x0, y0, x1, y1 = box
        if e.get("max_width") == "auto" or e.get("center_x") == "auto":
            left, right = free_span(arr, box)
            if e.get("max_width") == "auto":
                e["max_width"] = max(x1 - x0, right - left - 2 * e.get("padding", 14))
            if e.get("center_x") == "auto":
                e["center_x"] = (left + right) / 2 if right - left < 3 * (x1 - x0) else (x0 + x1) / 2
        region = arr[y0:y1, x0:x1]
        fill = e.get("fill", "auto")
        if fill.startswith("#"):
            rgb = tuple(int(fill[i:i + 2], 16) for i in (1, 3, 5))
            bg = np.ones_like(region) * np.array(rgb, float); mode = "color"
        else:
            bg, mode = interp_background(arr, box, fill)
        ink_all = ink_mask(region, bg, e.get("ink_threshold", 40))
        item = {"id": e["id"], "action": e.get("action", "replace"), "original_text": e.get("original_text", ""),
                "corrected_text": e.get("text", "") if e.get("action", "replace") != "delete" else "",
                "edit_box": box, "background_fill": mode}
        # text colour = most contrasted quarter of ink; text pixels = ink lying on the bg->text colour axis,
        # so crossing lines/dashes of another colour are neither measured nor erased
        color = e.get("color", "auto")
        ink, alpha = ink_all, None
        if ink_all.any():
            px = region[ink_all]; dist = np.abs(px - bg[ink_all]).max(axis=1)
            tcol = np.median(px[dist >= np.quantile(dist, 0.75)], axis=0)
            vec = tcol[None, None, :] - bg
            n2 = np.maximum((vec ** 2).sum(axis=2), 1.0)
            dif = region - bg
            alpha = np.clip((dif * vec).sum(axis=2) / n2, 0, 1.2)
            resid = np.sqrt(np.maximum((dif ** 2).sum(axis=2) - alpha ** 2 * n2, 0))
            ink = ink_all & (alpha > 0.2) & (resid < max(35.0, 0.35 * float(np.sqrt(n2.mean()))))
            if e.get("erase", "text") == "all" or not ink.any():
                ink = ink_all
            if color == "auto":
                color = "#%02x%02x%02x" % tuple(int(v) for v in tcol)
        elif color == "auto":
            color = "#000000"
        ib = bbox_of(ink)
        if ib is None:
            item["warning"] = "no ink found inside box"
        # erase: replace dilated text ink (or whole box when requested) with background
        m = dilate(ink, 2) if not e.get("erase_whole_box") else np.ones_like(ink)
        tile = out[y0:y1, x0:x1]
        tile[m] = bg[m]
        out[y0:y1, x0:x1] = tile
        if item["action"] == "delete":
            item["bbox"] = list(ib if ib is None else [x0 + ib[0], y0 + ib[1], x0 + ib[2], y0 + ib[3]]) if ib is not None else box
            item["bbox_meaning"] = "removed ink"
            for k in ("extra",):
                if k in e:
                    item.update(e[k])
            items.append(item); continue
        bold = e.get("bold", "auto")
        style = e.get("style", "sans")
        lat_role = e.get("latin_font") or ("latin_" + style + ("_bold" if bold is True else ""))
        cjk_role = e.get("cjk_font") or ("cjk_" + style + ("_bold" if bold is True else ""))
        fonts = {"latin": font_for(roles.get(lat_role, lat_role)), "cjk": font_for(roles.get(cjk_role, cjk_role)),
                 "math": roles.get("math", roles.get("latin_sans"))}
        cmaps = {k: cmap_chars(v["file"], v.get("index", 0)) for k, v in fonts.items()}
        text = e["text"]
        lines = e["lines"] if "lines" in e else [text]
        miss = missing_glyphs("".join(lines), fonts, cmaps)
        if miss:
            raise SystemExit(f"{e['id']}: fonts lack glyphs {miss}; pick another font role/file")
        ref = e.get("original_text") or lines[0]
        if e.get("size", "auto") == "auto" and ib is not None:
            # match the old line's ink height using the old text, so baseline/cap height carry over
            size = fit_size(ref, fonts, cmaps, ib[3] - ib[1], ib[2] - ib[0] if e.get("original_text") else None)
        else:
            size = float(e.get("size", 40))
        if bold == "auto" and ib is not None and e.get("original_text") and alpha is not None:
            # render the old text regular and bold at the fitted size; keep the weight whose ink coverage
            # (anti-aliased, summed) is closest to the old ink inside the same box
            a_old = np.where(ink, np.clip(alpha, 0, 1), 0)[ib[1]:ib[3], ib[0]:ib[2]]
            def iou(fs):
                cm = {k: cmap_chars(v["file"], v.get("index", 0)) for k, v in fs.items()}
                sz = fit_size(ref, fs, cm, ib[3] - ib[1], ib[2] - ib[0])
                _, b = measure_line(ref, fs, sz, cm)
                im = Image.new("L", (int(np.ceil(b[2] - b[0])) + 2, int(np.ceil(b[3] - b[1])) + 2), 0)
                draw_line(ImageDraw.Draw(im), (-b[0], -b[1]), ref, fs, sz, cm, 255)
                r = np.asarray(im, float).sum() / 255.0
                return -abs(r - a_old.sum()) / max(1.0, a_old.sum()), sz
            # weight is judged against both sans and serif renders (the old face may differ from the rule font)
            errs = {}
            for st in ("sans", "serif"):
                for wt in ("", "_bold"):
                    fs = {"latin": font_for(roles.get("latin_" + st + wt, fonts["latin"])),
                          "cjk": font_for(roles.get("cjk_" + st + wt, fonts["cjk"])), "math": fonts["math"]}
                    errs[st + (wt or "_regular")] = -iou(fs)[0]
            item["weight_match"] = {k: round(float(v), 3) for k, v in errs.items()}
            # bold only when bold wins inside both families (a thin serif makes bold look closer to a sans regular)
            if errs["sans_bold"] < errs["sans_regular"] and errs["serif_bold"] < errs["serif_regular"]:
                fb = {"latin": font_for(roles.get("latin_" + style + "_bold", fonts["latin"])),
                      "cjk": font_for(roles.get("cjk_" + style + "_bold", fonts["cjk"])), "math": fonts["math"]}
                fonts = fb; cmaps = {k: cmap_chars(v["file"], v.get("index", 0)) for k, v in fonts.items()}
                size = fit_size(ref, fonts, cmaps, ib[3] - ib[1], ib[2] - ib[0]); item["bold"] = True
        maxw = e.get("max_width")
        if maxw == "ink":
            # token inside a line: the new token may not grow past the old token's ink (no overlap with neighbours)
            maxw = (ib[2] - ib[0] + 2) if ib is not None else None
            min_scale = e.setdefault("min_scale", 0.85)
        if "lines" not in e and e.get("wrap") and maxw:
            lines = wrap_text(text, fonts, size, cmaps, maxw)
        min_scale = e.get("min_scale", 0.9)
        widths = [measure_line(l, fonts, size, cmaps)[1] for l in lines]
        wmax = max(b[2] - b[0] for b in widths)
        if maxw and wmax > maxw:
            scale = max(min_scale, maxw / wmax)
            size *= scale
            item["shrunk_to"] = round(scale, 3)
            widths = [measure_line(l, fonts, size, cmaps)[1] for l in lines]
            wmax = max(b[2] - b[0] for b in widths)
            if wmax > maxw + 1:
                item["warning"] = f"text {wmax:.0f}px wider than max_width {maxw}px at min_scale"
        # placement: reuse the old baseline and alignment
        if ib is not None:
            _, rb = measure_line(ref, fonts, size, cmaps)
            base_y = y0 + ib[3] - rb[3]
            anchor_x = {"left": x0 + ib[0], "center": x0 + (ib[0] + ib[2]) / 2, "right": x0 + ib[2]}
        else:
            base_y = y1 - (y1 - y0) * 0.25
            anchor_x = {"left": x0, "center": (x0 + x1) / 2, "right": x1}
        align = e.get("align", "center")
        if "center_x" in e:
            anchor_x["center"] = e["center_x"]
        lead = size * e.get("leading", 1.25)
        n = len(lines)
        if n > 1:
            base_y -= lead * (n - 1) / 2  # keep the block centred on the old line
        runs_out = []
        for li, (line, b) in enumerate(zip(lines, widths)):
            lw = b[2] - b[0]
            if align == "left":
                ox = anchor_x["left"] - b[0]
            elif align == "right":
                ox = anchor_x["right"] - b[2]
            else:
                ox = anchor_x["center"] - (b[0] + b[2]) / 2
            oy = base_y + li * lead
            draw_jobs.append(((ox, oy), line, fonts, size, cmaps, color))
            runs_out.append({"text": line, "bbox": [int(ox + b[0]), int(oy + b[1]), int(ox + b[2]) + 1, int(oy + b[3]) + 1]})
        item.update({"lines": runs_out, "size_px": round(size, 1), "color": color,
                     "font": {k: Path(v["file"]).name + (f":{v.get('index', 0)}" if v.get("index") else "")
                              for k, v in fonts.items() if k != "math"},
                     "font_family": {k: (v.get("family") or Path(v["file"]).stem) for k, v in fonts.items() if k != "math"}})
        item["bbox"] = [min(r["bbox"][0] for r in runs_out), min(r["bbox"][1] for r in runs_out),
                        max(r["bbox"][2] for r in runs_out), max(r["bbox"][3] for r in runs_out)]
        for k in ("extra",):
            if k in e:
                item.update(e[k])
        items.append(item)
    img = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for origin, line, fonts, size, cmaps, color in draw_jobs:
        draw_line(d, origin, line, fonts, size, cmaps, color)
    fig = (base / plan.get("output", "figure.png")).resolve()
    fig.parent.mkdir(parents=True, exist_ok=True)
    img.save(fig)
    check = {"source": plan["source"], "figure": str(fig), "image_size": list(img.size),
             "items": items, "total_changes": len(items)}
    if skipped:
        check["left_unchanged"] = skipped
    check.update(plan.get("check_extra", {}))
    cpath = (base / plan.get("check", "labels_check.json")).resolve()
    cpath.write_text(json.dumps(check, ensure_ascii=False, indent=1))
    print(json.dumps({"figure": str(fig), "check": str(cpath),
                      "items": [{k: i.get(k) for k in ("id", "action", "size_px", "color", "bbox", "warning", "shrunk_to", "background_fill")} for i in items]},
                     ensure_ascii=False))


# ---------------------------------------------------------------- OCR
def tesseract_lines(img, lang=None, psm=11, scale=2):
    if not shutil.which("tesseract"):
        return None
    lang = lang or ("chi_sim+eng" if "chi_sim" in subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True).stdout else "eng")
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"g04_ocr_{os.getpid()}.png"
    im = img.convert("L")
    if scale != 1:
        im = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
    im.save(tmp)
    tsv = subprocess.run(["tesseract", str(tmp), "-", "-l", lang, "--psm", str(psm), "-c", "tessedit_create_tsv=1"],
                         capture_output=True, text=True, timeout=300).stdout
    tmp.unlink(missing_ok=True)
    lines = {}
    for row in tsv.splitlines()[1:]:
        c = row.split("\t")
        if len(c) < 12 or not c[11].strip() or float(c[10]) < 0:
            continue
        key = (c[2], c[3], c[4])
        x, y, w, h = (int(int(v) / scale) for v in c[6:10])
        L = lines.setdefault(key, {"words": []})
        L["words"].append({"text": c[11], "box": [x, y, x + w, y + h], "conf": float(c[10])})
    out = []
    for L in lines.values():
        ws = L["words"]
        txt = ""
        for w in ws:
            if txt and not (is_cjk(txt[-1]) and is_cjk(w["text"][0])):
                txt += " "
            txt += w["text"]
        out.append({"text": txt, "box": [min(w["box"][0] for w in ws), min(w["box"][1] for w in ws),
                                         max(w["box"][2] for w in ws), max(w["box"][3] for w in ws)],
                     "conf": round(sum(w["conf"] for w in ws) / len(ws), 1), "words": ws})
    out.sort(key=lambda l: (l["box"][1] // 20, l["box"][0]))
    return out


def norm(s):
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", "", s).replace("−", "-").lower()


def exact_readback(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def contained(inner, outer):
    ix = max(0, min(inner[2], outer[2]) - max(inner[0], outer[0]))
    iy = max(0, min(inner[3], outer[3]) - max(inner[1], outer[1]))
    area = max(1, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return ix * iy / area


def multi_pass_lines(img, lang=None):
    """Full-image OCR (psm 3 and 11) plus overlapping tiles (finds short isolated labels such as Yes/No)."""
    passes = []
    for rank, psm in enumerate((11, 3)):
        r = tesseract_lines(img, lang, psm=psm)
        if r is None:
            return None
        for L in r:
            L["rank"] = rank
        passes += r
    W, H = img.size
    tw, th = min(W, 1000), min(H, 900)
    for y in range(0, max(1, H - th // 3), max(1, th * 2 // 3)):
        for x in range(0, max(1, W - tw // 3), max(1, tw * 2 // 3)):
            tile = img.crop((x, y, min(W, x + tw), min(H, y + th)))
            for L in tesseract_lines(tile, lang, psm=11) or []:
                L["box"] = [L["box"][0] + x, L["box"][1] + y, L["box"][2] + x, L["box"][3] + y]
                for w in L["words"]:
                    w["box"] = [w["box"][0] + x, w["box"][1] + y, w["box"][2] + x, w["box"][3] + y]
                L["rank"] = 2
                passes.append(L)
    passes = [L for L in passes if L["conf"] >= 30 and re.search(r"\w", L["text"])]
    passes.sort(key=lambda L: (L["rank"], -L["conf"]))
    kept = []
    for L in passes:
        if any(contained(L["box"], K["box"]) > 0.5 or contained(K["box"], L["box"]) > 0.5 for K in kept):
            continue
        kept.append(L)
    for L in kept:
        L.pop("rank", None)
    kept.sort(key=lambda l: (l["box"][1] // 20, l["box"][0]))
    return kept


def cmd_scan(a):
    img = Image.open(a.image).convert("RGB")
    lines = multi_pass_lines(img, a.lang)
    if lines is None:
        print(json.dumps({"error": "tesseract not installed; locate text by ink components and crops"})); return
    res = {"image_size": list(img.size), "lines": lines}
    if a.find:
        hits = []
        for target in a.find:
            t = norm(target)
            for L in lines:
                ws = L["words"]
                for i in range(len(ws)):
                    acc = ""
                    for j in range(i, len(ws)):
                        acc += norm(ws[j]["text"])
                        r = difflib.SequenceMatcher(None, acc, t).ratio()
                        if r >= a.min_ratio and (len(acc) >= len(t) * 0.6):
                            box = [min(w["box"][0] for w in ws[i:j + 1]), min(w["box"][1] for w in ws[i:j + 1]),
                                   max(w["box"][2] for w in ws[i:j + 1]), max(w["box"][3] for w in ws[i:j + 1])]
                            hits.append({"find": target, "ocr": " ".join(w["text"] for w in ws[i:j + 1]),
                                         "ratio": round(r, 2), "box": box, "line": L["text"], "line_box": L["box"]})
                        if len(acc) > len(t) * 1.6:
                            break
        # keep best non-overlapping hit per location
        hits.sort(key=lambda h: -h["ratio"])
        kept = []
        for h in hits:
            if not any(h["find"] == k["find"] and not (h["box"][2] < k["box"][0] or k["box"][2] < h["box"][0] or h["box"][3] < k["box"][1] or k["box"][3] < h["box"][1]) for k in kept):
                kept.append(h)
        res["hits"] = kept
    s = json.dumps(res, ensure_ascii=False, indent=None)
    if a.out:
        Path(a.out).write_text(s)
        print(json.dumps({"lines": len(lines), "hits": res.get("hits")}, ensure_ascii=False, indent=1))
        for L in lines:
            print(L["box"], L["text"])
    else:
        print(s)


def find_hits(lines, target, min_ratio=0.75):
    t = norm(target); hits = []
    for L in lines:
        ws = L["words"]
        for i in range(len(ws)):
            acc = ""
            for j in range(i, len(ws)):
                acc += norm(ws[j]["text"])
                r = difflib.SequenceMatcher(None, acc, t).ratio()
                if r >= min_ratio and len(acc) >= len(t) * 0.6:
                    hits.append({"ocr": " ".join(w["text"] for w in ws[i:j + 1]), "ratio": round(r, 2),
                                 "box": [min(w["box"][0] for w in ws[i:j + 1]), min(w["box"][1] for w in ws[i:j + 1]),
                                         max(w["box"][2] for w in ws[i:j + 1]), max(w["box"][3] for w in ws[i:j + 1])],
                                 "line": L["text"]})
                if len(acc) > len(t) * 1.6:
                    break
    hits.sort(key=lambda h: -h["ratio"])
    kept = []
    for h in hits:
        b = h["box"]
        if not any(not (b[2] < k["box"][0] or k["box"][2] < b[0] or b[3] < k["box"][1] or k["box"][3] < b[1]) for k in kept):
            kept.append(h)
    return kept


def cmd_edit(a):
    """Whole-string rewrites and deletions located by OCR: plan (new or appended) + apply + verify."""
    img = Image.open(a.image).convert("RGB")
    lines = multi_pass_lines(img)
    if lines is None:
        raise SystemExit("tesseract missing: build plan.json by hand (see SKILL.md)")
    pp = Path(a.plan)
    if a.append and pp.is_file():
        plan = json.loads(pp.read_text())
    else:
        plan = {"source": str(Path(a.image).resolve()), "output": a.figure, "check": a.check, "edits": []}
    jobs = [(x.split("=>", 1)[0], x.split("=>", 1)[1], "replace") for x in (a.line or [])]
    jobs += [(x, "", "delete") for x in (a.delete or [])]
    report = []
    for k, (old, new, act) in enumerate(jobs, 1):
        hits = find_hits(lines, old, 0.6)
        if not hits:
            report.append({"find": old, "status": "NOT FOUND: give the box by hand (scan prints every OCR line)"}); continue
        best = hits[0]["ratio"]
        use = [h for h in hits if h["ratio"] >= max(0.8, best - 0.05)] if a.all else hits[:1]
        for n, h in enumerate(use, 1):
            b = h["box"]
            e = {"id": f"E{k}" + (f"_{n}" if len(use) > 1 else ""), "action": act, "original_text": old,
                 "text": new if act == "replace" else "",
                 "box": [max(0, b[0] - 4), max(0, b[1] - 6), min(img.size[0], b[2] + 4), min(img.size[1], b[3] + 6)],
                 "extra": {"ocr_match": h["ocr"], "match_ratio": h["ratio"]}}
            if act == "replace":
                e.update({"align": "left" if abs(len(new) - len(old)) <= 1 else "center",
                          "center_x": (b[0] + b[2]) / 2, "max_width": "auto", "min_scale": 0.9, "style": a.style})
            plan["edits"].append(e)
            report.append({"id": e["id"], "find": old, "ocr": h["ocr"], "ratio": h["ratio"], "box": e["box"]})
    pp.parent.mkdir(parents=True, exist_ok=True)
    pp.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    print(json.dumps({"plan": str(pp), "located": report}, ensure_ascii=False, indent=1))
    class A: pass
    x = A(); x.plan = str(pp)
    cmd_apply(x); cmd_verify(x)


def cmd_verify(a):
    plan_path = Path(a.plan).resolve()
    plan = json.loads(plan_path.read_text()); base = plan_path.parent
    src = np.asarray(Image.open((base / plan["source"]).resolve()).convert("RGB")).astype(int)
    fig_im = Image.open((base / plan.get("output", "figure.png")).resolve()).convert("RGB")
    fig = np.asarray(fig_im).astype(int)
    cpath = (base / plan.get("check", "labels_check.json")).resolve()
    check = json.loads(cpath.read_text())
    report = {"size_unchanged": list(fig_im.size) == [src.shape[1], src.shape[0]]}
    if report["size_unchanged"]:
        changed = np.any(src != fig, axis=2)
        allowed = np.zeros_like(changed)
        for e in plan["edits"]:
            x0, y0, x1, y1 = e.get("authorized_box", e["box"])
            allowed[y0:y1, x0:x1] = True
        for x0,y0,x1,y1 in plan.get("protected_boxes", []):
            allowed[y0:y1, x0:x1] = False
        report["changed_pixels_outside_edits"] = int((changed & ~allowed).sum())
        report["changed_pixels_total"] = int(changed.sum())
    crops = base / "verify_crops"; crops.mkdir(exist_ok=True)
    for it in check["items"]:
        box = it.get("bbox") or it["edit_box"]
        x0, y0, x1, y1 = box
        m = 12
        crop = fig_im.crop((max(0, x0 - m), max(0, y0 - m), x1 + m, y1 + m))
        crop.save(crops / f"{it['id']}.png")
        if it["action"] == "delete":
            eb = it["edit_box"]
            reg = fig[eb[1]:eb[3], eb[0]:eb[2]]
            old = src[eb[1]:eb[3], eb[0]:eb[2]]
            it["verified"] = bool(np.abs(reg - old).max() > 24)
            it["verification"] = "old ink replaced by interpolated background" if it["verified"] else "region unchanged"
            continue
        if shutil.which("tesseract"):
            want = "".join(l["text"] for l in it.get("lines", [])) or it["corrected_text"]
            lang = "chi_sim+eng" if any(is_cjk(c) for c in want) else "eng"
            ocr = []
            for l in it.get("lines", []):
                bx = l["bbox"]
                c = fig_im.crop((max(0, bx[0] - m), max(0, bx[1] - m), bx[2] + m, bx[3] + m))
                c = c.resize((c.width * 3, c.height * 3), Image.LANCZOS)
                tmp = crops / f"_{it['id']}.png"; c.save(tmp)
                txt = subprocess.run(["tesseract", str(tmp), "-", "-l", lang, "--psm", "7"], capture_output=True, text=True).stdout.strip()
                if len(norm(l["text"])) <= 3 and norm(txt) != norm(l["text"]):
                    t10 = subprocess.run(["tesseract", str(tmp), "-", "-l", lang, "--psm", "10"], capture_output=True, text=True).stdout.strip()
                    if norm(t10) == norm(l["text"]):
                        txt = t10
                tmp.unlink(missing_ok=True); ocr.append(txt)
            got = "".join(ocr)
            r = difflib.SequenceMatcher(None, norm(got), norm(want)).ratio()
            it["ocr_readback"] = " / ".join(ocr); it["ocr_similarity"] = round(r, 2)
            it["verified"] = exact_readback(got) == exact_readback(want) and bool(want.strip())
            it["verification"] = "Exact scientific OCR readback (NFC; layout whitespace collapsed). Check crop when unresolved."
        else:
            it["verified"] = None; it["verification"] = "no OCR available; inspect verify_crops"
    check["verification"] = report
    cpath.write_text(json.dumps(check, ensure_ascii=False, indent=1))
    print(json.dumps({"report": report, "items": [{k: i.get(k) for k in ("id", "ocr_readback", "ocr_similarity", "verified")} for i in check["items"]]}, ensure_ascii=False, indent=1))


def token_box(arr, wbox, word, token):
    """Sub-box of `token` inside an OCR word box: proportional estimate snapped to empty ink columns."""
    x0, y0, x1, y1 = wbox
    i = word.lower().find(token.lower())
    if i < 0:
        return list(wbox)
    f = ImageFont.truetype(resolve_fonts().get("latin_sans", {}).get("file", "DejaVuSans.ttf"), 40)
    tot = f.getlength(word) or 1
    a = x0 + (x1 - x0) * f.getlength(word[:i]) / tot
    b = x0 + (x1 - x0) * f.getlength(word[:i + len(token)]) / tot
    reg = arr[y0:y1, x0:x1]
    bg, _ = interp_background(arr, wbox, "auto")
    ink = ink_mask(reg, bg).sum(axis=0)
    gaps = [x0 + k for k, v in enumerate(ink) if v == 0]
    def snap(x, default):
        near = [g for g in gaps if abs(g - x) <= 8]
        return min(near, key=lambda g: abs(g - x)) if near else default
    a = x0 if i == 0 else snap(a, int(a))
    b = x1 if i + len(token) >= len(word) else snap(b, int(b))
    return [int(a), y0, int(b), y1]


def pad_box(b, p, size):
    return [max(0, b[0] - p), max(0, b[1] - p), min(size[0], b[2] + p), min(size[1], b[3] + p)]


def run_pipeline(plan_path):
    class A: pass
    a = A(); a.plan = str(plan_path)
    cmd_apply(a); cmd_verify(a)


def cmd_replace(a):
    """Token correction: find every OCR word containing OLD, plan a token edit, apply, verify."""
    img = Image.open(a.image).convert("RGB"); arr = np.asarray(img).astype(float)
    lines = multi_pass_lines(img)
    if lines is None:
        raise SystemExit("tesseract missing: build plan.json by hand (see SKILL.md)")
    pairs = [p.split("=>", 1) for p in a.pair]
    edits, lookalikes, fuzzy = [], [], []
    for old, new in pairs:
        k = 0
        for L in lines:
            for w in L["words"]:
                t = w["text"]
                if old.lower() in t.lower():
                    k += 1
                    tb = token_box(arr, w["box"], t, old)
                    edits.append({"id": f"{re.sub(r'[^A-Za-z0-9]+', '_', old)}_{k}", "original_text": old, "text": new,
                                  "box": [max(0, tb[0] - 1), max(0, tb[1] - 5), min(img.size[0], tb[2] + 1),
                                          min(img.size[1], tb[3] + 5)],
                                  "max_width": "ink", "align": "left", "style": a.style,
                                  "extra": {"context_line": L["text"], "context_box": L["box"]}})
                else:
                    r = difflib.SequenceMatcher(None, norm(t), norm(old)).ratio()
                    if r >= 0.6:
                        (fuzzy if r >= 0.85 else lookalikes).append({"text": t, "box": w["box"], "line": L["text"], "similarity": round(r, 2)})
    plan = {"source": str(Path(a.image).resolve()), "output": a.figure, "check": a.check, "edits": edits,
            "check_extra": {"untouched_lookalikes": lookalikes, "ocr_uncertain_matches": fuzzy}}
    pp = Path(a.plan); pp.parent.mkdir(parents=True, exist_ok=True)
    pp.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    print(f"plan: {pp} with {len(edits)} edits; look-alikes kept: {[l['text'] for l in lookalikes]}; "
          f"uncertain OCR matches to inspect: {[(f['text'], f['box']) for f in fuzzy]}")
    run_pipeline(pp)


def cmd_skeleton(a):
    """Plan skeleton for relabeling/translation: one edit per OCR line, text left null for you to fill."""
    img = Image.open(a.image).convert("RGB")
    lines = multi_pass_lines(img)
    if lines is None:
        raise SystemExit("tesseract missing: build plan.json by hand (see SKILL.md)")
    edits = []
    for i, L in enumerate(lines, 1):
        edits.append({"id": f"L{i:02d}", "original_text": L["text"], "text": None, "box": pad_box(L["box"], 6, img.size),
                      "align": "center", "center_x": "auto", "max_width": "auto", "wrap": True, "style": a.style,
                      "extra": {}})
    plan = {"source": str(Path(a.image).resolve()), "output": a.figure, "check": a.check, "edits": edits}
    Path(a.plan).parent.mkdir(parents=True, exist_ok=True)
    Path(a.plan).write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    print(f"wrote {a.plan}: fill \"text\" for each line to change (null = leave unchanged); OCR text may be misread,"
          " so correct original_text when you know it.")
    for e in edits:
        print(e["id"], e["box"], repr(e["original_text"]))


# ---------------------------------------------------------------- glossary translation
GREEK = set("αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ∇∂")


def glossary_pairs(obj):
    """(en, zh) pairs and keep-English strings from any glossary JSON layout."""
    pairs, keep = [], []
    def has_cjk(v):
        return isinstance(v, str) and any(is_cjk(c) for c in v)
    def latin(v):
        return isinstance(v, str) and re.search(r"[A-Za-z]", v) and not has_cjk(v)
    def walk(o, key=""):
        if isinstance(o, dict):
            vals = [v for v in o.values() if isinstance(v, str)]
            en = [v for v in vals if latin(v)]; zh = [v for v in vals if has_cjk(v)]
            if en and zh and len(vals) <= 6:
                ek = next((k for k in o if k.lower() in ("en", "english", "source", "source_en", "term_en", "term")), None)
                zk = next((k for k in o if k.lower() in ("zh", "chinese", "target", "target_zh", "term_zh", "cn")), None)
                pairs.append((o[ek] if ek and latin(o[ek]) else en[0], o[zk] if zk and has_cjk(o[zk]) else zh[0]))
                return
            for k, v in o.items():
                if latin(k) and has_cjk(v):
                    pairs.append((k, v))
                elif latin(k) and isinstance(v, str) and v == k:
                    keep.append(k)
                else:
                    walk(v, k)
        elif isinstance(o, list):
            if len(o) == 2 and latin(o[0]) and has_cjk(o[1]):
                pairs.append((o[0], o[1])); return
            if "keep" in key.lower() or "english" in key.lower() and all(isinstance(v, str) for v in o):
                keep.extend(v for v in o if isinstance(v, str) and latin(v))
            else:
                for v in o:
                    walk(v, key)
    walk(obj)
    keep += [e for e, z in pairs if norm(e) == norm(z)]
    pairs = [(e, z) for e, z in pairs if norm(e) != norm(z)]
    return sorted(set(pairs), key=lambda p: -len(p[0])), sorted(set(keep), key=len, reverse=True)


def formula_like(t):
    letters = re.findall(r"[A-Za-z]{2,}", t)
    nonspace = re.sub(r"\s", "", t)
    if nonspace and sum(c.isalpha() and c.isascii() for c in nonspace) < 0.5 * len(nonspace):
        return True
    return (any(c in GREEK for c in t) and len(letters) <= 1) or ("=" in t and len(letters) <= 2) \
        or ("←" in t) or not re.search(r"[A-Za-z]{2,}", t)


def translate_text(t, pairs, keep):
    """Greedy longest-first glossary substitution (exact, then fuzzy for OCR misreads); returns text and sources."""
    src = re.sub(r"\s+", " ", t).strip()
    out, sources, protected = src, [], []
    for k in keep:
        if re.search(r"(?<![A-Za-z])" + re.escape(k) + r"(?![A-Za-z])", out):
            sources.append({"term": k, "source": "keep_english"}); protected.append(k)
    for en, zh in pairs:
        pat = re.compile(r"(?<![A-Za-z])" + re.escape(en).replace(r"\ ", r"\s+") + r"(?![A-Za-z])", re.I)
        if pat.search(out) and not any(norm(en) in norm(k) for k in protected):
            out = pat.sub(zh, out); sources.append({"term": en, "zh": zh, "source": "glossary"})
            continue
        n = len(en.split())
        if n < 2 and len(en) < 6:
            continue
        words = out.split(" ")
        for i in range(0, max(0, len(words) - n + 1)):
            win = " ".join(words[i:i + n])
            if re.search(r"[A-Za-z]", win) and difflib.SequenceMatcher(None, norm(win), norm(en)).ratio() >= 0.86:
                out = " ".join(words[:i] + [zh] + words[i + n:])
                sources.append({"term": en, "zh": zh, "source": "glossary", "ocr_read": win}); break
    rest = out
    for k in keep:
        rest = re.sub(r"(?<![A-Za-z])" + re.escape(k) + r"(?![A-Za-z])", " ", rest)
    left = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]+", rest) if not (len(w) <= 2 and w.islower())]
    return out, sources, left


def cjk_spacing(t, space=True):
    t = re.sub(r"(?<=[　-鿿＀-￯])\s+(?=[　-鿿＀-￯])", "", t)
    t = re.sub(r"(?<=[一-鿿])\s*:\s*", "：", t)
    t = re.sub(r"(?<=[一-鿿])\s*,\s*(?=[一-鿿])", "，", t)
    t = re.sub(r"\(\s*([^()]*[一-鿿][^()]*)\s*\)", r"（\1）", t)
    if space:
        t = re.sub(r"(?<=[一-鿿])(?=[A-Za-z0-9θεηλμσ])", " ", t)
        t = re.sub(r"(?<=[A-Za-z0-9θεηλμσ])(?=[一-鿿])", " ", t)
    return re.sub(r" {2,}", " ", t).strip()


def group_blocks(lines):
    """Merge OCR lines stacked inside one label (vertical gap < 0.9 line height, centres aligned)."""
    blocks = []
    for L in sorted(lines, key=lambda l: (l["box"][1], l["box"][0])):
        x0, y0, x1, y1 = L["box"]; h = y1 - y0; cx = (x0 + x1) / 2
        for B in blocks:
            bx0, by0, bx1, by1 = B["box"]; last = B["lines"][-1]["box"]
            if 0 <= y0 - last[3] < 0.9 * h and abs(cx - (bx0 + bx1) / 2) < 0.25 * max(bx1 - bx0, x1 - x0) \
                    and abs(h - (last[3] - last[1])) < 0.35 * h:
                B["lines"].append(L); B["box"] = [min(bx0, x0), min(by0, y0), max(bx1, x1), max(by1, y1)]
                break
        else:
            blocks.append({"lines": [L], "box": list(L["box"])})
    for B in blocks:
        B["text"] = " ".join(l["text"] for l in B["lines"])
    return blocks


def cmd_translate(a):
    """Glossary translation: OCR -> label blocks -> glossary substitution -> apply -> same-level sizes -> verify -> finish."""
    img = Image.open(a.image).convert("RGB")
    lines = multi_pass_lines(img)
    if lines is None:
        raise SystemExit("tesseract missing: build plan.json by hand (see SKILL.md)")
    pairs, keep = glossary_pairs(json.loads(Path(a.terms).read_text()))
    blocks = group_blocks(lines)
    edits, untranslated, kept_lines, suspicious = [], [], [], []
    overrides = dict(x.split("=", 1) for x in (a.set or []))
    for i, B in enumerate(sorted(blocks, key=lambda b: (b["box"][1] // 20, b["box"][0])), 1):
        t = B["text"]; bid = f"L{i:02d}"
        base = {"id": bid, "source_en": t, "bbox_original": B["box"]}
        if formula_like(t) and bid not in overrides:
            kept_lines.append(dict(base, target_zh=t, term_source="formula", needs_confirmation=False)); continue
        out, sources, left = translate_text(t, pairs, keep)
        if not any(s["source"] == "glossary" for s in sources) and len(re.findall(r"[A-Za-z]", t)) < 4 \
                and not any(norm(k) == norm(t) for k in keep):
            kept_lines.append(dict(base, target_zh=t, term_source="unrecognised_ocr_fragment", needs_confirmation=False))
            continue
        if not any(s["source"] == "glossary" for s in sources):
            kind = "keep_english" if sources and not left else "needs_confirmation"
            kept_lines.append(dict(base, target_zh=t, term_source=kind, needs_confirmation=kind != "keep_english"))
            if kind != "keep_english":
                untranslated.append({"id": bid, "text": t, "reason": "not in glossary; kept English"})
            continue
        if left:
            sources.append({"term": " ".join(left), "source": "needs_confirmation"})
            untranslated.append({"id": bid, "text": " ".join(left), "reason": "not in glossary; kept English"})
        out = cjk_spacing(out, not a.no_space)
        if bid in overrides:
            out = overrides[bid]
        else:
            odd = [w for w in out.split(" ") if not any(is_cjk(c) for c in w) and
                   (re.fullmatch(r"[0-9A-Za-z]", w) or re.search(r"[^\x20-\x7e]", w))]
            if odd:
                suspicious.append((bid, t, out, odd))
        edits.append({"id": bid, "original_text": B["lines"][0]["text"] if len(B["lines"]) > 1 else t, "text": out,
                      "box": pad_box(B["box"], 6, img.size), "align": "center", "center_x": "auto",
                      "max_width": "auto", "wrap": True, "style": a.style,
                      "extra": {"source_en": t, "target_zh": out, "term_source": sources,
                                "needs_confirmation": bool(left),
                                "line_height": float(np.median([l["box"][3] - l["box"][1] for l in B["lines"]]))}})
    plan = {"source": str(Path(a.image).resolve()), "output": a.figure, "check": a.check, "edits": edits,
            "check_extra": {"unchanged_labels": kept_lines, "untranslated": untranslated,
                            "glossary_entries_used": len(pairs), "keep_english": keep}}
    pp = Path(a.plan); pp.parent.mkdir(parents=True, exist_ok=True)
    pp.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    class A: pass
    x = A(); x.plan = str(pp)
    cmd_apply(x)
    # one size per level: each level takes the median fitted size of its labels; a level whose labels overflow
    # their shape is shrunk until they fit
    chk = json.loads(Path(plan["check"]).read_text())
    sizes = {it["id"]: it["size_px"] for it in chk["items"] if it.get("size_px")}
    # levels: link two labels when their fitted sizes are within 12%, or when they sit in shapes of the same
    # width (same node type) and their sizes are within 25% (descenders and symbols skew the fitted size)
    arr0 = np.asarray(img).astype(float)
    span = {}
    for e in edits:
        l, r = free_span(arr0, e["box"]); span[e["id"]] = r - l
    # a label is enclosed by a shape when its text fills a fair part of the free span around it
    enclosed = {e["id"]: (e["box"][2] - e["box"][0]) > 0.25 * span[e["id"]] and span[e["id"]] < 0.6 * img.size[0]
                for e in edits}
    groups = []
    for k in sorted(sizes, key=lambda k: -sizes[k]):
        for g in groups:
            top = max(sizes[m] for m in g)
            same_shape = enclosed[k] and any(enclosed[m] and abs(span[k] - span[m]) <= 0.08 * max(span[k], span[m])
                                             for m in g)
            if sizes[k] >= 0.88 * top or (same_shape and sizes[k] >= 0.75 * top):
                g.append(k); break
        else:
            groups.append([k])
    def set_sizes(level_size):
        for gi, g in enumerate(groups):
            for e in edits:
                if e["id"] in g:
                    e["size"] = level_size[gi]; e["extra"]["size_level"] = gi + 1
                    e["min_scale"] = 1.0
        pp.write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    level = [float(np.median([sizes[k] for k in g])) for g in groups]
    set_sizes(level)
    cmd_apply(x)
    chk = json.loads(Path(plan["check"]).read_text())
    over = {it["id"] for it in chk["items"] if it.get("warning")}
    if over:
        # shrink a level until its widest label fits (re-measured by apply, at most 3 rounds)
        for _ in range(3):
            for gi, g in enumerate(groups):
                if over & set(g):
                    level[gi] *= 0.93
            set_sizes(level); cmd_apply(x)
            chk = json.loads(Path(plan["check"]).read_text())
            over = {it["id"] for it in chk["items"] if it.get("warning")}
            if not over:
                break
    cmd_apply(x); cmd_verify(x)
    chk = json.loads(Path(plan["check"]).read_text())
    for it in chk["items"]:
        it["fits_in_shape"] = not it.get("warning")
        it.setdefault("font_files", it.get("font"))
    Path(plan["check"]).write_text(json.dumps(chk, ensure_ascii=False, indent=1))
    print(f"plan {pp}: {len(edits)} translated labels, {len(kept_lines)} left unchanged "
          f"(formula/keep_english/needs_confirmation), untranslated: {[u['text'] for u in untranslated]}")
    for e in edits:
        print(e["id"], repr(e["extra"]["source_en"]), "->", repr(e["text"]))
    for k in kept_lines:
        print(k["id"], repr(k["source_en"]), "unchanged:", k["term_source"])
    for bid, t, out, odd in suspicious:
        print(f"CHECK {bid}: OCR text {t!r} kept the non-glossary token(s) {odd} -> {out!r}. OCR often reads "
              "θ as 0/8, ε as €/e, η as n, ∇ as V, − as -. Compare with the literals in task.md; if wrong, re-run "
              f"translate with --set \"{bid}=<exact Chinese label>\" (repeatable).")


def cmd_finish(a):
    case = json.loads(Path(a.case).read_text())
    root = Path(case.get("output_root", "/app/output"))
    res = {"case_id": case["case_id"]}
    missing = []
    for k, spec in case.get("output_contract", {}).items():
        v = spec.get("value", k) if isinstance(spec, dict) else spec
        res[k] = v
        if isinstance(spec, dict) and spec.get("type") == "path" and not (root / v).exists():
            missing.append(str(root / v))
    if a.extra:
        res.update(json.loads(a.extra))
    root.mkdir(parents=True, exist_ok=True)
    (root / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps({"result": res, "missing_files": missing}, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    f = sp.add_parser("fonts"); f.add_argument("--rules"); f.set_defaults(fn=cmd_fonts)
    s = sp.add_parser("scan"); s.add_argument("image"); s.add_argument("--find", nargs="*"); s.add_argument("--out")
    s.add_argument("--lang"); s.add_argument("--min-ratio", type=float, default=0.75); s.set_defaults(fn=cmd_scan)
    ap = sp.add_parser("apply"); ap.add_argument("plan"); ap.set_defaults(fn=cmd_apply)
    v = sp.add_parser("verify"); v.add_argument("plan"); v.set_defaults(fn=cmd_verify)
    for name, fn in (("replace", cmd_replace), ("skeleton", cmd_skeleton)):
        r = sp.add_parser(name); r.add_argument("image")
        if name == "replace":
            r.add_argument("--pair", action="append", required=True, help="OLD=>NEW (repeat)")
        r.add_argument("--style", default="sans", choices=["sans", "serif"])
        r.add_argument("--plan", default="/app/work/plan.json")
        r.add_argument("--figure", default="/app/output/figure.png")
        r.add_argument("--check", default="/app/output/labels_check.json")
        r.set_defaults(fn=fn)
    ed = sp.add_parser("edit"); ed.add_argument("image")
    ed.add_argument("--line", action="append", help="'OLD STRING=>NEW STRING' rewrite (repeat)")
    ed.add_argument("--delete", action="append", help="label text to delete (repeat)")
    ed.add_argument("--all", action="store_true", help="every occurrence, not only the best match")
    ed.add_argument("--append", action="store_true", help="add to the existing plan (e.g. after replace)")
    ed.add_argument("--style", default="sans", choices=["sans", "serif"])
    ed.add_argument("--plan", default="/app/work/plan.json"); ed.add_argument("--figure", default="/app/output/figure.png")
    ed.add_argument("--check", default="/app/output/labels_check.json"); ed.set_defaults(fn=cmd_edit)
    t = sp.add_parser("translate"); t.add_argument("image"); t.add_argument("--terms", default="/input/terms.json")
    t.add_argument("--style", default="serif", choices=["sans", "serif"]); t.add_argument("--no-space", action="store_true")
    t.add_argument("--set", action="append", help="ID=TEXT: exact new text for one label block (overrides OCR)")
    t.add_argument("--plan", default="/app/work/plan.json"); t.add_argument("--figure", default="/app/output/figure.png")
    t.add_argument("--check", default="/app/output/labels_check.json"); t.set_defaults(fn=cmd_translate)
    fi = sp.add_parser("finish"); fi.add_argument("--case", default="/input/case.json")
    fi.add_argument("--extra", help="JSON object of extra result.json fields"); fi.set_defaults(fn=cmd_finish)
    a = p.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
