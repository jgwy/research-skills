#!/usr/bin/env python3
"""Calibrated fluorescence micrograph montages with scale bars, without viewing any image.

  python3 microfig.py inspect [INPUT_DIR]        # images (size, mode, pages, percentiles) + metadata text
  python3 microfig.py render SPEC.json           # figure(s) + record + result.json + pixel verification
  python3 microfig.py bars FIGURE.png            # find existing solid scale bars in a supplied figure (length px)

Needs numpy and Pillow. matplotlib is not required. See ../SKILL.md for the spec format.
"""
import base64, io, json, math, os, re, subprocess, sys, xml.dom.minidom
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageSequence

IMG_EXT = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}
TXT_EXT = {".json", ".csv", ".txt", ".md", ".yaml", ".yml", ".xml", ".tsv", ".ini", ".py"}


# ----------------------------------------------------------------------------- image IO
def frames(path):
    """All pages of an image as numpy arrays (uint8/uint16/float; RGB as HxWx3)."""
    out = []
    with Image.open(path) as im:
        for fr in ImageSequence.Iterator(im):
            out.append(to_array(fr))
    return out


def to_array(fr):
    m = fr.mode
    if m in ("I;16", "I;16B", "I;16L", "I;16N"):
        return np.array(fr).astype(np.uint16)
    if m in ("I", "F"):
        return np.array(fr)
    if m in ("1", "L", "P") and m != "P":
        return np.array(fr.convert("L"))
    if m == "P":
        fr = fr.convert("RGB")
    if m in ("RGBA", "LA"):
        fr = fr.convert("RGB")
    if fr.mode not in ("RGB", "L"):
        fr = fr.convert("RGB")
    return np.array(fr)


def load_page(root, file, page):
    p = Path(file)
    if not p.is_absolute():
        p = Path(root) / p
    with Image.open(p) as im:
        n = getattr(im, "n_frames", 1)
        if page >= n:
            raise SystemExit(f"ERROR {p.name}: page {page} requested, file has {n} pages")
        im.seek(page)
        return to_array(im)


# ----------------------------------------------------------------------------- inspect
def inspect(input_dir="/input"):
    root = Path(input_dir)
    case = root / "case.json"
    if case.exists():
        c = json.loads(case.read_text(encoding="utf-8"))
        print("== case.json: case_id", c.get("case_id"), "| output_root", c.get("output_root"))
        print("   output_contract:", json.dumps(c.get("output_contract"), ensure_ascii=False))
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name == "case.json":
            continue
        ext = p.suffix.lower()
        if ext in IMG_EXT:
            try:
                with Image.open(p) as im:
                    n = getattr(im, "n_frames", 1)
                    dpi = im.info.get("dpi")
                    print(f"== IMAGE {p.relative_to(root)}  {im.size[0]}x{im.size[1]} (WxH) mode={im.mode} pages={n}"
                          + (f" file_dpi_tag={tuple(round(float(d), 1) for d in dpi)} (not specimen calibration)" if dpi else ""))
                    desc = im.info.get("description") or (im.tag_v2.get(270) if hasattr(im, "tag_v2") else None)
                    if desc:
                        print("   ImageDescription:", str(desc)[:600].replace("\n", " "))
                for i, a in enumerate(frames(p)[:24]):
                    if a.ndim == 3:
                        q = [np.percentile(a[..., k], [0.5, 50, 99.9]).round(1).tolist() for k in range(a.shape[2])]
                        print(f"   page {i}: {a.dtype} RGB per-band p0.5/p50/p99.9 = {q}")
                    else:
                        q = np.percentile(a, [0.1, 0.5, 50, 99.5, 99.9]).round(1).tolist()
                        print(f"   page {i}: {a.dtype} min={a.min()} max={a.max()} p0.1/p0.5/p50/p99.5/p99.9={q}")
            except Exception as e:  # noqa
                print(f"== IMAGE {p.name}: unreadable by Pillow ({e})")
        elif ext in TXT_EXT or p.stat().st_size < 4000:
            try:
                t = p.read_text(encoding="utf-8")
            except Exception:
                continue
            print(f"== TEXT {p.relative_to(root)} ({len(t)} chars)")
            print(t[:3000] + ("\n...[truncated]" if len(t) > 3000 else ""))
    print("\nNext: write /app/work/spec.json (see SKILL.md) and run: python3 <skill>/scripts/microfig.py render /app/work/spec.json")


# ----------------------------------------------------------------------------- fonts
def find_font(bold=False, cjk=False):
    names = []
    if cjk:
        names += ["NotoSansCJK-Bold.ttc" if bold else "NotoSansCJK-Regular.ttc", "NotoSansCJKsc-Regular.otf",
                  "wqy-microhei.ttc", "wqy-zenhei.ttc", "DroidSansFallbackFull.ttf"]
    names += ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
              "LiberationSans-Bold.ttf" if bold else "LiberationSans-Regular.ttf", "Arial.ttf", "Helvetica.ttc"]
    dirs = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"), "/Library/Fonts",
            "/System/Library/Fonts"]
    for n in names:
        for d in dirs:
            for p in Path(d).rglob(n) if Path(d).exists() else []:
                return str(p)
    try:
        q = "sans:lang=zh" if cjk else ("sans:bold" if bold else "sans")
        r = subprocess.run(["fc-match", "-f", "%{file}", q], capture_output=True, text=True, timeout=10)
        if r.stdout and Path(r.stdout).exists():
            return r.stdout
    except Exception:
        pass
    return None


