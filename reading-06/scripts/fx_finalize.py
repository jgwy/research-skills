#!/usr/bin/env python3
"""Step 3. Merge the field answers, verify each against the source units, and write the deliverables.

Reads  /app/work/fx/answers/*.json   (each file: one record, a list of records, or {"fields": [...]};
                                       a later file overrides an earlier one for the same field_id)
Writes /app/output/result.json        (case_id, status, result, claims, uncertainties + run_status)
       /app/output/field_table.csv    (flat export, one row per field)
       /app/output/field_table.md     (human-readable table for spot checks)
       /app/output/extraction_audit.json (every check, per field)
Prints errors (must fix) and warnings (judge, then fix or explain in "note"). Re-run after every fix.
"""
import csv
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxlib as L  # noqa: E402

DICTIONARY = {
    "status": {
        "reported": "Value stated in the supplied material; at least one verbatim quote with its unit id supports it.",
        "not_reported": "The material does not state this value (searched; search terms listed). Absent is not zero.",
        "source_conflict": "Two or more places in the material state incompatible values; all are listed, none is chosen silently.",
        "extraction_failed": "The value may exist but could not be read here (scanned page, image-only figure, unreadable file, "
                             "run budget). Human take-over location given.",
    },
    "statement_type": {
        "measured_result": "A number or finding the authors measured in this study.",
        "author_conclusion": "A conclusion the authors state firmly.",
        "limitation": "A limitation, caveat or boundary condition the authors state.",
        "speculation": "Hedged or interpretive wording (may, might, suggest, would, likely); kept hedged, never upgraded.",
        "method_parameter": "A design or protocol setting (n, dose, duration, temperature, instrument).",
        "background_or_cited": "A value attributed to other work, not measured in this study.",
        "derived": "Computed by the extractor from stated numbers; formula given; not a quotation.",
    },
    "rules": [
        "value is copied verbatim from the source (no unit conversion, no rounding, no merging); scalar is parsed from it.",
        "every number in value must appear in a cited quote unless the record is marked derived with a formula.",
        "experimental_condition = the sample/group/setting/time point under which the value holds; comparator = the baseline it is compared with; units = as written in the source.",
        "paragraph_id + quote + location on each record = its primary evidence; all evidence items stay in evidence[].",
        "statistic = the statistic type and its qualifiers (mean ± SD, median [IQR], OR (95% CI), r, p, n).",
        "locators: unit id (organiser paragraph_id when given, else p<page>-b<block>), page when known, table row/column path.",
        "quotes are checked as substrings of the cited unit after whitespace/dash/minus normalisation only.",
    ],
}


HANDLING = {
    "not_reported": "Recorded as not reported (absent is not zero); no value inferred. Human take-over: re-run the listed searches or consult the cited figure/supplement if obtainable.",
    "source_conflict": "All conflicting statements kept with their own quotes; none silently chosen. Human take-over: decide which statement the study design supports.",
    "extraction_failed": "No value given; the location where a human should read it is listed.",
    "hedged_wording": "Kept with its hedge; not upgraded to a finding.",
    "derived_value": "Shown only as an extractor computation next to the stated value, never as the value.",
    "review_flag": "Value kept verbatim; flagged for manual verification against the original paper.",
}


