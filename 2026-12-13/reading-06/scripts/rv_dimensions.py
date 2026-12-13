"""Normalize directly documented scalar units before applying a reproduction tolerance."""
import math
import re

FACTORS={}
for dimension,symbols in {
    'time':{'ns':1e-9,'μs':1e-6,'us':1e-6,'ms':1e-3,'s':1.,'min':60.,'h':3600.},
    'length':{'nm':1e-9,'μm':1e-6,'um':1e-6,'mm':.001,'cm':.01,'m':1.},
    'frequency':{'Hz':1.,'kHz':1e3,'MHz':1e6,'GHz':1e9},
    'pressure':{'Pa':1.,'kPa':1e3,'MPa':1e6},'potential':{'μV':1e-6,'uV':1e-6,'mV':.001,'V':1.},
    'mass':{'mg':.001,'g':1.,'kg':1e3},'energy':{'mJ':.001,'J':1.,'kJ':1e3}
}.items():
    for symbol,factor in symbols.items():FACTORS[symbol]=(dimension,factor)
symbols='|'.join(sorted((re.escape(x) for x in FACTORS),key=len,reverse=True))
QUANTITY=re.compile(r'(?<![\w.])([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*('+symbols+r')(?![\w/])')
SUFFIX=re.compile(r'(?:^|_)('+symbols+r')$')

def operand(side,v):
    declared=side.get('unit')
    if declared:declared=str(declared).strip().replace('µ','μ')
    observed=set()
    if side.get('quote'):
        text=side['quote'].replace('−','-').replace('µ','μ')
        observed={m.group(2) for m in QUANTITY.finditer(text) if math.isclose(float(m.group(1)),v,rel_tol=1e-12,abs_tol=0)}
    elif side.get('run') and side.get('key'):
        m=SUFFIX.search(side['key'])
        if m:observed={m.group(1)}
    if declared and observed and declared not in observed and not any(FACTORS.get(declared) is not None and FACTORS.get(unit)==FACTORS.get(declared) for unit in observed):
        raise ValueError(f"Declared {declared} conflicts with source/key units {sorted(observed)}")
    return declared or (next(iter(observed)) if len(observed)==1 else None)


def convert_comparison(comp, row, tolerance):
    ref,cand=row['reference'],row['candidate']
    ru=operand(comp.get('reference',{}),ref)
    cu=operand(comp.get('candidate',{}),cand)
    tu=tolerance.get('unit')
    if tu:tu=str(tu).strip().replace('µ','μ')
    if not (ru and cu):
        if ru or cu or tu:
            raise ValueError('One operand lacks a source-linked unit for a dimensional comparison.')
        return cand,1.,tolerance.get('abs')
    def scale(src,dst):
        if src==dst:return 1.
        if src not in FACTORS or dst not in FACTORS or FACTORS[src][0]!=FACTORS[dst][0]:
            raise ValueError(f'Cannot compare or convert {src!r} and {dst!r} as the same quantity.')
        return FACTORS[src][1]/FACTORS[dst][1]
    factor=scale(cu,ru)
    atol=tolerance.get('abs')
    if atol is not None and tu:atol*=scale(tu,ru)
    row.update(comparison_unit=ru,candidate_as_reported=cand,candidate_source_unit=cu,
               candidate_unit_factor=factor,tolerance_source_unit=tu or ru,tolerance_abs=atol)
    return cand*factor,abs(factor),atol
