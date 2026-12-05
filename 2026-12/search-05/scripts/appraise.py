#!/usr/bin/env python3
"""Evidence-anchored study quality appraisal (stdlib only).

  appraise.py index                 sentence index of every document (full text pages, or abstract-only records),
                                    study-design guess with evidence, sections found, checklist chosen
  appraise.py items --doc D01 [--item B1] [--k 3]
                                    checklist items for that document with candidate evidence sentences (ids)
  appraise.py show --doc D01 --sid D01-p3-s12 [--ctx 2]   sentence(s) with neighbours
  appraise.py grep --doc D01 'regex'                       matching sentences with ids
  appraise.py check                 verify every quote at its sentence id, recompute grades, write deliverables
                                    and /app/output/result.json (run after each appraised document)

Appraisal file per document: /app/work/appraisals/<DOC>.json (format in SKILL.md).
"""
import argparse
import csv
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srclib as S  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CL = S.load_json(os.path.join(HERE, "checklists.json"))
IDX = os.path.join(S.WORK, "sentindex.json")
APP = os.path.join(S.WORK, "appraisals")

DESIGN_RX = [
    ("systematic_review", r"systematic review|meta-analys|meta analys|prisma"),
    ("rct", r"randomi[sz]ed (?:[\w-]+ ){0,3}(?:trial|study)|randomly (assigned|allocated)|cluster[- ]randomi|\bRCT\b"),
    ("diagnostic", r"diagnostic accuracy|sensitivity and specificity|area under the (roc )?curve|\bAUC\b|reference standard|index test"),
    ("observational", r"\bcohort\b|case[- ]control|cross[- ]sectional|retrospective|prospective (study|observational)|registry|population-based|survey"),
    ("qualitative", r"semi-structured interview|focus group|thematic analysis|qualitative (study|research|interview)"),
    ("case_report", r"case report|we report a case|year-old (man|woman|patient)|case series"),
    ("computational", r"simulation|machine learning|deep learning|neural network|density functional|molecular dynamics|we (propose|develop) a (model|method|framework|algorithm)|benchmark"),
    ("experimental_lab", r"in vitro|in vivo|mice|rats|cell line|specimen|samples were|we synthesi[sz]ed|was measured|experiment"),
]
SECTION_RX = re.compile(r"^\s*#*\s*(?:\d+(?:\.\d+)*\.?\s+)?(abstract|introduction|background|methods?|materials and methods|methodology|experimental( section| procedures)?|"
                        r"results?|results and discussion|discussion|conclusions?|limitations?|strengths and limitations|funding|acknowledg(e)?ments?|"
                        r"conflicts? of interest|competing interests?|declaration of competing interest|ethics( statement| approval)?|data availability( statement)?|"
                        r"references|supplementary|statistical analysis|study design|participants|outcomes?)\b[\s:.]*$", re.I)


def split_sents(text):
    text = re.sub(r"(?<=[a-z])-\n(?=[a-z])", "", text)
    paras = re.split(r"\n\s*\n|\n(?=[A-Z0-9][^\n]{0,80}\n)", text)
    out = []
    for p in paras:
        p = S.norm_ws(p)
        if not p:
            continue
        parts = re.split(r"(?<=[.!?。；;])\s+(?=[A-Z0-9(\"“一-鿿])", p)
        for s in parts:
            s = s.strip()
            if len(s) > 1:
                out.append(s)
    return out


DUPS = []      # input records that describe a study already indexed (duplicate exports) or carry no text


def other_inputs():
    """input files that are neither papers nor bibliographic records (earlier ratings, reader comments, notes):
    they are evidence about the appraisal, not studies to appraise"""
    srcs = S.load_json(os.path.join(S.WORK, "sources.json"), []) or []
    out = []
    for e in srcs:
        f = e.get("file") or ""
        if e.get("doc_id") or (e.get("n_records") or 0) > 0 or f.endswith("case.json") or f.endswith("task.md"):
            continue
        out.append(f)
    return out


