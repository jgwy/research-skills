#!/usr/bin/env python3
"""sci-figure-forge: source-bound editable scientific schematics.

  figtool.py init                 ingest /input, write digests + an early contract-complete result.json
  figtool.py find TERM [TERM...]  search the ingested source units (ids + text)
  figtool.py build                spec -> verified model -> layered SVG (v1, and v2 if ## edits) -> PDF/PNG(/TIFF/EPS)
                                  -> checks -> content_map.csv, edit_record.json, figure_report.md, result.json
  figtool.py svgedit IN.svg OPS   source-preserving edit of an existing SVG (text/attribute/delete ops) + diff record

Standard library only for the core; PyMuPDF / PIL / poppler / ghostscript are used when present and every fallback
is logged. Paths: input /input, work /app/work/fig, output /app/output (override with FIG_INPUT/FIG_WORK/FIG_OUT).
"""
import copy
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import zipfile

sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave caches next to the scripts
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import figrender as R  # noqa: E402
import figexport as X  # noqa: E402

INP = os.environ.get("FIG_INPUT", "/input")
WORK = os.environ.get("FIG_WORK", "/app/work/fig")
OUT = os.environ.get("FIG_OUT", "/app/output")
SPEC = os.environ.get("FIG_SPEC", "/app/work/figure.spec.md")
VERSION = "1.3.0"
T0 = time.time()

DEFAULT_CONTRACT = ["case_id", "status", "editable_source", "export_artifact", "content_map", "compliance_checks",
                    "exceptions"]

# ----------------------------------------------------------------------------------------------- text utils
GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "κ": "kappa", "λ": "lambda",
         "μ": "mu", "µ": "mu", "σ": "sigma", "τ": "tau", "ω": "omega", "θ": "theta", "ζ": "zeta", "η": "eta",
         "Δ": "delta", "Γ": "gamma", "Ω": "omega", "Σ": "sigma", "Φ": "phi", "φ": "phi", "π": "pi", "ρ": "rho"}


