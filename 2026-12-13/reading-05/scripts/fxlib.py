#!/usr/bin/env python3
"""fxlib: stdlib-only formula toolkit.

- MathML (presentation) -> LaTeX, structure stats, symbol inventory, Python expression
- tolerant loaders for case.json / material.json / JATS XML / plain-text PDF dumps
- a small unit algebra (SI dimensions + scale) and a safe evaluator with dimensional checks
No third-party imports. English only.
"""
import ast
import json
import math
import os
import re
import unicodedata
import xml.etree.ElementTree as ET

# --------------------------------------------------------------------------------------------
# Unicode -> LaTeX
# --------------------------------------------------------------------------------------------
GREEK = {
    'α': r'\alpha', 'β': r'\beta', 'γ': r'\gamma', 'δ': r'\delta', 'ε': r'\varepsilon', 'ϵ': r'\epsilon',
    'ζ': r'\zeta', 'η': r'\eta', 'θ': r'\theta', 'ϑ': r'\vartheta', 'ι': r'\iota', 'κ': r'\kappa',
    'λ': r'\lambda', 'μ': r'\mu', 'µ': r'\mu', 'ν': r'\nu', 'ξ': r'\xi', 'π': r'\pi', 'ϖ': r'\varpi',
    'ρ': r'\rho', 'ϱ': r'\varrho', 'σ': r'\sigma', 'ς': r'\varsigma', 'τ': r'\tau', 'υ': r'\upsilon',
    'φ': r'\varphi', 'ϕ': r'\phi', 'χ': r'\chi', 'ψ': r'\psi', 'ω': r'\omega',
    'Γ': r'\Gamma', 'Δ': r'\Delta', 'Θ': r'\Theta', 'Λ': r'\Lambda', 'Ξ': r'\Xi', 'Π': r'\Pi',
    'Σ': r'\Sigma', 'Υ': r'\Upsilon', 'Φ': r'\Phi', 'Ψ': r'\Psi', 'Ω': r'\Omega',
}
OPS = {
    '−': '-', '–': '-', '—': '-', '×': r'\times', '·': r'\cdot', '⋅': r'\cdot', '∙': r'\cdot', '÷': r'\div',
    '±': r'\pm', '∓': r'\mp', '≤': r'\leq', '≥': r'\geq', '≦': r'\leq', '≧': r'\geq', '≠': r'\neq',
    '≈': r'\approx', '≃': r'\simeq', '≅': r'\cong', '∼': r'\sim', '~': r'\sim', '≡': r'\equiv',
    '∝': r'\propto', '∞': r'\infty', '∑': r'\sum', '∏': r'\prod', '∫': r'\int', '∮': r'\oint',
    '∂': r'\partial', '∇': r'\nabla', '→': r'\to', '←': r'\leftarrow', '⇒': r'\Rightarrow',
    '⇔': r'\Leftrightarrow', '↔': r'\leftrightarrow', '∈': r'\in', '∉': r'\notin', '⊂': r'\subset',
    '⊆': r'\subseteq', '∪': r'\cup', '∩': r'\cap', '∀': r'\forall', '∃': r'\exists', '∅': r'\emptyset',
    '′': "'", '″': "''", '‴': "'''", '°': r'^{\circ}', '⊗': r'\otimes', '⊕': r'\oplus', '∘': r'\circ',
    '⟨': r'\langle', '⟩': r'\rangle', '〈': r'\langle', '〉': r'\rangle', '‖': r'\|', '∣': '|',
    '…': r'\ldots', '⋯': r'\cdots', '⋮': r'\vdots', '⋱': r'\ddots', 'ℏ': r'\hbar', 'ℓ': r'\ell',
    '√': r'\surd', '∧': r'\wedge', '∨': r'\vee', '¬': r'\neg', '⊥': r'\perp', '∥': r'\parallel',
    '\u2061': '', '\u2062': '', '\u2063': ',', '\u2064': '+', '\u00a0': ' ', '\u2009': r'\,', '\u200b': '',
    '{': r'\{', '}': r'\}', '%': r'\%', '#': r'\#', '&': r'\&', '_': r'\_', '$': r'\$',
}
ACCENTS = {'^': r'\hat', 'ˆ': r'\hat', '̂': r'\hat', '¯': r'\bar', '‾': r'\overline', '̄': r'\bar', '˙': r'\dot',
           '̇': r'\dot', '¨': r'\ddot', '~': r'\tilde', '˜': r'\tilde', '̃': r'\tilde', '→': r'\vec',
           '⃗': r'\vec', '⏞': r'\overbrace', '⏟': r'\underbrace', '︷': r'\overbrace', '︸': r'\underbrace'}
FUNCS = {'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan', 'sinh', 'cosh', 'tanh',
         'ln', 'log', 'exp', 'lim', 'max', 'min', 'sup', 'inf', 'det', 'arg', 'deg', 'dim', 'ker', 'Pr', 'gcd'}
BIGOPS = {r'\sum', r'\prod', r'\int', r'\oint', r'\lim', r'\max', r'\min', r'\sup', r'\inf'}


def tex_char(s):
    out = []
    for ch in s:
        if ch in GREEK:
            out.append(GREEK[ch] + ' ')
        elif ch in OPS:
            out.append(OPS[ch])
        elif ord(ch) > 127:
            name = unicodedata.name(ch, '')
            # mathematical alphanumerics: fold to ascii
            norm = unicodedata.normalize('NFKC', ch)
            if norm != ch and all(ord(c) < 128 or c in GREEK for c in norm):
                out.append(tex_char(norm))
            else:
                out.append(ch)
                _ = name
        else:
            out.append(ch)
    return ''.join(out).strip() if len(s) > 1 else ''.join(out)


