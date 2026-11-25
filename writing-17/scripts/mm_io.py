"""Case loading, material ingestion and atomic file helpers for the evidence-anchored mind-map skill.

Pure standard library. Optional helpers (pdftotext, PyMuPDF, pypdf) are used when present.
Every ingested unit gets a stable locator id that evidence references (@ID) point to:
  - material.json paragraphs keep their own ids (e.g. S01-P012);
  - PDF text gets page-paragraph ids  p<page>.<n>  (e.g. p3.2) plus page ids p<page>;
  - docx / md / txt get  s<n>  ids in reading order;
  - CSV/TSV rows get  <file>#r<n>.
"""
import csv, glob, io, json, os, re, shutil, subprocess, sys, unicodedata, zipfile

TEXT_KEYS = ("text", "content", "body", "paragraph", "value", "caption", "raw", "markdown")
ID_KEYS = ("paragraph_id", "para_id", "pid", "id", "block_id", "segment_id", "uid", "locator")


def atomic_write(path, data, mode="w"):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tmp = path + ".tmp"
    if "b" in mode:
        with open(tmp, mode) as f:
            f.write(data)
    else:
        with open(tmp, mode, encoding="utf-8") as f:
            f.write(data)
    os.replace(tmp, path)


def write_json(path, obj):
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=2))


