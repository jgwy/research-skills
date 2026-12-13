"""Source ingestion (JSON, PDF, DOCX, JATS/XML, text) into a sentence-level index; provenance metadata; init.

Part of npkit (see npkit.py for the command-line interface). Python 3 standard library only."""
import html
import json
import os
import re
import subprocess
import zipfile
from collections import Counter

from np_util import (Paths, VERSION, find_case_json, has_cjk, now_iso, read_text, sentence_spans, which,
                     write_json, write_text)

TEXT_KEYS = ("text", "content", "paragraph", "body", "value", "caption", "sentence", "markdown", "html", "table", "raw")
ID_KEYS = ("paragraph_id", "para_id", "block_id", "ref_id", "reference_id", "id", "pid", "source_id", "anchor", "uid", "key")
SEC_KEYS = ("section", "section_title", "heading", "header", "sec", "path", "title_path", "part")
PAGE_KEYS = ("page", "page_no", "page_number", "pages")
TYPE_KEYS = ("type", "kind", "block_type", "role", "category")
META_KEYS = {"title": ("title", "paper_title", "article_title"), "authors": ("authors", "author", "creators", "author_list"),
             "year": ("year", "publication_year", "pub_year"), "date": ("date", "published", "publication_date", "pub_date"),
             "journal": ("journal", "venue", "container_title", "source_title", "publisher"),
             "doi": ("doi",), "url": ("source_url", "url", "link"), "version": ("version", "paper_version", "article_version"),
             "material_version": ("material_version", "case_input_version"),
             "license": ("license", "licence", "copyright"), "paper_id": ("paper_id", "pmid", "pmcid", "arxiv_id")}


