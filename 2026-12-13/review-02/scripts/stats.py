#!/usr/bin/env python3
"""Deterministic statistics recomputation for the review (Python stdlib only).

Every call prints its result and appends a record (id R1, R2, ...) to /app/work/recompute.jsonl; finalize.py puts
the log into result.json and the report, and a finding cites a record with "recompute": ["R3"].
Optional on every command: --label "outcome A" --reported "t=2.21, p=0.034"
(the paper's own numbers, so the record shows reported vs recomputed side by side).

Commands (numbers as printed in the paper):
  t2 M1 SD1 N1 M2 SD2 N2        two independent groups: Student and Welch t, df, p, Cohen's d, 95% CI of M1-M2
  paired-rows FILE --unit ID --condition FIELD --value FIELD --before REF --after TARGET [--required N | --available] [--replicate ID | --repeat MATCHED_ID] [--combine mean|median] [--resolution STEP] [--level P | --sign lower|higher|two-sided --alpha '<P'] [--out FILE]
  paired MDIFF SDDIFF N          paired / one-sample t on differences: t, df, p, dz, 95% CI
  prepost M_PRE SD_PRE M_POST SD_POST N [R]   paired t bounds when only pre/post SDs are given (R = assumed
                                 pre-post correlation, default reports r=0, 0.5, 0.8)
  p t T DF | p z Z | p chi2 X DF | p F F DF1 DF2   two-sided p for a reported statistic (F/chi2: upper tail)
  chi2 "a b; c d"                contingency table: chi2 (and Yates for 2x2), df, p, expected counts, cells < 5
  ci EST LO HI [--log] [--level P --wald | --level P --df DF]   geometry and optional two-sided normal or t inversion
  holm ALPHA P1 P2 ...           family of raw two-sided p values, Holm adjustment in input order
  pct K N                        k/n percentage
  sum TOTAL A B C ...            do the parts add up to the total
  power D N1 N2 [ALPHA]          achieved power of a two-sided two-sample t test for standardised effect D
  n D [POWER] [ALPHA]            n per group for a two-sample t test (normal approximation + 1)
  span START END                 months between two dates (YYYY-MM or YYYY-MM-DD), inclusive and exclusive
  log                            print the recomputation log
"""
import json
import math
import os
import sys
import time

WORK = os.environ.get("RV_WORK", "/app/work")
LOG = os.path.join(WORK, "recompute.jsonl")


# ---------- special functions (Numerical Recipes style) ----------
def _betacf(a, b, x):
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = 1.0 + aa / c
        c = c if abs(c) > 1e-300 else 1e-300
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-12:
            break
    return h


def betai(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    bt = math.exp(lbt)
    if x < (a + 1) / (a + b + 2):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1 - x) / b


def gammq(a, x):
    """Upper regularised incomplete gamma Q(a, x)."""
    if x <= 0:
        return 1.0
    if x < a + 1:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(500):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-14:
                break
        return 1.0 - s * math.exp(-x + a * math.log(x) - math.lgamma(a))
    b, c, d = x + 1 - a, 1e300, 1.0 / (x + 1 - a)
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
        c = b + an / c
        c = c if abs(c) > 1e-300 else 1e-300
        de = d * c
        h *= de
        if abs(de - 1) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def p_t(t, df):
    return betai(df / 2.0, 0.5, df / (df + t * t))


def p_z(z):
    return math.erfc(abs(z) / math.sqrt(2))


def p_chi2(x, df):
    return gammq(df / 2.0, x / 2.0)


def p_f(f, d1, d2):
    return betai(d2 / 2.0, d1 / 2.0, d2 / (d2 + d1 * f))


def phi(z):
    return 0.5 * math.erfc(-z / math.sqrt(2))


