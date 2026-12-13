"""Trace the signed contrast of two readings which share a calibration certificate."""
import csv
import json
import math
import sys

from reference_uncertainty import analyze, value


def compare(rows, rules):
    observations=analyze(rows,value(rules['maximum_gap'],True),value(rules['slope_limit'],True))
    lookup={r['sample_row']:r for r in observations}
    results=[]
    for request in rules['contrasts']:
        a=request['before_row']
        b=request['after_row']
        out={'id':request['id'],'before_row':a,'after_row':b,'basis':request['source']}
        results.append(out)
        if a==b or a not in lookup or b not in lookup:
            out.update(status='unresolved',reason='Two distinct input sample rows are required.')
            continue
        before,after=lookup[a],lookup[b]
        if any(r['status']!='estimated' for r in (before,after)):
            out.update(status='unresolved',reason=[before['status'],after['status']])
            continue
        if any(before[k]!=after[k] for k in ('unit','channel','batch','reference_id')):
            out.update(status='unresolved',reason='The batch, channel, unit and reference must match.')
            continue
        if not before['certificate_id'] or before['certificate_id']!=after['certificate_id']:
            out.update(status='unresolved',reason='No documented common calibration certificate.')
            continue
        if before['nominal']!=after['nominal'] or before['u_certificate']!=after['u_certificate']:
            out.update(status='unresolved',reason='Certificate fields disagree between the observed brackets.')
            continue
        if before['time_min']>=after['time_min']:
            out.update(status='unresolved',reason='Sample chronology is not strictly ordered.')
            continue
        if any(rows[k-2].get('saturated','').lower() in ('1','true','yes') for k in (a,b)):
            out.update(status='unresolved',reason='An endpoint is saturated.')
            continue
        weights={}
        for sign,record in [(-1,before),(1,after)]:
            for source,weight in zip(record['reference_rows'],[1-record['right_weight'],record['right_weight']]):
                weights[source]=weights.get(source,0.)-sign*weight
        components={str(line):(coefficient*value(rows[line-2]['u_independent'],True))**2 for line,coefficient in weights.items()}
        sample_var=sum(value(rows[line-2]['u_independent'],True)**2 for line in (a,b))
        u=math.sqrt(sample_var+sum(components.values()))
        delta=after['corrected']-before['corrected']
        k=value(request['coverage_factor'],True)
        lo,hi=delta-k*u,delta+k*u
        limit=value(request['maximum_absolute_change'],True)
        if lo>limit or hi < -limit:
            decision='outside the change limit'
        elif lo>=-limit and hi<=limit:
            decision='within the change limit'
        else:
            decision='uncertainty overlaps the change limit'
        out.update(status='estimated',unit=before['unit'],certificate_id=before['certificate_id'],
                   raw_change=after['raw']-before['raw'],change=delta,standard_uncertainty=u,
                   coverage_factor=k,interval=[lo,hi],maximum_absolute_change=limit,decision=decision,
                   reference_coefficients=weights,reference_variances=components,independent_sample_variance=sample_var,
                   shared_certificate_coefficient=0,interpretation='Paired reading contrast under the supplied additive drift model. No causal mechanism was established.')
    return {'samples':observations,'contrasts':results}


if __name__ == '__main__':
    with open(sys.argv[1],newline='',encoding='utf-8-sig') as f:
        records=list(csv.DictReader(f))
    with open(sys.argv[2], encoding='utf-8') as f:
        settings=json.load(f)
    print(json.dumps(compare(records,settings),ensure_ascii=False,indent=2,allow_nan=False))
