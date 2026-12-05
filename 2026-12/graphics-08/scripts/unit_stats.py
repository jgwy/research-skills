#!/usr/bin/env python3
"""Collapse rows to independent units, summarise per group, write tables, a ledger and the figure(s).

One command does the deterministic work of a sample-count / error-bar case:
  rows -> (exclusions, missing values) -> one value per independent unit -> per-group n, mean, SD, SEM, 95% t CI
  -> optional paired contrast -> tables with the case's own column names -> PNG/PDF/SVG figure with n and the
  error-bar definition written on it.
Run with --probe first to list columns, distinct counts and missing/flag values of an unfamiliar CSV.
"""
import argparse
import csv
import json
import math
import statistics
import sys
from pathlib import Path

T975 = (12.7062, 4.30265, 3.18245, 2.77645, 2.57058, 2.44691, 2.36462, 2.30600, 2.26216, 2.22814,
        2.20099, 2.17881, 2.16037, 2.14479, 2.13145, 2.11991, 2.10982, 2.10092, 2.09302, 2.08596,
        2.07961, 2.07387, 2.06866, 2.06390, 2.05954, 2.05553, 2.05183, 2.04841, 2.04523, 2.04227)
MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "--"}
ERROR_TEXT = {"sd": "mean ± SD (sample SD, n−1)", "sem": "mean ± SEM (SD/√n)",
              "ci95": "mean ± 95% CI (t, n−1 df)", "none": "mean"}


def t975(df):
    if df <= len(T975):
        return T975[df - 1]
    try:
        from scipy import stats
        return float(stats.t.ppf(0.975, df))
    except Exception:
        z = 1.959963984540054
        return z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)


def describe(values, error):
    n = len(values)
    out = {"n": n, "mean": statistics.mean(values) if n else None, "sd": None, "sem": None,
           "ci95_low": None, "ci95_high": None, "median": statistics.median(values) if n else None,
           "min": min(values) if n else None, "max": max(values) if n else None}
    if n >= 2:
        sd = statistics.stdev(values)
        sem = sd / math.sqrt(n)
        h = t975(n - 1) * sem
        out.update(sd=sd, sem=sem, ci95_low=out["mean"] - h, ci95_high=out["mean"] + h)
    half = {"sd": out["sd"], "sem": out["sem"],
            "ci95": None if out["ci95_low"] is None else out["mean"] - out["ci95_low"], "none": None}[error]
    out["err_low"] = None if half is None else out["mean"] - half
    out["err_high"] = None if half is None else out["mean"] + half
    return out


def read_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(fh, dialect=dialect)
        rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in reader]
        return reader.fieldnames and [f.strip() for f in reader.fieldnames], rows


def probe(path):
    cols, rows = read_rows(path)
    print(f"{path}: {len(rows)} rows, columns: {cols}")
    for c in cols:
        vals = [r.get(c, "") for r in rows]
        distinct = sorted(set(vals))
        miss = sum(v.lower() in MISSING for v in vals)
        numeric = sum(_isnum(v) for v in vals)
        show = distinct[:12] if len(distinct) <= 12 else distinct[:8] + ["..."]
        print(f"  {c}: distinct={len(distinct)} numeric={numeric} missing={miss} values={show}")


def _isnum(v):
    try:
        return math.isfinite(float(v))
    except ValueError:
        return False


def parse_keep(specs):
    keep = []
    for s in specs:
        col, _, allowed = s.partition("=")
        keep.append((col, set(allowed.split("|"))))
    return keep


