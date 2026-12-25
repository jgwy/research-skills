#!/usr/bin/env python3
"""Lean merger & verifier for exp01-v5.

Combines PW4 110283's clean output footprint (result.json w/ exact case_id, contract fields,
sources, verification, run_record + clean Markdown-table report.md; NO report.html or extra
sidecar bloat) with v32's strict 6-dimension & verbatim-quote checks.
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp_lib as L  # noqa: E402


def _qnorm(s):
    t = L.norm_ws(s)
    for a_ch, b_ch in (('，', ','), ('。', '.'), ('；', ';'), ('：', ':'), ('（', '('), ('）', ')'),
                       ('“', '"'), ('”', '"'), ('‘', "'"), ('’', "'"), ('–', '-'), ('—', '-')):
        t = t.replace(a_ch, b_ch)
    return re.sub(r'\s+', ' ', t).strip(' .;:"\'')


def _cell(v, lim=220):
    s = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str('' if v is None else v)
    s = s.replace('|', '/').replace('\n', ' ').strip()
    return (s[:lim] + '...') if len(s) > lim else s


def _md_render(v):
    if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
        cols = []
        for x in v:
            for k in x:
                if k not in cols:
                    cols.append(k)
        cols = cols[:8]
        out = ['| ' + ' | '.join(cols) + ' |', '|' + '---|' * len(cols)]
        out += ['| ' + ' | '.join(_cell(x.get(c, '')) for c in cols) + ' |' for x in v]
        return out
    if isinstance(v, list):
        return [f'- {_cell(x, 320)}' for x in v]
    if isinstance(v, dict):
        out = []
        for k, x in v.items():
            if isinstance(x, (dict, list)):
                out += [f'**{k}**', ''] + _md_render(x) + ['']
            else:
                out.append(f'- **{k}**: {_cell(x, 500)}')
        return out
    return [str(v)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='/input')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    a = ap.parse_args()

    cp = L.find_case(a.input)
    case = L.load_json(cp) if cp else {}
    cid = L.case_id_of(case)
    fields = [k for k, _ in L.contract_fields(case)]

    merged = {}
    errors, warns = [], []
    for fn in ('core.json', 'audit.json'):
        p = os.path.join(a.work, fn)
        if not os.path.exists(p):
            errors.append(f'missing {fn}')
            continue
        try:
            obj = json.load(open(p, encoding='utf-8'))
            if isinstance(obj, dict):
                merged.update(obj)
        except Exception as e:
            errors.append(f'invalid JSON in {fn}: {e}')

    lp = os.path.join(a.work, 'ledger.json')
    ledger = json.load(open(lp, encoding='utf-8')) if os.path.exists(lp) else None
    if not ledger:
        warns.append('ledger.json missing: run plan_audit.py calc')

    # Map output_contract fields cleanly
    result = {'case_id': cid}
    cmap = merged.get('contract') if isinstance(merged.get('contract'), dict) else {}
    used = {}
    for f in fields:
        if f == 'case_id':
            continue
        if f in merged and merged[f] not in (None, '', [], {}):
            result[f] = merged[f]
            used[f] = f
            continue
        spec = cmap.get(f)
        if isinstance(spec, list) and all(isinstance(x, str) and x in merged for x in spec):
            result[f] = {x: merged[x] for x in spec}
            used[f] = spec
        elif isinstance(spec, str) and spec in merged:
            result[f] = merged[spec]
            used[f] = spec
        elif spec not in (None, '', [], {}):
            result[f] = spec
            used[f] = 'contract'
        else:
            errors.append(f'contract field "{f}" missing (map in contract or write key)')

    mapped_src = set()
    for u in used.values():
        if isinstance(u, list):
            mapped_src.update(u)
        elif isinstance(u, str) and u != 'contract':
            mapped_src.add(u)
    for k, v in merged.items():
        if k in result or k == 'contract' or k.startswith('_'):
            continue
        if k in mapped_src and k not in ('summary', 'status'):
            continue
        result[k] = v

    # Attach compact computed ledger + PW4-style sources & run_record
    if ledger:
        result['computed'] = {
            'file': 'plan_ledger.md',
            'bill_parity_warnings': ledger.get('bill_parity_warnings') or [],
            'plans': [{k: P.get(k) for k in ('id', 'version', 'total_cost', 'currency', 'cost_is_lower_bound',
                                             'missing_prices', 'makespan', 'time_unit', 'makespan_basis',
                                             'critical_path', 'labor', 'verdict', 'problems', 'conditions', 'relaxations')}
                      for P in (ledger.get('plans') or [])],
        }
    prep_p = os.path.join(a.work, 'prep.json')
    prep = json.load(open(prep_p, encoding='utf-8')) if os.path.exists(prep_p) else {}
    if 'sources' not in result:
        result['sources'] = [f['file'] for f in (prep.get('files') or [])]

    # Quote verification against extracts
    pool = [_qnorm(json.dumps(case, ensure_ascii=False))]
    xdir = os.path.join(a.work, 'extract')
    if os.path.isdir(xdir):
        for fn in os.listdir(xdir):
            pool.append(_qnorm(open(os.path.join(xdir, fn), encoding='utf-8', errors='replace').read()))

    n_q = n_qok = 0
    for sec in ('hypotheses', 'revision', 'basis', 'risks', 'controls'):
        arr = merged.get(sec)
        if not isinstance(arr, list):
            continue
        for i, it in enumerate(arr):
            if isinstance(it, dict) and isinstance(it.get('quote'), str) and it['quote'].strip():
                n_q += 1
                nq = _qnorm(it['quote'])
                if nq == 'silent' or all(any(p.strip() in t for t in pool) for p in nq.split('...') if p.strip()):
                    n_qok += 1
                else:
                    warns.append(f'{sec}[{i}] quote mismatch: {it["quote"][:55]}')

    # 6-dimension checks
    ctrls = merged.get('controls') if isinstance(merged.get('controls'), list) else []
    vars_ = merged.get('variables') if isinstance(merged.get('variables'), list) else []
    params = merged.get('parameters') if isinstance(merged.get('parameters'), list) else []
    risks = merged.get('risks') if isinstance(merged.get('risks'), list) else []
    confs = merged.get('confirmations') if isinstance(merged.get('confirmations'), list) else []
    ctypes = sorted({str(x.get('type', '')).lower() for x in ctrls if isinstance(x, dict) and x.get('type')})
    roles = sorted({str(x.get('role', '')).lower() for x in vars_ if isinstance(x, dict)})
    if len(ctrls) < 2 or len(ctypes) < 2:
        warns.append(f'controls: {len(ctrls)} items / {len(ctypes)} distinct types')
    if not any('confound' in r or 'controlled' in r for r in roles):
        warns.append('variables lack confounder/controlled role')
    if any(not str(x.get('out_of_range_action', '')).strip() for x in params if isinstance(x, dict)):
        warns.append('some parameters lack out_of_range_action')
    if any(not all(str(x.get(k, '')).strip() for k in ('detection_criterion', 'stop_loss', 'fallback')) for x in risks if isinstance(x, dict)):
        warns.append('some risks lack detection_criterion/stop_loss/fallback')
    if any(('blocking' not in x or not str(x.get('owner_role', '')).strip()) for x in confs if isinstance(x, dict)):
        warns.append('some confirmations lack blocking/owner_role')

    result['verification'] = {
        'quotes_verbatim': f'{n_qok}/{n_q}',
        'six_dim': {
            'hypotheses': len(merged.get('hypotheses') or []),
            'var_roles': roles, 'controls': len(ctrls), 'ctrl_types': ctypes,
            'params': len(params), 'risks': len(risks), 'confirmations': len(confs),
            'has_power': bool(merged.get('statistics_power')),
        },
        'contract_mapping': used, 'errors': errors, 'warnings': warns[:15],
    }
    result['run_record'] = {
        'finalized_utc': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'tools': 'scan_case.py, plan_audit.py, plan_stats.py, exp_finalize_v5.py (stdlib Python)',
    }

    os.makedirs(a.out, exist_ok=True)
    raw = json.dumps(result, ensure_ascii=False, indent=1)
    if len(raw) > 85000 and 'computed' in result:
        result['computed'] = {'file': 'plan_ledger.md', 'note': 'see plan_ledger.md'}
        raw = json.dumps(result, ensure_ascii=False, indent=1)
    open(os.path.join(a.out, 'result.json'), 'w', encoding='utf-8').write(raw)

    # Clean, concise Markdown-table report.md (no report.html / raw JSON dumps!)
    md = [f'# Result — {cid}', '']
    order = ['summary', 'status'] + [k for k in result if k not in ('case_id', 'summary', 'status', 'run_record', 'sources')]
    for k in order:
        if k in result:
            md += [f'## {k}', ''] + _md_render(result[k]) + ['']
    open(os.path.join(a.out, 'report.md'), 'w', encoding='utf-8').write('\n'.join(md) + '\n')

    print(f'result.json={len(raw)}B case_id={cid!r} contract_ok={len(used)}/{len([f for f in fields if f != "case_id"])} '
          f'quotes={n_qok}/{n_q} errors={len(errors)} warnings={len(warns)}')
    for e in errors:
        print('ERROR:', e)
    for w in warns[:10]:
        print('WARN:', w)
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
