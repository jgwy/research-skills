"""Interpolate reference offsets in time and propagate independent and shared uncertainty."""
import csv
import json
import math
import sys
from bisect import bisect_left
from collections import defaultdict


def value(s, positive=False):
    x = float(s)
    if not math.isfinite(x) or (positive and x <= 0):
        raise ValueError("Expected finite value (positive standard uncertainty or limit)")
    return x


def analyze(rows, maximum_gap, slope_limit):
    references, samples = defaultdict(dict), []
    ties = defaultdict(list)
    saturated=set()
    for line, row in enumerate(rows, 2):
        if row.get("saturated","").strip().lower() in ("true","yes","1"):
            saturated.add(line)
        key = (row['batch'], row['channel'], row['unit'], row['reference_id'])
        if not all(key):
            raise ValueError(f"Missing reference identity or acquisition context at row {line}")
        t, reading = value(row['time_min']), value(row['reading'])
        u = value(row['u_independent'], True)
        if row['role'] == 'reference':
            if t in references[key]:
                ties[(key,t)].append(line)
                continue
            references[key][t] = (reading - value(row['nominal']), u, value(row['u_certificate'], True), line, row.get('certificate_id','').strip(), value(row['nominal']))
        elif row['role'] == 'sample':
            samples.append((key,t,reading,u,line,(row.get('certificate_id') or '').strip()))
        else:
            raise ValueError(f"Undefined role at row {line}")
    out = []
    for key,t,raw,u,line,expected_certificate in samples:
        r = references[key]
        times = sorted(r)
        k = bisect_left(times,t)
        record = dict(sample_row=line, time_min=t, raw=raw, unit=key[2],batch=key[0],channel=key[1],reference_id=key[3])
        out.append(record)
        if k < len(times) and times[k] == t:
            a = b = t
        elif 0 < k < len(times):
            a,b = times[k-1:k+1]
        else:
            record.update(status='outside reference span')
            continue
        v0,u0,c0,j0,id0,nom0 = r[a]
        v1,u1,c1,j1,id1,nom1 = r[b]
        record.update(reference_rows=[j0, j1], span_min=b-a)
        tied = sorted({row_id for ref_time in (a,b) if (key,ref_time) in ties
                       for row_id in [r[ref_time][3],*ties[(key,ref_time)]]})
        if tied:
            record.update(status="ambiguous reference at recorded timestamp", ambiguous_reference_rows=tied)
            continue
        if saturated.intersection((line,j0,j1)):
            record.update(status='sample or calibration reading saturated')
            continue
        if id0!=id1:
            record.update(status='reference certificate changed within bracket')
            continue
        if expected_certificate and expected_certificate!=id0:
            record.update(status='sample and reference certificate identities disagree')
            continue
        if nom0!=nom1:
            record.update(status='reference nominal changed within bracket')
            continue
        if c0 != c1:
            record.update(status='inconsistent certificate uncertainty')
            continue
        if b-a > maximum_gap:
            record.update(status='exceeds supported interpolation span')
            continue
        slope = (v1-v0)/(b-a) if b>a else None
        if slope is not None and abs(slope)>slope_limit:
            record.update(status='reference drift exceeds model limit', reference_slope=slope)
            continue
        w = (t-a)/(b-a) if b>a else 0.0
        shift = (1-w)*v0 + w*v1
        uc = math.sqrt(u*u + c0*c0 + ((1-w)*u0)**2 + (w*u1)**2)
        record.update(status='estimated', interpolated_bias=shift, corrected=raw-shift, combined_standard_uncertainty=uc, right_weight=w, certificate_id=id0, nominal=nom0, u_certificate=c0)
    return out


if __name__ == "__main__":
    with open(sys.argv[1], newline='', encoding='utf-8-sig') as f:
        print(json.dumps(analyze(csv.DictReader(f),value(sys.argv[2],True),value(sys.argv[3],True)), indent=2))
