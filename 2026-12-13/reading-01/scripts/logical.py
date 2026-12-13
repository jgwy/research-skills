"""Logical reading layer on top of the physical blocks (pdf-parse 1.3.0).

1. repair_urls: URLs broken by a line wrap ("https: //host", "doi. org/...", a real hyphen removed by de-hyphenation)
   are restored from the PDF's own link annotations (URI targets); "https: //" -> "https://" also without annotations.
2. mark_caption_ids: a one-line DOI/URL identifier printed right under a figure/table caption (PLOS "...g002") is
   part of the caption, not a body paragraph (it used to split the paragraph around the figure).
3. link_continuations: a paragraph cut by a column or page break (or by a figure/table/footnote placed inside it) is
   linked to its continuation: the earlier segment gets `continued_by`, the later one `continues`, and every segment
   of one logical paragraph gets the same `para` id (L1, L2, ...). Physical blocks, ids and bboxes stay unchanged.
"""
import re

SKIP = ("header", "footer", "caption", "caption_id", "figure", "table", "footnote", "margin_note", "sidebar")
END_RE = re.compile(r"[.!?:。！？：][\"'”’)\]]*$")
START_RE = re.compile(r"^[a-zß-ÿα-ω(\[]|^[0-9][0-9.,]*(?:\)|\s|$)")
CAPID_RE = re.compile(r"^\s*(?:https?://(?:dx\.)?doi\.org/\S+|doi:\s*\S+)\.(?:g|t|s)\d{2,4}\s*$", re.I)


def _links(doc, info):
    """{page number: [uri, ...]} from PyMuPDF link annotations."""
    out = {}
    if doc is None or info.get("backend") != "pymupdf":
        return out
    try:
        for pno in range(len(doc)):
            uris = []
            for ln in doc[pno].get_links():
                u = (ln.get("uri") or "").strip()
                if u.lower().startswith(("http://", "https://")) and 10 <= len(u) <= 300:
                    uris.append(u)
            if uris:
                out[pno + 1] = sorted(set(uris), key=len, reverse=True)
    except Exception:
        return out
    return out


def _uri_pattern(u):
    """Regex for a URI as text: optional whitespace between characters, optional real hyphen, optional %7E etc."""
    parts = []
    for k, ch in enumerate(u):
        sp = r"\s?" if k < len(u) - 1 else ""
        if ch == "-":
            parts.append(r"(?:-" + sp + ")?")  # de-hyphenation may have removed it, or a space follows the wrap
        else:
            parts.append(re.escape(ch) + sp)
    return re.compile("".join(parts))


def repair_urls(doc, info, blocks):
    links = _links(doc, info)
    n_fix = 0
    for b in blocks:
        for key in ("text", "marked"):
            t = b.get(key)
            if not t or ("http" not in t and "doi" not in t and "www" not in t):
                continue
            t2 = re.sub(r"\b(https?):\s+//", r"\1://", t)
            for u in links.get(b["page"], []):
                if u in t2:
                    continue
                for v in (u, u.rstrip("/")):
                    m = _uri_pattern(v).search(t2)
                    if m and m.group(0) != v and len(v) >= 12:
                        t2 = t2[:m.start()] + v + t2[m.end():]
                        break
            if t2 != t:
                if key == "text":
                    b.setdefault("text_before_url_repair", t)
                    n_fix += 1
                b[key] = t2
    return n_fix


def mark_caption_ids(blocks):
    n = 0
    for i, b in enumerate(blocks):
        if b["role"] in ("paragraph", "footnote") and CAPID_RE.match(b["text"]) and len(b.get("lines", [1])) <= 2:
            prev = next((blocks[j] for j in range(i - 1, max(-1, i - 4), -1) if blocks[j]["role"] not in ("header", "footer")), None)
            if prev is not None and prev["role"] in ("caption", "table", "caption_id") and prev["page"] == b["page"]:
                b["role"] = "caption_id"
                b["caption_block"] = prev["id"]
                n += 1
    return n


