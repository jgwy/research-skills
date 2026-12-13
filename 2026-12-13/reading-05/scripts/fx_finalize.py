#!/usr/bin/env python3
"""Merge the automatic formula inventory with the agent's interpretation and the numeric checks, verify every
quote / source id / number, compile the LaTeX, compute an honest status and write the deliverables.

usage: fx_finalize.py [--work /app/work] [--out /app/output] [--draft] [--status partial|insufficient_evidence]
reads  work/formulas.json, work/paragraphs.json, work/interp*.json (optional), work/calc_results.json (optional)
writes out/result.json, out/report.md, out/variables.csv, out/evidence_map.csv, out/checks.json,
       out/formulas.tex (+ formulas.pdf, formulas_preview.png when a TeX engine / pdftoppm exists)
"""
import argparse
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxlib as fx  # noqa: E402
from fx_table import TableEvidence

VERSION = 'formula-reader 2.1.0'
BASES = ('original_definition', 'context_inference', 'common_knowledge', 'undefined')
STATUSES = ('answered', 'partial', 'insufficient_evidence', 'input_error')


def nrm(s):
    s = unicodedata.normalize('NFKC', str(s or ''))
    s = s.replace('\u2019', "'").replace('\u2018', "'").replace('\u201c', '"').replace('\u201d', '"')
    s = s.replace('\u2212', '-').replace('\u2013', '-').replace('\u2014', '-').replace('\u00a0', ' ')
    return re.sub(r'\s+', ' ', s).strip()


def nrm_loose(s):
    return re.sub(r'[\s,;:.()\[\]"\']+', '', nrm(s)).lower()


class Sources:
    def __init__(self, paras, forms, calcs, files):
        self.text = {}
        for p in paras:
            self.text[p['id']] = p['text']
        self.formula_ids = {}
        for r in forms:
            t = r['latex'] + ' ' + r.get('xml_context', '')
            self.text[r['fid']] = t
            self.formula_ids[r['fid']] = r['fid']
            for i in r['source_ids']:
                self.text.setdefault(i, t)
                self.formula_ids[i] = r['fid']
            if r.get('label'):
                self.formula_ids[r['label']] = r['fid']
        for c in calcs:
            self.text[c['id']] = json.dumps(c, ensure_ascii=False)
        for f in files:
            self.text.setdefault(f, '')
        self.paras = paras

    def has(self, sid):
        return any(self.split(sid))

    def split(self, sid):
        ids = [x.strip() for x in re.split(r'[;,]\s*|\s+and\s+', str(sid or '')) if x.strip()]
        return [i in self.text for i in ids] if ids else [False]

    def ids(self, sid):
        return [x.strip() for x in re.split(r'[;,]\s*|\s+and\s+', str(sid or '')) if x.strip()]

    def find_quote(self, sid, quote):
        """-> (ok, corrected_source_id). Tolerant to whitespace, quotes, dashes and '...' ellipsis splits."""
        q = nrm(quote)
        if not q:
            return False, sid
        pieces = [p.strip() for p in re.split(r'\.\.\.|…', q) if len(p.strip()) >= 3]
        if not pieces:
            return False, sid

        def inside(t):
            tn = nrm(t)
            tl = nrm_loose(t)
            return all(p in tn or nrm_loose(p) in tl for p in pieces)
        for i in self.ids(sid):
            if i in self.text and inside(self.text[i]):
                return True, sid
        for p in self.paras:
            if inside(p['text']):
                return True, p['id']
        return False, sid


NUM_RE = re.compile(r'(?<![A-Za-z_])[-−]?\d+(?:[.,]\d+)*(?:\s*[×x]\s*10\^?[-−]?\d+|[eE][-+]?\d+)?')


def numbers_in(s):
    out = []
    for m in NUM_RE.finditer(str(s or '')):
        v = m.group(0).replace('−', '-').replace(',', '')
        try:
            float(re.sub(r'\s*[×x].*|[eE].*', '', v))
        except ValueError:
            continue
        out.append(v)
    return out


def num_traceable(n, pool):
    core = n.lstrip('-')
    core = re.sub(r'\s*[×x]\s*10\^?', 'e', core)
    if core in pool:
        return True
    try:
        v = float(core)
    except ValueError:
        return True
    if v in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 100):
        return True  # counts, step numbers, equation numbers
    for p in pool_nums(pool):
        if p and abs(v - p) <= max(1e-9, 0.006 * abs(p)):
            return True
    return False


_pool_cache = {}


def pool_nums(pool):
    k = id(pool)
    if k not in _pool_cache:
        vals = []
        for m in NUM_RE.finditer(pool):
            s = m.group(0).replace('−', '-').replace(',', '')
            s = re.sub(r'\s*[×x]\s*10\^?', 'e', s)
            try:
                vals.append(abs(float(s)))
            except ValueError:
                pass
        _pool_cache[k] = vals
    return _pool_cache[k]


def symkey(s):
    s = str(s or '').strip().strip('$')
    for ch, tex in fx.GREEK.items():
        s = s.replace(ch, tex)
    s = re.sub(r'\\(mathrm|mathit|text|operatorname|boldsymbol|mathbf)\{([^{}]*)\}', r'\2', s)
    s = re.sub(r'[{}\s\\]', '', s)
    s = s.replace('varepsilon', 'epsilon').replace('varphi', 'phi')
    return s


