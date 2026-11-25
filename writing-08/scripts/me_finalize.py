#!/usr/bin/env python3
"""Step 3: assemble the Methods & Experiments chapter, insert the ledger tables, audit, render and publish.

Usage: python3 -B me_finalize.py [--work /app/work] [--out /app/output] [--stem methods_experiments] [--no-render]

Inputs (work dir): sections/*.md (assembled in name order), ledger.json (from me_ledger.py), units.jsonl, facts.jsonl,
align.json, coverage.json, me_state.json; optional extra.json ({contract_key: value}).
Table placeholders the sections may contain (each replaced by a table built from the ledger, so text and tables
cannot drift): {{STEPS_TABLE}} {{PARAM_TABLE}} {{DATASET_TABLE}} {{CONTROL_TABLE}} {{REPRO_CHECKLIST}} {{QUESTIONS}}.
PARAM_TABLE, REPRO_CHECKLIST and QUESTIONS are appended at the end when the sections do not place them.
Outputs (out dir): <stem>.md/.docx/.pdf/_preview-*.png, parameter_table.csv, element_ledger.json,
reproducibility_checklist.md, author_questions.md, evidence_map.json/.md, change_log.md, verification_report.md,
result.json (case_id + every output_contract key + status, compact). Safe to rerun.
"""
import argparse
import csv
import difflib
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from me_common import DEFAULT_OUT, DEFAULT_WORK, elapsed_note, now, read_json, read_text, write_json, write_text  # noqa: E402
import me_check  # noqa: E402

ANCHOR = re.compile(r"\s*\[\[([^\[\]]+)\]\]")
PH = re.compile(r"\{\{\s*([A-Z_]+)\s*\}\}")
L = {
    "en": {"id": "ID", "param": "Parameter", "value": "Value", "unit": "Unit", "applies": "Applies to", "src": "Source",
           "status": "Status", "step": "Step", "input": "Input", "action": "Operation", "output": "Output", "check": "Check / decision",
           "dataset": "Data / sample set", "version": "Version", "size": "Size", "split": "Split", "prep": "Preprocessing",
           "use": "Use", "baseline": "Control / baseline", "budget": "Same budget/conditions", "metric": "Metric",
           "stats": "Statistics", "item": "Item", "param_h": "Parameter table (values with sources)",
           "repro_h": "Reproducibility checklist", "q_h": "Items for author confirmation",
           "st": {"sourced": "sourced", "conflict": "CONFLICT - confirm", "author-confirm": "to confirm", "missing": "MISSING - confirm",
                  "derived": "derived"}},
    "zh": {"id": "编号", "param": "参数", "value": "取值", "unit": "单位", "applies": "作用对象", "src": "来源", "status": "状态",
           "step": "步骤", "input": "输入", "action": "操作", "output": "输出", "check": "判断条件", "dataset": "数据/样本集",
           "version": "版本", "size": "规模", "split": "划分", "prep": "预处理", "use": "用途", "baseline": "对照/基线",
           "budget": "是否同条件/同预算", "metric": "指标", "stats": "统计方式", "item": "项目",
           "param_h": "参数表（取值与来源）", "repro_h": "复现清单", "q_h": "待作者确认事项",
           "st": {"sourced": "已核对", "conflict": "冲突，待确认", "author-confirm": "待确认", "missing": "缺失，待确认",
                  "derived": "推导值"}},
}


def cell(x):
    if isinstance(x, list):
        x = "; ".join(map(str, x))
    return re.sub(r"\s+", " ", str(x if x is not None else "")).replace("|", "/").strip() or "-"


def srcs(it):
    return cell([s for s in (it.get("src") or [])])