def collapse(args):
    cols, rows = read_rows(args.input)
    need = [args.group, args.unit, *args.unit_context, *args.nest]
    need += [args.value] if args.value else list(args.count)
    need += [c for c, _ in parse_keep(args.keep)]
    missing_cols = [c for c in need if c not in cols]
    if missing_cols:
        sys.exit(f"columns not found: {missing_cols}; available: {cols}")
    log = {"rows_read": len(rows), "excluded": [], "missing_value": []}
    groups = {}
    for i, r in enumerate(rows, 2):
        g = r[args.group]
        bad = [f"{c}={r[c]}" for c, ok in parse_keep(args.keep) if r[c] not in ok]
        uid = "/".join([r[c] for c in args.unit_context] + [r[args.unit]])
        tag = {"line": i, "group": g, "unit": uid}
        if bad:
            log["excluded"].append(tag | {"reason": ",".join(bad)})
            continue
        if args.value:
            raw = r[args.value]
            if raw.lower() in MISSING or not _isnum(raw):
                log["missing_value"].append(tag | {"raw": raw})
                continue
            obs = float(raw)
        else:
            num, den = r[args.count[0]], r[args.count[1]]
            if not (_isnum(num) and _isnum(den)):
                log["missing_value"].append(tag | {"raw": f"{num}/{den}"})
                continue
            obs = (float(num), float(den))
        if not r[args.unit]:
            sys.exit(f"line {i}: empty unit id")
        sub = "/".join(r[c] for c in args.nest)
        groups.setdefault(g, {}).setdefault(uid, {}).setdefault(sub, []).append(obs)
    order = args.order or list(groups)
    for g in order:
        if g not in groups:
            print(f"WARNING: group '{g}' from --order has no usable rows", file=sys.stderr)
    extra = [g for g in groups if g not in order]
    if extra:
        print(f"WARNING: groups not in --order (kept at end): {extra}", file=sys.stderr)
        order = order + extra
    red = {"mean": statistics.mean, "median": statistics.median, "sum": sum}[args.within]
    summary = []
    for g in order:
        units = []
        for uid, subs in groups.get(g, {}).items():
            obs = [o for v in subs.values() for o in v]
            keyparts = dict(zip([*args.unit_context, args.unit], uid.split("/")))
            if args.count:
                num, den = sum(o[0] for o in obs), sum(o[1] for o in obs)
                val = args.scale * num / den if den else None
                units.append({**keyparts, "group": g, "unit": uid, "value": val, "n_obs": len(obs),
                              "numerator": num, "denominator": den})
            else:
                if args.nest:  # reduce the finer level first (e.g. cells -> field), then fields -> unit
                    vals = [red(v) for v in subs.values()]
                    units.append({**keyparts, "group": g, "unit": uid, "value": red(vals), "n_obs": len(obs),
                                  "n_sub": len(subs)})
                else:
                    units.append({**keyparts, "group": g, "unit": uid, "value": red(obs), "n_obs": len(obs)})
        vals = [u["value"] for u in units if u["value"] is not None]
        d = describe(vals, args.error)
        summary.append({"group": g, **d, "n_obs": sum(u["n_obs"] for u in units),
                        "numerator": sum(u.get("numerator", 0) for u in units) if args.count else None,
                        "denominator": sum(u.get("denominator", 0) for u in units) if args.count else None,
                        "units": units})
    return summary, log


def contrast(summary, first, second, error):
    look = {s["group"]: {u["unit"]: u["value"] for u in s["units"]} for s in summary}
    if first not in look or second not in look:
        sys.exit(f"--contrast groups must be among {list(look)}")
    a, b = look[first], look[second]
    ids = sorted(a.keys() & b.keys())
    diffs = [b[i] - a[i] for i in ids]
    d = describe(diffs, error)
    return {"direction": f"{second} minus {first}", "paired_n": len(ids), **{k: d[k] for k in
            ("mean", "sd", "sem", "ci95_low", "ci95_high", "err_low", "err_high")},
            "differences": dict(zip(ids, diffs)),
            f"unmatched_{first}": sorted(a.keys() - b.keys()), f"unmatched_{second}": sorted(b.keys() - a.keys())}


def write_table(path, records, mapping):
    """mapping 'out_name=field,...'; fields: group unit value n n_obs mean sd sem ci95_low ci95_high err_low
    err_high median min max numerator denominator n_sub, plus (unit table) each ID column by its source name."""
    pairs = [m.split("=", 1) if "=" in m else (m, m) for m in mapping.split(",")]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([o for o, _ in pairs])
        for r in records:
            row = []
            for _, f in pairs:
                v = r.get(f)
                row.append("" if v is None else (f"{v:.{args_digits}g}" if isinstance(v, float) else v))
            w.writerow(row)


args_digits = 10


