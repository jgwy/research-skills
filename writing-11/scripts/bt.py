#!/usr/bin/env python3
"""bt.py: segment-locked bilingual academic translation with deterministic invariant checks.

Commands (all print compact, model-readable text; all write files under --work and --out):
  prepare   discover the source, segment it into paragraph/sentence units with ids, extract invariants,
            propose glossary candidates, plan batches, write a skeleton result.json, print batch 1.
  glossary  merge 'source<TAB>target<TAB>basis' lines (heredoc) into the locked glossary, validate them against the
            source; --candidates pages through all term candidates.
  next      ingest a translation batch (heredoc on stdin or --file), check it, rebuild partial outputs,
            print the next batch. Every view is kept under 6 KB (tool output over 8 KB may be pruned).
  check     whole-document QA: coverage, numbers, units, citations, math, glossary lock, hedges, negation,
            causal strength, untranslated residue, length; prints the fix list.
  fix       ingest corrections (same @@ format, each with a '%% reason:' line) or waivers ('!! ID kind: why').
  finalize  assemble translation/bilingual/alignment/glossary/QA/change-log outputs (.md, .docx, .html, .csv), render PDF/PNG previews (40 s cap in total), write result.json with every output_contract key.
  render    retry the previews only (same cap); `finalize --no-render` then records them.
  status    progress, elapsed time and what to do next.
  selftest  run built-in unit tests of the checkers.

Translation file format (what the model writes):
  @@ C01-P003#1
  <target text for that unit>
  @@ C01-P003#2
  =                      <- merged into the previous unit's translation (alignment kept)
  %% note: <uncertainty or human-confirmation item for the unit above>
"""
import argparse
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
import btbase  # noqa: E402
from btout import *  # noqa: E402,F401,F403


