#!/usr/bin/env python3
"""Step 1: index every supplied file into located paragraphs; read the case's review requirements; write a
skeleton result.json so a budget hit never leaves the output empty.

Usage: python3 /skills/weekly-skill/scripts/ingest.py [--ocr-pages N]
Writes /app/work/corpus.json and /app/output/result.json (skeleton, status partial). Safe to re-run.

Sources:
  *.json with a list of text paragraphs (organizer material format) -> ids kept verbatim (paragraph_id / id).
  *.pdf  -> pdftotext per page (else PyMuPDF / pypdf); ids <SRC>-p<page>-<n>; OCR (tesseract) only for pages
            without a text layer, bounded to 40 s per call. Text after a 'References' heading is kind=reference.
  *.txt / *.md / *.tex / *.html / *.xml -> blocks split on blank lines; ids <SRC>-P<n>. *.docx via python-docx.
Other JSON files (checklists, guidelines, metadata) are listed and their review items are read when present.
"""
import glob
import html
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rvlib import contract_of, case_id_of  # noqa: E402
from rvlib import (INPUT, WORK, OUTPUT, CORPUS, FIND_DIR, load_json, save_json, norm_ws, split_sentences,  # noqa: E402
                   load_profile)

T0 = time.time()
OCR_BUDGET_S = 40
HEAD_RX = re.compile(
    r"^(\d+(\.\d+)*\.?\s+|[IVX]+\.\s+)?(Abstract|Summary|Introduction|Background|Related work|Methods?|Materials and methods|"
    r"Methods and materials|Patients and methods|Experimental( section| procedures?)?|Study design|Statistical analys[ie]s|"
    r"Results( and discussion)?|Discussion|Conclusions?|Limitations|References|Bibliography|Literature cited|"
    r"Acknowledge?ments?|Funding|Author contributions|Competing interests|Conflicts? of interest|Declaration of .{0,40}|"
    r"Data availability( statement)?|Ethics( statement| approval.{0,40})?|Supplementary .{0,40}|Appendix.{0,30}|"
    r"摘要|引言|前言|方法|材料与方法|结果|讨论|结论|参考文献|致谢)\s*$", re.I)
REF_HEAD = re.compile(r"^(\d+(\.\d+)*\.?\s+)?(References|Bibliography|Literature cited|参考文献)\s*:?\s*$", re.I)
ITEM_KEYS = ("review_facets", "facets", "review_items", "check_items", "checklist", "checks", "audit_items",
             "review_scope", "focus", "focus_areas", "requirements", "review_requirements", "questions",
             "claims_to_check", "claims", "target_claims", "items", "dimensions", "criteria", "review_dimensions")


def case_json():
    return load_json(os.path.join(INPUT, "case.json"), {}) or {}


def source_meta_from_case(case):
    out, entries = {}, []
    for key in ("sources", "source", "papers", "documents", "manuscript", "materials", "corpus"):
        v = case.get(key)
        if isinstance(v, dict):
            entries.append(v)
        elif isinstance(v, list):
            entries.extend(x for x in v if isinstance(x, dict))
    for e in entries:
        f = e.get("file") or e.get("path") or e.get("filename")
        if f:
            out[os.path.basename(str(f))] = e
    return out, entries


def find_paragraph_lists(obj, depth=0):
    if depth > 4:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v[:5]) and \
                    any(any(t in x for t in ("text", "content", "paragraph", "body")) for x in v[:5]):
                yield obj, k, v
            elif isinstance(v, (dict, list)):
                yield from find_paragraph_lists(v, depth + 1)
    elif isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj[:5]) and \
                any(any(t in x for t in ("text", "content", "paragraph", "body")) for x in obj[:5]) and depth == 0:
            yield None, "paragraphs", obj
            return
        for x in obj:
            if isinstance(x, (dict, list)):
                yield from find_paragraph_lists(x, depth + 1)


def src_id_for(path, meta_by_file, obj, single, used):
    base = os.path.basename(path)
    sid = None
    if base in meta_by_file:
        e = meta_by_file[base]
        sid = e.get("paper_id") or e.get("source_id") or e.get("id")
    if not sid and isinstance(obj, dict):
        sid = obj.get("paper_id") or obj.get("source_id") or obj.get("doc_id")
    if not sid and single:
        sid = single.get("paper_id") or single.get("source_id")
    if not sid or sid in used:
        stem = re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(base)[0]).strip("_")[:24] or "SRC"
        sid = stem if stem not in used else f"{stem}_{len(used) + 1}"
    used.add(sid)
    return str(sid)


