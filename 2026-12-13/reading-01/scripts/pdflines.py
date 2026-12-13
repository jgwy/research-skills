#!/usr/bin/env python3
"""pdflines: page -> positioned text lines, with three backends and OCR fallback.

Backends (first that works): PyMuPDF (fitz) -> pdfplumber -> poppler `pdftotext -bbox-layout`.
Pages without a usable text layer (scanned) or with garbled fonts are OCR'd with tesseract when available.

Every line is a dict:
  page (1-based), x0,y0,x1,y1 (PDF points, origin top-left), text (verbatim, ligatures expanded),
  marked (same text with ^{sup} / _{sub} markup), size, font, bold, italic, mathy (0..1 share of math-font chars),
  src ('text' | 'ocr'), conf (OCR mean confidence or None), spans (list of (text, size, font, flags, x0, x1)).
"""
import os, re, shutil, subprocess, sys, tempfile, time, unicodedata

LIGS = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
MATH_FONT = re.compile(r"CMMI|CMSY|CMEX|CMBX?\d|MTMI|MTSY|MTEX|MTSYN|Math|Symbol|STIX|Euclid|MSAM|MSBM|rsfs|Mathematica|"
                       r"TeXGyre.*Math|LMMath|Asana|XITS", re.I)
SYMBOL_FONT = re.compile(r"^(Symbol|SymbolMT|Symbol-?\w*)$", re.I)
# Adobe Symbol font: Latin code points that stand for Greek letters when the font has no ToUnicode map.
SYMBOL_MAP = dict(zip("abgdezhqiklmnxoprstufcywVGDQLXPSUFYW",
                      "αβγδεζηθικλμνξοπρστυφχψωςΓΔΘΛΞΠΣΥΦΨΩ"))
# Aptara PI_chars Greek fonts follow the Symbol layout except these letters (y = theta, o = omega, Z = eta), each
# confirmed against the same papers' Unicode body text. Letters whose PI_chars meaning was never confirmed keep the
# Symbol reading (PI_CHARS_UNVERIFIED).
PI_CHARS_MAP = dict(SYMBOL_MAP, y="θ", o="ω", Z="η")
PI_CHARS_UNVERIFIED = set("qwchjuvxfeiknzGLQXPSUY")
# PLOS/Aptara-style math fonts (MathPi, TeX_CM_Maths_Symbols) encode operators as Latin-1 letters.
MATHPI_FONT = re.compile(r"MathPi|Math.?Pi|CM_Maths|TeX_CM|Universal-Greek|AdvP|MT-Extra", re.I)
MATHPI_MAP = {"\u00bc": "=", "\u00fe": "+", "\u00c0": "\u2212", "\u00f0": "(", "\u00de": ")", "\u00bd": "[",
              "\u00c2": "\u00b7", "\u00c4": "\u00d7", "\u00c6": "\u00b1"}
# Publisher (Aptara/PLOS) embedded TeX fonts without ToUnicode maps, keyed by font family [M: PLOS ONE PDFs]:
#  - math italic (OML: TeX_CM_Maths_Italic, CMMI): ':' is '.', ';' ',', '=' '/', '"' varepsilon, control codes Greek;
#  - math symbols (OMS/MathPi Latin-1 remap): 0x00 minus, 0x8a ']' (with 0xbd '[' in MATHPI_MAP);
#  - math extension (CMEX / TeX_CM_Maths_Extension): big-brace pieces, kept as one '{' / '}';
#  - Greek pi fonts (PI_chars, AdvPi, AdvPSGrk): Latin letters stand for Greek as in Adobe Symbol;
#  - unnamed AdvP<hex> math fonts: '"' is varepsilon (PLOS Eq); other control codes are marked unmapped (U+FFFD).
OML_TEXT_FONT = re.compile(r"TeX_CM_Maths_Italic|CMMI\d|MTMI|MathItalic|Math-Italic", re.I)
OML_LOWER = "αβγδϵζηθικλμνξπρστυφχψωεϑϖϱςφ"   # codes 0x0B..0x27
OML_TEXT_MAP = {":": ".", ";": ",", "=": "/", "@": "\u2202"}
OMS_FONT = re.compile(r"TeX_CM_Maths_Symbols|CMSY\d|MTSY", re.I)
OMS_MAP = {"\x00": "\u2212", "\x01": "\u00b7", "\x02": "\u00d7", "\x03": "\u2217", "\x06": "\u00b1",
           "\x14": "\u2264", "\x15": "\u2265", "\x18": "\u223c", "\x19": "\u2248", "\u008a": "]"}
