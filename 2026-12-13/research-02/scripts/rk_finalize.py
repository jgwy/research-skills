#!/usr/bin/env python3
"""Final step of the research kit: verify every evidence row, claim and screening decision, then write deliverables.

python3 rk_finalize.py --profile deep|review|sr|trend|novelty [--work /app/work] [--out /app/output] [--draft] [--quiet]

Agent-written inputs under --work (shapes: *.template.json written by rk_prepare.py):
  screening.json   criteria + one decision per record/source (two rounds for profile sr)
  evidence.json    evidence rows {id, source, pid, quote, field, value, answers, direction, strength}
                   (evidence_*.json files are merged in name order)
  synthesis.json   question, summary, claims, conflicts, gaps, uncertainty, exceptions + profile sections
Deterministic checks (verification.json; defects printed):
  anchor     the quote is a verbatim (normalised) substring of the cited paragraph; a quote found elsewhere in the
             same source repairs the anchor (logged); a quote found only in another source is an attribution error
  value      numbers in an evidence value occur in the quote's paragraph
  claims     every fact claim cites >= 1 verified evidence row; ids must exist; inferences name their premises
  screening  every record and source has a decision with a criterion; excluded sources are not used as support
  conflicts  opposite directions on one field/answers key with no conflict entry are reported
  absence    a gap's `searched` regex is re-run over every source; hits are listed so the gap can be justified
  profile    sections required by the profile exist (sub-questions, themes + cited draft, search strings + quality,
             trend tables, comparison matrix + innovation verdicts + feasibility premises)
Writes under --out: result.json (case_id + every output_contract key + status), report.md (+ report.html),
evidence_matrix.csv, screening_log.csv, verification.json, tool_log.json and profile tables (year_counts.csv ...).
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
        self.work = Path(work)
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
SECTION_RULES = [
    ("case_id", r"^(case_?id|id)$"),
    ("status", r"^(run_?)?status$|status_?reason|run_state"),
    ("uncertainty", r"uncertain|conflict|bias|limitation|gap|boundar|unknown|cannot|risk|caveat|不确定|冲突|空白"),
    ("evidence_matrix", r"evidence|matrix|source|citation|locat|provenance|traceab|reference|证据|来源"),
    ("screening", r"screen|inclusion|exclusion|eligib|prisma|selection|纳排|筛选"),
    ("search_plan", r"search|query|retriev|strateg|检索"),
    ("subquestions", r"decompos|sub_?question|question_?tree|breakdown|拆解"),
    ("tool_log", r"tool|log|trace|step|replay|rerun|reproduc|复跑|调用"),
    ("quality", r"quality|appraisal|risk_of_bias|grade|质量"),
    ("themes", r"theme|topic|cluster|主题"),
    ("draft", r"draft|review_?text|narrative|prose|综述|草稿"),
    ("trend", r"trend|year|time|temporal|evolution|stage|phase|frontier|趋势|演化"),
    ("representative", r"representative|landmark|key_?paper|代表"),
    ("comparison", r"compar|related_?work|prior_?work|baseline|比较"),
    ("innovation", r"novel|innovat|contribution|creative|创新"),
    ("feasibility", r"feasib|constraint|resource|可行"),
    ("problem", r"problem|hypothes|definition|research_?question|问题"),
    ("research_product", r"product|result|review|synthesis|conclusion|finding|assessment|answer|report|summary|"
                         r"output|deliverable|recommend|decision|研究产物|结论"),
]


def section_for(key, desc=""):
    k = str(key).lower()
    if re.search(r"gap|空白", k) and not re.search(r"conflict|uncertain|limit|冲突|不确定", k):
        return "gaps"
    if re.search(r"conflict|冲突", k) and not re.search(r"gap|uncertain|limit|空白|不确定", k):
        return "conflicts"
    for name, rx in SECTION_RULES:
        if re.search(rx, k):
            return name
    d = str(desc or "").lower()
    for name, rx in SECTION_RULES[2:]:
        if re.search(rx, d):
            return name
    return "research_product"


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
    ap.add_argument("--render", action="store_true", help="also write figures (PNG) and report.pdf (+ page-1 PNG preview)")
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
        ctype = {str(c.get("id")): str(c.get("type") or c.get("kind") or "").lower() for c in crit if isinstance(c, dict)}
        exc_ids = [c for c in cr if re.search(r"exc|exclu", ctype.get(c, "")) or
                   (not ctype.get(c) and re.match(r"(?i)(ec|ex|e)\W?\d|exc", c))]
        inc_ids = [c for c in cr if re.search(r"inc|inclu", ctype.get(c, "")) or
                   (not ctype.get(c) and re.match(r"(?i)(ic|in|i)\W?\d|inc", c))]
        if re.search(r"inclu", fd) and not re.search(r"exclu", fd) and exc_ids:
            issues.append({"where": f"screening {d.get('id')}", "check": "screening", "severity": "warn",
                           "problem": f"included but cites exclusion criterion {exc_ids}: cite the inclusion ids it meets and "
                                      "state the limit (e.g. abstract-level only) in the reason"})
        if re.search(r"exclu", fd) and inc_ids and not exc_ids and not re.search(
                r"fail|not meet|does not|doesn't|no |not |lack|outside", str(d.get("reason") or d.get("rationale") or ""), re.I):
            issues.append({"where": f"screening {d.get('id')}", "check": "screening", "severity": "warn",
                           "problem": f"excluded but cites only inclusion criteria {inc_ids}: name the exclusion criterion "
                                      "or say in the reason which inclusion criterion it fails"})
    excluded_sources -= included_sources  # a source kept via another record (e.g. journal version) stays included
    reg_info, dual = protocol_and_second_screen(C, work, crit, decisions, final_decision, issues)
    if not a.draft:
        ex_rows = sorted({e["id"] for e in ev.values() if C.key(e.get("source", "")) in excluded_sources or
                          e.get("source") in excluded_sources}, key=lambda x: (len(x), x))
        if ex_rows:
            issues.append({"where": "evidence", "check": "screening", "severity": "warn",
                           "problem": f"rows {', '.join(ex_rows[:8])} come from a source screened out (exclude/not_retrievable/"
                                      "duplicate): change the decision (e.g. include at abstract level) or drop/mark the rows as context"})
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
        if c["evidence_verified"] and not a.draft:  # numbers in a claim must come from its cited rows
            pool = set()
            for x in ids_of(c.get("evidence")):
                if x in ev:
                    pool.update(L.numbers_in(str(ev[x].get("quote", "")) + " " + str(ev[x].get("value", ""))))
            stray = [n for n in L.numbers_in(str(c.get("text", ""))) if n not in pool and not re.fullmatch(r"[0-9]", n)
                     and not re.fullmatch(r"(19|20)\d\d", n)]
            if stray:
                issues.append({"where": cid, "check": "claims", "severity": "warn",
                               "problem": f"number(s) {stray[:4]} in the claim are not in its cited rows: cite the row that "
                                          "states them or use the cited value"})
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

    # ---------------- executed search plan (rk_find.py --plan -> search_runs.json)
    sruns = (jload(work / "search_runs.json", {}) or {}).get("runs") or []
    sexec = [{"id": r.get("id"), **{k: r[k] for k in ("topic", "depends_on", "stop_rule") if r.get(k)},
              "query": r.get("query"), "scope": r.get("scope"),
              "hits": "%s paragraphs in %d/%d sources" % (r.get("total_hits"), len(r.get("sources_with_hits") or []),
                                                         len(r.get("sources_searched") or [])),
              "no_hits": r.get("sources_without_hits") or [], "top_anchors": (r.get("top_anchors") or [])[:6]}
             for r in sruns if isinstance(r, dict)]
    prof["_search_runs"] = sruns
    if sexec:
        by_id = {str(x["id"]): x for x in sexec}
        if isinstance(prof.get("search_plan"), list):
            for x in prof["search_plan"]:
                e = by_id.get(str(x.get("subquestion")))
                x["executed"] = (e["hits"] + ("; 0 hits: " + ",".join(e["no_hits"]) if e["no_hits"] else "")) if e else "not run"
        elif isinstance(prof.get("search_plan"), dict):
            prof["search_plan"]["local_execution"] = sexec
        else:
            prof["search_plan"] = {"planned_and_executed": sexec}
        prof["_files"] = prof.get("_files", []) + ["search_coverage.csv"]
        empty = [x["id"] for x in sexec if x["hits"].startswith("0 ")]
        if empty and not a.draft:
            issues.append({"where": "search plan", "check": "search", "severity": "warn",
                           "problem": f"planned queries with no hit: {', '.join(map(str, empty))}: widen the regex and re-run "
                                      "rk_find.py --plan, or record the sub-question as a gap"})
    elif profile == "deep" and not a.draft and any(isinstance(x, dict) and x.get("search") for x in prof.get("subquestions") or []):
        issues.append({"where": "search plan", "check": "search", "severity": "warn",
                       "problem": "the planned queries were not executed as a plan: run rk_find.py --plan once (it runs "
                                  "every sub-question's query over its scope and records hits per source)"})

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
        rows.append({"source": sid, "records": dm.get("records", []), **({"cite_as": dm["cite_as"]} if dm.get("cite_as") else {}),
                     "title": dm.get("title"), "year": dm.get("year"),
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
            reason = (reason + " " if reason else "") + f"Verification left {len(errs)} unresolved error(s); see verification.json."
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
           "human_review": (syn.get("human_review") or []) + [
               f"adjudicate screening disagreement {x['id']}: agent '{x['agent']}' vs rule '{x['rule']}'"
               for x in dual.get("disagreements", [])][:6]}
    ev_list = [{k: v for k, v in e.items() if k in ("id", "source", "pid", "quote", "field", "value", "answers",
                                                      "direction", "strength", "verified", "note")} for e in ev.values()]
    sections = {
        "research_product": {"question": syn.get("question"), "summary": syn.get("summary"), "claims": claims,
                             **{k: v for k, v in prof.items() if k in ("problem", "verdict", "stages", "evolution", "themes", "draft_text")}},
        "evidence_matrix": {"per_source": rows, "evidence": ev_list},
        "uncertainty": unc,
        "screening": {"criteria": crit, "protocol_registration": reg_info, "decisions": decisions,
                      "second_screener": dict({k: v for k, v in dual.items() if k != "rows"},
                                              per_record="screening_log.csv columns screener_2_rule, agreement"),
                      "flow": prisma(C, decisions, crit)},
        "subquestions": prof.get("subquestions"),
        "search_plan": prof.get("search_plan") or syn.get("search_plan") or syn.get("search_strings"),
        "tool_log": jload(work / "tool_log.json", []),
        "quality": prof.get("quality"),
        "themes": prof.get("themes") or ({"theme_assignment": syn.get("theme_assignment"), "stages": prof.get("stages"),
                                          "evolution": prof.get("evolution")} if profile == "trend" else None),
        "conflicts": {"conflicts": conflicts, "method": "opposite directions on one outcome are checked by rk_finalize.py"} if conflicts else None,
        "gaps": {"gaps": gaps, "method": "each gap's `searched` regex re-run over every source by rk_finalize.py"} if gaps else None,
        "draft": prof.get("draft_text"),
        "trend": prof.get("trend"),
        "representative": prof.get("representative"),
        "comparison": prof.get("comparison"),
        "innovation": prof.get("innovations"),
        "feasibility": prof.get("feasibility"),
        "problem": prof.get("problem"),
    }
    result = {"case_id": case.get("case_id") or case.get("id") or C.meta.get("case_id"), "status": st,
              "status_reason": reason, "summary": syn.get("summary") or ""}
    used_sections = set()
    custom = syn.get("contract") if isinstance(syn.get("contract"), dict) else {}
    for k, desc in contract_keys(case):
        if k in ("case_id", "status", "status_reason", "summary"):
            continue
        sec = section_for(k, desc)
        if k in custom and (sections.get(sec) in (None, [], {}) or sec == "research_product" and not re.search(
                r"product|result|review|synthesis|conclusion|finding|assessment|answer|report|summary|结论", str(k).lower())):
            result[k] = custom[k]
            continue
        if k in custom:
            result.setdefault("contract_notes", {})[k] = custom[k]
        if sec in ("case_id",):
            result[k] = result["case_id"]
            continue
        if sec == "status":
            result[k] = {"status": st, "reason": reason}
            continue
        val = sections.get(sec)
        if val in (None, [], {}):
            val = sections["research_product"]
            sec = "research_product"
        result[k] = val
        used_sections.add(sec)
    # two contract keys on the screening section (e.g. eligibility_criteria + screening_log): split, no pointers
    scr_keys = [k for k in result if result[k] is sections["screening"]]
    if len(scr_keys) > 1:
        sc = sections["screening"]
        crit_k = next((k for k in scr_keys if re.search(r"criteri|eligib|protocol|纳排|标准", str(k), re.I)), scr_keys[0])
        for k in scr_keys:
            if k == crit_k:
                result[k] = {"criteria": sc["criteria"], "protocol_registration": sc["protocol_registration"],
                             "priority": "exclusion clauses beat inclusion; the first failing clause is recorded"}
            else:
                result[k] = {kk: sc[kk] for kk in ("decisions", "second_screener", "flow")}
    # avoid repeating conflicts/gaps when the contract gives them their own keys
    trim = {x for x in ("conflicts", "gaps") if x in used_sections}
    if trim:
        slim = {k2: v2 for k2, v2 in unc.items() if k2 not in trim}
        for k2 in list(result):
            if result[k2] is unc:
                result[k2] = dict(slim, see_also=sorted(trim))
        sections["uncertainty"] = dict(slim, see_also=sorted(trim))
    for sec in ("research_product", "evidence_matrix", "uncertainty", "screening", "subquestions", "search_plan",
                "quality", "themes", "draft", "trend", "representative", "comparison", "innovation", "feasibility", "problem"):
        if sec not in used_sections and sections.get(sec) not in (None, [], {}):
            result[sec] = sections[sec]
    if "tool_log" not in used_sections:
        result["tool_log"] = {"file": "tool_log.json", "calls": len(sections["tool_log"])}
    result["verification"] = {k: v for k, v in ver.items() if k not in ("issues", "anchor_repairs")}
    result["artifacts"] = ["result.json", "report.md", "report.html", "evidence_matrix.csv", "screening_log.csv",
                           "verification.json", "tool_log.json"] + prof.get("_files", []) + \
        (["live_search.json"] if (work / "live_search.json").is_file() else [])
    blob = json.dumps(result, ensure_ascii=False, indent=1)
    if len(blob) > 95000:  # keep result.json lean; full evidence stays in evidence_matrix.csv
        for e in result.get("evidence_matrix", {}).get("evidence", []) if isinstance(result.get("evidence_matrix"), dict) else []:
            e["quote"] = clip(e.get("quote"), 160)
        blob = json.dumps(result, ensure_ascii=False, indent=1)
    global CONTRACT_KEYS
    CONTRACT_KEYS = {str(k) for k, _ in contract_keys(case)} | {"case_id", "status", "status_reason", "summary",
                                                                "verification", "artifacts"}
    blob = dump_result(compact_result(result))
    (out / "result.json").write_text(blob, encoding="utf-8")
    (out / "verification.json").write_text(json.dumps(ver, ensure_ascii=False, indent=1), encoding="utf-8")
    if (work / "tool_log.json").is_file():
        shutil.copy(work / "tool_log.json", out / "tool_log.json")
    if (work / "live_search.json").is_file():
        shutil.copy(work / "live_search.json", out / "live_search.json")
    with open(out / "evidence_matrix.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["evidence_id", "source", "anchor", "field", "value", "answers", "direction", "strength", "verified", "quote"])
        for e in ev.values():
            w.writerow([e["id"], e["source"], e["pid"], e.get("field", ""), e.get("value", ""), e.get("answers", ""),
                        e.get("direction", ""), e.get("strength", ""), e["verified"], e.get("quote", "")])
    if prof.get("_search_runs"):
        with open(out / "search_coverage.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            sids = list(C.docs)
            w.writerow(["query_id", "query", "scope", "total_hits"] + sids + ["top_anchors"])
            for r in prof["_search_runs"]:
                hb = r.get("hits_by_source") or {}
                w.writerow([r.get("id"), r.get("query"), r.get("scope"), r.get("total_hits")] +
                           [hb.get(x, "") for x in sids] + [" ".join(r.get("top_anchors") or [])])
    with open(out / "screening_log.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "source", "stage1", "stage1_reason", "stage2_or_decision", "criterion", "reason", "screener_1",
                    "screener_2_rule", "agreement", "criteria_version"])
        dmap = {x["id"]: x for x in dual.get("rows", [])}
        for d in decisions:
            did = str(d.get("id") or d.get("record") or "")
            dx = dmap.get(did, {})
            w.writerow([did, d.get("source", ""), d.get("stage1", ""), d.get("stage1_reason", ""),
                        d.get("stage2") or d.get("decision") or d.get("final") or "", ";".join(ids_of(d.get("criterion") or d.get("criteria"))),
                        d.get("reason") or d.get("rationale") or "", "agent (LLM, both rounds)", dx.get("rule", ""),
                        dx.get("agreement", ""), reg_info.get("version_used", "")])
    md = render_md(result, syn, claims, conflicts, gaps, unc, rows, ev, prof, crit, decisions, C, ver, profile)
    (out / "report.md").write_text(md, encoding="utf-8")
    write_html(out / "report.html", md)
    rendered = render_extras(out, ev, prof, profile, C) if a.render and not a.draft else []
    sanitize_text_outputs(str(out))
    if rendered:
        result["artifacts"] += rendered
        (out / "result.json").write_text(dump_result(compact_result(result)), encoding="utf-8")
    if not a.quiet:
        print(f"{'DRAFT ' if a.draft else ''}status={st} | evidence {len(verified)}/{len(ev)} verified | claims {linked}/{n_claims} "
              f"linked | screened {len(decisions)} | errors {len(errs)} | warnings {len(warns)}")
        for x in (errs + warns)[:30]:
            print(f"{x['severity'].upper()} [{x['check']}] {x['where']}: {x['problem']}"[:300])
        if len(errs) + len(warns) > 30:
            print(f"... {len(errs) + len(warns) - 30} more in /app/output/verification.json")
        for l in log[:6]:
            print("repaired: " + l)
        print("outputs: " + ", ".join(result["artifacts"]))
        el = time.time() - float(C.meta.get("started_epoch") or time.time())
        print(f"elapsed since prepare: {el:.0f} s" + ("  -> TIME IS SHORT: fix only ERRORs (if any), then run --render once and stop."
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
            shutil.copy(p, out / "tool_log.json")
        except Exception:
            pass


# ---- keep result.json compact (dedupe repeated blocks, bound lists/strings, hard cap)
RESULT_CAP = 40000


def compact_diagnostics(r):
    """Shorten the verbose diagnostic blocks first, so evidence rows, decisions and claims are never cut for them."""
    def walk(o):
        if isinstance(o, dict):
            out = {}
            for k, v in o.items():
                if k == "domains" and isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
                    out[k] = ["%s %s%s%s" % (x.get("domain"), (str(x.get("score")) + "/2 ") if x.get("score") not in (None, "") else "",
                                             x.get("judgement") or "",
                                             (" [" + ",".join(ids_of(x.get("evidence"))) + "]") if x.get("evidence") else
                                             (" (" + str(x.get("basis"))[:70] + ")" if x.get("basis") else "")) for x in v]
                elif k == "live_execution" and isinstance(v, dict):
                    out[k] = {"file": "live_search.json (URLs, times)", "runs": [
                        "%s: %s%s" % (x.get("database"), str(x.get("status"))[:60],
                                      (", hits %s, supplied in first page %s" % (x.get("hits"), x.get("supplied_records_in_first_page")))
                                      if x.get("hits") is not None else "") for x in v.get("runs", []) if isinstance(x, dict)]}
                elif k == "local_execution" and len(json.dumps(v, ensure_ascii=False)) > 800:
                    out[k] = {"file": "search_coverage.csv (planned queries x sources hit matrix)",
                              "queries": len(v) if isinstance(v, list) else None}
                elif k == "string_test" and isinstance(v, dict):
                    out[k] = dict(v, per_string=["%s: %s, missed %s%s" % (x.get("database"), x.get("matched_count"),
                                                 ",".join(x.get("included_missed") or []) or "none",
                                                 ("; parse error " + str(x["error"])) if x.get("error") else "")
                                                 for x in v.get("per_string", [])])
                else:
                    out[k] = walk(v)
            return out
        if isinstance(o, list):
            return [walk(x) for x in o]
        return o
    return walk(r)


def compact_result(result, cap=RESULT_CAP, keep=("case_id",)):
    """Return a copy of result whose JSON stays under `cap` characters. Contract keys are kept; repeated blocks
    become {"same_as": key}; long lists/strings are shortened with an explicit note; the full data stays in the
    deliverable files listed under `artifacts`."""
    import copy as _copy
    import json as _json
    r = _copy.deepcopy(result)

    def size(o):
        return len(dump_result(o).encode("utf-8")) if isinstance(o, dict) and o is r else \
            len(_json.dumps(o, ensure_ascii=False).encode("utf-8"))

    seen = {}
    for k in list(r):
        v = r[k]
        if isinstance(v, (dict, list)):
            s = _json.dumps(v, ensure_ascii=False, sort_keys=True)
            if len(s) > 300:
                if s in seen:
                    r[k] = {"same_as": seen[s]}
                else:
                    seen[s] = k
    if size(r) <= cap:
        return r
    r = compact_diagnostics(r)  # appraisal domains, live-run URLs, coverage rows -> one-line forms (files keep all)
    if size(r) <= cap:
        return r
    r = slim_result(r, None)  # structural only: duplicated fields, one-line tool log; no text cut
    if size(r) <= cap:
        return r
    r = slim_more(r)
    if size(r) <= cap:
        return r
    # extra sections that the case's output_contract did not ask for become pointers to their files, largest first
    order = ["tool_log", "contract_notes", "screening", "search_plan", "subquestions", "quality", "comparison",
             "problem", "representative", "trend", "themes", "draft", "feasibility", "innovation", "evidence_matrix",
             "uncertainty"]  # research_product (summary + claims) is never moved
    for k in sorted([k for k in r if CONTRACT_KEYS and k not in CONTRACT_KEYS and k in order and isinstance(r[k], (dict, list))],
                    key=lambda x: order.index(x)):
        r[k] = {"moved": "not an output_contract key; full content in report.md (and the CSV/JSON files under artifacts)"}
        if size(r) <= cap:
            return r
    base = r
    for factor in (3.0, 2.0, 1.4, 1.0, 0.6, 0.35):  # then the mildest free-text cut that fits (never quotes, ids, anchors)
        r = slim_result(base, factor)
        if size(r) <= cap:
            return r
    for limit, slen in ((60, 4000), (40, 1500), (25, 1000), (15, 600), (10, 400), (6, 300), (4, 200)):
        def shrink(o):
            if isinstance(o, dict):
                return {kk: shrink(vv) for kk, vv in o.items()}
            if isinstance(o, list):
                if len(o) > limit:
                    return [shrink(x) for x in o[:limit]] + [
                        {"truncated": "%d more items not shown in result.json; see the full files under artifacts"
                                      % (len(o) - limit)}]
                return [shrink(x) for x in o]
            if isinstance(o, str) and len(o) > slen:
                return o[:slen] + " ... [shortened in result.json; full text in the report]"
            return o
        for k in list(r):
            if k in keep:
                continue
            if isinstance(r[k], str):
                if len(r[k]) > 4000:
                    r[k] = r[k][:4000] + " ... [shortened in result.json; full text in the report]"
                continue
            r[k] = shrink(r[k])
        if size(r) <= cap:
            return r
    while size(r) > cap:
        cands = [k for k in r if k not in keep and isinstance(r[k], (dict, list)) and size(r[k]) > 400]
        if not cands:
            break
        k = max(cands, key=lambda x: size(r[x]))
        r[k] = {"moved": "too large for result.json; the full value is in the deliverable files under artifacts"}
    return r


CONTRACT_KEYS = set()
SLIM_FIELDS = {"note": 120, "reason": 160, "explanation": 300, "basis": 160, "hits_explained": 160, "result": 120,
               "status_reason": 600, "scope": 160, "stop_rule": 160, "answer": 300, "value": 220, "text": 300,
               "position": 220, "action": 160, "rationale": 200}


def slim_result(result, factor=1.0):
    """First compaction stage: drop redundant per-row fields and shorten long free-text fields, so that every
    evidence row, claim, conflict and gap still appears in result.json (quotes, ids and anchors are never cut)."""
    import copy as _copy
    r = _copy.deepcopy(result)
    has_screening = any(isinstance(v, dict) and "decisions" in v for v in r.values())

    def cut(x, n):
        return x if len(x) <= n else x[:n].rstrip() + " ..."

    def walk(o, parent=""):
        if isinstance(o, dict):
            if o.get("verified") is True:
                o.pop("verified")
            if "evidence_verified" in o and o.get("evidence_verified") == o.get("evidence"):
                o.pop("evidence_verified")
            for kk in list(o):
                vv = o[kk]
                if factor is None:
                    if isinstance(vv, (dict, list)):
                        walk(vv, kk)
                    continue
                if isinstance(vv, str) and kk in SLIM_FIELDS and not (factor < 1 and kk == "text") and not \
                        (kk == "text" and "references" in o):  # the review draft itself is never cut
                    o[kk] = cut(vv, max(60, int(SLIM_FIELDS[kk] * factor)))
                elif isinstance(vv, list) and factor < 1 and kk not in ("evidence", "claims", "conflicts", "gaps", "sides"):
                    o[kk] = [cut(x, max(80, int(220 * factor))) if isinstance(x, str) else x for x in vv]
                elif isinstance(vv, (dict, list)):
                    walk(vv, kk)
        elif isinstance(o, list):
            for x in o:
                if parent == "per_source" and isinstance(x, dict) and has_screening:
                    x.pop("reason", None)
                    if x.get("evidence_ids"):
                        x.pop("fields", None)  # the same values are in the evidence rows listed in evidence_ids
                walk(x, parent)
    walk(r)
    # a long tool log becomes one line per step (every step kept; full records in tool_log.json)
    for k in list(r):
        v = r[k]
        if isinstance(v, list) and len(v) > 12 and all(isinstance(x, dict) and "tool" in x for x in v):
            def line(x):
                a = x.get("args") or {}
                a = ", ".join("%s=%s" % (kk, cut(str(vv), 60)) for kk, vv in a.items()) if isinstance(a, dict) else cut(str(a), 80)
                return cut("%s %s %s(%s) -> %s" % (x.get("step", ""), x.get("time_utc", "")[11:19], x.get("tool", ""), a,
                                                   x.get("result", "")), 200)
            lines, i = [], 0
            while i < len(v):  # consecutive paragraph look-ups collapse into one line
                x = v[i]
                a = x.get("args") if isinstance(x.get("args"), dict) else {}
                if a.get("show"):
                    j = i
                    while j + 1 < len(v) and isinstance(v[j + 1].get("args"), dict) and v[j + 1]["args"].get("show") \
                            and v[j + 1].get("tool") == x.get("tool"):
                        j += 1
                    if j > i:
                        lines.append(cut("%s-%s %s %s show %s" % (x.get("step", ""), v[j].get("step", ""), x.get("time_utc", "")[11:19],
                                                             x.get("tool", ""), ", ".join(str(y["args"]["show"]) for y in v[i:j + 1])), 900))
                        i = j + 1
                        continue
                lines.append(line(x))
                i += 1
            r[k] = lines + ["full parameters and results: tool_log.json"]
    return r


def dump_result(r):
    """result.json layout: one top-level key per block; inside a block one line per list item (rows stay readable,
    without the size cost of fully indented JSON)."""
    import json as _json
    if not isinstance(r, dict):
        return _json.dumps(r, ensure_ascii=False, indent=1)

    def block(v, ind):
        if isinstance(v, dict) and v and len(_json.dumps(v, ensure_ascii=False)) > 160:
            items = [" " * (ind + 1) + _json.dumps(k, ensure_ascii=False) + ": " + block(x, ind + 1) for k, x in v.items()]
            return "{\n" + ",\n".join(items) + "\n" + " " * ind + "}"
        if isinstance(v, list) and v and len(_json.dumps(v, ensure_ascii=False)) > 160:
            items = [" " * (ind + 1) + _json.dumps(x, ensure_ascii=False) for x in v]
            return "[\n" + ",\n".join(items) + "\n" + " " * ind + "]"
        return _json.dumps(v, ensure_ascii=False)
    return block(r, 0) + "\n"


def slim_more(r):
    """Second compaction stage, low-value duplicates first: verification details (verification.json has them),
    search specs repeated in the sub-question tree when a retrieval plan block exists, screening decisions as one
    line each, the top-level summary when the research product repeats it."""
    blocks = {k: v for k, v in r.items() if isinstance(v, (dict, list))}
    # sub-blocks repeated inside another block (e.g. themes or the draft inside the research product) -> same_as
    import json as _json
    top = {_json.dumps(v, ensure_ascii=False, sort_keys=True): k for k, v in blocks.items()}
    for k, v in blocks.items():
        if isinstance(v, dict):
            for kk in list(v):
                if isinstance(v[kk], (dict, list)) and len(_json.dumps(v[kk])) > 300:
                    sig = _json.dumps(v[kk], ensure_ascii=False, sort_keys=True)
                    if sig in top and top[sig] != k:
                        v[kk] = {"same_as": top[sig]}
    for k, v in blocks.items():
        if isinstance(v, dict) and "evidence_verified" in v and "claims" in v and "absence_checks" in v:
            r[k] = {kk: vv for kk, vv in v.items() if not isinstance(vv, (list, dict))}
            r[k]["details"] = "verification.json"
    has_plan = any(isinstance(v, list) and v and isinstance(v[0], dict) and "stop_rule" in v[0] for v in blocks.values())
    for v in blocks.values():
        if has_plan and isinstance(v, list):
            for x in v:
                if isinstance(x, dict) and isinstance(x.get("search"), dict) and "facets" in x:
                    x["search"] = x["search"].get("query", "")
        if isinstance(v, dict) and isinstance(v.get("decisions"), list):
            v["decisions"] = ["%s%s: %s [%s] %s" % (d.get("id") or d.get("record") or "", (" (%s)" % d["source"]) if d.get("source") and d.get("source") != d.get("id") else "",
                                                    d.get("final") or d.get("decision") or d.get("stage2") or d.get("stage1") or "",
                                                    ",".join(d["criterion"]) if isinstance(d.get("criterion"), list) else d.get("criterion", ""),
                                                    (d.get("reason") or "")[:110])
                              if isinstance(d, dict) else d for d in v["decisions"]]
    rp = next((v for v in blocks.values() if isinstance(v, dict) and isinstance(v.get("summary"), str)), None)
    if rp and isinstance(r.get("summary"), str) and r["summary"][:200] == rp["summary"][:200]:
        r["summary"] = {"same_as": next(k for k, v in r.items() if v is rp) + ".summary"} if False else r["summary"]
        rp["summary"] = "see top-level summary"
    return r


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


def protocol_and_second_screen(C, work, crit, decisions, final_decision, issues):
    """Diff the screening criteria against the frozen registration, then re-screen every record with fixed metadata
    rules (a second, deterministic screener) and list where it disagrees with the agent's decision."""
    reg = jload(work / "protocol_registration.json", {})
    info = {"registered_at_utc": reg.get("registered_at_utc"), "sha256_v1": reg.get("sha256"),
            "year_window": reg.get("year_window"), "changes": []}
    used = {str(c.get("id")): re.sub(r"\s+", " ", str(c.get("text") or "")).strip().lower() for c in crit if isinstance(c, dict)}
    for c in reg.get("criteria", []):
        cid, txt = str(c.get("id")), re.sub(r"\s+", " ", str(c.get("text") or "")).strip().lower()
        if cid not in used:
            info["changes"].append({"criterion": cid, "change": "dropped from screening.json"})
        elif txt and used[cid] and txt[:60] not in used[cid] and used[cid][:60] not in txt:
            info["changes"].append({"criterion": cid, "change": "text differs from the registered version"})
    regids = {str(c.get("id")) for c in reg.get("criteria", [])}
    added = [i for i in used if i not in regids]
    if added:
        info["changes"].append({"criterion": ",".join(added), "change": "added after registration (allowed only with a stated basis)"})
    for ch in info["changes"]:
        if ch["change"].startswith(("dropped", "text differs")):
            issues.append({"where": f"criteria {ch['criterion']}", "check": "protocol", "severity": "warn",
                           "problem": f"{ch['change']}: restore the registered wording (criteria may not be relaxed during screening)"})
    info["version_used"] = "v1" if not info["changes"] else "v1 + amendments listed"
    # second screener: fixed rules over record metadata
    recs = {r["rid"]: r for r in C.meta.get("records", [])}
    docs = {d["doc_id"]: d for d in C.meta.get("docs", [])}
    rows, groups = [], {}
    for d in decisions:
        did = str(d.get("id") or d.get("record") or "")
        fd = final_decision(d)
        inc = bool(re.search(r"inclu", fd)) and not re.search(r"exclu", fd)
        r = recs.get(did) or {}
        flags = list(r.get("flags", []))
        for sid in ids_of(d.get("source")) + ([r.get("source")] if r.get("source") else []):
            flags += docs.get(sid, {}).get("flags", [])
        reason = str(d.get("reason") or d.get("rationale") or "")
        rule, agree = "no rule objection", "agree"
        if any(f.startswith("retraction") for f in flags):
            rule = "exclude: retraction/correction notice"
            agree = "disagree" if inc else "agree"
        elif any(f.startswith("year_outside_protocol") for f in flags):
            rule = "exclude: " + next(f for f in flags if f.startswith("year_outside_protocol"))
            agree = "disagree" if inc else "agree"
        elif any(f.startswith("no_fulltext") for f in flags):
            rule = "abstract-level at most (no full text supplied)"
            agree = "disagree" if inc and not re.search(r"abstract|ABS", reason, re.I) else "agree"
        elif any(f == "few_topic_terms" for f in flags):
            rule = "check: few topic terms (possible off-topic)"
            agree = "check" if inc else "agree"
        vg = {did}
        for f in flags:
            if f.startswith(("duplicate_of:", "possible_version_of:")):
                vg |= {x.strip() for x in f.split(":", 1)[1].split(",") if x.strip()}
        if len(vg) > 1:
            key = ",".join(sorted(vg))
            groups.setdefault(key, []).append((did, inc))
            if rule == "no rule objection":
                rule = "version group " + key + ": keep exactly one"
        rows.append({"id": did, "agent": (fd or "?") + " " + ";".join(ids_of(d.get("criterion") or d.get("criteria"))),
                     "rule": rule, "agreement": agree})
    for key, mem in groups.items():
        n_inc = sum(1 for _, i in mem if i)
        if n_inc > 1:
            for x in rows:
                if x["id"] in [m for m, i in mem if i]:
                    x["agreement"] = "disagree"
                    x["rule"] = f"version group {key}: {n_inc} versions included, keep one (protocol duplicate clause)"
    rsn = {str(d.get("id") or d.get("record") or ""): str(d.get("reason") or d.get("rationale") or "") for d in decisions}
    for x in rows:
        if x["agreement"] in ("disagree", "check") and re.search(
                r"distinct|different (study|studies|work|experiment)|not a (duplicate|version)|independent|rule does not apply|"
                r"year (is )?(within|inside)|despite the (flag|rule)", rsn.get(x["id"], ""), re.I):
            x["agreement"] = "explained (adjudicate)"
    dis = [x for x in rows if x["agreement"] in ("disagree", "check")]
    explained = [x for x in rows if x["agreement"].startswith("explained")]
    for x in dis:
        issues.append({"where": f"screening {x['id']}", "check": "second_screener", "severity": "warn",
                       "problem": f"rule screener says '{x['rule']}' but the decision is '{x['agent']}': fix the decision "
                                  "or state in its reason why the rule does not apply"})
    n = len(rows)
    out = {"screener_1": "agent (LLM) title/abstract + full-text rounds",
           "screener_2": "rk_finalize.py fixed metadata rules (retraction, protocol year window, no full text, "
                         "version groups, off-topic flag)",
           "agreement": f"{n - len(dis) - len(explained)}/{n}", "disagreements": dis + explained, "rows": rows}
    return info, out


