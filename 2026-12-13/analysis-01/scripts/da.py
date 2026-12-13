#!/usr/bin/env python3
"""da.py - reproducible research-data analysis kit (dakit 1.0.0).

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

def profile_table(cols, rows):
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
    prof = profile_table(cols, rows)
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
    name = safe_name(a.name)
    pj = out("stats", name + ".json")
    L.write_json(pj, res)
    md = render_compare(res, a)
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
    if a.map:
        pairs = [tuple(x.split("=", 1)) for x in a.map.split(",")]
    elif a.by_position:
        pairs = list(zip(ca, cb))
    else:
        nb = {re.sub(r"[^a-z0-9]", "", c.lower()): c for c in cb}
        pairs = [(c, nb[re.sub(r"[^a-z0-9]", "", c.lower())]) for c in ca if re.sub(r"[^a-z0-9]", "", c.lower()) in nb]
    if not pairs:
        raise SystemExit("no column mapping found: pass --map 'colA=colB,...' or --by-position")
    ja = [col_index(ca, x) for x, _ in pairs]
    jb = [col_index(cb, y) for _, y in pairs]

    def key(r, js):
        out_ = []
        for j in js:
            x, k, _ = L.parse_num(r[j])
            out_.append(round(x, a.ndigits) if x is not None else L.norm_text(r[j]).lower())
        return tuple(out_)
    from collections import Counter
    ka, kb = Counter(key(r, ja) for r in ra), Counter(key(r, jb) for r in rb)
    only_a, only_b = ka - kb, kb - ka
    cols_cmp = []
    for (x, y), j1, j2 in zip(pairs, ja, jb):
        va, _, ba = numeric_column(ra, j1)
        vb, _, bb = numeric_column(rb, j2)
        cols_cmp.append({"a": x, "b": y, "n_numeric_a": len(va), "n_numeric_b": len(vb), "sum_a": sum(va) if va else None,
                         "sum_b": sum(vb) if vb else None, "non_numeric_a": ba, "non_numeric_b": bb,
                         "sum_match": (abs(sum(va) - sum(vb)) <= 1e-6 * max(1, abs(sum(va)))) if va and vb else None})
    res = {"a": a.a, "b": a.b, "rows_a": len(ra), "rows_b": len(rb), "mapping": pairs, "rounding_digits": a.ndigits,
           "rows_only_in_a": sum(only_a.values()), "rows_only_in_b": sum(only_b.values()),
           "examples_only_in_a": [list(k) for k in list(only_a)[:5]], "examples_only_in_b": [list(k) for k in list(only_b)[:5]],
           "columns": cols_cmp}
    res["verdict"] = "IDENTICAL multisets of rows on mapped columns" if not only_a and not only_b else "DIFFERENT: see rows_only_in_a/b"
    name = safe_name(a.name)
    L.write_json(out("evidence", name + ".json"), res)
    log_step("reconcile", ia + ib, [out("evidence", name + ".json")], name=name)
    print("reconcile %s: rows A=%d B=%d; mapped %d columns; only in A: %d, only in B: %d -> %s" % (name, len(ra), len(rb), len(pairs),
          res["rows_only_in_a"], res["rows_only_in_b"], res["verdict"]))
    for c in cols_cmp:
        if not c["sum_match"]:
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
    if re.fullmatch(r"\d{5}(\.0+)?", s) and 20000 <= float(s) <= 60000 and not (fmts and "%Y%m%d" in fmts and len(s) == 8):
        return datetime.datetime(1899, 12, 30) + datetime.timedelta(days=int(float(s))), "excel serial day number (1900 system)"
    for f in fmts or ["%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y", "%Y%m%d", "%d.%m.%Y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]:
        try:
            return datetime.datetime.strptime(s, f), f
        except ValueError:
            continue
    return None, None


_SPLIT_PATTERNS = [
    ("pm", re.compile(r"^(\S+?)\s*(?:\u00b1|\+/-|\+-)\s*(\S+)$")),                                   # 12.3 ± 1.2
    ("range3", re.compile(r"^(\S+?)\s*[\(\[]\s*(-?[^\s,;~\-]+)\s*(?:-|~|,|;|to)\s*(-?[^\s\)\]]+)\s*[\)\]]$")),  # 5.1 (4.0-6.2)
    ("pct", re.compile(r"^(\S+?)\s*\(\s*([^\s\)]+?)\s*%\s*\)$")),                                   # 34 (27.5%)
    ("paren2", re.compile(r"^(\S+?)\s*\(\s*([^\s\)]+?)\s*\)$")),                                       # 12 (3)
]


def split_composite(v):
    """'12.3 ± 1.2' -> ('pm', ['12.3', '1.2']); '5.1 (4.0-6.2)' -> ('range3', [...]); '34 (27.5%)' -> ('pct', [...])."""
    t = L.norm_text(v)
    for nm, rx in _SPLIT_PATTERNS:
        m = rx.match(t)
        if m:
            return nm, list(m.groups())
    return None, None


def _apply_splits(rules, cols, rows, changes, issues, na_cells=None):
    """rules["split"] = {"<text column>": {"by": "<stat-type column>", "map": {"<form code>": ["<field>", ...], ...}} or {"into": [...]}}.
    Adds the target columns (raw text parts; parsed later like any numeric column) and logs every split."""
    for scol, cfg in (rules.get("split") or {}).items():
        j = col_index(cols, scol)
        jb = col_index(cols, cfg["by"]) if cfg.get("by") else None
        mp = {L.norm_text(k).lower(): v for k, v in (cfg.get("map") or {}).items()}
        targets = []
        for v in list(cfg.get("into") or []) + [n for vv in (cfg.get("map") or {}).values() for n in vv]:
            if v not in targets:
                targets.append(v)
        for t in targets:
            if t not in cols:
                cols.append(t)
                for r in rows:
                    r.append("")
        for i, r in enumerate(rows):
            raw = r[j]
            names = mp.get(L.norm_text(r[jb]).lower()) if jb is not None else cfg.get("into")
            pat, parts = split_composite(raw)
            if na_cells is not None and names:
                na_cells.update((i, t) for t in targets if t not in names)
            if parts is None:
                extra = {L.norm_text(x).lower() for x in list(rules.get("missing_tokens", [])) + list((rules.get("token_meaning") or {}).keys())}
                if L.norm_text(raw).lower() in L.MISSING_TOKENS | extra:
                    for t in (names or []):
                        r[cols.index(t)] = raw  # the missing token travels to every target field (state recorded later)
                    changes.append([i + 1, scol, raw, "", "split: missing token '%s' copied to %s" % (L.norm_text(raw), ", ".join(names or []))])
                elif names and len(names) == 1:
                    r[cols.index(names[0])] = raw
                else:
                    issues.append([scol, i + 1, raw, "composite value did not match a known pattern (a ± b, a (b-c), a (b%), a (b))", "not split, flagged"])
                continue
            if not names or len(names) != len(parts):
                issues.append([scol, i + 1, raw, "split gave %d parts (%s) but the stat type maps to %s" % (len(parts), pat, names), "not split, flagged"])
                continue
            for t, pv in zip(names, parts):
                r[cols.index(t)] = pv
            changes.append([i + 1, scol, raw, "; ".join("%s=%s" % (t, pv) for t, pv in zip(names, parts)), "split composite value (%s)" % pat])
    return cols, rows


def _safe_eval(expr, env):
    import ast
    ops = {ast.Add: lambda x, y: x + y, ast.Sub: lambda x, y: x - y, ast.Mult: lambda x, y: x * y, ast.Div: lambda x, y: x / y,
           ast.Pow: lambda x, y: x ** y, ast.USub: lambda x: -x, ast.UAdd: lambda x: x,
           ast.Lt: lambda x, y: x < y, ast.LtE: lambda x, y: x <= y, ast.Gt: lambda x, y: x > y, ast.GtE: lambda x, y: x >= y,
           ast.Eq: lambda x, y: x == y, ast.NotEq: lambda x, y: x != y}
    fns = {"abs": abs, "min": min, "max": max, "round": round}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            if n.id not in env:
                raise KeyError(n.id)
            return env[n.id]
        if isinstance(n, ast.BinOp):
            return ops[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp):
            return ops[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Compare):
            left = ev(n.left)
            for op, c in zip(n.ops, n.comparators):
                right = ev(c)
                if not ops[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(n, ast.BoolOp):
            vals = [ev(v) for v in n.values]
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in fns:
            return fns[n.func.id](*[ev(x) for x in n.args])
        raise ValueError("unsupported expression element %s" % type(n).__name__)
    return ev(ast.parse(expr, mode="eval"))


def cmd_clean(a):
    rules = L.read_json(a.rules)
    if rules is None:
        raise SystemExit("cannot read rules JSON %s" % a.rules)
    data = a.data or rules.get("input")
    if not data:
        raise SystemExit("clean: no input table - add \"input\": \"/input/<file>\" to the rules JSON or pass --data /input/<file>")
    cols, rows, meta, inputs = load(data)
    name = safe_name(a.name or rules.get("name") or "cleaned")
    shutil.copyfile(a.rules, out("tables", name + "_rules.json"))
    # raw snapshot (never overwrite the input)
    snap = out("tables", name + "_raw_snapshot.csv")
    L.write_csv(snap, ["_src_row"] + cols, [[i + 1] + r for i, r in enumerate(rows)])
    raw_copy = None  # byte-identical copy of the input file (sha256 recorded in the quality report)
    if isinstance(data, str) and "::" not in data and "#" not in data and os.path.isfile(data):
        raw_copy = out("tables", name + "_raw_input" + (os.path.splitext(data)[1] or ".dat"))
        shutil.copyfile(data, raw_copy)
    changes, issues = [], []
    na_cells = set()  # (row, split target) that the row's statistic type does not use
    cols, rows = list(cols), [list(r) for r in rows]
    if rules.get("split"):
        cols, rows = _apply_splits(rules, cols, rows, changes, issues, na_cells)
    crules = rules.get("columns", {})
    row_rules = rules.get("row_rules", [])
    gmiss = list(rules.get("missing_tokens", [])) + [k for k in (rules.get("token_meaning") or {}) if L.parse_num(k)[1] != "num"]
    stats = {c: {"n": len(rows), "missing_raw": 0, "missing_kinds": {}, "converted": 0, "mojibake_fixed": 0,
                 "out_of_range": 0, "below_lod": 0, "parse_fail": 0, "unit_unknown": 0, "outliers_flagged": 0, "normalized_text": 0}
             for c in cols}
    newcols = [crules.get(c, {}).get("rename", c) for c in cols]
    extra_cols = []
    cleaned, flags = [], []
    states = {}  # (row, column) -> (state, limit_in_output_unit or None); value cells have no entry
    tmean = {L.norm_text(k).lower(): v for k, v in (rules.get("token_meaning") or {}).items()}
    ND_TOK = {"nd", "n.d.", "not detected", "bdl", "<lod", "<dl", "未检出", "未检测"}

    def token_state(tok, rule):
        tl = L.norm_text(tok).lower()
        mp = dict(tmean)
        mp.update({L.norm_text(k).lower(): v for k, v in (rule.get("token_meaning") or {}).items()})
        if tl in mp:
            return mp[tl]
        if tl == "":
            return "blank"
        return "not_detected" if tl in ND_TOK else "missing_token:" + L.norm_text(tok)

    def unit_factor(rule, r, info, kind):
        """factor to the target unit for this cell, the note, and whether the unit was unknown"""
        if not (kind == "num_unit" or rule.get("unit_column")):
            return 1.0, None, False
        unit = info.get("unit") if kind == "num_unit" else fix_mojibake(r[cols.index(rule["unit_column"])])
        unit_n = norm_unit(unit)
        umap = {norm_unit(k): f for k, f in (rule.get("unit_map") or {}).items()}
        if not umap:
            return 1.0, None, False
        if unit_n in umap:
            f = float(umap[unit_n])
            return f, "unit %s x%s -> %s" % (unit_n, repr(f).rstrip("0").rstrip("."), rule.get("unit_to", "target unit")), False
        return 1.0, None, bool(unit_n)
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
                elif rule.get("case") == "title":
                    t = " ".join(w[:1].upper() + w[1:].lower() for w in t.split(" "))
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
                if not rule.get("date_formats") and f in ("%d/%m/%Y", "%m/%d/%Y"):
                    alt_f = "%m/%d/%Y" if f == "%d/%m/%Y" else "%d/%m/%Y"
                    alt, _ = parse_date(v, [alt_f])
                    if alt is not None and alt != dt:
                        issues.append([c, i + 1, raw, "ambiguous day/month order: read as %s (%s); %s would give %s" % (dt.date(), f, alt_f, alt.date()),
                                       "kept first reading, flagged; set date_formats from the dictionary"])
                        rf.append(c + ":ambiguous_date")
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
                                        extra_missing=list(gmiss) + rule.get("missing_tokens", []) + [k for k in (rule.get("token_meaning") or {}) if L.parse_num(k)[1] != "num"],
                                        sentinels=rule.get("sentinels", rules.get("sentinels")))
            if typ == "auto" and kind == "text":
                newr.append(L.norm_text(v))
                continue
            if x is None:
                if kind == "missing":
                    stats[c]["missing_raw"] += 1
                    key = "blank" if not L.norm_text(v) else "token:" + L.norm_text(v)
                    stats[c]["missing_kinds"][key] = stats[c]["missing_kinds"].get(key, 0) + 1
                    st = "not_applicable" if (i, c) in na_cells and not L.norm_text(v) else token_state(v, rule)
                    states[(i, c)] = (st, None)
                    if L.norm_text(v):
                        changes.append([i + 1, c, raw, "", "token -> empty value, state %s (not imputed)" % st])
                    newr.append("")
                elif kind == "sentinel":
                    stats[c]["missing_raw"] += 1
                    stats[c]["missing_kinds"]["sentinel:" + L.norm_text(v)] = stats[c]["missing_kinds"].get("sentinel:" + L.norm_text(v), 0) + 1
                    st = token_state(v, rule) if L.norm_text(v).lower() in tmean or L.norm_text(v).lower() in {L.norm_text(k).lower() for k in (rule.get("token_meaning") or {})} else "missing_sentinel"
                    states[(i, c)] = (st, None)
                    changes.append([i + 1, c, raw, "", "sentinel code -> empty value, state %s (not imputed)" % st])
                    newr.append("")
                elif kind.startswith("censored"):
                    stats[c]["below_lod"] += 1
                    stats[c]["missing_kinds"][kind] = stats[c]["missing_kinds"].get(kind, 0) + 1
                    pol = rule.get("below_lod", "keep_flag")
                    f, note, unk = unit_factor(rule, r, {}, "num")
                    lim = info["limit"] * f
                    lim_s = sig_format(lim, sig_digits(info["token"].lstrip("<>=≤≥ ")))
                    if pol == "half_lod" and kind == "censored_lt":
                        nv = lim / 2
                        changes.append([i + 1, c, raw, repr(nv), "censored <LOD -> LOD/2 (rule)"])
                        newr.append(repr(nv))
                    elif pol == "keep_text":
                        newr.append(L.norm_text(v))  # keep censored token verbatim
                    else:  # keep_flag: value cell empty, state + limit (in the target unit) in companion columns
                        newr.append("")
                        changes.append([i + 1, c, raw, "", "censored value: state %s, limit %s%s kept in %s_limit (not substituted)" % (
                            kind, lim_s, " (" + note + ")" if note and f != 1 else "", c)])
                    states[(i, c)] = (kind, lim_s)
                    if unk:
                        issues.append([c, i + 1, raw, "unit not in unit_map for a censored limit", "limit kept unconverted, flagged"])
                    rf.append(c + ":" + kind)
                else:
                    wv = L.number_word(raw)
                    if wv is not None:  # "eleven" -> 11: lossless spelling change, logged and flagged for confirmation
                        stats[c]["converted"] += 1
                        issues.append([c, i + 1, raw, "number written as a word", "converted to %s (spelling only), flagged for confirmation" % wv])
                        changes.append([i + 1, c, raw, str(wv), "number word -> digits (no value change)"])
                        newr.append(str(wv))
                        rf.append(c + ":number_word")
                        continue
                    stats[c]["parse_fail"] += 1
                    issues.append([c, i + 1, raw, "non-numeric value in numeric field", "cell emptied in the cleaned table (raw kept in the change log and snapshot), state unparsed_text, manual check"])
                    changes.append([i + 1, c, raw, "", "unparseable text in a numeric field -> empty, state unparsed_text (not guessed)"])
                    newr.append("")
                    states[(i, c)] = ("unparsed_text", None)
                    rf.append(c + ":unparsed")
                continue
            nv = x
            rule_note = []
            if info.get("label_stripped"):
                rule_note.append("label prefix stripped (%s)" % info["label_stripped"])
            if info.get("ambiguous_comma"):
                amb = info["ambiguous_comma"]
                if rule.get("decimal_comma") is None:
                    issues.append([c, i + 1, raw, "ambiguous comma: read as thousands separator (%s); as decimal comma it would be %s" % (
                        repr(amb["as_thousands"]), repr(amb["as_decimal"])), "kept thousands reading, flagged; set decimal_comma for this column if the source says otherwise"])
                    rf.append(c + ":ambiguous_comma")
            if kind == "num_unit" or rule.get("unit_column"):
                f, note, unk = unit_factor(rule, r, info, kind)
                if note:
                    if f != 1:
                        nv = x * f
                    rule_note.append(note)
                    if rule.get("unit_column") and rule.get("unit_to"):
                        unit_targets.setdefault((i, rule["unit_column"]), set()).add(rule["unit_to"])
                elif unk:
                    unit = info.get("unit") if kind == "num_unit" else fix_mojibake(r[cols.index(rule["unit_column"])])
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
                    changes.append([i + 1, c, raw, "", "invalid per rule (outside [%s, %s]) -> empty value, state invalid_set_missing" % (lo, hi)])
                    states[(i, c)] = ("invalid_set_missing", None)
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
                why = "; ".join(rule_note) if nv != x else "; ".join(["numeric normalisation (decimal comma / thousands separator / scientific notation / minus sign / inline unit)"] + rule_note)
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
                enc = fix_mojibake(rows[i][j]) != rows[i][j]
                changes.append([i + 1, ucol, rows[i][j], t, "unit relabelled after conversion of the row's values" + (
                    " (source cell also had an encoding defect, repaired: %s)" % fix_mojibake(rows[i][j]) if enc else "")])
                stats[ucol]["converted"] += 1
                if enc:
                    stats[ucol]["mojibake_fixed"] += 1
                cleaned[i][j] = t
        elif len(targets) > 1:
            issues.append([ucol, i + 1, rows[i][j], "values converted to different target units %s" % sorted(targets), "unit column kept raw"])
    same_unit = {}  # unit column -> ({normalised unit spellings with factor 1}, target)
    for rule in crules.values():
        if rule.get("unit_column") and rule.get("unit_to"):
            ones = {norm_unit(k) for k, f in (rule.get("unit_map") or {}).items() if float(f) == 1.0}
            same_unit.setdefault(rule["unit_column"], (set(), set()))
            same_unit[rule["unit_column"]][0].update(ones)
            same_unit[rule["unit_column"]][1].add(rule["unit_to"])
    for i, r in enumerate(cleaned):
        for j, c in enumerate(cols):
            if c in unit_cols and not any((i, c) == k for k in unit_targets):
                fx = fix_mojibake(r[j])
                ones, tg = same_unit.get(c, (set(), set()))
                if len(tg) == 1 and norm_unit(fx) in ones and fx != list(tg)[0]:
                    t = list(tg)[0]
                    changes.append([i + 1, c, rows[i][j], t, "unit label harmonised (factor 1, no numeric value in the row to convert)" + (
                        " (encoding defect repaired)" if fx != r[j] else "")])
                    if fx != r[j]:
                        stats[c]["mojibake_fixed"] += 1
                    stats[c]["converted"] += 1
                    cleaned[i][j] = t
                elif fx != r[j]:
                    stats[c]["mojibake_fixed"] += 1
                    changes.append([i + 1, c, rows[i][j], fx, "encoding repair (cp1252/latin-1 -> utf-8)"])
                    cleaned[i][j] = fx
    # cross-field row checks, e.g. {"expr": "low <= high"} (evaluated on cleaned values; flags only)
    row_check_stats = []
    for rc in rules.get("row_checks", []):
        expr = rc["expr"] if isinstance(rc, dict) else rc
        when = (rc.get("when") or {}) if isinstance(rc, dict) else {}
        unknown = set(when) - set(cols)
        if unknown:
            raise SystemExit("row check has unknown condition columns: %s" % sorted(unknown))
        eligible = [i for i, row in enumerate(cleaned) if all(
            L.norm_text(row[cols.index(field)]) == L.norm_text(value) for field, value in when.items())]
        toks = re.split(r"\s*(<=|>=|<|>|==|!=)\s*", expr.strip())
        if any(re.search(r"[()+*/]|\s-\s", t) for t in toks[0::2]):  # arithmetic expression (abs/min/max/round, + - * /)
            st = {"expr": expr, "why": rc.get("why") if isinstance(rc, dict) else None, "when": rc.get("when") if isinstance(rc, dict) else None,
                  "checked": 0, "violations": 0, "not_checkable": 0}
            for i in eligible:
                r = cleaned[i]
                env = {}
                for nm in set(newcols) | set(cols):
                    jj = newcols.index(nm) if nm in newcols else cols.index(nm)
                    x_ = L.parse_num(r[jj])[0]
                    if x_ is not None:
                        env[nm] = x_
                try:
                    ok = bool(_safe_eval(expr, env))
                except (KeyError, ZeroDivisionError, TypeError):
                    st["not_checkable"] += 1
                    continue
                except ValueError as e:
                    raise SystemExit("row check %r: %s" % (expr, e))
                st["checked"] += 1
                if not ok:
                    st["violations"] += 1
                    flags[i].append("check:" + expr.replace(" ", ""))
                    names_ = [n for n in re.findall(r"[^\W\d][\w]*", expr) if n in env]
                    issues.append([expr, i + 1, ", ".join("%s=%s" % (n, env[n]) for n in dict.fromkeys(names_)), "row check violated: " + expr,
                                   "flagged, values kept (manual confirmation)"])
            row_check_stats.append(st)
            continue
        st = {"expr": expr, "why": rc.get("why") if isinstance(rc, dict) else None, "checked": 0, "violations": 0, "not_checkable": 0}
        for i in eligible:
            r = cleaned[i]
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
            if dcfg.get("key") and any(x == "" for x in k):
                missing = [field for field, value in zip(keys, k) if value == ""]
                flags[i].append("incomplete_key")
                issues.append(["|".join(keys), i + 1, " | ".join(k),
                               "missing key component: " + ", ".join(missing),
                               "retained separately; identity cannot be established"])
                continue
            grp.setdefault(k, []).append(i)
        for k, ids in grp.items():
            if len(ids) < 2:
                continue
            def _nrow(i):
                return tuple(cleaned[i]) + tuple(sorted((c_, states[(i_, c_)]) for (i_, c_) in states if i_ == i))
            identical = len({_nrow(i) for i in ids}) == 1
            differing = [cols[j] for j in range(len(cols)) if len({cleaned[i][j] for i in ids}) > 1]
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
                               "identical_after_cleaning": identical, "differing_fields": differing,
                               "note": "identical records collapsed" if identical and drop else ("conflicting values: all kept, flagged for manual decision" if not drop else "removed by key policy")})
            for i in drop:
                reason = "identical duplicate" if identical else "conflicting row removed by explicit key policy"
                changes.append([i + 1, "(row)", "", "", "%s; retained source row %d on key %s" % (reason, keep + 1, keys)])
            if not drop:
                for i in ids:
                    flags[i].append("dup_conflict")
                issues.append(["|".join(keys), ",".join(str(i + 1) for i in ids), "; ".join("%s: %s" % (f_, " vs ".join(cleaned[i][cols.index(f_)] or "(empty)" for i in ids)) for f_ in differing),
                               "duplicate key with conflicting values in %s" % ", ".join(differing), "kept all, manual confirmation"])
    # write outputs
    # a split composite column keeps its source text (original unit) -> name it so nobody reads it in the converted unit
    for scol in (rules.get("split") or {}):
        if scol in cols:
            k_ = cols.index(scol)
            if not newcols[k_].endswith("_source_text"):
                newcols[k_] = newcols[k_] + "_source_text"
    # unit-like columns whose cells changed: keep the source unit next to the cleaned one
    unit_like = set(unit_cols) | {c for c in cols if L.norm_text(c).lower() in ("unit", "units", "单位", "uom")}
    src_unit_cols = [c for c in cols if c in unit_like and any(
        i not in removed and L.norm_text(cleaned[i][cols.index(c)]) != L.norm_text(rows[i][cols.index(c)]) for i in range(len(cleaned)))]
    st_cols = [c for c in cols if any(k[1] == c for k in states)]
    lim_cols = [c for c in st_cols if any(k[1] == c and v[1] is not None for k, v in states.items())]
    comp_names = []
    for c in cols:
        if c in st_cols:
            comp_names.append(newcols[cols.index(c)] + "_state")
        if c in lim_cols:
            comp_names.append(newcols[cols.index(c)] + "_limit")
    fin_cols = ["_src_row"] + newcols + comp_names + [newcols[cols.index(c)] + "_source" for c in src_unit_cols] + ["_flags"]

    def _comp(i):
        o = []
        for c in cols:
            if c in st_cols:
                o.append(states.get((i, c), ("value", None))[0] if (i, c) in states or cleaned[i][cols.index(c)] != "" else "value")
            if c in lim_cols:
                o.append(states.get((i, c), (None, None))[1] or "")
        return o
    fin = [[i + 1] + r + _comp(i) + [rows[i][cols.index(c)] for c in src_unit_cols] + [";".join(flags[i])]
           for i, r in enumerate(cleaned) if i not in removed]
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
        n_na = sum(1 for i in range(len(cleaned)) if i not in removed and (i, c) in states and states[(i, c)][0] == "not_applicable")
        n_app = len(fin) - n_na
        report["fields"][nc] = dict(s, source_column=c, empty_after=exp_empty, not_applicable=n_na, applicable_rows=n_app,
                                    missing_after=exp_empty - n_na, missing_rate_after=round((exp_empty - n_na) / max(1, n_app), 4))
    state_counts = {}
    for (i, c), (st, _) in states.items():
        if i in removed:
            continue
        k = newcols[cols.index(c)]
        state_counts.setdefault(k, {}).setdefault(st, 0)
        state_counts[k][st] += 1
    for k, d_ in state_counts.items():
        j = fin_cols.index(k + "_state")
        csv_counts = {}
        for r in frows:
            if r[j] != "value":
                csv_counts[r[j]] = csv_counts.get(r[j], 0) + 1
        checks.append({"field": k, "check": "cell states report vs CSV", "report": d_, "csv": csv_counts, "pass": d_ == csv_counts})
    report["cell_states"] = state_counts
    report["cell_state_legend"] = {"value": "a usable number", "not_detected": "reported as not detected (not zero)",
                                   "censored_lt": "below the stated limit (limit in <field>_limit, target unit)", "censored_gt": "above the stated limit",
                                   "missing_sentinel": "sentinel code (e.g. -999) = not recorded / missing", "blank": "empty cell in the source",
                                   "invalid_set_missing": "value violated a validity rule and was set to empty", "unparsed_text": "text left as is, needs review",
                                   "not_applicable": "split target not used by this row's statistic type",
                                   "missing_token:<t>": "other missing token <t>"}
    mr = {}
    for f_, srow, rawv, iss, act in issues:
        for rr_ in str(srow).split(","):
            if rr_.strip().isdigit():
                mr.setdefault(int(rr_), []).append("%s: %s (raw %s) -> %s" % (f_, iss, rawv, act) if rawv else "%s: %s -> %s" % (f_, iss, act))
    key_cols = [cols.index(k) for k in (dcfg.get("key") or []) if k in cols]
    pmr = out("tables", name + "_manual_review.csv")
    L.write_csv(pmr, ["src_row", "key", "in_cleaned_table", "reasons"],
                [[k, " | ".join(cleaned[k - 1][j] for j in key_cols), "no (removed duplicate)" if (k - 1) in removed else "yes", " || ".join(v)] for k, v in sorted(mr.items())])
    report["manual_review_rows"] = len(mr)
    nchg = sum(1 for _ in open(pch, encoding="utf-8")) - 1
    checks.append({"check": "changes.csv rows == n_changes", "report": len(changes), "csv": nchg, "pass": nchg == len(changes)})
    checks.append({"check": "rows_out == rows_in - removed", "report": len(rows) - len(removed), "csv": len(frows), "pass": len(frows) == len(rows) - len(removed)})
    if raw_copy:
        import hashlib as _h
        h_in = _h.sha256(open(data, "rb").read()).hexdigest()
        h_cp = _h.sha256(open(raw_copy, "rb").read()).hexdigest()
        report["raw_input_copy"] = {"path": os.path.relpath(raw_copy, OUT), "sha256": h_cp}
        checks.append({"check": "raw input copy is byte-identical to the input", "report": h_in[:16], "csv": h_cp[:16], "pass": h_in == h_cp})
    report["row_checks"] = row_check_stats
    report["self_checks"] = checks
    report["self_check_status"] = "PASS" if all(c["pass"] for c in checks) else "FAIL"
    pr = out("tables", name + "_quality_report.json")
    L.write_json(pr, report)
    md = ["# Data quality report: %s" % name, "", "Input `%s` (sha256 %s), rules `%s` (sha256 %s). Rows in %d, out %d, duplicate rows removed %d, cell changes %d, open issues %d. Self-check: %s." % (
        data, report["input_sha256_16"], a.rules, report["rules_sha256_16"], len(rows), len(fin), len(removed), len(changes), len(issues), report["self_check_status"]), "",
        "| field | missing (raw) | kinds | converted | encoding fixed | out of range | censored | parse fail | unit unknown | outliers flagged | not applicable | missing after | rate (applicable rows) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for nc, s in report["fields"].items():
        md.append("| %s | %d | %s | %d | %d | %d | %d | %d | %d | %d | %d | %d | %.1f%% |" % (nc, s["missing_raw"], ", ".join("%s:%d" % kv for kv in s["missing_kinds"].items())[:60],
                  s["converted"], s["mojibake_fixed"], s["out_of_range"], s["below_lod"], s["parse_fail"], s["unit_unknown"], s["outliers_flagged"], s["not_applicable"], s["missing_after"], 100 * s["missing_rate_after"]))
    if row_check_stats:
        md += ["", "| row check | checked | violations | not checkable |", "|---|---|---|---|"]
        md += ["| %s | %d | %d | %d |" % (r_["expr"], r_["checked"], r_["violations"], r_["not_checkable"]) for r_ in row_check_stats]
    if state_counts:
        md += ["", "Cell states (value cells not counted; legend in the JSON report): " + "; ".join(
            "%s %s" % (k, ", ".join("%s=%d" % kv for kv in sorted(d_.items()))) for k, d_ in state_counts.items())]
    if dup_groups:
        md += ["", "Duplicate groups (key %s): %d; rows removed %d." % (dcfg.get("key") or "all columns", len(dup_groups), len(removed))]
        for g in dup_groups[:15]:
            md.append("- rows %s: kept %s, dropped %s (%s)" % (g["rows"], g["kept"], g["dropped"], g["note"]))
    pm = out("tables", name + "_quality_report.md")
    open(pm, "w", encoding="utf-8").write("\n".join(md) + "\n")
    log_step("clean", inputs + [a.rules], [pc, pch, pis, pr, pm, snap, pmr], name=name)
    print("\n".join(md)[:3900])
    print("\nfiles: tables/%s.csv (+ <field>_state/_limit columns), _changes.csv (%d), _issues.csv (%d), _manual_review.csv (%d rows), _quality_report.json/.md, _raw_snapshot.csv" % (name, len(changes), len(issues), len(mr)))
    rel = lambda p_: os.path.relpath(p_, OUT)
    provisional_answer({
        "main": {"cleaned_table": rel(pc), "rows_in": len(rows), "rows_out": len(fin), "duplicate_rows_removed": len(removed),
                 "columns": fin_cols, "self_check": report["self_check_status"]},
        "rules": {"rules_file": rel(out("tables", name + "_rules.json")), "columns_with_rules": sorted(crules)},
        "quality": {"quality_report": [rel(pr), rel(pm)], "self_check": report["self_check_status"], "cell_states": state_counts,
                    "row_checks": [{k_: v_ for k_, v_ in r_.items() if k_ in ("expr", "checked", "violations")} for r_ in row_check_stats]},
        "changes": {"change_log": rel(pch), "n_changes": len(changes), "examples": [dict(zip(["src_row", "field", "raw", "new", "rule"], c_)) for c_ in changes[:5]]},
        "review": {"manual_review": rel(pmr), "rows": len(mr), "issues_file": rel(pis),
                   "items": [{"src_row": k_, "reasons": v_} for k_, v_ in sorted(mr.items())][:15]}})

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


_PROV_KEYS = [  # (keywords in a contract key or its description, which provisional pointer to use)
    (("manual", "review", "人工", "确认", "exception", "异常", "issue", "limit", "uncertain", "不确定", "问题"), "review"),
    (("change", "log", "record", "变更", "记录", "日志"), "changes"),
    (("rule", "规则", "dictionary"), "rules"),
    (("quality", "质量", "qa", "export", "check", "检查"), "quality"),
    (("caption", "图注"), "caption"),
    (("trace", "rerun", "code", "reproduc", "复跑", "代码", "口径"), "trace"),
    (("rationale", "choice", "design", "decision", "encoding", "选择", "理由", "编码", "决策"), "design"),
    (("figure", "图", "plot", "chart"), "figure"),
    (("clean", "table", "data", "result", "清洗", "结果", "表"), "main"),
]


def provisional_answer(pointers):
    """Fill still-PENDING contract fields of answer.json with pointers to outputs that exist now and rewrite
    result.json, so a run cut off by the time limit still delivers content. The agent's own answer replaces it."""
    try:
        case = L.read_json(os.path.join(INPUT, "case.json"), {}) or {}
        contract = case.get("output_contract") or {}
        ap = os.path.join(WORK, "answer.json")
        ans = L.read_json(ap, None)
        if not isinstance(ans, dict) or not contract:
            return
        changed = False
        for k, desc in contract.items():
            if k == "case_id":
                continue
            v = ans.get(k)
            if not (v is None or (isinstance(v, str) and v.startswith("PENDING"))):
                continue
            kind = next((kd for kws, kd in _PROV_KEYS if any(w in k.lower() for w in kws)), None) or \
                next((kd for kws, kd in _PROV_KEYS if any(w in str(desc).lower() for w in kws)), "main")
            body = pointers.get(kind) or pointers.get("main")
            if body is None:
                continue
            ans[k] = {"status": "PROVISIONAL: auto-filled by the kit from the outputs that exist; the final answer replaces this",
                      "content": body}
            changed = True
        if not changed:
            return
        ans.setdefault("case_id", case.get("case_id"))
        L.write_json(ap, ans)
        res = {"case_id": case.get("case_id")}
        for k in contract:
            if k != "case_id":
                res[k] = ans.get(k, "PENDING: not yet produced (run interrupted before this field was filled)")
        res["run_status"] = {"status": "provisional (auto-filled after a kit step; final answer not yet written)", "kit": L.KIT_VERSION}
        L.write_json(out("result.json"), res)
        print("provisional result.json updated (pending fields now point at the outputs above); replace with your own answer + finalize")
    except Exception as e:  # never let the safety net break the step
        print("provisional answer skipped: %s" % str(e)[:200])


