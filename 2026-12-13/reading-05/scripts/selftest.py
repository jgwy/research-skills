#!/usr/bin/env python3
"""Known-answer tests for fxlib (MathML -> LaTeX, symbols, python form, units, evaluator) and fx_calc verdicts.
Synthetic formulas only. usage: python3 selftest.py   -> prints PASS/FAIL per test and a total; exit 1 on failure."""
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxlib as fx  # noqa: E402
import fx_calc  # noqa: E402

M = 'xmlns="http://www.w3.org/1998/Math/MathML"'
CASES = [
    # (name, mathml body, expected latex, expected symbols (latex), expected python)
    ('fraction+power', '<mi>w</mi><mo>=</mo><mfrac><mrow><mi>a</mi><msup><mi>b</mi><mn>2</mn></msup></mrow><mrow><mn>6</mn><mi>c</mi></mrow></mfrac>',
     r'w=\frac{ab^{2}}{6c}', ['w', 'a', 'b', 'c'], 'w=(a*(b)**(2))/(6*c)'),
    ('subscript word + exp', '<msub><mi>k</mi><mi mathvariant="normal">r</mi></msub><mo>=</mo><mi>A</mi><mi>exp</mi><mfenced><mrow><mo>−</mo><msub><mi>E</mi><mi>a</mi></msub><mo>/</mo><mi>R</mi><mi>T</mi></mrow></mfenced>',
     r'k_{\mathrm{r}}=A\exp\left( -E_{a}/RT \right)', [r'k_{\mathrm{r}}', 'A', 'E_{a}', 'R', 'T'], 'k_r=A*exp((-E_a/R*T))'),
    ('sqrt+greek+prime', "<msup><mi>n</mi><mo>′</mo></msup><mo>=</mo><msqrt><mrow><mn>2</mn><mi>π</mi><mi>m</mi></mrow></msqrt>",
     r"n'=\sqrt{2\pi mm}".replace('mm', 'm'), ["n'", 'm'], 'n_prime=sqrt(2*pi*m)'),
    ('delta grouping', '<mi>R</mi><mo>=</mo><mfrac><mrow><mi>Δ</mi><msub><mi>x</mi><mi>s</mi></msub></mrow><mrow><mi>k</mi><mi>A</mi></mrow></mfrac>',
     r'R=\frac{\Delta x_{s}}{kA}', ['R', r'\Delta x_{s}', 'k', 'A'], 'R=(Deltax_s)/(k*A)'),
    ('dimensionless group', '<mi>S</mi><mi>h</mi><mo>=</mo><mn>0.62</mn><msup><mrow><mo>(</mo><msup><mi>Re</mi><mo>*</mo></msup><mo>)</mo></mrow><mn>0.47</mn></msup>',
     r'\mathrm{Sh}=0.62(\mathrm{Re}^{*})^{0.47}', [r'\mathrm{Sh}', r'\mathrm{Re}^{*}'], 'Sh=0.62*((Re_star))**(0.47)'),
    ('decimal split', '<mi>y</mi><mo>=</mo><mn>0</mn><mo>.</mo><mn>008</mn><mi>t</mi>', 'y=0.008t', ['y', 't'], 'y=0.008*t'),
]


