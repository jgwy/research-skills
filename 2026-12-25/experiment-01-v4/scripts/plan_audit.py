#!/usr/bin/env python3
"""Single-call deterministic plan calculator + result verifier (stdlib only).

Subcommands:
  python3 plan_audit.py calc /app/work/spec.json --work /app/work --out /app/output
  python3 plan_audit.py check /app/output/result.json --input /input --work /app/work --out /app/output
"""
import argparse
import ast
import csv
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bookings import allocate  # noqa: E402
import exp_lib as L  # noqa: E402

OPS = {'<=': lambda a, b: a <= b + 1e-9, '<': lambda a, b: a < b, '>=': lambda a, b: a >= b - 1e-9,
       '>': lambda a, b: a > b, '==': lambda a, b: abs(a - b) <= 1e-9 * max(1.0, abs(b)), '!=': lambda a, b: a != b}
FUNCS = {'min': min, 'max': max, 'abs': abs, 'round': round, 'sqrt': math.sqrt, 'ceil': math.ceil, 'floor': math.floor}
ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Name, ast.Load, ast.Constant,
           ast.Call, ast.IfExp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.FloorDiv, ast.USub, ast.UAdd,
           ast.And, ast.Or, ast.Not, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq)


def num(v, default=None):
    if v is None or v == '' or isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(',', '').strip())
    except ValueError:
        return default


def r2(x):
    return None if x is None else round(x, 4)


def safe_eval(expr, env):
    tree = ast.parse(str(expr), mode='eval')
    for node in ast.walk(tree):
        if not isinstance(node, ALLOWED):
            raise ValueError(f'disallowed {type(node).__name__} in "{expr}"')
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in FUNCS):
            raise ValueError(f'disallowed fn in "{expr}"')
    scope = dict(FUNCS)
    scope.update(env)
    return eval(compile(tree, '<expr>', 'eval'), {'__builtins__': {}}, scope)


def check_param(p, v):
    if v is None:
        return False, 'missing', None
    vals = p.get('values')
    if isinstance(vals, list) and vals:
        if any((num(v) is not None and num(x) is not None and abs(num(v) - num(x)) < 1e-9) or str(v) == str(x) for x in vals):
            return True, 'in_domain', v
        nv = num(v)
        cands = [x for x in vals if num(x) is not None]
        nearest = min(cands, key=lambda x: abs(num(x) - nv)) if (cands and nv is not None) else None
        return False, f'not in {vals}', nearest
    nv, lo, hi, st = num(v), num(p.get('min')), num(p.get('max')), num(p.get('step'))
    if nv is None:
        return False, 'non-numeric', None
    if lo is not None and nv < lo - 1e-9:
        return False, f'< min {lo}', lo
    if hi is not None and nv > hi + 1e-9:
        return False, f'> max {hi}', hi
    if st and lo is not None:
        grid = round(lo + round((nv - lo) / st) * st, 10)
        if abs(grid - nv) > 1e-6:
            return False, f'off step {st}', grid
    return True, 'in_range', nv


