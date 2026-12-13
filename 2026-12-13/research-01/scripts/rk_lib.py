#!/usr/bin/env python3
"""rk_lib: shape-tolerant loading of a multi-document corpus into paragraph units with stable anchors.

Stdlib only; PyMuPDF (fitz) is used when present, else poppler `pdftotext`, else OCR (tesseract) for scans.
Every text unit gets a stable anchor id:
  - material JSON: its own paragraph id (paragraph_id / pid / id ...); else "<list key>[i]"
  - PDF: "p<page>.<n>" (page number 1-based, n = block order on that page after header/footer removal)
  - plain text / markdown: an explicit marker when the file has one ("[P003] ...", "<!-- P003 -->", "{#P003}",
    "**P003**", "P003:" / "P003 |"), else "L<line>" of the paragraph's first line
  - docx: "para<n>"
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

ID_KEYS = ("paragraph_id", "pid", "para_id", "block_id", "anchor", "id", "source_id", "key")
TEXT_KEYS = ("text", "content", "paragraph", "body", "value", "raw", "markdown", "md")
SEC_KEYS = ("section", "section_title", "heading", "sec", "section_name", "part", "chapter")
KIND_KEYS = ("kind", "type", "unit_type", "category", "role")
PAGE_KEYS = ("page", "page_no", "page_number", "pageno", "pg")
TITLE_KEYS = ("title", "heading", "name", "section_title")

ROLE_RULES = [
    ("abstract", r"^(abstract|summary|摘要|graphical abstract|highlights)"),
    ("introduction", r"(introduction|background|motivation|related work|literature review|引言|背景|前言|绪论|相关工作)"),
    ("methods", r"(method|material|design|participant|patient|subject|sample|data collection|data source|dataset|"
                r"procedure|protocol|statistic|analysis|experimental|experiment setup|setup|ethic|randomi|inclusion|"
                r"exclusion|intervention|measure|instrument|model|algorithm|implementation|study area|trial|"
                r"方法|材料|实验|数据|样本|模型|算法)"),
    ("results", r"(result|finding|outcome|performance|evaluation|validation|结果|性能|评估)"),
    ("discussion", r"(discussion|interpretation|implication|comparison with|讨论|分析与讨论)"),
    ("conclusion", r"(conclusion|concluding|summary and|outlook|结论|总结|展望)"),
    ("limitations", r"(limitation|strengths and weaknesses|局限|不足)"),
    ("back_matter", r"(acknowledg|funding|author contribution|competing interest|conflict of interest|data availab|"
                    r"supporting information|supplementary|abbreviation|reference|bibliograph|致谢|参考文献|基金)"),
]
HEADING_WORDS = re.compile(
    r"^\s*((\d+(\.\d+)*\.?|[IVX]+\.|[A-H]\.)\s+)?(abstract|introduction|background|related work|materials? and methods|"
    r"methods?|methodology|experimental( section| setup| procedures?)?|results( and discussion)?|discussion|"
    r"conclusions?|limitations?|acknowledg(e)?ments?|references|funding|supporting information|data availability|"
    r"author contributions|competing interests|摘要|引言|方法|结果|讨论|结论|参考文献)\b", re.I)
CUES = {
    "aim": r"\b(aims? (to|of|was|were)|aimed|objective|purpose of (this|the present)|we (propose|present|introduce|"
           r"investigate|examine|hypothes[iz]e|assess|evaluate|develop)|this (study|paper|work|article|trial) "
           r"(aim|investigat|examin|evaluat|assess|propos|present|report|explor)|research question|hypothes[ie]s)"
           r"|旨在|目的|本研究|本文",
    "data": r"(\bn\s*=\s*\d|\b\d[\d,]*\s+(patients|participants|subjects|samples|cases|individuals|records|images|"
            r"cores?|specimens|students|respondents|sites|cells|mice|rats)\b|\bdataset\b|\bcohort\b|\brecruited\b|"
            r"\benrolled\b|\bcollected\b|\bdatabase\b|样本|数据集|受试者|患者)",
    "method": r"\b(we used|were used|was used|using|was performed|were performed|was measured|were measured|"
              r"was calculated|were calculated|was estimated|regression|algorithm|model(l)?ed|simulation|protocol|"
              r"randomi[sz]ed|scanned|trained|validated|cross-validation)\b|采用|使用|方法",
    "result": r"(\bp\s*[<=>≤]\s*0?\.\d|\b\d+(\.\d+)?\s?%|\b95\s?%\s?CI\b|\bCI\b|\bOR\b|\bHR\b|\bAUC\b|±|"
              r"\b(significant(ly)?|increased|decreased|improved|reduced|higher|lower|outperform\w*)\b|显著)",
    "conclusion": r"\b(conclud\w*|in conclusion|in summary|overall,|these (findings|results) (suggest|indicate|show)|"
                  r"suggest(s|ed)? that|indicat(e|es|ed) that|demonstrat\w* that)\b|结论|表明",
    "limitation": r"\b(limitation\w*|limited by|is limited|were limited|caution|cannot be generali[sz]ed|"
                  r"generali[sz]ability|small sample|lack of|did not (assess|measure|include|account)|"
                  r"future (studies|research|work|trials)|should be (interpreted|confirmed))\b|局限|不足",
    "condition": r"\b(under (the )?(condition|assumption)|assum(e|ed|ing|ption)|only (when|if|for|in)|provided that|"
                 r"at (a )?(temperature|pressure|dose|concentration)|°C|\bMPa\b|\bkV\b|in (patients|subjects) with|"
                 r"inclusion criteria|exclusion criteria|restricted to)\b|前提|条件",
}
CUE_RE = {k: re.compile(v, re.I) for k, v in CUES.items()}
ABBR_RE = re.compile(r"((?:[A-Za-z][\w\-]*\s+){1,7}?[A-Za-z][\w\-]*)\s*\(([A-Z][A-Za-z0-9\-]{1,9}s?)\)")
NUM_RE = re.compile(r"(?<![\w.])[-−+]?\d+(?:[.,]\d+)*(?:\s?[×x]\s?10\^?[-−]?\d+)?")


def norm(s):
    """Normalisation used for quote matching: NFKC, unify quotes/dashes/minus, collapse whitespace, lower."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[‐-―−]", "-", s)
    s = re.sub(r"-\s*\n\s*", "", s)  # hyphenated line breaks
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def norm_num(tok):
    t = unicodedata.normalize("NFKC", tok).replace("−", "-").replace(",", "")
    t = t.lstrip("+")
    try:
        f = float(t)
        return ("%.6g" % f)
    except ValueError:
        return t


