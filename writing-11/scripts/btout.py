"""btout.py: assembly of the final deliverables (md/docx/html/csv, QA report, result.json) for bt.py.

Split out of bt.py (behaviour unchanged) so that no skill file exceeds 40 KB. Not a CLI.
"""
import argparse
import csv
import io
import datetime as _dt
import json
import os
import re
import select
import sys
import time
from collections import Counter, OrderedDict
from pathlib import Path

sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave __pycache__ in it
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import btcore  # noqa: E402
import btio  # noqa: E402
import btrender  # noqa: E402
from btbase import *  # noqa: E402,F401,F403


def glossary_blocks(st, a):
    gl, _ = load_glossary(st, a)
    if not gl:
        return []
    rows = [["Source term", "Locked target", "Basis"]] + [[g["source"], " | ".join(g["targets"]), g.get("note") or ""]
                                                          for g in gl]
    return [("h2", "Glossary / \u672f\u8bed\u8868"), ("table", (rows, [4000, 4000, 7000]))]


def tidy_target(t):
    """Deliverable cosmetics only (checks run on the raw text): [[5]] -> [5] (extraction artefact)."""
    if not t:
        return t
    return re.sub(r"\[\[([0-9,\s\u2013\u2014-]+)\]\]", r"[\1]", t)


def ext_ids(st):
    """Deliverables carry only ids that exist in the source material. A synthesized section heading is tracked
    internally as 'SEC-<pid>'; outside the work dir it is shown under the real id of the paragraph it precedes
    (<pid>). Only the exact synthetic ids are rewritten, so text such as 'SEC-MALS' is never touched."""
    ids = sorted((p["pid"][4:] for p in st.get("paras", []) if p.get("synthetic") and p["pid"].startswith("SEC-")),
                 key=len, reverse=True)
    if not ids:
        return lambda s: s
    rx = re.compile(r"(?<![A-Za-z0-9_-])SEC-(%s)(?![A-Za-z0-9_])" % "|".join(re.escape(i) for i in ids))
    return lambda s: rx.sub(r"\1", s) if isinstance(s, str) else s


# ================================================================ assemble

def write_qa(a, st, issues, hits, facts, gl, conflicts, versions):
    s = summarize(issues)
    term_stats = OrderedDict()
    for uid, term, ok in hits:
        d = term_stats.setdefault(term, {"occurrences": 0, "compliant": 0, "units": []})
        d["occurrences"] += 1
        d["compliant"] += int(ok)
        if not ok:
            d["units"].append(uid)
    qa = {"summary": s, "issues": issues, "glossary_conflicts": conflicts, "term_stats": term_stats,
          "facts_checked": Counter(f["kind"] for f in facts), "generated": now()}
    atomic_write(wpath(a, "qa_last.json"), json.dumps(qa, ensure_ascii=False, indent=1))
    return qa, term_stats


def similar_note(a, b):
    import difflib
    a, b = (re.sub(r"\W+", "", x.lower()) for x in (a, b))
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() > 0.7


def now():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def join_units(texts, lang):
    texts = [t for t in texts if t and t.strip() and t.strip() != "="]
    if lang == "zh":
        return "".join(t.strip() for t in texts)
    return " ".join(t.strip() for t in texts)


def md_escape_cell(s):
    return (s or "").replace("|", "\\|").replace("\n", "<br>")


def split_table(text):
    """'Table 1 caption' / 'a | b' rows / 'note' -> (lines before, padded cell rows or None, lines after).
    A table unit often carries its caption (and notes) as plain lines around the '|' rows."""
    rows = [r for r in (text or "").strip().split("\n") if r.strip()]
    piped = [i for i, r in enumerate(rows) if "|" in r]
    if not piped or any("|" not in r for r in rows[piped[0]:piped[-1] + 1]):
        return rows, None, []
    body = [r.strip() for r in rows[piped[0]:piped[-1] + 1]]
    # Markdown-style rows ('| a | b |' on every row) carry one outer pipe at each end. Otherwise a leading or
    # trailing pipe is an empty cell: a row-spanned label left blank (' | k | 21') must stay in column 2,
    # not shift left under the wrong header.
    md_style = all(r.startswith("|") and r.endswith("|") and len(r) > 1 for r in body)
    cells = [[c.strip() for c in (r[1:-1] if md_style else r).split("|")] for r in body]
    n = max(len(c) for c in cells)
    if len(cells) > 2 and len(cells[0]) < n and len(cells[1]) < n and len(cells[0]) - 1 + len(cells[1]) == n \
            and not any(re.fullmatch(r"[-\u2212+]?[\d.,]+%?", c) for c in cells[1]):
        # a flattened two-row header (Value / A | B): the last header cell spans the sub-labels
        top = cells[0][-1]
        fmt = "%s\uff08%s\uff09" if re.search(r"[\u4e00-\u9fff]", top + "".join(cells[1])) else "%s (%s)"
        cells = [cells[0][:-1] + [fmt % (top, x) if top else x for x in cells[1]]] + cells[2:]
    return rows[:piped[0]], [c + [""] * (n - len(c)) for c in cells], rows[piped[-1] + 1:]


