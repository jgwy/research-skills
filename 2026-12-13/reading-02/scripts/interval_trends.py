"""Derive signed interval comparisons from ordered observations, keeping coordinate evidence."""
import argparse,csv,json,math
from pathlib import Path
from collections import defaultdict


def number(value):
    if isinstance(value,bool) or value is None:return None
    try:x=float(value)
    except (ValueError,TypeError):return None
    return x if math.isfinite(x) else None


def interval_report(points,log_axis=False):
    """points have x, y, locator and optional y_error. Unreadable rows break adjacency."""
    indexed=[]
    for p in points:
        x=number(p.get('x'))
        if x is None:return {'status':'unordered_x','intervals':[]}
        indexed.append((x,p))
    indexed.sort(key=lambda item:item[0])
    if len({x for x,_ in indexed})!=len(indexed):return {'status':'duplicate_x','intervals':[]}
    intervals=[]
    for (x0,a),(x1,b) in zip(indexed,indexed[1:]):
        y0,y1=number(a.get('y')),number(b.get('y'))
        if y0 is None or y1 is None or a.get('segment')!=b.get('segment'):continue
        dy=y1-y0;dx=x1-x0
        e0,e1=number(a.get('y_error')),number(b.get('y_error'))
        error=e0+e1 if e0 is not None and e1 is not None and min(e0,e1)>=0 else None
        log_dx=math.log10(x1/x0) if log_axis and x0>0 and x1>0 else None
        intervals.append({'from_x':x0,'to_x':x1,'from_y':y0,'to_y':y1,'delta_y':dy,
                          'endpoint_error_sum':error,'physical_dx':dx,'dy_per_x':dy/dx,
                          'log10_dx':log_dx,'dy_per_decade':dy/log_dx if log_dx else None,
                          'source_locators':[a.get('locator'),b.get('locator')]})
    result={'status':'measured' if intervals else 'no_adjacent_numeric_points','intervals':intervals}
    for field,denom in [('delta_y',None),('dy_per_x','physical_dx'),('dy_per_decade','log10_dx')]:
        for sign,label in [(-1,'drop'),(1,'rise')]:
            pool=[r for r in intervals if r[field] is not None]
            matching=[r for r in pool if sign*r[field]>0]
            if not matching:continue
            peak=max(sign*r[field] for r in matching)
            def err(r):
                e=r['endpoint_error_sum']
                return (e/(r[denom] if denom else 1)) if e is not None else None
            best=[r for r in matching if math.isclose(sign*r[field],peak,abs_tol=1e-12,rel_tol=1e-9)]
            if len(best)!=1:
                status='tied_point_estimates'
            elif any(err(r) is None for r in pool):
                status='nominal_only'
            else:
                winner=best[0];worst=sign*winner[field]-err(winner)
                status=('separated_at_reading_precision' if worst>0 and all(worst>sign*r[field]+err(r) for r in pool if r is not winner) else 'overlapping_reading_intervals')
            result[f'largest_{label}_{field}']={'ranges':[[r['from_x'],r['to_x']] for r in best],'signed_value':sign*peak,'ordering':status}
    return result


def trace_groups(rows,series,x,y,error,locator,segment,log_axis):
    by_series=defaultdict(list)
    for record in rows:
        by_series[str(record.get(series,'unlabeled'))].append({'x':record.get(x),'y':record.get(y),
            'y_error':record.get(error),'locator':record.get(locator),'segment':record.get(segment)})
    return {label:interval_report(p,log_axis) for label,p in by_series.items()}


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('source',type=Path);cli.add_argument('output',type=Path)
    cli.add_argument('--rows',help='Dot path to a list of observations in JSON, e.g. result.points.')
    cli.add_argument('--series',default='series');cli.add_argument('--x',default='x');cli.add_argument('--y',default='y')
    cli.add_argument('--error',default='y_err');cli.add_argument('--locator',default='pixel_location');cli.add_argument('--segment',default='segment')
    cli.add_argument('--log-x',action='store_true');a=cli.parse_args()
    if a.source.suffix.lower()=='.csv':
        with a.source.open(encoding='utf-8-sig',newline='') as stream:rows=list(csv.DictReader(stream))
    else:
        rows=json.loads(a.source.read_text())
        for key in a.rows.split('.') if a.rows else []:rows=rows[key]
    result=trace_groups(rows,a.series,a.x,a.y,a.error,a.locator,a.segment,a.log_x)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,indent=2)+'\n')
    for name,reading in result.items():
        print(name,reading['status'],[(key, value['ranges'],round(value['signed_value'],5)) for key,value in reading.items() if key.startswith('largest_')])