def numbers_in(s):
    out = []
    for m in NUM_RE.finditer(unicodedata.normalize("NFKC", s or "")):
        tok = m.group(0)
        if re.fullmatch(r"\d{4}", tok) and 1900 <= int(tok) <= 2100:
            out.append(norm_num(tok))
            continue
        out.append(norm_num(tok))
    return out


def sentences(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    parts = re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9(\[])|(?<=[。！？；])", text)
    out, buf = [], ""
    for p in parts:
        buf = (buf + " " + p).strip() if buf else p
        if re.search(r"\b(e\.g|i\.e|et al|Fig|Figs|Eq|vs|approx|ca|No|Ref)\.$", buf) or len(buf) < 25:
            continue
        out.append(buf)
        buf = ""
    if buf:
        out.append(buf)
    return out


ROLE_PRIORITY = ["abstract", "back_matter", "limitations", "conclusion", "discussion", "results", "introduction",
                 "methods"]
_MAJOR_ROLE = {}


def classify_role(title, prev_role=None):
    t = (title or "").strip().lower()
    if t.startswith("front matter"):
        return "front_matter"
    rules = dict(ROLE_RULES)
    m = re.match(r"^(\d+)(\.\d+)*\.?\s", t)
    hits = [r for r in ROLE_PRIORITY if re.search(rules[r], t, re.I)]
    if hits and "results" in hits and re.search(r"(method|material)", t) and not re.search(r"result", t):
        hits = ["methods"]
    role = None
    if hits and hits[0] == "methods" and prev_role in ("results", "discussion") and not re.match(
            r"^(\d+(\.\d+)*\.?\s+)?(materials?|methods?|methodology|experimental)", t):
        hits = [prev_role]
    if m and m.group(2) and m.group(1) in _MAJOR_ROLE and (not hits or hits[0] not in ("limitations", "conclusion")):
        role = _MAJOR_ROLE[m.group(1)]  # numbered subsection inherits its chapter's role
    elif hits:
        role = hits[0]
    role = role or prev_role or "body"
    if m and not m.group(2):
        _MAJOR_ROLE[m.group(1)] = role
    return role


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text_file(path):
    data = Path(path).read_bytes()
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def load_json(path):
    txt = read_text_file(path)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        rows = []
        for line in txt.splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows


def _first(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    return None


def _text_of(d):
    for k in TEXT_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            txt = v
            break
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            txt = "\n".join(v)
            break
    else:
        txt = None
    rows = d.get("rows") or d.get("cells")
    if isinstance(rows, list) and rows and all(isinstance(r, list) for r in rows):
        tab = "\n".join(" | ".join(str(c) for c in r) for r in rows)
        txt = (txt + "\n" + tab) if txt and tab not in txt else (txt or tab)
    return txt


def units_from_json(obj, src):
    """Walk any JSON; emit text units in document order. Section context is inherited from parent titles."""
    units, refs = [], []

    def walk(o, path, sec, in_refs):
        if isinstance(o, dict):
            txt = _text_of(o)
            if txt and (len(txt) > 30 or _first(o, ID_KEYS)) and not any(isinstance(o.get(k), list) and o.get(k)
                                                                         and isinstance(o.get(k)[0], dict) for k in o):
                uid = _first(o, ID_KEYS) or path
                kind = (_first(o, KIND_KEYS) or "paragraph").lower()
                u = {"id": uid, "text": txt.strip(), "kind": kind, "section": _first(o, SEC_KEYS) or sec,
                     "label": o.get("label") if isinstance(o.get("label"), str) else None, "src": src}
                pg = _first(o, PAGE_KEYS)
                if pg and str(pg).isdigit():
                    u["page"] = int(pg)
                (refs if in_refs or re.search(r"ref", kind) else units).append(u)
                return
            title = _first(o, TITLE_KEYS)
            has_children = any(isinstance(v, list) and v and isinstance(v[0], dict) for v in o.values())
            new_sec = title if (title and has_children and len(title) < 150) else sec
            for k, v in o.items():
                if k in ("source", "output_contract", "metadata", "meta", "license"):
                    continue
                if isinstance(v, (dict, list)):
                    walk(v, f"{k}" if not path else f"{path}.{k}", new_sec,
                         in_refs or bool(re.search(r"(reference|bibliograph|citation)", k, re.I)))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]", sec, in_refs)

    walk(obj, "", None, False)
    return units, refs


def _pdf_blocks_fitz(path):
    import fitz  # PyMuPDF
    doc = fitz.open(path)
    if doc.needs_pass and not doc.authenticate(""):
        raise PermissionError("PDF is encrypted (password required)")
    pages = []
    for pno, page in enumerate(doc, 1):
        W = page.rect.width
        H = page.rect.height
        d = page.get_text("dict")
        blocks = []
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                continue
            lines, sizes, bold = [], [], []
            for ln in b.get("lines", []):
                t = "".join(sp.get("text", "") for sp in ln.get("spans", []))
                if t.strip():
                    lines.append(t)
                for sp in ln.get("spans", []):
                    if sp.get("text", "").strip():
                        sizes.append(sp.get("size", 0))
                        bold.append(bool(sp.get("flags", 0) & 16) or "Bold" in sp.get("font", ""))
            if not lines:
                continue
            x0, y0, x1, y1 = b["bbox"]
            txt = re.sub(r"-\n(?=[a-z])", "", "\n".join(lines))
            blocks.append({"text": txt, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "W": W, "H": H,
                           "size": max(sizes) if sizes else 0, "bold": bool(bold) and all(bold)})
        pages.append(blocks)
    return pages


def _pdf_blocks_pdftotext(path):
    pages = []
    out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, timeout=40).stdout
    for ptxt in out.split("\f"):
        blocks = []
        for para in re.split(r"\n\s*\n", ptxt):
            t = re.sub(r"[ \t]{2,}", " ", para).strip()
            if t:
                blocks.append({"text": t, "x0": 0, "y0": len(blocks), "x1": 1, "y1": len(blocks) + 1, "W": 1, "H": 1,
                               "size": 0, "bold": False})
        pages.append(blocks)
    while pages and not pages[-1]:
        pages.pop()
    return pages


