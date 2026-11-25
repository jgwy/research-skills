"""Digest and draft-findings builders for rd_init.py (bounded-size briefing files). Not run directly."""
import csv
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rd_common import (DEFAULT_CASE, DEFAULT_OUT, DEFAULT_WORK, detect_language, norm_text, now,  # noqa: E402,F401
                       parse_numbers, read_json, read_text, write_json, write_text)

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None
from rd_extract import TEST_RE  # noqa: E402


CHUNK_CHARS = 7000  # every part must fit one tool result (8192 chars)


def write_chunked(path, text, limit=CHUNK_CHARS):
    """Write text so that every file can be read whole in one tool call: <stem>.md holds part 1 and names the rest
    (<stem>_02.md, <stem>_03.md ...). Splits at line boundaries; a single over-long line is hard-split."""
    stem, ext = os.path.splitext(path)
    for old in glob.glob(stem + "_[0-9][0-9]" + ext):
        os.remove(old)
    lines = []
    for ln in text.split("\n"):
        while len(ln) > limit - 200:
            lines.append(ln[:limit - 200])
            ln = ln[limit - 200:]
        lines.append(ln)
    parts, cur = [], ""
    for ln in lines:
        if cur and len(cur) + len(ln) + 1 > limit - 200:
            parts.append(cur)
            cur = ""
        cur += ln + "\n"
    if cur.strip() or not parts:
        parts.append(cur)
    names = [path] + [f"{stem}_{i:02d}{ext}" for i in range(2, len(parts) + 1)]
    for i, (nm, body) in enumerate(zip(names, parts)):
        if len(parts) > 1:
            nxt = (f"\n[part {i + 1}/{len(parts)}; CONTINUED in {os.path.basename(names[i + 1])}]"
                   if i + 1 < len(parts) else f"\n[part {i + 1}/{len(parts)}; end]")
            body += nxt + "\n"
        write_text(nm, body)
    return names


def clip(s, n):
    s = s.replace("\n", " ")
    return s if len(s) <= n else s[:n] + " ..."


PVAL_RE = re.compile(r"(?<![A-Za-z])[pP]\s*(?:-?value)?\s*(<=|>=|[<>=≤≥])\s*(0?\.\d+|1\.0+|0)")
SIGN_RE = re.compile(r"significan|显著|统计学意义|\br\s*=\s*-?0?\.\d|\bCI\b|置信区间", re.I)
FIGLAB_RE = re.compile(r"(?:Fig(?:ure)?s?\.?|Table|图|表)\s*S?\d+[A-Za-z]?", re.I)
METHODS_RE = re.compile(r"method|statistic|材料与方法|方法|统计分析", re.I)


