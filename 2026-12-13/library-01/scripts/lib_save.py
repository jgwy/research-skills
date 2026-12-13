#!/usr/bin/env python3
"""Step 3 of libkit: validate /app/work/plan.json against the inventory, verify every quote, materialize the
organized library (copies, never moves or overwrites; hash-verified), compute manifest / version chains / ops log and
mode-specific tables in /app/work/products, then let lean_out.py write the compact deliverables to /app/output
(result.json mapped onto the case contract, REPORT.md, manifest.csv, ops_log.csv, replay.py).

Usage: python3 lib_save.py [--plan /app/work/plan.json]   (normal)
       python3 lib_save.py --fallback            (no plan: template only, status partial)
Idempotent: rerunning with the same plan skips files already present with the same sha256.
"""
import argparse
import csv
import io
import json
import os
import re
import shutil
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import libcore as C  # noqa: E402
import source_history as history
import lean_out  # noqa: E402

# the organized tree (copies, never moves) and the archive package are delivered inside the output folder
TREE = C.OUT
LIB = os.path.join(TREE, "library")
# the full products are written to the run workspace; lean_out.py writes the compact deliverables
OUT = C.OUT
PRODUCTS = os.path.join(C.WORK, "products")


def is_todo(v):
    return isinstance(v, str) and v.strip().upper().startswith("TODO")


def clean(v):
    if is_todo(v):
        return ""
    if isinstance(v, list):
        return [clean(x) for x in v if not is_todo(x)]
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    return v


def year_of(v):
    m = re.search(r"(19|20)\d\d", str(v or ""))
    if not m or str(v).startswith("?"):
        return ""
    return m.group(0)


def authors_list(v):
    if isinstance(v, list):
        return [str(x) for x in v if str(x).strip()]
    if not v:
        return []
    parts = re.split(r";|\band\b|、|，", str(v))
    return [p.strip() for p in parts if p.strip()]


def fill(template, d, ext):
    def rep(m):
        k = m.group(1)
        if k == "ext":
            return ext
        if k == "version_suffix":
            return d.get(k, "")
        v = d.get(k, "")
        return C.safe_name(str(v), 60) if v else ""
    s = re.sub(r"\{(\w+)\}", rep, template)
    return s


class Log:
    def __init__(self):
        self.rows = []

    def add(self, op, src="", dst="", sha_src="", sha_dst="", status="ok", reason=""):
        self.rows.append({"op_id": "OP%03d" % (len(self.rows) + 1), "time": C.now(), "op": op, "src": src,
                          "dst": dst, "sha256_src": sha_src, "sha256_dst": sha_dst, "status": status,
                          "reason": reason})