def table(head, rows):
    if not rows:
        return ""
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def build_tables(led, lang):
    t = L[lang]
    st = lambda s: t["st"].get(str(s or "sourced").lower(), str(s or ""))
    tabs = {}
    tabs["STEPS_TABLE"] = table([t["step"], t["input"], t["action"], t["output"], t["check"], t["src"]],
                                [[f"{s.get('id')} {s.get('name', '')}", s.get("input"), s.get("action"), s.get("output"),
                                  s.get("check"), srcs(s)] for s in led.get("steps", [])])
    tabs["PARAM_TABLE"] = table([t["id"], t["param"], t["value"], t["unit"], t["applies"], t["src"], t["status"]],
                                [[p.get("id"), p.get("name"), p.get("value"), p.get("unit"), p.get("applies_to"), srcs(p),
                                  st(p.get("status"))] for p in led.get("parameters", [])])
    tabs["DATASET_TABLE"] = table([t["id"], t["dataset"], t["version"], t["size"], t["split"], t["prep"], t["use"], t["src"]],
                                  [[d.get("id"), d.get("name"), d.get("version"), d.get("size"), d.get("split"),
                                    d.get("preprocessing"), d.get("use"), srcs(d)] for d in led.get("datasets", [])])
    tabs["CONTROL_TABLE"] = table([t["id"], t["baseline"], t["version"], t["budget"], t["metric"], t["stats"], t["src"]],
                                  [[c.get("id"), c.get("baseline"), c.get("version"), c.get("same_budget"), c.get("metric"),
                                    c.get("statistics"), srcs(c)] for c in led.get("controls", [])])
    rep = led.get("reproducibility", []) + [dict(e, item=e.get("item")) for e in led.get("setup", [])
                                            if str(e.get("status", "")).lower() != "sourced"]
    tabs["REPRO_CHECKLIST"] = table([t["item"], t["value"], t["src"], t["status"]],
                                    [[r.get("item"), r.get("value") or "-", srcs(r), st(r.get("status"))] for r in rep])
    qs = []
    for i, q in enumerate(led.get("questions", []), 1):
        qs.append(f"{i}. **{cell(q.get('id') or 'Q' + str(i))} {cell(q.get('topic') or '')}**: {cell(q.get('question'))}"
                  + (f" ({cell(q.get('why'))}; {srcs(q)})" if q.get("why") or q.get("src") else ""))
    tabs["QUESTIONS"] = "\n".join(qs)
    return tabs


def assemble(work, led, lang):
    secs = sorted(glob.glob(os.path.join(work, "sections", "*.md")))
    body = "\n\n".join(read_text(p).strip() for p in secs) if secs else read_text(os.path.join(work, "draft.md"))
    tabs = build_tables(led, lang)
    used = set()

    def sub(m):
        k = m.group(1)
        if k in tabs:
            used.add(k)
            return "\n\n" + (tabs[k] or ("(none)" if lang == "en" else "（无）")) + "\n\n"
        return m.group(0)
    body = PH.sub(sub, body)
    # confirmation marks written with double brackets would be stripped as anchors: keep them visible
    body = re.sub(r"\[\[\s*((?:待作者确认|待确认|需作者确认|to be confirmed|TO CONFIRM|TBC)[^\[\]]*)\]\]", r"[\1]", body, flags=re.I)
    t = L[lang]
    tail = []
    if "PARAM_TABLE" not in used and tabs["PARAM_TABLE"]:
        tail.append(f"## {t['param_h']}\n\n{tabs['PARAM_TABLE']}")
    if "REPRO_CHECKLIST" not in used and tabs["REPRO_CHECKLIST"]:
        tail.append(f"## {t['repro_h']}\n\n{tabs['REPRO_CHECKLIST']}")
    if "QUESTIONS" not in used and tabs["QUESTIONS"]:
        tail.append(f"## {t['q_h']}\n\n{tabs['QUESTIONS']}")
    full = body.strip() + ("\n\n" + "\n\n".join(tail) if tail else "") + "\n"
    full = re.sub(r"\n{3,}", "\n\n", full)
    write_text(os.path.join(work, "draft_full.md"), full)
    return full, tabs, used


def count_len(text):
    body = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(("|", "#")))
    return len(re.findall(r"[一-鿿]", body)), len(re.findall(r"[A-Za-z]+(?:'[a-z]+)?", body))


STOP = {"with", "that", "this", "were", "was", "from", "using", "used", "each", "into", "after", "before", "their",
        "which", "these", "those", "have", "been", "also", "than", "then", "only", "both", "such", "under", "within"}