def table_md(text):
    before, cells, after = split_table(text)
    if not cells:
        return "```\n" + text.strip() + "\n```"
    n = len(cells[0])
    out = ["*%s*\n" % b for b in before]
    out += ["| " + " | ".join(md_escape_cell(x) for x in cells[0]) + " |", "|" + "---|" * n]
    out += ["| " + " | ".join(md_escape_cell(x) for x in c) + " |" for c in cells[1:]]
    out += ["\n" + x for x in after]
    return "\n".join(out)


def table_pair_md(src, tgt):
    """Row-aligned view of a table unit: each source row followed by its target row, cell by cell, so a reviewer
    can compare cells without reading the ' / '-joined lines. Falls back to nothing if either side is not a table."""
    try:
        _, sc, _ = split_table(src)
        _, tc, _ = split_table(tgt)
    except Exception:
        return ""
    if not sc or not tc:
        return ""
    n = max(len(sc[0]), len(tc[0]))
    out = ["", "  | row | side | " + " | ".join("c%d" % (i + 1) for i in range(n)) + " |",
           "  |---|---|" + "---|" * n]
    for i in range(max(len(sc), len(tc))):
        for side, rows in (("S", sc), ("T", tc)):
            r = rows[i] if i < len(rows) else []
            out.append("  | %d | %s | " % (i + 1, side) + " | ".join(md_escape_cell(x) for x in (r + [""] * (n - len(r)))) + " |")
    if len(sc) != len(tc) or len(sc[0]) != len(tc[0]):
        out.append("  - TABLE SHAPE: source %dx%d vs target %dx%d" % (len(sc), len(sc[0]), len(tc), len(tc[0])))
    return "\n".join(out) + "\n"


