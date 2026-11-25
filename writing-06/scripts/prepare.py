#!/usr/bin/env python3
"""prepare.py: index the manuscript and compute deterministic structural signals.

Usage: python3 prepare.py [/input/case.json]
Writes /app/work/sl/{index.json, signals.md, signals.json, chunk_NN.md, case_brief.md} and an early,
contract-complete /app/output/result.json skeleton. Prints a short digest (well under 4 KB).
"""
import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import caseio  # noqa: E402
import slcore as C  # noqa: E402

CHUNK_BYTES = 6800

RQ_RE = re.compile(r"\b(aim(s|ed)? (to|of|at)|objective[s]? (of|was|is|were)|purpose of|goal of|"
                   r"this (study|paper|work|article|research|trial) (aim|investigat|examin|explor|propos|present|"
                   r"evaluat|assess|report|describ|test|introduc|develop)|we (hypothesi[sz]|investigat|examin|ask|explor|"
                   r"aim|propos|evaluat|assess|test|sought)|research question|hypothes[ie]s|was to (determine|"
                   r"assess|evaluate|investigate|examine|compare))", re.I)
RQ_ZH = re.compile(r"(旨在|目的是|目的在于|目的：|研究问题|假设|拟解决|探讨|探究|本研究(拟|试图|围绕|回答))")
CONTRIB_RE = re.compile(r"\b(contribution[s]?|novel|for the first time|first (study|time|to|report)|"
                        r"we (propose|present|introduce|develop|demonstrate|show|establish)|"
                        r"outperform\w*|state[- ]of[- ]the[- ]art|unprecedented|new (method|approach|technique|framework))\b", re.I)
CONTRIB_ZH = re.compile(r"(首次|创新|贡献|提出了|开发了|建立了|填补)")
CAUSAL_RE = re.compile(r"\b(caus(e|es|ed|ing)|lead(s)? to|led to|result(s|ed)? in|drive[sn]?|drove|determine[sd]?|"
                       r"responsible for|attributable to|because of|due to|improve[sd]?|enhance[sd]?|reduce[sd]?|"
                       r"increase[sd]?|prevent[s]?|effective|efficacy|effect of|impact of)\b", re.I)
CAUSAL_ZH = re.compile(r"(导致|引起|造成|决定|促进|改善|提高了|降低了|有效(地|提高|改善|降低|促进))")
ASSOC_RE = re.compile(r"\b(correlat\w*|associat\w*|relationship|linked|r ?= ?-?0?\.\d+|R2|R\^2|regression)\b", re.I)
ABS_RE = re.compile(r"\b(always|never|all|every|universal(ly)?|prove[sdn]?|proof|definitive(ly)?|clearly|undoubtedly|"
                    r"certainly|conclusively|completely|fully|guarantee[sd]?|any|generali[sz]\w*|broadly applicable|"
                    r"in all|without exception|confirm(s|ed)?|establish(es|ed)?|demonstrate[sd]?)\b", re.I)
ABS_ZH = re.compile(r"(证明|证实|完全|所有|普遍|必然|一定|彻底|毫无疑问|充分说明|适用于各种|根本上|关键因素|显著改善|首次)")
HEDGE_RE = re.compile(r"\b(may|might|could|suggest\w*|appear\w*|likely|possibl\w*|potential\w*|preliminary)\b", re.I)
LIMIT_RE = re.compile(r"(limitation|shortcoming|caveat|weakness|should be interpreted with caution|局限|不足|有待)", re.I)
CONNECT_RE = re.compile(r"^(however|therefore|thus|hence|in addition|additionally|moreover|furthermore|consequently|"
                        r"in contrast|similarly|accordingly|as a result|to (this end|address)|first|second|third|"
                        r"finally|next|then|overall|together|taken together|in summary|specifically|for example|"
                        r"in particular|on the other hand|nevertheless|this|these|such|that|those|the (above|present|"
                        r"current)|此外|因此|然而|但是|同时|另外|综上|首先|其次|最后|基于|为此|与此|这)", re.I)