def build_docs():
    docs = []
    srcs = S.load_json(os.path.join(S.WORK, "sources.json"), []) or []
    recs = S.load_json(os.path.join(S.WORK, "records.json"), []) or []
    for e in srcs:
        if e.get("doc_id"):
            t = S.read_text(os.path.join(S.WORK, "docs", e["doc_id"] + ".txt"))
            t = re.sub(r"^# D\d+ source: .*\n", "", t)
            pages = re.split(r"\n=== page (\d+) ===\n", t)
            if len(pages) > 1:
                pg = [(int(pages[i]), pages[i + 1]) for i in range(1, len(pages) - 1, 2)]
            else:
                pg = [(1, t)]
            docs.append({"doc": e["doc_id"], "source_file": e["file"], "kind": "full_text" if (e.get("format") in ("pdf", "xml", "nxml", "html", "htm", "jats") or e.get("chars", 0) > 6000) else "text",
                         "pages": pg, "doi": (e.get("jats") or {}).get("doi") or e.get("doi_in_text"),
                         "jats_title": (e.get("jats") or {}).get("title")})
    # abstract-only records whose work has no full-text document
    DUPS.clear()
    doi2doc = {d["doi"]: d["doc"] for d in docs if d.get("doi")}
    titles = [(d["doc"], S.norm_title(S.read_text(os.path.join(S.WORK, "docs", d["doc"] + ".txt"), 3000))) for d in docs]
    n = 0
    for r in recs:
        if r.get("source_db") == "crossref-reference":
            continue
        loc = "%s (record %s%s)" % (r.get("source_file"), r.get("rec_id"), (", " + r["source_db"]) if r.get("source_db") else "")
        if r.get("doi") and r["doi"] in doi2doc:
            DUPS.append({"record": loc, "same_study_as": doi2doc[r["doi"]], "evidence": "shared DOI %s" % r["doi"]})
            continue
        nt = S.norm_title(r.get("title"))
        hit = next((dd for dd, t in titles if nt and len(nt) > 20 and nt[:60] in t), None)
        if hit:
            DUPS.append({"record": loc, "same_study_as": hit, "evidence": "same normalised title"})
            continue
        if not r.get("abstract"):
            DUPS.append({"record": loc, "same_study_as": None, "evidence": "metadata record without abstract or full text: not appraisable"})
            continue
        n += 1
        did = f"A{n:02d}"
        if r.get("doi"):
            doi2doc[r["doi"]] = did
        titles.append((did, nt or ""))
        docs.append({"doc": did, "source_file": r.get("source_file"), "kind": "abstract_only", "record": r["rec_id"], "doi": r.get("doi"),
                     "pages": [(0, (r.get("title") or "") + ".\n\n" + r["abstract"])]})
    return docs


