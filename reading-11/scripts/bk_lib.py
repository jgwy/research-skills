#!/usr/bin/env python3
"""bk_lib: schema-agnostic loading of case materials and workorder detection (standard library only)."""
import glob, json, os, re, subprocess

ID_KEYS = ("paragraph_id", "para_id", "pid", "id", "block_id", "source_id", "anchor")
TEXT_KEYS = ("text", "content", "body", "raw", "markdown", "html", "value", "caption")
TYPE_KEYS = ("type", "kind", "block_type", "category")
SEC_KEYS = ("section", "heading", "section_title", "sec")
PID_RE = re.compile(r"\b[A-Z]{1,3}\d{1,3}-P\d{2,4}\b")
SKIP = {"case.json", "task.md"}


def _first(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v)
    return None


def find_items(obj, src, out):
    """Every dict with an id-like key and a text-like key, in document order."""
    if isinstance(obj, dict):
        pid, txt = _first(obj, ID_KEYS), _first(obj, TEXT_KEYS)
        if pid and txt and len(txt) >= 2:
            out.append({"paragraph_id": pid, "type": _first(obj, TYPE_KEYS) or "paragraph",
                        "section": _first(obj, SEC_KEYS) or "", "text": txt, "file": src})
            return out
        for v in obj.values():
            find_items(v, src, out)
    elif isinstance(obj, list):
        for v in obj:
            find_items(v, src, out)
    return out


def load_text_file(path, rel):
    items = []
    with open(path, encoding="utf-8", errors="replace") as f:
        txt = f.read()
    for i, block in enumerate([b for b in re.split(r"\n\s*\n", txt) if b.strip()], 1):
        items.append({"paragraph_id": f"{rel}#b{i:03d}", "type": "paragraph", "section": "", "text": block.strip(), "file": rel})
    return items


def load_pdf(path, rel, warnings):
    items = []
    try:
        out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, timeout=40).stdout
    except Exception as e:  # noqa: BLE001
        out = ""
        warnings.append(f"pdftotext unavailable for {rel}: {e}")
    if not out.strip():
        try:
            import fitz  # type: ignore
            out = "\f".join(p.get_text() for p in fitz.open(path))
        except Exception as e:  # noqa: BLE001
            warnings.append(f"no text layer extracted from {rel}: {e}")
            return items
    for pno, page in enumerate(out.split("\f"), 1):
        for i, block in enumerate([b for b in re.split(r"\n\s*\n", page) if b.strip()], 1):
            items.append({"paragraph_id": f"{rel}#p{pno}.{i}", "type": "pdf_block", "section": f"page {pno}",
                          "text": re.sub(r"[ \t]+", " ", block.strip()), "file": rel, "page": pno})
    return items


def load_materials(inp):
    """Return (items, files, warnings). items keep the material's own ids; file-level ids for txt/pdf."""
    warnings, items, files = [], [], []
    case_path = os.path.join(inp, "case.json")
    paths = sorted(p for p in glob.glob(os.path.join(inp, "**", "*"), recursive=True) if os.path.isfile(p))
    for p in paths:
        rel = os.path.relpath(p, inp)
        if os.path.basename(p) in SKIP or p == case_path:
            continue
        ext = os.path.splitext(p)[1].lower()
        size = os.path.getsize(p)
        files.append({"file": rel, "bytes": size})
        if size == 0:
            warnings.append(f"empty file: {rel}")
            continue
        try:
            if ext == ".json":
                try:
                    obj = json.load(open(p, encoding="utf-8"))
                except Exception as e:  # noqa: BLE001
                    warnings.append(f"unreadable JSON {rel}: {e}")
                    continue
                got = find_items(obj, rel, [])
                items.extend(got)
            elif ext in (".txt", ".md", ".csv", ".tex", ".html", ".xml"):
                items.extend(load_text_file(p, rel))
            elif ext == ".pdf":
                items.extend(load_pdf(p, rel, warnings))
        except PermissionError as e:
            warnings.append(f"permission denied: {rel}: {e}")
    seen, uniq = set(), []
    for it in items:
        if it["paragraph_id"] in seen:
            warnings.append(f"duplicate paragraph id {it['paragraph_id']} in {it['file']} (first kept)")
            continue
        seen.add(it["paragraph_id"]); uniq.append(it)
    return uniq, files, warnings


ITEM_HINT = ("item", "type", "task", "focus", "question", "source", "no", "id", "题", "topic")


def find_workorder(obj, path="$", out=None):
    """Candidate workorder lists: lists of 2-12 dicts whose keys look like item cards."""
    if out is None:
        out = []
    if isinstance(obj, list) and 2 <= len(obj) <= 12 and all(isinstance(x, dict) for x in obj):
        keys = set().union(*[set(map(str, x.keys())) for x in obj])
        score = sum(any(h in k.lower() for k in keys) for h in ITEM_HINT)
        if score >= 2 and not any(k in keys for k in ("paragraph_id", "text", "content")):
            out.append({"path": path, "items": obj, "score": score})
    if isinstance(obj, dict):
        for k, v in obj.items():
            find_workorder(v, f"{path}.{k}", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            find_workorder(v, f"{path}[{i}]", out)
    return out


def prose_workorder(text):
    """Numbered items in prose: (1) ... (2) ... or 1. ... 2. ... or ①②."""
    if not text:
        return []
    parts = re.split(r"(?:\(|（)\s*([1-9])\s*(?:\)|）)|(?:^|\s)([1-9])[\.、]\s|([①②③④⑤⑥⑦⑧])", text)
    items, cur = [], None
    i = 1
    while i < len(parts):
        mark = parts[i] or parts[i + 1] or parts[i + 2]
        body = parts[i + 3] if i + 3 < len(parts) else ""
        if mark:
            items.append({"no": mark, "text": (body or "").strip()[:400]})
        i += 4
    return items if len(items) >= 2 else []


def render_html_table(text):
    """Readable rows for HTML table text: <tr> -> new line, cells -> ' | ', other tags dropped, entities unescaped."""
    import html as _h
    if "<td" not in text and "<th" not in text:
        return text
    t = re.sub(r"(?i)</t[dh]>\s*<t[dh][^>]*>", " | ", text)
    t = re.sub(r"(?i)<tr[^>]*>", "\n| ", t)
    t = re.sub(r"(?i)</tr>", " |", t)
    t = re.sub(r"<[^>]+>", "", t)
    return _h.unescape(t)
