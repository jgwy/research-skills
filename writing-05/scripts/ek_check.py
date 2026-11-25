"""Ledger and draft validation (quotes, locators, numbers, wording vs grade, claim tags) and the check command.

Part of evidence_kit (see evidence_kit.py for the command-line interface). Stdlib only."""
import difflib
import io
import json
import os
import re
import sys

from ek_util import (Paths, SKILL_ROOT, TAG_RE, elapsed_tag, is_trivial_number, load_index, load_json_lenient,
    norm, norm_loose, num_equal, numbers_in, read_text, split_sentences, tags_of)


# ----------------------------------------------------------------------------------------------------------
# ledger / draft checks
# ----------------------------------------------------------------------------------------------------------

GRADES = {"A", "B", "C", "D"}
SUPPORT = {"supported", "partial", "not_supported", "conflicting", "not_found"}
ROLES = {"own_result", "method", "author_interpretation", "secondary_citation", "background", "metadata",
         "derived", "planned", "other"}

LEX_PATH = os.path.join(SKILL_ROOT, "reference", "wording_lexicon.json")


def load_lexicon():
    try:
        return json.load(open(LEX_PATH, encoding="utf-8"))
    except Exception:
        return {"strong": [], "causal": [], "general": [], "hedge": []}


def match_quote(quote, block_text):
    """Return (status, score). status in exact|loose|near|absent."""
    q, t = norm(quote), norm(block_text)
    if not q:
        return "empty", 0.0
    if q in t:
        return "exact", 1.0
    ql, tl = norm_loose(quote), norm_loose(block_text)
    if ql and ql in tl:
        return "loose", 0.99
    # near: best window similarity
    best = 0.0
    if len(q) <= len(t):
        step = max(1, len(q) // 4)
        for i in range(0, len(t) - len(q) + 1, step):
            r = difflib.SequenceMatcher(None, q, t[i:i + len(q)]).ratio()
            if r > best:
                best = r
        # refine around best
    else:
        best = difflib.SequenceMatcher(None, q, t).ratio()
    return ("near" if best >= 0.85 else "absent"), round(best, 3)


def locate_quote_anywhere(quote, idx, limit=3):
    q, ql = norm(quote), norm_loose(quote)
    hits = []
    for bid, b in idx.items():
        t = norm(b["text"])
        if q and q in t:
            hits.append(bid)
        elif ql and ql in norm_loose(b["text"]):
            hits.append(bid)
        if len(hits) >= limit:
            break
    return hits


_NEG_ZH = ("不", "未", "非", "无", "勿", "避免", "而非")
_NEG_EN = re.compile(r"\b(not|no|never|cannot|can't|nor|without|rather than|avoid|instead of)\b(?! only\b)[^.;,]{0,40}$", re.I)


def lex_hits(text, words, skip_negated=True):
    """Lexicon hits; with skip_negated, hits inside a negated phrase ('不宜写成共识', 'does not prove') are ignored."""
    tl = (text or "").lower()
    out = []
    for w in words:
        w2 = w.lower()
        if re.search(r"[\u4e00-\u9fff]", w2):
            pos = [m.start() for m in re.finditer(re.escape(w2), tl)]
        else:
            pos = [m.start() for m in re.finditer(r"(?<![a-z])" + re.escape(w2) + r"(?![a-z])", tl)]
        if not pos:
            continue
        if skip_negated:
            def negated(i):
                before = tl[max(0, i - 8):i]
                for ex in ("不仅", "不只", "不但", "无疑", "无论"):
                    before = before.replace(ex, "")
                if any(n in before for n in _NEG_ZH):
                    return True
                return bool(_NEG_EN.search(tl[max(0, i - 60):i]))
            pos = [i for i in pos if not negated(i)]
        if pos:
            out.append(w)
    return out


def check_all(p, quiet=False):
    """Return (ledger, findings, stats). findings = list of dict(level, where, msg)."""
    idx = load_index(p)
    lex = load_lexicon()
    F = []

    def add(level, where, msg):
        F.append({"level": level, "where": where, "msg": msg})

    if not idx:
        add("ERROR", "index", "source index missing or empty; run init first (or record that no material was readable)")
    jl = os.path.join(p.work, "claims.jsonl")
    meta_p = os.path.join(p.work, "ledger_meta.json")
    if not os.path.exists(p.ledger) and not os.path.exists(jl):
        add("ERROR", "ledger", "neither %s nor %s exists: write claims (templates/ledger_template.json)" % (jl, p.ledger))
        return None, F, {}
    ledger = {}
    if os.path.exists(p.ledger):
        try:
            ledger, repaired = load_json_lenient(p.ledger)
            if repaired:
                add("WARN", "ledger", "ledger.json " + repaired)
        except ValueError as exc:
            add("ERROR", "ledger", str(exc))
            if not os.path.exists(jl):
                return None, F, {}
            ledger = {}
    if os.path.exists(meta_p):
        try:
            meta_l, _ = load_json_lenient(meta_p)
            for k, v in meta_l.items():
                if k != "claims":
                    ledger.setdefault(k, v) if k not in ledger or not ledger.get(k) else None
                    if not ledger.get(k):
                        ledger[k] = v
        except ValueError as exc:
            add("ERROR", "ledger_meta", str(exc)[:600])
    if os.path.exists(jl):
        claims_jl = []
        for n, line in enumerate(read_text(jl).splitlines(), 1):
            line = line.strip().rstrip(",")
            if not line or line.startswith("//") or line in ("[", "]"):
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, list):
                    claims_jl.extend(x for x in obj if isinstance(x, dict))
                elif isinstance(obj, dict):
                    claims_jl.append(obj)
            except json.JSONDecodeError as exc:
                add("ERROR", "claims.jsonl:%d" % n, "bad JSON line (%s): rewrite this claim on ONE line: %s" % (exc, line[:120]))
        if claims_jl:
            seen_ids = {str(c.get("id")).upper() for c in claims_jl}
            ledger["claims"] = [c for c in (ledger.get("claims") or []) if str(c.get("id")).upper() not in seen_ids] + claims_jl
            # later lines with the same id replace earlier ones (append-to-fix)
            dedup = {}
            for c in ledger["claims"]:
                dedup[str(c.get("id")).upper()] = c
            ledger["claims"] = list(dedup.values())
    claims = ledger.get("claims") or []
    if not claims:
        add("ERROR", "ledger", "no claims in ledger.claims")
    ids = set()
    stats = {"claims": len(claims), "quotes": 0, "quotes_exact": 0, "quotes_loose": 0, "quotes_bad": 0,
             "claim_numbers": 0, "claim_numbers_traced": 0, "by_grade": {}, "by_support": {}}
    for i, c in enumerate(claims):
        cid = str(c.get("id") or "").strip().upper()
        where = cid or "claims[%d]" % i
        if not re.fullmatch(r"C\d+", cid):
            add("ERROR", where, "claim id must look like C1, C2 ...")
        if cid in ids:
            add("ERROR", where, "duplicate claim id")
        ids.add(cid)
        c["id"] = cid
        stmt = c.get("claim") or c.get("statement") or ""
        if not stmt.strip():
            add("ERROR", where, "empty claim text")
        g = str(c.get("strength") or "").strip().upper()[:1]
        sup = str(c.get("support") or "").strip().lower()
        role = str(c.get("source_role") or "").strip().lower()
        stats["by_grade"][g or "?"] = stats["by_grade"].get(g or "?", 0) + 1
        stats["by_support"][sup or "?"] = stats["by_support"].get(sup or "?", 0) + 1
        if g not in GRADES:
            add("ERROR", where, "strength must be one of A/B/C/D (see reference/strength_rubric.md)")
        if sup not in SUPPORT:
            add("ERROR", where, "support must be one of %s" % sorted(SUPPORT))
        if role and role not in ROLES:
            add("WARN", where, "source_role '%s' not in %s" % (role, sorted(ROLES)))
        if not str(c.get("strength_rationale") or "").strip() and g in GRADES:
            add("ERROR", where, "strength_rationale missing (design, n/replicates, statistics, single/multiple sources)")
        ev = c.get("evidence") or []
        if isinstance(ev, dict):
            ev = [ev]
        elif isinstance(ev, str):
            ev = [{"source_id": ev}]
        if isinstance(ev, list):
            fixed = []
            for e in ev:
                if isinstance(e, dict):
                    fixed.append(e)
                elif isinstance(e, str):
                    fixed.append({"source_id": e, "quote": ""})
                else:
                    add("ERROR", where, "evidence item of type %s ignored" % type(e).__name__)
            ev = fixed
        else:
            add("ERROR", where, "evidence must be a list of {source_id, quote, locator}")
            ev = []
        c["evidence"] = ev
        if sup in ("supported", "partial", "conflicting") and not ev:
            add("ERROR", where, "support=%s but no evidence items" % sup)
        if role in ("planned",) and sup == "supported":
            add("WARN", where, "planned work cannot be 'supported' by the source; use not_found/partial and say it is planned")
        ev_text = ""
        for j, e in enumerate(ev):
            w2 = "%s.evidence[%d]" % (where, j)
            sid = str(e.get("source_id") or "").strip()
            quote = e.get("quote") or ""
            stats["quotes"] += 1
            if sid not in idx:
                hits = locate_quote_anywhere(quote, idx) if quote else []
                add("ERROR", w2, "source_id '%s' not in source index%s" % (
                    sid, ("; quote found in %s" % ", ".join(hits)) if hits else ""))
                stats["quotes_bad"] += 1
                continue
            st, sc = match_quote(quote, idx[sid]["text"])
            ev_text += " " + idx[sid]["text"]
            e["_match"] = st
            if st == "exact":
                stats["quotes_exact"] += 1
            elif st == "loose":
                stats["quotes_loose"] += 1
                add("INFO", w2, "quote matches %s only after removing punctuation/spaces (acceptable)" % sid)
            else:
                stats["quotes_bad"] += 1
                hits = locate_quote_anywhere(quote, idx)
                if hits:
                    add("ERROR", w2, "quote is not in %s but is in %s: fix source_id" % (sid, ", ".join(hits)))
                elif st == "near":
                    add("ERROR", w2, "quote is a near-paraphrase of %s (similarity %.2f): copy the exact source words" % (sid, sc))
                else:
                    add("ERROR", w2, "quote not found in %s (similarity %.2f): copy a verbatim span" % (sid, sc))
            if sid in idx and not str(quote).strip():
                add("ERROR", w2, "no quote: copy the verbatim span from %s" % sid)
            elif sid in idx and len(norm(quote)) < 12 and len(re.findall(r"[\u4e00-\u9fff]", quote)) < 6:
                add("ERROR", w2, "quote too short to be checkable (%r): give >= 4 words / 6 CJK chars" % quote)
            if quote and len(quote) > 400:
                add("WARN", w2, "quote is long (%d chars); keep the minimal span that carries the claim" % len(quote))
            if idx[sid].get("role_hint") == "reference_entry" and role != "metadata":
                add("WARN", w2, "evidence is a reference-list entry: that only proves a citation exists, not its content")
            if idx[sid].get("has_inline_citation") and role == "own_result":
                add("WARN", w2, "block cites other work; if the claim rests on the cited work it is a secondary_citation")
        # numbers in the claim must be traceable to the cited evidence (gap claims are exempt)
        for tok in (numbers_in(stmt) if sup not in ("not_found", "not_supported") else []):
            if is_trivial_number(tok):
                continue
            stats["claim_numbers"] += 1
            pool = numbers_in(ev_text) + numbers_in(" ".join(str(e.get("quote") or "") for e in ev))
            if any(num_equal(tok, x) for x in pool):
                stats["claim_numbers_traced"] += 1
            elif role == "derived" or c.get("derivation"):
                stats["claim_numbers_traced"] += 1
                if not c.get("derivation"):
                    add("WARN", where, "number %s is derived: give the formula in 'derivation'" % tok)
            else:
                add("ERROR", where, "number %s in the claim is not in its cited evidence blocks (wrong anchor, "
                                    "changed value, or derived without 'derivation')" % tok)
        # wording vs strength
        strong = lex_hits(stmt, lex.get("strong", []))
        causal = lex_hits(stmt, lex.get("causal", []))
        general = lex_hits(stmt, lex.get("general", []))
        if g in ("C", "D") and (strong or causal):
            add("ERROR", where, "grade %s claim uses strong/causal wording %s: hedge it or justify a higher grade" % (g, strong + causal))
        if causal and role != "own_result" and g != "A":
            add("WARN", where, "causal wording %s: does the source design (controlled experiment) support causation?" % causal)
        if general and len({str(e.get('source_id')) for e in ev}) <= 1 and len(set(
                (idx.get(str(e.get('source_id')), {}).get('file') for e in ev))) <= 1:
            add("ERROR", where, "generalising wording %s rests on a single source: scope it to that study" % general)
        if sup == "conflicting" and not (c.get("conflict_note") or c.get("uncertainty")):
            add("ERROR", where, "conflicting support needs conflict_note explaining both sides")
        if g in ("A", "B") and ev and all(idx.get(str(e.get("source_id")), {}).get("role_hint") == "abstract" for e in ev):
            add("WARN", where, "grade %s rests only on abstract text: findings from an abstract are C (plain design facts such as n may stay B)" % g)
        if g in ("A", "B") and role in ("author_interpretation", "secondary_citation"):
            add("WARN", where, "grade %s for a %s is unusual: interpretations and second-hand citations are normally C" % (g, role))
    du = os.path.join(p.ev, "draft_units.md")
    if os.path.exists(du):
        units_ids = re.findall(r"(?m)^(D\d+) ", read_text(du))
        revs = ledger.get("revisions") or []
        covered = {str(r.get("unit", "")).strip().upper() for r in revs if isinstance(r, dict)}
        miss = [u for u in units_ids if u not in covered]
        if miss:
            add("WARN", "revisions", "audit mode: no revisions entry for %s (record keep/revise/remove + reason for every unit)" % ", ".join(miss))
    stats["claim_ids"] = sorted(ids, key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)

    # draft checks
    dstats = {}
    if os.path.exists(p.draft):
        md = read_text(p.draft)
        cmap = {c["id"]: c for c in claims if c.get("id")}
        units = split_sentences(md)
        used = set()
        n_tagged = n_fact_untagged = 0
        all_src_numbers = set()
        for b in idx.values():
            all_src_numbers.update(numbers_in(b["text"]))
        meta_nums = set(numbers_in(json.dumps(ledger.get("sources_meta", ""), ensure_ascii=False)))
        for ln, s in units:
            tags = tags_of(s)
            where = "draft:L%d" % ln
            clean = TAG_RE.sub("", s)
            nums = [t for t in numbers_in(clean) if not is_trivial_number(t)]
            for m_ in re.finditer(r"(?:\b[nN]\s*=\s*)(\d{1,2})\b|(\d{1,2})\s*(?:例|名|只|次|个试样|个样本|replicates|samples|specimens|patients|participants)", clean):
                v_ = m_.group(1) or m_.group(2)
                if is_trivial_number(v_):
                    nums.append(v_)
            if tags:
                n_tagged += 1
                for t in tags:
                    used.add(t)
                    if t not in cmap:
                        add("ERROR", where, "tag [%s] has no claim in the ledger" % t)
                tagged = [cmap[t] for t in tags if t in cmap]
                grades = [str(c.get("strength", "")).upper()[:1] for c in tagged]
                sups = [str(c.get("support", "")).lower() for c in tagged]
                pool = []
                for c in tagged:
                    pool += numbers_in(c.get("claim") or "")
                    for e in c.get("evidence") or []:
                        pool += numbers_in(e.get("quote") or "")
                        b = idx.get(str(e.get("source_id")))
                        if b:
                            pool += numbers_in(b["text"])
                    if c.get("derivation"):
                        pool += numbers_in(str(c.get("derivation")))
                for tok in nums:
                    if not any(num_equal(tok, x) for x in pool):
                        if tok in meta_nums:
                            continue
                        if any(num_equal(tok, x) for x in all_src_numbers):
                            add("ERROR", where, "number %s is in the sources but not in the evidence of %s: retag" % (tok, tags))
                        else:
                            add("ERROR", where, "number %s is not in any source: remove it or add a derivation" % tok)
                hedged = bool(lex_hits(clean, lex.get("hedge", [])))
                strong = lex_hits(clean, lex.get("strong", [])) + lex_hits(clean, lex.get("causal", []))
                if grades and all(x in ("C", "D") for x in grades) and strong and not hedged:
                    add("ERROR", where, "sentence states grade-%s evidence with strong wording %s: hedge it" % ("/".join(grades), strong))
                gen = lex_hits(clean, lex.get("general", []))
                if gen:
                    files = set()
                    for c in tagged:
                        for e in c.get("evidence") or []:
                            b = idx.get(str(e.get("source_id")))
                            if b:
                                files.add(b["file"])
                    if len(files) <= 1:
                        add("ERROR", where, "generalising wording %s but evidence comes from one source" % gen)
                for c, sp in zip(tagged, sups):
                    if sp in ("not_supported", "not_found") and not lex_hits(clean, lex.get("gap_markers", [])):
                        add("ERROR", where, "cites %s (support=%s) as if established: state it as unverified/gap or drop it" % (c["id"], sp))
                    if sp == "conflicting" and not lex_hits(clean, lex.get("conflict_markers", [])):
                        add("WARN", where, "%s has conflicting evidence: the sentence should say so" % c["id"])
            else:
                factual = nums or lex_hits(clean, lex.get("strong", []) + lex.get("causal", []) + lex.get("finding_verbs", []))
                if factual and (len(clean) > 25 or len(re.findall(r"[\u4e00-\u9fff]", clean)) >= 8):
                    n_fact_untagged += 1
                    add("ERROR" if nums else "WARN", where, "factual-looking sentence without a claim tag: tag it [Cn] or rewrite as framing: '%s'" % clean[:90])
        unused = [cid for cid in cmap if cid not in used and str(cmap[cid].get("support", "")).lower() in ("supported", "partial")]
        if unused:
            add("INFO", "draft", "supported claims not used in the manuscript: %s (fine if deliberate)" % ", ".join(unused))
        dstats = {"sentences": len(units), "tagged_sentences": n_tagged, "untagged_factual": n_fact_untagged,
                  "claims_used": sorted(used)}
    else:
        add("INFO", "draft", "draft.md not written yet")
    stats["draft"] = dstats
    return ledger, F, stats


