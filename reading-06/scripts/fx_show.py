#!/usr/bin/env python3
"""Step 2 viewer. Every mode prints < 4 KB so agent tools do not truncate it.

  fx_show.py --field X1 X2 X3         requested spec + focused excerpts of the best candidate units per field
  fx_show.py --id S2-P101 S2-P102     full text of units (use --offset N to continue a long unit)
  fx_show.py --table S2-P140          table parsed into cells, each bound to its row label and full column-header path
  fx_show.py --find "n ?= ?\\d+" [--kind table]   regex search over all units (case-insensitive), id + snippet
  fx_show.py --page 7 [--offset N]    PDF page in layout mode (columns kept apart; good for tables)
  options: --max N (chars, default 3800), --cands K (units per field, default 3; a table candidate is always added)
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxlib as L  # noqa: E402


def units_by_id():
    src = L.load_json(os.path.join(L.WORK, "source.json"), {"units": []})
    return {u["id"]: u for u in src["units"]}


def loc(u):
    bits = [u["id"]]
    if u.get("page"):
        bits.append(f"page {u['page']}")
    if u.get("section"):
        bits.append(L.clip(u["section"], 40))
    bits.append(u["kind"])
    return " | ".join(bits)


def excerpt(text, terms, budget):
    """Windows around term hits, merged, within budget chars."""
    t = " ".join(text.split())
    if len(t) <= budget:
        return t
    low = t.lower()
    spans = []
    for term in terms:
        if len(term) < 3 and not re.search(r"\d", term):
            continue
        for m in re.finditer(re.escape(term.lower()), low):
            spans.append((max(0, m.start() - 160), min(len(t), m.end() + 200)))
    if not spans:
        return t[:budget] + " ..."
    spans.sort()
    merged = [list(spans[0])]
    for s, e in spans[1:]:
        if s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    # prefer spans with most distinct hits
    def hits(sp):
        seg = low[sp[0]:sp[1]]
        return sum(1 for term in terms if term.lower() in seg)
    merged.sort(key=lambda sp: -hits(sp))
    out, used = [], 0
    for s, e in merged:
        seg = t[s:e]
        if used + len(seg) > budget:
            seg = seg[: max(0, budget - used)]
        if not seg:
            break
        out.append((s, ("..." if s > 0 else "") + seg + ("..." if e < len(t) else "")))
        used += len(seg)
    out.sort()
    return " ".join(x[1] for x in out)


def table_view(u, terms=None, budget=3500, offset=0):
    t = L.parse_table(u["text"])
    labs = L.column_labels(t)
    lines = [f"[{loc(u)}] caption: {L.clip(t['caption'], 300)}"]
    if labs:
        lines.append("columns: " + " || ".join(f"c{j}={l}" for j, l in enumerate(labs)))
    rows = list(L.table_cells(t))
    cur, buf = None, []
    rendered = []
    for i, rl, cl, c in rows:
        if cur != i:
            if buf:
                rendered.append(buf)
            buf = [f"r{i} {rl}:"]
            cur = i
        buf.append(f"[{cl}]={c}")
    if buf:
        rendered.append(buf)
    if terms:
        tl = [x.lower() for x in terms if len(x) > 1]
        keep = [r for r in rendered if any(x in " ".join(r).lower() for x in tl)]
        rendered = keep or rendered
    body = "\n".join(" ".join(r) for r in rendered)
    if t["footer"]:
        body += f"\nfooter: {t['footer']}"
    if not rows:
        body = "(no grid detected; raw text follows)\n" + u["text"]
    body = body[offset:]
    text = "\n".join(lines) + "\n" + body
    if len(text) > budget:
        text = text[:budget] + f"\n... [cut; continue with --table {u['id']} --offset {offset + budget - len(chr(10).join(lines)) - 1}]"
    return text


def summary_units(U):
    """Abstract / conclusion units (by section name; else the first 3 units and the last paragraph)."""
    us = list(U.values())
    sel = [u for u in us if re.search(r"abstract|summary|conclusion|highlights", (u.get("section") or "") + " " + u["text"][:40], re.I)]
    if not sel:
        paras = [u for u in us if u["kind"] == "paragraph" and len(u["text"]) > 200]
        sel = paras[:3] + paras[-1:]
    return sel


def summary_sentences(U, terms, shown, n=3):
    """Sentences of the abstract/conclusion that share the most query terms: a prompt to check for conflicts."""
    tl = [t.lower() for t in terms if len(t) > 2]
    if not tl:
        return []
    scored = []
    for u in summary_units(U):
        if u["id"] in shown:
            continue
        for sent in re.split(r"(?<=[.;])\s+(?=[A-Z])", " ".join(u["text"].split())):
            low = sent.lower()
            hit = sum(1 for t in set(tl) if (t[:5] if len(t) > 5 else t) in low)
            if hit >= 2:
                scored.append((hit, u["id"], sent))
    scored.sort(key=lambda x: -x[0])
    return [(i, s) for _, i, s in scored[:n]]


ALLTEXT = []
META = set("""integer float number numeric numerical magnitude percent percentage coefficient explanation dispersion
across dates statement certainty comparison statistic statistical interval reported
describe description definition quantity amount extent direction degree whether value values field
duration length overall respective corresponding associated related given stated main major""".split())


def show_fields(ids, k, budget):
    fields = {f["field_id"]: f for f in L.load_json(os.path.join(L.WORK, "fields.json"), {"fields": []})["fields"]}
    cands = L.load_json(os.path.join(L.WORK, "candidates.json"), {})
    U = units_by_id()
    per = max(600, budget // max(1, len(ids)))
    for fid in ids:
        f = fields.get(fid)
        if not f:
            print(f"== {fid}: unknown field id (known: {', '.join(list(fields)[:30])})")
            continue
        spec = {kk: v for kk, v in f["spec"].items() if kk not in ("field_id",)}
        print(f"== {fid} spec: {L.clip(spec, 300)}")
        terms = cands.get(fid, {}).get("query_terms", [])
        allc = cands.get(fid, {}).get("candidates", [])
        # field words that never occur anywhere in the material: the field may presuppose something the paper lacks
        alltext = ALLTEXT[0] if ALLTEXT else None
        if alltext is None:
            alltext = " ".join(L.norm(u["text"]) for u in U.values())
            ALLTEXT.append(alltext)
        absent = [t for t in dict.fromkeys(terms) if len(t) >= 5 and t.isalpha() and t[:6] not in alltext
                  and t not in META and t.rstrip("s") not in META]
        if absent:
            print(f"   field words absent from the whole material: {', '.join(absent[:8])} -> often only wording; but if the "
                  "field presupposes something the paper does not contain, it is not_reported (nearest value only in note)")
        cl = allc[:k]
        if not any(U.get(c["id"], {}).get("kind") == "table" for c in cl):
            tab = next((c for c in allc[k:] if U.get(c["id"], {}).get("kind") == "table"), None)
            if tab:
                cl = cl + [tab]
        if not cl:
            print("   no keyword candidates: search with --find using English/synonym terms before calling it not_reported")
            continue
        sub = max(250, (per - 300) // max(1, len(cl)))
        for c in cl:
            u = U.get(c["id"])
            if not u:
                continue
            if u["kind"] == "table":
                print("  " + table_view(u, terms, budget=sub + 200))
            else:
                print(f"  [{loc(u)}] {excerpt(u['text'], terms, sub)}")
        shown = {c["id"] for c in cl}
        for chk in L.load_json(os.path.join(L.WORK, "consistency.json"), []) or []:
            if set(chk.get("ids", [])) & {c["id"] for c in allc}:
                print(f"  CONSISTENCY [{chk['type']}]: {L.clip(chk['detail'], 260)}")
        for sid, sent in summary_sentences(U, terms, shown):
            print(f"  cross-check [{sid} summary/conclusion]: {L.clip(sent, 300)}")
        rest = [c["id"] for c in allc if c not in cl]
        if rest:
            print("   more candidates:", " ".join(rest))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--field", nargs="+")
    ap.add_argument("--id", nargs="+")
    ap.add_argument("--table")
    ap.add_argument("--find")
    ap.add_argument("--kind")
    ap.add_argument("--page", type=int)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--max", type=int, default=3800)
    ap.add_argument("--cands", type=int, default=3)
    a = ap.parse_args()
    U = units_by_id()
    if a.field:
        show_fields(a.field, a.cands, a.max)
    if a.id:
        per = a.max // len(a.id)
        for i in a.id:
            u = U.get(i)
            if not u:
                near = [x for x in U if i.lower() in x.lower()][:8]
                print(f"[{i}] not found. similar ids: {near}")
                continue
            txt = u["text"][a.offset:]
            more = len(txt) > per
            print(f"[{loc(u)}] {txt[:per]}" + (f" ... [cut at {a.offset + per}; use --id {i} --offset {a.offset + per}]" if more else ""))
    if a.table:
        u = U.get(a.table)
        print(table_view(u, None, a.max, a.offset) if u else f"{a.table} not found")
    if a.find:
        try:
            rx = re.compile(a.find, re.I)
        except re.error as e:
            print(f"bad regex: {e}")
            return
        n, out = 0, []
        for u in U.values():
            if a.kind and u["kind"] != a.kind:
                continue
            txt = u["text"]
            last_end = -1
            for m in rx.finditer(txt):
                if m.start() < last_end:
                    continue
                if u["kind"] == "table":
                    s = txt.rfind("\n", 0, m.start()) + 1
                    e = txt.find("\n", m.end())
                    e = len(txt) if e < 0 else e
                else:   # whole sentence around the match (copy quotes from here verbatim)
                    b = [x.end() for x in re.finditer(r"[.;!?]\s+(?=[A-Z(\[])", txt[: m.start()])]
                    s = b[-1] if b else 0
                    f = re.search(r"[.;!?](\s+(?=[A-Z(\[])|$)", txt[m.end():])
                    e = m.end() + (f.start() + 1 if f else len(txt) - m.end())
                last_end = e
                seg = txt[s:e].strip()
                out.append(f"[{loc(u)}] " + L.clip(" ".join(seg.split()) if u["kind"] != "table" else seg, 420))
                n += 1
                if n >= 40:
                    break
            if n >= 40:
                break
        text = "\n".join(out) if out else f"no match for /{a.find}/ in {len(U)} units"
        print(text[: a.max] + (f"\n... [{n} hits, output cut]" if len(text) > a.max else f"\n({n} hits)"))
    if a.page:
        d = os.path.join(L.WORK, "layout")
        pages = []
        if os.path.isdir(d):
            for stem in sorted(os.listdir(d)):
                p = os.path.join(d, stem, f"page{a.page}.txt")
                if os.path.exists(p):
                    pages.append((stem, open(p, encoding="utf-8").read()))
        if not pages:
            print("no layout page (material is not a PDF, or page out of range)")
        for stem, txt in pages:
            txt = re.sub(r"[ \t]+\n", "\n", txt)
            txt = re.sub(r"\n{3,}", "\n\n", txt)[a.offset:]
            print(f"[{stem} page {a.page} layout]\n{txt[: a.max]}" + (f"\n... [cut; --page {a.page} --offset {a.offset + a.max}]" if len(txt) > a.max else ""))


if __name__ == "__main__":
    main()