def best_sentence(src, statement, value=None):
    """The verbatim source sentence that best supports a statement: shared numbers first, then shared terms.
    Returns (sentence, basis); basis says how it was matched so a reader can judge the link."""
    src = re.sub(r"\s+", " ", src or "").strip()
    if not src:
        return None, "no source text"
    sents = [x.strip() for x in re.split(r"(?<=[.!?\u3002])\s+|\n|(?<=\u3002)", src) if x and x.strip()] or [src]
    nums = {round(n["value"], 6) for n in me_check.masked_numbers(statement or "")}
    if value:
        nums |= {round(n["value"], 6) for n in me_check.masked_numbers(str(value))}
    cjk = bool(re.search(r"[\u4e00-\u9fff]", statement or ""))
    trx = r"[A-Za-z][A-Za-z0-9/\-]{1,}" if cjk else r"[A-Za-z][A-Za-z\-]{3,}"  # zh text: match acronyms (HbA1c, BMI, NaCl)
    terms = {w.lower() for w in re.findall(trx, statement or "")} - STOP
    best, score, basis = sents[0], 0, "paragraph cited (no shared number or term)"
    for x in sents:
        xn = {round(n["value"], 6) for n in me_check.masked_numbers(x)}
        sn = len(nums & xn)
        st = len(terms & {w.lower() for w in re.findall(trx, x)})
        sc = sn * 5 + st
        if sc > score:
            best, score = x, sc
            basis = f"{sn} shared number(s)" + (f", {st} shared term(s)" if st else "") if sn else f"{st} shared term(s)"
    return best[:320], basis


