"""Generate a battery performance SVG and numerical result from raw CSV and case settings."""
import argparse
import csv
import json
import math
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from cycling import plot, summarize
from conventions import normalize


def norm(k):
    return re.sub(r"[^\w]+", "", unicodedata.normalize("NFKC", str(k)).casefold()).replace("_","").replace("μ","u").replace("µ","u")


NAMES = {
    "cell": ("cell","cellid","sample","sampleid","battery","样品","电池编号"),
    "cycle": ("cycle","cycleno","cyclenumber","cycleindex","循环号","循环序号","循环"),
    "branch": ("branch","step","steptype","mode","status","stepname","工步类型","工步状态","工步名称"),
    "step_id": ("stepindex","stepnumber","stepid","stepno","工步号","工步序号"),
    "voltage": ("voltage","voltagev","voltagemv","potential","potentialv","电压v","电压mv","电压"),
    "capacity": ("capacity","capacitymah","capacityah","capacityuah","specificcapacitymahg","specificcapacitymahg1","capacityahkg","容量","容量mah","比容量mahg"),
    "charge_capacity": ("chargecapacity","chargecapacitymah","chargecapacityah","qchargemah","chargeqmah","充电容量mah","充电容量ah"),
    "discharge_capacity": ("dischargecapacity","dischargecapacitymah","dischargecapacityah","qdischargemah","放电容量mah","放电容量ah"),
    "current": ("current","currenta","currentma","currentua","电流","电流a","电流ma"),
    "time": ("time","times","timesec","testtimes","testtime","elapsedtime","elapsedtimes","timeh","时间s","测试时间s"),
    "record_id": ("rowid","recordid"), "sequence": ("acquisitionorder","sequence"),
    "complete": ("branchcomplete","complete","validendpoint")
}
MODE = {"branch":"branch","percycle":"branch","perbranch":"branch","branchcumulative":"branch","cyclecumulative":"branch","cumulative":"branch",
        "step":"step","perstep":"step","stepcumulative":"step","lifetime":"lifetime","global":"lifetime","globalcumulative":"lifetime",
        "incremental":"incremental","delta":"incremental","perrowincrement":"incremental","integratecurrent":"integrate","integration":"integrate"}


def select(obj,*keys,default=None):
    return next((obj[k] for k in keys if k in obj and obj[k] is not None),default)


def numeric(value):
    if value is None or str(value).strip().casefold() in {"","na","nan","null","n/a","--"}:return None
    n=float(value)
    return n if math.isfinite(n) else None


def columns(headers,s):
    explicit=s.get("columns",s.get("column_map",{}))
    out={}
    for key,aliases in NAMES.items():
        name=explicit.get(key)
        if isinstance(name,dict):name=name.get("column",name.get("name"))
        if name and name not in headers:raise ValueError(f"Configured {key} column missing: {name}")
        if not name:
            matches=[c for c in headers if norm(c) in aliases]
            if len(matches)>1:raise ValueError(f"Select one of the columns for {key}: {matches}")
            name=next(iter(matches),None)
        if name:out[key]=name
    if "cycle" not in out:raise ValueError("Map the CSV cycle column in columns")
    return out


def classify(row,c,s):
    value=(row.get(c.get("branch")) or "").strip()
    mapping=s.get("step_map",s.get("branch_map",{}))
    mapped=mapping.get(value,mapping.get(value.casefold(),value))
    k=norm(mapped)
    if k in {"rest","idle","pause","ocv","静置","搁置"}:return "rest"
    if "discharge" in k or "dchg" in k or "放电" in k or k in {"dch","dc","dis"}:return "discharge"
    if "charge" in k or "chg" in k or "充电" in k or k in {"ch"}:return "charge"
    convention=s.get("positive_current_branch")
    if convention and c.get("current"):
        i=numeric(row.get(c["current"]))
        if i is not None:
            if i==0:return "rest"
            if convention not in {"charge","discharge"}:raise ValueError("positive_current_branch must be charge or discharge")
            return convention if i>0 else ("charge" if convention=="discharge" else "discharge")
    raise ValueError(f"Cannot resolve step {value!r}; provide step_map or positive_current_branch")


