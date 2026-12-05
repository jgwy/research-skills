#!/usr/bin/env python3
"""Print material paragraphs by id (or by a regex search) compactly, so the agent can quote them verbatim.

Usage: python3 r02_show.py EX1-P005 EX1-P004 [--work /app/work] [--max 1200]
       python3 r02_show.py --grep "Fig(ure)?\\.? ?1\\b" [--work /app/work]
Needs WORK/prep.json from r02_prepare.py. Output is capped to ~3.8 KB per call.
"""
import argparse, json, os, re

ap = argparse.ArgumentParser()
ap.add_argument("ids", nargs="*"); ap.add_argument("--work", default="/app/work"); ap.add_argument("--grep")
ap.add_argument("--max", type=int, default=1200)
a = ap.parse_args()
prep = json.load(open(os.path.join(a.work, "prep.json"), encoding="utf-8"))
items = prep["items"]
sel = [it for it in items if it["paragraph_id"] in a.ids]
if a.grep:
    rx = re.compile(a.grep, re.I)
    sel += [it for it in items if rx.search(it["text"] or "") and it not in sel]
out, budget = [], 3800
for it in sel:
    t = " ".join((it["text"] or "").split())
    s = f"[{it['paragraph_id']}] ({it.get('type') or 'para'}) {t[:a.max]}{' ...' if len(t) > a.max else ''}"
    if budget - len(s) < 0:
        out.append(f"... {len(sel) - len(out)} more; narrow the selection"); break
    out.append(s); budget -= len(s)
print("\n".join(out) if out else "no matching paragraphs")
