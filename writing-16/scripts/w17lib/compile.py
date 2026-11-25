"""Compile the deliverable files, paragraph comparison and result.json from the tagged draft + plan + audit."""
import datetime
import os
import re

from .render import md_to_docx, md_to_html, render_previews
from .textutil import TAG, split_sentences, write_json, write_text

SKILL_VERSION = "research-translation-ledger 2.4.2"

# claim ledger: keyword classes, English and Chinese; every label they produce is for review, never an error
SRC_LIMIT = re.compile(r"limitation|caveat|\bcannot\b|could not|(?:did|was|were|is|are) not (?:measure|test|assess|report|evaluat|examin|compar|"
                       r"includ|generali|representative|record)|not (?:yet|generali[sz]|peer[- ]reviewed)|confound|cross-sectional|preprint|"
                       r"uncertain|small sample|single[- ](?:cent|site|study)|should be interpreted|do(?:es)? not (?:translate|mean|imply|apply|extend)|further (?:work|study|studies|research|testing)|"
                       r"局限|不足之处|不能(?:说明|证明|推断|得出|排除)|无法(?:判断|确定|区分|证明|排除)|未(?:测量|报告|评估|检验|纳入|比较)|"
                       r"混杂|横断面|预印本|不确定|样本量(?:小|较小|有限)|有待|尚需|尚未|需进一步", re.I)
TENTATIVE = re.compile(r"\b(?:may|might|could|suggest\w*|possibl\w*|plausibl\w*|likely|appears?|seems?|preliminary|hypothes\w*)\b|"
                       r"可能|或许|提示|推测|似乎|初步|也许|有望", re.I)
FINDING = re.compile(r"\d|associat|correlat|increas|decreas|reduc|higher|lower|improv|differ|found|show|detect|\bthan\b|\bless\b|\bmore\b|fewer|\bfell\b|\brose\b|declin|significan|no (?:effect|difference)|"
                     r"相关|提高|降低|增加|减少|高于|低于|改善|差异|发现|表明|检出", re.I)
SCOPE = re.compile(r"\bonly\b|after adjust\w*|unadjusted|\badjusted\b|compared (?:with|to) [^,;.()]{3,50}|relative to [^,;.()]{3,50}|"
                   r"\bup to\b|\bat least\b|\bamong [^,;.()]{3,40}|\bin (?:one|a single|this) [^,;.()]{3,40}|under [^,;.()]{3,40} conditions?|"
                   r"仅在?[^，。；]{2,16}|校正后|未校正|与[^，。；]{2,16}相比|最高|至少", re.I)
RESULT_SEC = re.compile(r"abstract|result|finding|conclu|discussion|summary|摘要|结果|结论|讨论", re.I)
HEAD_SEC = re.compile(r"abstract|conclu|summary|摘要|结论", re.I)
SKIP_SEC = re.compile(r"reference|acknowledg|funding|author contrib|competing|title|method|material|introduction|参考文献|致谢|方法|引言", re.I)


CAUSAL = re.compile(r"\b(?:caus(?:e[sd]?|ing|al)|leads? to|led to|result(?:s|ed)? in|due to|because of|drive[sn]?)\b|导致|引起|造成|使得|归因于", re.I)
NEGATED = re.compile(r"\b(?:not|cannot|no)\b|不能|无法|不等于|并不|不是|未必|没有", re.I)
LIMIT_PARA = re.compile(r"\s*(?:strengths and |study )?limitations?\b|\s*(?:研究)?(?:局限|不足)", re.I)


def _is_limit(p, sentence):
    return bool(SRC_LIMIT.search(sentence) or LIMIT_PARA.match(p["text"]) or re.search(r"limitation|局限", p.get("section") or "", re.I))


def _vals(t):
    return {round(float(x), 6) for x in re.findall(r"\d+(?:\.\d+)?", t.replace(",", ""))}


def _class(t):
    if CAUSAL.search(t) and not NEGATED.search(t):
        return "tentative" if TENTATIVE.search(t) else "causal"
    return "tentative" if TENTATIVE.search(t) else "reported"


