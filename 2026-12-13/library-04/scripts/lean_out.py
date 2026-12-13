#!/usr/bin/env python3
"""Compact output stage of libkit: turns the full products of lib_save.py into a few small text deliverables.

Every fact is written in one place: works, answers, notes, versions, exceptions and evidence rows in result.json;
per-file hashes, sizes, permissions in manifest.csv; every operation in ops_log.csv; paragraph diffs, checked tables
and re-run commands in REPORT.md; replay.py (organize / classify) verifies, replays or rolls back from the two CSV
files. Result blocks are never cut: when a part does not fit, the whole part moves to another delivered file and the move
is listed under `omitted`.
"""
import csv
import json
import os
import re
import shutil

import libcore as C

RESULT_TARGET_ANNOTATE = 32000  # annotate: annotation positions stay in result.json
RESULT_TARGET = 20000  # bytes; above it whole parts move to another delivered file (never cut)


# ---------------------------------------------------------------- small helpers
def drop_empty(d):
    return {k: v for k, v in d.items() if v not in (None, "", [], {}, "null")}


def dumps(o):
    """Readable but small: one line per top-level key, per list item and per second-level key."""
    def one(v):
        return json.dumps(v, ensure_ascii=False, separators=(", ", ": "))

    def val(v, ind):
        pad = " " * ind
        if isinstance(v, dict) and v and ind <= 2 and len(one(v)) > 120:
            return "{\n" + ",\n".join("%s %s: %s" % (pad, one(k), val(x, ind + 1)) for k, x in v.items()) + "}"
        if isinstance(v, list) and v and len(one(v)) > 120 and any(isinstance(x, (dict, list)) for x in v):
            return "[\n" + ",\n".join("%s %s" % (pad, one(x)) for x in v) + "]"
        return one(v)
    return "{\n" + ",\n".join(" %s: %s" % (one(k), val(v, 1)) for k, v in o.items()) + "\n}\n"


def nbytes(o):
    return len(dumps(o).encode("utf-8"))


def clip(t, n):
    t = str(t or "")
    return t if len(t) <= n else t[:n] + " ..."


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


# ---------------------------------------------------------------- blocks (each fact once)
def duplicate_maps(chains):
    same, dup = {}, {}
    for c in chains:
        can = [m for m in c["members"] if m["role"] == "canonical"]
        for m in c["members"]:
            if can and m["role"] in ("duplicate", "duplicate_copy", "alias"):
                if m.get("sha256") and m["sha256"] == can[0].get("sha256"):
                    same[m["file"]] = can[0]["file"]
                else:
                    dup[m["file"]] = m.get("superseded_by") or can[0]["file"]
    return same, dup


class Evidence:
    """One row per distinct (file, page, paragraph, quote); claims and notes cite its id."""

    def __init__(self, vlabel=None, same=None, dup=None, fmap=None):
        self.rows, self.index, self.vlabel, self.fmap = [], {}, vlabel or {}, fmap or {}
        self.same, self.dup = same or {}, dup or {}  # byte-identical copy -> canonical; other duplicate -> canonical

    def add(self, e):
        note, cited = "", e.get("file")
        if e.get("verified") and cited in self.same:  # same bytes: cite the canonical copy at the same place
            can = self.same[cited]
            note = "cited from %s, a byte-identical duplicate of %s" % (cited, can)
            e = dict(e, file=can, path=self.fmap.get(can, {}).get("rel", can), chunk=str(e.get("chunk") or "").replace(
                cited + "-", can + "-", 1))
        elif e.get("verified") and cited in self.dup:
            note = "%s is a duplicate of %s (not byte-identical)" % (cited, self.dup[cited])
        key = (e.get("chunk") or e.get("file"), e.get("quote"))
        if key in self.index:
            return self.index[key]
        eid = "E%d" % (len(self.rows) + 1)
        page = e.get("page")
        label = e.get("page_label")
        loc = [str(e.get("path") or e.get("file") or ""), "p.%s%s" % (page, (" (printed %s)" % label) if label and
                                                                       str(label) != str(page) else "")]
        if e.get("section"):
            loc.append("sec. %s" % str(e["section"])[:60])
        loc.append("para %s" % e.get("paragraph"))
        row = {"id": eid, "file": e.get("file"), "version": self.vlabel.get(e.get("file")), "at": " | ".join(loc),
               "quote": e.get("quote", ""), "note": note}
        if not e.get("verified"):
            row["check"] = "NOT VERIFIED: %s" % e.get("check")
            row["at"] = str(e.get("chunk") or e.get("file") or "")
        elif e.get("check") not in ("exact", "same_file"):
            row["check"] = e.get("check")
        self.index[key] = eid
        self.rows.append(drop_empty(row))
        return eid


def files_block(man, readonly):
    rows = []
    for m in man:
        rows.append(drop_empty({
            "file": m.get("file_id"), "path": m.get("source_path"), "role": m.get("role"),
            "version": m.get("version_label"), "to": "" if readonly else m.get("library_path"),
            "status": "" if m.get("status") in ("copied_verified", "already_present_verified",
                                                "catalogued_read_only") else m.get("status")}))
    return rows