def fit_result(result, budget=int(os.environ.get('ME_RESULT_BYTES', '100000'))):
    def size():
        return len(json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))
    guard = 0
    while size() > budget and guard < 40:
        guard += 1
        key, best = None, 0
        for k, v in result.items():
            if k in ("case_id", "status") or (isinstance(v, dict) and ("text" in v or "sections" in v)):
                continue
            n = len(json.dumps(v, ensure_ascii=False))
            if n > best:
                key, best = k, n
        if key is None:
            break
        v = result[key]
        if isinstance(v, list) and len(v) > 5:
            keep = max(5, len(v) // 2)
            result[key] = v[:keep] + [{"truncated": f"{len(v) - keep} more items in the output files"}]
        elif isinstance(v, dict):
            sub = max(v, key=lambda x: len(json.dumps(v[x], ensure_ascii=False)))
            sv = v[sub]
            if isinstance(sv, list) and len(sv) > 5:
                v[sub] = sv[:max(5, len(sv) // 2)] + ["... shortened; full list in the output files"]
            elif isinstance(sv, str) and len(sv) > 2000:
                v[sub] = sv[:2000] + " ... [shortened]"
            else:
                break
        else:
            break
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--stem", default="methods_experiments")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    work, out = a.work, a.out
    os.makedirs(out, exist_ok=True)
    state = read_json(os.path.join(work, "me_state.json"), {}) or {}
    case = read_json(state.get("case_path", "/input/case.json"), {}) or {}
    case_id = state.get("case_id") or case.get("case_id") or "UNKNOWN_CASE_ID"
    lang = state.get("lang", "en") if state.get("lang") in L else "en"
    contract = case.get("output_contract") or {k: "" for k in state.get("contract_keys", [])}
    if isinstance(contract, list):
        contract = {k: "" for k in contract}
    if not os.path.exists(os.path.join(work, "ledger.json")) and os.path.exists(os.path.join(work, "elements.json")):
        subprocess.run([sys.executable, "-B", os.path.join(HERE, "me_ledger.py"), "--work", work], capture_output=True, timeout=60)
    led = read_json(os.path.join(work, "ledger.json"), {}) or {}
    full, tabs, used = assemble(work, led, lang)
    rep = me_check.run(work, os.path.join(work, "draft_full.md"), quiet=True)
    hist = me_check.load_jsonl(os.path.join(work, "check_history.jsonl"))
    units = {u["loc"]: u for u in me_check.load_jsonl(os.path.join(work, "units.jsonl"))}
    idx = me_check.ledger_index(led)
    align = read_json(os.path.join(work, "align.json"), {}) or {}
    cov = read_json(os.path.join(work, "coverage.json"), {}) or {}
    clean = "\n".join(re.sub(r"(?<=[　-〿＀-￯])[ \t]+", "", ANCHOR.sub("", ln)).rstrip()
                      for ln in full.splitlines()).strip() + "\n"

    # ------------------------------------------------------------- evidence map
    emap, k = [], 0
    for head, block in me_check.split_sections(full):
        for para in [p for p in re.split(r"\n\s*\n", block) if p.strip()]:
            if para.lstrip().startswith("|"):
                continue
            for s in me_check.sentences(re.sub(r"(?m)^\s*(?:\d+[.)\u3001]|[-*+])\s+", "", para)):
                ids = [x.strip() for m in re.finditer(r"\[\[([^\[\]]+)\]\]", s) for x in re.split(r"[,;]", m.group(1)) if x.strip()]
                if not ids:
                    continue
                k += 1
                row = {"claim_id": f"S{k:03d}", "section": head, "text": ANCHOR.sub("", s).strip()[:400], "anchors": ids, "sources": []}
                for i in ids:
                    if i in idx:
                        it = idx[i]
                        for r in it.get("_sources", []) or [{"loc": "author"}]:
                            row["sources"].append({"element": i, "kind": it["_sec"], "status": it.get("status"),
                                                   "location": r.get("loc"), "quote": (r.get("quote") or "")[:220],
                                                   "verified": r.get("verified")})
                    elif i in units:
                        row["sources"].append({"location": i, "quote": re.sub(r"\s+", " ", units[i]["text"])[:220], "verified": True})
                    else:
                        row["sources"].append({"location": i, "quote": None, "verified": False})
                emap.append(row)
    for sec in ("parameters", "datasets", "controls", "reproducibility", "setup"):
        for it in led.get(sec, []):
            emap.append({"claim_id": f"T-{it.get('id')}", "section": f"table:{sec}",
                         "text": cell(f"{it.get('name') or it.get('item') or it.get('baseline') or ''} = {it.get('value') or it.get('size') or it.get('metric') or ''}")[:300],
                         "anchors": [it.get("id")],
                         "sources": [{"element": it.get("id"), "kind": sec, "status": it.get("status"), "location": r.get("loc"),
                                      "quote": (r.get("quote") or "")[:220], "verified": r.get("verified")}
                                     for r in it.get("_sources", [])]})
    n_src = sum(1 for r in emap for s in r["sources"] if s.get("location") not in (None, "author"))
    n_ok = sum(1 for r in emap for s in r["sources"] if s.get("verified"))

    # ------------------------------------------------------------- change log and confirmation items
    questions = [f"{q.get('id')}: {q.get('question')}" + (f" [{'; '.join(map(str, q.get('src') or []))}]" if q.get("src") else "")
                 for q in led.get("questions", [])]
    conflicts = [f"{c['param']}: {c['a_value']} [{c['a_loc']}] vs {c['b_value']} [{c['b_loc']}]" for c in align.get("conflicts", [])]
    gaps = [f"{c['item']}: {c['status']}" for c in cov.get("items", []) if c["status"] != "found"]
    changes = led.get("changes", []) or []
    open_err = [f"{i['code']}: {i['msg']}" + (f" :: {i['sentence'][:100]}" if i.get("sentence") else "")
                for i in rep.get("issues", []) if i["code"].startswith("E")]
    open_warn = [f"{i['code']}: {i['msg']}" for i in rep.get("issues", []) if not i["code"].startswith("E")]
    diff_rows = []
    draft_units = [u for u in units.values() if u.get("kind") == "draft"]
    if draft_units:
        bs = [x for u in draft_units for x in me_check.sentences(re.sub(r"^#+.*$", "", u["text"])) if x.strip()]
        body_sents = [x for h, b in me_check.split_sections(clean) for p in re.split(r"\n\s*\n", b)
                      if p.strip() and not p.lstrip().startswith("|") for x in me_check.sentences(p)]
        sm = difflib.SequenceMatcher(a=bs, b=body_sents, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != "equal":
                diff_rows.append({"op": tag, "before": " ".join(bs[i1:i2])[:500], "after": " ".join(body_sents[j1:j2])[:500]})
    first, last = (hist[0], hist[-1]) if hist else ({}, {})
    n_par = len(led.get("parameters", []))
    st_counts = {}
    for it in idx.values():
        s = str(it.get("status") or "").lower()
        if s:
            st_counts[s] = st_counts.get(s, 0) + 1
    actions = [
        f"1. Extracted {state.get('n_units', '?')} source units (paragraph ids / file:line locators), {state.get('n_facts', '?')} "
        f"numbers and {state.get('n_params', '?')} parameter mentions from {len(state.get('files', []))} file(s) (me_init.py).",
        f"2. Aligned parameters across configs/logs/notes/paper: {state.get('n_agreements', 0)} cross-source agreements, "
        f"{state.get('n_conflicts', 0)} conflicts; scanned {len(cov.get('items', []))} checklist items for profiles {cov.get('profiles')} "
        f"({len(gaps)} gaps).",
        f"3. Built the element ledger (me_ledger.py): {len(led.get('steps', []))} steps, {n_par} parameters, "
        f"{len(led.get('datasets', []))} data sets, {len(led.get('controls', []))} controls, {len(led.get('reproducibility', []))} "
        f"reproducibility items, {len(led.get('limitations', []))} limitations, {len(led.get('questions', []))} author questions; "
        f"locators resolved {(led.get('_check') or {}).get('sources_resolved', '?')}/{(led.get('_check') or {}).get('sources', '?')}; "
        f"item status {st_counts}.",
        f"4. Wrote the chapter from the ledger; tables generated from the same ledger ({', '.join(sorted(used)) or 'appended'}); "
        f"audited {len(hist)} time(s) (me_check.py): errors {first.get('errors', '?')} -> {last.get('errors', '?')}, untraced numbers "
        f"{first.get('numbers_untraced', '?')} -> {last.get('numbers_untraced', '?')}.",
        "5. Removed anchors from the clean text, built the evidence map, rendered DOCX/PDF/PNG (me_finalize.py)."]
    cl = ["# Change log\n", f"Case {case_id}; mode {state.get('mode')}; language {lang}.\n", "## Actions\n"] + actions
    if changes:
        cl.append("\n## Corrections and edits (before -> after, reason, source)\n")
        cl += [f"- {cell(c.get('target'))}: \"{cell(c.get('before'))}\" -> \"{cell(c.get('after'))}\" ({cell(c.get('reason'))}; "
               f"{srcs(c)})" for c in changes]
    if diff_rows:
        cl.append("\n## Sentence-level diff against the supplied draft\n")
        cl += [f"- {d['op']}: \"{d['before']}\" -> \"{d['after'][:300]}\"" for d in diff_rows[:30]]
    cl.append("\n## Items for author confirmation\n")
    cl += [f"- {q}" for q in questions] or ["- none recorded"]
    if conflicts:
        cl.append("\n## Cross-source conflicts detected automatically\n")
        cl += [f"- {c}" for c in conflicts]
    if gaps:
        cl.append("\n## Checklist items the materials do not report (or mention without a value)\n")
        cl += [f"- {g}" for g in gaps]
    cl.append("\n## Unresolved audit errors\n")
    cl += [f"- {x}" for x in open_err] or ["- none"]
    if open_warn:
        cl.append("\n## Audit warnings kept\n")
        cl += [f"- {x}" for x in open_warn[:30]]
    write_text(os.path.join(out, "change_log.md"), "\n".join(cl) + "\n")

    # ------------------------------------------------------------- deliverable files
    stem = a.stem
    md_out = os.path.join(out, stem + ".md")
    write_text(md_out, clean)
    with open(os.path.join(out, "parameter_table.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "name", "value", "unit", "applies_to", "source", "status", "note"])
        for p in led.get("parameters", []):
            w.writerow([p.get("id"), p.get("name"), p.get("value"), p.get("unit"), p.get("applies_to"),
                        "; ".join(map(str, p.get("src") or [])), p.get("status"), p.get("note", "")])
    write_json(os.path.join(out, "element_ledger.json"), {k2: v for k2, v in led.items() if not k2.startswith("_")})
    t = L[lang]
    write_text(os.path.join(out, "reproducibility_checklist.md"), f"# {t['repro_h']}\n\n{tabs['REPRO_CHECKLIST'] or '-'}\n")
    write_text(os.path.join(out, "author_questions.md"), f"# {t['q_h']}\n\n{tabs['QUESTIONS'] or '-'}\n")
    render_log = []
    if not a.no_render:
        tmo = int(os.environ.get("ME_RENDER_TIMEOUT", "45"))
        try:
            r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "render.py"), md_out, "--out-dir", out,
                                "--formats", "docx,pdf,png", "--stem", stem], capture_output=True, text=True, timeout=tmo)
            try:
                render_log = json.loads(r.stdout)
            except ValueError:
                render_log = [f"render exit {r.returncode}: {(r.stderr or r.stdout)[-300:]}"]
        except subprocess.TimeoutExpired:
            render_log = [f"render timed out after {tmo} s; the Markdown (and any DOCX written) is the deliverable"]
        except Exception as e:  # noqa: BLE001
            render_log = [f"render failed: {e}"]
    write_json(os.path.join(out, "evidence_map.json"), emap)
    em = ["# Evidence map\n", "| claim | section | text | element | source locator | verbatim source text | verified |",
          "|---|---|---|---|---|---|---|"]
    for r in emap:
        for s in r["sources"][:4] or [{}]:
            u = units.get(s.get("location") or "")
            q, basis = best_sentence(u["text"], r["text"]) if u else (s.get("quote"), "")
            em.append(f"| {r['claim_id']} | {cell(r['section'])[:30]} | {cell(r['text'])[:160]} | {cell(s.get('element'))} | "
                      f"{cell(s.get('location'))} | {cell(q)[:240]} | {s.get('verified')}; {basis} |")
    write_text(os.path.join(out, "evidence_map.md"), "\n".join(em) + "\n")

    # ------------------------------------------------------------- verification
    zh, en = count_len(clean)
    checks = []
    Lt = state.get("length")
    if Lt:
        n = zh if Lt["unit"] == "zh_chars" else en
        lo, hi = Lt["min"], Lt["max"]
        checks.append({"check": f"prose length {lo}-{hi} {Lt['unit']} (headings and tables excluded)", "value": n,
                       "result": "PASS" if lo <= n <= hi else ("WARN" if 0.7 * lo <= n <= 1.3 * hi else "FAIL")})
    checks.append({"check": f"output language {lang}", "value": f"{zh} CJK chars / {en} latin words",
                   "result": "PASS" if (zh >= en if lang == "zh" else en >= zh * 0.5) else "FAIL"})
    for cat, v in (rep.get("coverage") or {}).items():
        checks.append({"check": f"element present: {cat}", "value": v, "result": "PASS" if v != "MISSING" else "FAIL"})
    checks.append({"check": "parameter table generated from the ledger", "value": n_par, "result": "PASS" if n_par else "WARN"})
    checks.append({"check": "conflicts surfaced (ledger status conflict or question)", "value": f"{len(conflicts)} detected",
                   "result": "PASS" if not (led.get("_check") or {}).get("issues") or not any(
                       i["code"] == "W-CONFLICT-UNHANDLED" for i in (led.get("_check") or {}).get("issues", [])) else "WARN"})
    vr = ["# Verification report\n",
          f"- numbers in the chapter: {rep.get('numbers_total', 0)}; traced to a source: {rep.get('numbers_traced', 0)}; "
          f"small integers not traced: {rep.get('numbers_small_int', 0)}; untraced: {rep.get('numbers_untraced', 0)}",
          f"- evidence map rows: {len(emap)}; source locators verified verbatim: {n_ok}/{n_src}",
          f"- ledger items by status: {st_counts}; marks 'to be confirmed' in the text: {rep.get('confirm_marks', 0)}",
          f"- audit: {rep.get('errors', '?')} errors, {rep.get('warnings', '?')} warnings {rep.get('counts', {})}",
          "\n## Checks\n"] + [f"- {c['result']}: {c['check']} (value: {c['value']})" for c in checks]
    vr.append("\n## Rendering\n")
    if isinstance(render_log, dict):
        vr += [f"- {x.get('format')} via {x.get('route')}: {'ok' if x.get('ok') else 'failed'}" for x in render_log.get("attempts", [])]
    else:
        vr += [f"- {x}" for x in (render_log or ["skipped (--no-render)"])]
    write_text(os.path.join(out, "verification_report.md"), "\n".join(map(str, vr)) + "\n")

    # ------------------------------------------------------------- result.json
    errors = rep.get("errors", 0) or 0
    status = "complete" if clean.strip() and errors == 0 and all(c["result"] != "FAIL" for c in checks) else \
        ("partial" if clean.strip() else "failed")
    files = sorted(os.listdir(out))
    sections = [{"heading": h, "text": b.strip()} for h, b in me_check.split_sections(clean) if b.strip() or h]
    deliverable = {"format": "Markdown (editable, primary) + DOCX + PDF/PNG preview", "file": stem + ".md",
                   "files": [f for f in files if f.startswith(stem)], "language": lang,
                   "note": "the full chapter, section by section (tables included); concatenated it equals " + stem + ".md",
                   "sections": sections}
    # evidence entries a reader can check without opening files: statement + verbatim source sentence + locator
    ev_items = []
    for r in emap:
        if r["section"].startswith("table:"):
            continue
        srcs_out, seen_l = [], set()
        for sx in r["sources"]:
            loc = sx.get("location")
            if not loc or loc == "author" or loc in seen_l:
                continue
            seen_l.add(loc)
            u = units.get(loc)
            quote, basis = best_sentence(u["text"] if u else sx.get("quote"), r["text"])
            srcs_out.append({"locator": loc, "source_text": quote, "match": basis,
                             "verified_verbatim": bool(u and quote and re.sub(r"\s+", " ", quote) in re.sub(r"\s+", " ", u["text"])),
                             **({"element": sx["element"], "status": sx.get("status")} if sx.get("element") else {})})
        rank = lambda x: 0 if "number" in x["match"] else 1 if re.match(r"[2-9]|\d\d", x["match"]) else 2
        srcs_out.sort(key=rank)
        strong = [x for x in srcs_out if rank(x) < 2]
        if srcs_out:
            ev_items.append({"claim_id": r["claim_id"], "section": r["section"], "statement": r["text"],
                             "sources": strong[:2] or srcs_out[:1], "_rank": rank(srcs_out[0])})
    n_weak = sum(1 for e in ev_items if e["_rank"] == 2)
    ev_items = [e for e in ev_items if e.pop("_rank") < 2]  # loosely matched links stay in evidence_map.json only
    params_rows = []
    for p in led.get("parameters", []):
        row = {k2: p.get(k2) for k2 in ("id", "name", "value", "unit", "applies_to", "status")}
        ev = []
        for rr in (p.get("_sources") or [])[:2]:
            u = units.get(rr.get("loc"))
            if u and len(ev) < 1:
                q, basis = best_sentence(u["text"], "", p.get("value"))
                ev.append({"locator": rr["loc"], "source_text": (q or "")[:220], "match": basis})
            elif rr.get("loc") == "author":
                ev.append({"locator": "author", "source_text": None, "match": "no source: to be confirmed by the author"})
        row["evidence"] = ev
        params_rows.append(row)
    untr = [n for n in rep.get("numbers", []) if n.get("status") in ("UNTRACED", "UNSUPPORTED")]
    extra = read_json(os.path.join(work, "extra.json"), {}) or {}
    result = {"case_id": case_id}
    for key in contract:
        if key == "case_id":
            continue
        kl = key.lower()
        if key in extra:
            result[key] = extra[key]
        elif re.search(r"deliver|manuscript|draft|text|section|chapter|产物|稿|正文", kl):
            result[key] = deliverable
        elif re.search(r"evidence|source|provenance|map|trace|证据|来源|映射", kl):
            result[key] = {"how_to_read": "each entry = a statement of the chapter, the verbatim source sentence that "
                                          "supports it, its locator, and how the match was made (shared numbers/terms)",
                           "entries": len(ev_items), "verified_locators": f"{n_ok}/{n_src}",
                           "not_listed_here": f"{n_weak} further statements cite a source paragraph without a shared number "
                                              "or term (cross-language paraphrase); they are in evidence_map.json",
                           "items": ev_items, "full_map_files": ["evidence_map.json", "evidence_map.md"]}
        elif re.search(r"preserv|fact|number|param|事实|数字|参数", kl):
            result[key] = {"number_audit": f"{rep.get('numbers_traced', 0)} of {rep.get('numbers_total', 0)} numbers in the chapter "
                                           f"were found in the materials by script; {rep.get('numbers_untraced', 0)} untraced",
                           "untraced_numbers": [{"value": n["raw"], "sentence": n["sentence"][:200]} for n in untr],
                           "parameters": params_rows, "parameter_table_file": "parameter_table.csv"}
        elif re.search(r"change|log|revision|diff|version|boundary|修改|记录|版本|边界", kl):
            result[key] = {"file": "change_log.md", "actions": actions, "corrections": changes, "draft_diff": diff_rows[:20],
                           "author_questions": questions, "conflicts": conflicts, "material_gaps": gaps,
                           "unresolved": open_err}
        elif re.search(r"uncertain|confirm|gap|limit|确认|缺口|不确定", kl):
            result[key] = {"author_questions": questions, "conflicts": conflicts, "material_gaps": gaps}
        elif kl == "status":
            result[key] = status
        else:
            result[key] = f"see {stem}.md and verification_report.md (no specific mapping for this key)"
    result.setdefault("status", status)
    result["uncertainty"] = (conflicts + questions)[:40]
    result["run_report"] = {"skill": "methods-experiments-traceable", "version": "1.1.0",
                            "elapsed_s": round(now() - state["t0"], 1) if state.get("t0") else None,
                            "mode": state.get("mode"), "language": lang, "profiles": cov.get("profiles"),
                            "audit_iterations": len(hist), "audit_final": {k3: rep.get(k3) for k3 in (
                                "errors", "warnings", "numbers_total", "numbers_traced", "numbers_untraced")},
                            "checks": checks, "files": files}
    write_json(os.path.join(work, "result_full.json"), result)
    write_json(os.path.join(out, "result.json"), fit_result(result))
    write_text(os.path.join(work, "finalized_at"), str(now()))
    print(f"me_finalize: status={status} errors={errors} numbers traced {rep.get('numbers_traced', 0)}/{rep.get('numbers_total', 0)} "
          f"locators verified {n_ok}/{n_src} files={len(files)}")
    errs = [i for i in rep.get("issues", []) if i["code"].startswith("E")]
    cnt_path = os.path.join(work, "finalize_count")
    try:
        nfin = int(read_text(cnt_path).strip() or 0) + 1
    except ValueError:
        nfin = 1
    write_text(cnt_path, str(nfin))
    bad = [c for c in checks if c["result"] == "FAIL"] + ([c for c in checks if c["result"] == "WARN" and "length" in c["check"]]
                                                          if nfin == 1 else [])
    if (bad or errs) and nfin < 2:
        print(f"{len(bad) + len(errs)} item(s) to fix: ONE edit round only (patch these sentences in work/sections/ with "
              "small edits, or elements.json + me_ledger.py), then rerun me_finalize.py once; after that stop even if "
              "warnings remain. Do not read the scripts, do not count words yourself:")
        for c in bad:
            print(f"  {c['result']}: {c['check']} (now {c['value']})")
        for i in errs[:10]:
            print(f"  {i['code']} [{i.get('section', '')[:30]}] {i.get('msg', '')[:200]}" + (f" :: {i['sentence'][:120]}" if i.get("sentence") else ""))
    else:
        print("DONE. Stop now: reply with a short final message (status, files, author questions). Do not re-open the outputs.")
    print(elapsed_note(work, hint=False))


def _fallback(exc):
    import traceback
    traceback.print_exc()
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    a, _ = ap.parse_known_args()
    state = read_json(os.path.join(a.work, "me_state.json"), {}) or {}
    path = os.path.join(a.out, "result.json")
    res = read_json(path, {}) or {}
    res.setdefault("case_id", state.get("case_id", "UNKNOWN_CASE_ID"))
    for k in state.get("contract_keys", []):
        res.setdefault(k, "not produced: me_finalize.py failed; see run_report.error")
    secs = sorted(glob.glob(os.path.join(a.work, "sections", "*.md")))
    if secs:
        txt = ANCHOR.sub("", "\n\n".join(read_text(p) for p in secs))
        write_text(os.path.join(a.out, "methods_experiments.md"), txt)
        res["deliverable_file"] = "methods_experiments.md"
        res["deliverable_text"] = txt[:30000]
    res["status"] = "partial"
    res.setdefault("run_report", {})["error"] = f"me_finalize.py: {type(exc).__name__}: {exc}"
    write_json(path, res)
    print(f"me_finalize FAILED ({exc}); wrote a partial result.json. Fix the cause or report it.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        _fallback(e)
