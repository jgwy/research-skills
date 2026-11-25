#!/usr/bin/env python3
"""citekit - reference and citation management kit (stdlib only).

  python3 citekit.py init            read /input, parse manuscript + reference list + libraries, audit, automatic pre-build (status partial)
  python3 citekit.py show [PAGE]     citing sentences with ids, markers and the records they resolve to (<= 6500 chars/page)
  python3 citekit.py show PAGE --all every sentence (to find where a citation must be inserted)
  python3 citekit.py refs [PAGE] [--all]  one line per work (duplicates folded); --all = every input record
  python3 citekit.py issues [KIND]   audit findings (all, or one kind)
  python3 citekit.py find TEXT       search sentences and records
  python3 citekit.py verify          DOI/title check against Crossref (skipped when the case forbids the network)
  python3 citekit.py build [--quick] apply /app/work/decisions.json, renumber, format, write /app/output + result.json

Env overrides for testing: CK_INPUT, CK_OUTPUT, CK_WORK.
"""
import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ck_util as U  # noqa: E402

STATE = U.WORK / "state.json"


def load_state():
    st = U.read_json(STATE)
    if not st:
        U.die("no state: run `citekit.py init` first")
    return st


def cmd_init(args):
    U.ensure_dirs()
    import ck_input as I
    import ck_audit as A
    import ck_final as F
    import ck_verify as V
    import ck_cite as C
    col = I.collect()
    st = A.build_state(col)
    case = col["case"]
    title = ""
    src = case.get("source") if isinstance(case.get("source"), dict) else {}
    title = src.get("title") or ""
    for f in col["files"]:
        if f["role"] == "manuscript" and f["file"].endswith(".json"):
            m = U.read_json(U.INPUT / f["file"], {})
            if isinstance(m, dict) and m.get("title"):
                title = m["title"]
                break
    st["title"] = title if title and title != "Synthetic example" else ""
    st["network_forbidden"] = V.network_forbidden(col["instruction"])
    U.write_json(STATE, st)
    U.write_json(U.WORK / "audit.json", st["audit"])
    F.skeleton(st)
    print("citekit %s | case_id=%s | language=%s" % (U.VERSION, st["case_id"], st["lang"]))
    print("FALLBACK: a rules-only pre-build (status partial) is already in %s. Do not inspect it or /app/work/ck/*.json; "
          "next: show/refs/verify, then decisions.json by t+300s and build." % U.OUT)
    print("INSTRUCTION:\n" + U.truncate(col["instruction"], 2600))
    print("OUTPUT_CONTRACT keys:", list(st["contract"].keys()))
    print("FILES:")
    for f in col["files"]:
        print("  - %s (%d B): %s%s" % (f["file"], f["bytes"], f["role"], (" [%s, %s records]" % (f.get("format"), f.get("records"))) if f.get("records") is not None else (" [%s units, %s reference paragraphs]" % (f.get("units"), f.get("reference_paragraphs")) if f.get("units") else "")))
    if col["used_case_keys"]:
        print("  - manuscript text taken from case.json keys:", col["used_case_keys"])
    for p in col["problems"]:
        print("  ! " + p)
    print("TARGET STYLE detected: %s (%s)  [override in decisions.json: style gbt7714|apa7|vancouver|ieee; system numeric|author-year]" % (st["style_detected"] or "none", st["system_detected"] or "-"))
    print("NETWORK: %s" % ("forbidden by the case -> do not run verify online" if st["network_forbidden"] else "allowed -> run `citekit.py verify`"))
    if st["title"]:
        print("TITLE:", st["title"])
    A.print_audit(st)
    if not st["units"]:
        print("WARNING: no manuscript text found. Open the input files yourself (cat/pdftotext) and decide; build will still format the list.")
    if not st["records"]:
        print("WARNING: no reference records parsed. Check the files listed above.")
    print("Units: %s" % ", ".join("%s(%s)" % (u["id"], u["kind"][:4]) for u in st["units"][:12]) + (" ..." if len(st["units"]) > 12 else ""))
    U.clock("init done; next: `show 1` (citing sentences) and `refs 1`")


