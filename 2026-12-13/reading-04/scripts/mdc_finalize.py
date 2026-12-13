#!/usr/bin/env python3
"""Step 3 of multi-doc-compare: verify every cell and claim against the source paragraphs, then write deliverables.

python3 mdc_finalize.py [--work /app/work] [--out /app/output] [--input /input] [--draft] [--quiet]

Inputs (written by the agent under --work): plan.json, cells_<DOC>.json (one per document), synthesis.json.
Deterministic checks (results in verification.json and result.json["verification"]):
  anchor   the cited paragraph exists in the cited document; the quote is a verbatim (normalised) substring of it.
           A quote found in another paragraph of the same document repairs the paragraph id (logged); a quote found
           only in ANOTHER document is an attribution error (cell marked unverified).
  value    every number in a cell value occurs in the cited paragraph (else value_not_in_source).
  unit     a numeric value carries a unit (or "dimensionless"); the unit is looked up in the paragraph.
  coverage every document x field cell exists (missing ones are added as not_extracted and listed).
  absence  a not_reported cell with a "searched" regex is re-run over the document; hits are listed for review.
  pooling  a quantitative comparison may only combine documents that share a comparability group on every
           dimension, and only values with one normalised unit.
  claims   each consistency claim cites >= 2 documents with verified anchors; conflicting claims need an attribution.
Writes under --out: result.json (every output_contract key + case_id), comparison_matrix.csv / .md,
report.md (integration report + evidence cards), field_dictionary.json, verification.json.
Prints a short defect list; fix the listed items and run again (it is idempotent).
"""
import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mdc_scope import scalar_issue
import mdc_lib as L  # noqa: E402

STATUSES = {"reported", "not_reported", "unclear", "conflict_within_doc", "extraction_failed", "not_applicable",
            "not_extracted"}
RELATIONS = {"consistent", "partially_consistent", "conflicting", "not_comparable", "insufficient_evidence"}
ATTRS = {"sample", "dataset", "material", "pollutant", "method", "condition", "metric", "unit", "budget", "task",
         "baseline", "statistics", "scale", "none", "unexplained"}
CORE_FIELDS = [
    ("research_object", "object", "What is studied (system, material, organism, model, population)."),
    ("data_source", "data", "Data or samples: dataset/material name, version, size, split or preparation."),
    ("method", "method", "Method, model or treatment, with the baseline/control it is compared with."),
    ("conditions", "condition", "Experimental or evaluation conditions that change the result (dose, pH, time, budget...)."),
    ("metric", "metric", "Outcome metric: name, definition, statistic and unit as the paper uses it."),
    ("main_result", "result", "Headline quantitative result: value + unit + condition + comparator."),
    ("conclusion", "conclusion", "The paper's own conclusion: direction and strength (hedged or firm)."),
    ("limitations", "limitation", "Limitations stated by the authors (not the comparer's critique)."),
]


GENERIC_WORDS = set("""not reported unclear none see note same also only and the for with from per vs control baseline
authors author stated statement own limitation limitations conclusion firm hedged direction positive negative null
value values unit units table figure fig abstract methods results discussion introduction section paragraph page
condition conditions context headline standard derived inference comparer cannot determine determined compared
comparison yes total average mean median range approx approximately about main primary secondary first second third
direct indirect higher lower increase decrease increased decreased improved reduced dimensionless n/a na unknown
other others both each all versus against without within across between under over after before during""".split())


def clip(s, n):
    """Shorten text at a word boundary; never cut inside a word."""
    s = str(s or "")
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + " ..."

def jload(p, default):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except Exception as e:
        print(f"ERROR: {p} is not valid JSON ({e}); fix it", file=sys.stderr)
        return default


def as_list(x, *keys):
    if isinstance(x, list):
        return x
    if isinstance(x, dict):
        for k in keys:
            if isinstance(x.get(k), list):
                return x[k]
    return []


def unit_norm(u):
    u = L.norm(u or "").replace(" ", "").replace("·", "").replace("^", "").replace("−", "-")
    u = u.replace("l-1", "/l").replace("g-1", "/g").replace("ppm", "mg/l")
    return u


def nums(s):
    return {n.lstrip("-") for n in L.numbers_in(str(s or ""))}


class Corpus:
    def __init__(self, work):
        self.meta = jload(Path(work) / "corpus.json", {"docs": [], "warnings": []})
        self.docs = [d["doc_id"] for d in self.meta.get("docs", [])]
        self.units = {}
        for d in self.docs:
            self.units[d] = jload(Path(work) / "docs" / f"{d}.units.json", [])
        self.norm = {d: [(u["id"], L.norm(u["text"])) for u in us] for d, us in self.units.items()}
        self._txt = {}

    def doc_text(self, d):
        if d not in self._txt:
            self._txt[d] = L.norm(" ".join(u["text"] for u in self.units.get(d, [])))
        return self._txt[d]

    def doc_key(self, d):
        if d in self.units:
            return d
        for k in self.docs:
            if str(d).lower() == k.lower():
                return k
        return d

    def unit(self, d, pid):
        for u in self.units.get(d, []):
            if u["id"] == pid:
                return u
        for u in self.units.get(d, []):
            if u["id"].lower() == str(pid).lower() or u["id"].split("@")[0] == pid:
                return u
        return None

    def locate(self, d, quote):
        q = L.norm(quote)
        q = q.strip(" .\"'…")
        if len(q) < 6:
            return None
        parts = [p.strip() for p in re.split(r"\s*(?:\.\.\.|…)\s*", q) if len(p.strip()) >= 6]
        for pid, t in self.norm.get(d, []):
            if all(p in t for p in parts or [q]):
                return pid
        return None


