"""ck_input: read /input/case.json and every material file; build manuscript units (paragraphs with ids) and the
reference records (the manuscript's own reference list plus any library export). Stdlib only (PDF/DOCX via
pdftotext / PyMuPDF / zipfile when present)."""
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import ck_util as U
from ck_parse import parse_string, sniff_and_parse, parse_csl, parse_csv

REF_HEAD = re.compile(r"^\s*(?:#+\s*)?(?:\d+\.?\s*)?(references?|bibliography|literature cited|works cited|参考文献|引用文献|文献)\s*[:：]?\s*$", re.I)
LIB_EXT = {".bib", ".ris", ".enw", ".nbib", ".rdf", ".refworks", ".nxt", ".csl"}
TEXT_EXT = {".md", ".txt", ".tex", ".markdown", ".rst", ".html", ".htm"}
DRAFT_KEYS = ("manuscript", "draft", "draft_to_audit", "draft_text", "text", "body", "content", "稿件", "正文", "paper_text")
LIB_KEYS = ("references", "reference_list", "bibliography", "library", "refs", "citations_library", "文献库", "参考文献")


def load_case():
    for c in (U.INPUT / "case.json", Path("case.json")):
        if c.is_file():
            d = U.read_json(c, {})
            return (d if isinstance(d, dict) else {"_raw": d}), c
    hits = sorted(U.INPUT.rglob("case*.json")) if U.INPUT.is_dir() else []
    if hits:
        return U.read_json(hits[0], {}), hits[0]
    return {}, None


def instruction_text(case):
    parts = []
    for k in ("task_instruction", "instruction", "task", "requirements", "constraints", "target_style", "style",
              "citation_style", "audience", "genre", "format", "notes", "revision_request", "edits", "operations"):
        v = case.get(k)
        if v:
            parts.append("%s: %s" % (k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)))
    return "\n".join(parts)


def pdf_text(path):
    if shutil.which("pdftotext"):
        try:
            r = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=40)
            if r.returncode == 0 and r.stdout.strip():
                return U.decode_bytes(r.stdout)
        except Exception:
            pass
    try:
        import fitz
        return "\n".join(p.get_text() for p in fitz.open(str(path)))
    except Exception:
        return ""


def docx_paras(path):
    try:
        xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8", "replace")
    except Exception:
        return []
    out = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        runs = []
        for rm in re.finditer(r"<w:r[ >].*?</w:r>", p, re.S):
            t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", rm.group(0)))
            if 'w:val="superscript"' in rm.group(0) and t.strip():
                t = "^" + t + "^"
            runs.append(t)
        txt = "".join(runs)
        sty = re.search(r'<w:pStyle w:val="([^"]+)"', p)
        if txt.strip():
            out.append((txt, sty.group(1) if sty else ""))
    return out


def split_paragraphs(text, sep=" "):
    paras, cur = [], []
    for ln in text.splitlines():
        if not ln.strip():
            if cur:
                paras.append(sep.join(cur))
                cur = []
            continue
        if re.match(r"^\s*#{1,6}\s", ln) and cur:
            paras.append(sep.join(cur))
            cur = []
        cur.append(ln.strip())
        if re.match(r"^\s*#{1,6}\s", ln):
            paras.append(sep.join(cur))
            cur = []
    if cur:
        paras.append(sep.join(cur))
    return [p for p in paras if p.strip()]


def _unit(uid, section, kind, text, src):
    return {"id": uid, "section": section or "", "kind": kind or "paragraph", "text": text, "src": src}


def units_from_text(text, src, prefix):
    """Split a manuscript text into units and a trailing reference block (returned separately)."""
    paras = split_paragraphs(text, sep="\n")  # keep line breaks: one-entry-per-line reference lists
    units, refs, in_refs, section = [], [], False, ""
    for p in paras:
        if not in_refs and not REF_HEAD.match(p.split("\n")[0].lstrip("# ").strip()):
            p = p.replace("\n", " ")
        head = re.match(r"^\s*#{1,6}\s+(.*)$", p)
        title = head.group(1).strip() if head else p.strip()
        if REF_HEAD.match(title) or REF_HEAD.match(p):
            in_refs = True
            continue
        if in_refs:
            if head:
                in_refs = False
            else:
                refs.append(p)
                continue
        if head:
            section = title
            units.append(_unit("%s-H%03d" % (prefix, len(units) + 1), section, "heading", title, src))
            units[-1]["level"] = len(re.match(r"^\s*(#+)", p).group(1))
            continue
        kind = "figure_caption" if re.match(r"^(Fig\.?|Figure|图)\s*\d", p) else "table" if re.match(r"^(Table|表)\s*\d", p) else "paragraph"
        units.append(_unit("%s-P%03d" % (prefix, len(units) + 1), section, kind, p, src))
    return units, refs


