#!/usr/bin/env python3
"""btio: find the text to translate in a case and return ordered source blocks with locators.

Order of preference:
1. material.json-style paragraphs with ids (organizer cases: C01-P003 ...), via caseio.normalize_material;
2. document files under the input dir: PDF (PyMuPDF blocks -> pdftotext -> OCR), DOCX (stdlib XML), HTML/XML,
   TXT/MD/TEX;
3. long text fields inside case.json (source_text, text, content ...).
Also detects a supplied glossary (file or field) and a supplied draft translation (post-edit mode).
Every fallback is recorded in `notes` so the run can report it honestly.
"""
import csv
import io
import json
import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path

import caseio
from btcore import detect_lang

GLOSSARY_NAME_RE = re.compile(r"(gloss|term|术语|词表)", re.I)
DRAFT_NAME_RE = re.compile(r"(draft|translation|translated|译文|初译|译稿)", re.I)
SKIP_JSON_RE = re.compile(r"(anchor|organizer|manifest|case)", re.I)


def _blocks_from_paragraphs(paras, source_file):
    out = []
    for p in paras:
        t = p.get("text")
        if not isinstance(t, str) or not t.strip():
            continue
        out.append({"pid": str(p["pid"]), "text": t.strip(), "section": p.get("section"), "kind": p.get("kind"),
                    "page": p.get("page"), "file": p.get("file") or source_file})
    return out


# ---------------------------------------------------------------- PDF

def pdf_blocks(path, notes):
    path = str(path)
    blocks = []
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        for pno, page in enumerate(doc, 1):
            w = page.rect.width
            raw = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
            # two-column reading order: full-width blocks keep y order; column blocks left then right
            def key(b):
                x0, y0, x1 = b[0], b[1], b[2]
                col = 0 if x1 <= w * 0.55 else (1 if x0 >= w * 0.45 else -1)
                return (0 if col == -1 else col, y0) if _two_col(raw, w) else (0, y0)
            for b in sorted(raw, key=key):
                t = re.sub(r"-\n(?=[a-z])", "", b[4])
                t = re.sub(r"\s*\n\s*", " ", t).strip()
                if t:
                    blocks.append({"text": t, "page": pno})
        notes.append("PDF text extracted with PyMuPDF block order (%d pages)" % len(doc))
    except Exception as e:  # noqa: BLE001
        notes.append("PyMuPDF unavailable or failed (%s); trying pdftotext" % type(e).__name__)
    if sum(len(b["text"]) for b in blocks) < 200 and shutil.which("pdftotext"):
        blocks = []
        try:
            txt = subprocess.run(["pdftotext", "-enc", "UTF-8", path, "-"], capture_output=True, timeout=40).stdout
            for pno, page in enumerate(txt.decode("utf-8", "replace").split("\f"), 1):
                for para in re.split(r"\n\s*\n", page):
                    t = re.sub(r"-\n(?=[a-z])", "", para)
                    t = re.sub(r"\s*\n\s*", " ", t).strip()
                    if t:
                        blocks.append({"text": t, "page": pno})
            notes.append("PDF text extracted with pdftotext")
        except Exception as e:  # noqa: BLE001
            notes.append("pdftotext failed: %s" % e)
    if sum(len(b["text"]) for b in blocks) < 200:
        blocks = ocr_pdf(path, notes) or blocks
    blocks = _drop_running_heads(blocks, notes)
    return blocks


def _two_col(raw, w):
    left = sum(1 for b in raw if b[2] <= w * 0.55)
    right = sum(1 for b in raw if b[0] >= w * 0.45)
    return left >= 3 and right >= 3


