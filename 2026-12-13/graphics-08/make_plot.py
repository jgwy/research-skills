"""Render an independent-unit summary from a measurement CSV and a study design."""
import argparse
import csv
import json
import math
import re
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import t
from design_rules import id_columns, filter_values, stat_settings, error_settings, artwork


def key(value):
    return re.sub(r"[^a-z0-9]+", "", str(value).casefold())


def pick(mapping, names, default=None):
    by_key = {key(k): v for k, v in mapping.items()}
    return next((by_key[key(k)] for k in names if key(k) in by_key), default)


def resolve_column(settings, names, header, required=False):
    value = pick(settings, names)
    if isinstance(value, dict):
        value = pick(value, ["column", "field", "name", "id_column"])
    if isinstance(value, str) and value in header:
        return value
    candidates = {key(x) for x in names}
    matches = [field for field in header if key(field) in candidates]
    if len(matches) == 1:
        return matches[0]
    if required or isinstance(value, str):
        raise ValueError(f"Specify the {names[0]} column from {header}.")
    return None


def run(raw, design_path, output):
    design = json.loads(design_path.read_text(encoding="utf-8"))
    schema = {**design, **design.get("columns", {}), **design.get("column_mapping", {})}
    with raw.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        header, rows = reader.fieldnames, list(reader)
    group = resolve_column(schema, ["group_col","group_column","condition_column","group","condition","treatment"], header, True)
    unit_columns = id_columns(schema, ["unit_columns","independent_unit_columns","unit_id_columns","sample_id_columns"],header)
    if unit_columns is None:
        unit = resolve_column(schema, ["unit_col","unit_column","sample_col","sample_id_col","sample_id_column","subject_id_column","biological_id","biological_unit","biological_unit_col","biological_replicate_col","individual_id_column","subject_col","individual_col","individual_id","biological_sample_col","bio_id","bio_sample_id","sample_id","unit_id","subject_id","donor_id","individual","sample"], header, True)
        unit_columns=[unit]
    value = resolve_column(schema, ["value_col","value_column","measurement_col","measurement_column","response","measurement","value"], header, True)
    tech = resolve_column(schema, ["tech_rep_col","technical_replicate_col","technical_replicate_column","technical_id_col","technical_id","replicate_col","technical_replicate","tech_rep","replicate","replicate_id"], header)
    pairing = pick(design, ["paired","paired_design","pairing","is_paired"], False)
    if isinstance(pairing, dict):
        schema.update({k:v for k,v in pairing.items() if k not in ("enabled","paired")})
        pairing = pick(pairing,["enabled","paired"],True)
    paired = pairing is True or key(pairing) in {"yes","paired","true","within","repeatedmeasures"}
    pair_columns = id_columns(schema,["pair_columns","pair_id_columns","paired_by_columns"],header)
    pair = resolve_column(schema, ["pair_col","pair_id_column","pairing_col","pairing_column","pair_id_col","pair_column","pair_id","paired_by","pair_by"], header)
    if not pair_columns: pair_columns=[pair] if pair else unit_columns
    scale = key(pick(design,["scale","analysis_scale","transform","stat_scale","statistical_scale","data_scale"],"log10" if re.search(r"log(?:arithm|10)|geometric",str(design.get("aggregation","")),re.I) else "linear"))
    if scale not in {"linear","arithmetic","identity","none","log10","log","geometric","logarithmic"}: raise ValueError("Unsupported scale: "+scale)
    log = scale in {"log10","log","geometric","logarithmic"}
    err = pick(design,["error","errors","error_bar","error_bars","error_type","error_bar_type","errorbar","errorbar_type"],"sd")
    if isinstance(err,dict):
        level=float(pick(err,["level","confidence_level"],.95)); err=pick(err,["type","method","kind"],"ci")
    else: level=float(pick(design,["confidence_level","ci_level"],.95))
    level = level / 100 if level > 1 else level
    if not 0 < level < 1: raise ValueError("Invalid confidence level")
    kind,level=error_settings(err,level)
    if not 0<level<1: raise ValueError("Invalid confidence level")
    agg=stat_settings(design)
    flags=filter_values(design,header,True)
    blocked=filter_values(design,header,False)
    style=artwork(design,value)
    grouped=defaultdict(lambda: defaultdict(list))
    pair_of={};seen=defaultdict(set);reject=defaultdict(set);omitted=0
    for i,r in enumerate(rows,1):
        g=r[group].strip(); v=r[value].strip()
        u=tuple(r[c].strip() for c in unit_columns)
        p=tuple(r[c].strip() for c in pair_columns) if paired else u
        if not g or not all(u) or not all(p):
            omitted+=1;continue
        seen[p].add(g)
        if (g,u) in pair_of and pair_of[g,u]!=p:
            raise ValueError("One unit maps to different paired keys within the same condition.")
        pair_of[g,u]=p
        reasons=[f"{c}={r[c].strip()}" for c,permitted in flags.items() if r[c].strip().casefold() not in permitted]
        reasons.extend(f"{c}={r[c].strip()}" for c, forbidden in blocked.items() if r[c].strip().casefold() in forbidden)
        try:n=float(v)
        except (ValueError,TypeError):n=float("nan")
        if not math.isfinite(n):reasons.append("missing or nonfinite measurement")
        elif log and n<=0:reasons.append("nonpositive measurement on log10 scale")
        rep=r[tech].strip() if tech else str(i)
        if not rep:reasons.append("missing technical replicate identifier")
        if reasons:
            reject[p,g].update(reasons);omitted+=1;continue
        grouped[g,u][rep].append(math.log10(n) if log else n)
    order=pick(design,["group_order","groups","conditions","order"],list(dict.fromkeys(g for g,u in pair_of)))
    if not isinstance(order,list): raise ValueError("Group order must be a list")
    order=[str(g) for g in order]
    if not order or len(set(order))!=len(order): raise ValueError("Expected distinct named groups")
    missing_groups=set(g for g,u in pair_of)-set(order)
    if missing_groups: raise ValueError("Group order omits observed groups: "+str(sorted(missing_groups)))
    aggregate=np.median if agg=="median" else np.mean
    cells={g:{} for g in order}
    for (g,u),reps in grouped.items():
        p=pair_of[g,u] if paired else u
        if p in cells[g]: raise ValueError("Multiple independent units map to one pair and condition; specify the sampling hierarchy")
        cells[g][p]=float(aggregate([aggregate(vals) for vals in reps.values()]))
    retained=set.intersection(*(set(cells[g]) for g in order)) if paired else set()
    dropped=sorted(set(seen)-retained) if paired else []
    excluded=[]
    for p in dropped:
        missing=[g for g in order if p not in cells[g]]
        notes=[f"{g}: "+("; ".join(sorted(reject[p,g])) if g in seen[p] else "no measurement row") for g in missing]
        excluded.append({**dict(zip(pair_columns,p)),"missing_conditions":missing,"reason":"; ".join(notes)})

    if paired: cells={g:{p:v for p,v in cells[g].items() if p in retained} for g in order}
    invert=lambda v:10**v if log else v
    fig,ax=plt.subplots(figsize=(max(4.6,1.25*len(order)),3.8),layout="constrained")
    metrics={}
    allids=sorted(set.union(*(set(cells[g]) for g in order)))
    jitter=bool(style.get("jitter",not paired))
    jit={p:float(v) if jitter and len(allids)>1 else 0. for p,v in zip(allids,np.linspace(-.12,.12,len(allids)))}
    point_color=style.get("point_color","#246e77");line_color=style.get("line_color","#8999a5");summary_color=style.get("summary_color","#a44624")
    offset=float(style.get("summary_offset",.23))

    if paired:
        for p in sorted(retained):
            ax.plot([idx+jit[p] for idx in range(len(order))],[invert(cells[g][p]) for g in order],color=line_color,lw=.7,zorder=1)
    for idx,g in enumerate(order):
        vals=np.asarray(list(cells[g].values()));n=len(vals)
        metrics[g]={"n":n,"center":None,"lower":None,"upper":None}
        if not n: continue
        center=float(np.mean(vals)); width=None
        if n>1:
            sd=float(np.std(vals,ddof=1))
            width=sd if kind=="sd" else sd/np.sqrt(n) * (t.ppf((1+level)/2,n-1) if kind=="ci" else 1)
        c=invert(center);lo=invert(center-width) if width is not None else None;hi=invert(center+width) if width is not None else None
        metrics[g].update(center=c,lower=lo,upper=hi)
        ax.scatter([idx+jit[p] for p in cells[g]],[invert(v) for v in vals],s=28,facecolors=point_color,edgecolors=point_color,zorder=3)
        if lo is not None: ax.errorbar(idx+offset,c,yerr=[[c-lo],[hi-c]],fmt="D",color=summary_color,markersize=5,capsize=4,zorder=4)
        else: ax.plot(idx+offset,c,"D",color=summary_color,ms=5)
    if log: ax.set_yscale("log",base=10)
    ax.set_xticks(range(len(order)),[f"{g}\n(n={metrics[g]['n']})" for g in order])
    ax.set_xlim(-.55,len(order)-.45); ax.margins(y=.13)
    if "ylim" in style:
        low,high=map(float,style["ylim"])
        if not low<high or (log and low<=0):raise ValueError("Invalid requested vertical plot range")
        values=[invert(v) for cell in cells.values() for v in cell.values()]
        values.extend(v for row in metrics.values() for k,v in row.items() if k in ("lower","upper") and v is not None)
        if any(v<low or v>high for v in values):
            raise ValueError("Requested axis range would clip observed data or an error endpoint.")
        ax.set_ylim(low,high)
    ax.set_ylabel(str(style["ylabel"]))

    centername="geometric mean" if log else "arithmetic mean"
    errorname={"sd":"sample standard deviation","sem":"standard error of the mean","ci":f"{100*level:g}% Student t confidence interval"}[kind]
    counts=", ".join(f"{g}: n={metrics[g]['n']}" for g in order)
    caption=f"Each filled point represents one independent sample after technical replicates were aggregated by the {agg}. Diamonds indicate the {centername}; error bars show the {errorname}. Sample counts: {counts}."
    if paired: caption+=f" Lines connect repeated observations on the same unit; {len(retained)} complete pairs are shown. {len(dropped)} incomplete pair(s) were excluded across all conditions."
    if log:caption+=" Aggregation and interval calculations used log10 measurements; the plot shows back-transformed values."
    if omitted:caption+=f" {omitted} row(s) were omitted for missing data, QC or analysis-scale eligibility."
    if any(m['n']<2 for m in metrics.values()): caption+=" Error bars are undefined where fewer than two independent samples remain."
    output.mkdir(parents=True,exist_ok=True)
    fig.savefig(output/"figure.svg");fig.savefig(output/"figure.png",dpi=600);plt.close(fig)
    (output/"caption.txt").write_text(caption+"\n",encoding="utf-8")
    case_path=raw.parent/"case.json"
    case=json.loads(case_path.read_text()) if case_path.exists() else design
    result={"case_id":case.get("case_id"),"figure_svg":"figure.svg","figure_png":"figure.png","caption":"caption.txt","summary":metrics,"excluded_incomplete_pairs":[p[0] if len(p)==1 else dict(zip(pair_columns,p)) for p in dropped],"excluded":excluded,"status":"success" if all(v["n"] for v in metrics.values()) else "partial"}
    result["unit_columns"]=unit_columns
    result["groups"]=[{group:g,**m} for g,m in metrics.items()]
    fields=(case.get("output_contract") or {}).get("groups","")
    requested=re.search(r"\{([^{}]+)\}",str(fields))
    if requested:
        for rec in result["groups"]:
            for label in map(str.strip,requested[1].split(",")):
                if label in ("condition","group","group_name"):rec[label]=rec[group]
                for stem in ("center","lower","upper"):
                    if label.startswith(stem+"_") and label[len(stem)+1:].casefold()==value.rsplit("_",1)[-1].casefold():
                        rec[label]=rec[stem]
    result["artifacts"]=["figure.svg","figure.png","caption.txt"]
    result["limitations"]=[row["reason"] for row in excluded]
    for k, spec in (case.get("output_contract") or {}).items():
        if k not in result:
            for file in ("figure.svg","figure.png","caption.txt"):
                if file in str(spec): result[k]=file;break
    (output/"result.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    return metrics


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("raw","design","output"):p.add_argument(name,type=Path)
    a=p.parse_args();run(a.raw,a.design,a.output)
