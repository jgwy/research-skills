#!/usr/bin/env python3
"""Step 1 driver: case.json + actual PDF(s) -> structured parse + complete fallback deliverable + short digest.

  python3 pa08_prepare.py [--input /input] [--work /app/work] [--out /app/output] [--ocr auto|force|off]

Writes (all under --out): parsed/<doc>.parsed.md, parsed/<doc>.structure.json, parsed/<doc>.blocks.csv,
parsed/tables/*.csv, result.json (every output_contract key + case_id, status 'partial' until finalize),
report.md, evidence_map.csv; and /app/work/answers.template.json for the agent. Prints a digest (< 3500 chars).
The parse runs in a detached worker; if it is not done in ~45 s the command returns and `--wait` resumes waiting.
"""
import argparse, csv, glob, hashlib, json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True  # the skill dir may be read-only; never leave __pycache__
sys.path.insert(0, HERE)

PDF_EXT = (".pdf",)
IMG_EXT = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def load_case(inp):
    for name in ("case.json", "input.json", "task.json"):
        p = os.path.join(inp, name)
        if os.path.exists(p):
            try:
                return json.load(open(p, encoding="utf-8")), p, None
            except Exception as e:
                return {}, p, "case.json is not valid JSON: %s" % e
    js = glob.glob(os.path.join(inp, "*.json"))
    for p in js:
        try:
            d = json.load(open(p, encoding="utf-8"))
            if isinstance(d, dict) and ("case_id" in d or "output_contract" in d):
                return d, p, None
        except Exception:
            pass
    return {}, None, "no case.json found under %s" % inp