def load_answers():
    recs, files = {}, sorted(glob.glob(os.path.join(L.WORK, "answers", "*.json")),
                         key=lambda q: (os.path.getmtime(q), [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", os.path.basename(q))]))
    single = os.path.join(L.WORK, "answers.json")
    if os.path.exists(single):
        files.insert(0, single)
    bad = []
    for p in files:
        try:
            obj = json.load(open(p, encoding="utf-8"))
        except Exception as e:
            bad.append(f"{os.path.basename(p)}: invalid JSON ({e}); fix the file")
            continue
        if isinstance(obj, dict) and isinstance(obj.get("fields"), list):
            obj = obj["fields"]
        if isinstance(obj, dict):
            obj = [obj]
        for r in obj if isinstance(obj, list) else []:
            if isinstance(r, dict) and r.get("field_id") is not None:
                recs[str(r["field_id"])] = r
    return recs, bad


def parse_scalar(value):
    if value is None:
        return None, {}
    v = L.norm(value)
    v = re.sub(r"(?<=\d) (?=\d{3}\b)", "", v)
    extra = {}
    if len(re.findall(r"[a-z]{3,}", v)) > 4:
        return None, {}
    m = re.match(r"^\s*([<>≤≥~≈]=?)?\s*([-+]?\d[\d,]*\.?\d*(?:e[-+]?\d+)?)\s*(?:±)\s*([\d.,]+(?:e[-+]?\d+)?)\s*([a-z*†‡§]{0,3})\b", v)
    if m:
        extra["dispersion"] = float(m.group(3).replace(",", ""))
        if m.group(4):
            extra["marker"] = m.group(4)
        if m.group(1):
            extra["qualifier"] = m.group(1)
        return float(m.group(2).replace(",", "")), extra
    m = re.match(r"^\s*([-+]?\d[\d,]*\.?\d*)\s*(?:-|to)\s*([-+]?\d[\d,]*\.?\d*)\b", v)
    if m and not re.match(r"^\s*\d{4}-\d{2}", v):
        lo, hi = float(m.group(1).replace(",", "")), float(m.group(2).replace(",", ""))
        return {"low": lo, "high": hi}, {}
    m = re.match(r"^\s*([<>≤≥~≈]=?|about|approximately|around|almost|more than|less than|over|up to)?\s*([-+]?\d[\d,]*\.?\d*(?:e[-+]?\d+)?)", v)
    if m:
        if m.group(1):
            extra["qualifier"] = m.group(1)
        try:
            return float(m.group(2).replace(",", "")), extra
        except ValueError:
            return None, extra
    nums = L.numbers(v)
    if len(nums) == 1:
        return float(nums[0]), {"qualifier": "embedded in text"}
    return None, {}


DASHES = "-−–—‐‑‒"


def source_span(qn, text):
    """The verbatim source substring whose normalised form is qn (dashes, quotes, spaces, case), or None."""
    parts = []
    for ch in qn:
        if ch == "-":
            parts.append("[" + re.escape(DASHES) + "]")
        elif ch == '"':
            parts.append('["“”]')
        elif ch == "'":
            parts.append("['‘’]")
        elif ch == " ":
            parts.append(r"\s+")
        elif ch == "±":
            parts.append(r"(?:±|\+/-|\+-)")
        else:
            parts.append(re.escape(ch))
    try:
        m = re.search("".join(parts).replace(r"\s+\|\s+", r"\s*\|\s*"), text, re.I)
    except re.error:
        return None
    return m.group(0) if m else None


def verify_quote(quote, unit):
    """Return ('exact'|'segments'|'fail', detail)."""
    if not quote or unit is None:
        return "fail", "no quote" if not quote else "unit id not found"
    qn, un = L.norm(quote), L.norm(unit["text"])
    qn = qn.strip(" .\"'")
    if qn and qn in un:
        if str(quote).strip() in unit["text"]:
            return "exact", ""
        orig = source_span(qn, unit["text"])
        return ("restored", orig) if orig else ("normalised_match", "")
    segs = [s.strip(" .\"'") for s in re.split(r"\s*(?:\||\.\.\.|…|\t|;)\s*", qn)]
    segs = [s for s in segs if len(s) >= 2]
    if segs and all(s in un for s in segs):
        # find one source line that contains every segment: that line becomes the verbatim quote
        for line in unit["text"].splitlines():
            ln = L.norm(line)
            if all(s in ln for s in segs):
                return "exact_line", line.strip()
        return "segments", f"{len(segs)} segments found separately"
    missing = [s for s in segs if s not in un][:2]
    return "fail", "not found verbatim: " + "; ".join(L.clip(m, 60) for m in missing)


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def period_check(text):
    """Stated duration (N-month / N years) vs a stated date range (Month YYYY to Month YYYY): return a warning or None."""
    t = L.norm(text)
    rng = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})\s*(?:-|to|until|through)\s*"
                    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})", t)
    if not rng:
        return None
    m1, y1, m2, y2 = MONTHS[rng.group(1)], int(rng.group(2)), MONTHS[rng.group(3)], int(rng.group(4))
    span = (y2 - y1) * 12 + (m2 - m1) + 1
    for d in re.finditer(r"\b(\d+(?:\.\d+)?)[- ]?(month|year)s?\b", t):
        n = float(d.group(1)) * (12 if d.group(2) == "year" else 1)
        if abs(n - span) > 1.5:
            return (f"stated duration '{d.group(0)}' vs date range '{rng.group(0)}' = {span} months: "
                    "arithmetic disagreement -> source_conflict unless explained")
    return None