def as_unit(s):
    return unicodedata.normalize("NFKC",str(s)).casefold().replace("μ","u").replace("µ","u").replace(" ","").replace("−","-")


def mass_g(s,cell):
    masses=select(s,"active_mass","active_material_mass","mass","mass_per_cell")
    if masses is None:
        for k in ("mg","g","ug"):
            if (v:=select(s,"active_mass_"+k,"active_material_mass_"+k,"mass_"+k)) is not None:masses={"value":v,"unit":k};break
    if isinstance(masses,dict) and "value" not in masses and cell in masses:masses=masses[cell]
    if isinstance(masses,dict):
        val=masses.get("value");unit=masses.get("unit",masses.get("units"))
    else:
        val=masses;unit=select(s,"active_mass_unit","mass_unit")
    if val is None:return None
    factor={"g":1,"mg":.001,"ug":.000001,"kg":1000}.get(as_unit(unit))
    if factor is None or float(val)<=0:raise ValueError(f"Invalid active mass for {cell}")
    return float(val)*factor


def cap_factor(header,unit):
    u=as_unit(unit or header)
    specific=any(x in u for x in ("/g","g-1","g⁻¹","/kg","kg-1"))
    if "mah" in u:f=1.
    elif "uah" in u:f=.001
    elif "ah" in u:f=1000.
    elif unit:raise ValueError(f"Unsupported capacity unit {unit}")
    else:raise ValueError(f"Specify capacity_unit for {header}")
    if specific and ("/kg" in u or "kg-1" in u):f/=1000
    return f,specific


def ce_convention(value):
    v=as_unit(value).replace("_over_","/").replace("_","").replace("capacity","").replace("q","").replace("(","").replace(")","").replace("*100%","").replace("×100%","").replace("×100","").replace("*100","")
    aliases={"discharge/charge":"discharge/charge","dis/chg":"discharge/charge","dis/ch":"discharge/charge","放电/充电":"discharge/charge",
             "charge/discharge":"charge/discharge","chg/dis":"charge/discharge","ch/dis":"charge/discharge","充电/放电":"charge/discharge"}
    if v not in aliases:raise ValueError(f"Unrecognized coulombic efficiency definition: {value}")
    return aliases[v]


def raw_table(path):
    sample=path.read_text(encoding="utf-8-sig")
    try:dialect=csv.Sniffer().sniff(sample[:8000],delimiters=",;\t")
    except csv.Error:dialect=csv.excel
    return list(csv.DictReader(sample.splitlines(),dialect=dialect))


