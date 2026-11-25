#!/usr/bin/env python3
"""Compact viewer for ingested material (all output is paged).

  show.py --list [--from N --n 40] [--file SUBSTR]   one line per record: id, file, doi, year, lang, flags, title
  show.py --rec R001 [R002 ...]                     full normalised record(s) (abstract included)
  show.py --file <path under /input> [--path a.b[0]] JSON tree with long values clipped (or raw text head)
  show.py --doc D01 [--page 3] [--from-line N --n 80] page-marked full text of a document
  show.py --grep 'regex' [--where docs|records|all]   matching lines with locators (max 40)
  show.py --refs R005                               the Crossref reference list carried by a record
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srclib as S  # noqa: E402


def clip(v, n=160):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + f"...(+{len(s) - n})"


def tree(o, depth=0, maxd=4, out=None, key="$"):
    out = out if out is not None else []
    pad = "  " * depth
    if isinstance(o, dict):
        out.append(f"{pad}{key}: {{{len(o)} keys}}")
        if depth < maxd:
            for k, v in list(o.items())[:40]:
                tree(v, depth + 1, maxd, out, k)
    elif isinstance(o, list):
        out.append(f"{pad}{key}: [{len(o)} items]")
        if depth < maxd:
            for i, v in enumerate(o[:6]):
                tree(v, depth + 1, maxd, out, f"[{i}]")
            if len(o) > 6:
                out.append(f"{pad}  ... {len(o) - 6} more")
    else:
        out.append(f"{pad}{key}: {clip(o)}")
    return out


def getpath(o, p):
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", p.lstrip("$.")):
        if part.startswith("["):
            o = o[int(part[1:-1])]
        else:
            o = o[part]
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--rec", nargs="*")
    ap.add_argument("--file")
    ap.add_argument("--path")
    ap.add_argument("--doc")
    ap.add_argument("--page", type=int)
    ap.add_argument("--grep")
    ap.add_argument("--where", default="all")
    ap.add_argument("--refs")
    ap.add_argument("--from", dest="frm", type=int, default=0)
    ap.add_argument("--from-line", type=int, default=0)
    ap.add_argument("--n", type=int, default=40)
    a = ap.parse_args()
    recs = S.load_json(os.path.join(S.WORK, "records.json"), []) or []
    if a.list:
        rows = [r for r in recs if not a.file or a.file in r.get("source_file", "")]
        for r in rows[a.frm:a.frm + a.n]:
            print(f"{r['rec_id']} {r.get('source_file', '')[-38:]} doi={r.get('doi') or '-'} y={r.get('year')} "
                  f"{r.get('lang_guess', '')} {','.join(r.get('flags', []))} | {S.short(r, 80)}"[:250])
        print(f"-- {min(len(rows), a.frm + a.n)}/{len(rows)} shown; next: --from {a.frm + a.n}")
    if a.rec:
        idx = {r["rec_id"]: r for r in recs}
        for rid in a.rec:
            r = idx.get(rid)
            print(json.dumps(r, ensure_ascii=False, indent=1)[:3000] if r else f"{rid}: not found")
    if a.refs:
        g = S.load_json(os.path.join(S.WORK, "refgraph", a.refs + ".json"))
        if not g:
            print("no reference list for", a.refs)
        else:
            print("citing:", json.dumps(g["citing"], ensure_ascii=False))
            for x in g["references"][a.frm:a.frm + a.n]:
                print(f"{x['rec_id']} doi={x.get('doi') or x.get('doi_raw') or '-'} y={x.get('year')} "
                      f"{','.join(x.get('flags', []))} | {S.short(x, 70)} {clip(x.get('unstructured', ''), 70) if not x.get('title') else ''}"[:240])
            print(f"-- {len(g['references'])} references")
    if a.file:
        p = a.file if a.file.startswith("/") else os.path.join(S.INPUT, a.file)
        if not a.list and os.path.exists(p):
            if p.endswith(".json"):
                o = S.load_json(p)
                if a.path:
                    o = getpath(o, a.path)
                    print(json.dumps(o, ensure_ascii=False, indent=1)[:6000])
                else:
                    print("\n".join(tree(o)[:150]))
            else:
                t = S.read_text(p)
                lines = t.splitlines()
                print("\n".join(lines[a.from_line:a.from_line + a.n])[:6000])
                print(f"-- lines {a.from_line}-{a.from_line + a.n} of {len(lines)}")
    if a.doc:
        t = S.read_text(os.path.join(S.WORK, "docs", a.doc + ".txt"))
        if a.page:
            m = re.search(rf"=== page {a.page} ===\n(.*?)(?=\n=== page |\Z)", t, re.S)
            t = m.group(1) if m else f"page {a.page} not found"
        lines = [ln for ln in t.splitlines() if ln.strip()]
        print("\n".join(lines[a.from_line:a.from_line + a.n])[:6500])
        print(f"-- lines {a.from_line}-{a.from_line + a.n} of {len(lines)}")
    if a.grep:
        rx = re.compile(a.grep, re.I)
        hits = 0
        if a.where in ("all", "docs") and os.path.isdir(os.path.join(S.WORK, "docs")):
            for fn in sorted(os.listdir(os.path.join(S.WORK, "docs"))):
                page = 0
                for ln in S.read_text(os.path.join(S.WORK, "docs", fn)).splitlines():
                    m = re.match(r"=== page (\d+) ===", ln)
                    if m:
                        page = int(m.group(1)); continue
                    if rx.search(ln) and hits < 40:
                        print(f"{fn[:-4]} p{page}: {clip(S.norm_ws(ln), 200)}"); hits += 1
        if a.where in ("all", "records"):
            for r in recs:
                blob = " | ".join(str(r.get(k, "")) for k in ("title", "abstract", "doi", "venue", "authors", "keywords"))
                if rx.search(blob) and hits < 40:
                    m = rx.search(blob)
                    print(f"{r['rec_id']} ({r.get('source_file')}): ...{clip(blob[max(0, m.start() - 60):m.end() + 80], 200)}")
                    hits += 1
        print(f"-- {hits} hits (max 40)")


if __name__ == "__main__":
    main()
