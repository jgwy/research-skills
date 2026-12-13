#!/usr/bin/env python3
"""Fact audit before finalizing: print each slide statement next to the closest paper sentence(s) on the pages
that slide cites, so the agent can catch reversed directions, swapped conditions and misplaced numbers.

Usage: audit_claims.py [--plan /app/work/plan.json] [--max 2]
Reads plan.json and /app/work/paper/pages.txt (written by paper_digest.py). Prints, per content slide:
  S<n> <title>
    - <bullet or claim>
        p<page>: <closest sentence>      (shared words/numbers; "NO MATCH" when nothing on the cited pages is close)
Statements in a non-English deck are matched through their numbers, symbols and Latin terms plus the plan's own
`quotes`. The script judges nothing itself: the agent reads each pair and fixes any statement the sentence does not
support. Exit code 0 always; also writes /app/work/claim_audit.json.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
WORK = os.environ.get("SLIDE_WORK", "/app/work")


def arg(name, default=None):
    a = sys.argv
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default


def main():
    from finalize import quote_index, toks, cited_pages, full_numbers  # same index as the evidence map
    plan = json.load(open(arg("--plan", os.path.join(WORK, "plan.json")), encoding="utf-8"))
    k = int(arg("--max", 2))
    idx = quote_index()
    if not idx:
        print("no paper index (run paper_digest.py first); audit skipped")
        return
    allp = sorted(idx)
    report = []
    for n, s in enumerate(plan.get("slides", []), 1):
        if (s.get("role") or "") in ("title", "cover"):
            continue
        pages = cited_pages(s.get("sources")) or allp
        stmts = [s.get("claim") or s.get("title") or ""]
        for b in s.get("bullets") or []:
            if isinstance(b, list):
                stmts += [x.get("text", "") if isinstance(x, dict) else str(x) for x in b]
            else:
                stmts.append(b.get("text", "") if isinstance(b, dict) else str(b))
        tbl = s.get("table")
        print("S%d %s  [cites p.%s]" % (n, (s.get("title") or "")[:90], ",".join(map(str, pages))))
        rows = []
        stmts = [x for x in stmts if x and x.strip()]
        if any(re.search(r"[\u3040-\u9fff\uac00-\ud7af]", x) for x in stmts):
            # deck not in the paper's language: word matching per statement is meaningless; list the sentences on the
            # cited pages closest to the slide as a whole (its terms, symbols, numbers, quotes and notes)
            pool = " ".join(stmts + [str(q.get("quote", "")) for q in (s.get("quotes") or []) if isinstance(q, dict)]
                            + [s.get("notes") or ""])
            w, nums = toks(pool)
            scored = sorted(((len(w & toks(q)[0]) + 2.0 * len(nums & toks(q)[1]), -len(q), p, q)
                             for p in pages for q in idx.get(p, [])), reverse=True)
            for st in stmts:
                print("  - %s" % st[:200])
            print("    closest paper sentences on the cited pages (check each statement above against them):")
            for sc, _, p, q in scored[:max(3, k + 2)]:
                if sc >= 1:
                    print("      p%d: %s" % (p, q[:260]))
            report.append({"slide": n, "pages": pages, "statements": stmts,
                           "sentences": [{"page": p, "sentence": q} for sc, _, p, q in scored[:5] if sc >= 1]})
            continue
        for st in stmts:
            w, nums = toks(st)
            scored = []
            for p in pages:
                for q in idx.get(p, []):
                    qw, qn = toks(q)
                    sc = len(w & qw) + 2.0 * len(nums & qn)
                    if sc > 0:
                        scored.append((sc, -len(q), p, q))
            scored.sort(reverse=True)
            best = [(p, q) for sc, _, p, q in scored[:k] if sc >= 2]
            miss = sorted(full_numbers(st) - set().union(*[full_numbers(q) for _, q in best])) if best else []
            print("  - %s" % st[:200])
            if best:
                for p, q in best:
                    print("      p%d: %s" % (p, q[:260]))
                if miss:
                    print("      numbers not in these sentences: %s" % ", ".join(miss))
            else:
                print("      NO MATCH on the cited pages: check the wording against the paper or cite the right page")
            rows.append({"statement": st, "matches": [{"page": p, "sentence": q} for p, q in best], "numbers_unmatched": miss})
        for qd in s.get("quotes") or []:
            if isinstance(qd, dict):
                print("  quote p%s: %s" % (qd.get("page"), str(qd.get("quote", ""))[:200]))
        if tbl:
            print("  table values are checked by check_deck.py against the extracted tables")
        report.append({"slide": n, "pages": pages, "rows": rows})
    json.dump(report, open(os.path.join(WORK, "claim_audit.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    try:
        import time
        el = time.time() - int(open(os.path.join(WORK, "t0.txt")).read().strip())
        if el > 600:
            print("TIME: %d s since start: fix only a clearly wrong statement, then finalize.py" % el)
    except Exception:  # noqa: BLE001
        pass
    print("\nRead every pair: a statement must say what its sentence says (direction, condition, dataset, which method "
          "wins, units). Fix the plan where it does not, then rebuild once.")


if __name__ == "__main__":
    main()