def work_dir_of(C):
    return Path(getattr(C, "work", None) or "/app/work")


def live_note(path):
    """How rk_live.py ran: executed once, not run because the case forbids live search, or not run at all."""
    live = jload(path, None)
    if not isinstance(live, dict):
        return "no; "
    if live.get("case_gate"):
        return f"no, the case forbids live search ({live.get('case_gate')}); "
    if any(str(r.get("status") or "").startswith("executed") for r in live.get("runs", []) if isinstance(r, dict)):
        return "once by rk_live.py (see live_execution); "
    return "attempted by rk_live.py but no string executed (see live_execution); "


def string_test(syn, C, decisions, issues, draft):
    """Run every search string against the supplied records (title + abstract) and report recall of the included set."""
    import rk_query as Q
    strings = [x for x in as_list(syn.get("search_strings"), "items") if isinstance(x, dict)]
    recs = [r for r in C.meta.get("records", []) if r.get("title") or r.get("abstract")]
    if not strings or not recs:
        return None
    inc = set()
    for d in decisions:
        fd = str(d.get("final") or d.get("stage2") or d.get("decision") or "").lower()
        if re.search(r"inclu", fd) and not re.search(r"exclu", fd):
            inc |= set(ids_of(d.get("id")))
    rids = {r["rid"] for r in recs}
    inc &= rids
    rows = Q.test_strings(strings, recs)
    hit_any = set()
    for r in rows:
        hit_any |= set(r["matched"])
        r["included_missed"] = sorted(inc - set(r["matched"]))
        r["matched_count"] = f"{len(r['matched'])}/{len(recs)}"
        if r["error"] and not draft:
            issues.append({"where": f"search string {r['database']}", "check": "search", "severity": "warn",
                           "problem": f"string does not parse ({r['error']}): fix brackets/quotes so it can be executed"})
    reg = jload(C.work / "protocol_registration.json", {})
    if reg.get("year_window") and not draft:
        nod = [str(x.get("database")) for x in strings if not re.search(r"(19|20)\d\d", str(x.get("string") or ""))
               and not (re.search(r"dblp|semantic scholar|google scholar|acl anthology", str(x.get("database") or ""), re.I)
                        and re.search(r"(19|20)\d\d", str(x.get("limits") or "")))]
        if nod:
            issues.append({"where": "search_strings " + ",".join(nod), "check": "search", "severity": "warn",
                           "problem": "the protocol has a date window but the string has none: write it in the database's own "
                                      "syntax (e.g. PubMed 2011:2019[dp], Europe PMC FIRST_PDATE:[2011-01-01 TO 2019-12-31], arXiv "
                                      "submittedDate:[201101010000 TO 201912312359], Scopus PUBYEAR > 2010)"})
    live = jload(C.work / "live_search.json", {})
    for r in live.get("runs", []) if isinstance(live, dict) else []:
        stt = str(r.get("status") or "")
        if stt.startswith("executed: zero hits") and not draft:
            issues.append({"where": f"search string {r.get('database')}", "check": "search", "severity": "warn",
                           "problem": "the live run returned 0 hits: the syntax is probably not this database's (e.g. PubMed "
                                      "[tiab] tags in Europe PMC); rewrite it in the native syntax and re-run rk_live.py once"})
    missed = sorted(inc - hit_any)
    if missed and not draft:
        issues.append({"where": "search_strings", "check": "search", "severity": "warn",
                       "problem": f"no search string retrieves included record(s) {', '.join(missed)} by title/abstract: add the "
                                  "missing synonym to the right concept block (or explain in the string's intent why not)"})
    return {"method": "rk_query.py: boolean evaluation over title+abstract of the supplied records (field tags ignored, "
                      "limits treated as met); approximates database retrieval",
            "included_records": len(inc), "retrieved_by_any_string": len(inc & hit_any),
            "recall_of_included": f"{len(inc & hit_any)}/{len(inc)}" if inc else "n/a",
            "per_string": [{k: r[k] for k in ("database", "matched_count", "included_missed", "error")} for r in rows]}


