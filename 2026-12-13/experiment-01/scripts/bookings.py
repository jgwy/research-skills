"""Build a traceable joint-use schedule for explicitly exclusive physical and compute resources."""
import math

EPS = 1e-9


def nonnegative(v):
    value = float(v)
    if not math.isfinite(value) or value < 0:
        raise ValueError('Use finite, nonnegative durations and times.')
    return value


def windows(resource):
    raw=resource.get('windows')
    if raw is None:
        return [(0, math.inf)]
    merged=[]
    for a,b in sorted((nonnegative(a),nonnegative(b)) for a,b in raw):
        if a>=b:
            raise ValueError(f"Invalid booking interval on {resource.get('id')}")
        if merged and a<=merged[-1][1]:
            merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else:
            merged.append((a,b))
    return merged


def allocate(plan, resources, time_per_day, deadline, max_nodes=4000):
    """Earliest-start serial generation, trying several dependency-preserving orders."""
    steps=plan['steps']
    ids=[x['id'] for x in steps]
    if len(ids)!=len(set(ids)) or any(not i for i in ids):
        raise ValueError('Every step needs a unique nonempty ID.')
    jobs={}
    calendars={}
    for job in steps:
        work=nonnegative(job.get('duration',job.get('hours',0)))
        pause=nonnegative(job.get('wait',job.get('wait_h',0)))
        release=nonnegative(job.get('not_before',0))
        required={}
        for use in job.get('uses') or []:
            key=use['resource']
            resource=resources[key]
            for k in ('earliest_start_day','lead_time_days'):
                release=max(release,nonnegative(resource.get(k) or 0)*time_per_day)
            if not resource.get('exclusive') and 'windows' not in resource:
                continue
            if resource.get('exclusive') is False:
                raise ValueError(f'Use a separate ID per bookable unit of {key}.')
            duration=work+(pause if use.get('hold_during_wait') else 0)
            if duration:
                required[key]=max(required.get(key,0),duration)
                calendars[key]=windows(resource)
        end=min(deadline,nonnegative(job['finish_by']) if 'finish_by' in job else math.inf)
        jobs[job['id']]=(set(job.get('after') or []),release,work+pause,required,end)
    if not calendars:
        return None
    busy={key:[] for key in calendars}
    scheduled={}
    best=[]
    nodes=0
    interrupted=False
    def visit():
        nonlocal best,nodes,interrupted
        if len(scheduled)==len(jobs):
            best=list(scheduled.values())
            return True
        if nodes>=max_nodes:
            interrupted=True
            return False
        nodes+=1
        if len(scheduled)>len(best):
            best=list(scheduled.values())
        ready=[key for key,j in jobs.items() if key not in scheduled and j[0]<=scheduled.keys()]
        for key in sorted(ready,key=lambda x:jobs[x][-1]):
            dependencies,release,elapsed,required,end=jobs[key]
            earliest=max([release]+[scheduled[dep]['finish'] for dep in dependencies])
            starts={earliest}
            for resource in required:
                starts.update(a for a,b in calendars[resource] if a>=earliest)
                starts.update(b for a,b in busy[resource] if b>=earliest)
            def available(at,resource,duration):
                return (any(a<=at+EPS and at+duration<=b+EPS for a,b in calendars[resource])
                        and all(b<=at+EPS or a>=at+duration-EPS for a,b in busy[resource]))
            slot=next((t for t in sorted(starts) if t+elapsed<=end+EPS and
                       all(available(t,r,d) for r,d in required.items())),None)
            if slot is None:
                continue
            occupancy={r:[slot,slot+d] for r,d in required.items()}
            scheduled[key]={'step':key,'start':slot,'finish':slot+elapsed,'occupancy':occupancy}
            for r,times in occupancy.items():
                busy[r].append(times)
            if visit():
                return True
            for r in occupancy:
                busy[r].pop()
            del scheduled[key]
            if interrupted:
                return False
        return False
    complete=visit()
    ordered=sorted(best,key=lambda x:(x['start'],x['finish']))
    return {'status':'scheduled' if complete else 'search_limit' if interrupted else 'no_schedule',
            'explored_nodes':nodes, 'schedule':ordered,
            'unplaced':[i for i in ids if i not in {x['step'] for x in ordered}],
            'resources':{key:resources[key].get('source','') for key in calendars}}
