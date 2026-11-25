#!/usr/bin/env python3
"""Step 4: validate verdict files against the source text and write the deliverables. Safe to run at any time.

  finalize.py            validate /app/work/verdicts/*.json, print ERRORS/WARNINGS, write /app/output/*
  finalize.py --quiet    same, minimal printing (used for the skeleton)

Checks (deterministic, no model):
  * every evidence quote is located in the cited paragraph: verbatim / verbatim after normalisation / NOT FOUND
    (a quote found in another paragraph gets its pid corrected and the correction logged);
  * sentence number and page are recomputed from the source, so locations are exact;
  * verdict gates: supported needs a located supporting quote; contradicted needs a located contradicting quote;
    insufficient_evidence needs a 'searched' note; numbers in a supported sub-judgement must appear in its evidence;
  * the claim verdict is recomputed from sub-judgements with the aggregation rule (SKILL.md, "Verdict rules");
  * evidence of opposite stance from different sources is listed as a conflict with both locations.
Outputs: result.json (all output_contract keys + case_id), evidence_cards.md, evidence_cards.csv, verification_checks.json.
"""
import csv
import difflib
import glob
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from evlib import (INPUT, WORK, OUTPUT, CORPUS, CLAIMS, VERDICT_DIR, VERDICTS, SUBCLAIM_TYPES, load_json, save_json,  # noqa: E402
                   norm_verdict, norm_ws, norm_alnum, split_sentences, numbers_in, num_variants)

QUIET = "--quiet" in sys.argv
DEFS = {
    "supported": "The located passage(s) entail every element of the (sub-)claim: subject, direction, comparator, magnitude "
                 "(within stated rounding), population/conditions, significance and certainty.",
    "partially_supported": "Part of the claim is entailed but another part is missing, narrower, weaker (e.g. association "
                           "vs causation, hedged vs certain), approximated, or contradicted; or sources conflict.",
    "contradicted": "The source explicitly reports the opposite, a different value for the same quantity under the same "
                    "condition, or non-significance where significance is claimed.",
    "insufficient_evidence": "The supplied sources do not report it (silent, only topically related, extrapolation beyond "
                             "the tested scope, or material not supplied). Not the same as disproved.",
}


def locate(quote, para_text):
    """Return (status, start, end) of quote inside paragraph text."""
    q, t = norm_ws(quote), norm_ws(para_text)
    q = q.strip(" .\"'…").replace("...", "…")
    if not q:
        return "empty", -1, -1
    parts = [x.strip() for x in q.split("…") if x.strip()]
    if len(parts) > 1:
        pos = []
        for part in parts:
            st, a, b = locate(part, para_text)
            if st == "not_found":
                return "not_found", -1, -1
            pos.append((a, b))
        return "verbatim_elided", pos[0][0], pos[-1][1]
    i = t.find(q)
    if i >= 0:
        return "verbatim", i, i + len(q)
    i = t.lower().find(q.lower())
    if i >= 0:
        return "verbatim_case", i, i + len(q)
    qa, ta = norm_alnum(q), norm_alnum(t)
    if qa and qa in ta:
        # map back approximately via ratio of positions
        r = ta.find(qa) / max(1, len(ta))
        a = int(r * len(t))
        return "verbatim_normalised", a, min(len(t), a + len(q))
    return "not_found", -1, -1


def closest_sentence(quote, text):
    best, bs = 0.0, ""
    for a, b in split_sentences(text):
        s = text[a:b]
        r = difflib.SequenceMatcher(None, norm_ws(quote).lower(), norm_ws(s).lower()).ratio()
        if r > best:
            best, bs = r, s
    return best, norm_ws(bs)


def sentence_no(text, pos):
    t = norm_ws(text)
    spans = split_sentences(t)
    for i, (a, b) in enumerate(spans, 1):
        if a <= pos < b + 1:
            return i
    return None