def assemble(a, st, final=False, versions=None):
    if versions is None:
        versions, notes, waivers, unknown = collect_versions(st, a)
    else:
        _, notes, waivers, unknown = collect_versions(st, a)
    merged = OrderedDict()
    for uid, ns in notes.items():
        merged.setdefault(uid, []).extend(ns)
    # an audit note that only confirms the source ('0.42% as stated; consistent') is not a translator note: listing it
    # as 'needs human check' buries the real source faults. Keep it in the QA report as a passed audit item.
    notes, st["audit_ok"] = OrderedDict(), []
    for uid, ns in merged.items():
        for n in ns:
            if is_audit_ok(n):
                st["audit_ok"].append((uid, re.sub(r"^note\s*[:\uff1a]\s*(SOURCE\s*[:\uff1a]\s*)?", "", n, flags=re.I)))
            elif not any(similar_note(n, m) for m in notes.get(uid, [])):  # a note resent in another wording
                notes.setdefault(uid, []).append(n)
    gl, conflicts = load_glossary(st, a)
    targets = current_targets(st, versions)
    out = Path(st["out"])
    out.mkdir(parents=True, exist_ok=True)
    umap = {u["id"]: u for u in st["units"]}
    src_l, tgt_l = st["src_lang"], st["tgt_lang"]
    issues, hits, facts = run_checks(st, a, targets, gl, waivers)
    targets = {k: tidy_target(v) for k, v in targets.items()}  # display only; checks above used the raw text
    qa, term_stats = write_qa(a, st, issues, hits, facts, gl, conflicts, versions)
    issue_by_unit = {}
    for x in issues:
        issue_by_unit.setdefault(x["id"], []).append(x)
    # ---------- per paragraph target
    para_tgt, pending = {}, []
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        ts = [targets.get(uid) for uid in p["units"]]
        miss = [uid for uid, t in zip(p["units"], ts) if t is None or (not t.strip())]
        pending += miss
        para_tgt[p["pid"]] = join_units(ts, tgt_l) if not miss else (
            join_units(ts, tgt_l) + (" " if ts else "") + "[PENDING: %d unit(s) not yet translated]" % len(miss))
    n_tr = sum(1 for u in st["units"] if u["policy"] == "translate")
    n_done = n_tr - sum(1 for uid in pending if umap[uid]["policy"] == "translate")
    # ---------- translation.md
    title = st["source_meta"].get("title") if isinstance(st["source_meta"], dict) else None
    lab = {"zh": "\u8bd1\u6587", "en": "Translation"}[tgt_l] if st["mode"] == "translate" else "Revised text"
    md = ["<!-- generated by bt.py %s; ids in comments map every paragraph to the source -->" % VERSION]
    first_p = next((p for p in st["paras"] if p["policy"] != "out_of_scope"), None)
    if not (first_p and first_p["type"] == "heading" and st["mode"] == "translate"):
        md.append("# %s\n" % lab)  # otherwise the translated title (first heading) is the document title
    if title:
        md.append("> %s%s\n" % ("\u539f\u6587\uff1a" if tgt_l == "zh" else "Source: ", title))
    if pending:
        md.append("> STATUS: PARTIAL - %d of %d units translated; untranslated units are marked [PENDING].\n" % (n_done, n_tr))
    # translator notes become numbered markers in the text and a notes list at the end (visible, not hidden)
    tn_list, tn_by_pid = [], {}
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        for uid in p["units"]:
            for n in notes.get(uid, []):
                tn_list.append((uid, re.sub(r"^note\s*[:\uff1a]\s*", "", n, flags=re.I)))
                tn_by_pid.setdefault(p["pid"], []).append(len(tn_list))
    tn_mark = (lambda k: "\u3014\u8bd1\u6ce8%d\u3015" % k) if tgt_l == "zh" else (lambda k: "[TN%d]" % k)
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        t = para_tgt[p["pid"]]
        if tn_by_pid.get(p["pid"]) and p["type"] not in ("table", "equation"):
            t = t + "".join(tn_mark(k) for k in tn_by_pid[p["pid"]])
        cm = "<!-- %s -->" % p["pid"]
        if p["type"] == "heading":
            md.append("%s %s %s\n" % ("#" if p is first_p and st["mode"] == "translate" else "##", t, cm))
        elif p["type"] == "caption":
            md.append("*%s* %s\n" % (t, cm))
        elif p["type"] == "table":
            md.append(table_md(t) + "\n" + cm + "\n")
        elif p["type"] == "equation":
            md.append("```\n%s\n```\n%s\n" % (t, cm))
        elif p["type"] == "reference":
            md.append("- %s %s" % (t, cm))
        else:
            md.append("%s %s\n" % (t, cm))
    if tn_list:
        md.append("\n## %s\n" % ("\u8bd1\u6ce8\uff08\u9700\u4eba\u5de5\u6838\u5bf9\uff09" if tgt_l == "zh"
                                  else "Translator notes (for human confirmation)"))
        md += ["%d. `%s` %s" % (k, uid, n) for k, (uid, n) in enumerate(tn_list, 1)]
    atomic_write(out / "translation.md", ext_ids(st)("\n".join(md) + "\n"))
    # ---------- bilingual.md
    bl = ["# Bilingual aligned version (%s -> %s)\n" % (LANG_NAME[src_l], LANG_NAME[tgt_l]),
          "Each unit: source sentence (S) and target (T) with its id `paragraph#sentence`. '=' means merged into the "
          "previous unit's target. Flags come from the deterministic checker (see qa_report.md).\n",
          "Source and id rule: %s.%s\n" % (st.get("source_desc", ""), "".join(
              " " + n + "." for n in st.get("notes", []) if re.match(r"(rejoined|dropped|PDF text|DOCX)", n)))]
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        bl.append("### [%s] %s%s%s" % (p["pid"], p["type"], (" - " + p["section"]) if p.get("section") else "",
                                       (" (page %s)" % p["page"]) if p.get("page") else ""))
        for uid in p["units"]:
            u = umap[uid]
            t = targets.get(uid)
            flags = [x["kind"] for x in issue_by_unit.get(uid, []) if x["sev"] in ("error", "warn")]
            pol = "" if u["policy"] == "translate" else " _(kept verbatim: %s)_" % u["type"]
            bl.append("- `%s`%s\n  - S: %s\n  - T: %s%s" % (uid, pol, u["src"].replace("\n", " / "),
                                                         (t if t else "[PENDING]").replace("\n", " / "),
                                                         ("\n  - FLAGS: " + ", ".join(flags)) if flags else ""))
            for n in notes.get(uid, []):
                bl.append("  - NOTE: " + re.sub(r"^note\s*[:\uff1a]\s*", "", n, flags=re.I))
            if t and u.get("type") == "table":
                bl.append(table_pair_md(u["src"], t))
        bl.append("")
    atomic_write(out / "bilingual.md", ext_ids(st)("\n".join(bl) + "\n"))
    # ---------- alignment.csv (CAT-tool import, one row per in-scope unit) and glossary.csv
    def _csv(rows_):
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        for r_ in rows_:
            w.writerow(r_)
        return buf.getvalue()
    rows = [["id", "paragraph_id", "type", "section", "page", "policy", "source", "target", "flags"]]
    for u in st["units"]:
        if u["policy"] == "out_of_scope":
            continue  # out-of-scope units are counted in qa_report; empty rows only add noise for the editor
        p = next(pp for pp in st["paras"] if pp["pid"] == u["pid"])
        t = targets.get(u["id"])
        flags = [x["kind"] + ":" + x["sev"] for x in issue_by_unit.get(u["id"], [])]
        rows.append([u["id"], u["pid"], u["type"], p.get("section") or "", str(p.get("page") or ""), u["policy"],
                     u["src"].replace("\n", " / "), (t or "").replace("\n", " / "), ",".join(flags)])
    atomic_write(out / "alignment.csv", ext_ids(st)(_csv(rows)))
    grows = [["source", "target", "basis", "origin", "occurrences", "compliant"]]
    for g in gl:
        ts = term_stats.get(g["source"], {"occurrences": 0, "compliant": 0})
        grows.append([g["source"], " | ".join(g["targets"]), g.get("note", ""), g.get("origin", ""),
                      str(ts["occurrences"]), str(ts["compliant"])])
    atomic_write(out / "glossary.csv", ext_ids(st)(_csv(grows)))
    # ---------- change log
    changes = []
    for uid, vs in versions.items():
        u = umap[uid]
        base = u.get("base") if "base" in u else None
        prev = base if base is not None else (vs[0]["text"] if len(vs) > 1 else None)
        seq = vs if base is not None else vs[1:]
        for v in seq:
            if prev is not None and v["text"] != prev:
                changes.append({"unit": uid, "action": "revised" if base is None else st["mode"],
                                "before": prev, "after": v["text"], "file": v["file"],
                                "reason": "; ".join(v["reasons"]) or "(no reason given)"})
            prev = v["text"]
    human = []
    for uid, ns in notes.items():
        for n in ns:
            human.append({"unit": uid, "item": n, "type": "translator note"})
    for w in waivers:
        human.append({"unit": w["id"], "item": "checker flag '%s' waived: %s" % (w["kind"], w["reason"]),
                      "type": "waived check - confirm"})
    for c in conflicts:
        human.append({"unit": None, "item": c, "type": "glossary conflict"})
    for u in st["units"]:
        if u["type"] == "equation" and u["policy"] == "translate" and (targets.get(u["id"]) or "").strip() not in ("", "="):
            kind_, why_ = eq_repair_flag(u["src"], targets.get(u["id"]))
            human.append({"unit": u["id"], "item": "formula rebuilt from flattened text '%s' -> '%s': %s%s" % (
                clip(u["src"], 70), clip(targets.get(u["id"]), 90), why_,
                "; confirm these points against the typeset original" if kind_ == "inferred" else ""),
                "type": "rebuilt formula - %s" % ("INFERRED, confirm" if kind_ == "inferred" else "layout only")})
    open_err = [x for x in issues if x["sev"] == "error"]
    for x in open_err[:200]:
        human.append({"unit": x["id"], "item": "%s: %s" % (x["kind"], x["msg"]), "type": "unresolved checker error"})
    seen_h, dedup = set(), []
    for h in human:  # the same note resent in several submissions is one item
        key = (h["unit"], re.sub(r"\s+", "", h["item"]))
        if key not in seen_h:
            seen_h.add(key)
            dedup.append(h)
    human = dedup
    policy_log = []
    nv = Counter(u["type"] for u in st["units"] if u["policy"] == "verbatim")
    if nv:
        policy_log.append("kept verbatim (not translated by convention): %s" %
                          ", ".join("%s=%d" % kv for kv in nv.items()))
    noos = sum(1 for u in st["units"] if u["policy"] == "out_of_scope")
    if noos:
        npo = sum(1 for p in st["paras"] if p["policy"] == "out_of_scope")
        policy_log.append("%d source paragraphs (%d sentence units) outside the requested scope were left untranslated"
                          % (npo, noos))
    cl = ["# Change log and human-confirmation list\n", "## Policy decisions"]
    cl += ["- " + x for x in policy_log + ["source: " + str(st["source_desc"]), "mode: %s, %s -> %s" % (
        st["mode"], src_l, tgt_l)] + ["note: " + n for n in st["notes"]]]
    cl.append("\n## Glossary decisions (%d terms locked)" % len(gl))
    cl += ["- %s => %s (%s)" % (g["source"], " | ".join(g["targets"]), g.get("note") or g.get("origin")) for g in gl]
    cl.append("\n## Revisions after checking (%d)" % len(changes))
    for c in changes:
        cl.append("- `%s` (%s): %s\n  - before: %s\n  - after: %s" % (c["unit"], c["file"], c["reason"],
                                                                     clip(c["before"], 400), clip(c["after"], 400)))
    rb = st.get("readback") or {}
    n_style = sum(1 for c in changes if re.match(r"\s*(style|readback|read-back|fluency|wording)", c.get("reason") or "", re.I))
    cl.append("\n## Read-back pass")
    if rb.get("pages"):
        cl.append("- full target text re-read as an editor: %d/%d pages; %d style revisions logged above%s" % (
            len(set(rb.get("seen", []))), rb["pages"], n_style, "; reviewer verdict: " + rb["verdict"] if rb.get("verdict") else ""))
    else:
        cl.append("- not run (budget guard or skipped); the text is the checked draft")
    cl.append("\n## Items needing human confirmation (%d)" % len(human))
    cl += ["- [%s] %s: %s" % (h["type"], h["unit"] or "-", h["item"]) for h in human]
    atomic_write(out / "change_log.md", ext_ids(st)("\n".join(cl) + "\n"))
    # ---------- QA report (draft vs final)
    first = first_targets(st, versions)
    d_issues, _, _ = run_checks(st, a, first, gl, [])
    ds, fs = summarize(d_issues), summarize(issues)
    n_facts = Counter(f["kind"] for f in facts)
    n_fact_ok = Counter(f["kind"] for f in facts if f["status"] == "preserved")
    term_total = sum(v["occurrences"] for v in term_stats.values())
    term_ok = sum(v["compliant"] for v in term_stats.values())
    qr = ["# QA report (deterministic checks, bt.py %s)\n" % VERSION,
          "| metric | value |", "|---|---|",
          "| units to translate | %d |" % n_tr, "| units translated | %d (%.1f%%) |" % (n_done, 100.0 * n_done / max(1, n_tr)),
          "| paragraphs covered | %d / %d |" % (sum(1 for p in st["paras"] if p["policy"] != "out_of_scope"
                                                  and not any(uid in pending for uid in p["units"])),
                                               sum(1 for p in st["paras"] if p["policy"] != "out_of_scope")),
          "| numbers preserved | %d / %d |" % (n_fact_ok["number"], n_facts["number"]),
          "| units of measure preserved | %d / %d |" % (n_fact_ok["unit"], n_facts["unit"]),
          "| citations preserved | %d / %d |" % (n_fact_ok["citation"], n_facts["citation"]),
          "| locked-term occurrences compliant | %d / %d (%d terms) |" % (term_ok, term_total, len(gl)),
          "| checker errors: first draft -> final | %d -> %d |" % (ds["errors"], fs["errors"]),
          "| checker warnings: first draft -> final | %d -> %d |" % (ds["warnings"], fs["warnings"]),
          "| waived flags (human confirmation) | %d |" % fs["waived"],
          "| revisions logged | %d |" % len(changes), ""]
    qr.append("Checks per unit: numbers (incl. scale words million/\u4e07/\u4ebf, sign, rounding), units, numeric and "
              "author-year citations, comparison symbols and inline TeX, glossary lock, hedging, negation, causal "
              "strength, 'significant', untranslated residue, length ratio, table row/cell structure.\n")
    if st.get("audit_ok"):
        qr.append("## Source audit: claims recomputed and found consistent (%d; not translator notes)" % len(st["audit_ok"]))
        qr += ["- %s: %s" % (uid, clip(n, 300)) for uid, n in st["audit_ok"]]
        qr.append("")
    qr.append("## Open issues (final)")
    for x in issues:
        if x["sev"] in ("error", "warn"):
            qr.append("- %s [%s] %s: %s" % (x["id"], x["sev"], x["kind"], x["msg"]))
    qr.append("\n## Term consistency")
    for term, v in term_stats.items():
        qr.append("- %s: %d/%d compliant%s" % (term, v["compliant"], v["occurrences"],
                                               (" (non-compliant: %s)" % ", ".join(v["units"][:6])) if v["units"] else ""))
    atomic_write(out / "qa_report.md", ext_ids(st)("\n".join(qr) + "\n"))
    qa_json = {"draft": ds, "final": fs, "units_total": n_tr, "units_translated": n_done,
               "facts_total": dict(n_facts), "facts_preserved": dict(n_fact_ok),
               "term_occurrences": term_total, "term_compliant": term_ok, "revisions": len(changes),
               "open_issues": [x for x in issues if x["sev"] in ("error", "warn")]}
    atomic_write(out / "qa_report.json", ext_ids(st)(json.dumps(qa_json, ensure_ascii=False, indent=1)))
    previews = []
    if final:
        previews = write_office(a, st, targets, issue_by_unit, versions, umap)
    write_result(a, st, final, targets, para_tgt, pending, n_tr, n_done, issues, facts, changes, human, gl,
                 term_stats, ds, fs, previews, unknown, policy_log)
    return qa_json


