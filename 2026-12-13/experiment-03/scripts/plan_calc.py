#!/usr/bin/env python3
"""Deterministic plan calculator: cost / time / parameter-domain / constraint ledger for candidate experiment plans,
weighted comparison with weight sensitivity, and bounded grid search over finite parameter domains.

Usage: python3 plan_calc.py [--model /app/work/model.json] [--out /app/output] [--design K]
Reads the model written by the agent (shape: templates/model.template.json), prints a compact summary,
writes /app/work/ledger.json and <out>/plan_ledger.md (+ <out>/plan_ledger.csv, grid_top.csv when searching).
All arithmetic is shown as `qty x unit_price = amount`, so every number can be re-computed by hand.
"""
import argparse
import ast
import csv
import itertools
import json
import math
import os
import re
import sys
from observed import coordinate, measured_points

OPS = {'<=': lambda a, b: a <= b + 1e-9, '<': lambda a, b: a < b, '>=': lambda a, b: a >= b - 1e-9,
       '>': lambda a, b: a > b, '==': lambda a, b: abs(a - b) <= 1e-9 * max(1, abs(b)), '!=': lambda a, b: a != b}
FUNCS = {k: getattr(math, k) for k in ('exp', 'log', 'log10', 'sqrt', 'sin', 'cos', 'tanh', 'ceil', 'floor', 'pi', 'e')}
FUNCS.update({'min': min, 'max': max, 'abs': abs, 'round': round, 'pow': pow})
ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Name, ast.Load, ast.Constant,
           ast.Call, ast.IfExp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.FloorDiv, ast.USub, ast.UAdd,
           ast.And, ast.Or, ast.Not, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq, ast.Tuple, ast.List)


def safe_eval(expr, env):
    tree = ast.parse(str(expr), mode='eval')
    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED):
            raise ValueError(f'disallowed syntax {type(node).__name__} in "{expr}"')
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in FUNCS):
            raise ValueError(f'function not allowed in "{expr}"')
    scope = dict(FUNCS)
    scope.update(env)
    return eval(compile(tree, '<expr>', 'eval'), {'__builtins__': {}}, scope)


def num(v, default=None):
    if v is None or v == '':
        return default
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', '').strip())
    except ValueError:
        return default


def r2(x):
    return None if x is None else round(x, 4)


def domain_values(p):
    if isinstance(p.get('values'), list) and p['values']:
        return list(p['values'])
    lo, hi, st = num(p.get('min')), num(p.get('max')), num(p.get('step'))
    if lo is not None and hi is not None and st:
        n = int(math.floor((hi - lo) / st + 1e-9)) + 1
        return [round(lo + i * st, 10) for i in range(min(n, 5000))]
    return None


def check_param(p, v):
    """Return (ok, message, nearest)."""
    vals = domain_values(p)
    lo, hi = num(p.get('min')), num(p.get('max'))
    if v is None:
        return False, 'value not given', None
    if isinstance(p.get('values'), list) and p['values']:
        if any((num(v) is not None and num(x) is not None and abs(num(v) - num(x)) < 1e-9) or str(v) == str(x) for x in p['values']):
            return True, 'in finite domain', v
        nv = num(v)
        cand = [x for x in p['values'] if num(x) is not None]
        nearest = min(cand, key=lambda x: abs(num(x) - nv)) if (cand and nv is not None) else None
        return False, f'not in finite domain {p["values"]}', nearest
    nv = num(v)
    if nv is None:
        return False, 'non-numeric value for a numeric range', None
    if lo is not None and nv < lo - 1e-9:
        return False, f'below min {lo}', lo
    if hi is not None and nv > hi + 1e-9:
        return False, f'above max {hi}', hi
    if vals and num(p.get('step')):
        nearest = min(vals, key=lambda x: abs(x - nv))
        if abs(nearest - nv) > 1e-6:
            return False, f'off the step grid (step {p.get("step")})', nearest
    return True, 'within range', nv


def param_levels(v, p=None):
    """A plan may run several levels of a parameter: a list, or a string such as "3 and 5", "3, 5, 7" or a range
    "15-45" / "15 to 45" (= every domain value inside it). Returns the list of levels (one item for a single value)."""
    if isinstance(v, (list, tuple)):
        return list(v)
    if isinstance(v, str):
        rng = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*(?:-|–|—|to|~|\.\.)\s*(-?\d+(?:\.\d+)?)\s*[A-Za-z%/ ]*', v)
        if rng:
            lo, hi = sorted([float(rng.group(1)), float(rng.group(2))])
            if p is not None and domain_values(p):
                return [x for x in domain_values(p) if num(x) is not None and lo - 1e-9 <= num(x) <= hi + 1e-9] or [lo, hi]
            return [lo, hi]
        nums = [float(x) for x in re.findall(r'(?<![\d.])-?\d+(?:\.\d+)?', v.replace(',', ' '))]
        if len(nums) >= 2:
            return nums
        if len(nums) == 1 and num(v) is None:
            return nums
    return [v]