_FONT_CACHE = {}


def font(px, bold=False, text=""):
    cjk = any(ord(ch) > 0x2E80 for ch in text)
    key = (px, bold, cjk)
    if key not in _FONT_CACHE:
        f = find_font(bold, cjk)
        try:
            _FONT_CACHE[key] = ImageFont.truetype(f, px) if f else ImageFont.load_default(size=px)
        except Exception:
            _FONT_CACHE[key] = ImageFont.load_default()
        _FONT_CACHE[key].path_used = f
    return _FONT_CACHE[key]


def text_size(draw, s, f):
    b = draw.textbbox((0, 0), s, font=f)
    return b[2] - b[0], b[3] - b[1], b


# ----------------------------------------------------------------------------- colour helpers
NAMED = {"gray": (255, 255, 255), "grey": (255, 255, 255), "white": (255, 255, 255), "red": (255, 0, 0),
         "green": (0, 255, 0), "blue": (0, 0, 255), "magenta": (255, 0, 255), "cyan": (0, 255, 255),
         "yellow": (255, 255, 0), "black": (0, 0, 0), "orange": (255, 128, 0)}


def rgb(c):
    if isinstance(c, (list, tuple)):
        return tuple(int(v) for v in c[:3])
    c = str(c).strip().lower()
    if c in NAMED:
        return NAMED[c]
    if c.startswith("#") and len(c) == 7:
        return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
    raise SystemExit(f"ERROR unknown colour {c!r}")


def hexc(t):
    return "#%02x%02x%02x" % tuple(t)