def cmd_prepare(a):
    t0 = time.time()
    d = btio.discover(a.case)
    case = d["case"]
    work = Path(a.work)
    (work / "trans").mkdir(parents=True, exist_ok=True)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    src_lang = a.src or d["source_lang"]
    notes = list(d["notes"])
    if src_lang not in ("en", "zh"):
        notes.append("source language detected as '%s'; treated as en. Mixed/unsupported language: verify." % src_lang)
        src_lang = "en" if src_lang != "zh" else src_lang
    tgt_guess, forms = btio.target_from_instruction(case.instruction, src_lang)
    tgt_lang = a.tgt or tgt_guess
    mode = a.mode
    if mode == "auto":
        mode = "postedit" if d["draft_blocks"] else ("revise" if tgt_lang == src_lang else "translate")
    if mode == "revise":
        tgt_lang = src_lang
    if mode == "translate" and tgt_lang == src_lang:
        notes.append("instruction asks for the same language as the source: switched to revise mode")
        mode = "revise"
    if not a.scope:
        try:
            a.scope = scope_from_instruction(case.instruction, d["blocks"], notes)
        except Exception as e:  # noqa: BLE001  (never block prepare on the scope helper)
            notes.append("id-range scope from the instruction not applied (%s); pass --scope if only part is asked"
                         % type(e).__name__)
    instr = case.instruction or ""
    if btbase.REFS_IN_SCOPE and not a.translate_refs and src_lang != tgt_lang and mode == "translate" \
            and not re.search(r"(\u53c2\u8003\u6587\u732e|references?)[^\u3002\uff1b;.]{0,24}(\u4e0d\u8bd1|\u4fdd\u7559\u539f\u6587|\u539f\u6587\u4e0d\u8bd1|verbatim|untranslated|not translated)", instr, re.I) \
            and re.search(r"(\u8bd1|translat)", instr, re.I):
        a.translate_refs = True
        notes.append("the instruction asks for the references to be translated with the text: reference entries are translated "
                     "(authors, years, volumes and pages copied exactly)")
    units, paras = build_units(d["blocks"], src_lang, a.translate_refs, a.scope, mode, d["draft_blocks"])
    if d["draft_blocks"] and not any("base" in u for u in units):
        notes.append("draft translation has %d blocks but source has %d: cannot align by paragraph; draft ignored, "
                     "full translation produced instead" % (len(d["draft_blocks"]), len(d["blocks"])))
        if mode == "postedit":
            mode = "translate"
    for u in units:
        u["inv"] = invariants(u["src"])
    total_words = sum(len(u["src"].split()) if src_lang == "en" else len(u["src"]) / 1.6
                      for u in units if u["policy"] == "translate")
    mb = batch_bytes_for(units)
    bw = a.batch_words or max(900, min(1600 if mb <= BATCH_VIEW_BYTES else 2300, int(total_words / TARGET_BATCHES) + 1))
    if mode in ("postedit", "revise"):
        bw = int(bw * 0.8)
        mb = BATCH_VIEW_BYTES
    batches = plan_batches_balanced(units, src_lang, bw, mb)
    if mode in ("postedit", "revise"):
        # units with a base text are complete already; batches are review passes
        pass
    # glossary candidates + term bank suggestions
    cands = btcore.term_candidates([{"id": u["id"], "text": u["src"], "type": u["type"]}
                                    for u in units if u["policy"] == "translate"], src_lang)
    try:  # single-occurrence domain terms (hyphenated compounds, named quantities, technical bigrams)
        cands += btcore.domain_terms([{"id": u["id"], "text": u["src"]} for u in units if u["policy"] == "translate"],
                                     src_lang, known=[c["term"] for c in cands] + [c.get("abbr", "") for c in cands])
    except Exception:
        pass
    bank = load_term_bank()
    lines = ["# source\ttarget\tnote   <- glossary_work.txt format (edit target; '|' separates allowed variants;"
             " note 'keep' = keep source form)"]
    sup_seen = set()
    for c in d["glossary_supplied"]:
        if c[0].lower() in sup_seen or re.search(r"legacy|deprecated|obsolete|outdated|\u65e7|\u5f03\u7528", c[2] or "", re.I):
            lines.append("# %s\t%s\tsupplied twice or marked stale (%s): NOT locked, reported as a glossary conflict"
                         % (c[0], c[1], c[2] or "duplicate"))
            continue
        sup_seen.add(c[0].lower())
        lines.append("%s\t%s\tsupplied by case (locked)" % (c[0], c[1]))
    cand_lines = []
    for c in cands:
        term = c["term"]
        sug = bank.get(term.lower()) or (bank.get(c.get("abbr", "").lower()) if c.get("abbr") else None)
        sugtxt = "; ".join("%s%s" % (s["zh"], " (%s)" % s["domain"] if s["domain"] else "") for s in sug) if sug else ""
        cnt = c.get("count", "")
        label = term + (" (%s)" % c["abbr"] if c.get("abbr") else "")
        cand_lines.append("%s\t%s\t%s\tfirst=%s%s" % (label, cnt, c["kind"], c["first"],
                                                      ("\tbank: " + sugtxt) if sugtxt else ""))
    atomic_write(work / "term_candidates.txt", "\n".join(cand_lines) + "\n")
    gl = work / "glossary_work.txt"
    if not gl.exists():
        atomic_write(gl, "\n".join(lines) + "\n")
    # ambiguous words present in the source (domain-dependent senses)
    amb = []
    srcblob = " ".join(u["src"] for u in units).lower()
    for k, v in bank.items():
        if len(v) > 1 and re.search(r"(?<![a-z])" + re.escape(k) + r"(?:s|es)?(?![a-z])", srcblob):
            amb.append("%s: %s" % (k, " / ".join("%s[%s]" % (x["zh"], x["domain"]) for x in v)))
    st = {
        "version": VERSION, "started_at": t0 - a.already_elapsed, "case_path": str(case.path),
        "case_id": case.case_id, "contract": case.contract, "contract_keys": case.contract_keys,
        "instruction": case.instruction, "source_meta": case.source, "source_desc": d["source_desc"],
        "src_lang": src_lang, "tgt_lang": tgt_lang, "mode": mode, "forms": forms, "notes": notes,
        "units": units, "paras": paras, "batches": batches, "cursor": 0, "batch_words": bw,
        "glossary_supplied": d["glossary_supplied"], "ambiguous_terms": amb[:30],
        "out": str(Path(a.out).resolve()), "work": str(work.resolve()), "trans_seq": 0, "fix_seq": 0,
        "checks_run": 0, "translate_refs": a.translate_refs, "calls": 3, "last_call_t": time.time(),
    }
    save_state(a, st)
    assemble(a, st, final=False)
    n_tr = sum(1 for u in units if u["policy"] == "translate")
    n_vb = sum(1 for u in units if u["policy"] == "verbatim")
    n_oos = sum(1 for u in units if u["policy"] == "out_of_scope")
    tc = Counter(p["type"] for p in paras)
    head = ["PREPARED case_id=%s mode=%s %s->%s source=%s" % (case.case_id, mode, src_lang, tgt_lang,
                                                              clip(str(d["source_desc"]), 120)),
            "paragraphs=%d %s | units: translate=%d verbatim=%d out_of_scope=%d | ~%d words | %d batches"
            % (len(paras), dict(tc), n_tr, n_vb, n_oos, total_words, len(batches)),
            "forms asked (guess): %s; all forms are produced. contract keys: %s; skeleton result.json written."
            % (forms, case.contract_keys)]
    secs = OrderedDict()
    for p_ in paras:
        k_ = (p_.get("section") or "-")[:40]
        secs.setdefault(k_, [0, 0])
        secs[k_][0] += 1
        secs[k_][1] += int(p_["policy"] == "out_of_scope")
    head.append(clip("SECTIONS (paragraphs%s): " % (", out of scope" if a.scope else "") + "; ".join(
        "%s %d%s" % (k_, v[0], ("/%d out" % v[1]) if v[1] else "") for k_, v in secs.items()), 700))
    if not a.scope:
        head.append("If the instruction asks for only some sections, re-run prepare with --scope 'Title|Abstract|...' "
                    "(regex on section names or paragraph ids); otherwise everything is translated.")
    head += ["NOTE: " + clip(n, 200) for n in notes[:5]]
    if d["glossary_supplied"]:
        head.append("SUPPLIED GLOSSARY: %d terms, locked automatically." % len(d["glossary_supplied"]))
    if amb:
        head.append(clip("AMBIGUOUS (pick this paper's sense): " + " | ".join(amb[:8]), 500))
    head.append(clip("TERM CANDIDATES (%d; `glossary --candidates` lists all): " % len(cand_lines) + "; ".join(
        short_cand(c) for c in cand_lines[:30]), 1500))
    head.append("NEXT, ONE bash call: python3 %s glossary <<'GL'\n<source>\\t<target>\\t<basis>   (one term per line)\nGL\n"
                "then python3 %s next <<'BT_END' ...batch 1... BT_END   (both heredocs may go in the same call)"
                % (script(), script()))
    gl_now, _ = load_glossary(st, a)
    st["_glossary_cache"] = [{"source": g["source"], "targets": g["targets"], "keep": g.get("keep")} for g in gl_now]
    print_batch(st, 0, first=True, head=head)