def plan_ledger(plan, res, params, constraints, model):
    cur = model.get('currency', '')
    items, problems, conditions = [], [], []
    usage, usage_stated = {}, {}
    for st in plan.get('steps', []):
        for u in st.get('uses', []) or []:
            rid = u.get('resource')
            r = res.get(rid)
            qty = num(u.get('qty'), 0.0)
            qexpr = u.get('qty_expr')
            if qexpr not in (None, ''):
                env = {k: num(v) for k, v in {**(plan.get('params') or {}), **(plan.get('quantities') or {})}.items()
                       if num(v) is not None}
                try:
                    qv = float(safe_eval(qexpr, env))
                    if u.get('qty') not in (None, '') and abs(qv - qty) > 1e-6 * max(1.0, abs(qv)):
                        problems.append(f'step {st.get("id")}: {rid} qty {qty:g} disagrees with qty_expr {qexpr} = {qv:g}')
                    qty = qv
                except Exception as exc:  # noqa: BLE001
                    problems.append(f'step {st.get("id")}: {rid} qty_expr "{qexpr}" not evaluable ({exc})')
            if r is None:
                problems.append(f'step {st.get("id")}: resource "{rid}" not in resources list')
                continue
            price = num(r.get('unit_price'))
            amount = None if price is None else qty * price
            if price is None:
                conditions.append(f'price of {rid} unknown (no unit_price): cost incomplete')
            assumed = bool(u.get('assumed') or st.get('assumed'))
            items.append({'step': st.get('id'), 'resource': rid, 'qty': qty, 'unit': r.get('unit', ''),
                          'unit_price': price, 'amount': r2(amount), 'assumed': assumed,
                          'calc': (f'[{qexpr} = {qty:g}] ' if qexpr not in (None, '') else '') + f'{qty:g} {r.get("unit", "")} x {price if price is not None else "?"} = {r2(amount) if amount is not None else "?"} {cur}'
                                  + (' [ASSUMED qty: not stated in the plan]' if assumed else ''),
                          'source': r.get('source', '') + (f'; qty basis: {u.get("basis")}' if u.get('basis') else '')})
            usage[rid] = usage.get(rid, 0.0) + qty
            if not assumed:
                usage_stated[rid] = usage_stated.get(rid, 0.0) + qty
    for fc in plan.get('fixed_costs', []) or []:
        amt = num(fc.get('amount'))
        items.append({'step': fc.get('step', '-'), 'resource': fc.get('item', 'fixed'), 'qty': 1, 'unit': 'lot',
                      'unit_price': amt, 'amount': r2(amt), 'calc': f'1 lot x {amt} = {amt} {cur}', 'source': fc.get('source', '')})
    total = sum(i['amount'] for i in items if i['amount'] is not None)
    stated_total = sum(i['amount'] for i in items if i['amount'] is not None and not i.get('assumed'))

    # schedule: earliest start/finish with dependencies, resource availability and waiting time
    steps = {s.get('id'): s for s in plan.get('steps', [])}
    finish, start, order = {}, {}, []
    unit = model.get('time_unit', 'h')
    per_day = 24.0 if unit == 'h' else 1.0

    def visit(sid, stack=()):
        if sid in finish:
            return finish[sid]
        if sid in stack:
            problems.append(f'dependency cycle at step {sid}')
            return 0.0
        s = steps.get(sid)
        if s is None:
            problems.append(f'unknown dependency {sid}')
            return 0.0
        t0 = 0.0
        for d in s.get('after', []) or []:
            t0 = max(t0, visit(d, stack + (sid,)))
        for u in s.get('uses', []) or []:
            r = res.get(u.get('resource')) or {}
            es = num(r.get('earliest_start_day'))
            lt = num(r.get('lead_time_days'))
            for v in (es, lt):
                if v is not None:
                    t0 = max(t0, v * per_day)
        nb = num(s.get('not_before'))
        if nb is not None:
            t0 = max(t0, nb)
        busy = num(s.get('duration'), num(s.get('hours'), 0.0))
        dur = busy + num(s.get('wait'), num(s.get('wait_h'), 0.0))
        # booking windows: resource 'windows' = [[first_day, last_day], ...] (day 1 = start; inclusive days);
        # the step's busy time (duration, not wait) must fit inside one window of every windowed resource it uses
        for u in s.get('uses', []) or []:
            rid = u.get('resource')
            wins = (res.get(rid) or {}).get('windows')
            if not isinstance(wins, list) or not wins:
                continue
            spans = []
            for w in wins:
                if isinstance(w, (list, tuple)) and len(w) == 2 and num(w[0]) is not None and num(w[1]) is not None:
                    spans.append(((num(w[0]) - 1) * per_day, num(w[1]) * per_day))
                elif num(w) is not None:
                    spans.append(((num(w) - 1) * per_day, num(w) * per_day))
            spans.sort()
            if any(a <= t0 + 1e-9 and t0 + busy <= b + 1e-9 for a, b in spans):
                continue
            if nb is not None and nb >= t0 - 1e-9:
                problems.append(f'step {sid}: stated start {nb:g} {unit} (day {int(nb // per_day) + 1}) is outside the booking '
                                f'windows of {rid} (days {wins})')
            fit = next((max(t0, a) for a, b in spans if max(t0, a) + busy <= b + 1e-9), None)
            if fit is None:
                problems.append(f'step {sid}: no booking window of {rid} (days {wins}) can hold {busy:g} {unit} '
                                f'starting at or after {t0:g} {unit}')
            else:
                conditions.append(f'step {sid}: moved to the booking window of {rid}: start {fit:g} {unit} '
                                  f'(day {int(fit // per_day) + 1}) instead of {t0:g} {unit}')
                t0 = fit
        md_ = num(s.get('max_delay'))
        if md_ is not None:
            dep_end = max([finish.get(d, 0.0) for d in (s.get('after', []) or [])] or [0.0])
            if t0 - dep_end > md_ + 1e-9:
                problems.append(f'step {sid}: time-critical (max_delay {md_:g} {unit}) but starts {t0 - dep_end:g} {unit} after '
                                f'its predecessor ends (start {t0:g}, predecessor end {dep_end:g}): split the booked part into its own step')
        start[sid] = t0
        finish[sid] = t0 + dur
        order.append(sid)
        return finish[sid]

    for sid in steps:
        visit(sid)
    makespan = max(finish.values()) if finish else 0.0
    labor = sum(num(s.get('labor'), num(s.get('labor_h'), 0.0)) for s in plan.get('steps', []))
    serial = sum(num(s.get('duration'), num(s.get('hours'), 0.0)) + num(s.get('wait'), num(s.get('wait_h'), 0.0)) for s in plan.get('steps', []))
    crit = []
    if finish:
        cur_id = max(finish, key=finish.get)
        while cur_id:
            crit.append(cur_id)
            deps = steps[cur_id].get('after', []) or []
            deps = [d for d in deps if d in finish]
            cur_id = max(deps, key=finish.get) if deps and abs(max(finish[d] for d in deps) - start[cur_id]) < 1e-9 else None
        crit.reverse()

    # resources: status and capacity
    for rid, q in usage.items():
        r = res[rid]
        stt = str(r.get('status', '')).lower()
        cap = num(r.get('capacity'))
        if cap is not None and q > cap + 1e-9:
            if usage_stated.get(rid, 0.0) <= cap + 1e-9:
                conditions.append(f'{rid}: needs {q:g} {r.get("unit", "")} > capacity {cap:g} only with ASSUMED quantities '
                                  f'(stated {usage_stated.get(rid, 0.0):g}) ({r.get("source", "")})')
            else:
                problems.append(f'{rid}: needs {q:g} {r.get("unit", "")} > capacity {cap:g} ({r.get("source", "")})')
        if stt in ('unavailable', 'not_available', 'none', 'absent', 'blocked', 'booked_out', 'out_of_stock'):
            problems.append(f'{rid}: status "{r.get("status")}" ({r.get("source", "")})')
        elif stt in ('purchase', 'to_purchase', 'need_purchase', 'order', 'outsource', 'external', 'bookable', 'pending',
                     'needs_booking', 'conditional'):
            conditions.append(f'{rid}: {r.get("status")}' + (f', lead time {r.get("lead_time_days")} d' if r.get('lead_time_days') else ''))

    # parameters
    pchecks = []
    pvals = plan.get('params', {}) or {}
    for name, v in pvals.items():
        p = params.get(name)
        if p is None:
            pchecks.append({'param': name, 'value': v, 'ok': None, 'msg': 'no domain given in model.parameters'})
            continue
        for lv in param_levels(v, p):
            ok, msg, nearest = check_param(p, lv)
            pchecks.append({'param': name, 'value': lv, 'unit': p.get('unit', ''), 'ok': ok, 'msg': msg, 'nearest_allowed': nearest,
                            'source': p.get('source', '')})
            if not ok:
                problems.append(f'param {name}={lv} {p.get("unit", "")}: {msg}' + (f' (nearest allowed {nearest})' if nearest is not None else ''))
    for name, p in params.items():
        if p.get('required') and name not in pvals:
            conditions.append(f'param {name} not set in plan')

    multi = {k: [num(x, x) for x in param_levels(v, params.get(k))] for k, v in pvals.items()}
    env = {k: lv[0] if len(lv) == 1 else num(v, v) for (k, lv), v in zip(multi.items(), pvals.values())}
    mk = [k for k, lv in multi.items() if len(lv) > 1]
    combos = [dict(zip(mk, c)) for c in itertools.islice(itertools.product(*[multi[k] for k in mk]), 2000)] if mk else [{}]
    env.update({'total_cost': total, 'stated_cost': stated_total, 'makespan': makespan, 'labor': labor, 'serial_time': serial})
    for k, v in (plan.get('metrics', {}) or {}).items():
        env[k] = num(v, v)
    for k, v in (plan.get('quantities', {}) or {}).items():
        env[k] = num(v, v)
    for dk, dexpr in (model.get('derived', {}) or {}).items():
        try:
            env[dk] = safe_eval(dexpr, env)
        except Exception as e:
            conditions.append(f'derived {dk} not computable: {e}')
    ccheck = []
    for c in constraints:
        try:
            if c.get('expr'):
                bad = [cb for cb in combos if not safe_eval(c['expr'], {**env, **cb})]
                ok = not bad
                if bad and mk:
                    c = {**c, 'source': f"{c.get('source', '')}; fails at {bad[0]}"}
                shown = c['expr']
                margin = None
            else:
                lhs = env.get(c.get('metric'))
                if lhs is None:
                    raise KeyError(f'metric {c.get("metric")} unknown for this plan')
                rhs = num(c.get('value'))
                ok = OPS[c.get('op', '<=')](lhs, rhs)
                margin = r2(rhs - lhs) if c.get('op', '<=') in ('<=', '<') else r2(lhs - rhs)
                shown = f'{c.get("metric")} {r2(lhs)} {c.get("op", "<=")} {rhs}'
            ccheck.append({'id': c.get('id'), 'check': shown, 'ok': ok, 'margin': margin, 'hard': c.get('hard', True),
                           'source': c.get('source', '')})
            if not ok and c.get('metric') == 'total_cost' and stated_total != total and OPS[c.get('op', '<=')](stated_total, num(c.get('value'))):
                conditions.append(f'constraint {c.get("id")} fails only with ASSUMED quantities: {shown}; stated items alone '
                                  f'{r2(stated_total)} pass ({c.get("source", "")})')
            elif not ok:
                (problems if c.get('hard', True) else conditions).append(f'constraint {c.get("id")} fails: {shown} ({c.get("source", "")})')
        except NameError as e:
            nm = str(e).split("'")[1] if "'" in str(e) else str(e)
            ccheck.append({'id': c.get('id'), 'check': c.get('expr') or c.get('metric'), 'ok': False,
                           'msg': f'plan does not state {nm}', 'source': c.get('source', '')})
            if nm in params:
                conditions.append(f'constraint {c.get("id")} cannot be checked: plan does not state parameter {nm} '
                                  f'(unknown, not a violation; confirm it) ({c.get("source", "")})')
            else:
                (problems if c.get('hard', True) else conditions).append(
                    f'requirement {c.get("id")} not met: plan does not state {nm} ({c.get("source", "")})')
        except Exception as e:
            ccheck.append({'id': c.get('id'), 'check': c.get('expr') or c.get('metric'), 'ok': None, 'msg': str(e)[:160]})
            conditions.append(f'constraint {c.get("id")} not evaluable: {str(e)[:120]}')
    # margins: how much room each binding quantity leaves, in units of the plan's own priced items
    margins = []
    budget_margin = None
    for cc in ccheck:
        if cc.get('margin') is not None:
            margins.append({'what': f"constraint {cc.get('id')}", 'check': cc.get('check'), 'margin': cc.get('margin')})
            if 'total_cost' in str(cc.get('check')):
                budget_margin = cc.get('margin')
    for rid, q in usage.items():
        r = res[rid]
        cap = num(r.get('capacity'))
        if cap is not None:
            margins.append({'what': f'capacity {rid}', 'check': f'{q:g} of {cap:g} {r.get("unit", "")}', 'margin': r2(cap - q)})
    flips = []
    if budget_margin is not None and budget_margin >= 0:
        for rid in usage:
            pr = num(res[rid].get('unit_price'))
            if pr:
                flips.append({'resource': rid, 'unit_price': pr, 'extra_units_before_budget_fails': r2(budget_margin / pr)})
        flips.sort(key=lambda x: x['extra_units_before_budget_fails'])
    claims = []
    for k, v in (plan.get('claims') or {}).items():
        mine = {'total_cost': total, 'makespan': makespan, 'labor': labor}.get(k, env.get(k))
        if num(v) is None or num(mine) is None:
            continue
        diff = num(mine) - num(v)
        claims.append({'figure': k, 'version_states': v, 'ledger': r2(num(mine)), 'difference': r2(diff),
                       'agrees': abs(diff) <= 0.005 * max(1.0, abs(num(v)))})
    verdict = 'infeasible' if problems else ('conditional' if conditions else 'feasible')
    return {'id': plan.get('id'), 'version': plan.get('version', ''), 'label': plan.get('label', ''),
            'total_cost': r2(total), 'stated_cost': r2(stated_total), 'currency': cur, 'makespan': r2(makespan), 'serial_time': r2(serial),
            'time_unit': unit, 'labor': r2(labor), 'critical_path': crit, 'version_claims': claims,
            'margins': margins, 'budget_flip_units': flips[:8],
            'schedule': [{'step': s, 'start': r2(start[s]), 'finish': r2(finish[s])} for s in order],
            'cost_items': items, 'usage': {k: r2(v) for k, v in usage.items()}, 'param_checks': pchecks,
            'constraint_checks': ccheck, 'problems': problems, 'conditions': conditions, 'verdict': verdict,
            'env': {k: (r2(v) if isinstance(v, float) else v) for k, v in env.items() if isinstance(v, (int, float, str))}}


