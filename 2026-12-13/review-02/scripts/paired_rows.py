"""Separate repeated readings, their condition means and the independent contrasts in long-form CSV."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP
from fractions import Fraction
import json
import math
from pathlib import Path
from statistics import mean,median,stdev


def arguments(options):
    p=argparse.ArgumentParser(prog="stats.py paired-rows")
    p.add_argument("table",type=Path)
    p.add_argument("--unit",required=True,help="Independent ID column; comma separate a composite key")
    p.add_argument("--condition",required=True)
    p.add_argument("--value",required=True)
    p.add_argument("--before",required=True,help="Reference condition value")
    p.add_argument("--after",required=True,help="Target condition value")
    key=p.add_mutually_exclusive_group()
    key.add_argument("--replicate",help="Distinct technical ID within each condition, no cross-condition pairing")
    key.add_argument("--repeat",help="Technical replicate key explicitly matched across conditions")
    p.add_argument("--combine",choices=["mean","median"])
    policy=p.add_mutually_exclusive_group()
    policy.add_argument("--required",help="Exact numeric readings per condition, one count or REF,TARGET")
    policy.add_argument("--available",action="store_true",help="The protocol permits unequal available counts")
    p.add_argument("--resolution",type=Decimal,help="Round each estimate and its contrast to this increment")
    p.add_argument("--rounding",choices=["even","half-up"],default="even")
    p.add_argument("--sign",choices=["lower","higher","two-sided"],help="Exact sign test on independent differences")
    p.add_argument("--alpha",help="Threshold for the sign test, e.g. '<0.01' or '<=0.05'")
    p.add_argument("--level",type=float,default=95.0)
    p.add_argument("--separator",choices=["comma","tab"])
    p.add_argument("--out",type=Path)
    args=p.parse_args(options)
    if args.before==args.after:p.error("Reference and target must be different")
    if not 0<args.level<100:p.error("Use a two-sided confidence level in percent")
    if args.required:
        parts=args.required.split(",")
        if len(parts) not in (1,2) or any(not x.isdecimal() or int(x)<1 for x in parts):
            p.error("--required needs one positive count or a comma-separated pair in reference,target order")
        args.required=[int(parts[0]),int(parts[-1])]
    if args.resolution is not None and (not args.resolution.is_finite() or args.resolution<=0):
        p.error("--resolution must be a positive, finite increment")
    if args.alpha:
        if not args.sign:p.error("--alpha sets the decision rule for --sign")
        threshold=args.alpha.strip().replace("≤","<=")
        args.inclusive=threshold.startswith("<=")
        args.alpha=Decimal(threshold[2:] if args.inclusive else threshold[1:] if threshold.startswith("<") else threshold)
        if not args.alpha.is_finite() or not 0<args.alpha<1:p.error("Use alpha between zero and one")
    return args


def sign_test(contrast, args):
    """Exact conditional tail. Count ties for the median only. Compare to alpha before rounding."""
    negative=sum(d<0 for d in contrast)
    positive=sum(d>0 for d in contrast)
    n=negative+positive
    bilateral=args.sign=="two-sided"
    k=max(negative,positive) if bilateral else negative if args.sign=="lower" else positive
    out={"alternative":args.sign,"test_n":n,"ties_excluded":len(contrast)-n,
         "p":None,"decision_rule":None,"meets_rule":None}
    if not bilateral:
        out.update(favorable=k,unfavorable=n-k)
    if args.alpha is not None:
        out["decision_rule"]=f"p {'<=' if args.inclusive else '<'} {args.alpha}"
    if not n:
        out["limit"]="No nonzero eligible differences. No directional test."
        return out
    # Sum the shorter side of the symmetric null by an integer recurrence.
    denominator=1<<n
    term=1
    total=0
    for i in range(min(k,n-k+1)):
        total+=term
        term=term*(n-i)//(i+1)
    numerator=denominator-total if k<=n-k+1 else total
    if bilateral:numerator=min(denominator,2*numerator)
    exact=Fraction(numerator,denominator)
    out["p"]=float(exact)
    if n<=256:out["exact_fraction"]=f"{numerator}/{denominator}"
    out["method"]="Binomial(n, 1/2), inclusive upper tail at "+str(k)+(", doubled and capped at 1" if bilateral else "")
    if args.alpha is not None:
        out["meets_rule"]=exact<=Fraction(args.alpha) if args.inclusive else exact<Fraction(args.alpha)
    return out


def analyze(options,quantile):
    a=arguments(options)
    ids=[s.strip() for s in a.unit.split(',')]
    technical_key=a.replicate or a.repeat
    fields=ids+[a.condition,a.value]+([technical_key] if technical_key else [])
    if not all(fields) or len(set(fields))!=len(fields):
        raise ValueError("Use distinct, named columns. Choose the unit from the study design.")
    regions=defaultdict(lambda:defaultdict(list))
    unmatched=[]
    keys=set()
    observed=0
    raw=0
    numeric=0
    all_ids=set()
    invalid=defaultdict(list)
    labels=(a.before,a.after)
    sep=a.separator or ('tab' if a.table.suffix.lower()=='.tsv' else 'comma')
    with a.table.open(newline="",encoding="utf-8-sig") as f:
        reader=csv.DictReader(f,delimiter="\t" if sep=='tab' else ',')
        if not reader.fieldnames or any(reader.fieldnames.count(k)!=1 for k in fields):
            raise ValueError("Each selected column must occur exactly once in the table header")
        for row in reader:
            raw+=1
            condition=(row[a.condition] or '').strip()
            uid=tuple((row[k] or '').strip() for k in ids)
            identified=all(v.casefold() not in ('','na','n/a','null','nan') for v in uid)
            if identified:all_ids.add(uid)
            try:
                v=Decimal((row[a.value] or '').strip().replace("−","-"))
                if not v.is_finite():v=None
            except InvalidOperation:
                v=None
            numeric+=int(v is not None)
            if condition not in (a.before,a.after):continue
            observed+=1
            if not identified:
                unmatched.append({'line':reader.line_num,'reason':'missing independent identity'})
                continue
            group=regions[uid][condition]
            repeat=(row[technical_key] or '').strip() if technical_key else None
            if technical_key and (not repeat or repeat.casefold() in ('na','n/a','null','nan')):
                unmatched.append({'line':reader.line_num,'reason':'missing technical identity'})
                invalid[uid].append(reader.line_num)
                continue
            if technical_key:
                key=(uid,condition,repeat)
                if key in keys:
                    raise ValueError(f"Repeated technical key at line {reader.line_num}. Resolve duplicates or supply a composite independent ID.")
                keys.add(key)
            if v is None:
                unmatched.append({'line':reader.line_num,'reason':'missing or nonfinite measurement'})
                invalid[uid].append(reader.line_num)
                continue
            group.append((repeat,v,reader.line_num))
    if not a.combine and any(len(values)>1 for visit in regions.values() for values in visit.values()):
        raise ValueError("The same unit and condition occur repeatedly. Specify --combine from the protocol after checking their meaning.")
    aggregate=median if a.combine=='median' else mean
    def round_estimate(value):
        if a.resolution is None:return value
        mode=ROUND_HALF_EVEN if a.rounding=='even' else ROUND_HALF_UP
        return (value/a.resolution).to_integral_value(rounding=mode)*a.resolution

    if not a.required and not a.available:
        sizes={len(group.get(label,[])) for group in regions.values() for label in labels if group.get(label)}
        if len(sizes)>1 or any(all(regions[u].get(c) for c in labels) for u in invalid):
            raise ValueError("Partially observed or unequal repeat counts. Use the plan's --required N (or REF,TARGET), or --available if partial cells are permitted. An incomplete unit has no established sign.")
    rows=[]
    complete=[]
    technical=[]
    retained=0
    for uid,conditions in sorted(regions.items()):
        counts=[len(conditions.get(c,[])) for c in labels]
        eligible=(counts==a.required and not invalid.get(uid)) if a.required else all(counts)
        item={'identity':dict(zip(ids,uid)),'eligible':eligible,
              'numeric_counts':dict(zip(labels,counts)),
              'source_rows':{c:[line for _,_,line in conditions.get(c,[])] for c in labels}}
        if invalid.get(uid):item['invalid_rows']=invalid[uid]
        if not eligible:
            item['reason']='Required condition measurements unavailable or count mismatch. Direction unknown.'
            rows.append(item)
            continue
        retained+=sum(counts)
        item['condition_estimates']={c:round_estimate(aggregate([v for _,v,_ in conditions[c]])) for c in labels}
        estimates=item['condition_estimates']
        diff=round_estimate(estimates[a.after]-estimates[a.before])
        complete.append(diff)
        item['difference']=diff
        if a.repeat:
            left={k:v for k,v,_ in conditions.get(a.before,[])}
            right={k:v for k,v,_ in conditions.get(a.after,[])}
            common=sorted(left.keys()&right.keys())
            item['matched_repetitions']=common
            technical.extend(right[k]-left[k] for k in common)
        rows.append(item)
    n=len(complete)
    four_counts={
        "raw_rows":raw,"selected_rows":observed,
        "units_in_file":len(all_ids),"all_numeric_readings":numeric,"retained_readings":retained,
        "valid_readings":sum(len(v) for group in regions.values() for v in group.values()),
        "unit_condition_values":sum(bool(values) for group in regions.values() for values in group.values()),
        "retained_condition_estimates":2*n,
        "matched_technical_differences":len(technical) if a.repeat else None,
        "independent_differences":n,"incomplete_units":len(rows)-n,
        "invalid_rows":len(unmatched)}
    rule=f"{a.after} minus {a.before}, one difference per {a.unit} after {a.combine or 'one observation per condition'}"
    result={"counts":four_counts,"contrast":rule,"tested_column":a.value,"tie_rule":"exact equality after aggregation"}
    result["eligibility"]=dict(zip(labels,a.required)) if a.required else "at least one observed value per condition" if a.available else "complete observed cells with equal counts"
    if a.resolution is not None:result["tie_rule"]=f"Round estimates and differences to {a.resolution}, midpoint rule {a.rounding}, then compare to zero"
    if four_counts["incomplete_units"]:
        result["excluded"]=[{**r["identity"],"observed":r["numeric_counts"],"invalid_rows":r.get("invalid_rows",[])} for r in rows if not r["eligible"]][:15]
        result["exclusion_limit"]="Excluded units contribute no measurements, medians or votes. Their complete contrast is unknown. No imputation."
    if n:
        result.update(positive=sum(t>0 for t in complete),negative=sum(t<0 for t in complete),
                      ties=sum(t==0 for t in complete),mean=float(mean(complete)))
        left,right=(median([r['condition_estimates'][c] for r in rows if r['eligible']]) for c in labels)
        result["medians"]={"reference":float(left),"target":float(right),"target_minus_reference_medians":float(right-left),
                           "paired_difference":float(median(complete)),"includes_ties":True}
        if n<=20:
            result["contrasts"]=[{"unit":r["identity"],"change":float(r["difference"])} for r in rows if r["eligible"]]
    if a.sign:
        result["sign_test"]=sign_test(complete,a)
    elif n>1:
        df=n-1
        sd=float(stdev(complete))
        se=sd/math.sqrt(n)
        critical=quantile((1+a.level/100)/2,df)
        if critical>=999.99:raise ValueError("Quantile exceeds supported precision")
        width=critical*se
        result.update(sd=sd,se=se,df=df,confidence_percent=a.level,critical_t=critical,
                      ci=[result["mean"]-width,result["mean"]+width])
        if not sd:result["limit"]="No between-unit variation in these rounded pairs. A conventional t statistic is undefined."
        if len(technical)>n:
            pseudo_se=float(stdev(technical))/math.sqrt(len(technical))
            result['technical_sensitivity']={
                'count_only_factor_if_sd_fixed':math.sqrt(len(technical)/n),
                'incorrect_se_treating_technical_differences_as_independent':pseudo_se,
                'actual_se_ratio':se/pseudo_se if pseudo_se else None,
                'interpretation':'This is an explicit sensitivity comparison, not a reconstruction of an undocumented analysis.'}
    else:
        result['limit']='Fewer than two independent pairs. No Student interval.'
    if not a.repeat:
        result['matching_limit']='Technical IDs checked within conditions only.' if a.replicate else 'No matched technical differences inferred from row order.'
    if a.out:
        if a.out.resolve()==a.table.resolve():raise ValueError("Choose a new output path")
        a.out.parent.mkdir(parents=True,exist_ok=True)
        a.out.write_text(json.dumps({'summary':result,'units':rows,'invalid':unmatched},default=str,indent=2,ensure_ascii=False)+'\n')
        result["audit_file"]=str(a.out)
    return result


def audit_review(findings,summary,log,checks=None):
    """Locate unsupported precision comparisons in the reviewer's own calculations."""
    import re
    alerts=[]
    for row in log:
        result=row.get("result") or {}
        numbers=result.get("counts")
        if not numbers or "independent_differences" not in numbers:continue
        rule=result.get("sign_test",{}).get("decision_rule")
        if rule:
            for key,entry in (checks or {}).items():
                note=str(entry.get("note", "")) if isinstance(entry,dict) else ""
                if re.search(r"\b(?:no|missing|absent|without)\b[^.;\n]{0,75}(?:\balpha\b|α|significance (?:level|threshold))|(?:\balpha\b|α|significance (?:level|threshold))\W+(?:is |was )?(?:absent|missing|unstated|not (?:specified|given|reported))",note,re.I):
                    alerts.append(f"{key}: {row['id']} used {rule}. Check its source before saying alpha was missing. A sample size or power justification is a separate question.")
        raw=numbers.get("retained_readings",numbers["selected_rows"])
        technical=numbers.get("matched_technical_differences")
        independent=numbers["independent_differences"]
        if not technical or not independent or raw==technical:continue
        message=f"{row['id']}: {raw} retained readings, {technical} matched technical differences, {independent} independent differences."
        fields=[("summary",summary)]
        for item in findings:
            refs=item.get("recompute",[])
            if row['id'] in refs or len([x for x in log if 'counts' in x.get('result',{})])==1:
                fields.append((item['id']," ".join(str(item.get(s,"")) for s in ('title','reasoning','revision','severity_basis'))))
        for label,text in fields:
            if re.search(rf"(?<!\d){raw}\b[^.\n]{{0,38}}\b(?:treated |as )?independent (?:paired |pairs?\b|differences?)",text,re.I):
                alerts.append(f"{label}: compare the manuscript's literal unit with the reading count. {message}")
            sensitivity=result.get('technical_sensitivity') or {}
            factor=sensitivity.get("count_only_factor_if_sd_fixed")
            if factor is None:continue
            alternative=math.sqrt(raw/independent)
            for match in re.finditer(r"(?<!\d)(\d+\.\d+)\s*(?:[- ]?fold|times\b|×|倍)",text,re.I):
                printed=float(match[1])
                tolerance=0.51*10**(-len(match[1].split('.')[1]))
                if abs(printed-alternative)<=tolerance and abs(printed-factor)>tolerance:
                    alerts.append(f"{label}: reading-count factor {match[0]} may use the wrong denominator. {message} Fixed-SD factor {factor:.6g}.")
    for f in findings:
        for value in ('reasoning','severity_basis','revision'):
            text=str(f.get(value,''))
            for m in re.finditer(r"(?:sqrt\s*\(\s*|√\s*\(?)(\d+(?:\.\d+)?)\s*\)?\s*(?:≈|~=|=|~)\s*(\d+(?:\.\d+)?)",text,re.I):
                exact=math.sqrt(float(m[1]))
                tolerance=0.51*10**(-len(m[2].partition('.')[2]))
                if abs(exact-float(m[2]))>tolerance:
                    alerts.append(f"{f['id']}: arithmetic in {value}: {m[0]} should give {exact:.6g}.")
    return list(dict.fromkeys(alerts))
