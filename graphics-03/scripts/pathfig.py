#!/usr/bin/env python3
"""pathfig: source-traceable biological mechanism / pathway figures (editable SVG + PNG + PDF + result.json).

Subcommands (all paths default to the case layout /input, /app/work, /app/output):
  init                      inventory /input, extract source text, print the workorder, write a skeleton result.json
  find TERM [TERM...]       grep the extracted sources; prints file:page:line and the exact line (for quotes)
  draft [NAMES...]          first-draft spec from the text (names from the workorder if omitted) -> work/draft_spec.json
  check SPEC                lint a figure spec: schema, quotes found in sources, naming, compartments, data, legend
  build SPEC                check + render SVG + export PNG/PDF + pixel/text inspection + edit round-trip + result.json
  svgids IN.svg             list element ids, tags, texts of an existing SVG (to target edits)
  svgedit IN OUT OPS.json   source-preserving edit of an existing SVG by element id, then re-export and record
  export SVG                re-export any (hand-edited) SVG to PNG/PDF next to it and inspect
Standard library only; optional tools (matplotlib, PIL, rsvg-convert, cairosvg, pdftotext ...) are used when present.
"""
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pf_export  # noqa: E402
import pf_layout  # noqa: E402

INPUT = os.environ.get("PF_INPUT", "/input")
WORK = os.environ.get("PF_WORK", "/app/work")
OUT = os.environ.get("PF_OUTPUT", "/app/output")
SRC_DIR = os.path.join(WORK, "sources")
CONTRACT_DEFAULT = ["case_id", "status", "editable_source", "export_artifact", "content_map", "compliance_checks", "exceptions"]


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_case():
    p = os.path.join(INPUT, "case.json")
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception as ex:  # noqa: BLE001
        return {"_error": "cannot read %s: %s" % (p, ex)}


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def sh(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout + p.stderr
    except Exception as ex:  # noqa: BLE001
        return 1, str(ex)


# ----------------------------------------------------------------------------- init

def extract_text(path, dst):
    ext = path.lower().rsplit(".", 1)[-1]
    if ext == "pdf":
        if shutil.which("pdftotext"):
            rc, msg = sh(["pdftotext", "-layout", path, dst], 50)
            if rc == 0 and os.path.exists(dst) and os.path.getsize(dst) > 50:
                return "pdftotext"
        try:
            import fitz
            with open(dst, "w", encoding="utf-8") as f:
                f.write("\f".join(p.get_text() for p in fitz.open(path)))
            return "PyMuPDF"
        except Exception:  # noqa: BLE001
            pass
        try:
            import pdfplumber
            with pdfplumber.open(path) as pdf, open(dst, "w", encoding="utf-8") as f:
                f.write("\f".join((p.extract_text() or "") for p in pdf.pages))
            return "pdfplumber"
        except Exception:  # noqa: BLE001
            return None
    if ext == "docx":
        import zipfile
        try:
            x = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8", "replace")
            x = re.sub(r"</w:p>", "\n", x)
            open(dst, "w", encoding="utf-8").write(re.sub(r"<[^>]+>", "", x))
            return "docx-xml"
        except Exception:  # noqa: BLE001
            return None
    if ext in ("txt", "md", "json", "csv", "tsv", "tex", "html", "xml", "svg", "yaml", "yml", "drawio"):
        shutil.copyfile(path, dst)
        return "copy"
    return None


NONASCII_LETTER = re.compile(r"[^\x00-\x7f]")


def gap_forms(name):
    """How a name with Greek/other non-ASCII letters looks after a PDF extractor drops those glyphs:
    the name with and without the gap. Empty list for ASCII names."""
    name = str(name)
    if not NONASCII_LETTER.search(name):
        return []
    spaced = re.sub(r" {2,}", " ", NONASCII_LETTER.sub(" ", name)).strip()
    gone = NONASCII_LETTER.sub("", name).strip()
    return [f for f in dict.fromkeys([spaced, gone]) if len(f) >= 2 and f != name]


def glyph_report(src_texts, ref_texts, pdf_paths):
    """Detect glyphs lost in PDF text extraction (fonts without a Unicode map print nothing for Greek letters):
    gaps inside a name, and names that the workorder/data spell with Greek letters
    but whose gap form occurs in the source text."""
    rep = {"fonts_without_unicode": [], "gap_examples": [], "restore": {}}
    for p in pdf_paths:
        if shutil.which("pdffonts"):
            rc, out = sh(["pdffonts", p], 20)
            for ln in (out or "").splitlines()[2:]:
                cols = ln.split()
                if len(cols) >= 7 and cols[-3].lower() == "no" and cols[-5].lower() in ("yes", "no"):
                    rep["fonts_without_unicode"].append("%s: %s" % (os.path.basename(p), cols[0]))
    pat = re.compile(r"(?<![A-Za-z])([A-Za-z0-9]{1,6}- [A-Z][a-z]?)(?![A-Za-z])|(?<![A-Za-z0-9-])([A-Z] [A-Z][a-z]?)(?=[ ,.;:)\n])"
                     r"|(?<![A-Za-z0-9])([A-Za-z0-9][A-Za-z0-9-]{1,10}[0-9A-Z]) (?=[,.;:)])")  # last branch = trailing glyph lost
    seen = {}
    for t in src_texts:
        for m in pat.finditer(t):
            g = m.group(1) or m.group(2) or m.group(3)
            seen[g] = seen.get(g, 0) + 1
    rep["gap_examples"] = [g for g, n in sorted(seen.items(), key=lambda kv: -kv[1]) if n >= 2][:12]
    tokens = set()
    for t in ref_texts:
        for tok in re.findall(r"[A-Za-z0-9\u0370-\u03ff/-]*[\u0370-\u03ff][A-Za-z0-9\u0370-\u03ff/-]*", t):
            tokens.add(tok.strip("-/"))
    for tok in sorted(tokens):
        for f in gap_forms(tok):
            if any(re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(f), t) for t in src_texts):
                rep["restore"].setdefault(f, [])
                if tok not in rep["restore"][f]:
                    rep["restore"][f].append(tok)
                break
    return rep