def copy_verified(src, dst, sha, log, op, reason, label=None):
    """Copy src to dst without overwriting; verify sha256. Returns final dst (may get a suffix) and status."""
    real_src, src = src, (label or src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    final = dst
    if os.path.exists(dst):
        if C.sha256_file(dst) == sha:
            log.add(op, src, os.path.relpath(dst, TREE), sha, sha, "already_present", "idempotent rerun: same hash")
            return dst, "already_present"
        base, ext = os.path.splitext(dst)
        k = 2
        while os.path.exists("%s__conflict%d%s" % (base, k, ext)):
            k += 1
        final = "%s__conflict%d%s" % (base, k, ext)
        log.add("name_conflict", src, os.path.relpath(dst, TREE), sha, "", "renamed",
                "target name taken by different content; kept both, new copy -> %s" % os.path.basename(final))
    try:
        shutil.copy2(real_src, final)
    except Exception as e:
        log.add(op, src, os.path.relpath(final, TREE), sha, "", "FAILED", "copy error: %s" % e)
        return None, "failed"
    got = C.sha256_file(final)
    if got != sha:
        log.add(op, src, os.path.relpath(final, TREE), sha, got, "FAILED", "hash mismatch after copy; removed")
        os.remove(final)
        return None, "failed"
    log.add(op, src, os.path.relpath(final, TREE), sha, got, "ok", reason)
    return final, "ok"


def contract_status_values(contract):
    for k, v in contract.items():
        if "status" in str(k).lower() or "状态" in str(k):
            vals = re.findall(r"[A-Za-z_]+", str(v))
            if len(vals) >= 2:
                return k, vals
    return None, []


def map_status(st, allowed):
    if not allowed:
        return st
    if st in allowed:
        return st
    pref = {"completed": ["completed", "complete", "done", "success", "succeeded", "ok", "answered", "finished"],
            "partial": ["partial", "partially_completed", "incomplete", "needs_review", "review"],
            "input_error": ["input_error", "failed", "error", "blocked", "insufficient_evidence"]}
    for cand in pref.get(st, []):
        for a in allowed:
            if a.lower() == cand:
                return a
    return allowed[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=os.path.join(C.WORK, "plan.json"))
    ap.add_argument("--fallback", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    C.OUT = PRODUCTS
    inv = C.jload(os.path.join(C.LIBW, "inventory.json"))
    if inv is None:
        print("FAILED: no inventory; run lib_open.py first")
        sys.exit(1)
    chunks = C.jload(os.path.join(C.LIBW, "chunks.json"), [])
    pages = C.jload(os.path.join(C.LIBW, "pages.json"), {})
    mode = inv.get("mode", "organize")
    fmap = {f["id"]: f for f in inv["files"] if f.get("id")}
    msgs = []
    plan, plan_src = None, None
    if not a.fallback:
        if os.path.exists(a.plan):
            try:
                plan = json.load(open(a.plan, encoding="utf-8"))
                plan_src = a.plan
            except Exception as e:
                msgs.append("FAILED plan.json is not valid JSON: %s (fix it and rerun)" % e)
                print("\n".join(msgs))
                sys.exit(2)
    if plan is None:
        plan = C.jload(os.path.join(C.WORK, "plan.template.json"), {"documents": []})
        plan_src = "plan.template.json (no agent plan: automatic fallback)"
    fallback = plan_src.startswith("plan.template")
    snapshot = inv.get("source_snapshot")
    if snapshot and not fallback:
        declared = plan.get("source_revision")
        if (declared and declared != snapshot["revision"]) or (not declared and inv.get("has_prior")):
            raise SystemExit("The plan belongs to another inventory revision. Start from plan.template.json, review the current sources and rerun save.")
    plan = clean(plan)
    shutil.rmtree(C.OUT, ignore_errors=True)
    os.makedirs(C.OUT, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    log = Log()
    exceptions = []
    for p in inv["problems"]:
        exceptions.append({"file": p["file"], "type": p["type"], "detail": p["detail"],
                           "handling": ({"encrypted": "content extraction skipped", "empty_file": "flagged",
                                         "empty_directory": "recorded"} if mode in ("search", "qa", "annotate") else
                                        {}).get(p["type"]) or {"permission_denied": "skipped; not copied; listed for the owner to grant "
                                        "access and rerun", "encrypted": "content extraction skipped; file copied "
                                        "as-is if readable", "hash_mismatch": "actual sha256 recorded in "
                                        "manifest.csv; the recorded value in the metadata row is wrong or stale (or the file "
                                        "was replaced) and the row needs correction by the owner",
                                        "no_text_layer": "page(s) not searchable; listed as unreadable content",
                                        "ocr_used": "OCR text used; quotes may carry OCR errors",
                                        "broken_link": "not followed", "empty_file": "copied; flagged",
                                        "corrupt_archive": "not unpacked; flagged",
                                        "empty_directory": "not recreated in the delivered tree (empty-dir cleanup)"}.get(p["type"], "recorded"),
                           "source": "lib_open scan"})
    for e in plan.get("exceptions") or []:
        if isinstance(e, dict):
            e = dict(e)
            e.setdefault("source", "agent review")
            exceptions.append(e)

    # ---- documents: make sure every document file is assigned exactly once
    docs = [d for d in plan.get("documents") or [] if isinstance(d, dict)]
    assigned = {}
    for d in docs:
        fl = []
        for fe in d.get("files") or []:
            if isinstance(fe, str):
                fe = {"file": fe}
            fid = fe.get("file")
            if fid not in fmap:
                msgs.append("WARN %s lists unknown file %r (ignored)" % (d.get("doc_id"), fid))
                continue
            if fid in assigned:
                msgs.append("WARN %s also listed in %s (kept first)" % (fid, assigned[fid]))
                continue
            assigned[fid] = d.get("doc_id")
            fl.append(fe)
        d["files"] = fl
    tpl = C.jload(os.path.join(C.WORK, "plan.template.json"), {"documents": []})
    for td in tpl.get("documents", []):
        missing = [fe for fe in td["files"] if fe["file"] not in assigned]
        if missing:
            nd = clean(dict(td))
            nd["doc_id"] = "D%02d" % (len(docs) + 1) if any(x.get("doc_id") == td["doc_id"] for x in docs) else td[
                "doc_id"]
            nd["files"] = missing
            nd["notes"] = (nd.get("notes") or "") + " [auto-added by lib_save: not covered by plan]"
            for fe in missing:
                assigned[fe["file"]] = nd["doc_id"]
            docs.append(nd)
            if not fallback:
                msgs.append("WARN files %s were not in plan.documents; added with automatic metadata" %
                            ",".join(fe["file"] for fe in missing))

    rules = plan.get("rules") or {}
    layout = rules.get("layout") or "{category}/{year}"
    naming = rules.get("naming") or "{first_author}_{year}_{short_title}{version_suffix}{ext}"
    if "{ext}" not in naming:
        naming += "{ext}"

    # ---- verify evidence quotes everywhere
    ev_stats = {"verified": 0, "relocated": 0, "failed": 0}
    by_id = {c["id"]: c for c in chunks}

    withheld_ids = {fe.get("file") for d in plan.get("documents") or [] if isinstance(d, dict)
                    for fe in (d.get("files") or []) if isinstance(fe, dict)
                    and str(fe.get("role", "")).lower() in ("withheld", "restricted")}
    withheld_ids |= {f["id"] for f in inv["files"] if f.get("id") and (RESTRICTED_RE.search(f.get("rel", "")) or
                                                                     RESTRICTED_RE.search(str(f.get("first_text", ""))[:60]))}

    # never restate the content of an access-restricted file anywhere in the plan-derived deliverables
    held_phr = set()
    for c in chunks:
        if c.get("file_id") in withheld_ids:
            for seg in re.split(r"(?<=[.!?;。！？；])\s+|\n+", c.get("text") or ""):
                seg = seg.strip().rstrip(".。")
                if len(seg) >= 12:
                    held_phr.add(seg)
    for f in inv["files"]:
        if f.get("id") in withheld_ids:
            for seg in re.split(r"(?<=[.!?;。！？；])\s+|\n+", str(f.get("first_text") or "")):
                seg = seg.strip().rstrip(".。")
                if len(seg) >= 12:
                    held_phr.add(seg)
    held_phr = sorted(held_phr, key=len, reverse=True)

    def scrub(v):  # in place: other structures already hold references into the plan
        if isinstance(v, dict):
            for k in list(v):
                v[k] = scrub(v[k])
            return v
        if isinstance(v, list):
            for i in range(len(v)):
                v[i] = scrub(v[i])
            return v
        if isinstance(v, str) and held_phr:
            for p in held_phr:
                if p in v:
                    v = v.replace(p, "[restricted content not reproduced]")
        return v
    if held_phr:
        scrub(plan)
        scrub(exceptions)
        for d in plan.get("documents") or []:
            if isinstance(d, dict) and any(isinstance(fe, dict) and fe.get("file") in withheld_ids
                                           for fe in d.get("files") or []):
                d["title"] = "[access-restricted document: title withheld]" if not d.get("title") or \
                    "[restricted" in str(d.get("title")) else d["title"]

    def verify_ev(ev, owner):
        q = ev.get("quote") or ""
        pref = ev.get("chunk") or ev.get("file") or ""
        c, how = C.locate_quote(q, chunks, prefer=pref or None)
        if c is None:
            ev_stats["failed"] += 1
            ev["verified"] = False
            ev["check"] = how
            msgs.append("FAILED quote not found (%s): %s «%s»" % (owner, how, q[:80]))
            return ev
        if how in ("exact",) or (how in ("same_file",) and not pref.count("-p")):
            ev_stats["verified"] += 1
        else:
            ev_stats["relocated"] += 1
        ev["verified"] = True
        ev["check"] = how
        f = fmap.get(c["file_id"], {})
        ev.update({"chunk": c["id"], "file": c["file_id"], "path": f.get("rel") if not str(f.get("rel", "")).startswith(
            "case.json#") else "%s (%s)" % (f.get("rel"), f.get("name")), "page": c["page"],
                   "page_label": (f.get("page_labels") or [None] * 9999)[c["page"] - 1] if f.get("page_labels")
                   else str(c["page"]), "section": c["section"], "paragraph": c["para"],
                   "paragraph_first_sentence": re.split(r"(?<=[.!?。！？])\s", c["text"])[0][:200],
                   "sha256": f.get("sha256")})
        if c["file_id"] in withheld_ids:  # access-restricted: cite the file and hash, never its words
            ev["quote"] = "(access-restricted file: content not reproduced)"
            ev.pop("paragraph_first_sentence", None)
        return ev

    answers = []
    for ans in plan.get("answers") or []:
        if not isinstance(ans, dict):
            continue
        for cl in ans.get("claims") or []:
            if isinstance(cl, dict):
                cl["evidence"] = [verify_ev(e, ans.get("id", "?")) for e in (cl.get("evidence") or [])
                                  if isinstance(e, dict) and (e.get("quote") or "").strip()]
                if not cl["evidence"] and (cl.get("text") or "").strip() and ans.get("status") not in (
                        "not_in_library", "filter_unsatisfiable"):
                    msgs.append("WARN %s claim without evidence: «%s»" % (ans.get("id"), cl.get("text", "")[:60]))
        ans["claims"] = [cl for cl in ans.get("claims") or [] if isinstance(cl, dict) and (cl.get("text") or
                                                                                            cl.get("evidence"))]
        # numbers in the answer should appear in some verified quote
        quotes = " ".join(e.get("quote", "") for cl in ans["claims"] for e in cl.get("evidence", []))
        for num in set(re.findall(r"\d+(?:\.\d+)?", ans.get("answer", ""))):
            if len(num) >= 2 and num not in quotes and not re.match(r"^(19|20)\d\d$", num) and not \
                    re.search(r"\b[QDFNA]%s\b" % num, ans.get("answer", "")):
                msgs.append("WARN %s: number %s in the answer is not in any quote" % (ans.get("id"), num))
        answers.append(ans)
    notes = []
    for n in plan.get("notes") or []:
        if isinstance(n, dict) and (n.get("text") or "").strip():
            n["evidence"] = [verify_ev(e, n.get("note_id", "?")) for e in (n.get("evidence") or [])
                             if isinstance(e, dict) and (e.get("quote") or "").strip()]
            notes.append(n)

    # ---- materialize the library tree
    if os.path.isdir(LIB):
        nold = sum(len(fs) for _, _, fs in os.walk(LIB))
        shutil.rmtree(LIB, ignore_errors=True)
        log.add("rebuild", "", "library/", "", "", "ok", "removed the previous output tree (%d derived files) so "
                "the library is rebuilt deterministically from the plan; /input is never modified" % nold)
    for stale in ("archive", "rename_map.csv", "archive_info.json", "library_tree.txt"):
        sp = os.path.join(TREE if stale == "archive" else C.OUT, stale)
        if os.path.isdir(sp):
            shutil.rmtree(sp, ignore_errors=True)
        elif os.path.exists(sp):
            os.remove(sp)
    manifest = []
    chains = []
    renames = []
    for d in docs:
        title = d.get("title") or ""
        yr = year_of(d.get("year"))
        auth = authors_list(d.get("authors"))
        missing = [k for k in ("title", "authors", "year", "doi", "venue", "doc_type") if not (
            {"year": yr, "authors": auth}.get(k) if k in ("year", "authors") else d.get(k))]
        d["missing_fields"] = sorted(set((d.get("missing_fields") or []) + missing))
        base = {"category": d.get("category") or "uncategorized", "year": yr or "unknown-year",
                "doc_type": d.get("doc_type") or "unknown-type", "project": d.get("project") or "no-project",
                "first_author": C.first_author_family(auth) or "UnknownAuthor",
                "short_title": C.short_title(title) or C.safe_name(os.path.splitext(fmap[d["files"][0]["file"]][
                    "name"])[0], 40) if d["files"] else "untitled", "doc_id": d.get("doc_id")}
        chain = {"doc_id": d.get("doc_id"), "title": title, "members": []}
        for fe in d["files"]:
            f = fmap[fe["file"]]
            role = (fe.get("role") or "canonical").lower()
            vlabel = fe.get("version_label") or ""
            if vlabel == "only":
                vlabel = ""
            ext = os.path.splitext(f["name"])[1].lower() or ""
            vs = ""
            if role in ("superseded", "supplement") or (vlabel and role not in ("canonical",)):
                vs = "_" + C.safe_name(vlabel or role, 20)
            elif vlabel and len(d["files"]) > 1:
                vs = "_" + C.safe_name(vlabel, 20)
            dd = dict(base, version_suffix=vs)
            if year_of(fe.get("year")) and role != "canonical":
                dd["year"] = year_of(fe.get("year"))
            name = fill(naming, dd, ext)
            name = re.sub(r"_+", "_", name).strip("_") or f["name"]
            rel_dir = "/".join(C.safe_name(x, 60) for x in fill(layout, dd, "").split("/") if x.strip())
            entry = {"file_id": f["id"], "doc_id": d.get("doc_id"), "source_path": f["rel"], "size": f.get("size"),
                     "sha256": f.get("sha256", ""), "kind": f.get("kind"), "permissions": f.get("mode"),
                     "readable": f.get("readable", True), "role": role, "version_label": vlabel,
                     "superseded_by": fe.get("superseded_by", ""), "version_basis": fe.get("basis", ""),
                     "title": title, "authors": "; ".join(auth), "year": yr, "doi": d.get("doi", ""),
                     "venue": d.get("venue", ""), "doc_type": d.get("doc_type", ""), "project": d.get("project", ""),
                     "category": d.get("category", ""), "tags": "; ".join(d.get("tags") or []),
                     "missing_fields": "; ".join(d["missing_fields"]),
                     "field_sources": json.dumps(d.get("field_sources") or {}, ensure_ascii=False),
                     "library_path": "", "status": ""}
            if not f.get("readable", True) or not f.get("sha256"):
                entry["status"] = "skipped_unreadable"
                log.add("skip", f["rel"], "", "", "", "skipped", "file not readable (permission/broken link)")
            elif f["rel"].startswith("case.json#"):
                entry["status"] = "embedded_in_case_json"
                dst = os.path.join(LIB, rel_dir, os.path.splitext(name)[0] + ".json")
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "w", encoding="utf-8") as fh:
                    json.dump({"source": f["rel"], "pages": pages.get(f["id"], [])}, fh, ensure_ascii=False,
                              indent=1)
                entry["library_path"] = os.path.relpath(dst, TREE)
                log.add("export_embedded", f["rel"], entry["library_path"], f["sha256"], "", "ok",
                        "document embedded in case.json written as JSON")
            elif role in ("withheld", "restricted"):
                entry["status"] = "withheld_not_delivered"
                log.add("withhold", f["rel"], "", f.get("sha256", ""), "", "withheld",
                        "access-restricted (%s); not copied into the delivery; listed for the owner" % fe.get(
                            "basis", ""))
                exceptions.append({"file": f["rel"], "type": "access_restricted", "detail": fe.get("basis", ""),
                                   "handling": {"organize": "withheld from the organized copies and the archive; sha256 recorded",
                                                "classify": "withheld from the organized copies; sha256 recorded"}.get(
                                                    mode, "withheld (not copied); sha256 recorded"),
                                   "source": "plan"})
            elif role in ("duplicate", "alias", "duplicate_copy"):
                entry["status"] = "deduplicated_not_copied"
                log.add("dedup", f["rel"], "", f["sha256"], "", "ok", "duplicate of canonical in %s; recorded as "
                        "alias only (%s)" % (d.get("doc_id"), fe.get("basis", "content match")))
            else:
                sub = "_versions" if role == "superseded" else ""
                src = os.path.join(inv["input_root"], f["rel"]) if "!" not in f["rel"] else None
                if src is None:
                    arch, member = f["rel"].split("!", 1)
                    src = os.path.join(C.LIBW, "unpacked", arch.replace("/", "__"), member)
                dst = os.path.join(LIB, rel_dir, sub, name) if sub else os.path.join(LIB, rel_dir, name)
                final, st = copy_verified(src, dst, f["sha256"], log, "copy_%s" % role,
                                          "%s -> library (%s)" % (role, vlabel or "single version"), label=f["rel"])
                entry["status"] = {"ok": "copied_verified", "already_present": "already_present_verified",
                                   "failed": "copy_failed"}[st]
                entry["library_path"] = os.path.relpath(final, TREE) if final else ""
                if final and os.path.basename(final) != f["name"]:
                    renames.append({"source_path": f["rel"], "new_path": entry["library_path"],
                                    "sha256": f["sha256"], "rule": naming})
            manifest.append(entry)
            chain["members"].append({"file": f["id"], "path": f["rel"], "version_label": vlabel, "role": role,
                                     "superseded_by": fe.get("superseded_by", ""), "basis": fe.get("basis", ""),
                                     "sha256": f.get("sha256", ""), "mtime": f.get("mtime")})
        if len(chain["members"]) > 1:
            order = {"canonical": 0, "superseded": 1, "duplicate": 2, "duplicate_copy": 2, "alias": 2}
            chain["members"].sort(key=lambda m: order.get(m["role"], 3))
            ms = chain["members"]
            base_m = ms[0]
            chain["diffs"] = []
            for m in ms[1:]:
                if m["role"] in ("supplement",):
                    continue
                pa, pb = pages.get(m["file"], []), pages.get(base_m["file"], [])
                if m["sha256"] and m["sha256"] == base_m["sha256"]:
                    chain["diffs"].append({"from": m["file"], "to": base_m["file"], "identical_bytes": True})
                else:
                    chain["diffs"].append({"from": m["file"], "to": base_m["file"], **C.para_diff(pa, pb, 5)})
        chains.append(chain)
    # support files: copied to _admin for provenance (organize / classify) or listed (read-only modes)
    for sf in inv["files"]:
        if not sf.get("id") or sf["id"] in assigned or not sf.get("readable", True) or not sf.get("sha256"):
            continue
        held_why = ("access-restricted marking" if sf["id"] in withheld_ids else
                    "damaged / unparseable (%s)" % sf.get("kind") if str(sf.get("kind", "")).endswith("-corrupt")
                    or (sf.get("role") == "other" and sf.get("error")) else "")
        if held_why and mode not in ("search", "qa", "annotate"):
            manifest.append({"file_id": sf["id"], "doc_id": "", "source_path": sf["rel"], "size": sf.get("size"),
                             "sha256": sf["sha256"], "kind": sf.get("kind"), "permissions": sf.get("mode"),
                             "readable": True, "role": "support:" + str(sf.get("role")), "library_path": "",
                             "status": "withheld_not_delivered" if "restricted" in held_why else "quarantined_not_delivered"})
            log.add("withhold" if "restricted" in held_why else "quarantine", sf["rel"], "", sf["sha256"], "",
                    "withheld" if "restricted" in held_why else "quarantined",
                    "%s: not copied into the delivery or the archive; sha256 recorded" % held_why)
            continue
        row = {"file_id": sf["id"], "doc_id": "", "source_path": sf["rel"], "size": sf.get("size"),
               "sha256": sf["sha256"], "kind": sf.get("kind"), "permissions": sf.get("mode"), "readable": True,
               "role": "support:" + str(sf.get("role")), "library_path": "", "status": "catalogued_read_only"}
        if mode in ("search", "qa", "annotate") or sf["rel"].startswith("case.json#"):
            if sf["rel"].startswith("case.json#"):
                row["status"] = "embedded_in_case_json"
            manifest.append(row)
            continue
        if "!" in sf["rel"]:
            arch, member = sf["rel"].split("!", 1)
            src = os.path.join(C.LIBW, "unpacked", arch.replace("/", "__"), member)
        else:
            src = os.path.join(inv["input_root"], sf["rel"])
        final, st = copy_verified(src, os.path.join(LIB, "_admin", C.safe_name(sf["rel"].replace("/", "__").replace(
            "!", "__"), 120)), sf["sha256"], log, "copy_support", "support file (%s) kept for provenance" %
            sf.get("role"), label=sf["rel"])
        row.update({"library_path": os.path.relpath(final, TREE) if final else "",
                    "status": "copied_verified" if final else "copy_failed"})
        manifest.append(row)
    for sf in inv["files"]:
        if not sf.get("id"):
            manifest.append({"file_id": "", "source_path": sf["rel"], "role": "unreadable_dir",
                             "status": "skipped_unreadable"})
        elif sf["id"] not in assigned and (not sf.get("readable", True) or not sf.get("sha256")):
            manifest.append({"file_id": sf["id"], "doc_id": "", "source_path": sf["rel"], "size": sf.get("size"),
                             "permissions": sf.get("mode"), "readable": False, "role": str(sf.get("role")),
                             "status": "skipped_unreadable"})
            log.add("skip", sf["rel"], "", "", "", "skipped", "not readable (%s); not copied; owner must grant "
                    "access and rerun" % sf.get("error", "permission"))

    # ---- write core products
    os.makedirs(C.OUT, exist_ok=True)
    cols = ["file_id", "doc_id", "source_path", "library_path", "status", "role", "version_label", "superseded_by",
            "sha256", "size", "kind", "permissions", "readable", "title", "authors", "year", "doi", "venue",
            "doc_type", "project", "category", "tags", "missing_fields", "field_sources", "version_basis"]
    with open(os.path.join(C.OUT, "manifest.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for m in manifest:
            w.writerow(m)
    C.jdump({"kit": C.KIT_VERSION, "case_id": inv["case_id"], "rules": {"layout": layout, "naming": naming,
                                                                         "source": rules.get("rules_source", "")},
             "documents": [{k: v for k, v in d.items()} for d in docs], "files": manifest},
            os.path.join(C.OUT, "manifest.json"))
    C.jdump(chains, os.path.join(C.OUT, "version_chains.json"))
    with open(os.path.join(C.OUT, "ops_log.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["op_id", "time", "op", "src", "dst", "sha256_src", "sha256_dst", "status",
                                           "reason"])
        w.writeheader()
        for r in log.rows:
            w.writerow(r)
    if renames:
        with open(os.path.join(C.OUT, "rename_map.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["source_path", "new_path", "sha256", "rule"])
            w.writeheader()
            for r in renames:
                w.writerow(r)
    sums = []
    for root, _, fs in os.walk(LIB):
        for fn in sorted(fs):
            p = os.path.join(root, fn)
            sums.append("%s  %s" % (C.sha256_file(p), os.path.relpath(p, TREE)))
    with open(os.path.join(C.OUT, "SHA256SUMS.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(sorted(sums, key=lambda s: s[66:])) + "\n")
    if os.path.isdir(LIB):
        tl = ["# Organized library tree, delivered at %s (copy-only from %s; sources unmodified)." % (LIB, inv["input_root"]),
              "# Verify: cd %s && sha256sum -c SHA256SUMS.txt" % TREE, ""]
        for root, ds, fs in os.walk(LIB):
            ds.sort()
            rel = os.path.relpath(root, TREE)
            tl.append("  " * rel.count(os.sep) + os.path.basename(root) + "/")
            for fn in sorted(fs):
                fp = os.path.join(root, fn)
                tl.append("  " * (rel.count(os.sep) + 1) + "%s  (%d bytes)" % (fn, os.path.getsize(fp)))
        open(os.path.join(C.OUT, "library_tree.txt"), "w", encoding="utf-8").write("\n".join(tl) + "\n")
    created = [r["dst"] for r in log.rows if r["status"] in ("ok", "renamed") and r["dst"]]
    with open(os.path.join(C.OUT, "rollback.sh"), "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\n# Undo this run: the sources in /input were never modified (copy-only), so rollback\n"
                 "# removes the copies this run created, newest first. Review before running.\n"
                 "cd \"%s\" || exit 1\n" % TREE)
        for d in reversed(created):
            fh.write("rm -f -- '%s'\n" % d.replace("'", "'\\''"))
        fh.write("find library -type d -empty -delete 2>/dev/null\necho rollback done\n")
    here = os.path.dirname(os.path.abspath(__file__))
    # replay.sh uses the installed skill scripts
    with open(os.path.join(C.OUT, "replay.sh"), "w", encoding="utf-8") as fh:
        fh.write("#!/bin/bash\n# Re-run the whole pipeline from the recorded plan with the kit scripts (default: the installed skill, /skills/weekly-skill/scripts; override with LIBKIT_TOOLS).\n"
                 "# Usage: bash replay.sh [INPUT_DIR] [NEW_OUTPUT_DIR]; then the new output's SHA256SUMS.txt must match.\n"
                 "HERE=$(cd \"$(dirname \"$0\")\" && pwd)\nTOOLS=${LIBKIT_TOOLS:-/skills/weekly-skill/scripts}\nIN=${1:-%s}\nOUT=${2:-$HERE/replay_out}\n"
                 "export LIBKIT_WORK=${LIBKIT_WORK:-$OUT/_work} LIBKIT_OUT=$OUT\nmkdir -p \"$LIBKIT_WORK\" \"$OUT\"\n"
                 "python3 \"$TOOLS/lib_open.py\" --mode %s --input \"$IN\" --sync >/dev/null\n"
                 "cp \"$HERE/plan.used.json\" \"$LIBKIT_WORK/plan.json\"\npython3 \"$TOOLS/lib_save.py\"\n"
                 "cd \"$OUT\" && sha256sum -c SHA256SUMS.txt && diff <(cut -c1-64 \"$HERE/SHA256SUMS.txt\" | sort) "
                 "<(cut -c1-64 SHA256SUMS.txt | sort) && echo REPLAY_MATCHES\n" % (inv["input_root"], mode))
    C.jdump(plan, os.path.join(C.OUT, "plan.used.json"))

    # ---- mode products
    products = {}
    ann_all, links, selfcheck, ainfo, zpath = [], [], [], {}, ""
    qidx = {q["id"]: q for q in inv.get("questions", [])}
    if answers:
        for ans in answers:
            ans["evidence_verified"] = all(e.get("verified") for cl in ans.get("claims", []) for e in
                                           cl.get("evidence", [])) and any(cl.get("evidence") for cl in
                                                                           ans.get("claims", []))
            if ans.get("id") in qidx:
                ans.setdefault("question", qidx[ans["id"]]["text"])
                ans["question_source"] = qidx[ans["id"]].get("source")
        name = "search_results" if mode == "search" else "answers"
        C.jdump(answers, os.path.join(C.OUT, name + ".json"))
        L = ["# %s (%s)\n" % ("Search results" if mode == "search" else "Answers with evidence", inv["case_id"])]
        for ans in answers:
            L.append("## %s %s\n" % (ans.get("id"), ans.get("question", "")))
            absent = ans.get("status") in ("not_in_library", "filter_unsatisfiable", "insufficient_evidence")
            L.append("- status: %s%s" % (ans.get("status", ""), " (absence reported; see what was checked)" if absent
                                         else ("" if ans["evidence_verified"] else " (evidence NOT fully verified)")))
            if ans.get("checked"):
                L.append("- checked: %s" % ans["checked"])
            if ans.get("filters"):
                L.append("- filters: %s" % ans["filters"])
            L.append("- answer: %s" % ans.get("answer", ""))
            for cl in ans.get("claims", []):
                L.append("  - claim: %s" % cl.get("text", ""))
                for e in cl.get("evidence", []):
                    L.append("    - [%s] %s p.%s (label %s) section «%s» para %s: «%s» (%s)" % (
                        e.get("chunk"), e.get("path"), e.get("page"), e.get("page_label"), e.get("section", ""),
                        e.get("paragraph"), e.get("quote", ""), e.get("check")))
            if ans.get("uncertainty"):
                L.append("- uncertainty: %s" % ans["uncertainty"])
            L.append("")
        open(os.path.join(C.OUT, name + ".md"), "w", encoding="utf-8").write("\n".join(L))
        products[name] = name + ".json"
    if mode in ("search", "qa", "annotate"):
        idx = [{"chunk": c["id"], "file": c["file_id"], "path": fmap.get(c["file_id"], {}).get("rel"),
                "doc_id": assigned.get(c["file_id"], ""), "page": c["page"], "section": c["section"],
                "start": c["text"][:160]} for c in chunks]
        C.jdump(idx, os.path.join(C.OUT, "passage_index.json"), indent=None)
        products["passage_index"] = "passage_index.json"
    if mode == "annotate":
        ann_all, k, seen_ann = [], 0, {}
        edits = {e.get("annotation"): e for e in plan.get("annotation_edits") or [] if isinstance(e, dict)}
        for f in inv["files"]:
            for an in f.get("annotations") or []:
                k += 1
                aid = "A%02d" % k
                rec = {"annotation_id": aid, "file": f["id"], "path": f["rel"], "doc_id": assigned.get(f["id"], ""),
                       "file_sha256": f.get("sha256"), **an}
                at = an.get("anchored_text") or ""
                if at:
                    c, how = C.locate_quote(at[:300], [x for x in chunks if x["file_id"] == f["id"]] or chunks,
                                            prefer=f["id"])
                    rec["anchor_check"] = {"same_file": "text found in its file", "exact": "text found in its file"
                                           }.get(how, how)
                    if c:
                        rec.update({"chunk": c["id"], "anchor_page": c["page"], "section": c["section"]})
                        if an.get("page") and c["page"] != an.get("page"):
                            rec["anchor_check"] += " (page differs from annotation page: review)"
                elif an.get("near_text"):
                    c, how = C.locate_quote(an["near_text"][:200], [x for x in chunks if x["file_id"] == f["id"]]
                                            or chunks, prefer=f["id"])
                    rec["anchor_check"] = "sticky note attached to nearest paragraph (%s pt away)" % an.get(
                        "near_distance_pt")
                    if c:
                        rec.update({"chunk": c["id"], "anchor_page": c["page"], "section": c["section"]})
                else:
                    rec["anchor_check"] = "no anchored text (sticky note / comment only)"
                if aid in edits:
                    rec.update({k2: v for k2, v in edits[aid].items() if k2 != "annotation"})
                key = (rec["doc_id"] or f["id"], an.get("type"), C.squash(at)[:200], C.squash(an.get("content", ""))[:200],
                       an.get("page"))
                rec.pop("anchored", None)
                if key in seen_ann:
                    rec["duplicate_of"] = seen_ann[key]
                    rec["merge_note"] = "same annotation in a duplicate/other version file of the same document"
                else:
                    seen_ann[key] = aid
                ann_all.append(rec)
        C.jdump(ann_all, os.path.join(C.OUT, "annotations.json"))
        with open(os.path.join(C.OUT, "annotations.csv"), "w", newline="", encoding="utf-8") as fh:
            cols2 = ["annotation_id", "doc_id", "file", "path", "page", "type", "color", "anchored_text", "content",
                     "author", "created", "rect", "near_text", "chunk", "anchor_page", "section", "anchor_check", "duplicate_of",
                     "meaning", "tags"]
            w = csv.DictWriter(fh, fieldnames=cols2, extrasaction="ignore")
            w.writeheader()
            for r in ann_all:
                r2 = dict(r)
                if isinstance(r2.get("tags"), list):
                    r2["tags"] = "; ".join(r2["tags"])
                w.writerow(r2)
        C.jdump(notes, os.path.join(C.OUT, "notes.json"))
        L = ["# Structured notes (%s)\n" % inv["case_id"]]
        links = []
        for n in notes:
            L.append("## %s [%s] %s" % (n.get("note_id"), n.get("kind", ""), n.get("text", "")))
            L.append("- from annotations: %s; tags: %s" % (", ".join(n.get("from_annotations") or []),
                                                          ", ".join(n.get("tags") or [])))
            for e in n.get("evidence", []):
                L.append("- source: %s p.%s «%s» (%s)" % (e.get("path"), e.get("page"), e.get("quote"),
                                                          e.get("check")))
            for l in n.get("links") or []:
                if isinstance(l, dict):
                    links.append({"from": n.get("note_id"), **l})
                    L.append("- link -> %s (%s): %s" % (l.get("to"), l.get("relation"), l.get("basis")))
            L.append("")
        open(os.path.join(C.OUT, "notes.md"), "w", encoding="utf-8").write("\n".join(L))
        C.jdump(links, os.path.join(C.OUT, "links.json"))
        # retrieval entry points + self-check
        tagidx, docidx = {}, {}
        for n in notes:
            for t in n.get("tags") or []:
                tagidx.setdefault(str(t).lower(), []).append(n.get("note_id"))
            for e in n.get("evidence", []):
                docidx.setdefault(assigned.get(e.get("file"), e.get("file")), []).append(n.get("note_id"))
        selfcheck = []
        if notes:
            nchunks = [{"id": n.get("note_id"), "file_id": "notes", "page": 1, "para": i, "section": n.get("kind", ""),
                        "text": "%s %s" % (n.get("text", ""), " ".join(n.get("tags") or []))}
                       for i, n in enumerate(notes)]
            bm = C.BM25(nchunks)
            for q in inv.get("questions", []):
                selfcheck.append({"question": q["id"], "text": q["text"],
                                  "top_notes": [c["id"] for s, c in bm.search(q["text"], k=3)]})
        C.jdump({"by_tag": tagidx, "by_document": docidx, "retrieval_selfcheck": selfcheck},
                os.path.join(C.OUT, "notes_index.json"))
        products.update({"annotations": "annotations.json", "notes": "notes.md", "links": "links.json",
                         "notes_index": "notes_index.json"})
    if mode == "classify":
        tags = {}
        for d in docs:
            for t in d.get("tags") or []:
                tags.setdefault(str(t).strip().lower(), []).append(d.get("doc_id"))
        C.jdump({"tags": [{"tag": t, "documents": v, "count": len(v)} for t, v in sorted(tags.items())],
                 "synonyms_merged": plan.get("tag_synonyms") or {}, "categories": sorted(
                     {d.get("category") or "uncategorized" for d in docs})}, os.path.join(C.OUT, "tag_vocabulary.json"))
        with open(os.path.join(C.OUT, "classification.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["doc_id", "category", "tags", "doc_type", "basis", "files"])
            for d in docs:
                w.writerow([d.get("doc_id"), d.get("category"), "; ".join(d.get("tags") or []), d.get("doc_type"),
                            d.get("classification_basis", ""), " ".join(fe["file"] for fe in d["files"])])
        products.update({"classification": "classification.csv", "tag_vocabulary": "tag_vocabulary.json"})
    if mode == "classify":
        alltags = [str(t).strip().lower() for d in docs for t in (d.get("tags") or [])]
        single = [t for t in set(alltags) if alltags.count(t) == 1]
        if docs and len(set(alltags)) > 2.5 * len(docs):
            msgs.append("WARN tag vocabulary is large: %d distinct tags for %d works (%d used once); merge synonyms / "
                        "drop over-specific tags (tag_synonyms) and rerun" % (len(set(alltags)), len(docs), len(single)))
    # ---- metadata reconciliation: every metadata-table row vs the final record
    recon = []
    doc_of = {fe["file"]: d for d in docs for fe in d["files"]}
    for j in inv.get("metadata_rows", []):
        if j.get("role") not in ("metadata", "index"):
            continue
        tg = [t for t in j["targets"] if t in doc_of]
        row = {"row": j["src"], "targets": " ".join(j["targets"]) or "-", "doc_id": doc_of[tg[0]].get("doc_id")
               if tg else ""}
        if not tg:
            row.update({"field": "file", "table_value": j["fields"].get("file", j["fields"].get("title", "")),
                        "final_value": "", "status": "target_absent"})
            recon.append(row)
            continue
        d = doc_of[tg[0]]
        for k in ("title", "authors", "year", "doi", "venue", "doc_type", "project"):
            tv = str(j["fields"].get(k, "") or "").strip()
            fv = "; ".join(authors_list(d.get("authors"))) if k == "authors" else str(
                year_of(d.get("year")) if k == "year" else (d.get(k) or "")).strip()
            if not tv and not fv:
                st = "missing_in_both"
            elif not tv:
                st = "missing_in_table (filled from %s)" % (d.get("field_sources") or {}).get(k, "document")
            elif not fv:
                st = "table_only (not confirmed)"
            elif C.norm_title(tv) == C.norm_title(fv) or (k == "doi" and C.norm_doi(tv) == C.norm_doi(fv)):
                st = "match"
            else:
                st = "corrected (source: %s)" % (d.get("field_sources") or {}).get(k, "document")
            recon.append(dict(row, field=k, table_value=tv, final_value=fv, status=st))
    if recon:
        for fid in inv.get("unreferenced_documents", []):
            d = doc_of.get(fid)
            recon.append({"row": "(none)", "targets": fid, "doc_id": d.get("doc_id") if d else "", "field": "file",
                          "table_value": "", "final_value": fmap[fid]["rel"],
                          "status": "not_in_table (file present, no metadata/index row)"})
        with open(os.path.join(C.OUT, "metadata_reconciliation.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["row", "targets", "doc_id", "field", "table_value", "final_value",
                                               "status"])
            w.writeheader()
            for r in recon:
                w.writerow(r)
        products["metadata_reconciliation"] = "metadata_reconciliation.csv"
    # ---- index repair (recovery of broken references in old indexes / metadata tables)
    repairs = []
    overrides = {(r.get("src"), r.get("ref")): r for r in plan.get("index_repairs") or [] if isinstance(r, dict)}
    lib_of = {m["file_id"]: m.get("library_path") for m in manifest if m.get("file_id")}
    doc_of = {m["file_id"]: m.get("doc_id") for m in manifest if m.get("file_id") and m.get("doc_id")}
    canon_of = {}
    for m in manifest:
        if m.get("doc_id") and m.get("library_path") and str(m.get("role")) == "canonical":
            canon_of.setdefault(m["doc_id"], (m["file_id"], m["library_path"]))
    for ic in inv.get("index_checks", []):
        r = {"src": ic["src"], "ref": ic["ref"], "status_before": ic["status"]}
        ov = overrides.get((ic["src"], ic["ref"]))
        if ic["status"] == "found":
            fid = ic["matches"][0]
            r.update({"action": "repoint" if lib_of.get(fid) else "keep", "target_file": fid,
                      "new_path": lib_of.get(fid, ""), "basis": "unique source reference in the inventory"})
            cf = canon_of.get(doc_of.get(fid))
            if not lib_of.get(fid) and cf and fid not in withheld_ids:
                r.update({"action": "repoint", "target_file": cf[0], "new_path": cf[1],
                          "basis": "%s is a copy/alias of %s (same work %s), which is delivered once" % (
                              fid, cf[0], doc_of.get(fid))})
            elif not lib_of.get(fid):
                r["basis"] = "file present in /input but not delivered (%s)" % (
                    "access-restricted" if fid in withheld_ids else "see manifest status")
        elif ov and ov.get("action"):
            fid = ov.get("target_file") or ""
            r.update({"action": ov["action"], "target_file": fid, "new_path": lib_of.get(fid, ""),
                      "basis": ov.get("basis", "agent decision")})
        elif ic["status"] == "ambiguous":
            r.update({"action": "unresolved", "target_file": "", "new_path": "",
                      "basis": "multiple inventory paths match: " +
                               ", ".join(fmap[fid]["rel"] for fid in ic["matches"])})
        else:
            cands = ic.get("relocation_candidates") or []
            r.update({"action": "unresolved", "target_file": "", "new_path": "",
                      "basis": "target absent from /input%s; needs restore from the owner/backup" % (
                          "; name-similar candidates: " + ",".join(c[1] for c in cands) if cands else "")})
        repairs.append(r)
    if repairs:
        C.jdump(repairs, os.path.join(C.OUT, "index_repair.json"))
        products["index_repair"] = "index_repair.json"
        for r in repairs:
            if r["action"] in ("unresolved", "restore", "remove"):
                exceptions.append({"file": r["ref"], "type": "broken_reference", "detail": "reference in %s needs resolution (%s)" % (r["src"], r["status_before"]), "handling": "%s: %s" % (r["action"], r["basis"]),
                                   "source": "index check"})

    repaired_files = []
    if os.path.isdir(LIB) and repairs:
        delivered_sources = {m["source_path"]: m.get("role") for m in manifest if m.get("library_path")}
        repaired_files = write_index_crosswalk(repairs, inv["input_root"], C.OUT, delivered_sources)

    if mode == "organize":
        arch = os.path.join(TREE, "archive")
        os.makedirs(arch, exist_ok=True)
        zpath = os.path.join(arch, C.safe_name(inv["case_id"], 60) + "_archive.zip")
        info = plan.get("archive") or {}
        ainfo = {"case_id": inv["case_id"], "created": C.now(), "kit": C.KIT_VERSION,
                 "retention": info.get("retention") or "not specified in the case (owner must set)",
                 "access_scope": info.get("access_scope") or "not specified in the case (owner must set)",
                 "provenance": info.get("provenance") or "copied from %s; sources unmodified" % inv["input_root"],
                 "contents": "library/ + manifest.csv + version_chains.json + ops_log.csv + SHA256SUMS.txt",
                 "index_files": repaired_files}
        history_files = history.publish(PRODUCTS, inv, manifest, chunks, withheld_ids) if snapshot else []
        ainfo["source_history_files"] = history_files
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, fs in os.walk(LIB):
                for fn in sorted(fs):
                    p = os.path.join(root, fn)
                    z.write(p, os.path.relpath(p, TREE))
            for extra in ["manifest.csv", "version_chains.json", "ops_log.csv", "SHA256SUMS.txt"] + repaired_files + history_files:
                z.write(os.path.join(C.OUT, extra), extra)
            z.writestr("archive_info.json", json.dumps(ainfo, ensure_ascii=False, indent=1))
        # verify archive
        bad = []
        sums_map = {l[66:]: l[:64] for l in open(os.path.join(C.OUT, "SHA256SUMS.txt"), encoding="utf-8").read()
                    .splitlines() if len(l) > 66}
        with zipfile.ZipFile(zpath) as z:
            for n in z.namelist():
                if n in sums_map and C.sha256_bytes(z.read(n)) != sums_map[n]:
                    bad.append(n)
        ainfo["verification"] = "all %d library files in the zip match SHA256SUMS.txt" % len(sums_map) if not bad \
            else "MISMATCH: %s" % bad
        ainfo["archive_sha256"] = C.sha256_file(zpath)
        C.jdump(ainfo, os.path.join(arch, "archive_info.json"))
        ainfo["location"] = "archive package delivered at %s" % zpath
        C.jdump(ainfo, os.path.join(C.OUT, "archive_info.json"))
        log.add("archive", "library/", os.path.relpath(zpath, TREE), "", ainfo["archive_sha256"],
                "ok" if not bad else "FAILED", ainfo["verification"])
        products.update({"archive": os.path.relpath(zpath, TREE), "archive_info": "archive_info.json"})

    # ---- status
    todo_left = []
    for d in docs:
        for fe in d["files"]:
            if not fe.get("role"):
                todo_left.append("%s role" % fe["file"])
    n_doc_files = sum(len(d["files"]) for d in docs)
    n_ok = sum(1 for m in manifest if m.get("doc_id") and m["status"] in (
        "copied_verified", "already_present_verified", "deduplicated_not_copied", "embedded_in_case_json",
        "withheld_not_delivered"))
    n_skip = sum(1 for m in manifest if m["status"] in ("skipped_unreadable", "copy_failed"))
    unanswered = [x.get("id") for x in answers if x.get("status") in ("", None, "partial")]
    not_answered = [q for q in inv.get("questions", []) if q["id"] not in {x.get("id") for x in answers}]
    reasons = []
    if fallback:
        reasons.append("automatic fallback: the agent plan was not saved, metadata/classification are machine "
                       "guesses")
    if n_skip:
        reasons.append("%d file(s) skipped or failed (see exceptions)" % n_skip)
    if ev_stats["failed"]:
        reasons.append("%d quote(s) could not be verified" % ev_stats["failed"])
    if not_answered:
        reasons.append("%d question(s) not answered: %s" % (len(not_answered), ", ".join(q["id"] for q in not_answered)))
    if unanswered:
        reasons.append("partial answers: %s" % ", ".join(map(str, unanswered)))
    nobasis = [x.get("id") for x in answers if x.get("status") in ("not_in_library", "filter_unsatisfiable",
                                                                    "insufficient_evidence")]
    if nobasis:
        reasons.append("%d question(s) have no basis in the library (answered as such): %s" % (
            len(nobasis), ", ".join(map(str, nobasis))))
    open_items = [r["ref"] for r in repairs if r["status_before"] in ("missing", "ambiguous") and r["action"] not in (
        "repoint", "remove")]
    if open_items:
        reasons.append("%d reference(s) need source identification or restoration: %s" % (len(open_items),
                                                                                  ", ".join(open_items[:5])))
    core_reasons = list(reasons)
    gone = [r["ref"] for r in repairs if r["status_before"] == "missing" and r["action"] == "remove"]
    if gone:
        reasons.append("%d reference(s) to absent files, marked for removal: %s" % (len(gone), ", ".join(gone[:5])))
    for kinds, text in ((("encrypted", "corrupt_archive", "unreadable_content", "no_text_layer", "hash_mismatch",
                          "unsafe_archive_member", "broken_link", "empty_file", "input_error"),
                         "content that is unreadable, damaged, empty or different from its recorded hash"), (("not_text",), "content that is not text, not read"), (("ocr_used",), "page(s) read by OCR, lower confidence")):
        bad = sorted({p["file"] for p in inv["problems"] if p["type"] in kinds})
        if bad:
            reasons.append("%d file(s) with %s: %s" % (len(bad), text, ", ".join(bad[:5])))
    held = [m["source_path"] for m in manifest if m.get("status") == "withheld_not_delivered"]
    if held:
        reasons.append("%d access-restricted file(s) withheld: %s" % (len(held), ", ".join(held[:5])))
    quar = [m["source_path"] for m in manifest if m.get("status") == "quarantined_not_delivered"]
    if quar:
        reasons.append("%d damaged file(s) quarantined (not delivered, sha256 recorded): %s" % (len(quar), ", ".join(quar[:5])))
    seen_rev = sorted({"%s (%s)" % (e.get("type"), e.get("file")) for e in exceptions if e.get("source") == "agent review"
                       and re.search(r"unresolved|unreadable|encrypt|skip|absent|corrupt|fail|missing_file|file_missing",
                                     str(e.get("type")), re.I)})
    if seen_rev:
        reasons.append("recorded in review: " + "; ".join(seen_rev[:5]))
    readable_docs = [f for f in inv["files"] if f.get("role") == "document" and f.get("readable", True)]
    status = "input_error" if not readable_docs and not chunks else ("partial" if reasons else "completed")
    skey, allowed = contract_status_values(inv.get("contract") or {})
    status_out = map_status(status, allowed)

    summary = plan.get("summary") or "Library of %d files processed by %s (mode %s)." % (
        len(fmap), C.KIT_VERSION, mode)
    checks = {"files_inventoried": len(fmap), "document_files": n_doc_files, "documents": len(docs),
              "files_accounted": n_ok, "files_skipped_or_failed": n_skip,
              ("files_hashed" if mode in ("search", "qa", "annotate") else "copied_files_hash_verified"): len(sums), "quotes": ev_stats,
              "version_or_duplicate_groups": sum(1 for c in chains if len(c["members"]) > 1),
              "plan_source": os.path.basename(plan_src), "warnings": [m for m in msgs if
                                                                                  m.startswith("WARN")][:20]}
    C.jdump(exceptions, os.path.join(C.OUT, "exceptions.json"))
    # ---- compact deliverables (result.json, REPORT.md, manifest.csv, ops_log.csv, replay.py)
    tree_lines = []
    if os.path.isdir(LIB):
        for root, ds, fs in os.walk(LIB):
            ds.sort()
            rel = os.path.relpath(root, TREE)
            tree_lines.append("  " * rel.count(os.sep) + os.path.basename(root) + "/")
            tree_lines += ["  " * (rel.count(os.sep) + 1) + fn for fn in sorted(fs)]
    written = C.jload(os.path.join(C.LIBW, "lean_written.json"), [])
    for fn in written:  # a rerun replaces its own earlier files only
        try:
            os.remove(os.path.join(OUT, fn))
        except OSError:
            pass
    arts, absent = lean_out.build({
        "out": OUT, "products": PRODUCTS, "inv": inv, "mode": mode, "readonly": mode in ("search", "qa", "annotate"),
        "fmap": fmap, "docs": docs, "manifest": manifest, "chains": chains, "answers": answers, "notes": notes,
        "annotations": ann_all, "selfcheck": selfcheck, "exceptions": exceptions, "repairs": repairs, "recon": recon,
        "ops": log.rows, "archive": {k: ainfo[k] for k in ("retention", "access_scope", "provenance", "contents",
                                                           "verification", "archive_sha256", "location")
                                     if k in ainfo}, "archive_zip": zpath, "tag_synonyms": plan.get("tag_synonyms"),
        "checks": checks, "status": status_out, "reasons": reasons, "unanswered": not_answered, "summary": summary,
        "contract": inv.get("contract") or {}, "skey": skey, "naming": naming, "layout": layout,
        "rules_source": rules.get("rules_source", ""), "tree_root": TREE, "tree_lines": tree_lines,
        "n_hashed": len(sums), "authors_list": authors_list, "year_of": year_of})
    C.jdump(arts, os.path.join(C.LIBW, "lean_written.json"))
    for fn in absent:
        msgs.append("WARN the case's output_contract names %s; this kit does not produce it: write that one file "
                    "yourself into /app/output if the case requires it" % fn)
    if os.path.isdir(LIB) and os.path.exists(os.path.join(PRODUCTS, "SHA256SUMS.txt")):
        shutil.copy2(os.path.join(PRODUCTS, "SHA256SUMS.txt"), os.path.join(OUT, "SHA256SUMS.txt"))
    for relative in repaired_files:
        destination = os.path.join(OUT, relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copyfile(os.path.join(PRODUCTS, relative), destination)
    if repaired_files:
        C.jdump(arts + repaired_files, os.path.join(C.LIBW, "lean_written.json"))
    if snapshot:
        history.publish(OUT, inv, manifest, chunks, withheld_ids)
        if not fallback:
            history.write_json(os.path.join(C.LIBW,"committed-source-snapshot.json"), snapshot)
    sanitize_text_outputs(OUT)
    open(os.path.join(C.LIBW, "SAVE_DONE" if not fallback else "FALLBACK_SAVED"), "w").write(C.now())
    if not a.quiet:
        print("\n".join(msgs[:40]))
        print("SAVED status=%s docs=%d files_ok=%d skipped=%d quotes=%s exceptions=%d -> /app/output" % (
            status_out, len(docs), n_ok, n_skip, ev_stats, len(exceptions)))
        if reasons:
            print("reasons: " + "; ".join(reasons))
        if any(m.startswith("FAILED") for m in msgs):
            print("Fix the FAILED lines in /app/work/plan.json (copy quotes exactly from lib_find.py show) and rerun.")
        else:
            print("DONE")


_CTRL = None


RESTRICTED_RE = re.compile(r"confidential|restricted|embargo|not for distribution|do not distribute|机密|保密|"
                           r"限制访问|内部资料|不得外传", re.I)


def write_index_crosswalk(repairs, input_root, out_dir, delivered_sources):
    """Write recovery decisions and portable JSON indexes for the offline archive."""
    by_src = {}
    for row in repairs:
        by_src.setdefault(row["src"], {})[row["ref"]] = row
    recorded = {}
    sources = [src for src in by_src if src in delivered_sources and src.lower().endswith(".json")]
    counts = {}
    for src in sources:
        basename = os.path.basename(src).casefold()
        counts[basename] = counts.get(basename, 0) + 1
    for src in sources:
        refs = by_src[src]
        p = os.path.join(input_root, src)
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if delivered_sources[src] != "support:index" and re.search(r'"(?:title|author|authors|creator|DOI|doi)"\s*:', json.dumps(data)):
            continue  # a bibliographic export: its field corrections belong to the metadata reconciliation, not here

        name = os.path.splitext(os.path.basename(src))[0] + ".repaired.json"
        if counts[os.path.basename(src).casefold()] > 1:
            name = os.path.join("repaired_indexes", os.path.dirname(src), name)
        destination = os.path.join(out_dir, name)
        os.makedirs(os.path.dirname(destination), exist_ok=True)

        def fix(v):
            if isinstance(v, dict):
                out = {k: fix(x) for k, x in v.items()}
                for k, x in v.items():
                    r = refs.get(x) if isinstance(x, str) else None
                    if r is not None and not r.get("new_path"):
                        out["recovery"] = "%s: %s" % (r.get("action", "unresolved"), r.get("basis", ""))
                return out
            if isinstance(v, list):
                return [fix(x) for x in v]
            if isinstance(v, str) and v in refs and refs[v].get("new_path"):
                return os.path.relpath(refs[v]["new_path"], os.path.dirname(name) or ".")
            return v
        C.jdump(fix(data), destination)
        recorded[src] = name
    with open(os.path.join(out_dir, "index_crosswalk.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["index_source", "old_reference", "status_before", "action", "delivered_path", "file_id", "basis", "repaired_index"])
        for row in repairs:
            w.writerow([row["src"], row["ref"], row["status_before"], row["action"], row.get("new_path") or "",
                        row.get("target_file") or "", row.get("basis", ""), recorded.get(row["src"], "")])
    return ["index_crosswalk.csv", *recorded.values()]


def sanitize_text_outputs(out_dir):
    """Strip C0 control characters (except tab/newline/CR) and unpaired surrogates from text deliverables."""
    import os as _os
    import re as _re
    global _CTRL
    if _CTRL is None:
        _CTRL = _re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
    for root, _, fs in _os.walk(out_dir):
        if _os.path.relpath(root, out_dir).split(_os.sep)[0] == "library":
            continue  # delivered copies stay byte-identical
        for fn in fs:
            if not fn.lower().endswith((".json", ".md", ".csv", ".txt", ".sh", ".html")):
                continue
            p = _os.path.join(root, fn)
            try:
                raw = open(p, "rb").read()
                s = raw.decode("utf-8", "replace")
                s2 = _CTRL.sub("", s).encode("utf-8", "replace").decode("utf-8")
                if fn.lower().endswith(".json"):
                    s2 = _re.sub(r"(?<!\\)\\u00(?:0[0-8bBcCeEfF]|1[0-9a-fA-F]|7[fF])", "", s2)
                if s2.encode("utf-8") != raw:
                    open(p, "w", encoding="utf-8").write(s2)
            except Exception:
                pass


if __name__ == "__main__":
    main()
