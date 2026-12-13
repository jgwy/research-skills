#!/usr/bin/env python3
"""Source-grounding check of a finished manuscript against the material (optional helper).

For every sentence of the manuscript (headings, table rows and the reference list are skipped) it finds the two
material units with the highest word overlap and reports:
  - numbers that occur in no material unit (a typo, a misread cell, or a derived value: verify each);
  - scope, causal and rationale words (only, all, each, because, therefore, which accounts for, 均, 因此 ...) that the
    best-matching source text does not use;
  - sentences with almost no overlap with any material (added content?).
Writes /app/work/grounding_sheet.md (flagged sentences beside their source text) and /app/work/grounding_map.csv
(every sentence -> best unit id, file, location, overlap, number status), usable as the core of an evidence map.
Needs the index from read_material.py.

usage: python3 -B /skills/weekly-skill/scripts/ground.py /app/output/manuscript.md
"""
import csv
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C  # noqa: E402
from evidence_rows import audit
from author_queries import partition

RISK_EN = ["only", "all", "every", "each", "both", "none", "always", "never", "entirely", "lowest", "highest",
           "largest", "smallest", "most", "least", "because", "therefore", "thus", "hence", "so that", "ensure",
           "ensures", "allow", "allows", "accounts for", "due to", "caused", "causes", "leads to", "led to", "driven",
           "separately", "same", "identical", "confirm", "confirms", "demonstrate", "demonstrates", "prove", "proves",
           "indicates", "reflects", "mechanism", "rather than", "significant", "significantly", "improved", "improves"]
RISK_ZH = ["仅", "只有", "均", "全部", "所有", "每", "始终", "最", "因此", "因而", "所以", "由于", "导致", "引起",
           "证明", "证实", "表明", "说明", "机制", "确保", "使得", "分别", "相同", "显著", "改善", "提高"]
STOP = set("the a an of and or in on at to for with by from as is was were are be been this that these those it its "
           "we our than which while not no".split())


def tokens(s):
    s = C.norm_text(s).lower()
    words = [w for w in re.findall(r"[a-z][a-z0-9\-]+|\d+(?:\.\d+)?", s) if w not in STOP]
    cjk = re.findall(r"[一-鿿]", s)
    return set(words) | {a + b for a, b in zip(cjk, cjk[1:])}


def sentences(md):
    out, in_refs = [], False
    for ln in md.splitlines():
        t = ln.strip()
        if not t:
            continue
        if t.startswith("#"):
            in_refs = bool(re.search(r"references|bibliograph|参考文献", t, re.I))
            continue
        if in_refs or t.startswith("|") or t.startswith("<!--") or t.startswith("!["):
            continue
        t = re.sub(r"^[-*]\s+", "", t)
        for s in re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9一-鿿(（\[])|(?<=[。！？])", t):
            s = s.strip()
            if len(s) >= 12:
                out.append(s)
    return out


def risk_words(claim, source):
    low_c, low_s = claim.lower(), source.lower()
    hits = [w for w in RISK_EN if re.search(r"\b%s\b" % re.escape(w), low_c) and not re.search(r"\b%s\b" % re.escape(w), low_s)]
    hits += [w for w in RISK_ZH if w in claim and w not in source]
    return hits


