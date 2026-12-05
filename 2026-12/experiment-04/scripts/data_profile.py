#!/usr/bin/env python3
"""Deterministic result profiling: column statistics, group summaries, trend fits, outlier flags with stated thresholds,
per-trace features over many raw curve files, and paired comparisons. Stdlib only.

  data_profile.py table FILE.csv [--group COL] [--x COL] [--y COL[,COL]] [--header-row N] [--where COL=VAL]
                    [--rep-cols C1,C2,C3]   replicates in columns: flags a replicate far from its row's median
  data_profile.py traces "GLOB" [--x-col 0 --y-col 1] [--group-regex REGEX] [--skip-rows N]
                    [--meta META.csv --meta-key COL]   join specimen metadata: missing traces, batch/operator/date levels within groups
                    also flags saturation (>= 3 consecutive points at the maximum) and toe/slack (x before 5 % of peak)
  data_profile.py compare FILE.csv --a COL --b COL [--pair COL]
  data_profile.py spec FILE.csv --col COL [--min X] [--max Y] [--id COL]     inclusive tolerance check (boundary passes)
Columns may be given by header name or 0-based index. Outlier rules (stated in every output):
robust z = 0.6745*(v-median)/MAD, flagged when |z| > 3.5; Tukey fences Q1-1.5*IQR / Q3+1.5*IQR (far: 3*IQR).
severity: strong = |z|>3.5 AND outside the far fence; moderate = one of the two; watch = only outside the 1.5*IQR fence
(a 'watch' item is normal-range variation unless other evidence points at it).
Appends each run to /app/work/profile.json and /app/output/data_profile.md; prints < 6 KB.
"""
import argparse
import csv
import glob
import json
import math
import os
import re
import statistics as stt
import sys

WORK, OUT = os.environ.get('EXP_WORK', '/app/work'), os.environ.get('EXP_OUT', '/app/output')


def fnum(v):
    if v is None:
        return None
    s = str(v).strip().replace(',', '')
    if s == '' or s.lower() in ('nan', 'na', 'n/a', 'null', 'none', '-', '--'):
        return None
    try:
        x = float(s)
        return x if math.isfinite(x) else None
    except ValueError:
        return None


def g(x, n=4):
    if x is None:
        return None
    if isinstance(x, float):
        if x == 0 or not math.isfinite(x):
            return x
        return float(f'{x:.{n}g}')
    return x


def read_rows(path, skip=0):
    with open(path, encoding='utf-8', errors='replace', newline='') as fh:
        raw = fh.read()
    lines = raw.splitlines()[skip:]
    if not lines:
        return []
    sample = '\n'.join(lines[:20])
    if '\t' in sample and sample.count('\t') >= sample.count(','):
        delim = '\t'
    elif sample.count(';') > sample.count(','):
        delim = ';'
    elif ',' in sample:
        delim = ','
    else:
        return [re.split(r'\s+', ln.strip()) for ln in lines if ln.strip()]
    return [r for r in csv.reader(lines, delimiter=delim)]


def detect_header(rows, forced=None):
    if forced is not None:
        return forced
    for i, r in enumerate(rows[:30]):
        cells = [c for c in r if str(c).strip()]
        if len(cells) >= 2 and sum(fnum(c) is None for c in cells) >= max(1, len(cells) * 0.6):
            nxt = rows[i + 1] if i + 1 < len(rows) else []
            if any(fnum(c) is not None for c in nxt):
                return i
    return -1


def table(path, header_row=None, where=None):
    rows = read_rows(path)
    h = detect_header(rows, header_row)
    if h >= 0:
        header = [str(c).strip() or f'col{j}' for j, c in enumerate(rows[h])]
        # a units row under a name row: combine "name (unit)"
        if header_row is None and h >= 1:
            prev = [str(c).strip() for c in rows[h - 1]]
            if sum(1 for c in prev if c) >= 2 and sum(fnum(c) is None for c in prev if c) == sum(1 for c in prev if c):
                header = [(f'{prev[j]} ({header[j]})' if j < len(prev) and prev[j] and not header[j].startswith('col') else
                           (prev[j] if j < len(prev) and prev[j] else header[j])) for j in range(len(header))]
        seen = {}
        for j, c in enumerate(header):
            if c in seen:
                seen[c] += 1
                header[j] = f'{c}#{seen[c]}'
            else:
                seen[c] = 1
        data = rows[h + 1:]
    else:
        header = [f'col{j}' for j in range(max(len(r) for r in rows))]
        data = rows
    width = max(len(header), max((len(r) for r in data), default=0))
    header += [f'col{j}' for j in range(len(header), width)]
    data = [r + [''] * (width - len(r)) for r in data if any(str(c).strip() for c in r)]
    if where:
        k, v = where.split('=', 1)
        j = col_index(header, k)
        data = [r for r in data if str(r[j]).strip() == v]
    return header, data, h


def col_index(header, c):
    if c is None:
        return None
    if c in header:
        return header.index(c)
    low = [x.lower() for x in header]
    if c.lower() in low:
        return low.index(c.lower())
    if re.fullmatch(r'\d+', c):
        return int(c)
    cand = [j for j, x in enumerate(low) if c.lower() in x]
    if cand:
        return cand[0]
    raise SystemExit(f'column "{c}" not found; header = {header[:30]}')


