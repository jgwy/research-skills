#!/usr/bin/env python3
"""Print paragraphs (by id or regex) or formula cards, for verbatim quoting. Output is capped at ~7 KB.

usage: fx_show.py P012 P013          # paragraphs by id (suffix match ok: 'P012' matches 'C01-P012')
       fx_show.py --grep 'thermal \\w+ coefficient'   # paragraphs matching a regex, with the matching sentence
       fx_show.py --formula F03 F04  # formula cards
       fx_show.py --numbers 'MPa|mm'  # sentences with numbers followed by these units
"""
import argparse
import json
import os
import re
import sys

LIMIT = 7000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ids', nargs='*')
    ap.add_argument('--grep')
    ap.add_argument('--formula', nargs='*')
    ap.add_argument('--numbers')
    ap.add_argument('--claims', action='store_true', help='sentences stating percentages, ratios or fold changes (cross-check candidates)')
    ap.add_argument('--work', default='/app/work')
    ap.add_argument('--out', default='/app/output')
    ap.add_argument('--full', action='store_true', help='do not shorten long paragraphs')
    a = ap.parse_args()
    paras = json.load(open(os.path.join(a.work, 'paragraphs.json'), encoding='utf-8'))
    buf = []
    for i in a.ids:
        hit = [p for p in paras if p['id'] == i] or [p for p in paras if p['id'].endswith(i)]
        for p in hit:
            t = p['text'] if a.full else p['text'][:1600]
            buf.append('[%s] (%s) %s' % (p['id'], p.get('section', '')[:40], t))
        if not hit:
            buf.append('[%s] not found' % i)
    if a.grep:
        rx = re.compile(a.grep, re.I)
        for p in paras:
            for s in re.split(r'(?<=[.;])\s+', p['text']):
                if rx.search(s):
                    buf.append('[%s] %s' % (p['id'], s.strip()[:400]))
    if a.numbers:
        rx = re.compile(r'[-−]?\d[\d.,]*\s*(?:±\s*[\d.]+\s*)?(?:%s)\b' % a.numbers)
        for p in paras:
            for s in re.split(r'(?<=[.;])\s+', p['text']):
                if rx.search(s):
                    buf.append('[%s] %s' % (p['id'], s.strip()[:300]))
    if a.claims:
        rx = re.compile(r'\d[\d.,]*\s*%|\b(?:double[ds]?|tripled?|halved?|twice|fold|times (?:higher|lower|larger|smaller|more|less)|'
                        r'increase[ds]? (?:of|by)|decrease[ds]? (?:of|by)|reduc\w+ (?:of|by)|ratio)\b', re.I)
        for p in paras:
            if p.get('kind') in ('table',) or '|' in p['text'][:400]:
                continue
            for s in re.split(r'(?<=[.;])\s+', p['text']):
                if rx.search(s):
                    buf.append('[%s] %s' % (p['id'], s.strip()[:300]))
    for f in a.formula or []:
        path = os.path.join(a.out, 'formulas', f + '.md')
        buf.append(open(path, encoding='utf-8').read() if os.path.exists(path) else '%s: no card' % f)
    s = '\n'.join(buf)
    if len(s) > LIMIT:
        s = s[:LIMIT] + '\n... [cut at %d chars: ask for fewer ids or a narrower regex]' % LIMIT
    print(s)
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fxlib
        print(fxlib.elapsed_note(a.work))
    except Exception:
        pass


if __name__ == '__main__':
    main()
