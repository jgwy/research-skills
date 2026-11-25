#!/usr/bin/env python3
"""figkit 1.3.0 - source-bound scientific chart builder with element-level traceability.

Usage:
  python3 figkit.py render SPEC.json --out OUT_DIR      # SVG (editable text) + PDF + PNG + content_map + report
  python3 figkit.py diff OLD_SPEC.json NEW_SPEC.json    # change record between two spec versions
  python3 figkit.py template                            # print a minimal spec

What render does (all deterministic, no model calls):
  1. loads every data source (CSV/TSV/XLSX/JSON) keeping the original row number of every value;
  2. validates columns, empty cells, non-numeric cells, magnitude and unit consistency;
  3. aggregates replicates when asked (mean +/- SD / SEM / 95% CI, n) and remembers which rows fed each element;
  4. draws with matplotlib (text kept as <text> in SVG, TrueType fonts embedded in PDF), every data glyph
     carries an id (gid) like  a-bar-3  that is also a row of content_map.csv;
  5. re-reads the written SVG, converts each glyph's geometry back to data units and compares it with the
     source value (bidirectional map check), samples PNG pixels at each glyph, checks text overlap,
     legend/series agreement, axis labels/units, glyph coverage of fonts (CJK fallback), PDF font embedding,
     PNG size/dpi/colour mode;
  6. writes report.json (+ report.md) and a self-contained source/ folder (spec, script copy, reproduce.sh).
Stdlib only for loading/checking; matplotlib for drawing (a stdlib SVG fallback covers bar/line/scatter).
"""
import csv, copy, difflib, hashlib, io, json, math, os, re, shutil, subprocess, sys, zipfile
import xml.etree.ElementTree as ET

VERSION = "figkit 1.3.0"
HERE = os.path.dirname(os.path.abspath(__file__))
OKABE_ITO = ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#56B4E9", "#F0E442", "#000000"]
MISSING_TOKENS = {"", "na", "n/a", "nan", "none", "null", "-", "--", "—", "–", "nd", "n.d.", "n.d", "ns*"}
SVGNS = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"


def contract_names(oc, _depth=0):
    """Ordered field names of any contract form: list of strings or of objects, object, JSON schema, or a string
    (JSON text, or names separated by newlines / semicolons / commas). Other types give an empty list."""
    out = []
    if isinstance(oc, str):
        s = oc.strip()
        if s[:1] in "[{" and _depth < 4:
            try:
                return contract_names(json.loads(s), _depth + 1)
            except ValueError:
                pass
        parts = [x for x in re.split(r"[\n;；]+", s) if x.strip()]
        if len(parts) < 2:
            head, sep, tail = s.partition(":") if ":" in s else s.partition("：")
            # a lead-in ending in a colon is not a field name
            parts = re.split(r"[,，、]+", tail if sep and len(head.split()) >= 3 and tail.strip() else s)
        for x in parts:
            x = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", x)
            out.append(re.split(r"[:：]", x, maxsplit=1)[0])
    elif isinstance(oc, list):
        for x in oc:
            if isinstance(x, str):
                out.append(re.split(r"[:：]", x, maxsplit=1)[0])
            elif isinstance(x, dict):
                name = next((x[k] for k in ("name", "field", "key", "id") if isinstance(x.get(k), str)), None)
                out += [name] if name else [k for k in x if isinstance(k, str)][:1] if len(x) == 1 else []
    elif isinstance(oc, dict) and _depth < 4:
        if isinstance(oc.get("properties"), dict) and oc["properties"]:
            out = list(oc["properties"])
        else:
            sub = next((oc[k] for k in ("fields", "required_fields") if isinstance(oc.get(k), (list, dict)) and oc[k]), None)
            return contract_names(sub, _depth + 1) if sub else contract_names(list(oc), _depth + 1)
    names = [x.strip().strip("`\"'").strip() for x in out if isinstance(x, str)]
    return list(dict.fromkeys(x for x in names if x))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_presets():
    with open(os.path.join(HERE, "..", "references", "style_presets.json"), encoding="utf-8") as f:
        return json.load(f)


# ----------------------------------------------------------------------------------------------- data loading
def _xlsx_rows_stdlib(path, sheet):
    """Minimal XLSX reader (shared strings + inline strings + numbers). Returns (sheet_name, rows)."""
    z = zipfile.ZipFile(path)
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
          "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    relmap = {r.get("Id"): r.get("Target") for r in rels}
    sheets = [(s.get("name"), relmap[s.get("{%s}id" % ns["r"])]) for s in wb.find("m:sheets", ns)]
    pick = sheets[0]
    if sheet is not None:
        for s in sheets:
            if s[0] == sheet or (isinstance(sheet, int) and sheets.index(s) == sheet):
                pick = s
                break
        else:
            raise KeyError("sheet %r not found; sheets: %s" % (sheet, [s[0] for s in sheets]))
    target = pick[1].lstrip("/")
    target = target if target.startswith("xl/") else "xl/" + target
    root = ET.fromstring(z.read(target))
    rows = {}
    for c in root.iter("{%s}c" % ns["m"]):
        ref = c.get("r")
        m = re.match(r"([A-Z]+)(\d+)", ref)
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        r = int(m.group(2))
        t = c.get("t")
        v = c.find("m:v", ns)
        if t == "s" and v is not None:
            val = shared[int(v.text)]
        elif t == "inlineStr":
            val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
        else:
            val = v.text if v is not None else ""
        rows.setdefault(r, {})[col] = val
    out = []
    for r in sorted(rows):
        mx = max(rows[r])
        out.append((r, [rows[r].get(i, "") for i in range(1, mx + 1)]))
    return pick[0], out


def load_table(src):
    """Returns dict(columns, rows=[{col: raw, '__row__': n}], meta). Row numbers are the file/sheet line numbers."""
    path = src["path"]
    if not os.path.exists(path):
        raise FileNotFoundError("data source not found: %s" % path)
    ext = os.path.splitext(path)[1].lower()
    header_row = int(src.get("header_row", 1))
    meta = {"path": path, "sha256": sha256(path), "bytes": os.path.getsize(path), "format": ext.lstrip(".")}
    numbered = read_raw(src, meta)
    return _shape_table(src, numbered, meta, header_row)


def read_raw(src, meta=None):
    """[(file_row_number, [cell values])] for CSV/TSV/XLSX/JSON; sets meta['sheet'] for workbooks."""
    meta = {} if meta is None else meta
    path = src["path"]
    ext = os.path.splitext(path)[1].lower()
    numbered = []
    if ext in (".csv", ".tsv", ".txt"):
        with open(path, encoding=src.get("encoding", "utf-8-sig"), newline="") as f:
            text = f.read()
        delim = src.get("delimiter") or ("\t" if ext == ".tsv" or text.count("\t") > text.count(",") else ",")
        for i, rec in enumerate(csv.reader(io.StringIO(text), delimiter=delim), start=1):
            numbered.append((i, rec))
    elif ext in (".xlsx", ".xlsm"):
        sheet = src.get("sheet")
        try:
            import openpyxl  # optional
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            ws = wb[sheet] if isinstance(sheet, str) else wb.worksheets[sheet or 0]
            meta["sheet"] = ws.title
            for i, rec in enumerate(ws.iter_rows(values_only=True), start=1):
                numbered.append((i, ["" if v is None else v for v in rec]))
        except ImportError:
            name, numbered = _xlsx_rows_stdlib(path, sheet)
            meta["sheet"] = name
    elif ext == ".json":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data = data.get(src.get("key", "data"), data)
        cols = list(data[0].keys())
        numbered = [(1, cols)] + [(i + 2, [d.get(c, "") for c in cols]) for i, d in enumerate(data)]
        meta["row_note"] = "json: __row__ = record index + 2 (header = 1)"
    else:
        raise ValueError("unsupported data format %s (convert to CSV first and cite the original)" % ext)
    return numbered