CMEX_FONT = re.compile(r"TeX_CM_Maths_Extension|CMEX\d|MTEX", re.I)
CMEX_MAP = {"8": "{", "9": "}",   # brace tops; the middle/extension/bottom pieces ':;<=>' are dropped
            # cmex10 big delimiters (big/Big/bigg/Bigg sizes), standard cmex10 code points
            "\x00": "(", "\x01": ")", "\x02": "[", "\x03": "]", "\x08": "{", "\x09": "}",
            "\x10": "(", "\x11": ")", "\x12": "(", "\x13": ")", "\x14": "[", "\x15": "]", "\x1a": "{", "\x1b": "}",
            " ": " ", "!": ")", '"': "[", "#": "]", "(": "{", ")": "}"}
CMEX_MAP[" "] = " "  # code 0x20 (parenleftBigg) cannot be told from a space in extracted text; left as space
GREEK_PI_FONT = re.compile(r"PI_chars|AdvPi\d|AdvPSGrk|AdvGreek|Universal-Greek", re.I)
ADVP_MATH_FONT = re.compile(r"^AdvP[0-9A-F]{4,}", re.I)


def _oml_char(c):
    o = ord(c)
    if o <= 0x0A:
        return "ΓΔΘΛΞΠΣΥΦΨΩ"[o]
    if 0x0B <= o <= 0x27:
        return OML_LOWER[o - 0x0B]
    return c


def remap_math_text(font, t):
    """Restore symbols of TeX/MathPi publisher fonts that lack a ToUnicode map. Returns (text, changed)."""
    fn = (font or "").split("+")[-1]
    out = t
    if GREEK_PI_FONT.search(fn) and re.fullmatch(r"[A-Za-z ]+", t.strip() or "-"):
        out = "".join(PI_CHARS_MAP.get(c, c) for c in t)
    elif OML_TEXT_FONT.search(fn):
        out = "".join(OML_TEXT_MAP.get(c, _oml_char(c) if ord(c) <= 0x27 and c not in " !#$%&'" else c) for c in t)
    elif OMS_FONT.search(fn):
        out = "".join(OMS_MAP.get(c, c) for c in t)
    elif CMEX_FONT.search(fn):
        out = "".join(CMEX_MAP.get(c, "" if c in ":;<=>" else c) for c in t)
    elif ADVP_MATH_FONT.search(fn) and not any(c in MATHPI_MAP for c in t):
        # subset fonts renumber glyphs: '"' is varepsilon in PLOS Eqs [M]; other control codes have no reliable
        # meaning (the same paper's epsilon is code 0x02 in body text) -> U+FFFD, reported as an unmapped glyph
        out = "".join("\u03b5" if c == '"' else ("\ufffd" if ord(c) < 0x20 else c) for c in t)
    return out, out != t


BAD_CHARS = re.compile(r"[�-]|\(cid:\d+\)")


SPACING_ACCENTS = {"\u00b4": "\u0301", "`": "\u0300", "\u00a8": "\u0308", "\u02c6": "\u0302", "\u02dc": "\u0303",
                   "\u02c7": "\u030c", "\u00b8": "\u0327", "\u02da": "\u030a"}
ACC_RE = re.compile("([" + "".join(SPACING_ACCENTS) + "])([A-Za-z])")


def fix_ligatures(s):
    for k, v in LIGS.items():
        if k in s:
            s = s.replace(k, v)
    if any(a in s for a in SPACING_ACCENTS):
        # TeX-style separate accent glyphs ('Jos\u00b4e') -> composed letters ('Jos\u00e9')
        s = ACC_RE.sub(lambda m: unicodedata.normalize("NFC", m.group(2) + SPACING_ACCENTS[m.group(1)]), s)
    return s


