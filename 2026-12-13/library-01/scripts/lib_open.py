#!/usr/bin/env python3
"""Step 1 of libkit: inventory /input, extract text, join metadata, find duplicates/versions/aliases, check
indexes, list questions with candidate passages, write a contract-complete fallback result.json and a plan
template, and print a compact digest (full digest in /app/work/lib/digest_*.md).

Usage: python3 lib_open.py --mode organize|classify|search|qa|annotate [--input /input]
Repeat the foreground command when it reports a checkpoint. Completed extractions are reused.
"""
import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import libcore as C  # noqa: E402
import source_history as history

SKIP_NAMES = {"case.json", "task.md"}
QKEYS = re.compile(r"(?<![a-z])(questions?|quer(?:y|ies)|search(?:es)?|qa|asks?|lookups?)(?![a-z])|检索|问题|提问|查询", re.I)
OPKEYS = re.compile(r"(operation|recover|restore|index|rebuild|repair|workorder|order|step|action|rule|policy|"
                    r"constraint|filter|naming|layout|template|schema|retention|permission|access|alias|version|"
                    r"恢复|索引|操作|规则|命名|目录|权限|别名|版本)", re.I)


def load_case(inp):
    p = os.path.join(inp, "case.json")
    case, err = {}, None
    try:
        with open(p, "rb") as f:
            raw = f.read()
        txt, _ = C.decode_bytes(raw)
        case = json.loads(txt)
        if not isinstance(case, dict):
            case = {"_value": case}
    except FileNotFoundError:
        err = "case.json missing"
    except Exception as e:
        err = "case.json unreadable: %s" % e
    return case, err


def instruction_of(case):
    for k in ("task_instruction", "instruction", "task", "workorder", "task_description", "description", "prompt"):
        v = case.get(k)
        if isinstance(v, str) and v.strip():
            return v
        if isinstance(v, (dict, list)) and v:
            return json.dumps(v, ensure_ascii=False, indent=1)
    return ""


def contract_of(case):
    c = case.get("output_contract") or case.get("output_schema") or case.get("outputs") or {}
    if isinstance(c, list):
        c = {str(k) if not isinstance(k, dict) else (k.get("name") or k.get("field") or json.dumps(k)): (
            "" if not isinstance(k, dict) else k.get("description", "")) for k in c}
    if isinstance(c, str):
        c = {k: "" for k in re.findall(r"[A-Za-z_][A-Za-z0-9_]+", c)}
    if not isinstance(c, dict):
        c = {}
    return c


def collect_questions(case):
    qs = []

    def add(v, path):
        if isinstance(v, str) and v.strip():
            qs.append({"id": "Q%d" % (len(qs) + 1), "text": v.strip(), "source": path, "raw": v})
        elif isinstance(v, dict):
            t = None
            for k in ("question", "query", "text", "q", "prompt", "search", "ask", "content", "问题", "检索"):
                if isinstance(v.get(k), str):
                    t = v[k]
                    break
            if t:
                qid = str(v.get("id") or v.get("qid") or v.get("question_id") or "Q%d" % (len(qs) + 1))
                qs.append({"id": qid, "text": t.strip(), "source": path, "raw": v})

    def walk(o, path, depth):
        if depth > 4:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                p = path + "/" + str(k)
                if str(k) in ("output_contract", "output_schema", "outputs", "case_id"):
                    continue
                if QKEYS.search(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", str(k))) and isinstance(v, list):
                    for i, x in enumerate(v):
                        add(x, "%s/%d" % (p, i))
                elif QKEYS.search(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", str(k))) and isinstance(v, str) and len(v) < 600 and k not in (
                        "task_instruction", "instruction"):
                    add(v, p)
                else:
                    walk(v, p, depth + 1)
        elif isinstance(o, list):
            for i, x in enumerate(o):
                walk(x, "%s/%d" % (path, i), depth + 1)

    walk(case, "case.json#", 0)
    seen, out = set(), []
    for q in qs:
        key = q["text"][:200]
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
    return out


def embedded_documents(case):
    """Documents carried inside case.json (lists of dicts with title/text/content/abstract)."""
    docs = []

    def walk(o, path, depth):
        if depth > 4:
            return
        if isinstance(o, list) and o and all(isinstance(x, dict) for x in o):
            if any(any(k in x for k in ("text", "content", "full_text", "body", "abstract", "paragraphs", "pages"))
                   for x in o):
                for i, x in enumerate(o):
                    docs.append(("%s/%d" % (path, i), x))
                return
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, path + "/" + str(k), depth + 1)
        elif isinstance(o, list):
            for i, x in enumerate(o):
                walk(x, "%s/%d" % (path, i), depth + 1)

    walk(case, "case.json#", 0)
    return docs


def stem_of(name):
    b = os.path.splitext(os.path.basename(name).lower())[0]
    b = C.VERSION_MARK.sub(" ", " " + b + " ")
    b = re.sub(r"(19|20)\d\d[-_.]?\d{0,2}[-_.]?\d{0,2}", " ", b)
    t = [x for x in re.findall(r"[a-z]+|[\u4e00-\u9fff]+", b) if x not in ("v", "final", "old", "copy", "new")]
    return " ".join(t) if len(" ".join(t)) >= 6 else ""


def walk_input(inp):
    out = []
    for root, dirs, files in os.walk(inp, followlinks=False):
        dirs.sort()
        for d in list(dirs):
            full = os.path.join(root, d)
            if not os.access(full, os.R_OK | os.X_OK):
                out.append({"path": full, "dir_unreadable": True})
                dirs.remove(d)
        if not files and not dirs and os.path.abspath(root) != os.path.abspath(inp):
            out.append({"path": root, "empty_dir": True})
        for fn in sorted(files):
            out.append({"path": os.path.join(root, fn)})
    return out


