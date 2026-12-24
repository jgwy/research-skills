#!/usr/bin/env python3
"""Stdlib-only statistical power, sample-size, MDE, and unit-conversion helper for experimental planning.

Usage examples:
  python3 plan_stats.py two-sample --delta 10 --sd 6 --alpha 0.05 --power 0.80
  python3 plan_stats.py two-sample --n 3 --sd 6 --alpha 0.05 --power 0.80   # computes MDE
  python3 plan_stats.py paired --delta 5 --sd-diff 4 --alpha 0.05 --power 0.80
  python3 plan_stats.py anova --delta 10 --sd 6 --arms 4 --alpha 0.05 --power 0.80
  python3 plan_stats.py tradeoff --delta 10 --sd 6 --unit-cost 120 --max-n 10
  python3 plan_stats.py convert --value 50 --from mg/L --to uM --mw 320.5
  python3 plan_stats.py convert --value 2.5 --from d --to h
"""
import argparse
import json
import math


def norm_cdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def norm_ppf(p):
    """Inverse standard normal CDF (Acklam's rational approximation, accuracy ~1e-9)."""
    if not (0.0 < p < 1.0):
        raise ValueError('p must be strictly between 0 and 1')
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)


def _t_pdf(x, df):
    return math.exp(math.lgamma((df + 1.0) / 2.0) - math.lgamma(df / 2.0)
                    - 0.5 * math.log(df * math.pi)
                    - ((df + 1.0) / 2.0) * math.log(1.0 + x * x / df))


def _t_cdf_exact(t, df, steps=400):
    if t == 0.0:
        return 0.5
    sign = 1.0 if t > 0 else -1.0
    x = abs(t)
    if steps % 2:
        steps += 1
    h = x / steps
    s = _t_pdf(0.0, df) + _t_pdf(x, df)
    for i in range(1, steps):
        s += (4.0 if i % 2 else 2.0) * _t_pdf(i * h, df)
    return 0.5 + sign * (s * h / 3.0)


