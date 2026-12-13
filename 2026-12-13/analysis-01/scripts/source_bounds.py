"""Write a source-row ledger for explicit numeric reporting bounds and bare nondetect flags."""
import argparse
import csv
import json
import math
import re
from pathlib import Path

import da
import dalib


QUALIFIED = re.compile(r"^(<=|>=|[<>≤≥])\s*(.*)$")
FLIP = {"<":">", "<=":">=", ">":"<", ">=":"<="}


def resolve(raw, companion, rule):
    item = {"raw":raw, "companion_unit":companion, "source_operator":"", "source_unit":"",
            "source_limit":"", "operator":"", "limit":"", "limit_unit":"", "measured_value":"", "status":""}
    token = dalib.norm_text(raw)
    match = QUALIFIED.fullmatch(token)
    if not match:
        tokens = rule.get("nondetect_tokens", ["ND", "N.D.", "not detected", "BDL", "<LOD", "<DL"])
        if token.casefold() not in {str(t).casefold() for t in tokens}:return None
        item["status"]="nondetect; no numeric bound supplied"
        return item
    op = {"≤":"<=", "≥":">="}.get(match[1],match[1])
    item["source_operator"]=op
    val,_,info = dalib.parse_num(match[2],rule.get("decimal_comma"),sentinels=[])
    if val is None:
        item["status"]="no numeric threshold in the source expression"
        return item
    inline=info.get("unit","").strip()
    source=inline or companion.strip() or rule.get("source_unit","")
    target=rule.get("unit_to") or source
    item.update(source_limit=val,source_unit=source)
    factors={da.norm_unit(k):float(v) for k,v in rule.get("unit_map",{}).items()}
    def factor(unit):
        if not unit:return None
        if da.norm_unit(unit)==da.norm_unit(target):return 1.
        return factors.get(da.norm_unit(unit))
    slope=factor(source)
    if not source or not target or slope is None:
        item["status"]="source unit or its transformation is unavailable"
        return item
    if inline and companion.strip() and factor(inline)!=factor(companion.strip()):
        item["status"]="inline and companion units disagree"
        return item
    slope*=float(rule.get("factor",1))
    if not math.isfinite(slope) or slope==0 or not math.isfinite(val*slope):
        item["status"]="invalid multiplicative conversion"
        return item
    item.update(operator=FLIP[op] if slope<0 else op,limit=val*slope,limit_unit=target,status="resolved")
    return item


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data",required=True);p.add_argument("--rules",type=Path,required=True)
    p.add_argument("--field",action="append",required=True,help="Source measurement column; repeat as needed")
    p.add_argument("--out",type=Path,required=True,help="New or existing source-bound ledger CSV")
    a=p.parse_args()
    rules=json.loads(a.rules.read_text(encoding="utf-8-sig"));names,rows,_,_=da.load(a.data)
    ids=rules.get("dedup",{}).get("key",[])
    if isinstance(ids,str):ids=[ids]
    fields=[]
    for name in a.field:
        rule=rules.get("columns",{}).get(name,{})
        companion=rule.get("unit_column")
        for col in [name,*([companion] if companion else []),*ids]:
            if col not in names:p.error(f"Missing original column {col}")
        fields.append((name,names.index(name),names.index(companion) if companion else None,rule))
    a.out.parent.mkdir(parents=True,exist_ok=True)
    tmp=a.out.with_suffix(a.out.suffix+".tmp")
    count=0
    with tmp.open("w",encoding="utf-8",newline="") as f:
        header=['source_row','source_key','field','raw','source_operator','source_limit','source_unit','companion_unit','operator','limit','limit_unit','measured_value','status']
        w=csv.DictWriter(f,header);w.writeheader()
        for i,row in enumerate(rows,1):
            for name,column,unit,rule in fields:
                data=resolve(row[column],row[unit] if unit is not None else "",rule)
                if data is None:continue
                key=json.dumps({k:row[names.index(k)] for k in ids},ensure_ascii=False) if ids else ""
                w.writerow(dict(source_row=i,source_key=key,field=name,**data));count+=1
    tmp.replace(a.out)
    print(f"Saved {count} qualified source rows to {a.out}.")
if __name__=="__main__":main()
