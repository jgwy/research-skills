#!/usr/bin/env python3
"""Numeric substitution and unit/dimension checks for parsed formulas.

usage: fx_calc.py [--spec /app/work/calc.json] [--work /app/work]
spec = {"checks": [ {"id": "N1", "formula": "F02", "side": -1, "expr": "<optional python rhs>",
                      "values": {"<py name>": {"value": 0.50, "unit": "m", "source_id": "P007", "quote": "..."}},
                      "expected": {"value": 3.2, "unit": "kPa", "source_id": "...", "quote": "..."},
                      "purpose": "recompute Table 3 pressure"} ],
        "dimchecks": [ {"id": "U1", "formula": "F01", "side": -1, "expr": "<optional>", "lhs_unit": "kPa",
                        "units": {"rho": "kg m-3", "g": "m s-2", "h": "m"}} ]}
Writes /app/work/calc_results.json and prints one line per check. Values are converted to SI; every result is
reported in the expected unit (or SI). No value is ever invented: a missing symbol makes the check not_computable.
"""
import argparse
import operator
from decimal import Decimal
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxlib as fx  # noqa: E402


def num(v):
    if isinstance(v, (int, float)):
        if not math.isfinite(v):
            raise ValueError('Nonfinite substitution')
        return float(v)
    s = str(v).strip().replace('−', '-').replace(',', '').replace(' ', '')
    m = re.fullmatch(r'([+-]?[0-9.]+)(?:[×x\*]10\^?\(?([+-]?[0-9]+)\)?|[eE]([+-]?[0-9]+))?', s)
    if not m:
        raise ValueError('not a number: %r' % v)
    exp = m.group(2) or m.group(3)
    value = float(m.group(1) + ('e' + exp if exp else ''))
    if not math.isfinite(value):
        raise ValueError('Nonfinite substitution')
    return value


def rounding_step(value):
    literal = str(value).strip().replace('−','-').replace(',','').replace(' ','')
    literal = re.sub(r'[×x*]10\^?\(?([-+]?\d+)\)?', r'e\1', literal)
    return float(Decimal(1).scaleb(Decimal(literal).as_tuple().exponent))


def domain_checks(check, env):
    """Compare source-specified real branch inequalities in the same dimensions."""
    relations = {'<':operator.lt, '<=':operator.le, '>':operator.gt, '>=':operator.ge, '!=':operator.ne}
    evidence = []
    rules = check.get('domain') or []
    if isinstance(rules, str):
        rules = [rules]
    for constraint in rules:
        parts = re.split(r'(<=|>=|!=|<|>)', constraint)
        if len(parts)!=3:
            raise ValueError(f'Use a single inequality per constraint: {constraint}')
        lhs, relation, rhs = [x.strip() for x in parts]
        left = fx.safe_eval(lhs, env)
        right = fx.safe_eval(rhs, env)
        if lhs != '0' and rhs != '0':
            left._same(right, 'domain comparison')
        evidence.append({'condition':constraint,'left_si':left.v,'right_si':right.v,
                         'satisfied':relations[relation](left.v,right.v)})
    return evidence


def unit_of(u, warn):
    try:
        return fx.parse_unit(u), True
    except ValueError as ex:
        warn.append('%s: dimension check skipped for this unit' % ex)
        return (1.0, (0,) * 7), False


def load_formulas(work):
    p = os.path.join(work, 'formulas.json')
    if not os.path.exists(p):
        return {}
    return {r['fid']: r for r in fx.load_json(p)['formulas']}


def pick_expr(chk, forms):
    if chk.get('expr'):
        return chk['expr'], 'agent-written expression'
    r = forms.get(chk.get('formula', ''))
    if not r:
        return None, 'unknown formula id %s and no expr' % chk.get('formula')
    py = r['python']
    if not py.get('evaluable') or not py.get('sides'):
        return None, 'formula not auto-evaluable (%s); pass "expr"' % '; '.join(py.get('problems', []))
    sides = py['sides']
    side = chk.get('side', -1)
    try:
        return sides[side], 'auto from MathML (side %s of %s)' % (side, py['expr'])
    except IndexError:
        return None, 'side %s out of range for %s' % (side, py['expr'])


def diagnose(ratio):
    if ratio == 0 or not math.isfinite(ratio):
        return 'computed value is zero or not finite'
    if ratio < 0:
        if abs(abs(ratio) - 1) < 0.02:
            return 'SIGN error: same magnitude, opposite sign'
        return 'opposite sign and different magnitude'
    k = math.log10(ratio)
    kr = round(k)
    if kr != 0 and abs(k - kr) < 0.03:
        return 'ORDER-OF-MAGNITUDE error: ratio 10^%d (unit prefix or power-of-ten slip?)' % kr
    for f, name in ((2, 'factor 2'), (0.5, 'factor 1/2'), (math.pi, 'factor pi'), (1 / math.pi, 'factor 1/pi'),
                    (4, 'factor 4'), (0.25, 'factor 1/4'), (1e3 / 1e3 * 100, 'factor 100 (percent?)'), (0.01, 'factor 1/100 (percent?)')):
        if abs(ratio / f - 1) < 0.02:
            return 'constant-factor discrepancy: %s' % name
    return 'ratio computed/expected = %.4g' % ratio