def compare(ledgers, criteria):
    """Weighted min-max scoring + weight sensitivity. Infeasible plans are ranked after every feasible one."""
    if not criteria or len(ledgers) < 2:
        return None
    feas = [L['verdict'] != 'infeasible' for L in ledgers]
    if not any(feas):
        feas = [True] * len(ledgers)  # nothing feasible: score all, the answer must say so
    rows = []
    for c in criteria:
        vals = []
        for L in ledgers:
            v = L['env'].get(c.get('metric'))
            vals.append(num(v))
        good = [v for v, f in zip(vals, feas) if v is not None and f]
        lo, hi = (min(good), max(good)) if good else (0, 0)
        norm = []
        for v, f in zip(vals, feas):
            if v is None or not f:
                norm.append(None)
            elif hi == lo:
                norm.append(1.0)
            else:
                x = (v - lo) / (hi - lo)
                norm.append(1 - x if c.get('direction', 'max') == 'min' else x)
        rows.append({'criterion': c.get('id', c.get('metric')), 'metric': c.get('metric'), 'direction': c.get('direction', 'max'),
                     'weight': num(c.get('weight'), 1.0), 'raw': vals, 'norm': [r2(n) for n in norm], 'source': c.get('source', '')})

    def score(weights):
        tot = sum(weights) or 1.0
        res = []
        for j, L in enumerate(ledgers):
            s = 0.0
            for w, row in zip(weights, rows):
                s += w * (row['norm'][j] if row['norm'][j] is not None else 0.0)
            res.append(s / tot)
        return res

    base_w = [r['weight'] for r in rows]
    base = score(base_w)
    order = sorted(range(len(ledgers)), key=lambda j: (not feas[j], -base[j]))
    winner = order[0]
    sens = []
    for i, r in enumerate(rows):
        for f, tag in ((0.0, 'drop'), (2.0, 'double')):
            w = list(base_w)
            w[i] = w[i] * f
            s = score(w)
            o = sorted(range(len(ledgers)), key=lambda j: (not feas[j], -s[j]))
            sens.append({'criterion': r['criterion'], 'change': tag, 'winner': ledgers[o[0]]['id'],
                         'flips': o[0] != winner})
    return {'criteria': rows, 'scores': {ledgers[j]['id']: (r2(base[j]) if feas[j] else 'n/a (fails a hard constraint)') for j in range(len(ledgers))},
            'ranking': [ledgers[j]['id'] for j in order], 'winner': ledgers[winner]['id'],
            'winner_margin': (r2(base[order[0]] - max(base[j] for j in order[1:] if feas[j]))
                              if any(feas[j] for j in order[1:]) else 'no other feasible plan'),
            'excluded_before_weighting': [ledgers[j]['id'] for j in range(len(ledgers)) if not feas[j]],
            'sensitivity': sens, 'robust': not any(x['flips'] for x in sens),
            'note': 'plans failing a hard constraint are excluded before weighting (score n/a); min-max normalised per criterion over the remaining plans'}


