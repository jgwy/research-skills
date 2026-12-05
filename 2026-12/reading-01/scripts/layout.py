#!/usr/bin/env python3
"""layout: header/footer removal, column detection, reading order, paragraph blocks and block roles.

Input: per-page lines from pdflines.page_lines. Output: ordered blocks with ids "p<page>-b<n>".
Roles: title, authors, affiliation, abstract, keywords, heading, paragraph, caption, equation, footnote,
reference, table (inserted by tables.py), figure, margin_note, header, footer, front_matter.
"""
import re
from collections import Counter

CAPTION_RE = re.compile(r"^\s*((Supplementary\s+|Extended\s+Data\s+|S)?(Fig\.?|Figure|FIGURE|Table|TABLE|Scheme|Algorithm|Chart|Plate|Box)"
                        r"\s*([A-Z]?[0-9]+[A-Za-z]?|[IVX]+)\b\s*[.:|\-–—]?|(图|表)\s*[0-9一二三四五六七八九十]+)")
NUM_HEAD_RE = re.compile(r"^(\d+(\.\d+){0,4}|[IVX]{1,5}|[A-H](\.\d+)*)\.?\s+(?=[A-Z一-鿿])")
KNOWN_HEADS = re.compile(r"^(abstract|summary|introduction|background|related work|methods?|materials and methods|"
                         r"methodology|experimental( section| details)?|results?( and discussion)?|discussion|conclusions?|"
                         r"conclusions? and outlook|references|bibliography|literature cited|acknowledge?ments?|funding|"
                         r"author contributions|competing interests|conflicts? of interest|data availability|"
                         r"code availability|code and data availability|supporting information|supplementary material|"
                         r"appendix( [A-Z])?|abbreviations|keywords|摘要|关键词|引言|前言|方法|结果|讨论|结论|参考文献|致谢)\b", re.I)
REF_HEAD = re.compile(r"^(\d+\.?\s*)?(references|bibliography|literature cited|works cited|参考文献)\s*$", re.I)
EQNUM_RE = re.compile(r"\(\s*([0-9]+[a-z]?|[A-Z]?[0-9]+(\.[0-9]+)?[a-z]?)\s*\)\s*$")
PAGE_NUM_RE = re.compile(r"^(page\s*)?\d{1,4}(\s*(/|of)\s*\d{1,4})?$|^[-–]\s*\d+\s*[-–]$", re.I)
MATH_CHARS = set("=+−±×÷∑∏∫∂∇√∞≈≠≤≥∈∉"
                 "⊂⊆∪∩→⇒∀∃αβγδεθλμπσ"
                 "φωΔΣΩ^_|‖⟨⟩")


def norm_sig(t):
    t = re.sub(r"\d+", "#", t.lower())
    return re.sub(r"\s+", " ", t).strip()[:60]


def body_size(lines):
    c = Counter()
    for l in lines:
        c[round(l["size"] * 2) / 2] += len(l["text"])
    return c.most_common(1)[0][0] if c else 10.0