def cmd_next(a):
    st = load_state(a)
    gl, conflicts = load_glossary(st, a)
    st["_glossary_cache"] = [{"source": g["source"], "targets": g["targets"], "keep": g.get("keep")} for g in gl]
    text = read_stdin()
    if a.file:
        text = Path(a.file).read_text(encoding="utf-8", errors="replace")
    saved = ingest(a, st, "batch", text)
    versions, notes, waivers, unknown = collect_versions(st, a)
    head = []
    if saved:
        entries, _, _ = parse_trans(text)
        known = {u["id"] for u in st["units"]}
        got = {resolve_id(k, known) for k in entries}
        cur_ids = st["batches"][st["cursor"]] if st["cursor"] < len(st["batches"]) else []
        targets = current_targets(st, versions)
        issues, _, _ = run_checks(st, a, targets, gl, waivers, only=set(got) | set(cur_ids))
        missing = [i for i in cur_ids if not versions.get(i)] if st["mode"] == "translate" else []
        errs = [x for x in issues if x["sev"] == "error"]
        head.append("SAVED %s: %d units parsed; batch %d missing=%d; checks: %d errors, %d warnings" % (
            saved.name, len(entries), st["cursor"] + 1, len(missing), len(errs),
            sum(1 for x in issues if x["sev"] == "warn")))
        if unknown:
            head.append(clip("UNKNOWN IDS ignored (copy ids exactly): %s" % unknown[:8], 300))
        if missing:
            head.append(clip("MISSING in this batch (add them to your next submission): " + ", ".join(missing), 400))
        for x in errs[:10]:
            head.append(clip("  ERR %s %s: %s" % (x["id"], x["kind"], x["msg"]), 180))
        if len(errs) > 10:
            head.append("  ... %d more (see `check`)" % (len(errs) - 10))
        if errs:
            head.append("  (correct them later in one `fix` call after `check`; keep sending NEW batches with `next`)")
    else:
        head.append("NOTHING ON STDIN: nothing saved (use a quoted heredoc: next <<'BT_END' ... BT_END).")
    if conflicts:
        head.append(clip("GLOSSARY CONFLICTS: " + " | ".join(conflicts[:5]), 500))
    if st["mode"] in ("postedit", "revise"):
        # every unit already has a current text: review batches advance one per submission
        if saved:
            st["cursor"] = min(len(st["batches"]), st["cursor"] + 1)
        nxt = st["cursor"]
        done = [i < nxt for i in range(len(st["batches"]))]
    else:
        done = batch_status(st, versions)
        nxt = next((i for i, dn in enumerate(done) if not dn), len(done))
        st["cursor"] = nxt
    save_state(a, {k: v for k, v in st.items() if not k.startswith("_")})
    a.no_render = True
    assemble(a, st, final=bool(st.get("finalized")), versions=versions)
    el = elapsed(st)
    remaining = len(done) - sum(done)
    head.append("PROGRESS: %d/%d batches complete; elapsed ~%ds of %ds; partial outputs refreshed in %s" % (
        sum(done), len(done), el, BUDGET_S, st["out"]))
    bl = budget_line(st, remaining)
    if bl and (bl.startswith("FINALIZE NOW") or not remaining):
        emit([bl] + head)
        return
    if bl:
        head.insert(0, bl)
    print_batch(st, nxt, head=head)


def cmd_check(a):
    st = load_state(a)
    gl, conflicts = load_glossary(st, a)
    versions, notes, waivers, unknown = collect_versions(st, a)
    targets = current_targets(st, versions)
    issues, hits, facts = run_checks(st, a, targets, gl, waivers)
    st["checks_run"] = st.get("checks_run", 0) + 1
    save_state(a, st)
    s = summarize(issues)
    write_qa(a, st, issues, hits, facts, gl, conflicts, versions)
    head = ["CHECK: %d errors, %d warnings, %d waived over %d units; elapsed ~%ds" % (
        s["errors"], s["warnings"], s["waived"], sum(1 for u in st["units"] if u["policy"] == "translate"), elapsed(st)),
        clip("by kind: " + ", ".join("%s=%d" % kv for kv in s["by_kind"].items()), 600)]
    if conflicts:
        head.append(clip("GLOSSARY CONFLICTS: " + " | ".join(conflicts[:8]), 600))
    umap = {u["id"]: u for u in st["units"]}
    errs = [x for x in issues if x["sev"] == "error"]
    pool = errs + ([x for x in issues if x["sev"] == "warn"] if a.warnings else [])
    shown = pool[a.offset:a.offset + a.limit]
    tail = []
    bl = budget_line(st, 0)
    if bl:
        head.insert(0, bl)
    if errs:
        tail.append("FIX (one call for all): python3 %s fix <<'BT_END'\n@@ <ID>\n<corrected full unit text>\n"
                    "%%%% reason: <what was wrong>\n!! <ID> <kind>: <why the flag is a false alarm>\nBT_END" % script())
    else:
        tail.append("No errors. NEXT: python3 %s readback (editor's read-back pass), then ONE fix with style "
                    "revisions + finalize" % script())
    body, used = [], 0
    budget = VIEW_LIMIT - 1200
    n_shown = 0
    for x in shown:
        u = umap.get(x["id"], {})
        ent = "- %s [%s] %s: %s\n    SRC: %s\n    TGT: %s" % (x["id"], x["sev"], x["kind"], clip(x["msg"], 120),
                                                         clip(u.get("src", ""), 160), clip(targets.get(x["id"]) or "", 160))
        if used + len(ent.encode("utf-8")) > budget:
            break
        body.append(ent)
        used += len(ent.encode("utf-8")) + 1
        n_shown += 1
    rest = len(pool) - a.offset - n_shown
    if rest > 0:
        body.append("[%d more: `check --offset %d`%s; all issues in %s]" % (
            rest, a.offset + n_shown, " --warnings" if a.warnings else "", wpath(a, "qa_last.json")))
    emit(head + body, tail)


