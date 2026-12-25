#!/usr/bin/env python3
"""Dated milestone chain for schedules (calendar or working days). Stdlib only.

  exp_dates.py chain START_DATE "label:+N[wd|d]" "label:+N[wd|d]" ... [--holidays 2027-01-01,2027-05-03] [--end 2027-06-30]
     each step adds N working days (wd, Mon-Fri minus holidays) or N calendar days (d) to the previous milestone;
     a step may also be an absolute date "label:=2027-06-14" (e.g. a fixed delivery date) - the chain continues from
     the LATER of the previous milestone and that date.
  exp_dates.py diff DATE1 DATE2 [--holidays ...]   calendar days and working days between two dates
Prints a table to paste into time_estimate (every date computed, with the rule used); compares the last milestone
with --end (the window end) when given.
"""
import argparse
import datetime as dt
import re


def parse(s):
    return dt.date.fromisoformat(s.strip())


def add_wd(d, n, hol):
    step = 1 if n >= 0 else -1
    left = abs(n)
    while left > 0:
        d += dt.timedelta(days=step)
        if d.weekday() < 5 and d not in hol:
            left -= 1
    return d


def wd_between(a, b, hol):
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        if d.weekday() < 5 and d not in hol:
            n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    c = sp.add_parser('chain')
    c.add_argument('start')
    c.add_argument('steps', nargs='+')
    c.add_argument('--holidays', default='')
    c.add_argument('--end')
    d = sp.add_parser('diff')
    d.add_argument('a')
    d.add_argument('b')
    d.add_argument('--holidays', default='')
    a = ap.parse_args()
    hol = {parse(x) for x in a.holidays.split(',') if x.strip()}
    if a.cmd == 'diff':
        x, y = parse(a.a), parse(a.b)
        print(f'{x} -> {y}: {(y - x).days} calendar days, {wd_between(x, y, hol)} working days (Mon-Fri minus {len(hol)} holidays)')
        return
    cur = parse(a.start)
    print(f'| milestone | rule | date | weekday |\n|---|---|---|---|\n| start | given | {cur} | {cur.strftime("%a")} |')
    for st in a.steps:
        label, _, rule = st.rpartition(':')
        rule = rule.strip()
        if rule.startswith('='):
            fixed = parse(rule[1:])
            new = max(cur, fixed)
            how = f'fixed date {fixed}' + (' (later than previous)' if new == fixed else f' (previous {cur} is later)')
        else:
            m = re.fullmatch(r'\+?(-?\d+)\s*(wd|d)', rule)
            if not m:
                raise SystemExit(f'bad step "{st}": use label:+Nwd, label:+Nd or label:=YYYY-MM-DD')
            n, unit = int(m.group(1)), m.group(2)
            new = add_wd(cur, n, hol) if unit == 'wd' else cur + dt.timedelta(days=n)
            how = f'+{n} {"working" if unit == "wd" else "calendar"} days'
        cur = new
        print(f'| {label} | {how} | {cur} | {cur.strftime("%a")} |')
    if a.end:
        e = parse(a.end)
        late = (cur - e).days
        print(f'\nLast milestone {cur} vs window end {e}: ' + (f'{late} calendar days LATE ({wd_between(e, cur, hol)} working days)'
                                                            if late > 0 else f'fits, {-late} calendar days of slack'))


if __name__ == '__main__':
    main()
