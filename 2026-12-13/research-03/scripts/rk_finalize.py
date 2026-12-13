#!/usr/bin/env python3
"""Final step of the research kit: verify every evidence row, claim and screening decision, then write deliverables.

python3 rk_finalize.py --profile deep|review|sr|trend|novelty [--work /app/work] [--out /app/output] [--draft] [--quiet]

Agent-written inputs under --work (shapes: *.template.json written by rk_prepare.py):
  screening.json   criteria + one decision per record/source (two rounds for profile sr)
  evidence.json    evidence rows {id, source, pid, quote, field, value, answers, direction, strength}
                   (evidence_*.json files are merged in name order)
  synthesis.json   question, summary, claims, conflicts, gaps, uncertainty, exceptions + profile sections
Deterministic checks (defects printed and listed in report.md):
  anchor     the quote is a verbatim (normalised) substring of the cited paragraph; a quote found elsewhere in the
             same source repairs the anchor (logged); a quote found only in another source is an attribution error
  value      numbers in an evidence value occur in the quote's paragraph
  claims     every fact claim cites >= 1 verified evidence row; ids must exist; inferences name their premises
  screening  every record and source has a decision with a criterion; excluded sources are not used as support
  conflicts  opposite directions on one field/answers key with no conflict entry are reported
  absence    a gap's `searched` regex is re-run over every source; hits are listed so the gap can be justified
  profile    sections required by the profile exist (sub-questions, themes + cited draft, search strings + quality,
             trend tables, comparison matrix + innovation verdicts + feasibility premises)
Writes under --out (rk_lean.py): result.json (case_id + every output_contract key + status), report.md, sources.csv,
year_counts.csv; evidence_matrix.csv only when the evidence rows do not fit result.json.
Idempotent: fix the listed items and run again.
"""
import argparse
import csv
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rk_lib as L  # noqa: E402
import rk_lean  # noqa: E402

KIT = "research-evidence-kit 1.1.0"
STRENGTH_WORDS = {"established", "suggestive", "contested", "insufficient"}
LABELS = {"fact", "inference", "uncertain"}


