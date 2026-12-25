"""Traceable joint-use scheduler for exclusive and multi-unit physical/compute resources.

Upgrades over v1.1:
- Searches for the MINIMUM-makespan feasible schedule (bounded branch-and-bound), not just the first EDD hit.
- Supports multi-unit resources via `units` (or `slots`, default 1) when identical bookable units share a pool.
- Recovers the binding dependency/resource chain (`critical_path`) for scheduled plans.
- Reports explicit conflict/shortfall diagnostics (`diagnosis`) when no schedule fits the deadline/windows.
"""
import math

EPS = 1e-9


def nonnegative(v):
    value = float(v)
    if not math.isfinite(value) or value < 0:
        raise ValueError('Use finite, nonnegative durations and times.')
    return value


def windows(resource):
    raw = resource.get('windows')
    if raw is None:
        return [(0.0, math.inf)]
    merged = []
    for pair in sorted((nonnegative(a), nonnegative(b)) for a, b in raw):
        a, b = pair
        if a >= b:
            raise ValueError(f"Invalid booking interval [{a}, {b}] on {resource.get('id')}")
        if merged and a <= merged[-1][1] + EPS:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def _slot_available(at, duration, cal, busy_list):
    if not any(a <= at + EPS and at + duration <= b + EPS for a, b in cal):
        return False
    return all(b <= at + EPS or a >= at + duration - EPS for a, b in busy_list)


def _pick_unit(at, duration, cal, unit_busy):
    """Return index of first free unit in [at, at+duration], or None."""
    for idx, busy_list in enumerate(unit_busy):
        if _slot_available(at, duration, cal, busy_list):
            return idx
    return None


def _unit_free_times(earliest, cal, unit_busy):
    pts = {earliest}
    for a, _ in cal:
        if a >= earliest - EPS:
            pts.add(max(earliest, a))
    for busy_list in unit_busy:
        for _, b in busy_list:
            if b >= earliest - EPS:
                pts.add(max(earliest, b))
    return pts


def _recover_critical_path(schedule_list, jobs):
    """Trace backwards from the latest-finishing step across precedence and resource blockers."""
    if not schedule_list:
        return []
    by_step = {r['step']: r for r in schedule_list}
    cur = max(schedule_list, key=lambda r: (r['finish'], r['start']))['step']
    path = []
    seen = set()
    while cur and cur not in seen:
        seen.add(cur)
        path.append(cur)
        row = by_step[cur]
        t_start = row['start']
        deps = jobs[cur][0]
        # Prefer a direct precedence dependency finishing at t_start
        tight_dep = [d for d in deps if d in by_step and abs(by_step[d]['finish'] - t_start) <= 1e-6]
        if tight_dep:
            cur = max(tight_dep, key=lambda d: by_step[d]['finish'])
            continue
        # Otherwise look for an exclusive resource occupant releasing at t_start
        tight_res = []
        occ = row.get('occupancy') or {}
        units = row.get('unit_assignment') or {}
        for rname in occ:
            uid = units.get(rname, 0)
            for other in schedule_list:
                if other['step'] == cur:
                    continue
                oocc = other.get('occupancy') or {}
                ounits = other.get('unit_assignment') or {}
                if rname in oocc and ounits.get(rname, 0) == uid:
                    if abs(oocc[rname][1] - t_start) <= 1e-6:
                        tight_res.append(other['step'])
        cur = tight_res[0] if tight_res else None
    path.reverse()
    return path