def cmd_fix(a):
    st = load_state(a)
    text = read_stdin()
    if a.file:
        text = Path(a.file).read_text(encoding="utf-8", errors="replace")
    saved = ingest(a, st, "fix", text)
    save_state(a, st)
    if not saved:
        die("nothing on stdin; use a heredoc: bt.py fix <<'BT_END' ... BT_END")
    entries, _, wv = parse_trans(text)
    gl, _ = load_glossary(st, a)
    versions, notes, waivers, unknown = collect_versions(st, a)
    known = {u["id"] for u in st["units"]}
    ids = {resolve_id(k, known) for k in entries} | {w["id"] for w in waivers}
    targets = current_targets(st, versions)
    issues, _, _ = run_checks(st, a, targets, gl, waivers, only=ids)
    errs = [x for x in issues if x["sev"] == "error"]
    bl = budget_line(st, 0)
    if bl.startswith("FINALIZE NOW"):
        print(bl)
    print("FIX SAVED %s: %d revised units, %d waivers; remaining errors on these units: %d" % (
        saved.name, len(entries), len(wv), len(errs)))
    for x in errs[:10]:
        print("  ERR %s %s: %s" % (x["id"], x["kind"], x["msg"]))
    if unknown:
        print("UNKNOWN IDS ignored: %s" % unknown[:8])
    a.no_render = True
    assemble(a, st, final=bool(st.get("finalized")), versions=versions)
    if st.get("finalized"):
        print("Final outputs and result.json rebuilt with this fix (previews not re-rendered: run finalize to refresh).")
        return
    done = batch_status(st, versions) if st["mode"] == "translate" else [True]
    nxt = next((i for i, dn in enumerate(done) if not dn), None)
    if nxt is not None:
        st["_glossary_cache"] = [{"source": g["source"], "targets": g["targets"], "keep": g.get("keep")} for g in gl]
        print("NOTE: batches are still pending; send them with `next` (fix is for corrections). Pending batch:")
        print_batch(st, nxt)
    else:
        rb = st.get("readback") or {}
        if rb.get("pages"):
            print("NEXT: `check` again if needed, else python3 %s finalize" % script())
        else:
            print("NEXT: python3 %s readback (read-back pass over the whole target text), then one fix with style "
                  "revisions and finalize" % script())


def cmd_glossary(a):
    """Merge term lines from stdin/--file into glossary_work.txt, validate them against the source, print a compact report.
    Line formats accepted: 'source<TAB>target[<TAB>basis]', 'source -> target  (basis)', 'source = target'.
    '|' separates allowed variants; target 'keep' (or same as source) keeps the source form (acronyms, names)."""
    st = load_state(a)
    gp = wpath(a, "glossary_work.txt")
    if a.candidates:
        lines = wpath(a, "term_candidates.txt").read_text(encoding="utf-8").splitlines()
        page = lines[a.offset:]
        out, used = [], 0
        for ln in page:
            s = short_cand(ln)
            if used + len(s) + 3 > VIEW_LIMIT - 300:
                break
            out.append(s)
            used += len(s) + 3
        print("TERM CANDIDATES %d-%d of %d (term xCOUNT [bank]):" % (a.offset + 1, a.offset + len(out), len(lines)))
        print("; ".join(out))
        if a.offset + len(out) < len(lines):
            print("[more: glossary --candidates --offset %d]" % (a.offset + len(out)))
        return
    text = read_stdin()
    if a.file:
        text = Path(a.file).read_text(encoding="utf-8", errors="replace")
    added, rejected, removed = [], [], []
    if text.strip():
        existing = gp.read_text(encoding="utf-8").splitlines() if gp.exists() else []
        new_lines = []
        for raw in text.splitlines():
            line = raw.strip("\r")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            m = re.split(r"\t|\s*->\s*|\s*=>\s*|\s{2,}|\s=\s", line.strip(), maxsplit=2)
            m = [x.strip() for x in m]
            if len(m) < 2 or not m[0] or not m[1]:
                rejected.append(clip(line, 80))
                continue
            src, tgt = m[0], m[1]
            basis = m[2] if len(m) > 2 else ""
            if tgt in ("-", "DELETE", "delete"):
                removed.append(src)
                continue
            if tgt.lower() == "keep":
                tgt, basis = src, ("keep; " + basis).strip("; ")
            new_lines.append("%s\t%s\t%s" % (src, tgt, basis))
            added.append(src)
        # later definitions replace earlier ones for the same source term (case-insensitive)
        keys = {re.sub(r"\s*\([A-Z][A-Za-z0-9\-]*\)$", "", ln.split("\t")[0]).strip().lower() for ln in new_lines}
        keys |= {re.sub(r"\s*\([A-Z][A-Za-z0-9\-]*\)$", "", r).strip().lower() for r in removed}
        kept = [ln for ln in existing if ln.startswith("#") or not ln.strip()
                or re.sub(r"\s*\([A-Z][A-Za-z0-9\-]*\)$", "", re.split(r"\t|\s{2,}|\s*->\s*", ln)[0]).strip().lower()
                not in keys]
        atomic_write(gp, "\n".join(kept + new_lines) + "\n")
    gl, conflicts = load_glossary(st, a)
    blob = " ".join(u["src"] for u in st["units"] if u["policy"] == "translate")
    zero, report = [], []
    for g in gl:
        n = len(btcore.term_pattern(g["source"], st["src_lang"]).findall(blob))
        if n == 0:
            zero.append(g["source"])
        report.append("%s=%s(%d)" % (g["source"], "|".join(g["targets"]), n))
    lines = ["GLOSSARY: %d terms locked (%d new/updated, %d removed this call) in %s" % (len(gl), len(added),
                                                                                      len(removed), gp)]
    if rejected:
        lines.append(clip("REJECTED (need 'source<TAB>target'): " + " | ".join(rejected[:6]), 500))
    if conflicts:
        lines.append(clip("CONFLICTS: " + " | ".join(conflicts[:6]), 600))
    if zero:
        lines.append(clip("NOT FOUND IN SOURCE (check spelling or remove): " + "; ".join(zero[:15]), 500))
    lines.append(clip("LOCKED (occurrences in source): " + "; ".join(report), 3000))
    try:  # glossary gaps: in-scope candidates not covered by a locked term
        locked = [g["source"].lower() for g in gl]
        gaps = []
        for ln in wpath(a, "term_candidates.txt").read_text(encoding="utf-8").splitlines():
            term = re.sub(r"\s*\([^)]*\)$", "", ln.split("\t")[0]).strip()
            tl = term.lower()
            if not tl or any(tl in l or l in tl for l in locked):
                continue
            parts = ln.split("\t")
            kind = parts[2] if len(parts) > 2 else ""
            if kind in ("ngram", "word") and (set(tl.split()) & btcore.JUNK_IN_TERM or len(tl.split()) > 3):
                continue
            rank = {"acronym": 0, "defined": 0, "domain": 1, "word": 2, "ngram": 2}.get(kind, 3)
            if rank == 2 and len(parts) > 1 and parts[1].isdigit() and int(parts[1]) >= 4:
                rank = 0  # frequent terms first
            gaps.append((rank, len(gaps), short_cand(ln)))
        gaps = [g[2] for g in sorted(gaps)]
        if gaps:
            lines.append(clip("NOT YET LOCKED (domain candidates in scope; lock the real terms in the next glossary "
                              "call, ignore generic phrases): " + "; ".join(gaps[:30]), 1500))
    except Exception:
        pass
    lines.append("Every later batch view lists the locked terms it contains; `check` flags any non-compliant rendering.")
    emit(lines)


