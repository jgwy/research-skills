#!/usr/bin/env python3
"""Step 2: find candidate evidence for a claim (BM25 + number matching), or show paragraphs with sentence numbers.

  search.py --claim CL1 [--k 6]        claim text, cue analysis (what the claim asserts), top candidate paragraphs
  search.py --claims-all [--k 3]       compact top candidates for every claim (use when there are many claims)
  search.py --q "free text" [--source SRC] [--k 6]
  search.py --show PID [PID ...]       full paragraph text, sentences numbered s1, s2, ... (cite them as PID#s2)
  search.py --grep "regex" [--source SRC]   literal/regex search over all paragraphs (numbers, exact phrases)

Output is kept under ~4 KB per call (agent tools truncate long output).
"""
import math
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from evlib import (CLAIMS, load_json, load_corpus, para_index, tokens, numbers_in, num_variants, split_sentences,  # noqa: E402
                   norm_ws)

CUES = {
    "comparison": r"\b(higher|lower|greater|less|more|fewer|than|versus|vs\.?|compared|relative to|increase[sd]?|decrease[sd]?|"
                  r"reduc\w+|improv\w+|outperform\w*|better|worse|exceed\w*|fold|stronger|weaker|stiffer)\b|%",
    "causal": r"\b(caus\w*|because|due to|leads? to|led to|results? in|drives?|prove[sdn]?|effect of|attribut\w+|"
              r"thereby|therefore|so that|so\b|mechanism|determinant)\b",
    "scope/generalisation": r"\b(all|any|every|always|never|universal\w*|general\w*|consensus|including|across|whole|"
                            r"worldwide|in general|regardless)\b",
    "significance": r"\b(significan\w+|p\s*[<=>]|confidence interval|CI\b|odds ratio|statistic\w*)",
    "negation": r"\b(not|no|never|without|none|fail\w*|absence|lack\w*|did not|does not|cannot)\b",
    "hedging/modality": r"\b(may|might|could|suggest\w*|possibl\w+|potential\w*|likely|indicat\w+|appear\w*)\b",
    "attribution": r"\b[A-Z][a-z]+ et al\.?|\(\s*[A-Z][a-z]+.*\d{4}\s*\)|\[\d+\]",
}


def bm25_rank(paras, query, k=6, source=None):
    q = tokens(query)
    if not q:
        return []
    docs = [(p, tokens(p["text"] + " " + (p.get("section") or ""))) for p in paras if not source or p["source_id"] == source]
    if not docs:
        return []
    N = len(docs)
    avg = sum(len(t) for _, t in docs) / N or 1
    df = Counter()
    for _, t in docs:
        df.update(set(t))
    qn = [t for t in q if t.startswith("#")]
    scored = []
    for p, t in docs:
        tf = Counter(t)
        s = 0.0
        for w in set(q):
            if w not in tf:
                continue
            idf = math.log(1 + (N - df[w] + 0.5) / (df[w] + 0.5))
            f = tf[w]
            s += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * len(t) / avg)) * (2.0 if w in qn else 1.0)
        if s > 0:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    return scored[:k]


def best_sentences(text, query, n=2):
    q = set(tokens(query))
    spans = split_sentences(text)
    ranked = []
    for i, (a, b) in enumerate(spans, 1):
        st = set(tokens(text[a:b]))
        ranked.append((len(q & st), i, text[a:b]))
    ranked.sort(key=lambda x: (-x[0], x[1]))
    return [r for r in ranked[:n] if r[0] > 0] or [ranked[0]]


def loc(p):
    bits = [p["pid"]]
    if p.get("page"):
        bits.append(f"p.{p['page']}")
    if p.get("section"):
        bits.append(str(p["section"])[:50])
    return " | ".join(bits)


def print_hits(hits, query, budget=3300):
    used = 0
    for s, p in hits:
        sents = best_sentences(p["text"], query)
        body = " ".join(f"[s{i}] {norm_ws(t)[:260]}" for _, i, t in sents)
        line = f"- {loc(p)} (score {s:.1f}, {len(p['text'])} ch): {body}"
        if used + len(line) > budget:
            print("  ... more hits cut; use --show or a narrower --q")
            break
        print(line)
        used += len(line)


def numeric_hits(paras, claim_text, limit=8):
    nums = [n for n in numbers_in(claim_text) if len(n.replace(".", "")) >= 2 or "." in n]
    out = {}
    for n in nums:
        pats = [re.escape(v) for v in num_variants(n)]
        rx = re.compile(r"(?<![\d.,])(" + "|".join(pats) + r")(?![\d]|,\d|\.\d)")
        found = [p["pid"] for p in paras if rx.search(norm_ws(p["text"]))]
        out[n] = found[:limit] + (["..."] if len(found) > limit else [])
    return out