def norm(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = "".join(GREEK.get(c, c) for c in s)
    s = s.replace("\u00ad", "")
    s = re.sub(r"[‐‑‒–—−]", "-", s)
    s = re.sub(r"[“”„″]", '"', s)
    s = re.sub(r"[‘’′]", "'", s)
    s = re.sub(r"(\w)-\s+(\w)", r"\1\2", s)  # line-end hyphenation
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def squash(s):
    return re.sub(r"[^0-9a-z]+", "", norm(s))


def jdump(obj, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def jload(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def sh(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except Exception as ex:
        return 127, str(ex)


# ----------------------------------------------------------------------------------------------- ingest

def load_case():
    path = os.path.join(INP, "case.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except Exception as ex:
        return {}, f"input_error: cannot read {path}: {ex}"


def contract_keys(case):
    oc = case.get("output_contract")
    keys = []
    if isinstance(oc, list):
        keys = [k if isinstance(k, str) else (k.get("name") or k.get("field") or "") for k in oc]
    elif isinstance(oc, dict):
        keys = list(oc.get("fields", oc.keys())) if isinstance(oc.get("fields", None), list) else list(oc.keys())
    elif isinstance(oc, str):
        keys = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", oc)
    keys = [k for k in keys if k]
    if not keys:
        keys = list(DEFAULT_CONTRACT)
    if "case_id" not in keys:
        keys.insert(0, "case_id")
    return keys


def pdf_units(path, prefix):
    units = []
    fz = X._fitz()
    if fz:
        try:
            d = fz.open(path)
            for pno, page in enumerate(d, 1):
                n = 0
                for b in page.get_text("blocks"):
                    if len(b) > 6 and b[6] != 0:
                        continue
                    t = re.sub(r"-\n(?=[a-z])", "", b[4])
                    t = re.sub(r"\s+", " ", t).strip()
                    if len(t) < 3:
                        continue
                    n += 1
                    units.append({"id": f"{prefix}p{pno}.{n}", "text": t, "file": path, "page": pno})
            return units, "PyMuPDF blocks"
        except Exception as ex:
            err = str(ex)
    else:
        err = "PyMuPDF missing"
    rc, txt = sh(["pdftotext", "-layout", path, "-"])
    if rc == 0 and txt.strip():
        for pno, ptxt in enumerate(txt.split("\f"), 1):
            for n, para in enumerate([p for p in re.split(r"\n\s*\n", ptxt) if p.strip()], 1):
                units.append({"id": f"{prefix}p{pno}.{n}", "text": re.sub(r"\s+", " ", para).strip(), "file": path,
                              "page": pno})
        return units, f"pdftotext ({err})"
    # scanned PDF: OCR the first pages within a time cap
    if shutil.which("pdftoppm") and shutil.which("tesseract"):
        tmp = os.path.join(WORK, "ocr")
        os.makedirs(tmp, exist_ok=True)
        sh(["pdftoppm", "-r", "150", "-l", "12", "-png", path, os.path.join(tmp, "pg")], timeout=40)
        for img in sorted(glob.glob(os.path.join(tmp, "pg*.png"))):
            if time.time() - T0 > 45:
                break
            pno = int(re.findall(r"(\d+)\.png$", img)[0])
            txt = ocr_image(img)
            for n, para in enumerate([x for x in re.split(r"\n\s*\n", txt) if x.strip()], 1):
                units.append({"id": f"{prefix}p{pno}.ocr{n}", "text": re.sub(r"\s+", " ", para).strip(), "file": path, "page": pno})
        if units:
            return units, "OCR (scanned PDF; check glyphs)"
    return units, f"no PDF text ({err}); OCR unavailable"


def ocr_image(path):
    if not shutil.which("tesseract"):
        return ""
    rc, txt = sh(["tesseract", path, "-", "--psm", "3"], timeout=40)
    return txt if rc == 0 else ""


def flatten_json(obj, base=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += flatten_json(v, f"{base}.{k}" if base else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += flatten_json(v, f"{base}[{i}]")
    elif obj is not None and str(obj).strip():
        out.append((base, str(obj)))
    return out


def ingest():
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    case, err = load_case()
    files = sorted(p for p in glob.glob(os.path.join(INP, "**", "*"), recursive=True) if os.path.isfile(p))
    units, notes, workorders, data_files, svgs, images = [], [], [], [], [], []
    pdf_k = 0
    for p in files:
        rel = os.path.relpath(p, INP)
        low = p.lower()
        base = os.path.basename(low)
        if base in ("task.md",) or rel == "case.json":
            if rel == "case.json":
                for k, v in flatten_json(case):
                    if len(v) > 20 and k not in ("output_contract",):
                        units.append({"id": f"case:{k}", "text": v, "file": rel})
            continue
        try:
            if low.endswith(".pdf"):
                pdf_k += 1
                pre = "" if pdf_k == 1 else f"S{pdf_k}-"
                u, how = pdf_units(p, pre)
                units += u
                notes.append(f"{rel}: {len(u)} units via {how} (ids {pre}p<page>.<n>)")
            elif low.endswith(".json"):
                obj = jload(p)
                if obj is None:
                    notes.append(f"{rel}: invalid JSON")
                    continue
                tag = "wo" if ("workorder" in low or "work_order" in low or "figure" in base) else os.path.splitext(base)[0]
                if tag == "wo":
                    workorders.append(rel)
                for k, v in flatten_json(obj):
                    units.append({"id": f"{tag}:{k}", "text": v, "file": rel})
                notes.append(f"{rel}: JSON, {len(flatten_json(obj))} leaf values (ids {tag}:<path>)")
            elif low.endswith((".csv", ".tsv")):
                with open(p, encoding="utf-8-sig", errors="replace") as f:
                    rows = list(csv.reader(f, delimiter="\t" if low.endswith(".tsv") else ","))
                data_files.append(rel)
                stem = os.path.splitext(os.path.basename(p))[0]
                if rows:
                    units.append({"id": f"{stem}:header", "text": " | ".join(rows[0]), "file": rel})
                for i, r in enumerate(rows[1:], 1):
                    units.append({"id": f"{stem}:r{i}", "text": " | ".join(r), "file": rel})
                notes.append(f"{rel}: table {len(rows) - 1} rows x {len(rows[0]) if rows else 0} cols (ids {stem}:r<n>)")
            elif low.endswith(".svg"):
                svgs.append(rel)
                txt = open(p, encoding="utf-8", errors="replace").read()
                stem = os.path.splitext(os.path.basename(p))[0]
                for i, t in enumerate(re.findall(r"<text[^>]*>(.*?)</text>", txt, flags=re.S), 1):
                    t = re.sub(r"<[^>]+>", " ", t)
                    t = re.sub(r"\s+", " ", t).strip()
                    if t:
                        units.append({"id": f"{stem}:t{i}", "text": t, "file": rel})
                notes.append(f"{rel}: existing SVG ({txt.count('<text')} text elements) -> edit it with svgedit to preserve the source")
            elif low.endswith((".txt", ".md", ".tex", ".html", ".xml")):
                txt = open(p, encoding="utf-8", errors="replace").read()
                stem = os.path.splitext(os.path.basename(p))[0]
                for i, para in enumerate([x for x in re.split(r"\n\s*\n", txt) if x.strip()], 1):
                    units.append({"id": f"{stem}:s{i}", "text": re.sub(r"\s+", " ", para).strip(), "file": rel})
                notes.append(f"{rel}: text ({stem}:s<n>)")
            elif low.endswith(".docx"):
                with zipfile.ZipFile(p) as z:
                    xml = z.read("word/document.xml").decode("utf-8", "replace")
                paras = [re.sub(r"<[^>]+>", "", x) for x in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)]
                stem = os.path.splitext(os.path.basename(p))[0]
                k = 0
                for para in paras:
                    if para.strip():
                        k += 1
                        units.append({"id": f"{stem}:s{k}", "text": para.strip(), "file": rel})
                notes.append(f"{rel}: docx {k} paragraphs")
            elif low.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")):
                images.append(rel)
                if time.time() - T0 < 30:
                    txt = ocr_image(p)
                    stem = os.path.splitext(os.path.basename(p))[0]
                    for i, para in enumerate([x for x in re.split(r"\n\s*\n", txt) if x.strip()], 1):
                        units.append({"id": f"{stem}-ocr:{i}", "text": re.sub(r"\s+", " ", para).strip(), "file": rel})
                    notes.append(f"{rel}: image, OCR {'ok' if txt.strip() else 'empty/unavailable'} (ids {stem}-ocr:<n>); the model cannot view images")
            else:
                notes.append(f"{rel}: not ingested (unknown type)")
        except Exception as ex:
            notes.append(f"{rel}: ingest error {ex}")
    meta = {"case_id": case.get("case_id") or case.get("id") or "unknown", "contract": contract_keys(case),
            "case_error": err, "files": [os.path.relpath(p, INP) for p in files], "notes": notes,
            "workorders": workorders, "data_files": data_files, "svgs": svgs, "images": images}
    jdump(units, os.path.join(WORK, "units.json"))
    jdump(meta, os.path.join(WORK, "meta.json"))
    return case, meta, units


def target_figure(case, meta):
    txt = json.dumps(case, ensure_ascii=False)
    for w in meta["workorders"]:
        try:
            txt += open(os.path.join(INP, w), encoding="utf-8").read()
        except Exception:
            pass
    m = re.search(r"fig(?:ure)?[\s_\-.]*0*(\d+)", txt, flags=re.I)
    return int(m.group(1)) if m else None


def write_digests(units, fig_no):
    for f in glob.glob(os.path.join(WORK, "digest_*.md")):
        os.remove(f)
    chunks, cur = [], ""
    for u in units:
        line = f"[{u['id']}] {u['text']}\n"
        if len(cur) + len(line) > 6500 and cur:
            chunks.append(cur)
            cur = ""
        cur += line if len(line) < 6500 else line[:6400] + " ...[cut; use find]\n"
    if cur:
        chunks.append(cur)
    for i, c in enumerate(chunks, 1):
        open(os.path.join(WORK, f"digest_{i:02d}.md"), "w", encoding="utf-8").write(c)
    # focus: captions + paragraphs that cite the target figure + workorder
    focus = []
    if fig_no:
        pat = re.compile(rf"\bfig(?:ure)?s?\.?\s*{fig_no}(?![0-9])", re.I)
        cap = re.compile(rf"^\s*(fig(?:ure)?\.?\s*{fig_no}(?![0-9]))", re.I)
        caps = [u for u in units if cap.search(u["text"])]
        cites = [u for u in units if pat.search(u["text"]) and u not in caps]
        if caps:
            focus.append(f"## Caption(s) of Figure {fig_no}")
            focus += [f"[{u['id']}] {u['text']}" for u in caps]
            pages = {(u.get("file"), u.get("page")) for u in caps if u.get("page")}
            fig_words = [u for u in units if (u.get("file"), u.get("page")) in pages and len(u["text"]) < 60 and u not in caps]
            if fig_words:
                focus.append(f"## Short text blocks on the caption page(s) (likely in-figure labels; verify)")
                focus.append(" | ".join(f"[{u['id']}] {u['text']}" for u in fig_words[:120]))
        focus.append(f"## Paragraphs citing Figure {fig_no}")
        focus += [f"[{u['id']}] {u['text']}" for u in cites]
    wo = [u for u in units if u["id"].startswith(("wo:", "case:"))]
    if wo:
        focus.insert(0, "## Workorder / case fields\n" + "\n".join(f"[{u['id']}] {u['text']}" for u in wo))
    text = "\n".join(focus)
    open(os.path.join(WORK, "focus.md"), "w", encoding="utf-8").write(text[:24000])
    return len(chunks), len(text)


def cmd_init():
    case, meta, units = ingest()
    fig_no = target_figure(case, meta)
    nd, nf = write_digests(units, fig_no)
    meta["target_figure"] = fig_no
    meta["digests"] = nd
    jdump(meta, os.path.join(WORK, "meta.json"))
    # early contract-complete result
    write_result(case, meta, None, early=True)
    print(f"case_id={meta['case_id']} contract={meta['contract']}")
    if meta["case_error"]:
        print("INPUT_ERROR", meta["case_error"])
    instr = {k: v for k, v in case.items() if k not in ("output_contract",)}
    s = json.dumps(instr, ensure_ascii=False)
    print("case fields:", s[:1500] + (" ...[truncated: read /input/case.json]" if len(s) > 1500 else ""))
    for w in meta["workorders"]:
        t = open(os.path.join(INP, w), encoding="utf-8").read()
        print(f"--- workorder {w} ({len(t)} chars) ---")
        print(t[:1800] + ("\n...[truncated: read the file]" if len(t) > 1800 else ""))
    print("files:")
    for n in meta["notes"]:
        print("  ", n)
    print(f"target figure: {fig_no}; {WORK}/focus.md ({nf} chars); {len(units)} units in {nd} digest files: "
          + " ".join(f"{WORK}/digest_{i:02d}.md" for i in range(1, nd + 1)))
    if meta["svgs"]:
        print("EXISTING SVG present: if the task is to edit it, use `figtool.py svgedit` (source-preserving) in addition to / instead of redrawing.")
    print("early result.json written (status=partial). Next: read focus.md (+ digests you need), write the spec, build.")


def cmd_find(terms):
    units = jload(os.path.join(WORK, "units.json"), [])
    out = 0
    for t in terms:
        nt = norm(t)
        hits = [u for u in units if nt in norm(u["text"])]
        print(f"== {t}: {len(hits)} hits")
        for u in hits[:8]:
            txt = u["text"]
            i = norm(txt).find(nt)
            s = txt[max(0, i - 120): i + 220] if i >= 0 else txt[:300]
            print(f"[{u['id']}] ...{s}...")
            out += 1
        if len(hits) > 8:
            print("   (more:", ", ".join(u["id"] for u in hits[8:30]), ")")


# ----------------------------------------------------------------------------------------------- spec

EV = re.compile(r'@([A-Za-z0-9_.:\-\[\]/]+(?:,[A-Za-z0-9_.:\-\[\]/]+)*)\s*(?:["“]([^"”]*)["”])?')


def parse_fields(line):
    parts = [p.strip() for p in line.split(" | ")]
    if len(parts) == 1:
        parts = [p.strip() for p in line.split("|")]
    kv, ev, free = {}, [], []
    for p in parts:
        m = EV.search(p)
        if m and p.lstrip().startswith("@"):
            ev.append((m.group(1), m.group(2)))
            continue
        km = re.match(r"^([a-z_]+)\s*=\s*(.*)$", p) or re.match(
            r"^(type|group|cat|category|key|pos|label|basis|note|color|new|reason|parent|kind|order)\s*:\s*(.*)$", p)
        if km:
            kv[km.group(1)] = km.group(2).strip()
        else:
            free.append(p)
    return free, kv, ev


def parse_spec(text):
    hdr, sec = {}, {}
    cur = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith(("<!--", "```")):
            continue
        m = re.match(r"^##\s+(\w[\w\- ]*)", line)
        if m:
            cur = m.group(1).strip().lower().replace(" ", "_")
            sec.setdefault(cur, [])
            continue
        if cur is None:
            km = re.match(r"^([A-Za-z_]+)\s*:\s*(.*)$", line)
            if km:
                hdr[km.group(1).lower()] = km.group(2).strip()
            continue
        ln = line.strip()
        if cur in ("gaps", "confirm", "notes", "requirements"):
            ln = ln.lstrip("-*").strip()
        elif re.match(r"^[-*]\s+", ln):
            ln = re.sub(r"^[-*]\s+", "", ln)
        if ln.startswith("```"):
            continue
        sec[cur].append(ln)
    return hdr, sec


def build_model(hdr, sec, issues):
    model = {"title": hdr.get("title", ""), "groups": [], "entities": [], "relations": [], "edits": [],
             "gaps": [], "confirm": [], "requirements": [], "notes": []}
    for line in sec.get("groups", []):
        free, kv, ev = parse_fields(line)
        if len(free) < 2:
            issues.append(("FAIL", "spec", f"group line needs 'ID | label': {line}"))
            continue
        model["groups"].append({"id": free[0], "label": free[1], "parent": (kv.get("parent") or "").strip("- ") or None,
                                "panel": kv.get("panel"),
                                "kind": kv.get("kind", ""), "order": int(kv["order"]) if kv.get("order", "").isdigit() else 999,
                                "evidence": ev})
    for line in sec.get("entities", []):
        free, kv, ev = parse_fields(line)
        if len(free) < 2:
            issues.append(("FAIL", "spec", f"entity line needs 'ID | label': {line}"))
            continue
        pos = None
        if kv.get("pos"):
            try:
                a, b = kv["pos"].split(",")
                pos = (int(a), int(b))
            except ValueError:
                issues.append(("WARN", "spec", f"bad pos= in {line}"))
        model["entities"].append({"id": free[0], "label": free[1], "type": kv.get("type", "other"),
                                  "group": kv.get("group") or None, "pos": pos, "category": kv.get("cat") or kv.get("category"),
                                  "color": kv.get("color"), "note": kv.get("note", ""), "basis": kv.get("basis", ""),
                                  "mod": kv.get("mod") or kv.get("badge"),
                                  "evidence": ev, "data_key": kv.get("key")})
    for i, line in enumerate(sec.get("relations", []), 1):
        free, kv, ev = parse_fields(line)
        rid, edge, typ = None, None, None
        for f in free:
            m = re.match(r"^(\S+)\s*(->|-\||--|<->|=>)\s*(\S+)$", f)
            if m:
                edge = m
            elif rid is None and re.match(r"^R\w*$", f) and not edge:
                rid = f
            elif typ is None and edge:
                typ = f
        if not edge:
            issues.append(("FAIL", "spec", f"relation needs 'A -> B': {line}"))
            continue
        arrow = edge.group(2)
        t = R.canon_rel(typ or kv.get("type") or {"->": "activates", "-|": "inhibits", "--": "binds", "<->": "binds",
                                                  "=>": "converts"}[arrow])
        if arrow == "-|" and t not in ("inhibits", "inhibits_indirect"):
            issues.append(("FAIL", "relation-grammar", f"{rid or i}: arrow '-|' but type '{t}'; pick one"))
        model["relations"].append({"id": rid or f"R{i}", "src": edge.group(1), "dst": edge.group(3), "type": t,
                                   "label": kv.get("label", ""), "basis": kv.get("basis", ""), "evidence": ev,
                                   "note": kv.get("note", "")})
    for line in sec.get("edits", []):
        free, kv, ev = parse_fields(line)
        model["edits"].append({"free": free, "kv": kv, "evidence": ev, "raw": line})
    for k in ("gaps", "confirm", "requirements", "notes"):
        model[k] = [x for x in sec.get(k, []) if x]
    return model


# ----------------------------------------------------------------------------------------------- verification

NEG = re.compile(r"\b(inhibit\w*|suppress\w*|repress\w*|block\w*|decreas\w*|reduc\w*|attenuat\w*|downregulat\w*|"
                 r"down-regulat\w*|impair\w*|abolish\w*|abrogat\w*|antagoni\w*|silenc\w*|degrad\w*|prevent\w*|lower\w*|loss)\b")
POS = re.compile(r"\b(activat\w*|induc\w*|promot\w*|increas\w*|enhanc\w*|stimulat\w*|upregulat\w*|up-regulat\w*|"
                 r"trigger\w*|phosphorylat\w*|recruit\w*|elevat\w*|drive\w*|potentiat\w*)\b")


def verify_ev(item, umap, allnorm, issues, kind):
    """Check every @ID "quote" of an element; re-anchor when the quote sits in another unit."""
    res = []
    if not item.get("evidence"):
        basis = item.get("basis") or ""
        if kind in ("entity", "relation") and basis not in ("I", "inferred", "layout"):
            issues.append(("WARN", "traceability", f"{kind} {item['id']} '{item.get('label', '')}' has no @source"))
        return [{"source_id": "", "quote": "", "verified": "no-source", "basis": basis or "unsourced"}]
    for ids, q in item["evidence"]:
        idl = [i.strip() for i in ids.split(",") if i.strip()]
        known = [i for i in idl if i in umap]
        unknown = [i for i in idl if i not in umap]
        if unknown:
            # tolerate p3.2 written as P3.2 or without prefix
            for u in list(unknown):
                alt = [k for k in umap if k.lower() == u.lower() or k.endswith(":" + u)]
                if alt:
                    known.append(alt[0])
                    unknown.remove(u)
        st = "id-only"
        if q:
            frags = [norm(f) for f in re.split(r"\.\.\.|…", q) if norm(f)]
            def found_in(t):
                t = norm(t)
                pos = 0
                for f in frags:
                    k = t.find(f, pos)
                    if k < 0:
                        return False
                    pos = k + len(f)
                return True
            if any(found_in(umap[i]) for i in known):
                st = "verbatim"
            else:
                hit = [k for k, t in umap.items() if found_in(t)]
                if hit:
                    st = "re-anchored"
                    issues.append(("WARN", "traceability", f"{kind} {item['id']}: quote found in {hit[0]}, not in {','.join(idl)} (re-anchored)"))
                    known = [hit[0]]
                else:
                    st = "NOT-FOUND"
                    issues.append(("FAIL", "traceability", f"{kind} {item['id']}: quote not in source: \"{q[:80]}\" (copy exact words, or drop the quote and mark basis=I)"))
        if unknown and not known:
            issues.append(("FAIL", "traceability", f"{kind} {item['id']}: unknown source id(s) {','.join(unknown)} (see digests for valid ids)"))
            st = "BAD-ID" if st != "re-anchored" else st
        res.append({"source_id": ",".join(known or idl), "quote": q or "", "verified": st,
                    "basis": item.get("basis") or ("fact" if st in ("verbatim", "re-anchored") else "summary")})
    return res


TOKEN = re.compile(r"[A-Za-z0-9α-ωΑ-Ωµ][A-Za-z0-9α-ωΑ-Ωµ\-+/.]*")


allnorm_g = [""]


def check_label(item, ev, umap, allsq, issues, kind):
    label = item.get("label", "")
    cited = " ".join(umap.get(s, "") for e in ev for s in e["source_id"].split(",") if s)
    for tok in TOKEN.findall(label):
        tok = tok.rstrip(".-/")
        sci = bool(re.search(r"\d", tok)) or len(re.findall(r"[A-Z]", tok)) >= 2 or re.search(r"[α-ωΑ-Ωµ]", tok)
        if not sci or len(tok) < 2:
            continue
        nt = norm(tok)
        if not nt:
            continue
        pat = re.compile(r"(?<![0-9a-z])" + re.escape(nt) + r"(?![0-9a-z])")
        if pat.search(norm(cited)):
            continue
        if pat.search(allnorm_g[0]):
            if re.search(r"\d", tok) and cited.strip():
                issues.append(("WARN", "label-source", f"{kind} {item['id']}: '{tok}' occurs in the source but not in the cited unit"))
            continue
        lvl = "FAIL" if re.search(r"\d", tok) else "WARN"
        issues.append((lvl, "label-source", f"{kind} {item['id']}: token '{tok}' in label '{label}' not found anywhere in the source (invented name/number/unit?)"))


def check_relation_sign(r, ents, issues):
    qs = " ".join(e["quote"] for e in r.get("ev", []) if e.get("quote"))
    if not qs:
        return
    q = norm(qs)
    neg, pos = bool(NEG.search(q)), bool(POS.search(q))
    if r["type"] in ("activates", "activates_indirect", "converts", "causes") and neg and not pos:
        issues.append(("WARN", "relation-sign", f"{r['id']}: drawn as {r['type']} but its quote reads as negative ('{NEG.search(q).group(0)}'); confirm sign"))
    if r["type"] in ("inhibits", "inhibits_indirect") and pos and not neg:
        issues.append(("WARN", "relation-sign", f"{r['id']}: drawn as {r['type']} but its quote reads as positive ('{POS.search(q).group(0)}'); confirm sign"))
    # loss-of-function wording inverts the sign of the stated change
    lof = re.search(r"\b(knock\w*|loss of|lack\w*|deplet\w*|delet\w*|mutant\w*|silenc\w*|rnai|null|ablat\w*)\b", q)
    if lof and neg and not pos and r["type"] in ("inhibits", "inhibits_indirect"):
        issues.append(("WARN", "relation-sign", f"{r['id']}: quote is a loss-of-function result ('{lof.group(0)}' ... '{NEG.search(q).group(0)}'): losing the source LOWERS the target, so the source PROMOTES it; use activates / activates_indirect"))
    if lof and pos and not neg and r["type"] in ("activates", "activates_indirect"):
        issues.append(("WARN", "relation-sign", f"{r['id']}: quote is a loss-of-function result ('{lof.group(0)}' ... '{POS.search(q).group(0)}'): losing the source RAISES the target, so the source REPRESSES it; use inhibits / inhibits_indirect"))
    a, b = ents.get(r["src"]), ents.get(r["dst"])
    if a and b and r["type"] not in ("binds", "associated_with"):
        ia, ib = q.find(norm(a["label"])), q.find(norm(b["label"]))
        if ia >= 0 and ib >= 0 and ib < ia and " by " not in q[ib:ia] and "by " not in q[ib:ia]:
            issues.append(("WARN", "relation-direction", f"{r['id']}: quote names {b['label']} before {a['label']} without 'by'; confirm direction {a['label']} -> {b['label']}"))


# ----------------------------------------------------------------------------------------------- data mapping

def read_csv_any(path):
    p = path if os.path.isabs(path) else os.path.join(INP, path)
    if not os.path.exists(p) and path.startswith("/input/"):  # rebuild outside the sandbox
        p = os.path.join(INP, path[len("/input/"):])
    with open(p, encoding="utf-8-sig", errors="replace") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = "\t" if sample.count("\t") > sample.count(",") else ","
        return list(csv.DictReader(f, delimiter=delim)), p


def apply_data(model, sec, issues, cmap_out):
    lines = sec.get("data", [])
    if not lines:
        return None
    cfg = {}
    for l in lines:
        m = re.match(r"^([a-z_]+)\s*:\s*(.*)$", l)
        if m:
            cfg[m.group(1)] = m.group(2).strip()
    if not cfg.get("file"):
        issues.append(("FAIL", "data-mapping", "## data needs file:"))
        return None
    try:
        rows, path = read_csv_any(cfg["file"])
    except Exception as ex:
        issues.append(("FAIL", "data-mapping", f"cannot read {cfg['file']}: {ex}"))
        return None
    key, col = cfg.get("key"), cfg.get("color_by")
    if not rows or key not in rows[0] or col not in rows[0]:
        issues.append(("FAIL", "data-mapping", f"columns key={key} / color_by={col} not in {list(rows[0].keys()) if rows else []}"))
        return None
    by = {squash(r[key]): r for r in rows}

    def fnum(v):
        try:
            return float(str(v).strip())
        except ValueError:
            return None
    vals = [fnum(r[col]) for r in rows]
    if rows and all(v is not None for v in vals):  # numeric column -> continuous diverging colour map
        vmin, vmax = min(vals), max(vals)
        center = float(cfg.get("center", 0))  # 0 = no change for fold changes / differences
        m = max(abs(vmin - center), abs(vmax - center)) or 1.0
        seq = 1 if vmin >= center else (-1 if vmax <= center else 0)  # one-signed data: sequential half of the scale
        mapped, unmapped_rows = [], []
        for e in model["entities"]:
            r = by.get(squash(e.get("data_key") or e["label"]))
            if r and not e.get("removed"):
                e["value"] = fnum(r[col])
                e["data_row"] = {k: r[k] for k in r}
                if cfg.get("badge", "").lower() in ("value", "yes") and not e.get("mod"):
                    e["mod"] = f"{e['value']:g}"
                mapped.append(e["id"])
        labels = {squash(e.get("data_key") or e["label"]) for e in model["entities"]}
        unmapped_rows = [r[key] for r in rows if squash(r[key]) not in labels]
        if unmapped_rows:
            issues.append(("WARN", "data-mapping", f"{len(unmapped_rows)} data rows match no entity label: {unmapped_rows[:8]}"))
        if not mapped:
            issues.append(("FAIL", "data-mapping", f"no entity matches a '{key}' value of {cfg['file']}; set key=<value> on the entities"))
        model["continuous"] = {"col": col, "vmin": vmin, "vmax": vmax, "center": round(center, 6), "m": round(m, 6), "seq": seq,
                               "title": cfg.get("title")}
        cmap_out.update({"file": os.path.relpath(path, INP) if path.startswith(INP) else path, "key": key, "color_by": col,
                         "mode": "continuous diverging (RdBu), symmetric around center", "range_in_data": [vmin, vmax],
                         "legend_range": [round(center - m, 6), round(center + m, 6)], "center": center,
                         "entities_mapped": {e["id"]: e["value"] for e in model["entities"] if e.get("value") is not None},
                         "rows_unmapped": unmapped_rows, "legend_title": cfg.get("title"), "colors": {}})
        return cfg
    cats = []
    if cfg.get("order"):
        cats = [c.strip() for c in cfg["order"].split(",") if c.strip()]
    for r in rows:
        if r[col] not in cats:
            if cfg.get("order"):
                issues.append(("FAIL", "data-mapping", f"category '{r[col]}' in data but not in order:"))
            cats.append(r[col])
    pal = {}
    if cfg.get("palette"):
        for kv in cfg["palette"].split(","):
            if "=" in kv:
                a, b = kv.split("=", 1)
                pal[a.strip()] = b.strip()
    colors = {}
    for i, c in enumerate(cats):
        colors[c] = pal.get(c) or R.OKABE[i % len(R.OKABE)]
        if c not in pal and pal:
            issues.append(("FAIL", "data-mapping", f"palette: lacks category '{c}'"))
    mapped, unmapped_rows = [], []
    for e in model["entities"]:
        r = by.get(squash(e.get("data_key") or e["label"]))
        if r:
            if e.get("category") and e["category"] != r[col]:
                issues.append(("FAIL", "data-mapping", f"entity {e['id']} cat={e['category']} but data says {r[col]}; data wins"))
            e["category"] = r[col]
            e["data_row"] = {k: r[k] for k in r}
            mapped.append(e["id"])
    labels = {squash(e.get("data_key") or e["label"]) for e in model["entities"]}
    for r in rows:
        if squash(r[key]) not in labels:
            unmapped_rows.append(r[key])
    used = [c for c in cats if any(e.get("category") == c for e in model["entities"])]
    for c in cats:
        if c not in used:
            issues.append(("WARN", "data-mapping", f"category '{c}' exists in data but no drawn entity has it (legend lists only drawn categories)"))
    model["category_colors"] = {c: colors[c] for c in used}
    if unmapped_rows:
        issues.append(("WARN", "data-mapping", f"{len(unmapped_rows)} data rows match no entity label: {unmapped_rows[:8]}"))
    cmap_out.update({"file": os.path.relpath(path, INP) if path.startswith(INP) else path, "key": key, "color_by": col,
                     "categories_in_data": cats, "categories_in_legend": used, "colors": model["category_colors"],
                     "entities_mapped": mapped, "rows_unmapped": unmapped_rows, "legend_title": cfg.get("title")})
    return cfg


def chart_from_spec(model, sec, issues, fs, lw, panel):
    lines = sec.get("chart", [])
    if not lines:
        return None
    cfg = {}
    for l in lines:
        m = re.match(r"^([a-z_]+)\s*:\s*(.*)$", l)
        if m:
            cfg[m.group(1)] = m.group(2).strip()
    try:
        rows, path = read_csv_any(cfg.get("file", ""))
    except Exception as ex:
        issues.append(("FAIL", "chart", f"cannot read chart data {cfg.get('file')}: {ex}"))
        return None
    for k in ("x", "y"):
        if not rows or cfg.get(k) not in rows[0]:
            issues.append(("FAIL", "chart", f"chart {k}= column '{cfg.get(k)}' not in {list(rows[0].keys()) if rows else []}"))
            return None
    if not cfg.get("ylabel"):
        issues.append(("WARN", "chart", "chart has no ylabel (quantity + unit)"))
    elif not re.search(r"\(.+\)|\[.+\]|fold|ratio|%|count|number|index|score", cfg["ylabel"], re.I):
        issues.append(("WARN", "chart", f"ylabel '{cfg['ylabel']}' shows no unit; add '(unit)' or state it is unitless"))
    draw, meta = R.chart_builder(rows, cfg, fs, lw, panel)
    model["chart_svg"] = draw
    meta["file"] = os.path.relpath(path, INP) if path.startswith(INP) else path
    meta.update({k: cfg.get(k) for k in ("x", "y", "group", "error", "ylabel", "kind")})
    return meta


# ----------------------------------------------------------------------------------------------- geometry checks

def geometry_checks(model, cfg, issues):
    ents = [e for e in model["entities"] if not e.get("removed")]
    W, H = model["canvas"]["width_pt"], model["canvas"]["height_pt"]
    ov = []
    for i, a in enumerate(ents):
        for b in ents[i + 1:]:
            if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]:
                ov.append(f"{a['id']}/{b['id']}")
        if a["x"] < 0 or a["y"] < 0 or a["x"] + a["w"] > W + 0.5 or a["y"] + a["h"] > H + 0.5:
            issues.append(("FAIL", "layout", f"entity {a['id']} outside the canvas"))
        tw = max(R.text_width(l, cfg["font_size"]) for l in a["lines"])
        if tw > a["w"] - 2:
            issues.append(("WARN", "layout", f"label of {a['id']} may overflow its box ({tw:.0f} > {a['w']:.0f} pt): shorten it"))
    if ov:
        issues.append(("FAIL", "layout", f"overlapping entities: {ov[:6]}"))
    gm = {g["id"]: g for g in model["groups"] if not g.get("removed") and g.get("box")}
    for e in ents:
        g = gm.get(e.get("group"))
        if g:
            x, y, w, h = g["box"]
            if not (e["x"] >= x - 0.5 and e["y"] >= y - 0.5 and e["x"] + e["w"] <= x + w + 0.5 and e["y"] + e["h"] <= y + h + 0.5):
                issues.append(("FAIL", "containment", f"{e['id']} not drawn inside its group {g['id']}"))
        for gid, g2 in gm.items():
            if gid == e.get("group") or not g2.get("box"):
                continue
            anc, p = set(), e.get("group")
            while p in gm and p not in anc:
                anc.add(p)
                p = gm[p].get("parent")
            if gid in anc:
                continue
            x, y, w, h = g2["box"]
            cx, cy = e["x"] + e["w"] / 2, e["y"] + e["h"] / 2
            if x < cx < x + w and y < cy < y + h:
                issues.append(("WARN", "containment", f"{e['id']} sits visually inside group {gid} but is not a member (containment misread risk)"))
    gl = list(gm.values())
    for i, g1 in enumerate(gl):
        for g2 in gl[i + 1:]:
            a, b = g1["box"], g2["box"]
            nested = False
            for x, y in ((g1, g2), (g2, g1)):
                p, seen = x.get("parent"), set()
                while p in gm and p not in seen:
                    seen.add(p)
                    if p == y["id"]:
                        nested = True
                    p = gm[p].get("parent")
            if not nested and a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]:
                issues.append(("WARN", "containment", f"group boxes {g1['id']} and {g2['id']} overlap; give their members pos=row,col so each group sits on its own rows"))
    hits = [r["id"] for r in model["relations"] if not r.get("removed") and r.get("path") and r.get("node_hits")]
    if hits:
        issues.append(("WARN", "layout", f"relations crossing other entities: {hits[:8]} (add pos=row,col hints)"))
    # edge crossings
    segs = []
    for r in model["relations"]:
        if r.get("removed") or not r.get("path"):
            continue
        p = r["path"]
        segs += [(r["id"], p[i], p[i + 1]) for i in range(len(p) - 1)]

    def inter(a, b, c, d):
        def ccw(p, q, r):
            return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])
        d1, d2, d3, d4 = ccw(c, d, a), ccw(c, d, b), ccw(a, b, c), ccw(a, b, d)
        return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))
    cross = set()
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            if segs[i][0] != segs[j][0] and inter(segs[i][1], segs[i][2], segs[j][1], segs[j][2]):
                cross.add(tuple(sorted((segs[i][0], segs[j][0]))))
    model["edge_crossings"] = len(cross)
    if len(cross) > 2:
        issues.append(("WARN", "layout", f"{len(cross)} relation crossings, e.g. {sorted(cross)[:4]}"))
    fsmin = cfg["font_size"] * 0.85
    if fsmin < cfg.get("min_font_pt", 5):
        issues.append(("FAIL", "typography", f"smallest text {fsmin:.1f} pt < {cfg.get('min_font_pt', 5)} pt at final size"))
    return {"overlaps": len(ov), "relations_through_nodes": len(hits), "edge_crossings": len(cross),
            "min_font_pt": round(fsmin, 2), "min_line_pt": round(cfg.get("line_width", 0.75) * 0.5, 2)}


