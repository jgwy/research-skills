"""Manuscript supplied only as a PDF -> paragraph-level material (fmtkit scaffold input).

Layout-aware extraction with poppler (`pdftotext -layout`, `pdfimages`), stdlib only:
- page furniture removed: running heads/feet repeated on several pages, lone page numbers;
- table-of-contents pages skipped (the target template regenerates the TOC);
- headings recognised from their numbers ("2.4 Setup", "Chapter 3 ...", "第3章 ...") or names (Abstract, References);
- captions "Figure N" / "Fig. N-M" / "Table N.M" / "图 N-M" / "表 N" with wrapped lines;
- table bodies rebuilt cell by cell from the column layout under their caption (flagged for a check);
- display equations recognised by their right-aligned number "(N)" / "(N-M)" (rebuilt, flagged);
- raster figure images extracted with pdfimages and matched to captions by page;
- reference list split into entries; hyphenated line breaks joined.
Every paragraph keeps the id PDF-Pnnn and its page, so the output can be traced back to the PDF.
The furniture-free text is also written out, so the build can compare the delivered PDF against the source PDF.
"""
import os
import re
import shutil
import subprocess

CAP_RE = re.compile(r"^\s*(Figure|Fig\.?|Table|图|表)\s*(\d+(?:\s*[-.–]\s*\d+)?)(?=[\s.:：、]|$)")
EQTAG_RE = re.compile(r"^(?P<body>.*\S)\s{3,}\((?P<tag>\d+(?:[-.]\d+)?[a-z]?)\)\s*$")
EQTAG_ONLY_RE = re.compile(r"^\s*\((\d+(?:[-.]\d+)?[a-z]?)\)\s*$")
CHAP_RE = re.compile(r"^\s*(?:Chapter\s+(\d+)|第\s*([一二三四五六七八九十\d]+)\s*章)\s*(.*)$")
NUMHEAD_RE = re.compile(r"^\s*((?:\d+\.){0,3}\d+)\.?\s{1,14}([A-Z一-鿿][^\n]{1,100})$")
NAMED = re.compile(r"(?i)^\s*(abstract|introduction|background|related work|methods?|materials and methods|results|"
                   r"results and discussion|discussion|conclusions?|acknowledg\w*|references|bibliography|appendix|"
                   r"funding|data availability|author contributions|conflicts? of interest|"
                   r"摘\s*要|引\s*言|结\s*论|致\s*谢|参考文献|附\s*录)\s*[:：]?\s*$")
REFHEAD = re.compile(r"(?i)^\s*(references|bibliography|参考文献)\s*$")
PAGENUM = re.compile(r"^\s*(?:[-–]\s*)?(\d{1,4}|[ivxlcIVXLC]{1,6})(?:\s*[-–])?\s*$")
# "Figure 2 shows ..." is a sentence, not a caption
CAP_SENTENCE = re.compile(r"(?i)^\s*(?:Figure|Fig\.?|Table)\s*\d+(?:[-.–]\d+)?[a-z]?\s*(?:\([a-z]\)\s*)?(?:shows?|presents?|compares?|"
                          r"illustrates?|plots?|gives?|summari[sz]es?|lists?|reports?|indicates?|depicts?|displays?|"
                          r"demonstrates?|confirms?|reveals?|contains?|provides?|suggests?|highlights?|is|are|was|were|and|also|"
                          r"further|clearly|in|of|for|which|that|,)\b")
FOOTMARK = re.compile(r"^\s{0,8}(\d{1,2}|[*†‡§])(?:\s*$|\s{1,4}(?=\S))")
LEADER = re.compile(r"(?:\.\s?){4,}\s*\d+\s*$")