def cmd_init(args):
    case = load_case()
    os.makedirs(SRC_DIR, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    files = []
    for p in sorted(glob.glob(os.path.join(INPUT, "**", "*"), recursive=True)):
        if os.path.isfile(p):
            files.append(p)
    print("== /input inventory (%d files)" % len(files))
    index = []
    for p in files:
        rel = os.path.relpath(p, INPUT)
        size = os.path.getsize(p)
        dst = os.path.join(SRC_DIR, rel.replace("/", "__") + ".txt")
        how = extract_text(p, dst) if rel not in ("task.md",) else None
        lines = sum(1 for _ in open(dst, encoding="utf-8", errors="replace")) if how else 0
        pages = open(dst, encoding="utf-8", errors="replace").read().count("\f") + 1 if how == "pdftotext" else None
        index.append({"file": rel, "bytes": size, "text": os.path.relpath(dst, WORK) if how else None, "extractor": how,
                      "lines": lines, "pages": pages, "sha256": pf_export.sha(p)})
        print("  %-48s %9d B  text=%s lines=%s%s" % (rel, size, how or "-", lines, " pages=%d" % pages if pages else ""))
    write_json(os.path.join(SRC_DIR, "index.json"), index)
    try:  # lost-glyph check (Greek letters dropped by the PDF extractor)
        srcs = [open(os.path.join(WORK, it["text"]), encoding="utf-8", errors="replace").read()
                for it in index if it.get("text") and it["file"].lower().endswith(".pdf")]
        refs = [open(os.path.join(WORK, it["text"]), encoding="utf-8", errors="replace").read()
                for it in index if it.get("text") and not it["file"].lower().endswith(".pdf")]
        grep_ = glyph_report(srcs, refs, [p for p in files if p.lower().endswith(".pdf")])
        write_json(os.path.join(SRC_DIR, "glyphs.json"), grep_)
        if grep_["gap_examples"] or grep_["restore"]:
            print("== LOST GLYPHS: the PDF text has gaps where letters (usually Greek) were dropped%s." % (
                " (fonts without Unicode map: %s)" % ", ".join(grep_["fonts_without_unicode"][:3]) if grep_["fonts_without_unicode"] else ""))
            if grep_["gap_examples"]:
                print("   gap forms seen: %s" % ", ".join(repr(g) for g in grep_["gap_examples"]))
            for f, toks in grep_["restore"].items():
                print("   %r in the source may stand for %s (spelled so in workorder/case/data)%s" % (
                    f, " or ".join(repr(t) for t in toks), "; decide each occurrence from context" if len(toks) > 1 else ""))
            print("   Labels must use the correct symbol with its Greek letter (from the workorder/data spelling or "
                  "standard nomenclature), never the gap form or an ASCII stand-in (a/b/k for alpha/beta/kappa). "
                  "Quotes may be copied as extracted; `check` matches them either way. Record one exception "
                  "`text_extraction` naming the restored symbols.")
    except Exception as ex:  # noqa: BLE001
        print("  (glyph check skipped: %s)" % ex)
    print("== case.json keys:", ", ".join(case.keys()))
    for k, v in case.items():
        s = json.dumps(v, ensure_ascii=False)
        print("  %s: %s" % (k, s if len(s) < 600 else s[:600] + " ...[%d chars; read the file]" % len(s)))
    wos = [p for p in files if "workorder" in os.path.basename(p).lower() or "work_order" in os.path.basename(p).lower()]
    for w in wos:
        txt = open(w, encoding="utf-8", errors="replace").read()
        print("== workorder %s (%d chars)" % (os.path.relpath(w, INPUT), len(txt)))
        print(txt[:2500] + ("\n...[truncated; cat the file for the rest]" if len(txt) > 2500 else ""))
    contract = case.get("output_contract") or CONTRACT_DEFAULT
    res_path = os.path.join(OUT, "result.json")
    if not os.path.exists(res_path):
        skel = {k: None for k in contract}
        skel.update({"case_id": case.get("case_id", "unknown"), "status": "partial",
                     "editable_source": {"note": "not yet produced"}, "export_artifact": [],
                     "content_map": {"entities": [], "edges": []}, "compliance_checks": [],
                     "exceptions": [{"type": "in_progress", "detail": "skeleton written by pathfig init at %s" % now()}]})
        write_json(res_path, skel)
        print("== skeleton written:", res_path)
    print("== next: read the workorder + sources (pathfig.py find TERM), write %s/spec.json, then check/build" % WORK)


def cmd_find(args):
    terms = [t for t in args if not t.startswith("--")]
    ctx = 0
    idx = json.load(open(os.path.join(SRC_DIR, "index.json")))
    hits = 0
    for it in idx:
        if not it.get("text") or it["file"].endswith(("workorder.json",)):
            continue
        txt = open(os.path.join(WORK, it["text"]), encoding="utf-8", errors="replace").read()
        page, lineno = 1, 0
        for page_txt in txt.split("\f"):
            for ln in page_txt.split("\n"):
                lineno += 1
                if any(re.search(re.escape(t), ln, re.I) for t in terms):
                    hits += 1
                    if hits <= 60:
                        print("%s:p%d:L%d: %s" % (it["file"], page, lineno, re.sub(r"\s+", " ", ln.strip())[:220]))
            page += 1
    if hits > 60:
        print("... %d more hits; narrow the terms" % (hits - 60))
    if not hits:
        print("no hits for", terms)


# ----------------------------------------------------------------------------- check

def norm_txt(s):
    s = str(s).lower()
    s = s.replace("‐", "-").replace("‑", "-").replace("–", "-").replace("—", "-").replace("−", "-")
    s = s.replace("ﬁ", "fi").replace("ﬂ", "fl")
    s = re.sub(r"-\s*\n\s*", "", s)
    return re.sub(r"[^0-9a-zͰ-Ͽ一-鿿]+", "", s)


def load_sources():
    out = {}
    try:
        idx = json.load(open(os.path.join(SRC_DIR, "index.json")))
    except Exception:  # noqa: BLE001
        return out
    for it in idx:
        if it.get("text"):
            out[it["file"]] = open(os.path.join(WORK, it["text"]), encoding="utf-8", errors="replace").read()
    return out


def find_quote(quote, sources, prefer=None):
    q = norm_txt(quote)
    if len(q) < 6:
        return None
    order = sorted(sources, key=lambda f: 0 if prefer and (prefer in f or f in str(prefer)) else 1)
    for f in order:
        flat = norm_txt(sources[f])
        if q in flat:
            return f
    qa = re.sub(r"[^0-9a-z]", "", q)  # extractor may have dropped Greek glyphs: compare without them
    if len(qa) >= 6:
        for f in order:
            if qa in re.sub(r"[^0-9a-z]", "", norm_txt(sources[f])):
                return f
    return None


def read_csv_value(ref):
    import csv
    path = ref.get("file", "")
    if not os.path.isabs(path):
        path = os.path.join(INPUT, path)
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096); f.seek(0)
        rows = list(csv.DictReader(f, delimiter="\t" if sample.count("\t") > sample.count(",") else ","))
    for r in rows:
        if all(str(r.get(k, "")).strip() == str(v) for k, v in (ref.get("match") or {}).items()):
            return float(r[ref["column"]])
    raise KeyError("no row matches %s" % ref.get("match"))