def _ocr_pages(path, max_pages=12, budget_s=40):
    import tempfile
    import time
    if not shutil.which("pdftoppm") or not shutil.which("tesseract"):
        return []
    t0, pages = time.time(), []
    with tempfile.TemporaryDirectory() as td:
        for p in range(1, max_pages + 1):
            if time.time() - t0 > budget_s:
                break
            base = os.path.join(td, f"pg{p}")
            r = subprocess.run(["pdftoppm", "-r", "150", "-gray", "-f", str(p), "-l", str(p), "-png", path, base],
                               capture_output=True, timeout=30)
            imgs = sorted(Path(td).glob(f"pg{p}*.png"))
            if r.returncode != 0 or not imgs:
                break
            txt = subprocess.run(["tesseract", str(imgs[0]), "-", "-l", "eng+chi_sim"], capture_output=True,
                                 text=True, timeout=40).stdout
            blocks = [{"text": t.strip(), "x0": 0, "y0": i, "x1": 1, "y1": i + 1, "W": 1, "H": 1, "size": 0,
                       "bold": False} for i, t in enumerate(re.split(r"\n\s*\n", txt)) if t.strip()]
            pages.append(blocks)
    return pages


def units_from_pdf(path, src, warnings):
    pages = None
    try:
        pages = _pdf_blocks_fitz(path)
    except PermissionError as e:
        warnings.append(f"{src}: {e}")
        return [], [], {"encrypted": True}
    except Exception as e:  # fitz missing or failed
        warnings.append(f"{src}: PyMuPDF unavailable/failed ({type(e).__name__}); using pdftotext")
    if pages is None and shutil.which("pdftotext"):
        try:
            pages = _pdf_blocks_pdftotext(path)
        except Exception as e:
            warnings.append(f"{src}: pdftotext failed ({e})")
    pages = pages or []
    info = {"pages": len(pages), "ocr": False}
    chars = sum(len(b["text"]) for p in pages for b in p)
    if pages and chars < 200 * len(pages) * 0.25 or not pages:
        warnings.append(f"{src}: little or no text layer ({chars} chars) - scanned PDF? trying OCR (first pages only)")
        ocr = _ocr_pages(path)
        if ocr:
            pages, info["ocr"] = ocr, True
            info["pages_ocr"] = len(ocr)
    # header/footer removal: short lines repeated on >= 3 pages (digits normalised)
    sig = {}
    for p in pages:
        for b in p:
            if len(b["text"]) < 120:
                k = re.sub(r"\d+", "#", b["text"].strip().lower())
                sig[k] = sig.get(k, 0) + 1
    rep = {k for k, c in sig.items() if c >= 3 and len(pages) >= 4}
    wsz = {}
    for p in pages:
        for b in p:
            if b["size"]:
                k = round(b["size"] * 2) / 2
                wsz[k] = wsz.get(k, 0) + len(b["text"])
    body = max(wsz, key=wsz.get) if wsz else 0
    units, refs, sec, in_refs = [], [], None, False
    front = any(re.match(r"^\s*(abstract|摘要|summary)\b", b["text"].strip(), re.I) for p in pages[:2] for b in p)
    if front:
        sec = "Front matter"
    for pno, blocks in enumerate(pages, 1):
        W = blocks[0]["W"] if blocks else 1
        two_col = sum(1 for b in blocks if (b["x1"] - b["x0"]) < 0.55 * W) > 0.6 * max(1, len(blocks)) and W > 1
        if two_col:
            blocks = sorted(blocks, key=lambda b: (0 if (b["x0"] + b["x1"]) / 2 < W / 2 or (b["x1"] - b["x0"]) > 0.6 * W
                                                  else 1, b["y0"]))
        n = 0
        for b in blocks:
            t = b["text"].strip()
            k = re.sub(r"\d+", "#", t.lower())
            if k in rep or re.fullmatch(r"[\d\s/of|]+", t) or len(t) < 2:
                continue
            flat = re.sub(r"\s+", " ", t)
            numbered = re.match(r"^(\d+(\.\d+){0,3}\.?|[IVX]{1,4}\.)\s+[A-Z\u4e00-\u9fff]", flat)
            alpha = sum(ch.isalpha() for ch in flat) / max(1, len(flat))
            is_head = (len(flat) < 110 and len(flat.split()) <= 14 and alpha > 0.6 and
                       not re.search(r"[\u00f0\u00de\u00bc\u00fe]", flat) and
                       ((HEADING_WORDS.match(flat) and len(flat) < 60) or
                        (numbered and (b["bold"] or (body and b["size"] >= body + 0.5)) and len(flat.split()) <= 12) or
                        (body and b["size"] >= body + 1.5 and not flat.endswith(".") and len(flat.split()) <= 12)))
            if is_head and re.match(r"^(fig(ure)?|table|tab\.)\s*\d", flat, re.I):
                is_head = False
            n += 1
            uid = f"p{pno}.{n}"
            if is_head and sec and re.search(dict(ROLE_RULES)["back_matter"], sec, re.I) and \
                    not re.search(dict(ROLE_RULES)["back_matter"], flat, re.I):
                is_head = False
            if is_head and front and not re.match(r"^\s*(abstract|摘要|summary)\b", flat, re.I) and pno <= 2 \
                    and not (HEADING_WORDS.match(flat) and len(flat) < 60):
                is_head = False
            if is_head and HEADING_WORDS.match(flat):
                front = False
            if is_head and re.match(r"^\s*(abstract|摘要|summary)\b", flat, re.I):
                front = False
            if is_head:
                sec = flat
                in_refs = bool(re.match(r"^\s*(\d+\.?\s*)?(references|bibliography|参考文献)\b", flat, re.I))
                units.append({"id": uid, "text": flat, "kind": "heading", "section": sec, "page": pno, "src": src})
                continue
            kind = "paragraph"
            if re.match(r"^(fig(ure)?\.?|table|tab\.)\s*\d", flat, re.I):
                kind = "caption"
            u = {"id": uid, "text": flat, "kind": kind, "section": sec, "page": pno, "src": src}
            (refs if in_refs else units).append(u)
    return units, refs, info


