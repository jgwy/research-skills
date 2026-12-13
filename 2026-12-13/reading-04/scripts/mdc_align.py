#!/usr/bin/env python3
"""Step 4b of multi-doc-compare: condition alignment across documents, computed from the cells (no model call).

python3 mdc_align.py [--work /app/work] [--out /app/output]

For every non-result field of plan.json (object, data, method, condition, metric groups, or any field whose cells
look like conditions) it normalises scalar quantities while retaining full text in categorical fields and groups
documents with the same value. It then scores every document pair: fields equal / fields different / fields where
one side is not reported. Pairs that agree on every required alignment field are printed as CANDIDATE subsets for
synthesis.comparable_subsets; a field where one side is not reported can never count as matched.
Writes /app/work/alignment.json and /app/output/alignment.md; mdc_finalize.py embeds both. Output < 6 KB.
"""
import argparse
from decimal import Decimal
import unicodedata
import itertools
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mdc_finalize import Corpus, check_anchor
from mdc_scope import scalar_issue
import mdc_lib as L  # noqa: E402

RESULT_GROUPS = {"result", "conclusion", "limitation"}


def norm_value(v, unit):
    # Match complete scalar quantities via dimension-preserving conversions.
    # Keep identifiers, qualifiers, ranges, ordering and signs for other condition values.
    units = {"ms":("s","0.001"), "s":("s","1"), "min":("s","60"), "h":("s","3600"),
             "mm":("m","0.001"), "cm":("m","0.01"), "m":("m","1"),
             "mg":("g","0.001"), "g":("g","1"), "kg":("g","1000"),
             "Pa":("Pa","1"), "kPa":("Pa","1000"), "MPa":("Pa","1000000")}
    val = unicodedata.normalize("NFKC", str(v)).replace("−","-").strip()
    unit = unicodedata.normalize("NFKC", str(unit or "")).strip()
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z°μµ%/]+)?", val)
    if match:
        number, embedded = match.groups()
        if not (embedded and unit and embedded != unit):
            symbol = embedded or unit
            # A mass concentration has a mass numerator and volume denominator.
            ratio = re.fullmatch(r"(kg|g|mg|μg|ng)\s*/\s*(L|mL|μL)", symbol)
            if ratio:
                masses = {"kg":"1000","g":"1","mg":"0.001","μg":"0.000001","ng":"0.000000001"}
                volumes = {"L":"1","mL":"0.001","μL":"0.000001"}
                amount = Decimal(number)*Decimal(masses[ratio[1]])/Decimal(volumes[ratio[2]])
                return f"scalar:{amount.normalize()}|g/L"
            symbol, factor = units.get(symbol, (symbol,"1"))
            return f"scalar:{(Decimal(number)*Decimal(factor)).normalize()}|{symbol}"
    return "condition:" + L.norm(val) + "|" + unit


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
    anchors = Corpus(work)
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
    checks = {}
    review = []
    for (d,f),c in cells.items():
        if d not in docs:continue
        st=str(c.get("status","reported")).lower().strip()
        quote=c.get("quote") or ""
        pid=str(c.get("pid") or c.get("paragraph_id") or "")
        if st not in ("reported","unclear","conflict_within_doc"):continue
        ok,actual_pid,paragraph=check_anchor(anchors,d,pid,quote,f"{d}/{f}",[],[])
        why=(st if st!="reported" else "missing or unlocated quote" if not quote or not ok else
             scalar_issue(c.get("value"),c.get("unit"),quote) or scalar_issue(c.get("value"),c.get("unit"),paragraph))
        checks[d,f]=(actual_pid,why)
        if why:
            review.append({"doc":d,"field":f,"pid":actual_pid,"status":st,"issue":why,
                           "value":c.get("value"),"quote":quote,"alternative":c.get("value2"),"second_pid":c.get("pid2")})
    payload=json.dumps(review,ensure_ascii=False,indent=2)+"\n"
    (work/"evidence_review.json").write_text(payload)
    out.mkdir(parents=True,exist_ok=True)
    (out/"evidence_review.json").write_text(payload)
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
                status=c.get("status","reported")
                quote=c.get("quote") or ""
                pid=c.get("pid") or c.get("paragraph_id") or ""
                actual_pid,reason=checks.get((d,f),(pid,"missing or unlocated quote"))
                row[d] = {"usable":not bool(reason),"reason":reason,"status":status,
                          "also_reported":c.get("value2") or c.get("value_2"),"second_pid":c.get("pid2") or c.get("paragraph_id_2"),
                          "value": (v if len(v) <= 90 else v[:88].rsplit(" ", 1)[0] + " ..."),
                          "key": norm_value(c.get("value"), c.get("unit")), "pid": actual_pid}
        keys = {}
        for d, r in row.items():
            if r and r["usable"]:
                keys.setdefault(r["key"], []).append(d)
        table[f] = {"values": row, "groups": list(keys.values()),
                    "not_reported": [d for d, r in row.items() if r is None]}
    pairs = []
    for x, y in itertools.combinations(docs, 2):
        eq, diff, miss, uncertain = [], [], [], []
        for f in fields:
            rx, ry = table[f]["values"][x], table[f]["values"][y]
            if rx is None or ry is None:
                miss.append(f)
            elif not rx["usable"] or not ry["usable"]:
                uncertain.append(f)
            elif rx["key"] == ry["key"]:
                eq.append(f)
            else:
                diff.append(f)
        pairs.append({"docs": [x, y], "equal": eq, "different": diff, "one_side_missing": miss, "indeterminate": uncertain,
                      "fully_aligned":bool(fields) and not (miss or uncertain or diff),
                      "score": round(len(eq) / max(1, len(fields)), 2)})
    pairs.sort(key=lambda p: -p["score"])
    res = {"fields": fields, "table": table, "pairs": pairs,
           "method": "scalar units converted by dimension; full reported condition preserved otherwise; "
                     "omitted, disputed, unclear or unsupported fields cannot establish full alignment"}
    (work / "alignment.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    md = ["# Condition alignment (computed by mdc_align.py from the cells)", "",
          "| field | " + " | ".join(docs) + " | aligned groups |", "|---|" + "---|" * (len(docs) + 1)]
    for f in fields:
        r = table[f]
        def label(item):
            if not item:return "NR"
            text=f"{item['value']} [{item['pid']}]"
            if item.get('also_reported'):
                text+=f" / {item['also_reported']} [{item.get('second_pid') or '?'}]"
            if not item['usable']:text+=f" ({item['reason']})"
            return text.replace('|','/')
        md.append(f"| {f} | "+" | ".join(label(r['values'][d]) for d in docs)+" | "
                  +"; ".join("+".join(g) for g in r['groups'] if len(g)>1)+" |")
    md += ["", "| pair | equal | different | missing | unresolved | fully aligned |",
           "|---|---|---|---|---|---|"]
    for p in pairs:
        md.append("| "+" | ".join(["+".join(p['docs']),*[
            ", ".join(p[k]) for k in ("equal","different","one_side_missing","indeterminate")],
            "yes" if p['fully_aligned'] else "no"])+" |")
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
                     f" unresolved: {', '.join(p['indeterminate'][:6]) or 'none'}; differ on: {', '.join(p['different'][:6])}" + (
                         f"; NR: {', '.join(p['one_side_missing'][:4])}" if p['one_side_missing'] else ""))
    best = [p for p in pairs if p["fully_aligned"]]
    lines.append("CANDIDATE subsets: " + ("; ".join("+".join(p["docs"]) for p in best[:4]) if best else
                                          "none share enough conditions") +
                 ". Check each against the text: a candidate is matched only on the fields listed as equal.")
    if review:
        lines.insert(0,"Evidence review (first six; all entries in evidence_review.json):\n"+
                     "\n".join(f"  {x['doc']}/{x['field']} [{x['pid']}]: {x['issue']}" for x in review[:6]))
    print("\n".join(lines)[:5800])


if __name__ == "__main__":
    main()
