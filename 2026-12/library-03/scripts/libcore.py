#!/usr/bin/env python3
"""libkit core: inventory, text extraction, chunking, metadata, duplicate/version detection, search.

Stdlib first. Optional: PyMuPDF (fitz) / pdfplumber for PDFs, tesseract for scans, pdftotext CLI. Every optional
path has a fallback and records which extractor was used, so a rerun on another machine can be compared.
"""
import csv
import difflib
import hashlib
import io
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import unicodedata
import zipfile
from xml.etree import ElementTree as ET

KIT_VERSION = "libkit 1.0.0"
INPUT = os.environ.get("LIBKIT_INPUT", "/input")
WORK = os.environ.get("LIBKIT_WORK", "/app/work")
OUT = os.environ.get("LIBKIT_OUT", "/app/output")
LIBW = os.path.join(WORK, "lib")

TEXT_EXT = {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".jsonl", ".bib", ".ris", ".xml", ".html",
            ".htm", ".yaml", ".yml", ".log", ".tex", ".nbib", ".enw", ".ini", ".cfg", ".py", ".r", ".sh", ".srt"}
META_HINT = re.compile(r"(meta|catalog|manifest|index|inventory|zotero|library|records?|bib|ris|export|refs?|"
                       r"references|citations?)", re.I)
NOTE_HINT = re.compile(r"(note|readme|version|changelog|history|log|alias|rename|admin|policy|rule|instruction|"
                       r"workorder|order|request|query|queries|question|(?<![a-z])search|recovery|restore|trash|index|"
                       r"permission|access|retention|说明|版本|备注|日志|检索|问题|别名|索引|恢复|权限)", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>\]\)，。；]+)", re.I)
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
ARXIV_RE = re.compile(r"\barXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", re.I)
VERSION_MARK = re.compile(r"(?:^|[ _\-.(\[])(v\d+(?:\.\d+)?|rev\d*|r\d|final|draft|preprint|postprint|accepted|"
                          r"published|camera[ _-]?ready|old|backup|bak|copy|副本|最终版?|终稿|初稿|修订版?|"
                          r"\(\d\)|supp(?:lement(?:ary)?)?|si)(?=$|[ _\-.)\]])", re.I)


