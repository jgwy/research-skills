#!/usr/bin/env python3
"""Shared helpers for the field-extraction skill (stdlib only; optional tools are probed and guarded).

Source model: every piece of material becomes a "unit" = {id, kind, page, section, label, text, origin}.
  - material.json / any JSON with paragraph-like dicts: the organiser's paragraph_id is kept verbatim as `id`.
  - PDF: pdftotext (poppler) per page -> blocks split on blank lines; id = "p<page>-b<n>"; PyMuPDF / pdfplumber
    fallbacks; a page with no text layer becomes a unit of kind "no_text_layer" (scanned) so it is never silent.
  - txt/md/html/xml/csv: paragraphs or rows, id = "<file stem>-<n>".
Units are stored in WORK/source.json; every script reads that file, never re-parses the paper.
"""
import json
import os
import re
import shutil
import subprocess
import unicodedata

INPUT = os.environ.get("FX_INPUT", "/input")
WORK = os.environ.get("FX_WORK", "/app/work/fx")
OUT = os.environ.get("FX_OUT", "/app/output")

STATUSES = ["reported", "not_reported", "source_conflict", "extraction_failed"]
STATEMENT_TYPES = ["measured_result", "author_conclusion", "limitation", "speculation", "method_parameter",
                   "background_or_cited", "derived"]
HEDGES = [r"\bmay\b", r"\bmight\b", r"\bcould\b", r"\bsuggests?\b", r"\bsuggested\b", r"\bsuggesting\b",
          r"\bpossibl[ey]\b", r"\blikely\b", r"\bunlikely\b", r"\bappears? to\b", r"\bseems?\b", r"\bpresumabl[ey]\b",
          r"\bhypothes[ie]s", r"\bspeculat", r"\bpotential(ly)?\b", r"\bwould\b", r"\bindicates?\b",
          r"\bin our opinion\b", r"\bwe believe\b", r"\bperhaps\b", r"\bputative\b",
          r"\bit is (highly )?likely\b", r"\bnot clear\b"]
LIMIT_WORDS = [r"\blimitation", r"\bcaveat", r"\bhowever\b", r"\bcannot\b", r"\bcould not\b", r"\bnot (been )?evaluated\b",
               r"\bretrospective\b", r"\bsmall sample\b", r"\bfurther (studies|research|work)\b"]


def ensure_dirs():
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(os.path.join(WORK, "answers"), exist_ok=True)


