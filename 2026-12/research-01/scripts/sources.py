"""Read authorized, explicitly selected documents and retain source-specific passage locators."""
import hashlib
import json
import re
import sys
from pathlib import Path

def read_sources(spec, folder):
    sources = []
    seen = set()
    for rec in spec["sources"]:
        doc = dict(rec, units=[])
        if doc["id"] in seen:
            raise ValueError("Repeated source ID: " + doc["id"])
        seen.add(doc["id"])
        doc["access"] = rec.get("access", "unknown")
        if doc["access"] != "allowed":
            sources.append(doc)
            continue
        if "rk_source" in rec:
            sid = rec["rk_source"]
            if Path(sid).name != sid:
                raise ValueError("Invalid source ID")
            base = Path(spec.get("research_work","/app/work"))
            data = (base/"docs"/(sid+".units.json")).read_bytes()
            doc["units"] = [(str(x["id"]),x["text"]) for x in json.loads(data) if x.get("text")]
            doc["extract_sha256"] = hashlib.sha256(data).hexdigest()
        else:
            base = (folder / spec.get("root",".")).resolve()
            path = (base / rec["path"]).resolve()
            if base not in path.parents:
                raise ValueError("Source path outside selected directory")
            raw = path.read_bytes()
            doc["sha256"] = hashlib.sha256(raw).hexdigest()
            doc["units"] = [(f"L{i}",line.strip()) for i,line in enumerate(raw.decode("utf-8-sig").splitlines(),1) if line.strip()]
        sources.append(doc)
    return sources

def words(text):
    latin = re.findall(r"[a-z0-9]+",text.casefold())
    for run in re.findall(r"[\u3400-\u9fff]+",text):
        latin.extend([run] if len(run)==1 else [run[i:i+2] for i in range(len(run)-1)])
    return latin

def run(action):
    model, target = map(Path,sys.argv[1:3])
    spec=json.loads(model.read_text())
    docs=read_sources(spec,model.parent)
    target.mkdir(parents=True,exist_ok=True)
    result=action(spec,docs,target)
    path=target/"analysis.json"
    tmp=path.with_suffix(".new")
    tmp.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
    tmp.replace(path)
    print(str(path))