def claim_ledger(paras, audit, ev, plan, reasons):
    """Key claims (conclusion / limitation, with scope words and strength in source vs text) from the verified evidence map,
    and the source's own conclusion / limitation sentences that no sentence of the new text links to."""
    by_id = {p["id"]: p for p in paras}
    rank = {"tentative": 0, "reported": 1, "causal": 2}
    rows, at = [], {}
    quotes = {e["claim_id"]: e.get("verbatim_quote") for e in ev}
    for e in ev:
        q = e.get("verbatim_quote") or ""
        m = re.match(r"\(same quote as (E\d+)\)", q)
        if m:
            q = quotes.get(m.group(1)) or ""
        p = by_id.get(e.get("quote_source_id"))
        level = "sentence"
        if not q:  # linked by the writer's tag only: show the limitation text of the tagged paragraph
            p = next((by_id[i] for i in e.get("source_ids") or [] if i in by_id and any(_is_limit(by_id[i], x) for x in split_sentences(by_id[i]["text"]))), None)
            if p is not None:
                q = next((x for x in split_sentences(p["text"]) if _is_limit(p, x) and len(x) > 14), "")
                level = "paragraph (writer's tag; the sentence match is not automatic)"
        if not q or p is None:
            continue
        sec = (p.get("section") or "") + " " + (p.get("kind") or "")
        kind = "limitation" if _is_limit(p, q) else "conclusion" if FINDING.search(q if not HEAD_SEC.search(sec) else re.sub(r"\d", "", q)) and (
            RESULT_SEC.search(sec) or not (p.get("section") or "").strip()) else None
        if not kind:
            continue
        dn, qn = _vals(e["draft_sentence"]), _vals(q)
        dn, qn = ({v for v in x if v > 10 or v != int(v)} for x in (dn, qn))  # small counts match by chance
        if kind == "conclusion" and qn and (not dn or len(dn & qn) * 2 < min(len(dn), len(qn))):
            continue  # quote and sentence state different numbers: not shown as a supported claim
        if q not in at:
            sc = "reported" if "|" in q else _class(q)
            at[q] = {"kind": kind, "source_id": p["id"], "section": p.get("section") or "", "source_quote": _short(q, 260),
                     "scope_words_in_source": [x.group(0).strip() for x in SCOPE.finditer(q)][:4], "strength_in_source": sc, "link": level, "in_text": []}
            rows.append(at[q])
        r = at[q]
        st = _class(e["draft_sentence"])
        item = {"claim_id": e["claim_id"], "draft_location": e["draft_location"], "draft_sentence": _short(e["draft_sentence"], 150), "strength_in_text": st}
        if kind == "conclusion" and rank[st] > rank[r["strength_in_source"]] and not NEGATED.search(e["draft_sentence"]):
            item["for_review"] = "wording reads stronger than the quoted source sentence; check"
        r["in_text"].append(item)
    order = sorted(range(len(rows)), key=lambda i: (rows[i]["kind"] != "limitation", not any("for_review" in x for x in rows[i]["in_text"]),
                                                    not HEAD_SEC.search(rows[i]["section"]), i))
    rows = [rows[i] for i in sorted(order[:24])]
    for r in rows:
        extra = len(r["in_text"]) - 3
        if extra > 0:
            r["in_text"] = r["in_text"][:3]
            r["further_text_sentences"] = extra
    cited, quoted = {}, set(at)
    for b in audit.get("blocks", []):
        for s_ in b["sentences"]:
            for i in s_["ids"]:
                cited.setdefault(i, f"D{b['index']}")
    draft_vals = {round(float(t), 6) for r in audit.get("numbers", []) for t in re.findall(r"\d+(?:\.\d+)?", str(r.get("value") or "").replace(",", ""))}
    left = []
    for p in paras:
        sec, kind = p.get("section") or "", (p.get("kind") or "").lower()
        if kind.startswith(("ref", "table", "title", "fig")) or SKIP_SEC.search(sec):
            continue
        loc = cited.get(p["id"])
        for s_ in split_sentences(p["text"]):
            lim = _is_limit(p, s_)
            if len(s_) < (10 if re.search("[一-鿿]", s_) else 20) or s_ in quoted or (loc and not lim):
                continue
            vals = _vals(s_)
            if not lim and not (FINDING.search(re.sub(r"\d", "", s_)) and (HEAD_SEC.search(sec) or (vals and RESULT_SEC.search(sec) and not re.search(r"result|结果", sec, re.I)))):
                continue
            if not lim and vals and vals <= draft_vals:
                continue  # every number of this conclusion is in the new text
            left.append({"kind": "limitation" if lim else "conclusion", "source_id": p["id"], "section": sec, "sentence": _short(s_, 260),
                         "treatment": f"its paragraph is linked at {loc}, this sentence has no link of its own: compare it with the text there" if loc else reasons.get(p["id"]) or "no sentence of the new text is linked to this paragraph and the writer gave no reason: "
                                                              "either left out or restated without a source tag; to be confirmed by the author"})
    left.sort(key=lambda r: (r["treatment"].startswith("its paragraph is linked"), r["kind"] != "limitation"))
    return rows, left[:20]