def check_anchor(C, did, pid, quote, where, issues, log):
    """Return (ok, pid, text). Repairs pid within the same doc; flags cross-document quotes."""
    u = C.unit(did, pid) if pid else None
    if did not in C.units:
        issues.append({"where": where, "check": "anchor", "problem": f"unknown document {did}"})
        return False, pid, ""
    if not quote:
        if u:
            return True, u["id"], u["text"]
        issues.append({"where": where, "check": "anchor", "problem": f"no quote and paragraph {pid} not in {did}"})
        return False, pid, ""
    if u and all(p in L.norm(u["text"]) for p in [x.strip() for x in re.split(r"\s*(?:\.\.\.|…)\s*", L.norm(quote).strip(" .\"'…")) if len(x.strip()) >= 6] or [L.norm(quote)]):
        return True, u["id"], u["text"]
    hit = C.locate(did, quote)
    if hit:
        log.append(f"{where}: paragraph id {pid} -> {hit} (quote found there)")
        return True, hit, C.unit(did, hit)["text"]
    for other in C.docs:
        if other != did and C.locate(other, quote):
            issues.append({"where": where, "check": "attribution", "severity": "error",
                           "problem": f"quote is from {other} {C.locate(other, quote)}, not from {did}"})
            return False, pid, ""
    issues.append({"where": where, "check": "anchor", "severity": "error",
                   "problem": f"quote not found verbatim in {did}" + ("" if u else f" (paragraph {pid} does not exist)")})
    return False, pid, (u or {}).get("text", "")


def render(out, case, st, reason, C, fids, by, cellstr, rep):
    """report.html (matrix + report text); PDF via LibreOffice and PNG via pdftoppm when present. Never raises."""
    import html
    import shutil
    import subprocess
    t0 = time.time()
    rows = "".join("<tr><th>" + html.escape(f) + "</th>" + "".join(
        "<td>" + html.escape(cellstr(by[(d, f)])) + "</td>" for d in C.docs if (d, f) in by) + "</tr>" for f in fids)
    body = "".join("<p>" + html.escape(x) + "</p>" if not x.startswith("#") else
                   f"<h3>{html.escape(x.lstrip('# '))}</h3>" for x in rep if x.strip())
    doc = ("<!doctype html><html><head><meta charset='utf-8'><title>Comparison report</title><style>"
           "body{font-family:'Noto Sans CJK SC',Arial,sans-serif;font-size:10px;margin:18px}"
           "table{border-collapse:collapse}td,th{border:1px solid #888;padding:3px;vertical-align:top}"
           "th{background:#eee}</style></head><body><h2>Comparison matrix: " + html.escape(str(case.get("case_id"))) +
           "</h2><p>Status: " + html.escape(st + ". " + reason) + "</p><table><tr><th>field</th>" +
           "".join("<th>" + html.escape(d) + "</th>" for d in C.docs) + "</tr>" + rows + "</table>" + body +
           "</body></html>")
    (out / "report.html").write_text(doc, encoding="utf-8")
    got = {"html": "report.html"}
    office = shutil.which("soffice") or shutil.which("libreoffice")
    try:
        if office:
            subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", str(out), str(out / "report.html")],
                           capture_output=True, timeout=40)
            if (out / "report.pdf").is_file():
                got["pdf"] = "report.pdf"
        if got.get("pdf") and shutil.which("pdftoppm") and time.time() - t0 < 48:
            subprocess.run(["pdftoppm", "-png", "-r", "60", "-f", "1", "-l", "1", str(out / "report.pdf"),
                            str(out / "report_preview")], capture_output=True, timeout=10)
            pngs = sorted(out.glob("report_preview*.png"))
            if pngs:
                got["png"] = pngs[0].name
    except Exception as e:  # rendering is optional
        got["render_error"] = f"{type(e).__name__}: {e}"[:200]
    if not office:
        got["note"] = "LibreOffice not available: HTML only"
    return got


