#!/usr/bin/env python3
"""Print material paragraphs verbatim (for quoting) without hitting the 8 KB tool-output cut.
  python3 bk_show.py ID [ID ...]            full text of these paragraph ids (accepts short P012)
  python3 bk_show.py --grep REGEX           ids + 160-char windows of every match (case-insensitive)
  python3 bk_show.py ID --from 3500         continue a long paragraph from character 3500
Output is capped at 3600 characters per call; the cap and the next offset are printed when hit."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bk_lib import render_html_table  # noqa: E402

CAP = 3600


def main():
    args = sys.argv[1:]
    work = "/app/work"
    if "--work" in args:
        i = args.index("--work"); work = args[i + 1]; del args[i:i + 2]
    start = 0
    if "--from" in args:
        i = args.index("--from"); start = int(args[i + 1]); del args[i:i + 2]
    items = json.load(open(os.path.join(work, "material_index.json"), encoding="utf-8"))["paragraphs"]
    out = []
    if args and args[0] == "--grep":
        rx = re.compile(" ".join(args[1:]), re.I)
        for it in items:
            tx = render_html_table(it["text"])
            for m in rx.finditer(tx):
                a, b = max(0, m.start() - 80), min(len(tx), m.end() + 80)
                out.append(f"{it['paragraph_id']} [{it['type']}] ...{tx[a:b]}...")
                if len(out) > 40:
                    break
        if not out:
            out.append("no match")
    else:
        for q in args:
            hits = [it for it in items if it["paragraph_id"] == q or it["paragraph_id"].endswith("-" + q)]
            if not hits:
                out.append(f"{q}: NOT FOUND in material (dangling id)")
            for it in hits:
                t = render_html_table(it["text"])[start:]
                out.append(f"== {it['paragraph_id']} [{it['type']}] section={it['section']} chars={len(it['text'])}\n{t}")
    s = "\n".join(out)
    if len(s) > CAP:
        print(s[:CAP]); print(f"\n[CUT at {CAP} chars; for one long paragraph re-run with --from {start + CAP - 200}]")
    else:
        print(s)


if __name__ == "__main__":
    main()
