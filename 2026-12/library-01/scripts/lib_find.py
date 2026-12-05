#!/usr/bin/env python3
"""Lookups over the library parsed by lib_open.py. Output is bounded (< 7 KB per call).

  lib_find.py search "query words" [--files F01,F03] [-k 8]   BM25 over chunks (paragraph level, page + section)
  lib_find.py grep "REGEX" [--files F01] [-k 20]              regex over chunks (case-insensitive)
  lib_find.py show CHUNK_ID [CHUNK_ID ...] [--context 1]      full chunk text (+ neighbours)
  lib_find.py page FILE_ID PAGE                               whole page text of a file
  lib_find.py file FILE_ID                                    inventory record (hash, perms, metadata, annotations)
  lib_find.py diff FILE_A FILE_B                              paragraph diff between two files
  lib_find.py annots [FILE_ID]                                annotations extracted from files
  lib_find.py plan [N]                                        plan.template.json, part N (<= 6.5 KB per part)
Several commands can be chained in one bash call with ';'.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import libcore as C  # noqa: E402

LIMIT = 7000


def out(s):
    if len(s) > LIMIT:
        s = s[:LIMIT] + "\n...[cut at 7 KB; narrow the query or use --files]"
    print(s)


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        v = args[i + 1] if i + 1 < len(args) else default
        del args[i:i + 2]
        return v
    return default


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return
    inv = C.jload(os.path.join(C.LIBW, "inventory.json"))
    chunks = C.jload(os.path.join(C.LIBW, "chunks.json"), [])
    if inv is None:
        print("run lib_open.py first")
        return
    fmap = {f["id"]: f for f in inv["files"] if f.get("id")}
    cmd = args.pop(0)
    files = opt(args, "--files")
    allow = set(files.split(",")) if files else None
    k = int(opt(args, "-k", "8"))
    ctx = int(opt(args, "--context", "0"))
    if cmd == "search":
        q = " ".join(args)
        bm = C.BM25(chunks)
        res = C.dedupe_hits(bm.search(q, k=k * 2, allow=allow))[:k]
        L = ["search %r -> %d hits (identical text in duplicate files collapsed)" % (q, len(res))]
        for s, c, also in res:
            f = fmap.get(c["file_id"], {})
            L.append("- %s (%.1f) %s p%s [%s]%s\n  %s" % (c["id"], s, f.get("rel", ""), c["page"], c["section"][:40],
                                                        " same text also in " + ",".join(also) if also else "",
                                                        c["text"][:420]))
        if not res:
            L.append("NO HITS. Try synonyms, the other language, abbreviations, or grep.")
        out("\n".join(L))
    elif cmd == "grep":
        rx = re.compile(" ".join(args), re.I)
        L, n = [], 0
        for c in chunks:
            if allow and c["file_id"] not in allow:
                continue
            m = rx.search(c["text"])
            if m:
                n += 1
                if n <= k:
                    a = max(0, m.start() - 150)
                    L.append("- %s %s p%s [%s]: ...%s..." % (c["id"], fmap.get(c["file_id"], {}).get("rel", ""),
                                                             c["page"], c["section"][:30], c["text"][a:m.end() + 200]))
        out("grep %r: %d chunks%s\n" % (rx.pattern, n, " (showing %d)" % k if n > k else "") + "\n".join(L))
    elif cmd == "show":
        idx = {c["id"]: i for i, c in enumerate(chunks)}
        L = []
        for cid in args:
            if cid not in idx:
                L.append("%s: NOT FOUND" % cid)
                continue
            i = idx[cid]
            for j in range(max(0, i - ctx), min(len(chunks), i + ctx + 1)):
                c = chunks[j]
                if c["file_id"] != chunks[i]["file_id"]:
                    continue
                L.append("[%s] %s p%s section=%r\n%s" % (c["id"], fmap.get(c["file_id"], {}).get("rel", ""),
                                                         c["page"], c["section"], c["text"]))
        out("\n\n".join(L))
    elif cmd == "page":
        pages = C.jload(os.path.join(C.LIBW, "pages.json"), {})
        fid, pn = args[0], int(args[1]) if len(args) > 1 else 1
        p = pages.get(fid, [])
        if not p:
            out("%s has no extracted text" % fid)
        elif pn < 1 or pn > len(p):
            out("%s has %d pages" % (fid, len(p)))
        else:
            out("%s %s page %d/%d:\n%s" % (fid, fmap.get(fid, {}).get("rel", ""), pn, len(p), p[pn - 1]))
    elif cmd == "file":
        L = []
        for fid in args:
            f = dict(fmap.get(fid) or {})
            L.append(json.dumps(f, ensure_ascii=False, indent=1)[:3000])
        out("\n".join(L))
    elif cmd == "diff":
        pages = C.jload(os.path.join(C.LIBW, "pages.json"), {})
        a, b = args[0], args[1]
        d = C.para_diff(pages.get(a, []), pages.get(b, []), limit=12)
        out("diff %s -> %s\n" % (a, b) + json.dumps(d, ensure_ascii=False, indent=1))
    elif cmd == "plan":
        txt = open(os.path.join(C.WORK, "plan.template.json"), encoding="utf-8").read()
        parts, cur = [], ""
        for line in txt.split("\n"):
            if len(cur) + len(line) > 6500 and cur:
                parts.append(cur)
                cur = ""
            cur += line + "\n"
        parts.append(cur)
        n = int(args[0]) if args else 1
        print("plan.template.json part %d/%d (%d chars total)\n" % (n, len(parts), len(txt)) + parts[n - 1][:7000])
        if n < len(parts):
            print("... next: lib_find.py plan %d" % (n + 1))
    elif cmd == "annots":
        L, n = [], 0
        for f in inv["files"]:
            for a in f.get("annotations") or []:
                n += 1
                if args and f.get("id") not in args:
                    continue
                L.append("A%02d %s p%s %s color=%s rect=%s\n  anchored: %s\n  note: %s" % (
                    n, f["id"], a.get("page"), a.get("type"), a.get("color", ""), a.get("rect", ""),
                    (a.get("anchored_text") or "")[:300], (a.get("content") or "")[:300]))
        out("\n".join(L) or "no annotations extracted")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
