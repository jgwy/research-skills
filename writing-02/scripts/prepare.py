#!/usr/bin/env python3
"""prepare.py: step 1 of the academic-polishing skill.

Reads /input/case.json and every supplied file, finds the text to polish (paragraph ids or ranges named in the
instruction; otherwise every body paragraph), splits it into numbered sentences, and writes:
  /app/work/pl/segments.json     sentences with ids <paragraph_id>.S<nn> and their meaning carriers
  /app/work/pl/batch_<k>.md      the sentences to edit, with lint hints (each file < 7 KB, read one per call)
  /app/output/result.json        early skeleton: case_id + every output_contract key, status in_progress
and prints a digest (<= ~3.5 KB): mode, language, genre, scope, glossary + conflicts, term drift, abbreviation
issues, style-guide excerpt, batch list.

Usage: python3 prepare.py [--input /input] [--work /app/work/pl] [--out /app/output] [--batch-chars N]
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plcore as pc
import casecontract as cc  # noqa: E402

GENRES = [
    ("reviewer_response", r"审稿|回复|response to review|rebuttal"),
    ("grant", r"基金|申请书|grant|proposal|标书"),
    ("thesis", r"学位论文|毕业论文|thesis|dissertation"),
    ("abstract", r"摘要|abstract"),
    ("journal_article", r"期刊|论文|journal|manuscript|paper|投稿"),
]


def detect(instr, text_zh):
    low = (instr or "").lower()
    mode = "polish"
    if re.search(r"译为|翻译|中译英|英译中|translate|translation", low):
        mode = "translate+polish"
    target_lang = "zh" if text_zh else "en"
    if re.search(r"译为英文|英文润色|中译英|into english|英文期刊|英文学术", low):
        target_lang = "en"
    if re.search(r"译为中文|英译中|into chinese|中文润色|中文学术", low):
        target_lang = "zh"
    hits = [g for g, rx in GENRES if re.search(rx, low)]
    genre = "+".join(hits[:2]) if hits else "journal_article (default; genre not stated)"
    return mode, target_lang, genre


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work/pl")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--batch-chars", type=int, default=0)
    a = ap.parse_args()
    work, out = Path(a.work), Path(a.out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    for old in work.glob("batch_*.md"):
        old.unlink()

    L = pc.load_case(a.input)
    case = L["case"]
    instr = case.get("task_instruction") or case.get("instruction") or case.get("task") or ""
    paras = L["paragraphs"]
    scope = pc.scope_ids(instr, paras)
    scope_note = "paragraph ids named in the instruction"
    if not scope:
        scope = [p["pid"] for p in paras if p.get("kind") not in ("table", "heading", "reference", "references")]
        scope_note = "no ids named: every body paragraph/caption (tables, headings, references excluded)"
    by = {p["pid"]: p for p in paras}
    sc_text = "\n".join(by[i]["text"] for i in scope)
    text_zh = pc.is_zh(sc_text)
    mode, target_lang, genre = detect(instr, text_zh)

    segs = []
    for pid in scope:
        p = by[pid]
        sents = pc.split_sentences(p["text"])
        pos = 0
        for k, s in enumerate(sents, 1):
            j = p["text"].find(s, pos)
            end = (j + len(s)) if j >= 0 else pos
            nxt = p["text"].find(sents[k], end) if k < len(sents) else -1
            gap = p["text"][end:nxt] if (j >= 0 and nxt >= end) else ""
            pos = end
            sep = "\n" if "\n" in gap else ("" if pc.is_zh(s) and not gap else " ")
            segs.append({"id": f"{pid}.S{k:02d}", "pid": pid, "section": p.get("section", ""), "kind": p.get("kind", ""),
                         "file": p.get("file", ""), "text": s, "sep": sep, "lint": pc.lint(s)})

    gloss = pc.load_glossary(L["glossary_files"])
    conflicts = pc.glossary_conflicts(gloss)
    for s_ in segs:
        for g in gloss:
            for f in g["forbidden"]:
                if pc.forbidden_hits(s_["text"], f, gloss):
                    cf = " (CONFLICTING glossary rows: pick one form for the whole text and FLAG it)" if any(g["term"] in c for c in conflicts) else ""
                    s_["lint"].append(f"glossary: '{f}' -> '{g['preferred']}'{cf}")
    conflicts = pc.glossary_conflicts(gloss)
    drift = pc.drift_clusters(sc_text)
    abbr = pc.abbreviations([by[i]["text"] for i in scope]) if not text_zh else []
    gloss_hits = []
    for g in gloss:
        for f in g["forbidden"]:
            n = pc.forbidden_hits(sc_text, f, gloss)
            if n:
                gloss_hits.append(f"'{f}' x{n} -> '{g['preferred']}'")
    style = ""
    for sf in L["style_files"]:
        style += f"--- {Path(sf).name} ---\n" + pc._read_text(sf)[:1500] + "\n"

    # batches
    limit = a.batch_chars or (1900 if text_zh else 4300)
    batches, cur, size = [], [], 0
    for s in segs:
        if cur and size + len(s["text"]) > limit and cur[-1]["pid"] != s["pid"] or (cur and size + len(s["text"]) > limit * 1.6):
            batches.append(cur); cur, size = [], 0
        cur.append(s); size += len(s["text"])
    if cur:
        batches.append(cur)
    for k, b in enumerate(batches, 1):
        lines = [f"# batch {k}/{len(batches)}  (write your edits to /app/work/pl/edits_{k:02d}.md)", ""]
        last = None
        for s in b:
            if s["pid"] != last:
                lines.append(f"## {s['pid']}  [{s['section']}]".rstrip())
                last = s["pid"]
            lines.append(f"[{s['id']}] {s['text']}")
            if s["lint"]:
                lines.append("    hints: " + "; ".join(s["lint"][:6]))
        (work / f"batch_{k:02d}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    cid_val, cid_key = cc.case_id_info(case)
    contract = cc.contract_dict(case)
    meta = {"case_id": cid_val, "case_id_key": cid_key, "input_dir": str(Path(a.input).resolve()), "mode": mode, "source_lang": "zh" if text_zh else "en", "target_lang": target_lang,
            "genre": genre, "scope": scope, "scope_note": scope_note, "sources": L["sources"], "glossary_files": L["glossary_files"],
            "style_files": L["style_files"], "other_files": L["other_files"], "glossary": gloss, "glossary_conflicts": conflicts,
            "drift_clusters": drift, "abbreviation_issues": abbr, "glossary_hits": gloss_hits, "batches": len(batches),
            "instruction": instr, "output_contract": contract,
            "paragraphs": {pid: {"section": by[pid].get("section", ""), "kind": by[pid].get("kind", ""), "file": by[pid].get("file", ""),
                                 "text": by[pid]["text"]} for pid in scope}}
    (work / "segments.json").write_text(json.dumps({"meta": meta, "segments": segs}, ensure_ascii=False, indent=1), encoding="utf-8")

    # early result.json skeleton
    rp = out / "result.json"
    if not rp.exists():
        skel = {"case_id": cid_val}
        for k in cc.id_aliases(list(contract.items())):
            skel[k] = cid_val
        for k in contract:
            if k != "case_id" and k not in skel:
                skel[k] = "in progress: polishing not finished yet (see status)"
        skel["status"] = "in_progress"
        rp.write_text(json.dumps(skel, ensure_ascii=False, indent=1), encoding="utf-8")

    # digest
    P = print
    P(f"CASE {cid_val} | mode={mode} | source_lang={'zh' if text_zh else 'en'} -> target_lang={target_lang} | genre={genre}")
    P(f"scope ({scope_note}): {len(scope)} paragraphs, {len(segs)} sentences, {len(sc_text)} chars")
    P("  " + ", ".join(scope[:40]) + (" ..." if len(scope) > 40 else ""))
    if not segs:
        P("!! NO TEXT FOUND TO POLISH. Inspect /input yourself (ls -la /input); if the text really is missing, finish with "
          "status input_error and explain in result.json.")
    P(f"files: sources={L['sources']} glossary={[Path(x).name for x in L['glossary_files']]} style={[Path(x).name for x in L['style_files']]} other={L['other_files'][:8]}")
    if gloss:
        P(f"GLOSSARY ({len(gloss)} rows): " + "; ".join(f"{g['term']} => {g['preferred']}" + (f" (not: {', '.join(g['forbidden'])})" if g['forbidden'] else "") for g in gloss[:20]))
    gnotes = [f"{g['term']}: {v}" for g in gloss for k, v in g.get("other", {}).items() if v and str(v).strip() and not str(v).strip().lower().startswith(("team", "list"))]
    if gnotes:
        P("GLOSSARY NOTES (rules to apply, e.g. define at first use / counterpart terms): " + "; ".join(gnotes[:20]))
    if conflicts:
        P("!! GLOSSARY CONFLICTS (do not pick silently: choose one form, say why, list it as a human-confirmation item): " + " | ".join(conflicts))
    if gloss_hits:
        P("forbidden glossary variants present in the draft: " + "; ".join(gloss_hits[:15]))
    if drift:
        P("TERM DRIFT (same concept, several spellings): " + "; ".join(" / ".join(c) for c in drift[:15]))
    if abbr:
        P("ABBREVIATIONS: " + "; ".join(abbr[:12]))
    if style:
        P("STYLE GUIDE excerpt:\n" + style[:1200])
    nlint = sum(1 for s in segs if s["lint"])
    P(f"lint hints on {nlint}/{len(segs)} sentences (shown under each sentence in the batch files; hints are candidates, not verdicts)")
    P(f"BATCHES: {len(batches)} -> " + ", ".join(f"/app/work/pl/batch_{k:02d}.md" for k in range(1, len(batches) + 1)))
    P("The batch files contain every sentence in scope, grouped by paragraph: do not open material.json or the scripts.")
    P("NEXT: read one batch, write /app/work/pl/edits_<k>.md in the @@ format (see SKILL.md), repeat; then run apply.py.")


if __name__ == "__main__":
    main()
