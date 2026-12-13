"""Read-only review of source attribution and graph joins in a delivered literature graph."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import unicodedata


def clean(text):
    text = unicodedata.normalize("NFC", str(text)).replace("−", "-")
    return " ".join(text.split())


def value(record, *options):
    for key in options:
        if key in record and record[key] is not None:
            return record[key]


def records(items):
    if isinstance(items, list):
        return [item for item in items if isinstance(item, dict)]
    if isinstance(items, dict):
        if any(k in items for k in ("quote","paper","paper_id","source_id")):
            return [items]
        return [dict(item, id=item.get("id", key)) for key, item in items.items() if isinstance(item, dict)]
    return []


def evidence(record):
    citations = value(record, "evidence", "citations", "mentions", "support")
    if citations is None:
        return [record] if any(key in record for key in ("quote", "paper", "source_id")) else []
    return records(citations)


def index_materials(folder):
    corpus = defaultdict(set)
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".json", ".csv"}:
            continue
        if path.name.lower() in {"task.md","case.json"}:
            continue
        text = path.read_text(encoding="utf-8-sig",errors="replace")
        if path.suffix.lower()==".json":
            try:
                def leaves(item):
                    if isinstance(item, dict):
                        for child in item.values():
                            yield from leaves(child)
                    elif isinstance(item, list):
                        for child in item:
                            yield from leaves(child)
                    elif isinstance(item, str):
                        yield item
                text="\n".join(leaves(json.loads(text)))
            except ValueError:
                continue
        rel = path.relative_to(folder).as_posix()
        files[rel] = clean(text)
        for key in (path.stem, path.name, rel):
            corpus[key].add(rel)
    if (folder/"case.json").is_file():
        case = json.loads((folder/"case.json").read_text())
        for key in ("materials","documents","sources","papers"):
            items=case.get(key,[])
            if isinstance(items,dict):
                items=[{"id":k,"file":v} if isinstance(v,str) else dict(v,id=k)
                       for k,v in items.items() if isinstance(v,(str,dict))]
            for entry in records(items):
                filename=value(entry,"file","path","filename","source_path")
                label=value(entry,"id","paper_id","source_id","key")
                if isinstance(filename,str) and label:
                    relative=filename.removeprefix("/input/").removeprefix("./")
                    if relative in files:corpus[str(label)].add(relative)
    return files,corpus


def check(folder, payload):
    files,corpus=index_materials(folder)
    counts=Counter()
    problems=[]
    def flag(loc,issue):
        counts["issues"]+=1
        if len(problems)<15:problems.append({"location":loc,"issue":issue})
    graph=payload.get("result",payload)
    if not isinstance(graph,dict):graph=payload
    stages=graph.get("snapshots") or graph.get("versions") or {"graph":graph.get("graph",graph)}
    if isinstance(stages,list):
        stages={str(s.get("name",i)):s for i,s in enumerate(stages) if isinstance(s,dict)}
    if not isinstance(stages,dict):stages={}
    for stage,g in stages.items():
        if not isinstance(g,dict):continue
        docs=value(g,'papers','source_ids','documents')
        scope={str(d) for d in docs} if isinstance(docs,list) and all(isinstance(d,(str,int)) for d in docs) else None
        nodes=records(value(g,"nodes","entities"))
        edges=records(value(g,"edges","relations","triples"))
        ids=[str(value(n,'id','node_id','key')) for n in nodes if value(n,'id','node_id','key') is not None]
        node_ids=set(ids)
        if len(node_ids)!=len(ids):flag(stage,"Repeated entity identifiers")
        counts['nodes']+=len(nodes)
        counts['edges']+=len(edges)
        for kind,batch in [('node',nodes),('edge',edges)]:
            for index,item in enumerate(batch):
                ident=value(item,'id','node_id','edge_id') or index
                here=f"{stage}/{kind}/{ident}"
                if kind=='edge' and node_ids:
                    for endpoint in [value(item,"src","subject","source_node","from","head"),
                                     value(item,"dst","object","target_node","to","tail")]:
                        if isinstance(endpoint,(str,int)) and str(endpoint) not in node_ids:
                            flag(here,f"Missing node {endpoint}")
                for ref in evidence(item):
                    source=value(ref,'paper','paper_id','source_id','document','file','source')
                    if not isinstance(source,(str,int)): continue
                    source=str(source)
                    if scope is not None and source not in scope:
                        flag(here,f"Verify whether {source} belongs in this stage")
                    quote=value(ref,'quote','verbatim','excerpt','text_quote')
                    if not isinstance(quote,str) or not quote.strip():continue
                    names=corpus.get(source,set())
                    if len(names)!=1:
                        counts['quotes_without_unique_source_file']+=1
                        continue
                    passage=files[next(iter(names))]
                    counts['quotes_checked']+=1
                    cursor=0
                    for part in re.split(r'(?:…|\.\.\.)',clean(quote)):
                        part=part.strip()
                        if not part:continue
                        start=passage.find(part,cursor)
                        if start<0:
                            flag(here,f"Recheck quoted wording or order in {source}")
                            break
                        cursor=start+len(part)
    if not (counts['nodes'] or counts['edges']):
        flag('document','No supported graph arrays located; inspect the requested format directly.')
    return {'counts':dict(counts),'review':problems,'source_files':len(files)}


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('materials',type=Path)
    ap.add_argument('result',type=Path)
    args=ap.parse_args()
    print(json.dumps(check(args.materials,json.loads(args.result.read_text())),ensure_ascii=False))