def documents_block(docs, authors_list, year_of, slim):
    out = []
    for d in docs:
        cur = [fe["file"] for fe in d["files"] if (fe.get("role") or "canonical") == "canonical"]
        if slim:
            r = {"doc_id": d.get("doc_id"), "title": d.get("title"), "year": year_of(d.get("year")),
                 "doc_type": d.get("doc_type"), "project": d.get("project"), "access": d.get("access"),
                 "files": [fe["file"] for fe in d["files"]], "current": cur[0] if len(d["files"]) > 1 and cur else "",
                 "conflicts": d.get("field_conflicts"), "notes": d.get("notes")}
        else:
            r = {"doc_id": d.get("doc_id"), "title": d.get("title"), "authors": "; ".join(authors_list(
                d.get("authors"))), "year": year_of(d.get("year")), "doi": d.get("doi"), "venue": d.get("venue"),
                "doc_type": d.get("doc_type"), "project": d.get("project"), "access": d.get("access"),
                "category": d.get("category"), "tags": d.get("tags"),
                "classification_basis": d.get("classification_basis"),
                "files": [fe["file"] for fe in d["files"]], "conflicts": d.get("field_conflicts"), "missing": d.get("missing_fields"), "notes": d.get("notes")}
        out.append(drop_empty(r))
    return out


def versions_block(chains):
    out = []
    for c in chains:
        ms = c["members"]
        if len(ms) < 2:
            continue
        mem = []
        for m in ms:
            rel = m["role"] + (" (by %s)" % m["superseded_by"] if m.get("superseded_by") else "")
            mem.append(drop_empty({"file": m["file"], "role": rel, "version": m["version_label"],
                                   "basis": m["basis"]}))
        diff = []
        for df in c.get("diffs", []):
            if df.get("identical_bytes"):
                diff.append("%s = %s: identical sha256" % (df["from"], df["to"]))
            else:
                diff.append("%s vs %s: text similarity %s; paragraphs +%s -%s ~%s (up to 5 quoted in REPORT.md)" % (
                    df["from"], df["to"], df.get("similarity"), df.get("paragraphs_added"),
                    df.get("paragraphs_removed"), df.get("paragraphs_changed")))
        out.append(drop_empty({"doc_id": c["doc_id"], "members": mem, "diff": diff}))
    return out


def exceptions_block(exceptions, fmap, versions, repairs):
    """Grouped by type; scanner and agent rows on the same file merged; each handling text once per type. Items that
    the versions / index_repairs blocks already describe are pointed to, not repeated."""
    rels = {v.get("rel") for v in fmap.values()}

    def path_of(f):
        f = str(f or "")
        if f in rels:
            return f
        ids = set(re.findall(r"\bF\d+\b", f))
        if len(ids) == 1 and list(ids)[0] in fmap:
            return fmap[list(ids)[0]]["rel"]
        hit = [r for r in rels if r and f and not f.endswith("/") and os.path.basename(r) == os.path.basename(f)]
        return hit[0] if len(hit) == 1 else f

    def norm(t):
        t = str(t or "other")
        return "access_restricted" if re.search(r"access|restrict|withh|confiden|embargo", t, re.I) else t
    secondary = {fmap[m["file"]]["rel"] for v in versions for m in v["members"]
                 if m["file"] in fmap and not m["role"].startswith("canonical")}
    refs = {str(r.get("ref")) for r in repairs}
    merged, in_versions, in_repairs = {}, [], []
    for e in exceptions:
        p, typ = path_of(e.get("file")), norm(e.get("type"))
        if re.search(r"duplic|supersed", typ, re.I):
            named = [q for q in [p] + [fmap[i]["rel"] for i in re.findall(r"\bF\d+\b", str(e.get("file"))) if i in fmap]
                     if q in secondary]
            if named:
                in_versions += [q for q in dict.fromkeys(named) if q not in in_versions]
                continue
        if e.get("source") == "index check" and str(e.get("file")) in refs:
            if str(e.get("file")) not in in_repairs:
                in_repairs.append(str(e.get("file")))
            continue
        x = merged.setdefault((typ, p), {"file": p, "details": [], "handling": []})
        for k in ("detail", "handling"):
            v = str(e.get(k) or "").strip()
            lst = x["details" if k == "detail" else "handling"]
            if v and v not in lst:
                lst.append(v)
    groups = {}
    for (typ, _), x in merged.items():
        groups.setdefault(typ, []).append(x)
    out = []
    for typ, xs in groups.items():
        common = set(xs[0]["handling"])
        for x in xs[1:]:
            common &= set(x["handling"])
        g = {"type": typ, "handling": " / ".join(h for h in xs[0]["handling"] if h in common), "items": []}
        for x in xs:
            g["items"].append(drop_empty({"file": x["file"], "detail": " / ".join(x["details"]),
                                          "handling": " / ".join(h for h in x["handling"] if h not in common)}))
        out.append(drop_empty(g))
    if in_versions:
        out.append({"type": "duplicate_or_superseded", "see": "versions", "files": in_versions})
    if in_repairs:
        out.append({"type": "broken_reference", "see": "index_repairs", "files": in_repairs})
    return out


