"""Assertion quality checks: verbatim evidence + character offsets, granularity, relation vocabulary, numbers,
hedges, negation, causal vs associative wording, secondary citations, duplicates, scope coverage, rule-based confidence.

Part of npkit (see npkit.py for the command-line interface). Python 3 standard library only."""
import difflib
import glob
import json
import math
import os
import re
import unicodedata
from collections import Counter

from np_util import (_DASHES, _QUOTES, SKILL_ROOT, Paths, elapsed_tag, has_cjk, is_trivial_number, load_index,
                     load_json_lenient, num_equal, numbers_in, write_json)

VOCAB_PATH = os.path.join(SKILL_ROOT, "reference", "relations.json")
NEG_PREDICATES = {"no_effect_on", "not_associated_with", "similar_to", "not_detected_in", "disagrees_with", "no_significant_difference", "no_detected_association"}
ALIASES = {"statement": ("statement", "assertion", "claim", "text", "sentence"),
           "subject": ("subject", "subj", "s"), "predicate": ("predicate", "relation", "rel", "p", "relation_type"),
           "object": ("object", "obj", "o"), "evidence": ("evidence", "evidences", "quotes"),
           "qualifiers": ("qualifiers", "conditions", "context", "qualifier")}


ANAPHOR = re.compile(r"^\W*(?:(?:this|these|that|those|it|its|they|their|such|here|thus|hence|therefore|the latter|the former|both)\b"
                     r"(?!\s+(?:study|paper|work|article|manuscript|report|section|figure|table|research)\b)"
                     r"|(?:\w+\W+){0,7}?(?:this|these|those|such|the latter|the former)\s+(?!study|paper|work|article|manuscript|report|section|figure|table)[a-z]+)"
                     r"|^\W*(?:这|该|此|其|上述|它们?)", re.I)


def load_vocab():
    try:
        return json.load(open(VOCAB_PATH, encoding="utf-8"))
    except Exception:
        return {"relations": [], "cue_words": {}}


def _pick(d, keys):
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def load_assertions(p):
    """Read every JSON batch in /app/work/assertions/ (sorted) plus /app/work/assertions.json; same id -> replace."""
    files = sorted(glob.glob(os.path.join(p.adir, "*.json")))
    single = os.path.join(p.work, "assertions.json")
    if os.path.isfile(single):
        files.append(single)
    order, by_id, problems, extra = [], {}, [], {}
    for f in files:
        try:
            obj, note = load_json_lenient(f)
        except ValueError as exc:
            problems.append({"code": "E-JSON", "where": os.path.basename(f), "msg": str(exc)[:700] + " -> overwrite THIS file with valid JSON"})
            continue
        items = obj
        if isinstance(obj, dict):
            for k in ("coverage_notes", "metadata_notes", "uncertainties", "change_log"):
                if k in obj:
                    extra.setdefault(k, []).extend(obj[k] if isinstance(obj[k], list) else [obj[k]])
            items = obj.get("assertions") or obj.get("claims") or obj.get("items") or ([obj] if _pick(obj, ALIASES["statement"]) else [])
        if not isinstance(items, list):
            problems.append({"code": "E-JSON", "where": os.path.basename(f), "msg": "expected a JSON list of assertions"})
            continue
        for i, a in enumerate(items):
            if not isinstance(a, dict):
                continue
            aid = str(a.get("id") or "A%d" % (len(order) + 1))
            a = dict(a)
            a["id"] = aid
            a["_file"] = os.path.basename(f)
            if aid not in by_id:
                order.append(aid)
            by_id[aid] = a
    return [normalise(by_id[i]) for i in order], problems, extra


def normalise(a):
    out = dict(a)
    for k, keys in ALIASES.items():
        v = _pick(a, keys)
        if k in ("statement", "subject", "predicate", "object") and v is not None and not isinstance(v, str):
            v = json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v)
        out[k] = v
    for k in ("gloss", "uncertainty", "split_from", "confidence"):
        if out.get(k) is not None and not isinstance(out[k], str):
            out[k] = json.dumps(out[k], ensure_ascii=False) if isinstance(out[k], (list, dict)) else str(out[k])
    cb = out.get("confidence_basis")
    if cb is not None and not isinstance(cb, str):
        out["confidence_basis"] = "; ".join(map(str, cb)) if isinstance(cb, list) else str(cb)
    ev = out.get("evidence") or []
    if isinstance(ev, (dict, str)):
        ev = [ev]
    evn = []
    for e in ev:
        if isinstance(e, str):
            e = {"quote": e}
        if not isinstance(e, dict):
            continue
        e = dict(e)
        e["paragraph_id"] = str(_pick(e, ("paragraph_id", "block_id", "source_id", "para_id", "id", "location", "paragraph")) or "")
        qv = _pick(e, ("quote", "text", "snippet", "excerpt")) or ""
        e["quote"] = " ".join(map(str, qv)) if isinstance(qv, list) else str(qv)
        e["type"] = str(e.get("type") or e.get("kind") or "direct").lower()
        evn.append(e)
    out["evidence"] = evn
    q = out.get("qualifiers")
    out["qualifiers"] = q if isinstance(q, dict) else ({"condition": q} if q else {})
    out["predicate"] = re.sub(r"[\s\-]+", "_", str(out.get("predicate") or "").strip().lower())
    out["polarity"] = str(a.get("polarity") or ("negative" if out["predicate"] in NEG_PREDICATES else "positive")).lower()
    out["modality"] = str(a.get("modality") or "asserted").lower()
    out["claim_type"] = str(a.get("claim_type") or a.get("kind") or "finding").lower()
    out["support"] = str(a.get("support") or "supported").lower()
    return out