def run_check(chk, forms):
    warn = []
    res = {'id': chk.get('id', '?'), 'formula': chk.get('formula', ''), 'purpose': chk.get('purpose', ''), 'warnings': warn}
    if chk.get('role'):
        res['role'] = chk['role']
    expr, how = pick_expr(chk, forms)
    res['expression'] = expr
    res['expression_source'] = how
    if not expr:
        res['verdict'] = 'not_computable'
        res['reason'] = how
        return res
    names = fx.names_in(expr)
    vals = chk.get('values', {}) or {}
    env, used, dim_ok = {}, {}, True
    for n, v in vals.items():
        if not isinstance(v, dict):
            v = {'value': v}
        try:
            x = num(v.get('value'))
        except ValueError as ex:
            warn.append(str(ex))
            continue
        (sc, d), ok = unit_of(v.get('unit', ''), warn)
        dim_ok = dim_ok and ok
        offset = 0.0
        if v.get('unit', '') in ('°C','℃','degC'):
            if v.get('temperature') not in ('absolute','difference'):
                return dict(res,verdict='not_computable',reason=f"Specify temperature=absolute or difference for {n}.")
            if v['temperature'] == 'absolute':
                offset = 273.15
        env[n] = fx.Q(x * sc + offset, d)
        used[n] = {'value': v.get('value'), 'unit': v.get('unit', ''), 'si': env[n].v, 'temperature':v.get('temperature'), 'source_id': v.get('source_id', ''),
                   'quote': v.get('quote', ''), 'basis': v.get('basis', '')}
    missing = sorted(names - set(env))
    res['inputs'] = used
    if missing:
        res['verdict'] = 'not_computable'
        res['reason'] = 'missing input values for %s (no value given for them in the check spec)' % ', '.join(missing)
        return res
    if not dim_ok:
        return dict(res,verdict='not_computable',reason='A supplied unit is unrecognized; check its source before substitution.')
    if chk.get('domain'):
        try:
            res['domain'] = domain_checks(chk,env)
        except (fx.DimError,KeyError,TypeError,SyntaxError,ValueError,ArithmeticError) as exc:
            return dict(res,verdict='not_computable',reason=f'Domain could not be evaluated: {exc}')
        if not all(rule['satisfied'] for rule in res['domain']):
            return dict(res,verdict='outside_domain',reason='This assignment violates one or more stated branch conditions.')
    try:
        q = fx.safe_eval(expr, env)
        if not math.isfinite(q.v):
            raise ValueError('Nonfinite result')
    except fx.DimError as ex:
        res['verdict'] = 'unit_inconsistent'
        res['reason'] = 'dimension error inside the formula: %s' % ex
        return res
    except (ValueError, ZeroDivisionError, OverflowError) as ex:
        res['verdict'] = 'no_real_result'
        res['reason'] = 'evaluation failed: %s (domain error, division by zero or overflow)' % ex
        return res
    except (KeyError,TypeError,SyntaxError) as ex:
        res['verdict'] = 'not_computable'
        res['reason'] = 'expression syntax: %s' % ex
        return res
    exp = chk.get('expected')
    out_unit = (exp or {}).get('unit') or chk.get('result_unit', '')
    (osc, od), ok = unit_of(out_unit, warn) if out_unit else ((1.0, q.d), True)
    if not ok:
        return dict(res,verdict='not_computable',reason='Unrecognized result unit, unable to compare values.')
    res['computed_si'] = q.v
    res['computed_dims'] = fx.dims_str(q.d)
    if out_unit and ok and dim_ok and any(abs(a - b) > 1e-9 for a, b in zip(q.d, od)):
        res['verdict'] = 'unit_mismatch'
        res['reason'] = 'result has dimension %s but expected unit %s is %s' % (fx.dims_str(q.d), out_unit, fx.dims_str(od))
        res['computed'] = q.v
        res['computed_unit'] = 'SI (%s)' % fx.dims_str(q.d)
        return res
    val = q.v / osc if out_unit else q.v
    if out_unit in ('°C','℃','degC'):
        mode=(exp or {}).get('temperature') or chk.get('result_temperature')
        if mode not in ('absolute','difference'):
            return dict(res,verdict='not_computable',reason='Specify result_temperature=absolute or difference for a Celsius result.')
        if mode == 'absolute':
            val -= 273.15
    res['computed'] = float('%.6g' % val)
    res['computed_unit'] = out_unit or ('SI (%s)' % fx.dims_str(q.d))
    if not exp or exp.get('value') in (None, ''):
        res['verdict'] = 'computed_only'
        res['reason'] = 'no reported value to compare with'
        return res
    try:
        e = num(exp['value'])
    except ValueError as ex:
        res['verdict'] = 'computed_only'
        res['reason'] = str(ex)
        return res
    res['expected'] = {'value': exp.get('value'), 'unit': out_unit, 'source_id': exp.get('source_id', ''), 'quote': exp.get('quote', '')}
    if e == 0:
        diff = abs(val)
        rel = diff
    else:
        rel = (val - e) / abs(e)
    quantum = rounding_step(exp['value'])
    res['reported_resolution'] = quantum
    tol_round = 0.5 * quantum / abs(e) if e else 0.5 * quantum
    tol = max(float(chk.get('tolerance', 0.01 if e else 0.0)), tol_round)
    res['relative_difference'] = float('%.4g' % rel)
    res['tolerance'] = float('%.3g' % tol)
    if abs(rel) <= tol:
        res['verdict'] = 'consistent'
    elif e and abs(rel) <= 0.05:
        res['verdict'] = 'approximately_consistent'
        res['reason'] = 'within 5%% but outside rounding tolerance %.3g (rounded inputs?)' % tol
    else:
        res['verdict'] = 'mismatch'
        res['reason'] = diagnose(val / e if e else float('inf'))
    return res