HUMAN = ("human", "homo sapiens", "h. sapiens", "hs")
MOUSE = ("mouse", "mus musculus", "m. musculus", "mm", "rat", "rattus norvegicus")


def check_spec(spec, sources):
    issues, ok = [], []

    def add(level, code, what, detail):
        issues.append({"level": level, "check": code, "element": what, "detail": detail})
    ents, edges = spec.get("entities") or [], spec.get("edges") or []
    if not sources:
        add("error", "trace.no_sources", "sources", "no extracted source text in %s; run `pathfig.py init` first" % SRC_DIR)
    if not ents:
        add("error", "schema", "entities", "no entities")
    ids = {}
    for e in ents:
        if "id" not in e or not re.fullmatch(r"[A-Za-z0-9_.:-]+", str(e["id"])):
            add("error", "schema", str(e.get("id")), "entity id missing or has spaces/special chars")
        if e.get("id") in ids:
            add("error", "schema", e["id"], "duplicate entity id")
        ids[e.get("id")] = e
    labels = {}
    for e in ents:
        key = (str(e.get("label", e.get("id"))).strip().lower(), pf_layout.norm_node_type(e.get("type")))
        if key in labels and ids.get(labels[key], {}).get("compartment") == e.get("compartment"):
            add("warning", "naming.duplicate", e["id"], "same label and type as %s (synonym drawn twice?)" % labels[key])
        labels[key] = e["id"]
    raw_types = {}
    for i, ed in enumerate(edges):
        ed.setdefault("id", "e%d" % (i + 1))
        t = pf_layout.norm_edge_type(ed.get("type"))
        if str(ed.get("type", "")).lower() not in pf_layout.EDGE_STYLES:
            raw_types[ed["id"]] = (ed.get("type"), t)
        for end in ("from", "to"):
            if ed.get(end) not in ids:
                add("error", "schema", ed["id"], "%s endpoint %r is not an entity id" % (end, ed.get(end)))
        if t == "unknown":
            add("warning", "semantics.sign", ed["id"], "interaction type/sign unknown; drawn dashed with '?' - say why in exceptions")
    for eid, (raw, t) in raw_types.items():
        add("info", "semantics.mapped", eid, "type %r mapped to %r" % (raw, t))
    # source trace; a missing quote is auto-located (first sentence naming the entity / both edge ends)
    n_ver = n_tot = n_auto = 0
    sents = None
    byid_ = {e.get("id"): e for e in ents}

    def names_of(e):
        out = [str(e.get("label", e.get("id", ""))).split("\n")[0]] + list(e.get("aliases") or [])
        out += [g for n in list(out) for g in gap_forms(n)]  # as the name reads after lost Greek glyphs
        return [n for n in out if n and len(n) >= 2]

    def locate(need, etype=None):
        nonlocal sents
        import pf_draft
        if sents is None:
            sents = pf_draft.sentences(sources)
        verb = "|".join(rx for rx, t in pf_draft.VERBS if t == etype) if etype else ""
        hits = [(f, pg, s_) for f, pg, s_ in sents
                if all(any(re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), s_) for n in grp) for grp in need)]
        if not hits:  # sentence-initial capitals etc.: retry ignoring case
            hits = [(f, pg, s_) for f, pg, s_ in sents
                    if all(any(re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(n), s_, re.I) for n in grp)
                           for grp in need)]
        if verb:
            hits = [h for h in hits if re.search(verb, h[2], re.I)] + [h for h in hits if not re.search(verb, h[2], re.I)]
        if not hits:
            return None
        f, pg, s_ = hits[0]
        return f, pg, (s_ if len(s_) <= 260 else s_[:260])
    for kind, items in (("entity", ents), ("edge", edges)):
        for x in items:
            src = x.get("source") or {}
            x["source"] = src
            n_tot += 1
            q = src.get("quote")
            if not q:
                if src.get("basis") in ("workorder", "data", "convention") and src.get("locator"):
                    x["_verified"] = "basis:" + src["basis"]
                    n_ver += 1
                    continue
                if kind == "entity":
                    need = [names_of(x)]
                else:
                    a, b = byid_.get(x.get("from")), byid_.get(x.get("to"))
                    need = [names_of(a), names_of(b)] if a and b else None
                hit = locate(need, pf_layout.norm_edge_type(x.get("type")) if kind == "edge" else None) if need else None
                if hit:
                    src.update({"file": hit[0], "locator": "p%d (auto-located)" % hit[1], "quote": hit[2]})
                    x["_verified"] = "auto-located:" + hit[0]
                    n_ver += 1
                    n_auto += 1
                    if kind == "edge":
                        add("info", "trace.auto_located", x.get("id"), "quote auto-located (sentence naming both ends); "
                            "confirm it states this %s: %r" % (pf_layout.norm_edge_type(x.get("type")), hit[2][:90]))
                    continue
                add("error", "trace.missing", x.get("id"), "%s has no source.quote and no sentence names %s; add an "
                    "exact clause as source.quote, or basis+locator if it comes from the workorder/data" % (
                        kind, "it" if kind == "entity" else "both ends"))
                x["_verified"] = "missing"
                continue
            f = find_quote(q, sources, src.get("file"))
            if f:
                x["_verified"] = "verified:" + f
                n_ver += 1
            else:
                x["_verified"] = "not_found"
                add("error", "trace.quote_not_found", x.get("id"), "quote not found verbatim in any source (copy an exact "
                    "clause from `pathfig.py find` output, or delete the quote to auto-locate): %r" % q[:90])
    ok.append("trace: %d/%d elements verified in sources (%d auto-located)" % (n_ver, n_tot, n_auto))
    # names appear in sources
    allflat = norm_txt(" ".join(sources.values()))
    for e in ents:
        names = [e.get("label", e["id"])] + list(e.get("aliases") or []) + ([e["source_name"]] if e.get("source_name") else [])
        if not any(norm_txt(n) and norm_txt(n.split("\n")[0]) in allflat for n in names):
            add("warning", "naming.not_in_source", e["id"], "label/aliases not found in sources; add the source spelling to aliases")
    # naming conventions
    for e in ents:
        t = pf_layout.norm_node_type(e.get("type"))
        lab = str(e.get("label", e["id"])).split("\n")[0]
        sp = str(e.get("species", spec.get("species", ""))).lower()
        if t == "gene" and re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{1,12}", lab):
            if sp in HUMAN and lab != lab.upper():
                add("warning", "naming.gene_case", e["id"], "human gene symbols are upper case (HGNC), got %r" % lab)
            if sp in MOUSE and not (lab[0].isupper() and lab[1:] == lab[1:].lower()):
                add("warning", "naming.gene_case", e["id"], "mouse/rat gene symbols are Capitalised (MGI/RGD), got %r" % lab)
        if t == "complex" and not e.get("members"):
            add("info", "naming.complex_members", e["id"], "complex without members list")
    # gene vs protein with the same symbol: fine if both typed; flag same symbol typed differently w/o 'product' edge
    sym = {}
    for e in ents:
        sym.setdefault(str(e.get("label", "")).split("\n")[0].upper(), []).append(e)
    for s, group in sym.items():
        types = {pf_layout.norm_node_type(g.get("type")) for g in group}
        comps_ = {g.get("compartment") for g in group}
        if len(group) > 1 and len(types) == 1 and len(comps_) == len(group):
            ok.append("naming: %s drawn once per compartment %s (same molecule, different location)" % (s, sorted(comps_)))
        if len(group) > 1 and "gene" in types and len(types) > 1:
            linked = any(ed.get("from") in [g["id"] for g in group] and ed.get("to") in [g["id"] for g in group] for ed in edges)
            ok.append("naming: %s drawn as gene (italic) and as product (upright)%s" % (s, "" if linked else " - consider a transcription/translation edge"))
    # localisation
    comps = {c["id"]: c for c in spec.get("compartments") or []}
    for e in ents:
        t = pf_layout.norm_node_type(e.get("type"))
        c = str(e.get("compartment", "cytoplasm")).lower()
        mem = "membrane" in c or comps.get(e.get("compartment"), {}).get("kind") == "membrane"
        if t == "receptor" and not mem:
            add("warning", "topology.receptor", e["id"], "receptor/channel not placed on a membrane compartment")
        if t == "ligand" and "extracellular" not in c and "lumen" not in c and "space" not in c:
            add("info", "topology.ligand", e["id"], "ligand outside extracellular space (ok for intracellular ligands)")
        if t in ("gene",) and "nucle" not in c and "chromo" not in c and "mito" not in c and "plasmid" not in c and "cytoplasm" != c[:9]:
            pass
        if t == "gene" and "nucle" not in c:
            add("info", "topology.gene", e["id"], "gene not in a nucleus compartment (fine for prokaryotes/organelles)")
    for ed in edges:
        t = pf_layout.norm_edge_type(ed.get("type"))
        a, b = ids.get(ed.get("from")), ids.get(ed.get("to"))
        if not a or not b:
            continue
        if t in ("transcription", "repression") and pf_layout.norm_node_type(b.get("type")) not in ("gene", "rna", "process"):
            add("warning", "semantics.transcription", ed["id"], "transcriptional edge should end on a gene/RNA node")
        if t in ("translocation", "secretion") and a.get("compartment") == b.get("compartment"):
            add("warning", "topology.translocation", ed["id"], "translocation between nodes in the same compartment")
    # isolated
    used = {ed.get("from") for ed in edges} | {ed.get("to") for ed in edges}
    for e in ents:
        if e["id"] not in used:
            add("info", "layout.isolated", e["id"], "entity has no interactions")
    # data encoding
    enc = (spec.get("data_encoding") or {}).get("node_fill")
    if enc:
        field = enc.get("field", "value")
        dom = enc.get("domain") or [-2, 0, 2]
        vals = [e.get(field) for e in ents if isinstance(e.get(field), (int, float))]
        if not vals:
            add("error", "data.empty", field, "node_fill declared but no entity carries a numeric %r" % field)
        for e in ents:
            v = e.get(field)
            if isinstance(v, (int, float)) and (v < min(dom) or v > max(dom)):
                add("warning", "data.clipped", e["id"], "%s=%g outside legend domain %s (colour saturates)" % (field, v, dom))
            if isinstance(v, (int, float)):
                ref = e.get("data_ref")
                if not ref:
                    add("warning", "data.trace", e["id"], "value without data_ref {file,match,column}")
                else:
                    try:
                        got = read_csv_value(ref)
                        if abs(got - float(v)) > 1e-6 * max(1, abs(got)) + float(ref.get("tol", 0)):
                            add("error", "data.mismatch", e["id"], "%s=%g but %s says %g" % (field, v, ref.get("file"), got))
                        else:
                            e["_data_verified"] = True
                    except Exception as ex:  # noqa: BLE001
                        add("error", "data.unreadable", e["id"], "data_ref failed: %s" % ex)
        if enc.get("scale", "diverging") == "diverging" and len(dom) == 3 and dom[1] != 0 and not enc.get("center_reason"):
            add("warning", "legend.diverging_center", field, "diverging scale centred at %g, not 0: use [-m, 0, m] for fold changes "
                "or a sequential scale ('scale': 'sequential', domain [lo, hi]) for one-sided data; or give center_reason" % dom[1])
        if not enc.get("label"):
            add("warning", "legend.label", field, "colour scale without a legend label (units/meaning)")
    # requirements from the workorder
    req = spec.get("requirements") or {}
    def resolve(name):
        """All entity ids a requirement name can mean (id, label, alias, case/space/hyphen-insensitive)."""
        k = norm_txt(name)
        return {e["id"] for e in ents if k and (k == norm_txt(e["id"]) or k in [norm_txt(n) for n in
                [str(e.get("label", "")).replace("\n", " ")] + list(e.get("aliases") or [])])}
    for r in req.get("required_entities") or []:
        if not resolve(r):
            add("error", "coverage.entity", r, "required by the workorder but no entity has this id/label/alias "
                "(add it, or add the workorder spelling to an entity's aliases)")
    for r in req.get("required_edges") or []:
        try:
            a, b = (r.get("from"), r.get("to")) if isinstance(r, dict) else (r[0], r[1])
        except Exception:  # noqa: BLE001
            add("info", "coverage.edge_format", str(r)[:40], "use [\"from\", \"to\"] pairs (ids or labels)")
            continue
        A, B = resolve(a), resolve(b)
        if not any((ed.get("from") in A and ed.get("to") in B) or (ed.get("from") in B and ed.get("to") in A) for ed in edges):
            add("warning", "coverage.edge", "%s->%s" % (a, b), "no edge between any node named %s and any named %s" % (a, b))
    if len(ents) > 40:
        add("warning", "readability.size", "entities", "%d entities: consider splitting into panels or collapsing families" % len(ents))
    for e in ents:
        if len(str(e.get("label", ""))) > 26 and "\n" not in str(e.get("label", "")):
            add("info", "readability.label", e["id"], "long label; use \\n to wrap")
    return issues, ok