def file_role(rel, kind, pages, rows):
    name = os.path.basename(rel).lower()
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", os.path.basename(rel))
    ext = os.path.splitext(name)[1]
    text = "\n".join(pages)[:4000] if pages else ""
    if rows and (ext in (".csv", ".tsv", ".json", ".jsonl", ".bib", ".ris", ".xlsx", ".nbib") or kind == "xlsx"):
        fields = set()
        for r in rows[:5]:
            fields |= {C.canon_field(k) for k in r.keys()}
        if fields & {"title", "doi", "file", "authors", "year", "id"}:
            if re.search(r"(index|manifest|inventory|catalog)", name):
                return "index"
            return "metadata"
        if re.search(r"(?<![a-z])(questions?|query|search(?:es)?)(?![a-z])|检索|问题", words, re.I):
            return "questions"
        return "document"  # research data table: a deliverable, not an admin file
    if kind in ("pdf", "docx", "pptx", "odf", "epub", "image"):
        return "document"
    if kind in ("zip", "gzip"):
        return "archive"
    if kind == "text":
        if re.search(r"(?<![a-z])(questions?|quer(?:y|ies)|search(?:es)?)(?![a-z])|检索|问题", words, re.I):
            return "questions"
        if re.search(r"(index|manifest|inventory|catalog|checksum|sha256|md5)", name):
            return "index"
        if re.search(r"(field|lab|experiment|sample|sampling|instrument|cruise|run|bench)[ _.-]?(log|book|notes?)|"
                     r"notebook|实验记录|野外记录|采样记录|观测记录|实验日志|野外日志", name):
            return "document"  # a research record is library content, not an administrative note
        if C.NOTE_HINT.search(name) and len(text) < 20000:
            return "admin_note"
        if ext in (".bib", ".ris"):
            return "metadata"
        return "document"
    return "other"


class ExtractionDeadline(BaseException):
    """Interrupt a single extractor, including third-party fallback stacks."""


def extract_one(path, digest, started):
    extension = os.path.splitext(path)[1].lower()
    cache_key = C.sha256_bytes((digest + "|" + extension).encode())
    cache_file = os.path.join(C.LIBW, "extracted", cache_key + ".json")
    cached = C.jload(cache_file)
    if cached is not None:
        return cached
    if time.monotonic() - started > 20:
        print("CHECKPOINT: complete extractions have been saved. Repeat the same open command.")
        raise SystemExit(0)

    def stop_extraction(_signum, _frame):
        raise ExtractionDeadline()

    old_handler = signal.signal(signal.SIGALRM, stop_extraction)
    signal.setitimer(signal.ITIMER_REAL, 22)
    try:
        extracted = C.extract(path)
    except ExtractionDeadline:
        with open(path, "rb") as stream:
            kind = C.sniff(path, stream.read(8192))
        extracted = ([], {"extractor": "partial", "error": "Text extraction reached its 22-second limit"}, kind)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)
    C.jdump(extracted, cache_file, indent=None)
    return extracted


