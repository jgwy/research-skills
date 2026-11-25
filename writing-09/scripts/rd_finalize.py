#!/usr/bin/env python3
"""Step 5: assemble, audit and publish the Results & Discussion deliverable with its evidence map and change log.

Usage: python3 rd_finalize.py [--work /app/work] [--out /app/output] [--stem results_discussion] [--no-render]

Inputs (work dir): draft.md OR sections/*.md (assembled in name order into draft.md), ledger.json, facts.jsonl,
units.jsonl, refs.json, rd_state.json, optional changes.json (list of {action, target, before, after, reason}),
optional extra.json ({contract_key: value} for contract keys this script cannot fill), check_history.jsonl.
Outputs (out dir):
  <stem>.md / .docx / .pdf / .png   clean deliverable (anchors removed) + rendered previews
  evidence_map.json / .md           sentence -> finding -> source paragraph id + verbatim quote (substring-verified)
  change_log.md                     actions, check iterations, revisions, human-confirmation items, open issues
  verification_report.md            number audit, claim-strength audit, constraint checks (PASS/FAIL)
  result.json                       every output_contract key + case_id + status, run_report, uncertainty
Safe to run repeatedly; each run overwrites the outputs.
"""
import argparse
import difflib
import glob
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import casecontract as cc  # noqa: E402
from rd_common import elapsed_note, DEFAULT_OUT, DEFAULT_WORK, norm_text, now, parse_numbers, read_json, read_text, write_json, write_text  # noqa: E402

ANCHOR = re.compile(r"\s*\[\[([^\[\]]+)\]\]")


def assemble(work):
    secs = sorted(glob.glob(os.path.join(work, "sections", "*.md")))
    draft = os.path.join(work, "draft.md")
    if secs:
        newest = max(os.path.getmtime(p) for p in secs)
        if not os.path.exists(draft) or os.path.getmtime(draft) < newest:
            write_text(draft, "\n\n".join(read_text(p).strip() for p in secs) + "\n")
    return read_text(draft)


def load_jsonl(path):
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    out.append(json.loads(line))
    except OSError:
        pass
    return out