def answers_block(answers, ev, fmap, by_chunk):
    out, filters = [], []
    for a in answers:
        cl = []
        for c in a.get("claims", []):
            cl.append(drop_empty({"text": c.get("text"), "evidence": [ev.add(e) for e in c.get("evidence", [])]}))
        exc = []
        for x in a.get("excluded") or []:
            if isinstance(x, dict):
                fid = str(x.get("file") or x.get("chunk") or "").split("-p")[0]
                exc.append(drop_empty({"what": str(x.get("chunk") or x.get("file") or ""), "path": fmap.get(
                    fid, {}).get("rel"), "reason": x.get("reason")}))
            elif x:
                exc.append(str(x))
        r = {"id": a.get("id"), "question": a.get("question"), "status": a.get("status"),
             "status_in_contract_terms": a.get("status_in_contract_terms"), "answer": a.get("answer"),
             "claims": cl, "confidence": a.get("confidence"), "checked": a.get("checked"),
             "uncertainty": a.get("uncertainty")}
        if r["status_in_contract_terms"] == r["status"]:
            r["status_in_contract_terms"] = ""
        out.append(drop_empty(r))
        if a.get("filters") or exc:
            filters.append(drop_empty({"id": a.get("id"), "filters": a.get("filters"), "excluded": exc}))
    return out, filters


def annotations_block(ann):
    out = []
    for r in ann:
        chk = str(r.get("anchor_check") or "")
        if r.get("duplicate_of"):  # the same mark in a copy of the file: position only, content under duplicate_of
            out.append(drop_empty({"id": r.get("annotation_id"), "file": r.get("file"), "page": r.get("page"),
                                   "rect":r.get("rect"),"subject":r.get("pdf_subject"),"native_nm":r.get("pdf_nm"),"duplicate_of":r.get("duplicate_of")}))
            continue
        out.append(drop_empty({
            "id": r.get("annotation_id"), "file": r.get("file"), "page": r.get("page"), "type": r.get("type"),
            "color":r.get("color"),"rect":r.get("rect"),"subject":r.get("pdf_subject"),"native_nm":r.get("pdf_nm"),"text":r.get("anchored_text"),
            "comment": r.get("content"), "near_text": "" if r.get("anchored_text") else r.get("near_text"),
            "author": r.get("author"), "created": r.get("created"), "section": r.get("section"),
            "meaning": r.get("meaning"), "tags": r.get("tags"), "anchor_fix": r.get("anchor_fix"),
            "duplicate_of": r.get("duplicate_of"), "anchor_check": "" if chk == "text found in its file" else chk,
            "chunk": r.get("chunk"), "position": r.get("position"), "version_check": r.get("version_check"),
            "current_version_nearest_text": r.get("version_nearest_text")}))
    return out


def notes_block(notes, ev):
    out, links = [], []
    for n in notes:
        out.append(drop_empty({"id": n.get("note_id"), "kind": n.get("kind"), "text": n.get("text"),
                               "from_annotations": n.get("from_annotations"),
                               "evidence": [ev.add(e) for e in n.get("evidence", [])], "tags": n.get("tags")}))
        for l in n.get("links") or []:
            if isinstance(l, dict):
                links.append(drop_empty({"from": n.get("note_id"), **l}))
    return out, links


# ---------------------------------------------------------------- output_contract mapping (one owner per block)
def rules(mode):
    qa = mode in ("search", "qa")
    ann = mode == "annotate"
    R = [("status", r"status|状态"),
         ("archive", r"archiv|归档|package"),
         ("renames", r"renam|命名|naming|new_?name|file_?name"),
         ("filters", r"filter|过滤|筛选|条件|exclu|排除"),
         ("uncertainty", r"uncertain|不确定|confidence|置信|limit|caveat"),
         ("exceptions", r"fail|exception|error|skip|conflict|issue|unresolved|失败|异常|跳过|冲突|无权限|无法|"
                        r"问题(?:记录|清单|项)|缺失"),
         ("index_repairs", r"repair|修复|index|索引|recover|恢复")]
    if ann:
        R.insert(0, ("search_index", r"search.?index|retrieval.?index|note.?index|检索入口|检索索引|笔记索引|入库|"
                                      r"knowledge.?base|知识库|entry.?points?"))
        R += [("annotations", r"annot|批注|标注|highlight|高亮"),
              ("versions", r"version|版本|supersed|dup|重复|去重"),
              ("links", r"link|关联|relation|graph|图谱"),
              ("retrieval", r"retriev|检索|search|self.?check|findab|验证|查找"),
              ("notes", r"note|笔记|沉淀|knowledge|知识|card")]
    if qa:
        R += [("answers", r"answer|回答|答案|问答|hits?(?![a-z])|命中|search_?result"),
              ("evidence", r"evidence|证据|quote|原文|locat|定位|citation|引用|回链|back.?link|source|来源|provenance"),
              ("answers", r"question|query|queries|search|检索|问题|results?|结果")]
    R += [("versions", r"version|版本|chain|supersed|替代|diff|差异|dup|alias|重复|去重|别名"),
          ("operations", r"evidence|证据|hash|哈希|check.?sum|log|日志|操作|operation|provenance|来源|change|变更|"
                         r"audit|record|记录|权限|permission|rollback|回滚|step|步骤"),
          ("classification", r"classif|分类|tag|标签|categor|类别"),
          ("documents", r"metadata|元数据|field|字段|bibliograph"),
          ("files" if ann or qa else "tree", r"tree|目录|director|structure|结构|layout|hierarch"),
          ("files", r"inventory|files?|文件|清单|manifest|catalog"),
          ("answers", r"answer|question|query|问答|回答|检索"),
          ("documents", r"document|资料|library|results?|结果|deliverable|knowledge|知识")]
    return R