def derivation(n, vals, sentence=""):
    """Find a simple derivation of n from two source values: a difference when the sentence compares (than, lower,
    difference, 差 ...), a ratio or percent when the number is a % or a times/fold value. None if none."""
    v, d = n["value"], n["decimals"] if n["decimals"] is not None else 0
    low = sentence.lower()
    want_diff = bool(re.search(r"\bthan\b|differ|lower|higher|cooler|warmer|greater|smaller|gap|contrast|[差低高]", low))
    want_ratio = n.get("unit") == "%" or bool(re.search(r"\btimes\b|fold|ratio|倍|比", low))
    tol = 0.5 * 10 ** (-d) + 1e-9
    vals = sorted(set(vals))
    for a in vals:
        for b in vals:
            if a == b:
                continue
            cands = [("%g-%g" % (a, b), a - b)] if want_diff else []
            if b and want_ratio:
                cands += [("%g/%g" % (a, b), a / b), ("(%g-%g)/%g*100" % (a, b, b), (a - b) / b * 100),
                          ("%g/%g*100" % (a, b), a / b * 100)]
            for expr, val in cands:
                if abs(abs(val) - abs(v)) <= tol:
                    return expr
    return None


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    md = C.read_text(argv[1])
    idx = os.path.join(C.WORK, "index", "materials.jsonl")
    if not os.path.exists(idx):
        print("no index: run read_material.py first")
        return 2
    units = [json.loads(l) for l in open(idx, encoding="utf-8") if l.strip()]
    units = [u for u in units if u.get("kind") not in ("original_draft",) and not u["id"].startswith("CASE-")] + \
            [u for u in units if u["id"].startswith("CASE-")]
    utok = [(u, tokens(u["text"])) for u in units]
    all_src = C.norm_text("\n".join(u["text"] for u in units))
    src_nums = C.extract_numbers(all_src, skip_structural=False)
    rows, flagged = [], []
    for i, s in enumerate(sentences(md), 1):
        st = tokens(s)
        scored = sorted(((len(st & ut) / (len(st) or 1), u) for u, ut in utok), key=lambda x: -x[0])[:2]
        best = scored[0][1] if scored else None
        overlap = scored[0][0] if scored else 0.0
        src_text = " / ".join(u["text"][:600] for _, u in scored if _ > 0)
        nums = C.extract_numbers(C.norm_text(s))
        local = [x["value"] for x in C.extract_numbers(C.norm_text(" ".join(u["text"] for _, u in scored)), skip_structural=False)][:60]
        bad, derived = [], []
        for n in nums:
            if C.number_matches(n, src_nums)[0]:
                continue
            how = derivation(n, local, s)
            (derived if how else bad).append(n["raw"] + n.get("unit", "") + ((" = " + how) if how else ""))
        hits = risk_words(s, src_text)
        why = []
        if bad:
            why.append("numbers not in any material: " + ", ".join(bad[:6]))
        if hits:
            why.append("words not in its source: " + ", ".join(hits[:6]))
        if overlap < 0.2:
            why.append("low overlap with all material (%.2f)" % overlap)
        status = "; ".join(["NOT FOUND " + b for b in bad] + ["derived " + d for d in derived]) or "all found"
        rows.append([i, s, best["id"] if best else "", best.get("file", "") if best else "", best.get("loc", "") if best else "",
                     "%.2f" % overlap, status, "; ".join(why) or "ok"])
        if why:
            flagged.append((0 if bad else 1, i, s, why, ", ".join(u["id"] for _, u in scored), src_text))
    with open(os.path.join(C.WORK, "grounding_map.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sentence_no", "sentence", "best_unit", "file", "location", "overlap", "numbers", "flags"])
        w.writerows(rows)
    _, editorial_notes, embedded_gaps = partition(md)
    if editorial_notes or embedded_gaps:
        print("Editorial notes detected. Separate author questions when a clean manuscript is requested.")
        for line, section, note in (editorial_notes + embedded_gaps)[:10]:
            print(f"  Line {line}, {section}: {note}")
    row_flags, row_count = audit(md, C.INPUT, C.WORK)
    flagged.sort()
    L = ["# Grounding sheet: %d of %d sentences flagged\n" % (len(flagged), len(rows)),
         "For each: keep it only if the source states it (same value, scope, strength, direction). Fix misread",
         "numbers; a derived number must be recomputable from the cited values (say how in the evidence map).",
         "Delete added rationale, design details, mechanisms and only/all claims the source does not make.\n"]
    if row_count:
        L.append(f"## Row-level review\n{row_count} source candidates in row_evidence.csv. Resolve ambiguous rows before citing.\n")
        L.extend("- " + flag for flag in row_flags[:30])
        print(f"row_evidence.csv: {row_count} candidate rows, {len(row_flags)} numerical flags")
        for warning in row_flags[:12]:
            print(warning)
    for _, i, s, why, ids, src in flagged[:40]:
        L.append("## S%d  [%s]\nDRAFT: %s\nSOURCE (%s): %s\n" % (i, "; ".join(why), s, ids, src or "(none)"))
    C.write_text(os.path.join(C.WORK, "grounding_sheet.md"), "\n".join(L))
    print("ground: %d sentences, %d flagged (%d with numbers not in the material). Read /app/work/grounding_sheet.md; "
          "map: /app/work/grounding_map.csv" % (len(rows), len(flagged), sum(1 for f in flagged if f[0] == 0)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
