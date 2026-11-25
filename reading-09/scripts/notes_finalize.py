#!/usr/bin/env python3
"""Step 3 of the paper-notes skill: merge the model's notes, verify every anchor, render all deliverables.

python3 notes_finalize.py [--work /app/work] [--out /app/output] [--draft]

Reads  work/{units,sections,prep,cues}.json and work/notes_card.json + work/notes_sections.json (or notes.json).
Checks every item: anchor ids exist (repairs ids when the quote is found in another unit), quote verbatim in the
cited unit (whitespace/quote/dash-insensitive), every number traceable to the cited units, card fields covered or
declared not_reported, one note per section in paper order, knowledge points de-duplicated.
Writes out/{result.json, notes.md, notes.json, knowledge_points.csv, evidence_map.csv, section_map.csv, checks.json}
and prints DONE / FAILED lines (< 3.5 KB).
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave .pyc files behind
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import notes_lib as L  # noqa: E402
import notes_checks as C  # noqa: E402

UNIT_RE = re.compile(r"(?<![A-Za-z])(?:(?:mg|g|kg|µg|μg|ng|pg|mmol|µmol|μmol|nmol|mol|mL|ml|L|IU|U|cells|mm|cm|m)"
                     r"/(?:dL|dl|L|mL|ml|kg|g|min|h|s|d|day|cm3|cm2|m2|m3|mm3|µL|μL)|mmHg|MPa|kPa|GPa|keV|MeV|kV|"
                     r"mmol|µmol|μmol|nmol|mg|µg|μg|kg|cm3|cm2|mm2|mL|µL|μL|°C|kHz|MHz|nm|µm|μm)(?![A-Za-z0-9/])")
CARD_FIELDS = ["research_question", "background_gap", "data", "methods", "conditions", "key_findings",
               "conclusions", "limitations", "future_work"]
REQUIRED = ["research_question", "data", "methods", "key_findings", "conclusions", "limitations"]
FIELD_ZH = {"research_question": "研究问题", "background_gap": "背景与缺口", "data": "数据/材料/样本",
            "methods": "方法", "conditions": "前提条件", "key_findings": "主要发现", "conclusions": "结论",
            "limitations": "局限", "future_work": "后续工作"}
CARD_ALIASES = {"question": "research_question", "research_questions": "research_question", "aim": "research_question",
                "objective": "research_question", "gap": "background_gap", "background": "background_gap",
                "materials": "data", "dataset": "data", "sample": "data", "method": "methods",
                "assumptions": "conditions", "condition": "conditions", "findings": "key_findings",
                "results": "key_findings", "main_findings": "key_findings", "conclusion": "conclusions",
                "limitation": "limitations", "future": "future_work"}


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def short(s, n):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 3] + "..."


class Ctx:
    def __init__(self, work):
        self.units = jload(Path(work, "units.json"), []) or []
        self.secs = jload(Path(work, "sections.json"), []) or []
        self.prep = jload(Path(work, "prep.json"), {}) or {}
        self.cues = jload(Path(work, "cues.json"), {}) or {}
        self.by_id = {u["id"]: u for u in self.units}
        self.ntext = {u["id"]: L.norm(u["text"]) for u in self.units}
        self.nums = {u["id"]: set(L.numbers_in(u["text"])) for u in self.units}
        self.allnums = set().union(*self.nums.values()) if self.nums else set()
        self.sec_of = {}
        for s in self.secs:
            for i in s["ids"]:
                self.sec_of[i] = s
        self.idx = {u["id"]: n for n, u in enumerate(self.units)}
        self.log = []

    def resolve_ids(self, raw):
        if raw is None:
            return []
        if isinstance(raw, str):
            raw = [raw]
        out = []
        for r in raw:
            r = str(r).strip()
            if r in self.by_id:
                out.append(r)
                continue
            rng = None
            for sep in ("..", "–", "—", " to ", "~", "-"):
                parts = r.split(sep)
                for k in range(1, len(parts)):
                    a_, b_ = sep.join(parts[:k]).strip(), sep.join(parts[k:]).strip()
                    a_ = a_ if a_ in self.by_id else next((i for i in self.by_id if i.endswith("-" + a_)), a_)
                    b_ = b_ if b_ in self.by_id else next((i for i in self.by_id if i.endswith("-" + b_)), b_)
                    if a_ in self.by_id and b_ in self.by_id:
                        rng = (a_, b_)
                        break
                if rng:
                    break
            if rng:  # ranges "P003-P005" / "X1-P003..X1-P005"
                a, b = self.idx[rng[0]], self.idx[rng[1]]
                out += [self.units[k]["id"] for k in range(min(a, b), max(a, b) + 1)][:12]
                continue
            hits = [t for t in re.findall(r"[\w\-.\[\]]+", r) if t in self.by_id]
            if not hits:  # suffix match: "P031" for "X1-P031"
                hits = [i for i in self.by_id if i.endswith("-" + r) or i.endswith(r) and len(r) >= 3][:1]
            out += hits
        seen = set()
        return [x for x in out if not (x in seen or seen.add(x))]

    def find_quote(self, q, ids):
        """-> (status, id). status: exact | repaired_id | not_found | missing"""
        if not q or not str(q).strip():
            return "missing", None
        pieces = [L.norm(p).strip(" .\"'") for p in re.split(r"\.\.\.|…", str(q)) if len(L.norm(p).strip(" .\"'")) >= 4]
        if not pieces:
            return "missing", None

        def ok(uid):
            t = self.ntext.get(uid, "")
            pos = 0
            for p in pieces:
                k = t.find(p, pos)
                if k < 0:
                    return False
                pos = k + len(p)
            return True
        for uid in ids:
            if ok(uid):
                return "exact", uid
        for uid in self.ntext:
            if ok(uid):
                return "repaired_id", uid
        return "not_found", None

    def loc(self, uid):
        u = self.by_id.get(uid)
        if not u:
            return uid
        s = self.sec_of.get(uid)
        parts = [uid]
        if s:
            parts.append(f"{s['sec_id']} {short(s['title'] or s['role'], 40)}")
        if u.get("page"):
            parts.append(f"p.{u['page']}")
        return " | ".join(parts)


def best_sentence(ctx, uid, text):
    u = ctx.by_id.get(uid)
    if not u:
        return ""
    sents = L.sentences(u["text"]) or [u["text"]]
    want = set(L.numbers_in(text))
    words = set(re.findall(r"[a-z]{4,}", (text or "").lower()))
    best = max(sents, key=lambda s: (len(want & set(L.numbers_in(s))),
                                     len(words & set(re.findall(r"[a-z]{4,}", s.lower())))))
    w = best.split()
    return " ".join(w[:30])


def check_item(ctx, it, field, stats):
    if isinstance(it, str):
        it = {"text": it}
    if not isinstance(it, dict):
        return None
    it = dict(it)
    text = str(it.get("text") or it.get("note") or it.get("statement") or "").strip()
    if not text:
        return None
    it["text"] = text
    ids = ctx.resolve_ids(it.get("ids") or it.get("id") or it.get("anchors") or it.get("source_id"))
    quote = it.get("quote") or it.get("evidence") or ""
    st, qid = ctx.find_quote(quote, ids)
    issues = []
    if st == "exact" and qid and ids and qid != ids[0]:
        ids = [qid] + [i for i in ids if i != qid]  # the quoted paragraph becomes the primary anchor (source_id)
    if st == "repaired_id":
        ids = [qid] + [i for i in ids if i != qid]
        ctx.log.append(f"{field}: anchor repaired to {qid} (quote found there)")
    elif st == "not_found":
        issues.append("quote_not_verbatim")
    elif st == "missing":
        if ids:
            quote = best_sentence(ctx, ids[0], text + " " + str(it.get("value") or ""))
            st = "auto_quote" if quote else "missing"
    if not ids:
        issues.append("no_valid_anchor")
    avail = set()
    for i in ids:
        avail |= ctx.nums.get(i, set())
    avail |= set(L.numbers_in(quote))
    bad, where = [], []
    for n in L.numbers_in(text + " " + str(it.get("value") or "")):
        try:
            f = float(n)
            if f.is_integer() and 0 <= f <= 12:
                continue
        except ValueError:
            pass
        if n not in avail and ("-" + n) not in avail and n.lstrip("-") not in avail:
            bad.append(n)
            hit = next((u for u, ns in ctx.nums.items() if n in ns), None)
            if hit:
                where.append(f"{n} is in {hit}")
    # units: a unit written in the note must occur in the cited paragraphs (catches invented units)
    srct = " ".join(ctx.ntext.get(i, "") for i in ids) + " " + L.norm(quote)
    bad_units = sorted({m.group(0) for m in UNIT_RE.finditer(unicodedata.normalize("NFKC", text + " " +
                                                                                    str(it.get("value") or "")))
                        if L.norm(m.group(0)) not in srct})
    if bad_units and ids:
        issues.append("unit_not_in_anchor:" + ",".join(bad_units[:4]))
    cond_bad = [n for n in L.numbers_in(str(it.get("condition") or ""))
                if not (n.isdigit() and int(n) <= 12) and n not in ctx.allnums and n.lstrip("-") not in ctx.allnums]
    if bad and ids:
        issues.append("number_not_in_anchor:" + ",".join(bad[:4]) + (f" ({'; '.join(where[:3])})" if where else
                                                                      " (not found anywhere in the material)"))
    if cond_bad:
        issues.append("condition_number_not_in_material:" + ",".join(cond_bad[:4]))
    hard, rev = C.item_issues(it, text, quote)
    issues += hard
    if rev:
        it["review"] = rev
    it.update(ids=ids, quote=quote, quote_check=st, issues=issues, verified=not issues and st in ("exact", "repaired_id"))
    stats["items"] += 1
    stats["verified"] += int(it["verified"])
    if issues:
        stats["failed"].append(f"{field}: {short(text, 70)} -> {'; '.join(issues)}")
    return it


def slim(it):
    """Item as stored in result.json: the note and its anchors; quote and checks live in the claim it points to."""
    return {k: it[k] for k in ("text", "ids", "condition", "value", "origin", "conflict_ref", "claim_id", "verified")
            if it.get(k) not in (None, "")}


def load_notes(work):
    notes = {}
    for name in ("notes.json", "notes_card.json", "notes_sections.json", "notes_extra.json"):
        d = jload(Path(work, name))
        if isinstance(d, dict):
            for k, v in d.items():
                if k.startswith("_"):
                    continue
                if isinstance(v, dict) and isinstance(notes.get(k), dict):
                    notes[k].update(v)
                elif isinstance(v, list) and isinstance(notes.get(k), list):
                    notes[k] += v
                else:
                    notes[k] = v
        elif d is None and Path(work, name).exists():
            try:
                json.loads(Path(work, name).read_text(encoding="utf-8"))
                err = name
            except Exception as e:  # say exactly where, so one edit fixes it
                ln = getattr(e, "lineno", 0)
                lines = Path(work, name).read_text(encoding="utf-8").splitlines()
                err = f"{name} line {ln}: {getattr(e, 'msg', e)}; text: {short(' / '.join(lines[max(0, ln - 2):ln]), 300)}"
            notes.setdefault("_parse_errors", []).append(err)
    card = notes.get("card") if isinstance(notes.get("card"), dict) else {}
    for k in list(notes.keys()):  # card fields written at top level
        kk = CARD_ALIASES.get(k, k)
        if kk in CARD_FIELDS and isinstance(notes[k], list):
            card.setdefault(kk, notes.pop(k))
    for k in list(card.keys()):
        kk = CARD_ALIASES.get(k, k)
        if kk != k:
            card[kk] = (card.get(kk) or []) + (card.pop(k) or [])
    notes["card"] = card
    return notes


def draft_notes(ctx):
    cues = ctx.cues.get("cues", {})
    m = {"research_question": "aim", "data": "data", "methods": "method", "conditions": "condition",
         "key_findings": "result", "conclusions": "conclusion", "limitations": "limitation"}
    lim = {"key_findings": 5, "limitations": 4}
    card = {}
    for f, c in m.items():
        card[f] = [{"text": "[extractive] " + short(s, 260), "ids": [uid], "quote": " ".join(s.split()[:30])}
                   for uid, s in cues.get(c, [])[: lim.get(f, 3)]]
    secs = []
    for s in ctx.secs:
        if s["role"] in ("back_matter", "front_matter"):
            continue
        pts = []
        for uid in s["ids"][:4]:
            u = ctx.by_id[uid]
            if u.get("kind") == "heading":
                continue
            first = (L.sentences(u["text"]) or [u["text"]])[0]
            pts.append({"text": "[extractive] " + short(first, 220), "ids": [uid], "quote": " ".join(first.split()[:30])})
        secs.append({"sec_id": s["sec_id"], "title": s["title"], "purpose": "", "summary": "", "points": pts[:3]})
    kps = [{"term": a["abbr"], "type": "abbreviation", "definition": a["long"], "aliases": [a["long"]],
            "ids": [a["first_id"]], "quote": ""} for a in ctx.cues.get("abbreviations", [])[:20]]
    return {"language": "", "paper": {}, "card": card, "sections": secs, "knowledge_points": kps,
            "summary": "Extractive draft generated by notes_prepare.py; not yet interpreted by the agent."}


def apply_outline(ctx, outline):
    if not isinstance(outline, list) or not outline:
        return False
    new, prev = [], -1
    for n, o in enumerate(outline, 1):
        if not isinstance(o, dict):
            return False
        a, b = ctx.resolve_ids(o.get("first")), ctx.resolve_ids(o.get("last"))
        if not a or not b or ctx.idx[a[0]] <= prev or ctx.idx[b[0]] < ctx.idx[a[0]]:
            ctx.log.append("section_outline rejected (ids missing or out of order)")
            return False
        ids = [u["id"] for u in ctx.units[ctx.idx[a[0]]: ctx.idx[b[0]] + 1]]
        prev = ctx.idx[b[0]]
        new.append({"sec_id": f"S{n:02d}", "title": o.get("title") or f"section {n}",
                    "role": o.get("role") or L.classify_role(o.get("title")), "ids": ids, "first": ids[0],
                    "last": ids[-1], "chars": sum(len(ctx.by_id[i]["text"]) for i in ids), "source": "agent_outline",
                    "pages": ""})
    ctx.secs = new
    ctx.sec_of = {i: s for s in new for i in s["ids"]}
    ctx.log.append(f"section map replaced by the agent's outline ({len(new)} sections)")
    return True


def match_section(ctx, sn):
    sid = str(sn.get("sec_id") or "").strip()
    for s in ctx.secs:
        if s["sec_id"] == sid:
            return s
    t = L.norm(str(sn.get("title") or ""))
    for s in ctx.secs:
        if t and L.norm(s["title"] or "") == t:
            return s
    ids = ctx.resolve_ids(sn.get("ids") or [i for p in sn.get("points") or [] if isinstance(p, dict)
                                            for i in (p.get("ids") or [])])
    if ids:
        return ctx.sec_of.get(ids[0])
    return None


def dedup_kps(ctx, kps, stats):
    out, key_of = [], {}
    abbr = {a["abbr"].lower(): L.norm(a["long"]) for a in ctx.cues.get("abbreviations", [])}
    for kp in kps or []:
        if not isinstance(kp, dict) or not str(kp.get("term") or "").strip():
            continue
        term = str(kp["term"]).strip()
        names = [term] + [str(x) for x in (kp.get("aliases") or []) if x]
        keys = set()
        for nm in names:
            k = re.sub(r"(?<=[a-z])s$", "", L.norm(nm))
            keys.add(k)
            if k in abbr:
                keys.add(abbr[k])
        hit = next((key_of[k] for k in keys if k in key_of), None)
        if hit is not None and not kp.get("ids"):
            out[hit]["aliases"] = sorted(set(out[hit]["aliases"] + [term] + names[1:]) - {out[hit]["term"]})
            if kp.get("definition") and L.norm(kp["definition"]) != L.norm(out[hit]["definition"]):
                out[hit].setdefault("alt_definitions", []).append(kp["definition"])
            ctx.log.append(f"knowledge point merged: '{term}' into '{out[hit]['term']}'")
            continue
        it = check_item(ctx, {"text": kp.get("definition") or term, "ids": kp.get("ids"), "quote": kp.get("quote")},
                        "knowledge_point", stats) or {"ids": [], "quote": "", "verified": False, "issues": []}
        rec = {"term": term, "type": kp.get("type") or "concept", "definition": kp.get("definition") or "",
               "aliases": [a for a in names[1:] if a != term], "ids": it["ids"], "quote": it["quote"],
               "verified": it["verified"], "issues": it["issues"]}
        if hit is not None:
            o = out[hit]
            o["aliases"] = sorted(set(o["aliases"] + [term] + rec["aliases"]) - {o["term"]})
            o["ids"] = o["ids"] + [i for i in rec["ids"] if i not in o["ids"]]
            if rec["definition"] and L.norm(rec["definition"]) != L.norm(o["definition"]):
                o.setdefault("alt_definitions", []).append(rec["definition"])
            ctx.log.append(f"knowledge point merged: '{term}' into '{o['term']}'")
        else:
            hit = len(out)
            out.append(rec)
        for k in keys:
            key_of.setdefault(k, hit)
    for n, o in enumerate(out, 1):
        o["kp_id"] = f"K{n:02d}"
    return out


PUB_LINE = re.compile(r"(publish|received|accepted|copyright|©|citation|cite this|\d+\s*\(\d+\)\s*:|e\d{6,}|"
                      r"发表|出版|收稿|录用)", re.I)


def year_guard(ctx, paper, unc):
    """Publication year must come from metadata or a publication-date line, never from the study/registration dates
    (a study year must not be written as the publication year)."""
    y = str(paper.get("year") or "").strip()
    meta = ((ctx.prep.get("material") or {}).get("metadata")) or {}
    mval = " ".join(str(meta.get(k) or "") for k in ("year", "date", "published", "publication_date", "pub_date"))
    my = re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", mval)
    if my:
        if y != my[0]:
            if y:
                ctx.log.append(f"paper.year '{y}' replaced by metadata year {my[0]}")
            paper["year"] = my[0]
        return
    if not y:
        return
    yy = re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", y)
    ok = False
    for u in ctx.units:
        for s in L.sentences(u["text"]):
            if yy and yy[0] in s and PUB_LINE.search(s):
                ok = True
                break
        if ok:
            break
    if not ok:
        ctx.log.append(f"paper.year '{y}' removed: not in metadata and no publication-date line states it")
        paper["year"] = ""
        unc.append({"type": "not_reported", "field": "paper.year",
                    "item": "publication year not given by the metadata or a publication-date line in the material",
                    "handling": f"left empty; the year '{y}' given by the agent is not traceable to the metadata or a "
                                "publication line (study or registration dates belong in conditions/data)"})


def run(work, out, draft=False, quiet=False):
    t_start = time.time()
    ctx = Ctx(work)
    os.makedirs(out, exist_ok=True)
    prep = ctx.prep
    contract = prep.get("output_contract") or {}
    notes = draft_notes(ctx) if draft else load_notes(work)
    agent_notes = not draft and bool(notes.get("card") or notes.get("sections"))
    if not draft and not agent_notes:
        notes = draft_notes(ctx)
        ctx.log.append("no agent notes found (notes_card.json / notes_sections.json); extractive draft used")
    if notes.get("section_outline"):
        apply_outline(ctx, notes.get("section_outline"))
    stats = {"items": 0, "verified": 0, "failed": []}
    if not draft:
        C.set_pass(work)
    card = {}
    extra = [k for k, v in notes["card"].items() if k not in CARD_FIELDS and isinstance(v, (list, dict, str))]
    for f in CARD_FIELDS + extra:
        items = notes["card"].get(f) or []
        if isinstance(items, (str, dict)):
            items = [items]
        card[f] = [x for x in (check_item(ctx, it, f, stats) for it in items) if x]
    not_rep = [x for x in (notes.get("not_reported") or []) if isinstance(x, dict)]
    nr_fields = {CARD_ALIASES.get(str(x.get("field")), str(x.get("field"))) for x in not_rep}
    missing_fields = [f for f in REQUIRED if not card[f] and f not in nr_fields]
    # sections
    sec_notes, covered = [], set()
    for sn in notes.get("sections") or []:
        if not isinstance(sn, dict):
            continue
        s = match_section(ctx, sn)
        pts = [x for x in (check_item(ctx, p, f"section {sn.get('sec_id')}", stats) for p in (sn.get("points") or [])) if x]
        rec = {"sec_id": s["sec_id"] if s else (sn.get("sec_id") or "?"), "title": (s and s["title"]) or sn.get("title"),
               "role": s["role"] if s else "", "range": f"{s['first']}..{s['last']}" if s else "",
               "pages": s.get("pages", "") if s else "", "purpose": sn.get("purpose") or "",
               "summary": sn.get("summary") or "", "points": pts, "link_next": sn.get("link_next") or "",
               "_order": ctx.idx.get(s["first"], 10 ** 6) if s else 10 ** 6}
        if s:
            covered.add(s["sec_id"])
        sec_notes.append(rec)
    order_ok = [r["_order"] for r in sec_notes] == sorted(r["_order"] for r in sec_notes)
    sec_notes.sort(key=lambda r: r["_order"])
    expected = [s for s in ctx.secs if s["role"] not in ("back_matter", "front_matter") and not
                all(ctx.by_id[i].get("kind") == "heading" for i in s["ids"])]
    missing_secs = [s["sec_id"] for s in expected if s["sec_id"] not in covered]
    kps = dedup_kps(ctx, notes.get("knowledge_points"), stats)
    conflicts, reps = C.conflicts(ctx, notes.get("conflicts"), stats)
    C.mark_caveats([it for f in card for it in card[f]] + [it for r in sec_notes for it in r["points"]], conflicts)
    # claims = every card item + section point
    claims, n = [], 0
    for f in card:
        for it in card[f]:
            n += 1
            it["claim_id"] = f"C{n:03d}"
            claims.append({"claim_id": f"C{n:03d}", "kind": f, "statement": it["text"], "evidence": it["quote"],
                           "source_id": it["ids"][0] if it["ids"] else "", "location": "; ".join(ctx.loc(i) for i in it["ids"][:3]),
                           "condition": it.get("condition") or "", "value": it.get("value") or "",
                           "claim_origin": it.get("origin"), "conflict_ref": it.get("conflict_ref") or [],
                           "verified": it["verified"], "checks": it["issues"] or [it["quote_check"]]})
    for r in sec_notes:
        for it in r["points"]:
            n += 1
            it["claim_id"] = f"C{n:03d}"
            claims.append({"claim_id": f"C{n:03d}", "kind": f"section_point:{r['sec_id']}", "statement": it["text"],
                           "evidence": it["quote"], "source_id": it["ids"][0] if it["ids"] else "",
                           "location": "; ".join(ctx.loc(i) for i in it["ids"][:3]), "condition": it.get("condition") or "",
                           "value": it.get("value") or "", "claim_origin": it.get("origin"),
                           "conflict_ref": it.get("conflict_ref") or [], "verified": it["verified"],
                           "checks": it["issues"] or [it["quote_check"]]})
    # uncertainties
    unc = []
    for x in not_rep:
        unc.append({"type": "not_reported", "field": x.get("field"), "item": x.get("item"),
                    "checked": ctx.resolve_ids(x.get("checked")), "handling": "stated as not reported; not filled in"})
    unc += C.unc_rows(conflicts, reps, [tuple(g) for g in prep.get("material_gaps") or []])
    for it in [it for f in card for it in card[f]] + [it for r in sec_notes for it in r["points"]]:
        for rv in it.get("review") or []:
            unc.append({"type": "needs_human_review", "item": short(it["text"], 120), "detail": rv})
    for f in missing_fields:
        unc.append({"type": "not_covered", "field": f, "handling": "field empty and not declared not_reported"})
    for sid in missing_secs:
        unc.append({"type": "section_not_noted", "section": sid})
    for fl in stats["failed"]:
        unc.append({"type": "verification_failed", "item": fl, "handling": "kept but flagged; check against source"})
    if any(s.get("source") == "inferred" for s in ctx.secs):
        unc.append({"type": "needs_human_review", "item": "section boundaries",
                    "detail": "material has no section labels; section map inferred from content cues"})
    for w in prep.get("warnings") or []:
        if re.search(r"(OCR|scanned|encrypted|not found|could not|little text)", w, re.I):
            unc.append({"type": "input_limitation", "item": w})
    unc.append({"type": "human_check_scope", "machine_checked": "anchor ids exist; quotes verbatim in cited unit; "
                "numbers traceable to cited units; section coverage/order; KP de-duplication",
                "human_needed": "whether each paraphrase is faithful; completeness of limitations/conditions; "
                "correctness of the section roles"})
    # status
    state = prep.get("input_state")
    if state == "no_material":
        status, reason = "input_error", "no readable material file found under /input"
    elif state == "no_text" and any("encrypted" in w for w in prep.get("warnings") or []):
        status, reason = "input_error", "material is encrypted / password-protected; no text could be read"
    elif state == "no_text" or not ctx.units:
        status, reason = "insufficient_evidence", "material has no extractable text (encrypted/scanned without OCR?)"
    elif draft or not agent_notes:
        status, reason = "partial", "extractive draft only (agent notes not merged)"
    elif missing_fields or missing_secs or stats["failed"] or notes.get("_parse_errors"):
        status = "partial"
        reason = "; ".join(filter(None, [
            missing_fields and f"card fields missing: {missing_fields}",
            missing_secs and f"sections without notes: {missing_secs}",
            stats["failed"] and f"{len(stats['failed'])} items failed verification",
            notes.get("_parse_errors") and f"unparseable: {notes.get('_parse_errors')}"]))
    else:
        status, reason = "answered", "all required card fields, all sections and all anchors verified"
    paper = notes.get("paper") if isinstance(notes.get("paper"), dict) else {}
    src = {}
    try:
        case = L.load_json(prep["case_path"]) if prep.get("case_path") else {}
        src = case.get("source") or {}
    except Exception:
        case = {}
    for k in ("title", "doi"):
        if not paper.get(k) and src.get(k) and "see" not in str(src.get(k)):
            paper[k] = src[k]
    year_guard(ctx, paper, unc)
    mt = ((ctx.prep.get("material") or {}).get("metadata")) or {}
    if mt and any(paper.get(k) for k in ("authors", "year", "venue", "doi")):
        paper["metadata_source"] = ("bibliographic fields copied from the metadata block of the supplied files ("
                                    + str((ctx.prep.get("material") or {}).get("file") or "material") + " / case.json source), "
                                    "not from outside the material; keys present: " + ", ".join(sorted(mt)))
    section_map = [{k: s.get(k) for k in ("sec_id", "title", "role", "first", "last", "pages", "source")} |
                   {"units": len(s["ids"])} for s in ctx.secs]
    result = {"paper": paper, "language": notes.get("language") or "", "summary": notes.get("summary") or "",
              "section_map": section_map, "paper_card": {f: [slim(it) for it in v] for f, v in card.items()},
              "section_notes": [{k: (v if k != "points" else [slim(it) for it in v]) for k, v in r.items()
                                 if k != "_order"} for r in sec_notes],
              "argument_flow": " -> ".join(f"{r['sec_id']} {short(r['title'] or r['role'], 30)}" for r in sec_notes),
              "knowledge_points": kps,
              "files": {"notes_md": "notes.md", "notes_json": "notes.json", "knowledge_points_csv": "knowledge_points.csv",
                        "evidence_map_csv": "evidence_map.csv", "section_map_csv": "section_map.csv",
                        "paper_card_row_csv": "paper_card_row.csv",
                        "anchor_index": "source_units.json",
                        "checks": "checks.json"}}
    checks = {"status": status, "reason": reason, "items": stats["items"], "verified": stats["verified"],
              "failed": stats["failed"], "missing_card_fields": missing_fields, "sections_expected": len(expected),
              "sections_noted": len(covered), "missing_sections": missing_secs, "section_order_ok": order_ok,
              "knowledge_points": len(kps), "repairs": ctx.log, "draft": draft or not agent_notes,
              "elapsed_since_prepare_s": round(time.time() - (prep.get("t0") or time.time()), 1)}
    run_status = {"status": status, "reason": reason, "material": prep.get("material"), "inventory": prep.get("inventory"),
                  "warnings": prep.get("warnings"), "verification": {k: checks[k] for k in
                                                                     ("items", "verified", "missing_card_fields",
                                                                      "missing_sections", "section_order_ok")},
                  "takeover": "edit /app/work/notes_card.json or notes_sections.json and re-run "
                              "scripts/notes_finalize.py; anchors resolve against /app/work/units.json"}
    res = {"case_id": prep.get("case_id"), "status": status, "result": result, "claims": claims,
           "uncertainties": unc, "run_status": run_status,
           "sources": [{"file": i.get("file"), "sha256_16": i.get("sha256")} for i in prep.get("inventory") or []],
           "change_log": ctx.log or ["no repairs"]}
    BOUND = r"(boundar|uncertain|limit|gap|not_report|unreport|边界|不确定|未报告|无法判断|局限)"
    moved = {}
    for k in contract:  # every contract key present, whatever its name (English or Chinese)
        if k in res:
            continue
        lk = k.lower()
        if re.search(r"(evidence|claim|anchor|provenance|source|证据|来源|定位|出处)", lk):
            res[k] = {"claims": "see top-level key 'claims'" if "claims" in contract else claims}
            if "claims" not in contract:
                moved.setdefault("claims", k)
            if re.search(BOUND, lk) or not any(re.search(BOUND, x.lower()) for x in contract if x != k):
                res[k]["boundaries"] = unc
                if "uncertainties" not in contract:
                    moved.setdefault("uncertainties", k)
        elif re.search(BOUND, lk):
            res[k] = unc
            if "uncertainties" not in contract:
                moved.setdefault("uncertainties", k)
        elif re.search(r"(status|state|运行|状态)", lk):
            res[k] = run_status
            moved.setdefault("run_status", k)
        elif re.search(r"(deliver|result|note|card|read|summary|结果|笔记|卡片|阅读|解析|总结)", lk):
            res[k] = result
            if "result" not in contract:
                moved.setdefault("result", k)
        elif re.search(r"(preserv|fact|事实)", lk):
            res[k] = [{"value": c["value"] or c["statement"], "source_id": c["source_id"], "evidence": c["evidence"]}
                      for c in claims if c["value"] or L.numbers_in(c["statement"])]
        elif re.search(r"(change|log|记录)", lk):
            res[k] = ctx.log or ["no repairs"]
        else:
            res[k] = (notes.get("contract_extra") or {}).get(k) or {"see": "result", "files": result["files"]}
    for std, k in moved.items():  # one copy of each block: the contract key holds it, the standard key points to it
        if std not in contract and std in res:
            res[std] = {"see": "top-level key '%s'" % k}
    json.dump(res, open(Path(out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"paper": paper, "section_map": section_map, "paper_card": card,
               "section_notes": [{k: v for k, v in r.items() if k != "_order"} for r in sec_notes],
               "knowledge_points": kps, "claims": claims, "uncertainties": unc},
              open(Path(out, "notes.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(checks, open(Path(out, "checks.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    write_csvs(out, claims, kps, section_map)
    # ship the anchor index with the deliverable: PDF block ids depend on the extractor version, so a reviewer
    # resolves every anchor here (id -> page, section, exact text) instead of re-extracting
    json.dump({"note": "anchor index: every claim source_id / ids entry resolves to one unit here",
               "material": (prep.get("material") or {}).get("file"),
               "units": [{k: u.get(k) for k in ("id", "page", "kind", "section", "text") if u.get(k) is not None}
                         for u in ctx.units]},
              open(Path(out, "source_units.json"), "w", encoding="utf-8"), ensure_ascii=False)
    write_card_row(out, paper, card, checks, prep.get("case_id"))
    write_md(out, prep, paper, notes, card, sec_notes, kps, unc, checks, ctx)
    if not quiet:
        print(f"status={status} ({short(reason, 200)})")
        print(f"items={stats['items']} verified={stats['verified']} kps={len(kps)} sections {len(covered)}/{len(expected)} "
              f"order_ok={order_ok} repairs={len(ctx.log)} elapsed_since_prepare={checks['elapsed_since_prepare_s']}s")
        for pe in notes.get("_parse_errors") or []:
            print("JSON ERROR (fix this first, one edit):", short(pe, 420))
        for fl in stats["failed"][:12]:
            print("FAILED", short(fl, 220))
        if missing_fields:
            print("MISSING card fields (fill or declare not_reported):", ", ".join(missing_fields))
        if missing_secs:
            print("MISSING section notes:", ", ".join(missing_secs))
        if status == "answered" or draft:
            print("DONE: deliverables in", out)
        else:
            print("Fix the FAILED/MISSING items in notes_*.json with one small edit and re-run (max 2 loops); "
                  "if time is short, stop - the deliverable is valid and flags what is unverified.")
    return res


def write_card_row(out, paper, card, checks, case_id):
    """One row per paper with fixed columns, so cards of several papers can be stacked and compared."""
    cols = ["case_id", "title", "year", "study_type", "field"] + CARD_FIELDS + ["status", "verified_items"]
    row = {"case_id": case_id, "title": paper.get("title", ""), "year": paper.get("year", ""),
           "study_type": paper.get("study_type", ""), "field": paper.get("field", ""), "status": checks["status"],
           "verified_items": f"{checks['verified']}/{checks['items']}"}
    for f in CARD_FIELDS:
        row[f] = " || ".join(f"{it['text']} [{','.join(it['ids'][:2])}]" for it in card.get(f, []))
    with open(Path(out, "paper_card_row.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerow(row)


def write_csvs(out, claims, kps, section_map):
    with open(Path(out, "evidence_map.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["claim_id", "kind", "statement", "source_id", "location", "evidence_quote", "condition", "claim_origin",
                    "conflict_ref", "verified"])
        for c in claims:
            w.writerow([c["claim_id"], c["kind"], c["statement"], c["source_id"], c["location"], c["evidence"],
                        c["condition"], c.get("claim_origin") or "", " ".join(c.get("conflict_ref") or []), c["verified"]])
    with open(Path(out, "knowledge_points.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["kp_id", "term", "type", "definition", "aliases", "anchors", "quote", "verified"])
        for k in kps:
            w.writerow([k["kp_id"], k["term"], k["type"], k["definition"], "; ".join(k["aliases"]), "; ".join(k["ids"]),
                        k["quote"], k["verified"]])
    with open(Path(out, "section_map.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sec_id", "title", "role", "first_id", "last_id", "units", "pages", "source"])
        for s in section_map:
            w.writerow([s["sec_id"], s["title"], s["role"], s["first"], s["last"], s["units"], s["pages"], s["source"]])


def md_cell(s):
    return str(s or "").replace("|", "\\|").replace("\n", " ")


def cav(it):
    return f" (caveat: value under conflict {', '.join(it['conflict_ref'])}, see review items)" if it.get("conflict_ref") else ""


def write_md(out, prep, paper, notes, card, sec_notes, kps, unc, checks, ctx):
    L_ = []
    L_.append(f"# Structured reading notes: {paper.get('title') or prep.get('case_id')}")
    meta = ", ".join(f"{k}: {v}" for k, v in paper.items() if v and k != "title")
    L_.append(f"\ncase_id: `{prep.get('case_id')}` | status: **{checks['status']}** ({checks['reason']}) | {meta}")
    L_.append(f"\nVerification: {checks['verified']}/{checks['items']} notes machine-verified (anchor exists, quote "
              f"verbatim, numbers traceable); sections noted {checks['sections_noted']}/{checks['sections_expected']}. "
              "Anchor format: `<unit id> | <section> | p.<page>`; every unit id resolves to /app/work/units.json.")
    if notes.get("summary"):
        L_.append(f"\n## Summary\n\n{notes['summary']}")
    L_.append("\n## Paper card\n\n| field | note | anchor | verbatim evidence | condition |\n|---|---|---|---|---|")
    for f in card:
        for it in card[f]:
            mark = "" if it["verified"] else " (unverified)"
            L_.append(f"| {FIELD_ZH.get(f, f)} / {f} | {md_cell(C.tag(it) + it['text'] + cav(it))}{md_cell(' [' + str(it.get('value')) + ']' if it.get('value') else '')} | "
                      f"{md_cell(', '.join(it['ids'][:3]))}{mark} | {md_cell(short(it['quote'], 200))} | {md_cell(it.get('condition'))} |")
        if not card[f]:
            L_.append(f"| {FIELD_ZH.get(f, f)} / {f} | not reported in the material (see uncertainties) | | | |")
    L_.append("\n## Section notes (paper's own order)\n")
    if checks.get("section_order_ok") is False:
        L_.append("_Section notes were re-ordered to the paper's order._\n")
    for r in sec_notes:
        L_.append(f"### {r['sec_id']} {r['title'] or ''} [{r['role']}] ({r['range']}{', p.' + r['pages'] if r['pages'] else ''})")
        if r["purpose"]:
            L_.append(f"- Purpose: {r['purpose']}")
        if r["summary"]:
            L_.append(f"- Summary: {r['summary']}")
        for it in r["points"]:
            mark = "" if it["verified"] else " (unverified)"
            L_.append(f"- {C.tag(it)}{it['text']}{cav(it)} [{', '.join(it['ids'][:3])}]{mark}" + (f" - \"{short(it['quote'], 160)}\"" if it['quote'] else ""))
        if r["link_next"]:
            L_.append(f"- Leads to next: {r['link_next']}")
        L_.append("")
    L_.append("\n## Knowledge points\n\n| id | term | type | definition | aliases | anchors |\n|---|---|---|---|---|---|")
    for k in kps:
        L_.append(f"| {k['kp_id']} | {md_cell(k['term'])} | {k['type']} | {md_cell(k['definition'])} | "
                  f"{md_cell('; '.join(k['aliases']))} | {md_cell(', '.join(k['ids'][:3]))} |")
    L_.append("\n## Not reported, conflicts and review items\n")
    for u in unc:
        L_.append("- " + "; ".join(f"{k}: {short(v if not isinstance(v, list) else ', '.join(map(str, v)), 200)}"
                                   for k, v in u.items() if v))
    L_.append("\n## Files\n\n- notes.json: all fields (paper card, section notes, knowledge points, claims) for reuse/comparison\n"
              "- knowledge_points.csv, evidence_map.csv, section_map.csv: searchable tables\n- checks.json: verification log")
    Path(out, "notes.md").write_text("\n".join(L_) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--draft", action="store_true")
    a = ap.parse_args()
    run(a.work, a.out, draft=a.draft)


if __name__ == "__main__":
    main()