def hedged(text):
    t = L.norm(text)
    return [re.sub(r"\\b|\?|\(|\)|\|", "", h) for h in L.HEDGES if re.search(h, t)]


def check(rec, field, U):
    errs, warns = [], []
    st = rec.get("status")
    if st not in L.STATUSES:
        errs.append(f"status {st!r} not in {L.STATUSES}")
    ev = rec.get("evidence") or []
    if isinstance(ev, dict):
        ev = [ev]
    ev_out = []
    for e in ev:
        if not isinstance(e, dict):
            errs.append("evidence items must be objects {id, quote, where}")
            continue
        uid = str(e.get("id") or e.get("paragraph_id") or e.get("source_id") or "")
        u = U.get(uid)
        res, detail = verify_quote(e.get("quote"), u)
        out = dict(e)
        out["id"] = uid
        if res == "restored":         # matched after dash/quote/space normalisation: ship the source's own characters
            out["quote"] = detail
            res = "exact"
        if res == "exact_line":       # shorthand cell quote -> full verbatim source row, shorthand kept as 'cell'
            out["cell"] = e.get("quote")
            out["quote"] = detail
            res = "exact"
        out["quote_check"] = res
        if u:
            if u.get("page") and not out.get("page"):
                out["page"] = u["page"]
            out["unit_kind"] = u["kind"]
            if u.get("label"):
                out.setdefault("label", u["label"])
        if res == "fail":
            errs.append(f"evidence {uid or '?'}: {detail}")
        ev_out.append(out)
    verified = [e for e in ev_out if e["quote_check"] != "fail"]
    quotes = " ".join(e.get("quote", "") for e in verified)
    val = rec.get("value")
    if st == "reported":
        if val in (None, "", []):
            errs.append("reported but value is empty")
        if not verified:
            errs.append("reported needs >= 1 evidence with a verbatim quote")
    if st in ("reported", "source_conflict") and val not in (None, ""):
        qn = L.numbers(quotes)
        derived = rec.get("derived") or rec.get("statement_type") == "derived"
        vclean = re.sub(r"(?i)\b(table|tab\.|fig\.?|figure|panel|supplementary|suppl\.?|ref\.?|section|eq\.?|equation)\s*s?\d+[a-z]?", " ", str(val))
        vclean = re.sub(r"\bS\d+\b", " ", vclean)
        miss = [n for n in L.numbers(vclean) if not L.num_in(n, qn)]
        if miss and not derived:
            errs.append(f"numbers {miss[:4]} of value not in any verified quote (quote the cell/sentence, or mark derived with formula)")
    if st == "source_conflict":
        vals = {L.norm(e.get("value") or e.get("quote")) for e in verified}
        if len(verified) < 2 or len(vals) < 2:
            errs.append("source_conflict needs >= 2 verified evidence items, each with its own 'value'")
    if st == "not_reported":
        if not rec.get("searched"):
            errs.append("not_reported needs 'searched': the regexes/terms you searched (fx_show --find)")
        if not rec.get("reason"):
            warns.append("not_reported without 'reason' (e.g. 'only shown graphically in Fig N; no number in text/tables')")
        if val not in (None, "", "not reported", "not_reported"):
            warns.append("not_reported but value is filled; put partial/qualitative info in 'note' or use reported")
    if st == "extraction_failed" and not rec.get("reason"):
        errs.append("extraction_failed needs 'reason' and where a human should look")
    unit = rec.get("unit")
    if st == "reported" and unit and not rec.get("unit_source") and L.norm(unit) not in ("none", "dimensionless", "unitless", "n/a", "count", "counts", "not stated", "replicates",
                                                         "animals", "patients", "subjects", "participants", "samples", "cultures"):
        ctx = " ".join(L.norm(U[e["id"]]["text"]) for e in verified if e["id"] in U)
        core = [t for t in re.split(r"[\s/·*^()]+", L.norm(unit)) if t and not t.isdigit()]
        if core and not any(t in ctx for t in core):
            warns.append(f"unit {unit!r} not found in cited units; cite where the unit is stated or set unit_source")
    if st == "reported" and not unit:
        nums = L.numbers(str(val or ""))
        if nums and not re.search(r"%|ratio|index|\br\b|or\b|count|n\b", L.norm(str(val) + " " + str(rec.get("statistic")))):
            warns.append("numeric value without unit: give unit, or 'dimensionless', or 'not stated' (missing unit is not dimensionless)")
    allq = " ".join(str(e.get("quote", "")) for e in ev_out) + " " + str(val or "")
    pc = period_check(allq)
    if pc and st == "reported":
        errs.append(pc.replace("source_conflict unless explained", "this field must be source_conflict "
                               "(both statements quoted, each with its own value)"))
    stype = rec.get("statement_type")
    if st == "reported" and stype in ("measured_result", "author_conclusion", "speculation") and not rec.get("cross_check"):
        warns.append("no 'cross_check': state whether the abstract/conclusion agrees, disagrees (-> source_conflict) or is silent")
    if stype and stype not in L.STATEMENT_TYPES:
        warns.append(f"statement_type {stype!r} not in {L.STATEMENT_TYPES}")
    hed = hedged(re.sub(r"\b(could|would|may|might) not\b|\bcannot\b", " ", L.norm(quotes))) if quotes else []
    if hed and stype in ("author_conclusion", "measured_result"):
        warns.append(f"quote has hedge words {hed[:3]}: is this speculation? keep the hedge in 'value'")
    sc, extra = parse_scalar(val) if st in ("reported", "source_conflict") else (None, {})
    if isinstance(sc, float) and extra.get("dispersion") is not None and sc != 0 and extra["dispersion"] > 3 * abs(sc):
        warns.append(f"dispersion {extra['dispersion']} > 3x value {sc}: possible typesetting error in source; flag in uncertainties")
    return errs, warns, ev_out, sc, extra, hed