def open_library(args):
    started = time.monotonic()
    t0 = time.time()
    inp = args.input
    os.makedirs(C.LIBW, exist_ok=True)
    os.makedirs(C.OUT, exist_ok=True)
    case, case_err = load_case(inp)
    case_id = str(case.get("case_id") or case.get("id") or os.path.basename(os.path.abspath(inp)))
    instruction = instruction_of(case)
    contract = contract_of(case)
    result_path = os.path.join(C.OUT, "result.json")
    previous = C.jload(result_path, {})
    if previous.get("case_id") != case_id or not previous:
        checkpoint = dict.fromkeys(contract)
        checkpoint.update(case_id=case_id, status="partial", uncertainty=["Source inventory is in progress."])
        C.jdump(checkpoint, result_path)
    questions = collect_questions(case)
    if not questions and instruction:
        found = re.findall(r"(?:\(\d+\)|（\d+）|\d+[.)、])\s*([^()（）?？\n]{6,300}[?？])", instruction)
        if not found:
            found = [x.strip() for x in re.findall(r"([^.。!！?？\n]{10,300}[?？])", instruction)]
        for i, qtext in enumerate(found):
            questions.append({"id": "Q%d" % (i + 1), "text": qtext.strip(), "source": "task_instruction"})
    files, problems = [], []
    if case_err:
        problems.append({"file": "case.json", "type": "input_error", "detail": case_err})

    previous_snapshot, history_file = history.load_prior(args, case, inp, C.LIBW)
    entries = walk_input(inp)
    if history_file:
        entries = [item for item in entries if os.path.realpath(item["path"]) != str(history_file)]
    # unpack archives into work (guarded), inventory members too
    unpack_root = os.path.join(C.LIBW, "unpacked")
    extra = []
    for e in entries:
        p = e["path"]
        if e.get("dir_unreadable") or e.get("empty_dir"):
            continue
        if os.path.islink(p) and os.path.commonpath([os.path.realpath(inp), os.path.realpath(p)]) != os.path.realpath(inp):
            continue
        if p.lower().endswith((".zip",)) and os.path.isfile(p):
            try:
                import zipfile
                with zipfile.ZipFile(p) as z:
                    names = z.namelist()
                    if "word/document.xml" in names or "xl/workbook.xml" in names or "ppt/presentation.xml" in names:
                        continue
                    dest = os.path.join(unpack_root, os.path.relpath(p, inp).replace("/", "__"))
                    for n in names:
                        if n.endswith("/"):
                            continue
                        target = os.path.normpath(os.path.join(dest, n))
                        if os.path.commonpath([os.path.abspath(target), os.path.abspath(dest)]) != os.path.abspath(dest):
                            problems.append({"file": os.path.relpath(p, inp), "type": "unsafe_archive_member",
                                             "detail": n})
                            continue
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with z.open(n) as src, open(target, "wb") as dst:
                            dst.write(src.read())
                        extra.append({"path": target, "from_archive": os.path.relpath(p, inp), "member": n})
            except Exception as ex:
                problems.append({"file": os.path.relpath(p, inp), "type": "corrupt_archive", "detail": str(ex)})
    entries += extra

    n = 0
    meta_rows = []
    chunks_all = []
    for e in entries:
        p = e["path"]
        rel = e.get("from_archive") and (e["from_archive"] + "!" + e["member"]) or os.path.relpath(p, inp)
        if e.get("empty_dir"):
            problems.append({"file": rel + "/", "type": "empty_directory", "detail": "contains no files"})
            continue
        if e.get("dir_unreadable"):
            problems.append({"file": rel, "type": "permission_denied", "detail": "directory not readable/listable"})
            files.append({"id": None, "rel": rel, "kind": "directory", "readable": False, "role": "unreadable_dir"})
            continue
        if os.path.basename(p) in SKIP_NAMES and os.path.dirname(os.path.abspath(p)) == os.path.abspath(inp):
            continue
        n += 1
        fid = "F%02d" % n
        rec = {"id": fid, "rel": rel, "name": os.path.basename(rel)}
        try:
            st = os.lstat(p)
            rec.update({"size": st.st_size, "mode": oct(st.st_mode & 0o777), "mtime": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ", time.gmtime(st.st_mtime)), "symlink": os.path.islink(p)})
        except Exception as ex:
            rec.update({"error": str(ex)})
        if os.path.islink(p):
            tgt = os.readlink(p)
            rec["symlink_target"] = tgt
            if not os.path.exists(p):
                rec.update({"readable": False, "kind": "broken_symlink", "role": "other"})
                problems.append({"file": rel, "type": "broken_link", "detail": "symlink to missing " + tgt})
                files.append(rec)
                continue
            source_root = unpack_root if e.get("from_archive") else inp
            if os.path.commonpath([os.path.realpath(source_root), os.path.realpath(p)]) != os.path.realpath(source_root):
                rec.update({"readable": False, "kind": "external_symlink", "role": "withheld"})
                problems.append({"file": rel, "type": "outside_input", "detail": "Link points outside the supplied library"})
                files.append(rec)
                continue
        readable = os.access(p, os.R_OK)
        try:
            with open(p, "rb") as f:
                f.read(1)
        except Exception as ex:
            readable = False
            rec["error"] = str(ex)
        rec["readable"] = readable
        if not readable:
            rec.update({"kind": "unknown", "role": "unreadable"})
            problems.append({"file": rel, "type": "permission_denied", "detail": rec.get("error", "not readable")})
            files.append(rec)
            continue
        rec["sha256"] = C.sha256_file(p)
        if rec.get("size", 1) == 0:
            problems.append({"file": rel, "type": "empty_file", "detail": "0 bytes"})
        pages, info, kind = extract_one(p, rec["sha256"], started)
        rec["kind"] = kind
        rec["extractor"] = info.get("extractor")
        rec["pages"] = len(pages)
        for k in ("encrypted", "no_text_layer_pages", "ocr_pages", "unreadable_pages", "page_labels", "encoding",
                  "error", "warnings"):
            if info.get(k):
                rec[k] = info[k] if k != "page_labels" else (info[k] if any(
                    str(i + 1) != l for i, l in enumerate(info[k])) else None)
        if rec.get("page_labels") is None:
            rec.pop("page_labels", None)
        if kind == "zip":
            info.pop("error", None)
            rec.pop("error", None)
            rec["archive_members"] = len([x for x in extra if x.get("from_archive") == rel])
        if info.get("error"):
            nottext = re.match(r"image without OCR text|no extractor for type binary", str(info["error"]))
            problems.append({"file": rel, "type": "encrypted" if info.get("encrypted") else "not_text" if nottext else
                             "unreadable_content", "detail": info["error"] + ("; not text, not read" if nottext else "")})
        if info.get("unreadable_pages"):
            problems.append({"file": rel, "type": "no_text_layer", "detail": "pages %s have no text layer and OCR "
                             "gave nothing" % info["unreadable_pages"]})
        if info.get("ocr_pages"):
            problems.append({"file": rel, "type": "ocr_used", "detail": "pages %s read by OCR; quotes may contain "
                             "OCR errors" % info["ocr_pages"]})
        rec["embedded_metadata"] = info.get("metadata") or {}
        rec["annotations"] = info.get("annotations") or []
        rows = C.parse_table_file(p, kind, pages, info)
        rec["role"] = file_role(rel, kind, pages, rows)
        rec["content_fields"] = C.content_fields(pages, kind) if rec["role"] == "document" else {}
        rec["markers"] = C.file_markers(rel)
        rec["text_chars"] = sum(len(x) for x in pages)
        rec["first_text"] = C.norm_text((pages[0] if pages else ""))[:200]
        if rec["role"] in ("metadata", "index", "questions", "data") and rows:
            for i, r in enumerate(rows):
                meta_rows.append({"src": fid, "src_rel": rel, "row": i + 1, "role": rec["role"], "data": r})
            rec["rows"] = len(rows)
        if rec["role"] == "questions" and not rows:
            for line in "\n".join(pages).splitlines():
                l = line.strip()
                l = re.sub(r"^(\d+[.)、]|[-*]|Q\d+[:：.]?)\s*", "", l)
                if len(l) > 8 and (l.endswith(("?", "？")) or re.match(r"(?i)^(find|which|what|where|when|who|how|"
                                                                        r"list|locate|search|查|找|哪|什么|是否)", l)):
                    questions.append({"id": "Q%d" % (len(questions) + 1), "text": l, "source": rel})
        rec["_pages"] = pages
        files.append(rec)

    # documents embedded in case.json
    for path, d in embedded_documents(case):
        n += 1
        fid = "F%02d" % n
        text = ""
        for k in ("full_text", "text", "content", "body", "abstract"):
            if isinstance(d.get(k), str):
                text += d[k] + "\n\n"
        if isinstance(d.get("paragraphs"), list):
            text += "\n\n".join(str(x if not isinstance(x, dict) else x.get("text", "")) for x in d["paragraphs"])
        pages = [str(x if not isinstance(x, dict) else x.get("text", "")) for x in d["pages"]] if isinstance(
            d.get("pages"), list) else [text]
        rec = {"id": fid, "rel": path, "name": str(d.get("file") or d.get("filename") or d.get("name") or path),
               "kind": "embedded_json", "readable": True, "sha256": C.sha256_bytes(json.dumps(
                   d, ensure_ascii=False, sort_keys=True).encode()), "size": len(text), "pages": len(pages),
               "role": "document", "embedded_metadata": {k: C.flatten_value(v) for k, v in d.items()
                                                         if k not in ("text", "content", "full_text", "body",
                                                                      "paragraphs", "pages")},
               "annotations": [], "markers": C.file_markers(str(d.get("file") or d.get("name") or "")),
               "content_fields": dict(C.content_fields(pages, "text"), **({"title": str(d["title"])} if d.get("title")
                                                                            else {})), "_pages": pages,
               "text_chars": len(text),
               "extractor": "case.json"}
        for k in ("annotations", "highlights", "comments", "notes"):
            if isinstance(d.get(k), list):
                for a in d[k]:
                    if isinstance(a, dict):
                        rec["annotations"].append({"type": a.get("type", k.rstrip("s")), "page": a.get("page", 1),
                                                   "anchored_text": a.get("text") or a.get("quote") or "",
                                                   "content": a.get("comment") or a.get("note") or a.get("content")
                                                   or "", "color": a.get("color", "")})
        files.append(rec)

    snapshot, changes, remap = history.assign(files, previous_snapshot, case_id, args.mode, case)
    for row in meta_rows:
        row["src"] = remap[row["src"]]
    docs = [f for f in files if f.get("role") == "document"]
    for f in files:
        if f.get("_pages") is not None and f.get("role") in ("document", "admin_note"):
            chunks_all.extend(C.chunk_pages(f["id"], f["_pages"]))

    # ---- metadata join: row -> file
    by_name = {}
    for f in files:
        if f.get("id"):
            by_name.setdefault(f["name"].lower(), []).append(f["id"])
            by_name.setdefault(os.path.splitext(f["name"].lower())[0], []).append(f["id"])
    by_path = {f["rel"]: f["id"] for f in files if f.get("id")}
    folded_paths = {}
    for path, fid in by_path.items():
        folded_paths.setdefault(path.casefold(), set()).add(fid)

    def index_reference(source, ref):
        # Work only with inventory keys. A legacy path is evidence, never a path to open.
        raw = ref.replace("\\", "/").strip()
        root_relative = raw.startswith("/input/")
        if root_relative:
            raw = raw[len("/input/"):]
        candidates = set()
        if not raw.startswith("/") and not re.match(r"^[A-Za-z]:", raw):
            paths = []
            if not root_relative:
                paths.append(os.path.normpath(os.path.join(os.path.dirname(source), raw)))
            if root_relative or not raw.startswith(("./", "../")):
                paths.append(os.path.normpath(raw))
            candidates = {by_path[path] for path in paths if path in by_path}
            if not candidates:
                for path in paths:
                    candidates.update(folded_paths.get(path.casefold(), ()))
            if not candidates and "/" not in raw and not root_relative:
                candidates.update(by_name.get(raw.lower(), ()))
        return {"src": source, "ref": ref,
                "status": "found" if len(candidates) == 1 else "ambiguous" if candidates else "missing",
                "matches": sorted(candidates)}

    by_doi = {}
    for f in docs:
        d = f["content_fields"].get("doi")
        if d:
            by_doi.setdefault(d, []).append(f["id"])
    fmap = {f["id"]: f for f in files if f.get("id")}
    joins, hash_checks, index_checks = [], [], []
    for mr in meta_rows:
        r = mr["data"]
        canon = {}
        hashes = {}
        for k, v in r.items():
            cf = C.canon_field(k)
            if cf and cf not in canon and v not in (None, ""):
                canon[cf] = C.flatten_value(v)
            kl = str(k).lower()
            if kl in ("sha256", "sha-256", "checksum", "hash", "md5", "sha1") and v:
                hashes[kl] = str(v).strip().lower()
        mr["canon"] = canon
        targets = set()
        refs = []
        if canon.get("file"):
            for part in re.split(r"[;|]", canon["file"]):
                part = part.strip()
                if not part:
                    continue
                check = index_reference(mr["src_rel"], part)
                refs.append(check)
                if check["status"] == "found":
                    targets.update(check["matches"])
        if not refs and canon.get("doi"):
            targets.update(by_doi.get(C.norm_doi(canon["doi"]), []))
        if not refs and not targets and canon.get("title"):
            nt = C.norm_title(canon["title"])
            for f in docs:
                cand = [C.norm_title(f["content_fields"].get("title", "")),
                        C.norm_title(f["embedded_metadata"].get("title", ""))]
                if nt and any(c and (c == nt or (len(nt) > 20 and (nt in c or c in nt))) for c in cand):
                    targets.add(f["id"])
        mr["targets"] = sorted(targets)
        for check in refs:
            index_checks.append(dict(check, row=mr["row"]))
        if hashes and targets:
            for t in targets:
                f = fmap[t]
                for alg, hv in hashes.items():
                    if alg in ("sha256", "sha-256", "checksum", "hash") and len(hv) == 64:
                        ok = hv == f.get("sha256")
                        hash_checks.append({"file": f["rel"], "expected": hv[:16], "actual": (f.get("sha256") or
                                                                                              "")[:16],
                                            "status": "match" if ok else "MISMATCH", "src": "%s row %d" % (
                                                mr["src_rel"], mr["row"])})
                        if not ok:
                            problems.append({"file": f["rel"], "type": "hash_mismatch", "detail": "recorded sha256 "
                                             "%s... in %s row %d differs from actual %s..." % (
                                                 hv[:12], mr["src_rel"], mr["row"], f.get("sha256", "")[:12])})
        joins.append({"src": "%s row %d" % (mr["src_rel"], mr["row"]), "role": mr["role"], "targets": mr["targets"],
                      "fields": canon})
    # index-like text files: referenced paths
    for f in files:
        if f.get("role") in ("index", "admin_note") and f.get("_pages") and not f.get("rows"):
            text = "\n".join(f["_pages"])
            EXT = r"\.(?:pdf|docx?|xlsx?|pptx?|txt|md|csv|json|png|jpe?g|tiff?|zip|bib|ris|html?)"
            QO, QC = "['\"\u2018\u201c\u300c]", "['\"\u2019\u201d\u300d]"
            refs = [m.group(1) for m in re.finditer(QO + r"([^'\"\n]{1,160}" + EXT + ")" + QC, text, re.I)]
            stripped = re.sub(QO + r"[^'\"\n]{1,160}" + QC, " ", text)
            refs += [m.group(1) for m in re.finditer(r"([\w\-./\u4e00-\u9fff()\[\]]+" + EXT + ")", stripped, re.I)]
            for ref0 in refs:
                index_checks.append(index_reference(f["rel"], ref0.strip()))
    # relocation candidates for missing references (name-token overlap or same title in metadata)
    def ntoks(x):
        return set(re.findall(r"[a-z]+|\d+|[\u4e00-\u9fff]+", os.path.splitext(os.path.basename(x).lower())[0]))
    for ic in index_checks:
        if ic["status"] == "missing":
            rt = ntoks(ic["ref"])
            cands = []
            for f in files:
                if f.get("id") and f.get("role") == "document":
                    j = C.jaccard(rt, ntoks(f["name"]))
                    if j >= 0.4:
                        cands.append((round(j, 2), f["id"], f["rel"]))
            ic["relocation_candidates"] = sorted(cands, reverse=True)[:3]
    # orphan check: documents never referenced by any index/metadata
    referenced = set()
    for ic in index_checks:
        if ic["status"] == "found":
            referenced.update(ic["matches"])
    for j in joins:
        referenced.update(j["targets"])

    # ---- duplicate / version grouping among documents
    sh = {f["id"]: C.shingles("\n".join(f["_pages"])) for f in docs}
    parent = {f["id"]: f["id"] for f in docs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    pair_notes = []
    for i, a in enumerate(docs):
        for b in docs[i + 1:]:
            reason = None
            if a.get("sha256") and a.get("sha256") == b.get("sha256"):
                reason = "identical_bytes"
            else:
                ja = C.jaccard(sh[a["id"]], sh[b["id"]])
                da, db = a["content_fields"].get("doi"), b["content_fields"].get("doi")
                ta, tb = C.norm_title(a["content_fields"].get("title", "")), C.norm_title(
                    b["content_fields"].get("title", ""))
                if ja >= 0.97:
                    reason = "identical_text(j=%.2f)" % ja
                elif ja >= 0.45:
                    reason = "near_duplicate_text(j=%.2f)" % ja
                elif stem_of(a["name"]) and stem_of(a["name"]) == stem_of(b["name"]) and ja >= 0.25:
                    reason = "same_name_stem_versions(j=%.2f)" % ja
                elif da and da == db:
                    reason = "same_doi(j=%.2f)" % ja
                elif ta and ta == tb and len(ta) > 15:
                    reason = "same_title(j=%.2f)" % ja
            if reason:
                union(a["id"], b["id"])
                pair_notes.append({"a": a["id"], "b": b["id"], "relation": reason})
    groups = {}
    for f in docs:
        groups.setdefault(find(f["id"]), []).append(f["id"])
    # diffs inside groups
    group_info = []
    for gi, (root, members) in enumerate(sorted(groups.items())):
        g = {"group": "G%02d" % (gi + 1), "files": members}
        if len(members) > 1:
            diffs = []
            for k in range(len(members) - 1):
                a, b = fmap[members[k]], fmap[members[k + 1]]
                if a.get("sha256") == b.get("sha256"):
                    diffs.append({"a": a["id"], "b": b["id"], "identical_bytes": True})
                else:
                    d = C.para_diff(a["_pages"], b["_pages"], limit=4)
                    diffs.append({"a": a["id"], "b": b["id"], **d})
            g["diffs"] = diffs
        group_info.append(g)

    # ---- questions: candidates
    bm = C.BM25(chunks_all)
    for q in questions:
        q["candidates"] = [{"chunk": c["id"], "score": s, "section": c.get("section", ""), "text": c["text"][:160],
                            "also_in": also} for s, c, also in C.dedupe_hits(bm.search(q["text"], k=10))[:4]]

    # ---- strip pages, save
    pages_store = {}
    for f in files:
        if f.get("id") and f.get("_pages") is not None:
            pages_store[f["id"]] = f.pop("_pages")
        f.pop("_pages", None)
    inv = {"kit": C.KIT_VERSION, "mode": args.mode, "created": C.now(), "input_root": os.path.abspath(inp),
           "case_id": case_id, "instruction": instruction, "contract": contract,
           "case_keys": sorted(case.keys()), "files": files, "problems": problems, "metadata_rows": joins,
           "hash_checks": hash_checks, "index_checks": index_checks, "groups": group_info, "pairs": pair_notes,
           "questions": questions, "unreferenced_documents": [f["id"] for f in docs if f["id"] not in referenced]
           if meta_rows else [], "elapsed_s": round(time.time() - t0, 1)}
    inv.update(source_snapshot=snapshot, source_changes=changes, has_prior=bool(previous_snapshot))
    C.jdump(inv, os.path.join(C.LIBW, "inventory.json"))
    C.jdump(pages_store, os.path.join(C.LIBW, "pages.json"), indent=None)
    C.jdump(chunks_all, os.path.join(C.LIBW, "chunks.json"), indent=None)
    C.jdump(case, os.path.join(C.LIBW, "case.copy.json"))
    write_template(inv, fmap, groups, args.mode)
    template_path = os.path.join(C.WORK, "plan.template.json")
    template = C.jload(template_path)
    template["source_revision"] = snapshot["revision"]
    C.jdump(template, template_path)
    digest(inv, fmap, case)
    committed = C.jload(os.path.join(C.OUT, "source_snapshot.json"), {})
    if committed.get("case_id") == case_id and committed.get("mode") == args.mode:
        print("Source scan ready. The previous handoff stays readable until the new plan is saved.")
        return
    # fallback result via lib_save (no plan yet)
    here = os.path.dirname(os.path.abspath(__file__))
    subprocess.run([sys.executable, os.path.join(here, "lib_save.py"), "--fallback", "--quiet"], check=True)


def best_meta(f, joins):
    """Initial metadata guess with provenance for one document file."""
    out, src = {}, {}
    cf, em = f.get("content_fields", {}), f.get("embedded_metadata", {})
    for j in joins:
        if f["id"] in j["targets"] and j["role"] in ("metadata", "index"):
            for k in ("title", "authors", "year", "doi", "venue", "doc_type", "project", "version", "keywords",
                      "access"):
                if j["fields"].get(k) and k not in out:
                    out[k], src[k] = j["fields"][k], j["src"]
    for k, v in em.items():
        cfk = C.canon_field(k)
        if cfk and cfk not in out and cfk not in ("file", "id") and str(v).strip() and f.get("kind") == "embedded_json":
            out[cfk], src[cfk] = str(v), "case.json embedded record %s" % f["rel"].split("#")[-1]
    if f.get("kind") == "embedded_json":
        for k in ("access", "permission", "visibility", "restriction", "license"):
            if em.get(k):
                out["access"], src["access"] = em[k], "case.json embedded record"
    if "doi" not in out and cf.get("doi"):
        out["doi"], src["doi"] = cf["doi"], "%s content p1-2 (regex)" % f["id"]
    if "title" not in out:
        if em.get("title"):
            out["title"], src["title"] = em["title"], "%s embedded metadata" % f["id"]
        elif cf.get("title"):
            out["title"], src["title"] = cf["title"], "%s content p1 first heading line" % f["id"]
    if "authors" not in out and (em.get("author") or em.get("creator")):
        out["authors"], src["authors"] = em.get("author") or em.get("creator"), "%s embedded metadata" % f["id"]
    if "authors" not in out and cf.get("authors_line"):
        out["authors"], src["authors"] = cf["authors_line"], "%s content 'Author' line" % f["id"]
    if "year" not in out and cf.get("date_line") and re.search(r"(19|20)\d\d", cf["date_line"]):
        out["year"] = re.search(r"(19|20)\d\d", cf["date_line"]).group(0)
        src["year"] = "%s content 'Date' line (%s)" % (f["id"], cf["date_line"])
    if "year" not in out and cf.get("year_candidates"):
        out["year"], src["year"] = "?" + "/".join(cf["year_candidates"][:4]), "%s content years seen (VERIFY)" % f[
            "id"]
    conf = []
    if "content" not in src.get("year", "") and cf.get("year_candidates") and out.get("year") and \
            re.sub(r"\D", "", str(out["year"]))[:4] not in cf["year_candidates"]:
        conf.append("year: %s says %s but %s text shows %s" % (src["year"], out["year"], f["id"],
                                                               "/".join(cf["year_candidates"][:4])))
    if cf.get("doi") and out.get("doi") and C.norm_doi(out["doi"]) != cf["doi"]:
        conf.append("doi: %s says %s but %s text shows %s" % (src["doi"], out["doi"], f["id"], cf["doi"]))
    for alt in (em.get("title"), cf.get("title")):
        a, b = C.norm_title(alt or ""), C.norm_title(out.get("title", ""))
        if a and b and a != b and a not in b and b not in a and "content" not in src.get("title", "") and \
                C.jaccard(set(a.split()), set(b.split())) < 0.6:
            conf.append("title: %s says %r but %s has %r" % (src.get("title"), out.get("title")[:80], f["id"],
                                                            alt[:80]))
            break
    if conf:
        out["_conflicts"] = conf
    return out, src


def file_year(f):
    cf = f.get("content_fields") or {}
    m = re.search(r"(19|20)\d\d", cf.get("date_line", "") or "")
    if m:
        return m.group(0)
    ys = cf.get("year_candidates") or []
    return ys[0] if len(ys) == 1 else ""


RESTRICT_RX = re.compile(r"(\b(restricted|confidential|private|internal[ _-]only|do[ _-]not[ _-]share|NDA|"
                         r"embargo(ed)?)\b|机密|保密|内部资料|受限|涉密)", re.I)


def restricted_hint(f):
    m = RESTRICT_RX.search(f.get("rel", ""))
    if m:
        return "path contains '%s'" % m.group(0)
    acc = str((f.get("embedded_metadata") or {}).get("access", ""))
    if RESTRICT_RX.search(acc):
        return "access=%s" % acc[:40]
    head = (f.get("content_fields") or {}).get("title", "") + " " + str(f.get("first_text", ""))
    m = RESTRICT_RX.search(head[:300])
    if m:
        return "text says '%s'" % m.group(0)
    return ""


def guess_label(f):
    mk = [m for m in f.get("markers") or [] if m not in ("copy", "(1)", "(2)", "bak", "backup")]
    return mk[0] if mk else ""


def guess_canonical(fs):
    def score(f):
        mk = " ".join(f.get("markers") or [])
        s = 0
        if re.search(r"published|final|accepted|camera|终稿|最终", mk):
            s += 3
        if re.search(r"preprint|draft|old|bak|backup|copy|\(\d\)|初稿|副本", mk):
            s -= 3
        v = re.findall(r"v(\d+)", mk)
        if v:
            s += int(v[-1]) * 0.5
        if (f.get("content_fields") or {}).get("doi"):
            s += 1
        return (s, f.get("mtime") or "", -len(f.get("rel", "")))
    return max(fs, key=score)["id"]


def write_template(inv, fmap, groups, mode):
    docs_t = []
    for gi, g in enumerate(inv["groups"]):
        members = g["files"]
        m0 = fmap[members[0]]
        meta, src = best_meta(m0, inv["metadata_rows"])
        conflicts = meta.pop("_conflicts", [])
        for mid in members[1:]:
            m2, s2 = best_meta(fmap[mid], inv["metadata_rows"])
            conflicts += m2.pop("_conflicts", [])
            for k, v in m2.items():
                if k not in meta:
                    meta[k], src[k] = v, s2[k]
        files_t = []
        canon = guess_canonical([fmap[m] for m in members])
        for mid in members:
            f = fmap[mid]
            if len(members) == 1:
                role, vl, basis = "canonical", "only", ""
            elif mid == canon:
                role, vl, basis = "canonical", guess_label(f), "AUTO-GUESS (verify): preferred as latest/published"
            elif f.get("sha256") == fmap[canon].get("sha256"):
                role, vl, basis = "duplicate", "duplicate_copy", "identical sha256 to %s" % canon
            else:
                role, vl, basis = "superseded", guess_label(f), "AUTO-GUESS (verify): older/preprint vs %s" % canon
            if restricted_hint(f):
                role, basis = "withheld", "AUTO-GUESS (verify): access-restricted marker (%s); not delivered" % \
                    restricted_hint(f)
            fe = {"file": mid, "path": f["rel"], "version_label": vl, "role": role,
                  "superseded_by": canon if role in ("superseded", "duplicate") else "", "basis": basis}
            fy = file_year(f)
            if len(members) > 1 and fy:
                fe["year"] = fy
            files_t.append(fe)
        d = {"doc_id": "D%02d" % (gi + 1), "files": files_t,
             "title": meta.get("title", ""), "authors": meta.get("authors", ""), "year": meta.get("year", ""),
             "doi": meta.get("doi", ""), "venue": meta.get("venue", ""), "doc_type": meta.get("doc_type", ""),
             "project": meta.get("project", ""), "access": meta.get("access", ""), "field_sources": src, "field_conflicts": conflicts,
             "missing_fields": [],
             "category": "", "tags": [], "classification_basis": "", "notes": ""}
        if mode == "annotate":
            d.pop("category")
        docs_t.append(d)
    tpl = {"summary": "TODO 2-4 sentences in the case language", "rules": {
        "layout": {"organize": "{project}/{year}/{doc_type}", "classify": "{category}/{doc_type}"}.get(
            mode, "{category}/{year}"), "naming": "{first_author}_{year}_{short_title}{version_suffix}{ext}",
        "rules_source": "default libkit template; replace with the case's own convention if it gives one"},
        "documents": docs_t,
        "support_files": [{"file": f["id"], "path": f["rel"], "role": f.get("role")} for f in inv["files"]
                          if f.get("id") and f.get("role") not in ("document",)],
        "decisions": [], "exceptions": []}
    if inv["index_checks"]:
        tpl["index_repairs"] = [{"src": i["src"], "ref": i["ref"], "action": "TODO repoint|restore|remove|keep",
                                 "target_file": (i.get("relocation_candidates") or [[0, ""]])[0][1],
                                 "basis": ""} for i in inv["index_checks"] if i["status"] == "missing"]
    if mode in ("search", "qa") or inv["questions"]:
        tpl["answers"] = [{"id": q["id"], "question": q["text"], "status": "TODO answered|partial|not_in_library|"
                           "conflict|filter_unsatisfiable", "answer": "", "filters": "", "claims": [
                               {"text": "", "evidence": [{"chunk": (q["candidates"][0]["chunk"] if q["candidates"]
                                                                   else ""), "quote": "TODO verbatim quote"}]}],
                           "uncertainty": ""} for q in inv["questions"]]
    if mode == "annotate":
        tpl["notes"] = [{"note_id": "N1", "kind": "question|method|finding|reusable_point|to_verify",
                         "text": "", "from_annotations": ["A01"], "evidence": [{"chunk": "", "quote": ""}],
                         "tags": [], "links": [{"to": "N2|D02|author|method", "relation": "", "basis": ""}]}]
        edits, k = [], 0
        for f in inv["files"]:
            for a in f.get("annotations") or []:
                k += 1
                edits.append({"annotation": "A%02d" % k, "file": f["id"], "page": a.get("page"),
                              "type": a.get("type"), "anchored": (a.get("anchored_text") or "")[:60],
                              "meaning": "", "tags": [], "anchor_fix": ""})
        tpl["annotation_edits"] = edits or [{"annotation": "none extracted", "meaning": "", "tags": []}]
    # compact layout: one document / answer per line so `cat` stays under the 8 KB tool-output cap
    lines = ["{"]
    keys = list(tpl.keys())
    for i, k in enumerate(keys):
        v = tpl[k]
        end = "," if i < len(keys) - 1 else ""
        if isinstance(v, list) and v:
            lines.append(' "%s": [' % k)
            for j, item in enumerate(v):
                lines.append("  " + json.dumps(item, ensure_ascii=False) + ("," if j < len(v) - 1 else ""))
            lines.append(" ]" + end)
        else:
            lines.append(' "%s": %s%s' % (k, json.dumps(v, ensure_ascii=False), end))
    lines.append("}")
    with open(os.path.join(C.WORK, "plan.template.json"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def digest(inv, fmap, case):
    L = []
    L.append("# OPEN %s | case %s | mode %s | %d files | %.1fs" % (inv["kit"], inv["case_id"], inv["mode"],
                                                                  len([f for f in inv["files"] if f.get("id")]),
                                                                  inv["elapsed_s"]))
    ins = inv["instruction"]
    L.append("## Instruction (%d chars%s)" % (len(ins), "; full text in /app/work/lib/case.copy.json"
                                              if len(ins) > 1800 else ""))
    L.append(ins[:1800])
    L.append("## Output contract keys: " + ", ".join("%s (%s)" % (k, str(v)[:60]) for k, v in inv["contract"].items()))
    def slim(o, depth=0):
        if depth > 6:
            return o
        if isinstance(o, dict):
            return {k: (("<%d chars: document text, see Files>" % len(str(v))) if k in (
                "text", "content", "full_text", "body", "abstract", "paragraphs", "pages") and len(str(v)) > 80
                else slim(v, depth + 1)) for k, v in o.items()}
        if isinstance(o, list):
            return [slim(x, depth + 1) for x in o]
        return o
    other = {k: slim(case[k]) for k in case if k not in ("case_id", "task_instruction", "instruction",
                                                          "output_contract")}
    if other:
        s = json.dumps(other, ensure_ascii=False)
        L.append("## Other case.json keys (%d chars, document texts elided): %s" % (len(s), s[:2500] + (
            " ...[cat /app/work/lib/case.copy.json]" if len(s) > 2500 else "")))
    L.append("## Files (id | path | kind/role | size | sha256[:10] | pages | notes)")
    for f in inv["files"]:
        if not f.get("id"):
            L.append("- (dir) %s UNREADABLE" % f["rel"])
            continue
        notes = []
        if not f.get("readable", True):
            notes.append("UNREADABLE")
        for k in ("encrypted", "error", "ocr_pages", "unreadable_pages"):
            if f.get(k):
                notes.append("%s=%s" % (k, str(f[k])[:60]))
        if f.get("markers"):
            notes.append("markers=" + ",".join(f["markers"]))
        cf = f.get("content_fields") or {}
        if cf.get("doi"):
            notes.append("doi=" + cf["doi"])
        if cf.get("title"):
            notes.append("title~" + cf["title"][:70])
        if f.get("annotations"):
            notes.append("annots=%d" % len(f["annotations"]))
        if f.get("kind") == "embedded_json":
            em = f.get("embedded_metadata") or {}
            notes.insert(0, "name=%s" % f.get("name"))
            for k in ("version", "access", "year"):
                if em.get(k):
                    notes.append("%s=%s" % (k, str(em[k])[:40]))
        if f.get("rows"):
            notes.append("rows=%d" % f["rows"])
        L.append("- %s | %s | %s/%s | %s | %s | %s | %s" % (f["id"], f["rel"], f.get("kind"), f.get("role"),
                                                           f.get("size"), (f.get("sha256") or "")[:10],
                                                           f.get("pages"), "; ".join(notes)))
    L.append("## Duplicate / version groups (content-based)")
    for g in inv["groups"]:
        if len(g["files"]) > 1:
            rel = [p["relation"] for p in inv["pairs"] if p["a"] in g["files"]]
            L.append("- %s: %s  relations=%s" % (g["group"], " ".join(g["files"]), "; ".join(rel)))
            for d in g.get("diffs", []):
                if d.get("identical_bytes"):
                    L.append("    %s vs %s: identical bytes" % (d["a"], d["b"]))
                else:
                    L.append("    %s vs %s: sim=%s +%d -%d ~%d" % (d["a"], d["b"], d["similarity"],
                                                                  d["paragraphs_added"], d["paragraphs_removed"],
                                                                  d["paragraphs_changed"]))
                    for c in d["changes"][:3]:
                        L.append("      %s: OLD «%s» NEW «%s»" % (c["op"], c["old"][:110], c["new"][:110]))
    singles = [g["files"][0] for g in inv["groups"] if len(g["files"]) == 1]
    L.append("- singletons: " + " ".join(singles))
    if inv["problems"]:
        L.append("## Problems found by the scan")
        for p in inv["problems"][:25]:
            L.append("- %s: %s %s" % (p["type"], p["file"], p["detail"][:120]))
    if inv["hash_checks"]:
        L.append("## Recorded-hash checks: " + "; ".join("%s %s" % (h["file"], h["status"]) for h in
                                                       inv["hash_checks"][:20]))
    miss = [i for i in inv["index_checks"] if i["status"] == "missing"]
    ambiguous = [i for i in inv["index_checks"] if i["status"] == "ambiguous"]
    if ambiguous:
        L.append("## Ambiguous references: " + "; ".join("%s -> %s (%s)" % (i["src"], i["ref"], ", ".join(i["matches"])) for i in ambiguous[:12]))
    if inv["index_checks"]:
        L.append("## Index/metadata path references: %d found, %d missing%s" % (
            len(inv["index_checks"]) - len(miss) - len(ambiguous), len(miss), (": " + "; ".join("%s -> %s%s" % (
                i["src"], i["ref"], (" (possible relocation: %s)" % ",".join(c[1] for c in i["relocation_candidates"]))
                if i.get("relocation_candidates") else " (no candidate in library)") for i in miss[:12])) if miss
                                                                  else ""))
    if inv.get("unreferenced_documents"):
        L.append("## Documents not referenced by any metadata/index row: " + " ".join(inv["unreferenced_documents"]))
    part1 = "\n".join(L)
    # part 2: support files verbatim (notes, aliases, metadata tables)
    L2 = ["# Support files (admin notes, metadata, aliases, indexes) - verbatim, truncated per file"]
    pages = C.jload(os.path.join(C.LIBW, "pages.json"), {})
    for f in inv["files"]:
        if f.get("id") and f.get("role") in ("admin_note", "metadata", "index", "questions", "data"):
            t = "\n".join(pages.get(f["id"], []))
            L2.append("## %s %s (%s, %d chars)" % (f["id"], f["rel"], f["role"], len(t)))
            L2.append(t[:2500] + ("\n...[truncated: python3 SKILL_DIR/scripts/lib_find.py page %s 1]" % f["id"]
                                  if len(t) > 2500 else ""))
    part2 = "\n".join(L2)
    L3 = ["# Questions / searches found (%d) with BM25 candidate chunks" % len(inv["questions"])]
    for q in inv["questions"]:
        L3.append("## %s: %s" % (q["id"], q["text"][:300]))
        for c in q["candidates"]:
            L3.append("   - %s (%.1f) [%s]%s %s" % (c["chunk"], c["score"], c["section"][:30], (" =" + ",".join(
                c["also_in"])) if c.get("also_in") else "", c["text"][:130]))
    L3.append("# Annotations found in files")
    k = 0
    for f in inv["files"]:
        for a in f.get("annotations") or []:
            k += 1
            L3.append("- A%02d %s p%s %s %s «%s» note=«%s»" % (k, f["id"], a.get("page"), a.get("type"),
                                                            a.get("color", ""), (a.get("anchored_text") or "")[:90],
                                                            (a.get("content") or "")[:90]))
    part3 = "\n".join(L3)
    parts = []
    for i, p in enumerate((part1, part2, part3)):
        # split anything bigger than 7000 chars into numbered pieces
        while p:
            cut = p[:7000]
            if len(p) > 7000:
                nl = cut.rfind("\n")
                cut = p[:nl if nl > 2000 else 7000]
            parts.append(cut)
            p = p[len(cut):]
    for old in os.listdir(C.LIBW):
        if old.startswith("digest_"):
            os.remove(os.path.join(C.LIBW, old))
    for i, p in enumerate(parts):
        with open(os.path.join(C.LIBW, "digest_%d.md" % (i + 1)), "w", encoding="utf-8") as f:
            f.write(p)
    with open(os.path.join(C.LIBW, "digest_count.txt"), "w") as f:
        f.write(str(len(parts)))


def print_digest():
    n = int(open(os.path.join(C.LIBW, "digest_count.txt")).read().strip() or 1)
    print(open(os.path.join(C.LIBW, "digest_1.md"), encoding="utf-8").read())
    rest = ["/app/work/lib/digest_%d.md" % i for i in range(2, n + 1)]
    print("\n---\nOPEN DONE. fallback result.json + /app/work/plan.template.json written.")
    if rest:
        print("Read the remaining digest parts next (one cat per part, each < 7 KB): " + " ".join(rest))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="organize", choices=["organize", "classify", "search", "qa", "annotate"])
    ap.add_argument("--input", default=C.INPUT)
    ap.add_argument("--previous", help="prior source_snapshot.json or standard manifest.csv")
    ap.add_argument("--sync", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    open_library(args)
    print_digest()


if __name__ == "__main__":
    main()
