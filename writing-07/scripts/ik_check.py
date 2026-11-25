"""Ledger and draft validation for introduction / related-work writing, and the check command.

Part of intro_kit (see intro_kit.py for the command-line interface). Stdlib only.

What is checked (ERROR = must fix, WARN = fix or justify):
  ledger  verbatim quotes at real block ids; cited reference numbers exist; the quoted block really cites that
          reference (citation context); related-work items carry group/method/finding/limitation; gaps are derived
          from cited items and addressed by contributions; contributions rest on the paper's own results and every
          number in them is in the quoted block; overclaim words need a quote that says so.
  draft   four parts present (background, related work, gap, contributions); every tag is a ledger id; no raw [12]
          citations (build converts tags); numbers trace to the tagged evidence; generic filler phrases; untagged
          sentences about other studies; coverage of the works the source paper itself cites in its introduction."""
import difflib
import json
import os
import re

from ik_util import (ID_RE, Paths, TAG_RE, elapsed_tag, is_trivial_number, load_index, norm, norm_loose, num_equal,
    numbers_in, read_text, split_sentences, tags_of)
from ik_refs import load_refs, NUM_CIT_RE, expand_numbers

TYPES = {"B": "background", "W": "work", "GAP": "gap", "K": "contribution"}
GAP_BASIS = {"common_limitation", "uncovered_setting", "conflicting_findings", "method_tradeoff", "author_judgement"}
OWN_ROLES = {"results", "abstract", "table", "figure_caption", "discussion", "methods", "text", "paragraph",
             "conclusion", "text_paragraph", "docx_paragraph", "pdf_paragraph", "xml_paragraph", "json_string", ""}

FILLER = ["近年来", "受到广泛关注", "受到越来越多", "越来越多的关注", "日益受到", "引起了广泛", "备受关注", "具有重要意义",
          "发挥着重要作用", "重要的作用", "广泛应用于", "随着科技的发展", "随着社会的发展",
          "in recent years", "recent years have", "increasing attention", "growing attention", "attracted much attention",
          "attracted considerable attention", "widely studied", "plays an important role", "play an important role",
          "of great significance", "great importance", "with the development of"]
OVERCLAIM = ["首次", "首个", "第一个", "前所未有", "填补了", "填补空白", "国际领先", "突破性", "最先进",
             "for the first time", "the first ", "first study", "first trial", "novel", "unprecedented",
             "fills the gap", "fill the gap", "state-of-the-art", "state of the art", "breakthrough", "groundbreaking"]
# absence claims and evidence-type labels: each needs a cited quote (or a cited title) that says so
ABSENT_RE = re.compile(r"\bno (?:prior |previous |published |other )?(?:study|studies|trial|trials|research|evidence|data)\b|"
                       r"\b(?:has|have|had) not been (?:tested|studied|examined|evaluated|reported|measured|compared)\b|"
                       r"\b(?:did|do|does) not (?:report|measure|use|include|assess|examine|test)\b|\bnot reported\b|"
                       r"\b(?:that|which) (?:are|were) not\b|\bremains? untested\b|\bmostly observational\b|"
                       r"尚无|未见|尚未|均未|未报告|未报道|未测量|未作为|缺乏|鲜有|没有研究|多为观察性", re.I)
TYPE_RE = re.compile(r"\bpooled\b|meta-?analy\w*|\brandomi[sz]ed\b|\bobservational\b|\bprimary (?:end ?point|outcome)\b|"
                     r"\bsystematic review\b|荟萃|汇总分析|合并分析|随机|观察性|主要终点|主要结局|系统综述", re.I)
# process language: precise patterns, so that a materials-science text ("复合材料中", "the material exhibits") passes
META_RE = re.compile(r"(?:(?:^|(?<=[，。；：、（(\s“]))|据|所给|本|该|案例|且|但|而|因|故|由于|如)材料(?:明确|同时|也|并|亦)?(?:报告|显示|表明|转述|中|未|所述|提供|指出|给出|记录|写明|说明|提及|列出)|"
                     r"本案例|源论文|案例材料|\b(?:the|this) (?:supplied|provided|source|case) (?:material|paper|text|document)s?\b|"
                     r"\baccording to the material\b|\bthe material (?:reports|states|does not|did not|provides|gives|mentions)\b|"
                     r"\bthis case\b|\bledger\b", re.I)