def write_office(a, st, targets, issue_by_unit, versions, umap):
    out = Path(st["out"])
    src_l, tgt_l = st["src_lang"], st["tgt_lang"]
    produced = []
    # translation.docx
    blocks = []
    title = st["source_meta"].get("title") if isinstance(st["source_meta"], dict) else None
    first_p = next((p for p in st["paras"] if p["policy"] != "out_of_scope"), None)
    title_pid = first_p["pid"] if first_p and first_p["type"] == "heading" else None
    first_head = join_units([targets.get(uid) for uid in first_p["units"]], tgt_l) if title_pid else None
    blocks.append(("h1", first_head or ("\u8bd1\u6587" if tgt_l == "zh" else "Translation")))
    if title:
        blocks.append(("small", ("\u539f\u6587\uff1a" if tgt_l == "zh" else "Source: ") + title +
                       (" (doi: %s)" % st["source_meta"].get("doi") if st["source_meta"].get("doi") else "")))
    for p in st["paras"]:
        if p["policy"] == "out_of_scope" or p["pid"] == title_pid:
            continue
        t = join_units([targets.get(uid) for uid in p["units"]], tgt_l) or "[PENDING]"
        if p["type"] == "heading":
            blocks.append(("h2", t))
        elif p["type"] == "caption":
            blocks.append(("caption", t))
        elif p["type"] == "table" and split_table(t)[1]:
            before, cells, after = split_table(t)
            n = len(cells[0])
            blocks += [("caption", x) for x in before]
            blocks.append(("table", (cells, [int(9600 / n)] * n)))
            blocks += [("small", x) for x in after]
        elif p["type"] == "reference":
            blocks.append(("small", t))
        else:
            blocks.append(("p", t))
    btrender.write_docx(out / "translation.docx", blocks)
    produced.append(out / "translation.docx")
    # bilingual.docx: id | source | target (+ flags)
    unit_notes = {}
    _, notes_all, _, _ = collect_versions(st, a)
    for uid_, ns_ in notes_all.items():
        unit_notes[uid_] = "; ".join(re.sub(r"^note:\s*", "", n_) for n_ in ns_)
    rows = [["ID", "Source (%s)" % LANG_NAME[src_l], "Target (%s)" % LANG_NAME[tgt_l], "Notes / checks"]]
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        for uid in p["units"]:
            u = umap[uid]
            t = targets.get(uid) or "[PENDING]"
            fl = [x["kind"] for x in issue_by_unit.get(uid, []) if x["sev"] in ("error", "warn")]
            rows.append([ext_ids(st)(uid), u["src"], t, "; ".join(x for x in [unit_notes.get(uid, ""),
                                                             ("check: " + ", ".join(fl)) if fl else ""] if x)])
    btrender.write_docx(out / "bilingual.docx", [("h1", "Bilingual aligned version / \u53cc\u8bed\u5bf9\u7167"),
                                                ("small", "Generated by bt.py %s. One row per sentence unit; ids map to "
                                                 "the source paragraph ids." % VERSION),
                                                ("table", (rows, [1500, 5600, 5600, 2700]))] + glossary_blocks(st, a), landscape=True)
    produced.append(out / "bilingual.docx")
    # tracked changes (post-edit / revise / any revisions after checking)
    tracked_blocks = [("h1", "Tracked changes (Word revisions) / \u4fee\u8ba2\u75d5\u8ff9"),
                      ("small", "Insertions and deletions are real Word revisions (accept/reject in Word). Baseline = "
                       "%s." % ("supplied draft" if st["mode"] == "postedit" else "original text" if st["mode"] == "revise"
                                else "first-draft translation before checker-driven fixes"))]
    n_tr = 0
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        for uid in p["units"]:
            u = umap[uid]
            vs = versions.get(uid, [])
            base = u.get("base") if "base" in u else (vs[0]["text"] if vs else None)
            final_t = targets.get(uid)
            if base is None or final_t is None or base == final_t:
                continue
            n_tr += 1
            tracked_blocks.append(("small", uid + ("  - reason: " + "; ".join(sum((v["reasons"] for v in vs), []))
                                                   if vs else "")))
            tracked_blocks.append(("tracked", btrender.word_diff(base, final_t, tgt_l)))
    if n_tr == 0:
        tracked_blocks.append(("p", "No revisions were made after the first draft."))
    btrender.write_docx(out / "tracked_changes.docx", tracked_blocks)
    produced.append(out / "tracked_changes.docx")
    # html side-by-side
    h = ["<!doctype html><html><head><meta charset='utf-8'><title>Bilingual</title><style>"
         "body{font-family:'Noto Serif CJK SC','Noto Sans CJK SC',serif;font-size:11px;margin:16px}"
         "table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:3px;vertical-align:top}"
         "td.id{color:#555;font-family:monospace;width:9%}.flag{background:#fde2e2}.h{font-weight:bold}"
         "</style></head><body><h2>Bilingual aligned version</h2><table><tr><th>ID</th><th>Source</th><th>Target</th></tr>"]
    import html as _h
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        for uid in p["units"]:
            u = umap[uid]
            fl = [x["kind"] for x in issue_by_unit.get(uid, []) if x["sev"] in ("error", "warn")]
            cls = " class='flag'" if fl else ""
            hcls = " h" if u["type"] == "heading" else ""
            h.append("<tr%s><td class='id'>%s</td><td class='s%s'>%s</td><td class='t%s'>%s%s</td></tr>" % (
                cls, uid, hcls, _h.escape(u["src"]).replace("\n", "<br>"), hcls,
                _h.escape(targets.get(uid) or "[PENDING]").replace("\n", "<br>"),
                ("<br><small>check: %s</small>" % ", ".join(fl)) if fl else ""))
    h.append("</table></body></html>")
    atomic_write(out / "bilingual.html", ext_ids(st)("\n".join(h)))
    produced.append(out / "bilingual.html")
    # translation.html: same content as translation.docx (browser view; preview source when LibreOffice is missing)
    th = ["<!doctype html><html><head><meta charset='utf-8'><title>Translation</title><style>"
          "body{font-family:'Noto Serif CJK SC','Noto Sans CJK SC',serif;font-size:12px;margin:24px;line-height:1.6}"
          "table{border-collapse:collapse}td{border:1px solid #bbb;padding:3px}.cap{font-style:italic}"
          ".ref{font-size:10px;color:#444}</style></head><body>"]
    for kind, payload in blocks:
        if kind == "h1":
            th.append("<h1>%s</h1>" % _h.escape(payload))
        elif kind == "h2":
            th.append("<h2>%s</h2>" % _h.escape(payload))
        elif kind == "caption":
            th.append("<p class='cap'>%s</p>" % _h.escape(payload))
        elif kind == "small":
            th.append("<p class='ref'>%s</p>" % _h.escape(payload))
        elif kind == "table":
            th.append("<table>" + "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % _h.escape(c) for c in row)
                                          for row in payload[0]) + "</table>")
        else:
            th.append("<p>%s</p>" % _h.escape(payload).replace("\n", "<br>"))
    th.append("</body></html>")
    atomic_write(out / "translation.html", ext_ids(st)("\n".join(th)))
    previews = []
    pj = wpath(a, "previews.json")
    if not a.no_render:
        previews = btrender.render_previews(produced, out, cap_s=RENDER_CAP_S)
        atomic_write(pj, json.dumps(previews, ensure_ascii=False))
    elif pj.exists():
        try:
            previews = json.loads(pj.read_text(encoding="utf-8"))
        except ValueError:
            previews = []
    return previews


