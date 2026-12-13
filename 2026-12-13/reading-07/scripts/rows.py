"""Save a source-preserving literature ledger and apply short evidence updates."""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path


def dump(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def as_json(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def write_csv(path, rows, columns):
    buff = io.StringIO(newline="")
    writer = csv.DictWriter(buff, columns, extrasaction="ignore", delimiter="\t" if path.suffix.lower()==".tsv" else ",")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in row.items()})
    dump(path, buff.getvalue())


def flatten(record, prefix=""):
    for key, value in record.items():
        path = prefix + str(key)
        if isinstance(value, dict):
            yield from flatten(value, path + ".")
        else:
            yield path, value


def pick(row, aliases):
    for key in aliases.split():
        for name, value in row.items():
            if name.lower().split(".")[-1] == key:
                return value
    return ""


def recordsets(path):
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        with path.open(encoding="utf-8-sig", newline="") as f:
            yield "", list(csv.DictReader(f, delimiter="\t" if ext == ".tsv" else ","))
    if ext in (".jsonl", ".ndjson"):
        yield "", [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    if ext == ".json":
        def walk(obj, label=""):
            if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj):
                yield label, obj
            elif isinstance(obj, dict):
                for k, v in obj.items():
                    yield from walk(v, ".".join(filter(None,[label,k])))
        yield from walk(json.loads(path.read_text(encoding="utf-8-sig")))


ID = "rid row_id extraction_id record_id sample_id id row"
VALUE = "extracted_string raw_text raw_value raw literal reading observed_value measurement_value value result"
ANCHOR = "source_anchor reference source_key anchor source_id locator citation page"
ROLE = "measure field role property quantity_name parameter endpoint analyte"
UNIT = "raw_unit measure_unit source_unit unit units"
NOTE = "note context comment notes description"


def intake(root, case, settings):
    mats = case.get("materials", [])
    declared = [root / x for x in mats if isinstance(x,str)]
    paths = list(dict.fromkeys(declared + sorted(root.iterdir())))
    sources, evidence, tables = [], {}, []
    for path in paths:
        if not path.is_file() or path.name == "case.json":continue
        for label, records in recordsets(path):
            if not records:continue
            rows = [dict(flatten(rec)) for rec in records]
            name=path.name + ("#"+label if label else "")
            if name in settings or any(any(k.split(".")[-1].lower() in VALUE.split() for k in row) for row in rows):
                tables.append((name, rows, records))
            else:
                for rec, row in zip(records, rows):
                    source = str(pick(row,"source source_id source_key id"))
                    frags = rec.get("fragments", {})
                    if isinstance(frags, dict):
                        for k, v in frags.items():evidence[f"{source}#{k}"] = v
                    if rec.get("source_value") is not None:
                        anchor = str(pick(row,"source_key source_anchor anchor locator"))
                        evidence[anchor] = {k:v for k,v in rec.items() if k not in ("source_key",)}
                    if source:
                        entry={k:v for k,v in rec.items() if k in ("source","doi","journal_doi","version","title","year","url","kind")}
                        if entry and entry not in sources:sources.append(entry)
    ledger = []
    for t, (name, rows, records) in enumerate(tables):
        prefix = chr(65+t) if len(tables)>1 and t<26 else name if len(tables)>1 else ""
        config=settings.get(name,{})
        prefix=config.get("prefix",prefix)
        for i,row in enumerate(rows):
            def field(key,aliases):
                col=config.get("map",{}).get(key)
                return row.get(col,"") if col else pick(row,aliases)
            local = str(field("id",ID) or i+1)
            ledger.append(dict(id=(prefix+":" if prefix else "")+local, raw=field("raw",VALUE), raw_unit=field("raw_unit",UNIT),
                source_anchor=field("source_anchor",ANCHOR), role=field("role",ROLE), context=field("context",NOTE), source_file=name,
                source_row=i+1, original=records[i]))
    counts=defaultdict(int)
    for r in ledger:counts[r["id"]]+=1
    for r in ledger:
        if counts[r["id"]]>1:r["id"]+=f"@{r['source_row']}"
    return ledger, evidence, sources


