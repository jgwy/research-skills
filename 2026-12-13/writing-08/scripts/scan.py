"""Read a terminology case once and print everything needed to decide entries.

Usage: python3 scan.py [INPUT_JSON] [--work WORK_DIR]

- Finds input.json (argument, /input/case.json, /input/input.json, or the first */input.json below /input).
- Resolves every material path relative to the input file, falling back to a search by file name.
- Prints: case parameters, every source with work_id, language, reading scope, access status and its verbatim
  excerpts; full source cards; same-work groups; old library rows with a verbatim check of each old evidence quote;
  duplicate candidates; change requests; brief/topic files.
- Writes WORK_DIR/worksheet.template.json: a pre-filled decision sheet (old rows carried over, one slot per topic or
  change request) that build.py compiles. Standard library only.
"""
import json
import re
import sys
import unicodedata
from pathlib import Path
from review import actual, superseded, work_key

ID_KEYS = ("source_id", "id", "sid")
EXC_KEYS = ("excerpts", "quotes", "passages")


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def norm(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    return re.sub(r"\s+", "", s).replace("“", '"').replace("”", '"').lower()


def find_input(arg):
    cands = [Path(arg)] if arg else []
    cands += [Path("/input/input.json"), Path("/input/case.json")]
    for c in cands:
        if c.is_file():
            return c.resolve()
    for root in (Path("/input"), Path.cwd()):
        if root.is_dir():
            hits = sorted(root.rglob("input.json"))
            if len(hits)==1:
                return hits[0].resolve()
    sys.exit("No input.json found; pass its path.")


def resolve(base, rel, roots):
    if not isinstance(rel,str) or not rel:
        return None
    p = (base / rel).resolve()
    if p.exists():
        return p
    name = Path(rel).name
    for r in roots:
        if r.is_dir():
            hits = sorted(r.rglob(name))
            if len(hits)==1:
                return hits[0]
    return None


def get(d, keys, default=None):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return default


def as_list(doc, keys):
    if isinstance(doc, list):
        return doc
    for k in keys:
        if isinstance(doc, dict) and isinstance(doc.get(k), list):
            return doc[k]
    return []


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    work = Path(sys.argv[sys.argv.index("--work") + 1]) if "--work" in sys.argv else Path("/app/work")
    if "--work" in sys.argv:
        args = [a for a in args if a != str(work)]
    inp = find_input(args[0] if args else None)
    base = inp.parent
    roots = [base, base.parent, Path("/input")]
    spec = load(inp)
    print(f"== CASE {spec.get('case_id')} mode={spec.get('mode')} input={inp}")
    for k in ("title", "domain", "subfield", "scope", "target_term_count", "quantity_policy", "network_policy",
              "output_directory", "material_version"):
        if k in spec:
            print(f"{k}: {json.dumps(spec[k], ensure_ascii=False)}")
    rp = spec.get("run_profile") or {}
    if rp:
        print(f"run_profile: {json.dumps(rp, ensure_ascii=False)}")

    # ---------- materials inventory
    mat_dirs = {p.parent for k in ("source_index", "existing_library", "evidence_file", "change_requests")
                for p in [resolve(base, spec.get(k), roots)] if p}
    mat_dirs.add(base)
    skip={"results","output","outputs","raw","__pycache__",".git","before","after"}
    files=set()
    for d in mat_dirs:
        candidates=d.rglob("*") if d==base else list(d.glob("*"))+list(d.glob("source-cards/**/*"))
        for f in candidates:
            if f.is_file() and not (skip & set(f.relative_to(d).parts)) and f.name not in (
                        "first-automatic-outputs.json","decisions.json","release.json","review.html"):
                files.add(f)
    files=sorted(files)
    print("\n== FILES (" + str(len(files)) + ")")
    for f in files:
        print(f"  {f}  {f.stat().st_size} B")
    missing = []
    paths = {}
    for k in ("source_index", "existing_library", "evidence_file", "change_requests", "instructions",
              "output_requirements"):
        v = spec.get(k)
        if v and isinstance(v, str):
            p = resolve(base, v, roots)
            paths[k] = p
            if p is None:
                missing.append(f"{k}: {v} (missing)")
    if missing:
        print("\n== MISSING INPUTS (record as missing; continue with what exists)")
        for m in missing:
            print("  " + m)

    # ---------- sources
    sources, excerpt_index = [], {}
    if paths.get("source_index"):
        sources = as_list(load(paths["source_index"]), ("sources", "items", "records"))
    print(f"\n== SOURCES ({len(sources)})")
    for s in sources:
        sid = get(s, ID_KEYS)
        meta = {k: v for k, v in s.items() if k not in EXC_KEYS and not isinstance(v, (list, dict))}
        print(f"\n-- {sid} | " + " | ".join(f"{k}={v}" for k, v in meta.items() if k not in ID_KEYS))
        for ex in as_list(s, EXC_KEYS):
            xid = get(ex, ("excerpt_id", "id"))
            q = get(ex, ("quote", "text"), "")
            loc = get(ex, ("locator", "location", "page"), "")
            excerpt_index[(sid, xid)] = (q, loc)
            extra = {k: v for k, v in ex.items() if k not in ("excerpt_id", "id", "quote", "text", "locator")}
            print(f"   [{xid}] @ {loc}\n      \"{q}\"" + (f"\n      other: {json.dumps(extra, ensure_ascii=False)}" if extra else ""))

    # ---------- same-work groups
    retired=superseded(sources)
    if retired:print("Historical sources excluded from current support:",json.dumps(retired,ensure_ascii=False))
    groups = {}
    for s in sources:
        key = work_key(s)
        groups.setdefault(key, []).append(get(s, ID_KEYS))
    ident = {}
    for s in sources:
        i = norm(get(s, ("doi", "identifier"), ""))
        if i:
            ident.setdefault(i, set()).add(get(s, ID_KEYS))
    multi = {k: v for k, v in groups.items() if len(v) > 1}
    multi_id = {k: sorted(v) for k, v in ident.items() if len(v) > 1}
    print("\n== SAME-WORK GROUPS (one work, several entries: count once as independent evidence)")
    for k, v in multi.items():
        print(f"  work {k}: {v}")
    for k, v in multi_id.items():
        print(f"  identifier {k}: {v}")
    if not multi and not multi_id:
        print("  none detected by work_id/identifier; still compare titles and authors")
    langs = {}
    for s in sources:
        langs.setdefault(get(s, ("language", "lang"), "?"), []).append(get(s, ID_KEYS))
    print("  by language: " + json.dumps(langs, ensure_ascii=False))
    limited = [(get(s, ID_KEYS), get(s, ("access_status",)), get(s, ("reading_scope", "read_scope")))
               for s in sources if str(get(s, ("access_status",), "read")) != "read"]
    if limited:
        print("  limited access: " + json.dumps(limited, ensure_ascii=False))

    # ---------- cards and other text materials
    used = {paths.get(k) for k in paths}
    other = [f for f in files if f not in used and f.suffix.lower() in (".md", ".txt", ".json", ".csv")
             and f.name not in ("input.json", "case.json")]
    print("\n== OTHER MATERIALS (cards, brief, provenance) — verbatim")
    card_text = {}
    for f in other:
        if f.suffix == ".json" and f.parent != base and f.name not in ("brief.json","provenance.json"):continue
        t = f.read_text(encoding="utf-8", errors="replace")
        card_text[str(f)] = t
        if f.name == "provenance.json":
            print(f"\n--- {f.name} (first 600 chars)\n{t[:600]}")
            continue
        print(f"\n--- {f}\n{t[:6000]}")

    all_text = norm(" ".join([q for q, _ in excerpt_index.values()] + list(card_text.values())))

    # ---------- old library and evidence check
    old_terms, old_ev = [], []
    if paths.get("existing_library"):
        old_terms = as_list(load(paths["existing_library"]), ("terms", "entries", "items"))
    if paths.get("evidence_file"):
        old_ev = as_list(load(paths["evidence_file"]), ("evidence", "items", "records"))
    if old_terms:
        print(f"\n== OLD LIBRARY ({len(old_terms)} rows) — every ID must get exactly one disposition")
        for t in old_terms:
            print("  " + json.dumps(t, ensure_ascii=False))
    ev_check = []
    if old_ev:
        print(f"\n== OLD EVIDENCE CHECK ({len(old_ev)})  verdicts: verbatim | verbatim_elsewhere | not_in_materials | no_literature_source")
        for e in old_ev:
            sid, xid, q = e.get("source_id"), e.get("excerpt_id"), e.get("quote", "")
            if not sid:v="no_literature_source"
            elif sid in retired:v="superseded_source"
            else:
                ix={k:{"quote":content} for k,(content,_) in excerpt_index.items()}
                _,_,v=actual(sid,xid,q,ix)
            ev_check.append(dict(evidence_id=e.get("evidence_id"), term_id=e.get("term_id"), verdict=v))
            print(f"  {e.get('evidence_id')} ({e.get('term_id')} <- {sid}/{xid}) {v}: \"{q}\" @ {e.get('locator')}"
                  + (f"  note={e.get('concept_note')}" if e.get("concept_note") else ""))
    # duplicates
    if old_terms:
        print("\n== DUPLICATE CANDIDATES (check concept before merging)")
        seen = False
        for i, a in enumerate(old_terms):
            for b in old_terms[i + 1:]:
                za, zb = a.get("zh", ""), b.get("zh", "")
                ea, eb = norm(a.get("en")).rstrip("s"), norm(b.get("en")).rstrip("s")
                al_a = {norm(x) for x in a.get("aliases", [])}
                al_b = {norm(x) for x in b.get("aliases", [])}
                why = []
                if ea and ea == eb:
                    why.append("same English")
                if za and zb and (za in zb or zb in za):
                    why.append("Chinese form contained")
                if norm(za) in al_b or norm(zb) in al_a:
                    why.append("listed as alias")
                if why:
                    seen = True
                    print(f"  {a.get('term_id')} {za}/{a.get('en')}  ~  {b.get('term_id')} {zb}/{b.get('en')}: {', '.join(why)}")
        if not seen:
            print("  none by surface form; still compare definitions")
    crs = []
    if isinstance(spec.get("change_requests"), list):
        crs = [c if isinstance(c, dict) else {"request_id": f"CR-{i:02d}", "request": c}
               for i, c in enumerate(spec["change_requests"], 1)]
    elif paths.get("change_requests"):
        crs = as_list(load(paths["change_requests"]), ("change_requests", "requests", "items"))
    if crs:
        print(f"\n== CHANGE REQUESTS ({len(crs)}) — answer every one in changes.json and summary.md")
        for c in crs:
            print("  " + json.dumps(c, ensure_ascii=False))

    # ---------- worksheet skeleton
    work.mkdir(parents=True, exist_ok=True)
    rows = []
    for t in old_terms:
        rows.append(dict(term_id=t.get("term_id"), action="keep|revise|merge|to_pending",
                         merge_into=None, zh=t.get("zh", ""), en=t.get("en", ""),
                         definition=t.get("definition", ""), usage_boundary=t.get("usage_boundary", ""),
                         aliases=t.get("aliases", []), status="collected|pending", status_reason="",
                         request_ids=[], supports=[{"source_id": "", "excerpt_id": "", "quote": "",
                                                    "support_type": "definition|term_usage|bilingual_mapping",
                                                    "concept_note": ""}],
                         issues_found=[]))
    topics = []
    for f in other:
        if f.suffix == ".json":
            try:
                doc = load(f)
            except Exception:
                continue
            for k in ("concept_topics", "topics", "concepts", "concept_scope"):
                if isinstance(doc, dict) and isinstance(doc.get(k), list):
                    topics += doc[k]
    if not topics and spec.get("mode")=="build":topics=list(spec.get("scope") or [])
    used_ids = {t.get("term_id") for t in old_terms}
    for i, tp in enumerate(topics, 1):
        tid = f"T{i:02d}"
        while tid in used_ids:
            i += 100
            tid = f"T{i:02d}"
        label = tp if isinstance(tp, str) else json.dumps(tp, ensure_ascii=False)
        rows.append(dict(term_id=tid, action="add", topic_or_request=label, zh="", en="", definition="",
                         usage_boundary="", aliases=[], status="collected|pending", status_reason="",
                         request_ids=[], supports=[{"source_id": "", "excerpt_id": "", "quote": "",
                                                    "support_type": "definition|term_usage|bilingual_mapping",
                                                    "concept_note": ""}]))
    valid_old={e["evidence_id"] for e in ev_check if e["verdict"] in ("verbatim","relocated_in_source")}
    print("\n== PASSAGE PICKLIST (retrieval leads; shared words can have different senses)")
    for row in rows:
        tid=row["term_id"]
        names=[str(t).casefold() for t in [row.get("en"),row.get("zh"),*row.get("aliases",[])] if t and len(str(t))>1]
        ranked=[]
        for (sid,xid),(q,loc) in excerpt_index.items():
            if sid in retired:continue
            score=sum(len(form) for form in names if form in str(q).casefold())
            if score:ranked.append((score,str(sid),str(xid),str(loc)))
        leads=[dict(source_id=sid,excerpt_id=xid,locator=loc) for _,sid,xid,loc in sorted(ranked,reverse=True)[:6]]
        if leads:
            row["passage_candidates"]=leads
            print(tid, ", ".join(str(x["source_id"])+"/"+str(x["excerpt_id"]) for x in leads))
        carry=[{"old_evidence_id":e["evidence_id"]} for e in old_ev if
               e.get("term_id")==tid and e.get("evidence_id") in valid_old]
        if carry:row["supports"]=carry
    from datetime import datetime, timezone
    sheet = {"case_id": spec.get("case_id"), "mode": spec.get("mode"), "library_version": "",
             "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "rows": rows, "new_rows_template": {"term_id": "NEW ID (keep old ID scheme)", "action": "add",
                                                 "topic_or_request": "", "zh": "", "en": "", "definition": "",
                                                 "usage_boundary": "", "aliases": [], "status": "collected|pending",
                                                 "status_reason": "", "supports": []},
             "request_answers": [dict(request_id=get(c, ("request_id", "id")), outcome="done|partial|not_done",
                                      answer="", term_ids=[]) for c in crs],
             "old_evidence_verdicts": ev_check,
             "summary_notes": "", "limitations": []}
    out = work / "worksheet.template.json"
    out.write_text(json.dumps(sheet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n== WORKSHEET SKELETON written: {out}")
    print("Next: write your decisions as NEW files /app/work/ws-1.json and /app/work/ws-2.json (see SKILL.md), then")
    print(f"python3 /skills/weekly-skill/scripts/build.py {inp} /app/work/ws-1.json,/app/work/ws-2.json <OUT>")


if __name__ == "__main__":
    main()