def _first(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    return None


def _textify(v):
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        if v and all(isinstance(r, list) for r in v):
            return "\n".join(" | ".join(str(c) for c in r) for r in v)
        return "\n".join(_textify(x) for x in v)
    if isinstance(v, dict):
        return "; ".join("%s: %s" % (k, _textify(x)) for k, x in v.items())
    return "" if v is None else str(v)


def _blocks_from_json(obj, src, out, path="$", sec_hint=""):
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
                out.append({"id": str(_first(x, ID_KEYS) or k), "text": txt.strip(), "section": str(_first(x, SEC_KEYS) or sec_hint),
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
                bid, sec, typ = _first(x, ID_KEYS), _first(x, SEC_KEYS), _first(x, TYPE_KEYS)
                if isinstance(sec, list):
                    sec = " > ".join(map(str, sec))
                out.append({"id": str(bid) if bid is not None else None, "text": txt.strip(), "section": str(sec) if sec else "",
                            "type": str(typ) if typ else "", "page": _first(x, PAGE_KEYS), "file": src,
                            "jpath": "%s[%d]" % (path, i)})
            return
        for i, x in enumerate(obj):
            _blocks_from_json(x, src, out, "%s[%d]" % (path, i), sec_hint)
    elif isinstance(obj, dict):
        h = obj.get("heading") or obj.get("section")
        hint = h if isinstance(h, str) else sec_hint
        for k, v in obj.items():
            if isinstance(v, (list, dict)):
                _blocks_from_json(v, src, out, "%s.%s" % (path, k), hint)
            elif isinstance(v, str) and k.lower() in ("abstract", "full_text", "fulltext", "body_text", "text") and len(v) > 200:
                for j, para in enumerate(re.split(r"\n\s*\n", v)):
                    if para.strip():
                        out.append({"id": None, "text": para.strip(), "section": k, "type": "paragraph",
                                    "page": None, "file": src, "jpath": "%s.%s#%d" % (path, k, j)})


def _string_leaves(obj, src, out, path="$"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            _string_leaves(v, src, out, "%s.%s" % (path, k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _string_leaves(v, src, out, "%s[%d]" % (path, i))
    elif isinstance(obj, str) and len(obj.strip()) > 40 and not re.match(r"^(https?://|[0-9a-f]{40,})", obj.strip()):
        out.append({"id": None, "text": obj.strip(), "section": path, "type": "json_string", "page": None, "file": src, "jpath": path})


def _pdf_pages(path, notes):
    tool = which("pdftotext")
    if tool:
        try:
            r = subprocess.run([tool, "-enc", "UTF-8", path, "-"], capture_output=True, timeout=90)
            return r.stdout.decode("utf-8", "replace").split("\f")
        except Exception as exc:  # noqa
            notes.append("pdftotext failed on %s: %s" % (path, exc))
    try:
        import fitz  # type: ignore
        return [pg.get_text() for pg in fitz.open(path)]
    except Exception:
        pass
    try:
        from pypdf import PdfReader  # type: ignore
        return [pg.extract_text() or "" for pg in PdfReader(path).pages]
    except Exception as exc:
        notes.append("no PDF text extractor worked for %s (%s)" % (path, exc))
        return None


def _ocr_pages(path, npages, notes, budget_s=150):
    """OCR fallback for scanned PDFs (pdftoppm + tesseract), time-boxed."""
    import time
    if not (which("pdftoppm") and which("tesseract")):
        notes.append("scanned PDF and no pdftoppm/tesseract: OCR impossible; material marked unreadable")
        return None
    t0, pages = time.time(), []
    tmp = "/tmp/npkit_ocr"
    os.makedirs(tmp, exist_ok=True)
    for i in range(1, npages + 1):
        if time.time() - t0 > budget_s:
            notes.append("OCR stopped at page %d/%d (time box %ds); remaining pages not read" % (i - 1, npages, budget_s))
            break
        png = os.path.join(tmp, "p%d" % i)
        subprocess.run(["pdftoppm", "-r", "200", "-gray", "-png", "-f", str(i), "-l", str(i), "-singlefile", path, png],
                       capture_output=True, timeout=60)
        r = subprocess.run(["tesseract", png + ".png", "-", "-l", "eng+chi_sim"], capture_output=True, timeout=60)
        pages.append(r.stdout.decode("utf-8", "replace"))
    notes.append("OCR used for %s (%d pages): quotes from OCR text may contain recognition errors" % (path, len(pages)))
    return pages


def _pdf_blocks(path, src, notes):
    pages = _pdf_pages(path, notes)
    if pages is None:
        return [], None
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    if sum(len(x.strip()) for x in pages) < 100 * max(1, len(pages)):
        notes.append("PDF %s has almost no text layer (%d chars / %d pages): scanned?" % (src, sum(len(x) for x in pages), len(pages)))
        ocr = _ocr_pages(path, len(pages), notes)
        if ocr:
            pages = ocr
    cnt = Counter()

    def key(line):
        return re.sub(r"\d+", "#", line.strip())
    for ptxt in pages:
        cnt.update(set(key(l) for l in ptxt.splitlines() if l.strip()))
    rep = {k for k, v in cnt.items() if v >= 3 and len(pages) >= 4}
    blocks, section = [], ""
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
        for l in lines:
            st = l.strip()
            if not st:
                flush()
                continue
            heading = (len(st) < 60 and not re.search(r"[.,;:]$", st) and st[:1].isupper() and len(st.split()) <= 8
                       and not cur and not re.match(r"^(table|fig)", st, re.I) and not re.search(r"\d{3,}", st))
            if heading:
                flush()
                section = st
                continue
            cur.append(st)
            if re.search(r"[.!?:)\]]$", st) and len(st) < 0.8 * med:
                flush()
        flush()
        merged = []
        for sec, para in paras:
            if merged and len(para) < 40 and (len(merged[-1][1]) < 40 or merged[-1][2]):
                merged[-1] = (merged[-1][0], merged[-1][1] + " | " + para, True)
            else:
                merged.append((sec, para, False))
        k = 0
        for sec, para, frag in merged:
            para = re.sub(r"(\w)- (\w)", r"\1-\2", para)
            if len(para) < 2:
                continue
            k += 1
            blocks.append({"id": None, "text": para, "section": sec, "type": "table_fragment" if frag else "pdf_paragraph",
                           "page": pno, "para_on_page": k, "file": src})
    return blocks, pages


def _layout_blocks(path, src, pages):
    """Column-preserving text of every PDF page that holds a table: quotable table rows (role table_layout)."""
    tool = which("pdftotext")
    out = []
    if not tool:
        return out
    stem = re.sub(r"[^A-Za-z0-9]+", "", os.path.splitext(os.path.basename(src))[0])[:12] or "SRC"
    for pno, ptxt in enumerate(pages, 1):
        # "Table 2", "TABLE II" (IEEE Roman numerals), "Table S1", "表 2"
        if not re.search(r"\b(?:Table|TABLE)\s+(?:S?\d+|[IVXL]+\b)|\u8868\s*\d", ptxt):
            continue
        try:
            r = subprocess.run([tool, "-layout", "-enc", "UTF-8", "-f", str(pno), "-l", str(pno), path, "-"], capture_output=True, timeout=30)
        except Exception:
            continue
        txt = re.sub(r"[ \t]+\n", "\n", r.stdout.decode("utf-8", "replace"))
        txt = re.sub(r" {4,}", "   ", txt).strip()
        if txt:
            out.append({"id": "%s-p%d-layout" % (stem, pno), "text": txt, "section": "page %d layout (tables)" % pno,
                        "type": "table_layout", "page": pno, "file": src})
    return out


def _docx_blocks(path, src, notes):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
    except Exception as exc:
        notes.append("cannot read DOCX %s: %s" % (src, exc))
        return []
    out = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        t = html.unescape("".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))).strip()
        if t:
            out.append({"id": None, "text": t, "section": "", "type": "docx_paragraph", "page": None, "file": src})
    return out


def _xml_blocks(path, src, notes):
    txt = read_text(path)
    out, sec = [], ""
    for m in re.finditer(r"<title>(.*?)</title>|<p[ >](.*?)</p>", txt, flags=re.S):
        if m.group(1) is not None:
            sec = re.sub(r"<[^>]+>", "", m.group(1)).strip()
            continue
        t = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m.group(2)))).strip()
        if t:
            out.append({"id": None, "text": t, "section": sec, "type": "xml_paragraph", "page": None, "file": src})
    return out


TEXT_EXT = {".txt", ".md", ".markdown", ".rst", ".tex", ".bib", ".ris", ".csv", ".tsv", ".html", ".htm"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif", ".bmp", ".webp", ".svg"}


def classify_block(b):
    sec = (b.get("section") or "").lower()
    t = b["text"]
    tl = t.lower()
    kind = str(b.get("type") or "").lower()
    if kind == "table_layout":
        return "table_layout"
    if kind in ("table", "table_fragment") or re.match(r"^\s*table\s*\d", tl) or t.count("|") > 6:
        return "table"
    if kind in ("figure", "figure_caption", "caption") or re.match(r"^\s*(fig\.?|figure)\s*\d", tl):
        return "figure_caption"
    if any(k in sec for k in ("reference", "bibliograph", "参考文献")):
        return "reference_entry"
    for keys, role in ((("abstract", "摘要", "summary"), "abstract"), (("method", "material", "experimental", "procedure", "方法", "材料"), "methods"),
                       (("result", "结果"), "results"), (("discussion", "conclusion", "讨论", "结论"), "discussion"),
                       (("introduction", "background", "引言", "背景"), "introduction")):
        if any(k in sec for k in keys):
            return role
    return kind or "text"


CIT_RE = re.compile(r"\[(\d+(?:\s*[-,\u2013]\s*\d+)*)\]|\(([A-Z][A-Za-z\-]+(?: et al\.)?,? (?:19|20)\d\d[a-z]?)\)")


def build_index(p, case, case_path, notes):
    blocks, artifacts, skipped, pdf_pages = [], [], [], {}
    material_dicts = []
    for root, dirs, files in os.walk(p.input):
        dirs.sort()
        for f in sorted(files):
            full = os.path.join(root, f)
            rel = os.path.relpath(full, p.input)
            if os.path.abspath(full) == os.path.abspath(case_path or ""):
                continue
            if f.lower() in ("task.md", "instruction.md") and root == p.input:
                skipped.append({"file": rel, "reason": "task statement, not source material"})
                continue
            ext = os.path.splitext(f)[1].lower()
            size = os.path.getsize(full)
            try:
                if ext == ".json":
                    obj = json.loads(read_text(full))
                    if isinstance(obj, dict):
                        material_dicts.append((rel, obj))
                    got = []
                    _blocks_from_json(obj, rel, got)
                    if not got:
                        _string_leaves(obj, rel, got)
                    if got:
                        blocks.extend(got)
                    else:
                        artifacts.append({"file": rel, "kind": "json (no text blocks)", "bytes": size})
                elif ext == ".jsonl":
                    got = []
                    _blocks_from_json([json.loads(l) for l in read_text(full).splitlines() if l.strip()], rel, got)
                    blocks.extend(got)
                elif ext == ".pdf":
                    got, pages = _pdf_blocks(full, rel, notes)
                    blocks.extend(got)
                    if pages:
                        pdf_pages[rel] = pages
                        blocks.extend(_layout_blocks(full, rel, pages))
                    artifacts.append({"file": rel, "kind": "pdf", "bytes": size, "pages": len(pages or [])})
                elif ext == ".docx":
                    blocks.extend(_docx_blocks(full, rel, notes))
                elif ext in (".xml", ".nxml"):
                    blocks.extend(_xml_blocks(full, rel, notes))
                elif ext in TEXT_EXT:
                    txt = read_text(full)
                    if ext in (".csv", ".tsv"):
                        blocks.append({"id": None, "text": txt.strip()[:20000], "section": rel, "type": "table", "page": None, "file": rel})
                    else:
                        for para in re.split(r"\n\s*\n", txt):
                            if para.strip():
                                blocks.append({"id": None, "text": para.strip(), "section": "", "type": "text_paragraph", "page": None, "file": rel})
                elif ext in IMG_EXT:
                    artifacts.append({"file": rel, "kind": "image (model cannot view images; use captions/OCR)", "bytes": size})
                else:
                    skipped.append({"file": rel, "reason": "unsupported format %s" % (ext or "(none)")})
            except Exception as exc:
                skipped.append({"file": rel, "reason": "read error: %s" % exc})
    if isinstance(case, dict):
        got = []
        for k, v in case.items():
            if k in ("output_contract", "task_instruction", "source", "organizer_supplied_scope") or k.startswith("organizer"):
                continue
            if isinstance(v, (list, dict)):
                _blocks_from_json(v, "case.json", got, "$." + k)
        blocks.extend(got)
    seen, counters = {}, {}
    for b in blocks:
        if not b.get("id"):
            stem = re.sub(r"[^A-Za-z0-9]+", "", os.path.splitext(os.path.basename(b["file"]))[0])[:12] or "SRC"
            if b.get("page"):
                b["id"] = "%s-p%s-%02d" % (stem, b["page"], b.get("para_on_page") or 0)
            else:
                counters[stem] = counters.get(stem, 0) + 1
                b["id"] = "%s-B%03d" % (stem, counters[stem])
        if b["id"] in seen:
            seen[b["id"]] += 1
            b["id"] = "%s#%d" % (b["id"], seen[b["id"]])
        else:
            seen[b["id"]] = 0
        b["chars"] = len(b["text"])
        b["sentences"] = sentence_spans(b["text"])
        b["role_hint"] = classify_block(b)
        b["cites_others"] = bool(CIT_RE.search(b["text"]))
    return blocks, artifacts, skipped, pdf_pages, material_dicts


def _meta_field(val, origin):
    return {"value": val, "origin": origin}


# DOI prefix / URL host -> journal. Used only when no file states the journal; the origin says it is derived.
JOURNAL_DOI = (("10.1371/journal.pone.", "PLOS ONE"), ("10.1371/journal.pbio.", "PLOS Biology"),
               ("10.1371/journal.pmed.", "PLOS Medicine"), ("10.1371/journal.pcbi.", "PLOS Computational Biology"),
               ("10.1371/journal.pgen.", "PLOS Genetics"), ("10.1371/journal.ppat.", "PLOS Pathogens"),
               ("10.1371/journal.pntd.", "PLOS Neglected Tropical Diseases"), ("10.1371/journal.pclm.", "PLOS Climate"),
               ("10.1371/journal.pwat.", "PLOS Water"), ("10.1371/journal.pdig.", "PLOS Digital Health"),
               ("10.1371/journal.pgph.", "PLOS Global Public Health"), ("10.7554/elife.", "eLife"),
               ("10.1038/s41586-", "Nature"), ("10.1038/s41467-", "Nature Communications"),
               ("10.1038/s41598-", "Scientific Reports"), ("10.1126/science.", "Science"),
               ("10.1126/sciadv.", "Science Advances"), ("10.1073/pnas.", "PNAS"), ("10.48550/arxiv.", "arXiv (preprint)"))
JOURNAL_HOST = (("journals.plos.org/plosone", "PLOS ONE"), ("elifesciences.org", "eLife"), ("arxiv.org", "arXiv (preprint)"))


def journal_from_identifiers(meta):
    doi = str((meta.get("doi") or {}).get("value") or "").lower()
    url = str((meta.get("url") or {}).get("value") or "").lower()
    for pre, name in JOURNAL_DOI:
        if doi.startswith(pre):
            return _meta_field(name, "derived from the DOI prefix %s (%s); the journal name itself is not printed in the material"
                               % (pre.rstrip("."), (meta.get("doi") or {}).get("origin")))
    for host, name in JOURNAL_HOST:
        if host in url:
            return _meta_field(name, "derived from the source URL host (%s); the journal name itself is not printed in the material"
                               % (meta.get("url") or {}).get("origin"))
    return None


def extract_metadata(case, material_dicts, blocks, pdf_pages):
    """Provenance metadata with the origin of every value; absent values are 'not_reported', never guessed."""
    meta = {}
    src = case.get("source") if isinstance(case.get("source"), dict) else {}
    srcs = case.get("sources") if isinstance(case.get("sources"), list) else []
    for field, keys in META_KEYS.items():
        v = _first(src, keys) if src else None
        if v is not None:
            meta[field] = _meta_field(v, "case.json:source.%s" % next(k for k in keys if k in src))
    for rel, d in material_dicts:
        for field, keys in META_KEYS.items():
            if field in meta:
                continue
            v = _first(d, keys)
            if v is not None and not isinstance(v, (dict,)) and (field != "title" or isinstance(v, str)):
                meta[field] = _meta_field(v, "%s:%s" % (rel, next(k for k in keys if k in d)))
        for sub in ("source", "metadata", "meta", "paper", "article", "bibliographic"):
            if isinstance(d.get(sub), dict):
                for field, keys in META_KEYS.items():
                    v = _first(d[sub], keys)
                    if field not in meta and v is not None:
                        meta[field] = _meta_field(v, "%s:%s.%s" % (rel, sub, next(k for k in keys if k in d[sub])))
    # PDF front matter / citation line
    for rel, pages in pdf_pages.items():
        front = "\n".join(pages[:2])
        flat = re.sub(r"\s+", " ", front)
        m = re.search(r"Citation:\s*(.+?\(((?:19|20)\d\d)\).+?)(?:doi|DOI|https?:|Editor:|Received:)", flat)
        if m:
            cit = m.group(1).strip()
            meta.setdefault("citation_line", _meta_field(cit, "%s p.1 'Citation:' line" % rel))
            meta.setdefault("year", _meta_field(m.group(2), "%s p.1 citation line" % rel))
            au = cit.split("(%s)" % m.group(2))[0].strip().rstrip(".")
            meta.setdefault("authors", _meta_field(au, "%s p.1 citation line (as printed, may end with 'et al.')" % rel))
            jm = re.search(r"\)\s*.+?\.\s*([A-Z][A-Za-z .&]+?\s*\d+\s*\(\d+\)\s*:?\s*\w+)", cit)
            if jm:
                meta.setdefault("journal", _meta_field(jm.group(1).strip(), "%s p.1 citation line" % rel))
        head = re.split(r"\n\s*(?:Abstract|ABSTRACT|Citation:|1\s+[A-Z][a-z]+ [A-Z])", pages[0])[0]
        names = re.findall(r"([A-Z][a-zA-Z'À-ſ\-]+(?:[ \t]+[A-Z]\.)*(?:[ \t]+[A-Z][a-zA-Z'À-ſ\-]+)+)[ \t]?\d+(?:,[ \t]?\d+)*[ \t]?[*†‡]?", head)
        if len(names) >= 2:
            meta.setdefault("authors_full", _meta_field(names, "%s p.1 author line (affiliation markers removed)" % rel))
        m = re.search(r"\b(10\.\d{4,9}/[^\s\"<>,;]+)", flat)
        if m:
            meta.setdefault("doi", _meta_field(m.group(1).rstrip("."), "%s p.1-2 text" % rel))
        for lab, fld in (("Published", "date"), ("Received", "received"), ("Accepted", "accepted")):
            m = re.search(r"%s:\s*([A-Z][a-z]+ \d{1,2}, (?:19|20)\d\d)" % lab, flat)
            if m:
                meta.setdefault(fld, _meta_field(m.group(1), "%s p.1 '%s:'" % (rel, lab)))
        m = re.search(r"Copyright:?\s*\u00a9\s*((?:19|20)\d\d)\s*([^.]+)\.", flat)
        if m:
            meta.setdefault("license", _meta_field("\u00a9 %s %s" % (m.group(1), m.group(2).strip()), "%s p.1 Copyright line" % rel))
        if re.search(r"Creative Commons Attribution", flat):
            meta.setdefault("license_terms", _meta_field("Creative Commons Attribution License (as printed)", "%s p.1" % rel))
        if "title" not in meta:
            lines = [l.strip() for l in pages[0].splitlines() if l.strip()][:12]
            meta["title_guess"] = _meta_field(" ".join(lines[1:4]), "%s p.1 first lines (heuristic; confirm)" % rel)
    if srcs:
        meta["additional_sources"] = _meta_field(srcs, "case.json:sources")
    if "year" not in meta and "date" in meta:
        m = re.search(r"(19|20)\d\d", str(meta["date"]["value"]))
        if m:
            meta["year"] = _meta_field(m.group(0), meta["date"]["origin"] + " (year part)")
    if "material_version" not in meta:
        v = _first(case, META_KEYS["material_version"])
        if v is not None:
            meta["material_version"] = _meta_field(v, "case.json:%s" % next(k for k in META_KEYS["material_version"] if k in case))
    if "material_version" in meta:
        meta["material_version"]["origin"] += " (version of the supplied input material, not of the paper)"
    if "journal" not in meta:
        j = journal_from_identifiers(meta)
        if j:
            meta["journal"] = j
    if "url" not in meta and "doi" in meta:
        meta["resolver_url"] = _meta_field("https://doi.org/" + str(meta["doi"]["value"]), "derived from doi (not fetched)")
    for f in ("title", "authors", "year", "journal", "doi", "version"):
        if f not in meta:
            meta[f] = _meta_field(None, "not_reported in the supplied material")
    if meta["version"]["value"] is None:
        meta["version"]["origin"] = ("not_reported: the material does not state the paper's version (preprint / accepted / "
                                     "version of record); the input material version is recorded as material_version")
    return meta


def scope_ids(case, idx_ids):
    """Paragraph ids the organiser marks as required (any list of strings that are block ids)."""
    req = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            if o and all(isinstance(x, str) for x in o):
                req.extend(x for x in o if x in idx_ids)
            else:
                for v in o:
                    walk(v)
    for k, v in case.items():
        if k.startswith("organizer") or k in ("scope", "required", "targets", "target_paragraphs", "focus"):
            walk(v)
    out = []
    for x in req:
        if x not in out:
            out.append(x)
    return out


def contract_keys(case):
    contract = case.get("output_contract")
    if isinstance(contract, list):
        contract = {str(k): "" for k in contract}
    elif isinstance(contract, str):
        contract = {k.strip(): "" for k in re.split(r"[,;\s]+", contract) if k.strip()}
    elif not isinstance(contract, dict):
        contract = {}
    keys = list(contract.keys()) or ["case_id", "status", "result", "claims", "uncertainties"]
    if "case_id" not in keys:
        keys.insert(0, "case_id")
    return keys, contract


def cmd_init(a):
    p = Paths(a)
    for d in (p.np, p.out, p.adir):
        os.makedirs(d, exist_ok=True)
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
        case = {"_raw_case": case}
    keys, contract = contract_keys(case)
    blocks, artifacts, skipped, pdf_pages, mdicts = build_index(p, case, case_path, notes)
    if not blocks:
        present = [x["file"] for x in artifacts] + [x["file"] for x in skipped]
        notes.append("material files present but no readable text in them: %s" % ", ".join(present) if present
                     else "no material file besides case.json/task.md under %s" % p.input)
    write_json(p.index, blocks)
    idx_ids = {b["id"] for b in blocks}
    meta = extract_metadata(case, mdicts, blocks, pdf_pages)
    req = scope_ids(case, idx_ids)
    ti = case.get("task_instruction", "") or ""
    lang = "zh" if has_cjk(ti) else "en"
    src_lang = "zh" if sum(has_cjk(b["text"]) for b in blocks) > len(blocks) / 2 else "en"
    roles = Counter(b["role_hint"] for b in blocks)
    status_hint = "ok"
    if not blocks:
        status_hint = "input_error: no readable source text (see notes); deliver an honest input_error result"
    write_json(p.meta, {"case_id": case.get("case_id"), "case_path": case_path, "contract_keys": keys, "contract": contract,
                        "lang": lang, "source_lang": src_lang, "n_blocks": len(blocks), "artifacts": artifacts,
                        "skipped": skipped, "notes": notes, "metadata": meta, "required_ids": req,
                        "kit_version": VERSION, "init_at": now_iso(), "status_hint": status_hint})
    organizer = {k: v for k, v in case.items() if k.startswith("organizer") or k in ("constraints", "requirements", "scope")}
    br = ["# Case brief (npkit init %s)" % VERSION, "",
          "- case_id: %s | instruction language: %s | source language: %s" % (case.get("case_id"), lang, src_lang),
          "- output_contract keys: %s" % ", ".join(keys),
          "- indexed blocks: %d (%d sentences) from %d file(s); roles: %s" % (
              len(blocks), sum(len(b["sentences"]) for b in blocks), len({b['file'] for b in blocks}), dict(roles)),
          "- artifacts: %s" % (json.dumps(artifacts, ensure_ascii=False) if artifacts else "none"),
          "- skipped: %s" % (json.dumps(skipped, ensure_ascii=False) if skipped else "none"),
          "- extraction notes: %s" % ("; ".join(notes) if notes else "none"),
          "- status hint: %s" % status_hint, "",
          "## task_instruction", "", ti or "(missing)", "",
          "## output_contract", "", json.dumps(contract, ensure_ascii=False), "",
          "## provenance metadata found (origin of each value; null = not reported: never fill from memory)", ""]
    br += ["- %s: %s  <- %s" % (k, json.dumps(v["value"], ensure_ascii=False)[:200], v["origin"]) for k, v in meta.items()]
    br.append("")
    if organizer:
        br += ["## organizer block (binding scope)", "", json.dumps(organizer, ensure_ascii=False)[:2500], ""]
    if req:
        br += ["## REQUIRED paragraphs (every one must be covered by >= 1 assertion or an explicit 'no assertable claim' note): %s" % " ".join(req), ""]
    other = {k: v for k, v in case.items() if k not in ("output_contract", "task_instruction") and k not in organizer}
    if other:
        br += ["## other case fields", "", json.dumps(other, ensure_ascii=False)[:1500], ""]
    write_text(p.brief, "\n".join(br))
    if not os.path.exists(p.result) or getattr(a, "force", False):
        from np_export import skeleton_result
        write_json(p.result, skeleton_result(p, keys, case.get("case_id"), meta, notes, len(blocks)))
    full_case = json.dumps(case, ensure_ascii=False, indent=2)
    case_files = []
    while full_case:
        piece = full_case.encode("utf-8")[:7000].decode("utf-8", "ignore")
        path = os.path.join(p.work, "case_%02d.txt" % (len(case_files) + 1))
        write_text(path, piece)
        case_files.append(path)
        full_case = full_case[len(piece):]
    print("FULL CASE (separate reads): " + ", ".join(case_files))
    txt = open(p.brief, encoding="utf-8").read()
    print(txt[:6000] + ("\n... (brief truncated; full: %s)" % p.brief if len(txt) > 6000 else ""))
    from np_pages import pages_of
    lay = sorted({b["page"] for b in blocks if b.get("role_hint") == "table_layout"})
    if lay:
        print("PDF TABLE PAGES %s: read them with `layout P` and quote table rows from block <file>-p<P>-layout" % lay)
    print("\nWROTE %s (%d blocks), %s, skeleton %s. Next: show 1 (of %d pages) or outline 1." % (
        p.index, len(blocks), p.brief, p.result, len(pages_of(p))))