EXCLUDED = []  # rows dropped by search.exclude_rows (reported in the ledger)


def lookup_table(path, pnames, resp_col, exclude=None):
    """Rows of a history table. `exclude` = list of expressions over the row's columns (numbers parsed, other cells
    as strings), e.g. "dwell_h > 8" or "flag != ''"; a row matching any of them is left out and reported."""
    rows = []
    with open(path, encoding='utf-8-sig') as fh:
        for i, r in enumerate(csv.DictReader(fh), start=2):
            env = {}
            for k, v in r.items():
                if k is None:
                    continue
                kk = re.sub(r'\W', '_', str(k).strip())
                env[kk] = num(v, (v or '').strip())
            hit = None
            for ex in exclude or []:
                try:
                    if safe_eval(ex, env):
                        hit = ex
                        break
                except Exception:  # noqa: BLE001
                    continue
            if hit:
                rec = {'line': i, 'rule': hit, 'row': {k: r[k] for k in list(r)[:8]}}
                if rec not in EXCLUDED:
                    EXCLUDED.append(rec)
                continue
            try:
                rows.append(({k: float(r[k]) for k in pnames if k in r}, float(r[resp_col])))
            except (ValueError, KeyError, TypeError):
                continue
    return rows


def linear_fit(table, dims):
    """Ordinary least squares via normal equations (stdlib). Returns coef [b0, b1..], r2, resid_sd, n."""
    n, k = len(table), len(dims) + 1
    if not dims or n <= k:
        return None
    X = [[1.0] + [t[0][d] for d in dims] for t in table]
    y = [t[1] for t in table]
    A = [[sum(X[r][i] * X[r][j] for r in range(n)) for j in range(k)] + [sum(X[r][i] * y[r] for r in range(n))] for i in range(k)]
    for c in range(k):
        piv = max(range(c, k), key=lambda r: abs(A[r][c]))
        if abs(A[piv][c]) < 1e-12:
            return None
        A[c], A[piv] = A[piv], A[c]
        for r in range(k):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [a - f * b for a, b in zip(A[r], A[c])]
    coef = [A[i][k] / A[i][i] for i in range(k)]
    pred = [sum(c * x for c, x in zip(coef, row)) for row in X]
    my = sum(y) / n
    sse = sum((a - b) ** 2 for a, b in zip(y, pred))
    sst = sum((a - my) ** 2 for a in y)
    return {'coef': [r2(c) for c in coef], 'terms': ['intercept'] + dims, 'r2': r2(1 - sse / sst) if sst > 0 else None,
            'resid_sd': r2(math.sqrt(sse / (n - k))), 'n': n,
            'worst_residuals': sorted([{'row': i + 1, 'measured': y[i], 'fit': r2(pred[i]), 'resid': r2(y[i] - pred[i])} for i in range(n)],
                                      key=lambda d: -abs(d['resid']))[:3]}


