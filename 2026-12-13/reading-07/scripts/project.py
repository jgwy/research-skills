"""Project a source-verified extraction onto the user's own tables and filenames in one pass."""
import argparse
import csv
import json
import math
import os
import re
from pathlib import Path
from collections import Counter,defaultdict
import units


def rooted(base, name):
    p=Path(name)
    candidate=(p if p.is_absolute() else base/p).resolve()
    if candidate==base.resolve() or not candidate.is_relative_to(base.resolve()):
        raise ValueError(f"Expected a file beneath {base}: {name}")
    return candidate


def table(root,spec):
    if isinstance(spec,list):
        return [r for part in spec for r in table(root,part)]
    if isinstance(spec,str):spec={"file":spec}
    p=rooted(root,spec["file"])
    if p.suffix.lower() in (".csv",".tsv"):
        with p.open(encoding="utf-8-sig",newline="") as f:
            return list(csv.DictReader(f,delimiter="\t" if p.suffix.lower()==".tsv" else ","))
    if p.suffix.lower()==".json":
        v=json.loads(p.read_text(encoding="utf-8-sig"))
        path=spec.get("path",[])
        if isinstance(path,str):path=path.split(".") if path else []
        for k in path:v=v[k]
        if not isinstance(v,list) or any(not isinstance(x,dict) for x in v):raise ValueError(f"{p.name}: provide path list to an array of records")
        return v
    if p.suffix.lower() in (".jsonl",".ndjson"):
        return [json.loads(line) for line in p.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    raise ValueError(f"Unsupported input table: {p.name}; export the source table to CSV or JSON first.")


def fields(record,spec):
    return {k:record.get(column,"") for k,column in spec.items() if k!="key"}


def key(record,spec):
    names=spec["key"] if isinstance(spec["key"],list) else [spec["key"]]
    return tuple(str(record.get(n,"")).strip() for n in names)


def unit_name(s):
    return units.clean_unit_text(str(s or "")).replace(" ","")


def normalize(value,unit,rule,decimal,missing):
    normalized_missing={str(t).strip().lower() for t in missing}
    token=str(value).strip()
    bracket=re.fullmatch(r"\[([^\]]+)\]\s*(.*)",token)
    if bracket:
        body,suffix=bracket.groups()
        if ";" in body: parts=body.split(";")
        elif decimal == "." and body.count(",")==1: parts=body.split(",")
        else: parts=re.split(r",\s+",body)
        if len(parts)==2:
            token=parts[0].strip()+" to "+parts[1].strip()+(" "+suffix if suffix else "")
    p=units.parse_value(token,decimal=decimal,missing=normalized_missing)
    kind=p.get("kind");op=p.get("qualifier","")
    nums=dict(value=None,low=None,high=None,uncertainty=None)
    if kind in ("missing","below_detection"):return "unknown",nums,"missing","No quantitative value in source token."
    if kind not in ("range","interval","number","uncertainty","plusminus","censored","qualified","point") and p.get("value") is None and p.get("vmin") is None:
        return "unknown",nums,"unparsed","Cannot establish a number or interval."
    src=str(unit or p.get("unit_text") or "").strip()
    if not src:return "unknown",nums,"unit","Source does not specify a unit."
    dest=str(rule.get("target",""));declared=rule.get("transforms") or {}
    transforms={unit_name(k):v for k,v in declared.items()}
    def transform(u):
        if unit_name(u) in transforms:
            pair=transforms[unit_name(u)]
            return (float(pair[0]),float(pair[1])) if isinstance(pair,list) else (float(pair),0)
        if unit_name(u)==unit_name(dest):return 1.,0.
        z,_,_=units.convert(0,u,dest);o,_,_=units.convert(1,u,dest)
        return o-z,z
    try:
        a,b=transform(src)
        if not math.isfinite(a) or not math.isfinite(b) or a<=0: raise ValueError("invalid measurement transform")
        if p.get("unit_text") and unit and transform(p["unit_text"])!=(a,b):raise ValueError("conflicting inline and column units")
    except (ValueError,TypeError,units.UnitError,ArithmeticError) as e:
        return "unknown",nums,"unit",f"Cannot establish conversion for {src}: {e}"
    absolute=lambda q: None if q is None else a*float(q)+b
    if p.get("vmin") is not None and p.get("vmax") is not None:
        nums.update(low=absolute(p['vmin']),high=absolute(p['vmax']));resolved="interval"
    elif op in ("<","<=","≤",">",">=","≥"):
        resolved={"<":"lt","<=":"le","≤":"le",">":"gt",">=":"ge","≥":"ge"}[op]
        nums["high" if resolved in ("lt","le") else "low"]=absolute(p['value'] if p.get('value') is not None else p.get('vmax') if resolved in ('lt','le') else p.get('vmin'))
    elif p.get('value') is not None:
        nums['value']=absolute(p['value']);resolved="point"
        if p.get("unc") is not None:
            resolved="pm";nums['uncertainty']=abs(a)*float(p["unc"])
    else:return "unknown",nums,"unparsed","Unrecognized measurement form."
    return resolved,nums,None,f"{src} to {dest}: absolute = {a:g} * source + {b:g}; uncertainty = {abs(a):g} * original uncertainty"


def build(root,out,plan):
    root=root.resolve();out=out.resolve()
    data=table(root,plan['data']); rs=plan['row'];refspec=plan.get('ref',{});has_ref=bool(plan.get('reference'))
    refs=table(root,plan['reference']) if has_ref else []
    lookup=defaultdict(list)
    for rec in refs: lookup[key(rec,refspec)].append(rec)
    filenames=plan['files']; names={k:rooted(out,v) for k,v in filenames.items()}
    if len(set(names.values()))!=len(names):raise ValueError("Distinct deliverables require distinct filenames")
    for path in names.values():path.parent.mkdir(parents=True,exist_ok=True)
    out.mkdir(parents=True,exist_ok=True)
    missing=plan.get('missing',['','NR','NA','not reported']);locales=plan.get('locales',{})
    reltol=float(plan.get('rtol',1e-9));abstol=float(plan.get('atol',1e-9))
    if min(reltol,abstol)<0:raise ValueError("Tolerances must be nonnegative.")
    labels=plan.get('decisions',{});kinds=plan.get('kinds',{});bykey=defaultdict(list)
    observed=[];sources=set();formulas=set();ids=set()
    for ordinal,row in enumerate(data,1):
        rf=fields(row,rs);identity=key(row,rs);rid=str(rf.get('id') or ordinal)
        if rid in ids:raise ValueError("Repeated row ID "+rid+"; use distinct extraction IDs.")
        ids.add(rid)
        hits=lookup.get(identity,[]) if has_ref else [row]
        ref=hits[0] if len(hits)==1 and all(identity) else {}
        native=fields(ref,refspec) if has_ref else rf
        prop=native.get('property') or rf.get('property','')
        rule=plan.get('properties',{}).get(str(prop),plan.get('default_property',{}))
        sourcevalue=rf.get('value',''); srcunit=rf.get('unit','')
        code=rule.get("rule",str(prop));target=str(rule.get('target',''))
        locale=str(rf.get('locale',plan.get('locale','auto')))
        decimal=locales.get(locale,locale if locale in ('.',',','auto') else 'auto')
        kind,numbers,fault,note=normalize(sourcevalue,srcunit,rule,decimal,missing) if rule else ("unknown",dict(value=None,low=None,high=None,uncertainty=None),"unit","No authorized measurement unit for the property.")
        if not fault:formulas.add(note)
        if len(hits)!=1 or not all(identity):fault="identity";note="Missing or nonunique physical-source identity."
        if not fault and has_ref and "value" in refspec:
            refkind,expected,refbad,reflog=normalize(native.get('value',''),native.get('unit',''),rule,plan.get('ref_decimal','.'),missing)
            if refbad or kind!=refkind or any((v is None)!=(expected[n] is None) or v is not None and abs(v-expected[n])>max(abstol,reltol*abs(expected[n])) for n,v in numbers.items()):
                fault="conflict";note="Normalized extraction disagrees with the source value, qualifier, interval or uncertainty."
        if fault:code=plan.get('fault_rules',{}).get(fault,code)
        item=dict(row=row,ref=ref,rid=rid,key=identity,kind=kind,num=numbers,target=target,rule=code,
                  decision=('review_'+fault) if fault else 'keep',canonical=rid if not fault else '',note=note,
                  native=native,ordinal=ordinal,property=prop)
        observed.append(item)
        if native.get('source'):sources.add(str(native['source']))
        if not fault:bykey[identity].append(item)
    for group in bykey.values():
        if len(group)<2:continue
        if not has_ref:
            shape=lambda x:(x['kind'],x['target'],tuple(x['num'].values()))
            if len({shape(x) for x in group})>1:
                for x in group:x.update(decision='review_conflict',canonical='',note='Incompatible extractions for one physical identity.')
                continue
        keeper=min(group,key=lambda x:x['rid']) if plan.get('select','first')=='lowest_id' else group[0]
        for x in group:
            if x is not keeper:x.update(decision='duplicate',canonical=keeper['rid'],note='Further agreeing extraction of one physical observation.')
    def project(item):
        result={}
        mapped={"id":item['rid'],"key":" / ".join(item['key']),"row_number":item['ordinal'],
                "property":item['property'],"target":item['target'],"rule":item['rule'],"kind":kinds.get(item['kind'],item['kind']),
                "decision":labels.get(item['decision'],item['decision']),"canonical":item['canonical'],"note":item['note'],**item['num']}
        for dest,field in plan['columns'].items():
            if field.startswith('row.'):v=item['row'].get(field[4:],'')
            elif field.startswith('ref.'):v=item['ref'].get(field[4:],'')
            elif field in mapped:v=mapped[field]
            else:raise ValueError("Unknown output field mapping: "+str(field))
            result[dest]="" if v is None else v
        return result
    def write_table(path,items):
        with path.open("w",encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(plan['columns']),delimiter='\t' if path.suffix.lower()=='.tsv' else ',',lineterminator='\n')
            w.writeheader();w.writerows(project(x) for x in items)
    write_table(names['full'],observed)
    if names.get('ready'):write_table(names['ready'],[x for x in observed if x['decision']=='keep'])
    flags=[x for x in observed if x['decision'].startswith('review_')]
    lines=['# Source review','']
    for x in flags:
        lines.append(f"- {x['rid']} | {' / '.join(x['key'])} | {x['native'].get('locator','')} | {x['note']}")
    lines+=['','Only additional agreeing extractions of the same physical observation are duplicates. Distinct physical identities remain separate.','',*sorted(formulas)]
    if names.get('review'):names['review'].write_text('\n'.join(lines)+'\n')
    counts=Counter(labels.get(x['decision'],x['decision']) for x in observed)
    case=json.loads((root/'case.json').read_text(encoding='utf-8-sig'))
    meta={'case_id':case.get('case_id') or case.get('id'),'status':'partial' if flags else 'complete',
          'artifacts':{k:str(p.relative_to(out)) for k,p in names.items() if k!='result'},
          'counts':dict(counts),'sources':sorted(sources),'conversions':sorted(formulas),
          'limitations':sorted(set(x['note'] for x in flags)),'rows':len(observed)}
    if not flags:
        meta["limitations"]=["Coverage is limited to the supplied rows, declared identities and conversion rules."]
    if not sources:
        meta["sources"]=[plan.get("reference") or plan["data"]]
    for k,role in plan.get('result_fields',{}).items():
        if role not in meta:raise ValueError("Unknown result field "+str(role))
        meta[k]=meta[role]
    names.get('result',out/'result.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2)+'\n')
    print(f"Saved {len(observed)} rows; {len(flags)} await source review. Outputs: "+', '.join(str(x.relative_to(out)) for x in names.values()))
    print("Remaining contract keys:",[k for k in case.get('output_contract',{}) if k not in meta])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=['inspect','build'])
    p.add_argument('--input',type=Path,default=Path('/input'));p.add_argument('--output',type=Path,default=Path('/app/output'));p.add_argument('--plan',type=Path)
    a=p.parse_args()
    if a.mode=='build':
        if not a.plan:p.error('build requires --plan')
        build(a.input,a.output,json.loads(a.plan.read_text()));return
    case=json.loads((a.input/'case.json').read_text());print(json.dumps(case,ensure_ascii=False)[:7000])
    for path in sorted(a.input.rglob('*')):
        if not path.is_file() or path.name=='case.json':continue
        name=path.relative_to(a.input).as_posix()
        try:
            rows=table(a.input,name);print(name,len(rows),'rows; sample keys:',list(rows[0])[:30] if rows else [])
        except (ValueError,KeyError,UnicodeError):print(name,'read as supporting material')
if __name__=='__main__':main()