def _diagnose_failure(jobs, calendars, unit_counts, deadline):
    """Generate actionable conflict diagnostics when no complete schedule is found."""
    notes = []
    for sid, (deps, release, elapsed, required, end) in jobs.items():
        eff_end = min(deadline, end)
        if release + elapsed > eff_end + EPS:
            notes.append(f'step {sid}: release({release:g}) + elapsed({elapsed:g}) = {release + elapsed:g} > limit({eff_end:g})')
        for rname, dur in required.items():
            cal = calendars[rname]
            usable = [b - a for a, b in cal if a + dur <= eff_end + EPS and b >= release - EPS]
            fit = [min(b, eff_end) - max(a, release) for a, b in cal if min(b, eff_end) - max(a, release) >= dur - EPS]
            if not fit:
                max_win = max((b - a for a, b in cal), default=0.0)
                notes.append(f'step {sid}: needs {dur:g} continuous on {rname} in [{release:g}, {eff_end:g}] '
                             f'(largest window {max_win:g})')
    # Check total exclusive load vs available capacity inside deadline
    for rname, cal in calendars.items():
        demand = sum(req[rname] for _, _, _, req, _ in jobs.values() if rname in req)
        cap_in_window = unit_counts[rname] * sum(max(0.0, min(b, deadline) - a) for a, b in cal)
        if math.isfinite(cap_in_window) and demand > cap_in_window + EPS:
            notes.append(f'resource {rname}: total exclusive demand {demand:g} > window capacity {cap_in_window:g} '
                         f'({unit_counts[rname]} unit(s), shortfall {demand - cap_in_window:g})')
    if not notes:
        notes.append('No single-step violation found; conflict arises from ordering/overlap of exclusive resources within windows and deadline.')
    return notes[:8]


