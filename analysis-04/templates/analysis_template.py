#!/usr/bin/env python3
"""Analysis script template (dakit). Copy to /app/output/code/analysis.py and edit compute().
Runs on the Python stdlib; uses pandas/numpy only if importable. Prints an environment block and writes a JSON result.
Example: python3 analysis.py --data /input/table.csv --out /app/output/stats/analysis_results.json
"""
import argparse, csv, json, math, os, platform, random, statistics, sys, time

SEED = 20261119
random.seed(SEED)
MISSING = {"", "na", "n/a", "nan", "null", "none", "-", "--", "nd", "n.d.", "-999", "-9999"}


def env_block():
    env = {"python": sys.version.split()[0], "platform": platform.platform(), "seed": SEED}
    for m in ("numpy", "pandas", "scipy", "matplotlib"):
        try:
            env[m] = __import__(m).__version__
        except Exception:
            env[m] = None
    return env


def to_num(s):
    """Return float or None (missing code / non-numeric). Never turns missing into 0."""
    t = str(s).strip().replace(",", ".") if s is not None else ""
    if t.lower() in MISSING:
        return None
    try:
        return float(t)
    except ValueError:
        return None


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        delim = "\t" if sample.count("\t") > sample.count(",") else ","
        return list(csv.DictReader(f, delimiter=delim))


def compute(rows):
    """Replace with the case's computations. Keep every derived quantity with formula and unit."""
    cols = list(rows[0].keys()) if rows else []
    res = {"n_rows": len(rows), "columns": cols, "numeric_summary": {}}
    for c in cols:
        vals = [to_num(r[c]) for r in rows]
        xs = [v for v in vals if v is not None]
        if len(xs) >= max(3, 0.6 * len(rows)):
            res["numeric_summary"][c] = {"n": len(xs), "n_missing": len(vals) - len(xs), "mean": statistics.fmean(xs),
                                         "sd": statistics.stdev(xs) if len(xs) > 1 else None, "median": statistics.median(xs),
                                         "min": min(xs), "max": max(xs)}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect-rows", type=int)
    a = ap.parse_args()
    t0 = time.time()
    env = env_block()
    print("ENV", json.dumps(env))
    if not os.path.exists(a.data):
        print("ERROR input not found: %s" % a.data, file=sys.stderr)
        sys.exit(2)
    rows = read_rows(a.data)
    if not rows:
        print("ERROR empty table", file=sys.stderr)
        sys.exit(3)
    if a.expect_rows is not None and len(rows) != a.expect_rows:
        print("ERROR row count %d != expected %d" % (len(rows), a.expect_rows), file=sys.stderr)
        sys.exit(4)
    res = compute(rows)
    res.update(input=a.data, env=env, seconds=round(time.time() - t0, 3))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1, default=lambda o: None if isinstance(o, float) and math.isnan(o) else str(o))
    print("OK wrote %s (%d rows)" % (a.out, len(rows)))


if __name__ == "__main__":
    main()
