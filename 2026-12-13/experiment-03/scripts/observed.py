"""Separate observed settings, technical repeats and unmeasured candidate settings."""
import csv
import math
from collections import defaultdict
from statistics import mean, median, stdev


def coordinate(value):
    if value is None or str(value).strip()=='':
        raise ValueError('Unspecified parameter coordinate')
    try:
        numeric=float(value)
    except (TypeError,ValueError):
        return str(value).strip()
    if not math.isfinite(numeric):
        raise ValueError('Invalid parameter coordinate')
    return numeric


def measured_points(path, names, search, check_expression):
    center=search.get('aggregation','mean')
    if center not in ('mean','median'):
        raise ValueError('Use mean or median for the aggregated response.')
    summarize=mean if center=='mean' else median
    unit=search.get('independent_id')
    response=search.get('response_column','response')
    other=[k['column'] for k in search.get('extra_responses',[]) or []]
    columns=[response,*other]
    groups=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    rejected=[]
    with open(path,encoding='utf-8-sig',newline='') as src:
        table=csv.DictReader(src)
        needed=set(names+columns+([unit] if unit else []))
        if not needed<=set(table.fieldnames or []):
            raise ValueError(f'Missing response-table fields: {sorted(needed-set(table.fieldnames or []))}')
        for line,row in enumerate(table,2):
            try:
                point=tuple(coordinate(row[k]) for k in names)
                if unit and not (row.get(unit) or '').strip():
                    raise ValueError('No independent unit identifier')
                exclusion=next((expr for expr in search.get('exclude_rows',[]) or []
                                if check_expression(expr,row)),None)
                if exclusion:
                    raise ValueError('Excluded by '+exclusion)
            except (TypeError,ValueError) as e:
                rejected.append({'line':line,'reason':str(e)})
                continue
            key=row[unit].strip() if unit else line
            for col in columns:
                try:
                    v=float(row[col])
                    if not math.isfinite(v):
                        raise ValueError('Nonfinite response')
                    groups[point][col][key].append((line,v))
                except (ValueError,TypeError):
                    rejected.append({'line':line,'field':col,'reason':'Missing or nonfinite measurement'})
    output={}
    for point,metrics in groups.items():
        record={}
        for col,units in metrics.items():
            estimates=[summarize([y for _,y in observations]) for observations in units.values()]
            record[col]={'value':summarize(estimates),
                         'source_rows':sorted(i for values in units.values() for i,_ in values),
                         'unit_count':len(units) if unit else None,
                         'count_basis':unit or 'unweighted records, no independence claim',
                         'aggregation':center,
                         'dispersion_sd':stdev(estimates) if len(estimates)>1 else None}
        output[point]=record
    return output,rejected