def scan_blocks(numbered, sheet=None):
    """Finds table blocks in a raw sheet: runs of non-empty rows separated by blank rows. Returns a list of
    {title, range, header_rows, header, n_rows, numeric_cols, blank_cells, shape, suggest} for inspect_inputs."""
    rows = [(n, ["" if v is None else str(v).strip() for v in rec]) for n, rec in numbered]
    runs, cur = [], []
    for n, rec in rows:
        if any(rec):
            if cur and n != cur[-1][0] + 1:
                runs.append(cur)
                cur = []
            cur.append((n, rec))
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    out = []
    for run in runs:
        titles = []
        while run and sum(1 for v in run[0][1] if v) == 1 and len(run) > 1:
            titles.append(run[0][1][[i for i, v in enumerate(run[0][1]) if v][0]])
            run = run[1:]
        if len(run) < 2:
            if run:
                titles.append(" ".join(v for v in run[0][1] if v))
            if titles:
                out.append({"title": " / ".join(titles)[:160], "note": "text only"})
            continue
        width = max(len(r) for _, r in run)
        used = [i for i in range(width) if any(i < len(r) and r[i] for _, r in run)]
        c0, c1 = used[0], used[-1]

        def isnum(v):
            return to_num(v)[1] == "ok"
        hdr_n = 1
        for k in (1, 2):  # extra header rows (labels under merged labels): no numeric cell
            if len(run) > k + 1:
                r = run[k][1]
                cells = [v for v in r[c0:c1 + 1] if v]
                nxt = run[k + 1][1][c0:c1 + 1]
                if cells and not any(isnum(v) for v in cells) and any(isnum(v) for v in nxt):
                    hdr_n = k + 1
                    continue
            break
        hrows = [[(r[i] if i < len(r) else "") for i in range(c0, c1 + 1)] for _, r in run[:hdr_n]]
        for k in range(hdr_n - 1):  # merged group labels fill forward, as load_table does
            last = ""
            for i in range(len(hrows[k])):
                if hrows[k][i]:
                    last = hrows[k][i]
                elif last and any(hrows[j][i] for j in range(k + 1, hdr_n)):
                    hrows[k][i] = last
        hdr = [" | ".join(hrows[k][i] for k in range(hdr_n) if hrows[k][i]) or "(blank)" for i in range(c1 - c0 + 1)]
        data = run[hdr_n:]
        numc = [hdr[i - c0] for i in range(c0, c1 + 1)
                if sum(1 for _, r in data if i < len(r) and isnum(r[i])) >= max(1, len(data) // 2)]
        blanks = sum(1 for _, r in data for i in range(c0, c1 + 1) if not (i < len(r) and r[i]))
        textc = [h for h in hdr if h not in numc]
        rng = "%s%d:%s%d" % (col_letter(c0), run[0][0], col_letter(c1), run[-1][0])
        rep_text = [h for h in textc if len({r[c0 + hdr.index(h)] for _, r in data if c0 + hdr.index(h) < len(r)}) < len(data)]
        if hdr_n > 1 or (not textc and len(numc) >= 2) or (len(numc) >= 3 and blanks and not rep_text):
            shape = "wide"      # one column per group/replicate -> melt with "wide"
        elif rep_text:
            shape = "long"      # one row per observation, categories repeat -> x/series/y + aggregate
        else:
            shape = "summary"   # one row per plotted element (mean, error, n columns) -> aggregate none + err
        src = {"path": "...", "range": rng}
        if sheet:
            src["sheet"] = sheet
        if hdr_n > 1:
            src["header_rows"] = hdr_n
        if shape == "wide":
            idc = [h for h in hdr if h not in numc][:1] or ([hdr[0]] if hdr[0] in numc and len(numc) > 1 else [])
            src["wide"] = {"id_cols": idc, ("var_names" if hdr_n > 1 else "var_name"):
                           (["Group", "Replicate"] if hdr_n > 1 else "Group"), "value_name": "Value"}
        out.append({"title": " / ".join(titles)[:160], "range": rng, "header_rows": hdr_n, "header": hdr,
                    "n_rows": len(data), "numeric_cols": numc, "blank_cells": blanks, "shape": shape,
                    "first_row": data[0][1][c0:c1 + 1] if data else [], "suggest": src})
    return out


def sheet_prefix(sheet):
    """Excel address prefix: Data1! or 'Data 2'! (quoted when the name has spaces or punctuation)."""
    return ("%s!" % sheet) if re.match(r"^[A-Za-z0-9_]+$", str(sheet)) else ("'%s'!" % str(sheet).replace("'", "''"))


def parse_range(rng):
    """'C7:H18' -> (row0, col0, row1, col1), 1-based inclusive; open ends allowed ('C7:H' or 'A40:')."""
    m = re.match(r"^\s*([A-Za-z]*)(\d*)\s*:\s*([A-Za-z]*)(\d*)\s*$", str(rng))
    if not m:
        raise ValueError("bad range %r (use e.g. 'B3:F12')" % rng)

    def ci(letters, dflt):
        if not letters:
            return dflt
        c = 0
        for ch in letters.upper():
            c = c * 26 + ord(ch) - 64
        return c
    return (int(m.group(2)) if m.group(2) else 1, ci(m.group(1), 1),
            int(m.group(4)) if m.group(4) else 10 ** 9, ci(m.group(3), 10 ** 6))


def _shape_table(src, numbered, meta, header_row):
    """Header/range/wide handling shared by every format. Each output row keeps '__row__' (file row number) and
    '__cells__' {column: cell address}, so every plotted value can be traced to one cell even after a wide->long melt."""
    sheet = meta.get("sheet")
    pre = (sheet_prefix(sheet)) if sheet else ""
    r0, c0, r1, c1 = 1, 1, 10 ** 9, 10 ** 6
    if src.get("range"):
        r0, c0, r1, c1 = parse_range(src["range"])
        header_row = r0
        meta["range"] = src["range"]
    n_hdr = int(src.get("header_rows", 1))
    recs = []
    for n, rec in numbered:
        if n < header_row or n > r1:
            continue
        rec = list(rec)[c0 - 1:c1]
        recs.append((n, rec))
    hdr_recs = [rec for n, rec in recs if header_row <= n < header_row + n_hdr]
    if not hdr_recs:
        raise ValueError("header_row %d not found in %s" % (header_row, meta["path"]))
    width = max(len(rec) for _, rec in recs) if recs else 0
    levels = []
    for k, rec in enumerate(hdr_recs):
        lv = [str(rec[i]).strip() if i < len(rec) and rec[i] is not None else "" for i in range(width)]
        if k < len(hdr_recs) - 1:  # upper header rows: merged group labels fill forward to the right
            last = ""
            for i in range(width):
                if lv[i]:
                    last = lv[i]
                elif last and any(str(r[i]).strip() for r in hdr_recs[k + 1:] if i < len(r)):
                    lv[i] = last
        levels.append(lv)
    hdr = []
    for i in range(width):
        parts = [lv[i] for lv in levels if lv[i]]
        hdr.append(" | ".join(parts))
    rows = []
    for n, rec in recs:
        if n < header_row + n_hdr:
            continue
        if all(str(v).strip() == "" for v in rec):
            continue
        d = {h: (rec[i] if i < len(rec) else "") for i, h in enumerate(hdr) if h}
        d["__row__"] = n
        d["__cells__"] = {h: "%s%s%d" % (pre, col_letter(c0 - 1 + i), n) for i, h in enumerate(hdr) if h}
        rows.append(d)
    meta["columns"] = [h for h in hdr if h]
    meta["header_all"] = hdr
    meta["col_offset"] = c0 - 1
    meta["header_rows"] = list(range(header_row, header_row + n_hdr))
    wide = src.get("wide")
    if wide:
        rows = _melt(rows, meta, wide, levels, hdr)
    meta["n_rows"] = len(rows)
    return {"columns": meta["columns"], "rows": rows, "meta": meta}


def _melt(rows, meta, wide, levels, hdr):
    """Wide -> long. wide = {"id_cols": ["Subject"], "var_names": ["Group", "Replicate"], "value_name": "value",
    "value_cols": [...] (default: every non-id column)}. One header level per var_name (multi-row headers split on
    ' | '). Truly blank cells are skipped and counted; tokens such as 'NA'/'n.d.' are kept so the
    renderer reports them."""
    ids = wide.get("id_cols") or []
    if isinstance(ids, str):
        ids = [ids]
    for c in ids:
        if c not in meta["columns"]:
            raise ValueError("wide.id_cols: %r not in columns %s" % (c, meta["columns"]))
    vcols = wide.get("value_cols") or [c for c in meta["columns"] if c not in ids]
    names = wide.get("var_names") or [wide.get("var_name", "group")]
    if isinstance(names, str):
        names = [names]
    vname = wide.get("value_name", "value")
    out, blank = [], 0
    for r in rows:
        for c in vcols:
            v = r.get(c, "")
            if v is None or str(v).strip() == "":
                blank += 1
                continue
            parts = c.split(" | ")
            if len(parts) < len(names):
                parts = parts + [""] * (len(names) - len(parts))
            elif len(parts) > len(names):
                parts = parts[:len(names) - 1] + [" | ".join(parts[len(names) - 1:])]
            d = {k: r.get(k, "") for k in ids}
            for k, pv in zip(names, parts):
                d[k] = pv
            d[vname] = v
            d["__row__"] = r["__row__"]
            cells = r["__cells__"]
            d["__cells__"] = {k: cells.get(k) for k in ids}
            d["__cells__"][vname] = cells.get(c)
            d["__wide_col__"] = c
            out.append(d)
    meta["columns"] = ids + names + [vname]
    meta["wide"] = {"value_cols": vcols, "var_names": names, "value_name": vname, "blank_cells_skipped": blank,
                    "n_values": len(out)}
    return out


def to_num(v):
    """Returns (float or None, flag). flag in {ok, missing, censored, nonnumeric}."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (float(v), "ok") if math.isfinite(float(v)) else (None, "missing")
    s = str(v).strip()
    if s.lower() in MISSING_TOKENS:
        return None, "missing"
    s2 = s.replace(",", "").replace("−", "-").replace(" ", "")
    pct = s2.endswith("%")
    if pct:
        s2 = s2[:-1]
    if s2[:1] in "<>":
        try:
            return float(s2[1:]), "censored"
        except ValueError:
            return None, "nonnumeric"
    try:
        return float(s2), "ok"
    except ValueError:
        return None, "nonnumeric"


def unit_of(label):
    m = re.findall(r"[\(\[]([^\(\)\[\]]+)[\)\]]\s*$", str(label or ""))
    return m[-1].strip() if m else None


def apply_transforms(table, transforms, issues, key):
    """Declared, logged unit/scale fixes applied in memory; original row numbers and the file stay untouched.
    Each transform: {"column": c, "where": {col: value}, "multiply": k, "add": b, "set": {col: value}, "note": "..."}"""
    log = []
    for t in transforms:
        col = t.get("column")
        if col and col not in table["columns"]:
            issues.add("error", "transform_column", "%s: transform column %r not found" % (key, col))
            continue
        hit = []
        for r in table["rows"]:
            if all(str(r.get(k, "")).strip() == str(v) for k, v in (t.get("where") or {}).items()):
                if col:
                    v, fl = to_num(r.get(col))
                    if v is None:
                        continue
                    r[col] = v * float(t.get("multiply", 1)) + float(t.get("add", 0))
                for k, v in (t.get("set") or {}).items():
                    r[k] = v
                hit.append(r["__row__"])
        log.append({"transform": t, "rows_changed": len(hit), "rows": hit[:200]})
        issues.add("info", "transform", "%s: %s -> %d rows changed (%s)" % (key, t.get("note", t), len(hit),
                   "rows %s..%s" % (hit[0], hit[-1]) if hit else "none"), fix=t.get("note"))
    table["meta"]["transforms"] = log


# ----------------------------------------------------------------------------------------------- panel data
class Issues:
    def __init__(self):
        self.items = []

    def add(self, level, code, msg, panel=None, fix=None):
        self.items.append({"level": level, "code": code, "panel": panel, "message": msg, "auto_fix": fix})


def need_col(table, col, pid, issues, role):
    if col is None:
        return None
    if col in table["columns"]:
        return col
    close = difflib.get_close_matches(str(col), table["columns"], n=3, cutoff=0.5)
    issues.add("error", "missing_column", "panel %s: %s column %r not in %s; close matches: %s" %
               (pid, role, col, table["meta"]["path"], close), pid)
    return None


def build_elements(p, table, issues):
    """Turns one panel spec + table into a list of plotted elements, each with source provenance."""
    pid = p["id"]
    ptype = p.get("type", "bar")
    flt = p.get("filter") or {}
    rows = [r for r in table["rows"] if all(str(r.get(k, "")).strip() == str(v) for k, v in flt.items())]
    for k in flt:
        need_col(table, k, pid, issues, "filter")
    if not rows:
        issues.add("error", "empty_selection", "panel %s: no rows after filter %s" % (pid, flt), pid)
        return []
    xc = need_col(table, p.get("x"), pid, issues, "x")
    yc = need_col(table, p.get("y"), pid, issues, "y")
    sc = need_col(table, p.get("series"), pid, issues, "series")
    ec = need_col(table, p.get("err"), pid, issues, "err")
    lo = need_col(table, p.get("err_low"), pid, issues, "err_low")
    hi = need_col(table, p.get("err_high"), pid, issues, "err_high")
    nc = need_col(table, p.get("n"), pid, issues, "n")
    refc = need_col(table, p.get("source_ref_col"), pid, issues, "source_ref_col")
    if ptype in ("bar", "hbar", "line", "scatter", "box", "pie", "stacked_bar", "heatmap") and (yc is None):
        return []
    agg = p.get("aggregate", "none")
    groups = {}
    order = []
    for r in rows:
        x = str(r.get(xc, "")).strip() if xc else ""
        xn_, xf_ = to_num(x)
        if xf_ == "ok" and ptype in ("line", "scatter"):
            x = "%g" % xn_
        s = str(r.get(sc, "")).strip() if sc else ""
        y, fl = to_num(r.get(yc))
        if fl != "ok":
            lvl = "warning"
            issues.add(lvl, "value_" + fl, "panel %s: %s row %s column %r%s = %r (%s) -> %s" %
                       (pid, os.path.basename(table["meta"]["path"]), r["__row__"], r.get("__wide_col__", yc),
                        (" cell " + r["__cells__"][yc]) if (r.get("__cells__") or {}).get(yc) else "", r.get(yc), fl,
                        "kept as bound" if fl == "censored" else "not plotted"), pid)
            if y is None:
                continue
        key = (x, s)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append((y, r))
    els = []
    for key in order:
        vals = groups[key]
        x, s = key
        ys = [v for v, _ in vals]
        rws = [r["__row__"] for _, r in vals]
        e = {"x": x, "series": s, "rows": rws, "source_cols": [c for c in (xc, sc, yc) if c],
             "cells": [(r.get("__cells__") or {}).get(yc) or "" for _, r in vals]}
        if ptype == "box" or agg in ("mean_sd", "mean_sem", "mean_ci95", "median"):
            n = len(ys)
            mean = sum(ys) / n
            sd = math.sqrt(sum((v - mean) ** 2 for v in ys) / (n - 1)) if n > 1 else 0.0
            srt = sorted(ys)
            med = srt[n // 2] if n % 2 else (srt[n // 2 - 1] + srt[n // 2]) / 2
            e.update(raw=ys, n=n, mean=mean, sd=sd, median=med)
            if n < 2 and agg != "median" and ptype != "box":
                issues.add("warning", "n_lt_2", "panel %s: group %s has n=%d, no dispersion" % (pid, key, n), pid)
            if agg == "median":
                e["value"] = med
            else:
                e["value"] = mean
            if agg == "mean_sd":
                e["err"] = (sd, sd)
            elif agg == "mean_sem":
                e["err"] = (sd / math.sqrt(n), sd / math.sqrt(n)) if n else (0, 0)
            elif agg == "mean_ci95":
                tq = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
                      10: 2.228, 15: 2.131, 20: 2.086, 30: 2.042}
                df = n - 1
                t = tq.get(df) or (1.96 if df > 30 else tq[min(k for k in tq if k >= df)])
                e["err"] = (t * sd / math.sqrt(n), t * sd / math.sqrt(n)) if n > 1 else (0, 0)
            e["derivation"] = "%s of %d rows" % (agg if ptype != "box" else "box(median,IQR,1.5IQR whiskers)", n)
        else:
            if len(vals) > 1 and ptype not in ("scatter", "line"):
                issues.add("warning", "duplicate_keys", "panel %s: %d rows share x=%r series=%r but aggregate=none;"
                           " each is drawn separately (set aggregate if they are replicates)" % (pid, len(vals), x, s), pid)
            for v, r in vals:
                el = dict(e)
                el.update(value=v, rows=[r["__row__"]], derivation="direct",
                          cells=[(r.get("__cells__") or {}).get(yc) or ""])
                if ec:
                    ev, fl = to_num(r.get(ec))
                    if ev is None:
                        issues.add("warning", "err_" + fl, "panel %s: row %s err %r empty" % (pid, r["__row__"], ec), pid)
                    else:
                        el["err"] = (abs(ev), abs(ev))
                if lo and hi:
                    a, _ = to_num(r.get(lo))
                    b, _ = to_num(r.get(hi))
                    if a is not None and b is not None:
                        if not (a <= v <= b):
                            issues.add("warning", "bounds_exclude_value", "panel %s row %s: [%s,%s] does not contain %s"
                                       % (pid, r["__row__"], a, b, v), pid)
                        el["err"] = (v - a, b - v)
                if nc:
                    nv, _ = to_num(r.get(nc))
                    el["n"] = int(nv) if nv is not None else None
                if refc:
                    el["source_ref"] = str(r.get(refc, ""))
                if ptype in ("scatter", "line") and xc:
                    xv, fl = to_num(r.get(xc))
                    if p.get("x_numeric", True) and xv is None:
                        el["x_cat"] = True
                    el["xnum"] = xv
                els.append(el)
            continue
        if ptype in ("scatter", "line"):
            el_x, _ = to_num(x)
            e["xnum"] = el_x
        els.append(e)
    return els


# ----------------------------------------------------------------------------------------------- drawing
def resolve_fonts(spec, preset, texts, issues):
    """Returns ordered font family list whose glyph coverage includes every character used."""
    try:
        from matplotlib import font_manager as fm
        from matplotlib.ft2font import FT2Font
    except Exception:
        return preset.get("font_family", ["DejaVu Sans"]), {}
    want = list((spec.get("font") or {}).get("family") or preset.get("font_family") or ["DejaVu Sans"])
    cjk = ["Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "WenQuanYi Micro Hei", "SimHei",
           "Microsoft YaHei", "PingFang SC", "Heiti SC", "Arial Unicode MS", "Noto Serif CJK SC"]
    found, cmaps = [], {}
    for fam in want + cjk + ["DejaVu Sans"]:
        try:
            path = fm.findfont(fm.FontProperties(family=fam), fallback_to_default=False)
        except Exception:
            continue
        if fam in found:
            continue
        try:
            cmaps[fam] = (path, set(chr(k) for k in FT2Font(path).get_charmap().keys()))
            found.append(fam)
        except Exception:
            continue
    chars = set("".join(texts)) - set(" \n\t")
    chain, missing = [], set(chars)
    for fam in found:
        cov = cmaps[fam][1]
        if fam in want or (missing & cov):
            chain.append(fam)
            missing -= cov
    if not chain:
        chain = ["DejaVu Sans"]
    first_wanted = next((f for f in want if f in found), None)
    if first_wanted is None:
        issues.add("warning", "font_substituted", "requested fonts %s not installed; using %s" % (want, chain[0]),
                   fix="fallback font chain %s" % chain)
    if missing:
        issues.add("error", "glyph_missing", "no installed font covers: %s" % "".join(sorted(missing)))
    used_extra = [f for f in chain if f not in want]
    if used_extra and any(ord(c) > 0x2E80 for c in chars):
        issues.add("info", "cjk_fallback", "CJK characters rendered with fallback font(s) %s" % used_extra)
    info = {f: cmaps[f][0] for f in chain if f in cmaps}
    return chain, info


def color_for(p, s, idx):
    cmap = p.get("colors") or {}
    if s in cmap:
        return cmap[s]
    pal = p.get("palette") or OKABE_ITO
    return pal[idx % len(pal)]


def draw_panel(ax, p, els, preset, issues, rec):
    """Draws one panel; returns list of drawn element records (gid + expected geometry)."""
    pid = p["id"]
    ptype = p.get("type", "bar")
    lw = preset.get("line_width_pt", 0.75)
    xs = []
    for e in els:
        if e["x"] not in xs:
            xs.append(e["x"])
    if (p.get("order") or {}).get("x"):
        want = [str(v) for v in p["order"]["x"]]
        miss = [v for v in want if v not in xs]
        if miss:
            issues.add("warning", "order_unknown", "panel %s: order.x values not in data: %s" % (pid, miss), pid)
        xs = [v for v in want if v in xs] + [v for v in xs if v not in want]
    series = []
    for e in els:
        if e["series"] not in series:
            series.append(e["series"])
    if (p.get("order") or {}).get("series"):
        want = [str(v) for v in p["order"]["series"]]
        series = [v for v in want if v in series] + [v for v in series if v not in want]
    drawn = []
    labels_for_legend = []
    if ptype in ("bar", "hbar", "stacked_bar"):
        ns = max(1, len(series))
        width = p.get("bar_width", 0.8)
        bw = width / ns if ptype != "stacked_bar" else width
        base = {}
        for si, s in enumerate(series):
            col = color_for(p, s, si)
            first = True
            for e in [e for e in els if e["series"] == s]:
                xi = xs.index(e["x"])
                off = (si - (ns - 1) / 2) * bw if ptype != "stacked_bar" else 0
                bottom = base.get(xi, 0.0) if ptype == "stacked_bar" else 0.0
                col_e = col
                if not s and (p.get("color_by") == "x" or e["x"] in (p.get("colors") or {})):
                    # single-series bars coloured per category (no fake series needed, error bars kept)
                    col_e = (p.get("colors") or {}).get(e["x"]) or color_for(p, e["x"], xs.index(e["x"]))
                kw = dict(color=col_e, edgecolor=p.get("edgecolor", "black"), linewidth=lw,
                          label=(s if first and s else None))
                if ptype == "hbar":
                    b = ax.barh(xi + off, e["value"], height=bw * 0.92, **kw)[0]
                else:
                    b = ax.bar(xi + off, e["value"], width=bw * 0.92, bottom=bottom, **kw)[0]
                if first and s:
                    labels_for_legend.append(s)
                first = False
                gid = "%s-bar-%d" % (pid, len(drawn))
                b.set_gid(gid)
                e.update(gid=gid, kind="bar", pos=xi + off, color=col_e, bottom=bottom)
                drawn.append(e)
                if ptype == "stacked_bar":
                    base[xi] = bottom + e["value"]
                if e.get("err") and ptype != "stacked_bar":
                    lo_, hi_ = e["err"]
                    if ptype == "hbar":
                        ln, = ax.plot([e["value"] - lo_, e["value"] + hi_], [xi + off] * 2, color="black", lw=lw)
                    else:
                        ln, = ax.plot([xi + off] * 2, [e["value"] - lo_, e["value"] + hi_], color="black", lw=lw)
                    eg = gid.replace("-bar-", "-err-")
                    ln.set_gid(eg)
                    e["err_gid"] = eg
                    cap = bw * 0.16
                    for yy in (e["value"] - lo_, e["value"] + hi_):
                        if ptype == "hbar":
                            ax.plot([yy] * 2, [xi + off - cap, xi + off + cap], color="black", lw=lw)
                        else:
                            ax.plot([xi + off - cap, xi + off + cap], [yy] * 2, color="black", lw=lw)
                if p.get("points") and e.get("raw") and ptype != "hbar":
                    k = len(e["raw"])
                    offs = [((j - (k - 1) / 2) / max(k, 1)) * bw * 0.5 for j in range(k)]
                    sc_ = ax.scatter([xi + off + o for o in offs], e["raw"], s=preset.get("marker_size", 3) ** 2,
                                     facecolor="white", edgecolor="black", linewidth=lw * 0.8, zorder=3)
                    pg = gid.replace("-bar-", "-pts-")
                    sc_.set_gid(pg)
                    e["pts_gid"] = pg
        if ptype == "hbar":
            ax.set_yticks(range(len(xs)))
            ax.set_yticklabels(xs)
            ax.invert_yaxis()
        else:
            ax.set_xticks(range(len(xs)))
            ax.set_xticklabels(xs)
    elif ptype in ("line", "scatter"):
        catx = any(e.get("xnum") is None for e in els)
        for si, s in enumerate(series):
            col = color_for(p, s, si)
            pts = [e for e in els if e["series"] == s]
            if not catx:
                pts.sort(key=lambda e: e["xnum"])
            X = [xs.index(e["x"]) if catx else e["xnum"] for e in pts]
            Y = [e["value"] for e in pts]
            mk = (p.get("markers") or ["o", "s", "^", "D", "v", "P"])[si % 6]
            lsx = p.get("linestyles")
            if isinstance(lsx, dict):
                ls_ = lsx.get(s, "-")
            elif isinstance(lsx, list) and lsx:
                ls_ = lsx[si % len(lsx)]
            else:
                ls_ = "-"
            ls_ = {"solid": "-", "dashed": "--", "dotted": ":", "dashdot": "-."}.get(str(ls_), str(ls_))
            if ptype == "line":
                ln, = ax.plot(X, Y, color=col, lw=lw * 1.5, ls=ls_, marker=mk, ms=preset.get("marker_size", 3),
                              label=s or None)
            else:
                ln, = ax.plot(X, Y, ls="none", color=col, marker=mk, ms=preset.get("marker_size", 3),
                              label=s or None)
            gid = "%s-%s-%d" % (pid, ptype, si)
            ln.set_gid(gid)
            if s:
                labels_for_legend.append(s)
            for j, e in enumerate(pts):
                e.update(gid=gid, kind="marker", marker_index=j, pos=X[j], color=col)
                drawn.append(e)
                if e.get("err"):
                    lo_, hi_ = e["err"]
                    eln, = ax.plot([X[j]] * 2, [e["value"] - lo_, e["value"] + hi_], color=col, lw=lw)
                    eg = "%s-err-%d-%d" % (pid, si, j)
                    eln.set_gid(eg)
                    e["err_gid"] = eg
                if p.get("points") and e.get("raw"):
                    k = len(e["raw"])
                    step = (min([b - a for a, b in zip(sorted(set(X)), sorted(set(X))[1:])] or [1.0]))
                    offs = [((jj - (k - 1) / 2) / max(k, 1)) * step * 0.12 for jj in range(k)]
                    sc_ = ax.scatter([X[j] + o for o in offs], e["raw"], s=(preset.get("marker_size", 3) * 0.8) ** 2,
                                     facecolor="none", edgecolor=col, alpha=0.55, linewidth=lw * 0.7, zorder=2)
                    pg_ = "%s-pts-%d-%d" % (pid, si, j)
                    sc_.set_gid(pg_)
                    e["pts_gid"] = pg_
        if catx:
            ax.set_xticks(range(len(xs)))
            ax.set_xticklabels(xs)
    elif ptype == "box":
        data = [next(e for e in els if e["x"] == x)["raw"] for x in xs]
        bp = ax.boxplot(data, positions=list(range(len(xs))), widths=0.6, patch_artist=True,
                        medianprops=dict(color="black", lw=lw * 1.5), whiskerprops=dict(lw=lw),
                        capprops=dict(lw=lw), boxprops=dict(lw=lw), flierprops=dict(ms=2),
                        showfliers=not p.get("points"))
        for i, x in enumerate(xs):
            e = next(e for e in els if e["x"] == x)
            col = color_for(p, x, i)
            bp["boxes"][i].set_facecolor(col)
            gid = "%s-median-%d" % (pid, i)
            bp["medians"][i].set_gid(gid)
            bp["boxes"][i].set_gid("%s-box-%d" % (pid, i))
            for w_ in (0, 1):
                bp["whiskers"][2 * i + w_].set_gid("%s-whisker-%d-%d" % (pid, i, w_))
            if not p.get("points"):
                bp["fliers"][i].set_gid("%s-flier-%d" % (pid, i))
            wl_, wh_ = (float(bp["whiskers"][2 * i + w_].get_ydata()[1]) for w_ in (0, 1))
            q1_, q3_ = (float(bp["whiskers"][2 * i + w_].get_ydata()[0]) for w_ in (0, 1))
            e["_parts"] = [("box", "box lower edge (Q1)", "%s-box-%d" % (pid, i), q1_),
                           ("box", "box upper edge (Q3)", "%s-box-%d" % (pid, i), q3_),
                           ("whisker", "lower whisker end", "%s-whisker-%d-0" % (pid, i), wl_),
                           ("whisker", "upper whisker end", "%s-whisker-%d-1" % (pid, i), wh_)]
            e["_fliers"] = (None if p.get("points") else
                            ("%s-flier-%d" % (pid, i), [float(v) for v in bp["fliers"][i].get_ydata()]))
            e.update(gid=gid, kind="median", pos=i, value_drawn=e["median"], color=col)
            drawn.append(e)
            if p.get("points") and e.get("raw"):
                # every observation as a dot (deterministic jitter); outliers are then not drawn twice
                k = len(e["raw"])
                offs = [((j % 5) - 2) * 0.06 + (0.015 if (j // 5) % 2 else 0) for j in range(k)]
                sc_ = ax.scatter([i + o for o in offs], e["raw"], s=preset.get("marker_size", 3) ** 2,
                                 facecolor="white", edgecolor="black", linewidth=lw * 0.8, zorder=3)
                sc_.set_gid("%s-pts-%d" % (pid, i))
                e["points_gid"] = "%s-pts-%d" % (pid, i)
        ax.set_xticks(range(len(xs)))
        ax.set_xticklabels(xs)
    elif ptype == "heatmap":
        import matplotlib.cm as cm
        import matplotlib.colors as mcolors
        vals = [e["value"] for e in els]
        vmin = p.get("vmin", min(vals))
        vmax = p.get("vmax", max(vals))
        if p.get("color_scale") == "log":
            norm = mcolors.LogNorm(vmin=vmin, vmax=vmax)
        elif p.get("center") is not None:
            norm = mcolors.TwoSlopeNorm(vcenter=p["center"], vmin=vmin, vmax=vmax)
        else:
            norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
        import matplotlib as _mpl
        cmap = _mpl.colormaps[p.get("cmap", "viridis")] if hasattr(_mpl, "colormaps") else cm.get_cmap(p.get("cmap", "viridis"))
        from matplotlib.patches import Rectangle
        for k, e in enumerate(els):
            i, j = xs.index(e["x"]), series.index(e["series"])
            col = mcolors.to_hex(cmap(norm(e["value"])))
            r = Rectangle((i - 0.5, j - 0.5), 1, 1, facecolor=col, edgecolor="white", lw=lw * 0.5)
            ax.add_patch(r)
            gid = "%s-cell-%d" % (pid, k)
            r.set_gid(gid)
            e.update(gid=gid, kind="cell", pos=(i, j), color=col)
            drawn.append(e)
            if p.get("annotate_values"):
                fmt = p.get("value_format", "{:.2g}")
                lum = sum(int(col[q:q + 2], 16) for q in (1, 3, 5)) / 3
                ax.text(i, j, fmt.format(e["value"]), ha="center", va="center", fontsize=preset["font_size_pt"] - 1,
                        color="black" if lum > 128 else "white")
        ax.set_xlim(-0.5, len(xs) - 0.5)
        ax.set_ylim(len(series) - 0.5, -0.5)
        ax.set_xticks(range(len(xs)))
        ax.set_xticklabels(xs)
        ax.set_yticks(range(len(series)))
        ax.set_yticklabels(series)
        sm = cm.ScalarMappable(norm=norm, cmap=cmap)
        cb = ax.figure.colorbar(sm, ax=ax, fraction=0.05, pad=0.03)
        cb.set_label(p.get("colorbar_label", p.get("y", "")))
        cb.outline.set_linewidth(lw)
        if p.get("color_scale") == "log":
            from matplotlib.ticker import FuncFormatter, NullFormatter, LogLocator
            cb.ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
            cb.ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%g" % v))
            cb.ax.yaxis.set_minor_formatter(NullFormatter())
        rec["colorbar_label"] = p.get("colorbar_label", p.get("y", ""))
    elif ptype == "pie":
        vals = [e["value"] for e in els]
        if any(v < 0 for v in vals):
            issues.add("error", "pie_negative", "panel %s: negative values cannot be pie sectors" % pid, pid)
        tot = sum(vals)
        cols = [color_for(p, e["x"], i) for i, e in enumerate(els)]
        wedges, _t, *_ = ax.pie(vals, labels=[e["x"] for e in els], colors=cols, startangle=90, counterclock=False,
                               wedgeprops=dict(edgecolor="white", linewidth=lw),
                               autopct=p.get("autopct", "%1.1f%%"))
        for i, (w, e) in enumerate(zip(wedges, els)):
            gid = "%s-wedge-%d" % (pid, i)
            w.set_gid(gid)
            e.update(gid=gid, kind="wedge", fraction=e["value"] / tot if tot else 0, angle_deg=abs(w.theta2 - w.theta1),
                     color=cols[i])
            drawn.append(e)
        ax.set_aspect("equal")
    else:
        issues.add("error", "unknown_type", "panel %s: type %r not supported" % (pid, ptype), pid)
    # axes, labels, annotations
    if ptype != "pie":
        if p.get("xlabel") is not None:
            ax.set_xlabel(p["xlabel"])
        if p.get("ylabel") is not None:
            ax.set_ylabel(p["ylabel"])
        if p.get("yscale"):
            (ax.set_xscale if ptype == "hbar" else ax.set_yscale)(p["yscale"])
        if p.get("xscale") and ptype in ("line", "scatter"):
            ax.set_xscale(p["xscale"])
        if p.get("ylim"):
            lim = [None if v is None else float(v) for v in p["ylim"]]
            (ax.set_xlim if ptype == "hbar" else ax.set_ylim)(*lim)
        elif ptype in ("bar", "stacked_bar") and all(e["value"] >= 0 for e in els) and p.get("yscale", "linear") == "linear":
            ax.set_ylim(bottom=0)
        if p.get("xlim") and ptype in ("line", "scatter"):
            ax.set_xlim(*[None if v is None else float(v) for v in p["xlim"]])
        for h in p.get("hlines") or []:
            ax.axhline(h["y"], color=h.get("color", "0.4"), lw=lw, ls=h.get("style", "--"))
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    from matplotlib.ticker import FuncFormatter, NullFormatter
    for axis in (ax.xaxis, ax.yaxis):
        if axis.get_scale() == "log" and not p.get("log_tick_powers"):
            axis.set_major_formatter(FuncFormatter(lambda v, _: "%g" % v))
            axis.set_minor_formatter(NullFormatter())
    if p.get("title"):
        ax.set_title(p["title"])
    italic = set(p.get("italic_labels") or [])
    if italic:
        for t in ax.get_xticklabels() + ax.get_yticklabels():
            if t.get_text() in italic:
                t.set_fontstyle("italic")
    for a in p.get("annotations") or []:
        if not a.get("source"):
            issues.add("warning", "annotation_unsourced", "panel %s: annotation %r has no source (where does this"
                       " mark come from?)" % (pid, a.get("text")), pid)
        if a.get("kind", "bracket") == "bracket" and ptype in ("bar", "box", "line", "scatter"):
            def _pos(x, s_):
                c = [d for d in drawn if d["x"] == str(x) and (s_ is None or d["series"] == str(s_))]
                if not c:
                    return None, []
                return sum(d["pos"] for d in c) / len(c), c
            p1, c1 = _pos(a.get("x1"), a.get("s1"))
            p2, c2 = _pos(a.get("x2", a.get("x1")), a.get("s2"))
            if p1 is None or p2 is None:
                issues.add("error", "annotation_target", "panel %s: bracket targets %s/%s (series %s/%s) not drawn" %
                           (pid, a.get("x1"), a.get("x2"), a.get("s1"), a.get("s2")), pid)
                continue
            tops = [d["value"] + (d.get("err") or (0, 0))[1] for d in c1 + c2]
            tops += [max(d["raw"]) for d in c1 + c2 if d.get("raw")]
            y = float(a.get("y", max(tops) * 1.06 if tops else 1))
            h = float(a.get("h", abs(y) * 0.025 or 0.03))
            if a.get("y") is None:
                # stack brackets that share x range instead of drawing them on top
                # of each other: each new one goes above every placed bracket/mark it overlaps horizontally
                alltops = [d["value"] + (d.get("err") or (0, 0))[1] for d in drawn] + \
                          [max(d["raw"]) for d in drawn if d.get("raw")]
                step = 0.09 * (max(alltops) if alltops else abs(y) or 1)
                lo_x, hi_x = min(p1, p2) - 0.3, max(p1, p2) + 0.3
                for (a_lo, a_hi, a_top) in rec.get("_brackets", []):
                    if a_lo < hi_x and lo_x < a_hi and y < a_top + step * 0.6:
                        y = a_top + step * 0.6
                rec.setdefault("_brackets", []).append((min(p1, p2) - 0.3, max(p1, p2) + 0.3, y + h + step * 0.5))
            if abs(p2 - p1) > 1e-9:
                ln, = ax.plot([p1, p1, p2, p2], [y, y + h, y + h, y], color="black", lw=lw)
                ln.set_gid("%s-sig-%d" % (pid, len(rec.get("annotations", []))))
            rec["_ann_top"] = max(rec.get("_ann_top", float("-inf")), y + h)
            t = ax.text((p1 + p2) / 2, y + h, a.get("text", "*"), ha="center", va="bottom")
            t.set_gid("%s-sigtext-%d" % (pid, len(rec.get("annotations", []))))
            rec.setdefault("annotations", []).append({"text": a.get("text"), "x1": a.get("x1"), "x2": a.get("x2", a.get("x1")),
                                                     "s1": a.get("s1"), "s2": a.get("s2"), "source": a.get("source"),
                                                     "gid": "%s-sigtext-%d" % (pid, len(rec.get("annotations", [])))})
        elif a.get("kind") == "text":
            if not a.get("axes_coords") and isinstance(a.get("x"), str) and to_num(a["x"])[1] != "ok":
                c = [d for d in drawn if d["x"] == a["x"]]
                if not c:
                    issues.add("error", "annotation_target", "panel %s: text annotation x=%r is not a drawn category; "
                               "use a bracket with only x1 for a mark above one category" % (pid, a["x"]), pid)
                    continue
                a = dict(a, x=sum(d["pos"] for d in c) / len(c))
            if a.get("y") is None or a.get("x") is None:
                issues.add("error", "annotation_target", "panel %s: text annotation needs x and y" % pid, pid)
                continue
            t = ax.text(a["x"], a["y"], a["text"], transform=ax.transAxes if a.get("axes_coords") else ax.transData,
                        ha=a.get("ha", "center"), fontsize=a.get("fontsize"))
            rec.setdefault("annotations", []).append({"text": a.get("text"), "source": a.get("source")})
    if rec.get("_ann_top") is not None and ptype in ("bar", "box", "line", "scatter"):
        lo_, hi_ = ax.get_ylim()
        need = rec["_ann_top"] + 0.09 * (hi_ - lo_)
        if need > hi_:
            if p.get("ylim") and p["ylim"][1] is not None:
                issues.add("warning", "annotation_clipped", "panel %s: significance marks reach %.4g above ylim top %.4g"
                           % (pid, rec["_ann_top"], hi_), pid)
            else:
                ax.set_ylim(lo_, need)
                issues.add("info", "auto_fix", "panel %s: y range extended to %.4g so significance marks are inside the axes"
                           % (pid, need), pid, fix="ylim top %.4g" % need)
        rec.pop("_ann_top", None)
    rec.pop("_brackets", None)
    leg_mode = p.get("legend", "auto")
    rec["legend_expected"] = labels_for_legend if ptype not in ("pie", "heatmap", "box") else []
    if labels_for_legend and leg_mode != "none" and ptype not in ("pie", "heatmap", "box"):
        lt = p.get("legend_title")
        if leg_mode == "outside":
            ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.0, 1.0), title=lt)
        elif leg_mode == "below":
            ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=min(4, len(labels_for_legend)), title=lt)
        else:
            ax.legend(frameon=False, loc="best" if leg_mode == "auto" else leg_mode, title=lt)
    if p.get("label"):
        t = ax.annotate(p["label"], xy=(0, 1), xycoords="axes fraction", xytext=(-12, 7), textcoords="offset points",
                        ha="right", va="bottom", fontsize=preset.get("panel_label_size_pt", 8), fontweight="bold")
        t.set_gid("%s-panel-label" % pid)
    return drawn


# ----------------------------------------------------------------------------------------------- SVG readback
def _nums(d):
    toks = re.findall(r"[MLHVCZmlhvcz]|-?\d*\.?\d+(?:e-?\d+)?", d)
    pts, cmd, buf = [], None, []
    for t in toks:
        if t.isalpha():
            cmd, buf = t, []
            continue
        buf.append(float(t))
        if cmd in ("M", "L", "C") and len(buf) == 2:
            pts.append(tuple(buf))
            buf = []
    return pts


def svg_index(svg_path):
    tree = ET.parse(svg_path)
    root = tree.getroot()
    vb = [float(v) for v in root.get("viewBox").split()]
    ids = {}
    for g in root.iter():
        gid = g.get("id")
        if gid and re.match(r"^[A-Za-z0-9_]+-(bar|err|pts|line|scatter|median|box|whisker|flier|cell|wedge|sig|sigtext|panel)", gid):
            pts, uses, fills = [], [], []
            for c in g.iter():
                if c.tag == SVGNS + "path" and c.get("d"):
                    pts += _nums(c.get("d"))
                    m = re.search(r"fill:\s*(#[0-9a-fA-F]{6})", c.get("style", ""))
                    if m:
                        fills.append(m.group(1).lower())
                if c.tag == SVGNS + "use" and c.get("x") is not None:
                    uses.append((float(c.get("x")), float(c.get("y"))))
            ids[gid] = {"pts": pts, "uses": uses, "fills": fills}
    texts = []
    for t in root.iter(SVGNS + "text"):
        s = "".join(t.itertext()).strip()
        if s:
            texts.append(s)
    return {"viewbox": vb, "ids": ids, "texts": texts, "n_text": len(texts),
            "n_path_text_glyphs": len([1 for u in root.iter(SVGNS + "use") if (u.get(XLINK) or "").startswith("#DejaVu")])}


def make_inverse(ax, W, H, which):
    """svg coordinate -> data value for axis 'x' or 'y' using the saved figure-fraction position."""
    pos = ax.get_position()
    if which == "y":
        lo_s, hi_s = H - pos.y0 * H, H - pos.y1 * H
        lim, scale = ax.get_ylim(), ax.get_yscale()
    else:
        lo_s, hi_s = pos.x0 * W, pos.x1 * W
        lim, scale = ax.get_xlim(), ax.get_xscale()

    def f(v):
        t = (v - lo_s) / (hi_s - lo_s)
        if scale == "log":
            return 10 ** (math.log10(lim[0]) + t * (math.log10(lim[1]) - math.log10(lim[0])))
        return lim[0] + t * (lim[1] - lim[0])
    return f, lim, scale


def readback(svg, axes_by_pid, panels, drawn_by_pid, issues):
    W, H = svg["viewbox"][2], svg["viewbox"][3]
    out = []
    for p in panels:
        pid = p["id"]
        ax = axes_by_pid.get(pid)
        if ax is None:
            continue
        ptype = p.get("type", "bar")
        vaxis = "x" if ptype == "hbar" else "y"
        inv, lim, scale = make_inverse(ax, W, H, vaxis)
        rng = (math.log10(lim[1]) - math.log10(lim[0])) if scale == "log" else (lim[1] - lim[0])
        for e in drawn_by_pid.get(pid, []):
            g = svg["ids"].get(e["gid"])
            rb, ok, note = None, None, ""
            if g is None:
                note = "gid missing in SVG"
                ok = False
            elif e["kind"] == "bar" and g["pts"]:
                coords = [c[0] if vaxis == "x" else c[1] for c in g["pts"]]
                vals = [inv(c) for c in coords]
                base = e.get("bottom", 0.0)
                far = max(vals, key=lambda v: abs(v - base))
                rb = far - base if ptype == "stacked_bar" else far
                if scale == "log":
                    rb = max(vals)
            elif e["kind"] == "marker":
                j = e.get("marker_index", 0)
                if j < len(g["uses"]):
                    rb = inv(g["uses"][j][1])
                elif g["pts"] and j < len(g["pts"]):
                    rb = inv(g["pts"][j][1])
            elif e["kind"] == "median" and g["pts"]:
                rb = inv(g["pts"][0][1])
            elif e["kind"] == "cell":
                rb = None
                ok = bool(e["color"].lower() in g["fills"])
                note = "fill %s %s colormap(value)" % (g["fills"][:1], "==" if ok else "!=")
            elif e["kind"] == "wedge":
                swept = wedge_sweep(g["pts"])
                note = "sector %.2f deg = %.4f of total" % (e["angle_deg"], e["fraction"])
                if swept is None:
                    note += "; not read back (sector outline not parsed)"
                else:
                    ok = bool(abs(swept - e["angle_deg"]) < 0.5 or abs(360 - abs(swept - e["angle_deg"])) < 0.5)
                    note += "; SVG outline sweeps %.2f deg" % swept
                rb = None
            target = e.get("value_drawn", e["value"])
            if rb is not None:
                if scale == "log" and target > 0 and rb > 0:
                    dev = abs(math.log10(rb) - math.log10(target)) / rng if rng else 0
                else:
                    dev = abs(rb - target) / abs(rng) if rng else 0
                ok = bool(dev < 0.005)
                note = "readback %.6g vs source %.6g (%.3f%% of axis range)" % (rb, target, 100 * dev)
                if not ok and lim[1] < target:
                    note += "; value above axis limit (clipped)"
            if e.get("err_gid") and g is not None:
                ge = svg["ids"].get(e["err_gid"])
                if ge and ge["pts"]:
                    ev = sorted(inv(c[0] if vaxis == "x" else c[1]) for c in ge["pts"])
                    lo_, hi_ = e["err"]
                    edev = (abs(ev[0] - (target - lo_)) + abs(ev[-1] - (target + hi_))) / abs(rng) if rng else 0
                    note += "; error bar [%.4g, %.4g] %s" % (ev[0], ev[-1], "ok" if edev < 0.01 else "MISMATCH")
                    ok = bool(ok and edev < 0.01) if ok is not None else ok
            if ok is False:
                issues.add("error", "readback_mismatch", "panel %s %s: %s" % (pid, e["gid"], note), pid)
            elif ok is None:
                issues.add("warning", "mark_not_read_back", "panel %s %s: %s" % (pid, e["gid"], note or "geometry not found in the SVG"), pid)
            e["readback"] = rb
            e["readback_ok"] = ok
            e["readback_note"] = note
            out.append(e)
    return out


def wedge_sweep(pts):
    """Sector angle in degrees from the written outline (arc points, then the centre)."""
    if len(pts) < 4:
        return None
    n = len(pts) - 1
    while n > 1 and pts[n] == pts[0]:  # closing point
        n -= 1
    (cx, cy), start, end = pts[n], pts[0], pts[n - 1]
    r = [math.hypot(x - cx, y - cy) for x, y in (start, end)]
    if min(r) <= 0 or abs(r[0] - r[1]) > 0.01 * max(r):
        return None
    a = [math.degrees(math.atan2(-(y - cy), x - cx)) for x, y in (start, end)]
    return (a[1] - a[0]) % 360


def part_rows(svg, axes_by_pid, panels, drawn_by_pid, issues):
    """Map rows for marks that belong to an element: replicate points, box edges, whiskers, outliers, each read back
    from the written SVG. Returns [(parent element, row fields)]; a mark that cannot be read back says so."""
    W, H = svg["viewbox"][2], svg["viewbox"][3]
    out = []
    for p in panels:
        ax = axes_by_pid.get(p["id"])
        if ax is None:
            continue
        inv, lim, scale = make_inverse(ax, W, H, "y")

        def add(e, eid, glyph, value, rb, how, rows=None, cells=None):
            ok, note = None, "not read back: mark not found in the SVG, or mark count differs from the data"
            if not min(lim) <= value <= max(lim):
                ok, rb, note = False, None, "value outside the axis limits: not visible in the figure"
                issues.add("warning", "point_outside_axis", "panel %s %s: %s %.6g lies outside the axis limits (not visible):"
                           " widen ylim or state it in the caption" % (p["id"], eid, glyph, value), p["id"])
            elif rb is not None:
                if scale == "log" and rb > 0 and value > 0:
                    dev = abs(math.log10(rb) - math.log10(value)) / abs(math.log10(lim[1]) - math.log10(lim[0]))
                else:
                    dev = abs(rb - value) / abs(lim[1] - lim[0])
                ok = bool(dev < 0.005)
                note = "readback %.6g vs source %.6g (%.3f%% of axis range)" % (rb, value, 100 * dev)
                if not ok:
                    issues.add("error", "readback_mismatch", "panel %s %s: %s" % (p["id"], eid, note), p["id"])
            if ok is None:
                issues.add("warning", "mark_not_read_back", "panel %s %s: %s %.6g: %s" % (p["id"], eid, glyph, value, note), p["id"])
            out.append((e, {"element_id": eid, "glyph": glyph, "value": value, "derivation": how, "rows": rows or e["rows"],
                            "cells": cells if cells is not None else e.get("cells"), "readback": rb, "readback_ok": ok,
                            "readback_note": note}))
        for e in drawn_by_pid.get(p["id"], []):
            parent = e["gid"] + ("[%d]" % e["marker_index"] if e["kind"] == "marker" else "")
            for kind, glyph, gid, v in e.get("_parts") or []:
                g = svg["ids"].get(gid)
                ys = [inv(c[1]) for c in g["pts"]] if g and g["pts"] else []
                rb = (max(ys) if "upper" in glyph else min(ys)) if ys else None
                add(e, "%s[%s]" % (gid, glyph), glyph, v, rb, "%s computed by matplotlib from the %d values of %s" % (glyph, len(e["raw"]), parent))
            fl = e.get("_fliers")
            if fl and fl[1]:
                g = svg["ids"].get(fl[0])
                us = [u[1] for u in g["uses"]] if g else []
                left = list(range(len(e["raw"])))
                for k, v in enumerate(fl[1]):
                    j = min(left, key=lambda q: abs(e["raw"][q] - v))
                    left.remove(j)
                    add(e, "%s[%d]" % (fl[0], k), "outlier point", v, inv(us[k]) if len(us) == len(fl[1]) else None,
                        "single observation outside the whiskers of %s" % parent, [e["rows"][j]], [(e.get("cells") or [""] * (j + 1))[j]])
            gid = e.get("pts_gid") or e.get("points_gid")
            if gid and e.get("raw"):
                g = svg["ids"].get(gid)
                us = [u[1] for u in g["uses"]] if g else []
                for j, v in enumerate(e["raw"]):
                    add(e, "%s[%d]" % (gid, j), "replicate point", v, inv(us[j]) if len(us) == len(e["raw"]) else None,
                        "single observation of %s (drawn with a small horizontal offset)" % parent, [e["rows"][j]],
                        [(e.get("cells") or [""] * (j + 1))[j]])
    return out


def png_info(path):
    with open(path, "rb") as f:
        b = f.read()
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        return {"ok": False}
    import struct
    w, h, bd, ct = struct.unpack(">IIBB", b[16:26])
    info = {"ok": True, "width_px": w, "height_px": h, "bit_depth": bd,
            "colour_type": {0: "gray", 2: "RGB", 3: "palette", 4: "gray+alpha", 6: "RGBA"}.get(ct, ct)}
    i = b.find(b"pHYs")
    if i > 0:
        ppux, ppuy, unit = struct.unpack(">IIB", b[i + 4:i + 13])
        if unit == 1:
            info["dpi"] = round(ppux * 0.0254)
    return info


def pdf_fonts(path):
    try:
        r = subprocess.run(["pdffonts", path], capture_output=True, text=True, timeout=20)
        lines = r.stdout.splitlines()[2:]
        fonts = []
        for ln in lines:
            parts = ln.split()
            if len(parts) >= 5:
                # name type... emb sub uni object ID
                emb = parts[-5] if len(parts) >= 7 else "?"
                fonts.append({"name": parts[0], "embedded": emb == "yes"})
        return {"tool": "pdffonts", "fonts": fonts, "all_embedded": all(f["embedded"] for f in fonts) if fonts else None}
    except Exception:
        data = open(path, "rb").read()
        n_ff = len(re.findall(rb"/FontFile[23]?", data))
        n_f = len(re.findall(rb"/Type\s*/Font\b", data))
        return {"tool": "byte-scan", "font_objects": n_f, "embedded_font_files": n_ff,
                "all_embedded": n_ff > 0 if n_f else None}


def pixel_check(png_path, drawn, axes_by_pid, W, H, dpi, issues):
    try:
        from PIL import Image
    except Exception:
        return {"done": False, "reason": "PIL not available"}
    im = Image.open(png_path).convert("RGB")
    sx = im.width / W
    nonbg = 0
    tot = 0
    small = im.resize((max(1, im.width // 8), max(1, im.height // 8)))
    raw = small.tobytes()
    for k in range(0, len(raw), 3):
        tot += 1
        if raw[k:k + 3] != b"\xff\xff\xff":
            nonbg += 1
    checked, bad = 0, []
    for e in drawn:
        if e["kind"] not in ("bar", "cell") or not e.get("_svg_center"):
            continue
        cx, cy = e["_svg_center"]
        x, y = int(cx * sx), int(cy * sx)
        if not (0 <= x < im.width and 0 <= y < im.height):
            continue
        got = im.getpixel((x, y))
        want = tuple(int(e["color"].lstrip("#")[k:k + 2], 16) for k in (0, 2, 4)) if e["color"].startswith("#") else None
        checked += 1
        if want and max(abs(a - b) for a, b in zip(got, want)) > 40:
            bad.append({"gid": e["gid"], "expected": e["color"], "png_pixel": "#%02x%02x%02x" % got})
    if bad:
        issues.add("warning", "pixel_colour", "PNG pixels at %d glyph centres differ from the drawn colour (occluded?): %s"
                   % (len(bad), bad[:5]))
    return {"done": True, "non_background_fraction": round(nonbg / max(tot, 1), 4), "glyph_centres_checked": checked,
            "colour_mismatches": bad}


def text_overlaps(fig, issues):
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    texts = []
    hidden = set()
    for ax_ in fig.axes:
        for axis in (ax_.xaxis, ax_.yaxis):
            lo, hi = sorted(axis.get_view_interval())
            span = (hi - lo) * 1e-6
            for tk in axis.get_major_ticks() + axis.get_minor_ticks():
                if not (lo - span <= tk.get_loc() <= hi + span):
                    hidden.add(id(tk.label1))
                    hidden.add(id(tk.label2))
    for t in fig.findobj(lambda a: a.__class__.__name__ in ("Text", "Annotation")):
        if id(t) in hidden or not t.get_visible() or not t.get_text().strip():
            continue
        try:
            bb = t.get_window_extent(r)
        except Exception:
            continue
        if bb.width <= 0:
            continue
        texts.append((t, bb))
    fb = fig.bbox
    clash, out = [], []
    for i in range(len(texts)):
        t, bb = texts[i]
        if bb.x0 < fb.x0 - 1 or bb.x1 > fb.x1 + 1 or bb.y0 < fb.y0 - 1 or bb.y1 > fb.y1 + 1:
            out.append(t.get_text()[:40])
        for j in range(i + 1, len(texts)):
            u, cc = texts[j]
            ix = min(bb.x1, cc.x1) - max(bb.x0, cc.x0)
            iy = min(bb.y1, cc.y1) - max(bb.y0, cc.y0)
            # same-row labels (ticks) need a visible gap: renderer metrics differ by a few pt between draws
            same_row = abs(bb.y0 - cc.y0) < 1 and abs(bb.height - cc.height) < 2
            if (ix > -3 if same_row else ix > 1) and iy > 1:
                clash.append((t, u))
    return texts, clash, out


def legend_occludes(fig):
    r = fig.canvas.get_renderer()
    hits = []
    for ax in fig.axes:
        leg = ax.get_legend()
        if not leg:
            continue
        lb = leg.get_window_extent(r)
        for art in ax.patches + ax.lines + ax.collections:
            try:
                bb = art.get_window_extent(r)
            except Exception:
                continue
            if bb.width <= 0 or bb.height <= 0 or bb.width > fig.bbox.width * 0.9:
                continue
            if min(lb.x1, bb.x1) - max(lb.x0, bb.x0) > 1 and min(lb.y1, bb.y1) - max(lb.y0, bb.y0) > 1:
                hits.append(ax)
                break
    return hits


# ----------------------------------------------------------------------------------------------- render
_SUP = str.maketrans("-+0123456789()n", "\u207b\u207a\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207d\u207e\u207f")


_UNIT_TOK = re.compile(r"^(m|s|g|L|l|h|d|K|cm|mm|\u00b5m|\u03bcm|nm|km|kg|mg|\u00b5g|\u03bcg|ng|mL|\u00b5L|\u03bcL|ha|min|mol|mmol|\u00b5mol|\u03bcmol|nmol|cell|cells|Pa|N|J|W)(-[1-4]|[23])$")


def unit_exponents(text):
    """In the unit part of a label - the last (...) or [...] group - 'mg L-1 h-1' -> 'mg L\u207b\u00b9 h\u207b\u00b9' and
    'mm2' -> 'mm\u00b2' for known unit symbols only (names such as 'clone-5' outside the unit group are untouched)."""
    if not isinstance(text, str):
        return text
    m = re.search(r"[(\[]([^()\[\]]*)[)\]]\s*$", text)
    if not m:
        return text
    toks = re.split(r"(\s+|[\u00b7*/])", m.group(1))
    out = []
    for t in toks:
        u = _UNIT_TOK.match(t)
        if u and not (u.group(2) in ("2", "3") and u.group(1) not in ("m", "cm", "mm", "km", "\u00b5m", "\u03bcm", "nm")):
            out.append(u.group(1) + u.group(2).translate(_SUP))
        else:
            out.append(t)
    return text[:m.start(1)] + "".join(out) + text[m.end(1):]


def caret_superscripts(text):
    """'L^-1 h^{-1}' -> 'L\u207b\u00b9 h\u207b\u00b9' (unit exponents typed with a caret become real superscripts)."""
    if not isinstance(text, str) or "^" not in text:
        return text
    return re.sub(r"\^\{([-+]?[0-9n]+)\}|\^([-+]?[0-9]+|n)", lambda m: (m.group(1) or m.group(2)).translate(_SUP), text)


def render(spec_path, out_dir):
    with open(spec_path, encoding="utf-8") as f:
        spec = json.load(f)
    presets = load_presets()
    pname = spec.get("preset", "generic")
    preset = dict(presets["presets"].get(pname) or presets["presets"]["generic"])
    preset.update(spec.get("style") or {})
    issues = Issues()
    for p_ in spec.get("panels") or []:
        for k_ in ("xlabel", "ylabel", "title", "colorbar_label", "legend_title"):
            v_ = p_.get(k_)
            nv_ = unit_exponents(caret_superscripts(v_)) if k_ != "title" else caret_superscripts(v_)
            if nv_ != v_:
                p_[k_] = nv_
                issues.add("info", "superscript", "%s: caret exponents rendered as superscripts: %r -> %r" % (k_, v_, nv_), panel=p_.get("id"))
    os.makedirs(out_dir, exist_ok=True)
    fid = spec.get("figure_id", "figure")
    tables = {}
    spec_dir = os.path.dirname(os.path.abspath(spec_path))
    for key, src in (spec.get("data_sources") or {}).items():
        if src.get("path") and not os.path.isabs(src["path"]):  # relative paths (source/ bundle) resolve from the spec
            src["path"] = os.path.normpath(os.path.join(spec_dir, src["path"]))
        try:
            tables[key] = load_table(src)
        except Exception as ex:
            issues.add("error", "data_source", "%s: %s" % (key, ex))
    for key, src in (spec.get("data_sources") or {}).items():
        if key in tables:
            apply_transforms(tables[key], src.get("transforms") or [], issues, key)
    panels = spec.get("panels") or []
    if spec.get("colors"):  # one colour per entity across all panels (series and categories); panel colours win
        for p in panels:
            p["colors"] = dict(spec["colors"], **(p.get("colors") or {}))
    els_by_pid = {}
    for p in panels:
        t = tables.get(p.get("source"))
        if t is None:
            issues.add("error", "no_source", "panel %s: source %r not loaded" % (p.get("id"), p.get("source")), p.get("id"))
            continue
        els_by_pid[p["id"]] = build_elements(p, t, issues)
        # unit consistency: header unit vs axis label unit
        yc = p.get("y")
        hu = unit_of(yc)
        lab = p.get("ylabel") if p.get("type") != "hbar" else p.get("xlabel")
        if p.get("type") not in ("pie", "heatmap"):
            if not lab:
                issues.add("error", "axis_label_missing", "panel %s: value axis has no label" % p["id"], p["id"])
            elif not unit_of(lab) and not p.get("unitless"):
                issues.add("warning", "unit_missing", "panel %s: value-axis label %r has no unit in () or []; set"
                           " unitless:true if it is a ratio/score" % (p["id"], lab), p["id"])
            ua, ub = (hu or "").replace(" ", "").lower(), (unit_of(lab) or "").replace(" ", "").lower()
            if hu and lab and unit_of(lab) and ua != ub and not (ua in ub or ub in ua):
                issues.add("warning", "unit_mismatch", "panel %s: source column unit %r vs axis unit %r - check scale"
                           " factor" % (p["id"], hu, unit_of(lab)), p["id"])
        vals = [abs(e["value"]) for e in els_by_pid[p["id"]] if e.get("value")]
        if vals and p.get("yscale", "linear") == "linear" and min(vals) > 0 and max(vals) / min(vals) > 1e3:
            issues.add("warning", "magnitude_span", "panel %s: values span %.0e-fold on a linear axis; small values"
                       " will be invisible (consider yscale:log or a broken axis)" % (p["id"], max(vals) / min(vals)), p["id"])
        if p.get("type") not in ("pie", "heatmap", "box") and (p.get("err") or p.get("err_low") or p.get("aggregate", "none") in ("mean_sd", "mean_sem", "mean_ci95")):
            if not p.get("err_label"):
                issues.add("warning", "err_meaning", "panel %s: error bars drawn but err_label (e.g. 'mean +/- s.d., n=8')"
                           " not set; state it in the caption" % p["id"], p["id"])
    if not any(els_by_pid.values()):
        rep = {"version": VERSION, "status": "failed", "issues": issues.items}
        json.dump(rep, open(os.path.join(out_dir, "report.json"), "w"), indent=1)
        print(json.dumps({"status": "failed", "issues": issues.items}, indent=1)[:3500])
        return 2
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return fallback_render(spec, els_by_pid, out_dir, issues)
    # fonts
    texts = []
    for p in panels:
        texts += [str(p.get(k, "")) for k in ("xlabel", "ylabel", "title", "label", "colorbar_label")]
        texts += [e["x"] + " " + e["series"] for e in els_by_pid.get(p["id"], [])]
        texts += [str(a.get("text", "")) for a in p.get("annotations") or []]
    chain, font_files = resolve_fonts(spec, preset, texts, issues)
    fs = preset["font_size_pt"]
    matplotlib.rcParams.update({
        "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42, "path.simplify": False,
        "font.family": chain, "font.size": fs, "axes.labelsize": fs, "xtick.labelsize": fs - 1,
        "ytick.labelsize": fs - 1, "legend.fontsize": fs - 1, "axes.titlesize": fs,
        "axes.linewidth": preset.get("line_width_pt", 0.75), "xtick.major.width": preset.get("line_width_pt", 0.75),
        "ytick.major.width": preset.get("line_width_pt", 0.75), "axes.unicode_minus": False,
        "svg.hashsalt": "figkit", "pdf.compression": 6})
    rows_, cols_ = spec.get("layout") or [1, len(panels)]
    wmm, hmm = spec.get("size_mm") or [preset.get("width_mm", 89), preset.get("height_mm", 70)]
    if wmm > preset.get("max_width_mm", 1e9):
        issues.add("warning", "too_wide", "width %s mm exceeds %s max %s mm" % (wmm, pname, preset["max_width_mm"]))
    fig = plt.figure(figsize=(wmm / 25.4, hmm / 25.4), dpi=72, layout="constrained")
    fig.get_layout_engine().set(w_pad=2 / 72, h_pad=2 / 72)
    grid = fig.add_gridspec(rows_, cols_)
    axes_by_pid, drawn_by_pid, rec = {}, {}, {}
    for i, p in enumerate(panels):
        if p["id"] not in els_by_pid:
            continue
        span = p.get("grid")  # [row, col, rowspan, colspan]
        if span and (len(span) != 4 or span[2] < 1 or span[3] < 1 or span[0] + span[2] > rows_ or span[1] + span[3] > cols_):
            issues.add("warning", "grid_ignored", "panel %s: grid %s invalid for layout %s; using the next free cell"
                       % (p["id"], span, [rows_, cols_]), p["id"])
            span = None
        if span:
            ax = fig.add_subplot(grid[span[0]:span[0] + span[2], span[1]:span[1] + span[3]])
        else:
            ax = fig.add_subplot(grid[i // cols_, i % cols_])
        axes_by_pid[p["id"]] = ax
        rec[p["id"]] = {}
        drawn_by_pid[p["id"]] = draw_panel(ax, p, els_by_pid[p["id"]], preset, issues, rec[p["id"]])
    # layout auto-fixes: rotate crowded tick labels, move occluding legends
    fixes = []
    for attempt in range(2):
        txts, clash, outside = text_overlaps(fig, issues)
        tick_clash = set()
        for a, b in clash:
            for pid, ax in axes_by_pid.items():
                if a in ax.get_xticklabels() and b in ax.get_xticklabels():
                    tick_clash.add(pid)
        for pid in tick_clash:
            ax = axes_by_pid[pid]
            for t in ax.get_xticklabels():
                t.set_rotation(45)
                t.set_ha("right")
                t.set_rotation_mode("anchor")
            fixes.append("panel %s: x tick labels overlapped -> rotated 45 deg" % pid)
        occl = legend_occludes(fig)
        for ax in occl:
            pid = [k for k, v in axes_by_pid.items() if v is ax][0]
            p_ = next(p for p in panels if p["id"] == pid)
            if p_.get("legend", "auto") in ("auto", "best"):
                ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.0, 1.0), title=p_.get("legend_title"))
                fixes.append("panel %s: legend overlapped data -> moved outside right" % pid)
        if not tick_clash and not occl:
            break
    txts, clash, outside = text_overlaps(fig, issues)
    for a, b in clash:
        issues.add("warning", "text_overlap", "text %r overlaps %r" % (a.get_text()[:30], b.get_text()[:30]))
    for s in outside:
        issues.add("warning", "text_clipped", "text %r extends beyond the figure edge" % s)
    for ax in legend_occludes(fig):
        issues.add("warning", "legend_occludes_data", "a legend overlaps plotted data")
    for f_ in fixes:
        issues.add("info", "auto_fix", f_, fix=f_)
    if spec.get("caption"):
        rec["caption"] = spec["caption"]
    exp = spec.get("export") or {}
    dpi = int(exp.get("dpi", preset.get("dpi", 600)))
    transparent = bool(exp.get("transparent", False))
    meta_svg = {"Title": spec.get("title", fid), "Date": None,  # no run date: reruns give the same file
                "Description": "generated by %s from %s" % (VERSION, os.path.basename(spec_path))}
    svg_p = os.path.join(out_dir, fid + ".svg")
    fig.savefig(svg_p, format="svg", transparent=transparent, metadata=meta_svg)
    fig.set_layout_engine("none")
    terms = sorted({str(t) for t in (spec.get("italic_terms") or []) if str(t).strip()}, key=len, reverse=True)
    if terms:
        # names inside longer labels ("lineZ-4, batch 9", titles): SVG keeps live text with an italic <tspan>;
        # PDF/PNG use mathtext italics for the same substrings
        pat_t = re.compile("|".join(re.escape(t) for t in terms))

        def _mt(txt):
            return pat_t.sub(lambda m: r"$\mathit{%s}$" % m.group(0).replace(" ", r"\ ").replace("-", r"\text{-}"), txt)
        for ax_ in fig.axes:  # tick labels are regenerated at draw time: replace them through the axis
            for axis in (ax_.xaxis, ax_.yaxis):
                labs = axis.get_ticklabels()
                if not any(pat_t.search(l.get_text() or "") and "$" not in l.get_text() for l in labs):
                    continue
                props = [(l.get_rotation(), l.get_ha(), l.get_fontstyle()) for l in labs]
                new = [l.get_text() if (l.get_fontstyle() == "italic" or "$" in l.get_text()) else _mt(l.get_text()) for l in labs]
                axis.set_ticks(axis.get_ticklocs())
                axis.set_ticklabels(new)
                for l, (rot, ha, fs) in zip(axis.get_ticklabels(), props):
                    l.set_rotation(rot)
                    l.set_ha(ha)
                    l.set_fontstyle(fs)
        for t in fig.findobj(lambda a: a.__class__.__name__ in ("Text", "Annotation")):
            txt = t.get_text()
            if txt and "$" not in txt and pat_t.search(txt) and t.get_fontstyle() != "italic":
                t.set_text(_mt(txt))
        raw = open(svg_p, encoding="utf-8").read()

        def _tsp(m):
            body = pat_t.sub(lambda k: '<tspan style="font-style: italic">' + k.group(0) + "</tspan>", m.group(2))
            return m.group(1) + body + m.group(3)
        raw, nrep = re.subn(r"(<text\b[^>]*>)([^<]+)(</text>)", lambda m: _tsp(m) if pat_t.search(m.group(2)) else m.group(0), raw)
        open(svg_p, "w", encoding="utf-8").write(raw)
        issues.add("info", "italic_terms", "italic terms %s applied in SVG (<tspan>) and PDF/PNG (mathtext)" % terms)
    pdf_p = os.path.join(out_dir, fid + ".pdf")
    fig.savefig(pdf_p, format="pdf", transparent=transparent,
                metadata={"Title": spec.get("title", fid), "Creator": VERSION, "CreationDate": None})
    png_p = os.path.join(out_dir, fid + ".png")
    fig.savefig(png_p, format="png", dpi=dpi, transparent=transparent)
    for extra in exp.get("formats") or []:
        if extra.lower() in ("eps", "tif", "tiff", "jpg"):
            try:
                fig.savefig(os.path.join(out_dir, fid + "." + extra.lower()), dpi=dpi)
            except Exception as ex:
                issues.add("warning", "export_failed", "%s export failed: %s" % (extra, ex))
    svg = svg_index(svg_p)
    W, H = svg["viewbox"][2], svg["viewbox"][3]
    drawn = readback(svg, axes_by_pid, panels, drawn_by_pid, issues)
    parts = part_rows(svg, axes_by_pid, panels, drawn_by_pid, issues)
    for e in drawn:
        g = svg["ids"].get(e["gid"])
        if g and g["pts"] and e["kind"] in ("bar", "cell"):
            xs_ = [c[0] for c in g["pts"]]
            ys_ = [c[1] for c in g["pts"]]
            e["_svg_center"] = (min(xs_) + 0.2 * (max(xs_) - min(xs_)), (min(ys_) + max(ys_)) / 2)
    # legend / label checks against the SVG text layer
    svg_text = " | ".join(svg["texts"])
    label_checks = []
    for p in panels:
        r = rec.get(p["id"], {})
        for s in r.get("legend_expected", []):
            ok = s in svg["texts"]
            label_checks.append({"panel": p["id"], "item": "legend entry", "text": s, "in_svg_text": ok})
            if not ok and p.get("legend", "auto") != "none":
                issues.add("error", "legend_mismatch", "panel %s: series %r has no legend text in SVG" % (p["id"], s), p["id"])
        if p.get("legend") == "none" and len(r.get("legend_expected", [])) > 1:
            issues.add("warning", "legend_off", "panel %s: %d series but legend:none - name series in caption"
                       % (p["id"], len(r["legend_expected"])), p["id"])
        for k in ("xlabel", "ylabel", "title", "colorbar_label"):
            if p.get(k):
                for line in str(p[k]).split("\n"):
                    ok = line.strip() in svg_text
                    label_checks.append({"panel": p["id"], "item": k, "text": line, "in_svg_text": ok})
        for e in drawn_by_pid.get(p["id"], []):
            if p.get("type") in ("line", "scatter") and e.get("xnum") is not None:
                continue
            if p.get("type") != "pie" and e["x"] and e["x"] not in svg["texts"]:
                issues.add("warning", "tick_label", "panel %s: category %r not found as SVG text" % (p["id"], e["x"]), p["id"])
    entity_checks = []
    src_txt = ""
    for fpath in spec.get("source_text_files") or []:
        fpath = fpath if os.path.isabs(fpath) else os.path.join(spec_dir, fpath)
        try:
            src_txt += open(fpath, encoding="utf-8", errors="replace").read() + "\n"
        except Exception as ex:
            issues.add("warning", "source_text", "cannot read %s: %s" % (fpath, ex))
    norm = lambda s: re.sub(r"\s+", " ", s)
    for ent in spec.get("entities") or []:
        name = ent if isinstance(ent, str) else ent.get("name")
        found = bool(src_txt) and name in norm(src_txt)
        in_fig = name in svg_text
        rec_ = {"entity": name, "in_source_text": found if src_txt else None, "in_figure_text": in_fig}
        if src_txt and not found:
            close = difflib.get_close_matches(name, list(set(re.findall(r"[\w\-α-ω一-鿿]+", src_txt))), n=3, cutoff=0.75)
            rec_["closest_in_source"] = close
            issues.add("warning", "entity_not_in_source", "entity %r not found verbatim in source text; closest %s" % (name, close))
        entity_checks.append(rec_)
    png = png_info(png_p)
    pix = pixel_check(png_p, drawn, axes_by_pid, W, H, dpi, issues)
    pdf = pdf_fonts(pdf_p)
    if pdf.get("all_embedded") is False:
        issues.add("error", "pdf_font_not_embedded", "PDF has non-embedded fonts: %s" % pdf)
    export = {
        "svg": {"path": svg_p, "sha256": sha256(svg_p), "size_mm": [round(W * 25.4 / 72, 1), round(H * 25.4 / 72, 1)],
                "text_elements": svg["n_text"], "text_is_editable": svg["n_text"] > 0, "traceable_glyph_ids": len(svg["ids"]),
                "fonts": chain},
        "pdf": {"path": pdf_p, "sha256": sha256(pdf_p), "fonts": pdf, "font_type": "TrueType (Type 42)"},
        "png": dict(png, path=png_p, sha256=sha256(png_p), transparent=transparent),
        "colour_space": "sRGB (matplotlib); convert to CMYK only at the printer's request",
    }
    if png.get("dpi") and png["dpi"] < 300:
        issues.add("warning", "low_dpi", "PNG %s dpi < 300" % png["dpi"])
    # content map
    cmap_rows = []
    modal_n = {}
    for e in drawn:
        if e.get("n") is not None:
            modal_n.setdefault(e["gid"].split("-")[0], []).append(e["n"])
    modal_n = {k: max(set(v), key=v.count) for k, v in modal_n.items()}
    for e in drawn:
        p = next(q for q in panels if q["id"] == e["gid"].split("-")[0])
        src = tables[p["source"]]["meta"]
        cmap_rows.append({
            "element_id": e["gid"] + ("[%d]" % e["marker_index"] if e["kind"] == "marker" else ""),
            "panel": p["id"], "glyph": e["kind"], "category": e["x"], "series": e["series"],
            "value_plotted": round(e.get("value_drawn", e["value"]), 10),
            "error_low": round(e["err"][0], 10) if e.get("err") else "", "error_high": round(e["err"][1], 10) if e.get("err") else "",
            "error_glyph_id": e.get("err_gid", "") if e.get("err") else "", "error_meaning": ((p.get("err_label", "") + ("; this element n = %s" % e["n"] if e.get("n") not in (None, modal_n.get(p["id"])) else ""))
                              if e.get("err") else ""), "n": e.get("n", ""),
            "derivation": e.get("derivation", ""), "source_file": os.path.basename(src["path"]),
            "sheet": src.get("sheet", ""), "columns": "/".join(e["source_cols"] + [c for c in (p.get("err"), p.get("err_low"), p.get("err_high")) if c]),
            "source_rows": ";".join(str(r) for r in e["rows"]),
            "source_cells": (";".join(e["cells"]) if e.get("cells") and all(e["cells"])
                             else ";".join(cell_ref(src, p.get("y"), r) for r in e["rows"])),
            "source_ref": e.get("source_ref", p.get("source_ref", "")),
            "colour": e.get("color", ""), "svg_readback": "" if e.get("readback") is None else round(e["readback"], 8),
            "readback_ok": e.get("readback_ok"), "readback_note": e.get("readback_note", "")})
    by_id = {r_["element_id"]: r_ for r_ in cmap_rows}
    for e, q in parts:
        base = by_id[e["gid"] + ("[%d]" % e["marker_index"] if e["kind"] == "marker" else "")]
        row = dict(base, element_id=q["element_id"], glyph=q["glyph"], value_plotted=round(q["value"], 10), error_low="",
                   error_high="", error_meaning="", error_glyph_id="", n="", derivation=q["derivation"],
                   source_rows=";".join(str(r) for r in q["rows"]),
                   svg_readback="" if q["readback"] is None else round(q["readback"], 8), readback_ok=q["readback_ok"],
                   readback_note=q["readback_note"])
        p = next(x for x in panels if x["id"] == base["panel"])
        src = tables[p["source"]]["meta"]
        row["source_cells"] = (";".join(q["cells"]) if q["cells"] and all(q["cells"])
                               else ";".join(cell_ref(src, p.get("y"), r) for r in q["rows"]))
        cmap_rows.append(row)
    for pid_, r_ in rec.items():
        for k, an in enumerate(r_.get("annotations", []) if isinstance(r_, dict) else []):
            if cmap_rows:
                cmap_rows.append(dict({c: "" for c in cmap_rows[0]}, element_id=an.get("gid") or "%s-text-%d" % (pid_, k), panel=pid_,
                                      glyph="annotation", category=" vs ".join(dict.fromkeys(str(v) for v in (an.get("x1"), an.get("x2")) if v is not None)),
                                      value_plotted=an.get("text") or "", derivation="text stated in the source, not computed",
                                      source_ref=an.get("source") or ""))
    cm_csv = os.path.join(out_dir, fid + "_content_map.csv")
    with open(cm_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(cmap_rows[0].keys()) if cmap_rows else ["element_id"])
        w.writeheader()
        w.writerows(cmap_rows)
    # self-contained source folder
    srcdir = os.path.join(out_dir, "source")
    os.makedirs(srcdir, exist_ok=True)
    # self-contained: copies of the data files (<= 20 MB each) and a spec that points at them
    spec_local = json.loads(open(spec_path, encoding="utf-8").read())
    os.makedirs(os.path.join(srcdir, "data"), exist_ok=True)
    for key, src in (spec_local.get("data_sources") or {}).items():
        pth = (spec.get("data_sources") or {}).get(key, {}).get("path")
        if pth and os.path.exists(pth) and os.path.getsize(pth) <= 20 * 2 ** 20:
            if os.path.abspath(pth) != os.path.abspath(os.path.join(srcdir, "data", os.path.basename(pth))):
                shutil.copy(pth, os.path.join(srcdir, "data", os.path.basename(pth)))
            src.setdefault("original_path", pth)
            src["path"] = "data/" + os.path.basename(pth)
    texts_local = []
    for k, pth in enumerate(spec_local.get("source_text_files") or []):
        full = pth if os.path.isabs(pth) else os.path.normpath(os.path.join(spec_dir, pth))
        if os.path.isfile(full) and os.path.getsize(full) <= 5 * 2 ** 20:
            os.makedirs(os.path.join(srcdir, "text"), exist_ok=True)
            shutil.copy(full, os.path.join(srcdir, "text", os.path.basename(full)))
            texts_local.append("text/" + os.path.basename(full))
        else:
            texts_local.append(pth)
    if texts_local:
        spec_local["source_text_files"] = texts_local
    spec_copy = os.path.join(srcdir, os.path.basename(spec_path))
    if os.path.abspath(spec_copy) != os.path.abspath(spec_path):
        with open(spec_copy, "w", encoding="utf-8") as f:
            json.dump(spec_local, f, indent=1, ensure_ascii=False)
    os.makedirs(os.path.join(srcdir, "references"), exist_ok=True)
    shutil.copy(os.path.join(HERE, "..", "references", "style_presets.json"), os.path.join(srcdir, "references", "style_presets.json"))
    os.makedirs(os.path.join(srcdir, "scripts"), exist_ok=True)
    shutil.copy(os.path.abspath(__file__), os.path.join(srcdir, "scripts", "figkit.py"))
    with open(os.path.join(srcdir, "reproduce.sh"), "w") as f:
        f.write("#!/bin/sh\n# Re-create every export from the spec and the copied source data in data/ (sha256 in report.json).\n"
                "cd \"$(dirname \"$0\")\" && python3 scripts/figkit.py render %s --out \"${1:-./rerun}\"\n"
                % os.path.basename(spec_path))
    n_err = sum(1 for i in issues.items if i["level"] == "error")
    n_rb = sum(1 for e in drawn if e.get("readback_ok") is True)
    try:
        import matplotlib as _m
        mver = _m.__version__
    except Exception:
        mver = "?"
    report = {
        "version": VERSION, "renderer": "matplotlib %s" % mver, "python": sys.version.split()[0],
        "status": "ok" if n_err == 0 else "issues",
        "figure_id": fid, "preset": pname, "preset_values": preset, "spec": os.path.abspath(spec_copy),
        "spec_sha256": sha256(spec_copy), "spec_rendered_from": os.path.abspath(spec_path),
        "spec_rendered_from_sha256": sha256(spec_path),
        "export_params": {"dpi": dpi, "transparent": transparent, "size_mm": spec.get("size_mm"), "preset": pname,
                          "svg_fonttype": "none (live text)", "svg_hashsalt": "figkit", "run_date_in_svg_pdf": False,
                          "renderer": "matplotlib %s" % mver},
        "data_sources": {k: v["meta"] for k, v in tables.items()},
        "exports": export, "content_map_csv": cm_csv,
        "elements": len(drawn), "readback_ok": n_rb, "map_rows": len(cmap_rows),
        "part_marks": len(parts), "part_marks_readback_ok": sum(1 for _, q in parts if q["readback_ok"] is True),
        "readback_checked": sum(1 for e in drawn if e.get("readback_ok") is not None),
        "label_checks": label_checks, "entity_checks": entity_checks, "pixel_check": pix,
        "panels": {k: v for k, v in rec.items()}, "font_files": font_files,
        "issues": issues.items, "source_folder": srcdir,
    }
    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, ensure_ascii=False, default=str)
    write_md(report, cmap_rows, os.path.join(out_dir, "report.md"))
    # compact console summary (stay far below the 8 KB tool-output cut)
    print("%s  status=%s  elements=%d  readback_ok=%d/%d  svg_text=%d  png=%sx%s@%sdpi %s  pdf_fonts_embedded=%s" % (
        fid, report["status"], len(drawn), n_rb, report["readback_checked"], svg["n_text"], png.get("width_px"),
        png.get("height_px"), png.get("dpi"), png.get("colour_type"), pdf.get("all_embedded")))
    if parts:
        print("marks inside elements (replicate points, box parts): %d mapped, %d read back ok" % (
            len(parts), report["part_marks_readback_ok"]))
    print("fonts:", chain[:4])
    for i in issues.items[:25]:
        print("[%s] %s: %s" % (i["level"], i["code"], i["message"][:220]))
    if len(issues.items) > 25:
        print("... %d more issues in report.json" % (len(issues.items) - 25))
    print("outputs:", svg_p, pdf_p, png_p, cm_csv, os.path.join(out_dir, "report.json"))
    return 0 if n_err == 0 else 1


def col_letter(i):
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def cell_ref(meta, col, row):
    """Spreadsheet-style address of the value cell, e.g. Data1!H41 (CSV: H41 = column 8, line 41)."""
    cols = meta.get("header_all") or meta.get("columns") or []
    if col not in cols:
        return str(row)
    ref = "%s%s" % (col_letter(cols.index(col) + int(meta.get("col_offset") or 0)), row)
    return (sheet_prefix(meta["sheet"]) + ref) if meta.get("sheet") else ref


def write_md(rep, rows, path):
    L = ["# Figure report: %s" % rep["figure_id"], "", "Generated by %s (%s). Status: **%s**." % (
        rep["version"], rep["renderer"], rep["status"]), "", "## Data sources", ""]
    for k, m in rep["data_sources"].items():
        L.append("- `%s`: %s%s, %d rows, sha256 %s" % (k, os.path.basename(m["path"]),
                 (" sheet " + str(m["sheet"])) if m.get("sheet") else "", m["n_rows"], m["sha256"][:16]))
    L += ["", "## Exports", ""]
    for k in ("svg", "pdf", "png"):
        e = rep["exports"][k]
        L.append("- %s: `%s` sha256 %s" % (k.upper(), os.path.basename(e["path"]), e["sha256"][:16]))
    L += ["", "## Element -> source map (readback from the written SVG)", "",
          "| element | category | series | value | error | rows | readback ok |", "|-|-|-|-|-|-|-|"]
    for r in rows[:400]:
        L.append("| %s | %s | %s | %s | %s | %s %s | %s |" % (r["element_id"], r["category"], r["series"],
                 r["value_plotted"], (r["error_low"], r["error_high"]) if r["error_low"] != "" else "", r["source_file"],
                 r["source_rows"], r["readback_ok"]))
    L += ["", "## Issues", ""] + ["- [%s] %s: %s" % (i["level"], i["code"], i["message"]) for i in rep["issues"]]
    open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


# ----------------------------------------------------------------------------------------------- fallback
def fallback_render(spec, els_by_pid, out_dir, issues):
    """Stdlib SVG for bar/line/scatter when matplotlib is absent; PNG/PDF via any installed converter."""
    issues.add("warning", "no_matplotlib", "matplotlib unavailable: stdlib SVG fallback (bar/line/scatter only)")
    fid = spec.get("figure_id", "figure")
    W, H = 360, 280
    panels = [p for p in spec["panels"] if p["id"] in els_by_pid]
    pw = W / max(1, len(panels))
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="%dpt" height="%dpt" viewBox="0 0 %d %d">' % (W, H, W, H),
             '<rect width="100%" height="100%" fill="white"/>']
    for k, p in enumerate(panels):
        els = els_by_pid[p["id"]]
        x0, y0, w, h = k * pw + 45, 20, pw - 60, H - 70
        vmax = max(e["value"] + (e.get("err") or (0, 0))[1] for e in els) * 1.1 or 1
        vmin = min(0, min(e["value"] for e in els))
        sy = lambda v: y0 + h - (v - vmin) / (vmax - vmin) * h
        parts.append('<g id="%s-axes"><line x1="%g" y1="%g" x2="%g" y2="%g" stroke="black"/><line x1="%g" y1="%g" x2="%g" y2="%g" stroke="black"/></g>'
                     % (p["id"], x0, y0, x0, y0 + h, x0, y0 + h, x0 + w, y0 + h))
        xs = []
        for e in els:
            if e["x"] not in xs:
                xs.append(e["x"])
        ser = []
        for e in els:
            if e["series"] not in ser:
                ser.append(e["series"])
        bw = w / max(1, len(xs)) * 0.8 / max(1, len(ser))
        for i, e in enumerate(els):
            xi, si = xs.index(e["x"]), ser.index(e["series"])
            cx = x0 + (xi + 0.5) * w / len(xs) + (si - (len(ser) - 1) / 2) * bw
            col = color_for(p, e["series"], si)
            gid = "%s-bar-%d" % (p["id"], i)
            parts.append('<rect id="%s" data-source-rows="%s" x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" stroke="black"/>'
                         % (gid, ";".join(map(str, e["rows"])), cx - bw / 2, sy(max(e["value"], 0)), bw, abs(sy(e["value"]) - sy(0)), col))
        for xi, x in enumerate(xs):
            parts.append('<text x="%.2f" y="%.2f" font-size="8" text-anchor="middle" font-family="Arial, DejaVu Sans">%s</text>'
                         % (x0 + (xi + 0.5) * w / len(xs), y0 + h + 12, x))
        parts.append('<text x="%.2f" y="%.2f" font-size="8" text-anchor="middle" transform="rotate(-90 %.2f %.2f)" font-family="Arial, DejaVu Sans">%s</text>'
                     % (x0 - 32, y0 + h / 2, x0 - 32, y0 + h / 2, p.get("ylabel", "")))
        for t in (vmin, (vmin + vmax) / 2, vmax):
            parts.append('<text x="%.2f" y="%.2f" font-size="7" text-anchor="end">%.3g</text>' % (x0 - 3, sy(t) + 3, t))
    parts.append("</svg>")
    svg_p = os.path.join(out_dir, fid + ".svg")
    open(svg_p, "w", encoding="utf-8").write("\n".join(parts))
    made = []
    for tool in (["rsvg-convert", "-f", "pdf", "-o", os.path.join(out_dir, fid + ".pdf"), svg_p],
                 ["rsvg-convert", "-d", "300", "-p", "300", "-o", os.path.join(out_dir, fid + ".png"), svg_p],
                 ["convert", "-density", "300", svg_p, os.path.join(out_dir, fid + ".png")],
                 ["inkscape", svg_p, "--export-filename=" + os.path.join(out_dir, fid + ".pdf")]):
        if shutil.which(tool[0]):
            try:
                subprocess.run(tool, timeout=40, capture_output=True)
                made.append(tool[0])
            except Exception:
                pass
    rep = {"version": VERSION, "renderer": "stdlib-svg-fallback", "converters": made, "issues": issues.items}
    json.dump(rep, open(os.path.join(out_dir, "report.json"), "w"), indent=1)
    print("fallback render:", svg_p, "converters:", made)
    for i in issues.items[:20]:
        print("[%s] %s: %s" % (i["level"], i["code"], i["message"][:200]))
    return 1


# ----------------------------------------------------------------------------------------------- diff
def diff(a_path, b_path):
    a = json.load(open(a_path, encoding="utf-8"))
    b = json.load(open(b_path, encoding="utf-8"))
    changes = []

    def walk(x, y, path):
        if isinstance(x, dict) and isinstance(y, dict):
            for k in sorted(set(x) | set(y)):
                walk(x.get(k, "<absent>"), y.get(k, "<absent>"), path + "." + str(k))
        elif isinstance(x, list) and isinstance(y, list) and len(x) == len(y):
            for i, (u, v) in enumerate(zip(x, y)):
                key = u.get("id", i) if isinstance(u, dict) else i
                walk(u, v, "%s[%s]" % (path, key))
        elif x != y:
            changes.append({"path": path.lstrip("."), "before": x, "after": y})
    walk(a, b, "")
    print(json.dumps({"from": a_path, "to": b_path, "from_sha256": sha256(a_path), "to_sha256": sha256(b_path),
                      "changes": changes}, indent=1, ensure_ascii=False, default=str))


TEMPLATE = {
    "figure_id": "fig1", "preset": "nature", "size_mm": [89, 60], "layout": [1, 1],
    "data_sources": {"d1": {"path": "/input/data.csv", "header_row": 1}},
    "panels": [{"id": "a", "label": "a", "type": "bar", "source": "d1", "x": "Condition", "y": "Value",
                "series": None, "aggregate": "mean_sd", "points": True, "err_label": "mean +/- s.d.",
                "xlabel": "", "ylabel": "Relative expression (a.u.)", "legend": "auto",
                "annotations": []}],
    "entities": [], "source_text_files": [], "export": {"dpi": 600, "transparent": False},
    "caption": "",
}

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "render":
        out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "/app/output"
        sys.exit(render(sys.argv[2], out))
    elif len(sys.argv) >= 4 and sys.argv[1] == "diff":
        diff(sys.argv[2], sys.argv[3])
    elif len(sys.argv) >= 2 and sys.argv[1] == "template":
        print(json.dumps(TEMPLATE, indent=1))
    else:
        print(__doc__)
        sys.exit(2)