def quantile(xs, q):
    s = sorted(xs)
    if not s:
        return None
    pos = (len(s) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def describe(xs):
    if not xs:
        return {'n': 0}
    d = {'n': len(xs), 'mean': g(stt.fmean(xs)), 'sd': g(stt.stdev(xs)) if len(xs) > 1 else None,
         'min': g(min(xs)), 'q1': g(quantile(xs, .25)), 'median': g(stt.median(xs)), 'q3': g(quantile(xs, .75)), 'max': g(max(xs))}
    if d['sd'] is not None and d['mean']:
        d['cv_pct'] = g(100 * d['sd'] / abs(d['mean']))
    return d


def outliers(labels, xs, min_n=4):
    """labels/xs aligned. Returns flagged items with both rules."""
    if len(xs) < min_n:
        return [], f'n={len(xs)} < {min_n}: no outlier test (too few values)'
    med = stt.median(xs)
    mad = stt.median([abs(x - med) for x in xs])
    q1, q3 = quantile(xs, .25), quantile(xs, .75)
    iqr = q3 - q1
    res = []
    for lab, x in zip(labels, xs):
        rz = 0.6745 * (x - med) / mad if mad > 0 else (0.0 if x == med else float('inf'))
        tuk = 'far' if (iqr > 0 and (x < q1 - 3 * iqr or x > q3 + 3 * iqr)) else (
            'near' if (iqr > 0 and (x < q1 - 1.5 * iqr or x > q3 + 1.5 * iqr)) else '')
        if abs(rz) > 3.5 or tuk:
            strong = abs(rz) > 3.5 and tuk == 'far'
            sev = 'strong' if strong else ('moderate' if (abs(rz) > 3.5 or tuk == 'far') else 'watch')
            res.append({'item': lab, 'value': g(x), 'severity': sev, 'robust_z': g(rz, 3) if math.isfinite(rz) else 'inf(MAD=0)',
                        'tukey': tuk or '-', 'median': g(med), 'deviation_pct_of_median': g(100 * (x - med) / med) if med else None})
    note = f'median {g(med)}, MAD {g(mad)}, Q1 {g(q1)}, Q3 {g(q3)}, IQR {g(iqr)}; rule |robust z|>3.5 or outside Tukey fences'
    return res, note


SCALE_FACTORS = {10: 'x10 (decimal/prefix shift)', 100: 'x100 (percent vs fraction or prefix)', 1000: 'x1000 (SI prefix)',
                 25.4: 'x25.4 (imperial vs metric length)', 60: 'x60 (time base)', 7: 'x7 (time base)', 24: 'x24 (time base)'}


def unit_scale_flags(labels, xs):
    """Values whose ratio to the column median is close to a common unit factor (or its inverse)."""
    vals = [x for x in xs if x is not None and x != 0]
    if len(vals) < 4:
        return []
    med = stt.median(vals)
    if not med:
        return []
    out = []
    for lab, x in zip(labels, xs):
        if x is None or x == 0:
            continue
        r = x / med
        for f, why in SCALE_FACTORS.items():
            for target, dirn in ((f, 'larger'), (1 / f, 'smaller')):
                if abs(r / target - 1) <= 0.08:
                    out.append({'item': lab, 'value': g(x), 'median': g(med), 'ratio': g(r, 3),
                                'suspect': f'{why}; {dirn} than the median by that factor'})
    return out


def linfit(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = stt.fmean(xs), stt.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    a = my - b * mx
    res = [y - (a + b * x) for x, y in zip(xs, ys)]
    sse = sum(r * r for r in res)
    sst = sum((y - my) ** 2 for y in ys)
    r2 = 1 - sse / sst if sst > 0 else None
    se_b = math.sqrt(sse / (n - 2) / sxx) if n > 2 and sse > 0 else 0.0
    t = b / se_b if se_b > 0 else float('inf')
    p = 2 * (1 - t_cdf(abs(t), n - 2)) if math.isfinite(t) else 0.0
    s = math.sqrt(sse / (n - 2)) if n > 2 else 0
    std_res = [r / s if s > 0 else 0 for r in res]
    return {'slope': g(b), 'intercept': g(a), 'r2': g(r2), 'slope_se': g(se_b), 'p_slope': g(p, 3), 'n': n,
            'max_abs_std_residual': g(max(abs(r) for r in std_res), 3), 'resid': std_res}


def ranks(v):
    o = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(xs, ys):
    if len(xs) < 3:
        return None
    rx, ry = ranks(xs), ranks(ys)
    try:
        return g(stt.correlation(rx, ry), 3)
    except Exception:
        return None


def betacf(a, b, x):
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > 1e-30 else 1e-30)
    h = d
    for m in range(1, 200):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > 1e-30 else 1e-30)
        c = 1 + aa / c if abs(c) > 1e-30 else 1e-30
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > 1e-30 else 1e-30)
        c = 1 + aa / c if abs(c) > 1e-30 else 1e-30
        de = d * c
        h *= de
        if abs(de - 1) < 3e-12:
            break
    return h


def betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * betacf(a, b, x) / a
    return 1 - math.exp(lbt) * betacf(b, a, 1 - x) / b


def t_cdf(t, df):
    if df <= 0:
        return 0.5
    x = df / (df + t * t)
    p = 0.5 * betainc(df / 2, 0.5, x)
    return 1 - p if t > 0 else p


def first_order(tb, xname):
    """ln(y) = ln(y0) - k x: derived k, half-life and time to 90 % of the fitted start (x units as in the column)."""
    sl = tb.get('slope')
    if sl is None:
        return
    k = -sl
    tb['first_order'] = {'k': g(k), 'k_se': tb.get('slope_se'), 'x_units': f'units of {xname}',
                         't90 = ln(100/90)/k': g(math.log(100 / 90) / k) if k > 0 else 'k <= 0: no decay',
                         't50 = ln 2/k': g(math.log(2) / k) if k > 0 else None,
                         'formula': 'k = -slope of ln(y) on x; times in the x column units (check the unit row)'}


