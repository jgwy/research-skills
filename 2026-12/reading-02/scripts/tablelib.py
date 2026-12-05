#!/usr/bin/env python3
"""tablelib: material discovery and verbatim table parsing for figure/table reading cases.

- find_items(obj): every paragraph-like record in an arbitrary material JSON (id + text), schema-agnostic
- parse_table(text or record): header/rows/footnotes from pipe, TSV, HTML, multi-space or structured tables;
  cells are kept VERBATIM; numbers, +/- errors, comparison signs and significance marks are parsed alongside
- column_unit(header): unit from '(MPa)', '[%]', ', MPa', '/ keV', 'in mm'; None means NOT STATED (never 'dimensionless')
- percent_crosscheck(...): which table cell pairs reproduce a percentage stated in the text
Standard library only.
"""
import html, json, re

ID_KEYS = ("paragraph_id", "para_id", "pid", "id", "block_id", "source_id")
TEXT_KEYS = ("text", "content", "body", "raw", "markdown", "html", "value")
NUM = r"[-−–]?\d+(?:[.,]\d+)*(?:\s*[x×]\s*10\s*\^?\s*[-−]?\d+|[eE][-+]?\d+)?"
CELL_RE = re.compile(rf"^\s*(?P<cmp>[<>≤≥~≈])?\s*(?P<val>{NUM})\s*(?:(?:±|\+/-|\+-)\s*(?P<err>{NUM}))?"
                     rf"\s*(?:\((?P<paren>{NUM})\))?\s*(?P<unit>[A-Za-zµμ%°/\^\-−\d\.]*?)\s*(?P<sig>[*†‡#a-d]{{0,3}})\s*$")
UNIT_PATTERNS = [re.compile(r"\(([^()]{1,30})\)\s*$"), re.compile(r"\[([^\[\]]{1,30})\]\s*$"),
                 re.compile(r",\s*([A-Za-zµμ%°][\wµμ/%·\^\-−\.]{0,15})\s*$"),
                 re.compile(r"\s/\s*([^\s/][^/]{0,20})$"), re.compile(r"\bin\s+([A-Za-zµμ%][\w/%\^\-\.]{0,12})\s*$"),
                 re.compile(r"\(([^()]{1,30})\)")]
LABEL_RE = re.compile(r"^\s*((?:Table|TABLE|Tab\.|表)\s*S?\d+[A-Za-z]?)[\.:：\s]")
FIG_RE = re.compile(r"^\s*((?:Fig(?:ure)?\.?|FIGURE|图)\s*S?\d+[A-Za-z]?)[\.:：\s]")


def to_float(s):
    if s is None:
        return None
    t = str(s).replace("−", "-").replace("–", "-").replace(" ", "")
    m = re.match(r"^(-?\d+(?:[.,]\d+)*)(?:[x×]10\^?(-?\d+)|[eE]([-+]?\d+))?$", t)
    if not m:
        return None
    base = m.group(1)
    if base.count(",") and base.count("."):
        base = base.replace(",", "")
    elif base.count(",") == 1 and len(base.split(",")[1]) != 3:
        base = base.replace(",", ".")
    else:
        base = base.replace(",", "")
    try:
        v = float(base)
    except ValueError:
        return None
    exp = m.group(2) or m.group(3)
    return v * 10 ** int(exp) if exp else v


def decimals(s):
    m = re.search(r"\.(\d+)", str(s))
    return len(m.group(1)) if m else 0