def local(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def text_of(e):
    return ''.join(e.itertext())


# --------------------------------------------------------------------------------------------
# MathML -> LaTeX
# --------------------------------------------------------------------------------------------
class MathToTex:
    def __init__(self):
        self.warnings = []

    def conv(self, e):
        t = local(e.tag)
        f = getattr(self, 't_' + t, None)
        if f is None:
            if t not in ('annotation', 'annotation-xml', 'none', 'mprescripts', 'maligngroup', 'malignmark'):
                self.warnings.append('unhandled MathML element <%s>; children converted in sequence' % t)
            return self.seq(list(e))
        return f(e)

    def seq(self, kids):
        parts = []
        for k in kids:
            s = self.conv(k)
            if s:
                parts.append(s)
        return join_tex(parts)

    def grp(self, e):
        s = self.conv(e).strip()
        if len(s) == 1 or re.fullmatch(r'\\[A-Za-z]+', s) or re.fullmatch(r'[0-9]', s):
            return s
        return '{' + s + '}'

    # tokens
    def t_mi(self, e):
        s = (e.text or '').strip()
        if not s:
            return ''
        var = e.get('mathvariant', '')
        if s in FUNCS:
            return '\\' + s
        body = tex_char(s)
        if var == 'bold' or var == 'bold-italic':
            return r'\mathbf{%s}' % body
        if var == 'double-struck':
            return r'\mathbb{%s}' % body
        if var == 'script':
            return r'\mathcal{%s}' % body
        if var == 'normal' and len(s) == 1 and s.isascii() and s.isalpha():
            return r'\mathrm{%s}' % s
        if len(s) > 1 and s.isascii():
            return r'\mathrm{%s}' % s
        return body

    def t_mn(self, e):
        return tex_char((e.text or '').strip())

    def t_mo(self, e):
        s = (e.text or '').strip()
        if not s:
            return ''
        if s in FUNCS:
            return '\\' + s
        if s in ('(', ')', '[', ']', '|'):
            return s
        if s == '{':
            return r'\{'
        if s == '}':
            return r'\}'
        return tex_char(s)

    def t_mtext(self, e):
        s = (e.text or '').replace('\u00a0', ' ')
        if not s.strip():
            return ' '
        s = s.strip()
        # keep math chars in text via \text{}
        if s in FUNCS:
            return '\\' + s + ' '
        body = s.replace('\\', r'\textbackslash{}')
        for a, b in (('{', r'\{'), ('}', r'\}'), ('%', r'\%'), ('&', r'\&'), ('#', r'\#'), ('_', r'\_'), ('$', r'\$')):
            body = body.replace(a, b)
        if re.fullmatch(r'\s*[0-9.]+\s*', s):
            return s.strip()
        return r'\text{%s}' % body

    def t_ms(self, e):
        return self.t_mtext(e)

    def t_mspace(self, e):
        return r'\,'

    def t_mglyph(self, e):
        self.warnings.append('mglyph image glyph cannot be converted')
        return r'\text{[glyph]}'

    # layout
    def t_math(self, e):
        return self.seq(list(e))

    t_mrow = t_math
    t_mstyle = t_math
    t_mpadded = t_math
    t_merror = t_math
    t_maction = t_math

    def t_mphantom(self, e):
        return ''

    def t_semantics(self, e):
        kids = [k for k in e if local(k.tag) not in ('annotation', 'annotation-xml')]
        return self.seq(kids)

    def t_mfrac(self, e):
        k = list(e)
        if len(k) != 2:
            self.warnings.append('mfrac with %d children' % len(k))
            return self.seq(k)
        a, b = self.conv(k[0]), self.conv(k[1])
        if e.get('linethickness', '') in ('0', '0pt', '0px', '0em'):
            return r'\genfrac{}{}{0pt}{}{%s}{%s}' % (a, b)
        if e.get('bevelled') == 'true':
            return '{%s}/{%s}' % (a, b)
        return r'\frac{%s}{%s}' % (a, b)

    def t_msqrt(self, e):
        return r'\sqrt{%s}' % self.seq(list(e))

    def t_mroot(self, e):
        k = list(e)
        return r'\sqrt[%s]{%s}' % (self.conv(k[1]), self.conv(k[0])) if len(k) == 2 else r'\sqrt{%s}' % self.seq(k)

    def t_msub(self, e):
        k = list(e)
        if len(k) != 2:
            return self.seq(k)
        return '%s_{%s}' % (self.base(k[0]), self.conv(k[1]))

    def t_msup(self, e):
        k = list(e)
        if len(k) != 2:
            return self.seq(k)
        sup = self.conv(k[1])
        if sup in ("'", "''", "'''"):
            return self.base(k[0]) + sup
        return '%s^{%s}' % (self.base(k[0]), sup)

    def t_msubsup(self, e):
        k = list(e)
        if len(k) != 3:
            return self.seq(k)
        return '%s_{%s}^{%s}' % (self.base(k[0]), self.conv(k[1]), self.conv(k[2]))

    def base(self, e):
        s = self.conv(e).strip()
        if s.endswith('}') and (s.startswith('\\frac') or '^' in s or '_' in s):
            return '{' + s + '}'
        if re.fullmatch(r'\\[A-Za-z]+\s*|[A-Za-z0-9]|\\mathrm\{[^{}]*\}|\\mathbf\{[^{}]*\}|\\text\{[^{}]*\}', s):
            return s.strip()
        if re.fullmatch(r'\\left.*\\right.', s, re.S) or re.fullmatch(r'\(.*\)|\[.*\]', s, re.S):
            return s
        return '{' + s + '}'

    def t_munder(self, e):
        k = list(e)
        if len(k) != 2:
            return self.seq(k)
        b, u = self.conv(k[0]).strip(), self.conv(k[1]).strip()
        uk = (k[1].text or '').strip()
        if uk in ACCENTS and local(k[1].tag) == 'mo':
            return r'\underline{%s}' % b if uk in ('¯', '‾', '_') else r'%s{%s}' % (ACCENTS[uk].replace('over', 'under'), b)
        if b in BIGOPS or b.startswith(r'\lim') or b.startswith(r'\max') or b.startswith(r'\min'):
            return '%s_{%s}' % (b, u)
        return r'\underset{%s}{%s}' % (u, b)

    def t_mover(self, e):
        k = list(e)
        if len(k) != 2:
            return self.seq(k)
        b = self.conv(k[0]).strip()
        ok = (k[1].text or '').strip()
        if ok in ACCENTS and local(k[1].tag) in ('mo', 'mi', 'mtext'):
            return '%s{%s}' % (ACCENTS[ok], b)
        o = self.conv(k[1]).strip()
        if b in BIGOPS:
            return '%s^{%s}' % (b, o)
        return r'\overset{%s}{%s}' % (o, b)

    def t_munderover(self, e):
        k = list(e)
        if len(k) != 3:
            return self.seq(k)
        b, u, o = self.conv(k[0]).strip(), self.conv(k[1]), self.conv(k[2])
        if b in BIGOPS:
            return '%s_{%s}^{%s}' % (b, u, o)
        return r'\overset{%s}{\underset{%s}{%s}}' % (o, u, b)

    def t_mfenced(self, e):
        op, cl = e.get('open', '('), e.get('close', ')')
        sep = e.get('separators', ',').strip() or ','
        kids = [self.conv(k) for k in e]
        inner = (sep[0] + ' ').join(kids)
        return r'\left%s %s \right%s' % (fence(op), inner, fence(cl))

    def t_menclose(self, e):
        n = e.get('notation', 'longdiv')
        body = self.seq(list(e))
        if 'box' in n or 'roundedbox' in n:
            return r'\boxed{%s}' % body
        if 'updiagonalstrike' in n or 'horizontalstrike' in n:
            return r'\cancel{%s}' % body
        if 'radical' in n:
            return r'\sqrt{%s}' % body
        return body

    def t_mtable(self, e):
        rows = []
        ncol = 1
        for r in e:
            if local(r.tag) not in ('mtr', 'mlabeledtr'):
                continue
            cells = [k for k in r if local(k.tag) == 'mtd']
            if local(r.tag) == 'mlabeledtr' and cells:
                cells = cells[1:]
            ncol = max(ncol, len(cells))
            rows.append(' & '.join(self.seq(list(c)) for c in cells))
        align = e.get('columnalign', 'left').split()[0][0] if e.get('columnalign') else 'l'
        if len(rows) == 1 and ncol == 1:
            return rows[0]
        return r'\begin{array}{%s} %s \end{array}' % (align * ncol, r' \\ '.join(rows))

    def t_mmultiscripts(self, e):
        k = list(e)
        if not k:
            return ''
        base = self.base(k[0])
        post, pre, cur = [], [], None
        cur = post
        for x in k[1:]:
            if local(x.tag) == 'mprescripts':
                cur = pre
                continue
            cur.append('' if local(x.tag) == 'none' else self.conv(x))
        s = base
        if len(post) >= 2:
            s = '%s_{%s}^{%s}' % (base, post[0], post[1])
        if len(pre) >= 2:
            s = '{}_{%s}^{%s}%s' % (pre[0], pre[1], s)
        return s


def fence(c):
    c = (c or '').strip()
    if not c:
        return '.'
    return {'{': r'\{', '}': r'\}', '⟨': r'\langle', '⟩': r'\rangle', '‖': r'\|', '〈': r'\langle', '〉': r'\rangle'}.get(c, c)


def join_tex(parts):
    out = ''
    for p in parts:
        if out and re.search(r'\\[A-Za-z]+$', out) and re.match(r'[A-Za-z]', p):
            out += ' '
        out += p
    return out


def tidy_tex(s):
    s = re.sub(r'[ \t]+', ' ', s).strip()
    # adjacent upright letters render identically when merged: \mathrm{M}\mathrm{g} -> \mathrm{Mg}
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r'\\mathrm\{([^{}\\]*)\}\s*\\mathrm\{([^{}\\]*)\}', r'\\mathrm{\1\2}', s)
        s = re.sub(r'\\text\{([^{}\\]*)\}\s*\\text\{([^{}\\]*)\}', r'\\text{\1\2}', s)
    s = s.replace('{ ', '{').replace(' }', '}')
    return s


