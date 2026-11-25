"""ck_build: apply decisions.json (edits, merges, field fixes, claim checks), renumber, render the target style,
write every deliverable and result.json, then re-parse the rendered manuscript to prove numbering consistency."""
import csv
import io
import re

import ck_util as U
import ck_cite as C
import ck_style as S

TOK = re.compile(r"⟦([cn])\|([^|⟧]*)\|([^⟧]*)⟧")
TOKRAW = {}


def raw_edit(seg, old, new):
    """Replace `old` (written as in the ORIGINAL text, citation markers included) inside a tokenised sentence.
    Tokens inside the replaced span are dropped (their citations go with the text). Returns (seg, n_dropped) or None."""
    parts, pos, view = [], 0, ""
    for m in TOK.finditer(seg):
        if m.start() > pos:
            parts.append((seg[pos:m.start()], None))
        parts.append((TOKRAW.get(m.group(0), ""), m.group(0)))
        pos = m.end()
    if pos < len(seg):
        parts.append((seg[pos:], None))
    view = "".join(p[0] for p in parts)
    a = view.find(old)
    if a < 0 or not old:
        return None
    b = a + len(old)
    out, cur, dropped, placed = [], 0, 0, False
    for txt, tok in parts:
        s, e = cur, cur + len(txt)
        cur = e
        if e <= a or s >= b:
            if s >= b and not placed:
                out.append(new)
                placed = True
            out.append(tok or txt)
            continue
        if tok:
            dropped += 1
            continue
        if s < a:
            out.append(txt[:a - s])
        if not placed:
            out.append(new)
            placed = True
        if e > b:
            out.append(txt[b - s:])
    if not placed:
        out.append(new)
    return "".join(out), dropped


def tokenize_unit(u, sents_by_unit):
    """Return list of [sid, tokenised sentence text] covering the unit text exactly."""
    text = u["text"]
    out = []
    ss = sents_by_unit.get(u["id"], [])
    spans = C.split_sentences(text) if ss else [(0, len(text))]
    k = 0
    for i, (a, b) in enumerate(spans):
        if i == 0:
            a = 0
        if i == len(spans) - 1:
            b = len(text)
        seg = text[a:b]
        s = ss[k] if k < len(ss) else None
        k += 1
        if s:
            mks = sorted(C.find_markers(seg, None), key=lambda m: -m["start"])
            known = {m["raw"]: m for m in s["markers"]}
            for mk in mks:
                ref = known.get(mk["raw"])
                if not ref:
                    continue
                kind = "n" if ref["form"] == "ay_narrative" else "c"
                rids = ",".join(ref.get("rids") or [])
                if ref.get("placeholder"):
                    rids = "PLACEHOLDER"
                tok = "⟦%s|%s|%s⟧" % (kind, ref["form"], rids)
                TOKRAW.setdefault(tok, mk["raw"])
                seg = seg[:mk["start"]] + tok + seg[mk["end"]:]
        out.append([s["sid"] if s else "%s.S%d" % (u["id"], i + 1), seg])
    return out


def _toks(seg):
    return list(TOK.finditer(seg))