def print_findings(F, stats):
    order = {"ERROR": 0, "WARN": 1, "INFO": 2}
    F = sorted(F, key=lambda f: order.get(f["level"], 3))
    ne = sum(1 for f in F if f["level"] == "ERROR")
    nw = sum(1 for f in F if f["level"] == "WARN")
    for i, f in enumerate(F, 1):
        if i > 20:
            print("... %d more findings (fix these first and re-run; full list in verification_report.md after build)" % (len(F) - 20))
            break
        print("%3d %-5s %-18s %s" % (i, f["level"], f["where"][:18], f["msg"][:200]))
    s = dict(stats)
    s.pop("claim_ids", None)
    print("SUMMARY errors=%d warnings=%d stats=%s" % (ne, nw, json.dumps(s, ensure_ascii=False)))
    return ne


def cmd_check(a):
    p = Paths(a)
    ledger, F, stats = check_all(p)
    ne = print_findings(F, stats)
    if ledger is not None and not a.no_partial:
        try:
            buf = io.StringIO()
            old = sys.stdout
            sys.stdout = buf
            try:
                a.no_render = True
                from ek_build import cmd_build  # lazy: ek_build imports this module
                cmd_build(a)
            finally:
                sys.stdout = old
            print("partial result.json refreshed from the current ledger/draft (no previews)")
        except SystemExit:
            pass
        except Exception as exc:
            print("partial refresh failed: %s" % exc)
    print(elapsed_tag(p))
    sys.exit(1 if ne and a.strict else 0)