# ----------------------------------------------------------------------------------------------- edits

def apply_edits(model, umap, allnorm, allsq, issues):
    """Return (v2 model, edit records). Geometry of untouched elements is frozen."""
    m2 = copy.deepcopy({k: v for k, v in model.items() if k != "chart_svg"})
    m2["chart_svg"] = model.get("chart_svg")
    E = {e["id"]: e for e in m2["entities"]}
    Rl = {r["id"]: r for r in m2["relations"]}
    G = {g["id"]: g for g in m2["groups"]}
    recs = []
    for k, ed in enumerate(model["edits"], 1):
        free, kv = ed["free"], ed["kv"]
        eid = free[0] if free else f"X{k}"
        op_s = free[1] if len(free) > 1 else ""
        mo = re.match(r"^([a-z\-_]+)\s+(\S+)$", op_s)
        if not mo:
            issues.append(("FAIL", "edit", f"cannot parse edit: {ed['raw']}"))
            continue
        op, tgt = mo.group(1), mo.group(2)
        rec = {"edit_id": eid, "op": op, "target": tgt, "reason": kv.get("reason", ""), "evidence": [], "before": None, "after": None}
        new = kv.get("new", "")
        item = E.get(tgt) or Rl.get(tgt) or G.get(tgt)
        if op == "relabel" and item:
            rec["before"], rec["after"] = item["label"], new
            item["label"] = new
            if "lines" in item:
                cx, cy = item["x"] + item["w"] / 2, item["y"] + item["h"] / 2
                fs = model["_cfg"]["font_size"]
                item["lines"] = R.wrap(new, fs, model["_cfg"].get("node_max_w", 92) - 10)
                tw = max(R.text_width(l, fs) for l in item["lines"])
                item["w"] = max(item["w"], min(model["_cfg"].get("node_max_w", 92) + 18, tw + 18))
                item["h"] = max(item["h"], len(item["lines"]) * fs * 1.2 + 8)
                item["x"], item["y"] = cx - item["w"] / 2, cy - item["h"] / 2
        elif op == "retype" and tgt in Rl:
            rec["before"], rec["after"] = Rl[tgt]["type"], R.canon_rel(new)
            Rl[tgt]["type"] = R.canon_rel(new)
        elif op == "retype" and tgt in E:
            rec["before"], rec["after"] = E[tgt]["type"], new
            E[tgt]["type"] = new
        elif op == "reverse" and tgt in Rl:
            r = Rl[tgt]
            rec["before"], rec["after"] = f"{r['src']}->{r['dst']}", f"{r['dst']}->{r['src']}"
            r["src"], r["dst"] = r["dst"], r["src"]
        elif op == "remove" and item:
            rec["before"], rec["after"] = item.get("label") or f"{item.get('src')}->{item.get('dst')}", "(removed)"
            item["removed"] = True
            if tgt in E:
                for r in m2["relations"]:
                    if tgt in (r["src"], r["dst"]):
                        r["removed"] = True
                        rec.setdefault("cascade", []).append(r["id"])
        elif op == "recolor" and tgt in E:
            rec["before"], rec["after"] = E[tgt].get("color") or "(type/data colour)", new
            E[tgt]["color"] = new
        elif op == "move" and tgt in E:
            rec["before"], rec["after"] = E[tgt].get("group"), new
            E[tgt]["group"] = new
            E[tgt]["_place"] = True
        elif op == "add-entity":
            e = {"id": tgt, "label": kv.get("label", tgt), "type": kv.get("type", "other"), "group": kv.get("group"),
                 "category": kv.get("cat"), "color": kv.get("color"), "evidence": ed["evidence"], "pos": None,
                 "basis": kv.get("basis", ""), "_place": True, "note": kv.get("note", "")}
            m2["entities"].append(e)
            E[tgt] = e
            rec["after"] = e["label"]
        elif op == "add-relation":
            edge = next((re.match(r"^(\S+)\s*(->|-\||--|<->|=>)\s*(\S+)$", f) for f in free[2:] if re.match(r"^(\S+)\s*(->|-\||--|<->|=>)\s*(\S+)$", f)), None)
            typ = next((f for f in free[2:] if not re.search(r"->|-\||--|<->|=>", f)), None)
            if not edge:
                issues.append(("FAIL", "edit", f"add-relation needs 'A -> B': {ed['raw']}"))
                continue
            r = {"id": tgt, "src": edge.group(1), "dst": edge.group(3),
                 "type": R.canon_rel(typ or kv.get("type") or ("inhibits" if edge.group(2) == "-|" else "activates")),
                 "label": kv.get("label", ""), "evidence": ed["evidence"], "basis": kv.get("basis", "")}
            m2["relations"].append(r)
            Rl[tgt] = r
            rec["after"] = f"{r['src']} {r['type']} {r['dst']}"
        else:
            issues.append(("FAIL", "edit", f"edit {eid}: op '{op}' or target '{tgt}' unknown"))
            continue
        evs = verify_ev({"id": eid, "evidence": ed["evidence"], "basis": kv.get("basis", "edit")}, umap, allnorm, issues, "edit")
        rec["evidence"] = evs
        if op in ("relabel", "add-entity"):
            check_label({"id": eid, "label": new or kv.get("label", "")}, evs, umap, allsq, issues, "edit")
        recs.append(rec)
    return m2, recs


