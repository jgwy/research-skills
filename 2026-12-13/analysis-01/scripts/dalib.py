"""dalib: stdlib-first helpers for reproducible research-data analysis (reading, parsing, profiling,
statistics, plotting, provenance). numpy/scipy/pandas/matplotlib are used only when importable; every
function has a pure-Python path so the kit runs on a bare interpreter.

Version: dakit 1.0.0
"""
import csv, hashlib, io, json, math, os, random, re, sqlite3, statistics, sys, time, unicodedata

KIT_VERSION = "dakit 1.0.0"

PURE = bool(os.environ.get("DA_PURE"))  # DA_PURE=1 forces the pure-Python paths (testing / broken installs)
try:  # optional accelerators / exact distributions
    if PURE:
        raise ImportError("DA_PURE")
    import scipy.stats as _ss  # noqa
    HAVE_SCIPY = True
except Exception:  # pragma: no cover
    _ss = None
    HAVE_SCIPY = False

# ----------------------------------------------------------------------------------------------
# environment / provenance
# ----------------------------------------------------------------------------------------------

def env_versions():
    out = {"python": sys.version.split()[0], "kit": KIT_VERSION, "sqlite": sqlite3.sqlite_version}
    for mod in ("numpy", "scipy", "pandas", "matplotlib", "statsmodels", "openpyxl", "xlrd"):
        try:
            m = __import__(mod)
            out[mod] = getattr(m, "__version__", "?")
        except Exception:
            out[mod] = None
    return out


def sha256_file(path, n=16):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:n] if n else h.hexdigest()