def print_check(issues, ok, limit=40):
    lv = {"error": 0, "warning": 0, "info": 0}
    for i in issues:
        lv[i["level"]] += 1
    print("check: %d error, %d warning, %d info" % (lv["error"], lv["warning"], lv["info"]))
    for o in ok:
        print("  ok:", o)
    shown = 0
    for lvl in ("error", "warning", "info"):
        for i in issues:
            if i["level"] == lvl and shown < limit:
                print("  %-7s %-26s %-18s %s" % (lvl, i["check"], str(i["element"])[:18], i["detail"][:150]))
                shown += 1
    if len(issues) > shown:
        print("  ... %d more in check_report.json" % (len(issues) - shown))


def load_spec(path):
    raw = open(path, encoding="utf-8").read()
    try:
        spec = json.loads(raw)
    except json.JSONDecodeError as ex:
        lines = raw.splitlines()
        print("spec JSON error: %s\n  line %d: %s" % (ex, ex.lineno, lines[ex.lineno - 1][:200] if ex.lineno <= len(lines) else ""))
        print("fix that line (no comments, no trailing commas) and rerun")
        sys.exit(2)
    spec["_spec_sha"] = hashlib.sha256(raw.encode()).hexdigest()[:12]
    return spec


def cmd_check(args):
    spec = load_spec(args[0])
    issues, ok = check_spec(spec, load_sources())
    write_json(os.path.join(WORK, "check_report.json"), {"issues": issues, "ok": ok})
    print_check(issues, ok)