# ----------------------------------------------------------------------------- render
def render(spec_path):
    S = spec_path if isinstance(spec_path, dict) else json.loads(Path(spec_path).read_text(encoding="utf-8"))
    inp = Path(S.get("input_dir", "/input"))
    out = Path(S.get("output_dir", "/app/output"))
    out.mkdir(parents=True, exist_ok=True)
    dpi = float(S.get("dpi", 300))
    W = int(round(float(S.get("width_cm", 18)) / 2.54 * dpi)) if "width_px" not in S else int(S["width_px"])
    pt = lambda v: max(6, int(round(float(v) / 72 * dpi)))
    fs = pt(S.get("font_pt", 8))
    fs_letter = pt(S.get("letter_pt", 10))
    rows, cols = int(S["grid"]["rows"]), int(S["grid"]["cols"])
    panels = S["panels"]
    warnings, notes = [], []

    # ---- load every panel's source data (full frame, before crop) ----
    chan_cfg = S.get("channels", {})
    loaded = []
    for P in panels:
        layers = []
        if P.get("missing"):
            loaded.append(layers)
            continue
        for L in P["layers"]:
            a = load_page(inp, L["file"], int(L.get("page", 0)))
            if L.get("rgb") or (a.ndim == 3 and "band" not in L and not L.get("channel")):
                layers.append({"kind": "rgb", "data": a, "L": L})
            else:
                if a.ndim == 3:
                    a = a[..., int(L.get("band", 0))]
                layers.append({"kind": "mono", "data": a, "L": L})
        hs = {l["data"].shape[:2] for l in layers}
        if len(hs) != 1:
            raise SystemExit(f"ERROR panel {P['id']}: layers have different shapes {hs}; register/crop them first")
        loaded.append(layers)

    # ---- display windows (shared per channel name unless a window is given) ----
    pool = {}
    pooled_frames = set()
    for P, layers in zip(panels, loaded):
        for l in layers:
            if l["kind"] == "mono":
                ch = l["L"].get("channel", l["L"]["file"])
                key = (ch, l["L"]["file"], l["L"].get("page", 0), l["L"].get("band"))
                if key not in pooled_frames:
                    pool.setdefault(ch, []).append(l["data"])
                    pooled_frames.add(key)
    windows = {}
    for ch, arrs in pool.items():
        cfg = chan_cfg.get(ch, {})
        win = cfg.get("window")
        if isinstance(win, (list, tuple)) and len(win) == 2:
            windows[ch] = [float(win[0]), float(win[1])]
            how = "given"
        else:
            lo_p, hi_p = cfg.get("auto_percentiles", [0.5, 99.9])
            allv = np.concatenate([a.ravel() for a in arrs])
            windows[ch] = [float(np.percentile(allv, lo_p)), float(np.percentile(allv, hi_p))]
            how = f"auto shared: percentiles {lo_p}/{hi_p} pooled over {len(arrs)} image(s) of this channel"
        windows[ch].append(how)

    # ---- geometry ----
    def crop_of(P, shape):
        h, w = shape[:2]
        c = P.get("crop") or [0, 0, w, h]
        l, t, r, b = [int(round(v)) for v in c]
        if not (0 <= l < r <= w and 0 <= t < b <= h):
            raise SystemExit(f"ERROR panel {P['id']}: crop {c} outside image {w}x{h}")
        return l, t, r, b

    aspects = []
    for P, layers in zip(panels, loaded):
        if not layers:
            continue
        l, t, r, b = crop_of(P, layers[0]["data"].shape)
        px = float(P.get("pitch_um", 1)); py = float(P.get("pitch_y_um", px))
        aspects.append((b - t) / (r - l) if S.get("native_aspect") else ((b - t) * py) / ((r - l) * px))
    margin = int(round(dpi * 0.04))
    gap = int(S.get("gap_px", round(dpi * 0.04)))
    row_titles = S.get("row_titles") or []
    col_titles = S.get("col_titles") or []
    letters = S.get("panel_letters", "auto")
    left = margin + (int(fs * 1.6) if row_titles else 0)
    strip = int(max(fs, fs_letter) * 1.45) if (col_titles or letters) else 0
    cell_w = (W - left - margin - gap * (cols - 1)) / cols
    cell_h = cell_w * max(aspects)
    if S.get("cell_aspect"):
        cell_h = cell_w / float(S["cell_aspect"])
    row_h = strip + cell_h
    H = int(math.ceil(margin + rows * row_h + gap * (rows - 1) + margin))
    bg = rgb(S.get("background", "white"))
    canvas = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(canvas)
    svg = []  # (kind, attrs)
    texts = []  # for overlap checks: (bbox, owner)
    rec_panels, bars = [], []

    def put_text(x, y, s, size, color, anchor="la", bold=False, rotate=0, owner=""):
        f = font(size, bold, s)
        if rotate:
            tw, th, bb = text_size(draw, s, f)
            im = Image.new("RGBA", (tw + 4, th + bb[1] + 4), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((2, 2), s, font=f, fill=color)
            im = im.rotate(rotate, expand=True)
            canvas.paste(im, (int(x - im.width / 2), int(y - im.height / 2)), im)
            box = (x - im.width / 2, y - im.height / 2, x + im.width / 2, y + im.height / 2)
            svg.append(("text", dict(x=x, y=y, s=s, size=size, color=color, anchor="middle", bold=bold,
                                     transform=f"rotate({-rotate} {x:.1f} {y:.1f})", baseline="central")))
        else:
            draw.text((x, y), s, font=f, fill=color, anchor=anchor)
            box = draw.textbbox((x, y), s, font=f, anchor=anchor)
            ta = {"l": "start", "m": "middle", "r": "end"}[anchor[0]]
            base = {"a": "hanging", "t": "hanging", "m": "central", "s": "alphabetic", "b": "text-after-edge",
                    "d": "text-after-edge"}[anchor[1]]
            svg.append(("text", dict(x=x, y=y, s=s, size=size, color=color, anchor=ta, bold=bold, baseline=base)))
        texts.append((box, owner, s))
        return box

    letter_seq = (letters if isinstance(letters, list) else
                  [chr(ord("a") + i) for i in range(len(panels))] if letters in ("auto", True, "lower") else
                  [chr(ord("A") + i) for i in range(len(panels))] if letters == "upper" else [None] * len(panels))

    for i, (P, layers) in enumerate(zip(panels, loaded)):
        r_i, c_i = int(P["row"]), int(P["col"])
        cx0 = left + c_i * (cell_w + gap)
        cy0 = margin + r_i * (row_h + gap) + strip
        if not layers:
            ink = (70,70,70) if sum(bg) > 380 else (220,220,220)
            put_text(cx0 + cell_w / 2, cy0 + cell_h / 2, "Not acquired", fs, ink,
                     anchor="mm", owner="missing")
            if r_i == 0 and c_i < len(col_titles):
                put_text(cx0 + cell_w / 2, cy0 - strip / 2, col_titles[c_i], fs, ink, anchor="mm", owner="coltitle")
            if c_i == 0 and r_i < len(row_titles):
                put_text(margin + fs * .7, cy0 + cell_h / 2, row_titles[r_i], fs, ink,
                         rotate=90, owner="rowtitle")
            rec_panels.append({"panel":P["id"],"row":r_i,"col":c_i,"sample":P["sample"],
                               "missing_channels":P["missing"],"layers":[],"scalebar":None})
            continue
        l, t, r, b = crop_of(P, layers[0]["data"].shape)
        cw, ch_ = r - l, b - t
        px = float(P.get("pitch_um", 0) or 0); py = float(P.get("pitch_y_um", px or 1))
        yfac = 1.0 if S.get("native_aspect") or not px else py / px
        s = min(cell_w / cw, cell_h / (ch_ * yfac))
        if P.get("integer_zoom") and s >= 1:
            s = math.floor(s)
        dw, dh = max(1, int(round(cw * s))), max(1, int(round(ch_ * yfac * s)))
        sx, sy = dw / cw, dh / ch_  # actual displayed canvas px per native px
        ox = int(round(cx0 + (cell_w - dw) / 2)); oy = int(round(cy0 + (cell_h - dh) / 2))
        # compose
        acc = np.zeros((ch_, cw, 3), dtype=np.float64)
        lay_rec = []
        for l_ in layers:
            L = l_["L"]
            a = l_["data"][t:b, l:r]
            if l_["kind"] == "rgb":
                acc += a[..., :3].astype(np.float64)
                lay_rec.append({"file": L["file"], "page": int(L.get("page", 0)), "display": "pre-merged RGB, unchanged"})
            else:
                chn = L.get("channel", L["file"])
                lo, hi, how = windows[chn]
                col = np.array(rgb(L.get("color", chan_cfg.get(chn, {}).get("color", "gray"))), dtype=np.float64)
                v = np.clip((a.astype(np.float64) - lo) / max(hi - lo, 1e-12), 0, 1)
                acc += v[..., None] * col[None, None, :]
                lay_rec.append({"file": L["file"], "page": int(L.get("page", 0)), "channel": chn,
                                **({"band": int(L["band"])} if "band" in L else {}),
                                "color": hexc(rgb(L.get("color", chan_cfg.get(chn, {}).get("color", "gray")))),
                                "display_window": [round(lo, 3), round(hi, 3)], "window_source": how,
                                "mapping": "linear, clipped, additive merge" if len(layers) > 1 else "linear, clipped"})
        tile = Image.fromarray(np.clip(np.rint(acc), 0, 255).astype(np.uint8))
        rs = P.get("resample") or ("nearest" if s >= 1 else "box")
        RS = {"nearest": Image.NEAREST, "box": Image.BOX, "bilinear": Image.BILINEAR, "bicubic": Image.BICUBIC,
              "lanczos": Image.LANCZOS}[rs]
        tile = tile.resize((dw, dh), RS)
        for cov in P.get("cover", []):  # blank a burned-in old annotation, coordinates in source px
            (cl, ct, cr, cb), cc = cov["rect"], rgb(cov.get("color", "black"))
            ImageDraw.Draw(tile).rectangle([(cl - l) * sx, (ct - t) * sy, (cr - l) * sx - 1, (cb - t) * sy - 1], fill=cc)
        canvas.paste(tile, (ox, oy))
        buf = io.BytesIO(); tile.save(buf, "PNG")
        svg.append(("image", dict(x=ox, y=oy, w=dw, h=dh, b64=base64.b64encode(buf.getvalue()).decode(), id=P["id"])))
        prec = {"panel": P["id"], "letter": letter_seq[i] if i < len(letter_seq) else None, "row": r_i, "col": c_i,
                "layers": lay_rec, "crop_source_px_ltrb": [l, t, r, b], "crop_size_px": [cw, ch_],
                "displayed_rect_canvas_px": [ox, oy, dw, dh], "display_scale_canvas_px_per_source_px": [round(sx, 6), round(sy, 6)],
                "resample": rs, "pitch_um_x": px or None, "pitch_um_y": py if px else None,
                "pitch_source": P.get("pitch_source")}
        # ROI boxes
        for roi in P.get("roi_boxes", []):
            rl, rt, rr, rb = roi["rect"]
            x0, y0 = ox + (rl - l) * sx, oy + (rt - t) * sy
            x1, y1 = ox + (rr - l) * sx, oy + (rb - t) * sy
            colr = rgb(roi.get("color", "white")); lw = int(roi.get("width_px", max(2, round(dpi / 100))))
            dashed = roi.get("style", "solid") == "dashed"
            if dashed:
                dl = lw * 4
                for (ax, ay, bx, by) in ((x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)):
                    L_ = math.hypot(bx - ax, by - ay); n = max(1, int(L_ // (2 * dl)))
                    for k in range(n + 1):
                        s0 = k * 2 * dl / L_; s1 = min(1, (k * 2 * dl + dl) / L_)
                        if s0 >= 1: break
                        draw.line([ax + (bx - ax) * s0, ay + (by - ay) * s0, ax + (bx - ax) * s1, ay + (by - ay) * s1],
                                  fill=colr, width=lw)
            else:
                draw.rectangle([x0, y0, x1, y1], outline=colr, width=lw)
            svg.append(("rect", dict(x=x0, y=y0, w=x1 - x0, h=y1 - y0, fill="none", stroke=hexc(colr), sw=lw,
                                     dash=f"{lw*4},{lw*4}" if dashed else None)))
            prec.setdefault("roi_boxes", []).append({"source_px_ltrb": [rl, rt, rr, rb], "style": "dashed" if dashed else "solid",
                                                     "color": hexc(colr), "marks": roi.get("marks")})
        # corner texts (time stamps, channel names)
        pad = max(4, int(round(min(dw, dh) * 0.035)))
        for ct in P.get("corner_texts", []):
            cor = ct.get("corner", "upper-left"); colr = rgb(ct.get("color", "white"))
            size = pt(ct.get("pt", S.get("font_pt", 8)))
            xx = ox + pad if "left" in cor else ox + dw - pad
            yy = oy + pad if "upper" in cor else oy + dh - pad
            anc = ("l" if "left" in cor else "r") + ("a" if "upper" in cor else "d")
            put_text(xx, yy, ct["text"], size, colr, anchor=anc, owner=P["id"])
        # scale bar
        sb = P.get("scalebar")
        if sb:
            if not px:
                raise SystemExit(f"ERROR panel {P['id']}: scalebar requested but pitch_um missing")
            um = float(sb["um"])
            exact = um / px * sx
            blen = int(round(exact))
            thick = int(sb.get("thickness_px", max(4, round(dpi * 0.022))))
            colr = rgb(sb.get("color", "white"))
            cor = sb.get("corner", "lower-right")
            m = max(pad, int(round(min(dw, dh) * float(sb.get("margin_frac", 0.05)))))
            label = sb.get("label", f"{um:g} µm")
            show_label = sb.get("show_label", True)
            size = pt(sb.get("pt", S.get("font_pt", 8)))
            if blen > dw - 2 * m:
                raise SystemExit(f"ERROR panel {P['id']}: {um} um bar = {blen}px does not fit panel width {dw}px; "
                                 f"choose a shorter bar or larger panel")
            bx0 = ox + m if "left" in cor else ox + dw - m - blen
            by1 = oy + dh - m if "lower" in cor else oy + m + thick + (int(size * 1.3) if show_label else 0)
            by0 = by1 - thick
            draw.rectangle([bx0, by0, bx0 + blen - 1, by1 - 1], fill=colr)
            svg.append(("rect", dict(x=bx0, y=by0, w=blen, h=thick, fill=hexc(colr), id=f"scalebar_{P['id']}")))
            if show_label:
                lw_ = text_size(draw, label, font(size, False, label))[0]
                lx = bx0 + blen / 2
                lx = min(max(lx, ox + pad + lw_ / 2), ox + dw - pad - lw_ / 2)  # keep the label inside the panel
                put_text(lx, by0 - max(2, thick // 2), label, size, colr, anchor="md", owner=P["id"] + ":bar")
            bar = {"um": um, "length_source_px": um/px, "label": label if show_label else None, "corner": cor,
                   "length_canvas_px_exact": round(exact, 3), "length_canvas_px_drawn": blen,
                   "thickness_px": thick, "rect_canvas_px": [bx0, by0, blen, thick],
                   "derivation": f"{um:g} um / {px:g} um/px = {um/px:.3f} source px; x display scale {sx:.5f} = {exact:.3f} canvas px",
                   "color": hexc(colr)}
            prec["scalebar"] = bar
            bars.append((P["id"], bar, sx, px, colr))
        else:
            prec["scalebar"] = None
        # letter + column title in the strip above the panel
        lt = letter_seq[i] if i < len(letter_seq) else None
        ytop = cy0 - strip / 2
        if lt:
            put_text(ox, ytop, str(lt), fs_letter, (0, 0, 0) if sum(bg) > 380 else (255, 255, 255), anchor="lm", bold=True, owner="letter")
        if r_i == 0 and c_i < len(col_titles) and col_titles[c_i]:
            put_text(cx0 + cell_w / 2, ytop, col_titles[c_i], fs, (0, 0, 0) if sum(bg) > 380 else (255, 255, 255), anchor="mm", owner="coltitle")
        if c_i == 0 and r_i < len(row_titles) and row_titles[r_i]:
            put_text(margin + fs * 0.7, cy0 + cell_h / 2, row_titles[r_i], fs, (0, 0, 0) if sum(bg) > 380 else (255, 255, 255),
                     rotate=90, owner="rowtitle")
        if P.get("note"):
            prec["note"] = P["note"]
        rec_panels.append(prec)

    # ---- extra free labels ----
    for lab in S.get("labels", []):
        put_text(float(lab["x"]), float(lab["y"]), lab["text"], pt(lab.get("pt", S.get("font_pt", 8))),
                 rgb(lab.get("color", "black")), anchor=lab.get("anchor", "la"), owner="label")

    # ---- write outputs ----
    outs = S.get("outputs", {"png": "figure.png"})
    written = {}
    if "png" in outs:
        p = out / outs["png"]; canvas.save(p, dpi=(dpi, dpi)); written["png"] = str(p)
    for k in ("tif", "tiff"):
        if k in outs:
            p = out / outs[k]; canvas.save(p, dpi=(dpi, dpi), compression="tiff_lzw"); written[k] = str(p)
    if "jpg" in outs:
        p = out / outs["jpg"]; canvas.save(p, dpi=(dpi, dpi), quality=95); written["jpg"] = str(p)
    if "pdf" in outs:
        p = out / outs["pdf"]
        try:
            to_pdf_vector(p, W, H, bg, svg, dpi)
            notes.append("PDF: vector text, bars and boxes over embedded panel bitmaps (matplotlib)")
        except Exception as e:  # fall back to a raster page
            canvas.save(p, "PDF", resolution=dpi)
            notes.append(f"PDF: 300 dpi raster page (matplotlib unavailable: {e.__class__.__name__})")
        written["pdf"] = str(p)
    if "svg" in outs:
        p = out / outs["svg"]; p.write_text(to_svg(W, H, bg, svg, dpi), encoding="utf-8"); written["svg"] = str(p)

    # ---- verification from the written pixels ----
    checks = verify(written, W, H, dpi, bars, texts, rec_panels, warnings)

    record = {"figure_files": {k: Path(v).name for k, v in written.items()},
              "canvas_px": [W, H], "dpi": dpi, "size_cm": [round(W / dpi * 2.54, 2), round(H / dpi * 2.54, 2)],
              "display_windows": {k: {"window": v[:2], "source": v[2]} for k, v in windows.items()},
              "calibration_rule": "bar canvas px = bar_um / pitch_um_per_source_px * displayed canvas px per source px; "
                                  "crop changes the field shown, not the pitch; file DPI tags are not specimen calibration",
              "panels": rec_panels, "verification": checks,
              "tool": "make_figure.py" if isinstance(spec_path, dict) else "microfig.py render " + Path(spec_path).name, "export_notes": notes}
    if S.get("record_extra"):
        record.update(S["record_extra"])
    rname = S.get("record")
    if rname:
        rp = out / rname
        if rp.suffix.lower() == ".json":
            rp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        else:
            rp.write_text(record_md(record), encoding="utf-8")
        written["record"] = str(rp)
    wd = Path(S["work_dir"]) if S.get("work_dir") else None
    try:
        if wd is not None:
            wd.mkdir(parents=True, exist_ok=True)
            (wd / "microfig_record.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    write_result(S, out, inp, written, checks)
    # ---- console summary ----
    print(f"canvas {W}x{H}px @ {dpi:g} dpi = {W/dpi*2.54:.2f} x {H/dpi*2.54:.2f} cm; wrote: " +
          ", ".join(Path(v).name for v in written.values()))
    for ch_, v in windows.items():
        print(f"window {ch_}: [{v[0]:.1f}, {v[1]:.1f}] ({v[2]})")
    for c in checks["bars"]:
        print(f"bar {c['panel']}: {c['um']:g} um -> drawn {c['drawn_px']} px, measured {c['measured_px']} px -> "
              f"{c['recovered_um']} um ({c['status']})")
    for w in checks["problems"]:
        print("PROBLEM:", w)
    print("VERIFY:", "PASS" if not checks["problems"] else "FAIL (fix spec and rerun)")


def to_pdf_vector(path, W, H, bg, items, dpi):
    """Same layout as the SVG: panel bitmaps placed at their canvas rectangles, text/bars/boxes as vectors."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    matplotlib.rcParams["pdf.fonttype"] = 42
    fig = plt.figure(figsize=(W / dpi, H / dpi), dpi=dpi)
    fig.patch.set_facecolor(hexc(bg))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.axis("off")
    for kind, a in items:
        if kind == "image":
            arr = np.array(Image.open(io.BytesIO(base64.b64decode(a["b64"]))).convert("RGB"))
            ax.imshow(arr, extent=(a["x"], a["x"] + a["w"], a["y"] + a["h"], a["y"]), interpolation="nearest",
                      aspect="auto")
        elif kind == "rect":
            if a.get("stroke"):
                ax.add_patch(Rectangle((a["x"], a["y"]), a["w"], a["h"], fill=False, edgecolor=a["stroke"],
                                       linewidth=a["sw"] * 72 / dpi, linestyle="--" if a.get("dash") else "-"))
            else:
                ax.add_patch(Rectangle((a["x"], a["y"]), a["w"], a["h"], facecolor=a["fill"], edgecolor="none",
                                       linewidth=0))
        elif kind == "text":
            ha = {"start": "left", "middle": "center", "end": "right"}[a["anchor"]]
            va = {"hanging": "top", "central": "center", "alphabetic": "baseline", "text-after-edge": "bottom"}[a["baseline"]]
            rot = 90 if a.get("transform") else 0
            f = font(a["size"], a["bold"], a["s"])
            kw = {}
            if getattr(f, "path_used", None):
                from matplotlib.font_manager import FontProperties
                kw["fontproperties"] = FontProperties(fname=f.path_used, size=a["size"] * 72 / dpi)
            else:
                kw["fontsize"] = a["size"] * 72 / dpi
            ax.text(a["x"], a["y"], a["s"], ha=ha, va=va, rotation=rot, color=hexc(a["color"]), **kw)
    ax.set_xlim(0, W); ax.set_ylim(H, 0)
    fig.savefig(path, dpi=dpi, facecolor=fig.get_facecolor())
    plt.close(fig)


def to_svg(W, H, bg, items, dpi):
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
         f'width="{W/dpi*25.4:.2f}mm" height="{H/dpi*25.4:.2f}mm" viewBox="0 0 {W} {H}">',
         f'<rect x="0" y="0" width="{W}" height="{H}" fill="{hexc(bg)}"/>']
    for kind, a in items:
        if kind == "image":
            o.append(f'<image id="panel_{a["id"]}" x="{a["x"]}" y="{a["y"]}" width="{a["w"]}" height="{a["h"]}" '
                     f'preserveAspectRatio="none" style="image-rendering:pixelated" '
                     f'xlink:href="data:image/png;base64,{a["b64"]}"/>')
        elif kind == "rect":
            extra = f' stroke="{a["stroke"]}" stroke-width="{a["sw"]}"' if a.get("stroke") else ""
            if a.get("dash"):
                extra += f' stroke-dasharray="{a["dash"]}"'
            idt = f' id="{a["id"]}"' if a.get("id") else ""
            o.append(f'<rect{idt} x="{a["x"]:.2f}" y="{a["y"]:.2f}" width="{a["w"]:.2f}" height="{a["h"]:.2f}" fill="{a["fill"]}"{extra}/>')
        elif kind == "text":
            s = a["s"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            tr = f' transform="{a["transform"]}"' if a.get("transform") else ""
            o.append(f'<text x="{a["x"]:.1f}" y="{a["y"]:.1f}" font-family="DejaVu Sans, Arial, Noto Sans CJK SC, sans-serif" '
                     f'font-size="{a["size"]}" font-weight="{"bold" if a["bold"] else "normal"}" fill="{hexc(a["color"])}" '
                     f'text-anchor="{a["anchor"]}" dominant-baseline="{a["baseline"]}"{tr}>{s}</text>')
    o.append("</svg>")
    return "\n".join(o) + "\n"


def verify(written, W, H, dpi, bars, texts, rec_panels, warnings):
    problems = list(warnings)
    res = {"bars": [], "files": {}, "problems": problems}
    if "png" in written:
        with Image.open(written["png"]) as im:
            ok = im.size == (W, H)
            d = im.info.get("dpi")
            res["files"]["png"] = {"size_px": list(im.size), "dpi_tag": [round(float(x), 2) for x in d] if d else None}
            if not ok:
                problems.append("PNG size mismatch")
            arr = np.array(im.convert("RGB")).astype(int)
    else:
        arr = None
    for pid, bar, sx, px, colr in bars:
        x0, y0, blen, th = bar["rect_canvas_px"]
        measured = None
        if arr is not None:
            yy = int(y0 + th // 2)
            row = np.all(np.abs(arr[yy] - np.array(colr)) <= 8, axis=1)
            # contiguous run containing the bar centre
            c = int(x0 + blen // 2)
            if row[c]:
                a = c
                while a > 0 and row[a - 1]: a -= 1
                b = c
                while b < len(row) - 1 and row[b + 1]: b += 1
                measured = b - a + 1
        mu = measured if measured is not None else blen
        rec = mu / sx * px
        err = abs(rec - bar["um"]) / bar["um"]
        status = "ok" if err <= 0.01 or abs(mu - bar["length_canvas_px_exact"]) <= 1.0 else "OFF"
        if measured is None:
            status = "UNCONFIRMED"
        if measured is not None and measured > blen + 2:
            status = "MERGED-WITH-BACKGROUND (bar colour touches same-colour pixels; change bar colour/corner)"
        if status != "ok":
            problems.append(f"scale bar {pid}: {status}, recovered {rec:.3f} um vs {bar['um']} um")
        r = {"panel": pid, "um": bar["um"], "drawn_px": blen, "measured_px": measured,
             "recovered_um": round(rec, 4) if measured is not None else None,
             "rel_error": round(err, 5) if measured is not None else None, "status": status}
        res["bars"].append(r)
        bar["verified_from_pixels"] = {"measured_px": measured, "recovered_um": r["recovered_um"]}
    # text inside canvas and no overlaps between texts of different owners
    for (bx, owner, s) in texts:
        if bx[0] < -1 or bx[1] < -1 or bx[2] > W + 1 or bx[3] > H + 1:
            problems.append(f"text '{s}' ({owner}) is clipped by the canvas edge")
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i][0], texts[j][0]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                problems.append(f"texts overlap: '{texts[i][2]}' and '{texts[j][2]}'")
    rects = {p["panel"]: p["displayed_rect_canvas_px"] for p in rec_panels if "displayed_rect_canvas_px" in p}
    for (bx, owner, s) in texts:
        pid = owner.split(":")[0]
        if pid in rects:
            x, y, w, h = rects[pid]
            if bx[0] < x - 1 or bx[1] < y - 1 or bx[2] > x + w + 1 or bx[3] > y + h + 1:
                problems.append(f"text '{s}' extends outside panel {pid}")
    # bars must not overlap corner texts of the same panel
    for pid, bar, *_ in bars:
        x0, y0, blen, th = bar["rect_canvas_px"]
        for (bx, owner, s) in texts:
            if owner.split(":")[0] == pid and not owner.endswith(":bar") and x0 < bx[2] and bx[0] < x0 + blen and y0 < bx[3] and bx[1] < y0 + th:
                problems.append(f"scale bar {pid} overlaps text '{s}'")
    if "svg" in written:
        try:
            dom = xml.dom.minidom.parse(written["svg"])
            res["files"]["svg"] = {"parses": True, "text_elements": len(dom.getElementsByTagName("text")),
                                   "images": len(dom.getElementsByTagName("image")),
                                   "scalebar_rects": sum(1 for r in dom.getElementsByTagName("rect")
                                                         if r.getAttribute("id").startswith("scalebar_"))}
        except Exception as e:
            problems.append(f"SVG does not parse: {e}")
    if "pdf" in written:
        b = Path(written["pdf"]).read_bytes()
        m = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", b)
        res["files"]["pdf"] = {"bytes": len(b), "page_cm": [round(float(m.group(1)) / 72 * 2.54, 2),
                                                             round(float(m.group(2)) / 72 * 2.54, 2)] if m else None}
    return res


def record_md(rec):
    L = ["# Figure record", "", f"Canvas {rec['canvas_px'][0]} x {rec['canvas_px'][1]} px at {rec['dpi']:g} dpi "
         f"({rec['size_cm'][0]} x {rec['size_cm'][1]} cm).", "", "## Display windows"]
    for k, v in rec["display_windows"].items():
        L.append(f"- {k}: {v['window'][0]:.1f} to {v['window'][1]:.1f} ({v['source']})")
    L += ["", "## Panels", "", "| panel | source | crop (l,t,r,b) | pitch um/px | scale bar | drawn px | recovered |",
          "|---|---|---|---|---|---|---|"]
    for p in rec["panels"]:
        src = "; ".join(f"{l['file']} p{l['page']}" + (f" {l.get('channel')}" if l.get("channel") else "") for l in p["layers"])
        sb = p.get("scalebar")
        L.append(f"| {p.get('letter') or p['panel']} | {src} | {p['crop_source_px_ltrb']} | {p['pitch_um_x']} | "
                 f"{(str(sb['um']) + ' um') if sb else '-'} | {sb['length_canvas_px_drawn'] if sb else '-'} | "
                 f"{sb['verified_from_pixels']['recovered_um'] if sb else '-'} |")
    L += ["", "Rule: " + rec["calibration_rule"], ""]
    for k, v in rec.items():
        if k not in ("figure_files", "canvas_px", "dpi", "size_cm", "display_windows", "calibration_rule", "panels",
                     "verification", "tool"):
            L.append(f"## {k}\n\n{json.dumps(v, ensure_ascii=False, indent=2) if not isinstance(v, str) else v}\n")
    return "\n".join(L) + "\n"


def write_result(S, out, inp, written, checks):
    case = {}
    cp = inp / "case.json"
    if cp.exists():
        case = json.loads(cp.read_text(encoding="utf-8"))
    contract = case.get("output_contract") or {}
    res = {"case_id": case.get("case_id", S.get("case_id"))}
    if isinstance(contract, list):
        contract = {v.get("name", v.get("key")) if isinstance(v,dict) else str(v): v for v in contract}
    for k, v in contract.items():
        if not k or k in ("case_id", "status"):
            continue
        val = v.get("value") if isinstance(v, dict) else v
        res[k] = val
        if isinstance(v, dict) and v.get("type") == "path" and val and not (out / val).exists():
            checks["problems"].append(f"contract file missing: {val} (key {k})")
    res.update(S.get("result_extra", {}))
    res["verification"] = "pass" if not checks["problems"] else "problems: " + "; ".join(checks["problems"])
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------------- existing-bar finder
def find_bars(path):
    """Solid, uniform near-white or near-black horizontal rectangles (3-40 px thick) lying on image content."""
    im = np.array(Image.open(path).convert("RGB")).astype(int)
    H, W, _ = im.shape
    print(f"{Path(path).name}: {W}x{H} px")
    lum = im.mean(axis=2)
    for name, mask in (("light", np.all(im >= 240, axis=2)), ("dark", np.all(im <= 12, axis=2))):
        if mask.mean() > 0.25:
            print(f"  ({name} pixels cover {mask.mean():.0%} of the figure: {name} bars cannot be separated from background, skipped)")
            continue
        cands = []
        seen = np.zeros_like(mask)
        for y in range(1, H - 1):
            row = mask[y]
            xs = np.flatnonzero(np.diff(np.concatenate([[0], row.astype(int), [0]])))
            for x0, x1 in zip(xs[0::2], xs[1::2]):
                L = x1 - x0
                if L < 10 or L > 0.5 * W or seen[y, x0] or mask[y - 1, x0:x1].mean() > 0.5:
                    continue
                t = 1
                while y + t < H and mask[y + t, x0:x1].all() and t < 60:
                    t += 1
                if t < 3 or t > 40 or L < 3 * t or (y + t < H and mask[y + t, x0:x1].mean() > 0.5):
                    continue
                blk = im[y:y + t, x0:x1]
                if np.ptp(blk) > 12:
                    continue
                # ends must be sharp: columns just outside the bar are not bar-coloured
                if (x0 > 0 and mask[y:y + t, x0 - 1].all()) or (x1 < W and mask[y:y + t, x1].all()):
                    continue
                ym = y + t // 2
                a_ = x0
                while a_ > 3 and not mask[ym, a_ - 3:a_].all():
                    a_ -= 1
                b_ = x1
                while b_ < W - 3 and not mask[ym, b_:b_ + 3].all():
                    b_ += 1
                seen[y:y + t, x0:x1] = True
                cands.append((t, x0, x1, y, a_, b_, blk[0, 0].tolist()))
        cands.sort(key=lambda c: (-c[0], -(c[2] - c[1])))
        for t, x0, x1, y, a_, b_, col in cands[:12]:
            print(f"  {name} bar: x={x0}-{x1 - 1} y={y}-{y + t - 1} length={x1 - x0}px thickness={t}px colour={col} "
                  f"| image span on that row x={a_}-{b_} ({b_ - a_}px)")
        if not cands:
            print(f"  no {name} bars found")
    print("Physical length of an existing bar = length_px / displayed_px_per_source_px * pitch_um. "
          "Compare with its printed label (OCR: tesseract FILE - --psm 11, if installed).")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("inspect", "render", "bars"):
        print(__doc__); sys.exit(2)
    if sys.argv[1] == "bars":
        for f in sys.argv[2:]:
            find_bars(f)
    elif sys.argv[1] == "inspect":
        inspect(sys.argv[2] if len(sys.argv) > 2 else "/input")
    else:
        render(sys.argv[2] if len(sys.argv) > 2 else "/app/work/spec.json")