MARKERS = [
    # A passage label followed by one delimiter. Leave multi-column tables intact.
    re.compile(r"^([A-Za-z][\w.-]{0,39}\d[a-zA-Z]?)\s*\|\s*([^|]+)$"),
    re.compile(r"^\[([A-Za-z0-9][\w.:\-]{0,40})\]\s*(.*)$", re.S),
    re.compile(r"^<!--\s*([A-Za-z0-9][\w.:\-]{0,40})\s*-->\s*(.*)$", re.S),
    re.compile(r"^\*\*([A-Za-z0-9][\w.:\-]{0,40})\*\*[:.|\s]\s*(.*)$", re.S),
    re.compile(r"^((?:[A-Za-z]{1,6}[\-_.]?)?[A-Za-z]{0,3}[\-_.]?P\d{1,4}[a-z]?)\s*[:|\]\)]\s*(.*)$", re.S),
]
SUFFIX_MARK = re.compile(r"^(.*?)\s*\{#([A-Za-z0-9][\w.:\-]{0,40})\}\s*$", re.S)


def _marker(flat):
    m = SUFFIX_MARK.match(flat)
    if m:
        return m.group(2), m.group(1).strip()
    for rx in MARKERS:
        m = rx.match(flat)
        if m and m.group(2).strip():
            return m.group(1), m.group(2).strip()
    return None, flat


