#!/usr/bin/env python3
"""ga_trace.py - locate every on-figure number, entity label and quote of a spec in the extracted source text.

Usage (standalone): python3 ga_trace.py --spec /app/work/ga_spec.json [--sources /app/work/sources]
ga_build.py calls trace_spec() on every build. Sources are the .txt files written by extract_sources.py
(page markers '=== page N ===').
Statuses: verbatim (quote found), found (number / all label words on one line), partial, derived (declared
computation whose operands were found), not_found.
"""
import argparse
import json
import os
import re

NUM_RE = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?:\.\d+)?(?![\w])")
STOP = set("the and for with from into that this are was were has have its their than then via per of in on at to by "
           "an a or as is be not using use used under over after before between within without".split())


def norm(s):
    s = str(s).replace("−", "-").replace("–", "-").replace(" ", " ").replace(" ", " ")
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    return s


def load_sources(src_dir):
    lines = []  # (file, page, lineno, text)
    if not src_dir or not os.path.isdir(src_dir):
        return lines
    def prio(fn):
        f = fn.lower()
        return (0 if re.search(r"\.(pdf|docx|pptx|html?|md|txt)\.txt$", f) else 1 if re.search(r"\.(csv|tsv|xlsx?)\.txt$", f) else 2, f)
    for fn in sorted(os.listdir(src_dir), key=prio):
        if fn.lower().startswith("case.json"):
            continue
        p = os.path.join(src_dir, fn)
        if not os.path.isfile(p) or not fn.endswith(".txt"):
            continue
        page = 1
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for i, ln in enumerate(f, 1):
                    m = re.match(r"=== page (\d+) ===", ln)
                    if m:
                        page = int(m.group(1))
                        continue
                    lines.append((fn, page, i, norm(ln.rstrip("\n"))))
        except Exception:
            continue
    return lines


def loc(t):
    return "%s p%d L%d" % (t[0].replace(".txt", ""), t[1], t[2])


def find_number(tok, lines):
    tok = norm(tok).lstrip("+")
    variants = {tok}
    if "." in tok:
        variants.add(tok.rstrip("0").rstrip(".") if tok.rstrip("0").rstrip(".") else tok)
        variants.add(tok + "0")
    pats = [re.compile(r"(?<![\d.])" + re.escape(v) + r"(?!\d)") for v in variants if v]
    for t in lines:
        for p in pats:
            if p.search(t[3]):
                return t
    if tok.startswith("-"):  # "-45%" on the figure for "dropped by 45%" in the text
        return find_number(tok[1:], lines)
    return None


def words(s):
    return [w for w in re.findall(r"[a-z0-9⺀-鿿][a-z0-9\-⺀-鿿]*", norm(s).lower()) if len(w) >= 3 and w not in STOP] or \
        [w for w in re.findall(r"[a-z0-9]+", norm(s).lower())]


def find_label(label, lines):
    ws = words(label)
    if not ws:
        return "found", None
    best, bt = 0.0, None
    low = [(t, t[3].lower()) for t in lines]
    for i, (t, l) in enumerate(low):
        ctx = l + " " + (low[i + 1][1] if i + 1 < len(low) else "")
        hit = sum(1 for w in ws if w in ctx) / len(ws)
        if hit > best:
            best, bt = hit, t
            if hit == 1.0:
                break
    if best == 1.0:
        return "found", bt
    if best >= 0.5:
        return "partial", bt
    return "not_found", None


def find_quote(q, lines):
    qn = re.sub(r"\s+", " ", norm(q)).strip().lower()
    if not qn:
        return None
    # join lines (quotes may wrap); search a sliding window of 4 lines
    for i in range(len(lines)):
        win = " ".join(lines[j][3] for j in range(i, min(i + 4, len(lines))) if lines[j][0] == lines[i][0])
        win = re.sub(r"\s+", " ", win.replace("-\n", "")).lower()
        if qn in win:
            return lines[i]
    return None


def visible_texts(spec):
    """(element path, text, source, quote) for every text that appears on the figure."""
    out = []
    for k in ("title", "subtitle", "footer"):
        if spec.get(k):
            out.append((k, spec[k], spec.get(k + "_source"), None))
    for pi, p in enumerate(spec.get("panels") or []):
        P = "panels[%d]" % pi
        for k in ("heading", "text"):
            if p.get(k):
                out.append(("%s.%s" % (P, k), p[k], p.get(k + "_source") or p.get("source"), p.get(k + "_quote") or (p.get("quote") if k == "text" else None)))
        for bi, b in enumerate(p.get("bullets") or []):
            b = b if isinstance(b, dict) else {"text": b}
            out.append(("%s.bullets[%d]" % (P, bi), b.get("text", ""), b.get("source"), b.get("quote")))
        for ei, e in enumerate(p.get("entities") or []):
            out.append(("%s.entities[%d]" % (P, ei), e.get("label", ""), e.get("source"), e.get("quote")))
            if e.get("note"):
                out.append(("%s.entities[%d].note" % (P, ei), e["note"], e.get("source"), None))
        for hi, h in enumerate(p.get("highlights") or []):
            if isinstance(h, dict) and h.get("value") not in (None, ""):
                out.append(("%s.highlights[%d]" % (P, hi), "%s %s" % (h.get("value"), h.get("label", "")), h.get("source"), h.get("quote")))
        for ri, r in enumerate(p.get("relations") or []):
            if r.get("label"):
                out.append(("%s.relations[%d]" % (P, ri), r["label"], r.get("source"), r.get("quote")))
        ch = p.get("chart")
        if ch:
            for k in ("title", "note", "axis_label", "unit"):
                if ch.get(k):
                    out.append(("%s.chart.%s" % (P, k), ch[k], ch.get("source"), None))
            for si, s in enumerate(ch.get("series") or []):
                out.append(("%s.chart.series[%d].label" % (P, si), s.get("label", ""), s.get("source"), None))
    for li, n in enumerate(spec.get("legend_notes") or []):
        out.append(("legend_notes[%d]" % li, n if isinstance(n, str) else n.get("text", ""), None, None))
    return out