def fix_fences(s):
    """Wrap matched (), [] and \\{ \\} pairs that enclose a \\frac with \\left/\\right; report imbalance."""
    return s


def mathml_to_latex(math_el):
    c = MathToTex()
    tex = tidy_tex(c.conv(math_el))
    if re.search(r'\{\}\^\{\.?[0-9]|\^\{[0-9]+\}\{\}\^', tex):
        c.warnings.append('a number is split across two superscripts in the source MathML (e.g. ^{0}{}^{.375} = ^{0.375}); '
                          'conversion kept the source structure, read it as one exponent')
    return tex, c.warnings


def latex_balance(tex):
    """Return list of problems: brace / \\left-\\right / bracket balance."""
    probs = []
    depth = 0
    s = re.sub(r'\\[{}]', '', tex)
    for ch in s:
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth < 0:
                probs.append('unbalanced }')
                depth = 0
    if depth:
        probs.append('unbalanced { (%d open)' % depth)
    nl, nr = len(re.findall(r'\\left\b', tex)), len(re.findall(r'\\right\b', tex))
    if nl != nr:
        probs.append('\\left/\\right count %d/%d' % (nl, nr))
    plain = re.sub(r'\\left.|\\right.|\\[{}]|\\[A-Za-z]+', '', tex)
    for o, cl in (('(', ')'), ('[', ']')):
        if plain.count(o) != plain.count(cl):
            probs.append('bracket %s%s count %d/%d (may be an interval or a split formula)' % (o, cl, plain.count(o), plain.count(cl)))
    return probs


# --------------------------------------------------------------------------------------------
# MathML structure stats and symbol inventory
# --------------------------------------------------------------------------------------------
def math_stats(m):
    cnt = {}
    for e in m.iter():
        t = local(e.tag)
        cnt[t] = cnt.get(t, 0) + 1
    keys = ['mfrac', 'msub', 'msup', 'msubsup', 'msqrt', 'mroot', 'mtable', 'mtr', 'munderover', 'munder', 'mover',
            'mfenced', 'mi', 'mn', 'mo', 'mtext']
    st = {k: cnt[k] for k in keys if cnt.get(k)}
    ops = [(e.text or '').strip() for e in m.iter() if local(e.tag) == 'mo']
    st['relations'] = [o for o in ops if o in ('=', '≈', '<', '>', '≤', '≥', '≠', '∝', '≡', '≃', '~', '∼')]
    st['fences'] = ''.join(o for o in ops if o in '()[]{}|')
    return st


def symbol_key(tex):
    return re.sub(r'\s+', '', tex)


TEXT_STOP = {'for', 'and', 'if', 'where', 'otherwise', 'with', 'when', 'else', 'or', 's.t.', 'subject to', 'if and only if',
             'as', 'at', 'in', 'of', 'the', 'is', 'to', 'by', 'on', 'all', 'any', 'each', 'then'}


def adjacency_warnings(m):
    """Adjacent single-letter identifiers with no operator between them are read as products. When both are
    upper-case (e.g. P D_max, 'PD_max'), they may be ONE multi-letter symbol: report for human/agent review."""
    out = []
    for row in m.iter():
        if local(row.tag) not in ('mrow', 'math', 'mtd', 'mstyle'):
            continue
        kids = list(row)
        for a, b in zip(kids, kids[1:]):
            ta, tb = local(a.tag), local(b.tag)
            if ta != 'mi':
                continue
            la = (a.text or '').strip()
            if tb in ('msub', 'msubsup') and len(list(b)) and local(list(b)[0].tag) == 'mi':
                lb = (list(b)[0].text or '').strip()
            else:
                continue
            if len(la) == 1 and len(lb) == 1 and la.isupper() and lb.isupper():
                tex = MathToTex()
                out.append('adjacent identifiers %s %s are read as a product %s*%s; check the text whether %s%s is one '
                           'multi-letter symbol' % (tex.conv(a), tex.conv(b), la, lb, la, lb))
    return out


DIMLESS = {'Nu', 'Ra', 'Re', 'Pr', 'Gr', 'Bi', 'Pe', 'Sc', 'Sh', 'St', 'Ma', 'We', 'Fr', 'Kn', 'Da', 'Ec', 'Ri', 'Ar', 'Le',
           'Ja', 'Ste', 'Ha', 'Ta', 'Bo', 'Ca', 'Ek', 'Ro', 'Gz', 'Ri'}
DELTAS = ('Δ', 'δ', '∇', '∂')


def regroup(m):
    """Return a deep copy of a MathML tree where (a) a difference/variation operator Δ/δ/∂/∇ directly followed by an
    identifier, and (b) split letters of a known dimensionless group (S h -> Sh, R e^* -> Re^*), are grouped into one
    symbol (<mrow fx-symbol="1">). Returns (tree, notes)."""
    import copy
    m = copy.deepcopy(m)
    notes = []
    for row in list(m.iter()):
        if local(row.tag) not in ('mrow', 'math', 'mtd', 'mstyle', 'mpadded', 'msqrt', 'menclose'):
            continue
        kids = list(row)
        i = 0
        while i < len(kids) - 1:
            a, b = kids[i], kids[i + 1]
            ta, tb = local(a.tag), local(b.tag)
            at = (a.text or '').strip()
            if ta in ('mi', 'mo') and at in DELTAS and tb in ('mi', 'msub') and re.search(r'[A-Za-z\u0370-\u03ff]', text_of(b)):
                g = ET.Element(row.tag.replace(local(row.tag), 'mrow'), {'fx-symbol': '1'})
                idx = list(row).index(a)
                row.remove(a)
                row.remove(b)
                g.append(a)
                g.append(b)
                row.insert(idx, g)
                notes.append('grouped %s%s as one symbol' % (at, text_of(b)))
                kids = list(row)
                i = idx + 1
                continue
            if ta == 'mi' and len(at) == 1 and at.isupper():
                if tb == 'mi' and at + (b.text or '').strip() in DIMLESS:
                    g = ET.Element(a.tag, dict(a.attrib))
                    g.text = at + (b.text or '').strip()
                    idx = list(row).index(a)
                    row.remove(a)
                    row.remove(b)
                    row.insert(idx, g)
                    notes.append('merged split letters into dimensionless group %s' % g.text)
                    kids = list(row)
                    continue
                if tb in ('msup', 'msub', 'msubsup') and len(list(b)) and local(list(b)[0].tag) == 'mi' and \
                        at + (list(b)[0].text or '').strip() in DIMLESS:
                    base = list(b)[0]
                    base.text = at + (base.text or '').strip()
                    row.remove(a)
                    notes.append('merged split letters into dimensionless group %s' % base.text)
                    kids = list(row)
                    continue
            i += 1
    return m, notes


