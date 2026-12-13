"""Reconcile a fixed bibliography with saved searches while retaining native record identities."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import re

import srclib as S


def get(row,*keys,default=None):
    return next((row[key] for key in keys if row.get(key) is not None and row[key]!=""),default)


def normalize(row):
    r=S.rec_generic(row)
    if not r["authors"] and row.get("first_author"):
        r["authors"]=[str(row["first_author"])]
    if not r["year"]:
        r["year"]=S.first_int(get(row,"first_online_year","online_year","published_online","online_date","issued_year"))
    return {"title":r["title"],"doi":r["doi"],"pmid":r["pmid"],"year":r["year"],
            "author":S.family(r["authors"][0]) if r["authors"] else ""}


def identity(a,b):
    exact=[f"{k} {a[k]}" for k in ("doi","pmid") if a[k] and a[k]==b[k]]
    differences=[f"{k} {a[k]} vs {b[k]}" for k in ("doi","pmid","author","year") if a[k] and b[k] and a[k]!=b[k]]
    title=S.norm_title(a["title"])
    same=bool(title and title==S.norm_title(b["title"]))
    if exact:
        id_conflict=any(d.startswith(("doi ","pmid ")) for d in differences)
        if id_conflict or (title and b["title"] and S.title_sim(a["title"],b["title"])<.5):
            return "unresolved","identifier/metadata conflict: "+", ".join(exact+differences)
        return "confirmed",", ".join(exact)
    if same:
        if not differences and a["author"] and b["author"] and a["year"] and b["year"]:
            return "confirmed",f"exact normalized title, first author {a['author']} and year {a['year']}"
        return "unresolved","same title, "+(", ".join(differences) or "incomplete author or year")
    if a["author"] and a["author"]==b["author"] and a["year"]==b["year"] and S.title_sim(a["title"],b["title"])>=.90:
        return "unresolved","similar title and aligned contributor metadata; verify edition and identifier"
    return "none",""


def bibliography(args):
    rows=[];aliases=[];outside=[];seen=set();pending=[]
    exclusions={}
    for spec in args.exclude:
        key,sep,reason=spec.partition("=")
        if not key.strip() or not sep or not reason.strip():raise ValueError("Give an original ID and reason for each exclusion")
        exclusions[key.strip()]=reason.strip()
    with args.references.open(encoding="utf-8-sig",newline="") as stream:
        reader=csv.DictReader(stream,delimiter="\t" if args.references.suffix.lower()==".tsv" else ",")
        for row in reader:
            rid=str(get(row,"ref","reference_id","ref_id","id","key","ID","uid",default=f"row-{reader.line_num}")).strip()
            if not rid or rid in seen:raise ValueError(f"Missing or repeated source key at reference line {reader.line_num}")
            seen.add(rid)
            r=normalize(row)
            year=S.first_int(row.get(args.year_field)) if args.year_field else r["year"]
            entry={"id":rid,"line":reader.line_num,**r,"eligibility_year":year,
                   "source_note":get(row,"description","notes","note","access","full_text","status",default="")}
            if args.year_field and year is not None:
                entry["year"]=year
            reason=exclusions.get(rid)
            if args.years and year is not None and not args.years[0]<=year<=args.years[1]:
                reason=f"{args.year_field}={year} outside {args.years[0]}–{args.years[1]}"
            if reason:
                outside.append({**entry,"reason":reason})
                continue
            if args.years and year is None:
                pending.append(rid)
            prior=[(ref["id"],why) for ref in rows for level,why in [identity(ref,entry)] if level=="confirmed"]
            if len(prior)==1:
                aliases.append({"merged":rid,"kept":prior[0][0],"rule":prior[0][1],"line":reader.line_num})
            else:
                rows.append(entry)
    if set(exclusions)-seen:raise ValueError("Exclusion references an absent row identifier")
    return rows,aliases,outside,pending


def load_runs(paths):
    runs=[]
    for path in paths:
        data=json.loads(path.read_text(encoding="utf-8-sig"))
        items=get(data,"runs","searches","queries",default=[data]) if isinstance(data,dict) else data
        if not isinstance(items,list):raise ValueError("Supply an array of runs or a container with a runs array.")
        for index,raw in enumerate(items):
            name=str(get(raw,"run_id","id","query_id","search_id",default=f"{path.stem}-{index+1}"))
            if any(u["id"]==name for u in runs):raise ValueError(f"Repeated run ID {name}; distinguish pages from separate requests")
            role=str(get(raw,"role","phase","stage","kind",default=""))
            mode=str(get(raw,"mode","execution","type",default=""))
            if not name.strip():
                raise ValueError("Each run needs a distinct identifier")
            simulation=bool(re.search(r"simulat|designed|local_snapshot|never issued|模拟|未执行",mode+" "+role,re.I)) or raw.get("simulated") is True
            code=get(raw,"http_status","status","status_code")
            failed=raw.get("executed") is False or bool(raw.get("error")) or bool(re.search(r"fail|timeout|error|unavailable|^([45]\d\d)$",str(code),re.I))
            records=get(raw,"results","records","items","hits","response")
            if isinstance(records,dict): records=get(records,"results","records","items","hits","rows")
            total=get(raw,"total","total_reported","total_hits","count")
            total=int(total) if str(total).isdigit() else None
            complete=get(raw,"response_complete","complete_response","complete")
            if simulation:state="simulation"
            elif failed or not isinstance(records,list):state="failed or unavailable"
            elif not records and (total==0 or (total is None and complete is True)):state="observed zero"
            elif not records:state="unobserved response"
            else:state="observed"
            rows=records if state.startswith("observed") else []
            runs.append({"id":name,"source":get(raw,"source","database","provider"),
                "locator":f"{path.name} run {index+1}","query":get(raw,"query","query_string","q"),
                "fields":get(raw,"fields","field"),"response_complete":complete,"reported_total":total,
                "supplementary":bool(raw.get("supplementary") or re.search(r"supp|follow|addit|expand|补检",role,re.I)),
                "state":state,"status":code,"rows":rows,"returned":len(rows) if state.startswith("observed") else None,
                "predicted_only":get(raw,"predicted_reference_ids","predicted_hits") if simulation else None})
    return runs


def identity_bound(possible,confirmed):
    """Maximum additional identities with a one-record-to-one-work constraint."""
    assigned={}
    def augment(ref,seen):
        for native in sorted(possible[ref]):
            if native in seen:continue
            seen.add(native)
            if native not in assigned or augment(assigned[native],seen):
                assigned[native]=ref
                return True
        return False
    for ref in sorted(set(possible)-confirmed):
        augment(ref,set())
    return len(confirmed)+len(assigned)


def compare(refs,runs):
    decisions=[];cells=[];confirmed=set()
    for run in sorted(runs,key=lambda item:item["supplementary"]):
        hits=defaultdict(list)
        uncertain=defaultdict(list)
        for number,item in enumerate(run.pop("rows"),1):
            raw=normalize(item)
            rid=str(get(item,"record_id","id","native_id","rec_id","uid","key",default=f"row-{number}"))
            candidates=[]
            for ref in refs:
                state,why=identity(ref,raw)
                if state!="none":candidates.append((ref["id"],state,why))
            direct=[entry for entry in candidates if entry[1]=="confirmed"]
            if len(direct)==1:
                candidates=direct
            elif len(direct)>1:
                candidates=[(k,"unresolved","more than one compatible reference") for k,_,_ in direct]
            for key,decision,why in candidates:
                decisions.append({"reference":key,"run":run["id"],"record_id":rid,"record_number":number,
                                  "decision":decision,"reason":why,"returned_metadata":raw})
                if decision=="confirmed":
                    hits[key].append(rid)
                else:
                    uncertain[key].append(rid)
        observed=run["state"].startswith("observed")
        for ref in refs:
            key=ref["id"]
            state="confirmed" if key in hits else "unresolved" if key in uncertain else "absent from saved records" if observed else run["state"]
            cells.append({"reference":key,"run":run["id"],"status":state,"record_ids":hits.get(key,[])+uncertain.get(key,[])})
        run["hits"]=sorted(hits) if observed else None
        run["new_confirmed"]=sorted(set(hits)-confirmed) if observed and run["supplementary"] else None
        run["gain"]=len(run["new_confirmed"]) if run["new_confirmed"] is not None else None
        confirmed.update(hits)
    return cells,decisions


def summarize(refs,runs,decisions):
    ids={r["id"] for r in refs}
    selected={r["id"] for r in runs}
    items=[d for d in decisions if d["run"] in selected]
    yes={d["reference"] for d in items if d["decision"]=="confirmed"}
    alternatives=defaultdict(set)
    occupied=set()
    for item in items:
        rec=item["returned_metadata"]
        native=rec["doi"] or rec["pmid"] or item["run"]+"#"+item["record_id"]
        if item["decision"]=="confirmed":occupied.add(native)
        else:alternatives[item["reference"]].add(native)
    for native in alternatives.values():native.difference_update(occupied)
    available=any(r["state"].startswith("observed") for r in runs)
    bound=identity_bound(alternatives,yes)
    size=len(ids)
    residual=sorted(ids-yes)
    unresolved=sorted(key for key in alternatives if key not in yes and alternatives[key])
    known_missing=0
    for r in runs:
        if r["state"]=="simulation":continue
        total=r["reported_total"];seen=r["returned"]
        if seen is None or (total is None and r["response_complete"] is not True) or (total is not None and total<seen):
            known_missing=None
            break
        known_missing+=0 if total is None else total-seen
    return {"denominator":size,"confirmed_ids":sorted(yes),"hits":len(yes) if available else None,
            "observed_fraction":len(yes)/size if size and available else None,
            "residual_ids":residual if available else None,"unresolved_ids":unresolved,
            "unmatched_ids":sorted(set(residual)-set(unresolved)) if available else None,
            "identity_only_maximum_hits":bound if available else None,
            "identity_only_upper_fraction":bound/size if size and available else None,
            "additional_unseen_slots":known_missing,
            "bound_scope":"Identity-only maximum credits remaining candidates in already returned records. The full-retrieval limit separately allows unobserved slots or unavailable sources.",
            "full_retrieval_upper_hits":size if known_missing is None else min(size,bound+known_missing)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("references",type=Path)
    p.add_argument("runs",nargs="+",type=Path)
    p.add_argument("--out",type=Path,default=Path(S.OUTPUT))
    p.add_argument("--year-field")
    p.add_argument("--years",nargs=2,type=int)
    p.add_argument("--exclude",action="append",default=[])
    p.add_argument("--notes",type=Path)
    a=p.parse_args()
    if a.years and (not a.year_field or a.years[0]>a.years[1]):p.error("A year range needs its actual source field and ordered endpoints")
    refs,dup,excluded,pending=bibliography(a)
    runs=load_runs(a.runs)
    cells,decisions=compare(refs,runs)
    baseline=summarize(refs,[r for r in runs if not r["supplementary"]],decisions)
    after=summarize(refs,runs,decisions)
    notes=json.loads(a.notes.read_text(encoding="utf-8")) if a.notes else {}
    fields=notes.pop("contract_fields",{})
    result={"case_id":S.case_json().get("case_id",a.references.stem),
            "results":{"denominator":len(refs),"eligible_references":refs,"duplicates":dup,
                       "excluded":excluded,"baseline":baseline,"after_supplementary":after,
                       "runs":runs,"item_by_run":cells,"interpretation":notes},
            "evidence":{"reference_file":a.references.name,"matches":decisions},
            "status":{"scope":"supplied independent reference set and retained responses",
                      "missing_eligibility_dates":pending,"unresolved_identities":after["unresolved_ids"],
                      "coverage_basis":"identity sensitivity uses only retained hits. Missing pages and unavailable requests are separate.",
                      "further_action":"Adjudicate each unresolved returned identity against the original citation and reissue unavailable requests before claiming completeness."}}
    for key,val in fields.items():
        if key in result:raise ValueError("Use note fields for interpretation. Preserve the recorded coverage and evidence.")
        result[key]=val
    a.out.mkdir(parents=True,exist_ok=True)
    reference_rows=[dict(r,eligibility="pending date" if r["id"] in pending else "eligible",reason="") for r in refs]
    reference_rows.extend(dict(r,eligibility="excluded") for r in excluded)
    for filename,rows in (("hit_matrix.csv",cells),("match_evidence.csv",decisions),("reference_set.csv",reference_rows),
                          ("supplementary_log.csv",[r for r in runs if r["supplementary"]])):
        if not rows:continue
        with (a.out/filename).open("w",encoding="utf-8-sig",newline="") as dest:
            writer=csv.DictWriter(dest,fieldnames=rows[0].keys());writer.writeheader()
            for row in rows:
                writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})
    if len(json.dumps(result,ensure_ascii=False).encode())>70000:
        if reference_rows:
            result["results"]["eligible_references"]={"file":"reference_set.csv","eligible_or_pending":len(refs)}
        result["results"]["item_by_run"]={"file":"hit_matrix.csv","rows":len(cells)} if cells else []
        result["evidence"]["matches"]={"file":"match_evidence.csv","rows":len(decisions)} if decisions else []
    S.save_json(str(a.out/"result.json"),result)
    print(json.dumps({"baseline":baseline,"after_supplementary":after,"duplicates":dup,"excluded":excluded,
                      "pending_eligibility_dates":pending,"run_states":[[r["id"],r["state"],r["gain"]] for r in runs]},ensure_ascii=False))


if __name__=="__main__":
    main()
