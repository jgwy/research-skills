#!/usr/bin/env python3
"""Show-your-work arithmetic sheet: evaluates named lines and records every formula with its source.

Usage: python3 calc.py [/app/work/calc.txt] [--out /app/output] [--work /app/work]

Line format (one quantity per line; blank lines and lines starting with # are ignored):
    name = expression @ source locator
    v1_units = 2 * 4                          @ plan_v1.md L12
    v1_run_h = 1.5 + 3*2 + 40*1.25            @ method.pdf p2 (warm-up + calibration + runs)
    v1_cost = v1_units * v1_run_h * 3.2       @ contract.json:$.instruments[0].price
    v1_fits = v1_cost <= 1800                 @ contract.json:$.budget
Expressions: numbers, earlier names, + - * / // % **, ( ), comparisons, and/or/not,
ceil(), floor(), round(), min(), max(), sum([..]), abs(). Dates: date('2031-09-08') + days(10),
wd('2031-09-08', 10) = date after 10 working days (Mon-Fri), wdays('2031-09-08', '2031-10-03') = working days
in the closed interval, days_between(a, b) = calendar days b - a.
Writes <work>/calc.json and <out>/calc_sheet.md; prints every value. Errors name the line; other lines still run.
"""
import argparse
import ast
import datetime as dt
import json
import math
import os
import sys


def _d(s):
    return s if isinstance(s, dt.date) else dt.date.fromisoformat(str(s))


def wd(start, n):
    d = _d(start)
    step = 1 if n >= 0 else -1
    k = 0
    while k < abs(n):
        d += dt.timedelta(days=step)
        if d.weekday() < 5:
            k += 1
    return d


def wdays(a, b):
    a, b = _d(a), _d(b)
    n = 0
    d = a
    while d <= b:
        if d.weekday() < 5:
            n += 1
        d += dt.timedelta(days=1)
    return n


FUNCS = {'ceil': math.ceil, 'floor': math.floor, 'round': round, 'min': min, 'max': max, 'sum': sum, 'abs': abs,
         'date': _d, 'days': lambda n: dt.timedelta(days=n), 'wd': wd, 'wdays': wdays,
         'days_between': lambda a, b: (_d(b) - _d(a)).days}
OK_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Call, ast.Name, ast.Load,
            ast.Constant, ast.List, ast.Tuple, ast.operator, ast.unaryop, ast.boolop, ast.cmpop, ast.IfExp)


def safe_eval(expr, env):
    tree = ast.parse(expr, mode='eval')
    for node in ast.walk(tree):
        if not isinstance(node, OK_NODES):
            raise ValueError(f'not allowed: {type(node).__name__}')
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in FUNCS):
            raise ValueError('only ' + ', '.join(sorted(FUNCS)) + ' may be called')
    return eval(compile(tree, '<calc>', 'eval'), {'__builtins__': {}}, {**FUNCS, **env})


def show(v):
    if isinstance(v, float):
        return repr(round(v, 6)).rstrip('0').rstrip('.') if abs(v - round(v)) > 1e-9 else str(int(round(v)))
    if isinstance(v, dt.timedelta):
        return f'{v.days} d'
    return str(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('sheet', nargs='?', default='/app/work/calc.txt')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--work', default='/app/work')
    a = ap.parse_args()
    if not os.path.exists(a.sheet):
        sys.exit(f'ERROR {a.sheet} not found: write lines "name = expression @ source"')
    env, rows, errs = {}, [], 0
    for i, raw in enumerate(open(a.sheet, encoding='utf-8'), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        body, _, src = line.partition('@')
        name, eq, expr = body.partition('=')
        name, expr, src = name.strip(), expr.strip(), src.strip()
        if not eq or not name.isidentifier() or not expr:
            print(f'ERROR line {i}: expected "name = expression @ source": {line[:80]}')
            errs += 1
            continue
        try:
            val = safe_eval(expr, env)
        except Exception as e:  # keep going: one bad line must not lose the sheet
            print(f'ERROR line {i} ({name}): {e}')
            errs += 1
            continue
        env[name] = val
        rows.append({'name': name, 'formula': expr, 'value': show(val), 'source': src or 'derived'})
        print(f'{name} = {show(val)}    [{expr}]' + (f'  @ {src}' if src else ''))
    if not rows:
        sys.exit('ERROR no valid lines')
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    json.dump({'method': 'calc.py: each value evaluated from its written formula; sources as given',
               'lines': rows}, open(os.path.join(a.work, 'calc.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    md = ['# Arithmetic sheet (calc.py)', '', '| name | value | formula | source |', '|---|---|---|---|']
    md += [f"| {r['name']} | {r['value']} | `{r['formula']}` | {r['source']} |" for r in rows]
    open(os.path.join(a.out, 'calc_sheet.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    print(f'{len(rows)} values, {errs} errors -> {a.out}/calc_sheet.md, {a.work}/calc.json')


if __name__ == '__main__':
    main()