def prisma(C, decisions, crit=()):
    recs = C.meta.get("records", [])
    dup_ids = {str(c.get("id")) for c in crit if isinstance(c, dict) and
               re.search(r"duplicat|supersed|version|repeat", str(c.get("text") or ""), re.I)} | {"EC-DUP"}

    def is_dup(d):
        txt = str(d.get("stage2") or d.get("final") or d.get("decision") or "") + " " + str(d.get("stage1") or "")
        return bool(re.search(r"duplicate|version", txt, re.I)) or any(c in dup_ids for c in ids_of(d.get("criterion") or d.get("criteria")))
    s1 = [str(d.get("stage1") or "").lower() for d in decisions]
    s2 = [str(d.get("stage2") or d.get("final") or d.get("decision") or "").lower() for d in decisions]
    dup = sum(1 for d in decisions if is_dup(d)) if decisions else \
        sum(1 for r in recs if any(f.startswith("duplicate_of") for f in r.get("flags", []))) // 2
    s1_ex = sum(1 for x in s1 if "exclu" in x)
    s2_ex = sum(1 for a_, b_ in zip(s1, s2) if "exclu" not in a_ and re.search(r"exclu|duplicate|not_retriev", b_))
    return {"records_identified": len(recs), "decisions": len(decisions),
            "sources_with_text": sum(1 for d in C.meta.get("docs", []) if d["kind"] != "record_abstract"),
            "duplicates_or_versions_removed": dup,
            "stage1_excluded": s1_ex, "fulltext_assessed": len(decisions) - s1_ex, "stage2_excluded": s2_ex,
            "included": sum(1 for x in s2 if "inclu" in x and "exclu" not in x),
            "uncertain": sum(1 for x in s2 if "uncertain" in x or "unclear" in x),
            "check": "decisions = stage1_excluded + stage2_excluded + included + uncertain",
            "note": "counted by rk_finalize.py from screening.json"}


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
        P["search_plan"]["string_test"] = string_test(syn, C, decisions, issues, draft)
        live = jload(work_dir_of(C) / "live_search.json", None)
        if isinstance(live, dict):
            P["search_plan"]["live_execution"] = {"method": live.get("method"), "runs": [
                {k: r.get(k) for k in ("database", "status", "hits", "supplied_records_in_first_page", "run_at_utc", "url", "note")
                 if r.get(k) is not None} for r in live.get("runs", [])]}
        P["search_plan"]["search_record"] = {
            "run_date_utc": time.strftime("%Y-%m-%d", time.gmtime()),
            "databases": sorted({str(x.get("database")) for x in as_list(syn.get("search_strings"), "items") if isinstance(x, dict)}),
            "records_supplied": len(C.meta.get("records", [])),
            "executed_live": live_note(C.work / "live_search.json") +
                             "the screened set is the records supplied by the case; each string was also tested offline "
                             "against their title+abstract text by rk_query.py (see string_test)"}
        q = [x for x in as_list(need("quality", 1), "items") if isinstance(x, dict)]
        thin, unscored = [], []
        for x in q:
            for dmn in as_list(x.get("domains"), "items"):
                if isinstance(dmn, dict):
                    need_ev(f"quality {x.get('source')}/{dmn.get('domain')}", dmn.get("evidence"), required=False)
            if not x.get("overall"):
                issues.append({"where": f"quality {x.get('source')}", "check": "profile", "severity": "warn",
                               "problem": "no overall grade"})
            doms = [dm for dm in as_list(x.get("domains"), "items") if isinstance(dm, dict)]
            sc = []
            for dm in doms:
                try:
                    v = int(str(dm.get("score")).strip())
                    sc.append(max(0, min(2, v)))
                except ValueError:
                    pass
            if len(doms) < 5 and not draft:
                thin.append(str(x.get("source")))
            if sc:
                pct = round(100 * sum(sc) / (2 * len(sc)))
                grade = "high" if pct >= 75 else ("moderate" if pct >= 50 else "low")
                x["score"] = {"points": f"{sum(sc)}/{2 * len(sc)}", "percent": pct, "grade": grade,
                              "domains_scored": f"{len(sc)}/{len(doms)}"}
                ov = str(x.get("overall") or "").lower()
                if ov and grade not in ov and not (grade == "high" and re.search(r"low[_ ]risk|high[_ ]quality", ov)) \
                        and not (grade == "low" and re.search(r"high[_ ]risk|low[_ ]quality", ov)):
                    issues.append({"where": f"quality {x.get('source')}", "check": "quality", "severity": "warn",
                                   "problem": f"overall '{x.get('overall')}' but the domain scores give {grade} ({pct} %): "
                                              "align them or explain the override in effect_on_synthesis"})
            elif doms and not draft:
                unscored.append(str(x.get("source")))
        if thin:
            issues.append({"where": "quality " + ",".join(thin), "check": "quality", "severity": "warn",
                           "problem": "fewer than 5 domains: use the full scale for each design in "
                                      "templates/quality_scales.md (score 0/1/2 + basis per domain)"})
        if unscored:
            issues.append({"where": "quality " + ",".join(unscored), "check": "quality", "severity": "warn",
                           "problem": "domains have no 0/1/2 score: add scores per templates/quality_scales.md"})
        P["quality"] = q
        # claim strength must agree with the appraisal of the studies it rests on; inclusion must meet every clause
        qa = {str(x.get("source")): (str(x.get("overall") or "") + " " + str((x.get("score") or {}).get("grade") or "")).lower().strip()
              for x in q}
        for c in [c for c in as_list(syn.get("claims") or syn.get("findings"), "items") if isinstance(c, dict)]:
            if str(c.get("strength", "")).lower() != "established" or draft:
                continue
            srcs = {ev[x]["source"] for x in ids_of(c.get("evidence")) if x in ev}
            high = [x for x in srcs if re.search(r"^low[_ ]risk|low risk|high quality|\bhigh$", qa.get(x, ""))]
            good = [x for x in srcs if re.search(r"^low[_ ]risk|low risk|high quality|good|\bhigh$|\bmoderate$", qa.get(x, ""))]
            if str(c.get("label", "")).lower().startswith("infer"):
                issues.append({"where": str(c.get("id")), "check": "strength", "severity": "warn",
                               "problem": "an inference cannot be 'established': use suggestive (or relabel it a fact with direct evidence)"})
            elif len(high) < 2 and len(good) < 3:
                issues.append({"where": str(c.get("id")), "check": "strength", "severity": "warn",
                               "problem": f"'established' needs two independent studies graded high (or three graded high/moderate) "
                                          f"({', '.join(f'{x}: {qa.get(x) or 'not appraised'}' for x in sorted(srcs))}): use suggestive"})
        for d in decisions:
            fd = str(d.get("final") or d.get("stage2") or d.get("decision") or "").lower()
            txt = " ".join(str(d.get(k) or "") for k in ("criterion", "criteria", "reason"))
            if re.search(r"inclu", fd) and not re.search(r"exclu", fd) and re.search(r"context|background|partial(ly)? meet", txt, re.I) \
                    and not draft:
                issues.append({"where": f"screening {d.get('id')}", "check": "screening", "severity": "warn",
                               "problem": "included as context/background: in a systematic review a study that fails an "
                                          "inclusion clause is excluded (cite the clause); mention it in the discussion only"})
        s1 = [str(d.get("stage1") or "").lower() for d in decisions]
        n_abs = sum(1 for r in C.meta.get("records", []) if len(str(r.get("abstract") or "")) > 80)
        fin_ex = sum(1 for d in decisions if re.search(r"exclu", str(d.get("final") or d.get("stage2") or "").lower()))
        if decisions and not draft and n_abs and fin_ex and not any(re.search(r"exclu", x) for x in s1):
            issues.append({"where": "screening stage1", "check": "screening", "severity": "warn",
                           "problem": "the title/abstract round includes every record: decide stage1 from the title/abstract "
                                      "alone and exclude there (with stage1_reason and the clause) every record whose "
                                      "abstract already fails a clause (e.g. wrong population, wrong design, outcome absent); "
                                      "use 'unclear' only when the abstract cannot decide"})
        scr_ = jload(C.work / "screening.json", {})
        crit_ = (as_list(scr_.get("criteria"), "items") if isinstance(scr_, dict) else []) + \
            jload(C.work / "protocol_registration.json", {}).get("criteria", [])
        inc_all = sorted({str(c.get("id")) for c in crit_ if isinstance(c, dict) and re.search(r"inc", str(c.get("type") or "").lower())})
        short = []
        for d in decisions:
            fd = str(d.get("final") or d.get("stage2") or d.get("decision") or "").lower()
            if re.search(r"inclu", fd) and not re.search(r"exclu", fd) and len(inc_all) > 1 and not draft:
                cited = ids_of(d.get("criterion") or d.get("criteria"))
                if len([c for c in cited if c in inc_all]) < len(inc_all):
                    short.append(str(d.get("id")))
        if short:
            issues.append({"where": "screening " + ",".join(short), "check": "screening", "severity": "warn",
                           "problem": f"include cites fewer than all inclusion clauses: set criterion to every clause it meets "
                                      f"(e.g. \"{';'.join(inc_all)}\"), or say in the reason which one is only partly met"})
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
    seen = set()
    recs = C.meta.get("records", [])
    for r in recs:
        dup = [f.split(":", 1)[1] for f in r.get("flags", []) if f.startswith(("duplicate_of", "possible_version_of"))]
        key = r.get("source") or r["rid"]
        grp = tuple(sorted([r["rid"]] + [x for d in dup for x in d.split(",")]))
        if grp in seen:
            continue
        seen.add(grp)
        src = r.get("source") or r.get("abstract_source") or ""
        units.append({"id": r["rid"], "source": src, "year": r.get("year") or C.dmeta.get(src, {}).get("year"),
                      "year_note": "" if r.get("year") else "record year missing; year from source text", "group": list(grp)})
    for d in C.meta.get("docs", []):
        if d["kind"] != "record_abstract" and not d.get("records"):
            units.append({"id": d["doc_id"], "source": d["doc_id"], "year": d.get("year"), "group": [d["doc_id"]]})
    ta = [x for x in as_list(syn.get("theme_assignment") or syn.get("themes"), "items") if isinstance(x, dict)]
    theme_of, year_over = {}, {}
    for x in ta:
        sid = C.key(x.get("source") or x.get("id"))
        ths = x.get("themes") or x.get("theme")
        theme_of[sid] = [t for t in (ths if isinstance(ths, list) else [ths]) if t]
        if x.get("year"):
            try:
                year_over[sid] = int(str(x["year"])[:4])
            except ValueError:
                pass
    years = {}
    missing = []
    excl = set()
    for d in decisions:
        fd = str(d.get("stage2") or d.get("final") or d.get("decision") or d.get("stage1") or "").lower()
        if re.search(r"exclu|reject", fd):  # off-scope; duplicates are already merged into their group
            excl.update(ids_of(d.get("id")) + [C.key(x) for x in ids_of(d.get("source"))])
    excluded_units = [u["id"] for u in units if u["id"] in excl or (u["source"] and u["source"] in excl)]
    units = [u for u in units if u["id"] not in excluded_units]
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
    unassigned = [d for d in C.docs if C.dmeta[d]["kind"] != "record_abstract" and d not in theme_of]
    if unassigned and not draft:
        issues.append({"where": "trend", "check": "trend", "severity": "warn",
                       "problem": f"sources without theme_assignment: {', '.join(unassigned[:10])}"})
    n = sum(r["studies"] for r in rows)
    out["trend"] = {"unit_of_count": "one study (duplicate/version records merged)", "year_basis": syn.get("year_basis") or
                    "record year as supplied (Crossref issued / EuropePMC pubYear / case metadata)",
                    "span": span, "studies_with_year": n, "missing_year": missing,
                    "excluded_by_screening": excluded_units, "year_table": rows, "themes": allth,
                    "small_n_warning": (f"only {n} dated studies: counts describe this corpus, not the field; no growth rate "
                                        "or turning point is claimed from them") if n < 30 else None,
                    "theme_assignment": ta}
    return out


