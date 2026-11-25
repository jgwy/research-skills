#!/usr/bin/env python3
"""Systematic search -> dedup -> title/abstract screening -> reviewer conflicts -> audit (stdlib only).

  screen.py dedup                       cluster duplicate records (DOI, title+year, preprint<->version of record),
                                        write /app/work/unique.json + dedup_log, parse reviewer-opinion fixtures,
                                        draft /app/work/protocol.json (criteria table + reason codes to fill in)
  screen.py sheet [--from 0 --n 8]      print the unique records to screen (id, year, type, title, abstract)
  screen.py check                       validate decisions, compute flow counts, conflicts, kappa; write all outputs
                                        and /app/output/result.json (run after every batch of decisions)

Decisions: /app/work/decisions/<batch>.json = {"criteria_version": "v1", "decisions": [ {"sid": "S001",
  "decision": "include|exclude|uncertain", "reason_code": "EX-POP", "criteria": ["E1"], "snippet": "verbatim
  words from the title or abstract", "field": "title|abstract", "note": "..."} ]}
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srclib as S  # noqa: E402

REASON_CODES = {
    "INC": "all inclusion criteria met on title/abstract (goes to full-text review)",
    "EX-POP": "population / sample / organism / material outside the criteria",
    "EX-INT": "intervention / exposure / method not the one under review",
    "EX-COMP": "no eligible comparator",
    "EX-OUT": "no eligible outcome / measure reported",
    "EX-DES": "study design not eligible under the protocol",
    "EX-PUB": "publication type not eligible under the protocol",
    "EX-LANG": "language outside the protocol",
    "EX-DATE": "publication date outside the protocol window",
    "EX-RETR": "retracted / withdrawn record",
    "EX-DUP": "duplicate of another record (should normally be removed at dedup)",
    "EX-TOPIC": "off-topic: does not address the research question at all",
    "UNC-NOABS": "no abstract: title alone cannot decide -> full-text check by a human",
    "UNC-PARTIAL": "population / intervention partially overlaps the criteria -> human decision",
    "UNC-AMBIG": "criteria wording ambiguous for this record -> protocol clarification needed",
}
DEC = {"include": "include", "included": "include", "inc": "include", "yes": "include", "纳入": "include", "maybe": "uncertain",
       "exclude": "exclude", "excluded": "exclude", "exc": "exclude", "no": "exclude", "排除": "exclude",
       "uncertain": "uncertain", "unsure": "uncertain", "unclear": "uncertain", "待定": "uncertain", "不确定": "uncertain"}
UNIQUE = os.path.join(S.WORK, "unique.json")
PROTO = os.path.join(S.WORK, "protocol.json")
REVIEWERS = os.path.join(S.WORK, "reviewers.json")


def norm_dec(v):
    return DEC.get(str(v or "").strip().lower())


def is_preprint(r):
    return "preprint" in r.get("flags", []) or bool(re.search(r"rxiv|preprint|posted.content|research square|ssrn",
                                                             (r.get("venue", "") + " " + r.get("type", "") + " " + r.get("doi", "")).lower()))


def same_work(a, b):
    """-> (merge?, rule)"""
    lvl, sim, why = S.match_records(a, b)
    if lvl == "exact_id":
        return True, why
    if lvl == "conflict":
        return False, "DOI equal but titles differ: NOT merged (identifier conflict, check)"
    if lvl == "title_year" and not (a.get("doi") and b.get("doi") and a["doi"] != b["doi"]):
        return True, why
    if lvl in ("title_year", "probable"):
        if (is_preprint(a) != is_preprint(b)) and sim >= 0.85:
            return True, f"preprint <-> version of record ({why})"
        fa = S.family(a["authors"][0]) if a.get("authors") else ""
        fb = S.family(b["authors"][0]) if b.get("authors") else ""
        if sim >= 0.97 and (not fa or not fb or fa == fb) and not (a.get("doi") and b.get("doi") and a["doi"] != b["doi"]):
            return True, why
        return False, f"similar but kept separate: {why}"
    if sim >= 0.85:
        fa = S.family(a["authors"][0]) if a.get("authors") else "?"
        fb = S.family(b["authors"][0]) if b.get("authors") else "?"
        return False, f"similar title kept separate (sim {sim}; years {a.get('year')}/{b.get('year')}; first authors {fa}/{fb}; DOIs {a.get('doi') or '-'}/{b.get('doi') or '-'})"
    return False, ""


def find_reviewer_files():
    out = []
    for path, size in S.list_input():
        f = S.rel(path).lower()
        if not re.search(r"\.(json|csv|tsv|txt)$", f) or os.path.basename(f) in ("case.json",):
            continue
        rows = []
        if f.endswith(".json"):
            o = S.load_json(path)
            def walk(x):
                if isinstance(x, dict):
                    keys = {k.lower() for k in x}
                    if keys & {"decision", "label", "vote", "judgement", "judgment", "screening_decision", "verdict", "决定", "判定"}:
                        rows.append(x); return
                    for v in x.values():
                        walk(v)
                elif isinstance(x, list):
                    for v in x:
                        walk(v)
            walk(o)
        elif f.endswith(".csv") or f.endswith(".tsv"):
            txt = S.read_text(path)
            try:
                rd = list(csv.DictReader(txt.splitlines(), delimiter="\t" if f.endswith(".tsv") else ","))
            except Exception:
                rd = []
            if rd and {k.lower() for k in rd[0] if k} & {"decision", "label", "vote", "judgement", "screening_decision"}:
                rows = rd
        if rows:
            out.append((S.rel(path), rows))
    return out


def reviewer_of(row, fname, default_idx):
    for k in row:
        if str(k).lower() in ("reviewer", "annotator", "rater", "screener", "assessor", "reviewer_id", "标注者", "评审人"):
            return str(row[k])
    m = re.search(r"(reviewer|annotator|rater|screener)[_\- ]?([a-z0-9]+)", fname.lower())
    return m.group(0) if m else f"reviewer_{default_idx}"


def map_row(row, uniq):
    g = {str(k).lower(): v for k, v in row.items()}
    doi = S.norm_doi(g.get("doi"))
    rid = str(g.get("record_id") or g.get("id") or g.get("rec_id") or g.get("uid") or g.get("pmid") or "")
    title = g.get("title") or ""
    for u in uniq:
        if doi and doi in u["dois"]:
            return u["sid"], "doi"
        if rid and (rid in u["native_ids"] or rid == u["sid"]):
            return u["sid"], "record id"
    if title:
        best = max(uniq, key=lambda u: S.title_sim(title, u["title"]), default=None)
        if best and S.title_sim(title, best["title"]) >= 0.85:
            return best["sid"], "title"
    return None, "unmapped"


def load_bib_records():
    """bibliographic records only: drops reference-list entries and rows that come from reviewer-opinion files."""
    rfiles = {f for f, _ in find_reviewer_files()}
    return [r for r in (S.load_json(os.path.join(S.WORK, "records.json"), []) or [])
            if r.get("source_db") != "crossref-reference" and r.get("source_file") not in rfiles]


def cmd_dedup():
    recs = load_bib_records()
    clusters = []
    log = []
    for r in recs:
        placed = False
        for c in clusters:
            ok, why = False, ""
            for m in c["members"]:
                ok, w = same_work(r, m)
                if ok or (w and not why):
                    why = w
                if ok:
                    break
            if ok:
                c["members"].append(r)
                log.append({"record": r["rec_id"], "merged_into": c["members"][0]["rec_id"], "rule": why})
                placed = True
                break
            if why.startswith("similar") or why.startswith("DOI equal"):
                c.setdefault("near", []).append({"record": r["rec_id"], "why": why})
        if not placed:
            clusters.append({"members": [r]})
    uniq = []
    for i, c in enumerate(clusters):
        ms = c["members"]
        primary = sorted(ms, key=lambda x: (is_preprint(x), not x.get("doi"), -len(x.get("abstract", "")), x["rec_id"]))[0]
        abstract = max((m.get("abstract", "") for m in ms), key=len)
        u = {"sid": f"S{i + 1:03d}", "primary_record": primary["rec_id"], "title": primary.get("title", ""),
             "abstract": abstract, "year": primary.get("year"), "doi": primary.get("doi"), "type": primary.get("type", ""),
             "language": primary.get("language") or primary.get("lang_guess", ""), "venue": primary.get("venue", ""),
             "authors": primary.get("authors", [])[:4], "records": [m["rec_id"] for m in ms],
             "sources": sorted({m.get("source_file", "") for m in ms}), "dois": sorted({m.get("doi") for m in ms if m.get("doi")}),
             "native_ids": sorted({str(m.get(k)) for m in ms for k in ("native_id", "pmid", "epmc_id") if m.get(k)}),
             "versions": [{"rec": m["rec_id"], "doi": m.get("doi"), "preprint": is_preprint(m)} for m in ms] if any(is_preprint(m) for m in ms) else [],
             "flags": sorted({f for m in ms for f in m.get("flags", []) if f not in ("no_abstract", "no_doi")}
                             | ({"no_abstract"} if not abstract else set()) | ({"no_doi"} if not any(m.get("doi") for m in ms) else set())),
             "near_duplicates": c.get("near", [])}
        uniq.append(u)
    S.save_json(UNIQUE, uniq)
    S.save_json(os.path.join(S.WORK, "dedup_log.json"), log)
    # reviewer fixtures
    revs = []
    for i, (fname, rows) in enumerate(find_reviewer_files()):
        for row in rows:
            g = {str(k).lower(): v for k, v in row.items()}
            dec = norm_dec(g.get("decision") or g.get("label") or g.get("vote") or g.get("judgement") or g.get("judgment")
                           or g.get("screening_decision") or g.get("verdict") or g.get("决定") or g.get("判定"))
            sid, how = map_row(row, uniq)
            revs.append({"file": fname, "reviewer": reviewer_of(row, fname, i + 1), "sid": sid, "mapped_by": how, "decision": dec,
                         "reason": str(g.get("reason") or g.get("reason_code") or g.get("note") or g.get("comment") or g.get("理由") or "")[:300],
                         "criteria_version": str(g.get("criteria_version") or g.get("version") or ""), "raw": {k: str(v)[:120] for k, v in list(row.items())[:8]}})
    S.save_json(REVIEWERS, revs)
    if not os.path.exists(PROTO):
        case = S.case_json()
        S.save_json(PROTO, {"research_question": S.norm_ws(case.get("research_question") or case.get("question") or ""),
                            "criteria_version": "v1", "criteria_source": "", "criteria": [
                                {"id": "I1", "type": "include", "text": "", "test": "decidable check on title/abstract"},
                                {"id": "E1", "type": "exclude", "text": "", "test": ""}],
                            "criteria_history": [], "search_protocol": [
                                {"database": "", "query": "", "fields": "", "date_range": "", "language": "", "search_date": "", "file": "", "maps_to_criteria": []}],
                            "reason_codes": REASON_CODES, "human_confirmation_rules": [
                                "every include and every uncertain goes to full-text / human confirmation",
                                "an arbitration that overrides a reviewer is a recommendation until a human signs it",
                                "records with no abstract, encoding damage or criteria-version changes are flagged for human check"]})
        S.RL.observe(S.WORK, "screen dedup", [PROTO], drafted_by_kit=True)
    srcs = {}
    for r in recs:
        srcs[r.get("source_file")] = srcs.get(r.get("source_file"), 0) + 1
    print(f"[dedup] records={len(recs)} from {len(srcs)} files -> unique={len(uniq)} (merged {len(log)})")
    for f, n in srcs.items():
        print(f"  {f}: {n}")
    for l in log[:25]:
        print(f"  merge {l['record']} -> {l['merged_into']}: {l['rule'][:120]}")
    near = [(u['sid'], n) for u in uniq for n in u["near_duplicates"]]
    for sid, n in near[:10]:
        print(f"  NOT merged (check): {n['record']} vs {sid}: {n['why'][:120]}")
    if revs:
        rv = sorted({r['reviewer'] for r in revs})
        print(f"[reviewers] {len(revs)} opinions from {rv}; unmapped={sum(1 for r in revs if not r['sid'])}")
    print("Next: fill /app/work/protocol.json (criteria with decidable tests, search protocol), then `screen.py sheet`.")


def cmd_sheet(a):
    uniq = S.load_json(UNIQUE, []) or []
    for u in uniq[a.frm:a.frm + a.n]:
        print(f"== {u['sid']} ({','.join(u['records'])}) y={u['year']} type={u['type']} lang={u['language']} flags={','.join(u['flags'])}")
        print(f"TI: {u['title']}")
        ab = u["abstract"]
        print(f"AB: {ab[:1100]}{'...' if len(ab) > 1100 else ''}" if ab else "AB: (none)")
    print(f"-- {min(len(uniq), a.frm + a.n)}/{len(uniq)}; next --from {a.frm + a.n}")


def kappa(pairs):
    cats = sorted({x for p in pairs for x in p})
    n = len(pairs)
    if n == 0 or len(cats) < 1:
        return None
    po = sum(1 for a, b in pairs if a == b) / n
    pe = sum((sum(1 for a, _ in pairs if a == c) / n) * (sum(1 for _, b in pairs if b == c) / n) for c in cats)
    return round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0


def cmd_check():
    S.RL.observe(S.WORK, "screen check", [PROTO] + sorted(glob.glob(os.path.join(S.WORK, "decisions", "*.json")))
                 + [os.path.join(S.WORK, "notes.json")])
    uniq = S.load_json(UNIQUE, []) or []
    redecided = []
    proto = S.load_json(PROTO, {}) or {}
    revs = S.load_json(REVIEWERS, []) or []
    dlog = S.load_json(os.path.join(S.WORK, "dedup_log.json"), []) or []
    recs = load_bib_records()
    usid = {u["sid"]: u for u in uniq}
    decisions, errors, warns = {}, [], []
    crit_ids = {c.get("id") for c in proto.get("criteria", [])}
    cur_ver = proto.get("criteria_version", "v1")
    for fn in sorted(glob.glob(os.path.join(S.WORK, "decisions", "*.json"))):
        d = S.load_json(fn)
        if not d:
            errors.append(f"{os.path.basename(fn)}: not valid JSON"); continue
        ver = d.get("criteria_version", cur_ver)
        for x in d.get("decisions", []):
            sid = x.get("sid")
            if sid not in usid:
                errors.append(f"{sid}: unknown sid in {os.path.basename(fn)}"); continue
            x = dict(x); x["criteria_version"] = x.get("criteria_version", ver); x["batch"] = os.path.basename(fn)
            x["decision"] = norm_dec(x.get("decision")) or x.get("decision")
            if sid in decisions and decisions[sid].get("decision") != x["decision"]:
                redecided.append((sid, decisions[sid], x))
            decisions[sid] = x
    rows = []
    for u in uniq:
        x = decisions.get(u["sid"])
        if not x:
            rows.append({"sid": u["sid"], "decision": "not_screened"}); continue
        issues = []
        if x["decision"] not in ("include", "exclude", "uncertain"):
            issues.append(f"decision '{x['decision']}' not in include/exclude/uncertain")
        rc = str(x.get("reason_code", ""))
        if rc.split(":")[0] not in REASON_CODES and rc not in REASON_CODES:
            issues.append(f"reason_code '{rc}' not in dictionary")
        if x["decision"] == "include" and not rc.startswith("INC"):
            issues.append("include must use INC")
        if x["decision"] == "exclude" and not rc.startswith("EX"):
            issues.append("exclude must use an EX-* code")
        bad_crit = [c for c in x.get("criteria", []) if c not in crit_ids]
        if bad_crit and crit_ids and crit_ids != {"I1", "E1"}:
            issues.append(f"criteria {bad_crit} not in protocol")
        snip = S.norm_ws(x.get("snippet", ""))
        hay = S.norm_ws(u["title"] + " || " + u["abstract"]).lower()
        loc = None
        if snip:
            parts = [p.strip() for p in snip.split("...") if p.strip()]
            if all(p.lower() in hay for p in parts):
                loc = "title" if all(p.lower() in u["title"].lower() for p in parts) else "abstract"
            else:
                issues.append("snippet not verbatim in title/abstract")
        elif x["decision"] != "uncertain" or rc != "UNC-NOABS":
            issues.append("missing snippet")
        if x.get("criteria_version") != cur_ver:
            warns.append(f"{u['sid']}: decided under criteria {x.get('criteria_version')} but protocol is {cur_ver}: re-screen (drift)")
        if x["decision"] == "exclude" and not u["abstract"] and rc not in ("EX-PUB", "EX-LANG", "EX-DATE", "EX-RETR", "EX-DUP", "EX-TOPIC"):
            warns.append(f"{u['sid']}: excluded on title only with {rc}: mark for human check or use UNC-NOABS")
        if "is_retraction_notice" in u["flags"] or "retraction_mentioned" in u["flags"]:
            if rc != "EX-RETR":
                warns.append(f"{u['sid']}: retraction signal but reason {rc}")
        for i in issues:
            errors.append(f"{u['sid']}: {i}")
        human = x["decision"] in ("include", "uncertain") or not u["abstract"] or bool(issues)
        rows.append({"sid": u["sid"], "decision": x["decision"], "reason_code": rc, "reason_text": REASON_CODES.get(rc.split(":")[0], ""),
                     "criteria": x.get("criteria", []), "snippet": x.get("snippet", ""), "snippet_location": loc, "criteria_version": x.get("criteria_version"),
                     "note": x.get("note", ""), "needs_human_confirmation": human, "valid": not issues})
    # reviewers
    by_sid = {}
    for r in revs:
        if r["sid"]:
            by_sid.setdefault(r["sid"], []).append(r)
    reviewers = sorted({r["reviewer"] for r in revs})
    conflicts, pairs = [], []
    if len(reviewers) >= 2:
        ra, rb = reviewers[0], reviewers[1]
        for sid, lst in sorted(by_sid.items()):
            da = next((r for r in lst if r["reviewer"] == ra), None)
            db = next((r for r in lst if r["reviewer"] == rb), None)
            if not da or not db:
                continue
            pairs.append((da["decision"], db["decision"]))
            ta, tb = set(S.fold(da["reason"]).split()), set(S.fold(db["reason"]).split())
            reason_clash = bool(ta and tb and not (ta & tb) and da["decision"] == "exclude")
            if da["decision"] != db["decision"] or reason_clash:
                if da["decision"] != db["decision"]:
                    typ = "include_vs_exclude" if {da["decision"], db["decision"]} == {"include", "exclude"} else "decided_vs_uncertain"
                else:
                    typ = "same_decision_different_reason"
                if da.get("criteria_version") and db.get("criteria_version") and da["criteria_version"] != db["criteria_version"]:
                    typ += "+criteria_version_mismatch"
                ag = decisions.get(sid, {})
                arb = ag.get("decision")
                conflicts.append({"sid": sid, "type": typ, ra: f"{da['decision']} ({da['reason'][:120]})", rb: f"{db['decision']} ({db['reason'][:120]})",
                                  "criteria_versions": f"{da.get('criteria_version') or '?'}/{db.get('criteria_version') or '?'}",
                                  "arbitration": arb or "PENDING", "arbitration_basis": (f"{ag.get('reason_code', '')}: \"{ag.get('snippet', '')[:160]}\" "
                                                                                       f"{ag.get('arbitration_note', '')}") if ag else "",
                                  "arbitrator": "skill agent (recommendation; human sign-off required)",
                                  "status": "resolved_pending_human" if arb else "unresolved (deadlock: escalate to third reviewer)"})
    agree = round(sum(1 for a, b in pairs if a == b) / len(pairs), 3) if pairs else None
    # agent vs reviewers
    agent_vs = {}
    for rv in reviewers:
        pp = [(decisions[r["sid"]]["decision"], r["decision"]) for r in revs if r["reviewer"] == rv and r["sid"] in decisions]
        if pp:
            agent_vs[rv] = {"n": len(pp), "agreement": round(sum(1 for a, b in pp if a == b) / len(pp), 3), "kappa": kappa(pp)}
    # flow
    n_ident = len(recs)
    per_src = {}
    for r in recs:
        per_src[r.get("source_file")] = per_src.get(r.get("source_file"), 0) + 1
    scr = [r for r in rows if r["decision"] != "not_screened"]
    exc = [r for r in scr if r["decision"] == "exclude"]
    inc = [r for r in scr if r["decision"] == "include"]
    unc = [r for r in scr if r["decision"] == "uncertain"]
    by_reason = {}
    for r in exc:
        by_reason[r["reason_code"]] = by_reason.get(r["reason_code"], 0) + 1
    flow = {"identified_by_source": per_src, "identified_total": n_ident, "duplicates_removed": len(dlog),
            "unique_after_dedup": len(uniq), "screened_title_abstract": len(scr), "not_screened": len(uniq) - len(scr),
            "excluded": len(exc), "excluded_by_reason": by_reason, "included_for_full_text": len(inc), "uncertain_to_human": len(unc)}
    closure = {"identified - duplicates == unique": n_ident - len(dlog) == len(uniq),
               "unique == screened + not_screened": len(uniq) == len(scr) + (len(uniq) - len(scr)),
               "screened == excluded + included + uncertain": len(scr) == len(exc) + len(inc) + len(unc),
               "sum(excluded_by_reason) == excluded": sum(by_reason.values()) == len(exc)}
    if not all(closure.values()):
        errors.append("flow counts do not close: " + json.dumps(closure))
    if len(scr) < len(uniq):
        warns.append(f"{len(uniq) - len(scr)} unique records not screened yet")
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def written(*paths):      # when the files a step produced were last written (null when there are none)
        have = [p for p in paths if os.path.exists(p)]
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(max(os.path.getmtime(p) for p in have))) if have else None
    t_dec = sorted(glob.glob(os.path.join(S.WORK, "decisions", "*.json")))
    audit = [
        {"step": "1 import", "input": f"{len(per_src)} files", "output": n_ident, "actor": "ingest.py", "basis": "format-specific parsers (Crossref/EuropePMC/RIS/BibTeX/CSV/JSON)", "time": written(os.path.join(S.WORK, "records.json")), "time_basis": "last write of work/records.json"},
        {"step": "2 deduplicate", "input": n_ident, "output": len(uniq), "actor": "screen.py dedup", "basis": f"{len(dlog)} merges, rules in dedup_log.csv", "time": written(UNIQUE), "time_basis": "last write of work/unique.json"},
        {"step": "3 title/abstract screening", "input": len(uniq), "output": f"{len(inc)} include / {len(exc)} exclude / {len(unc)} uncertain / {len(uniq) - len(scr)} not screened",
         "actor": "skill agent (model), criteria " + str(cur_ver), "basis": "reason code + verbatim snippet per record (screening_labels.csv)", "time": written(*t_dec), "time_basis": "last write of work/decisions/*.json"},
        {"step": "4 reviewer conflicts", "input": f"{len(pairs)} double-screened records", "output": f"{len(conflicts)} conflicts", "actor": "screen.py check + agent arbitration",
         "basis": "conflicts.csv; arbitration is a recommendation pending human sign-off", "time": ts, "time_basis": "counted by this check"},
        {"step": "5 human confirmation queue", "input": len(scr), "output": sum(1 for r in rows if r.get("needs_human_confirmation")), "actor": "researcher (not done in this run)",
         "basis": "includes, uncertain, title-only, invalid rows", "time": ts, "time_basis": "counted by this check"}]
    try:
        gain = gain_check(recs, uniq, dlog, rows, revs, conflicts, decisions, proto, cur_ver)
    except Exception as e:   # the diagnostic never blocks the result
        gain = {"note": f"gain check not computed: {str(e)[:120]}"}
    write(proto, uniq, rows, dlog, revs, conflicts, flow, closure, audit, agree, kappa(pairs) if pairs else None, agent_vs, errors, warns,
          gain=gain, redecided=redecided)


def change_rows(proto, dlog, conflicts, redecided):
    """change records of this run: merges, criteria versions, decisions replaced by a later batch, arbitration"""
    R = S.RL.row
    rows = [R("agent_edit", f"{sid} decision", before=f"{a.get('decision')} ({a.get('reason_code', '')}, {a.get('batch')})",
              after=f"{b.get('decision')} ({b.get('reason_code', '')}, {b.get('batch')})", reason=b.get("note") or f"criteria {b.get('criteria_version')}",
              by="agent") for sid, a, b in redecided]
    for h in proto.get("criteria_history") or []:
        h = h if isinstance(h, dict) else {"change": str(h)}
        rows.append(R("criteria_version", f"criteria {h.get('version', '')}".strip(), after=h.get("status"), reason=h.get("change") or h.get("note")
                      or "; ".join(f"{k}: {v}" for k, v in h.items() if k != "version"), step=h.get("date"), by="protocol (as recorded)"))
    for c in conflicts:
        if c.get("arbitration") not in (None, "", "PENDING"):
            rv = [f"{k} {str(v).split(' ')[0]}" for k, v in c.items() if k not in ("sid", "type", "criteria_versions", "arbitration",
                                                                                   "arbitration_basis", "arbitrator", "status")]
            rows.append(R("arbitration", c["sid"], before=" / ".join(rv), after=c["arbitration"] + " (recommendation, human sign-off open)",
                          reason=c["type"] + (f"; {c['arbitration_basis']}" if c.get("arbitration_basis") else ""), by="agent"))
    rows += [R("merge", f"{l['record']} -> {l['merged_into']}", after="one record", reason=l["rule"], by="kit rule") for l in dlog]
    return rows


def gain_check(recs, uniq, dlog, rows, revs, conflicts, decisions, proto, cur_ver):
    """Counts on the case's own records: exact-DOI dedup and single-reviewer labels replayed on the same data, plus
    criteria-version, missing-abstract and verified-snippet counts. Deterministic; measured on this case only."""
    dois, no_doi = set(), 0
    for r in recs:
        d = str(r.get("doi") or "").strip().lower()
        if d:
            dois.add(d)
        else:
            no_doi += 1
    rules = {}
    for l in dlog:
        k = str(l.get("rule") or "").split(" ")[0].split(":")[0] or "rule"
        rules[k] = rules.get(k, 0) + 1
    near = sum(len(u.get("near_duplicates") or []) for u in uniq)
    out = {"note": "counts on this case's records only: exact-DOI dedup and taking one reviewer's label are replayed on the same "
                   "data; criteria versions, missing abstracts and verified snippets are counted",
           "dedup": {"identified": len(recs), "exact_doi_only_unique": len(dois) + no_doi, "rule_based_unique": len(uniq),
                     "duplicates_missed_by_exact_doi": max(0, len(dois) + no_doi - len(uniq)), "merges_by_rule": rules,
                     "similar_pairs_kept_separate": near,
                     "reading": f"exact-DOI matching alone leaves {len(dois) + no_doi} records; the logged rules leave "
                                f"{len(uniq)}" + (f"; {near} similar-looking pairs were checked and kept apart (a "
                                                  f"title-only merge would have collapsed them)" if near else
                                                  "; no similar-looking pair needed to be kept apart")}}
    reviewers = sorted({r["reviewer"] for r in revs if r.get("sid")})
    if reviewers:
        per = {}
        for rv in reviewers:
            mine = {r["sid"]: r["decision"] for r in revs if r["reviewer"] == rv and r.get("sid")}
            diff = sorted(sid for sid, dcs in mine.items() if sid in decisions and dcs and decisions[sid].get("decision") != dcs)
            per[rv] = {"records": len(mine), "labels_that_differ_from_final": len(diff), "examples": diff[:10]}
        out["single_reviewer_default"] = {
            "per_reviewer": per, "conflicts": len(conflicts),
            "conflicts_arbitrated_with_criterion_and_snippet": sum(1 for c in conflicts if c.get("arbitration") not in (None, "", "PENDING")
                                                                  and re.match(r'\S+: "[^"]', str(c.get("arbitration_basis") or ""))),
            "reading": "records whose final label differs from that reviewer's label; arbitrations are recommendations "
                       "pending human sign-off"}
    old_rev = [r for r in revs if r.get("criteria_version") and str(r["criteria_version"]) != str(cur_ver)]
    old_dec = [x for x in decisions.values() if x.get("criteria_version") and str(x["criteria_version"]) != str(cur_ver)]
    out["criteria_drift"] = {"current_version": cur_ver, "reviewer_opinions_under_older_versions": len(old_rev),
                             "agent_decisions_under_older_versions": len(old_dec),
                             "reading": "opinions and decisions made under another criteria version, as counted here"}
    noabs = [u["sid"] for u in uniq if not u.get("abstract")]
    out["no_abstract"] = {"records": len(noabs), "sent_to_human_or_uncertain": sum(
        1 for r in rows if r["sid"] in set(noabs) and (r.get("decision") == "uncertain" or r.get("needs_human_confirmation"))),
        "ids": noabs[:15]}
    out["snippet_verification"] = {"decisions": sum(1 for r in rows if r.get("decision") != "not_screened"),
                                   "verbatim_snippets": sum(1 for r in rows if r.get("snippet_location")),
                                   "reading": "decisions whose snippet the script found verbatim in the title or abstract"}
    return out


def criteria_matrix(rows, proto):
    """Per record x criterion: met / failed / not assessed, derived from the decision and its criterion ids."""
    crit = [c for c in proto.get("criteria", []) if c.get("id")]
    if not crit:
        return None
    ids = [c["id"] for c in crit]
    typ = {c["id"]: c.get("type", "") for c in crit}
    out = []
    for r in rows:
        if r.get("decision") in (None, "not_screened"):
            continue
        listed = set(r.get("criteria") or [])
        cells = {}
        for cid in ids:
            if r["decision"] == "include":
                cells[cid] = "met" if typ[cid] == "include" else "not triggered"
            elif r["decision"] == "exclude":
                cells[cid] = ("failed" if typ[cid] == "include" else "triggered") if cid in listed else "not assessed"
            else:
                cells[cid] = "unclear" if cid in listed else "not assessed"
        out.append({"sid": r["sid"], "decision": r["decision"], "reason_code": r.get("reason_code"), **cells})
    return {"criteria": ids, "legend": "include criteria: met / failed; exclude criteria: triggered / not triggered; "
                                       "not assessed = screening stopped at the first failing criterion (protocol order); "
                                       "unclear = needs full text", "rows": out}


def write(proto, uniq, rows, dlog, revs, conflicts, flow, closure, audit, agree, kap, agent_vs, errors, warns, gain=None, redecided=()):
    out = S.OUTPUT
    os.makedirs(out, exist_ok=True)
    usid = {u["sid"]: u for u in uniq}
    with open(os.path.join(out, "screening_labels.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sid", "decision", "reason_code", "criteria", "snippet", "snippet_location", "criteria_version", "needs_human_confirmation", "doi", "year", "title", "records", "sources"])
        for r in rows:
            u = usid[r["sid"]]
            w.writerow([r["sid"], r["decision"], r.get("reason_code", ""), ";".join(r.get("criteria", [])), r.get("snippet", ""), r.get("snippet_location", ""),
                        r.get("criteria_version", ""), r.get("needs_human_confirmation", ""), u.get("doi") or "", u.get("year") or "", u["title"], ";".join(u["records"]), ";".join(u["sources"])])
    with open(os.path.join(out, "dedup_log.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["record", "merged_into", "rule"])
        for l in dlog:
            w.writerow([l["record"], l["merged_into"], l["rule"]])
        for u in uniq:
            for n in u["near_duplicates"]:
                w.writerow([n["record"], f"NOT merged with {u['sid']}", n["why"]])
    with open(os.path.join(out, "conflicts.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        keys = ["sid", "type", "arbitration", "arbitration_basis", "arbitrator", "status"]
        extra = sorted({k for c in conflicts for k in c if k not in keys})
        w.writerow(keys + extra)
        for c in conflicts:
            w.writerow([c.get(k, "") for k in keys + extra])
    md = ["# Screening flow (title/abstract stage)\n", "| step | count |", "|-|-|"]
    for k, v in flow.items():
        md.append(f"| {k} | {json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v} |")
    md += ["\nClosure checks: " + json.dumps(closure), f"\nReviewer agreement: {agree} (Cohen kappa {kap}); conflicts: {len(conflicts)}",
           f"\nAgent vs reviewers: {json.dumps(agent_vs)}", "\n## Audit log\n"] + [f"- {json.dumps(a, ensure_ascii=False)}" for a in audit]
    if gain and gain.get("dedup"):
        md += ["\n## Gain check (counts on this case)\n", "- dedup: " + gain["dedup"]["reading"]]
        if gain.get("single_reviewer_default"):
            md.append("- reviewers: " + json.dumps({k: v["labels_that_differ_from_final"] for k, v in gain["single_reviewer_default"]["per_reviewer"].items()})
                      + " labels would differ from the final decisions if one reviewer were taken as final; "
                      + f"{gain['single_reviewer_default']['conflicts']} conflicts, "
                      + f"{gain['single_reviewer_default']['conflicts_arbitrated_with_criterion_and_snippet']} arbitrated with a reason code and a snippet")
        md.append(f"- criteria drift: {gain['criteria_drift']['reviewer_opinions_under_older_versions']} reviewer opinions under older versions")
        md.append(f"- no abstract: {gain['no_abstract']['records']} records, {gain['no_abstract']['sent_to_human_or_uncertain']} sent to human check")
    md += ["\n## Errors\n"] + [f"- {e}" for e in errors] + ["\n## Warnings\n"] + [f"- {w}" for w in warns]
    with open(os.path.join(out, "prisma_flow.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    notes = S.load_json(os.path.join(S.WORK, "notes.json"), {}) or {}
    status = "complete" if not errors and flow["not_screened"] == 0 else ("partial" if flow["not_screened"] or errors else "complete")
    sections = {
        "summary": {"research_question": proto.get("research_question"), "criteria_version": proto.get("criteria_version"), "flow": flow,
                    "reviewer_agreement": agree, "reviewer_kappa": kap, "agent_vs_reviewers": agent_vs, "n_conflicts": len(conflicts)},
        "results": {"screening_labels": [dict(r, title=usid[r["sid"]]["title"], doi=usid[r["sid"]].get("doi"), year=usid[r["sid"]].get("year"),
                                              source_records=usid[r["sid"]]["records"]) for r in rows],
                    "included_for_full_text": [r["sid"] for r in rows if r["decision"] == "include"],
                    "uncertain_to_human": [r["sid"] for r in rows if r["decision"] == "uncertain"],
                    "flow": flow, "flow_closure": closure},
        "evidence": {"search_protocol": proto.get("search_protocol"), "criteria": proto.get("criteria"), "criteria_history": proto.get("criteria_history"),
                     "reason_codes": REASON_CODES, "dedup_log": dlog, "near_duplicates_not_merged": [dict(n, kept_separate_from=u["sid"]) for u in uniq for n in u["near_duplicates"]],
                     "reviewer_opinions": [{k: r[k] for k in ("file", "reviewer", "sid", "mapped_by", "decision", "reason", "criteria_version")} for r in revs],
                     "conflicts_and_arbitration": conflicts, "audit_log": audit,
                     "recompute": "python3 /skills/weekly-skill/scripts/screen.py check (inputs: /app/work/protocol.json, decisions/*.json, /input)"},
        "status": {"status": status, "errors": errors, "warnings": warns, "human_confirmation_required": [r["sid"] for r in rows if r.get("needs_human_confirmation")],
                   "human_confirmation_rules": proto.get("human_confirmation_rules"),
                   "scope_note": "finite supplied snapshot; no live database search, no full-text eligibility, no human review performed by this run"},
        "uncertainties": warns + [f"{c['sid']}: reviewer conflict {c['type']} -> {c['status']}" for c in conflicts]
                         + [f"{u['sid']}: no abstract" for u in uniq if "no_abstract" in u["flags"]],
    }
    if gain:
        sections["gain_check"] = gain
    cm = criteria_matrix(rows, proto)
    if cm:
        sections["criteria_matrix"] = cm
    if notes:
        sections["analyst_notes"] = notes
    nu = {}
    for u in uniq:
        for f_ in u["sources"]:
            nu[f_] = nu.get(f_, 0) + 1
    for r_ in revs:
        nu[r_["file"]] = nu.get(r_["file"], 0)
    nrev = {}
    for r_ in revs:
        nrev[r_["file"]] = nrev.get(r_["file"], 0) + 1
    S.add_run_records(sections, lambda: change_rows(proto, dlog, conflicts, redecided),
                      used={f_: (f"{nrev[f_]} reviewer opinions" if f_ in nrev else f"{n_} unique records") for f_, n_ in nu.items()})
    res, keys = S.write_result(sections, extra=notes.get("contract_overrides"))
    print(f"[check] unique={flow['unique_after_dedup']} screened={flow['screened_title_abstract']} inc={flow['included_for_full_text']} "
          f"exc={flow['excluded']} unc={flow['uncertain_to_human']} conflicts={len(conflicts)} agreement={agree} kappa={kap}")
    print("  closure:", json.dumps(closure))
    for e in errors[:20]:
        print("  ERROR", e[:200])
    for w in warns[:15]:
        print("  WARN", w[:200])
    print(f"[result] {status}; contract keys {keys}; files result.json prisma_flow.md screening_labels.csv dedup_log.csv conflicts.csv")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["dedup", "sheet", "check"])
    ap.add_argument("--from", dest="frm", type=int, default=0)
    ap.add_argument("--n", type=int, default=8)
    a = ap.parse_args()
    if a.cmd == "dedup":
        cmd_dedup()
    elif a.cmd == "sheet":
        cmd_sheet(a)
    else:
        cmd_check()


if __name__ == "__main__":
    main()
