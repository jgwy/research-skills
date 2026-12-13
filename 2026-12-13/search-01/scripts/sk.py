#!/usr/bin/env python3
"""sk.py: offline literature-search kit CLI (stdlib only). Subcommands:

  prepare   inventory /input, parse saved responses + documents, dedup into works, write draft result.json, INDEX
  show      work cards (W001 ...), --list, --grep REGEX, --file NAME, --doc NAME --find REGEX
  search    one logged local query round over the retained candidates (AND of OR-groups, NOT terms)
  rank      transparent facet scoring with /app/work/criteria.json -> rank.json
  graph     citation graph from retained references / citation responses / edge tables -> graph.json
  delta     incremental (new vs previous snapshot) classification inside a time window -> delta.json
  finalize  merge decisions.json + kit tables -> /app/output/result.json, candidates.csv, report.md

All output printed to the terminal is capped (~3.5 KB); full tables are written under /app/work/sk/.
"""
import argparse
import csv
import datetime as dt
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sklib as L  # noqa: E402
import runlog as RL  # noqa: E402

T0 = time.time()
WORK = os.environ.get("SK_WORK", "/app/work")
OUT = os.environ.get("SK_OUT", "/app/output")
INP = os.environ.get("SK_INPUT", "/input")
SKILL_NAME = os.environ.get("SK_SKILL_NAME", "literature-screening-ranker")
CAP = 3500


def _run_seconds():
    try:
        with open(os.path.join(WORK, "sk", "t_prepare.txt")) as f:
            return int(time.time() - float(f.read().strip()))
    except Exception:
        return None


def P(*a):
    return os.path.join(WORK, "sk", *a)


class Out:
    def __init__(self):
        self.buf = []

    def __call__(self, *a):
        self.buf.append(" ".join(str(x) for x in a))

    def flush(self, full_name=None):
        s = "\n".join(self.buf)
        if full_name:
            os.makedirs(P(), exist_ok=True)
            with open(P(full_name), "w", encoding="utf-8") as f:
                f.write(s)
        if len(s) > CAP:
            s = s[:CAP - 300] + "\n... [cut; full text in %s]" % (P(full_name) if full_name else "(not saved)")
        print(s)
        t_run = _run_seconds()
        print("[sk %.0fs; %ss since prepare]" % (time.time() - T0, t_run if t_run is not None else "?"))
        if t_run is not None and t_run > 600 and os.path.exists(os.path.join(OUT, "result.json")) and \
                os.path.exists(os.path.join(WORK, "decisions.json")):
            print("TIME: %ds since prepare. Run finalize now if your last decisions are not in it, then STOP and reply "
                  "with a 3-line summary (the budget ends at 900 s)." % t_run)
        if t_run is not None and t_run > 420 and not os.path.exists(os.path.join(WORK, "decisions.json")):
            print("TIME: %ds since prepare and no /app/work/decisions.json yet. Write it NOW from the rank table "
                  "(evidence may be \"title\"), then run finalize. Do not inspect more files." % t_run)