# strength words in the manuscript that need the same strength in the cited quote: (manuscript pattern, quote pattern)
STRENGTH = [
    (r"中等|\bmoderate(?:ly)?\b", r"moderate"),
    (r"显著|明显|\bsignificant(?:ly)?\b|\bmarked(?:ly)?\b", r"significan|marked|substantial|pronounced|clear|considerabl"),
    (r"大幅|大量|\bsubstantial(?:ly)?\b|\blarge(?:ly)?\b|\bstrong(?:ly)?\b|\bdramatic", r"substantial|large|strong|dramatic|considerabl|marked|significan"),
    (r"证实|证明|确证|\bdemonstrat\w*|\bprove[sn]?\b|\bconfirm\w*|\bestablish\w*", r"demonstrat|prove|confirm|establish|show"),
    (r"修正|推翻|颠覆|否定了|\boverturn\w*|\brefut\w*|\bcorrect(?:s|ed)\b|\bdisprove\w*", r"overturn|refut|correct|disprov|contradict|challenge"),
    (r"更为|更加|更强|更大|更高|\bstronger\b|\bmore pronounced\b|\bgreater\b|\bhigher\b|\bsuperior\b|\boutperform\w*",
     r"more|greater|higher|stronger|than|better|outperform|superior|exceed|compared|increase"),
]
HEDGE_RE = re.compile(r"\bmodest(?:ly)?\b|\bslight(?:ly)?\b|\bsmall\b|\bmarginal(?:ly)?\b|\bmild(?:ly)?\b|\blimited\b|"
                      r"\bmay\b|\bmight\b|\bcould\b|\bsuggest\w*|\bpossibl\w*|\bappear\w*|\btrend\w*", re.I)
SECTION_KEYS = {
    "background": ["背景", "研究背景", "background", "motivation", "introduction", "引言"],
    "related_work": ["相关工作", "相关研究", "研究现状", "国内外研究", "related work", "prior work", "previous work",
                     "literature", "state of the art"],
    "gap": ["空白", "不足", "问题提出", "gap", "open problem", "limitations of", "unresolved", "challenge"],
    "contributions": ["贡献", "本文工作", "本研究工作", "contribution", "this work", "this study", "our work", "present study"],
}
OTHER_STUDY_CUE = re.compile(r"(研究(表明|发现|报道|显示)|学者|等人|已有研究|previous stud|prior stud|studies (have|show|report|found)|"
                             r"et al\.|reported that|has been shown|have been shown|was shown)", re.I)