def garble_ratio(text):
    if not text:
        return 0.0
    bad = len(BAD_CHARS.findall(text))
    ctrl = sum(1 for ch in text if unicodedata.category(ch) == "Cc" and ch not in "\n\t\r")
    return (bad + ctrl) / max(1, len(text))


# ---------------------------------------------------------------- PyMuPDF backend
def _fitz():
    try:
        import fitz  # PyMuPDF
        return fitz
    except Exception:
        try:
            import pymupdf as fitz
            return fitz
        except Exception:
            return None


def open_pdf(path):
    """Return (doc_or_None, info dict). Handles encryption (empty user password)."""
    info = {"backend": None, "encrypted": False, "needs_password": False, "pages": 0, "error": None, "metadata": {}}
    fz = _fitz()
    if fz is not None:
        try:
            doc = fz.open(path)
            info["encrypted"] = bool(doc.is_encrypted)
            if doc.needs_pass:
                if not doc.authenticate(""):
                    info["needs_password"] = True
                    info["error"] = "PDF is password-protected (user password required); text cannot be read"
                    return None, info
            info["backend"] = "pymupdf"
            info["pages"] = doc.page_count
            info["metadata"] = {k: v for k, v in (doc.metadata or {}).items() if v}
            return doc, info
        except Exception as e:
            info["error"] = "pymupdf failed: %s" % e
    try:
        import pdfplumber  # noqa
        pdf = pdfplumber.open(path)
        info["backend"] = "pdfplumber"
        info["pages"] = len(pdf.pages)
        return pdf, info
    except Exception as e:
        info["error"] = (info["error"] or "") + "; pdfplumber failed: %s" % e
    if shutil.which("pdfinfo"):
        try:
            out = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=20).stdout
            m = re.search(r"Pages:\s+(\d+)", out)
            if m:
                info["backend"] = "poppler"
                info["pages"] = int(m.group(1))
                info["encrypted"] = "Encrypted:     yes" in out
                return path, info
        except Exception as e:
            info["error"] = (info["error"] or "") + "; pdfinfo failed: %s" % e
    return None, info


def page_size(doc, info, pno):
    if info["backend"] == "pymupdf":
        r = doc[pno].rect
        return float(r.width), float(r.height)
    if info["backend"] == "pdfplumber":
        p = doc.pages[pno]
        return float(p.width), float(p.height)
    return 612.0, 792.0


def _span_kind(sp, base_size, base_line_y):
    """'sup', 'sub' or '' for a span relative to the line's dominant size/baseline."""
    if sp["flags"] & 1:
        return "sup"
    if sp["size"] < base_size * 0.85 and sp["text"].strip():
        dy = sp["oy"] - base_line_y
        if dy < -base_size * 0.18:
            return "sup"
        if dy > base_size * 0.08:
            return "sub"
    return ""


