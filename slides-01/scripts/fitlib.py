#!/usr/bin/env python3
"""Shared stdlib helpers: text-fit estimate, image size, bullet normalisation (used by the builders and the checker)."""
import json
import math
import re
import struct


def is_cjk(ch):
    o = ord(ch)
    return 0x2E80 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F


def char_w(ch):
    o = ord(ch)
    if 0x2E80 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF or 0xFF00 <= o <= 0xFFEF or 0x3000 <= o <= 0x303F:
        return 1.0
    if ch in " ":
        return 0.28
    if ch in "il.,:;'|!()[]{}tfj":
        return 0.32
    if ch.isupper() or ch in "mwMW@%&":
        return 0.68
    return 0.53


def text_w(s, size):
    """Width in pt. Mixed CJK/Latin text renders wider (CJK fonts' Latin glyphs are wide and renderers add
    autospace at every CJK/Latin boundary), so it is charged extra."""
    w = sum(char_w(c) for c in s)
    if any(is_cjk(c) for c in s):
        w += 0.12 * sum(1 for c in s if not is_cjk(c) and c != " ")
        w += 0.25 * sum(1 for a, b in zip(s, s[1:]) if is_cjk(a) != is_cjk(b) and " " not in (a, b))
    return w * size


def est_height(paras, size, width_pt, sub_delta=4, spacing=0.25, bullet=True):
    """paras: [(text, level)]; returns estimated height in pt for this font size."""
    h = 0.0
    for text, lvl in paras:
        sz = max(size - sub_delta * lvl, 10)
        avail = max(width_pt - 14 - (22 * lvl + 18 if bullet else 0), 30)
        lines = max(1, math.ceil(text_w(text, sz) / avail)) if text else 1
        lh = 1.32 if any(is_cjk(c) for c in text) else 1.18
        h += lines * sz * lh + sz * spacing
    return h + 10


def fit_size(paras, w_pt, h_pt, start, floor, sub_delta=4):
    s = start
    while s > floor and est_height(paras, s, w_pt, sub_delta) > h_pt:
        s -= 2
    s = max(s, floor)
    return s, est_height(paras, s, w_pt, sub_delta) <= h_pt * 1.02


# ---------------------------------------------------------------- helpers
def png_size(path):
    try:
        with open(path, "rb") as fh:
            head = fh.read(26)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
        with open(path, "rb") as fh:  # JPEG
            data = fh.read()
        i = 2
        while i < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            mk = data[i + 1]
            if mk in (0xC0, 0xC1, 0xC2):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except Exception:  # noqa: BLE001
        pass
    return None


def contract_names(oc, _depth=0):
    """Ordered field names of any contract form: list of strings or of objects, object, JSON schema, or a string
    (JSON text, or names separated by newlines / semicolons / commas). Other types give an empty list."""
    out = []
    if isinstance(oc, str):
        s = oc.strip()
        if s[:1] in "[{" and _depth < 4:
            try:
                return contract_names(json.loads(s), _depth + 1)
            except ValueError:
                pass
        parts = [x for x in re.split(r"[\n;；]+", s) if x.strip()]
        if len(parts) < 2:
            head, sep, tail = s.partition(":") if ":" in s else s.partition("：")
            # a lead-in ending in a colon is not a field name
            parts = re.split(r"[,，、]+", tail if sep and len(head.split()) >= 3 and tail.strip() else s)
        for x in parts:
            x = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", x)
            out.append(re.split(r"[:：]", x, maxsplit=1)[0])
    elif isinstance(oc, list):
        for x in oc:
            if isinstance(x, str):
                out.append(re.split(r"[:：]", x, maxsplit=1)[0])
            elif isinstance(x, dict):
                name = next((x[k] for k in ("name", "field", "key", "id") if isinstance(x.get(k), str)), None)
                out += [name] if name else [k for k in x if isinstance(k, str)][:1] if len(x) == 1 else []
    elif isinstance(oc, dict) and _depth < 4:
        if isinstance(oc.get("properties"), dict) and oc["properties"]:
            out = list(oc["properties"])
        else:
            sub = next((oc[k] for k in ("fields", "required_fields") if isinstance(oc.get(k), (list, dict)) and oc[k]), None)
            return contract_names(sub, _depth + 1) if sub else contract_names(list(oc), _depth + 1)
    names = [x.strip().strip("`\"'").strip() for x in out if isinstance(x, str)]
    return list(dict.fromkeys(x for x in names if x))


def norm_bullets(items):
    out = []
    for it in items or []:
        if isinstance(it, str):
            out.append((it.strip(), 0))
        elif isinstance(it, dict):
            out.append((str(it.get("text", "")).strip(), int(it.get("level", 0))))
        elif isinstance(it, (list, tuple)):
            for sub in it:
                if isinstance(sub, str):
                    out.append((sub.strip(), 1))
                elif isinstance(sub, dict):
                    out.append((str(sub.get("text", "")).strip(), max(1, int(sub.get("level", 1)))))
    return [(t, min(l, 3)) for t, l in out if t]


def _fit_area(bw, bh, asp):
    if bw <= 0 or bh <= 0 or not asp:
        return 0.0
    w = min(bw, bh * asp)
    return w * (w / asp)


def choose_arrangement(bullets, dims, top_box, side_text_w, side_vis_w, floor, cap_pt=40.0):
    """Pick 'figure-top' or 'side' for a slide with bullets + figure(s) by the figure area each arrangement leaves
    while the bullets still fit. Boxes in pt: top_box = (w, h) of the whole content area; side_text_w / side_vis_w
    are the text and picture column widths of the side arrangement (same height). dims = [(px_w, px_h), ...]."""
    dims = [d for d in dims if d and d[0] and d[1]] or [(4, 3)]
    asps = [d[0] / float(d[1]) for d in dims]
    asp_row = sum(asps)                      # figures next to each other (figure-top)
    asp_col = 1.0 / sum(1.0 / a for a in asps)  # figures stacked (narrow side column)
    W, H = top_box
    if not bullets:
        return "figure-top", {}
    side_ok = est_height(bullets, max(floor, 18), side_text_w) <= H * 1.02
    side_area = max(_fit_area(side_vis_w, H - cap_pt, asp_col), _fit_area(side_vis_w, H - cap_pt, asp_row))
    need = est_height(bullets, max(floor, 18), W)
    top_ok = need <= H * 0.45 * 1.02
    th = min(max(need, 40.0), H * 0.45)
    top_area = _fit_area(W, H - th - cap_pt, asp_row)
    info = {"side_area_pt2": int(side_area), "top_area_pt2": int(top_area), "side_fits": side_ok, "top_fits": top_ok}
    if top_ok and (not side_ok or top_area > 1.15 * side_area):
        return "figure-top", info
    return "side", info