def walk_strings(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from walk_strings(v, path + "." + str(k))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from walk_strings(v, path + "[%d]" % i)
    elif isinstance(o, str):
        yield path, o


def declared_files(case):
    """Files named anywhere in case.json (with sha256 when given next to them)."""
    out = {}

    def rec(o):
        if isinstance(o, dict):
            f = o.get("file") or o.get("path") or o.get("filename") or o.get("name")
            if isinstance(f, str) and re.search(r"\.(pdf|png|jpe?g|tiff?|json|md|txt|csv|docx?)$", f, re.I):
                out[f] = o.get("sha256") or out.get(f)
            for v in o.values():
                rec(v)
        elif isinstance(o, list):
            for v in o:
                rec(v)
        elif isinstance(o, str):
            for m in re.findall(r"[\w./\-]+\.(?:pdf|PDF)", o):
                out.setdefault(m, None)
    rec(case)
    return out


def enumerated_items(ti):
    """Items '(1) ... (2) ...' of the task text, imperative ones included ('(3) 给出公式 (1)-(3) 的原文形式。'): the
    markers must run 1, 2, 3, ... in order; an item is split at '？' into sub-questions; the last item ends at its
    first '。' (and after its last '？'), so a closing instruction ('最后统一注明出处') is not an item."""
    pos, k, start = [], 1, 0
    while True:
        m = None
        for c in re.compile(r"[\(（]\s*%d\s*[\)）]" % k).finditer(ti, start):
            before = ti[:c.start()].rstrip()
            if not before or before[-1] in "：:？?。；;，,、.\n":  # an item starts a clause; "公式 (1)" is a reference
                m = c
                break
        if not m:
            break
        pos.append(m); start = m.end(); k += 1
    if len(pos) < 2:
        return []
    out = []
    for i, m in enumerate(pos):
        seg = ti[m.end(): pos[i + 1].start() if i + 1 < len(pos) else len(ti)].strip()
        if i + 1 == len(pos):
            seg = re.split(r"[。\n]", seg)[0]
            if "？" in seg or "?" in seg:
                seg = seg[: max(seg.rfind("？"), seg.rfind("?")) + 1]
        parts = [x.strip(" ，,；;") for x in re.split(r"(?<=[?？])", seg) if x.strip(" ，,；;。")]
        out += [x for x in parts if len(x) > 4]
    return out


def find_questions(case):
    qs = []
    for key in ("questions", "qa", "queries", "items", "tasks", "required_outputs", "checklist"):
        v = case.get(key)
        if isinstance(v, list):
            for it in v:
                if isinstance(it, str):
                    qs.append(it)
                elif isinstance(it, dict):
                    t = it.get("question") or it.get("q") or it.get("text") or it.get("item") or json.dumps(it, ensure_ascii=False)
                    qs.append(("%s: " % it["id"] if "id" in it else "") + str(t))
    ti = case.get("task_instruction") or case.get("instruction") or case.get("task") or ""
    if isinstance(ti, str):
        qs += enumerated_items(ti)
    if isinstance(ti, str) and not qs:
        for seg in re.split(r"(?<=[?？。；;!！])\s*|(?<=[.])\s+(?=[A-Z])|\n+", ti):
            seg = seg.strip()
            if seg.endswith(("?", "？")) and len(seg) > 6:
                if re.search(r"[:：]", seg[:-1]):
                    tail = re.split(r"[:：]", seg)[-1].strip()
                    if len(tail) > 6:
                        seg = tail
                seg = re.sub(r"^\s*([\(（]\s*\d+\s*[\)）]|Q\d+[.:：]?|\d+[.)、])\s*", "", seg)
                qs.append(seg)
        for m in re.finditer(r"(?m)^\s*(?:Q\d+|\(\d+\)|\d+[.)、])\s*(.+)$", ti):
            if m.group(1) not in qs and len(m.group(1)) > 6:
                qs.append(m.group(1).strip())
    seen, out = set(), []
    for q in qs:
        if q not in seen:
            seen.add(q); out.append(q)
    return out[:40]


def statuses(case):
    st = (case.get("output_contract") or {}).get("status")
    if isinstance(st, dict) and isinstance(st.get("enum"), list):
        return st["enum"]
    if isinstance(st, list) and all(isinstance(x, str) for x in st):
        return st
    if isinstance(st, str) and "|" in st:
        return [s.strip().strip("` ") for s in st.split("|") if s.strip()]
    return ["answered", "partial", "insufficient_evidence", "input_error"]


def image_to_pdf(img, work):
    try:
        import fitz
        d = fitz.open(img)
        pdfb = d.convert_to_pdf()
        p = os.path.join(work, os.path.splitext(os.path.basename(img))[0] + ".img.pdf")
        open(p, "wb").write(pdfb)
        return p
    except Exception:
        return None


# ------------------------------------------------------------------ worker
def worker(a):
    import docparse as DP
    t0 = time.time()
    case, case_path, case_err = load_case(a.input)
    inv = []
    for root, _, files in os.walk(a.input):
        for f in sorted(files):
            p = os.path.join(root, f)
            try:
                inv.append({"file": os.path.relpath(p, a.input), "bytes": os.path.getsize(p), "sha256": sha256(p)})
            except Exception as e:
                inv.append({"file": os.path.relpath(p, a.input), "error": str(e)})
    decl = declared_files(case)
    problems = []
    for f, sh in decl.items():
        cand = [i for i in inv if i["file"] == f.lstrip("/").replace("input/", "", 1) or i["file"].endswith("/" + os.path.basename(f)) or i["file"] == os.path.basename(f)]
        if not cand:
            if f.lower().endswith(".pdf") or sh:
                problems.append({"type": "missing_file", "file": f, "detail": "named in case.json but not present under /input"})
        elif sh and all(c.get("sha256") != sh for c in cand):
            problems.append({"type": "sha256_mismatch", "file": f, "detail": "expected %s, got %s" % (sh[:16], cand[0].get("sha256", "")[:16])})
    pdfs = [os.path.join(a.input, i["file"]) for i in inv if i["file"].lower().endswith(PDF_EXT)]
    imgs = [os.path.join(a.input, i["file"]) for i in inv if i["file"].lower().endswith(IMG_EXT)]
    docs = []
    out_dir = os.path.join(a.out, "parsed")
    srcs = [(p, p) for p in pdfs]
    if not pdfs and imgs:
        for im in imgs:
            pp = image_to_pdf(im, a.work)
            if pp:
                srcs.append((pp, im))
    for p, orig in srcs:
        res = DP.parse_pdf(p, out_dir, os.path.join(a.work, "parse"), ocr=a.ocr, time_budget=max(60, 420 - (time.time() - t0)))
        res["source_file"] = os.path.relpath(orig, a.input) if orig.startswith(a.input) else orig
        files = DP.write_outputs(res, out_dir) if res.get("blocks") is not None else {}
        for e in res.get("errors", []):
            problems.append({"type": "unreadable_pdf", "file": res["source_file"], "detail": e})
        res["files"] = {k: (os.path.relpath(v, a.out) if isinstance(v, str) else [os.path.relpath(x, a.out) for x in v]) for k, v in files.items()}
        docs.append(res)
    import pa08_assist as AS
    for d in docs:
        d["source_file"] = d.get("source_file")
    qs = find_questions(case)
    q_short, q_full = AS.question_candidates(qs, [d for d in docs if d.get("blocks") is not None])
    open(os.path.join(a.work, "question_evidence.md"), "w", encoding="utf-8").write(q_full)
    state = {"q_short": q_short, "case": case, "case_path": case_path, "case_error": case_err, "inventory": inv, "declared": decl,
             "problems": problems, "docs_meta": [{"stem": d["stem"], "source_file": d["source_file"], "structure": d.get("files", {}).get("structure")}
                                                  for d in docs], "questions": find_questions(case), "statuses": statuses(case),
             "t_start": a.t0, "parse_seconds": round(time.time() - t0, 1)}
    json.dump(state, open(os.path.join(a.work, "pa08_state.json"), "w"), ensure_ascii=False, indent=1)
    import pa08_finalize as FN
    FN.build_and_write(a.work, a.out, interp=None)
    try:  # watchdog: finalize with whatever exists at T0+760 s if the agent never runs finalize (900 s hard limit)
        if os.path.exists(os.path.join(a.work, "pa08_finalized.flag")):
            os.remove(os.path.join(a.work, "pa08_finalized.flag"))
        subprocess.Popen([sys.executable, "-B", os.path.join(HERE, "pa08_finalize.py"), "--work", a.work, "--out", a.out,
                          "--watchdog", str((a.t0 or time.time()) + 760)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except Exception:
        pass
    open(os.path.join(a.work, "pa08_prepare.done"), "w").write("ok %.1f\n" % (time.time() - t0))


def digest(work, out):
    st = json.load(open(os.path.join(work, "pa08_state.json")))
    case = st["case"]
    L = []
    L.append("CASE %s | statuses %s | parse %.1fs" % (case.get("case_id"), "/".join(st["statuses"]), st["parse_seconds"]))
    ti = case.get("task_instruction") or case.get("instruction") or ""
    if ti:
        L.append("TASK: " + re.sub(r"\s+", " ", str(ti))[:700])
    oc = case.get("output_contract")
    if oc:
        L.append("CONTRACT keys: " + ", ".join(oc.keys()) if isinstance(oc, dict) else "CONTRACT: %s" % str(oc)[:200])
    other = [k for k in case if k not in ("case_id", "task_instruction", "output_contract", "source")]
    if other:
        L.append("OTHER case keys (read them with: python3 -c \"import json;print(json.load(open('/input/case.json'))['KEY'])\"): " + ", ".join(other)[:300])
    if st["questions"]:
        L.append("QUESTIONS/ITEMS detected (%d):" % len(st["questions"]))
        qs_short = st.get("q_short") or []
        for i, q in enumerate(st["questions"][:12], 1):
            L.append("  Q%d %s" % (i, q[:160]))
            if i - 1 < len(qs_short):
                L.append(qs_short[i - 1][:420])
        L.append("  (full candidate text: cat /app/work/question_evidence.md)")
    for p in st["problems"]:
        L.append("INPUT PROBLEM: %s %s - %s" % (p["type"], p["file"], p["detail"]))
    if st.get("case_error"):
        L.append("CASE ERROR: " + st["case_error"])
    for dm in st["docs_meta"]:
        if not dm.get("structure"):
            L.append("DOC %s: NOT PARSED" % dm["source_file"]); continue
        d = json.load(open(os.path.join(out, dm["structure"])))
        pages = d.get("pages", [])
        cols = {}
        for p in pages:
            cols.setdefault(p["columns"], []).append(p["page"])
        ocrp = [p["page"] for p in pages if p.get("ocr")]
        lowc = [(p["page"], p.get("coverage_vs_pdftotext")) for p in pages if (p.get("coverage_vs_pdftotext") or 1) < 0.97]
        L.append("DOC %s -> parsed/%s.* | %d/%s pages | backend %s | columns %s | OCR pages %s | coverage vs pdftotext %s%s" % (
            dm["source_file"], d["stem"], len(pages), d.get("pages_total"), d.get("backend"),
            "; ".join("%d-col: %s" % (k, _rng(v)) for k, v in sorted(cols.items())), _rng(ocrp) or "none", d.get("coverage_mean"),
            (" (low: %s)" % lowc[:6]) if lowc else ""))
        for e in d.get("errors", []) + d.get("warnings", []):
            L.append("  ! " + e)
        m = d.get("metadata", {})
        L.append("  title: %s [%s]" % ((m.get("title") or "NOT DETECTED")[:150], m.get("title_block")))
        L.append("  authors: %d | affiliations: %d | abstract: %s | keywords: %s | doi: %s" % (
            len(m.get("authors", [])), len(m.get("affiliations", [])), ("%d chars %s" % (len(m["abstract"]), m.get("abstract_blocks")[:3])) if m.get("abstract") else "NOT DETECTED",
            "yes" if m.get("keywords") else "none", m.get("doi")))
        secs = d.get("sections", [])
        L.append("  sections (%d): " % len(secs) + " | ".join("%s%s p%d" % ("  " * (s["level"] - 1) if False else "", s["title"][:38], s["page"]) for s in secs[:28]))
        for t in d.get("tables", []):
            L.append("  %s %s p%s %dx%d hdr%d %s%s%s" % (t["id"], t["label"], ",".join(map(str, t["pages"])), t["n_rows"], t["n_cols"], t["header_rows"],
                                                      t["method"], " cov%.2f" % t["token_coverage"] if t.get("token_coverage") is not None else "",
                                                      (" WARN: " + "; ".join(t["warnings"])[:160]) if t["warnings"] else ""))
        figs = d.get("figures", [])
        L.append("  figures: %d (%s)" % (len(figs), ", ".join("%s p%d" % (f["label"], f["page"]) for f in figs[:14])))
        eqs = d.get("equations", [])
        L.append("  equations: %d (numbered: %s)%s" % (len(eqs), ",".join(str(e["number"]) for e in eqs if e["number"])[:80],
                                                       " WARN: %d need checking" % sum(1 for e in eqs if e["warnings"]) if any(e["warnings"] for e in eqs) else ""))
        roles = {}
        for b in d.get("blocks", []):
            roles[b["role"]] = roles.get(b["role"], 0) + 1
        L.append("  blocks by role: " + ", ".join("%s %d" % kv for kv in sorted(roles.items())))
        L.append("  references: %d | headers/footers removed: %d" % (len(d.get("references", [])), len(d.get("headers_footers_removed", []))))
    L.append("FALLBACK written: /app/output/result.json (status partial), report.md, evidence_map.csv.")
    L.append("TEMPLATE /app/work/answers.template.json: [parse] items are PRE-FILLED from the parse with verified quotes - keep or fix them; "
             "fill the question entries; then save as /app/work/answers.json and run pa08_finalize.py.")
    return "\n".join(L)


def _rng(v):
    if not v:
        return ""
    v = sorted(v); out = []; s = p = v[0]
    for x in v[1:]:
        if x == p + 1:
            p = x; continue
        out.append("%d-%d" % (s, p) if s != p else str(s)); s = p = x
    out.append("%d-%d" % (s, p) if s != p else str(s))
    return ",".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--ocr", default="auto", choices=["auto", "force", "off"])
    ap.add_argument("--wait", action="store_true", help="only wait for a running prepare and print the digest")
    ap.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--t0", type=float, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True); os.makedirs(a.out, exist_ok=True)
    done = os.path.join(a.work, "pa08_prepare.done")
    if a.worker:
        try:
            worker(a)
        except Exception as e:
            import traceback
            open(os.path.join(a.work, "pa08_prepare.error"), "w").write(traceback.format_exc())
            open(done, "w").write("error %s\n" % e)
        return
    if not a.wait:
        for f in (done, os.path.join(a.work, "pa08_prepare.error"), os.path.join(a.work, "answers.template.json")):
            if os.path.exists(f):
                os.remove(f)
        t0 = time.time()
        open(os.path.join(a.work, "pa08_t0.txt"), "w").write(str(t0))
        log = open(os.path.join(a.work, "pa08_prepare.log"), "w")
        subprocess.Popen([sys.executable, "-B", os.path.abspath(__file__), "--worker", "--input", a.input, "--work", a.work, "--out", a.out,
                          "--ocr", a.ocr, "--t0", str(t0)], stdout=log, stderr=log, start_new_session=True)
    t_end = time.time() + 45
    while time.time() < t_end and not os.path.exists(done):
        time.sleep(0.5)
    if not os.path.exists(done):
        print("PREPARE STILL RUNNING (OCR or a long PDF). Run again: python3 %s --wait" % os.path.abspath(__file__))
        return
    msg = open(done).read()
    if msg.startswith("error"):
        print("PREPARE FAILED: " + msg.strip())
        ep = os.path.join(a.work, "pa08_prepare.error")
        if os.path.exists(ep):
            print(open(ep).read()[-1500:])
        print("Fall back: read the PDF with `pdftotext -layout FILE -` / PyMuPDF yourself and write result.json honestly (status partial).")
        return
    print(digest(a.work, a.out)[:4000])


if __name__ == "__main__":
    main()