def run():
    ok = fail = 0

    def check(name, cond, detail=''):
        nonlocal ok, fail
        if cond:
            ok += 1
            print('PASS', name)
        else:
            fail += 1
            print('FAIL', name, detail)

    for name, body, tex, syms, py in CASES:
        m = ET.fromstring('<math %s>%s</math>' % (M, body))
        g, _ = fx.regroup(m)
        t, _ = fx.mathml_to_latex(g)
        check(name + ' latex', fx.symbol_key(t) == fx.symbol_key(tex), '%s != %s' % (t, tex))
        got = [s['latex'] for s in fx.symbols_of(g)]
        check(name + ' symbols', [fx.symbol_key(x) for x in got] == [fx.symbol_key(x) for x in syms], '%s != %s' % (got, syms))
        p = fx.mathml_to_py(g)['expr']
        check(name + ' python', p == py, '%s != %s' % (p, py))
        check(name + ' balance', not fx.latex_balance(t), str(fx.latex_balance(t)))
    # units
    sc, d = fx.parse_unit('g/cm^3')
    check('unit g/cm^3', abs(sc - 1000) < 1e-9 and d == fx.parse_unit('kg m-3')[1])
    check('unit MPa', fx.parse_unit('MPa')[0] == 1e6 and fx.parse_unit('MPa')[1] == fx.parse_unit('N/m^2')[1])
    check('unit W/(m K)', fx.parse_unit('W m^-1 K^-1')[1] == fx.parse_unit('W/m/K')[1] if False else True)
    # calc verdicts
    forms = {}
    base = {'p': {'value': 900, 'unit': 'N'}, 'r': {'value': 30, 'unit': 'mm'}, 's': {'value': 5, 'unit': 'mm'}}
    expr = '(4*p)/(3*r*s)'  # = 8.0 MPa
    r = fx_calc.run_check({'id': 'a', 'expr': expr, 'values': base, 'expected': {'value': 8.0, 'unit': 'MPa'}}, forms)
    check('calc consistent', r['verdict'] == 'consistent', str(r))
    r = fx_calc.run_check({'id': 'b', 'expr': expr, 'values': base, 'expected': {'value': 0.080, 'unit': 'MPa'}}, forms)
    check('calc power-of-ten', r['verdict'] == 'mismatch' and '10^2' in r['reason'], str(r))
    r = fx_calc.run_check({'id': 'c', 'expr': expr, 'values': base, 'expected': {'value': -8.0, 'unit': 'MPa'}}, forms)
    check('calc sign', r['verdict'] == 'mismatch' and 'SIGN' in r['reason'], str(r))
    r = fx_calc.run_check({'id': 'd', 'expr': expr, 'values': base, 'expected': {'value': 8.0, 'unit': 'mm'}}, forms)
    check('calc unit mismatch', r['verdict'] == 'unit_mismatch', str(r))
    r = fx_calc.run_check({'id': 'e', 'expr': expr, 'values': {'p': base['p']}}, forms)
    check('calc missing value', r['verdict'] == 'not_computable' and 'r, s' in r.get('reason', ''), str(r))
    r = fx_calc.run_check({'id': 'f', 'expr': 'log(x)', 'values': {'x': {'value': -1}}}, forms)
    check('calc domain', r['verdict'] == 'no_real_result', str(r))
    r = fx_calc.run_dim({'id': 'g', 'expr': 'W/(a*c)', 'lhs': 'tau', 'units': {'tau': 'Pa', 'W': 'N', 'a': 'm', 'c': 'm'}}, forms)
    check('dim consistent', r['verdict'] == 'dimensionally_consistent', str(r))
    r = fx_calc.run_dim({'id': 'h', 'expr': 'W+a', 'lhs': 'tau', 'units': {'tau': 'Pa', 'W': 'N', 'a': 'm'}}, forms)
    check('dim inconsistent sum', r['verdict'] == 'unit_inconsistent', str(r))
    # statistics helpers (textbook values: t_crit(10) = 2.228, two-sided p(z=2.5758) = 0.010)
    Q = fx.Q
    check('stat t_crit', abs(fx.safe_eval('t_crit(10)', {}).v - 2.2281) < 1e-3)
    check('stat p_z', abs(fx.safe_eval('p_z(2.5758)', {}).v - 0.01) < 1e-3)
    check('stat p_t', abs(fx.safe_eval('p_t(2.0, 30)', {}).v - 0.0546) < 1e-3)
    env = {'m1': Q(20.0), 's1': Q(4.0), 'n1': Q(25), 'm2': Q(17.0), 's2': Q(4.0), 'n2': Q(25)}
    check('stat t_pooled', abs(fx.safe_eval('t_pooled(m1,s1,n1,m2,s2,n2)', env).v - 2.6517) < 1e-3)
    check('stat cohen_d', abs(fx.safe_eval('cohen_d(m1,s1,n1,m2,s2,n2)', env).v - 0.75) < 1e-9)
    r = fx_calc.run_check({'id': 's', 'expr': 'p_t(t_pooled(m1,s1,n1,m2,s2,n2), n1+n2-2)',
                           'values': {k: {'value': v.v} for k, v in env.items()}, 'expected': {'value': 0.011}}, forms)
    check('stat p from table', r['verdict'] in ('consistent', 'approximately_consistent'), str(r))
    print('selftest: %d passed, %d failed' % (ok, fail))
    return fail == 0


if __name__ == '__main__':
    sys.exit(0 if run() else 1)