def trend_block(xs, ys, label):
    fit = linfit(xs, ys)
    out = {'series': label, 'n': len(xs)}
    if not fit:
        out['note'] = 'fewer than 3 distinct x values: no trend fit'
        return out, []
    out.update({k: v for k, v in fit.items() if k != 'resid'})
    out['spearman_rho'] = spearman(xs, ys)
    pairs = sorted(zip(xs, ys))
    i_max = max(range(len(pairs)), key=lambda i: pairs[i][1])
    i_min = min(range(len(pairs)), key=lambda i: pairs[i][1])
    out['y_at_min_x'] = g(pairs[0][1])
    out['y_at_max_x'] = g(pairs[-1][1])
    out['peak'] = {'x': g(pairs[i_max][0]), 'y': g(pairs[i_max][1])}
    out['trough'] = {'x': g(pairs[i_min][0]), 'y': g(pairs[i_min][1])}
    n3 = max(3, len(pairs) // 3)
    if len(pairs) >= 6:
        head = linfit([p[0] for p in pairs[:n3]], [p[1] for p in pairs[:n3]])
        tail = linfit([p[0] for p in pairs[-n3:]], [p[1] for p in pairs[-n3:]])
        if head and tail:
            out['first_third_slope'] = head['slope']
            out['last_third_slope'] = tail['slope']
            if head['slope'] and abs(tail['slope']) < 0.25 * abs(head['slope']):
                out['shape_hint'] = 'plateau: last-third slope < 25% of first-third slope'
            elif head['slope'] and tail['slope'] and head['slope'] * tail['slope'] < 0:
                out['shape_hint'] = 'turning point: slope changes sign'
    flags = [{'item': f'{label} x={g(x)}', 'value': g(y), 'std_residual': g(r, 3)}
             for (x, y), r in zip(zip(xs, ys), fit['resid']) if abs(r) > 2.5]
    return out, flags


def save(run, md_lines):
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    pp = os.path.join(WORK, 'profile.json')
    prof = {'runs': []}
    if os.path.exists(pp):
        try:
            prof = json.load(open(pp, encoding='utf-8'))
        except Exception:
            pass
    prof['runs'].append(run)
    json.dump(prof, open(pp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, 'data_profile.md'), 'a', encoding='utf-8') as fh:
        fh.write('\n'.join(md_lines) + '\n\n')


def cmd_table(a):
    header, data, h = table(a.file, a.header_row, a.where)
    cols = [col_index(header, c) for c in a.y.split(',')] if a.y else [
        j for j in range(len(header)) if sum(fnum(r[j]) is not None for r in data) >= max(2, 0.6 * len(data))]
    gj = col_index(header, a.group) if a.group else None
    xj = col_index(header, a.x) if a.x else None
    idj = col_index(header, a.id) if a.id else None
    run = {'mode': 'table', 'file': a.file, 'header_row_0based': h, 'n_rows': len(data), 'columns': header[:60],
           'group': a.group, 'x': a.x, 'where': a.where, 'stats': {}, 'groups': {}, 'outliers': {}, 'trends': [], 'residual_flags': []}
    for j in cols:
        if j == xj:
            continue
        name = header[j]
        vals = [(r, fnum(r[j])) for r in data]
        miss = sum(1 for _, v in vals if v is None)
        vals = [(r, v) for r, v in vals if v is not None]
        st = describe([v for _, v in vals])
        st['missing'] = miss
        run['stats'][name] = st
        us = unit_scale_flags([f'R{data.index(r) + h + 2}' for r, _ in vals], [v for _, v in vals]) if (gj is None and xj is None) else []  # not on time courses: a trend is not a unit error
        if us:
            run.setdefault('unit_scale_suspects', {})[name] = us
        rowlab = lambda r: (f'{header[idj]}={r[idj]}' if idj is not None else f'R{data.index(r) + h + 2}')
        if gj is not None:
            groups = {}
            for r, v in vals:
                groups.setdefault(str(r[gj]).strip(), []).append((r, v))
            run['groups'][name] = {k: describe([v for _, v in grp]) for k, grp in groups.items()}
            fl = []
            for k, grp in groups.items():
                o, note = outliers([f'{a.group}={k} {rowlab(r)}' for r, _ in grp], [v for _, v in grp])
                fl += o
            run['outliers'][name] = {'flags': fl, 'rule': 'within each group: |robust z|>3.5 or Tukey fences (n>=4 per group)'}
        else:
            o, note = outliers([rowlab(r) for r, _ in vals], [v for _, v in vals])
            run['outliers'][name] = {'flags': o, 'rule': note}
        if xj is not None:
            xy = [(fnum(r[xj]), v, r) for r, v in vals if fnum(r[xj]) is not None]
            if a.log_y:
                xy = [(x, math.log(y), r) for x, y, r in xy if y > 0]
            if gj is not None:
                for k in sorted({str(r[gj]).strip() for _, _, r in xy}):
                    sub = [(x, y) for x, y, r in xy if str(r[gj]).strip() == k]
                    tb, fl = trend_block([p[0] for p in sub], [p[1] for p in sub], f'{name} [{a.group}={k}]')
                    if a.log_y:
                        first_order(tb, header[xj])
                    run['trends'].append(tb)
                    run['residual_flags'] += fl
            else:
                tb, fl = trend_block([p[0] for p in xy], [p[1] for p in xy], name)
                if a.log_y:
                    first_order(tb, header[xj])
                run['trends'].append(tb)
                run['residual_flags'] += fl
    if a.rep_cols:
        rc = [col_index(header, c) for c in a.rep_cols.split(',')]
        xj2 = xj if xj is not None else 0
        resid, cells = [], []
        for i, r in enumerate(data):
            vals = [(header[j], fnum(r[j])) for j in rc]
            vals = [(n, v) for n, v in vals if v is not None]
            if len(vals) < 2:
                continue
            med = stt.median([v for _, v in vals])
            for n, v in vals:
                resid.append(abs(v - med))
                cells.append((r[xj2], n, v, v - med, [x for _, x in vals]))
        nz = sorted(x for x in resid if x > 0)
        scale = 1.4826 * stt.median(nz) if nz else 0
        flags = []
        for xv, n, v, d, row in cells:
            z = d / scale if scale else 0
            if abs(z) > 3.5:
                flags.append({'row_x': xv, 'replicate': n, 'value': g(v), 'row_values': [g(x) for x in row],
                              'deviation_from_row_median': g(d), 'robust_z': g(z, 3)})
        run['replicate_check'] = {'columns': [header[j] for j in rc], 'pooled_robust_scale': g(scale), 'flags': flags,
                                  'rule': 'replicate deviation from its row median / (1.4826 x median |deviation| over all rows) > 3.5'}
    md = [f'## table {os.path.basename(a.file)} (group={a.group}, x={a.x}, where={a.where}{", trend on ln(y)" if a.log_y else ""})', '',
          f'header row (0-based) {h}; {len(data)} data rows', '']
    for name, st in run['stats'].items():
        md.append(f'- **{name}**: ' + ', '.join(f'{k} {v}' for k, v in st.items()))
        for k, d in run['groups'].get(name, {}).items():
            md.append(f'  - {a.group}={k}: ' + ', '.join(f'{kk} {vv}' for kk, vv in d.items()))
        for f in run['outliers'].get(name, {}).get('flags', []):
            md.append(f'  - OUTLIER {f}')
    for name, us in run.get('unit_scale_suspects', {}).items():
        md.append(f'- UNIT-SCALE suspect in {name}: ' + '; '.join(f"{u['item']} {u['value']} ({u['suspect']})" for u in us[:5]))
    for t in run['trends']:
        md.append(f'- TREND {json.dumps(t, ensure_ascii=False)}')
    for f in run['residual_flags']:
        md.append(f'- RESIDUAL |std res|>2.5: {f}')
    if run.get('replicate_check'):
        rcx = run['replicate_check']
        md.append(f"- REPLICATES {rcx['columns']}: scale {rcx['pooled_robust_scale']}; rule {rcx['rule']}")
        for f in rcx['flags']:
            md.append(f'  - REPLICATE OUTLIER {f}')
        if not rcx['flags']:
            md.append('  - no replicate outlier by this rule')
    save(run, md)
    print_lines(md)


def trace_features(path, xc, yc, skip):
    rows = read_rows(path, skip)
    pts = []
    for r in rows:
        if len(r) > max(xc, yc):
            x, y = fnum(r[xc]), fnum(r[yc])
            if x is not None and y is not None:
                pts.append((x, y))
    if len(pts) < 3:
        return {'file': os.path.basename(path), 'n_points': len(pts), 'status': 'too_few_numeric_points'}
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    i_max = max(range(len(ys)), key=lambda i: ys[i])
    k = max(3, int(0.2 * (i_max + 1)))
    lo = max(0, int(0.1 * (i_max + 1)))
    seg = pts[lo:lo + k] if i_max >= 5 else pts[:max(3, i_max + 1)]
    fit = linfit([p[0] for p in seg], [p[1] for p in seg])
    area = sum((xs[i + 1] - xs[i]) * (ys[i + 1] + ys[i]) / 2 for i in range(len(xs) - 1))
    mono = sum(1 for i in range(len(xs) - 1) if xs[i + 1] < xs[i])
    steps = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
    absd = [abs(d) for d in steps]
    j = max(range(len(absd)), key=lambda i: absd[i])
    med_step = stt.median(absd) if absd else 0.0
    # saturation / clipping: longest run of consecutive points sitting at the maximum value
    ymax = ys[i_max]
    tol = max(abs(ymax) * 1e-7, 1e-12)  # exact repeats of the maximum only (rounding noise is not clipping)
    run_ = best = 0
    for y in ys:
        run_ = run_ + 1 if abs(y - ymax) <= tol else 0
        best = max(best, run_)
    # toe / slack: x travelled before y first reaches 5 % of the peak
    thr = 0.05 * abs(ymax)
    i_toe = next((i for i, y in enumerate(ys) if abs(y) >= thr), 0)
    span = (max(xs) - min(xs)) or 1.0
    dxs = [abs(xs[i + 1] - xs[i]) for i in range(len(xs) - 1)]
    jx = max(range(len(dxs)), key=lambda i: dxs[i]) if dxs else 0
    med_dx = stt.median(dxs) if dxs else 0.0
    ymin = min(ys)
    import hashlib
    digest = hashlib.sha1(repr([(round(x, 9), round(y, 9)) for x, y in pts]).encode()).hexdigest()[:12]
    return {'file': os.path.basename(path), 'n_points': len(pts), 'data_sha1': digest,
            'sign_inverted_suspect': abs(ymin) > 2 * abs(ymax) and ymin < 0, 'y_min': g(ymin),
            'max_x_step': g(dxs[jx]) if dxs else None, 'x_at_max_x_step': g(xs[jx]) if dxs else None,
            'max_x_step_vs_median': g(dxs[jx] / med_dx) if med_dx > 0 else None, 'x_min': g(min(xs)), 'x_max': g(max(xs)),
            'y_max': g(ys[i_max]), 'x_at_y_max': g(xs[i_max]), 'initial_slope': g(fit['slope']) if fit else None,
            'initial_slope_r2': g(fit['r2'], 3) if fit else None, 'area': g(area), 'y_end': g(ys[-1]),
            'drop_after_peak_pct': g(100 * (ys[i_max] - ys[-1]) / ys[i_max]) if ys[i_max] else None,
            'x_reversals': mono, 'max_step': g(steps[j]), 'x_at_max_step': g(xs[j + 1]),
            'max_step_pct_of_peak': g(100 * absd[j] / abs(ys[i_max])) if ys[i_max] else None,
            'max_step_vs_median_step': g(absd[j] / med_step) if med_step > 0 else None,
            'points_at_max': best, 'saturation_suspect': best >= 3, 'toe_x': g(xs[i_toe] - xs[0]),
            'toe_pct_of_x_range': g(100 * (xs[i_toe] - xs[0]) / span), 'status': 'ok'}


def load_meta(a, feats):
    """Join a metadata table (e.g. a workbook sheet exported as CSV) to the traces by a key matched to the file stem."""
    header, data, h = table(a.meta, a.meta_header_row)
    kj = col_index(header, a.meta_key) if a.meta_key else 0
    rows = {}
    for i, r in enumerate(data):
        key = str(r[kj]).strip()
        if key:
            rows[key.lower()] = (i + h + 2, r)
    stems = {os.path.splitext(f['file'])[0].lower(): f for f in feats}
    matched, missing = set(), []
    for key, (ln, r) in rows.items():
        f = stems.get(key) or stems.get(os.path.splitext(key)[0]) or next(
            (v for st, v in stems.items() if re.search(r'(^|[^0-9a-z])' + re.escape(key) + r'($|[^0-9a-z])', st)), None)
        if f is None:
            missing.append(f'{header[kj]}={r[kj]} (meta row R{ln})')
            continue
        matched.add(f['file'])
        f['meta_row'] = f'R{ln}'
        for j, c in enumerate(header):
            f.setdefault(c, r[j])
    unmatched = [f['file'] for f in feats if f['file'] not in matched]
    return {'file': a.meta, 'header': header, 'key': header[kj], 'missing_traces': missing, 'traces_without_meta': unmatched}


def meta_report(meta, feats, ok, run, a):
    md = [f"- META {os.path.basename(meta['file'])} joined on '{meta['key']}': listed but no trace file: "
          f"{meta['missing_traces'] if meta['missing_traces'] else 'none'}; trace files without a meta row: "
          f"{meta['traces_without_meta'][:15] if meta['traces_without_meta'] else 'none'}"]
    run['meta'] = {k: meta[k] for k in ('file', 'key', 'missing_traces', 'traces_without_meta')}
    us = []
    for j, c in enumerate(meta['header']):
        labs = [f"{f.get(meta['key'])} ({f.get('meta_row')})" for f in feats if f.get('meta_row')]
        xs = [fnum(f.get(c)) for f in feats if f.get('meta_row')]
        if sum(x is not None for x in xs) >= 4:
            us += [{**u, 'column': c} for u in unit_scale_flags(labs, xs)]
    run['meta_unit_scale_suspects'] = us
    md.append('- META UNIT-SCALE suspects (value / column median close to 10, 100, 1000, 25.4, 60, 7, 24 or the inverse; '
              'a recorded dimension in other units changes every derived quantity): ' +
              ('; '.join(f"{u['column']} {u['item']}: {u['value']} vs median {u['median']} ({u['suspect']})" for u in us[:8]) if us else 'none'))
    # categorical meta columns: compare levels WITHIN each group (never pooled across groups)
    dnames = [d.split('=', 1)[0].strip() for d in (a.derive or []) if '=' in d]
    feats_k = [k for k in (a.meta_features or ','.join(dnames or ['initial_slope', 'y_max'])).split(',') if k]
    level_rows = []
    for c in meta['header']:
        if c == meta['key']:
            continue
        vals = {str(f.get(c, '')).strip() for f in ok if f.get('meta_row')}
        if not (2 <= len(vals) <= 8) or all(fnum(v) is not None for v in vals) and len(vals) > 4:
            continue
        for gname in sorted({f.get('group', 'all') for f in ok}):
            sub = [f for f in ok if f.get('group', 'all') == gname and f.get('meta_row')]
            lv = {}
            for f in sub:
                lv.setdefault(str(f.get(c, '')).strip(), []).append(f)
            if len(lv) < 2:
                continue
            for fk in feats_k:
                allv = [fnum(f.get(fk)) for f in sub if fnum(f.get(fk)) is not None]
                if len(allv) < 4:
                    continue
                gm = stt.median(allv)
                parts = []
                for lvl, fs in sorted(lv.items()):
                    v = [fnum(f.get(fk)) for f in fs if fnum(f.get(fk)) is not None]
                    if v:
                        parts.append({'level': lvl, 'n': len(v), 'median': g(stt.median(v)),
                                      'pct_vs_group_median': g(100 * (stt.median(v) - gm) / gm) if gm else None})
                spread = max(abs(p['pct_vs_group_median'] or 0) for p in parts) if parts else 0
                level_rows.append({'group': gname, 'meta': c, 'feature': fk, 'levels': parts, 'max_abs_pct': g(spread)})
    level_rows.sort(key=lambda r: -(r['max_abs_pct'] or 0))
    run['meta_levels_within_group'] = level_rows[:60]
    md.append(f'- META levels within each group (median of {feats_k} per level vs the group median; largest first; '
              'a level effect is a candidate cause only if it also appears in other groups or has a recorded reason):')
    for r in level_rows[:10]:
        md.append(f"  - group {r['group']} by {r['meta']} [{r['feature']}]: " +
                  '; '.join(f"{p['level']} n{p['n']} med {p['median']} ({p['pct_vs_group_median']}%)" for p in r['levels']))
    flagged = set()
    for k, fl in run['outliers'].items():
        for x in fl:
            flagged.add(x['item'])
    for fn in sorted(flagged)[:12]:
        f = next((x for x in feats if x['file'] == fn), {})
        md.append(f"  - outlier {fn} meta: " + ', '.join(f'{c}={f.get(c)}' for c in meta['header'][:12]) + f" ({f.get('meta_row')})")
    return md


def cmd_traces(a):
    files = sorted(glob.glob(a.pattern, recursive=True))
    if not files:
        raise SystemExit(f'no files match {a.pattern}')
    feats = [trace_features(f, a.x_col, a.y_col, a.skip_rows) for f in files]
    ok = [f for f in feats if f['status'] == 'ok']
    if a.group_regex:
        for f in feats:
            m = re.search(a.group_regex, f['file'])
            f['group'] = (m.group(1) if m and m.groups() else (m.group(0) if m else 'unmatched'))
    # shape check: each trace vs the point-wise median curve of its group (same x values, rounded to 6 digits);
    # ratio before / after the largest jump tells a scaled segment from a level shift or a genuine curve change
    curves = {}
    for path, f in zip(files, feats):
        if f['status'] != 'ok':
            continue
        pts = {}
        for r in read_rows(path, a.skip_rows):
            if len(r) > max(a.x_col, a.y_col):
                x, y = fnum(r[a.x_col]), fnum(r[a.y_col])
                if x is not None and y is not None:
                    pts[round(x, 6)] = y
        curves[f['file']] = pts
    groups = {}
    for f in ok:
        groups.setdefault(f.get('group', 'all'), []).append(f['file'])
    for gname, names_ in groups.items():
        xs_common = set.intersection(*[set(curves[n]) for n in names_]) if names_ else set()
        med = {x: stt.median([curves[n][x] for n in names_]) for x in xs_common}
        for f in ok:
            if f.get('group', 'all') != gname:
                continue
            xm = f.get('x_at_max_step')
            ys_ = curves[f['file']]
            pre = [ys_[x] / med[x] for x in sorted(med) if med[x] and abs(med[x]) > 1e-9 and (xm is None or x < xm) and abs(med[x]) > 0.05 * max(abs(v) for v in med.values())]
            post = [ys_[x] / med[x] for x in sorted(med) if med[x] and abs(med[x]) > 1e-9 and xm is not None and x >= xm and abs(med[x]) > 0.05 * max(abs(v) for v in med.values())]
            f['ratio_to_group_median_before_jump'] = g(stt.median(pre), 3) if pre else None
            f['ratio_to_group_median_after_jump'] = g(stt.median(post), 3) if post else None
    keys = ['y_max', 'x_at_y_max', 'initial_slope', 'area', 'drop_after_peak_pct', 'max_step_pct_of_peak']
    meta = load_meta(a, feats) if a.meta else None
    derived_notes = []
    for spec in a.derive or []:
        if '=' not in spec:
            continue
        name, expr = [t.strip() for t in spec.split('=', 1)]
        n_ok = 0
        for f in ok:
            env = {k: fnum(v) for k, v in f.items() if isinstance(k, str) and re.match(r'^[A-Za-z_]\w*$', k) and fnum(v) is not None}
            try:
                f[name] = g(eval(expr, {'__builtins__': {}, 'abs': abs, 'min': min, 'max': max, 'sqrt': math.sqrt, 'log': math.log}, env))
                n_ok += 1
            except Exception:  # noqa: BLE001
                f[name] = None
        keys.append(name)
        derived_notes.append(f'{name} = {expr} (computed for {n_ok} of {len(ok)} traces; missing inputs -> blank)')
    run = {'mode': 'traces', 'pattern': a.pattern, 'n_files': len(files), 'n_ok': len(ok), 'x_col': a.x_col, 'y_col': a.y_col,
           'feature_stats': {}, 'outliers': {}, 'group_stats': {}, 'bad_files': [f for f in feats if f['status'] != 'ok'][:20],
           'features_csv': os.path.join(WORK, 'trace_features.csv')}
    for k in keys:
        vals = [(f['file'], f[k]) for f in ok if f.get(k) is not None]
        run['feature_stats'][k] = describe([v for _, v in vals])
        if a.group_regex:
            grp = {}
            for f in ok:
                if f.get(k) is not None:
                    grp.setdefault(f['group'], []).append((f['file'], f[k]))
            run['group_stats'][k] = {gk: describe([v for _, v in gv]) for gk, gv in sorted(grp.items())}
            fl = []
            for gk, gv in grp.items():
                o, _ = outliers([x for x, _ in gv], [v for _, v in gv])
                fl += [{**x, 'group': gk} for x in o]
            run['outliers'][k] = fl
        else:
            o, note = outliers([x for x, _ in vals], [v for _, v in vals])
            run['outliers'][k] = o
            run['rule'] = note
    os.makedirs(WORK, exist_ok=True)
    with open(run['features_csv'], 'w', newline='', encoding='utf-8') as fh:
        cols = ['file', 'group', 'status', 'n_points', 'data_sha1', 'sign_inverted_suspect', 'y_min', 'max_x_step',
                'x_at_max_x_step', 'max_x_step_vs_median', 'x_min', 'x_max', 'y_max', 'x_at_y_max', 'initial_slope', 'initial_slope_r2',
                'area', 'y_end', 'drop_after_peak_pct', 'x_reversals', 'max_step', 'x_at_max_step', 'max_step_pct_of_peak',
                'max_step_vs_median_step', 'ratio_to_group_median_before_jump', 'ratio_to_group_median_after_jump',
                'points_at_max', 'saturation_suspect', 'toe_x', 'toe_pct_of_x_range']
        cols += [k for k in keys if k not in cols]
        if meta:
            cols += ['meta_row'] + [c for c in meta['header'] if c not in cols]
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction='ignore')
        w.writeheader()
        for f in feats:
            w.writerow(f)
    md = [f'## traces {a.pattern}: {len(files)} files, {len(ok)} parsed (x col {a.x_col}, y col {a.y_col})', '',
          'Features per trace: y_max, x_at_y_max, initial_slope (linear fit on 10-30% of the rise to the peak), area (trapezoid), '
          'drop_after_peak_pct, max_step (largest single-point jump in y; its sign: + = jump up, - = drop) as % of peak. Outlier rule: |robust z|>3.5 or Tukey fences' + (' within each group' if a.group_regex else '') + '.', '']
    # key flags first (the detailed blocks below may be cut in the console)
    sat = [f['file'] + f" ({f['points_at_max']} pts at y_max {f['y_max']})" for f in ok if f.get('saturation_suspect')]
    run['saturation_suspects'] = sat
    toe = []
    for gname in sorted({f.get('group', 'all') for f in ok}):
        sub = [f for f in ok if f.get('group', 'all') == gname and f.get('toe_x') is not None]
        if len(sub) >= 4:
            mt = stt.median([f['toe_x'] for f in sub])
            for f in sub:
                step = (f['x_max'] - f['x_min']) / max(1, f['n_points'] - 1)
                if f['toe_x'] > 1.5 * mt and f['toe_x'] - mt > 3 * step:
                    toe.append(f"{f['file']} (toe_x {f['toe_x']} vs group median {g(mt)})")
    run['toe_suspects'] = toe
    md.append('### KEY FLAGS')
    md.append(f'- SATURATION/CLIPPING (>= 3 consecutive points exactly at the maximum = possible over-range; peak and '
              f'later features are lower bounds, not measurements): {sat if sat else "none"}')
    md.append(f'- TOE/SLACK (x travelled before y reaches 5 % of peak > 1.5x group median): {toe if toe else "none"}')
    inv = [f"{f['file']} (y_min {f['y_min']}, y_max {f['y_max']})" for f in ok if f.get('sign_inverted_suspect')]
    md.append(f'- SIGN-INVERTED suspects (signal mostly negative: polarity/channel sign; features of this trace are not '
              f'comparable until the sign is confirmed): {inv if inv else "none"}')
    by_sha = {}
    for f in ok:
        by_sha.setdefault(f.get('data_sha1'), []).append(f['file'])
    dups = [v for v in by_sha.values() if len(v) > 1]
    md.append(f'- DUPLICATE records (identical data under different file names: count once, find which name is right): '
              f'{dups if dups else "none"}')
    xj = [f"{f['file']} (x step {f['max_x_step']} at x {f['x_at_max_x_step']}, {f['max_x_step_vs_median']}x median step)"
          for f in ok if (f.get('max_x_step_vs_median') or 0) > 8]
    md.append(f'- X-DISCONTINUITY (one x step > 8x the median step: slip, re-seating, logging gap or spliced file): '
              f'{xj if xj else "none"}')
    run.update({'sign_inverted_suspects': inv, 'duplicate_records': dups, 'x_discontinuities': xj})
    if derived_notes:
        md.append('- DERIVED per-trace quantities (outliers and group statistics below include them): ' + '; '.join(derived_notes))
    sev = {}
    for k in keys:
        for f in run['outliers'][k]:
            if f.get('severity') in ('strong', 'moderate'):
                sev.setdefault(f['item'], []).append(f"{k} z {f.get('robust_z')} ({f.get('deviation_pct_of_median')}%)")
    md.append(f'- STRONG/MODERATE outliers by trace: ' + ('; '.join(f'{k}: ' + ', '.join(v) for k, v in sorted(sev.items())) if sev else 'none'))
    if meta:
        md += meta_report(meta, feats, ok, run, a)
    md += ['', '### DETAILS']
    for k in keys:
        md.append(f'- **{k}**: ' + ', '.join(f'{kk} {vv}' for kk, vv in run['feature_stats'][k].items()))
        for gk, d in run['group_stats'].get(k, {}).items():
            md.append(f'  - group {gk}: n {d.get("n")}, mean {d.get("mean")}, sd {d.get("sd")}, cv% {d.get("cv_pct")}')
        nw = sum(1 for f in run['outliers'][k] if f.get('severity') == 'watch')
        if nw:
            md.append(f'  - {nw} watch-level item(s) (normal-range variation unless other evidence; listed in profile.json)')
        for f in [x for x in run['outliers'][k] if x.get('severity') != 'watch'][:12]:
            ff = next((x for x in feats if x['file'] == f['item']), {})
            extra = {kk: ff.get(kk) for kk in ('max_step', 'x_at_max_step', 'ratio_to_group_median_before_jump', 'ratio_to_group_median_after_jump') if ff.get(kk) is not None}
            md.append(f'  - OUTLIER {f} {extra}')
        if len(run['outliers'][k]) > 12:
            md.append(f'  - ... {len(run["outliers"][k]) - 12} more in profile.json')
    for b in run['bad_files'][:10]:
        md.append(f'- UNPARSED {b}')
    md.append(f'Per-trace table: {run["features_csv"]}')
    save(run, md)
    print_lines(md)


