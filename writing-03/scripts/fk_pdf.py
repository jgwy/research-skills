"""Measure a rendered PDF: page size, fonts (embedded?), body font size, line pitch, text block, columns,
unresolved references. PyMuPDF if importable, else poppler (pdfinfo, pdffonts, pdftotext -bbox-layout)."""
import re, statistics
from collections import Counter
from fk_common import run, which

PT2MM = 25.4 / 72


def _fonts_poppler(pdf):
    rc, out, _ = run(["pdffonts", pdf], timeout=20)
    fonts = []
    if rc != 0:
        return None
    for line in out.split("\n")[2:]:
        if not line.strip():
            continue
        parts = line.split()
        # name type ... emb sub uni object ID
        try:
            emb = parts[-5]
            fonts.append({"name": parts[0], "type": " ".join(parts[1:-5]), "embedded": emb == "yes"})
        except Exception:
            pass
    return fonts


def merge_lines(lines):
    """Join fragments of one visual line (same baseline, small horizontal gap), e.g. '1.1' + 'Introduction'."""
    lines = sorted(lines, key=lambda l: (round(l["base"]), l["x0"]))
    out = []
    for l in lines:
        if out:
            p = out[-1]
            if abs(p["base"] - l["base"]) < 1.5 and 0 <= l["x0"] - p["x1"] < 40:
                p["text"] = p["text"] + " " + l["text"]
                p["x1"] = max(p["x1"], l["x1"])
                p["y0"] = min(p["y0"], l["y0"])
                p["y1"] = max(p["y1"], l["y1"])
                p["bold"] = p["bold"] and l["bold"] if len(l["text"]) > 3 else p["bold"]
                continue
        out.append(dict(l))
    return out