def _finish_line(page, spans):
    """spans: list of dicts text,size,font,flags,x0,y0,x1,y1,oy. Returns line dict or None."""
    spans = [s for s in spans if s["text"] != ""]
    if not spans or not "".join(s["text"] for s in spans).strip():
        return None
    # dominant size/baseline by character count
    w = {}
    for s in spans:
        w[round(s["size"], 1)] = w.get(round(s["size"], 1), 0) + len(s["text"].strip())
    tot_c = sum(w.values()) or 1
    base = max([sz for sz, c in w.items() if c >= max(2, 0.25 * tot_c)] or [max(w.items(), key=lambda kv: kv[1])[0]])
    big = [s for s in spans if abs(s["size"] - base) < 0.3] or spans
    oy = sorted(s["oy"] for s in big)[len(big) // 2]
    text, marked, mathc, tot = [], [], 0, 0
    bold = italic = 0
    remap = 0
    prev_s = None
    for s in spans:
        t = fix_ligatures(s["text"])
        if SYMBOL_FONT.match(s["font"].split("+")[-1]) and re.fullmatch(r"[A-Za-z ]+", t.strip() or "-"):
            t = "".join(SYMBOL_MAP.get(c, c) for c in t)
            remap += 1
        if MATHPI_FONT.search(s["font"]) and any(c in MATHPI_MAP for c in t):
            t = "".join(MATHPI_MAP.get(c, c) for c in t)
            remap += 1
        t, _chg = remap_math_text(s["font"], t)
        remap += int(_chg)
        n = len(t.strip())
        tot += n
        if MATH_FONT.search(s["font"]):
            mathc += n
        if s["flags"] & 16 or re.search(r"Bold|Black|Heavy|Semibold|Medi\b|-Medi|Demi", s["font"], re.I):
            bold += n
        if s["flags"] & 2 or re.search(r"Italic|Oblique|-It\b|Ital", s["font"], re.I):
            italic += n
        k = _span_kind(s, base, oy)
        if prev_s is not None and t[:1] not in (" ", "") and text and not text[-1].endswith(" ") and \
                s["x0"] - prev_s["x1"] > 0.2 * base and not k:
            text.append(" "); marked.append(" ")  # implied space between positioned spans
        prev_s = s
        text.append(t)
        if k == "sup" and t.strip():
            marked.append("^{%s}" % t.strip())
        elif k == "sub" and t.strip():
            marked.append("_{%s}" % t.strip())
        else:
            marked.append(t)
    x0 = min(s["x0"] for s in spans); x1 = max(s["x1"] for s in spans)
    y0 = min(s["y0"] for s in big); y1 = max(s["y1"] for s in big)
    font = max(spans, key=lambda s: len(s["text"]))["font"].split("+")[-1]
    return {"page": page, "x0": round(x0, 1), "y0": round(y0, 1), "x1": round(x1, 1), "y1": round(y1, 1),
            "text": re.sub(r"[ \t]+", " ", "".join(text)).strip(), "marked": re.sub(r"\}_\{", "", re.sub(r"\}\^\{", "", re.sub(r"[ \t]+", " ", "".join(marked)))).strip(),
            "size": base, "font": font, "bold": tot > 0 and bold / tot > 0.6, "italic": tot > 0 and italic / tot > 0.6,
            "mathy": round(mathc / tot, 2) if tot else 0.0, "remapped_glyphs": remap, "src": "text", "conf": None, "oy": round(oy, 1),
            "spans": [(s["text"], round(s["size"], 1), s["font"].split("+")[-1][:24], s["flags"], round(s["x0"], 1), round(s["x1"], 1)) for s in spans]}


OML_FONT = re.compile(r"CMMI|MTMI|MathItalic|Math-Italic|LMMathItalic|EUSM?\d", re.I)
OML_GREEK = "ΓΔΘΛΞΠΣΥΦΨΩ"


def oml_greek_positions(page):
    """TeX OML math-italic fonts encode upright Greek capitals at codes 0-10. When such a glyph has no Unicode
    mapping, MuPDF's text output shows the code as a digit (Copernicus: Delta -> "1"). The text trace still marks
    the glyph as unmapped (U+FFFD); return {(x0, y0) rounded: True} for those glyphs so the digit can be restored."""
    pos = {}
    try:
        for sp in page.get_texttrace():
            if not OML_FONT.search(sp.get("font", "")):
                continue
            for c in sp["chars"]:
                if c[0] == 0xFFFD:
                    pos[(round(c[3][0], 1), round(c[3][1], 1))] = True
    except Exception:
        return {}
    try:
        pos.update(overbar_positions(page))
    except Exception:
        pass
    return pos


def overbar_positions(page):
    """Overbars drawn as short vector lines (not glyphs) above one letter, e.g. a mean x-bar in TeX output. Returns
    {("bar", x0, y0): True} for the letter under each such line; the line parser then appends U+0304 (macron)."""
    bars = []
    for dr in page.get_drawings():
        r = dr["rect"]
        if r.height <= 1.0 and 2.0 <= r.width <= 14.0 and all(it[0] == "l" for it in dr.get("items", [])):
            bars.append((r.x0, (r.y0 + r.y1) / 2, r.x1))
    if not bars:
        return {}
    chars = []
    for b in page.get_text("rawdict").get("blocks", []):
        for l in b.get("lines", []):
            for s in l.get("spans", []):
                for ch in s.get("chars", []):
                    if ch["c"].isalpha():
                        chars.append(ch["bbox"])
    pos = {}
    for bx0, by, bx1 in bars:
        best, bo = None, 0.0
        for cb in chars:
            h = cb[3] - cb[1]
            if not (cb[1] - 3.0 <= by <= cb[1] + 0.4 * h):
                continue
            ov = min(bx1, cb[2]) - max(bx0, cb[0])
            cw = cb[2] - cb[0]
            if ov >= 0.6 * min(bx1 - bx0, cw) and (bx1 - bx0) <= 1.8 * cw + 1.0 and ov > bo:
                best, bo = cb, ov
        # a fraction rule has a numerator glyph just above it; an overbar does not
        if best is not None and any(cb[3] <= by + 0.5 and by - cb[3] <= 4.0 and min(bx1, cb[2]) - max(bx0, cb[0]) > 0
                                    for cb in chars):
            best = None
        if best is not None:
            pos[("bar", round(best[0], 1), round(best[1], 1))] = True
    return pos


def restore_oml_char(c, bbox, font, pos):
    if pos and ("bar", round(bbox[0], 1), round(bbox[1], 1)) in pos and c.isalpha():
        return restore_oml_char(c, bbox, font, {k: v for k, v in pos.items() if k[0] != "bar"}) + "̄"
    if pos and c.isdigit() and c != "0" and OML_FONT.search(font or "") and (round(bbox[0], 1), round(bbox[1], 1)) in pos:
        return OML_GREEK[int(c)] if int(c) < len(OML_GREEK) else c
    if pos and c == "0" and OML_FONT.search(font or "") and (round(bbox[0], 1), round(bbox[1], 1)) in pos:
        return OML_GREEK[0]
    return c


def dedup_chars(chars):
    """Drop zero-width repeats of the previous glyph. Some word-processor math exports write each math glyph twice,
    the second copy with zero width at the first one's right edge (text layer shows "SS" for S)."""
    out = []
    for ch in chars:
        cb = ch["bbox"]
        if out and ch["c"] == out[-1]["c"] and ch["c"].strip() and (cb[2] - cb[0]) < 0.05 and \
                abs(cb[0] - out[-1]["bbox"][2]) < 0.6 and abs(cb[1] - out[-1]["bbox"][1]) < 0.6:
            continue
        out.append(ch)
    return out


def lines_pymupdf(doc, pno):
    page = doc[pno]
    oml = oml_greek_positions(page)
    try:
        td = page.get_text("rawdict")
        raw = True
    except Exception:
        td = page.get_text("dict")
        raw = False
    out, images = [], []
    for b in td.get("blocks", []):
        if b.get("type") == 1:
            images.append([round(v, 1) for v in b["bbox"]])
            continue
        for l in b.get("lines", []):
            d = l.get("dir", (1, 0))
            spans = []
            for s in l.get("spans", []):
                bb = s["bbox"]
                if raw:
                    # split a span at wide character gaps (one span can cross a column gutter)
                    cur = None
                    for ch in dedup_chars(s.get("chars", [])):
                        cb = ch["bbox"]
                        if cur is not None and ch["c"].strip() and cb[0] - cur["x1"] > max(9.0, 1.2 * s["size"]):
                            spans.append(cur); cur = None
                        if cur is None:
                            cur = {"text": "", "size": s["size"], "font": s["font"], "flags": s["flags"], "x0": cb[0], "y0": bb[1],
                                   "x1": cb[2], "y1": bb[3], "oy": s["origin"][1]}
                        cur["text"] += restore_oml_char(ch["c"], cb, s["font"], oml) if oml else ch["c"]
                        if ch["c"].strip():
                            cur["x1"] = cb[2]
                    if cur is not None:
                        spans.append(cur)
                    continue
                spans.append({"text": s["text"], "size": s["size"], "font": s["font"], "flags": s["flags"],
                              "x0": bb[0], "y0": bb[1], "x1": bb[2], "y1": bb[3], "oy": s["origin"][1]})
            # split a line at wide internal gaps (fitz sometimes joins both columns on one baseline)
            segs, cur = [], []
            for sp in spans:
                if cur and sp["text"].strip():
                    last = next((c for c in reversed(cur) if c["text"].strip()), None)
                    if last is not None and sp["x0"] - last["x1"] > max(9.0, 1.2 * max(sp["size"], last["size"])):
                        segs.append(cur); cur = []
                cur.append(sp)
            if cur:
                segs.append(cur)
            for sg in segs:
                ln = _finish_line(pno + 1, sg)
                if ln:
                    ln["rotated"] = abs(d[0] - 1) > 0.05
                    out.append(ln)
    try:
        for im in page.get_image_info():
            bb = [round(v, 1) for v in im["bbox"]]
            if bb not in images:
                images.append(bb)
    except Exception:
        pass
    hrules, vrules, rects = [], [], []
    try:
        for dr in page.get_drawings():
            r = dr["rect"]
            w, h = r.width, r.height
            if h <= 2.5 and w > 15:
                hrules.append([round(r.x0, 1), round((r.y0 + r.y1) / 2, 1), round(r.x1, 1)])
            elif w <= 2.5 and h > 8:
                vrules.append([round((r.x0 + r.x1) / 2, 1), round(r.y0, 1), round(r.y1, 1)])
            elif w > 4 and h > 4:
                rects.append([round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)])
    except Exception:
        pass
    return out, {"images": images, "hrules": hrules, "vrules": vrules, "rects": rects}