def place_new(m2, cfg):
    """Put added/moved entities into free space of their group (or canvas) without moving anything else."""
    fs = cfg["font_size"]
    ents = [e for e in m2["entities"] if not e.get("removed")]
    G = {g["id"]: g for g in m2["groups"] if g.get("box")}
    for e in ents:
        if not e.get("_place"):
            continue
        e["lines"] = R.wrap(e["label"], fs, cfg.get("node_max_w", 92) - 10)
        e["w"] = max(36.0, min(cfg.get("node_max_w", 92) + 18, max(R.text_width(l, fs) for l in e["lines"]) + 18))
        e["h"] = max(18.0, len(e["lines"]) * fs * 1.2 + 8)
        others = [o for o in ents if o is not e and "x" in o and not o.get("_place")]
        box = G[e["group"]]["box"] if e.get("group") in G else (8, 8, m2["canvas"]["width_pt"] - 16, m2["canvas"]["legend_y"] - 16)
        best = None
        x0, y0, w0, h0 = box
        yy = y0 + fs * 1.4 + 6
        while yy + e["h"] <= y0 + h0 + 40:
            xx = x0 + 6
            while xx + e["w"] <= x0 + w0 - 4:
                free = all(not (xx < o["x"] + o["w"] + 6 and o["x"] < xx + e["w"] + 6 and yy < o["y"] + o["h"] + 6 and o["y"] < yy + e["h"] + 6) for o in others)
                if free:
                    best = (xx, yy)
                    break
                xx += 6
            if best:
                break
            yy += 6
        if not best:
            best = (x0 + 6, y0 + h0 + 4)
        e["x"], e["y"] = best
        e["_placed"] = True
        others.append(e)
        if e.get("group") in G:
            gx, gy, gw, gh = G[e["group"]]["box"]
            G[e["group"]]["box"] = (gx, gy, gw, max(gh, e["y"] + e["h"] + 7 - gy))