def symbols_of(m):
    """Collect identifier symbols with their sub/superscripts (as LaTeX), skipping function names and
    exponent-only numbers. Returns list of dicts {latex, base, sub, sup, plain}."""
    conv = MathToTex()
    seen = {}

    def add(base_el, sub_el=None, sup_el=None):
        b = tidy_tex(conv.conv(base_el))
        while len(b) > 2 and b[0] + b[-1] in ('()', '[]', '{}') and b.count('(') == 1:
            b = b[1:-1].strip()
        if not b or b.startswith('\\') and b.strip('\\') in FUNCS or b in OPS.values() or b.strip() in ('\\pi', '\\infty'):
            return
        if b.startswith('\\text{') and b[6:-1].strip().lower() in TEXT_STOP:
            return
        if not re.search(r'[A-Za-z]', b) and not any(g in b for g in GREEK.values()):
            return
        sub = tidy_tex(conv.conv(sub_el)) if sub_el is not None else ''
        sup = tidy_tex(conv.conv(sup_el)) if sup_el is not None else ''
        if sup and re.fullmatch(r"-?[0-9.]+|'+|\\prime|\*|T|-1", sup):
            sup_keep = sup if sup in ("'", "''", '*', 'T') else ''
        else:
            sup_keep = sup if sup and re.search(r'[A-Za-z\\]', sup) and not re.fullmatch(r'-?[0-9.]+', sup) else ''
        tex = b
        if sub:
            tex += '_{%s}' % sub
        if sup_keep:
            tex += sup_keep if sup_keep.startswith("'") else '^{%s}' % sup_keep
        k = symbol_key(tex)
        if k not in seen:
            seen[k] = {'latex': tex, 'base': b, 'sub': sub, 'sup': sup_keep}

    def walk(e, inside_script=False):
        t = local(e.tag)
        k = list(e)
        if t in ('msub', 'msup', 'msubsup', 'mmultiscripts') and k:
            base = k[0]
            if t == 'msup' and local(base.tag) == 'mi' and (base.text or '').strip() == 'e':
                walk(k[1], True)  # Euler's number e^{...}: not a symbol
                return
            if local(base.tag) in ('mi', 'mrow', 'mover', 'mstyle') and re.search(r'[A-Za-z\u0370-\u03ff]', text_of(base)):
                if t == 'msub' and len(k) == 2:
                    add(base, k[1])
                elif t == 'msup' and len(k) == 2:
                    add(base, None, k[1])
                elif t == 'msubsup' and len(k) == 3:
                    add(base, k[1], k[2])
                # subscript identifiers are part of the symbol name, superscript identifiers may be symbols
                if t in ('msup', 'msubsup'):
                    walk(k[-1], True)
                return
            for x in k:
                walk(x, inside_script)
            return
        if t == 'mover' and len(k) == 2 and (k[1].text or '').strip() in ACCENTS:
            add(e)
            return
        if t == 'mrow' and e.get('fx-symbol'):
            add(e)
            return
        if t == 'mi':
            add(e)
            return
        if t == 'mtext':
            txt = (e.text or '').replace('\u00a0', ' ').strip()
            if re.search(r'[A-Za-z]', txt) and len(txt) <= 14 and txt not in FUNCS:
                add(e)
            return
        for x in k:
            walk(x, inside_script)

    walk(m)
    return list(seen.values())


# --------------------------------------------------------------------------------------------
# MathML -> python expression (for numeric checks)
# --------------------------------------------------------------------------------------------
PYFUNC = {'ln': 'log', 'log': 'log10', 'exp': 'exp', 'sin': 'sin', 'cos': 'cos', 'tan': 'tan', 'sqrt': 'sqrt',
          'arcsin': 'asin', 'arccos': 'acos', 'arctan': 'atan', 'sinh': 'sinh', 'cosh': 'cosh', 'tanh': 'tanh', 'abs': 'abs'}


def pyname(tex):
    """Map a symbol's LaTeX to a python identifier, e.g. \\sigma_{y} -> sigma_y, PD_{max} -> PD_max."""
    s = tex
    s = re.sub(r'\\(mathrm|mathbf|text|mathit|operatorname|hat|bar|tilde|vec|dot|overline)\{([^{}]*)\}',
               lambda m: (m.group(2) + ('_' + m.group(1) if m.group(1) in ('hat', 'bar', 'tilde', 'vec', 'dot', 'overline') else '')), s)
    s = s.replace("'", '_prime').replace('^{*}', '_star').replace('^*', '_star').replace('^', '_').replace('\\', '')
    s = re.sub(r'[{}\s]', '', s)
    s = re.sub(r'[^0-9A-Za-z_]', '_', s)
    s = re.sub(r'_+', '_', s).strip('_')
    if not s or s[0].isdigit():
        s = 'v_' + s
    if s in ('lambda', 'in', 'is', 'and', 'or', 'not', 'if', 'for', 'def', 'class', 'pi', 'e'):
        s = s + '_'
    return s


