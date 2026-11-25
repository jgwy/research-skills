#!/usr/bin/env python3
"""Step 4b of multi-doc-compare: condition alignment across documents, computed from the cells (no model call).

python3 mdc_align.py [--work /app/work] [--out /app/output]

For every non-result field of plan.json (object, data, method, condition, metric groups, or any field whose cells
look like conditions) it normalises each document's value (numbers + unit tokens, else lower-cased words) and groups
documents with the same value. It then scores every document pair: fields equal / fields different / fields where
one side is not reported. Pairs that agree on most reported fields are printed as CANDIDATE subsets for
synthesis.comparable_subsets; a field where one side is not reported can never count as matched.
Writes /app/work/alignment.json and /app/output/alignment.md; mdc_finalize.py embeds both. Output < 6 KB.
"""
import argparse
import itertools
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mdc_lib as L  # noqa: E402

RESULT_GROUPS = {"result", "conclusion", "limitation"}


def norm_value(v, unit):
    v = L.norm(f"{v} {unit or ''}")
    nums = sorted({n.lstrip("-") for n in L.numbers_in(v)})
    if nums:
        units = sorted(set(re.findall(r"(mg/l|g/l|mg/g|mmol/g|ml|nm|mw/cm2|w|min|h|°c|c|k|v|%|ph|ppm|gpu|em|f1|"
                                      r"auc|epochs?|cycles?|wt%|mah/g|ma/g)\b", v)))
        return "num:" + ",".join(nums) + "|" + ",".join(units)
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9\-]+", v) if len(w) > 2][:6]
    return "txt:" + " ".join(words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()
    work, out = Path(a.work), Path(a.out)
    corpus = json.loads((work / "corpus.json").read_text())
    docs = [d["doc_id"] for d in corpus["docs"]]
    try:
        plan = json.loads((work / "plan.json").read_text())
    except Exception:
        plan = {}
    groups = {}
    for f in plan.get("fields", []) if isinstance(plan, dict) else []:
        if isinstance(f, dict):
            groups[f.get("field_id") or f.get("id")] = str(f.get("group", "")).lower()
    cells = {}
    for p in sorted(work.glob("cells_*.json")):
        try:
            data = json.loads(p.read_text())
        except Exception:
            print(f"WARNING: {p.name} is not valid JSON")
            continue
        data = data.get("cells", []) if isinstance(data, dict) else data
        for c in data:
            if not isinstance(c, dict):
                continue
            d = c.get("doc") or p.stem[len("cells_"):]
            fid = c.get("field") or c.get("field_id")
            cells[(d, fid)] = c
    fields = [f for f in (list(groups) or sorted({k[1] for k in cells})) if groups.get(f, "") not in RESULT_GROUPS]
    table, lines = {}, []
    for f in fields:
        row = {}
        for d in docs:
            c = cells.get((d, f))
            if not c or str(c.get("status", "reported")).lower() not in ("reported", "conflict_within_doc", "unclear") \
                    or not str(c.get("value", "")).strip():
                row[d] = None
            else:
                v = str(c.get("value")).strip()
                u = str(c.get("unit") or "")
                v = v if (not u or u in v or not re.fullmatch(r"[\d.,\s\-–]+", v)) else f"{v} {u}"
                row[d] = {"value": (v if len(v) <= 90 else v[:88].rsplit(" ", 1)[0] + " ..."),
                          "key": norm_value(c.get("value"), c.get("unit")), "pid": c.get("pid")}
        keys = {}
        for d, r in row.items():
            if r:
                keys.setdefault(r["key"], []).append(d)
        table[f] = {"values": row, "groups": list(keys.values()),
                    "not_reported": [d for d, r in row.items() if r is None]}
    pairs = []
    for x, y in itertools.combinations(docs, 2):
        eq, diff, miss = [], [], []
        for f in fields:
            rx, ry = table[f]["values"][x], table[f]["values"][y]
            if rx is None or ry is None:
                miss.append(f)
            elif rx["key"] == ry["key"]:
                eq.append(f)
            else:
                diff.append(f)
        pairs.append({"docs": [x, y], "equal": eq, "different": diff, "one_side_missing": miss,
                      "score": round(len(eq) / max(1, len(eq) + len(diff) + len(miss)), 2)})
    pairs.sort(key=lambda p: -p["score"])
    res = {"fields": fields, "table": table, "pairs": pairs,
           "method": "values normalised to numbers+unit tokens (else first words); equal keys = aligned; "
                     "a field not reported by one side is never counted as aligned"}
    (work / "alignment.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    md = ["# Condition alignment (computed by mdc_align.py from the cells)", "",
          "| field | " + " | ".join(docs) + " | aligned groups |", "|---|" + "---|" * (len(docs) + 1)]
    for f in fields:
        r = table[f]
        md.append(f"| {f} | " + " | ".join((r['values'][d]['value'] if r['values'][d] else "NR").replace("|", "/")
                                          for d in docs) +
                  " | " + "; ".join("+".join(g) for g in r["groups"] if len(g) > 1) + " |")
    md += ["", "| pair | equal | different | one side not reported |", "|---|---|---|---|"]
    for p in pairs:
        md.append(f"| {'+'.join(p['docs'])} | {', '.join(p['equal'])} | {', '.join(p['different'])} | "
                  f"{', '.join(p['one_side_missing'])} |")
    out.mkdir(parents=True, exist_ok=True)
    (out / "alignment.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    lines.append(f"{len(fields)} condition/object/method fields x {len(docs)} documents; NR = not reported")
    for f in fields:
        r = table[f]
        shared = [g for g in r["groups"] if len(g) > 1]
        lines.append(f"{f}: " + ("same in " + "; ".join("+".join(g) for g in shared) if shared else "all different")
                     + (f" | NR: {','.join(r['not_reported'])}" if r["not_reported"] else ""))
    lines.append("pairs (best first): equal / different / one side NR")
    for p in pairs[:12]:
        lines.append(f"  {'+'.join(p['docs'])}: {len(p['equal'])}/{len(p['different'])}/{len(p['one_side_missing'])}"
                     f" differ on: {', '.join(p['different'][:6])}" + (
                         f"; NR: {', '.join(p['one_side_missing'][:4])}" if p['one_side_missing'] else ""))
    best = [p for p in pairs if p["equal"] and p["score"] >= 0.3]
    lines.append("CANDIDATE subsets: " + ("; ".join("+".join(p["docs"]) for p in best[:4]) if best else
                                          "none share enough conditions") +
                 ". Check each against the text: a candidate is matched only on the fields listed as equal.")
    print("\n".join(lines)[:5800])


if __name__ == "__main__":
    main()
