"""Locate the case and its source material, and build a paragraph index with stable ids.

Accepted material (any combination, discovered under the case directory and /input):
  material.json (any schema: list or dict of paragraph-like objects with an id and text field),
  *.md / *.txt, *.pdf (pdftotext, then pypdf), *.docx (stdlib unzip), *.json organizer blocks,
  and the case.json itself (inline source text fields such as source.abstract / source_text / material).
"""
import glob
import json
import os
import re
import shutil
import subprocess
import zipfile

from .textutil import norm_space, read_json

TEXT_KEYS = ("text", "content", "paragraph", "body", "value", "caption", "abstract", "source_text", "original")
ID_KEYS = ("paragraph_id", "para_id", "pid", "id", "source_id", "block_id", "segment_id")
SKIP_KEYS = {"output_contract", "evaluation", "adaptation_flags"}


def find_case(explicit=None):
    cands = [explicit] if explicit else []
    cands += ["/input/case.json", "./case.json", "/app/input/case.json"]
    for c in cands:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    hits = glob.glob("/input/**/case.json", recursive=True)
    return hits[0] if hits else None


def material_files(case_path):
    roots = []
    if case_path:
        roots.append(os.path.dirname(case_path))
    for r in ("/input", "/app/input", "/app/materials"):
        if os.path.isdir(r) and r not in roots:
            roots.append(r)
    files = []
    for r in roots:
        for p in glob.glob(os.path.join(r, "**", "*"), recursive=True):
            if os.path.isfile(p) and os.path.abspath(p) != case_path and "/skills/" not in p:
                files.append(os.path.abspath(p))
    return sorted(set(files))


def _looks_like_para(d):
    return isinstance(d, dict) and any(isinstance(d.get(k), str) and len(d.get(k)) > 0 for k in TEXT_KEYS)


def _para_from(d, fallback_id, origin):
    pid = None
    for k in ID_KEYS:
        if isinstance(d.get(k), (str, int)):
            pid = str(d[k])
            break
    texts = []
    for k in TEXT_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            texts.append(v.strip())
    # tables given as rows
    for k in ("rows", "cells", "table"):
        v = d.get(k)
        if isinstance(v, list):
            rows = []
            for r in v:
                if isinstance(r, list):
                    rows.append(" | ".join(str(c) for c in r))
                elif isinstance(r, dict):
                    rows.append(" | ".join(f"{a}: {b}" for a, b in r.items()))
                else:
                    rows.append(str(r))
            texts.append("\n".join(rows))
    kind = str(d.get("kind") or d.get("type") or d.get("role") or "paragraph")
    sec = str(d.get("section") or d.get("heading") or d.get("section_title") or "")
    page = d.get("page")
    return {
        "id": pid or fallback_id,
        "kind": kind,
        "section": sec,
        "page": page,
        "text": "\n".join(dict.fromkeys(texts)),
        "origin": origin,
    }


def _walk_json(obj, origin, out, path="", depth=0):
    if depth > 8:
        return
    if isinstance(obj, list):
        for i, it in enumerate(obj):
            if _looks_like_para(it) and not any(isinstance(it.get(k), (list, dict)) and k in ("paragraphs", "blocks", "segments") for k in it):
                out.append(_para_from(it, f"{origin}#{path}[{i}]", origin))
            else:
                _walk_json(it, origin, out, f"{path}[{i}]", depth + 1)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in SKIP_KEYS:
                continue
            if isinstance(v, (list, dict)):
                _walk_json(v, origin, out, f"{path}.{k}", depth + 1)


def paras_from_json(path):
    data = read_json(path)
    out = []
    if data is None:
        return out
    _walk_json(data, os.path.basename(path), out)
    return [p for p in out if p["text"].strip()]


def _split_plain(text, prefix, origin, page=None):
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if len(blocks) <= 2 and len(text) > 3000:  # PDF text without blank lines: split on line-final periods
        blocks = [b.strip() for b in re.split(r"(?<=[.。])\n", text) if b.strip()]
    out = []
    for b in blocks:
        b = re.sub(r"-\n(?=[a-z])", "", b)
        b = norm_space(b) if not b.lstrip().startswith("|") else b
        if len(b) < 3:
            continue
        out.append({"id": f"{prefix}{len(out)+1:03d}", "kind": "paragraph", "section": "", "page": page,
                    "text": b, "origin": origin})
    return out


