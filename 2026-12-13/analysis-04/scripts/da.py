#!/usr/bin/env python3
"""da.py - reproducible research-data analysis kit (dakit 1.1.0).

Completed subcommands (not `check`) log argv, inputs (sha256) and outputs to /app/output/logs/run_log.jsonl, so
`rerun.sh` (written by `finalize`) replays the whole analysis. Stdlib only; numpy/scipy/matplotlib used
when importable. Data source syntax (DATA):
  path.csv | path.tsv | path.xlsx[#Sheet] | path.json        a table file
  path.db::SELECT ... (or path.sqlite::<table name>)          a read-only SQLite query / table
Run `python3 da.py <cmd> -h` for options. Output root defaults to /app/output (override: DA_OUT).
"""
import argparse, csv, datetime, json, math, os, re, shlex, shutil, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dalib as L  # noqa: E402

OUT = os.environ.get("DA_OUT", "/app/output")
WORK = os.environ.get("DA_WORK", "/app/work")
INPUT = os.environ.get("DA_INPUT", "/input")
LOG = lambda: os.path.join(OUT, "logs", "run_log.jsonl")  # noqa: E731
DATA_EXT = (".csv", ".tsv", ".txt", ".data", ".dat", ".xlsx", ".xls", ".xlsm", ".json", ".parquet")
DB_EXT = (".db", ".sqlite", ".sqlite3", ".sql3")
DOC_EXT = (".md", ".txt", ".rst", ".yaml", ".yml", ".names", ".json", ".html", ".pdf", ".docx")


def out(*parts):
    p = os.path.join(OUT, *parts)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def log_step(cmd, inputs=(), outputs=(), **extra):
    rec = {"cmd": cmd, "argv": ["python3", os.path.abspath(__file__)] + sys.argv[1:],
           "inputs": [{"path": p, "sha256_16": L.sha256_file(p)} for p in inputs if p and os.path.isfile(p)],
           "outputs": [os.path.relpath(p, OUT) if p.startswith(OUT) else p for p in outputs]}
    rec.update(extra)
    L.append_log(LOG(), rec)


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s).strip("_")[:60] or "x"

# ----------------------------------------------------------------------------------------------
# data loading
# ----------------------------------------------------------------------------------------------

def load(spec):
    """Return (cols, rows[str], meta, input_files)."""
    if "::" in spec:
        db, q = spec.split("::", 1)
        if not re.match(r"(?is)^\s*(select|with)\b", q):
            q = 'SELECT * FROM "%s"' % q.strip().replace('"', '""')
        cols, rows, dt = L.sqlite_query(db, q)
        return cols, [["" if v is None else (repr(v) if isinstance(v, float) else str(v)) for v in r] for r in rows], \
            {"source": "sqlite", "db": db, "sql": q, "n_rows": len(rows), "seconds": round(dt, 4),
             "null_is_missing": True}, [db]
    sheet = None
    if "#" in spec and not os.path.exists(spec):
        spec, sheet = spec.split("#", 1)
    cols, rows, meta = L.read_table(spec, sheet=sheet)
    return cols, rows, meta, [spec]


def col_index(cols, name):
    if name in cols:
        return cols.index(name)
    low = [c.lower().strip() for c in cols]
    if name.lower().strip() in low:
        return low.index(name.lower().strip())
    raise SystemExit("column %r not found; columns are: %s" % (name, ", ".join(cols)))


def numeric_column(rows, j):
    vals, bad = [], {"missing": 0, "sentinel": 0, "censored": 0, "text": 0}
    idx = []
    for i, r in enumerate(rows):
        v, kind, _ = L.parse_num(r[j])
        if v is None:
            key = "censored" if kind.startswith("censored") else kind
            bad[key] = bad.get(key, 0) + 1
        else:
            vals.append(v)
            idx.append(i)
    return vals, idx, bad


def apply_where(cols, rows, where):
    """where: list of 'col=value' / 'col=v1|v2' (any of) / 'col!=value' / 'col>num' / 'col<num'; repeat --where for AND."""
    if not where:
        return rows
    out_rows = rows
    for w in where:
        m = re.match(r"^(.+?)(!=|>=|<=|=|>|<)(.*)$", w)
        if not m:
            raise SystemExit("bad --where %r" % w)
        j = col_index(cols, m.group(1).strip())
        op, val = m.group(2), m.group(3).strip()
        def ok(cell):
            if op in ("=", "!="):
                eq = L.norm_text(cell) in {L.norm_text(v) for v in val.split("|")}
                return eq if op == "=" else not eq
            x, _, _ = L.parse_num(cell)
            if x is None:
                return False
            y = float(val)
            return {">": x > y, "<": x < y, ">=": x >= y, "<=": x <= y}[op]
        out_rows = [r for r in out_rows if ok(r[j])]
    return out_rows


def dedup_rows(rows, mode):
    if mode in (None, "none"):
        return rows, 0
    seen, keep = set(), []
    for r in rows:
        k = tuple(L.norm_text(c).lower() for c in r) if mode == "normalized" else tuple(r)
        if k in seen:
            continue
        seen.add(k)
        keep.append(r)
    return keep, len(rows) - len(keep)

# ----------------------------------------------------------------------------------------------
# start / probe
# ----------------------------------------------------------------------------------------------

def cmd_start(a):
    case_path = os.path.join(INPUT, "case.json")
    case = L.read_json(case_path, {}) or {}
    files = []
    for root, dirs, fs in os.walk(INPUT):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in sorted(fs):
            p = os.path.join(root, f)
            try:
                files.append({"path": p, "bytes": os.path.getsize(p), "sha256_16": L.sha256_file(p)})
            except OSError as e:
                files.append({"path": p, "error": str(e)})
    contract = case.get("output_contract") or {}
    probe = {"case_id": case.get("case_id"), "case_keys": sorted(case.keys()), "contract_keys": list(contract.keys()),
             "files": files, "env": L.env_versions(), "tables": [], "databases": [], "documents": []}
    lines = ["case_id: %s" % case.get("case_id"), "case.json keys: %s" % ", ".join(sorted(case.keys())),
             "output_contract keys: %s" % (", ".join(contract.keys()) or "(none)")]
    for k, v in case.items():
        if k in ("case_id", "output_contract"):
            continue
        s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
        lines.append("%s: %s" % (k, s[:700] + (" ...[%d chars, read case.json]" % len(s) if len(s) > 700 else "")))
    lines.append("files under %s:" % INPUT)
    for f in files:
        lines.append("  %s (%s B)" % (f["path"], f.get("bytes")))
    for f in files:
        p = f["path"]
        ext = os.path.splitext(p)[1].lower()
        try:
            if ext in DB_EXT or _is_sqlite(p):
                sc = L.sqlite_schema(p)
                probe["databases"].append(sc)
                lines.append("SQLite %s: " % p + "; ".join("%s(%s rows: %s)" % (t["name"], t.get("row_count"),
                             ", ".join(c["name"] for c in t["columns"])[:300]) for t in sc["tables"]))
            elif ext in DATA_EXT and not p.endswith("case.json") and not _looks_doc(p):
                cols, rows, meta, _ = load(p)
                probe["tables"].append({"path": p, "columns": cols, "n_rows": len(rows), "meta": meta})
                lines.append("TABLE %s: %d rows x %d cols, enc=%s delim=%r header=%s mojibake=%s; cols: %s" % (
                    p, len(rows), len(cols), meta.get("encoding"), meta.get("delimiter"), meta.get("header_detected"),
                    meta.get("mojibake_hits"), ", ".join(cols)[:400]))
            elif ext in DOC_EXT:
                probe["documents"].append(p)
        except Exception as e:  # keep going; record failure
            lines.append("  could not open %s: %s" % (p, str(e)[:200]))
            probe.setdefault("open_errors", []).append({"path": p, "error": str(e)[:300]})
    L.write_json(os.path.join(WORK, "probe.json"), probe)
    L.write_json(out("evidence", "input_manifest.json"), {"files": files, "env": probe["env"]})
    # contract-complete skeleton, so a partial run still delivers a valid result.json
    res_path = out("result.json")
    if not os.path.exists(res_path):
        skel = {"case_id": case.get("case_id")}
        for k in contract:
            if k != "case_id":
                skel[k] = "PENDING: not yet produced (run interrupted before this field was filled)"
        skel["run_status"] = {"status": "started", "kit": L.KIT_VERSION}
        L.write_json(res_path, skel)
        ans = os.path.join(WORK, "answer.json")
        if not os.path.exists(ans):
            L.write_json(ans, {k: v for k, v in skel.items() if k != "run_status"})
    log_step("start", inputs=[f["path"] for f in files if f.get("bytes", 0) < 50e6], outputs=[res_path])
    txt = "\n".join(lines)
    print(txt[:3800] + ("\n...[truncated; full probe in /app/work/probe.json]" if len(txt) > 3800 else ""))
    print("\nNEXT: read the dictionary/instruction files fully (cat), then profile the data (da.py profile DATA).")