CONTRACT_HINTS = [
    ("deliverable", r"deliverable|translation|target|\u8bd1\u6587|\u4ea7\u7269|\u6587\u7a3f|result$|^result|output"),
    ("preserved_facts", r"preserved|fact|number|\u6570\u5b57|\u4e8b\u5b9e"),
    ("evidence_map", r"evidence|source|map|align|claims|\u8bc1\u636e|\u6620\u5c04|\u5bf9\u7167|\u5b9a\u4f4d"),
    ("change_log", r"change|log|revision|\u4fee\u6539|\u8bb0\u5f55|\u4fee\u8ba2"),
    ("glossary", r"gloss|term|\u672f\u8bed"),
    ("uncertainties", r"uncertain|confirm|gap|boundary|\u786e\u8ba4|\u4e0d\u786e\u5b9a|\u8fb9\u754c|\u7f3a\u53e3"),
    ("status", r"^status$|\u72b6\u6001"),
]


STATUS_SYNONYMS = {
    "complete": ["answered", "complete", "completed", "success", "succeeded", "done", "ok"],
    "complete_with_open_flags": ["answered", "complete", "completed", "success", "partial"],
    "partial": ["partial", "partially_completed", "incomplete"],
    "input_error": ["input_error", "insufficient_evidence", "failed", "refused"],
}