def _from_material_json(obj, src):
    """Organizer-style material.json: {paragraphs:[{paragraph_id, section, kind, text}]} (or any list of dicts
    with text). Returns (units, reference_items)."""
    paras = None
    if isinstance(obj, dict):
        for k in ("paragraphs", "blocks", "units", "sections", "content", "body", "manuscript"):
            if isinstance(obj.get(k), list) and obj[k] and isinstance(obj[k][0], dict):
                paras = obj[k]
                break
    elif isinstance(obj, list) and obj and isinstance(obj[0], dict) and any(
            x in obj[0] for x in ("text", "content", "paragraph")):
        paras = obj
    if not paras:
        return [], []
    units, refs = [], []
    for i, p in enumerate(paras, 1):
        txt = p.get("text") or p.get("content") or p.get("paragraph") or ""
        if not isinstance(txt, str) or not txt.strip():
            continue
        pid = str(p.get("paragraph_id") or p.get("id") or p.get("pid") or "P%03d" % i)
        sec = str(p.get("section") or p.get("heading") or "")
        kind = str(p.get("kind") or p.get("type") or "paragraph")
        if kind.lower().startswith("ref") or REF_HEAD.match(sec.split(">")[0].strip() or "x"):
            refs.append((pid, txt))
        else:
            units.append(_unit(pid, sec, kind, txt, src))
    return units, refs


def _lib_from_json(obj, src):
    items = None
    if isinstance(obj, list):
        items = obj
    elif isinstance(obj, dict):
        for k in LIB_KEYS + ("items", "records", "entries"):
            if isinstance(obj.get(k), list):
                items = obj[k]
                break
    if not items:
        return []
    if all(isinstance(x, str) for x in items):
        return [parse_string(x, src, "item %d" % i, n=None) for i, x in enumerate(items, 1)]
    out = []
    for i, x in enumerate(items, 1):
        if isinstance(x, dict) and not (x.get("title") or x.get("author")) and (x.get("text") or x.get("raw") or x.get("reference") or x.get("citation")):
            r = parse_string(x.get("text") or x.get("raw") or x.get("reference") or x.get("citation"), src, "item %d" % i)
            for k in ("doi", "url", "year"):
                if x.get(k) and not r.get(k):
                    r[k] = U.norm_doi(x[k]) if k == "doi" else str(x[k])
            if x.get("id") or x.get("key"):
                r["key"] = str(x.get("id") or x.get("key"))
            if x.get("n") or x.get("number") or x.get("label"):
                try:
                    r["n"] = int(re.sub(r"\D", "", str(x.get("n") or x.get("number") or x.get("label"))))
                except ValueError:
                    pass
            out.append(r)
        elif isinstance(x, dict):
            out += parse_csl([x], src)
            if out:
                out[-1]["loc"] = "item %d" % i
                if x.get("abstract"):
                    out[-1]["abstract"] = str(x["abstract"])[:1500]
                if x.get("n") or x.get("number"):
                    try:
                        out[-1]["n"] = int(x.get("n") or x.get("number"))
                    except (TypeError, ValueError):
                        pass
    return out


