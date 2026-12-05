#!/usr/bin/env python3
"""Safety net started by fx_prepare.py: while the run lasts, re-run fx_finalize.py whenever the agent's
interp*.json or calc_results.json change (and parse), so result.json always reflects the latest interpretation even
if the run is cut off before the agent's own finalize call. Stops after --budget seconds or when <work>/.stop exists.

usage: fx_watch.py --work /app/work --out /app/output [--budget 880]
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time


def signature(work):
    sig = []
    for p in sorted(glob.glob(os.path.join(work, 'interp*.json')) + [os.path.join(work, 'calc_results.json')]):
        if p.endswith('interp.template.json') or not os.path.exists(p):
            continue
        st = os.stat(p)
        sig.append((p, st.st_mtime, st.st_size))
    return sig


def all_parse(sig):
    for p, _, _ in sig:
        try:
            with open(p, encoding='utf-8') as f:
                json.load(f)
        except Exception:
            return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--budget', type=float, default=880)
    a = ap.parse_args()
    t0 = time.time()
    try:
        t0 = float(open(os.path.join(a.work, '.t0')).read().strip())
    except Exception:
        pass
    fin = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fx_finalize.py')
    last = signature(a.work)
    with open(os.path.join(a.work, 'watch.log'), 'a') as log:
        while time.time() - t0 < a.budget and not os.path.exists(os.path.join(a.work, '.stop')):
            time.sleep(4)
            sig = signature(a.work)
            if sig != last and sig and all_parse(sig):
                time.sleep(1)
                if signature(a.work) != sig:
                    continue
                last = sig
                r = subprocess.run([sys.executable, fin, '--work', a.work, '--out', a.out, '--quiet'],
                                   capture_output=True, text=True, timeout=60)
                log.write('%.0f s: auto-finalize rc=%d %s\n' % (time.time() - t0, r.returncode, (r.stdout or r.stderr)[:300].replace('\n', ' | ')))
                log.flush()


if __name__ == '__main__':
    main()
