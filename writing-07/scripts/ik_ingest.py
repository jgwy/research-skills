"""Source ingestion (JSON, PDF, DOCX, JATS, text) into a block index, anomaly scan and the init command.

Part of intro_kit (see intro_kit.py for the command-line interface). Stdlib only."""
import html
import json
import os
import re
import subprocess
import unicodedata
import zipfile

from ik_util import (PAGE_CHARS, Paths, VERSION, _DASHES, find_case_json, now_iso, read_text, split_sentences,
    which, write_json, write_text)
from ik_constraints import suggest_constraints
from ik_pages import source_pages
from ik_refs import build_refs, ref_table_lines


# ----------------------------------------------------------------------------------------------------------
# source indexing
# ----------------------------------------------------------------------------------------------------------

TEXT_KEYS = ("text", "content", "paragraph", "body", "value", "caption", "sentence", "markdown", "html", "table", "raw")
ID_KEYS = ("paragraph_id", "para_id", "block_id", "ref_id", "reference_id", "id", "pid", "source_id", "anchor", "uid", "key")
SEC_KEYS = ("section", "section_title", "heading", "header", "sec", "path", "title_path", "part")
PAGE_KEYS = ("page", "page_no", "page_number", "pages")
TYPE_KEYS = ("type", "kind", "block_type", "role", "category")


def _first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    return None


def _textify(v):
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        if all(isinstance(r, list) for r in v):
            return "\n".join(" | ".join(str(c) for c in r) for r in v)
        return "\n".join(_textify(x) for x in v)
    if isinstance(v, dict):
        return "; ".join("%s: %s" % (k, _textify(x)) for k, x in v.items())
    return "" if v is None else str(v)