def pdf_text_pages(path):
    if shutil.which("pdftotext"):
        try:
            txt = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", path, "-"], capture_output=True,
                                 text=True, timeout=120).stdout
            pages = txt.split("\f")
            if sum(len(p.strip()) for p in pages) > 200:
                # -layout keeps columns apart; re-run without layout for flowing paragraphs
                txt2 = subprocess.run(["pdftotext", "-enc", "UTF-8", path, "-"], capture_output=True, text=True,
                                      timeout=120).stdout
                return txt2.split("\f"), "pdftotext"
        except Exception:
            pass
    for mod in ("pypdf", "PyPDF2"):
        try:
            m = __import__(mod)
            r = m.PdfReader(path)
            return [pg.extract_text() or "" for pg in r.pages], mod
        except Exception:
            continue
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        return [pg.get_text() for pg in doc], "pymupdf"
    except Exception:
        return [], None


def paras_from_pdf(path, prefix):
    pages, tool = pdf_text_pages(path)
    out = []
    for i, pg in enumerate(pages, 1):
        for p in _split_plain(pg, f"{prefix}p{i}-", os.path.basename(path), page=i):
            out.append(p)
    return out, tool


def paras_from_docx(path, prefix):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf8", "ignore")
    except Exception:
        return []
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, flags=re.S))
        if t.strip():
            paras.append(t)
    return _split_plain("\n\n".join(paras), prefix, os.path.basename(path))


def inline_case_text(case):
    """Source text embedded in case.json itself (e.g. source.abstract, source_text, material)."""
    out = []
    def visit(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in SKIP_KEYS or k in ("task_instruction", "evaluation") or k.startswith("organizer"):
                    continue
                visit(v, f"{path}.{k}" if path else k)
        elif isinstance(o, str):
            key = path.split(".")[-1].lower()
            if len(o) > 400 or key in ("abstract", "source_text", "original_text", "material", "full_text"):
                out.append((path, o))
    visit(case, "")
    return out


def build_index(case_path, case):
    """Return (paragraphs, inventory). Paragraph ids are kept from the material when present."""
    files = material_files(case_path)
    inventory = {"case": case_path, "files": [], "pdf_tool": None, "notes": []}
    paras = []
    have_structured = False
    for f in files:
        ext = os.path.splitext(f)[1].lower()
        size = os.path.getsize(f)
        entry = {"path": f, "bytes": size, "used": False}
        base = os.path.basename(f).lower()
        if ext == ".json":
            if any(s in base for s in ("organizer", "workorder", "scope", "brief", "anchor")):
                entry["role"] = "organizer/brief block"
            else:
                ps = paras_from_json(f)
                if ps:
                    paras.extend(ps)
                    entry["used"] = True
                    entry["paragraphs"] = len(ps)
                    have_structured = True
        elif ext in (".md", ".txt"):
            if base in ("task.md",) or base.startswith("readme"):
                entry["role"] = "task text"
            else:
                ps = _split_plain(open(f, encoding="utf-8", errors="ignore").read(), f"T{len(paras)+1}-",
                                  os.path.basename(f))
                paras.extend(ps)
                entry["used"] = True
                entry["paragraphs"] = len(ps)
        elif ext == ".docx":
            ps = paras_from_docx(f, "D")
            paras.extend(ps)
            entry["used"] = bool(ps)
            entry["paragraphs"] = len(ps)
        elif ext == ".pdf":
            entry["role"] = "pdf"
            entry["pending_pdf"] = True
        elif ext in (".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".svg"):
            entry["role"] = "figure image (not parsed; cite by file name and caption)"
        inventory["files"].append(entry)
    # PDFs: always parse when no structured material, otherwise keep as backup reference only
    for entry in inventory["files"]:
        if entry.pop("pending_pdf", False):
            if not have_structured:
                ps, tool = paras_from_pdf(entry["path"], "S")
                inventory["pdf_tool"] = tool
                paras.extend(ps)
                entry["used"] = bool(ps)
                entry["paragraphs"] = len(ps)
                if not ps:
                    inventory["notes"].append(f"PDF {entry['path']} gave no text (scanned? tool={tool}); OCR needed")
            else:
                entry["role"] = "pdf (structured material.json preferred; PDF kept for cross-checks)"
    for path, txt in inline_case_text(case):
        ps = _split_plain(txt, f"CASE-{path.replace('.', '_')}-", "case.json:" + path)
        paras.extend(ps)
    # de-duplicate ids
    seen = {}
    for p in paras:
        if p["id"] in seen:
            seen[p["id"]] += 1
            p["id"] = f"{p['id']}~{seen[p['id']]}"
        else:
            seen[p["id"]] = 0
    return paras, inventory