KNOWN_KEYS = {'summary', 'status', 'text_formulas', 'task_answers', 'claims', 'uncertainties', 'extra_fields', 'formulas'}
ALIASES = {'claims': {'claim': 'statement', 'text': 'statement', 'finding': 'statement', 'content': 'statement',
                      'quote': 'evidence', 'source': 'source_id', 'pid': 'source_id', 'type': 'kind'},
           'task_answers': {'q': 'question', 'a': 'answer', 'evidence': 'quote', 'source': 'source_id'},
           'uncertainties': {'description': 'detail', 'reason': 'detail', 'issue': 'item', 'kind': 'type', 'what': 'item'}}
LATEX_CMDS = ('frac|dfrac|tfrac|sqrt|sum|prod|int|partial|nabla|infty|times|cdot|cdots|ldots|left|right|mathrm|mathbf|'
              'mathit|mathcal|text|operatorname|bar|hat|tilde|vec|dot|ddot|overline|underline|alpha|beta|gamma|delta|'
              'epsilon|varepsilon|zeta|eta|theta|vartheta|iota|kappa|lambda|mu|nu|xi|pi|rho|sigma|tau|upsilon|phi|'
              'varphi|chi|psi|omega|Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Phi|Psi|Omega|leq|geq|neq|approx|propto|sim|'
              'equiv|exp|ln|log|sin|cos|tan|min|max|lim|to|rightarrow|leftarrow|Rightarrow|pm|mp|circ|prime|quad|qquad|'
              'begin|end|over|underset|overset|binom|genfrac|boxed|ell|hbar|in|notin|subset|cup|cap|langle|rangle|Big|big')


def load_lenient(p):
    """json.load, repairing LaTeX inside strings: '\\frac' written with one backslash is silently read as a form
    feed + 'rac' and '\\sigma' is an invalid escape. Returns (obj, note) or (None, error)."""
    raw = open(p, encoding='utf-8').read()
    fixed = re.sub(r'(?<!\\)((?:\\\\)*)\\(?=(?:%s)(?![A-Za-z]))' % LATEX_CMDS, lambda m: m.group(1) + '\\\\', raw)
    try:
        obj = json.loads(fixed)
        return obj, ('repaired single backslashes before LaTeX commands' if fixed != raw else '')
    except ValueError:
        pass
    fixed2 = re.sub(r'(?<!\\)((?:\\\\)*)\\(?!["\\/bfnrtu])', lambda m: m.group(1) + '\\\\', fixed)
    try:
        return json.loads(fixed2), 'repaired invalid backslash escapes'
    except ValueError as ex:
        return None, str(ex)


def alias(x, kind):
    if not isinstance(x, dict):
        return {'statement': str(x)} if kind == 'claims' else ({'item': str(x), 'detail': str(x)} if kind == 'uncertainties' else {'answer': str(x)})
    y = dict(x)
    for a, b in ALIASES.get(kind, {}).items():
        if a in y and b not in y:
            y[b] = y.pop(a)
    return y


def load_interps(work):
    merged = {'summary': '', 'task_answers': [], 'formulas': {}, 'claims': [], 'uncertainties': [], 'extra_fields': {},
              'status': '', 'files': []}
    for p in sorted(glob.glob(os.path.join(work, 'interp*.json'))):
        if p.endswith('interp.template.json'):
            continue
        d, err = load_lenient(p)
        if d is None:
            merged.setdefault('errors', []).append('%s is not valid JSON (%s); write LaTeX backslashes as \\\\ inside JSON strings' % (os.path.basename(p), err))
            continue
        if err:
            merged.setdefault('repairs', []).append('%s: %s' % (os.path.basename(p), err))
        if not isinstance(d, dict):
            merged.setdefault('errors', []).append('%s: top level must be an object' % os.path.basename(p))
            continue
        merged['files'].append(os.path.basename(p))
        for k, v in d.items():
            if k not in KNOWN_KEYS and not k.startswith('_') and v not in (None, '', [], {}):
                merged.setdefault('agent_notes', {}).setdefault(k, [])
                merged['agent_notes'][k].append(v)
        for k in ('claims', 'task_answers', 'uncertainties'):
            if isinstance(d.get(k), list):
                d[k] = [alias(x, k) for x in d[k]]
        if d.get('summary') and not str(d['summary']).startswith('<'):
            merged['summary'] = d['summary']
        if d.get('status'):
            merged['status'] = d['status']
        merged.setdefault('text_formulas', [])
        merged['text_formulas'] += [x for x in d.get('text_formulas', []) or [] if isinstance(x, dict) and not str(x.get('quote', '<')).startswith('<')]
        for k in ('task_answers', 'claims', 'uncertainties'):
            merged[k] += [x for x in d.get(k, []) or [] if isinstance(x, dict) and not str(next(iter(x.values()), '')).startswith('<')]
        merged['extra_fields'].update(d.get('extra_fields', {}) or {})
        for f in d.get('formulas', []) or []:
            if not isinstance(f, dict) or not f.get('fid'):
                continue
            cur = merged['formulas'].setdefault(f['fid'], {'variables': [], 'derivation': [], 'assumptions_and_limits': [],
                                                           'numeric_check_ids': []})
            f = dict(f)
            f['variables'] = norm_vars(f.get('variables'))
            if isinstance(f.get('assumptions_and_limits'), str):
                f['assumptions_and_limits'] = [f['assumptions_and_limits']]
            for k, v in f.items():
                if k in ('variables', 'derivation', 'assumptions_and_limits', 'numeric_check_ids') and isinstance(v, list):
                    cur[k] += v
                elif v not in ('', None):
                    cur[k] = v
    return merged


VAR_FIELDS = ('definition', 'unit', 'value_or_range', 'basis', 'source_id', 'quote')