def jload(p, default, errors=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except Exception as e:
        if errors is not None:
            errors.append({"where": Path(p).name, "check": "json", "severity": "error",
                           "problem": f"not valid JSON ({str(e)[:120]}); rewrite the file"})
        return default


def as_list(x, *keys):
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        for k in keys:
            if isinstance(x.get(k), list):
                return x[k]
    return []


def ids_of(x):
    if x is None:
        return []
    if isinstance(x, str):
        return [t for t in re.split(r"[\s,;]+", x) if t]
    if isinstance(x, list):
        out = []
        for v in x:
            out += ids_of(v) if not isinstance(v, dict) else ids_of(v.get("id") or v.get("evidence"))
        return out
    return [str(x)]


def clip(t, n):
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " ..."


class Corpus:
    def __init__(self, work):
        self.meta = jload(Path(work) / "corpus.json", {"docs": [], "records": [], "warnings": []})
        self.docs = [d["doc_id"] for d in self.meta.get("docs", [])]
        self.dmeta = {d["doc_id"]: d for d in self.meta.get("docs", [])}
        self.records = {r["rid"]: r for r in self.meta.get("records", [])}
        self.units = {d: jload(Path(work) / "docs" / f"{d}.units.json", []) for d in self.docs}
        self.norm = {d: [(u["id"], L.norm(u["text"])) for u in us] for d, us in self.units.items()}

    def key(self, d):
        d = str(d or "").strip()
        if d in self.units:
            return d
        for k in self.docs:
            if d.lower() == k.lower():
                return k
        for rid, r in self.records.items():  # a record id used as source id
            if d.lower() == rid.lower():
                return r.get("source") or r.get("abstract_source") or d
        return d

    def unit(self, d, pid):
        for u in self.units.get(d, []):
            if u["id"] == pid or u["id"].lower() == str(pid).lower() or u["id"].split("@")[0] == pid:
                return u
        return None

    @staticmethod
    def parts(quote):
        q = L.norm(quote).strip(" .\"'…")
        return [p.strip() for p in re.split(r"\s*(?:\.\.\.|…)\s*", q) if len(p.strip()) >= 6] or ([q] if q else [])

    def locate(self, d, quote):
        ps = self.parts(quote)
        if not ps or sum(len(p) for p in ps) < 12:
            return None
        for pid, t in self.norm.get(d, []):
            if all(p in t for p in ps):
                return pid
        return None


def check_anchor(C, sid, pid, quote, where, issues, log):
    if sid not in C.units:
        issues.append({"where": where, "check": "anchor", "severity": "error",
                       "problem": f"unknown source '{sid}' (sources: {', '.join(C.docs)[:300]})"})
        return False, pid, ""
    u = C.unit(sid, pid) if pid else None
    if not quote:
        issues.append({"where": where, "check": "anchor", "severity": "error", "problem": "no quote"})
        return False, pid, (u or {}).get("text", "")
    ps = C.parts(quote)
    if u and ps and all(p in L.norm(u["text"]) for p in ps):
        return True, u["id"], u["text"]
    hit = C.locate(sid, quote)
    if hit:
        log.append(f"{where}: anchor {pid} -> {hit} (quote found there)")
        return True, hit, C.unit(sid, hit)["text"]
    for other in C.docs:
        if other != sid and C.locate(other, quote):
            issues.append({"where": where, "check": "attribution", "severity": "error",
                           "problem": f"quote is from {other} {C.locate(other, quote)}, not from {sid}"})
            return False, pid, ""
    issues.append({"where": where, "check": "anchor", "severity": "error",
                   "problem": f"quote not found verbatim in {sid}" + ("" if u else f" (anchor {pid} does not exist)") +
                   ": copy 6-30 consecutive words from the paragraph"})
    return False, pid, (u or {}).get("text", "")


# ---------------------------------------------------------------- contract mapping
def contract_keys(case):
    c = case.get("output_contract")
    if isinstance(c, dict):
        req = c.get("required_fields") or c.get("fields") or c.get("required") or c.get("keys")
        if isinstance(req, list) and all(isinstance(x, (str, dict)) for x in req):
            out = []
            for x in req:
                if isinstance(x, str):
                    out.append((x, ""))
                elif isinstance(x, dict) and (x.get("name") or x.get("field") or x.get("key")):
                    out.append((x.get("name") or x.get("field") or x.get("key"), x.get("description") or x.get("desc") or ""))
            if out:
                return out
        return [(k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)[:200]) for k, v in c.items()]
    if isinstance(c, list):
        out = []
        for x in c:
            if isinstance(x, str):
                out.append((x, ""))
            elif isinstance(x, dict) and (x.get("name") or x.get("field") or x.get("key")):
                out.append((x.get("name") or x.get("field") or x.get("key"), x.get("description") or ""))
        return out
    return []


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=None)
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--render", action="store_true", help="accepted for the last consistency run; deliverables stay text")
    a = ap.parse_args()
    work, out = Path(a.work), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    C = Corpus(work)
    profile = a.profile or C.meta.get("profile") or "deep"
    case = jload(work / "case.json", {})
    issues, log = [], []
    scr = jload(work / "screening.json", {}, issues)
    ev_rows = []
    for p in sorted(work.glob("evidence*.json")):
        if p.name.endswith(".template.json"):
            continue
        ev_rows += [r for r in as_list(jload(p, [], issues), "evidence", "rows") if isinstance(r, dict)]
    syn = jload(work / "synthesis.json", {}, issues)
    if not isinstance(syn, dict):
        syn = {}
    if not isinstance(scr, dict):
        scr = {"decisions": scr if isinstance(scr, list) else []}

    # ---------------- evidence
    ev, seen = {}, set()
    for i, r in enumerate(ev_rows):
        eid = str(r.get("id") or f"E{i + 1}")
        if eid in seen:
            eid = f"{eid}_{i + 1}"
            issues.append({"where": eid, "check": "evidence", "severity": "warn", "problem": "duplicate evidence id renamed"})
        seen.add(eid)
        sid = C.key(r.get("source") or r.get("sid") or r.get("doc"))
        ok, pid, ptxt = check_anchor(C, sid, str(r.get("pid") or r.get("anchor") or r.get("locator") or ""),
                                     r.get("quote") or "", eid, issues, log)
        row = dict(r, id=eid, source=sid, pid=pid, verified=ok)
        if ok and r.get("value"):
            vn = {n.lstrip("-") for n in L.numbers_in(str(r["value"]))}
            pn = {n.lstrip("-") for n in L.numbers_in(ptxt)}
            miss = sorted(n for n in vn - pn if not re.fullmatch(r"(19|20)\d\d", n))
            if miss:
                issues.append({"where": eid, "check": "value", "severity": "warn",
                               "problem": f"number(s) {', '.join(miss[:4])} in value not in paragraph {sid} {pid}"})
        ev[eid] = row
    verified = {k for k, v in ev.items() if v["verified"]}

    def need_ev(where, ids, required=True, label="fact"):
        ids = ids_of(ids)
        bad = [x for x in ids if x not in ev]
        if bad:
            issues.append({"where": where, "check": "claims", "severity": "error",
                           "problem": f"unknown evidence id(s) {', '.join(bad[:5])}"})
        good = [x for x in ids if x in verified]
        if required and label == "fact" and not good:
            issues.append({"where": where, "check": "claims", "severity": "error",
                           "problem": "no verified evidence cited (cite E-ids, or label it inference/uncertain)"})
        return good

    # ---------------- screening
    crit = as_list(scr.get("criteria"), "items")
    crit_ids = {str(c.get("id")) for c in crit if isinstance(c, dict)}
    decisions = [d for d in as_list(scr.get("decisions") or scr.get("records") or scr.get("screening"), "items")
                 if isinstance(d, dict)]
    dec_by = {}
    for d in decisions:
        for k in ids_of(d.get("id") or d.get("record") or d.get("record_id")) + ids_of(d.get("source")):
            dec_by[C.key(k)] = d
            dec_by[k] = d

    def final_decision(d):
        v = str(d.get("final") or d.get("stage2") or d.get("full_text") or d.get("decision") or d.get("stage1") or "").lower()
        return v

    excluded_sources = set()
    included_sources = set()
    for d in decisions:
        if re.search(r"inclu", final_decision(d)) and not re.search(r"exclu", final_decision(d)):
            for s in ids_of(d.get("source")) + ids_of(d.get("id")):
                included_sources.add(C.key(s))
    for d in decisions:
        fd = final_decision(d)
        if re.search(r"exclu|duplicate|not_retriev|reject", fd):
            for s in ids_of(d.get("source")) + ids_of(d.get("id")):
                excluded_sources.add(C.key(s))
        cr = ids_of(d.get("criterion") or d.get("criteria"))
        if crit_ids and cr and not any(c in crit_ids for c in cr):
            issues.append({"where": f"screening {d.get('id')}", "check": "screening", "severity": "warn",
                           "problem": f"criterion {cr} not among criteria ids {sorted(crit_ids)[:8]}"})
        if not (d.get("reason") or d.get("rationale")):
            issues.append({"where": f"screening {d.get('id')}", "check": "screening", "severity": "warn",
                           "problem": "decision without reason"})
    excluded_sources -= included_sources  # a source kept via another record (e.g. journal version) stays included
    if not a.draft:
        miss_r = [r for r in C.records if r not in dec_by]
        miss_s = [s for s in C.docs if s not in dec_by and not any(C.records.get(r, {}).get("source") == s and r in dec_by
                                                                   for r in C.records) and C.dmeta[s]["kind"] != "record_abstract"]
        sev = "error" if profile in ("sr", "review") else "warn"
        if miss_r:
            issues.append({"where": "screening", "check": "screening", "severity": sev,
                           "problem": f"records without a decision: {', '.join(miss_r[:12])}"})
        if miss_s:
            issues.append({"where": "screening", "check": "screening", "severity": sev,
                           "problem": f"sources without a decision: {', '.join(miss_s[:12])}"})
        if not crit:
            issues.append({"where": "screening", "check": "screening", "severity": "warn" if profile != "sr" else "error",
                           "problem": "no criteria list (ids + text) in screening.json"})

    # ---------------- claims
    claims = [c for c in as_list(syn.get("claims") or syn.get("findings"), "items") if isinstance(c, dict)]
    for i, c in enumerate(claims):
        cid = str(c.get("id") or f"C{i + 1}")
        c["id"] = cid
        lab = str(c.get("label") or "fact").lower()
        c["evidence_verified"] = need_ev(cid, c.get("evidence"), label="fact" if lab not in ("inference", "uncertain") else lab)
        if lab == "inference" and not ids_of(c.get("evidence")):
            issues.append({"where": cid, "check": "claims", "severity": "warn",
                           "problem": "inference names no premise evidence ids"})
        used_ex = [x for x in c["evidence_verified"] if ev[x]["source"] in excluded_sources]
        if used_ex and not re.search(r"exclu|context|contrast", str(c.get("note", "")) + str(c.get("text", "")), re.I):
            issues.append({"where": cid, "check": "screening", "severity": "warn",
                           "problem": f"cites evidence from excluded source(s) {sorted({ev[x]['source'] for x in used_ex})}"})
        srcs_c = {ev[x]["source"] for x in c["evidence_verified"]}
        coverage={}
        for source in srcs_c:
            matches=[r for r in C.records.values() if source in (r.get("rid"),r.get("source"),r.get("abstract_source"))
                     or r.get("rid") in C.dmeta.get(source,{}).get("records",[])]
            for rec in matches:
                for cohort in rec.get("cohorts",[]):coverage.setdefault(cohort,set()).add(source)
        shared={k:sorted(v) for k,v in coverage.items() if len(v)>1}
        if shared:
            c["shared_observations"]=shared
            if str(c.get("strength","")).lower()=="established":
                issues.append({"where":cid,"check":"strength","severity":"warn",
                    "problem":"Shared observations across cited sources: "+str(shared)+
                    ". Assess corroboration using independent recruitment, observation windows or a disjoint subset."})
        if str(c.get("strength", "")).lower() == "established" and len(srcs_c) < 2:
            issues.append({"where": cid, "check": "strength", "severity": "warn",
                           "problem": f"'established' rests on one source ({', '.join(srcs_c) or 'none'}): use suggestive, or cite "
                                      "independent consistent sources"})
        if str(c.get("strength", "")).lower() == "established" and any(str(ev[x].get("strength", "")).lower() == "weak"
                                                                     for x in c["evidence_verified"]) and len(srcs_c) < 3:
            issues.append({"where": cid, "check": "strength", "severity": "warn",
                           "problem": "'established' cites weak rows: check single setting, small n, abstract-only"})
        if c.get("strength") and str(c["strength"]).lower() not in STRENGTH_WORDS:
            issues.append({"where": cid, "check": "claims", "severity": "warn",
                           "problem": f"strength '{c['strength']}' not in {sorted(STRENGTH_WORDS)}"})
    if not a.draft and not claims and profile != "novelty":
        issues.append({"where": "synthesis", "check": "claims", "severity": "error", "problem": "no claims"})

    # ---------------- conflicts
    conflicts = [c for c in as_list(syn.get("conflicts"), "items") if isinstance(c, dict)]
    for i, k in enumerate(conflicts):
        kid = str(k.get("id") or f"K{i + 1}")
        k["id"] = kid
        sides = as_list(k.get("sides"), "items")
        allids = ids_of(k.get("evidence"))
        for sd in sides:
            if isinstance(sd, dict):
                allids += ids_of(sd.get("evidence"))
        good = need_ev(kid, allids)
        if len({ev[x]["source"] for x in good}) < 2 and len(good) < 2:
            issues.append({"where": kid, "check": "conflicts", "severity": "warn",
                           "problem": "a conflict needs evidence for both sides"})
        if not (k.get("explanation") or k.get("reason")):
            issues.append({"where": kid, "check": "conflicts", "severity": "warn",
                           "problem": "no explanation (name the differing condition, design or metric, or say unexplained)"})
    dirs = {}
    for e in ev.values():
        dkey = str(e.get("answers") or e.get("field") or "").strip().lower()
        dv = str(e.get("direction") or "").lower()
        if dkey and dv in ("increase", "decrease", "no_effect", "positive", "negative", "null", "supports", "contradicts"):
            dirs.setdefault(dkey, set()).add({"positive": "increase", "negative": "decrease", "null": "no_effect"}.get(dv, dv))
    in_conf = {x for k in conflicts for x in ids_of(k.get("evidence")) + [y for sd in as_list(k.get("sides")) if isinstance(sd, dict) for y in ids_of(sd.get("evidence"))]}
    for dkey, ds in dirs.items():
        if len(ds) > 1:
            eids = [e["id"] for e in ev.values() if str(e.get("answers") or e.get("field") or "").strip().lower() == dkey]
            if not set(eids) & in_conf:
                issues.append({"where": f"evidence key '{dkey}'", "check": "conflicts", "severity": "warn" if not a.draft else "info",
                               "problem": f"directions {sorted(ds)} across {', '.join(eids[:6])} but no conflict entry cites them"})

    # ---------------- gaps + absence searches
    gaps = [g for g in as_list(syn.get("gaps"), "items") if isinstance(g, dict)]
    absence = []
    for i, g in enumerate(gaps):
        gid = str(g.get("id") or f"G{i + 1}")
        g["id"] = gid
        if not (g.get("basis") or g.get("evidence") or g.get("searched")):
            issues.append({"where": gid, "check": "gaps", "severity": "warn",
                           "problem": "gap without basis (which sub-question/field lacks evidence; searched regex)"})
        if g.get("searched"):
            try:
                rx = re.compile(str(g["searched"]), re.I)
            except re.error as e:
                issues.append({"where": gid, "check": "absence", "severity": "warn", "problem": f"bad regex: {e}"})
                continue
            hits = [f"{d}:{u['id']}" for d in C.docs for u in C.units[d] if rx.search(u["text"])]
            g["absence_check"] = {"regex": g["searched"], "sources_searched": len(C.docs), "hits": len(hits), "hit_anchors": hits[:12]}
            absence.append(dict(g["absence_check"], gap=gid))
            if hits and not (g.get("hits_explained") or g.get("note")):
                issues.append({"where": gid, "check": "absence", "severity": "warn",
                               "problem": f"absence search hits {len(hits)} paragraph(s) {', '.join(hits[:5])}: read them "
                                          "(rk_find.py --show) and add `hits_explained` saying why they do not close the gap"})
        need_ev(gid, g.get("evidence"), required=False)

    # ---------------- profile sections
    prof = {}
    P = profile_checks(profile, syn, ev, verified, C, issues, need_ev, a.draft, decisions)
    prof.update(P)

    # ---------------- per-source matrix
    rows = []
    for sid in C.docs:
        dm = C.dmeta[sid]
        d = dec_by.get(sid) or next((dec_by[r] for r in dm.get("records", []) if r in dec_by), None)
        evs = [e for e in ev.values() if e["source"] == sid]
        fields = {}
        for e in evs:
            f = str(e.get("field") or e.get("answers") or "evidence")
            fields.setdefault(f, []).append(f"{clip(e.get('value') or e.get('quote'), 160)} [{e['pid']}]")
        rows.append({"source": sid, "records": dm.get("records", []), "title": dm.get("title"), "year": dm.get("year"),
                     "doi": dm.get("doi"), "parse_status": dm.get("parse_status"),
                     "decision": final_decision(d) if d else "not_screened",
                     "criterion": (d or {}).get("criterion") or (d or {}).get("criteria"),
                     "reason": (d or {}).get("reason") or (d or {}).get("rationale"),
                     "fields": {k: " | ".join(v) for k, v in fields.items()},
                     "evidence_ids": [e["id"] for e in evs]})
    inc = [r for r in rows if re.search(r"inclu", str(r["decision"]))]
    if not a.draft:
        for r in inc:
            if not r["evidence_ids"]:
                issues.append({"where": r["source"], "check": "coverage", "severity": "warn",
                               "problem": "included source has no evidence row"})

    # ---------------- status
    errs = [x for x in issues if x.get("severity") == "error"]
    warns = [x for x in issues if x.get("severity") == "warn"]
    st = str(syn.get("status") or "").lower()
    if a.draft or not syn:
        st, reason = "in_progress", "Draft written by rk_prepare.py before analysis; superseded by the final run."
    else:
        reason = syn.get("status_reason") or ""
        if errs:
            st = "partial"
            reason = (reason + " " if reason else "") + f"Verification left {len(errs)} unresolved error(s); see report.md."
        st = st if st in ("complete", "partial", "cannot_determine", "failed") else "partial"
        if not reason:
            reason = "complete within the supplied sources" if st == "complete" else "see uncertainty"
    n_claims = len(claims)
    linked = sum(1 for c in claims if c.get("evidence_verified"))
    ver = {"kit": KIT, "profile": profile, "evidence_rows": len(ev), "evidence_verified": len(verified),
           "claims": n_claims, "claims_with_verified_evidence": linked,
           "claim_link_rate": round(linked / n_claims, 3) if n_claims else None,
           "sources": len(C.docs), "records": len(C.records), "screened": len(decisions),
           "errors": len(errs), "warnings": len(warns), "anchor_repairs": log, "absence_checks": absence,
           "issues": issues[:80], "checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    # ---------------- sections
    unc = {"conflicts": conflicts, "gaps": gaps,
           "uncertainty": as_list(syn.get("uncertainty"), "items"),
           "exceptions": as_list(syn.get("exceptions"), "items") + exceptions_from_corpus(C, syn),
           "cannot_determine": as_list(syn.get("cannot_determine"), "items"),
           "human_review": syn.get("human_review") or []}
    # ---------------- compact deliverables (rk_lean.py)
    tool_log = jload(work / "tool_log.json", [])
    ctx = {"ev": ev, "prof": prof, "C": C, "syn": syn, "out": out, "claims": claims, "conflicts": conflicts, "gaps": gaps,
           "unc": unc, "rows": rows, "crit": crit, "decisions": decisions, "flow": prisma(C, decisions), "ver": ver,
           "tool_log": tool_log if isinstance(tool_log, list) else [], "contract": contract_keys(case), "ids_of": ids_of,
           "as_list": as_list, "files": list(prof.get("_files", [])), "status": st, "status_reason": reason,
           "summary": syn.get("summary") or "", "case_id": case.get("case_id") or case.get("id") or C.meta.get("case_id")}
    result, omitted, sections = rk_lean.build(ctx)
    (out / "report.md").write_text(rk_lean.report(ctx, result, omitted, sections), encoding="utf-8")
    (work / "verification.json").write_text(json.dumps(ver, ensure_ascii=False, indent=1), encoding="utf-8")
    sanitize_text_outputs(str(out))
    if not a.quiet:
        print(f"{'DRAFT ' if a.draft else ''}status={st} | evidence {len(verified)}/{len(ev)} verified | claims {linked}/{n_claims} "
              f"linked | screened {len(decisions)} | errors {len(errs)} | warnings {len(warns)}")
        sb = (prof.get("trend") or {}).get("date_basis_sensitivity") or {}
        if sb.get("note"):
            print("date basis (computed): " + sb["note"][:400] + " -> year_basis and summary must agree with this")
        for x in (errs + warns)[:30]:
            print(f"{x['severity'].upper()} [{x['check']}] {x['where']}: {x['problem']}"[:300])
        if len(errs) + len(warns) > 30:
            print(f"... {len(errs) + len(warns) - 30} more in /app/work/verification.json")
        for l in log[:6]:
            print("repaired: " + l)
        print("outputs: " + ", ".join(result["artifacts"]))
        el = time.time() - float(C.meta.get("started_epoch") or time.time())
        print(f"elapsed since prepare: {el:.0f} s" + ("  -> TIME IS SHORT: fix only ERRORs (if any), then run rk_finalize once more and stop."
                                                      if el > 540 else ""))
    if not a.draft:
        try:
            p = work / "tool_log.json"
            rows_l = json.loads(p.read_text()) if p.is_file() else []
            rows_l.append({"step": len(rows_l) + 1, "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "tool": "rk_finalize.py", "args": {"profile": profile},
                           "result": f"status={st}; evidence {len(verified)}/{len(ev)} verified; claims {linked}/{n_claims}; "
                                     f"errors {len(errs)}; warnings {len(warns)}"})
            p.write_text(json.dumps(rows_l, ensure_ascii=False, indent=1))
        except Exception:
            pass


_CTRL = None


def sanitize_text_outputs(out_dir):
    """Strip C0 control characters (except tab/newline/CR) and unpaired surrogates from text deliverables."""
    import os as _os
    import re as _re
    global _CTRL
    if _CTRL is None:
        _CTRL = _re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
    for root, _, fs in _os.walk(out_dir):
        for fn in fs:
            if not fn.lower().endswith((".json", ".md", ".csv", ".txt", ".sh", ".html")):
                continue
            p = _os.path.join(root, fn)
            try:
                raw = open(p, "rb").read()
                s = raw.decode("utf-8", "replace")
                s2 = _CTRL.sub("", s).encode("utf-8", "replace").decode("utf-8")
                if fn.lower().endswith(".json"):
                    s2 = _re.sub(r"(?<!\\)\\u00(?:0[0-8bBcCeEfF]|1[0-9a-fA-F]|7[fF])", "", s2)
                if s2.encode("utf-8") != raw:
                    open(p, "w", encoding="utf-8").write(s2)
            except Exception:
                pass


def exceptions_from_corpus(C, syn):
    have = json.dumps(syn.get("exceptions") or [], ensure_ascii=False).lower()
    out = []
    for d in C.meta.get("docs", []):
        if d.get("parse_status") not in ("parsed", "abstract_only") and d["doc_id"].lower() not in have:
            out.append({"kind": "parse_" + str(d.get("parse_status")), "item": d["doc_id"], "detail": f"{d.get('chars')} chars extracted",
                        "action": "recorded by kit; content not inferred", "origin": "kit"})
    for r in C.meta.get("records", []):
        fl = [f for f in r.get("flags", []) if f.startswith(("no_fulltext", "retraction", "year_missing"))]
        if fl and r["rid"].lower() not in have:
            out.append({"kind": fl[0].split("(")[0], "item": r["rid"], "detail": ", ".join(fl),
                        "action": "recorded by kit from the record metadata", "origin": "kit"})
    return out


def prisma(C, decisions):
    recs = C.meta.get("records", [])
    dup_dec = sum(1 for d in decisions if re.search(r"duplicate|version|ec-dup", (str(d.get("stage2") or d.get("final") or
                                                                                d.get("decision") or "") + " " +
                                                                            str(d.get("criterion") or "")).lower()))
    dup = dup_dec if decisions else sum(1 for r in recs if any(f.startswith("duplicate_of") for f in r.get("flags", []))) // 2
    s1 = [str(d.get("stage1") or "").lower() for d in decisions]
    s2 = [str(d.get("stage2") or d.get("final") or d.get("decision") or "").lower() for d in decisions]
    return {"records_identified": len(recs), "sources_with_text": sum(1 for d in C.meta.get("docs", []) if d["kind"] != "record_abstract"),
            "duplicates_or_versions": dup,
            "stage1_include": sum(1 for x in s1 if "inclu" in x), "stage1_exclude": sum(1 for x in s1 if "exclu" in x),
            "final_include": sum(1 for x in s2 if "inclu" in x),
            "final_exclude": sum(1 for x in s2 if re.search(r"exclu|duplicate|not_retriev", x)),
            "final_uncertain": sum(1 for x in s2 if "uncertain" in x or "unclear" in x),
            "note": "counted by rk_finalize.py from screening.json and the record flags"}


def profile_checks(profile, syn, ev, verified, C, issues, need_ev, draft, decisions):
    P = {"_files": []}
    sev = "warn" if draft else "error"

    def need(key, minimum=1):
        v = syn.get(key)
        n = len(v) if isinstance(v, (list, dict)) else (1 if v else 0)
        if n < minimum and not draft:
            issues.append({"where": "synthesis", "check": "profile", "severity": sev,
                           "problem": f"profile {profile}: '{key}' missing or has fewer than {minimum} item(s)"})
        return v
    if profile == "deep":
        sq = [x for x in as_list(need("subquestions", 3), "items") if isinstance(x, dict)]
        ids = {str(x.get("id")) for x in sq}
        for x in sq:
            for dep in ids_of(x.get("depends_on")):
                if dep not in ids:
                    issues.append({"where": str(x.get("id")), "check": "profile", "severity": "warn",
                                   "problem": f"depends_on {dep} is not a sub-question id"})
            if not x.get("search") and not draft:
                issues.append({"where": str(x.get("id")), "check": "profile", "severity": "warn",
                               "problem": "sub-question without a search entry (query, scope, stop rule)"})
            ev_for = [e for e in ev.values() if str(x.get("id")) in ids_of(e.get("answers"))]
            x["evidence_rows"] = [e["id"] for e in ev_for]
            if not ev_for and str(x.get("status", "")).lower() not in ("gap", "unanswered", "cannot_determine") and not draft:
                issues.append({"where": str(x.get("id")), "check": "profile", "severity": "warn",
                               "problem": "no evidence row answers this sub-question (set answers=SQ id) and status is not gap"})
        P["subquestions"] = sq
        P["search_plan"] = [{"subquestion": x.get("id"), "order": x.get("order"), "depends_on": x.get("depends_on"),
                             **(x.get("search") if isinstance(x.get("search"), dict) else {"query": x.get("search")})} for x in sq]
    elif profile == "review":
        th = [x for x in as_list(need("themes", 2), "items") if isinstance(x, dict)]
        for t in th:
            need_ev(str(t.get("id") or t.get("name")), t.get("evidence"), required=False)
        dr = as_list(need("draft", 2), "paragraphs")
        txt, uncited, unknown, refs = [], 0, set(), []
        for p in dr:
            ptxt = p.get("text") or p.get("paragraph") if isinstance(p, dict) else str(p)
            head = p.get("theme") or p.get("heading") if isinstance(p, dict) else None
            for snt in L.sentences(ptxt or ""):
                cites = re.findall(r"\[((?:E[\w.\-]*)(?:\s*[,;]\s*E[\w.\-]*)*)\]", snt)
                ids = [i.strip() for c in cites for i in re.split(r"[,;]", c)]
                for i in ids:
                    if i not in ev:
                        unknown.add(i)
                    elif ev[i]["source"] not in refs:
                        refs.append(ev[i]["source"])
                if not ids and len(snt) > 60 and not re.search(r"\[S[\w\-]+", snt):
                    uncited += 1
            txt.append(((f"### {head}\n\n") if head else "") + (ptxt or ""))
        if unknown:
            issues.append({"where": "draft", "check": "claims", "severity": "error",
                           "problem": f"draft cites unknown evidence ids {sorted(unknown)[:8]}"})
        if uncited and not draft:
            issues.append({"where": "draft", "check": "claims", "severity": "warn",
                           "problem": f"{uncited} substantive draft sentence(s) without an [E..] citation"})

        def cite_fmt(m):
            ids = [i.strip() for i in re.split(r"[,;]", m.group(1))]
            locs = []
            for i in ids:
                x = f"{ev[i]['source']} {ev[i]['pid']}" if i in ev else i
                if x not in locs:
                    locs.append(x)
            return "[" + "; ".join(locs) + "]"
        body = "\n\n".join(re.sub(r"\[((?:E[\w.\-]*)(?:\s*[,;]\s*E[\w.\-]*)*)\]", cite_fmt, t) for t in txt)
        reflist = []
        for sid in refs:
            dm = C.dmeta.get(sid, {})
            reflist.append(f"- {sid}: {dm.get('title') or ''} ({dm.get('year') or 'n.d.'})" + (f", doi:{dm['doi']}" if dm.get("doi") else ""))
        P["themes"] = th
        P["draft_text"] = {"text": body, "references": reflist, "uncited_sentences": uncited}
    elif profile == "sr":
        need("search_strings", 1)
        P["search_plan"] = {"question_structure": syn.get("pico") or syn.get("question_structure"),
                            "search_strings": syn.get("search_strings")}
        q = [x for x in as_list(need("quality", 1), "items") if isinstance(x, dict)]
        for x in q:
            for dmn in as_list(x.get("domains"), "items"):
                if isinstance(dmn, dict):
                    need_ev(f"quality {x.get('source')}/{dmn.get('domain')}", dmn.get("evidence"), required=False)
            if not x.get("overall"):
                issues.append({"where": f"quality {x.get('source')}", "check": "profile", "severity": "warn",
                               "problem": "no overall grade"})
        P["quality"] = q
        two = sum(1 for d in decisions if d.get("stage1") and (d.get("stage2") or d.get("final")))
        if decisions and two < len(decisions) * 0.6 and not draft:
            issues.append({"where": "screening", "check": "profile", "severity": "warn",
                           "problem": "sr profile: give stage1 (title/abstract) and stage2 (full text) for each record"})
    elif profile == "trend":
        P.update(trend_tables(syn, C, issues, draft, decisions))
        st = [x for x in as_list(need("stages", 2), "items") if isinstance(x, dict)]
        for x in st:
            need_ev(str(x.get("id") or x.get("period")), x.get("evidence"), required=False)
            yrs = re.findall(r"(19|20)(\d\d)", str(x.get("period") or ""))
            lo_hi = [int(a + b) for a, b in yrs]
            for rep in as_list(x.get("representative"), "items"):
                sid = C.key(rep.get("source") if isinstance(rep, dict) else rep)
                y = C.dmeta.get(sid, {}).get("year")
                if len(lo_hi) == 2 and y and not (lo_hi[0] <= y <= lo_hi[1]):
                    issues.append({"where": f"stage {x.get('id')}", "check": "profile", "severity": "warn",
                                   "problem": f"representative {sid} ({y}) outside period {x.get('period')}"})
                if isinstance(rep, dict) and not rep.get("reason"):
                    issues.append({"where": f"stage {x.get('id')}", "check": "profile", "severity": "warn",
                                   "problem": f"representative {sid} without selection reason"})
        P["stages"] = st
        P["evolution"] = as_list(syn.get("evolution"), "items")
        P["representative"] = [dict(r, stage=x.get("id")) if isinstance(r, dict) else {"source": r, "stage": x.get("id")}
                               for x in st for r in as_list(x.get("representative"), "items")]
    elif profile == "novelty":
        pb = need("problem", 1)
        P["problem"] = pb
        cmp_ = [x for x in as_list(need("comparison", 2), "items") if isinstance(x, dict)]
        for x in cmp_:
            need_ev(f"comparison {x.get('source')}", x.get("evidence"), required=False)
        P["comparison"] = cmp_
        inn = [x for x in as_list(need("innovations", 1), "items") if isinstance(x, dict)]
        for x in inn:
            iid = str(x.get("id") or x.get("claim", "")[:20])
            v = str(x.get("verdict") or "").lower()
            if v not in ("covered", "partially_covered", "not_covered_in_corpus", "cannot_determine"):
                issues.append({"where": iid, "check": "profile", "severity": "warn",
                               "problem": "verdict must be covered | partially_covered | not_covered_in_corpus | cannot_determine"})
            if not ids_of(x.get("closest")) and not draft:
                issues.append({"where": iid, "check": "profile", "severity": "warn",
                               "problem": "name the closest prior source(s) compared (closest: [SIDs])"})
            need_ev(iid, x.get("evidence"), required=v in ("covered", "partially_covered"))
        P["innovations"] = inn
        fe = [x for x in as_list(need("feasibility", 2), "items") if isinstance(x, dict)]
        for x in fe:
            stt = str(x.get("status") or "").lower()
            if stt not in ("sourced", "case_constraint", "assumption", "unknown"):
                issues.append({"where": f"feasibility '{clip(x.get('premise'), 40)}'", "check": "profile", "severity": "warn",
                               "problem": "status must be sourced | case_constraint | assumption | unknown"})
            if stt == "sourced":
                need_ev(f"feasibility '{clip(x.get('premise'), 40)}'", x.get("evidence"))
        P["feasibility"] = fe
        P["verdict"] = syn.get("verdict")
    return P


def trend_tables(syn, C, issues, draft, decisions=()):
    """Deterministic year x count and year x theme tables. Each record/source counted once (duplicates merged)."""
    out = {"_files": []}
    units = []  # one per study
    recs = C.meta.get("records", [])
    rec_of = {r["rid"]: r for r in recs}

    def base(r):  # source and year a record brings to its study
        src = r.get("source") or r.get("abstract_source") or ""
        return {"id": r["rid"], "source": src, "year": r.get("year") or C.dmeta.get(src, {}).get("year"),
                "year_note": "" if r.get("year") else "record year missing; year from source text"}
    for r in recs:  # records of one study: same source, or linked by a duplicate / version flag (transitively)
        dup = [f.split(":", 1)[1] for f in r.get("flags", []) if f.startswith(("duplicate_of", "possible_version_of"))]
        grp = {r["rid"], r.get("source") or r["rid"]} | {x.strip() for d in dup for x in d.split(",") if x.strip()}
        hits = [u for u in units if grp & set(u["group"])]
        for u in hits:
            grp |= set(u["group"])
            units.remove(u)
        first = hits[0] if hits else None
        if first is None or (r.get("source") and not first["has_text"]):
            first = dict(base(r), has_text=bool(r.get("source")))
        units.append(dict(first, group=sorted(grp)))
    for d in C.meta.get("docs", []):
        if d["kind"] != "record_abstract" and not d.get("records"):
            hit = next((u for u in units if d["doc_id"] in u["group"]), None)
            if hit is None:
                units.append({"id": d["doc_id"], "source": d["doc_id"], "year": d.get("year"), "has_text": True,
                              "group": [d["doc_id"]]})
    ta = [x for x in as_list(syn.get("theme_assignment") or syn.get("themes"), "items") if isinstance(x, dict)]
    theme_of, year_over = {}, {}
    ta.sort(key=lambda x: C.key(x.get("source") or x.get("id")) != str(x.get("source") or x.get("id") or ""))
    for x in ta:  # entries that name the source itself first; an entry for another record of it never sets its year
        raw = str(x.get("source") or x.get("id") or "")
        sid = C.key(raw)
        ths = x.get("themes") or x.get("theme")
        ths = [t for t in (ths if isinstance(ths, list) else [ths]) if t]
        if sid in theme_of:
            if x.get("year") and str(x["year"])[:4] != str(year_over.get(sid) or C.dmeta.get(sid, {}).get("year")):
                issues.append({"where": "theme_assignment " + raw, "check": "trend", "severity": "warn" if not draft else
                               "info", "problem": f"{raw} is another version of {sid}: its year {x['year']} is not used "
                               f"for the counts; keep one theme_assignment entry per study"})
            continue
        theme_of[sid] = ths
        if x.get("year"):
            try:
                year_over[sid] = int(str(x["year"])[:4])
            except ValueError:
                pass
    years = {}
    missing = []
    state = {}  # record / source id -> screening outcome
    for d in decisions:
        fd = str(d.get("stage2") or d.get("final") or d.get("decision") or d.get("stage1") or "").lower()
        v = "keep" if re.search(r"inclu", fd) and not re.search(r"exclu|not[ _]inclu", fd) else \
            "dup" if re.search(r"duplic|version|repeat", fd) else "excl" if re.search(r"exclu|reject", fd) else "keep"
        if v == "excl" and any(re.search(r"dup", x, re.I) for x in ids_of(d.get("criterion") or d.get("criteria"))):
            v = "dup"
        dids = ids_of(d.get("id") or d.get("record") or d.get("record_id")) or [C.key(x) for x in ids_of(d.get("source"))]
        for k in dids:
            state.setdefault(k, []).append(v)
        if not any(k in u["group"] for k in dids for u in units):
            for k in ids_of(d.get("source")):
                state.setdefault(C.key(k), []).append(v)
    excluded_units, dropped, kept = [], [], []
    for u in units:
        got = [v for m in u["group"] for v in state.get(m, [])]
        if got and "keep" not in got:
            (excluded_units if "excl" in got else dropped).append(u["id"])
            if "excl" not in got and u["has_text"] and not draft:
                issues.append({"where": "trend " + u["id"], "check": "trend", "severity": "warn", "problem":
                               "every record of this study is marked duplicate, so it is not counted: keep one if the "
                               "study is in scope"})
            continue
        good = [m for m in u["group"] if "keep" in state.get(m, []) and m in rec_of]
        if len(good) > 1 and not draft:
            issues.append({"where": "trend", "check": "trend", "severity": "warn", "problem": f"{', '.join(good)} are kept "
                           "as separate records but counted as one study (version flags or the same source): mark one "
                           "duplicate in the screening, or say in uncertainty why the count differs"})
        if good and u["id"] not in good:  # the study is represented by a record the screening keeps
            u = dict(u, **base(rec_of[good[0]]))
        kept.append(u)
    units = kept
    for u in units:
        y = year_over.get(u["source"]) or year_over.get(u["id"]) or u["year"]
        u["year_used"] = y
        if not y:
            missing.append(u["id"])
            continue
        years.setdefault(y, []).append(u)
    if missing:
        issues.append({"where": "trend", "check": "trend", "severity": "warn" if not draft else "info",
                       "problem": f"no year for {', '.join(missing)}: excluded from year counts (state this)"})
    rows = []
    allth = sorted({t for v in theme_of.values() for t in v})
    for y in sorted(years):
        us = years[y]
        row = {"year": y, "studies": len(us), "ids": [u["source"] or u["id"] for u in us]}
        for t in allth:
            row[t] = sum(1 for u in us if t in theme_of.get(u["source"], []) or t in theme_of.get(u["id"], []))
        rows.append(row)
    cum, prev = 0, None
    for r in rows:
        cum += r["studies"]
        r["cumulative"] = cum
    if rows:
        span = (rows[0]["year"], rows[-1]["year"])
    else:
        span = None
    with open(Path(C_OUT[0]) / "year_counts.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["year", "studies", "cumulative"] + allth + ["ids"])
        for r in rows:
            w.writerow([r["year"], r["studies"], r["cumulative"]] + [r.get(t, 0) for t in allth] + [" ".join(r["ids"])])
    out["_files"].append("year_counts.csv")
    sens = date_basis_sensitivity(units, rec_of, state, years)
    if sens["rows"]:
        with open(Path(C_OUT[0]) / "year_counts_sensitivity.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["year", "studies_record_year", "studies_online_first", "studies_earliest_version",
                        "records_all_versions"])
            for r in sens["rows"]:
                w.writerow([r["year"], r["record_year"], r["online_first"], r["earliest_version"], r["all_versions"]])
        out["_files"].append("year_counts_sensitivity.csv")
    wins = window_table(syn, units, theme_of, allth)
    if wins:
        with open(Path(C_OUT[0]) / "window_themes.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["window", "studies", "studies_per_year"] + [f"{t} (n)" for t in allth] +
                       [f"{t} (share %)" for t in allth] + ["ids"])
            for r in wins:
                w.writerow([r["window"], r["studies"], r["per_year"]] + [r["themes"][t]["n"] for t in allth] +
                           [r["themes"][t]["share_pct"] for t in allth] + [" ".join(r["ids"])])
        out["_files"].append("window_themes.csv")
    unassigned = [d for d in C.docs if C.dmeta[d]["kind"] != "record_abstract" and d not in theme_of]
    if unassigned and not draft:
        issues.append({"where": "trend", "check": "trend", "severity": "warn",
                       "problem": f"sources without theme_assignment: {', '.join(unassigned[:10])}"})
    n = sum(r["studies"] for r in rows)
    out["trend"] = {"unit_of_count": "one study (duplicate/version records merged)", "year_basis": syn.get("year_basis") or
                    "record year as supplied (Crossref issued / EuropePMC pubYear / case metadata)",
                    "span": span, "studies_with_year": n, "missing_year": missing,
                    "excluded_by_screening": excluded_units, "duplicates_not_counted": dropped, "year_table": rows, "themes": allth,
                    "small_n_warning": (f"only {n} dated studies: counts describe this corpus, not the field; no growth rate "
                                        "or turning point is claimed from them") if n < 30 else None,
                    "theme_assignment": ta, "date_basis_sensitivity": sens, "windows": wins}
    return out


def _yr(v):
    m = re.match(r"\s*((?:19|20)\d\d)", str(v or ""))
    return int(m.group(1)) if m else None


def date_basis_sensitivity(units, rec_of, state, years):
    """Recount the kept studies under three other date bases: online-first date of the counted record, earliest
    available version of the study (preprint or online-first), and every non-excluded record counted separately."""
    alt = {"online_first": {}, "earliest_version": {}, "all_versions": {}}
    shifted = []
    for u in units:
        y = u.get("year_used")
        if not y:
            continue
        recs = [rec_of[m] for m in u["group"] if m in rec_of and "excl" not in state.get(m, [])]
        own = rec_of.get(u["id"]) or {}
        oy = _yr(own.get("online_date")) or y
        cands = [y] + [c for r in recs for c in (_yr(r.get("online_date")), r.get("year")) if c]
        ey = min(cands)
        alt["online_first"][oy] = alt["online_first"].get(oy, 0) + 1
        alt["earliest_version"][ey] = alt["earliest_version"].get(ey, 0) + 1
        vys = [r.get("year") or y for r in recs] or [y]
        for v in vys:
            alt["all_versions"][v] = alt["all_versions"].get(v, 0) + 1
        if oy != y or ey != y or len(vys) > 1:
            shifted.append({"study": u["source"] or u["id"], "record_year": y, "online_first_year": oy,
                            "earliest_version_year": ey, "records": [{"id": r["rid"], "year": r.get("year"),
                            "online_date": r.get("online_date"), "type": r.get("type")} for r in recs]})
    allyears = sorted(set(years) | {k for d in alt.values() for k in d})
    rows = [{"year": yv, "record_year": len(years.get(yv, [])), "online_first": alt["online_first"].get(yv, 0),
             "earliest_version": alt["earliest_version"].get(yv, 0), "all_versions": alt["all_versions"].get(yv, 0)}
            for yv in allyears]
    note = ("No study changes year under another date basis." if not shifted else
            f"{len(shifted)} study(ies) change year or count under another basis: " + "; ".join(
                f"{x['study']} {x['record_year']} -> online {x['online_first_year']}, earliest {x['earliest_version_year']}"
                + (f", {len(x['records'])} records" if len(x['records']) > 1 else "") for x in shifted[:8]))
    return {"bases": {"record_year": "year of the counted (kept) record; versions merged",
                      "online_first": "online-first date of the counted record when supplied, else its record year",
                      "earliest_version": "earliest year of any version of the study (preprint, online-first)",
                      "all_versions": "every non-excluded record counted separately (versions not merged)"},
            "rows": rows, "shifted": shifted, "note": note}


def window_table(syn, units, theme_of, allth):
    """Studies and theme shares per time window: the case/synthesis `windows`, else the stage periods, else 3-year bins."""
    spans = []
    for w in as_list(syn.get("windows"), "items") or [s.get("period") for s in as_list(syn.get("stages"), "items")
                                                          if isinstance(s, dict)]:
        m = re.match(r"\s*((?:19|20)\d\d)\s*[-–to]+\s*((?:19|20)\d\d)", str(w or ""))
        if m and int(m.group(1)) <= int(m.group(2)):
            spans.append((int(m.group(1)), int(m.group(2))))
    ys = sorted(u["year_used"] for u in units if u.get("year_used"))
    if not ys:
        return []
    if not spans:
        a = ys[0]
        while a <= ys[-1]:
            spans.append((a, a + 2))
            a += 3
    spans = sorted(set(spans))
    rows, prev = [], None
    for a, b in spans:
        us = [u for u in units if u.get("year_used") and a <= u["year_used"] <= b]
        th = {}
        for t in allth:
            n = sum(1 for u in us if t in theme_of.get(u["source"], []) or t in theme_of.get(u["id"], []))
            th[t] = {"n": n, "share_pct": round(100.0 * n / len(us), 1) if us else 0.0,
                     "change_vs_previous": (n - prev["themes"][t]["n"]) if prev else None}
        row = {"window": f"{a}-{b}", "studies": len(us), "per_year": round(len(us) / (b - a + 1), 2),
               "themes": th, "ids": [u["source"] or u["id"] for u in us],
               "emerging": [t for t in allth if prev and th[t]["n"] and not prev["themes"][t]["n"]],
               "absent_after_presence": [t for t in allth if prev and prev["themes"][t]["n"] and not th[t]["n"]]}
        rows.append(row)
        prev = row
    return rows


C_OUT = ["/app/output"]


if __name__ == "__main__":
    _a = [x for x in sys.argv]
    if "--out" in _a:
        C_OUT[0] = _a[_a.index("--out") + 1]
    main()