# ----------------------------------------------------------------------------------------------------------- utils
def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_file(path, limit=None):
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            n += len(b)
    return h.hexdigest()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def norm_text(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("­", "").replace("ﬁ", "fi").replace("ﬂ", "fl")
    s = re.sub(r"-\s*\n\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def squash(s):
    """Aggressive normal form for quote matching: NFKC, lower, no whitespace, unified dashes/quotes."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = s.replace("­", "")
    s = re.sub(r"[‐-―−]", "-", s)
    s = re.sub(r"[‘’‚‛`´]", "'", s)
    s = re.sub(r"[“”„‟]", '"', s)
    return re.sub(r"\s+", "", s)


def norm_title(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"[^\w一-鿿]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def norm_doi(s):
    if not s:
        return ""
    s = str(s).strip()
    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I)
    s = s.rstrip(".,;")
    return s.lower()


def stem(w):
    if len(w) > 5 and w.isalpha():
        for suf in ("ations", "ation", "ings", "ing", "ies", "ed", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                return w[:-len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    out = [stem(w) for w in re.findall(r"[a-z0-9][a-z0-9\-\.]*[a-z0-9]|[a-z0-9]", s)]
    # CJK: unigrams + bigrams
    cjk = re.findall(r"[一-鿿]+", s)
    for seg in cjk:
        out.extend(list(seg))
        out.extend(seg[i:i + 2] for i in range(len(seg) - 1))
    return out


def jdump(obj, path, indent=1):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)
    os.replace(tmp, path)


def jload(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def decode_bytes(b):
    if b.startswith(b"\xef\xbb\xbf"):
        return b[3:].decode("utf-8", "replace"), "utf-8-sig"
    if b.startswith(b"\xff\xfe") or b.startswith(b"\xfe\xff"):
        return b.decode("utf-16", "replace"), "utf-16"
    for enc in ("utf-8", "gb18030", "big5", "shift_jis"):
        try:
            return b.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return b.decode("latin-1", "replace"), "latin-1(lossy)"


def have(cmd):
    return shutil.which(cmd) is not None


def run(cmd, timeout=30, input_bytes=None):
    try:
        p = subprocess.run(cmd, input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:  # noqa
        return -1, b"", str(e).encode()


# ------------------------------------------------------------------------------------------------------ sniffing
def sniff(path, head):
    ext = os.path.splitext(path)[1].lower()
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06"):
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
            if "word/document.xml" in names:
                return "docx"
            if "xl/workbook.xml" in names:
                return "xlsx"
            if "ppt/presentation.xml" in names:
                return "pptx"
            if any(n.endswith("content.xml") for n in names) and "mimetype" in names:
                return "odf"
            if "mimetype" in names and any(n.endswith(".opf") for n in names):
                return "epub"
            return "zip"
        except Exception:
            return "zip-corrupt"
    if head.startswith(b"\x1f\x8b"):
        return "gzip"
    if head[:4] in (b"\x89PNG",) or head[:3] == b"\xff\xd8\xff" or head[:4] in (b"GIF8", b"II*\x00", b"MM\x00*"):
        return "image"
    if head.startswith(b"\xd0\xcf\x11\xe0"):
        return "ole-office"
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if ext in TEXT_EXT or not head or b"\x00" not in head[:4096]:
        return "text"
    return "binary"


# ------------------------------------------------------------------------------------------------- extraction
def _pdf_fitz(path):
    import fitz  # type: ignore
    doc = fitz.open(path)
    info = {"extractor": "pymupdf " + getattr(fitz, "VersionBind", ""), "encrypted": bool(doc.needs_pass),
            "page_count": doc.page_count, "metadata": {}, "annotations": [], "page_labels": []}
    if doc.needs_pass:
        if not doc.authenticate(""):
            doc.close()
            info["error"] = "encrypted: password required"
            return [], info
    md = doc.metadata or {}
    info["metadata"] = {k: v for k, v in md.items() if v}
    pages = []
    for i, page in enumerate(doc):
        try:
            label = page.get_label() if hasattr(page, "get_label") else ""
        except Exception:
            label = ""
        info["page_labels"].append(label or str(i + 1))
        try:
            blocks = page.get_text("blocks", sort=True)
            txt = "\n\n".join(b[4].strip() for b in blocks if len(b) > 6 and b[6] == 0 and b[4].strip())
        except Exception:
            txt = page.get_text()
        pages.append(txt)
        try:
            for a in page.annots() or []:
                rec = {"page": i + 1, "type": a.type[1] if a.type else "", "rect": [round(x, 1) for x in a.rect],
                       "content": (a.info or {}).get("content", ""), "author": (a.info or {}).get("title", ""),
                       "created": (a.info or {}).get("creationDate", ""),
                       "modified": (a.info or {}).get("modDate", ""), "subject": (a.info or {}).get("subject", "")}
                col = a.colors or {}
                stroke = col.get("stroke") or col.get("fill")
                if stroke:
                    rec["color_rgb"] = [round(c, 3) for c in stroke]
                    rec["color"] = color_name(stroke)
                # text under the markup
                anchored = ""
                try:
                    if a.type[0] in (8, 9, 10, 11):  # highlight, underline, squiggly, strikeout
                        quads = a.vertices or []
                        parts = []
                        for k in range(0, len(quads), 4):
                            q = quads[k:k + 4]
                            if len(q) == 4:
                                r = fitz.Quad(q).rect
                                r = fitz.Rect(r.x0, r.y0 + 0.5, r.x1, r.y1 - 0.5)
                                parts.append(page.get_textbox(r).strip())
                        anchored = " ".join(p for p in parts if p)
                    if not anchored:
                        anchored = page.get_textbox(a.rect).strip()
                except Exception:
                    pass
                rec["anchored_text"] = norm_text(anchored)
                if not rec["anchored_text"]:
                    try:  # sticky note: attach to the nearest text block on the page
                        cx, cy = (a.rect.x0 + a.rect.x1) / 2, (a.rect.y0 + a.rect.y1) / 2
                        best = None
                        for b in page.get_text("blocks"):
                            if len(b) > 6 and b[6] == 0 and b[4].strip():
                                dx = max(b[0] - cx, 0, cx - b[2])
                                dy = max(b[1] - cy, 0, cy - b[3])
                                dist = (dx * dx + dy * dy) ** 0.5
                                if best is None or dist < best[0]:
                                    best = (dist, b[4])
                        if best:
                            rec["near_text"] = norm_text(best[1])[:300]
                            rec["near_distance_pt"] = round(best[0], 1)
                    except Exception:
                        pass
                info["annotations"].append(rec)
        except Exception as e:  # noqa
            info.setdefault("warnings", []).append("annot read failed p%d: %s" % (i + 1, e))
    doc.close()
    return pages, info


def color_name(rgb):
    try:
        r, g, b = [float(x) for x in rgb[:3]]
    except Exception:
        return ""
    names = {"yellow": (1, 1, 0), "green": (0, 1, 0), "red": (1, 0, 0), "blue": (0, 0, 1), "pink": (1, 0.4, 0.7),
             "orange": (1, 0.6, 0), "purple": (0.6, 0.2, 0.8), "cyan": (0, 1, 1), "grey": (0.5, 0.5, 0.5),
             "black": (0, 0, 0), "light-green": (0.6, 1, 0.6), "light-blue": (0.6, 0.8, 1)}
    best = min(names.items(), key=lambda kv: sum((a - b) ** 2 for a, b in zip((r, g, b), kv[1])))
    return best[0]


def _pdf_cli(path):
    info = {"extractor": "pdftotext", "page_count": None, "metadata": {}, "annotations": []}
    rc, out, err = run(["pdfinfo", path], timeout=20) if have("pdfinfo") else (-1, b"", b"")
    if rc == 0:
        for line in out.decode("utf-8", "replace").splitlines():
            k, _, v = line.partition(":")
            if k.strip() == "Pages":
                info["page_count"] = int(v.strip() or 0)
            elif k.strip() in ("Title", "Author", "Subject", "Keywords", "CreationDate", "ModDate", "Creator"):
                if v.strip():
                    info["metadata"][k.strip().lower()] = v.strip()
            elif k.strip() == "Encrypted" and v.strip().startswith("yes"):
                info["encrypted"] = True
    rc, out, err = run(["pdftotext", "-layout", path, "-"], timeout=40)
    if rc != 0:
        info["error"] = "pdftotext failed: " + err.decode("utf-8", "replace")[:200]
        return [], info
    pages = out.decode("utf-8", "replace").split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages, info


def ocr_pdf_pages(path, page_idx, budget_s=40):
    """OCR the given 0-based pages; returns {idx: text}. Bounded by budget_s overall."""
    res = {}
    if not have("tesseract"):
        return res
    t0 = time.time()
    tmpd = os.path.join(LIBW, "ocr")
    os.makedirs(tmpd, exist_ok=True)
    for i in page_idx:
        if time.time() - t0 > budget_s:
            break
        png = os.path.join(tmpd, "%s_p%d.png" % (sha256_bytes(path.encode())[:8], i + 1))
        ok = False
        try:
            import fitz  # type: ignore
            d = fitz.open(path)
            d[i].get_pixmap(dpi=200).save(png)
            d.close()
            ok = True
        except Exception:
            if have("pdftoppm"):
                base = png[:-4]
                rc, _, _ = run(["pdftoppm", "-r", "200", "-f", str(i + 1), "-l", str(i + 1), "-png", "-singlefile",
                                path, base], timeout=30)
                ok = rc == 0 and os.path.exists(png)
        if not ok:
            continue
        langs = "eng+chi_sim"
        rc, out, err = run(["tesseract", png, "stdout", "-l", langs], timeout=40)
        if rc != 0:
            rc, out, err = run(["tesseract", png, "stdout"], timeout=40)
        if rc == 0:
            res[i] = out.decode("utf-8", "replace")
    return res


def extract_pdf(path):
    pages, info = [], {}
    try:
        pages, info = _pdf_fitz(path)
    except ImportError:
        pass
    except Exception as e:
        info = {"error": "pymupdf failed: %s" % e}
    if not pages and not info.get("encrypted") and have("pdftotext"):
        p2, i2 = _pdf_cli(path)
        if p2:
            pages, info = p2, {**i2, "warnings": [info.get("error")] if info.get("error") else []}
    empty = [i for i, t in enumerate(pages) if len(t.strip()) < 25]
    if pages and empty:
        info["no_text_layer_pages"] = [i + 1 for i in empty]
        o = ocr_pdf_pages(path, empty[:8])
        for i, t in o.items():
            pages[i] = t
        if o:
            info["ocr_pages"] = sorted(i + 1 for i in o)
            info["ocr_engine"] = "tesseract eng+chi_sim (200 dpi)"
        missing = [i + 1 for i in empty if i not in o]
        if missing:
            info["unreadable_pages"] = missing
    return pages, info


def _xml_text(xml_bytes, para_tag):
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []
    out = []
    for el in root.iter():
        if el.tag.endswith("}" + para_tag) or el.tag == para_tag:
            t = "".join(x.text or "" for x in el.iter() if x.tag.endswith("}t") or x.tag.endswith("}tab"))
            if t.strip():
                out.append(t)
    return out


def extract_docx(path):
    info = {"extractor": "docx-xml", "metadata": {}, "annotations": []}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        doc = z.read("word/document.xml")
        missing = [n for n in ("[Content_Types].xml", "_rels/.rels") if n not in names]
        if missing:
            info["warnings"] = ["malformed OOXML package: missing %s (Word may refuse to open it; text still "
                                "extracted)" % ", ".join(missing)]
        paras = []
        W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        try:
            root = ET.fromstring(doc)
            open_ranges = {}
            for p in root.iter(W + "p"):
                style = ""
                ppr = p.find(W + "pPr")
                if ppr is not None and ppr.find(W + "pStyle") is not None:
                    style = ppr.find(W + "pStyle").get(W + "val", "")
                text_parts = []
                for el in p.iter():
                    if el.tag == W + "commentRangeStart":
                        open_ranges[el.get(W + "id")] = []
                    elif el.tag == W + "commentRangeEnd":
                        cid = el.get(W + "id")
                        if cid in open_ranges:
                            info.setdefault("_comment_anchor", {})[cid] = "".join(open_ranges.pop(cid))
                    elif el.tag == W + "t":
                        t = el.text or ""
                        text_parts.append(t)
                        for k in open_ranges:
                            open_ranges[k].append(t)
                    elif el.tag == W + "highlight":
                        info.setdefault("_highlights", []).append(len(paras))
                t = "".join(text_parts)
                if t.strip():
                    paras.append(("# " + t) if style.lower().startswith(("heading", "title")) else t)
                # highlighted runs
                for r in p.iter(W + "r"):
                    rpr = r.find(W + "rPr")
                    if rpr is not None and rpr.find(W + "highlight") is not None:
                        rt = "".join((x.text or "") for x in r.iter(W + "t"))
                        if rt.strip():
                            info["annotations"].append({"type": "Highlight", "page": 1, "color":
                                                        rpr.find(W + "highlight").get(W + "val", ""),
                                                        "anchored_text": rt, "content": "", "paragraph": len(paras)})
        except Exception as e:
            info["warnings"] = ["docx parse: %s" % e]
            paras = _xml_text(doc, "p")
        if "word/comments.xml" in names:
            try:
                croot = ET.fromstring(z.read("word/comments.xml"))
                anchors = info.get("_comment_anchor", {})
                for c in croot.iter(W + "comment"):
                    cid = c.get(W + "id")
                    body = " ".join("".join(x.text or "" for x in p.iter(W + "t")) for p in c.iter(W + "p"))
                    info["annotations"].append({"type": "Comment", "page": 1, "id": cid,
                                                "author": c.get(W + "author", ""), "created": c.get(W + "date", ""),
                                                "content": body.strip(), "anchored_text": anchors.get(cid, "")})
            except Exception as e:
                info.setdefault("warnings", []).append("comments: %s" % e)
        if "docProps/core.xml" in names:
            try:
                croot = ET.fromstring(z.read("docProps/core.xml"))
                for el in croot.iter():
                    tag = el.tag.split("}")[-1]
                    if tag in ("title", "creator", "created", "modified", "lastModifiedBy", "keywords", "subject",
                               "description", "revision") and (el.text or "").strip():
                        info["metadata"][tag] = el.text.strip()
            except Exception:
                pass
    info.pop("_comment_anchor", None)
    info.pop("_highlights", None)
    return ["\n\n".join(paras)], info


def extract_xlsx(path):
    info = {"extractor": "xlsx-xml", "metadata": {}, "sheets": []}
    rows_out = []
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(x.text or "" for x in si.iter() if x.tag.endswith("}t")))
        sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        pages = []
        for sn in sheets:
            root = ET.fromstring(z.read(sn))
            lines = []
            for row in root.iter():
                if not row.tag.endswith("}row"):
                    continue
                vals = []
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    v = None
                    for ch in c:
                        if ch.tag.endswith("}v"):
                            v = ch.text
                        elif ch.tag.endswith("}is"):
                            v = "".join(x.text or "" for x in ch.iter() if x.tag.endswith("}t"))
                    if c.get("t") == "s" and v is not None:
                        try:
                            v = shared[int(v)]
                        except Exception:
                            pass
                    vals.append(v or "")
                lines.append(vals)
            info["sheets"].append(sn)
            rows_out.append(lines)
            pages.append("\n".join(",".join(x) for x in lines))
    info["rows"] = rows_out
    return pages, info


def extract_pptx(path):
    info = {"extractor": "pptx-xml", "metadata": {}}
    pages = []
    with zipfile.ZipFile(path) as z:
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.findall(r"\d+", n)[-1]))
        for s in slides:
            pages.append("\n".join(_xml_text(z.read(s), "p")))
    return pages, info


def strip_html(t):
    t = re.sub(r"(?is)<(script|style).*?</\1>", " ", t)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h\d>|</li>", "\n\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    import html
    return html.unescape(t)


def extract_text_file(path, raw):
    text, enc = decode_bytes(raw)
    info = {"extractor": "text", "encoding": enc, "metadata": {}, "annotations": []}
    ext = os.path.splitext(path)[1].lower()
    if ext in (".html", ".htm") or re.search(r"(?i)<html|<body|<p>", text[:2000]):
        for m in re.finditer(r"(?is)<mark[^>]*>(.*?)</mark>", text):
            info["annotations"].append({"type": "Highlight", "page": 1, "anchored_text": norm_text(strip_html(
                m.group(1))), "content": "", "color": (re.findall(r"(?i)(?:color|background)[^;\"']*?:\s*([#\w]+)",
                                                                   m.group(0)) or [""])[0]})
        text = strip_html(text)
    else:
        for m in re.finditer(r"==([^=\n]{2,400})==", text):
            info["annotations"].append({"type": "Highlight", "page": 1, "anchored_text": m.group(1).strip(),
                                        "content": ""})
    return [text], info


def extract(path):
    """Return (pages: list[str], info: dict, kind)."""
    with open(path, "rb") as f:
        head = f.read(8192)
    kind = sniff(path, head)
    try:
        if kind == "pdf":
            pages, info = extract_pdf(path)
        elif kind == "docx":
            pages, info = extract_docx(path)
        elif kind == "xlsx":
            pages, info = extract_xlsx(path)
        elif kind == "pptx":
            pages, info = extract_pptx(path)
        elif kind == "text" or kind == "rtf":
            with open(path, "rb") as f:
                raw = f.read(20 * 1024 * 1024)
            pages, info = extract_text_file(path, raw)
        elif kind == "image":
            pages, info = [], {"extractor": "none", "metadata": {}}
            if have("tesseract"):
                rc, out, err = run(["tesseract", path, "stdout", "-l", "eng+chi_sim"], timeout=40)
                if rc == 0 and out.strip():
                    pages = [out.decode("utf-8", "replace")]
                    info = {"extractor": "tesseract", "ocr_pages": [1], "metadata": {}}
            if not pages:
                info["error"] = "image without OCR text"
        else:
            pages, info = [], {"extractor": "none", "error": "no extractor for type %s" % kind, "metadata": {}}
    except zipfile.BadZipFile as e:
        pages, info = [], {"extractor": "none", "error": "corrupt archive: %s" % e, "metadata": {}}
    except Exception as e:
        pages, info = [], {"extractor": "none", "error": "%s: %s" % (type(e).__name__, e), "metadata": {}}
    return pages, info, kind


# ---------------------------------------------------------------------------------------------------- chunking
HEAD_RE = re.compile(r"^(#{1,6}\s+.+|(\d{1,2}(\.\d{1,2})*\.?\s+|[IVX]{1,4}\.\s+|[一二三四五六七八九十]{1,3}[、.]\s*|第[一二三四五六七八九十\d]+[章节部分]\s*)"
                     r"[A-Za-z\u4e00-\u9fff].{0,70}|(abstract|introduction|background|methods?|materials and methods|"
                     r"results?|discussion|conclusions?|references|acknowledg(e)?ments?|supplementary.*|摘要|引言|方法|"
                     r"结果|讨论|结论|参考文献)\s*:?)$", re.I)


def is_heading(line):
    l = line.strip()
    if not l or len(l) > 90 or not HEAD_RE.match(l):
        return False
    body = re.sub(r"^(#{1,6}\s+|\d{1,2}(\.\d{1,2})*\.?\s+|[IVX]{1,4}\.\s+|[一二三四五六七八九十]{1,3}[、.]\s*)", "", l)
    return not re.search(r"[。；;，,：:!?！？]|\d+(\.\d+)?\s*(%|mg|ml|μ|°|℃|h\b|min\b|mm|nm)", body) and len(body) <= 60


def chunk_pages(doc_id, pages, max_chars=900):
    chunks = []
    section = ""
    for pi, ptxt in enumerate(pages):
        paras = [p for p in re.split(r"\n\s*\n", ptxt or "") if p.strip()]
        if len(paras) <= 1 and ptxt and ptxt.count("\n") > 8:
            paras = [p for p in ptxt.split("\n") if p.strip()]
        ci = 0
        for para in paras:
            first_line = para.strip().split("\n")[0].strip()
            is_head = False
            if len(para.strip()) < 120 and is_heading(first_line):
                section = first_line.lstrip("# ").strip()[:120]
                is_head = "\n" not in para.strip()
            if is_head and chunks and chunks[-1]["file_id"] == doc_id:
                continue  # heading text lives in the 'section' field of the following chunks
            text = norm_text(para)
            if not text:
                continue
            pieces = [text]
            if len(text) > max_chars:
                sents = re.split(r"(?<=[.!?。！？;；])\s+", text)
                pieces, cur = [], ""
                for s in sents:
                    if len(cur) + len(s) > max_chars and cur:
                        pieces.append(cur)
                        cur = s
                    else:
                        cur = (cur + " " + s).strip()
                if cur:
                    pieces.append(cur)
            for piece in pieces:
                ci += 1
                chunks.append({"id": "%s-p%d-c%d" % (doc_id, pi + 1, ci), "file_id": doc_id, "page": pi + 1,
                               "para": ci, "section": section, "text": piece})
    return chunks


# -------------------------------------------------------------------------------------------------------- BM25
class BM25:
    def __init__(self, chunks, k1=1.4, b=0.75):
        self.chunks = chunks
        self.docs = [tokens(c["text"] + " " + c.get("section", "")) for c in chunks]
        self.N = len(self.docs) or 1
        self.avg = sum(len(d) for d in self.docs) / self.N if self.docs else 1
        self.df = {}
        for d in self.docs:
            for t in set(d):
                self.df[t] = self.df.get(t, 0) + 1
        self.k1, self.b = k1, b

    def search(self, query, k=5, allow=None):
        q = [t for t in tokens(query) if len(t) > 1 or re.match(r"[一-鿿]", t)]
        q = [t for t in q if t not in STOP]
        scores = []
        for i, d in enumerate(self.docs):
            if allow is not None and self.chunks[i]["file_id"] not in allow:
                continue
            if not d:
                continue
            tf = {}
            for t in d:
                tf[t] = tf.get(t, 0) + 1
            s = 0.0
            for t in set(q):
                if t in tf:
                    idf = math.log(1 + (self.N - self.df[t] + 0.5) / (self.df[t] + 0.5))
                    s += idf * tf[t] * (self.k1 + 1) / (tf[t] + self.k1 * (1 - self.b + self.b * len(d) / self.avg))
            if s > 0:
                scores.append((s, i))
        scores.sort(reverse=True)
        return [(round(s, 2), self.chunks[i]) for s, i in scores[:k]]


STOP = set("the a an of and or in on for to with by from is are was were be been this that these those which what "
           "how does do did at as it its into than then there their our we you they he she his her not no can could "
           "should would may might will shall about over under between file files document documents paper library "
           "的 了 和 与 及 在 是 中 对 为 哪 哪个 什么 如何 是否".split())


# ------------------------------------------------------------------------------------------------ quote location
def locate_quote(quote, chunks, prefer=None):
    """Find quote in chunks. Returns (chunk, method) or (None, 'not_found'). prefer = chunk id or file id."""
    if not quote or not quote.strip():
        return None, "empty"
    q = squash(quote.strip().strip('"“”'))
    q = q.replace("...", "").replace("…", "")
    if not q:
        return None, "empty"
    order = list(chunks)
    if prefer:
        order.sort(key=lambda c: 0 if (c["id"] == prefer) else (1 if c["file_id"] == prefer.split("-p")[0] else 2))
    for c in order:
        if q in squash(c["text"]):
            return c, "exact" if c["id"] == prefer else ("same_file" if prefer and c["file_id"] ==
                                                         prefer.split("-p")[0] else "relocated")
    # cross-chunk (adjacent) match
    for i in range(len(order) - 1):
        a, b = order[i], order[i + 1]
        if a["file_id"] == b["file_id"] and q in squash(a["text"] + b["text"]):
            return a, "spans_next_chunk"
    # fuzzy: best partial ratio over chunks of the preferred file first
    best, bc = 0.0, None
    for c in order[:400]:
        s = squash(c["text"])
        if len(q) > 12:
            m = difflib.SequenceMatcher(None, q, s, autojunk=False).find_longest_match(0, len(q), 0, len(s))
            r = m.size / len(q)
            if r > best:
                best, bc = r, c
    if best >= 0.85:
        nq = set(re.findall(r"\d+(?:\.\d+)?", quote))
        if nq - set(re.findall(r"\d+(?:\.\d+)?", bc["text"])):
            return None, "not_found(near match in %s but numbers differ: %s)" % (bc["id"], ",".join(sorted(
                nq - set(re.findall(r"\d+(?:\.\d+)?", bc["text"])))))
        return bc, "fuzzy(%.2f)" % best
    return None, "not_found(best %.2f)" % best


# --------------------------------------------------------------------------------------------- metadata guess
def guess_title(pages, fname):
    for p in pages[:1]:
        for line in (p or "").split("\n")[:25]:
            l = line.strip().lstrip("# ").strip()
            if 12 <= len(l) <= 250 and not re.match(r"(?i)^(doi|http|arxiv|page|vol|journal|received|copyright|"
                                                     r"©|abstract|keywords|author)", l) and \
                    sum(ch.isalpha() or '一' <= ch <= '鿿' for ch in l) > len(l) * 0.6:
                return l
    return ""


def content_fields(pages, kind):
    head = "\n".join(pages[:2])[:6000] if pages else ""
    f = {}
    m = DOI_RE.search(head)
    if m:
        f["doi"] = norm_doi(m.group(1))
    m = ARXIV_RE.search(head)
    if m:
        f["arxiv"] = m.group(1) + (m.group(2) or "")
    years = YEAR_RE.findall(head[:3000])
    if years:
        f["year_candidates"] = sorted(set(years))
    t = guess_title(pages, "")
    if t:
        f["title"] = t
    m = re.search(r"(?im)^\s*(?:authors?|by|作者|编写人|记录人)\s*[:：]\s*(.{2,160})$", head)
    if m:
        f["authors_line"] = m.group(1).strip()
    m = re.search(r"(?im)^\s*(?:date|dated|日期|时间)\s*[:：]\s*(.{4,40})$", head)
    if m:
        f["date_line"] = m.group(1).strip()
    for key, rx in (("version_statement", r"(?im)^.*\b(version|revision|preprint|accepted manuscript|"
                                          r"author'?s? (?:accepted )?manuscript|published version|版本|修订)\b.{0,120}$"),
                    ("project", r"(?i)\b(project|grant|proj\.?)\s*(?:no\.?|id|number|#|:)\s*([A-Z0-9][\w\-/]{2,30})"),
                    ("instrument", r"(?i)\b(instrument|equipment|device|model)\s*[:：]\s*"
                                   r"([^\n;,]{3,60})")):
        m = re.search(rx, head)
        if m:
            f[key] = norm_text(m.group(0))[:200]
    return f


def file_markers(name):
    base = os.path.basename(name)
    return [m.lower() for m in VERSION_MARK.findall(base)]


def parse_table_file(path, kind, pages, info):
    """Return list of row dicts if the file is a tabular/structured metadata source."""
    ext = os.path.splitext(path)[1].lower()
    rows = []
    try:
        if kind == "xlsx" and info.get("rows"):
            for sheet in info["rows"]:
                if len(sheet) >= 2:
                    hdr = [h.strip() for h in sheet[0]]
                    for r in sheet[1:]:
                        rows.append({hdr[i] if i < len(hdr) else "col%d" % i: v for i, v in enumerate(r)})
        elif ext in (".csv", ".tsv") or (kind == "text" and ext == ".txt" and pages and pages[0].count(",") > 6
                                         and "\n" in pages[0][:400] and pages[0].split("\n")[0].count(",") >= 2):
            text = pages[0] if pages else ""
            dialect = "excel-tab" if ext == ".tsv" or text[:500].count("\t") > text[:500].count(",") else "excel"
            rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
        elif ext in (".json", ".jsonl"):
            text = pages[0] if pages else ""
            try:
                obj = json.loads(text)
            except Exception:
                obj = [json.loads(l) for l in text.splitlines() if l.strip().startswith("{")]
            rows = find_records(obj)
        elif ext == ".bib":
            rows = parse_bib(pages[0] if pages else "")
        elif ext in (".ris", ".nbib", ".enw"):
            rows = parse_ris(pages[0] if pages else "")
    except Exception:
        rows = []
    return [r for r in rows if isinstance(r, dict)]


def find_records(obj, depth=0):
    """Find the largest list of dicts in a JSON object."""
    if depth > 4:
        return []
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj[:5]):
        return obj
    best = []
    if isinstance(obj, dict):
        for v in obj.values():
            r = find_records(v, depth + 1)
            if len(r) > len(best):
                best = r
    return best


def parse_bib(text):
    out = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,]+),(.*?)\n\}", text, re.S):
        rec = {"entry_type": m.group(1).lower(), "key": m.group(2).strip()}
        for fm in re.finditer(r"(\w+)\s*=\s*[{\"](.*?)[}\"]\s*,?\s*$", m.group(3), re.M | re.S):
            rec[fm.group(1).lower()] = re.sub(r"[{}]", "", fm.group(2)).strip()
        out.append(rec)
    return out


def parse_ris(text):
    out, cur = [], {}
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  - ?(.*)$", line)
        if not m:
            continue
        k, v = m.group(1), m.group(2).strip()
        if k == "ER":
            out.append(cur)
            cur = {}
            continue
        mp = {"TI": "title", "T1": "title", "AU": "author", "A1": "author", "PY": "year", "Y1": "year", "DO": "doi",
              "JO": "journal", "T2": "journal", "JF": "journal", "TY": "type", "L1": "file", "UR": "url",
              "KW": "keywords", "AB": "abstract"}
        key = mp.get(k, k.lower())
        if key in cur and key in ("author", "keywords"):
            cur[key] += "; " + v
        else:
            cur[key] = v
    if cur:
        out.append(cur)
    return out


FIELD_ALIASES = {
    "title": ["title", "标题", "题名", "name", "document_title", "paper_title"],
    "authors": ["authors", "author", "作者", "creators", "creator", "first_author"],
    "year": ["year", "年份", "date", "pub_year", "publication_year", "issued", "published", "py"],
    "doi": ["doi", "DOI"],
    "venue": ["journal", "venue", "期刊", "container_title", "container-title", "source", "publisher", "booktitle",
              "conference"],
    "doc_type": ["type", "doc_type", "document_type", "类型", "item_type", "entry_type", "kind", "category"],
    "file": ["file", "filename", "file_name", "path", "文件", "文件名", "attachment", "attachments", "local_path",
             "relpath", "files", "pdf", "fulltext", "file_path", "filepath", "location", "存储路径", "路径"],
    "project": ["project", "项目", "project_id", "grant", "project_no"],
    "version": ["version", "版本", "rev", "revision"],
    "keywords": ["keywords", "tags", "标签", "关键词", "subjects"],
    "access": ["access", "permission", "permissions", "权限", "license", "rights", "visibility"],
    "id": ["id", "doc_id", "item_id", "key", "zotero_key", "record_id", "uid"],
}


def canon_field(k):
    kl = str(k).strip().lower().replace(" ", "_")
    for f, al in FIELD_ALIASES.items():
        if kl in [a.lower() for a in al]:
            return f
    return None


def flatten_value(v):
    if isinstance(v, list):
        parts = []
        for x in v:
            if isinstance(x, dict):
                parts.append(" ".join(str(x.get(k, "")) for k in ("given", "family", "name", "literal") if x.get(k)))
            else:
                parts.append(str(x))
        return "; ".join(p for p in parts if p)
    if isinstance(v, dict):
        if "date-parts" in v:
            try:
                return str(v["date-parts"][0][0])
            except Exception:
                return json.dumps(v, ensure_ascii=False)
        return json.dumps(v, ensure_ascii=False)[:300]
    return "" if v is None else str(v)


# ------------------------------------------------------------------------------------------ similarity helpers
def shingles(text, n=5):
    t = squash(text)[:80000]
    if len(t) < n:
        return {t} if t else set()
    return {hash(t[i:i + n]) for i in range(0, len(t) - n + 1)}


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def para_diff(pages_a, pages_b, limit=6):
    pa = [norm_text(p) for p in re.split(r"\n\s*\n", "\n\n".join(pages_a)) if norm_text(p)]
    pb = [norm_text(p) for p in re.split(r"\n\s*\n", "\n\n".join(pages_b)) if norm_text(p)]
    sm = difflib.SequenceMatcher(None, pa, pb, autojunk=False)
    changes = []
    added = removed = changed = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        if op == "insert":
            added += j2 - j1
        elif op == "delete":
            removed += i2 - i1
        else:
            changed += max(i2 - i1, j2 - j1)
        if len(changes) < limit:
            a = " | ".join(pa[i1:i2])[:220]
            b = " | ".join(pb[j1:j2])[:220]
            # word-level detail for short replacements
            if op == "replace" and len(a) < 220 and len(b) < 220:
                wa, wb = a.split(), b.split()
                dd = [d for d in difflib.ndiff(wa, wb) if d[:1] in "+-"]
                detail = " ".join(dd)[:200]
            else:
                detail = ""
            changes.append({"op": op, "old": a, "new": b, "word_diff": detail})
    ratio = sm.ratio()
    return {"similarity": round(ratio, 3), "paragraphs_added": added, "paragraphs_removed": removed,
            "paragraphs_changed": changed, "changes": changes}


def safe_name(s, maxlen=80):
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", " ", s)
    s = re.sub(r"[\s]+", "_", s.strip())
    s = re.sub(r"_+", "_", s).strip("._-")
    if len(s) > maxlen:
        s = s[:maxlen].rstrip("._-")
    return s or "untitled"


def short_title(title, words=6):
    t = unicodedata.normalize("NFKC", title or "")
    if re.search(r"[一-鿿]", t):
        t = re.sub(r"[（(]?(第[一二三四五六七八九十\d]+版|v\d+|终稿|初稿|最终版?|修订版?)[）)]?", "", t)
        t = re.sub(r"[^\w一-鿿]+", "", t)
        return t[:16]
    t = re.sub(r"(?i)\(?\b(v\d+(\.\d+)?|version\s*\d+|rev\d*|preprint|draft|final)\b\)?", " ", t)
    ws = [w for w in re.findall(r"[A-Za-z0-9]+", t) if w.lower() not in STOP]
    return "_".join(w.capitalize() if w.islower() else w for w in ws[:words])


def first_author_family(authors):
    if not authors:
        return ""
    a = authors[0] if isinstance(authors, list) else re.split(r";| and |，|、", str(authors))[0]
    a = str(a).strip()
    if "," in a:
        fam = a.split(",")[0].strip()
    elif re.search(r"[一-鿿]", a):
        fam = a.strip()
    else:
        fam = a.split()[-1] if a.split() else a
    return safe_name(fam, 30)


def dedupe_hits(hits):
    """Collapse hits whose text is identical (duplicate files) into one; returns [(score, chunk, [other ids])]."""
    out, seen = [], {}
    for sc, c in hits:
        key = squash(c["text"])[:400]
        if key in seen:
            out[seen[key]][2].append(c["id"])
            continue
        seen[key] = len(out)
        out.append((sc, c, []))
    return out


# ---- access-restricted files (shared by lib_save.py and sources.py)
RESTRICTED_PATH_RE = re.compile(r"confidential|restricted|embargo|not[ _-]for[ _-]distribution|do[ _-]not[ _-]distribute|"
                                r"机密|保密|限制访问|内部资料|不得外传|涉密", re.I)
# first lines of a document: a bare "restricted" is too common in scientific titles, so only access phrases count
RESTRICTED_TEXT_RE = re.compile(r"confidential|access[ -]restricted|restricted[ -](?:access|distribution|circulation)|"
                                r"embargo|not for distribution|do not distribute|机密|保密|限制访问|内部资料|不得外传|涉密",
                                re.I)


def withheld_file_ids(inv, plan=None):
    """File ids whose content must not be restated: plan roles withheld/restricted, and documents whose path or
    first line carries an access-restriction marking."""
    ids = set()
    for d in (plan or {}).get("documents") or []:
        if isinstance(d, dict):
            for fe in d.get("files") or []:
                if isinstance(fe, dict) and str(fe.get("role", "")).lower() in ("withheld", "restricted"):
                    ids.add(fe.get("file"))
    for f in (inv or {}).get("files") or []:
        if not f.get("id"):
            continue
        if f.get("role") == "withheld":
            ids.add(f["id"])
        elif f.get("role") == "document" and (RESTRICTED_PATH_RE.search(f.get("rel", "")) or
                                              RESTRICTED_TEXT_RE.search(str(f.get("first_text", ""))[:60])):
            ids.add(f["id"])
    ids.discard(None)
    return ids


def held_phrases(ids, inv, chunks):
    """Sentences (>= 12 characters) of the withheld files, longest first."""
    held = set()
    texts = [c.get("text") or "" for c in chunks or [] if c.get("file_id") in ids]
    texts += [str(f.get("first_text") or "") for f in (inv or {}).get("files") or [] if f.get("id") in ids]
    for t in texts:
        for seg in re.split(r"(?<=[.!?;。！？；])\s+|\n+", t):
            seg = seg.strip().rstrip(".。")
            if len(seg) >= 12:
                held.add(seg)
    return sorted(held, key=len, reverse=True)


HELD_MARK = "[restricted content not reproduced]"


def scrub(v, phrases):
    """Replace withheld sentences in strings, in place for dicts and lists (other structures hold references)."""
    if not phrases:
        return v
    if isinstance(v, dict):
        for k in list(v):
            v[k] = scrub(v[k], phrases)
        return v
    if isinstance(v, list):
        for i in range(len(v)):
            v[i] = scrub(v[i], phrases)
        return v
    if isinstance(v, str):
        for p in phrases:
            if p in v:
                v = v.replace(p, HELD_MARK)
    return v