def words_pymupdf(doc, pno, clip=None):
    """[(x0,y0,x1,y1,text)] for table building."""
    try:
        ws = doc[pno].get_text("words", clip=clip)
        return [(w[0], w[1], w[2], w[3], fix_ligatures(w[4])) for w in ws]
    except Exception:
        return []


# ---------------------------------------------------------------- pdfplumber backend
def lines_pdfplumber(pdf, pno):
    p = pdf.pages[pno]
    chars = sorted(p.chars, key=lambda c: (round(c["top"]), c["x0"]))
    rows = []
    for c in chars:
        if rows and abs(rows[-1][0]["top"] - c["top"]) < 2 and c["x0"] >= rows[-1][-1]["x0"] - 1:
            rows[-1].append(c)
        else:
            rows.append([c])
    out = []
    for r in rows:
        spans, cur = [], None
        prev = None
        for c in r:
            gap = c["x0"] - prev["x1"] if prev else 0
            if cur and c["fontname"] == cur["font"] and abs(c["size"] - cur["size"]) < 0.1 and gap < c["size"] * 0.15:
                cur["text"] += c["text"]; cur["x1"] = c["x1"]
            else:
                if cur:
                    spans.append(cur)
                cur = {"text": (" " if prev and gap > c["size"] * 0.15 else "") + c["text"], "size": c["size"],
                       "font": c["fontname"], "flags": 0, "x0": c["x0"], "y0": c["top"], "x1": c["x1"], "y1": c["bottom"],
                       "oy": c["bottom"]}
            prev = c
        if cur:
            spans.append(cur)
        ln = _finish_line(pno + 1, spans)
        if ln:
            out.append(ln)
    hr = [[round(l["x0"], 1), round(l["top"], 1), round(l["x1"], 1)] for l in p.lines if abs(l["top"] - l["bottom"]) < 2.5]
    imgs = [[i["x0"], i["top"], i["x1"], i["bottom"]] for i in p.images]
    return out, {"images": imgs, "hrules": hr, "vrules": [], "rects": []}


