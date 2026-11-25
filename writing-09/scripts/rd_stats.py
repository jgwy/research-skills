#!/usr/bin/env python3
"""Recompute descriptive statistics from raw data tables and cross-check reported statistics (stdlib only).

Used by rd_init.py for every CSV/TSV/XLSX-derived table that has one grouping column and numeric columns; also a CLI:
  python3 rd_stats.py data.csv [--group COL] [--json]

For each numeric column and group: n (non-missing), missing, mean, SD (n-1), SEM, median, min, max; difference of each
group mean from the first group (reference) and percent change. Reported 'A vs B ... mean diff = X' statements found
in the materials are compared with the recomputed differences; mismatches beyond rounding become CONFLICT items,
which must be shown to the author (never silently resolved).
Computed values are labelled kind=computed with a formula locator, so the draft checker can trace them.
"""
import csv
import io
import json
import math
import re
import statistics
import sys


def _num(x):
    try:
        v = float(str(x).strip().replace(",", ""))
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def describe(rows, group_col=None):
    """rows: list of lists, first row header. Returns dict with groups/columns/stats or None if not tabular data."""
    if len(rows) < 3:
        return None
    header = [h.strip() for h in rows[0]]
    body = [r + [""] * (len(header) - len(r)) for r in rows[1:] if any(c.strip() for c in r)]
    ncol = len(header)
    numeric = []
    for j in range(ncol):
        vals = [_num(r[j]) for r in body]
        filled = [r[j] for r in body if str(r[j]).strip()]
        if filled and sum(v is not None for v in vals) >= 0.8 * len(filled) and len(filled) >= 2:
            numeric.append(j)
    if not numeric:
        return None
    if group_col is None:
        for j in range(ncol):
            if j in numeric:
                continue
            levels = list(dict.fromkeys(r[j].strip() for r in body if r[j].strip()))
            if 2 <= len(levels) <= max(2, len(body) // 2):
                group_col = j
                break
    elif isinstance(group_col, str):
        group_col = header.index(group_col) if group_col in header else None
    groups = list(dict.fromkeys(r[group_col].strip() for r in body)) if group_col is not None else ["all"]
    out = {"header": header, "group_col": header[group_col] if group_col is not None else None, "groups": groups,
           "stats": [], "tests": [], "correlations": []}
    for j in numeric:
        if j == group_col:
            continue
        col = header[j]
        per = {}
        for g in groups:
            sel = [r for r in body if group_col is None or r[group_col].strip() == g]
            vals = [_num(r[j]) for r in sel]
            ok = [v for v in vals if v is not None]
            missing = len(vals) - len(ok)
            if not ok:
                continue
            d = {"n": len(ok), "missing": missing, "mean": statistics.fmean(ok), "median": statistics.median(ok),
                 "min": min(ok), "max": max(ok)}
            if len(ok) > 1:
                d["sd"] = statistics.stdev(ok)
                d["sem"] = d["sd"] / math.sqrt(len(ok))
            per[g] = d
        if len(per) > 1 and all(v.get("sd", 0) == 0 for v in per.values()):
            continue  # a column that is constant within each group
        ref = groups[0]
        for g, d in per.items():
            if g != ref and ref in per:
                d["diff_vs_ref"] = d["mean"] - per[ref]["mean"]
                d["pct_vs_ref"] = 100.0 * d["diff_vs_ref"] / per[ref]["mean"] if per[ref]["mean"] else None
        out["stats"].append({"column": col, "groups": per, "ref": ref})
        samples = []
        for g in groups:
            sel = [r for r in body if group_col is None or r[group_col].strip() == g]
            ok = [v for v in (_num(r[j]) for r in sel) if v is not None]
            if ok:
                samples.append(ok)
        if len(samples) >= 2 and all(len(x) >= 2 for x in samples):
            f = anova_f(samples)
            if f:
                out["tests"].append({"column": col, "test": "one-way ANOVA F", "stat": f[0], "df1": f[1], "df2": f[2],
                                     "n": sum(map(len, samples))})
            h = kruskal_h(samples)
            if h is not None:
                out["tests"].append({"column": col, "test": "Kruskal-Wallis H", "stat": h, "df1": len(samples) - 1,
                                     "df2": None, "n": sum(map(len, samples))})
    cols = [s_["column"] for s_ in out["stats"]]
    for a_i, a in enumerate(cols):
        for b in cols[a_i + 1:]:
            ja, jb = header.index(a), header.index(b)
            pairs = [(_num(r[ja]), _num(r[jb])) for r in body]
            pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
            r_ = pearson(pairs)
            if r_ is not None:
                out["correlations"].append({"a": a, "b": b, "r": r_, "n": len(pairs)})
                if group_col is not None and len(groups) > 1:  # within-group r: is a pooled r driven by group means?
                    for g in groups:
                        gp = [(_num(r[ja]), _num(r[jb])) for r in body if r[group_col].strip() == g]
                        gp = [(x, y) for x, y in gp if x is not None and y is not None]
                        rg = pearson(gp)
                        if rg is not None:
                            out["correlations"].append({"a": a, "b": b, "r": rg, "n": len(gp), "group": g})
    return out


def p_value(test, stat, df1, df2=None):
    """P value for F / chi-square (H) / r when scipy is available; None otherwise (stdlib-only fallback)."""
    try:
        from scipy import stats as st
    except Exception:  # noqa: BLE001
        return None
    try:
        if test.startswith("one-way"):
            return float(st.f.sf(stat, df1, df2))
        if test.startswith("Kruskal"):
            return float(st.chi2.sf(stat, df1))
        if test.startswith("Pearson"):
            n = df1
            t = stat * ((n - 2) / max(1e-12, 1 - stat ** 2)) ** 0.5
            return float(2 * st.t.sf(abs(t), n - 2))
    except Exception:  # noqa: BLE001
        return None
    return None


def anova_f(samples):
    k, n = len(samples), sum(map(len, samples))
    grand = sum(map(sum, samples)) / n
    ssb = sum(len(x) * (statistics.fmean(x) - grand) ** 2 for x in samples)
    ssw = sum(sum((v - statistics.fmean(x)) ** 2 for v in x) for x in samples)
    if n - k <= 0 or ssw == 0:
        return None
    return (ssb / (k - 1)) / (ssw / (n - k)), k - 1, n - k


def kruskal_h(samples):
    allv = sorted((v, gi) for gi, x in enumerate(samples) for v in x)
    n = len(allv)
    ranks = [0.0] * n
    i, ties = 0, 0.0
    while i < n:
        j = i
        while j + 1 < n and allv[j + 1][0] == allv[i][0]:
            j += 1
        for t in range(i, j + 1):
            ranks[t] = (i + j) / 2 + 1
        cnt = j - i + 1
        ties += cnt ** 3 - cnt
        i = j + 1
    rs = [0.0] * len(samples)
    for (v, gi), rk in zip(allv, ranks):
        rs[gi] += rk
    h = 12 / (n * (n + 1)) * sum(rs[g] ** 2 / len(x) for g, x in enumerate(samples)) - 3 * (n + 1)
    c = 1 - ties / (n ** 3 - n) if n > 1 else 1
    return h / c if c else None


def pearson(pairs):
    if len(pairs) < 4:
        return None
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in pairs)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return sxy / (sx * sy) if sx and sy else None