def cmd_finalize(a):
    case = L.read_json(os.path.join(INPUT, "case.json"), {}) or {}
    contract = case.get("output_contract") or {}
    ans = L.read_json(a.answer, None)
    if ans is None:
        raise SystemExit("answer file %s missing or not valid JSON (fix it: python3 -m json.tool %s)" % (a.answer, a.answer))
    result = {"case_id": case.get("case_id", ans.get("case_id"))}
    missing, provisional = [], []
    for k in contract:
        if k == "case_id":
            continue
        v = ans.get(k)
        if v is None or (isinstance(v, str) and v.startswith("PENDING")):
            missing.append(k)
            v = "NOT PRODUCED: this field was not completed in this run (see run_status)"
        elif isinstance(v, dict) and str(v.get("status", "")).startswith("PROVISIONAL"):
            provisional.append(k)
        result[k] = v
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
    status = a.status or ("complete" if not (missing or provisional) else "partial")
    result["run_status"] = {"status": status, "missing_contract_fields": missing, "provisional_fields": provisional, "kit": L.KIT_VERSION, "env": L.env_versions(),
                            "steps_logged": len(steps), "executions": [{"name": e["name"], "exit_code": e["exit_code"]} for e in execs],
                            "failed_executions": [e["name"] for e in execs if e["exit_code"] != 0],
                            "number_consistency": nc, "number_check_file": "evidence/number_check.json", "rerun": "rerun.sh", "artifact_manifest": "evidence/artifact_manifest.json",
                            "finalized_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    s = json.dumps(L.clean_json(result), ensure_ascii=False)
    if len(s) > 90000:
        result["run_status"]["note"] = "result.json trimmed: long fields are in the referenced files"
        for k in list(result):
            if k not in ("case_id", "run_status") and len(json.dumps(L.clean_json(result[k]), ensure_ascii=False)) > 20000:
                p = out("evidence", "field_%s.json" % safe_name(k))
                L.write_json(p, result[k])
                result[k] = {"stored_in": os.path.relpath(p, OUT), "summary": str(result[k])[:1500]}
    L.write_json(out("result.json"), result)
    log_step("finalize", [a.answer], [out("result.json")])
    print("result.json written: %d contract fields, missing %s, status %s, %d artifacts, %d logged steps" % (len(contract), missing or "none", status, len(arts), len(steps)))
    if provisional:
        print("PROVISIONAL fields still auto-filled (write your own answer for them): %s" % ", ".join(provisional))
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
    try:
        a.f(a)
    finally:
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
