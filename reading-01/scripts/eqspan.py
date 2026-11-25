"""eqspan: span-level 2-D rebuild of displayed equations from the PDF text layer (PyMuPDF).

Line-based linearisation loses the 2-D structure of display math: summation limits become separate lines, accents
(hat, bar, tilde) become stray glyphs, and two numbered equations stacked closely end up in one block. This module
reads the spans inside an equation block's bbox and rebuilds each numbered equation separately:

- equation numbers "(n)" at the right split the block into one equation per number (row band = midpoint between
  number centres);
- big operators from math-extension fonts (CMEX/MTEX/...: 'X'/'P' = sum, 'Q'/'Y' = product, 'R'/'Z' = integral) or
  real Unicode operators take their limits from small spans directly above/below: sum_{k=1}^{n};
- accents (ˆ ¯ ˜ ˙ ¨ →) above a glyph become combining marks on that glyph (x̂);
- small spans become sub/superscripts by their vertical centre relative to the base line;
- base-size spans above and below the base line that overlap in x become (numerator)/(denominator).

The rebuild is only used when every span in the bbox was placed; otherwise the caller keeps the line-based form.
Output strings keep the parser convention: ^{...} superscript, _{...} subscript.
"""
import re

BIGOP_FONT = re.compile(r"(cmex|mtex|ex\d|extra|euex|txex|pxex|stix.*(size|integral))", re.I)
BIGOP_MAP = {"X": "∑", "P": "∑", "Q": "∏", "Y": "∏", "R": "∫", "Z": "∫", "∑": "∑", "∏": "∏", "∫": "∫", "∮": "∮",
             "⋃": "⋃", "⋂": "⋂"}
ACCENTS = {"ˆ": "̂", "^": "̂", "¯": "̄", "˜": "̃", "~": "̃", "˙": "̇", "¨": "̈",
           "→": "⃗", "⃗": "⃗", "´": "́", "ˇ": "̌"}
NUM_RE = re.compile(r"^\(\s*([0-9]+[a-z]?|[A-Z][0-9]+[a-z]?)\s*\)$")
MATH_ITALIC = re.compile(r"(cmmi|mtmi|math.?italic|mi\d|stix.*italic)", re.I)


def _spans(page, bbox, pad=2.0):
    import fitz
    clip = fitz.Rect(bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad)
    out = []
    try:
        import pdflines as PL0
        oml = PL0.oml_greek_positions(page)
    except Exception:
        PL0, oml = None, {}
    for b in page.get_text("rawdict", clip=clip).get("blocks", []):
        for l in b.get("lines", []):
            for s in l.get("spans", []):
                chs = PL0.dedup_chars(s.get("chars", [])) if PL0 else s.get("chars", [])
                t = "".join((PL0.restore_oml_char(c["c"], c["bbox"], s["font"], oml) if oml else c["c"]) for c in chs)
                fn = s["font"].split("+")[-1]
                try:  # same glyph remapping as the line parser (Symbol / MathPi-style fonts)
                    import pdflines as PL
                    if PL.SYMBOL_FONT.match(fn) and re.fullmatch(r"[A-Za-z ]+", t.strip() or "-"):
                        t = "".join(PL.SYMBOL_MAP.get(c, c) for c in t)
                    if PL.MATHPI_FONT.search(fn):
                        t = "".join(PL.MATHPI_MAP.get(c, c) for c in t)
                    t = PL.remap_math_text(fn, t)[0]
                    t = PL.fix_ligatures(t)
                except Exception:
                    pass
                if not t.strip():
                    continue
                x0, y0, x1, y1 = s["bbox"]
                # trim the bbox of leading/trailing blanks proportionally
                n = len(t); ls = len(t) - len(t.lstrip()); rs = len(t) - len(t.rstrip())
                if n and (ls or rs):
                    w = (x1 - x0) / n
                    x0 += ls * w; x1 -= rs * w
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                if not (clip.x0 <= cx <= clip.x1 and clip.y0 <= cy <= clip.y1):
                    continue
                out.append({"t": t.strip(), "x0": x0, "y0": y0, "x1": x1, "y1": y1, "cx": cx, "cy": cy,
                            "size": s["size"], "font": s["font"].split("+")[-1]})
    return out