def hits_of(text, mode, have):
    out = []
    for b, rx in rules(mode):
        if b in have and b not in out and re.search(rx, text, re.I):
            out.append(b)
    return out


def map_contract(contract, skey, status, summary, blocks, mode):
    """Return (ordered result keys, leftover block names). Each block is written under exactly one key; another key
    that asks for the same block gets a pointer with the item ids."""
    have = {b for b, v in blocks.items() if v not in (None, "", [], {})} | {"status"}
    keys = [k for k in contract if k != "case_id"]
    prim, sec = {}, {}
    for k in keys:
        if k == skey or re.search(r"status$|状态$", str(k), re.I):
            prim[k] = "status"
            continue
        if re.search(r"^(?:summary|摘要|概述|总结)$", str(k), re.I):
            prim[k] = "summary"
            continue
        desc = contract[k]
        desc = desc if isinstance(desc, str) else json.dumps(desc, ensure_ascii=False)
        hk = [b for b in hits_of(str(k), mode, have) if b != "status"]
        hd = [b for b in hits_of(desc, mode, have) if b != "status"]
        order = hk + [b for b in hd if b not in hk]
        prim[k] = order[0] if order else None
        sec[k] = order[1:]
    owner = {}
    for k in keys:
        if prim[k] and prim[k] not in ("status", "summary") and prim[k] not in owner:
            owner[prim[k]] = k
    attach = {k: [] for k in keys}
    for k in keys:
        for b in sec.get(k, []):
            if mode in ("search", "qa", "annotate") and b in ("operations", "documents"):
                continue  # top-level in read-only modes
            if b not in owner and prim[k]:
                owner[b] = k
                attach[k].append(b)
    result = {}
    for k in keys:
        b = prim[k]
        if b == "status":
            result[k] = status
        elif b == "summary":
            result[k] = summary
        elif b is None:
            result[k] = {"see": sorted({owner.get(x, x) for x in have if x != "status"}),
                         "note": "no separate block for this key; the listed keys hold the content"}
        elif owner[b] == k:
            result[k] = {x: blocks[x] for x in [b] + attach[k]} if attach[k] else blocks[b]
        else:
            result[k] = drop_empty({"see": owner[b], "block": b, "items": ids_in(blocks[b])})
    return result, [b for b in blocks if b in have and b not in owner], owner


def ids_in(v):
    if not isinstance(v, list):
        return ""
    out = []
    for x in v:
        if isinstance(x, dict):
            i = x.get("id") or x.get("doc_id") or x.get("file") or x.get("type") or x.get("ref")
            if i and i not in out:
                out.append(i)
    return out[:40]


# ---------------------------------------------------------------- REPORT.md, replay.py
REPLAY = r'''#!/usr/bin/env python3
"""Verify, replay or undo this run from manifest.csv + ops_log.csv (both next to this file). Sources are never changed.
python3 replay.py verify   [--input /input] [--root ROOT]   hash every source and every organized copy
python3 replay.py replay   [--input /input] --root NEW_DIR  redo every copy of ops_log.csv into NEW_DIR, then verify
python3 replay.py rollback [--root ROOT]                    remove the copies listed in ops_log.csv (asks first)
"""
import argparse, csv, hashlib, io, os, zipfile
H = os.path.dirname(os.path.abspath(__file__))
p = argparse.ArgumentParser()
p.add_argument("cmd", choices=["verify", "replay", "rollback"])
p.add_argument("--input", default=%(inp)r)
p.add_argument("--root", default=%(root)r)
p.add_argument("--yes", action="store_true")
a = p.parse_args()
man = list(csv.DictReader(open(os.path.join(H, "manifest.csv"), encoding="utf-8")))
ops = [r for r in csv.DictReader(open(os.path.join(H, "ops_log.csv"), encoding="utf-8"))
       if r["op"].startswith("copy_") and r["status"] == "ok"]


def data(rel):
    if "!" not in rel:
        return open(os.path.join(a.input, rel), "rb").read()
    arc, mem = rel.split("!", 1)
    return zipfile.ZipFile(os.path.join(a.input, arc)).read(mem)


def sha(b):
    return hashlib.sha256(b).hexdigest()


if a.cmd == "rollback":
    if not a.yes and input("remove %%d copies under %%s? [y/N] " %% (len(ops), a.root)).lower() != "y":
        raise SystemExit("nothing removed")
    for r in reversed(ops):
        f = os.path.join(a.root, r["dst"])
        if os.path.exists(f):
            os.remove(f)
    print("rollback done: %%d copies" %% len(ops))
else:
    if a.cmd == "replay":
        for r in ops:
            f = os.path.join(a.root, r["dst"])
            os.makedirs(os.path.dirname(f), exist_ok=True)
            if os.path.exists(f):
                raise SystemExit("refusing to overwrite " + f)
            open(f, "wb").write(data(r["src"]))
    bad = 0
    for m in man:
        if not m["sha256"] or m["source_path"].startswith("case.json#"):
            continue
        try:
            if sha(data(m["source_path"])) != m["sha256"]:
                bad += 1
                print("SOURCE DIFFERS", m["source_path"])
        except Exception as e:
            bad += 1
            print("SOURCE UNREADABLE", m["source_path"], e)
        if m["library_path"]:
            f = os.path.join(a.root, m["library_path"])
            if not os.path.exists(f) or sha(open(f, "rb").read()) != m["sha256"]:
                bad += 1
                print("COPY MISSING OR DIFFERENT", m["library_path"])
    print("OK: all hashes match" if not bad else "%%d problem(s)" %% bad)
'''