# ----------------------------------------------------------------------------- build

def svg_samples(svg_path, spec):
    import xml.etree.ElementTree as ET
    root = ET.parse(svg_path).getroot()
    out = {}
    for el in root.iter():
        i = el.get("id") or ""
        if i.startswith("legend-swatch-") and el.tag.endswith("rect"):
            out[i] = (float(el.get("x")), float(el.get("y")), float(el.get("width")), float(el.get("height")), el.get("fill"))
        if i.startswith("node-"):
            first = next(iter(el), None)
            if first is not None and first.tag.endswith("rect") and first.get("fill", "").startswith("#"):
                x, y, h = float(first.get("x")), float(first.get("y")), float(first.get("height"))
                out[i] = (x + 2, y + h / 2 - 2, 4, 4, first.get("fill"))
    return out


def export_and_inspect(svg_path, base, dpi, spec_labels, ent_ids, edge_ids, swatches=None):
    png, pdf = base + ".png", base + ".pdf"
    log = pf_export.export_all(svg_path, png, pdf, dpi=dpi)
    arts = [{"format": "svg", "path": svg_path, "role": "editable source (layered, live text)",
             "inspection": pf_export.inspect_svg(svg_path, ent_ids, edge_ids)}]
    if os.path.exists(png):
        ins = pf_export.inspect_png(png, log["canvas_px"], swatches or {})
        arts.append({"format": "png", "path": png, "renderer": log["png_renderer"], "dpi_requested": dpi, "inspection": ins})
    if os.path.exists(pdf):
        arts.append({"format": "pdf", "path": pdf, "renderer": log["pdf_renderer"], "inspection": pf_export.inspect_pdf(pdf, spec_labels)})
    return arts, log


def cmd_build(args):
    spec_path = args[0]
    spec = load_spec(spec_path)
    case = load_case()
    sources = load_sources()
    issues, ok = check_spec(spec, sources)
    print_check(issues, ok, limit=25)
    fid = re.sub(r"[^A-Za-z0-9_.-]+", "_", spec.get("figure_id", "figure"))
    svg_text, lay = pf_layout.build_svg(spec)
    svg_path = os.path.join(OUT, fid + ".svg")
    os.makedirs(OUT, exist_ok=True)
    open(svg_path, "w", encoding="utf-8").write(svg_text)
    shutil.copyfile(spec_path, os.path.join(OUT, fid + ".spec.json"))
    dpi = int((spec.get("export") or {}).get("dpi", 300))
    ents, edges = spec.get("entities", []), spec.get("edges", [])
    labels = [str(e.get("label", e["id"])).split("\n")[0] for e in ents]
    arts, log = export_and_inspect(svg_path, os.path.join(OUT, fid), dpi, labels, [e["id"] for e in ents],
                                   [e["id"] for e in edges], svg_samples(svg_path, spec))
    # physical size
    wmm = (spec.get("export") or {}).get("width_mm")
    W, H = lay["canvas_px"]
    phys = {"canvas_px": [W, H], "svg_user_units": "px (96 per inch)",
            "print_width_mm_at_96ppi": round(W / 96 * 25.4, 1)}
    if wmm:
        phys["target_width_mm"] = wmm
        phys["effective_dpi_at_target_width"] = round(
            next((a["inspection"]["width_px"] for a in arts if a["format"] == "png"), 0) / (float(wmm) / 25.4), 1)
    # edit round trip on a copy (proves the source is editable and re-exportable without touching other elements)
    edit = edit_roundtrip(svg_path, ents, dpi)
    result = assemble_result(case, spec, issues, ok, lay, arts, log, phys, edit, svg_path)
    write_json(os.path.join(OUT, "result.json"), result)
    write_json(os.path.join(WORK, "check_report.json"), {"issues": issues, "ok": ok, "layout": lay})
    print("== build: status=%s svg=%s png=%s(%s) pdf=%s(%s)" % (
        result["status"], os.path.basename(svg_path), "yes" if any(a["format"] == "png" for a in arts) else "NO",
        log["png_renderer"], "yes" if any(a["format"] == "pdf" for a in arts) else "NO", log["pdf_renderer"]))
    for a in arts:
        ins = a["inspection"]
        if a["format"] == "png":
            bad = [c["element"] for c in ins.get("colour_samples", []) if not c["match"]]
            print("  png %sx%s ink/quadrant=%s colour samples ok=%d/%d %s" % (
                ins["width_px"], ins["height_px"], ins.get("ink_fraction_by_quadrant"),
                len(ins.get("colour_samples", [])) - len(bad), len(ins.get("colour_samples", [])), ("bad=" + ",".join(bad[:5])) if bad else ""))
        if a["format"] == "pdf":
            print("  pdf page_mm=%s fonts=%s missing labels in text=%s" % (ins.get("page_mm"), ins.get("fonts"), ins.get("labels_missing_in_pdf_text")))
        if a["format"] == "svg":
            print("  svg layers=%s text=%d missing ents=%s edges=%s" % (ins["layers"], ins["text_elements"], ins["entities_missing"], ins["edges_missing"]))
    print("  layout warnings:", lay["warnings"][:8] or "none", "| feedback edges:", lay["feedback_edges"])
    print("  edit round-trip:", edit.get("verdict"))
    print("== result.json written; review it, then add notes via spec 'notes'/'exceptions' and rebuild if needed")