def fmt(v, sig=4):
    if v is None:
        return "NA"
    if v == 0:
        return "0"
    d = max(0, sig - 1 - int(math.floor(math.log10(abs(v)))))
    return f"{v:.{min(d, 6)}f}"


def to_markdown(desc, name):
    L = [f"Recomputed from {name} (group column: {desc['group_col']}; SD uses n-1; SEM = SD/sqrt(n)):", "",
         "| variable | group | n | missing | mean | SD | SEM | median | min-max | diff vs " + str(desc['stats'][0]['ref'] if desc['stats'] else '') + " | % vs ref |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in desc["stats"]:
        for g, d in s["groups"].items():
            L.append(f"| {s['column']} | {g} | {d['n']} | {d['missing']} | {fmt(d['mean'])} | {fmt(d.get('sd'))} | "
                     f"{fmt(d.get('sem'))} | {fmt(d['median'])} | {fmt(d['min'])}-{fmt(d['max'])} | "
                     f"{fmt(d.get('diff_vs_ref'))} | {fmt(d.get('pct_vs_ref'), 3)} |")
    if desc.get("tests") or desc.get("correlations"):
        L += ["", "Omnibus tests and correlations recomputed from the same rows (compare with any reported value):", ""]
        for t in desc.get("tests", []):
            df = f"({t['df1']}, {t['df2']})" if t.get("df2") is not None else f"(df = {t['df1']})"
            L.append(f"- {t['column']}: {t['test']}{df} = {fmt(t['stat'])} (n = {t['n']})")
        for c in desc.get("correlations", []):
            g = f" within group {c['group']}" if c.get("group") else " (all rows)"
            L.append(f"- Pearson r({c['a']}, {c['b']}){g} = {fmt(c['r'], 3)} (n = {c['n']})")
    return "\n".join(L)


def _tokens(col):
    return [w for w in re.split(r"[_\W]+", col.lower()) if len(w) >= 3 and not w.isdigit()]


def _near(col, text):
    toks = _tokens(col)
    return bool(toks) and (col.lower() in text or sum(t in text for t in toks) >= max(1, len(toks) // 2))


STAT_RES = {
    "one-way ANOVA F": re.compile(r"\bF\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)\s*=\s*(\d+(?:\.\d+)?)"),
    "Kruskal-Wallis H": re.compile(r"\bH\s*(?:\(\s*\d+\s*\))?\s*=\s*(\d+(?:\.\d+)?)"),
}
R_RE = re.compile(r"\br\s*=\s*([-\u2212]?0?\.\d+)")


def _off(rep_s, comp):
    rep = float(rep_s.replace("\u2212", "-"))
    dec = len(rep_s.split(".")[1]) if "." in rep_s else 0
    return abs(comp - rep) > max(0.5 * 10 ** (-dec) + 1e-9, 0.01 * abs(rep)), rep


def cross_check_tests(desc, texts):
    """Compare reported F / H / r statements with values recomputed from the raw rows."""
    out = []
    for loc, t in texts:
        for line in re.split(r"\n\s*\n|(?<=\))\s{2,}(?=[A-Z])", t):
            low = line.lower()
            for tst in desc.get("tests", []):
                rx = STAT_RES.get(tst["test"])
                if not rx:
                    continue
                for m in rx.finditer(line):
                    ctx = low[max(0, m.start() - 160):m.start()]
                    if not _near(tst["column"], ctx):
                        continue
                    if tst["test"].startswith("one-way") and "anova" not in ctx:
                        continue
                    if tst["test"].startswith("Kruskal") and "kruskal" not in ctx:
                        continue
                    bad, rep = _off(m.group(m.lastindex), tst["stat"])
                    if bad:
                        pr = p_value(tst["test"], tst["stat"], tst["df1"], tst.get("df2"))
                        pm = re.search(r"[pP]\s*([<=>])\s*(0?\.\d+)", line[m.end():m.end() + 40])
                        flip = ""
                        if pr is not None and pm:
                            rep_sig = pm.group(1) == "<" or float(pm.group(2)) < 0.05
                            if rep_sig != (pr < 0.05):
                                flip = (f" Recomputed P = {pr:.3g}: the significance at 0.05 FLIPS relative to the "
                                        f"reported P {pm.group(1)} {pm.group(2)}; say so in the text.")
                        out.append({"loc": loc, "column": tst["column"], "pair": tst["test"], "reported": rep,
                                    "recomputed": round(tst["stat"], 4), "n_a": tst["n"], "n_b": "-", "missing_a": "-",
                                    "missing_b": "-", "kind": "test", "p_recomputed": pr, "flip": flip,
                                    "note": "reported test statistic does not match the raw data (check the analysed "
                                            "subset, transformation or test variant; ask the author)" + flip})
            for c in [c for c in desc.get("correlations", []) if not c.get("group")]:
                for m in R_RE.finditer(line):
                    ctx = low[max(0, m.start() - 200):m.start()]
                    if not (_near(c["a"], ctx) and _near(c["b"], ctx)):
                        continue
                    bad, rep = _off(m.group(1), c["r"])
                    if bad:
                        out.append({"loc": loc, "column": f"{c['a']} ~ {c['b']}", "pair": "Pearson r", "reported": rep,
                                    "recomputed": round(c["r"], 4), "n_a": c["n"], "n_b": "-", "missing_a": "-",
                                    "missing_b": "-", "kind": "test",
                                    "note": "reported correlation does not match the raw data; ask the author"})
    return out


DIFF_RE = re.compile(r"(?P<a>[A-Za-z一-鿿][\w一-鿿-]*)\s+vs\.?\s+(?P<b>[A-Za-z一-鿿][\w一-鿿-]*)"
                     r"[^\n]{0,40}?mean\s*diff(?:erence)?\s*[=:]\s*(?P<v>[-−]?\d+(?:\.\d+)?)", re.I)


def cross_check(desc, texts):
    """texts: list of (loc, text). Returns list of conflict dicts."""
    conflicts = []
    for loc, t in texts:
        for m in DIFF_RE.finditer(t):
            a, b = m.group("a").lower(), m.group("b").lower()
            rep = float(m.group("v").replace("−", "-"))
            dec = len(m.group("v").split(".")[1]) if "." in m.group("v") else 0
            for s in desc["stats"]:
                gl = {g.lower(): d for g, d in s["groups"].items()}
                if a in gl and b in gl:
                    comp = gl[a]["mean"] - gl[b]["mean"]
                    col_hint = s["column"].lower()
                    near = t[max(0, m.start() - 400):m.start()].lower()
                    if col_hint not in near and len(desc["stats"]) > 1:
                        continue
                    if abs(comp - rep) > 0.5 * 10 ** (-dec) + 1e-9:
                        conflicts.append({"loc": loc, "column": s["column"], "pair": f"{a} vs {b}", "reported": rep,
                                          "recomputed": round(comp, 6), "n_a": gl[a]["n"], "n_b": gl[b]["n"],
                                          "missing_a": gl[a]["missing"], "missing_b": gl[b]["missing"],
                                          "note": "reported mean difference does not match the raw data "
                                                  "(check exclusions/imputation; ask the author)"})
    return conflicts


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    path = sys.argv[1]
    g = sys.argv[sys.argv.index("--group") + 1] if "--group" in sys.argv else None
    txt = open(path, encoding="utf-8", errors="replace").read()
    rows = list(csv.reader(io.StringIO(txt), delimiter="\t" if path.endswith(".tsv") else ","))
    d = describe(rows, g)
    if d is None:
        print("no numeric/grouped data found")
    elif "--json" in sys.argv:
        print(json.dumps(d, indent=1))
    else:
        print(to_markdown(d, path))