def _xov(a, b):
    """o (a) shares b's column: horizontal overlap, and not a full-width item spanning several columns."""
    w = b[2] - b[0]
    return min(a[2], b[2]) - max(a[0], b[0]) > 0.3 * min(a[2] - a[0], w) and a[0] > b[0] - 0.2 * w and a[2] < b[2] + 0.2 * w


def _last_in_column(a, body):
    return not any(o is not a and o["page"] == a["page"] and o["bbox"][1] > a["bbox"][3] - 2 and _xov(o["bbox"], a["bbox"]) for o in body)


def _first_in_column(b, body):
    return not any(o is not b and o["page"] == b["page"] and o["bbox"][3] < b["bbox"][1] + 2 and _xov(o["bbox"], b["bbox"]) for o in body)


def _real_break(a, b, skipped, body=()):
    """b continues a across a real break: a later page, left column bottom -> right column top, or a block placed in between.
    For page/column breaks a must be the last text block of its column and b the first of its column (side-by-side
    interleaved lines, e.g. a caption printed next to body text, are not a break)."""
    if b["page"] > a["page"] + 1:
        return None
    if b["page"] == a["page"] + 1:
        return "page" if _last_in_column(a, body) and _first_in_column(b, body) else None
    if b["page"] == a["page"] and b["bbox"][0] >= a["bbox"][2] - 5 and b["bbox"][1] < a["bbox"][3] - 5:
        return "column" if _last_in_column(a, body) and _first_in_column(b, body) else None
    if b["page"] == a["page"] and skipped and b["bbox"][1] > a["bbox"][1]:
        return "interleaved " + "/".join(sorted(set(skipped)))
    return None


def link_continuations(blocks):
    prev, skipped, joins = None, [], []
    body = [b for b in blocks if b["role"] not in SKIP]
    for b in blocks:
        r = b["role"]
        if r in SKIP:
            if prev is not None:
                skipped.append(r)
            continue
        if prev is not None and r == prev["role"] and r in ("paragraph", "abstract") and b.get("src") == prev.get("src") != "ocr":
            t0, t1 = prev["text"].rstrip(), b["text"].lstrip()
            cjk_continuation = (b["page"] == prev["page"] + 1 and
                                re.search(r"[\u3400-\u9fff，、]$", t0) and re.match(r"[\u3400-\u9fff]", t1))
            ok = t0 and t1 and not END_RE.search(t0) and (START_RE.match(t1) or cjk_continuation) and not re.search(r"https?://\S*$", t0[-80:])
            if ok and (t0.endswith("-") and not re.match(r"[a-z]{2}", t1) or re.match(r"^[a-z*]\s+(https?://|www\.)", t1)):
                ok = False  # "con-" needs a word continuation; "a https://..." is a footnote, not prose
            if ok:
                kind = _real_break(prev, b, [s for s in skipped if s not in ("header", "footer")] if b["page"] == prev["page"] else skipped, body)
                if kind:
                    prev["continued_by"] = b["id"]
                    b["continues"] = prev["id"]
                    joins.append({"from": prev["id"], "to": b["id"], "break": kind})
        prev = b if r in ("paragraph", "abstract") else None
        skipped = []
    # logical paragraph ids
    n = 0
    byid = {b["id"]: b for b in blocks}
    for b in blocks:
        if b["role"] in ("paragraph", "abstract") and not b.get("continues"):
            n += 1
            b["para"] = "L%d" % n
            c = b
            while c.get("continued_by") and c["continued_by"] in byid:
                c = byid[c["continued_by"]]
                c["para"] = b["para"]
    return joins


def logical_paragraphs(blocks, join_lines):
    """[{id, blocks, pages, segments, text, marked}] for paragraphs with more than one segment."""
    byid = {b["id"]: b for b in blocks}
    out = []
    for b in blocks:
        if not b.get("continued_by") or b.get("continues"):
            continue
        segs = [b]
        while segs[-1].get("continued_by") in byid:
            segs.append(byid[segs[-1]["continued_by"]])
        out.append({"id": b.get("para"), "blocks": [s["id"] for s in segs], "pages": sorted({s["page"] for s in segs}),
                    "segments": [{"block_id": s["id"], "page": s["page"], "bbox": s["bbox"]} for s in segs],
                    "text": join_lines([s["text"] for s in segs]), "marked": join_lines([s["marked"] for s in segs])})
    return out


