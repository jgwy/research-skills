"""Track source identity across successive offline deliveries; all paths refer to the input collection."""
import csv
import hashlib
import html
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote


def digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def write_json(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(f.name, path)


def load_prior(args, case, input_dir, lib_dir):
    cfg = case.get("library_update") or {}
    ref = args.previous or cfg.get("previous_snapshot")
    explicit = bool(ref)
    dest = Path(ref) if explicit else Path(lib_dir) / "committed-source-snapshot.json"
    if explicit and not dest.is_absolute():
        dest = Path(input_dir) / dest
    if not dest.exists() and not explicit:
        return {}, None
    if explicit and not args.previous:
        if os.path.commonpath([os.path.realpath(input_dir), os.path.realpath(dest)]) != os.path.realpath(input_dir):
            raise ValueError("The case-supplied previous inventory must be inside the input collection.")
    if dest.suffix.lower() == ".csv":
        with dest.open(encoding="utf-8-sig", newline="") as stream:
            source = list(csv.DictReader(stream))
        if source and not {"file_id", "source_path", "sha256"}.issubset(source[0]):
            raise ValueError("Prior CSV requires file_id, source_path and sha256.")
        prior = {"files": [{"id": row["file_id"], "path": row["source_path"], "sha256": row["sha256"]}
                           for row in source if row.get("file_id") and row.get("source_path")]}
    else:
        prior = json.loads(dest.read_text(encoding="utf-8"))
        if prior.get("format") != "research-library-snapshot/1":
            raise ValueError("Expected an exported source_snapshot.json or manifest.csv.")
        if prior.get("case_id") != case.get("case_id", case.get("id", os.path.basename(os.path.abspath(input_dir)))) or prior.get("mode") != args.mode:
            if explicit:
                raise ValueError("Choose a snapshot from the same collection and workflow.")
            return {}, None
    return prior, dest.resolve() if explicit else None


def assign(files, previous, case_id, mode, case):
    old = previous.get("files", [])
    ids = [r["id"] for r in old]
    if any(not re.fullmatch(r"F[0-9]+", fid) for fid in ids) or len(ids) != len(set(ids)):
        raise ValueError("Historical file IDs must be unique F-numbers.")
    old_id_path = {r["id"]: r["path"] for r in old}
    old_path = {r["path"]: r for r in old}
    if len(old_path) != len(old):
        raise ValueError("Historical paths must be unique.")
    high = max([int(previous.get("high_water", 0))] + [int(fid[1:]) for fid in ids])
    items = [f for f in files if f.get("id")]
    paths = {f["rel"] for f in items}
    if len(paths) != len(items):
        raise ValueError("Input contains duplicate inventory paths. Resolve the duplicate archive member before tracking.")
    prior_digest = defaultdict(list)
    for row in old:
        if row.get("sha256"):
            prior_digest[row["sha256"]].append(row)
    now_count = Counter(f.get("sha256") for f in items if f.get("sha256"))
    taken = set()
    assigned = {}
    changes = []

    # Give direct path+content matches priority over any possible move.
    for f in items:
        old_row = old_path.get(f["rel"])
        if old_row and (f.get("sha256") or "") == (old_row.get("sha256") or ""):
            assigned[f["rel"]] = ("unchanged" if f.get("sha256") else "unverified", old_row["id"])
            taken.add(old_row["id"])
    for f in items:
        if f["rel"] in assigned:
            continue
        same = prior_digest.get(f.get("sha256"), [])
        if len(same) == 1 and now_count[f.get("sha256")] == 1 and same[0]["id"] not in taken:
            assigned[f["rel"]] = ("moved", same[0]["id"])
            taken.add(same[0]["id"])

    snapshot_files, remap = [], {}
    ambiguous_sources = set()
    for f in items:
        path = f["rel"]
        old_row = old_path.get(path)
        candidates = []
        if path in assigned:
            event, old_id = assigned[path]
            new_id = old_id
            old_name = old_id_path[old_id]
        else:
            high += 1
            new_id = "F%02d" % high
            old_id, old_name = "", ""
            if old_row and old_row["id"] not in taken:
                event, old_id, old_name = "revised", old_row["id"], path
                taken.add(old_id)
            else:
                candidates = [r for r in prior_digest.get(f.get("sha256"), [])
                              if r["id"] not in taken and r["path"] not in paths]
                event = "ambiguous" if candidates else "added"
                if len(candidates) == 1:
                    old_id, old_name = candidates[0]["id"], candidates[0]["path"]
                ambiguous_sources.update(r["id"] for r in candidates)
        remap[f["id"]] = new_id
        f["id"] = new_id
        changes.append(dict(event=event, prior_id=old_id, current_id=new_id, prior_path=old_name,
                            current_path=path, candidates=" ".join(sorted(r["id"] for r in candidates))))
        snapshot_files.append({"id": new_id, "path": path, "sha256": f.get("sha256") or ""})
    for row in old:
        if row["id"] not in taken and row["id"] not in ambiguous_sources:
            changes.append(dict(event="withdrawn", prior_id=row["id"], current_id="", prior_path=row["path"],
                                current_path="", candidates=""))
    # A case-level instruction or access policy can change while the source bytes stay fixed.
    policy = {k: v for k, v in case.items() if k != "library_update"}
    snap = dict(format="research-library-snapshot/1", case_id=case_id, mode=mode, high_water=high,
                files=sorted(snapshot_files, key=lambda r: r["id"]), case_context=digest(policy))
    snap["revision"] = digest(snap)
    return snap, changes, remap


def publish(out_dir, inventory, manifest, chunks, withheld_ids):
    out = Path(out_dir)
    events = inventory["source_changes"]
    snapshot = inventory["source_snapshot"]
    write_json(out / "source_snapshot.json", snapshot)
    with (out / "changes.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["event","prior_id","current_id","prior_path","current_path","candidates"])
        writer.writeheader()
        writer.writerows(events)
    by_id = {m["file_id"]: m for m in manifest if m.get("file_id")}
    previews = {}
    for c in chunks:
        fid = c.get("file_id")
        if fid not in previews and fid not in withheld_ids and c.get("text"):
            previews[fid] = (c["id"], c["text"][:220])
    esc = lambda x: html.escape(str(x or ""), quote=True)
    table = []
    for row in sorted(events, key=lambda r: (r["event"]=="unchanged", r["current_path"] or r["prior_path"])):
        fid = row["current_id"]
        m = by_id.get(fid, {})
        denied = (fid in withheld_ids or m.get("role") in {"withheld","restricted"} or m.get("status") not in {"copied_verified","already_present_verified","catalogued_read_only","embedded_in_case_json","deduplicated_not_copied"})
        copied = m.get("library_path") or ""
        label = esc(row["current_path"])
        if copied and not denied and (out / copied).is_file():
            label = '<a href="' + esc(quote(copied,safe="/")) + '">' + label + '</a>'
        anchor, snippet = previews.get(fid, ("", "")) if not denied else ("", "")
        prev = esc(row["prior_path"])
        facts = " · ".join(esc(v) for v in (m.get("category"),anchor,snippet) if v)
        table.append('<tr><td>'+esc(row["event"])+'</td><td>'+esc(row["prior_id"] or row["candidates"])+'</td><td>'+prev+'</td><td>'+esc(fid)+'</td><td>'+label+'</td><td>'+facts+'</td></tr>')
    markup = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Research library handoff</title><style>body{font:16px/1.48 system-ui,sans-serif;max-width:1280px;margin:4vw auto;padding:0 18px;color:#182d30;background:#fbfaf6}h1{font-family:Georgia,serif}input{padding:10px;width:min(95%,36em);font:inherit}table{border-collapse:collapse;width:100%;margin:1em 0}td,th{text-align:left;vertical-align:top;border-bottom:1px solid #b8c6c3;padding:8px;overflow-wrap:anywhere}th{background:#e3eeea}a{color:#00685c}small{color:#355}</style><h1>Research library handoff</h1><p>COLLECTION</p><label>Find a source, revision, category or excerpt<br><input id="q" type="search"></label><p><small><a href="manifest.csv">File manifest</a> · <a href="changes.csv">Change ledger</a> · <a href="source_snapshot.json">Snapshot for the next update</a></small></p><table><thead><tr><th>Change</th><th>Previous ID</th><th>Previous path</th><th>Current ID</th><th>Current path</th><th>Source evidence</th></tr></thead><tbody>ROWS</tbody></table><script>const q=document.querySelector('#q');q.oninput=()=>{const term=q.value.trim().toLowerCase();for(const tr of document.querySelectorAll('tbody tr'))tr.hidden=!tr.textContent.toLowerCase().includes(term)}</script></html>'''
    (out/"handoff.html").write_text(markup.replace("COLLECTION",esc(snapshot["case_id"])).replace("ROWS","".join(table)),encoding="utf-8")
    return ["changes.csv","source_snapshot.json","handoff.html"]