# ---------------------------------------------------------------- verbatim location with character offsets
def _nmap(text, drop_punct=False):
    """Character-level normalisation keeping a map to original offsets (whitespace removed)."""
    chars, idx = [], []
    for i, ch in enumerate(text or ""):
        c = unicodedata.normalize("NFKC", ch).translate(_DASHES).translate(_QUOTES).lower()
        for cc in c:
            if cc.isspace() or cc in "­​﻿":
                continue
            if drop_punct and not (cc.isalnum() or cc in ".-"):
                continue
            chars.append(cc)
            idx.append(i)
    return "".join(chars), idx


def locate(quote, text):
    """Return (status, start, end, score): exact | loose | near | absent; offsets into the original text."""
    if not quote or len(quote.strip()) < 3:
        return "empty", None, None, 0.0
    for status, dp in (("exact", False), ("loose", True)):
        q, _ = _nmap(quote, dp)
        t, m = _nmap(text, dp)
        if q and q in t:
            s = t.find(q)
            cut = None
            while s >= 0:
                a0, a1 = m[s], m[s + len(q) - 1] + 1
                left_cut = text[a0:a0 + 1].isdigit() and a0 > 0 and (text[a0 - 1].isdigit() or (text[a0 - 1] == "." and a0 > 1 and text[a0 - 2].isdigit()))
                right_cut = text[a1 - 1:a1].isdigit() and a1 < len(text) and (text[a1].isdigit() or (text[a1] == "." and text[a1 + 1:a1 + 2].isdigit()))
                if not (left_cut or right_cut):
                    return status, a0, a1, 1.0
                cut = cut or (a0, a1)
                s = t.find(q, s + 1)
            if cut:
                return "cut", cut[0], cut[1], 0.0
    q, _ = _nmap(quote)
    t, m = _nmap(text)
    if not q or not t:
        return "absent", None, None, 0.0
    sm = difflib.SequenceMatcher(None, t, q, autojunk=False)
    blk = max(sm.get_matching_blocks(), key=lambda b: b.size)
    if blk.size == 0:
        return "absent", None, None, 0.0
    s0 = max(0, blk.a - blk.b)
    win = t[s0:s0 + len(q)]
    score = difflib.SequenceMatcher(None, win, q, autojunk=False).ratio()
    if score >= 0.85 and win:
        return "near", m[s0], m[min(len(m) - 1, s0 + len(win) - 1)] + 1, round(score, 3)
    return "absent", None, None, round(score, 3)


def sentence_ids(block, start, end):
    ids = [i + 1 for i, (a, b) in enumerate(block.get("sentences") or []) if a < end and b > start]
    if not ids:
        return ""
    return "S%d" % ids[0] if len(ids) == 1 else "S%d-S%d" % (ids[0], ids[-1])


def find_elsewhere(quote, idx, limit=3):
    hits = []
    q, _ = _nmap(quote, True)
    if len(q) < 8:
        return hits
    for bid, b in idx.items():
        if q in _nmap(b["text"], True)[0]:
            hits.append(bid)
            if len(hits) >= limit:
                break
    return hits


# ---------------------------------------------------------------- lexical helpers
STOP = set("the a an of in on at to for with by from and or as is are was were be been being that this these those which "
           "than then its it their there into onto over under between among within without per via both all each "
           "using used use based also not no had has have each other".split())


