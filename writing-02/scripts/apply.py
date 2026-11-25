#!/usr/bin/env python3
"""apply.py: step 3 of the academic-polishing skill. Applies the sentence edits, runs the conservation gates,
sweeps terminology over the whole text, and writes every deliverable plus result.json.

Reads /app/work/pl/segments.json (from prepare.py) and every /app/work/pl/edits_*.md (numbered files in order, then edits_fix*.md;
a later file overrides an earlier one for the same sentence id). Edit block format (one block per changed sentence; unchanged sentences are omitted):

    @@ <sentence id>            e.g. @@ C01-P003.S02   (merge: @@ C01-P003.S02+S03)
    NEW: <full revised sentence(s)>
    TYPE: grammar, terminology   (labels from resources/edit_types.md; add 'strength' only for a deliberate change
                                  of claim strength, which then becomes a human-confirmation item)
    WHY: <short reason a third person can check>
    FLAG: <optional query for the author, e.g. a suspected error you must NOT fix silently>

A block with FLAG and no NEW records a query without changing the sentence.

Gates per edited sentence: numbers+units, citation markers, figure/table/equation pointers and math must be
identical (HARD); negation must not be lost (HARD); hedges/boosters, causal vs associative wording, quantifiers and
statistical terms must not drift (SOFT, allowed only with TYPE strength). Glossary forbidden forms are reported.
Default run = check: prints violations and a verdict. With --final, every edit still violating a HARD gate (or a
SOFT gate without TYPE strength) is reverted to the original sentence and logged; then outputs are written.

Usage: python3 apply.py [--final] [--work /app/work/pl] [--out /app/output] [--no-render]
"""
import argparse
import csv
import difflib
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plcore as pc  # noqa: E402
import casecontract as cc  # noqa: E402

T0 = time.monotonic()
TYPES = {"grammar", "spelling", "punctuation", "word_choice", "collocation", "terminology", "abbreviation", "register",
         "concision", "clarity", "sentence_split", "sentence_merge", "translationese", "format", "consistency", "strength",
         "cohesion", "tense", "article", "preposition", "agreement", "query", "other"}


def _put(edits, block):
    """A later block for the same id replaces the earlier one; a fix-file block that carries a NEW sentence keeps the
    earlier block's TYPE (merged); its WHY replaces the earlier WHY and must cover the whole change from the original."""
    prev = edits.get(block["id"])
    if prev and prev.get("new") is not None and block.get("new") is not None and "fix" in block["file"]:
        block["types"] = list(dict.fromkeys(prev["types"] + block["types"]))
        # The fix block's WHY describes the whole change from the original sentence (SKILL.md step 5), so it
        # replaces the earlier WHY: merged reasons used to describe intermediate edits that were later undone.
        if prev["why"] and not block["why"]:
            block["why"] = prev["why"]
        if prev.get("ack") and not block.get("ack"):
            block["ack"] = prev["ack"]
        if prev.get("flag") and not block.get("flag"):
            block["flag"] = prev["flag"]
    edits[block["id"]] = block


def parse_edits(work):
    # deterministic order: numbered batch files first (edits_01, edits_02, ...), then fix files (edits_fix*, by name);
    # a later file overrides an earlier block for the same id. Editing an old file never changes precedence.
    files = sorted(work.glob("edits_*.md"), key=lambda p: ("fix" in p.stem.lower(), p.name))
    edits, problems = {}, []
    for f in files:
        block = None
        for raw in f.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.rstrip("\n")
            m = re.match(r"^\s*@@\s*(\S+)", line)
            if m:
                if block:
                    _put(edits, block)
                block = {"id": m.group(1).strip().strip("[]"), "new": None, "types": [], "why": "", "flag": "", "ack": "", "file": f.name}
                continue
            if block is None:
                continue
            m = re.match(r"^\s*(NEW|TYPE|WHY|FLAG|REASON|TYPES|ACK)\s*[:：]\s?(.*)$", line)
            if m:
                key, val = m.group(1), m.group(2)
                if key == "NEW":
                    block["new"] = val.strip(); block["_last"] = "new"
                elif key in ("TYPE", "TYPES"):
                    block["types"] = [t.strip().lower().replace(" ", "_") for t in re.split(r"[,;/，；]", val) if t.strip()]
                    block["_last"] = "types"
                elif key == "ACK":
                    block["ack"] = val.strip(); block["_last"] = "ack"
                elif key in ("WHY", "REASON"):
                    block["why"] = val.strip(); block["_last"] = "why"
                else:
                    block["flag"] = val.strip(); block["_last"] = "flag"
            elif line.strip() and block.get("_last") in ("new", "why", "flag", "ack"):
                k = block["_last"]
                block[k] = ((block[k] or "") + (" " if not pc.is_zh(line) else "") + line.strip()).strip()
        if block:
            _put(edits, block)
    for e in edits.values():
        e.pop("_last", None)
        unknown = [t for t in e["types"] if t not in TYPES]
        if unknown:
            e["types"] = [t for t in e["types"] if t in TYPES] + ["other"]
            e["types_raw"] = unknown
        if e["new"] is None and not e["flag"]:
            problems.append(f"{e['id']}: block has no NEW and no FLAG")
    return edits, problems