# ----------------------------------------------------------------------------------------------- case
def read_case(inp):
    case = L.load_json(os.path.join(inp, "case.json"), None)
    if case is None:
        for p in sorted(glob.glob(os.path.join(inp, "*.json"))):
            c = L.load_json(p, None)
            if isinstance(c, dict) and ("case_id" in c or "output_contract" in c):
                case = c
                break
    case = case if isinstance(case, dict) else {}
    instr = ""
    for k in ("task_instruction", "instruction", "task", "question", "research_question", "prompt", "query",
              "description"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            instr = v
            break
        if isinstance(v, dict):
            instr = json.dumps(v, ensure_ascii=False)
            break
    contract = case.get("output_contract") or case.get("output_schema") or case.get("outputs") or {}
    if isinstance(contract, list):
        contract = {str(k) if not isinstance(k, dict) else k.get("name", "field"): "" for k in contract}
    return case, instr, contract


STATE_HINT = re.compile(r"snapshot|state|watermark|seen|previous|prior|last[_-]?run|import|baseline|history|"
                        r"subscription|alert|run[_-]?\d|window|t0|t1|before|after|old|new", re.I)


def cmd_prepare(a):
    os.makedirs(P(), exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    if not os.path.exists(P("t_prepare.txt")):
        with open(P("t_prepare.txt"), "w") as f:
            f.write(str(time.time()))
    case, instr, contract = read_case(a.input)
    case_id = case.get("case_id") or case.get("id") or os.path.basename(os.path.abspath(a.input))
    data = L.load_inputs(a.input)
    recs = [r for r in data["records"] if r.get("db") not in ("export", "table")] + \
        [r for r in data["records"] if r.get("db") in ("export", "table")] + data["documents"]
    works, possible, unmerged = L.cluster(recs)
    # stable ids: order of first record appearance
    order = {r["locator"]: i for i, r in enumerate(recs)}
    works.sort(key=lambda w: min(order.get(x, 1e9) for x in w["records"]))
    for i, w in enumerate(works):
        w["id"] = "W%03d" % (i + 1)
    loc2w = {x: w["id"] for w in works for x in w["records"]}
    state = {"case_id": case_id, "input_dir": os.path.abspath(a.input), "instruction": instr, "contract": contract, "case": case,
             "responses": data["responses"], "errors": data["errors"], "other": data["other"],
             "tables": data["tables"], "documents": [{"file": d["file"], "title": d["title"], "doi": d["doi"],
                                                      "work": loc2w.get(d["locator"]), "doc": d.get("doc")}
                                                     for d in data["documents"]],
             "works": works, "edges_raw": [_slim_edge(e, loc2w) for e in data["edges"]],
             "possible_duplicates": [{"a": x["id"], "b": y["id"], "title_jaccard": s} for x, y, s in possible],
             "unmerged_version_links": [{"a": loc2w.get(r1["locator"]), "b": loc2w.get(r2["locator"]), "why": w}
                                        for r1, r2, w in unmerged],
             "n_records": len(recs), "field_fill": L.field_fill(recs),
             "case_texts": [{"file": t["file"], "chars": t["chars"]} for t in data.get("case_texts", [])],
             "configs": data.get("configs", []),
             "annotations": _map_annotations(data.get("annotations", []), works),
             "input_rankings": _map_rankings([t for t in data["tables"] if t.get("kind") == "input_ranking"], works),
             "k_attention": _instr_k(instr)}
    state["tables"] = [{k_: v_ for k_, v_ in t.items() if k_ != "data"} for t in data["tables"]]
    L.dump_json(P("state.json"), state)
    for t in data.get("case_texts", []):
        os.makedirs(P("docs"), exist_ok=True)
        with open(P("docs", "CASE_TEXT_" + re.sub(r"[^A-Za-z0-9._-]", "_", t["file"]) + ".txt"), "w", encoding="utf-8") as f:
            f.write(t["text"])
    os.makedirs(P("docs"), exist_ok=True)
    for rel, txt in data["texts"].items():
        with open(P("docs", re.sub(r"[^A-Za-z0-9._-]", "_", rel) + ".txt"), "w", encoding="utf-8") as f:
            f.write(txt)
    # templates
    crit_t = {"question": "<restate the research question in one sentence>",
              "facets": [{"name": "object", "terms": ["<term>", "<synonym>", "<abbreviation>"], "weight": 2,
                          "required": True},
                         {"name": "method_or_mechanism", "terms": ["<term>", "<variant>"], "weight": 1,
                          "required": False}],
              "criteria": [{"id": "C1", "text": "<population / system the question is about>", "required": True, "weight": 2},
                           {"id": "C2", "text": "<intervention / method / exposure>", "required": True, "weight": 2},
                           {"id": "C3", "text": "<outcome or property measured>", "required": True, "weight": 1},
                           {"id": "C4", "text": "<study design / document type / years the case asks for>", "required": False, "weight": 1}],
              "exclude_terms": [], "year_min": None, "year_max": None, "types_exclude": [],
              "notes": "facet terms are case-insensitive prefixes matched in title (2 points) and abstract (1)"}
    if not os.path.exists(os.path.join(a.work, "criteria.json")):
        L.dump_json(os.path.join(a.work, "criteria.template.json"), crit_t)
    L.dump_json(os.path.join(a.work, "decisions.template.json"), DECISIONS_TEMPLATE)
    _finalize(auto=True, quiet=True)
    o = Out()
    o("CASE %s | %d input records -> %d works | %d documents | %d responses | %d raw citation edges" % (
        case_id, len(recs), len(works), len(data["documents"]), len(data["responses"]), len(data["edges"])))
    o("INSTRUCTION:", (instr or "(none found in case.json)")[:1400])
    o("CONTRACT KEYS:", ", ".join(contract.keys()) if isinstance(contract, dict) else contract)
    extra = {k: v for k, v in case.items() if k not in ("case_id", "task_instruction", "output_contract")}
    if extra:
        o("OTHER case.json KEYS:", json.dumps(extra, ensure_ascii=False)[:700])
    o("\nRESPONSES (file | db | query | total | returned | status):")
    for m in data["responses"]:
        st = []
        if m.get("error") or m.get("wrapper_error"):
            st.append("ERROR " + str(m.get("error") or m.get("wrapper_error"))[:80])
        if m.get("empty") and m["db"] in ("generic", "unknown") and not m.get("error"):
            st.append("no bibliographic records (state/config/other JSON)")
        elif m.get("empty"):
            st.append("EMPTY")
        for k in ("wrapper_status", "wrapper_status_code", "wrapper_http_status", "status"):
            if m.get(k) not in (None, "", "ok", 200, "200"):
                st.append("%s=%s" % (k, m[k]))
        if m.get("access_note"):
            st.append("ACCESS: " + m["access_note"][:110])
        if m.get("kind"):
            st.append("%s of %s" % (m["kind"], m.get("seed")))
        if m.get("edge_rows"):
            st.append("edge rows %d" % m["edge_rows"])
        if STATE_HINT.search(m["file"]):
            st.append("STATE/SNAPSHOT? (name)")
        o(" %s | %s | %s | %s | %s | %s" % (m["file"], m["db"], str(m.get("query") or m.get("wrapper_query") or "")[:70],
                                           m.get("total", ""), m.get("returned", ""), "; ".join(st)))
    if data["documents"]:
        o("\nDOCUMENTS (file | work | doi | title | refs-with-DOI in text):")
        for d in state["documents"]:
            o(" %s | %s | %s | %s | %d" % (d["file"], d["work"], d["doi"] or "-", (d["title"] or "")[:70],
                                          len((d.get("doc") or {}).get("dois_in_text") or [])))
    for t in data["tables"]:
        o("TABLE (not records/edges): %s cols=%s rows=%d" % (t["file"], ",".join(t["columns"][:8]), t["rows"]))
    for t in data["other"]:
        o("OTHER FILE: %s (%d B)" % (t["file"], t["size"]))
    for e in data["errors"]:
        o("PARSE ERROR:", e)
    multi = sum(1 for w in works if len(w["records"]) > 1)
    conf = sum(1 for w in works if w["conflicts"])
    flags = {}
    for w in works:
        for f in w["flags"]:
            f0 = f.split(":")[0]
            flags[f0] = flags.get(f0, 0) + 1
    miss = {}
    for w in works:
        for f in w["missing"]:
            miss[f] = miss.get(f, 0) + 1
    o("\nDEDUP: %d records -> %d works; %d works merged from >1 record; %d with field conflicts; %d possible "
      "duplicates kept apart; %d version links not merged" % (len(recs), len(works), multi, conf, len(possible),
                                                              len(unmerged)))
    o("FLAGS:", json.dumps(flags), "| MISSING FIELDS:", json.dumps(miss))
    o("\nNEXT: `sk.py show --list` (one line per work), `sk.py show W001 W002` (cards). Then write criteria.json "
      "(template: %s/criteria.template.json) and run `sk.py rank`." % a.work)
    o("Draft result.json already written to %s (auto, unranked)." % OUT)
    o.flush("INDEX.txt")
    _print_case_inputs(data, state)


# ----------------------------------------------------------------------------------------------- case texts, screener opinions, input rankings
K_RX = re.compile(r"\bk\s*[=＝:]\s*(\d{1,3})|前\s*(\d{1,3})\s*[位篇名条]|\btop[\s-]*(\d{1,3})\b", re.I)


def _instr_k(instr):
    m = K_RX.search(instr or "")
    if not m:
        return 0
    n = int(next(g for g in m.groups() if g))
    return n if 1 <= n <= 200 else 0


def _row_work(row, works, idx):
    vals = " | ".join(str(v) for v in row.values() if v)
    for m in re.finditer(r"10\.\d{4,9}/[^\s|,;\"]+", vals):
        w = idx["doi"].get(L.norm_doi(m.group(0)).rstrip(".").lower())
        if w:
            return w, "doi"
    for m in re.finditer(r"(?:PMID[:\s]*|^|\|\s*)(\d{6,9})\b", vals, re.I):
        w = idx["pmid"].get(m.group(1))
        if w:
            return w, "pmid"
    for m in re.finditer(r"\b(PPR\d+|PMC\d+|W\d{3})\b", vals):
        w = idx["other"].get(m.group(1).upper())
        if w:
            return w, "id"
    for v in row.values():
        if v and len(str(v)) > 25:
            w = idx["title"].get(L.title_key(str(v)))
            if w:
                return w, "title"
    return None, ""


def _work_index(works):
    idx = {"doi": {}, "pmid": {}, "title": {}, "other": {}}
    for w in works:
        for d in [w.get("doi")] + [v.get("doi") for v in (w.get("versions") or []) if isinstance(v, dict)]:
            if d:
                idx["doi"][str(d).lower()] = w["id"]
        if w.get("pmid"):
            idx["pmid"][str(w["pmid"])] = w["id"]
        if w.get("pmcid"):
            idx["other"][str(w["pmcid"]).upper()] = w["id"]
        idx["other"][w["id"]] = w["id"]
        for loc in w.get("records") or []:
            m = re.search(r"\b(PPR\d+)\b", json.dumps(w.get("other_ids") or {}))
            if m:
                idx["other"][m.group(1)] = w["id"]
        if w.get("title"):
            idx["title"][L.title_key(w["title"])] = w["id"]
        for d in re.findall(r"10\.\d{4,9}/\S+", json.dumps(w.get("versions") or [])):
            idx["doi"].setdefault(L.norm_doi(d.strip('",')).lower(), w["id"])
    return idx


def review_notes(input_dir):
    """Yield explicitly attributed editorial opinions from independent source files."""
    def walk(value,loc):
        if isinstance(value,list):
            for n,row in enumerate(value):
                yield from walk(row,loc+"[%d]"%n)
        elif isinstance(value,dict):
            vals={str(k).lower().replace("-","_"):v for k,v in value.items()}
            reviewer=next((vals[k] for k in ("reviewer","reader","screener","annotator") if vals.get(k)),None)
            proposal=next((vals[k] for k in ("proposal","proposed_label","recommendation","decision","label") if vals.get(k)),None)
            native=next((vals[k] for k in ("record_id","candidate_id","study_id","id","doi","work_id") if vals.get(k)),None)
            if reviewer and proposal and native:
                yield (str(native),str(reviewer),str(proposal),str(vals.get("reason") or vals.get("rationale") or vals.get("note") or ""),loc)
            else:
                for k,v in value.items():
                    if isinstance(v,(list,dict)):yield from walk(v,loc+"."+str(k))
    for parent,_,files in os.walk(input_dir):
        for name in sorted(files):
            path=os.path.join(parent,name);rel=os.path.relpath(path,input_dir)
            if name in ("case.json","task.md"):continue
            if name.lower().endswith(".json"):
                yield from walk(L.load_json(path,{}) or {},rel+"::$")
            elif name.lower().endswith((".csv",".tsv")):
                try:
                    with open(path,encoding="utf-8-sig",newline="") as stream:
                        reader=csv.DictReader(stream,delimiter="\t" if name.lower().endswith(".tsv") else ",")
                        if any(k and k.casefold() in ("reviewer","reader","screener","annotator") for k in reader.fieldnames or []):
                            for n,row in enumerate(reader,2): yield from walk(row,rel+"::row[%d]"%n)
                except (csv.Error,ValueError,OSError):continue


def _map_annotations(anns, works):
    idx = _work_index(works)
    out = []
    for a in anns:
        cols = a["columns"]
        op_cols = [c for c in cols if L.ANNOT_COL.search(c) and not re.search(r"note|comment|备注|理由|reason", c, re.I)]
        rows = []
        for i, r in enumerate(a["rows"]):
            wid, how = _row_work(r, works, idx)
            ops = {c: (r.get(c) or "").strip() for c in op_cols}
            norm = {re.sub(r"[\s_-]+", "", v.lower()) for v in ops.values() if v}
            rows.append({"row": i + 1, "work_id": wid, "matched_by": how, "opinions": ops,
                         "agree": len(norm) <= 1, "note": " ".join(str(r.get(c) or "") for c in cols
                                                                   if c not in op_cols and not _row_work({c: r.get(c)}, works, idx)[0])[:200],
                         "locator": "%s::data_row[%d]" % (a["file"], i + 1)})
        out.append({"file": a["file"], "note": a.get("note", ""), "opinion_columns": op_cols, "n_rows": a["n_rows"],
                    "n_disagreements": sum(1 for x in rows if not x["agree"]),
                    "unmatched_rows": [x["row"] for x in rows if not x["work_id"]], "rows": rows})
    return out


def _map_rankings(tables, works):
    idx = _work_index(works)
    out = []
    for t in tables:
        cols = list(t["data"][0].keys()) if t.get("data") else []
        rc = next((c for c in cols if re.search(r"(^|_)rank|position|排序|位次|名次", c, re.I)), None)
        items = []
        for i, r in enumerate(t.get("data") or []):
            wid, how = _row_work(r, works, idx)
            try:
                rk = int(float(r.get(rc))) if rc else i + 1
            except Exception:
                rk = i + 1
            items.append({"input_rank": rk, "work_id": wid, "matched_by": how,
                          "score": {c: r.get(c) for c in cols if re.search(r"score|分", c, re.I)}})
        out.append({"file": t["file"], "note": t.get("note", ""), "rank_column": rc, "items": items})
    return out


def _print_case_inputs(data, state):
    """the case's own standard/protocol texts and screener opinion tables, printed in full (they define the labels)"""
    blocks = []
    budget = 9000
    for t in data.get("case_texts", []):
        txt = t["text"].strip()
        if len(txt) > 4500:
            txt = txt[:4500] + "\n... [cut; full text: %s]" % P("docs", "CASE_TEXT_" + re.sub(r"[^A-Za-z0-9._-]", "_", t["file"]) + ".txt")
        blocks.append("=== CASE TEXT (labelling standard / protocol; not a candidate paper): %s ===\n%s" % (t["file"], txt))
    for c in data.get("configs", []):
        blocks.append("=== CASE CONFIG %s ===\n%s" % (c["file"], c["text"][:1500]))
    for a in state.get("annotations") or []:
        ln = ["=== SCREENER OPINIONS %s (%d rows, %d disagreements; %s) ===" % (a["file"], a["n_rows"], a["n_disagreements"],
                                                                               a.get("note") or "input table")]
        for x in a["rows"][:60]:
            ln.append(" row %d -> %s | %s | %s%s" % (x["row"], x["work_id"] or "UNMATCHED",
                                                   "; ".join("%s=%s" % kv for kv in x["opinions"].items()),
                                                   "agree" if x["agree"] else "DISAGREE",
                                                   (" | " + x["note"]) if x["note"].strip() else ""))
        ln.append(" -> put an `adjudication` (which opinion wins and why, by the protocol rule) on the decision of every "
                  "DISAGREE work; finalize lists every row with its final label.")
        blocks.append("\n".join(ln))
    for r in state.get("input_rankings") or []:
        top = ", ".join("%d:%s" % (x["input_rank"], x["work_id"] or "?") for x in r["items"][:15])
        blocks.append("=== INPUT RANKING %s (rank column %s): %s ... (finalize compares it with your final order) ===" % (
            r["file"], r["rank_column"], top))
    if state.get("k_attention"):
        blocks.append("k stated in the instruction: %d (top-k the user reads first; it is not a cap on the list: every "
                      "record still gets a label)" % state["k_attention"])
    s_ = "\n\n".join(blocks)
    if not s_:
        return
    with open(P("CASE_INPUTS.txt"), "w", encoding="utf-8") as f:
        f.write(s_)
    if len(s_) > budget:
        s_ = s_[:budget - 200] + "\n... [cut; full text in %s]" % P("CASE_INPUTS.txt")
    print("\n" + s_)


def _slim_edge(e, loc2w):
    if e.get("kind") == "edge_table":
        return e
    other = e.get("other") or {}
    return {"kind": e["kind"], "seed": e.get("seed", ""), "other_work": loc2w.get(other.get("locator")),
            "loc": e.get("loc"), "file": other.get("file", "")}


# ----------------------------------------------------------------------------------------------- show
def state():
    s = L.load_json(P("state.json"))
    if not s:
        print("run `sk.py prepare` first")
        sys.exit(2)
    return s


def wmap(s):
    return {w["id"]: w for w in s["works"]}


def card(w, full=False):
    lines = ["%s  %s" % (w["id"], L.work_label(w))]
    lines.append("  ids: doi=%s pmid=%s pmcid=%s arxiv=%s | type=%s | venue=%s | cited_by=%s" % (
        w.get("doi") or "-", w.get("pmid") or "-", w.get("pmcid") or "-", w.get("arxiv") or "-",
        w.get("type") or "-", (w.get("venue") or "-")[:50], w.get("cited_by")))
    lines.append("  authors: %s" % "; ".join((w.get("authors") or [])[:6]) + (" et al." if len(w.get("authors") or []) > 6 else ""))
    lines.append("  sources (%s): %s" % (",".join(w["dbs"]), " ; ".join(w["records"][:4]) + (" ..." if len(w["records"]) > 4 else "")))
    if w.get("queries"):
        lines.append("  found by queries: %s" % " | ".join(q[:60] for q in w["queries"][:4]))
    if w.get("flags"):
        lines.append("  FLAGS: %s" % ", ".join(w["flags"]))
    for c in w.get("conflicts") or []:
        lines.append("  CONFLICT %s: %s" % (c["field"], json.dumps(c["values"], ensure_ascii=False)[:260]))
    if w.get("versions"):
        lines.append("  VERSIONS: %s" % json.dumps(w["versions"], ensure_ascii=False)[:260])
    if w.get("missing"):
        lines.append("  missing: %s" % ",".join(w["missing"]))
    if (w.get("other_ids") or {}).get("reference_text"):
        lines.append("  reference text: %s" % w["other_ids"]["reference_text"][:300])
    lines.append("  refs retained: %d" % len(w.get("references") or []))
    ab = w.get("abstract") or ""
    if ab:
        lines.append("  abstract: %s" % (ab if full else ab[:600]))
    return "\n".join(lines)


FLAG_SHORT = {"supplementary_component": "suppl", "preprint": "preprint", "retraction_notice_for": "retr-notice",
              "retraction_notice_or_retracted_title": "retr", "retraction_type": "retr", "retracted": "RETRACTED",
              "correction_for": "corr", "correction_notice": "corr"}


def cmd_show(a):
    s = state()
    W = wmap(s)
    o = Out()
    if a.list:
        ws = s["works"][a.offset:a.offset + a.limit]
        for w in ws:
            o("%s %s%s [%s]%s" % (w["id"], L.work_label(w)[:72], "" if w.get("doi") else " no-doi",
                                  ",".join("ref" if d == "crossref_reference" else d[:4] for d in w["dbs"]),
                                  (" !" + ",".join(FLAG_SHORT.get(f.split(":")[0], f.split(":")[0][:8]) for f in w["flags"])) if w["flags"] else ""))
        nxt = a.offset + len(ws)
        o("(%d-%d of %d works%s)" % (a.offset + 1, nxt, len(s["works"]),
                                     "; next page: sk.py show --list --offset %d" % nxt if nxt < len(s["works"]) else "; end"))
    if a.grep:
        rx = re.compile(a.grep, re.I)
        n = 0
        for w in s["works"]:
            t = (w.get("title") or "") + " || " + (w.get("abstract") or "")
            m = rx.search(t)
            if m:
                n += 1
                i = m.start()
                o("%s %s :: ...%s..." % (w["id"], L.work_label(w)[:70], t[max(0, i - 60):i + 80]))
        for fn in sorted(glob.glob(P("docs", "*.txt"))):
            txt = open(fn, encoding="utf-8").read()
            for m in list(rx.finditer(txt))[:5]:
                o("DOC %s :: ...%s..." % (os.path.basename(fn)[:40], txt[max(0, m.start() - 80):m.start() + 120].replace("\n", " ")))
        o("(%d works matched)" % n)
    if a.file:
        for m in s["responses"]:
            if a.file in m["file"]:
                o(json.dumps(m, ensure_ascii=False)[:800])
                for w in s["works"]:
                    if any(x.startswith(m["file"] + "::") for x in w["records"]):
                        o("  %s %s" % (w["id"], L.work_label(w)[:100]))
    if a.doc:
        for fn in sorted(glob.glob(P("docs", "*.txt"))):
            if a.doc.replace("/", "_") in os.path.basename(fn):
                txt = open(fn, encoding="utf-8").read()
                if a.find:
                    for m in list(re.finditer(a.find, txt, re.I))[:8]:
                        o("...%s..." % txt[max(0, m.start() - 150):m.start() + 250].replace("\n", " "))
                else:
                    o(txt[a.offset:a.offset + 3000])
    for wid in a.ids:
        if wid in W:
            o(card(W[wid], full=len(a.ids) == 1))
        else:
            o("unknown id", wid)
    o.flush()


# ----------------------------------------------------------------------------------------------- search
def _doc_text_for(w):
    t = ""
    for loc in w["records"]:
        if loc.endswith("::$"):
            fn = P("docs", re.sub(r"[^A-Za-z0-9._-]", "_", loc[:-3]) + ".txt")
            if os.path.exists(fn):
                t += open(fn, encoding="utf-8").read()[:20000]
    return t


def cmd_search(a):
    """Local query round: --all 'a|b' 'c' (AND of OR groups), --not 'x|y'. Logged to query_log.json."""
    s = state()
    log = L.load_json(P("query_log.json"), {"rounds": []})
    seen = set()
    for r in log["rounds"]:
        seen.update(r["hits"])
    groups = [[t.strip().lower() for t in g.split("|") if t.strip()] for g in a.all]
    nots = [t.strip().lower() for g in (a.not_ or []) for t in g.split("|") if t.strip()]
    hits = []
    for w in s["works"]:
        txt = ((w.get("title") or "") + " " + (w.get("abstract") or "") + (" " + _doc_text_for(w) if a.fulltext else "")).lower()
        ok = all(any(re.search(r"(?<![a-z0-9])" + re.escape(t), txt) for t in g) for g in groups)
        if ok and nots and any(re.search(r"(?<![a-z0-9])" + re.escape(t), txt) for t in nots):
            ok = False
        if ok:
            sc = sum(sum(1 for t in g if t in (w.get("title") or "").lower()) for g in groups)
            hits.append((sc, w))
    hits.sort(key=lambda x: (-x[0], x[1]["id"]))
    ids = [w["id"] for _, w in hits]
    new = [i for i in ids if i not in seen]
    rid = a.round or "R%d" % (len(log["rounds"]) + 1)
    log["rounds"] = [r for r in log["rounds"] if r["round"] != rid]
    log["rounds"].append({"round": rid, "subquestion": a.subq or "", "groups": groups, "not": nots,
                          "fulltext": bool(a.fulltext), "note": a.note or "", "hits": ids, "n_hits": len(ids),
                          "new": new, "n_new": len(new), "cumulative": len(seen | set(ids)),
                          "time": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")})
    L.dump_json(P("query_log.json"), log)
    o = Out()
    o("ROUND %s: %d hits, %d new (cumulative unique %d). query = %s%s" % (
        rid, len(ids), len(new), len(seen | set(ids)), " AND ".join("(" + " OR ".join(g) + ")" for g in groups),
        (" NOT (" + " OR ".join(nots) + ")") if nots else ""))
    for sc, w in hits[:a.limit]:
        o(" %s%s %s" % (w["id"], "*" if w["id"] in new else " ", L.work_label(w)[:110]))
    if len(hits) > a.limit:
        o(" ... %d more (ids in query_log.json)" % (len(hits) - a.limit))
    o("(* = new in this round)")
    o.flush()


# ----------------------------------------------------------------------------------------------- rank
def cmd_rank(a):
    s = state()
    crit = L.load_json(a.criteria)
    if not crit:
        print("criteria file missing or invalid JSON: %s (copy criteria.template.json)" % a.criteria)
        sys.exit(2)
    rows = []
    for w in s["works"]:
        sc = L.score_work(w, crit, _doc_text_for(w) if a.fulltext else "")
        terms = [t.split("@")[0] for h in sc["hits"].values() for t in h]
        rows.append({"work": w["id"], **sc, "snippet": L.evidence_snippet(w, terms)})
    lab_order = {"include": 0, "maybe": 1, "exclude": 2}
    W = wmap(s)
    rows.sort(key=lambda r: (lab_order[r["label"]], -r["score"], -(W[r["work"]].get("year") or 0), r["work"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    step = RL.observe(WORK, "rank", [a.criteria])
    old_rank = L.load_json(P("rank.json"), {}) or {}
    old_lab = {r["work"]: r["label"] for r in old_rank.get("rows") or []}
    why_ = (["criteria edited"] if old_rank.get("criteria") != crit else []) + (
        ["document-text matching switched %s" % ("on" if a.fulltext else "off")] if bool(old_rank.get("fulltext")) != bool(a.fulltext) else [])
    ch_ = [r for r in rows if old_lab and old_lab.get(r["work"]) != r["label"]]
    if ch_:
        RL.add_event(WORK, RL.row("rerank", "kit-rule labels after re-ranking: %d works changed" % len(ch_), reason="; ".join(why_) or "rank repeated with unchanged criteria",
                                  after=", ".join("%s %s->%s" % (r["work"], old_lab.get(r["work"]), r["label"]) for r in ch_[:8]),
                                  by="kit rule", step=step, n=len(ch_)))
    L.dump_json(P("rank.json"), {"criteria": crit, "rows": rows, "method": RANK_METHOD, "fulltext": bool(a.fulltext)})
    o = Out()
    cnt = {}
    for r in rows:
        cnt[r["label"]] = cnt.get(r["label"], 0) + 1
    o("RANKED %d works: %s. Rule: %s" % (len(rows), json.dumps(cnt), RANK_METHOD[:160]))
    for r in rows[:a.top]:
        w = W[r["work"]]
        o("%3d %s %-7s %5.2f %s | hits %s%s" % (r["rank"], r["work"], r["label"], r["score"], L.work_label(w)[:70],
                                                json.dumps(r["hits"], ensure_ascii=False)[:120],
                                                (" | MISSING " + ",".join(r["missing_required"])) if r["missing_required"] else "") +
          ((" | EXCL " + ",".join(r["exclude_hits"] + r["rule_reasons"])) if (r["exclude_hits"] or r["rule_reasons"]) else ""))
    o.flush("rank.txt")
    if not os.path.exists(os.path.join(WORK, "decisions.json")):
        _finalize(auto=True, quiet=True)
        print("result.json draft refreshed with these kit-rule labels (status partial until decisions.json + finalize)")


RANK_METHOD = ("score = sum over facets of weight x best match (2 title, 1 abstract, 0.5 document text) + bonus "
               "(abstract 0.2, >1 source 0.2, log10 citations/6 up to 0.5); label include if every required facet "
               "matched and facet score >= half of max, maybe if a required facet is missing but something matched, "
               "exclude on exclusion term, year/type rule or retraction flag; ties by year desc then id")


# ----------------------------------------------------------------------------------------------- graph
def build_graph(s):
    W = wmap(s)
    key2w = {}
    for w in s["works"]:
        for k in ("doi", "pmid", "pmcid", "arxiv", "openalex", "s2"):
            if w.get(k):
                key2w["%s:%s" % (k, str(w[k]).lower())] = w["id"]
        for loc in w["records"]:
            pass

    def resolve(x):
        x = str(x or "").strip()
        if not x:
            return ""
        d = L.norm_doi(x)
        if d:
            return key2w.get("doi:" + d, "ext:doi:" + d)
        m = re.match(r"(MED|PMID|pmid)[:\s]*(\d+)$", x)
        if m:
            return key2w.get("pmid:" + m.group(2), "ext:pmid:" + m.group(2))
        if re.fullmatch(r"\d{5,9}", x):
            return key2w.get("pmid:" + x, "ext:pmid:" + x)
        m = re.match(r"(PMC)[:\s]*(PMC)?(\d+)$", x, re.I)
        if m:
            return key2w.get("pmcid:pmc" + m.group(3), "ext:pmcid:PMC" + m.group(3))
        if x.startswith("https://openalex.org/") or re.fullmatch(r"W\d{5,}", x):
            k = "openalex:" + x.split("/")[-1].lower()
            return key2w.get(k, "ext:" + k)
        if x in W:
            return x
        a = L.norm_arxiv(x)
        if a and "arxiv" in x.lower():
            return key2w.get("arxiv:" + a, "ext:arxiv:" + a)
        return key2w.get("s2:" + x.lower(), "ext:" + x[:60])

    edges = {}

    def add(citing, cited, src, kind, ctx=""):
        if not citing or not cited or citing == cited:
            return
        e = edges.setdefault((citing, cited), {"citing": citing, "cited": cited, "sources": [], "kinds": []})
        if len(e["sources"]) < 4:
            e["sources"].append(src)
        if kind not in e["kinds"]:
            e["kinds"].append(kind)
        if ctx and not e.get("context"):
            e["context"] = ctx[:200]
    ext_meta = {}
    for w in s["works"]:
        for ref in w.get("references") or []:
            tgt = resolve(ref.get("doi")) if ref.get("doi") else resolve(ref.get("key")) if str(ref.get("key", "")).startswith(("https://openalex", "W")) else ""
            if not tgt and ref.get("text"):
                # unresolved reference without identifier: match by title text against works
                tk = L.title_key(ref["text"])
                for w2 in s["works"]:
                    t2 = L.title_key(w2.get("title"))
                    if len(t2) > 25 and t2 in tk:
                        tgt = w2["id"]
                        break
            if tgt:
                loc = ref.get("loc", "")
                kind = ("openalex_referenced_works" if "referenced_works" in loc else
                        "crossref_reference_list" if ".reference[" in loc else "reference_list")
                add(w["id"], tgt, loc, kind)
                if tgt.startswith("ext:") and ref.get("text"):
                    ext_meta.setdefault(tgt, ref["text"][:160])
    for e in s.get("edges_raw") or []:
        if e.get("kind") == "edge_table":
            add(resolve(e["citing"]), resolve(e["cited"]), e["loc"], "edge_table",
                json.dumps(e.get("attrs") or {}, ensure_ascii=False) if e.get("attrs") else "")
        else:
            seed = resolve(e.get("seed")) if e.get("seed") else ""
            if not seed:
                m = re.search(r"(10\.\d{4,9}[^/]*?/[^\s]+?)(?:[_-](?:citations|references))?\.json$", e.get("file", ""))
                fm = re.search(r"(PMC\d+|\b\d{6,9}\b)", e.get("file", ""))
                seed = resolve(m.group(1).replace("_", "/")) if m else (resolve(fm.group(1)) if fm else "")
            if not seed or not e.get("other_work"):
                continue
            if e["kind"] == "citations":
                add(e["other_work"], seed, e["loc"], "citations_response")
            else:
                add(seed, e["other_work"], e["loc"], "references_response")
    for d in s.get("documents") or []:
        for doi in (d.get("doc") or {}).get("dois_in_text") or []:
            tgt = resolve(doi)
            if d.get("work") and tgt and tgt != d["work"]:
                add(d["work"], tgt, d["file"] + "::text", "doi_in_document_text")
    return list(edges.values()), ext_meta


def cmd_graph(a):
    s = state()
    W = wmap(s)
    edges, ext_meta = build_graph(s)
    out_n, in_n = {}, {}
    for e in edges:
        out_n.setdefault(e["citing"], set()).add(e["cited"])
        in_n.setdefault(e["cited"], set()).add(e["citing"])
    seeds = []
    for x in a.seeds or []:
        if x in W:
            seeds.append(x)
        else:
            for w in s["works"]:
                if x.lower() in (w.get("doi") or "", str(w.get("pmid")), (w.get("pmcid") or "").lower()):
                    seeds.append(w["id"])
    if not seeds:
        seeds = [d["work"] for d in s.get("documents") or [] if d.get("work")][:9]
    if not seeds:
        seeds = sorted(out_n, key=lambda k: -len(out_n[k]))[:3]
    nodes = set(out_n) | set(in_n)
    res = {"seeds": seeds, "n_edges": len(edges), "n_nodes": len(nodes), "edges": edges, "per_seed": {},
           "external_nodes": {k: ext_meta.get(k, "") for k in nodes if str(k).startswith("ext:")}}
    o = Out()
    o("GRAPH: %d edges, %d nodes (%d resolved works, %d external ids). Edge kinds: %s" % (
        len(edges), len(nodes), sum(1 for n in nodes if n in W), sum(1 for n in nodes if str(n).startswith("ext:")),
        json.dumps(_count(k for e in edges for k in e["kinds"]))))
    for sd in seeds:
        back = sorted(out_n.get(sd, set()))
        fwd = sorted(in_n.get(sd, set()))
        back2 = sorted(set(y for x in back for y in out_n.get(x, set())) - set(back) - {sd})
        fwd2 = sorted(set(y for x in fwd for y in in_n.get(x, set())) - set(fwd) - {sd})
        cocit = {}
        for citer in fwd:
            for other in out_n.get(citer, set()):
                if other != sd:
                    cocit[other] = cocit.get(other, 0) + 1
        coup = {}
        refs = out_n.get(sd, set())
        for n in nodes:
            if n != sd and n in out_n:
                c = len(refs & out_n[n])
                if c:
                    coup[n] = c
        paths = _paths(sd, edges, W, a.max_hops)
        bk = {}
        for e in edges:
            if e["citing"] == sd:
                k = "%s%s" % (e["kinds"][0], "" if e["cited"] in W else " (unresolved id)")
                bk[k] = bk.get(k, 0) + 1
        res["per_seed"][sd] = {"backward": back, "forward": fwd, "backward_2": back2, "forward_2": fwd2,
                               "co_citation": dict(sorted(cocit.items(), key=lambda x: -x[1])[:50]),
                               "coupling": dict(sorted(coup.items(), key=lambda x: -x[1])[:50]),
                               "paths": paths, "backward_by_source": bk,
                               "backward_note": "one reference may be listed by several sources; backward_by_source gives the "
                                                "edges per source"}
        o("\nSEED %s %s" % (sd, L.work_label(W[sd])[:90] if sd in W else sd))
        o("  backward (cites) %d edges by source %s [%d resolved works]: %s" % (len(back), json.dumps(bk), sum(1 for x in back if x in W), " ".join(x for x in back if x in W)[:300]))
        o("  forward (cited by) %d: %s" % (len(fwd), " ".join(fwd)[:300]))
        o("  level-2 backward %d, level-2 forward %d (in corpus: %s)" % (len(back2), len(fwd2), " ".join(x for x in back2 + fwd2 if x in W)[:200]))
        o("  co-citation top: %s" % ", ".join("%s(%d)" % kv for kv in list(res["per_seed"][sd]["co_citation"].items())[:8]))
        o("  coupling top: %s" % ", ".join("%s(%d)" % kv for kv in list(res["per_seed"][sd]["coupling"].items())[:8]))
    hubs = sorted(((len(in_n.get(n, ())), n) for n in nodes), reverse=True)[:8]
    o("\nMOST CITED inside the graph: %s" % ", ".join("%s(%d)" % (n, c) for c, n in hubs))
    unreach = [w["id"] for w in s["works"] if w["id"] not in nodes]
    o("works with no retained citation edge: %d (%s)" % (len(unreach), " ".join(unreach[:25])))
    L.dump_json(P("graph.json"), res)
    o("full graph: %s ; path query: `sk.py graph --seeds W001 --path W017`" % P("graph.json"))
    if a.path:
        for sd in seeds:
            p = res["per_seed"][sd]["paths"].get(a.path)
            o("PATH %s -> %s: %s" % (sd, a.path, json.dumps(p, ensure_ascii=False)[:600] if p else "not reachable"))
    o.flush("graph.txt")


def _count(it):
    d = {}
    for x in it:
        d[x] = d.get(x, 0) + 1
    return d


def _paths(seed, edges, W, max_hops):
    adj = {}
    for e in edges:
        adj.setdefault(e["citing"], []).append((e["cited"], "cites", e))
        adj.setdefault(e["cited"], []).append((e["citing"], "cited_by", e))
    prev = {seed: None}
    frontier = [seed]
    for hop in range(max_hops):
        nxt = []
        for u in frontier:
            for v, d, e in adj.get(u, []):
                if v not in prev:
                    prev[v] = (u, d, e)
                    nxt.append(v)
        frontier = nxt
    paths = {}
    for v in prev:
        if v == seed or v not in W:
            continue
        chain, x = [], v
        while prev[x]:
            u, d, e = prev[x]
            chain.append({"from": u, "to": x, "direction": "%s %s %s" % (u, d, x), "source": e["sources"][0] if e["sources"] else "",
                          "kind": e["kinds"][0]})
            x = u
        paths[v] = list(reversed(chain))
    return paths


# ----------------------------------------------------------------------------------------------- delta
def _parse_date(x):
    if not x:
        return None
    x = str(x).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return dt.datetime.strptime(x[:len(dt.datetime(2000, 1, 1).strftime(fmt))] if fmt != "%Y-%m-%dT%H:%M:%SZ" else x[:20], fmt)
        except Exception:
            continue
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", x)
    if m:
        return dt.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


INDEX_KEYS = ("crossref.created", "europepmc.firstIndexDate", "openalex.created_date", "crossref.indexed",
              "crossref.deposited", "arxiv.published")
PUB_KEYS = ("crossref.published-online", "crossref.published", "crossref.issued", "crossref.posted",
            "europepmc.firstPublicationDate", "europepmc.electronicPublicationDate", "openalex.publication_date",
            "pubmed.epubdate", "pubmed.sortpubdate", "arxiv.published")


def cmd_delta(a):
    s = state()
    W = wmap(s)
    files = set(m["file"].split("#")[0] for m in s["responses"]) | set(d["file"] for d in s["documents"])
    for root_, _, fs_ in os.walk(a.input):          # state/snapshot files that hold no bibliographic records count too
        for f_ in fs_:
            rel_ = os.path.relpath(os.path.join(root_, f_), a.input)
            if not rel_.startswith(".") and rel_ not in ("case.json", "task.md"):
                files.add(rel_)
    files = sorted(files)

    def match(pats):
        out = set()
        for p in pats or []:
            for pre in (os.path.abspath(a.input).rstrip("/") + "/", "/input/"):
                if p.startswith(pre):
                    p = p[len(pre):]
            for f in files:
                if glob.fnmatch.fnmatch(f, p) or p in f:
                    out.add(f)
        return out
    prev_files = match(a.previous)
    cur_files = match(a.current) if a.current else set(files) - prev_files
    # seen identifiers from previous files: works with records there + any identifier string in the raw files
    seen_keys = set()
    for w in s["works"]:
        if any(loc.split("::")[0].split("#")[0] in prev_files for loc in w["records"]):
            seen_keys |= _wkeys(w)
    for f in prev_files:
        try:
            raw = open(os.path.join(a.input, f), encoding="utf-8", errors="replace").read()
        except Exception:
            continue
        for m in L.DOI_RE.finditer(raw):
            seen_keys.add("doi:" + L.norm_doi(m.group(1)))
        for m in re.finditer(r'"(?:pmid|PMID)"\s*:\s*"?(\d{5,9})', raw):
            seen_keys.add("pmid:" + m.group(1))
        for m in re.finditer(r'"(?:title|display_name)"\s*:\s*\[?\s*"([^"]{15,400})"', raw):
            seen_keys.add("title:" + L.title_key(m.group(1)))
    ws = _parse_date(a.window_start) if a.window_start else None
    we = _parse_date(a.window_end) if a.window_end else None
    rows, cnt = [], {}
    for w in s["works"]:
        own = set(loc.split("::")[0].split("#")[0] for loc in w["records"])
        if not (own & cur_files):
            continue
        if own <= prev_files:
            continue
        keys = _wkeys(w)
        flags = w.get("flags") or []
        cur_dates = {}
        for loc, dd in (w.get("record_dates") or {}).items():
            if loc.split("::")[0].split("#")[0] in cur_files:
                for k, v in dd.items():
                    if k not in cur_dates or str(v) < str(cur_dates[k]):
                        cur_dates[k] = v
        wd = {"dates": cur_dates or w.get("dates") or {}}
        idx_date, idx_src = _first(wd, INDEX_KEYS)
        pub_date, pub_src = _first(wd, PUB_KEYS)
        ev = idx_date or pub_date
        cls, why = "new", []
        seen_hit = sorted(keys & seen_keys)
        if any(f.startswith(("retraction_notice", "correction_for")) or f in ("retraction_type", "correction_notice",
                                                                             "retraction_notice_or_retracted_title") for f in flags):
            cls = "retraction_or_correction"
            why.append("flags " + ",".join(flags))
        elif re.search(r"\.s\d{3}$", w.get("doi") or "") or (re.search(r"component", str(w.get("type") or "")) and
                                                                   "supplementary_component" in flags):
            parent = re.sub(r"\.s\d{3}$", "", w.get("doi") or "")
            sib = sorted(set(re.sub(r"\.s\d{3}$", "", x) for x in [w.get("doi") or ""]))
            if parent and ("doi:" + parent) in seen_keys or any(k.startswith("doi:" + parent + ".s") for k in seen_keys if parent):
                cls = "already_seen"
                why.append("supplementary file of article %s, which the previous snapshot already contains (directly or "
                           "through another supplementary file)" % parent)
            else:
                cls = "new_article_via_supplement"
                why.append("only supplementary-file record(s) of article %s were retrieved; the article itself is not in "
                           "the previous snapshot: alert the parent DOI as a lead (metadata thin; title from the "
                           "supplement record)" % (parent or "?"))
        elif re.search(r"peer-review", str(w.get("type") or "")) or re.match(r"(review for|decision letter for|author response)",
                                                                          (w.get("title") or "").lower()):
            cls = "non_article_record"
            why.append("peer-review report / decision letter (type %s), not a new paper" % (w.get("type") or "?"))
        elif "retracted" in flags:
            cls = "retracted_item"
            why.append("record marked retracted")
        elif seen_hit:
            new_keys = sorted(k for k in keys - seen_keys if k.startswith(("doi:", "pmid:")))
            if w.get("versions") and new_keys:
                cls = "version_update"
                why.append("work seen before via %s; new identifier %s (version list)" % (seen_hit[0], new_keys[0]))
            else:
                cls = "already_seen"
                why.append("matches previous snapshot via %s" % seen_hit[0])
        if cls in ("new", "new_article_via_supplement"):
            if ws and ev and ev.date() < ws.date():
                if pub_date and pub_date.date() < ws.date() and idx_date and idx_date.date() >= ws.date():
                    cls = "new_late_indexed"
                    why.append("published %s (before window) but indexed %s (inside)" % (pub_date.date(), idx_date.date()))
                else:
                    cls = "out_of_window_before"
                    why.append("event date %s < window start" % ev.date())
            elif we and ev and ev.date() > we.date():
                cls = "out_of_window_after"
                why.append("event date %s > window end" % ev.date())
            elif not ev:
                cls = "date_unknown"
                why.append("no index/publication date in retained records")
            elif ws and idx_date and pub_date and pub_date.date() < ws.date() and cls == "new":
                cls = "new_late_indexed"
                why.append("not in previous snapshot; published %s (before window) but first indexed %s (%s, inside)" % (
                    pub_date.date(), idx_date.date(), idx_src))
            else:
                why.append("not in previous snapshot; event date %s (%s)" % (ev.date() if ev else "?", idx_src or pub_src))
        if w.get("versions") and cls == "new":
            why.append("has preprint/published versions merged: %s" % ",".join(v.get("doi") or "?" for v in w["versions"]))
        dk = _dedup_key(w)
        rows.append({"work": w["id"], "class": cls, "dedup_key": dk, "why": "; ".join(why),
                     "index_date": idx_date.strftime("%Y-%m-%d") if idx_date else "", "index_date_field": idx_src,
                     "pub_date": pub_date.strftime("%Y-%m-%d") if pub_date else "", "pub_date_field": pub_src,
                     "sources": w["records"][:4], "title": w.get("title", "")[:160], "doi": w.get("doi", "")})
        cnt[cls] = cnt.get(cls, 0) + 1
    alerts = [r for r in rows if r["class"] in ("new", "new_late_indexed", "version_update", "retraction_or_correction",
                                                "retracted_item", "new_article_via_supplement")]
    idx_dates = [r["index_date"] for r in rows if r["index_date"] and (not a.window_end or r["index_date"] <= a.window_end[:10])]
    import hashlib
    digest = hashlib.sha256("\n".join(sorted(r["dedup_key"] for r in alerts)).encode()).hexdigest()[:16]
    res = {"window": {"start": a.window_start, "end": a.window_end, "tz": a.tz, "boundary": "start inclusive, end inclusive (date granularity)"},
           "previous_files": sorted(prev_files), "current_files": sorted(cur_files), "n_seen_keys": len(seen_keys),
           "counts": cnt, "rows": rows, "alerts": [r["work"] for r in alerts], "alert_digest": digest,
           "new_watermark": (a.window_end or (max(idx_dates) if idx_dates else "")),
           "latest_event_date_seen": max(idx_dates) if idx_dates else "",
           "dedup_key_rule": "doi > pmid > arxiv (no version) > normalised title|year",
           "idempotency": "re-running with the same inputs gives the same alert set (digest above); "
                          "keys in the previous snapshot are never re-alerted"}
    L.dump_json(P("delta.json"), res)
    o = Out()
    o("DELTA window %s .. %s (%s); previous=%s; current=%d files; seen keys=%d" % (
        a.window_start, a.window_end, a.tz, sorted(prev_files) or "NONE (all treated as current)", len(cur_files), len(seen_keys)))
    o("counts: %s ; alerts %d ; digest %s ; new watermark %s" % (json.dumps(cnt), len(alerts), digest, res["new_watermark"]))
    for r in sorted(rows, key=lambda r: (r["class"], r["work"]))[:a.limit]:
        o(" %s %-24s %s | %s | %s" % (r["work"], r["class"], r["index_date"] or r["pub_date"] or "-", r["title"][:60], r["why"][:120]))
    o.flush("delta.txt")


def _wkeys(w):
    ks = set()
    for k in ("doi", "pmid", "pmcid", "arxiv"):
        if w.get(k):
            ks.add("%s:%s" % (k, str(w[k]).lower() if k != "pmcid" else w[k]))
    for v in w.get("versions") or []:
        if v.get("doi"):
            ks.add("doi:" + v["doi"])
    if w.get("title"):
        ks.add("title:" + L.title_key(w["title"]))
    return ks


def _dedup_key(w):
    if w.get("doi") and not (w.get("versions")):
        return "doi:" + w["doi"]
    if w.get("versions"):
        pubs = [v["doi"] for v in w["versions"] if v.get("doi") and not v.get("preprint")]
        if pubs:
            return "doi:" + sorted(pubs)[0]
    if w.get("pmid"):
        return "pmid:" + w["pmid"]
    if w.get("arxiv"):
        return "arxiv:" + w["arxiv"]
    return "title:%s|%s" % (L.title_key(w.get("title"))[:80], w.get("year") or "")


def _first(w, keys):
    d = w.get("dates") or {}
    for k in keys:
        if d.get(k):
            x = _parse_date(d[k])
            if x:
                return x, k
    return None, ""


# ----------------------------------------------------------------------------------------------- coverage
def coverage(s):
    dbs = sorted(set(d for w in s["works"] for d in w["dbs"]) |
                 set(m["db"] for m in s["responses"] if m.get("db") not in (None, "", "generic", "unknown")))
    per = {}
    for d in dbs:
        ws = [w for w in s["works"] if d in w["dbs"]]
        only = [w["id"] for w in ws if w["dbs"] == [d]]
        ff = (s.get("field_fill") or {}).get(d) or {}
        failed = [m["file"] for m in s["responses"] if m["db"] == d and (m.get("error") or m.get("wrapper_error"))]
        per[d] = {"status": ("FAILED: every retained response errored (no records)" if not ws and failed else
                             "no records in the retained responses" if not ws else "ok"),
                  "responses": [m["file"] for m in s["responses"] if m["db"] == d],
                  "failed_or_empty": [m["file"] for m in s["responses"] if m["db"] == d and (m.get("error") or m.get("empty") or m.get("wrapper_error"))],
                  "works": len(ws), "only_here": len(only), "only_here_ids": only[:30],
                  "records": ff.get("records", 0), "field_fill_records": ff.get("fill", {}),
                  "systematically_missing_fields": ff.get("systematically_missing", [])}
    overlap = {}
    for i, a in enumerate(dbs):
        for b in dbs[i + 1:]:
            n = sum(1 for w in s["works"] if a in w["dbs"] and b in w["dbs"])
            if n:
                overlap["%s & %s" % (a, b)] = n
    return {"per_db": per, "pairwise_overlap": overlap,
            "field_mapping": L.field_mapping(dbs),
            "merge_rule": "field value from the highest-priority source that has it: " + " > ".join(L.DB_PRIORITY) +
                          " (published version before preprint); every field keeps its source locator (field_source)"}


def cmd_coverage(a):
    s = state()
    c = coverage(s)
    L.dump_json(P("coverage.json"), c)
    o = Out()
    for d, v in c["per_db"].items():
        o("%-16s works %3d | only here %3d | responses %d | failed/empty %s | systematically missing %s" % (
            d, v["works"], v["only_here"], len(v["responses"]), v["failed_or_empty"] or "-",
            ",".join(v.get("systematically_missing_fields") or []) or "-"))
    o("overlap:", json.dumps(c["pairwise_overlap"]))
    W = wmap(s)
    for w in s["works"]:
        if len(w["records"]) > 1:
            o(" merged %s (%s): %s | conflicts %s" % (w["id"], ",".join(w["dbs"]), "; ".join(w.get("merge_evidence") or [])[:90],
                                                     ",".join(c_["field"] for c_ in w["conflicts"]) or "-"))
    o.flush("coverage.txt")


# ----------------------------------------------------------------------------------------------- finalize
DECISIONS_TEMPLATE = {
    "status": "",
    "question": "<one-sentence research question, scope, time range, document types>",
    "plan": [{"id": "Q1", "subquestion": "<sub-question>", "terms": ["<term>", "<synonym>"], "depends_on": [],
              "rounds": ["R1"], "covered_by": ["W001"], "gap": ""}],
    "decisions": [{"work": "W001", "label": "include", "tier": "core", "checks": {"C1": "yes", "C2": "yes", "C3": "yes", "C4": "unclear"},
                   "reason": "<why, naming the criterion>", "evidence": "<verbatim phrase from the title or abstract>",
                   "confidence": "high"}],
    "order": [],
    "stop_condition": "<why searching stopped: e.g. last round added 0 new relevant works>",
    "summary": "<3-5 sentences: what was found, how many, main directions, what is missing>",
    "uncertainties": ["<missing metadata / conflicts / empty or failed responses / what was not done>"],
    "contract_fields": {}
}


def _status_options(contract):
    """status values the contract lists (single words separated by | / , ), [] when it lists none"""
    desc = ""
    if isinstance(contract, dict):
        if "status" in contract:
            desc = str(contract["status"])
        else:
            for k, v in contract.items():
                if re.fullmatch(r"(run_|case_)?(status|state)|状态|运行状态", k, re.I):
                    desc = str(v)
    return [x.strip() for x in re.split(r"[|/,，、]", desc) if re.fullmatch(r"[A-Za-z][A-Za-z_-]{1,29}", x.strip())]


STATUS_PLAIN = {"complete": "completed", "partial": "partial", "empty": "empty", "input_error": "error"}
STATUS_EXACT = {"complete": ["complete", "completed", "answered", "success", "successful", "succeeded", "ok", "done", "finished"],
                "partial": ["partial", "partially_complete", "partially_completed", "incomplete", "unfinished"],
                "empty": ["no_result", "no_results", "empty", "nothing_found", "none_found", "not_found", "no_hits", "no_match",
                          "no_matches", "insufficient_evidence", "insufficient"],
                "input_error": ["input_error", "bad_input", "invalid_input", "error", "failed", "failure"]}
STATUS_WORDS = {"complete": {"complete", "completed", "success", "done", "finished"}, "partial": {"partial", "partially", "incomplete"},
                "empty": {"empty"}, "input_error": {"error"}}
STATUS_NOT = {"complete": {"not", "partial", "partially", "incomplete", "with", "error", "errors", "failed", "limited", "un"}, "partial": {"not"},
              "empty": {"not"}, "input_error": {"no", "not"}}


def _contract_status_value(contract, kind):
    """the contract's own value for this kind of outcome: an exact name first, then a whole word of a longer name; a list
    without a matching value gives the plain word (never a value that means something else)"""
    opts = [(re.sub(r"-", "_", o_.lower()), o_) for o_ in _status_options(contract)]
    for p in STATUS_EXACT[kind]:
        for n_, o_ in opts:
            if n_ == p:
                return o_
    for n_, o_ in opts:
        w_ = set(n_.split("_"))
        if w_ & STATUS_WORDS[kind] and not w_ & STATUS_NOT[kind]:
            return o_
    return STATUS_PLAIN[kind]


def protocol_truth(node, checks, known, used):
    """Evaluate explicit inclusion alternatives with incomplete information."""
    if isinstance(node,str):
        if node not in known:
            raise ValueError("unknown criterion "+node)
        used.add(node)
        return checks.get(node,"unclear")
    if not isinstance(node,dict) or len(node)!=1:
        raise ValueError("a protocol branch requires one operator")
    operator,children=next(iter(node.items()))
    if operator=="not":
        return {"yes":"no","no":"yes","unclear":"unclear"}[protocol_truth(children,checks,known,used)]
    if operator not in ("all_of","any_of") or not isinstance(children,list) or not children:
        raise ValueError("expected nonempty all_of or any_of branch")
    results=[protocol_truth(child,checks,known,used) for child in children]
    if operator=="all_of":
        return "no" if "no" in results else "yes" if all(x=="yes" for x in results) else "unclear"
    return "yes" if "yes" in results else "no" if all(x=="no" for x in results) else "unclear"


def _norm_ws(x):
    return re.sub(r"\s+", " ", str(x or "")).strip().lower()


def _finalize(auto=False, quiet=False):
    s = state()
    W = wmap(s)
    dec = {} if auto else (L.load_json(os.path.join(WORK, "decisions.json"), {}) or {})
    if not auto and not dec and os.path.exists(os.path.join(WORK, "decisions.json")):
        print("WARNING decisions.json is not valid JSON; fix it (no python rewrites) and re-run")
    if not auto:    # batches: decisions_2.json, decisions_3.json ... extend decisions.json (a later batch wins per work)
        import glob as _g
        for bf in sorted(_g.glob(os.path.join(WORK, "decisions_*.json"))):
            if bf.endswith("template.json"):
                continue
            b = L.load_json(bf, None)
            if not isinstance(b, dict):
                print("WARNING %s is not valid JSON; fix it and re-run" % os.path.basename(bf))
                continue
            seen_ = {str(d_.get("work")): i_ for i_, d_ in enumerate(dec.get("decisions") or [])}
            dec.setdefault("decisions", [])
            for d_ in b.get("decisions") or []:
                if str(d_.get("work")) in seen_:
                    dec["decisions"][seen_[str(d_.get("work"))]] = d_
                else:
                    dec["decisions"].append(d_)
            for k_, v_ in b.items():
                if k_ == "decisions":
                    continue
                if isinstance(v_, list) and isinstance(dec.get(k_), list):
                    dec[k_] = dec[k_] + [x for x in v_ if x not in dec[k_]]
                elif k_ not in dec or dec.get(k_) in (None, "", [], {}):
                    dec[k_] = v_
    rank = L.load_json(P("rank.json"), {}) or {}
    graph = L.load_json(P("graph.json"), None)
    delta = L.load_json(P("delta.json"), None)
    qlog = L.load_json(P("query_log.json"), None)
    rrow = {r["work"]: r for r in rank.get("rows", [])}
    problems = []
    kit_rows = []      # change records of this finalize (kit checks and resolutions)
    if not auto:
        RL.observe(WORK, "finalize", [os.path.join(WORK, "decisions.json")] +
                   sorted(glob.glob(os.path.join(WORK, "decisions_more*.json"))))
    # agent decisions
    dmap = {}
    for d in dec.get("decisions") or []:
        wid = str(d.get("work") or d.get("id") or "").strip()
        if wid not in W:
            problems.append("decision for unknown work id %r dropped (only ids from sk.py may be used)" % wid)
            kit_rows.append(RL.row("check_fix", "decision for id %s" % wid, after="dropped", reason="id is not in the candidate set",
                                   by="kit check"))
            continue
        ev = d.get("evidence") or ""
        if isinstance(ev, str) and ev.strip().lower() in ("title", "<title>", "the title"):
            ev = d["evidence"] = W[wid].get("title") or ""
        if ev:
            hay = _norm_ws((W[wid].get("title") or "") + " " + (W[wid].get("abstract") or "") + " " + _doc_text_for(W[wid]))
            if _norm_ws(ev) not in hay:
                d["evidence_check"] = "not verbatim in retained title/abstract/document; replaced by kit snippet"
                problems.append("%s evidence not verbatim" % wid)
                kit_rows.append(RL.row("check_fix", "%s.evidence" % wid, before=ev, by="kit check",
                                       after=(rrow.get(wid) or {}).get("snippet") or "(empty)",
                                       reason="quote not verbatim in the retained text; kit snippet used"))
                d["evidence"] = (rrow.get(wid) or {}).get("snippet") or ""
            else:
                d["evidence_check"] = "verbatim"
        dmap[wid] = d
    # criterion checks: each decision may carry checks {criterion_id: yes|no|unclear}; the kit derives the label
    crit_all = rank.get("criteria") or L.load_json(os.path.join(WORK, "criteria.json"), {}) or {}
    CR = [c for c in (crit_all.get("criteria") or []) if isinstance(c, dict) and c.get("id")]
    CRI = {str(c["id"]): c for c in CR}
    evidence_rows=[]
    for wid, d in dmap.items():
        ck = d.get("checks")
        if not isinstance(ck, dict) or not ck:
            if CR:
                problems.append("%s has no criterion checks (add \"checks\": {criterion id: yes|no|unclear})" % wid)
            continue
        norm = {}
        for k_, v_ in ck.items():
            value = str(v_).strip().casefold()
            if value in {"yes", "y", "met", "true", "pass", "satisfied", "是", "满足"}:
                norm[str(k_)] = "yes"
            elif value in {"no", "n", "not met", "false", "fail", "failed", "否", "不满足"}:
                norm[str(k_)] = "no"
            else:
                norm[str(k_)] = "unclear"
        verified=d.get("criterion_evidence") or {}
        strict=crit_all.get("require_located_checks") is True
        record=W[wid]
        for cid in list(norm):
            supplied=verified.get(cid,"") if isinstance(verified,dict) else ""
            quote=supplied.get("quote","") if isinstance(supplied,dict) else supplied
            quote=str(quote or "").strip()
            field=next((key for key in ("title","abstract") if quote and _norm_ws(quote) in _norm_ws(record.get(key) or "")),None)
            locator=record.get("field_source",{}).get(field,"") if field else ""
            if quote and not field:
                for loc in record.get("records",[]):
                    if not loc.endswith("::$"):
                        continue
                    filename=loc.split("::")[0]
                    safe=re.sub(r"[^A-Za-z0-9._-]","_",filename)+".txt"
                    text_path=P("docs",safe)
                    if os.path.isfile(text_path) and _norm_ws(quote) in _norm_ws(open(text_path,encoding="utf-8").read()):
                        field="document"; locator=filename;break
            supplied_state=norm[cid]
            if norm[cid] in ("yes","no") and not field and (strict or bool(quote)):
                norm[cid]="unclear"
                problems.append(wid+"/"+cid+": criterion evidence could not be located")
            evidence_rows.append([wid,cid,supplied_state,norm[cid],field or "",locator,quote])
        d["checks"] = norm
        if CR:
            req = [c for c in CR if c.get("required", True)]
            miss = [str(c["id"]) for c in CR if str(c["id"]) not in norm]
            if miss:
                problems.append("%s: criteria not checked: %s" % (wid, ", ".join(miss)))
            if any(norm.get(str(c["id"])) == "no" for c in req):
                der = "exclude"
            elif all(norm.get(str(c["id"])) == "yes" for c in req):
                der = "include"
            else:
                der = "maybe"
            tree=crit_all.get("eligibility_rule")
            if tree is not None:
                used=set()
                try:
                    verdict=protocol_truth(tree,norm,set(CRI),used)
                    others=[norm.get(str(c["id"]),"unclear") for c in req if str(c["id"]) not in used]
                    values=others+[verdict]
                    der="exclude" if "no" in values else "include" if all(x=="yes" for x in values) else "maybe"
                except ValueError as err:
                    der="maybe";problems.append(wid+": cannot resolve eligibility rule: "+str(err))
            tw = sum(float(c.get("weight", 1)) for c in CR) or 1.0
            sc_ = sum(float(c.get("weight", 1)) * {"yes": 1.0, "unclear": 0.5}.get(norm.get(str(c["id"])), 0.0) for c in CR)
            d["judgment_score"] = round(sc_ / tw, 3)
            d["derived_label"] = der
            failed = [str(c["id"]) for c in req if norm.get(str(c["id"])) == "no"]
            unclear = [str(c["id"]) for c in CR if norm.get(str(c["id"])) == "unclear"]
            if failed and (tree is None or der=="exclude"):
                d["failed_criteria"] = failed
            if unclear and (tree is None or der=="maybe"):
                d["unclear_criteria"] = unclear
    with open(os.path.join(OUT,"criterion_evidence.csv"),"w",encoding="utf-8",newline="") as evidence_file:
        writer=csv.writer(evidence_file)
        writer.writerow(["work_id","criterion","submitted_check","used_check","source_field","source_locator","verbatim_quote"])
        writer.writerows(evidence_rows)
    # fabricated identifiers anywhere in decisions text
    known = set()
    for w in s["works"]:
        known |= {w.get("doi") or ""} | {v.get("doi") or "" for v in w.get("versions") or []}
        known |= {r.get("doi") for r in w.get("references") or [] if r.get("doi")}
    for d in s.get("documents") or []:
        known |= set((d.get("doc") or {}).get("dois_in_text") or [])
    known |= {re.sub(r"\.s\d{3}$", "", x) for x in list(known) if x}
    dec_txt = json.dumps(dec, ensure_ascii=False)
    unknown_dois = sorted(set(L.norm_doi(m.group(1)) for m in L.DOI_RE.finditer(dec_txt)) - known - {""})
    if unknown_dois:
        problems.append("DOIs written by the agent that appear in no input: %s (not used as results)" % ", ".join(unknown_dois[:8]))
        kit_rows.append(RL.row("check_fix", "DOIs that appear in no input", before=", ".join(unknown_dois[:4]),
                               after="not used as results", by="kit check", n=len(unknown_dois)))
    # order
    lab_order = {"include": 0, "maybe": 1, "exclude": 2}
    order = []
    for x in (dec.get("order") or []):
        if x in W and x not in order:
            order.append(x)
    ids = [w["id"] for w in s["works"]]

    def proposed_label(wid):
        value = str(dmap.get(wid, {}).get("label") or "").strip().lower()
        if not value:
            return rrow.get(wid, {}).get("label", "maybe")
        if value.startswith(("incl", "keep", "core", "retain", "direct")):
            return "include"
        if value.startswith(("excl", "drop", "reject", "irrel", "not relevant")):
            return "exclude"
        return "maybe"

    def lab(wid):
        decision = dmap.get(wid, {})
        if decision.get("derived_label") and not str(decision.get("override_reason") or "").strip():
            return decision["derived_label"]
        return proposed_label(wid)

    for wid, decision in dmap.items():
        derived = decision.get("derived_label")
        if not derived:
            continue
        proposed = proposed_label(wid)
        if derived == proposed:
            decision["label_check"] = "consistent with criterion checks"
        elif lab(wid) == derived:
            decision["label_check"] = f"changed {proposed} to {derived} from required checks"
            kit_rows.append(RL.row("reconcile", f"{wid}.label", before=proposed, after=derived,
                                   reason="required-criterion checks", by="kit"))
        else:
            decision["label_check"] = f"override of derived label {derived}: {decision['override_reason']}"
    tier_rank = {"core": 0, "method": 1, "background": 2}

    def jkey(x):
        d_ = dmap.get(x) or {}
        w_ = W[x]
        return (lab(x) == "exclude", tier_rank.get(str(d_.get("tier") or "").lower(), 3), lab_order[lab(x)],
                -(d_.get("judgment_score") if d_.get("judgment_score") is not None else -1),
                {"high": 0, "medium": 1, "low": 2}.get(str(d_.get("confidence") or "").lower(), 3),
                (rrow.get(x) or {}).get("rank", 10 ** 6), -(w_.get("year") or 0), x)
    JUDGED_TIE_RULE = ("tier first (core > method > background), so a primary study that answers the question is never "
                       "ranked below a background review; within a tier, label (include > maybe), then criterion "
                       "judgment_score (share of weighted criteria met; unclear = half), then confidence (high > "
                       "medium > low), then the keyword-match rank of the criteria facets (title hits first), then "
                       "publication year (newer first), then work id; excluded works are never ranked")
    if not order and dmap:
        order = sorted([x for x in dmap if lab(x) != "exclude"], key=jkey)
    elif order and dmap:
        # the agent's order is kept within each label class; excluded works never sit in the ranked order
        order = [x for x in order if x in W and lab(x) != "exclude"]

    n_real = [w["id"] for w in s["works"] if w["dbs"] != ["crossref_reference"]]
    if dmap and len(n_real) <= 60:
        nj = [x for x in n_real if x not in dmap]
        if nj:
            problems.append("all-record screening: %d of %d works have no decision: %s" % (len(nj), len(n_real), " ".join(nj[:20])))
    for x_, d_ in dmap.items():     # a reason that argues for exclusion must not carry a keep label
        if lab(x_) != "exclude" and re.search(r"\bexclu(de|ded|sion)\b|排除|不纳入|not eligible", str(d_.get("reason") or ""), re.I) \
                and not re.search(r"\bnot exclu|\bnot an? exclu|不排除|rather than exclu", str(d_.get("reason") or ""), re.I):
            problems.append("%s is labelled %s but its reason argues for exclusion: make label and reason agree" % (x_, lab(x_)))
    for a_ in s.get("annotations") or []:
        for r_ in a_["rows"]:
            if not r_["agree"] and r_["work_id"] in dmap and not dmap[r_["work_id"]].get("adjudication"):
                problems.append("%s: screener opinions disagree (%s) and the decision has no `adjudication`" % (
                    r_["work_id"], "; ".join("%s=%s" % kv for kv in r_["opinions"].items())))
    rest = sorted([x for x in ids if x not in order],
                  key=lambda x: (lab_order[lab(x)], (rrow.get(x) or {}).get("rank", 10 ** 6), x))
    final = order + rest
    results, excluded, unreviewed = [], [], []
    judged = bool(dmap)
    cap0 = _case_cap(s.get("case") or {})   # empty slots under the case cap are filled with top kit-rule includes
    for wid in final:
        w = W[wid]
        l = lab(wid)
        d = dmap.get(wid, {})
        r = rrow.get(wid, {})
        fill_ok = bool(cap0) and l == "include" and len(results) < cap0 and judged and not d and wid not in order
        if judged and not d and wid not in order and not fill_ok:
            # not judged by the agent: kept out of the ranked list (precision), listed compactly for review
            if l != "exclude":
                unreviewed.append({"work_id": wid, "kit_label": l, "score": r.get("score"),
                                   "title": (w.get("title") or "")[:120], "doi": w.get("doi") or "", "year": w.get("year")})
            else:
                excluded.append({"work_id": wid, "title": (w.get("title") or "")[:140], "doi": w.get("doi"),
                                 "reason": _auto_reason(r) or "not matched", "decided_by": "kit rule",
                                 "source": w["records"][0]})
            continue
        item = {"work_id": wid, "label": l, "tier": d.get("tier", "") if l != "exclude" else "",
                "title": w.get("title"), "authors": (w.get("authors") or [])[:3] + (["et al."] if len(w.get("authors") or []) > 3 else []),
                "year": w.get("year"), "venue": w.get("venue"), "doi": w.get("doi"), "pmid": w.get("pmid"),
                "type": w.get("type"), "source_dbs": w["dbs"], "source_locators": w["records"][:4],
                "found_by_queries": w.get("queries", [])[:2],
                "relevance_reason": d.get("reason") or _auto_reason(r),
                "evidence": d.get("evidence") or r.get("snippet") or "",
                "evidence_check": d.get("evidence_check", "kit snippet" if r.get("snippet") else "none"),
                "score": r.get("score"),
                "decided_by": "agent judgment checked by kit" if d else (
                    "kit rule (not judged by the agent; fills an empty slot under the case cap)" if judged and r else
                    "kit rule" if r else "unranked")}
        if re.search(r"\.s\d{3}$", item.get("doi") or ""):
            item["article_doi"] = re.sub(r"\.s\d{3}$", "", item["doi"])
            item["doi_note"] = "only supplementary-file DOI(s) retained; article_doi is the parent article"
        if not d and r.get("hits"):
            item["matched_terms"] = r.get("hits")
        for k in ("case_label", "role", "subquestions", "relation", "path", "note", "confidence", "class", "alert",
                  "checks", "derived_label", "judgment_score", "failed_criteria", "unclear_criteria", "label_check",
                  "override_reason"):
            if d.get(k) is not None and d.get(k) != "":
                item[k] = d[k]
        if r.get("rank"):
            item["lexical_rank"] = r.get("rank")
        if w.get("flags"):
            item["flags"] = w["flags"]
        if w.get("conflicts"):
            item["metadata_conflicts"] = [{"field": c["field"], "values": list(c["values"].values())[:3]} for c in w["conflicts"]]
        if w.get("versions"):
            item["versions"] = w["versions"]
        if len(w["records"]) > 1:
            item["field_source"] = {k: v for k, v in (w.get("field_source") or {}).items()
                                    if k in ("title", "authors", "year", "venue", "doi", "pmid", "abstract")}
        if w.get("missing"):
            item["missing_metadata"] = w["missing"]
        if l == "exclude":
            ex_ = {"work_id": wid, "title": (w.get("title") or "")[:140], "doi": w.get("doi"),
                   "reason": d.get("reason") or _auto_reason(r) or "not matched",
                   "decided_by": "agent" if d else "kit rule", "source": w["records"][0]}
            for k in ("case_label", "checks", "failed_criteria", "derived_label", "label_check", "evidence", "confidence"):  # no tier on exclusions
                if d.get(k):
                    ex_[k] = d[k]
            excluded.append(ex_)
        else:
            results.append(item)
    excluded.sort(key=lambda e: e.get("decided_by") != "agent")
    prev_only = []
    if delta and delta.get("rows") is not None and (delta.get("previous_files") or []):
        cur_ids = {r["work"] for r in delta["rows"]}
        keep_ex = []
        for e in excluded:
            if e["work_id"] not in cur_ids and e.get("decided_by") != "agent":
                prev_only.append(e["work_id"])
            else:
                keep_ex.append(e)
        excluded = keep_ex
    cap = _case_cap(s.get("case") or {})
    if cap and len(results) > cap:
        # works the plan names as evidence for a sub-question stay inside the cap (they replace the lowest-ranked others)
        cov = []
        for q in dec.get("plan") or []:
            if isinstance(q, dict):
                for x in q.get("covered_by") or []:
                    if x in W and x not in cov:
                        cov.append(x)
        keep = [it for it in results if it["work_id"] in cov][:cap]
        rest = [it for it in results if it["work_id"] not in {k["work_id"] for k in keep}]
        n_free = cap - len(keep)
        head = set(id(it) for it in keep + rest[:n_free])
        new_res = [it for it in results if id(it) in head]
        extra = [it for it in results if id(it) not in head]
        results = new_res
        for i, it in enumerate(results):
            it["rank"] = i + 1
        print("NOTE: case caps results at %d: %d lower-ranked works moved to over_cap_candidates (no action needed)%s" % (
            cap, len(extra), "; sub-question evidence kept inside the cap" if keep else ""))
    else:
        extra = []
    if graph:   # deterministic relation + citation path to the seed(s) for every listed work
        for it in results:
            rel, pth = _relation(graph, it["work_id"])
            if rel and re.search(r"no (retained )?(citation )?edge|not connected|no citation", str(it.get("relevance_reason") or ""), re.I) \
                    and rel != "seed":
                problems.append("%s: reason says no citation edge but the graph has '%s' (fix the label/reason)" % (it["work_id"], rel))
                it["kit_relation_check"] = "graph has a retained edge: " + rel
            if rel and not it.get("relation"):
                it["relation"] = rel
            if pth and not it.get("path"):
                it["path"] = pth
            elif pth:
                it["kit_path"] = pth
    for i, it in enumerate(results):
        it["rank"] = i + 1
    resp = []
    for m in s["responses"]:
        e = {"file": m["file"], "db": m["db"], "query": m.get("query") or m.get("wrapper_query") or "",
             "total": m.get("total"), "returned": m.get("returned")}
        for k in ("error", "wrapper_error", "empty", "kind", "seed", "access_note", "next_cursor", "wrapper_status", "wrapper_status_code",
                  "wrapper_http_status", "wrapper_fetched_at", "wrapper_retrieved_at", "wrapper_url"):
            if m.get(k) not in (None, ""):
                e[k] = m[k] if not isinstance(m[k], dict) else json.dumps(m[k])[:200]
        resp.append(e)
    status_notes = {
        "empty_responses": [r["file"] for r in resp if r.get("empty") and r["db"] not in ("generic", "unknown")],
        "non_record_files": [r["file"] for r in resp if r.get("empty") and r["db"] in ("generic", "unknown") and not r.get("error")],
        "failed_responses": [{"file": r["file"], "error": str(r.get("error") or r.get("wrapper_error"))[:200]}
                             for r in resp if r.get("error") or r.get("wrapper_error")],
        "non_ok_status": [{"file": r["file"], "status": r.get("wrapper_status") or r.get("wrapper_status_code") or r.get("wrapper_http_status")}
                          for r in resp if (r.get("wrapper_status") or r.get("wrapper_status_code") or r.get("wrapper_http_status"))
                          not in (None, "ok", 200, "200", "success")],
        "access_limited": [{"file": m["file"], "note": m["access_note"]} for m in s["responses"] if m.get("access_note")],
        "parse_errors": s.get("errors") or [],
        "truncated_or_paged": [r["file"] for r in resp if r.get("total") not in (None, "") and r.get("returned") is not None
                               and str(r["total"]).isdigit() and int(r["total"]) > int(r["returned"] or 0)],
        "metadata_conflicts": sum(1 for w in s["works"] if w["conflicts"]),
        "works_missing_doi": sum(1 for w in s["works"] if not w.get("doi")),
        "retraction_or_correction_flags": [w["id"] for w in s["works"] if any(f.startswith(("retract", "correction")) for f in w["flags"])],
        "possible_duplicates_for_review": s.get("possible_duplicates")[:30],
        "version_links_not_merged": s.get("unmerged_version_links")[:30],
        "live_access": "not performed: the case is source-bound (retained responses only); no claim about live database coverage, latest publications or global novelty",
        "kit_checks": problems,
    }
    if s["n_records"] == 0 and not s["responses"]:
        st = "input_error"
    elif not results and not excluded:
        st = "empty"
    else:
        st = "complete" if (not auto and dec) else "partial"
    status = _contract_status_value(s["contract"], st)
    st_kit = status
    if dec.get("status"):
        status = dec["status"]
    lim = []
    if status_notes["failed_responses"] or status_notes["access_limited"]:
        lim.append("failed or access-limited sources")
    if status_notes["truncated_or_paged"]:
        lim.append("result pages truncated (total > returned)")
    status_basis = ("analysis complete for the retained material" if not auto and dec else "automatic draft") + (
        "; coverage limited by: " + ", ".join(lim) if lim else "")
    if status_notes["failed_responses"] or status_notes["access_limited"]:
        if status == _contract_status_value(s["contract"], "complete"):
            status = _contract_status_value(s["contract"], "partial")
            status_basis += " -> reported as partial: at least one retained source failed or was access-limited"
            kit_rows.append(RL.row("relabel", "status", before=dec.get("status") or st_kit, after=status, by="kit check",
                                   reason="at least one retained source failed or was access-limited"))
    elif lim:
        status_basis += (" (truncated pages are a property of the retained snapshot: every retained record was "
                         "processed; hits beyond the retained pages are reported as not covered, not as done)")
    opts_ = _status_options(s["contract"])
    if opts_ and status not in opts_ and not dec.get("status"):
        status_basis += "; no value of the contract's status list (%s) means this, so the plain word is used" % " | ".join(opts_)
    unc = dec.get("uncertainties") or []
    unc = list(unc) if isinstance(unc, list) else [unc]
    if auto:
        unc.append("automatic draft written before the agent's relevance judgments; ranking is kit-rule only")
    if status_notes["failed_responses"]:
        unc.append("%d responses failed (see status_notes.failed_responses); their coverage is missing" % len(status_notes["failed_responses"]))
    if status_notes["truncated_or_paged"]:
        unc.append("responses with more hits than retained (paging not available offline): %s" % ", ".join(status_notes["truncated_or_paged"][:6]))
    kit_unc = _kit_uncertainties(s, results, unreviewed, status_notes, delta)
    unc += kit_unc
    evidence = {
        "method": "offline replay of retained responses with %s %s: parse -> normalise -> dedup (shared identifier; "
                  "title+year+first author; preprint/published version links) -> criteria scoring -> agent judgment "
                  "with verbatim evidence -> verification (unknown ids/DOIs rejected)" % (SKILL_NAME, L.VERSION),
        "responses": resp,
        "dedup": {"records": s["n_records"], "works": len(s["works"]),
                  "merged_works": sum(1 for w in s["works"] if len(w["records"]) > 1),
                  "details": "dedup_record (groups, evidence, conflicts)"},
        "criteria": rank.get("criteria"), "ranking_rule": rank.get("method"),
    }
    if qlog:
        evidence["query_rounds"] = [{k: v for k, v in r.items() if k != "hits"} | {"hits": r["hits"][:40]} for r in qlog["rounds"]]
    if dec.get("plan"):
        evidence["plan"] = dec["plan"]
    if dec.get("stop_condition"):
        evidence["stop_condition"] = dec["stop_condition"]
    res = {"case_id": s["case_id"], "status": status, "status_basis": status_basis,
           "skill": {"name": SKILL_NAME, "kit_version": L.VERSION},
           "question": dec.get("question") or s["instruction"][:600],
           "summary": ("[kit counts] %d works from %d retained records; ranked %d (%s), excluded %d. " % (
               len(s["works"]), s["n_records"], len(results),
               ", ".join("%s %d" % (k_, sum(1 for it in results if it.get("label") == k_)) for k_ in ("include", "maybe")),
               len(excluded))) + (dec.get("summary") or ""),
           "results": results[:60], "excluded": excluded[:60], "evidence_record": evidence,
           "status_notes": status_notes, "uncertainties": unc, "sources": [], "change_records": []}
    if prev_only:
        res["previous_snapshot_only"] = {"note": "works present only in previous-run files (not hits of the current "
                                                 "window); not screened again and not alerted", "n": len(prev_only),
                                         "work_ids": prev_only[:60]}
    if extra:
        res["over_cap_candidates"] = {"note": "ranked below the case's result cap of %d" % cap,
                                      "items": [{"work_id": x["work_id"], "title": (x.get("title") or "")[:120],
                                                 "doi": x.get("doi")} for x in extra[:30]]}
    if unreviewed:
        res["unreviewed_candidates"] = {"note": "kit-rule include/maybe works the agent did not judge individually; "
                                                "not part of the ranked result list", "items": unreviewed[:40]}
    if len(results) > 60:
        res["uncertainties"].append("%d further ranked works only in candidates.csv (result.json lists 60)" % (len(results) - 60))
    if dec.get("plan"):
        res["plan"] = dec["plan"]
    res["database_coverage"] = coverage(s)
    # screening table: every work with its final label (agent decision, else kit rule), score and reason
    fin = {}
    for it in results:
        fin[it["work_id"]] = (it["label"], it.get("relevance_reason") or "", it.get("decided_by") or "")
    for it in extra:
        fin[it["work_id"]] = (it["label"] + " (ranked below the case cap)", it.get("relevance_reason") or "",
                              it.get("decided_by") or "")
    for it in excluded:
        fin[it["work_id"]] = ("exclude", it.get("reason") or "", it.get("decided_by") or "")
    for u in unreviewed:
        fin[u["work_id"]] = ("%s (kit rule, not judged by the agent)" % u.get("kit_label"), _auto_reason(rrow.get(u["work_id"])),
                             "kit rule")
    scr = []
    for w in s["works"]:
        if w["dbs"] == ["crossref_reference"] and w["id"] not in fin:
            continue
        lab_, why_, by_ = fin.get(w["id"], ((rrow.get(w["id"]) or {}).get("label", "unranked"),
                                             _auto_reason(rrow.get(w["id"])), "kit rule" if w["id"] in rrow else "none"))
        cl_ = (dmap.get(w["id"]) or {}).get("case_label")
        scr.append({"work_id": w["id"], "title": (w.get("title") or "")[:110], "year": w.get("year"), "label": lab_,
                    **({"case_label": cl_} if cl_ else {}),
                    "kit_label": (rrow.get(w["id"]) or {}).get("label"), "score": (rrow.get(w["id"]) or {}).get("score"),
                    "reason": str(why_)[:200], "decided_by": by_, "locator": w["records"][0],
                    **{k_: (dmap.get(w["id"]) or {})[k_] for k_ in ("checks", "derived_label", "judgment_score", "confidence",
                                                                  "evidence")
                       if (dmap.get(w["id"]) or {}).get(k_) not in (None, "")}})
    cnt_ = {}
    for x in scr:
        cnt_[x["label"]] = cnt_.get(x["label"], 0) + 1
    res["screening"] = {"note": "every screened work with its final label (agent decision where given, else the kit "
                                "rule), kit label, score, reason and first source locator; candidates.csv has the same rows",
                        "n": len(scr), "counts": cnt_, "items": scr}
    rq = [{"work_id": it["work_id"], "why": "label maybe: needs a human check", "title": (it.get("title") or "")[:100]}
          for it in results if it.get("label") == "maybe"]
    rq += [{"work_id": u["work_id"], "why": "kit rule says %s but the agent did not judge it" % u.get("kit_label"),
            "title": (u.get("title") or "")[:100]} for u in unreviewed if u.get("kit_label") in ("include", "maybe")]
    seen_pairs = set()
    for x in (s.get("unmerged_version_links") or [])[:15]:
        pr = tuple(sorted([str(x.get("a")), str(x.get("b"))]))
        if pr not in seen_pairs:
            seen_pairs.add(pr)
            rq.append({"pair": list(pr), "why": "version link not merged: %s" % x.get("why")})
    for x in (s.get("possible_duplicates") or [])[:15]:
        pr = tuple(sorted([str(x.get("a")), str(x.get("b"))]))
        if pr not in seen_pairs:
            seen_pairs.add(pr)
            rq.append({"pair": list(pr), "why": "possible duplicate (title similarity %s)" % x.get("title_jaccard")})
    rq_ids = {x.get("work_id") for x in rq}
    for it in list(results) + list(extra):
        d_ = dmap.get(it["work_id"]) or {}
        why_ = []
        if it.get("label") == "maybe" and it["work_id"] not in rq_ids:
            why_.append("label maybe: needs a human check")
        if d_.get("unclear_criteria"):
            why_.append("criteria unclear from the abstract: %s" % ", ".join(d_["unclear_criteria"]))
        if str(d_.get("confidence") or "").lower() == "low":
            why_.append("low-confidence decision")
        if why_ and it["work_id"] not in rq_ids:
            rq.append({"work_id": it["work_id"], "why": "; ".join(why_), "title": (it.get("title") or "")[:100]})
            rq_ids.add(it["work_id"])
    rq += [{"check": p_, "why": "kit check"} for p_ in problems[:10]]
    res["human_review_items"] = {"note": "items a human reviewer should look at", "n": len(rq), "items": rq[:60]}
    res["ranking_method"] = {"kit_rule": rank.get("method") or RANK_METHOD, "criteria": rank.get("criteria"),
                           "k_or_cap": cap or "none stated in the case",
                           "tie_break": "equal kit score: later year first, then work id",
                           "agent_override": "agent decisions override kit labels; final order = the agent's order, "
                                             "then the remaining works by kit rank"}
    if CR:
        n_inc = sum(1 for it in results if it.get("label") == "include")
        ties = {}
        for it in results:
            d_ = dmap.get(it["work_id"]) or {}
            if d_.get("judgment_score") is not None:
                ties.setdefault((it.get("label"), str(d_.get("tier") or ""), d_["judgment_score"]), []).append(it["work_id"])
        res["ranking_method"] = {
            "primary_basis": "criterion judgments, not title keywords: every judged work carries checks "
                             "{criterion: yes|no|unclear}; label derived as exclude if a required criterion is 'no', "
                             "include if all required criteria are 'yes', otherwise maybe (needs human check)",
            "criteria": [{k_: c.get(k_) for k_ in ("id", "text", "required", "weight") if c.get(k_) is not None} for c in CR],
            "judgment_score": "sum of weights of criteria met (unclear counts half) / sum of all weights, 0-1",
            "order_rule": JUDGED_TIE_RULE,
            "order_source": "agent's explicit order (checked: no lower label above a higher one)" if dec.get("order")
                            else "computed by the kit from the rule above",
            "k": cap or s.get("k_attention") or n_inc, "k_basis": "result cap stated in the case" if cap else
                 ("k stated in the task instruction (top-k the user reads first; every record is still labelled)"
                  if s.get("k_attention") else "no k in the case: k = number of works labelled include"),
            "ties": [{"label": k_[0], "tier": k_[1], "judgment_score": k_[2], "works": v_,
                      "resolved_by": "confidence, then keyword-match rank, then year, then work id"} for k_, v_ in ties.items() if len(v_) > 1],
            "lexical_prefilter": {"rule": rank.get("method") or RANK_METHOD, "role": "only orders the candidates for "
                                  "reading; never decides a label or the final order of judged works"}}
        # audit: where the keyword (lexical) rank and the judged rank disagree
        kk = res["ranking_method"]["k"] or 10
        aud = []
        fin_rank = {it["work_id"]: it["rank"] for it in results}
        for wid in list(dmap):
            lr = (rrow.get(wid) or {}).get("rank")
            fr = fin_rank.get(wid)
            if lr is None:
                continue
            if (lr <= kk and (fr is None or fr > kk)) or (fr is not None and fr <= kk and lr > kk):
                d_ = dmap[wid]
                aud.append({"work_id": wid, "title": (W[wid].get("title") or "")[:100], "lexical_rank": lr,
                            "final_rank": fr, "final_label": lab(wid),
                            "why": (("failed " + ",".join(d_.get("failed_criteria") or [])) if d_.get("failed_criteria")
                                    else ("unclear " + ",".join(d_.get("unclear_criteria") or [])) if d_.get("unclear_criteria")
                                    else str(d_.get("reason") or ""))[:160]})
        aud.sort(key=lambda x: x["lexical_rank"])
        res["ranking_audit"] = {
            "note": "works whose keyword-match rank and criterion-judged rank fall on different sides of k=%s: "
                    "title-keyword false positives demoted and relevant works the keyword rule under-ranked" % kk,
            "demoted_from_lexical_top_k": [x for x in aud if x["lexical_rank"] <= kk],
            "promoted_into_top_k": [x for x in aud if x["lexical_rank"] > kk],
            "label_vs_checks_disagreements": [x for x in dmap if (dmap[x].get("label_check") or "").startswith("label differs")]}
    if graph:
        def _wl(x):
            w_ = W.get(x) or {}
            return {"work_id": x, "title": (w_.get("title") or "")[:110], "year": w_.get("year"), "doi": w_.get("doi")}
        ed = []
        for e in graph["edges"]:
            if e["citing"] in W and e["cited"] in W:
                ed.append({"citing": e["citing"], "cited": e["cited"], "direction": "citing -> cited",
                           "edge_kind": "|".join(e["kinds"]), "source": (e["sources"] or [""])[0]})
        res["citation_edge_list"] = {"note": "edges between resolved works (citing -> cited) with the edge kind (which "
                                             "database reported it) and the raw locator; citation_edges.csv has every edge",
                                     "n": len(ed), "items": ed[:150]}
        fw, bw = [], []
        for sd, p_ in graph["per_seed"].items():
            for x in p_["forward"]:
                if x in W:
                    fw.append(dict(_wl(x), seed=sd, link=_relation(graph, x)[0], decision=fin.get(x, ("",))[0],
                                   **{k_: dmap[x][k_] for k_ in ("relation", "role", "confidence") if dmap.get(x, {}).get(k_)}))
            for x in p_["backward"]:
                if x in W:
                    bw.append(dict(_wl(x), seed=sd, link=_relation(graph, x)[0], decision=fin.get(x, ("",))[0],
                                   **{k_: dmap[x][k_] for k_ in ("role", "relation", "confidence") if dmap.get(x, {}).get(k_)}))
            n_ext = len([x for x in p_["backward"] if x not in W])
        res["forward_citation_list"] = {"note": "works that cite a seed (retained responses only); `relation` / `role` "
                                                "(how the citer relates to the seed) is the agent's judgment where given",
                                        "n": len(fw), "items": fw}
        res["backward_reference_list"] = {"note": "works a seed cites that resolve to a retained record; unresolved ids "
                                                  "are counted in citation_graph.per_seed.backward_external",
                                          "n": len(bw), "items": bw}
    res["field_mapping"] = res["database_coverage"].pop("field_mapping")
    res["field_mapping"]["systematically_missing_by_database"] = {
        d: v.get("systematically_missing_fields") for d, v in res["database_coverage"]["per_db"].items()
        if v.get("systematically_missing_fields")}
    in_res = {it["work_id"] for it in results}
    aw_works = [w for w in s["works"] if w["dbs"] != ["crossref_reference"] or w["id"] in in_res]
    n_ref_only = len(s["works"]) - len(aw_works)
    res["all_works"] = {"note": "every deduplicated work (relevant or not) with identifiers, sources and per-field "
                                "provenance (field_source value = index into that work's records list, i.e. the raw "
                                "response locator the field was taken from); relevance judgments are in results/excluded",
                        "n": len(s["works"]),
                        "items": [{"work_id": w["id"], "title": (w.get("title") or "")[:160], "year": w.get("year"),
                                   "venue": w.get("venue"), "first_author": (w.get("authors") or [""])[0],
                                   "doi": w.get("doi"), "ids": {k: w[k] for k in ("pmid", "pmcid", "arxiv", "openalex")
                                                                if w.get(k)},
                                   "dbs": w["dbs"], "records": w["records"][:6],
                                   "field_source": {k: (w["records"].index(v) if v in w["records"][:6] else v)
                                                    for k, v in (w.get("field_source") or {}).items()
                                                    if k in ("title", "year", "venue", "doi", "authors", "abstract")},
                                   "conflicts": [c["field"] for c in w.get("conflicts") or []],
                                   "flags": w.get("flags") or []}
                                  for w in aw_works[:150]]}
    if n_ref_only:
        res["all_works"]["reference_list_only_works"] = {
            "n": n_ref_only, "note": "works known only from a deposited reference list (cited references, not database "
                                     "search records); listed here only when ranked; all of them are in all_works.json"}
    res["all_works"]["full_file"] = "all_works.json (every work, every record locator and per-field source)"
    res["dedup_record"] = {
        "rule": "same work when records share DOI/PMID/PMCID/arXiv/OpenAlex/S2 id, or identical normalised title + "
                "year within 1 + same first-author family name (no DOI conflict), or a Crossref preprint/version/"
                "component relation; similar titles alone never merge",
        "field_precedence": " > ".join(L.DB_PRIORITY) + "; published version before preprint",
        "counts": {"records": s["n_records"], "works": len(s["works"]),
                   "merged_works": sum(1 for w in s["works"] if len(w["records"]) > 1)},
        "groups": [{"work_id": w["id"], "records": w["records"][:6], "dbs": w["dbs"],
                    "evidence": w.get("merge_evidence") or [],
                    "decision": "merged into one work (%s)" % ("; ".join(w.get("merge_evidence") or [])[:160]),
                    "conflicts": [{"field": c["field"], "values": list(c["values"].values())[:3], "kept": c.get("kept"),
                                   "kept_from": (c.get("kept_from") or "").split("::")[0], "rule": c.get("rule")}
                                  for c in w["conflicts"]]}
                   for w in s["works"] if len(w["records"]) > 1][:40],
        "kept_apart_for_review": (s.get("possible_duplicates") or [])[:20],
        "version_links_not_merged": (s.get("unmerged_version_links") or [])[:20]}
    if graph:
        res["citation_graph"] = _graph_summary(graph, W, dec)
    if delta and (delta.get("previous_files") or delta["window"].get("start")):
        res["incremental_tracking"] = _delta_summary(delta, lab if dmap else None)
    # screener opinions in the input (annotation tables): every row with its final label and the adjudication
    fin_rank_ = {it["work_id"]: it.get("rank") for it in results}
    fin_lab_ = {x["work_id"]: x["label"] for x in res["screening"]["items"]}
    native_by_work={}
    native_index={}
    for wid,record in W.items():
        native=dict(record.get("other_ids") or {})
        keys=[native.get(k) for k in ("record_id","id","accession","candidate_id","local_id")]
        keys.extend([record.get("doi"),record.get("pmid"),record.get("pmcid")])
        ids=list(dict.fromkeys(str(v) for v in keys if v))
        native_by_work[wid]=ids
        for ident in ids+[wid]:
            native_index.setdefault(ident.casefold(),set()).add(wid)
    order_view=[{"rank":row.get("rank"),"work_id":row["work_id"],
                 "native_ids":native_by_work.get(row["work_id"],[]),"title":row.get("title"),
                 "priority_basis":dmap.get(row["work_id"],{}).get("reason",""),
                 "source_locators":W[row["work_id"]].get("records",[])} for row in results]
    note_view=[]
    for native,reader,proposal,basis,loc in review_notes(s["input_dir"]):
        keys=native_index.get(native.casefold(),set());wid=next(iter(keys)) if len(keys)==1 else None
        decision=dmap.get(wid,{})
        note_view.append({"native_id":native,"reviewer":reader,"proposal":proposal,"reader_reason":basis,
                          "input_locator":loc,"work_id":wid,"final_disposition":fin_lab_.get(wid,"unresolved"),
                          "adjudication":decision.get("adjudication") or decision.get("reason") or "Requires review",
                          "support":decision.get("evidence") or "",
                          "missing_or_unclear_criteria": [cid for cid,val in (decision.get("checks") or {}).items() if val=="unclear"],
                          "source_locators":W[wid].get("records",[]) if wid else []})
    roster=[]
    for wid,rec in W.items():
        decision=dmap.get(wid,{})
        for native in native_by_work[wid] or [wid]:
            roster.append({"record_id":native,"canonical_work":wid,"disposition":decision.get("case_label") or fin_lab_.get(wid),
                           "rank":fin_rank_.get(wid),"reason":decision.get("reason") or "Awaiting work-level review",
                           "source_locators":rec.get("records",[])})
    res["follow_up_priority"]=order_view
    res["reader_adjudications"]=note_view
    L.dump_json(os.path.join(OUT,"screening_handoff.json"),{"ranking":order_view,"screened_records":roster,
                                                          "reader_adjudications":note_view})
    if s.get("annotations"):
        so = []
        for a_ in s["annotations"]:
            for x in a_["rows"]:
                d_ = dmap.get(x["work_id"]) or {}
                so.append({"locator": x["locator"], "work_id": x["work_id"], "opinions": x["opinions"],
                           "agree": x["agree"], "input_note": x.get("note") or "",
                           "final_label": fin_lab_.get(x["work_id"], "row not matched to a candidate"),
                           **({"case_label": d_["case_label"]} if d_.get("case_label") else {}),
                           "final_rank": fin_rank_.get(x["work_id"]),
                           "adjudication": d_.get("adjudication") or (
                               ("decided by the criterion checks: " + str(d_.get("reason") or "")[:160]) if d_ else
                               "not judged by the agent (kit rule)")})
        res["screener_opinions"] = {
            "note": "opinion tables found in the input (not labels of this run); every row is matched to a work and "
                    "shows the final label; disagreements are adjudicated by the labelling standard, not by majority",
            "files": [{"file": a_["file"], "note": a_.get("note"), "rows": a_["n_rows"],
                       "disagreements": a_["n_disagreements"], "unmatched_rows": a_["unmatched_rows"]} for a_ in s["annotations"]],
            "items": so}
        nd_ = [x for x in so if not x["agree"] and not dmap.get(x["work_id"] or "", {}).get("adjudication")]
        if nd_ and isinstance(res.get("uncertainties"), list):
            res["uncertainties"].append("%d screener disagreements without an explicit adjudication (label follows the "
                                        "criterion checks): %s" % (len(nd_), ", ".join(str(x["work_id"]) for x in nd_[:12])))
    if dec.get("standard_conflicts"):
        res["standard_conflicts"] = dec["standard_conflicts"]
        res["evidence_record"]["standard_conflicts"] = dec["standard_conflicts"]
    if s.get("input_rankings"):
        kk_ = (res.get("ranking_method") or {}).get("k") or s.get("k_attention") or 10
        cmp_ = []
        for r_ in s["input_rankings"]:
            rows_ = []
            seen_ = set()
            for x in r_["items"]:
                wid = x["work_id"]
                if not wid or wid in seen_:
                    continue
                seen_.add(wid)
                fr = fin_rank_.get(wid)
                if x["input_rank"] <= kk_ or (fr is not None and fr <= kk_):
                    d_ = dmap.get(wid) or {}
                    rows_.append({"work_id": wid, "title": (W.get(wid, {}).get("title") or "")[:100],
                                  "input_rank": x["input_rank"], "final_rank": fr, "final_label": fin_lab_.get(wid),
                                  "why": (("failed " + ",".join(d_.get("failed_criteria") or [])) if d_.get("failed_criteria")
                                          else str(d_.get("reason") or "")[:160])})
            for wid, fr in fin_rank_.items():
                if fr is not None and fr <= kk_ and wid not in seen_:
                    d_ = dmap.get(wid) or {}
                    rows_.append({"work_id": wid, "title": (W.get(wid, {}).get("title") or "")[:100],
                                  "input_rank": "absent from the input ranking", "final_rank": fr,
                                  "final_label": fin_lab_.get(wid), "why": str(d_.get("reason") or "")[:160]})
            in_top = [x for x in rows_ if isinstance(x["input_rank"], int) and x["input_rank"] <= kk_]
            kept_top = [x for x in in_top if x["final_rank"] is not None and x["final_rank"] <= kk_]
            cmp_.append({"file": r_["file"], "note": r_.get("note"), "k": kk_,
                         "overlap_top_k": "%d of the input's top %d are also in the final top %d" % (len(kept_top), kk_, kk_),
                         "demoted": [x for x in in_top if x not in kept_top],
                         "promoted": [x for x in rows_ if x["final_rank"] is not None and x["final_rank"] <= kk_ and
                                      not (isinstance(x["input_rank"], int) and x["input_rank"] <= kk_)],
                         "unchanged_top_k": kept_top,
                         "agent_explanation": dec.get("ranking_comparison") or ""})
        res["input_ranking_comparison"] = {"note": "the final criterion-judged order compared with each ranking found "
                                                   "in the input (e.g. a keyword-based legacy order)", "tables": cmp_}
    if isinstance(s.get("contract"), dict) and any(re.search(r"conflict|冲突", k_, re.I) for k_ in s["contract"]):
        res["conflict_record"] = {
            "duplicates_and_versions": res.get("dedup_record"),
            "screener_disagreements": res.get("screener_opinions") or "no opinion table in the input",
            "standard_conflicts": dec.get("standard_conflicts") or "none recorded by the agent",
            "label_vs_checks_disagreements": ((res.get("ranking_audit") or {}).get("label_vs_checks_disagreements") or [])}
    # output contract: a contract key that maps to a kit section takes the section's content (no duplicate copy)
    cf = dict(dec.get("contract_fields") or {})
    if isinstance(s["contract"], dict):   # a contract key written at the top level of decisions.json counts too
        for k_ in s["contract"]:
            if k_ not in ("case_id", "status", "question", "summary", "uncertainties", "decisions", "order", "plan") \
                    and k_ in dec and k_ not in cf and dec[k_] not in (None, "", [], {}):
                cf[k_] = dec[k_]
    if isinstance(s["contract"], dict) and dec.get("stop_condition"):
        for k_ in s["contract"]:
            if re.search(r"stop|停止", k_, re.I) and k_ not in cf:
                cf[k_] = {"stop_condition": dec["stop_condition"],
                          "rounds": [{"round": r_.get("round"), "new": r_.get("n_new"), "cumulative": r_.get("cumulative")}
                                     for r_ in (qlog or {}).get("rounds", [])] if qlog else []}
    contract = s["contract"] if isinstance(s["contract"], dict) else {}
    filled = {}
    moved = {}
    run_keys = {}      # contract keys that ask for the run records by name
    unc_list = res["uncertainties"]
    for k in contract:
        if RL.contract_alias(k) and isinstance(cf.get(k), str):      # prose goes beside the structured record list
            res[k + "_note"] = cf.pop(k)
        if k in ("case_id", "status"):
            continue
        sec0 = _map_key(k, res) if k not in res else ""
        v0 = cf.get(k)
        pointer_like = isinstance(v0, str) or (isinstance(v0, dict) and len(json.dumps(v0, ensure_ascii=False)) < 800 and
                                               all(not isinstance(x, (list, dict)) for x in v0.values()))
        if k in cf and pointer_like and sec0 and not isinstance(res.get(sec0), str):
            res[k + "_note"] = cf[k]      # a prose note never replaces the kit's structured section
            cf = {kk: vv for kk, vv in cf.items() if kk != k}
        if k in cf:
            res[k] = cf[k]
            filled[k] = "written by the agent (decisions.json contract_fields)"
        elif RL.contract_alias(k):
            res[k] = []              # filled below from the run records
            run_keys[k] = RL.contract_alias(k)
            filled[k] = "filled by the kit from its run records"
        elif k not in res:
            sec = _map_key(k, res)
            if sec and sec not in moved and sec not in ("summary", "question", "status_notes") and sec not in contract:
                res[k] = res[sec]
                res[sec] = "moved to %s (output_contract field)" % k
                if sec == "database_coverage":
                    res[k]["field_mapping_ref"] = "field_mapping (crosswalk per database)"
                moved[sec] = k
            elif sec:
                res[k] = res[sec] if not isinstance(res[sec], str) or not res[sec].startswith("moved to") else res[moved[sec]]
            else:
                res[k] = {"note": "not produced by this run", "see": "results / evidence_record / status_notes"}
            filled[k] = ("filled by the kit from its '%s' section" % sec) if sec else "not produced"
    for k, v in cf.items():
        if k not in res:
            res[k] = v
        elif k in ("sources", "change_records") and k not in contract:
            res["agent_" + k] = v
    for k in contract:      # the agent wrote the review list itself: the empty kit section must not contradict it
        hr = res.get("human_review_items")
        if k in cf and k != "human_review_items" and isinstance(hr, dict) and not hr.get("items") and \
                (_map_key(k, res) == "human_review_items" or re.search(r"review|check|复核|核查", k, re.I)):
            res["human_review_items"] = {"see": k, "note": "review items are listed under the output_contract field '%s'" % k}
    _MOVED.clear()
    _MOVED.update(moved)
    for sec_, k_ in moved.items():      # a moved kit section lives only under its contract key
        if isinstance(res.get(sec_), str) and res[sec_].startswith("moved to"):
            del res[sec_]
    if "uncertainties" not in res:      # its content sits under a contract key; the top-level list stays too
        res["uncertainties"] = unc_list
    nf_ = [k for k, v in filled.items() if v == "not produced"]
    if nf_ and isinstance(unc_list, list):
        unc_list.append("output_contract fields with no content from this run: %s" % ", ".join(nf_))
    res["contract_mapping"] = filled
    kit_rows0 = list(kit_rows)
    unc_own = "uncertainties" in contract and "uncertainties" in cf      # the agent's contract value stays untouched

    def put_run_records(more=()):
        b_ = RL.build(WORK, OUT, lambda: _source_rows(s, results), unc_list if isinstance(unc_list, list) else [unc_list],
                      lambda: kit_rows0 + _change_rows(s, W, dmap, rrow, lab, delta, extra, [], qlog) + list(more),
                      budgets=(3200, 12000, 3600), case_id=s["case_id"])
        for k_ in ("sources", "change_records"):
            if k_ in cf and k_ in contract:
                res["kit_" + k_] = b_[k_]
            else:
                res[k_] = b_[k_]
        for k_, sec_ in run_keys.items():
            res[k_] = b_[sec_]
        if not unc_own:
            res["uncertainties"] = b_["uncertainties"]
            if "uncertainties" in moved:
                res[moved["uncertainties"]] = unc_list
    put_run_records()
    for sec_, keep_ in (("screening", 0), ("citation_edge_list", 0), ("forward_citation_list", 0),
                        ("backward_reference_list", 0), ("human_review_items", 15)):
        v_ = res.get(sec_)
        if sec_ not in moved and sec_ not in contract and isinstance(v_, dict) and len(v_.get("items") or []) > keep_:
            v_["items_total"] = len(v_["items"])
            v_["items"] = v_["items"][:keep_]
            v_["note"] = v_.get("note", "") + ("; first %d items shown" % keep_ if keep_ else
                                               "; items omitted here (not an output_contract field): see candidates.csv / citation_edges.csv")
    if "field_mapping" not in contract and "field_mapping" not in filled.values() and isinstance(res.get("field_mapping"), dict):
        fm = res["field_mapping"]
        res["field_mapping"] = {"note": "per-database field crosswalk: docs/FIELD_MAPPING.md of the skill; rules below",
                                "rules": fm.get("rules"),
                                "systematically_missing_by_database": fm.get("systematically_missing_by_database")}
    # a contract key that asks for ALL candidates gets the excluded records appended after the ranked ones
    for k_, desc_ in (contract or {}).items():
        if isinstance(res.get(k_), list) and "'results'" in str(filled.get(k_)) and "excluded" not in contract and \
                re.search(r"全部|所有|每一?条|\ball\b|\bevery\b|\beach\b", str(desc_), re.I):
            res[k_] = list(res[k_]) + [dict(x, rank=None, ranked=False, label=x.get("label") or "exclude") for x in (res.get("excluded") or [])
                                       if isinstance(x, dict)]
            filled[k_] = filled[k_] + " + every excluded record after the ranked ones (rank null)"
    rkey = moved.get("results", "results")
    ekey = moved.get("excluded", "excluded")
    n_before = _section_sizes(res)
    cap_bytes = CAP_BYTES + sum(RL.jsize(v_) for k_, v_ in res.items()      # the run records never push other sections out
                                if k_ in ("sources", "change_records") and k_ not in contract)
    cap_bytes += RL.jsize(kit_unc) + (RL.jsize(unc_list) if "uncertainties" in moved else 0)
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    for _ in range(120):
        if len(txt.encode()) <= cap_bytes:
            break
        compact = json.dumps(res, ensure_ascii=False, separators=(",", ":"))
        if len(compact.encode()) <= cap_bytes - 2000:
            txt = compact          # same content, whitespace-free JSON
            break
        aw = res.get(moved.get("all_works", "all_works"))
        if isinstance(aw, dict) and moved.get("all_works") is None and aw.get("items"):
            res["all_works"] = {"note": "omitted for size; candidates.csv and work/sk/state.json hold every work",
                                "n": aw.get("n")}
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if isinstance(res.get("unreviewed_candidates"), dict) and len(res["unreviewed_candidates"]["items"]) > 10:
            res["unreviewed_candidates"]["items"] = res["unreviewed_candidates"]["items"][:10]
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if isinstance(aw, dict) and len(aw.get("items") or []) > 30:
            aw["items_total"] = aw.get("items_total") or len(aw["items"])
            keep_ids = {it["work_id"] for it in results}
            ranked = sorted(aw["items"], key=lambda it: (it["work_id"] not in keep_ids, len(it.get("dbs") or []) < 2))
            n_keep = max(30, len(keep_ids & {it["work_id"] for it in aw["items"]}), int(len(aw["items"]) * 0.7))
            if n_keep >= len(aw["items"]):
                n_keep = len(aw["items"]) - 1
            kept = {it["work_id"] for it in ranked[:n_keep]}
            aw["items"] = [it for it in aw["items"] if it["work_id"] in kept]
            aw["size_note"] = ("%d of %d database-record works shown (ranked, then multi-database works first; result.json "
                               "shortened for size); n = %s counts every work incl. reference-list-only ones; all_works.json "
                               "has every work" % (len(aw["items"]), aw["items_total"], aw.get("n")))
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        big = None
        for sec_, lim_ in (("screening", 30), ("citation_edge_list", 30), ("forward_citation_list", 25),
                           ("backward_reference_list", 25), ("human_review_items", 15)):
            v_ = res.get(moved.get(sec_, sec_))
            if isinstance(v_, dict) and len(v_.get("items") or []) > lim_:
                big = (v_, max(lim_, int(len(v_["items"]) * 0.7)) if len(v_["items"]) * 0.7 > lim_ else lim_)
                break
        if big:
            v_, lim_ = big
            keep_ids = {it["work_id"] for it in results}
            items_ = sorted(v_["items"], key=lambda it: it.get("work_id") not in keep_ids)
            v_["items_total"] = v_.get("items_total") or len(v_["items"])
            v_["items"] = items_[:lim_]
            v_["size_note"] = "%d of %d items shown (shortened for size); candidates.csv / citation_edges.csv " \
                              "hold all" % (lim_, v_["items_total"])
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        dr = res.get(moved.get("dedup_record", "dedup_record"))
        if isinstance(dr, dict) and (len(dr.get("groups") or []) > 12 or dr.get("kept_apart_for_review")):
            dr["groups_total"] = len(dr.get("groups") or [])
            dr["groups"] = (dr.get("groups") or [])[:12]
            dr.pop("kept_apart_for_review", None)
            sn = res.get(moved.get("status_notes", "status_notes"))
            if isinstance(sn, dict):
                sn["possible_duplicates_for_review"] = (sn.get("possible_duplicates_for_review") or [])[:8]
                sn["version_links_not_merged"] = (sn.get("version_links_not_merged") or [])[:8]
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        er = res.get(moved.get("evidence_record", "evidence_record"))
        if isinstance(er, dict) and any(len(r.get("hits") or []) > 10 for r in er.get("query_rounds") or []):
            for r in er["query_rounds"]:
                r["hits"] = (r.get("hits") or [])[:10]
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if isinstance(res.get("over_cap_candidates"), dict) and len(res["over_cap_candidates"].get("items") or []) > 10:
            res["over_cap_candidates"]["items_total"] = len(res["over_cap_candidates"]["items"])
            res["over_cap_candidates"]["items"] = res["over_cap_candidates"]["items"][:10]
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if isinstance(res[ekey], list) and len(res[ekey]) > 10 and isinstance(aw, dict) and aw.get("items"):
            res[ekey] = res[ekey][:10]
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if any(it.get("field_source") is not None or it.get("score") is not None for it in (res[rkey] if isinstance(res.get(rkey), list) else [])):
            for it in res[rkey]:
                for k in ("field_source", "score", "found_by_queries"):
                    it.pop(k, None)
                it["source_locators"] = it.get("source_locators", [])[:2]
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if isinstance(aw, dict) and aw.get("items") and isinstance(res.get(rkey), list) and \
                any(it.get("authors") for it in res[rkey]):
            for it in res[rkey]:
                for k in ("authors", "venue", "type", "pmid", "versions", "metadata_conflicts", "matched_terms"):
                    it.pop(k, None)
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if isinstance(aw, dict) and aw.get("items") and not aw.get("compacted"):
            for it in aw["items"]:
                it["records"] = it.get("records", [])[:6]
                it.pop("flags", None)
                it["title"] = (it.get("title") or "")[:100]
            aw["compacted"] = True
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        if isinstance(aw, dict) and aw.get("items") and aw.get("compacted") != 2:
            for it in aw["items"]:
                fs = it.pop("field_source", None) or {}
                recs_ = it.get("records") or []
                it["field_source_files"] = sorted(set(
                    (recs_[v] if isinstance(v, int) and v < len(recs_) else str(v)).split("::")[0] for v in fs.values()))
            aw["compacted"] = 2
            txt = json.dumps(res, ensure_ascii=False, indent=1)
            continue
        cg = res.get(moved.get("citation_graph", "citation_graph"))
        if isinstance(cg, dict) and len(cg.get("edges_sample") or []) > 30:
            cg["edges_sample"] = cg["edges_sample"][:30]
        elif isinstance(cg, dict) and cg.get("edges_sample"):
            cg.pop("edges_sample")
        elif isinstance(cg, dict) and any(len(p.get("paths") or {}) > 8 or len(p.get("backward_external") or []) > 10
                                          for p in (cg.get("per_seed") or {}).values()):
            for p in cg["per_seed"].values():
                p["paths"] = dict(list((p.get("paths") or {}).items())[:8])
                for k in ("backward_external", "backward_in_corpus", "forward", "backward_level2_in_corpus", "forward_level2"):
                    if isinstance(p.get(k), list) and len(p[k]) > 10:
                        p[k + "_count"] = len(p[k])
                        p[k] = p[k][:10]
        elif isinstance(res[ekey], list) and len(res[ekey]) > 10:
            res[ekey] = res[ekey][:max(10, len(res[ekey]) // 2)]
        elif _slim_judged(res, moved, rkey):
            pass
        elif isinstance(res[rkey], list) and len(res[rkey]) > max(20, cap or 0):
            res[rkey] = res[rkey][:max(20, int(len(res[rkey]) * 0.75))]
            res["size_note"] = "shortened for size: ranked list cut to %d; candidates.csv has all" % len(res[rkey])
        else:
            break
        txt = json.dumps(res, ensure_ascii=False, indent=1)
    if len(txt.encode()) > cap_bytes:     # nothing left to trim without cutting the ranked list below the case cap
        ra_ = res.get("ranking_audit")
        if isinstance(ra_, dict):
            for k_ in ("demoted_from_lexical_top_k", "promoted_into_top_k"):
                if len(ra_.get(k_) or []) > 4:
                    ra_[k_ + "_total"] = ra_.get(k_ + "_total") or len(ra_[k_])
                    ra_[k_] = [{x: it.get(x) for x in ("work_id", "lexical_rank", "final_rank", "final_label")} for it in ra_[k_]]
        txt = json.dumps(res, ensure_ascii=False, separators=(",", ":"))
    os.makedirs(OUT, exist_ok=True)
    cuts = [RL.row("size_cut", k_, before="%d items" % n_before[k_], after="%d items shown" % n_, by="kit",
                   reason="result.json size cap; full list in candidates.csv / all_works.json / gain_check.json")
            for k_, n_ in _section_sizes(res).items() if n_before.get(k_, 0) > n_]
    if cuts:      # the cut itself is a change event
        put_run_records(cuts)
        txt = json.dumps(res, ensure_ascii=False, indent=1 if txt.startswith("{\n") else None,
                         separators=None if txt.startswith("{\n") else (",", ":"))
    with open(os.path.join(OUT, "result.json.tmp"), "w", encoding="utf-8") as f:
        f.write(txt)
    os.replace(os.path.join(OUT, "result.json.tmp"), os.path.join(OUT, "result.json"))
    L.dump_json(os.path.join(OUT, "all_works.json"), {
        "case_id": s["case_id"], "note": "every deduplicated work with all record locators, per-field source "
                                         "locators, merge evidence and conflicts (complete; result.json may show a subset)",
        "field_precedence": " > ".join(L.DB_PRIORITY),
        "works": [{"work_id": w["id"], "title": w.get("title"), "authors": (w.get("authors") or [])[:12],
                   "year": w.get("year"), "date": w.get("date"), "venue": w.get("venue"), "type": w.get("type"),
                   "doi": w.get("doi"), "ids": {k: w[k] for k in ("pmid", "pmcid", "arxiv", "openalex", "s2") if w.get(k)},
                   "volume": w.get("volume"), "issue": w.get("issue"), "pages": w.get("pages"),
                   "dbs": w["dbs"], "records": w["records"], "merge_evidence": w.get("merge_evidence") or [],
                   "field_source (raw locator per field)": w.get("field_source") or {}, "conflicts": w.get("conflicts") or [],
                   "versions": w.get("versions") or [], "flags": w.get("flags") or [],
                   "missing": w.get("missing") or [],
                   "label": lab(w["id"])} for w in s["works"]]})
    if graph:
        _write_graph_files(graph, W, results)
    _write_csv(results, excluded, W, extra=extra, unreviewed=unreviewed)
    _write_report(res, W, rkey, ekey)
    if not quiet:
        o = Out()
        o("WROTE %s/result.json (%d KB): status=%s, %d results, %d excluded; contract keys mapped: %s" % (
            OUT, len(txt.encode()) // 1024, status, len(res[rkey]), len(res[ekey]),
            json.dumps(filled, ensure_ascii=False)))
        uinc = [u["work_id"] for u in unreviewed if u.get("kit_label") == "include"]
        if uinc:
            o("NOTE: %d kit-rule 'include' works were not judged and are outside the ranked list: %s. If time allows, "
              "add a decision for each relevant one and re-run finalize." % (len(uinc), " ".join(uinc[:15])))
        for p in problems[:12]:
            o("CHECK:", p)
        why_p = (" (status=%s reflects an input limitation: %s; it is not unfinished work)" % (status, status_basis.split("coverage limited by: ")[-1][:120])
                 if "limited by" in status_basis else "")
        if problems:
            o("FIX the CHECK items above in the decision files (one edit), re-run finalize once, then stop.")
        else:
            o("DONE: all checks passed; result.json, candidates.csv and report.md are final%s. STOP NOW: reply with a "
              "3-line summary. Do not open or re-check result.json, do not re-rank or re-finalize." % why_p)
        o.flush()


def _slim_judged(res, moved, rkey):
    """size step before the ranked list is ever shortened: screening rows of ranked works drop the fields the
    ranked list already carries; the ranking audit keeps 8 rows per list; ranked items drop long reasons' copies"""
    done = False
    scr = res.get(moved.get("screening", "screening"))
    ranked = {it.get("work_id") for it in res.get(rkey) or [] if isinstance(it, dict)}
    if isinstance(scr, dict) and any(it.get("work_id") in ranked and ("evidence" in it or "checks" in it)
                                     for it in scr.get("items") or []):
        for it in scr["items"]:
            if it.get("work_id") in ranked:
                for k in ("evidence", "checks", "judgment_score", "derived_label"):
                    it.pop(k, None)
                it["see"] = "ranked list (checks, evidence)"
        return True
    ra = res.get("ranking_audit")
    if isinstance(ra, dict) and any(len(ra.get(k) or []) > 8 for k in ("demoted_from_lexical_top_k", "promoted_into_top_k")):
        for k in ("demoted_from_lexical_top_k", "promoted_into_top_k"):
            if len(ra.get(k) or []) > 8:
                ra[k + "_total"] = len(ra[k])
                ra[k] = ra[k][:8]
        return True
    if any(isinstance(it, dict) and it.get("source_locators") and len(it["source_locators"]) > 1 for it in res.get(rkey) or []):
        for it in res[rkey]:
            if isinstance(it, dict) and it.get("source_locators"):
                it["source_locators"] = it["source_locators"][:1]
        return True
    return done


CAP_BYTES = 150000     # everything except sources and change_records; every record stays in result.json for cases of up to ~60 works


def _section_sizes(res):
    out = {}
    for k, v in res.items():
        if k in RL.KEYS or k.startswith("kit_"):
            continue
        for kk, vv in ([(None, v)] + (list(v.items()) if isinstance(v, dict) else [])):
            if isinstance(vv, list):
                out[k if kk in (None, "items") else "%s.%s" % (k, kk)] = len(vv)
    for k, v in res.items():      # a section replaced by an "omitted" note counts as 0 items
        if isinstance(v, dict) and "omitted for size" in str(v.get("note", "")) and "items" not in v:
            out[k] = 0
    return out


def _source_rows(s, results):
    """run-record rows of the input files: what each file is, what it says about its query, what came out of it"""
    nw, nr = {}, {}
    ids = {it["work_id"] for it in results}
    for w in s["works"]:
        for f in {re.sub(r"#L\d+$", "", str(x).split("::")[0]) for x in w["records"]}:
            nw[f] = nw.get(f, 0) + 1
            nr[f] = nr.get(f, 0) + (w["id"] in ids)
    infos = {}
    for m in s["responses"]:
        f = re.sub(r"#L\d+$", "", m["file"])
        i = infos.setdefault(f, {})
        db = m.get("db") or ""
        i["role"] = {"edge_table": "citation edge table", "table": "record table"}.get(db) or (
            "state / configuration / other JSON" if db in ("", "generic", "unknown") and not m.get("returned") else
            "other JSON with records" if db in ("", "generic", "unknown") else "saved response (%s)" % db + (", " + str(m["kind"]) if m.get("kind") else ""))
        i.setdefault("query", str(m.get("query") or m.get("wrapper_query") or ""))
        i.setdefault("retrieved", m.get("wrapper_retrieved_at") or m.get("wrapper_fetched_at") or "")
        i["records"] = (i.get("records") or 0) + int(m.get("returned") or 0)
        if str(m.get("total") or "").isdigit():
            i["total_stated"] = int(m["total"])
        err = m.get("error") or m.get("wrapper_error")
        if str(i.get("state") or "").startswith(("failed", "access-limited")):
            continue      # a later good line of the same file never hides a failed one
        i["state"] = ("failed: %s" % str(err)[:80]) if err else "access-limited: " + str(m["access_note"])[:80] \
            if m.get("access_note") else "parsed" + (", empty" if m.get("empty") and "response" in i["role"] else "")
    for d in s["documents"]:
        infos[d["file"]] = {"role": "document", "doi": d.get("doi"), "records": 1,
                            "state": "text extracted" if (d.get("doc") or {}).get("chars") else "no text could be extracted"}
    for x in s["tables"]:
        infos[x["file"]] = {"role": "table (no records)", "rows": x.get("rows"), "state": "parsed"}
    for e in s.get("errors") or []:
        if isinstance(e, dict) and e.get("file"):
            infos.setdefault(re.sub(r"#L\d+$", "", e["file"]), {"role": "other file"})["state"] = \
                "parse error: %s" % str(e.get("error"))[:80]
    for f, i in infos.items():
        i["works"], i["in_results"] = nw.get(f), nr.get(f)
    return RL.register(s.get("input_dir") or INP, infos)


def _kit_uncertainties(s, results, unreviewed, sn, delta=None):
    """open points the kit can count itself (a line only when the count is not zero)"""
    out = []
    n = sum(1 for it in results if it.get("label") == "maybe")
    if n:
        out.append("listed works labelled maybe (need a human check): %d" % n)
    if unreviewed:
        cur = {r["work"] for r in (delta or {}).get("rows") or []}
        old = sum(1 for u in unreviewed if u["work_id"] not in cur) if cur and (delta or {}).get("previous_files") else 0
        out.append("works with a kit-rule label only (not judged one by one): %d%s" % (
            len(unreviewed), "; %d of them only in the previous snapshot" % old if old else ""))
    W = wmap(s)
    n = sum(1 for it in results if not (W.get(it["work_id"]) or {}).get("abstract"))
    if n:
        out.append("listed works without a retained abstract (judged on title / metadata / document text): %d" % n)
    if sn["access_limited"]:
        out.append("access-limited sources: %s" % ", ".join(x["file"] for x in sn["access_limited"][:4]))
    if sn["parse_errors"]:
        out.append("input files or lines that could not be parsed: %d" % len(sn["parse_errors"]))
    if sn["metadata_conflicts"]:
        out.append("works with field conflicts between sources (kept value follows the stated precedence, not verified): "
                   "%d" % sn["metadata_conflicts"])
    n = len({tuple(sorted((str(x.get("a")), str(x.get("b"))))) for x in (s.get("possible_duplicates") or []) +
             (s.get("unmerged_version_links") or [])})
    if n:
        out.append("possible duplicate / version pairs kept apart (see dedup_record): %d" % n)
    return out


def _change_rows(s, W, dmap, rrow, lab, delta, extra, prev_rel, qlog):
    """change records the kit can state from this run: kit merges and resolutions, labels changed by the agent, moves"""
    rows = []
    for wid, d in dmap.items():
        kl = (rrow.get(wid) or {}).get("label")
        over = bool(d.get("override_reason")) and d.get("derived_label") not in (None, lab(wid))
        if kl and kl != lab(wid) and not over:
            rows.append(RL.row("decision_vs_kit", "%s.label" % wid, before="kit rule: " + kl, after="agent: " + lab(wid),
                               reason=d.get("reason"), by="agent"))
        if over:
            rows.append(RL.row("override", "%s.label" % wid, before="criterion checks: %s" % d.get("derived_label"),
                               after=lab(wid), reason=d["override_reason"], by="agent"))
    for w in s["works"]:
        if len(w["records"]) > 1:
            rows.append(RL.row("merge", w["id"], before="%d records (%s)" % (len(w["records"]), ", ".join(w["dbs"])),
                               after="one work", reason="; ".join(w.get("merge_evidence") or []), by="kit rule"))
        for c in w.get("conflicts") or []:
            rows.append(RL.row("conflict_resolution", "%s.%s" % (w["id"], c["field"]),
                               before=" | ".join(str(x) for x in list(dict.fromkeys(str(v) for v in c["values"].values()))[:3]),
                               after="kept: %s" % c.get("kept"), reason=c.get("rule"), by="kit rule"))
    rs_ = (qlog or {}).get("rounds") or []
    if len(rs_) > 1:
        rows.append(RL.row("search_rounds", "local query rounds %s to %s" % (rs_[0].get("round"), rs_[-1].get("round")),
                           before="%s works after the first round" % rs_[0].get("cumulative"),
                           after="%s works after the last round" % rs_[-1].get("cumulative"),
                           reason="new per round: " + ", ".join("%s +%s" % (r.get("round"), r.get("n_new")) for r in rs_), by="agent", n=len(rs_)))
    if prev_rel:
        rows.append(RL.row("moved", "%s: in the result list before this check" % ", ".join(prev_rel[:5]), after="previous_snapshot_only",
                           reason="present only in the previous snapshot", by="kit check", n=len(prev_rel)))
    if extra:
        rows.append(RL.row("moved", "%d works ranked below the case cap" % len(extra), before="results", after="over_cap_candidates",
                           reason="result cap stated in the case", by="kit rule", n=len(extra)))
    if delta and (delta.get("previous_files") or (delta.get("window") or {}).get("start")):
        cnt = _delta_summary(delta, lab if dmap else None)["counts"]      # after the agent's review, as in incremental_tracking
        rows.append(RL.row("state_update", "tracking state", before="window start %s" % ((delta.get("window") or {}).get("start") or "not stated"),
                           after="watermark %s" % (delta.get("new_watermark") or "not moved"),
                           reason="; ".join("%s %d" % kv for kv in sorted(cnt.items())), by="kit rule"))
    return rows


def _case_cap(case):
    """result-count limit stated in case.json (max_results / top_k / k / limit / n_results), searched one level deep"""
    stack = [case]
    for _ in range(3):
        nxt = []
        for d in stack:
            if not isinstance(d, dict):
                continue
            for k, v in d.items():
                if re.search(r"max\w*(result|paper|record|item|work)|(result|paper|record|item|work)s?\w*(max|limit|cap)\b|(limit|cap)\w*(result|paper|record|item|work)|^top_?[nk]$|^n_?(result|paper|record|item)s?$|^k$", str(k), re.I):
                    try:
                        n = int(v)
                        if 3 <= n <= 500:
                            return n
                    except Exception:
                        pass
                if isinstance(v, dict):
                    nxt.append(v)
        stack = nxt
    return 0


def _relation(g, wid):
    for sd, p in (g.get("per_seed") or {}).items():
        if wid == sd:
            return "seed", ""
        for key, name in (("backward", "backward (seed cites it)"), ("forward", "forward (cites the seed)"),
                          ("backward_2", "backward level 2"), ("forward_2", "forward level 2")):
            if wid in (p.get(key) or []):
                hops = (p.get("paths") or {}).get(wid) or []
                return name + " of " + sd, " ; ".join("%s [%s: %s]" % (h["direction"], h["kind"], h["source"]) for h in hops)
        if wid in (p.get("co_citation") or {}):
            return "co-cited with %s (%d citing works)" % (sd, p["co_citation"][wid]), ""
        if wid in (p.get("coupling") or {}):
            return "bibliographic coupling with %s (%d shared references)" % (sd, p["coupling"][wid]), ""
        hops = (p.get("paths") or {}).get(wid)
        if hops:
            return "indirect (%d hops from %s)" % (len(hops), sd), " ; ".join(
                "%s [%s: %s]" % (h["direction"], h["kind"], h["source"]) for h in hops)
    return "", ""


def _auto_reason(r):
    if not r:
        return ""
    parts = []
    if r.get("hits"):
        parts.append("matched " + "; ".join("%s: %s" % (k, ", ".join(v[:3])) for k, v in r["hits"].items()))
    if r.get("missing_required"):
        parts.append("required facet not matched: " + ", ".join(r["missing_required"]))
    if r.get("exclude_hits") or r.get("rule_reasons"):
        parts.append("exclusion: " + ", ".join(r.get("exclude_hits", []) + r.get("rule_reasons", [])))
    return "; ".join(parts)


def _graph_summary(g, W, dec):
    out = {"n_edges": g["n_edges"], "n_nodes": g["n_nodes"], "seeds": g["seeds"], "per_seed": {}}
    for sd, p in g["per_seed"].items():
        out["per_seed"][sd] = {
            "backward_in_corpus": [x for x in p["backward"] if x in W][:40],
            "backward_external": [x for x in p["backward"] if x not in W][:40],
            "forward": p["forward"][:40], "backward_level2_in_corpus": [x for x in p["backward_2"] if x in W][:30],
            "forward_level2": [x for x in p["forward_2"] if x in W][:30],
            "backward_by_source": p.get("backward_by_source"), "backward_note": p.get("backward_note"),
            "co_citation": dict(list(p["co_citation"].items())[:15]), "coupling": dict(list(p["coupling"].items())[:15]),
            "paths": {k: v for k, v in list(p["paths"].items())[:25] if len(v) <= 3}}
    out["edges_sample"] = [{"citing": e["citing"], "cited": e["cited"], "kind": e["kinds"], "source": e["sources"][:1]}
                           for e in g["edges"][:120]]
    return out


def _delta_summary(d, label_of=None):
    import hashlib
    alerts = list(d["alerts"])
    rel_sup = []
    if label_of:
        rel_sup = [w for w in alerts if label_of(w) == "exclude"]
        alerts = [w for w in alerts if w not in rel_sup]
    keys = {r["work"]: r["dedup_key"] for r in d["rows"]}
    digest = hashlib.sha256("\n".join(sorted(keys.get(w, w) for w in alerts)).encode()).hexdigest()[:16]
    cls = {r["work"]: r["class"] for r in d["rows"]}
    counts = {}
    for r in d["rows"]:
        c = "suppressed_by_agent_review" if r["work"] in rel_sup else r["class"]
        counts[c] = counts.get(c, 0) + 1
    return {"window": d["window"], "previous_files": d["previous_files"], "current_files": d["current_files"],
            "counts": counts, "alerts": alerts, "n_alerts": len(alerts),
            "alerts_suppressed_by_agent_review": rel_sup, "alert_digest": digest,
            "accounting": "%d current works = %d alerts + %d suppressed (every row below has one class)" % (
                len(d["rows"]), len(alerts), len(d["rows"]) - len(alerts)),
            "new_watermark": d["new_watermark"], "latest_event_date_seen": d.get("latest_event_date_seen", ""),
            "dedup_key_rule": d["dedup_key_rule"],
            "idempotency": d["idempotency"],
            "rows": [dict({k: r[k] for k in ("work", "class", "dedup_key", "index_date", "index_date_field", "pub_date",
                                             "pub_date_field", "why", "doi")}, source=(r.get("sources") or [""])[0],
                          **({"agent_review": "suppressed (see excluded for the reason)"} if r["work"] in rel_sup else {}))
                     for r in d["rows"]][:120]}


KEYMAP = [
    (r"legacy|baseline_?rank|old_?rank|comparison|对比|旧排序|差异", "input_ranking_comparison"),
    (r"opinion|disagree|adjudicat|annotator|reviewer|screener|分歧|裁定|意见", "screener_opinions"),
    (r"conflict|冲突", "conflict_record"),
    (r"rationale|reason|justif|理由", "screening"),
    (r"evidence_?rec|evidence_?log|依据|证据记录", "evidence_record"),
    (r"standard|criteria|criterion|codebook|guideline|标注标准|纳排|判定标准", "ranking_method"),
    (r"sub_?question|子问题|decompos|拆解|(query|search|retrieval)_plan", "plan"),
    (r"track|watermark|snapshot|subscription|追踪|水位|快照|订阅", "incremental_tracking"),
    (r"suppress|duplicate_alert|抑制", "excluded"),
    (r"^alerts?$|alerts?_(list|items|set|works|papers)|new_alerts?", "results"),
    (r"alert|notification|replay|提醒", "incremental_tracking"),
    (r"^new|_new(_|$)|新增", "results"),
    (r"manual|human|pending|queue|needs_|to_check|复核|待定|人工", "human_review_items"),
    (r"scor|rubric|ranking_(rule|basis|method)|criteri|tie_?break|打分|评分|排序规则|排序依据", "ranking_method"),
    (r"screen|triage|label|judg|筛选|标注|研判", "screening"),
    (r"forward|citing|cited_by|前向|被引", "forward_citation_list"),
    (r"backward|reference|后向|参考文献", "backward_reference_list"),
    (r"edge|边", "citation_edge_list"),
    (r"identity|same_paper|身份|(match|identifier)\w*_(groups|pairs|log|decisions|merges)", "dedup_record"),
    (r"coverage|覆盖", "database_coverage"),
    (r"uncertain|missing|gap|limit|遗漏|不确定|缺失|局限", "uncertainties"),
    (r"status|状态|异常|exception|error", "status_notes"),
    (r"graph|citation|network|引文|引用|path|路径", "citation_graph"),
    (r"delta|increment|alert|watermark|snapshot|增量|提醒|新增|快照|水位", "incremental_tracking"),
    (r"exclu|排除|剔除", "excluded"),
    (r"field_?map|mapping|crosswalk|schema|字段", "field_mapping"),
    (r"coverage|database|source_comparison|覆盖|数据库|多源", "database_coverage"),
    (r"dedup|duplicate|merge_log|merging|去重|合并", "dedup_record"),
    (r"(merged|combined|consolidated|unified|deduplicated)\w*_(record|work|set|entr|table)|(record|work)_set|all_records|记录集", "all_works"),
    (r"result|candidate|retriev|rank|list|paper|literature|record|work|文献|结果|候选|排序|清单|记录集", "results"),
    (r"(evidence|support)\w*_(set|list|papers|corpus|collection)|^support|证据集", "results"),
    (r"evidence|log|quer|trace|provenance|依据|证据|记录|查询|溯源|来源", "evidence_record"),
    (r"summary|answer|conclusion|摘要|总结|结论|回答", "summary"),
    (r"question|scope|问题|范围", "question"),
]


def _map_key(k, res):
    for rx, sec in KEYMAP:
        if re.search(rx, k, re.I) and sec in res:
            return sec
    return ""


def _write_graph_files(g, W, results):
    """citation_edges.csv (every retained edge with its source) + a seed-centred DOT graph rendered when graphviz exists"""
    import subprocess
    keep = {it["work_id"] for it in results} | set(g.get("seeds") or [])
    with open(os.path.join(OUT, "citation_edges.csv"), "w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["citing", "cited", "edge_kind", "source_locator", "citing_title", "cited_title"])
        for e in g["edges"]:
            seeds = set(g.get("seeds") or [])
            if (e["citing"] in W and e["cited"] in W and (e["citing"] in keep or e["cited"] in keep)) or \
                    e["citing"] in seeds or e["cited"] in seeds:
                wr.writerow([e["citing"], e["cited"], "|".join(e["kinds"]), (e["sources"] or [""])[0],
                             (W.get(e["citing"], {}).get("title") or "")[:100], (W.get(e["cited"], {}).get("title") or "")[:100]])
    lines = ["digraph citations {", '  rankdir=LR; node [shape=box, fontsize=9, style=rounded];']
    for n in sorted(keep):
        if n in W:
            lab = L.work_label(W[n])[:60].replace('"', "'")
            seed = n in (g.get("seeds") or [])
            lines.append('  "%s" [label="%s\\n%s"%s];' % (n, n, lab, ", style=\"rounded,filled\", fillcolor=gold" if seed else ""))
    for e in g["edges"]:
        if e["citing"] in keep and e["cited"] in keep:
            lines.append('  "%s" -> "%s";' % (e["citing"], e["cited"]))
    lines.append("}")
    dot = os.path.join(OUT, "citation_graph.dot")
    with open(dot, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    try:
        subprocess.run(["dot", "-Tpng", "-Gdpi=80", dot, "-o", os.path.join(OUT, "citation_graph.png")],
                       capture_output=True, timeout=40)
    except Exception:
        pass


def _write_csv(results, excluded, W, extra=(), unreviewed=()):
    with open(os.path.join(OUT, "candidates.csv"), "w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["rank", "work_id", "label", "tier", "year", "first_author", "title", "venue", "doi", "pmid",
                     "source_dbs", "first_source_locator", "relevance_reason", "evidence"])
        for it in results:
            wr.writerow([it["rank"], it["work_id"], it["label"], it.get("tier", ""), it.get("year") or "",
                         (it.get("authors") or [""])[0], it.get("title") or "", it.get("venue") or "", it.get("doi") or "",
                         it.get("pmid") or "", "|".join(it["source_dbs"]), it["source_locators"][0] if it["source_locators"] else "",
                         it.get("relevance_reason") or "", it.get("evidence") or ""])
        for it in extra:
            w = W[it["work_id"]]
            wr.writerow(["", it["work_id"], "over_cap (%s)" % it.get("label", ""), it.get("tier", ""), w.get("year") or "",
                         (w.get("authors") or [""])[0], w.get("title") or "", w.get("venue") or "", w.get("doi") or "",
                         w.get("pmid") or "", "|".join(w["dbs"]), w["records"][0], it.get("relevance_reason") or "",
                         "ranked below the case's result cap"])
        for it in unreviewed:
            w = W[it["work_id"]]
            wr.writerow(["", it["work_id"], "unreviewed (kit rule: %s)" % it.get("kit_label", ""), "", w.get("year") or "",
                         (w.get("authors") or [""])[0], w.get("title") or "", w.get("venue") or "", w.get("doi") or "",
                         w.get("pmid") or "", "|".join(w["dbs"]), w["records"][0], "not judged by the agent", ""])
        for it in excluded:
            wr.writerow(["", it["work_id"], "exclude", "", W[it["work_id"]].get("year") or "", "", it["title"], "",
                         it.get("doi") or "", "", "", it["source"], it["reason"], ""])


def _write_report(res, W, rkey="results", ekey="excluded"):
    L_ = ["# Literature search report: case %s" % res["case_id"], "",
          "Status: **%s**. Generated by %s (kit %s) from retained, source-bound responses only." % (
              res["status"], SKILL_NAME, L.VERSION), "", "## Question", "", str(res.get("question")), "",
          "## Summary", "", str(res.get("summary")), "", "## Ranked results", "",
          "| # | id | label | year | first author | title | DOI | sources | reason |", "|---|---|---|---|---|---|---|---|---|"]
    for it in [x for x in res[rkey] if isinstance(x, dict) and x.get("ranked") is not False][:60]:
        L_.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            it["rank"], it["work_id"], it["label"], it.get("year") or "", (it.get("authors") or [""])[0],
            (it.get("title") or "").replace("|", "/")[:110], it.get("doi") or "-", ",".join(it["source_dbs"]),
            (it.get("relevance_reason") or "").replace("|", "/")[:160]))
    L_ += ["", "## Excluded (%d)" % len(res[ekey]), ""]
    for it in res[ekey][:40]:
        L_.append("- %s %s: %s" % (it["work_id"], (it["title"] or "")[:90], it["reason"][:140]))
    ev = res.get(_k(res, "evidence_record")) or {}
    L_ += ["", "## Evidence record", "", "Method: " + ev["method"], "", "| file | db | query | total | returned | note |",
           "|---|---|---|---|---|---|"]
    for r in ev["responses"]:
        L_.append("| %s | %s | %s | %s | %s | %s |" % (r["file"], r["db"], str(r.get("query") or "")[:60], r.get("total", ""),
                                                      r.get("returned", ""), "EMPTY" if r.get("empty") else str(r.get("error") or "")[:60]))
    if ev.get("query_rounds"):
        L_ += ["", "Local query rounds:", ""]
        for r in ev["query_rounds"]:
            L_.append("- %s %s: %d hits, %d new, cumulative %d. %s" % (r["round"], " AND ".join("(" + " OR ".join(g) + ")" for g in r["groups"]),
                                                                       r["n_hits"], r["n_new"], r["cumulative"], r.get("note", "")))
    if ev.get("stop_condition"):
        L_ += ["", "Stop condition: " + str(ev["stop_condition"])]
    L_ += ["", "## Status and uncertainties", ""] + ["- " + str(u) for u in (res.get(_k(res, "uncertainties")) or [])]
    sn = res.get(_k(res, "status_notes")) or {}
    L_ += ["- empty responses: %s" % (sn["empty_responses"] or "none"), "- failed responses: %s" % (sn["failed_responses"] or "none"),
           "- " + sn["live_access"]]
    with open(os.path.join(OUT, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L_) + "\n")


_MOVED = {}


def _k(res, sec):
    if sec not in res and _MOVED.get(sec) in res:
        return _MOVED[sec]
    v = res.get(sec)
    if isinstance(v, str) and v.startswith("moved to "):
        return v.split("moved to ")[1].split(" ")[0]
    return sec


def cmd_finalize(a):
    _finalize(auto=False)


# ----------------------------------------------------------------------------------------------- main
def main():
    global WORK, OUT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("prepare")
    p.add_argument("--input", default=INP)
    p.add_argument("--work", default=WORK)
    p.add_argument("--out", default=OUT)
    p = sp.add_parser("show")
    p.add_argument("ids", nargs="*")
    p.add_argument("--list", action="store_true")
    p.add_argument("--grep")
    p.add_argument("--file")
    p.add_argument("--doc")
    p.add_argument("--find")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=30)
    p = sp.add_parser("search")
    p.add_argument("--all", nargs="+", required=True, help="AND of OR-groups: 'term a|term b' 'term c'")
    p.add_argument("--not", dest="not_", nargs="*")
    p.add_argument("--round")
    p.add_argument("--subq")
    p.add_argument("--note")
    p.add_argument("--fulltext", action="store_true")
    p.add_argument("--limit", type=int, default=25)
    p = sp.add_parser("rank")
    p.add_argument("--criteria", default=os.path.join(WORK, "criteria.json"))
    p.add_argument("--top", type=int, default=40)
    p.add_argument("--fulltext", action="store_true")
    p = sp.add_parser("graph")
    p.add_argument("--seeds", nargs="*")
    p.add_argument("--path")
    p.add_argument("--max-hops", type=int, default=3)
    p = sp.add_parser("delta")
    p.add_argument("--input", default=INP)
    p.add_argument("--previous", nargs="*")
    p.add_argument("--current", nargs="*")
    p.add_argument("--window-start")
    p.add_argument("--window-end")
    p.add_argument("--tz", default="UTC")
    p.add_argument("--limit", type=int, default=40)
    sp.add_parser("finalize")
    sp.add_parser("coverage")
    a = ap.parse_args()
    if a.cmd == "prepare":
        WORK, OUT = a.work, a.out
    {"prepare": cmd_prepare, "show": cmd_show, "search": cmd_search, "rank": cmd_rank, "graph": cmd_graph,
     "delta": cmd_delta, "finalize": cmd_finalize, "coverage": cmd_coverage}[a.cmd](a)


if __name__ == "__main__":
    main()
