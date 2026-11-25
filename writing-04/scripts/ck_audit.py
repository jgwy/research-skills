"""ck_audit: build the state (records, sentences, clusters) and the consistency audit printed by `init`."""
import re
from datetime import date

import ck_util as U
import ck_cite as C
import ck_style as S


def build_state(col):
    list_refs, libs = col["list_refs"], col["libraries"]
    seen_n = {}
    for i, r in enumerate(list_refs, 1):
        n = r.get("n")
        if n is None:
            n = i
            r["n"] = n
            r["n_inferred"] = True
        rid = "R%d" % n
        if rid in seen_n:
            seen_n[rid] += 1
            rid = "R%d_%d" % (n, seen_n[rid])
            r["duplicate_number"] = True
        else:
            seen_n[rid] = 1
        r["rid"] = rid
    for i, r in enumerate(libs, 1):
        r["rid"] = "L%d" % i
    recs = list_refs + libs
    recmap = {r["rid"]: r for r in recs}
    clusters, pairs = C.dedup(recs)
    for canon, mem in clusters.items():
        for m in mem:
            recmap[m]["cluster"] = canon
    sents = C.build_sentences(col["units"], list_refs, libs)
    nnum = sum(1 for s in sents for m in s["markers"] if m["form"] in ("bracket", "sup", "sup_bracket"))
    nay = sum(1 for s in sents for m in s["markers"] if m["form"] == "ay")
    if nnum > nay:
        # numeric document: 'Smith et al. (2011)' is an author mention next to a numeric marker, not a citation
        for s in sents:
            s["mentions"] = [m for m in s["markers"] if m["form"] == "ay_narrative"]
            s["markers"] = [m for m in s["markers"] if m["form"] != "ay_narrative"]
    style, system = S.detect_style(col["instruction"])
    st = {"version": U.VERSION, "case_id": col["case"].get("case_id", ""), "case_path": col["case_path"],
          "instruction": col["instruction"], "contract": col["case"].get("output_contract") or {},
          "files": col["files"], "problems": col["problems"], "units": col["units"], "records": recs,
          "sentences": sents, "clusters": clusters, "pairs": pairs, "style_detected": style, "system_detected": system,
          "lang": "zh" if U.is_zh(col["instruction"]) else "en"}
    st["audit"] = audit(st)
    return st


def cited_rids(sents):
    out = {}
    for s in sents:
        for mk in s["markers"]:
            for rid in mk.get("rids", []):
                out.setdefault(rid, []).append(s["sid"])
    return out


DOI_ELS = re.compile(r"^10\.1016/j\.[a-z0-9]+\.((?:19|20)\d\d)\.(\d\d)\.\d+$", re.I)
DOI_SPR = re.compile(r"^10\.\d{4,5}/s\d{5}-0(\d\d)-\d", re.I)
DOI_ACS = re.compile(r"^10\.1021/acs\.[a-z]+\.(\d)b\d{4,6}$", re.I)