STD_KEYS = ("case_id", "source", "status", "status_reason", "result", "claims", "uncertainties", "run_status")


def fill_contract(result, contract):
    """Every output_contract key of the case appears in result.json. Standard keys stay; any other key is filled
    from the matching block (reading/result -> field table, evidence/boundaries -> per-field evidence + gaps,
    status/run -> run_status, claims/conclusions -> claims). A block moved under a contract key leaves a pointer in
    its standard place, so nothing is written twice."""
    if not isinstance(contract, dict):
        return result
    extra = [k for k in contract if k not in STD_KEYS]
    if not extra:
        return result
    table = result["result"].get("field_table") or []
    ev = [{"field_id": r.get("field_id"), "status": r.get("status"), "value": r.get("value"),
           "evidence": [{"id": e.get("id"), "page": e.get("page"), "quote": e.get("quote"), "where": e.get("where")}
                        for e in (r.get("evidence") or [])],
           **({"reason": r.get("status_reason")} if r.get("status_reason") else {})} for r in table]
    gaps = [u for u in result.get("uncertainties") or []]
    moved = {}
    for k in extra:
        kl = k.lower()
        if re.search(r"(boundar|uncertain|limit|not_report|unreport|gap|边界|不确定|未报告|无法判断)", kl) or \
                re.search(r"(evidence|source|locat|provenance|citation|anchor|证据|来源|定位|出处)", kl):
            val = {"field_evidence": ev}
            if re.search(r"(boundar|uncertain|limit|not_report|unreport|gap|边界|不确定|未报告|无法判断)", kl) or \
                    not any(re.search(r"(boundar|uncertain|limit|边界|不确定|未报告)", x.lower()) for x in extra if x != k):
                val["boundaries"] = gaps
        elif re.search(r"(status|state|run|状态|运行)", kl):
            val = result["run_status"]
            moved.setdefault("run_status", k)
        elif re.search(r"(claim|conclusion|finding|结论)", kl):
            val = result["claims"]
            moved.setdefault("claims", k)
        elif re.search(r"(result|read|answer|extract|field|table|output|结果|抽取|解析|字段|答案)", kl) and "result" not in moved:
            val = result["result"]
            moved["result"] = k
        else:
            val = {"summary": result["result"].get("summary"), "field_table": "see top-level key '%s'" % moved.get("result", "result")}
        result[k] = val
    for std, k in moved.items():
        if std not in contract and std in result:
            result[std] = {"see": "top-level key '%s'" % k}
    return result