C_OUT = ["/app/output"]


def render_md(result, syn, claims, conflicts, gaps, unc, rows, ev, prof, crit, decisions, C, ver, profile):
    def clip(t, n):  # table-safe clip (escaped pipes render as | in GFM)
        t = re.sub(r"\s+", " ", str(t if t is not None else "")).strip()
        t = t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " ..."
        return t.replace("|", "\\|")
    L_ = []
    a = L_.append
    a(f"# {clip(syn.get('title') or syn.get('question') or 'Evidence-linked research report', 200)}\n")
    a(f"case_id: {result.get('case_id')} | status: **{result['status']}** | {ver['kit']} profile `{profile}`  ")
    a(f"Evidence rows verified verbatim: {ver['evidence_verified']}/{ver['evidence_rows']}; claims linked to verified "
      f"evidence: {ver['claims_with_verified_evidence']}/{ver['claims']}; open errors {ver['errors']}, warnings {ver['warnings']}.\n")
    a(f"Status reason: {result['status_reason']}\n")
    if syn.get("summary"):
        a("## Summary\n\n" + str(syn["summary"]) + "\n")

    def cites(ids):
        ids = ids_of(ids)
        return "; ".join(f"{x}={ev[x]['source']} {ev[x]['pid']}" + ("" if ev[x]["verified"] else " (UNVERIFIED)") if x in ev else f"{x}?" for x in ids)
    if prof.get("problem"):
        a("## Problem definition\n")
        pb = prof["problem"]
        if isinstance(pb, dict):
            for k, v in pb.items():
                a(f"- **{k}**: {v if not isinstance(v, (list, dict)) else json.dumps(v, ensure_ascii=False)}")
        else:
            a(str(pb))
        a("")
    if prof.get("subquestions"):
        a("## Question decomposition and search plan\n")
        a("| id | sub-question | depends on | order | search (query / scope / stop rule) | status | evidence |\n|-|-|-|-|-|-|-|")
        for x in prof["subquestions"]:
            s_ = x.get("search")
            s_ = "; ".join(f"{k}: {v}" for k, v in s_.items()) if isinstance(s_, dict) else str(s_ or "")
            a(f"| {x.get('id')} | {clip(x.get('text') or x.get('question'), 160)} | {', '.join(ids_of(x.get('depends_on'))) or '-'} | "
              f"{x.get('order', '')} | {clip(s_, 200)} | {x.get('status', '')} | {', '.join(x.get('evidence_rows', []))} |")
        a("")
        for x in prof["subquestions"]:
            if x.get("answer"):
                a(f"- **{x.get('id')}**: {x['answer']}")
        a("")
    if profile == "sr" and prof.get("search_plan"):
        a("## Question structure and search strings\n")
        qs = prof["search_plan"].get("question_structure")
        if qs:
            a("```\n" + json.dumps(qs, ensure_ascii=False, indent=1)[:2500] + "\n```")
        for s_ in as_list(prof["search_plan"].get("search_strings"), "items"):
            if isinstance(s_, dict):
                a(f"- **{s_.get('database', '')}** `{s_.get('string') or s_.get('query')}` | fields: {s_.get('fields', '')} | "
                  f"limits: {s_.get('limits', '')} | intent: {s_.get('intent', '')}")
            else:
                a(f"- `{s_}`")
        st_ = prof["search_plan"].get("string_test")
        if st_:
            a(f"\nString test (offline, {st_['method']}): included records retrieved by at least one string "
              f"{st_['recall_of_included']}.\n")
            for r_ in st_["per_string"]:
                a(f"- {r_['database']}: matched {r_['matched_count']} records; included missed: "
                  f"{', '.join(r_['included_missed']) or 'none'}" + (f"; parse error: {r_['error']}" if r_['error'] else ""))
        lv_ = prof["search_plan"].get("live_execution")
        if lv_:
            a("\nLive execution (rk_live.py, once; reproducibility record, not evidence):\n")
            for r_ in lv_["runs"]:
                a(f"- {r_.get('database')}: {r_.get('status')}" + (f"; hits {r_['hits']}; supplied records in first page "
                  f"{r_.get('supplied_records_in_first_page')}" if r_.get("hits") is not None else "") + f"; {r_.get('run_at_utc', '')}")
        sr_ = prof["search_plan"].get("search_record")
        if sr_:
            a(f"\nSearch record: run {sr_['run_date_utc']}; databases {', '.join(sr_['databases'])}; "
              f"{sr_['records_supplied']} records supplied; executed live: {sr_['executed_live']}.")
        a("")
    if prof.get("_search_runs"):
        sids = [x for x in C.docs if C.dmeta[x]["kind"] != "record_abstract"] + [x for x in C.docs if C.dmeta[x]["kind"] == "record_abstract"]
        a("## Search execution: coverage matrix\n")
        a("Paragraph hits per source for each planned query, run by `rk_find.py --plan` over the supplied material "
          "(empty cell = source outside the query's scope; full log in search_coverage.csv and tool_log.json).\n")
        a("| query | " + " | ".join(sids) + " | total |\n|-|" + "-|" * len(sids) + "-|")
        for r in prof["_search_runs"]:
            hb = r.get("hits_by_source") or {}
            a(f"| {r.get('id')} `{clip(r.get('query'), 50)}` | " + " | ".join(str(hb[x]) if x in hb else "" for x in sids) +
              f" | {r.get('total_hits')} |")
        a("")
    if crit or decisions:
        a("## Eligibility criteria and screening\n")
        for c in crit:
            if isinstance(c, dict):
                a(f"- **{c.get('id')}** ({c.get('type', '')}): {c.get('text') or c.get('criterion')}" + (f" [basis: {c['basis']}]" if c.get("basis") else ""))
        fl = prisma(C, decisions, crit)
        if fl:
            a(f"\nFlow (computed): {json.dumps(fl, ensure_ascii=False)}\n")
        reg_ = jload(C.work / "protocol_registration.json", {})
        if reg_:
            a(f"Protocol registration: criteria {reg_.get('version')} frozen at {reg_.get('registered_at_utc')} "
              f"(sha256 {reg_.get('sha256')}) before screening; changes found by the diff are listed in result.json "
              "(protocol_registration.changes).\n")
        a("Second screener: rk_finalize.py re-screens every record with fixed metadata rules; agreement and rule per "
          "record are in screening_log.csv (screener_2_rule, agreement).\n")
        a("| record/source | stage 1 | final | criterion | reason |\n|-|-|-|-|-|")
        for d in decisions:
            a(f"| {d.get('id') or d.get('record')} {('(' + str(d.get('source')) + ')') if d.get('source') else ''} | {d.get('stage1', '')} | "
              f"{d.get('stage2') or d.get('final') or d.get('decision') or ''} | {', '.join(ids_of(d.get('criterion') or d.get('criteria')))} | "
              f"{clip(d.get('reason') or d.get('rationale'), 200)} |")
        a("")
    if prof.get("quality"):
        a("## Quality appraisal\n")
        for q in prof["quality"]:
            dm = "; ".join(f"{x.get('domain')}: {x.get('judgement')}" + (f" ({x.get('score')}/2)" if x.get("score") not in (None, "") else "") + (f" [{cites(x.get('evidence'))}]" if x.get("evidence") else
                                                                         (f" [{x.get('basis')}]" if x.get("basis") else ""))
                           for x in as_list(q.get("domains"), "items") if isinstance(x, dict))
            scs = q.get("score") or {}
            a(f"- **{q.get('source')}** ({q.get('tool', '')}): overall **{q.get('overall')}**" +
              (f", score {scs.get('points')} = {scs.get('percent')} % -> {scs.get('grade')}" if scs else "") + f". {dm}. Effect on synthesis: {q.get('effect_on_synthesis', '')}")
        a("")
    if profile == "trend" and prof.get("trend"):
        t = prof["trend"]
        a("## Time distribution (computed from the records)\n")
        a(f"Unit: {t['unit_of_count']}. Year basis: {t['year_basis']}. Span: {t['span']}. " + (t.get("small_n_warning") or ""))
        th = t["themes"]
        a("\n| year | studies | cumulative | " + " | ".join(th) + " | ids |\n|" + "-|" * (4 + len(th)))
        for r in t["year_table"]:
            a(f"| {r['year']} | {r['studies']} | {r['cumulative']} | " + " | ".join(str(r.get(x, 0)) for x in th) + f" | {' '.join(r['ids'])} |")
        if t["missing_year"]:
            a(f"\nNo year (excluded from counts): {', '.join(t['missing_year'])}")
        if t.get("excluded_by_screening"):
            a(f"\nExcluded by screening (not counted): {', '.join(t['excluded_by_screening'])}")
        a("")
    if prof.get("stages"):
        a("## Stages, evolution and representative work\n")
        for x in prof["stages"]:
            reps = "; ".join(f"{r.get('source')} ({r.get('criterion', '')}: {r.get('reason', '')})" if isinstance(r, dict) else str(r)
                             for r in as_list(x.get("representative"), "items"))
            a(f"- **{x.get('id', '')} {x.get('period', '')} {x.get('label', '')}**: {x.get('description') or x.get('summary') or ''} "
              f"Themes: {x.get('themes', '')}. Drivers: {x.get('drivers', '')}. Representative: {reps}. Evidence: {cites(x.get('evidence'))}")
        for e in prof.get("evolution") or []:
            if isinstance(e, dict):
                a(f"- Evolution: **{e.get('event')}** {e.get('theme', '')} ({e.get('when', '')}): {e.get('why', '')} [{cites(e.get('evidence'))}]")
        a("")
    if prof.get("themes") and profile == "review":
        a("## Themes (derived from this corpus)\n")
        for t in prof["themes"]:
            a(f"- **{t.get('id', '')} {t.get('name', '')}**: basis: {t.get('basis', '')}; sources: {', '.join(ids_of(t.get('sources')))}; "
              f"boundary: {t.get('boundary', '')}")
        a("")
    if prof.get("draft_text"):
        a("## Review draft\n\n" + prof["draft_text"]["text"] + "\n\n### References (sources cited in the draft)\n" +
          "\n".join(prof["draft_text"]["references"]) + "\n")
    if prof.get("comparison"):
        a("## Comparison with existing work\n")
        a("| source | task | method | data | metric | result | comparable | reason | evidence |\n|-|-|-|-|-|-|-|-|-|")
        for x in prof["comparison"]:
            a(f"| {x.get('source')} | {clip(x.get('task'), 80)} | {clip(x.get('method'), 80)} | {clip(x.get('data'), 70)} | "
              f"{clip(x.get('metric'), 50)} | {clip(x.get('result'), 90)} | {x.get('comparable', '')} | {clip(x.get('reason'), 90)} | {cites(x.get('evidence'))} |")
        a("")
    if prof.get("innovations"):
        a("## Innovation claims vs closest work\n")
        for x in prof["innovations"]:
            a(f"- **{x.get('id', '')}** ({x.get('type', '')}) {x.get('claim', '')} -> **{x.get('verdict', '')}**; closest: "
              f"{', '.join(ids_of(x.get('closest')))}. {x.get('reasoning') or x.get('boundary') or ''} [{cites(x.get('evidence'))}]")
        a("")
    if prof.get("feasibility"):
        a("## Feasibility premises\n")
        a("| premise | category | status | evidence / source | risk | mitigation |\n|-|-|-|-|-|-|")
        for x in prof["feasibility"]:
            a(f"| {clip(x.get('premise'), 140)} | {x.get('category', '')} | {x.get('status', '')} | "
              f"{cites(x.get('evidence')) or clip(x.get('basis'), 80)} | {clip(x.get('risk'), 100)} | {clip(x.get('mitigation'), 100)} |")
        if prof.get("verdict"):
            vd = prof["verdict"]
            if isinstance(vd, dict):
                a(f"\n**Verdict: {vd.get('decision', '')}** (confidence: {vd.get('confidence', '')})")
                for cnd in as_list(vd.get("conditions"), "items"):
                    a(f"- condition: {cnd}")
            else:
                a(f"\n**Verdict**: {vd}")
        a("")
    if claims:
        a("## Conclusions (each linked to evidence)\n")
        for c in claims:
            a(f"- **{c['id']}** [{c.get('label', 'fact')}; {c.get('strength', '')}] {c.get('text') or c.get('claim')} "
              f"-> {cites(c.get('evidence')) or 'no evidence'}" + (f" (scope: {c['scope']})" if c.get("scope") else ""))
        a("")
    if conflicts:
        a("## Conflicting evidence\n")
        for k in conflicts:
            a(f"- **{k['id']} {k.get('topic', '')}** ({k.get('status', '')})")
            for sd in as_list(k.get("sides"), "items"):
                if isinstance(sd, dict):
                    a(f"  - {sd.get('position', '')} [{cites(sd.get('evidence'))}]")
            a(f"  - Explanation: {k.get('explanation') or k.get('reason') or 'none given'}")
        a("")
    if gaps:
        a("## Research gaps (with the evidence gap behind each)\n")
        for g in gaps:
            ab = g.get("absence_check")
            gtxt = g.get("text") or g.get("gap") or g.get("statement") or g.get("description") or g.get("missing") or ""
            a(f"- **{g['id']}** ({g.get('kind', '')}) {gtxt} Basis: {g.get('basis', '')}" +
              (f" Absence search `{ab['regex']}` over {ab['sources_searched']} sources: {ab['hits']} hit(s)" +
               (f" ({g.get('hits_explained')})" if g.get("hits_explained") else "") if ab else "") +
              (f" [{cites(g.get('evidence'))}]" if g.get("evidence") else ""))
        a("")
    if unc["uncertainty"] or unc["exceptions"] or unc["cannot_determine"]:
        a("## Uncertainty, bias and exceptions\n")
        for x in unc["uncertainty"]:
            if isinstance(x, dict):
                lab = x.get("type") or x.get("kind") or x.get("category") or ""
                it = x.get("item") or x.get("source") or x.get("id") or ""
                dt = x.get("detail") or x.get("text") or x.get("description") or x.get("note") or \
                    "; ".join(f"{k}: {v}" for k, v in x.items() if k not in ("type", "kind", "category", "item", "source", "id"))
                a(f"- {lab}: {it} {dt}")
            else:
                a(f"- {x}")
        for x in unc["cannot_determine"]:
            a(f"- cannot determine: {x if not isinstance(x, dict) else json.dumps(x, ensure_ascii=False)}")
        for x in unc["exceptions"]:
            a(f"- exception {x.get('kind', '') if isinstance(x, dict) else ''}: {x.get('item', '') if isinstance(x, dict) else ''} "
              f"{x.get('detail', '') if isinstance(x, dict) else x} -> {x.get('action', '') if isinstance(x, dict) else ''}")
        a("")
    a("## Evidence matrix (per source)\n")
    a("| source | year | decision | reason | fields (value [anchor]) |\n|-|-|-|-|-|")
    for r in rows:
        f = "; ".join(f"{k}: {v}" for k, v in r["fields"].items())
        a(f"| {r['source']} {('(' + ','.join(r['records']) + ')') if r['records'] else ''} | {r['year'] or ''} | {r['decision']} | "
          f"{clip(r['reason'], 120)} | {clip(f, 600)} |")
    a("\n## Evidence rows\n")
    for e in ev.values():
        a(f"- **{e['id']}** {e['source']} {e['pid']} {'(verified)' if e['verified'] else '(NOT VERIFIED)'} "
          f"{e.get('field', '')}: {clip(e.get('value'), 160)} - \"{clip(e.get('quote'), 260)}\"")
    a("\n## How to re-run and check\n")
    a("Inputs: /input/case.json + the files under /input. Steps: rk_prepare.py (inventory, anchors) -> agent writes "
      "screening.json, evidence.json, synthesis.json -> rk_finalize.py (verification + this report). Every call is in "
      "tool_log.json; every quote is checked verbatim against the cited paragraph (verification.json). "
      "Facts come only from the supplied sources; labels: fact = stated by a source, inference = reasoning over cited "
      "rows, uncertain = cannot be decided from the sources.")
    return "\n".join(L_) + "\n"