def z_q(p):
    """Inverse standard normal CDF (Acklam) refined by one Newton step."""
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    pl = 0.02425
    if p < pl:
        q = math.sqrt(-2 * math.log(p))
        x = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    elif p > 1 - pl:
        q = math.sqrt(-2 * math.log(1 - p))
        x = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    else:
        q = p - 0.5
        r = q * q
        x = (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
            (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    e = phi(x) - p
    return x - e * math.sqrt(2 * math.pi) * math.exp(x * x / 2)


def t_q(p, df):
    """Quantile of Student t (bisection on the CDF)."""
    lo, hi = 0.0, 1000.0
    target = 2 * (1 - p)  # two-sided tail
    for _ in range(200):
        mid = (lo + hi) / 2
        if p_t(mid, df) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def fmt_p(p):
    if p == 0:
        return "below numerical precision"
    if p < 0.0001:
        return f"{p:.2e}"
    return f"{p:.4f}"


def r(x, n=3):
    return round(x, n)


# ---------- commands ----------
def cmd_t2(a):
    m1, s1, n1, m2, s2, n2 = map(float, a[:6])
    diff = m1 - m2
    df = n1 + n2 - 2
    sp = math.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / df)
    se = sp * math.sqrt(1 / n1 + 1 / n2)
    t = diff / se
    sew = math.sqrt(s1 ** 2 / n1 + s2 ** 2 / n2)
    tw = diff / sew
    dfw = sew ** 4 / ((s1 ** 2 / n1) ** 2 / (n1 - 1) + (s2 ** 2 / n2) ** 2 / (n2 - 1))
    tc = t_q(0.975, df)
    d = diff / sp
    se_d = math.sqrt((n1 + n2) / (n1 * n2) + d * d / (2 * (n1 + n2)))
    return {"diff": r(diff, 4), "pooled_sd": r(sp, 4), "t_student": r(t), "df": int(df), "p_student": fmt_p(p_t(t, df)),
            "t_welch": r(tw), "df_welch": r(dfw, 1), "p_welch": fmt_p(p_t(tw, dfw)),
            "cohen_d": r(d), "d_95ci": [r(d - 1.96 * se_d), r(d + 1.96 * se_d)],
            "diff_95ci": [r(diff - tc * se, 4), r(diff + tc * se, 4)]}


def cmd_pair_table(a):
    from paired_rows import analyze
    return analyze(a,t_q)


def cmd_paired(a):
    md, sd, n = map(float, a[:3])
    se = sd / math.sqrt(n)
    t = md / se
    df = n - 1
    tc = t_q(0.975, df)
    return {"t": r(t), "df": int(df), "p": fmt_p(p_t(t, df)), "dz": r(md / sd), "mean_diff_95ci": [r(md - tc * se, 4), r(md + tc * se, 4)]}


def cmd_prepost(a):
    m1, s1, m2, s2, n = map(float, a[:5])
    rs = [float(a[5])] if len(a) > 5 else [0.0, 0.5, 0.8]
    out = {"mean_change": r(m2 - m1, 4)}
    for rr in rs:
        sdd = math.sqrt(max(s1 ** 2 + s2 ** 2 - 2 * rr * s1 * s2, 1e-12))
        t = (m2 - m1) / (sdd / math.sqrt(n))
        out[f"r={rr}"] = {"sd_diff": r(sdd, 4), "t": r(t), "df": int(n - 1), "p": fmt_p(p_t(t, n - 1))}
    out["note"] = "pre/post SDs do not give the SD of the differences; t depends on the unknown pre-post correlation r"
    return out


def cmd_p(a):
    kind = a[0].lower()
    if kind == "t":
        t, df = float(a[1]), float(a[2])
        return {"stat": f"t({a[2]})={a[1]}", "p_two_sided": fmt_p(p_t(t, df))}
    if kind == "z":
        return {"stat": f"z={a[1]}", "p_two_sided": fmt_p(p_z(float(a[1])))}
    if kind == "chi2":
        x, df = float(a[1]), float(a[2])
        if x < 0 or df <= 0:
            return {"stat": f"chi2({a[2]})={a[1]}", "error": "statistic or df out of range"}
        return {"stat": f"chi2({a[2]})={a[1]}", "p_upper": fmt_p(p_chi2(x, df))}
    if kind == "f":
        f, d1, d2 = float(a[1]), float(a[2]), float(a[3])
        if f < 0 or d1 <= 0 or d2 <= 0:
            return {"stat": f"F({a[2]},{a[3]})={a[1]}", "error": "statistic or df out of range"}
        return {"stat": f"F({a[2]},{a[3]})={a[1]}", "p_upper": fmt_p(p_f(f, d1, d2))}
    raise ValueError("p needs t|z|chi2|F")


def cmd_chi2(a):
    rows = [[float(x) for x in row.replace(",", " ").split()] for row in " ".join(a).split(";") if row.strip()]
    nr, nc = len(rows), len(rows[0])
    if any(len(x) != nc for x in rows):
        raise ValueError("rows must have equal length")
    tot = sum(map(sum, rows))
    rs = [sum(x) for x in rows]
    cs = [sum(rows[i][j] for i in range(nr)) for j in range(nc)]
    exp = [[rs[i] * cs[j] / tot for j in range(nc)] for i in range(nr)]
    x2 = sum((rows[i][j] - exp[i][j]) ** 2 / exp[i][j] for i in range(nr) for j in range(nc) if exp[i][j] > 0)
    df = (nr - 1) * (nc - 1)
    low = sum(1 for i in range(nr) for j in range(nc) if exp[i][j] < 5)
    out = {"n": tot, "row_totals": rs, "col_totals": cs, "chi2": r(x2), "df": df, "p": fmt_p(p_chi2(x2, df)),
           "expected": [[r(e, 2) for e in x] for x in exp], "cells_expected_lt5": f"{low}/{nr * nc}",
           "min_expected": r(min(min(x) for x in exp), 2)}
    if nr == 2 and nc == 2:
        y = sum(max(abs(rows[i][j] - exp[i][j]) - 0.5, 0) ** 2 / exp[i][j] for i in range(2) for j in range(2))
        out["chi2_yates"] = r(y)
        out["p_yates"] = fmt_p(p_chi2(y, 1))
    if low:
        out["note"] = "expected counts < 5: chi-square approximation doubtful"
    return out


def cmd_ci(a):
    """Inspect interval geometry. Invert only an identified symmetric normal or t interval."""
    import argparse
    parser = argparse.ArgumentParser(prog="stats.py ci")
    parser.add_argument("estimate", type=float)
    parser.add_argument("low", type=float)
    parser.add_argument("high", type=float)
    parser.add_argument("--level", type=float)
    parser.add_argument("--null", type=float)
    parser.add_argument("--log", action="store_true")
    method = parser.add_mutually_exclusive_group()
    method.add_argument("--df", type=float)
    method.add_argument("--wald", action="store_true")
    args = parser.parse_args(a)
    null = args.null if args.null is not None else (1.0 if args.log else 0.0)
    values=(args.estimate,args.low,args.high,null)
    if not all(map(math.isfinite,values)) or args.low>=args.high:
        raise ValueError("Use finite values and an interval of positive width")
    if args.log and min(values)<=0:
        raise ValueError("--log requires a positive estimate, limits and null")
    e,lo,hi,origin = tuple(map(math.log,values)) if args.log else values
    half=(hi-lo)/2
    midpoint=lo+half
    relative_offset=abs(e-midpoint)/half
    out={"inside":lo<=e<=hi,"contains_null":lo<=origin<=hi,"null":null,
         "midpoint":r(math.exp(midpoint) if args.log else midpoint,6),
         "lower_arm":r(e-lo,6),"upper_arm":r(hi-e,6),
         "asymmetry":r(relative_offset,6),"scale":"log" if args.log else "linear"}
    if args.level is None or not (args.wald or args.df is not None):
        out["note"]="Geometry only. A two-sided confidence level and a compatible symmetric sampling model are needed for inversion."
        return out
    level=args.level/100 if args.level>1 else args.level
    if not 0 < level < 1:
        raise ValueError("Supply a confidence level as a probability or percent")
    if args.df is not None and not (math.isfinite(args.df) and args.df>0):
        raise ValueError("Positive finite degrees of freedom required")
    out["confidence_level"]=level
    if relative_offset>0.01:
        out["note"]="Asymmetric about the estimate on the selected scale. Check rounding or the interval construction before inversion."
        return out
    quantile=(1+level)/2
    if quantile>=1:
        raise ValueError("Confidence level exceeds floating-point tail precision")
    critical=z_q(quantile) if args.wald else t_q(quantile,args.df)
    if not args.wald and critical>=999.99:
        raise ValueError("Required t quantile exceeds the supported numerical range")
    se=half/critical
    stat=(e-origin)/se
    prob=p_z(stat) if args.wald else p_t(stat,args.df)
    out.update(method="normal" if args.wald else "Student t",implied_se=r(se,7),
               statistic=r(stat,7),p_two_sided=fmt_p(prob),
               note="Approximation from displayed endpoints. Compare only with the same contrast and adjustment.")
    if args.df is not None:out["df"]=args.df
    return out


def cmd_holm(a):
    """Return familywise adjusted p values for a stated family, in its original order."""
    from decimal import Decimal
    alpha,*values=map(Decimal,a)
    if not values or not alpha.is_finite() or not Decimal(0)<alpha<Decimal(1):
        raise ValueError("Supply alpha and all raw p values in the family")
    if any(not v.is_finite() or not 0<=v<=1 for v in values):
        raise ValueError("Each p must be between zero and one")
    result=[None]*len(values)
    previous=Decimal(0)
    for rank,index in enumerate(sorted(range(len(values)),key=lambda j:values[j])):
        previous=min(Decimal(1),max(previous,(len(values)-rank)*values[index]))
        result[index]={"index":index+1,"raw":str(values[index]),"adjusted":str(previous),
                       "relation":"below" if previous<alpha else "above" if previous>alpha else "at threshold"}
    return {"family_size":len(values),"alpha":str(alpha),"values":result,
            "note":"Use the declared family. Values at a rounded threshold require more precision and the specified decision convention."}


def cmd_pct(a):
    k, n = float(a[0]), float(a[1])
    return {"percent": r(100 * k / n, 2)}


def cmd_sum(a):
    tot = float(a[0])
    parts = [float(x) for x in a[1:]]
    s = sum(parts)
    return {"sum_of_parts": r(s, 4), "total": tot, "difference": r(s - tot, 4), "adds_up": abs(s - tot) < 1e-9}


def cmd_power(a):
    d, n1, n2 = float(a[0]), float(a[1]), float(a[2])
    alpha = float(a[3]) if len(a) > 3 else 0.05
    ncp = abs(d) * math.sqrt(n1 * n2 / (n1 + n2))
    df = n1 + n2 - 2
    tc = t_q(1 - alpha / 2, df)
    pw = phi(ncp - tc) + phi(-ncp - tc)
    return {"d": d, "n1": n1, "n2": n2, "alpha": alpha, "power_approx": r(pw), "ncp": r(ncp),
            "method": "normal approximation to the noncentral t (two-sided)"}


def cmd_n(a):
    d = float(a[0])
    pw = float(a[1]) if len(a) > 1 else 0.8
    alpha = float(a[2]) if len(a) > 2 else 0.05
    n = 2 * ((z_q(1 - alpha / 2) + z_q(pw)) / d) ** 2
    return {"d": d, "power": pw, "alpha": alpha, "n_per_group": math.ceil(n + 1), "n_raw": r(n, 2),
            "method": "normal approximation, +1 per group for the t distribution"}


def _date(s):
    p = [int(x) for x in s.replace("/", "-").split("-")]
    return p[0], p[1] if len(p) > 1 else 1


def cmd_span(a):
    y1, m1 = _date(a[0])
    y2, m2 = _date(a[1])
    ex = (y2 - y1) * 12 + (m2 - m1)
    return {"months_exclusive": ex, "months_inclusive": ex + 1}


CMDS = {"paired-rows":cmd_pair_table, "t2": cmd_t2, "paired": cmd_paired, "prepost": cmd_prepost, "p": cmd_p, "chi2": cmd_chi2, "ci": cmd_ci,
        "holm": cmd_holm, "pct": cmd_pct, "sum": cmd_sum, "power": cmd_power, "n": cmd_n, "span": cmd_span}


def read_log():
    out = []
    try:
        with open(LOG, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except Exception:
                        pass
    except OSError:
        pass
    return out


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return
    label = reported = ""
    rest = []
    i = 0
    while i < len(argv):
        if argv[i] == "--label" and i + 1 < len(argv):
            label = argv[i + 1]
            i += 2
        elif argv[i] == "--reported" and i + 1 < len(argv):
            reported = argv[i + 1]
            i += 2
        else:
            rest.append(argv[i])
            i += 1
    cmd = rest[0]
    if cmd == "log":
        for x in read_log():
            print(json.dumps(x, ensure_ascii=False))
        return
    if cmd not in CMDS:
        print(f"unknown command {cmd}; use one of {sorted(CMDS)}")
        sys.exit(2)
    try:
        res = CMDS[cmd](rest[1:])
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {e}. Usage:\n" + "\n".join(l for l in __doc__.splitlines() if l.strip().startswith(cmd + " ")))
        sys.exit(2)
    rid = f"R{len(read_log()) + 1}"
    rec = {"id": rid, "command": " ".join([cmd] + rest[1:]), "label": label, "reported": reported, "result": res,
           "at": time.strftime("%H:%M:%S", time.gmtime())}
    try:
        os.makedirs(WORK, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        rid += " (not logged)"
    print(f"{rid} {cmd} {label} | reported: {reported or '-'}")
    print(json.dumps(res, ensure_ascii=False))
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from rvlib import pace_line
        print(pace_line())
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
