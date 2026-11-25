#!/usr/bin/env python3
"""Look up fact ids (fids) in work/facts.jsonl by value or by text, for findings.json and [[F...]] anchors.

Usage: python3 -B rd_find.py [--work /app/work] [--text WORD] VALUE [VALUE ...]
  VALUE  a number as written (-2.8, 0.27, 83%); matched at its own precision (rounding), percent-aware
  --text only facts whose context or locator contains WORD (case-insensitive), e.g. --text "Fig 2" or --text 产量
Prints at most 8 hits per value: fid, raw, locator, kinds, context. The draft under revision is never a source.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rd_common import DEFAULT_WORK, parse_numbers  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--text", default=None)
    ap.add_argument("values", nargs="*")
    a = ap.parse_args()
    from rd_check import fact_match  # noqa: E402
    facts = []
    with open(os.path.join(a.work, "facts.jsonl"), encoding="utf-8") as f:
        for line in f:
            x = json.loads(line)
            if x.get("src_kind") != "draft":
                facts.append(x)
    if a.text:
        w = a.text.lower()
        facts = [x for x in facts if w in (x.get("context", "") + " " + x.get("loc", "")).lower()]
    if not a.values:
        for x in facts[:40]:
            print(f"{x['fid']} {x['raw']:>10} | {x['loc']} | {x['context'][:110]}")
        return
    for v in a.values:
        nums = parse_numbers(v)
        if not nums:
            print(f"{v}: not a number")
            continue
        hits = [x for x in facts if fact_match(nums[0], x)]
        # exact raw matches first, then source text before computed values
        hits.sort(key=lambda x: (x["raw"].replace("%", "") != v.replace("%", ""), x.get("src_kind") == "computed"))
        print(f"== {v}: {len(hits)} hit(s)")
        for x in hits[:8]:
            print(f"  {x['fid']} raw={x['raw']} | {x['loc']} | {','.join(x.get('kinds') or [])} | {x['context'][:110]}")


if __name__ == "__main__":
    main()