def edit_roundtrip(svg_path, ents, dpi):
    d = os.path.join(OUT, "edit_check")
    os.makedirs(d, exist_ok=True)
    if not ents:
        return {"verdict": "skipped (no entities)"}
    e = ents[0]
    old = str(e.get("label", e["id"])).split("\n")[0]
    new = old + " [edited]"
    dst = os.path.join(d, "edited.svg")
    r = pf_export.svg_edit(svg_path, dst, [{"op": "set_text", "id": "label-" + e["id"], "value": new}])
    expected = {"label-" + e["id"], "node-" + e["id"], "layer-entities"}
    unexpected = [c for c in r["changed_ids"] if c not in expected]
    log = pf_export.export_all(dst, os.path.join(d, "edited.png"), os.path.join(d, "edited.pdf"), dpi=min(dpi, 120))
    pdf_ok = None
    if os.path.exists(os.path.join(d, "edited.pdf")):
        ins = pf_export.inspect_pdf(os.path.join(d, "edited.pdf"), [new])
        pdf_ok = ins.get("labels_missing_in_pdf_text") == []
    ok = r["applied"][0]["status"] == "ok" and not unexpected and pdf_ok is not False
    return {"test": "relabel %r -> %r on a copy, re-export from the edited SVG" % (old, new), "svg": os.path.relpath(dst, OUT),
            "changed_ids": r["changed_ids"], "unexpected_changes": unexpected, "untouched_elements": r["unchanged_count"],
            "re_export": {"png": log["png_renderer"], "pdf": log["pdf_renderer"]}, "new_label_in_pdf_text": pdf_ok,
            "verdict": "pass" if ok else "fail"}