def tidy(rows,s):
    c=columns(rows[0].keys(),s)
    mode=MODE.get(norm(select(s,"capacity_mode","counter_mode","capacity_recording","capacity_recording_mode",default="branch")))
    if not mode:raise ValueError("Choose branch, step, lifetime, incremental or integrate_current capacity_mode")
    if not any(k in c for k in ("capacity","charge_capacity","discharge_capacity")):
        if not all(k in c for k in ("current","time")):raise ValueError("Source lacks both capacity data and integration inputs")
        mode="integrate"
    output_basis=select(s,"capacity_basis","capacity_output",default="specific")
    if norm(output_basis) not in {"specific","specificcapacity","mahg","absolute","capacity","mah"}:raise ValueError("Choose specific or absolute capacity_basis")
    specific_out=norm(output_basis) in {"specific","specificcapacity","mahg"}
    out=[];totals=defaultdict(float);state={};flags={};gaps=[];phase={};block_state={};terminal={}
    indexed=list(enumerate(rows,2))
    if 'sequence' in c:
        def sort_key(pair):
            idx,row=pair;v=numeric(row[c['sequence']])
            if v is None:raise ValueError(f"Missing acquisition order at CSV row {idx}")
            return (str(row.get(c.get('cell')) or ''),v,idx)
        indexed.sort(key=sort_key)
    endpoint_words=set(s.get('complete_labels', ['done','completed','complete','finished','true','1','yes','end','结束']))
    interrupted_words=set(s.get('interrupted_labels',['interrupted','aborted','incomplete','truncated','false','0','no','中断']))
    require_terminal=s.get('require_terminal_status')
    if require_terminal is None:
        require_terminal=bool(re.search(r'ends? with|terminal status|last.*status|each block.*complete|终点|每段.*完成',str(s.get('missing_policy','')),re.I))

    for idx,r in indexed:
        cell=r.get(c.get("cell")) or s.get("cell_label","Cell")
        cy=numeric(r[c["cycle"]])
        if cy is None or not cy.is_integer():raise ValueError(f"Invalid cycle at CSV row {idx}")
        cy=int(cy);branch=classify(r,c,s)
        key=(cell,cy,branch)
        step=(r.get(c.get("step_id")) or branch).strip()
        prev=state.get(cell);new=prev is None or prev[:3]!=(cy,branch,step)
        bid=(cell,cy,branch,step)
        rec={"cell":cell,"cycle":cy,"branch":branch,"block":step,"row_id":r.get(c.get('record_id')) or str(idx),
             "capacity":None,"voltage":None,"branch_complete":""}
        if branch=="rest":
            out.append(rec); state[cell]=(cy,branch,step,None,None);continue
        col=c.get(branch+"_capacity") or c.get("capacity")
        raw=numeric(r.get(col));curr=numeric(r.get(c.get("current")));time=numeric(r.get(c.get("time")))
        branch_unit=select(s,branch+"_capacity_unit","capacity_unit")
        if mode=="integrate":
            current_unit=as_unit(s.get("current_unit") or c["current"]);time_unit=as_unit(s.get("time_unit") or c["time"])
            f=.001 if "ua" in current_unit else 1 if "ma" in current_unit else 1000 if current_unit.endswith("a") or "(a)" in current_unit else None
            h=1 if time_unit.endswith("h") or "(h)" in time_unit else 1/60 if "min" in time_unit else 1/3600 if ("s" in time_unit or "sec" in time_unit) else None
            if f is None or h is None:raise ValueError("Specify current_unit and time_unit for integration")
            if curr is None or time is None:
                flags[key]=False
            elif not new and prev[3] is not None and prev[4] is not None:
                dt=time-prev[4]
                if dt<0:flags[key]=False
                else:totals[key]+=abs((prev[3]+curr)/2)*dt*f*h
            val=totals[key] if curr is not None and time is not None else None
            native_specific=False
        else:
            if not col: raise ValueError(f"No recorded capacity column for {branch}")
            f,native_specific=cap_factor(col,branch_unit)
            val=None if raw is None else raw*f
            if val is not None:
                if val<0:
                    if s.get("capacity_convention")=="magnitude":val=abs(val)
                    else:raise ValueError(f"Negative capacity in row {idx}; specify signed magnitude convention if applicable")
                if mode=="incremental":
                    totals[key]+=val;val=totals[key]
                elif mode=="lifetime":
                    if new and key not in phase:phase[key]=val
                    if key not in phase:flags[key]=False;val=None
                    else:val-=phase[key]
                elif mode=="step":
                    if bid not in block_state:
                        base=(val if s.get("counter_origin")=="first_sample" else 0.)
                        block_state[bid]=[base,0.]
                    base,prior=block_state[bid]
                    if base is None:
                        flags[key]=False;val=None
                    else:
                        local=val-base
                        if local < prior-1e-10:
                            raise ValueError(f"Counter fell within block {step} at row {rec['row_id']}; check sort order or declare the reset block.")
                        totals[key]+=local-prior
                        block_state[bid][1]=local;val=totals[key]
            elif mode=="step" and bid not in block_state and s.get("counter_origin")=="first_sample":
                flags[key]=False;block_state[bid]=[None,0.]
            elif mode=="incremental":flags[key]=False
        if specific_out != native_specific and val is not None:
            mass=mass_g(s,cell)
            if mass is None:raise ValueError(f"Active mass of {cell} required for conversion")
            val=val/mass if specific_out else val*mass
        if val is None:gaps.append(idx)
        v=numeric(r.get(c.get("voltage")));v_unit=as_unit(s.get("voltage_unit") or c.get("voltage",""))
        rec["voltage"]=v/1000 if v is not None and "mv" in v_unit else v
        rec["capacity"]=val
        flag=(r.get(c.get("complete")) or "").strip().lower()
        terminal[bid]=(flag,val is not None)
        if flag in interrupted_words:flags[key]=False
        if flag in ("false","0","no","incomplete"):flags[key]=False
        if flag in ("true","1","yes","complete") and key not in flags:flags[key]=True
        rec["branch_complete"]="false" if flags.get(key) is False or val is None else "true"
        out.append(rec);state[cell]=(cy,branch,step,curr,time)
    last={key[:3]:[] for key in terminal}
    for bid,(status,has_count) in terminal.items():
        last[bid[:3]].append(has_count and (not require_terminal or status in endpoint_words))
    for rec in out:
        k=(rec['cell'],rec['cycle'],rec['branch'])
        if k in last:
            rec['branch_complete']='true' if all(last[k]) and flags.get(k,True) else 'false'
    return out,("Specific capacity (mAh g⁻¹)" if specific_out else "Capacity (mAh)"),gaps