def evaluate_rounds(S, names, params, feas, maximize):
    """Check the agent's proposed rounds point by point: domain, constraints (via the feasible grid), cost, predicted
    response, and equipment batches (one batch_key value per batch, batch_capacity points per batch)."""
    rounds = S.get('rounds') or []
    if not rounds:
        return None
    index = {tuple(str(num(f[n], f[n])) for n in names): f for f in feas}
    key = S.get('batch_key')
    cap = int(num(S.get('batch_capacity'), 0) or 0)
    out, grand_cost, grand_n = [], 0.0, 0
    for rd in rounds:
        rows, cost, bad = [], 0.0, 0
        for pt in rd.get('points', []):
            k = tuple(str(num(pt.get(n), pt.get(n))) for n in names)
            row = index.get(k)
            if row is None:
                why = []
                for n in names:
                    if n not in pt:
                        why.append(f'{n} not given')
                    elif n in params:
                        ok, msg, nearest = check_param(params[n], pt[n])
                        if not ok:
                            why.append(f'{n}={pt[n]} {msg} (nearest {nearest})')
                rows.append({**{n: pt.get(n) for n in names}, 'feasible': False,
                             'why': '; '.join(why) or 'violates a search constraint'})
                bad += 1
                continue
            rt = None
            if S.get('duration_expr'):
                try:
                    rt = float(safe_eval(S['duration_expr'], {n: num(row[n], row[n]) for n in names}))
                except Exception:  # noqa: BLE001
                    rt = None
            rows.append({**{n: row[n] for n in names}, 'feasible': True, 'response': row.get('response'),
                         'response_basis': row.get('response_basis'), 'cost': row.get('cost'),
                         **({'run_time': r2(rt)} if rt is not None else {}),
                         **{c: row[c] for c in row if c.endswith('_ok')}})
            cost += row.get('cost') or 0.0
        batches = None
        dur_p = 'run_time' if S.get('duration_expr') else S.get('duration_param')
        load_times = []
        if S.get('duration_expr') and not (key and cap):
            load_times = [num(r.get('run_time'), 0.0) or 0.0 for r in rows if r.get('feasible') is True]
        if key and cap:
            groups = {}
            for r in rows:
                groups.setdefault(str(r.get(key)), []).append(r)
            batches = 0
            for v in groups.values():
                v = sorted(v, key=lambda r: -(num(r.get(dur_p), 0) or 0)) if dur_p else v
                for i in range(0, len(v), cap):
                    batches += 1
                    load_times.append(max((num(r.get(dur_p), 0) or 0) for r in v[i:i + cap]) if dur_p else 0.0)
        for xr in rd.get('extra_runs', []) or []:
            cost += num(xr.get('cost'), 0.0)
            rows.append({'label': xr.get('label'), 'feasible': 'not checked (extra run)', 'cost': num(xr.get('cost'))})
        overhead = num(S.get('load_overhead'), 0.0)
        wait = num(rd.get('wait'), num(S.get('round_wait'), 0.0))
        rtime = (sum(load_times) + overhead * len(load_times) + wait) if (dur_p or wait) else None
        out.append({'round': rd.get('id'), 'points': len(rows), 'infeasible_points': bad, 'round_cost': r2(cost),
                    'batches': batches, 'round_time': r2(rtime),
                    'round_time_calc': (f"loads {[r2(x) for x in load_times]} ({'duration_expr ' + str(S.get('duration_expr')) if S.get('duration_expr') else 'longest ' + str(dur_p)} per load, run one after another) + "
                                        f"{overhead:g} overhead x {len(load_times)} loads + wait {wait:g}") if rtime is not None else None, 'batch_rule': f'one {key} value per batch, {cap} points per batch' if key and cap else None,
                    'rows': rows})
        grand_cost += cost
        grand_n += len(rows)
    times = [r['round_time'] for r in out if r['round_time'] is not None]
    res = {'rounds': out, 'total_points': grand_n, 'total_cost': r2(grand_cost),
           'campaign_time_sequential': r2(sum(times)) if times else None}
    tb, cb = num(S.get('time_budget')), num(S.get('cost_budget_total'))
    if tb is not None and times:
        res['time_check'] = f"{r2(sum(times))} <= {tb}: {sum(times) <= tb + 1e-9}"
    if cb is not None:
        res['cost_check'] = f"{r2(grand_cost)} <= {cb}: {grand_cost <= cb + 1e-9}"
    return res