def mark_headers_footers(pages, sizes):
    """pages: list of lists of lines; sizes: list of (w,h). Sets l['role'] in {'header','footer'}."""
    n = len(pages)
    sig_pages = Counter()
    for pl, (w, h) in zip(pages, sizes):
        seen = set()
        for l in pl:
            if l["y1"] < 0.1 * h or l["y0"] > 0.9 * h:
                seen.add(norm_sig(l["text"]))
        for s in seen:
            sig_pages[s] += 1
    thr = max(2, int(0.3 * n + 0.5)) if n >= 3 else 2
    removed = []
    for pl, (w, h) in zip(pages, sizes):
        for l in pl:
            top, bot = l["y1"] < 0.1 * h, l["y0"] > 0.9 * h
            if not (top or bot):
                continue
            t = l["text"].strip()
            rep = n >= 2 and sig_pages[norm_sig(t)] >= thr and not (re.fullmatch(r"\d{1,3}", t) and not (l["y1"] < 0.075 * h or l["y0"] > 0.925 * h))
            # a bare number is a page number only in the outer 7.5 % (a section number '4' can sit at the body top)
            pnum = bool(PAGE_NUM_RE.match(t)) and (l["y1"] < 0.075 * h or l["y0"] > 0.925 * h or not re.fullmatch(r"\d{1,3}", t))
            if rep or pnum or (bot and re.search(r"https?://doi\.org|doi:|©|copyright|licen[cs]e|journal", t, re.I) and n >= 2
                               and sig_pages[norm_sig(t)] >= 2):
                l["role"] = "header" if top else "footer"
                removed.append({"page": l["page"], "where": l["role"], "text": t[:120]})
    # isolated publisher/licence lines in the outer 7 % (e.g. page-1 'Published by ... on behalf of ...'), set apart
    # from the body by a gap of > 1.5 line heights, are page furniture even if they do not repeat
    furn = re.compile(r"published by|on behalf of|\u00a9|copyright|creative commons|licen[cs]e|all rights reserved|"
                      r"downloaded from|journal homepage|www\.|https?://|doi\.org|e-?mail|vol\.|volume", re.I)
    for pl, (w, h) in zip(pages, sizes):
        body = [l for l in pl if not l.get("role")]
        for l in body:
            if l["y0"] > 0.93 * h and furn.search(l["text"]):
                above = [m for m in body if m is not l and m["y1"] <= l["y0"] + 1 and m["x1"] > l["x0"] and m["x0"] < l["x1"]]
                if not above or l["y0"] - max(m["y1"] for m in above) > 1.5 * l["size"]:
                    l["role"] = "footer"
                    removed.append({"page": l["page"], "where": "footer", "text": l["text"][:120]})
            elif l["y1"] < 0.07 * h and furn.search(l["text"]):
                below = [m for m in body if m is not l and m["y0"] >= l["y1"] - 1 and m["x1"] > l["x0"] and m["x0"] < l["x1"]]
                if not below or min(m["y0"] for m in below) - l["y1"] > 1.5 * l["size"]:
                    l["role"] = "header"
                    removed.append({"page": l["page"], "where": "header", "text": l["text"][:120]})
    return removed


def merge_same_baseline(lines):
    """Merge fragments on one baseline (e.g. '2' + 'Methods') when the gap is small."""
    lines = sorted(lines, key=lambda l: (round(l["oy"]), l["x0"]))
    out = []
    for l in lines:
        if out:
            p = out[-1]
            ov = min(p["y1"], l["y1"]) - max(p["y0"], l["y0"])
            gap = l["x0"] - p["x1"]
            if (abs(p["oy"] - l["oy"]) < 2.0 and ov > 0.5 * min(p["y1"] - p["y0"], l["y1"] - l["y0"])
                    and (-1 < gap < max(12, 1.6 * p["size"]) or (re.fullmatch(r"(\d+(\.\d+){0,4}|[A-Z](\.\d+)*|[IVX]+)\.?", p["text"].strip())
                                                                   and gap < 4 * p["size"]))
                    and p.get("role") == l.get("role")
                    # two full text lines facing each other across a narrow column gutter are not fragments of one line
                    and not (gap > 0.6 * p["size"] and min(p["x1"] - p["x0"], l["x1"] - l["x0"]) > 120
                             and len(p["text"].split()) >= 4 and len(l["text"].split()) >= 4)):
                sep = "" if gap < 0.15 * p["size"] else " "
                p["text"] = (p["text"] + sep + l["text"]).strip()
                p["marked"] = (p["marked"] + sep + l["marked"]).strip()
                p["x1"] = max(p["x1"], l["x1"]); p["y0"] = min(p["y0"], l["y0"]); p["y1"] = max(p["y1"], l["y1"])
                p["spans"] = p["spans"] + l["spans"]
                p["mathy"] = max(p["mathy"], l["mathy"])
                p["bold"] = p["bold"] and l["bold"]
                continue
        out.append(dict(l))
    return out


