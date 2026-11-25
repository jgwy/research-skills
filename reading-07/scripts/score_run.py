#!/usr/bin/env python3
"""Score a result.json against a gold label file (benchmark reuse; not used during a case run).

  score_run.py <result.json> <gold.json>
gold.json: {"<claim_id>": {"gold": "<verdict>[|<alt verdict>]", "trap": "..."}}
Prints exact-verdict accuracy, false support (gold not supported/partial, predicted supported),
missed support (gold supported, predicted insufficient_evidence/contradicted) and per-trap outcome.
"""
import json
import sys

res, gold = json.load(open(sys.argv[1], encoding="utf-8")), json.load(open(sys.argv[2], encoding="utf-8"))
pred = {c["claim_id"]: c.get("verdict") for c in res.get("result", {}).get("claim_verdicts", [])}
ok = fs = ms = 0
for cid, g in gold.items():
    allowed = g["gold"].split("|")
    p = pred.get(cid, "missing")
    hit = p in allowed
    ok += hit
    if p == "supported" and "supported" not in allowed:
        fs += 1
    if "supported" in allowed and p in ("insufficient_evidence", "contradicted"):
        ms += 1
    print(f"{cid:6} gold={g['gold']:24} pred={p:22} {'OK ' if hit else 'BAD'} trap: {g.get('trap', '')}")
n = len(gold)
print(f"accuracy {ok}/{n}; false support {fs}; missed support {ms}")