def grid_search(model, params, out_dir, design_k):
    S = model.get('search') or {}
    names = S.get('parameters') or list(params)
    doms = []
    for n in names:
        v = domain_values(params[n]) if n in params else None
        if not v:
            return {'error': f'parameter {n} has no finite domain (values or min/max/step)'}
        doms.append(v)
    total = 1
    for d in doms:
        total *= len(d)
    if total > 300000:
        return {'error': f'grid too large ({total} points); coarsen steps or fix some parameters'}
    table = None
    measured = None
    rejected=[]
    if S.get('response_table'):
        tp = S['response_table']
        if not os.path.isabs(tp):
            tp = os.path.join(os.path.dirname(os.path.abspath(model['_path'])), tp)
        if not os.path.exists(tp):
            return {'error': f'response_table not found: {tp} (use a path under /app/work/tables)'}
        if S.get('response_model') in ('linear','nearest') or S.get('response_expr'):
            table = lookup_table(tp,names,S.get('response_column','response'),S.get('exclude_rows'))
        else:
            def excluded(expr, row):
                row_env = {re.sub(r'\W','_',k.strip()):num(v,(v or '').strip()) for k,v in row.items() if k}
                return safe_eval(expr,row_env)
            try:
                measured,rejected = measured_points(tp,names,S,excluded)
            except (ValueError,NameError,KeyError,SyntaxError,TypeError) as exc:
                return {'error':f'Cannot evaluate the measurement table: {exc}'}
    spans = {n: (max(map(float, d)) - min(map(float, d))) or 1.0 for n, d in zip(names, doms) if all(num(x) is not None for x in d)}
    feas, n_bad, errs = [], 0, set()
    tdims, fit, trange = [], None, {}
    if table:
        tdims = [n for n in names if n in spans and all(n in t[0] for t in table)]
        trange = {n: (min(t[0][n] for t in table), max(t[0][n] for t in table)) for n in tdims}
        fit = linear_fit(table, tdims)
    extras = []
    for er in S.get('extra_responses', []) or []:
        if measured is not None:
            extras.append((er,None,None))
            continue
        tp2 = S['response_table'] if os.path.isabs(S['response_table']) else os.path.join(os.path.dirname(os.path.abspath(model['_path'])), S['response_table'])
        t2 = lookup_table(tp2, names, er.get('column'), S.get('exclude_rows'))
        if t2:
            extras.append((er, t2, linear_fit(t2, [n for n in tdims if all(n in t[0] for t in t2)])))
    for combo in itertools.product(*doms):
        env = {n: num(v, v) for n, v in zip(names, combo)}
        env.update({k: num(v, v) for k, v in (S.get('fixed') or {}).items()})
        ok = True
        for c in S.get('constraints', []) or []:
            try:
                if not safe_eval(c if isinstance(c, str) else c.get('expr'), env):
                    ok = False
                    break
            except Exception as e:
                errs.add(str(e)[:100])
                ok = False
                break
        if not ok:
            n_bad += 1
            continue
        resp, how, extra = None, None, {}
        try:
            if S.get('response_expr'):
                resp, how = safe_eval(S['response_expr'], env), 'model'
            elif measured is not None:
                record=measured.get(tuple(coordinate(env[n]) for n in names),{})
                source=record.get(S.get('response_column','response'))
                resp=source['value'] if source else None
                how=('observed '+source['aggregation']) if source else 'unobserved'
                extra={'observations':record}
                for rule,_,_ in extras:
                    col=rule['column']
                    value=record.get(col,{}).get('value')
                    extra[col]=value
                    if rule.get('op') and rule.get('value') is not None:
                        extra[col+'_ok']=value is not None and OPS[rule['op']](value,float(rule['value']))
            elif table:
                best = min(table, key=lambda t: sum(((t[0][n] - env[n]) / spans[n]) ** 2 for n in tdims))
                dist = math.sqrt(sum(((best[0][n] - env[n]) / spans[n]) ** 2 for n in tdims))
                near, nhow = best[1], ('measured' if dist < 1e-9 else f'nearest-measured d={dist:.2f}')
                inside = all(trange[n][0] <= env[n] <= trange[n][1] for n in tdims)
                lin = (fit['coef'][0] + sum(c * env[n] for c, n in zip(fit['coef'][1:], tdims))) if fit else None
                if S.get('response_model') == 'linear' and lin is None:
                    raise ValueError('Cannot fit the specified linear response. Check sample and parameter coverage.')
                if S.get('response_model') == 'linear' and lin is not None:
                    resp, how = lin, 'linear-fit' + ('' if inside else ' EXTRAPOLATED')
                else:
                    resp, how = near, nhow
                extra = {'nearest_measured': r2(near), 'nearest_basis': nhow, 'linear_fit': r2(lin), 'inside_table_range': inside}
                for er, t2, f2 in extras:
                    b2 = min(t2, key=lambda t: sum(((t[0][n] - env[n]) / spans[n]) ** 2 for n in tdims))
                    v2 = (f2['coef'][0] + sum(c * env[n] for c, n in zip(f2['coef'][1:], f2['terms'][1:]))) if (f2 and S.get('response_model') == 'linear') else b2[1]
                    col = er.get('column')
                    extra[col] = r2(v2)
                    if er.get('op') and er.get('value') is not None:
                        extra[col + '_ok'] = OPS[er['op']](v2, float(er['value']))
        except Exception as e:
            errs.add(str(e)[:100])
        cost = None
        if S.get('cost_expr'):
            try:
                cost = safe_eval(S['cost_expr'], env)
            except Exception as e:
                errs.add(str(e)[:100])
        feas.append({**{n: v for n, v in zip(names, combo)}, 'response': resp, 'response_basis': how, 'cost': cost,
                     **(extra if (table or measured is not None) and not S.get('response_expr') else {})})
    obj = str(S.get('objective', 'maximize')).lower()
    band = S.get('target_band') if isinstance(S.get('target_band'), list) and len(S.get('target_band')) == 2 else None
    maximize = obj.startswith('max')
    scored = [f for f in feas if f['response'] is not None]

    def _gap(v):
        lo, hi = float(band[0]), float(band[1])
        return 0.0 if lo <= v <= hi else (lo - v if v < lo else v - hi)
    if band:
        mid = (float(band[0]) + float(band[1])) / 2
        for f in scored:
            f['band_gap'] = _gap(f['response'])
        scored.sort(key=lambda f: (f['band_gap'], abs(f['response'] - mid), f['cost'] if f['cost'] is not None else 0))
    else:
        scored.sort(key=lambda f: (-(f['response']) if maximize else f['response'], f['cost'] if f['cost'] is not None else 0))
    # Pareto candidates must have the measurements needed to meet the additional limits.
    okkeys = [er['column']+'_ok' for er,_,_ in extras if er.get('op') and er.get('value') is not None]
    approved = [row for row in scored if all(row.get(metric) for metric in okkeys)]
    pareto = []
    if any(f['cost'] is not None for f in approved):
        for f in sorted([f for f in approved if f['cost'] is not None], key=lambda f: (f['cost'], -(f['response']) if maximize else f['response'])):
            if not pareto or ((f['response'] > pareto[-1]['response']) if maximize else (f['response'] < pareto[-1]['response'])):
                pareto.append(f)
    # space-filling initial design over the feasible set (greedy maximin), for sequential search
    design = []
    if design_k and feas:
        pts = [f for f in feas]
        keys = [n for n in names if n in spans]

        def d(a, b):
            return math.sqrt(sum(((float(a[n]) - float(b[n])) / spans[n]) ** 2 for n in keys))
        cx = {n: sum(float(p[n]) for p in pts) / len(pts) for n in keys}
        design.append(min(pts, key=lambda p: d(p, cx)))
        while len(design) < min(design_k, len(pts)):
            design.append(max(pts, key=lambda p: min(d(p, q) for q in design)))
    meeting = approved if okkeys else []
    target = None
    if num(S.get('target')) is not None:
        tv = num(S['target'])
        target = {'value': tv, 'points_reaching_target': sum(1 for f in scored if (f['response'] >= tv if maximize else f['response'] <= tv))}
    # multi-target ranking: points meeting every extra target first, then by the main response
    if okkeys:
        scored.sort(key=lambda f: (not all(f.get(k) for k in okkeys),
                                   (f.get('band_gap', 0), abs(f['response'] - mid)) if band else (-(f['response']) if maximize else f['response'])))
    rep_sd = num(S.get('replicate_sd'))
    if fit and fit.get('resid_sd') is not None:
        for f in feas:
            f['pred_95_halfwidth'] = r2(2 * math.sqrt(fit['resid_sd'] ** 2 + (rep_sd or 0.0) ** 2))
    rounds_out = evaluate_rounds(S, names, params, feas, maximize)
    budget = num(S.get('cost_budget'))
    within = [f for f in approved if budget is None or (f['cost'] is not None and f['cost'] <= budget)]
    res = {'parameters': names, 'grid_points': total, 'feasible_points': len(feas), 'excluded_by_constraints': n_bad,
           'objective': (f'target band {band}' if band else ('maximize' if maximize else 'minimize')),
           'prediction_halfwidth_rule': ('2 x sqrt(fit residual SD^2 + replicate SD^2), replicate SD ' + str(rep_sd) if rep_sd is not None
                                         else '2 x fit residual SD (no replicate_sd given: run-to-run noise not included)'),
           'excluded_rows': (rejected if measured is not None else EXCLUDED)[:20],
           'excluded_record_fields':len(rejected) if measured is not None else len(EXCLUDED),
           'unobserved_settings':sum(f['response'] is None for f in feas) if measured is not None else None,
           'response_basis':'observed settings only' if measured is not None else ('response_expr' if S.get('response_expr') else ('table' if table else 'none')),
           'top': scored[:10], 'best_within_budget': within[0] if within else None, 'pareto': pareto[:12],
           'initial_design': design, 'eval_errors': sorted(errs)[:5], 'rounds': rounds_out,
           'extra_response_checks': ({'checks': okkeys, 'points_meeting_all': len(meeting), 'best_meeting_all': meeting[0] if meeting else None}
                                     if okkeys else None), 'target': target,
           'table_fit': ({'dims_used': tdims, 'dims_not_in_table': [n for n in names if n not in tdims], **(fit or {}),
                          'note': 'OLS y = b0 + sum(bi*xi) on the measured table rows left after exclude_rows; dims not in the table do not affect the prediction'}
                         if table else None)}
    if feas:
        with open(os.path.join(out_dir, 'grid_feasible.csv'), 'w', newline='', encoding='utf-8') as fh:
            w = csv.DictWriter(fh, fieldnames=list(dict.fromkeys(k for row in feas for k in row)))
            w.writeheader()
            for f in (scored + [f for f in feas if f['response'] is None])[:5000]:
                w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,dict) else v for k,v in f.items()})
    return res


