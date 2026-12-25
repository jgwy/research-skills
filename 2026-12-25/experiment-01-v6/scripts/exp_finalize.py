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
    'interpret': ['data_overview', 'trends', 'anomalies', 'causes', 'verification_steps', 'next_experiments'],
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
    (r'time|schedule|estimate|cost|budget|price|arithmetic|ledger|时间|成本', ['schedule', 'time_estimate', 'time_cost', 'sample_check', 'tradeoffs']),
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
    (r'plan|protocol|design|方案|procedure|step', ['plan', 'hypotheses', 'variables', 'controls', 'steps', 'schedule', 'parameters', 'resources', 'readouts', 'statistics_power', 'time_cost']),
    (r'stat|power|sample_size|功效|样本量', ['statistics_power', 'hypotheses']),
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
                def _qnorm(s):
                    t = L.norm_ws(s)
                    for a_ch, b_ch in (('，', ','), ('。', '.'), ('；', ';'), ('：', ':'), ('（', '('), ('）', ')'),
                                       ('“', '"'), ('”', '"'), ('‘', "'"), ('’', "'"), ('–', '-'), ('—', '-')):
                        t = t.replace(a_ch, b_ch)
                    return re.sub(r'\s+', ' ', t).strip(' .;:"\'')
                nq = _qnorm(q)
                if nq.lower() == 'silent':
                    n_qok += 1
                else:
                    parts = [p.strip() for p in nq.split('...') if p.strip()]
                    pool = [_qnorm(t) for n, t in extracts.items() if n in srcs] or [_qnorm(t) for t in extracts.values()]
                    pool.append(_qnorm(case_txt))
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
            'plan_diff': led.get('plan_diff') or [],
            'bill_parity_warnings': led.get('bill_parity_warnings') or [],
            'plans': [{**{k: P.get(k) for k in ('id', 'version', 'label', 'total_cost', 'stated_cost', 'currency',
                                                'cost_basis', 'unpriced_resources', 'makespan', 'time_unit',
                                                'labor', 'critical_path', 'failure_chain_summary',
                                                'problems', 'conditions', 'relaxations', 'joint_booking', 'makespan_basis')},
                       'mechanical_check': P.get('verdict')} for P in led.get('plans', [])],
            'note_on_mechanical_check': 'mechanical check of each plan as encoded (prices, capacities, domains, constraints); '
                                        'the reviewed verdict with its reasons is in the answer sections',
            'comparison': ({k: led['comparison'].get(k) for k in ('scores', 'ranking', 'winner', 'winner_margin', 'robust', 'note')}
                           if led.get('comparison') else None),
            'grid_search': ({k: led['grid_search'].get(k) for k in ('parameters', 'grid_points', 'feasible_points', 'objective',
                                                                    'response_basis', 'top', 'best_within_budget', 'pareto', 'initial_design')}
                            if led.get('grid_search') else None)}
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
            result[f] = cm
            used[f] = 'contract'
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
    def auxiliary_key(name):
        candidate = name
        while candidate in result:
            candidate = 'kit_' + candidate
        return candidate
    result[auxiliary_key('section_index')] = {f: u for f, u in used.items()}
    computed_key = auxiliary_key('computed')
    if computed:
        result[computed_key] = computed
    st = ans.get('status') if isinstance(ans.get('status'), dict) else {'state': str(ans.get('status', 'partial'))}
    if errors:
        st = {**st, 'state': 'partial', 'finalizer_errors': errors[:10]}
    result['status'] = st
    result['sources'] = ans.get('sources') or [f['file'] for f in prep.get('files', [])]
    # six-dimension scientific rigor audit (deterministic structural checks for generate profile)
    six_dim_audit = {}
    if a.profile == 'generate':
        hyps = ans.get('hypotheses') if isinstance(ans.get('hypotheses'), list) else []
        vars_ = ans.get('variables') if isinstance(ans.get('variables'), list) else []
        ctrls = ans.get('controls') if isinstance(ans.get('controls'), list) else []
        params_ = ans.get('parameters') if isinstance(ans.get('parameters'), list) else []
        ress = ans.get('resources') if isinstance(ans.get('resources'), list) else []
        steps_ = ans.get('steps') if isinstance(ans.get('steps'), list) else []
        risks_ = ans.get('risks') if isinstance(ans.get('risks'), list) else []
        confs_ = ans.get('confirmations') if isinstance(ans.get('confirmations'), list) else []
        roles = {str(x.get('role', '')).lower() for x in vars_ if isinstance(x, dict)}
        ctrl_types = {str(x.get('type', '')).lower() for x in ctrls if isinstance(x, dict) and x.get('type')}
        ctrl_rules = sum(1 for x in ctrls if isinstance(x, dict) and str(x.get('what_it_rules_out', '')).strip())
        param_oor = sum(1 for x in params_ if isinstance(x, dict) and str(x.get('out_of_range_action', '')).strip())
        risk_complete = sum(1 for x in risks_ if isinstance(x, dict)
                            and all(str(x.get(k, '')).strip() for k in ('failure_mode', 'detection_criterion', 'stop_loss', 'fallback')))
        conf_complete = sum(1 for x in confs_ if isinstance(x, dict) and ('blocking' in x) and str(x.get('owner_role', '')).strip())
        six_dim_audit = {
            'hypotheses_count': len(hyps),
            'hypotheses_with_null_and_test': sum(1 for x in hyps if isinstance(x, dict) and x.get('null') and x.get('test')),
            'variables_roles_present': sorted(roles),
            'controls_count': len(ctrls),
            'controls_distinct_types': sorted(ctrl_types),
            'controls_with_rules_out': ctrl_rules,
            'steps_count': len(steps_),
            'parameters_with_out_of_range_action': f'{param_oor}/{len(params_)}',
            'resources_count': len(ress),
            'schedule_days': len(ans.get('schedule') or []) if isinstance(ans.get('schedule'), list) else 0,
            'risks_with_detection_stoploss_fallback': f'{risk_complete}/{len(risks_)}',
            'confirmations_with_owner_and_blocking': f'{conf_complete}/{len(confs_)}',
            'has_statistics_power': bool(ans.get('statistics_power')),
        }
        if len(ctrls) < 2 or len(ctrl_types) < 2:
            warns.append('six_dim: fewer than 2 distinct control types — check if positive/negative/vehicle/process/dose controls are needed')
        if ctrl_rules < len(ctrls):
            warns.append('six_dim: some control items lack "what_it_rules_out"')
        if not any('confound' in r or 'controlled' in r for r in roles):
            warns.append('six_dim: variables list names no confounder/controlled variable')
        if params_ and param_oor < len(params_):
            warns.append('six_dim: some parameter items lack "out_of_range_action"')
        if risks_ and risk_complete < len(risks_):
            warns.append('six_dim: some risk items lack detection_criterion, stop_loss, or fallback')
        if confs_ and conf_complete < len(confs_):
            warns.append('six_dim: some confirmation items lack owner_role or blocking boolean')

    verification_key=auxiliary_key('verification')
    fc_checked = bool(computed.get('plan_ledger', {}).get('plans') and all(P.get('failure_chain_summary') for P in computed['plan_ledger']['plans']))
    result[verification_key] = {
        'items_with_evidence_fields': n_items, 'items_with_source': n_src, 'quotes_checked': n_quotes, 'quotes_verbatim': n_qok,
        'failure_chain_checked': fc_checked,
        'six_dimension_audit': six_dim_audit if six_dim_audit else None,
        'warnings': warns[:25], 'errors': errors[:10], 'contract_mapping': used,
        'checked_by': 'exp_finalize.py v6 (deterministic: sources resolve to input files, quotes verbatim in extracts, '
                      'stated plan totals vs ledger, failure-chain summary, six-dimension rigor audit, required sections present)'}
    result[auxiliary_key('run_record')] = {'finalized_utc': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                            'answer_files': [os.path.basename(f) for f in files], 'profile': a.profile,
                            'tools': 'exp_prepare.py, plan_calc.py / data_profile.py, exp_finalize.py (stdlib Python)'}
    s = json.dumps(result, ensure_ascii=False, indent=1)
    if len(s) > 90000 and computed_key in result:
        for k in ('grid_search',):
            if result[computed_key].get('plan_ledger', {}).get(k):
                result[computed_key]['plan_ledger'][k] = {'see': 'plan_ledger.md'}
        if 'data_profile' in result[computed_key]:
            result[computed_key]['data_profile'] = {'see': 'data_profile.md'}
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
    order = ['summary', 'status'] + [k for k in result if k not in ('summary', 'status', 'case_id', computed_key, verification_key, 'run_record')]
    for k in order:
        if k in result:
            md += [f'## {k}', ''] + render(result[k]) + ['']
    md += ['## Source and calculation checks', ''] + render(result[verification_key])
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
