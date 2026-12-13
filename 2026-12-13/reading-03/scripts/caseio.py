#!/usr/bin/env python3
"""caseio: robust case.json loading and material discovery (stdlib only).

Usage as a script:
    python3 caseio.py [/input/case.json] [--out /app/work/case_summary.json]
prints a JSON summary: case_id, output_contract keys, organizer blocks, every file under the input
directory (type, size, sha256), referenced-but-missing paths, sha256 mismatches, and the paragraph index
built from material.json (count, first ids).

Usage as a module:
    from caseio import load_case
    case = load_case()              # finds /input/case.json, ./case.json, $CASE_JSON ...
    case.case_id, case.contract, case.paragraphs["C01-P003"]["text"], case.files, case.problems
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

CASE_CANDIDATES = ["/input/case.json", "./case.json", "./input/case.json", "/app/input/case.json"]
TEXT_KEYS = ("text", "content", "paragraph", "body", "value", "raw", "markdown", "md", "html")
ID_KEYS = ("paragraph_id", "pid", "id", "para_id", "block_id", "ref_id", "reference_id", "source_id", "anchor", "key")
# bibliographic metadata, never body text to translate (author names, identifiers, links)
META_KEYS = ("authors", "author", "affiliations", "affiliation", "doi", "source_url", "url", "license", "pmid",
             "pmcid", "orcid", "emails", "email", "correspondence")
TYPE_BY_EXT = {
    ".pdf": "pdf", ".docx": "docx", ".doc": "doc", ".xlsx": "xlsx", ".xls": "xls", ".csv": "csv",
    ".tsv": "tsv", ".txt": "text", ".md": "text", ".markdown": "text", ".rst": "text", ".tex": "text",
    ".bib": "bib", ".ris": "ris", ".json": "json", ".jsonl": "jsonl", ".xml": "xml", ".nxml": "xml",
    ".html": "html", ".htm": "html", ".png": "image", ".jpg": "image", ".jpeg": "image",
    ".gif": "image", ".bmp": "image", ".tif": "image", ".tiff": "image", ".webp": "image", ".svg": "svg",
    ".pptx": "pptx", ".zip": "zip", ".yaml": "yaml", ".yml": "yaml",
}
MAGIC = [(b"%PDF", "pdf"), (b"\x89PNG", "image"), (b"\xff\xd8\xff", "image"), (b"GIF8", "image"),
         (b"PK\x03\x04", "zip"), (b"{", "json"), (b"[", "json")]


def decode_bytes(data):
    """Decode bytes trying utf-8-sig, utf-16 (BOM), gb18030, latin-1. Returns (text, encoding)."""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "gb18030", "big5"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def read_text(path):
    return decode_bytes(Path(path).read_bytes())[0]


def load_json_robust(path):
    """Parse JSON tolerating BOM, odd encodings, trailing commas, // comments and JSON Lines."""
    text = read_text(path)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    cleaned = re.sub(r"^\s*//.*$", "", text, flags=re.M)
    cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))  # raises if it is not JSONL either
    return rows