# ---------------------------------------------------------------- poppler backend
def lines_poppler(path, pno):
    if not shutil.which("pdftotext"):
        return [], {"images": [], "hrules": [], "vrules": [], "rects": []}
    with tempfile.TemporaryDirectory() as td:
        f = os.path.join(td, "o.html")
        subprocess.run(["pdftotext", "-bbox-layout", "-f", str(pno + 1), "-l", str(pno + 1), path, f],
                       capture_output=True, timeout=40)
        html = open(f, encoding="utf-8", errors="replace").read() if os.path.exists(f) else ""
    out = []
    for lm in re.finditer(r"<line[^>]*>(.*?)</line>", html, re.S):
        spans = []
        for wm in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', lm.group(1)):
            x0, y0, x1, y1 = map(float, wm.groups()[:4])
            t = re.sub(r"&amp;", "&", re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", wm.group(5))))
            spans.append({"text": (" " if spans else "") + t, "size": round((y1 - y0) * 0.8, 1), "font": "unknown",
                          "flags": 0, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "oy": y1})
        ln = _finish_line(pno + 1, spans)
        if ln:
            out.append(ln)
    return out, {"images": [], "hrules": [], "vrules": [], "rects": []}


# ---------------------------------------------------------------- OCR
def ocr_available():
    return bool(shutil.which("tesseract"))


def ocr_langs():
    try:
        out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10).stdout
        langs = [l.strip() for l in out.splitlines()[1:] if l.strip()]
    except Exception:
        langs = []
    use = [l for l in ("eng", "chi_sim") if l in langs]
    return "+".join(use) if use else (langs[0] if langs else "eng")