AUDIT_RE = re.compile(r"(\d+(?:\.\d+)?\s*%|\b(?:double[sd]?|twice|triple[sd]?|half|times|fold|"
                      r"increase[sd]?|decrease[sd]?|reduc\w+|improv\w+|higher|lower|greater|more than|less than)\b)",
                      re.I)


def cmd_audit(a):
    """Source consistency audit view: every quantitative claim in the prose next to the tables it can be checked
    against. The model recomputes and records conflicts as '%% note: SOURCE: ...' via `fix`."""
    st = load_state(a)
    units = st["units"]
    tables = [u for u in units if u["type"] == "table"]
    claims = [u for u in units if u["type"] in ("para", "caption") and btcore.extract_numbers(u["src"])
              and AUDIT_RE.search(u["src"])]
    lines = ["AUDIT: %d quantitative claims, %d tables. Recompute each claim from the tables/other claims; record "
             "every conflict or implausible value with `fix` as '@@ ID' + '%%%% note: SOURCE: <claim> vs <data>: "
             "<your arithmetic>' (no text line needed). Do not change the translation for source errors." %
             (len(claims), len(tables))]
    for u in tables:
        lines.append("TABLE %s: %s" % (u["id"], clip(u["src"].replace("\n", " // "), 900)))
    for u in claims:
        lines.append("%s: %s" % (u["id"], clip(u["src"], 260)))
    emit(lines[a.offset:] if a.offset else lines, more="use `audit --offset N` to page")


def cmd_render(a):
    st = load_state(a)
    out = Path(st["out"])
    paths = [out / n for n in ("translation.docx", "bilingual.docx", "tracked_changes.docx", "bilingual.html")
             if (out / n).exists()]
    if not paths:
        die("nothing to render: run finalize first")
    res = btrender.render_previews(paths, out, cap_s=a.cap)
    p = wpath(a, "previews.json")
    atomic_write(p, json.dumps(res, ensure_ascii=False))
    print("PREVIEWS: " + clip(json.dumps(res, ensure_ascii=False), 1500))
    print("Re-run `finalize --no-render` to record them in result.json (it reads %s)." % p)


def cmd_status(a):
    st = load_state(a)
    versions, _, _, _ = collect_versions(st, a)
    done = batch_status(st, versions) if st["mode"] == "translate" else \
        [i < st["cursor"] for i in range(len(st["batches"]))]
    print("case %s mode %s %s->%s: %d/%d batches complete, elapsed ~%ds" % (
        st["case_id"], st["mode"], st["src_lang"], st["tgt_lang"], sum(done), len(done), elapsed(st)))
    nxt = next((i for i, dn in enumerate(done) if not dn), None)
    if nxt is not None and a.show:
        gl, _ = load_glossary(st, a)
        st["_glossary_cache"] = gl
        print_batch(st, nxt)


def cmd_finalize(a):
    st = load_state(a)
    rb = st.get("readback") or {}
    over = int(st.get("calls", 0)) >= CALL_SOFT or elapsed(st) >= TIME_SOFT_S
    if st["mode"] == "translate" and not st.get("finalized") and not over and not rb.get("pages") \
            and not st.get("readback_asked"):
        st["readback_asked"] = True
        save_state(a, st)
        print("NOT FINALIZED YET: the read-back pass has not run. Run `python3 %s readback` (pages through the "
              "target text), then ONE `fix` with style revisions (or `readback --verdict \"no change needed: ...\"`), "
              "then finalize. (Finalize again right away only if the budget is tight; the change log then says the "
              "read-back was skipped.)" % script())
        return
    st["finalized"] = True
    save_state(a, st)
    qa = assemble(a, st, final=True)
    out = Path(st["out"])
    r = json.loads((out / "result.json").read_text(encoding="utf-8"))
    print("FINALIZED: " + r["run_report"]["summary"])
    print("status=%s; files: %s" % (r.get("status"), ", ".join(sorted(p.name for p in out.iterdir()))))
    prev = r.get("deliverable", {}).get("files", {}).get("previews") if isinstance(r.get("deliverable"), dict) else None
    if prev:
        print("previews: %s" % prev)
    miss = [k for k in st["contract_keys"] if k not in r]
    print("contract keys present: %s%s" % (len(st["contract_keys"]) - len(miss), (" MISSING " + str(miss)) if miss else " (all)"))
    if int(st.get("calls", 0)) >= CALL_SOFT or elapsed(st) >= TIME_SOFT_S:
        print("DONE. Budget reached: stop now and reply with a 3-line summary (further check/fix calls are refused).")
    else:
        print("DONE. Optional last step (at most one round): `check`, then `fix` with case-specific notes or "
              "corrections and `finalize` again in the same call; then stop with a 3-line summary.")


def readback_pages(st, targets):
    """Split the in-scope target text into pages of '@@ id' + target lines that fit one view."""
    pages, cur, used = [], [], 0
    limit = VIEW_LIMIT - 700
    for p in st["paras"]:
        if p["policy"] == "out_of_scope":
            continue
        block = ["## %s" % p["pid"]]
        for uid in p["units"]:
            t = targets.get(uid)
            if t is None:
                continue
            block.append("@@ %s\n%s" % (uid, t))
        txt = "\n".join(block)
        n = len(txt.encode("utf-8")) + 1
        if cur and used + n > limit:
            pages.append("\n".join(cur))
            cur, used = [], 0
        cur.append(txt)
        used += n
    if cur:
        pages.append("\n".join(cur))
    return pages