def norm(s):
    """Normalisation used for quote and number matching (never for output values)."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    rep = {"−": "-", "–": "-", "—": "-", "‐": "-", "‑": "-", "‒": "-",
           " ": " ", " ": " ", " ": " ", "​": "", "‘": "'", "’": "'",
           "“": '"', "”": '"', "·": ".", "+/-": "±", "+-": "±", "ﬁ": "fi", "ﬂ": "fl"}
    for a, b in rep.items():
        s = s.replace(a, b)
    s = re.sub(r"<[^>]{1,40}>", " ", s)          # inline html tags in table renderings
    s = re.sub(r"\s*\|\s*", " | ", s)
    s = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", s)  # hyphenation across lines
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


NUM_RE = re.compile(r"(?<![\w.])[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")


def numbers(s):
    """Numeric tokens of a string (thousands separators removed, unicode minus normalised)."""
    out = []
    for m in NUM_RE.finditer(norm(s).replace(" ", " ")):
        t = m.group(0).replace(",", "").lstrip("+")
        try:
            float(t)
        except ValueError:
            continue
        out.append(t)
    return out


def num_in(token, text_norm_nums):
    """True if numeric token appears in a list of numeric tokens (compares as floats, tolerant to 10 vs 10.0)."""
    try:
        v = float(token)
    except ValueError:
        return False
    for t in text_norm_nums:
        try:
            w = float(t)
        except ValueError:
            continue
        if v == w or abs(v) == abs(w):  # sign may be carried by an en dash in ranges (2-16)
            return True
    return False


def have(cmd):
    return shutil.which(cmd) is not None


# ---------------------------------------------------------------- material loading

def _units_from_json(obj, stem):
    """Find paragraph-like dicts anywhere in a JSON document."""
    units = []
    idkeys = ("paragraph_id", "para_id", "pid", "id", "block_id", "source_id", "unit_id")
    txtkeys = ("text", "content", "body", "paragraph", "caption", "markdown", "html")

    def walk(o, section=""):
        if isinstance(o, dict):
            txt = next((o[k] for k in txtkeys if isinstance(o.get(k), str) and o.get(k).strip()), None)
            uid = next((str(o[k]) for k in idkeys if k in o and isinstance(o[k], (str, int))), None)
            if txt is not None and uid is not None:
                units.append({"id": uid, "kind": str(o.get("type") or o.get("kind") or "paragraph"),
                              "page": o.get("page") or o.get("page_no") or o.get("page_number"),
                              "section": str(o.get("section") or o.get("heading") or section or ""),
                              "label": str(o.get("label") or ""), "text": txt, "origin": stem})
                for k, v in o.items():
                    if isinstance(v, (list, dict)) and k not in txtkeys:
                        walk(v, section)
                return
            sec = o.get("section") or o.get("title") or section
            for v in o.values():
                walk(v, sec if isinstance(sec, str) else section)
        elif isinstance(o, list):
            for v in o:
                walk(v, section)
    walk(obj)
    return units


def _split_blocks(text):
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text)]
    return [b for b in blocks if b]


def _pdf_pages(path):
    """Return (list of page texts, list of layout page texts, method)."""
    pages, layout, method = [], [], None
    if have("pdftotext"):
        try:
            raw = subprocess.run(["pdftotext", "-enc", "UTF-8", path, "-"], capture_output=True, timeout=50).stdout
            pages = raw.decode("utf-8", "replace").split("\f")
            lay = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"], capture_output=True,
                                 timeout=50).stdout
            layout = lay.decode("utf-8", "replace").split("\f")
            method = "pdftotext"
        except Exception:
            pages = []
    if not any(p.strip() for p in pages):
        try:
            import fitz  # PyMuPDF
            doc = fitz.open(path)
            pages = [pg.get_text("text") for pg in doc]
            layout = pages
            method = "pymupdf"
        except Exception:
            pages = []
    if not any(p.strip() for p in pages):
        try:
            import pdfplumber
            with pdfplumber.open(path) as pdf:
                pages = [(pg.extract_text() or "") for pg in pdf.pages]
            layout = pages
            method = "pdfplumber"
        except Exception:
            pages = []
    while pages and not pages[-1].strip():
        pages.pop()
    if len(layout) < len(pages):
        layout = pages
    return pages, layout, method


def _layout_tables(lay_page):
    """Cut table regions out of a layout-mode page: from a 'Table N' line to the table's doi/footer line or a
    run of blank lines. Returns list of (label, text)."""
    lines = lay_page.splitlines()
    out, i = [], 0
    while i < len(lines):
        m = re.match(r"^\s*(Table\s+S?\d+[A-Za-z]?)[.:]?\s", lines[i])
        if not m:
            i += 1
            continue
        j, blanks, seen_rows = i + 1, 0, False
        while j < len(lines):
            l = lines[j]
            if re.search(r"doi\.org/\S+\.t\d{3}\s*$", l) or re.match(r"^\s*(Fig\.?|Figure)\s+\d+", l):
                j += 1 if "doi.org" in l else 0
                break
            if not l.strip():
                blanks += 1
                if blanks >= 3 and seen_rows:
                    break
            else:
                blanks = 0
                if re.search(r"\S {2,}\S", l.strip()):
                    seen_rows = True
            j += 1
        block = [l for l in lines[i:j]]
        ind = min((len(l) - len(l.lstrip()) for l in block if l.strip()), default=0)
        block = [l[ind:].rstrip() for l in block]
        text = "\n".join(b for b in block if b.strip())
        out.append((m.group(1), text))
        i = j
    return out


def _units_from_pdf(path, stem, notes):
    pages, layout, method = _pdf_pages(path)
    units = []
    if not pages:
        notes.append(f"{os.path.basename(path)}: no text could be extracted (no pdftotext/PyMuPDF/pdfplumber output); "
                     "treat as scanned or unreadable")
        units.append({"id": f"{stem}-unreadable", "kind": "no_text_layer", "page": None, "section": "",
                      "label": "", "text": "", "origin": stem})
        return units, []
    notes.append(f"{os.path.basename(path)}: {len(pages)} pages via {method}")
    multi = len([1 for f in os.listdir(os.path.dirname(path)) if f.lower().endswith(".pdf")]) > 1
    pre = f"{stem}-" if multi else ""
    # running headers/footers: short blocks repeated on many pages
    freq = {}
    for pg in pages:
        for b in set(" ".join(x.split()) for x in _split_blocks(pg)):
            k = re.sub(r"\d+", "#", b)
            if len(k) < 160:
                freq[k] = freq.get(k, 0) + 1
    rep = {k for k, v in freq.items() if v >= max(3, len(pages) // 3)}
    dropped = 0
    for i, pg in enumerate(pages, 1):
        if len(pg.strip()) < 20:
            units.append({"id": f"{pre}p{i}-scan", "kind": "no_text_layer", "page": i, "section": "", "label": "",
                          "text": "", "origin": stem})
            continue
        tabs = _layout_tables(layout[i - 1]) if i - 1 < len(layout) else []
        tab_norm = " ".join(norm(t) for _, t in tabs)
        for k, (lab, t) in enumerate(tabs, 1):
            units.append({"id": f"{pre}p{i}-T{k}", "kind": "table", "page": i, "section": "", "label": lab,
                          "text": t, "origin": stem})
        j = 0
        for b in _split_blocks(pg):
            t = " ".join(b.split())
            if re.sub(r"\d+", "#", t) in rep:
                dropped += 1
                continue
            if tabs and len(t) < 80 and norm(t) in tab_norm:
                continue          # cell fragment already inside a layout table unit
            j += 1
            kind = "paragraph"
            if re.match(r"^(table|tab\.)\s*s?\d+", t, re.I):
                kind = "table_caption" if tabs else "table"
                if not tabs:
                    t = b
            elif re.match(r"^(fig\.?|figure)\s*s?\d+", t, re.I):
                kind = "figure_caption"
            units.append({"id": f"{pre}p{i}-b{j}", "kind": kind, "page": i, "section": "", "label": "", "text": t,
                          "origin": stem})
    if dropped:
        notes.append(f"{os.path.basename(path)}: {dropped} running header/footer blocks dropped")
    return units, layout


def _looks_tabular(b):
    lines = b.splitlines()
    if len(lines) < 3:
        return False
    numeric = sum(1 for l in lines if len(NUM_RE.findall(l)) >= 2)
    return numeric >= max(2, len(lines) // 2)


def load_material(input_dir=INPUT):
    """Discover every material file under input_dir and return (units, notes, layout_pages_by_origin)."""
    units, notes, layouts = [], [], {}
    skip = {"case.json", "target-fields.json", "task.md"}
    files = []
    for root, _, names in os.walk(input_dir):
        for n in sorted(names):
            files.append(os.path.join(root, n))
    for p in files:
        n = os.path.basename(p)
        if n in skip:
            continue
        stem, ext = os.path.splitext(n)
        ext = ext.lower()
        try:
            if ext == ".json":
                obj = json.load(open(p, encoding="utf-8"))
                us = _units_from_json(obj, stem)
                if us:
                    units += us
                    notes.append(f"{n}: {len(us)} units with organiser ids")
                else:
                    notes.append(f"{n}: JSON without paragraph-like records (keys: {list(obj)[:8] if isinstance(obj, dict) else type(obj).__name__})")
            elif ext == ".pdf":
                us, lay = _units_from_pdf(p, stem, notes)
                units += us
                layouts[stem] = lay
            elif ext in (".txt", ".md", ".markdown"):
                txt = open(p, encoding="utf-8", errors="replace").read()
                bl = _split_blocks(txt)
                units += [{"id": f"{stem}-{i}", "kind": "paragraph", "page": None, "section": "", "label": "",
                           "text": b, "origin": stem} for i, b in enumerate(bl, 1)]
                notes.append(f"{n}: {len(bl)} text blocks")
            elif ext in (".html", ".htm", ".xml"):
                txt = open(p, encoding="utf-8", errors="replace").read()
                txt = re.sub(r"(?is)<(script|style).*?</\1>", " ", txt)
                txt = re.sub(r"(?i)</(p|div|tr|h\d|li|caption|table-wrap|sec|title)>", "\n\n", txt)
                txt = re.sub(r"(?i)</t[dh]>", " | ", txt)
                txt = re.sub(r"<[^>]+>", " ", txt)
                bl = [" ".join(b.split()) for b in _split_blocks(txt)]
                bl = [b for b in bl if len(b) > 1]
                units += [{"id": f"{stem}-{i}", "kind": "paragraph", "page": None, "section": "", "label": "",
                           "text": b, "origin": stem} for i, b in enumerate(bl, 1)]
                notes.append(f"{n}: {len(bl)} blocks from markup")
            elif ext in (".csv",):
                rows = open(p, encoding="utf-8", errors="replace").read().splitlines()
                units.append({"id": f"{stem}", "kind": "table", "page": None, "section": "supplement", "label": n,
                              "text": "\n".join(rows), "origin": stem})
                notes.append(f"{n}: table with {len(rows)} rows")
            elif ext in (".xlsx",):
                try:
                    import openpyxl
                    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
                    for ws in wb.worksheets:
                        rows = ["\t".join("" if c is None else str(c) for c in r) for r in ws.iter_rows(values_only=True)]
                        units.append({"id": f"{stem}-{ws.title}", "kind": "table", "page": None, "section": "supplement",
                                      "label": f"{n}:{ws.title}", "text": "\n".join(rows), "origin": stem})
                    notes.append(f"{n}: {len(wb.worksheets)} sheets")
                except Exception as e:
                    notes.append(f"{n}: xlsx not readable here ({type(e).__name__}); report fields from it as extraction_failed")
            elif ext in (".docx",):
                try:
                    import docx
                    d = docx.Document(p)
                    paras = [x.text for x in d.paragraphs if x.text.strip()]
                    units += [{"id": f"{stem}-{i}", "kind": "paragraph", "page": None, "section": "", "label": "",
                               "text": t, "origin": stem} for i, t in enumerate(paras, 1)]
                    for k, tb in enumerate(d.tables, 1):
                        rows = ["\t".join(c.text for c in r.cells) for r in tb.rows]
                        units.append({"id": f"{stem}-T{k}", "kind": "table", "page": None, "section": "", "label": "",
                                      "text": "\n".join(rows), "origin": stem})
                    notes.append(f"{n}: {len(paras)} paragraphs, {len(d.tables)} tables")
                except Exception as e:
                    notes.append(f"{n}: docx not readable here ({type(e).__name__})")
            elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp", ".svg"):
                notes.append(f"{n}: image file; the model cannot view images; only OCR/caption text can support values")
                units.append({"id": f"{stem}", "kind": "image_file", "page": None, "section": "", "label": n,
                              "text": "", "origin": stem})
            else:
                notes.append(f"{n}: ignored file type {ext}")
        except Exception as e:
            notes.append(f"{n}: failed to read ({type(e).__name__}: {e})")
    # unique ids
    seen = {}
    for u in units:
        if u["id"] in seen:
            seen[u["id"]] += 1
            u["id"] = f"{u['id']}#{seen[u['id']]}"
        else:
            seen[u["id"]] = 1
    return units, notes, layouts


# ---------------------------------------------------------------- tables

def parse_table(text):
    """Parse a table unit (pipe, tab, html-ish, or multi-space) into caption, header rows, body rows.
    Returns dict(caption, rows=[[cells]], header_n, footer)."""
    lines = [l for l in text.splitlines()]
    cap, rows, foot = [], [], []
    for l in lines:
        s = l.strip()
        if not s:
            continue
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
        elif "\t" in l:
            cells = [c.strip() for c in l.split("\t")]
        elif re.search(r"\S {2,}\S", l) and len(re.split(r" {2,}", s)) >= 3:
            cells = [c.strip() for c in re.split(r" {2,}", s)]
        else:
            cells = None
        if cells is None:
            (foot if rows else cap).append(s)
        else:
            rows.append(cells)
    if "<tr" in text.lower() and not rows:
        for tr in re.findall(r"(?is)<tr>(.*?)</tr>", text):
            rows.append([re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", tr)])
    width = max((len(r) for r in rows), default=0)
    # strip a trailing empty cell produced by a closing delimiter, then recompute
    def is_data0(r):
        body = [c for c in r[1:] if c]
        return bool(body) and bool(r[0]) and sum(1 for c in body if NUMCELL.match(norm(c))) >= max(1, len(body) * 0.5)
    body_w = max((len(r) for r in rows if is_data0(r)), default=width)
    fixed = []
    seen_data = False
    for r in rows:
        if not seen_data and is_data0(r):
            seen_data = True
        if not seen_data and len(r) < body_w:
            r = [""] * (body_w - len(r)) + r      # header row missing the stub cell: right-align it
        fixed.append(r)
    rows = fixed
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]

    def is_data(r):
        body = [c for c in r[1:] if c]
        if not body:
            return False
        num = sum(1 for c in body if NUMCELL.match(norm(c)))
        return num >= max(1, len(body) * 0.5) and bool(r[0])
    header_n = 0
    for r in rows:
        if is_data(r):
            break
        header_n += 1
    if header_n >= len(rows):
        header_n = 1 if rows else 0
    return {"caption": " ".join(cap), "rows": rows, "header_n": header_n, "footer": " ".join(foot)}


NUMCELL = re.compile(r"^(n\.?s\.?|nr|n/a|na|-|—|nd)$|^[<>≤≥~≈]?\s*[-+]?\d[\d,.]*\s*(%|[a-z*†‡§]{0,3})?\s*((±|\(|\[|-|to|/)\s*.*)?$")


def column_labels(t):
    """Forward-fill spanning header cells and join header rows into one path per column."""
    hdr = t["rows"][: t["header_n"]]
    if not hdr:
        return []
    width = len(hdr[0])
    filled = []
    for r in hdr:
        f, last = [], ""
        for c in r:
            last = c if c else last
            f.append(last)
        filled.append(f)
    labels = []
    for j in range(width):
        parts = []
        for f in filled:
            if j < len(f) and f[j] and (not parts or parts[-1] != f[j]):
                parts.append(f[j])
        labels.append(" / ".join(parts) if parts else f"col{j+1}")
    return labels


def table_cells(t):
    """Yield (row_index (1-based over body), row_label, column_label, cell) for non-empty body cells."""
    labs = column_labels(t)
    body = t["rows"][t["header_n"]:]
    group = ""
    for i, r in enumerate(body, 1):
        nonempty = [c for c in r if c]
        if len(nonempty) == 1 and r[0]:
            group = r[0]
            continue
        rl = (group + " > " if group else "") + (r[0] if r else "")
        for j, c in enumerate(r[1:], 1):
            if c:
                yield i, rl, labs[j] if j < len(labs) else f"col{j+1}", c


def load_json(path, default=None):
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def clip(s, n):
    s = str(s)
    return s if len(s) <= n else s[: n - 3] + "..."


# ---------------------------------------------------------------- deterministic consistency scan

_MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_RANGE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})\s*(?:-|to|until|through)\s*"
                    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})")
_DUR = re.compile(r"\b(\d+(?:\.\d+)?)[- ]?(month|year)s?[- ]?(?:long )?(?:period|study period|interval|span)\b|"
                  r"\bover (?:a |the )?(\d+(?:\.\d+)?)[- ]?(month|year)s?\b")
_P = re.compile(r"\bp\s*(?:value\s*)?([<>=≤≥]=?)\s*(0?\.\d+|\d(?:\.\d+)?(?:e-?\d+)?)")


def sentences(units):
    for u in units:
        if not u.get("text") or u["kind"] in ("table",):
            continue
        for s in re.split(r"(?<=[.;!?])\s+(?=[A-Z(\[])", " ".join(u["text"].split())):
            yield u["id"], s


def consistency_scan(units):
    """Material-wide checks that do not depend on the model noticing them. Returns a list of findings
    {type, detail, ids}. Each finding is a prompt to look, not a verdict."""
    out = []
    sents = list(sentences(units))
    # 1. stated study duration vs stated calendar range
    ranges, durs = [], []
    for uid, s in sents:
        n = norm(s)
        for m in _RANGE.finditer(n):
            span = (int(m.group(4)) - int(m.group(2))) * 12 + _MON[m.group(3)] - _MON[m.group(1)] + 1
            ranges.append((span, m.group(0), uid))
        for m in _DUR.finditer(n):
            num, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            durs.append((float(num) * (12 if unit == "year" else 1), m.group(0), uid))
    pairs = {}
    for sp, rtxt, rid in ranges:
        for d, dtxt, did in durs:
            if abs(d - sp) > 1.5 and sp > 3:
                k = (dtxt, rtxt, sp)
                pairs.setdefault(k, [[], []])
                if did not in pairs[k][0]:
                    pairs[k][0].append(did)
                if rid not in pairs[k][1]:
                    pairs[k][1].append(rid)
    for (dtxt, rtxt, sp), (dids, rids) in pairs.items():
        out.append({"type": "period_mismatch", "detail": f"'{dtxt}' ({', '.join(dids[:4])}) vs '{rtxt}' = {sp} months "
                    f"({', '.join(rids[:3])})", "ids": dids[:4] + rids[:3],
                    "keys": ["month", "year", "period", "duration", "date"]})
    # 2. the same estimate (distinctive number) reported with different p-values / CIs in different places
    anchor = {}
    for uid, s in sents:
        n = norm(s)
        ps = sorted(set(f"p{a}{b}" for a, b in _P.findall(n)))
        cis = re.findall(r"(\d*\.\d+)\s*(?:-|to)\s*(\d*\.\d+)", n)
        pvals = {b for _, b in _P.findall(n)}
        for m in re.finditer(r"(?<![\d.])\d*\.\d{2,}(?![\d.])", n):
            tok = m.group(0)
            if tok in pvals or any(tok in ci for ci in cis) or re.search(r"[<>≤≥]\s*$", n[max(0, m.start() - 3):m.start()]):
                continue
            if not any(o[0] == uid and o[1] == tuple(ps) for o in anchor.get(tok, [])):
                anchor.setdefault(tok, []).append((uid, tuple(ps), s))
    seen = set()
    for tok, occ in anchor.items():
        withp = [(uid, ps) for uid, ps, _ in occ if ps]
        if len({ps for _, ps in withp}) > 1 and len({uid for uid, _ in withp}) > 1:
            key = tuple(sorted({uid for uid, _ in withp}))
            if key in seen:
                continue
            seen.add(key)
            desc = "; ".join(f"{uid}: {', '.join(ps)}" for uid, ps in withp[:4])
            out.append({"type": "p_value_mismatch", "detail": f"estimate {tok} appears with different p statements: {desc}",
                        "ids": [u for u, _ in withp[:4]], "keys": [tok]})
    # 3. universal claims in the abstract/conclusion vs exceptions in the body on the same terms
    STOPW = set("the and was were with that this from than which have been their in of to a an for on by as is are "
                "each every all both any".split())
    def content(x):
        return {w[:6] for w in re.findall(r"[a-z][a-z0-9-]{2,}", norm(x)) if w not in STOPW}
    summ = [u for u in units if re.search(r"abstract|summary|conclusion", (u.get("section") or ""), re.I)]
    if not summ:
        paras = [u for u in units if u["kind"] == "paragraph" and len(u.get("text", "")) > 200]
        summ = paras[:2]
    sids = {u["id"] for u in summ}
    univ = [(uid, s) for uid, s in sentences(summ) if re.search(r"\b(in (each|every|all|both)|all (of the )?\w+ (were|was|showed))\b", norm(s))]
    exc = re.compile(r"did not differ|no (significant|statistically significant) (difference|effect|change)|not significantly|"
                     r"only in|with the exception of|except (in|for)|insignificant")
    for aid, a in univ:
        main = re.split(r",\s*(?:which|whereas|while|and this)\b|;", a)[0]
        ca = content(main)
        cands = []
        for uid, s in sents:
            if uid in sids or not exc.search(norm(s)):
                continue
            common = ca & content(s)
            ov = len(common) + sum(0.5 for w in common if len(w) <= 4)   # short acronyms are specific
            if ov >= 2.5:
                cands.append((ov, uid, s))
        cands.sort(key=lambda x: -x[0])
        for ov, uid, s2 in cands[:2]:
            out.append({"type": "scope_check", "detail": f"{aid} states a universal ('{clip(main, 100)}') while {uid} "
                        f"may report an exception ('{clip(s2, 120)}')", "ids": [aid, uid],
                        "keys": sorted(ca & content(s2))})
    # 4. estimate outside its own confidence interval, or a malformed interval bound
    est_ci = re.compile(r"(?<![\d.])(\d*\.\d+)\s*(?:\(\s*(?:95\s*%\s*ci\s*[:=]?\s*)?|[;,]\s*95\s*%\s*ci\s*[:=]?\s*)"
                        r"(\d*\.\d+)\s*(?:-|to)\s*(\d*\.?\d+)")
    for u in units:
        for line in (u.get("text") or "").splitlines() if u["kind"] == "table" else [u.get("text") or ""]:
            n = norm(line)
            for m in est_ci.finditer(n):
                try:
                    e, lo, hi = float(m.group(1)), float(m.group(2)), float(m.group(3))
                except ValueError:
                    continue
                if lo >= hi or e == 0:
                    continue
                if not (lo <= e <= hi):
                    kind = "ci_excludes_estimate"
                elif hi > 10 * e and "." not in m.group(3):
                    kind = "ci_malformed_bound"
                else:
                    continue
                out.append({"type": kind, "detail": f"{u['id']}: '{m.group(0)}'", "ids": [u["id"]],
                            "keys": [m.group(1), m.group(2), m.group(3)]})
    # 5. enrolment arithmetic inside one paragraph: total - exclusions vs analysed
    for u in units:
        t = norm(u.get("text", ""))
        m = re.search(r"total of ([\d,]{3,})", t)
        if not m or "exclu" not in t:
            continue
        total = int(m.group(1).replace(",", ""))
        excl = [int(x.replace(",", "")) for x in re.findall(r"([\d,]{2,}) (?:[a-z-]+ ){0,4}(?:were |was )?excluded", t)]
        fin = re.search(r"(?:we (?:evaluated|analy[sz]ed|included)|remaining|final (?:sample|cohort) of)\D{0,30}([\d,]{3,})", t)
        if excl and fin:
            f = int(fin.group(1).replace(",", ""))
            if total - sum(excl) != f:
                out.append({"type": "count_arithmetic", "detail": f"{u['id']}: total {total} - excluded {excl} = "
                            f"{total - sum(excl)}, but {f} analysed", "ids": [u["id"]],
                            "keys": [f"{f:,}", str(f), f"{total:,}", str(total)]})
    return out