def _drop_running_heads(blocks, notes):
    from collections import Counter
    pages = {b["page"] for b in blocks}
    if len(pages) < 3:
        return blocks
    sig = Counter(re.sub(r"\d+", "#", b["text"])[:80] for b in blocks if len(b["text"]) < 120)
    rep = {s for s, c in sig.items() if c >= max(3, len(pages) // 2)}
    kept = [b for b in blocks if not (len(b["text"]) < 120 and re.sub(r"\d+", "#", b["text"])[:80] in rep)
            and not re.fullmatch(r"\d{1,4}", b["text"].strip())]
    if len(kept) < len(blocks):
        notes.append("dropped %d running header/footer/page-number blocks" % (len(blocks) - len(kept)))
    return kept


def ocr_pdf(path, notes):
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        notes.append("PDF has no usable text layer and OCR tools are missing: cannot extract text")
        return []
    import tempfile
    import time as _t
    blocks, t0, cap, done, pages = [], _t.time(), 45, 0, 0  # a bash call may end at 60 s
    try:
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["pdftoppm", "-r", "150", "-png", path, td + "/pg"], capture_output=True, timeout=25)
            imgs = sorted(Path(td).glob("pg*.png"))
            pages = len(imgs)
            for i, img in enumerate(imgs, 1):
                left = cap - (_t.time() - t0)
                if left < 5:
                    break
                try:
                    r = subprocess.run(["tesseract", str(img), "-", "-l", "eng+chi_sim"], capture_output=True,
                                       timeout=min(30, left))
                except subprocess.TimeoutExpired:
                    continue
                done += 1
                for para in re.split(r"\n\s*\n", r.stdout.decode("utf-8", "replace")):
                    t = re.sub(r"\s*\n\s*", " ", para).strip()
                    if t:
                        blocks.append({"text": t, "page": i, "ocr": True})
    except Exception as e:  # noqa: BLE001  (OCR must never crash or hang prepare)
        notes.append("OCR failed (%s); text could not be extracted from the scanned pages" % type(e).__name__)
    notes.append("PDF text obtained by OCR (tesseract eng+chi_sim) on %d of %d page(s) within a %d s cap; OCR errors "
                 "possible, flagged for human check%s" % (done, pages, cap, "" if done == pages else
                                                          "; pages not OCRed are reported as not extracted"))
    return blocks


# ---------------------------------------------------------------- DOCX / HTML / text

def docx_blocks(path, notes):
    out = []
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    for m in re.finditer(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        p = m.group(0)
        style = re.search(r'<w:pStyle w:val="([^"]+)"', p)
        t = "".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", p))
        t = (t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
             .replace("&apos;", "'")).strip()
        if t:
            out.append({"text": t, "kind": ("heading" if style and "eading" in style.group(1) else None)})
    notes.append("DOCX paragraphs read from word/document.xml (%d)" % len(out))
    return out


class _HTMLBlocks(HTMLParser):
    BLOCK = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "caption", "figcaption", "title", "td", "th", "tr",
             "article-title", "label", "ref", "mixed-citation", "disp-formula", "div", "section", "sec", "abstract"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.buf, self.stack = [], [], []

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if t:
            kind = next((s for s in reversed(self.stack) if s in ("h1", "h2", "h3", "h4", "title", "caption",
                                                                    "figcaption", "ref", "mixed-citation")), None)
            self.blocks.append({"text": t, "kind": {"h1": "heading", "h2": "heading", "h3": "heading",
                                                    "h4": "heading", "title": "heading", "figcaption": "caption",
                                                    "mixed-citation": "reference"}.get(kind, kind)})
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.stack.append(tag)
            return
        if tag in self.BLOCK:
            self.flush()
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.BLOCK:
            self.flush()
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass

    def handle_data(self, data):
        if self.stack and self.stack[-1] in ("script", "style"):
            return
        self.buf.append(data)


def html_blocks(text, notes):
    p = _HTMLBlocks()
    p.feed(text)
    p.flush()
    notes.append("HTML/XML text split at block tags (%d blocks)" % len(p.blocks))
    return p.blocks


def text_blocks(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    paras = re.split(r"\n\s*\n", text)
    out = []
    for para in paras:
        lines = [ln.rstrip() for ln in para.split("\n") if ln.strip()]
        if not lines:
            continue
        # markdown headings / table rows stay line-based
        if all(ln.lstrip().startswith("|") for ln in lines):
            out.append({"text": "\n".join(lines), "kind": "table"})
            continue
        buf = []
        for ln in lines:
            if re.match(r"^\s*#{1,6}\s", ln):
                if buf:
                    out.append({"text": _join_lines(buf)})
                    buf = []
                out.append({"text": re.sub(r"^\s*#{1,6}\s*", "", ln), "kind": "heading"})
            else:
                buf.append(ln)
        if buf:
            out.append({"text": _join_lines(buf)})
    return out


def _join_lines(lines):
    s = lines[0].strip()
    for ln in lines[1:]:
        ln = ln.strip()
        if s.endswith("-") and ln[:1].islower():
            s = s[:-1] + ln
        elif re.search(r"[一-鿿，。]$", s) or re.match(r"^[一-鿿]", ln):
            s += ln
        else:
            s += " " + ln
    return s


def file_blocks(f, notes):
    t = f["type"]
    p = f["abs"]
    if t == "pdf":
        return pdf_blocks(p, notes)
    if t == "docx":
        return docx_blocks(p, notes)
    raw, enc = caseio.decode_bytes(Path(p).read_bytes())
    if enc not in ("utf-8-sig", "utf-16"):
        notes.append("%s decoded as %s (not UTF-8); check for mojibake" % (f["path"], enc))
    if "�" in raw:
        notes.append("%s contains U+FFFD replacement characters: input encoding damaged" % f["path"])
    if t in ("html", "xml"):
        return html_blocks(raw, notes)
    return text_blocks(raw)


# ---------------------------------------------------------------- glossary / draft discovery

def parse_glossary_obj(obj):
    """Accept dict {src: tgt}, list of pairs, list of dicts, or TSV/CSV text. Returns [(src, tgt, note)]."""
    pairs = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str):
                pairs.append((k, v, "supplied"))
            elif isinstance(v, (list, dict)):
                pairs += parse_glossary_obj(v)
    elif isinstance(obj, list):
        for it in obj:
            if isinstance(it, (list, tuple)) and len(it) >= 2:
                pairs.append((str(it[0]), str(it[1]), "supplied"))
            elif isinstance(it, dict):
                keys = list(it.keys())
                src = next((it[k] for k in keys if re.search(r"(source|src|en|english|term|原)", k, re.I)), None)
                tgt = next((it[k] for k in keys if re.search(r"(target|tgt|zh|chinese|translation|译)", k, re.I)
                            and it[k] != src), None)
                if isinstance(src, str) and isinstance(tgt, str):
                    pairs.append((src, tgt, str(it.get("note") or it.get("domain") or "supplied")))
    elif isinstance(obj, str):
        rows = [r for r in csv.reader(io.StringIO(obj.lstrip("\ufeff")), delimiter="\t" if "\t" in obj else ",")
                if len(r) >= 2 and r[0].strip() and not r[0].startswith("#")]
        si, ti, ni = 0, 1, 2
        hdr_rx = (r"^(term|source|src|en|english|original|target|tgt|zh|chinese|translation|rendering|note|notes|"
                  r"comment|domain|basis|status)([ _-]?(en|zh|term|text|lang))?$|\u672f\u8bed|\u8bd1\u540d|"
                  r"\u539f\u6587|\u82f1\u6587|\u4e2d\u6587|\u5907\u6ce8|\u8bd1\u6587")
        if rows and sum(1 for c in rows[0][:3] if re.search(hdr_rx, c.strip(), re.I)) >= 2:
            hdr = [c.strip().lower() for c in rows.pop(0)]
            for i, c in enumerate(hdr):  # column roles from the header (target first if it says zh/chinese)
                if re.search(r"(^|_)(zh|chinese|target|tgt|translation)($|_)|\u4e2d\u6587|\u8bd1", c):
                    ti = i
                elif re.search(r"note|comment|basis|status|domain|\u5907\u6ce8", c):
                    ni = i
            si = next((i for i in range(len(hdr)) if i not in (ti, ni)), 0)
        for row in rows:
            if len(row) > max(si, ti):
                pairs.append((row[si].strip(), row[ti].strip(),
                              (row[ni].strip() if len(row) > ni and row[ni].strip() else "supplied")))
    return [(s.strip(), t.strip(), n) for s, t, n in pairs if s.strip() and t.strip()]


def discover(case_path=None):
    """Return dict: case (caseio.Case), blocks, source_desc, notes, glossary_supplied, draft_blocks."""
    case = caseio.load_case(case_path)
    notes = list(case.problems)
    glossary, draft = [], []
    # glossary / draft in case fields
    for k, v in case.raw.items():
        if GLOSSARY_NAME_RE.search(k) and k != "output_contract":
            glossary += parse_glossary_obj(v)
            notes.append("glossary supplied in case field '%s' (%d entries)" % (k, len(glossary)))
        if DRAFT_NAME_RE.search(k) and isinstance(v, (str, list, dict)) and k not in ("task_instruction",):
            if isinstance(v, str) and len(v) > 40:
                draft = text_blocks(v)
                notes.append("draft translation supplied in case field '%s'" % k)
    # files
    docs, mat_paras = [], []
    for f in case.files:
        name = Path(f["path"]).name
        if f["abs"] == str(case.path):
            continue
        if GLOSSARY_NAME_RE.search(name) and f["type"] in ("json", "text", "tsv", "csv"):
            try:
                obj = caseio.load_json_robust(f["abs"]) if f["type"] == "json" else caseio.read_text(f["abs"])
                g = parse_glossary_obj(obj)
                glossary += g
                notes.append("glossary file %s (%d entries)" % (f["path"], len(g)))
            except Exception as e:  # noqa: BLE001
                notes.append("cannot parse glossary file %s: %s" % (f["path"], e))
            continue
        if DRAFT_NAME_RE.search(name) and f["type"] in ("text", "docx", "html"):
            draft = file_blocks(f, notes)
            notes.append("draft translation file %s (%d blocks)" % (f["path"], len(draft)))
            continue
        if f["type"] in ("pdf", "docx", "text", "html", "xml"):
            if name.lower() in ("task.md",) or name.lower().startswith("readme"):
                continue
            docs.append(f)
    # material.json paragraphs (caseio already parsed json files)
    for pid in case.paragraph_order:
        p = case.paragraphs[pid]
        fname = Path(p.get("file") or "").name
        if SKIP_JSON_RE.search(fname) or GLOSSARY_NAME_RE.search(fname):
            continue
        if fname.lower() == "case.json":
            continue
        mat_paras.append(p)
    blocks, source_desc = [], None
    if mat_paras:
        blocks = _blocks_from_paragraphs(mat_paras, None)
        source_desc = "material paragraphs with ids from %s" % sorted({p.get("file") for p in mat_paras})
        if docs:
            notes.append("also present (not used as primary source): %s" % [d["path"] for d in docs])
    elif docs:
        docs.sort(key=lambda f: ({"pdf": 0, "docx": 1, "xml": 2, "html": 3}.get(f["type"], 4), -f["size"]))
        f = docs[0]
        raw = file_blocks(f, notes)
        stem = Path(f["path"]).stem[:12]
        for i, b in enumerate(raw, 1):
            blocks.append({"pid": "%s-B%03d" % (re.sub(r"[^A-Za-z0-9]", "", stem) or "SRC", i), "text": b["text"],
                           "section": None, "kind": b.get("kind"), "page": b.get("page"), "file": f["path"],
                           "ocr": b.get("ocr", False)})
        source_desc = "document file %s (%s); block ids assigned by bt.py" % (f["path"], f["type"])
        if len(docs) > 1:
            notes.append("other documents not used as primary source: %s" % [d["path"] for d in docs[1:]])
    else:
        best = None
        for path, s in caseio.iter_strings(case.raw):
            key = ".".join(path)
            if key.startswith("output_contract") or key in ("task_instruction",) or "instruction" in key:
                continue
            if len(s) > 300 and (best is None or len(s) > len(best[1])):
                best = (key, s)
        if best:
            for i, b in enumerate(text_blocks(best[1]), 1):
                blocks.append({"pid": "T%03d" % i, "text": b["text"], "section": None, "kind": b.get("kind"),
                               "page": None, "file": "case.json:" + best[0]})
            source_desc = "inline text in case.json field '%s'" % best[0]
    if not blocks:
        notes.append("NO SOURCE TEXT FOUND: nothing to translate (input_error)")
    lang = detect_lang(" ".join(b["text"] for b in blocks[:200]))
    return {"case": case, "blocks": blocks, "source_desc": source_desc, "notes": notes,
            "glossary_supplied": glossary, "draft_blocks": draft, "source_lang": lang}


def target_from_instruction(instr, src_lang):
    """Guess the requested target language and output form from the task instruction."""
    s = instr or ""
    tgt = None
    if re.search(r"(译(?:成|为|至)?\s*(?:中文|汉语)|into Chinese|to Chinese|中文译稿|英译中|英→中|en\s*->\s*zh)", s, re.I):
        tgt = "zh"
    if re.search(r"(译(?:成|为|至)?\s*英文|into English|to English|中译英|英文译稿|中→英|zh\s*->\s*en)", s, re.I):
        tgt = "en" if tgt is None or src_lang == "zh" else tgt
    if tgt is None:
        same = re.search(r"(润色|修订|改写|校对|审校|精修|语言修改|polish|proofread|copy-?edit|revise|rewrite)", s, re.I)
        translate = re.search(r"(翻译|译为|译成|译文|英译|中译|translat|双语|对照|bilingual)", s, re.I)
        # same-language polishing when the instruction asks to revise and never to translate
        tgt = src_lang if (same and not translate) else ("zh" if src_lang == "en" else "en")
    form = []
    if re.search(r"(对照|双语|bilingual|parallel|side-by-side|对齐)", s, re.I):
        form.append("bilingual")
    if re.search(r"(修订|修改痕迹|批注|track(?:ed)? changes|redline|润色|校对|审校|post-?edit)", s, re.I):
        form.append("tracked")
    if re.search(r"(纯译文|仅译文|translation only)", s, re.I):
        form.append("plain")
    return tgt, form or ["plain", "bilingual"]


if __name__ == "__main__":
    import sys
    d = discover(sys.argv[1] if len(sys.argv) > 1 else None)
    print(json.dumps({"source": d["source_desc"], "blocks": len(d["blocks"]), "lang": d["source_lang"],
                      "notes": d["notes"], "glossary": len(d["glossary_supplied"]), "draft": len(d["draft_blocks"]),
                      "first": [b["pid"] + ": " + b["text"][:80] for b in d["blocks"][:5]]}, ensure_ascii=False,
                     indent=1))