def cmd_readback(a):
    """Print the current target text (page by page, '@@ id' format ready to copy into `fix`) for the editor's
    read-back pass, and record which pages were read (the change log reports it; finalize asks for it once)."""
    st = load_state(a)
    versions, _, _, _ = collect_versions(st, a)
    targets = current_targets(st, versions)
    pages = readback_pages(st, targets)
    if not pages:
        print("READBACK: nothing translated yet.")
        return
    i = max(1, min(a.page, len(pages)))
    rb = st.setdefault("readback", {})
    rb["pages"] = len(pages)
    rb.setdefault("seen", [])
    if i not in rb["seen"]:
        rb["seen"].append(i)
    if a.verdict:
        rb["verdict"] = clip(a.verdict, 200)
    save_state(a, st)
    print("READBACK page %d/%d (target text as it stands; read it as a journal editor):" % (i, len(pages)))
    print(pages[i - 1])
    if i < len(pages):
        print("[next page: python3 %s readback --page %d]" % (script(), i + 1))
    else:
        print("END OF TEXT. Now ONE call: python3 %s fix <<'BT_END' with every sentence you rewrite for fluency, "
              "standard terms or consistency (@@ id, full new text, '%%%% reason: style: ...'), keeping every fact, "
              "number, citation and hedge; then python3 %s finalize in the same call. If nothing needs changing, run "
              "`readback --verdict \"no change needed: <why>\"` then finalize." % (script(), script()))


# ================================================================ selftest