def svg_elements(svg_text):
    """Map element id -> serialized element text (for version diff)."""
    out = {}
    for m in re.finditer(r'<g id="((?:ent|rel|grp|rlab)-[^"]+)"(.*?)</g>', svg_text, flags=re.S):
        out[m.group(1)] = m.group(0)
    return out


# ----------------------------------------------------------------------------------------------- build

def num(s, d):
    try:
        return float(re.findall(r"[\d.]+", str(s))[0])
    except Exception:
        return d


def wo_defaults(meta):
    """Pull export parameters from the workorder JSON if the spec header does not set them."""
    d = {}
    for w in meta.get("workorders", []):
        obj = jload(os.path.join(INP, w), {})
        for k, v in flatten_json(obj):
            kl = k.lower()
            if re.search(r"width.*mm|mm.*width", kl):
                d.setdefault("width_mm", num(v, None))
            elif kl.endswith("width") and "mm" in str(v):
                d.setdefault("width_mm", num(v, None))
            elif re.search(r"height.*mm", kl):
                d.setdefault("height_mm", num(v, None))
            elif "dpi" in kl or "resolution" in kl:
                d.setdefault("dpi", int(num(v, 600)))
            elif "format" in kl:
                d["formats"] = (d.get("formats", "") + "," + str(v)).strip(",")
            elif re.search(r"min.*font|font.*min", kl):
                d.setdefault("min_font_pt", num(v, None))
            elif re.search(r"font.*size|size.*font", kl):
                d.setdefault("font_size", num(v, None))
            elif re.search(r"(^|[._\[])(font|font_family|fontfamily|typeface)(\[\d+\])?$", kl) and not re.fullmatch(r"[\d.]+\s*(pt)?", str(v).strip()):
                d.setdefault("font", str(v))
            elif "color" in kl and ("space" in kl or "mode" in kl):
                d.setdefault("colorspace", str(v))
    return {k: v for k, v in d.items() if v}


def font_status(fam):
    first = [f.strip().strip("'\"") for f in fam.split(",") if f.strip()]
    if not shutil.which("fc-list"):
        return {"requested": first[0] if first else "", "available": None, "note": "fc-list missing; cannot verify"}
    rc, out = sh(["fc-list", ":", "family"])
    fams = {x.strip().lower() for line in out.splitlines() for x in line.split(",")}
    avail = [f for f in first if f.lower() in fams]
    return {"requested": first[0] if first else "", "installed_from_stack": avail,
            "available": bool(first) and first[0].lower() in fams,
            "note": "" if first and first[0].lower() in fams else
            f"'{first[0] if first else ''}' not installed here; PDF uses the renderer's built-in Helvetica-metric sans (embedded). SVG keeps the font-family stack so an editor with the font shows it."}