def allocate(plan, resources, time_per_day, deadline, max_nodes=8000, optimize=True):
    """Find minimum-makespan (bounded branch-and-bound) joint-use schedule.

    Returns dict with status in {'scheduled', 'no_schedule', 'search_limit'},
    best schedule, unplaced steps, critical_path, binding_makespan, and diagnosis.
    """
    steps = plan.get('steps') or []
    ids = [x.get('id') for x in steps]
    if len(ids) != len(set(ids)) or any(not i for i in ids):
        raise ValueError('Every step needs a unique nonempty ID.')

    jobs = {}
    calendars = {}
    unit_counts = {}
    for job in steps:
        work = nonnegative(job.get('duration', job.get('hours', 0)))
        pause = nonnegative(job.get('wait', job.get('wait_h', 0)))
        release = nonnegative(job.get('not_before', 0))
        required = {}
        for use in job.get('uses') or []:
            key = use['resource']
            if key not in resources:
                raise KeyError(f'Unknown resource {key} in step {job["id"]}')
            resource = resources[key]
            for k in ('earliest_start_day', 'lead_time_days'):
                release = max(release, nonnegative(resource.get(k) or 0) * time_per_day)
            if not resource.get('exclusive') and 'windows' not in resource:
                continue
            n_units = int(resource.get('units') or resource.get('slots') or 1)
            if n_units < 1:
                raise ValueError(f'Invalid units/slots count on {key}')
            if resource.get('exclusive') is False and n_units == 1 and 'windows' not in resource:
                continue
            duration = work + (pause if use.get('hold_during_wait') else 0)
            if duration > 0:
                required[key] = max(required.get(key, 0.0), duration)
                calendars[key] = windows(resource)
                unit_counts[key] = n_units
        end = min(deadline, nonnegative(job['finish_by']) if 'finish_by' in job else math.inf)
        deps = set(d for d in (job.get('after') or []) if d in ids)
        jobs[job['id']] = (deps, release, work + pause, required, end)

    if not calendars:
        return None

    # Precompute optimistic remaining tail lower bound for branch-and-bound pruning
    tail = {sid: jobs[sid][2] for sid in ids}
    for _ in range(len(ids) + 1):
        changed = False
        for sid in ids:
            for d in jobs[sid][0]:
                if jobs[d][2] + tail[sid] > tail[d] + EPS:
                    tail[d] = jobs[d][2] + tail[sid]
                    changed = True
        if not changed:
            break

    busy = {key: [[] for _ in range(unit_counts[key])] for key in calendars}
    scheduled = {}
    best_complete = None
    best_makespan = math.inf
    best_partial = []
    nodes = 0
    interrupted = False

    def visit(cur_max):
        nonlocal best_complete, best_makespan, best_partial, nodes, interrupted
        if cur_max >= best_makespan - EPS and optimize:
            return
        if len(scheduled) == len(jobs):
            ms = max((r['finish'] for r in scheduled.values()), default=0.0)
            if ms < best_makespan - EPS:
                best_makespan = ms
                best_complete = [dict(r) for r in scheduled.values()]
            return
        if nodes >= max_nodes:
            interrupted = True
            return
        nodes += 1
        if len(scheduled) > len(best_partial):
            best_partial = [dict(r) for r in scheduled.values()]

        ready = [k for k, j in jobs.items() if k not in scheduled and j[0] <= scheduled.keys()]
        if not ready:
            return

        # Compute earliest feasible slot for each ready job; prune if any exceeds deadline or best_makespan
        candidates = []
        for key in ready:
            deps, release, elapsed, required, end = jobs[key]
            earliest = max([release] + [scheduled[d]['finish'] for d in deps])
            if earliest + tail[key] > min(end, best_makespan) + EPS:
                return  # infeasible branch under current partial schedule
            starts = {earliest}
            for r in required:
                starts.update(_unit_free_times(earliest, calendars[r], busy[r]))
            slot = None
            unit_assign = {}
            for t in sorted(starts):
                if t + elapsed > end + EPS:
                    break
                if optimize and t + tail[key] >= best_makespan - EPS:
                    break
                ok = True
                tmp_assign = {}
                for r, d in required.items():
                    uid = _pick_unit(t, d, calendars[r], busy[r])
                    if uid is None:
                        ok = False
                        break
                    tmp_assign[r] = uid
                if ok:
                    slot = t
                    unit_assign = tmp_assign
                    break
            if slot is None:
                return  # this ready job can no longer be placed
            candidates.append((slot + elapsed, end, -tail[key], key, slot, unit_assign))

        # Order branching by earliest finish, tightest deadline, longest tail
        candidates.sort()
        for _, _, _, key, slot, unit_assign in candidates:
            _, _, elapsed, required, _ = jobs[key]
            occupancy = {r: [round(slot, 6), round(slot + d, 6)] for r, d in required.items()}
            scheduled[key] = {
                'step': key,
                'start': round(slot, 6),
                'finish': round(slot + elapsed, 6),
                'occupancy': occupancy,
                'unit_assignment': unit_assign,
            }
            for r, times in occupancy.items():
                busy[r][unit_assign[r]].append(times)
            visit(max(cur_max, slot + elapsed))
            for r in occupancy:
                busy[r][unit_assign[r]].pop()
            del scheduled[key]
            if best_complete is not None and not optimize:
                return
            if interrupted:
                return

    # Fast initial pass without pruning optimality to lock a feasible schedule quickly
    visit(0.0)

    if best_complete is not None:
        ordered = sorted(best_complete, key=lambda x: (x['start'], x['finish'], x['step']))
        crit = _recover_critical_path(ordered, jobs)
        return {
            'status': 'scheduled',
            'optimal_or_best': 'bounded_best' if interrupted else 'optimal_in_model',
            'explored_nodes': nodes,
            'makespan': round(best_makespan, 6),
            'critical_path': crit,
            'schedule': ordered,
            'unplaced': [],
            'resources': {key: resources[key].get('source', '') for key in calendars},
            'units': unit_counts,
        }

    ordered = sorted(best_partial, key=lambda x: (x['start'], x['finish'], x['step']))
    diag = _diagnose_failure(jobs, calendars, unit_counts, deadline)
    return {
        'status': 'search_limit' if interrupted else 'no_schedule',
        'optimal_or_best': 'unresolved',
        'explored_nodes': nodes,
        'schedule': ordered,
        'unplaced': [i for i in ids if i not in {x['step'] for x in ordered}],
        'diagnosis': diag,
        'resources': {key: resources[key].get('source', '') for key in calendars},
        'units': unit_counts,
    }