def detect_columns(lines, w):
    """Return list of column x-ranges [(x0,x1)] for body lines (1, 2 or 3 columns)."""
    body = [l for l in lines if not l.get("role")]
    if len(body) < 8:
        return [(0, w)]
    L = min(l["x0"] for l in body); R = max(l["x1"] for l in body)
    span = R - L
    if span < 100:
        return [(L, R)]

    def best_gutter(ls, lo, hi):
        best = None
        x = lo
        while x <= hi:
            rl = [l for l in ls if l["x0"] >= x - 1.5]
            ll = [l for l in ls if l["x1"] <= x + 1.5]
            # a crossing line vetoes the gutter only if it is interleaved with column text on both sides
            cross = 0
            for l in ls:
                if l["x0"] < x - 1.5 and l["x1"] > x + 1.5:
                    yc, r = (l["y0"] + l["y1"]) / 2, 3.0 * l["size"]
                    if any(abs((m["y0"] + m["y1"]) / 2 - yc) < r for m in ll) and any(abs((m["y0"] + m["y1"]) / 2 - yc) < r for m in rl):
                        cross += 1
            left, right = len(ll), len(rl)
            if best is None or cross < best[0] or (cross == best[0] and min(left, right) > best[2]):
                best = (cross, x, min(left, right))
            x += 2
        return best

    narrow_ls = [l for l in body if (l["x1"] - l["x0"]) < 0.6 * span]
    if len(narrow_ls) >= 8:
        body = narrow_ls
    # Three prose columns can also have a perfectly clean two-column partition.
    # Require three distinct repeated left margins and actual gaps between their text.
    clusters = []
    for line in sorted(body, key=lambda l: l["x0"]):
        if not clusters or line["x0"] - clusters[-1][0]["x0"] > max(6, 0.025 * span):
            clusters.append([])
        clusters[-1].append(line)
    dense = [group for group in clusters if len(group) >= max(4, 0.18 * len(body))]
    if len(dense) == 3:
        cuts = []
        for left, right in zip(dense, dense[1:]):
            end = sorted(l["x1"] for l in left)[int(0.8*(len(left)-1))]
            start = min(l["x0"] for l in right)
            if start-end < max(8,0.018*span):
                break
            cuts.append((end+start)/2)
        prose = lambda l: len(re.findall(r"[A-Za-z]{2,}|[一-鿿]{2}", l["text"])) >= 3
        if len(cuts) == 2 and all(sum(prose(l) for l in group) >= 3 for group in dense):
            edges = [L, *cuts, R]
            return list(zip(edges, edges[1:]))
    b = best_gutter(body, L + 0.3 * span, L + 0.7 * span)
    if not b:
        return [(L, R)]
    cross, gx, mn = b

    def _clean_unbalanced(gx):
        # a clean gutter (no crossing line) with few lines on one side, e.g. a figure + its caption in one column
        # and body text in the other: both sides must hold column-width text lines, not equation numbers or labels
        ll = [l["x1"] - l["x0"] for l in body if l["x1"] <= gx + 1.5]
        rl = [l["x1"] - l["x0"] for l in body if l["x0"] >= gx - 1.5]
        if min(len(ll), len(rl)) < 5:
            return False
        med = lambda v: sorted(v)[len(v) // 2]
        return med(ll) >= 0.35 * span and med(rl) >= 0.35 * span
    if cross == 0 and mn < max(4, 0.15 * len(body)) and _clean_unbalanced(gx):
        mn = max(4, 0.15 * len(body))
    if cross > max(2, 0.12 * len(body)) or mn < max(4, 0.15 * len(body)):
        # try 3 columns: two gutters near 1/3 and 2/3
        b1 = best_gutter(body, L + 0.25 * span, L + 0.42 * span)
        b2 = best_gutter(body, L + 0.58 * span, L + 0.75 * span)
        if b1 and b2 and b1[0] <= 0.08 * len(body) and b2[0] <= 0.08 * len(body) and min(b1[2], b2[2]) >= 0.2 * len(body):
            for a, z in ((L, b1[1]), (b1[1], b2[1]), (b2[1], R)):
                side = [l for l in body if l["x0"] >= a - 1.5 and l["x1"] <= z + 1.5]
                npro = sum(1 for l in side if l.get("mathy", 0) < 0.3 and len(re.findall(r"[A-Za-z]{3,}", l["text"])) >= 4)
                neq = sum(1 for l in side if re.fullmatch(r"\(\s*[0-9]+[a-z]?\s*\)", l["text"].strip()))
                if side and npro < 3 and neq >= 0.3 * len(side):
                    return [(L, R)]   # a "column" of equation numbers (see the 2-column check below)
            return [(L, b1[1]), (b1[1], b2[1]), (b2[1], R)]
        return [(L, R)]
    # a "column" made only of equation numbers / math fragments (display equations with right-aligned numbers in a
    # one-column page) is not a text column
    def _prose(l):
        t = l["text"]
        return l.get("mathy", 0) < 0.3 and len(re.findall(r"[A-Za-z]{3,}", t)) >= 4
    for side in ([l for l in body if l["x1"] <= gx + 1.5], [l for l in body if l["x0"] >= gx - 1.5]):
        npro = sum(1 for l in side if _prose(l))
        neq = sum(1 for l in side if re.fullmatch(r"\(\s*[0-9]+[a-z]?\s*\)", l["text"].strip()))
        if side and npro < 3 and neq >= 0.3 * len(side):
            return [(L, R)]
    # extend gutter to its full empty width
    lx = max([l["x1"] for l in body if l["x1"] <= gx + 1.5] or [gx])
    rx = min([l["x0"] for l in body if l["x0"] >= gx - 1.5] or [gx])
    narrow = sum(1 for l in body if (l["x1"] - l["x0"]) < 0.62 * span)
    if narrow < 0.4 * len(body):
        return [(L, R)]
    return [(L, (lx + rx) / 2), ((lx + rx) / 2, R)]


def assign_columns(lines, cols):
    for l in lines:
        if len(cols) == 1:
            l["col"] = 0
            continue
        inside = [i for i, (a, b) in enumerate(cols) if l["x0"] >= a - 3 and l["x1"] <= b + 3]
        l["col"] = inside[0] if inside else -1  # -1 = spans the gutter


def mark_equation_zones(lines, cols):
    """Seed display-equation zones at equation numbers '(n)' / math-font lines; grow over non-paragraph lines."""
    zid = 0
    for c in range(-1, len(cols)):
        cl = sorted([l for l in lines if l.get("col") == c and not l.get("role")], key=lambda l: l["y0"])
        if not cl:
            continue
        L = min(l["x0"] for l in cl); R = max(l["x1"] for l in cl)

        def full(l):
            return l["x1"] >= R - 4 and l["x0"] <= L + 14 and len(l["text"]) > 35 and l["mathy"] < 0.3

        def seed(l):
            t = l["text"].strip()
            if re.fullmatch(r"\(\s*[0-9]+[a-z]?\s*\)", t) and l["x0"] > (L + R) / 2:
                return True
            if EQNUM_RE.search(t) and _mathish(t) and not full(l) and not CAPTION_RE.match(t):
                return True
            return l["mathy"] >= 0.35 and not full(l) and len(t) < 120
        for i, l in enumerate(cl):
            if "eqz" in l or not seed(l):
                continue
            zid += 1
            l["eqz"] = zid
            for rng in (range(i - 1, -1, -1), range(i + 1, len(cl))):
                edge = l
                for j in rng:
                    m = cl[j]
                    gap = (edge["y0"] - m["y1"]) if j < i else (m["y0"] - edge["y1"])
                    if gap > 1.4 * max(m["size"], edge["size"]) or full(m) or "eqz" in m:
                        break
                    t = m["text"].rstrip()
                    if t.endswith(":") or (j < i and t.endswith(".") and len(t) > 25) or CAPTION_RE.match(t) or is_heading_line(m, m["size"] + 1):
                        break
                    if m["x0"] <= L + 2 and m["mathy"] < 0.2 and not _mathish(t) and len(t) > 30:
                        break
                    # a prose line (paragraph start after the equation, e.g. indented "Here, the ...") ends the zone
                    if m["mathy"] < 0.2 and len(re.findall(r"[A-Za-z]{3,}", t)) >= 7 and not re.search(r"[=<>≤≥∑∫]", t):
                        break
                    # a sentence lead-in above the equation ("... defined as", "given by") or a long prose line with
                    # an inline '=' is text, not part of the display (its glyphs would be interleaved into the rebuild)
                    nw = len(re.findall(r"[A-Za-z]{3,}", t))
                    if m["mathy"] < 0.2 and not re.search(r"[=<>≤≥∑∫±×]", t) and (
                            nw >= 3 or re.search(r"\b(as|by|is|that|where|written|given|follows?|obtain|get|using)\s*[:,]?$", t)):
                        break
                    if m["mathy"] < 0.25 and nw >= 8:
                        break
                    m["eqz"] = zid
                    edge = m


def reading_order(lines, cols):
    """XY-cut style: spanning lines cut the page into bands; inside a band, columns left to right."""
    lines = sorted(lines, key=lambda l: (l["y0"], l["x0"]))
    if len(cols) == 1:
        return lines
    # rotated side labels (e.g. a preprint-server stamp in the margin) must not cut the page into bands
    side = [l for l in lines if l.get("rotated")]
    lines = [l for l in lines if not l.get("rotated")]
    out, band = [], []

    def flush():
        for c in range(len(cols)):
            out.extend(sorted([l for l in band if l["col"] == c], key=lambda l: (l["y0"], l["x0"])))
        band.clear()

    for l in lines:
        if l["col"] == -1:
            # a spanning line ends the band only if no column line in the band lies below it
            flush()
            out.append(l)
        else:
            band.append(l)
    flush()
    return out + side


def is_caption_start(l, bsize):
    """'Figure 3.' / 'Fig 2.' / 'Table 1:' / bold label; not body mentions such as 'Fig. 10 shows'."""
    t = l["text"]
    m = CAPTION_RE.match(t)
    if not m:
        return False
    lab = m.group(0)
    styled = l.get("bold") or l["size"] < bsize - 0.4
    if not styled and re.match(r"^\s*(Fig|Tab)\.", t):
        return False  # 'Fig. 2b. Thus, ...' is a wrapped body sentence
    if re.search(r"[.:|\-–—]\s*$", lab) and not re.match(r"^\s*(Fig|Tab)\.\s*\S+\s*$", lab):
        return True
    rest = t[m.end():].lstrip()
    if not rest:
        return True
    if re.match(r"^\s*(Fig|Tab)\.\s*[A-Z]?\d+[a-z]?[.:]\s", t):
        return True
    if l.get("bold") or l["size"] < bsize - 0.4:
        return rest[:1].isupper() or not rest[:1].isalpha()
    return False


def is_heading_line(l, bsize):
    t = l["text"].strip()
    if len(t) > 160 or len(t) < 2 or CAPTION_RE.match(t):
        return False
    if re.search(r"[.,;:]\s*$", t) and not re.match(r"^\d+(\.\d+)*\.?\s", t) and not KNOWN_HEADS.match(t):
        return False
    words = t.split()
    bigger = l["size"] >= bsize + (2.5 if l.get("src") == "ocr" else 0.9)
    if l.get("src") == "ocr":
        if (NUM_HEAD_RE.match(t) or KNOWN_HEADS.match(t)) and len(words) <= 10 and not re.search(r"[.,;]\s*$", t) and (l.get("conf") or 0) >= 60:
            return True
        if not (l["size"] >= bsize + 2.5 and (l.get("conf") or 0) >= 80 and len(words) <= 14):
            return False
    if KNOWN_HEADS.match(t) and len(words) <= 8 and (l["bold"] or bigger or t.isupper() or len(words) <= 4):
        return True
    if NUM_HEAD_RE.match(t) and (l["bold"] or bigger) and len(words) <= 20:
        return True
    # Copernicus-style subsection heads: multi-level number in a regular sans font at about body size
    if re.match(r"^\d+\.\d+(\.\d+)*\s+[A-Z]", t) and re.search(r"San|Helvet|Arial|Frutiger|Myriad", l.get("font") or "", re.I) \
            and len(words) <= 12 and l["size"] >= bsize - 1.0 and not re.search(r"[.,;]\s*$", t):
        return True
    # IEEE-style heads at body size: "III. METHODS AND MATERIALS" (Roman numeral + small caps) and italic "B. Sample preparation"
    if re.match(r"^[IVX]{1,5}\.\s+[A-Z][A-Z0-9 ,:&/()\-–]{2,}$", t) and len(words) <= 10 and l["size"] >= bsize - 2.6:
        return True
    if re.match(r"^[A-H]\.\s+[A-Z]", t) and l.get("italic") and len(words) <= 10 and not re.search(r"[.,;:]\s*$", t) \
            and l["size"] >= bsize - 1.0:
        return True
    if (l["bold"] or bigger) and len(words) <= 14 and not t.endswith(".") and l["size"] >= bsize - 0.6:
        return True
    return False


def heading_level(t, size, bsize, size_rank):
    m = re.match(r"^(\d+(?:\.\d+){0,4})\.?\s", t)
    if m:
        return m.group(1).count(".") + 1, m.group(1)
    m = re.match(r"^([IVX]{1,5})\.?\s", t)
    if m:
        return 1, m.group(1)
    m = re.match(r"^([A-H])\.?\s+[A-Z]", t)
    if m and len(t) < 80:
        return 2, m.group(1)
    if size_rank is not None:
        return 1 + size_rank, None
    return 1, None


def build_blocks(ordered, bsize, pno, page_h):
    """Group ordered lines into blocks."""
    blocks = []
    cur = None
    for i, l in enumerate(ordered):
        role = l.get("role")
        t = l["text"]
        head = role is None and is_heading_line(l, bsize)
        if head and i + 1 < len(ordered):
            nx = ordered[i + 1]
            if (nx.get("role") is None and nx["col"] == l["col"] and 0 <= nx["y0"] - l["y1"] < 0.5 * l["size"]
                    and abs(nx["size"] - l["size"]) < 0.3 and not nx["bold"] and abs(nx["x0"] - l["x0"]) < 3 and len(t) > 40):
                head = False
        if head and re.match(r"^[A-Z][A-Za-z ]{2,40}:\s+\S", t) and not NUM_HEAD_RE.match(t):
            head = False  # run-in label ('Methodology: J. Doe.')
        cap = role is None and is_caption_start(l, bsize)
        if cap and i > 0 and not (l.get("bold") or l["size"] < bsize - 0.4):
            pv = ordered[i - 1]
            if pv.get("role") is None and pv["col"] == l["col"] and 0 <= l["y0"] - pv["y1"] < 0.5 * l["size"] and \
                    not pv["text"].rstrip().endswith((".", ":", "!", "?")):
                cap = False  # the line continues a sentence
        eqn = role is None and "eqz" in l
        if eqn:
            head = cap = False
        new = True
        if cur is not None and cur["_kind"] == "heading" and head and l["col"] == cur["col"]:
            p = cur["_last"]
            gap = l["y0"] - p["y1"]
            new = not (abs(l["size"] - p["size"]) < 0.3 and l["bold"] == p["bold"] and -2 < gap < 0.6 * l["size"] and len(cur["lines"]) < 4
                       and not NUM_HEAD_RE.match(l["text"]))
        elif cur is not None and cur["_kind"] == "equation":
            new = not (eqn and l["eqz"] == cur["_last"].get("eqz"))
        elif cur is not None and role == cur["_role0"] and not head and not cap and cur["col"] == -1 and l["col"] >= 0 and \
                abs(l["x0"] - cur["_x0"]) < 3 and -3 < l["y0"] - cur["_last"]["y1"] < 0.75 * l["size"] and abs(l["size"] - cur["_last"]["size"]) < 0.8 \
                and cur["_kind"] in ("caption", "paragraph", "abstract") and not eqn:
            new = False  # short last line of a full-width caption/paragraph falls inside one column
            l["col"] = -1
        elif cur is not None and role == cur["_role0"] and not head and not cap and cur["col"] == l["col"]:
            p = cur["_last"]
            gap = l["y0"] - p["y1"]
            same_size = abs(l["size"] - p["size"]) < 0.8
            indent = l["x0"] - cur["_x0"]
            if cur["_kind"] == "heading":
                # multi-line heading/title: same size and style, tight spacing
                new = not (head and abs(l["size"] - p["size"]) < 0.3 and l["bold"] == p["bold"] and -2 < gap < 0.6 * l["size"]
                           and len(cur["lines"]) < 4)
            elif eqn:
                new = True
            elif abs(l["x0"] - p["x0"]) > 1.5 * l["size"] and abs(l["x1"] - p["x1"]) > 1.5 * l["size"] and cur["_kind"] == "paragraph" \
                    and not (p["x1"] >= cur["_xmax"] - 2 and l["x0"] <= cur["_x0"] + 2):
                new = True  # centred/ragged lines (front matter): one block per line
            elif -3 < gap < 0.75 * max(l["size"], p["size"]) and same_size:
                # paragraph break on first-line indent after a short previous line
                prev_short = p["x1"] < cur["_xmax"] - 2.5 * l["size"]
                new = (indent > 0.8 * l["size"] and prev_short and cur["_kind"] != "caption") or (
                    prev_short and p["text"].rstrip().endswith((".", ":", "?", "!")) and cur["_kind"] == "paragraph" and indent > 0.8 * l["size"])
            else:
                new = True
        if new:
            if cur:
                blocks.append(cur)
            kind = "heading" if head else "caption" if cap else "equation" if eqn else (role or "paragraph")
            cur = {"page": pno, "col": l["col"], "lines": [l], "_last": l, "_role0": role, "_kind": kind,
                   "_x0": min(l["x0"], 1e9), "_xmax": l["x1"]}
        else:
            cur["lines"].append(l)
            cur["_last"] = l
            cur["_x0"] = min(cur["_x0"], l["x0"])
            cur["_xmax"] = max(cur["_xmax"], l["x1"])
    if cur:
        blocks.append(cur)
    out = []
    for b in blocks:
        ls = b["lines"]
        text = join_lines([l["text"] for l in ls])
        marked = join_lines([l["marked"] for l in ls])
        out.append({"page": pno, "col": b["col"], "role": b["_kind"],
                    "bbox": [min(l["x0"] for l in ls), min(l["y0"] for l in ls), max(l["x1"] for l in ls), max(l["y1"] for l in ls)],
                    "text": text, "marked": marked, "size": ls[0]["size"], "bold": all(l["bold"] for l in ls),
                    "n_lines": len(ls), "src": ls[0]["src"],
                    "conf": round(sum(l["conf"] or 0 for l in ls) / len(ls), 1) if ls[0]["src"] == "ocr" else None,
                    "low_conf_words": [w for l in ls for w in l.get("low_conf_words", [])][:15],
                    "lines": [{"x0": l["x0"], "y0": l["y0"], "x1": l["x1"], "y1": l["y1"], "text": l["text"], "marked": l["marked"],
                               "mathy": l["mathy"], "size": l["size"], "oy": l.get("oy", l["y1"])} for l in ls]})
    return out


def _mathish(t):
    n = sum(1 for ch in t if ch in MATH_CHARS)
    return n >= 1 and len(t) < 160


HYPH_KEEP = re.compile(r"(?i)(non|self|well|cross|multi|pre|post|co|anti|semi|sub|inter|intra|re|data|time|model|"
                       r"high|low|long|short|large|small|real|two|three|one|first|second|so|state|based|scale)$")


def join_lines(texts):
    """Join wrapped lines; remove end-of-line hyphenation only for lowercase word continuations."""
    out = ""
    for t in texts:
        t = t.strip()
        if not out:
            out = t
            continue
        if out.endswith("\u00ad"):
            out = out[:-1] + t
        elif out.endswith("-") and not out.endswith(" -") and t[:1].islower():
            stem = re.search(r"([A-Za-z]+)-$", out)
            if stem and not HYPH_KEEP.fullmatch(stem.group(1)) and len(stem.group(1)) > 1:
                out = out[:-1] + t
            else:
                out = out + t
        elif out.endswith("/") or out.endswith("‐"):
            out = out + t
        elif re.match(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]", out[-1:]) and re.match(r"[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]", t[:1]):
            out = out + t  # CJK: no space at line breaks
        else:
            out = out + " " + t
    return out


def linearize_equation(b):
    """Rebuild a one-line form of a displayed equation: stacked lines inside it become (num)/(den)."""
    ls = sorted(b["lines"], key=lambda l: l["x0"])
    if len(ls) == 1:
        return ls[0]["marked"]
    rows = []
    for l in sorted(b["lines"], key=lambda l: l["oy"] if "oy" in l else l["y1"]):
        rows.append(l)
    used, parts = set(), []
    for i, l in enumerate(sorted(b["lines"], key=lambda l: l["x0"])):
        if id(l) in used:
            continue
        partner = None
        for m in b["lines"]:
            if m is l or id(m) in used:
                continue
            ovx = min(l["x1"], m["x1"]) - max(l["x0"], m["x0"])
            if ovx <= 0.5 * min(l["x1"] - l["x0"], m["x1"] - m["x0"]):
                continue
            if (m["y0"] > l["y0"] and abs(m["y0"] - l["y1"]) < 0.8 * l["size"]) or (m["y0"] < l["y0"] and abs(l["y0"] - m["y1"]) < 0.8 * l["size"]):
                partner = m
                break
        if partner is not None:
            used.add(id(l)); used.add(id(partner))
            top, bot = (l, partner) if l["y0"] < partner["y0"] else (partner, l)
            parts.append((min(l["x0"], partner["x0"]), "(%s)/(%s)" % (top["marked"], bot["marked"])))
        else:
            used.add(id(l))
            parts.append((l["x0"], l["marked"]))
    return " ".join(p for _, p in sorted(parts))