def content_words(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    return {w for w in re.findall(r"[a-z][a-z0-9\-]{2,}", s) if w not in STOP} | set(re.findall(r"[一-鿿]{2}", s))


def stem_overlap(a_words, b_words):
    if not a_words:
        return 1.0
    hit = 0
    for w in a_words:
        if w in b_words or any(len(w) >= 4 and (x.startswith(w[:4]) or w.startswith(x[:4])) for x in b_words if len(x) >= 4):
            hit += 1
    return hit / len(a_words)


def cue_hit(text, cues):
    txt = re.sub(r"\bMay\s+\d|\d\s+May\b|\bin May\b", " ", text or "")  # the month
    tl = " " + txt.lower() + " "
    for c in cues:
        cs = c.strip()
        if re.match(r"[a-z]", cs):
            tail = r"(?![a-z])" if len(cs) <= 5 or c.endswith(" ") else ""
            if re.search(r"(?<![a-z])" + re.escape(cs) + tail, tl):
                return cs
        elif cs in tl:
            return cs
    return None


RELATION_IN_OBJECT = re.compile(r"^\W*(?:provides?|providing|lays?|laying|enables?|enabling|is used|are used|used to|allows?|"
                                r"shows?|demonstrates?|should|could|would|between|for|groundwork|is|are|was|were|has|have|that|which)\b|"
                                r"^\W*(?:奠定|提供(?:了)?基础|用于|使得|实现了|表明|证明|应当|应该|在.*之间)", re.I)
COMPOUND_EN = re.compile(r";|\bwhereas\b|\bwhile\b|\bbut\b|\balthough\b|\bas well as\b|, and (?:it |they |this |the )?\w+(?:ed|es|s)\b", re.I)
COMPOUND_ZH = re.compile(r"[；;]|，而|并且|同时|但是|，但|以及.*[增降高低]")


def compound_reasons(stmt):
    r = []
    if not stmt:
        return r
    words = len(re.findall(r"\w+", stmt)) if not has_cjk(stmt) else len(stmt) // 2
    if words > 45:
        r.append("long (%d words)" % words)
    m = (COMPOUND_ZH if has_cjk(stmt) else COMPOUND_EN).search(stmt)
    if m:
        r.append("joined clauses ('%s')" % m.group(0).strip())
    nums = [n for n in numbers_in(re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", stmt)) if not is_trivial_number(n)]  # statistics in brackets belong to their value
    if len(set(nums)) >= 5:
        r.append("%d distinct numbers" % len(set(nums)))
    elif len(set(nums)) >= 2 and re.search(r"\d[^;]{0,80}(\band\b|\bof whom\b|\u548c|\u53ca)[^;]{0,80}\d", stmt) and not re.search(r"between [^;]{0,30}\d[^;]{0,20}\band\b", stmt):
        r.append("several values joined by 'and' (one assertion per value unless they form one table row)")
    return r


# ---------------------------------------------------------------- main check
HOPE_CUE = re.compile(r"\b(?:we hope|hope to|hopefully|we plan|plan to|future (?:work|stud|research)|in (?:the )?future|"
                      r"we intend|intend to|we aim to|aims? to|will be (?:used|extended|applied)|remains? to be|should be|"
                      r"would|ultimately|expect)\b|希望|计划|未来|拟|有望|将来", re.I)
NOHEDGE_EXTRA = ["semiquantitative", "semi-quantitative", "approximately", "roughly", "preliminary", "tentative", "suggestive",
                 "believe", "assume", "assuming", "preclude", "ruled out", "rule out", "exclude", "excluded", "possib", "perhaps", "consistent with", "speculate", "propose", "unclear", "uncertain", "tend", "partially", "partly",
                 "推断", "认为", "初步", "大致"]
POINTER = re.compile(r"^\W*(?:\w+\W+){0,10}?(?:are|is)\s+(?:shown|given|listed|presented|plotted)\s+in\s+"
                     r"(?:the\s+)?(?:fig|table|s\d|supplement|supporting)", re.I)
LINK_POINTER = re.compile(r"\b(?:are|is)\s+(?:compared|summari[sz]ed)\s+in\s+(?:the\s+)?(?:fig|table|s\d)|^\W*(?:in\s+)?(?:fig(?:ure)?|table)\s*\d", re.I)
BODY_SKIP_ROLES = ("abstract", "figure_caption", "text", "table_layout", "references", "reference", "title", "metadata")


def _stems(text):
    return {w[:5] for w in content_words(text)}


def body_candidates(a, body_sents, idf, top=2, floor=0.33):
    """Body sentences that may restate an abstract-only assertion: IDF-weighted cosine over 5-letter stems of the
    abstract quote, +0.1 when a non-trivial number recurs. A hint only; the agent decides whether it states the result."""
    q = " ".join(e.get("exact_text") or e["quote"] for e in a["evidence"] if not e.get("_scope"))
    cw = _stems(q)
    nums = {n for n in numbers_in(q) if not is_trivial_number(n)}
    if len(cw) < 3:
        return []
    na = math.sqrt(sum(idf(w) ** 2 for w in cw))
    out = []
    for pid, k, s, sw in body_sents:
        inter = cw & sw
        if not inter:
            continue
        sc = sum(idf(w) ** 2 for w in inter) / (na * math.sqrt(sum(idf(w) ** 2 for w in sw)))
        if nums and any(num_equal(n, m) for n in nums for m in numbers_in(s)):
            sc += 0.1
        out.append((round(sc, 2), pid, k, s))
    out.sort(key=lambda t: -t[0])
    return [t for t in out[:top] if t[0] >= floor]


def check_all(p):
    idx = load_index(p)
    meta = json.load(open(p.meta, encoding="utf-8")) if os.path.exists(p.meta) else {}
    vocab = load_vocab()
    rel = {r["id"]: r for r in vocab.get("relations", [])}
    cues = vocab.get("cue_words", {})
    hedge = cues.get("hedge_en", []) + cues.get("hedge_zh", [])
    neg = cues.get("negation_en", []) + cues.get("negation_zh", [])
    assoc = cues.get("association_en", []) + cues.get("association_zh", [])
    causal_cue = cues.get("causal_en", []) + cues.get("causal_zh", [])
    necessity = cues.get("necessity_en", []) + cues.get("necessity_zh", [])
    A, problems, extra = load_assertions(p)
    try:
        from np_export import _user_meta
        um = _user_meta(p)
        for k in ("coverage_notes", "uncertainties"):
            v = um.get(k)
            if v:
                extra.setdefault(k, []).extend(v if isinstance(v, list) else [v])
    except Exception:
        um = {}
    F = list(problems)
    # scope_conditions in np_meta: a validity condition stated once and attached to every listed assertion
    byid = {a["id"]: a for a in A}
    for k, sc in enumerate(um.get("scope_conditions") or [] if isinstance(um, dict) else []):
        if not isinstance(sc, dict):
            continue
        cond, pid, q = str(sc.get("condition") or "").strip(), str(sc.get("paragraph_id") or ""), str(sc.get("quote") or "")
        ids = sc.get("applies_to") or []
        if not (cond and pid and q):
            F.append({"code": "E-FIELD", "where": "np_meta.scope_conditions[%d]" % k, "msg": "needs condition, paragraph_id, quote and applies_to"})
            continue
        if not ids:
            F.append({"code": "W-SCOPE-COND", "where": "np_meta.scope_conditions[%d]" % k, "msg": "applies_to is empty: list every assertion that states the limited conclusion"})
        elif len(ids) > 6:
            F.append({"code": "W-SCOPE-WIDE", "where": "np_meta.scope_conditions[%d]" % k, "severity": "WARN",
                      "msg": "condition attached to %d assertions: that is study framing, not a limit on specific conclusions. Move it to "
                             "np_meta study_conditions (stated once in result.json) and keep applies_to for the conclusions the source itself limits" % len(ids)})
        for aid in ids:
            a = byid.get(str(aid))
            if not a:
                F.append({"code": "E-FIELD", "where": "np_meta.scope_conditions[%d]" % k, "msg": "unknown assertion id %s" % aid})
                continue
            qual = a["qualifiers"]
            old_c = str(qual.get("condition") or "")
            if cond.lower() not in old_c.lower():
                qual["condition"] = (old_c + "; " if old_c else "") + cond
            if not any(e["paragraph_id"] == pid and e["quote"] == q for e in a["evidence"]):
                a["evidence"].append({"paragraph_id": pid, "quote": q, "type": "scope_condition", "_scope": True})

    # link_evidence in np_meta: {"A05": ["C01-P012 S2"]} attaches that whole body sentence as direct evidence
    le = um.get("link_evidence") if isinstance(um, dict) else None
    for aid, refs in (le.items() if isinstance(le, dict) else []):
        a = byid.get(str(aid))
        if not a:
            F.append({"code": "E-FIELD", "where": "np_meta.link_evidence", "msg": "unknown assertion id %s" % aid})
            continue
        for ref in (refs if isinstance(refs, list) else [refs]):
            m_ = re.match(r"\s*(\S+)\s+S(\d+)\s*$", str(ref))
            b_ = idx.get(m_.group(1)) if m_ else None
            sents_ = (b_ or {}).get("sentences") or []
            if not m_ or not b_ or not (1 <= int(m_.group(2)) <= len(sents_)):
                F.append({"code": "E-FIELD", "where": "np_meta.link_evidence.%s" % aid, "msg": "'%s' is not 'PARAGRAPH_ID S<n>' of an indexed sentence" % ref})
                continue
            x_, y_ = sents_[int(m_.group(2)) - 1]
            q_ = b_["text"][x_:y_].strip()
            # a link must restate the claim: same-language overlap with the statement (or with its own quotes when the
            # statement is in another language) >= 0.3 either way, and not a pointer ("shown in Fig 4", "listed in Table 3")
            st_ = str(a.get("statement") or "")
            ref_ = st_ if has_cjk(st_) == has_cjk(q_) else " ".join(str(e.get("quote") or "") for e in a["evidence"] if not e.get("_scope"))
            ov_ = max(stem_overlap(content_words(ref_), content_words(q_)), stem_overlap(content_words(q_), content_words(ref_)))
            if ov_ < 0.3 or POINTER.search(q_) or LINK_POINTER.search(q_):
                F.append({"code": "I-LINK-DROPPED", "where": "np_meta.link_evidence.%s" % aid, "severity": "INFO",
                          "msg": "%s not attached: it does not restate this claim (word overlap %.2f or a figure/table pointer); no action needed" % (ref, ov_)})
                continue
            if q_ and not any(e["paragraph_id"] == m_.group(1) and e["quote"].strip() == q_ for e in a["evidence"]):
                a["evidence"].append({"paragraph_id": m_.group(1), "quote": q_, "type": "direct", "_link": True})

    def add(code, aid, msg, sev=None):
        F.append({"code": code, "where": aid, "msg": msg, "severity": sev or ("ERROR" if code.startswith("E-") else "WARN")})

    seen_quotes = {}
    for a in A:
        aid = a["id"]
        a["_qc"] = []
        for f in ("statement", "subject", "predicate", "object"):
            if not a.get(f):
                add("E-FIELD", aid, "missing %s" % f)
        if a["predicate"] and a["predicate"] not in rel:
            sug = difflib.get_close_matches(a["predicate"], list(rel), n=2, cutoff=0.4)
            add("E-PREDICATE", aid, "predicate '%s' not in reference/relations.json%s" % (
                a["predicate"], (" (closest: %s)" % ", ".join(sug)) if sug else ""))
        stmt = str(a.get("statement") or "")
        cr = compound_reasons(stmt)
        if cr:
            add("W-COMPOUND", aid, "may hold more than one claim: %s -> split into atomic assertions (keep shared conditions in qualifiers)" % "; ".join(cr))
        nf = a["support"] in ("not_found", "not_reported", "unsupported", "no_evidence")
        if not a["evidence"] and not nf:
            add("E-NO-EVIDENCE", aid, "no evidence item (or set support='not_found' and explain in uncertainty)")
        ev_text, ev_sent_text, blocks_used, ev_cover, ev_pos = [], [], [], [], []
        for k, e in enumerate(a["evidence"], 1):
            where = "%s.e%d" % (aid, k)
            b = idx.get(e["paragraph_id"])
            if not b:
                hits = find_elsewhere(e["quote"], idx) if e["quote"] else []
                add("E-PARA", where, "paragraph_id '%s' not in the source index%s" % (
                    e["paragraph_id"], ("; quote found in %s" % ", ".join(hits)) if hits else ""))
                e["match"] = "unknown_paragraph"
                continue
            st, s0, s1, sc = locate(e["quote"], b["text"])
            e["match"], e["match_score"] = st, sc
            if st == "cut":
                add("E-QUOTE", where, "quote starts or ends inside a number in %s (e.g. '12' cut from '125'): quote whole numbers" % e["paragraph_id"])
                continue
            if st in ("absent", "empty"):
                hits = find_elsewhere(e["quote"], idx)
                add("E-QUOTE", where, "quote not found verbatim in %s%s (copy the exact source words; no paraphrase, translation or '...')" % (
                    e["paragraph_id"], ("; it IS in %s" % ", ".join(hits)) if hits else ""))
                continue
            if st == "near":
                add("W-QUOTE-NEAR", where, "quote differs slightly from the source (similarity %.2f); the export uses the exact source span" % sc)
            exact = b["text"][s0:s1]
            e["exact_text"] = exact
            e["char_start"], e["char_end"] = s0, s1
            e["sentence"] = sentence_ids(b, s0, s1)
            e["section"], e["page"], e["role"], e["file"] = b.get("section"), b.get("page"), b.get("role_hint"), b.get("file")
            sents = b.get("sentences") or [(0, len(b["text"]))]
            covering = [b["text"][x:y] for x, y in sents if x < s1 and y > s0]
            sent_start = min([x for x, y in sents if x < s1 and y > s0] or [s0])
            ev_text.append(exact)  # numbers in a scope condition are traced to its quote too
            blocks_used.append(b)
            if e.get("_scope"):
                continue  # a scope quote is context: not support, hedge, antecedent or length evidence for the claim
            ev_sent_text.append(b["text"][max(sent_start, s0 - 40):s1])  # the quote plus the lead-in of its clause
            ev_pos.append((e["paragraph_id"], s0, exact, where))
            ev_cover.append(" ".join(covering))
            nwords = len(re.findall(r"\w+", exact)) if not has_cjk(exact) else len(exact) // 2
            if nwords > 70 or (len(sents) > 2 and s1 - s0 > 0.8 * len(b["text"])):
                add("W-EVIDENCE-LONG", where, "evidence is %d words / most of the paragraph: cut to the minimal sufficient sentence(s)" % nwords)
            near_q = b["text"][max(sent_start, s0 - 40):min(len(b["text"]), s1 + 15)]
            if b.get("cites_others") and re.search(r"\[\d+(?:[,–\-]\s*\d+)*\]|\(\w[\w\- ]+ et al\.?,? \d{4}\)|\bet al\b", near_q) and \
                    a["claim_type"] in ("finding", "measurement") and e["type"] == "direct":
                add("W-SECONDARY", where, "evidence sentence cites other work: if the claim belongs to the cited study, set claim_type=background and evidence type=background_citation")
            key = (e["paragraph_id"], s0, s1)
            if key in seen_quotes and seen_quotes[key] != aid:
                add("I-SHARED-EVIDENCE", where, "same span as %s (fine for split claims from one sentence)" % seen_quotes[key], "INFO")
            seen_quotes.setdefault(key, aid)
        # an evidence span that opens with an anaphor needs its antecedent span as well
        for pid, s0_, exact_, where_ in ev_pos:
            m = ANAPHOR.search(exact_)
            if m and not any(q == pid and t < s0_ for q, t, _x, _w in ev_pos) and not any(q != pid for q, _t, _x, _w in ev_pos):
                add("W-ANTECEDENT", where_, "quote depends on an antecedent ('%s'): add the earlier sentence that says what it refers to as another evidence item (same or preceding paragraph)" % m.group(0).strip())
        evid = " ".join(ev_text)
        sent_all = " ".join(ev_sent_text)
        para_all = " ".join(b["text"] for b in blocks_used)
        # numbers in statement + qualifiers must be in the evidence
        qual_txt = " ".join(str(v) for v in a["qualifiers"].values() if v not in (None, ""))
        if evid:
            ci = re.compile(r"\b(?:95|90|99)\s*%\s*(?:CI|confidence)|95%CI", re.I)
            stmt_nums = set(x for x in numbers_in(ci.sub(" ", stmt)) if not is_trivial_number(x))
            for n in sorted(stmt_nums | set(x for x in numbers_in(ci.sub(" ", qual_txt)) if not is_trivial_number(x))):
                if any(num_equal(n, m) for m in numbers_in(evid)):
                    continue
                if any(num_equal(n, m) for m in numbers_in(para_all)):
                    add("W-NUM-QUOTE", aid, "number %s (%s) is in the cited paragraph but not in any quote: add the sentence that states it as evidence" % (n, "statement" if n in stmt_nums else "qualifier"))
                else:
                    add("E-NUM", aid, "number %s is not in any cited evidence paragraph (check value or cite the table/paragraph that reports it)" % n)
        if sent_all:
            h = cue_hit(sent_all, hedge)
            if h and a["modality"] in ("asserted", "fact", "definite") and a["claim_type"] != "method":
                add("W-HEDGE", aid, "source sentence is hedged ('%s') but modality is asserted: set modality=hedged (or speculative) and keep the hedge in the statement" % h)
            if not h and a["modality"] in ("hedged", "speculative") and a["claim_type"] != "background" and not HOPE_CUE.search(sent_all) and not cue_hit(sent_all, NOHEDGE_EXTRA):
                add("W-OVERHEDGE", aid, "modality is %s but the quoted sentence(s) carry no hedge or plan word: the source states it "
                    "outright, so use modality=asserted (an author conclusion stays claim_type=interpretation)" % a["modality"])
            n_ = cue_hit(sent_all, neg)
            if n_ and a["polarity"] == "positive" and a["predicate"] not in NEG_PREDICATES:
                add("W-NEGATION", aid, "source sentence contains a negation ('%s'); confirm polarity/predicate (e.g. not_associated_with, no_effect_on, similar_to)" % n_.strip())
            r = rel.get(a["predicate"], {})
            if a["predicate"] == "requires" and not cue_hit(sent_all, necessity):
                add("W-REQUIRES", aid, "'requires' asserts necessity but the quoted sentence states none: use 'uses' (or used_for) unless the source says need/require/must")
            if r.get("group") in ("causal",) and cue_hit(sent_all, assoc) and not cue_hit(sent_all, causal_cue):
                add("W-CAUSAL", aid, "causal predicate '%s' on associational evidence: use an association predicate" % a["predicate"])
            if r.get("group") == "association" and cue_hit(stmt, causal_cue):
                add("W-CAUSAL", aid, "statement uses causal wording ('%s') with an association predicate: reword" % cue_hit(stmt, causal_cue))
            if not (has_cjk(stmt) ^ has_cjk(sent_all)):
                ov = stem_overlap(content_words(stmt), content_words(" ".join(ev_cover)))
                if ov < 0.34:
                    miss = sorted(w for w in content_words(stmt) if stem_overlap({w}, content_words(" ".join(ev_cover))) == 0)[:6]
                    add("W-SUPPORT", aid, "only %d%% of the statement's content words occur in the quoted sentence(s) (missing: %s): quote the words that support them, or narrow the statement" % (ov * 100, ", ".join(miss)))
                subj = content_words(str(a.get("subject") or ""))
                if subj and stem_overlap(subj, content_words(para_all)) == 0:
                    add("W-SUBJECT", aid, "no word of the subject '%s' occurs in the cited paragraph(s): subject confusion or wrong evidence?" % a.get("subject"))
        # triple readability: no relation or verb phrase restated in the object, no tautology
        subj_s, obj_s = str(a.get("subject") or ""), str(a.get("object") or "")
        if subj_s and obj_s and content_words(subj_s) and content_words(subj_s) == content_words(obj_s):
            add("W-TRIPLE", aid, "subject and object are the same entity: name what the subject relates to (value, comparator, target)")
        m_rel = RELATION_IN_OBJECT.search(obj_s)
        if m_rel and a["predicate"] != "has_value":
            add("W-TRIPLE", aid, "object starts with a relation/verb phrase ('%s'): put the relation in the predicate (compared_with, "
                "consistent_with, sufficient_for, provides_basis_for, has_limitation ...) and make the object the entity, value or comparator"
                % m_rel.group(0).strip())
        a["_confidence_rule"] = rule_confidence(a, F)
    # duplicates
    toks = [(a["id"], content_words(str(a.get("statement") or ""))) for a in A]
    for i in range(len(toks)):
        for j in range(i + 1, len(toks)):
            x, y = toks[i][1], toks[j][1]
            nx = set(numbers_in(str(A[i].get("statement") or ""))) | {A[i]["predicate"]}
            ny = set(numbers_in(str(A[j].get("statement") or ""))) | {A[j]["predicate"]}
            if x and y and len(x & y) / len(x | y) >= 0.8 and nx == ny:
                add("W-DUPLICATE", toks[j][0], "near-duplicate of %s: merge (keep both evidence items) or make the difference explicit" % toks[i][0])
    # scope coverage
    req = meta.get("required_ids") or []
    covered = {e["paragraph_id"] for a in A for e in a["evidence"]}
    noted = " ".join(json.dumps(x, ensure_ascii=False) for x in extra.get("coverage_notes", []))
    miss = [r for r in req if r not in covered and r not in noted]
    if miss:
        add("W-SCOPE", "scope", "required paragraphs without any assertion or coverage note: %s" % " ".join(miss))
    # sentence coverage: every substantive sentence of a required paragraph is quoted by an assertion or noted
    notes_l = [json.dumps(x, ensure_ascii=False) if not isinstance(x, str) else x for x in extra.get("coverage_notes", [])]
    for r in req:
        b = idx.get(r)
        if not b or r in miss:
            continue
        for k, (x, y) in enumerate(b.get("sentences") or [], 1):
            sent = b["text"][x:y].strip()
            if (len(re.findall(r"\w+", sent)) < 6 and not has_cjk(sent)) or POINTER.search(sent):
                continue
            if any(e["paragraph_id"] == r and not e.get("_scope") and e.get("char_start") is not None and
                   e["char_start"] < y and e["char_end"] > x for a in A for e in a["evidence"]):
                continue
            if any(r in n and (re.search(r"\bS%d\b" % k, n) or sent[:40] in n) for n in notes_l):
                continue
            add("W-UNCOVERED", "%s.S%d" % (r, k), "required sentence not represented: '%s' -> add an assertion quoting it, or a "
                "coverage_notes entry {\"paragraph_id\":\"%s\",\"sentence\":\"S%d\",\"note\":\"why no distinct claim\"}" % (
                    sent[:90] + ("..." if len(sent) > 90 else ""), r, k))
    # abstract-only evidence: point to body sentences (results/discussion/conclusions) that may state the same result
    body_sents = []
    for b in idx.values():
        if b.get("role_hint") in BODY_SKIP_ROLES or str(b.get("id", "")).startswith("material-"):
            continue
        for k, (x, y) in enumerate(b.get("sentences") or [], 1):
            s = b["text"][x:y].strip()
            sw = _stems(s)
            if len(sw) >= 4:
                body_sents.append((b["id"], k, s, sw))
    df = Counter(w for _p, _k, _s, sw in body_sents for w in sw)
    idf = lambda w, n=len(body_sents): math.log((n + 1) / (df.get(w, 0) + 1)) + 1
    n_abs = 0
    for a in A:
        own = [e for e in a["evidence"] if not e.get("_scope")]
        if not own or not all(e.get("role") == "abstract" for e in own):
            continue
        n_abs += 1
        cands = body_candidates(a, body_sents, idf)
        if cands:
            add("W-ABSTRACT-ONLY", a["id"], "abstract-only evidence; body may restate it: " + " | ".join(
                "%s S%d \"%s\" (%.2f)" % (pid, k, re.sub(r"\s+", " ", s)[:70] + ("..." if len(s) > 70 else ""), sc) for sc, pid, k, s in cands))
    stats = {"assertions": len(A), "evidence_items": sum(len(a["evidence"]) for a in A),
             "exact_or_loose": sum(1 for a in A for e in a["evidence"] if e.get("match") in ("exact", "loose")),
             "near": sum(1 for a in A for e in a["evidence"] if e.get("match") == "near"),
             "errors": sum(1 for f in F if f.get("severity", "ERROR") == "ERROR" or f["code"].startswith("E-")),
             "warnings": sum(1 for f in F if f["code"].startswith("W-")),
             "required_paragraphs": len(req), "required_missing": miss,
             "predicates": sorted({a["predicate"] for a in A}), "abstract_only": n_abs,
             "linked_body_evidence": sum(1 for a in A for e in a["evidence"] if e.get("_link"))}
    return A, F, stats, extra


def rule_confidence(a, F):
    """Reproducible confidence rule: start 3 (high); minus 1 for each weakening condition; floor 1 (low)."""
    mine = [f["code"] for f in F if str(f.get("where", "")).split(".")[0] == a["id"]]
    reasons, score = [], 3
    if a["modality"] not in ("asserted", "fact", "definite"):
        score -= 1
        reasons.append("hedged/speculative in source")
    own = [e for e in a["evidence"] if not e.get("_scope")]
    if own and all(e["type"] != "direct" for e in own):
        score -= 1
        reasons.append("only indirect/background evidence")
    if own and all((e.get("role") == "abstract") for e in own):
        reasons.append("evidence cited from the abstract only")
        score -= 1
    support_flags = ("W-QUOTE-NEAR", "W-SUPPORT", "W-ANTECEDENT")  # evidence-support flags only; wording heuristics stay in qc_report
    if any(c in mine for c in support_flags):
        score -= 1
        reasons.append("open evidence-support flag: %s" % ",".join(sorted(set(c for c in mine if c in support_flags))))
    if any(c.startswith("E-") for c in mine) or not a["evidence"]:
        score = 1
        reasons.append("evidence missing or not verified")
    if a["claim_type"] in ("interpretation", "hypothesis", "speculation") and score > 2:
        score = 2
        reasons.append("author interpretation, not a direct result")
    score = max(1, score)
    if not reasons:
        reasons.append("direct verbatim evidence located; no hedge in the source; no open evidence-support flag")
    return {"level": {3: "high", 2: "medium", 1: "low"}[score], "rule_reasons": reasons}


def print_findings(F, stats, limit=25):
    order = {"E": 0, "W": 1, "I": 2}
    Fs = sorted(F, key=lambda f: order.get(f["code"][0], 3))
    grouped = ("W-ABSTRACT-ONLY",)
    main = [f for f in Fs if not f["code"].startswith("I-") and f["code"] not in grouped]
    shown = main[:limit]
    for f in shown:
        print("%s %s [%s] %s" % ("ERROR" if f["code"].startswith("E-") else "WARN ", f["code"], f["where"], f["msg"]))
    ab = [f for f in Fs if f["code"] == "W-ABSTRACT-ONLY"]
    if ab:
        print("WARN W-ABSTRACT-ONLY: %d assertions cite only the abstract. Where a listed body sentence states the same result "
              "(same subject, relation, value), attach it via np_meta.json \"link_evidence\": {\"A05\": [\"P-ID S<n>\"]}; "
              "skip candidates that do not:" % len(ab))
        for f in ab:
            print("  %s: %s" % (f["where"], f["msg"].split(": ", 1)[-1]))
    for f in Fs:
        if f["code"] == "I-LINK-DROPPED":
            print("INFO I-LINK-DROPPED [%s] %s" % (f["where"], f["msg"]))
    rest = len(main) - len(shown)
    if rest > 0:
        print("... %d more findings (see /app/work/np/qc.json)" % rest)
    print("SUMMARY assertions=%(assertions)d evidence=%(evidence_items)d verbatim=%(exact_or_loose)d near=%(near)d "
          "errors=%(errors)d warnings=%(warnings)d" % stats + (" required_missing=%d" % len(stats["required_missing"]) if stats["required_paragraphs"] else ""))


def cmd_check(a):
    p = Paths(a)
    A, F, stats, extra = check_all(p)
    write_json(os.path.join(p.np, "qc.json"), {"stats": stats, "findings": F})
    print_findings(F, stats)
    if not A:
        print("No assertions yet: write a JSON list to %s/batch1.json (see SKILL.md step 3)." % p.adir)
    else:
        try:
            from np_export import export_all
            export_all(p, A, F, stats, extra, final=False)
            print("partial result.json refreshed (status partial until build).")
        except Exception as exc:  # never fail check because of export
            print("note: partial export skipped (%s)" % exc)
    print(elapsed_tag(p))