def clean_json(o):
    """Make an object JSON-safe (NaN/inf -> None, tuples -> lists, numbers rounded sanely)."""
    if isinstance(o, float):
        o = float(o)
        if math.isnan(o) or math.isinf(o):
            return None
        return float(repr(o)) if abs(o) >= 1e-12 or o == 0 else o
    if isinstance(o, dict):
        return {str(k): clean_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [clean_json(v) for v in o]
    if hasattr(o, "item") and not isinstance(o, (str, bytes)):
        try:
            return clean_json(o.item())
        except Exception:
            pass
    return o


def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean_json(obj), f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def append_log(path, record):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    record = dict(record)
    record.setdefault("utc", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(clean_json(record), ensure_ascii=False) + "\n")


def fmt(x, nd=4):
    if x is None:
        return "NA"
    if isinstance(x, float):
        if math.isnan(x):
            return "NA"
        if x != 0 and (abs(x) < 1e-3 or abs(x) >= 1e6):
            return "%.3e" % x
        return ("%." + str(nd + 1) + "g") % x if abs(x) >= 1 else ("%." + str(nd) + "f") % x
    return str(x)

# ----------------------------------------------------------------------------------------------
# text / table reading
# ----------------------------------------------------------------------------------------------
MOJIBAKE = re.compile(r"(Ã.|Â.|Î¼|Âµ|â€|ï»¿|锟斤拷|�)")
ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin-1")


def read_text(path):
    raw = open(path, "rb").read()
    meta = {"bytes": len(raw), "bom": raw[:3] == b"\xef\xbb\xbf"}
    for enc in ENCODINGS:
        try:
            txt = raw.decode(enc)
            meta["encoding"] = "utf-8" if (enc == "utf-8-sig" and not meta["bom"]) else enc
            break
        except UnicodeDecodeError:
            continue
    meta["mojibake_hits"] = len(MOJIBAKE.findall(txt))
    meta["crlf"] = "\r\n" in txt
    return txt, meta


def sniff_delimiter(sample):
    lines = [l for l in sample.splitlines() if l.strip()][:30]
    best, best_score = ",", -1
    for d in (",", "\t", ";", "|"):
        counts = [len(next(csv.reader([l], delimiter=d))) for l in lines]
        if not counts:
            continue
        mode = max(set(counts), key=counts.count)
        score = counts.count(mode) * (mode > 1) * (1 + 0.01 * mode)
        if score > best_score:
            best, best_score = d, score
    return best


def _looks_numeric_row(row):
    vals = [c for c in row if c.strip()]
    return vals and sum(1 for c in vals if parse_num(c)[1] == "num") >= max(1, int(0.8 * len(vals)))


def read_table(path, sheet=None, header="auto"):
    """Return (columns, rows[list of list of str], meta). Supports csv/tsv/txt/data, xlsx/xls, json."""
    ext = os.path.splitext(path)[1].lower()
    meta = {"path": path, "format": ext.lstrip(".")}
    rows = None
    if ext in (".xlsx", ".xlsm", ".xls"):
        rows = _read_excel(path, sheet, meta)
    elif ext == ".json":
        obj = read_json(path)
        if isinstance(obj, dict):
            for k in ("data", "rows", "records", "table"):
                if isinstance(obj.get(k), list):
                    if obj.get("columns") and obj[k] and isinstance(obj[k][0], list):
                        return [str(c) for c in obj["columns"]], [[_s(v) for v in r] for r in obj[k]], meta
                    obj = obj[k]
                    break
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            cols = []
            for r in obj:
                for k in r:
                    if k not in cols:
                        cols.append(k)
            return cols, [[_s(r.get(c)) for c in cols] for r in obj], meta
        raise ValueError("JSON is not a table (list of records or {columns,data})")
    else:
        txt, tmeta = read_text(path)
        meta.update(tmeta)
        lines = txt.splitlines()
        # skip leading comment lines
        skipped = 0
        while lines and lines[0].lstrip().startswith("#"):
            lines.pop(0)
            skipped += 1
        meta["comment_lines_skipped"] = skipped
        delim = sniff_delimiter("\n".join(lines[:50]))
        meta["delimiter"] = delim
        rows = list(csv.reader(lines, delimiter=delim))
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return [], [], meta
    width = max(len(r) for r in rows)
    meta["ragged_rows"] = sum(1 for r in rows if len(r) != width)
    rows = [list(r) + [""] * (width - len(r)) for r in rows]
    has_header = (not _looks_numeric_row(rows[0])) if header == "auto" else bool(header)
    if has_header:
        cols = [c.strip() or "col%d" % (i + 1) for i, c in enumerate(rows[0])]
        rows = rows[1:]
    else:
        cols = ["col%d" % (i + 1) for i in range(width)]
    meta["header_detected"] = has_header
    # de-duplicate column names
    seen = {}
    for i, c in enumerate(cols):
        if c in seen:
            seen[c] += 1
            cols[i] = "%s__%d" % (c, seen[c])
        else:
            seen[c] = 0
    meta["n_rows"], meta["n_cols"] = len(rows), len(cols)
    return cols, rows, meta


def _s(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return repr(v)
    return str(v)


def _read_excel(path, sheet, meta):
    try:
        import pandas as pd
        df = pd.read_excel(path, sheet_name=sheet or 0, header=None, dtype=object)
        meta["engine"] = "pandas"
        return [["" if (v is None or (isinstance(v, float) and math.isnan(v))) else _s(v) for v in r]
                for r in df.values.tolist()]
    except Exception as e:
        meta["pandas_error"] = str(e)[:200]
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
        meta["engine"] = "openpyxl"
        meta["sheets"] = wb.sheetnames
        return [[_s(v) for v in r] for r in ws.iter_rows(values_only=True)]
    except Exception as e:
        raise ValueError("cannot read spreadsheet %s: %s (convert with libreoffice --headless --convert-to csv)"
                         % (path, e))

# ----------------------------------------------------------------------------------------------
# value parsing
# ----------------------------------------------------------------------------------------------
MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "---", ".", "?", "missing", "nd", "n.d.",
                  "not detected", "not measured", "nm", "n.m.", "#n/a", "#value!", "#div/0!", "未检测",
                  "缺失", "无", "\u2013", "n.r.", "not reported", "未检出"}
SENTINELS = {-999.0, -9999.0, -99.0, 9999.0, 99999.0, -99999.0, 999999.0, -1e30, 1e30}
_NUM = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
_SCI_X = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*[x×\*]\s*10\s*\^?\s*\(?([+-]?\d+)\)?$")
_LEAD = re.compile(r"^([<>]=?|≤|≥)\s*(.+)$")
_LABEL = re.compile(r"^[A-Za-z]{1,3}=([+-]?\d+(?:\.\d+)?)$")
_UNIT_TAIL = re.compile(r"^([+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-zµμ%‰/°][\wµμ/%°\.\-\^²³]*)$")


def norm_text(s):
    s = unicodedata.normalize("NFKC", str(s))
    s = s.replace("−", "-").replace("–", "-").replace(" ", " ").replace(" ", " ")
    return s.strip()


def parse_num(raw, decimal_comma=None, extra_missing=(), sentinels=None):
    """Parse one cell. Returns (value_or_None, kind, info).
    kind: num | missing | sentinel | censored_lt | censored_gt | num_unit | text
    The raw string is never lost: callers keep it next to the parsed value."""
    if raw is None:
        return None, "missing", {}
    s = norm_text(raw)
    low = s.lower()
    if low in MISSING_TOKENS or low in {t.lower() for t in extra_missing}:
        return None, "missing", {"token": s}
    m = _LEAD.match(s)
    if m:
        v, k, inf = parse_num(m.group(2), decimal_comma)
        if v is not None:
            return None, "censored_lt" if m.group(1) in ("<", "<=", "≤") else "censored_gt", {"limit": v, "token": s}
    t = s.replace(" ", "")
    info0 = {}
    m = _LABEL.match(t)
    if m:  # "k=3", "K = 3": a number written with its label
        t = m.group(1)
        info0["label_stripped"] = s
    # thousands / decimal comma handling
    if "," in t:
        if decimal_comma is False:
            if re.match(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$", t):
                t = t.replace(",", "")
        elif decimal_comma or re.match(r"^[+-]?0,\d+$", t) or (re.match(r"^[+-]?\d+,\d+$", t) and not re.match(r"^[+-]?\d{1,3},\d{3}$", t)):
            t = t.replace(",", ".")  # leading "0," can only be a decimal comma
        elif re.match(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$", t):
            if re.match(r"^[+-]?\d{1,3},\d{3}$", t):  # "4,250": thousands or decimal - cannot be told from the cell
                info0["ambiguous_comma"] = {"as_thousands": float(t.replace(",", "")), "as_decimal": float(t.replace(",", "."))}
            t = t.replace(",", "")
    if _NUM.match(t):
        v = float(t)
        sset = SENTINELS if sentinels is None else set(sentinels)
        if v in sset:
            return None, "sentinel", {"value": v}
        return v, "num", info0
    m = _SCI_X.match(t)
    if m:
        return float(m.group(1)) * 10 ** int(m.group(2)), "num", {"sci_text": s}
    m = _UNIT_TAIL.match(s)
    if m:
        try:
            return float(m.group(1).replace(",", ".")), "num_unit", {"unit": m.group(2)}
        except ValueError:
            pass
    return None, "text", {}


def decimals_of(raw):
    s = norm_text(raw).replace(",", ".")
    m = re.match(r"^[+-]?\d*\.(\d+)", s)
    return len(m.group(1)) if m else 0


def to_float_list(values):
    out = []
    for v in values:
        x, k, _ = parse_num(v) if isinstance(v, str) else ((float(v), "num", {}) if v is not None else (None, "missing", {}))
        if x is not None and not (isinstance(x, float) and math.isnan(x)):
            out.append(x)
    return out

# ----------------------------------------------------------------------------------------------
# descriptive statistics
# ----------------------------------------------------------------------------------------------

def quantile(xs, q):
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return None
    h = (n - 1) * q
    lo = math.floor(h)
    hi = min(lo + 1, n - 1)
    return s[lo] + (h - lo) * (s[hi] - s[lo])


def skewness(xs):
    n = len(xs)
    if n < 3:
        return None
    m = sum(xs) / n
    m2 = sum((x - m) ** 2 for x in xs) / n
    m3 = sum((x - m) ** 3 for x in xs) / n
    if m2 == 0:
        return 0.0
    g1 = m3 / m2 ** 1.5
    return g1 * math.sqrt(n * (n - 1)) / (n - 2)


def kurtosis_excess(xs):
    n = len(xs)
    if n < 4:
        return None
    m = sum(xs) / n
    m2 = sum((x - m) ** 2 for x in xs) / n
    m4 = sum((x - m) ** 4 for x in xs) / n
    if m2 == 0:
        return 0.0
    g2 = m4 / m2 ** 2 - 3
    return ((n + 1) * g2 + 6) * (n - 1) / ((n - 2) * (n - 3))


def describe(xs, conf=0.95):
    xs = [float(x) for x in xs]
    n = len(xs)
    d = {"n": n}
    if n == 0:
        return d
    mean = sum(xs) / n
    d.update(mean=mean, min=min(xs), max=max(xs), median=quantile(xs, .5), q1=quantile(xs, .25),
             q3=quantile(xs, .75))
    d["iqr"] = d["q3"] - d["q1"]
    med = d["median"]
    d["mad"] = quantile([abs(x - med) for x in xs], .5)
    if n > 1:
        sd = statistics.stdev(xs)
        d.update(sd=sd, sem=sd / math.sqrt(n), cv=(sd / mean if mean else None))
        tcrit = t_ppf(1 - (1 - conf) / 2, n - 1)
        d["mean_ci"] = [mean - tcrit * d["sem"], mean + tcrit * d["sem"]]
        d["ci_level"] = conf
    d["skew"] = skewness(xs)
    d["kurtosis_excess"] = kurtosis_excess(xs)
    return d


def outlier_flags(xs, k=1.5, z=3.5):
    """Tukey fences and robust (MAD) z-scores; returns dict with fence values and index lists."""
    if len(xs) < 4:
        return {"n": len(xs), "note": "too few values"}
    q1, q3 = quantile(xs, .25), quantile(xs, .75)
    iqr = q3 - q1
    lo, hi = q1 - k * iqr, q3 + k * iqr
    lo3, hi3 = q1 - 3 * iqr, q3 + 3 * iqr
    med = quantile(xs, .5)
    mad = quantile([abs(x - med) for x in xs], .5)
    rz = [(0.6745 * (x - med) / mad) if mad else 0.0 for x in xs]
    return {"q1": q1, "q3": q3, "iqr": iqr, "fence_lo": lo, "fence_hi": hi,
            "tukey_idx": [i for i, x in enumerate(xs) if x < lo or x > hi],
            "extreme_idx": [i for i, x in enumerate(xs) if x < lo3 or x > hi3],
            "robust_z_idx": [i for i, v in enumerate(rz) if abs(v) > z], "median": med, "mad": mad}

# ----------------------------------------------------------------------------------------------
# distributions (scipy when present; the pure-Python paths are used only without scipy or with DA_PURE=1)
# ----------------------------------------------------------------------------------------------

def norm_cdf(x):
    return 0.5 * math.erfc(-x / math.sqrt(2))


def norm_ppf(p):
    if p <= 0 or p >= 1:
        raise ValueError("p out of range")
    lo, hi = -40.0, 40.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if norm_cdf(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3e-16, 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > FPMIN else FPMIN)
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d; d = FPMIN if abs(d) < FPMIN else d
        c = 1 + aa / c; c = FPMIN if abs(c) < FPMIN else c
        d = 1 / d; h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d; d = FPMIN if abs(d) < FPMIN else d
        c = 1 + aa / c; c = FPMIN if abs(c) < FPMIN else c
        d = 1 / d; de = d * c; h *= de
        if abs(de - 1) < EPS:
            break
    return h


def betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def gammainc_lower(a, x):
    return _gammainc(a, x)[0]


def _gammainc(a, x):
    """(lower, upper) regularised incomplete gamma; each tail is computed directly where it is the small one."""
    if x <= 0:
        return 0.0, 1.0
    if x < a + 1:
        ap, s, d = a, 1 / a, 1 / a
        for _ in range(1000):
            ap += 1; d *= x / ap; s += d
            if abs(d) < abs(s) * 1e-15:
                break
        lo = s * math.exp(-x + a * math.log(x) - math.lgamma(a))
        return lo, 1 - lo
    b, c, d = x + 1 - a, 1e300, 1 / (x + 1 - a)
    h = d
    for i in range(1, 1000):
        an = -i * (i - a); b += 2
        d = an * d + b; d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c; c = 1e-300 if abs(c) < 1e-300 else c
        d = 1 / d; de = d * c; h *= de
        if abs(de - 1) < 1e-15:
            break
    up = math.exp(-x + a * math.log(x) - math.lgamma(a)) * h
    return 1 - up, up


def t_sf(t, df):
    """P(T > t)."""
    if HAVE_SCIPY:
        return float(_ss.t.sf(t, df))
    x = df / (df + t * t)
    p = 0.5 * betainc(df / 2, 0.5, x)
    return p if t > 0 else 1 - p


def t_ppf(p, df):
    if HAVE_SCIPY:
        return float(_ss.t.ppf(p, df))
    lo, hi = -1e3, 1e3
    for _ in range(200):
        mid = (lo + hi) / 2
        if 1 - t_sf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def f_sf(f, d1, d2):
    if HAVE_SCIPY:
        return float(_ss.f.sf(f, d1, d2))
    if f <= 0:
        return 1.0
    return betainc(d2 / 2, d1 / 2, d2 / (d2 + d1 * f))


def chi2_sf(x, df):
    if HAVE_SCIPY:
        return float(_ss.chi2.sf(x, df))
    return _gammainc(df / 2, x / 2)[1]


def fmtp(p):
    """p formatting: exact (2 significant digits) when scipy computed it; floor only for underflow or pure-Python tails."""
    if p is None:
        return "NA"
    if p == 0:
        return "<1e-300 (underflow)"
    if p < 1e-15 and not HAVE_SCIPY:
        return "<1e-15"
    if p < 1e-4:
        return "%.2g" % p
    return fmt(p)


def dunn(groups, names):
    """Dunn (1964) pairwise rank test using the pooled Kruskal-Wallis ranks, tie-corrected; Holm-adjusted."""
    allv = [x for g in groups for x in g]
    N = len(allv)
    r, ties = ranks(allv)
    tie = sum(t ** 3 - t for t in ties) / (12.0 * (N - 1)) if N > 1 else 0
    mr, pos = [], 0
    for g in groups:
        mr.append(sum(r[pos:pos + len(g)]) / len(g))
        pos += len(g)
    out = []
    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            se = math.sqrt((N * (N + 1) / 12.0 - tie) * (1.0 / len(groups[i]) + 1.0 / len(groups[j])))
            z = (mr[i] - mr[j]) / se if se else 0.0
            out.append({"a": names[i], "b": names[j], "z": z, "p": 2 * (1 - norm_cdf(abs(z)))})
    adj = p_adjust([o["p"] for o in out], "holm")
    for o, pa in zip(out, adj):
        o["p_holm"] = pa
    return out


def p2(p):
    """Two-sided p from a z or t statistic helper already computed elsewhere; clamps to [0,1]."""
    return max(0.0, min(1.0, p))

# ----------------------------------------------------------------------------------------------
# assumption checks
# ----------------------------------------------------------------------------------------------

def normality(xs):
    """Shapiro-Wilk (scipy) when available, else D'Agostino-Pearson K^2 (n>=8) computed here."""
    n = len(xs)
    if n < 3:
        return {"test": None, "n": n, "note": "n<3: normality not testable"}
    if len(set(xs)) == 1:
        return {"test": None, "n": n, "note": "constant values"}
    if HAVE_SCIPY and n <= 5000:
        w, p = _ss.shapiro(xs)
        return {"test": "Shapiro-Wilk", "W": float(w), "p": float(p), "n": n}
    if n < 8:
        return {"test": None, "n": n, "note": "n<8 and scipy missing: no normality test"}
    b2 = kurtosis_excess(xs)
    # D'Agostino skewness test
    m = sum(xs) / n
    m2 = sum((x - m) ** 2 for x in xs) / n
    m3 = sum((x - m) ** 3 for x in xs) / n
    m4 = sum((x - m) ** 4 for x in xs) / n
    g1 = m3 / m2 ** 1.5
    y = g1 * math.sqrt((n + 1) * (n + 3) / (6.0 * (n - 2)))
    beta2 = 3.0 * (n * n + 27 * n - 70) * (n + 1) * (n + 3) / ((n - 2.0) * (n + 5) * (n + 7) * (n + 9))
    W2 = -1 + math.sqrt(2 * (beta2 - 1))
    delta = 1 / math.sqrt(0.5 * math.log(W2))
    alpha = math.sqrt(2.0 / (W2 - 1))
    yy = y / alpha
    Zs = delta * math.log(yy + math.sqrt(yy * yy + 1))
    b2r = m4 / m2 ** 2
    E = 3.0 * (n - 1) / (n + 1)
    varb2 = 24.0 * n * (n - 2) * (n - 3) / ((n + 1.0) ** 2 * (n + 3) * (n + 5))
    xk = (b2r - E) / math.sqrt(varb2)
    sqrtbeta1 = 6.0 * (n * n - 5 * n + 2) / ((n + 7) * (n + 9)) * math.sqrt(6.0 * (n + 3) * (n + 5) / (n * (n - 2) * (n - 3)))
    A = 6.0 + 8.0 / sqrtbeta1 * (2.0 / sqrtbeta1 + math.sqrt(1 + 4.0 / sqrtbeta1 ** 2))
    term1 = 1 - 2 / (9.0 * A)
    denom = 1 + xk * math.sqrt(2 / (A - 4.0))
    term2 = math.copysign(((1 - 2.0 / A) / abs(denom)) ** (1 / 3.0), denom) if denom != 0 else float("nan")
    Zk = (term1 - term2) / math.sqrt(2 / (9.0 * A))
    K2 = Zs * Zs + Zk * Zk
    return {"test": "D'Agostino-Pearson K2 (scipy unavailable)", "K2": K2, "p": chi2_sf(K2, 2), "n": n,
            "skew": skewness(xs), "kurtosis_excess": b2}


def levene_bf(groups):
    """Brown-Forsythe (median-centred Levene) test for equal variances."""
    gs = [list(g) for g in groups if len(g) > 0]
    k = len(gs)
    N = sum(len(g) for g in gs)
    if k < 2 or N - k <= 0:
        return {"test": "Brown-Forsythe", "note": "not testable"}
    if HAVE_SCIPY:
        st, p = _ss.levene(*gs, center="median")
        return {"test": "Brown-Forsythe (Levene, median)", "W": float(st), "p": float(p), "df": [k - 1, N - k]}
    z = [[abs(x - quantile(g, .5)) for x in g] for g in gs]
    zbar = [sum(zi) / len(zi) for zi in z]
    zall = sum(sum(zi) for zi in z) / N
    num = (N - k) * sum(len(zi) * (zb - zall) ** 2 for zi, zb in zip(z, zbar))
    den = (k - 1) * sum(sum((v - zb) ** 2 for v in zi) for zi, zb in zip(z, zbar))
    W = num / den if den else float("inf")
    return {"test": "Brown-Forsythe (Levene, median)", "W": W, "p": f_sf(W, k - 1, N - k), "df": [k - 1, N - k]}

# ----------------------------------------------------------------------------------------------
# tests and effect sizes
# ----------------------------------------------------------------------------------------------

def _mean(x):
    return sum(x) / len(x)


def _var(x):
    return statistics.variance(x) if len(x) > 1 else 0.0


def welch_t(a, b, conf=0.95):
    na, nb = len(a), len(b)
    va, vb = _var(a), _var(b)
    se = math.sqrt(va / na + vb / nb)
    diff = _mean(a) - _mean(b)
    df = (va / na + vb / nb) ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)) if se > 0 else na + nb - 2
    t = diff / se if se > 0 else float("inf")
    p = 2 * t_sf(abs(t), df)
    tc = t_ppf(1 - (1 - conf) / 2, df)
    return {"test": "Welch t-test", "t": t, "df": df, "p": p2(p), "mean_diff": diff,
            "diff_ci": [diff - tc * se, diff + tc * se], "ci_level": conf}


def student_t(a, b, conf=0.95):
    na, nb = len(a), len(b)
    sp2 = ((na - 1) * _var(a) + (nb - 1) * _var(b)) / (na + nb - 2)
    se = math.sqrt(sp2 * (1 / na + 1 / nb))
    diff = _mean(a) - _mean(b)
    df = na + nb - 2
    t = diff / se if se else float("inf")
    tc = t_ppf(1 - (1 - conf) / 2, df)
    return {"test": "Student t-test (pooled)", "t": t, "df": df, "p": p2(2 * t_sf(abs(t), df)), "mean_diff": diff,
            "diff_ci": [diff - tc * se, diff + tc * se], "ci_level": conf}


def paired_t(a, b, conf=0.95):
    d = [x - y for x, y in zip(a, b)]
    n = len(d)
    md, sd = _mean(d), statistics.stdev(d)
    se = sd / math.sqrt(n)
    t = md / se if se else float("inf")
    tc = t_ppf(1 - (1 - conf) / 2, n - 1)
    return {"test": "paired t-test", "t": t, "df": n - 1, "p": p2(2 * t_sf(abs(t), n - 1)), "mean_diff": md,
            "diff_ci": [md - tc * se, md + tc * se], "dz": md / sd if sd else None}


def wilcoxon_signed(d):
    d = [x for x in d if x != 0]
    n = len(d)
    if n == 0:
        return {"test": "Wilcoxon signed-rank", "note": "all differences zero"}
    if HAVE_SCIPY:
        r = _ss.wilcoxon(d)
        p, meth = float(r.pvalue), "scipy"
    else:
        rk, ties = ranks([abs(x) for x in d])
        Wp = sum(r_ for r_, x in zip(rk, d) if x > 0)
        mu = n * (n + 1) / 4
        sd = math.sqrt(n * (n + 1) * (2 * n + 1) / 24 - sum(t ** 3 - t for t in ties) / 48)
        if n <= (13 if ties else 50):  # exact null distribution of W+ (doubled ranks, so mid-ranks stay integers)
            w2, cnt = [int(round(2 * x)) for x in rk], {0: 1}
            for w in w2:
                new = dict(cnt)
                for k, c in cnt.items():
                    new[k + w] = new.get(k + w, 0) + c
                cnt = new
            t2 = int(round(2 * Wp))
            lo, hi = sum(c for k, c in cnt.items() if k <= t2), sum(c for k, c in cnt.items() if k >= t2)
            p, meth = min(1.0, 2 * min(lo, hi) / 2 ** n), "exact"
        else:
            z = (Wp - mu) / sd if sd else 0
            p, meth = math.erfc(abs(z) / math.sqrt(2)), "normal approximation, tie-corrected"
    rk, _ = ranks([abs(x) for x in d])
    Wp = sum(r_ for r_, x in zip(rk, d) if x > 0)
    Wm = sum(r_ for r_, x in zip(rk, d) if x < 0)
    return {"test": "Wilcoxon signed-rank", "W_plus": Wp, "W_minus": Wm, "p": p2(p), "method": meth, "n_nonzero": n,
            "matched_pairs_rank_biserial": (Wp - Wm) / (Wp + Wm) if (Wp + Wm) else None}


def ranks(xs):
    idx = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    ties = []
    while i < len(idx):
        j = i
        while j + 1 < len(idx) and xs[idx[j + 1]] == xs[idx[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            r[idx[k]] = avg
        if j > i:
            ties.append(j - i + 1)
        i = j + 1
    return r, ties


_MWU = {}


def _mwu_counts(m, n):
    """Number of arrangements for every U = 0..m*n (Gaussian binomial coefficients), cached."""
    if (m, n) not in _MWU:
        f = [1] + [0] * (m * n)
        for i in range(1, m + 1):
            for k in range(m * n, n + i - 1, -1):
                f[k] -= f[k - n - i]
            for k in range(i, m * n + 1):
                f[k] += f[k - i]
        _MWU[(m, n)] = f
    return _MWU[(m, n)]


def mann_whitney(a, b):
    na, nb = len(a), len(b)
    if HAVE_SCIPY:
        res = _ss.mannwhitneyu(a, b, alternative="two-sided")
        U, p, meth = float(res.statistic), float(res.pvalue), "scipy auto"
    else:
        r, ties = ranks(list(a) + list(b))
        U = sum(r[:na]) - na * (na + 1) / 2
        N = na + nb
        tie = sum(t ** 3 - t for t in ties)
        if min(na, nb) <= 8 and not ties:  # same rule as scipy method="auto"
            cnt = _mwu_counts(min(na, nb), max(na, nb))
            p, meth = min(1.0, 2 * sum(cnt[int(max(U, na * nb - U)):]) / math.comb(N, na)), "exact"
        else:
            sd = math.sqrt(na * nb / 12 * ((N + 1) - tie / (N * (N - 1))))
            z = (max(U, na * nb - U) - na * nb / 2 - 0.5) / sd if sd else 0
            p, meth = min(1.0, math.erfc(z / math.sqrt(2))), "normal approx, tie+continuity corrected"
    rbc = 2 * U / (na * nb) - 1  # rank-biserial: P(a>b)-P(a<b)
    return {"test": "Mann-Whitney U", "U": U, "p": p2(p), "method": meth, "rank_biserial": rbc,
            "prob_superiority": U / (na * nb), "median_diff_hodges_lehmann": hodges_lehmann(a, b)}


def hodges_lehmann(a, b):
    if len(a) * len(b) > 250000:
        return None
    return quantile([x - y for x in a for y in b], .5)


def one_way_anova(groups):
    gs = [list(g) for g in groups]
    k = len(gs)
    N = sum(len(g) for g in gs)
    grand = sum(sum(g) for g in gs) / N
    ssb = sum(len(g) * (_mean(g) - grand) ** 2 for g in gs)
    ssw = sum(sum((x - _mean(g)) ** 2 for x in g) for g in gs)
    dfb, dfw = k - 1, N - k
    msb, msw = ssb / dfb, ssw / dfw
    F = msb / msw if msw else float("inf")
    sst = ssb + ssw
    eta2 = ssb / sst if sst else None
    omega2 = (ssb - dfb * msw) / (sst + msw) if sst else None
    return {"test": "one-way ANOVA", "F": F, "df": [dfb, dfw], "p": f_sf(F, dfb, dfw), "eta2": eta2,
            "omega2": omega2, "ss_between": ssb, "ss_within": ssw}


def welch_anova(groups):
    gs = [list(g) for g in groups]
    k = len(gs)
    n = [len(g) for g in gs]
    m = [_mean(g) for g in gs]
    v = [_var(g) for g in gs]
    if any(x == 0 for x in v):
        return {"test": "Welch ANOVA", "note": "a group has zero variance"}
    w = [ni / vi for ni, vi in zip(n, v)]
    W = sum(w)
    mw = sum(wi * mi for wi, mi in zip(w, m)) / W
    A = sum(wi * (mi - mw) ** 2 for wi, mi in zip(w, m)) / (k - 1)
    tmp = sum((1 - wi / W) ** 2 / (ni - 1) for wi, ni in zip(w, n))
    B = 1 + 2 * (k - 2) / (k * k - 1) * tmp
    F = A / B
    df2 = (k * k - 1) / (3 * tmp)
    return {"test": "Welch ANOVA", "F": F, "df": [k - 1, df2], "p": f_sf(F, k - 1, df2)}


def kruskal(groups):
    gs = [list(g) for g in groups]
    allv = [x for g in gs for x in g]
    N = len(allv)
    r, ties = ranks(allv)
    H, pos = 0.0, 0
    for g in gs:
        rg = r[pos:pos + len(g)]
        pos += len(g)
        H += sum(rg) ** 2 / len(g)
    H = 12 / (N * (N + 1)) * H - 3 * (N + 1)
    C = 1 - sum(t ** 3 - t for t in ties) / (N ** 3 - N) if N > 1 else 1
    H = H / C if C else H
    k = len(gs)
    return {"test": "Kruskal-Wallis H", "H": H, "df": k - 1, "p": chi2_sf(H, k - 1),
            "epsilon2": H / ((N * N - 1) / (N + 1)), "eta2_H": (H - k + 1) / (N - k) if N > k else None}


def cohen_d(a, b, conf=0.95):
    na, nb = len(a), len(b)
    sp = math.sqrt(((na - 1) * _var(a) + (nb - 1) * _var(b)) / (na + nb - 2))
    d = (_mean(a) - _mean(b)) / sp if sp else None
    if d is None:
        return {"d": None}
    J = 1 - 3 / (4 * (na + nb) - 9)
    g = d * J
    se = math.sqrt((na + nb) / (na * nb) + g * g / (2 * (na + nb)))
    z = norm_ppf(1 - (1 - conf) / 2)
    return {"cohen_d": d, "hedges_g": g, "g_ci": [g - z * se, g + z * se], "ci_method": "normal approx (Hedges & Olkin)",
            "magnitude": magnitude_d(g)}


def magnitude_d(d):
    a = abs(d)
    return "negligible" if a < .2 else "small" if a < .5 else "medium" if a < .8 else "large"


def magnitude_eta2(e):
    if e is None:
        return None
    return "negligible" if e < .01 else "small" if e < .06 else "medium" if e < .14 else "large"


def p_adjust(ps, method="holm"):
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    adj = [0.0] * m
    if method == "holm":
        run = 0.0
        for rank, i in enumerate(order):
            run = max(run, min(1.0, (m - rank) * ps[i]))
            adj[i] = run
    elif method in ("bh", "fdr_bh"):
        run = 1.0
        for rank in range(m - 1, -1, -1):
            i = order[rank]
            run = min(run, ps[i] * m / (rank + 1))
            adj[i] = min(1.0, run)
    elif method == "bonferroni":
        adj = [min(1.0, p * m) for p in ps]
    return adj


def tukey_hsd(groups, names):
    if not HAVE_SCIPY or not hasattr(_ss, "tukey_hsd"):
        return None
    res = _ss.tukey_hsd(*groups)
    ci = res.confidence_interval(0.95)
    out = []
    for i in range(len(groups)):
        for j in range(i + 1, len(groups)):
            out.append({"a": names[i], "b": names[j], "mean_diff": _mean(groups[i]) - _mean(groups[j]),
                        "p_adj": float(res.pvalue[i][j]), "ci95": [float(ci.low[i][j]), float(ci.high[i][j])]})
    return out


def games_howell(groups, names):
    if not HAVE_SCIPY or not hasattr(_ss, "studentized_range"):
        return None
    k = len(groups)
    out = []
    for i in range(k):
        for j in range(i + 1, k):
            a, b = groups[i], groups[j]
            na, nb, va, vb = len(a), len(b), _var(a), _var(b)
            se = math.sqrt((va / na + vb / nb) / 2)
            df = (va / na + vb / nb) ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1))
            diff = _mean(a) - _mean(b)
            q = abs(diff) / se
            p = float(_ss.studentized_range.sf(q, k, df))
            qc = float(_ss.studentized_range.ppf(0.95, k, df))
            out.append({"a": names[i], "b": names[j], "mean_diff": diff, "p_adj": p,
                        "ci95": [diff - qc * se, diff + qc * se]})
    return out


def pearson(x, y, conf=0.95):
    n = len(x)
    mx, my = _mean(x), _mean(y)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    r = sxy / math.sqrt(sxx * syy) if sxx and syy else None
    if r is None:
        return {"r": None, "n": n}
    r = max(-1.0, min(1.0, r))
    t = r * math.sqrt((n - 2) / (1 - r * r)) if abs(r) < 1 else float("inf")
    p = 2 * t_sf(abs(t), n - 2)
    out = {"method": "Pearson", "r": r, "n": n, "p": p2(p), "r2": r * r}
    if n > 3 and abs(r) < 1:
        z, se = math.atanh(r), 1 / math.sqrt(n - 3)
        zc = norm_ppf(1 - (1 - conf) / 2)
        out["ci"] = [math.tanh(z - zc * se), math.tanh(z + zc * se)]
        out["ci_method"] = "Fisher z"
    return out


def spearman(x, y, conf=0.95):
    rx, _ = ranks(list(x))
    ry, _ = ranks(list(y))
    out = pearson(rx, ry, conf)
    out["method"] = "Spearman"
    if "ci" in out and out["n"] > 3:  # Bonett-Wright SE
        r = out["r"]
        se = math.sqrt((1 + r * r / 2) / (out["n"] - 3))
        zc = norm_ppf(1 - (1 - conf) / 2)
        out["ci"] = [math.tanh(math.atanh(r) - zc * se), math.tanh(math.atanh(r) + zc * se)]
        out["ci_method"] = "Fisher z with Bonett-Wright SE"
    return out


def chi2_independence(table):
    """table: list of rows of counts."""
    R, C = len(table), len(table[0])
    rs = [sum(r) for r in table]
    cs = [sum(table[i][j] for i in range(R)) for j in range(C)]
    N = sum(rs)
    chi2, minexp, low = 0.0, float("inf"), 0
    for i in range(R):
        for j in range(C):
            e = rs[i] * cs[j] / N
            minexp = min(minexp, e)
            low += e < 5
            if e > 0:
                chi2 += (table[i][j] - e) ** 2 / e
    df = (R - 1) * (C - 1)
    v = math.sqrt(chi2 / (N * (min(R, C) - 1))) if min(R, C) > 1 else None
    return {"test": "Pearson chi-square", "chi2": chi2, "df": df, "p": chi2_sf(chi2, df), "cramers_v": v,
            "min_expected": minexp, "cells_expected_lt5": low, "N": N}


def ols(X, y, names=None, conf=0.95):
    """Multiple linear regression with intercept. X: list of rows. Uses numpy if present, else normal equations."""
    n, p = len(y), len(X[0]) + 1
    names = ["intercept"] + list(names or ["x%d" % i for i in range(1, p)])
    try:
        if PURE:
            raise ImportError("DA_PURE")
        import numpy as np
        A = np.column_stack([np.ones(n), np.array(X, float)])
        Y = np.array(y, float)
        beta, *_ = np.linalg.lstsq(A, Y, rcond=None)
        resid = Y - A @ beta
        sse = float(resid @ resid)
        cov_unscaled = np.linalg.pinv(A.T @ A)
        cond = float(np.linalg.cond(A))
        beta = [float(b) for b in beta]
        diag = [float(cov_unscaled[i, i]) for i in range(p)]
    except ImportError:
        A = [[1.0] + [float(v) for v in r] for r in X]
        AtA = [[sum(A[k][i] * A[k][j] for k in range(n)) for j in range(p)] for i in range(p)]
        Aty = [sum(A[k][i] * y[k] for k in range(n)) for i in range(p)]
        inv = _matinv(AtA)
        beta = [sum(inv[i][j] * Aty[j] for j in range(p)) for i in range(p)]
        resid = [y[k] - sum(A[k][i] * beta[i] for i in range(p)) for k in range(n)]
        sse = sum(r * r for r in resid)
        diag = [inv[i][i] for i in range(p)]
        cond = None
    my = sum(y) / n
    sst = sum((v - my) ** 2 for v in y)
    dfe = n - p
    mse = sse / dfe if dfe > 0 else float("nan")
    tc = t_ppf(1 - (1 - conf) / 2, dfe) if dfe > 0 else float("nan")
    coefs = []
    for i in range(p):
        se = math.sqrt(mse * diag[i]) if diag[i] >= 0 else float("nan")
        t = beta[i] / se if se else float("nan")
        coefs.append({"term": names[i], "estimate": beta[i], "se": se, "t": t,
                      "p": p2(2 * t_sf(abs(t), dfe)) if se == se and se > 0 else None,
                      "ci": [beta[i] - tc * se, beta[i] + tc * se]})
    r2 = 1 - sse / sst if sst else None
    adj = 1 - (1 - r2) * (n - 1) / dfe if r2 is not None and dfe > 0 else None
    Fm = ((sst - sse) / (p - 1)) / mse if p > 1 and mse else None
    return {"n": n, "k_predictors": p - 1, "coefficients": coefs, "r2": r2, "adj_r2": adj, "rmse": math.sqrt(mse) if mse == mse else None,
            "F": Fm, "F_p": f_sf(Fm, p - 1, dfe) if Fm else None, "df_resid": dfe, "condition_number": cond}


def _matinv(M):
    n = len(M)
    A = [list(map(float, r)) + [1.0 if i == j else 0.0 for j in range(n)] for i, r in enumerate(M)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(A[r][c]))
        if abs(A[piv][c]) < 1e-14:
            raise ValueError("singular design matrix")
        A[c], A[piv] = A[piv], A[c]
        pv = A[c][c]
        A[c] = [v / pv for v in A[c]]
        for r in range(n):
            if r != c and A[r][c]:
                f = A[r][c]
                A[r] = [a - f * b for a, b in zip(A[r], A[c])]
    return [r[n:] for r in A]


def bootstrap_ci(stat, samples, B=2000, conf=0.95, seed=20261119):
    rng = random.Random(seed)
    vals = []
    for _ in range(B):
        res = [[s[rng.randrange(len(s))] for _ in s] for s in samples]
        try:
            v = stat(*res)
        except Exception:
            continue
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    return {"ci": [quantile(vals, (1 - conf) / 2), quantile(vals, 1 - (1 - conf) / 2)], "B": len(vals), "seed": seed,
            "method": "percentile bootstrap"}

# ----------------------------------------------------------------------------------------------
# SQLite helpers (read-only)
# ----------------------------------------------------------------------------------------------

def sqlite_ro(path):
    uri = "file:%s?mode=ro" % os.path.abspath(path)
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = None
    return con


def sqlite_schema(path):
    con = sqlite_ro(path)
    cur = con.cursor()
    out = {"path": path, "sha256_16": sha256_file(path), "tables": []}
    objs = cur.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
    for typ, name, sql in objs:
        if typ not in ("table", "view"):
            out.setdefault("other_objects", []).append({"type": typ, "name": name, "sql": (sql or "")[:300]})
            continue
        t = {"name": name, "type": typ, "create_sql": (sql or "")[:1500]}
        try:
            t["row_count"] = cur.execute('SELECT COUNT(*) FROM "%s"' % name.replace('"', '""')).fetchone()[0]
        except Exception as e:
            t["row_count_error"] = str(e)
        cols = cur.execute('PRAGMA table_info("%s")' % name.replace('"', '""')).fetchall()
        t["columns"] = [{"name": c[1], "decl_type": c[2], "notnull": bool(c[3]), "default": c[4], "pk": c[5]} for c in cols]
        try:
            t["foreign_keys"] = [{"from": f[3], "table": f[2], "to": f[4]} for f in
                                 cur.execute('PRAGMA foreign_key_list("%s")' % name.replace('"', '""')).fetchall()]
        except Exception:
            t["foreign_keys"] = []
        # per-column storage classes, nulls, distinct
        for c in t["columns"]:
            q = '"%s"' % c["name"].replace('"', '""')
            tn = '"%s"' % name.replace('"', '""')
            try:
                rows = cur.execute("SELECT typeof(%s), COUNT(*) FROM %s GROUP BY 1" % (q, tn)).fetchall()
                c["storage_classes"] = {r[0]: r[1] for r in rows}
                c["distinct"] = cur.execute("SELECT COUNT(DISTINCT %s) FROM %s" % (q, tn)).fetchone()[0]
                ex = cur.execute("SELECT DISTINCT %s FROM %s WHERE %s IS NOT NULL LIMIT 5" % (q, tn, q)).fetchall()
                c["examples"] = [str(e[0])[:40] for e in ex]
            except Exception as e:
                c["profile_error"] = str(e)[:120]
        t["indexes"] = [r[1] for r in cur.execute('PRAGMA index_list("%s")' % name.replace('"', '""')).fetchall()]
        out["tables"].append(t)
    con.close()
    return out


def sqlite_query(path, sql, params=()):
    s = sql.strip().rstrip(";")
    if not re.match(r"(?is)^\s*(with|select|pragma|explain)\b", s):
        raise ValueError("read-only kit: only SELECT/WITH/PRAGMA/EXPLAIN statements are executed")
    con = sqlite_ro(path)
    t0 = time.time()
    cur = con.execute(s, params)
    cols = [d[0] for d in cur.description] if cur.description else []
    rows = cur.fetchall()
    con.close()
    return cols, rows, time.time() - t0

# ----------------------------------------------------------------------------------------------
# CSV writing
# ----------------------------------------------------------------------------------------------

def write_csv(path, cols, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([repr(v) if isinstance(v, float) else ("" if v is None else v) for v in r])

# ----------------------------------------------------------------------------------------------
# plotting: matplotlib when present, else a small dependency-free SVG writer
# ----------------------------------------------------------------------------------------------
OKABE_ITO = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
HATCHES = ["", "//", "\\\\", "xx", "--", "++", "||", "//"]


def have_matplotlib():
    if PURE:
        return False
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot  # noqa
        return True
    except Exception:
        return False


class SVG:
    """Minimal SVG canvas for fallback figures (vector, fonts as text)."""

    def __init__(self, w=640, h=420):
        self.w, self.h, self.items = w, h, []

    def line(self, x1, y1, x2, y2, c="#000", sw=1, dash=None):
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        self.items.append('<line x1="%.2f" y1="%.2f" x2="%.2f" y2="%.2f" stroke="%s" stroke-width="%s"%s/>' % (x1, y1, x2, y2, c, sw, d))

    def rect(self, x, y, w, h, fill="none", stroke="#000", sw=1):
        self.items.append('<rect x="%.2f" y="%.2f" width="%.2f" height="%.2f" fill="%s" stroke="%s" stroke-width="%s"/>' % (x, y, max(w, 0), max(h, 0), fill, stroke, sw))

    def circle(self, x, y, r, fill="#000", stroke="none", op=1.0):
        self.items.append('<circle cx="%.2f" cy="%.2f" r="%.2f" fill="%s" stroke="%s" fill-opacity="%.2f"/>' % (x, y, r, fill, stroke, op))

    def text(self, x, y, s, size=11, anchor="middle", rot=0, weight="normal"):
        s = str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        tr = ' transform="rotate(%d %.2f %.2f)"' % (rot, x, y) if rot else ""
        self.items.append('<text x="%.2f" y="%.2f" font-family="DejaVu Sans, Arial, sans-serif" font-size="%s" text-anchor="%s" font-weight="%s"%s>%s</text>' % (x, y, size, anchor, weight, tr, s))

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">\n<rect width="100%%" height="100%%" fill="white"/>\n%s\n</svg>\n'
                    % (self.w, self.h, self.w, self.h, "\n".join(self.items)))


def nice_ticks(lo, hi, n=5):
    if hi == lo:
        hi = lo + 1
    span = hi - lo
    step = 10 ** math.floor(math.log10(span / n))
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= n:
            step *= m
            break
    t0 = math.floor(lo / step) * step
    ticks = []
    t = t0
    while t <= hi + step * 1e-9:
        ticks.append(round(t, 10))
        t += step
    return ticks

_NW_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                         "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_NW_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}


def number_word(raw):
    """English number word 0-99 ("eleven", "twenty-one") -> int, else None. Spelling change only."""
    s = norm_text(raw).lower().replace("-", " ").split() if raw is not None else []
    if len(s) == 1:
        if s[0] in _NW_UNITS:
            return _NW_UNITS[s[0]]
        return _NW_TENS.get(s[0])
    if len(s) == 2 and s[0] in _NW_TENS and s[1] in _NW_UNITS and 0 < _NW_UNITS[s[1]] < 10:
        return _NW_TENS[s[0]] + _NW_UNITS[s[1]]
    return None
