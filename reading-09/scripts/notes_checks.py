#!/usr/bin/env python3
"""Claim-origin, hedge, conflict and material-gap checks for the paper-notes skill (used by prepare/finalize).

- origin: every note item states who asserts it: author_statement (default), cited_prior_work (a cited study's
  result or instrument property, not this paper's finding) or reader_inference (the note-taker's own inference).
- hedge: an author/cited item whose verbatim quote is hedged (may, might, likely, suggest, infer, suspect ...) must
  keep a hedge in its note text; otherwise the note overstates its own evidence.
- conflicts: {kind, item, a_id, a_quote, b_id, b_quote, why_same}; both quotes are verified verbatim in their units.
  kind 'representation' (same fact, different wording/rounding/format) is kept apart from scientific conflicts.
  Notes that state a conflicted value get an inline caveat (conflict_ref).
- gaps: units that end by announcing a list that is absent (':' / 'as follows') = truncated material.
New checks fail an item only on the first finalize pass; on later passes they are reported as review items, so a
false alarm can never hold a run in a fix loop.
"""
import re
from pathlib import Path

import notes_lib as L

ORIGIN_MAP = {"author": "author_statement", "author_statement": "author_statement", "authors": "author_statement",
              "paper": "author_statement", "inferred": "reader_inference", "inference": "reader_inference",
              "reader_inference": "reader_inference", "reader": "reader_inference", "reviewer": "reader_inference",
              "cited": "cited_prior_work", "cited_prior_work": "cited_prior_work", "prior": "cited_prior_work",
              "prior_work": "cited_prior_work", "literature": "cited_prior_work"}
ORIGIN_TAG = {"reader_inference": "[推断/inferred]", "cited_prior_work": "[引自前人研究/cited]"}
HEDGE_Q = re.compile(r"\b(may|might|likely|unlikely|possibly|perhaps|presumabl[ey]|probabl[ey]|suggests?|suggested|"
                     r"suggesting|infer(red|s)?|suspect(ed|s)?|appears?|appeared|seems?|seemed|speculat\w*|"
                     r"hypothesi[sz]e\w*|potentially|tentative\w*)\b", re.I)
HEDGE_T = re.compile(r"(可能|或许|也许|推测|推断|提示|似乎|疑|估计|大概|或可|有望|倾向|暗示|认为|潜在|假设|未必|不一定|"
                     r"尚待|有待|据推|猜测|初步|可以|能够|或将|\b(may|might|likely|possibl[ey]|perhaps|suggest\w*|infer\w*|"
                     r"suspect\w*|appear\w*|seem\w*|could|potential\w*|hypothes\w*)\b)", re.I)
CONFLICT_KINDS = {"value", "arithmetic", "unit", "figure_ref", "label", "count", "direction", "scope", "timing",
                  "representation", "other"}
GAP_RE = re.compile(r"([:：]|\b(as follows|the following|following (steps|questions|aspects|hypotheses)))\s*$", re.I)
STATE = {"soft": False}


def set_pass(work):
    """Count finalize passes in work/; new checks are hard only on the first agent pass."""
    p = Path(work, ".finalize_passes")
    try:
        n = int(p.read_text().strip() or 0) + 1
    except Exception:
        n = 1
    try:
        p.write_text(str(n))
    except Exception:
        pass
    STATE["soft"] = n >= 2
    return n


def origin_of(it, text):
    o = ORIGIN_MAP.get(str(it.get("origin") or it.get("claim_origin") or "").strip().lower())
    if not o:
        o = "reader_inference" if re.search(r"\[(inferred|推断)\]|^\s*(推断|\(推断\)|（推断）)", text, re.I) \
            else "author_statement"
    return o


def item_issues(it, text, quote):
    """-> (hard_issues, review_notes). Sets it['origin']."""
    o = origin_of(it, text)
    it["origin"] = o
    hard = []
    if o != "reader_inference" and quote:
        m = HEDGE_Q.search(str(quote))
        if m and not HEDGE_T.search(text + " " + str(it.get("condition") or "")):
            hard.append(f"hedge_dropped:'{m.group(0)}' in quote but not in note (keep the hedge, or origin=inferred)")
    if STATE["soft"]:
        return [], hard
    return hard, []


def tag(it):
    t = ORIGIN_TAG.get(it.get("origin"), "")
    return "" if t and re.search(r"\[(inferred|cited|推断)|^\s*[(（]?(推断|引自)", it.get("text", ""), re.I) else t