def eval_plan(plan, res, params, constraints, cur, unit):
    per_day = {'h': 24.0, 'min': 1440.0, 's': 86400.0, 'd': 1.0, 'day': 1.0}.get(unit, 1.0)
    items, probs, conds, relax = [], [], [], []
    usage = {}
    missing_prices = []
    for st in plan.get('steps') or []:
        for u in st.get('uses') or []:
            rid = u.get('resource')
            r = res.get(rid)
            qty = num(u.get('qty'), 0.0)
            if r is None:
                probs.append(f'step {st.get("id")}: unknown resource {rid}')
                continue
            price = num(r.get('unit_price'))
            amt = None if price is None else qty * price
            if price is None:
                if rid not in missing_prices:
                    missing_prices.append(rid)
                conds.append(f'missing unit_price for {rid}: total_cost is a LOWER BOUND')
            items.append({'step': st.get('id'), 'resource': rid, 'qty': qty, 'unit': r.get('unit', ''),
                          'unit_price': price, 'amount': r2(amt), 'source': r.get('source', '')})
            usage[rid] = usage.get(rid, 0.0) + qty
    for fc in plan.get('fixed_costs') or []:
        amt = num(fc.get('amount'))
        items.append({'step': '-', 'resource': fc.get('item', 'fixed'), 'qty': 1, 'unit': 'lot',
                      'unit_price': amt, 'amount': r2(amt), 'source': fc.get('source', '')})
    total = sum(i['amount'] for i in items if i['amount'] is not None)

    # Dependency lower-bound schedule
    steps = {s.get('id'): s for s in (plan.get('steps') or [])}
    start, finish, order = {}, {}, []

    def visit(sid, stack=()):
        if sid in finish:
            return finish[sid]
        if sid in stack or sid not in steps:
            probs.append(f'bad dependency/cycle at {sid}')
            return 0.0
        s = steps[sid]
        t0 = max([0.0] + [visit(d, stack + (sid,)) for d in (s.get('after') or [])])
        for u in s.get('uses') or []:
            r = res.get(u.get('resource')) or {}
            for k in ('earliest_start_day', 'lead_time_days'):
                v = num(r.get(k))
                if v is not None:
                    t0 = max(t0, v * per_day)
        if num(s.get('not_before')) is not None:
            t0 = max(t0, num(s.get('not_before')))
        dur = num(s.get('duration'), num(s.get('hours'), 0.0)) + num(s.get('wait'), num(s.get('wait_h'), 0.0))
        start[sid], finish[sid] = t0, t0 + dur
        order.append(sid)
        return finish[sid]

    for sid in steps:
        visit(sid)
    makespan = max(finish.values(), default=0.0)
    labor = sum(num(s.get('labor'), num(s.get('labor_h'), 0.0)) for s in steps.values())
    crit = []
    if finish:
        cur_id = max(finish, key=finish.get)
        while cur_id and cur_id not in crit:
            crit.append(cur_id)
            deps = [d for d in (steps[cur_id].get('after') or []) if d in finish]
            cur_id = max(deps, key=finish.get) if deps and abs(max(finish[d] for d in deps) - start[cur_id]) < 1e-9 else None
        crit.reverse()

    # Capacity & availability checks
    for rid, q in usage.items():
        r = res[rid]
        cap = num(r.get('capacity'))
        stt = str(r.get('status', '')).lower()
        if cap is not None and q > cap + 1e-9:
            probs.append(f'{rid}: qty {r2(q)} > capacity {cap:g}')
            relax.append(f'Increase {rid} capacity by >= {r2(q - cap)} {r.get("unit", "")}')
        if stt in ('unavailable', 'out_of_stock', 'blocked', 'booked_out', 'absent'):
            probs.append(f'{rid}: status={r.get("status")}')
        elif stt in ('purchase', 'bookable', 'outsource', 'pending', 'conditional'):
            conds.append(f'{rid}: {r.get("status")}' + (f' (lead {r.get("lead_time_days")} d)' if r.get('lead_time_days') else ''))

    # Exclusive / multi-unit joint booking
    witness = None
    if steps and any(r.get('exclusive') or 'windows' in r or r.get('units') or r.get('slots') for r in res.values()):
        dls = [float(c['value']) for c in constraints if c.get('metric') == 'makespan'
               and c.get('op', '<=') == '<=' and c.get('hard', True) and num(c.get('value')) is not None]
        try:
            witness = allocate(plan, res, per_day, min(dls, default=math.inf))
        except Exception as e:
            witness = {'status': 'invalid_calendar', 'reason': str(e), 'schedule': []}
        if witness['status'] == 'scheduled':
            makespan = witness['makespan']
            crit = witness.get('critical_path') or crit
        elif witness['status'] == 'no_schedule':
            probs.append('no joint booking: ' + '; '.join((witness.get('diagnosis') or [])[:3]))
            for dx in (witness.get('diagnosis') or [])[:2]:
                relax.append(f'Booking fix: {dx}')
        else:
            conds.append(f'booking unresolved: {witness["status"]}')

    # Per-day load checks
    sched = witness['schedule'] if (witness and witness.get('schedule')) else [{'step': s, 'start': start[s], 'finish': finish[s]} for s in order]
    for rid, r in res.items():
        mpd = num(r.get('max_per_day'))
        if mpd is None:
            continue
        loads = {}
        for row in sched:
            st_obj = steps.get(row['step']) or {}
            qty = sum(num(u.get('qty'), 0.0) for u in (st_obj.get('uses') or []) if u.get('resource') == rid)
            if qty <= 0:
                continue
            d0 = int(row['start'] // per_day) + 1
            d1 = max(d0, int(max(row['finish'] - 1e-9, 0.0) // per_day) + 1)
            for d in range(d0, d1 + 1):
                loads[d] = loads.get(d, 0.0) + qty / max(1, d1 - d0 + 1)
        for d, ld in sorted(loads.items()):
            if ld > mpd + 1e-6:
                probs.append(f'{rid}: day {d} load {r2(ld)} > max_per_day {mpd:g}')
                relax.append(f'Split {rid} step across days (excess {r2(ld - mpd)} on day {d})')

    # Parameters
    pchecks = []
    pvals = plan.get('params') or {}
    for pname, pv in pvals.items():
        p = params.get(pname)
        if not p:
            pchecks.append({'param': pname, 'value': pv, 'ok': None, 'msg': 'no domain'})
            continue
        ok, msg, near = check_param(p, pv)
        pchecks.append({'param': pname, 'value': pv, 'ok': ok, 'msg': msg, 'nearest': near})
        if not ok:
            probs.append(f'param {pname}={pv}: {msg}' + (f' (nearest {near})' if near is not None else ''))
            if near is not None:
                relax.append(f'Clamp {pname}: {pv} -> {near}')

    # Constraints
    env = {k: num(v, v) for k, v in pvals.items()}
    env.update({k: num(v, v) for k, v in (plan.get('quantities') or {}).items()
                if k not in ('total_cost', 'makespan', 'labor')})
    env.update({'total_cost': total, 'makespan': makespan, 'labor': labor})
    cchecks = []
    for c in constraints:
        cid_ = c.get('id', 'C')
        hard = c.get('hard', True)
        try:
            if c.get('expr'):
                ok = bool(safe_eval(c['expr'], env))
                margin, shown = None, c['expr']
            else:
                lhs, rhs, op = env.get(c['metric']), num(c['value']), c.get('op', '<=')
                if lhs is None:
                    raise NameError(c['metric'])
                ok = OPS[op](lhs, rhs)
                margin = r2(rhs - lhs) if op in ('<=', '<') else r2(lhs - rhs)
                shown = f'{c["metric"]} {r2(lhs)} {op} {rhs}'
                # Conservative headroom warning when prices are missing!
                if c.get('metric') == 'total_cost' and missing_prices and ok and rhs and margin < 0.10 * rhs:
                    conds.append(f'LOW HEADROOM ({r2(margin)} {cur} < 10% of {rhs}) with missing price(s) {missing_prices}: '
                                 f'label budget-conditional or reserve a larger buffer!')
            cchecks.append({'id': cid_, 'check': shown, 'ok': ok, 'margin': margin, 'hard': hard})
            if not ok:
                (probs if hard else conds).append(f'constraint {cid_} fails: {shown}')
                if margin is not None and margin < 0:
                    relax.append(f'Relax {cid_} by >= {r2(-margin)}')
        except NameError as e:
            cchecks.append({'id': cid_, 'check': c.get('expr') or c.get('metric'), 'ok': False, 'hard': hard})
            (probs if hard else conds).append(f'constraint {cid_} missing quantity: {e}')

    verdict = 'infeasible' if probs else ('conditional' if conds else 'feasible')
    return {
        'id': plan.get('id'), 'version': plan.get('version', ''), 'label': plan.get('label', ''),
        'total_cost': r2(total), 'currency': cur, 'cost_is_lower_bound': bool(missing_prices),
        'missing_prices': missing_prices, 'makespan': r2(makespan), 'time_unit': unit, 'labor': r2(labor),
        'makespan_basis': (f'scheduled ({witness.get("optimal_or_best")})' if witness and witness['status'] == 'scheduled' else 'lower_bound_only'),
        'critical_path': crit, 'schedule': sched, 'joint_booking': witness,
        'cost_items': items, 'usage': {k: r2(v) for k, v in usage.items()},
        'param_checks': pchecks, 'constraint_checks': cchecks,
        'problems': probs, 'conditions': conds, 'relaxations': relax, 'verdict': verdict,
    }


def cmd_calc(args):
    spec = json.load(open(args.spec, encoding='utf-8'))
    cur = spec.get('currency', '')
    unit = spec.get('time_unit', 'h')
    res = {r['id']: r for r in (spec.get('resources') or [])}
    params = {p['name']: p for p in (spec.get('parameters') or [])}
    constraints = spec.get('constraints') or []
    ledgers = [eval_plan(p, res, params, constraints, cur, unit) for p in (spec.get('plans') or [])]

    parity = []
    if len(ledgers) >= 2:
        priced = sorted({rid for L in ledgers for rid in L['usage'] if num((res.get(rid) or {}).get('unit_price')) is not None})
        for L in ledgers:
            miss = [rid for rid in priced if rid not in L['usage']]
            if miss:
                parity.append({'plan': L['id'], 'omits': miss})

    # Auto-compute exact noncentral-t power/MDE sensitivity table when spec includes "stats"
    power_sens = None
    st_cfg = spec.get('stats')
    if isinstance(st_cfg, dict) and num(st_cfg.get('delta')) is not None and num(st_cfg.get('sd')) is not None:
        try:
            from expkit import power_summary
            power_sens = power_summary(
                delta=float(st_cfg['delta']),
                sd=float(st_cfg['sd']),
                n_values=tuple(int(x) for x in (st_cfg.get('n_values') or [2, 3, 4, 5, 6])),
                alpha=float(st_cfg.get('alpha', 0.05)),
                paired=bool(st_cfg.get('paired', True)),
                arms=int(st_cfg.get('arms', 2)),
                target_power=float(st_cfg.get('target_power', 0.80)),
            )
        except Exception as e:
            power_sens = {'error': str(e)[:160]}

    # Auto-compute parametric missing-price budget headroom ladder for FINAL (or last plan)
    mp_ladder = []
    budget_val = next((num(c.get('value')) for c in constraints if c.get('metric') == 'total_cost' and c.get('op', '<=') == '<='), None)
    fin_plan = next((L for L in ledgers if str(L.get('id', '')).upper() == 'FINAL'), ledgers[-1] if ledgers else None)
    if fin_plan and fin_plan.get('cost_is_lower_bound') and budget_val is not None:
        floor = float(fin_plan['total_cost'])
        rem = round(budget_val - floor, 4)
        mp_list = ', '.join(fin_plan.get('missing_prices') or [])
        for frac, note in ((0.0, 'free/in-stock'), (0.25, '25% of remaining'), (0.5, '50% of remaining'),
                           (1.0, 'max break-even quote'), (1.25, '25% over break-even')):
            q = round(max(0.0, rem * frac), 2)
            tot = round(floor + q, 2)
            mp_ladder.append({
                'scenario': note,
                f'assumed_cost({mp_list})': f'{q} {cur}',
                'total_cost': f'{tot} {cur}',
                'budget_margin': f'{round(budget_val - tot, 2)} {cur}',
                'feasible': tot <= budget_val + 1e-9,
            })

    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)
    out_obj = {'currency': cur, 'time_unit': unit, 'plans': ledgers, 'bill_parity_warnings': parity,
               'power_sensitivity': power_sens, 'missing_price_ladder': mp_ladder}
    json.dump(out_obj, open(os.path.join(args.work, 'ledger.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    md = ['# Plan Ledger (plan_audit.py)', '',
          '| plan | cost | makespan | labor | verdict | basis |', '|---|---|---|---|---|---|']
    for L in ledgers:
        lb = ' (LB!)' if L['cost_is_lower_bound'] else ''
        md.append(f'| {L["id"]} {L["version"]} | {L["total_cost"]} {cur}{lb} | {L["makespan"]} {unit} | {L["labor"]} | {L["verdict"]} | {L["makespan_basis"]} |')
    for L in ledgers:
        md += ['', f'## {L["id"]} ({L["version"]}): {L["verdict"]}', f'- Critical path: {" -> ".join(L["critical_path"])}']
        for it in L['cost_items']:
            md.append(f'  - {it["step"]} {it["resource"]}: {it["qty"]:g} x {it["unit_price"]} = {it["amount"]} {cur}')
        for s in L['schedule']:
            occ = s.get('occupancy')
            extra = f' occ={occ}' if occ else ''
            md.append(f'  - sched {s["step"]}: [{s["start"]}, {s["finish"]}] {unit}{extra}')
        for p in L['problems']:
            md.append(f'  - PROBLEM: {p}')
        for c in L['conditions']:
            md.append(f'  - COND: {c}')
        for rx in L['relaxations']:
            md.append(f'  - RELAX: {rx}')
    if parity:
        md += ['', '## Bill-of-Materials Parity'] + [f'- {x["plan"]} omits {x["omits"]}' for x in parity]
    if mp_ladder:
        md += ['', '## Missing-Price Headroom Ladder'] + [f'- {x["scenario"]}: total={x["total_cost"]}, margin={x["budget_margin"]}, feasible={x["feasible"]}' for x in mp_ladder]
    if power_sens and power_sens.get('table'):
        md += ['', f'## Exact Noncentral-t Power Table ({power_sens["test"]}, arms={power_sens["arms"]}, alpha={power_sens["alpha_per_comp"]}, d={power_sens["effect_d"]}, req_n={power_sens["required_n"]})']
        md += [f'- n={r["n"]}: power={r["power"]}, mde_80={r["mde_at_target"]}' for r in power_sens['table']]
    open(os.path.join(args.out, 'plan_ledger.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')

    with open(os.path.join(args.out, 'plan_ledger.csv'), 'w', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        w.writerow(['plan', 'step', 'resource', 'qty', 'unit_price', 'amount'])
        for L in ledgers:
            for it in L['cost_items']:
                w.writerow([L['id'], it['step'], it['resource'], it['qty'], it['unit_price'], it['amount']])

    # Compact console print (< 6 KB)
    txt = '\n'.join(md)
    print(txt[:6500] + ('\n... [full in plan_ledger.md]' if len(txt) > 6500 else ''))


def _qnorm(s):
    t = L.norm_ws(s)
    for a_ch, b_ch in (('，', ','), ('。', '.'), ('；', ';'), ('：', ':'), ('（', '('), ('）', ')'),
                       ('“', '"'), ('”', '"'), ('‘', "'"), ('’', "'"), ('–', '-'), ('—', '-')):
        t = t.replace(a_ch, b_ch)
    return re.sub(r'\s+', ' ', t).strip(' .;:"\'')


def cmd_check(args):
    res_obj = json.load(open(args.result, encoding='utf-8'))
    cp = L.find_case(args.input)
    case = L.load_json(cp) if cp else {}
    exp_cid = L.case_id_of(case)
    exp_fields = [k for k, _ in L.contract_fields(case)]

    errors, warns = [], []
    if res_obj.get('case_id') != exp_cid:
        errors.append(f'case_id mismatch: got {res_obj.get("case_id")!r}, expected {exp_cid!r}')
    for f in exp_fields:
        if f not in res_obj or res_obj.get(f) in (None, '', [], {}):
            errors.append(f'missing/empty contract field: {f}')
    raw_sz = len(json.dumps(res_obj, ensure_ascii=False))
    if raw_sz > 90000:
        warns.append(f'result.json is {raw_sz} chars (> 90 KB)')

    # Gather text recursively for 6-dim & quote checks
    def find_section(name):
        if name in res_obj:
            return res_obj[name]
        for v in res_obj.values():
            if isinstance(v, dict) and name in v:
                return v[name]
        return None

    # Build source pool
    pool = [_qnorm(json.dumps(case, ensure_ascii=False))]
    xdir = os.path.join(args.work, 'extract')
    if os.path.isdir(xdir):
        for fn in os.listdir(xdir):
            pool.append(_qnorm(open(os.path.join(xdir, fn), encoding='utf-8', errors='replace').read()))

    n_q = n_qok = 0
    for sec in ('hypotheses', 'revision', 'basis', 'risks', 'controls'):
        arr = find_section(sec)
        if not isinstance(arr, list):
            continue
        for i, it in enumerate(arr):
            if not isinstance(it, dict):
                continue
            q = it.get('quote')
            if isinstance(q, str) and q.strip():
                n_q += 1
                nq = _qnorm(q)
                if nq == 'silent' or all(any(p.strip() in t for t in pool) for p in nq.split('...') if p.strip()):
                    n_qok += 1
                else:
                    warns.append(f'{sec}[{i}] quote not verbatim: {q[:60]}')

    # 6-dim audit
    hyps = find_section('hypotheses') or []
    vars_ = find_section('variables') or []
    ctrls = find_section('controls') or []
    params = find_section('parameters') or []
    risks = find_section('risks') or []
    confs = find_section('confirmations') or []
    roles = sorted({str(x.get('role', '')).lower() for x in vars_ if isinstance(x, dict)})
    ctypes = sorted({str(x.get('type', '')).lower() for x in ctrls if isinstance(x, dict) and x.get('type')})
    if len(ctrls) < 2 or len(ctypes) < 2:
        warns.append(f'controls: only {len(ctrls)} items / {len(ctypes)} distinct types')
    if any(not str(x.get('out_of_range_action', '')).strip() for x in params if isinstance(x, dict)):
        warns.append('some parameters lack out_of_range_action')
    if any(not all(str(x.get(k, '')).strip() for k in ('detection_criterion', 'stop_loss', 'fallback'))
           for x in risks if isinstance(x, dict)):
        warns.append('some risks lack detection_criterion, stop_loss, or fallback')
    if any(('blocking' not in x or not str(x.get('owner_role', '')).strip()) for x in confs if isinstance(x, dict)):
        warns.append('some confirmations lack blocking/owner_role')

    # Write clean report.md
    os.makedirs(args.out, exist_ok=True)
    md = [f'# Experimental Plan Report — {exp_cid}', '']
    for k, v in res_obj.items():
        if k in ('case_id',):
            continue
        md += [f'## {k}', '', '```json' if isinstance(v, (dict, list)) else '',
               json.dumps(v, ensure_ascii=False, indent=1)[:8000] if isinstance(v, (dict, list)) else str(v),
               '```' if isinstance(v, (dict, list)) else '', '']
    open(os.path.join(args.out, 'report.md'), 'w', encoding='utf-8').write('\n'.join(md))

    print(json.dumps({
        'ok': len(errors) == 0,
        'size_bytes': raw_sz,
        'case_id': res_obj.get('case_id'),
        'contract_fields_ok': [f for f in exp_fields if f in res_obj and res_obj.get(f) not in (None, '', [], {})],
        'quotes_verbatim': f'{n_qok}/{n_q}',
        'six_dim': {
            'hypotheses': len(hyps), 'var_roles': roles,
            'controls': len(ctrls), 'ctrl_types': ctypes,
            'params': len(params), 'risks': len(risks), 'confirmations': len(confs),
        },
        'errors': errors, 'warnings': warns[:15],
    }, ensure_ascii=False, indent=1))
    if errors:
        raise SystemExit(1)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    c = sp.add_parser('calc')
    c.add_argument('spec')
    c.add_argument('--work', default='/app/work')
    c.add_argument('--out', default='/app/output')
    v = sp.add_parser('check')
    v.add_argument('result')
    v.add_argument('--input', default='/input')
    v.add_argument('--work', default='/app/work')
    v.add_argument('--out', default='/app/output')
    a = ap.parse_args()
    if a.cmd == 'calc':
        cmd_calc(a)
    else:
        cmd_check(a)


if __name__ == '__main__':
    main()