def ingest_json(obj, sid, paras, meta):
    n = 0
    for container, key, lst in find_paragraph_lists(obj):
        kind0 = "reference" if key.lower().startswith(("ref", "bib", "cit")) else "paragraph"
        for i, x in enumerate(lst, 1):
            text = x.get("text") or x.get("content") or x.get("paragraph") or x.get("body") or ""
            if isinstance(text, list):
                text = " ".join(str(t) for t in text)
            if not isinstance(text, str) or not text.strip():
                continue
            pid = x.get("paragraph_id") or x.get("ref_id") or x.get("id") or x.get("pid") or f"{sid}-{key[:1].upper()}{i:03d}"
            sec = x.get("section") or x.get("heading") or x.get("section_title") or ""
            kind = x.get("kind") or x.get("type") or kind0
            if re.match(r"(?i)^(references|bibliography|literature cited|参考文献)", str(sec)):
                kind = "reference"
            paras.append({"pid": str(pid), "source_id": sid, "page": x.get("page"), "section": str(sec), "kind": str(kind),
                          "text": text})
            n += 1
    if isinstance(obj, dict):
        for k in ("title", "doi", "authors", "journal", "year", "language", "note", "license", "version", "article_type"):
            if obj.get(k) and k not in meta:
                meta[k] = obj[k]
        if isinstance(obj.get("source"), dict):
            for k, v in obj["source"].items():
                meta.setdefault(k, v)
    return n


def pdf_pages(path):
    pages, how = [], None
    if shutil.which("pdftotext"):
        try:
            out = subprocess.run(["pdftotext", "-enc", "UTF-8", path, "-"], capture_output=True, timeout=40).stdout
            pages = out.decode("utf-8", "replace").split("\f")
            if pages and not pages[-1].strip():
                pages = pages[:-1]
            how = "pdftotext"
        except Exception:
            pages = []
    if not any(p.strip() for p in pages):
        try:
            import fitz  # PyMuPDF, optional
            pages = [pg.get_text() for pg in fitz.open(path)]
            how = "pymupdf"
        except Exception:
            pass
    if not any(p.strip() for p in pages):
        try:
            from pypdf import PdfReader  # optional
            pages = [pg.extract_text() or "" for pg in PdfReader(path).pages]
            how = "pypdf"
        except Exception:
            pass
    return pages, how


def ocr_page(path, pageno):
    if not (shutil.which("pdftoppm") and shutil.which("tesseract")):
        return None
    tmp = os.path.join(WORK, "ocr")
    os.makedirs(tmp, exist_ok=True)
    stem = os.path.join(tmp, f"{os.path.basename(path)}-{pageno}")
    try:
        subprocess.run(["pdftoppm", "-r", "200", "-f", str(pageno), "-l", str(pageno), "-png", "-singlefile", path, stem],
                       timeout=25, capture_output=True)
        r = subprocess.run(["tesseract", stem + ".png", "-", "-l", "eng+chi_sim"], timeout=30, capture_output=True)
        if r.returncode != 0:
            r = subprocess.run(["tesseract", stem + ".png", "-"], timeout=30, capture_output=True)
        return r.stdout.decode("utf-8", "replace")
    except Exception:
        return None


NUMBERED_HEADING = re.compile(
    r"^(\d{1,2}(?:\.\d{1,2}){0,3})(?:\.?\s+|、)([A-Z一-鿿][^.!?。！？;；]{1,88})$"
)


def section_heading(line):
    line = line.strip()
    standard = HEAD_RX.fullmatch(line)
    if standard:
        return standard.group(3)
    found = NUMBERED_HEADING.fullmatch(line)
    if not found:
        return ""
    number, title = found.groups()
    # Leave numerical lines such as '12 V', references, table rows and
    # numbered prose attached to the enclosing section.
    if len(title.split())>11 or re.search(r"\d\s*(?:[.%±]|\d)|^\w{1,3}\s+\d",title):
        return ""
    if re.match(r"^(?:Hz|Pa|kPa|MPa|MHz|kHz|mV|V|W|K|dB|mm|cm|nm|kg|mol)(?:\b|$)",title):
        return ""
    return number+" "+title.strip()