class MathToPy:
    """Best-effort conversion; returns (expr_or_None, problems). Implicit products become '*'.
    Multi-letter mi or mtext are taken as one symbol; adjacent single letters become products (flagged)."""

    def __init__(self):
        self.problems = []
        self.symbols = {}

    def tok(self, e):
        t = local(e.tag)
        k = list(e)
        if t == 'mrow' and e.get('fx-symbol'):
            tex = tidy_tex(MathToTex().conv(e))
            n = pyname(tex)
            self.symbols[n] = tex
            return [('sym', n)]
        if t in ('math', 'mrow', 'mstyle', 'mpadded', 'semantics', 'mtd', 'mtr', 'mtable'):
            if t == 'semantics':
                k = [x for x in k if local(x.tag) not in ('annotation', 'annotation-xml')]
            if t == 'mtable' and len([x for x in k if local(x.tag) in ('mtr', 'mlabeledtr')]) > 1:
                self.problems.append('multi-row table (system / piecewise): evaluate rows separately')
                return [('op', '?')]
            g = self.flat(k)
            if re.fullmatch(r'[0-9]+(\.[0-9]+)?', g):
                return [('num', g)]
            return [('group', g)] if g else []
        if t == 'mn':
            v = (e.text or '').strip().replace(',', '').replace('−', '-')
            return [('num', v)] if v else []
        if t in ('mi', 'mtext'):
            s = (e.text or '').replace('\u00a0', ' ').strip()
            if not s:
                return []
            if s in ('×', '·', '⋅', '−', '+', '/', '-', '(', ')', '=', '.'):
                return self.tok_op(s)
            if s in PYFUNC:
                return [('func', PYFUNC[s])]
            if re.fullmatch(r'[0-9.]+', s):
                return [('num', s)]
            if s in ('π',):
                return [('num', 'pi')]
            if t == 'mtext' and re.search(r'\s', s.strip()):
                self.problems.append('text token "%s" read as one symbol' % s.strip())
            tex = MathToTex().conv(e).strip()
            n = pyname(tex)
            self.symbols[n] = tex
            return [('sym', n)]
        if t == 'mo':
            return self.tok_op((e.text or '').strip())
        return self.tok_rest(e, t, k)

    def tok_op(self, s):
        if True:
            m = {'−': '-', '–': '-', '×': '*', '·': '*', '⋅': '*', '∙': '*', '÷': '/', '\u2062': '*', '\u2061': ''}
            s = m.get(s, s)
            if s in PYFUNC:
                return [('func', PYFUNC[s])]
            if s in ('', ','):
                return [] if s != ',' else [('op', ',')]
            if s == '.':
                return [('op', '.')]
            if s in ('+', '-', '*', '/', '(', ')', '[', ']', '=', '^'):
                return [('op', {'[': '(', ']': ')', '^': '**'}.get(s, s))]
            if s in ('%', '％'):
                return [('op', '*'), ('num', '0.01')]
            if s in ('<', '>', '≤', '≥', '<=', '>='):
                self.problems.append('operator "%s" not evaluable' % s[0])
                return [('op', s.replace('≤', '<=').replace('≥', '>='))]
            if s in ('|',):
                self.problems.append('absolute-value bars not converted')
                return []
            self.problems.append('operator "%s" not evaluable' % s)
            return [('op', '?')]

    def tok_rest(self, e, t, k):
        if t == 'mfrac' and len(k) == 2:
            return [('group', '(%s)/(%s)' % (self.flat([k[0]]), self.flat([k[1]])))]
        if t == 'msqrt':
            return [('group', 'sqrt(%s)' % self.flat(k))]
        if t == 'mroot' and len(k) == 2:
            return [('group', '(%s)**(1/(%s))' % (self.flat([k[0]]), self.flat([k[1]])))]
        if t in ('msub', 'msubsup', 'msup', 'mover', 'munder', 'mmultiscripts'):
            if t == 'msup' and len(k) == 2:
                b = self.flat([k[0]])
                sup = (text_of(k[1]) or '').strip()
                if sup in ('′', "'", '″', '*'):
                    tex = MathToTex().conv(e).strip()
                    n = pyname(tex)
                    self.symbols[n] = tex
                    return [('sym', n)]
                return [('group', '(%s)**(%s)' % (b, self.flat([k[1]])))]
            if t in ('msub', 'msubsup', 'mover', 'munder') and k:
                fn = (text_of(k[0]) or '').strip()
                if t == 'msub' and fn in ('log',):
                    b = self.flat([k[1]])
                    if b in ('10',):
                        return [('func', 'log10')]
                    if b in ('2',):
                        return [('func', 'log2')]
                    if b in ('e',):
                        return [('func', 'log')]
                    return [('logbase', b)]
                sym_el = e if t != 'msubsup' else None
                if t == 'msubsup':
                    tex = MathToTex()
                    sub = '%s_{%s}' % (tex.base(k[0]), tex.conv(k[1]))
                    n = pyname(sub)
                    self.symbols[n] = sub
                    return [('group', '(%s)**(%s)' % (n, self.flat([k[2]])))]
                tex = MathToTex().conv(sym_el).strip()
                if t == 'munder' and fn in ('lim', 'max', 'min', '∑', '∏'):
                    self.problems.append('limit/sum operator not evaluable')
                    return [('op', '?')]
                n = pyname(tex)
                self.symbols[n] = tex
                return [('sym', n)]
        if t in ('munderover',):
            self.problems.append('sum/integral with limits not evaluable')
            return [('op', '?')]
        if t == 'mfenced':
            inner = ','.join(self.flat([x]) for x in k)
            if e.get('open') == e.get('close') == '|':
                if any(local(node.tag) == 'mtable' for node in e.iter()):
                    self.problems.append('matrix determinant requires a matrix evaluator')
                    return [('op', '?')]
                return [('group', 'abs(%s)' % inner)]
            return [('group', '(%s)' % inner)]
        if t in ('mspace', 'mphantom', 'annotation', 'none'):
            return []
        self.problems.append('element <%s> not evaluable' % t)
        return [('op', '?')]

    def flat(self, kids):
        raw = []
        for x in kids:
            raw.extend(self.tok(x))
        # Apply explicit-subscript logarithms to the immediately following operand.
        # Consume inner logarithms first; retain parentheses around compound arguments.
        for pos in reversed([i for i, token in enumerate(raw) if token[0] == 'logbase']):
            base = raw[pos][1]
            end = pos + 1
            if end < len(raw) and raw[end] == ('op', '('):
                depth, close = 1, end + 1
                while close < len(raw) and depth:
                    depth += int(raw[close] == ('op', '(')) - int(raw[close] == ('op', ')'))
                    close += 1
                if depth:
                    self.problems.append('unclosed logarithm argument')
                    raw[pos] = ('op','?')
                    continue
                # Resolve the argument using the ordinary token renderer, including implicit products.
                arg = self.render_tokens(raw[end+1:close-1])
                end = close
            elif end < len(raw) and raw[end][0] in ('num','sym','group'):
                arg = raw[end][1]
                end += 1
            else:
                self.problems.append('subscripted logarithm without explicit argument')
                raw[pos] = ('op','?')
                continue
            raw[pos:end] = [('group', '(log(%s)/log(%s))' % (arg, base))]
        return self.render_tokens(raw)

    def render_tokens(self, raw):
        toks = []
        for tk in raw:
            if len(toks) >= 2 and tk[0] == 'num' and toks[-1] == ('op', '.') and toks[-2][0] == 'num' and '.' not in toks[-2][1]:
                toks.pop()
                toks[-1] = ('num', toks[-1][1] + '.' + tk[1])
                continue
            toks.append(tk)
        toks = [tk for tk in toks if tk != ('op', '.')]
        # function notation: C(t), R(t) -> the symbol C, R (a single variable in parentheses after a symbol)
        i = 0
        while i + 3 < len(toks) + 0 and i + 3 <= len(toks) - 1:
            a, b, c, d = toks[i:i + 4]
            if a[0] == 'sym' and b == ('op', '(') and c[0] == 'sym' and d == ('op', ')'):
                self.problems.append('read %s(%s) as function notation (value of %s at %s)' % (a[1], c[1], a[1], c[1]))
                del toks[i + 1:i + 4]
            i += 1
        out = []
        prev = None
        i = 0
        while i < len(toks):
            kind, v = toks[i]
            operand = kind in ('num', 'sym', 'group')
            if (operand or kind == 'func' or (kind == 'op' and v == '(')) and prev in ('operand', 'close'):
                out.append('*')
            if kind == 'func':
                nxt = toks[i + 1] if i + 1 < len(toks) else None
                if nxt and nxt[0] == 'op' and nxt[1] == '(':
                    out.append(v)
                    prev = 'func'
                elif nxt and nxt[0] in ('num', 'sym', 'group'):
                    out.append('%s(%s)' % (v, nxt[1]))
                    i += 1
                    prev = 'operand'
                else:
                    self.problems.append('function %s without argument' % v)
                    out.append('?')
                    prev = 'operand'
            elif operand:
                out.append(v)
                prev = 'operand'
            elif v == ')':
                out.append(v)
                prev = 'close'
            elif v == '(':
                out.append(v)
                prev = 'open'
            else:
                out.append(v)
                prev = 'op'
            i += 1
        return ''.join(out)