def units_from_text(path, src):
    txt = read_text_file(path)
    raw, sec, line_no = [], None, 1
    blocks, ln = [], 1
    for para in re.split(r"(\n\s*\n)", txt):
        if re.fullmatch(r"\n\s*\n", para):
            ln += para.count("\n")
            continue
        lines = para.split("\n")
        # a markdown heading glued to its text becomes its own unit (anchors then point at the text line)
        while len(lines) > 1 and re.match(r"^\s*#{1,6}\s+\S", lines[0]):
            blocks.append((ln, lines[0]))
            ln += 1
            lines = lines[1:]
        # Packed transcripts can label each line without a blank paragraph break.
        # Retain soft-wrapped prose with its preceding label.
        starts = [i for i, line in enumerate(lines) if _marker(line.strip())[0]]
        if len(starts) > 1 and starts[0] == 0 and not any(re.match(r"^\s*:?-+\s*\|", s) for s in lines):
            for first, end in zip(starts, starts[1:] + [len(lines)]):
                blocks.append((ln + first, "\n".join(lines[first:end])))
        else:
            blocks.append((ln, "\n".join(lines)))
        ln += len(lines) - 1
    for start, para in blocks:
        t = para.strip()
        if not t:
            continue
        flat = re.sub(r"\s+", " ", t)
        m = re.match(r"^#{1,6}\s+(.*)", flat)
        if m or (len(flat) < 90 and HEADING_WORDS.match(flat)):
            sec = m.group(1) if m else flat
            raw.append({"line": start, "text": sec, "kind": "heading", "section": sec})
            continue
        mid, body = _marker(flat)
        kind = "caption" if re.match(r"^(fig(ure)?\.?|table|tab\.)\s*\d", body, re.I) else "paragraph"
        if body.startswith("|") or body.count(" | ") >= 3:
            kind = "table"
        raw.append({"line": start, "text": body, "mid": mid, "full": flat, "kind": kind, "section": sec})
    paras = [r for r in raw if r["kind"] != "heading"]
    marked = [r for r in paras if r.get("mid")]
    use_marks = paras and len(marked) >= 0.5 * len(paras) and len({r["mid"] for r in marked}) == len(marked)
    units, seen = [], set()
    for r in raw:
        if r["kind"] == "heading":
            uid = f"L{r['line']}"
        elif use_marks and r.get("mid"):
            uid = r["mid"]
        else:
            uid = f"L{r['line']}"
            if not use_marks and r.get("mid"):
                r["text"] = r["full"]
        if uid in seen:
            uid = f"{uid}@L{r['line']}"
        seen.add(uid)
        units.append({"id": uid, "text": r["text"], "kind": r["kind"], "section": r["section"], "line": r["line"],
                      "src": src})
    return units, []