def split_blocks(text):
    blocks, cur = [], []
    for ln in text.replace("\r", "").split("\n"):
        if not ln.strip():
            if cur:
                blocks.append(cur)
                cur = []
        elif section_heading(ln):
            if cur:
                blocks.append(cur)
                cur = []
            blocks.append([ln.strip()])
        else:
            cur.append(ln.strip())
    if cur:
        blocks.append(cur)
    out = []
    for b in blocks:
        while b and len(b[0]) < 60 and HEAD_RX.match(b[0]):
            out.append(b[0])
            b = b[1:]
        if not b:
            continue
        s = ""
        for ln in b:
            if s.endswith("-") and ln[:1].islower():
                s = s + ln
            else:
                s = (s + " " + ln) if s else ln
        out.append(s.strip())
    merged, carry = [], ""
    for s in out:
        if section_heading(s):
            if carry:
                merged.append(carry)
                carry = ""
            merged.append(s)
            continue
        if len(s) < 40:
            carry = (carry + " " + s).strip()
            continue
        merged.append((carry + " " + s).strip() if carry else s)
        carry = ""
    if carry:
        merged.append(carry)
    return merged


def chunk(block, limit=1100):
    if len(block) <= 1600:
        return [block]
    out, cur = [], ""
    for a, b in split_sentences(block):
        sent = block[a:b].strip()
        if cur and len(cur) + len(sent) > limit:
            out.append(cur)
            cur = sent
        else:
            cur = (cur + " " + sent).strip()
    if cur:
        out.append(cur)
    return out


def split_refs(block):
    """Split a reference-list block into entries at '1.', '[1]' or 'Author A, ' starts."""
    parts = re.split(r"\s(?=\[\d{1,3}\]\s)|\s(?=\d{1,3}\.\s+[A-Z])", block)
    return [p.strip() for p in parts if p.strip()]


def ingest_pdf(path, sid, paras, meta, ocr_pages):
    pages, how = pdf_pages(path)
    meta["extraction"] = how or "none"
    meta["pages"] = len(pages)
    no_text, ocr_done = [], []
    section, in_refs, in_abs, abs_chars = "", False, False, 0
    for i, txt in enumerate(pages, 1):
        if len(txt.strip()) < 30:
            no_text.append(i)
            if len(ocr_done) < ocr_pages and time.time() - T0 < OCR_BUDGET_S:
                o = ocr_page(path, i)
                if o and o.strip():
                    txt = o
                    ocr_done.append(i)
        for j, block in enumerate(split_blocks(txt), 1):
            m = section_heading(block)
            if m:
                h = m
                if re.match(r"(?i)abstract|summary", h):
                    in_abs, abs_chars = True, 0
                elif re.match(r"(?i)introduction|background|^\d",h) or abs_chars > 3500:
                    in_abs = False
                section = f"Abstract > {h}" if in_abs and not re.match(r"(?i)abstract|summary", h) else h
                in_refs = bool(REF_HEAD.match(block))
            elif in_abs:
                abs_chars += len(block)
            elif in_refs and HEAD_RX.match(block[:60]):
                in_refs = False
            parts = split_refs(block) if in_refs else chunk(block)
            for k, part in enumerate(parts):
                suffix = "" if len(parts) == 1 else ("abcdefghijklmnopqrstuvwxyz"[k] if k < 26 else f"z{k}")
                kind = "ocr" if i in ocr_done else ("reference" if in_refs and not m else "pdf_block")
                if re.match(r"^(Fig\.?|Figure|Table|Tab\.)\s*\d+[.:|]", part):
                    kind = "caption"
                paras.append({"pid": f"{sid}-p{i:02d}-{j:02d}{suffix}", "source_id": sid, "page": i, "section": section,
                              "kind": kind, "text": part})
    meta["pages_without_text_layer"] = no_text
    meta["ocr_pages"] = ocr_done
    if not any(p.strip() for p in pages):
        meta["error"] = "no text could be extracted (no pdftotext/PyMuPDF/pypdf output, OCR unavailable or empty)"


def ingest_text(path, sid, paras, meta):
    raw = open(path, encoding="utf-8", errors="replace").read()
    low = path.lower()
    if low.endswith((".html", ".htm", ".xml")):
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        raw = re.sub(r"(?i)</(p|div|h\d|li|tr|sec|title|ref)>", "\n\n", raw)
        raw = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    j, section, in_refs = 0, "", False
    for block in split_blocks(raw):
        head = re.sub(r"^#+\s*|\\(sub)*section\*?\{|\}$", "", block).strip()
        if HEAD_RX.match(head):
            section = HEAD_RX.match(head).group(3)
            in_refs = bool(REF_HEAD.match(head))
        for part in (split_refs(block) if in_refs else chunk(block)):
            j += 1
            paras.append({"pid": f"{sid}-P{j:03d}", "source_id": sid, "page": None, "section": section,
                          "kind": "reference" if in_refs and not HEAD_RX.match(head) else "text_block", "text": part})