def quote_from(ctx, raw, maxlen=220):
    """A verbatim snippet around raw (already a substring of the source unit)."""
    ctx = ctx.strip()
    i = ctx.find(raw)
    if i < 0 or len(ctx) <= maxlen:
        return ctx[:maxlen]
    a = max(0, i - maxlen // 2)
    return ctx[a:a + maxlen]


def wsn(t):
    """Whitespace-collapsed, unicode-normalised text for substring verification of quotes."""
    return re.sub(r"\s+", " ", norm_text(t or "")).strip()


def in_sentence(raw, sentence):
    """True when the fact value raw appears (rounded) among the numbers of the sentence."""
    from rd_check import masked_numbers, fact_match  # noqa: E402
    vals = parse_numbers(raw)
    if not vals:
        return False
    fx = {"value": vals[0]["value"], "unit": "%" if vals[0]["pct"] else "", "kinds": []}
    return any(fact_match(n, fx) or fact_match(n, {**fx, "unit": "%"}) for n in masked_numbers(sentence))


def count_len(text, lang):
    body = re.sub(r"^#.*$", "", text, flags=re.M)
    zh = len(re.findall(r"[一-鿿]", body))
    # word-processor style: every whitespace-separated token with a letter or digit (numbers count as words)
    en = len([t for t in re.findall(r"[^\s\u4e00-\u9fff]+", body) if re.search(r"[A-Za-z0-9]", t)])
    return zh, en


def constraint_checks(instruction, clean, lang, sections_present):
    checks = []
    zh, en = count_len(clean, lang)
    for m in re.finditer(r"(\d{2,5})\s*[-–~至到]\s*(\d{2,5})\s*(字|汉字|words?|词)", instruction, re.I):
        lo, hi, unit = int(m.group(1)), int(m.group(2)), m.group(3)
        n = en if unit.lower().startswith("word") or unit == "词" else zh
        checks.append({"check": f"length {lo}-{hi} {unit}", "value": n, "result": "PASS" if lo <= n <= hi else "FAIL"})
    for m in re.finditer(r"(?:不少于|至少|at least|>=|≥)\s*(\d{2,5})\s*(字|汉字|words?)", instruction, re.I):
        lo, unit = int(m.group(1)), m.group(2)
        n = en if unit.lower().startswith("word") else zh
        checks.append({"check": f"length >= {lo} {unit}", "value": n, "result": "PASS" if n >= lo else "FAIL"})
    for m in re.finditer(r"(?:不超过|至多|at most|no more than|<=|≤)\s*(\d{2,5})\s*(字|汉字|words?)", instruction, re.I):
        hi, unit = int(m.group(1)), m.group(2)
        n = en if unit.lower().startswith("word") else zh
        checks.append({"check": f"length <= {hi} {unit}", "value": n, "result": "PASS" if n <= hi else "FAIL"})
    for m in re.finditer(r"(?:约|大约|左右|about|around|approximately|~)\s*(\d{2,5})\s*(字|汉字|words?|词)", instruction, re.I):
        tgt, unit = int(m.group(1)), m.group(2)
        n = en if unit.lower().startswith("word") or unit == "词" else zh
        checks.append({"check": f"length about {tgt} {unit} (+-15%)", "value": n, "target": tgt,
                       "result": "PASS" if 0.85 * tgt <= n <= 1.15 * tgt else "WARN"})
    want = []
    if re.search(r"result|结果", instruction, re.I):
        want.append("results")
    if re.search(r"discussion|讨论", instruction, re.I):
        want.append("discussion")
    if re.search(r"limitation|局限", instruction, re.I):
        want.append("limitations")
    for w in want:
        checks.append({"check": f"section present: {w}", "value": w in sections_present,
                       "result": "PASS" if w in sections_present else "FAIL"})
    if lang == "zh":
        ok = zh >= en
        checks.append({"check": "output language zh", "value": f"{zh} CJK chars / {en} latin words", "result": "PASS" if ok else "FAIL"})
    else:
        ok = en >= zh
        checks.append({"check": "output language en", "value": f"{en} words / {zh} CJK chars", "result": "PASS" if ok else "FAIL"})
    return checks



RESULT_BUDGET = int(os.environ.get("RD_RESULT_BYTES", "60000"))


def compact_emap(emap):
    """Short form of the evidence map for result.json (full rows with verbatim quotes stay in evidence_map.json)."""
    rows = []
    for r in emap:
        src = []
        for x in r.get("sources", []):
            if x.get("type") == "number":
                if x.get("in_sentence"):
                    src.append({"value": x.get("value"), "fid": x.get("fid"), "location": x.get("location"),
                                "quote_verified": x.get("quote_verified")})
            else:
                src.append({k: x.get(k) for k in ("type", "id", "tier", "figure_or_table", "test", "p") if x.get(k)})
        rows.append({"claim_id": r["claim_id"], "section": r["section"], "text": r["text"][:220], "sources": src,
                     "literature": [{"ref": l.get("ref"), "location": l.get("location")} for l in r.get("literature", [])]})
    return rows


def fit_result(result, budget=None):
    """Keep result.json small enough for any downstream reader: shorten the longest lists, point to the full files."""
    budget = budget or RESULT_BUDGET
    files = {"evidence_map": "evidence_map.json", "preserved": "verification_report.md", "change": "change_log.md"}

    def size():
        return len(json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))
    guard = 0
    while size() > budget and guard < 40:
        guard += 1
        key, best = None, 0
        for k, v in result.items():
            if k in ("case_id", "status") or (isinstance(v, dict) and "text" in v):
                continue  # never shorten the deliverable text itself
            n = len(json.dumps(v, ensure_ascii=False))
            if n > best:
                key, best = k, n
        if key is None:
            break
        v = result[key]
        kl = key.lower()
        full = next((f for t, f in files.items() if t.split("_")[0] in kl), "evidence_map.json")
        if isinstance(v, list) and len(v) > 5:
            keep = max(5, len(v) // 2)
            result[key] = v[:keep] + [{"truncated": f"{len(v) - keep} more items in {full} (result.json kept short)"}]
        elif isinstance(v, dict) and isinstance(v.get("items"), list) and len(v["items"]) > 5:
            v["items"] = v["items"][:max(5, len(v["items"]) // 2)]
            v["note"] = f"shortened; full list in {full}"
        elif isinstance(v, dict):
            sub = max(v, key=lambda x: len(json.dumps(v[x], ensure_ascii=False)))
            sv = v[sub]
            if isinstance(sv, list) and len(sv) > 5:
                v[sub] = sv[:max(5, len(sv) // 2)] + [f"... shortened; see {full}"]
            elif isinstance(sv, str) and len(sv) > 2000:
                v[sub] = sv[:2000] + " ... [shortened; full text in the deliverable files]"
            else:
                break
        else:
            break
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--stem", default="results_discussion")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    work, out = a.work, a.out
    os.makedirs(out, exist_ok=True)
    state = read_json(os.path.join(work, "rd_state.json"), {}) or {}
    case = read_json(state.get("case_path", "/input/case.json"), {}) or {}
    _cid, _ = cc.case_id_info(case)
    case_id = state.get("case_id") if state.get("case_id") not in (None, "", "UNKNOWN_CASE_ID") else (
        _cid if _cid not in (None, "") else "UNKNOWN_CASE_ID")
    lang = state.get("lang", "en")
    contract = cc.contract_dict(case) or {k: "" for k in state.get("contract_keys", [])}
    md = assemble(work)
    problems = []
    if not md.strip():
        problems.append("no draft found (work/draft.md or work/sections/*.md)")
    # refresh the audit on the final text
    subprocess.run([sys.executable, os.path.join(HERE, "rd_check.py"), "--work", work, "--quiet"], check=False)
    rep = read_json(os.path.join(work, "check_report.json"), {}) or {}
    hist = load_jsonl(os.path.join(work, "check_history.jsonl"))
    ledger = read_json(os.path.join(work, "ledger.json"), {}) or {}
    findings = {f["id"]: f for f in ledger.get("findings", [])}
    dpoints = {d.get("id"): d for d in ledger.get("discussion_points", []) or []}
    lims = {l.get("id"): l for l in ledger.get("limitations", []) or []}
    facts = {f["fid"]: f for f in load_jsonl(os.path.join(work, "facts.jsonl"))}
    units = {u["uid"]: u for u in load_jsonl(os.path.join(work, "units.jsonl"))}
    refs = read_json(os.path.join(work, "refs.json"), []) or []
    ref_by_id = {str(r.get("rid")): r for r in refs}
    conflicts = read_json(os.path.join(work, "conflicts.json"), []) or []

    # ---------------------------------------------------------------- clean text + evidence map
    sys.path.insert(0, HERE)
    from rd_check import sentences, split_sections, CITE_NUM  # noqa: E402
    # drop anchors, then the stray space an anchor leaves after full-width punctuation ("。[[R1]] 与" -> "。与")
    clean_lines = [re.sub(r"(?<=[\u3000-\u303f\uff00-\uffef])[ \t]+", "", ANCHOR.sub("", ln)).rstrip()
                   for ln in md.splitlines()]
    clean = "\n".join(clean_lines).strip() + "\n"
    sec_kinds = set()
    emap = []
    k = 0
    for kind, head, block in split_sections(md):
        sec_kinds.add(kind)
        for para in [p for p in re.split(r"\n\s*\n", block) if p.strip()]:
            for s in sentences(para):
                ids = [x.strip() for m in re.finditer(r"\[\[([^\[\]]+)\]\]", s) for x in m.group(1).split(",")]
                cites = [c for m in CITE_NUM.finditer(s) for c in re.split(r"[,\s–-]+", m.group(1)) if c]
                if not ids and not cites:
                    continue
                k += 1
                row = {"claim_id": f"S{k:03d}", "section": kind, "heading": head, "text": ANCHOR.sub("", s).strip(),
                       "anchors": ids, "sources": [], "literature": []}
                for i in ids:
                    if i in findings:
                        f = findings[i]
                        row["sources"].append({"type": "finding", "id": i, "tier": f.get("tier"),
                                               "figure_or_table": f.get("figure") or f.get("source"),
                                               "test": f.get("test"), "p": f.get("p"), "statement": f.get("statement")})
                        for v in f.get("values", []) or []:
                            if isinstance(v, dict) and v.get("fid") in facts:
                                fx = facts[v["fid"]]
                                q = quote_from(fx["context"], fx["raw"])
                                u = units.get(fx.get("uid")) or {}
                                ok = (wsn(q) in wsn(u.get("text", ""))) if u else fx.get("src_kind") == "computed"
                                row["sources"].append({"type": "number", "fid": fx["fid"], "value": fx["raw"], "unit": fx.get("unit"),
                                                       "location": fx["loc"], "quote": wsn(q), "quote_verified": bool(ok),
                                                       "in_sentence": in_sentence(fx["raw"], ANCHOR.sub("", s))})
                    elif i in dpoints:
                        d = dpoints[i]
                        row["sources"].append({"type": "discussion_point", "id": i, "kind": d.get("type"),
                                               "basis": d.get("basis"), "relation": d.get("relation")})
                        for r in d.get("literature") or []:
                            rr = ref_by_id.get(str(r).strip("[]"))
                            row["literature"].append({"ref": str(r), "location": rr.get("loc") if rr else None,
                                                      "reference_text": rr.get("text") if rr else "NOT IN MATERIAL"})
                    elif i in lims:
                        l = lims[i]
                        row["sources"].append({"type": "limitation", "id": i, "category": l.get("category"),
                                               "basis": l.get("basis")})
                    elif i in facts:
                        fx = facts[i]
                        q = quote_from(fx["context"], fx["raw"])
                        u = units.get(fx.get("uid")) or {}
                        row["sources"].append({"type": "number", "fid": i, "value": fx["raw"], "location": fx["loc"], "quote": wsn(q),
                                               "quote_verified": bool(wsn(q) in wsn(u.get("text", ""))) if u
                                               else fx.get("src_kind") == "computed", "in_sentence": True})
                    else:
                        row["sources"].append({"type": "unknown_anchor", "id": i})
                for c in cites:
                    rr = ref_by_id.get(c)
                    row["literature"].append({"ref": c, "location": rr.get("loc") if rr else None,
                                              "reference_text": rr.get("text") if rr else "NOT IN MATERIAL"})
                emap.append(row)
    n_quotes = sum(1 for r in emap for s in r["sources"] if s.get("type") == "number" and s.get("in_sentence"))
    n_quotes_ok = sum(1 for r in emap for s in r["sources"]
                      if s.get("type") == "number" and s.get("in_sentence") and s.get("quote_verified"))

    # ---------------------------------------------------------------- preserved facts (number audit)
    preserved = []
    for n in rep.get("numbers", []):
        fx = facts.get(n.get("fid")) if n.get("fid") else None
        preserved.append({"in_text": n["raw"], "status": n["status"], "section": n["section"],
                          "source_value": fx["raw"] if fx else None, "unit": fx.get("unit") if fx else None,
                          "location": n.get("loc") or n.get("formula"),
                          "quote": quote_from(fx["context"], fx["raw"], 160) if fx else None,
                          "sentence": n["sentence"][:160]})

    # ---------------------------------------------------------------- change log
    changes = read_json(os.path.join(work, "changes.json"), []) or []
    human = []
    gaps_all = state.get("gaps", []) or []
    def _author(g):  # keep the finding, drop the writing instruction addressed to the agent
        if not g.startswith("CHECK ") and "->" in g:
            g = g.split("->")[0].strip().rstrip(":;,") + "."
        g = re.sub(r"^CHECK ([A-Z-]+) \[([^\]]*)\]:\s*", lambda m: f"Source check {m.group(1)} ({m.group(2)}): ", g)
        g = re.sub(r"\s*\(role guessed[^)]*\)", "", g)
        g = re.split(r"(?<=[.)\u3002])\s+(?=(?:Say|Use|Describe|Report|Write|Give|Keep|List|Never|Do not|Handle|Take|Cite)\b)", g)[0]
        return g.strip()
    for g in gaps_all:  # source-consistency problems first: they are what an author must fix before submission
        if g.startswith("CHECK "):
            human.append(_author(g))
    for h in ledger.get("human_confirmation", []) or []:
        human.append(h if isinstance(h, str) else json.dumps(h, ensure_ascii=False))
    for c in conflicts:
        human.append(f"CONFLICT {c['loc']}: {c['column']} {c['pair']} reported {c['reported']} vs recomputed {c['recomputed']}")
    # one line per flag type: the same flag repeated on every table row is noise for the author
    by_flag = {}
    for f in findings.values():
        for fl in f.get("flags") or []:
            if fl.strip().lower() in ("human-confirm", "human confirm"):
                continue
            by_flag.setdefault(fl, []).append(f)
    for fl, fs in by_flag.items():
        where = sorted({str(f.get("figure") or "").strip() for f in fs if f.get("figure")})
        human.append(f"Confirm ({fl}): " + (", ".join(where) + "; " if where else "") +
                     "findings " + ", ".join(f["id"] for f in fs[:12]))
    for f in findings.values():
        if any(fl.strip().lower() in ("human-confirm", "human confirm") for fl in f.get("flags") or []):
            human.append(f"Confirm {f.get('figure') or f['id']}: {f.get('statement', '')[:140]}")
    for g in gaps_all:
        if not g.startswith("CHECK "):
            human.append("Material gap: " + _author(g.split("->")[0].strip().rstrip(":;,")))
    _seen = set()
    human = [h for h in human if not (h[:100] in _seen or _seen.add(h[:100]))]
    open_issues = [f"{i['code']}: {i['msg']}" + (f" :: {i['sentence'][:100]}" if i.get("sentence") else "")
                   for i in rep.get("issues", []) if i["code"].startswith("E")]
    open_warn = [f"{i['code']}: {i['msg']}" for i in rep.get("issues", []) if not i["code"].startswith("E")]
    # revise mode: sentence diff against the supplied draft
    diff_rows = []
    draft_src = [u for u in units.values() if re.search(r"draft|初稿|草稿", u.get("file", ""), re.I)]
    if draft_src:
        def sents(text):
            body = "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("#"))
            return [x for p in re.split(r"\n\s*\n", body) for x in sentences(p) if x.strip()]
        bs = sents("\n\n".join(re.sub(r"^#+[^\n]*", "", u["text"]) for u in draft_src))
        as_ = sents(clean)
        sm = difflib.SequenceMatcher(a=bs, b=as_, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != "equal":
                diff_rows.append({"op": tag, "before": " ".join(bs[i1:i2])[:600], "after": " ".join(as_[j1:j2])[:600]})
    first, last = (hist[0], hist[-1]) if hist else ({}, {})
    cl = ["# Change log\n", f"Case {case_id}. Generated by the results-discussion skill (rd_finalize.py).\n",
          "## Actions\n",
          "1. Extracted the materials into a fact base with paragraph-id locators (rd_init.py): "
          f"{state.get('n_facts', '?')} numbers, {state.get('n_figures', '?')} figure/table captions, {state.get('n_refs', '?')} references.",
          f"2. Built a findings ledger with evidence tiers (rd_ledger.py): {len(findings)} findings, {len(dpoints)} discussion points, {len(lims)} limitations.",
          f"3. Drafted Results/Discussion from the ledger and audited it {len(hist)} time(s) (rd_check.py): "
          f"errors {first.get('errors', '?')} -> {last.get('errors', '?')}, warnings {first.get('warnings', '?')} -> {last.get('warnings', '?')}, "
          f"untraced numbers {first.get('numbers_untraced', '?')} -> {last.get('numbers_untraced', '?')}.",
          "4. Removed evidence anchors from the clean text; built the evidence map and rendered DOCX/PDF/PNG previews (rd_finalize.py).\n"]
    if changes:
        cl.append("## Edits recorded by the writer (before -> after, reason)\n")
        for c in changes:
            cl.append(f"- **{c.get('action', 'edit')}** {c.get('target', '')}: {c.get('before', '')} -> {c.get('after', '')} ({c.get('reason', '')})")
    if diff_rows:
        cl.append("\n## Sentence-level diff against the supplied draft\n")
        for d in diff_rows[:40]:
            cl.append(f"- {d['op']}: \"{d['before']}\" -> \"{d['after']}\"")
    cl.append("\n## Items needing human confirmation\n")
    cl += [f"- {h}" for h in human] or ["- none recorded"]
    cl.append("\n## Unresolved issues\n")
    cl += [f"- {x}" for x in open_issues] or ["- no blocking audit errors"]
    if open_warn:
        cl.append("\n## Audit warnings kept (justify or fix in the next revision)\n")
        cl += [f"- {x}" for x in open_warn[:40]]
    write_text(os.path.join(out, "change_log.md"), "\n".join(cl) + "\n")

    # ---------------------------------------------------------------- deliverable files
    stem = a.stem
    md_out = os.path.join(out, stem + ".md")
    write_text(md_out, clean)
    render_log = []
    if not a.no_render:
        # separate process with a hard timeout: the agent's bash calls die at about 60 s
        tmo = int(os.environ.get("RD_RENDER_TIMEOUT", "45"))
        try:
            r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "render.py"), md_out, "--out-dir", out,
                                "--formats", "docx,pdf,png", "--stem", stem], capture_output=True, text=True, timeout=tmo)
            try:
                render_log = json.loads(r.stdout)
            except ValueError:
                render_log = [f"render exit {r.returncode}: {(r.stderr or r.stdout)[-300:]}"]
        except subprocess.TimeoutExpired:
            render_log = [f"render timed out after {tmo} s; Markdown (and any DOCX already written) is the deliverable"]
        except Exception as e:  # noqa: BLE001
            render_log = [f"render failed: {e}"]
    files = sorted(os.path.relpath(p, out) for p in glob.glob(os.path.join(out, stem + "*")))
    write_json(os.path.join(out, "evidence_map.json"), emap)
    em = ["# Evidence map\n", "| claim | section | text | source (paragraph id) | verbatim quote | verified |", "|---|---|---|---|---|---|"]
    for r in emap:
        srcs = ([s for s in r["sources"] if s.get("type") == "number" and s.get("in_sentence")]
                or [s for s in r["sources"] if s.get("type") != "number"][:1] or r["sources"][:1])
        for s in srcs or [{}]:
            loc = s.get("location") or s.get("figure_or_table") or s.get("id") or ""
            em.append(f"| {r['claim_id']} | {r['section']} | {r['text'][:120].replace('|', '/')} | {loc} | "
                      f"{(s.get('quote') or '')[:120].replace('|', '/')} | {s.get('quote_verified', '')} |")
        for l in r["literature"]:
            em.append(f"| {r['claim_id']} | {r['section']} | (literature) | ref [{l['ref']}] {l.get('location') or ''} | "
                      f"{(l.get('reference_text') or '')[:120].replace('|', '/')} | {l.get('reference_text') != 'NOT IN MATERIAL'} |")
    write_text(os.path.join(out, "evidence_map.md"), "\n".join(em) + "\n")

    # ---------------------------------------------------------------- verification report
    checks = constraint_checks(" ".join(str(case.get(x, "")) for x in ("task_instruction", "instruction")) +
                               json.dumps({k: v for k, v in case.items() if k.startswith("organizer")}, ensure_ascii=False),
                               clean, lang, sec_kinds | ({"limitations"} if re.search(r"limitation|局限", clean, re.I) else set()))
    tiers = {}
    for f in findings.values():
        tiers[f["tier"]] = tiers.get(f["tier"], 0) + 1
    vr = ["# Verification report\n",
          f"- numbers in text: {rep.get('numbers_total', 0)}; traced to materials: {rep.get('numbers_traced', 0)}; "
          f"derived (computed, logged): {rep.get('numbers_derived', 0)}; untraced: {rep.get('numbers_untraced', 0)}",
          f"- evidence-map sentences: {len(emap)}; number quotes verified verbatim against source paragraphs: {n_quotes_ok}/{n_quotes}",
          f"- findings by evidence tier: {tiers}",
          f"- audit: {rep.get('errors', '?')} errors, {rep.get('warnings', '?')} warnings ({rep.get('counts', {})})",
          f"- audit iterations: {len(hist)}; first {first.get('errors', '?')}E/{first.get('warnings', '?')}W -> last {last.get('errors', '?')}E/{last.get('warnings', '?')}W",
          "\n## Constraint checks\n"] + [f"- {c['result']}: {c['check']} (value: {c['value']})" for c in checks]
    vr.append("\n## Rendering\n")
    if isinstance(render_log, dict):
        for at in render_log.get("attempts", []):
            vr.append(f"- {at.get('format')} via {at.get('route')}: " + ("ok" if at.get("ok") else
                      "failed (" + str(at.get("error", ""))[:120].replace("\n", " ") + ")"))
    else:
        vr += [f"- {x}" for x in (render_log or ["rendering skipped (--no-render)"])]
    write_text(os.path.join(out, "verification_report.md"), "\n".join(str(x) for x in vr) + "\n")

    # ---------------------------------------------------------------- result.json
    errors = rep.get("errors", 0) or 0
    complete = bool(md.strip()) and "results" in sec_kinds and "discussion" in sec_kinds and errors == 0 \
        and all(c["result"] != "FAIL" for c in checks)
    status = "complete" if complete else ("partial" if md.strip() else "failed")
    deliverable = {"format": "Markdown (primary, editable) + DOCX + PDF/PNG preview", "files": files,
                   "language": lang, "text": clean}
    change_log = {"actions": [x for x in cl[3:7]], "writer_edits": changes, "draft_diff": diff_rows[:40],
                  "human_confirmation": human, "unresolved": open_issues, "file": "change_log.md"}
    extra = read_json(os.path.join(work, "extra.json"), {}) or {}
    result = {"case_id": case_id}
    for key in contract:
        if key == "case_id":
            continue
        if cc._is_id(key):  # the contract's own spelling of the id (caseId ...) carries the id too
            result[key] = case_id
            continue
        kl = key.lower()
        if key in extra:
            result[key] = extra[key]
        elif re.search(r"deliver|manuscript|draft|output|text|section|result$|产物|稿", kl):
            result[key] = deliverable
        elif re.search(r"evidence|source|provenance|map|claim|证据|来源", kl):
            result[key] = {"file": "evidence_map.json (full rows with verbatim quotes) + evidence_map.md",
                           "n_claims": len(emap), "items": compact_emap(emap)}
        elif re.search(r"preserv|fact|number|事实|数字", kl):
            result[key] = {"summary": f"{rep.get('numbers_traced', 0)}/{rep.get('numbers_total', 0)} numbers traced to the "
                                      f"materials, {rep.get('numbers_derived', 0)} computed, {rep.get('numbers_untraced', 0)} untraced",
                           "items": [{k3: (v3[:120] if isinstance(v3, str) else v3) for k3, v3 in x.items() if k3 != "sentence"}
                                     for x in preserved]}
        elif re.search(r"change|log|revision|diff|修改|记录", kl):
            result[key] = change_log
        elif re.search(r"uncertain|confirm|gap|limit|boundary|确认|边界|缺口", kl):
            result[key] = {"human_confirmation": human, "gaps": [_author(g) for g in state.get("gaps", [])], "unresolved": open_issues}
        elif kl == "status":
            result[key] = status
        else:
            result[key] = f"see files {files} and verification_report.md (no specific mapping for this key)"
    result.setdefault("status", status)
    result["uncertainty"] = human[:50]
    result["material_gaps"] = [_author(g) for g in state.get("gaps", [])]
    result["run_report"] = {
        "skill": "results-discussion-evidence-lock", "elapsed_s": round(now() - state["t0"], 1) if state.get("t0") else None,
        "mode": state.get("mode"), "language": lang, "audit_iterations": len(hist),
        "audit_first": {k2: first.get(k2) for k2 in ("errors", "warnings", "numbers_untraced")},
        "audit_final": {k2: rep.get(k2) for k2 in ("errors", "warnings", "numbers_total", "numbers_traced",
                                                    "numbers_derived", "numbers_untraced")},
        "quotes_verified": f"{n_quotes_ok}/{n_quotes}", "findings_by_tier": tiers, "constraint_checks": checks,
        "files": sorted(os.listdir(out)), "problems": problems}
    write_json(os.path.join(work, "result_full.json"), result)
    result = fit_result(result)
    write_json(os.path.join(out, "result.json"), result)
    print(f"rd_finalize: status={status} errors={errors} numbers traced {rep.get('numbers_traced', 0)}/{rep.get('numbers_total', 0)} "
          f"quotes {n_quotes_ok}/{n_quotes} files={files}")
    for c in checks:
        print(f"  {c['result']}: {c['check']} ({c['value']})")



def guidance(work, out):
    """Tell the agent exactly what to do next, so it does not inspect outputs or loop on warnings."""
    rep = read_json(os.path.join(work, "check_report.json"), {}) or {}
    res = read_json(os.path.join(out, "result.json"), {}) or {}
    cnt_path = os.path.join(work, "finalize_count")
    try:
        n = int(read_text(cnt_path).strip() or 0) + 1
    except ValueError:
        n = 1
    write_text(cnt_path, str(n))
    errs = [i for i in rep.get("issues", []) if str(i.get("code", "")).startswith("E")]
    size = os.path.getsize(os.path.join(out, "result.json")) if os.path.exists(os.path.join(out, "result.json")) else 0
    print(f"result.json: status={res.get('status')} keys={len(res)} ({size} bytes); outputs verified by this script. "
          f"{elapsed_note(work, hint=False)}")
    rr = res.get("run_report") or {}
    bad = [c for c in rr.get("constraint_checks", []) if c.get("result") != "PASS"]
    state = read_json(os.path.join(work, "rd_state.json"), {}) or {}
    no_log = state.get("mode") == "revise" and not (read_json(os.path.join(work, "changes.json"), []) or [])
    # Results written as one block reads as a data dump: one paragraph per figure/table or question
    long_paras = []
    try:
        md_txt = read_text(os.path.join(out, "results_discussion.md"))
        sys.path.insert(0, HERE)
        from rd_check import split_sections as _ss  # noqa: E402
        for kind, _h, block in _ss(md_txt):
            if kind != "results":
                continue
            for blk in re.split(r"\n\s*\n", block):
                zh = len(re.findall(r"[\u4e00-\u9fff]", blk))
                size = zh if zh > 50 else len(blk.split())
                if size > (450 if zh > 50 else 200):
                    long_paras.append(size)
    except Exception:  # noqa: BLE001
        pass
    if (errs or bad or no_log or long_paras) and n < 2:
        print(f"{len(errs) + len(bad) + int(no_log) + len(long_paras)} item(s) to fix (edit only these in work/sections/, then rerun rd_finalize.py once):")
        for sz in long_paras:
            print(f"  W-RESULTS-BLOCK: a Results paragraph has {sz} words/characters. Split it: one paragraph per figure/table "
                  "or per question, each opening with a topic sentence (what was compared), in figure/table order.")
        if no_log:
            print("  E-NO-CHANGELOG: revise mode but work/changes.json is missing. Write it now: one entry per sentence of the "
                  "supplied draft, [{\"action\": \"keep|correct|retire|split|add\", \"target\": \"draft sentence N\", "
                  "\"before\": \"draft text\", \"after\": \"new text or (removed)\", \"reason\": \"which value/test/source "
                  "shows the draft was wrong or unsupported\"}], then rerun rd_finalize.py.")
        for c in bad:
            print(f"  {c['result']}: {c['check']} (now {c['value']})")
            if c.get("target") and isinstance(c.get("value"), int):
                d = c["value"] - c["target"]
                print(f"    REQUIRED: {'cut' if d > 0 else 'add'} about {abs(d)} to reach {c['target']}: "
                      + ("drop secondary values and repeated numbers from Results, merge Discussion sentences that "
                         "restate results; keep every in-scope figure, negative result and CHECK clause."
                         if d > 0 else "expand the Discussion (interpretation, literature relation, limitations)."))
        for i in errs[:8]:
            print(f"  {i['code']} [{i.get('section')}] {i.get('msg', '')[:220]}" + (f" :: {i['sentence'][:120]}" if i.get("sentence") else ""))
    else:
        print("DONE. Stop now: reply with the final message (status, files, items for the author). Do not re-open or "
              "re-check the outputs; remaining warnings are recorded in change_log.md and verification_report.md.")


def _fallback(exc):
    """Never leave the run without a result.json: keep what exists, mark it partial, record the error."""
    import traceback
    traceback.print_exc()
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    ap.add_argument("--out", default=DEFAULT_OUT)
    a, _ = ap.parse_known_args()
    state = read_json(os.path.join(a.work, "rd_state.json"), {}) or {}
    path = os.path.join(a.out, "result.json")
    res = read_json(path, {}) or {}
    res.setdefault("case_id", state.get("case_id", "UNKNOWN_CASE_ID"))
    for k in state.get("contract_keys", []):
        res.setdefault(k, "not produced: rd_finalize.py failed; see run_report.error")
    draft = os.path.join(a.work, "draft.md")
    if os.path.exists(draft):
        clean = ANCHOR.sub("", read_text(draft))
        write_text(os.path.join(a.out, "results_discussion.md"), clean)
        res["deliverable_file"] = "results_discussion.md"
    res["status"] = "partial"
    res.setdefault("run_report", {})["error"] = f"rd_finalize.py: {type(exc).__name__}: {exc}"
    write_json(path, res)
    print(f"rd_finalize FAILED ({exc}); wrote a partial result.json. Fix the cause or report it.")


if __name__ == "__main__":
    try:
        if "--no-render" not in sys.argv:
            # pass 1 without rendering, so a complete result.json exists even if rendering is slow or killed
            argv0 = sys.argv[:]
            sys.argv = argv0 + ["--no-render"]
            main()
            sys.argv = argv0
            print("pass 1 (no render) done; rendering DOCX/PDF/PNG ...", flush=True)
        main()
        _a = argparse.ArgumentParser()
        _a.add_argument("--work", default=DEFAULT_WORK)
        _a.add_argument("--out", default=DEFAULT_OUT)
        _ns, _ = _a.parse_known_args()
        guidance(_ns.work, _ns.out)
    except Exception as e:  # noqa: BLE001
        _fallback(e)
