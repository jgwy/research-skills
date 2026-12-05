"""Read authorized, explicitly selected documents and retain source-specific passage locators."""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import libcore as C  # noqa: E402

def withheld(spec):
    """File ids and paths that must not be read: lib_save passes its withheld set; standalone runs derive it."""
    ids = {x for x in os.environ.get("LIBKIT_WITHHELD", "").split(",") if x}
    base = Path(spec.get("library_work", C.LIBW))
    inv, plan = {}, {}
    try:
        inv = json.loads((base / "inventory.json").read_text())
        plan = json.loads((base.parent / "plan.json").read_text())
    except (OSError, ValueError):
        pass
    ids |= C.withheld_file_ids(inv, plan)
    paths = {f.get("rel") for f in inv.get("files") or [] if f.get("id") in ids}
    return ids, paths


def read_sources(spec, folder):
    sources = []
    seen = set()
    held_ids, held_paths = withheld(spec)
    for rec in spec["sources"]:
        doc = dict(rec, units=[])
        if doc["id"] in seen:
            raise ValueError("Repeated source ID: " + doc["id"])
        seen.add(doc["id"])
        doc["access"] = rec.get("access", "unknown")
        if rec.get("file_id") in held_ids or (rec.get("path") and (
                C.RESTRICTED_PATH_RE.search(str(rec["path"])) or str(rec["path"]) in held_paths)):
            doc["access"] = "withheld (access-restricted file)"
        if doc["access"] != "allowed":
            sources.append(doc)
            continue
        if "file_id" in rec:
            base = Path(spec.get("library_work",C.LIBW))
            inventory = json.loads((base/"inventory.json").read_text())
            files = {x["id"]:x for x in inventory["files"] if x.get("id")}
            original = files[rec["file_id"]]
            chunks = json.loads((base/"chunks.json").read_text())
            doc.update(path=original["rel"], sha256=original.get("sha256"))
            doc["units"] = [(x["id"],x["text"]) for x in chunks if x["file_id"] == rec["file_id"]]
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
    result["excluded_sources"]=[{"id":d["id"],"access":d["access"]} for d in docs if d["access"]!="allowed"]
    path=target/"analysis.json"
    tmp=path.with_suffix(".new")
    tmp.write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n")
    tmp.replace(path)
    print(str(path))
