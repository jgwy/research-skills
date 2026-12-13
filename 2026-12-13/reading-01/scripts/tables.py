#!/usr/bin/env python3
"""tables: caption-anchored table regions -> cell grids (rows x cols) with merged-cell and header-row detection.

Strategy per caption 'Table N':
 1. region = from the caption down (or up, if the caption sits below the table) to the end of the horizontal-rule run
    / the first body paragraph, within the caption's column span;
 2. ruled grid (PyMuPDF find_tables 'lines') if it yields >= 2x2 inside the region;
 3. otherwise our own alignment builder: words -> phrases -> column separators from x-coverage gaps,
    rows from horizontal rules (when rules separate rows) or from baselines + wrapped-line merging;
 4. continuation: a captionless ruled/aligned region at the top of the next page with the same column count, or a
    caption 'Table N (continued)', is merged into the same table (cross_page = True).
Every table keeps page, bbox, the method used and warnings (spanning cells, ragged rows, low confidence).
"""
import re

TAB_CAP = re.compile(r"^\s*(Supplementary\s+)?(Table|TABLE|Tab\.|表)\s*([A-Z]?[0-9]+[A-Za-z]?|[IVX]+)", re.I)
CITE_RE = re.compile(r"(et al\.|\b[A-Z][A-Za-z\u00C0-\u017F'\-]+,? (19|20)\d\d[a-z]?\b)")
CONT_RE = re.compile(r"\(?\s*(continued|cont\.|contd\.?|续)\s*\)?", re.I)


def _phrases(words, size):
    """Group words on one line into phrases separated by gaps > max(4, 0.6*size)."""
    out = []
    for w in sorted(words, key=lambda w: w[0]):
        if out and w[0] - out[-1][2] < max(4.0, 0.55 * size):
            p = out[-1]
            out[-1] = (p[0], min(p[1], w[1]), w[2], max(p[3], w[3]), p[4] + " " + w[4])
        else:
            out.append(tuple(w[:5]))
    return out


def _lines_of(words):
    rows = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        yc = (w[1] + w[3]) / 2
        if rows and abs(rows[-1]["yc"] - yc) < 0.45 * (w[3] - w[1]):
            rows[-1]["w"].append(w)
            n = len(rows[-1]["w"])
            rows[-1]["yc"] = (rows[-1]["yc"] * (n - 1) + yc) / n
        else:
            rows.append({"yc": yc, "w": [w]})
    for r in rows:
        r["y0"] = min(w[1] for w in r["w"]); r["y1"] = max(w[3] for w in r["w"])
    return rows


def _col_separators(lines, x0, x1, size):
    """x positions separating columns: where (almost) no phrase of any row covers x."""
    phr_rows = [_phrases(r["w"], size) for r in lines]
    n = len(phr_rows)
    if n == 0:
        return [], phr_rows
    step = 1.0
    xs = []
    x = x0
    while x <= x1:
        xs.append(x)
        x += step
    cover = []
    for x in xs:
        c = sum(1 for ps in phr_rows if any(p[0] - 0.5 <= x <= p[2] + 0.5 for p in ps))
        cover.append(c)
    # rows with a single phrase spanning a lot are probably spanning headers/notes: allow them
    allow = max(0, int(0.12 * n))
    seps, run = [], None
    for x, c in zip(xs, cover):
        if c <= allow:
            run = (run[0], x) if run else (x, x)
        else:
            if run and run[1] - run[0] >= max(3.0, 0.3 * size) and run[0] > x0 + 2:
                seps.append((run[0] + run[1]) / 2)
            run = None
    return seps, phr_rows


def _pbal(t):
    d = 0
    for ch in t:
        d += 1 if ch in "([" else -1 if ch in ")]" else 0
    return d


def _rebalance_wrap(row, frags):
    """A wrapped continuation line that the typesetter printed under the neighbouring column (e.g. "(12 runs" in
    column 3 and "per site)" under column 2) leaves one cell with an unclosed '(' and another with a surplus
    ')'. Move the trailing continuation fragment(s) of the surplus cell to the open cell when that balances both."""
    moved = False
    for j in range(len(row)):
        if _pbal(row[j]) >= 0 or len(frags[j]) < 2:
            continue
        for k in range(len(row)):
            if k == j or _pbal(row[k]) <= 0 or not frags[k]:
                continue
            for n in range(1, len(frags[j])):
                tail = frags[j][-n:]
                head = frags[j][:-n]
                if tail[0][0] <= max(f[0] for f in frags[k]) or tail[0][0] == head[-1][0]:
                    continue  # must be a later line than the open cell's text and than the kept head
                ttxt = " ".join(f[1] for f in tail)
                htxt = " ".join(f[1] for f in head)
                if _pbal(htxt) == 0 and _pbal(row[k] + " " + ttxt) == 0:
                    row[j], row[k] = htxt, (row[k] + " " + ttxt).strip()
                    frags[k] += tail
                    del frags[j][-n:]
                    moved = True
                    break
            if moved:
                break
    return moved