def cmd_compare(a):
    header, data, h = table(a.file, a.header_row, a.where)
    ja, jb = col_index(header, a.a), col_index(header, a.b)
    jp = col_index(header, a.pair) if a.pair else None
    pairs = [((r[jp] if jp is not None else f'R{i + h + 2}'), fnum(r[ja]), fnum(r[jb])) for i, r in enumerate(data)]
    pairs = [p for p in pairs if p[1] is not None and p[2] is not None]
    d = [p[2] - p[1] for p in pairs]
    run = {'mode': 'compare', 'file': a.file, 'a': header[ja], 'b': header[jb], 'n_pairs': len(d)}
    if len(d) >= 2:
        md_ = stt.fmean(d)
        sd = stt.stdev(d)
        t = md_ / (sd / math.sqrt(len(d))) if sd > 0 else float('inf')
        p = 2 * (1 - t_cdf(abs(t), len(d) - 1)) if math.isfinite(t) else 0.0
        run.update({'mean_a': g(stt.fmean([p_[1] for p_ in pairs])), 'mean_b': g(stt.fmean([p_[2] for p_ in pairs])),
                    'mean_diff_b_minus_a': g(md_), 'sd_diff': g(sd), 'paired_t': g(t, 3) if math.isfinite(t) else 'inf',
                    'p_two_sided': g(p, 3), 'b_better_count': sum(1 for x in d if x > 0), 'ties': sum(1 for x in d if x == 0),
                    'per_pair': [{'pair': p_[0], 'a': p_[1], 'b': p_[2], 'diff': g(p_[2] - p_[1])} for p_ in pairs][:30],
                    'caution': 'paired t assumes independent pairs; overlapping CV splits are not independent, so treat p as optimistic'})
    md = [f'## compare {os.path.basename(a.file)}: {run["b"]} vs {run["a"]}', '', json.dumps(run, ensure_ascii=False)]
    save(run, md)
    print_lines(md)