def plot(summary, con, args):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    matplotlib.rcParams.update({"svg.fonttype": "none", "pdf.fonttype": 42, "font.size": args.font_size,
                                "font.family": "sans-serif",
                                "font.sans-serif": ["DejaVu Sans", "Arial", "Noto Sans CJK SC", "sans-serif"]})
    texts = " ".join(str(x) for x in [args.caption or "", args.ylabel or "", args.contrast_label or "",
                                       args.contrast_ylabel or "", *(args.panel_titles or []),
                                       *args.label_map.values(), *[s["group"] for s in summary]])
    if args.cjk or any("\u3000" <= ch <= "\u9fff" or "\uff00" <= ch <= "\uffef" for ch in texts):
        from matplotlib import font_manager
        have = {f.name for f in font_manager.fontManager.ttflist}
        wanted = ["Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei",
                  "WenQuanYi Micro Hei", "PingFang SC", "Hiragino Sans GB", "Heiti SC", "SimHei", "Microsoft YaHei",
                  "Arial Unicode MS"]
        found = [f for f in wanted if f in have]
        if not found:
            print("WARNING: no CJK font found; Chinese text may render as boxes. Try `fc-list :lang=zh`.",
                  file=sys.stderr)
        matplotlib.rcParams["font.sans-serif"] = found + ["DejaVu Sans"]
        matplotlib.rcParams["axes.unicode_minus"] = False
        if args.caption:
            args.caption = args.caption.replace("\u2212", "-")
    ncol = 2 if con and args.contrast_panel else 1
    width = args.width_cm / 2.54 if args.width_cm else max(3.2, 1.0 * len(summary) + 1.2) * (1.6 if ncol == 2 else 1)
    height = args.height_cm / 2.54 if args.height_cm else max(2.8, width * 0.78 if ncol == 1 else width * 0.55)
    fig, axes = plt.subplots(1, ncol, figsize=(width, height), layout="constrained",
                             gridspec_kw={"width_ratios": [2, 1]} if ncol == 2 else None)
    ax = axes[0] if ncol == 2 else axes
    colors = args.colors or ["#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8172B3", "#937860", "#DA8BC3"]
    pos = {}
    unmatched = set()
    if con:
        for k, v in con.items():
            if k.startswith("unmatched_"):
                unmatched.update(v)
    for i, s in enumerate(summary):
        c = colors[i % len(colors)]
        if s["n"] == 0:
            ax.text(i, 0, "no data", ha="center", va="bottom", fontsize=args.font_size - 1)
            continue
        if args.kind == "bar":
            ax.bar(i, s["mean"], width=0.6, color=c, alpha=0.35, edgecolor=c, linewidth=1, zorder=1)
        else:
            ax.hlines(s["mean"], i - 0.22, i + 0.22, color="black", linewidth=1.6, zorder=4)
        vals = [u for u in s["units"] if u["value"] is not None]
        k = len(vals)
        for j, u in enumerate(sorted(vals, key=lambda u: u["unit"])):
            x = i + (0.26 * (j / (k - 1) - 0.5) if k > 1 and not args.paired else 0)
            hollow = args.paired and con and u["unit"] in unmatched
            ax.scatter(x, u["value"], s=22, color="white" if hollow else c, edgecolor=c if hollow else "black",
                       linewidth=1.0 if hollow else 0.5, zorder=5)
            pos.setdefault(u["unit"], []).append((i, x, u["value"]))
        if s["err_low"] is not None:
            ax.errorbar(i, s["mean"], yerr=[[s["mean"] - s["err_low"]], [s["err_high"] - s["mean"]]],
                        fmt="none", ecolor="black", elinewidth=1.2, capsize=4, zorder=6)
    if args.paired:
        for uid, pts in pos.items():
            pts.sort()
            for p, q in zip(pts, pts[1:]):
                if q[0] == p[0] + 1:
                    ax.plot([p[1], q[1]], [p[2], q[2]], color="0.55", linewidth=0.8, zorder=3)
    labels = [f"{args.label_map.get(s['group'], s['group'])}\n(n = {s['n']})" for s in summary]
    ax.set_xticks(range(len(summary)), labels)
    ax.set_xlim(-0.6, len(summary) - 0.4)
    ax.set_ylabel(args.ylabel or (args.value or "value"))
    if args.ylim:
        ax.set_ylim(*args.ylim)
    elif args.kind == "bar":
        lo = min([0] + [u["value"] for s in summary for u in s["units"] if u["value"] is not None]
                 + [s["err_low"] for s in summary if s["err_low"] is not None])
        ax.set_ylim(bottom=lo * 1.1 if lo < 0 else 0)
    ax.spines[["top", "right"]].set_visible(False)
    if args.panel_titles:
        ax.set_title(args.panel_titles[0], loc="left", fontsize=args.font_size)
    if ncol == 2:
        bx = axes[1]
        bx.axhline(0, color="0.6", linewidth=0.8, linestyle="--")
        diffs = list(con["differences"].values())
        k = len(diffs)
        for j, v in enumerate(sorted(diffs)):
            bx.scatter(0.26 * (j / (k - 1) - 0.5) if k > 1 else 0, v, s=18, color="0.45", zorder=3)
        if con["err_low"] is not None:
            bx.errorbar(0, con["mean"], yerr=[[con["mean"] - con["err_low"]], [con["err_high"] - con["mean"]]],
                        fmt="o", color="black", markersize=5, elinewidth=1.4, capsize=5, zorder=4)
        else:
            bx.plot(0, con["mean"], "o", color="black")
        bx.set_xticks([0], [f"{args.contrast_label or con['direction']}\n(paired n = {con['paired_n']})"])
        bx.set_xlim(-0.6, 0.6)
        bx.set_ylabel(args.contrast_ylabel or f"Difference ({args.ylabel or 'value'})")
        bx.spines[["top", "right"]].set_visible(False)
        if args.panel_titles and len(args.panel_titles) > 1:
            bx.set_title(args.panel_titles[1], loc="left", fontsize=args.font_size)
    if args.caption is not False:
        cap = args.caption or default_caption(summary, con, args)
        fs = max(6, args.font_size - 2)
        fig.text(0.0, -0.01, wrap_text(cap, fig.get_figwidth() * 72 / fs), ha="left", va="top", fontsize=fs)
    for f in args.figure:
        Path(f).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(f, dpi=args.dpi, bbox_inches="tight")
    plt.close(fig)