def insert_tok(seg, rids, position="end", form="bracket"):
    rids = [r for r in rids if r]
    # fill a placeholder first
    for m in _toks(seg):
        if m.group(3) == "PLACEHOLDER":
            rest = seg[m.end():]
            if not seg[:m.start()].strip() and len(rest.strip()) > 15 and not position.startswith("after:"):
                # placeholder written in front of the sentence it belongs to: the marker goes to that sentence's end
                body = rest.lstrip()
                mm = re.search(r"(\s*[.。!?！？;；]?[”\"')]?\s*)$", body)
                cut = mm.start(1) if mm else len(body)
                sp = " " if form == "bracket" and re.search(r"[A-Za-z0-9)]$", body[:cut]) else ""
                return (seg[:m.start()] + body[:cut] + sp + "⟦c|%s|%s⟧" % (form, ",".join(rids)) + body[cut:],
                        "filled placeholder (marker moved to the end of the sentence it precedes)")
            return seg[:m.start()] + "⟦c|%s|%s⟧" % (form, ",".join(rids)) + seg[m.end():], "filled placeholder"
    if position.startswith("after:"):
        frag = position[6:]
        i = seg.find(frag)
        if i >= 0:
            j = i + len(frag)
            return seg[:j] + "⟦c|%s|%s⟧" % (form, ",".join(rids)) + seg[j:], "inserted after '%s'" % U.truncate(frag, 40)
    m = re.search(r"(⟦c\|[^⟧]*⟧)?(\s*[.。!?！？;；]?[”\"')]?\s*)$", seg)
    if m and m.group(1):
        old = TOK.match(m.group(1))
        new = "⟦c|%s|%s⟧" % (old.group(2), ",".join([x for x in old.group(3).split(",") if x] + rids))
        return seg[:m.start(1)] + new + seg[m.end(1):], "added to the existing end-of-sentence marker"
    cut = m.start(2) if m else len(seg)
    return seg[:cut] + "⟦c|%s|%s⟧" % (form, ",".join(rids)) + seg[cut:], "inserted before the sentence-final punctuation"


