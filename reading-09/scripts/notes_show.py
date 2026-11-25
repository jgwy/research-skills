#!/usr/bin/env python3
"""Print units by anchor id, section or regex, for verbatim quoting (output capped at 3500 chars).

python3 notes_show.py ID [ID ...] [--work /app/work]
python3 notes_show.py --grep "limitation|Table 2" [--work /app/work]
python3 notes_show.py --section S03 [--work /app/work]
"""
import argparse
import json
import re
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("ids", nargs="*")
ap.add_argument("--grep")
ap.add_argument("--section")
ap.add_argument("--work", default="/app/work")
a = ap.parse_args()
units = json.load(open(Path(a.work, "units.json"), encoding="utf-8"))
secs = json.load(open(Path(a.work, "sections.json"), encoding="utf-8"))
out = []
if a.ids:
    want = set(a.ids)
    out = [u for u in units if u["id"] in want or any(u["id"].endswith("-" + w) for w in want)]
if a.section:
    ids = set(next((s["ids"] for s in secs if s["sec_id"] == a.section), []))
    out += [u for u in units if u["id"] in ids]
buf = []
if a.grep:
    rx = re.compile(a.grep, re.I)
    for u in units:
        for m in rx.finditer(u["text"]):
            s, e = max(0, m.start() - 160), min(len(u["text"]), m.end() + 160)
            buf.append(f"[{u['id']}{' p.' + str(u['page']) if u.get('page') else ''}] ...{u['text'][s:e]}...")
for u in out:
    buf.append(f"[{u['id']}{' p.' + str(u['page']) if u.get('page') else ''} {u.get('kind') or ''}] {u['text']}")
txt = "\n".join(buf) or "no match"
print(txt[:3500] + ("\n...[cut: narrow the query]" if len(txt) > 3500 else ""))