def sha256_file(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def sniff_type(path):
    ext = Path(path).suffix.lower()
    if ext in TYPE_BY_EXT:
        t = TYPE_BY_EXT[ext]
        if t == "zip":
            return _zip_kind(path)
        return t
    try:
        head = Path(path).read_bytes()[:8]
    except OSError:
        return "unknown"
    for magic, kind in MAGIC:
        if head.startswith(magic):
            return _zip_kind(path) if kind == "zip" else kind
    return "unknown"


def _zip_kind(path):
    import zipfile
    try:
        names = zipfile.ZipFile(path).namelist()
    except Exception:
        return "zip"
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    if "ppt/presentation.xml" in names:
        return "pptx"
    return "zip"


def find_case(path=None):
    cands = [path] if path else []
    if os.environ.get("CASE_JSON"):
        cands.append(os.environ["CASE_JSON"])
    cands += CASE_CANDIDATES
    for c in cands:
        if c and Path(c).is_file():
            return Path(c).resolve()
    for root in ("/input", "."):
        if Path(root).is_dir():
            hits = sorted(Path(root).rglob("case*.json"))
            if hits:
                return hits[0].resolve()
    raise FileNotFoundError("case.json not found; tried %s" % cands)


def iter_strings(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from iter_strings(v, path + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_strings(v, path + (str(i),))
    elif isinstance(obj, str):
        yield path, obj


PATH_RE = re.compile(r"^[\w./\-]+\.(%s)$" % "|".join(e.lstrip(".") for e in TYPE_BY_EXT), re.I)


def referenced_paths(obj):
    """Strings in the case that look like relative file names (artifacts/C01-fig1.png, material.json)."""
    out = []
    for p, s in iter_strings(obj):
        s2 = s.strip()
        if PATH_RE.match(s2) and not s2.startswith("http"):
            out.append((".".join(p), s2))
        else:  # file names embedded in prose: "见 organizer-workorder.json"
            for m in re.finditer(r"[\w\-/]+\.(?:json|pdf|docx|csv|png|jpg|xlsx|md|txt)\b", s2):
                out.append((".".join(p), m.group(0)))
    seen, uniq = set(), []
    for p, s in out:
        if s not in seen:
            seen.add(s)
            uniq.append((p, s))
    return uniq


def hash_requirements(obj):
    """Find {file: ..., sha256: ...} pairs anywhere in the case."""
    found = []
    if isinstance(obj, dict):
        f = obj.get("file") or obj.get("path") or obj.get("staged_path")
        h = obj.get("sha256")
        if isinstance(f, str) and isinstance(h, str):
            found.append((f, h.lower()))
        for v in obj.values():
            found += hash_requirements(v)
    elif isinstance(obj, list):
        for v in obj:
            found += hash_requirements(v)
    return found


def _first(d, keys):
    for k in keys:
        if k in d and isinstance(d[k], (str, int)) and str(d[k]).strip():
            return str(d[k])
    return None


def _text_of(d):
    for k in TEXT_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            return "\n".join(v)
    # tables: rows / cells
    for k in ("rows", "cells", "table", "data"):
        v = d.get(k)
        if isinstance(v, list) and v and all(isinstance(r, (list, tuple)) for r in v):
            return "\n".join(" | ".join(str(c) for c in r) for r in v)
    return None


def normalize_material(obj, prefix=""):
    """Turn an unknown material.json shape into an ordered list of paragraph dicts:
    {pid, text, section, kind, page, raw_keys}. Never drops text silently: unknown shapes are flattened."""
    paras = []

    def walk(o, section=None, path="root", kind_default=None):
        if isinstance(o, dict):
            text = _text_of(o)
            pid = _first(o, ID_KEYS)
            sec = o.get("section") or o.get("heading") or o.get("section_title") or section
            if text is not None and (pid or not any(isinstance(v, (list, dict)) for v in o.values())):
                paras.append({
                    "pid": pid or "%s#%d" % (prefix or "M", len(paras) + 1),
                    "text": text,
                    "section": sec if isinstance(sec, str) else None,
                    "kind": o.get("type") or o.get("kind") or o.get("role") or kind_default,
                    "page": o.get("page") or o.get("page_no"),
                    "raw_keys": sorted(o.keys()),
                    "path": path,
                })
                for k, v in o.items():  # nested children (e.g. captions inside figures)
                    if isinstance(v, (list, dict)) and k not in ("rows", "cells", "table", "data"):
                        walk(v, sec if isinstance(sec, str) else section, path + "." + k)
                return
            for k, v in o.items():
                if k in META_KEYS:
                    continue
                kd = "reference" if re.search(r"^(references?|bibliography|refs|citations)$", k, re.I) else kind_default
                if isinstance(v, str) and k not in TEXT_KEYS and len(v) > 200 and pid is None:
                    paras.append({"pid": "%s:%s" % (path, k), "text": v, "section": section,
                                  "kind": k, "page": None, "raw_keys": [k], "path": path + "." + k})
                elif isinstance(v, (list, dict)):
                    # dict keyed by paragraph id -> text
                    if isinstance(v, dict) and v and all(isinstance(x, str) for x in v.values()) \
                            and all(re.match(r"^[A-Za-z0-9_\-:#.]+$", kk) for kk in v.keys()) and len(v) > 2:
                        for kk, vv in v.items():
                            paras.append({"pid": kk, "text": vv, "section": section, "kind": None,
                                          "page": None, "raw_keys": [], "path": path + "." + k})
                    else:
                        walk(v, sec if isinstance(sec, str) else section, path + "." + k, kd)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                if isinstance(v, str) and v.strip():
                    paras.append({"pid": "%s#%d" % (prefix or "L", i + 1), "text": v, "section": section,
                                  "kind": kind_default, "page": None, "raw_keys": [], "path": "%s[%d]" % (path, i)})
                else:
                    walk(v, section, "%s[%d]" % (path, i), kind_default)

    walk(obj)
    # the paper title often sits in source.title / title, outside the paragraph list: translate it as unit TITLE
    if isinstance(obj, dict) and not any("title" in str(p.get("kind") or "").lower() for p in paras):
        src = obj.get("source") if isinstance(obj.get("source"), dict) else {}
        title = src.get("title") or (obj.get("title") if isinstance(obj.get("title"), str) else None)
        if isinstance(title, str) and title.strip() and paras and not any(p["text"].strip() == title.strip() for p in paras):
            paras.insert(0, {"pid": "TITLE", "text": title.strip(), "section": "Title", "kind": "title", "page": None,
                             "raw_keys": ["title"], "path": "root.source.title"})
    return paras


class Case:
    def __init__(self, path):
        self.path = Path(path)
        self.root = self.path.parent
        self.raw = load_json_robust(self.path)
        if not isinstance(self.raw, dict):
            self.raw = {"_list": self.raw}
        self.problems = []
        self.case_id = self.raw.get("case_id")
        if self.case_id is None:
            self.problems.append("case_id missing in case.json; using file stem")
            self.case_id = self.path.stem
        oc = self.raw.get("output_contract")
        if isinstance(oc, dict):
            self.contract = oc
        elif isinstance(oc, list):
            self.contract = {str(k): "" for k in oc}
        else:
            self.problems.append("output_contract missing or not a dict")
            self.contract = {}
        self.contract_keys = list(self.contract.keys())
        if "case_id" not in self.contract_keys:
            self.contract_keys.insert(0, "case_id")
        self.instruction = self.raw.get("task_instruction") or self.raw.get("instruction") or ""
        self.source = self.raw.get("source") or {}
        self.organizer = {k: v for k, v in self.raw.items() if k.startswith("organizer")}
        self.files = self.inventory()
        self._load_organizer_files()
        self.missing_refs = []
        for p, ref in referenced_paths(self.raw):
            if not self._resolve(ref):
                self.missing_refs.append({"field": p, "ref": ref})
        self.hash_checks = []
        for f, h in hash_requirements(self.raw):
            rp = self._resolve(f)
            if rp is None:
                self.hash_checks.append({"file": f, "expected": h, "status": "missing"})
            else:
                got = sha256_file(rp)
                self.hash_checks.append({"file": f, "expected": h, "actual": got,
                                         "status": "ok" if got == h else "mismatch"})
        self.paragraphs = {}
        self.paragraph_order = []
        self._load_materials()

    def _resolve(self, ref):
        ref = ref.strip()
        for base in (self.root, Path("/input"), Path.cwd(), self.root / "artifacts", self.root / "materials"):
            p = (base / ref)
            if p.is_file():
                return p
        name = Path(ref).name
        for f in self.files:
            if Path(f["path"]).name == name:
                return Path(f["abs"])
        return None

    def inventory(self, max_files=2000):
        out = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in sorted(filenames):
                p = Path(dirpath) / fn
                try:
                    size = p.stat().st_size
                except OSError:
                    continue
                out.append({"path": str(p.relative_to(self.root)), "abs": str(p), "type": sniff_type(p),
                            "size": size, "sha256": sha256_file(p) if size < 200 << 20 else None})
                if len(out) >= max_files:
                    self.problems.append("inventory truncated at %d files" % max_files)
                    return out
        return out

    def _load_organizer_files(self):
        for f in self.files:
            name = Path(f["path"]).name.lower()
            if name.startswith("organizer") and name.endswith(".json"):
                key = Path(name).stem.replace("-", "_")
                try:
                    data = load_json_robust(f["abs"])
                except Exception as e:  # keep going; record
                    self.problems.append("cannot parse %s: %s" % (f["path"], e))
                    continue
                if key in self.organizer and self.organizer[key] != data:
                    self.problems.append("organizer block %s differs between case.json and %s" % (key, f["path"]))
                self.organizer.setdefault(key, data)

    def _load_materials(self):
        for f in self.files:
            if f["abs"] == str(self.path):
                continue
            name = Path(f["path"]).name.lower()
            if f["type"] in ("json", "jsonl") and not name.startswith("organizer") and "anchor" not in name:
                try:
                    data = load_json_robust(f["abs"])
                except Exception as e:
                    self.problems.append("cannot parse %s: %s" % (f["path"], e))
                    continue
                paras = normalize_material(data, prefix=Path(name).stem)
                for p in paras:
                    p["file"] = f["path"]
                    pid = p["pid"]
                    if pid in self.paragraphs:
                        if self.paragraphs[pid]["text"] != p["text"]:
                            self.problems.append("duplicate paragraph id %s with different text" % pid)
                        continue
                    self.paragraphs[pid] = p
                    self.paragraph_order.append(pid)

    def material_text(self, with_ids=True, max_chars=None):
        parts = []
        for pid in self.paragraph_order:
            p = self.paragraphs[pid]
            parts.append("[%s] %s" % (pid, p["text"]) if with_ids else p["text"])
        s = "\n\n".join(parts)
        return s[:max_chars] if max_chars else s

    def files_of(self, *types):
        return [f for f in self.files if f["type"] in types]

    def summary(self):
        return {
            "case_path": str(self.path), "case_id": self.case_id, "contract_keys": self.contract_keys,
            "contract": self.contract, "topic": self.raw.get("topic_title") or self.raw.get("topic_id"),
            "domain_label": self.raw.get("domain"), "adaptation_flags": self.raw.get("adaptation_flags"),
            "source": self.source, "instruction_chars": len(self.instruction),
            "organizer_blocks": sorted(self.organizer.keys()),
            "files": [{k: f[k] for k in ("path", "type", "size", "sha256")} for f in self.files],
            "missing_refs": self.missing_refs, "hash_checks": self.hash_checks,
            "paragraph_count": len(self.paragraphs), "paragraph_chars": sum(len(p["text"]) for p in self.paragraphs.values()),
            "first_paragraph_ids": self.paragraph_order[:8], "problems": self.problems,
        }


def load_case(path=None):
    return Case(find_case(path))


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("case", nargs="?")
    ap.add_argument("--out", help="also write the summary JSON here")
    ap.add_argument("--dump-material", help="write all paragraphs as '[pid] text' to this file")
    a = ap.parse_args(argv)
    case = load_case(a.case)
    s = case.summary()
    js = json.dumps(s, ensure_ascii=False, indent=1)
    print(js)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(js, encoding="utf-8")
    if a.dump_material:
        Path(a.dump_material).parent.mkdir(parents=True, exist_ok=True)
        Path(a.dump_material).write_text(case.material_text(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