def expand_ids(eid, seg_ids):
    """'P.S02+S03' or 'P.S02+P.S03' -> list of sentence ids."""
    parts = eid.split("+")
    first = parts[0]
    base = first.rsplit(".", 1)[0] if "." in first else ""
    out = [first]
    for p in parts[1:]:
        out.append(p if "." in p else f"{base}.{p}")
    return [x for x in out if x in seg_ids], [x for x in out if x not in seg_ids]


def word_diff(a, b):
    zh = pc.is_zh(a + b)
    ta = list(a) if zh else re.findall(r"\w+|[^\w\s]", a)
    tb = list(b) if zh else re.findall(r"\w+|[^\w\s]", b)
    j = "" if zh else " "
    ops = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        x, y = j.join(ta[i1:i2]).replace(" - ", "-"), j.join(tb[j1:j2]).replace(" - ", "-")
        ops.append(f"'{x}'→'{y}'" if tag == "replace" else (f"-'{x}'" if tag == "delete" else f"+'{y}'"))
    if not ops and a != b:
        return "whitespace/format only: " + repr(a[-60:]) + " → " + repr(b[-60:])
    return "; ".join(ops)[:600]


def gloss_violations(text, gloss, conflict_terms):
    out = []
    for g in gloss:
        if g["term"].lower() in conflict_terms:
            continue
        for f in g["forbidden"]:
            if pc.forbidden_hits(text, f, gloss):
                out.append(f"'{f}' (glossary prefers '{g['preferred']}')")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--work", default="/app/work/pl")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    work, out = Path(a.work), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads((work / "segments.json").read_text(encoding="utf-8"))
    meta, segs = data["meta"], data["segments"]
    seg_by = {s["id"]: s for s in segs}
    try:
        _instr = json.load(open(Path(meta.get("input_dir") or "/input") / "case.json", encoding="utf-8")).get("task_instruction") or ""
    except Exception:  # noqa: BLE001
        _instr = ""
    keep_strength = bool(re.search(r"不得(?:加强|增强|夸大)或(?:削弱|弱化)|(?:限定强度|结论强度|结论)[^。；;]{0,8}(?:不变|保持)|保持[^。；;]{0,12}(?:限定强度|结论强度|结论)[^。；;]{0,4}不变|"
                                   r"(?:keep|preserve|retain)[^.;]{0,30}(?:claim|hedg|conclusion)[^.;]{0,12}(?:strength|unchanged)|"
                                   r"(?:do not|must not|never)\s+(?:strengthen|weaken)", _instr, re.I))
    cross = meta["mode"].startswith("translate") or meta["source_lang"] != meta["target_lang"]
    gloss = meta.get("glossary", [])
    conflict_terms = {c.split("'")[1].lower() for c in meta.get("glossary_conflicts", []) if "'" in c}
    edits, problems = parse_edits(work)

    revised = {s["id"]: s["text"] for s in segs}  # sentence id -> current text ("" for merged-away)
    records, reverted, queries = [], [], []
    hard_n = soft_n = 0
    report = []
    for eid, e in edits.items():
        ids, bad = expand_ids(eid, seg_by)
        if bad or not ids:
            problems.append(f"{eid}: unknown sentence id(s) {bad or eid} (use ids exactly as in the batch files)")
            continue
        orig = (" " if meta["source_lang"] == "en" else "").join(seg_by[i]["text"] for i in ids)
        if e["flag"]:
            queries.append({"id": eid, "sentence": orig, "query": e["flag"]})
        if e["new"] is None or e["new"].strip() == orig.strip():
            continue
        new = e["new"].strip()
        # keep the author's exact citation-range dashes ([93–97] must not silently become [93-97])
        for cm in set(re.findall(r"\[[0-9,;\s\u2013\u2014-]+\]", orig)):
            alt = cm.replace("\u2013", "-").replace("\u2014", "-")
            if alt != cm and alt in new:
                new = new.replace(alt, cm)
        hard, soft = pc.gate(orig, new, cross_lang=cross)
        acked = []
        if "strength" in e["types"] and soft and keep_strength:
            # the instruction says claim strength must not change: a declared strength edit is not accepted;
            # keep the author's claim words in NEW and put the suggested wording in FLAG instead
            soft = [x + " (instruction: keep claim strength unchanged -> restore the claim words, suggest the change in FLAG)" for x in soft]
            soft_ok = []
        elif "strength" in e["types"] and soft:
            soft_ok, soft = soft, []
        else:
            soft_ok = []
        if soft and e.get("ack"):
            acked, soft = [f"{x} — accepted: {e['ack']}" for x in soft], []
        gv = gloss_violations(new, gloss, conflict_terms)
        lint_left = [x for x in pc.lint(new) if not x.startswith(("long sentence", "sentence starts"))]
        rec = {"id": eid, "paragraph_id": seg_by[ids[0]]["pid"], "original": orig, "revised": new,
               "types": e["types"] or ["other"], "reason": e["why"], "diff": word_diff(orig, new),
               "gate": "pass" if not hard and not soft else "violation", "hard": hard, "soft": soft,
               "strength_change_declared": soft_ok, "soft_acknowledged": acked, "glossary_left": gv, "lint_left": lint_left[:4], "source": seg_by[ids[0]]["file"]}
        if hard:
            hard_n += 1
        if soft:
            soft_n += 1
        if (hard or soft) and a.final:
            rec["gate"] = "reverted"
            rec["revised"] = orig
            reverted.append({"id": eid, "attempted": new, "why_reverted": hard + soft})
            records.append(rec)
            continue
        if hard or soft:
            report.append(f"{eid}: " + " | ".join(hard + soft))
        revised[ids[0]] = new
        for i in ids[1:]:
            revised[i] = ""
        if soft_ok:
            queries.append({"id": eid, "sentence": orig, "query": "deliberate change of claim strength (author to confirm): " + "; ".join(soft_ok) + f" — {e['why']}"})
        records.append(rec)

    # glossary sweep: replace forbidden variants of non-conflicting glossary rows everywhere (logged, gated)
    auto = 0
    gloss_skipped = []
    rec_by = {r["id"].split("+")[0]: r for r in records if r["gate"] != "reverted"}
    for s in segs:
        cur = revised[s["id"]]
        if not cur:
            continue
        new = cur
        hits = []
        protect = [pc.bare_form(x["preferred"])[0] for x in gloss if x.get("preferred")] + [x["preferred"] for x in gloss if x.get("preferred")]
        for g in gloss:
            if g["term"].lower() in conflict_terms or not g["preferred"]:
                continue
            fs = [f for f in g["forbidden"] if f and f.lower() != g["preferred"].lower() and pc.term_hits(new, f)]
            if not fs:
                continue
            new, done, skipped = pc.safe_sweep(new, g["preferred"], fs, protect)
            hits += done
            for f in skipped:
                gloss_skipped.append(f"{s['id']}: '{f}' (glossary prefers '{g['preferred']}') left for the editor: hyphen/negation context")
        if new == cur:
            continue
        orig_s = s["text"]
        if pc.gate(cur, new, cross_lang=cross)[0]:
            continue
        auto += 1
        revised[s["id"]] = new
        why = "glossary sweep (automatic): " + ", ".join(hits)
        if s["id"] in rec_by:
            r = rec_by[s["id"]]
            r["revised"] = new
            r["types"] = sorted(set(r["types"]) | {"terminology"})
            r["reason"] = (r["reason"] + "; " + why).strip("; ")
            r["diff"] = word_diff(r["original"], new)
        else:
            records.append({"id": s["id"], "paragraph_id": s["pid"], "original": orig_s, "revised": new, "types": ["terminology"],
                            "reason": why, "diff": word_diff(orig_s, new), "gate": "pass", "hard": [], "soft": [],
                            "strength_change_declared": [], "glossary_left": [], "lint_left": [], "source": s["file"]})
    records.sort(key=lambda r: [x["id"] for x in segs].index(r["id"].split("+")[0]) if r["id"].split("+")[0] in seg_by else 0)

    # paragraphs
    joiner = "" if meta["target_lang"] == "zh" else " "
    paras_out = []
    for pid in meta["scope"]:
        sids = [s["id"] for s in segs if s["pid"] == pid]
        parts = []
        for i in sids:
            if revised[i]:
                parts.append(revised[i] + (seg_by[i].get("sep", joiner) if i != sids[-1] else ""))
        txt = "".join(parts).strip()
        paras_out.append({"pid": pid, "section": meta["paragraphs"][pid]["section"], "original": meta["paragraphs"][pid]["text"], "revised": txt})
    full_new = "\n".join(p["revised"] for p in paras_out)
    full_old = "\n".join(p["original"] for p in paras_out)

    # whole-text sweeps
    drift_after = pc.drift_clusters(full_new) if meta["target_lang"] == "en" else []
    gloss_after = []
    for g in gloss:
        row = {"term": g["term"], "preferred": g["preferred"], "hits_preferred_before": pc.term_hits(full_old, g["preferred"]),
               "hits_preferred_after": pc.term_hits(full_new, g["preferred"]), "forbidden_left": {}}
        for f in g["forbidden"]:
            n0, n1 = pc.forbidden_hits(full_old, f, gloss), pc.forbidden_hits(full_new, f, gloss)
            if n0 or n1:
                row["forbidden_left"][f] = f"{n0}->{n1}"
        gloss_after.append(row)
    abbr_after = pc.abbreviations([p["revised"] for p in paras_out]) if meta["target_lang"] == "en" else []
    lint_before = sum(len([x for x in s["lint"] if not x.startswith(("long sentence", "sentence starts", "glossary"))]) for s in segs)
    lint_after = 0
    for p in paras_out:
        for s in pc.split_sentences(p["revised"]):
            lint_after += len([x for x in pc.lint(s) if not x.startswith(("long sentence", "sentence starts"))])
    c_old, c_new = pc.carriers(full_old), pc.carriers(full_new)
    facts = {k: {"before": sum(c_old[k].values()), "after": sum(c_new[k].values()),
                 "lost": dict(c_old[k] - c_new[k]), "added": dict(c_new[k] - c_old[k])}
             for k in ("numbers", "citations", "pointers", "math", "latex")}
    if cross:
        for k in facts:
            facts[k]["note"] = "cross-language: compared per edited sentence only"

    n_sent = len(segs)
    changed = [r for r in records if r["gate"] != "reverted"]
    status = "complete"
    if problems or (not a.final and (hard_n or soft_n)):
        status = "needs_fix"
    summary = {
        "sentences": n_sent, "paragraphs": len(paras_out), "edited_sentences": len(changed), "reverted_edits": len(reverted),
        "unchanged_sentences": n_sent - sum(len(expand_ids(r["id"], seg_by)[0]) for r in changed),
        "hard_gate_violations": hard_n, "soft_gate_violations": soft_n, "author_queries": len(queries),
        "lint_hits_before": lint_before, "lint_hits_after": lint_after,
        "facts_preserved": {k: f"{v['after']}/{v['before']}" + ("" if not v["lost"] and not v["added"] else " CHANGED") for k, v in facts.items()},
        "edit_types": dict(sorted(__import__("collections").Counter(t for r in changed for t in r["types"]).items())),
        "length_ratio": round(len(full_new) / max(1, len(full_old)), 3),
    }

    if not a.final:
        print(f"CHECK: {len(edits)} edit blocks, {len(changed)} applied, hard={hard_n} soft={soft_n} problems={len(problems)}")
        for x in problems[:10]:
            print("  PROBLEM " + x)
        for x in report[:15]:
            print("  GATE " + x[:400])
        left = [f"{r['id']}: {', '.join(r['glossary_left'])}" for r in changed if r["glossary_left"]]
        for x in left[:8]:
            print("  GLOSSARY " + x)
        if auto:
            print(f"  AUTO-GLOSSARY: {auto} sentences had forbidden glossary variants replaced automatically (logged as terminology edits)")
        for x in gloss_skipped[:12]:
            print("  GLOSSARY LEFT (edit by hand in the read-back): " + x)
        if drift_after:
            print("  TERM DRIFT still present: " + "; ".join(" / ".join(c) for c in drift_after[:8]))
        print(f"  facts: {summary['facts_preserved']} | lint {lint_before}->{lint_after} | length ratio {summary['length_ratio']}")
        # read-back file: the whole scoped text as it now stands, sentence by sentence, for the copy-editor's second pass
        rb = ["# Read-back: the current text, sentence by sentence (* = already edited). Read it as the target journal's",
              "# copy-editor would. Write /app/work/pl/edits_fix2.md: one @@ block per sentence that still has a problem",
              "# (NEW = the full corrected sentence, starting from the CURRENT text below). If nothing is left, write the",
              "# single line NONE to edits_fix2.md. Then run apply.py again, then apply.py --final.", ""]
        for pid in meta["scope"]:
            rb.append(f"## {pid}  [{meta['paragraphs'][pid]['section']}]")
            for s_ in segs:
                if s_["pid"] != pid or not revised[s_["id"]]:
                    continue
                star = "*" if revised[s_["id"]] != s_["text"] else " "
                rb.append(f"{star}[{s_['id']}] {revised[s_['id']]}")
                hints = [x for x in pc.lint(revised[s_["id"]]) if not x.startswith(("long sentence", "sentence starts"))]
                if hints:
                    rb.append("    hints: " + "; ".join(hints[:4]))
            rb.append("")
        (work / "readback.md").write_text("\n".join(rb), encoding="utf-8")
        rb_done = (work / "edits_fix2.md").exists()
        if hard_n or soft_n or problems:
            nxt = "edits_fix3.md" if rb_done else "edits_fix.md"
            print(f"VERDICT: FIX -> write /app/work/pl/{nxt} with corrected blocks for the ids above (same @@ format; later edits_fix* files override earlier ones). "
                  "Restore the exact numbers/citations/pointers; keep the original hedge/negation/quantifier. Then run apply.py again.")
        elif not rb_done:
            print("VERDICT: CLEAN -> now the read-back pass (SKILL.md step 5): cat /app/work/pl/readback.md, write "
                  "/app/work/pl/edits_fix2.md with blocks for every sentence that still has a problem (or the single line NONE), "
                  "run apply.py again, then apply.py --final.")
        else:
            print("VERDICT: CLEAN -> run apply.py --final")
        return

    # ---------------- final outputs
    title = (f"润色稿（案例 {meta['case_id']}）" if meta["target_lang"] == "zh" else f"Polished text (case {meta['case_id']})")
    md = [f"# {title}", ""]
    last_sec = None
    for p in paras_out:
        if p["section"] and p["section"] != last_sec:
            md += [f"## {p['section']}", ""]
            last_sec = p["section"]
        md += [p["revised"].replace("\n", "\n\n"), ""]
    (out / "polished.md").write_text("\n".join(md), encoding="utf-8")

    # rebuild text-format drafts (.md/.txt/.tex) in their own format, untouched blocks kept verbatim
    rebuilt = []
    src_files = sorted({meta["paragraphs"][pid]["file"] for pid in meta["scope"]})
    for sf in src_files:
        ext = Path(sf).suffix.lower()
        if ext not in (".md", ".txt", ".tex", ".markdown", ".rst"):
            continue
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            raw = pc._read_text(Path(meta.get("input_dir", "/input")) / sf)
            blocks = pc.split_blocks(raw, prefix=f"{(re.sub(r'[^A-Za-z0-9]', '', Path(sf).stem)[:6].upper() or 'D')}-P")
            rev_by = {p["pid"]: p["revised"] for p in paras_out}
            body = "\n\n".join(rev_by.get(b["pid"], b["text"]) for b in blocks) + "\n"
            name = f"polished_{Path(sf).name}"
            (out / name).write_text(body, encoding="utf-8")
            rebuilt.append(name)
        except Exception as ex:  # noqa: BLE001
            problems.append(f"could not rebuild {sf}: {ex}")
    cmp_md = [f"# Sentence-level revision record — case {meta['case_id']}", "",
              f"Mode: {meta['mode']} ({meta['source_lang']}→{meta['target_lang']}); genre: {meta['genre']}; scope: {', '.join(meta['scope'])}.",
              f"Edited {len(changed)} of {n_sent} sentences; {len(reverted)} edits reverted by the conservation gates; "
              f"facts preserved: {summary['facts_preserved']}.", ""]
    for p in paras_out:
        cmp_md += [f"## {p['pid']} {p['section']}".rstrip(), "", "**Original**", "", p["original"], "", "**Revised**", "", p["revised"], ""]
        rows = [r for r in records if r["paragraph_id"] == p["pid"]]
        if rows:
            cmp_md += ["| id | original | revised | type | reason | gate |", "|---|---|---|---|---|---|"]
            for r in rows:
                esc = lambda s: (s or "").replace("|", "\\|").replace("\n", " ")  # noqa: E731
                cmp_md.append(f"| {r['id']} | {esc(r['original'])} | {esc(r['revised'] if r['gate'] != 'reverted' else '(reverted) ' + r['revised'])} | "
                              f"{', '.join(r['types'])} | {esc(r['reason'])} | {r['gate']} |")
            cmp_md.append("")
    if queries:
        cmp_md += ["## Author queries / human confirmation", ""] + [f"- {q['id']}: {q['query']}" for q in queries] + [""]
    (out / "revision_record.md").write_text("\n".join(cmp_md), encoding="utf-8")

    with open(out / "change_log.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "paragraph_id", "original", "revised", "types", "reason", "word_diff", "gate", "gate_findings"])
        for r in records:
            w.writerow([r["id"], r["paragraph_id"], r["original"], r["revised"], "; ".join(r["types"]), r["reason"], r["diff"],
                        r["gate"], " | ".join(r["hard"] + r["soft"] + r["strength_change_declared"] + r.get("soft_acknowledged", []))])

    with open(out / "glossary.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["term", "preferred_form", "source", "occurrences_preferred_before_after", "variants_before_after", "note"])
        for g, row in zip(gloss, gloss_after):
            note = "CONFLICT in supplied glossary: human confirmation" if g["term"].lower() in conflict_terms else ""
            w.writerow([g["term"], g["preferred"], g["file"], f"{row['hits_preferred_before']}->{row['hits_preferred_after']}",
                        "; ".join(f"{k} {v}" for k, v in row["forbidden_left"].items()), note])
        user_terms = work / "terms.csv"
        if user_terms.exists():
            for r in csv.reader(user_terms.read_text(encoding="utf-8").splitlines()):
                if r and r[0].strip() and r[0].strip().lower() not in ("term", "术语"):
                    pref = r[1] if len(r) > 1 else r[0]
                    w.writerow([r[0], pref, "built during polishing (terms.csv)", f"{pc.term_hits(full_old, pref)}->{pc.term_hits(full_new, pref)}",
                                r[2] if len(r) > 2 else "", r[3] if len(r) > 3 else ""])

    extras = {}
    exdir = work / "extra"
    if exdir.is_dir():
        for f in sorted(exdir.iterdir()):
            if f.is_file() and f.suffix.lower() in (".md", ".csv", ".txt", ".json", ".tex", ".html"):
                txt_ = f.read_text(encoding="utf-8", errors="replace")
                (out / f.name).write_text(txt_, encoding="utf-8")
                extras[f.name] = txt_[:8000]
    notes = work / "notes.md"
    if notes.exists():
        (out / "editor_notes.md").write_text(notes.read_text(encoding="utf-8"), encoding="utf-8")
    qa = {"summary": summary, "facts": facts, "glossary_conflicts": meta.get("glossary_conflicts", []), "glossary_after": gloss_after,
          "term_drift_before": meta.get("drift_clusters", []), "term_drift_after": drift_after,
          "abbreviation_issues_before": meta.get("abbreviation_issues", []), "abbreviation_issues_after": abbr_after,
          "reverted": reverted, "problems": problems}
    (out / "qa_report.json").write_text(json.dumps(qa, ensure_ascii=False, indent=1), encoding="utf-8")

    render_log = []
    if not a.no_render:
        try:
            import render  # noqa: E402
            render_log = render.render_all(str(out / "polished.md"), str(out), formats=("docx", "pdf", "png"), stem="polished")
        except Exception as ex:  # noqa: BLE001
            render_log = [f"render failed: {ex}"]

    # result.json
    human = [{"id": q["id"], "item": q["query"]} for q in queries]
    for c in meta.get("glossary_conflicts", []):
        human.append({"id": "glossary", "item": f"Supplied glossary conflict: {c}. Form used in the polished text must be confirmed."})
    for r in reverted:
        human.append({"id": r["id"], "item": "Proposed edit reverted because it changed protected content: " + "; ".join(r["why_reverted"])[:300]})
    unresolved = [f"term drift still present: {' / '.join(c)}" for c in drift_after] + [f"abbreviation: {x}" for x in abbr_after[:10]] + problems
    # ---- result.json content: the product itself, readable without opening any file
    secs, last = [], None
    for p in paras_out:
        if p["section"] and p["section"] != last:
            secs.append("## " + p["section"]); last = p["section"]
        secs.append(p["revised"])
    deliverable = {
        "polished_text": "\n\n".join(secs),
        "polished_paragraphs": [{"paragraph_id": p["pid"], "section": p["section"], "polished": p["revised"],
                                 "unchanged": p["original"].strip() == p["revised"].strip()} for p in paras_out],
        "description": f"Complete polished text of the requested scope ({len(paras_out)} paragraphs, {n_sent} sentences; "
                       f"{len(changed)} sentences edited, {summary['unchanged_sentences']} left as written). "
                       "Sentence-level original/revised/type/reason records are in change_log.sentence_revisions.",
        "language": meta["target_lang"], "genre": meta["genre"], "mode": meta["mode"], "scope": meta["scope"],
        "editor_notes": notes.read_text(encoding="utf-8")[:4000] if notes.exists() else "",
        "extra_deliverables": extras,
        "files": sorted(p.name for p in out.iterdir() if p.is_file() and p.name != "result.json"),
    }

    def ctx(text, tok, w=45):
        t = pc.norm(text)
        core = tok.split("°")[0].rstrip("%").lstrip("[").rstrip("]") if tok else ""
        m = re.search(r"(?<![\d.])" + re.escape(core) + r"(?![\d])", t) if core and re.match(r"[-+±]?\d", core) else None
        k = m.start() if m else (t.find(core) if core else -1)
        if k < 0:
            return t[:2 * w]
        return ("…" if k > w else "") + t[max(0, k - w):k + len(tok) + w] + ("…" if k + len(tok) + w < len(t) else "")

    fact_items = []
    for sg in segs:
        cur = revised.get(sg["id"]) or ""
        if not cur:
            continue
        c0 = pc.carriers(sg["text"])
        for kind in ("numbers", "citations", "pointers", "math"):
            for tok in sorted(set(c0[kind])):
                if kind == "numbers" and re.fullmatch(r"\d", tok) and len(c0[kind]) > 6:
                    continue
                shown = tok if kind != "pointers" else tok
                fact_items.append({"fact": shown, "kind": kind[:-1] if kind != "math" else "math", "sentence_id": sg["id"],
                                   "in_polished_text": ctx(cur, tok), "status": "identical to source" if pc.carriers(cur)[kind][tok] == c0[kind][tok] else "CHANGED"})
    preserved = {"summary": f"numbers {summary['facts_preserved']['numbers']}, citations {summary['facts_preserved']['citations']}, "
                            f"figure/table/equation pointers {summary['facts_preserved']['pointers']}, math {summary['facts_preserved']['math']} "
                            "preserved (machine-checked per sentence; any edit that changed one was reverted)",
                 "facts": fact_items[:150], "facts_total": len(fact_items),
                 "claim_strength": "hedges, boosters, negation, causal/associative wording, quantifier classes and statistical terms "
                                   "compared per edited sentence; deliberate changes are listed in human_confirmation",
                 "terminology": [{"term": g["term"], "preferred": g["preferred"], "occurrences_before_after": f"{r['hits_preferred_before']}->{r['hits_preferred_after']}",
                                  "variants_left": r["forbidden_left"]} for g, r in zip(gloss, gloss_after)]}

    def check_note(orig, new):
        c0, c1 = pc.carriers(orig), pc.carriers(new)
        kept = []
        for kind in ("numbers", "citations", "pointers", "math"):
            toks = sorted(c0[kind])
            if toks:
                kept.append(", ".join(toks[:8]) + (" …" if len(toks) > 8 else ""))
        hed = sorted(c0["hedge"]) + sorted(c0["booster"])
        parts = []
        parts.append(("protected tokens identical: " + "; ".join(kept)) if kept else "no numbers/citations/pointers in sentence")
        parts.append(f"negation {c0['negation']}->{c1['negation']}")
        if hed:
            parts.append("strength words kept: " + ", ".join(hed[:6]))
        return "; ".join(parts)

    evidence = []
    for r in records:
        ids_ = expand_ids(r["id"], seg_by)[0]
        loc = f"{seg_by[ids_[0]]['file']}#{r['paragraph_id']}, sentence {', '.join(i.rsplit('.', 1)[1] for i in ids_)}"
        evidence.append({"sentence_id": r["id"], "source_locator": loc, "source_text": r["original"], "polished_text": r["revised"],
                         "check": ("REVERTED to source: " + "; ".join(r["hard"] + r["soft"])) if r["gate"] == "reverted" else check_note(r["original"], r["revised"])})
    untouched = [s["id"] for s in segs if not any(s["id"] in expand_ids(r["id"], seg_by)[0] for r in changed)]
    evidence.append({"unchanged_sentences": untouched, "note": "kept verbatim from the source; no edit needed"})

    revisions = []
    for r in records:
        e = {"id": r["id"], "original": r["original"], "revised": r["revised"], "change_type": r["types"], "reason": r["reason"],
             "what_changed": r["diff"], "gate": r["gate"]}
        if r["strength_change_declared"]:
            e["strength_note"] = r["strength_change_declared"]
        if r.get("soft_acknowledged"):
            e["gate_note"] = r["soft_acknowledged"]
        revisions.append(e)
    change_log = {"sentence_revisions": revisions,
                  "author_queries_and_human_confirmation": human, "unresolved": unresolved, "summary": summary,
                  "method": "sentence-level minimal editing; deterministic conservation gates (numbers/units, citations, figure/table "
                            "pointers, math, LaTeX commands, negation, hedge/booster strength, causality, quantifiers, statistical terms); "
                            "glossary-driven terminology sweep; violating edits reverted and logged"}
    result = {"case_id": meta["case_id"]}
    contract = meta.get("output_contract") or {}
    if not isinstance(contract, dict):  # segments.json written by an older prepare
        contract = cc.contract_dict({"output_contract": contract})
    for k in cc.id_aliases(list(contract.items())):
        result[k] = meta["case_id"]
    default = {"deliverable": deliverable, "preserved_facts": preserved, "evidence_map": evidence, "change_log": change_log}
    for k in contract:
        if k == "case_id" or k in result:
            continue
        kl = k.lower()
        if k in default:
            result[k] = default[k]
        elif re.search(r"change|log|edit|diff|note|修改|记录|说明", kl):
            result[k] = change_log
        elif re.search(r"deliver|text|manuscript|polish|revis|output|result|产物|文本|稿", kl):
            result[k] = deliverable
        elif re.search(r"fact|preserv|事实|保留", kl):
            result[k] = preserved
        elif re.search(r"evidence|source|map|证据|来源|映射", kl):
            result[k] = evidence
        elif re.search(r"term|gloss|术语", kl):
            result[k] = gloss_after
        elif re.search(r"confirm|query|uncertain|issue|gap|人工|确认|问题", kl):
            result[k] = human + [{"item": u} for u in unresolved]
        elif re.search(r"status|状态", kl):
            result[k] = status
        else:
            result[k] = {"see": "deliverable / change_log", "summary": summary}
    for k, v in default.items():
        result.setdefault(k, v)
    result["status"] = status if not problems else "partial"
    if not segs:
        result["status"] = "input_error"
        problems.append("no text to polish was found in /input (no material paragraphs, draft file or inline draft text)")
    result["status_note"] = ("all edits passed the gates or were reverted; see change_log.unresolved for open items" if not problems
                             else "issues: " + "; ".join(problems)[:400])
    result["human_confirmation"] = human
    result["qa_summary"] = summary
    rp = out / "result.json"
    txt = json.dumps(result, ensure_ascii=False, indent=1)
    if len(txt) > 90000:  # keep result.json compact; full record stays in change_log.csv / revision_record.md
        for e in result.get("evidence_map", []):
            if isinstance(e, dict):
                e.pop("polished_text", None)
        result["preserved_facts"]["facts"] = result["preserved_facts"]["facts"][:60]
        txt = json.dumps(result, ensure_ascii=False, indent=1)
    if len(txt) > 90000:
        for e in result["change_log"]["sentence_revisions"]:
            e.pop("what_changed", None)
        txt = json.dumps(result, ensure_ascii=False, indent=1)
    rp.write_text(txt, encoding="utf-8")
    print(f"FINAL: status={result['status']} edited={len(changed)}/{n_sent} reverted={len(reverted)} queries={len(human)} "
          f"facts={summary['facts_preserved']} lint {lint_before}->{lint_after} result.json={len(txt)//1024} KB "
          f"files={deliverable['files']} ({time.monotonic()-T0:.0f}s)")
    if unresolved:
        print("open items (already recorded in result.json for the human reviewer; no action needed): " + " | ".join(unresolved[:6]))
    print("DONE: all deliverables are written. Do not inspect or edit them further; finish with a short summary.")


if __name__ == "__main__":
    main()