def report(x, result_keys, omitted, moved_tables):
    inv, mode, readonly = x["inv"], x["mode"], x["readonly"]
    R = ["# Library report: %s\n" % inv["case_id"], "Status: **%s**%s\n" % (
        x["status"], (" - " + "; ".join(x["reasons"])) if x["reasons"] else ""), x["summary"] + "\n",
        "## Where things are",
        "- `result.json`: " + ", ".join("`%s`" % k for k in result_keys),
        "- `manifest.csv`: every input file with sha256, size, permissions, role, version" + (
            "" if readonly else ", target path") + ", metadata and field sources per work",
        "- `ops_log.csv`: every operation with source/target sha256 and status"]
    if not readonly:
        R.append("- `replay.py`: `python3 replay.py verify | replay --root NEW_DIR | rollback` (reads the two CSV files)")
    else:
        R.append("- Verify sources: `python3 -c \"import csv,hashlib;[print(r['source_path'], hashlib.sha256(open('"
                 + inv["input_root"] + "/'+r['source_path'],'rb').read()).hexdigest()==r['sha256']) for r in "
                 "csv.DictReader(open('manifest.csv',encoding='utf-8')) if r['sha256'] and '!' not in r['source_path'] "
                 "and '#' not in r['source_path']]\"`")
    R.append("- Sources under %s were opened read-only. Kit: %s, mode %s." % (inv["input_root"], C.KIT_VERSION, mode))
    if not readonly:
        R += ["\n## Organized tree (in %s; the copied binaries are not repeated in the output)" % x["tree_root"], "```"]
        R += x["tree_lines"] + ["```", "Rules: layout `%s`, naming `%s` (%s)" % (x["layout"], x["naming"],
                                                                              x["rules_source"] or "default")]
        if x.get("archive"):
            R.append("Archive: %s" % "; ".join("%s: %s" % kv for kv in x["archive"].items()))
    body = []
    for c in x["chains"]:
        for df in c.get("diffs", []):
            for ch in df.get("changes", [])[:5]:
                body.append("- %s %s->%s %s: «%s» -> «%s»" % (c["doc_id"], df["from"], df["to"], ch["op"], clip(
                    ch["old"], 160), clip(ch["new"], 160)) + ((" [%s]" % clip(ch["word_diff"], 160)) if ch.get(
                        "word_diff") else ""))
    if body:
        R += ["\n## What changed between versions (first 5 paragraph changes per pair; long text shortened with ...)"] + body
    ok = [r for r in x["repairs"] if r["status_before"] == "found"]
    if ok:
        R += ["\n## Index references that resolve", "; ".join("%s: %s -> %s" % (r["src"], r["ref"], r.get(
            "target_file")) for r in ok)]
    rec = x["recon"]
    if rec:
        good = sum(1 for r in rec if r["status"] == "match")
        blank = sum(1 for r in rec if r["status"] == "missing_in_both")
        rest = [r for r in rec if r["status"] not in ("match", "missing_in_both")]
        R += ["\n## Metadata table vs final record (%d fields match, %d empty on both sides; the others)" % (good, blank),
              "| row | doc | field | table | final | result |", "|---|---|---|---|---|---|"]
        for r in rest:
            R.append("| %s | %s | %s | %s | %s | %s |" % tuple(clip(str(v).replace("|", "/"), 120) for v in (
                r["row"], r["doc_id"], r["field"], r["table_value"], r["final_value"], r["status"])))
    for title, lines in moved_tables:
        R += ["\n## " + title] + lines
    R.append("\n## Not delivered or moved")
    R += ["- %s: %s" % (o["what"], o["where"]) for o in omitted]
    return "\n".join(R) + "\n"


