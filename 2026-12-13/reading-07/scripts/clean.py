#!/usr/bin/env python3
"""Literature-extraction data cleaner: field mapping, number/unit standardisation, synonym and duplicate
handling, anomaly report, source location and row-level change log. Stdlib only (openpyxl/fitz optional).

  python3 clean.py inspect [--case /input/case.json] [--work /app/work] [--out /app/output]
      -> prints a compact overview, writes /app/work/config.auto.json and a skeleton /app/output/result.json
  python3 clean.py run [--config /app/work/config.json]
      -> writes every deliverable to /app/output and a contract-complete result.json

Deterministic: same input + same config -> byte-identical outputs (sorted, no timestamps in data files).
"""
import argparse
import csv
import difflib
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import units as U  # noqa: E402

RES = os.path.join(HERE, "..", "resources")
VERSION = "3.2.1"


def jload(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


FIELDS = jload(os.path.join(RES, "field_map.json"))
RULES = {r["id"]: r for r in jload(os.path.join(RES, "rules.json"))["rules"]}
SYN = jload(os.path.join(RES, "synonyms.json"))

TABLE_EXT = (".csv", ".tsv", ".txt", ".json", ".jsonl", ".xlsx", ".tab", ".dat")
DOC_EXT = (".pdf", ".md", ".txt", ".html", ".htm", ".xml")
MOJI = re.compile(r"Ã.|Â|â€|Î¼|Ï|Ð|ï¿½|�")


# ------------------------------------------------------------------ small helpers
def nfkc(s):
    if s is None:
        return ""
    if not isinstance(s, str):
        s = str(s) if not isinstance(s, float) else repr(s)
    s = unicodedata.normalize("NFKC", s).replace("−", "-")
    return re.sub(r"\s+", " ", s).strip()


def fix_mojibake(s):
    if not isinstance(s, str) or not MOJI.search(s):
        return s, False
    for enc in ("cp1252", "latin-1"):
        try:
            t = s.encode(enc).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if len(MOJI.findall(t)) < len(MOJI.findall(s)):
            return t, True
    return s, False


def hkey(h):
    h = unicodedata.normalize("NFKC", str(h)).strip().lower()
    return re.sub(r"[^0-9a-z一-鿿]+", "_", h).strip("_")


HDR_UNIT = re.compile(r"^(.*?)[\s_]*[\(\[\{]\s*([^\)\]\}]+?)\s*[\)\]\}]\s*$")
GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "θ": "theta", "λ": "lambda",
         "µ": "mu", "μ": "mu", "σ": "sigma", "τ": "tau", "φ": "phi", "ω": "omega", "η": "eta", "κ": "kappa"}


def name_key(s):
    s = unicodedata.normalize("NFKC", nfkc(s)).lower()
    for g, w in GREEK.items():
        s = s.replace(g, w)
    s = s.translate(U.SUB).translate(U.SUPER)
    return re.sub(r"[\s\-_‐‑–—·,.'\"`]+", "", s)


def loc_key(s):
    s = nfkc(s).lower()
    s = re.sub(r"\btab(le)?\.?\s*", "table", s)
    s = re.sub(r"\bfig(ure)?s?\.?\s*", "figure", s)
    s = re.sub(r"\b(pp?|pages?)\.?\s*(?=\d)", "page", s)
    s = re.sub(r"\bsupp(lementary)?\.?\s*", "s", s)
    return re.sub(r"[^0-9a-z]+", "", s)


def doi_key(s):
    s = nfkc(s).lower()
    s = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    return s.strip().rstrip(".")


def page_of(loc):
    m = re.search(r"\b(?:p|pp|page|pg)\.?\s*(\d{1,4})", nfkc(loc), re.I)
    return int(m.group(1)) if m else None


def gfmt(x):
    if x is None:
        return ""
    if isinstance(x, float):
        if not math.isfinite(x):
            return ""
        if x == int(x) and abs(x) < 1e15:
            return str(int(x))
        return "%.12g" % x
    return str(x)


# ------------------------------------------------------------------ discovery
def read_text_file(p):
    raw = open(p, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8-replace"


def rows_from_delimited(text):
    sample = text[:5000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = "\t" if sample.count("\t") > sample.count(",") else ","
    rdr = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in rdr]
    rows = [r for r in rows if any(c.strip() for c in r)]
    if len(rows) < 1 or len(rows[0]) < 2:
        return None
    hdr = [h.strip() or "col%d" % (i + 1) for i, h in enumerate(rows[0])]
    out = []
    for r in rows[1:]:
        r = r + [""] * (len(hdr) - len(r))
        out.append({hdr[i]: r[i] for i in range(len(hdr))} | ({"_extra": "|".join(r[len(hdr):])} if len(r) > len(hdr) else {}))
    return {"columns": hdr, "rows": out, "delimiter": delim}


def table_from_list(lst):
    cols = []
    for d in lst:
        for k in d:
            if k not in cols:
                cols.append(k)
    rows = []
    for d in lst:
        rows.append({c: d.get(c) for c in cols})
    return {"columns": cols, "rows": rows}


def walk_json(obj, ptr, found, texts):
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj) and len(obj) >= 1:
            keys = set().union(*[set(x) for x in obj])
            scalarish = sum(1 for x in obj for v in x.values() if not isinstance(v, (dict, list)))
            if len(keys) >= 2 and scalarish >= len(obj):
                found.append((ptr, table_from_list(obj)))
                return
        if obj and all(isinstance(x, list) for x in obj) and len(obj) >= 2 and all(isinstance(c, str) for c in obj[0]):
            hdr = obj[0]
            found.append((ptr, {"columns": hdr, "rows": [{hdr[i]: (r[i] if i < len(r) else None) for i in range(len(hdr))} for r in obj[1:]]}))
            return
        for i, x in enumerate(obj):
            walk_json(x, "%s/%d" % (ptr, i), found, texts)
    elif isinstance(obj, dict):
        if "columns" in obj and ("rows" in obj or "data" in obj) and isinstance(obj["columns"], list):
            rows = obj.get("rows") or obj.get("data") or []
            hdr = [c if isinstance(c, str) else str(c.get("name", c)) for c in obj["columns"]]
            if rows and isinstance(rows[0], list):
                found.append((ptr, {"columns": hdr, "rows": [{hdr[i]: (r[i] if i < len(r) else None) for i in range(len(hdr))} for r in rows]}))
                return
        for k, v in obj.items():
            walk_json(v, "%s/%s" % (ptr, k), found, texts)
    elif isinstance(obj, str):
        if obj.count("\n") >= 2 and (obj.count(",") >= 4 or obj.count("\t") >= 4 or obj.count("|") >= 4):
            if "|" in obj.split("\n")[0] and obj.count("|") > obj.count(","):  # markdown table
                lines = [ln.strip().strip("|") for ln in obj.strip().split("\n") if ln.strip().startswith("|")]
                lines = [ln for ln in lines if not re.fullmatch(r"[\s|:\-]+", ln)]
                if len(lines) >= 2:
                    t = rows_from_delimited("\n".join(lines).replace("|", "\t"))
                    if t:
                        found.append((ptr, t))
                        return
            t = rows_from_delimited(obj)
            if t and len(t["rows"]) >= 1 and len(t["columns"]) >= 3:
                found.append((ptr, t))
                return
        if len(obj) > 0:
            texts.append((ptr, obj))


def find_sources(case, case_dir):
    """{label: {"doi":..., "document": abs path}} from dicts keyed by source label or lists of source dicts."""
    out = {}

    def take(label, d):
        if not isinstance(d, dict):
            return
        e = {}
        for k, v in d.items():
            kk = hkey(k)
            if isinstance(v, str) and ("doi" in kk or re.search(r"10\.\d{4,}/", v) and kk in ("id", "source", "url")):
                e["doi"] = doi_key(v)
            if isinstance(v, str) and kk in ("file", "path", "pdf", "document", "paper_file", "filename", "fulltext", "full_text"):
                rp = resolve_path(v, case_dir)
                if rp:
                    e["document"] = rp
        if e:
            out[str(label)] = e

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, dict) and len(k) <= 40 and any(hkey(x) in ("doi", "file", "path", "pdf", "document") for x in v):
                    take(k, v)
                walk(v)
        elif isinstance(o, list):
            for x in o:
                if isinstance(x, dict):
                    lab = next((x[k] for k in x if hkey(k) in ("source_id", "id", "label", "key", "source", "paper_id")), None)
                    if lab is not None and isinstance(lab, str):
                        take(lab, x)
                walk(x)
    walk(case)
    return out


def resolve_path(p, case_dir):
    if not isinstance(p, str) or len(p) > 400:
        return None
    for cand in (p, os.path.join(case_dir, p), os.path.join(case_dir, os.path.basename(p)), os.path.join("/input", p.lstrip("/"))):
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    return None