def norm_vars(v):
    """Accept rows as dicts, as {symbol: 'definition | unit | value_or_range | basis | source_id | quote'} or as
    'symbol | definition | unit | value_or_range | basis | source_id | quote' strings."""
    out = []
    if isinstance(v, dict):
        v = [dict(symbol=k, **(x if isinstance(x, dict) else dict(zip(VAR_FIELDS, [p.strip() for p in str(x).split('|', 5)]))))
             for k, x in v.items()]
    for x in v or []:
        if isinstance(x, str):
            parts = [p.strip() for p in x.split('|', 6)]
            x = dict(zip(('symbol',) + VAR_FIELDS, parts))
        if isinstance(x, dict) and str(x.get('definition', '')).strip() not in ('', 'definition') and not str(x.get('definition')).startswith('<'):
            out.append(x)
    return out


AUDIT_START_LIMIT = 420  # seconds since prepare; later first passes stop instead of auditing


def blank(v):
    return v in (None, '', [], {}) or (isinstance(v, str) and (v.startswith('<') or not v.strip()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--draft', action='store_true')
    ap.add_argument('--status', default='')
    ap.add_argument('--no-compile', action='store_true')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.out, exist_ok=True)
    fj = fx.load_json(os.path.join(a.work, 'formulas.json'))
    info, forms = fj['info'], fj['formulas']
    paras = fx.load_json(os.path.join(a.work, 'paragraphs.json'))
    calcs = []
    cp = os.path.join(a.work, 'calc_results.json')
    if os.path.exists(cp):
        calcs = fx.load_json(cp).get('results', [])
    it = load_interps(a.work) if not a.draft else load_interps('/nonexistent')
    src = Sources(paras, forms, calcs, info['files'])
    pid_set = {p['id'] for p in paras}
    table_evidence = TableEvidence(a.work, info['files'])
    for c in calcs:  # every input value must be printed in its cited paragraph
        bad = []
        for n, v in (c.get('inputs') or {}).items():
            sid = v.get('source_id', '')
            txt = '\n'.join(src.text.get(x, '') for x in src.ids(sid) if x in pid_set)
            v['source_check'] = table_evidence.check(v,txt)
            v['value_from_source'] = v['source_check']['verified']
            if not v['value_from_source']:
                bad.append(n)
                v['value_from_source'] = False
        if bad and c.get('verdict') in ('consistent', 'approximately_consistent', 'mismatch', 'computed_only'):
            c['verdict'] = c['verdict'] + '_with_unsourced_inputs'
            c['reason'] = (c.get('reason', '') + '; inputs not found in their cited paragraph: %s (assumed values, not data)' % ', '.join(bad)).strip('; ')
    for c in calcs:  # a reported value must come from the material, else the check only proves self-consistency
        e = c.get('expected')
        if not e or e.get('value') in (None, ''):
            continue
        ptxt = '\n'.join(src.text.get(x, '') for x in src.ids(e.get('source_id')) if x in pid_set)
        e['source_check'] = table_evidence.check(e, ptxt)
        ok = e['source_check']['verified']
        c['expected_from_source'] = ok
        if not ok and c.get('verdict','').split('_with_unsourced_inputs')[0] in ('consistent', 'approximately_consistent', 'mismatch'):
            c['verdict'] = c['verdict'] + '_vs_unsourced_value'
            c['reason'] = ('expected value %s is not found in cited source %s: this only checks self-consistency, '
                           'not a reported result' % (e.get('value'), e.get('source_id') or '(none)'))
    pool_all = '\n'.join(p['text'] for p in paras) + '\n' + '\n'.join(r['latex'] for r in forms) + '\n' + json.dumps(calcs)
    fails, notes, changes = [], [], []
    uncert = []

    # ---------------- formulas
    out_forms = []
    for r in forms:
        ag = it['formulas'].get(r['fid'], {})
        loc = []
        if r['paragraph_id']:
            loc.append('material paragraph %s' % r['paragraph_id'])
        loc.append('%s %s' % (', '.join(r['files']), ' '.join(('id=' + i) for i in r['source_ids'][:3])))
        if r['label']:
            loc.append('equation label %s' % r['label'])
        latex = r['latex']
        latex_note = ''
        if not blank(ag.get('latex')) and nrm(ag['latex']) != nrm(r['latex']):
            latex = ag['latex'].strip().strip('$')
            latex_note = ag.get('latex_note', '') or 'agent correction without stated reason'
            changes.append('%s: LaTeX changed from MathML-derived form (%s)' % (r['fid'], latex_note))
        bal = fx.latex_balance(latex)
        # variables
        vars_out, seen = [], set()
        agent_vars = {symkey(v.get('symbol')): v for v in ag.get('variables', []) if isinstance(v, dict) and not blank(v.get('symbol'))}
        for s in r['symbols'] if r.get('type') != 'reaction' else []:
            k = symkey(s['latex'])
            seen.add(k)
            v = agent_vars.get(k)
            if v and not blank(v.get('definition')):
                vars_out.append(var_entry(v, s['latex'], 'agent', src, fails, r['fid']))
            else:
                c = next((x for x in (s.get('candidates') or []) if auto_ok(x)), None)
                if c:
                    vars_out.append(var_entry({'symbol': s['latex'], 'definition': c['definition'], 'unit': c['unit_hint'] or '',
                                               'value_or_range': c['value_hint'] or '', 'source_id': c['pid'], 'quote': c['quote'],
                                               'basis': 'original_definition' if c['pattern'] in ('where/is', 'noun (sym)', 'noun is sym', 'where sym the noun') else 'context_inference'},
                                              s['latex'], 'auto-regex (not reviewed)', src, fails, r['fid']))
                else:
                    vars_out.append({'symbol': s['latex'], 'definition': 'not defined in the supplied material', 'unit': 'not stated',
                                     'value_or_range': '', 'source_id': '', 'quote': '', 'basis': 'undefined',
                                     'filled_by': 'auto (no definition found)', 'quote_verified': False})
                    if (s.get('candidates') or []):
                        vars_out[-1]['note'] = 'unreviewed text candidate (not accepted automatically): "%s" [%s]' % (
                            s['candidates'][0]['quote'][:120], s['candidates'][0]['pid'])
        for k, v in agent_vars.items():
            if k not in seen:
                vars_out.append(var_entry(v, v.get('symbol'), 'agent', src, fails, r['fid']))
        # derivation
        steps = []
        for st in ag.get('derivation', []):
            if not isinstance(st, dict) or blank(st.get('statement')):
                continue
            st = dict(st)
            if not blank(st.get('quote')):
                ok, sid = src.find_quote(st.get('source_id'), st['quote'])
                st['quote_verified'] = ok
                if ok and sid != st.get('source_id'):
                    st['source_id'] = sid
                if not ok:
                    fails.append('%s derivation step %s: quote not found in %s' % (r['fid'], st.get('step'), st.get('source_id')))
            bad = [d for d in st.get('depends_on', []) or [] if d not in src.formula_ids and d not in src.text]
            if bad:
                fails.append('%s step %s depends_on unknown ids %s' % (r['fid'], st.get('step'), bad))
            steps.append(st)
        checks = [c for c in calcs if c.get('formula') == r['fid'] or c.get('id') in (ag.get('numeric_check_ids') or [])]
        warnings = list(r['latex_warnings']) + bal + r['adjacency'] + r['python'].get('problems', [])
        out_forms.append({
            'fid': r['fid'], 'label': r['label'], 'kind': r['kind'], 'type': r.get('type', ''), 'source_ids': r['source_ids'],
            'files': r['files'], 'paragraph_id': r['paragraph_id'], 'section': r['section'], 'location': '; '.join(loc),
            'latex': latex, 'latex_from_mathml': r['latex'], 'latex_note': latex_note,
            'structure': r['structure'], 'python_form': r['python'].get('expr', ''),
            'meaning': ag.get('meaning', '') if not blank(ag.get('meaning')) else '',
            'variables': vars_out, 'derivation': steps,
            'assumptions_and_limits': [x for x in ag.get('assumptions_and_limits', []) if not blank(x)],
            'numeric_checks': [{k: c.get(k) for k in ('id', 'verdict', 'computed', 'computed_unit', 'expected', 'relative_difference', 'reason', 'expression', 'inputs') if k in c} for c in checks],
            'warnings': warnings,
            'reviewed_by_agent': bool(ag),
        })

    best = {}
    for f in out_forms:  # one symbol, one meaning: reuse a definition given at another formula
        for v in f['variables']:
            k = symkey(v['symbol'])
            if v['basis'] != 'undefined' and (k not in best or best[k][1].get('filled_by') != 'agent'):
                best[k] = (f['fid'], v)
    for f in out_forms:
        for i, v in enumerate(f['variables']):
            k = symkey(v['symbol'])
            if v['basis'] == 'undefined' and k in best:
                fid0, v0 = best[k]
                nv = dict(v0)
                nv['symbol'] = v['symbol']
                nv['note'] = ('same symbol as in %s; definition carried over' % fid0 + ('; ' + v0['note'] if v0.get('note') else ''))
                nv['filled_by'] = 'carried over from %s' % fid0
                f['variables'][i] = nv
    for f in out_forms:
        und = [v['symbol'] for v in f['variables'] if v['basis'] == 'undefined']
        if und and f['kind'] == 'display':
            uncert.append({'item': '%s %s: symbols without a definition in the material' % (f['fid'], f['label']),
                           'type': 'not_reported', 'detail': ', '.join(und), 'source_id': f['fid']})
    # ---------------- claims
    claims, unverified = [], []
    auto_claims = []
    for f in out_forms:
        if f['kind'] != 'display' and len(out_forms) > 12:
            continue
        auto_claims.append({'kind': 'formula_structure', 'statement': 'Equation %s %s reads $%s$ (converted from the publisher MathML).' % (
            f['fid'], f['label'], f['latex_from_mathml']), 'evidence': 'MathML node %s' % (f['source_ids'][0] if f['source_ids'] else f['fid']),
            'source_id': f['fid'], 'location': f['location'], 'basis': 'original_definition', 'origin': 'auto'})
    for c in calcs:
        if c.get('verdict'):
            st = '%s check %s%s: %s' % ('Dimension' if c.get('kind') == 'dimension_check' else 'Numeric', c['id'],
                                        (' on ' + c['formula']) if c.get('formula') else (' (%s)' % c['purpose'][:80] if c.get('purpose') else ''),
                                        c['verdict'])
            if 'computed' in c:
                st += '; computed %s %s' % (c['computed'], c.get('computed_unit', ''))
            if c.get('expected'):
                st += (' vs reported %s' if c.get('expected_from_source') else ' vs proposed %s (unverified)') % c['expected'].get('value')
            if c.get('reason'):
                st += ' (%s)' % c['reason']
            auto_claims.append({'kind': 'numeric_check' if c.get('kind') != 'dimension_check' else 'consistency', 'statement': st,
                                'evidence': 'fx_calc result %s; inputs from %s' % (c['id'], ', '.join(sorted({v.get('source_id', '') for v in (c.get('inputs') or {}).values() if v.get('source_id')})) or 'agent-supplied values'),
                                'source_id': c['id'], 'location': 'calc/calc_results.json#%s; inputs from %s' % (c['id'], ', '.join(sorted({v.get('source_id', '') for v in (c.get('inputs') or {}).values() if v.get('source_id')} | ({c['expected'].get('source_id')} if c.get('expected') and c['expected'].get('source_id') else set()))) or 'n/a'), 'basis': 'original_definition' if c.get('inputs') else 'context_inference', 'origin': 'auto'})
            if c.get('role') in ('alternative', 'alternative_baseline', 'sensitivity'):
                continue  # a rejected alternative reading is not a conflict in the source
            if c['verdict'] in ('mismatch', 'unit_mismatch', 'unit_inconsistent', 'no_real_result'):
                uncert.append({'item': 'check %s %s' % (c['id'], c.get('formula') or c.get('purpose', '')[:80]), 'type': 'conflict' if 'mismatch' in c['verdict'] else 'needs_human_review',
                               'detail': c.get('reason', ''), 'source_id': c['id']})
            if 'unsourced' in c['verdict'] or c['verdict'] == 'outside_domain':
                uncert.append({'item':'check '+str(c['id']), 'type':'needs_human_review',
                               'source_id':c['id'], 'detail':c.get('reason','')})
            if c['verdict'] == 'not_computable':
                uncert.append({'item': 'check %s %s not computable' % (c['id'], c.get('formula') or c.get('purpose', '')[:80]), 'type': 'not_reported',
                               'detail': c.get('reason', ''), 'source_id': c.get('formula', '')})
    for i, c in enumerate(it['claims']):
        c = dict(c)
        c['origin'] = 'agent'
        why = []
        if blank(c.get('statement')):
            fails.append('claim %d ignored: no "statement" field (keys: %s)' % (i + 1, ', '.join(list(c.keys())[:6])))
            continue
        if c.get('basis') not in BASES:
            why.append('basis must be one of %s' % '|'.join(BASES))
        ev = c.get('evidence', '')
        sid = c.get('source_id', '')
        if not src.has(sid):
            ok, sid2 = src.find_quote('', ev)
            if ok:
                c['source_id'] = sid2
                changes.append('claim %d: source_id corrected to %s' % (i + 1, sid2))
            else:
                why.append('source_id %r unknown' % sid)
        elif not blank(ev) and not any(x in src.text for x in src.ids(ev)) and not re.match(r'(fx_calc|calc|MathML)', str(ev)):
            ok, sid2 = src.find_quote(sid, ev)
            if not ok:
                why.append('evidence is not a verbatim quote of %s' % sid)
            elif sid2 != sid:
                c['source_id'] = sid2
                changes.append('claim %d: source_id corrected to %s' % (i + 1, sid2))
        pool = str(ev) + ' ' + '\n'.join(src.text.get(x, '') for x in src.ids(c.get('source_id'))) + ' ' + json.dumps(calcs)
        badn = [n for n in numbers_in(c['statement']) if not num_traceable(n, pool) and not num_traceable(n, pool_all)]
        if badn:
            why.append('numbers not traceable to the cited source or checks: %s' % ', '.join(badn[:5]))
        if why:
            c['verification'] = '; '.join(why)
            unverified.append(c)
            fails.append('claim %d (%s): %s' % (i + 1, str(c['statement'])[:60], c['verification']))
        else:
            c['verification'] = 'verified'
            claims.append(c)
    lean = bool(it['files'])  # with an agent interpretation, result.json carries only the agent's verified items
    claims = claims if lean else auto_claims + claims
    for i, c in enumerate(claims, 1):
        c['claim_id'] = 'C%02d' % i

    # task answers
    answers = []
    for t in it['task_answers']:
        if blank(t.get('answer')):
            continue
        t = dict(t)
        if not blank(t.get('quote')):
            ok, sid = src.find_quote(t.get('source_id'), t['quote'])
            t['quote_verified'] = ok
            if ok:
                t['source_id'] = sid
            else:
                fails.append('task answer "%s": quote not verbatim' % str(t.get('question'))[:50])
        answers.append(t)

    # uncertainties
    if lean:
        uncert = []
    for u in it['uncertainties']:
        if not blank(u.get('item')) or not blank(u.get('detail')):
            uncert.append(u)
    for f in ([] if lean else out_forms):
        if f['kind'] == 'display' and any('adjacent identifiers' in w for w in f['warnings']):
            uncert.append({'item': '%s symbol grouping' % f['fid'], 'type': 'needs_human_review',
                           'detail': 'MathML splits adjacent letters; whether they form one symbol is judged from the text (see variables)',
                           'source_id': f['fid']})
    if not forms and not lean:
        uncert.append({'item': 'formula representation', 'type': 'input_limit',
                       'detail': 'the supplied material contains no MathML/TeX formula; formulas exist at most as flattened text, '
                                 'so structure (sub/superscripts, fraction bars) cannot be verified and nothing was reconstructed',
                       'source_id': ''})
    for p in ([] if lean else info.get('problems', [])):
        uncert.append({'item': 'input', 'type': 'input_limit', 'detail': p, 'source_id': ''})
    # de-duplicate: the same (type, item) written in two interp files is one uncertainty; keep the longer detail
    def _nk(x):
        return re.sub(r'[\s\W_]+', '', str(x or '')).lower()
    seen_u, uu = {}, []
    for u in uncert:
        k = (_nk(u.get('type')), _nk(u.get('item'))) if not blank(u.get('item')) else ('', _nk(u.get('detail')))
        if k in seen_u:
            prev = uu[seen_u[k]]
            if len(str(u.get('detail', ''))) > len(str(prev.get('detail', ''))):
                uu[seen_u[k]] = u
            changes.append('duplicate uncertainty merged: %s' % str(u.get('item'))[:60])
            continue
        seen_u[k] = len(uu)
        uu.append(u)
    uncert = uu

    # ---------------- LaTeX document
    compiled = compile_tex(a.out, out_forms, skip=a.draft or a.no_compile)
    for f in out_forms:
        f['latex_compiles'] = compiled['per'].get(f['fid'])

    # ---------------- status
    allowed = [s for s in re.split(r'[|/,\s]+', str(info.get('output_contract', {}).get('status', ''))) if s] or list(STATUSES)
    disp = [f for f in out_forms if f['kind'] == 'display'] or out_forms
    if info.get('n_paragraphs', 0) == 0 and not forms:
        status, why = 'input_error', 'no readable material in /input'
    elif not forms:
        status = 'insufficient_evidence'
        why = 'no formula representation in the material; explicit items answered where possible, no formula reconstructed'
        if it['status'] in ('partial',) or answers:
            status, why = 'partial', 'material has no formula representation; answered the explicitly reported items only'
    else:
        unreviewed = [f['fid'] for f in disp if not f['reviewed_by_agent']]
        if a.draft:
            status, why = 'partial', 'draft from automatic extraction; interpretation pending'
        elif unreviewed:
            status, why = 'partial', 'formulas without reviewed interpretation: %s' % ', '.join(unreviewed[:12])
        else:
            status, why = 'answered', 'every listed formula converted, variables tabulated, derivation/limits stated; open items in uncertainties'
    if status == 'answered' and any('unsourced' in check.get('verdict','') for check in calcs):
        status, why = 'partial', 'At least one numerical substitution lacks a verified source reading.'
    req = (a.status or it['status'] or '').strip()
    if req in STATUSES and STATUSES.index(req) > STATUSES.index(status) and req != 'input_error':
        status, why = req, why + '; lowered on request'
    if status not in allowed and 'partial' in allowed:
        status = 'partial'

    oc = info.get('output_contract', {}) or {}
    text_forms = []
    for i, t in enumerate(it.get('text_formulas', []), 1):
        t = dict(t)
        t.setdefault('id', 'T%02d' % i)
        t['structure_status'] = 'read from flattened text: structure (fraction bars, scripts) not verifiable from the source'
        if not blank(t.get('quote')):
            ok, sid = src.find_quote(t.get('source_id'), t['quote'])
            t['quote_verified'] = ok
            if ok:
                t['source_id'] = sid
            else:
                fails.append('text formula %s: quote not verbatim in %s' % (t['id'], t.get('source_id')))
        if t.get('latex_reading'):
            t['latex_balance'] = fx.latex_balance(t['latex_reading'])
        text_forms.append(t)
    result = {
        'summary': it['summary'] or auto_summary(info, out_forms, calcs),
        'text_formulas': text_forms,
        'task_answers': answers,
        'formulas': out_forms,
        'numeric_checks': calcs,
        'unverified_claims': [] if lean else unverified,
        'deliverables': {'report': 'report.md', 'variables_table': 'variables.csv', 'evidence_map': 'evidence_map.csv',
                         'latex_source': 'formulas.tex', 'latex_pdf': compiled.get('pdf', ''), 'preview_png': compiled.get('png', ''),
                         'formula_cards': 'formulas/<FID>.md', 'checks': 'checks.json'},
        'method': {'tool': VERSION, 'latex': 'deterministic MathML->LaTeX conversion (fxlib.py), agent overrides recorded in latex_note',
                   'variables': 'regex definition finder over the cited paragraphs, then agent review; basis = '
                                'original_definition | context_inference | common_knowledge | undefined',
                   'numeric': 'fx_calc.py: SI unit algebra + safe evaluator; verdicts consistent / approximately_consistent / '
                              'mismatch (with sign / power-of-ten / factor diagnosis) / unit_mismatch / not_computable',
                   'verification': 'every quote checked verbatim against the cited paragraph; numbers in claims traced to sources or checks'},
    }
    seen_c, cc = set(), []
    for c in claims:
        k = re.sub(r'[\s\W_]+', '', str(c.get('statement', '')) + str(c.get('source_id', ''))).lower()
        if k and k in seen_c:
            changes.append('duplicate claim dropped: %s' % str(c.get('statement'))[:60])
            continue
        seen_c.add(k)
        cc.append(c)
    claims = cc
    out = {'case_id': info.get('case_id', ''), 'status': status, 'status_reason': why, 'result': result,
           'claims': claims, 'uncertainties': uncert}
    for k in oc:
        if k not in out:
            out[k] = it['extra_fields'].get(k, 'see result')
    if it.get('agent_notes'):
        result['agent_notes'] = it['agent_notes']
    for e in it.get('errors', []):
        fails.append(e)
    out['provenance'] = {'tool': VERSION, 'dropped_unverifiable_claims': unverified if lean else [], 'json_repairs': it.get('repairs', []), 'input_files': info['files'], 'interpretation_files': it['files'],
                         'change_records': changes, 'verification_failures': fails, 'draft': a.draft,
                         'latex_compile': {k: v for k, v in compiled.items() if k != 'per'}}
    tmp = os.path.join(a.out, 'result.json.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(a.out, 'result.json'))
    write_side_files(a.out, out, out_forms, claims, calcs)
    # re-runnable verification record: the agent's check spec + results + how to re-run
    try:
        cd = os.path.join(a.out, 'calc')
        os.makedirs(cd, exist_ok=True)
        for fn in ('calc.json', 'calc_results.json', 'formulas.json'):
            if os.path.exists(os.path.join(a.work, fn)):
                shutil.copy(os.path.join(a.work, fn), os.path.join(cd, fn))
        with open(os.path.join(cd, 'RERUN.md'), 'w', encoding='utf-8') as fh:
            fh.write('Re-run the numeric/unit checks: python3 <skill>/scripts/fx_calc.py --spec calc.json --work .\n'
                     'calc.json lists every input with its value, unit and source paragraph; calc_results.json holds the '
                     'verdicts printed in result.json (numeric_checks). formulas.json is the MathML-derived formula inventory.\n')
    except Exception as ex:
        notes.append('calc copy failed: %s' % ex)
    with open(os.path.join(a.out, 'checks.json'), 'w', encoding='utf-8') as f:
        json.dump({'verification_failures': fails, 'changes': changes, 'latex': compiled, 'status': status, 'why': why},
                  f, ensure_ascii=False, indent=1)
    nv = sum(len(f['variables']) for f in out_forms)
    nund = sum(1 for f in out_forms for v in f['variables'] if v['basis'] == 'undefined')
    print('status=%s (%s)' % (status, why))
    if a.quiet:
        return
    print('formulas=%d variables=%d (undefined %d) claims=%d unverified=%d checks=%d uncertainties=%d latex_compile=%s %.1fs' % (
        len(out_forms), nv, nund, len(claims), len(unverified), len(calcs), len(uncert), compiled.get('status'), time.time() - t0))
    if not a.draft:
        print(fx.elapsed_note(a.work))
    if fails and not a.draft:
        print('FAILED items (fix in interp*.json, then re-run; at most 2 loops):')
        for x in fails[:15]:
            print('  - ' + x[:220])
    elif not a.draft:
        pend = [f['fid'] for f in out_forms if f['kind'] == 'display' and not f['reviewed_by_agent']]
        if pend:
            print('INCOMPLETE: no interpretation yet for %s (add them to an interp_*.json file, then re-run)' % ', '.join(pend[:20]))
        else:
            el = fx.elapsed_seconds(a.work)
            audited = os.path.exists(os.path.join(a.work, 'interp_3.json'))
            if el is not None and el < AUDIT_START_LIMIT and not audited:
                print('DONE (first pass): result.json is complete and safe in %s. AUDIT ROUND now (SKILL.md step 7, '
                      'elapsed %d s): add 4-10 checks to calc.json for statements no check covers yet (text vs table, '
                      'every stated %%/ratio/fold, statistics from mean/SD/n, sample counts), run fx_calc.py, write '
                      'interp_3.json with ONLY new claims/uncertainties, run fx_finalize.py once more.' % (a.out, el))
            else:
                print('DONE: deliverables complete in %s. STOP NOW: reply with a 3-line summary; do not inspect or '
                      're-check the outputs (every extra turn costs 10-60 s of the 900 s budget).' % a.out)


BAD_DEF = re.compile(r'^(?:the\s+)?(?:same|finding|found|shown|used|given|calculated|obtained|valid|independent|proportional|'
                     r'higher|lower|larger|smaller|greater|less|about|approximately|not|also|then|so|equal|increased|decreased|'
                     r'significant|presented|plotted|listed|reported|measured at|seen|observed|that|this|these|which|constant|zero|positive|negative)\b', re.I)


def auto_ok(c):
    """Accept an automatic definition only from the formula's own paragraph (or neighbours) and a defining pattern."""
    if c.get('near') is False:
        return False
    if c.get('pattern') not in ('where/is', 'noun (sym)', 'noun is sym', 'sym = value unit', 'where sym the noun'):
        return False
    d = (c.get('definition') or '').strip()
    return bool(d) and not BAD_DEF.match(d) and len(d.split()) <= 25


def var_entry(v, symbol, who, src, fails, fid):
    e = {'symbol': symbol, 'definition': v.get('definition', ''), 'unit': v.get('unit', '') or 'not stated',
         'value_or_range': v.get('value_or_range', ''), 'source_id': v.get('source_id', ''), 'quote': v.get('quote', ''),
         'basis': v.get('basis', '') if v.get('basis') in BASES else 'context_inference', 'filled_by': who}
    if v.get('note'):
        e['note'] = v['note']
    if not blank(e['quote']):
        ok, sid = src.find_quote(e['source_id'], e['quote'])
        e['quote_verified'] = ok
        if ok:
            e['source_id'] = sid
        else:
            if who == 'agent':
                fails.append('%s variable %s: quote not verbatim in %s' % (fid, symbol, e['source_id']))
            if e['basis'] == 'original_definition':
                e['basis'] = 'context_inference'
                e['note'] = (e.get('note', '') + ' quote not verified -> basis downgraded').strip()
    else:
        e['quote_verified'] = False
        if e['basis'] == 'original_definition':
            e['basis'] = 'context_inference'
            e['note'] = (e.get('note', '') + ' no quote -> basis downgraded').strip()
    return e


def auto_summary(info, forms, calcs):
    nd = sum(1 for f in forms if f['kind'] == 'display')
    if not forms:
        return 'No formula representation (MathML/TeX) was found in the supplied material; nothing was reconstructed.'
    return ('Parsed %d display and %d inline formulas from %s into LaTeX with variable tables; %d numeric/dimension checks run.'
            % (nd, len(forms) - nd, ', '.join(sorted({x for f in forms for x in f['files']})), len(calcs)))


def compile_tex(out, forms, skip=False):
    lines = [r'\documentclass[11pt]{article}', r'\usepackage{amsmath,amssymb}', r'\usepackage[margin=2cm]{geometry}',
             r'\providecommand{\cancel}[1]{#1}', r'\begin{document}', r'\section*{Formulas (generated by %s)}' % VERSION]
    rng = {}
    for f in forms:
        start = len(lines) + 1
        lab = f['label'].replace('#', '').replace('%', '') if f['label'] else ''
        lines.append(r'\noindent\textbf{%s %s}' % (f['fid'], lab))
        lines.append(r'\begin{equation*}')
        lines.append(f['latex'])
        lines.append(r'\end{equation*}')
        rng[f['fid']] = (start, len(lines))
    lines.append(r'\end{document}')
    tex = os.path.join(out, 'formulas.tex')
    with open(tex, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    res = {'status': 'not_run', 'tex': 'formulas.tex', 'per': {}}
    if skip:
        res['status'] = 'skipped (draft)'
        return res
    eng = shutil.which('xelatex') or shutil.which('pdflatex')
    if not eng:
        res['status'] = 'no TeX engine; brace/fence balance checked only'
        return res
    tmpd = os.path.join('/tmp', 'fxtex_%d' % os.getpid())
    os.makedirs(tmpd, exist_ok=True)
    shutil.copy(tex, tmpd)
    try:
        r = subprocess.run([eng, '-interaction=nonstopmode', 'formulas.tex'], cwd=tmpd, capture_output=True, text=True, timeout=45)
        log = open(os.path.join(tmpd, 'formulas.log'), encoding='utf-8', errors='replace').read()
    except Exception as ex:
        res['status'] = 'compile error: %s' % ex
        return res
    errs = [int(m.group(1)) for m in re.finditer(r'\nl\.(\d+)', log)]
    bad = set()
    for ln in errs:
        for fid, (s, e) in rng.items():
            if s <= ln <= e:
                bad.add(fid)
    for f in forms:
        res['per'][f['fid']] = f['fid'] not in bad
    res['engine'] = os.path.basename(eng)
    res['errors'] = len(errs)
    res['failed_formulas'] = sorted(bad)
    pdf = os.path.join(tmpd, 'formulas.pdf')
    if os.path.exists(pdf):
        shutil.copy(pdf, os.path.join(out, 'formulas.pdf'))
        res['pdf'] = 'formulas.pdf'
        if shutil.which('pdftoppm'):
            subprocess.run(['pdftoppm', '-r', '70', '-png', '-f', '1', '-l', '1', pdf, os.path.join(out, 'formulas_preview')],
                           capture_output=True, timeout=30)
            pngs = sorted(glob.glob(os.path.join(out, 'formulas_preview*.png')))
            if pngs:
                res['png'] = os.path.basename(pngs[0])
    res['status'] = 'ok' if not bad else 'errors in %s' % ', '.join(sorted(bad))
    shutil.rmtree(tmpd, ignore_errors=True)
    return res


def write_side_files(outd, out, forms, claims, calcs):
    with open(os.path.join(outd, 'variables.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['formula', 'label', 'symbol', 'definition', 'unit', 'value_or_range', 'basis', 'source_id', 'quote', 'quote_verified', 'filled_by'])
        for fo in forms:
            for v in fo['variables']:
                w.writerow([fo['fid'], fo['label'], v['symbol'], v['definition'], v['unit'], v['value_or_range'], v['basis'],
                            v['source_id'], v['quote'], v.get('quote_verified'), v.get('filled_by')])
    with open(os.path.join(outd, 'evidence_map.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['claim_id', 'kind', 'basis', 'source_id', 'location', 'statement', 'evidence', 'origin'])
        for c in claims:
            w.writerow([c.get('claim_id'), c.get('kind'), c.get('basis'), c.get('source_id'), c.get('location'), c.get('statement'),
                        c.get('evidence'), c.get('origin')])
    L = ['# Formula parsing report: case %s' % out['case_id'], '', 'Status: **%s** (%s)' % (out['status'], out['status_reason']), '',
         out['result']['summary'], '']
    for t in out['result']['task_answers']:
        L += ['- **Q:** %s  \n  **A:** %s [%s]' % (t.get('question', ''), t.get('answer', ''), t.get('source_id', ''))]
    for fo in forms:
        L += ['## %s %s' % (fo['fid'], fo['label']), '', 'Location: %s' % fo['location'], '', '$$%s$$' % fo['latex'], '']
        if fo['latex_note']:
            L += ['LaTeX note: %s (MathML-derived: `%s`)' % (fo['latex_note'], fo['latex_from_mathml']), '']
        if fo['meaning']:
            L += ['Meaning: %s' % fo['meaning'], '']
        if fo['variables']:
            L += ['| symbol | definition | unit | value/range | basis | source |', '|---|---|---|---|---|---|']
            for v in fo['variables']:
                L.append('| $%s$ | %s | %s | %s | %s | %s |' % (v['symbol'], str(v['definition']).replace('|', '/'), v['unit'],
                                                             v['value_or_range'], v['basis'], v['source_id']))
            L.append('')
        for st in fo['derivation']:
            L.append('%s. %s %s (why: %s; assumptions: %s; depends on: %s)' % (
                st.get('step', '-'), st.get('statement', ''), ('$%s$' % st['latex']) if st.get('latex') else '',
                st.get('justification', ''), st.get('assumptions', ''), ', '.join(st.get('depends_on', []) or [])))
        if fo['assumptions_and_limits']:
            L += ['', 'Assumptions / limits: ' + '; '.join(fo['assumptions_and_limits'])]
        for c in fo['numeric_checks']:
            L.append('- check %s: %s %s' % (c.get('id'), c.get('verdict'), c.get('reason', '')))
        if fo['warnings']:
            L.append('- warnings: ' + '; '.join(fo['warnings'])[:400])
        L.append('')
    L += ['## Uncertainties', ''] + ['- [%s] %s: %s' % (u.get('type', ''), u.get('item', ''), u.get('detail', '')) for u in out['uncertainties']]
    with open(os.path.join(outd, 'report.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


if __name__ == '__main__':
    main()
