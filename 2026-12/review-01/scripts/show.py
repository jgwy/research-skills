#!/usr/bin/env python3
"""Read the indexed manuscript with stable locators (output stays under ~7 KB per call).

  show.py --toc                          sections with first paragraph id, size and page
  show.py --read [--from PID] [--source SRC]   sequential reading, ~6500 chars per call, prints the next --from id
  show.py --tables                       every table / caption paragraph (raw cells kept)
  show.py --section "Methods"            all paragraphs whose section matches (regex, case-insensitive)
  show.py --pid PID [PID ...]            full paragraphs with numbered sentences (cite as PID#s2)
  show.py --grep "regex" [--refs]        matching sentences across the manuscript (reference list only with --refs)
  show.py --refs [N ...]                 reference-list entries (all, or by number)
  show.py --cites N                      every sentence citing reference N, plus the entry itself
  show.py --scan MODULE                  full detail of one scan.py module (structure, declarations, numbers, stats,
                                         citations, logic, figtab, terms, privacy)
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rvlib import load_corpus, load_json, load_profile, SCAN, norm_ws, split_sentences, pace_line  # noqa: E402

LIMIT = 6500


def numbered(p):
    t = norm_ws(p["text"])
    sp = split_sentences(t)
    if len(sp) <= 1:
        return t
    return " ".join(f"[s{i}] {t[a:b].strip()}" for i, (a, b) in enumerate(sp, 1))


def head(p):
    bits = [p["pid"]]
    if p.get("page"):
        bits.append(f"p.{p['page']}")
    if p.get("section"):
        bits.append(f"§{str(p['section'])[:50]}")
    if p.get("kind") and p["kind"] not in ("paragraph", "pdf_block", "text_block"):
        bits.append(f"({p['kind']})")
    return " ".join(bits)


def emit(chunks):
    out, used = [], 0
    for c in chunks:
        if used + len(c) > LIMIT:
            out.append(f"... output limit reached; continue with a narrower call")
            break
        out.append(c)
        used += len(c) + 1
    print("\n".join(out))


def main():
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return
    c = load_corpus()
    paras = c["paragraphs"]
    src = a[a.index("--source") + 1] if "--source" in a else None
    if src:
        paras = [p for p in paras if p["source_id"] == src]
    if a[0] == "--toc":
        last, rows = None, []
        for p in paras:
            key = (p["source_id"], p.get("section") or "")
            if key != last:
                rows.append([p["source_id"], p.get("section") or "(none)", p["pid"], 0, 0, p.get("page")])
                last = key
            rows[-1][3] += 1
            rows[-1][4] += len(p["text"])
        emit([f"{r[0]} | {r[1][:60]} | from {r[2]} | {r[3]} paras, {r[4]} chars" + (f" | p.{r[5]}" if r[5] else "") for r in rows])
        print(f"total chars={sum(len(p['text']) for p in paras)}; read with --read (sequential) or --section")
    elif a[0] == "--read":
        start = a[a.index("--from") + 1] if "--from" in a else None
        idx = 0
        if start:
            ids = [p["pid"] for p in paras]
            idx = ids.index(start) if start in ids else 0
        out, used, nxt = [], 0, None
        for p in paras[idx:]:
            if p.get("kind") == "reference" and "--with-refs" not in a:
                continue
            s = f"{head(p)}: {numbered(p)}"
            if used + len(s) > LIMIT and out:
                nxt = p["pid"]
                break
            out.append(s)
            used += len(s) + 1
        print("\n".join(out))
        print(f"NEXT: show.py --read --from {nxt}" if nxt else "END of manuscript text (reference list skipped; --refs shows it)")
    elif a[0] == "--tables":
        rx = re.compile(r"^(Table|Tab\.|Fig\.?|Figure)\s*S?\d+|\t|\s\|\s")
        emit([f"{head(p)}: {p['text'][:2500]}" for p in paras if p.get("kind") in ("table", "caption", "figure_caption", "table_caption")
              or rx.search(p["text"][:400])])
    elif a[0] == "--section":
        rx = re.compile(a[1], re.I)
        emit([f"{head(p)}: {numbered(p)}" for p in paras if rx.search(p.get("section") or "")])
    elif a[0] == "--pid":
        idx = {p["pid"]: p for p in c["paragraphs"]}
        chunks = []
        for pid in a[1:]:
            if pid.startswith("--"):
                break
            pid = pid.split("#")[0]
            chunks.append(f"{head(idx[pid])}: {numbered(idx[pid])}" if pid in idx else f"{pid}: NOT FOUND")
        emit(chunks)
    elif a[0] == "--grep":
        rx = re.compile(a[1], re.I)
        chunks = []
        for p in paras:
            if (p.get("kind") == "reference") != ("--refs" in a):
                continue
            t = norm_ws(p["text"])
            for i, (x, y) in enumerate(split_sentences(t), 1):
                if rx.search(t[x:y]):
                    chunks.append(f"{p['pid']}#s{i}: {t[x:y][:400]}")
        emit(chunks or [f"no match for /{a[1]}/ in {'reference list' if '--refs' in a else 'manuscript text'}"])
    elif a[0] in ("--refs", "--cites"):
        scan = load_json(SCAN, {}) or {}
        ents = (scan.get("citations") or {}).get("entries") or []
        if not ents:
            ents = [{"n": i, "pid": p["pid"], "text": norm_ws(p["text"])} for i, p in
                    enumerate([p for p in paras if p.get("kind") == "reference"], 1)]
        nums = {int(x) for x in a[1:] if x.isdigit()}
        if a[0] == "--cites":
            where = ((scan.get("citations") or {}).get("citing_sentences") or {})
            idx = {p["pid"]: p for p in c["paragraphs"]}
            chunks = []
            for n in sorted(nums):
                for e in ents:
                    if e["n"] == n:
                        chunks.append(f"REF {n} ({e['pid']}): {e['text']}")
                for loc in where.get(str(n), []):
                    pid, s = loc.split("#s")
                    t = norm_ws(idx[pid]["text"])
                    sp = split_sentences(t)
                    k = int(s) - 1
                    if 0 <= k < len(sp):
                        chunks.append(f"  cited at {loc}: {t[sp[k][0]:sp[k][1]][:400]}")
            emit(chunks or ["no such reference number"])
        else:
            emit([f"[{e['n']}] {e['pid']}: {e['text']}" for e in ents if not nums or e["n"] in nums])
    elif a[0] == "--scan":
        scan = load_json(SCAN)
        if not scan:
            print("run scan.py first")
            return
        mod = a[1] if len(a) > 1 else ""
        obj = scan.get(mod)
        if obj is None:
            print("modules:", list(scan))
            return
        if mod == "citations":
            obj = {k: v for k, v in obj.items() if k not in ("entries", "citing_sentences")}
        s = json.dumps(obj, ensure_ascii=False, indent=0)
        print(s[:LIMIT] + ("\n... (truncated; use --grep for more)" if len(s) > LIMIT else ""))
    else:
        print(__doc__)


def _blocked():
    """After 420 s without any batch file, reading is blocked until b1 exists (a run with no findings scores nothing)."""
    import glob
    from rvlib import elapsed, FIND_DIR
    e = elapsed()
    return e is not None and e > 420 and not glob.glob(os.path.join(FIND_DIR, "*.json"))


if __name__ == "__main__":
    _p = pace_line()
    if _blocked():
        print("BLOCKED: 420 s have passed and no batch file exists. show.py is disabled until you write "
              "/app/work/findings/b1.json (the findings you already have + a status for every check; "
              "`finalize.py --template` prints the skeleton) and run finalize.py. Do this in your next call.")
        sys.exit(0)
    if _p.startswith("!!!"):
        print(_p)
    main()
    print(_p)