def _short(t, n=160):
    t = re.sub(r"\s+", " ", t or "").strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def clean_markdown(md):
    t = TAG.sub("", md)
    t = re.sub(r"[ \t]+([。，；：！？,.;:!?])", r"\1", t)
    t = re.sub(r"([\u3002\uff0c\uff1b\uff1a\uff01\uff1f\u201d\uff09])[ \t]+(?=\S)", r"\1", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    return re.sub(r"[ \t]+\n", "\n", t).strip() + "\n"


def _plan_ids(plan, key, resolver):
    out = []
    for e in plan.get(key) or []:
        if isinstance(e, dict):
            raw = e.get("source_ids") or e.get("source_id") or []
            ids = []
            for tok in ([raw] if isinstance(raw, str) else raw):
                ids.extend(resolver(str(tok)))
            out.append((ids, e))
    return out


def side_by_side(paras, audit, plan, resolver):
    by_id = {p["id"]: p for p in paras}
    lines = ["# Paragraph-by-paragraph comparison / 逐段对照", "",
             "Part A maps every paragraph of the new text to its source paragraphs with a verbatim quote. "
             "Part B accounts for every source paragraph (used / compressed / dropped, with reason).", "",
             "## Part A. New text -> source", ""]
    ev_by_block = {}
    for ev in audit.get("evidence", []):
        ev_by_block.setdefault(ev["draft_location"].split(".")[0], []).append(ev)
    for b in audit["blocks"]:
        key = f"D{b['index']}"
        ids = sorted({i for s in b["sentences"] for i in s["ids"]}, key=list(by_id).index)
        lines.append(f"### {key}{' (heading)' if b['heading'] else ''}")
        lines.append("")
        lines.append("> " + _short(b["clean"], 1200).replace("\n", " "))
        lines.append("")
        if ids:
            lines.append("Sources: " + ", ".join(ids))
            for ev in ev_by_block.get(key, [])[:6]:
                if ev.get("quote") and not ev.get("weak_match"):
                    lines.append(f"- {ev['draft_location']} <- {ev['quote_source_id']}: \"{_short(ev['quote'], 260)}\"")
        elif not b["heading"]:
            specials = [t["text"] for s in b["sentences"] for t in s["special"]]
            lines.append("Sources: none cited" + (f" (marked: {'; '.join(specials)[:200]})" if specials else
                                                   " (connective/explanatory text written for the audience; no new facts)"))
        lines.append("")
    lines += ["## Part B. Source -> new text", "", "| source id | section | excerpt | status in new text | reason |",
              "|---|---|---|---|---|"]
    used_in = {}
    for b in audit["blocks"]:
        for s in b["sentences"]:
            for i in s["ids"]:
                used_in.setdefault(i, set()).add(f"D{b['index']}")
    reasons = {}
    for key, label in (("keep", "kept"), ("compress", "compressed"), ("drop", "dropped")):
        for ids, e in _plan_ids(plan, key, resolver):
            for i in ids:
                reasons.setdefault(i, (label, e.get("why") or e.get("reason") or e.get("how") or ""))
    for p in paras:
        i = p["id"]
        if i in used_in:
            st = "used in " + ", ".join(sorted(used_in[i], key=lambda x: int(x[1:])))
            why = reasons.get(i, ("", ""))[1]
        elif i in reasons:
            st, why = reasons[i]
        elif (p.get("kind") or "").startswith("ref"):
            st, why = "dropped", "reference list entry; not needed by target audience"
        else:
            st, why = "not drawn on", "no number or tag in the new text links to it (background or detail left out; reviewer: confirm nothing essential was lost)"
        lines.append(f"| {i} | {_short(p.get('section') or p.get('kind') or '', 28)} | {_short(p['text'], 90).replace('|', '/')} | {st} | {_short(why, 120).replace('|', '/')} |")
    return "\n".join(lines) + "\n"


REVIEW_CODES = {"baseline_check", "rounded_number", "miscited_number", "causal_upgrade", "possible_overclaim",
                "abbr_unexplained", "untagged_number", "too_long", "too_short",
                "key_result_missing", "no_comparator", "unglossed_term", "false_conflict", "model_mix", "unsupported_advice", "must_keep_missing"}


def build_result(case, case_path, paras, plan, audit, facts, brief_guess, inventory, work, out, history,
                 previews, files, resolver):
    by_id = {p["id"]: p for p in paras}
    issues = audit["issues"]
    errors = [i for i in issues if i["severity"] == "ERROR"]
    warns = [i for i in issues if i["severity"] == "WARN"]
    brief = dict(plan.get("brief") or {})

    def _placeholder(v):
        if isinstance(v, dict):
            return all(_placeholder(x) for x in v.values())
        return (not v) or (isinstance(v, str) and (" | " in v or "|" in v.strip("|") and len(v) < 20
                                                     or v.startswith("who exactly") or v.startswith("write the source")))
    for k in ("genre", "audience", "audience_profile", "length_assumption", "title"):
        if _placeholder(brief.get(k)):
            brief.pop(k, None)
    if plan.get("audience_profile") and not _placeholder(plan.get("audience_profile")):
        brief["audience_profile"] = plan["audience_profile"]
    if plan.get("genre") and not _placeholder(plan.get("genre")):
        brief["genre"] = plan["genre"]
    if isinstance(plan.get("audience_profile"), dict):
        ap = plan["audience_profile"]
        brief.setdefault("audience", ap.get("reader"))
    if not brief.get("genre") and brief_guess.get("genre_candidates"):
        brief["genre"] = brief_guess["genre_candidates"][0] + " (guessed from the instruction)"
    if not brief.get("audience") and brief_guess.get("audience_candidates"):
        brief["audience"] = brief_guess["audience_candidates"][0] + " (guessed from the instruction)"
    contract = case.get("output_contract") or {}
    clean = files.get("clean_text", "")

    # ---------------- deliverable
    deliverable = {
        "title": brief.get("title") or (clean.splitlines()[0].lstrip("# ").strip() if clean else ""),
        "genre": brief.get("genre"), "audience": brief.get("audience"), "language": audit["stats"].get("language"),
        "length": audit["stats"].get("length"), "length_limit": brief.get("length") or brief_guess.get("length"),
        "files": {k: v for k, v in files.items() if k != "clean_text" and v},
        "preview": previews,
        "text": clean,
    }

    # ---------------- preserved facts
    nums = []
    for r in audit.get("numbers", []):
        e = dict(r)
        sid = (e.get("source_ids") or [None])[0]
        if sid and sid in by_id:
            e["source_excerpt"] = _short(_sentence_with(by_id[sid]["text"], r["value"]), 260)
        nums.append(e)
    cited = set(audit.get("cited", []))
    dropped_reason = {}
    for key in ("compress", "drop"):
        for ids, e in _plan_ids(plan, key, resolver):
            for i in ids:
                dropped_reason.setdefault(i, f"{key}: {e.get('why') or e.get('reason') or e.get('how') or ''}")
    not_carried = []
    draft_vals = set()
    for r in audit.get("numbers", []):
        for tok in re.findall(r"\d+(?:\.\d+)?", str(r.get("value") or "").replace(",", "")):
            draft_vals.add(round(float(tok), 6))
    for a in facts.get("atoms", []):
        a_vals = {round(float(t), 6) for n in a["numbers"] for t in re.findall(r"\d+(?:\.\d+)?", str(n).replace(",", ""))}
        if a_vals and a_vals <= draft_vals:
            continue  # every number of this fact appears in the new text
        if a["priority"] == 1 and a["source_id"] not in cited:
            not_carried.append({"fact_id": a["fact_id"], "source_id": a["source_id"], "numbers": a["numbers"],
                                "sentence": _short(a["sentence"], 220),
                                "treatment": dropped_reason.get(a["source_id"], "not carried; the writer gave no reason (check whether it matters for this reader)")})
    preserved = {
        "summary": f"{audit['stats'].get('numbers_exact', 0)}/{audit['stats'].get('numbers_checked', 0)} numbers in the new text match the cited source exactly; "
                   f"{len([n for n in nums if n.get('treatment') == 'NOT_IN_SOURCE'])} not found in source; "
                   f"{len(not_carried)} priority source facts not carried (each with treatment).",
        "numbers": _group_numbers(nums),
        "key_claims_and_qualifiers": [c for c in plan.get("claims") or [] if isinstance(c, dict)],
        "terms": plan.get("term_lock") or [],
        "derived_numbers": plan.get("derived_numbers") or [],
        "priority_facts_not_carried": not_carried[:60],
    }

    # ---------------- evidence map
    ev = []
    first_quote = {}
    for n, e in enumerate(audit.get("evidence", []), 1):
        cid = f"E{n:03d}"
        q = None if e.get("weak_match") else e.get("quote")  # a weak match is not presented as supporting evidence
        if q and q in first_quote:  # same source sentence already quoted: point to it instead of repeating it
            q = f"(same quote as {first_quote[q]})"
        elif q:
            first_quote[q] = cid
        ev.append({"claim_id": cid, "draft_location": e["draft_location"], "draft_sentence": e["draft_sentence"],
                   "source_ids": e["source_ids"], "verbatim_quote": q, "quote_source_id": e.get("quote_source_id"),
                   "strength": e.get("level") or _strength(e["draft_sentence"]),
                   **({"match": "no supporting sentence found automatically; check the cited paragraph"} if e.get("weak_match") else {}),
                   **({"note": e["causal_note"]} if e.get("causal_note") else {})})
    mapped = {e["draft_location"] for e in audit.get("evidence", [])}
    for b in audit.get("blocks", []):
        if b.get("heading"):
            continue
        for si, s_ in enumerate(b["sentences"], 1):
            loc = f"D{b['index']}.{si}"
            if loc in mapped or len(s_["clean"]) < 8:
                continue
            ev.append({"claim_id": f"E{len(ev) + 1:03d}", "draft_location": loc, "draft_sentence": s_["clean"][:300],
                       "source_ids": s_["ids"], "verbatim_quote": None,
                       "status": ("marked by the writer: " + "; ".join(t["text"] for t in s_["special"])[:160]) if s_["special"]
                       else "no source paragraph linked: framing, explanation or a recommendation; the author checks it "
                            "states no new fact (see side_by_side.md)"})
    rows, left = claim_ledger(paras, audit, ev, plan, dropped_reason)
    preserved["key_claims_and_qualifiers"] += rows
    preserved["source_conclusions_and_limits_not_linked"] = left
    preserved["key_claims_note"] = ("key_claims_and_qualifiers: computed from evidence_map (verbatim quotes); kind, scope words and strength are "
                                    "keyword labels for review. source_conclusions_and_limits_not_linked: source conclusions / limitations without "
                                    "a link of their own in the new text (left out, or restated without a tag), with the writer's reason where given.")
    for c in plan.get("claims") or []:
        if isinstance(c, dict):
            c = dict(c)
            c["kind"] = "planned_key_claim"
            ev.append(c)

    # ---------------- change log
    actions = []
    used_ids = {i for b in audit.get("blocks", []) for s_ in b["sentences"] for i in s_["ids"]}
    for key in ("keep", "compress", "drop"):
        for ids, e in _plan_ids(plan, key, resolver):
            row = {"action": key, "source_ids": ids, "what": e.get("what") or e.get("how") or "",
                   "reason": e.get("why") or e.get("reason") or ""}
            if key == "drop" and used_ids & set(ids):
                row["action"] = "drop (partly used)"
                row["note"] = "the new text still draws on " + ", ".join(sorted(used_ids & set(ids))) + \
                    " for other facts; only the part named in 'what' was dropped"
            actions.append(row)
    if audit.get("unaccounted"):
        actions.append({"action": "not_used_without_reason", "source_ids": audit["unaccounted"],
                        "reason": "not drawn on in the new text (no number or tag links to it); flagged for reviewer"})
    human = list(plan.get("human_checks") or [])
    for x in facts.get("abstract_vs_body", [])[:8]:
        human.append(f"Source consistency: {x['value']} ({x['source_id']}) {x['note']}")
    for d in plan.get("derived_numbers") or []:
        human.append(f"Derived number {d.get('value')} = {d.get('how')} (from {d.get('from')}): confirm wording")
    if "confidential_or_unpublished" in brief_guess.get("flags", []):
        human.append("Material marked unpublished/confidential: confirm release permission before publishing the new text")
    change_log = {
        "summary": plan.get("summary") or (
            f"Rewrote the source for: {brief.get('audience') or 'the stated audience'}; genre: {brief.get('genre') or 'as instructed'}; "
            f"length {_len_str(audit['stats'].get('length'))}; {len(plan.get('conflicts') or [])} source conflicts and "
            f"{len(plan.get('human_checks') or [])} author checks recorded; {len(errors)} audit errors left."),
        "transformation": {"source": case.get("source"), "target_genre": brief.get("genre"),
                           "audience": brief.get("audience"), "audience_profile": brief.get("audience_profile"),
                           "genre_mapping": plan.get("genre_mapping")},
        "paragraph_actions": actions,
        "term_lock": plan.get("term_lock") or [],
        "edits": plan.get("edits") or [],
        "self_check_rounds": history,
        "human_confirmation": human,
        "material_gaps": plan.get("material_gaps") or [],
        "conflicts": plan.get("conflicts") or [],
        "unresolved": [f"{i['code']}: {i['message']} ({i.get('where') or ''})" for i in errors],
        "heuristic_flags_for_review": {
            "note": "automatic pattern checks left after the writer's last fix round; they are prompts for a human "
                    "check, not confirmed errors (false positives are possible)",
            "items": [f"{i['code']}: {i['message']} ({i.get('where') or ''})" for i in warns
                      if i["code"] in REVIEW_CODES and "Table " not in i["message"][:80]][:8]},
        "comparison_file": files.get("side_by_side_md"),
        "version": {"skill": SKILL_VERSION, "generated_at": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "case_input_version": case.get("case_input_version") or case.get("material_version")},
    }

    status = "completed" if clean.strip() and not errors else ("partial" if clean.strip() else "insufficient_evidence")
    result = {
        "case_id": case.get("case_id"),
        "status": status,
        "deliverable": deliverable,
        "preserved_facts": preserved,
        "evidence_map": ev,
        "change_log": change_log,
        "uncertainty": {
            "audit_errors": len(errors), "audit_warnings": len(warns),
            "limits": ([] if not errors else ["unresolved audit errors listed in change_log.unresolved"])
                      + ([] if previews.get("pdf") else ["no PDF preview could be rendered in this environment; HTML preview provided"])
                      + inventory.get("notes", []),
            "material_inventory": [{k: v for k, v in f.items() if k != "bytes"} for f in inventory.get("files", [])],
        },
    }
    for k in contract:
        if k not in result:
            result[k] = plan.get("extra_fields", {}).get(k) or f"see deliverable/change_log (no separate content for '{k}')"
    return result


def _sentence_with(text, value):
    core = re.sub(r"[^\d.]", "", value)
    for s in re.split(r"(?<=[.;。])\s+", text):
        if core and core in s:
            return s
    return text[:200]


def _strength(s):
    if re.search(r"可能|或许|初步|提示|推测|may|might|suggest|preliminary|could", s, re.I):
        return "qualified (tentative)"
    if re.search(r"计划|拟|将开展|planned|will be", s, re.I):
        return "planned (not yet done)"
    return "reported result (as measured in source)"


def write_outputs(md_tagged, out, title):
    clean = clean_markdown(md_tagged)
    os.makedirs(out, exist_ok=True)
    files = {"clean_text": clean}
    files["markdown"] = os.path.join(out, "deliverable.md")
    write_text(files["markdown"], clean)
    files["tagged_markdown"] = os.path.join(out, "deliverable_tagged.md")
    write_text(files["tagged_markdown"], md_tagged)
    try:
        files["docx"] = md_to_docx(clean, os.path.join(out, "deliverable.docx"))
    except Exception as e:  # noqa
        files["docx"] = None
        files["docx_error"] = str(e)
    files["html"] = os.path.join(out, "deliverable.html")
    write_text(files["html"], md_to_html(clean, title))
    return files


def _len_str(L):
    if not isinstance(L, dict):
        return str(L)
    return f"{L['han_chars']} han chars" if L.get("han_chars", 0) > 50 else f"{L.get('latin_words')} words"


def _group_numbers(nums):
    """One row per draft sentence (sentence text once), each value with its treatment and source ids."""
    rows, at = [], {}
    for n in nums:
        loc = n.get("draft_location")
        if loc not in at:
            at[loc] = {"draft_location": loc, "draft_sentence": n.get("draft_sentence"), "values": []}
            rows.append(at[loc])
        v = {k: n[k] for k in n if k not in ("draft_location", "draft_sentence", "source_excerpt")}
        ex = n.get("source_excerpt")
        if ex:
            exs = at[loc].setdefault("source_excerpts", [])
            if ex not in exs:
                exs.append(ex)
            v["excerpt_no"] = exs.index(ex) + 1
        at[loc]["values"].append(v)
    return rows
