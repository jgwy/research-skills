#!/usr/bin/env python3
"""Step 1: index every supplied source into paragraphs, normalise the audit claims, write a skeleton result.json.

Usage: python3 /skills/weekly-skill/scripts/ingest.py [--ocr-pages N]
Writes /app/work/corpus.json, /app/work/claims.json, /app/output/result.json (skeleton, status partial).
Prints a compact summary (sources, paragraph counts, claims). Safe to re-run.

Source handling:
  *.json with a "paragraphs" list (organizer material format) -> one paragraph per entry, ids kept verbatim.
  *.pdf -> pdftotext (poppler) per page, else PyMuPDF / pypdf; ids <SRC>-p<page>-<n>; OCR (tesseract) only when a
          page has no text layer, bounded by --ocr-pages and a 40 s wall budget per call (re-run to continue).
  *.txt / *.md / *.html / *.xml / *.docx -> paragraphs split on blank lines; ids <SRC>-P<n>.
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
from evlib import (INPUT, WORK, OUTPUT, CORPUS, CLAIMS, VERDICT_DIR, load_json, save_json, norm_ws,  # noqa: E402
                   split_sentences)

T0 = time.time()
OCR_BUDGET_S = 40


def case_json():
    return load_json(os.path.join(INPUT, "case.json"), {}) or {}


def source_meta_from_case(case):
    """Map file name -> metadata from case.json source / sources entries."""
    out, entries = {}, []
    for key in ("sources", "source", "papers", "documents", "corpus"):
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


def looks_like_claims(path, obj):
    name = os.path.basename(path).lower()
    if "claim" in name or "audit" in name or "verify" in name:
        return True
    return False


def find_paragraph_lists(obj, depth=0):
    """Yield (container_dict, list) for every list of dicts that carry text."""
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
        for x in obj:
            if isinstance(x, (dict, list)):
                yield from find_paragraph_lists(x, depth + 1)


def src_id_for(path, meta_by_file, obj, single_source, used):
    base = os.path.basename(path)
    sid = None
    if base in meta_by_file:
        e = meta_by_file[base]
        sid = e.get("paper_id") or e.get("source_id") or e.get("id")
    if not sid and isinstance(obj, dict):
        sid = obj.get("paper_id") or obj.get("source_id") or obj.get("doc_id")
    if not sid and single_source:
        sid = single_source.get("paper_id") or single_source.get("source_id")
    if not sid or sid in used:
        stem = re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(base)[0]).strip("_")[:24] or "SRC"
        sid = stem if stem not in used else f"{stem}_{len(used) + 1}"
    used.add(sid)
    return str(sid)


def ingest_json(path, obj, sid, paras, meta):
    n = 0
    for container, key, lst in find_paragraph_lists(obj):
        kind = "reference" if key.lower().startswith("ref") else "paragraph"
        for i, x in enumerate(lst, 1):
            text = x.get("text") or x.get("content") or x.get("paragraph") or x.get("body") or ""
            if not isinstance(text, str) or not text.strip():
                continue
            pid = x.get("paragraph_id") or x.get("ref_id") or x.get("id") or x.get("pid") or f"{sid}-{key[:1].upper()}{i:03d}"
            paras.append({"pid": str(pid), "source_id": sid, "page": x.get("page"), "section": x.get("section") or x.get("heading") or "",
                          "kind": x.get("kind") or kind, "text": text})
            n += 1
    for k in ("title", "doi", "authors", "journal", "year", "language", "note", "license"):
        if isinstance(obj, dict) and obj.get(k) and k not in meta:
            meta[k] = obj[k]
    if isinstance(obj, dict) and isinstance(obj.get("source"), dict):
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
    if not pages:
        try:
            import fitz  # PyMuPDF
            doc = fitz.open(path)
            pages = [pg.get_text() for pg in doc]
            how = "pymupdf"
        except Exception:
            pass
    if not pages:
        try:
            from pypdf import PdfReader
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


def split_blocks(text):
    lines = text.replace("\r", "").split("\n")
    blocks, cur = [], []
    for ln in lines:
        if not ln.strip():
            if cur:
                blocks.append(cur)
                cur = []
        else:
            cur.append(ln.strip())
    if cur:
        blocks.append(cur)
    out = []
    for b in blocks:
        s = ""
        for ln in b:
            if s.endswith("-") and ln[:1].islower():
                s = s + ln          # keep the hyphen: compound words are more common than soft hyphenation
            else:
                s = (s + " " + ln) if s else ln
        out.append(s.strip())
    # merge tiny fragments (running heads, split lines) into the following block
    merged, carry = [], ""
    for s in out:
        if len(s) < 40 and not re.match(r"^(\d+(\.\d+)*\.?\s+)?[A-Z][A-Za-z ]{2,40}$", s):
            carry = (carry + " " + s).strip()
            continue
        merged.append((carry + " " + s).strip() if carry else s)
        carry = ""
    if carry:
        merged.append(carry)
    return merged


def chunk(block, limit=1100):
    """Split an over-long block at sentence boundaries so every paragraph id stays short enough to show and cite."""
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


def ingest_pdf(path, sid, paras, meta, ocr_pages):
    pages, how = pdf_pages(path)
    meta["extraction"] = how or "none"
    meta["pages"] = len(pages)
    no_text, ocr_done = [], []
    section = ""
    head_rx = re.compile(r"^(\d+(\.\d+)*\.?\s+)?(Abstract|Introduction|Background|Methods|Materials and methods|Methods and materials|"
                         r"Experimental( section)?|Results( and discussion)?|Discussion|Conclusions?|References|Acknowledg\w*|"
                         r"Supplementary\w*|Limitations)(\s+(?=[A-Z])|$)")
    for i, txt in enumerate(pages, 1):
        if len(txt.strip()) < 30:
            no_text.append(i)
            if len(ocr_done) < ocr_pages and time.time() - T0 < OCR_BUDGET_S:
                o = ocr_page(path, i)
                if o and o.strip():
                    txt = o
                    ocr_done.append(i)
        for j, block in enumerate(split_blocks(txt), 1):
            m = head_rx.match(block)
            if m:
                section = m.group(3)
            parts = chunk(block)
            for m, part in enumerate(parts):
                suffix = "" if len(parts) == 1 else "abcdefghijklmnopqrstuvwxyz"[min(m, 25)]
                paras.append({"pid": f"{sid}-p{i:02d}-{j:02d}{suffix}", "source_id": sid, "page": i, "section": section,
                              "kind": "ocr" if i in ocr_done else "pdf_block", "text": part})
    meta["pages_without_text_layer"] = no_text
    meta["ocr_pages"] = ocr_done
    if not pages:
        meta["error"] = "no text could be extracted (no pdftotext/PyMuPDF/pypdf output)"


def ingest_text(path, sid, paras, meta):
    raw = open(path, encoding="utf-8", errors="replace").read()
    if path.lower().endswith((".html", ".htm", ".xml")):
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        raw = re.sub(r"(?i)</(p|div|h\d|li|tr|sec|title)>", "\n\n", raw)
        raw = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    j = 0
    for block in split_blocks(raw):
        for part in chunk(block):
            j += 1
            paras.append({"pid": f"{sid}-P{j:03d}", "source_id": sid, "page": None, "section": "", "kind": "text_block", "text": part})


def ingest_docx(path, sid, paras, meta):
    try:
        import docx
        d = docx.Document(path)
        j = 0
        for p in d.paragraphs:
            if p.text.strip():
                j += 1
                paras.append({"pid": f"{sid}-P{j:03d}", "source_id": sid, "page": None, "section": "", "kind": "docx", "text": p.text})
    except Exception as e:
        meta["error"] = f"docx not readable: {e}"


def extract_claims(case, claim_files):
    """Normalise claims from claims files (any shape) or case.json fields."""
    raw = []
    for path, obj in claim_files:
        raw.extend(_claim_items(obj, os.path.basename(path)))
    if not raw:
        for k in ("claims_to_verify", "claims", "audit_claims", "statements", "questions"):
            if case.get(k):
                raw.extend(_claim_items(case[k], "case.json:" + k))
    out, seen = [], set()
    for i, (item, origin) in enumerate(raw, 1):
        if isinstance(item, str):
            item = {"text": item}
        text = None
        for k in ("claim", "text", "statement", "claim_text", "assertion", "sentence", "question", "content"):
            if isinstance(item.get(k), str) and item[k].strip():
                text = item[k].strip()
                break
        if not text:
            continue
        cid = str(item.get("claim_id") or item.get("id") or item.get("cid") or f"C{i:02d}")
        if cid in seen:
            cid = f"{cid}_{i}"
        seen.add(cid)
        cited = item.get("cited_sources") or item.get("cited_source") or item.get("source_id") or item.get("sources") or \
            item.get("citation") or item.get("cites") or item.get("reference")
        extra = {k: v for k, v in item.items() if k not in ("claim", "text", "statement", "claim_text", "assertion", "sentence",
                                                              "question", "content", "claim_id", "id", "cid", "cited_sources", "cited_source",
                                                              "source_id", "sources", "citation", "cites", "reference")}
        out.append({"claim_id": cid, "text": text, "cited_sources": cited, "origin": origin, "extra": extra})
    return out


def _claim_items(obj, origin):
    items = []
    if isinstance(obj, list):
        items = [(x, origin) for x in obj if isinstance(x, (dict, str))]
    elif isinstance(obj, dict):
        for k in ("claims", "audit_claims", "claims_to_verify", "items", "statements", "questions", "audit_items"):
            if isinstance(obj.get(k), list):
                return [(x, origin) for x in obj[k] if isinstance(x, (dict, str))]
        for v in obj.values():
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                return [(x, origin) for x in v]
        if any(k in obj for k in ("claim", "text", "statement")):
            items = [(obj, origin)]
        elif obj and all(isinstance(v, str) for v in obj.values()):
            items = [({"claim_id": k, "text": v}, origin) for k, v in obj.items() if k not in ("case_id", "note", "instructions")]
        elif obj and all(isinstance(v, dict) for v in obj.values()):
            items = [(dict(v, claim_id=v.get("claim_id") or k), origin) for k, v in obj.items()]
    return items


def main():
    ocr_pages = 6
    if "--ocr-pages" in sys.argv:
        ocr_pages = int(sys.argv[sys.argv.index("--ocr-pages") + 1])
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    os.makedirs(VERDICT_DIR, exist_ok=True)
    case = case_json()
    meta_by_file, entries = source_meta_from_case(case)
    single = entries[0] if len(entries) == 1 else None
    files = sorted(p for p in glob.glob(os.path.join(INPUT, "**", "*"), recursive=True) if os.path.isfile(p))
    paras, sources, claim_files, skipped, used = [], [], [], [], set()
    for path in files:
        base = os.path.basename(path)
        low = base.lower()
        if base in ("case.json", "task.md") or low.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".tif", ".tiff")):
            if low.endswith((".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".svg")):
                skipped.append(f"{os.path.relpath(path, INPUT)} (image: inspect via OCR/metadata only)")
            continue
        if low.endswith(".json"):
            obj = load_json(path)
            if obj is None:
                skipped.append(f"{base} (invalid JSON)")
                continue
            if looks_like_claims(path, obj):
                claim_files.append((path, obj))
                continue
            if not any(True for _ in find_paragraph_lists(obj)):
                skipped.append(f"{base} (JSON without paragraph text; read it directly if relevant)")
                continue
            sid = src_id_for(path, meta_by_file, obj, single if len(files) <= 4 else None, used)
            meta = dict(meta_by_file.get(base, {}))
            n = ingest_json(path, obj, sid, paras, meta)
        elif low.endswith(".pdf"):
            sid = src_id_for(path, meta_by_file, None, single, used)
            meta = dict(meta_by_file.get(base, {}))
            n0 = len(paras)
            ingest_pdf(path, sid, paras, meta, ocr_pages)
            n = len(paras) - n0
        elif low.endswith((".txt", ".md", ".html", ".htm", ".xml", ".csv")):
            sid = src_id_for(path, meta_by_file, None, single, used)
            meta = dict(meta_by_file.get(base, {}))
            n0 = len(paras)
            ingest_text(path, sid, paras, meta)
            n = len(paras) - n0
        elif low.endswith(".docx"):
            sid = src_id_for(path, meta_by_file, None, single, used)
            meta = dict(meta_by_file.get(base, {}))
            n0 = len(paras)
            ingest_docx(path, sid, paras, meta)
            n = len(paras) - n0
        else:
            skipped.append(f"{base} (unsupported type)")
            continue
        meta.pop("file", None)
        sources.append({"source_id": sid, "file": os.path.relpath(path, INPUT), "n_paragraphs": n,
                        **{k: v for k, v in meta.items() if k in ("title", "doi", "authors", "journal", "year", "availability",
                                                                    "note", "pages", "extraction", "pages_without_text_layer",
                                                                    "ocr_pages", "error", "paper_id", "language")}})
    # declared sources that were not supplied as files
    supplied = {s["file"] for s in sources}
    missing = []
    for e in entries:
        f = e.get("file")
        if f and os.path.basename(str(f)) not in {os.path.basename(x) for x in supplied}:
            missing.append({"declared": e.get("paper_id") or f, "file": f, "problem": "declared in case.json but not found under /input"})
    claims = extract_claims(case, claim_files)
    prev = load_json(CORPUS, {}) or {}
    corpus = {"case_id": case.get("case_id"), "started_at": prev.get("started_at") or time.time(), "sources": sources, "paragraphs": paras, "skipped_files": skipped,
              "missing_sources": missing, "claim_files": [os.path.relpath(p, INPUT) for p, _ in claim_files]}
    save_json(CORPUS, corpus)
    save_json(CLAIMS, {"case_id": case.get("case_id"), "claims": claims})
    # skeleton result so a cap hit never leaves the output empty
    if not os.path.exists(os.path.join(OUTPUT, "result.json")):
        subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "finalize.py"), "--quiet"],
                       timeout=50)
    print(f"case_id={case.get('case_id')}  output_contract keys={list((case.get('output_contract') or {}).keys())}")
    for s in sources:
        extra = ""
        if s.get("pages"):
            extra = f" pages={s['pages']} via={s.get('extraction')}"
            if s.get("pages_without_text_layer"):
                extra += f" NO-TEXT pages={s['pages_without_text_layer']} ocr={s.get('ocr_pages')}"
        print(f"SOURCE {s['source_id']}: {s['file']} paragraphs={s['n_paragraphs']}{extra} | {str(s.get('title') or '')[:90]}"
              + (f" | availability={s['availability']}" if s.get('availability') else "") + (f" | note={s['note']}" if s.get('note') else ""))
    for m in missing:
        print("MISSING SOURCE:", m)
    for s in skipped:
        print("SKIPPED:", s)
    print(f"claim files: {corpus['claim_files'] or 'NONE (claims taken from case.json)'}; claims={len(claims)}")
    for c in claims:
        cs = c['cited_sources']
        print(f"  {c['claim_id']}: {c['text'][:220]}" + (f"  [cites {cs}]" if cs else ""))
    if not claims:
        print("WARNING: no claims found. Read /input/case.json task_instruction and any JSON under /input; then write "
              "/app/work/claims.json as {\"claims\":[{\"claim_id\":..,\"text\":..}]} yourself.")
    print("skeleton result.json written; next: python3 /skills/weekly-skill/scripts/search.py --claim <ID>")


if __name__ == "__main__":
    main()
