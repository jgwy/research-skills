"""Case loading and source-aware material ingestion for the evidence-bound literature knowledge graph skill.

Pure standard library. Every paragraph unit is keyed by (source alias, paragraph id): S1 = first / primary paper,
S2 = second / secondary paper, ... in corpus-manifest order. Paragraph ids are kept exactly as supplied (organizer
JATS paragraph ids such as C01-P012, P012, S2-p7); the same id may exist in two papers, which is why every
reference is resolved inside one source.
"""
import glob, json, os, re, unicodedata
from xml.etree import ElementTree as ET

TEXT_KEYS = ("text", "content", "body", "paragraph", "value", "caption", "raw", "markdown")
ID_KEYS = ("paragraph_id", "para_id", "pid", "id", "block_id", "segment_id", "uid", "locator", "anchor")
SRC_KEYS = ("source_id", "paper_id", "source", "doc_id", "document_id", "article_id", "sid")
WORK = os.environ.get("KG_WORK", "/app/work/kg")
OUT = os.environ.get("KG_OUT", "/app/output")


def atomic_write(path, data, mode="w"):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        f.write(data)
    os.replace(tmp, path)


def write_json(path, obj):
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=1))


def read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def norm(s):
    """Normalise for matching: NFKC, lower case, unified quotes/dashes/minus, collapsed space."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"[‐-―−]", "-", s)
    s = s.replace(" ", " ").lower()
    return re.sub(r"\s+", " ", s).strip()


def squash(s):
    """Aggressive form for formula-tolerant matching: drop everything but letters/digits/CJK."""
    return re.sub(r"[^0-9a-z㐀-鿿]", "", norm(s))


def has_cjk(s):
    return bool(re.search(r"[㐀-鿿]", s or ""))


def find_case(path=None):
    for p in [path, "/input/case.json", "./input/case.json", "./case.json"]:
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return None


def load_case(path):
    try:
        return read_json(path), None
    except Exception as e:
        try:
            raw = open(path, encoding="utf-8", errors="replace").read()
        except Exception:
            raw = ""
        m = re.search(r'"case_id"\s*:\s*"([^"]+)"', raw)
        return ({"_raw_case_text": raw[:20000], "case_id": m.group(1) if m else ""},
                "case.json could not be parsed as JSON: %s (case_id recovered: %s)" % (e, m.group(1) if m else "none"))


# ------------------------------------------------------------------ sources

def _first_str(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    return None


def read_manifest(base):
    """Return list of source dicts from corpus-manifest*.json (or any json listing DOIs), in order."""
    cands = sorted(glob.glob(os.path.join(base, "**", "*manifest*.json"), recursive=True))
    for f in cands:
        try:
            obj = read_json(f)
        except Exception:
            continue
        lists = []

        def walk(o):
            if isinstance(o, list) and o and all(isinstance(x, dict) for x in o):
                if any(("doi" in x or "source_id" in x or "title" in x) for x in o):
                    lists.append(o)
                    return
            if isinstance(o, list):
                for x in o:
                    walk(x)
            elif isinstance(o, dict):
                for v in o.values():
                    walk(v)
        walk(obj)
        if lists:
            srcs = []
            for x in max(lists, key=len):
                authors = x.get("authors") or x.get("author") or x.get("lead_author") or []
                if isinstance(authors, str):
                    authors = [authors]
                srcs.append({"source_id": _first_str(x, ("source_id", "source_document_id", "document_id", "id", "paper_id", "key")) or "",
                             "role": str(x.get("role") or x.get("type") or ""),
                             "doi": x.get("doi") or "", "title": x.get("title") or "",
                             "authors": authors,
                             "license": x.get("license") or x.get("licence") or "",
                             "sha256": x.get("source_sha256") or x.get("sha256") or x.get("hash") or "",
                             "files": [str(y) for y in (x.get("files") or x.get("file") or [])] if isinstance(x.get("files") or x.get("file"), list) else ([str(x.get("files") or x.get("file"))] if (x.get("files") or x.get("file")) else []),
                             "raw": {k: v for k, v in x.items() if not isinstance(v, (list, dict)) or k in ("authors",)}})
            batches = [s["raw"].get("batch") for s in srcs]
            if all(str(b).isdigit() for b in batches):
                srcs.sort(key=lambda s: int(s["raw"]["batch"]))
            elif not any(batches):
                srcs.sort(key=lambda s: 0 if "primary" in s["role"].lower() or "original" in s["role"].lower() else 1)
            return srcs, os.path.relpath(f, base)
    return [], None


def _walk_units(obj, out, ctx_src=None, path=""):
    if isinstance(obj, dict):
        src = ctx_src
        sv = _first_str(obj, ("source_id", "paper_id", "doc_id", "document_id"))
        if sv and not any(k in obj for k in TEXT_KEYS if isinstance(obj.get(k), str)):
            src = sv
        for k, v in obj.items():
            if k in ("output_contract", "references", "reference_list", "refs", "bibliography"):
                continue
            _walk_units(v, out, src, (path + "." + k) if path else k)
    elif isinstance(obj, list):
        dicts = [x for x in obj if isinstance(x, dict)]
        texty = [x for x in dicts if any(isinstance(x.get(k), str) and x.get(k).strip() for k in TEXT_KEYS)]
        if dicts and len(texty) >= max(1, len(dicts) // 2) and any(_first_str(x, ID_KEYS) for x in texty):
            for i, x in enumerate(texty):
                txt = next(x[k] for k in TEXT_KEYS if isinstance(x.get(k), str) and x[k].strip())
                if isinstance(x.get("rows"), list) and x["rows"] and "|" not in txt:
                    try:
                        txt = txt + "\n" + "\n".join(" | ".join(str(c) for c in r) for r in x["rows"])
                    except Exception:
                        pass
                out.append({"pid": _first_str(x, ID_KEYS) or "%s[%d]" % (path, i), "text": txt,
                            "src": _first_str(x, ("source_id", "paper_id", "doc_id")) or ctx_src,
                            "section": str(x.get("section") or x.get("heading") or ""),
                            "kind": str(x.get("kind") or x.get("type") or "paragraph"),
                            "label": x.get("label") or ""})
            return
        for i, x in enumerate(obj):
            _walk_units(x, out, ctx_src, "%s[%d]" % (path, i))


def jats_text(path):
    """Return (full_text, {p_id: text}, meta) for a JATS XML file; tolerant of namespaces."""
    try:
        root = ET.parse(path).getroot()
    except Exception:
        return "", {}, {}
    def t(e):
        return re.sub(r"\s+", " ", "".join(e.itertext())).strip() if e is not None else ""
    paras = {}
    for i, e in enumerate(root.iter()):
        tag = e.tag.split("}")[-1]
        if tag in ("p", "caption", "title", "td", "th"):
            paras.setdefault(e.get("id") or "%s#%d" % (tag, i), t(e))
    meta = {"title": t(root.find(".//{*}article-title")) if root.find(".//{*}article-title") is not None else t(root.find(".//article-title"))}
    for a in root.iter():
        if a.tag.split("}")[-1] == "article-id" and a.get("pub-id-type") == "doi":
            meta["doi"] = t(a)
    return t(root), paras, meta


def ingest(case_path):
    """-> (sources, units, report). sources: list of dict(alias, source_id, role, doi, title, authors, files...)."""
    base = os.path.dirname(case_path) if case_path else ("/input" if os.path.isdir("/input") else os.getcwd())
    report = {"files": [], "problems": [], "notes": []}
    manifest, mfile = read_manifest(base)
    if mfile:
        report["files"].append({"file": mfile, "kind": "corpus-manifest", "sources": len(manifest)})
    files = sorted(f for f in glob.glob(os.path.join(base, "**", "*"), recursive=True) if os.path.isfile(f))
    extra = os.path.join(os.path.dirname(WORK), "material_extra")  # agent-made text of PDFs etc.
    files += sorted(f for f in glob.glob(os.path.join(extra, "*")) if os.path.isfile(f))
    raw_units = []
    xml_by_file = {}
    for f in files:
        name = os.path.basename(f)
        rel = os.path.relpath(f, base)
        ext = os.path.splitext(f)[1].lower()
        if (case_path and os.path.abspath(f) == os.path.abspath(case_path)) or "manifest" in name.lower():
            continue
        try:
            if ext == ".json":
                obj = read_json(f)
                found = []
                fsrc = obj.get("source_id") if isinstance(obj, dict) and isinstance(obj.get("source_id"), str) else None
                _walk_units(obj, found, fsrc)
                for u in found:
                    u["file"] = rel
                raw_units.extend(found)
                report["files"].append({"file": rel, "kind": "json-material" if found else "json-other", "units": len(found)})
            elif ext in (".xml", ".nxml"):
                full, paras, meta = jats_text(f)
                xml_by_file[rel] = {"text": full, "paras": paras, "meta": meta}
                report["files"].append({"file": rel, "kind": "publisher-xml", "paragraphs": len(paras), "doi": meta.get("doi", "")})
            elif ext in (".md", ".txt"):
                txt = open(f, encoding="utf-8", errors="replace").read()
                if name.lower() == "task.md" or "Runtime contract" in txt:
                    report["files"].append({"file": rel, "kind": "task-text"})
                    continue
                for j, para in enumerate([p.strip() for p in re.split(r"\n\s*\n", txt) if p.strip()], 1):
                    raw_units.append({"pid": "%s-s%d" % (os.path.splitext(name)[0], j), "text": para, "src": None,
                                      "section": "", "kind": "text", "label": "", "file": rel})
                report["files"].append({"file": rel, "kind": "text"})
            elif ext == ".pdf":
                report["files"].append({"file": rel, "kind": "pdf (not parsed by init; use pdftotext if no JSON text exists)"})
                report["notes"].append("%s: PDF present; JSON paragraph material is used for locators" % rel)
            else:
                report["files"].append({"file": rel, "kind": "other(%s)" % (ext or "none")})
        except Exception as e:
            report["problems"].append("%s: failed to read (%s: %s)" % (rel, type(e).__name__, e))

    # --- assign sources
    sources = []
    for i, m in enumerate(manifest, 1):
        sources.append(dict(m, alias="S%d" % i))
    def src_for_file(rel):
        low = rel.lower()
        direct = [s for s in sources if any(os.path.normpath(x).casefold() == os.path.normpath(low).casefold()
                                               for x in s.get("files", []))]
        if len(direct) == 1:
            return direct[0]
        similar = [s for s in sources if any(os.path.basename(x).casefold() == os.path.basename(low).casefold()
                                                for x in s.get("files", []))]
        if similar:
            return similar[0] if len(similar) == 1 else None
        if "primary" in low and sources:
            return sources[0]
        if "secondary" in low and len(sources) > 1:
            return sources[1]
        return None
    def src_by_id(sid):
        if not sid:
            return None
        for s in sources:
            if sid == s["source_id"] or sid.lower() == s["source_id"].lower() or sid == s["alias"] or (s["doi"] and sid.lower() == str(s["doi"]).lower()):
                return s
        return None
    for u in raw_units:
        s = src_by_id(u["src"]) or src_for_file(u["file"])
        if s is None and u["src"]:
            s = {"alias": "S%d" % (len(sources) + 1), "source_id": u["src"], "role": "", "doi": "", "title": "",
                 "authors": [], "license": "", "sha256": "", "files": [u["file"]], "raw": {}}
            sources.append(s)
            report["notes"].append("source %s not in manifest; added as %s" % (u["src"], s["alias"]))
        u["S"] = s["alias"] if s else None
    if not sources:
        files_with_units = sorted(set(u["file"] for u in raw_units))
        for i, f in enumerate(files_with_units, 1):
            sources.append({"alias": "S%d" % i, "source_id": os.path.splitext(f)[0], "role": "", "doi": "", "title": "",
                            "authors": [], "license": "", "sha256": "", "files": [f], "raw": {}})
        for u in raw_units:
            u["S"] = "S%d" % (files_with_units.index(u["file"]) + 1)
        report["problems"].append("no corpus manifest found: one source per material file assumed")
    orphan = [u for u in raw_units if not u["S"]]
    if orphan:
        report["problems"].append("%d units could not be assigned to a source (files: %s)" % (
            len(orphan), ", ".join(sorted(set(u["file"] for u in orphan)))))
    # --- dedupe (combined index + per-source files repeat the same paragraph); prefer per-source file text
    units, seen = [], {}
    for u in sorted([u for u in raw_units if u["S"]], key=lambda u: 0 if src_for_file(u["file"]) else 1):
        key = (u["S"], u["pid"])
        if key in seen:
            if norm(seen[key]["text"]) != norm(u["text"]):
                report["problems"].append("%s %s: text differs between %s and %s (kept %s)" % (
                    u["S"], u["pid"], seen[key]["file"], u["file"], seen[key]["file"]))
            seen[key].setdefault("also_in", []).append(u["file"])
            continue
        seen[key] = u
        units.append(u)
    order = {s["alias"]: i for i, s in enumerate(sources)}
    pos = {id(u): i for i, u in enumerate(raw_units)}
    units.sort(key=lambda u: (order.get(u["S"], 99), pos.get(id(u), 0)))
    # --- publisher XML per source
    for rel, x in xml_by_file.items():
        s = src_for_file(rel)
        if s is None and x["meta"].get("doi"):
            s = next((y for y in sources if y["doi"] and y["doi"].lower() == x["meta"]["doi"].lower()), None)
        if s is not None:
            s["xml_file"] = rel
            s["_xml_text"] = x["text"]
        else:
            report["notes"].append("%s: XML not matched to a source" % rel)
    for s in sources:
        s["n_units"] = sum(1 for u in units if u["S"] == s["alias"])
        if not s["n_units"]:
            report["problems"].append("%s (%s): no paragraph text found for this source" % (s["alias"], s["source_id"]))
    return sources, units, report


class Registry:
    """Resolve paragraph references inside a source."""

    def __init__(self, sources, units):
        self.sources = {s["alias"]: s for s in sources}
        self.units = {(u["S"], u["pid"]): u for u in units}
        self.alias = {}
        self.glob = {}
        for u in units:
            S, pid = u["S"], u["pid"]
            for a in self._forms(pid):
                self.alias.setdefault((S, a), pid)
                self.glob.setdefault(a, set()).add(S)
            for a in (S + ":" + pid, S + "-" + pid):
                self.glob.setdefault(a.lower(), set()).add(S)

    @staticmethod
    def _forms(pid):
        out = {pid, pid.lower()}
        m = re.search(r"(?:^|[-_:.])[Pp](\d+)$", pid)
        if m:
            n = int(m.group(1))
            out |= {"p%d" % n, "p%02d" % n, "p%03d" % n}
        return out

    def resolve(self, ref, default_S=None):
        """'P012' / 'S2:P012' / 'C01-S2-P012' -> (S, pid) or (None, reason)."""
        ref = ref.strip().strip(",;")
        m = re.match(r"^(S\d+)\s*[:/|]\s*(.+)$", ref)
        if m and m.group(1) in self.sources:
            S, r = m.group(1), m.group(2)
            pid = self.alias.get((S, r)) or self.alias.get((S, r.lower()))
            return (S, pid) if pid else (None, "%s has no paragraph %s" % (S, r))
        if default_S and ((default_S, ref) in self.alias or (default_S, ref.lower()) in self.alias):
            return default_S, self.alias.get((default_S, ref)) or self.alias[(default_S, ref.lower())]
        hits = self.glob.get(ref.lower(), set())
        if len(hits) == 1:
            S = next(iter(hits))
            return S, self.alias.get((S, ref)) or self.alias.get((S, ref.lower()))
        if len(hits) > 1:
            return None, "%s exists in %s; prefix the source (e.g. %s:%s)" % (ref, "/".join(sorted(hits)), sorted(hits)[0], ref)
        return None, "unknown paragraph id %s" % ref

    def text(self, S, pid):
        u = self.units.get((S, pid))
        return u["text"] if u else ""

    def source_text(self, S):
        return [(pid, u["text"]) for (s, pid), u in self.units.items() if s == S]