STOP = set("""a an the and or of in on at to for with by from as is are was were be been being this that these those it
its their there here which who whom whose what when where why how not no but if than then so such into onto over under
between within without about after before during through per via we our us they them he she his her also more most
less least can could may might will would should shall must do does did done has have had having very much many
using used use based both each other one two three study studies paper result results method methods data table
figure fig""".split())
NUM_RE = re.compile(r"(?<![\w.])[-−]?\d+(?:[.,]\d+)?\s?%?")
FIG_RE = re.compile(r"\b(Fig(?:ure)?s?\.?|Table[s]?)\s*(\d+)|([图表])\s*(\d+)")
CITE_RE = re.compile(r"\[(\d+(?:\s*[-–,]\s*\d+)*)\]")

METH_CUE = re.compile(r"\b(were (recruited|enrolled|randomi[sz]ed|measured|collected|calculated|analy[sz]ed|"
    r"assigned|performed|prepared|obtained)|was (measured|calculated|performed|used|assessed|"
    r"prepared|conducted|evaluated|applied|tested)|(was|were) (assessed|tested|examined|checked) (using|by|with)|"
    r"we (used|measured|collected|recruited|applied)|protocol|software|version \d|"
    r"inclusion|exclusion|sample size|calibrat\w+|instrument|Shapiro|Kolmogorov|normality|"
    r"Cronbach|questionnaire[s]? (was|were)|administered|trained (investigators|interviewers|staff))\b|"
    r"采用|测定|选取|按照|Cronbach|调查员|发放|回收|培训", re.I)
RES_CUE = re.compile(r"(\bp ?[<=>] ?0?\.\d+|\bsignificant(ly)?\b|\b(increased|decreased|was higher|was lower|"
    r"showed|observed|reached|ranged from)\b|±|\bmean\b|\b\d+(\.\d+)? ?%|显著|结果显示|升高|降低)", re.I)
DISC_CUE = re.compile(r"\b(may|might|suggest\w*|consistent with|in line with|in contrast to|previous (studies|"
    r"work|reports)|could be explained|one (possible )?explanation|implication\w*|"
    r"limitation\w*)\b|可能|一致|提示", re.I)


def words(s):
    if C.is_zh(s):
        cj = "".join(C.CJK.findall(s))
        return {cj[i:i + 2] for i in range(len(cj) - 1)}
    toks = re.findall(r"[a-zA-Z][a-zA-Z\-]{2,}", s.lower())
    return {t[:7] for t in toks if t not in STOP}