def _is_sqlite(p):
    try:
        with open(p, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _looks_doc(p):
    b = os.path.basename(p).lower()
    if b.endswith(".json"):
        try:
            o = L.read_json(p)
            return not (isinstance(o, list) and o and isinstance(o[0], dict))
        except Exception:
            return True
    return any(w in b for w in ("dictionary", "readme", "codebook", "dict", "rules", "workorder", "instruction", "names",
                                "schema", "notes", "contract")) and b.endswith((".txt", ".md", ".json"))

# ----------------------------------------------------------------------------------------------
# profile
# ----------------------------------------------------------------------------------------------

def profile_table(cols, rows, text_fields=()):
    prof = {"n_rows": len(rows), "n_cols": len(cols), "columns": []}
    exact = {}
    for i, r in enumerate(rows):
        exact.setdefault(tuple(r), []).append(i)
    norm = {}
    for i, r in enumerate(rows):
        norm.setdefault(tuple(L.norm_text(c).lower() for c in r), []).append(i)
    prof["exact_duplicate_groups"] = [v for v in exact.values() if len(v) > 1]
    prof["exact_duplicate_extra_rows"] = sum(len(v) - 1 for v in prof["exact_duplicate_groups"])
    prof["normalized_duplicate_extra_rows"] = sum(len(v) - 1 for v in norm.values() if len(v) > 1)
    for j, c in enumerate(cols):
        vals = [r[j] for r in rows]
        kinds, units, toks, texts = {}, {}, {}, {}
        nums, decs = [], {}
        for v in vals:
            if c in text_fields:
                x, k, info = (None,"text",{}) if str(v).strip() else (None,"missing",{"token":str(v)})
            else:
                x, k, info = L.parse_num(v)
            kinds[k] = kinds.get(k, 0) + 1
            if k in ("missing",):
                t = info.get("token", "")
                toks[repr(t)] = toks.get(repr(t), 0) + 1
            if k == "sentinel":
                toks[str(info.get("value"))] = toks.get(str(info.get("value")), 0) + 1
            if k == "num_unit":
                units[info["unit"]] = units.get(info["unit"], 0) + 1
            if k == "text":
                texts[v] = texts.get(v, 0) + 1
            if x is not None:
                nums.append(x)
                d = L.decimals_of(v)
                decs[d] = decs.get(d, 0) + 1
        n = len(vals)
        cp = {"name": c, "n": n, "kinds": kinds, "missing_tokens": toks, "distinct": len(set(vals))}
        numeric_share = len(nums) / max(1, n - kinds.get("missing", 0))
        if nums and numeric_share >= 0.6:
            d = L.describe(nums)
            o = L.outlier_flags(nums)
            cp.update(type="numeric", describe={k: d.get(k) for k in ("n", "mean", "sd", "min", "q1", "median", "q3", "max", "skew")},
                      tukey_outliers=len(o.get("tukey_idx", [])), extreme_outliers=len(o.get("extreme_idx", [])),
                      robust_z_outliers=len(o.get("robust_z_idx", [])), fences=[o.get("fence_lo"), o.get("fence_hi")],
                      negatives=sum(1 for x in nums if x < 0), zeros=sum(1 for x in nums if x == 0),
                      decimals=decs, units_in_cells=units,
                      non_numeric_examples=list(texts)[:6])
        else:
            top = sorted(texts.items(), key=lambda t: -t[1])[:12]
            raw_counts = {}
            for v in vals:
                raw_counts[v] = raw_counts.get(v, 0) + 1
            variants = {}
            for v in raw_counts:
                variants.setdefault(L.norm_text(v).lower(), []).append(v)
            cp.update(type="text/categorical", top_values=top if top else sorted(raw_counts.items(), key=lambda t: -t[1])[:12],
                      spelling_variants={k: v for k, v in variants.items() if len(v) > 1},
                      whitespace_issues=sum(1 for v in vals if v != v.strip()),
                      unique_non_missing=len([v for v in raw_counts if L.norm_text(v)]),
                      mojibake=sum(1 for v in vals if L.MOJIBAKE.search(v)))
        cp["is_unique_key"] = len(set(vals)) == n and kinds.get("missing", 0) == 0
        prof["columns"].append(cp)
    return prof


def cmd_profile(a):
    cols, rows, meta, inputs = load(a.data)
    rows = apply_where(cols, rows, a.where)
    fields = {item.strip() for item in (a.text_cols or "").split(",") if item.strip()}
    if fields - set(cols):
        raise SystemExit("unknown profile text columns: %s" % sorted(fields-set(cols)))
    prof = profile_table(cols, rows, fields)
    prof["source"] = meta
    name = safe_name(a.name or os.path.basename(a.data.split("::")[0]) + ("_" + a.data.split("::")[1] if "::" in a.data else ""))
    pj = out("profile", name + ".json")
    L.write_json(pj, prof)
    md = ["# Profile: %s" % a.data, "", "rows %d, cols %d; exact duplicate rows (extra copies): %d in %d groups; normalized duplicates: %d" % (
        prof["n_rows"], prof["n_cols"], prof["exact_duplicate_extra_rows"], len(prof["exact_duplicate_groups"]),
        prof["normalized_duplicate_extra_rows"]), "",
        "| column | type | n | missing/sentinel/censored/text | mean | sd | min | median | max | Tukey out | extreme | notes |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in prof["columns"]:
        k = c["kinds"]
        mstr = "%d/%d/%d/%d" % (k.get("missing", 0), k.get("sentinel", 0), k.get("censored_lt", 0) + k.get("censored_gt", 0), k.get("text", 0))
        if c["type"] == "numeric":
            d = c["describe"]
            notes = []
            if c["missing_tokens"]:
                notes.append("tokens " + ",".join(list(c["missing_tokens"])[:4]))
            if c["units_in_cells"]:
                notes.append("units " + ",".join(c["units_in_cells"]))
            if c["negatives"]:
                notes.append("%d negative" % c["negatives"])
            if c["non_numeric_examples"]:
                notes.append("text: " + "; ".join(map(str, c["non_numeric_examples"][:3])))
            if c["is_unique_key"]:
                notes.append("unique")
            if c["distinct"] <= 12 and c["n"] >= 30 and all(float(x).is_integer() for x in c["decimals"] and [d.get("min"), d.get("max")]):
                notes.append("%d distinct integers: categorical code?" % c["distinct"])
            md.append("| %s | num | %d | %s | %s | %s | %s | %s | %s | %d | %d | %s |" % (
                c["name"], c["n"], mstr, L.fmt(d.get("mean")), L.fmt(d.get("sd")), L.fmt(d.get("min")), L.fmt(d.get("median")),
                L.fmt(d.get("max")), c["tukey_outliers"], c["extreme_outliers"], "; ".join(notes)[:160]))
        else:
            notes = ["%d distinct" % c["distinct"]]
            if c["spelling_variants"]:
                notes.append("variants: " + "; ".join("/".join(v) for v in list(c["spelling_variants"].values())[:3]))
            if c["whitespace_issues"]:
                notes.append("%d whitespace" % c["whitespace_issues"])
            if c["mojibake"]:
                notes.append("%d mojibake" % c["mojibake"])
            if c["is_unique_key"]:
                notes.append("unique")
            top = ", ".join("%s:%d" % (str(t[0])[:18], t[1]) for t in c["top_values"][:5])
            md.append("| %s | text | %d | %s | | | | | | | | %s; top %s |" % (c["name"], c["n"], mstr, "; ".join(notes)[:150], top[:120]))
    pm = out("profile", name + ".md")
    open(pm, "w", encoding="utf-8").write("\n".join(md) + "\n")
    log_step("profile", inputs, [pj, pm], data=a.data)
    txt = "\n".join(md)
    print(txt[:3900] + ("\n...[see %s]" % pm if len(txt) > 3900 else ""))

# ----------------------------------------------------------------------------------------------
# schema / sql
# ----------------------------------------------------------------------------------------------

def cmd_schema(a):
    sc = L.sqlite_schema(a.db)
    name = safe_name(os.path.basename(a.db))
    pj = out("queries", "schema_%s.json" % name)
    L.write_json(pj, sc)
    md = ["# Schema of %s (sha256 %s, opened read-only)" % (a.db, sc["sha256_16"]), ""]
    for t in sc["tables"]:
        md.append("## %s %s: %s rows" % (t["type"], t["name"], t.get("row_count")))
        if t.get("foreign_keys"):
            md.append("FK: " + "; ".join("%s -> %s.%s" % (f["from"], f["table"], f["to"]) for f in t["foreign_keys"]))
        md.append("| column | declared | pk | notnull | storage classes | distinct | examples |")
        md.append("|---|---|---|---|---|---|---|")
        for c in t["columns"]:
            md.append("| %s | %s | %s | %s | %s | %s | %s |" % (c["name"], c["decl_type"], c["pk"] or "", "Y" if c["notnull"] else "",
                      ",".join("%s:%s" % kv for kv in (c.get("storage_classes") or {}).items()), c.get("distinct"),
                      "; ".join(c.get("examples", []))[:80]))
        md.append("")
    for o in sc.get("other_objects", []):
        md.append("- %s %s: %s" % (o["type"], o["name"], o["sql"][:200]))
    pm = out("queries", "schema_%s.md" % name)
    open(pm, "w", encoding="utf-8").write("\n".join(md) + "\n")
    log_step("schema", [a.db], [pj, pm])
    txt = "\n".join(md)
    print(txt[:3900] + ("\n...[see %s]" % pm if len(txt) > 3900 else ""))
    print("\nMixed storage classes in one column (e.g. text:2,real:98) = type problem; check FK coverage with da.py sql.")


def cmd_sql(a):
    sql = open(a.sql_file, encoding="utf-8").read() if a.sql_file else a.sql
    name = safe_name(a.name)
    ps = out("queries", name + ".sql")
    open(ps, "w", encoding="utf-8").write(sql.strip() + ";\n")
    try:
        cols, rows, dt = L.sqlite_query(a.db, sql)
    except Exception as e:
        L.write_json(out("queries", name + ".error.json"), {"sql": sql, "error": str(e)})
        log_step("sql", [a.db], [ps], name=name, status="error", error=str(e))
        print("QUERY FAILED (kept in queries/%s.error.json): %s" % (name, e))
        sys.exit(2)
    pc = out("queries", name + ".csv")
    L.write_csv(pc, cols, rows)
    nulls = {c: sum(1 for r in rows if r[i] is None) for i, c in enumerate(cols)}
    meta = {"name": name, "db": a.db, "db_sha256_16": L.sha256_file(a.db), "sql": sql.strip(), "columns": cols,
            "row_count": len(rows), "seconds": round(dt, 4), "null_counts": nulls, "csv": os.path.relpath(pc, OUT),
            "csv_sha256_16": L.sha256_file(pc), "purpose": a.purpose}
    if a.expect_rows is not None:
        meta["expected_rows"] = a.expect_rows
        meta["row_check"] = "PASS" if a.expect_rows == len(rows) else "FAIL"
    L.write_json(out("queries", name + ".json"), meta)
    log_step("sql", [a.db], [ps, pc], name=name, row_count=len(rows), status="ok")
    print("query %s: %d rows x %d cols in %.3fs -> queries/%s.csv%s" % (name, len(rows), len(cols), dt, name,
          (" row_check=%s" % meta["row_check"]) if "row_check" in meta else ""))
    w = [max(len(str(c)), *(len(L.fmt(r[i]) if isinstance(r[i], float) else str(r[i])) for r in rows[:a.show])) if rows else len(str(c)) for i, c in enumerate(cols)]
    print(" | ".join(str(c) for c in cols))
    for r in rows[:a.show]:
        print(" | ".join((L.fmt(v, 6) if isinstance(v, float) else str(v)) for v in r)[:300])
    if len(rows) > a.show:
        print("... (%d more rows in the CSV)" % (len(rows) - a.show))
    if any(nulls.values()):
        print("NULLs per column: %s" % {k: v for k, v in nulls.items() if v})

# ----------------------------------------------------------------------------------------------
# statistics
# ----------------------------------------------------------------------------------------------

def _groups(a):
    cols, rows, meta, inputs = load(a.data)
    n_loaded = len(rows)
    rows = apply_where(cols, rows, a.where)
    n_where = len(rows)
    rows, n_dup = dedup_rows(rows, a.dedup)
    jv = col_index(cols, a.value)
    jg = col_index(cols, a.group) if a.group else None
    groups, excluded = {}, {"missing": 0, "sentinel": 0, "censored": 0, "text": 0, "group_missing": 0}
    for r in rows:
        x, kind, _ = L.parse_num(r[jv])
        g = L.norm_text(r[jg]) if jg is not None else "all"
        if jg is not None and not g:
            excluded["group_missing"] += 1
            continue
        if x is None:
            excluded["censored" if kind.startswith("censored") else kind] = excluded.get(kind, 0) + 1
            continue
        groups.setdefault(g, []).append(x)
    if a.order:
        order = [g.strip() for g in a.order.split(",")]
        groups = {g: groups[g] for g in order if g in groups} | {g: v for g, v in groups.items() if g not in order}
    elif groups and all(L.parse_num(g)[1] == "num" for g in groups):
        groups = dict(sorted(groups.items(), key=lambda kv: L.parse_num(kv[0])[0]))
    flow = {"rows_loaded": n_loaded, "rows_after_where": n_where, "duplicates_removed": n_dup, "dedup_mode": a.dedup or "none",
            "excluded_value": excluded, "rows_analysed": sum(len(v) for v in groups.values())}
    return groups, flow, meta, inputs


def compare(groups, alpha=0.05, conf=0.95, paired=None):
    names = list(groups)
    gs = [groups[n] for n in names]
    res = {"groups": names, "descriptives": {n: L.describe(g, conf) for n, g in zip(names, gs)}}
    norm = {n: L.normality(g) for n, g in zip(names, gs)}
    res["normality"] = norm
    small = [n for n, g in zip(names, gs) if len(g) < 3]
    if small:
        res["warning"] = "groups with n<3 cannot be tested: %s" % small
        return res
    lev = L.levene_bf(gs)
    res["equal_variance"] = lev
    nonnormal = [n for n in names if norm[n].get("p") is not None and norm[n]["p"] < alpha]
    big = all(len(g) >= 30 for g in gs)
    hetero = lev.get("p") is not None and lev["p"] < alpha
    ratio = max(L._var(g) for g in gs) / max(1e-300, min(L._var(g) for g in gs))
    res["variance_ratio_max_min"] = ratio
    reasons = []
    if nonnormal:
        reasons.append("normality rejected (alpha=%.2g) in %s" % (alpha, ", ".join(nonnormal)))
    if hetero:
        reasons.append("variances unequal (Brown-Forsythe p=%s, max/min variance ratio %.2f)" % (L.fmt(lev["p"]), ratio))
    skewed = [n for n, g in zip(names, gs) if n in nonnormal and abs(L.skewness(g) or 0) >= 1.0]
    res["strongly_skewed_groups"] = skewed
    rank_primary = bool(nonnormal) and (not big or bool(skewed))
    k = len(gs)
    if k == 2:
        a_, b_ = gs
        welch, mw, d = L.welch_t(a_, b_, conf), L.mann_whitney(a_, b_), L.cohen_d(a_, b_, conf)
        stud = L.student_t(a_, b_, conf)
        if rank_primary:
            primary = "Mann-Whitney U"
            why = ("normality rejected with n<30" if not big else "normality rejected with strong skew (|skew|>=1) in %s" % ", ".join(skewed)) + \
                ": rank-based test is primary (compares distributions / location shift); Welch t on means reported as sensitivity"
        else:
            primary = "Welch t-test"
            why = ("Welch t (no equal-variance assumption) is the default for two independent groups" +
                   ("; normality rejected but every n>=30 so the CLT covers the mean comparison, Mann-Whitney reported as sensitivity" if nonnormal else ""))
        res["tests"] = {"welch_t": welch, "student_t": stud, "mann_whitney": mw}
        res["effect_size"] = d
        res["effect_size"]["rank_biserial"] = mw["rank_biserial"]
        res["effect_size"]["rank_biserial_convention"] = "r = P(first group > second) - P(first < second); positive = first group tends higher"
        rb = L.bootstrap_ci(lambda x, y: 2 * L.mann_whitney(x, y)["U"] / (len(x) * len(y)) - 1, [a_, b_], B=400, conf=conf)
        if rb:
            res["effect_size"]["rank_biserial_ci"] = rb
        boot = L.bootstrap_ci(lambda x, y: L.quantile(x, .5) - L.quantile(y, .5), [a_, b_], B=1000, conf=conf)
        res["median_diff"] = {"estimate": L.quantile(a_, .5) - L.quantile(b_, .5), "bootstrap": boot}
        res["primary"] = {"test": primary, "p": (mw if primary.startswith("Mann") else welch)["p"], "why": why}
        consistent = (welch["p"] < alpha) == (mw["p"] < alpha)
        res["agreement"] = "parametric and rank-based tests agree" if consistent else "parametric and rank-based tests DISAGREE at alpha: report both, interpret cautiously"
    else:
        an, wa, kw = L.one_way_anova(gs), L.welch_anova(gs), L.kruskal(gs)
        res["tests"] = {"anova": an, "welch_anova": wa, "kruskal": kw}
        if rank_primary:
            primary, why = "Kruskal-Wallis H", (("normality rejected with n<30" if not big else "normality rejected with strong skew (|skew|>=1) in %s" % ", ".join(skewed))
                                                + ": rank-based omnibus test is primary; ANOVA / Welch ANOVA reported as sensitivity")
            post = "Dunn-type pairwise Mann-Whitney with Holm correction"
        elif hetero:
            primary, why = "Welch ANOVA", "unequal variances: Welch ANOVA is primary, classic ANOVA kept for eta^2/omega^2"
            post = "Games-Howell"
        else:
            primary, why = "one-way ANOVA", "normality and equal variances not rejected (or n>=30 per group)"
            post = "Tukey HSD"
        pmap = {"Kruskal-Wallis H": kw["p"], "Welch ANOVA": wa.get("p"), "one-way ANOVA": an["p"]}
        res["primary"] = {"test": primary, "p": pmap[primary], "why": why, "posthoc": post}
        res["effect_size"] = {"eta2": an["eta2"], "omega2": an["omega2"], "epsilon2_kw": kw["epsilon2"],
                              "magnitude_eta2": L.magnitude_eta2(an["eta2"])}
        boot = L.bootstrap_ci(lambda *g: L.one_way_anova(g)["eta2"], gs, B=600, conf=conf)
        if boot:
            res["effect_size"]["eta2_ci"] = boot
        bk = L.bootstrap_ci(lambda *g: L.kruskal(g)["epsilon2"], gs, B=400, conf=conf)
        if bk:
            res["effect_size"]["epsilon2_ci"] = bk
        pairs = []
        if post.startswith("Dunn"):
            post = "Dunn test (Kruskal-Wallis pooled ranks, tie-corrected, Holm-adjusted)"
            tk = [{"p_adj": d_["p_holm"], "ci95": None, "z": d_["z"]} for d_ in L.dunn(gs, names)]
        else:
            tk = L.games_howell(gs, names) if post == "Games-Howell" else (L.tukey_hsd(gs, names) if post == "Tukey HSD" else None)
        raw = []
        for i in range(k):
            for j in range(i + 1, k):
                w = L.welch_t(gs[i], gs[j], conf)
                m = L.mann_whitney(gs[i], gs[j])
                d = L.cohen_d(gs[i], gs[j], conf)
                raw.append((names[i], names[j], w, m, d))
        padj_w = L.p_adjust([r[2]["p"] for r in raw], "holm")
        padj_m = L.p_adjust([r[3]["p"] for r in raw], "holm")
        for idx, (ni, nj, w, m, d) in enumerate(raw):
            row = {"a": ni, "b": nj, "mean_diff": w["mean_diff"], "welch_p": w["p"], "welch_p_holm": padj_w[idx],
                   "diff_ci": w["diff_ci"], "mw_p": m["p"], "mw_p_holm": padj_m[idx], "hedges_g": d.get("hedges_g"),
                   "g_ci": d.get("g_ci"), "rank_biserial": m["rank_biserial"]}
            if tk:
                row["posthoc_p"] = tk[idx]["p_adj"]
                row["posthoc_ci"] = tk[idx]["ci95"]
                if "z" in tk[idx]:
                    row["dunn_z"] = tk[idx]["z"]
            sig_w, sig_m = padj_w[idx] < alpha, padj_m[idx] < alpha
            mw_only = False
            if tk and "z" in tk[idx]:
                mw_only = (padj_m[idx] < alpha) and not (tk[idx]["p_adj"] < alpha)
                sig_m = tk[idx]["p_adj"] < alpha  # rank-based verdict follows the Dunn test when it is the post hoc
            row["verdict"] = ("INCONCLUSIVE: Welch and Dunn not significant, but the two-sample Mann-Whitney is (Holm p=%s); weak evidence at most" % L.fmtp(padj_m[idx])
                              if (mw_only and not sig_w) else
                              "supported by both mean-based and rank-based tests" if sig_w and sig_m else
                              "no difference detected by either test (not evidence of equality)" if not sig_w and not sig_m else
                              "INCONCLUSIVE: mean-based and rank-based tests disagree after Holm (%s significant only)" % ("Welch" if sig_w else "rank-based"))
            pairs.append(row)
        res["pairwise"] = pairs
        res["pairwise_conventions"] = "differences and effect sizes are first minus second group; rank_biserial positive = first group tends higher; posthoc_ci is multiplicity-adjusted (Tukey / Games-Howell), diff_ci is the unadjusted Welch CI"
        res["posthoc_method"] = post if tk else post + " unavailable (scipy missing): Holm-adjusted Welch t used"
        res["agreement"] = "omnibus tests agree" if len({p < alpha for p in pmap.values() if p is not None}) == 1 else "omnibus tests DISAGREE at alpha"
    res["assumption_notes"] = reasons or ["no assumption violation detected at alpha=%.2g" % alpha]
    res["alpha"], res["ci_level"] = alpha, conf
    return res



def _design_check(a, max_cols=40):
    """Observational-design check for a group comparison: covariate balance between groups (standardised mean
    difference of every other numeric column) and units seen in more than one group (same covariate vector), which
    would allow a within-unit (paired) comparison. Returns a dict; never raises."""
    try:
        cols, rows, _, _ = load(a.data)
        rows = apply_where(cols, rows, a.where)
        rows, _ = dedup_rows(rows, a.dedup)
        jv = col_index(cols, a.value)
        jg = col_index(cols, a.group) if a.group else None
        if jg is None or not rows:
            return {}
        others = [j for j in range(len(cols)) if j not in (jv, jg)][:max_cols]
        num = {}
        for j in others:
            vals = [L.parse_num(r[j])[0] if j < len(r) else None for r in rows]
            ok = [v for v in vals if v is not None]
            if len(ok) < 0.9 * len(rows):
                continue
            if len(set(ok)) == len(rows) and all(float(v).is_integer() for v in ok):
                continue  # identifier-like column
            num[j] = vals
        groups = {}
        for i, r in enumerate(rows):
            g = L.norm_text(r[jg])
            if g:
                groups.setdefault(g, []).append(i)
        if len(groups) < 2:
            return {}
        bal = []
        for j, vals in num.items():
            allv = [v for v in vals if v is not None]
            sd = L._var(allv) ** 0.5 if len(allv) > 2 else 0
            if not sd:
                continue
            means = {}
            for g, idx in groups.items():
                xs = [vals[i] for i in idx if vals[i] is not None]
                if xs:
                    means[g] = sum(xs) / len(xs)
            if len(means) < 2:
                continue
            smd = (max(means.values()) - min(means.values())) / sd
            bal.append({"column": cols[j], "max_smd": round(smd, 3), "group_means": {g: round(m, 4) for g, m in means.items()}})
        bal.sort(key=lambda d: -d["max_smd"])
        imbalanced = [d for d in bal if d["max_smd"] >= 0.5]
        shared = 0
        if num:
            keyed = {}
            for g, idx in groups.items():
                for i in idx:
                    keyed.setdefault(tuple(num[j][i] for j in num), set()).add(g)
            shared = sum(1 for gs in keyed.values() if len(gs) >= 2)
        note = []
        if imbalanced:
            note.append("groups differ in %s (max standardised mean difference >= 0.5). Decide per column from the dictionary: if it is an input or "
                        "condition set before the outcome (dose, batch, site, instrument, baseline value), the group difference is confounded "
                        "by it - say so and add a stratified / adjusted (regress) or within-unit estimate; if it is another "
                        "measured outcome of the same units, it is not a confounder (no action)" % ", ".join("%s (%.2f)" % (d["column"], d["max_smd"]) for d in imbalanced[:6]))
        if shared:
            note.append("%d units (identical values in all other columns) occur in >= 2 groups: a within-unit comparison is "
                        "possible (build a unit key in SQL, e.g. `a||'/'||b AS unit`, then `paired --id unit --cond G --a L1 --b L2`), which removes between-unit differences" % shared)
        return {"covariates_checked": [cols[j] for j in num], "balance": bal[:12], "imbalanced": [d["column"] for d in imbalanced],
                "units_in_several_groups": shared, "notes": note}
    except Exception as e:  # diagnostics only
        return {"error": "design check skipped: %s" % e}

def cmd_compare(a):
    groups, flow, meta, inputs = _groups(a)
    if len(groups) < 2:
        raise SystemExit("need >=2 groups; found %s" % list(groups))
    res = compare(groups, a.alpha, a.conf)
    res.update(data=a.data, value=a.value, group=a.group, where=a.where, row_flow=flow, env=L.env_versions(),
               seed_bootstrap=20261119)
    if a.sensitivity and a.dedup in (None, "none"):
        a2 = argparse.Namespace(**vars(a))
        a2.dedup = "exact"
        g2, f2, _, _ = _groups(a2)
        r2 = compare(g2, a.alpha, a.conf)
        res["sensitivity_dedup_exact"] = {"duplicates_removed": f2["duplicates_removed"], "primary_p": r2["primary"]["p"],
                                          "primary_test": r2["primary"]["test"],
                                          "same_conclusion": (r2["primary"]["p"] < a.alpha) == (res["primary"]["p"] < a.alpha)}
    if a.sensitivity:
        g3, removed = {}, {}
        for g, xs in groups.items():
            o = L.outlier_flags(xs, k=1.5)
            drop = set(o.get("tukey_idx", []))
            g3[g] = [x for i, x in enumerate(xs) if i not in drop]
            removed[g] = len(drop)
        if sum(removed.values()) and all(len(v) >= 3 for v in g3.values()):
            r3 = compare(g3, a.alpha, a.conf)
            def es(r):
                e_ = r.get("effect_size", {})
                return e_.get("eta2", e_.get("hedges_g"))
            e0, e1 = es(res), es(r3)
            res["sensitivity_outliers"] = {"rule": "per-group Tukey 1.5 x IQR on the analysed variable only", "removed_per_group": removed,
                                           "primary_test": r3["primary"]["test"], "primary_p": r3["primary"]["p"],
                                           "effect_size_before": e0, "effect_size_after": e1,
                                           "direction": None if e0 is None or e1 is None else ("effect size larger without outliers" if abs(e1) > abs(e0) else "effect size smaller without outliers"),
                                           "same_conclusion": (r3["primary"]["p"] < a.alpha) == (res["primary"]["p"] < a.alpha)}
    dc = _design_check(a)
    if dc:
        res["design_check"] = dc
    name = safe_name(a.name)
    pj = out("stats", name + ".json")
    L.write_json(pj, res)
    md = render_compare(res, a)
    if dc.get("notes"):
        md += "\n## Design check (observational data)\n" + "\n".join("- " + n for n in dc["notes"]) + "\n"
        md += "- Balance (max SMD between groups): " + ", ".join("%s %.2f" % (d["column"], d["max_smd"]) for d in dc.get("balance", [])[:8]) + "\n"
    pm = out("stats", name + ".md")
    open(pm, "w", encoding="utf-8").write(md)
    log_step("compare", inputs, [pj, pm], name=name)
    print(md[:3900] + ("\n...[see %s]" % pm if len(md) > 3900 else ""))


def render_compare(res, a):
    L_ = ["# %s: %s by %s" % (a.name, a.value, a.group or "-"), "",
          "Data: `%s`; rows loaded %d, after filters %d, duplicates removed %d (%s), excluded values %s, analysed %d." % (
              a.data, res["row_flow"]["rows_loaded"], res["row_flow"]["rows_after_where"], res["row_flow"]["duplicates_removed"],
              res["row_flow"]["dedup_mode"], {k: v for k, v in res["row_flow"]["excluded_value"].items() if v} or "none",
              res["row_flow"]["rows_analysed"]), "",
          "| group | n | mean | SD | %d%% CI of mean | median | IQR | min | max | normality p |" % round(100 * a.conf), "|---|---|---|---|---|---|---|---|---|---|"]
    for g in res["groups"]:
        d = res["descriptives"][g]
        nm = res["normality"][g]
        ci = d.get("mean_ci") or [None, None]
        L_.append("| %s | %d | %s | %s | [%s, %s] | %s | %s | %s | %s | %s (%s) |" % (g, d["n"], L.fmt(d.get("mean")), L.fmt(d.get("sd")),
                  L.fmt(ci[0]), L.fmt(ci[1]), L.fmt(d.get("median")), L.fmt(d.get("iqr")), L.fmt(d.get("min")), L.fmt(d.get("max")),
                  L.fmtp(nm.get("p")), (nm.get("test") or "n/a").split(" ")[0]))
    if "warning" in res:
        L_.append("\nWARNING: " + res["warning"])
        return "\n".join(L_) + "\n"
    ev = res["equal_variance"]
    L_ += ["", "Equal variances: %s W=%s p=%s; max/min variance ratio %.2f." % (ev.get("test"), L.fmt(ev.get("W")), L.fmtp(ev.get("p")), res["variance_ratio_max_min"]),
           "Assumptions: " + "; ".join(res["assumption_notes"]) + ".",
           "**Primary test: %s, p = %s.** Why: %s." % (res["primary"]["test"], L.fmtp(res["primary"]["p"]), res["primary"]["why"])]
    t = res["tests"]
    if "welch_t" in t:
        w, m, s = t["welch_t"], t["mann_whitney"], t["student_t"]
        e = res["effect_size"]
        L_ += ["- Welch t(%.1f) = %s, p = %s; mean difference %s, %d%% CI [%s, %s]" % (w["df"], L.fmt(w["t"]), L.fmtp(w["p"]), L.fmt(w["mean_diff"]),
               round(100 * a.conf), L.fmt(w["diff_ci"][0]), L.fmt(w["diff_ci"][1])),
               "- Student t(%d) = %s, p = %s (equal-variance version, for reference)" % (s["df"], L.fmt(s["t"]), L.fmtp(s["p"])),
               "- Mann-Whitney U = %s, p = %s; rank-biserial r = %s (bootstrap CI [%s, %s]; positive = first group tends higher); Hodges-Lehmann median shift %s" % (
               L.fmt(m["U"]), L.fmtp(m["p"]), L.fmt(m["rank_biserial"]), L.fmt(((e.get("rank_biserial_ci") or {}).get("ci") or [None])[0]),
               L.fmt(((e.get("rank_biserial_ci") or {}).get("ci") or [None, None])[1]), L.fmt(m.get("median_diff_hodges_lehmann"))),
               "- Effect size: Hedges g = %s, %d%% CI [%s, %s] (%s); Cohen d = %s" % (L.fmt(e.get("hedges_g")), round(100 * a.conf),
               L.fmt((e.get("g_ci") or [None])[0]), L.fmt((e.get("g_ci") or [None, None])[1]), e.get("magnitude"), L.fmt(e.get("cohen_d")))]
    else:
        an, wa, kw = t["anova"], t["welch_anova"], t["kruskal"]
        e = res["effect_size"]
        eci = (e.get("eta2_ci") or {}).get("ci") or [None, None]
        L_ += ["- one-way ANOVA F(%d, %d) = %s, p = %s; eta^2 = %s (bootstrap %d%% CI [%s, %s]), omega^2 = %s (%s)" % (an["df"][0], an["df"][1],
               L.fmt(an["F"]), L.fmtp(an["p"]), L.fmt(an["eta2"]), round(100 * a.conf), L.fmt(eci[0]), L.fmt(eci[1]), L.fmt(an["omega2"]), e.get("magnitude_eta2")),
               "- Welch ANOVA F(%s, %s) = %s, p = %s" % (wa.get("df", ["?", "?"])[0], L.fmt((wa.get("df") or [0, None])[1]), L.fmt(wa.get("F")), L.fmtp(wa.get("p"))),
               "- Kruskal-Wallis H(%d) = %s, p = %s; epsilon^2 = %s (bootstrap CI [%s, %s])" % (kw["df"], L.fmt(kw["H"]), L.fmtp(kw["p"]), L.fmt(kw["epsilon2"]),
               L.fmt(((e.get("epsilon2_ci") or {}).get("ci") or [None])[0]), L.fmt(((e.get("epsilon2_ci") or {}).get("ci") or [None, None])[1])),
               "", "Post hoc: %s; Holm-adjusted Welch and Mann-Whitney p shown for every pair as robustness checks." % res["posthoc_method"], "",
               "| pair (first - second) | mean diff | adjusted %d%% CI (post hoc) | post hoc p | Welch p (Holm) | MW p (Holm) | Hedges g [CI] | rank-biserial | verdict |" % round(100 * a.conf),
               "|---|---|---|---|---|---|---|---|---|"]
        for p in res["pairwise"]:
            ci = p.get("posthoc_ci") or [None, None]
            g_ci = p.get("g_ci") or [None, None]
            L_.append("| %s - %s | %s | %s | %s | %s | %s | %s [%s, %s] | %s | %s |" % (p["a"], p["b"], L.fmt(p["mean_diff"]),
                      ("[%s, %s]" % (L.fmt(ci[0]), L.fmt(ci[1]))) if ci[0] is not None else "n/a (Welch unadjusted [%s, %s])" % (L.fmt(p["diff_ci"][0]), L.fmt(p["diff_ci"][1])),
                      L.fmtp(p.get("posthoc_p")) if p.get("posthoc_p") is not None else "n/a", L.fmtp(p["welch_p_holm"]), L.fmtp(p["mw_p_holm"]),
                      L.fmt(p["hedges_g"]), L.fmt(g_ci[0]), L.fmt(g_ci[1]), L.fmt(p["rank_biserial"]), p["verdict"]))
        L_.append("Conventions: " + res["pairwise_conventions"] + ".")
    L_.append("\nAgreement: %s." % res["agreement"])
    if "sensitivity_dedup_exact" in res:
        s = res["sensitivity_dedup_exact"]
        L_.append("Sensitivity (exact duplicates removed: %d): primary p = %s, same conclusion: %s." % (s["duplicates_removed"], L.fmt(s["primary_p"]), s["same_conclusion"]))
    if "sensitivity_outliers" in res:
        s = res["sensitivity_outliers"]
        L_.append("Sensitivity (%s; removed %s): primary %s p = %s, effect size %s -> %s (%s), same conclusion: %s." % (s["rule"], s["removed_per_group"],
                  s["primary_test"], L.fmtp(s["primary_p"]), L.fmt(s["effect_size_before"]), L.fmt(s["effect_size_after"]), s["direction"], s["same_conclusion"]))
    L_.append("Interpretation guard: p measures incompatibility with 'no difference', not effect size or importance; read the CI and effect size for magnitude.")
    return "\n".join(L_) + "\n"


def cmd_paired(a):
    cols, rows, meta, inputs = load(a.data)
    rows = apply_where(cols, rows, a.where)
    ji, jc, jv = col_index(cols, a.id), col_index(cols, a.cond), col_index(cols, a.value)
    cell = {}
    for r in rows:
        c = L.norm_text(r[jc])
        if c not in (a.a, a.b):
            continue
        x = L.parse_num(r[jv])[0]
        if x is None:
            continue
        cell.setdefault((L.norm_text(r[ji]), c), []).append(x)
    ids = sorted({k[0] for k in cell})
    pairs, repeats, unpaired = [], 0, 0
    for i in ids:
        va, vb = cell.get((i, a.a)), cell.get((i, a.b))
        if not va or not vb:
            unpaired += 1
            continue
        repeats += (len(va) > 1) + (len(vb) > 1)
        pairs.append((i, sum(va) / len(va), sum(vb) / len(vb)))
    if len(pairs) < 3:
        raise SystemExit("fewer than 3 complete pairs (%d)" % len(pairs))
    A_, B_ = [p_[1] for p_ in pairs], [p_[2] for p_ in pairs]
    d = [y - x for x, y in zip(A_, B_)]
    pt = L.paired_t(B_, A_, a.conf)
    wl = L.wilcoxon_signed(d)
    dz = pt.get("dz")
    n = len(d)
    se_dz = math.sqrt(1.0 / n + dz * dz / (2 * n)) if dz is not None else None
    z = L.norm_ppf(1 - (1 - a.conf) / 2)
    res = {"data": a.data, "id": a.id, "condition": a.cond, "a": a.a, "b": a.b, "value": a.value, "n_pairs": n,
           "ids_without_both_conditions": unpaired, "cells_with_repeats_averaged": repeats,
           "difference": "%s minus %s" % (a.b, a.a), "describe_difference": L.describe(d, a.conf), "normality_of_differences": L.normality(d),
           "paired_t": pt, "wilcoxon": wl, "cohen_dz": dz, "dz_ci": [dz - z * se_dz, dz + z * se_dz] if dz is not None else None,
           "primary": "paired t" if (L.normality(d).get("p") or 1) >= 0.05 or n >= 30 else "Wilcoxon signed-rank"}
    name = safe_name(a.name)
    pc = out("stats", name + "_pairs.csv")
    L.write_csv(pc, [a.id, a.a, a.b, "diff"], [[i, x, y, y - x] for (i, x, y) in pairs])
    L.write_json(out("stats", name + ".json"), res)
    dd = res["describe_difference"]
    md = ["# %s: paired %s, %s vs %s by %s" % (name, a.value, a.b, a.a, a.id), "",
          "Pairs %d (ids lacking one condition: %d; repeated measurements averaged in %d cells). Difference = %s." % (n, unpaired, repeats, res["difference"]),
          "Mean difference %s (SD %s), %d%% CI [%s, %s]; median difference %s." % (L.fmt(dd["mean"]), L.fmt(dd.get("sd")), round(100 * a.conf),
          L.fmt(dd["mean_ci"][0]), L.fmt(dd["mean_ci"][1]), L.fmt(dd["median"])),
          "Normality of differences: %s p = %s. Primary: %s." % (res["normality_of_differences"].get("test"), L.fmtp(res["normality_of_differences"].get("p")), res["primary"]),
          "- paired t(%d) = %s, p = %s; Cohen dz = %s [%s, %s]" % (pt["df"], L.fmt(pt["t"]), L.fmtp(pt["p"]), L.fmt(dz), L.fmt(res["dz_ci"][0]), L.fmt(res["dz_ci"][1])),
          "- Wilcoxon signed-rank p = %s (%s); matched-pairs rank-biserial = %s" % (L.fmtp(wl.get("p")), wl.get("method"), L.fmt(wl.get("matched_pairs_rank_biserial")))]
    open(out("stats", name + ".md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    log_step("paired", inputs, [out("stats", name + ".json"), pc], name=name)
    print("\n".join(md))


def cmd_corr(a):
    cols, rows, meta, inputs = load(a.data)
    rows = apply_where(cols, rows, a.where)
    rows, ndup = dedup_rows(rows, a.dedup)
    names = [c.strip() for c in a.cols.split(",")] if a.cols else [c for c in cols if numeric_column(rows, cols.index(c))[0] and len(numeric_column(rows, cols.index(c))[0]) >= 0.6 * len(rows)]
    idx = [col_index(cols, n) for n in names]
    parsed = [[L.parse_num(r[j])[0] for j in idx] for r in rows]
    results, ps = [], []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            pairs = [(p[i], p[j]) for p in parsed if p[i] is not None and p[j] is not None]
            x, y = [u for u, _ in pairs], [v for _, v in pairs]
            pr, sp = L.pearson(x, y, a.conf), L.spearman(x, y, a.conf)
            results.append({"x": names[i], "y": names[j], "n": len(pairs), "pearson": pr, "spearman": sp})
            ps.append(sp["p"] if a.method == "spearman" else pr["p"])
    adj = L.p_adjust(ps, "holm")
    for r, p in zip(results, adj):
        r["p_holm_" + a.method] = p
    res = {"data": a.data, "method_primary": a.method, "pairs": results, "n_pairs": len(results), "duplicates_removed": ndup,
           "missing_handling": "pairwise complete cases", "correction": "Holm over %d pairs" % len(results)}
    name = safe_name(a.name)
    L.write_json(out("stats", name + ".json"), res)
    md = ["# %s: correlations (%s primary, pairwise complete, Holm-adjusted)" % (name, a.method), "",
          "| x | y | n | Pearson r [95% CI] | Spearman rho [95% CI] | p (Holm) |", "|---|---|---|---|---|---|"]
    for r in sorted(results, key=lambda r: -abs((r["spearman"] if a.method == "spearman" else r["pearson"]).get("r") or 0)):
        pr, sp = r["pearson"], r["spearman"]
        md.append("| %s | %s | %d | %s [%s, %s] | %s [%s, %s] | %s |" % (r["x"], r["y"], r["n"], L.fmt(pr.get("r")), L.fmt((pr.get("ci") or [None])[0]),
                  L.fmt((pr.get("ci") or [None, None])[1]), L.fmt(sp.get("r")), L.fmt((sp.get("ci") or [None])[0]), L.fmt((sp.get("ci") or [None, None])[1]),
                  L.fmtp(r["p_holm_" + a.method])))
    pm = out("stats", name + ".md")
    open(pm, "w", encoding="utf-8").write("\n".join(md) + "\n")
    log_step("corr", inputs, [out("stats", name + ".json"), pm], name=name)
    t = "\n".join(md)
    print(t[:3900])


def cmd_regress(a):
    cols, rows, meta, inputs = load(a.data)
    rows = apply_where(cols, rows, a.where)
    rows, ndup = dedup_rows(rows, a.dedup)
    xs = [c.strip() for c in a.x.split(",")]
    jy, jx = col_index(cols, a.y), [col_index(cols, c) for c in xs]
    X, Y, dropped = [], [], 0
    for r in rows:
        y = L.parse_num(r[jy])[0]
        xv = [L.parse_num(r[j])[0] for j in jx]
        if y is None or any(v is None for v in xv):
            dropped += 1
            continue
        if a.log_y:
            if y <= 0:
                dropped += 1
                continue
            y = math.log(y)
        X.append(xv)
        Y.append(y)
    res = L.ols(X, Y, xs, a.conf)
    res.update(data=a.data, y=a.y, x=xs, rows_used=len(Y), rows_dropped_incomplete=dropped, duplicates_removed=ndup, log_y=a.log_y)
    # residual diagnostics
    fitted = [res["coefficients"][0]["estimate"] + sum(c["estimate"] * v for c, v in zip(res["coefficients"][1:], row)) for row in X]
    resid = [y - f for y, f in zip(Y, fitted)]
    res["residual_normality"] = L.normality(resid[:5000])
    res["residual_skew"] = L.skewness(resid)
    half = sorted(range(len(fitted)), key=lambda i: fitted[i])
    lo, hi = [resid[i] for i in half[:len(half) // 2]], [resid[i] for i in half[len(half) // 2:]]
    res["heteroscedasticity_check"] = L.levene_bf([lo, hi])
    res["heteroscedasticity_check"]["note"] = "Brown-Forsythe on residuals split at the median fitted value"
    name = safe_name(a.name)
    L.write_json(out("stats", name + ".json"), res)
    md = ["# %s: OLS %s ~ %s (n=%d, dropped incomplete %d)" % (name, ("log " if a.log_y else "") + a.y, " + ".join(xs), len(Y), dropped), "",
          "R^2 = %s, adj R^2 = %s, RMSE = %s, F p = %s, condition number = %s" % (L.fmt(res["r2"]), L.fmt(res["adj_r2"]), L.fmt(res["rmse"]),
          L.fmt(res["F_p"]), L.fmt(res["condition_number"])), "", "| term | estimate | SE | %d%% CI | t | p |" % round(100 * a.conf), "|---|---|---|---|---|---|"]
    for c in res["coefficients"]:
        md.append("| %s | %s | %s | [%s, %s] | %s | %s |" % (c["term"], L.fmt(c["estimate"]), L.fmt(c["se"]), L.fmt(c["ci"][0]), L.fmt(c["ci"][1]), L.fmt(c["t"]), L.fmtp(c["p"])))
    md.append("\nResidual normality: %s p=%s; heteroscedasticity (BF low vs high fitted) p=%s." % (res["residual_normality"].get("test"),
              L.fmt(res["residual_normality"].get("p")), L.fmt(res["heteroscedasticity_check"].get("p"))))
    pm = out("stats", name + ".md")
    open(pm, "w", encoding="utf-8").write("\n".join(md) + "\n")
    log_step("regress", inputs, [out("stats", name + ".json"), pm], name=name)
    print("\n".join(md)[:3900])


def cmd_crosstab(a):
    cols, rows, meta, inputs = load(a.data)
    rows = apply_where(cols, rows, a.where)
    jr, jc = col_index(cols, a.row), col_index(cols, a.col)
    rv = sorted({L.norm_text(r[jr]) for r in rows if L.norm_text(r[jr])})
    cv = sorted({L.norm_text(r[jc]) for r in rows if L.norm_text(r[jc])})
    tab = [[sum(1 for r in rows if L.norm_text(r[jr]) == x and L.norm_text(r[jc]) == y) for y in cv] for x in rv]
    res = L.chi2_independence(tab)
    res.update(rows=rv, cols=cv, table=tab, data=a.data)
    if len(rv) == 2 and len(cv) == 2 and L.HAVE_SCIPY:
        o, p = L._ss.fisher_exact(tab)
        res["fisher_exact"] = {"odds_ratio": float(o), "p": float(p)}
    name = safe_name(a.name)
    L.write_json(out("stats", name + ".json"), res)
    log_step("crosstab", inputs, [out("stats", name + ".json")], name=name)
    print(json.dumps(L.clean_json(res), ensure_ascii=False)[:3000])

def cmd_reconcile(a):
    ca, ra, ma, ia = load(a.a)
    cb, rb, mb, ib = load(a.b)
    from collections import Counter
    from decimal import Decimal, InvalidOperation

    if a.map:
        pairs = [tuple(pair.split("=",1)) for pair in a.map.split(",")]
    elif a.by_position:
        if len(ca) != len(cb):
            raise SystemExit("unequal column counts; map comparable columns explicitly")
        pairs = list(zip(ca,cb))
    else:
        def canonical(field):
            return "".join(c for c in field.casefold() if c.isalnum())
        for names in (ca,cb):
            norm = [canonical(field) for field in names]
            if len(norm) != len(set(norm)) or "" in norm:
                raise SystemExit("column names are ambiguous after normalization; pass --map")
        lookup = {canonical(field):field for field in cb}
        pairs = [(field,lookup[canonical(field)]) for field in ca if canonical(field) in lookup]
    if not pairs or any(len(pair)!=2 for pair in pairs):
        raise SystemExit("provide a column mapping such as --map 'fieldA=fieldB'")
    ja = [col_index(ca,x) for x,_ in pairs]
    jb = [col_index(cb,y) for _,y in pairs]
    text_fields = {field.strip() for field in (a.text_cols or "").split(",") if field.strip()}
    if not text_fields.issubset({x for x,_ in pairs}):
        raise SystemExit("--text-cols must name mapped fields in the first table")
    units = L.read_json(a.units, {}) if a.units else {}
    if a.units and not units:
        raise SystemExit("--units requires a JSON object of quantity field definitions")
    if not set(units).issubset({x for x,_ in pairs} - text_fields):
        raise SystemExit("Quantity rules must refer to mapped, non-identifier fields in table A")
    factors, ucols = {}, {}
    for field,rule in units.items():
        scale = {norm_unit(k): Decimal(str(v)) for k,v in rule["unit_map"].items()}
        if not scale or any(not f.is_finite() or f <= 0 for f in scale.values()):
            raise SystemExit("Each unit conversion needs a positive finite scale")
        target = norm_unit(rule["unit_to"])
        if target in scale and scale[target] != 1:
            raise SystemExit("The target unit must have unit scale one")
        scale[target]=Decimal(1);factors[field]=scale
        for side, names in (("A",ca),("B",cb)):
            name=rule.get(side.lower()+"_unit_column")
            ucols[field,side] = col_index(names,name) if name else None
    quantity_rx = re.compile(r"^([<>]=?|≤|≥)?\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?)\s*(.*?)$")
    import decimal
    def quantity(field, raw, row, side):
        rule=units[field]; m=quantity_rx.fullmatch(L.norm_text(raw))
        if not m:return ("unresolved",side,raw)
        op={"≤":"<=","≥":">="}.get(m[1],m[1] or "")
        inline=norm_unit(m[3]); source=ucols[field,side]
        companion=norm_unit(row[source]) if source is not None else norm_unit(rule.get(side.lower()+"_unit",""))
        scale=factors[field]
        if inline and companion and (inline not in scale or companion not in scale or scale[inline] != scale[companion]):
            return ("unresolved",side,raw,companion)
        unit=inline or companion
        if unit not in scale: return ("unresolved",side,raw,unit)
        value=Decimal(m[2])
        with decimal.localcontext() as ctx:
            ctx.prec=max(32,len(value.as_tuple().digits)+len(scale[unit].as_tuple().digits))
            amount=value*scale[unit]
        return ("quantity",op,amount)
    def key(row,js,side):
        values = []
        for (field,_),j in zip(pairs,js):
            raw = str(row[j])
            if field in text_fields:
                values.append(("text",raw))
                continue
            if field in units:
                values.append(quantity(field,raw,row,side))
                continue
            if a.exact_numeric:
                try:
                    number = Decimal(raw.strip())
                    if not number.is_finite():
                        raise InvalidOperation
                    values.append(("numeric",number))
                except InvalidOperation:
                    values.append(("text",raw))
            else:
                number,kind,info = L.parse_num(raw)
                if kind == "num_unit":
                    values.append(("unconverted quantity",norm_unit(info["unit"]),round(number,a.ndigits)))
                elif kind.startswith("censored"):
                    values.append(("qualified text",L.norm_text(raw)))
                else:
                    values.append(("text",L.norm_text(raw).lower()) if number is None else ("numeric",round(number,a.ndigits)))
        return tuple(values)
    ka, kb = Counter(key(row,ja,"A") for row in ra), Counter(key(row,jb,"B") for row in rb)
    only_a, only_b = ka-kb,kb-ka
    differences = []
    common = []
    confirmed = []
    joins = []
    if a.write_common:
        from collections import defaultdict,deque
        mirrors=defaultdict(deque)
        for mate,row in enumerate(rb,1): mirrors[key(row,jb,"B")].append(mate)

    for side,rows,indices,other in (("A",ra,ja,kb),("B",rb,jb,ka)):
        remaining = other.copy()
        for i,row in enumerate(rows,1):
            row_key = key(row,indices,side)
            if remaining[row_key]:
                remaining[row_key] -= 1
                if side == "A" and a.write_common:
                    common.append(row)
                    joined=[]
                    for (field,_), j, val in zip(pairs,ja,row_key):
                        joined.append(val[1]+format(val[2],"f") if field in units else row[j])
                    confirmed.append(joined)
                    joins.append([len(confirmed),i,mirrors[row_key].popleft()])
            else:
                differences.append([side,i]+[row[j] for j in indices])
    cols_cmp = []
    for (x, y), j1, j2 in zip(pairs, ja, jb):
        if x in text_fields:
            cols_cmp.append({"a":x,"b":y,"comparison":"verbatim text","sum_match":None})
            continue
        if x in units:
            av=[quantity(x,str(row[j1]),row,"A") for row in ra]
            bv=[quantity(x,str(row[j2]),row,"B") for row in rb]
            numbers_a=[z[2] for z in av if z[0]=="quantity" and not z[1]]
            numbers_b=[z[2] for z in bv if z[0]=="quantity" and not z[1]]
            cols_cmp.append({"a":x,"b":y,"target_unit":units[x]["unit_to"],"resolved_uncensored_a":len(numbers_a),
                             "resolved_uncensored_b":len(numbers_b),"unresolved_a":sum(z[0]=="unresolved" for z in av),
                             "unresolved_b":sum(z[0]=="unresolved" for z in bv),"sum_a":str(sum(numbers_a)),
                             "sum_b":str(sum(numbers_b)),"sum_match":sum(numbers_a)==sum(numbers_b) if numbers_a and numbers_b else None})
            continue
        if any(L.parse_num(row[j])[1] == "num_unit" for side_rows,j in ((ra,j1),(rb,j2)) for row in side_rows):
            cols_cmp.append({"a":x,"b":y,"comparison":"keeps original units; supply --units for a common scale","sum_match":None})
            continue
        va, _, ba = numeric_column(ra, j1)
        vb, _, bb = numeric_column(rb, j2)
        cols_cmp.append({"a": x, "b": y, "n_numeric_a": len(va), "n_numeric_b": len(vb), "sum_a": sum(va) if va else None,
                         "sum_b": sum(vb) if vb else None, "non_numeric_a": ba, "non_numeric_b": bb,
                         "sum_match": (abs(sum(va) - sum(vb)) <= 1e-6 * max(1, abs(sum(va)))) if va and vb else None})
    res = {"a": a.a, "b": a.b, "rows_a": len(ra), "rows_b": len(rb), "mapping": pairs, "rounding_digits": a.ndigits,
           "rows_only_in_a": sum(only_a.values()), "rows_only_in_b": sum(only_b.values()),
           "text_fields": sorted(text_fields), "numeric_policy":"exact decimal" if a.exact_numeric else "rounded numeric",
           "examples_only_in_a":[row[2:] for row in differences if row[0]=="A"][:5],
           "examples_only_in_b":[row[2:] for row in differences if row[0]=="B"][:5],
           "columns": cols_cmp}
    res["verdict"] = "IDENTICAL multisets of rows on mapped columns" if not only_a and not only_b else "DIFFERENT: see rows_only_in_a/b"
    name = safe_name(a.name)
    detail_path = out("evidence",name+"_unmatched.csv")
    L.write_csv(detail_path,["side","source_data_row_1based"]+[x for x,_ in pairs],differences)
    L.write_json(out("evidence", name + ".json"), res)
    outputs = [out("evidence",name+".json"),detail_path]
    if a.write_common:
        common_path = out("evidence",name+"_common.csv")
        L.write_csv(common_path,ca,common)
        outputs.append(common_path)
        canonical=out("evidence", name + "_confirmed.csv")
        rowmap=out("evidence", name + "_matched_rows.csv")
        L.write_csv(canonical,[field for field,_ in pairs],confirmed)
        L.write_csv(rowmap,["confirmed_row","row_a","row_b"],joins)
        res["confirmed_projection"]={"table":os.path.relpath(canonical,OUT),"matched_rows":os.path.relpath(rowmap,OUT),
                                     "units":{field:r["unit_to"] for field,r in units.items()},
                                     "scope":"Mapped fields only. Each paired row occurs once in each source."}
        L.write_json(out("evidence", name + ".json"), res)
        outputs.extend([canonical,rowmap])
    log_step("reconcile", ia + ib + ([a.units] if a.units else []), outputs, name=name)
    print("reconcile %s: rows A=%d B=%d; mapped %d columns; only in A: %d, only in B: %d -> %s" % (name, len(ra), len(rb), len(pairs),
          res["rows_only_in_a"], res["rows_only_in_b"], res["verdict"]))
    for c in cols_cmp:
        if c.get("sum_match") is False and "non_numeric_a" in c:
            print("  column %s/%s: sums %s vs %s, non-numeric A %s B %s" % (c["a"], c["b"], L.fmt(c["sum_a"]), L.fmt(c["sum_b"]),
                  {k: v for k, v in c["non_numeric_a"].items() if v}, {k: v for k, v in c["non_numeric_b"].items() if v}))
    for e in res["examples_only_in_a"][:3]:
        print("  only in A: %s" % e)
    for e in res["examples_only_in_b"][:3]:
        print("  only in B: %s" % e)

# ----------------------------------------------------------------------------------------------
# cleaning
# ----------------------------------------------------------------------------------------------

def fix_mojibake(s):
    if not L.MOJIBAKE.search(s):
        return s
    for enc in ("cp1252", "latin-1"):
        try:
            t = s.encode(enc).decode("utf-8")
            if not L.MOJIBAKE.search(t):
                return t
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return s


def norm_unit(u):
    u = L.norm_text(u or "").replace("\u00b5", "\u03bc")
    u = re.sub(r"(^|/)u(?=[a-zA-Z])", lambda m: m.group(1) + "\u03bc", u)
    return u.replace(" ", "")


def sig_digits(raw):
    s = L.norm_text(raw).lower().replace(",", ".").lstrip("+-<>=")
    m = re.match(r"^(\d*\.?\d*)", s.split("e")[0].split("x")[0])
    digits = (m.group(1) if m else "").replace(".", "").lstrip("0")
    return max(1, len(digits)) if digits else 1


def sig_format(x, sig, keep_dec=None):
    """Format x without losing the significant digits of the raw value; plain notation."""
    if keep_dec is not None:
        return ("%." + str(keep_dec) + "f") % x
    import decimal
    d = decimal.Decimal(repr(x))
    if x == 0:
        return "0"
    q = d.adjusted() - sig + 1
    d = d.quantize(decimal.Decimal(1).scaleb(q)) if q < 0 else d.quantize(decimal.Decimal(1)) if q == 0 else (d.scaleb(-q).quantize(decimal.Decimal(1)).scaleb(q))
    return format(d, "f")


def parse_date(s, fmts):
    s = L.norm_text(s)
    for f in fmts or ["%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%Y%m%d", "%d.%m.%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]:
        try:
            return datetime.datetime.strptime(s, f), f
        except ValueError:
            continue
    return None, None


def cmd_clean(a):
    rules = L.read_json(a.rules)
    if rules is None:
        raise SystemExit("cannot read rules JSON %s" % a.rules)
    data = a.data or rules.get("input")
    cols, rows, meta, inputs = load(data)
    name = safe_name(a.name or rules.get("name") or "cleaned")
    shutil.copyfile(a.rules, out("tables", name + "_rules.json"))
    # raw snapshot (never overwrite the input)
    snap = out("tables", name + "_raw_snapshot.csv")
    L.write_csv(snap, ["_src_row"] + cols, [[i + 1] + r for i, r in enumerate(rows)])
    crules = rules.get("columns", {})
    row_rules = rules.get("row_rules", [])
    gmiss = rules.get("missing_tokens", [])
    changes, issues = [], []
    stats = {c: {"n": len(rows), "missing_raw": 0, "missing_kinds": {}, "converted": 0, "mojibake_fixed": 0,
                 "out_of_range": 0, "below_lod": 0, "parse_fail": 0, "unit_unknown": 0, "outliers_flagged": 0, "normalized_text": 0}
             for c in cols}
    newcols = [crules.get(c, {}).get("rename", c) for c in cols]
    extra_cols = []
    cleaned, flags = [], []
    unit_cols = {r.get("unit_column") for r in crules.values() if r.get("unit_column")}
    unit_targets = {}
    for i, r in enumerate(rows):
        newr, rf = [], []
        for j, c in enumerate(cols):
            rule = dict(crules.get(c, {}))
            for rr in row_rules:
                when = rr.get("when", {})
                if all(L.norm_text(r[cols.index(k)]).lower() == L.norm_text(v).lower() for k, v in when.items() if k in cols):
                    rule.update(rr.get("columns", {}).get(c, {}))
            raw = r[j]
            v = raw
            if rule.get("fix_encoding", rules.get("fix_encoding", True)):
                fx = fix_mojibake(v)
                if fx != v:
                    stats[c]["mojibake_fixed"] += 1
                    changes.append([i + 1, c, raw, fx, "encoding repair (cp1252/latin-1 -> utf-8)"])
                    v = fx
            typ = rule.get("type", "auto")
            if typ in ("text", "category", "id"):
                t = L.norm_text(v) if rule.get("strip", True) else v
                if rule.get("case") == "upper":
                    t = t.upper()
                elif rule.get("case") == "lower":
                    t = t.lower()
                if rule.get("map"):
                    mp = {L.norm_text(k).lower(): val for k, val in rule["map"].items()}
                    t = mp.get(t.lower(), t)
                if t.lower() in {x.lower() for x in L.MISSING_TOKENS | set(gmiss) | set(rule.get("missing_tokens", []))} and t != "":
                    stats[c]["missing_raw"] += 1
                    stats[c]["missing_kinds"]["token:" + t] = stats[c]["missing_kinds"].get("token:" + t, 0) + 1
                    changes.append([i + 1, c, raw, "", "missing token -> empty"])
                    t = ""
                elif t == "":
                    stats[c]["missing_raw"] += 1
                    stats[c]["missing_kinds"]["blank"] = stats[c]["missing_kinds"].get("blank", 0) + 1
                if t != v and t != "":
                    stats[c]["normalized_text"] += 1
                    changes.append([i + 1, c, raw, t, "text normalisation (trim/case/map)"])
                newr.append(t)
                continue
            if typ == "date":
                dt, f = parse_date(v, rule.get("date_formats"))
                if dt is None:
                    if L.norm_text(v).lower() in L.MISSING_TOKENS:
                        stats[c]["missing_raw"] += 1
                        newr.append("")
                    else:
                        stats[c]["parse_fail"] += 1
                        issues.append([c, i + 1, raw, "date parse failure", "kept raw, flagged"])
                        newr.append(v)
                        rf.append(c + ":date_unparsed")
                    continue
                iso = dt.strftime(rule.get("out_format", "%Y-%m-%d"))
                if iso != v:
                    changes.append([i + 1, c, raw, iso, "date %s -> ISO" % f])
                    stats[c]["converted"] += 1
                newr.append(iso)
                continue
            if c in unit_cols or typ == "keep":
                newr.append(raw if c in unit_cols else v)
                if c in unit_cols and v != raw:  # undo the per-cell repair log; unit columns are handled after the loop
                    changes.pop()
                    stats[c]["mojibake_fixed"] -= 1
                continue
            # numeric
            x, kind, info = L.parse_num(v, decimal_comma=rule.get("decimal_comma"),
                                        extra_missing=list(gmiss) + rule.get("missing_tokens", []),
                                        sentinels=rule.get("sentinels", rules.get("sentinels")))
            if typ == "auto" and kind == "text":
                newr.append(L.norm_text(v))
                continue
            if x is None:
                if kind == "missing":
                    stats[c]["missing_raw"] += 1
                    key = "blank" if not L.norm_text(v) else "token:" + L.norm_text(v)
                    stats[c]["missing_kinds"][key] = stats[c]["missing_kinds"].get(key, 0) + 1
                    if L.norm_text(v):
                        changes.append([i + 1, c, raw, "", "missing token -> empty (not imputed)"])
                    newr.append("")
                elif kind == "sentinel":
                    stats[c]["missing_raw"] += 1
                    stats[c]["missing_kinds"]["sentinel:" + L.norm_text(v)] = stats[c]["missing_kinds"].get("sentinel:" + L.norm_text(v), 0) + 1
                    changes.append([i + 1, c, raw, "", "sentinel code -> missing (not imputed)"])
                    newr.append("")
                elif kind.startswith("censored"):
                    stats[c]["below_lod"] += 1
                    stats[c]["missing_kinds"][kind] = stats[c]["missing_kinds"].get(kind, 0) + 1
                    pol = rule.get("below_lod", "keep_flag")
                    if pol == "half_lod" and kind == "censored_lt":
                        nv = info["limit"] / 2
                        changes.append([i + 1, c, raw, repr(nv), "censored <LOD -> LOD/2 (rule)"])
                        newr.append(repr(nv))
                    else:
                        newr.append(L.norm_text(v))  # keep censored token verbatim
                    rf.append(c + ":" + kind)
                else:
                    stats[c]["parse_fail"] += 1
                    issues.append([c, i + 1, raw, "non-numeric value in numeric field", "kept raw, flagged for manual check"])
                    newr.append(v)
                    rf.append(c + ":unparsed")
                continue
            nv = x
            rule_note = []
            if kind == "num_unit" or rule.get("unit_column"):
                unit = info.get("unit") if kind == "num_unit" else fix_mojibake(r[cols.index(rule["unit_column"])])
                unit_n = norm_unit(unit)
                umap = {norm_unit(k): f for k, f in (rule.get("unit_map") or {}).items()}
                if umap:
                    if unit_n in umap:
                        f = float(umap[unit_n])
                        if f != 1:
                            nv = x * f
                        rule_note.append("unit %s x%s -> %s" % (unit_n, repr(f).rstrip("0").rstrip("."), rule.get("unit_to", "target unit")))
                        if rule.get("unit_column") and rule.get("unit_to"):
                            unit_targets.setdefault((i, rule["unit_column"]), set()).add(rule["unit_to"])
                    elif unit_n:
                        stats[c]["unit_unknown"] += 1
                        issues.append([c, i + 1, raw, "unit %r not in unit_map" % unit, "value kept unconverted, flagged"])
                        rf.append(c + ":unit_unknown")
            if rule.get("factor"):
                nv = nv * float(rule["factor"])
                rule_note.append("x%s" % rule["factor"])
            lo, hi = rule.get("valid_min"), rule.get("valid_max")
            if (lo is not None and nv < lo) or (hi is not None and nv > hi):
                stats[c]["out_of_range"] += 1
                act = rule.get("out_of_range", "flag")
                issues.append([c, i + 1, raw, "outside valid range [%s, %s]" % (lo, hi), act])
                rf.append(c + ":out_of_range")
                if act == "set_missing":
                    changes.append([i + 1, c, raw, "", "out of physical range -> missing"])
                    newr.append("")
                    continue
                if act == "cap":
                    capv = lo if (lo is not None and nv < lo) else hi
                    changes.append([i + 1, c, raw, repr(capv), "out of range -> capped"])
                    nv = capv
            dec = rule.get("decimals")
            if dec is not None:
                s_out = ("%." + str(dec) + "f") % nv
            else:
                plain = not re.search(r"[eE\u00d7xX^]", L.norm_text(v))
                s_out = sig_format(nv, sig_digits(v), L.decimals_of(v) if (plain and nv == x) else None)
            fmt_only = (nv == x and kind == "num" and not rule_note and L.norm_text(v).replace(",", ".").lstrip("+") in (s_out, s_out.lstrip("0"), "+" + s_out)) \
                or (nv == x and kind == "num" and re.fullmatch(r"[+-]?\d*\.?\d+", L.norm_text(v)) is not None)
            if fmt_only:
                s_out = L.norm_text(v)  # plain number: keep the source spelling, nothing to log
            elif (rule_note and nv != x) or kind == "num_unit" or L.norm_text(v) != s_out:
                stats[c]["converted"] += 1
                why = "; ".join(rule_note) if nv != x else "numeric normalisation (decimal comma / thousands separator / scientific notation / inline unit)"
                changes.append([i + 1, c, raw, s_out, why])
            newr.append(s_out)
        cleaned.append(newr)
        flags.append(rf)
    # unit columns: after conversion the row's unit becomes the target unit (raw unit kept in the change log)
    for (i, ucol), targets in unit_targets.items():
        j = cols.index(ucol)
        if len(targets) == 1:
            t = targets.pop()
            if t and cleaned[i][j] != t:
                changes.append([i + 1, ucol, rows[i][j], t, "unit relabelled after conversion of the row's values"])
                stats[ucol]["converted"] += 1
                cleaned[i][j] = t
        elif len(targets) > 1:
            issues.append([ucol, i + 1, rows[i][j], "values converted to different target units %s" % sorted(targets), "unit column kept raw"])
    for i, r in enumerate(cleaned):
        for j, c in enumerate(cols):
            if c in unit_cols and not any((i, c) == k for k in unit_targets):
                fx = fix_mojibake(r[j])
                if fx != r[j]:
                    stats[c]["mojibake_fixed"] += 1
                    changes.append([i + 1, c, rows[i][j], fx, "encoding repair (cp1252/latin-1 -> utf-8)"])
                    cleaned[i][j] = fx
    # cross-field row checks, e.g. {"expr": "low <= high"} (evaluated on cleaned values; flags only)
    row_check_stats = []
    for rc in rules.get("row_checks", []):
        expr = rc["expr"] if isinstance(rc, dict) else rc
        toks = re.split(r"\s*(<=|>=|<|>|==|!=)\s*", expr.strip())
        st = {"expr": expr, "why": rc.get("why") if isinstance(rc, dict) else None, "checked": 0, "violations": 0, "not_checkable": 0}
        for i, r in enumerate(cleaned):
            vals = []
            for t in toks[0::2]:
                if t in newcols:
                    vals.append(L.parse_num(r[newcols.index(t)])[0])
                elif t in cols:
                    vals.append(L.parse_num(r[cols.index(t)])[0])
                else:
                    try:
                        vals.append(float(t))
                    except ValueError:
                        vals.append(None)
            if any(v is None for v in vals):
                st["not_checkable"] += 1
                continue
            st["checked"] += 1
            ok = all({"<=": a_ <= b_, ">=": a_ >= b_, "<": a_ < b_, ">": a_ > b_, "==": a_ == b_, "!=": a_ != b_}[op]
                     for a_, op, b_ in zip(vals, toks[1::2], vals[1:]))
            if not ok:
                st["violations"] += 1
                flags[i].append("check:" + expr.replace(" ", ""))
                issues.append([expr, i + 1, ", ".join("%s=%s" % (t, v) for t, v in zip(toks[0::2], vals)), "row check violated: " + expr,
                               "flagged, values kept (manual confirmation)"])
        row_check_stats.append(st)
    # outlier flags (no deletion)
    ocfg = rules.get("outliers", {"method": "iqr", "k": 1.5})
    if ocfg.get("method", "iqr") != "none":
        groupcol = ocfg.get("group_by")
        for j, c in enumerate(cols):
            rule = crules.get(c, {})
            if rule.get("type") in ("text", "category", "id", "date", "keep") or c in unit_cols:
                continue
            buckets = {}
            for i, r in enumerate(cleaned):
                x = L.parse_num(r[j])[0]
                if x is not None:
                    key = r[cols.index(groupcol)] if groupcol in cols else "_all"
                    buckets.setdefault(key, []).append((i, x))
            for key, items in buckets.items():
                vals = [x for _, x in items]
                if len(vals) < 8:
                    continue
                o = L.outlier_flags(vals, k=ocfg.get("k", 1.5))
                hit = o["extreme_idx"] if ocfg.get("level") == "extreme" else o["tukey_idx"]
                for h in hit:
                    i = items[h][0]
                    stats[c]["outliers_flagged"] += 1
                    flags[i].append(c + ":outlier_iqr")
                    issues.append([c, i + 1, rows[i][j], "statistical outlier (Tukey k=%s%s) value %s" % (ocfg.get("k", 1.5),
                                   ", group %s" % key if key != "_all" else "", cleaned[i][j]), "flagged, kept (no automatic deletion)"])
    # duplicates
    dcfg = rules.get("dedup", {})
    dup_groups, removed = [], set()
    if dcfg.get("key") or dcfg.get("mode") == "exact":
        keys = dcfg.get("key") or cols
        kidx = [cols.index(k) for k in keys]
        grp = {}
        for i, r in enumerate(cleaned):
            k = tuple(L.norm_text(r[j]).lower() if dcfg.get("normalize", True) else r[j] for j in kidx)
            if all(x == "" for x in k):
                continue
            grp.setdefault(k, []).append(i)
        for k, ids in grp.items():
            if len(ids) < 2:
                continue
            identical = len({tuple(cleaned[i]) for i in ids}) == 1
            policy = dcfg.get("keep", "first")
            if policy == "most_complete":
                keep = max(ids, key=lambda i: (sum(1 for v in cleaned[i] if v != ""), -i))
            elif policy == "last":
                keep = ids[-1]
            else:
                keep = ids[0]
            action = dcfg.get("action", "remove_identical")
            drop = [i for i in ids if i != keep] if (action == "remove_all" or identical) else []
            removed.update(drop)
            dup_groups.append({"key": list(k), "rows": [i + 1 for i in ids], "kept": keep + 1, "dropped": [i + 1 for i in drop],
                               "identical_after_cleaning": identical,
                               "note": "identical records collapsed" if identical and drop else ("conflicting values: all kept, flagged for manual decision" if not drop else "removed by key policy")})
            if not drop:
                for i in ids:
                    flags[i].append("dup_conflict")
                issues.append(["|".join(keys), ",".join(str(i + 1) for i in ids), "", "duplicate key with conflicting values", "kept all, manual confirmation"])
    # write outputs
    fin_cols = ["_src_row"] + newcols + ["_flags"]
    fin = [[i + 1] + r + [";".join(flags[i])] for i, r in enumerate(cleaned) if i not in removed]
    pc = out("tables", name + ".csv")
    L.write_csv(pc, fin_cols, fin)
    pch = out("tables", name + "_changes.csv")
    L.write_csv(pch, ["src_row", "field", "raw_value", "new_value", "rule"], changes)
    pis = out("tables", name + "_issues.csv")
    L.write_csv(pis, ["field", "src_row", "raw_value", "issue", "action"], issues)
    # independent recount from the written CSV (report == table check)
    _, frows, _ = L.read_table(pc)
    recount = {}
    for j, c in enumerate(newcols):
        colv = [r[j + 1] for r in frows]
        recount[c] = {"empty_in_output": sum(1 for v in colv if v == "")}
    report = {"input": data, "input_sha256_16": L.sha256_file(inputs[0]) if inputs and os.path.isfile(inputs[0]) else None,
              "rules_file": a.rules, "rules_sha256_16": L.sha256_file(a.rules), "rows_in": len(rows), "rows_out": len(fin),
              "rows_removed_as_duplicates": len(removed), "duplicate_groups": dup_groups, "fields": {}, "n_changes": len(changes),
              "n_issues": len(issues), "env": L.env_versions(), "imputation": "none (missing stays missing; censored values kept verbatim unless a rule says otherwise)"}
    checks = []
    for c, nc in zip(cols, newcols):
        s = stats[c]
        exp_empty = sum(1 for i, r in enumerate(cleaned) if i not in removed and r[newcols.index(nc)] == "")
        ok = exp_empty == recount[nc]["empty_in_output"]
        checks.append({"field": nc, "check": "empty cells report vs CSV", "report": exp_empty, "csv": recount[nc]["empty_in_output"], "pass": ok})
        report["fields"][nc] = dict(s, source_column=c, missing_after=exp_empty, missing_rate_after=round(exp_empty / max(1, len(fin)), 4))
    nchg = sum(1 for _ in open(pch, encoding="utf-8")) - 1
    checks.append({"check": "changes.csv rows == n_changes", "report": len(changes), "csv": nchg, "pass": nchg == len(changes)})
    checks.append({"check": "rows_out == rows_in - removed", "report": len(rows) - len(removed), "csv": len(frows), "pass": len(frows) == len(rows) - len(removed)})
    report["row_checks"] = row_check_stats
    report["self_checks"] = checks
    report["self_check_status"] = "PASS" if all(c["pass"] for c in checks) else "FAIL"
    pr = out("tables", name + "_quality_report.json")
    L.write_json(pr, report)
    md = ["# Data quality report: %s" % name, "", "Input `%s` (sha256 %s), rules `%s` (sha256 %s). Rows in %d, out %d, duplicate rows removed %d, cell changes %d, open issues %d. Self-check: %s." % (
        data, report["input_sha256_16"], a.rules, report["rules_sha256_16"], len(rows), len(fin), len(removed), len(changes), len(issues), report["self_check_status"]), "",
        "| field | missing (raw) | kinds | converted | encoding fixed | out of range | censored | parse fail | unit unknown | outliers flagged | missing after | rate |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for nc, s in report["fields"].items():
        md.append("| %s | %d | %s | %d | %d | %d | %d | %d | %d | %d | %d | %.1f%% |" % (nc, s["missing_raw"], ", ".join("%s:%d" % kv for kv in s["missing_kinds"].items())[:60],
                  s["converted"], s["mojibake_fixed"], s["out_of_range"], s["below_lod"], s["parse_fail"], s["unit_unknown"], s["outliers_flagged"], s["missing_after"], 100 * s["missing_rate_after"]))
    if row_check_stats:
        md += ["", "| row check | checked | violations | not checkable |", "|---|---|---|---|"]
        md += ["| %s | %d | %d | %d |" % (r_["expr"], r_["checked"], r_["violations"], r_["not_checkable"]) for r_ in row_check_stats]
    if dup_groups:
        md += ["", "Duplicate groups (key %s): %d; rows removed %d." % (dcfg.get("key") or "all columns", len(dup_groups), len(removed))]
        for g in dup_groups[:15]:
            md.append("- rows %s: kept %s, dropped %s (%s)" % (g["rows"], g["kept"], g["dropped"], g["note"]))
    pm = out("tables", name + "_quality_report.md")
    open(pm, "w", encoding="utf-8").write("\n".join(md) + "\n")
    log_step("clean", inputs + [a.rules], [pc, pch, pis, pr, pm, snap], name=name)
    print("\n".join(md)[:3900])
    print("\nfiles: tables/%s.csv, _changes.csv (%d), _issues.csv (%d), _quality_report.json/.md, _raw_snapshot.csv" % (name, len(changes), len(issues)))

# ----------------------------------------------------------------------------------------------
# plotting
# ----------------------------------------------------------------------------------------------

def _prepare_plot(a):
    cols, rows, meta, inputs = load(a.data)
    rows = apply_where(cols, rows, a.where)
    rows, ndup = dedup_rows(rows, a.dedup)
    name = safe_name(a.name)
    kind = a.kind
    jy = col_index(cols, a.y) if a.y else None
    jx = col_index(cols, a.x) if a.x else None
    jg = col_index(cols, a.group) if a.group else None
    trace, plotted = [], 0
    groups = {}
    dropped = 0
    for i, r in enumerate(rows):
        g = L.norm_text(r[jg]) if jg is not None else "all"
        yv = L.parse_num(r[jy])[0] if jy is not None else None
        xv = L.parse_num(r[jx])[0] if jx is not None and kind in ("scatter", "line") else (L.norm_text(r[jx]) if jx is not None else None)
        need = [yv] + ([xv] if kind in ("scatter", "line") else [])
        if any(v is None for v in need) or (jg is not None and not g):
            dropped += 1
            continue
        groups.setdefault(g, []).append((xv, yv, i))
    if a.order:
        order = [s.strip() for s in a.order.split(",")]
        groups = {g: groups[g] for g in order if g in groups} | {g: v for g, v in groups.items() if g not in order}
    elif groups and all(L.parse_num(g)[1] == "num" for g in groups):
        groups = dict(sorted(groups.items(), key=lambda kv: L.parse_num(kv[0])[0]))  # numeric codes in numeric order
    width_mm = {"single": 89, "onehalf": 120, "double": 183}.get(a.width, 89)
    w_in = width_mm / 25.4
    h_in = w_in * a.aspect
    ylab = a.ylabel or (a.y + (" (%s)" % a.unit if a.unit else ""))
    if not a.unit and not a.ylabel and kind != "hist":
        print("WARNING: no --unit/--ylabel given: the axis label has no unit. Rerun with --unit from the dictionary (or --unit 'unitless').")
    xlab = a.xlabel or (a.x or a.group or "")
    files, qa = [], {}
    summary_rows = []
    for gi, (g, pts) in enumerate(groups.items()):
        ys = [p[1] for p in pts]
        d = L.describe(ys)
        summary_rows.append([g, d["n"], d.get("mean"), d.get("sd"), d.get("sem"), (d.get("mean_ci") or [None, None])[0],
                             (d.get("mean_ci") or [None, None])[1], d.get("median"), d.get("q1"), d.get("q3"), d.get("min"), d.get("max")])
        for p in pts:
            trace.append([os.path.basename(a.data.split("::")[0]), p[2] + 1, g, p[0], p[1]])
    plotted = len(trace)
    return dict(cols=cols, rows=rows, inputs=inputs, name=name, kind=kind, groups=groups, trace=trace, plotted=plotted,
                dropped=dropped, ndup=ndup, w_in=w_in, h_in=h_in, width_mm=width_mm, ylab=ylab, xlab=xlab, summary_rows=summary_rows)


def _write_plot_records(a, P, qa, files, cmd="plot"):
    name, kind, groups = P["name"], P["kind"], P["groups"]
    pt = out("figures", name + "_data.csv")
    L.write_csv(pt, ["source", "src_row_after_filter", "group", "x", "y"], P["trace"])
    ps = out("figures", name + "_summary.csv")
    L.write_csv(ps, ["group", "n", "mean", "sd", "sem", "ci95_lo", "ci95_hi", "median", "q1", "q3", "min", "max"], P["summary_rows"])
    qa.update(rows_loaded=len(P["rows"]), rows_plotted=P["plotted"], rows_dropped_missing=P["dropped"], duplicates_removed=P["ndup"],
              groups={g: len(v) for g, v in groups.items()}, check_rows=("PASS" if P["plotted"] + P["dropped"] == len(P["rows"]) else "FAIL"))
    if kind == "bar":
        qa["error_bars"] = {"sd": "mean +- 1 SD", "sem": "mean +- 1 SEM", "ci": "mean with t-based 95% CI"}[a.error]
        qa["warning"] = "bar charts hide distributions: prefer box/strip for continuous data; raw points overlaid"
    return pt, ps


def cmd_plot(a):
    P = _prepare_plot(a)
    name, kind, groups, w_in, h_in, width_mm, ylab, xlab = P["name"], P["kind"], P["groups"], P["w_in"], P["h_in"], P["width_mm"], P["ylab"], P["xlab"]
    inputs, files, qa = P["inputs"], [], {}
    if L.have_matplotlib():
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        matplotlib.rcParams.update({"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none", "font.size": max(7, a.font),
                                    "axes.titlesize": max(8, a.font + 1), "axes.labelsize": max(7, a.font), "xtick.labelsize": max(7, a.font - 1),
                                    "ytick.labelsize": max(7, a.font - 1), "legend.fontsize": max(7, a.font - 1), "axes.spines.top": False,
                                    "axes.spines.right": False, "font.family": "DejaVu Sans", "axes.linewidth": 0.8})
        fig, ax = plt.subplots(figsize=(w_in, h_in))
        qa["drawn_elements"] = _draw_mpl(ax, a, kind, groups, ylab, xlab, qa)
        fig.tight_layout(pad=0.4)
        for ext in a.formats.split(","):
            p = out("figures", "%s.%s" % (name, ext))
            fig.savefig(p, dpi=a.dpi)  # fixed canvas: the saved size equals the declared column width
            files.append(p)
        wi, hi = fig.get_size_inches()
        qa.update(engine="matplotlib " + matplotlib.__version__, width_mm=round(wi * 25.4, 1), height_mm=round(hi * 25.4, 1), dpi=a.dpi,
                  min_font_pt=max(7, a.font - 1), palette="Okabe-Ito (colour-blind safe) + marker shape redundancy for greyscale",
                  fonts_embedded="TrueType (fonttype 42) in PDF; SVG text kept as text")
        plt.close(fig)
    else:
        p = out("figures", name + ".svg")
        _svg_plot(kind, groups, xlab, ylab, a, p)
        files.append(p)
        qa["drawn_elements"] = [{"box": "box per group (median, IQR, 1.5 x IQR whiskers) with all observations as dots", "bar": "bars = means with t-based 95% CI lines",
                                 "hist": "histogram", "scatter": "scatter of all observations, colour per group", "line": "points per group"}.get(kind, kind)]
        qa.update(engine="dakit SVG fallback (matplotlib unavailable)", width_px=640, palette="Okabe-Ito", note="vector SVG only; convert with rsvg-convert/inkscape if PNG/PDF needed")
    pt, ps = _write_plot_records(a, P, qa, files)
    qa["files"] = [os.path.relpath(f, OUT) for f in files]
    qa["caption"] = a.caption or auto_caption(kind, a, groups, qa)
    qa["caption_source"] = "user-supplied (check it against drawn_elements)" if a.caption else "generated from drawn_elements"
    L.write_json(out("figures", name + "_qa.json"), qa)
    open(out("figures", name + "_caption.md"), "w", encoding="utf-8").write(qa["caption"] + "\n")
    log_step("plot", inputs, files + [pt, ps], name=name)
    print("figure %s: %s; plotted %d points, dropped %d (missing), groups %s; check_rows=%s; size %s x %s mm" % (name, ", ".join(qa["files"]),
          P["plotted"], P["dropped"], qa["groups"], qa["check_rows"], qa.get("width_mm"), qa.get("height_mm")))
    print("drawn: " + " | ".join(qa.get("drawn_elements", [])))
    print("caption: " + qa["caption"])


def cmd_figure(a):
    """Multi-panel figure from a JSON spec: {"name", "width": single|onehalf|double, "aspect", "ncols", "panels": [plot args]}."""
    spec = L.read_json(a.spec)
    if not spec or not spec.get("panels"):
        raise SystemExit("spec needs a 'panels' list")
    if not L.have_matplotlib():
        raise SystemExit("matplotlib unavailable: draw panels separately with da.py plot (SVG fallback)")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    defaults = vars(_PLOT_PARSER.parse_args(["--kind", "box", "--data", "x", "--y", "y", "--name", "x"]))
    panels = []
    for i, pd_ in enumerate(spec["panels"]):
        d = dict(defaults)
        d.update({k.replace("-", "_"): v for k, v in pd_.items()})
        d["name"] = "%s_panel%s" % (spec.get("name", "fig"), chr(97 + i))
        d["where"] = d.get("where") if isinstance(d.get("where"), list) or d.get("where") is None else [d["where"]]
        panels.append(argparse.Namespace(**d))
    n = len(panels)
    ncols = spec.get("ncols", n if n <= 3 else 2)
    nrows = int(math.ceil(n / ncols))
    width_mm = {"single": 89, "onehalf": 120, "double": 183}.get(spec.get("width", "single"), 89)
    w_in = width_mm / 25.4
    h_in = w_in * spec.get("aspect", 0.45 * nrows if ncols > 1 else 0.75 * nrows)
    font = spec.get("font", 7)
    matplotlib.rcParams.update({"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none", "font.size": font, "axes.labelsize": font,
                                "xtick.labelsize": max(7, font - 1), "ytick.labelsize": max(7, font - 1), "legend.fontsize": max(6.5, font - 1),
                                "axes.spines.top": False, "axes.spines.right": False, "font.family": "DejaVu Sans", "axes.linewidth": 0.8})
    fig, axes = plt.subplots(nrows, ncols, figsize=(w_in, h_in), squeeze=False)
    name = safe_name(spec.get("name", "figure"))
    qa = {"panels": [], "width_mm": width_mm}
    all_inputs, extra = [], []
    for i, pa in enumerate(panels):
        ax = axes[i // ncols][i % ncols]
        P = _prepare_plot(pa)
        pq = {}
        pq["drawn_elements"] = _draw_mpl(ax, pa, pa.kind, P["groups"], P["ylab"], P["xlab"], pq)
        letter = chr(97 + i)
        ax.text(-0.22, 1.10, letter, transform=ax.transAxes, fontsize=font + 2, fontweight="bold", va="bottom")
        pt, ps = _write_plot_records(pa, P, pq, [])
        pq.update(letter=letter, data=pa.data, y=pa.y, x=pa.x, group=pa.group, kind=pa.kind, data_trace=os.path.relpath(pt, OUT), summary=os.path.relpath(ps, OUT))
        qa["panels"].append(pq)
        all_inputs += P["inputs"]
        extra += [pt, ps]
    for j in range(n, nrows * ncols):
        axes[j // ncols][j % ncols].axis("off")
    # one shared legend above the panels (group colours/markers are identical across panels)
    handles, labels = [], []
    for row_ in axes:
        for ax_ in row_:
            lg = ax_.get_legend()
            if lg is not None:
                for h_, l_ in zip(*ax_.get_legend_handles_labels()):
                    base = l_.split(" (n=")[0]
                    if base not in [x.split(" (n=")[0] for x in labels]:
                        handles.append(h_)
                        labels.append(l_)
                lg.remove()
    top = 1.0
    if handles:
        ncol_l = min(len(labels), 4)
        char_in = max(6.5, font - 1) * 0.62 / 72.0
        while ncol_l > 1:
            per_row = [labels[k:k + ncol_l] for k in range(0, len(labels), ncol_l)]
            need = max(sum((len(l_) + 5) * char_in for l_ in row) for row in per_row)
            if need <= w_in * 0.96:
                break
            ncol_l -= 1
        fig.legend(handles, labels, loc="upper center", ncol=ncol_l, frameon=False, fontsize=max(6.5, font - 1), handletextpad=0.3, columnspacing=1.0)
        top = 1.0 - 0.06 * int(math.ceil(len(labels) / ncol_l)) / max(0.4, h_in / w_in)
    fig.tight_layout(pad=0.4, w_pad=1.0, rect=(0, 0, 1, top))
    files = []
    for ext in spec.get("formats", "svg,pdf,png").split(","):
        p = out("figures", "%s.%s" % (name, ext))
        fig.savefig(p, dpi=spec.get("dpi", 600))
        files.append(p)
    wi, hi = fig.get_size_inches()
    plt.close(fig)
    qa.update(width_mm=round(wi * 25.4, 1), height_mm=round(hi * 25.4, 1), dpi=spec.get("dpi", 600), min_font_pt=max(6.5, font - 1),
              files=[os.path.relpath(f, OUT) for f in files], fonts_embedded="TrueType (fonttype 42) in PDF; SVG text kept as text",
              palette="Okabe-Ito + marker shapes", check_rows="PASS" if all(p_["check_rows"] == "PASS" for p_ in qa["panels"]) else "FAIL")
    qa["caption"] = spec.get("caption") or " ".join("(%s) %s" % (p_["letter"], auto_caption(p_["kind"], pa_, {g: [0] * c for g, c in p_["groups"].items()}, p_))
                                                     for p_, pa_ in zip(qa["panels"], panels))
    qa["caption_source"] = "user-supplied (check it against each panel's drawn_elements)" if spec.get("caption") else "generated from drawn_elements"
    L.write_json(out("figures", name + "_qa.json"), qa)
    open(out("figures", name + "_caption.md"), "w", encoding="utf-8").write(qa["caption"] + "\n")
    shutil.copyfile(a.spec, out("figures", name + "_spec.json"))
    log_step("figure", all_inputs + [a.spec], files + extra, name=name)
    print("figure %s: %s; %d panels; size %s x %s mm; check_rows=%s" % (name, ", ".join(qa["files"]), n, qa["width_mm"], qa["height_mm"], qa["check_rows"]))
    for p_ in qa["panels"]:
        print("(%s) drawn: %s" % (p_["letter"], " | ".join(p_["drawn_elements"])))
    print("caption: " + qa["caption"])


def _common_prefix(names):
    """Shared label prefix ending in '-', '_', ' ' or '.' (e.g. 'Site-'); stripped from crowded tick labels."""
    if len(names) < 2:
        return ""
    pre = os.path.commonprefix(list(names))
    k = max(pre.rfind(c) for c in "-_ .")
    return pre[:k + 1] if k >= 2 and all(len(n) > k + 1 for n in names) else ""


def _wrap_label(g, width=10):
    if len(g) <= width:
        return g
    for sep in ("-", " ", "_", "/"):
        k = g.find(sep, 2)
        if 0 < k < len(g) - 1:
            return g[:k + (1 if sep in "-/" else 0)] + "\n" + g[k + 1:]
    return g


def _draw_mpl(ax, a, kind, groups, ylab, xlab, qa):
    """Draw one panel; returns the list of drawn elements (used for truthful captions)."""
    drawn = []
    many = len(groups) > 7  # beyond the palette: one neutral colour/marker, n per group goes to the summary/caption
    COL = (lambda i: L.OKABE_ITO[0]) if many else (lambda i: L.OKABE_ITO[i % 8])
    MK = (lambda i: "o") if many else (lambda i: L.MARKERS[i % 8])
    TL = (lambda g: _wrap_label(g[len(_common_prefix(list(groups))):])) if many else (lambda g: "%s\n(n=%d)" % (_wrap_label(g[len(_common_prefix(list(groups))):]), len(groups[g])))
    names = list(groups)
    if kind in ("box", "violin", "strip"):
        data = [[p[1] for p in groups[g]] for g in names]
        if kind == "violin" and all(len(d) > 2 for d in data):
            vp = ax.violinplot(data, showmedians=True, widths=0.8)
            for gi, b in enumerate(vp["bodies"]):
                b.set_facecolor(COL(gi)); b.set_alpha(0.35)
        elif kind != "strip":
            bp = ax.boxplot(data, widths=0.55, patch_artist=True, showfliers=False, medianprops={"color": "black", "lw": 1.2})
            for gi, b in enumerate(bp["boxes"]):
                b.set_facecolor(COL(gi)); b.set_alpha(0.35)
        import random as _r
        rng = _r.Random(7)
        for gi, d in enumerate(data):
            xs = [gi + 1 + rng.uniform(-0.15, 0.15) for _ in d]
            ax.scatter(xs, d, s=6, color=COL(gi), marker=MK(gi), edgecolor="black", linewidth=0.3, alpha=0.8, zorder=3)
        ax.set_xticks(range(1, len(names) + 1))
        ax.set_xticklabels([TL(g) for g in names])
        drawn.append(("%s per group (median line, box = IQR, whiskers = 1.5 x IQR)" % ("violin" if kind == "violin" else "box")) if kind != "strip" else "strip plot")
        drawn.append("all individual observations as jittered points" + ("" if many or len(groups) < 2 else ", colour + marker shape per group"))
    elif kind == "bar":
        means = [L.describe([p[1] for p in groups[g]]) for g in names]
        err = []
        for d in means:
            if a.error == "sd":
                err.append(d.get("sd") or 0)
            elif a.error == "sem":
                err.append(d.get("sem") or 0)
            else:
                ci = d.get("mean_ci") or [d["mean"], d["mean"]]
                err.append(ci[1] - d["mean"])
        ax.bar(range(len(names)), [d["mean"] for d in means], yerr=err, capsize=3, color=[COL(i) for i in range(len(names))],
               edgecolor="black", linewidth=0.6, hatch=None, alpha=0.75)
        import random as _r
        rng = _r.Random(7)
        for gi, g in enumerate(names):
            ys = [p[1] for p in groups[g]]
            ax.scatter([gi + rng.uniform(-0.2, 0.2) for _ in ys], ys, s=6, color="black", alpha=0.5, zorder=3)
        ax.set_xticks(range(len(names)))
        ax.set_xticklabels([TL(g) for g in names])
        ax.axhline(0, color="black", lw=0.8)
        drawn.append("bars = group means; error bars = %s; dots = individual observations" % {"sd": "+-1 SD", "sem": "+-1 SEM", "ci": "t-based 95% CI of the mean"}[a.error])
    elif kind == "hist":
        allv = [p[1] for g in names for p in groups[g]]
        iqr = L.quantile(allv, .75) - L.quantile(allv, .25)
        bw = 2 * iqr / len(allv) ** (1 / 3) if iqr > 0 else (max(allv) - min(allv)) / 10 or 1
        nb = max(5, min(60, int(math.ceil((max(allv) - min(allv)) / bw)))) if a.bins is None else a.bins
        for gi, g in enumerate(names):
            ax.hist([p[1] for p in groups[g]], bins=nb, range=(min(allv), max(allv)), alpha=0.5 if len(names) > 1 else 0.8,
                    color=COL(gi), edgecolor="black", linewidth=0.4, label="%s (n=%d)" % (g, len(groups[g])), hatch=L.HATCHES[gi % 8] if len(names) > 1 else None)
        drawn.append("histogram, %d common bins%s" % (nb, ", groups overlaid with transparency + hatching" if len(names) > 1 else ""))
        qa["bins"] = nb
        if len(names) > 1:
            ax.legend(frameon=False)
        ylab, xlab = a.ylabel or "Count", a.xlabel or (a.y + (" (%s)" % a.unit if a.unit else ""))
    elif kind in ("scatter", "line"):
        for gi, g in enumerate(names):
            pts = sorted(groups[g]) if kind == "line" else groups[g]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if kind == "line":
                ax.plot(xs, ys, marker=MK(gi), ms=3, lw=1, color=COL(gi), label="%s (n=%d)" % (g if g != "all" else "observations", len(xs)))
            else:
                ax.scatter(xs, ys, s=7, marker=MK(gi), color=COL(gi), edgecolor="black", linewidth=0.25, alpha=0.75, label="%s (n=%d)" % (g if g != "all" else "observations", len(xs)))
        drawn.append(("lines with markers" if kind == "line" else "scatter of all observations") + ("" if (many or len(groups) < 2) else "; colour + marker shape per group"))
        fits = []
        if a.fit in ("pooled", "both") and kind == "scatter":
            fits.append(("pooled (all groups)", [p for g in names for p in groups[g]], "black", "--"))
        if a.fit in ("group", "both") and kind == "scatter":
            fits += [(g, groups[g], COL(gi), "-") for gi, g in enumerate(names)]
        qa["fits"] = []
        for lab, pts_, colr, ls in fits:
            xs, ys = [p[0] for p in pts_], [p[1] for p in pts_]
            if len(xs) < 3 or len(set(xs)) < 2:
                continue
            fit = L.ols([[x] for x in xs], ys, [a.x])
            b0, b1 = fit["coefficients"][0]["estimate"], fit["coefficients"][1]["estimate"]
            lo_, hi_ = min(xs), max(xs)
            ax.plot([lo_, hi_], [b0 + b1 * lo_, b0 + b1 * hi_], color=colr, lw=1.1, ls=ls,
                    label=("OLS %s, R$^2$=%.2f" % (lab, fit["r2"])) if lab.startswith("pooled") else None)
            pr = L.pearson(xs, ys)
            qa["fits"].append({"group": lab, "intercept": b0, "slope": b1, "r2": fit["r2"], "pearson_r": pr.get("r"), "n": len(xs), "line": ls})
        if qa["fits"]:
            drawn.append("OLS lines: " + "; ".join("%s (%s line, slope %.4g, r = %.3f, n = %d)" % (f_["group"], "dashed" if f_["line"] == "--" else "solid", f_["slope"], f_["pearson_r"] or float("nan"), f_["n"]) for f_ in qa["fits"]))
        if (1 < len(names) <= 7) or qa.get("fits"):
            ax.legend(loc="best", frameon=True, framealpha=0.7, edgecolor="none", markerscale=1.0, handletextpad=0.3, fontsize="small")
        if a.logx:
            ax.set_xscale("log")
    if a.logy:
        ax.set_yscale("log")
    ax.set_ylabel(ylab)
    ax.set_xlabel(xlab)
    if a.title:
        ax.set_title(a.title)
    ax.grid(axis="y", lw=0.3, alpha=0.5)
    if kind in ("box", "violin", "strip", "bar") and _common_prefix(names):
        ax.set_xlabel("%s (labels without the shared prefix '%s')" % (xlab, _common_prefix(names)) if xlab else "prefix '%s' omitted" % _common_prefix(names))
        drawn.append("category labels shown without their shared prefix '%s'" % _common_prefix(names))
    if kind in ("box", "violin", "strip", "bar"):
        labs = [t.get_text() for t in ax.get_xticklabels()]
        if labs and sum(len(l_.split("\n")[0]) + 1 for l_ in labs) * 0.6 * 7 / 72.0 > ax.get_position().width * ax.figure.get_size_inches()[0] * 0.9:
            ax.tick_params(axis="x", labelrotation=90)
    if many:
        drawn.append("%d categories: one neutral colour, n per category in the summary table/caption instead of tick labels" % len(groups))
    if a.logy:
        drawn.append("log-scaled y axis")
    if a.logx and kind in ("scatter", "line"):
        drawn.append("log-scaled x axis")
    return drawn


def auto_caption(kind, a, groups, qa):
    ns = ", ".join("%s n=%d" % (g, len(v)) for g, v in groups.items())
    unit = " (%s)" % a.unit if a.unit else ""
    what = {"box": "%s%s by %s" % (a.y, unit, a.group or "group"), "violin": "%s%s by %s" % (a.y, unit, a.group or "group"),
            "strip": "%s%s by %s" % (a.y, unit, a.group or "group"), "bar": "Mean %s%s by %s" % (a.y, unit, a.group or "group"),
            "hist": "Distribution of %s%s" % (a.y, unit)}.get(kind, "%s%s versus %s" % (a.y, unit, a.x))
    drawn = "; ".join(qa.get("drawn_elements") or [])
    return "%s. Shown: %s. Sample sizes: %s; %d rows without a value were not plotted. Source: %s." % (
        what, drawn or kind, ns, qa.get("rows_dropped_missing", 0), os.path.basename(a.data.split("::")[0]) + (" (SQL query)" if "::" in a.data else ""))


def _svg_plot(kind, groups, xlab, ylab, a, path):
    S = L.SVG(640, 420)
    left, right, top, bottom = 70, 620, 30, 350
    names = list(groups)
    allv = [p[1] for g in names for p in groups[g]]
    if kind in ("scatter", "line"):
        allx = [p[0] for g in names for p in groups[g]]
    lo, hi = (min(allv), max(allv)) if allv else (0, 1)
    if kind == "bar":
        lo = min(0, lo)
    if kind == "hist":
        nb = a.bins or 15
        w = (hi - lo) / nb or 1
        counts = [0] * nb
        for v in allv:
            counts[min(nb - 1, int((v - lo) / w))] += 1
        ylo, yhi = 0, max(counts)
    else:
        ylo, yhi = lo, hi
    ticks = L.nice_ticks(ylo, yhi)
    ylo, yhi = min(ticks[0], ylo), max(ticks[-1], yhi)
    Y = lambda v: bottom - (v - ylo) / ((yhi - ylo) or 1) * (bottom - top)  # noqa: E731
    S.line(left, top, left, bottom); S.line(left, bottom, right, bottom)
    for t in ticks:
        S.line(left - 4, Y(t), left, Y(t)); S.text(left - 6, Y(t) + 4, L.fmt(float(t)), 10, "end")
        S.line(left, Y(t), right, Y(t), "#ddd", 0.5)
    S.text(18, (top + bottom) / 2, ylab, 12, "middle", -90)
    S.text((left + right) / 2, 400, xlab, 12)
    if kind == "hist":
        bwpx = (right - left) / nb
        for i, c in enumerate(counts):
            S.rect(left + i * bwpx, Y(c), bwpx - 1, bottom - Y(c), L.OKABE_ITO[0], "#000", 0.5)
        S.text(left, bottom + 16, L.fmt(lo), 10); S.text(right, bottom + 16, L.fmt(hi), 10)
    elif kind in ("scatter", "line"):
        xt = L.nice_ticks(min(allx), max(allx))
        xlo, xhi = xt[0], xt[-1]
        X = lambda v: left + (v - xlo) / ((xhi - xlo) or 1) * (right - left)  # noqa: E731
        for t in xt:
            S.line(X(t), bottom, X(t), bottom + 4); S.text(X(t), bottom + 16, L.fmt(float(t)), 10)
        for gi, g in enumerate(names):
            for p in groups[g]:
                S.circle(X(p[0]), Y(p[1]), 3, L.OKABE_ITO[gi % 8], "#000", 0.8)
            S.text(right - 5, top + 14 * (gi + 1), "%s (n=%d)" % (g, len(groups[g])), 10, "end")
    else:
        step = (right - left) / max(1, len(names))
        for gi, g in enumerate(names):
            ys = sorted(p[1] for p in groups[g])
            cx = left + step * (gi + 0.5)
            col = L.OKABE_ITO[gi % 8]
            if kind == "bar":
                d = L.describe(ys)
                S.rect(cx - step * 0.3, Y(d["mean"]), step * 0.6, Y(0) - Y(d["mean"]), col, "#000", 0.6)
                ci = d.get("mean_ci") or [d["mean"], d["mean"]]
                S.line(cx, Y(ci[0]), cx, Y(ci[1]), "#000", 1.2)
            else:
                q1, med, q3 = L.quantile(ys, .25), L.quantile(ys, .5), L.quantile(ys, .75)
                iqr = q3 - q1
                wlo = min(v for v in ys if v >= q1 - 1.5 * iqr); whi = max(v for v in ys if v <= q3 + 1.5 * iqr)
                S.rect(cx - step * 0.25, Y(q3), step * 0.5, Y(q1) - Y(q3), col, "#000", 0.8)
                S.line(cx - step * 0.25, Y(med), cx + step * 0.25, Y(med), "#000", 2)
                S.line(cx, Y(q3), cx, Y(whi)); S.line(cx, Y(q1), cx, Y(wlo))
            for k, v in enumerate(ys):
                S.circle(cx + ((k * 37) % 21 - 10) * step * 0.012, Y(v), 2, "#000", "none", 0.5)
            S.text(cx, bottom + 16, "%s (n=%d)" % (g, len(ys)), 10)
    if a.title:
        S.text((left + right) / 2, 18, a.title, 13, weight="bold")
    S.save(path)

# ----------------------------------------------------------------------------------------------
# logged execution
# ----------------------------------------------------------------------------------------------

def cmd_run(a):
    cmdv = a.command
    if cmdv and cmdv[0] == "--":
        cmdv = cmdv[1:]
    if not cmdv:
        raise SystemExit("usage: da.py run --name N -- python3 script.py args")
    name = safe_name(a.name)
    t0 = time.time()
    try:
        p = subprocess.run(cmdv, capture_output=True, text=True, timeout=a.timeout, cwd=a.cwd or None)
        code, so, se = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        code, so, se = "timeout", (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), "TIMEOUT after %ss" % a.timeout
    except FileNotFoundError as e:
        code, so, se = 127, "", str(e)
    dt = time.time() - t0
    lo = out("logs", "%s.stdout.txt" % name)
    le = out("logs", "%s.stderr.txt" % name)
    open(lo, "w", encoding="utf-8").write(so or "")
    open(le, "w", encoding="utf-8").write(se or "")
    scripts = [c for c in cmdv if os.path.isfile(c) and c.endswith((".py", ".sh", ".R", ".sql"))]
    # keep a copy of the executed code next to the logs
    for s_ in scripts:
        dst = out("code", os.path.basename(s_))
        if os.path.abspath(s_) != os.path.abspath(dst):
            shutil.copyfile(s_, dst)
    rec = {"name": name, "command": " ".join(shlex.quote(c) for c in cmdv), "exit_code": code, "seconds": round(dt, 3),
           "stdout": os.path.relpath(lo, OUT), "stderr": os.path.relpath(le, OUT),
           "scripts": [{"path": s_, "sha256_16": L.sha256_file(s_)} for s_ in scripts]}
    L.append_log(out("logs", "executions.jsonl"), rec)
    log_step("run", scripts, [lo, le], name=name, exit_code=code, wrapped=rec["command"])
    print("run %s: exit=%s in %.2fs (logs/%s.stdout.txt, .stderr.txt)" % (name, code, dt, name))
    tail = (so or "")[-2500:]
    if tail:
        print("--- stdout (tail) ---\n" + tail)
    if se:
        print("--- stderr (tail) ---\n" + se[-1200:])
    if code != 0:
        print("FAILED: keep this failure in the record (do not delete logs); diagnose from stderr, fix, rerun with a new --name.")
        sys.exit(1)

# ----------------------------------------------------------------------------------------------
# number-consistency check and finalize
# ----------------------------------------------------------------------------------------------
NUM_TOKEN = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?(?![\w.])")


def _harvest_numbers(obj, acc):
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        if obj == obj:
            acc.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _harvest_numbers(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            _harvest_numbers(v, acc)


def source_numbers():
    acc = []
    # numbers stated in the case instruction and the text materials are legitimate sources too
    for root, _, fs in os.walk(INPUT):
        for f in fs:
            p = os.path.join(root, f)
            if f.endswith((".json", ".md", ".txt", ".yaml", ".yml", ".names")) and os.path.getsize(p) < 2e6:
                try:
                    txt = open(p, encoding="utf-8", errors="replace").read()
                except OSError:
                    continue
                for m in NUM_TOKEN.finditer(txt):
                    try:
                        acc.append(float(m.group(0).rstrip("%")))
                    except ValueError:
                        pass
    acc += [0.05, 0.01, 0.001, 0.1, 0.95, 0.99, 0.9, 1.5, 3.0, 3.5, 95.0, 99.0, 90.0, 300.0, 600.0, 89.0, 183.0, 20261119.0]  # conventions
    for sub in ("stats", "queries", "tables", "figures", "profile", "evidence", "logs"):
        d = os.path.join(OUT, sub)
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            p = os.path.join(d, f)
            if f.endswith(".json") and f != "number_check.json":
                _harvest_numbers(L.read_json(p, {}), acc)
            elif f.endswith(".csv") and os.path.getsize(p) < 3e6 and "raw_snapshot" not in f:
                for r in csv.reader(open(p, encoding="utf-8", errors="replace")):
                    for c in r:
                        x, k, _ = L.parse_num(c)
                        if x is not None:
                            acc.append(x)
    return acc


def check_numbers(text, srcs):
    srcs_sorted = sorted(set(srcs))
    import bisect
    unmatched, checked = [], 0
    skip_spans = [m.span() for m in re.finditer(r"(?m)^#+ [^\n]*$|(?i:section|step|fig\.?|figure|table|panel) \d+(\.\d+)*|10\.\d{4,9}/\S+|sha256\S*\s*[0-9a-f]{8,}|[0-9a-f]{12,}|\d{4}-\d{2}-\d{2}(T[\d:]+Z?)?", text)]
    for m in NUM_TOKEN.finditer(text):
        if any(a_ <= m.start() < b_ for a_, b_ in skip_spans):
            continue
        tok = m.group(0)
        pct = tok.endswith("%")
        t = tok.rstrip("%")
        try:
            v = float(t)
        except ValueError:
            continue
        dec = len(t.split(".")[1]) if "." in t and "e" not in t.lower() else 0
        if dec == 0 and abs(v) <= 12:
            continue  # small integers: counts of steps, list numbering
        if dec == 0 and 1900 <= v <= 2100:
            continue  # years
        checked += 1
        tol = 0.5 * 10 ** (-dec) * (1 + 1e-9) if dec else 0.5
        cands = [v, -v] + ([v / 100] if pct else []) + ([v * 100] if False else [])
        ok = False
        for c in cands:
            tl = tol / 100 if (pct and c == v / 100) else tol
            i = bisect.bisect_left(srcs_sorted, c - tl)
            if i < len(srcs_sorted) and srcs_sorted[i] <= c + tl:
                ok = True
                break
        if not ok:
            ctx = text[max(0, m.start() - 40): m.end() + 20].replace("\n", " ")
            unmatched.append({"token": tok, "context": ctx})
    return checked, unmatched


def cmd_check(a):
    srcs = source_numbers()
    res = {}
    for f in a.files:
        if not os.path.exists(f):
            continue
        txt = open(f, encoding="utf-8", errors="replace").read()
        n, um = check_numbers(txt, srcs)
        res[f] = {"numbers_checked": n, "unmatched": um}
        print("%s: %d numbers checked, %d without a source value in stats/queries/tables/figures" % (f, n, len(um)))
        for u in um[:15]:
            print("   %s  ...%s..." % (u["token"], u["context"]))
    L.write_json(out("evidence", "number_check.json"), res)


# ----------------------------------------------------------------------------------------------
# provisional result.json (safety net for a run that is cut off before finalize)
# ----------------------------------------------------------------------------------------------
PROV_MARK = "PROVISIONAL: filled by the kit from the outputs that exist; not a reviewed answer"
_PROV_KEYS = [  # (word starts / CJK substrings looked up in the contract key, then in its description) -> kind of output
    (("exception", "anomal", "abnormal", "issue", "error", "limit", "uncertain", "manual", "warning",
      "异常", "错误", "问题", "不确定", "人工", "限制", "局限"), "issues"),
    (("field", "column", "dictionary", "codebook", "schema", "字段"), "fields"),
    (("quer", "sql", "查询"), "queries"),
    (("valid", "verif", "check", "reconcil", "recomput", "qa", "quality", "核对", "核验", "校验", "验证", "复算", "质量"), "checks"),
    (("clean", "清洗", "清理"), "cleaning"),
    (("figure", "plot", "chart", "图"), "figures"),
    (("interpret", "conclusion", "discussion", "解读", "解释", "结论"), "interpretation"),
    (("report", "报告"), "report"),
    (("code", "script", "log", "execut", "reproduc", "rerun", "logs", "environment", "代码", "日志", "执行", "复现", "复跑", "环境"), "execution"),
    (("answer", "result", "statistic", "descript", "inferen", "analys", "finding", "答案", "结果", "统计", "分析"), "results"),
]


class _ResultLock:
    """Short lock around result.json writes, so a provisional refresh can never land after the final result."""

    def __init__(self, wait):
        self.wait, self.f, self.ok = wait, None, True

    def __enter__(self):
        try:
            import fcntl
            os.makedirs(WORK, exist_ok=True)
            self.f = open(os.path.join(WORK, ".dakit_lock"), "w")
            fcntl.flock(self.f, fcntl.LOCK_EX | (0 if self.wait else fcntl.LOCK_NB))
        except ImportError:
            pass
        except OSError:
            self.ok = self.wait
        return self.ok

    def __exit__(self, *exc):
        if self.f:
            self.f.close()


def _prov_kind(key, desc):
    for txt in (str(key).lower(), str(desc).lower()):
        words = [w for w in re.split(r"[^a-z0-9]+", txt) if w]
        for kws, kind in _PROV_KEYS:
            for k in kws:
                if any(w == k or (len(k) > 3 and w.startswith(k)) for w in words) if k.isascii() else (k in txt):
                    return kind
    return "results"


def _prov_text(p, cap=1500):
    try:
        t = open(p, encoding="utf-8", errors="replace").read().strip()
    except OSError:
        return None
    return t if len(t) <= cap else t[:cap] + " ...[cut; full text in the file]"


def _prov_outputs():
    """What the steps of this run have really left on disk, grouped by kind (read back from the files and the step log)."""
    def ls(sub, *ends):
        d = os.path.join(OUT, sub)
        return sorted(f for f in os.listdir(d) if f.endswith(ends)) if os.path.isdir(d) else []

    def jl(p):
        rec = []
        if os.path.exists(p):
            for line in open(p, encoding="utf-8", errors="replace"):
                try:
                    rec.append(json.loads(line))
                except ValueError:
                    pass
        return rec
    steps, execs = jl(LOG()), jl(os.path.join(OUT, "logs", "executions.jsonl"))
    o = {"steps": steps, "execs": execs}
    stats = []
    for f in ls("stats", ".md"):
        stats.append({"file": "stats/" + f, "text": _prov_text(os.path.join(OUT, "stats", f))})
    for f in ls("stats", ".json"):
        if not os.path.exists(os.path.join(OUT, "stats", f[:-5] + ".md")):
            stats.append({"file": "stats/" + f, "text": _prov_text(os.path.join(OUT, "stats", f), 800)})
    queries = []
    for f in ls("queries", ".json"):
        q = L.read_json(os.path.join(OUT, "queries", f), {}) or {}
        if f.startswith("schema_"):
            continue
        if f.endswith(".error.json"):
            queries.append({"file": "queries/" + f, "status": "FAILED", "sql": q.get("sql"), "error": q.get("error")})
            continue
        item = {k: q.get(k) for k in ("purpose", "sql", "row_count", "row_check") if q.get(k) is not None}
        item["file"] = q.get("csv")
        try:
            with open(os.path.join(OUT, str(q.get("csv"))), encoding="utf-8", errors="replace", newline="") as fh:
                item["first_rows"] = [r for _, r in zip(range(6), csv.reader(fh))]
        except (OSError, csv.Error):
            pass
        queries.append(item)
    figs = []
    for f in ls("figures", "_qa.json"):
        q = L.read_json(os.path.join(OUT, "figures", f), {}) or {}
        figs.append({"files": q.get("files"), "caption": q.get("caption"), "check_rows": q.get("check_rows")})
    fields = [{"file": "queries/" + f, "text": _prov_text(os.path.join(OUT, "queries", f))} for f in ls("queries", ".md") if f.startswith("schema_")]
    profiles = [{"file": "profile/" + f, "text": _prov_text(os.path.join(OUT, "profile", f))} for f in ls("profile", ".md")]
    recon = []
    for f in ls("evidence", ".json"):
        q = L.read_json(os.path.join(OUT, "evidence", f), {})
        if isinstance(q, dict) and "verdict" in q and "rows_a" in q:
            recon.append({"file": "evidence/" + f, "verdict": q["verdict"], "rows_a": q["rows_a"], "rows_b": q.get("rows_b")})
    clean = []
    for f in ls("tables", "_quality_report.json"):
        q = L.read_json(os.path.join(OUT, "tables", f), {}) or {}
        clean.append({"file": "tables/" + f[:-5] + ".md", "self_check": q.get("self_check_status"), "text": _prov_text(os.path.join(OUT, "tables", f[:-5] + ".md"))})
    runs = [{k: e.get(k) for k in ("name", "command", "exit_code", "seconds", "stdout", "stderr")} for e in execs]
    failed = [{"step": s_.get("cmd"), "name": s_.get("name"), "error": s_.get("error")} for s_ in steps if s_.get("status") == "error"]
    failed += [{"step": "run", "name": e.get("name"), "exit_code": e.get("exit_code"), "stderr": e.get("stderr")} for e in execs if e.get("exit_code") != 0]
    rep = os.path.join(OUT, "report.md")
    o.update(results={"statistics": stats, "queries": [{k: v for k, v in q.items() if k != "sql"} for q in queries], "figures": figs},
             queries=queries, figures=figs, fields={"schema": fields, "profiles": profiles}, cleaning={"cleaning_steps": clean, "profiles": profiles} if clean or profiles else None,
             checks={"reconciliation": recon, "query_row_checks": [{"file": q.get("file"), "row_check": q["row_check"]} for q in queries if "row_check" in q],
                     "cleaning_self_checks": [{"file": c["file"], "self_check": c["self_check"]} for c in clean],
                     "validation_files": ["stats/" + f for f in ls("stats", ".json") if re.match(r"(valid|recomput|verif)", f)]},
             execution={"steps": [{"cmd": s_.get("cmd"), "name": s_.get("name"), "status": s_.get("status", "ok")} for s_ in steps], "executions": runs, "code_files": ["code/" + f for f in ls("code", ".py", ".sh", ".R", ".sql")],
                        "step_log": "logs/run_log.jsonl", "input_hashes_and_versions": "evidence/input_manifest.json"},
             issues={"failed_sql_and_run_steps": failed, "profiles": profiles},
             report={"file": "report.md", "draft_text": _prov_text(rep, 3000)} if os.path.exists(rep) else None)
    o["interpretation"] = {"draft_report": o["report"], "computed_so_far": stats} if o["report"] else \
        ({"note": "no interpretation written yet; the computed statistics are listed", "computed_so_far": stats} if stats else None)
    if not o["report"] and not _prov_empty(o["results"]):
        o["report"] = {"note": "report.md not written yet; the computed outputs are listed", "computed_so_far": o["results"]}
    return o


def _prov_empty(x):
    return not any(not _prov_empty(v) for v in (x.values() if isinstance(x, dict) else x)) if isinstance(x, (dict, list)) else x in (None, "")


def _prov_shrink(x, cap):
    """Keep one field readable: shorten long texts and lists until it fits."""
    for txt, n in ((1500, 40), (900, 25), (500, 15), (250, 8)):
        def cut(v):
            if isinstance(v, str):
                return v if len(v) <= txt * 2 else v[:txt] + " ...[cut; see file]"
            if isinstance(v, list):
                return [cut(i) for i in v[:n]] + (["... %d more" % (len(v) - n)] if len(v) > n else [])
            return {k: cut(i) for k, i in v.items()} if isinstance(v, dict) else v
        y = cut(x)
        if len(json.dumps(L.clean_json(y), ensure_ascii=False)) <= cap:
            return y
    return y


def provisional_fields(contract):
    """{contract key: marked provisional object}; only keys whose kind of output exists get content."""
    o = _prov_outputs()
    res = {}
    for k in contract:
        if k == "case_id":
            continue
        kind = _prov_kind(k, contract.get(k) if isinstance(contract, dict) else "")
        body = o.get(kind)
        if _prov_empty(body) or (kind == "issues" and _prov_empty(body["failed_sql_and_run_steps"]) and _prov_empty(body["profiles"])):
            body = None
        res[k] = {"status": PROV_MARK, "content": _prov_shrink(L.clean_json(body), 9000) if body is not None else "nothing of this kind has been produced yet"}
    return res, o


def refresh_provisional(answer=None, step=None, ok=True):
    """Rewrite a not-yet-final result.json: fields the agent has already answered, marked provisional content for the
    rest. Never touches a finalized result.json or one that was edited by hand, and never writes answer.json."""
    try:
        case = L.read_json(os.path.join(INPUT, "case.json"), {}) or {}
        contract = case.get("output_contract") or {}
        res_path, stamp = os.path.join(OUT, "result.json"), os.path.join(WORK, ".dakit_prov")
        if not contract or not os.path.exists(res_path):
            return

        def ours():
            cur = L.read_json(res_path, None)
            rs = cur.get("run_status") if isinstance(cur, dict) else None
            if not isinstance(rs, dict) or rs.get("finalized_utc"):
                return False
            if rs.get("status") == "started":
                return all(str(cur.get(k)).startswith("PENDING") for k in contract if k != "case_id")
            return os.path.exists(stamp) and open(stamp).read() == L.sha256_file(res_path)
        if not ours():
            return
        ans = L.read_json(answer or os.path.join(WORK, "answer.json"), {})
        ans = ans if isinstance(ans, dict) else {}
        prov, o = provisional_fields(contract)
        res, pending = {"case_id": case.get("case_id")}, []
        if ans.get("summary") and "summary" not in contract:
            res["summary"] = ans["summary"]
        for k in prov:
            v = ans.get(k)
            if v is None or (isinstance(v, str) and v.startswith("PENDING")):
                pending.append(k)
                v = prov[k]
            res[k] = v
        res["run_status"] = {"status": "provisional", "note": "saved after a kit step, before finalize: the run was still in progress; fields listed in "
                             "provisional_fields are kit output only, not a written answer", "provisional_fields": pending, "kit": L.KIT_VERSION,
                             "last_step": {"cmd": step, "completed": bool(ok)}, "steps_logged": len(o["steps"]),
                             "failed_executions": [e.get("name") for e in o["execs"] if e.get("exit_code") != 0],
                             "saved_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        tmp = "%s.prov%d.tmp" % (res_path, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(L.clean_json(res), f, ensure_ascii=False, indent=1)
        sha = L.sha256_file(tmp)
        with _ResultLock(wait=False) as got:
            if got and ours():
                open(stamp, "w").write(sha)
                os.replace(tmp, res_path)
        if os.path.exists(tmp):
            os.remove(tmp)
    except Exception:  # the safety net must never break a step
        pass


def cmd_finalize(a):
    case = L.read_json(os.path.join(INPUT, "case.json"), {}) or {}
    contract = case.get("output_contract") or {}
    ans = L.read_json(a.answer, None)
    refresh_provisional(a.answer, "finalize", False)  # if finalize fails below, the answered fields are already saved
    if ans is None:
        raise SystemExit("answer file %s missing or not valid JSON (fix it: python3 -m json.tool %s)" % (a.answer, a.answer))
    result = {"case_id": case.get("case_id", ans.get("case_id"))}
    if ans.get("summary") and "summary" not in contract:
        result["summary"] = ans["summary"]  # reviewer-facing digest first
    missing, provisional = [], []
    for k in contract:
        if k == "case_id":
            continue
        v = ans.get(k)
        if v is None or (isinstance(v, str) and v.startswith("PENDING")):
            missing.append(k)
            v = "NOT PRODUCED: this field was not completed in this run (see run_status)"
        result[k] = v
    if missing:  # unanswered fields: point at the outputs that exist, marked as such (status stays partial)
        try:
            prov = provisional_fields(contract)[0]
            provisional = [k for k in missing if isinstance(prov[k]["content"], (dict, list))]
            result.update({k: prov[k] for k in provisional})
        except Exception:
            provisional = []
    for k, v in ans.items():
        if k not in result:
            result[k] = v
    # artifacts manifest
    arts = []
    for root, _, fs in os.walk(OUT):
        for f in sorted(fs):
            p = os.path.join(root, f)
            if f == "result.json" or f.endswith(".tmp"):
                continue
            arts.append({"path": os.path.relpath(p, OUT), "bytes": os.path.getsize(p), "sha256_16": L.sha256_file(p)})
    L.write_json(out("evidence", "artifact_manifest.json"), arts)
    # rerun script from the step log
    steps = []
    if os.path.exists(LOG()):
        for line in open(LOG(), encoding="utf-8"):
            try:
                steps.append(json.loads(line))
            except ValueError:
                pass
    kit_dir = out("code", "dakit", "da.py")
    for f_ in ("da.py", "dalib.py"):
        shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), f_), out("code", "dakit", f_))
    for root_, _, fs_ in os.walk(WORK):  # rules / answer / helper files the steps used
        for f_ in fs_:
            if f_.endswith((".json", ".py", ".sql", ".csv", ".md")) and not f_.startswith(".") and os.path.getsize(os.path.join(root_, f_)) < 2e6:
                shutil.copyfile(os.path.join(root_, f_), out("code", "work", f_))
    sh = ["#!/bin/sh", "# Replays the final successful version of every logged kit step (generated by da.py finalize).",
          "# Uses the kit copy in code/dakit/ and restores the helper files from code/work/ to $DA_WORK first.",
          "HERE=\"$(cd \"$(dirname \"$0\")\" && pwd)\"", "export DA_OUT=\"${DA_OUT:-/app/output}\" DA_WORK=\"${DA_WORK:-/app/work}\"",
          "mkdir -p \"$DA_WORK\" && cp \"$HERE\"/code/work/* \"$DA_WORK\"/ 2>/dev/null", "KIT=\"$HERE/code/dakit/da.py\""]
    last = {}
    for k_, s_ in enumerate(steps):
        last[(s_["cmd"], s_.get("name"))] = k_
    steps = [s_ for k_, s_ in enumerate(steps) if last[(s_["cmd"], s_.get("name"))] == k_]
    for s_ in steps:
        if s_["cmd"] in ("finalize", "check"):
            continue
        if s_.get("status") == "error" or (s_["cmd"] == "run" and s_.get("exit_code") not in (0, None)):
            sh.append("# skipped (failed in the original run, kept in logs): " + s_["cmd"] + " " + str(s_.get("name", "")))
            continue
        if s_["cmd"] == "run":
            sh.append(s_.get("wrapped", ""))
        else:
            sh.append("python3 \"$KIT\" " + " ".join(shlex.quote(x) for x in s_["argv"][2:]))
    open(out("rerun.sh"), "w", encoding="utf-8").write("\n".join(sh) + "\n")
    # number check over the report(s) and the answer itself
    srcs = source_numbers()
    nc = {}
    for f in [os.path.join(OUT, x) for x in a.reports] + [a.answer]:
        if os.path.exists(f):
            n, um = check_numbers(open(f, encoding="utf-8", errors="replace").read(), srcs)
            nc[os.path.relpath(f, OUT) if f.startswith(OUT) else f] = {"checked": n, "unmatched": len(um), "examples": um[:8]}
    L.write_json(out("evidence", "number_check.json"), nc)
    execs = []
    if os.path.exists(os.path.join(OUT, "logs", "executions.jsonl")):
        execs = [json.loads(l) for l in open(os.path.join(OUT, "logs", "executions.jsonl"), encoding="utf-8") if l.strip()]
    status = ("partial" if missing and a.status == "complete" else a.status) or ("complete" if not missing else "partial")
    result["run_status"] = {"status": status, "missing_contract_fields": missing, "kit": L.KIT_VERSION, "env": L.env_versions(),
                            "steps_logged": len(steps), "executions": [{"name": e["name"], "exit_code": e["exit_code"]} for e in execs],
                            "failed_executions": [e["name"] for e in execs if e["exit_code"] != 0],
                            "number_consistency": nc, "number_check_file": "evidence/number_check.json", "rerun": "rerun.sh", "artifact_manifest": "evidence/artifact_manifest.json",
                            "finalized_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if provisional:
        result["run_status"]["provisional_fields"] = provisional
    s = json.dumps(L.clean_json(result), ensure_ascii=False)
    if len(s) > 90000:
        result["run_status"]["note"] = "result.json trimmed: long fields are in the referenced files"
        for k in list(result):
            if k not in ("case_id", "run_status") and len(json.dumps(L.clean_json(result[k]), ensure_ascii=False)) > 20000:
                p = out("evidence", "field_%s.json" % safe_name(k))
                L.write_json(p, result[k])
                result[k] = {"stored_in": os.path.relpath(p, OUT), "summary": str(result[k])[:1500]}
    with _ResultLock(wait=True):
        L.write_json(out("result.json"), result)
    log_step("finalize", [a.answer], [out("result.json")])
    print("result.json written: %d contract fields, missing %s, status %s, %d artifacts, %d logged steps" % (len(contract), missing or "none", status, len(arts), len(steps)))
    for f, v in nc.items():
        print("number check %s: %d checked, %d unmatched" % (f, v["checked"], v["unmatched"]))
        for u in v["examples"][:6]:
            print("   unmatched %s ...%s..." % (u["token"], u["context"]))
    if any(v["unmatched"] for v in nc.values()):
        print("Fix unmatched numbers (typo, rounding, or a value computed outside the kit: save it under stats/ first), then finalize again.")


_PLOT_PARSER = None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("start", help="inventory /input, profile tables and DBs, write contract-complete result.json skeleton")
    p.set_defaults(f=cmd_start)
    p = sp.add_parser("profile", help="column profile of a table/query (missing tokens, outliers, duplicates, units)")
    p.add_argument("data"); p.add_argument("--name"); p.add_argument("--where", action="append")
    p.add_argument("--text-cols",help="column names whose identifiers or category codes remain text")
    p.set_defaults(f=cmd_profile)
    p = sp.add_parser("schema", help="SQLite schema, row counts, storage classes, FKs (read-only)")
    p.add_argument("db"); p.set_defaults(f=cmd_schema)
    p = sp.add_parser("sql", help="run one read-only query; saves .sql/.csv/.json with row count")
    p.add_argument("db"); p.add_argument("sql", nargs="?", default=""); p.add_argument("--sql-file"); p.add_argument("--name", required=True)
    p.add_argument("--purpose", default=""); p.add_argument("--expect-rows", type=int); p.add_argument("--show", type=int, default=15)
    p.set_defaults(f=cmd_sql)
    for nm, fn, hlp in (("compare", cmd_compare, "group comparison: descriptives, assumptions, test choice, effect size + CI, post hoc"),):
        p = sp.add_parser(nm, help=hlp)
        p.add_argument("--data", required=True); p.add_argument("--value", required=True); p.add_argument("--group")
        p.add_argument("--where", action="append"); p.add_argument("--dedup", choices=["none", "exact", "normalized"], default="none")
        p.add_argument("--sensitivity", action="store_true", help="also rerun with exact duplicates removed")
        p.add_argument("--order"); p.add_argument("--alpha", type=float, default=0.05); p.add_argument("--conf", type=float, default=0.95)
        p.add_argument("--name", required=True); p.set_defaults(f=fn)
    p = sp.add_parser("paired", help="paired / repeated-measures comparison of two conditions (long format: id, condition, value)")
    p.add_argument("--data", required=True); p.add_argument("--id", required=True); p.add_argument("--cond", required=True)
    p.add_argument("--a", required=True); p.add_argument("--b", required=True); p.add_argument("--value", required=True)
    p.add_argument("--where", action="append"); p.add_argument("--conf", type=float, default=0.95); p.add_argument("--name", required=True)
    p.set_defaults(f=cmd_paired)
    p = sp.add_parser("corr", help="pairwise Pearson+Spearman with CIs and Holm")
    p.add_argument("--data", required=True); p.add_argument("--cols"); p.add_argument("--method", choices=["pearson", "spearman"], default="spearman")
    p.add_argument("--where", action="append"); p.add_argument("--dedup", default="none"); p.add_argument("--conf", type=float, default=0.95)
    p.add_argument("--name", required=True); p.set_defaults(f=cmd_corr)
    p = sp.add_parser("regress", help="OLS with coefficient CIs and residual checks")
    p.add_argument("--data", required=True); p.add_argument("--y", required=True); p.add_argument("--x", required=True)
    p.add_argument("--where", action="append"); p.add_argument("--dedup", default="none"); p.add_argument("--log-y", action="store_true")
    p.add_argument("--conf", type=float, default=0.95); p.add_argument("--name", required=True); p.set_defaults(f=cmd_regress)
    p = sp.add_parser("reconcile", help="do two sources (CSV vs SQLite, raw vs cleaned) hold the same rows? multiset compare")
    p.add_argument("a"); p.add_argument("b"); p.add_argument("--map"); p.add_argument("--by-position", action="store_true")
    p.add_argument("--units",help="JSON with one unit_to and unit_map per mapped field, optional a_unit/b_unit or a_unit_column/b_unit_column")
    p.add_argument("--write-common",action="store_true",help="export matching rows from the first table with multiset multiplicity")
    p.add_argument("--text-cols", help="comma-separated first-table identifiers to preserve verbatim")
    p.add_argument("--exact-numeric", action="store_true", help="compare finite decimal measurements without rounding")
    p.add_argument("--ndigits", type=int, default=6); p.add_argument("--name", required=True); p.set_defaults(f=cmd_reconcile)
    p = sp.add_parser("crosstab", help="contingency table, chi-square, Cramer V (Fisher for 2x2)")
    p.add_argument("--data", required=True); p.add_argument("--row", required=True); p.add_argument("--col", required=True)
    p.add_argument("--where", action="append"); p.add_argument("--name", required=True); p.set_defaults(f=cmd_crosstab)
    p = sp.add_parser("clean", help="rule-driven cleaning: raw snapshot, cleaned table, cell change log, issues, quality report + self-check")
    p.add_argument("--rules", required=True); p.add_argument("--data"); p.add_argument("--name"); p.set_defaults(f=cmd_clean)
    p = sp.add_parser("plot", help="publication figure (SVG/PDF/PNG) + per-point data trace + caption + QA")
    p.add_argument("--kind", required=True, choices=["box", "violin", "strip", "bar", "hist", "scatter", "line"])
    p.add_argument("--data", required=True); p.add_argument("--y", required=True); p.add_argument("--x"); p.add_argument("--group")
    p.add_argument("--where", action="append"); p.add_argument("--dedup", default="none"); p.add_argument("--order")
    p.add_argument("--unit"); p.add_argument("--ylabel"); p.add_argument("--xlabel"); p.add_argument("--title"); p.add_argument("--caption")
    p.add_argument("--error", choices=["ci", "sd", "sem"], default="ci"); p.add_argument("--fit", nargs="?", const="pooled", default="none", choices=["none", "pooled", "group", "both"])
    p.add_argument("--logy", action="store_true"); p.add_argument("--logx", action="store_true"); p.add_argument("--bins", type=int)
    p.add_argument("--width", choices=["single", "onehalf", "double"], default="single"); p.add_argument("--aspect", type=float, default=0.75)
    p.add_argument("--font", type=float, default=8); p.add_argument("--dpi", type=int, default=600)
    p.add_argument("--formats", default="svg,pdf,png"); p.add_argument("--name", required=True); p.set_defaults(f=cmd_plot)
    global _PLOT_PARSER
    _PLOT_PARSER = p
    p = sp.add_parser("figure", help="multi-panel figure (a, b, ...) from a JSON spec; each panel takes the plot options")
    p.add_argument("--spec", required=True); p.set_defaults(f=cmd_figure)
    p = sp.add_parser("run", help="run a command with logged argv, exit code, stdout/stderr, script hash")
    p.add_argument("--name", required=True); p.add_argument("--timeout", type=int, default=50); p.add_argument("--cwd")
    p.add_argument("command", nargs=argparse.REMAINDER); p.set_defaults(f=cmd_run)
    p = sp.add_parser("check", help="check that every number in a report exists in the kit's result files")
    p.add_argument("files", nargs="+"); p.set_defaults(f=cmd_check)
    p = sp.add_parser("finalize", help="write result.json (contract keys from answer.json) + manifest + rerun.sh + number check")
    p.add_argument("--answer", default=os.path.join(WORK, "answer.json")); p.add_argument("--reports", nargs="*", default=["report.md"])
    p.add_argument("--status"); p.set_defaults(f=cmd_finalize)
    a = ap.parse_args()
    t0p = os.path.join(WORK, ".dakit_t0")
    if a.cmd == "start" and not os.path.exists(t0p):
        os.makedirs(WORK, exist_ok=True)
        open(t0p, "w").write(str(time.time()))
    done = False
    try:
        a.f(a)
        done = True
    finally:
        if a.cmd != "finalize":
            refresh_provisional(step=a.cmd, ok=done)
        try:
            el = time.time() - float(open(t0p).read())
            msg = "[dakit] %.0f s since start (run budget 900 s incl. model time)" % el
            if el > 600:
                msg += " -> FINALIZE NOW: write report.md/answer.json with what you have and run finalize; no new analyses."
            elif el > 420:
                msg += " -> wrap up: no optional extras; write the report and finalize next."
            print(msg)
        except (OSError, ValueError):
            pass


if __name__ == "__main__":
    main()