def main():
    L.ensure_dirs()
    case = L.load_json(os.path.join(L.WORK, "case.json"), {}) or {}
    fdata = L.load_json(os.path.join(L.WORK, "fields.json"), {"fields": []})
    fields = fdata["fields"]
    src = L.load_json(os.path.join(L.WORK, "source.json"), {"units": [], "notes": []})
    U = {u["id"]: u for u in src["units"]}
    answers, bad = load_answers()
    extra_notes = L.load_json(os.path.join(L.WORK, "notes.json"), []) or []
    if isinstance(extra_notes, dict):
        extra_notes = [extra_notes]
    table, claims, uncs, audit = [], [], [], {}
    n_err = n_warn = 0
    known = {f["field_id"] for f in fields}
    for fid in answers:
        if fid not in known:
            bad.append(f"answer for unknown field_id {fid!r} ignored (ids are case-sensitive)")
    checks = L.load_json(os.path.join(L.WORK, "consistency.json"), []) or []
    for f in fields:
        fid = f["field_id"]
        rec = answers.get(fid)
        if rec is None:
            rec = {"field_id": fid, "status": "extraction_failed", "reason": "not extracted in this run (no answer written)"}
            errs, warns = [], []
            ev, sc, extra, hed = [], None, {}, []
        else:
            errs, warns, ev, sc, extra, hed = check(rec, f, U)
        ev_ids = {str(e.get("id")) for e in ev}
        ftext = L.norm(" ".join([str(f["name"]), json.dumps(f["spec"], ensure_ascii=False), str(rec.get("value"))]))
        for chk in checks:
            keys = chk.get("keys") or []
            rel = sum(1 for k in keys if L.norm(k) in ftext)
            need = 2 if chk.get("type") == "scope_check" else 1
            hit = (set(chk.get("ids", [])) <= ev_ids) if chk.get("type") == "scope_check" else bool(ev_ids & set(chk.get("ids", [])))
            if chk.get("type") == "scope_check" and rec.get("status") == "reported":
                hit = bool(ev_ids & set(chk.get("ids", [])))       # warn a reported field on either side
            if hit and rel >= need:
                chk.setdefault("fields", []).append(fid)
                if rec.get("status") == "reported" and not rec.get("conflict_resolution"):
                    warns.append(f"consistency finding [{chk['type']}] touches this field's evidence: "
                                 f"{L.clip(chk['detail'], 160)} -> source_conflict, or explain in 'conflict_resolution'")
        n_err += len(errs)
        n_warn += len(warns)
        out = {"field_id": fid, "field_name": f["name"], "requested": f["spec"],
               "status": rec.get("status"), "status_reason": rec.get("reason"),
               "value": rec.get("value"), "scalar": rec.get("scalar", sc),
               "units": ("n/a (qualitative)" if rec.get("value") and not re.search(r"\d", str(rec.get("value")))
                        and str(rec.get("unit") or "not stated").lower() in ("not stated", "none", "n/a", "")
                        else rec.get("unit")),
               "statistic": rec.get("statistic"), "experimental_condition": rec.get("condition"),
               "comparator": rec.get("comparator"), "statement_type": rec.get("statement_type"),
               "paragraph_id": (ev[0].get("id") if ev else None), "quote": (ev[0].get("quote") if ev else None),
               "location": ({k: v for k, v in (("paragraph_id", ev[0].get("id")), ("section", (U.get(str(ev[0].get("id"))) or {}).get("section")),
                                                ("page", ev[0].get("page")), ("label", ev[0].get("label")), ("where", ev[0].get("where"))) if v}
                            if ev else None),
               "evidence": ev, "confidence": rec.get("confidence", "medium")}
        if len(ev) > 1:
            out["paragraph_ids"] = list(dict.fromkeys(str(e.get("id")) for e in ev))
        for k, v in extra.items():
            out.setdefault(k, v)
        for k in ("derived", "searched", "note", "unit_source", "conflict_resolution", "cross_check"):
            if rec.get(k) not in (None, "", []):
                out[k] = rec[k]
        out["verification"] = {"errors": errs, "warnings": warns,
                               "quotes_verified": sum(1 for e in ev if e["quote_check"] != "fail"), "quotes_total": len(ev)}
        table.append(out)
        audit[fid] = out["verification"]
        seen_c = set()
        for i, e in enumerate(ev, 1):
            ck = (str(e.get("id")), L.norm(e.get("quote")))
            if ck in seen_c:
                continue          # same quote cited twice for one field: one claim
            seen_c.add(ck)
            claims.append({"claim_id": f"{fid}-c{i}", "field_id": fid,
                           "kind": rec.get("statement_type") or "measured_result",
                           "statement": f"{f['name']}: {e.get('value') or rec.get('value')}"
                                        + (f" [{rec.get('condition')}]" if rec.get("condition") else ""),
                           "evidence": e.get("quote"), "source_id": e.get("id"),
                           "location": {k: v for k, v in (("paragraph_id", e.get("id")), ("section", (U.get(str(e.get("id"))) or {}).get("section")),
                                                         ("page", e.get("page")), ("label", e.get("label")), ("where", e.get("where"))) if v},
                           "status": rec.get("status"), "quote_check": e.get("quote_check")})
        st = rec.get("status")
        if st in ("not_reported", "source_conflict", "extraction_failed"):
            uncs.append({"field_id": fid, "type": st, "detail": rec.get("reason") or rec.get("note") or "",
                         "evidence_ids": [e.get("id") for e in ev],
                         "human_review": ("verify against " + ", ".join(str(e.get("id")) + (f" ({e['where']})" if e.get("where") else "") for e in ev))
                                         if ev else ("re-run the listed searches: " + "; ".join(map(str, rec.get("searched") or [])))[:300]})
        if hed and rec.get("statement_type") in ("speculation", "author_conclusion", "measured_result"):
            uncs.append({"field_id": fid, "type": "hedged_wording", "detail": f"source wording is hedged ({', '.join(hed[:3])}); "
                         "kept as stated, not upgraded to fact", "evidence_ids": [e.get("id") for e in ev]})
        for w in warns:
            if ("dispersion" in w or "duration" in w) and not rec.get("note"):
                uncs.append({"field_id": fid, "type": "review_flag", "detail": w})
        if rec.get("derived"):
            uncs.append({"field_id": fid, "type": "derived_value", "detail": f"extractor-computed, not quoted: {rec['derived']}"})
        if rec.get("confidence") in ("low", "medium") and st == "reported" and rec.get("note"):
            uncs.append({"field_id": fid, "type": "review_note", "detail": rec.get("note")})
        if rec.get("confidence") == "low" and st == "reported" and not rec.get("note"):
            uncs.append({"field_id": fid, "type": "low_confidence", "detail": rec.get("note") or "extractor marked low confidence"})
    counts = {s: sum(1 for r in table if r["status"] == s) for s in L.STATUSES}
    pending = sum(1 for f in fields if f["field_id"] not in answers)
    if not fields or not U:
        status = "input_error"
    elif counts["reported"] == 0 and counts["source_conflict"] == 0:
        status = "insufficient_evidence"
    elif pending or counts["extraction_failed"]:
        status = "partial"
    else:
        status = "answered"
    hist_p = os.path.join(L.WORK, "history.json")
    hist = L.load_json(hist_p, []) or []
    hist.append({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "answered_fields": len(answers),
                 "errors": n_err, "warnings": n_warn, "status": status})
    L.save_json(hist_p, hist)
    PRIORITY = ["source_conflict", "not_reported", "extraction_failed", "review_flag", "hedged_wording",
                "derived_value", "low_confidence", "review_note"]
    merged, order = {}, []
    for u in uncs:
        fid_u = u.get("field_id")
        if fid_u is None:
            order.append(u)
            continue
        if fid_u not in merged:
            merged[fid_u] = dict(u, also=[])
            order.append(merged[fid_u])
            continue
        m = merged[fid_u]
        pri = lambda t: PRIORITY.index(t) if t in PRIORITY else len(PRIORITY)
        if pri(u.get("type")) < pri(m.get("type")):
            m["also"].append({"type": m["type"], "detail": m.get("detail")})
            for k in ("type", "detail", "evidence_ids", "human_review"):
                if k in u:
                    m[k] = u[k]
        elif str(u.get("detail")) != str(m.get("detail")):
            m["also"].append({"type": u.get("type"), "detail": u.get("detail")})
    for m in merged.values():
        if not m["also"]:
            m.pop("also")
    uncs = order
    # drop extractor notes that only restate a field-level uncertainty (same numbers / same evidence ids)
    def nums_of(x):
        return set(L.numbers(json.dumps(x, ensure_ascii=False)))
    field_nums = [nums_of(m) | set(map(str, m.get("evidence_ids") or [])) for m in merged.values()]
    field_ids = {f["field_id"] for f in fields}
    field_ev = set()
    for r_ in table:
        if r_["status"] in ("source_conflict", "not_reported", "extraction_failed") or r_.get("note"):
            field_ev |= {str(e.get("id")) for e in r_["evidence"]}
    kept_notes = []
    for n in extra_notes if isinstance(extra_notes, list) else []:
        if not isinstance(n, dict):
            continue
        if re.search(r"\b(" + "|".join(map(re.escape, field_ids)) + r")\b", str(n.get("detail", ""))) if field_ids else False:
            continue          # about a requested field: belongs in that field's record, not here
        nn = {x for x in L.numbers(str(n.get("detail", ""))) if len(x.replace(".", "")) >= 3}
        if len(nn) >= 1 and any(len(nn & fnum) >= min(2, len(nn)) for fnum in field_nums):
            continue          # restates numbers already carried by a field-level uncertainty
        kept_notes.append(n)
    extra_notes = kept_notes
    for u in uncs:
        if u.get("type") in HANDLING and "handling" not in u:
            u["handling"] = HANDLING[u["type"]]
    # paper-level key claims written by the agent: /app/work/fx/claims.json
    pcl = L.load_json(os.path.join(L.WORK, "claims.json"), []) or []
    paper_claims = []
    for i, c in enumerate(pcl if isinstance(pcl, list) else [], 1):
        if not isinstance(c, dict):
            continue
        uid = str(c.get("id") or c.get("source_id") or "")
        res, detail = verify_quote(c.get("quote") or c.get("evidence"), U.get(uid))
        q = detail if res in ("exact_line", "restored") else (c.get("quote") or c.get("evidence"))
        if res == "fail":
            bad.append(f"paper claim {i} ({uid}): quote {detail}")
        paper_claims.append({"claim_id": f"K{i:02d}", "field_id": None,
                             "kind": c.get("kind") or "explicit_result", "statement": c.get("statement"),
                             "evidence": q, "source_id": uid,
                             "location": {k: v for k, v in (("paragraph_id", uid), ("section", (U.get(uid) or {}).get("section")),
                                                            ("page", (U.get(uid) or {}).get("page")), ("where", c.get("where"))) if v},
                             "conditions": c.get("conditions"),
                             "quote_check": "exact" if res in ("exact", "exact_line", "restored") else res})
    claims = paper_claims + claims
    src_meta = case.get("source") if isinstance(case.get("source"), dict) else {}
    result = {
        "case_id": case.get("case_id", "UNKNOWN"),
        "source": {k: src_meta.get(k) for k in ("paper_id", "title", "doi") if src_meta.get(k)},
        "status": status,
        "status_reason": (f"all {len(fields)} requested fields processed: {counts['reported']} reported, "
                          f"{counts['source_conflict']} source_conflict, {counts['not_reported']} not reported in the supplied "
                          f"material, {counts['extraction_failed']} extraction_failed, {pending} pending"),
        "result": {
            "field_table": table,
            "summary": {"n_fields": len(fields), **counts, "pending": pending,
                        "validation_errors": n_err, "validation_warnings": n_warn},
            "consistency_checks": [dict(c, note="automatic material-wide scan; a prompt to verify, not a verdict")
                                   for c in checks if c.get("type") != "scope_check" or c.get("fields")],
            "field_dictionary": DICTIONARY,
            "sources": {"material_notes": src.get("notes", []), "units_indexed": len(U),
                        "fields_file": fdata.get("source_path")},
            "exports": {"csv": "field_table.csv", "markdown": "field_table.md", "audit": "extraction_audit.json"},
        },
        "claims": claims,
        "uncertainties": uncs + [dict(n, source="extractor_review") for n in extra_notes if isinstance(n, dict)]
                         + [{"type": "input_note", "detail": m} for m in bad],
        "run_status": {"state": "complete" if status == "answered" and n_err == 0 else ("complete_with_flags" if n_err == 0 else "needs_review"),
                       "reason": f"{len(answers)}/{len(fields)} fields answered; {n_err} validation errors, {n_warn} warnings",
                       "method": "fx_prepare (unit index + candidate ranking) -> agent reads cited units -> fx_finalize "
                                 "(verbatim quote, number-in-quote, unit, hedge, status-rule checks)",
                       "change_log": hist[-8:]},
    }
    result = fill_contract(result, case.get("output_contract"))
    L.save_json(os.path.join(L.OUT, "result.json"), result)
    L.save_json(os.path.join(L.OUT, "extraction_audit.json"), audit)
    cols = ["field_id", "field_name", "status", "value", "scalar", "units", "statistic", "experimental_condition", "comparator",
            "statement_type", "evidence_ids", "pages", "quotes", "status_reason", "confidence"]
    with open(os.path.join(L.OUT, "field_table.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in table:
            w.writerow([r["field_id"], r["field_name"], r["status"], r["value"], json.dumps(r["scalar"]) if isinstance(r["scalar"], dict) else r["scalar"],
                        r["units"], r["statistic"], r["experimental_condition"], r["comparator"], r["statement_type"],
                        " ; ".join(str(e.get("id")) for e in r["evidence"]), " ; ".join(str(e.get("page", "")) for e in r["evidence"]),
                        " || ".join(str(e.get("quote")) for e in r["evidence"]), r["status_reason"], r["confidence"]])
    with open(os.path.join(L.OUT, "field_table.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# Field table: case {result['case_id']} (status {status})\n\n")
        fh.write("| field | status | value | unit | statistic | condition | comparator | type | evidence / reason |\n|" + "---|" * 9 + "\n")
        def cell(x):
            return str(x if x is not None else "").replace("|", "/").replace("\n", " ")
        for r in table:
            evs = (f"[{r['status_reason']}] " if r.get("status_reason") else "") + "; ".join(f"{e.get('id')}" + (f" p{e['page']}" if e.get("page") else "") + f" \"{L.clip(e.get('quote', ''), 90)}\"" for e in r["evidence"])
            fh.write("| " + " | ".join(cell(x) for x in (r["field_id"], r["status"], r["value"], r["units"], r["statistic"],
                                                          r["experimental_condition"], r["comparator"], r["statement_type"], evs)) + " |\n")
    print(f"status={status} answered={len(answers)}/{len(fields)} counts={counts} errors={n_err} warnings={n_warn}")
    for m in bad:
        print("  INPUT:", m)
    if pending:
        print("  pending (no answer yet):", " ".join(f["field_id"] for f in fields if f["field_id"] not in answers))
    shown = 0
    for r in table:
        v = r["verification"]
        for e in v["errors"]:
            if shown < 30:
                print(f"  ERROR {r['field_id']}: {L.clip(e, 220)}")
            shown += 1
        for w in v["warnings"]:
            if shown < 30:
                print(f"  warn  {r['field_id']}: {L.clip(w, 220)}")
            shown += 1
    if shown >= 30:
        print(f"  ... {shown - 30} more in /app/output/extraction_audit.json")
    print("wrote result.json, field_table.csv, field_table.md, extraction_audit.json in", L.OUT)
    try:
        el = time.time() - float(open(os.path.join(L.WORK, "t0.txt")).read())
        print(f"elapsed since fx_prepare: {el:.0f} s" + ("  -> TIME IS SHORT: fix only errors, then stop" if el > 560 else ""))
    except Exception:
        pass


if __name__ == "__main__":
    main()