def cmd_build():
    t_start = time.time()
    meta = jload(os.path.join(WORK, "meta.json"))
    if not meta:
        cmd_init()
        meta = jload(os.path.join(WORK, "meta.json"))
    case, _ = load_case()
    units = jload(os.path.join(WORK, "units.json"), [])
    umap = {u["id"]: u["text"] for u in units}
    allnorm = norm(" ".join(umap.values()))
    allsq = squash(" ".join(umap.values()))
    allnorm_g[0] = allnorm
    if not os.path.exists(SPEC):
        print(f"FAIL no spec at {SPEC}; write it first (see SKILL.md)")
        write_result(case, meta, None, early=True)
        return 1
    hdr, sec = parse_spec(open(SPEC, encoding="utf-8").read())
    issues = []
    model = build_model(hdr, sec, issues)
    wod = wo_defaults(meta)
    width_mm = num(hdr.get("canvas") or hdr.get("width") or wod.get("width_mm") or 180, 180)
    hm = re.search(r"x\s*([\d.]+)\s*mm", hdr.get("canvas", ""))
    cfg = {"width_pt": width_mm * R.MM, "font_size": num(hdr.get("font_size") or wod.get("font_size") or 7, 7),
           "font_family": hdr.get("font") or wod.get("font") or "Arial",
           "layout": (hdr.get("layout") or "bands").strip(),
           "title": model["title"] if (hdr.get("show_title", "yes").lower() not in ("no", "false", "0")) else None,
           "subtitle": hdr.get("subtitle"),
           "panel": (hdr.get("panel", "").strip()[:1] or None) if hdr.get("panel", "").strip()[:1].isalpha() else (hdr.get("panel", "").strip() or None), "line_width": num(hdr.get("line_width") or 0.75, 0.75),
           "footnote": hdr.get("footnote"), "spec_path": "figure.spec.md", "legend": hdr.get("legend", "yes") != "no",
           "height_pt": float(hm.group(1)) * R.MM if hm else (wod.get("height_mm") or 0) * R.MM,
           "row_gap": num(hdr.get("row_gap") or 30, 30), "node_max_w": num(hdr.get("node_max_w") or 92, 92),
           "min_font_pt": num(hdr.get("min_font_pt") or wod.get("min_font_pt") or 5, 5)}
    if cfg["font_size"] * 0.85 < cfg["min_font_pt"]:  # smallest text (legend/edge labels) is 0.85 x font_size
        cfg["font_size"] = round(cfg["min_font_pt"] / 0.85 + 0.05, 1)
        issues.append(("WARN", "typography", f"font_size raised to {cfg['font_size']} pt so the smallest text meets min {cfg['min_font_pt']} pt"))
    if cfg["font_family"].count(",") == 0:
        cfg["font_family"] = f"{cfg['font_family']}, Helvetica, Arial, Liberation Sans, DejaVu Sans, sans-serif"
    if cfg["layout"] not in ("bands", "layered"):
        issues.append(("WARN", "spec", f"layout '{cfg['layout']}' unknown; using bands (or layered if no groups)"))
        cfg["layout"] = "bands"
    dpi = int(num(hdr.get("dpi") or wod.get("dpi") or 600, 600))
    formats = (hdr.get("formats") or wod.get("formats") or "svg,pdf,png,tiff").lower()
    model["_cfg"] = cfg
    # references
    E = {e["id"]: e for e in model["entities"]}
    G = {g["id"]: g for g in model["groups"]}
    for coll in ("entities", "groups"):
        ids = [x["id"] for x in model[coll]]
        d = {i for i in ids if ids.count(i) > 1}
        if d:
            issues.append(("FAIL", "spec", f"duplicate {coll} ids {sorted(d)}"))
    for e in model["entities"]:
        if e.get("group") and e["group"] not in G:
            issues.append(("FAIL", "spec", f"entity {e['id']}: group {e['group']} not defined"))
            e["group"] = None
    for g in model["groups"]:
        if g.get("parent") and g["parent"] not in G:
            issues.append(("WARN", "spec", f"group {g['id']}: parent {g['parent']} not defined"))
            g["parent"] = None
    for r in list(model["relations"]):
        if r["type"] in R.STRUCTURAL:
            if r["dst"] in G and r["src"] in E:
                E[r["src"]]["group"] = r["dst"]
                issues.append(("WARN", "relation-grammar", f"{r['id']}: '{r['type']}' drawn as containment (entity inside group {r['dst']}), not as an arrow"))
                model["relations"].remove(r)
                continue
            r["type"] = "associated_with"
            r["label"] = r.get("label") or "part of"
            issues.append(("WARN", "relation-grammar", f"{r['id']}: part-of between two entities drawn as a labelled line; prefer a group"))
        if r["src"] not in E or r["dst"] not in E:
            issues.append(("FAIL", "spec", f"relation {r['id']}: endpoint {r['src'] if r['src'] not in E else r['dst']} is not an entity"))
            r["removed"] = True
        if r["type"] not in R.REL_STYLE:
            issues.append(("WARN", "relation-grammar", f"{r['id']}: type '{r['type']}' unknown; drawn as 'regulates' (sign not stated). Known: {', '.join(R.REL_STYLE)}"))
            r["type"] = "regulates"
    if not model["entities"]:
        issues.append(("FAIL", "spec", "no entities"))
    # traceability
    for g in model["groups"]:
        g["ev"] = verify_ev(g, umap, allnorm, issues, "group") if g.get("evidence") else []
        g["src_id"] = ",".join(x["source_id"] for x in g["ev"])
    for e in model["entities"]:
        e["ev"] = verify_ev(e, umap, allnorm, issues, "entity")
        e["src_id"] = ",".join(x["source_id"] for x in e["ev"] if x["source_id"])
        check_label(e, e["ev"], umap, allsq, issues, "entity")
    for r in model["relations"]:
        r["ev"] = verify_ev(r, umap, allnorm, issues, "relation")
        r["src_id"] = ",".join(x["source_id"] for x in r["ev"] if x["source_id"])
        if r.get("label"):
            check_label(r, r["ev"], umap, allsq, issues, "relation")
        check_relation_sign(r, E, issues)
    data_map = {}
    apply_data(model, sec, issues, data_map)
    cfg["legend_cat_title"] = data_map.get("legend_title") or (f"{data_map['color_by']} (from {os.path.basename(data_map['file'])})" if data_map else None)
    used_letters = [g["panel"].strip()[:1].lower() for g in model["groups"] if g.get("panel") and g["panel"].strip()[:1].isalpha()]
    if cfg.get("panel") and cfg["panel"].strip()[-1:].isalpha():
        used_letters.append(cfg["panel"].strip()[-1].lower())
    chart_letter = chr(ord(max(used_letters)) + 1) if used_letters else None
    wo_txt = " ".join(json.dumps(jload(os.path.join(INP, w), {})) for w in meta.get("workorders", []))
    wo_letters = set(re.findall(r"\bpanels?\s*\(?([a-f])\b", wo_txt, re.I)) | set(
        chr(c) for m in re.findall(r"\b([a-f])\s*-\s*([a-f])\b", wo_txt) for c in range(ord(m[0]), ord(m[1]) + 1)) | set(
        re.findall(r"[\"(]([a-f])[:)]\s", wo_txt))
    n_letters = len(set(used_letters)) + (1 if sec.get("chart") else 0)
    grp_letters = sorted({g["panel"].strip()[:1].lower() for g in model["groups"] if g.get("panel") and g["panel"].strip()[:1].isalpha()})
    def _ord(g):
        try:
            return float(g.get("order") or 0)
        except Exception:
            return 0.0
    seq = [g["panel"].strip()[:1].lower() for g in sorted(model["groups"], key=_ord)
           if g.get("panel") and g["panel"].strip()[:1].isalpha() and not g.get("parent")]
    if len(seq) >= 2 and seq != sorted(seq):
        issues.append(("WARN", "panels", f"panel letters read {seq} in drawing order (order=): letter the panels a, b, c "
                       f"in the order the reader meets them"))
    if grp_letters and "a" not in grp_letters:
        issues.append(("WARN", "panels", f"group panel letters {grp_letters} do not start at 'a' (the header letter is not "
                       f"drawn once groups carry letters): give the first panel's group panel=a"))
    if len(wo_letters) >= 2 and n_letters < 2:
        issues.append(("WARN", "panels", f"workorder names panels ({', '.join(sorted(wo_letters))}) but the figure shows "
                       f"{n_letters} panel letter(s): give the group holding each panel's content panel=<letter> "
                       f"(or a ## chart panel), and map each panel in ## requirements"))
    chart_meta = chart_from_spec(model, sec, issues, cfg["font_size"], cfg["line_width"], chart_letter)
    # requirements coverage
    req_rows = []
    known = {**{e["id"]: e for e in model["entities"]}, **{r["id"]: r for r in model["relations"]}, **G,
             **{(ed["free"][0] if ed["free"] else ""): ed for ed in model["edits"]}}
    for q in model["requirements"]:
        if "=>" in q:
            text, refs = q.split("=>", 1)
            refs = [x.strip() for x in re.split(r"[,\s]+", refs) if x.strip()]
            extra = {"chart", "data", "legend", "export", "edits", "edit", "panel", "title", "exports", "font", "dpi", "svg", "v2"}
            bad = [x for x in refs if x not in known and not x.lower().startswith("gap") and x.lower() not in extra]
            st = "FAIL" if bad or not refs else "PASS"
            if bad:
                issues.append(("FAIL", "requirements", f"requirement '{text.strip()[:60]}' points at unknown ids {bad}"))
            req_rows.append({"requirement": text.strip(), "covered_by": refs, "status": st})
        else:
            req_rows.append({"requirement": q, "covered_by": [], "status": "UNMAPPED"})
            issues.append(("WARN", "requirements", f"requirement without '=> ids': {q[:70]}"))
    # render v1
    os.makedirs(OUT, exist_ok=True)
    cfg["version"] = 1
    svg1 = R.render_svg(model, cfg)
    p1 = os.path.join(OUT, "figure.svg")
    open(p1, "w", encoding="utf-8").write(svg1)
    geo = geometry_checks(model, cfg, issues)
    labels = [e["label"] for e in model["entities"] if not e.get("removed")]
    fmts = [f.strip() for f in re.split(r"[,\s/]+", formats) if f.strip()]
    exp1 = X.export_all(p1, OUT, "figure", dpi, fmts, labels, model["canvas"]["width_mm"])
    # v2 via edits
    edit_info = None
    if model["edits"]:
        m2, recs = apply_edits(model, umap, allnorm, allsq, issues)
        m2["canvas"] = model["canvas"]
        place_new(m2, cfg)
        m2["_frozen"] = True
        cfg2 = dict(cfg, version=2)
        # render with frozen geometry: monkeypatch layout to keep positions
        orig = R.layout
        R.layout = lambda mm, cc: (model["canvas"]["width_pt"], model["canvas"]["legend_y"])
        try:
            svg2 = R.render_svg(m2, cfg2)
        finally:
            R.layout = orig
        p2 = os.path.join(OUT, "figure_v2.svg")
        open(p2, "w", encoding="utf-8").write(svg2)
        el1, el2 = svg_elements(svg1), svg_elements(svg2)
        changed = sorted(k for k in el1 if k in el2 and el1[k] != el2[k])
        removed = sorted(k for k in el1 if k not in el2)
        added = sorted(k for k in el2 if k not in el1)
        targets = set()
        for rr in recs:
            targets.add(rr["target"])
            targets.update(rr.get("cascade", []))
            for r in m2["relations"]:
                if rr["target"] in (r["src"], r["dst"]):
                    targets.add(r["id"])
        unexpected = [k for k in changed + removed if k.split("-", 1)[1] not in targets]
        if unexpected:
            issues.append(("WARN", "edit-preservation", f"elements changed that no edit targets: {unexpected[:8]}"))
        geo2 = geometry_checks(m2, cfg, [])
        labels2 = [e["label"] for e in m2["entities"] if not e.get("removed")]
        exp2 = X.export_all(p2, OUT, "figure_v2", dpi, fmts, labels2, model["canvas"]["width_mm"])
        edit_info = {"edits": recs, "svg_diff": {"unchanged": len([k for k in el1 if k in el2 and el1[k] == el2[k]]),
                                                 "changed": changed, "removed": removed, "added": added,
                                                 "unexpected_changes": unexpected},
                     "v1": {"svg": "figure.svg", **exp1["files"]}, "v2": {"svg": "figure_v2.svg", **exp2["files"]},
                     "v2_checks": exp2["checks"], "v2_geometry": geo2, "v2_export_log": exp2["log"], "model_v2": m2}
    # export checks -> issues
    pc = exp1["checks"].get("pdf", {})
    if pc.get("error"):
        issues.append(("FAIL", "export", f"PDF export failed: {pc['error']}"))
    else:
        if pc.get("fonts_embedded") is False:
            issues.append(("FAIL", "export", "PDF fonts not all embedded"))
        if pc.get("labels_missing_in_pdf_text"):
            issues.append(("WARN", "export", f"labels not found as selectable PDF text: {pc['labels_missing_in_pdf_text'][:5]}"))
    gc = exp1["checks"].get("png", {})
    if not gc:
        issues.append(("FAIL", "export", "PNG export failed"))
    elif gc.get("blank"):
        issues.append(("FAIL", "export", "PNG is blank"))
    elif not gc.get("dpi_ok"):
        issues.append(("WARN", "export", f"PNG effective dpi {gc.get('effective_dpi')} < {dpi}"))
    fstat = font_status(cfg["font_family"])
    if fstat.get("available") is False:
        issues.append(("WARN", "font", fstat["note"]))
    built = {"model": model, "cfg": cfg, "issues": issues, "geometry": geo, "export": exp1, "edit": edit_info,
             "data_map": data_map, "chart": chart_meta, "requirements": req_rows, "font": fstat, "dpi": dpi,
             "formats": fmts, "wod": wod, "build_seconds": round(time.time() - t_start, 1)}
    write_outputs(case, meta, built)
    nf = sum(1 for i in issues if i[0] == "FAIL")
    nw = sum(1 for i in issues if i[0] == "WARN")
    res = jload(os.path.join(OUT, "result.json"), {})
    print(f"status={res.get('status')} entities={len([e for e in model['entities'] if not e.get('removed')])} "
          f"relations={len([r for r in model['relations'] if not r.get('removed')])} groups={len(model['groups'])} "
          f"FAIL={nf} WARN={nw} canvas={model['canvas']['width_mm']}x{model['canvas']['height_mm']}mm "
          f"files={','.join(exp1['files'].values())}{' +v2' if edit_info else ''} ({built['build_seconds']}s)")
    for lvl, cat, msg in issues[:40]:
        print(f"{lvl} [{cat}] {msg}")
    if len(issues) > 40:
        print(f"... {len(issues) - 40} more in /app/output/figure_report.md")
    return 0


# ----------------------------------------------------------------------------------------------- outputs

def content_rows(model, version):
    rows = []
    for g in model["groups"]:
        ev = g.get("ev") or [{}]
        rows.append({"element_id": f"grp-{g['id']}", "kind": "group", "label": g["label"], "type": g.get("kind") or "group",
                     "source_id": ev[0].get("source_id", ""), "quote": ev[0].get("quote", ""),
                     "verified": ev[0].get("verified", "layout"), "version": version,
                     "status": "removed" if g.get("removed") else "drawn", "data_mapping": ""})
    for e in model["entities"]:
        ev = e.get("ev") or verify_placeholder(e)
        rows.append({"element_id": f"ent-{e['id']}", "kind": "entity", "label": e["label"], "type": e.get("type"),
                     "parent_group": e.get("group") or "", "source_id": "; ".join(x["source_id"] for x in ev if x.get("source_id")),
                     "quote": " / ".join(x["quote"] for x in ev if x.get("quote")),
                     "verified": ",".join(sorted({x["verified"] for x in ev})), "version": version,
                     "status": "removed" if e.get("removed") else "drawn",
                     "data_mapping": f"category={e['category']}" if e.get("category") else ""})
    for r in model["relations"]:
        ev = r.get("ev") or verify_placeholder(r)
        rows.append({"element_id": f"rel-{r['id']}", "kind": "relation",
                     "label": f"{r['src']} {r['type']} {r['dst']}" + (f" ({r['label']})" if r.get("label") else ""),
                     "type": r["type"], "glyph": R.REL_STYLE.get(r["type"], ("?",))[0],
                     "source_id": "; ".join(x["source_id"] for x in ev if x.get("source_id")),
                     "quote": " / ".join(x["quote"] for x in ev if x.get("quote")),
                     "verified": ",".join(sorted({x["verified"] for x in ev})), "version": version,
                     "status": "removed" if r.get("removed") else "drawn", "data_mapping": ""})
    return rows