def run(raw,config,out):
    s=normalize(json.loads(config.read_text(encoding="utf-8-sig")));rows=raw_table(raw)
    if not rows:raise ValueError("No measurement rows in the CSV")
    records,label,gaps=tidy(rows,s); cells={r["cell"] for r in records}
    baseline=select(s,"reference_cycles","reference_cycle","retention_base_cycle","retention_reference_cycle","baseline_cycle","retention_baseline_cycle")
    refs={cell:int(baseline[cell]) for cell in cells if cell in baseline} if isinstance(baseline,dict) else (
        {cell:int(baseline) for cell in cells} if baseline is not None else {})
    targets=select(s,"target_cycles","profile_cycles","selected_cycles")
    if isinstance(targets,dict):selected={c:[int(x) for x in targets[c]] for c in targets}
    elif targets is not None:selected={c:[int(x) for x in (targets if isinstance(targets,list) else [targets])] for c in cells}
    else:selected={}
    perf=select(s,"performance_branch","performance_capacity","capacity_type",default="discharge")
    retention=select(s,"retention_branch","retention_capacity_type","capacity_for_retention",default=perf)
    if perf not in ("charge","discharge") or retention not in ("charge","discharge"):raise ValueError("Choose charge or discharge capacity for performance and retention")
    ce=ce_convention(select(s,"ce_convention","ce_definition","efficiency_definition","coulombic_efficiency_definition",default="discharge/charge"))
    spec=dict(s,capacity_label=s.get("capacity_label",label),reference_cycles=refs,profile_cycles=selected,performance_branch=perf,
              retention_branch=retention,ce_convention=ce,panels=s.get("panels",["profiles","performance","retention"]),show_efficiency=s.get("show_efficiency",True))
    if any(p in spec["panels"] for p in ("retention","percentages")) and len(refs)!=len(cells):raise ValueError("Set the retention reference cycle for each cell")
    width=select(s,"width_mm","figure_width_mm","target_width_mm")
    if width is not None:spec["inches"]=[float(width)/25.4,float(s.get("height_mm",s.get("figure_height_mm",float(width)*.50)))/25.4]
    profiles,summary=summarize(records,spec)
    if not summary:raise ValueError("No valid branch capacity measurements")
    desired=s.get('cycles')
    if isinstance(desired,list):
        by={(row['cell'],row['cycle']):row for row in summary}
        for cell in cells:
            for cy in map(int,desired):
                by.setdefault((cell,cy),dict(cell=cell,cycle=cy,charge=None,discharge=None,efficiency_pct=None,retention_pct=None,
                                             reference_cycle=refs.get(cell),incomplete_branches=""))
        summary=[r for (cell,cy),r in sorted(by.items()) if cy in set(map(int,desired))]
    observed={}
    for row in records:
        if row['branch']!='rest':
            key=(row['cell'],row['cycle'],row['branch'])
            if key not in observed or row['capacity'] is not None:observed[key]=row['capacity']
    issues=[];metric_rows=[]
    unit_suffix='mAh_g' if label.startswith("Specific") else 'mAh'
    for z in summary:
        row=dict(cell=z['cell'],cycle=z['cycle'],retention_pct=z['retention_pct'],efficiency_pct=z['efficiency_pct'])
        for b in ('charge','discharge'):
            key=(z['cell'],z['cycle'],b);row[b+'_'+unit_suffix]=z[b]
            if z[b] is None:
                issues.append(f"Cycle {z['cycle']} ({z['cell']}): {b} "+("interrupted or missing endpoint" if key in observed else "absent"))
        k=(z['cell'],z['cycle'],'discharge')
        row['partial_discharge_'+unit_suffix]=observed.get(k) if z['discharge'] is None else None
        metric_rows.append(row)
    blanks=[r['row_id'] for r in records if r['branch']!='rest' and r['voltage'] is None]
    spec['panel_notes']=issues
    out.mkdir(parents=True,exist_ok=True);plot(spec,profiles,summary,out/"figure.svg")
    missing=[(r['cell'],r['cycle']) for r in summary if r['efficiency_pct'] is None or (refs and r['retention_pct'] is None)]
    result={"status":"partial" if gaps or missing else "complete","figure":"figure.svg","cycles":summary,
            "sources":[raw.name,config.name],"capacity_units":spec['capacity_label'],"efficiency_definition":ce,
            "retention_branch":retention,"reference_cycles":refs,"missing_capacity_csv_rows":gaps,
            "missing_derived_metrics":missing}
    result['artifacts']=['figure.svg'];result['cycle_metrics']=metric_rows
    masses=[(c,mass_g(s,c)) for c in sorted(cells)]
    mass_note="; ".join(f"{c}: active mass {v:.9g} g" for c,v in masses if v is not None) or "no active mass supplied"
    result['quality_notes']=[
        f"Counter units {s.get('capacity_unit','from column')}; {mass_note}. Convert absolute charge to mAh before dividing by mass in grams for specific capacity. Output: {label}.",
        f"Counter mode: {s.get('capacity_mode','branch')}; block origin: {s.get('counter_origin','as recorded')}. Sorting: {s.get('columns',{}).get('sequence','source order')}.",
        *(["Each counter reset starts a new block. Subtract its first recorded counter from its endpoint and sum the increments within the same cycle and direction. For voltage coordinates carry the preceding measured block increments."] if s.get('counter_origin')=='first_sample' else []),
        f"Retention reference {refs} ({retention}); efficiency = 100 × {ce}.",
        *issues, *([f"Missing voltage at source rows {', '.join(blanks)}. Voltage paths split; their valid counters are retained."] if blanks else [])]
    casefile=config.parent/"case.json"
    case=json.loads(casefile.read_text()) if casefile.is_file() else {}
    if "case_id" in s or "case_id" in case:result["case_id"]=s.get("case_id",case.get("case_id"))
    if blanks:result["status"]="partial"
    (out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    return summary


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv",type=Path)
    p.add_argument("settings",type=Path)
    p.add_argument("output",type=Path)
    a=p.parse_args();print(f"{len(run(a.csv,a.settings,a.output))} cycle summaries generated")