def _spans_fitz(pdf, max_pages=12):
    import fitz  # noqa
    doc = fitz.open(pdf)
    pages = []
    for pi, page in enumerate(doc):
        if pi >= max_pages:
            break
        W, H = page.rect.width, page.rect.height
        lines = []
        d = page.get_text("dict")
        for b in d.get("blocks", []):
            for l in b.get("lines", []):
                spans = [s for s in l.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                txt = "".join(s["text"] for s in spans)
                sizes = Counter()
                for s in spans:
                    sizes[round(s["size"], 1)] += len(s["text"].strip())
                fonts = Counter()
                for s in spans:
                    fonts[s["font"]] += len(s["text"].strip())
                x0 = min(s["bbox"][0] for s in spans)
                x1 = max(s["bbox"][2] for s in spans)
                y0 = min(s["bbox"][1] for s in spans)
                y1 = max(s["bbox"][3] for s in spans)
                base = statistics.median([s.get("origin", (0, s["bbox"][3]))[1] for s in spans])
                bold = any("bold" in s["font"].lower() or (s.get("flags", 0) & 16) for s in spans)
                lines.append({"text": txt, "size": sizes.most_common(1)[0][0], "font": fonts.most_common(1)[0][0],
                              "x0": x0, "x1": x1, "y0": y0, "y1": y1, "base": base, "bold": bool(bold)})
        pages.append({"w": W, "h": H, "lines": merge_lines(lines)})
    n = len(doc)
    fonts = []
    seen = set()
    for pi in range(min(n, 30)):
        for f in doc.get_page_fonts(pi, full=True):
            name = f[3]
            if name in seen:
                continue
            seen.add(name)
            ext = f[1]
            fonts.append({"name": name, "type": f[2], "embedded": bool(ext) and ext != "n/a"})
    full_text = "\n".join(doc[i].get_text() for i in range(n))
    return n, pages, fonts, full_text


def _spans_poppler(pdf, max_pages=12):
    rc, out, _ = run(["pdftotext", "-bbox-layout", "-f", "1", "-l", str(max_pages), pdf, "-"], timeout=25)
    pages = []
    for pm in re.finditer(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', out, re.S):
        W, H = float(pm.group(1)), float(pm.group(2))
        lines = []
        for lm in re.finditer(r'<line xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</line>', pm.group(3), re.S):
            words = re.findall(r">([^<]*)</word>", lm.group(5))
            x0, y0, x1, y1 = map(float, lm.groups()[:4])
            h = y1 - y0
            lines.append({"text": " ".join(words), "size": round(h / 1.2, 1), "font": "?", "x0": x0, "x1": x1,
                          "y0": y0, "y1": y1, "base": y1 - 0.2 * h, "bold": False})
        pages.append({"w": W, "h": H, "lines": lines})
    rc, info, _ = run(["pdfinfo", pdf], timeout=15)
    m = re.search(r"Pages:\s+(\d+)", info)
    n = int(m.group(1)) if m else len(pages)
    rc, txt, _ = run(["pdftotext", "-layout", pdf, "-"], timeout=25)
    return n, pages, _fonts_poppler(pdf) or [], txt


def measure(pdf):
    res = {"pdf": pdf, "engine": None}
    try:
        n, pages, fonts, text = _spans_fitz(pdf)
        res["engine"] = "pymupdf"
    except Exception as ex:
        if not which("pdftotext"):
            return {"pdf": pdf, "error": "no PyMuPDF and no poppler: %s" % ex}
        n, pages, fonts, text = _spans_poppler(pdf)
        res["engine"] = "poppler"
    res["pages"] = n
    if not pages:
        res["error"] = "no text extracted"
        return res
    W, H = pages[0]["w"], pages[0]["h"]
    res["page_mm"] = [round(W * PT2MM, 1), round(H * PT2MM, 1)]
    res["fonts"] = fonts
    res["all_fonts_embedded"] = bool(fonts) and all(f["embedded"] for f in fonts)
    res["not_embedded"] = [f["name"] for f in fonts if not f["embedded"]]
    # body size = size with most characters
    cnt = Counter()
    fcnt = Counter()
    for p in pages:
        for l in p["lines"]:
            cnt[l["size"]] += len(l["text"])
            fcnt[l["font"]] += len(l["text"])
    body = cnt.most_common(1)[0][0]
    res["body_size_pt"] = body
    res["max_size_p1"] = max((l["size"] for l in pages[0]["lines"]), default=None)
    res["body_font"] = fcnt.most_common(1)[0][0]
    res["size_histogram"] = [[s, c] for s, c in cnt.most_common(6)]
    # text block from body-size lines over pages 1..n (skip header/footer lines: those with other sizes
    # within 12 mm of the page edge)
    # running header/footer lines: same text (digits masked) at the same height on several pages
    from collections import defaultdict
    rep = defaultdict(set)
    for pi, p in enumerate(pages):
        for l in p["lines"]:
            rep[(round(l["y0"] / 3), re.sub(r"\d+", "#", l["text"].strip()))].add(pi)
    for p in pages:
        ys = sorted(set(round(l["y0"], 1) for l in p["lines"]))
        for l in p["lines"]:
            key = (round(l["y0"] / 3), re.sub(r"\d+", "#", l["text"].strip()))
            top, bot = l["y1"] < 0.12 * p["h"], l["y0"] > 0.88 * p["h"]
            below = [y for y in ys if y > l["y1"] + 0.5]
            above = [y for y in (round(x["y1"], 1) for x in p["lines"]) if y < l["y0"] - 0.5]
            isolated = (top and (not below or below[0] - l["y1"] > 1.6 * body)) or \
                       (bot and (not above or l["y0"] - max(above) > 1.6 * body))
            l["hf"] = (top or bot) and (len(rep[key]) >= 2 or re.fullmatch(r"\W*(\d+|[ivxlcIVXLC]+)\W*", l["text"].strip()) is not None
                                        or (l["size"] < body - 0.6 and isolated))
    bx0, bx1, by0, by1 = [], [], [], []
    for p in pages:
        nb = [l for l in p["lines"] if not l.get("hf")]
        if nb:
            bx0.append(min(l["x0"] for l in nb)); bx1.append(max(l["x1"] for l in nb))
            by0.append(min(l["y0"] for l in nb)); by1.append(max(l["y1"] for l in nb))
    xs0, xs1, ys0, ys1, pitches, col_counts = [], [], [], [], [], []
    for p in pages:
        bl = [l for l in p["lines"] if abs(l["size"] - body) <= 0.3 and len(l["text"]) > 3]
        if not bl:
            continue
        xs0.append(min(l["x0"] for l in bl))
        xs1.append(max(l["x1"] for l in bl))
        ys0.append(min(l["y0"] for l in bl))
        ys1.append(max(l["y1"] for l in bl))
        # columns: cluster x0 of long lines
        longl = [l for l in bl if (l["x1"] - l["x0"]) > 0.25 * p["w"]]
        starts = sorted(set(round(l["x0"] / 10) for l in longl))
        clusters = []
        for s in starts:
            if not clusters or s - clusters[-1][-1] > 3:
                clusters.append([s])
            else:
                clusters[-1].append(s)
        big = [c for c in clusters if sum(1 for l in longl if round(l["x0"] / 10) in c) >= 4]
        widths = [l["x1"] - l["x0"] for l in longl]
        if longl:
            col_counts.append(2 if (len(big) >= 2 and statistics.median(widths) < 0.6 * (max(xs1) - min(xs0))) else 1)
        # line pitch within a column
        bycol = {}
        for l in bl:
            bycol.setdefault(round(l["x0"] / 40), []).append(l["base"])
        for v in bycol.values():
            v = sorted(set(round(b, 1) for b in v))
            for a, b in zip(v, v[1:]):
                d = b - a
                if 0.8 * body < d < 3.2 * body:
                    pitches.append(round(d, 2))
    if bx0:
        res["text_block_mm"] = {"left": round(min(bx0) * PT2MM, 1), "right": round((W - max(bx1)) * PT2MM, 1),
                                "top": round(min(by0) * PT2MM, 1), "bottom": round((H - max(by1)) * PT2MM, 1)}
        res["text_block_method"] = "extent of all non-header/footer text lines over the first %d pages" % len(pages)
    if pitches:
        pc = Counter(pitches).most_common(1)[0][0]
        res["line_pitch_pt"] = pc
        res["pitch_over_size"] = round(pc / body, 2) if body else None
    if col_counts:
        res["columns"] = Counter(col_counts).most_common(1)[0][0]
    res["unresolved_refs"] = len(re.findall(r"\?\?", text))
    res["unresolved_cites"] = len(re.findall(r"\[\?\]", text))
    res["text_chars"] = len(text)
    res["has_contents"] = bool(re.search(r"(?im)^\s*(table of )?contents\s*$", text))
    # header/footer text on page 2 (or 1)
    p = pages[1] if len(pages) > 1 else pages[0]
    top = [l["text"] for l in p["lines"] if l.get("hf") and l["y1"] < 0.5 * p["h"]]
    bot = [l["text"] for l in p["lines"] if l.get("hf") and l["y0"] > 0.5 * p["h"]]
    res["header_text_p2"] = top[:3]
    res["footer_text_p2"] = bot[:3]
    caps = re.findall(r"(?m)^\s*((?:Table|Fig\.|Figure|Tab\.)\s*[\dA-Z][\d.\-–]*[.:]?)", text)
    res["caption_labels"] = caps[:30]
    heads = []
    for pg in pages:
        for l in pg["lines"]:
            if l["bold"] and re.match(r"^(Chapter\s*\d+|\d+(\.\d+)*\.?)\s*[A-Z]", l["text"]) and len(l["text"]) < 120:
                heads.append(l["text"].strip())
    res["numbered_headings"] = heads[:40]
    # rendered-page checks: text outside the text block, near-empty pages, embedded images
    try:
        import fitz
        doc = fitz.open(pdf)
        res["images_per_page"] = [len(pg.get_images(full=True)) for pg in doc]
        res["images_in_pdf"] = sum(res["images_per_page"])
        res["near_empty_pages"] = [i + 1 for i, pg in enumerate(doc) if len(pg.get_text().strip()) < 40 and not pg.get_images()]
    except Exception:
        rc, out, _ = run(["pdfimages", "-list", pdf], timeout=20)
        res["images_in_pdf"] = max(0, len([l for l in out.split("\n")[2:] if l.strip()])) if rc == 0 else None
    if bx0:
        L, R = min(bx0), max(bx1)
        outside = []
        for pi, p in enumerate(pages):
            for l in p["lines"]:
                if l.get("hf"):
                    continue
                if l["x1"] > R + 0.5 or l["x0"] < L - 0.5:
                    outside.append("p%d: %s" % (pi + 1, l["text"][:40]))
        res["text_outside_block"] = outside[:10]
    res["_text"] = text
    return res