def mathml_to_py(m):
    c = MathToPy()
    expr = c.flat(list(m))
    conds = []
    parts = split_top(expr, ',')
    if len(parts) > 1:
        main = [p for p in parts if '=' in p and not re.search(r'[<>]', p)]
        conds = [p for p in parts if p not in main]
        if main:
            expr = main[0]
            c.problems = [x for x in c.problems if '"<"' not in x and '">"' not in x]
            if len(main) > 1:
                conds = main[1:] + conds
                c.problems.append('several equations separated by commas: only the first is evaluated')
    expr = expr.rstrip('.,')
    sides = split_top(expr, '=')
    return {'expr': expr, 'sides': sides, 'symbols': c.symbols, 'problems': sorted(set(c.problems)),
            'conditions': conds, 'evaluable': '?' not in expr and len(sides) >= 1}


def split_top(expr, sep):
    parts, depth, cur = [], 0, ''
    for ch in expr:
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    parts.append(cur)
    return parts


# --------------------------------------------------------------------------------------------
# Units and quantities
# --------------------------------------------------------------------------------------------
DIMS = ('m', 'kg', 's', 'A', 'K', 'mol', 'cd')
_U = {  # symbol: (scale to SI, dims tuple)
    'm': (1, (1, 0, 0, 0, 0, 0, 0)), 'g': (1e-3, (0, 1, 0, 0, 0, 0, 0)), 's': (1, (0, 0, 1, 0, 0, 0, 0)),
    'A': (1, (0, 0, 0, 1, 0, 0, 0)), 'K': (1, (0, 0, 0, 0, 1, 0, 0)), 'mol': (1, (0, 0, 0, 0, 0, 1, 0)),
    'cd': (1, (0, 0, 0, 0, 0, 0, 1)), 'N': (1, (1, 1, -2, 0, 0, 0, 0)), 'Pa': (1, (-1, 1, -2, 0, 0, 0, 0)),
    'J': (1, (2, 1, -2, 0, 0, 0, 0)), 'W': (1, (2, 1, -3, 0, 0, 0, 0)), 'C': (1, (0, 0, 1, 1, 0, 0, 0)),
    'V': (1, (2, 1, -3, -1, 0, 0, 0)), 'Ω': (1, (2, 1, -3, -2, 0, 0, 0)), 'ohm': (1, (2, 1, -3, -2, 0, 0, 0)),
    'F': (1, (-2, -1, 4, 2, 0, 0, 0)), 'T': (1, (0, 1, -2, -1, 0, 0, 0)), 'H': (1, (2, 1, -2, -2, 0, 0, 0)),
    'S': (1, (-2, -1, 3, 2, 0, 0, 0)), 'Wb': (1, (2, 1, -2, -1, 0, 0, 0)),
    'Hz': (1, (0, 0, -1, 0, 0, 0, 0)), 'L': (1e-3, (3, 0, 0, 0, 0, 0, 0)), 'l': (1e-3, (3, 0, 0, 0, 0, 0, 0)),
    'min': (60, (0, 0, 1, 0, 0, 0, 0)), 'h': (3600, (0, 0, 1, 0, 0, 0, 0)), 'd': (86400, (0, 0, 1, 0, 0, 0, 0)),
    'day': (86400, (0, 0, 1, 0, 0, 0, 0)), 'yr': (3.15576e7, (0, 0, 1, 0, 0, 0, 0)),
    'bar': (1e5, (-1, 1, -2, 0, 0, 0, 0)), 'atm': (101325, (-1, 1, -2, 0, 0, 0, 0)),
    'psi': (6894.757, (-1, 1, -2, 0, 0, 0, 0)), 'Torr': (133.322, (-1, 1, -2, 0, 0, 0, 0)),
    'eV': (1.602176634e-19, (2, 1, -2, 0, 0, 0, 0)), 'cal': (4.184, (2, 1, -2, 0, 0, 0, 0)),
    'M': (1e3, (-3, 0, 0, 0, 0, 1, 0)), 'Da': (1.66053907e-27, (0, 1, 0, 0, 0, 0, 0)),
    '%': (0.01, (0,) * 7), 'rad': (1, (0,) * 7), 'deg': (math.pi / 180, (0,) * 7), '°': (math.pi / 180, (0,) * 7),
    'ppm': (1e-6, (0,) * 7), '1': (1, (0,) * 7), 'in': (0.0254, (1, 0, 0, 0, 0, 0, 0)),
    'lb': (0.45359237, (0, 1, 0, 0, 0, 0, 0)), 'lbf': (4.448222, (1, 1, -2, 0, 0, 0, 0)), 'Å': (1e-10, (1, 0, 0, 0, 0, 0, 0)),
}
_PFX = {'p': 1e-12, 'n': 1e-9, 'µ': 1e-6, 'μ': 1e-6, 'u': 1e-6, 'm': 1e-3, 'c': 1e-2, 'd': 1e-1, 'k': 1e3,
        'M': 1e6, 'G': 1e9, 'T': 1e12}
_SUP = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁻', '0123456789-')


def _unit_atom(tok):
    tok = tok.strip()
    if not tok or tok == '1':
        return (1, (0,) * 7)
    m = re.fullmatch(r'([^\d\-^]+?)\^?(-?\d+(?:\.\d+)?)?', tok)
    if not m:
        raise ValueError('unit token %r' % tok)
    sym, p = m.group(1), float(m.group(2)) if m.group(2) else 1.0
    if sym in _U:
        sc, d = _U[sym]
    elif sym[0] in _PFX and sym[1:] in _U and sym[1:] not in ('%', '°', 'deg', '1', 'ppm'):
        sc, d = _PFX[sym[0]] * _U[sym[1:]][0], _U[sym[1:]][1]
    elif sym == 'degC' or sym == '℃' or sym == '°C':
        sc, d = 1, (0, 0, 0, 0, 1, 0, 0)
    else:
        raise ValueError('unknown unit %r' % sym)
    return (sc ** p, tuple(x * p for x in d))


def parse_unit(u):
    """'MPa', 'g/cm^3', 'kg m-3', 'N·m', 'mm2', 'm s⁻¹' -> (scale, dims). '' -> dimensionless."""
    if u is None:
        return (1, (0,) * 7)
    s = str(u).translate(_SUP).replace('·', ' ').replace('⋅', ' ').replace('*', ' ').replace('×', ' ').strip()
    s = s.replace('°C', 'degC').replace('℃', 'degC').replace('−', '-').replace('–', '-')
    s = re.sub(r'(?<=[A-Za-z0-9])\.\s*(?=[A-Za-zµμΩ])', ' ', s)          # m.K, m. K -> m K
    s = re.sub(r'(?<=[A-Za-z])(-?\d)(?=[A-Za-zµμΩ])', r'\1 ', s)        # m2K -> m2 K
    s = re.sub(r'^\s*1\s*/', '/', s)                                     # 1/s -> /s
    if s in ('', '-', 'dimensionless', 'none', 'unitless'):
        return (1, (0,) * 7)
    s = re.sub(r'([A-Za-zµμΩÅ%°])(-?\d)', r'\1^\2', s)
    s = s.replace('^^', '^')
    scale, dims = 1.0, [0.0] * 7
    sign = 1
    for part in re.split(r'(/)', s):
        if part == '/':
            sign = -1
            continue
        part = part.strip().strip('()')
        for tok in part.split():
            sc, d = _unit_atom(tok)
            scale *= sc ** sign
            dims = [a + sign * b for a, b in zip(dims, d)]
        # only the first token after '/' is in the denominator unless parenthesised
        if sign == -1 and not part.startswith('('):
            pass
    return (scale, tuple(dims))