def verify_placeholder(item):
    return [{"source_id": "", "quote": "", "verified": "added-in-edit" if item.get("_place") else "no-source"}]


def write_outputs(case, meta, b):
    model, issues = b["model"], b["issues"]
    rows = content_rows(model, 1)
    if b["edit"]:
        m2 = b["edit"]["model_v2"]
        for e in m2["entities"]:
            if e.get("_place") and not e.get("ev"):
                e["ev"] = next((r["evidence"] for r in b["edit"]["edits"] if r["target"] == e["id"]), None)
        for r in m2["relations"]:
            if not r.get("ev"):
                r["ev"] = next((x["evidence"] for x in b["edit"]["edits"] if x["target"] == r["id"]), None)
        rows += [x for x in content_rows(m2, 2)]
    keys = ["element_id", "kind", "label", "type", "glyph", "parent_group", "source_id", "quote", "verified", "version",
            "status", "data_mapping"]
    with open(os.path.join(OUT, "content_map.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    shutil.copy(SPEC, os.path.join(OUT, "figure.spec.md"))
    tools = os.path.join(OUT, "source_tools")
    os.makedirs(tools, exist_ok=True)
    for f in ("figtool.py", "figrender.py", "figexport.py"):
        try:
            shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), f), tools)
        except Exception:
            pass
    if b["edit"]:
        er = {k: v for k, v in b["edit"].items() if k != "model_v2"}
        jdump(er, os.path.join(OUT, "edit_record.json"))
    b["content_rows"] = rows
    write_report(case, meta, b)
    write_result(case, meta, b)


def checks_list(b):
    cl = []
    iss = b["issues"]
    cats = ["traceability", "label-source", "relation-sign", "relation-direction", "relation-grammar", "containment",
            "layout", "typography", "data-mapping", "chart", "requirements", "export", "font", "edit", "edit-preservation", "spec"]
    for c in cats:
        f = [m for l, cc, m in iss if cc == c and l == "FAIL"]
        w = [m for l, cc, m in iss if cc == c and l == "WARN"]
        cl.append({"check": c, "result": "FAIL" if f else ("WARN" if w else "PASS"), "details": (f + w)[:12]})
    ex = b["export"]["checks"]
    pc, gc = ex.get("pdf", {}), ex.get("png", {})
    cl.append({"check": "export_target", "result": "PASS" if gc.get("dpi_ok") and pc.get("selectable_text") else "WARN",
               "details": [f"width {b['model']['canvas']['width_mm']} mm x {b['model']['canvas']['height_mm']} mm",
                           f"PNG {gc.get('pixels')} px, effective {gc.get('effective_dpi')} dpi (target {b['dpi']}), dpi tag {gc.get('dpi_meta')}, mode {gc.get('mode')}",
                           f"PDF page {pc.get('page_mm')} mm, fonts {pc.get('fonts')}, embedded={pc.get('fonts_embedded')}, labels as text {pc.get('labels_found_in_pdf_text')}",
                           f"min font {b['geometry']['min_font_pt']} pt, min line {b['geometry']['min_line_pt']} pt",
                           "colour: RGB (sRGB) for screen/online submission; Okabe-Ito colour-blind-safe palette"]})
    cl.append({"check": "pixel_inspection", "result": "FAIL" if gc.get("blank") else ("PASS" if gc else "FAIL"),
               "details": [f"ink fraction {gc.get('ink_fraction')}, ink bbox {gc.get('ink_bbox_px')}, margins px {gc.get('margin_px')}, sampled colours {gc.get('distinct_colors_sampled')}"]})
    return cl


def exceptions_list(model, b):
    ex = []
    for g in model.get("gaps", []):
        m = re.search(r"kind\s*=\s*(\w+)", g)
        ex.append({"kind": m.group(1) if m else "gap", "detail": re.sub(r"\|\s*kind\s*=\s*\w+", "", g).strip(),
                   "handling": "recorded; not drawn as fact"})
    for c in model.get("confirm", []):
        ex.append({"kind": "needs_human_confirmation", "detail": c, "handling": "listed for the author before submission"})
    for lvl, cat, msg in b["issues"] if b else []:
        if lvl == "FAIL" or cat in ("font", "data-mapping", "export", "relation-sign", "relation-direction"):
            ex.append({"kind": f"{cat}:{lvl}", "detail": msg, "handling": "see compliance_checks"})
    if b:
        for l in b["export"]["log"]:
            if "fail" in l.lower() or "skipped" in l.lower():
                ex.append({"kind": "export_fallback", "detail": l, "handling": "fallback chain logged"})
    return ex


def write_report(case, meta, b):
    model = b["model"]
    L = [f"# Figure report: {model.get('title') or 'figure'}", "",
         f"case_id: {meta['case_id']} | tool sci-figure-forge {VERSION} | built {time.strftime('%Y-%m-%d %H:%M:%S')} | build {b['build_seconds']} s", "",
         "## Files", "", "| file | role |", "|---|---|",
         "| figure.svg | editable layered source v1 (Inkscape layers: groups, relations, entities, labels, legend; real <text>) |",
         "| figure.spec.md | single source of truth: entities, relations, groups, data mapping, edits, gaps (edit + rebuild) |"]
    for k, v in b["export"]["files"].items():
        if k != "svg":
            L.append(f"| {v} | export ({k}) |")
    if b["edit"]:
        L.append("| figure_v2.svg / figure_v2.pdf / figure_v2.png | edited version (geometry of untouched elements frozen) |")
        L.append("| edit_record.json | per-edit before/after, evidence, SVG element diff v1->v2 |")
    L += ["| content_map.csv | every element id -> source id, verbatim quote, verification, version, data mapping |",
          "| source_tools/ | the exact scripts used, so the figure can be rebuilt from the spec |", "",
          "## Visual grammar (legend)", "", "| relation | glyph | meaning |", "|---|---|---|"]
    for t, (h, d, c, txt) in R.REL_STYLE.items():
        if any(r["type"] == t for r in model["relations"]):
            L.append(f"| {t} | {h}{' dashed' if d else ''} | {txt} |")
    L += ["", "Entity shape = entity type; fill = data category when a data table drives colour, else type. Groups are "
          "drawn as containing boxes (containment never as an arrow).", ""]
    if b["data_map"]:
        dm = b["data_map"]
        L += ["## Data -> legend mapping", "", f"file {dm['file']}, key column `{dm['key']}`, colour column `{dm['color_by']}`", "",
              "| category | colour | entities |", "|---|---|---|"]
        for c, col in dm["colors"].items():
            L.append(f"| {c} | {col} | {', '.join(e['label'] for e in model['entities'] if e.get('category') == c)} |")
        if dm.get("mode", "").startswith("continuous"):
            L += [f"| value -> colour | {dm['mode']}, data range {dm['range_in_data']}, legend range {dm['legend_range']} | "
                  + ", ".join(f"{k}={v:g}" for k, v in dm["entities_mapped"].items()) + " |"]
        else:
            L += ["", f"categories in data {len(dm['categories_in_data'])}, in legend {len(dm['categories_in_legend'])}; unmapped rows {dm['rows_unmapped']}", ""]
    if b["chart"]:
        L += ["## Data panel", "", json.dumps(b["chart"], ensure_ascii=False), ""]
    L += ["## Content map", "", "| element | label | type | source | verified | v |", "|---|---|---|---|---|---|"]
    for r in b["content_rows"]:
        L.append(f"| {r['element_id']} | {r['label']} | {r.get('type')} | {r['source_id']} | {r['verified']} | {r['version']} |")
    L += ["", "## Checks", ""]
    for c in checks_list(b):
        L.append(f"- **{c['check']}**: {c['result']}" + ("".join(f"\n  - {d}" for d in c["details"]) if c["details"] else ""))
    if b["requirements"]:
        L += ["", "## Requirements coverage", ""] + [f"- [{r['status']}] {r['requirement']} -> {', '.join(r['covered_by'])}" for r in b["requirements"]]
    if b["edit"]:
        L += ["", "## Edit record (v1 -> v2)", ""]
        for e in b["edit"]["edits"]:
            L.append(f"- {e['edit_id']} {e['op']} {e['target']}: {e['before']} -> {e['after']} ({e['reason']}); evidence "
                     + "; ".join(f"{x['source_id']} {x['verified']}" for x in e["evidence"]))
        d = b["edit"]["svg_diff"]
        L.append(f"- SVG diff: {d['unchanged']} elements byte-identical, changed {d['changed']}, removed {d['removed']}, added {d['added']}, unexpected {d['unexpected_changes']}")
    L += ["", "## Gaps, conflicts, confirmations", ""] + [f"- {x['kind']}: {x['detail']}" for x in exceptions_list(model, b)]
    L += ["", "## Export log", ""] + [f"- {x}" for x in b["export"]["log"]]
    L += ["", f"Font: {json.dumps(b['font'], ensure_ascii=False)}", "",
          "## How to edit", "", "1. Change `figure.spec.md` (labels, types, relations, data file) and run "
          "`python3 source_tools/figtool.py build` with FIG_SPEC pointing at it; every check reruns.",
          "2. Or open `figure.svg` in Inkscape/Illustrator: each entity/relation is a named group (`ent-<id>`, `rel-<id>`) on "
          "its own layer, text is live text.", "3. Change the data CSV and rebuild: colours, legend and the data panel are regenerated from it."]
    if model.get("notes"):
        L += ["", "## Notes", ""] + [f"- {n}" for n in model["notes"]]
    open(os.path.join(OUT, "figure_report.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")


def write_result(case, meta, b, early=False):
    keys = meta["contract"] if meta else DEFAULT_CONTRACT
    res = {"case_id": meta["case_id"] if meta else case.get("case_id", "unknown")}
    if early or not b:
        stub = {"status": "partial: init only, figure not built yet",
                "editable_source": {"note": "not built yet"}, "export_artifact": {"note": "not built yet"},
                "content_map": [], "compliance_checks": [], "exceptions": [{"kind": "incomplete", "detail": "run stopped before build"}]}
        for k in keys:
            if k != "case_id":
                res[k] = stub.get(k, "not produced yet (run stopped before build)")
        jdump(res, os.path.join(OUT, "result.json"))
        return
    model = b["model"]
    fails = [m for l, c, m in b["issues"] if l == "FAIL"]
    files = b["export"]["files"]
    core_ok = all(k in files for k in ("svg", "pdf", "png"))
    status = "completed" if core_ok and not fails else ("partial" if core_ok else "failed")
    ex = b["export"]["checks"]
    editable = {"svg": "/app/output/figure.svg", "spec": "/app/output/figure.spec.md",
                "layers": ["layer-background", "layer-annotations", "layer-groups", "layer-relations", "layer-entities",
                           "layer-relation-labels", "layer-legend"] + (["layer-chart"] if b["chart"] else []),
                "element_ids": "ent-<id>, rel-<id>, grp-<id>, rlab-<id>, leg-<n>; each carries data-source=<source unit id>",
                "text": "live <text>/<tspan>, font-family stack " + b["cfg"]["font_family"],
                "rebuild": "python3 /app/output/source_tools/figtool.py build (FIG_SPEC=/app/output/figure.spec.md)",
                "data_driven": bool(b["data_map"] or b["chart"]),
                "version": 2 if b["edit"] else 1}
    edited_inputs = []
    for f in sorted(glob.glob(os.path.join(OUT, "*_edit_record.json"))):
        r = jload(f, {})
        edited_inputs.append({"source": r.get("source"), "edited_svg": r.get("output"), "record": f,
                              "edits": r.get("edits"), "diff": {k: v for k, v in (r.get("diff") or {}).items() if k != "changed"},
                              "exports": {k: os.path.join(OUT, v) for k, v in ((r.get("export") or {}).get("files") or {}).items()}})
    if edited_inputs:
        editable["edited_input_svgs"] = edited_inputs
    if b["edit"]:
        editable["svg_v2"] = "/app/output/figure_v2.svg"
        editable["edit_record"] = "/app/output/edit_record.json"
    export = {"files": {k: f"/app/output/{v}" for k, v in files.items()},
              "target": {"width_mm": model["canvas"]["width_mm"], "height_mm": model["canvas"]["height_mm"],
                         "dpi": b["dpi"], "formats": b["formats"], "font": b["cfg"]["font_family"], "colorspace": "RGB",
                         "from_workorder": b["wod"]},
              "checks": ex, "font": b["font"], "export_log": b["export"]["log"]}
    if b["edit"]:
        export["files_v2"] = {k: f"/app/output/{v}" for k, v in b["edit"]["v2"].items()}
        export["checks_v2"] = b["edit"]["v2_checks"]
    cmap = {"entities_relations": [{k: v for k, v in r.items() if v not in ("", None)} for r in b["content_rows"]],
            "csv": "/app/output/content_map.csv", "data_mapping": b["data_map"] or "no data table drives this figure",
            "data_panel": b["chart"] or "none", "requirements_coverage": b["requirements"]}
    cl = checks_list(b)
    exc = exceptions_list(model, b)
    edit_rec = {k: v for k, v in b["edit"].items() if k not in ("model_v2", "v2_checks", "v2_export_log")} if b["edit"] else \
        ({"source_preserving_svg_edits": edited_inputs} if edited_inputs else
         {"note": "no edit in this case (## edits empty, no svgedit); the spec + rebuild path is the edit route"})
    if b["edit"] and edited_inputs:
        edit_rec["source_preserving_svg_edits"] = edited_inputs
    filler = {"status": status, "editable_source": editable, "export_artifact": export, "content_map": cmap,
              "compliance_checks": cl, "exceptions": exc}
    for k in keys:
        if k == "case_id":
            continue
        kl = k.lower()
        if k in filler:
            res[k] = filler[k]
        elif re.search(r"source|editable|svg", kl):
            res[k] = editable
        elif re.search(r"export|artifact|output|file|deliverable|figure", kl):
            res[k] = export
        elif re.search(r"map|evidence|provenance|trace|element|entit|relation", kl):
            res[k] = cmap
        elif re.search(r"check|complian|qa|valid", kl):
            res[k] = cl
        elif re.search(r"edit|change|modif|version|record|log", kl):
            res[k] = edit_rec
        elif re.search(r"exception|uncertain|gap|issue|limit|risk", kl):
            res[k] = exc
        elif re.search(r"status|state", kl):
            res[k] = status
        else:
            res[k] = {"see": "/app/output/figure_report.md", "status": status}
    res.setdefault("edit_record", edit_rec)
    res["figure_report"] = "/app/output/figure_report.md"
    res["run_report"] = {"tool": f"sci-figure-forge {VERSION}", "build_seconds": b["build_seconds"],
                         "fail": len(fails), "warn": sum(1 for i in b["issues"] if i[0] == "WARN"),
                         "entities": len([e for e in model["entities"] if not e.get("removed")]),
                         "relations": len([r for r in model["relations"] if not r.get("removed")]),
                         "groups": len(model["groups"]), "edge_crossings": b["geometry"]["edge_crossings"],
                         "inputs": meta.get("files"), "fails": fails[:15]}
    jdump(res, os.path.join(OUT, "result.json"))


# ----------------------------------------------------------------------------------------------- svgedit

def _svg_ids(text):
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text.encode("utf-8"))
    ids = {}
    for el in root.iter():
        if el.get("id"):
            tail, el.tail = el.tail, None  # tail text belongs to the parent, not to this element
            ids[el.get("id")] = ET.tostring(el, encoding="unicode")
            el.tail = tail
    containers = {el.get("id") for el in root.iter() if el.get("id") and len(list(el)) and not el.tag.endswith("text")}
    texts = [("".join(el.itertext())).strip() for el in root.iter() if el.tag.endswith("text")]
    return ids, containers, [t for t in texts if t]