def ingest_docx(path, sid, paras, meta):
    try:
        import docx  # python-docx, optional
        j, section = 0, ""
        for p in docx.Document(path).paragraphs:
            if p.text.strip():
                j += 1
                if HEAD_RX.match(p.text.strip()):
                    section = HEAD_RX.match(p.text.strip()).group(3)
                paras.append({"pid": f"{sid}-P{j:03d}", "source_id": sid, "page": None, "section": section, "kind": "docx",
                              "text": p.text})
    except Exception as e:
        meta["error"] = f"docx not readable: {e}"


def review_items(case, other_json):
    """Review facets / checks / claims the case itself asks for (any shape)."""
    found = []

    def take(obj, origin):
        if isinstance(obj, str) and obj.strip():
            found.append({"origin": origin, "text": obj.strip()})
        elif isinstance(obj, list):
            for x in obj:
                take(x, origin)
        elif isinstance(obj, dict):
            txt = None
            for k in ("text", "description", "item", "facet", "name", "check", "claim", "question", "title", "requirement"):
                if isinstance(obj.get(k), str):
                    txt = obj[k]
                    break
            if txt:
                iid = obj.get("id") or obj.get("item_id") or obj.get("facet_id") or obj.get("claim_id")
                found.append({"origin": origin, "id": iid, "text": txt,
                              "extra": {k: v for k, v in obj.items() if k not in ("text", "description", "id")}})
            else:
                for k, v in obj.items():
                    if isinstance(v, (str, list)) and k not in ("case_id",):
                        take(v if isinstance(v, list) else f"{k}: {v}", origin + "." + k)
    for k in ITEM_KEYS:
        if k in case:
            take(case[k], "case.json:" + k)
    for path, obj in other_json:
        if isinstance(obj, dict):
            for k in ITEM_KEYS:
                if k in obj:
                    take(obj[k], os.path.basename(path) + ":" + k)
        elif isinstance(obj, list):
            take(obj, os.path.basename(path))
    return found[:80]


def role_for(path, meta, case):
    name = os.path.basename(path).lower()
    if re.search(r"guideline|author[_-]?guide|instructions?[_-]for|journal[_-]req|submission[_-]req|policy", name):
        return "guideline"
    if re.search(r"supp|appendix|si[_-]", name):
        return "supplement"
    if re.search(r"cited|reference[_-]?source|ref[_-]?\d|abstracts?[_-]of", name):
        return "cited_source"
    r = str(meta.get("role") or meta.get("type") or "").lower()
    if r:
        return r
    return "manuscript"