def trace_spec(spec, src_dir):
    lines = load_sources(src_dir)
    res = {"source_lines": len(lines), "numbers": [], "entities": [], "quotes": [], "series": []}
    if not lines:
        res["note"] = "no extracted source text in %s; run extract_sources.py first" % src_dir
    seen = set()
    for path, txt, src, quote in visible_texts(spec):
        if path in ("footer",):
            continue
        for tok in NUM_RE.findall(norm(txt)):
            if (tok, path) in seen:
                continue
            seen.add((tok, path))
            t = find_number(tok, lines)
            res["numbers"].append({"text": tok, "element": path, "status": "found" if t else "not_found",
                                   "locator": loc(t) if t else None, "snippet": t[3][:160] if t else None})
        if quote:
            t = find_quote(quote, lines)
            res["quotes"].append({"element": path, "quote": quote[:200], "status": "verbatim" if t else "not_found",
                                  "locator": loc(t) if t else None})
    for pi, p in enumerate(spec.get("panels") or []):
        for hi, h in enumerate(p.get("highlights") or []):  # a computed highlight is checked through its operands
            if isinstance(h, dict) and h.get("derived_from"):
                ops = NUM_RE.findall(norm(str(h["derived_from"])))
                found = [o for o in ops if find_number(o, lines)]
                st = "derived" if ops and len(found) == len(ops) else "derived_unverified"
                path = "panels[%d].highlights[%d]" % (pi, hi)
                res.setdefault("derived", []).append({"element": path, "value": h.get("value"), "status": st,
                                                      "derivation": h["derived_from"], "operands_found": found})
                vals = set(NUM_RE.findall(norm(str(h.get("value", "")))))
                for n in res["numbers"]:
                    if n["element"] == path and n["text"] in vals and n["status"] == "not_found":
                        n["status"] = st
        for ei, e in enumerate(p.get("entities") or []):
            st, t = find_label(e.get("label", ""), lines)
            if st != "found" and e.get("aliases"):
                for al in e["aliases"]:
                    st2, t2 = find_label(al, lines)
                    if st2 == "found":
                        st, t = "found (alias '%s')" % al, t2
                        break
            res["entities"].append({"id": e.get("id"), "text": e.get("label"), "status": st if st != "found" or t else "found",
                                    "locator": loc(t) if t else None, "snippet": t[3][:160] if t else None,
                                    "declared_source": e.get("source")})
        ch = p.get("chart") or {}
        for si, s in enumerate(ch.get("series") or []):
            if isinstance(s.get("values"), list):
                cats = ch.get("categories") or []
                srcs = s.get("sources") if isinstance(s.get("sources"), list) else []
                for vi, v in enumerate(s["values"]):
                    if v in (None, "", "NA", "na", "n/a"):
                        continue
                    vt = str(v)
                    t = find_number(vt, lines)
                    lab = "%s / %s" % (s.get("label"), cats[vi] if vi < len(cats) else vi + 1)
                    res["series"].append({"label": lab, "value": v, "value_text": vt, "status": "found" if t else "not_found",
                                          "locator": loc(t) if t else None, "snippet": t[3][:160] if t else None,
                                          "declared_source": srcs[vi] if vi < len(srcs) else s.get("source")})
                    res["numbers"].append({"text": vt, "element": "panels[%d].chart.series[%d].values[%d]" % (pi, si, vi),
                                           "status": "found" if t else "not_found", "locator": loc(t) if t else None,
                                           "snippet": t[3][:160] if t else None})
                continue
            vt = s.get("value_text") or str(s.get("value"))
            if s.get("derived_from"):
                ops = NUM_RE.findall(norm(str(s["derived_from"])))
                found = [o for o in ops if find_number(o, lines)]
                st = "derived" if ops and len(found) == len(ops) else "derived_unverified"
                res["series"].append({"label": s.get("label"), "value": s.get("value"), "status": st,
                                      "derivation": s["derived_from"], "operands_found": found})
                for n in res["numbers"]:  # a derived value is not expected verbatim
                    if n["element"] == "panels[%d].chart" % pi and n["text"] == vt:
                        n["status"] = st
                continue
            t = find_number(vt.split()[0] if vt.split() else vt, lines)
            res["series"].append({"label": s.get("label"), "value": s.get("value"), "value_text": vt,
                                  "status": "found" if t else "not_found", "locator": loc(t) if t else None,
                                  "snippet": t[3][:160] if t else None, "declared_source": s.get("source")})
            res["numbers"].append({"text": vt, "element": "panels[%d].chart.series[%d].value" % (pi, si),
                                   "status": "found" if t else "not_found", "locator": loc(t) if t else None,
                                   "snippet": t[3][:160] if t else None})
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--sources", default="/app/work/sources")
    a = ap.parse_args()
    r = trace_spec(json.load(open(a.spec, encoding="utf-8")), a.sources)
    bad = [x for x in r["numbers"] + r["entities"] + r["quotes"] if x["status"] in ("not_found", "partial", "derived_unverified")]
    print("source lines %d; numbers %d, entities %d, quotes %d; problems %d" % (
        r["source_lines"], len(r["numbers"]), len(r["entities"]), len(r["quotes"]), len(bad)))
    for x in bad[:30]:
        print("  %s %s: %s" % (x["status"], x.get("element") or x.get("id"), x.get("text") or x.get("quote")))