def contract_status(desc, status):
    """Map the internal status onto the case's own enum when output_contract lists one (a|b|c)."""
    opts = [o.strip() for o in re.split(r"[|/,｜]", str(desc or "")) if re.match(r"^[A-Za-z_]+$", o.strip())]
    if len(opts) < 2:
        return status
    for cand in STATUS_SYNONYMS.get(status, [status]):
        for o in opts:
            if o.lower() == cand:
                return o
    return status


def write_result(a, st, final, targets, para_tgt, pending, n_tr, n_done, issues, facts, changes, human, gl,
                 term_stats, ds, fs, previews, unknown, policy_log):
    out = Path(st["out"])
    status = "complete" if not pending and n_tr else ("partial" if n_done else ("input_error" if not n_tr else "partial"))
    open_err = [x for x in issues if x["sev"] == "error"]
    if status == "complete" and open_err:
        status = "complete_with_open_flags"
    files = sorted(p.name for p in out.iterdir() if p.is_file() and p.name != "result.json")
    full_text = (out / "translation.md").read_text(encoding="utf-8")
    umap = {u["id"]: u for u in st["units"]}
    evidence = []
    for p in st["paras"]:
        if p["policy"] == "out_of_scope" or p.get("synthetic"):
            continue  # a synthesized section heading is not a source paragraph: it stays in the text, not in claims
        for uid in p["units"]:
            u = umap[uid]
            evidence.append({"unit": uid, "paragraph_id": p["pid"], "section": p.get("section"), "page": p.get("page"),
                             "type": u["type"], "policy": u["policy"], "source": u["src"], "target": targets.get(uid),
                             "checks": [x["kind"] + ":" + x["sev"] for x in issues if x["id"] == uid] or ["pass"]})
    n_facts = Counter(f["kind"] for f in facts)
    n_ok = Counter(f["kind"] for f in facts if f["status"] == "preserved")
    term_total = sum(v["occurrences"] for v in term_stats.values())
    term_ok = sum(v["compliant"] for v in term_stats.values())
    summary_line = ("%s %s->%s: %d/%d units translated; numbers %d/%d, units %d/%d, citations %d/%d preserved; "
                    "locked terms %d/%d compliant; checker errors first draft %d -> final %d; %d revisions logged; "
                    "%d human-confirmation items." % (
                        st["mode"], st["src_lang"], st["tgt_lang"], n_done, n_tr, n_ok["number"], n_facts["number"],
                        n_ok["unit"], n_facts["unit"], n_ok["citation"], n_facts["citation"], term_ok, term_total,
                        ds["errors"], fs["errors"], len(changes), len(human)))
    # result.json size levels (writing contract): level 0 is the full record; each higher level compacts the
    # per-unit evidence, fact list, revisions and embedded text so the file stays under RESULT_BUDGET_BYTES. The
    # full texts always remain in translation.md / bilingual.md / alignment.csv, which result.json lists.
    facts_sorted = [f for f in facts if f.get("status") != "preserved"] + [f for f in facts if f.get("status") == "preserved"]
    LEVELS = [dict(clip=None, per_para=False, facts=3000, text=120000, rev=600, issues=400, human=1000),
              dict(clip=400, per_para=False, facts=600, text=60000, rev=300, issues=300, human=400),
              dict(clip=300, per_para=True, facts=200, text=30000, rev=200, issues=150, human=200),
              dict(clip=120, per_para=True, facts=60, text=12000, rev=120, issues=60, human=120),
              dict(clip=50, per_para=True, facts=30, text=6000, rev=80, issues=30, human=60)]

    def _evidence_view(L):
        if not L["clip"]:
            return evidence
        if not L["per_para"]:
            return [dict(e, source=clip(e["source"] or "", L["clip"]), target=clip(e["target"] or "", L["clip"]))
                    for e in evidence]
        by = OrderedDict()
        for e in evidence:
            by.setdefault(e["paragraph_id"], []).append(e)
        outl = []
        for pid, es in by.items():
            chk = sorted({c for e in es for c in e["checks"] if c != "pass"}) or ["pass"]
            outl.append({"paragraph_id": pid, "units": "%s .. %s" % (es[0]["unit"], es[-1]["unit"]) if len(es) > 1
                         else es[0]["unit"], "section": es[0].get("section"), "type": es[0]["type"],
                         "source": clip(" ".join(e["source"] or "" for e in es), L["clip"]),
                         "target": clip("".join(e["target"] or "" for e in es), L["clip"]), "checks": chk})
        return outl

    def build(level):
        L = LEVELS[level]
        deliverable = {
            "status": status, "summary": summary_line,
            "mode": st["mode"], "direction": "%s->%s" % (st["src_lang"], st["tgt_lang"]),
            "forms_requested": st["forms"],
            "files": {
                "translation_md": "translation.md (full target text, paragraph ids in comments)",
                "translation_docx": "translation.docx (editable)" if final else None,
                "bilingual_md": "bilingual.md (sentence-aligned source/target with ids and flags)",
                "bilingual_docx": "bilingual.docx (editable 3-column table)" if final else None,
                "bilingual_html": "bilingual.html (side-by-side view)" if final else None,
                "tracked_changes_docx": "tracked_changes.docx (real Word revisions)" if final else None,
                "alignment": "alignment.csv (CAT-tool import, one row per unit)",
                "glossary": "glossary.csv (locked terms with occurrence/compliance counts)",
                "qa_report": "qa_report.md / qa_report.json", "change_log": "change_log.md",
                "previews": previews,
            },
            "coverage": {"units_total": n_tr, "units_translated": n_done, "pending_units": pending[:200],
                         "verbatim_policy": policy_log},
            "translated_text": full_text if len(full_text) < L["text"] else full_text[:L["text"]] + "\n[truncated to keep result.json small; full text in translation.md]",
        }
        preserved = {
            "summary": {"numbers": "%d/%d" % (n_ok["number"], n_facts["number"]),
                        "units": "%d/%d" % (n_ok["unit"], n_facts["unit"]),
                        "citations": "%d/%d" % (n_ok["citation"], n_facts["citation"]),
                        "terms": "%d/%d occurrences compliant" % (term_ok, term_total)},
            "terms": [{"source": g["source"], "target": " | ".join(g["targets"]), "basis": g.get("note") or g.get("origin"),
                       "occurrences": term_stats.get(g["source"], {}).get("occurrences", 0),
                       "compliant": term_stats.get(g["source"], {}).get("compliant", 0)} for g in gl],
            "facts": facts_sorted[:L["facts"]],
            "facts_listed": "%d of %d (not-preserved first)" % (min(L["facts"], len(facts)), len(facts)),
        }
        change_log = {
            "policy": policy_log + ["source: %s" % st["source_desc"]] + st["notes"],
            "revisions": [{k: (clip(v, L["rev"]) if isinstance(v, str) else v) for k, v in c.items()} for c in changes],
            "human_confirmation": human[:L["human"]],
                "human_confirmation_total": len(human),
            "open_issues": [{"unit": x["id"], "kind": x["kind"], "severity": x["sev"], "message": x["msg"]}
                            for x in issues if x["sev"] in ("error", "warn")][:L["issues"]],
            "unknown_ids_ignored": unknown,
            "qa_first_draft": ds, "qa_final": fs,
        }
        canon = {"deliverable": deliverable, "preserved_facts": preserved, "evidence_map": _evidence_view(L),
                 "change_log": change_log, "glossary": preserved["terms"],
                 "uncertainties": human[:L["human"]], "status": status}
        res = OrderedDict()
        res["case_id"] = st["case_id"]
        for k in st["contract_keys"]:
            if k == "case_id":
                continue
            if k in canon:
                res[k] = canon[k]
                continue
            desc = str(st["contract"].get(k, ""))
            hit = None
            for name, rx in CONTRACT_HINTS:
                if re.search(rx, k, re.I) or re.search(rx, desc, re.I):
                    hit = name
                    break
            if k == "claims":
                res[k] = [{"kind": "translation_unit", "evidence": e["source"], "source_id": e["paragraph_id"],
                           "location": e["unit"] + ((" (page %s)" % e["page"]) if e.get("page") else ""),
                           "result": e["target"], "check": ", ".join(e["checks"])} for e in evidence]
            elif k == "result":
                res[k] = deliverable
            elif hit:
                res[k] = canon[hit]
            else:
                res[k] = {"note": "contract field '%s' (%s): see files listed in deliverable.files" % (k, desc),
                          "value": None}
        res["status"] = contract_status(st["contract"].get("status"), status) if "status" in res else status
        if res["status"] != status:
            res["status_detail"] = status
        res["run_report"] = {
            "skill": "bt-bilingual-translation %s" % VERSION, "final": final, "generated": now(),
            "elapsed_s_since_prepare": elapsed(st), "batches": len(st["batches"]), "checks_run": st.get("checks_run", 0),
            "summary": summary_line,
            "method": "script segmentation with source ids -> locked glossary -> batch translation by the model -> "
                      "deterministic invariant checks -> fixes with reasons/waivers -> scripted assembly",
            "material_gaps_and_exceptions": [n for n in st["notes"]] + ([] if n_tr else ["no translatable text found"]) +
            ["%s: %s" % (h["unit"], h["item"]) for h in human if h["type"] == "translator note"
             and re.match(r"(note:\s*)?(source|gap|missing|\u539f\u6587|\u7f3a)", h["item"], re.I)],
        }
        if level:
            res["run_report"]["result_json_compaction"] = (
                "level %d: per-unit texts clipped to %s chars%s, facts listed %d, embedded text cap %d chars; full "
                "texts in translation.md, bilingual.md and alignment.csv" % (
                    level, L["clip"], " and grouped per paragraph" if L["per_para"] else "", L["facts"], L["text"]))
        return res

    for level in range(len(LEVELS)):
        res = build(level)
        txt = fit_result_json(res, ext_ids(st))
        if len(txt.encode("utf-8")) <= RESULT_BUDGET_BYTES:
            break
    atomic_write(out / "result.json", txt)