def discover(case_path):
    case = jload(case_path)
    case_dir = os.path.dirname(os.path.abspath(case_path))
    found, texts = [], []
    walk_json(case, "case.json#", found, texts)
    tables = []
    for ptr, t in found:
        tables.append(dict(t, origin=ptr, encoding="utf-8"))
    # files: referenced in case.json + everything under the case dir
    files = set()
    for _, s in texts:
        r = resolve_path(s, case_dir)
        if r:
            files.add(r)
    for root, _, fns in os.walk(case_dir):
        for fn in fns:
            files.add(os.path.abspath(os.path.join(root, fn)))
    docs = []
    for p in sorted(files):
        low = p.lower()
        if os.path.basename(low) in ("case.json", "task.md", "readme.md") or p == os.path.abspath(case_path):
            continue
        if low.endswith(".pdf"):
            docs.append(p)
            continue
        if low.endswith(".xlsx"):
            try:
                import openpyxl  # optional
                wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
                for ws in wb.worksheets:
                    rows = [["" if c is None else c for c in r] for r in ws.iter_rows(values_only=True)]
                    rows = [r for r in rows if any(str(c).strip() for c in r)]
                    if len(rows) >= 2:
                        hdr = [str(h) for h in rows[0]]
                        tables.append({"columns": hdr, "rows": [{hdr[i]: (r[i] if i < len(r) else "") for i in range(len(hdr))} for r in rows[1:]],
                                       "origin": "%s#%s" % (p, ws.title), "encoding": "xlsx"})
            except Exception as e:  # noqa
                tables.append({"columns": [], "rows": [], "origin": p, "encoding": "xlsx", "error": "openpyxl unavailable or failed: %s" % e})
            continue
        if low.endswith((".json",)):
            try:
                sub = jload(p)
                f2, t2 = [], []
                walk_json(sub, p + "#", f2, t2)
                for ptr, t in f2:
                    tables.append(dict(t, origin=ptr, encoding="utf-8"))
            except Exception as e:
                tables.append({"columns": [], "rows": [], "origin": p, "error": "json parse failed: %s" % e})
            continue
        if low.endswith(".jsonl"):
            txt, enc = read_text_file(p)
            lst = []
            for ln in txt.splitlines():
                ln = ln.strip()
                if ln:
                    try:
                        lst.append(json.loads(ln))
                    except ValueError:
                        pass
            lst = [x for x in lst if isinstance(x, dict)]
            if lst:
                tables.append(dict(table_from_list(lst), origin=p, encoding=enc))
            continue
        if low.endswith((".csv", ".tsv", ".tab", ".dat")) or (low.endswith(".txt") and not low.endswith("task.txt")):
            txt, enc = read_text_file(p)
            t = rows_from_delimited(txt) if low.endswith((".csv", ".tsv", ".tab", ".dat")) else None
            if t is None and low.endswith(".txt"):
                docs.append(p)
                continue
            if t is None:
                tables.append({"columns": [], "rows": [], "origin": p, "encoding": enc, "error": "no delimited table"})
            else:
                tables.append(dict(t, origin=p, encoding=enc))
            continue
        if low.endswith((".md", ".html", ".htm", ".xml")):
            docs.append(p)
    uniq, seen = [], {}
    for t in tables:
        h = hashlib.sha256(json.dumps([t["columns"], t["rows"]], sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()
        if t["rows"] and h in seen:
            seen[h]["also_at"] = seen[h].get("also_at", []) + [t["origin"]]
            continue
        seen[h] = t
        uniq.append(t)
    for i, t in enumerate(uniq):
        t["id"] = "T%d" % (i + 1)
    return case, case_dir, uniq, docs, texts


# ------------------------------------------------------------------ field mapping
def match_field(col):
    m = HDR_UNIT.match(str(col))
    base, hunit = (m.group(1), m.group(2)) if m else (str(col), "")
    if hunit and U.parse_unit(hunit) is None and not re.search(r"[A-Za-z%°µ]", hunit):
        base, hunit = str(col), ""
    k = hkey(base)
    toks = set(k.split("_"))
    for fname, spec in FIELDS["fields"].items():
        if k in [hkey(s) for s in spec["synonyms"]]:
            return fname, "synonym '%s'" % k, hunit
    for fname, spec in FIELDS["fields"].items():
        for s in spec["synonyms"]:
            sk = hkey(s)
            if len(sk) >= 4 and (sk in toks or (("_" in sk) and sk in k)):
                return fname, "token '%s' in header" % sk, hunit
    if re.search(r"[\u4e00-\u9fff]", base):  # CJK headers have no token boundaries: longest CJK synonym contained in the header
        best = None
        for fname, spec in FIELDS["fields"].items():
            for syn in spec["synonyms"]:
                if re.search(r"[\u4e00-\u9fff]", syn) and len(syn) >= 2 and syn in base and (best is None or len(syn) > len(best[1])):
                    best = (fname, syn)
        if best:
            return best[0], "CJK synonym '%s' in header" % best[1], hunit
        for kind in ("provenance", "context"):
            hit = [x for x in FIELDS[kind + "_tokens"] if re.search(r"[\u4e00-\u9fff]", x) and len(x) >= 2 and x in base]
            if hit:
                return kind, "CJK %s token %s" % (kind, hit), hunit
    if toks & set(FIELDS["provenance_tokens"]):
        return "provenance", "provenance token %s" % sorted(toks & set(FIELDS["provenance_tokens"])), hunit
    if toks & set(FIELDS["context_tokens"]):
        return "context", "condition token %s" % sorted(toks & set(FIELDS["context_tokens"])), hunit
    return None, "no synonym", hunit


def numeric_share(rows, col):
    vals = [r.get(col) for r in rows]
    vals = [v for v in vals if v not in (None, "") and nfkc(v) != ""]
    if not vals:
        return 0.0
    ok = sum(1 for v in vals if U.parse_value(v)["kind"] in ("number", "range"))
    return ok / len(vals)


def auto_mapping(t):
    fm, basis, hunits, collisions, unmapped = {}, {}, {}, [], []
    taken = {}
    for c in t["columns"]:
        f, why, hu = match_field(c)
        if hu:
            hunits[c] = hu
        if f in FIELDS["fields"]:
            if f in taken:
                collisions.append({"column": c, "wanted": f, "kept": taken[f], "assigned": "context"})
                f, why = "context", why + "; collision with %s" % taken[f]
            else:
                taken[f] = c
        elif f is None:
            f = "context"
            unmapped.append(c)
            why = "no synonym -> kept as context (part of duplicate key)"
        if f == "context":
            m2 = HDR_UNIT.match(str(c))
            kk = hkey(m2.group(1) if m2 else c)
            for canon, syns in FIELDS.get("context_canonical", {}).items():
                if canon != "_about" and kk in [hkey(x) for x in syns]:
                    if canon != kk:
                        f = "context:" + canon
                        why += "; condition renamed to '%s' (resources/field_map.json context_canonical)" % canon
                    break
        fm[c] = f
        basis[c] = why
    if "row_id" not in taken and len(t["rows"]) >= 2:
        # R10b: an unmapped id-like column whose values are all present and unique is the organiser row identity
        for c in t["columns"]:
            ck = hkey(re.sub(r"\(.*?\)|\[.*?\]", "", str(c)))
            idlike = bool(set(ck.split("_")) & {"id", "no", "nr", "key", "uid"}) or ck.endswith("id") or ("编号" in str(c)) or ck.endswith("标识")
            if fm[c] not in ("provenance", "context") or not idlike:
                continue
            vals = [nfkc(r.get(c)) for r in t["rows"]]
            if all(vals) and len(set(vals)) == len(vals):
                fm[c] = "row_id"
                basis[c] = "id-like header with unique non-empty values -> row identity (R10)"
                taken["row_id"] = c
                if c in unmapped:
                    unmapped.remove(c)
                break
    if "value" not in taken and "property" in taken:
        # long table without a recognised value header: the unmapped column that reads mostly as numbers is the value
        best = max(((numeric_share(t["rows"], c), c) for c in unmapped), default=(0, None))
        if best[1] is not None and best[0] >= 0.5:
            fm[best[1]] = "value"
            basis[best[1]] = "unmapped column, %.0f%% of cells parse as numbers -> value (R10)" % (100 * best[0])
            taken["value"] = best[1]
            unmapped.remove(best[1])
    wide = []
    if "value" not in taken and "property" not in taken:
        for c in t["columns"]:
            if fm[c] in ("context", "provenance") and numeric_share(t["rows"], c) >= 0.6 and fm[c] != "row_id":
                wide.append(c)
    return fm, basis, hunits, collisions, unmapped, wide


def is_rules_table(t, fm):
    keys = set(hkey(c) for c in t["columns"])
    ruleish = any(re.search(r"factor|target|canonical|standard|rule|alias|from_unit|to_unit|convert", k) for k in keys)
    return ruleish and "material" not in fm.values() and len(t["rows"]) < 200


# ------------------------------------------------------------------ inspect
def short(v, n=60):
    s = nfkc(v)
    return s if len(s) <= n else s[: n - 3] + "..."


def cmd_inspect(a):
    case, case_dir, tables, docs, texts = discover(a.case)
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    contract = case.get("output_contract") or {}
    print("== case_id:", case.get("case_id"), "| contract keys:", list(contract) if isinstance(contract, dict) else contract)
    instr = case.get("task_instruction") or case.get("instruction") or ""
    if instr:
        print("== task_instruction (%d chars): %s" % (len(nfkc(instr)), short(instr, 700)))
    print("== other text fields (look for unit / locale / identity rules here):")
    shown = 0
    for ptr, s in texts:
        if ptr.endswith(("task_instruction", "instruction")) or "/output_contract/" in ptr or shown >= 25:
            continue
        print("  %s = %s" % (ptr, short(s, 220)))
        shown += 1
    print("== documents (for source location):", docs or "none")
    cfg = {"_about": "Auto-proposed by clean.py inspect. Copy to /app/work/config.json and edit; every key optional.",
           "record_tables": [], "field_map": {}, "header_units": {}, "wide_columns": {}, "decimal": "auto",
           "decimal_by_source": {}, "locale_map": {}, "target_units": {}, "unit_aliases": {}, "material_synonyms": {},
           "property_synonyms": {}, "synonym_basis": {}, "bounds": {}, "missing_tokens": [], "context_synonyms": {},
           "default_source_id": "", "default_location": "", "source_map": {},
           "documents": docs, "rules_text": []}
    for t in tables:
        fm, basis, hu, col, unm, wide = auto_mapping(t)
        rt = is_rules_table(t, fm)
        print("== %s %s rows=%d cols=%d %s%s" % (t["id"], t["origin"], len(t["rows"]), len(t["columns"]),
                                                 "[RULES-LIKE TABLE]" if rt else "", (" ERROR " + t["error"]) if t.get("error") else ""))
        for c in t["columns"]:
            vals = [short(r.get(c), 24) for r in t["rows"][:4]]
            print("   %-28s -> %-15s %s | %s" % (short(c, 28), fm[c], ("[hdr unit %s]" % hu[c]) if c in hu else "", vals))
        if wide:
            print("   wide numeric columns (no value/property column; each becomes a property): %s" % wide)
        if not rt and "value" not in fm.values() and not wide:
            print("   WARNING: no value column recognised - set config.field_map[%s][<column>] = 'value'" % t["id"])
        miss = [f for f in ("material", "property", "unit", "source_id", "source_location", "row_id") if f not in fm.values()]
        if not rt and miss:
            print("   not found: %s (map them if a column holds them; context columns can be renamed with 'context:<name>')" % miss)
        if not rt and t["rows"] and not t.get("error") and ("value" in fm.values() or wide):
            cfg["record_tables"].append(t["id"])
            cfg["field_map"][t["id"]] = fm
            if hu:
                cfg["header_units"][t["id"]] = hu
            if wide:
                cfg["wide_columns"][t["id"]] = wide
        elif rt:
            cfg["rules_text"].append("%s is rules-like: translate it into target_units / unit_aliases / synonyms" % t["id"])
        # provenance columns with few distinct values: show counts (organiser identity labels live here)
        for c in t["columns"]:
            if fm[c] in ("provenance", "context") or hkey(c) in ("status", "note", "issue"):
                vs = [nfkc(r.get(c)) for r in t["rows"]]
                d = sorted(set(vs))
                if 1 < len(d) <= 12 and len(t["rows"]) > 3:
                    cnt = {v: vs.count(v) for v in d}
                    print("   values of %s: %s" % (short(c, 30), json.dumps(cnt, ensure_ascii=False)[:300]))
    cpath = os.path.join(a.work, "config.auto.json")
    with open(cpath, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    print("== wrote", cpath, "(copy to config.json, edit, then: clean.py run)")
    # skeleton result so a cap hit still leaves an honest answer
    rp = os.path.join(a.out, "result.json")
    if not os.path.exists(rp):
        sk = {k: None for k in (contract if isinstance(contract, dict) else {})}
        sk.update({"case_id": case.get("case_id"), "status": "partial",
                   "result": {"note": "skeleton written by inspect; cleaning not yet run"},
                   "claims": [], "uncertainties": ["cleaning pipeline not yet run"]})
        json.dump(sk, open(rp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("== wrote skeleton", rp)


# ------------------------------------------------------------------ document locating
def doc_pages(path):
    if path.lower().endswith(".pdf"):
        try:
            out = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, timeout=40).stdout.decode("utf-8", "replace")
            if out.strip():
                return [nfkc_keep(p) for p in out.split("\f")]
        except Exception:
            pass
        try:
            import fitz  # optional PyMuPDF
            d = fitz.open(path)
            return [nfkc_keep(pg.get_text()) for pg in d]
        except Exception:
            pass
        try:
            import pdfplumber  # optional
            with pdfplumber.open(path) as pdf:
                return [nfkc_keep(pg.extract_text() or "") for pg in pdf.pages]
        except Exception:
            return []
    txt, _ = read_text_file(path)
    return [nfkc_keep(txt)]


def nfkc_keep(s):
    return unicodedata.normalize("NFKC", s or "").replace("−", "-")


def literal_variants(raw):
    s = nfkc(raw)
    m = re.search(r"[0-9][0-9.,]*[0-9]|[0-9]", s)
    if not m:
        return []
    lit = m.group(0)
    v = {lit}
    if "," in lit and "." not in lit:
        v.add(lit.replace(",", "."))
    if "." in lit and "," not in lit:
        v.add(lit.replace(".", ","))
    if len(re.sub(r"\D", "", lit)) < 2:  # single digits match everywhere: useless as evidence
        return []
    return sorted(v)


def locate(rec, pages, docname):
    vs = literal_variants(rec["value_raw"])
    if not vs or not pages:
        return None
    hits = []
    ru = U.clean_unit_text(rec.get("unit_raw") or "").lower()
    for i, p in enumerate(pages):
        for v in vs:
            ms = list(re.finditer(r"(?<![0-9.,])" + re.escape(v) + r"(?![0-9])", p))
            for mm in ms[:20]:
                # a literal directly followed by a different unit word (e.g. '365 nm' for a 365 mg/L row) is a collision
                nxt = re.match(r"\s?([A-Za-zµμ%°][A-Za-zµμ°/\-0-9]{0,8})", p[mm.end():mm.end() + 12])
                clash = bool(nxt and ru and U.clean_unit_text(nxt.group(1)).lower() not in (ru, ru.split("/")[0]) and
                             not ru.startswith(U.clean_unit_text(nxt.group(1)).lower()) and len(nxt.group(1)) <= 4)
                hits.append((i + 1, mm.start(), v, clash))
            if ms:
                break
    if not hits:
        return {"doc": docname, "pages": [], "status": "not_located"}
    stated = page_of(rec["source_location"])
    mat = name_key(rec["material_raw"])[:12]
    best = None
    for pg, pos, v, clash in hits:
        txt = pages[pg - 1]
        sn = re.sub(r"\s+", " ", txt[max(0, pos - 70): pos + 70]).strip()
        line_start = txt.rfind("\n", 0, pos) + 1
        line_end = txt.find("\n", pos)
        line = txt[line_start: line_end if line_end >= 0 else len(txt)]
        near = bool(mat and mat in name_key(line))
        score = (2 if stated == pg else 0) + (1 if mat and mat in name_key(txt) else 0) + (2 if near else 0) - (3 if clash else 0)
        if best is None or score > best[0]:
            best = (score, pg, sn, v)
    if best[0] < 0:
        return {"doc": docname, "pages": sorted({h[0] for h in hits})[:6], "best_page": best[1], "snippet": best[2],
                "literal": best[3], "stated_page_match": None, "status": "located_ambiguous"}
    return {"doc": docname, "pages": [h[0] for h in hits][:6], "best_page": best[1], "snippet": best[2],
            "literal": best[3], "stated_page_match": (stated == best[1]) if stated else None,
            "status": "located" if best[0] >= 1 or len(hits) == 1 else "located_ambiguous"}


# ------------------------------------------------------------------ cleaning
class Ctx:
    def __init__(self):
        self.changes, self.reviews, self.info = [], [], []

    def change(self, rec, field, before, after, rule, note=""):
        self.changes.append({"row_id": rec["row_id"], "table": rec["table"], "field": field, "before": gfmt(before),
                             "after": gfmt(after), "rule_id": rule, "note": note})
        if rule not in rec["rules"]:
            rec["rules"].append(rule)

    def review(self, rule, rows, field, issue, observed, suggestion, severity="medium", why=None):
        rid = "Q%03d" % (len(self.reviews) + 1)
        self.reviews.append({"review_id": rid, "rule_id": rule, "severity": severity, "row_ids": rows, "field": field,
                             "issue": issue, "observed": observed, "suggestion": suggestion,
                             "why_not_automatic": why if why is not None else RULES.get(rule, {}).get("fails_or_escalates_when", "")})
        return rid


def decimal_for(rec, cfg):
    if rec.get("locale_raw"):
        lr = rec["locale_raw"].lower()
        for k, v in (cfg.get("locale_map") or {}).items():
            if k.lower() == lr:
                return v
        if re.search(r"comma|,|\b(de|fr|es|it|ru|pt|nl|pl|cs|sv|da|fi|tr)([_-]|\b)", lr):
            return ","
        if re.search(r"point|dot|period|\.|\b(en|us|uk|gb|zh|cn|ja|ko)([_-]|\b)", lr):
            return "."
    dbs = cfg.get("decimal_by_source") or {}
    for key in (rec["source_raw"], rec["table"]):
        if key and key in dbs:
            return dbs[key]
    return cfg.get("decimal") or "auto"


def build_records(tables, cfg, ctx):
    recs = []
    tids = cfg.get("record_tables") or [t["id"] for t in tables if t["rows"]]
    seen_ids = {}
    for t in tables:
        if t["id"] not in tids:
            continue
        auto_fm, basis, auto_hu, _, _, auto_wide = auto_mapping(t)
        fm = dict(auto_fm)
        fm.update((cfg.get("field_map") or {}).get(t["id"], {}))
        hu = dict(auto_hu)
        hu.update((cfg.get("header_units") or {}).get(t["id"], {}))
        wide = (cfg.get("wide_columns") or {}).get(t["id"], auto_wide)
        inv = {}
        for c, f in fm.items():
            if f in FIELDS["fields"] and f not in inv:
                inv[f] = c
        ctx_cols = [c for c, f in fm.items() if (f == "context" or str(f).startswith("context:")) and c not in wide]
        ctx_name = {c: (fm[c].split(":", 1)[1].strip() if str(fm[c]).startswith("context:") else c) for c in ctx_cols}
        prov_cols = [c for c, f in fm.items() if f in ("provenance", "quote") or (f in FIELDS["fields"] and inv.get(f) != c and f != "context")]
        for i, row in enumerate(t["rows"]):
            # R00 / R01 on every text cell
            clean = {}
            for c, v in row.items():
                if isinstance(v, str):
                    v2, fixed = fix_mojibake(v)
                    if fixed:
                        clean[c] = ("R00", v, v2)
                    row[c] = v2
            units_from = [(c, None) for c in wide] if wide else [(None, None)]
            for wc, _ in units_from:
                def g(f):
                    c = inv.get(f)
                    return row.get(c) if c is not None else None
                rid = nfkc(g("row_id")) or "%s:%d" % (t["id"], i + 1)
                if wc:
                    rid = "%s|%s" % (rid, wc)
                if rid in seen_ids:
                    rid2 = "%s#%d" % (rid, seen_ids[rid] + 1)
                    seen_ids[rid] += 1
                    rid = rid2
                else:
                    seen_ids[rid] = 1
                rec = {"row_id": rid, "table": t["id"], "input_line": i + 2, "rules": [], "flags": [],
                       "source_raw": nfkc(g("source_id")), "source_location": nfkc(g("source_location")),
                       "material_raw": nfkc(g("material")), "property_raw": nfkc(g("property")) if not wc else nfkc(HDR_UNIT.sub(r"\1", wc)),
                       "value_cell": g("value") if not wc else row.get(wc), "unit_cell": nfkc(g("unit")),
                       "unc_cell": g("uncertainty"), "vmin_cell": g("value_min"), "vmax_cell": g("value_max"),
                       "locale_raw": nfkc(g("number_locale")), "quote": nfkc(g("quote")),
                       "header_unit": hu.get(wc or inv.get("value", ""), "") or hu.get(inv.get("value", "") or "", ""),
                       "context": {ctx_name[c]: nfkc(row.get(c)) for c in ctx_cols},
                       "provenance": {c: nfkc(row.get(c)) for c in prov_cols}}
                rec["value_raw"] = nfkc(rec["value_cell"]) if rec["value_cell"] is not None else ""
                for c, (rule, b, a2) in clean.items():
                    ctx.change(rec, c, b, a2, rule, "mojibake repaired")
                recs.append(rec)
    return recs


def unit_of(u):
    return U.parse_unit(u) if u else None


def process_values(recs, cfg, ctx):
    missing = set(U.MISSING_DEFAULT) | set(x.lower() for x in cfg.get("missing_tokens") or [])
    for r in recs:
        dec = decimal_for(r, cfg)
        r["decimal_used"] = dec
        pv = U.parse_value(r["value_cell"], decimal=dec, missing=missing)
        if pv["kind"] == "missing" and (r["vmin_cell"] not in (None, "") or r["vmax_cell"] not in (None, "")):
            lo = U.parse_value(r["vmin_cell"], decimal=dec, missing=missing)
            hi = U.parse_value(r["vmax_cell"], decimal=dec, missing=missing)
            pv = dict(pv, kind="range", vmin=lo["value"], vmax=hi["value"], sig=lo["sig"] or hi["sig"], plain=lo["plain"],
                      unit_text=lo["unit_text"] or hi["unit_text"])
            ctx.change(r, "value_min/value_max", "%s | %s" % (gfmt(r["vmin_cell"]), gfmt(r["vmax_cell"])), "%s..%s" % (gfmt(pv["vmin"]), gfmt(pv["vmax"])), "R25", "split range columns read")
        r["pv"] = pv
        r["flags"] += [f for f in pv["flags"] if f not in r["flags"]]
        raw = r["value_raw"]
        if pv["kind"] == "missing":
            if raw != "":
                ctx.change(r, "value", raw, "", "R20", "missing token kept empty, nothing imputed")
            else:
                r["rules"].append("R20")
        elif pv["kind"] == "below_detection":
            r["rules"].append("R21")
        elif pv["kind"] == "unparsed":
            r["review"] = ctx.review("R28", [r["row_id"]], "value", "value cannot be parsed", raw, "read the source and enter the number manually", "high")
            r["rules"].append("R28")
        else:
            if "AMBIGUOUS_SEPARATOR" in pv["flags"]:
                r["rules"].append("R23")
                alt = re.sub(r"[^0-9,.]", "", raw)
                ctx.review("R23", [r["row_id"]], "value", "ambiguous thousands/decimal separator", raw,
                           "provisionally read as %s; if the source uses decimal comma it is %s" % (gfmt(pv["value"]), alt.replace(",", ".")), "high")
            lit = re.search(r"[0-9][0-9.,'\u2009\u202f\u00a0 ]*[0-9]|[0-9]", raw)
            mant = pv["plain"].lstrip("-").split("e")[0]
            if lit and lit.group(0) != mant and not re.fullmatch(re.escape(lit.group(0)) + r"0*", mant) and ("," in lit.group(0) or "." in lit.group(0) or " " in lit.group(0)):
                ctx.change(r, "value", raw, pv["plain"] if pv["kind"] == "number" else "%s..%s" % (gfmt(pv["vmin"]), gfmt(pv["vmax"])), "R22", "decimal mark '%s'" % (dec if dec != "auto" else "inferred"))
            if "e" in pv["plain"].lower() and re.search(r"[eE×x*^]|10\s*\^", raw):
                ctx.change(r, "value", raw, gfmt(pv["value"] if pv["kind"] == "number" else pv["vmin"]), "R24", "scientific notation")
            if pv["kind"] == "range":
                ctx.change(r, "value", raw, "min=%s max=%s" % (gfmt(pv["vmin"]), gfmt(pv["vmax"])), "R25", "range split, no midpoint invented")
            if pv["qualifier"]:
                ctx.change(r, "qualifier", raw, pv["qualifier"], "R26", "qualifier kept separately")
            if pv["unc"] is not None:
                ctx.change(r, "uncertainty", raw, gfmt(pv["unc"]), "R27", "uncertainty split")
        if r["unc_cell"] not in (None, "") and pv.get("unc") is None:
            u2 = U.parse_value(r["unc_cell"], decimal=dec, missing=missing)
            if u2["kind"] == "number":
                pv["unc"] = u2["value"]
        # ---- unit resolution (cell > in-value > header)
        cell_u, inval_u, hdr_u = r["unit_cell"], pv.get("unit_text", ""), r["header_unit"]
        if cell_u.lower() in missing:
            if cell_u:
                ctx.change(r, "unit", cell_u, "", "R20", "missing unit token")
            cell_u = ""
        chosen, src = "", ""
        if cell_u:
            chosen, src = cell_u, "unit column"
            for other, lab in ((inval_u, "value cell"), (hdr_u, "header")):
                if other:
                    a1, b1 = unit_of(cell_u), unit_of(other)
                    if not (a1 and b1 and a1.dim_key() == b1.dim_key() and abs(a1.factor - b1.factor) <= 1e-12 * abs(a1.factor)):
                        ctx.review("R13", [r["row_id"]], "unit", "unit in %s disagrees with unit column" % lab, "%s vs %s" % (other, cell_u),
                                   "check the source; unit column used provisionally", "high")
                        r["rules"].append("R13")
        elif inval_u:
            chosen, src = inval_u, "value cell"
            ctx.change(r, "unit", "", inval_u, "R12", "unit split from value text '%s'" % r["value_raw"])
        elif hdr_u:
            chosen, src = hdr_u, "header"
            ctx.change(r, "unit", "", hdr_u, "R11", "unit taken from column header")
        r["unit_raw"] = chosen
        r["unit_src"] = src
        cu = U.clean_unit_text(chosen)
        if cu != chosen and chosen and cu != chosen.replace("\u03bc", "\u00b5"):  # Greek mu vs micro sign is not a change
            ctx.change(r, "unit", chosen, cu, "R30", "unit spelling normalised")
        r["unit_norm"] = cu
        r["unit_obj"] = unit_of(cu) if cu else None


def names(recs, cfg, ctx, field, kind):
    """R40/R41/R42 for material or property."""
    rawk = field + "_raw"
    syn = {}
    for k, v in (SYN.get(kind) or {}).items():
        syn[name_key(k)] = (v, "resources/synonyms.json")
    for k, v in (cfg.get(kind + "_synonyms") or {}).items():
        syn[name_key(k)] = (v, (cfg.get("synonym_basis") or {}).get(k, "config"))
    groups = {}
    for r in recs:
        k = name_key(r[rawk])
        if k in syn:
            k = name_key(syn[k][0])
        groups.setdefault(k, []).append(r)
    canon = {}
    for k, rs in groups.items():
        spell = {}
        for r in rs:
            spell[r[rawk]] = spell.get(r[rawk], 0) + 1
        target = None
        for r in rs:
            sk = name_key(r[rawk])
            if sk in syn:
                target = syn[sk][0]
        if target is None:
            target = sorted(spell.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        canon[k] = target
        for r in rs:
            sk = name_key(r[rawk])
            r[field] = target
            if r[rawk] != target:
                rule = "R41" if sk in syn and name_key(syn[sk][0]) != sk else "R40"
                note = ("synonym table: %s" % syn[sk][1]) if rule == "R41" else "same normalised key '%s'" % k
                ctx.change(r, field, r[rawk], target, rule, note)
    # R42: suggestions only
    keys = sorted(k for k in groups if k)
    disp = {k: canon[k] for k in keys}
    done = set()
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            ra, rb = disp[a], disp[b]
            why = None
            pa = re.match(r"^(.*?)\s*\(([^()]{1,12})\)\s*$", ra)
            pb = re.match(r"^(.*?)\s*\(([^()]{1,12})\)\s*$", rb)
            if pa and name_key(pa.group(2)) == b or pa and name_key(pa.group(1)) == b:
                why = "parenthetical alias in '%s'" % ra
            elif pb and name_key(pb.group(2)) == a or pb and name_key(pb.group(1)) == a:
                why = "parenthetical alias in '%s'" % rb
            elif ION.sub("", a) == ION.sub("", b) and ION.sub("", a):
                why = "differs only by oxidation state / charge / ion notation (different species unless the paper says otherwise)"
            elif min(len(a), len(b)) >= 5 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.88:
                why = "similar spelling (ratio %.2f)" % difflib.SequenceMatcher(None, a, b).ratio()
            if why and (a, b) not in done:
                done.add((a, b))
                rows = sorted([r["row_id"] for r in groups[a]] + [r["row_id"] for r in groups[b]])
                ctx.review("R42", rows[:30], field, "possible %s synonym" % kind, "'%s' vs '%s'" % (ra, rb),
                           "merge only if the paper confirms they are the same %s (add to config.%s_synonyms with a basis)" % (kind, kind), "medium")
    return canon


def context_syn(recs, cfg, ctx):
    syn = {name_key(k): v for k, v in (SYN.get("material") or {}).items()}
    syn.update({name_key(k): v for k, v in (cfg.get("material_synonyms") or {}).items()})
    syn.update({name_key(k): v for k, v in (cfg.get("context_synonyms") or {}).items()})
    for r in recs:
        for c, v in list(r["context"].items()):
            k = name_key(v)
            if v and k in syn and syn[k] != v:
                r["context"][c] = syn[k]
                ctx.change(r, "ctx:" + c, v, syn[k], "R44", "condition synonym")
    filled = {}
    for r in recs:
        for f, key in (("source_raw", "default_source_id"), ("source_location", "default_location")):
            if not r[f] and cfg.get(key):
                r[f] = cfg[key]
                if "R72" not in r["rules"]:
                    r["rules"].append("R72")
                filled.setdefault((r["table"], f, cfg[key]), []).append(r["row_id"])
    for (t, f, v), rows in sorted(filled.items()):  # one log line per table and field, not per row
        ctx.changes.append({"row_id": "%d rows: %s" % (len(rows), ",".join(rows[:12]) + ("..." if len(rows) > 12 else "")), "table": t,
                            "field": f.replace("_raw", "_id"), "before": "", "after": v, "rule_id": "R72", "note": "filled from case-level source metadata (config.%s)" % ("default_source_id" if f == "source_raw" else "default_location")})


def alias_reviews(recs, ctx, ok, bad, cfg):
    basis = cfg.get("synonym_basis") or {}
    for k, v in sorted(ok.items()):
        rows = [r for r in recs if U.clean_unit_text(r["unit_raw"]) == U.clean_unit_text(k)]
        for r in rows:
            ctx.change(r, "unit", r["unit_raw"], v, "R35", "config.unit_aliases (%s)" % basis.get(k, "no basis given"))
            tagged = any("unknown" in str(x).lower() and "unit" in str(x).lower() for x in (r.get("provenance") or {}).values())
            if tagged or k not in basis:
                # an agent reading of an unrecognised unit is a proposal: the row stays visible but out of statistics
                r["stats_out"] = "unit '%s' read as '%s' by an agent alias%s; pending confirmation" % (
                    r["unit_raw"], v, " on a row labelled as an unknown unit" if tagged else " without a stated basis")
                r.setdefault("rules", []).append("R55")
        if rows:
            ctx.review("R35", [r["row_id"] for r in rows], "unit", "unit spelling resolved by a config alias", "%s -> %s" % (k, v),
                       "confirm the reading of the unit in the paper; basis: %s" % basis.get(k, "none given"), "medium",
                       why="applied: the alias only gives meaning to an unrecognised spelling; the reading is an agent decision, so it is listed")
    for k, why in sorted(bad.items()):
        rows = [r["row_id"] for r in recs if U.clean_unit_text(r["unit_raw"]) == U.clean_unit_text(k)]
        ctx.review("R35", rows, "unit", "config alias rejected: %s" % why, "%s -> %s" % (k, (cfg.get("unit_aliases") or {}).get(k)),
                   "kept in the original unit; treating it as equal needs a stated scientific assumption (put it in agent_notes, not in unit_aliases)", "high")


def config_synonym_reviews(recs, cfg, ctx):
    basis = cfg.get("synonym_basis") or {}
    seen = set()
    for kind, field in (("material", "material_raw"), ("property", "property_raw"), ("context", None)):
        for k, v in sorted((cfg.get(kind + "_synonyms") or {}).items()):
            b = basis.get(k, "")
            if b.startswith("alias defined in"):
                continue  # defined by the paper itself: automatic R41, no review
            if field:
                rows = [r["row_id"] for r in recs if name_key(r[field]) == name_key(k)]
            else:
                rows = [r["row_id"] for r in recs if any(name_key(x) == name_key(k) for x in r["context"].values())]
            sig = (kind, tuple(rows), name_key(v))
            if rows and sig not in seen:
                seen.add(sig)
                ctx.review("R45", rows[:30], kind, "%s synonym applied from config (agent-stated, not auto-detected)" % kind, "%s -> %s" % (k, v),
                           "confirm; stated basis: %s" % (b or "none given"), "low" if b else "medium",
                           why=("applied with the stated basis; a human confirms the identity" if b else "no basis given -> severity medium"))


def doc_aliases(recs, pages, cfg):
    """Author-defined aliases: 'Long name (ABBR)' written in a provided document for two names that both occur
    in the records -> synonym with the page as basis (R41). Config synonyms win."""
    flat = []
    for d, pg in pages.items():
        for i, t in enumerate(pg):
            flat.append(("%s p.%d" % (os.path.basename(d), i + 1), re.sub(r"\s+", " ", t)))
    if not flat:
        return
    for field in ("material", "property"):
        cfgsyn = cfg.setdefault(field + "_synonyms", {})
        basis = cfg.setdefault("synonym_basis", {})
        cnt = {}
        for r in recs:
            if r[field + "_raw"]:
                cnt[r[field + "_raw"]] = cnt.get(r[field + "_raw"], 0) + 1
        nm = sorted(cnt)
        for i, x in enumerate(nm):
            for y in nm[i + 1:]:
                if name_key(x) == name_key(y) or x in cfgsyn or y in cfgsyn:
                    continue
                for where, txt in flat:
                    m = re.search(re.escape(x) + r"\s*\(\s*" + re.escape(y) + r"\s*\)", txt, re.I) or \
                        re.search(re.escape(y) + r"\s*\(\s*" + re.escape(x) + r"\s*\)", txt, re.I)
                    if m:
                        keep, var = (x, y) if (cnt[x], -len(x)) >= (cnt[y], -len(y)) else (y, x)
                        cfgsyn[var] = keep
                        basis[var] = "alias defined in %s: '%s'" % (where, m.group(0)[:80])
                        break


ION = re.compile(r"\((?:i{1,3}|iv|v|vi|vii|\d?[+-])\)|\d?[+-]+$|ions?$")


def choose_targets(recs, cfg):
    targets = {}
    # one micro sign everywhere: a target typed with Greek mu must not create identity 'conversions'
    cfgt = {name_key(k): (v.replace("\u03bc", "\u00b5") if isinstance(v, str) else v) for k, v in (cfg.get("target_units") or {}).items()}
    byp = {}
    for r in recs:
        byp.setdefault(r["property"], []).append(r)
    for p, rs in byp.items():
        if name_key(p) in cfgt:
            targets[p] = (cfgt[name_key(p)], "config.target_units")
            continue
        cnt = {}
        for r in rs:
            if r["unit_obj"] is not None and r["unit_norm"]:
                cnt[r["unit_norm"]] = cnt.get(r["unit_norm"], 0) + 1
        if cnt:
            u = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
            targets[p] = (u, "most frequent recognised unit (%d of %d rows)" % (cnt[u], len(rs)))
    return targets


def context_display(recs, ctx):
    """R46: show condition quantities in the column's dominant unit; r['context'] keeps the raw text for matching."""
    cols = sorted({c for r in recs for c in r["context"]})
    for r in recs:
        r["context_show"] = dict(r["context"])
    for c in cols:
        parsed, cnt = {}, {}
        for r in recs:
            v = r["context"].get(c, "")
            if not v:
                continue
            pv = U.parse_value(v)
            uo = U.parse_unit(pv["unit_text"]) if pv["kind"] == "number" and pv["unit_text"] else None
            if uo is not None and uo.dims:
                parsed[r["row_id"]] = (pv, uo)
                cnt[U.clean_unit_text(pv["unit_text"])] = cnt.get(U.clean_unit_text(pv["unit_text"]), 0) + 1
        if len(cnt) < 2:
            continue
        dom = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        du = U.parse_unit(dom)
        for r in recs:
            if r["row_id"] not in parsed:
                continue
            pv, uo = parsed[r["row_id"]]
            ut = U.clean_unit_text(pv["unit_text"])
            if ut == dom or uo.dim_key() != du.dim_key():
                continue
            try:
                y, k, formula = U.convert(pv["value"], ut, dom)
            except U.UnitError:
                continue
            y = rounded_conversion(y, pv, ut, dom, k)
            shown = "%s %s" % (gfmt(float(y)), dom)
            r["context_show"][c] = shown
            ctx.change(r, "ctx:" + c, r["context"][c], shown, "R46", "%s (display only; raw kept in ctx_raw)" % formula)


def header_unit(r, pages, tgt):
    """Find '<property words> (unit)' in the row's own document (else all documents)."""
    docs = [r["source_doc"]] if r.get("source_doc") in pages else sorted(pages)
    words = [w for w in re.split(r"[\s_]+", r["property_raw"] or r["property"]) if w]
    if not words:
        return None
    pat = re.compile(r"\s+".join(re.escape(w) for w in words) + r"\s*[\(\[]\s*([^\)\]\n]{1,24}?)\s*[\)\]]", re.I)
    tu = unit_of(tgt) if tgt else None
    found = {}
    for d in docs:
        for i, t in enumerate(pages[d]):
            for m in pat.finditer(t):
                u = U.clean_unit_text(m.group(1))
                uo = unit_of(u)
                if uo is not None and uo.dims and (tu is None or uo.dim_key() == tu.dim_key()):
                    found.setdefault(u, "%s p.%d: '%s'" % (os.path.basename(d), i + 1, re.sub(r"\s+", " ", m.group(0))[:70]))
    if len(found) == 1:
        return list(found.items())[0]
    return None


def rounded_conversion(value, parsed, source, target, factor):
    if factor is not None:
        return U.round_sig(value, parsed["sig"])
    # For an affine coordinate the last-place resolution survives a shifted zero.
    exponent = int((parsed.get("plain") or "0").lower().partition("e")[2] or 0)
    places = (parsed.get("decimals") or 0) - exponent
    slope = abs(unit_of(source).factor / unit_of(target).factor)
    return round(value, places - math.floor(math.log10(slope)))


def convert_all(recs, targets, ctx, cfg, pages=None):
    conv_table = {}
    eq = cfg.get("assumed_equivalences") or {}
    for k, spec in sorted(eq.items()):
        rows = [r for r in recs if U.clean_unit_text(r["unit_norm"]) == U.clean_unit_text(k)]
        if not isinstance(spec, dict) or not spec.get("basis") or unit_of(spec.get("equals", "")) is None:
            if rows:
                ctx.review("R37", [r["row_id"] for r in rows], "unit", "assumed equivalence rejected (needs 'equals', 'factor' and a 'basis')", "%s: %s" % (k, spec), "state the assumption with its basis", "high")
            continue
        f = float(spec.get("factor", 1))
        for r in rows:
            pv = r["pv"]
            for key in ("value", "vmin", "vmax", "unc"):
                if pv.get(key) is not None:
                    pv[key] = pv[key] * f
            ctx.change(r, "unit", "%s %s" % (r["value_raw"], r["unit_raw"]), "%s %s" % (gfmt(pv["value"] if pv["value"] is not None else pv["vmin"]), spec["equals"]), "R37",
                       "assumed: 1 %s = %s %s (%s)" % (k, gfmt(f), spec["equals"], spec["basis"]))
            r["unit_norm"] = U.clean_unit_text(spec["equals"])
            r["unit_obj"] = unit_of(r["unit_norm"])
        if rows:
            ctx.review("R37", [r["row_id"] for r in rows], "unit", "converted under a stated assumption", "1 %s = %s %s" % (k, gfmt(f), spec["equals"]),
                       "confirm the assumption (%s)" % spec["basis"], "low")
    for r in recs:
        if r["unit_norm"] == "" and r["pv"]["kind"] in ("number", "range") and pages:
            tgt = targets.get(r["property"], (None, ""))[0]
            hu = header_unit(r, pages, tgt)
            if hu:
                u, where = hu
                ctx.change(r, "unit", "", u, "R36", "recovered from %s" % where)
                ctx.review("R36", [r["row_id"]], "unit", "missing unit recovered from the paper", where, "confirm the header applies to this row", "low")
                r["unit_raw"], r["unit_src"], r["unit_norm"], r["unit_obj"] = u, "document header", u, unit_of(u)
    for r in recs:
        pv = r["pv"]
        r.update(value=None, value_min=None, value_max=None, unit="", factor=None, value_full=None, si=None)
        tgt = targets.get(r["property"], (None, ""))[0]
        has_num = pv["kind"] in ("number", "range")
        if not has_num:
            r["unit"] = r["unit_norm"]
            continue
        nums = [pv["value"]] if pv["kind"] == "number" else [pv["vmin"], pv["vmax"]]
        if r["unit_norm"] == "":
            tu = unit_of(tgt) if tgt else None
            if tu is not None and tu.dims:
                ctx.review("R34", [r["row_id"]], "unit", "unit missing for a dimensioned property",
                           "value %s, property '%s' uses %s elsewhere" % (r["value_raw"], r["property"], tgt),
                           "read the unit from the source; not guessed", "high")
                r["rules"].append("R34")
            r["unit"] = ""
            out = nums
        elif r["unit_obj"] is None:
            ctx.review("R32", [r["row_id"]], "unit", "unit not recognised", r["unit_raw"],
                       "add to config.unit_aliases if it is a spelling of a known unit; otherwise keep unconverted", "high")
            r["rules"].append("R32")
            r["unit"] = r["unit_norm"]
            out = nums
        elif tgt and tgt != r["unit_norm"]:
            try:
                out, k, formula = [], None, ""
                for x in nums:
                    y, k, formula = U.convert(x, r["unit_norm"], tgt)
                    out.append(y)
                r["factor"] = k
                r["unit"] = tgt
                key = (r["unit_norm"], tgt)
                ent = conv_table.setdefault(key, {"from_unit": r["unit_norm"], "to_unit": tgt, "factor": k, "formula": formula, "rows": 0})
                ent["rows"] += 1
                full = out
                out = [rounded_conversion(y, pv, r["unit_norm"], tgt, k) for y in out]
                r["value_full"] = full
                if pv.get("unc") is not None:
                    raw_unc = pv["unc"]
                    slope = abs(r["unit_obj"].factor / unit_of(tgt).factor)
                    pv["unc"] = raw_unc * slope
                    ctx.change(r, "uncertainty", gfmt(raw_unc) + " " + r["unit_norm"],
                               gfmt(pv["unc"]) + " " + tgt, "R31",
                               "An absolute uncertainty is a difference. Multiply by the unit slope %s." % gfmt(slope))
                ctx.change(r, "value+unit", "%s %s" % (r["value_raw"], r["unit_raw"]), "%s %s" % (" .. ".join(gfmt(y) for y in out), tgt), "R31",
                           "%s; source precision retained; unrounded %s" % (formula, " .. ".join("%.10g" % y for y in full)))
            except U.UnitError as e:
                ctx.review("R33", [r["row_id"]], "unit", "cannot convert to the property's target unit", "%s -> %s (%s)" % (r["unit_raw"], tgt, e),
                           "needs a scientific decision (different quantity or basis); left in original unit", "high")
                r["rules"].append("R33")
                r["unit"] = r["unit_norm"]
                out = nums
        else:
            r["unit"] = r["unit_norm"]
            out = nums
        r["tv"] = list(r["value_full"] or out)
        if pv["kind"] == "number":
            r["value"] = out[0]
        else:
            r["value_min"], r["value_max"] = out[0], out[1]
        uo = unit_of(r["unit"]) if r["unit"] else None
        if uo is not None and uo.kind != "affine":
            r["si"] = [x * uo.factor for x in (r["value_full"] or out)]
        elif uo is not None:
            r["si"] = [x * uo.factor + uo.offset for x in (r["value_full"] or out)]
        else:
            r["si"] = list(out)
        r["si_dims"] = uo.dim_key() if uo is not None else ("raw", r["unit"])
    return conv_table


def bounds_check(recs, ctx, cfg):
    bnd = {name_key(k): v for k, v in (cfg.get("bounds") or {}).items()}
    byp = {}
    for r in recs:
        if r["si"] is None:
            continue
        uo = unit_of(r["unit"]) if r["unit"] else None
        vals = [x for x in ([r["value"]] if r["value"] is not None else [r["value_min"], r["value_max"]]) if x is not None]
        why = None
        b = bnd.get(name_key(r["property"]))
        if b and vals:
            lo, hi = b[0], b[1]
            if any((lo is not None and x < lo) or (hi is not None and x > hi) for x in vals):
                why = "outside config bounds %s" % b
        if not why and uo is not None:
            dk = dict(uo.dims)
            if dk and set(dk) <= {"L", "M", "N", "T"} and any(v > 0 for v in dk.values()) and all(v > 0 for k2, v in dk.items() if k2 != "L") and any(x < 0 for x in r["si"]):
                why = "negative value for a non-negative quantity (%s)" % r["unit"]
            if dk == {"Th": 1} and any(x < 0 for x in r["si"]):
                why = "temperature below absolute zero"
            if (not dk or set(dk) <= {"frac_mass", "frac_atom", "frac_vol", "frac_mol"}) and r["unit"] and re.search(r"%", r["unit"]) and any(x < 0 or x > 100 for x in vals):
                why = "fraction outside 0-100 %"
        if why:
            ctx.review("R60", [r["row_id"]], "value", why, "%s %s" % (r["value_raw"], r["unit_raw"]), "check the source value and unit", "high")
            r["rules"].append("R60")
        if r["value"] is not None and r["value"] > 0:
            byp.setdefault((r["property"], r["si_dims"]), []).append(r)
    for _, rs in byp.items():
        if len(rs) < 3:
            continue
        xs = sorted(r["si"][0] for r in rs)
        med = xs[len(xs) // 2]
        if med <= 0:
            continue
        for r in rs:
            ratio = r["si"][0] / med
            if ratio >= 500 or ratio <= 0.002:
                ctx.review("R61", [r["row_id"]], "value", "magnitude outlier vs property median (x%.3g)" % ratio,
                           "%s %s (median %s in SI)" % (r["value_raw"], r["unit_raw"], gfmt(med)),
                           "possible prefix/unit slip; verify in the source, never auto-corrected", "medium")
                r["rules"].append("R61")


def ctx_cmp(a, b):
    """'same' | 'missing' (one side empty somewhere, rest equal) | 'different'"""
    st = "same"
    keys = sorted(set(a["context"]) | set(b["context"]))
    for k in keys:
        x, y = a["context"].get(k, ""), b["context"].get(k, "")
        if x.lower() in U.MISSING_DEFAULT:
            x = ""
        if y.lower() in U.MISSING_DEFAULT:
            y = ""
        if x == y:
            continue
        if not x or not y:
            st = "missing"
            continue
        if name_key(x) == name_key(y):
            continue
        px, py = U.parse_value(x), U.parse_value(y)
        if px["kind"] == py["kind"] == "number":
            ux, uy = U.parse_unit(px["unit_text"]), U.parse_unit(py["unit_text"])
            if ux and uy and ux.dim_key() == uy.dim_key():
                sx = px["value"] * ux.factor + (ux.offset or 0 if ux.kind == "affine" else 0)
                sy = py["value"] * uy.factor + (uy.offset or 0 if uy.kind == "affine" else 0)
                tol = 0.2 if ux.dim_key() == (("Th", 1.0),) or ux.dim_key() == (("Th", 1),) else 1e-6 * max(abs(sx), abs(sy), 1e-300)
                if abs(sx - sy) <= tol:
                    continue
        return "different"
    la, lb = loc_key(a["source_location"]), loc_key(b["source_location"])
    if la and lb and la != lb:
        return "location" if st == "same" else "different"
    if bool(la) != bool(lb) and st == "same":
        st = "missing"
    return st


def val_cmp(a, b):
    if a["si"] is None or b["si"] is None:
        if a["si"] is None and b["si"] is None and a["pv"]["kind"] == b["pv"]["kind"] and a["pv"]["kind"] in ("missing", "below_detection"):
            return "same"
        return "missing"
    if a["si_dims"][:1] == ("raw",) or b["si_dims"][:1] == ("raw",):
        if a["si_dims"] == b["si_dims"] and a["si"] == b["si"]:
            return "same"
        return "unknown"
    if a["si_dims"] != b["si_dims"]:
        return "unknown"  # different dimensions: not comparable without outside data
    if a["pv"]["qualifier"] != b["pv"]["qualifier"] or len(a["si"]) != len(b["si"]):
        return "different"
    if all(math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-300) for x, y in zip(a["si"], b["si"])):
        return "same"
    n = min(a["pv"]["sig"] or 15, b["pv"]["sig"] or 15)
    if all(U.round_sig(x, n) == U.round_sig(y, n) for x, y in zip(a.get("tv") or a["si"], b.get("tv") or b["si"])):
        return "precision"
    return "different"


def dedupe(recs, ctx):
    for r in recs:
        r["source_id"] = doi_key(r["source_raw"]) if re.search(r"10\.\d{4,}/", r["source_raw"]) else (r.get("source_doi") or nfkc(r["source_raw"]))
        r["dup"] = "unique"
        r["dup_of"] = ""
    groups = {}
    for r in recs:
        groups.setdefault((r["source_id"].lower(), r["material"].lower(), r["property"].lower()), []).append(r)
    parent = {r["row_id"]: r["row_id"] for r in recs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    by_id = {r["row_id"]: r for r in recs}
    conflicts, candidates, repeats = [], [], 0
    r51, repeat_groups = {}, {}

    def located(r):
        return (r.get("evidence") or {}).get("status") in ("located", "located_ambiguous", "located_converted")
    for gk, rs in sorted(groups.items()):
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                a, b = rs[i], rs[j]
                c, v = ctx_cmp(a, b), val_cmp(a, b)
                if c == "same" and v == "same":
                    parent[find(b["row_id"])] = find(a["row_id"])
                elif c == "same" and v == "different":
                    conflicts.append((a, b))
                elif c in ("same", "missing", "location") and v in ("same", "precision") and (located(a) or located(b)):
                    parent[find(b["row_id"])] = find(a["row_id"])
                    ev = (a if located(a) else b)["evidence"]
                    why = {"missing": "a condition/location missing on one side", "location": "location wording differs"}.get(c, "equal at the coarser precision")
                    r51[b["row_id"]] = r51[a["row_id"]] = "%s; value found in %s p.%s" % (why, ev.get("doc"), ev.get("best_page"))
                elif (c == "same" and v in ("precision", "missing", "unknown")) or (c in ("missing", "location") and v in ("same", "precision", "unknown")):
                    candidates.append((a, b, c, v))
                elif c == "different":
                    repeats += 1
                    g = repeat_groups.setdefault(gk, {"rows": set(), "fields": set()})
                    g["rows"].update((a["row_id"], b["row_id"]))
                    for k in set(a["context"]) | set(b["context"]):
                        if name_key(a["context"].get(k, "")) != name_key(b["context"].get(k, "")):
                            g["fields"].add(k)
    clusters = {}
    for r in recs:
        clusters.setdefault(find(r["row_id"]), []).append(r)
    order = {r["row_id"]: k for k, r in enumerate(recs)}
    dup_groups = []
    for root, rs in clusters.items():
        if len(rs) < 2:
            continue
        rs.sort(key=lambda r: (-completeness(r), order[r["row_id"]]))
        rep = rs[0]
        rep["dup"] = "representative"
        for o in rs[1:]:
            o["dup"] = "duplicate"
            o["dup_of"] = rep["row_id"]
            if o["row_id"] in r51:
                ctx.change(o, "include_in_stats", "1", "0", "R51", "paper-supported duplicate of %s (%s)" % (rep["row_id"], r51[o["row_id"]]))
            else:
                ctx.change(o, "include_in_stats", "1", "0", "R50", "duplicate of %s (same source/material/property/context/value)" % rep["row_id"])
        dup_groups.append({"group": "D%03d" % (len(dup_groups) + 1), "representative": rep["row_id"], "duplicates": [o["row_id"] for o in rs[1:]],
                           "key": "source=%s | material=%s | property=%s | context=%s | value=%s %s" % (rep["source_id"], rep["material"], rep["property"],
                                  json.dumps(rep["context"], ensure_ascii=False), fmt_val(rep), rep["unit"]),
                           "raw_forms": sorted(set("%s %s" % (o["value_raw"], o["unit_raw"]) for o in rs)),
                           "decision": ("merged for statistics (%s); rows kept in cleaned_table with include_in_stats=0" % ("R51 paper-supported: " + "; ".join(sorted({r51[o["row_id"]] for o in rs[1:] if o["row_id"] in r51})) if any(o["row_id"] in r51 for o in rs[1:]) else "R50"))})
    for a, b in conflicts:
        def evs(r):
            e = r.get("evidence") or {}
            if e.get("status") in ("located", "located_ambiguous", "located_converted"):
                return "%s found in %s p.%s" % (r["row_id"], e["doc"], e["best_page"])
            if e.get("status") == "not_located":
                return "%s NOT found in %s" % (r["row_id"], e["doc"])
            return "%s: no document to check" % r["row_id"]
        ctx.review("R52", sorted({a["row_id"], b["row_id"]}), "value", "conflicting values for the same source/material/property/context",
                   "%s %s vs %s %s" % (a["value_raw"], a["unit_raw"], b["value_raw"], b["unit_raw"]),
                   "both kept; adjudicate from the paper (literal conversion cannot decide). Document check: %s; %s" % (evs(a), evs(b)), "high")
        for r in (a, b):
            if r["dup"] == "unique":
                r["dup"] = "conflict"
            if "R52" not in r["rules"]:
                r["rules"].append("R52")
    seen_pairs = set()
    for a, b, c, v in candidates:
        pk = frozenset((find(a["row_id"]), find(b["row_id"])))
        if len(pk) < 2 or pk in seen_pairs:
            continue
        seen_pairs.add(pk)
        what = {"missing": "context/location missing on one side", "location": "different stated location"}.get(c, "")
        what = what or {"precision": "values equal only at the coarser precision", "missing": "value missing on one side",
                        "unknown": "unit unrecognised or of another dimension on one side, values not comparable"}.get(v, v)
        ctx.review("R53", sorted({a["row_id"], b["row_id"]}), "row", "candidate duplicate (%s)" % what,
                   "%s %s [%s] vs %s %s [%s]" % (a["value_raw"], a["unit_raw"], a["source_location"], b["value_raw"], b["unit_raw"], b["source_location"]),
                   "not merged; confirm whether this is the same measurement", "medium")
        for r in (a, b):
            if r["dup"] == "unique":
                r["dup"] = "candidate"
            if "R53" not in r["rules"]:
                r["rules"].append("R53")
        if v in ("same", "precision") and a["si"] is not None and b["si"] is not None:
            keep, drop = sorted((a, b), key=lambda r: (-completeness(r), -(1 if (r.get("evidence") or {}).get("status") in ("located", "located_ambiguous", "located_converted") else 0), order[r["row_id"]]))
            if drop["dup"] != "duplicate" and not drop.get("stats_out"):
                drop["dup"] = "probable_duplicate"
                drop["dup_of"] = keep["row_id"]
                drop["stats_out"] = "probable duplicate of %s (%s), pending confirmation" % (keep["row_id"], what)
    # conflicts: a value the source document does not contain, while its counterpart is found there
    for a, b in conflicts:
        sa, sb = [(r.get("evidence") or {}).get("status") for r in (a, b)]
        for x, y, sx, sy in ((a, b, sa, sb), (b, a, sb, sa)):
            if sx == "not_located" and sy in ("located", "located_ambiguous", "located_converted") and not x.get("stats_out"):
                x["stats_out"] = "conflicts with %s and its value is not found in the source document" % y["row_id"]
    for gk, g in sorted(repeat_groups.items())[:40]:
        rows = sorted(x for x in g["rows"] if by_id[x]["dup"] not in ("duplicate", "probable_duplicate"))
        if len(rows) < 2:
            continue
        ctx.review("R56", rows[:30], "row", "repeat measurements kept as separate rows (not duplicates)",
                   "%s / %s; differing condition(s): %s" % (by_id[rows[0]]["material"], by_id[rows[0]]["property"], ", ".join(sorted(g["fields"])) or "location"), "decision record, no action needed unless the conditions are wrong", "info", why="decision record (rows already merged as duplicates are not listed)")
    cens = [r["row_id"] for r in recs if r["pv"]["kind"] == "below_detection" and r.get("nd_meaning") != "not_determined"]
    if cens:
        ctx.review("R56", cens[:30], "value", "censored values (below detection) kept empty with qualifier 'nd'",
                   ", ".join("%s='%s'" % (r["row_id"], r["value_raw"]) for r in recs if r["row_id"] in cens)[:200],
                   "if the paper states a detection limit, report it in agent_notes; check the legend for what each token means; the value is never filled", "info", why="decision record")
    return dup_groups, len(conflicts), len(candidates), repeats


ND_TOKENS = {"nd", "n.d.", "n.d", "n. d."}


def nd_meaning(recs, pages, ctx):
    """R21: 'n.d.' means either 'not detected' (censored) or 'not determined' (never measured). Read the row's own
    document for the phrase that settles it; the cell stays empty either way, only the label and review text change."""
    for r in recs:
        if r["pv"]["kind"] != "below_detection" or str(r["value_raw"]).strip().lower() not in ND_TOKENS:
            continue
        docs = [pages[r["source_doc"]]] if r.get("source_doc") in pages else list(pages.values())
        txt = " ".join(" ".join(p) for p in docs).lower()
        det = re.search(r"not\s+determined|could\s+not\s+be\s+determined|nicht\s+bestimmt|未测定|未确定", txt)
        dtc = re.search(r"not\s+detected|below\s+(the\s+)?(detection|quantification)|nicht\s+nachweisbar|未检出", txt)
        if det and not dtc:
            r["nd_meaning"] = "not_determined"
            ctx.review("R21", [r["row_id"]], "value", "'n.d.' read as NOT DETERMINED (no measurement), not as a censored value",
                       "%s='%s'; document says '%s'" % (r["row_id"], r["value_raw"], det.group(0)),
                       "report as not measured; never use as a below-detection bound", "low",
                       why="the meaning comes from the paper's wording, not from the token")
        else:
            r["nd_meaning"] = "ambiguous" if det else "not_detected"
            ctx.review("R21", [r["row_id"]], "value", "'n.d.' is ambiguous (not detected vs not determined)",
                       "%s='%s'; document wording: %s" % (r["row_id"], r["value_raw"], "both phrases present" if det else ("'%s'" % dtc.group(0) if dtc else "no legend found")),
                       "confirm the meaning from the table legend; the cell stays empty", "low",
                       why="the token alone does not settle the meaning")


LIMIT_RE = re.compile(r"(?i)\b(LLOQ|LOQ|LOD|MDL|limit of (?:quantification|quantitation|detection))\b[^.\n;]{0,60}?(?<![0-9.,])([0-9]+(?:[.,][0-9]+)?)\s*((?:[µμu]|n|m|p)?(?:g|mol|M|L)(?:\s*/\s*(?:[µμum]?L|kg|g|mL|dL))?|%|ppm|ppb)?")


def censored_bounds(recs, pages, ctx, targets):
    """R26/R21 statistics guard for censored values: '> x' / '< x' / '< LOQ' are bounds, not points. The bound moves
    to value_min/value_max, the point value stays empty and the row is held out of point statistics (R55).
    A '< LOQ'-type token gets its numeric bound only when the row's own document states that limit; the sentence is
    logged as the basis. 'n.d.' read as not determined is held out without a bound."""
    import scoped_limits
    registry={path:scoped_limits.collect(pg,LIMIT_RE) for path,pg in pages.items()}
    labels_by_source={}
    for record in recs:
        key=record.get("source_doc") or record["source_raw"]
        labels_by_source.setdefault(key,set()).update(scoped_limits.labels(record))
    for r in recs:
        q = (r["pv"].get("qualifier") or "").strip()
        kind = r["pv"]["kind"]
        if kind == "missing":
            if not r.get("stats_out") and r["dup"] != "duplicate":
                r["stats_out"] = "value missing in the extraction (kept empty, nothing imputed)"
            continue
        if kind == "number" and q in (">", ">=", "≥", "<", "<=", "≤") and r.get("value") is not None:
            b = r["value"]
            if q in (">", ">=", "≥"):
                r["cens"] = {"kind": "censored_above", "vmin": b, "vmax": None}
            else:
                r["cens"] = {"kind": "censored_below", "vmin": None, "vmax": b}
            ctx.change(r, "value", r["value_raw"], "bound %s %s (point value empty)" % (q, gfmt(b)), "R26",
                       "censored value: the bound goes to value_%s, never used as a point value" % ("min" if q.startswith((">", "≥")) else "max"))
            if not r.get("stats_out") and r["dup"] != "duplicate":
                r["stats_out"] = "censored (%s %s %s): bound only, not a point value" % (q, gfmt(b), r.get("unit") or "")
        elif kind == "below_detection":
            if r.get("nd_meaning") == "not_determined":
                if not r.get("stats_out") and r["dup"] != "duplicate":
                    r["stats_out"] = "not determined in the source (no measurement)"
                continue
            r["cens"] = {"kind": "censored_below", "vmin": None, "vmax": None}
            raw = str(r["value_raw"]).lower()
            doc=r.get("source_doc")
            if doc and doc not in registry:
                matching=[k for k in registry if os.path.basename(k)==os.path.basename(doc)]
                doc=matching[0] if len(matching)==1 else None
            elif not doc and len(registry)==1:
                doc=next(iter(registry))
            want="q" if ("loq" in raw or "bql" in raw or "blq" in raw or "quant" in raw) else ("d" if ("lod" in raw or "detect" in raw or "dl" in raw) else "")
            target=targets.get(r["property"], (None,""))[0] or r["unit"]
            if target and unit_of(target) is not None and r.get("unit_obj") and U.same_dims(unit_of(target),r["unit_obj"]):
                r["unit"]=target
            key=r.get("source_doc") or r["source_raw"]
            hit=scoped_limits.choose(registry.get(doc,[]),r,labels_by_source[key],want,r["unit"],U.convert) if want and doc else None
            if hit:
                value,page,quote=hit
                r["cens"]["vmax"]=value
                ctx.change(r,"value_max",r["value_raw"],"< %s %s" % (gfmt(value),r["unit"]),"R21",
                           "source %s p.%d: %s" % (os.path.basename(doc),page,quote[:240]))
            elif want:
                ctx.review("R21",[r["row_id"]],"value_max","no unique compatible detection or quantification limit",
                           r["source_location"],"Locate the threshold for this analyte, matrix and method in the source; upper bound remains unknown.","high")
            if not r.get("stats_out") and r["dup"] != "duplicate":
                r["stats_out"] = "censored below %s: no point value" % (("the stated limit (< %s %s)" % (gfmt(r["cens"]["vmax"]), r["unit"])) if r["cens"]["vmax"] is not None else "detection/quantification")


def range_hints(recs, pages, ctx):
    """R60 items get the document line that names the same material, so the reviewer sees the paper's value next to
    the flagged one (a place to look; nothing is replaced)."""
    for q in ctx.reviews:
        if q["rule_id"] != "R60" or len(q["row_ids"]) != 1:
            continue
        r = next((x for x in recs if x["row_id"] == q["row_ids"][0]), None)
        if r is None or not pages:
            continue
        h = doc_hint(r, pages)
        if h:
            q["suggestion"] = "check the source line %s; replace only after a human confirms (never auto-corrected)" % h


def completeness(r):
    return sum(1 for x in (r["source_raw"], r["source_location"], r["material_raw"], r["property_raw"], r["value_raw"], r["unit_raw"]) if x) + \
        sum(1 for v in r["context"].values() if v)


def fmt_val(r):
    if r["value"] is not None:
        return gfmt(r["value"])
    if r["value_min"] is not None:
        return "%s..%s" % (gfmt(r["value_min"]), gfmt(r["value_max"]))
    return ""


# ------------------------------------------------------------------ outputs
def write_csv(path, rows, cols):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: gfmt(r.get(c)) if not isinstance(r.get(c), (list, dict)) else json.dumps(r.get(c), ensure_ascii=False) for c in cols})


# Contract key name -> result block. Checked top to bottom, so names that say what the block is about (changes, duplicates,
# units, gaps, review items ...) are tested before the generic container words (table, records, data).
CONTRACT_RULES = [
    (r"(^|_)(clean|cleaned|standardi[sz]ed|normali[sz]ed|harmoni[sz]ed|converted|merged|dedup|deduplicated|deduped)_"
     r"(table|records?|data|dataset|rows?|entries|values?)$|清洗后|去重后|标准化后", "cleaned_records"),
    (r"missing.*(conflict|anomal|outlier|error)|(conflict|anomal|outlier|error).*missing|缺失.*(冲突|异常)|(冲突|异常).*缺失", "anomalies"),
    (r"missing|gaps?($|_)|缺失|缺项", "missing_values"),
    (r"conflict|contradict|冲突|矛盾", "conflicts"),
    (r"dup|merge(?!d)|重复|合并|去重", "duplicates"),
    (r"exclu|removed|held_out|dropped|剔除|排除", "excluded_records"),
    (r"review|pending|confirm(?!ed)|manual|human|unresolved|flagged|待确认|人工|复核|待处理", "review_queue"),
    (r"units?($|_)|convert|conversion|换算|单位", "unit_conversions"),
    (r"change|logs?($|_)|audit|history|变更|修改|日志", "change_log"),
    (r"anomal|exception|outlier|error|异常|越界", "anomalies"),
    (r"evidence|trace|provenance|lineage|证据|溯源|追溯", "provenance"),
    (r"map|field|column|字段|映射", "field_mapping"),
    (r"synonym|alias|names?($|_)|同义|别名|名称|归一", "synonyms"),
    (r"rule|规则", "rules_applied"),
    (r"source|location|来源|出处", "provenance"),
    (r"summary|report|overview|statistics?($|_(?!table|record|row|data))|摘要|报告|统计(?!表|数据)", "summary"),
    (r"clean|standard|normal|table|record|dataset|data|清洗|标准|数据|记录|统计表", "cleaned_records"),
]


def contract_fill(contract, bundle):
    """Fill every output_contract key from the bundle; unknown keys get a pointer + an uncertainty."""
    out, unfilled = {}, []
    for k in (contract or {}):
        if k in ("case_id", "status", "result", "claims", "uncertainties"):
            continue
        hk = re.sub(r"[\s\-]+", "_", re.sub(r"(?<=[a-z])(?=[A-Z])", "_", str(k))).lower()
        hit = next((target for pat, target in CONTRACT_RULES if re.search(pat, hk)), None)
        if hit and hit in bundle:
            out[k] = bundle[hit]
        else:
            out[k] = {"see": "result", "note": "filled by agent_notes.json or see result.*"}
            unfilled.append(k)
    return out, unfilled


CAP_BYTES = 90000
SLIM_COLS = ("row_id", "include_in_stats", "stats_exclusion_reason", "dup_status", "duplicate_of", "source_id", "source_location",
             "material", "property", "value", "value_min", "value_max", "qualifier", "uncertainty", "unit", "value_raw", "unit_raw",
             "rule_ids", "evidence_page")


def cap_result(res, result, rows_out):
    """Keep result.json under CAP_BYTES: first slim inline records to the key columns, then shorten inline lists.
    The CSV files always hold everything; every shortened block says so."""
    def size():
        return len(json.dumps(res, ensure_ascii=False, indent=1).encode("utf-8"))
    if size() <= CAP_BYTES:
        return res
    slim = [{k: r.get(k) for k in SLIM_COLS} for r in rows_out]
    for k, v in list(res.items()):
        if isinstance(v, list) and v and isinstance(v[0], dict) and "clean_id" in v[0]:
            res[k] = slim[:len(v)]
    if isinstance(result.get("cleaned_records"), list):
        result["cleaned_records"] = slim[:len(result["cleaned_records"])]
    for n in (200, 120, 60, 30):
        if size() <= CAP_BYTES:
            break
        for holder in (res, result):
            for k, v in list(holder.items()):
                if isinstance(v, list) and len(v) > n and k not in ("uncertainties",):
                    mark = {"truncated": True, "shown": n, "total": len(v), "full_list": "see the CSV files in /app/output"}
                    if k == "claims":
                        mark.update(kind="truncation_note", statement="%d further row-level claims are in change_log.csv" % (len(v) - n),
                                    evidence="change_log.csv / cleaned_table.csv", source_id="all sources", location="/app/output")
                    holder[k] = v[:n] + [mark]
    return res


def doc_hint(rec, pages):
    """Where a human can look up a missing value: first document line that names the row's material (whole word);
    returns 'doc p.N: <line>' or ''. Never returns or fills a number."""
    mat = nfkc(rec.get("material_raw") or "")
    if len(mat) < 2:
        return ""
    cand = [(rec["source_doc"], pages[rec["source_doc"]])] if rec.get("source_doc") in pages else sorted(pages.items())
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(mat) + r"(?![A-Za-z0-9])", re.I)
    loc = nfkc(rec.get("source_location") or "")
    lab = re.match(r"\s*([A-Za-z\u00c0-\u024f.]+\s*[A-Z]?[0-9]+[a-z]?)", loc)
    lab = re.sub(r"\s+", " ", lab.group(1)).lower() if lab else ""
    best = None
    for d, pg in cand:
        for i, p in enumerate(pg):
            on_lab = bool(lab) and lab in re.sub(r"\s+", " ", p.lower())
            for line in p.splitlines():
                if not pat.search(line):
                    continue
                nums = len(re.findall(r"[0-9]+(?:[.,][0-9]+)?", line))
                ln = re.sub(r"\s+", " ", line).strip().strip("|").strip()
                if not nums and not (on_lab and pat.match(ln)):
                    continue
                score = (3 if pat.match(ln) else 0) + min(nums, 3) + (4 if on_lab else 0)
                if best is None or score > best[0]:
                    best = (score, "%s p.%d: '%s'" % (os.path.basename(d), i + 1, ln[:140]))
    if best:
        return best[1]
    return ""


def missing_reviews(recs, pages, ctx):
    """R20 review items: every empty value is listed for a human (kept empty, never imputed),
    with a document line naming the same material when one exists (a place to look, not a value)."""
    gaps = [r for r in recs if r["pv"]["kind"] == "missing" and r.get("dup") not in ("duplicate", "probable_duplicate")]
    if len(gaps) > max(5, len(recs) // 2):  # mostly empty: a mapping problem, not row gaps -> one item
        ctx.review("R20", [r["row_id"] for r in gaps[:40]], "value", "most value cells are empty (%d of %d rows)" % (len(gaps), len(recs)),
                   "check that the value column is mapped (field_map)", "fix the mapping and re-run; nothing is imputed", "high",
                   why="too many gaps for row-level review")
        return
    for r in gaps:
        kind = "missing"
        hint = doc_hint(r, pages) if pages else ""
        where = (r.get("source_location") or "no location") + ((" | check " + hint) if hint else "")
        ctx.review("R20", [r["row_id"]], "value", "value missing in the extraction; kept empty (nothing imputed)",
                   "raw '%s' | %s" % (r["value_raw"], where), "a human may fill it from the paper and re-run; the tool never fills it", "low",
                   why="filling needs reading the paper cell; an extracted gap is not evidence of a value")


def verification(recs, rows_out, ctx, dup_groups):
    """Pre-defined 'computed correctly' criteria checked on this run's own output (A1-A7), and the same input read
    by a literal pass (float(raw), exact-string dedup, units as written) to show what the rules changed (B1-B6)."""
    byid = {r["row_id"]: r for r in recs}
    acc = []

    def add(cid, crit, bad, n, detail=""):
        acc.append({"id": cid, "criterion": crit, "checked": n, "failed": len(bad), "pass": not bad,
                    "failed_rows": bad[:20], "detail": detail})
    add("A1", "every input row appears exactly once in cleaned_table", [] if len(rows_out) == len(recs) else ["count"], len(recs))
    add("A2", "no value where the raw cell is empty (nothing imputed)",
        [r["row_id"] for r in recs if r["pv"]["kind"] == "missing" and r.get("value") is not None], len(recs))
    bad, n = [], 0
    for r in recs:
        if "R31" not in r["rules"] or r["pv"]["kind"] != "number" or r.get("value") is None:
            continue
        n += 1
        try:
            y, factor, _ = U.convert(r["pv"]["value"], r["unit_norm"], r["unit"])
            ok = abs(rounded_conversion(y, r["pv"], r["unit_norm"], r["unit"], factor) - r["value"]) <= 1e-9 * max(1.0, abs(r["value"]))
        except Exception:
            ok = False
        if not ok:
            bad.append(r["row_id"])
    add("A3", "every converted value re-computes from its raw value, unit and formula (independent re-run)", bad, n)
    add("A4", "every logged change cites a documented rule id",
        [c.get("change_id", "?") for c in ctx.changes if c["rule_id"] not in RULES], len(ctx.changes))
    add("A5", "every row held out of statistics states why",
        [x["row_id"] for x in rows_out if x["include_in_stats"] == 0 and not x["stats_exclusion_reason"]], len(rows_out))
    bad = []
    for g in dup_groups:
        mem = [byid[x] for x in [g["representative"]] + list(g["duplicates"]) if x in byid]
        keys = {(name_key(m["source_id"] or m["source_raw"]), name_key(m["material"]), name_key(m["property"])) for m in mem}
        if len(keys) > 1:
            bad.append(g["group"])
    add("A6", "merged duplicates share source, material and property (no cross-source/substance merge)", bad, len(dup_groups))
    add("A7", "every row carries a source id and a location (or is listed in review as R71)",
        [r["row_id"] for r in recs if (not r["source_raw"] or not r["source_location"]) and "R71" not in r["rules"]], len(recs))
    lit_num, unit_mix, dup_missed, mojib = [], [], [], []
    for r in recs:
        raw = r["value_raw"]
        try:
            f = float(raw.replace(" ", "")) if raw else None
        except ValueError:
            f = "unparsed"
        pv = r["pv"]
        if pv["kind"] == "number" and (f == "unparsed" or f is None or abs(f - pv["value"]) > 1e-12 * max(1.0, abs(pv["value"]))):
            lit_num.append(r["row_id"])
        elif pv["kind"] in ("range", "below_detection") and f is not None:
            lit_num.append(r["row_id"])
        if r.get("unit") and U.clean_unit_text(r["unit_raw"]) != U.clean_unit_text(r["unit"]):
            unit_mix.append(r["row_id"])
        if "R00" in r["rules"]:
            mojib.append(r["row_id"])
    for g in dup_groups:
        mem = [byid[x] for x in [g["representative"]] + list(g["duplicates"]) if x in byid]
        sig0 = (mem[0]["material_raw"], mem[0]["property_raw"], mem[0]["value_raw"], mem[0]["unit_raw"]) if mem else None
        dup_missed.extend(m["row_id"] for m in mem[1:] if (m["material_raw"], m["property_raw"], m["value_raw"], m["unit_raw"]) != sig0)
    conf = [q for q in ctx.reviews if q["rule_id"] == "R52"]
    unk = [q["row_ids"][0] for q in ctx.reviews if q["rule_id"] in ("R32", "R33") and q["row_ids"]]
    base = [
        {"id": "B1", "what": "values a literal float(raw) reads wrongly or not at all (locale, thousands, x10^n, ranges, +-, censored)", "rows": lit_num},
        {"id": "B2", "what": "rows whose unit as written differs from the standard unit (a literal table mixes scales)", "rows": unit_mix},
        {"id": "B3", "what": "duplicate rows an exact-string dedup keeps (different spelling/unit/format of one record)", "rows": dup_missed},
        {"id": "B4", "what": "same-key conflicts a literal pass would average or silently keep", "rows": [x for q in conf for x in q["row_ids"]]},
        {"id": "B5", "what": "unknown or incompatible units a literal pass would treat as comparable", "rows": unk},
        {"id": "B6", "what": "mojibake cells a literal pass keeps", "rows": mojib}]
    for b in base:
        b["count"] = len(b["rows"])
        b["rows"] = b["rows"][:30]
    return {"acceptance_checks": acc, "acceptance_passed": sum(1 for x in acc if x["pass"]), "acceptance_total": len(acc),
            "literal_baseline_diff": base,
            "note": "A-checks are fixed criteria computed on this output; B counts are what a literal reading of the same input would get wrong (each row id is in cleaned_table/change_log/review_queue)"}


def cmd_run(a):
    cfg_path = a.config if a.config and os.path.exists(a.config) else os.path.join(a.work, "config.json")
    if not os.path.exists(cfg_path):
        cfg_path = os.path.join(a.work, "config.auto.json")
    cfg = jload(cfg_path) if os.path.exists(cfg_path) else {}
    alias_ok, alias_bad = U.add_aliases(cfg.get("unit_aliases"))
    case, case_dir, tables, docs, texts = discover(a.case)
    os.makedirs(a.out, exist_ok=True)
    ctx = Ctx()
    recs = build_records(tables, cfg, ctx)
    for t in tables:
        if t.get("encoding") not in (None, "utf-8", "utf-8-sig", "xlsx") and t["rows"]:
            ctx.changes.append({"row_id": "all rows of %s" % t["id"], "table": t["id"], "field": "(file encoding)", "before": "bytes",
                                "after": "decoded as %s" % t["encoding"], "rule_id": "R00", "note": "%s is not valid UTF-8; decoded with fallback %s - check non-ASCII symbols" % (os.path.basename(str(t["origin"])), t["encoding"])})
    contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
    if not recs:
        res = {k: None for k in contract}
        res.update(case_id=case.get("case_id"), status="input_error",
                   result={"error": "no record rows found", "tables_seen": [{"id": t["id"], "origin": t["origin"], "rows": len(t["rows"]), "error": t.get("error")} for t in tables]},
                   claims=[], uncertainties=["no extractable record table in the input; nothing was cleaned or invented"])
        json.dump(res, open(os.path.join(a.out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("NO RECORDS: wrote input_error result.json")
        return
    process_values(recs, cfg, ctx)
    alias_reviews(recs, ctx, alias_ok, alias_bad, cfg)
    docs_cfg = cfg.get("documents") or docs
    pages = {}
    for d in docs_cfg:
        if os.path.isfile(d):
            pages[d] = doc_pages(d)
    smap = find_sources(case, case_dir)
    for k, v in (cfg.get("source_map") or {}).items():
        smap.setdefault(k, {}).update(v)
    for d, pg in pages.items():  # a document that prints a source's DOI belongs to that source
        txt = " ".join(pg[:3]).lower()
        for k, v in smap.items():
            if v.get("doi") and "document" not in v and v["doi"] in txt:
                v["document"] = d
    for r in recs:
        e = smap.get(r["source_raw"]) or {}
        r["source_doc"] = e.get("document")
        r["source_doi"] = e.get("doi", "")
    doc_aliases(recs, pages, cfg)
    names(recs, cfg, ctx, "material", "material")
    names(recs, cfg, ctx, "property", "property")
    config_synonym_reviews(recs, cfg, ctx)
    context_syn(recs, cfg, ctx)
    targets = choose_targets(recs, cfg)
    conv = convert_all(recs, targets, ctx, cfg, pages)
    bounds_check(recs, ctx, cfg)
    context_display(recs, ctx)
    located = 0
    for r in recs:
        r["evidence"] = None
        cand = [(r["source_doc"], pages[r["source_doc"]])] if r.get("source_doc") in pages else sorted(pages.items())
        if not literal_variants(r["value_raw"]):
            r["evidence"] = {"status": "no_literal"} if pages else None
            continue
        for d, pg in cand:
            loc = locate(r, pg, os.path.basename(d))
            if loc and loc["status"] != "not_located":
                r["evidence"] = loc
                break
            if loc and r["evidence"] is None:
                r["evidence"] = loc
        if r["evidence"] and r["evidence"].get("status") in ("not_located", "located_ambiguous") and r.get("value") is not None:
            weak = r["evidence"]["status"] == "located_ambiguous"
            alt = dict(r, value_raw=gfmt(r["value"]), unit_raw=r.get("unit") or "")
            for d, pg in cand:
                loc = locate(alt, pg, os.path.basename(d))
                if loc and (loc["status"] == "located" if weak else loc["status"] != "not_located"):
                    loc["status"] = "located_converted"
                    r["evidence"] = loc
                    break
        if r["evidence"] and r["evidence"]["status"] != "not_located":
            located += 1
            r["rules"].append("R70")
    # R61 is a heuristic: when the raw literal itself is printed in the row's source document, the outlier is the
    # paper's own spread, not a prefix slip; keep the record but downgrade it to an info item.
    by_row = {r["row_id"]: r for r in recs}
    for q in ctx.reviews:
        if q["rule_id"] != "R61" or len(q["row_ids"]) != 1:
            continue
        ev = (by_row.get(q["row_ids"][0]) or {}).get("evidence") or {}
        if ev.get("status") == "located":
            q["severity"] = "info"
            q["suggestion"] = "literal found in the source (%s p.%s); outlier kept as reported, no action unless the unit is wrong" % (ev.get("doc", ""), ev.get("best_page", "?"))
    nd_meaning(recs, pages, ctx)
    dup_groups, n_conf, n_cand, n_rep = dedupe(recs, ctx)
    missing_reviews(recs, pages, ctx)
    censored_bounds(recs, pages, ctx, targets)
    range_hints(recs, pages, ctx)
    # provenance
    for r in recs:
        if not r["source_raw"] or not r["source_location"]:
            r["rules"].append("R71")
    miss_src = [r["row_id"] for r in recs if not r["source_raw"]]
    miss_loc = [r["row_id"] for r in recs if not r["source_location"]]
    if miss_src and len(miss_src) < len(recs):
        ctx.review("R71", miss_src[:40], "source_id", "row lacks source id", "%d rows" % len(miss_src), "fill from the extraction batch metadata", "medium")
    if miss_src and len(miss_src) == len(recs):
        ctx.review("R71", [], "source_id", "no row carries a source id", "all %d rows" % len(recs), "set config.default_source_id from case metadata if the case names the paper", "medium")
    if miss_loc and len(miss_loc) == len(recs):
        ctx.review("R71", [], "source_location", "no row carries a page/table location", "all %d rows" % len(recs), "set config.default_location if the case names the table", "low")
    if miss_loc and len(miss_loc) < len(recs):
        ctx.review("R71", miss_loc[:40], "source_location", "row lacks page/table location", "%d rows" % len(miss_loc), "locate in the paper", "low")
    # ---- tables
    for r in recs:
        hs = set(r["rules"]) & {"R32", "R33", "R34", "R60", "R28", "R13", "R23"}
        if hs and not r.get("stats_out") and r["dup"] != "duplicate":
            r["stats_out"] = "unresolved %s flag" % ",".join(sorted(hs))
        if r.get("stats_out"):
            if "R55" not in r["rules"]:
                r["rules"].append("R55")
    ctx_cols = sorted({c for r in recs for c in r["context"]})
    prov_cols = sorted({c for r in recs for c in r["provenance"]})
    rows_out = []
    for k, r in enumerate(recs):
        ev = r["evidence"] or {}
        row = {"clean_id": "C%04d" % (k + 1), "row_id": r["row_id"], "input_table": r["table"], "input_line": r["input_line"],
               "include_in_stats": 0 if (r["dup"] == "duplicate" or r.get("stats_out")) else 1,
               "stats_exclusion_reason": ("duplicate of %s" % r["dup_of"]) if r["dup"] == "duplicate" else (r.get("stats_out") or ""),
               "dup_status": r["dup"], "duplicate_of": r["dup_of"],
               "source_id": r["source_id"], "source_label": r["source_raw"], "source_location": r["source_location"], "material": r["material"], "property": r["property"],
               "value": (None if r.get("cens") else r["value"]), "value_min": (r["cens"]["vmin"] if r.get("cens") else r["value_min"]),
               "value_max": (r["cens"]["vmax"] if r.get("cens") else r["value_max"]), "qualifier": r["pv"]["qualifier"] or (("n.d. (not determined)" if r.get("nd_meaning") == "not_determined" else ("<" if (r.get("cens") or {}).get("vmax") is not None else "nd")) if r["pv"]["kind"] == "below_detection" else ""),
               "uncertainty": r["pv"]["unc"], "unit": r["unit"], "value_kind": ("not_determined" if r.get("nd_meaning") == "not_determined" else (r["cens"]["kind"] if r.get("cens") else r["pv"]["kind"])), "sig_figs": r["pv"]["sig"],
               "material_raw": r["material_raw"], "property_raw": r["property_raw"], "value_raw": r["value_raw"], "unit_raw": r["unit_raw"],
               "unit_source": r["unit_src"], "decimal_rule": r["decimal_used"], "conversion_factor": r["factor"],
               "rule_ids": ";".join(sorted(set(r["rules"]), key=lambda x: RULES.get(x, {}).get("priority", 99))),
               "flags": ";".join(sorted(set(r["flags"]))), "evidence_page": ev.get("best_page", ""), "evidence_status": ev.get("status", "no_document"),
               "evidence_snippet": ev.get("snippet", "")}
        for c in ctx_cols:
            row["ctx:" + c] = r.get("context_show", r["context"]).get(c, "")
            if r.get("context_show", {}).get(c, "") != r["context"].get(c, ""):
                row["ctx_raw:" + c] = r["context"].get(c, "")
        for c in prov_cols:
            row["prov:" + c] = r["provenance"].get(c, "")
        rows_out.append(row)
    base_cols = list(rows_out[0].keys()) if rows_out else []
    raw_cols = sorted({k for r in rows_out for k in r if k.startswith("ctx_raw:")})
    cols = [c for c in base_cols if not c.startswith(("ctx:", "prov:", "ctx_raw:"))] + ["ctx:" + c for c in ctx_cols] + raw_cols + ["prov:" + c for c in prov_cols]
    write_csv(os.path.join(a.out, "cleaned_table.csv"), rows_out, cols)
    stats = [r for r in rows_out if r["include_in_stats"] == 1 and r["value_kind"] in ("number", "range")]
    scols = ["clean_id", "row_id", "input_table", "input_line", "source_id", "source_location", "value_raw", "unit_raw", "evidence_status", "material", "property", "value", "value_min", "value_max", "qualifier", "uncertainty", "unit"] + ["ctx:" + c for c in ctx_cols] + ["dup_status", "rule_ids"]
    write_csv(os.path.join(a.out, "stats_table.csv"), stats, scols)
    for i, c in enumerate(ctx.changes):
        c["change_id"] = "X%04d" % (i + 1)
    write_csv(os.path.join(a.out, "change_log.csv"), ctx.changes, ["change_id", "row_id", "table", "field", "before", "after", "rule_id", "note"])
    write_csv(os.path.join(a.out, "review_queue.csv"), ctx.reviews, ["review_id", "rule_id", "severity", "row_ids", "field", "issue", "observed", "suggestion", "why_not_automatic"])
    conv_rows = sorted(conv.values(), key=lambda d: (d["from_unit"], d["to_unit"]))
    write_csv(os.path.join(a.out, "unit_conversions.csv"), conv_rows, ["from_unit", "to_unit", "factor", "formula", "rows"])
    write_csv(os.path.join(a.out, "duplicates.csv"), dup_groups, ["group", "representative", "duplicates", "key", "raw_forms", "decision"])
    mapping = []
    for t in tables:
        if t["id"] not in (cfg.get("record_tables") or [t2["id"] for t2 in tables if t2["rows"]]):
            mapping.append({"table": t["id"], "origin": t["origin"], "used": False, "rows": len(t["rows"]), "error": t.get("error", "")})
            continue
        fm, basis, hu, coll, unm, wide = auto_mapping(t)
        over = (cfg.get("field_map") or {}).get(t["id"], {})
        mapping.append({"table": t["id"], "origin": t["origin"], "used": True, "rows": len(t["rows"]), "encoding": t.get("encoding"),
                        "columns": [{"column": c, "field": over.get(c, fm[c]), "basis": ("config.field_map" if c in over and over[c] != fm[c] else basis[c]),
                                     "header_unit": hu.get(c, "")} for c in t["columns"]],
                        "collisions": coll, "unmapped_kept_as_context": [c for c in unm if c not in over], "wide_columns_melted": (cfg.get("wide_columns") or {}).get(t["id"], wide)})
    json.dump(mapping, open(os.path.join(a.out, "field_mapping.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # ---- summary
    kinds = {}
    for r in recs:
        kinds[r["pv"]["kind"]] = kinds.get(r["pv"]["kind"], 0) + 1
    rule_hits = {}
    for r in recs:
        for x in set(r["rules"]):
            rule_hits[x] = rule_hits.get(x, 0) + 1
    rev_by = {}
    for q in ctx.reviews:
        rev_by[q["rule_id"]] = rev_by.get(q["rule_id"], 0) + 1
    summary = {"input_rows": len(recs), "record_tables": sorted({r["table"] for r in recs}), "stats_rows": len(stats),
               "value_kinds": kinds, "duplicate_groups": len(dup_groups), "rows_excluded_as_duplicates": sum(1 for r in recs if r["dup"] == "duplicate"),
               "rows_excluded_by_stats_guard": sum(1 for r in recs if r.get("stats_out") and r["dup"] != "duplicate"),
               "conflict_pairs": n_conf, "candidate_duplicate_pairs": n_cand, "repeat_measurement_pairs_kept_separate": n_rep,
               "changes": len(ctx.changes), "review_items": len(ctx.reviews), "review_items_by_rule": rev_by, "rows_by_rule": rule_hits,
               "target_units": {k: {"unit": v[0], "basis": v[1]} for k, v in sorted(targets.items())},
               "unit_conversions": conv_rows, "source_coverage": {"rows_with_source_id": len(recs) - len(miss_src), "rows_with_location": len(recs) - len(miss_loc),
                                                                   "rows_located_in_document": located, "documents": [os.path.basename(d) for d in pages]},
               "materials": sorted({r["material"] for r in recs}), "properties": sorted({r["property"] for r in recs}),
               "config_used": os.path.basename(cfg_path), "tool": "weekly-skill clean.py %s" % VERSION}
    # provenance label cross-tab (organiser row identities)
    xt = {}
    for c in prov_cols + ctx_cols:
        vals = [r["provenance"].get(c, r["context"].get(c, "")) for r in recs]
        d = set(vals)
        if 1 < len(d) <= 12:
            tab = {}
            for r, v in zip(recs, vals):
                key = v or "(empty)"
                tab.setdefault(key, {})
                st = r["dup"] if r["dup"] != "unique" else ("missing" if r["pv"]["kind"] == "missing" else ("unit_review" if set(r["rules"]) & {"R32", "R33", "R34", "R13"} else "clean"))
                tab[key][st] = tab[key].get(st, 0) + 1
            xt[c] = tab
    summary["label_crosstab"] = xt
    anomalies = []
    for q in ctx.reviews:
        anomalies.append({"review_id": q["review_id"], "rule_id": q["rule_id"], "type": RULES.get(q["rule_id"], {}).get("category", ""), "rows": q["row_ids"], "issue": q["issue"]})
    for r in recs:
        if r["pv"]["kind"] in ("missing", "below_detection"):
            anomalies.append({"rule_id": "R20" if r["pv"]["kind"] == "missing" else "R21", "type": "missing", "rows": [r["row_id"]],
                              "issue": "value %s kept empty (raw '%s')" % ("missing" if r["pv"]["kind"] == "missing" else "below detection", r["value_raw"])})
    notes = {}
    np_ = os.path.join(a.work, "agent_notes.json")
    if os.path.exists(np_):
        try:
            notes = jload(np_)
        except Exception as e:
            notes = {"error": "agent_notes.json unreadable: %s" % e}
    lim = 400
    rec_inline = [{k: v for k, v in r.items() if k not in ("evidence_snippet",)} for r in rows_out[:lim]]
    bundle = {"cleaned_records": rec_inline, "change_log": ctx.changes[:800], "review_queue": ctx.reviews, "duplicates": dup_groups,
              "field_mapping": mapping, "unit_conversions": conv_rows, "anomalies": anomalies, "rules_applied": rule_hits,
              "provenance": [{k: r.get(k) for k in ("row_id", "input_table", "input_line", "source_id", "source_location", "evidence_page", "evidence_status")}
                             for r in rec_inline], "summary": summary,
              "missing_values": [x for x in anomalies if x["rule_id"] in ("R20", "R21") and "review_id" not in x],
              "conflicts": [q for q in ctx.reviews if q["rule_id"] == "R52"],
              "excluded_records": [{k: r.get(k) for k in ("row_id", "source_id", "material", "property", "value", "unit", "stats_exclusion_reason", "rule_ids")}
                                   for r in rec_inline if not r["include_in_stats"]],
              "synonyms": [c for c in ctx.changes if c["rule_id"] in ("R40", "R41")] + [q for q in ctx.reviews if q["rule_id"] == "R42"]}
    files = ["cleaned_table.csv", "stats_table.csv", "change_log.csv", "review_queue.csv", "duplicates.csv", "unit_conversions.csv", "field_mapping.json", "report.md"]
    verif = verification(recs, rows_out, ctx, dup_groups)
    summary["acceptance_checks_passed"] = "%d/%d" % (verif["acceptance_passed"], verif["acceptance_total"])
    result = {"summary": summary, "verification": verif, "answers": notes.get("answers"), "files": {f: "/app/output/" + f for f in files},
              "cleaned_records": rec_inline, "cleaned_records_truncated": len(rows_out) > lim, "change_log": bundle["change_log"],
              "change_log_truncated": len(ctx.changes) > 800, "review_queue": ctx.reviews, "duplicates": dup_groups, "field_mapping": mapping,
              "unit_conversions": conv_rows, "anomalies": anomalies, "rules_reference": "/skills/weekly-skill/resources/rules.json (ids R00-R71)",
              "method": "deterministic rule pipeline: map fields (R10-R13) -> parse numbers (R20-R28) -> units (R30-R34) -> names (R40-R42) -> bounds (R60-R61) -> duplicates (R50-R54) -> source locate (R70-R71); review items are never auto-applied"}
    if not result["answers"]:
        result.pop("answers")
    # ---- claims
    claims = [{"kind": "summary", "statement": "%d input rows -> %d statistics rows (%d more held out of statistics pending review); %d duplicate groups merged (%d rows excluded), %d conflicts and %d candidate duplicates left for review; %d changes logged; %d review items." % (
        len(recs), len(stats), summary["rows_excluded_by_stats_guard"], len(dup_groups), summary["rows_excluded_as_duplicates"], n_conf, n_cand, len(ctx.changes), len(ctx.reviews)),
        "evidence": "cleaned_table.csv, change_log.csv, review_queue.csv", "source_id": ";".join(sorted({r["source_id"] for r in recs if r["source_id"]}))[:300],
        "location": "input tables %s" % ", ".join(sorted({r["table"] for r in recs}))}]
    byid = {r["row_id"]: r for r in recs}
    chg_by_row = {}
    for c in ctx.changes:
        chg_by_row.setdefault(c["row_id"], []).append(c)
    for rid, cs in list(chg_by_row.items())[:150]:
        r = byid.get(rid)
        if r is None:
            continue
        ev = r["evidence"] or {}
        loc = "input %s line %s (row_id %s); paper location '%s'" % (r["table"], r["input_line"], rid, r["source_location"] or "not given")
        if ev.get("status") in ("located", "located_ambiguous", "located_converted"):
            loc += "; document %s p.%s matched literal '%s'" % (ev["doc"], ev["best_page"], ev["literal"])
        kind = "duplicate_merge" if any(c["rule_id"] == "R50" for c in cs) else ("unit_conversion" if any(c["rule_id"] == "R31" for c in cs) else "normalization")
        claims.append({"kind": kind, "statement": "%s / %s: '%s %s' -> %s %s%s" % (r["material"] or "-", r["property"] or "-", r["value_raw"], r["unit_raw"], fmt_val(r), r["unit"],
                                                                                   (" (duplicate of %s)" % r["dup_of"]) if r["dup_of"] else ""),
                       "evidence": "; ".join("%s %s: '%s' -> '%s'" % (c["rule_id"], c["field"], c["before"], c["after"]) for c in cs)[:600],
                       "source_id": r["source_id"], "location": loc})
    for q in ctx.reviews:
        if q["rule_id"] in ("R52",):
            claims.append({"kind": "conflict", "statement": q["issue"] + ": " + q["observed"], "evidence": "rows " + ", ".join(q["row_ids"]),
                           "source_id": byid[q["row_ids"][0]]["source_id"] if q["row_ids"] and q["row_ids"][0] in byid else "", "location": q["review_id"]})
    claims += notes.get("extra_claims") or []
    unc = []
    for q in ctx.reviews:
        unc.append({"id": q["review_id"], "rule_id": q["rule_id"], "severity": q["severity"], "rows": q["row_ids"], "issue": q["issue"], "observed": q["observed"], "action": q["suggestion"]})
    for t in tables:
        if t.get("encoding") not in (None, "utf-8", "utf-8-sig", "xlsx") and t["rows"]:
            unc.append({"id": "ENC-" + t["id"], "rule_id": "R00", "issue": "input file %s is not UTF-8; decoded as %s" % (os.path.basename(str(t["origin"])), t["encoding"]),
                        "action": "check symbols such as ×, –, µ, ° in that table"})
        if not t["rows"] or t.get("error"):
            unc.append({"id": "E-" + t["id"], "issue": "input table %s (%s) %s" % (t["id"], t["origin"], t.get("error") or "has a header but no data rows (empty table)"),
                        "action": "nothing cleaned or invented from it; check the extraction run"})
    nl = [r["row_id"] for r in recs if (r.get("evidence") or {}).get("status") == "not_located"]
    if nl:
        unc.append({"id": "G2", "rule_id": "R70", "issue": "value literal not found in the provided document(s) for %d rows (may be a transcription error, a converted value, or text the PDF layer does not contain)" % len(nl),
                    "rows": nl[:60], "action": "check these rows against the paper first"})
    if any(r["decimal_used"] == "auto" for r in recs):
        unc.append({"id": "G1", "issue": "number locale inferred per value (no explicit rule mapped); ambiguous separators are listed separately", "action": "set config.decimal / decimal_by_source if the input states a rule"})
    unc += notes.get("extra_uncertainties") or []
    filled, unfilled = contract_fill(contract, bundle)
    for k in unfilled:
        if k not in (notes.get("contract_fields") or {}):
            unc.append({"id": "C-" + k, "issue": "contract field '%s' not matched automatically" % k, "action": "agent fills it via agent_notes.json contract_fields"})
    status = notes.get("status") or ("answered" if not any(t.get("error") for t in tables) else "partial")
    res = {}
    for k in contract:
        res[k] = None
    res.update(filled)
    res.update(notes.get("contract_fields") or {})
    res.update({"case_id": case.get("case_id"), "status": status, "result": result, "claims": claims, "uncertainties": unc})
    if notes.get("status_reason"):
        res["status_reason"] = notes["status_reason"]
    elif status == "answered":
        res["status_reason"] = "all %d input rows processed; %d items need human confirmation (listed in uncertainties / review_queue.csv), none were auto-resolved" % (len(recs), len(ctx.reviews))
    # one copy of each block: a contract key that carries a result block replaces the copy inside result
    files_of = {"cleaned_records": "cleaned_table.csv", "change_log": "change_log.csv", "review_queue": "review_queue.csv",
                "duplicates": "duplicates.csv", "field_mapping": "field_mapping.json", "unit_conversions": "unit_conversions.csv"}
    for sub, fn in files_of.items():
        for k in contract:
            if k not in ("result", "case_id") and res.get(k) is not None and res.get(k) is result.get(sub):
                result[sub] = {"see": "top-level key '%s'" % k, "file": "/app/output/" + fn}
                break
    res = cap_result(res, result, rows_out)
    json.dump(res, open(os.path.join(a.out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_report(a.out, dict(summary, _verification=verif), ctx, dup_groups, conv_rows, mapping, targets, notes)
    h = hashlib.sha256()
    for f in ("cleaned_table.csv", "change_log.csv", "review_queue.csv", "duplicates.csv"):
        h.update(open(os.path.join(a.out, f), "rb").read())
    print("OK rows=%d stats=%d held_out=%d dup_groups=%d excluded=%d conflicts=%d candidates=%d changes=%d reviews=%d located=%d/%d status=%s digest=%s" % (
        len(recs), len(stats), summary["rows_excluded_by_stats_guard"], len(dup_groups), summary["rows_excluded_as_duplicates"], n_conf, n_cand, len(ctx.changes), len(ctx.reviews), located, len(recs), status, h.hexdigest()[:12]))
    print("review by rule:", json.dumps(rev_by), "| targets:", json.dumps({k: v[0] for k, v in targets.items()}, ensure_ascii=False)[:600])
    if unfilled:
        print("CONTRACT KEYS NOT AUTO-FILLED (fill via agent_notes.json contract_fields):", unfilled)


def write_report(out, s, ctx, dups, conv, mapping, targets, notes):
    L = ["# Cleaning report", "", "Generated by clean.py %s (deterministic; rules in resources/rules.json)." % VERSION, "",
         "## Summary", "", "| item | count |", "|---|---|"]
    for k in ("input_rows", "stats_rows", "duplicate_groups", "rows_excluded_as_duplicates", "conflict_pairs", "candidate_duplicate_pairs",
              "repeat_measurement_pairs_kept_separate", "changes", "review_items"):
        L.append("| %s | %s |" % (k, s[k]))
    L += ["", "Value kinds: %s" % json.dumps(s["value_kinds"]), "", "## Field mapping", ""]
    for m in mapping:
        if not m.get("used"):
            L.append("- %s (%s): not used as records" % (m["table"], m["origin"]))
            continue
        L.append("- %s (%s, %d rows): " % (m["table"], m["origin"], m["rows"]) + "; ".join("`%s`->%s" % (c["column"], c["field"]) for c in m["columns"]))
        if m["unmapped_kept_as_context"]:
            L.append("  - unmapped (kept as context): %s" % ", ".join(m["unmapped_kept_as_context"]))
    L += ["", "## Target units", "", "| property | target | basis |", "|---|---|---|"]
    for p, (u, b) in sorted(targets.items()):
        L.append("| %s | %s | %s |" % (p, u, b))
    L += ["", "## Unit conversions", "", "| from | to | factor | formula | rows |", "|---|---|---|---|---|"]
    for c in conv:
        L.append("| %s | %s | %s | `%s` | %s |" % (c["from_unit"], c["to_unit"], gfmt(c["factor"]), c["formula"], c["rows"]))
    L += ["", "## Duplicates (merged for statistics)", ""]
    for d in dups:
        L.append("- %s: keep %s, drop %s; raw forms %s" % (d["group"], d["representative"], ", ".join(d["duplicates"]), d["raw_forms"]))
    L += ["", "## Review queue (never auto-applied)", "", "| id | rule | sev | rows | issue | observed |", "|---|---|---|---|---|---|"]
    for q in ctx.reviews:
        L.append("| %s | %s | %s | %s | %s | %s |" % (q["review_id"], q["rule_id"], q["severity"], ", ".join(q["row_ids"][:8]), q["issue"], str(q["observed"]).replace("|", "/")[:120]))
    v = s.get("_verification")
    if v:
        L += ["", "## Verification (pre-defined criteria, computed on this output)", "", "| id | criterion | checked | failed |", "|---|---|---|---|"]
        for x in v["acceptance_checks"]:
            L.append("| %s | %s | %s | %s%s |" % (x["id"], x["criterion"], x["checked"], x["failed"], (" (" + ", ".join(x["failed_rows"][:6]) + ")") if x["failed_rows"] else ""))
        L += ["", "### What a literal pass over the same input gets wrong", "", "| id | issue | rows | examples |", "|---|---|---|---|"]
        for b in v["literal_baseline_diff"]:
            L.append("| %s | %s | %d | %s |" % (b["id"], b["what"], b["count"], ", ".join(b["rows"][:8])))
    L += ["", "## Source coverage", "", json.dumps(s["source_coverage"], ensure_ascii=False), ""]
    if notes.get("answers"):
        L += ["## Answers to the task instruction", "", json.dumps(notes["answers"], ensure_ascii=False, indent=1), ""]
    open(os.path.join(out, "report.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["inspect", "run"])
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--config", default=None)
    a = ap.parse_args()
    if a.cmd == "inspect":
        cmd_inspect(a)
    else:
        try:
            cmd_run(a)
        except Exception as e:  # never leave the case without an honest result
            import traceback
            tb = traceback.format_exc()
            print(tb[-1500:])
            rp = os.path.join(a.out, "result.json")
            try:
                case = jload(a.case)
            except Exception:
                case = {}
            contract = case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {}
            res = {k: None for k in contract}
            res.update(case_id=case.get("case_id"), status="partial",
                       result={"error": "clean.py run crashed: %s: %s" % (type(e).__name__, e), "where": tb.strip().splitlines()[-3:]},
                       claims=[], uncertainties=["automatic cleaning failed; no values were changed or invented. Fix config.json or report the rows manually."])
            os.makedirs(a.out, exist_ok=True)
            json.dump(res, open(rp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print("CRASH: wrote partial result.json; fix the config (or simplify it) and run again")
            sys.exit(2)


if __name__ == "__main__":
    main()