def _blocks_from_json(obj, src, out, path="$", sec_hint=""):
    """Recursively find text blocks: lists of dicts with a text field, dicts of such dicts, lists of strings."""
    if isinstance(obj, list) and obj and all(isinstance(x, str) for x in obj) and sum(len(x) for x in obj) > 40:
        for i, x in enumerate(obj):
            if len(x.strip()) > 1:
                out.append({"id": None, "text": x.strip(), "section": sec_hint, "type": "", "page": None,
                            "file": src, "jpath": "%s[%d]" % (path, i)})
        return
    if isinstance(obj, dict) and obj and all(isinstance(v, dict) and _first(v, TEXT_KEYS) is not None for v in obj.values()):
        for k, x in obj.items():
            txt = _textify(_first(x, TEXT_KEYS))
            if txt.strip():
                sec = _first(x, SEC_KEYS)
                out.append({"id": str(_first(x, ID_KEYS) or k), "text": txt.strip(), "section": str(sec or sec_hint),
                            "type": str(_first(x, TYPE_KEYS) or ""), "page": _first(x, PAGE_KEYS), "file": src,
                            "jpath": "%s.%s" % (path, k)})
        return
    if isinstance(obj, list):
        looks = [x for x in obj if isinstance(x, dict) and _first(x, TEXT_KEYS) is not None]
        if looks and len(looks) >= max(1, len(obj) // 2):
            for i, x in enumerate(obj):
                if not isinstance(x, dict):
                    continue
                txt = _textify(_first(x, TEXT_KEYS))
                if not txt.strip():
                    continue
                bid = _first(x, ID_KEYS)
                sec = _first(x, SEC_KEYS)
                if isinstance(sec, list):
                    sec = " > ".join(map(str, sec))
                typ = _first(x, TYPE_KEYS)
                out.append({"id": str(bid) if bid is not None else None, "text": txt.strip(),
                            "section": str(sec) if sec else "", "type": str(typ) if typ else "",
                            "page": _first(x, PAGE_KEYS), "file": src, "jpath": "%s[%d]" % (path, i)})
            return
        for i, x in enumerate(obj):
            _blocks_from_json(x, src, out, "%s[%d]" % (path, i), sec_hint)
    elif isinstance(obj, dict):
        h = obj.get("heading") or obj.get("title") or obj.get("section")
        hint = h if isinstance(h, str) else sec_hint
        for k, v in obj.items():
            if isinstance(v, (list, dict)):
                _blocks_from_json(v, src, out, "%s.%s" % (path, k), hint)
            elif isinstance(v, str) and k.lower() in ("abstract", "full_text", "fulltext", "body_text") and len(v) > 200:
                for j, para in enumerate(re.split(r"\n\s*\n", v)):
                    if para.strip():
                        out.append({"id": None, "text": para.strip(), "section": k, "type": "paragraph",
                                    "page": None, "file": src, "jpath": "%s.%s#%d" % (path, k, j)})


def _string_leaves(obj, src, out, path="$"):
    """Last resort: every string leaf longer than 40 chars becomes a block with its JSON path."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            _string_leaves(v, src, out, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _string_leaves(v, src, out, "%s[%d]" % (path, i))
    elif isinstance(obj, str) and len(obj.strip()) > 40 and not re.match(r"^(https?://|[0-9a-f]{40,})", obj.strip()):
        out.append({"id": None, "text": obj.strip(), "section": path, "type": "json_string", "page": None,
                    "file": src, "jpath": path})


_SEC_WORDS = r"(abstract|introduction|background|related work|literature review|materials?|methods?|methodology|experimental|" \
             r"experiments?|results?|discussion|conclusions?|limitations|references|bibliography|acknowledg\w*|摘要|引言|" \
             r"前言|背景|方法|材料|实验|结果|讨论|结论|参考文献)"
_HEAD_RE = re.compile(r"^\s*(?:#{1,6}\s+.+|(?:\d+(?:\.\d+)*\.?|[IVX]+\.)\s+[A-Z\u4e00-\u9fff][^.!?\n]{0,80}|" + _SEC_WORDS + r"\s*:?)\s*$", re.I)


def is_heading(line):
    s = line.strip()
    return bool(s) and len(s) <= 90 and bool(_HEAD_RE.match(s)) and not re.match(r"^\s*(fig|table)", s, re.I)


def _paras_from_text(txt, src, kind, page=None):
    """Paragraphs of a text/Markdown file; heading lines set the section of the following paragraphs."""
    out = []
    section = ""
    for para in re.split(r"\n\s*\n", txt):
        para = para.strip()
        if len(para) < 2:
            continue
        lines = para.splitlines()
        while lines and is_heading(lines[0]) and (len(lines) > 1 or True):
            section = re.sub(r"^#+\s*", "", lines[0].strip())
            lines = lines[1:]
            if not lines:
                break
        body = "\n".join(lines).strip()
        if not body:
            continue
        out.append({"id": None, "text": body, "section": section, "type": kind, "page": page, "file": src})
    return out


def _pdf_from_pages(pages, src, notes):
    blocks = []
    total_chars = 0
    # repeated header/footer lines (appear on >= 3 pages, digits normalised) are dropped
    from collections import Counter
    def key(l):
        return re.sub(r"\d+", "#", l.strip())
    cnt = Counter()
    for ptxt in pages:
        cnt.update(set(key(l) for l in ptxt.splitlines() if l.strip()))
    rep = {k for k, v in cnt.items() if v >= 3 and len(pages) >= 4}
    section = ""
    for pno, ptxt in enumerate(pages, 1):
        lines = [l.rstrip() for l in ptxt.splitlines()]
        lines = [l for l in lines if not (l.strip() and key(l) in rep)]
        lens = sorted(len(l) for l in lines if len(l.strip()) > 20)
        med = lens[len(lens) // 2] if lens else 80
        paras, cur = [], []
        def flush():
            if cur:
                paras.append((section, " ".join(x.strip() for x in cur)))
                cur.clear()
        for i, l in enumerate(lines):
            st = l.strip()
            if not st:
                flush()
                continue
            heading = ((len(st) < 60 and not re.search(r"[.,;:]$", st) and st[:1].isupper() and len(st.split()) <= 8
                        and not cur and not re.match(r"^(table|fig)", st, re.I) and not re.search(r"\d{3,}", st))
                       or (is_heading(st) and len(st) < 70 and not cur))
            if heading:
                flush()
                section = st
                continue
            cur.append(st)
            if re.search(r"[.!?:)\]]$", st) and len(st) < 0.8 * med:
                flush()
        flush()
        merged = []
        for sec, para in paras:  # runs of short fragments (table cells) become one table-ish block
            if merged and len(para) < 40 and (len(merged[-1][1]) < 40 or merged[-1][2]):
                merged[-1] = (merged[-1][0], merged[-1][1] + " | " + para, True)
            else:
                merged.append((sec, para, False))
        for sec, para, frag in merged:
            para = re.sub(r"(\w)- (\w)", r"\1-\2", para)
            if len(para) < 2:
                continue
            total_chars += len(para)
            blocks.append({"id": None, "text": para, "section": sec, "type": "pdf_paragraph", "page": pno, "file": src})
    return blocks


def _pdf_blocks(path, src, notes):
    blocks = []
    tool = which("pdftotext")
    pages = None
    if tool:
        try:
            r = subprocess.run([tool, "-enc", "UTF-8", path, "-"], capture_output=True, timeout=120)
            txt = r.stdout.decode("utf-8", "replace")
            pages = txt.split("\f")
        except Exception as exc:  # noqa
            notes.append("pdftotext failed on %s: %s" % (src, exc))
    if pages is None:
        try:
            import fitz  # type: ignore
            doc = fitz.open(path)
            pages = [pg.get_text() for pg in doc]
        except Exception:
            try:
                from pypdf import PdfReader  # type: ignore
                pages = [pg.extract_text() or "" for pg in PdfReader(path).pages]
            except Exception as exc:
                notes.append("no PDF text extractor worked for %s (%s); OCR or manual reading needed" % (src, exc))
                return []
    blocks = _pdf_from_pages(pages, src, notes)
    total_chars = sum(len(b["text"]) for b in blocks)
    if total_chars < 200 * max(1, len(pages)) // 4:
        ocr = None if _ocr_depth else _ocr_pages(path, len(pages), notes)
        if ocr:
            notes.append("PDF %s has no text layer: OCR (tesseract) used on %d pages; OCR text may contain errors, "
                         "quotes are verified against the OCR text" % (src, len(ocr)))
            return _pdf_from_pages(ocr, src, notes)
        notes.append("PDF %s has little extractable text (%d chars / %d pages): likely scanned; OCR needed" %
                     (src, total_chars, len(pages)))
    return blocks


_ocr_depth = False


def _ocr_pages(path, npages, notes, max_pages=12, budget_s=150):
    """OCR a scanned PDF with pdftoppm + tesseract when both exist. Returns a list of page texts or None."""
    import tempfile
    import time
    ppm, tes = which("pdftoppm"), which("tesseract")
    if not (ppm and tes):
        notes.append("OCR unavailable (pdftoppm/tesseract missing)")
        return None
    try:
        langs = subprocess.run([tes, "--list-langs"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        langs = ""
    lang = "eng+chi_sim" if "chi_sim" in langs else "eng"
    t0 = time.time()
    out = []
    d = tempfile.mkdtemp(prefix="ikocr_")
    for i in range(1, min(npages, max_pages) + 1):
        if time.time() - t0 > budget_s:
            notes.append("OCR stopped at page %d (time budget)" % i)
            break
        try:
            base = os.path.join(d, "p%d" % i)
            subprocess.run([ppm, "-r", "200", "-gray", "-f", str(i), "-l", str(i), "-png", "-singlefile", path, base],
                           capture_output=True, timeout=60)
            r = subprocess.run([tes, base + ".png", "-", "-l", lang], capture_output=True, timeout=90)
            out.append(r.stdout.decode("utf-8", "replace"))
        except Exception as exc:
            notes.append("OCR failed on page %d: %s" % (i, str(exc)[:60]))
    if npages > max_pages:
        notes.append("OCR covered the first %d of %d pages" % (max_pages, npages))
    return out if sum(len(x.strip()) for x in out) > 200 else None


def _docx_blocks(path, src, notes):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception as exc:
        notes.append("cannot read DOCX %s: %s" % (src, exc))
        return []
    out = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))
        t = html.unescape(t).strip()
        if t:
            out.append({"id": None, "text": t, "section": "", "type": "docx_paragraph", "page": None, "file": src})
    return out


def _jats_blocks(path, src, notes):
    txt = read_text(path)
    out = []
    sec = ""
    for m in re.finditer(r"<title>(.*?)</title>|<p[ >](.*?)</p>", txt, flags=re.S):
        if m.group(1) is not None:
            sec = re.sub(r"<[^>]+>", "", m.group(1)).strip()
            continue
        t = re.sub(r"<[^>]+>", "", m.group(2))
        t = html.unescape(re.sub(r"\s+", " ", t)).strip()
        if t:
            out.append({"id": None, "text": t, "section": sec, "type": "xml_paragraph", "page": None, "file": src})
    return out


TEXT_EXT = {".txt", ".md", ".markdown", ".rst", ".tex", ".bib", ".ris", ".enw", ".csv", ".tsv", ".html", ".htm"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp", ".webp", ".svg"}


def build_index(p, case, case_path, notes):
    blocks, artifacts, skipped = [], [], []
    for root, dirs, files in os.walk(p.input):
        dirs.sort()
        for f in sorted(files):
            full = os.path.join(root, f)
            rel = os.path.relpath(full, p.input)
            if os.path.abspath(full) == os.path.abspath(case_path or ""):
                continue
            if f.lower() in ("task.md", "instruction.md", "instructions.md") and root == p.input:
                skipped.append({"file": rel, "reason": "task statement, not source material", "bytes": os.path.getsize(full)})
                continue
            ext = os.path.splitext(f)[1].lower()
            size = os.path.getsize(full)
            try:
                if ext == ".json":
                    obj = json.loads(read_text(full))
                    got = []
                    _blocks_from_json(obj, rel, got)
                    if not got:
                        _string_leaves(obj, rel, got)
                    if got:
                        blocks.extend(got)
                    else:
                        artifacts.append({"file": rel, "kind": "json (no text blocks found)", "bytes": size})
                elif ext == ".jsonl":
                    got = []
                    rows = [json.loads(l) for l in read_text(full).splitlines() if l.strip()]
                    _blocks_from_json(rows, rel, got)
                    blocks.extend(got)
                elif ext == ".pdf":
                    blocks.extend(_pdf_blocks(full, rel, notes))
                    artifacts.append({"file": rel, "kind": "pdf", "bytes": size})
                elif ext == ".docx":
                    blocks.extend(_docx_blocks(full, rel, notes))
                elif ext in (".xml", ".nxml"):
                    blocks.extend(_jats_blocks(full, rel, notes))
                elif ext in TEXT_EXT:
                    kind = "table" if ext in (".csv", ".tsv") else "text_paragraph"
                    txt = read_text(full)
                    if kind == "table":
                        blocks.append({"id": None, "text": txt.strip()[:20000], "section": rel, "type": "table",
                                       "page": None, "file": rel})
                    else:
                        blocks.extend(_paras_from_text(txt, rel, kind))
                elif ext in IMG_EXT:
                    artifacts.append({"file": rel, "kind": "image", "bytes": size})
                else:
                    skipped.append({"file": rel, "reason": "unsupported format %s" % (ext or "(none)"), "bytes": size})
            except Exception as exc:
                skipped.append({"file": rel, "reason": "read error: %s" % exc, "bytes": size})
    # text embedded in case.json itself (drafts, abstracts, material lists)
    if isinstance(case, dict):
        got = []
        for k, v in case.items():
            if k in ("output_contract", "task_instruction"):
                continue
            if isinstance(v, (list, dict)):
                _blocks_from_json(v, "case.json", got, "$." + k)
        blocks.extend(got)
    # assign ids where missing; keep given ids; make ids unique
    seen = {}
    counters = {}
    for b in blocks:
        if not b.get("id"):
            stem = re.sub(r"[^A-Za-z0-9]+", "", os.path.splitext(os.path.basename(b["file"]))[0])[:12] or "SRC"
            key = stem
            counters[key] = counters.get(key, 0) + 1
            b["id"] = "%s-%s%03d" % (stem, ("p%s-" % b["page"]) if b.get("page") else "B", counters[key])
        if b["id"] in seen:
            seen[b["id"]] += 1
            b["id"] = "%s#%d" % (b["id"], seen[b["id"]])
        else:
            seen[b["id"]] = 0
        b["chars"] = len(b["text"])
    return blocks, artifacts, skipped


def source_anomalies(blocks):
    """Deterministic sanity checks on reported statistics in the material (not on the writer's text)."""
    out = []
    for b in blocks:
        t = unicodedata.normalize("NFKC", b["text"]).translate(_DASHES)
        for m in re.finditer(r"\b[pP]\s*(?:-value)?\s*([=<>\u2264\u2265])\s*(\d*\.?\d+)", t):
            v = float(m.group(2))
            ctx = t[max(0, m.start() - 60): m.end() + 20].replace("\n", " ")
            if v > 1:
                out.append({"block": b["id"], "issue": "impossible p-value (> 1): %s" % m.group(0),
                            "context": ctx, "hint": "t and p may be swapped; compare with tables"})
            elif m.group(1) in "<" and v == 0:
                out.append({"block": b["id"], "issue": "p < 0 / p < 0.00 reported: %s" % m.group(0), "context": ctx,
                            "hint": "report as printed and flag (likely p < 0.001)"})
        for m in re.finditer(r"(?:\u03c7\s*2|\u03c7\u00b2|X2|x2|chi-?square[d]?)\s*=\s*(-\d*\.?\d+)", t):
            out.append({"block": b["id"], "issue": "negative chi-square: %s" % m.group(0),
                        "context": t[max(0, m.start() - 60): m.end() + 20], "hint": "a chi-square cannot be negative"})
        for m in re.finditer(r"\bt\s*=\s*(-?\d*\.?\d+)\s*[,;]\s*[pP]\s*=\s*(\d*\.?\d+)", t):
            tv, pv = abs(float(m.group(1))), float(m.group(2))
            if pv <= 1:
                import math
                pc = math.erfc(tv / math.sqrt(2))  # two-sided, large-df normal approximation
                if abs(pc - pv) > 0.1 and (pc > 1.5 * pv or pv > 1.5 * pc):
                    out.append({"block": b["id"], "issue": "t and p disagree: %s (two-sided p for |t|=%.2f is about %.2f)" % (m.group(0), tv, pc),
                                "context": t[max(0, m.start() - 60): m.end() + 20], "hint": "values may be swapped or mistyped; check tables"})
        for m in re.finditer(r"\b(?:r|rho|R)\s*=\s*(-?\d*\.\d+)", t):
            if abs(float(m.group(1))) > 1:
                out.append({"block": b["id"], "issue": "correlation outside [-1, 1]: %s" % m.group(0),
                            "context": t[max(0, m.start() - 60): m.end() + 20]})
    return out[:30]


def classify_block(b):
    """Heuristic source-role hint shown to the writer (the writer decides)."""
    sec = (b.get("section") or "").lower()
    t = b["text"]
    tl = t.lower()
    if b.get("type") == "table" or re.match(r"^\s*table\s*\d", tl) or t.count("|") > 6:
        return "table"
    if re.match(r"^\s*(fig\.?|figure)\s*\d", tl):
        return "figure_caption"
    if any(k in sec for k in ("reference", "bibliograph", "参考文献")) or re.search(r"\.(references|refs|bibliography)\[", b.get("jpath") or "") \
            or re.search(r"-R\d{2,3}$", str(b.get("id") or "")):
        return "reference_entry"
    kind = str(b.get("type") or "").lower()
    if kind in ("table",):
        return "table"
    if kind in ("figure", "figure_caption", "caption"):
        return "figure_caption"
    if any(k in sec for k in ("method", "material", "experimental", "procedure", "方法", "材料")):
        return "methods"
    if any(k in sec for k in ("result", "结果")):
        return "results"
    if any(k in sec for k in ("discussion", "conclusion", "讨论", "结论")):
        return "discussion"
    if any(k in sec for k in ("introduction", "background", "引言", "背景")):
        return "introduction"
    if "abstract" in sec or "摘要" in sec:
        return "abstract"
    return b.get("type") or "text"


CIT_RE = re.compile(r"\[(\d+(?:\s*[-,–]\s*\d+)*)\]|\(([A-Z][A-Za-z\-]+(?: et al\.)?,? (?:19|20)\d\d[a-z]?)\)")


# ----------------------------------------------------------------------------------------------------------
# init
# ----------------------------------------------------------------------------------------------------------


def cmd_init(a):
    p = Paths(a)
    os.makedirs(p.ev, exist_ok=True)
    os.makedirs(p.out, exist_ok=True)
    notes = []
    case_path = find_case_json(p)
    case = {}
    if case_path:
        try:
            case = json.loads(read_text(case_path))
        except Exception as exc:
            notes.append("case.json unreadable: %s" % exc)
    else:
        notes.append("no case.json under %s" % p.input)
    if not isinstance(case, dict):
        notes.append("case.json is not a JSON object; treated as material")
        case = {"_raw_case": case}
    case_id = case.get("case_id")
    contract = case.get("output_contract")
    if isinstance(contract, list):
        contract = {str(k): "" for k in contract}
    elif isinstance(contract, str):
        contract = {k.strip(): "" for k in re.split(r"[,;\s]+", contract) if k.strip()}
    elif not isinstance(contract, dict):
        contract = {}
    keys = list(contract.keys()) or ["case_id", "deliverable", "preserved_facts", "evidence_map", "change_log"]
    if "case_id" not in keys:
        keys.insert(0, "case_id")

    blocks, artifacts, skipped = build_index(p, case, case_path, notes)
    for b in blocks:
        b["role_hint"] = classify_block(b)
        b["has_inline_citation"] = bool(CIT_RE.search(b["text"]))
    with open(p.index, "w", encoding="utf-8") as fh:
        for b in blocks:
            fh.write(json.dumps(b, ensure_ascii=False) + "\n")

    refs, contexts = build_refs(p, blocks)
    with open(p.index, "w", encoding="utf-8") as fh:  # roles may have changed (reference list found in text)
        for b in blocks:
            fh.write(json.dumps(b, ensure_ascii=False) + "\n")

    # sources.md: the full text the writer reads (one block per line group)
    lines = ["# Source blocks (cite by id; quote verbatim)", ""]
    lastfile = None
    for b in blocks:
        if b["file"] != lastfile:
            lines += ["", "## FILE %s" % b["file"], ""]
            lastfile = b["file"]
        loc = []
        if b.get("section"):
            loc.append("sec=%s" % b["section"])
        if b.get("page"):
            loc.append("page=%s" % b["page"])
        loc.append("role=%s" % b["role_hint"])
        if b["has_inline_citation"]:
            loc.append("CITES-OTHERS")
        lines.append("[%s] (%s) %s" % (b["id"], ", ".join(loc), b["text"]))
    write_text(p.sources_md, "\n".join(lines) + "\n")

    # brief
    src = case.get("source") if isinstance(case.get("source"), dict) else {}
    ti = case.get("task_instruction", "")
    lang = "zh" if re.search(r"[一-鿿]", ti or "") else "en"
    organizer = {k: v for k, v in case.items() if k.startswith("organizer") or k in ("constraints", "requirements", "workorder")}
    other = {k: v for k, v in case.items() if k not in ("output_contract", "task_instruction", "source") and k not in organizer}
    total_chars = sum(b["chars"] for b in blocks)
    roles = {}
    for b in blocks:
        roles[b["role_hint"]] = roles.get(b["role_hint"], 0) + 1
    br = ["# Case brief (generated by intro_kit init %s)" % VERSION, "",
          "- case_id: %s" % case_id,
          "- instruction language: %s (write the manuscript in this language unless told otherwise)" % lang,
          "- output_contract keys: %s" % ", ".join(keys),
          "- source metadata (from case.json, NOT verified online): %s" % json.dumps(src, ensure_ascii=False),
          "- indexed blocks: %d (%d chars) from %d files; roles: %s" % (
              len(blocks), total_chars, len({b['file'] for b in blocks}), json.dumps(roles, ensure_ascii=False)),
          "- non-text artifacts: %s" % (json.dumps(artifacts, ensure_ascii=False) if artifacts else "none"),
          "- skipped files: %s" % (json.dumps(skipped, ensure_ascii=False) if skipped else "none"),
          "- extraction notes: %s" % ("; ".join(notes) if notes else "none"), "",
          "## task_instruction", "", ti or "(missing)", "",
          "## output_contract", "", json.dumps(contract, ensure_ascii=False, indent=1), ""]
    if organizer:
        br += ["## organizer block(s) (binding constraints: sections, length, scope, limits)", "",
               json.dumps(organizer, ensure_ascii=False, indent=1), ""]
    if other:
        br += ["## other case fields", "", json.dumps(other, ensure_ascii=False, indent=1)[:6000], ""]
    # drafts supplied for audit: split into units D1..Dn
    drafts = []
    for k, v in (case.items() if isinstance(case, dict) else []):
        if k in ("task_instruction",) or not isinstance(v, str):
            continue
        if "draft" in k.lower() or "manuscript" in k.lower() or "paragraph" in k.lower() or len(v) > 300:
            drafts.append((k, v))
    for b in blocks:
        if any(k in b["file"].lower() for k in ("draft", "manuscript", "note", "outline", "contribution")):
            drafts.append((b["file"] + ":" + b["id"], b["text"]))
    flags = " ".join(map(str, case.get("adaptation_flags") or [])) + " " + json.dumps(case.get("sources") or case.get("source") or "", ensure_ascii=False)
    n_body = sum(1 for b in blocks if b["role_hint"] not in ("abstract", "reference_entry", "metadata"))
    if re.search(r"abstract[_ ]?only|仅有?摘要|仅提供摘要", flags + " " + (case.get("task_instruction") or ""), re.I) or (blocks and n_body == 0):
        br += ["## ABSTRACT-ONLY MATERIAL (at least one source): claims resting only on abstract blocks get strength <= C; "
               "say in the manuscript that the full text was unavailable; check abstract numbers for internal "
               "consistency (e.g. impossible p or t values) and list them for human confirmation.", ""]
    if drafts:
        units = []
        for k, v in drafts:
            for _, sent in split_sentences(v):
                units.append("D%d [%s] %s" % (len(units) + 1, k, sent))
        write_text(os.path.join(p.ev, "draft_units.md"), "\n".join(units) + "\n")
        br += ["## supplied draft/notes detected (%d units in %s): reuse what the material supports, correct what it does "
               "not (record each correction in meta.json change_log), never copy unsupported claims" % (len(units), os.path.join(p.ev, "draft_units.md")), ""] + units[:40] + [""]
    anomalies = source_anomalies(blocks)
    write_json(os.path.join(p.ev, "source_anomalies.json"), anomalies)
    if anomalies:
        br += ["## SOURCE ANOMALIES (machine-detected in the material; verify, cite both places, list for human "
               "confirmation, never quote them as findings)", ""]
        br += ["- [%s] %s | ...%s... | %s" % (x["block"], x["issue"], x["context"], x.get("hint", "")) for x in anomalies] + [""]
    # what the intro writer needs: citation map summary, own-result blocks, figure/table labels
    own = [b for b in blocks if b["role_hint"] in ("results", "abstract", "table", "figure_caption", "discussion")]
    labels = []
    for b in blocks:
        m = re.match(r"^\s*((?:Fig(?:ure)?\.?|Table|图|表)\s*\d+[A-Za-z]?)", b["text"], re.I)
        if m and b["role_hint"] in ("table", "figure_caption"):
            labels.append("%s=%s" % (m.group(1), b["id"]))
    intro_ids = [b["id"] for b in blocks if b["role_hint"] == "introduction"]
    n_ctx_refs = sum(1 for r in refs.values() if r.get("n_contexts"))
    from ik_refs import load_audit
    n_audit = len([x for x in load_audit(p) if "title-only" not in x["issue"]])
    br += ["## citation map (intro_kit refs / ctx N)", "",
           "- reference list entries: %d; cited in the text: %d; title-only (never cited in text): %d" % (
               len(refs), n_ctx_refs, len(refs) - n_ctx_refs),
           "- citing sentences found: %d (in %d blocks); reference-audit findings: %d (shown by refs)" % (
               len(contexts), len({c['block'] for c in contexts}), n_audit),
           "- introduction blocks in the material: %s" % (", ".join(intro_ids) or "NONE (introduction missing: build it from methods/results/discussion and the reference list)"),
           "- own-result blocks (abstract/results/discussion/figures/tables) for contributions: %d; labels: %s" % (len(own), "; ".join(labels) or "none"),
           ""]
    if not refs:
        br += ["## NO REFERENCE LIST FOUND: never invent references; cite only what the material contains, attribute "
               "statements to the source paper, list the missing bibliography under human_confirmation.", ""]
    cons = suggest_constraints(case if isinstance(case, dict) else {})
    write_json(os.path.join(p.ev, "constraints_suggested.json"), cons)
    br += ["## machine-checkable constraints found (build checks them; override via ledger.constraints)", ""]
    br += ["- %s" % json.dumps(c, ensure_ascii=False) for c in cons] + [""]
    write_text(p.brief, "\n".join(br))
    write_json(p.meta, {"case_id": case_id, "case_path": case_path, "contract_keys": keys, "contract": contract,
                        "source": src, "lang": lang, "n_blocks": len(blocks), "artifacts": artifacts,
                        "skipped": skipped, "notes": notes, "kit_version": VERSION, "init_at": now_iso()})

    # skeleton result.json (honest, early)
    if not os.path.exists(p.result) or a.force:
        res = {k: None for k in keys}
        res["case_id"] = case_id
        res.update({
            "deliverable": {"status": "not_started", "note": "skeleton written by intro_kit init; replaced by build"},
            "preserved_facts": [], "evidence_map": [],
            "change_log": {"actions": [{"step": "init", "detail": "indexed %d source blocks" % len(blocks)}],
                           "human_confirmation": [], "gaps": notes[:], "unresolved": ["deliverable not yet written"]},
        })
        for k in keys:
            if res.get(k) is None:
                res[k] = {"status": "pending", "note": "filled by build"}
        res["status"] = "in_progress"
        res["generated_by"] = "intro-related-work skill %s (init skeleton)" % VERSION
        write_json(p.result, res)

    btxt = open(p.brief, encoding="utf-8").read()
    print(btxt[:5500] + ("\n... (brief truncated; full text: cat %s)" % p.brief if len(btxt) > 5500 else ""))
    npages = len(source_pages(p)[0])
    print("\nWROTE %s (%d blocks, %d pages for show), %s, refs %s (%d refs), skeleton %s" % (
        p.sources_md, len(blocks), npages, p.brief, p.refs, len(refs), p.result))
    print("NEXT: python3 $KIT refs   (then show 1..%d, ctx N ...)" % npages)
    kitp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "intro_kit.py")  # the CLI entry point
    if npages <= 8:
        print("READ THE SOURCES: python3 %s show 1 ... show %d  (%d pages of <= %d chars; tool output above 8192 chars "
              "is cut, so do not cat sources.md whole)" % (kitp, npages, npages, PAGE_CHARS))
    else:
        import math
        op = max(1, math.ceil(sum(min(len(b["text"]), 110) + 50 for b in blocks if b.get("role_hint") != "reference_entry") / PAGE_CHARS))
        print("LONG MATERIAL (%d show pages): do NOT read it all. Run python3 %s outline 1 ... outline %d (one line per "
              "block), then `get ID ID ...` for the abstracts, methods (design, n, statistics), results, tables and "
              "limitations you need (<= 7000 chars per call); `find \"term\"` searches." % (npages, kitp, op))
    print("[t+0s] clock started at init; budget 900 s")
    if not blocks:
        print("WARNING: no text could be indexed. Record this as a material gap; do not invent content.")