def main():
    ocr_pages = 8
    if "--ocr-pages" in sys.argv:
        ocr_pages = int(sys.argv[sys.argv.index("--ocr-pages") + 1])
    for d in (WORK, OUTPUT, FIND_DIR):
        os.makedirs(d, exist_ok=True)
    case = case_json()
    profile = load_profile()
    meta_by_file, entries = source_meta_from_case(case)
    single = entries[0] if len(entries) == 1 else None
    files = sorted(p for p in glob.glob(os.path.join(INPUT, "**", "*"), recursive=True) if os.path.isfile(p))
    paras, sources, skipped, other_json, used = [], [], [], [], set()
    for path in files:
        base = os.path.basename(path)
        low = base.lower()
        rel = os.path.relpath(path, INPUT)
        if base in ("case.json", "task.md"):
            continue
        if low.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".tif", ".tiff", ".bmp")):
            skipped.append(f"{rel} (image: the model cannot view images; use captions/text, record as not inspected)")
            continue
        meta = dict(meta_by_file.get(base, {}))
        n0 = len(paras)
        if low.endswith(".json"):
            obj = load_json(path)
            if obj is None:
                skipped.append(f"{rel} (invalid JSON)")
                continue
            if not any(True for _ in find_paragraph_lists(obj)):
                other_json.append((path, obj))
                skipped.append(f"{rel} (JSON without paragraph text: read it with cat if relevant)")
                continue
            sid = src_id_for(path, meta_by_file, obj, single if len(files) <= 4 else None, used)
            ingest_json(obj, sid, paras, meta)
        elif low.endswith(".pdf"):
            sid = src_id_for(path, meta_by_file, None, single, used)
            ingest_pdf(path, sid, paras, meta, ocr_pages)
        elif low.endswith((".txt", ".md", ".tex", ".html", ".htm", ".xml", ".csv", ".bib", ".rtf")):
            sid = src_id_for(path, meta_by_file, None, single, used)
            ingest_text(path, sid, paras, meta)
        elif low.endswith(".docx"):
            sid = src_id_for(path, meta_by_file, None, single, used)
            ingest_docx(path, sid, paras, meta)
        else:
            skipped.append(f"{rel} (unsupported type)")
            continue
        n = len(paras) - n0
        meta.pop("file", None)
        sources.append({"source_id": sid, "file": rel, "n_paragraphs": n, "role": role_for(path, meta, case),
                        "chars": sum(len(p["text"]) for p in paras[n0:]),
                        **{k: v for k, v in meta.items() if k in ("title", "doi", "authors", "journal", "year", "version", "note",
                                                                    "pages", "extraction", "pages_without_text_layer",
                                                                    "ocr_pages", "error", "language", "license", "article_type")}})
    # the largest manuscript-role source is the manuscript under review
    mans = [s for s in sources if s["role"] == "manuscript"]
    if len(mans) > 1:
        main_s = max(mans, key=lambda s: s["chars"])
        for s in mans:
            if s is not main_s:
                s["role"] = "other_source"
    supplied = {os.path.basename(s["file"]) for s in sources} | {os.path.basename(p) for p in files}
    missing = [{"declared": e.get("paper_id") or e.get("file"), "file": e.get("file"),
                "problem": "declared in case.json but not found under /input"}
               for e in entries if e.get("file") and os.path.basename(str(e["file"])) not in supplied]
    for f in case.get("supplied_files") or []:
        if isinstance(f, str) and os.path.basename(f) not in supplied:
            missing.append({"declared": f, "file": f, "problem": "listed in supplied_files but not found under /input"})
    from collections import Counter
    id_counts = Counter(p["pid"] for p in paras)
    occupied = set(id_counts)
    for paragraph in paras:
        original = paragraph["pid"]
        if id_counts[original] == 1:
            continue
        uid = f"{paragraph['source_id']}:{original}"
        suffix = 1
        while uid in occupied:
            suffix += 1
            uid = f"{paragraph['source_id']}:{original}:{suffix}"
        paragraph["original_pid"] = original
        paragraph["pid"] = uid
        occupied.add(uid)
    items = review_items(case, other_json)
    prev = load_json(CORPUS, {}) or {}
    corpus = {"case_id": case_id_of(case)[1], "started_at": prev.get("started_at") or time.time(), "sources": sources,
              "paragraphs": paras, "skipped_files": skipped, "missing_sources": missing, "case_review_items": items,
              "other_json_files": [os.path.relpath(p, INPUT) for p, _ in other_json]}
    save_json(CORPUS, corpus)
    if "--index-only" in sys.argv:
        print("Indexed", len(sources), "sources and", len(paras), "paragraphs. Workspace index:", CORPUS)
        return
    subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "finalize.py"), "--quiet"],
                   timeout=50)
    oc = contract_of(case)
    print(f"case_id={case_id_of(case)[1]}  task profile={profile.get('task_id')}  output_contract keys={list(oc)}")
    for s in sources:
        extra = f" pages={s['pages']} via={s.get('extraction')}" if s.get("pages") else ""
        if s.get("pages_without_text_layer"):
            extra += f" NO-TEXT pages={s['pages_without_text_layer']} ocr={s.get('ocr_pages')}"
        if s.get("error"):
            extra += f" ERROR={s['error']}"
        nref = sum(1 for p in paras if p["source_id"] == s["source_id"] and p["kind"] == "reference")
        print(f"SOURCE {s['source_id']} [{s['role']}]: {s['file']} paragraphs={s['n_paragraphs']} chars={s['chars']} "
              f"refs={nref}{extra} | {str(s.get('title') or '')[:80]}")
    for m in missing:
        print("MISSING:", m)
    for s in skipped:
        print("SKIPPED:", s)
    if items:
        print(f"CASE REVIEW ITEMS ({len(items)}): the case asks for these; cover every one explicitly:")
        for it in items[:25]:
            print(f"  - [{it.get('id') or '-'}] {it['text'][:200]}  ({it['origin']})")
    for k in ("task_instruction", "task_specific_interface", "review_instruction", "instructions"):
        if isinstance(case.get(k), str):
            print(f"{k}: {case[k][:900]}")
    if not paras:
        print("NO READABLE TEXT: finalize.py will set status input_error; record what was tried and stop.")
    print("skeleton result.json written; next: python3 /skills/weekly-skill/scripts/scan.py")


if __name__ == "__main__":
    main()