def read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def norm(s):
    """Normalise text for quote matching: NFKC, lower case, unified quotes/dashes, collapsed space."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[‐-―−]", "-", s)
    s = s.replace(" ", " ").lower()
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def has_cjk(s):
    return bool(re.search(r"[㐀-鿿豈-﫿]", s or ""))


# ---------------------------------------------------------------- case

def find_case(path=None):
    for p in [path, "/input/case.json", "./input/case.json", "./case.json"]:
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


def load_case(path):
    try:
        return read_json(path), None
    except Exception as e:  # malformed case: keep going with an empty dict, report it
        try:
            raw = open(path, encoding="utf-8", errors="replace").read()
        except Exception:
            raw = ""
        return {"_raw_case_text": raw[:20000]}, f"case.json could not be parsed as JSON: {e}"


# ---------------------------------------------------------------- material discovery

def _walk_json_units(obj, out, path=""):
    """Find lists of dicts that look like paragraphs (id + text) anywhere in a JSON tree."""
    if isinstance(obj, list):
        dict_items = [x for x in obj if isinstance(x, dict)]
        if dict_items and sum(1 for x in dict_items if any(k in x for k in TEXT_KEYS)) >= max(1, len(dict_items) // 2):
            for i, x in enumerate(dict_items):
                txt = None
                for k in TEXT_KEYS:
                    if isinstance(x.get(k), str) and x[k].strip():
                        txt = x[k]
                        break
                if txt is None:
                    continue
                uid = None
                for k in ID_KEYS:
                    if x.get(k) not in (None, ""):
                        uid = str(x[k])
                        break
                out.append({
                    "id": uid or f"{path or 'item'}[{i}]",
                    "text": txt,
                    "section": str(x.get("section") or x.get("heading") or x.get("title") or ""),
                    "type": str(x.get("type") or x.get("kind") or "paragraph"),
                    "page": x.get("page") or x.get("page_no"),
                    "label": x.get("label"),
                })
            return
        for i, x in enumerate(obj):
            _walk_json_units(x, out, f"{path}[{i}]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("output_contract",):
                continue
            _walk_json_units(v, out, f"{path}.{k}" if path else k)


def _pdf_pages(path):
    """Return list of page texts. Tries pdftotext, PyMuPDF, pypdf in that order."""
    pages = []
    if shutil.which("pdftotext"):
        try:
            out = subprocess.run(["pdftotext", path, "-"], capture_output=True, timeout=120).stdout
            txt = out.decode("utf-8", "replace")
            pages = txt.split("\f")
            if pages and not pages[-1].strip():
                pages = pages[:-1]
            if any(p.strip() for p in pages):
                return pages, "pdftotext"
        except Exception:
            pass
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        pages = [pg.get_text() for pg in doc]
        if any(p.strip() for p in pages):
            return pages, "pymupdf"
    except Exception:
        pass
    try:
        import pypdf
        r = pypdf.PdfReader(path)
        pages = [(pg.extract_text() or "") for pg in r.pages]
        if any(p.strip() for p in pages):
            return pages, "pypdf"
    except Exception:
        pass
    return [], None


def _split_paragraphs(txt):
    txt = txt.replace("\r", "")
    parts = re.split(r"\n\s*\n", txt)
    out = []
    for p in parts:
        p = re.sub(r"-\n(\w)", r"\1", p)  # de-hyphenate line breaks
        p = re.sub(r"\s*\n\s*", " ", p).strip()
        if len(p) >= 2:
            out.append(p)
    # Reading-order extraction yields table cells and headings as tiny blocks. Merge runs of short blocks
    # (table rows/cells) into one ' | '-joined unit and prefix a lone short heading to the paragraph after it.
    merged, run = [], []
    for p in out + [None]:
        if p is not None and len(p) < 80:
            run.append(p)
            continue
        if len(run) >= 2:
            merged.append(" | ".join(run))
        elif run and p is not None:
            p = run[0] + " " + p
        elif run:
            merged.append(run[0])
        run = []
        if p is not None:
            merged.append(p)
    return merged


def _docx_text(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    paras = []
    for m in re.finditer(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", m.group(0), flags=re.S))
        t = re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", re.sub(r"&amp;", "&", t)))
        if t.strip():
            paras.append(t.strip())
    return paras


_OCR = {"n": 0, "langs": None}


def _ocr_image(path, report, max_images=40):
    """OCR an image with tesseract (if installed): the model may be text-only, so figure text (axis titles, panel
    statistics such as '<factor>; p=<value>') is only reachable this way. Bare tick numbers are dropped; images with
    almost no text (logos) yield nothing."""
    if not shutil.which("tesseract") or _OCR["n"] >= max_images:
        return ""
    _OCR["n"] += 1
    if _OCR["langs"] is None:
        try:
            out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, timeout=20).stdout.decode()
            _OCR["langs"] = "+".join(l for l in ("eng", "chi_sim") if l in out.split()) or "eng"
        except Exception:
            _OCR["langs"] = "eng"
    try:
        r = subprocess.run(["tesseract", path, "-", "--psm", "3", "-l", _OCR["langs"]], capture_output=True, timeout=40)
        raw = r.stdout.decode("utf-8", "replace")
    except Exception as e:
        report["problems"].append(f"{os.path.basename(path)}: OCR failed ({type(e).__name__})")
        return ""
    def _keep(text):
        out = []
        for ln in text.splitlines():
            t = ln.strip()
            if re.search(r"[pP]\s*[=<>]|[A-Za-z]{3,}|[一-鿿]{2,}", t) and not re.fullmatch(r"[=\W\d\s]+", t):
                out.append(t)
        return " | ".join(out)
    txt = _keep(raw)
    if len(re.sub(r"\W", "", txt)) < 25:
        return ""
    # Multi-panel figures: OCR the four quadrants separately so each statistic stays next to its panel letter.
    try:
        from PIL import Image
        import tempfile
        im = Image.open(path)
        w, h = im.size
        if w >= 800 and h >= 800:
            regs = []
            with tempfile.TemporaryDirectory() as td:
                for name, box in (("top-left", (0, 0, w // 2, h // 2)), ("top-right", (w // 2, 0, w, h // 2)),
                                  ("bottom-left", (0, h // 2, w // 2, h)), ("bottom-right", (w // 2, h // 2, w, h))):
                    tp = os.path.join(td, name + ".png")
                    im.crop(box).save(tp)
                    r2 = subprocess.run(["tesseract", tp, "-", "--psm", "6", "-l", _OCR["langs"]], capture_output=True, timeout=40)
                    t2 = _keep(r2.stdout.decode("utf-8", "replace"))
                    if len(re.sub(r"\W", "", t2)) >= 12:
                        regs.append(f"[{name} region] {t2}")
            if regs:
                txt = "[whole figure] " + txt + " || " + " || ".join(regs)
    except Exception:
        pass
    return txt


def ingest(case, case_path, extra_paths=(), exclude=()):
    """Collect every source unit available to the case. Returns (units, report).
    Without a case.json only /input (if present) and extra_paths are read, never the working directory."""
    if case_path:
        base = os.path.dirname(case_path)
    else:
        base = "/input" if os.path.isdir("/input") else None
    roots = ([base] if base else []) + [p for p in extra_paths if p]
    base = base or os.getcwd()  # only used for relative file names
    excl = [os.path.abspath(x) + os.sep for x in exclude if x]
    files = []
    for r in roots:
        if os.path.isfile(r):
            files.append(os.path.abspath(r))
            continue
        for f in glob.glob(os.path.join(r, "**", "*"), recursive=True):
            if os.path.isfile(f) and os.path.getsize(f) < 200 * 1024 * 1024:
                files.append(os.path.abspath(f))
    files = sorted(f for f in set(files) if not any((f + os.sep).startswith(e) or f.startswith(e) for e in excl))
    units, report = [], {"files": [], "problems": []}
    seen_ids = set()

    def add(u, src):
        uid = u["id"]
        if uid in seen_ids:
            uid = f"{os.path.basename(src)}:{uid}"
        seen_ids.add(uid)
        u["id"] = uid
        u["file"] = os.path.relpath(src, base) if src else "case.json"
        units.append(u)

    # inline material inside case.json itself
    inline = []
    _walk_json_units({k: v for k, v in case.items() if k not in ("output_contract",)}, inline)
    for u in inline:
        if len(u["text"]) > 40 and re.match(r"^[A-Za-z0-9_.:\-\[\]]+$", u["id"] or ""):
            add(u, None)

    for f in files:
        ext = os.path.splitext(f)[1].lower()
        name = os.path.basename(f)
        if (name.lower().endswith(".outline.md") or name.lower().startswith(("mindmap", "evidence_map"))
                or name.lower() in ("result.json", "run.json", ".ds_store")):
            report["files"].append({"file": name, "kind": "skipped-own-artifact", "units": 0})
            continue
        if case_path and os.path.abspath(f) == os.path.abspath(case_path):
            continue
        try:
            if ext == ".json":
                obj = read_json(f)
                found = []
                _walk_json_units(obj, found)
                if found:
                    for u in found:
                        add(u, f)
                    report["files"].append({"file": name, "kind": "json-material", "units": len(found)})
                else:
                    report["files"].append({"file": name, "kind": "json-other", "units": 0,
                                            "keys": list(obj.keys())[:20] if isinstance(obj, dict) else None})
            elif ext == ".pdf":
                pages, tool = _pdf_pages(f)
                if not pages:
                    report["problems"].append(f"{name}: PDF text layer could not be extracted (no tool or scanned PDF); OCR may be needed")
                    report["files"].append({"file": name, "kind": "pdf", "units": 0})
                    continue
                stem = re.sub(r"[^A-Za-z0-9]+", "", os.path.splitext(name)[0])[:12] or "pdf"
                n = 0
                for pi, ptxt in enumerate(pages, 1):
                    for j, para in enumerate(_split_paragraphs(ptxt), 1):
                        add({"id": f"p{pi}.{j}" if len([x for x in files if x.lower().endswith('.pdf')]) == 1 else f"{stem}-p{pi}.{j}",
                             "text": para, "section": f"page {pi}", "type": "pdf-paragraph", "page": pi}, f)
                        n += 1
                report["files"].append({"file": name, "kind": f"pdf({tool})", "pages": len(pages), "units": n})
            elif ext == ".docx":
                paras = _docx_text(f)
                for j, t in enumerate(paras, 1):
                    add({"id": f"s{j}", "text": t, "section": "", "type": "docx-paragraph"}, f)
                report["files"].append({"file": name, "kind": "docx", "units": len(paras)})
            elif ext in (".md", ".txt", ".markdown", ".rst", ".tex"):
                txt = open(f, encoding="utf-8", errors="replace").read()
                if name.lower() in ("task.md", "readme.md") and "Runtime contract" in txt:
                    report["files"].append({"file": name, "kind": "task-text", "units": 0})
                    continue
                sec = ""
                j = 0
                for para in _split_paragraphs(txt):
                    if re.match(r"^#{1,6}\s", para):
                        sec = para.lstrip("#").strip()
                    j += 1
                    add({"id": f"{os.path.splitext(name)[0]}-s{j}", "text": para, "section": sec, "type": "text"}, f)
                report["files"].append({"file": name, "kind": "text", "units": j})
            elif ext in (".csv", ".tsv"):
                with open(f, encoding="utf-8", errors="replace") as fh:
                    rows = list(csv.reader(fh, delimiter="\t" if ext == ".tsv" else ","))
                hdr = rows[0] if rows else []
                for j, r in enumerate(rows[1:], 1):
                    add({"id": f"{os.path.splitext(name)[0]}#r{j}", "text": "; ".join(f"{h}={v}" for h, v in zip(hdr, r)),
                         "section": name, "type": "table-row"}, f)
                report["files"].append({"file": name, "kind": "table", "units": max(0, len(rows) - 1)})
            elif ext in (".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp", ".webp"):
                txt = _ocr_image(f, report)
                if txt:
                    add({"id": f"{os.path.splitext(name)[0]}-ocr", "text": txt, "type": "image-ocr",
                         "section": f"Figure image {name} (OCR text, may contain recognition errors)"}, f)
                report["files"].append({"file": os.path.relpath(f, base), "kind": "image" + ("+ocr" if txt else ""),
                                        "units": 1 if txt else 0})
            elif ext == ".svg":
                report["files"].append({"file": os.path.relpath(f, base), "kind": "image", "units": 0})
            else:
                report["files"].append({"file": name, "kind": f"unsupported({ext or 'none'})", "units": 0})
                if ext in (".doc", ".ppt", ".pptx", ".xls", ".xlsx", ".odt", ".epub"):
                    report["problems"].append(f"{name}: format {ext} not parsed by the skill; convert it (e.g. soffice --headless --convert-to pdf) and re-run init with --material")
        except Exception as e:
            report["problems"].append(f"{name}: failed to read ({type(e).__name__}: {e})")
    # Drop a PDF/text duplicate of a structured material.json: prefer the structured ids when both exist.
    if any(u["type"] not in ("pdf-paragraph",) and u["file"].lower().endswith(".json") for u in units):
        pdf_units = [u for u in units if u["type"] == "pdf-paragraph"]
        if pdf_units:
            report["notes"] = report.get("notes", []) + [
                f"PDF text ({len(pdf_units)} units) kept as secondary locators (p<page>.<n>); prefer the structured material ids"]
    return units, report


def unit_alias_map(units):
    """Map many spellings of an id to the canonical id: 'S01-P012', 'P012', 'P12', '12', 'p012'."""
    amap = {}
    for u in units:
        uid = u["id"]
        amap.setdefault(uid, uid)
        amap.setdefault(uid.lower(), uid)
        m = re.search(r"(?:^|[-_:])([Pp])(\d+)$", uid)
        if m:
            n = int(m.group(2))
            for a in (f"P{n}", f"P{n:03d}", f"P{n:02d}", f"p{n}", f"p{n:03d}", str(n), f"{n:03d}"):
                amap.setdefault(a, uid)
                amap.setdefault(a.lower(), uid)
    return amap