def integrity_checks(records):
    """Offline reference-integrity checks (no network): DOI structure, DOI-embedded year vs record year, PLOS DOI on a
    non-PLOS container, and volume-year offsets inconsistent with other entries of the same journal.
    Yields (kind, rid, detail). Each is evidence for a human check, not proof of fabrication."""
    from collections import Counter, defaultdict
    for r in records:
        d = (r.get("doi") or "").strip()
        y = r.get("year", "")
        yi = int(y) if y.isdigit() else None
        if not d:
            continue
        m = DOI_ELS.match(d)
        if m:
            dy, mo = int(m.group(1)), int(m.group(2))
            if not 1 <= mo <= 12:
                yield ("doi_invalid_structure", r["rid"], "DOI %s: month field %02d impossible in this publisher's DOI pattern (j.<journal>.YYYY.MM.NNN): suspected fabricated or corrupted DOI" % (d, mo))
            elif yi and not (dy <= yi <= dy + 2):
                yield ("doi_year_conflict", r["rid"], "DOI %s encodes %d but the entry says %s: year or DOI wrong" % (d, dy, y))
        m = DOI_SPR.match(d)
        if m and yi and not (2000 + int(m.group(1)) <= yi <= 2000 + int(m.group(1)) + 2):
            yield ("doi_year_conflict", r["rid"], "DOI %s encodes 20%s but the entry says %s: year or DOI wrong" % (d, m.group(1), y))
        m = DOI_ACS.match(d)
        if m and yi and not (yi % 10 in ((int(m.group(1))) % 10, (int(m.group(1)) + 1) % 10)):
            yield ("doi_year_conflict", r["rid"], "DOI %s carries submission-year digit %s but the entry says %s: year or DOI wrong" % (d, m.group(1), y))
        cont = (r.get("container") or "").lower()
        if d.lower().startswith("10.1371/journal.") and cont and "plos" not in cont:
            yield ("doi_container_conflict", r["rid"], "PLOS DOI %s on a non-PLOS container %r: DOI belongs to another work?" % (d, r.get("container")))
    # same DOI on works with clearly different titles
    by_doi = defaultdict(list)
    for r in records:
        if r.get("doi"):
            by_doi[r["doi"].strip().lower()].append(r)
    for d, rs in by_doi.items():
        ts = {re.sub(r"[^a-z0-9]", "", (x.get("title") or "").lower())[:40] for x in rs if x.get("title")}
        if len(ts) > 1 and len(rs) > 1:
            ws = [set(re.findall(r"[a-z]{4,}", (x.get("title") or "").lower())) for x in rs]
            if all(len(ws[0] & w) / max(1, len(ws[0] | w)) < 0.6 for w in ws[1:]):
                yield ("doi_shared_by_different_titles", "+".join(x["rid"] for x in rs), "DOI %s is given for different titles: at least one is mis-cited" % d)
    # volume-year offset per journal (annual-volume journals): one outlier against >= 2 agreeing entries
    byj = defaultdict(list)
    for r in records:
        c = re.sub(r"[^a-z]", "", (r.get("container") or "").lower())
        if c and (r.get("volume") or "").isdigit() and (r.get("year") or "").isdigit():
            byj[c].append(r)
    for c, rs in byj.items():
        if len(rs) < 3:
            continue
        offs = Counter(int(x["volume"]) - int(x["year"]) for x in rs)
        top, n = offs.most_common(1)[0]
        if n < 2 or n < len(rs) - 1:
            continue
        for x in rs:
            o = int(x["volume"]) - int(x["year"])
            if o != top and abs(o - top) <= 3:
                yield ("year_volume_conflict", x["rid"], "%s vol %s (%s): other entries of this journal give vol = year %+d, i.e. vol %d for %s or year %d for vol %s" % (
                    x.get("container"), x["volume"], x["year"], top, int(x["year"]) + top, x["year"], int(x["volume"]) - top, x["volume"]))