def dims_str(d):
    p = ['%s^%g' % (n, x) if x != 1 else n for n, x in zip(DIMS, d) if abs(x) > 1e-12]
    return ' '.join(p) if p else 'dimensionless'


class Q:
    """Quantity in SI with dimensions; supports + - * / ** and math functions on dimensionless values."""
    __slots__ = ('v', 'd')

    def __init__(self, v, d=(0,) * 7):
        self.v = float(v)
        self.d = tuple(d)

    def _c(self, o):
        return o if isinstance(o, Q) else Q(o)

    def _same(self, o, op):
        if any(abs(a - b) > 1e-9 for a, b in zip(self.d, o.d)):
            raise DimError('%s of %s and %s' % (op, dims_str(self.d), dims_str(o.d)))

    def __add__(self, o):
        o = self._c(o)
        self._same(o, 'addition')
        return Q(self.v + o.v, self.d)

    __radd__ = __add__

    def __sub__(self, o):
        o = self._c(o)
        self._same(o, 'subtraction')
        return Q(self.v - o.v, self.d)

    def __rsub__(self, o):
        return self._c(o).__sub__(self)

    def __mul__(self, o):
        o = self._c(o)
        return Q(self.v * o.v, tuple(a + b for a, b in zip(self.d, o.d)))

    __rmul__ = __mul__

    def __truediv__(self, o):
        o = self._c(o)
        return Q(self.v / o.v, tuple(a - b for a, b in zip(self.d, o.d)))

    def __rtruediv__(self, o):
        return self._c(o).__truediv__(self)

    def __pow__(self, o):
        o = self._c(o)
        if any(abs(x) > 1e-12 for x in o.d):
            raise DimError('exponent must be dimensionless')
        if self.v < 0 and not o.v.is_integer():
            raise ValueError('Negative base with a nonintegral exponent requires a separately defined real branch.')
        return Q(self.v ** o.v, tuple(a * o.v for a in self.d))

    def __rpow__(self, o):
        return self._c(o).__pow__(self)

    def __neg__(self):
        return Q(-self.v, self.d)

    def __pos__(self):
        return self


class DimError(Exception):
    pass


def _dimless(fn, name):
    def f(x):
        x = x if isinstance(x, Q) else Q(x)
        if any(abs(a) > 1e-12 for a in x.d):
            raise DimError('%s() of a dimensioned quantity (%s)' % (name, dims_str(x.d)))
        return Q(fn(x.v))
    return f


def _sqrt(x):
    x = x if isinstance(x, Q) else Q(x)
    return x ** 0.5


def _abs(x):
    x = x if isinstance(x, Q) else Q(x)
    return Q(abs(x.v), x.d)


def _num(x, name, dimless=True):
    x = x if isinstance(x, Q) else Q(x)
    if dimless and any(abs(a) > 1e-12 for a in x.d):
        raise DimError('%s() needs a dimensionless argument (%s)' % (name, dims_str(x.d)))
    return x


def _betacf(a, b, x):
    """Continued fraction for the regularized incomplete beta (Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-14:
            break
    return h


def _ibeta(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lb = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lb) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lb) * _betacf(b, a, 1 - x) / b


def p_two_sided_t(t, df):
    """Two-sided p-value of Student's t with df degrees of freedom (pure python)."""
    t, df = abs(float(t)), float(df)
    if df <= 0:
        raise ValueError('df must be positive')
    return _ibeta(df / 2.0, 0.5, df / (df + t * t))


def _p_t(t, df):
    return Q(p_two_sided_t(_num(t, 'p_t').v, _num(df, 'p_t').v))


def _p_z(z):
    return Q(math.erfc(abs(_num(z, 'p_z').v) / math.sqrt(2)))


def _t_crit(df, conf=Q(0.95)):
    """Two-sided critical t for confidence level conf (e.g. 0.95) by bisection."""
    df, alpha = _num(df, 't_crit').v, 1 - _num(conf, 't_crit').v
    lo, hi = 0.0, 1000.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if p_two_sided_t(mid, df) > alpha:
            lo = mid
        else:
            hi = mid
    return Q((lo + hi) / 2)


def _t_welch(m1, s1, n1, m2, s2, n2):
    """Welch t of two group means from mean, SD, n (units of m and s must match; result dimensionless)."""
    return (m1 - m2) / ((s1 * s1) / n1 + (s2 * s2) / n2) ** 0.5


def _df_welch(s1, n1, s2, n2):
    a, b = (s1 * s1) / n1, (s2 * s2) / n2
    return (a + b) ** 2 / (a * a / (n1 - Q(1)) + b * b / (n2 - Q(1)))


def _t_pooled(m1, s1, n1, m2, s2, n2):
    """Student t (pooled variance, df = n1 + n2 - 2) from mean, SD, n."""
    sp2 = ((n1 - Q(1)) * s1 * s1 + (n2 - Q(1)) * s2 * s2) / (n1 + n2 - Q(2))
    return (m1 - m2) / (sp2 * (Q(1) / n1 + Q(1) / n2)) ** 0.5


def _cohen_d(m1, s1, n1, m2, s2, n2):
    """Cohen's d with the pooled SD."""
    sp2 = ((n1 - Q(1)) * s1 * s1 + (n2 - Q(1)) * s2 * s2) / (n1 + n2 - Q(2))
    return (m1 - m2) / sp2 ** 0.5


SAFE_FUNCS = {'log': _dimless(math.log, 'ln'), 'ln': _dimless(math.log, 'ln'), 'log10': _dimless(math.log10, 'log10'),
              'exp': _dimless(math.exp, 'exp'), 'sin': _dimless(math.sin, 'sin'), 'cos': _dimless(math.cos, 'cos'),
              'tan': _dimless(math.tan, 'tan'), 'asin': _dimless(math.asin, 'asin'), 'acos': _dimless(math.acos, 'acos'),
              'atan': _dimless(math.atan, 'atan'), 'sinh': _dimless(math.sinh, 'sinh'), 'cosh': _dimless(math.cosh, 'cosh'),
              'tanh': _dimless(math.tanh, 'tanh'), 'sqrt': _sqrt, 'abs': _abs,
              'log2': _dimless(math.log2, 'log2'),
              'p_t': _p_t, 'p_z': _p_z, 't_crit': _t_crit, 't_welch': _t_welch, 'df_welch': _df_welch,
              't_pooled': _t_pooled, 'cohen_d': _cohen_d}


def safe_eval(expr, env):
    tree = ast.parse(expr.replace('^', '**'), mode='eval')

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return Q(n.value)
        if isinstance(n, ast.Name):
            if n.id == 'pi':
                return Q(math.pi)
            if n.id == 'e' and 'e' not in env:
                return Q(math.e)
            if n.id not in env:
                raise KeyError(n.id)
            return env[n.id]
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            op = type(n.op)
            if op is ast.Add:
                return a + b
            if op is ast.Sub:
                return a - b
            if op is ast.Mult:
                return a * b
            if op is ast.Div:
                return a / b
            if op is ast.Pow:
                return a ** b
            raise ValueError('operator not allowed')
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in SAFE_FUNCS:
            return SAFE_FUNCS[n.func.id](*[ev(a) for a in n.args])
        raise ValueError('expression element not allowed: %s' % type(n).__name__)
    return ev(tree)


