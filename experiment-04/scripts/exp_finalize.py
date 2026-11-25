#!/usr/bin/env python3
"""Final step: merge /app/work/answer*.json (+ ledger.json / profile.json from the calculators) into
/app/output/result.json with case_id and every output_contract field, verify sources and quotes, write report.md.

Usage: python3 exp_finalize.py [--profile generate|feasibility|optimize|compare|interpret] [--work /app/work] [--out /app/output] [--input /input]
Prints the defects to fix (ERROR = must fix, WARN = should fix). Re-run after each fix.
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import exp_lib as L  # noqa: E402

REQUIRED = {
    'common': ['summary', 'status', 'risks', 'confirmations', 'assumptions', 'uncertainty', 'change_log'],
    'generate': ['hypotheses', 'variables', 'controls', 'steps', 'parameters', 'resources', 'readouts', 'revision'],
    'feasibility': ['checklist', 'verdict', 'conditions', 'missing_information', 'time_estimate'],
    'optimize': ['parameters', 'response_metrics', 'recommendation', 'search_strategy', 'stopping_rule', 'tradeoffs'],
    'compare': ['comparison_fields', 'plan_matrix', 'choice', 'rejected', 'sensitivity'],
    'interpret': ['data_overview', 'trends', 'anomalies', 'conflicts', 'causes', 'verification_steps', 'next_experiments', 'unexplained'],
}
SOURCE_KEYS = ('source', 'sources', 'locator', 'evidence', 'basis', 'source_locator', 'ref', 'refs')
EVIDENCE_SECTIONS = ('hypotheses', 'variables', 'controls', 'parameters', 'resources', 'checklist', 'risks', 'trends',
                     'anomalies', 'causes', 'plan_matrix', 'comparison_fields', 'response_metrics', 'readouts', 'basis')
SPECIAL_SOURCES = ('plan_calc', 'ledger', 'data_profile', 'profile', 'derived', 'assumption', 'not in inputs', 'not_in_inputs',
                   'computed', 'calculation', 'general knowledge', 'expert', 'task.md', 'case.json', 'this review',
                   'skill', 'convention', 'standard practice', 'not stated', 'missing', 'inference')
KEYMAP = [
    (r'confirm|确认|approval|expert|human', ['confirmations']),
    (r'verdict|feasib|可行|conclusion_per', ['verdict', 'conditions']),
    (r'missing|gap|缺', ['missing_information']),
    (r'uncertain|不确定|limitation', ['uncertainty']),
    (r'time|schedule|estimate|cost|budget|price|arithmetic|ledger|时间|成本', ['time_estimate', 'time_cost', 'sample_check', 'tradeoffs']),
    (r'sample|样本', ['sample_check']),
    (r'review|check|table|checklist|审查', ['checklist', 'verdict']),
    (r'risk|exception|fallback|异常|风险', ['risks', 'anomalies']),
    (r'basis|evidence|依据|rationale|justif|reference|citation|locator', ['basis', 'evidence']),
    (r'reject|discard|舍弃', ['rejected']),
    (r'sensitiv', ['sensitivity']),
    (r'matrix|compar|比较', ['plan_matrix', 'comparison_fields']),
    (r'choice|select|decision|选择', ['choice', 'rejected']),
    (r'search|strategy|stopping', ['search_strategy', 'stopping_rule']),
    (r'response|metric|指标', ['response_metrics']),
    (r'param|optim|recommend|参数', ['recommendation', 'parameters', 'predicted_response']),
    (r'anomal|outlier', ['anomalies', 'causes']),
    (r'trend|interpret|result|finding|解释|趋势', ['trends', 'anomalies', 'causes']),
    (r'next|follow|verif|复核|建议', ['verification_steps', 'next_experiments']),
    (r'change|version|revision|log|修订|版本', ['revision', 'change_log']),
    (r'status|state', ['status']),
    (r'source|provenance|来源', ['sources']),
    (r'plan|protocol|design|方案|procedure|step', ['plan', 'hypotheses', 'variables', 'controls', 'steps', 'parameters', 'resources', 'readouts', 'time_cost',
                                                       'next_experiments', 'verification_steps']),
    (r'summary|answer|conclusion|结论', ['summary']),
]


def load_answer(work):
    ans = {}
    files = sorted(glob.glob(os.path.join(work, 'answer*.json')))
    errs = []
    for f in files:
        try:
            part = json.load(open(f, encoding='utf-8'))
            if isinstance(part, dict):
                for k, v in part.items():
                    if k in ans and isinstance(ans[k], list) and isinstance(v, list):
                        ans[k] = ans[k] + v
                    elif k in ans and isinstance(ans[k], dict) and isinstance(v, dict):
                        ans[k] = {**ans[k], **v}
                    else:
                        ans[k] = v
        except Exception as e:
            errs.append(f'{os.path.basename(f)} is not valid JSON: {e}')
    return ans, files, errs


def has_source(it):
    return any(it.get(k) not in (None, '', [], {}) for k in SOURCE_KEYS)


def source_strings(it):
    out = []
    for k in SOURCE_KEYS:
        v = it.get(k)
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, list):
            out += [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in v]
        elif isinstance(v, dict):
            out.append(json.dumps(v, ensure_ascii=False))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--profile', default='generate')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--input', default='/input')
    ap.add_argument('--render', action='store_true', help='also render report.pdf + report_p1.png (LibreOffice/pdftoppm; ~20 s)')
    a = ap.parse_args()
    errors, warns = [], []
    prep = {}
    try:
        prep = json.load(open(os.path.join(a.work, 'prep.json'), encoding='utf-8'))
    except Exception:
        warns.append('prep.json missing: run exp_prepare.py first')
    case = {}
    cp = prep.get('case_path')
    if not (cp and os.path.exists(cp)):
        cp = L.find_case(a.input)
    if cp and os.path.exists(cp):
        try:
            case = L.load_json(cp)
        except Exception:
            pass
    cid = L.case_id_of(case, prep.get('case_id', 'unknown_case'))
    fields = [k for k, _ in L.contract_fields(case)]
    ans, files, jerrs = load_answer(a.work)
    if any(not os.path.basename(f).startswith('answer_0_auto') for f in files):
        for k in ('ledger_verdicts', 'ledger_comparison', 'ledger_search'):
            ans.pop(k, None)  # provisional keys: superseded by the written answer (the ledger stays under computed)
    errors += jerrs
    if not files:
        errors.append('no /app/work/answer*.json found: write it (templates/answer.template.json)')

    # large file groups that exp_prepare.py only listed: named as an uncertainty unless data_profile.py traces read the curves
    profiled = os.path.exists(os.path.join(a.work, 'trace_features.csv'))
    for g in prep.get('groups', []):
        if not g.get('not_extracted') or (profiled and g.get('ext') in L.CURVE_EXT):
            continue
        rec = {'item': f"{g['not_extracted']} of {g['count']} {g.get('ext') or 'extension-less'} files in {g['dir']}/ were listed but not extracted",
               'why': 'exp_prepare.py extracts only the first file of a folder with more than 12 files of one type',
               'effect': 'statements about these files rest on direct reading, if any', 'source': 'inventory.md'}
        warns.append(rec['item'] + ': make sure the ones that matter were read')
        u = ans.get('uncertainty')
        if isinstance(u, list):
            ans['uncertainty'] = u + [rec]
        elif isinstance(u, dict):
            ans['uncertainty'] = {**u, 'files_not_extracted': u.get('files_not_extracted', []) + [rec]}
        else:
            ans['uncertainty'] = ([u] if u else []) + [rec]

    # required sections
    for k in REQUIRED['common'] + REQUIRED.get(a.profile, []):
        v = ans.get(k)
        if k in ('conflicts', 'unexplained'):
            if k not in ans:
                warns.append(f'section "{k}" missing: add it (an empty list is fine only after the check was done)')
            continue
        if v in (None, '', [], {}):
            (errors if k in ('summary', 'status') else warns).append(f'section "{k}" missing or empty')

    # sources on evidence-bearing items + quote verification
    input_names = set()
    for f in prep.get('files', []):
        input_names.add(os.path.basename(f['file']).lower())
        input_names.add(os.path.splitext(os.path.basename(f['file']))[0].lower())
    for g in prep.get('groups', []):
        input_names.add(g['dir'].lower())
    extracts = {}
    for f in prep.get('files', []):
        if f.get('extract') and os.path.exists(f['extract']):
            try:
                extracts[os.path.basename(f['file']).lower()] = L.norm_ws(open(f['extract'], encoding='utf-8', errors='replace').read())
            except Exception:
                pass
    case_txt = L.norm_ws(json.dumps(case, ensure_ascii=False)) if case else ''
    n_items = n_src = n_quotes = n_qok = 0
    for sec in EVIDENCE_SECTIONS:
        v = ans.get(sec)
        if not isinstance(v, list):
            continue
        for i, it in enumerate(v):
            if not isinstance(it, dict):
                continue
            n_items += 1
            if not has_source(it):
                warns.append(f'{sec}[{i}] has no source/locator')
                continue
            n_src += 1
            srcs = ' '.join(source_strings(it)).lower()
            if input_names and not any(n and n in srcs for n in input_names) and not any(s in srcs for s in SPECIAL_SOURCES):
                warns.append(f'{sec}[{i}] source "{srcs[:80]}" names no input file (use <file> p<page>/L<line>/!R<row>/$.path, or "derived: ...")')
            q = it.get('quote')
            if isinstance(q, str) and q.strip():
                n_quotes += 1
                nq = L.norm_ws(q).strip(' .;:"\'')
                parts = [p.strip() for p in nq.split('...') if p.strip()]
                pool = [t for n, t in extracts.items() if n in srcs] or list(extracts.values())
                pool.append(case_txt)
                if parts and all(any(p in t for t in pool) for p in parts):
                    n_qok += 1
                else:
                    warns.append(f'{sec}[{i}] quote not found verbatim in its source: "{q[:70]}" (re-copy it or drop the quote)')

    # claims about candidate versions must quote the version text (verified above)
    for sec in ('revision',):
        for i, it in enumerate(ans.get(sec) or []):
            if isinstance(it, dict) and not (isinstance(it.get('quote'), str) and it['quote'].strip()):
                warns.append(f'{sec}[{i}] has no quote from the version text: copy the exact words the defect rests on '
                             f'(or "silent" when the version does not mention it)')
    # computed artefacts
    computed = {}
    lp = os.path.join(a.work, 'ledger.json')
    if os.path.exists(lp):
        led = json.load(open(lp, encoding='utf-8'))
        computed['plan_ledger'] = {
            'file': 'plan_ledger.md', 'method': led.get('method'),
            'plans': [{**{k: P.get(k) for k in ('id', 'version', 'label', 'total_cost', 'stated_cost', 'currency', 'makespan', 'time_unit',
                                                'labor', 'critical_path', 'problems', 'conditions')},
                       'mechanical_check': P.get('verdict')} for P in led.get('plans', [])],
            'note_on_mechanical_check': 'mechanical check of each plan as encoded (prices, capacities, domains, constraints); '
                                        'the reviewed verdict with its reasons is in the answer sections',
            'comparison': ({k: led['comparison'].get(k) for k in ('scores', 'ranking', 'winner', 'winner_margin', 'robust', 'note')}
                           if led.get('comparison') else None),
            'grid_search': ({k: led['grid_search'].get(k) for k in ('parameters', 'grid_points', 'feasible_points', 'objective',
                                                                    'response_basis', 'top', 'best_within_budget', 'pareto', 'initial_design')}
                            if led.get('grid_search') else None)}
        # day-indexed execution table of the recommended plan (FINAL / REC / chosen), built from the ledger
        plans_ = led.get('plans', [])
        pick = next((P for P in plans_ if str(P.get('id')).upper() in ('FINAL', 'REC')), None)
        if pick is None and isinstance(ans.get('choice'), dict):
            cid_ = str(ans['choice'].get('plan') or ans['choice'].get('id') or ans['choice'].get('selected') or '')
            pick = next((P for P in plans_ if str(P.get('id')) == cid_ or str(P.get('version')) == cid_), None)
        if pick is not None and pick.get('schedule'):
            names = {}
            for mf in sorted(glob.glob(os.path.join(a.work, 'model*.json'))):
                try:
                    for pl in json.load(open(mf, encoding='utf-8')).get('plans', []):
                        if pl.get('id') == pick.get('id'):
                            names = {st.get('id'): st.get('name') or st.get('action') or '' for st in pl.get('steps', [])}
                except Exception:  # noqa: BLE001
                    pass
            pdh = 24.0 if pick.get('time_unit', 'h') == 'h' else 1.0
            rows = []
            for x in sorted(pick['schedule'], key=lambda x: x.get('start') or 0):
                sid = x.get('step')
                rows.append({'step': sid, 'name': names.get(sid, ''),
                             'start_day': int((x.get('start') or 0) // pdh) + 1,
                             'finish_day': max(int((x.get('start') or 0) // pdh) + 1, int(max((x.get('finish') or 0) - 1e-9, 0) // pdh) + 1),
                             f"start_{pick.get('time_unit', 'h')}": x.get('start'), f"finish_{pick.get('time_unit', 'h')}": x.get('finish'),
                             'cost_lines': [i.get('calc') for i in pick.get('cost_items', []) if i.get('step') == sid]})
            computed['execution_table'] = {
                'plan': pick.get('id'), 'total_cost': pick.get('total_cost'), 'currency': pick.get('currency'),
                'makespan': pick.get('makespan'), 'time_unit': pick.get('time_unit'), 'labor': pick.get('labor'),
                'mechanical_check': pick.get('verdict'), 'rows': rows,
                'note': 'computed by plan_calc.py from the encoded plan; day 1 = plan start; cost_lines = qty x unit price'}
        # a not-feasible verdict needs at least one blocker that is unresolvable inside the window
        if a.profile == 'feasibility' and isinstance(ans.get('verdict'), list):
            for it in ans['verdict']:
                if not isinstance(it, dict):
                    continue
                said = str(it.get('verdict', '')).lower()
                bl = it.get('blocking') or []
                if ('not' in said or 'infeasible' in said):
                    real = [b for b in bl if isinstance(b, dict) and str(b.get('why_unresolvable', '')).strip()]
                    if not real:
                        warns.append(f'verdict {it.get("version")} is not_feasible but no blocking item has "why_unresolvable" '
                                     f'(an edit, purchase, booking or listed substitute is a condition, not a blocker)')
        # reviewed verdicts vs mechanical checks: disagreements must be explained
        vv = ans.get('verdict')
        if isinstance(vv, list):
            mech = {str(P.get('version', '')).lower(): P.get('verdict') for P in led.get('plans', [])}
            mech.update({str(P.get('id', '')).lower(): P.get('verdict') for P in led.get('plans', [])})
            for it in vv:
                if not isinstance(it, dict):
                    continue
                key = str(it.get('version') or it.get('plan') or '').lower()
                m = mech.get(key)
                said = str(it.get('verdict', '')).lower()
                if m == 'infeasible' and 'not' not in said and 'infeasible' not in said and not it.get('ledger_disagreement'):
                    warns.append(f'verdict for {key} is "{said}" but the ledger check says infeasible: fix the model or add '
                                 f'"ledger_disagreement": "<why the mechanical problem is not a blocker>"')
                if m in ('feasible', 'conditional') and ('not' in said or 'infeasible' in said) and not it.get('ledger_disagreement'):
                    warns.append(f'verdict for {key} is "{said}" but the ledger check finds no hard problem: name the blocker in '
                                 f'"ledger_disagreement" or encode it as a constraint')
        # numbers the answer states for plan totals must match the ledger
        totals = {str(P.get('id')): P.get('total_cost') for P in led.get('plans', [])}
        txt = json.dumps(ans, ensure_ascii=False)
        for pid, tot in totals.items():
            if tot is None:
                continue
            for m in re.finditer(re.escape(pid) + r'\b[^0-9]{0,25}?(?:cost|total|费用|成本)[^0-9]{0,12}([0-9][0-9,]*\.?[0-9]*)', txt, re.I):
                v = L.fmt_cell(m.group(1).replace(',', ''))
                try:
                    fv = float(v)
                    if fv < 10 or any(t is not None and abs(fv - t) <= max(1.0, 0.01 * t) for t in totals.values()):
                        continue
                    if abs(fv - tot) > max(1.0, 0.01 * tot):
                        warns.append(f'answer states cost {v} near "{pid}" but ledger total is {tot}: check')
                except ValueError:
                    pass
    elif a.profile in ('generate', 'feasibility', 'optimize', 'compare'):
        warns.append('no ledger.json: run plan_calc.py so cost/time/parameter checks are computed, not estimated')
    pp = os.path.join(a.work, 'profile.json')
    if os.path.exists(pp):
        prof = json.load(open(pp, encoding='utf-8'))
        computed['data_profile'] = {'file': 'data_profile.md', 'runs': prof.get('runs', [])[-8:]}
    elif a.profile == 'interpret':
        warns.append('no profile.json: run data_profile.py so trends/outliers are computed')

    # contract mapping
    result = {'case_id': cid}
    contract_map = ans.get('contract') if isinstance(ans.get('contract'), dict) else {}
    used = {}
    for f in fields:
        if f == 'case_id':
            continue
        if f in ans:
            result[f] = ans[f]
            used[f] = f
            continue
        cm = contract_map.get(f)
        if isinstance(cm, list) and all(isinstance(x, str) and x in ans for x in cm):
            result[f] = {x: ans[x] for x in cm}
            used[f] = cm
            continue
        if isinstance(cm, str) and cm in ans:
            result[f] = ans[cm]
            used[f] = cm
            continue
        if cm not in (None, '', [], {}):
            # a free-text or partly matching mapping: resolve every section name it mentions, keep the note
            txt = ' '.join(cm) if isinstance(cm, list) else str(cm)
            names = [k for k in ans if k not in ('contract',) and not k.startswith('_')
                     and re.search(r'(?<![A-Za-z_])' + re.escape(k) + r'(?![A-Za-z_])', txt)]
            if names:
                result[f] = {x: ans[x] for x in names}
                if not (isinstance(cm, list) and set(cm) == set(names)):
                    result[f]['_mapping_note'] = txt[:300]
                used[f] = names
            else:
                result[f] = cm
                used[f] = 'contract'
                warns.append(f'contract field "{f}" holds only text: map it to section names so the field carries the content')
            continue
        keys = []
        for rx, ks in KEYMAP:
            if re.search(rx, f, re.I):
                keys = [k for k in ks if k in ans]
                if keys:
                    break
        if keys:
            result[f] = ans[keys[0]] if len(keys) == 1 else {k: ans[k] for k in keys}
            used[f] = keys
        else:
            result[f] = {'summary': ans.get('summary'), 'see': 'sections below in this result.json'}
            used[f] = 'summary'
            warns.append(f'contract field "{f}" not mapped to a section: add answer.contract["{f}"] = <section name or text>')
    if not fields:
        warns.append('case has no output_contract: used the task.md output table (plan / basis_and_risks / confirmations)')
        result['experimental_plan'] = {k: ans[k] for k in ('plan', 'hypotheses', 'variables', 'controls', 'steps', 'parameters',
                                                           'resources', 'readouts', 'recommendation', 'choice', 'verdict', 'trends') if k in ans}
        result['basis_and_risks'] = {k: ans[k] for k in ('basis', 'risks', 'anomalies', 'causes') if k in ans}
        result['confirmations'] = ans.get('confirmations')

    mapped = set()
    for f, u in used.items():
        if isinstance(u, list):
            mapped.update(u)
        elif isinstance(u, str) and u not in ('contract',):
            mapped.add(u)
    for k, v in ans.items():
        if k in result or k == 'contract' or k.startswith('_'):
            continue
        if k in mapped and k not in ('summary', 'status'):
            continue  # already inside a contract field: no duplicate copy
        result[k] = v
    if computed.get('execution_table'):
        result['execution_table'] = computed.pop('execution_table')
    result['section_index'] = {f: u for f, u in used.items()}
    if computed:
        result['computed'] = computed
    st = ans.get('status') if isinstance(ans.get('status'), dict) else {'state': str(ans.get('status', 'partial'))}
    if errors:
        st = {**st, 'state': 'partial', 'finalizer_errors': errors[:10]}
    result['status'] = st
    result['sources'] = ans.get('sources') or [f['file'] for f in prep.get('files', [])]
    result['verification'] = {
        'items_with_evidence_fields': n_items, 'items_with_source': n_src, 'quotes_checked': n_quotes, 'quotes_verbatim': n_qok,
        'warnings': warns[:25], 'errors': errors[:10], 'contract_mapping': used,
        'checked_by': 'exp_finalize.py (deterministic: sources resolve to input files, quotes verbatim in extracts, '
                      'stated plan totals vs ledger, required sections present)'}
    result['run_record'] = {'finalized_utc': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                            'answer_files': [os.path.basename(f) for f in files], 'profile': a.profile,
                            'tools': 'exp_prepare.py, plan_calc.py / data_profile.py, exp_finalize.py (stdlib Python)'}
    s = json.dumps(result, ensure_ascii=False, indent=1)
    if len(s) > 95000 and 'computed' in result:
        for k in ('grid_search',):
            if result['computed'].get('plan_ledger', {}).get(k):
                result['computed']['plan_ledger'][k] = {'see': 'plan_ledger.md'}
        if 'data_profile' in result['computed']:
            result['computed']['data_profile'] = {'see': 'data_profile.md'}
        s = json.dumps(result, ensure_ascii=False, indent=1)
    os.makedirs(a.out, exist_ok=True)
    open(os.path.join(a.out, 'result.json'), 'w', encoding='utf-8').write(s)

    # report.md
    md = [f'# Result for case {cid}', '']

    def render(v, depth=0):
        lines = []
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            cols = []
            for x in v:
                for k in x:
                    if k not in cols:
                        cols.append(k)
            cols = cols[:9]
            lines.append('| ' + ' | '.join(cols) + ' |')
            lines.append('|' + '---|' * len(cols))
            for x in v:
                lines.append('| ' + ' | '.join(
                    (json.dumps(x.get(c), ensure_ascii=False) if isinstance(x.get(c), (dict, list)) else str(x.get(c, ''))).replace('|', '/').replace('\n', ' ')[:400]
                    for c in cols) + ' |')
        elif isinstance(v, list):
            lines += [f'- {json.dumps(x, ensure_ascii=False) if isinstance(x, (dict, list)) else x}' for x in v]
        elif isinstance(v, dict):
            for k, x in v.items():
                if isinstance(x, (dict, list)):
                    lines.append(f'**{k}**')
                    lines += render(x, depth + 1)
                else:
                    lines.append(f'- **{k}**: {x}')
        else:
            lines.append(str(v))
        return lines
    order = ['summary', 'status'] + [k for k in result if k not in ('summary', 'status', 'case_id', 'computed', 'verification', 'run_record')]
    for k in order:
        if k in result:
            md += [f'## {k}', ''] + render(result[k]) + ['']
    md += ['## verification', ''] + render(result['verification'])
    rp = os.path.join(a.out, 'report.md')
    open(rp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')
    if shutil.which('pandoc'):
        try:
            subprocess.run(['pandoc', rp, '-s', '--metadata', f'title=Result {cid}', '-o', os.path.join(a.out, 'report.html')],
                           capture_output=True, timeout=40)
        except Exception:
            pass

    if a.render:
        html = os.path.join(a.out, 'report.html')
        office = shutil.which('soffice') or shutil.which('libreoffice')
        try:
            if office and os.path.exists(html):
                subprocess.run([office, '--headless', '--convert-to', 'pdf', '--outdir', a.out, html], capture_output=True, timeout=50)
            pdfp = os.path.join(a.out, 'report.pdf')
            if os.path.exists(pdfp) and shutil.which('pdftoppm'):
                subprocess.run(['pdftoppm', '-r', '60', '-png', '-f', '1', '-l', '1', pdfp, os.path.join(a.out, 'report_p1')], capture_output=True, timeout=30)
            print('render:', 'report.pdf' if os.path.exists(pdfp) else 'no PDF (LibreOffice absent or failed); report.md/html remain the previews')
        except Exception as e:
            print('render failed:', str(e)[:120])
    print(f'result.json written ({len(s)} chars): case_id {cid}; contract fields {len(fields)} -> {json.dumps(used, ensure_ascii=False)[:600]}')
    print(f'evidence items {n_items}, with source {n_src}; quotes verbatim {n_qok}/{n_quotes}')
    for e in errors:
        print('ERROR', e)
    for w in warns[:25]:
        print('WARN', w)
    if len(warns) > 25:
        print(f'... {len(warns) - 25} more warnings')
    if not errors and not warns:
        print('OK no defects found')


if __name__ == '__main__':
    main()