def cmd_spec(a):
    """Inclusive tolerance check with a small epsilon (boundary values pass)."""
    header, data, h = table(a.file, a.header_row, a.where)
    j = col_index(header, a.col)
    idj = col_index(header, a.id) if a.id else None
    eps = a.eps
    rows, n_out = [], 0
    for i, r in enumerate(data):
        v = fnum(r[j])
        lab = f'{header[idj]}={r[idj]}' if idj is not None else f'R{i + h + 2}'
        if v is None:
            rows.append({'item': lab, 'value': r[j], 'verdict': 'missing'})
            continue
        lo_ok = a.min is None or v >= a.min - eps
        hi_ok = a.max is None or v <= a.max + eps
        if not (lo_ok and hi_ok):
            n_out += 1
            rows.append({'item': lab, 'value': v, 'verdict': 'OUT', 'limit': a.min if not lo_ok else a.max,
                         'excess': g(v - (a.min if not lo_ok else a.max))})
        elif (a.min is not None and abs(v - a.min) <= eps) or (a.max is not None and abs(v - a.max) <= eps):
            rows.append({'item': lab, 'value': v, 'verdict': 'on_limit (inside, inclusive)'})
    run = {'mode': 'spec', 'file': a.file, 'column': header[j], 'min': a.min, 'max': a.max, 'eps': eps, 'n': len(data),
           'n_out': n_out, 'flags': rows}
    md = [f'## spec {os.path.basename(a.file)} {header[j]} in [{a.min}, {a.max}] (inclusive, eps {eps}): {n_out} of {len(data)} out']
    md += [f'- {x}' for x in rows[:40]]
    save(run, md)
    print_lines(md)