def audit(st):
    recs = {r["rid"]: r for r in st["records"]}
    sents = st["sentences"]
    A = {"counts": {}, "issues": []}

    def issue(kind, where, detail, sev="fix"):
        A["issues"].append({"kind": kind, "where": where, "detail": detail, "severity": sev})
    list_refs = [r for r in st["records"] if r.get("origin") == "manuscript_list"]
    libs = [r for r in st["records"] if r.get("origin") != "manuscript_list"]
    cited = cited_rids(sents)
    forms = {}
    for s in sents:
        for mk in s["markers"]:
            forms[mk["form"]] = forms.get(mk["form"], 0) + 1
    A["counts"] = {"units": len(st["units"]), "sentences": len(sents),
                   "citing_sentences": sum(1 for s in sents if any(m.get("rids") or m.get("placeholder") for m in s["markers"])),
                   "markers": sum(len(s["markers"]) for s in sents), "marker_forms": forms,
                   "list_entries": len(list_refs), "library_records": len(libs),
                   "dup_clusters": sum(1 for v in st["clusters"].values() if len(v) > 1),
                   "candidate_pairs": sum(1 for p in st["pairs"] if p["decision"] == "candidate")}
    # numbering of the list
    ns = [r["n"] for r in list_refs if r.get("n") is not None]
    if ns:
        exp = list(range(1, max(ns) + 1))
        gaps = sorted(set(exp) - set(ns))
        dups = sorted({n for n in ns if ns.count(n) > 1})
        if gaps:
            issue("list_gap", "reference list", "numbers missing from the list: %s" % gaps[:20])
        if dups:
            issue("list_duplicate_number", "reference list", "numbers used twice: %s" % dups[:20])
    # dangling / missing
    for rid, where in cited.items():
        if rid.startswith("MISSING") or rid.startswith("AMBIGUOUS"):
            issue("dangling_citation" if rid.startswith("MISSING") else "ambiguous_citation", ", ".join(where[:4]),
                  "%s cited but %s" % (rid.split(":", 1)[-1].replace("MISSING#", "#").replace("MISSING@", "@"),
                                       "not in the reference list/library" if rid.startswith("MISSING") else "matches several records"))
    for s in sents:
        for mk in s["markers"] + s.get("mentions", []):
            ment = mk in s.get("mentions", [])
            for it in mk.get("ay", []):
                if it.get("fuzzy"):
                    issue("author_mention_mismatch" if ment else "citation_text_mismatch", s["sid"], re.sub(r"\s+", " ", it["fuzzy"]) + (
                        " (author mention in the text; fix with an edit_text edit if the record is right)" if ment else
                        " (build rewrites the citation from the record; confirm)"), "fix")
    for s in sents:
        nar = {r for m in s["markers"] if m["form"] == "ay_narrative" for r in m.get("rids", [])}
        par = {r for m in s["markers"] if m["form"] == "ay" for r in m.get("rids", [])}
        if nar & par:
            issue("redundant_citation", s["sid"], "same work cited both narratively and in parentheses (%s): drop one with remove_citation + \"form\": \"parenthetical\"" % ",".join(sorted(nar & par)), "style")
    # uncited list entries
    for r in list_refs:
        if r["rid"] not in cited:
            issue("uncited_entry", r["rid"], "list entry never cited in the text: %s" % C.label(r, 50))
    # order of first appearance (numeric)
    first = []
    for s in sents:
        for mk in s["markers"]:
            for n in mk.get("nums", []):
                if n not in first:
                    first.append(n)
    if first:
        bad = [(i + 1, n) for i, n in enumerate(first) if n != i + 1]
        if bad:
            issue("order_not_sequential", "text", "first-appearance order is not 1,2,3...: first deviations (position, number) %s" % bad[:6])
    # marker style consistency
    num_forms = {f: c for f, c in forms.items() if f in ("bracket", "sup", "sup_bracket")}
    if len(num_forms) > 1:
        issue("mixed_marker_style", "text", "numeric markers in several forms: %s" % num_forms)
    if any(f.startswith("ay") for f in forms) and num_forms:
        issue("mixed_citation_system", "text", "both numeric and author-year citations present: %s" % forms)
    seps = set()
    for s in sents:
        for mk in s["markers"]:
            if mk.get("nums"):
                inner = re.sub(r"[\[\]\^<sup>/]", "", mk["raw"])
                if re.search(r",\s", inner):
                    seps.add(", ")
                elif "," in inner:
                    seps.add(",")
                if re.search(r"\d\s*[-–—]\s*\d", inner):
                    seps.add("range")
                nums = mk["nums"]
                if len(nums) >= 3 and nums == list(range(nums[0], nums[0] + len(nums))) and not re.search(r"[-–—]", inner):
                    issue("range_not_compressed", s["sid"], "%s could be written as a range" % mk["raw"], "style")
                if nums != sorted(nums):
                    issue("marker_not_ascending", s["sid"], "%s lists numbers out of order" % mk["raw"], "style")
    if ", " in seps and "," in seps:
        issue("mixed_separators", "text", "both '1,2' and '1, 2' separators used", "style")
    # placement: markers in captions/tables, paragraph-end clusters, placeholders
    by_unit = {}
    for s in sents:
        by_unit.setdefault(s["unit"], []).append(s)
        for mk in s["markers"]:
            if mk.get("placeholder"):
                issue("citation_needed", s["sid"], "placeholder %s: choose a supporting record or mark unsupported" % mk["raw"])
        if s["kind"] in ("figure_caption", "table") and any(m.get("rids") for m in s["markers"]):
            issue("caption_citation", s["sid"], "citation inside a %s: numbered by its position in the text; check it" % s["kind"], "check")
    for uid, ss in by_unit.items():
        if len(ss) >= 3 and ss[-1]["markers"] and not any(x["markers"] for x in ss[:-1]):
            n = sum(len(m.get("rids", [])) for m in ss[-1]["markers"])
            if n >= 3:
                issue("paragraph_end_cluster", ss[-1]["sid"], "%d references stacked at the end of a %d-sentence paragraph: move each to the sentence it supports" % (n, len(ss)), "check")
    # claim-like sentences without citation (background sections only)
    claim_rx = re.compile(r"(studies|research|reports?|previous(ly)?|has been|have been|were found|is known|it is|widely|commonly|"
                          r"recent(ly)?|reported|shown|demonstrated|estimated|according to|研究表明|已有研究|报道|据估计|普遍|广泛|被认为|已被)", re.I)
    for s in sents:
        if s["markers"] or s["kind"] != "paragraph":
            continue
        sec = (s["section"] or "").lower()
        if re.search(r"method|material|result|实验|方法|结果|abstract|摘要|acknowledg|致谢|funding", sec):
            continue
        if claim_rx.search(s["text"]) and len(s["text"]) > 40:
            issue("uncited_claim", s["sid"], "claim-like sentence without citation: %s" % U.truncate(s["text"], 110), "check")
    # record-level checks
    for r in st["records"]:
        miss = S.missing_fields(r)
        hard = [m for m in miss if "recommended" not in m]
        if hard:
            issue("missing_fields", r["rid"], "%s (%s): missing %s" % (C.label(r, 40), r.get("type"), ", ".join(miss)), "check")
        y = r.get("year", "")
        if y and (not y.isdigit() or int(y) < 1800 or int(y) > date.today().year + 1):
            issue("bad_year", r["rid"], "year %r implausible" % y)
        p = r.get("pages", "")
        m = re.match(r"^(\d+)[–-](\d+)$", p or "")
        if m and int(m.group(2)) < int(m.group(1)) and len(m.group(2)) >= len(m.group(1)):
            issue("bad_pages", r["rid"], "page range %s decreases" % p)
        if r.get("doi") and not re.match(r"^10\.\d{4,9}/\S+$", r["doi"]):
            issue("bad_doi", r["rid"], "DOI %r malformed" % r["doi"])
        if r.get("et_al"):
            issue("truncated_authors", r["rid"], "author list truncated in the source (et al./等): full list needed for APA / to verify", "check")
        if r.get("duplicate_number"):
            issue("list_duplicate_number", r["rid"], "two list entries share number %s" % r.get("n"))
    for kind, rid, detail in integrity_checks(st["records"]):
        issue(kind, rid, detail)
    # cluster conflicts
    for canon, mem in st["clusters"].items():
        if len(mem) < 2:
            continue
        for f in ("year", "volume", "issue", "pages", "doi"):
            vals = {re.sub(r"\s*[–—-]\s*", "-", recs[m].get(f)).lower() for m in mem if recs[m].get(f)}
            if len(vals) > 1:
                issue("metadata_conflict", "+".join(mem), "%s differs between duplicates: %s" % (f, sorted(vals)), "check")
        lm = [m for m in mem if recs[m].get("origin") == "manuscript_list"]
        if len(lm) > 1:
            issue("duplicate_list_entries", "+".join(lm), "the reference list holds the same work %d times (merge, renumber)" % len(lm))
    for p in st["pairs"]:
        if p["decision"] == "candidate":
            issue("dedup_candidate", p["a"] + "~" + p["b"], p["rule"] + " | " + p["evidence"], "check")
    return A


def print_audit(st, limit=45):
    A = st["audit"]
    c = A["counts"]
    print("COUNTS units=%d sentences=%d citing_sentences=%d markers=%d forms=%s list_entries=%d library_records=%d dup_clusters=%d candidates=%d" % (
        c["units"], c["sentences"], c["citing_sentences"], c["markers"], c["marker_forms"], c["list_entries"],
        c["library_records"], c["dup_clusters"], c["candidate_pairs"]))
    kinds = {}
    for i in A["issues"]:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    print("ISSUES by kind:", kinds)
    order = {"fix": 0, "check": 1, "style": 2}
    shown = 0
    for i in sorted(A["issues"], key=lambda x: order.get(x["severity"], 3)):
        if shown >= limit:
            print("... %d more issues (all in /app/work/ck/audit.json; `citekit.py issues KIND`)" % (len(A["issues"]) - shown))
            break
        print(" - [%s] %s @ %s: %s" % (i["severity"], i["kind"], U.truncate(i["where"], 40), U.truncate(i["detail"], 170)))
        shown += 1