def build_grid(words, region, hrules, size, max_cols=24):
    """Own alignment builder. Returns dict(cells=[[str]], spans=[...], header_rows=int, warnings=[...])."""
    X0, Y0, X1, Y1 = region
    ws = [w for w in words if w[0] >= X0 - 1 and w[2] <= X1 + 1 and w[1] >= Y0 - 1 and w[3] <= Y1 + 1 and w[4].strip()]
    warnings = []
    if not ws:
        return None
    lines = _lines_of(ws)
    seps, phr_rows = _col_separators(lines, X0, X1, size)
    seps = seps[:max_cols - 1]
    # a separator whose column (up to the next separator) has no phrase starting in it only cuts a wide header
    # phrase (a long column title over the gap of a numeric column): drop it, no fake colspan
    starts = [p[0] for ps in phr_rows for p in ps]
    seps = [x for k, x in enumerate(seps)
            if any(x <= st < (seps[k + 1] if k + 1 < len(seps) else X1 + 1) for st in starts)]
    edges = [X0 - 1] + seps + [X1 + 1]
    ncol = len(edges) - 1
    # row bands: from horizontal rules if they separate most lines, else one per text line
    rules = sorted(set(round(r[1], 1) for r in hrules if r[0] <= X0 + 0.5 * (X1 - X0) and r[2] >= X0 + 0.5 * (X1 - X0) and Y0 - 3 <= r[1] <= Y1 + 3))
    inner = [y for y in rules if lines[0]["y0"] + 1 < y < lines[-1]["y1"] - 1]
    bands = []
    if len(inner) >= max(2, 0.4 * len(lines)):
        ys = [lines[0]["y0"] - 0.5] + inner + [lines[-1]["y1"] + 0.5]
        for a, b in zip(ys, ys[1:]):
            grp = [i for i, r in enumerate(lines) if a <= r["yc"] < b]
            if grp:
                bands.append(grp)
        method = "rules-as-row-separators"
    else:
        # merge wrapped lines: (a) line pitch is bimodal -> the small pitch is within a cell; (b) otherwise a line whose
        # first column is empty and whose gap is clearly below the typical gap continues the previous row
        gaps = [lines[i + 1]["y0"] - lines[i]["y1"] for i in range(len(lines) - 1)]
        typical = sorted(gaps)[len(gaps) // 2] if gaps else 0
        pitch = [lines[i + 1]["yc"] - lines[i]["yc"] for i in range(len(lines) - 1)]
        pmin = min(pitch) if pitch else 0
        bimodal = bool(pitch) and pmin > 2 and sum(1 for x in pitch if x > 1.4 * pmin) >= max(2, 0.25 * len(pitch)) and \
            sum(1 for x in pitch if x <= 1.15 * pmin) >= 2
        cur = [0]
        for i in range(1, len(lines)):
            first_empty = not any(p[0] < edges[1] for p in phr_rows[i]) if ncol > 1 else False
            g = gaps[i - 1]
            rule_between = any(lines[i - 1]["y1"] < y < lines[i]["y0"] for y in rules)
            ncells = len({min(range(ncol), key=lambda c: abs((edges[c] + edges[c + 1]) / 2 - (p[0] + p[2]) / 2)) for p in phr_rows[i]})
            subrow = first_empty and ncol >= 3 and ncells >= ncol - 1  # sub-row under a row-spanning group label
            wrapped = bimodal and pitch[i - 1] <= 1.15 * pmin and i >= 2 and ncells < (ncol - 1 if ncol >= 4 else ncol) and not subrow  # a (nearly) full row is never a wrap
            if not rule_between and not subrow and (wrapped or (first_empty and g < max(1.0, 0.6 * typical) and typical > 1.5)):
                cur.append(i)
            else:
                bands.append(cur)
                cur = [i]
        bands.append(cur)
        method = "text-alignment" + (" (wrapped lines merged by line pitch)" if bimodal else "")
    colstart = []
    for c in range(ncol):
        st = [p[0] for ps in phr_rows for p in ps if edges[c] <= p[0] < edges[c + 1]]
        colstart.append(min(st) if st else edges[c])
    cells, spans, paren_moves = [], [], []
    for ri, grp in enumerate(bands):
        row = [""] * ncol
        frags = [[] for _ in range(ncol)]
        for i in grp:
            for p in phr_rows[i]:
                # a phrase spans into column c only if it reaches the leftmost text start of c (a wide header
                # that merely crosses the gap midpoint is not a colspan)
                cs = [c for c in range(ncol) if p[0] < edges[c + 1] - 0.5 and p[2] > max(edges[c], colstart[c] if c > 0 else edges[c]) + 0.5]
                if not cs:
                    cs = [c for c in range(ncol) if p[0] < edges[c + 1] - 0.5 and p[2] > edges[c] + 0.5][:1]
                if not cs:
                    continue
                c0 = cs[0]
                if len(cs) > 1:
                    spans.append({"row": ri, "col": c0, "colspan": len(cs), "text": p[4]})
                row[c0] = (row[c0] + " " + p[4]).strip() if row[c0] else p[4]
                frags[c0].append((i, p[4]))
        if _rebalance_wrap(row, frags):
            paren_moves.append(ri)
        cells.append(row)
    if paren_moves:
        warnings.append("%d wrapped line(s) printed under a neighbouring column moved back to the cell whose open "
                        "parenthesis they close (row(s) %s)" % (len(paren_moves), ",".join(str(r + 1) for r in paren_moves)))
    # drop empty columns
    keep = [c for c in range(ncol) if any(r[c] for r in cells)]
    cells = [[r[c] for c in keep] for r in cells]
    remap = {c: i for i, c in enumerate(keep)}
    spans = [dict(s, col=remap.get(s["col"], s["col"])) for s in spans]
    # header rows: rows above the first inner rule (booktabs) or rows that contain spanning cells at the top
    header_rows = 1
    if rules and len(inner) < max(2, 0.4 * len(lines)) and inner:
        hdr = [ri for ri, grp in enumerate(bands) if lines[grp[-1]]["y1"] <= inner[0] + 0.5]
        if hdr and len(hdr) < len(bands):
            header_rows = len(hdr)
    while header_rows < len(cells) - 1 and any(s["row"] == header_rows - 1 for s in spans):
        header_rows += 1
    # no header row: the first row reads as data (a citation with a year, or a long sentence-like cell), e.g. a
    # two-column "item | method (Author et al., 2004)" table whose every row is ruled alike
    if header_rows == 1 and len(cells) >= 3 and not any(s["row"] == 0 for s in spans) and \
            any(CITE_RE.search(v or "") or len((v or "").split()) > 10 for v in cells[0]):
        header_rows = 0
        warnings.append("no header row: the first row holds data (citation or sentence-like cell), all rows kept as body")
    # post-processing (text-alignment grids): one-line header from wrapped header lines, wrapped body cells, note rows
    ys = [(min(lines[i]["y0"] for i in grp), max(lines[i]["y1"] for i in grp)) for grp in bands]
    if header_rows > 1 and not any(s["row"] < header_rows for s in spans):
        import layout as _LY  # de-hyphenate wrapped header words ("Concen-" + "tration")
        merged = [_LY.join_lines([x for x in col if x]).strip() for col in zip(*cells[:header_rows])]
        cells = [merged] + cells[header_rows:]
        ys = [(ys[0][0], ys[header_rows - 1][1])] + ys[header_rows:]
        header_rows = 1
        warnings.append("wrapped header lines joined into one header row")
    out, oys = [], []
    for r, (y0, y1) in zip(cells, ys):
        filled = [i for i, v in enumerate(r) if v]
        if out and len(out) > header_rows and filled and not r[0] and len(filled) <= max(1, len(r) // 3) and \
                y0 - oys[-1][1] < 0.8 * size and not any(oys[-1][1] < y < y0 for y in rules):
            for i in filled:  # wrapped continuation of the previous row's cells
                out[-1][i] = (out[-1][i] + " " + r[i]).strip()
            oys[-1] = (oys[-1][0], y1)
            continue
        if out and len(out) > header_rows and filled == [0] and re.match(r"^\s*(\(|\[|[a-z])", r[0]) and \
                sum(1 for v in out[-1][1:] if v) >= 1 and y0 - oys[-1][1] < 0.8 * size and \
                not any(oys[-1][1] < y < y0 for y in rules):
            out[-1][0] = (out[-1][0] + " " + r[0]).strip()  # wrapped row label, e.g. "Flow rate" + "(L/min)"
            oys[-1] = (oys[-1][0], y1)
            continue
        out.append(list(r)); oys.append((y0, y1))
    if len(out) < len(cells):
        warnings.append("%d wrapped continuation line(s) merged into the cells above" % (len(cells) - len(out)))
    cells = out
    # row-spanning group labels in the first column: sub-rows with an empty first cell inherit the label above
    # (recorded in spans as rowspan); a lower-case first cell on a full row continues the wrapped label above
    if len(cells) > header_rows + 1 and len(cells[0]) >= 3 and not method.startswith("rules"):
        r, n = header_rows, len(cells[0])
        filled_down = 0
        while r < len(cells):
            if cells[r][0] and sum(1 for v in cells[r][1:] if v) >= n - 2:
                g0, label, members = r, cells[r][0], [r]
                k = r + 1
                while k < len(cells) and sum(1 for v in cells[k][1:] if v) >= n - 2 and \
                        (not cells[k][0] or (re.match(r"^[a-z]", cells[k][0]) and label.rstrip().endswith((",", "-", " and", " of", " in")))):
                    if cells[k][0]:
                        label = (label[:-1] if label.endswith("-") else label + " ") + cells[k][0]
                    members.append(k); k += 1
                if len(members) > 1:
                    for m in members:
                        cells[m][0] = label
                    spans.append({"row": g0, "col": 0, "rowspan": len(members), "text": label})
                    filled_down += len(members) - 1
                r = k
            else:
                r += 1
        if filled_down:
            warnings.append("first-column group label(s) span several rows: label repeated in each sub-row (rowspan recorded in spans)")
    notes = []
    while len(cells) > header_rows + 1 and re.match(r"^\s*(\*|\u2020|\u2021|[a-z]\s|Note|Notes|Abbreviation|Source)", cells[-1][0] or "") and \
            sum(1 for v in cells[-1] if v) == 1:
        notes.insert(0, cells.pop()[0])
    if notes:
        warnings.append("footnote row(s) moved to table notes")
    if any(len([x for x in r if x]) == 1 and len(r) > 2 for r in cells[header_rows:]):
        warnings.append("some body rows have a single filled cell (group label, note or wrapped text): check row grouping")
    if len(keep) < 2:
        warnings.append("only one column recovered: the table may be an image or use tight spacing")
    return {"cells": cells, "spans": spans, "header_rows": header_rows, "method": method, "warnings": warnings, "extra_notes": notes}


def _ov(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))


def pick_best(cands, words, region):
    """Choose the grid whose cell text covers most region words (ties: more filled cells)."""
    toks = [w[4] for w in words if w[0] >= region[0] - 1 and w[2] <= region[2] + 1 and w[1] >= region[1] - 1 and w[3] <= region[3] + 1]
    best, bs = None, -1
    for g in cands:
        txt = " ".join(" ".join(r) for r in g["cells"])
        cov = sum(1 for t in toks if t in txt) / max(1, len(toks))
        filled = sum(1 for r in g["cells"] for v in r if v)
        sc = cov * 1000 + filled * 0.01
        g["token_coverage"] = round(cov, 3)
        if sc > bs:
            best, bs = g, sc
    if best is not None and best.get("token_coverage", 1) < 0.9:
        best["warnings"].append("cells cover only %.0f%% of the words in the table region" % (100 * best["token_coverage"]))
    return best


def fitz_grid(page, clip, near=None):
    import contextlib, io
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # PyMuPDF prints an advert for pymupdf_layout
            tabs = page.find_tables(clip=clip, strategy="lines").tables if clip else page.find_tables(strategy="lines").tables
    except Exception:
        return None
    best = None
    for t in tabs:
        if t.row_count >= 2 and t.col_count >= 2:
            if near is not None and _ov(t.bbox, near) < 0.3 and _ov(near, t.bbox) < 0.3:
                continue
            if best is None or t.row_count * t.col_count > best.row_count * best.col_count:
                best = t
    if best is None:
        return None
    try:
        rows = best.extract()
    except Exception:
        return None
    cells, spans = [], []
    for ri, r in enumerate(rows):
        row = []
        for ci, v in enumerate(r):
            if v is None:
                row.append("")
                spans.append({"row": ri, "col": ci, "merged_into_left_or_above": True})
            else:
                row.append(re.sub(r"\s*\n\s*", " ", str(v)).strip())
        cells.append(row)
    filled = sum(1 for r in cells for v in r if v)
    if filled < 0.3 * sum(len(r) for r in cells):
        return None
    hdr = 1
    try:
        if best.header and best.header.external is False and best.header.names:
            hdr = 1
    except Exception:
        pass
    return {"cells": cells, "spans": spans, "header_rows": hdr, "method": "ruled-grid(pymupdf)", "warnings": [],
            "bbox": [round(v, 1) for v in best.bbox]}


TABLE_DOI_RE = re.compile(r"^\s*(?:doi:\s*\S+|https?://(?:dx\.)?doi\.org/\S+)\.t\d{2,4}\s*$", re.I)


def find_region(cap_block, page_lines, hrules, page_w, page_h, cols):
    """Region (x0,y0,x1,y1) for the table that belongs to a caption block."""
    cb = cap_block["bbox"]
    if cap_block["col"] == -1 or len(cols) == 1:
        X0, X1 = min(c[0] for c in cols) - 2, max(c[1] for c in cols) + 2
    else:
        X0, X1 = cols[cap_block["col"]][0] - 2, cols[cap_block["col"]][1] + 2
    rel_rules = sorted([r for r in hrules if r[2] > X0 and r[0] < X1 and (r[2] - r[0]) > 0.3 * (X1 - X0)], key=lambda r: r[1])
    below = [r for r in rel_rules if r[1] > cb[3] - 1]
    above = [r for r in rel_rules if r[1] < cb[1] + 1]
    if below and below[0][1] - cb[3] < 40:
        y0 = below[0][1]
        run = [below[0]]
        for r in below[1:]:
            # stop the run at a big empty gap with body text in between
            between = [l for l in page_lines if run[-1][1] < l["y0"] < r[1] and l.get("role") is None and l["size"] >= 9.5 and
                       (l["x1"] - l["x0"]) > 0.8 * (X1 - X0)]
            if len(between) >= 3:
                break
            # body prose of a narrower text column (PLOS: table spans the page, text sits right of a margin) or the
            # publisher's table DOI line ("doi:10.1371/journal.pone.NNNNNNN.t001") ends the table
            prose = [l for l in page_lines if run[-1][1] < l["y0"] < r[1] and l.get("role") is None and l["size"] >= 9.5 and
                     len(l["text"]) > 50 and (l["x1"] - l["x0"]) > 0.55 * (X1 - X0)]
            doi = [l for l in page_lines if run[-1][1] - 1 < l["y0"] < r[1] and TABLE_DOI_RE.match(l["text"])]
            if len(prose) >= 3 or doi:
                break
            run.append(r)
        y1 = run[-1][1] if len(run) >= 2 else min(page_h * 0.92, y0 + 300)
        # never run past the table's DOI line, a running footer/header or the page number (a table with a single
        # rule below its header would otherwise take them in as data rows)
        stops = [l["y0"] for l in page_lines if y0 + 2 < l["y0"] < y1 and
                 (TABLE_DOI_RE.match(l["text"]) or l.get("role") in ("footer", "header", "page_number"))]
        if stops:
            y1 = min(y1, min(stops) - 1.0)
        if run:
            X0 = min(X0, min(r[0] for r in run) - 1); X1 = max(X1, max(r[2] for r in run) + 1)
        return (X0, y0 - 0.5, X1, y1 + 0.5), "below-caption, ruled"
    if above and cb[1] - above[-1][1] < 30 and len(above) >= 2:
        # caption below the table
        run = [above[-1]]
        for r in reversed(above[:-1]):
            run.append(r)
        y0 = run[-1][1]
        return (X0, y0 - 0.5, X1, above[-1][1] + 0.5), "above-caption, ruled"
    # no rules: take lines below the caption until a body paragraph or a large gap
    ys = cb[3]
    y1 = ys
    prev = ys
    for l in sorted([l for l in page_lines if l["y0"] >= ys - 1 and l["x0"] >= X0 - 2 and l["x1"] <= X1 + 2 and not l.get("role")],
                    key=lambda l: l["y0"]):
        if l["y0"] - prev > 3.0 * l["size"]:
            break
        if (l["x1"] - l["x0"]) > 0.85 * (X1 - X0) and len(l["text"]) > 90 and l["text"].count("  ") == 0 and not re.search(r"\d\s+\d", l["text"]):
            break
        y1 = l["y1"]; prev = l["y1"]
    return (X0, ys, X1, y1 + 0.5), "below-caption, unruled (text alignment)"


def table_notes(page_lines, region, size_body):
    """Small-font lines right below the region: table footnotes (a, b, *, Abbreviations, Note)."""
    X0, Y0, X1, Y1 = region
    notes, prev = [], Y1
    for l in sorted([l for l in page_lines if l["y0"] >= Y1 - 1 and l["x0"] >= X0 - 2 and l["x1"] <= X1 + 2], key=lambda l: l["y0"]):
        if l["y0"] - prev > 1.6 * l["size"]:
            break
        if l["size"] <= size_body - 1.0 or re.match(r"^\s*([a-z*\u2020\u2021\u00a7]|Note|Notes|Abbreviations|Source)\b", l["text"]):
            notes.append(l)
            prev = l["y1"]
        else:
            break
    return notes


def to_markdown(cells, header_rows=1):
    if not cells:
        return ""
    n = max(len(r) for r in cells)
    esc = lambda v: (v or "").replace("|", "\\|").replace("\n", " ")
    rows = [[esc(v) for v in r] + [""] * (n - len(r)) for r in cells]
    if header_rows == 0:  # GFM needs a header line: leave it empty, every row is body
        out = ["| " + " | ".join([""] * n) + " |", "|" + "---|" * n] + ["| " + " | ".join(r) + " |" for r in rows]
        return "\n".join(out)
    hr = max(1, min(header_rows, len(rows)))
    head = [" / ".join([x for x in col if x]) for col in zip(*rows[:hr])] if hr > 1 else rows[0]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * n]
    for r in rows[hr:]:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out)