def jacc(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def contain(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / float(min(len(a), len(b)))


def sid(u, j):
    return "%s.s%d" % (u["pid"], j)


def clip(s, n=150):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 3] + "..."


def main():
    case = caseio.load_case(sys.argv[1] if len(sys.argv) > 1 else None)
    units, info = C.load_manuscript(case)
    # sections whose role was only inherited: let the aggregate content decide (leaf-only headings in material.json)
    sec_cue = {"methods": METH_CUE, "results": RES_CUE, "discussion": DISC_CUE}
    groups = collections.OrderedDict()
    for u in units:
        if u.get("role_src") == "inherited" and u["role"] in ("methods", "results", "discussion", "introduction"):
            groups.setdefault(u.get("section"), []).append(u)
    for sec, us in groups.items():
        txt = " ".join(x["text"] for x in us)
        sc = {k: len(rx.findall(txt)) for k, rx in sec_cue.items()}
        best = max(sc, key=sc.get)
        if best != us[0]["role"] and sc[best] >= 4 and sc[best] >= 1.5 * max(sc.get(us[0]["role"], 0), 1):
            for x in us:
                x["role"] = best
                x["role_src"] = "content"
    C.WORK.mkdir(parents=True, exist_ok=True)
    C.OUT.mkdir(parents=True, exist_ok=True)
    zh_instr = C.is_zh(case.instruction) or bool(re.search(r"[一-鿿]{4,}", case.instruction or ""))
    body = [u for u in units if u["role"] not in ("abstract", "figure", "table", "acknowledgements")]
    text_units = [u for u in units if u["role"] not in ("figure", "table")]

    # ---------------- outline
    outline, order = [], []
    for u in units:
        key = (u.get("section") or "(no heading)", u["role"])
        if not outline or outline[-1]["section"] != key[0]:
            outline.append({"section": key[0], "role": u["role"], "first": u["pid"], "last": u["pid"],
                            "paragraphs": 0, "words": 0})
        o = outline[-1]
        o["last"] = u["pid"]
        o["paragraphs"] += 1
        o["words"] += len(re.findall(r"\w+", u["text"])) if not C.is_zh(u["text"]) else len(C.CJK.findall(u["text"]))
    total_words = sum(o["words"] for o in outline if o["role"] not in ("figure", "table")) or 1
    role_words = collections.Counter()
    for o in outline:
        role_words[o["role"]] += o["words"]
    for o in outline:
        if o["role"] not in order:
            order.append(o["role"])
    sig = {"outline": outline, "role_share": {r: round(100.0 * w / total_words, 1) for r, w in role_words.items()}}

    # ---------------- section-structure signals
    flags = []
    present = set(order)
    for need in ("introduction", "methods", "results", "discussion", "conclusion"):
        if need not in present:
            if need == "discussion" and "conclusion" in present:
                flags.append("no separate Discussion section (only Conclusion)")
            elif need == "conclusion" and "discussion" in present:
                flags.append("no separate Conclusion section (Discussion only)")
            else:
                flags.append("no %s section detected by heading/content (verify; segmented material may carry leaf headings only)" % need)
    if "limitations" not in present and not any(LIMIT_RE.search(u["text"]) for u in body):
        flags.append("no limitation statement found anywhere (regex: limitation/shortcoming/caveat/局限/不足)")
    rank = {"introduction": 1, "related_work": 2, "methods": 3, "results": 4, "discussion": 5, "limitations": 6,
            "conclusion": 7}
    seq = [r for r in order if r in rank]
    for a, b in zip(seq, seq[1:]):
        if rank[b] < rank[a] and not (a == "results" and b == "discussion"):
            flags.append("section order: %s appears after %s" % (b, a))
    for r in ("introduction", "methods", "results", "discussion"):
        sh = sig["role_share"].get(r, 0)
        if r == "introduction" and sh > 30:
            flags.append("introduction is %.0f%% of the text" % sh)
        if r == "results" and 0 < sh < 12:
            flags.append("results are only %.0f%% of the text" % sh)
    nums = [re.match(r"^\s*(\d+)(?:\.(\d+))?", o["section"]) for o in outline]
    tops = []
    for m in nums:
        if m and int(m.group(1)) not in tops:
            tops.append(int(m.group(1)))
    for a, b in zip(tops, tops[1:]):
        if b not in (a, a + 1):
            flags.append("section numbering jumps from %d to %d" % (a, b))
    sig["structure_flags"] = flags

    # ---------------- paragraph role cues (candidates for misplaced content)
    cues = {"methods": METH_CUE, "results": RES_CUE, "discussion": DISC_CUE}
    mism = []
    for u in body:
        if u["role"] not in ("methods", "results", "discussion", "introduction"):
            continue
        sc = {k: len(rx.findall(u["text"])) for k, rx in cues.items()}
        best = max(sc, key=sc.get)
        own = sc.get(u["role"], 0)
        if best != u["role"] and sc[best] >= 3 and sc[best] >= 2 * max(own, 1):
            if u["role"] == "introduction" and best == "discussion":
                continue
            mism.append({"pid": u["pid"], "section": u.get("section"), "role": u["role"], "reads_like": best,
                         "cue_counts": sc, "start": clip(u["text"], 110)})
    sig["role_mismatch_candidates"] = mism[:12]

    # ---------------- RQ / contribution / boundary sentences
    def scan(rx, rx_zh, roles, cap):
        hits = []
        for u in text_units:
            if roles and u["role"] not in roles:
                continue
            for j, s in enumerate(u["sents"], 1):
                m = rx.search(s) or (rx_zh.search(s) if rx_zh else None)
                if m:
                    hits.append({"sid": sid(u, j), "role": u["role"], "cue": m.group(0), "text": clip(s, 170)})
        return hits[:cap]

    sig["rq_sentences"] = scan(RQ_RE, RQ_ZH, None, 14)
    sig["contribution_sentences"] = scan(CONTRIB_RE, CONTRIB_ZH, ("abstract", "introduction", "discussion",
                                                                   "conclusion", "related_work"), 14)
    concl_roles = ("abstract", "discussion", "conclusion", "limitations")
    causal = scan(CAUSAL_RE, CAUSAL_ZH, concl_roles, 40)
    absolute = scan(ABS_RE, ABS_ZH, concl_roles, 40)
    assoc_in_results = scan(ASSOC_RE, None, ("results",), 20)
    hedges = sum(len(HEDGE_RE.findall(u["text"])) for u in body if u["role"] in concl_roles)
    sig["boundary"] = {
        "absolute_or_strong_terms": absolute[:18],
        "causal_terms_in_abstract_discussion_conclusion": causal[:16],
        "association_language_in_results": assoc_in_results[:8],
        "hedge_count_in_discussion_conclusion": hedges,
        "limitation_sentences": scan(LIMIT_RE, None, None, 8),
    }

    # ---------------- abstract / conclusion numbers not found in the body
    core_text = " ".join(u["text"] for u in units if u["role"] not in ("abstract", "conclusion"))
    core_norm = core_text.replace("−", "-")
    miss = []
    for u in units:
        if u["role"] not in ("abstract", "conclusion"):
            continue
        for j, s in enumerate(u["sents"], 1):
            for m in NUM_RE.finditer(s):
                tok = m.group(0).strip().replace("−", "-").replace(" ", "")
                bare = tok.rstrip("%").lstrip("-")
                if not re.search(r"[.,%]", tok) and len(bare) < 2:
                    continue
                if re.match(r"^(19|20)\d\d$", bare):
                    continue
                if bare not in core_norm:
                    miss.append({"sid": sid(u, j), "number": tok, "text": clip(s, 140)})
    sig["numbers_not_in_body"] = miss[:15]

    # ---------------- cross-paragraph near-duplicates
    sents = []
    for u in units:
        if u["role"] in ("figure", "table"):
            continue
        for j, s in enumerate(u["sents"], 1):
            w = words(s)
            if len(w) >= 7:
                sents.append((sid(u, j), u["pid"], u["role"], w, s))
    dups = []
    for i in range(len(sents)):
        a = sents[i]
        for k in range(i + 1, len(sents)):
            b = sents[k]
            if a[1] == b[1]:
                continue
            if "abstract" in (a[2], b[2]):
                continue
            j_ = jacc(a[3], b[3])
            c_ = contain(a[3], b[3])
            if j_ >= 0.42 or (c_ >= 0.72 and min(len(a[3]), len(b[3])) >= 9):
                dups.append({"a": a[0], "b": b[0], "roles": "%s/%s" % (a[2], b[2]), "jaccard": round(j_, 2),
                             "containment": round(c_, 2), "a_text": clip(a[4], 120), "b_text": clip(b[4], 120)})
    dups.sort(key=lambda d: -(d["jaccard"] + d["containment"]))
    sig["near_duplicate_sentences"] = dups[:14]
    pw = [(u["pid"], u["role"], words(u["text"])) for u in body if len(u["text"]) > 200]
    pdup = []
    for i in range(len(pw)):
        for k in range(i + 1, len(pw)):
            j_ = jacc(pw[i][2], pw[k][2])
            if j_ >= 0.30:
                pdup.append({"a": pw[i][0], "b": pw[k][0], "roles": "%s/%s" % (pw[i][1], pw[k][1]),
                             "jaccard": round(j_, 2)})
    pdup.sort(key=lambda d: -d["jaccard"])
    sig["overlapping_paragraph_pairs"] = pdup[:10]

    # ---------------- weak paragraph joins (low lexical overlap + no connective), same role
    joins = []
    prev = None
    for u in body:
        if prev is not None and prev["role"] == u["role"] and u.get("section") == prev.get("section"):
            ov = jacc(words(prev["text"]), words(u["text"]))
            first = u["sents"][0] if u["sents"] else ""
            if ov < 0.06 and not CONNECT_RE.search(first):
                joins.append({"from": prev["pid"], "to": u["pid"], "role": u["role"], "overlap": round(ov, 3),
                              "to_start": clip(first, 100)})
        prev = u
    joins.sort(key=lambda d: d["overlap"])
    sig["weak_paragraph_joins"] = joins[:8]

    # ---------------- figures, tables, citations, truncation
    mentioned, captioned, first_mention = collections.OrderedDict(), set(), []
    def is_caption(u):
        if u["role"] in ("figure", "table") or re.search(r"caption|table", (u.get("kind") or "").lower()):
            return True
        return bool(re.match(r"^\s*(Fig(ure)?\.?|Table|图|表)\s*\d+\s*[.:：]", u["text"])) and len(u["text"]) < 600

    for u in units:
        if is_caption(u):
            m = re.match(r"^\s*(Fig(?:ure)?\.?|Table|图|表)\s*(\d+)", u["text"])
            if m:
                kind = "Table" if m.group(1) in ("Table", "表") else "Fig"
                captioned.add("%s %s" % (kind, m.group(2)))
            continue
        for m in FIG_RE.finditer(u["text"]):
            if m.group(1):
                kind = "Table" if m.group(1).lower().startswith("table") else "Fig"
                n = m.group(2)
            else:
                kind = "Table" if m.group(3) == "表" else "Fig"
                n = m.group(4)
            key = "%s %s" % (kind, n)
            if key not in mentioned:
                mentioned[key] = u["pid"]
                first_mention.append((kind, int(n)))
    fig_issues = []
    for k, pid in mentioned.items():
        if captioned and k not in captioned:
            fig_issues.append("%s cited (first at %s) but no caption/table unit found" % (k, pid))
    for k in sorted(captioned):
        if k not in mentioned:
            fig_issues.append("%s has a caption but is never cited in the text" % k)
    for kind in ("Fig", "Table"):
        ns = [n for kd, n in first_mention if kd == kind]
        for a, b in zip(ns, ns[1:]):
            if b < a:
                fig_issues.append("%s %d first cited after %s %d (out of order)" % (kind, b, kind, a))
                break
    if not captioned and mentioned:
        fig_issues.append("figures/tables are cited (%d) but no caption or table units are in the material" % len(mentioned))
    cited = set()
    for u in units:
        for m in CITE_RE.finditer(u["text"]):
            for part in re.split(r"\s*,\s*", m.group(1)):
                if re.search(r"[-–]", part):
                    a, b = re.split(r"\s*[-–]\s*", part)[:2]
                    if a.isdigit() and b.isdigit() and int(b) - int(a) < 60:
                        cited.update(range(int(a), int(b) + 1))
                elif part.strip().isdigit():
                    cited.add(int(part))
    nref = len(info["references"])
    ref_issues = []
    if nref == 0:
        ref_issues.append("no reference list supplied/found" + (" although %d numbered citations appear" % len(cited) if cited else ""))
    elif cited and max(cited) > nref:
        ref_issues.append("citation number %d exceeds the %d references supplied" % (max(cited), nref))
    trunc = []
    if units:
        last = [u for u in units if u["role"] not in ("figure", "table", "acknowledgements")]
        if last:
            tail = last[-1]["text"].rstrip()
            if tail and not re.search(r"[.!?。！？)\]\"”]$", tail):
                trunc.append("last text unit %s ends without terminal punctuation: '...%s'" % (last[-1]["pid"], tail[-60:]))
        if re.search(r"(\[truncated\]|\(truncated\)|…$|\.\.\.$|截断)", units[-1]["text"].strip()):
            trunc.append("last unit carries a truncation marker")
    sig["figures_tables"] = {"cited": list(mentioned.keys()), "captioned": sorted(captioned), "issues": fig_issues[:10]}
    sig["references"] = {"count": nref, "numbered_citations_seen": len(cited), "issues": ref_issues}
    sig["truncation"] = trunc
    sig["input_problems"] = info["problems"] + [m["ref"] + " referenced but missing" for m in case.missing_refs]

    # ---------------- write index, chunks, signals
    idx = C.unit_index(units)
    meta = {"case_id": case.case_id, "contract": case.contract, "contract_keys": case.contract_keys,
            "instruction": case.instruction, "source": case.source, "zh": zh_instr,
            "domain_label": case.raw.get("domain"), "sources": info["sources"],
            "n_units": len(units), "n_sentences": sum(len(u["sents"]) for u in units),
            "n_words": total_words, "n_references": nref}
    C.dump_json(C.WORK / "index.json", {"meta": meta, "units": units, "idx": idx})
    C.dump_json(C.WORK / "signals.json", sig)
    for old in C.WORK.glob("chunk_*.md"):
        old.unlink()
    chunks, cur, cur_sec = [], [], None
    size = 0
    for u in units:
        lines = []
        if u.get("section") != cur_sec:
            lines.append("## %s  [role: %s]" % (u.get("section") or "(no heading)", u["role"]))
            cur_sec = u.get("section")
        if u["role"] in ("figure", "table"):
            lines.append("[%s] %s: %s" % (u["pid"], u["role"].upper(), clip(u["text"], 420)))
        else:
            lines.append("[%s]" % u["pid"])
            for j, s in enumerate(u["sents"], 1):
                lines.append("s%d %s" % (j, s))
        blk = "\n".join(lines) + "\n"
        b = len(blk.encode("utf-8"))
        if cur and size + b > CHUNK_BYTES:
            chunks.append("".join(cur))
            cur, size = [], 0
            if not blk.startswith("## "):
                blk = "## %s  [role: %s] (cont.)\n" % (u.get("section") or "(no heading)", u["role"]) + blk
                b = len(blk.encode("utf-8"))
        cur.append(blk)
        size += b
    if cur:
        chunks.append("".join(cur))
    for i, ch in enumerate(chunks, 1):
        (C.WORK / ("chunk_%02d.md" % i)).write_text(ch, encoding="utf-8")

    S = []
    S.append("# Structural signals (deterministic candidates; YOU judge each one against the text)\n")
    S.append("## Outline (section | role | units | words | share)")
    for o in outline:
        if o["role"] in ("figure", "table"):
            continue
        S.append("- %s | %s | %s..%s (%d) | %d | %.0f%%" % (clip(o["section"], 60), o["role"], o["first"], o["last"],
                                                            o["paragraphs"], o["words"], 100.0 * o["words"] / total_words))
    S.append("Role order: " + " > ".join(r for r in order if r not in ("figure", "table")))
    S.append("\n## Section-structure flags\n" + ("\n".join("- " + f for f in flags) or "- none"))
    S.append("\n## Paragraphs whose content reads like another section (candidates)")
    S += ["- %(pid)s in %(role)s reads like %(reads_like)s %(cue_counts)s: %(start)s" % m for m in mism[:10]] or ["- none"]
    S.append("\n## Research-question / aim sentences")
    S += ["- %(sid)s [%(role)s] <%(cue)s> %(text)s" % h for h in sig["rq_sentences"]] or ["- none found: is the question stated?"]
    S.append("\n## Contribution / novelty claims")
    S += ["- %(sid)s [%(role)s] <%(cue)s> %(text)s" % h for h in sig["contribution_sentences"]] or ["- none"]
    S.append("\n## Boundary: strong/absolute wording in abstract/discussion/conclusion")
    S += ["- %(sid)s [%(role)s] <%(cue)s> %(text)s" % h for h in sig["boundary"]["absolute_or_strong_terms"][:14]] or ["- none"]
    S.append("\n## Boundary: causal wording in abstract/discussion/conclusion (check design supports causality)")
    S += ["- %(sid)s [%(role)s] <%(cue)s> %(text)s" % h for h in sig["boundary"]["causal_terms_in_abstract_discussion_conclusion"][:12]] or ["- none"]
    S.append("Association language in results: %d hits; hedges in discussion/conclusion: %d; limitation sentences: %s" % (
        len(assoc_in_results), hedges, ", ".join(h["sid"] for h in sig["boundary"]["limitation_sentences"]) or "NONE"))
    S.append("\n## Numbers in abstract/conclusion not found anywhere else (possible inconsistency or unsupported number)")
    S += ["- %(sid)s '%(number)s': %(text)s" % m for m in miss[:12]] or ["- none"]
    S.append("\n## Near-duplicate sentences across paragraphs (abstract excluded)")
    S += ["- %(a)s ~ %(b)s (%(roles)s, J=%(jaccard)s C=%(containment)s)\n    A: %(a_text)s\n    B: %(b_text)s" % d for d in dups[:10]] or ["- none"]
    S.append("Overlapping paragraph pairs: " + ("; ".join("%(a)s~%(b)s %(roles)s J=%(jaccard)s" % d for d in pdup[:8]) or "none"))
    S.append("\n## Weak paragraph joins (same section, low word overlap, no connective) - weak hints only")
    S += ["- %(from)s -> %(to)s (%(role)s, overlap %(overlap)s): %(to_start)s" % j for j in joins[:6]] or ["- none"]
    S.append("\n## Figures/tables/references/truncation")
    S.append("- cited: %s | captioned: %s" % (", ".join(sig["figures_tables"]["cited"]) or "none",
                                              ", ".join(sig["figures_tables"]["captioned"]) or "none"))
    S += ["- " + x for x in fig_issues[:8] + ref_issues + trunc + sig["input_problems"][:5]]
    S.append("- references supplied: %d" % nref)
    txt = "\n".join(S) + "\n"
    for old in C.WORK.glob("signals*.md"):
        old.unlink()
    parts, cur = [], ""
    for line in S:
        line = line + "\n"
        if cur and len((cur + line).encode("utf-8")) > 6800:
            parts.append(cur)
            cur = ""
        cur += line
    parts.append(cur)
    sig_files = []
    for i, ptxt in enumerate(parts, 1):
        fn = "signals.md" if i == 1 else "signals_%d.md" % i
        (C.WORK / fn).write_text(ptxt, encoding="utf-8")
        sig_files.append("/app/work/sl/" + fn)

    # ---------------- early result.json skeleton
    early = {"case_id": case.case_id, "status": "in_progress",
             "note": "Skeleton written by prepare.py; build.py replaces it with the full structural review."}
    for k in case.contract_keys:
        if k != "case_id":
            early[k] = {"status": "pending", "manuscript_units": len(units)}
    C.dump_json(C.OUT / "result.json", early)

    print("PREPARED case_id=%s units=%d sentences=%d words=%d refs=%d sources=%s" % (
        case.case_id, len(units), meta["n_sentences"], total_words, nref, "; ".join(info["sources"]) or "NONE"))
    print("contract keys: %s | instruction language: %s" % (", ".join(case.contract_keys), "zh" if zh_instr else "en"))
    print("signals: cat %s" % " then cat ".join(sig_files))
    print("manuscript: %d chunks -> cat /app/work/sl/chunk_01.md ... chunk_%02d.md (one per call)" % (len(chunks), len(chunks)))
    if info["problems"] or case.missing_refs:
        print("INPUT PROBLEMS: " + "; ".join(sig["input_problems"][:6]))
    if not units:
        print("NO MANUSCRIPT TEXT: write findings with a single CHECK block per category stating the input gap, then run build.py --final")
    return 0


if __name__ == "__main__":
    sys.exit(main())