def parse_cell(raw):
    raw = (raw or "").strip()
    out = {"raw": raw}
    if raw in ("", "-", "–", "—", "NA", "N/A", "n/a", "nd", "ND", "n.d.", "NR", "--"):
        out["empty_or_not_reported"] = True
        return out
    # Parenthetic last-place uncertainty scales with the same exponent as the estimate.
    expanded = raw.translate(str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹−", "+-0123456789-"))
    pair = re.fullmatch(
        r"\(\s*([+−-]?\d+(?:\.\d+)?)\s*(?:±|\+/-)\s*(\d+(?:\.\d+)?)\s*\)"
        r"\s*[×x·]\s*10\s*\^?\s*([+−⁺⁻-]?[0-9⁰¹²³⁴⁵⁶⁷⁸⁹]+)\s*([^,;()]*)", raw)
    if pair:
        mantissa, uncertainty, exp, unit = pair.groups()
        exponent = int(exp.translate(str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹−", "+-0123456789-")))
        if abs(exponent) < 300:
            out.update(value=float(mantissa.replace("−","-") + "e" + str(exponent)),
                       plus_minus=float(uncertainty + "e" + str(exponent)), decimals=decimals(mantissa))
            if unit.strip():
                out["unit_in_cell"] = unit.strip()
            return out
    compact = re.fullmatch(
        r"([+-]?\d+(?:\.\d+)?)\((\d+)\)\s*(?:[eE]\s*|[×x·]\s*10\s*\^?\s*)([+-]?\d+)\s*([a-zA-Zµμ%°/]+)?",
        expanded)
    if compact:
        mantissa, digits, exponent, unit = compact.groups()
        places = decimals(mantissa)
        factor = int(exponent)
        if abs(factor) < 300:
            out.update(value=float(f"{mantissa}e{factor}"), decimals=places,
                       plus_minus_concise=float(f"{digits}e{factor-places}"),
                       note="Parenthetic digits and mantissa share the printed exponent.")
            if unit:
                out["unit_in_cell"] = unit
            return out
    lost = re.fullmatch(r"\s*([-\u2212\u2013]?\d+(?:[.,]\d+)?)\s*[\u00b7\u22c5x\u00d7]\s*10([-\u2212\u2013]?\d{1,3})\s*", raw)
    if lost:
        out["value"] = float("%.12g" % (to_float(lost.group(1)) * 10 ** int(lost.group(2).replace("\u2212", "-").replace("\u2013", "-"))))
        out["decimals"] = decimals(lost.group(1))
        out["note"] = (f"'{raw}' read as {lost.group(1)}x10^{lost.group(2)}: the exponent superscript was flattened in the "
                       f"material; magnitude must be confirmed against the original")
        out["flag"] = "probable_lost_superscript"
        return out
    rng = re.fullmatch(rf"\s*({NUM})\s*[\u2013\u2014~-]\s*({NUM})\s*([A-Za-z\u00b5\u03bc%\u00b0][\w\u00b5\u03bc/%\^\-\u2212\.]*)?\s*", raw)
    if rng and to_float(rng.group(1)) is not None and to_float(rng.group(2)) is not None:
        out["value_range"] = [to_float(rng.group(1)), to_float(rng.group(2))]
        if rng.group(3):
            out["unit_in_cell"] = rng.group(3)
        return out
    m = CELL_RE.match(raw)
    if m and to_float(m.group("val")) is not None:
        out["value"] = to_float(m.group("val"))
        out["decimals"] = decimals(m.group("val"))
        if m.group("err"):
            out["plus_minus"] = to_float(m.group("err"))
        if m.group("paren"):
            out["parenthetical"] = to_float(m.group("paren"))
            if re.fullmatch(r"\d{1,2}", m.group("paren")) and out["decimals"] > 0:
                out["plus_minus_concise"] = round(int(m.group("paren")) * 10 ** -out["decimals"], 12)
                out["note"] = "concise uncertainty notation: digits in parentheses apply to the last digits"
        if m.group("cmp"):
            out["comparator"] = m.group("cmp")
        if m.group("unit"):
            out["unit_in_cell"] = m.group("unit")
        if m.group("sig"):
            out["mark"] = m.group("sig")
    return out


def column_unit(h):
    h = (h or "").strip()
    for pat in UNIT_PATTERNS:
        m = pat.search(h)
        if m:
            u = m.group(1).strip()
            if u and not re.fullmatch(r"n\s*=\s*\d+|[a-z]|\d+", u):
                return u
    return None


def find_items(obj, path="$", out=None):
    """Schema-agnostic: any dict that has an id-like key and a text-like key becomes an item (document order)."""
    if out is None:
        out = []
    if isinstance(obj, dict):
        pid = next((obj[k] for k in ID_KEYS if isinstance(obj.get(k), (str, int))), None)
        txt = next((obj[k] for k in TEXT_KEYS if isinstance(obj.get(k), str)), None)
        structured = next((obj[k] for k in ("rows", "cells", "table", "data") if isinstance(obj.get(k), list)), None)
        if pid is not None and (txt is not None or structured is not None):
            out.append({"paragraph_id": str(pid), "text": txt or "", "record": obj, "json_path": path,
                        "type": str(obj.get("type") or obj.get("kind") or obj.get("block_type") or "")})
            return out
        for k, v in obj.items():
            find_items(v, f"{path}.{k}", out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            find_items(v, f"{path}[{i}]", out)
    return out


def _split_rows(text):
    lines = [l for l in text.replace("\r", "").split("\n")]
    return lines


def parse_table(item):
    """Return dict(label, caption, header, rows, footnotes, format, confidence, notes). Cells verbatim."""
    rec = item.get("record") or {}
    text = item.get("text") or ""
    res = {"paragraph_id": item["paragraph_id"], "label": None, "caption": None, "header": [], "rows": [], "footnotes": [],
           "format": None, "structure_confidence": "low", "notes": []}
    first = text.strip().split("\n", 1)[0] if text else ""
    m = LABEL_RE.match(first) or LABEL_RE.match(str(rec.get("label", "")) + ". ")
    if m:
        res["label"] = m.group(1).strip()
    for k in ("caption", "title"):
        if isinstance(rec.get(k), str):
            res["caption"] = rec[k]
    # structured record
    for k in ("rows", "cells", "table", "data"):
        if isinstance(rec.get(k), list) and rec[k] and all(isinstance(r, (list, dict)) for r in rec[k]):
            source_rows = rec[k]
            keys = rec.get("header") or rec.get("columns")
            if keys and any(not isinstance(key, (str, int)) for key in keys):
                keys = None
            if not keys and isinstance(source_rows[0], dict):
                keys = list(dict.fromkeys(key for row in source_rows if isinstance(row, dict) for key in row))
            rows = [[r.get(key, "") for key in keys] if isinstance(r, dict) and keys else
                    list(r.values()) if isinstance(r, dict) else r for r in source_rows]
            rows = [[str(c) if c is not None else "" for c in r] for r in rows]
            hdr = keys
            if hdr:
                res["header"] = [str(h) for h in hdr]; res["rows"] = rows
            else:
                res["header"], res["rows"] = rows[0], rows[1:]
            res["format"] = f"structured:{k}"; res["structure_confidence"] = "high"
            return finish(res, text)
    body = text
    if res["label"] and first:
        cap = first[m.end():].strip() if m else first
        if res["caption"] is None:
            res["caption"] = cap
        body = text.strip().split("\n", 1)[1] if "\n" in text.strip() else ""
    if "<tr" in body.lower():
        rows = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S | re.I):
            cells = re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S | re.I)
            rows.append([html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in cells])
        tail = re.sub(r"<table.*?</table>", "", body, flags=re.S | re.I).strip()
        if tail:
            res["footnotes"].append(tail)
        res["format"] = "html"; res["structure_confidence"] = "high"
        res["header"], res["rows"] = (rows[0], rows[1:]) if rows else ([], [])
        return finish(res, text)
    lines = [l for l in _split_rows(body) if l.strip()]
    pipe = [l for l in lines if l.count("|") >= 2]
    tabs = [l for l in lines if "\t" in l]
    if len(pipe) >= 2:
        rows = []
        for l in lines:
            if l.count("|") >= 2:
                cells = [c.strip() for c in l.strip().strip("|").split("|")]
                if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    continue
                rows.append(cells)
            else:
                res["footnotes"].append(l.strip())
        res["format"] = "pipe"; res["structure_confidence"] = "high"
    elif len(tabs) >= 2:
        rows = [[c.strip() for c in l.split("\t")] for l in lines if "\t" in l]
        res["footnotes"] += [l.strip() for l in lines if "\t" not in l]
        res["format"] = "tsv"; res["structure_confidence"] = "high"
    elif sum(bool(re.search(r"\S {2,}\S", l)) for l in lines) >= 2:
        rows = [re.split(r" {2,}", l.strip()) for l in lines if re.search(r"\S {2,}\S", l)]
        res["footnotes"] += [l.strip() for l in lines if not re.search(r"\S {2,}\S", l)]
        res["format"] = "multi-space"; res["structure_confidence"] = "medium"
    else:
        res["format"] = "flattened-text"
        res["structure_confidence"] = "none"
        res["notes"].append("table arrives as running text without row/column delimiters: structure must be reconstructed; "
                            "every source token must be preserved (check with r02_finalize token check)")
        res["raw_body"] = body
        return finish(res, text)
    width = max(len(r) for r in rows) if rows else 0
    rows = [r + [""] * (width - len(r)) for r in rows]
    res["header"], res["rows"] = (rows[0], rows[1:]) if rows else ([], [])
    if len({len(r) for r in rows}) > 1:
        res["notes"].append("ragged rows were padded with empty cells")
    return finish(res, text)


def finish(res, text):
    hdr = res["header"]
    # a second header row: mostly non-numeric and the first row is non-numeric too
    if res["rows"] and hdr:
        r0 = res["rows"][0]
        unitish = all((not c.strip()) or (not re.search(r"\d", c)) or re.fullmatch(r"\s*[\(\[].*[\)\]]\s*", c) for c in r0)
        section_like = bool(r0[0].strip()) and not any(c.strip() for c in r0[1:])
        if unitish and not section_like and sum(bool(c.strip()) for c in r0) >= 1 and len(res["rows"]) > 1:
            res["header_rows"] = [hdr, r0]
            top, last = [], ""
            for j, a_ in enumerate(hdr):  # a spanning top cell covers the empty cells to its right that have a sub-header
                if a_.strip():
                    last = a_
                    top.append(a_)
                else:
                    top.append(last if (j < len(r0) and r0[j].strip() and last) else "")
            res["header"] = [(" / ".join(x for x in (a_, b_) if x)) for a_, b_ in zip(top, r0)]
            res["rows"] = res["rows"][1:]
            res["notes"].append("two header rows detected and joined with ' / '")
    res["columns"] = []
    for j, h in enumerate(res["header"]):
        u = column_unit(h)
        res["columns"].append({"index": j, "header_verbatim": h, "unit": u,
                               "unit_status": "stated in header" if u else "not stated in header (do not assume dimensionless)"})
    res["parsed_rows"] = []
    group = None
    for i, r in enumerate(res["rows"]):
        if r and r[0].strip() and not any(c.strip() for c in r[1:]) and len(r) > 1:
            group = r[0].strip()
            res["parsed_rows"].append({"row_index": i, "row_label": r[0], "is_group_header": True, "cells": []})
            continue
        inherited = None
        if r and not r[0].strip() and any(c.strip() for c in r[1:]) and res["parsed_rows"]:
            prev = next((q for q in reversed(res["parsed_rows"]) if not q.get("is_group_header")), None)
            if prev:
                inherited = prev.get("row_label_effective") or prev["row_label"]
        ru = column_unit(r[0]) if r and r[0] and not parse_cell(r[0]).get("value") else None
        res["parsed_rows"].append({"row_index": i, "row_label": r[0] if r else "", "row_label_effective": inherited or (r[0] if r else ""),
                                   "row_label_inherited": bool(inherited), "row_unit": ru, "group": group, "cells": [
            dict(parse_cell(c), column=res["header"][j] if j < len(res["header"]) else f"col{j}") for j, c in enumerate(r)]})
    res["n_rows"], res["n_cols"] = len(res["rows"]), len(res["header"])
    res["anomalies"] = column_anomalies(res)
    res["n_numeric_cells"] = sum(1 for r in res["parsed_rows"] for c in r["cells"] if "value" in c)
    if res.get("caption") is None:
        res["notes"].append("no caption found in the table item")
    return res


def column_anomalies(t):
    """Suspected merged footnote/reference digits: every value in a column starts with the same digit, the column is
    >= 4x larger than a sibling column with the same unit, and removing that leading digit brings it to the sibling's
    scale. Cells are NEVER changed; the finding is reported for human review."""
    out = []
    cols = {}
    for r in t.get("parsed_rows", []):
        for j, c in enumerate(r.get("cells", [])):
            if "value" in c and re.match(r"^\d", c["raw"]):
                cols.setdefault(j, []).append(c["raw"])
    units = {c["index"]: c["unit"] for c in t.get("columns", [])}
    for j, raws in cols.items():
        if len(raws) < 3:
            continue
        lead = {r[0] for r in raws}
        if len(lead) != 1 or any(len(re.sub(r"\D", "", r.split(".")[0])) < 2 for r in raws):
            continue
        d = lead.pop()
        vals = [to_float(r) for r in raws]
        stripped = [to_float(r[1:]) for r in raws]
        if None in vals or None in stripped:
            continue
        for k, sib in cols.items():
            if k == j or units.get(k) is None or units.get(k) != units.get(j):
                continue
            sv = sorted(v for v in (to_float(x) for x in sib) if v)
            if not sv:
                continue
            med = lambda xs: sorted(xs)[len(xs) // 2]
            r_now, r_str = med(vals) / med(sv), med(stripped) / med(sv)
            if r_now >= 4 and 0.3 <= r_str <= 3:
                out.append({"column": t["header"][j] if j < len(t["header"]) else j, "type": "suspected_merged_leading_digit",
                            "detail": f"all values start with '{d}' and are {r_now:.1f}x the same-unit column "
                                      f"'{t['header'][k] if k < len(t['header']) else k}'; without the leading '{d}' they would be "
                                      f"{[x for x in stripped]} ({r_str:.1f}x). Possibly a superscript footnote/reference mark merged "
                                      f"into the number. Values are kept verbatim; magnitude needs human confirmation.",
                            "cells_verbatim": raws})
                break
    return out


STAT_COL_RE = re.compile(r"^\s*(?:t|z|f|r|r2|r²|χ2|χ²|x2|x²|chi.?square|df|p|p.?value|sig\.?|or|hr|rr|cohen.?s\s*d|"
                         r"effect size.*|odds ratio|hazard ratio|95\s*%\s*ci|ci)\s*$", re.I)


def is_statistic_column(h):
    """t / p / chi-square / effect-size columns are test statistics without a physical unit: not 'unit missing'."""
    base = re.sub(r"\([^()]*\)", "", h or "").strip()
    return bool(STAT_COL_RE.match(base) or re.search(r"cohen|effect size|p.?value", h or "", re.I))


def verbatim_tokens(s):
    return re.findall(r"[A-Za-zµμ]+|\d+(?:[.,]\d+)*|[^\sA-Za-z\d]", s or "")


def mentions(items, label):
    """Paragraph ids whose text mentions the label (Fig 1 / Fig. 1 / Figure 1; Table 2), excluding Fig 10 etc."""
    m = re.match(r"(Fig(?:ure)?\.?|Table|Tab\.?)\s*(S?\d+)", label or "", re.I)
    if not m:
        return []
    kind, num = m.group(1).lower(), m.group(2)
    pat = re.compile((r"\b(?:Fig(?:ure)?s?\.?)\s*" if kind.startswith("fig") else r"\b(?:Tables?|Tab\.)\s*") + rf"{num}(?![\d])", re.I)
    out = []
    for it in items:
        t = it["text"] or ""
        if pat.search(t) and not (FIG_RE.match(t) or LABEL_RE.match(t)):
            mm = pat.search(t)
            a = max(0, mm.start() - 80); b = min(len(t), mm.end() + 160)
            out.append({"paragraph_id": it["paragraph_id"], "snippet": t[a:b]})
    return out


def percent_crosscheck(text, table):
    """For each 'N%' (increase/decrease/reduction) in text, find cell pairs (same column or same row) whose relative
    change reproduces N within rounding. Returns candidates; they support, not prove, the statement."""
    res = []
    vals = []
    for r in table.get("parsed_rows", []):
        for j, c in enumerate(r["cells"]):
            if "value" in c and c["value"] not in (0, None):
                vals.append((r["row_index"], j, c["value"], c["raw"]))
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", text or ""):
        p = float(m.group(1))
        ctx = text[max(0, m.start() - 90): m.end() + 40]
        near = text[max(0, m.start() - 70): m.end() + 30].lower()
        if not re.search(r"increas|improv|decreas|reduc|higher|lower|gain|loss|stronger|weaker|more than|less than|drop|rise|提高|降低|增加|减少", near):
            continue
        hits = []
        for (ri, ci, a, ra) in vals:
            for (rj, cj, b, rb) in vals:
                if (ri, ci) == (rj, cj) or not (ri == rj or ci == cj):
                    continue
                for kind, q in (("relative change (b-a)/a", (b - a) / a * 100),):
                    if abs(q - p) <= max(0.6, 0.02 * p):
                        hits.append({"from": {"row": ri, "col": ci, "raw": ra}, "to": {"row": rj, "col": cj, "raw": rb},
                                     "relation": kind, "computed_percent": round(q, 2)})
        if len(hits) > 6:
            hits = hits[:6] + [{"note": "more candidate pairs omitted: the percentage is not uniquely attributable"}]
        res.append({"percent_in_text": m.group(0), "context": ctx, "candidate_cell_pairs": hits,
                    "verdict": "reproduced by table cells (candidate)" if hits else "not reproducible from this table"})
    return res


if __name__ == "__main__":
    import sys
    data = json.load(open(sys.argv[1]))
    items = find_items(data)
    for it in items:
        if LABEL_RE.match(it["text"] or "") or "table" in it["type"].lower():
            t = parse_table(it)
            print(it["paragraph_id"], t["label"], t["format"], t["n_rows"], "x", t["n_cols"], [c["unit"] for c in t["columns"]])