def assemble_result(case, spec, issues, ok, lay, arts, log, phys, edit, svg_path):
    contract = case.get("output_contract") or CONTRACT_DEFAULT
    ents, edges = spec.get("entities", []), spec.get("edges", [])
    enc = spec.get("data_encoding") or {}
    rel = lambda p: os.path.relpath(p, OUT) if p.startswith(OUT) else p  # noqa: E731
    errors = [i for i in issues if i["level"] == "error"]
    have = {a["format"] for a in arts}
    want = set((spec.get("export") or {}).get("formats", ["svg", "png", "pdf"]))
    status = "complete" if want <= have and not errors and edit.get("verdict") == "pass" else "partial"
    if "svg" not in have:
        status = "failed"
    ent_rows = []
    for e in ents:
        src = e.get("source") or {}
        ent_rows.append({"id": e["id"], "label": e.get("label"), "type": e.get("type"),
                         "drawn_as": pf_layout.norm_node_type(e.get("type")), "compartment": e.get("compartment"),
                         "species": e.get("species", spec.get("species")), "identifier": e.get("identifier"),
                         "aliases": e.get("aliases"), "members": e.get("members"), "states": e.get("states"),
                         "data_value": {k: e.get(k) for k in [enc.get("node_fill", {}).get("field")] if k and e.get(k) is not None} or None,
                         "data_verified_against_file": e.get("_data_verified"),
                         "source": {"file": src.get("file"), "locator": src.get("locator"), "quote": src.get("quote"),
                                    "basis": src.get("basis")},
                         "trace_status": e.get("_verified"), "svg_id": "node-" + e["id"], "note": e.get("note")})
    edge_rows = []
    for ed in edges:
        src = ed.get("source") or {}
        t = pf_layout.norm_edge_type(ed.get("type"))
        st = pf_layout.EDGE_STYLES[t]
        edge_rows.append({"id": ed["id"], "from": ed.get("from"), "to": ed.get("to"), "type": t,
                          "glyph": "%s head%s%s" % (st["head"], ", dash " + st["dash"] if st["dash"] else "",
                                                    ", badge " + st["badge"] if st["badge"] else ""),
                          "evidence": ed.get("evidence", "stated"), "feedback": ed["id"] in lay["feedback_edges"],
                          "source": {"file": src.get("file"), "locator": src.get("locator"), "quote": src.get("quote"),
                                     "basis": src.get("basis")},
                          "trace_status": ed.get("_verified"), "svg_id": "edge-" + ed["id"], "note": ed.get("note")})
    legend = [{"item": t, "meaning": pf_layout.EDGE_STYLES[t]["desc"]} for t in lay["legend_items"]["interactions"]]
    legend += [{"item": "node:" + t, "meaning": pf_layout.NODE_DESC.get(t, t)} for t in lay["legend_items"]["entities"]]
    data_map = []
    if enc.get("node_fill"):
        nf = enc["node_fill"]
        data_map.append({"channel": "node fill colour", "field": nf.get("field"), "scale": nf.get("scale", "diverging"),
                         "domain": nf.get("domain"), "legend_label": nf.get("label"), "data_source": nf.get("source"),
                         "n_nodes_encoded": sum(1 for e in ents if isinstance(e.get(nf.get("field")), (int, float))),
                         "n_values_checked_against_file": sum(1 for e in ents if e.get("_data_verified"))})
    if enc.get("edge_width"):
        data_map.append(dict(channel="edge width", **enc["edge_width"]))
    for p in lay.get("panels", []):
        data_map.append({"channel": "data panel (%s)" % p["type"], "title": p["title"], "data_source": p["data"],
                         "n_rows": p["n_rows"], "values_drawn": p["values"][:40]})
    checks = [{"check": "trace." + o.split(":")[0], "result": o} for o in ok]
    for code in sorted({i["check"] for i in issues}):
        group = [i for i in issues if i["check"] == code]
        checks.append({"check": code, "result": group[0]["level"], "count": len(group),
                       "items": [{"element": g["element"], "detail": g["detail"]} for g in group[:12]]})
    for a in arts:
        ins = a["inspection"]
        if a["format"] == "png":
            checks.append({"check": "export.png", "result": "pass" if not ins.get("blank") and ins.get("aspect_ok", True) else "fail",
                           "detail": {"px": [ins["width_px"], ins["height_px"]], "dpi_requested": a["dpi_requested"],
                                      "dpi_meta": ins.get("dpi_meta"), "ink_by_quadrant": ins.get("ink_fraction_by_quadrant"),
                                      "colour_samples_matching": "%d/%d" % (sum(1 for c in ins.get("colour_samples", []) if c["match"]), len(ins.get("colour_samples", []))),
                                      "renderer": a["renderer"]}})
        if a["format"] == "pdf":
            miss = ins.get("labels_missing_in_pdf_text")
            checks.append({"check": "export.pdf", "result": "pass" if miss == [] else ("warn" if miss is None else "fail"),
                           "detail": {"page_mm": ins.get("page_mm"), "fonts": ins.get("fonts"), "fonts_embedded": ins.get("fonts_embedded"),
                                      "labels_missing_in_text": miss, "renderer": a["renderer"]}})
        if a["format"] == "svg":
            checks.append({"check": "export.svg", "result": "pass" if not ins["entities_missing"] and not ins["edges_missing"] else "fail",
                           "detail": {"layers": ins["layers"], "live_text_elements": ins["text_elements"],
                                      "embedded_rasters": ins["raster_images_embedded"]}})
    if lay.get("label_font_pt_at_print") is not None:
        checks.append({"check": "export.font_size_at_print", "result": "pass" if lay["label_font_pt_at_print"] >= 5 else "warn",
                       "detail": {"print_width_mm": lay.get("print_width_mm"), "entity_label_pt": lay["label_font_pt_at_print"],
                                  "smallest_text_pt": lay.get("min_font_pt_at_print")}})
    checks.append({"check": "layout.overlap", "result": "pass" if not [w for w in lay["warnings"] if "overlap" in w] else "warn",
                   "detail": [w for w in lay["warnings"] if "overlap" in w][:10]})
    checks.append({"check": "edit.roundtrip", "result": edit.get("verdict"), "detail": edit})
    exc = list(spec.get("exceptions") or [])
    for a in log["attempts"]:
        exc.append({"type": "renderer_fallback", "detail": "%s failed: %s" % (a["renderer"], a["error"][:160]),
                    "handling": "next renderer in chain used"})
    for i in errors:
        exc.append({"type": "unresolved_" + i["check"], "detail": "%s: %s" % (i["element"], i["detail"]),
                    "handling": "left visible in compliance_checks; figure element kept/flagged"})
    if not exc:
        exc.append({"type": "none", "detail": "no unresolved exceptions"})
    edits = []
    for f in sorted(glob.glob(os.path.join(OUT, "*.edit_record.json"))):
        try:
            r = json.load(open(f))
            edits.append({"record": rel(f), "edited_svg": rel(r["edited_svg"]), "ops": [a["op"] for a in r["ops"]],
                          "statuses": [a["status"] for a in r["ops"]], "unexpected_changes": r.get("unexpected_changes"),
                          "untouched_elements": r.get("untouched_elements"),
                          "re_export": {"png": r["re_export"].get("png_renderer"), "pdf": r["re_export"].get("pdf_renderer")}})
        except Exception:  # noqa: BLE001
            pass
    if edits:
        checks.append({"check": "edit.requested_svg_edits", "result": "pass" if all(
            not e["unexpected_changes"] and all(s == "ok" for s in e["statuses"]) for e in edits) else "fail", "detail": edits})
    in_svgs = [p for p in glob.glob(os.path.join(INPUT, "**", "*.svg"), recursive=True)]
    if in_svgs and not edits:
        exc.append({"type": "edit_not_applied", "detail": "input SVG(s) %s present but no svgedit record in /app/output" % [
            os.path.relpath(p, INPUT) for p in in_svgs], "handling": "if the workorder asks to revise them, run pathfig.py svgedit"})
        status = "partial" if status == "complete" else status
    res = {k: None for k in contract}
    res.update({
        "case_id": case.get("case_id", spec.get("case_id", "unknown")),
        "status": status,
        "editable_source": {
            "svg": rel(svg_path), "spec": rel(os.path.join(OUT, os.path.basename(svg_path)[:-4] + ".spec.json")),
            "layers": next(a["inspection"]["layers"] for a in arts if a["format"] == "svg"),
            "id_scheme": "node-<entity id>, label-<entity id>, edge-<edge id>, comp-<compartment>, legend-*",
            "how_to_edit": ["Change a label: edit <text id='label-ID'> in the SVG (or the spec label) and run "
                            "`python3 scripts/pathfig.py export <svg>`; or rebuild from the spec with `build`.",
                            "Fonts are live text (font-family stack Arial/Helvetica/Liberation Sans/DejaVu Sans); "
                            "no outlines, no embedded rasters."],
            "generator": pf_layout.VERSION, "spec_sha256_12": spec.get("_spec_sha"),
            "sha256": next(a["inspection"]["sha256"] for a in arts if a["format"] == "svg")},
        "export_artifact": [{"format": a["format"], "path": rel(a["path"]), "renderer": a.get("renderer"),
                             "sha256": a["inspection"].get("sha256"), "bytes": a["inspection"].get("bytes"),
                             "px": [a["inspection"].get("width_px"), a["inspection"].get("height_px")] if a["format"] == "png" else None,
                             "page_mm": a["inspection"].get("page_mm"), "fonts": a["inspection"].get("fonts")}
                            for a in arts] + [{"physical_size": phys}],
        "content_map": {"figure_id": spec.get("figure_id"), "title": spec.get("title"),
                        "sources": [{"file": f, "chars": len(t)} for f, t in load_sources().items()],
                        "compartments": spec.get("compartments"), "entities": ent_rows, "edges": edge_rows,
                        "legend": legend, "data_mapping": data_map, "layout": {
                            "rule": "bands top->bottom = compartments in spec order; x = upstream->downstream rank; "
                                    "membrane nodes straddle the bilayer; feedback edges curved",
                            "feedback_edges": lay["feedback_edges"], "warnings": lay["warnings"]},
                        "decisions": spec.get("decisions"), "notes": spec.get("notes")},
        "compliance_checks": checks,
        "exceptions": exc,
        "change_record": [{"time": now(), "action": "built from spec", "spec_sha256_12": spec.get("_spec_sha"),
                           "generator": pf_layout.VERSION}] + [dict(action="source-preserving SVG edit", **e) for e in edits]
                         + list(spec.get("change_record") or []),
        "uncertainty": spec.get("uncertainty") or [e for e in exc if e.get("type") not in ("none", "renderer_fallback")][:10],
        "versions": {"generator": pf_layout.VERSION, "python": sys.version.split()[0], "renderers": {
            "png": log["png_renderer"], "pdf": log["pdf_renderer"]}},
    })
    return res