def match_quote(quote, block_text):
    q, t = norm(quote), norm(block_text)
    if not q:
        return "empty", 0.0
    if q in t:
        return "exact", 1.0
    ql, tl = norm_loose(quote), norm_loose(block_text)
    if ql and ql in tl:
        return "loose", 0.99
    best = 0.0
    if len(q) <= len(t):
        step = max(1, len(q) // 4)
        for i in range(0, len(t) - len(q) + 1, step):
            r = difflib.SequenceMatcher(None, q, t[i:i + len(q)]).ratio()
            best = max(best, r)
    else:
        best = difflib.SequenceMatcher(None, q, t).ratio()
    return ("near" if best >= 0.85 else "absent"), round(best, 3)


def locate_quote_anywhere(quote, idx, limit=3):
    q, ql = norm(quote), norm_loose(quote)
    hits = []
    for bid, b in idx.items():
        if (q and q in norm(b["text"])) or (ql and ql in norm_loose(b["text"])):
            hits.append(bid)
            if len(hits) >= limit:
                break
    return hits


def lex_hits(text, words):
    tl = (text or "").lower()
    out = []
    for w in words:
        w2 = w.lower()
        if re.search(r"[一-鿿]", w2):
            hit = w2 in tl
        else:
            hit = re.search(r"(?<![a-z])" + re.escape(w2.strip()) + r"(?![a-z])", tl) is not None
        if hit:
            # negated mentions ("不宜称为首次", "not the first") do not count
            i = tl.find(w2.strip())
            before = tl[max(0, i - 12):i]
            if any(n in before for n in ("不", "未", "并非", "not ", "no ", "never ")):
                continue
            out.append(w.strip())
    return out


def load_ledger(p):
    """Return (items in order, dict id->item, parse errors). Later lines with the same id replace earlier ones."""
    items, errs = {}, []
    order = []
    path = p.ledger
    if not os.path.exists(path):
        alt = os.path.join(p.work, "ledger.json")
        if os.path.exists(alt):
            try:
                obj = json.loads(read_text(alt))
                rows = obj.get("items", obj) if isinstance(obj, dict) else obj
                for r in rows:
                    if isinstance(r, dict) and r.get("id"):
                        if r["id"] not in items:
                            order.append(r["id"])
                        items[r["id"]] = r
            except Exception as exc:
                errs.append("ledger.json unreadable: %s" % exc)
        return [items[i] for i in order], items, errs
    for ln, line in enumerate(read_text(path).splitlines(), 1):
        s = line.strip().rstrip(",")
        if not s or s.startswith("//") or s.startswith("#"):
            continue
        try:
            r = json.loads(s)
        except json.JSONDecodeError as exc:
            errs.append("ledger.jsonl line %d is not valid JSON (%s): %s" % (ln, exc.msg, s[:120]))
            continue
        if not isinstance(r, dict) or not r.get("id"):
            errs.append("ledger.jsonl line %d has no id" % ln)
            continue
        r["id"] = str(r["id"]).strip().upper()
        if r["id"] not in items:
            order.append(r["id"])
            items[r["id"]] = r
        else:  # a later line with the same id updates (merges) the earlier one
            items[r["id"]].update(r)
    # "from": ["S3", ...] copies verbatim quote, block and refs from the citing-sentence seeds
    try:
        _, contexts = load_refs(p)
        seeds = {c.get("sid"): c for c in contexts}
    except Exception:
        seeds = {}
    for it in items.values():
        fr = it.get("from")
        if not fr:
            continue
        fr = [fr] if isinstance(fr, str) else fr
        ev = [e for e in (it.get("evidence") or []) if isinstance(e, dict)]
        refs_from = []
        for sid in fr:
            c = seeds.get(str(sid).strip().upper())
            if not c:
                errs.append("%s: from %s is not a seed id (see seeds)" % (it["id"], sid))
                continue
            if not any(e.get("block") == c["block"] and e.get("quote") == c["sentence"] for e in ev):
                ev.append({"block": c["block"], "quote": c["sentence"], "seed": c.get("sid")})
            refs_from.extend(c["refs"])
        it["evidence"] = ev
        if not it.get("refs") and item_type(it) in ("background", "work"):
            it["refs"] = list(dict.fromkeys(refs_from))
    return [items[i] for i in order], items, errs


def load_meta(p):
    if os.path.exists(p.meta_user):
        try:
            m = json.loads(read_text(p.meta_user))
            return m if isinstance(m, dict) else {}, None
        except Exception as exc:
            return {}, "meta.json unreadable: %s" % exc
    return {}, None


def item_type(it):
    m = re.match(r"^(GAP|B|W|K)\d+$", it.get("id", ""))
    return TYPES.get(m.group(1)) if m else (it.get("type") or "unknown")


def _refs_of(it):
    out = []
    for x in it.get("refs") or []:
        try:
            out.append(int(str(x).strip("[] ")))
        except ValueError:
            pass
    return out


def _evid(it):
    ev = it.get("evidence") or []
    if isinstance(ev, dict):
        ev = [ev]
    return [e for e in ev if isinstance(e, dict)]


def section_of_heading(h):
    hl = h.lower()
    for key in ("related_work", "gap", "contributions", "background"):
        if any(k in hl for k in SECTION_KEYS[key]):
            return key
    return None


def check_all(p, quiet=False):
    idx = load_index(p)
    refs, contexts = load_refs(p)
    items, byid, perr = load_ledger(p)
    meta, merr = load_meta(p)
    E, Wn = [], []  # errors, warnings: (code, where, message)
    for e in perr + ([merr] if merr else []):
        E.append(("JSON", "ledger", e))
    cites_in_block = {}
    for c in contexts:
        cites_in_block.setdefault(c["block"], set()).update(c["refs"])
    qstat = {}
    groups = {}
    for it in items:
        iid = it["id"]
        typ = item_type(it)
        if not ID_RE.match(iid):
            E.append(("ID", iid, "id must be B<n>, W<n>, GAP<n> or K<n>"))
            continue
        text = " ".join(str(it.get(k) or "") for k in ("text", "finding", "method", "setting", "limitation"))
        ev = _evid(it)
        ev_text = ""
        for j, e in enumerate(ev):
            bid, q = str(e.get("block") or e.get("source_id") or ""), str(e.get("quote") or "")
            b = idx.get(bid)
            if not b:
                hits = locate_quote_anywhere(q, idx) if q else []
                E.append(("BLOCK", iid, "evidence[%d] block '%s' does not exist%s" % (
                    j, bid, ("; the quote is in %s" % ", ".join(hits)) if hits else "")))
                qstat[(iid, j)] = "bad_block"
                continue
            ev_text += " " + q
            st, sc = match_quote(q, b["text"])
            qstat[(iid, j)] = st
            if st in ("absent", "empty"):
                hits = locate_quote_anywhere(q, idx) if q else []
                E.append(("QUOTE", iid, "evidence[%d] quote not found verbatim in %s%s (copy <= 40 words exactly; no "
                          "translation, no '...')" % (j, bid, ("; found in %s" % ", ".join(hits)) if hits else "")))
            elif st == "near":
                Wn.append(("QUOTE", iid, "evidence[%d] quote only near-verbatim in %s (%.2f); copy it exactly" % (j, bid, sc)))
            if (len(q.split()) > 60 or len(q) > 400) and not e.get("seed"):
                Wn.append(("QUOTE", iid, "evidence[%d] quote is long (%d chars); keep <= 40 words" % (j, len(q))))
        rs = _refs_of(it)
        if typ in ("background", "work"):
            if refs and not rs and not it.get("attribution"):
                E.append(("REF", iid, "no refs: a %s item needs the reference number(s) it rests on (or "
                          "\"attribution\":\"source paper\" for the paper's own statement)" % typ))
            for n in rs:
                if refs and n not in refs:
                    E.append(("REF", iid, "reference [%d] is not in the reference list (%d entries)" % (n, len(refs))))
            if rs and refs and ev:
                cited = set()
                for e in ev:
                    cited |= cites_in_block.get(str(e.get("block") or ""), set())
                miss = [n for n in rs if n in refs and n not in cited]
                title_only = [n for n in miss if not refs[n].get("n_contexts")]
                ctx_miss = [n for n in miss if refs[n].get("n_contexts")]
                if ctx_miss:
                    blocks = sorted({b for n in ctx_miss for b in refs[n].get("cited_in", [])})[:6]
                    Wn.append(("CITE", iid, "quoted block(s) do not cite %s; the material cites them in %s (use ctx %s)"
                               % (ctx_miss, ", ".join(blocks), " ".join(map(str, ctx_miss)))))
                if title_only and str(it.get("basis", "")).lower() != "title_only":
                    Wn.append(("CITE", iid, "%s never cited in the text (title only): say only what the title states and "
                               "set \"basis\":\"title_only\"" % title_only))
            if not ev:
                E.append(("EVID", iid, "no evidence quote"))
            qrefs = set()
            for e in ev:
                for m in NUM_CIT_RE.finditer(str(e.get("quote") or "")):
                    qrefs.update(expand_numbers(m.group(1)))
            if qrefs and rs:
                extra = [n for n in rs if n not in qrefs]
                if extra:
                    E.append(("PRECISION", iid, "refs %s are not cited in the quoted text (quotes cite %s): each item lists only "
                              "the refs its quotes carry; split into one item per citing sentence" % (extra, sorted(qrefs))))
            if len(ev) > 2:
                Wn.append(("ATOMIC", iid, "item bundles %d quotes: one item per claim so every sentence cites only its own "
                           "references" % len(ev)))
        if typ == "work":
            g = str(it.get("group") or "").strip()
            if not g:
                E.append(("GROUP", iid, "related-work item needs \"group\" (problem setting / method route)"))
            else:
                groups.setdefault(g, []).append(iid)
            for k in ("method", "finding"):
                if not str(it.get(k) or "").strip():
                    Wn.append(("FIELD", iid, "missing \"%s\" (same comparison dimensions for every work)" % k))
            if str(it.get("basis", "")).lower() == "title_only" or re.search(
                    r"据题名|题名|from (?:the|its) title|title only|title-only", str(it.get("finding") or ""), re.I):
                Wn.append(("LISTING", iid, "work known only from its title: a title gives no finding to compare. Leave it "
                           "out of the related-work comparison (no 'X also studied Y' listing); cite it only for a background "
                           "fact its own citing sentence states, or raise an author question"))
            lim = str(it.get("limitation") or "").strip()
            if not lim:
                Wn.append(("FIELD", iid, "missing \"limitation\" (write 'not stated' if no seed gives one)"))
            elif not re.search(r"not stated|not reported|未说明|未报告|材料未|none stated", lim, re.I) and not it.get("limitation_from"):
                Wn.append(("LIMIT", iid, "limitation needs \"limitation_from\": the seed/block that states it, or "
                           "\"author judgement\" (then phrase it as your judgement in the text); otherwise write 'not stated'"))
        if typ == "gap":
            df = [str(x).upper() for x in it.get("derived_from") or []]
            if not df:
                E.append(("GAP", iid, "gap needs \"derived_from\": the B/W ids whose limits or conflicts produce it"))
            for x in df:
                if x not in byid:
                    E.append(("GAP", iid, "derived_from %s is not a ledger id" % x))
            basis = str(it.get("basis") or "")
            if basis and basis not in GAP_BASIS:
                Wn.append(("GAP", iid, "basis '%s' not one of %s" % (basis, sorted(GAP_BASIS))))
            if len(df) < 2 and basis != "author_judgement":
                Wn.append(("GAP", iid, "derived from < 2 items: show the common limitation across works, or mark "
                           "basis author_judgement"))
            ab = [str(x).upper() for x in it.get("addressed_by") or []]
            for x in ab:
                if x not in byid:
                    E.append(("GAP", iid, "addressed_by %s is not a ledger id" % x))
        if typ == "contribution":
            if not ev:
                E.append(("EVID", iid, "contribution needs a quote from the paper's own methods/results/figures"))
            else:
                roles = [idx.get(str(e.get("block") or ""), {}).get("role_hint", "") for e in ev]
                if roles and all(r in ("introduction", "reference_entry") for r in roles):
                    E.append(("OWN", iid, "contribution evidence is only introduction text; quote the result itself "
                              "(results, table, figure caption, abstract)"))
            for x in [str(x).upper() for x in it.get("fills") or []]:
                if x not in byid:
                    E.append(("FILL", iid, "fills %s is not a ledger id" % x))
            if not it.get("fills"):
                Wn.append(("FILL", iid, "contribution not linked to a gap (\"fills\":[\"GAP1\"])"))
        # numbers in the item must be in its evidence
        if ev_text:
            for tok in numbers_in(text):
                if is_trivial_number(tok) or re.fullmatch(r"(19|20)\d\d", tok):
                    continue
                if not any(num_equal(tok, x) for x in numbers_in(ev_text)):
                    E.append(("NUM", iid, "number %s is not in the cited quotation(s); quote the sentence that reports it" % tok))
        if typ == "contribution" and ev:
            def _summary_block(bid):
                b = idx.get(bid) or {}
                return b.get("role_hint") in ("abstract", "introduction") or "conclusion" in str(b.get("section") or "").lower()
            weak, wblocks = [], set()
            for tok in numbers_in(str(it.get("text") or "")):
                if is_trivial_number(tok) or re.fullmatch(r"(19|20)\d\d", tok):
                    continue
                holders = [str(e.get("block") or "") for e in ev if any(num_equal(tok, x) for x in numbers_in(str(e.get("quote") or "")))]
                if holders and all(_summary_block(h) for h in holders):
                    weak.append(tok)
                    wblocks.update(holders)
            if weak:
                Wn.append(("SUMMARY", iid, "number(s) %s quoted only from a summary passage (%s: abstract/introduction/"
                           "conclusion). Quote the results or table passage that reports each (find \"%s\"); if the "
                           "results give a different value, use the results value and record a conflict" % (
                               ", ".join(weak), ", ".join(sorted(wblocks)), weak[0])))
        if typ == "contribution":
            oc = lex_hits(str(it.get("text") or ""), OVERCLAIM)
            if oc and not lex_hits(ev_text, oc):
                E.append(("CLAIM", iid, "overclaim %s not stated in the evidence; narrow it (scope, conditions)" % oc))
    by_t = {}
    for it in items:
        by_t.setdefault(item_type(it), []).append(it["id"])
    # coverage: works the source paper itself cites in its introduction (key works)
    used = set()
    for it in items:
        used.update(_refs_of(it))
    intro_refs = set()
    for c in contexts:
        if c["role"] in ("introduction",):
            intro_refs.update(c["refs"])
    basis = "introduction"
    if not intro_refs:
        basis = "discussion"
        for c in contexts:
            if c["role"] in ("discussion",):
                intro_refs.update(c["refs"])
    cov = {"basis": basis, "key_refs": sorted(intro_refs), "used": sorted(used & intro_refs),
           "unused": sorted(intro_refs - used), "all_used": sorted(used),
           "ratio": round(len(used & intro_refs) / len(intro_refs), 3) if intro_refs else None,
           "n_refs_total": len(refs)}
    # draft
    dstats = {"sections": {}, "sentences": 0, "tagged": 0}
    if os.path.exists(p.draft):
        md = read_text(p.draft)
        cur = None
        heads = []
        for line in md.splitlines():
            m = re.match(r"^#{1,6}\s+(.*)", line.strip())
            if m:
                heads.append(m.group(1))
        found = {k: any(section_of_heading(h) == k or any(x in h.lower() for x in SECTION_KEYS[k]) for h in heads)
                 for k in SECTION_KEYS}
        dstats["sections"] = found
        tagged_ids = set()
        line_sec = {}
        for ln, line in enumerate(md.splitlines(), 1):
            m = re.match(r"^#{1,6}\s+(.*)", line.strip())
            if m:
                cur = section_of_heading(m.group(1)) or cur
            line_sec[ln] = cur
        prev_group, prev_line = None, None
        for ln, s in split_sentences(md):
            dstats["sentences"] += 1
            tg = tags_of(s)
            grp = tuple(sorted(set(t for t in tg if t in byid and item_type(byid[t]) in ("work", "background"))))
            if len(grp) >= 2 and grp == prev_group and ln - (prev_line or ln) <= 1:
                Wn.append(("WIDEN", "draft:%d" % ln, "the same group %s is cited again on the next sentence ('%s...'): cite "
                           "the pair once on the comparison; a clause about one study (its setting, condition, design or "
                           "result) cites that study only" % (list(grp), s[:50])))
            prev_group, prev_line = (grp, ln) if grp else (None, None)
            sec = line_sec.get(ln)
            if NUM_CIT_RE.search(TAG_RE.sub("", s)) and refs:
                E.append(("RAWCIT", "draft:%d" % ln, "raw numeric citation in '%s...': write ledger tags [W3]; build turns "
                          "them into the reference numbers" % s[:50]))
            if tg:
                dstats["tagged"] += 1
            bad = [t for t in tg if t not in byid]
            if bad:
                E.append(("TAG", "draft:%d" % ln, "unknown tag(s) %s" % bad))
            tagged_ids.update(t for t in tg if t in byid)
            evt = " ".join(str(e.get("quote") or "") for t in tg if t in byid for e in _evid(byid[t]))
            nums = [x for x in numbers_in(TAG_RE.sub("", s)) if not is_trivial_number(x) and not re.fullmatch(r"(19|20)\d\d", x)]
            for tok in nums:
                if not tg:
                    E.append(("NUM", "draft:%d" % ln, "number %s in an untagged sentence: tag the item that reports it ('%s...')" % (tok, s[:50])))
                elif not any(num_equal(tok, x) for x in numbers_in(evt)):
                    E.append(("NUM", "draft:%d" % ln, "number %s not in the evidence of %s ('%s...')" % (tok, tg, s[:50])))
            if not tg and OTHER_STUDY_CUE.search(s):
                Wn.append(("UNTAG", "draft:%d" % ln, "sentence about other studies has no tag: '%s...'" % s[:60]))
            if not tg and sec == "related_work" and len(s) > 25:
                Wn.append(("UNTAG", "draft:%d" % ln, "untagged sentence in related work: '%s...'" % s[:60]))
            meta_hits = [m.group(0) for m in META_RE.finditer(TAG_RE.sub("", s))]
            if meta_hits:
                E.append(("META", "draft:%d" % ln, "process language %s in the manuscript: a reader sees a paper, not 'the material'; "
                          "attribute to the cited authors or state it plainly ('%s...')" % (meta_hits, s[:50])))
            fl = lex_hits(s, FILLER)
            if fl:
                Wn.append(("FILLER", "draft:%d" % ln, "generic filler %s: replace with the concrete problem/constraint" % fl))
            oc = lex_hits(s, OVERCLAIM)
            if oc:
                support = " ".join(e.get("quote", "") for t in tg if t in byid for e in _evid(byid[t]))
                if not lex_hits(support, oc):
                    E.append(("CLAIM", "draft:%d" % ln, "overclaim %s with no quote saying so: '%s...'" % (oc, s[:50])))
            plain = TAG_RE.sub("", s)
            support = " ".join(str(e.get("quote") or "") for t in tg if t in byid for e in _evid(byid[t]))
            support += " " + " ".join(str((refs.get(n) or {}).get("title") or "") for t in tg if t in byid for n in _refs_of(byid[t]))
            if tg and support.strip():
                quotes_only = " ".join(str(e.get("quote") or "") for t in tg if t in byid for e in _evid(byid[t]))
                for mrx, qrx in STRENGTH:
                    m = re.search(mrx, plain, re.I)
                    if m and not re.search(qrx, quotes_only, re.I):
                        hedge = HEDGE_RE.search(quotes_only)
                        Wn.append(("STRENGTH", "draft:%d" % ln, "'%s' is stronger than the cited quote%s: keep the source's "
                                   "strength (modest = 小幅/有限, slight = 轻微, moderate = 中等, may/suggest = 可能/提示) ('%s...')"
                                   % (m.group(0), (" ('%s')" % hedge.group(0)) if hedge else "", s[:50])))
                        break
            for rx, code, msg in ((ABSENT_RE, "ABSENT", "absence/negation claim '%s' with no cited quote stating it: an unreported "
                                   "detail is not an absence; drop it or move it to an author question"),
                                  (TYPE_RE, "TYPE", "evidence-type label '%s' not in any cited quote or title: describe the "
                                   "work only as the source does")):
                for m in rx.finditer(plain):
                    w = m.group(0)
                    if not re.search(re.escape(w), support, re.I):
                        Wn.append((code, "draft:%d" % ln, msg % w + " ('%s...')" % s[:50]))
                        break
        for t in by_t.get("gap", []) + by_t.get("contribution", []):
            if t not in tagged_ids:
                Wn.append(("USE", t, "%s is not tagged in the draft" % t))
        unused_w = [t for t in by_t.get("work", []) if t not in tagged_ids]
        if unused_w:
            Wn.append(("USE", "draft", "related-work items not tagged in the draft: %s" % unused_w))
    else:
        dstats["missing"] = True
    lengths = []
    if os.path.exists(p.draft):
        try:
            from ik_constraints import eval_constraints
            cons = json.load(open(os.path.join(p.ev, "constraints_suggested.json"), encoding="utf-8"))
            cons = meta.get("constraints") or cons
            for c, r in zip(cons, eval_constraints(cons, {"items": items}, read_text(p.draft))):
                if c.get("type") == "length":
                    lengths.append("%s %s" % (r["status"], r["measured"]))
        except Exception as exc:
            lengths.append("length not evaluated: %s" % str(exc)[:80])
    stats = {"lengths": lengths, "items": len(items), "by_type": {k: len(v) for k, v in by_t.items()}, "groups": {g: v for g, v in groups.items()},
             "quotes": len(qstat), "quotes_verbatim": sum(1 for v in qstat.values() if v in ("exact", "loose")),
             "coverage": cov, "draft": dstats, "errors": len(E), "warnings": len(Wn)}
    return E, Wn, stats, items, byid, meta, refs, contexts, idx


def print_findings(E, Wn, stats):
    print("CHECK: %d errors, %d warnings | items %s | groups %d | quotes verbatim %d/%d | coverage %s of source-%s refs" % (
        len(E), len(Wn), json.dumps(stats["by_type"]), len(stats["groups"]), stats["quotes_verbatim"], stats["quotes"],
        stats["coverage"]["ratio"], stats["coverage"]["basis"]))
    for l in stats.get("lengths") or []:
        print("LENGTH %s%s" % (l, "" if l.startswith("PASS") else "  -> edit draft.md to fit (headings and tags are not counted)"))
    for i, (c, w, m) in enumerate(E[:40], 1):
        print("E%d [%s] %s: %s" % (i, c, w, m))
    if len(E) > 40:
        print("... %d more errors" % (len(E) - 40))
    for i, (c, w, m) in enumerate(Wn[:25], 1):
        print("W%d [%s] %s: %s" % (i, c, w, m))
    if len(Wn) > 25:
        print("... %d more warnings" % (len(Wn) - 25))


def cmd_check(a):
    p = Paths(a)
    E, Wn, stats, *_ = check_all(p)
    print_findings(E, Wn, stats)
    if not getattr(a, "no_partial", False):
        try:
            from ik_build import write_result
            write_result(p, partial=True)
        except Exception as exc:  # never let the refresh hide the findings
            print("(partial result.json refresh skipped: %s)" % str(exc)[:120])
    print(elapsed_tag(p))
