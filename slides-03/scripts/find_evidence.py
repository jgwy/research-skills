#!/usr/bin/env python3
"""Find quotable source sentences: prints each matching sentence (whitespace-normalised, hyphenation joined)
with its source id and page, ready to paste into plan.json as a verbatim `quote` + `loc`.

Every printed sentence gets a stable id (E1, E2, ...) stored in /app/work/evidence_pool.json; plan.json and qa.json
may cite evidence by id ("evidence": ["E3", "E7"]) and check_plan.py expands the ids into full quotes.

Usage: python3 find_evidence.py "term1" ["term2" ...] [--any] [--max 8]
All terms must occur in the sentence (case-insensitive) unless --any is given. One call can take several
queries separated by " ;; " in a single argument, e.g. "error rate ;; baseline ;; Table 2".
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def sentences(page):
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", page)
    t = re.sub(r"\s+", " ", t)
    return [s.strip() for s in C.split_sentences(t, r"(?<=[.!?。；;])\s+(?=[A-Z0-9\u4e00-\u9fff(\[\u2217\u2020\u2021*])") if len(s.strip()) > 20]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    any_mode = "--any" in sys.argv
    mx = 8
    if "--max" in sys.argv:
        try:
            mx = int(sys.argv[sys.argv.index("--max") + 1])
            args = [a for a in args if a != str(mx)]
        except Exception:
            pass
    work = Path(__import__("os").environ.get("TALK_WORK", "/app/work"))
    insp = C.load_json(str(work / "inspect.json"), {}) or {}
    pool_path = work / "evidence_pool.json"
    pool = C.load_json(str(pool_path), {}) or {}
    by_text = {v["quote"]: k for k, v in pool.items()}
    texts = C.source_texts(insp)
    queries = []
    for a in args:
        queries += [q.strip() for q in a.split(";;") if q.strip()]
    if len(queries) > 1 and len(args) > 1 and not any(";;" in a for a in args):
        queries = [" ".join(args)]  # several plain terms = one AND query
    for q in queries or [""]:
        terms = [t.lower() for t in q.split()] if q else []
        print(f"## query: {q}")
        n = 0
        lab = C.label_pattern(q)
        for sid, pages in (texts.items() if lab else []):
            # figure/table query: the caption first, then prose sentences that cite the label
            for i, pg in enumerate(pages, 1):
                for m in re.finditer(r"(?mi)^[ \t]*(" + lab.pattern[4:] + r")\s*[.:：|]", pg):
                    cap = re.sub(r"\s+", " ", re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", pg[m.start(1):m.start(1) + 600].split("\n\n")[0])).strip()
                    nxt = re.search(r"\s(?:FIG(?:URE)?|Fig(?:ure)?|TABLE|Table|图|表)\.?\s*[A-Z]?\d+[a-z]?\s*[.:：|]", cap[6:])
                    if nxt:
                        cap = cap[:6 + nxt.start()].strip()
                    if len(cap) > 300:
                        cap = cap[:300].rsplit(" ", 1)[0]
                    eid = by_text.get(cap) or f"E{len(pool) + 1}"
                    if cap not in by_text:
                        pool[eid] = {"source": sid, "loc": f"p.{i}, caption", "quote": cap}
                        by_text[cap] = eid
                    print(f"{eid} [{sid} p.{i}] CAPTION {cap}")
                    n += 1
                    break
        for sid, pages in texts.items():
            for i, pg in enumerate(pages, 1):
                for s in sentences(pg):
                    if lab and lab.search(s):
                        toks = s.split()
                        if sum(bool(re.match(r"^[-−\d.,()\[\]]+$", t)) for t in toks) >= 0.3 * len(toks):
                            k = len(toks)  # table residue before the sentence: keep the prose tail that cites the label
                            while k > 0 and not re.match(r"^[-−\d.,()\[\]]+$", toks[k - 1]):
                                k -= 1
                            s = " ".join(toks[k:])
                            if len(s.split()) < 4:
                                continue
                    low = s.lower()
                    if lab:
                        toks = s.split()
                        hit = bool(lab.search(s)) and sum(bool(re.match(r"^[-−\d.,()\[\]]+$", t)) for t in toks) < 0.3 * len(toks) \
                            and not re.match(r"(?i)\s*" + lab.pattern[4:] + r"\s*[.:：|]", s)
                    else:
                        hit = any(t in low for t in terms) if any_mode else all(t in low for t in terms)
                    if terms and hit:
                        q = s[:400]
                        eid = by_text.get(q)
                        if not eid:
                            eid = f"E{len(pool) + 1}"
                            pool[eid] = {"source": sid, "loc": f"p.{i}", "quote": q}
                            by_text[q] = eid
                        print(f"{eid} [{sid} p.{i}] {q}")
                        n += 1
                        if n >= mx:
                            break
                if n >= mx:
                    break
            if n >= mx:
                break
        if n == 0:
            print("(no sentence matches; try fewer or different terms)")
    pool_path.write_text(json.dumps(pool, ensure_ascii=False, indent=0), encoding="utf8")
    print(f"(evidence ids saved in {pool_path}; cite them in plan.json as \"evidence\": [\"E3\", ...])")


if __name__ == "__main__":
    try:
        main()
    finally:
        _n = C.elapsed_note(__import__("os").environ.get("TALK_WORK", "/app/work"))
        if _n:
            print(_n)