def cmd_selftest(a):
    fails = 0

    def ok(name, cond):
        nonlocal fails
        print(("PASS " if cond else "FAIL ") + name)
        fails += 0 if cond else 1

    k = lambda iss: {i[0] for i in iss}  # noqa: E731
    ok("split en with et al./Fig.", len(btcore.split_sentences(
        "Smith et al. reported 3.5 mm. As shown in Fig. 2, it works. The end.", "en")) == 3)
    ok("split zh", len(btcore.split_sentences("\u6211\u4eec\u53d1\u73b0\u4e86A\u3002\u5b83\u4e0d\u540c\uff01\u7ed3\u675f\u3002", "zh")) == 3)
    ok("numbers identical", not btcore.compare_numbers("Output rose by 16.7% (n = 12).",
                                                       "\u4ea7\u91cf\u63d0\u9ad8\u4e8616.7%\uff08n = 12\uff09\u3002", "en", "zh"))
    ok("number rounded", "number_changed" in k(btcore.compare_numbers("rose 16.7%", "\u63d0\u9ad8\u4e8617%", "en", "zh")))
    ok("number missing", "number_missing" in k(btcore.compare_numbers("12 samples at 200 C", "12\u4e2a\u6837\u54c1", "en", "zh")))
    ok("million -> wan", not [i for i in btcore.compare_numbers("1.5 million people", "150\u4e07\u4eba", "en", "zh") if i[1] == "error"])
    ok("yi -> billion", not [i for i in btcore.compare_numbers("3\u4ebf\u5143", "300 million yuan", "zh", "en") if i[1] == "error"])
    ok("wan wrong scale", "number_missing" in k(btcore.compare_numbers("1.5 million", "15\u4e07", "en", "zh")))
    ok("sign lost", "number_sign" in k(btcore.compare_numbers("cooled to \u221220 \u00b0C", "\u51b7\u5374\u81f320 \u00b0C", "en", "zh")))
    ok("range not sign", not btcore.compare_numbers("5\u201310 mm", "5\u201310 mm", "en", "zh"))
    ok("word number ok", not [i for i in btcore.compare_numbers("3 groups", "three groups", "zh", "en") if i[1] == "error"])
    ok("citation kept", not btcore.compare_citations("as shown [3, 5\u20137]", "\u5982\u6587\u732e[3,5-7]\u6240\u793a"))
    ok("citation lost", "citation_missing" in k(btcore.compare_citations("as shown [3, 5\u20137]", "\u5982[3,5]\u6240\u793a")))
    ok("author-year", "citation_author_year" in k(btcore.compare_citations("(Smith et al., 2019)", "\uff08\u53f2\u5bc6\u65af\u7b49\uff0c2019\uff09")))
    ok("author-year kept", not btcore.compare_citations("(Smith et al., 2019)", "\uff08Smith\u7b49\uff0c2019\uff09"))
    ok("hedge dropped", "hedge_dropped" in k(btcore.compare_boundaries("This may improve strength.",
                                                                        "\u8fd9\u63d0\u9ad8\u4e86\u5f3a\u5ea6\u3002", "en", "zh")))
    ok("hedge kept", "hedge_dropped" not in k(btcore.compare_boundaries("This may improve strength.",
                                                                         "\u8fd9\u53ef\u80fd\u63d0\u9ad8\u5f3a\u5ea6\u3002", "en", "zh")))
    ok("negation dropped", "negation_dropped" in k(btcore.compare_boundaries("No difference was observed.",
                                                                              "\u89c2\u5bdf\u5230\u5dee\u5f02\u3002", "en", "zh")))
    ok("negation false friend", "negation_added" not in k(btcore.compare_boundaries("Two different groups.",
                                                                                     "\u4e24\u4e2a\u4e0d\u540c\u7684\u7ec4\u3002", "en", "zh")))
    ok("causal upgrade", "causal_upgraded" in k(btcore.compare_boundaries("X was associated with Y.",
                                                                           "X\u5bfc\u81f4\u4e86Y\u3002", "en", "zh")))
    ok("units", not btcore.compare_units("heated for 2 h at 200 \u00b0C", "\u5728200 \u2103\u4e0b\u52a0\u70ed2\u5c0f\u65f6"))
    ok("unit missing", "unit_missing" in k(btcore.compare_units("load of 5 kN", "\u8f7d\u8377\u4e3a5")))
    gl = [{"source": "atomic layer deposition", "targets": ["\u539f\u5b50\u5c42\u6c89\u79ef"], "keep": False},
          {"source": "ALD", "targets": ["ALD"], "keep": True}]
    iss, hits = btcore.compare_glossary("Atomic layer deposition (ALD) films", "\u539f\u5b50\u5c42\u6dc0\u79ef\uff08ALD\uff09\u8584\u819c", gl, "en")
    ok("glossary violation", any(i[0] == "glossary" for i in iss) and len(hits) == 2)
    ok("residue", "untranslated" in k(btcore.compare_residue("x", "\u8fd9\u662f the part that was not translated here", "en", "zh")))
    ok("math symbol", "math_symbol" in k(btcore.compare_math("p < 0.05", "p 0.05", )))
    ok("length short", "length_short" in k(btcore.compare_length(" ".join(["word"] * 40), "\u77ed\u53e5\u3002", "en", "zh")))
    tr, notes, wv = parse_trans("@@ A#1\n\u8bd1\u6587\u4e00\n%% note: check\n@@ A#2 =\n!! A#1 hedge_dropped: ok\n")
    ok("view tag on header ignored", parse_trans("@@ T1 [table]\na | b\n")[0]["T1"] == "a | b")
    ok("parse trans", tr["A#1"] == "\u8bd1\u6587\u4e00" and tr["A#2"] == "=" and notes["A#1"] == ["note: check"] and wv[0]["kind"] == "hedge_dropped")
    ok("classify caption", btcore.classify_unit("Fig 3. Tensile test results.") == "caption")
    ok("classify heading", btcore.classify_unit("Materials and Methods") == "heading")
    ok("caption label kept with caption", btcore.split_sentences(
        "Fig 4. Columns hold sand. The left one is dry.", "en")[0].startswith("Fig 4. Columns"))
    ok("3D is not a quantity", not btcore.compare_numbers("3D scanned models", "\u4e09\u7ef4\u626b\u63cf\u6a21\u578b", "en", "zh")
       and not btcore.compare_numbers("3D scanned models", "3D\u626b\u63cf\u6a21\u578b", "en", "zh"))
    ok("zh prose with statistics is not a table", btcore.classify_unit(
        "\u7ed3\u679c\uff1a\u4e09\u79cd\u6761\u4ef6\u4e0b\u4ea7\u7387\u5206\u522b\u4e3a12.6%\u300114.1%\u548c15.3%\uff08F = 4.27\uff0cp = 0.021\uff1bR\u00b2 = 0.58\uff09\uff0c"
        "\u5bf9\u7167\u7ec4\u4e3a9.8%\uff08n = 24\uff0cSD = 1.7\uff09\u3002", "Abstract", "abstract") == "para"
       and btcore.classify_unit("Glass 1.2 3.4 / Brass 5.6 7.8 / Copper 9.1 2.3 / Steel 4.5 6.7 8.9") == "table")
    ok("table with caption line -> native table", split_table("Table 1 X.\nA | B\n1 | 2\nNote: n = 3")
       == (["Table 1 X."], [["A", "B"], ["1", "2"]], ["Note: n = 3"]) and "| A | B |" in table_md("Table 1 X.\nA | B\n1 | 2"))
    ok("fragment glued back", len(btcore.split_sentences("Values were 5 (n = 3). Next we did X.", "en")) == 2)
    ok("acronym expansion", [c["term"] for c in btcore.term_candidates(
        [{"id": "x", "text": "Atomic Layer Deposition (ALD) and Electroencephalography (EEG) at 5 (MPa)", "type": "para"}],
        "en") if c.get("abbr")] == ["Atomic Layer Deposition", "Electroencephalography"])
    ok("zh noun 部分 is not a hedge", "hedge_added" not in k(btcore.compare_boundaries(
        "The lower part is wet.", "下面的部分是湿的。", "en", "zh")))
    ok("zh 不过 is not a negation", "negation_added" not in k(btcore.compare_boundaries(
        "It was slow, although others were fast.", "它较慢，不过其他的很快。", "en", "zh")))
    big = [{"id": "P%03d" % i, "pid": "P%03d" % i, "policy": "translate", "src": "word " * 60} for i in range(60)]
    bs = plan_batches_balanced(big, "en", 5000)
    ok("batch views under byte cap", all(sum(unit_view_bytes(next(u for u in big if u["id"] == i)) for i in b)
                                         <= BATCH_VIEW_BYTES for b in bs) and len(bs) >= 2)
    ok("row-spanned blank first cell stays in column 2", split_table("Z | P | V\nZa | m | 4.2\n | k | 21")[1][2]
       == ["", "k", "21"] and split_table("| a | b |\n| 1 | 2 |")[1] == [["a", "b"], ["1", "2"]])
    ok("'Fig 7 compares ...' prose is not a caption", btcore.classify_unit(
        "Fig 7 compares the mean hardness of samples under different curing temperatures.") == "para")
    ok("formula flag: layout vs inferred", eq_repair_flag("k'=k/Rs(4)", "k' = k / Rs  (4)")[0] == "layout"
       and eq_repair_flag("x=a12b(2)", "x = a ½ b  (2)")[0] == "inferred")
    ok("consistent audit note is not a human item", is_audit_ok("note: SOURCE: 0.42% as stated; consistent")
       and not is_audit_ok("note: SOURCE: 12% vs table 9%: inconsistent"))
    ok("two-row header merged", split_table("M | Signal\n10Hz | 50Hz\nSample | -12 | 3.4")[1][0]
       == ["M", "Signal (10Hz)", "Signal (50Hz)"])
    big2 = [{"id": "Q%03d" % i, "pid": "Q%03d" % i, "policy": "translate", "src": "word " * 120} for i in range(400)]
    ok("long text: larger batches, about TARGET_BATCHES", BATCH_VIEW_BYTES < batch_bytes_for(big2) <= BATCH_VIEW_MAX
       and batch_bytes_for(big[:5]) == BATCH_VIEW_BYTES)
    ok("budget guard", budget_line({"calls": CALL_HARD, "started_at": time.time()}, 3).startswith("FINALIZE NOW")
       and budget_line({"calls": 5, "started_at": time.time()}, 3) == ""
       and budget_line({"calls": 26, "started_at": time.time()}, 15) == ""
       and budget_line({"calls": 29, "started_at": time.time()}, 1).startswith("BUDGET")
       and refuse_reason({"calls": CALL_SOFT, "finalized": True, "started_at": time.time()}, "check").startswith("REFUSED")
       and refuse_reason({"calls": 10, "finalized": True, "started_at": time.time()}, "check") == ""
       and refuse_reason({"calls": CALL_HARD + 1, "started_at": time.time()}, "next").startswith("REFUSED")
       and refuse_reason({"calls": CALL_HARD + 1, "started_at": time.time()}, "finalize") == ""
       and budget_line({"calls": 9, "started_at": time.time() - TIME_SOFT_S - 5}, 0).startswith("BUDGET")
       and budget_line({"calls": 9, "started_at": time.time() - TIME_HARD_S - 5}, 4).startswith("FINALIZE NOW"))
    sc = scope_from_instruction("translate X01-P002 to X01-P004 and table X01-P009", [{"pid": "X01-P%03d" % i}
                                for i in range(1, 12)], [])
    ok("id-range scope from instruction", sc is not None and re.match(sc, "X01-P003") and re.match(sc, "X01-P009")
       and not re.match(sc, "X01-P005") and scope_from_instruction("translate everything", [{"pid": "A-P1"}], []) is None)
    fat = {"case_id": "x", "claims": [{"kind": "translation_unit", "evidence": "e" * 900, "source_id": "P%03d" % (i // 4),
                                       "location": "P%03d#%d" % (i // 4, i % 4 + 1), "result": "r" * 900, "check": "pass"}
                                      for i in range(600)], "result": {"translated_text": "t" * 1000}}
    ok("result.json kept under budget", len(fit_result_json(fat).encode("utf-8")) <= RESULT_BUDGET_BYTES
       and json.loads(fit_result_json({"case_id": "y", "claims": []}))["case_id"] == "y")
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.docx"
        btrender.write_docx(p, [("h1", "T"), ("p", "x & y < z"), ("tracked", btrender.word_diff("a b c", "a x c", "en")),
                                ("table", ([["a", "b"], ["1", "2"]], [3000, 3000]))])
        import zipfile
        z = zipfile.ZipFile(p)
        import xml.dom.minidom
        xml.dom.minidom.parseString(z.read("word/document.xml"))
        ok("docx well-formed", "w:ins" in z.read("word/document.xml").decode())
    print("SELFTEST %s (%d failures)" % ("OK" if not fails else "FAILED", fails))
    sys.exit(1 if fails else 0)


# ================================================================ main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", default=os.environ.get("BT_WORK", DEFAULT_WORK))
    ap.add_argument("--out", default=os.environ.get("BT_OUT", DEFAULT_OUT))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--case", default=None, help="case.json (default: /input/case.json)")
    p.add_argument("--src", choices=["en", "zh"], help="override source language")
    p.add_argument("--tgt", choices=["en", "zh"], help="override target language")
    p.add_argument("--mode", default="auto", choices=["auto", "translate", "postedit", "revise"])
    p.add_argument("--scope", default=None, help="regex on section names / paragraph ids to translate (default: all)")
    p.add_argument("--translate-refs", action="store_true", help="translate reference entries too (default: verbatim)")
    p.add_argument("--batch-words", type=int, default=0)
    p.add_argument("--already-elapsed", type=int, default=60, help="seconds already used before prepare")
    p = sub.add_parser("next")
    p.add_argument("--file")
    p = sub.add_parser("check")
    p.add_argument("--limit", type=int, default=40)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--warnings", action="store_true")
    p = sub.add_parser("glossary", help="merge term lines from a heredoc into glossary_work.txt and validate them")
    p.add_argument("--file")
    p.add_argument("--candidates", action="store_true", help="page through all term candidates")
    p.add_argument("--offset", type=int, default=0)
    p = sub.add_parser("audit", help="list quantitative claims next to the tables for a source consistency check")
    p.add_argument("--offset", type=int, default=0)
    p = sub.add_parser("render", help="(re)try PDF/PNG previews within --cap seconds")
    p.add_argument("--cap", type=int, default=RENDER_CAP_S)
    p = sub.add_parser("fix")
    p.add_argument("--file")
    p = sub.add_parser("readback", help="print the target text page by page for the editor's read-back pass")
    p.add_argument("--page", type=int, default=1)
    p.add_argument("--verdict", default="")
    p = sub.add_parser("finalize")
    p.add_argument("--no-render", action="store_true")
    p = sub.add_parser("status")
    p.add_argument("--show", action="store_true")
    sub.add_parser("selftest")
    a = ap.parse_args()
    if a.cmd == "finalize" and not hasattr(a, "no_render"):
        a.no_render = False
    if not hasattr(a, "no_render"):
        a.no_render = True
    if a.cmd not in ("prepare", "selftest"):
        why = tick_calls(a)
        if why:
            print(why)
            return
    fn = {"prepare": cmd_prepare, "next": cmd_next, "check": cmd_check, "fix": cmd_fix, "finalize": cmd_finalize, "readback": cmd_readback,
          "status": cmd_status, "selftest": cmd_selftest, "glossary": cmd_glossary, "render": cmd_render,
          "audit": cmd_audit}[a.cmd]
    if a.cmd == "selftest":
        return fn(a)
    try:
        fn(a)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001  (a short message instead of a traceback; outputs of the last good step stay)
        import traceback
        where = traceback.extract_tb(e.__traceback__)[-1]
        print("ERROR in `%s`: %s: %s (at %s:%d). Outputs from the last successful step are still in %s. If this "
              "repeats, run `python3 %s finalize --no-render`; never hand-write result.json." % (
                  a.cmd, type(e).__name__, clip(str(e), 200), Path(where.filename).name, where.lineno, a.out, script()))
        sys.exit(1)



if __name__ == "__main__":
    main()
