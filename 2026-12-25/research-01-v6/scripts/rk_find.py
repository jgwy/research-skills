#!/usr/bin/env python3
"""Search or show paragraphs across every corpus document (after rk_prepare.py).

python3 rk_find.py "regex1|regex2" [--doc D1,D2] [--max 4] [--width 300]   # per-document hits, case-insensitive
python3 rk_find.py --show D1:P003,D2:p4.2 [--width 1500]                     # print paragraphs by anchor
python3 rk_find.py --numbers D1 [--grep "<unit>|%"]                            # paragraphs of D1 with numbers+units
python3 rk_find.py --plan [--max 2]   # run every planned query (synthesis.json sub-questions / search_plan.json) over
                                      # its scope; writes search_runs.json (hits per source) and prints a coverage matrix

Output is capped below ~7.5 KB (tool results over 8 KB are cut). Each line: [DOC pid|p.N|section] snippet.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from outcome_review import salient_rows

sys.dont_write_bytecode = True
CAP = 7400
SHOWN = set()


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
    ap.add_argument("--plan", nargs="?", const="auto", default="")
    ap.add_argument("--force", action="store_true", help="re-print paragraphs even if shown earlier")
    ap.add_argument("--work", default="/app/work")
    a = ap.parse_args()
    corpus, docs = load(a.work)
    try:
        for x in json.loads((Path(a.work) / "tool_log.json").read_text()):
            for r_ in str((x.get("args") or {}).get("show") or "").split(","):
                if r_.strip():
                    SHOWN.add(r_.strip())
    except Exception:
        pass
    out = []
    if a.plan:
        return run_plan(a, docs)
    if a.show:
        for ref in [x.strip() for x in a.show.split(",") if x.strip()]:
            did, _, pid = ref.partition(":")
            u = next((u for u in docs.get(did, []) if u["id"] == pid), None)
            if u is None:
                cand = [u for u in docs.get(did, []) if u["id"].lower() == pid.lower()]
                u = cand[0] if cand else None
            seen = (ref in SHOWN) and not a.force
            out.append((f"{loc(did, u)} (already shown earlier; cite it from your notes) " + u['text'][:300] if seen else
                        f"{loc(did, u)} {u['text'][:a.width if a.width > 300 else 1500]}") if u else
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
    try:
        lp = Path(a.work) / "tool_log.json"
        rows = json.loads(lp.read_text()) if lp.is_file() else []
        import time
        nh = sum(1 for x in out if not x.endswith("no match") and "NOT FOUND" not in x)
        rows.append({"step": len(rows) + 1, "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                     "tool": "rk_find.py", "args": {k: v for k, v in vars(a).items() if v and k != "work"},
                     "result": f"{nh} lines returned" + (" (empty: no paragraph matched)" if nh == 0 else "")})
        lp.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    except Exception:
        pass
    if len(txt) > CAP:
        txt = txt[:CAP] + f"\n... [cut at {CAP} chars: narrow the pattern, use --doc or lower --max/--width]"
    print(txt + time_note(a.work, corpus))


def time_note(work, corpus):
    """Clock line after every call: the run has 900 s; reading must stop in time to write the deliverables."""
    import time
    try:
        el = time.time() - float((corpus.get("meta") or corpus).get("started_epoch") or time.time())
    except Exception:
        return ""
    if el > 540:
        return (f"\n[clock {el:.0f} s of 900] STOP READING NOW: write evidence.json and synthesis.json from what you "
                "have and run rk_finalize.py; a smaller finished synthesis beats an unfinished one.")
    if el > 400:
        return f"\n[clock {el:.0f} s of 900] at most 1-2 more look-ups, then write evidence.json and synthesis.json."
    return f"\n[clock {el:.0f} s of 900]"


def plan_queries(work, plan_arg):
    """Planned searches: [(id, regex, scope string)] from search_plan.json, else synthesis.json sub-questions
    (search.query/scope), search_strings (local_regex/regex) or themes (query)."""
    w = Path(work)
    cands = [Path(plan_arg)] if plan_arg not in ("", "auto") else [w / "search_plan.json", w / "synthesis.json"]
    for p in cands:
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text())
        except Exception as e:
            print(f"cannot read {p}: {e}")
            continue
        items = d if isinstance(d, list) else (d.get("subquestions") or d.get("queries") or d.get("search_plan") or
                                                d.get("search_strings") or d.get("themes") or [])
        out = []
        for i, x in enumerate(items if isinstance(items, list) else []):
            if not isinstance(x, dict):
                continue
            srch = x.get("search") if isinstance(x.get("search"), dict) else {}
            q = srch.get("query") or srch.get("regex") or x.get("local_regex") or x.get("regex") or x.get("query") or \
                (x.get("search") if isinstance(x.get("search"), str) else "")
            if q:
                out.append((str(x.get("id") or x.get("subquestion") or x.get("database") or f"Q{i + 1}"), str(q),
                            str(srch.get("scope") or x.get("scope") or ""),
                            {k: x.get(k) or srch.get(k) for k in ("topic", "depends_on", "stop_rule") if x.get(k) or srch.get(k)}))
        if out:
            return out, p.name
    return [], ""


def run_plan(a, docs):
    import time
    qs, origin = plan_queries(a.work, a.plan)
    if not qs:
        print("no planned queries found: write synthesis.json subquestions with search.query (regex) first, "
              "or /app/work/search_plan.json = [{\"id\":\"Q1\",\"query\":\"regex\",\"scope\":\"S1,S2 or all\"}]")
        return
    runs, lines, matrix = [], [], []
    ids = list(docs)
    for qid, q, scope, extra in qs:
        try:
            rx = re.compile(q, re.I)
            err = ""
        except re.error as e:
            rx, err = re.compile(re.escape(q), re.I), f"invalid regex ({e}); searched as literal text"
        named = [d for d in ids if re.search(r"(?<![\w-])" + re.escape(d) + r"(?![\w-])", scope, re.I)]
        scope_fallback = bool(scope and scope.strip().lower() not in ("all", "all sources", "*") and not named)
        sel = named or ids
        hits = {}
        top = []
        tables = []
        for did in sel:
            hs = [u for u in docs.get(did, []) if rx.search(u["text"])]
            hits[did] = len(hs)
            for u in hs[:a.max]:
                top.append(f"{did}:{u['id']}")
            candidates = sorted(salient_rows(docs.get(did,[]),rx),key=lambda x:x[:2])
            if candidates and candidates[0][0]==0:
                _,_,u,context = candidates[0]
                tables.append((f"{did}:{u['id']}",context))
        empty = [d for d in sel if not hits[d]]
        runs.append({"id": qid, **extra, "query": q, "scope": scope or "all sources", "sources_searched": sel,
                     "scope_fallback": scope_fallback,
                     "hits_by_source": hits, "total_hits": sum(hits.values()),
                     "sources_with_hits": [d for d in sel if hits[d]], "sources_without_hits": empty,
                     "top_anchors": top[:12], "note": (err + ("; " if err else "") + ("scope unmatched; fell back to all sources" if scope_fallback else "")), "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        matrix.append((qid, hits))
        lines.append(f"{qid} /{q[:70]}/ scope={len(sel)} src: " +
                     " ".join(f"{d}:{hits[d]}" for d in sel if hits[d]) +
                     (f" | 0 hits: {','.join(empty)}" if empty else "") +
                     (" | scope_fallback=all" if scope_fallback else "") + (f" | {err}" if err else ""))
        if tables:
            lines.append("   Table or caption leads across sources: "+", ".join(loc for loc,_ in tables))
            for ref,excerpt in tables[:6]:
                lines.append(f"   {ref} | {excerpt[:220]}")
        for ref in top[:2]:
            did, _, pid = ref.partition(":")
            u = next(u for u in docs[did] if u["id"] == pid)
            m = rx.search(u["text"])
            lines.append(f"   {loc(did, u)} {snippet(u['text'], m, 160)}")
    w = Path(a.work)
    (w / "search_runs.json").write_text(json.dumps({"origin": origin, "runs": runs}, ensure_ascii=False, indent=1))
    try:
        lp = w / "tool_log.json"
        rows = json.loads(lp.read_text()) if lp.is_file() else []
        for r in runs:
            rows.append({"step": len(rows) + 1, "time_utc": r["time_utc"], "tool": "rk_find.py --plan",
                         "args": {"id": r["id"], "pattern": r["query"], "scope": r["scope"]},
                         "result": f"{r['total_hits']} paragraphs in {len(r['sources_with_hits'])}/{len(r['sources_searched'])} sources"
                                   + (" (empty)" if not r["total_hits"] else "")})
        lp.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    except Exception:
        pass
    txt = f"plan from {origin}: {len(runs)} queries run -> /app/work/search_runs.json (finalize adds the coverage matrix)\n" + "\n".join(lines)
    if len(txt) > CAP:
        txt = txt[:CAP] + "\n... [cut: read single paragraphs with --show]"
    print(txt + time_note(a.work, json.loads((Path(a.work) / "corpus.json").read_text())))


if __name__ == "__main__":
    main()