def print_lines(md):
    txt = '\n'.join(md)
    if len(txt) > 6000:
        txt = txt[:5800] + '\n... (cut; full output in /app/output/data_profile.md and /app/work/profile.json)'
    print(txt)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    t = sp.add_parser('table')
    t.add_argument('file')
    for k in ('--group', '--x', '--y', '--where', '--id', '--rep-cols'):
        t.add_argument(k)
    t.add_argument('--header-row', type=int)
    t.add_argument('--log-y', action='store_true', help='fit ln(y) vs x (first-order kinetics: slope = -k)')
    r = sp.add_parser('traces')
    r.add_argument('pattern')
    r.add_argument('--x-col', type=int, default=0)
    r.add_argument('--y-col', type=int, default=1)
    r.add_argument('--group-regex')
    r.add_argument('--skip-rows', type=int, default=0)
    r.add_argument('--meta', help='metadata CSV (e.g. /app/work/tables/<workbook>__<sheet>.csv) joined to traces by file stem')
    r.add_argument('--meta-key', help='metadata column whose value matches the trace file stem (default first column)')
    r.add_argument('--meta-header-row', type=int)
    r.add_argument('--derive', action='append', help='NAME=EXPR over trace features and meta columns, e.g. '
                   '"r=area/x_max" (repeatable); included in stats/outliers')
    r.add_argument('--meta-features', help='features compared across metadata levels within each group (default initial_slope,y_max)')
    c = sp.add_parser('compare')
    c.add_argument('file')
    c.add_argument('--a', required=True)
    c.add_argument('--b', required=True)
    c.add_argument('--pair')
    c.add_argument('--where')
    c.add_argument('--header-row', type=int)
    q = sp.add_parser('spec')
    q.add_argument('file')
    q.add_argument('--col', required=True)
    q.add_argument('--min', type=float)
    q.add_argument('--max', type=float)
    q.add_argument('--eps', type=float, default=1e-9)
    q.add_argument('--id')
    q.add_argument('--where')
    q.add_argument('--header-row', type=int)
    a = ap.parse_args()
    {'table': cmd_table, 'traces': cmd_traces, 'compare': cmd_compare, 'spec': cmd_spec}[a.cmd](a)


if __name__ == '__main__':
    main()