def _run(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except Exception as e:  # missing tool or timeout
        return 127, str(e)


def _norm(line):
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", line.strip().lower()))


def _pages(pdf):
    rc, txt = _run(["pdftotext", "-layout", "-enc", "UTF-8", pdf, "-"])
    if rc == 0 and txt.strip():
        return txt.split("\f"), "pdftotext -layout"
    try:
        import fitz  # optional
        return [pg.get_text() for pg in fitz.open(pdf)], "PyMuPDF get_text"
    except Exception:
        return [], "none"


def _gutter(lines):
    """Character column of a two-column gutter in -layout text, or None."""
    L = max((len(l) for l in lines), default=0)
    if L < 60:
        return None
    best, bp = 0.0, None
    for p in range(int(0.35 * L), int(0.65 * L)):
        longl = [l for l in lines if len(l.rstrip()) > p + 3 and l.strip()]
        if len(longl) < 10:
            continue
        both = sum(1 for l in longl if l[p - 1:p + 2].strip() == "" and l[:p - 2].strip())
        ok = sum(1 for l in longl if l[p - 1:p + 2].strip() == "")
        sc = ok / float(len(longl)) if both >= 5 else 0.0
        if sc > best:
            best, bp = sc, p
    return bp if best >= 0.6 else None


def _segments(lines):
    """Split a page into reading-order segments: full-width runs and, on two-column pages, left then right column.
    Returns (list of line lists, two_column flag)."""
    p = _gutter(lines)
    if p is None:
        return [lines], False
    segs, left, right, full = [], [], [], []

    def side_add(col, txt, other_has):
        if txt.strip():
            col.append(txt.rstrip())
        elif not other_has:
            col.append("")
        elif col and col[-1].strip() and re.search(r"[.!?:]$", col[-1].strip()):
            col.append("")  # the other column fills this row; a sentence end here may be a paragraph end

    def flush_cols():
        if any(x.strip() for x in left):
            segs.append(list(left))
        if any(x.strip() for x in right):
            segs.append(list(right))
        del left[:], right[:]
    for l in lines:
        crosses = l[p - 1:p + 2].strip() and l[:p - 1].strip() and len(l.rstrip()) > p + 2
        if crosses:
            flush_cols()
            full.append(l)
            continue
        if full:
            segs.append(list(full))
            del full[:]
        lt, rt = l[:p], l[p:]
        side_add(left, lt, bool(rt.strip()))
        side_add(right, rt, bool(lt.strip()))
    if full:
        segs.append(list(full))
    flush_cols()
    return segs, True


def _footnotes(lines, pi, rep_marks_text):
    """Footnote blocks at the end of one segment: after >= 2 blank lines, marker also glued in the body text."""
    ne_idx = [i for i, l in enumerate(lines) if l.strip()]
    found, foot_idx = [], set()
    k = len(ne_idx) - 1
    while k > 0:
        start = k
        while start > 0 and ne_idx[start] - ne_idx[start - 1] <= 2 and not FOOTMARK.match(lines[ne_idx[start]]):
            start -= 1
        mk = FOOTMARK.match(lines[ne_idx[start]])
        if not mk or start == 0 or ne_idx[start] < 0.4 * len(lines):
            break
        ml = lines[ne_idx[start]]
        ind = len(ml) - len(ml.lstrip())
        body_ind = sorted(len(lines[j]) - len(lines[j].lstrip()) for j in ne_idx[:start])
        gap_ok = ne_idx[start] - ne_idx[start - 1] >= 2 or (ind >= 3 and body_ind and ind > body_ind[len(body_ind) // 2]
                                                            and re.match(r"\s*\S+\s+[A-Z]", ml))
        if not gap_ok or (found and ind != found[-1]["indent"]):
            break
        mark = mk.group(1)
        if not re.search(r"(?<=[.,;:A-Za-z\)])%s(?=\s|$)" % re.escape(mark), rep_marks_text, re.M):
            break
        txt = re.sub(r"^\s*%s\s*" % re.escape(mark), "", _join([lines[j] for j in ne_idx[start:k + 1]]))
        found.append({"page": pi, "mark": mark, "text": txt, "indent": ind})
        foot_idx.update(ne_idx[start:k + 1])
        k = start - 1
    return found, foot_idx


def _furniture(pages):
    """Lines repeated in the top/bottom zone of >= 2 pages, plus lone page numbers there."""
    from collections import Counter
    zone_keys = Counter()
    for pg in pages:
        ne = [l for l in pg.split("\n") if l.strip()]
        keys = set(_norm(l) for l in ne[:3] + ne[-3:])
        zone_keys.update(keys)
    rep = {k for k, c in zone_keys.items() if c >= 2 and len(pages) >= 2 and len(k) > 0
           and not re.fullmatch(r"[#ivxlc\s\-–]+", k)}  # bare page numbers are handled by PAGENUM
    return rep


def _is_toc_page(lines):
    ne = [l for l in lines if l.strip()]
    if not ne:
        return False
    lead = sum(1 for l in ne if LEADER.search(l))
    head = any(re.match(r"(?i)^\s*(contents|table of contents|目\s*录)\s*$", l) for l in ne[:4])
    return (head and lead >= 2) or lead >= max(3, int(0.5 * len(ne)))


def _cells(line):
    """Cells of a layout line: runs separated by 2+ spaces, with character spans."""
    return [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]


def _table_from_rows(rows):
    """rows: raw layout lines. Returns list of cell lists (header first)."""
    spans = [_cells(r) for r in rows]
    from collections import Counter
    cnt = Counter(len(s) for s in spans if len(s) >= 2)
    if not cnt:
        return [[r.strip()] for r in rows]
    ncol = cnt.most_common(1)[0][0]
    model = [s for s in spans if len(s) == ncol]
    centers = [sum((s[i][0] + s[i][1]) / 2.0 for s in model) / len(model) for i in range(ncol)]
    out = []
    for r, s in zip(rows, spans):
        if len(s) == ncol:
            out.append([c[2] for c in s])
            continue
        # header-like rows: each 2+-space chunk covers one or more columns; a chunk spanning several columns is cut
        # at the word start (capitalised words preferred) nearest to the midpoint between the column centres
        cells = [""] * ncol
        for (c0, c1, txt) in s:
            cols = [i for i in range(ncol) if c0 - 3 <= centers[i] <= c1 + 3]
            if not cols:
                cols = [min(range(ncol), key=lambda i: abs(centers[i] - (c0 + c1) / 2.0))]
            words = [(m.start() + c0, m.group(0)) for m in re.finditer(r"\S+", txt)]
            cuts = []
            for a_, b_ in zip(cols, cols[1:]):
                mid = (centers[a_] + centers[b_]) / 2.0
                starts = [k for k, (pos, w) in enumerate(words) if k > (cuts[-1] if cuts else 0) and w[:1].isupper()] or \
                         [k for k in range(1, len(words)) if k > (cuts[-1] if cuts else 0)]
                if starts:
                    cuts.append(min(starts, key=lambda k: abs(words[k][0] - mid)))
            bounds = [0] + cuts + [len(words)]
            for ci, col in enumerate(cols[:len(bounds) - 1]):
                piece = " ".join(w for _, w in words[bounds[ci]:bounds[ci + 1]])
                cells[col] = (cells[col] + " " + piece).strip()
        out.append(cells)
    return out


def _images(pdf, outdir):
    """Extract raster images (>= 40 px both sides) with their page numbers."""
    if not shutil.which("pdfimages"):
        return []
    rc, lst = _run(["pdfimages", "-list", pdf])
    sizes = {}
    if rc == 0:
        for l in lst.split("\n")[2:]:
            f = l.split()
            if len(f) > 5 and f[0].isdigit() and f[2] in ("image",):
                try:
                    sizes[(int(f[0]), int(f[1]))] = (int(f[3]), int(f[4]))
                except ValueError:
                    pass
    os.makedirs(outdir, exist_ok=True)
    for old in os.listdir(outdir):
        if old.startswith("pdfimg-"):
            os.remove(os.path.join(outdir, old))
    rc, _ = _run(["pdfimages", "-png", "-p", pdf, os.path.join(outdir, "pdfimg")], timeout=50)
    res = []
    for fn in sorted(os.listdir(outdir)):
        m = re.match(r"pdfimg-(\d+)-(\d+)\.png$", fn)
        if not m:
            continue
        page, num = int(m.group(1)), int(m.group(2))
        w, h = sizes.get((page, num), (999, 999))
        if w < 40 or h < 40:
            continue
        res.append({"page": page, "num": num, "path": os.path.join(outdir, fn)})
    return res


def _join(lines):
    out = ""
    for l in lines:
        s = l.strip()
        if not s:
            continue
        if not out:
            out = s
        elif re.search(r"[A-Za-z]-$", out) and re.match(r"[a-z]", s):
            last = re.search(r"(\S+)-$", out).group(1)
            out = out + s if "-" in last else out[:-1] + s
        elif re.search(r"[一-鿿]$", out) and re.match(r"[一-鿿]", s):
            out += s
        else:
            out += " " + s
    return out


def pdf_to_material(pdf, workdir):
    pages, how = _pages(pdf)
    notes = []
    if not pages:
        return {"paper_id": os.path.basename(pdf), "source": "no text layer", "paragraphs": []}, ["PDF has no extractable text layer (scanned?); content must be supplied by hand"], ""
    rep = _furniture(pages)
    toc_pages, twocol = [], []
    # ---- line stream with page numbers; furniture dropped, columns in reading order, footnotes set aside
    stream = []  # (page, raw_line) ; "" = blank
    body_text = []
    footnotes = []
    for pi, pg in enumerate(pages, 1):
        lines = pg.split("\n")
        if _is_toc_page(lines):
            toc_pages.append(pi)
            continue
        ne_idx = [i for i, l in enumerate(lines) if l.strip()]
        zone = set(ne_idx[:3] + ne_idx[-3:])
        kept = []
        for i, l in enumerate(lines):
            if i in zone and _norm(l) in rep:
                continue
            if i in zone and PAGENUM.match(l) and (len(l) - len(l.lstrip()) > 20 or i in ne_idx[:1]):
                continue  # centred / top page number (a left-aligned lone number may be a footnote marker)
            kept.append(l.rstrip())
        segs, tc = _segments(kept)
        if tc:
            twocol.append(pi)
        alltxt = "\n".join(kept)
        for seg in segs:
            fn, fidx = _footnotes(seg, pi, alltxt)
            footnotes.extend(fn)
            for i, l in enumerate(seg):
                if i in fidx or (PAGENUM.match(l) and i == len(seg) - 1):
                    continue
                stream.append((pi, l))
                body_text.append(l.strip())
            for f in fn:
                body_text.append(f["mark"] + " " + f["text"])
            stream.append((pi, ""))
    if twocol:
        notes.append("two-column layout detected on page(s) %s: text read column by column" % twocol)
    if toc_pages:
        notes.append("table-of-contents page(s) %s of the PDF skipped: the target template regenerates the TOC" % toc_pages)
    if rep:
        notes.append("%d running head/foot line pattern(s) and page numbers removed as page furniture" % len(rep))
    imgs = _images(pdf, os.path.join(workdir, "media", "pdf"))
    used = set()
    paras = []

    def add(typ, text, page, section, **kw):
        d = {"paragraph_id": "PDF-P%03d" % (len(paras) + 1), "type": typ, "text": text, "page": page, "section": section}
        d.update(kw)
        paras.append(d)
        return d

    section, in_refs, title_done, have_abstract = "Front matter", False, False, False
    resume_refs = False
    i, n = 0, len(stream)
    buf, buf_page = [], None

    def flush():
        nonlocal buf, buf_page
        if buf:
            t = _join(buf)
            if t:
                if in_refs:
                    pass
                add("text", t, buf_page, section)
        buf, buf_page = [], None

    ref_entries = []
    while i < n:
        page, line = stream[i]
        s = line.strip()
        if resume_refs and not in_refs and (not paras or paras[-1]["type"] in ("figure_caption", "table", "caption")) and not buf:
            in_refs, resume_refs = True, False
        if not s:
            # paragraph break unless the paragraph clearly continues on the next page
            if buf and i + 1 < n and stream[i + 1][0] != page:
                j = i + 1
                while j < n and not stream[j][1].strip():
                    j += 1
                if j < n and re.match(r"[a-z(]", stream[j][1].strip()) and not re.search(r"[.!?:;。]$", buf[-1].strip()):
                    i = j
                    continue
            flush()
            i += 1
            continue
        indent = len(line) - len(line.lstrip())
        if in_refs:
            if REFHEAD.match(s) or re.match(r"(?i)^\s*(references|bibliography)\s*$", s):
                i += 1
                continue
            if CAP_RE.match(s) and not CAP_SENTENCE.match(s):
                in_refs, resume_refs = False, True
            elif NAMED.match(s) and not REFHEAD.match(s):
                in_refs = False
            else:
                if re.match(r"^\s*(\[\d+\]|\d{1,3}\.\s|\d{1,3}\s{2,})", line) or not ref_entries:
                    ref_entries.append([page, [s]])
                else:
                    ref_entries[-1][1].append(s)
                i += 1
                continue
        # ---- chapter heading
        mc = CHAP_RE.match(s)
        if mc and len(s) < 140 and not buf:
            parts = [mc.group(3).strip()]
            j = i + 1
            while j < n and stream[j][1].strip() and len(stream[j][1].strip()) < 90 and not NAMED.match(stream[j][1]) \
                    and not NUMHEAD_RE.match(stream[j][1]) and len(parts) < 3:
                parts.append(stream[j][1].strip())
                j += 1
            title = " ".join(p for p in parts if p)
            if not title_done:
                add("title", title, page, "Title")
                title_done = True
                notes.append("PDF chapter line '%s' used as the document title" % s[:60])
            else:
                add("heading", title, page, title, level=0)
                section = title
            i = j
            continue
        # ---- named / numbered headings
        mn = NUMHEAD_RE.match(s)
        if not buf and (NAMED.match(s) or (mn and len(s) < 100 and not re.search(r"[.;,]$", s) and not CAP_RE.match(s)
                                             and len(mn.group(1).split(".")) <= 4 and int(mn.group(1).split(".")[0]) < 60)):
            flush()
            name = re.sub(r"\s*[:：]\s*$", "", (mn.group(2) if (mn and not NAMED.match(s)) else s).strip())
            if REFHEAD.match(name):
                in_refs = True
                section = "References"
                i += 1
                continue
            if re.match(r"(?i)abstract|摘\s*要", name):
                section = "Abstract"
                have_abstract = True
                i += 1
                continue
            title_done = True
            if mn and not NAMED.match(s):
                add("heading", "%s %s" % (mn.group(1), name), page, name)
            else:
                add("heading", name, page, name)
            section = name
            i += 1
            continue
        # ---- inline "Abstract: ..." / "Abstract—..."
        ma = re.match(r"(?i)^(abstract|摘\s*要)\s*[:：.—–-]\s*(\S.*)$", s)
        if ma and not buf:
            section = "Abstract"
            have_abstract = True
            buf, buf_page = [ma.group(2)], page
            i += 1
            continue
        # ---- captions (+ table body / figure image)
        mcap = CAP_RE.match(s)
        if mcap and not buf and not CAP_SENTENCE.match(s):
            cap = [s]
            j = i + 1
            while j < n and stream[j][1].strip() and not CAP_RE.match(stream[j][1].strip()) \
                    and len(_cells(stream[j][1])) <= 1 and not EQTAG_RE.match(stream[j][1]):
                cap.append(stream[j][1].strip())
                j += 1
            ctext = _join(cap)
            kind = mcap.group(1)
            if kind in ("Table", "表"):
                rows = []
                k = j
                while k < n:
                    ln = stream[k][1]
                    if not ln.strip():
                        k2 = k + 1
                        while k2 < n and not stream[k2][1].strip():
                            k2 += 1
                        if rows and k2 < n and len(_cells(stream[k2][1])) >= 2 and not CAP_RE.match(stream[k2][1].strip()):
                            k = k2
                            continue
                        if not rows and k2 < n and len(_cells(stream[k2][1])) >= 2 and k2 - j < 4:
                            k = k2
                            continue
                        break
                    if CAP_RE.match(ln.strip()) or (rows and len(_cells(ln)) < 2 and len(ln.strip()) > 60):
                        break
                    rows.append(ln)
                    k += 1
                if rows:
                    cells = _table_from_rows(rows)
                    add("table", ctext + "\n" + "\n".join(" | ".join(c) for c in cells), page, section,
                        reconstructed=True)
                    notes.append("%s: table body rebuilt from the PDF column layout (%d rows x %d columns); check cell boundaries"
                                 % (paras[-1]["paragraph_id"], len(cells), max(len(c) for c in cells)))
                    i = k
                    continue
                add("caption", ctext, page, section)
                i = j
                continue
            # figure caption: images on the same page (else neighbours), in order
            cand = [m for m in imgs if m["page"] == page and m["path"] not in used]
            if not cand:
                cand = [m for m in imgs if abs(m["page"] - page) == 1 and m["path"] not in used][:1]
            same_page_caps = sum(1 for q in range(max(0, i - 200), min(n, i + 200))
                                 if stream[q][0] == page and CAP_RE.match(stream[q][1].strip() or "x")
                                 and CAP_RE.match(stream[q][1].strip()).group(1) not in ("Table", "表"))
            take = cand if same_page_caps <= 1 else cand[:1]
            for m in take:
                used.add(m["path"])
            add("figure_caption", ctext, page, section, image_paths=[m["path"] for m in take])
            if not take:
                notes.append("%s: no raster image found for this figure in the PDF (vector drawing or missing); "
                             "visible placeholder, listed as a gap" % paras[-1]["paragraph_id"])
            i = j
            continue
        # ---- display equation with a right-aligned number
        me = EQTAG_RE.match(line)
        if me and indent >= 6:
            # numerator / multi-line parts: indented short lines right above (still in buf) and right below
            base = min([len(b) - len(b.lstrip()) for b in buf if b.strip()] or [0])
            pre = []
            while buf and buf[-1].strip() and len(buf[-1]) - len(buf[-1].lstrip()) >= base + 6 and len(buf[-1].strip()) < 60:
                pre.insert(0, buf.pop().strip())
            flush()
            post = []
            j = i + 1
            while j < n and stream[j][1].strip() and len(stream[j][1]) - len(stream[j][1].lstrip()) >= 6 \
                    and len(stream[j][1].strip()) < 40 and not EQTAG_RE.match(stream[j][1]) and len(post) < 2:
                post.append(stream[j][1].strip())
                j += 1
            add("equation", "%s (%s)" % (" ".join(pre + [me.group("body").strip()] + post), me.group("tag")), page, section,
                reconstructed=True, layout_lines=pre + [me.group("body").strip()] + post)
            i = j
            continue
        if EQTAG_ONLY_RE.match(s) and paras and not buf and paras[-1]["type"] == "text" and len(paras[-1]["text"]) < 120:
            last = paras.pop()
            add("equation", "%s (%s)" % (last["text"], EQTAG_ONLY_RE.match(s).group(1)), page, section, reconstructed=True)
            i += 1
            continue
        if not title_done and not buf and section == "Front matter":
            # title: first block of the first content page
            blk = []
            j = i
            while j < n and stream[j][1].strip():
                blk.append(stream[j][1].strip())
                j += 1
            add("title", _join(blk), page, "Title")
            title_done = True
            i = j
            continue
        if not buf:
            buf_page = page
        buf.append(line)
        i += 1
    flush()
    for page, ls in ref_entries:
        add("reference", _join(ls), page, "References")
    # a wrapped title line set apart by the column split (short lower-case continuation of the title)
    if paras and paras[0]["type"] == "title" and len(paras) > 1 and paras[1]["type"] == "text" \
            and paras[1]["section"] == "Front matter" and len(paras[1]["text"].split()) <= 6 and re.match(r"[a-z]", paras[1]["text"]):
        paras[0]["text"] += " " + paras.pop(1)["text"]
    # footnotes go right after the paragraph that carries their marker (marker removed from the text)
    for f in footnotes:
        pat = re.compile(r"(?<=[.,;:A-Za-z\)])%s(?=\s|$)" % re.escape(f["mark"]))
        host = None
        for k2 in range(len(paras) - 1, -1, -1):
            q = paras[k2]
            if q["type"] == "text" and q["page"] in (f["page"], f["page"] - 1) and len(pat.findall(q["text"])) == 1:
                host = k2
                break
        fd = {"paragraph_id": "PDF-F%02d" % (footnotes.index(f) + 1), "type": "footnote", "text": f["text"],
              "page": f["page"], "section": paras[host]["section"] if host is not None else "Footnotes"}
        if host is not None:
            paras[host]["text"] = pat.sub("", paras[host]["text"], count=1)
            paras.insert(host + 1, fd)
            notes.append("footnote %s (page %d) re-attached to %s; its marker is now generated by \\footnote at the end of that paragraph"
                         % (f["mark"], f["page"], paras[host]["paragraph_id"]))
        else:
            paras.append(fd)
            notes.append("footnote %s (page %d): marker not located in the text; kept at the end (check)" % (f["mark"], f["page"]))
    # authors: short front-matter line right after the title, comma/and separated, no sentence end
    for k, p in enumerate(paras[:4]):
        if p["type"] == "text" and p["section"] == "Front matter" and len(p["text"]) < 200 \
                and not re.search(r"[.。]$", p["text"]) and re.search(r",| and |，", p["text"]):
            p["type"] = "authors"
            break
    for p in paras:
        if p["type"] == "text" and p["section"] == "Abstract" and not have_abstract:
            p["section"] = "Front matter"
    # thesis-chapter PDFs number sections 1.1, 1.2.1 under chapter 1: drop the shared chapter component
    nums = [re.match(r"^((?:\d+\.)*\d+)\s", p["text"]) for p in paras if p["type"] == "heading"]
    nums = [m.group(1) for m in nums if m]
    if nums and all("." in x for x in nums) and len(set(x.split(".")[0] for x in nums)) == 1:
        for p in paras:
            m = re.match(r"^((?:\d+\.)*\d+)\s", p["text"]) if p["type"] == "heading" else None
            if m:
                p["text"] = m.group(1).split(".", 1)[1] + p["text"][m.end(1):]
        notes.append("section numbers %s... share the chapter number %s; heading depth taken from the remaining components"
                     % (", ".join(nums[:3]), nums[0].split(".")[0]))
    nimg = len(used)
    if imgs:
        notes.append("%d raster image(s) extracted from the PDF with pdfimages; %d placed in figures" % (len(imgs), nimg))
    unused = [os.path.basename(m["path"]) for m in imgs if m["path"] not in used]
    if unused:
        notes.append("extracted images not matched to a caption (check): %s" % ", ".join(unused[:8]))
    mat = {"paper_id": os.path.basename(pdf), "source": "PDF layout extraction (%s)" % how, "paragraphs": paras,
           "toc_pages_skipped": toc_pages, "furniture_patterns": sorted(rep)[:20]}
    return mat, notes, "\n".join(body_text)