def apply_edits(units, tok, dec, recmap, log, cfg):
    order = [u["id"] for u in units]
    umap = {u["id"]: u for u in units}
    sid_loc = {}
    for uid, ss in tok.items():
        for i, (sid, _) in enumerate(ss):
            sid_loc[sid] = (uid, i)
    deleted_refs = set()
    for e in dec.get("edits", []) or []:
        op = e.get("op", "")
        why = e.get("reason", "")
        try:
            if op in ("delete_unit", "delete_paragraph"):
                uid = e.get("unit")
                if uid in order:
                    order.remove(uid)
                    log.append({"action": "delete paragraph", "where": uid, "before": U.truncate(umap[uid]["text"], 160), "after": "(deleted)", "reason": why})
                else:
                    log.append({"action": "ERROR delete paragraph", "where": uid, "reason": "unit id not found"})
            elif op in ("move_unit", "move_paragraph"):
                uid, before, after = e.get("unit"), e.get("before"), e.get("after")
                if uid in order and (before in order or after in order):
                    i0 = order.index(uid)
                    e = dict(e, **{"from": "after %s" % order[i0 - 1] if i0 else "first"})
                    order.remove(uid)
                    pos = order.index(before) if before in order else order.index(after) + 1
                    order.insert(pos, uid)
                    log.append({"action": "move paragraph", "where": uid, "before": "was %s" % e.get("from", ""), "after": "before %s" % before if before else "after %s" % after, "reason": why})
                else:
                    log.append({"action": "ERROR move paragraph", "where": uid, "reason": "unit/target id not found"})
            elif op in ("insert_citation", "add_citation", "replace_citation", "remove_citation", "edit_sentence"):
                sid = e.get("sid") or e.get("sentence")
                if sid not in sid_loc:
                    log.append({"action": "ERROR " + op, "where": sid, "reason": "sentence id not found (use ids printed by show)"})
                    continue
                uid, i = sid_loc[sid]
                seg = tok[uid][i][1]
                before = seg
                if op in ("insert_citation", "add_citation"):
                    rids = [r for r in (e.get("refs") or [e.get("ref")]) if r]
                    bad = [r for r in rids if r not in recmap]
                    if bad:
                        log.append({"action": "ERROR insert citation", "where": sid, "reason": "unknown record ids %s" % bad})
                        continue
                    seg, how = insert_tok(seg, rids, e.get("position", "end"), cfg["form"])
                    act = "insert citation %s (%s)" % (",".join(rids), how)
                elif op == "remove_citation":
                    rm = set(e.get("refs") or [e.get("ref")])
                    only = (e.get("form") or e.get("position") or "").lower()
                    occ = e.get("occurrence")
                    cnt = [0]
                    def _rm(m):
                        cnt[0] += 1
                        if (only.startswith("narr") and m.group(1) != "n") or (only.startswith("paren") and m.group(1) != "c") or \
                                (isinstance(occ, int) and cnt[0] != occ):
                            return m.group(0)
                        keep = [x for x in m.group(3).split(",") if x and x not in rm]
                        return "⟦%s|%s|%s⟧" % (m.group(1), m.group(2), ",".join(keep)) if keep else ""
                    seg = TOK.sub(_rm, seg)
                    act = "remove citation %s" % ",".join(rm)
                elif op == "replace_citation":
                    old, new = e.get("old") or [], e.get("new") or []
                    old = [old] if isinstance(old, str) else old
                    new = [new] if isinstance(new, str) else new
                    def _rp(m):
                        ids = [x for x in m.group(3).split(",") if x]
                        if not any(o in ids for o in old):
                            return m.group(0)
                        out = []
                        for x in ids:
                            if x in old:
                                out += [n for n in new if n not in out]
                            elif x not in out:
                                out.append(x)
                        return "⟦%s|%s|%s⟧" % (m.group(1), m.group(2), ",".join(out))
                    seg2 = TOK.sub(_rp, seg)
                    if seg2 == seg:
                        seg2, _ = insert_tok(seg, new, "end", cfg["form"])
                    seg = seg2
                    act = "replace citation %s -> %s" % (",".join(old), ",".join(new))
                else:
                    if e.get("old") and e["old"] in seg:
                        seg = seg.replace(e["old"], e.get("new", ""), 1)
                    act = "edit sentence"
                tok[uid][i][1] = seg
                log.append({"action": act, "where": sid, "before": render_plain(before, recmap), "after": render_plain(seg, recmap), "reason": why})
            elif op == "edit_text":
                uid = e.get("unit") or (e.get("sid") or "").split(".S")[0]
                done = False
                for row in tok.get(uid, []):
                    if e.get("old") and e["old"] in row[1]:
                        row[1] = row[1].replace(e["old"], e.get("new", ""), 1)
                        log.append({"action": "edit text", "where": uid, "before": e["old"], "after": e.get("new", ""), "reason": why})
                        done = True
                        break
                    r2 = raw_edit(row[1], e.get("old", ""), e.get("new", ""))
                    if r2:
                        row[1] = r2[0]
                        log.append({"action": "edit text", "where": uid, "before": e["old"], "after": e.get("new", ""),
                                    "reason": why + ("" if not r2[1] else " (%d citation marker(s) inside the replaced text removed)" % r2[1])})
                        done = True
                        break
                if not done:
                    log.append({"action": "ERROR edit text", "where": uid, "reason": "unit id or exact old text not found (reference entries are changed with field_fixes, not edit_text)"})
            elif op in ("delete_reference", "remove_reference"):
                rid = e.get("ref")
                deleted_refs.add(rid)
                log.append({"action": "delete reference", "where": rid, "before": C.label(recmap.get(rid, {}), 60) if rid in recmap else rid, "after": "(removed; its in-text citations removed)", "reason": why})
            else:
                log.append({"action": "ERROR unknown op", "where": op, "reason": "supported: delete_unit, move_unit, insert_citation, remove_citation, replace_citation, edit_text, delete_reference"})
        except Exception as ex:  # noqa: BLE001
            log.append({"action": "ERROR " + op, "where": str(e)[:80], "reason": str(ex)})
    if deleted_refs:
        for uid in tok:
            for row in tok[uid]:
                def _rm(m):
                    keep = [x for x in m.group(3).split(",") if x and x not in deleted_refs]
                    return "⟦%s|%s|%s⟧" % (m.group(1), m.group(2), ",".join(keep)) if keep else ""
                row[1] = TOK.sub(_rm, row[1])
    return order, deleted_refs


def render_plain(seg, recmap):
    def f(m):
        return "[%s]" % m.group(3)
    return U.truncate(TOK.sub(f, seg), 300)