NUMBER=r"[+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:[eE][+-]?\d+)?"
def quantity(raw):
    s=str(raw).strip().replace("−","-").replace("–","-").replace("＋","+").replace("，",",")
    s=s.replace("("," ").replace(")"," ").strip()
    sep=re.match(r"^(<=|>=|<|>|≤|≥|=)\s*",s)
    rel=sep[1] if sep else "="
    if sep:s=s[sep.end():]
    rel={"<=":"≤",">=":"≥"}.get(rel,rel)
    number=lambda z:float(z.replace(",","."))
    solo=re.fullmatch(NUMBER,s)
    if solo:return rel,number(s),None,None
    sym=re.fullmatch(f"({NUMBER})\\s*(?:±|\\+/-)\\s*({NUMBER})",s)
    if sym:return rel,number(sym[1]),abs(number(sym[2])),abs(number(sym[2]))
    parts=re.fullmatch(f"({NUMBER})\\s+([+-]\\s*{NUMBER})\\s*[/,;]?\\s*([+-]\\s*{NUMBER})",s)
    if parts:
        tails={x[0]:abs(number(x[1:].strip())) for x in parts.groups()[1:]}
        if len(tails)==2:return rel,number(parts[1]),tails["-"],tails["+"]
    raise ValueError("Unreported or unrecognized numeric literal.")


def uname(value):
    # Preserve symbol case, including SI prefixes and energy-unit powers.
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",str(value))).replace("^","").replace("−","-")


def convert(raw, unit, units):
    if not unit or uname(unit) not in units:raise ValueError("Missing or undeclared source unit.")
    target, scale, offset=units[uname(unit)]
    rel, v, down, up=quantity(raw)
    return (rel,v*scale+offset,down*scale if down is not None else None,up*scale if up is not None else None,target)


def match(row,f,units):
    if f.get("review"):return f["review"]
    try:
        have=convert(row["raw"],row["raw_unit"],units)
        need=convert(f["value"],f["unit"],units)
    except ValueError as exc:return str(exc)
    if have[-1]!=need[-1]:return "Dimension conflicts with the cited quantity."
    if have[0]!=need[0]:return "A comparison operator is absent or differs from the cited relation."
    for k, a, b in zip(("signed value","lower uncertainty","upper uncertainty"),have[1:4],need[1:4]):
        if a!=b and (a is None or b is None or not math.isclose(a,b,rel_tol=f.get("rtol",1e-9),abs_tol=f.get("atol",1e-9))):
            return f"The extracted {k} conflicts with the cited source."
    conf=re.search(r"(\d+(?:[.,]\d+)?)\s*(?:%|percent)\s*(?:cl|confidence)?",str(row["context"]),re.I)
    if conf and f.get("confidence") is not None and float(conf[1].replace(",","."))!=float(f["confidence"]):
        return "The recorded confidence level disagrees with the cited source."
    return ""