def aggregate(subs):
    """Claim verdict from sub-judgements (SKILL.md 'Claim-level verdict'). Only core elements can make a claim
    (partially) supported; a supported background/premise element cannot rescue a contradicted core."""
    vs = [s["verdict"] for s in subs if s.get("verdict") in VERDICTS]
    if not vs:
        return None
    core = [s["verdict"] for s in subs if s.get("core", True) and s.get("verdict") in VERDICTS] or vs
    if all(v == "supported" for v in vs):
        return "supported"
    if all(v == "supported" for v in core):
        return "partially_supported"          # core holds, a background part fails
    if any(v in ("supported", "partially_supported") for v in core):
        return "partially_supported"
    if "contradicted" in core:
        return "contradicted"
    return "insufficient_evidence"


def main():
    t0 = time.time()
    case = load_json(os.path.join(INPUT, "case.json"), {}) or {}
    corpus = load_json(CORPUS, {"sources": [], "paragraphs": [], "skipped_files": [], "missing_sources": []})
    claims = (load_json(CLAIMS, {}) or {}).get("claims", [])
    paras = corpus.get("paragraphs", [])
    idx = {p["pid"]: p for p in paras}
    lower_idx = {k.lower(): k for k in idx}
    src_meta = {s["source_id"]: s for s in corpus.get("sources", [])}
    errors, warns, changes = [], [], []
    vfiles = {}
    for f in sorted(glob.glob(os.path.join(VERDICT_DIR, "*.json"))):
        v = load_json(f)
        if v is None:
            errors.append(f"{os.path.basename(f)}: invalid JSON, file ignored - rewrite it")
            continue
        items = v if isinstance(v, list) else v.get("claims") if isinstance(v, dict) and isinstance(v.get("claims"), list) else [v]
        for it in items:
            if isinstance(it, dict) and it.get("claim_id"):
                vfiles[str(it["claim_id"])] = it
    claim_ids = [c["claim_id"] for c in claims]
    for extra in vfiles:
        if extra not in claim_ids:
            warns.append(f"verdict file for unknown claim_id {extra} (known: {claim_ids[:12]})")

    out_claims, flat, uncertainties, csv_rows = [], [], [], []
    counts = {v: 0 for v in VERDICTS}
    counts["not_assessed"] = 0
    n_quotes = n_ok = 0
    for c in claims:
        cid = c["claim_id"]
        v = vfiles.get(cid)
        if not v:
            counts["not_assessed"] += 1
            out_claims.append({"claim_id": cid, "claim_text": c["text"], "verdict": "not_assessed",
                               "qualifier": "not assessed in this run (budget/time); human verification required",
                               "subclaims": []})
            uncertainties.append({"type": "not_assessed", "claim_id": cid, "detail": "claim not verified in this run",
                                  "human_check": "verify manually against the sources"})
            continue
        subs_in = v.get("subclaims") or []
        if not subs_in:
            subs_in = [{"id": f"{cid}.a", "text": c["text"], "type": v.get("type", "fact"), "verdict": v.get("verdict"),
                        "evidence": v.get("evidence", []), "rationale": v.get("rationale", "")}]
            warns.append(f"{cid}: no subclaims given; whole claim treated as one sub-judgement")
        subs = []
        for j, s in enumerate(subs_in, 1):
            sid = str(s.get("id") or f"{cid}.{chr(96 + j)}")
            verdict = norm_verdict(s.get("verdict"))
            if verdict is None:
                errors.append(f"{sid}: verdict '{s.get('verdict')}' not one of {VERDICTS}")
            stype = str(s.get("type") or "fact").lower()
            if stype not in SUBCLAIM_TYPES:
                warns.append(f"{sid}: type '{stype}' not in {SUBCLAIM_TYPES}")
            evs = []
            for e in s.get("evidence") or []:
                if isinstance(e, str):
                    e = {"quote": e}
                pid = str(e.get("pid") or e.get("paragraph_id") or "")
                quote = e.get("quote") or e.get("text") or ""
                stance = str(e.get("stance") or ("supports" if verdict in ("supported", "partially_supported") else
                                                 "contradicts" if verdict == "contradicted" else "context")).lower()
                n_quotes += 1
                p = idx.get(pid) or idx.get(lower_idx.get(pid.lower(), ""))
                status, a, b = ("no_pid", -1, -1)
                if p:
                    status, a, b = locate(quote, p["text"])
                if not p or status == "not_found":
                    hit = None
                    for q in paras:
                        st2, a2, b2 = locate(quote, q["text"])
                        if st2 != "not_found":
                            hit = (q, st2, a2, b2)
                            break
                    if hit:
                        changes.append(f"{sid}: pid {pid or '(none)'} -> {hit[0]['pid']} (quote found there)")
                        p, status, a, b = hit
                        pid = p["pid"]
                rec = {"source_id": p["source_id"] if p else e.get("source_id"), "pid": pid, "page": p.get("page") if p else None,
                       "section": (p.get("section") or "") if p else "", "sentence": None, "quote": norm_ws(quote),
                       "stance": stance, "quote_check": status}
                if p and status != "not_found":
                    n_ok += 1
                    sn = sentence_no(p["text"], a)
                    rec["sentence"] = f"s{sn}" if sn else None
                else:
                    if p:
                        r, best = closest_sentence(quote, p["text"])
                        rec["closest_source_text"] = best[:400]
                        errors.append(f"{sid}: quote not found in {pid} (closest sentence {r:.2f}: \"{best[:160]}\"). "
                                      f"Copy the exact words with search.py --show {pid}")
                    else:
                        errors.append(f"{sid}: pid '{pid}' unknown and quote not found anywhere: \"{quote[:120]}\"")
                evs.append(rec)
            located = [x for x in evs if x["quote_check"] not in ("not_found", "no_pid", "empty")]
            rationale = s.get("rationale") or ""
            if verdict in ("supported", "partially_supported") and not any(x["stance"].startswith("support") for x in located):
                errors.append(f"{sid}: verdict {verdict} but no located evidence with stance 'supports'")
            if verdict == "contradicted" and not any(x["stance"].startswith("contradict") for x in located):
                errors.append(f"{sid}: verdict contradicted but no located evidence with stance 'contradicts' "
                              f"(if the source is merely silent, use insufficient_evidence)")
            if verdict == "insufficient_evidence" and not (s.get("searched") or rationale):
                errors.append(f"{sid}: insufficient_evidence needs a 'searched' note (where/what you looked for)")
            if verdict == "supported":
                ev_text = " ".join(x["quote"] for x in located)
                for n in numbers_in(s.get("text") or ""):
                    if len(n.replace(".", "")) < 2 and "." not in n:
                        continue
                    if not any(re.search(r"(?<![\d.])" + re.escape(var) + r"(?![\d])", norm_ws(ev_text)) for var in num_variants(n)):
                        warns.append(f"{sid}: number {n} in a 'supported' sub-judgement does not appear in its quotes; "
                                     f"quote the sentence/table row that contains it, or change the verdict")
            sub = {"id": sid, "text": s.get("text") or "", "type": stype, "core": bool(s.get("core", True)),
                   "verdict": verdict, "evidence": evs, "rationale": rationale}
            if s.get("searched"):
                sub["searched"] = s["searched"]
            subs.append(sub)
            ev0 = located[0] if located else (evs[0] if evs else None)
            flat.append({"claim_id": cid, "subclaim_id": sid, "kind": stype, "statement": sub["text"], "verdict": verdict,
                         "evidence": " | ".join(f"\"{x['quote']}\"" for x in located) or "(no evidence located)",
                         "source_id": ev0["source_id"] if ev0 else None,
                         "location": "; ".join(f"{x['source_id']} {x['pid']}" + (f" p.{x['page']}" if x.get('page') else "")
                                               + (f" {x['sentence']}" if x.get('sentence') else "") for x in located) or None,
                         "rationale": rationale})
            for x in evs:
                csv_rows.append([cid, sid, stype, sub["text"], verdict, x["stance"], x["source_id"], x["pid"], x.get("page") or "",
                                 x.get("sentence") or "", x["quote"], x["quote_check"], rationale])
            if not evs:
                csv_rows.append([cid, sid, stype, sub["text"], verdict, "", "", "", "", "", "", "no_evidence", rationale])
            if verdict == "insufficient_evidence":
                uncertainties.append({"type": "not_reported_or_cannot_determine", "claim_id": cid, "subclaim_id": sid,
                                      "detail": sub["text"], "searched": s.get("searched") or rationale,
                                      "human_check": "confirm absence in figures/supplement not supplied as text"})
        # duplicate sub-judgements: near-identical text, or a sub-claim that restates the whole claim
        for a_i in range(len(subs)):
            for b_i in range(a_i + 1, len(subs)):
                ta, tb = norm_ws(subs[a_i]["text"]).lower(), norm_ws(subs[b_i]["text"]).lower()
                if ta and tb and difflib.SequenceMatcher(None, ta, tb).ratio() > 0.8:
                    warns.append(f"{subs[a_i]['id']} and {subs[b_i]['id']} look like the same sub-judgement; merge them")
        # internal inconsistencies inside one source (text vs table / abstract vs results / caption vs table)
        incons = []
        for k_i, inc in enumerate(v.get("inconsistencies") or [], 1):
            if not isinstance(inc, dict):
                continue
            sides = []
            for side in inc.get("sides") or []:
                pid_ = str(side.get("pid") or "")
                p_ = idx.get(pid_) or idx.get(lower_idx.get(pid_.lower(), ""))
                st_ = locate(side.get("quote") or "", p_["text"])[0] if p_ else "no_pid"
                if st_ in ("not_found", "no_pid", "empty"):
                    errors.append(f"{cid} inconsistency {k_i}: quote not located in {pid_ or '(no pid)'}")
                sides.append({"pid": pid_, "page": p_.get("page") if p_ else None, "quote": norm_ws(side.get("quote") or ""),
                              "quote_check": st_})
            if len(sides) < 2:
                warns.append(f"{cid} inconsistency {k_i}: give both sides (two quotes)")
            item = {"claim_id": cid, "description": inc.get("description") or "", "sides": sides,
                    "effect_on_verdict": inc.get("effect_on_verdict") or ""}
            srcs = {(idx.get(x["pid"]) or {}).get("source_id") for x in sides}
            if len(srcs - {None}) > 1:
                # two different sources: this is a cross-source conflict, not an internal inconsistency
                has_pair = any(str(e.get("stance", "")).startswith("contradict") for s_ in subs for e in s_["evidence"]) and \
                    any(str(e.get("stance", "")).startswith("support") for s_ in subs for e in s_["evidence"])
                if not v.get("conflicts") and not has_pair:
                    v.setdefault("conflicts", []).append({"description": item["description"], "sides": sides})
                changes.append(f"{cid}: inconsistency {k_i} spans two sources; listed as a source conflict instead")
                continue
            incons.append(item)
            uncertainties.append({"type": "internal_inconsistency", **item,
                                  "human_check": "check the original table/figure to decide which value is correct"})
        rule = aggregate(subs)
        given = norm_verdict(v.get("verdict"))
        final = given or rule
        if given and rule and given != rule:
            if v.get("override_reason"):
                changes.append(f"{cid}: claim verdict {given} kept over rule result {rule}: {v['override_reason']}")
            else:
                warns.append(f"{cid}: claim verdict {given} differs from aggregation rule ({rule}); "
                             f"set it to {rule} or add 'override_reason'")
        counts[final if final in counts else "not_assessed"] += 1
        conflicts = list(v.get("conflicts") or [])
        sup = [(s_["id"], x) for s_ in subs for x in s_["evidence"] if x["stance"].startswith("support") and x["quote_check"] != "not_found"]
        con = [(s_["id"], x) for s_ in subs for x in s_["evidence"] if x["stance"].startswith("contradict") and x["quote_check"] != "not_found"]
        for (sa, xa) in sup:
            for (sb, xb) in con:
                if sa == sb and xa["source_id"] != xb["source_id"]:
                    item = {"subclaim_id": sa, "auto_detected": True,
                            "side_supporting": {"source_id": xa["source_id"], "pid": xa["pid"], "quote": xa["quote"]},
                            "side_contradicting": {"source_id": xb["source_id"], "pid": xb["pid"], "quote": xb["quote"]}}
                    if not any(isinstance(k, dict) and k.get("subclaim_id") == sa and k.get("auto_detected") for k in conflicts):
                        conflicts.append(item)
        for k in conflicts:
            uncertainties.append({"type": "source_conflict", "claim_id": cid, "detail": k,
                                  "human_check": "compare study design, population and measures of both sides"})
        for lim in v.get("limitations") or []:
            if isinstance(lim, dict):
                if lim.get("pid") and not (idx.get(str(lim["pid"])) or lower_idx.get(str(lim["pid"]).lower())):
                    warns.append(f"{cid}: limitation cites unknown pid {lim['pid']}")
                uncertainties.append({"type": "limitation", "claim_id": cid, **lim})
            else:
                uncertainties.append({"type": "limitation", "claim_id": cid, "detail": lim})
        out_claims.append({"claim_id": cid, "claim_text": c["text"], "cited_sources": c.get("cited_sources"),
                           "verdict": final, "rule_verdict": rule, "qualifier": v.get("qualifier") or "",
                           "subclaims": subs, "conflicts": conflicts, "internal_inconsistencies": incons, "limitations": v.get("limitations") or [],
                           "corrected_claim": v.get("corrected_claim") or "",
                           "counter_evidence_check": v.get("counter_evidence_check") or ""})
        if final in ("supported", "partially_supported") and not v.get("counter_evidence_check"):
            warns.append(f"{cid}: add 'counter_evidence_check' (what you checked for contrary or limiting evidence and what you found)")
    for q in [x for x in csv_rows if x[11] in ("not_found", "no_pid")]:
        uncertainties.append({"type": "quote_unverified", "claim_id": q[0], "subclaim_id": q[1], "detail": q[10][:200],
                              "human_check": "quote could not be located in the source text"})
    for s in corpus.get("sources", []):
        if s.get("pages_without_text_layer"):
            uncertainties.append({"type": "no_text_layer", "source_id": s["source_id"],
                                  "detail": f"pages without text layer: {s['pages_without_text_layer']}; OCR used on {s.get('ocr_pages')}"})
        if s.get("availability") and "abstract" in str(s.get("availability")).lower():
            uncertainties.append({"type": "limitation", "source_id": s["source_id"],
                                  "detail": "abstract-only source: methods, effect sizes and caveats in the full text were not available"})
        if s.get("note"):
            uncertainties.append({"type": "source_note", "source_id": s["source_id"], "detail": s["note"]})
    for m in corpus.get("missing_sources", []):
        uncertainties.append({"type": "source_missing", "detail": m})

    if not paras or not claims:
        status = "input_error"
        reason = "no readable source text" if not paras else "no claims found in the input"
    elif counts["not_assessed"] == len(claims):
        status = "partial"
        reason = "skeleton only: no claim verified yet"
    elif counts["not_assessed"] or errors:
        status = "partial"
        reason = f"{counts['not_assessed']} claim(s) not assessed; {len(errors)} validation error(s)"
    elif counts["insufficient_evidence"] == len(claims):
        status = "insufficient_evidence"
        reason = "every claim lacks evidence in the supplied sources"
    else:
        status = "answered"
        reason = "every claim assessed; all quotes located in the sources"

    oc = case.get("output_contract") or {}
    os.makedirs(OUTPUT, exist_ok=True)
    result_main = {
        "task": "claim-level evidence verification (claim -> sub-judgements -> minimal evidence -> location -> verdict -> reason)",
        "verdict_scale": DEFS,
        "summary": {"n_claims": len(claims), **counts, "quotes_total": n_quotes, "quotes_located": n_ok},
        "review_effort": {
            "subjudgements": len(flat),
            "quotes_machine_verified": n_ok,
            "items_needing_human_check": sum(1 for u in uncertainties if u.get("human_check")),
            "seconds_since_ingest": round(time.time() - corpus.get("started_at", time.time())) if corpus.get("started_at") else None,
            "how_to_recheck": "each card gives source + paragraph id + page + sentence number; quotes were matched "
                              "verbatim by finalize.py, so a reviewer only opens the cited sentence, plus the items "
                              "listed in uncertainties with a human_check note",
        },
        "claim_verdicts": out_claims,
        "sources": [{k: s.get(k) for k in ("source_id", "file", "title", "doi", "authors", "year", "journal", "availability", "pages",
                                            "extraction", "n_paragraphs") if s.get(k) is not None} for s in corpus.get("sources", [])],
        "deliverables": {"evidence_cards_markdown": "/app/output/evidence_cards.md", "evidence_cards_csv": "/app/output/evidence_cards.csv",
                         "checks": "/app/output/verification_checks.json"},
    }
    result = {"case_id": case.get("case_id") or corpus.get("case_id"), "status": status, "status_reason": reason}
    known = {"result": result_main, "claims": flat, "uncertainties": uncertainties}
    for k in oc:
        if k in ("case_id", "status"):
            continue
        if k in known:
            result[k] = known[k]
        elif k in ("evidence_map", "evidence", "evidence_cards", "verdicts"):
            result[k] = flat
        elif k in ("deliverable", "report", "answer", "answers"):
            result[k] = result_main
        elif k in ("change_log", "log", "run_log"):
            result[k] = changes
        else:
            result[k] = result_main
    for k, val in known.items():
        result.setdefault(k, val)
    result["validation"] = {"errors": errors, "warnings": warns, "auto_corrections": changes,
                            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    result["method"] = ("Evidence verification: ingest.py (paragraph index), search.py (BM25 + number "
                        "matching candidates), model judgement per sub-claim under the SKILL.md verdict rules, finalize.py "
                        "(verbatim quote location, sentence/page recomputation, verdict gates, aggregation, conflict listing).")
    save_json(os.path.join(OUTPUT, "result.json"), result)
    save_json(os.path.join(OUTPUT, "verification_checks.json"), result["validation"] | {"summary": result_main["summary"]})
    with open(os.path.join(OUTPUT, "evidence_cards.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "subclaim_id", "type", "subclaim", "verdict", "stance", "source_id", "paragraph_id", "page",
                    "sentence", "quote", "quote_check", "rationale"])
        w.writerows(csv_rows)
    # card labels follow the language of the case instruction (Chinese instruction -> Chinese labels); verdict codes
    # stay as the four fixed English values, with the Chinese name beside them
    zh = bool(re.search(r"[\u4e00-\u9fff]", str((load_json(os.path.join(INPUT, "case.json"), {}) or {}).get("task_instruction") or "")))
    VZH = {"supported": "支持", "partially_supported": "部分支持", "contradicted": "矛盾/否定",
           "insufficient_evidence": "证据不足", "not_assessed": "未评估"}
    LB = ({"title": "证据卡片：案例", "status": "状态", "scale": "判定等级", "overview": "判定总览", "q": "限定判定",
           "reason": "理由", "searched": "已检索", "conflict": "来源冲突", "incons": "原文内部不一致", "lim": "限制",
           "counter": "反证检查", "corr": "证据实际支持的表述", "cols": "| 论断 | 判定 | 子判断 | 关键证据定位 | 限定说明 |"}
          if zh else
          {"title": "Evidence cards: case", "status": "Status", "scale": "Verdict scale", "overview": "Overview", "q": "Qualified verdict",
           "reason": "reason", "searched": "searched", "conflict": "conflict", "incons": "internal inconsistency", "lim": "limitation",
           "counter": "counter-evidence check", "corr": "wording the evidence supports",
           "cols": "| claim | verdict | sub-judgements | key evidence | qualifier |"})
    DEFS_ZH = {"supported": "所引段落蕴含（子）论断的全部要素：主体、方向、比较对象、量值（在原文舍入范围内）、人群/条件、显著性与确定程度。",
               "partially_supported": "论断的一部分被蕴含，另一部分缺失、更窄、更弱（如相关当因果、含糊当确定）、近似或被否定；或来源之间冲突。",
               "contradicted": "原文明确报告相反结果、同一条件下同一量的不同数值，或在论断称显著处报告不显著。",
               "insufficient_evidence": "所给材料未报告（未提及、仅主题相关、超出已测范围的外推或材料未提供）；不等于被否定。"}
    vlab = lambda v: f"{v} ({VZH.get(v, v)})" if zh else v
    RZH = {"no readable source text": "没有可读的来源文本", "no claims found in the input": "输入中未找到待核论断",
           "skeleton only: no claim verified yet": "仅骨架：尚未核验任何论断",
           "every claim lacks evidence in the supplied sources": "所有论断在所给材料中均缺乏证据",
           "every claim assessed; all quotes located in the sources": "所有论断均已判定；全部引文已在来源中定位"}
    reason_md = RZH.get(reason, reason) if zh else reason
    md = [f"# {LB['title']} {result['case_id']}", "", f"{LB['status']}: **{status}** ({reason_md})", "",
          f"{LB['scale']}: " + "; ".join(f"**{vlab(k)}**: {(DEFS_ZH if zh else DEFS).get(k, v)}" for k, v in DEFS.items()), "",
          f"## {LB['overview']}", "", LB["cols"], "|---|---|---|---|---|"]
    for oc_ in out_claims:   # one row per claim: verdict, sub-judgement verdicts, first located evidence per claim
        subs = oc_.get("subclaims", [])
        locs = []
        for s_ in subs:
            for x in s_.get("evidence", [])[:1]:
                locs.append(f"{x['pid']}" + (f" p.{x['page']}" if x.get('page') else "") + (f" {x['sentence']}" if x.get('sentence') else ""))
        cell = lambda t: str(t or "").replace("|", "/").replace("\n", " ")
        md.append(f"| {oc_['claim_id']} | **{vlab(oc_['verdict'])}** | " + cell(", ".join(f"{s_['id']} {s_['verdict']}" for s_ in subs))
                  + f" | {cell('; '.join(dict.fromkeys(locs)))} | {cell((oc_.get('qualifier') or '')[:160])} |")
    md.append("")
    for oc_ in out_claims:
        md.append(f"## {oc_['claim_id']}: {vlab(oc_['verdict'])}")
        md.append(f"> {oc_['claim_text']}")
        if oc_.get("qualifier"):
            md.append(f"\n{LB['q']}: {oc_['qualifier']}")
        for s in oc_.get("subclaims", []):
            md.append(f"\n- **{s['id']}** [{s['type']}] {s['text']} -> **{vlab(s['verdict'])}**")
            for x in s["evidence"]:
                md.append(f"  - {x['stance']}: {x['source_id']} {x['pid']}" + (f" p.{x['page']}" if x.get('page') else "")
                          + (f" {x['sentence']}" if x.get('sentence') else "") + f" ({x['quote_check']}): \"{x['quote']}\"")
            if s.get("rationale"):
                md.append(f"  - {LB['reason']}: {s['rationale']}")
            if s.get("searched"):
                md.append(f"  - {LB['searched']}: {s['searched']}")
        for k in oc_.get("conflicts") or []:
            md.append(f"- {LB['conflict']}: {k}")
        for inc in oc_.get("internal_inconsistencies") or []:
            md.append(f"- {LB['incons']}: {inc['description']} | " + " vs ".join(f"{x['pid']}: \"{x['quote']}\"" for x in inc['sides']))
        for lim in oc_.get("limitations") or []:
            if isinstance(lim, dict):
                lim = (lim.get("detail") or "") + (f" ({lim['pid']})" if lim.get("pid") else "")
            md.append(f"- {LB['lim']}: {lim}")
        if oc_.get("counter_evidence_check"):
            md.append(f"- {LB['counter']}: {oc_['counter_evidence_check']}")
        if oc_.get("corrected_claim"):
            md.append(f"- {LB['corr']}: {oc_['corrected_claim']}")
        md.append("")
    with open(os.path.join(OUTPUT, "evidence_cards.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    if QUIET:
        return
    print(f"status={status} ({reason}); claims={len(claims)} verdicts={ {k: v for k, v in counts.items() if v} } "
          f"quotes located {n_ok}/{n_quotes}  [{time.time() - t0:.1f}s]")
    for e in errors[:15]:
        print("ERROR:", e)
    for w_ in warns[:12]:
        print("WARN:", w_)
    for ch in changes[:8]:
        print("FIXED:", ch)
    if len(errors) > 15 or len(warns) > 12:
        print(f"... {len(errors)} errors / {len(warns)} warnings in total: see /app/output/verification_checks.json")
    if not errors and not warns:
        print("all checks passed")


if __name__ == "__main__":
    main()