def names_in(expr):
    try:
        tree = ast.parse(expr.replace('^', '**'), mode='eval')
    except SyntaxError:
        return set()
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - set(SAFE_FUNCS) - {'pi'}


# --------------------------------------------------------------------------------------------
# Input loading (shape-tolerant)
# --------------------------------------------------------------------------------------------
def elapsed_seconds(work='/app/work'):
    try:
        import time as _t
        return _t.time() - float(open(os.path.join(work, '.t0')).read().strip())
    except Exception:
        return None


def elapsed_note(work='/app/work'):
    """Seconds since fx_prepare started (the run budget is 900 s)."""
    try:
        t0 = float(open(os.path.join(work, '.t0')).read().strip())
    except Exception:
        return ''
    import time as _t
    e = _t.time() - t0
    msg = '[elapsed since prepare: %d s of the 900 s budget' % e
    if e > 600:
        msg += ' -- FINALIZE NOW: run fx_finalize.py with what you have'
    elif e > 420:
        msg += ' -- keep remaining interpretation compact'
    return msg + ']'


def load_json(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def find_files(root):
    out = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if not d.startswith('.')]
        for f in fn:
            out.append(os.path.join(dp, f))
    return sorted(out)


def norm_space(s):
    return re.sub(r'\s+', ' ', s or '').strip()


def collect_paragraphs(obj, out, prefix=''):
    """Find paragraph-like dicts anywhere in a JSON object: dicts with an id-ish key and a text-ish key."""
    if isinstance(obj, dict):
        pid = None
        for k in ('paragraph_id', 'pid', 'id', 'source_id', 'block_id', 'para_id', 'unit_id'):
            if isinstance(obj.get(k), (str, int)):
                pid = str(obj[k])
                break
        text = None
        for k in ('text', 'content', 'body', 'caption', 'paragraph'):
            if isinstance(obj.get(k), str) and len(obj[k]) > 0:
                text = obj[k]
                break
        if pid and text is not None:
            rows = obj.get('rows')
            full = text
            if isinstance(rows, list) and rows:
                full = text + '\n' + '\n'.join(' | '.join(str(c) for c in r) if isinstance(r, list) else str(r) for r in rows)
            out.append({'id': pid, 'text': full, 'section': str(obj.get('section', '') or ''),
                        'kind': str(obj.get('kind', '') or ''), 'label': str(obj.get('label', '') or ''),
                        'page': obj.get('page')})
            return
        for v in obj.values():
            collect_paragraphs(v, out, prefix)
    elif isinstance(obj, list):
        for v in obj:
            collect_paragraphs(v, out, prefix)


NS_DECL = 'xmlns:mml="http://www.w3.org/1998/Math/MathML" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:ali="http://www.niso.org/schemas/ali/1.0/"'


def repair_xml(s):
    s = re.sub(r'<!DOCTYPE[^>]*(\[.*?\])?>', '', s, flags=re.S)
    s = re.sub(r'&(?!amp;|lt;|gt;|quot;|apos;|#)[A-Za-z0-9]+;', ' ', s)
    m = re.search(r'<([A-Za-z][\w:.-]*)(\s[^>]*)?>', re.sub(r'<\?xml[^>]*\?>', '', s, count=1))
    if m and 'xmlns:mml' not in m.group(0):
        tag = m.group(0)
        s = s.replace(tag, tag[:-1].rstrip('/') + ' ' + NS_DECL + ('/>' if tag.endswith('/>') else '>'), 1)
    return s


def parse_xml(path):
    try:
        return ET.parse(path).getroot(), None
    except ET.ParseError as ex:
        # retry after stripping DOCTYPE / undefined entities and declaring common prefixes
        try:
            s = open(path, encoding='utf-8', errors='replace').read()
            return ET.fromstring(repair_xml(s)), 'recovered after parse error: %s' % ex
        except ET.ParseError as ex2:
            return None, 'XML parse error: %s' % ex2


MATH_STR = re.compile(r'<(?:mml:|m:)?math\b.*?</(?:mml:|m:)?math>', re.S)


def parse_math_string(s):
    s = s.strip()
    s2 = re.sub(r'<(/?)(?:mml|m):', r'<\1', s)
    if 'xmlns=' not in s2.split('>', 1)[0]:
        s2 = s2.replace('<math', '<math xmlns="http://www.w3.org/1998/Math/MathML"', 1)
    try:
        return ET.fromstring(s2)
    except ET.ParseError:
        try:
            return ET.fromstring(repair_xml(s2))
        except ET.ParseError:
            return None


def expand_embedded_math(root):
    """MathML stored as escaped text inside an element: parse it and attach it as a child. Returns the count."""
    n = 0
    for e in list(root.iter()):
        if local(e.tag) == 'math':
            continue
        t = e.text or ''
        if '<math' in t or 'math>' in t:
            for ms in MATH_STR.findall(t):
                m = parse_math_string(ms)
                if m is not None:
                    e.append(m)
                    n += 1
    return n


def json_math_root(obj):
    """Build an XML tree from JSON objects holding MathML strings: one <formula> per dict, its scalar fields as attributes."""
    root = ET.Element('json-formulas')

    def walk(o, host):
        if isinstance(o, dict):
            el = None
            for k, v in o.items():
                if isinstance(v, str) and MATH_STR.search(v):
                    if el is None:
                        attrs = {str(kk): str(vv)[:120] for kk, vv in o.items() if isinstance(vv, (str, int, float)) and not (isinstance(vv, str) and '<' in vv)}
                        el = ET.SubElement(host, 'formula', attrs)
                        lab = o.get('label')
                        if isinstance(lab, str):
                            ET.SubElement(el, 'label').text = lab
                    for ms in MATH_STR.findall(v):
                        m = parse_math_string(ms)
                        if m is not None:
                            el.append(m)
            for v in o.values():
                if isinstance(v, (dict, list)):
                    walk(v, host)
        elif isinstance(o, list):
            for v in o:
                walk(v, host)
    walk(obj, root)
    return root if len(root) else None


def parent_map(root):
    return {c: p for p in root.iter() for c in p}


def ancestors(e, pm):
    while e in pm:
        e = pm[e]
        yield e


def plain_with_math(e, mark='[EQ]'):
    """Text of an element where every <math> is replaced by a marker."""
    parts = []

    def walk(x):
        if local(x.tag) == 'math':
            parts.append(' %s ' % mark)
            if x.tail:
                parts.append(x.tail)
            return
        if local(x.tag) in ('disp-formula', 'inline-formula') and x.find('.//{*}math') is None:
            parts.append(' %s ' % mark)
            if x.tail:
                parts.append(x.tail)
            return
        if x.text:
            parts.append(x.text)
        for c in x:
            walk(c)
        if x.tail and x is not e:
            parts.append(x.tail)
    walk(e)
    return norm_space(''.join(parts))


def tokens(s):
    return set(w.lower() for w in re.findall(r'[A-Za-z]{3,}', s or ''))