def emit(root, out, state, brief):
    case=json.loads((root/"case.json").read_text())
    settings={u["table"]:u for u in state if "table" in u}
    ledger, evidence, sources=intake(root,case,settings)
    facts={};units={};meta={};layout={}
    for u in state:
        if "aliases" in u:
            scale=float(u.get("scale",1));offset=float(u.get("offset",0))
            if not math.isfinite(scale) or scale<=0 or not math.isfinite(offset):raise ValueError("An increasing finite unit conversion is required.")
            for alias in [u["to"],*u["aliases"]]:
                units[uname(alias)]=(u["to"],1.,0.) if uname(alias)==uname(u["to"]) else (u["to"],scale,offset)
        if "anchor" in u:facts[str(u["anchor"]),str(u["role"])]=u
        if "meta" in u:meta.update(u["meta"])
        if "layout" in u:layout.update(u["layout"])
    groups=defaultdict(list);observations=[]
    for row in ledger:
        row.update(canonical="",decision="pending",reason="Awaiting verification against the source passage.")
        f=facts.get((str(row["source_anchor"]),str(row["role"])))
        if f is None:continue
        err=match(row,f,units)
        if err:row.update(decision="review",reason=err);continue
        profile=convert(row["raw"],row["raw_unit"],units)
        family=(str(f.get("identity",f["scope"])),str(f["role"]))
        groups[family].append((row,f,profile))
    for group in groups.values():
        group.sort(key=lambda a:(a[1].get("priority",1),a[0]["id"]))
        winner,f,profile=group[0]
        def same(a,b):
            return all((math.isclose(x,y,abs_tol=f.get("atol",1e-9),rel_tol=f.get("rtol",1e-9)) if isinstance(x,(int,float)) and isinstance(y,(int,float)) else x==y) for x,y in zip(a,b))
        if any(not same(profile, other) or f.get("confidence")!=other_f.get("confidence") for _,other_f,other in group):
            for row,_,_ in group:row.update(decision="review",reason="Versions conflict for the same physical observation.")
            continue
        ids=[r["id"] for r,_,_ in group]
        for row,_,_ in group:
            row.update(decision="keep" if row is winner else "duplicate",canonical=winner["id"],reason="Agrees with the cited source and observation identity.")
        op,value,down,up,target=profile
        observations.append(dict(scope=f["scope"],role=f["role"],relation=op,value=value,unit=target,down=down,up=up,
            confidence_pct=f.get("confidence"),canonical=winner["id"],members=ids,source_anchor=winner["source_anchor"]))
    pending=[r for r in ledger if r["decision"] in ("pending","review")]
    cols="id raw raw_unit source_anchor role context decision canonical reason source_file source_row original".split()
    def export(kind, records, columns):
        name=layout.get("files",{}).get(kind,kind+".csv")
        target=(out/name).resolve()
        if not target.is_relative_to(out.resolve()) or target.suffix.lower() not in (".csv",".tsv",".json"):
            raise ValueError("Choose a CSV, TSV or JSON under the output directory.")
        mapping=layout.get("columns",{}).get(kind,{k:k for k in columns})
        mapped=[]
        for r in records:
            row={}
            for dest,src in mapping.items():
                v=r.get(src)
                if src.startswith("original."):v=dict(flatten(r.get("original",{}))).get(src[9:])
                if src=="decision":v=layout.get("decisions",{}).get(v,v)
                row[dest]=v
            mapped.append(row)
        if target.suffix.lower()==".json":dump(target,as_json(mapped))
        else:write_csv(target,mapped,list(mapping))
        return name
    lineage=export("lineage",ledger,cols)
    obs=export("observations",observations,"scope role relation value unit down up confidence_pct canonical members source_anchor".split())
    result={"case_id":case.get("case_id",case.get("id")),"status":"partial" if pending or not ledger else "complete",
            layout.get("keys",{}).get("observations","observations"):obs,layout.get("keys",{}).get("lineage","lineage"):lineage,
            "sources":sources,"conversions":[u for u in state if "aliases" in u],
            "limitations":([{"id":r["id"],"reason":r["reason"]} for r in pending] if ledger else ["No supported extraction table identified."])}
    for k,v in meta.items():
        if k not in ("case_id","status","lineage","observations","limitations"):result[k]=v
    dump(out/"result.json",as_json(result))
    print(f"Saved {len(ledger)} original occurrences and {len(observations)} confirmed observations. {len(pending)} pending or flagged.")
    if brief:
        print("Requested:",str(case.get("task_instruction",""))[:4700])
        print("Source passages:",json.dumps(evidence,ensure_ascii=False)[:5800])
        print("Source files / inferred columns:",[(r["source_file"],list(dict(flatten(r["original"])))) for r in ledger if r["source_row"]==1])
        print("Anchor / roles:",sorted({(str(r["source_anchor"]),str(r["role"])) for r in ledger})[:60])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("start","apply"));parser.add_argument("--input",type=Path,default=Path("/input"))
    parser.add_argument("--output",type=Path,default=Path("/app/output"));parser.add_argument("--work",type=Path,default=Path("/app/work"))
    args=parser.parse_args()
    ident=hashlib.sha256((str(args.input.resolve())+"|"+str(args.output.resolve())).encode()+(args.input/"case.json").read_bytes()).hexdigest()[:14]
    store=args.work/("curation-"+ident+".json")
    state=json.loads(store.read_text()) if store.exists() else []
    if args.action=="apply":
        fresh=[json.loads(l) for l in sys.stdin if l.strip()]
        if not all(isinstance(u,dict) and ("meta" in u or "layout" in u or "table" in u or {"anchor","role"}<=u.keys() or {"aliases","to"}<=u.keys()) for u in fresh):
            parser.error("Each update must declare a source fact, a conversion, or result metadata.")
        state+=fresh
    emit(args.input,args.output,state,args.action=="start")
    if args.action=="apply":dump(store,as_json(state))
if __name__=="__main__":main()