def claims_present(syn):
    return bool(as_list(syn, "claims", "consistency"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--render", action="store_true", help="also write report.html -> report.pdf + PNG preview")
    a = ap.parse_args()
    work, out = Path(a.work), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    case = jload(Path(a.input) / "case.json", {}) or {}
    C = Corpus(work)
    plan = jload(work / "plan.json", {}) or {}
    syn = jload(work / "synthesis.json", {}) or {}
    issues, log = [], []

    # ---- fields
    fields = []
    for f in as_list(plan, "fields"):
        if isinstance(f, str):
            f = {"field_id": f}
        if isinstance(f, dict) and (f.get("field_id") or f.get("id")):
            f["field_id"] = f.get("field_id") or f.get("id")
            fields.append(f)
    cells_raw = []
    for p in sorted(work.glob("cells_*.json")):
        did_hint = p.stem[len("cells_"):]
        for c in as_list(jload(p, []), "cells"):
            if isinstance(c, dict):
                c.setdefault("doc", did_hint)
                cells_raw.append(c)
    for c in as_list(jload(work / "matrix.json", {}), "cells"):
        if isinstance(c, dict):
            cells_raw.append(c)
    fids = [f["field_id"] for f in fields]
    for c in cells_raw:
        fid = c.get("field") or c.get("field_id")
        if fid and fid not in fids:
            fids.append(fid)
            fields.append({"field_id": fid, "group": "", "definition": "(added from cells; define it in plan.json)"})
    if not fields:
        wof = [str(x).split(":")[0].strip() for x in (C.meta.get("workorder_digest") or {}).get("fields", [])]
        wof = [x for x in wof if x]
        fields = ([{"field_id": f, "group": "", "definition": "(from the work order)"} for f in wof] or
                  [{"field_id": f, "group": g, "definition": d} for f, g, d in CORE_FIELDS])
        fids = [f["field_id"] for f in fields]
    groups_present = {str(f.get("group", "")).lower() for f in fields}
    missing_groups = [g for _, g, _ in CORE_FIELDS if g not in groups_present]
    if missing_groups and not a.draft:
        issues.append({"where": "plan.json", "check": "coverage", "severity": "warn",
                       "problem": "field groups without a field: " + ", ".join(missing_groups)})

    # ---- cells
    cells, seen = [], set()
    for i, c in enumerate(cells_raw):
        did = C.doc_key(str(c.get("doc") or c.get("source_document_id") or ""))
        fid = c.get("field") or c.get("field_id")
        st = str(c.get("status") or "reported").lower().strip()
        st = {"not reported": "not_reported", "nr": "not_reported", "conflict": "conflict_within_doc",
              "failed": "extraction_failed", "na": "not_applicable", "n/a": "not_applicable"}.get(st, st)
        if st not in STATUSES:
            issues.append({"where": f"{did}/{fid}", "check": "status", "problem": f"unknown status {st}"})
            st = "unclear"
        pid = str(c.get("pid") or c.get("paragraph_id") or "")
        quote = str(c.get("quote") or "")
        value = c.get("value")
        value = "" if value is None else str(value)
        cell = {"source_document_id": did, "field_id": fid, "value": value, "unit": str(c.get("unit") or ""),
                "context": str(c.get("context") or c.get("condition") or ""), "status": st,
                "paragraph_id": pid, "page": None, "quote": quote, "note": str(c.get("note") or ""),
                "verified": None}
        where = f"{did}/{fid}"
        if (did, fid) in seen:
            cell["note"] = (cell["note"] + " | second value for the same field").strip(" |")
        seen.add((did, fid))
        if st in ("reported", "conflict_within_doc", "unclear") and (pid or quote):
            ok, pid2, ptxt = check_anchor(C, did, pid, quote, where, issues, log)
            cell["verified"] = ok
            cell["paragraph_id"] = pid2
            u = C.unit(did, pid2)
            if u and u.get("page"):
                cell["page"] = u["page"]
            if ok and value and st == "reported":
                miss = [n for n in nums(value) if n not in nums(ptxt)]
                why = scalar_issue(value, cell['unit'], quote) or scalar_issue(value, cell['unit'], ptxt)
                if why:
                    issues.append({"where":where, "check":"quoted_value","severity":"error","problem":why})
                    cell["verified"] = False
                if miss and not why:
                    issues.append({"where": where, "check": "value", "severity": "error",
                                   "problem": f"number(s) {', '.join(miss)} of the value are not in {pid2}"})
                    cell["verified"] = False
                if re.fullmatch(r"\s*[-−+~≈<>≤≥]?\s*[\d.,]+(\s*[-–±]\s*[\d.,]+)?\s*", value) and not cell["unit"]:
                    issues.append({"where": where, "check": "unit", "severity": "warn",
                                   "problem": "numeric value without unit (write 'dimensionless' if none)"})
                elif cell["unit"] and cell["unit"].lower() not in ("dimensionless", "-", "none", "count", "n"):
                    if unit_norm(cell["unit"]) not in unit_norm(ptxt) and unit_norm(cell["unit"]) not in unit_norm(cell["context"]):
                        cell["note"] = (cell["note"] + " | unit not literally in paragraph (check)").strip(" |")
            if ok and st == "reported" and value and not nums(value):
                words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", value)
                         if w.lower() not in GENERIC_WORDS]
                pn = L.norm(ptxt)
                hit = sum(1 for w in words if w[:6] in pn)
                if words and hit < 0.4 * len(words):
                    issues.append({"where": where, "check": "support", "severity": "error" if hit == 0 else "warn",
                                   "problem": f"most words of the value do not occur in {cell['paragraph_id']}: cite the paragraph "
                                              "that states it (mdc_find.py)"})
                    if hit == 0:
                        cell["verified"] = False
            if ok:
                doc_txt = C.doc_text(did)
                odd = []
                for part in (value, cell["context"]):
                    for i, w in enumerate(re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", part)):
                        strong = bool(re.search(r"\d", w)) or sum(ch.isupper() for ch in w) >= 2
                        prev = part[:part.find(w)].rstrip()
                        proper = w[0].isupper() and i > 0 and not prev.endswith((".", ";", ":"))
                        if (strong or proper) and w.lower() not in doc_txt and w.lower() not in GENERIC_WORDS:
                            odd.append(w)
                if odd:
                    issues.append({"where": where, "check": "invented_term", "severity": "error",
                                   "problem": "term(s) not found anywhere in the document: " + ", ".join(sorted(set(odd))[:6]) +
                                              " (remove them or move your own wording to note as comparer_inference)"})
                    cell["verified"] = False
            if st == "conflict_within_doc" and not c.get("pid2"):
                cell["verified"] = False
                issues.append({"where":where,"check":"conflict_anchor","severity":"error","problem":"Missing locator for the second recorded alternative."})
            if st == "conflict_within_doc" and c.get("pid2"):
                ok2, p2, ptxt2 = check_anchor(C, did, str(c.get("pid2")), str(c.get("quote2") or ""), where + "#2",
                                          issues, log)
                cell["paragraph_id_2"], cell["quote_2"] = p2, c.get("quote2")
                cell["value_2"] = str(c.get("value2") or "")
                cell["secondary_verified"] = bool(ok2 and c.get("quote2") and not scalar_issue(c.get("value2"), cell["unit"], c.get("quote2")) and not scalar_issue(c.get("value2"),cell["unit"],ptxt2))
                cell["verified"] = bool(ok and quote and not scalar_issue(value,cell["unit"],quote) and not scalar_issue(value,cell["unit"],ptxt) and cell["secondary_verified"])
                if not cell["secondary_verified"]:
                    issues.append({"where":where,"check":"conflict_anchor","severity":"error","problem":"The competing value needs its own supporting quote and locator."})
        elif st == "reported":
            issues.append({"where": where, "check": "anchor", "severity": "error",
                           "problem": "reported value without paragraph_id/quote"})
            cell["verified"] = False
        if st == "not_reported" and c.get("searched"):
            try:
                rx = re.compile(str(c["searched"]), re.I)
                hits = [u["id"] for u in C.units.get(did, []) if rx.search(u["text"])]
                cell["absence_check"] = {"pattern": c["searched"], "hits": hits[:8]}
                unexplained = [h for h in hits if h not in cell["note"]]
                if unexplained:
                    issues.append({"where": where, "check": "absence", "severity": "error",
                                   "problem": f"marked not_reported but pattern matches {', '.join(unexplained[:6])}: "
                                              "read them (mdc_find.py --show); extract the value, or keep not_reported "
                                              "and name each pid in note with why it does not answer the field"})
            except re.error:
                pass
        cells.append(cell)
    have = {(c["source_document_id"], c["field_id"]) for c in cells}
    added = 0
    for d in C.docs:
        for f in fids:
            if (d, f) not in have:
                cells.append({"source_document_id": d, "field_id": f, "value": "", "unit": "", "context": "",
                              "status": "not_extracted", "paragraph_id": "", "page": None, "quote": "",
                              "note": "no cell written for this document x field", "verified": None})
                added += 1
    if added and not a.draft:
        issues.append({"where": "matrix", "check": "coverage", "severity": "error",
                       "problem": f"{added} document x field cells missing (added as not_extracted)"})
    order = {d: i for i, d in enumerate(C.docs)}
    forder = {f: i for i, f in enumerate(fids)}
    cells.sort(key=lambda c: (order.get(c["source_document_id"], 99), forder.get(c["field_id"], 99)))

    # ---- comparability and pooling
    comp = as_list(syn, "comparability")
    group_of = {}
    for dim in comp:
        if not isinstance(dim, dict):
            continue
        for gi, g in enumerate(dim.get("groups") or []):
            for d in g if isinstance(g, list) else []:
                group_of.setdefault(dim.get("dimension", "?"), {})[C.doc_key(d)] = gi
        if dim.get("verdict") not in ("comparable", "partially_comparable", "not_comparable", "cannot_determine"):
            issues.append({"where": f"comparability/{dim.get('dimension')}", "check": "comparability",
                           "severity": "warn", "problem": "verdict should be comparable|partially_comparable|"
                                                          "not_comparable|cannot_determine"})
    wd = C.meta.get("workorder_digest") or {}
    dims_req = [str(x).split(":")[0].strip().lower() for x in wd.get("dimensions", [])]
    have_dims = {str(d.get("dimension", "")).lower() for d in comp if isinstance(d, dict)}
    miss_dims = [d for d in dims_req if d and not any(d in h or h in d for h in have_dims)]
    if miss_dims and not a.draft:
        issues.append({"where": "synthesis.comparability", "check": "coverage", "severity": "error",
                       "problem": "work-order dimensions without a comparability entry: " + ", ".join(miss_dims)})
    quant = as_list(syn, "quantitative", "quantitative_synthesis")
    indexed_cells={(c["source_document_id"],c["field_id"]):c for c in cells}
    for qi, q in enumerate(quant):
        if not isinstance(q, dict):
            continue
        vals = q.get("values") or {}
        ds = [C.doc_key(d) for d in (vals.keys() if isinstance(vals, dict) else q.get("docs", []))]
        # Keep rejected transcriptions out of a headline numerical comparison.
        # Independent arm-specific evidence may establish a different value.
        unsafe=[]
        if isinstance(vals,dict):
            for source_name,raw in vals.items():
                did=C.doc_key(source_name)
                target=indexed_cells.get((did,q.get("field")))
                if not target or target.get("verified") is not False or target.get("status")!="reported":continue
                if str(target.get("value","")).strip() and str(raw).strip() in (
                        target["value"],f"{target['value']} {target['unit']}".strip()):
                    unsafe.append(did)
        if unsafe:
            q["evidence_status"]="needs_source_review"
            q["review_documents"]=unsafe
            issues.append({"where":f"quantitative[{qi}]","check":"source_scope","severity":"error",
                           "problem":f"Unverified matrix operand(s) from {', '.join(unsafe)}. Repair the cited observation before treating this as a numerical conclusion."})
        for dim, gm in group_of.items():
            gs = {gm.get(d) for d in ds if d in gm}
            if len(gs) > 1:
                issues.append({"where": f"quantitative[{qi}]", "check": "pooling", "severity": "error",
                               "problem": f"combines documents from different '{dim}' groups ({', '.join(ds)})"})
                q["pooling_violation"] = dim
        units = set()
        for v in (vals.values() if isinstance(vals, dict) else []):
            m = re.match(r"^\s*[-−+~≈<>≤≥]?\s*[\d.,]+(?:\s*[-–±]\s*[\d.,]+)?\s*(.*)$", str(v))
            if m and m.group(1).strip():
                units.add(unit_norm(m.group(1)))
        if len(units) > 1:
            issues.append({"where": f"quantitative[{qi}]", "check": "pooling", "severity": "error",
                           "problem": f"mixed units {sorted(units)}; convert explicitly or split"})

    subsets = as_list(syn, "comparable_subsets")
    if not a.draft and not quant and (subsets or claims_present(syn)):
        issues.append({"where": "synthesis.quantitative", "check": "coverage", "severity": "error",
                       "problem": "quantitative is empty: add one entry per comparable subset (values with units, the "
                                  "difference) and within-document effects (scope within_document, e.g. treated vs "
                                  "control in one paper); or state in status_reason why no number can be compared"})

    if not a.draft and len(C.docs) > 1:
        if not subsets:
            issues.append({"where": "synthesis.comparable_subsets", "check": "coverage", "severity": "warn",
                           "problem": "no subset: name the closest partially matched set of documents (which conditions "
                                      "match, which do not, with pids) so a reader sees what can be compared"})
        if not any(isinstance(q, dict) and re.search(r"(derived|recomput|inference)", json.dumps(q), re.I) for q in quant):
            issues.append({"where": "synthesis.quantitative", "check": "recompute", "severity": "warn",
                           "problem": "no recomputation: re-derive at least one reported quantity from its inputs "
                                      "(gain, ratio, rate from percent, retention from loss) and record agreement/tension"})

    # ---- claims
    claims = as_list(syn, "claims", "consistency")
    for ci, cl in enumerate(claims):
        if not isinstance(cl, dict):
            continue
        rel = str(cl.get("relation", "")).lower()
        if rel not in RELATIONS:
            issues.append({"where": f"claims[{ci}]", "check": "claims", "severity": "warn",
                           "problem": f"relation '{rel}' not in {sorted(RELATIONS)}"})
        att = cl.get("attribution") or []
        att = [att] if isinstance(att, str) else att
        if rel == "conflicting" and len([x for x in att if x not in ("none", "unexplained")]) >= 3:
            issues.append({"where": f"claims[{ci}]", "check": "claims", "severity": "warn",
                           "problem": "a 'conflict' explained by >= 3 simultaneous differences is usually not a conflict: "
                                      "use not_comparable or partially_consistent (boundary condition) and keep the "
                                      "summary consistent with it"})
        if cl.get("origin") not in ("author", "comparer_inference", None):
            cl["origin"] = str(cl.get("origin"))
        if rel in ("conflicting", "partially_consistent", "not_comparable") and not att:
            issues.append({"where": f"claims[{ci}]", "check": "claims", "severity": "error",
                           "problem": "a conflict/partial agreement needs an attribution (sample, method, condition, metric...)"})
        evs = cl.get("evidence") or []
        vdocs = set()
        for ei, ev in enumerate(evs):
            if not isinstance(ev, dict):
                continue
            did = C.doc_key(str(ev.get("doc") or ev.get("source_document_id") or ""))
            ok, pid2, _ = check_anchor(C, did, str(ev.get("pid") or ev.get("paragraph_id") or ""),
                                       str(ev.get("quote") or ""), f"claims[{ci}].evidence[{ei}]", issues, log)
            ev["doc"], ev["pid"], ev["verified"] = did, pid2, ok
            if ok:
                vdocs.add(did)
        cl["verified_documents"] = sorted(vdocs)
        if len(vdocs) < 2 and rel not in ("insufficient_evidence",):
            issues.append({"where": f"claims[{ci}]", "check": "claims", "severity": "warn",
                           "problem": f"only {len(vdocs)} document(s) with a verified anchor; a cross-document claim needs >= 2"})

    # ---- exceptions from prepare flags
    exc = as_list(syn, "exceptions")
    for xi, e in enumerate(exc):
        if not isinstance(e, dict):
            continue
        own = C.doc_key(str(e.get("doc", "")))
        txt = f"{e.get('detail', '')} {e.get('action', '')}"
        named = {d for d in C.docs if re.search(r"(?<![A-Za-z0-9])" + re.escape(d) + r"(?![A-Za-z0-9])", txt)}
        if named and own not in named:
            issues.append({"where": f"exceptions[{xi}]", "check": "exception_doc", "severity": "warn",
                           "problem": f"exception filed under {own} but its text names {', '.join(sorted(named))}; "
                                      f"file it under the document it concerns"})
    exc_docs = {C.doc_key(str(e.get("doc", ""))) for e in exc if isinstance(e, dict)}
    for d in C.meta.get("docs", []):
        flags = []
        if d.get("flag_offtopic"):
            flags.append("possibly off-topic (few topic terms)")
        if d.get("flag_overlap_with"):
            flags.append("text overlaps " + ", ".join(d["flag_overlap_with"]) + " (versions of one study?)")
        if d.get("parse_status") in ("extraction_failed", "missing", "very_short"):
            flags.append("parse status " + d["parse_status"])
        if flags and d["doc_id"] not in exc_docs:
            exc.append({"doc": d["doc_id"], "kind": "auto_flag", "detail": "; ".join(flags),
                        "action": "flagged by mdc_prepare; not yet assessed by the comparer"})
            if not a.draft:
                issues.append({"where": d["doc_id"], "check": "exceptions", "severity": "warn",
                               "problem": "prepare flag not addressed in synthesis.exceptions: " + "; ".join(flags)})

    # ---- status
    n_rep = sum(1 for c in cells if c["status"] == "reported")
    n_ver = sum(1 for c in cells if c["status"] == "reported" and c["verified"])
    n_nr = sum(1 for c in cells if c["status"] == "not_reported")
    n_ne = sum(1 for c in cells if c["status"] == "not_extracted")
    errors = [i for i in issues if i.get("severity") == "error"]
    st = syn.get("status") or ("partial" if a.draft else "complete")
    if a.draft:
        st, reason = "partial", "draft written by mdc_prepare before reading: matrix empty, nothing compared yet"
    else:
        reason = syn.get("status_reason") or ""
        if errors and st == "complete":
            st = "partial"
            reason = (reason + f" | {len(errors)} verification error(s) remain (see verification)").strip(" |")
    verification = {"checked_at": time.strftime("%Y-%m-%d %H:%M:%S"), "cells_total": len(cells),
                    "cells_reported": n_rep, "cells_reported_verified": n_ver, "cells_not_reported": n_nr,
                    "cells_not_extracted": n_ne,
                    "cells_by_status": {k2: sum(1 for c in cells if c["status"] == k2) for k2 in sorted({c["status"] for c in cells})},
                    "errors": len(errors),
                    "warnings": len(issues) - len(errors), "issues": issues[:80], "repairs": log[:40],
                    "method": "verbatim quote match (NFKC, whitespace, quotes and dashes normalised) against the cited "
                              "paragraph; numbers of each value looked up in that paragraph; pooling checked against "
                              "comparability groups; script mdc_finalize.py"}

    # ---- condition alignment (deterministic, from the cells)
    align = {}
    if not a.draft:
        try:
            import subprocess
            subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "mdc_align.py"), "--work", str(work),
                            "--out", str(out)], capture_output=True, timeout=30)
            align = jload(work / "alignment.json", {}) or {}
        except Exception as e:
            log.append(f"alignment not computed: {type(e).__name__}")

    # ---- render
    docs_meta = {d["doc_id"]: d for d in C.meta.get("docs", [])}
    with open(out / "comparison_matrix.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["source_document_id", "field_id", "value", "unit", "context", "status", "paragraph_id", "page",
                    "quote", "verified", "note"])
        for c in cells:
            w.writerow([c["source_document_id"], c["field_id"], c["value"], c["unit"], c["context"], c["status"],
                        c["paragraph_id"], c["page"] or "", c["quote"], c["verified"], c["note"]])

    def cellstr(c):
        if c["status"] == "reported":
            toks = [t for t in re.split(r"[;,\s]+", c["unit"]) if t]
            u = c["unit"] if (re.fullmatch(r"\s*[-−+~≈<>≤≥]?\s*[\d.,]+(\s*[-–±]\s*[\d.,]+)?\s*", c["value"])
                              and not any(t in c["value"] for t in toks)) else ""
            v = f"{c['value']} {u}".strip()
            if c["context"]:
                v += f" ({c['context']})"
            return f"{v} [{c['paragraph_id']}]" + ("" if c["verified"] else " UNVERIFIED")
        if c["status"] == "conflict_within_doc":
            p2 = c.get("paragraph_id_2")
            v2 = c.get("value_2") or ""
            return (f"CONFLICT: {c['value']} {c['unit']}".rstrip() + f" [{c['paragraph_id']}]" +
                    (f" vs {v2} {c['unit']}".rstrip() if v2 else "") +
                    (f" [{p2}]" if p2 and (p2 != c["paragraph_id"] or v2) else "") + (f" - {c['note']}" if c["note"] else ""))
        return c["status"].upper() + (f": {c['value']}" if c["value"] else "")

    by = {(c["source_document_id"], c["field_id"]): c for c in cells}
    md = ["# Comparison matrix", "", "Rows = common fields, columns = documents. Each cell: value unit (context) "
          "[paragraph_id]. Long form with quotes: comparison_matrix.csv.", "",
          "| field | " + " | ".join(C.docs) + " |", "|---|" + "---|" * len(C.docs)]
    for f in fids:
        md.append(f"| {f} | " + " | ".join(cellstr(by[(d, f)]).replace("|", "/").replace("\n", " ")
                                          for d in C.docs if (d, f) in by) + " |")
    (out / "comparison_matrix.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    rep = [f"# Multi-document comparison report: {case.get('case_id', '')}", "",
           f"Status: **{st}**. {reason}", ""]
    q = syn.get("question") or plan.get("question")
    if q:
        rep += [f"Question: {q}", ""]
    if syn.get("summary"):
        rep += ["## Summary", "", str(syn["summary"]), ""]
    rep += ["## Documents", "", "| doc | title | files | parse | anchors |", "|---|---|---|---|---|"]
    for d in C.meta.get("docs", []):
        rep.append(f"| {d['doc_id']} | {(d.get('title') or '')[:80]} | {', '.join(d.get('files') or [])} | "
                   f"{d.get('parse_status')} | {d.get('anchor_scheme')} |")
    rep += ["", "## Field dictionary", ""]
    for f in fields:
        rep.append(f"- `{f['field_id']}` ({f.get('group', '')}): {f.get('definition', '')}"
                   + (f" Rule: {f['rule']}" if f.get("rule") else ""))
    def tcell(x):
        if isinstance(x, (list, tuple)):
            return "; ".join(tcell(i) for i in x)
        if isinstance(x, dict):
            return "; ".join(f"{k2}: {tcell(v2)}" for k2, v2 in x.items())
        return str(x if x is not None else "").replace("|", "/").replace("\n", " ")
    rep += ["", "## Comparability", "", "| dimension | verdict | groups | values | reason |", "|---|---|---|---|---|"]
    for dim in comp:
        if isinstance(dim, dict):
            rep.append(f"| {tcell(dim.get('dimension'))} | {tcell(dim.get('verdict'))} | "
                       f"{' / '.join('+'.join(g) for g in dim.get('groups') or [] if isinstance(g, list))} | "
                       f"{tcell(dim.get('values', {}))} | {tcell(dim.get('reason', ''))} |")
    if as_list(syn, "comparable_subsets"):
        rep += ["", "Comparable subsets:", "", "| subset | documents | basis |", "|---|---|---|"]
        for s_ in as_list(syn, "comparable_subsets"):
            if isinstance(s_, dict):
                rep.append(f"| {tcell(s_.get('subset_id'))} | {tcell(s_.get('docs'))} | {tcell(s_.get('basis'))} |")
    if align:
        rep += ["", "## Condition alignment (computed from the cells; details in alignment.md)", ""]
        for pr in align.get("pairs", [])[:10]:
            rep.append(f"- {' + '.join(pr['docs'])}: equal on {', '.join(pr['equal']) or 'none'}; different on "
                       f"{', '.join(pr['different']) or 'none'}" + (f"; not reported by one side: "
                                                                     f"{', '.join(pr['one_side_missing'])}" if pr['one_side_missing'] else "") + (f"; unresolved evidence: {', '.join(pr['indeterminate'])}" if pr.get("indeterminate") else ""))
    rep += ["", "## Quantitative comparison (within comparable subsets or within one document)", "",
            "| scope / subset | field | values | statement | caveats |", "|---|---|---|---|---|"]
    for qq in quant:
        if isinstance(qq, dict):
            rep.append(f"| {tcell(qq.get('subset_id') or qq.get('scope'))} | {tcell(qq.get('field'))} | "
                       f"{tcell(qq.get('values'))} | {tcell(qq.get('statement'))} | {tcell(qq.get('caveats'))} |")
    rep += ["", "## Consistency and conflicts (evidence cards)", ""]
    for i, cl in enumerate(claims, 1):
        if not isinstance(cl, dict):
            continue
        rep.append(f"### Card {i}: {cl.get('claim', '')}")
        rep.append(f"Relation: **{cl.get('relation')}**; attribution: {cl.get('attribution')}; strength: "
                   f"{cl.get('strength', '')}")
        if cl.get("explanation"):
            rep.append(f"Explanation: {cl['explanation']}")
        for ev in cl.get("evidence") or []:
            if isinstance(ev, dict):
                rep.append(f"- {ev.get('doc')} [{ev.get('pid')}] \"{ev.get('quote', '')}\""
                           + ("" if ev.get("verified") else " (UNVERIFIED)"))
        rep.append("")
    rep += ["## Not reported / cannot determine", ""]
    for c in cells:
        if c["status"] in ("not_reported", "unclear", "extraction_failed", "not_extracted", "conflict_within_doc"):
            rep.append(f"- {c['source_document_id']} / {c['field_id']}: {c['status']} {c['note']}".rstrip())
    rep += ["", "## Exceptions", ""]
    for e in exc:
        if isinstance(e, dict):
            rep.append(f"- {tcell(e.get('doc'))} - {tcell(e.get('kind'))}: {tcell(e.get('detail'))} "
                       f"Action: {tcell(e.get('action'))}")
    rep += ["", "## Verification", "", f"{n_ver}/{n_rep} reported cells verified verbatim; {len(errors)} errors, "
            f"{len(issues) - len(errors)} warnings (verification.json)."]
    for h in as_list(syn, "human_review"):
        rep.append(f"- review: {h}")
    (out / "report.md").write_text("\n".join(rep) + "\n", encoding="utf-8")
    (out / "field_dictionary.json").write_text(json.dumps(fields, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "verification.json").write_text(json.dumps(verification, ensure_ascii=False, indent=1), encoding="utf-8")

    evidence = []
    for c in cells:
        if c["status"] in ("reported", "conflict_within_doc") and c["paragraph_id"]:
            evidence.append({"source_document_id": c["source_document_id"], "field_id": c["field_id"],
                             "paragraph_id": c["paragraph_id"], "page": c["page"], "quote": c["quote"],
                             "verified": c["verified"]})
    not_rep = [{"source_document_id": c["source_document_id"], "field_id": c["field_id"], "status": c["status"],
                "note": c["note"], **({"absence_check": c["absence_check"]} if c.get("absence_check") else {})}
               for c in cells if c["status"] != "reported"]
    run_status = {"state": st, "reason": reason, "documents": len(C.docs),
                  "human_takeover": as_list(syn, "human_review") + [f"{i['where']}: {i['problem']}" for i in errors][:15],
                  "files": ["result.json", "comparison_matrix.csv", "comparison_matrix.md", "report.md",
                            "report.html", "alignment.md", "evidence_review.json", "comparison_full.json", "field_dictionary.json", "verification.json"]}
    package = {
        "question": q, "summary": syn.get("summary"),
        "documents": [{k: d.get(k) for k in ("doc_id", "title", "files", "parse_status", "anchor_scheme", "paragraphs",
                                             "pages")} for d in C.meta.get("docs", [])],
        "field_dictionary": fields, "comparison_matrix": cells, "comparability": comp,
        "comparable_subsets": as_list(syn, "comparable_subsets"), "quantitative_synthesis": quant,
        "consistency_claims": claims,
        "condition_alignment": {"pairs": align.get("pairs", []), "groups": {f: v.get("groups") for f, v in
                                (align.get("table") or {}).items()}, "method": align.get("method"),
                                "file": "alignment.md"} if align else None}
    contract = case.get("output_contract") or {}
    custom = syn.get("contract") if isinstance(syn.get("contract"), dict) else {}

    def ev_str(ev):
        return f"{ev.get('doc')} {ev.get('pid')}: \"{clip(ev.get('quote', ''), 300)}\"" + ("" if ev.get("verified") else " (UNVERIFIED)")

    wide = {f: {d: cellstr(by[(d, f)]) for d in C.docs if (d, f) in by} for f in fids}
    compact_claims = [{"claim": cl.get("claim"), "relation": cl.get("relation"), "attribution": cl.get("attribution"),
                       "origin": cl.get("origin"), "explanation": cl.get("explanation"),
                       "evidence": [ev_str(ev) for ev in cl.get("evidence") or [] if isinstance(ev, dict)]}
                      for cl in claims if isinstance(cl, dict)]
    compact_comp = {str(d.get("dimension")): f"{d.get('verdict')}: groups {d.get('groups')}; {d.get('reason', '')}".strip()
                    for d in comp if isinstance(d, dict)}
    pairs = [f"{' + '.join(p['docs'])}: equal {', '.join(p['equal']) or '-'}; differ {', '.join(p['different']) or '-'}"
             + (f"; one side not reported {', '.join(p['one_side_missing'])}" if p["one_side_missing"] else "")
             + (f"; unresolved {', '.join(p['indeterminate'])}" if p.get("indeterminate") else "")
             for p in (align.get("pairs") or [])[:6]] if align else []
    main = {"answer": syn.get("answer") or syn.get("summary"),
            "question": q,
            "documents": {d["doc_id"]: f"{(d.get('title') or '')[:90]} ({d.get('parse_status')}, anchors "
                          f"{d.get('anchor_scheme')})" for d in C.meta.get("docs", [])},
            "comparison_matrix": wide,
            "field_dictionary": {f["field_id"]: f"[{f.get('group', '')}] {f.get('definition', '')}" +
                                 (f" Rule: {f['rule']}" if f.get("rule") else "") for f in fields},
            "comparability": compact_comp,
            "condition_alignment": pairs,
            "comparable_subsets": as_list(syn, "comparable_subsets"),
            "quantitative_synthesis": quant,
            "consistency_and_conflicts": compact_claims,
            "files": "comparison_matrix.csv (long form: value, unit, context, status, paragraph_id, page, verbatim quote, "
                     "verified) | comparison_matrix.md | report.md/.html/.pdf | alignment.md | comparison_full.json"}
    evidence_c = [f"{e['source_document_id']} / {e['field_id']} -> {e['paragraph_id']}"
                  + (f" (p.{e['page']})" if e.get("page") else "") + f": \"{clip(e['quote'], 300)}\""
                  + ("" if e["verified"] else " UNVERIFIED") for e in evidence]
    unc = {"not_reported_or_unclear": [f"{x['source_document_id']} / {x['field_id']}: {x['status']}"
                                       + (f" ({clip(x['note'], 300)})" if x.get("note") else "") for x in not_rep],
           "exceptions": [f"{e.get('doc')}: {e.get('kind')} - {clip(e.get('detail', ''), 400)} -> {clip(e.get('action', ''), 300)}"
                          for e in exc if isinstance(e, dict)],
           "conflicts": [c["claim"] for c in compact_claims if c.get("relation") == "conflicting"] +
                        [f"{c['source_document_id']} / {c['field_id']}: within-document conflict {c['paragraph_id']} vs "
                         f"{c.get('paragraph_id_2') or '?'} ({clip(c['note'], 300)})" for c in cells
                         if c["status"] == "conflict_within_doc"],
           "human_review": as_list(syn, "human_review")}
    status_c = {"state": st, "reason": reason,
                "verification": f"{n_ver}/{n_rep} reported cells verified verbatim against the cited paragraph; "
                                f"{len(errors)} errors, {len(issues) - len(errors)} warnings (verification.json)",
                "human_takeover": run_status["human_takeover"]}
    result = {"case_id": case.get("case_id")}
    mat_keys = [k for k in contract if re.search(r"(matrix|table|矩阵|表)", k.lower())]
    syn_keys = [k for k in contract if k not in mat_keys and
                re.search(r"(compar|conflict|consisten|synthes|integrat|claim|一致|冲突|整合|可比)", k.lower())]
    part_mat = {x: main[x] for x in ("documents", "comparison_matrix", "field_dictionary", "files")}
    part_syn = {x: main[x] for x in ("answer", "question", "comparability", "condition_alignment", "comparable_subsets",
                                     "quantitative_synthesis", "consistency_and_conflicts")}
    for k in contract:
        if k == "case_id":
            continue
        kl = k.lower()
        if k in mat_keys and syn_keys:
            val = {"answer": main["answer"], **part_mat}
        elif k in syn_keys and mat_keys:
            val = part_syn
        elif k in mat_keys or k in syn_keys:
            val = main
        elif re.search(r"(status|state|状态)", kl):
            val = status_c
        elif re.search(r"(evidence|source|location|provenance|anchor|citation|证据|来源|定位)", kl):
            val = {"cell_evidence": evidence_c, "claim_evidence": [{"claim": c["claim"], "evidence": c["evidence"]}
                                                                   for c in compact_claims]}
            # boundaries go here unless ANOTHER contract key is dedicated to them (this key may itself be
            # "evidence_and_boundaries")
            if not any(re.search(r"(uncertain|boundar|limit|not_report|unreport|边界|不确定|未报告)", x.lower())
                       for x in contract if x != k):
                val["boundaries"] = unc
        elif re.search(r"(uncertain|boundar|limit|not_report|unreport|conflict|risk|边界|不确定|未报告|冲突)", kl):
            val = unc
        elif re.search(r"(log|change|record|trace|history|记录)", kl):
            val = {"repairs": log, "verification": status_c["verification"]}
        elif k in package and package[k] and k not in ("comparison_matrix",):
            val = package[k]
        else:
            val = main
        if k in custom:
            val = {"note": custom[k], **(val if isinstance(val, dict) else {"content": val})}
        result[k] = val
    if not any(v is main or (isinstance(v, dict) and "answer" in v) for v in result.values()):
        result["comparison_result"] = main
    for k, v in (("status", st), ("status_reason", reason)):
        if k not in contract:
            result[k] = v
    result["method"] = ("multi-doc-compare: paragraph-anchored corpus -> one field dictionary -> per-document cells "
                        "with verbatim quotes -> condition alignment -> comparability gating -> attributed claims -> "
                        "deterministic verification (quotes, numbers, units, terms, pooling)")
    full = dict(package)
    full.update({"evidence": evidence, "not_reported_or_unclear": not_rep, "exceptions": exc,
                 "verification": verification, "run_status": run_status})
    (out / "comparison_full.json").write_text(json.dumps(full, ensure_ascii=False, indent=1), encoding="utf-8")
    if a.render:
        result["previews"] = render(out, case, st, reason, C, fids, by, cellstr, rep)
    (out / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if not a.quiet:
        print(f"status={st} | cells {len(cells)} (reported {n_rep}, verified {n_ver}, not_reported {n_nr}, "
              f"not_extracted {n_ne}) | claims {len(claims)} | errors {len(errors)} | warnings {len(issues) - len(errors)}")
        for i in issues[:25]:
            print(f"- [{i.get('severity', 'warn')}] {i['where']} {i['check']}: {i['problem']}"[:300])
        if len(issues) > 25:
            print(f"... {len(issues) - 25} more in /app/output/verification.json")
        for r in log[:8]:
            print("repair:", r[:200])


if __name__ == "__main__":
    main()