def merged_records(st, dec, ver, log):
    recmap = {r["rid"]: r for r in st["records"]}
    clusters = {k: list(v) for k, v in st["clusters"].items()}
    canon_of = {m: k for k, v in clusters.items() for m in v}
    merge_log = []
    for p in st["pairs"]:
        merge_log.append(dict(p, final=("merged" if p["decision"] == "merge" else "kept separate" if p["decision"] == "distinct" else "candidate: kept separate (needs confirmation)")))
    for m in dec.get("merge", []) or []:
        a, b, d = m.get("a"), m.get("b"), (m.get("decision") or "merge").lower()
        if a not in recmap or b not in recmap:
            continue
        ca, cb = canon_of[a], canon_of[b]
        if d.startswith("merge") and ca != cb:
            clusters[ca] += clusters.pop(cb)
            for x in clusters[ca]:
                canon_of[x] = ca
            merge_log.append({"a": a, "b": b, "decision": "merge", "rule": "agent decision", "evidence": m.get("reason", ""), "final": "merged"})
        elif d.startswith(("reject", "split", "keep")) and ca == cb:
            clusters[ca].remove(b)
            nc = b
            clusters[nc] = [b]
            canon_of[b] = nc
            merge_log.append({"a": a, "b": b, "decision": "split", "rule": "agent decision", "evidence": m.get("reason", ""), "final": "kept separate"})
    works = {}
    vrec0 = (ver or {}).get("records", {})
    for ck, mem in clusters.items():
        prim = C.pick_canonical(mem, recmap)
        cr = next((vrec0[m]["crossref"] for m in mem if (vrec0.get(m) or {}).get("crossref")), None)
        if cr and len(mem) > 1:
            agree = lambda m: sum(1 for f in ("year", "volume", "issue") if recmap[m].get(f) and cr.get(f) and recmap[m][f][:4] == cr[f][:4])
            best = max(mem, key=lambda m: (agree(m), C.completeness(recmap[m])))
            if agree(best) > agree(prim):
                prim = best
        w = {k: (v[:] if isinstance(v, list) else v) for k, v in recmap[prim].items()}
        w["members"], w["primary"], w["provenance"] = mem, prim, {}
        if cr and len(mem) > 1:
            w["provenance"]["primary"] = "%s chosen: its year/volume/issue agree with Crossref" % prim
        for f in ("title", "container", "year", "volume", "issue", "pages", "doi", "url", "publisher", "place", "authors"):
            if not w.get(f):
                for x in mem:
                    if recmap[x].get(f) and not C.is_preprint(recmap[x]) or (recmap[x].get(f) and f in ("title", "authors")):
                        w[f] = recmap[x][f]
                        w["provenance"][f] = "%s (%s %s)" % (x, recmap[x].get("src", ""), recmap[x].get("loc", ""))
                        break
        if any(C.is_preprint(recmap[x]) for x in mem) and not C.is_preprint(w):
            pre = next(x for x in mem if C.is_preprint(recmap[x]))
            w["note"] = (w.get("note", "") + " Preprint version merged: %s." % (recmap[pre].get("doi") or recmap[pre].get("arxiv") or recmap[pre].get("url") or pre)).strip()
        if w.get("et_al"):
            full = max((recmap[x] for x in mem if not recmap[x].get("et_al")), key=lambda r: len(r.get("authors") or []), default=None)
            if full and len(full.get("authors") or []) > len(w.get("authors") or []):
                w["authors"], w["et_al"] = full["authors"], False
                w["provenance"]["authors"] = "%s (full author list)" % full["rid"]
        works[ck] = w
    # verification suggestions (only fill empty fields) and agent field fixes
    vrec = (ver or {}).get("records", {})
    # material-only mode (draft text, or "metadata": "material"): the list keeps the input metadata verbatim; external
    # (Crossref/web) differences become open items for cited works only (reported by ck_final), never silent fills.
    material_only = bool(dec.get("draft")) or str(dec.get("metadata", "")).lower() == "material"
    for ck, w in works.items():
        for x in w["members"]:
            sug = (vrec.get(x) or {}).get("suggest") or {}
            if material_only:
                for f, v in sug.items():
                    if f not in ("container_full", "authors") and (w.get(f) or f == "doi") and str(v) != str(w.get(f, "")):
                        w.setdefault("ext_diffs", []).append("%s: material '%s' vs Crossref '%s'" % (f, w.get(f, "") if not isinstance(w.get(f), list) else len(w.get(f)), v if not isinstance(v, list) else "%d authors" % len(v)))
                continue
            for f, v in sug.items():
                if f == "container_full":
                    w["container_full"] = v
                elif f == "authors" and w.get("et_al"):
                    w["authors"], w["et_al"] = v, False
                    w["provenance"]["authors"] = "Crossref (full author list for DOI %s)" % w.get("doi")
                elif f != "authors" and not w.get(f):
                    w[f] = v
                    w["provenance"][f] = "Crossref (%s)" % ("DOI lookup" if f != "doi" else "title match, confirm")
                    log.append({"action": "field completed", "where": x, "before": "%s: (empty)" % f, "after": "%s: %s" % (f, v), "reason": "Crossref metadata"})
    for fx in dec.get("field_fixes", []) or []:
        rid = fx.get("ref")
        ck = canon_of.get(rid)
        if not ck or not fx.get("field"):
            log.append({"action": "ERROR field fix", "where": str(rid), "reason": "unknown record id"})
            continue
        w = works[ck]
        src = "%s %s" % (fx.get("source", ""), fx.get("reason", ""))
        if material_only and not re.search(r"\b[RL]\d+\b|input|material|case", fx.get("source", ""), re.I):
            w.setdefault("ext_diffs", []).append("%s -> %s (%s; not applied: material-only case)" % (fx["field"], fx.get("value", ""), src.strip()[:120]))
            continue
        fld = {"journal": "container", "journal_title": "container", "number": "issue", "page": "pages", "first_author": "first_author",
               "author": "authors", "date": "year"}.get(fx["field"], fx["field"])
        old = w.get(fld, "")
        val = fx.get("value", "")
        if fld == "doi":
            val = U.norm_doi(val) or val
        if isinstance(val, str) and isinstance(old, str) and fld != "first_author" and val.strip() == old.strip():
            continue  # no-op fix (value already present, e.g. filled from Crossref): not logged twice
        if fld == "authors" and isinstance(val, str):
            from ck_parse import split_authors
            val, etal = split_authors(val)
            w["et_al"] = etal
        elif fld == "authors" and isinstance(val, list):
            from ck_parse import split_name
            val = [a if isinstance(a, dict) else split_name(str(a)) for a in val]
        if fld == "first_author":
            from ck_parse import split_name
            nm = split_name(str(val)) or {"literal": str(val)}
            old = C.surname(w)
            w["authors"] = [nm] + list((w.get("authors") or [])[1:])
            fld = "authors"
        else:
            w[fld] = val
        w["provenance"][fx["field"]] = fx.get("source", "agent")
        log.append({"action": "field fix", "where": rid, "before": "%s: %s" % (fx["field"], old if not isinstance(old, list) else len(old)), "after": "%s: %s" % (fx["field"], val if not isinstance(val, list) else len(val)), "reason": "%s (source: %s)" % (fx.get("reason", ""), fx.get("source", "agent"))})
    return works, canon_of, merge_log


def proper_nouns(units):
    prop = set()
    for u in units:
        for m in re.finditer(r"(?<=[a-z,;] )([A-Z][a-z]{2,})", u["text"]):
            prop.add(m.group(1))
    return frozenset(prop)


def rows_csv(rows, cols):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: (v if not isinstance(v, (list, dict)) else str(v)) for k, v in r.items()})
    return buf.getvalue()