def draft_findings(units, figures, max_n=16):
    """Candidate findings for the agent to edit (work/findings_draft.json): sentences that report a test, P value,
    CI or correlation, outside Methods, references, case.json and any supplied draft. Heuristic, never final."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rd_check import sentences  # noqa: E402
    out, seen = [], set()
    for u in units:
        if u["kind"] in ("reference",) or u["kind"].startswith("case:") or re.search(r"draft|初稿|草稿", u["file"], re.I):
            continue
        if METHODS_RE.search(u.get("section") or "") and u["kind"] not in ("caption", "table"):
            continue
        for snt in sentences(u["text"]):
            if len(snt) < 25 or not (PVAL_RE.search(snt) or SIGN_RE.search(snt)):
                continue
            key = snt[:80]
            if key in seen:
                continue
            seen.add(key)
            pm = PVAL_RE.search(snt)
            tm = TEST_RE.search(snt)
            fm = FIGLAB_RE.search(snt)
            nums = [n["raw"] for n in parse_numbers(snt)][:6]
            loc = u.get("pid") or (u["file"] + (f" p{u['page']}" if u.get("page") is not None else "") + f" b{u['block']}")
            out.append({"id": f"R{len(out) + 1}", "statement": clip(snt, 220), "source": loc,
                        "figure": fm.group(0) if fm else "", "test": tm.group(0) if tm else "",
                        "p": (pm.group(1).replace("=", "") + pm.group(2)) if pm else "",
                        "values": nums, "_auto": True})
            if len(out) >= max_n:
                return out
    return out


def make_digest(case, case_id, contract, instruction, lang, mode, inventory, figures, tables, figvec, stat_units, refs,
                facts, warnings, gaps, units, work_dir="."):
    L = []
    L.append(f"# Case digest: {case_id}\n")
    L.append(f"- output language: **{lang}** (from the instruction; follow any explicit instruction over this guess)")
    L.append(f"- mode guess: **{mode}** (write = draft from materials; revise = improve a supplied draft and log diffs)")
    L.append(f"- output_contract keys: {', '.join(contract.keys()) or '(none given: use the default contract)'}")
    for k, v in contract.items():
        L.append(f"  - `{k}`: {clip(str(v), 200)}")
    L.append("\n## Instruction (verbatim)\n")
    L.append(instruction.strip() or "(no instruction field; read case.json)")
    cons = read_json(os.path.join(work_dir, "consistency.json"), {}) or {}
    if cons.get("scope"):
        L.append(f"\n**In scope (named by the instruction / supplied files): {', '.join(cons['scope'])}.** Report every one "
                 "of them; other figures/tables only as context.")
    chk = [g for g in gaps if g.startswith("CHECK ")]
    if chk:
        L.append("\n## Source-consistency checks (each MUST be handled: one plain clause in the text where the value is "
                 "used, plus one human_confirmation item; never copy the faulty value as if valid)\n")
        L += [f"- {g[6:]}" for g in chk]
        gaps = [g for g in gaps if not g.startswith("CHECK ")]
    other = {k: v for k, v in case.items() if k not in ("task_instruction", "instruction", "output_contract", "case_id")}
    if other:
        L.append("\n## Other case.json fields (truncated)\n")
        L.append("```json\n" + clip(json.dumps(other, ensure_ascii=False, indent=1), 3500) + "\n```")
    L.append("\n## Materials\n")
    for i in inventory:
        L.append(f"- {i['file']} ({i['type']}, {i['bytes']} B" + (f", {i.get('pages')} pages" if i.get('pages') else "")
                 + (f", ERROR {i['error']}" if i.get("error") else "") + ")")
    secs = {}
    for u in units:
        if u["section"] and u["page"] is not None:
            secs.setdefault(u["file"], {}).setdefault(u["section"], u["page"])
    for f, s in secs.items():
        L.append(f"  - sections in {f}: " + ", ".join(f"{k} (p{v})" for k, v in s.items()))
    L.append("\n## Figures and tables (captions = the only legitimate source for error-bar meaning, n and tests)\n")
    for e in sorted(figures.values(), key=lambda x: (x["is_table"], int(re.sub(r"\D", "", x["label"]) or 0), x["label"])):
        flags = []
        flags.append("error bars: " + ("/".join(e["errbar"]) if e["errbar"] else
                                       ("UNDEFINED" if e["errbar_mentioned_undefined"] else "not mentioned")))
        if e["n"]:
            flags.append("n=" + ",".join(e["n"]))
        if e["tests"]:
            flags.append("tests: " + ", ".join(e["tests"]))
        if e["sig_markers"]:
            flags.append("significance markers present")
        if e["panels"]:
            flags.append("panels " + "".join(e["panels"]))
        if e.get("caption_missing"):
            flags = ["NO CAPTION SUPPLIED (the text below is body text citing it, not a caption)"]
        L.append(f"- **{e['label']}** [{e['locs'][0]}] {'; '.join(flags)}\n  > {clip(e['caption'], 700)}")
    if tables:
        L.append("\n## Extracted tables (CSV under work/tables; cite them as Table N and check every value)\n")
        for t in tables[:25]:
            L.append(f"- {t['csv']} ({t['rows']}x{t['cols']}) from {t['file']}" + (f" p{t['page']}" if t.get('page') else "")
                     + f": {clip(json.dumps(t['head'], ensure_ascii=False), 300)}")
    if figvec:
        L.append("\n## Vector chart readout (approximate values recovered from PDF drawing commands; see figvec.json)\n")
        for c in figvec[:12]:
            L.append(f"- {c['loc']}: axis {c['axis_range']} ({c['n_ticks']} ticks, fit R2={c['r2']}); "
                     f"{len(c['bars'])} bars: " + "; ".join(
                         f"{b.get('label') or '#' + str(k + 1)}={b['value']:.3g}" + (f" (+{b['err']:.2g})" if b.get('err') else "")
                         for k, b in enumerate(c['bars'][:14])) + f"; resolution +-{c['resolution']:.2g}")
        L.append("  Use these only as 'approximately X (read from Fig. N)' and list them for human confirmation, "
                 "unless the same number also appears in text or a table.")
    if os.path.exists(os.path.join(work_dir, "recomputed_stats.md")):
        L.append("\n## Statistics recomputed from raw data (kind=computed facts; cite as 'computed from <file>')\n")
        L.append(open(os.path.join(work_dir, "recomputed_stats.md"), encoding="utf-8").read()[:6000])
    drafts = [u for u in units if re.search(r"draft|\u521d\u7a3f|\u8349\u7a3f", u["file"], re.I)]
    if drafts:
        L.append("\n## Supplied draft to revise (keep a sentence-level change log: before -> after -> reason)\n")
        for u in drafts:
            L.append(f"[{u.get('pid') or u['file']}] {u['text']}")
    L.append(f"\n## Statistical statements in the materials ({len(stat_units)} units; first 60)\n")
    for u in stat_units[:60]:
        loc = (u.get("pid") or (u["file"] + (f" p{u['page']}" if u["page"] is not None else ""))) + (f" [{clip(u['section'], 40)}]" if u["section"] else "")
        L.append(f"- [{u['uid']} | {loc}] {clip(u['text'], 320)}")
    L.append(f"\n## References in the materials ({len(refs)}; only these may be cited)\n")
    for r in refs[:40]:
        L.append(f"- [{r['rid']}] {clip(r['text'], 160)}")
    if len(refs) > 40:
        L.append(f"- ... {len(refs) - 40} more in refs.json")
    n_fig_only = len([e for e in figures.values() if not e["is_table"]])
    L.append(f"\n## Fact base\n\n{len(facts)} numbers indexed in facts.jsonl (fid, raw, unit, kinds, loc, context). "
             f"{n_fig_only} figures detected. Every number you write must be one of these (or a derivation you log).")
    if warnings or gaps:
        L.append("\n## Gaps and warnings (carry each into the change log / human-confirmation list)\n")
        for w in warnings + gaps:
            L.append(f"- {w}")
    nd = len(read_json(os.path.join(work_dir, "findings_draft.json"), {"findings": []}).get("findings", []))
    L.append(f"\n## Next\n\nwork/findings_draft.json holds {nd} auto-extracted candidate findings (sentence, locator, "
             "P, test, numbers). Start from it: copy to work/findings.json, delete what the section will not report, "
             "rewrite each statement in one neutral line, set design, groups/comparison, errbar, add missing "
             "non-significant and figure-only results (tier FIG-ONLY), drop the _auto keys. Then run rd_ledger.py.")
    s = "\n".join(L)
    if len(s) > 45000:
        s = s[:45000] + "\n\n[digest truncated; grep work/text/ and facts.jsonl for the rest]\n"
    return s