def run_dim(chk, forms):
    warn = []
    res = {'id': chk.get('id', '?'), 'formula': chk.get('formula', ''), 'kind': 'dimension_check', 'warnings': warn}
    r = forms.get(chk.get('formula', ''))
    if chk.get('expr'):
        sides = [chk.get('lhs', ''), chk['expr']]
    elif r and r['python'].get('sides'):
        sides = r['python']['sides']
    else:
        res['verdict'] = 'not_computable'
        res['reason'] = 'no evaluable expression; pass "expr"'
        return res
    units = chk.get('units', {}) or {}
    env = {}
    for n, u in units.items():
        (sc, d), ok = unit_of(u, warn)
        if not ok:
            res['verdict'] = 'not_computable'
            res['reason'] = 'unit %r not in the unit table' % u
            return res
        env[n] = fx.Q(1.0 + 0.137 * (len(env) + 1), d)  # distinct values: differences such as T2 - T1 stay non-zero
    dims = []
    for s in sides:
        if not s.strip():
            continue
        miss = sorted(fx.names_in(s) - set(env))
        if miss:
            res['verdict'] = 'not_computable'
            res['reason'] = 'no unit given for %s in the check spec' % ', '.join(miss)
            res['sides'] = sides
            return res
        try:
            dims.append(fx.safe_eval(s, env).d)
        except fx.DimError as ex:
            res['verdict'] = 'unit_inconsistent'
            res['reason'] = 'inside "%s": %s' % (s, ex)
            return res
        except Exception as ex:
            res['verdict'] = 'not_computable'
            res['reason'] = str(ex)
            return res
    if chk.get('lhs_unit'):
        (sc, d), ok = unit_of(chk['lhs_unit'], warn)
        if ok:
            dims.insert(0, d)
    res['side_dims'] = [fx.dims_str(d) for d in dims]
    same = all(all(abs(a - b) < 1e-9 for a, b in zip(dims[0], d)) for d in dims[1:])
    res['verdict'] = 'dimensionally_consistent' if same else 'unit_inconsistent'
    if not same:
        res['reason'] = 'sides have different dimensions: %s' % ' vs '.join(res['side_dims'])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--spec', default='/app/work/calc.json')
    ap.add_argument('--work', default='/app/work')
    a = ap.parse_args()
    try:
        spec = fx.load_json(a.spec)
    except Exception as ex:
        print('cannot read spec %s: %s' % (a.spec, ex))
        sys.exit(2)
    forms = load_formulas(a.work)
    results = [run_check(c, forms) for c in spec.get('checks', [])]
    results += [run_dim(c, forms) for c in spec.get('dimchecks', [])]
    with open(os.path.join(a.work, 'calc_results.json'), 'w', encoding='utf-8') as f:
        json.dump({'results': results}, f, ensure_ascii=False, indent=1)
    for r in results:
        line = '%s %s %s' % (r['id'], r.get('formula', ''), r['verdict'])
        if 'computed' in r:
            line += ' computed=%s %s' % (r['computed'], r.get('computed_unit', ''))
        if 'expected' in r:
            line += ' expected=%s rel=%s' % (r['expected']['value'], r.get('relative_difference'))
        if r.get('side_dims'):
            line += ' dims=%s' % ' | '.join(r['side_dims'])
        if r.get('reason'):
            line += ' -- ' + r['reason']
        if r.get('warnings'):
            line += ' [warn: %s]' % '; '.join(r['warnings'])[:200]
        print(line[:600])
    print('wrote %s (%d results) %s' % (os.path.join(a.work, 'calc_results.json'), len(results), fx.elapsed_note(a.work)))


if __name__ == '__main__':
    main()