def collect():
    """Return dict(case, case_path, instruction, units, list_refs, libraries, files, problems)."""
    case, cpath = load_case()
    files, problems = [], []
    units, list_items, libs = [], [], []   # list_items: (loc, text, src)
    list_refs_pre = []
    used_case_keys = set()
    # 1. draft text embedded in case.json
    for k in DRAFT_KEYS:
        v = case.get(k)
        if isinstance(v, str) and len(v) > 80:
            u, refs = units_from_text(v, "case.json:%s" % k, "D")
            units += u
            list_items += [("case.json:%s para %d" % (k, i + 1), t, "case.json") for i, t in enumerate(refs)]
            used_case_keys.add(k)
        elif isinstance(v, (list, dict)) and k not in ("content",):
            u, refs = _from_material_json(v if isinstance(v, dict) else {"paragraphs": v}, "case.json:%s" % k)
            if u:
                units += u
                list_items += [(pid, t, "case.json") for pid, t in refs]
                used_case_keys.add(k)
    for k in LIB_KEYS:
        v = case.get(k)
        if isinstance(v, list) and v:
            recs = _lib_from_json(v, "case.json:%s" % k)
            numbered = sum(1 for r in recs if r.get("n") is not None) >= 0.8 * len(recs)
            for r in recs:
                r["origin"] = "manuscript_list" if (numbered and used_case_keys and k in ("references", "reference_list", "bibliography", "refs", "参考文献")) else "case.json:%s" % k
            list_refs_pre.extend(r for r in recs if r["origin"] == "manuscript_list")
            libs += [r for r in recs if r["origin"] != "manuscript_list"]
        elif isinstance(v, str) and len(v) > 30:
            fmt, recs = sniff_and_parse(v, "case.json:%s" % k)
            libs += recs
    # 2. files
    if U.INPUT.is_dir():
        for f in sorted(U.INPUT.rglob("*")):
            if not f.is_file() or f.name in ("case.json", "task.md") or f.name.startswith("."):
                continue
            ext = f.suffix.lower()
            rel = str(f.relative_to(U.INPUT))
            entry = {"file": rel, "bytes": f.stat().st_size, "role": "other"}
            files.append(entry)
            try:
                if ext in LIB_EXT:
                    fmt, recs = sniff_and_parse(U.read_text(f), rel)
                    entry["role"], entry["format"], entry["records"] = "library", fmt, len(recs)
                    libs += recs
                elif ext == ".json":
                    obj = U.read_json(f)
                    u, refs = _from_material_json(obj, rel)
                    if u:
                        units += u
                        list_items += [(pid, t, rel) for pid, t in refs]
                        entry["role"], entry["units"], entry["reference_paragraphs"] = "manuscript", len(u), len(refs)
                        if isinstance(obj, dict):
                            for k in LIB_KEYS:
                                if isinstance(obj.get(k), list):
                                    recs = _lib_from_json(obj[k], rel + ":" + k)
                                    libs += recs
                    else:
                        recs = _lib_from_json(obj, rel)
                        if recs:
                            entry["role"], entry["format"], entry["records"] = "library", "json", len(recs)
                            libs += recs
                        else:
                            entry["role"] = "json (not recognised: open it yourself)"
                elif ext == ".csv":
                    recs = parse_csv(U.read_text(f), rel)
                    if recs:
                        entry["role"], entry["format"], entry["records"] = "library", "csv", len(recs)
                        libs += recs
                elif ext in TEXT_EXT:
                    txt = U.read_text(f)
                    fmt, recs = sniff_and_parse(txt, rel)
                    if fmt != "text":
                        entry["role"], entry["format"], entry["records"] = "library", fmt, len(recs)
                        libs += recs
                        continue
                    if ext == ".tex":
                        txt = _tex_to_text(txt)
                        bib = re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", U.read_text(f), re.S)
                        if bib:
                            for i, m in enumerate(re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}([^\\]*(?:\\(?!bibitem|end)[^\\]*)*)", bib.group(0)), 1):
                                r = parse_string(_tex_to_text(m.group(2)), rel, "bibitem %d" % i)
                                r["key"], r["n"] = m.group(1), i
                                libs.append(r)
                    looks_list = len(re.findall(r"^\s*\[\d+\]|^\s*\d+\.\s+[A-Z\u3400-\u9fff]", txt, re.M)) >= 3 and \
                        len(re.findall(r"\[\d+(?:[-–,]\s*\d+)*\]", txt)) < 3 * len(re.findall(r"^\s*\[\d+\]", txt, re.M)) + 1 and \
                        not re.search(r"^#|\n#", txt)
                    if looks_list and re.search(r"refer|bib|librar|文献|refs", rel, re.I):
                        recs = sniff_and_parse(txt, rel)[1]
                        entry["role"], entry["format"], entry["records"] = "library", "text list", len(recs)
                        libs += recs
                    else:
                        u, refs = units_from_text(txt, rel, Path(rel).stem[:6].upper() or "M")
                        units += u
                        list_items += [("ref para %d" % (i + 1), t, rel) for i, t in enumerate(refs)]
                        entry["role"], entry["units"], entry["reference_paragraphs"] = "manuscript", len(u), len(refs)
                elif ext == ".docx":
                    paras = docx_paras(f)
                    txt = "\n\n".join(("# " + t) if s.lower().startswith("heading") else t for t, s in paras)
                    u, refs = units_from_text(txt, rel, "W")
                    units += u
                    list_items += [("ref para %d" % (i + 1), t, rel) for i, t in enumerate(refs)]
                    entry["role"], entry["units"], entry["reference_paragraphs"] = "manuscript", len(u), len(refs)
                elif ext == ".pdf":
                    txt = pdf_text(f)
                    if not txt.strip():
                        problems.append("%s: no text layer (scanned?) - OCR with `tesseract` if needed" % rel)
                        entry["role"] = "pdf (no text)"
                        continue
                    U.write_text(U.WORK / ("pdf_" + f.stem + ".txt"), txt)
                    u, refs = units_from_text(re.sub(r"\n(?=\S)", "\n\n", txt) if txt.count("\n\n") < 5 else txt, rel, "F")
                    entry["role"], entry["text_file"] = "pdf (text extracted)", str(U.WORK / ("pdf_" + f.stem + ".txt"))
                    if not units:
                        units += u
                        list_items += [("ref para %d" % (i + 1), t, rel) for i, t in enumerate(refs)]
                        entry["role"] = "manuscript (pdf)"
                    else:
                        entry["role"] = "source pdf (full text for claim checks)"
                elif ext in (".png", ".jpg", ".jpeg", ".gif", ".tif", ".tiff", ".bmp"):
                    entry["role"] = "image (cannot be viewed by the model; OCR with tesseract if it holds text)"
            except Exception as e:  # noqa: BLE001
                problems.append("%s: could not be read (%s)" % (rel, e))
                entry["role"] = "unreadable"
    list_refs = list(list_refs_pre)
    for loc, txt, src in list_items:
        pieces = _split_multi(txt)
        for k, piece in enumerate(pieces, 1):
            r = parse_string(piece, src, loc if len(pieces) == 1 else "%s item %d" % (loc, k))
            r["origin"] = "manuscript_list"
            list_refs.append(r)
    for r in libs:
        r.setdefault("origin", "library:" + str(r.get("src", "")))
    return {"case": case, "case_path": str(cpath) if cpath else "", "instruction": instruction_text(case),
            "units": units, "list_refs": list_refs, "libraries": libs, "files": files, "problems": problems,
            "used_case_keys": sorted(used_case_keys)}


