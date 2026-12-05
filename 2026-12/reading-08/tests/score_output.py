#!/usr/bin/env python3
"""Structural scorer for any nanopublication-style result.json (ours or another agent's).

Usage: python3 tests/score_output.py CASE_DIR OUTPUT_DIR
Measures, without judging scientific truth:
  contract   every output_contract key + case_id present
  claims     number of claim records found (the longest list of dicts under claims/result/...)
  fields     share of claims with a statement, a subject+relation+object, evidence, a locator, a confidence
  verbatim   share of quotes that occur verbatim (whitespace/case/dash normalised) in the cited block, or anywhere
  scope      required paragraph ids (organizer scope) cited by at least one claim
  rdf        N-Quads lines that are malformed (if a .nq file exists)
It reuses npkit's indexer and matcher, so material.json, PDF and text inputs are handled the same way."""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))
from np_check import locate  # noqa: E402
from np_ingest import build_index, scope_ids  # noqa: E402
from np_util import Paths  # noqa: E402


def claim_lists(o, path="$"):
    if isinstance(o, list) and o and all(isinstance(x, dict) for x in o):
        yield path, o
    if isinstance(o, dict):
        for k, v in o.items():
            yield from claim_lists(v, path + "." + k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            if isinstance(v, (dict, list)):
                yield from claim_lists(v, "%s[%d]" % (path, i))


def strings(o, keys):
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            if k in keys and isinstance(v, str):
                out.append(v)
            else:
                out += strings(v, keys)
    elif isinstance(o, list):
        for v in o:
            out += strings(v, keys)
    return out


def main(case_dir, out_dir):
    case = json.load(open(os.path.join(case_dir, "case.json"), encoding="utf-8"))

    class A:
        input = case_dir
        work = tempfile.mkdtemp()
        out = tempfile.mkdtemp()
    blocks = build_index(Paths(A), case, os.path.join(case_dir, "case.json"), [])[0]
    idx = {b["id"]: b["text"] for b in blocks}
    res = json.load(open(os.path.join(out_dir, "result.json"), encoding="utf-8"))
    keys = list((case.get("output_contract") or {}).keys())
    missing = [k for k in keys + ["case_id"] if k not in res]
    cands = [(p, l) for p, l in claim_lists(res) if any(re.search(r"quote|evidence", json.dumps(x)) for x in l[:3])]
    path, claims = max(cands, key=lambda x: len(x[1])) if cands else ("-", [])
    f = {"statement": 0, "triple": 0, "evidence": 0, "locator": 0, "confidence": 0}
    q_tot = q_ok = q_any = 0
    cited = set()
    for c in claims:
        s = json.dumps(c, ensure_ascii=False)
        f["statement"] += bool(strings(c, {"statement", "assertion", "text", "claim"}))
        f["triple"] += bool(re.search(r'"(subject|subj)"', s) and re.search(r'"(predicate|relation)"', s) and re.search(r'"(object|obj)"', s))
        quotes = strings(c, {"quote", "evidence_quote", "exact_text", "verbatim"})
        f["evidence"] += bool(quotes)
        pids = set(strings(c, {"paragraph_id", "block_id", "source_block"})) & set(idx)
        f["locator"] += bool(pids or re.search(r'"(page|char_start|char_span_in_paragraph|location)"', s))
        f["confidence"] += bool(re.search(r'"confidence', s))
        cited |= pids
        for q in quotes:
            q_tot += 1
            if any(locate(q, idx[p])[0] in ("exact", "loose") for p in pids):
                q_ok += 1
            elif any(locate(q, t)[0] in ("exact", "loose") for t in idx.values()):
                q_any += 1
    req = scope_ids(case, set(idx))
    nq = [os.path.join(out_dir, x) for x in os.listdir(out_dir) if x.endswith(".nq")]
    bad = None
    if nq:
        from np_export import NQ_LINE
        bad = sum(1 for l in open(nq[0], encoding="utf-8") if l.strip() and not NQ_LINE.match(l.strip()))
    n = max(1, len(claims))
    rep = {"contract_missing": missing, "status": res.get("status"), "claims_path": path, "claims": len(claims),
           "fields_share": {k: round(v / n, 2) for k, v in f.items()},
           "quotes": q_tot, "verbatim_in_cited_block": q_ok, "verbatim_elsewhere_only": q_any,
           "required_covered": "%d/%d" % (len(set(req) & cited), len(req)), "nquads_malformed": bad}
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