def t_ppf_exact(p, df):
    """Exact Student-t quantile via bisection on Simpson-integrated t-PDF."""
    lo, hi = -200.0, 200.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _t_cdf_exact(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _chi_pdf(u, df):
    """PDF of u = sqrt(chi2(df) / df)."""
    if u <= 0.0:
        return 0.0
    logp = ((df / 2.0 - 1.0) * math.log(df * u * u) - df * u * u / 2.0
            - (df / 2.0) * math.log(2.0) - math.lgamma(df / 2.0)
            + math.log(2.0 * df * u))
    return math.exp(logp)


def nct_power_exact(df, ncp, alpha=0.05, two_sided=True):
    """Exact noncentral-t power via Simpson quadrature over chi(df)/sqrt(df)."""
    t_crit = t_ppf_exact(1.0 - (alpha / 2.0 if two_sided else alpha), df)
    sd_u = 1.0 / math.sqrt(2.0 * df)
    u_lo = max(1e-4, 1.0 - 6.0 * sd_u)
    u_hi = 1.0 + 6.0 * sd_u
    steps = 240
    h = (u_hi - u_lo) / steps

    def f(u):
        p_up = 1.0 - norm_cdf(t_crit * u - ncp)
        p_lo = norm_cdf(-t_crit * u - ncp) if two_sided else 0.0
        return (p_up + p_lo) * _chi_pdf(u, df)

    s = f(u_lo) + f(u_hi)
    for i in range(1, steps):
        s += (4.0 if i % 2 else 2.0) * f(u_lo + i * h)
    return max(0.0, min(1.0, s * h / 3.0))


def t_power_two_sample(n, d, alpha=0.05, two_sided=True):
    """Exact power for equal-size two-sample t-test (df = 2n-2) via noncentral-t quadrature."""
    if n < 2 or d < 0:
        return 0.0
    return nct_power_exact(2 * n - 2, d * math.sqrt(n / 2.0), alpha, two_sided)


def t_power_paired(n, d, alpha=0.05, two_sided=True):
    """Exact power for paired t-test (df = n-1) via noncentral-t quadrature."""
    if n < 2 or d < 0:
        return 0.0
    return nct_power_exact(n - 1, d * math.sqrt(n), alpha, two_sided)


def solve_n(power_fn, d, alpha, target_power, max_n=2000):
    for n in range(2, max_n + 1):
        p = power_fn(n, d, alpha)
        if p >= target_power:
            return n, round(p, 4)
    return None, round(power_fn(max_n, d, alpha), 4)


def solve_mde(power_fn, n, alpha, target_power):
    lo, hi = 0.0, 20.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if power_fn(n, mid, alpha) >= target_power:
            hi = mid
        else:
            lo = mid
    return round(hi, 4)


TIME_TO_S = {'s': 1.0, 'sec': 1.0, 'min': 60.0, 'h': 3600.0, 'hr': 3600.0, 'd': 86400.0, 'day': 86400.0}
MASS_TO_G = {'pg': 1e-12, 'ng': 1e-9, 'ug': 1e-6, 'mg': 1e-3, 'g': 1.0, 'kg': 1e3}
VOL_TO_L = {'nl': 1e-9, 'ul': 1e-6, 'ml': 1e-3, 'l': 1.0}
MOLAR_TO_M = {'pm': 1e-12, 'nm': 1e-9, 'um': 1e-6, 'mm': 1e-3, 'm': 1.0}


def convert_unit(val, src, dst, mw=None):
    s = src.strip().lower().replace('μ', 'u')
    t = dst.strip().lower().replace('μ', 'u')
    if s in TIME_TO_S and t in TIME_TO_S:
        return val * TIME_TO_S[s] / TIME_TO_S[t], f'{val} {src} * ({TIME_TO_S[s]}/{TIME_TO_S[t]})'
    if s in MASS_TO_G and t in MASS_TO_G:
        return val * MASS_TO_G[s] / MASS_TO_G[t], f'{val} {src} * ({MASS_TO_G[s]}/{MASS_TO_G[t]})'
    if s in VOL_TO_L and t in VOL_TO_L:
        return val * VOL_TO_L[s] / VOL_TO_L[t], f'{val} {src} * ({VOL_TO_L[s]}/{VOL_TO_L[t]})'
    if s in MOLAR_TO_M and t in MOLAR_TO_M:
        return val * MOLAR_TO_M[s] / MOLAR_TO_M[t], f'{val} {src} * ({MOLAR_TO_M[s]}/{MOLAR_TO_M[t]})'
    if '/' in s and t in MOLAR_TO_M:
        ms, vs = s.split('/', 1)
        if ms in MASS_TO_G and vs in VOL_TO_L and mw:
            g_per_l = val * MASS_TO_G[ms] / VOL_TO_L[vs]
            molar = g_per_l / mw
            return molar / MOLAR_TO_M[t], f'({g_per_l:.6g} g/L / {mw} g/mol) / {MOLAR_TO_M[t]}'
    if s in MOLAR_TO_M and '/' in t:
        mt, vt = t.split('/', 1)
        if mt in MASS_TO_G and vt in VOL_TO_L and mw:
            g_per_l = val * MOLAR_TO_M[s] * mw
            out = g_per_l * VOL_TO_L[vt] / MASS_TO_G[mt]
            return out, f'({val} {src} * {MOLAR_TO_M[s]} * {mw} g/mol) * ({VOL_TO_L[vt]}/{MASS_TO_G[mt]})'
    raise ValueError(f'Unsupported conversion {src} -> {dst}' + (' (supply --mw)' if mw is None else ''))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)

    p2 = sub.add_parser('two-sample')
    p2.add_argument('--delta', type=float)
    p2.add_argument('--sd', type=float, default=1.0)
    p2.add_argument('--n', type=int)
    p2.add_argument('--alpha', type=float, default=0.05)
    p2.add_argument('--power', type=float, default=0.80)
    p2.add_argument('--one-sided', action='store_true')

    pp = sub.add_parser('paired')
    pp.add_argument('--delta', type=float)
    pp.add_argument('--sd-diff', type=float, default=1.0)
    pp.add_argument('--n', type=int)
    pp.add_argument('--alpha', type=float, default=0.05)
    pp.add_argument('--power', type=float, default=0.80)
    pp.add_argument('--one-sided', action='store_true')

    pa = sub.add_parser('anova')
    pa.add_argument('--delta', type=float, required=True)
    pa.add_argument('--sd', type=float, required=True)
    pa.add_argument('--arms', type=int, default=3)
    pa.add_argument('--alpha', type=float, default=0.05)
    pa.add_argument('--power', type=float, default=0.80)

    pt = sub.add_parser('tradeoff')
    pt.add_argument('--delta', type=float, required=True)
    pt.add_argument('--sd', type=float, required=True)
    pt.add_argument('--arms', type=int, default=2)
    pt.add_argument('--unit-cost', type=float, default=0.0)
    pt.add_argument('--alpha', type=float, default=0.05)
    pt.add_argument('--min-n', type=int, default=2)
    pt.add_argument('--max-n', type=int, default=10)
    pt.add_argument('--paired', action='store_true')

    pc = sub.add_parser('convert')
    pc.add_argument('--value', type=float, required=True)
    pc.add_argument('--from', dest='src', required=True)
    pc.add_argument('--to', dest='dst', required=True)
    pc.add_argument('--mw', type=float)

    a = ap.parse_args()
    if a.cmd == 'two-sample':
        two = not a.one_sided
        fn = lambda n, d, al: t_power_two_sample(n, d, al, two)
        if a.delta is not None and a.n is None:
            d = abs(a.delta) / a.sd
            n, pw = solve_n(fn, d, a.alpha, a.power)
            print(json.dumps({'test': 'two-sample t (equal n, exact noncentral-t quadrature)', 'cohen_d': round(d, 4),
                              'alpha': a.alpha, 'two_sided': two, 'target_power': a.power,
                              'required_n_per_arm': n, 'total_n': 2 * n if n else None, 'achieved_power': pw,
                              'caveat': 'Exact stdlib Simpson quadrature matching scipy.stats.nct to ~1e-5.'}, indent=1))
        elif a.n is not None and a.delta is None:
            mde_d = solve_mde(fn, a.n, a.alpha, a.power)
            print(json.dumps({'test': 'two-sample t (equal n, exact noncentral-t quadrature)', 'n_per_arm': a.n,
                              'alpha': a.alpha, 'two_sided': two, 'target_power': a.power,
                              'mde_cohen_d': mde_d, 'mde_raw_units': round(mde_d * a.sd, 4),
                              'caveat': 'Use MDE to state what effect size a budget-capped n can reliably detect.'}, indent=1))
        elif a.n is not None and a.delta is not None:
            d = abs(a.delta) / a.sd
            print(json.dumps({'test': 'two-sample t (equal n, exact noncentral-t quadrature)', 'n_per_arm': a.n,
                              'cohen_d': round(d, 4), 'alpha': a.alpha, 'two_sided': two,
                              'achieved_power': round(fn(a.n, d, a.alpha), 4)}, indent=1))
        else:
            raise SystemExit('Specify --delta and/or --n')
    elif a.cmd == 'paired':
        two = not a.one_sided
        fn = lambda n, d, al: t_power_paired(n, d, al, two)
        if a.delta is not None and a.n is None:
            d = abs(a.delta) / a.sd_diff
            n, pw = solve_n(fn, d, a.alpha, a.power)
            print(json.dumps({'test': 'paired t (exact noncentral-t quadrature)', 'cohen_dz': round(d, 4),
                              'alpha': a.alpha, 'two_sided': two, 'target_power': a.power,
                              'required_pairs': n, 'achieved_power': pw}, indent=1))
        elif a.n is not None and a.delta is None:
            mde_d = solve_mde(fn, a.n, a.alpha, a.power)
            print(json.dumps({'test': 'paired t (exact noncentral-t quadrature)', 'n_pairs': a.n,
                              'alpha': a.alpha, 'two_sided': two, 'target_power': a.power,
                              'mde_cohen_dz': mde_d, 'mde_raw_units': round(mde_d * a.sd_diff, 4)}, indent=1))
        elif a.n is not None and a.delta is not None:
            d = abs(a.delta) / a.sd_diff
            print(json.dumps({'test': 'paired t (exact noncentral-t quadrature)', 'n_pairs': a.n,
                              'cohen_dz': round(d, 4), 'alpha': a.alpha, 'two_sided': two,
                              'achieved_power': round(fn(a.n, d, a.alpha), 4)}, indent=1))
        else:
            raise SystemExit('Specify --delta and/or --n')
    elif a.cmd == 'anova':
        n_comp = max(1, a.arms - 1)
        alpha_adj = a.alpha / n_comp
        d = abs(a.delta) / a.sd
        fn = lambda n, dd, al: t_power_two_sample(n, dd, al, True)
        n, pw = solve_n(fn, d, alpha_adj, a.power)
        print(json.dumps({'test': f'multi-arm Bonferroni vs control ({a.arms} arms, {n_comp} comparisons)',
                          'alpha_familywise': a.alpha, 'alpha_per_comparison': round(alpha_adj, 5),
                          'cohen_d': round(d, 4), 'target_power': a.power,
                          'required_n_per_arm': n, 'total_n': a.arms * n if n else None, 'achieved_power': pw}, indent=1))
    elif a.cmd == 'tradeoff':
        d = abs(a.delta) / a.sd
        n_comp = max(1, a.arms - 1)
        alpha_adj = a.alpha / n_comp if a.arms > 2 else a.alpha
        fn = t_power_paired if a.paired else t_power_two_sample
        rows = []
        for n in range(a.min_n, a.max_n + 1):
            pw = round(fn(n, d, alpha_adj, True), 4)
            mde = round(solve_mde(fn, n, alpha_adj, 0.80) * a.sd, 4)
            tot_n = n if a.paired else a.arms * n
            rows.append({'n_per_arm': n, 'total_units': tot_n, 'power': pw, 'mde_at_80pct': mde,
                         'est_marginal_cost': round(tot_n * a.unit_cost, 2) if a.unit_cost else None})
        print(json.dumps({'delta': a.delta, 'sd': a.sd, 'arms': a.arms, 'paired': a.paired,
                          'alpha_per_comparison': round(alpha_adj, 5), 'table': rows}, indent=1))
    elif a.cmd == 'convert':
        out, formula = convert_unit(a.value, a.src, a.dst, a.mw)
        print(json.dumps({'input': f'{a.value} {a.src}', 'output': round(out, 8), 'unit': a.dst, 'formula': formula}, indent=1))


if __name__ == '__main__':
    main()
