#!/usr/bin/env python3
"""Search or show paragraphs across every corpus document (after mdc_prepare.py).

python3 mdc_find.py "regex1|regex2" [--doc D1,D2] [--max 4] [--width 300]   # per-document hits, case-insensitive
python3 mdc_find.py --show D1:P003,D2:p4.2 [--width 1500]                     # print paragraphs by anchor
python3 mdc_find.py --numbers D1 [--grep "<unit>|%"]                            # paragraphs of D1 with numbers+units

Output is capped below ~7.5 KB (agent tools may cut results over 8 KB). Each line: [DOC pid|p.N|section] snippet.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
CAP = 7400


def load(work):
    corpus = json.loads((Path(work) / "corpus.json").read_text())
    docs = {}
    for d in corpus["docs"]:
        p = Path(work) / "docs" / f"{d['doc_id']}.units.json"
        docs[d["doc_id"]] = json.loads(p.read_text()) if p.is_file() else []
    return corpus, docs


def loc(did, u):
    return f"[{did} {u['id']}" + (f"|p.{u['page']}" if u.get("page") else "") + \
        (f"|{u['section'][:24]}" if u.get("section") else "") + "]"


def snippet(text, m, width):
    if len(text) <= width:
        return text
    a = max(0, m.start() - width // 3)
    b = min(len(text), a + width)
    return ("..." if a else "") + text[a:b] + ("..." if b < len(text) else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pattern", nargs="?")
    ap.add_argument("--doc", default="")
    ap.add_argument("--max", type=int, default=4)
    ap.add_argument("--width", type=int, default=300)
    ap.add_argument("--show", default="")
    ap.add_argument("--numbers", default="")
    ap.add_argument("--grep", default="")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    corpus, docs = load(a.work)
    out = []
    if a.show:
        for ref in [x.strip() for x in a.show.split(",") if x.strip()]:
            did, _, pid = ref.partition(":")
            u = next((u for u in docs.get(did, []) if u["id"] == pid), None)
            if u is None:
                cand = [u for u in docs.get(did, []) if u["id"].lower() == pid.lower()]
                u = cand[0] if cand else None
            out.append(f"{loc(did, u)} {u['text'][:a.width if a.width > 300 else 1500]}" if u else
                       f"[{did} {pid}] NOT FOUND (doc ids: {', '.join(docs)})")
    elif a.numbers:
        rx = re.compile(a.grep, re.I) if a.grep else None
        for u in docs.get(a.numbers, []):
            if re.search(r"\d", u["text"]) and (not rx or rx.search(u["text"])) and u["kind"] != "heading":
                m = rx.search(u["text"]) if rx else re.search(r"\d", u["text"])
                out.append(f"{loc(a.numbers, u)} {snippet(u['text'], m, a.width)}")
    elif a.pattern:
        rx = re.compile(a.pattern, re.I)
        sel = [x for x in a.doc.split(",") if x] or list(docs)
        for did in sel:
            hits = [(u, rx.search(u["text"])) for u in docs.get(did, [])]
            hits = [(u, m) for u, m in hits if m]
            if not hits:
                out.append(f"[{did}] no match")
                continue
            for u, m in hits[:a.max]:
                out.append(f"{loc(did, u)} {snippet(u['text'], m, a.width)}")
            if len(hits) > a.max:
                out.append(f"[{did}] +{len(hits) - a.max} more matches (raise --max or narrow the pattern)")
    else:
        ap.print_help()
        return
    txt = "\n".join(out)
    if len(txt) > CAP:
        txt = txt[:CAP] + f"\n... [cut at {CAP} chars: narrow the pattern, use --doc or lower --max/--width]"
    print(txt)


if __name__ == "__main__":
    main()