def material_gaps(units, limit=6):
    out = []
    for u in units:
        k = (u.get("kind") or "").lower()
        if k.startswith(("heading", "fig", "table", "caption")):
            continue
        t = (u.get("text") or "").strip()
        if len(t) > 40 and GAP_RE.search(t) and not re.match(r"^(fig(ure)?\.?|table)\s*\d", t, re.I):
            out.append((u["id"], t[-90:]))
    return out[:limit]


def conflicts(ctx, raw, stats):
    """-> (conflicts, representation_differences). Verifies both quotes; failures go to stats['failed']."""
    confs, reps, n = [], [], 0
    for c in raw or []:
        if not isinstance(c, dict):
            continue
        c = dict(c)
        kind = str(c.get("kind") or c.get("type") or "other").strip().lower().replace(" ", "_")
        kind = kind if kind in CONFLICT_KINDS else ("representation" if "represent" in kind else "other")
        sides, ok, ids = [], True, []
        for key in ("a", "b"):
            s = c.get(key)
            if not isinstance(s, dict) and (c.get(key + "_quote") or c.get(key + "_id")):
                s = {"id": c.get(key + "_id"), "quote": c.get(key + "_quote")}  # flat shape a_id/a_quote
            if isinstance(s, dict):
                sid = ctx.resolve_ids(s.get("id") or s.get("ids"))
                q = s.get("quote") or ""
                st, qid = ctx.find_quote(q, sid)
                if st in ("exact", "repaired_id"):
                    sid = [qid]
                else:
                    ok = False
                sides.append({"id": sid[0] if sid else "", "quote": q, "quote_check": st})
                ids += sid[:1]
        if not sides:  # old shape {item, detail, ids}
            ids = ctx.resolve_ids(c.get("ids"))
            ok = bool(ids)
        n += 1
        rec = {"conflict_id": f"K{n}", "kind": kind, "item": c.get("item") or "", "detail": c.get("detail") or "",
               "why_same": c.get("why_same") or "", "ids": list(dict.fromkeys(ids or ctx.resolve_ids(c.get("ids")))),
               "sides": sides, "verified": ok}
        nums = set()
        for s in sides:
            nums |= {x for x in L.numbers_in(s["quote"]) if not (x.isdigit() and int(x) <= 12)}
        rec["_nums"] = nums
        if not ok:
            msg = f"conflict {rec['conflict_id']} {str(rec['item'])[:60]} -> quote_not_verbatim (copy a and b quotes from their units)"
            if STATE["soft"]:
                rec["review"] = msg
            else:
                stats["failed"].append(msg)
        (reps if kind == "representation" else confs).append(rec)
    return confs, reps


def mark_caveats(items, confs):
    """Attach conflict_ref to items that cite a conflicted unit and state one of its values."""
    for it in items:
        ids, txt = set(it.get("ids") or []), it.get("text", "") + " " + str(it.get("value") or "")
        nums = {x for x in L.numbers_in(txt) if not (x.isdigit() and int(x) <= 12)}
        refs = [c["conflict_id"] for c in confs if ids & set(c["ids"]) and nums & c["_nums"]]
        if refs:
            it["conflict_ref"] = refs


def unc_rows(confs, reps, gaps):
    rows = []
    for c in confs:
        rows.append({"type": "conflict", "conflict_id": c["conflict_id"], "kind": c["kind"], "item": c["item"],
                     "detail": c["detail"], "why_same": c["why_same"], "ids": c["ids"],
                     "statements": [f"[{s['id']}] {s['quote']}" for s in c["sides"]],
                     "verified": c["verified"], "review": c.get("review", ""),
                     "handling": "both statements kept verbatim; not resolved; needs human review"})
    for c in reps:
        rows.append({"type": "representation_difference", "item": c["item"], "detail": c["detail"], "ids": c["ids"],
                     "statements": [f"[{s['id']}] {s['quote']}" for s in c["sides"]], "verified": c["verified"],
                     "handling": "same fact stated differently (wording/rounding/format); not a scientific conflict"})
    for uid, tail in gaps:
        rows.append({"type": "material_gap", "ids": [uid], "item": f"...{tail}",
                     "detail": "the unit announces content (a list/steps/questions) that is absent from the supplied "
                               "material (truncated); the missing content is not filled in",
                     "handling": "reported as missing input; notes cover only the text present"})
    return rows