def _sent_lines(st, all_sent):
    import ck_cite as C
    recs = {r["rid"]: r for r in st["records"]}
    flagged = {i["where"] for i in st["audit"]["issues"]}
    lines = []
    for s in st["sentences"]:
        if not all_sent and not s["markers"] and s["sid"] not in flagged:
            continue
        refs = []
        for mk in s["markers"]:
            for rid in mk.get("rids", []):
                r = recs.get(rid)
                if r:
                    ov = U.overlap_score(s["text"], (r.get("title") or "") + " " + (r.get("abstract") or ""))
                    refs.append("%s=%s%s" % (rid, C.label(r, 55), " [LOW title overlap %.2f]" % ov if ov < 0.12 else ""))
                else:
                    refs.append(rid)
            if mk.get("placeholder"):
                refs.append("PLACEHOLDER")
        flag = " !" if s["sid"] in flagged else ""
        lines.append("%s%s [%s] %s%s" % (s["sid"], flag, U.truncate(s["section"], 25), U.truncate(s["text"], 420),
                                        ("\n    -> " + " | ".join(refs)) if refs else ""))
    return lines


def _page(lines, page, size=6500):
    pages, cur, n = [], [], 0
    for ln in lines:
        if n + len(ln) > size and cur:
            pages.append(cur)
            cur, n = [], 0
        cur.append(ln)
        n += len(ln) + 1
    if cur:
        pages.append(cur)
    if not pages:
        print("(nothing to show)")
        return
    page = max(1, min(page, len(pages)))
    print("\n".join(pages[page - 1]))
    print("(page %d/%d%s)" % (page, len(pages), "" if page < len(pages) else " END"))


def cmd_show(args):
    st = load_state()
    page = int(args[0]) if args and args[0].isdigit() else 1
    _page(_sent_lines(st, "--all" in args), page)
    U.clock()


def cmd_refs(args):
    import ck_cite as C
    import ck_style as S
    st = load_state()
    page = int(args[0]) if args and args[0].isdigit() else 1
    lines = []
    cited = set()
    where = {}
    for s in st["sentences"]:
        for mk in s["markers"] + s.get("mentions", []):
            for x in mk.get("rids", []):
                cited.add(x)
                where.setdefault(x, [])
                if s["sid"] not in where[x]:
                    where[x].append(s["sid"])
    seen = set()
    for r in st["records"]:
        mem = st["clusters"].get(r.get("cluster"), [])
        if "--all" not in args and len(mem) > 1:
            if r.get("cluster") in seen:
                continue
            seen.add(r.get("cluster"))
            r = {x["rid"]: x for x in st["records"]}[r["cluster"]]
        dup = (" | DUPLICATES MERGED: %s" % "+".join(mem)) if len(mem) > 1 else ""
        if not cited & set(mem or [r["rid"]]) and cited:
            dup += " | not cited"
        else:
            ws = list(dict.fromkeys(w for m in (mem or [r["rid"]]) for w in where.get(m, [])))
            if ws:
                dup += " | cited in: %s%s" % (",".join(ws[:4]), " +%d" % (len(ws) - 4) if len(ws) > 4 else "")
        miss = S.missing_fields(r)
        lines.append("%s%s %s | %s | %s %s:%s(%s):%s | doi:%s | src %s %s%s%s" % (
            r["rid"], "" if r.get("n") is None else "(#%s)" % r["n"], r.get("type"), C.label(r, 80), U.truncate(r.get("container", ""), 30),
            r.get("year", ""), r.get("volume", ""), r.get("issue", ""), r.get("pages", ""), r.get("doi", "") or "-",
            r.get("src", ""), r.get("loc", ""), dup, (" | missing: " + ", ".join(miss)) if miss else ""))
    _page(lines, page)
    U.clock()


def cmd_issues(args):
    st = load_state()
    for i in st["audit"]["issues"]:
        if not args or i["kind"] == args[0]:
            print("[%s] %s @ %s: %s" % (i["severity"], i["kind"], i["where"], i["detail"]))


def cmd_find(args):
    import ck_cite as C
    st = load_state()
    q = " ".join(args).lower()
    n = 0
    for s in st["sentences"]:
        if q in s["text"].lower():
            print("%s: %s" % (s["sid"], U.truncate(s["text"], 300)))
            n += 1
    for r in st["records"]:
        if q in (r.get("raw", "") + " " + r.get("title", "")).lower():
            print("%s: %s" % (r["rid"], C.label(r, 120)))
            n += 1
    print("(%d hits)" % n)