def _start_tag(raw, eid):
    return re.search(r'<([A-Za-z_][\w:.-]*)\b[^>]*?\sid="' + re.escape(eid) + r'"[^>]*?>', raw)


def cmd_svgedit(src, ops_path, out_svg=None):
    """Byte-preserving edit of an existing SVG: only the targeted bytes change. OPS lines:
         text "old" => "new"        replace the text content of every <text>/<tspan> whose text equals old
         attr #id name=value        set (or add) an attribute on the element with that id
         delete #id                 remove the element with that id (and its children)
       Writes <name>_edited.svg (+ PDF/PNG) and <name>_edited_edit_record.json with an id-level diff."""
    raw0 = open(src, encoding="utf-8").read()
    raw = raw0
    recs = []
    for line in open(ops_path, encoding="utf-8").read().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        mt = re.match(r'^text\s+"(.*)"\s*=>\s*"(.*)"', line)
        ma = re.match(r'^attr\s+#(\S+)\s+([\w:\-]+)=(.*)$', line)
        md = re.match(r'^delete\s+#(\S+)', line)
        if mt:
            old, new = mt.group(1), mt.group(2)
            pat = re.compile(r'(>\s*)' + re.escape(html_escape(old)) + r'(\s*</(?:text|tspan)>)')
            raw, n = pat.subn(lambda m: m.group(1) + html_escape(new) + m.group(2), raw)
            recs.append({"op": "text", "before": old, "after": new, "matches": n})
        elif ma:
            eid, name, val = ma.group(1), ma.group(2), ma.group(3).strip().strip('"')
            m = _start_tag(raw, eid)
            if not m:
                recs.append({"op": "attr", "id": eid, "error": "id not found"})
                continue
            tag = m.group(0)
            am = re.search(r'\s' + re.escape(name) + r'="([^"]*)"', tag)
            if am:
                before = am.group(1)
                tag2 = tag[:am.start()] + f' {name}="{html_escape(val)}"' + tag[am.end():]
            else:
                before = None
                end = -2 if tag.endswith("/>") else -1
                tag2 = tag[:end].rstrip() + f' {name}="{html_escape(val)}"' + tag[end:]
            raw = raw[:m.start()] + tag2 + raw[m.end():]
            recs.append({"op": "attr", "id": eid, "attr": name, "before": before, "after": val})
        elif md:
            eid = md.group(1)
            m = _start_tag(raw, eid)
            if not m:
                recs.append({"op": "delete", "id": eid, "matches": 0})
                continue
            if m.group(0).endswith("/>"):
                end = m.end()
            else:
                tname, depth, pos, end = m.group(1), 1, m.end(), None
                for t in re.finditer(r'<(/?)' + re.escape(tname) + r'\b[^>]*?(/?)>', raw[pos:]):
                    if t.group(2) == "/":
                        continue
                    depth += -1 if t.group(1) else 1
                    if depth == 0:
                        end = pos + t.end()
                        break
                end = end or m.end()
            raw = raw[:m.start()] + raw[end:]
            recs.append({"op": "delete", "id": eid, "matches": 1})
        else:
            recs.append({"op": "unparsed", "line": line})
    out_svg = out_svg or os.path.join(OUT, os.path.splitext(os.path.basename(src))[0] + "_edited.svg")
    open(out_svg, "w", encoding="utf-8").write(raw)
    try:
        before, containers, _ = _svg_ids(raw0)
        after, _, labels = _svg_ids(raw)
        diff = {"ids_before": len(before), "ids_after": len(after),
                "unchanged": sum(1 for k in before if after.get(k) == before[k]),
                "changed_leaf_elements": [k for k in before if k in after and after[k] != before[k] and k not in containers][:50],
                "removed": [k for k in before if k not in after][:50],
                "lines_changed": sum(1 for l in __import__("difflib").unified_diff(raw0.splitlines(), raw.splitlines(), n=0)
                                     if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))),
                "lines_total": len(raw0.splitlines()),
                "xml_valid": True}
    except Exception as ex:
        diff = {"xml_valid": False, "error": str(ex)}
        labels = []
    stem = os.path.splitext(os.path.basename(out_svg))[0]
    w = re.search(r'<svg[^>]*\swidth="([\d.]+)(mm|pt|px|in|cm)?"', raw)
    unit = {"mm": 1, "pt": 25.4 / 72, "px": 25.4 / 96, "in": 25.4, "cm": 10, None: 25.4 / 96}
    wmm = float(w.group(1)) * unit[w.group(2)] if w else 180
    exp = X.export_all(out_svg, OUT, stem, 600, ["png", "pdf"], labels[:60], wmm)
    rec = {"source": src, "output": out_svg, "mode": "byte-preserving string edit (all other bytes identical)",
           "edits": recs, "diff": diff, "export": exp}
    jdump(rec, os.path.join(OUT, stem + "_edit_record.json"))
    print(json.dumps({"edits": recs, "diff": diff, "files": exp["files"]}, ensure_ascii=False)[:3000])
    if not diff.get("xml_valid"):
        print("FAIL edited SVG is not valid XML; fix the ops")


def html_escape(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if a[0] == "init":
        return cmd_init()
    if a[0] == "find":
        return cmd_find(a[1:])
    if a[0] == "build":
        return cmd_build()
    if a[0] == "svgedit" and len(a) >= 3:
        return cmd_svgedit(a[1], a[2], a[3] if len(a) > 3 else None)
    print(__doc__)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except Exception as ex:  # never leave without a result.json
        import traceback
        traceback.print_exc()
        try:
            case, _ = load_case()
            meta = jload(os.path.join(WORK, "meta.json")) or {"case_id": case.get("case_id", "unknown"), "contract": contract_keys(case)}
            if not os.path.exists(os.path.join(OUT, "result.json")):
                write_result(case, meta, None, early=True)
        except Exception:
            pass
        print(f"ERROR {ex}: fix the spec line named above and rerun build; result.json keeps the last good build")
        sys.exit(1)