def render_extras(out, ev, prof, profile, C):
    """Optional previews: evidence map PNG, year-count PNG (trend), report.pdf + page-1 PNG. Every step is guarded."""
    made, t0 = [], time.time()
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        srcs = sorted({e["source"] for e in ev.values()}, key=lambda s: C.docs.index(s) if s in C.docs else 99)
        keys = sorted({str(e.get("answers") or e.get("field") or "-") for e in ev.values()})[:14]
        if srcs and keys:
            col = {"increase": "#c0504d", "decrease": "#4f81bd", "no_effect": "#9e9e9e", "mixed": "#e3a72f"}
            fig, ax = plt.subplots(figsize=(1.2 + 0.75 * len(keys), 1.0 + 0.42 * len(srcs)))
            for i, s in enumerate(srcs):
                for j, k in enumerate(keys):
                    es = [e for e in ev.values() if e["source"] == s and str(e.get("answers") or e.get("field") or "-") == k]
                    if es:
                        ds = {str(e.get("direction") or "").lower() for e in es}
                        c = col.get(ds.pop(), "#7cb342") if len(ds) == 1 else col["mixed"]
                        ax.scatter(j, i, s=120 + 60 * len(es), c=c, edgecolors="black", linewidths=0.4)
                        ax.text(j, i, str(len(es)), ha="center", va="center", fontsize=7, color="white")
            ax.set_xticks(range(len(keys)))
            ax.set_xticklabels([k[:18] for k in keys], rotation=40, ha="right", fontsize=7)
            ax.set_yticks(range(len(srcs)))
            ax.set_yticklabels(srcs, fontsize=7)
            ax.invert_yaxis()
            ax.set_title("Evidence map: rows per source x question/theme (colour = direction)", fontsize=8)
            ax.grid(alpha=0.3)
            fig.tight_layout()
            fig.savefig(out / "evidence_map.png", dpi=130)
            plt.close(fig)
            made.append("evidence_map.png")
        tr = prof.get("trend")
        if profile == "trend" and tr and tr.get("year_table"):
            rows = tr["year_table"]
            fig, ax = plt.subplots(figsize=(6, 3))
            ys = [r["year"] for r in rows]
            bottom = [0] * len(rows)
            for t_ in tr["themes"][:8] or ["studies"]:
                vals = [r.get(t_, r["studies"] if t_ == "studies" else 0) for r in rows]
                ax.bar(ys, vals, bottom=bottom, label=t_[:24])
                bottom = [b + v for b, v in zip(bottom, vals)]
            ax.set_xlabel("year (" + str(tr.get("year_basis", ""))[:40] + ")", fontsize=7)
            ax.set_ylabel("studies (theme assignments)", fontsize=7)
            ax.legend(fontsize=6)
            ax.set_title(f"Corpus studies per year (n={tr['studies_with_year']}; corpus description, not field trend)", fontsize=8)
            fig.tight_layout()
            fig.savefig(out / "year_counts.png", dpi=130)
            plt.close(fig)
            made.append("year_counts.png")
    except Exception as e:  # matplotlib missing or failed
        made.append(f"(figures skipped: {type(e).__name__})")
    try:
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice and time.time() - t0 < 20:
            subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out), str(out / "report.html")],
                           capture_output=True, timeout=45)
        if (out / "report.pdf").is_file():
            made.append("report.pdf")
            if shutil.which("pdftoppm"):
                subprocess.run(["pdftoppm", "-png", "-r", "60", "-f", "1", "-l", "1", str(out / "report.pdf"),
                                str(out / "report_page1")], capture_output=True, timeout=20)
                pp = sorted(out.glob("report_page1*.png"))
                if pp:
                    pp[0].rename(out / "report_page1.png")
                    made.append("report_page1.png")
    except Exception as e:
        made.append(f"(pdf skipped: {type(e).__name__})")
    return [m for m in made if not m.startswith("(")]


def write_html(path, md):
    try:
        if shutil.which("pandoc"):
            r = subprocess.run(["pandoc", "-f", "gfm", "-t", "html", "-s", "--metadata", "title=Research report", "-o", str(path)],
                               input=md, text=True, capture_output=True, timeout=30)
            if r.returncode == 0:
                return
    except Exception:
        pass
    path.write_text("<!doctype html><meta charset='utf-8'><title>Research report</title><pre style='white-space:pre-wrap'>"
                    + html.escape(md) + "</pre>", encoding="utf-8")


if __name__ == "__main__":
    _a = [x for x in sys.argv]
    if "--out" in _a:
        C_OUT[0] = _a[_a.index("--out") + 1]
    main()