def _join(toks):
    """toks: list of (x0, x1, text, size). Concatenate in x order with a space at visible gaps."""
    toks = sorted(toks, key=lambda t: t[0])
    s, last = "", None
    for x0, x1, t, size in toks:
        if last is not None and x0 - last > 0.18 * size and s and not s.endswith(" "):
            s += " "
        s += t
        last = x1 if last is None else max(last, x1)
    return re.sub(r"\s+", " ", s).strip()


def _rebuild_one(sp):
    """sp: spans of ONE equation (number removed). Returns (text, ok, warnings)."""
    if not sp:
        return "", False, []
    warn = []
    nonop = [s for s in sp if s["t"] not in BIGOP_MAP and s["t"] not in ACCENTS] or sp
    top = max(s["size"] for s in nonop)
    cand = [round(s["size"], 1) for s in nonop if s["size"] >= 0.8 * top]
    base = max(set(cand), key=lambda z: sum(len(s["t"]) for s in nonop if abs(s["size"] - z) < 0.3))
    small = lambda s: s["size"] < 0.86 * base
    used = set()
    toks = []  # (x0, x1, text, size, kind) kind: base|op
    # accents first: attach to the base glyph under them
    for i, s in enumerate(sp):
        if s["t"] in ACCENTS and len(s["t"]) == 1:
            tgt = [j for j, o in enumerate(sp) if j != i and o["t"] not in ACCENTS and
                   min(o["x1"], s["x1"]) - max(o["x0"], s["x0"]) > -1.0 and o["cy"] > s["cy"]]
            if tgt:
                j = min(tgt, key=lambda j: abs(sp[j]["cy"] - s["cy"]) + abs(sp[j]["x0"] - s["x0"]))
                o = sp[j]
                # accent sits over the first glyph whose x-range it overlaps
                k = max(0, min(len(o["t"]) - 1, int((s["cx"] - o["x0"]) / max(0.1, (o["x1"] - o["x0"]) / len(o["t"])))))
                o["t"] = o["t"][:k + 1] + ACCENTS[s["t"]] + o["t"][k + 1:]
                used.add(i)
    # big operators with limits
    ops = []
    for i, s in enumerate(sp):
        if i in used:
            continue
        if (s["t"] in BIGOP_MAP and (BIGOP_FONT.search(s["font"]) or s["t"] in "∑∏∫∮⋃⋂")) and len(s["t"]) == 1:
            ops.append(i)
    # base line: centre of base-size, non-operator spans
    bl = [s["cy"] for i, s in enumerate(sp) if i not in used and i not in ops and not small(s)]
    if not bl:
        return "", False, []
    bl.sort()
    yc = bl[len(bl) // 2]
    if not ops:
        rows = _system_rows(sp, base)
        if rows:
            parts = []
            for r in rows:
                t, ok, w = _rebuild_one([dict(x) for x in r])
                if not ok or not t:
                    break
                parts.append(t); warn += w
            else:
                brace = "{ " if any(s["t"] == "{" for s in sp) else ""
                warn.append("system of equations (one row per line, joined with ' ; ')")
                return brace + " ; ".join(parts), True, warn
    for i in ops:
        s = sp[i]
        used.add(i)
        up, lo = [], []
        for j, o in enumerate(sp):
            if j in used or not small(o):
                continue
            if o["cx"] < s["x0"] - 0.6 * base or o["cx"] > s["x1"] + 0.6 * base:
                continue
            if o["cy"] < s["y0"] + 0.25 * (s["y1"] - s["y0"]) and s["y0"] - o["y1"] < 0.8 * base:
                up.append(j)
            elif o["cy"] > s["y1"] - 0.25 * (s["y1"] - s["y0"]) and o["y0"] - s["y1"] < 0.8 * base:
                lo.append(j)
        used.update(up); used.update(lo)
        txt = BIGOP_MAP[s["t"]]
        if lo:
            txt += "_{%s}" % _join([(sp[j]["x0"], sp[j]["x1"], sp[j]["t"], sp[j]["size"]) for j in lo])
        if up:
            txt += "^{%s}" % _join([(sp[j]["x0"], sp[j]["x1"], sp[j]["t"], sp[j]["size"]) for j in up])
        x0 = min([s["x0"]] + [sp[j]["x0"] for j in up + lo]); x1 = max([s["x1"]] + [sp[j]["x1"] for j in up + lo])
        toks.append([x0, x1, txt, base, "op"])
    # fractions: base-size spans clearly above / below the base line, overlapping in x
    above = [i for i, s in enumerate(sp) if i not in used and not small(s) and s["cy"] < yc - 0.45 * base]
    below = [i for i, s in enumerate(sp) if i not in used and not small(s) and s["cy"] > yc + 0.45 * base]

    def attach_scripts(ids, ref_cy):
        """Return the text of base spans `ids` with their small scripts (small spans touching them)."""
        parts = []
        for i in ids:
            parts.append([sp[i]["x0"], sp[i]["x1"], sp[i]["t"], sp[i]["size"]])
        for j, o in enumerate(sp):
            if j in used or j in ids or not small(o):
                continue
            host = [p for p in parts if p[0] - 1 <= o["x0"] <= p[1] + 0.35 * base]
            near = [i for i in ids if abs(sp[i]["cy"] - o["cy"]) < 0.9 * base]
            if host and near:
                h = max(host, key=lambda p: p[1])
                kind = "_" if o["cy"] > ref_cy + 0.1 * base else "^"
                h[2] += "%s{%s}" % (kind, o["t"]); h[1] = max(h[1], o["x1"]); used.add(j)
        return _join([(p[0], p[1], p[2], p[3]) for p in parts])
    if above and below:
        groups = []
        for i in sorted(above, key=lambda i: sp[i]["x0"]):
            if groups and sp[i]["x0"] - max(sp[k]["x1"] for k in groups[-1]) < 1.2 * base:
                groups[-1].append(i)
            else:
                groups.append([i])
        for g in groups:
            gx0 = min(sp[k]["x0"] for k in g); gx1 = max(sp[k]["x1"] for k in g)
            den = [i for i in below if i not in used and min(sp[i]["x1"], gx1) - max(sp[i]["x0"], gx0) > 0]
            if not den:
                continue
            dx0 = min(sp[k]["x0"] for k in den); dx1 = max(sp[k]["x1"] for k in den)
            den += [i for i in below if i not in den and i not in used and dx0 - 1.2 * base <= sp[i]["x0"] <= dx1 + 1.2 * base]
            used.update(g); used.update(den)
            num_t = attach_scripts(g, sum(sp[k]["cy"] for k in g) / len(g))
            den_t = attach_scripts(den, sum(sp[k]["cy"] for k in den) / len(den))
            toks.append([min(gx0, dx0), max(gx1, dx1), "(%s)/(%s)" % (num_t, den_t), base, "frac"])
    # remaining base-size spans on the base line
    for i, s in enumerate(sp):
        if i in used or small(s):
            continue
        used.add(i)
        toks.append([s["x0"], s["x1"], s["t"], s["size"], "base"])
    # remaining small spans: scripts of the token to their left
    rest = sorted([i for i, s in enumerate(sp) if i not in used], key=lambda i: (sp[i]["x0"], sp[i]["cy"]))
    for i in rest:
        s = sp[i]
        left = [t for t in toks if t[0] <= s["x0"] + 0.5 and t[4] != "frac"]
        kind = "_" if s["cy"] > yc + 0.12 * base else "^"
        if left:
            h = max(left, key=lambda t: t[1])
            if s["x0"] - h[1] < 0.6 * base:
                h[2] += "%s{%s}" % (kind, s["t"]); h[1] = max(h[1], s["x1"]); used.add(i)
                continue
        toks.append([s["x0"], s["x1"], "%s{%s}" % (kind, s["t"]), s["size"], "base"]); used.add(i)
    ok = len(used) == len(sp)
    text = _join([(t[0], t[1], t[2], t[3]) for t in toks])
    text = re.sub(r"\s+([,.;])", r"\1", text)
    text = re.sub(r"(?<=[^\s(/])([∑∏∫∮])", r" \1", text)
    text = re.sub(r"([∑∏∫∮](?:_\{[^{}]*\})?(?:\^\{[^{}]*\})?)(?=[^\s,.;)])", r"\1 ", text)
    for s in sp:
        if MATH_ITALIC.search(s["font"]) and re.match(r"^1[A-Za-z]", s["t"]):
            warn.append("'1' before a variable in a math-italic font is probably a mis-mapped Greek capital "
                        "(e.g. Delta); verify against the rendered page")
            break
    return text, ok, warn


def _merge_number_spans(sp, bbox):
    """Equation numbers set as three spans '(' '1' ')' (PLOS/Aptara MathPi parentheses) become one '(1)' span."""
    mid = (bbox[0] + bbox[2]) / 2
    right = [s for s in sp if s["x0"] > mid]
    drop, add = set(), []
    for a in right:
        if a["t"] != "(" or id(a) in drop:
            continue
        near = lambda o, x: abs(o["cy"] - a["cy"]) < 0.5 * o["size"] and 0 <= o["x0"] - x < 0.6 * o["size"]
        bs = [o for o in right if id(o) not in drop and re.fullmatch(r"[0-9]+[a-z]?|[A-Z][0-9]+[a-z]?", o["t"]) and near(o, a["x1"] - 0.5)]
        if not bs:
            continue
        b = min(bs, key=lambda o: o["x0"])
        cs = [o for o in right if id(o) not in drop and o["t"] == ")" and near(o, b["x1"] - 0.5)]
        if not cs:
            continue
        c = min(cs, key=lambda o: o["x0"])
        m = dict(b); m["t"] = "(%s)" % b["t"]; m["x0"] = a["x0"]; m["x1"] = c["x1"]
        m["y0"] = min(a["y0"], b["y0"], c["y0"]); m["y1"] = max(a["y1"], b["y1"], c["y1"])
        m["cx"] = (m["x0"] + m["x1"]) / 2
        drop.update((id(a), id(b), id(c))); add.append(m)
    if not add:
        return sp
    return [s for s in sp if id(s) not in drop] + add


def _system_rows(sp, base):
    """A brace-grouped system (cases): >= 2 rows of base-size text that each contain '='. Returns rows or None."""
    big = sorted([s for s in sp if s["size"] >= 0.86 * base and s["t"] not in "{}"], key=lambda s: s["cy"])
    rows = []
    for s in big:
        if rows and s["cy"] - rows[-1][-1]["cy"] < 0.6 * base:
            rows[-1].append(s)
        else:
            rows.append([s])
    if len(rows) < 2 or sum(1 for r in rows if any("=" in s["t"] for s in r)) < 2:
        return None
    if any(not any("=" in s["t"] for s in r) for r in rows):
        return None
    out = [list(r) for r in rows]
    for s in sp:
        if s["size"] < 0.86 * base and s["t"] not in "{}":
            k = min(range(len(rows)), key=lambda i: abs(sum(x["cy"] for x in rows[i]) / len(rows[i]) - s["cy"]))
            out[k].append(s)
    return out


def rebuild(page, bbox):
    """Return [{number, bbox, linear, warnings}] for the equation block at bbox, or [] when not confident."""
    try:
        sp = _spans(page, bbox)
    except Exception:
        return []
    if not sp or len(sp) > 400:
        return []
    sp = _merge_number_spans(sp, bbox)
    nums = [s for s in sp if NUM_RE.match(s["t"]) and s["x0"] > (bbox[0] + bbox[2]) / 2]

    def _is_tag(n):
        # an equation tag stands apart at the right end of its band; "x(3)" inside the formula is not a tag
        band = [o for o in sp if o is not n and abs(o["cy"] - n["cy"]) < 0.8 * n["size"]]
        if any(o["x1"] > n["x1"] + 0.5 for o in band):
            return False
        left = [o["x1"] for o in band if o["x1"] <= n["x0"] + 0.5]
        return not left or n["x0"] - max(left) > 0.9 * n["size"]
    nums = [n for n in nums if _is_tag(n)]
    nums.sort(key=lambda s: s["cy"])
    rest = [s for s in sp if s not in nums]
    if not rest:
        return []
    groups = []
    if len(nums) >= 2:
        cuts = [(nums[k]["cy"] + nums[k + 1]["cy"]) / 2 for k in range(len(nums) - 1)]
        for k, n in enumerate(nums):
            lo = cuts[k - 1] if k > 0 else -1e9
            hi = cuts[k] if k < len(cuts) else 1e9
            groups.append((n, [s for s in rest if lo <= s["cy"] < hi]))
    else:
        groups.append((nums[0] if nums else None, rest))
    out = []
    for n, g in groups:
        if not g:
            return []
        text, ok, warn = _rebuild_one([dict(s) for s in g])
        if not ok or not text:
            return []
        bb = [min(s["x0"] for s in g + ([n] if n else [])), min(s["y0"] for s in g), max(s["x1"] for s in g + ([n] if n else [])),
              max(s["y1"] for s in g)]
        out.append({"number": NUM_RE.match(n["t"]).group(1) if n else None, "bbox": [round(v, 1) for v in bb],
                    "linear": text, "warnings": warn})
    return out
