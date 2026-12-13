"""Estimate additive instrument bias using bracketing reference observations from the same channel and batch."""
import bisect
import csv
import json
import math
import statistics
import sys
from collections import defaultdict

def num(x):
    v=float(x)
    if not math.isfinite(v):
        raise ValueError("nonfinite reading")
    return v

def correct(rows):
    references=defaultdict(lambda:defaultdict(list))
    samples=[]
    issues=[]
    for line, row in enumerate(rows,2):
        try:
            key=(row["batch"],row["channel"],row["unit"],row.get("reference_id","").strip(),row.get("certificate_id","").strip())
            if not all(key[:3]):
                raise ValueError("missing batch, channel or unit")
            t=num(row["time"])
            if row["role"] == "reference":
                references[key][t].append(num(row["reading"])-num(row["reference_value"]))
            elif row["role"] == "sample":
                samples.append((key,t,line,num(row["reading"])))
            else:
                raise ValueError("unknown role")
        except (ValueError, KeyError, TypeError) as error:
            issues.append({"row":line,"reason":str(error)})
    output=[]
    for key,t,line,value in samples:
        ref=references[key]
        times=sorted(ref)
        i=bisect.bisect_left(times,t)
        result={"row":line,"batch":key[0],"channel":key[1],"unit":key[2],"time":t,"raw":value,"reference_id":key[3],"certificate_id":key[4]}
        if not key[3] and any(k[:3]==key[:3] and k[3] for k in references):
            result["status"]="reference identity missing for a channel with identified standards"
            output.append(result)
            continue
        if i < len(times) and times[i]==t:
            a=b=t
        elif 0<i<len(times):
            a,b=times[i-1],times[i]
        else:
            result["status"]="no bracketing reference"
            output.append(result)
            continue
        left=statistics.mean(ref[a])
        right=statistics.mean(ref[b])
        bias=left if a==b else left+(right-left)*(t-a)/(b-a)
        result.update(status="corrected estimate",reference_times=[a,b],reference_repeats=[len(ref[a]),len(ref[b])],
                      reference_biases=[left,right],bias=bias,corrected=value-bias)
        output.append(result)
    return {"samples":output,"input_issues":issues}

if __name__=="__main__":
    with open(sys.argv[1],encoding="utf-8-sig",newline="") as f:
        print(json.dumps(correct(csv.DictReader(f)),indent=2,ensure_ascii=False,allow_nan=False))
