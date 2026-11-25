"""Material ingestion for route-figure: turn every input file into numbered text units.

Unit ids: PDF -> p<page>.<n>; text/markdown/docx -> s<n>; JSON workorder -> w.<key path>; CSV -> t<row>;
OCR of a rendered page -> ocr<page>.<n>. Stdlib first; PyMuPDF / pdfplumber / python-docx are optional fallbacks.
"""
import json
import os
import re
import shutil
import subprocess
import zipfile

WORK = os.environ.get("RF_WORK", "/app/work/rf")
INPUT = os.environ.get("RF_INPUT", "/input")
TEXT_EXT = {".txt", ".md", ".markdown", ".tex", ".rst", ".html", ".htm", ".xml", ".yaml", ".yml"}


def run(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:  # missing tool or timeout
        return 127, "", str(e)


def norm_space(s):
    return re.sub(r"[ \t ]+", " ", s).strip()


def split_paragraphs(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # de-hyphenate line-break hyphens, then split on blank lines
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    # layout text often has no blank lines: break after a short line that ends a sentence, and around headings
    lines = text.split("\n")
    full = sorted(len(l.strip()) for l in lines if l.strip())
    wide = full[int(len(full) * 0.8)] if full else 80
    rebuilt = []
    for i, l in enumerate(lines):
        rebuilt.append(l)
        s = l.strip()
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if s and nxt and ((re.search(r"[.:;。；：)]$", s) and len(s) < 0.8 * wide) or
                          (len(s) < 70 and re.match(r"^(\d+(\.\d+)*\.?\s+\S|fig(ure)?\.?\s*\d|table\s*\d|图\s*\d)", s,
                                                    re.I) and not re.search(r"[.,;]$", s)) or
                          re.match(r"^(\d+(\.\d+)*\.?\s+[A-Z]|fig(ure)?\.?\s*\d+[.:]|table\s*\d+[.:])", nxt, re.I)):
            rebuilt.append("")
    text = "\n".join(rebuilt)
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for b in blocks:
        lines = [norm_space(x) for x in b.split("\n") if x.strip()]
        if not lines:
            continue
        joined = ""
        for ln in lines:
            if joined and re.search(r"[一-鿿]$", joined) and re.match(r"[一-鿿]", ln):
                joined += ln
            else:
                joined = (joined + " " + ln).strip()
        # very long blocks (layout text without blank lines) are cut at sentence ends ~900 chars
        while len(joined) > 1200:
            cut = max(joined.rfind(". ", 0, 900), joined.rfind("。", 0, 900))
            if cut < 300:
                cut = 900
            out.append(joined[:cut + 1].strip())
            joined = joined[cut + 1:].strip()
        if joined:
            out.append(joined)
    return out


def pdf_pages(path):
    """Return list of page texts. pdftotext first, then PyMuPDF, then pdfplumber."""
    rc, out, _ = run(["pdfinfo", path], 20)
    n = 0
    m = re.search(r"Pages:\s+(\d+)", out or "")
    if m:
        n = int(m.group(1))
    pages = []
    if shutil.which("pdftotext") and n:
        for i in range(1, n + 1):
            rc, txt, _ = run(["pdftotext", "-f", str(i), "-l", str(i), "-enc", "UTF-8", path, "-"], 30)
            pages.append(txt if rc == 0 else "")
        if sum(len(p.strip()) for p in pages) > 200:
            return pages, "pdftotext"
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        pages = [pg.get_text() for pg in doc]
        if sum(len(p.strip()) for p in pages) > 200:
            return pages, "pymupdf"
    except Exception:
        pass
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            pages = [(pg.extract_text() or "") for pg in pdf.pages]
        return pages, "pdfplumber"
    except Exception:
        pass
    return pages, "none"


def docx_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf8", "replace")
        paras = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
        out = []
        for p in paras:
            t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p))
            if t.strip():
                out.append(t)
        return "\n\n".join(out)
    except Exception:
        return ""