def cue_report(text):
    found = []
    for name, rx in CUES.items():
        hits = sorted(set(m.group(0).strip() for m in re.finditer(rx, text, re.I)))
        if hits:
            found.append(f"{name}: {', '.join(hits[:8])}")
    return found


def get_claims():
    c = load_json(CLAIMS, {}) or {}
    return c.get("claims", [])


def main():
    a = sys.argv[1:]
    corpus = load_corpus()
    paras = corpus["paragraphs"]
    k = int(a[a.index("--k") + 1]) if "--k" in a else 6
    source = a[a.index("--source") + 1] if "--source" in a else None
    if "--show" in a:
        idx = para_index(corpus)
        pids = [x for x in a[a.index("--show") + 1:] if not x.startswith("--")]
        budget = 3800 // max(1, len(pids))
        for pid in pids:
            p = idx.get(pid)
            if not p:
                cand = [x for x in idx if x.lower() == pid.lower() or x.endswith(pid)]
                p = idx.get(cand[0]) if cand else None
            if not p:
                print(f"{pid}: NOT FOUND (ids look like {paras[0]['pid'] if paras else '?'})")
                continue
            print(f"== {loc(p)} kind={p.get('kind')}")
            out = " ".join(f"[s{i}] {p['text'][x:y].strip()}" for i, (x, y) in enumerate(split_sentences(p["text"]), 1))
            print(out[:budget] + (" ...[cut: show fewer pids]" if len(out) > budget else ""))
        return
    if "--grep" in a:
        rx = re.compile(a[a.index("--grep") + 1], re.I)
        n = 0
        for p in paras:
            if source and p["source_id"] != source:
                continue
            t = norm_ws(p["text"])
            m = rx.search(t)
            if m:
                n += 1
                if n <= 12:
                    print(f"- {loc(p)}: ...{t[max(0, m.start() - 140): m.end() + 140]}...")
        print(f"{n} paragraph(s) matched")
        return
    if "--claims-all" in a:
        for c in get_claims():
            hits = bm25_rank(paras, c["text"], k=min(k, 4))
            print(f"{c['claim_id']}: {c['text'][:160]}")
            print("   top: " + ", ".join(f"{p['pid']}({s:.0f})" for s, p in hits))
            nh = {n: v for n, v in numeric_hits(paras, c["text"]).items()}
            if nh:
                print("   numbers: " + "; ".join(f"{n}->{v if v else 'NOT FOUND'}" for n, v in nh.items()))
        return
    if "--claim" in a:
        cid = a[a.index("--claim") + 1]
        cl = [c for c in get_claims() if c["claim_id"] == cid]
        if not cl:
            print("unknown claim id; known:", [c["claim_id"] for c in get_claims()])
            return
        c = cl[0]
        query = c["text"]
        print(f"CLAIM {cid}: {c['text']}")
        if c.get("cited_sources"):
            print(f"cited sources: {c['cited_sources']}")
        if c.get("extra"):
            print(f"extra fields: {str(c['extra'])[:300]}")
        cues = cue_report(c["text"])
        print("CUES (each usually needs its own sub-judgement): " + (" || ".join(cues) if cues else "none"))
        nh = numeric_hits(paras, c["text"])
        if nh:
            print("NUMBERS in claim -> paragraphs containing them: " + "; ".join(f"{n}->{v if v else 'NOT FOUND'}" for n, v in nh.items()))
        print(f"TOP {k} candidate paragraphs (topic overlap only; read them with --show before judging):")
        top = bm25_rank(paras, query, k=k, source=source)
        print_hits(top, query, budget=2600)
        seen = {p["pid"] for _, p in top}
        counter_rx = re.compile(r"\b(not|no|did not|does not|without|however|although|but|contrast|unlike|only|"
                                r"limitation\w*|limited|caution|cannot|unclear|insignificant|non-?significant|"
                                r"failed|fewer|lower|decrease\w*)\b", re.I)
        cand = [(sc, p) for sc, p in bm25_rank(paras, query, k=30, source=source)
                if p["pid"] not in seen and counter_rx.search(p["text"])]
        if cand:
            print("COUNTER-EVIDENCE candidates (same topic + negation/limitation wording; check before calling it supported):")
            print_hits(cand[:3], query + " not no however limitation only", budget=900)
        return
    if "--q" in a:
        query = a[a.index("--q") + 1]
        print_hits(bm25_rank(paras, query, k=k, source=source), query)
        return
    print(__doc__)


def elapsed_note():
    try:
        import time
        st = load_corpus().get("started_at")
        if st:
            e = time.time() - st
            msg = f"[clock: {e:.0f} s since ingest"
            if e > 600:
                msg += "; LATE: write remaining verdicts compactly and run finalize.py now"
            print(msg + "]")
    except Exception:
        pass


if __name__ == "__main__":
    main()
    elapsed_note()
