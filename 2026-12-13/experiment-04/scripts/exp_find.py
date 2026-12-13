#!/usr/bin/env python3
"""Search or show the extracted inputs with locators.

  exp_find.py "regex" [--file SUBSTR] [--max 12]      search all extracts (case-insensitive)
  exp_find.py --show FILE_SUBSTR [--from N --to M]    print extract lines N..M (line numbers of the extract)
  exp_find.py --page FILE_SUBSTR 3                    print PDF page 3 of that file
Output stays under ~6 KB.
"""
import argparse
import glob
import os
import re

WORK = os.environ.get('EXP_WORK', '/app/work')


def extracts(sub=None):
    fs = sorted(glob.glob(os.path.join(WORK, 'extract', '*.txt')) + glob.glob(os.path.join(WORK, 'tables', '*.csv')))
    if sub:
        s = sub.lower().replace('/', '_')
        fs = [f for f in fs if s in os.path.basename(f).lower()]
    return fs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pattern', nargs='?')
    ap.add_argument('--file')
    ap.add_argument('--max', type=int, default=12)
    ap.add_argument('--show')
    ap.add_argument('--from', dest='frm', type=int, default=1)
    ap.add_argument('--to', type=int, default=0)
    ap.add_argument('--page', nargs=2)
    a = ap.parse_args()
    out = []
    if a.page:
        for f in extracts(a.page[0])[:1]:
            txt = open(f, encoding='utf-8', errors='replace').read()
            m = re.search(r'=== p%s ===\n(.*?)(?:\n=== p\d+ ===|\Z)' % re.escape(a.page[1]), txt, re.S)
            out.append(f'## {os.path.basename(f)} p{a.page[1]}')
            out.append(m.group(1) if m else '(page not found)')
    elif a.show:
        for f in extracts(a.show)[:1]:
            lines = open(f, encoding='utf-8', errors='replace').read().splitlines()
            to = a.to or min(len(lines), a.frm + 80)
            out.append(f'## {os.path.basename(f)} lines {a.frm}-{to} of {len(lines)}')
            out.extend(lines[a.frm - 1:to])
    elif a.pattern:
        rx = re.compile(a.pattern, re.I)
        n = 0
        for f in extracts(a.file):
            lines = open(f, encoding='utf-8', errors='replace').read().splitlines()
            page = None
            hits = []
            for i, ln in enumerate(lines):
                m = re.match(r'=== p(\d+) ===', ln)
                if m:
                    page = m.group(1)
                if rx.search(ln):
                    loc = f'p{page} ' if page else ''
                    hits.append(f'  {loc}#{i + 1}: {ln.strip()[:260]}')
            if hits:
                out.append(f'## {os.path.basename(f)} ({len(hits)} hits)')
                out.extend(hits[:a.max])
                n += 1
        if not out:
            out.append(f'no hits for /{a.pattern}/ (searched {len(extracts(a.file))} extracts)')
    txt = '\n'.join(out)
    if len(txt) > 6500:
        txt = txt[:6400] + '\n... (cut: narrow with --file or --from/--to)'
    print(txt)


if __name__ == '__main__':
    main()