def flatten_json(obj, prefix="w"):
    rows = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            rows += flatten_json(v, f"{prefix}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            rows += flatten_json(v, f"{prefix}[{i}]")
    else:
        rows.append((prefix, str(obj)))
    return rows


def find_case():
    for p in (os.path.join(INPUT, "case.json"), "/input/case.json", "/app/input/case.json"):
        if os.path.exists(p):
            return p
    return None


def list_inputs(case_path):
    roots = [INPUT]
    if case_path:
        roots.append(os.path.dirname(case_path))
    seen, files = set(), []
    for r in roots:
        if not os.path.isdir(r):
            continue
        for dp, dn, fn in os.walk(r):
            dn[:] = [d for d in dn if not d.startswith(".")]
            for f in sorted(fn):
                p = os.path.realpath(os.path.join(dp, f))
                if p in seen or f.startswith("."):
                    continue
                seen.add(p)
                files.append(os.path.join(dp, f))
    return files


def ingest(case_path, extra=None):
    """Write units.json + digest files + figure index. Returns summary dict."""
    os.makedirs(WORK, exist_ok=True)
    files = list_inputs(case_path)
    if extra:
        files += [e for e in extra if os.path.exists(e)]
    units, sources, notes = [], [], []
    for f in files:
        base = os.path.basename(f)
        ext = os.path.splitext(f)[1].lower()
        rel = f
        if base in ("case.json", "task.md"):
            continue
        try:
            if ext == ".pdf":
                pages, how = pdf_pages(f)
                for pi, txt in enumerate(pages, 1):
                    for j, para in enumerate(split_paragraphs(txt), 1):
                        units.append({"id": f"p{pi}.{j}", "file": rel, "text": para})
                sources.append({"file": rel, "kind": "pdf", "pages": len(pages), "extractor": how})
                if how == "none" or sum(len(p) for p in pages) < 200:
                    notes.append(f"{rel}: no text layer extracted; run `rf.py ocr --pdf {rel} --page N`")
            elif ext == ".json":
                obj = json.load(open(f, encoding="utf8"))
                key = "w" if "workorder" in base.lower() or "figure" in base.lower() else "j" + str(len(sources))
                for path, val in flatten_json(obj, key):
                    units.append({"id": path, "file": rel, "text": val})
                sources.append({"file": rel, "kind": "json", "keys": len(obj) if isinstance(obj, dict) else None})
            elif ext == ".docx":
                txt = docx_text(f)
                tag = "d%d" % len(sources)
                for j, para in enumerate(split_paragraphs(txt), 1):
                    units.append({"id": f"{tag}.{j}", "file": rel, "text": para})
                sources.append({"file": rel, "kind": "docx"})
            elif ext in (".csv",):
                lines = open(f, encoding="utf8", errors="replace").read().splitlines()
                tag = "t%d" % len(sources)
                for j, ln in enumerate(lines, 1):
                    if ln.strip():
                        units.append({"id": f"{tag}.r{j}", "file": rel, "text": ln})
                sources.append({"file": rel, "kind": "csv", "rows": len(lines)})
            elif ext == ".svg":
                sources.append({"file": rel, "kind": "svg", "note": "editable input figure; use `rf.py svgedit`"})
                txt = open(f, encoding="utf8", errors="replace").read()
                tag = "g%d" % len(sources)
                for j, t in enumerate(re.findall(r"<text[^>]*>(.*?)</text>", txt, flags=re.S), 1):
                    t = re.sub(r"<[^>]+>", " ", t)
                    if t.strip():
                        units.append({"id": f"{tag}.{j}", "file": rel, "text": norm_space(t)})
            elif ext in TEXT_EXT or ext == "":
                txt = open(f, encoding="utf8", errors="replace").read()
                tag = "s" if not any(s["kind"] == "text" for s in sources) else "s%d" % len(sources)
                for j, para in enumerate(split_paragraphs(txt), 1):
                    units.append({"id": f"{tag}{j}" if tag == "s" else f"{tag}.{j}", "file": rel, "text": para})
                sources.append({"file": rel, "kind": "text"})
            elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif"):
                sources.append({"file": rel, "kind": "image", "note": "text-only model: use `rf.py ocr --image FILE`"})
            else:
                sources.append({"file": rel, "kind": "other", "note": "not ingested"})
        except Exception as e:
            notes.append(f"{rel}: ingest error {e}")
    json.dump({"units": units, "sources": sources, "notes": notes}, open(os.path.join(WORK, "units.json"), "w",
              encoding="utf8"), ensure_ascii=False, indent=0)
    write_digests(units)
    return {"units": len(units), "sources": sources, "notes": notes}


def add_units(new_units, source):
    path = os.path.join(WORK, "units.json")
    data = json.load(open(path, encoding="utf8")) if os.path.exists(path) else {"units": [], "sources": [], "notes": []}
    ids = {u["id"] for u in data["units"]}
    data["units"] += [u for u in new_units if u["id"] not in ids]
    data["sources"].append(source)
    json.dump(data, open(path, "w", encoding="utf8"), ensure_ascii=False, indent=0)
    write_digests(data["units"])


HEAD_RE = re.compile(r"^(\d+(\.\d+)*\.?\s+)?(abstract|introduction|background|results?|discussion|conclusions?|"
                     r"methods?|materials and methods|experimental( section| procedures?)?|methodology|"
                     r"references|acknowledg|supplementary|摘要|引言|方法|材料与方法|实验|结果|讨论|结论|参考文献)",
                     re.I)
FIG_RE = re.compile(r"^(fig\.?|figure|scheme|图)\s*(S?\d+)", re.I)
KEY_RE = re.compile(r"(pump|valve|chamber|column|reactor|tube|tubing|channel|inlet|outlet|flow|syringe|centrifug|"
                    r"incubat|microscop|detector|sensor|electrode|laser|filter|membrane|bioreactor|chip|device|"
                    r"setup|apparatus|assembl|connected|stage|phase|step|workflow|pipeline|followed by|then|"
                    r"装置|泵|阀|管|腔|反应器|流|步骤|阶段|路线|连接|进样|出口|入口)", re.I)


def write_digests(units, limit=6500):
    d = os.path.join(WORK, "digest")
    if os.path.isdir(d):
        shutil.rmtree(d)
    os.makedirs(d)
    chunks, cur, size = [], [], 0
    for u in units:
        line = f"[{u['id']}] {u['text']}"
        if size + len(line) > limit and cur:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    if cur:
        chunks.append(cur)
    for i, c in enumerate(chunks, 1):
        open(os.path.join(d, f"digest_{i:02d}.md"), "w", encoding="utf8").write("\n".join(c) + "\n")
    # index: headings, figure captions, keyword-dense units (where apparatus/route content lives)
    heads, figs, dense = [], [], []
    for u in units:
        t = u["text"]
        if len(t) < 90 and HEAD_RE.match(t):
            heads.append(f"{u['id']}: {t[:80]}")
        if FIG_RE.match(t):
            figs.append(f"[{u['id']}] {t[:400]}")
        k = len(KEY_RE.findall(t))
        if k >= 3:
            dense.append((k, u["id"]))
    dense_ids = [i for _, i in sorted(dense, reverse=True)[:40]]
    idx = ["# Material index (route-figure)", "", f"units: {len(units)}; digests: {len(chunks)} "
           f"(digest/digest_01..{len(chunks):02d}.md, each < {limit} chars)", "",
           "## Section headings (unit id: text)"] + (heads or ["(none detected)"]) + [
           "", "## Figure / scheme captions"] + (figs or ["(none detected)"]) + [
           "", "## Units dense in apparatus / step / flow words (most first)", ", ".join(dense_ids) or "(none)"]
    for i, c in enumerate(chunks, 1):
        idx.append(f"digest_{i:02d}.md: {c[0].split(']')[0][1:]} .. {c[-1].split(']')[0][1:]}")
    open(os.path.join(WORK, "index.md"), "w", encoding="utf8").write("\n".join(idx) + "\n")
    return len(chunks)


def ocr(pdf=None, page=None, image=None, lang="eng+chi_sim"):
    """OCR one PDF page (rendered at 200 dpi) or one image into units ocr<page>.<n> / ocr-<name>.<n>."""
    os.makedirs(os.path.join(WORK, "ocr"), exist_ok=True)
    if pdf:
        stem = os.path.join(WORK, "ocr", f"page{page}")
        rc, _, err = run(["pdftoppm", "-r", "200", "-f", str(page), "-l", str(page), "-png", "-singlefile", pdf, stem], 50)
        if rc != 0:
            return f"pdftoppm failed: {err[:200]}"
        image = stem + ".png"
        tag = f"ocr{page}"
    else:
        tag = "ocr-" + re.sub(r"\W+", "", os.path.splitext(os.path.basename(image))[0])[:20]
    rc, out, err = run(["tesseract", image, "-", "-l", lang, "--psm", "3"], 55)
    if rc != 0:
        rc, out, err = run(["tesseract", image, "-", "--psm", "3"], 55)
    if rc != 0:
        return f"tesseract failed: {err[:200]}"
    paras = split_paragraphs(out)
    units = [{"id": f"{tag}.{j}", "file": pdf or image, "text": p} for j, p in enumerate(paras, 1)]
    add_units(units, {"file": pdf or image, "kind": "ocr", "page": page, "units": len(units)})
    return "\n".join(f"[{u['id']}] {u['text']}" for u in units)
