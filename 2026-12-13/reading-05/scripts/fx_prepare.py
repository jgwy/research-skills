#!/usr/bin/env python3
"""Step 1: inventory the case, extract every formula (MathML -> LaTeX, structure, symbols, python form),
link it to the citable paragraph, find symbol definitions/units in the text, and write a valid draft result.

usage: fx_prepare.py [--input /input] [--work /app/work] [--out /app/output]
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxlib as fx  # noqa: E402

T0 = time.time()


def sh(cmd, timeout=40):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as ex:  # tool missing or timeout
        return 99, '', str(ex)


# ----------------------------------------------------------------------------------------------
def load_case(inp):
    case, problems = {}, []
    p = os.path.join(inp, 'case.json')
    if os.path.exists(p):
        try:
            case = fx.load_json(p)
        except Exception as ex:
            problems.append('case.json unreadable: %s' % ex)
    else:
        problems.append('case.json missing')
    return case, problems


def load_paragraphs(inp, files, case):
    paras, srcs = [], []
    for f in files:
        if f.endswith('.json') and os.path.basename(f) != 'case.json':
            try:
                obj = fx.load_json(f)
            except Exception:
                continue
            got = []
            fx.collect_paragraphs(obj, got)
            if got:
                for g in got:
                    g['file'] = os.path.relpath(f, inp)
                paras.extend(got)
                srcs.append(os.path.relpath(f, inp))
    got = []
    fx.collect_paragraphs({k: v for k, v in case.items() if k not in ('output_contract',)}, got)
    for g in got:
        g['file'] = 'case.json'
    paras.extend(got)
    for f in files:
        if f.endswith(('.md', '.txt')) and os.path.basename(f) != 'task.md':
            try:
                txt = open(f, encoding='utf-8', errors='replace').read()
            except Exception:
                continue
            for i, block in enumerate(re.split(r'\n\s*\n', txt)):
                if block.strip():
                    paras.append({'id': '%s#B%03d' % (os.path.basename(f), i + 1), 'text': block.strip(), 'section': '',
                                  'kind': 'text-block', 'label': '', 'file': os.path.relpath(f, inp)})
            srcs.append(os.path.relpath(f, inp))
    return paras, srcs


def pdf_pages(path):
    rc, out, err = sh(['pdftotext', '-layout', path, '-'], timeout=50)
    if rc != 0:
        try:
            import fitz  # optional
            doc = fitz.open(path)
            return [pg.get_text() for pg in doc], 'PyMuPDF'
        except Exception:
            return [], 'pdftotext unavailable and PyMuPDF missing: %s' % err[:200]
    return out.split('\f'), 'pdftotext -layout'


# ----------------------------------------------------------------------------------------------
def canon(m):
    s = ET.tostring(m, encoding='unicode')
    s = re.sub(r'\s(id|xmlns(:\w+)?|overflow|display)="[^"]*"', '', s)
    s = re.sub(r'ns\d+:', '', s)
    return re.sub(r'\s+', '', s)


ID_KEYS = ('id', 'source_id', 'source-id', 'sourceId', 'formula_id', 'xml_id', 'xml:id', 'ref', 'rid', 'src', 'origin')


def wrapper_info(m, pm):
    info = {'ids': [], 'label': '', 'kind': 'inline' if m.get('display') == 'inline' else '', 'attrs': {}}
    if m.get('id'):
        info['ids'].append(m.get('id'))
    if m.get('display') == 'block':
        info['kind'] = 'display'
    for a in fx.ancestors(m, pm):
        t = fx.local(a.tag)
        for k, v in a.attrib.items():
            lk = fx.local(k)
            if lk in ID_KEYS or lk.endswith('id') or lk.endswith('-id'):
                if v not in info['ids']:
                    info['ids'].append(v)
                info['attrs'][lk] = v
        tv = (a.get('type') or a.get('display') or a.get('kind') or '').lower()
        if tv in ('inline', 'inline-formula') and not info['kind']:
            info['kind'] = 'inline'
        elif t in ('disp-formula', 'equation', 'formula', 'display-formula') and not info['kind']:
            info['kind'] = 'display'
        if t == 'inline-formula':
            info['kind'] = info['kind'] or 'inline'
        lab = None
        for c in a:
            if fx.local(c.tag) == 'label':
                lab = fx.norm_space(fx.text_of(c))
        if not lab:
            for k in ('label', 'number', 'eq_number', 'equation_number', 'eqno'):
                if a.get(k):
                    lab = a.get(k).strip()
                    lab = lab if lab.startswith('(') else '(%s)' % lab
                    break
        if lab and not info['label']:
            info['label'] = lab
        if t in ('p', 'sec', 'article', 'body') and info['ids']:
            break
    return info


def xml_context(m, pm):
    """Text of the enclosing <p> (formula -> [EQ]); or of previous/next <p> siblings for standalone formulas."""
    chain = list(fx.ancestors(m, pm))
    for a in chain:
        if fx.local(a.tag) == 'p':
            return fx.plain_with_math(a), 'enclosing paragraph'
    # standalone: neighbours of the formula wrapper
    w = m
    for a in chain:
        if fx.local(a.tag) in ('disp-formula', 'formula', 'equation', 'disp-formula-group'):
            w = a
    parent = pm.get(w)
    if parent is None:
        return '', 'none'
    kids = list(parent)
    i = kids.index(w) if w in kids else -1
    before = next((fx.plain_with_math(k) for k in reversed(kids[:i]) if fx.local(k.tag) == 'p'), '') if i >= 0 else ''
    after = next((fx.plain_with_math(k) for k in kids[i + 1:] if fx.local(k.tag) == 'p'), '') if i >= 0 else ''
    return (before + ' [FORMULA] ' + after).strip(), 'neighbouring paragraphs'


def section_of(m, pm):
    for a in fx.ancestors(m, pm):
        if fx.local(a.tag) == 'sec':
            for c in a:
                if fx.local(c.tag) == 'title':
                    return fx.norm_space(fx.text_of(c))
    return ''


def best_paragraph(ctx, paras, label):
    if not ctx or not paras:
        return None, 0.0
    A = fx.tokens(ctx.replace('[EQ]', ' ').replace('[FORMULA]', ' '))
    if not A:
        return None, 0.0
    best, bs = None, 0.0
    for p in paras:
        B = fx.tokens(p['text'])
        if not B:
            continue
        s = len(A & B) / float(len(A))
        if label and label in p['text']:
            s += 0.05
        if s > bs:
            best, bs = p, s
    return best, bs


# ----------------------------------------------------------------------------------------------
def text_forms(sym):
    """Plain-text spellings under which a symbol may appear in flattened paragraph text."""
    tex = sym['latex']
    base = sym['base']
    sym = dict(sym)
    mm0 = re.fullmatch(r'(.+?)(?:_\{([^{}]*)\})?(?:\^\{([^{}]*)\})?', base)
    if mm0 and (mm0.group(2) or mm0.group(3)) and not sym.get('sub') and not sym.get('sup'):
        base, sym['sub'], sym['sup'] = mm0.group(1), mm0.group(2) or '', mm0.group(3) or ''
    forms = []
    inv = {v.strip(): k for k, v in fx.GREEK.items()}
    b = base.strip()
    b = re.sub(r'\\(mathrm|text|mathbf|mathit)\{([^{}]*)\}', r'\2', b)
    if b in inv:
        b = inv[b]
    m = re.fullmatch(r'\\(hat|bar|tilde|vec|dot|overline)\{(.+)\}', b)
    if m:
        b = m.group(2)
        if b in inv:
            b = inv[b]
    sub = re.sub(r'\\(mathrm|text|mathbf)\{([^{}]*)\}', r'\2', sym.get('sub', '') or '')
    sub = re.sub(r'\\([A-Za-z]+)\s*', lambda mm: next((k for k, v in fx.GREEK.items() if v.strip() == '\\' + mm.group(1)), mm.group(1)), sub)
    sub = re.sub(r'[{}\s]', '', sub)
    sup = sym.get('sup', '') or ''
    acc = '¯' if m and m.group(1) in ('bar', 'overline') else ('^' if m and m.group(1) == 'hat' else '')
    if sub:
        forms += [b + sub, b + '_' + sub, b + '_{' + sub + '}', b + ' ' + sub, b + '(' + sub + ')']
        if acc:
            forms += [b + acc + sub, b + '\u0304' + sub]
    elif acc:
        forms += [b + acc, b + '\u0304']
    if sup in ("'", "''"):
        forms += [b + '′', b + "'"]
    if sup == '*':
        forms += [b + '*', b]
    if not sub and not sup:
        forms.append(b)
    return [f for f in dict.fromkeys(forms) if f]


DEF_VERBS = r'(?:is|are|was|denotes|denote|represents|represent|stands for|refers to|indicates|is defined as|means|corresponds to|signifies|gives|is the)'


def find_definitions(sym, paras, prefer_ids):
    """Return candidate definitions [{pid, quote, definition, unit, value, pattern}] with verbatim quotes."""
    out = []
    forms = text_forms(sym)
    if not forms:
        return out
    order = sorted(paras, key=lambda p: (0 if p['id'] in prefer_ids else 1))
    for p in order:
        t = p['text']
        for f in forms:
            ef = re.escape(f)
            lb = r'(?<![A-Za-z0-9_\u0370-\u03ff])'
            la = r'(?![A-Za-z0-9_\u0370-\u03ff])'
            pats = [
                ('where/is', lb + ef + la + r'\s*(?:\([^()]{0,40}\)\s*)?,?\s*' + DEF_VERBS + r'\s+((?:[^.;,:()=]|\.(?=\d)|\((?:[^()]|\([^()]{0,15}\)){0,60}\)){3,160})'),
                ('noun (sym)', r'((?:the\s+|a\s+|an\s+)?[A-Za-z][A-Za-z\-\s]{2,60}?)\s+\(\s*' + ef + r'\s*(?:[,;]\s*([^()]{1,25}))?\)'),
                ('noun, sym,', r'((?:the\s+)[A-Za-z][A-Za-z\-\s]{2,50}?),?\s+' + ef + la + r'\s*(?:,|\()'),
                ('where sym the noun', r'(?:\bwhere\s+|,\s+|\band\s+)' + ef + la + r'\s+((?:the|a|an)\s+(?:[^.;,:()=]|\.(?=\d)){3,100})'),
                ('noun is sym', r'((?:the|a|an)\s+[A-Za-z][A-Za-z\-\']+(?:\s+[A-Za-z\-\']+){0,7}?)\s+(?:is|was|are|,)\s+' + ef + r'(?=\s*=|\s*\(|\s*$)'),
                ('noun sym', r'((?:the|a|an)\s+[A-Za-z][A-Za-z\-]+(?:\s+[A-Za-z\-]+){0,5}?)\s+' + ef + la),
                ('sym = value unit', lb + ef + la + r'\s+=\s+([\-−]?[0-9][0-9.,]*\s*(?:[×x]\s*10\s*[\-−]?[0-9]+)?\s*[A-Za-zµμ°%/·\-0-9()^.]{0,10}(?:\s?[A-Za-z)]{1,3})?)'),
            ]
            for name, pat in pats:
                for mm in re.finditer(pat, t):
                    if len(f) == 1 and name in ('noun, sym,', 'noun sym') and not f.isupper():
                        continue
                    if name == 'noun sym' and len(f) == 1:
                        continue
                    if name == 'noun is sym' and len(f) == 1 and f.isascii() and f.islower():
                        continue
                    a, b = max(0, mm.start() - 40), min(len(t), mm.end() + 60)
                    end = mm.end()
                    cut = re.search(r',?\s+and\s+\S{1,8}\s+(?:is|are|denotes)\b', t[mm.start():end])
                    if not cut and name in ('where/is', 'where sym the noun'):
                        cut = re.search(r'\s+and\s+(?=[A-Za-z\u0370-\u03ff][A-Za-z0-9,\u0370-\u03ff]{0,5}\s+(?:the|is|are|a|an)\b)', t[mm.start():end])
                    if cut and name in ('where/is', 'where sym the noun'):
                        end = mm.start() + cut.start()
                    tail = re.search(r',?\s+and\s+\S{1,6}$', t[mm.start():end])
                    if tail and name in ('where/is', 'where sym the noun'):
                        end = mm.start() + tail.start()
                    quote = t[mm.start():end].strip()
                    defin = re.sub(r',?\s+and\s+\S{1,6}$', '', (mm.group(1) or '').strip())
                    if cut and name in ('where/is', 'where sym the noun'):
                        defin = re.split(r',?\s+and\s+(?=\S{1,8}\s+(?:is|are|denotes|the|a|an)\b)', defin)[0]
                    unit, value = units_in(t[mm.start(): end if name == 'where/is' else min(len(t), end + 30)])
                    if name == 'noun (sym)' and len(defin.split()) > 8:
                        defin = ' '.join(defin.split()[-6:])
                    out.append({'pid': p['id'], 'near': p['id'] in prefer_ids, 'quote': quote[:300], 'definition': defin[:200], 'unit_hint': unit,
                                'value_hint': value, 'pattern': name, 'form': f,
                                'context': fx.norm_space(t[a:b])[:260]})
            if len(out) >= 6:
                break
        if len(out) >= 6:
            break
    # rank: where/is in preferred paragraph first
    rank = {'where/is': 0, 'noun (sym)': 1, 'sym = value unit': 2, 'noun, sym,': 3, 'noun is sym': 2, 'where sym the noun': 1, 'noun sym': 4}
    out.sort(key=lambda d: (0 if d['pid'] in prefer_ids else 1, rank.get(d['pattern'], 9)))
    uniq, seen = [], set()
    for d in out:
        k = (d['pid'], d['quote'])
        if k not in seen:
            seen.add(k)
            uniq.append(d)
    return uniq[:4]


UNIT_RE = r'(?:[kMGmcnµμp]?(?:Pa|N|m|g|s|J|W|V|A|K|Hz|L|mol|eV|bar)(?:\s*[\^]?[\-−]?[0-9])?(?:\s*[·/]\s*[kMGmcnµμp]?(?:Pa|N|m|g|s|J|W|V|A|K|Hz|L|mol)(?:[\^]?[\-−]?[0-9])?)*|%|°C|°|min|h|ppm|HU|rad)'


def units_in(s):
    m = re.search(r'\(\s*([\-−]?[0-9][0-9.,]*(?:\s*[×x]\s*10\^?[\-−]?[0-9]+)?)\s*(' + UNIT_RE + r')\s*\)', s)
    if m:
        return m.group(2), m.group(1)
    m = re.search(r'\(\s*(?:in\s+)?(' + UNIT_RE + r')\s*\)|\[\s*(' + UNIT_RE + r')\s*\]|\bin\s+(' + UNIT_RE + r')\b', s)
    if m:
        return next(g for g in m.groups() if g), ''
    m = re.search(r'\(\s*([\-−]?\d[\d.,]*(?:\s*[×x]\s*10\^?[\-−]?\d+)?)\s+([^()]{1,20}(?:\([^()]{1,15}\))?)\s*\)', s)
    if m:
        try:
            fx.parse_unit(m.group(2).strip())
            return m.group(2).strip(), m.group(1)
        except Exception:
            pass
    for grp in re.findall(r'\(([^()]{1,30})\)', s):
        for piece in grp.split(','):
            piece = piece.strip()
            if re.search(r'[A-Za-zµμ%°]', piece) and not re.search(r'\b(?:dimensionless|see|Eq|Fig|Table|ref)\b', piece):
                try:
                    fx.parse_unit(piece)
                    return piece, ''
                except Exception:
                    pass
    return '', ''


# ----------------------------------------------------------------------------------------------
def pdf_formula_candidates(pages):
    out = []
    for i, pg in enumerate(pages):
        for ln in pg.splitlines():
            s = ln.strip()
            if re.search(r'\(\s*\d{1,3}[a-z]?\s*\)\s*$', s) and ('=' in s or re.search(r'[∑∫√±×·≤≥≈]', s)):
                out.append({'page': i + 1, 'line': s[:200]})
    return out[:60]


def tex_formulas(path):
    try:
        s = open(path, encoding='utf-8', errors='replace').read()
    except Exception:
        return []
    out = []
    for m in re.finditer(r'\\begin\{(equation|align|eqnarray|gather|multline)\*?\}(.*?)\\end\{\1\*?\}|\\\[(.*?)\\\]|\$\$(.*?)\$\$', s, re.S):
        body = next(g for g in (m.group(2), m.group(3), m.group(4)) if g is not None)
        lab = re.search(r'\\label\{([^}]*)\}', body)
        out.append({'latex': fx.norm_space(re.sub(r'\\label\{[^}]*\}', '', body)), 'label': lab.group(1) if lab else '',
                    'line': s[:m.start()].count('\n') + 1})
    return out


# ----------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='/input')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(os.path.join(a.out, 'formulas'), exist_ok=True)
    if not os.path.exists(os.path.join(a.work, '.t0')):
        with open(os.path.join(a.work, '.t0'), 'w') as fh:
            fh.write(str(T0))
    notes = []
    case, problems = load_case(a.input)
    files = fx.find_files(a.input) if os.path.isdir(a.input) else []
    rel = [os.path.relpath(f, a.input) for f in files]
    with open(os.path.join(a.work, 'tabular_input_root.txt'), 'w', encoding='utf-8') as table_root:
        table_root.write(os.path.abspath(a.input))
    paras, para_src = load_paragraphs(a.input, files, case)

    # PDFs
    pdf_info = []
    for f in files:
        if f.lower().endswith('.pdf'):
            pages, how = pdf_pages(f)
            name = os.path.relpath(f, a.input)
            pdf_info.append({'file': name, 'pages': len(pages), 'extractor': how})
            if pages and not any(p.get('file') == name for p in paras):
                for i, pg in enumerate(pages):
                    if pg.strip():
                        paras.append({'id': '%s#page%d' % (os.path.basename(f), i + 1), 'text': pg, 'section': '',
                                      'kind': 'pdf-page', 'label': '', 'file': name, 'page': i + 1})
            pdf_info[-1]['formula_lines'] = pdf_formula_candidates(pages)

    # XML formulas
    formulas, seen = [], {}
    xml_files = [f for f in files if f.lower().endswith(('.xml', '.mml', '.html', '.xhtml', '.nxml'))]
    xml_files.sort(key=lambda f: (0 if 'publisher' in os.path.basename(f).lower() or 'article' in os.path.basename(f).lower() else 1, f))
    xml_paras_added = False
    sources = []
    for f in xml_files:
        root, err = fx.parse_xml(f)
        name = os.path.relpath(f, a.input)
        if err:
            (notes if root is not None else problems).append('%s: %s' % (name, err))
        if root is not None:
            sources.append((name, root))
    for f in files:  # MathML strings embedded in JSON (e.g. a formula list in material.json)
        if f.endswith('.json'):
            try:
                txt = open(f, encoding='utf-8').read()
            except Exception:
                continue
            if '<math' in txt or '<mml:math' in txt:
                r = fx.json_math_root(fx.load_json(f))
                if r is not None:
                    sources.append((os.path.relpath(f, a.input), r))
    for name, root in sources:
        n_emb = fx.expand_embedded_math(root)
        if n_emb:
            notes.append('%s: %d MathML strings embedded as text were parsed' % (name, n_emb))
        pm = fx.parent_map(root)
        # fall back to XML paragraphs as citable units when no material paragraphs exist
        if not paras and not xml_paras_added:
            for i, p in enumerate([e for e in root.iter() if fx.local(e.tag) == 'p']):
                pid = p.get('id') or 'XP%03d' % (i + 1)
                paras.append({'id': pid, 'text': fx.plain_with_math(p), 'section': '', 'kind': 'xml-p', 'label': '', 'file': name})
            xml_paras_added = True
        for m in root.iter():
            if fx.local(m.tag) != 'math':
                continue
            key = canon(m)
            wi = wrapper_info(m, pm)
            if key in seen:
                rec = seen[key]
                for i in wi['ids']:
                    if i not in rec['source_ids']:
                        rec['source_ids'].append(i)
                if name not in rec['files']:
                    rec['files'].append(name)
                if not rec['label'] and wi['label']:
                    rec['label'] = wi['label']
                continue
            m0 = m
            m, gnotes = fx.regroup(m0)
            tex, warns = fx.mathml_to_latex(m)
            warns = warns + gnotes
            ctx, ctx_kind = xml_context(m0, pm)
            py = fx.mathml_to_py(m)
            rels = fx.math_stats(m)['relations']
            arrows = [o for o in ((x.text or '').strip() for x in m.iter() if fx.local(x.tag) in ('mo', 'mi', 'mtext')) if o in ('→', '⇌', '⇄', '↔', '⟶', '⇀', '↽')]
            ftype = 'reaction' if arrows and '=' not in rels else ('equation' if rels else 'expression')
            rec = {'fid': '', 'type': ftype, 'files': [name], 'source_ids': wi['ids'], 'label': wi['label'],
                   'kind': wi['kind'] or ('display' if m.get('display') == 'block' else 'inline'),
                   'section': section_of(m0, pm), 'latex': tex, 'latex_warnings': warns,
                   'latex_balance': fx.latex_balance(tex), 'structure': fx.math_stats(m),
                   'symbols': fx.symbols_of(m), 'python': py, 'adjacency': fx.adjacency_warnings(m),
                   'xml_context': ctx[:1200], 'xml_context_kind': ctx_kind, 'mathml_chars': len(key)}
            seen[key] = rec
            formulas.append(rec)
    # TeX sources
    for f in files:
        if f.endswith('.tex'):
            for t in tex_formulas(f):
                formulas.append({'fid': '', 'files': [os.path.relpath(f, a.input)], 'source_ids': [t['label'] or 'line%d' % t['line']],
                                 'label': t['label'], 'kind': 'display', 'section': '', 'latex': t['latex'],
                                 'latex_warnings': ['taken verbatim from the TeX source'], 'latex_balance': fx.latex_balance(t['latex']),
                                 'structure': {}, 'symbols': [], 'python': {'expr': '', 'sides': [], 'symbols': {}, 'problems': ['TeX source: write the python expression yourself'], 'evaluable': False},
                                 'adjacency': [], 'xml_context': '', 'xml_context_kind': 'tex', 'mathml_chars': 0})

    # order: display first in document order, then inline
    disp = [r for r in formulas if r['kind'] == 'display']
    inl = [r for r in formulas if r['kind'] != 'display']
    formulas = disp + inl
    for i, r in enumerate(disp):
        r['fid'] = 'F%02d' % (i + 1)
    for i, r in enumerate(inl):
        r['fid'] = 'I%02d' % (i + 1)

    pids = {p['id'] for p in paras}
    for r in formulas:
        p, score = best_paragraph(r['xml_context'], paras, r['label'])
        r['paragraph_id'] = p['id'] if p and score >= 0.45 else ''
        r['paragraph_match'] = round(score, 2)
        if not r['paragraph_id'] and r['symbols']:
            best, bs = None, 0
            for q in paras:
                sc = sum(1 for sy in r['symbols'] for fm in text_forms(sy)[:3]
                         if re.search(r'(?<![A-Za-z0-9])' + re.escape(fm) + r'(?![A-Za-z0-9])', q['text']))
                if r['label'] and r['label'] in q['text']:
                    sc += 5
                if sc > bs:
                    best, bs = q, sc
            if best and bs >= min(3, len(r['symbols']) + (2 if r['label'] else 0)):
                r['paragraph_id'] = best['id']
                r['paragraph_match'] = 'by symbols/label (%d)' % bs
        prefer = {r['paragraph_id']} if r['paragraph_id'] else set()
        # also neighbours of the matched paragraph
        if r['paragraph_id']:
            ids = [q['id'] for q in paras]
            k = ids.index(r['paragraph_id'])
            prefer |= set(ids[max(0, k - 1):k + 2])
        do_defs = (r['kind'] == 'display' or len(inl) <= 25) and r.get('type') != 'reaction'
        for s in r['symbols']:
            s['py'] = fx.pyname(s['latex'])
            s['candidates'] = find_definitions(s, paras, prefer) if do_defs else []

    # case info
    oc = case.get('output_contract') if isinstance(case.get('output_contract'), dict) else {}
    info = {
        'case_id': case.get('case_id', ''), 'task_instruction': case.get('task_instruction', ''),
        'output_contract': oc, 'files': rel, 'paragraph_sources': para_src, 'n_paragraphs': len(paras),
        'pdf': pdf_info, 'problems': problems, 'notes': notes, 'n_display': len(disp), 'n_inline': len(inl),
        'elapsed_s': round(time.time() - T0, 1),
    }
    # paragraph index for quoting/verification
    with open(os.path.join(a.work, 'paragraphs.json'), 'w', encoding='utf-8') as f:
        json.dump(paras, f, ensure_ascii=False, indent=0)
    with open(os.path.join(a.work, 'formulas.json'), 'w', encoding='utf-8') as f:
        json.dump({'info': info, 'formulas': formulas}, f, ensure_ascii=False, indent=1)

    # cards
    cards_dir = os.path.join(a.out, 'formulas')
    for r in formulas:
        with open(os.path.join(cards_dir, r['fid'] + '.md'), 'w', encoding='utf-8') as f:
            f.write(card(r))
    write_index(a, info, formulas, paras)
    write_template(a, info, formulas)
    # safety net: re-finalize whenever interp*.json / calc results change (detached)
    try:
        pidf = os.path.join(a.work, '.watch.pid')
        if not os.path.exists(pidf):
            w = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fx_watch.py'),
                                  '--work', a.work, '--out', a.out], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
            open(pidf, 'w').write(str(w.pid))
    except Exception as ex:
        notes.append('watcher not started: %s' % ex)
    # draft result via finalize (no interpretation yet)
    fin = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fx_finalize.py')
    rc, out, err = sh([sys.executable, fin, '--work', a.work, '--out', a.out, '--draft'], timeout=55)
    print(open(os.path.join(a.work, 'INDEX.md'), encoding='utf-8').read()[:3800])
    print('draft result.json:', 'written' if rc == 0 else 'FAILED %s' % (err or out)[-600:])
    print('prepare elapsed %.1f s' % (time.time() - T0))


def card(r):
    L = ['# %s %s (%s, %s)' % (r['fid'], r['label'], r['kind'], r.get('type', '')),
         'source: %s ids=%s' % (','.join(r['files']), ','.join(r['source_ids'][:4])),
         'paragraph: %s (match %s) section: %s' % (r['paragraph_id'] or 'NOT MATCHED', r['paragraph_match'], r['section'][:60]),
         'LaTeX (auto from MathML): $%s$' % r['latex']]
    if r['latex_balance'] or r['latex_warnings']:
        L.append('LaTeX check: %s' % '; '.join(r['latex_balance'] + r['latex_warnings'])[:400])
    st = r['structure']
    L.append('structure: ' + ', '.join('%s=%s' % (k, v) for k, v in st.items() if v and k not in ('mi', 'mn', 'mo')))
    py = r['python']
    L.append('python: %s%s' % (py['expr'] or '-', ('  [problems: %s]' % '; '.join(py['problems'])) if py['problems'] else ''))
    for w in r['adjacency']:
        L.append('WARN ' + w)
    L.append('context (%s): %s' % (r['xml_context_kind'], r['xml_context'][:500]))
    refs = sorted(set(m.group(0) for m in re.finditer(r'(?:Eqs?\.?|[Ee]quations?)\s*\(?\d+[a-z]?\)?(?:\s*(?:-|–|,|and|into|then into)\s*\(?\d+[a-z]?\)?)*', r['xml_context'])))
    if refs:
        L.append('text refers to: %s -> candidate derivation chain, give steps' % '; '.join(refs)[:200])
    L.append('symbols (py name | auto definition candidates, verbatim):')
    for s in r['symbols']:
        c = s.get('candidates') or []
        if c:
            d = c[0]
            L.append('- %s | %s | [%s] "%s" %s%s' % (s['latex'], s['py'], d['pid'], d['quote'][:150],
                                                     ('unit~' + d['unit_hint'] + ' ') if d['unit_hint'] else '',
                                                     ('value~' + d['value_hint']) if d['value_hint'] else ''))
            for d2 in c[1:2]:
                L.append('    alt [%s] "%s"' % (d2['pid'], d2['quote'][:120]))
        else:
            L.append('- %s | %s | NO definition found in text' % (s['latex'], s['py']))
    return '\n'.join(L) + '\n'


def write_index(a, info, formulas, paras):
    L = ['# Formula inventory (fx_prepare)',
         'case_id: %s | files: %s' % (info['case_id'], ', '.join(info['files'])[:300]),
         'paragraphs: %d from %s | display formulas: %d | inline: %d' % (
             info['n_paragraphs'], ', '.join(info['paragraph_sources'])[:120] or 'XML/PDF', info['n_display'], info['n_inline'])]
    if info['problems']:
        L.append('INPUT PROBLEMS: ' + '; '.join(info['problems'])[:400])
    for p in info['pdf']:
        L.append('pdf %s: %d pages via %s; %d numbered formula-like lines' % (p['file'], p['pages'], p['extractor'], len(p['formula_lines'])))
    if not formulas:
        L.append('NO MathML/TeX formula found. Formula objects the task asks for are missing from the input: use status '
                 'partial or insufficient_evidence; never reconstruct a formula or fill unknowns with 0.')
        for p in info['pdf']:
            for fl in p['formula_lines'][:8]:
                L.append('  pdf p%d: %s' % (fl['page'], fl['line'][:120]))
    for r in formulas[:40]:
        nd = sum(1 for s in r['symbols'] if s.get('candidates'))
        flag = []
        if r['latex_balance']:
            flag.append('balance')
        if r['adjacency']:
            flag.append('adjacent-letters')
        if r['python']['problems']:
            flag.append('py:' + r['python']['problems'][0][:40])
        L.append('%s %s [%s%s] %s  | %d/%d symbols with text definition | para %s %s' % (
            r['fid'], r['label'], r['kind'], ',reaction' if r.get('type') == 'reaction' else '', ('$' + r['latex'] + '$')[:110], nd, len(r['symbols']), r['paragraph_id'] or '-',
            ('FLAGS ' + ','.join(flag)) if flag else ''))
    if len(formulas) > 40:
        L.append('... %d more (see /app/work/formulas.json)' % (len(formulas) - 40))
    L.append('cards: /app/output/formulas/<FID>.md   task: %s' % info['task_instruction'][:600])
    with open(os.path.join(a.work, 'INDEX.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


def write_template(a, info, formulas):
    tpl = {
        '_rules': [
            'Write /app/work/interp.json (or several interp_*.json files, merged in name order). Keep each file < 6000 words.',
            'quote = VERBATIM substring of the paragraph named in source_id (copy from cards / fx_show.py). Paraphrase goes to definition/statement.',
            'basis: original_definition (quoted text defines it) | context_inference (follows from surrounding text; say why) | '
            'common_knowledge (standard meaning, NOT stated in the source) | undefined (nowhere defined).',
            'Units: copy the unit the source states; if none is stated write "not stated" (never assume dimensionless).',
            'latex: leave out to keep the MathML-derived LaTeX; give latex + latex_note only to fix a real conversion error.',
            'derivation steps: each step one checkable statement + justification + assumptions + depends_on (formula ids).',
            'numeric checks are run by fx_calc.py (calc.json); reference their ids in numeric_check_ids.',
            'Never invent values; a missing value is an uncertainty, not 0.',
        ],
        'summary': '<3-5 sentences in the case language: what was parsed, key findings, limits>',
        'task_answers': [{'question': '<each explicit ask in task_instruction>', 'answer': '<answer>', 'source_id': '<pid/fid>',
                          'quote': '<verbatim>', 'basis': 'original_definition|context_inference|common_knowledge|undefined'}],
        'formulas': [],
        'claims': [{'kind': 'formula_structure|variable_definition|derivation|assumption|boundary_condition|numeric_check|'
                    'consistency|conflict|gap', 'statement': '<one sentence>', 'evidence': '<verbatim quote or calc id>',
                    'source_id': '<pid | fid | calc id>', 'location': '<paragraph / equation label / xml id>',
                    'basis': '<as above>'}],
        'uncertainties': [{'item': '<what>', 'type': 'not_reported|undeterminable|conflict|needs_human_review|input_limit',
                           'detail': '<why / where to look>', 'source_id': '<id or "">'}],
    }
    for r in formulas[:30]:
        if r['kind'] != 'display' and len(formulas) > 8:
            continue
        need = {s['latex']: 'definition | unit | value_or_range | basis | source_id | quote' for s in r['symbols'][:20]
                if not s.get('candidates')}
        tpl['formulas'].append({
            'fid': r['fid'], 'meaning': '<one sentence>',
            'variables': need,
            'derivation': [{'step': 1, 'statement': '', 'justification': '', 'assumptions': '', 'depends_on': [],
                            'source_id': '', 'quote': '', 'basis': ''}],
            'assumptions_and_limits': ['']})
    tpl['_variables_note'] = ('variables lists only symbols WITHOUT an auto definition; auto rows (see cards) are kept unless '
                              'you add a row for that symbol to correct it. A row may be one string '
                              '"definition | unit | value_or_range | basis | source_id | quote".')
    tpl['text_formulas'] = [{'id': 'T01', 'source_id': '<pid>', 'quote': '<verbatim flattened formula text>',
                             'latex_reading': '<your reading>', 'ambiguity': '<what the flattened text cannot tell>'}]
    tpl['_text_formulas_note'] = 'only when NO MathML exists: formulas present as flattened text; never invent missing ones.'
    with open(os.path.join(a.work, 'interp.template.json'), 'w', encoding='utf-8') as f:
        json.dump(tpl, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