def vocab_dehyphenate(blocks):
    """Line-end hyphens decided by the document's own vocabulary: 'pre-|fix' becomes 'prefix' when 'prefix' is printed
    unbroken elsewhere in the PDF and 'pre-fix' never is; 'cross-|section' keeps its hyphen when 'cross-section'
    is printed mid-line elsewhere and 'crosssection' never is. Undecided cases keep the join_lines result."""
    import collections
    vocab, hyv = collections.Counter(), collections.Counter()
    for b in blocks:
        for l in b.get("lines") or []:
            toks = l.get("text", "").split()
            for k, t in enumerate(toks):
                if k == len(toks) - 1 and t.endswith("-"):
                    continue
                for w in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", t if k else t):
                    if "-" in w:
                        hyv[w.lower()] += 1
                        for part in w.split("-"):
                            vocab[part.lower()] += 1
                    elif k > 0:
                        vocab[w.lower()] += 1
    changes = []
    for b in blocks:
        ls = b.get("lines") or []
        if b.get("role") in ("header", "footer", "table", "equation") or len(ls) < 2:
            continue
        for a, c in zip(ls, ls[1:]):
            m1 = re.search(r"([A-Za-z]+)-$", a.get("text", "").rstrip())
            m2 = re.match(r"([a-z]+)", c.get("text", "").lstrip())
            if not m1 or not m2:
                continue
            stem, cont = m1.group(1), m2.group(1)
            joined, hyph = stem + cont, stem + "-" + cont
            want = None
            if vocab[joined.lower()] and not hyv[hyph.lower()]:
                want = (hyph, joined)
            elif hyv[hyph.lower()] and not vocab[joined.lower()]:
                want = (joined, hyph)
            if not want:
                continue
            pat = re.compile(r"(?<![A-Za-z])" + re.escape(want[0]) + r"(?![A-Za-z])")
            for key in ("text", "marked"):
                if b.get(key) and pat.search(b[key]):
                    b[key] = pat.sub(want[1], b[key], count=1)
                    if key == "text":
                        changes.append({"block_id": b.get("id"), "from": want[0], "to": want[1]})
    return changes


def fold_spacer_columns(t):
    """A column that holds text only in row 1 (a spanning group label such as 'Score' printed between its two
    sub-columns) and is empty in every other row is folded: its label moves into the next column's empty row-1 cell,
    the column is dropped, the label is recorded as a colspan, and a second label row (empty first cell, no numbers)
    becomes a second header row."""
    cells = t.get("cells") or []
    if len(cells) < 3:
        return False
    ncol = max(len(r) for r in cells)
    rows = [list(r) + [""] * (ncol - len(r)) for r in cells]
    marked = [list(r) + [""] * (ncol - len(r)) for r in (t.get("cells_marked") or cells)]
    changed = False
    j = 1
    while j < ncol - 1:
        col = [r[j].strip() for r in rows]
        if col[0] and not any(col[1:]) and not rows[0][j + 1].strip() and not rows[0][j - 1].strip() and \
                any(r[j - 1].strip() for r in rows[1:]) and any(r[j + 1].strip() for r in rows[1:]):
            label = rows[0][j]
            for rr in (rows, marked):
                rr[0][j - 1] = rr[0][j]  # label spans the sub-columns on both sides
                rr[0][j + 1] = rr[0][j]
                for r in rr:
                    del r[j]
            ncol -= 1
            t.setdefault("spans", []).append({"row": 0, "col": j - 1, "colspan": 2, "text": label})
            changed = True
        j += 1
    if changed:
        if len(rows) > 2 and not rows[1][0].strip() and all(not re.search(r"\d\.\d|^\d+$", c.strip()) for c in rows[1][1:]) and t.get("header_rows", 1) <= 1:
            t["header_rows"] = 2
        t["cells"] = rows
        if t.get("cells_marked"):
            t["cells_marked"] = marked
        t.setdefault("warnings", []).append("spanning header label folded: empty spacer column removed (check against the PDF)")
    return changed
