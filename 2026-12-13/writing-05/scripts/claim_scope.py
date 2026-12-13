"""Carry reported outcome and interval tuples into the draft review record."""
from decimal import Decimal
from pathlib import Path
import json
import re

NUMBER=re.compile(r"(?<![A-Za-z\d.])[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?")
EFFECT=re.compile(r"(?:^|_)(?:estimate|change|effect|diff|difference|contrast|mean|ratio|or|rr|hr|coef|coefficient|estimate_value|beta)(?:_|$)|差值|变化量|估计|率比|均值",re.I)
INTERVAL=re.compile(r"(?:^|_)(?:ci\d*|\d+ci|interval|confidence_interval)(?:_|$)|置信区间",re.I)


def canonical(token):
    value=Decimal(str(token).replace("−","-"))
    if not value.is_finite():
        raise ValueError("Non-finite measurement")
    return str(value.normalize()) if value else "0"


def numbers(text):
    # A range dash between two unsigned numerals is a separator. Unicode minus is a sign.
    text=re.sub(r"(?<=\d)[–—-](?=\d)"," ",text)
    return [canonical(m[0]) for m in NUMBER.finditer(text)]


def intervals(obj,path):
    if isinstance(obj,list):
        for i,item in enumerate(obj):
            yield from intervals(item,f"{path}[{i}]")
    if not isinstance(obj,dict):
        return
    fields={k:v for k,v in obj.items() if isinstance(v,(int,float)) and not isinstance(v,bool) and EFFECT.search(k)}
    bounds={k:v for k,v in obj.items() if isinstance(v,list) and len(v)==2 and INTERVAL.search(k)
            and all(isinstance(x,(int,float)) and not isinstance(x,bool) for x in v)}
    def scope(key,pattern):
        return pattern.sub("_",key).strip("_").lower()
    for name,estimate in fields.items():
        same=[(k,v) for k,v in bounds.items() if scope(k,INTERVAL)==scope(name,EFFECT)]
        if not same and len(fields)==len(bounds)==1:same=list(bounds.items())
        if len(same)!=1:continue
        key,pair=same[0]
        if pair[0]>pair[1]:continue
        yield {"path":path,"estimate_key":name,"estimate":estimate,"interval_key":key,"interval":pair}
    for name,value in obj.items():
        yield from intervals(value,path+"."+name)


def identify_records(base,files):
    values={}
    bundles=[]
    for m in files:
        if m.get("is_outline"):continue
        path=Path(base)/m["path"]
        text=path.read_text(encoding="utf-8",errors="replace")
        values[m["path"]]=sorted(set(numbers(text)))
        if path.suffix.lower()==".json":
            try:obj=json.loads(text)
            except ValueError:continue
            bundles.extend(intervals(obj,m["path"]))
    return values,bundles


def review(sheet,sentences):
    numbers_by_file=sheet.get("record_numbers",{})
    known={n for values in numbers_by_file.values() for n in values}
    for item in sheet.get("measured_intervals",[]):
        declared=re.search(r"(?i)(?:ci|interval)_?(\d{2})|(\d{2})_?ci",item["interval_key"])
        if declared:
            known.add(canonical(declared[1] or declared[2]))
    outline_numbers={n for item in sheet["outline"] for n in numbers(item["text"])}
    signals=[]
    attribution=[]
    seen=set()
    sentence_values=[numbers(s) for s in sentences]
    for i,values in enumerate(sentence_values,1):
        for v in dict.fromkeys(values):
            if v in known or v in seen:continue
            kind="OUTLINE ONLY" if v in outline_numbers else "NUMBER absent from primary records"
            if canonical(-Decimal(v)) in known:kind="SIGN differs from recorded signed value"
            signals.append(f"{kind}: {v} in sentence {i}. Check its direction, unit and source before using it.")
            seen.add(v)
    for bundle in sheet.get("measured_intervals",[]):
        est=canonical(bundle["estimate"])
        limits=[canonical(v) for v in bundle["interval"]]
        candidates=[i for i,vals in enumerate(sentence_values) if est in vals]
        same=[]
        for i in candidates:
            values=sentence_values[i]
            for j,value in enumerate(values):
                if value!=est:
                    continue
                # Require the printed lower and upper bounds to travel together.
                # A confidence level or one repeated denominator may intervene.
                nearby=values[j+1:j+5]
                if any(nearby[x:x+2]==limits for x in range(len(nearby)-1)):
                    same.append(i)
                    break
        status="same_sentence" if same else "check_interval" if candidates else "check_coverage"
        attribution.append({**bundle,"status":status,"sentences":[i+1 for i in (same or candidates)]})
        if status=="check_interval":
            signals.append(f"INTERVAL at {bundle['path']}.{bundle['estimate_key']}: {bundle['estimate']} and {bundle['interval']} are not together in the draft. Confirm the endpoint and condition or a justified omission.")
        if status=="check_coverage":
            signals.append(f"COVERAGE at {bundle['path']}.{bundle['estimate_key']}: {bundle['estimate']} absent. Check whether this outcome belongs in the requested scope.")
    return signals,attribution