def cmd_verify(args):
    import ck_verify as V
    st = load_state()
    online = not st.get("network_forbidden") or "--force" in args
    if "--offline" in args:
        online = False
    ver = V.verify(st, online=online, budget_s=40)
    if not online:
        ver["network"] = "not used: the case forbids web access" if st.get("network_forbidden") else "not used (--offline)"
    U.write_json(U.WORK / "verify.json", ver)
    recs = {r["rid"]: r for r in st["records"]}
    import ck_cite as C
    cnt = {}
    for rid, v in ver["records"].items():
        key = v["online"].split(" ")[0]
        cnt[key] = cnt.get(key, 0) + 1
    print("VERIFY network=%s elapsed=%ss counts=%s" % (ver["network"], ver["elapsed_s"], cnt))
    shown = 0
    for rid, v in ver["records"].items():
        if v["online"].startswith(("verified", "not attempted", "not verified online")) and not v["mismatches"]:
            continue
        shown += 1
        if shown > 30:
            print(" ... more in /app/work/ck/verify.json")
            break
        print(" - %s %s: %s%s%s" % (rid, C.label(recs[rid], 45), v["online"][:90], (" | mismatches: " + "; ".join(v["mismatches"])) if v["mismatches"] else "",
                                     (" | fills: " + ", ".join("%s=%s" % (k, U.truncate(str(x), 40)) for k, x in v["suggest"].items() if k != "authors")) if v["suggest"] else ""))
    print("Crossref fills of EMPTY fields (doi/volume/issue/pages, full journal title for APA, full author list) are applied by build with provenance; contradictions are NOT auto-fixed: decide them in decisions.json field_fixes.")
    U.clock()


def cmd_build(args):
    import ck_final as F
    st = load_state()
    dec = {}
    if U.DECISIONS.exists():
        try:
            dec = json.loads(U.DECISIONS.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print("ERROR decisions.json is not valid JSON (%s). Fix it (no ASCII quotes inside strings) and build again." % e)
            dec = U.read_json(U.DECISIONS, {}) or {}
            if not dec:
                print("Building WITHOUT decisions so that result.json exists.")
    else:
        print("NOTE: /app/work/decisions.json not found - building with automatic decisions only.")
    for part in sorted(U.DECISIONS.parent.glob("decisions_*.json")):  # decisions may come in parts (one file per write)
        try:
            extra = json.loads(part.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print("ERROR %s is not valid JSON (%s): skipped; fix it and build again." % (part.name, e))
            continue
        if isinstance(extra, list):
            extra = {"claim_checks": extra}
        for k, v in (extra or {}).items():
            if isinstance(v, list):
                dec[k] = list(dec.get(k) or []) + v
            else:
                dec.setdefault(k, v)
        print("merged %s (%s)" % (part.name, ", ".join("%s %d" % (k, len(v)) if isinstance(v, list) else k for k, v in extra.items())))
    ver = U.read_json(U.WORK / "verify.json", None)
    sm, status, hc, log = F.build(st, dec, ver, quick="--quick" in args)
    print("BUILD status=%s style=%s/%s works=%d merged=%d uncited=%d edits=%d field_fixes=%d errors=%d" % (
        status, sm["style"], sm["system"], sm["works_in_list"], sm["merged_records"], sm["uncited"], sm["edits_applied"], sm["fields_fixed_or_filled"], sm["edit_errors"]))
    print("CONSISTENCY:", "PASS" if sm["consistency"]["pass"] else "FAIL", "|", "; ".join(sm["consistency"]["checks"]))
    for e in log:
        if e["action"].startswith("ERROR"):
            print("  EDIT ERROR:", e)
    print("weak-overlap citations without an agent verdict: %d | human-confirmation items: %d | preview: %s" % (
        sm["citations_weak_overlap_unreviewed"], len(hc), sm.get("preview", "skipped")))
    lp = sm.get("low_overlap_partial") or []
    if lp:
        print("CHECK CLAIM VERDICTS (%d): LOW title overlap judged 'partial', or a group verdict covering a LOW-overlap / non-supported record. "
              "Give each listed (sentence, record) its own claim_checks entry ('ref': one id). 'partial' = same subject, specific claim not confirmable; "
              "if the record studies a different subject, object, setting or method than the sentence states, the verdict is 'mismatch' "
              "(add replace_citation only if one record clearly fits); if its subject fits, 'supported'. Re-decide these and build once more:" % len(lp))
        for x in lp[:15]:
            print("  " + x)
    ef = sm.get("evidence_flags") or []
    if ef:
        print("EVIDENCE FLAGS (%d) - fix the draft (split the sentence, cite the work the material cites, use the material's number) or keep as open item:" % len(ef))
        for f in ef[:12]:
            print("  " + f)
    print("Outputs in %s; result.json written." % U.OUT)
    U.clock()


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    fn = {"init": cmd_init, "show": cmd_show, "refs": cmd_refs, "issues": cmd_issues, "find": cmd_find,
          "verify": cmd_verify, "build": cmd_build}.get(cmd)
    if not fn:
        U.die("unknown command %s\n%s" % (cmd, __doc__))
    fn(args)


if __name__ == "__main__":
    main()