def wrap_text(text, width_em):
    """Greedy wrap where CJK characters count 1 em and other characters about 0.55 em."""
    import unicodedata
    lines, cur, w = [], "", 0.0
    tokens = []
    buf = ""
    for ch in text:
        wide = unicodedata.east_asian_width(ch) in "WF"
        if wide or ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    for tok in tokens:
        tw = sum(1.0 if unicodedata.east_asian_width(c) in "WF" else 0.55 for c in tok)
        if w + tw > width_em * 0.98 and cur.strip():
            lines.append(cur.rstrip())
            cur, w = ("" if tok == " " else tok), (0 if tok == " " else tw)
        else:
            cur += tok
            w += tw
    if cur.strip():
        lines.append(cur.rstrip())
    return "\n".join(lines)


def default_caption(summary, con, args):
    unit = args.unit_label or args.unit
    ns = ", ".join(f"{s['group']} n = {s['n']}" for s in summary)
    center = "Bar" if args.kind == "bar" else "Line"
    text = (f"Dots: one {unit} each ({args.within} of its technical observations). {center}: mean; error bars: "
            f"{ERROR_TEXT[args.error].replace('mean ± ', '')}. n = number of independent units, one {unit} each ({ns}).")
    if con:
        text += (f" Right: paired difference {con['direction']} over {con['paired_n']} complete pairs, "
                 f"{ERROR_TEXT[args.contrast_error or args.error]}.")
        um = sorted({x for k, v in con.items() if k.startswith("unmatched_") for x in v})
        if um and args.paired:
            text += f" Hollow dots: unmatched {unit} without a partner ({', '.join(um)}), not connected."
    return text


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input")
    p.add_argument("--probe", action="store_true", help="describe columns and exit")
    p.add_argument("--group")
    p.add_argument("--unit", help="independent unit ID column")
    p.add_argument("--unit-context", nargs="+", default=[], help="extra ID columns when unit IDs are local")
    p.add_argument("--value", help="numeric response column")
    p.add_argument("--nest", nargs="+", default=[], metavar="COLUMN",
                   help="intermediate level inside a unit (e.g. field within animal, slice within donor): observations are "
                        "reduced within each sub-level first, then sub-level values within the unit")
    p.add_argument("--count", nargs=2, metavar=("NUMERATOR", "DENOMINATOR"),
                   help="count columns; per unit sum both, then value = scale*num/den")
    p.add_argument("--scale", type=float, default=100.0, help="multiplier for --count proportions (100 = percent)")
    p.add_argument("--keep", nargs="+", default=[], metavar="COL=V1|V2",
                   help="keep only rows whose COL is one of the values (others logged as excluded)")
    p.add_argument("--within", choices=("mean", "median", "sum"), default="mean")
    p.add_argument("--error", choices=("sd", "sem", "ci95", "none"), default="sd")
    p.add_argument("--order", nargs="+")
    p.add_argument("--contrast", nargs=2, metavar=("FIRST", "SECOND"))
    p.add_argument("--contrast-error", choices=("sd", "sem", "ci95"))
    p.add_argument("--contrast-panel", action="store_true", help="draw the paired difference in a right panel")
    p.add_argument("--ledger", default="ledger.json")
    p.add_argument("--group-table")
    p.add_argument("--group-cols", default="group,n,mean,sd,sem,ci95_low,ci95_high")
    p.add_argument("--unit-table")
    p.add_argument("--unit-cols", default="group,unit,value,n_obs")
    p.add_argument("--figure", nargs="+", default=[])
    p.add_argument("--kind", choices=("bar", "points"), default="bar")
    p.add_argument("--paired", action="store_true", help="connect the same unit across adjacent groups")
    p.add_argument("--ylabel")
    p.add_argument("--ylim", nargs=2, type=float)
    p.add_argument("--unit-label")
    p.add_argument("--label", nargs="+", default=[], metavar="GROUP=LABEL")
    p.add_argument("--contrast-label")
    p.add_argument("--contrast-ylabel")
    p.add_argument("--panel-titles", nargs="+")
    p.add_argument("--caption", help="caption text under the figure; 'none' to omit")
    p.add_argument("--colors", nargs="+")
    p.add_argument("--width-cm", type=float)
    p.add_argument("--height-cm", type=float)
    p.add_argument("--font-size", type=float, help="default 8 pt, scaled up for wider figures")
    p.add_argument("--cjk", action="store_true", help="use a CJK font for Chinese labels")
    p.add_argument("--dpi", type=int, default=600)
    a = p.parse_args()
    if a.probe:
        probe(a.input)
        return
    if not (a.group and a.unit and (a.value or a.count)):
        p.error("--group, --unit and --value or --count are required (or use --probe)")
    a.label_map = dict(s.split("=", 1) for s in a.label)
    if a.font_size is None:  # keep text readable when the figure is printed at its stated width
        a.font_size = 8.0 if not a.width_cm else min(12.0, max(7.0, 8.0 + (a.width_cm - 8.5) * 0.35))
    if a.caption == "none":
        a.caption = False
    summary, log = collapse(a)
    con = contrast(summary, *a.contrast, a.contrast_error or a.error) if a.contrast else None
    if con and a.contrast_error:
        h = {"sd": con["sd"], "sem": con["sem"]}.get(a.contrast_error)
        if a.contrast_error == "ci95":
            con["err_low"], con["err_high"] = con["ci95_low"], con["ci95_high"]
        elif h is not None:
            con["err_low"], con["err_high"] = con["mean"] - h, con["mean"] + h
    ledger = {"input": str(a.input), "independent_unit": a.unit, "unit_key": [*a.unit_context, a.unit],
              "within_unit": a.within, "error_bar": ERROR_TEXT[a.error], "log": log,
              "groups": summary, "paired_contrast": con, "command": " ".join(sys.argv)}
    Path(a.ledger).parent.mkdir(parents=True, exist_ok=True)
    Path(a.ledger).write_text(json.dumps(ledger, ensure_ascii=False, indent=2))
    if a.group_table:
        write_table(a.group_table, summary, a.group_cols)
    if a.unit_table:
        write_table(a.unit_table, [u for s in summary for u in s["units"]], a.unit_cols)
    if a.figure:
        plot(summary, con, a)
    print(f"rows {log['rows_read']}, excluded {len(log['excluded'])}, missing values {len(log['missing_value'])}")
    for e in log["excluded"] + log["missing_value"]:
        print("  skipped:", json.dumps(e, ensure_ascii=False))
    for s in summary:
        f = lambda v: "NA" if v is None else f"{v:.6g}"
        print(f"{s['group']}: n={s['n']} (obs {s['n_obs']}) mean={f(s['mean'])} sd={f(s['sd'])} "
              f"sem={f(s['sem'])} ci95=[{f(s['ci95_low'])}, {f(s['ci95_high'])}]")
    if con:
        print(f"contrast {con['direction']}: paired n={con['paired_n']} mean={con['mean']:.6g} "
              f"ci95=[{con['ci95_low']}, {con['ci95_high']}] unmatched="
              f"{ {k: v for k, v in con.items() if k.startswith('unmatched')} }")
    print("wrote:", ", ".join([a.ledger] + [x for x in (a.group_table, a.unit_table) if x] + a.figure))


if __name__ == "__main__":
    main()