# ---------------------------------------------------------------- entry point
def build(x):
    """x: dict prepared by lib_save.py (see there). Writes the deliverables into x['out']; returns file names."""
    out, inv, mode, readonly = x["out"], x["inv"], x["mode"], x["readonly"]
    fmap = x["fmap"]
    ev = Evidence({m["file"]: ", ".join(v for v in (m["version_label"], m["role"]) if v) for c in x["chains"]
                   if len(c["members"]) > 1 for m in c["members"]}, *duplicate_maps(x["chains"]), fmap)
    answers, filters = answers_block(x["answers"], ev, fmap, None)
    notes, links = notes_block(x["notes"], ev)
    hc = inv.get("hash_checks", [])
    hbad = [h for h in hc if str(h.get("status")).lower() != "match"]
    counts = {}
    for r in x["ops"]:
        counts[r["op"]] = counts.get(r["op"], 0) + 1
    blocks = {
        "answers": answers, "filters": filters,
        "documents": documents_block(x["docs"], x["authors_list"], x["year_of"], readonly),
        "versions": versions_block(x["chains"]),
        "annotations": annotations_block(x["annotations"]), "notes": notes, "links": links,
        "retrieval": x["selfcheck"],
        "classification": None, "tree": None,
        "files": files_block(x["manifest"], readonly),
        "renames": None,
        "exceptions": None,
        "index_repairs": [drop_empty({k: r.get(k) for k in ("src", "ref", "action", "target_file", "basis")} | {
            "new_path": "" if readonly else r.get("new_path")}) for r in x["repairs"] if r["status_before"] != "found"],
        "operations": drop_empty({
            "log": "ops_log.csv (%d operations: %s)" % (len(x["ops"]), ", ".join("%s %d" % kv for kv in counts.items())),
            "hashes": "manifest.csv sha256 column; %d %s" % (x["n_hashed"], "source file(s) hashed" if readonly else
                                                              "copied file(s) re-hashed after copy"),
            "recorded_hash_checks": ("%d recorded hash(es) compared, %d differ" % (len(hc), len(hbad))) if hc else "",
            "permissions_and_sources": "manifest.csv permissions / readable / source_path columns",
            "sources": "opened read-only; the kit writes only to its work and output folders", "verify_replay_rollback": "" if readonly else "replay.py"}),
        "archive": x.get("archive") if mode == "organize" else None,
        "evidence": ev.rows,
        "search_index": None,
    }
    if mode == "annotate":
        ni = {}
        try:
            ni = json.load(open(os.path.join(x["products"], "notes_index.json"), encoding="utf-8"))
        except Exception:
            pass
        by_kind, by_type = {}, {}
        for n in x["notes"]:
            by_kind.setdefault(str(n.get("kind") or "note"), []).append(n.get("note_id"))
        for r in x["annotations"]:
            if not r.get("duplicate_of"):
                by_type.setdefault(str(r.get("type") or "mark"), []).append(r.get("annotation_id"))
        if ni or by_kind:
            blocks["search_index"] = drop_empty({
                "files": "notes_index.json (tag, document, kind, annotation type -> note/annotation ids), notes.md",
                "by_tag": ni.get("by_tag"), "by_document": ni.get("by_document"), "by_kind": by_kind,
                "by_annotation_type": by_type,
                "query": "python3 /skills/weekly-skill/scripts/lib_find.py notes \"words\" [--tag T] [--doc D01] "
                         "[--kind finding]  (BM25 over note text + tags; filters narrow the pool)",
                "recall_policy": "a question is checked against the notes its answer cites; a cited note the keyword "
                                 "search misses is a recall gap (add a tag); a keyword hit the answer does not cite is "
                                 "a false match and is not reported as an answer"})
    blocks["operations"]["rerun"] = [
        "python3 /skills/weekly-skill/scripts/lib_open.py --mode %s" % mode,
        "python3 /skills/weekly-skill/scripts/lib_save.py   # rebuilds every output from /app/work/plan.json",
        "sha256sum the inputs and compare with manifest.csv"]
    blocks["exceptions"] = exceptions_block(x["exceptions"], fmap, blocks["versions"], x["repairs"])
    if mode == "classify":
        blocks["classification"] = [drop_empty({"doc_id": d.get("doc_id"), "category": d.get("category"), "tags":
                                                d.get("tags"), "basis": d.get("classification_basis")})
                                    for d in x["docs"]]
        for d in blocks["documents"]:
            for k in ("category", "tags", "classification_basis"):
                d.pop(k, None)
        if x.get("tag_synonyms"):
            blocks["classification"].append({"tag_synonyms_merged": x["tag_synonyms"]})
        blocks["renames"] = {"rule": x["naming"], "map": [drop_empty({"file": f["file"], "from": f["path"], "to":
                                                                     f.get("to")}) for f in blocks["files"]
                                                          if f.get("to") and not str(f.get("role")).startswith(
                                                              "support")]}
        moved = {r["file"] for r in blocks["renames"]["map"]}
        for f in blocks["files"]:
            if f.get("file") in moved:
                f.pop("to", None)
                f.pop("path", None)
    if not readonly and any(re.search(r"tree|目录|director|hierarch", str(k), re.I) for k in x["contract"]):
        tree = {}
        for m in x["manifest"]:
            if m.get("library_path"):
                d, n = os.path.split(m["library_path"])
                tree.setdefault(d, []).append("%s %s" % (m.get("file_id"), n))
        for f in blocks["files"]:
            f.pop("to", None)
        blocks["tree"] = tree
    unc = [{"answer": a["id"], "uncertainty": a.pop("uncertainty")} for a in answers if a.get("uncertainty")]
    unc += [{"question": q["id"], "text": q.get("text"), "status": "not answered in this run"} for q in x["unanswered"]]
    ocr = sorted({e["file"] for e in x["exceptions"] if e.get("type") == "ocr_used"})
    if ocr:
        unc.append({"ocr": "text read by OCR, lower confidence: " + ", ".join(map(str, ocr))})
    miss = ["%s: %s" % (d.get("doc_id"), ", ".join(d["missing_fields"])) for d in x["docs"] if d.get("missing_fields")]
    if miss and readonly:
        unc.append({"fields_without_a_source": "; ".join(miss)})
    blocks["uncertainty"] = unc or "none identified beyond the items under exceptions"

    omitted = [
        {"what": ("organized copies and archive zip" if mode == "organize" else "organized copies") if not readonly
         else "source files",
         "where": ("run workspace %s only (hashes in manifest.csv; recreate the copies with replay.py)" % x["tree_root"])
         if not readonly else "not copied (read-only task); hashes in manifest.csv"},
        {"what": "per-file sha256, size, permissions; authors, DOI, venue, category, tags and field sources per "
                 "work", "where": "manifest.csv"},
        {"what": "first 5 paragraph changes per version pair (long text shortened), matching index references, metadata "
                 "comparison", "where": "REPORT.md"},
        {"what": "agent plan, full kit tables", "where": "run workspace %s only (not delivered)" % x["products"]}]
    moved_tables, extra_files = [], []
    contract, skey = x["contract"], x["skey"]

    def assemble():
        res = {"case_id": inv["case_id"], "status": x["status"], "status_reasons": x["reasons"], "summary": x["summary"]}
        mapped, left, _ = map_contract(contract, skey, x["status"], x["summary"], blocks, mode)
        res.update(mapped)
        for b in left:
            res[b if b not in res else "kit_" + b] = blocks[b]
        res["checks"] = drop_empty({k: v for k, v in x["checks"].items() if v not in ([],)})
        res["omitted"] = omitted
        res["artifacts"] = ["result.json", "REPORT.md", "manifest.csv", "ops_log.csv"] + (
            [] if readonly else ["replay.py"]) + extra_files
        res["method"] = "%s: duplicates/versions by sha256 and text similarity; metadata with per-field sources; %s; " \
            "quotes matched against the extracted text" % (C.KIT_VERSION, "sources read only, hashed" if readonly else
                                                           "copies only, hash-verified")
        return res

    def files_moved():
        blocks["files"] = {"see": "manifest.csv", "count": len(x["manifest"])}
        omitted.append({"what": "file list", "where": "manifest.csv"})

    def ann_moved():
        cols = ["id", "file", "page", "type", "color", "rect", "text", "comment", "near_text", "author", "created",
                "section", "meaning", "tags", "anchor_fix", "duplicate_of", "anchor_check"]
        write_csv(os.path.join(out, "annotations.csv"), cols, blocks["annotations"])
        extra_files.append("annotations.csv")
        blocks["annotations"] = [drop_empty({k: r.get(k) for k in ("id", "file", "page", "type", "color", "rect",
                                                                   "text", "comment", "meaning", "duplicate_of",
                                                                   "version_check")}) for r in blocks["annotations"]]
        omitted.append({"what": "annotation author, date, tags, section", "where": "annotations.csv"})

    def evid_moved():
        write_csv(os.path.join(out, "evidence.csv"), ["id", "file", "version", "at", "quote", "note", "check"], ev.rows)
        extra_files.append("evidence.csv")
        blocks["evidence"] = {"see": "evidence.csv", "rows": len(ev.rows),
                              "note": "every evidence id cited here is a row there: file, page, paragraph, verbatim quote"}
        omitted.append({"what": "evidence quotes", "where": "evidence.csv"})

    def exc_moved():
        lines = []
        for g in blocks["exceptions"]:
            for it in g.get("items") or [{"file": ", ".join(g.get("files", [])), "detail": "see " + str(g.get("see"))}]:
                lines.append("- %s: %s - %s (%s)" % (g["type"], it.get("file"), it.get("detail", ""), it.get(
                    "handling") or g.get("handling", "")))
        blocks["exceptions"] = [drop_empty({"type": g["type"], "see": g.get("see"), "files": g.get("files") or [
            it.get("file") for it in g["items"]], "handling": g.get("handling")}) for g in blocks["exceptions"]]
        moved_tables.append(("Exception details", lines))
        omitted.append({"what": "exception details", "where": "REPORT.md"})

    stages = []
    if readonly:
        stages = [files_moved, evid_moved if ev.rows else None, exc_moved if len(blocks["exceptions"]) > 3 else None,
                  ann_moved if x["annotations"] else None] if mode == "annotate" else [
            files_moved, exc_moved if len(blocks["exceptions"]) > 3 else None,
            ann_moved if x["annotations"] else None, evid_moved if ev.rows else None]
    else:
        stages = [files_moved if mode != "classify" else None, exc_moved, evid_moved if ev.rows else None]
    for st in [None] + stages:
        if st:
            st()
        res = assemble()
        if nbytes(res) <= (RESULT_TARGET_ANNOTATE if mode == "annotate" else RESULT_TARGET):
            break
    # manifest: one row per input file, metadata with field sources per work
    cols = ["file_id", "doc_id", "source_path", "library_path", "status", "role", "version_label", "superseded_by",
            "sha256", "size", "kind", "permissions", "readable"]
    man = [dict(m) for m in x["manifest"]]
    if readonly:
        cols = [c for c in cols if c != "library_path"]
    meta = ["title", "authors", "year", "doi", "venue", "doc_type", "project", "category", "tags", "missing_fields",
            "field_sources"]
    cols += meta + ["version_basis"]
    lead = {}
    for m in man:  # metadata once per work: on its canonical row (else its first row)
        d = m.get("doc_id")
        if d and (d not in lead or (m.get("role") == "canonical" and lead[d].get("role") != "canonical")):
            lead[d] = m
    for m in man:
        if lead.get(m.get("doc_id")) is not m:
            for k in meta:
                m[k] = ""
    for m in man:
        if m.get("field_sources"):
            try:
                m["field_sources"] = "; ".join("%s: %s" % kv for kv in json.loads(m["field_sources"]).items())
            except Exception:
                pass
    write_csv(os.path.join(out, "manifest.csv"), cols, man)
    if mode == "annotate":
        for fn in ("notes.md", "notes_index.json"):
            src = os.path.join(x["products"], fn)
            if os.path.exists(src) and not os.path.exists(os.path.join(out, fn)):
                shutil.copy2(src, os.path.join(out, fn))
                extra_files.append(fn)
    named, absent = named_by_case(inv, x["products"])
    own = {"manifest.csv", "ops_log.csv", "REPORT.md"}
    for n in named:
        if n not in own and not os.path.exists(os.path.join(out, n)):
            shutil.copy2(os.path.join(x["products"], n), os.path.join(out, n))
            extra_files.append(n)
            omitted.append({"what": n, "where": "delivered as a full file because the case names it"})
    if re.search(r"\.zip\b|zip (?:file|package)|压缩包", json.dumps(contract, ensure_ascii=False), re.I) and x.get(
            "archive_zip") and os.path.exists(x["archive_zip"]):
        shutil.copy2(x["archive_zip"], out)
        extra_files.append(os.path.basename(x["archive_zip"]))
        omitted.append({"what": extra_files[-1], "where": "delivered because the output contract asks for it"})
    if not readonly and re.search(r"output/\w+/", json.dumps(contract, ensure_ascii=False)) and os.path.isdir(
            os.path.join(x["tree_root"], "library")):
        shutil.copytree(os.path.join(x["tree_root"], "library"), os.path.join(out, "library"), dirs_exist_ok=True)
        extra_files.append("library/")
        omitted[0] = {"what": "archive zip", "where": "run workspace only; the organized copies are delivered in "
                      "library/ because the output contract names a folder"}
    if named or extra_files:
        res = assemble()
    write_csv(os.path.join(out, "ops_log.csv"), ["op_id", "time", "op", "src", "dst", "sha256_src", "sha256_dst",
                                                 "status", "reason"], x["ops"])
    if not readonly:
        with open(os.path.join(out, "replay.py"), "w", encoding="utf-8") as fh:
            fh.write(REPLAY % {"inp": inv["input_root"], "root": x["tree_root"]})
    rk = [k for k in res if k not in ("case_id", "status", "checks", "omitted", "artifacts", "method", "summary", "status_reasons")]
    with open(os.path.join(out, "REPORT.md"), "w", encoding="utf-8") as fh:
        fh.write(report(x, rk, omitted, moved_tables))
    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as fh:
        fh.write(dumps(res))
    return res["artifacts"], absent


def named_by_case(inv, products):
    """File names the case's output_contract / instruction asks for (the contract wins over the compact set):
    (in the full products, named by the contract but not produced)."""
    rx = r"[A-Za-z0-9_\-]+\.(?:csv|json|md|txt|sh|py)\b"
    inputs = {os.path.basename(str(f.get("rel"))) for f in inv["files"]} | {"result.json", "case.json", "task.md"}
    have = {f for f in os.listdir(products) if os.path.isfile(os.path.join(products, f))}
    con = set(re.findall(rx, json.dumps(inv.get("contract") or {}, ensure_ascii=False))) - inputs
    ins = set(re.findall(rx, str(inv.get("instruction") or ""))) - inputs
    return sorted((con | ins) & have), sorted(con - have)