def md_table(rows, cols):
    out = ['| ' + ' | '.join(cols) + ' |', '|' + '---|' * len(cols)]
    for r in rows:
        out.append('| ' + ' | '.join(str(r.get(c, '')).replace('|', '/').replace('\n', ' ') for c in cols) + ' |')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='/app/work/model.json')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--design', type=int, default=0, help='also pick K space-filling feasible points (search mode)')
    a = ap.parse_args()
    try:
        model = json.load(open(a.model, encoding='utf-8'))
    except Exception as e:
        print(f'ERROR cannot read {a.model}: {e}. Fix the JSON (small edit) and re-run.')
        sys.exit(1)
    model['_path'] = a.model
    # extra plan files written in later replies (e.g. /app/work/model_final.json with {"plans": [...]}) are appended
    import glob as _glob
    for extra in sorted(_glob.glob(os.path.join(os.path.dirname(os.path.abspath(a.model)), 'model_*.json'))):
        try:
            ex = json.load(open(extra, encoding='utf-8'))
            ids = {p.get('id') for p in model.get('plans', [])}
            model.setdefault('plans', []).extend([p for p in ex.get('plans', []) if p.get('id') not in ids])
            for k in ('resources', 'constraints', 'parameters'):
                have = {x.get('id') or x.get('name') for x in model.get(k, [])}
                model.setdefault(k, []).extend([x for x in ex.get(k, []) if (x.get('id') or x.get('name')) not in have])
            if isinstance(ex.get('search'), dict):
                model.setdefault('search', {}).update(ex['search'])
            print(f'(merged {os.path.basename(extra)})')
        except Exception as e:
            print(f'ERROR cannot read {extra}: {e}')
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    res = {r.get('id'): r for r in model.get('resources', [])}
    params = {p.get('name'): p for p in model.get('parameters', [])}
    constraints = model.get('constraints', [])
    ledgers = [plan_ledger(p, res, params, constraints, model) for p in model.get('plans', [])]
    cmp_ = compare(ledgers, model.get('criteria'))
    grid = grid_search(model, params, a.out, a.design) if model.get('search') else None
    out = {'currency': model.get('currency', ''), 'time_unit': model.get('time_unit', 'h'), 'plans': ledgers,
           'comparison': cmp_, 'grid_search': grid,
           'method': 'plan_calc.py: cost = sum(qty x unit_price) + fixed costs; makespan = longest dependency chain incl. '
                     'waits, resource lead times and earliest-start days; parameter values checked against finite domains; '
                     'constraints evaluated on computed metrics; comparison = weighted min-max scores with drop/double weight sensitivity.'}
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    json.dump(out, open(os.path.join(a.work, 'ledger.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    md = ['# Plan ledger (computed by plan_calc.py; every number is re-computable from the lines below)', '']
    tu, cur = out['time_unit'], out['currency']
    lu = model.get('labor_unit', tu)
    md += md_table([{'plan': f"{L['id']} {L['version']}", 'label': L['label'], f'cost ({cur})': L['total_cost'],
                     f'makespan ({tu})': L['makespan'], f'labor ({lu})': L['labor'], 'verdict': L['verdict'],
                     'problems': len(L['problems']), 'conditions': len(L['conditions'])} for L in ledgers],
                   ['plan', 'label', f'cost ({cur})', f'makespan ({tu})', f'labor ({lu})', 'verdict', 'problems', 'conditions'])
    for L in ledgers:
        md += ['', f"## {L['id']} {L['version']} {L['label']}: {L['verdict']}", '', 'Cost lines:']
        md += md_table(L['cost_items'], ['step', 'resource', 'calc', 'source'])
        md += ['', f"Critical path: {' -> '.join(L['critical_path'])}; makespan {L['makespan']} {tu} (serial sum {L['serial_time']} {tu})"]
        pd_ = 24.0 if tu == 'h' else 1.0
        md += ['', 'Day-indexed schedule (day 1 = plan start; from dependencies, waits, lead times, booking starts):']
        md += md_table([{'step': x['step'], f'start ({tu})': x['start'], f'finish ({tu})': x['finish'],
                         'start day': int(x['start'] // pd_) + 1,
                         'finish day': max(int(x['start'] // pd_) + 1, int(max(x['finish'] - 1e-9, 0) // pd_) + 1)}
                        for x in L['schedule']], ['step', f'start ({tu})', f'finish ({tu})', 'start day', 'finish day'])
        if L.get('margins') and L['verdict'] != 'infeasible':
            md += ['', 'Margins (remaining room; a change larger than this flips the verdict):']
            md += md_table(L['margins'], ['what', 'check', 'margin'])
            if L.get('budget_flip_units'):
                md += ['', 'Extra units of each priced item that the budget margin can absorb: ' +
                       '; '.join(f"{x['resource']} {x['extra_units_before_budget_fails']} (at {x['unit_price']})" for x in L['budget_flip_units'])]
        if L.get('version_claims'):
            md += ['', "Version's own figures vs this ledger (a difference is a finding: name its cause):"]
            md += md_table(L['version_claims'], ['figure', 'version_states', 'ledger', 'difference', 'agrees'])
        if L['param_checks']:
            md += ['', 'Parameter checks:'] + md_table(L['param_checks'], ['param', 'value', 'unit', 'ok', 'msg', 'nearest_allowed', 'source'])
        if L['constraint_checks']:
            md += ['', 'Constraint checks:'] + md_table(L['constraint_checks'], ['id', 'check', 'ok', 'margin', 'source'])
        for p in L['problems']:
            md.append(f'- PROBLEM: {p}')
        for c in L['conditions']:
            md.append(f'- CONDITION: {c}')
    if cmp_:
        md += ['', '## Weighted comparison', '']
        md += md_table([{'criterion': r['criterion'], 'metric': r['metric'], 'dir': r['direction'], 'weight': r['weight'],
                         **{L['id']: f"{r['raw'][j]} ({r['norm'][j]})" for j, L in enumerate(ledgers)}} for r in cmp_['criteria']],
                       ['criterion', 'metric', 'dir', 'weight'] + [L['id'] for L in ledgers])
        md += ['', f"Scores: {cmp_['scores']}; ranking {cmp_['ranking']}; winner {cmp_['winner']} (margin over next feasible plan {cmp_['winner_margin']}; excluded before weighting (hard-constraint failures): {cmp_['excluded_before_weighting']}); "
                   f"robust to drop/double of any single weight: {cmp_['robust']}"]
        flips = [s for s in cmp_['sensitivity'] if s['flips']]
        for s in flips:
            md.append(f"- winner flips to {s['winner']} when weight of {s['criterion']} is {s['change']}d")
    if grid:
        md += ['', '## Grid search over the finite parameter domain', '', json.dumps({k: v for k, v in grid.items() if k not in ('top', 'pareto', 'initial_design', 'rounds')}, ensure_ascii=False)]
        if grid.get('top'):
            md += ['', 'Top feasible points:'] + md_table(grid['top'], list(grid['top'][0].keys()))
        if grid.get('pareto'):
            md += ['', 'Pareto front (cost vs response):'] + md_table(grid['pareto'], list(grid['pareto'][0].keys()))
        if grid.get('rounds'):
            for rd in grid['rounds']['rounds']:
                md += ['', f"Round {rd['round']}: {rd['points']} points, cost {rd['round_cost']}, loads {rd['batches']} ({rd['batch_rule']}), time {rd['round_time']} = {rd['round_time_calc']}"]
                md += md_table(rd['rows'], list(rd['rows'][0].keys())) if rd['rows'] else []
            md += ['', f"All rounds: {grid['rounds']['total_points']} points, cost {grid['rounds']['total_cost']}, campaign time sequential {grid['rounds'].get('campaign_time_sequential')} {grid['rounds'].get('time_check', '')} {grid['rounds'].get('cost_check', '')}"]
        if grid.get('initial_design'):
            md += ['', 'Space-filling initial design (feasible set):'] + md_table(grid['initial_design'], list(grid['initial_design'][0].keys()))
    open(os.path.join(a.out, 'plan_ledger.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    with open(os.path.join(a.out, 'plan_ledger.csv'), 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(['plan', 'version', 'step', 'resource', 'qty', 'unit', 'unit_price', 'amount', 'source'])
        for L in ledgers:
            for i in L['cost_items']:
                w.writerow([L['id'], L['version'], i['step'], i['resource'], i['qty'], i['unit'], i['unit_price'], i['amount'], i['source']])

    # console summary
    print(f'{len(ledgers)} plans; currency {cur}; time unit {tu}')
    for L in ledgers:
        print(f"- {L['id']} {L['version']}: cost {L['total_cost']} {cur}, makespan {L['makespan']} {tu}, labor {L['labor']}, verdict {L['verdict']}")
        for c_ in L.get('version_claims', []):
            if not c_['agrees']:
                print(f"    STATED vs LEDGER {c_['figure']}: version {c_['version_states']} vs ledger {c_['ledger']} (diff {c_['difference']})")
        for p in L['problems'][:6]:
            print(f'    PROBLEM {p[:200]}')
        for c in L['conditions'][:6]:
            print(f'    CONDITION {c[:200]}')
    if cmp_:
        print(f"COMPARISON scores {cmp_['scores']} ranking {cmp_['ranking']} winner {cmp_['winner']} margin over next feasible {cmp_['winner_margin']} robust {cmp_['robust']}")
        if cmp_['excluded_before_weighting']:
            print(f"    excluded before weighting (fail a hard constraint): {cmp_['excluded_before_weighting']}")
        for s in cmp_['sensitivity']:
            if s['flips']:
                print(f"    flips to {s['winner']} if {s['criterion']} weight {s['change']}")
    if grid:
        if grid.get('error'):
            print('GRID ERROR', grid['error'])
        else:
            print(f"GRID {grid['grid_points']} points, {grid['feasible_points']} feasible, objective {grid['objective']} ({grid['response_basis']})")
            for t in grid['top'][:5]:
                print('    top', json.dumps(t, ensure_ascii=False))
            if grid.get('best_within_budget'):
                print('    best within budget', json.dumps(grid['best_within_budget'], ensure_ascii=False))
            for t in grid.get('initial_design', [])[:8]:
                print('    design', json.dumps(t, ensure_ascii=False))
            if grid.get('extra_response_checks'):
                print('    extra responses', json.dumps(grid['extra_response_checks'], ensure_ascii=False)[:600])
            if grid.get('target'):
                print('    target', grid['target'])
            if grid.get('rounds'):
                R = grid['rounds']
                print(f"    ROUNDS total {R['total_points']} points, cost {R['total_cost']}, campaign time (sequential) {R.get('campaign_time_sequential')}"
                      f" {R.get('time_check', '')} {R.get('cost_check', '')}")
                for rd in R['rounds']:
                    print(f"      {rd['round']}: {rd['points']} pts, infeasible {rd['infeasible_points']}, cost {rd['round_cost']}, loads {rd['batches']}, time {rd['round_time']} = {rd['round_time_calc']}")
                    for r in rd['rows']:
                        if not r['feasible']:
                            print('        INFEASIBLE', json.dumps(r, ensure_ascii=False)[:220])
            if grid.get('table_fit'):
                print('    table fit', json.dumps(grid['table_fit'], ensure_ascii=False)[:700])
            if grid.get('eval_errors'):
                print('    eval errors:', grid['eval_errors'])
    print(f'Wrote {a.work}/ledger.json, {a.out}/plan_ledger.md, {a.out}/plan_ledger.csv')
    # safety net: a computed provisional answer so result.json is useful even if the run ends before the agent's answer
    try:
        lines = []
        for L in ledgers:
            lines.append(f"{L['id']} {L['version']}: cost {L['total_cost']} {cur}, makespan {L['makespan']} {tu}, verdict {L['verdict']}"
                         + (f"; problems: {'; '.join(L['problems'][:3])}" if L['problems'] else ''))
        auto = {'summary': 'PROVISIONAL (computed by plan_calc.py before the written analysis): ' + ' | '.join(lines),
                'status': {'state': 'partial', 'reason': 'only the computed ledger is available so far; written analysis pending'},
                'ledger_verdicts': [{'plan': L['id'], 'version': L['version'], 'verdict': L['verdict'], 'total_cost': L['total_cost'],
                                     'makespan': L['makespan'], 'problems': L['problems'], 'conditions': L['conditions'],
                                     'source': 'plan_ledger.md'} for L in ledgers]}
        if cmp_:
            auto['ledger_comparison'] = {k: cmp_.get(k) for k in ('scores', 'ranking', 'winner', 'winner_margin', 'excluded_before_weighting')}
        if grid and not grid.get('error'):
            auto['ledger_search'] = {k: grid.get(k) for k in ('feasible_points', 'best_within_budget', 'extra_response_checks', 'rounds') if grid.get(k)}
        json.dump(auto, open(os.path.join(a.work, 'answer_0_auto.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        import subprocess as _sp
        _sp.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'exp_finalize.py'), '--profile', 'auto',
                 '--work', a.work, '--out', a.out], capture_output=True, timeout=40)
    except Exception as e:
        print('(provisional result not written:', str(e)[:100], ')')


if __name__ == '__main__':
    main()