def to_html(cells, spans, header_rows=1):
    sp = {(s["row"], s["col"]): s.get("colspan", 1) for s in spans if "colspan" in s}
    rs = {(s["row"], s["col"]): s["rowspan"] for s in spans if s.get("rowspan", 1) > 1}
    skip = {(s["row"] + k, s["col"]) for s in spans if s.get("rowspan", 1) > 1 for k in range(1, s["rowspan"])}
    out = ["<table>"]
    for ri, r in enumerate(cells):
        tag = "th" if ri < header_rows else "td"
        out.append("<tr>" + "".join("<%s%s%s>%s</%s>" % (tag, (' colspan="%d"' % sp[(ri, ci)]) if (ri, ci) in sp else "",
                                                          (' rowspan="%d"' % rs[(ri, ci)]) if (ri, ci) in rs else "",
                                                          (v or "").replace("&", "&amp;").replace("<", "&lt;"), tag)
                                    for ci, v in enumerate(r) if (ri, ci) not in skip) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


def merge_explicit_continuations(tables):
    """Combine adjacent, explicitly continued grids with identical original headers."""
    merged=[]
    for table in tables:
        rows=table["cells"]
        previous=merged[-1] if merged else None
        table.setdefault("row_sources",[{"page":table["page"],"block_id":table.get("block_id"),
                             "source_row":i+1} for i in range(len(rows))])
        headers=table.get("header_rows") or 0
        if not (previous and table.get("continued") and rows and headers and
                table["label"].casefold()==previous["label"].casefold() and
                table["page"]==previous["pages"][-1]+1 and
                headers==previous.get("header_rows") and rows[:headers]==previous["cells"][:headers]):
            merged.append(table)
            continue
        offset=len(previous["cells"])-headers
        previous["cells"].extend(rows[headers:])
        previous["row_sources"].extend(table["row_sources"][headers:])
        previous["pages"].extend(table["pages"])
        previous["cross_page"]=True
        previous.setdefault("continuation_bboxes",[]).append(table["bbox"])
        previous["notes"].extend(x for x in table.get("notes",[]) if x not in previous["notes"])
        previous["warnings"].extend(x for x in table.get("warnings",[]) if x not in previous["warnings"])
        if previous.get("cells_marked") or table.get("cells_marked"):
            old=previous.get("cells_marked") or previous["cells"][:offset+headers]
            previous["cells_marked"]=old+(table.get("cells_marked") or rows)[headers:]
        previous["spans"].extend(dict(span,row=span["row"]+offset) for span in table["spans"] if span["row"]>=headers)
    return merged
