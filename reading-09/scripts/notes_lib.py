#!/usr/bin/env python3
"""notes_lib: shape-tolerant material loading, section mapping and cue extraction for paper notes.

Stdlib only; PyMuPDF (fitz) is used when present, else poppler `pdftotext`, else OCR (tesseract) for scans.
Every text unit gets a stable anchor id:
  - material JSON: its own paragraph id (paragraph_id / pid / id ...); else "<list key>[i]"
  - PDF: "p<page>.<n>" (page number 1-based, n = block order on that page after header/footer removal)
  - plain text / markdown: "L<line>" of the paragraph's first line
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
            if is_head and front and not re.match(r"^\s*(abstract|摘要|summary)\b", flat, re.I) and pno <= 2:
                is_head = False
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


def units_from_text(path, src):
    txt = read_text_file(path)
    units, sec, line_no = [], None, 1
    for para in re.split(r"\n\s*\n", txt):
        t = para.strip()
        start = line_no
        line_no += para.count("\n") + 2
        if not t:
            continue
        flat = re.sub(r"\s+", " ", t)
        m = re.match(r"^#{1,6}\s+(.*)", flat)
        if m or (len(flat) < 90 and HEADING_WORDS.match(flat)):
            sec = m.group(1) if m else flat
            units.append({"id": f"L{start}", "text": sec, "kind": "heading", "section": sec, "src": src})
            continue
        units.append({"id": f"L{start}", "text": flat, "kind": "paragraph", "section": sec, "src": src})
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


def build_sections(units):
    """Contiguous runs of the same section label -> section list in paper order, with roles."""
    secs, prev_role = [], None
    _MAJOR_ROLE.clear()
    labelled = sum(1 for u in units if u.get("section")) >= 0.5 * max(1, len(units))
    for i, u in enumerate(units):
        u["idx"] = i
        label = u.get("section") if labelled else None
        if not labelled:
            k = (u.get("kind") or "").lower()
            if i == 0 and (k.startswith("abstract") or len(units) > 5):
                label = "Abstract" if k.startswith("abstract") else None
        if u.get("kind") == "heading":
            label = u["text"]
        if not secs or (label is not None and label != secs[-1]["title"]) or (secs[-1]["title"] is None and label):
            role = classify_role(label, prev_role) if label else (prev_role or "body")
            secs.append({"title": label, "role": role, "ids": [], "chars": 0,
                         "source": (u.get("section_src") or "label") if label else "none"})
            prev_role = role
        secs[-1]["ids"].append(u["id"])
        secs[-1]["chars"] += len(u["text"])
        u["sec_n"] = len(secs)
    if not labelled:
        _infer_unlabelled(units, secs)
    for n, s in enumerate(secs, 1):
        s["sec_id"] = f"S{n:02d}"
        s["first"], s["last"] = s["ids"][0], s["ids"][-1]
        pages = sorted({u["page"] for u in units if u["id"] in set(s["ids"]) and u.get("page")})
        s["pages"] = f"{pages[0]}-{pages[-1]}" if pages and pages[0] != pages[-1] else (str(pages[0]) if pages else "")
    return secs


def _infer_unlabelled(units, secs):
    """No section labels at all: segment by cue-based role of each unit with smoothing (marked 'inferred')."""
    if len(secs) > 1 or not units:
        return
    roles = []
    n = len(units)
    for i, u in enumerate(units):
        t = u["text"].lower()
        k = (u.get("kind") or "").lower()
        if i == 0 and (k.startswith("abstract") or re.match(r"^(abstract|background:|objective)", t)):
            roles.append("abstract"); continue
        sc = {"introduction": 0.0, "methods": 0.0, "results": 0.0, "discussion": 0.0}
        pos = i / n
        sc["introduction"] += 2.0 * (pos < 0.2) + len(re.findall(r"\[\d+(?:[,–-]\d+)*\]|\(\w+ et al\.?,? \d{4}\)", t)) * 0.4
        sc["methods"] += len(CUE_RE["method"].findall(t)) + len(CUE_RE["data"].findall(t)) * 0.7 + 1.0 * (0.15 < pos < 0.55)
        sc["results"] += len(CUE_RE["result"].findall(t)) * 0.8 + 1.0 * (0.4 < pos < 0.8) + \
            1.2 * bool(re.search(r"\b(fig(ure)?\.?|table)\s*\d", t))
        sc["discussion"] += len(CUE_RE["conclusion"].findall(t)) + len(CUE_RE["limitation"].findall(t)) + \
            2.0 * (pos > 0.7) + 0.5 * len(re.findall(r"\b(previous|consistent with|in line with|compared with)\b", t))
        roles.append(max(sc, key=sc.get))
    # monotone smoothing: sections in a paper rarely go back; take running mode in a window
    order = ["abstract", "introduction", "methods", "results", "discussion"]
    sm, cur = [], 0
    for i, r in enumerate(roles):
        win = roles[i:i + 4]
        best = max(set(win), key=win.count)
        oi = order.index(best)
        if oi > cur and win.count(best) >= 2:
            cur = oi
        if r == "abstract" and i == 0:
            cur = 0
        elif cur == 0:
            cur = 1
        sm.append(order[cur])
    tail = None  # closing blocks: a paragraph opening with a conclusion / limitation cue starts that block
    for i, u in enumerate(units):
        if i < 0.6 * n:
            continue
        t = u["text"].strip().lower()
        if re.match(r"^(in conclusion|to conclude|in summary|conclusions?\b|overall, (this|our|the) (study|findings))", t):
            tail = "conclusion"
        elif re.match(r"^(several |some |this study has |the (present|current) study has |our study has |"
                      r"there are (several|some) )?(limitations?|strengths and limitations)\b", t) or \
                re.match(r"^(this|the present|our) study (has|had) (several|some|a few|certain)? ?limitations", t):
            tail = "limitations"
        if tail:
            sm[i] = tail
    secs.clear()
    for u, r in zip(units, sm):
        if not secs or secs[-1]["role"] != r:
            secs.append({"title": f"[inferred] {r}", "role": r, "ids": [], "chars": 0, "source": "inferred"})
        secs[-1]["ids"].append(u["id"])
        secs[-1]["chars"] += len(u["text"])
        u["sec_n"] = len(secs)


def cue_hits(units, per_cue=8):
    out = {k: [] for k in CUES}
    for u in units:
        if u.get("kind") in ("heading",):
            continue
        for s in sentences(u["text"]):
            if len(s) > 600:
                s = s[:600]
            for k, rx in CUE_RE.items():
                if rx.search(s):
                    out[k].append((u["id"], s))
    for k in out:  # keep the strongest: more numbers / earlier for aim
        v = out[k]
        if k in ("result", "data"):
            v.sort(key=lambda x: -len(numbers_in(x[1])))
        out[k] = v[:per_cue]
    return out


def abbreviations(units):
    found = {}
    for u in units:
        for m in ABBR_RE.finditer(u["text"]):
            long, ab = m.group(1).strip(), m.group(2)
            core = ab.rstrip("s")
            words = long.split()
            initials = "".join(w[0] for w in words).upper()
            # trim the long form to the words whose initials spell the abbreviation
            for j in range(len(words)):
                ini = "".join(w[0] for w in words[j:]).upper()
                if ini.startswith(core[0].upper()) and len(words) - j <= len(core) + 2:
                    long = " ".join(words[j:])
                    break
            if core[0].upper() not in initials:
                continue
            found.setdefault(core, {"abbr": core, "long": long, "first_id": u["id"], "count": 0})
    alltext = " ".join(u["text"] for u in units)
    for k, v in found.items():
        v["count"] = len(re.findall(r"\b%s\b" % re.escape(k), alltext))
    return sorted(found.values(), key=lambda x: -x["count"])