def units_from_docx(path, src):
    import zipfile
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    root = ET.fromstring(zipfile.ZipFile(path).read("word/document.xml"))
    units, sec, n = [], None, 0
    for p in root.iter(ns + "p"):
        t = "".join(x.text or "" for x in p.iter(ns + "t")).strip()
        if not t:
            continue
        n += 1
        st = p.find(f"{ns}pPr/{ns}pStyle")
        style = st.get(ns + "val") if st is not None else ""
        if re.match(r"(Heading|Title|\d)", style or "") or (len(t) < 90 and HEADING_WORDS.match(t)):
            sec = t
            units.append({"id": f"para{n}", "text": t, "kind": "heading", "section": sec, "src": src})
        else:
            units.append({"id": f"para{n}", "text": t, "kind": "paragraph", "section": sec, "src": src})
    return units, []


def map_pages(units, pdf_units):
    """Give material units a page number by locating a text snippet in the PDF units (best effort)."""
    pages = {}
    for u in pdf_units:
        pages.setdefault(u.get("page"), []).append(norm(u["text"]))
    page_txt = {p: " ".join(v) for p, v in pages.items()}
    hit = 0
    for u in units:
        t = norm(u["text"])
        for probe in (t[:60], t[len(t) // 2: len(t) // 2 + 50], t[-50:]):
            if len(probe) < 25:
                continue
            for p, pt in page_txt.items():
                if probe in pt:
                    u["page"] = p
                    hit += 1
                    break
            if "page" in u:
                break
    return hit