def cmd_svgedit(args):
    src, dst, opsf = args[0], args[1], args[2]
    ops = json.load(open(opsf))
    r = pf_export.svg_edit(src, dst, ops)
    base = dst[:-4]
    log = pf_export.export_all(dst, base + ".png", base + ".pdf", dpi=300)
    import xml.etree.ElementTree as ET
    root = ET.parse(src).getroot()
    parent = {c: p for p in root.iter() for c in p}
    expected = set()
    for a in r["applied"]:
        el = next((x for x in root.iter() if x.get("id") == a["op"].get("id")), None)
        while el is not None:
            if el.get("id"):
                expected.add(el.get("id"))
            el = parent.get(el)
    r["unexpected_changes"] = [c for c in r["changed_ids"] if c not in expected]
    rec = {"time": now(), "source_svg": src, "source_sha256": pf_export.sha(src), "edited_svg": dst,
           "edited_sha256": pf_export.sha(dst), "ops": r["applied"], "changed_ids": r["changed_ids"],
           "untouched_elements": r["unchanged_count"], "unexpected_changes": r["unexpected_changes"],
           "note": "changed_ids include the ancestors of each edited element by construction", "re_export": log}
    write_json(base + ".edit_record.json", rec)
    print(json.dumps({k: rec[k] for k in ("changed_ids", "untouched_elements", "unexpected_changes")}, ensure_ascii=False))
    print("edit record:", base + ".edit_record.json")
    print("ops:", [(a["op"]["id"], a["status"]) for a in r["applied"]], "png:", log["png_renderer"], "pdf:", log["pdf_renderer"])


def cmd_draft(args):
    import pf_draft
    names = [a for a in args if not a.startswith("--")]
    wo = {}
    for p in glob.glob(os.path.join(INPUT, "**", "*workorder*.json"), recursive=True):
        try:
            wo = json.load(open(p, encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    if not names:
        names = pf_draft.workorder_names(wo)
    if not names:
        print("no entity names: pass them, e.g. pathfig.py draft LGX RCX KNA ...")
        return
    ents, edges = pf_draft.draft(load_sources(), names, wo)
    spec = {"figure_id": wo.get("figure_id", "figure03") if isinstance(wo, dict) else "figure03",
            "title": (wo.get("title") if isinstance(wo, dict) else None) or "<title>", "species": "human",
            "compartments": [{"id": "extracellular", "label": "Extracellular space"},
                             {"id": "membrane", "label": "Plasma membrane", "kind": "membrane"},
                             {"id": "cytoplasm", "label": "Cytoplasm"}, {"id": "nucleus", "label": "Nucleus", "kind": "nucleus"}],
            "entities": ents, "edges": edges, "requirements": {"required_entities": names},
            "export": {"formats": ["svg", "png", "pdf"], "dpi": 300, "width_mm": 180}}
    out = os.path.join(WORK, "draft_spec.json")
    write_json(out, spec)
    print("draft: %d entities, %d candidate edges -> %s (keyword heuristic: VERIFY each against its quote)" % (
        len(ents), len(edges), out))
    for e in ents:
        q = (e["source"].get("quote") or e["source"].get("locator"))[:90]
        print("E %-14s %-14s %-12s | %s" % (e["id"][:14], e["type"], e["compartment"], q))
    for e in edges:
        print("X %-5s %s -%s-> %s%s | %s" % (e["id"], e["from"], e["type"], e["to"],
              " (proposed)" if e.get("evidence") else "", e["_draft"][:70]))


def cmd_svgids(args):
    import xml.etree.ElementTree as ET
    root = ET.parse(args[0]).getroot()
    parent = {c: p for p in root.iter() for c in p}
    n = 0
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        txt = "".join(el.itertext()).strip() if tag == "text" else ""
        pid = parent.get(el).get("id") if parent.get(el) is not None else None
        if el.get("id") or tag == "text":
            n += 1
            if n <= 150:
                attrs = " ".join("%s=%s" % (k, el.get(k)) for k in ("x", "y", "x1", "y1", "x2", "y2", "points", "fill", "stroke", "transform") if el.get(k))
                print("%-28s %-8s parent=%-18s %s %s" % (el.get("id") or "(no id)", tag, pid, ("text=%r" % txt) if txt else "", attrs[:90]))
    print("%d elements listed; elements without id can be targeted through their parent id (append/remove the parent's child)" % n)


def cmd_export(args):
    svg = args[0]
    base = svg[:-4]
    arts, log = export_and_inspect(svg, base, 300, [], [], [])
    for a in arts:
        print(a["format"], a["path"], a.get("renderer"), {k: v for k, v in a["inspection"].items() if k in ("width_px", "height_px", "page_mm", "fonts", "layers")})


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    {"init": cmd_init, "find": cmd_find, "check": cmd_check, "build": cmd_build, "svgedit": cmd_svgedit, "svgids": cmd_svgids, "draft": cmd_draft,
     "export": cmd_export}[cmd](args)


if __name__ == "__main__":
    main()