def render_page_png(path, doc, info, pno, dpi, out_png):
    fz = _fitz()
    if info["backend"] == "pymupdf" and fz is not None:
        pix = doc[pno].get_pixmap(dpi=dpi)
        pix.save(out_png)
        return True
    if shutil.which("pdftoppm"):
        base = out_png[:-4]
        subprocess.run(["pdftoppm", "-r", str(dpi), "-f", str(pno + 1), "-l", str(pno + 1), "-png", "-singlefile", path, base],
                       capture_output=True, timeout=60)
        return os.path.exists(out_png)
    return False


def preprocess_png(png):
    """Grayscale + autocontrast + mild sharpen (+ deskew via tesseract later). Best effort."""
    try:
        from PIL import Image, ImageOps, ImageFilter
        im = Image.open(png).convert("L")
        im = ImageOps.autocontrast(im, cutoff=1)
        im = im.filter(ImageFilter.SHARPEN)
        im.save(png)
        return True
    except Exception:
        return False


def ocr_png(png, page_no, scale, lang, timeout=60):
    """Run tesseract TSV; return lines in PDF points (scale = 72/dpi)."""
    try:
        r = subprocess.run(["tesseract", png, "stdout", "-l", lang, "--psm", "1", "tsv"], capture_output=True,
                           text=True, timeout=timeout)
    except Exception as e:
        return [], "tesseract failed: %s" % e
    rows = [l.split("\t") for l in r.stdout.splitlines()[1:]]
    groups = {}
    for c in rows:
        if len(c) < 12 or c[0] != "5":
            continue
        t = c[11]
        if not t.strip():
            continue
        key = (int(c[2]), int(c[3]), int(c[4]))
        x, y, w, h, conf = int(c[6]), int(c[7]), int(c[8]), int(c[9]), float(c[10])
        groups.setdefault(key, []).append((x, y, w, h, conf, t))
    out = []
    split = {}
    for key, ws in groups.items():
        ws = sorted(ws, key=lambda w: w[0])
        hmed = sorted(w[3] for w in ws)[len(ws) // 2]
        seg, k = [ws[0]], 0
        for wd in ws[1:]:
            if wd[0] - (seg[-1][0] + seg[-1][2]) > max(2.2 * hmed, 9 / scale):  # column gutter inside one OCR line
                split[key + (k,)] = seg; seg = []; k += 1
            seg.append(wd)
        split[key + (k,)] = seg
    groups = split
    for key in sorted(groups, key=lambda k: (min(w[1] for w in groups[k]), k)):
        ws = sorted(groups[key], key=lambda w: w[0])
        x0 = min(w[0] for w in ws) * scale; y0 = min(w[1] for w in ws) * scale
        x1 = max(w[0] + w[2] for w in ws) * scale; y1 = max(w[1] + w[3] for w in ws) * scale
        conf = sum(w[4] for w in ws) / len(ws)
        hs = sorted(w[3] for w in ws)[len(ws) // 2] * scale
        text = " ".join(w[5] for w in ws)
        low = [w[5] for w in ws if w[4] < 60]
        out.append({"page": page_no, "x0": round(x0, 1), "y0": round(y0, 1), "x1": round(x1, 1), "y1": round(y1, 1),
                    "text": text, "marked": text, "size": round(hs * 1.05, 1), "font": "ocr", "bold": False, "italic": False,
                    "mathy": 0.0, "src": "ocr", "conf": round(conf, 1), "oy": round(y1, 1), "low_conf_words": low[:20],
                    "spans": [(text, round(hs, 1), "ocr", 0, round(x0, 1), round(x1, 1))]})
    return out, None


def page_lines(path, doc, info, pno, force_ocr=False, ocr_dpi=300, workdir="/tmp"):
    """Return (lines, graphics, page_quality)."""
    q = {"page": pno + 1, "text_chars": 0, "garble": 0.0, "ocr": False, "ocr_conf": None, "note": ""}
    if info["backend"] == "pymupdf":
        lines, gfx = lines_pymupdf(doc, pno)
    elif info["backend"] == "pdfplumber":
        lines, gfx = lines_pdfplumber(doc, pno)
    else:
        lines, gfx = lines_poppler(path, pno)
    alltext = "".join(l["text"] for l in lines)
    q["text_chars"] = len(alltext)
    q["garble"] = round(garble_ratio(alltext), 3)
    w, h = page_size(doc, info, pno) if doc is not None else (612, 792)
    big_image = any((b[2] - b[0]) * (b[3] - b[1]) > 0.5 * w * h for b in gfx["images"])
    need = force_ocr or q["text_chars"] < 80 or q["garble"] > 0.05 or (big_image and q["text_chars"] < 400)
    if need:
        reason = "forced" if force_ocr else ("no text layer" if q["text_chars"] < 80 else
                                            ("garbled font encoding" if q["garble"] > 0.05 else "page is mostly an image"))
        if ocr_available() and doc is not None:
            png = os.path.join(workdir, "ocr_p%03d.png" % (pno + 1))
            if render_page_png(path, doc, info, pno, ocr_dpi, png):
                preprocess_png(png)
                olines, err = ocr_png(png, pno + 1, 72.0 / ocr_dpi, ocr_langs())
                for l in olines:
                    alnum = len(re.findall(r"[0-9A-Za-z\u4e00-\u9fff]", l["text"]))
                    tall = (l["y1"] - l["y0"]) > 2.5 * max(1.0, (l["x1"] - l["x0"]) / max(1, len(l["text"]))) * 1.8 and (l["y1"] - l["y0"]) > 30
                    if l["conf"] < 45 or (l["conf"] < 70 and alnum < 6) or tall:
                        l["role"] = "ocr_noise"  # logos, rotated side labels, specks: kept out of the body, listed
                if olines:
                    q["ocr"] = True
                    q["ocr_conf"] = round(sum(l["conf"] for l in olines) / len(olines), 1)
                    q["note"] = "OCR used (%s); tesseract mean line confidence %.0f" % (reason, q["ocr_conf"])
                    return olines, gfx, q
                q["note"] = "OCR attempted (%s) but returned no text%s" % (reason, (": " + err) if err else "")
            else:
                q["note"] = "OCR needed (%s) but page could not be rendered" % reason
        else:
            q["note"] = "OCR needed (%s) but tesseract is not available" % reason
    return lines, gfx, q


if __name__ == "__main__":
    import json
    p = sys.argv[1]
    doc, info = open_pdf(p)
    print(json.dumps(info))
    for i in range(min(info["pages"], int(sys.argv[2]) if len(sys.argv) > 2 else 1)):
        ls, g, q = page_lines(p, doc, info, i)
        print(json.dumps(q))
        for l in ls[:40]:
            print(l["x0"], l["y0"], l["size"], l["bold"], l["mathy"], l["marked"][:90])
