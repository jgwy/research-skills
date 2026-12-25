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
from outcome_review import ordered, review

KIT = "deep-research-evidence-kit 4.0.0"
OVERCLAIM_RE = re.compile(
    r"\b(?:proves|proved|proven|definitely|conclusively|unquestionably|indisputably|establishes beyond doubt|"
    r"guarantees|certainly proves)\b|证明了|毫无疑问|完全证实|确定无疑|彻底证明|铁证", re.I)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>;,)\]]+)")
ARXIV_RE = re.compile(r"\barXiv:\s*(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
PROVENANCE_ROLE_RE = re.compile(r"^(?:context|exclusion_reason|retraction_notice|duplicate_check|background_context|screening_provenance)$", re.I)
PROVENANCE_FIELD_RE = re.compile(r"(?:exclu|retract|duplicate|version_check|off_topic|background_context|screening|parse_error)", re.I)
UNIT_FAMILIES = [
    ("pct_vs_pp", re.compile(r"^(?:%|percent|pct)$", re.I), re.compile(r"^(?:pp|percentage[_ ]points?|pct[_ ]pts?)$", re.I)),
    ("energy_wh_vs_kwh", re.compile(r"^wh/kg", re.I), re.compile(r"^kwh/kg", re.I)),
    ("deg_uv_vs_mv", re.compile(r"^[uμ]v/h", re.I), re.compile(r"^mv/h", re.I)),
    ("curr_ma_vs_a", re.compile(r"^ma/cm2", re.I), re.compile(r"^a/cm2", re.I)),
    ("conc_mg_vs_g", re.compile(r"^mg/l", re.I), re.compile(r"^g/l", re.I)),
    ("eff_or_vs_rd", re.compile(r"^(?:or|odds[_ ]ratio)$", re.I), re.compile(r"^(?:rd|risk[_ ]diff(?:erence)?)$", re.I)),
    ("eff_rr_vs_rd", re.compile(r"^(?:rr|relative[_ ]risk)$", re.I), re.compile(r"^(?:rd|risk[_ ]diff(?:erence)?)$", re.I)),
]


def is_provenance_row(row):
    role = str(row.get("role") or "").strip()
    field = str(row.get("field") or "").strip()
    direc = str(row.get("direction") or "").strip().lower()
    note = str(row.get("note") or "")
    if PROVENANCE_ROLE_RE.search(role):
        return True
    if PROVENANCE_FIELD_RE.search(field) and direc in ("n/a", "", "none"):
        return True
    if direc in ("n/a", "", "none") and re.search(r"exclud|retract|duplicate|supersed|off[- ]topic|not_retriev|background only", note, re.I):
        return True
    return False


def check_unit_consistency(ev, issues):
    """Warn if rows sharing the same (answers, field) mix incompatible units without explicit separation."""
    groups = {}
    for e in ev.values():
        if is_provenance_row(e):
            continue
        u = str(e.get("unit") or "").strip()
        if not u:
            continue
        k = (str(e.get("answers") or "").strip(), str(e.get("field") or "").strip().lower())
        if k[0] or k[1]:
            groups.setdefault(k, []).append((e["id"], u))
    flagged = []
    for k, items in groups.items():
        if len(items) < 2:
            continue
        for fam, rx_a, rx_b in UNIT_FAMILIES:
            a_hits = [eid for eid, u in items if rx_a.search(u)]
            b_hits = [eid for eid, u in items if rx_b.search(u)]
            if a_hits and b_hits:
                flagged.append({"key": f"{k[0]}/{k[1]}", "family": fam, "a": a_hits, "b": b_hits})
                issues.append({"where": f"units {k[0]}/{k[1]}", "check": "unit_mismatch", "severity": "warn",
                               "problem": f"Incompatible units ({fam}) mixed in same field: {a_hits[:4]} vs {b_hits[:4]}. Convert via rk_calc.py or use separate field names."})
    return flagged


def grade_certainty(claim, c_links, c_conflicts, C, excluded_sources):
    """Deterministic GRADE-style certainty profile with transparent downgrades."""
    downgrades = []
    primary_links = [x for x in c_links if not x.get("is_provenance")]
    srcs = sorted({x["source"] for x in primary_links})
    if not primary_links:
        return "very_low", ["no_primary_evidence"]
    if len(srcs) < 2:
        downgrades.append("single_source")
    if any(C.dmeta.get(s, {}).get("kind") == "record_abstract" or any("preprint" in str(f).lower() for f in C.dmeta.get(s, {}).get("flags", [])) for s in srcs):
        downgrades.append("abstract_only_or_preprint")
    if any(x.get("strength") == "weak" for x in primary_links):
        downgrades.append("weak_design_or_small_n")
    if c_conflicts or str(claim.get("strength") or "").lower() == "contested":
        downgrades.append("inconsistency_conflict")
    if any(C.dmeta.get(s, {}).get("duplicate_or_version") or any("duplicate" in str(f).lower() or "overlap" in str(f).lower() for f in C.dmeta.get(s, {}).get("flags", [])) for s in srcs):
        downgrades.append("overlap_or_duplicate_risk")
    if any("review" in str(x.get("note") or "").lower() or "review" in str(x.get("field") or "").lower() for x in primary_links):
        downgrades.append("review_overlap_risk")
    scope_txt = str(claim.get("scope") or "").lower()
    if re.search(r"pilot|prelimin|single[- ](?:site|study|center|cohort|event)|small sample|abstract[- ]only", scope_txt):
        downgrades.append("indirectness_or_scope_limit")
    if any(x["source"] in excluded_sources for x in c_links):
        downgrades.append("references_excluded_context")
    n_major = sum(1 for d in downgrades if d in ("single_source", "inconsistency_conflict", "weak_design_or_small_n", "abstract_only_or_preprint"))
    st_w = str(claim.get("strength") or "").lower()
    if st_w == "insufficient" or str(claim.get("label") or "").lower() == "uncertain":
        grade = "very_low"
    elif n_major >= 2 or len(downgrades) >= 4:
        grade = "low"
    elif n_major == 1 or len(downgrades) >= 2:
        grade = "moderate"
    else:
        grade = "high"
    return grade, downgrades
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
        return [p.strip() for p in re.split(r"\s*(?:\.\.\.|…)\s*", q) if p.strip()] or ([q] if q else [])

    def matches(self, d, quote):
        fragments = self.parts(quote)
        if not fragments or sum(map(len,fragments)) < 6:
            return []
        return [pid for pid,text in self.norm.get(d,[]) if ordered(text,fragments)]

    def locate(self, d, quote):
        hits = self.matches(d, quote)
        return hits[0] if len(hits)==1 else None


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
    if u and ordered(L.norm(u["text"]),ps):
        return True, u["id"], u["text"]
    hits = C.matches(sid, quote)
    if len(hits)>1:
        issues.append({"where":where,"check":"anchor","severity":"error",
                       "problem":f"Ambiguous quotation in {sid}: {', '.join(hits[:8])}. Specify the correct passage and its context."})
        return False, pid, ""
    hit = hits[0] if hits else None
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
    explicit = {"研究产物":"research_product","研究结论":"research_product","运行状态":"status",
                "检索记录":"tool_log","证据链":"evidence_matrix","研究问题拆解":"subquestions",
                "research_product":"research_product","research_question":"problem",
                "subquestions":"subquestions","claim_evidence":"evidence_matrix","search_log":"tool_log"}
    if k in explicit:
        return explicit[k]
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


def check_delivered_passages(C, fields, issues):
    """Check the actual case passages independently of the internal evidence matrix (normalized, sign-preserving)."""
    checked = matched = 0

    def _norm_keep_sign(text):
        t = L.norm(text)
        t = re.sub(r"\s*[±]\s*", " ± ", t)
        t = re.sub(r"\s*\+/-\s*", " ± ", t)
        return " ".join(t.split())

    def visit(node, path):
        nonlocal checked, matched
        if isinstance(node, list):
            for i, item in enumerate(node):
                visit(item, f"{path}[{i}]")
        if not isinstance(node, dict):
            return
        source = node.get("source") or node.get("record") or node.get("source_id")
        anchor = node.get("anchor") or node.get("pid")
        quote = node.get("quote")
        if isinstance(source, str) and isinstance(anchor, str) and isinstance(quote, str):
            checked += 1
            sid = C.key(source)
            ps = [_norm_keep_sign(p) for p in C.parts(quote) if _norm_keep_sign(p)]
            hits = [u["id"] for u in C.units.get(sid, [])
                    if ps and ordered(_norm_keep_sign(u["text"]), ps)]
            if anchor in hits or any(h.lower() == anchor.lower() for h in hits):
                matched += 1
            else:
                hint = "Matching passages: " + ", ".join(hits[:5]) if hits else "Check the source, exact sign (+/-), and copy one contiguous passage."
                issues.append({"where": path, "check": "delivered_passage", "severity": "error",
                               "problem": f"The delivered quote does not occur at {source}:{anchor}. {hint}"})
        for k, v in node.items():
            visit(v, f"{path}.{k}")

    visit(fields, "result")
    return {"checked": checked, "matched": matched}


def _norm_doi_tok(d):
    return re.sub(r"[.,;:)\]]+$", "", str(d or "").strip().lower())


def check_fabrications(C, syn, custom, issues):
    """Flag any DOI or arXiv identifier in agent-written synthesis that does not appear anywhere in /input."""
    known_dois = {_norm_doi_tok(x) for x in (C.meta.get("known_dois") or [])}
    known_arxiv = {str(x).strip() for x in (C.meta.get("known_arxiv") or [])}
    if not known_dois and not known_arxiv:
        raw_all = " ".join(
            [json.dumps(C.meta.get("records") or [], ensure_ascii=False)] +
            [json.dumps(C.meta.get("catalog_meta") or [], ensure_ascii=False)] +
            [" ".join(u["text"] for u in us) for us in C.units.values()]
        )
        known_dois = {_norm_doi_tok(m.group(1)) for m in DOI_RE.finditer(raw_all)}
        known_arxiv = {m.group(1) for m in ARXIV_RE.finditer(raw_all)}
    blob = json.dumps({
        "summary": syn.get("summary") or "",
        "claims": syn.get("claims") or [],
        "conflicts": syn.get("conflicts") or [],
        "gaps": syn.get("gaps") or [],
        "uncertainty": syn.get("uncertainty") or [],
        "contract": custom or {},
    }, ensure_ascii=False)
    bad_dois = sorted({_norm_doi_tok(m.group(1)) for m in DOI_RE.finditer(blob)
                       if _norm_doi_tok(m.group(1)) not in known_dois})
    bad_ax = sorted({m.group(1) for m in ARXIV_RE.finditer(blob) if m.group(1) not in known_arxiv})
    for d_ in bad_dois[:6]:
        issues.append({"where": "synthesis", "check": "fabrication_guard", "severity": "error",
                       "problem": f"DOI '{d_}' does not appear in any /input source or record; remove or verify it."})
    for ax_ in bad_ax[:6]:
        issues.append({"where": "synthesis", "check": "fabrication_guard", "severity": "error",
                       "problem": f"arXiv:{ax_} does not appear in any /input source or record; remove or verify it."})
    return {"checked": True, "unverified_dois": bad_dois, "unverified_arxiv": bad_ax}


def check_overclaims(claims, issues):
    """Warn when strong causal/proof wording pairs with weak/contested/uncertain evidence."""
    flagged = []
    for c in claims:
        strength = str(c.get("strength") or "").lower()
        label = str(c.get("label") or "").lower()
        text = str(c.get("text") or c.get("claim") or "")
        if (strength in ("suggestive", "contested", "insufficient") or label == "uncertain") and OVERCLAIM_RE.search(text):
            # Ignore negated statements ("does not prove", "cannot prove", "not established", "未证明", "不能证明")
            if re.search(r"\b(?:not|never|cannot|no|fails? to|does not|do not|unsupported|without)\b.{0,30}" + OVERCLAIM_RE.pattern + r"|(?:未|不|未能|没有|无法|难以).{0,8}(?:证明|证实)", text, re.I):
                continue
            flagged.append(c.get("id"))
            issues.append({"where": str(c.get("id")), "check": "overclaim_guard", "severity": "warn",
                           "problem": f"Definitive wording paired with label={label or '-'} / strength={strength or '-'}; calibrate phrasing to match evidence."})
    return flagged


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
            vn = set(L.numbers_in(str(r["value"])))
            pn = set(L.numbers_in(ptxt))
            reversed_sign = [n for n in vn-pn if n not in ("0","-0") and (n[1:] if n.startswith('-') else '-'+n) in pn]
            if reversed_sign:
                row["verified"] = False
                issues.append({"where": eid, "check": "signed_quantity", "severity": "error",
                               "problem":f"Sign conflict with the cited source {sid}:{pid} for {reversed_sign[:4]}. Check orientation, use the source value and state any transformation separately."})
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
    def final_decision(d):
        v = str(d.get("final") or d.get("stage2") or d.get("full_text") or d.get("decision") or d.get("stage1") or "").lower()
        return v

    def dec_rank(d):
        fd = final_decision(d)
        if re.search(r"inclu", fd) and not re.search(r"exclu", fd):
            return 4
        if re.search(r"uncertain|unclear", fd):
            return 3
        if re.search(r"not_retriev", fd):
            return 2
        if re.search(r"exclu|reject", fd):
            return 1
        if re.search(r"dup|version", fd):
            return 0
        return -1

    dec_by = {}
    dec_by_src = {}
    for d in decisions:
        rec_keys = ids_of(d.get("id") or d.get("record") or d.get("record_id"))
        src_keys = ids_of(d.get("source"))
        for k in rec_keys:
            dec_by[k] = d
            ck = C.key(k)
            if ck not in dec_by or dec_rank(d) >= dec_rank(dec_by[ck]):
                dec_by[ck] = d
        for k in src_keys + rec_keys:
            ck = C.key(k)
            if k not in dec_by_src or dec_rank(d) > dec_rank(dec_by_src[k]):
                dec_by_src[k] = d
            if ck not in dec_by_src or dec_rank(d) > dec_rank(dec_by_src[ck]):
                dec_by_src[ck] = d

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
    # Load verified rk_calc.py outputs BEFORE checking claim numbers so derived values are recognized
    calcs_raw = jload(work / "calculations.json", {})
    calcs_list = calcs_raw.get("calculations") if isinstance(calcs_raw, dict) else (calcs_raw if isinstance(calcs_raw, list) else [])
    calcs = [x for x in (calcs_list or []) if isinstance(x, dict)]
    if not a.draft:
        ex_rows = sorted({e["id"] for e in ev.values()
                          if (C.key(e.get("source", "")) in excluded_sources or e.get("source") in excluded_sources)
                          and not is_provenance_row(e)},
                         key=lambda x: (len(x), x))
        if ex_rows:
            issues.append({"where": "evidence", "check": "screening", "severity": "warn",
                           "problem": f"rows {', '.join(ex_rows[:8])} come from a source screened out (exclude/not_retrievable/"
                                      "duplicate): mark provenance rows with role='exclusion_reason' or direction='n/a', or change decision"})
    unit_issues = check_unit_consistency(ev, issues) if not a.draft else []
    if not a.draft:
        miss_r = [r for r in C.records if r not in dec_by and r not in dec_by_src]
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
        used_ex = [x for x in c["evidence_verified"] if ev[x]["source"] in excluded_sources and not is_provenance_row(ev[x])]
        if used_ex and not re.search(r"exclu|context|contrast|retract|duplicate|supersed", str(c.get("note", "")) + str(c.get("text", "")), re.I):
            issues.append({"where": cid, "check": "screening", "severity": "warn",
                           "problem": f"cites evidence from excluded source(s) {sorted({ev[x]['source'] for x in used_ex})}"})
        primary_ev_ids = [x for x in c["evidence_verified"] if not is_provenance_row(ev[x])]
        srcs_c = {ev[x]["source"] for x in primary_ev_ids}
        if c["evidence_verified"] and not a.draft:  # numbers in a claim must come from cited rows OR linked rk_calc.py outputs
            pool = set()
            for x in ids_of(c.get("evidence")):
                if x in ev:
                    pool.update(L.numbers_in(str(ev[x].get("quote", "")) + " " + str(ev[x].get("value", ""))))
            ev_set = set(ids_of(c.get("evidence")))
            for cx in calcs:
                if cx.get("status") != "ok":
                    continue
                ce = set(ids_of(cx.get("evidence_ids")))
                if not ce or (ce & ev_set):
                    for fld_c in ("value", "low", "high", "diff", "combined_error", "se_if_inverse_variance"):
                        cv = cx.get(fld_c)
                        if isinstance(cv, (int, float)) and not isinstance(cv, bool):
                            pool.add(L.norm_num(str(cv)))
                            for nd_ in (1, 2, 3, 4):
                                pool.add(L.norm_num(f"{cv:.{nd_}f}"))
                        elif isinstance(cv, list):
                            for elem in cv:
                                if isinstance(elem, (int, float)) and not isinstance(elem, bool):
                                    pool.add(L.norm_num(str(elem)))
                                    for nd_ in (1, 2, 3, 4):
                                        pool.add(L.norm_num(f"{elem:.{nd_}f}"))
            stray = [n for n in L.numbers_in(str(c.get("text", ""))) if n not in pool and not re.fullmatch(r"[0-9]", n)
                     and not re.fullmatch(r"(19|20)\d\d", n)]
            if stray:
                issues.append({"where": cid, "check": "claims", "severity": "warn",
                               "problem": f"number(s) {stray[:4]} in the claim are not in its cited rows or linked calculations: cite the row/calc or use the cited value"})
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
    outcome = None
    if profile == 'deep' and not a.draft:
        outcome = review(C,claims,ev,sruns,excluded_sources,out,issues)
        prof['_files'] = prof.get('_files',[]) + ['outcome_review.csv']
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
        rec_decs = [dec_by[r] for r in dm.get("records", []) if r in dec_by]
        cand_decs = ([dec_by_src[sid]] if sid in dec_by_src else []) + rec_decs
        d = max(cand_decs, key=dec_rank) if cand_decs else None
        merged_dups = [str(x.get("id") or "") for x in rec_decs if x is not d and re.search(r"dup|version", final_decision(x))]
        evs = [e for e in ev.values() if e["source"] == sid]
        fields = {}
        for e in evs:
            f = str(e.get("field") or e.get("answers") or "evidence")
            fields.setdefault(f, []).append(f"{clip(e.get('value') or e.get('quote'), 160)} [{e['pid']}]")
        rsn_txt = (d or {}).get("reason") or (d or {}).get("rationale") or ""
        if merged_dups:
            rsn_txt = (rsn_txt + "; " if rsn_txt else "") + "merged duplicate record(s): " + ",".join(merged_dups)
        rows.append({"source": sid, "records": dm.get("records", []), **({"cite_as": dm["cite_as"]} if dm.get("cite_as") else {}),
                     "title": dm.get("title"), "year": dm.get("year"),
                     "doi": dm.get("doi"), "parse_status": dm.get("parse_status"),
                     "decision": final_decision(d) if d else "not_screened",
                     "criterion": (d or {}).get("criterion") or (d or {}).get("criteria"),
                     "reason": rsn_txt,
                     "merged_duplicates": merged_dups,
                     "fields": {k: " | ".join(v) for k, v in fields.items()},
                     "evidence_ids": [e["id"] for e in evs]})
    inc = [r for r in rows if re.search(r"inclu", str(r["decision"]))]
    if not a.draft:
        for r in inc:
            if not r["evidence_ids"]:
                issues.append({"where": r["source"], "check": "coverage", "severity": "warn",
                               "problem": "included source has no evidence row"})

    # Case-specific findings can contain different passages from the analyst's own notes.
    provided = syn.get("contract") if isinstance(syn.get("contract"), dict) else {}
    reserved = {"case_id", "status", "status_reason", "summary", "verification", "artifacts"}
    custom = {k: provided[k] for k, _ in contract_keys(case)
              if k not in reserved and k in provided and provided[k] is not None}
    passages = check_delivered_passages(C, custom, issues)
    fab = check_fabrications(C, syn, custom, issues) if not a.draft else {"checked": False, "unverified_dois": [], "unverified_arxiv": []}
    overclaims = check_overclaims(claims, issues) if not a.draft else []
    for cx in calcs:
        if cx.get("status") == "error" and not a.draft:
            issues.append({"where": str(cx.get("id")), "check": "calc", "severity": "warn",
                           "problem": f"calculation failed: {cx.get('error')}"})
        bad_e = [e_ for e_ in ids_of(cx.get("evidence_ids")) if e_ not in ev]
        if bad_e and not a.draft:
            issues.append({"where": str(cx.get("id")), "check": "calc", "severity": "warn",
                           "problem": f"calculation references unknown evidence id(s): {', '.join(bad_e)}"})
    run_mode = str(syn.get("mode") or C.meta.get("mode") or "offline_corpus")
    # Build claim-evidence traceability ledger with contradiction flags and confidence tiers
    conflict_by_ev = {}
    for k in conflicts:
        kid = str(k.get("id") or "")
        k_eids = set(ids_of(k.get("evidence")))
        for sd in as_list(k.get("sides"), "items"):
            if isinstance(sd, dict):
                k_eids.update(ids_of(sd.get("evidence")))
        for eid_ in k_eids:
            conflict_by_ev.setdefault(eid_, []).append(kid)
    claim_ledger = []
    for c in claims:
        c_eids = ids_of(c.get("evidence"))
        c_links = []
        c_conflicts = set()
        for eid_ in c_eids:
            if eid_ in ev:
                e_obj = ev[eid_]
                c_conflicts.update(conflict_by_ev.get(eid_, []))
                c_links.append({
                    "evidence_id": eid_, "source": e_obj["source"], "anchor": e_obj["pid"],
                    "field": e_obj.get("field", ""), "value": e_obj.get("value", ""),
                    "unit": e_obj.get("unit", ""), "direction": e_obj.get("direction", ""),
                    "strength": e_obj.get("strength", ""), "verified": bool(e_obj.get("verified")),
                    "is_provenance": is_provenance_row(e_obj),
                    "quote": e_obj.get("quote", ""),
                })
        # Map every non-trivial claim number to its exact evidence row or verified calculation
        num_trace = {}
        ev_set_c = set(c_eids)
        for num_tok in L.numbers_in(str(c.get("text") or c.get("claim") or "")):
            if re.fullmatch(r"[0-9]", num_tok) or re.fullmatch(r"(19|20)\d\d", num_tok):
                continue
            hit_ref = next((x["evidence_id"] for x in c_links if num_tok in L.numbers_in(str(x["quote"]) + " " + str(x["value"]))), None)
            if not hit_ref:
                for cx in calcs:
                    if cx.get("status") != "ok":
                        continue
                    ce = set(ids_of(cx.get("evidence_ids")))
                    if not ce or (ce & ev_set_c):
                        cvals = []
                        for fld_c in ("value", "low", "high", "diff", "combined_error", "se_if_inverse_variance"):
                            cv = cx.get(fld_c)
                            if isinstance(cv, (int, float)) and not isinstance(cv, bool):
                                cvals += [L.norm_num(str(cv))] + [L.norm_num(f"{cv:.{nd_}f}") for nd_ in (1, 2, 3, 4)]
                            elif isinstance(cv, list):
                                for elem in cv:
                                    if isinstance(elem, (int, float)) and not isinstance(elem, bool):
                                        cvals += [L.norm_num(str(elem))] + [L.norm_num(f"{elem:.{nd_}f}") for nd_ in (1, 2, 3, 4)]
                        if num_tok in cvals:
                            hit_ref = f"calc:{cx.get('id')}"
                            break
            num_trace[num_tok] = hit_ref or "orphan"
        grade, downgrades = grade_certainty(c, c_links, c_conflicts, C, excluded_sources)
        st_w = str(c.get("strength") or "").lower()
        lbl_w = str(c.get("label") or "").lower()
        conf_tier = ("abstained" if lbl_w == "uncertain" or st_w == "insufficient"
                     else "contested" if c_conflicts or st_w == "contested"
                     else "high" if grade == "high"
                     else "moderate" if grade == "moderate"
                     else "low")
        claim_ledger.append({
            "claim_id": c["id"], "subquestion": c.get("subquestion", ""),
            "text": c.get("text") or c.get("claim") or "", "label": lbl_w or "fact",
            "strength": st_w or "suggestive", "certainty_grade": grade,
            "downgrades": downgrades, "confidence_tier": conf_tier,
            "contradiction_flag": bool(c_conflicts or st_w == "contested"),
            "conflict_ids": sorted(c_conflicts), "scope": c.get("scope", ""),
            "overclaim_warning": c["id"] in overclaims, "numeric_trace": num_trace,
            "evidence_links": c_links,
        })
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
    ver = {"kit": KIT, "profile": profile, "mode": run_mode,
           "evidence_rows": len(ev), "evidence_verified": len(verified),
           "provenance_rows": sum(1 for e in ev.values() if is_provenance_row(e)),
           "delivered_passages": passages, "fabrication_guard": fab, "overclaim_warnings": len(overclaims),
           "unit_mismatch_warnings": len(unit_issues), "calculations": len(calcs),
           "claims": n_claims, "claims_with_verified_evidence": linked,
           "claim_link_rate": round(linked / n_claims, 3) if n_claims else None,
           "grade_summary": {g: sum(1 for x in claim_ledger if x.get("certainty_grade") == g) for g in ("high", "moderate", "low", "very_low")},
           "sources": len(C.docs), "records": len(C.records), "duplicate_pairs": len(C.meta.get("duplicate_pairs") or []),
           "screened": len(decisions), "errors": len(errs), "warnings": len(warns),
           "anchor_repairs": log, "absence_checks": absence,
           "issues": issues[:80], "checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    # ---------------- sections
    unc = {"conflicts": conflicts, "gaps": gaps,
           "uncertainty": as_list(syn.get("uncertainty"), "items"),
           "exceptions": as_list(syn.get("exceptions"), "items") + exceptions_from_corpus(C, syn),
           "cannot_determine": as_list(syn.get("cannot_determine"), "items"),
           "human_review": syn.get("human_review") or []}
    ev_list = [{k: v for k, v in e.items() if k in ("id", "source", "pid", "quote", "field", "value", "answers",
                                                      "direction", "strength", "verified", "note")} for e in ev.values()]
    sections = {
        "research_product": {"question": syn.get("question"), "summary": syn.get("summary"), "claims": claims,
                             **{k: v for k, v in prof.items() if k in ("problem", "verdict", "stages", "evolution", "themes", "draft_text")}},
        "evidence_matrix": {"per_source": rows, "evidence": ev_list},
        "uncertainty": unc,
        "screening": {"criteria": crit, "decisions": decisions, "flow": prisma(C, decisions)},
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
    for k, desc in contract_keys(case):
        if k in ("case_id", "status", "status_reason", "summary"):
            continue
        sec = section_for(k, desc)
        if k in custom:
            result[k] = custom[k]
            continue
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
        if sec not in used_sections and sec not in custom and sections.get(sec) not in (None, [], {}):
            result[sec] = sections[sec]
    if "tool_log" not in used_sections and "tool_log" not in custom:
        tl_raw = sections["tool_log"] if isinstance(sections["tool_log"], list) else []
        tl_compact = [{"step": x.get("step"), "tool": x.get("tool"),
                       "args": clip(json.dumps(x.get("args", {}), ensure_ascii=False), 120),
                       "result": clip(x.get("result", ""), 140)}
                      for x in tl_raw[:16] if isinstance(x, dict)]
        result["tool_log"] = {"file": "tool_log.json", "calls": len(tl_raw), "steps": tl_compact}
    result["verification"] = {k: v for k, v in ver.items() if k not in ("issues", "anchor_repairs")}
    extra_files = ["evidence_matrix.json", "claim_ledger.json"] + (["calculations.json"] if calcs else [])
    result["artifacts"] = ["result.json", "report.md", "report.html", "evidence_matrix.csv", "screening_log.csv",
                           "verification.json", "tool_log.json"] + extra_files + prof.get("_files", [])
    if outcome is not None:
        result['verification']['outcome_review'] = outcome
        ver['outcome_review'] = outcome
    blob = json.dumps(result, ensure_ascii=False, indent=1)
    if len(blob) > 95000 and "evidence_matrix" not in custom:
        for e in result.get("evidence_matrix", {}).get("evidence", []) if isinstance(result.get("evidence_matrix"), dict) else []:
            e["quote"] = clip(e.get("quote"), 160)
        blob = json.dumps(result, ensure_ascii=False, indent=1)
    global CONTRACT_KEYS
    CONTRACT_KEYS = {str(k) for k, _ in contract_keys(case)} | {"case_id", "status", "status_reason", "summary",
                                                                "verification", "artifacts"}
    def deliver():
        # Shorten supplementary reporting first. No verified passage may change after checking it.
        if not custom:
            return dump_result(compact_result(result))
        remaining = max(1, RESULT_CAP - len(dump_result(custom).encode("utf-8")))
        extra = compact_result({k: v for k, v in result.items() if k not in custom},
                               cap=remaining, keep=reserved)
        return dump_result({k: custom[k] if k in custom else extra[k] for k in result})

    blob = deliver()
    (out / "result.json").write_text(blob, encoding="utf-8")
    (out / "verification.json").write_text(json.dumps(ver, ensure_ascii=False, indent=1), encoding="utf-8")
    if (work / "tool_log.json").is_file():
        shutil.copy(work / "tool_log.json", out / "tool_log.json")
    with open(out / "evidence_matrix.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["evidence_id", "source", "anchor", "field", "value", "unit", "answers", "direction", "strength", "verified", "contradiction_flag", "quote"])
        for e in ev.values():
            w.writerow([e["id"], e["source"], e["pid"], e.get("field", ""), e.get("value", ""), e.get("unit", ""),
                        e.get("answers", ""), e.get("direction", ""), e.get("strength", ""), e["verified"],
                        bool(conflict_by_ev.get(e["id"])), e.get("quote", "")])
    (out / "evidence_matrix.json").write_text(json.dumps({"case_id": result.get("case_id"), "mode": run_mode,
                                                          "per_source": rows, "evidence": ev_list}, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "claim_ledger.json").write_text(json.dumps({"case_id": result.get("case_id"), "mode": run_mode,
                                                       "status": st, "claims": claim_ledger}, ensure_ascii=False, indent=1), encoding="utf-8")
    if calcs:
        (out / "calculations.json").write_text(json.dumps({"case_id": result.get("case_id"), "calculations": calcs}, ensure_ascii=False, indent=1), encoding="utf-8")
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
        w.writerow(["id", "source", "stage1", "stage2_or_decision", "criterion", "reason"])
        for d in decisions:
            w.writerow([d.get("id") or d.get("record"), d.get("source", ""), d.get("stage1", ""),
                        d.get("stage2") or d.get("decision") or d.get("final") or "", ";".join(ids_of(d.get("criterion") or d.get("criteria"))),
                        d.get("reason") or d.get("rationale") or ""])
    md = render_md(result, syn, claims, conflicts, gaps, unc, rows, ev, prof, crit, decisions, C, ver, profile, calcs, claim_ledger)
    if outcome and outcome['unresolved_claims']:
        md += '\n\n## Source coverage requiring review\n\n'
        md += 'Recheck the following claims against the candidate passages in outcome_review.csv: ' + ', '.join(outcome['unresolved_claims']) + '.\n'
        for c in claims:
            if c['id'] in outcome['unresolved_claims']:
                md += '- '+str(c['id'])+' — '+', '.join(c['scope_review']['candidate_anchors'])+'\n'
    (out / "report.md").write_text(md, encoding="utf-8")
    write_html(out / "report.html", md)
    rendered = render_extras(out, ev, prof, profile, C) if a.render and not a.draft else []
    sanitize_text_outputs(str(out))
    if rendered:
        result["artifacts"] += rendered
        (out / "result.json").write_text(deliver(), encoding="utf-8")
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
RESULT_CAP = 65000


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
            r[k] = {kk: vv for kk, vv in v.items() if not isinstance(vv, (list, dict)) or kk == "delivered_passages"}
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


def _dec_bucket(d):
    fd = str(d.get("final") or d.get("stage2") or d.get("full_text") or d.get("decision") or d.get("stage1") or "").lower()
    crit_s = str(d.get("criterion") or d.get("criteria") or "").lower()
    if re.search(r"inclu", fd) and not re.search(r"exclu", fd):
        return "include"
    if re.search(r"dup|version", fd) or "ec-dup" in crit_s:
        return "duplicate"
    if re.search(r"not_retriev", fd):
        return "not_retrievable"
    if re.search(r"uncertain|unclear", fd):
        return "uncertain"
    if re.search(r"exclu|reject", fd):
        return "exclude"
    return "other"


def _bucket_rank(b):
    return {"include": 4, "uncertain": 3, "not_retrievable": 2, "exclude": 1, "duplicate": 0, "other": -1}.get(b, -1)


def prisma(C, decisions):
    """Exact reconciled PRISMA accounting separating bibliographic records from full-text sources."""
    recs = C.meta.get("records", [])
    cat = C.meta.get("catalog_meta", [])
    dup_pairs = C.meta.get("duplicate_pairs", [])
    rec_ids = {str(r.get("rid") or r.get("id")) for r in recs if isinstance(r, dict)}
    by_rec = {}
    standalone = {}
    for d in decisions:
        if not isinstance(d, dict):
            continue
        did = str(d.get("id") or d.get("record") or d.get("record_id") or "")
        b = _dec_bucket(d)
        if did in rec_ids or (not rec_ids and did):
            if did not in by_rec or _bucket_rank(b) > _bucket_rank(by_rec[did][0]):
                by_rec[did] = (b, d)
        else:
            if did and (did not in standalone or _bucket_rank(b) > _bucket_rank(standalone[did][0])):
                standalone[did] = (b, d)
    n_id = len(rec_ids) if rec_ids else (len(cat) or len(by_rec))
    r_inc = sum(1 for b, _ in by_rec.values() if b == "include")
    r_dup = sum(1 for b, _ in by_rec.values() if b == "duplicate")
    r_exc = sum(1 for b, _ in by_rec.values() if b == "exclude")
    r_nr = sum(1 for b, _ in by_rec.values() if b == "not_retrievable")
    r_unc = sum(1 for b, _ in by_rec.values() if b == "uncertain")
    # Stage-1 counts over unique records (fallback transparently to final bucket when stage1 omitted)
    s1_inc, s1_exc = 0, 0
    for b, d in by_rec.values():
        s1_raw = str(d.get("stage1") or "").lower()
        if "inclu" in s1_raw and "exclu" not in s1_raw:
            s1_inc += 1
        elif "exclu" in s1_raw or "dup" in s1_raw:
            s1_exc += 1
        elif b in ("include", "uncertain", "not_retrievable"):
            s1_inc += 1
        elif b in ("exclude", "duplicate"):
            s1_exc += 1
    # Unique source-level counts (highest-priority decision per source across its records)
    src_best = {}
    for d in decisions:
        if not isinstance(d, dict):
            continue
        b = _dec_bucket(d)
        for s_ in ids_of(d.get("source")):
            sk = C.key(s_)
            if sk in C.docs:
                if sk not in src_best or _bucket_rank(b) > _bucket_rank(src_best[sk]):
                    src_best[sk] = b
    u_src_inc = sum(1 for b in src_best.values() if b == "include")
    u_src_exc = sum(1 for b in src_best.values() if b in ("exclude", "duplicate", "not_retrievable"))
    reconciles = (r_inc + r_dup + r_exc + r_nr + r_unc == n_id) if by_rec else False
    return {
        "records_identified": n_id,
        "catalog_rows": len(cat),
        "sources_with_text": sum(1 for d in C.meta.get("docs", []) if d["kind"] != "record_abstract"),
        "duplicates_or_versions": max(r_dup, len(dup_pairs)),
        "duplicate_pairs": [p.get("pair") for p in dup_pairs[:10]],
        "records_screened": len(by_rec),
        "stage1_include": s1_inc,
        "stage1_exclude": s1_exc,
        "records_included": r_inc,
        "records_duplicate_merged": r_dup,
        "records_excluded": r_exc,
        "records_not_retrievable": r_nr,
        "records_uncertain": r_unc,
        "standalone_sources_decided": len(standalone),
        "unique_included_sources": u_src_inc,
        "unique_excluded_sources": u_src_exc,
        "final_include": r_inc,
        "final_exclude": r_exc + r_dup + r_nr,
        "final_uncertain": r_unc,
        "reconciles": reconciles,
        "note": "reconciled per unique record (include > uncertain > not_retrievable > exclude > duplicate at source level); standalone source rows counted separately",
    }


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
        # Topological DAG wave grouping (prerequisite vs parallel queries)
        deps_map = {str(x.get("id")): [d_ for d_ in ids_of(x.get("depends_on")) if d_ in ids and d_ != str(x.get("id"))] for x in sq}
        waves, done_w, rem_w = [], set(), [str(x.get("id")) for x in sq]
        while rem_w:
            ready = [qid for qid in rem_w if all(d_ in done_w for d_ in deps_map.get(qid, []))]
            if not ready:
                waves.append(rem_w[:])
                break
            waves.append(ready)
            done_w.update(ready)
            rem_w = [qid for qid in rem_w if qid not in done_w]
        if len(sq) >= 3 and all(not deps_map.get(str(x.get("id"))) for x in sq) and len({str(x.get("parallel_group") or "") for x in sq}) <= 1 and not draft:
            issues.append({"where": "subquestions", "check": "dag", "severity": "warn",
                           "problem": "all subquestions have empty depends_on and no distinct parallel_group: annotate prerequisite vs parallel waves"})
        P["subquestions"] = sq
        P["dag_waves"] = [{"wave": wi + 1, "mode": "parallel" if len(w_) > 1 else "sequential",
                           "subquestions": w_,
                           "depends_on": sorted({d_ for qid in w_ for d_ in deps_map.get(qid, [])})}
                          for wi, w_ in enumerate(waves)]
        P["search_plan"] = [{"subquestion": x.get("id"), "order": x.get("order"), "parallel_group": x.get("parallel_group") or "",
                             "depends_on": x.get("depends_on") or [], "facets": x.get("facets") or {},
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
        # claim strength must agree with the appraisal of the studies it rests on; inclusion must meet every clause
        qa = {str(x.get("source")): str(x.get("overall") or "").lower() for x in q}
        for c in [c for c in as_list(syn.get("claims") or syn.get("findings"), "items") if isinstance(c, dict)]:
            if str(c.get("strength", "")).lower() != "established" or draft:
                continue
            srcs = {ev[x]["source"] for x in ids_of(c.get("evidence")) if x in ev}
            good = [x for x in srcs if re.search(r"^low|low risk|high quality|good", qa.get(x, ""))]
            if len(good) < 2:
                qa_desc = ", ".join("{}: {}".format(x, qa.get(x) or "not appraised") for x in sorted(srcs))
                issues.append({"where": str(c.get("id")), "check": "strength", "severity": "warn",
                               "problem": f"'established' but fewer than two cited studies are appraised low risk/high quality "
                                          f"({qa_desc}): use suggestive"})
        for d in decisions:
            fd = str(d.get("final") or d.get("stage2") or d.get("decision") or "").lower()
            txt = " ".join(str(d.get(k) or "") for k in ("criterion", "criteria", "reason"))
            if re.search(r"inclu", fd) and not re.search(r"exclu", fd) and re.search(r"context|background|partial(ly)? meet", txt, re.I) \
                    and not draft:
                issues.append({"where": f"screening {d.get('id')}", "check": "screening", "severity": "warn",
                               "problem": "included as context/background: in a systematic review a study that fails an "
                                          "inclusion clause is excluded (cite the clause); mention it in the discussion only"})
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


def render_md(result, syn, claims, conflicts, gaps, unc, rows, ev, prof, crit, decisions, C, ver, profile, calcs=(), claim_ledger=()):
    def clip(t, n):  # table-safe clip (escaped pipes render as | in GFM)
        t = re.sub(r"\s+", " ", str(t if t is not None else "")).strip()
        t = t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " ..."
        return t.replace("|", "\\|")
    L_ = []
    a = L_.append
    a(f"# {clip(syn.get('title') or syn.get('question') or 'Evidence-linked research report', 200)}\n")
    a(f"case_id: `{result.get('case_id')}` | status: **{result['status']}** | mode: `{ver.get('mode', 'offline_corpus')}` | {ver['kit']} (`{profile}`)  ")
    a(f"Evidence verified verbatim: **{ver['evidence_verified']}/{ver['evidence_rows']}** | "
      f"Claims linked: **{ver['claims_with_verified_evidence']}/{ver['claims']}** | "
      f"Fabrication errors: **{len((ver.get('fabrication_guard') or {}).get('unverified_dois') or []) + len((ver.get('fabrication_guard') or {}).get('unverified_arxiv') or [])}** | "
      f"Duplicate/version pairs: **{ver.get('duplicate_pairs', 0)}** | "
      f"Open errors **{ver['errors']}**, warnings **{ver['warnings']}**.\n")
    delivered = ver["delivered_passages"]
    if delivered["checked"]:
        a(f"Passages in requested output fields matched at exact source labels: **{delivered['matched']}/{delivered['checked']}**.\n")
    a(f"> **Status reason:** {result['status_reason']}\n")
    gs = ver.get("grade_summary") or {}
    fab_n = len((ver.get("fabrication_guard") or {}).get("unverified_dois") or []) + len((ver.get("fabrication_guard") or {}).get("unverified_arxiv") or [])
    a("| metric | value |\n|-|-|")
    a(f"| Status / Mode | **{result['status']}** / `{ver.get('mode', 'offline_corpus')}` |")
    a(f"| Evidence Verified (incl. provenance) | **{ver['evidence_verified']}/{ver['evidence_rows']}** ({ver.get('provenance_rows', 0)} context/exclusion) |")
    a(f"| Claims Linked | **{ver['claims_with_verified_evidence']}/{ver['claims']}** |")
    a(f"| GRADE Certainty Counts | high={gs.get('high',0)}, mod={gs.get('moderate',0)}, low={gs.get('low',0)}, very_low={gs.get('very_low',0)} |")
    a(f"| Verified Calculations / Conflicts / Gaps | {ver.get('calculations', 0)} / {len(conflicts)} / {len(gaps)} |")
    a(f"| Integrity Guards | fab_errors={fab_n}, overclaims={ver.get('overclaim_warnings', 0)}, unit_warns={ver.get('unit_mismatch_warnings', 0)}, errors={ver['errors']}, warns={ver['warnings']} |")
    a("")
    if syn.get("summary"):
        a("## Executive Summary & Decision Boundary\n\n" + str(syn["summary"]) + "\n")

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
        dw = prof.get("dag_waves") or []
        if dw:
            a("### Search Execution DAG (Prerequisite vs Parallel Waves)\n")
            for w_ in dw:
                dep_s = (" (after " + ", ".join(w_["depends_on"]) + ")") if w_.get("depends_on") else " (entry wave)"
                a(f"- **Wave {w_['wave']}** [{w_['mode']}]{dep_s}: " + ", ".join(f"`{q}`" for q in w_["subquestions"]))
            a("")
        a("| id | sub-question | facets | depends on | grp/ord | search (query / scope / stop rule) | status | evidence |\n|-|-|-|-|-|-|-|-|")
        for x in prof["subquestions"]:
            s_ = x.get("search")
            s_ = "; ".join(f"{k}: {v}" for k, v in s_.items()) if isinstance(s_, dict) else str(s_ or "")
            fac = x.get("facets")
            fac_s = (", ".join(f"{fk}={fv}" for fk, fv in fac.items() if fv) if isinstance(fac, dict) else str(fac or "")) or "-"
            pg = str(x.get("parallel_group") or "-")
            ord_ = str(x.get("order") or "-")
            a(f"| {x.get('id')} | {clip(x.get('text') or x.get('question'), 150)} | {clip(fac_s, 90)} | {', '.join(ids_of(x.get('depends_on'))) or '-'} | "
              f"{pg}/{ord_} | {clip(s_, 180)} | {x.get('status', '')} | {', '.join(x.get('evidence_rows', []))} |")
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
        fl = result.get("screening", {}).get("flow") if isinstance(result.get("screening"), dict) else prisma(C, decisions)
        if fl:
            rec_ok = "YES" if fl.get("reconciles") else "check"
            dp_s = "; ".join("~".join(p) for p in (fl.get("duplicate_pairs") or [])) or "none"
            a("\n### PRISMA 2020 Reconciled Screening Flow\n")
            a("| stage / metric | count | note |\n|-|---:|-|")
            a(f"| Records identified | {fl.get('records_identified', 0)} | full-text sources={fl.get('sources_with_text', 0)}, catalog_rows={fl.get('catalog_rows', 0)} |")
            a(f"| Stage-1 included / excluded | {fl.get('stage1_include', 0)} / {fl.get('stage1_exclude', 0)} | per unique record |")
            a(f"| Final included records | {fl.get('records_included', 0)} | unique included sources={fl.get('unique_included_sources', 0)} |")
            a(f"| Duplicates / versions merged | {fl.get('records_duplicate_merged', 0)} | pairs: {dp_s} |")
            a(f"| Excluded / not retrievable / uncertain | {fl.get('records_excluded', 0)} / {fl.get('records_not_retrievable', 0)} / {fl.get('records_uncertain', 0)} | unique excluded sources={fl.get('unique_excluded_sources', 0)} |")
            a(f"| Reconciles (`inc+dup+exc+unret+unc == id`) | **{rec_ok}** | standalone source rows={fl.get('standalone_sources_decided', 0)} |")
            a("")
        a("| record/source | stage 1 | final | criterion | reason |\n|-|-|-|-|-|")
        for d in decisions:
            a(f"| {d.get('id') or d.get('record')} {('(' + str(d.get('source')) + ')') if d.get('source') else ''} | {d.get('stage1', '')} | "
              f"{d.get('stage2') or d.get('final') or d.get('decision') or ''} | {', '.join(ids_of(d.get('criterion') or d.get('criteria')))} | "
              f"{clip(d.get('reason') or d.get('rationale'), 200)} |")
        a("")
    if prof.get("quality"):
        a("## Quality appraisal\n")
        for q in prof["quality"]:
            dm = "; ".join(f"{x.get('domain')}: {x.get('judgement')}" + (f" [{cites(x.get('evidence'))}]" if x.get("evidence") else
                                                                         (f" [{x.get('basis')}]" if x.get("basis") else ""))
                           for x in as_list(q.get("domains"), "items") if isinstance(x, dict))
            a(f"- **{q.get('source')}** ({q.get('tool', '')}): overall **{q.get('overall')}**. {dm}. Effect on synthesis: {q.get('effect_on_synthesis', '')}")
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
    if calcs:
        a("## Verified Derived Calculations (rk_calc.py)\n")
        a("| id | op | formula | result | unit | evidence | assumptions |\n|-|-|-|-|-|-|-|")
        for cx in calcs:
            eids_c = ", ".join(ids_of(cx.get("evidence_ids"))) or "-"
            a(f"| {cx.get('id')} | {cx.get('op')} | `{clip(cx.get('formula'), 80)}` | **{cx.get('value')}** | {cx.get('unit','')} | {eids_c} | {clip(cx.get('assumptions'), 120)} |")
        a("")
    if claims:
        a("## Claim-Evidence Traceability & GRADE Certainty Ledger\n")
        a("| id | label | strength | GRADE | downgrades | conflict | statement | evidence (source anchor) | numeric trace |\n|-|-|-|-|-|-|-|-|-|")
        led_by = {x["claim_id"]: x for x in (claim_ledger or [])}
        for c in claims:
            lx = led_by.get(c["id"], {})
            cflag = (", ".join(lx.get("conflict_ids") or []) or "yes") if lx.get("contradiction_flag") else "no"
            dg = ", ".join(lx.get("downgrades") or []) or "none"
            nt = ", ".join(f"{k}->{v}" for k, v in list((lx.get("numeric_trace") or {}).items())[:5]) or "-"
            a(f"| {c['id']} | {c.get('label', 'fact')} | {c.get('strength', '')} | **{lx.get('certainty_grade', '')}** | {clip(dg, 60)} | {cflag} | "
              f"{clip(c.get('text') or c.get('claim'), 160)} | {cites(c.get('evidence')) or 'none'} | {clip(nt, 60)} |")
        a("")
        # Competing hypotheses & decision sensitivity table (explicit if supplied, else derived from conflicts/gaps/cannot_determine)
        hyps = as_list(syn.get("hypotheses") or syn.get("sensitivity"), "items")
        if hyps:
            a("## Competing Hypotheses & Decision Sensitivity\n")
            a("| hypothesis / scenario | supporting evidence | counter-evidence | decision flip / sensitivity |\n|-|-|-|-|")
            for h in hyps:
                if isinstance(h, dict):
                    a(f"| {clip(h.get('hypothesis') or h.get('scenario') or h.get('name'), 120)} | {cites(h.get('supporting') or h.get('support')) or clip(h.get('support_note'), 70)} | "
                      f"{cites(h.get('counter') or h.get('against')) or clip(h.get('counter_note'), 70)} | {clip(h.get('sensitivity') or h.get('flip_condition') or h.get('missing_test'), 140)} |")
            a("")
        elif conflicts or gaps or unc.get("cannot_determine"):
            a("## Decision Sensitivity & What Would Flip the Conclusion\n")
            a("| driver | current state | linked evidence | observation that resolves / flips decision |\n|-|-|-|-|")
            for k in conflicts[:4]:
                k_e = [eid for sd in as_list(k.get("sides"), "items") if isinstance(sd, dict) for eid in ids_of(sd.get("evidence"))]
                a(f"| Conflict {k['id']}: {clip(k.get('topic'), 70)} | {k.get('status', 'unresolved')} | {cites(k_e)} | {clip(k.get('explanation'), 120)} |")
            for g in gaps[:3]:
                a(f"| Gap {g['id']}: {clip(g.get('text'), 80)} | {g.get('kind', 'evidence_gap')} | absence check ({(g.get('absence_check') or {}).get('hits', 0)} hits) | new primary data targeting this missing condition |")
            a("")
        facts = [c for c in claims if str(c.get("label") or "fact").lower() == "fact"]
        infs = [c for c in claims if str(c.get("label") or "").lower() == "inference"]
        uncs = [c for c in claims if str(c.get("label") or "").lower() == "uncertain"]
        if facts:
            a("### Material Facts\n" + "\n".join(f"- **{c['id']}** [{c.get('strength','')}] {c.get('text') or c.get('claim')} -> {cites(c.get('evidence'))}" for c in facts) + "\n")
        if infs:
            a("### Reasoned Inferences\n" + "\n".join(f"- **{c['id']}** [{c.get('strength','')}] {c.get('text') or c.get('claim')} -> {cites(c.get('evidence'))}" for c in infs) + "\n")
        if uncs or unc.get("cannot_determine"):
            lines_u = [f"- **{c['id']}** [uncertain] {c.get('text') or c.get('claim')} -> {cites(c.get('evidence')) or 'insufficient evidence'}" for c in uncs]
            lines_u += [f"- **Cannot determine:** {x if not isinstance(x, dict) else json.dumps(x, ensure_ascii=False)}" for x in unc.get("cannot_determine", [])]
            a("### Cannot-Determine Boundaries\n" + "\n".join(lines_u) + "\n")
    if conflicts:
        a("## Conflicting evidence (side-by-side resolution)\n")
        a("| id | topic | status | side A (position & anchor) | side B (position & anchor) | methodological explanation |\n|-|-|-|-|-|-|")
        for k in conflicts:
            sides_k = [sd for sd in as_list(k.get("sides"), "items") if isinstance(sd, dict)]
            sa_txt = (f"{clip(sides_k[0].get('position', ''), 120)} [{cites(sides_k[0].get('evidence'))}]") if len(sides_k) >= 1 else "-"
            sb_txt = (f"{clip(sides_k[1].get('position', ''), 120)} [{cites(sides_k[1].get('evidence'))}]") if len(sides_k) >= 2 else "-"
            extra_s = ""
            if len(sides_k) > 2:
                extra_s = " | extra sides: " + "; ".join(f"{clip(sx.get('position',''), 60)} [{cites(sx.get('evidence'))}]" for sx in sides_k[2:])
            a(f"| {k['id']} | {clip(k.get('topic', ''), 90)} | {k.get('status', '')} | {sa_txt} | {sb_txt}{extra_s} | {clip(k.get('explanation') or k.get('reason') or 'unexplained', 180)} |")
        a("")
    # Bounded proposal / constraint scenarios (explicitly surfacing contract scenarios if supplied)
    scen_keys = [k_ for k_ in result if re.search(r"scenario|proposal|recommend|decision|boundary|constraint|sensitivity", k_, re.I)
                 and k_ not in ("status", "status_reason", "summary", "research_product", "verification", "artifacts") and result.get(k_)]
    if scen_keys:
        a("## Bounded Proposal & Constraint Scenarios\n")
        for sk_ in scen_keys[:3]:
            sv_ = result[sk_]
            if isinstance(sv_, dict):
                a(f"### `{sk_}`\n")
                for subk, subv in list(sv_.items())[:10]:
                    a(f"- **{subk}**: {clip(subv if isinstance(subv, str) else json.dumps(subv, ensure_ascii=False), 320)}")
                a("")
            elif isinstance(sv_, list):
                a(f"### `{sk_}`\n")
                for item in sv_[:8]:
                    if isinstance(item, dict):
                        head = item.get("observation") or item.get("hypothesis") or item.get("scenario") or item.get("name") or ""
                        body_parts = [f"{dk}: {dv}" for dk, dv in item.items() if dk not in ("observation", "hypothesis", "scenario", "name") and dv not in (None, "", [])]
                        a(f"- **{clip(head, 110)}**" + (f" — {clip('; '.join(body_parts), 260)}" if body_parts else ""))
                    else:
                        a(f"- {clip(item, 320)}")
                a("")
    if gaps:
        a("## Research gaps (with the evidence gap behind each)\n")
        for g in gaps:
            ab = g.get("absence_check")
            a(f"- **{g['id']}** ({g.get('kind', '')}) {g.get('text', '')} Basis: {g.get('basis', '')}" +
              (f" Absence search `{ab['regex']}` over {ab['sources_searched']} sources: {ab['hits']} hit(s)" +
               (f" ({g.get('hits_explained')})" if g.get("hits_explained") else "") if ab else "") +
              (f" [{cites(g.get('evidence'))}]" if g.get("evidence") else ""))
        a("")
    if unc["uncertainty"] or unc["exceptions"] or unc["cannot_determine"]:
        a("## Uncertainty, bias and exceptions\n")
        for x in unc["uncertainty"]:
            a(f"- {x.get('type', '') if isinstance(x, dict) else ''}: {x.get('item', '') if isinstance(x, dict) else ''} "
              f"{x.get('detail', '') if isinstance(x, dict) else x}")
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
    a("\n## Tool-Call Provenance & Reproducibility Ledger\n")
    tl_info = result.get("tool_log") if isinstance(result.get("tool_log"), dict) else {}
    tl_steps = tl_info.get("steps") or []
    if tl_steps:
        a("| step | tool | key arguments | result summary |\n|---:|-|-|-|")
        for st_ in tl_steps:
            a(f"| {st_.get('step', '')} | `{st_.get('tool', '')}` | `{clip(st_.get('args', ''), 95)}` | {clip(st_.get('result', ''), 120)} |")
        a(f"\nFull chronological log ({tl_info.get('calls', len(tl_steps))} recorded calls): `tool_log.json`.\n")
    a("Replay command sequence: `rk_prepare.py --profile deep --input /input --work /app/work --out /app/output` "
      "-> `rk_find.py --plan --work /app/work` -> `rk_calc.py /app/work/calc_spec.json --work /app/work` "
      "-> `rk_finalize.py --profile deep --work /app/work --out /app/output`. "
      "Quote verification & fabrication checks: `verification.json`; claim-to-evidence ledger: `claim_ledger.json`; "
      "coverage matrix: `search_coverage.csv`; screening audit: `screening_log.csv`.")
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