def cmd_index():
    docs = build_docs()
    out = []
    for d in docs:
        sents, sec = [], "front"
        for pno, text in d["pages"]:
            k = 0
            lines = text.split("\n")
            blank = sum(1 for ln in lines if not ln.strip())
            per_line = blank < max(2, len(lines) // 12)   # XML/plain text: one paragraph per line
            paras, buf = [], []
            for ln in lines:
                st = ln.strip()
                m = SECTION_RX.match(st) if st and len(st) < 70 else None
                if m or not st or per_line:
                    if buf:
                        paras.append((sec, " ".join(buf))); buf = []
                    if m:
                        sec = m.group(1).lower(); continue
                    if st and per_line:
                        hm = re.match(r"^#+\s*(.+)$", st)
                        if hm and len(st) < 70:
                            sec = hm.group(1).lower()[:40]; continue
                        paras.append((sec, st))
                    continue
                buf.append(st)
            if buf:
                paras.append((sec, " ".join(buf)))
            for psec, ptxt in paras:
                for x in split_sents(ptxt):
                    x = x.lstrip("# ").strip()
                    m = SECTION_RX.match(x)
                    if m and len(x) < 60:
                        continue
                    k += 1
                    sents.append({"sid": f"{d['doc']}-p{pno}-s{k}", "page": pno, "section": psec, "text": x})
        full = " ".join(x["text"] for x in sents)
        scores = []
        for name, rx in DESIGN_RX:
            hits = [x for x in sents[:400] if re.search(rx, x["text"], re.I)]
            if hits:
                ttl = d.get("jats_title") or next((x["text"] for x in sents if len(x["text"]) > 25), "")
                tb = 8 if re.search(rx, ttl or "", re.I) else 0      # the design named in the title outweighs word counts
                scores.append((len(hits) + tb + (3 if any(h["section"] in ("abstract", "front", "methods", "study design") for h in hits[:3]) else 0), name, hits[:2]))
        scores.sort(key=lambda x: -x[0])
        design = scores[0][1] if scores else "unknown"
        lang = S.detect_lang(full[:5000])[0]
        title = next((x["text"][:160].lstrip("# ") for x in sents if len(x["text"]) > 25), "")
        out.append({"doc": d["doc"], "source_file": d["source_file"], "kind": d["kind"], "doi": d.get("doi"), "title_guess": title,
                    "n_sentences": len(sents), "pages": len(d["pages"]), "language": lang,
                    "sections": sorted({x["section"] for x in sents}), "design_guess": design,
                    "design_evidence": [{"sid": h["sid"], "text": h["text"][:200]} for h in (scores[0][2] if scores else [])],
                    "design_alternatives": [s[1] for s in scores[1:3]],
                    "checklist": design if design in CL["checklists"] else ("experimental_lab" if design == "unknown" else design),
                    "sentences": sents})
    S.save_json(IDX, out)
    S.save_json(os.path.join(S.WORK, "duplicates.json"), {"duplicate_exports": DUPS, "other_inputs": other_inputs()})
    os.makedirs(APP, exist_ok=True)
    print(f"[index] {len(out)} documents (each unique study once)")
    for x in DUPS:
        print(f"  DUPLICATE/NO-TEXT {x['record'][-70:]} -> {x['same_study_as'] or '-'} ({x['evidence']})")
    for f in other_inputs():
        print(f"  OTHER INPUT (not a paper): {f} -> read it (show.py --file {f}); if it holds opinions, ratings or claims about a "
              f"study, check each claim in that study's appraisal under 'opinion_checks'")
    for d in out:
        print(f"  {d['doc']} {d['kind']} {d['source_file'][-40:]} pages={d['pages']} sents={d['n_sentences']} lang={d['language']} "
              f"design={d['design_guess']} (alt {d['design_alternatives']}) sections={','.join(d['sections'])[:120]}")
        print(f"     title: {d['title_guess'][:120]}")
        for h in d["design_evidence"][:1]:
            print(f"     design evidence {h['sid']}: {h['text'][:150]}")
    print("Next: appraise.py items --doc <DOC>  (checklist + candidate evidence)")
    _ensure_result(out)


def _ensure_result(idx):
    if not os.path.exists(os.path.join(S.OUTPUT, "result.json")):
        cmd_check(quiet=True)


def load_idx():
    return {d["doc"]: d for d in (S.load_json(IDX, []) or [])}


def cand(d, kws, k=3):
    rx = re.compile("|".join(kws), re.I)
    scored = []
    for s in d["sentences"]:
        hits = len(rx.findall(s["text"]))
        if hits:
            bonus = 1 if s["section"] in ("methods", "materials and methods", "statistical analysis", "study design", "participants", "results", "limitations") else 0
            scored.append((hits + bonus, s))
    scored.sort(key=lambda x: -x[0])
    return [s for _, s in scored[:k]]


def cmd_items(a):
    idx = load_idx()
    d = idx.get(a.doc)
    if not d:
        print("unknown doc", a.doc); return
    cl = CL["checklists"].get(a.checklist or d["checklist"]) or CL["checklists"]["experimental_lab"]
    print(f"{a.doc}: checklist '{cl['name']}' ({cl['applies_to']}); design guess {d['design_guess']}; kind {d['kind']}")
    for it in cl["items"]:
        if a.item and it["id"] != a.item:
            continue
        print(f"[{it['id']}] ({it['category']}) {it['question']}  needs: {it['evidence_needed']}")
        for s in cand(d, it["keywords"], a.k):
            print(f"    {s['sid']} [{s['section']}] {s['text'][:230]}")
    print("Other checklists: " + ", ".join(CL["checklists"].keys()) + "  (--checklist NAME if the design guess is wrong)")


def cmd_show(a):
    d = load_idx().get(a.doc)
    if not d:
        print("unknown doc"); return
    ids = [s["sid"] for s in d["sentences"]]
    for sid in a.sid:
        if sid not in ids:
            print(sid, "not found"); continue
        i = ids.index(sid)
        for s in d["sentences"][max(0, i - a.ctx): i + a.ctx + 1]:
            print(f"{'>' if s['sid'] == sid else ' '} {s['sid']} [{s['section']}] {s['text'][:600]}")


def cmd_grep(a):
    d = load_idx().get(a.doc)
    rx = re.compile(a.pattern, re.I)
    n = 0
    for s in d["sentences"] if d else []:
        if rx.search(s["text"]) and n < 30:
            print(f"{s['sid']} [{s['section']}] {s['text'][:260]}"); n += 1
    print(f"-- {n} hits")


ORDER = {"low": 0, "not_applicable": 0, "some_concerns": 1, "not_reported": 1, "high": 2}


def anchored_quote(sentences, sentence, quote):
    parts = [S.norm_ws(x).casefold() for x in quote.split("...") if x.strip()]
    if not parts:
        return False
    start = S.norm_ws(sentence["text"]).casefold()
    pos = start.find(parts[0])
    if pos < 0:
        return False
    text = start
    index = sentences.index(sentence)
    if index + 1 < len(sentences):
        other = sentences[index + 1]
        if (other["page"], other["section"]) == (sentence["page"], sentence["section"]):
            text += " " + S.norm_ws(other["text"]).casefold()
    end = pos + len(parts[0])
    for part in parts[1:]:
        pos = text.find(part, end)
        if pos < 0:
            return False
        end = pos + len(part)
    return True


def overall(items, abstract_only=False):
    bias = [i for i in items if i.get("category") == "bias" and i.get("judgement") != "not_applicable"]
    if not bias:
        return "not_assessed", "no bias items judged"
    if abstract_only:
        g, why = overall(items, False)
        highs = [i["id"] for i in bias if i.get("judgement") == "high"]
        return ("insufficient_evidence (not assessable from an abstract; provisional: high)" if highs else
                "insufficient_evidence (not assessable from an abstract)"), \
            f"only the abstract is supplied: methods-level safeguards cannot be checked; provisional rule result {g} ({why})"
    unav = [i for i in bias if i.get("bias_status") == "insufficient_evidence" and i.get("text_unavailable")]
    if len(unav) * 2 > len(bias):
        return "insufficient_evidence", f"{len(unav)}/{len(bias)} bias items could not be assessed (text unavailable)"
    highs = [i["id"] for i in bias if i.get("judgement") == "high"]
    conc = [i["id"] for i in bias if i.get("judgement") in ("some_concerns", "not_reported")]
    if highs:
        return "high", f"high on {highs}"
    if len(conc) >= 3:
        return "high", f"some concerns / not reported on {len(conc)} bias items {conc}"
    if conc:
        return "some_concerns", f"some concerns / not reported on {conc}"
    return "low", "all bias items low"


OPIN = []


def cmd_check(quiet=False):
    idx = load_idx()
    OPIN.clear()
    if not quiet:
        S.RL.observe(S.WORK, "appraise check", sorted(glob.glob(os.path.join(APP, "*.json"))) + [os.path.join(S.WORK, "notes.json")])
    errors, warns, rows, per_doc = [], [], [], []
    for fn in sorted(glob.glob(os.path.join(APP, "*.json"))):
        ap = S.load_json(fn)
        if not ap:
            errors.append(f"{os.path.basename(fn)}: invalid JSON"); continue
        doc = ap.get("doc") or os.path.basename(fn)[:-5]
        d = idx.get(doc)
        if not d:
            errors.append(f"{doc}: unknown document id"); continue
        smap = {s["sid"]: s for s in d["sentences"]}
        cl = CL["checklists"].get(ap.get("checklist") or d["checklist"]) or {"items": []}
        expected = {i["id"]: i for i in cl["items"]}
        items = ap.get("items", [])
        seen = set()
        for it in items:
            iid = it.get("id")
            seen.add(iid)
            base = expected.get(iid, {})
            it.setdefault("category", base.get("category", "other"))
            it.setdefault("question", base.get("question", ""))
            j = it.get("judgement")
            if j not in ORDER:
                errors.append(f"{doc}/{iid}: judgement '{j}' not in {list(ORDER)}")
            ev = it.get("evidence", []) or []
            if j in ("low", "some_concerns", "high") and not ev:
                errors.append(f"{doc}/{iid}: '{j}' needs at least one evidence quote (or use not_reported)")
            if j == "not_reported" and not it.get("searched"):
                warns.append(f"{doc}/{iid}: not_reported without 'searched' terms")
            for e in ev:
                s = smap.get(e.get("sid"))
                q = S.norm_ws(e.get("quote", ""))
                if not s:
                    errors.append(f"{doc}/{iid}: sentence id {e.get('sid')} not found"); e["verified"] = False; continue
                ok = anchored_quote(d["sentences"], s, q)
                e["verified"] = ok
                e["page"], e["section"] = s["page"], s["section"]
                if not ok:
                    errors.append(f"{doc}/{iid}: quote not verbatim at {e.get('sid')}: '{q[:80]}'")
            if d["kind"] == "abstract_only" and j in ("low",) and it["category"] == "bias":
                warns.append(f"{doc}/{iid}: 'low' risk judged from an abstract only")
            if d["kind"] == "abstract_only" and j == "not_reported":
                it["text_unavailable"] = True
            rows.append({"doc": doc, "id": iid, "category": it["category"], "question": it.get("question", ""), "judgement": j,
                         "bias_status": it.get("bias_status", ""), "evidence": " | ".join(f"{e.get('sid')} p{e.get('page')} [{e.get('section')}]: \"{e.get('quote', '')[:200]}\"" for e in ev),
                         "rationale": it.get("rationale", ""), "searched": it.get("searched", ""), "all_quotes_verified": all(e.get("verified") for e in ev) if ev else None})
        missing = [i for i in expected if i not in seen]
        if missing:
            warns.append(f"{doc}: checklist items not judged: {missing}")
        cats = {it.get("category") for it in items}
        for c in ("design", "evidence", "bias", "reporting"):
            if c not in cats and not (c == "design" and ap.get("design")):
                warns.append(f"{doc}: no item in dimension '{c}'")
        for oc in ap.get("opinion_checks", []) or []:
            v = str(oc.get("verdict") or "").lower()
            if v not in ("supported", "contradicted", "mixed", "cannot_verify"):
                errors.append(f"{doc}/opinion: verdict '{v}' not in supported|contradicted|mixed|cannot_verify")
            for e in oc.get("evidence", []) or []:
                s_ = smap.get(e.get("sid"))
                q = S.norm_ws(e.get("quote", ""))
                if not s_:
                    e["verified"] = False
                    errors.append(f"{doc}/opinion: sentence id {e.get('sid')} not found"); continue
                e["verified"] = anchored_quote(d["sentences"], s_, q)
                e["page"], e["section"] = s_["page"], s_["section"]
                if not e["verified"]:
                    errors.append(f"{doc}/opinion: quote not verbatim at {e.get('sid')}: '{q[:80]}'")
            if v in ("supported", "contradicted", "mixed") and not oc.get("evidence"):
                warns.append(f"{doc}/opinion '{str(oc.get('claim'))[:50]}': verdict {v} without an evidence quote")
            item_ = next((it for it in items if it.get("id") == oc.get("item")), None)
            OPIN.append({"doc": doc, "source": oc.get("source", ""), "reviewer": oc.get("reviewer", ""), "claim": oc.get("claim", ""),
                         "item": oc.get("item", ""), "our_judgement": (item_ or {}).get("judgement"), "verdict": v,
                         "evidence": oc.get("evidence", []), "reason": oc.get("reason", "")})
        og, why = overall(items, d["kind"] == "abstract_only")
        verified_high = [it.get("id") for it in items if it.get("category") == "bias"
                         and it.get("judgement") == "high" and it.get("evidence")
                         and all(e.get("verified") for e in it["evidence"])]
        if verified_high and d["kind"] != "abstract_only":
            og, why = "high", f"located evidence establishes high risk on {verified_high}; other domains are graded separately"
        elif any(it.get("category") == "bias" and it.get("judgement") in ("low", "some_concerns", "high")
                 and (not it.get("evidence") or not all(e.get("verified") for e in it["evidence"]))
                 for it in items):
            og, why = "insufficient_evidence", "a decisive bias rating lacks a verified quote at its own locator"
        elif og == "low" and any(expected[i].get("category") == "bias" for i in missing):
            og, why = "insufficient_evidence", "a low-risk grade requires all applicable bias checks"
        # tables / figures cited in the text but not present in the supplied text
        alltext = " ".join(x["text"] for x in d["sentences"])
        cited = sorted(set(re.findall(r"\b(Table|Fig(?:ure)?\.?)\s?(\d+)", alltext)))
        for kind_, n_ in cited:
            if not re.search(rf"^\s*{kind_}\s?{n_}\b[.:]?\s+\S", "\n".join(x["text"] for x in d["sentences"]), re.M | re.I) and kind_.lower().startswith("table"):
                warns.append(f"{doc}: {kind_} {n_} is cited but its content is not in the supplied text (values in it cannot be checked)")
        if ap.get("overall") and ap["overall"] != og:
            if not ap.get("override_reason"):
                errors.append(f"{doc}: stated overall '{ap['overall']}' differs from rule result '{og}' ({why}): set overall to the rule result, or keep yours and add override_reason (one grade must be reported)")
        per_doc.append({"doc": doc, "source_file": d["source_file"], "doi": d.get("doi") or ap.get("doi"), "title": ap.get("title") or d["title_guess"],
                        "text_basis": d["kind"], "design": ap.get("design") or d["design_guess"], "design_evidence": ap.get("design_evidence", []),
                        "checklist": cl.get("name"), "overall_rule_result": og, "overall_reason": why, "overall_stated": ap.get("overall"),
                        "overall_final": (ap.get("overall") if ap.get("overall") and ap.get("override_reason") else og),
                        "overall_final_basis": ("override of the rule result: " + str(ap.get("override_reason"))) if ap.get("overall") and ap.get("override_reason") and ap.get("overall") != og else "rule result",
                        "override_reason": ap.get("override_reason"), "key_concerns": ap.get("key_concerns", []), "strengths": ap.get("strengths", []),
                        "review_flags": ap.get("review_flags", []), "n_items": len(items), "n_quotes_verified": sum(1 for it in items for e in it.get("evidence", []) if e.get("verified"))})
    done = {p["doc"] for p in per_doc}
    pending = [x for x in idx if x not in done]
    if pending:
        warns.append(f"documents not appraised yet: {pending}")
    write(idx, per_doc, rows, errors, warns, pending, quiet)


def change_rows(idx, per_doc, dj):
    """change records of this run: grade overrides, designs changed from the script's guess, duplicates, opinion checks"""
    R = S.RL.row
    rows = []
    for p in per_doc:
        if p["overall_final"] != p["overall_rule_result"]:
            rows.append(R("override", f"{p['doc']} overall grade", before=f"rule: {p['overall_rule_result']}", after=p["overall_final"],
                          reason=p.get("override_reason"), by="agent"))
        g = (idx.get(p["doc"]) or {}).get("design_guess")
        rx = {"rct": r"randomi[sz]|\brct\b"}.get(g) or dict(DESIGN_RX).get(g) or re.escape(str(g))
        if g and g != "unknown" and not re.search(rx, str(p["design"]), re.I) and str(g).replace("_", " ") not in str(p["design"]).lower():
            rows.append(R("decision_vs_kit", f"{p['doc']} study design", before=f"script guess: {g}", after=f"agent: {p['design']}", by="agent"))
    for o in OPIN:
        if o["verdict"] in ("contradicted", "mixed"):
            rows.append(R("arbitration", f"{o['doc']} opinion{' of ' + str(o['reviewer']) if o.get('reviewer') else ''} ({o.get('item') or 'no item'})",
                          before=o.get("claim"), after=o["verdict"], reason=o.get("reason"), by="agent"))
    for d in dj.get("duplicate_exports", []):
        d = d if isinstance(d, dict) else {"record": str(d)}
        sm = d.get("same_study_as")
        rows.append(R("merge" if sm else "exclusion", d.get("record"), after=f"same study as {sm}, appraised once" if sm else "listed, not appraised",
                      reason=d.get("evidence"), by="kit rule"))
    return rows


def write(idx, per_doc, rows, errors, warns, pending, quiet):
    os.makedirs(S.OUTPUT, exist_ok=True)
    with open(os.path.join(S.OUTPUT, "appraisal_table.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        keys = ["doc", "id", "category", "question", "judgement", "bias_status", "evidence", "rationale", "searched", "all_quotes_verified"]
        w.writerow(keys)
        for r in rows:
            w.writerow([r.get(k, "") for k in keys])
    md = ["# Study quality appraisal\n", "Grading rule: " + CL["grading"]["overall_rule"] + "\n"]
    for p in per_doc:
        md += [f"\n## {p['doc']}: {p['title'][:150]}\n", f"- source: {p['source_file']} (text basis: {p['text_basis']}); DOI {p['doi'] or '-'}",
               f"- design: {p['design']}; checklist: {p['checklist']}", f"- overall (rule): **{p['overall_rule_result']}** - {p['overall_reason']}",
               f"- key concerns: {'; '.join(p['key_concerns'])}", "", "| item | dimension | judgement | evidence (sentence id, page, section, quote) | rationale |", "|-|-|-|-|-|"]
        for r in rows:
            if r["doc"] == p["doc"]:
                md.append(f"| {r['id']} | {r['category']} | {r['judgement']} | {r['evidence'][:300] or ('searched: ' + str(r['searched']))} | {str(r['rationale'])[:200]} |")
    md += ["\n## Human review sheet\n", "Reviewer 2 re-checks each row: agree / disagree + reason; disagreements are adjudicated by the rule above and, "
           "when they show a checklist gap, recorded as a proposed checklist change (item text, evidence needed).",
           "\n## Errors\n"] + [f"- {e}" for e in errors] + ["\n## Warnings\n"] + [f"- {w}" for w in warns]
    with open(os.path.join(S.OUTPUT, "appraisal_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    with open(os.path.join(S.OUTPUT, "review_sheet.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["doc", "item", "judgement", "evidence", "reviewer2_agree", "reviewer2_reason", "adjudication", "checklist_change_proposal"])
        for r in rows:
            w.writerow([r["doc"], r["id"], r["judgement"], r["evidence"][:200], "", "", "", ""])
    notes = S.load_json(os.path.join(S.WORK, "notes.json"), {}) or {}
    status = "complete" if per_doc and not pending and not errors else "partial"
    sdesc = str((S.case_json().get("output_contract") or {}).get("status", "")) if isinstance(S.case_json().get("output_contract"), dict) else ""
    m_ = re.search(r"\b(completed?|done|finished|success(?:ful)?)\b", sdesc, re.I)
    if status == "complete" and m_:
        status = m_.group(1)      # use the case's own status vocabulary
    sections = {
        "summary": {"documents": len(idx), "appraised": len(per_doc), "overall_by_doc": {p["doc"]: p["overall_final"] for p in per_doc},
                    "rule_result_by_doc": {p["doc"]: p["overall_rule_result"] for p in per_doc},
                    "grading_rule": CL["grading"]["overall_rule"], "abstain_rule": CL["grading"]["abstain_rule"]},
        "results": {"appraisals": per_doc, "items": rows,
                    "documents": [{k: d[k] for k in ("doc", "source_file", "kind", "doi", "title_guess", "design_guess", "design_alternatives", "pages", "language")} for d in idx.values()]},
        "evidence": {"quote_verification": f"{sum(1 for r in rows if r['all_quotes_verified'])}/{sum(1 for r in rows if r['all_quotes_verified'] is not None)} items with all quotes verified verbatim at their sentence ids",
                     "locator_format": "<DOC>-p<page>-s<sentence> (page 0 = abstract-only record)", "judgement_scale": CL["grading"]["item_judgements"],
                     "bias_presence_scale": CL["grading"]["bias_presence"], "checklists_used": sorted({p["checklist"] for p in per_doc}),
                     "recompute": "python3 /skills/weekly-skill/scripts/appraise.py check (inputs: /app/work/appraisals/*.json + /input)"},
        "status": {"status": status, "errors": errors, "warnings": warns, "pending_documents": pending,
                   "completed_documents": [p["doc"] for p in per_doc],
                   "needs_human_review": [f"{p['doc']}: {f}" for p in per_doc for f in p.get("review_flags", [])]
                                         + [f"{p['doc']}: abstract-only, grade not assessable" for p in per_doc if p["text_basis"] == "abstract_only"]
                                         + [f"{r['doc']}/{r['id']}: high-risk judgement, confirm" for r in rows if r["judgement"] == "high"],
                   "not_assessable_items": [f"{r['doc']}/{r['id']}" for r in rows if r["judgement"] == "not_reported"],
                   "access": "only supplied files; no paywalled full text fetched",
                   "scope_note": "assessment aid, not peer review or a clinical/policy decision; only the supplied texts were read"},
        "uncertainties": warns + [f"{r['doc']}/{r['id']}: not reported ({r['searched']})" for r in rows if r["judgement"] == "not_reported"][:40]
                         + [f"{p['doc']}: abstract-only basis" for p in per_doc if p["text_basis"] == "abstract_only"],
    }
    dj = S.load_json(os.path.join(S.WORK, "duplicates.json"), {}) or {}
    sections["duplicate_exports"] = {"rule": "a record is the same study as an indexed document when it shares the DOI or the normalised "
                                             "title; the full text is appraised, duplicate exports are listed, not appraised twice",
                                     "items": dj.get("duplicate_exports", []),
                                     "unique_studies": [{"doc": d["doc"], "source_file": d["source_file"], "doi": d.get("doi"), "text_basis": d["kind"]} for d in idx.values()]}
    cnt = {}
    for o in OPIN:
        cnt[o["verdict"]] = cnt.get(o["verdict"], 0) + 1
    sections["supplied_opinions"] = {
        "rule": "each claim of a supplied opinion is checked against the located text: supported / contradicted / mixed / cannot_verify; "
                "the appraisal follows the evidence, never the majority of opinions",
        "other_inputs": dj.get("other_inputs", []), "counts": cnt, "items": OPIN}
    for f_ in dj.get("other_inputs", []):
        ob = S.load_json(os.path.join(S.INPUT, f_), None)
        stack, ops = [ob], []
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                if any(re.search(r"reviewer|rater|annotator|assessor|appraiser|评审|评价人", str(k_), re.I) for k_ in x):
                    ops.append(x)
                stack.extend(v_ for v_ in x.values() if isinstance(v_, (dict, list)))
            elif isinstance(x, list):
                stack.extend(x)
        for o_ in ops:
            rid = next((str(v_) for k_, v_ in o_.items() if re.search(r"reviewer|rater|annotator|assessor|appraiser|评审|评价人", str(k_), re.I)), "")
            mine = [o for o in OPIN if rid and rid in (str(o.get("reviewer")) + " " + str(o.get("source")))]
            if not mine:
                warns.append(f"opinion of {rid or '?'} in {f_} has no opinion_checks row")
            gk = [k_ for k_ in o_ if re.search(r"overall|grade|rating|judg|level|等级|总体", str(k_), re.I)]
            if gk and mine and not any(re.search(r"overall|grade|rating|risk of bias|总体|等级", str(o.get("item")) + " " + str(o.get("claim")), re.I) for o in mine):
                warns.append(f"opinion of {rid} in {f_}: its {gk[0]} ('{str(o_[gk[0]])[:30]}') is not adjudicated (add an opinion_checks row with item 'overall')")
    if dj.get("other_inputs") and not OPIN:
        warns.append(f"non-paper inputs {dj['other_inputs']} were not adjudicated (opinion_checks empty)")
    if notes:
        sections["analyst_notes"] = {k_: v_ for k_, v_ in notes.items() if k_ != "contract_overrides"}
    used = {}
    for p in per_doc:
        used.setdefault(p["source_file"], []).append(f"{p['doc']} ({p['text_basis']})")
    S.add_run_records(sections, lambda: change_rows(idx, per_doc, dj), uncertain=warns,
                      used={f_: "appraised as " + ", ".join(v_) for f_, v_ in used.items()})
    res, keys = S.write_result(sections, extra=notes.get("contract_overrides"),
                               routes=[(("opinion", "adjudic", "意见", "裁决"), sections["supplied_opinions"]),
                                       (("apprais", "quality_table", "assessment", "评价表", "质量评价"), sections["results"]),
                                       (("duplic", "dedup", "same_study", "重复", "去重"), sections["duplicate_exports"]),
                                       (("not_assess", "unassess", "insufficient", "cannot_judge", "不可评价", "无法评价"),
                                        {"rule": "an item is not assessable when the supplied text does not report it (not_reported, with the "
                                                 "terms searched) or only an abstract is supplied",
                                         "items": [{"doc": r["doc"], "item": r["id"], "question": r.get("question", ""),
                                                    "searched": r.get("searched", ""), "why": r.get("rationale", "")}
                                                   for r in rows if r["judgement"] == "not_reported"],
                                         "studies": [{"doc": p["doc"], "why": "abstract only: methods-level items cannot be judged"}
                                                     for p in per_doc if p["text_basis"] == "abstract_only"]}),
                                       (("re-check", "recheck", "second_review", "待复核", "复核"),
                                        {"note": "judgements that need a human check, with the reason",
                                         "items": sections["status"]["needs_human_review"]})])
    if not quiet:
        print(f"[check] appraised {len(per_doc)}/{len(idx)} docs; items {len(rows)}; errors {len(errors)}; warnings {len(warns)}")
        for p in per_doc:
            print(f"  {p['doc']} design={p['design']} overall={p['overall_rule_result']} ({p['overall_reason'][:80]}) quotes_ok={p['n_quotes_verified']}")
        for e in errors[:20]:
            print("  ERROR", e[:220])
        for w in warns[:15]:
            print("  WARN", w[:220])
        print(f"[result] {status}; contract keys {keys}; files result.json appraisal_report.md appraisal_table.csv review_sheet.csv")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["index", "items", "show", "grep", "check"])
    ap.add_argument("pattern", nargs="*")
    ap.add_argument("--doc")
    ap.add_argument("--item")
    ap.add_argument("--checklist")
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--sid", nargs="*", default=[])
    ap.add_argument("--ctx", type=int, default=1)
    a = ap.parse_intermixed_args()
    a.pattern = " ".join(a.pattern)
    {"index": cmd_index, "items": lambda: cmd_items(a), "show": lambda: cmd_show(a), "grep": lambda: cmd_grep(a), "check": cmd_check}[a.cmd]()


if __name__ == "__main__":
    main()