def _split_multi(txt):
    """A reference paragraph may hold several entries: "[n]" numbered, "n." numbered, or one entry per line
    (author-year lists pasted without blank lines between entries)."""
    t = txt.strip()
    parts = re.split(r"\s+(?=\[\d{1,4}\]\s)", t)
    if len(parts) > 1:
        return [p for p in parts if len(p.strip()) > 10] or [txt]
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    if len(lines) >= 2:
        if sum(1 for ln in lines if re.match(r"^\d{1,4}[.)]\s", ln)) >= 2:
            out = []
            for ln in lines:
                if re.match(r"^\d{1,4}[.)]\s", ln) or not out:
                    out.append(ln)
                else:
                    out[-1] += " " + ln
            return [p for p in out if len(p) > 10] or [txt]
        if sum(1 for ln in lines if re.search(r"\b(?:19|20)\d{2}[a-z]?\b", ln)) >= 0.7 * len(lines):
            out = []
            for ln in lines:
                cont = out and not re.search(r"\b(?:19|20)\d{2}[a-z]?\b", ln) and (ln[:1].islower() or len(ln) < 40)
                if cont:
                    out[-1] += " " + ln
                else:
                    out.append(ln)
            return [p for p in out if len(p) > 10] or [txt]
    return [p for p in parts if len(p.strip()) > 10] or [txt]


def _tex_to_text(t):
    t = re.sub(r"(?<!\\)%.*", "", t)
    t = re.sub(r"\\(?:section|subsection|subsubsection)\*?\{([^}]*)\}", r"\n\n# \1\n\n", t)
    t = re.sub(r"\\(?:emph|textit|textbf)\{([^}]*)\}", r"\1", t)
    t = re.sub(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", "", t, flags=re.S)
    t = re.sub(r"\\(?:begin|end)\{[^}]*\}", "", t)
    return t
