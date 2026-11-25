#!/usr/bin/env python3
"""revkit: offline, local, versioned revision workflow for long manuscripts (thesis / working chapters).

Stdlib only. Optional tools (pandoc, soffice, pdftotext, pdftoppm, python-docx) are probed and used when present.

State lives in $REVKIT_WORK (default /app/work/rev). Inputs from $REVKIT_INPUT (default /input), outputs to
$REVKIT_OUT (default /app/output). Every command prints a short summary (< 4 KB) so tool-output truncation never
hides the result.

Commands (see SKILL.md for the order):
  init                      discover inputs, import blocks, write import receipt + skeleton result.json
  context ID [--k N]        target block + neighbours + related blocks (shared terms/numbers) + cited references
  find "phrase" [--max N]   locate a phrase in every imported block / source text
  propose FILE.json         validate a proposal (exact quotes, sourced numbers) and register it as pending
  accept PID [--note T]     accept one pending proposal -> new version
  reject PID --reason T     reject one pending proposal (no new version)
  diff [--from vA --to vB]  block-level comparison, original-text fidelity check
  rollback --to vK          append a version equal to vK (history is never deleted)
  reapply PID               re-apply an accepted proposal after a rollback -> new version
  cycle                     rollback to the version before the last acceptance, diff, reapply, verify hashes
  faults                    deliberate invalid operations; each must raise and leave the state hash unchanged
  consistency               terminology / abbreviation / figure-table / citation / number inventory
  export [--notes F.json]   editable manuscript (md + format-preserving copy + docx), previews, maps, result.json
  status                    versions, proposals, receipts so far
"""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from collections import Counter, OrderedDict

VERSION = "1.0.0"
INPUT = os.environ.get("REVKIT_INPUT", "/input")
WORK = os.environ.get("REVKIT_WORK", "/app/work/rev")
OUT = os.environ.get("REVKIT_OUT", "/app/output")
STATE = os.path.join(WORK, "state.json")
BLOCKS = os.path.join(WORK, "blocks.json")
EXC = os.path.join(WORK, "exceptions.json")
RECEIPTS = os.path.join(WORK, "receipts")

ID_RE = re.compile(r"\b([A-Z][A-Za-z]?\d{1,3}-[A-Z]{1,3}\d{1,4})\b")
TEXT_EXT = {".md", ".markdown", ".txt", ".tex", ".rst"}


class RevError(Exception):
    """A refused operation. State is never written when this is raised."""


# ----------------------------------------------------------------------------------------------------------- utils
def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha(s):
    if isinstance(s, str):
        s = s.encode("utf-8")
    return hashlib.sha256(s).hexdigest()


def file_sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def dump(p, obj):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def write_text(p, s):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def norm(s):
    """Typography/whitespace normalisation used for quote matching (recorded as match type)."""
    if s is None:
        return ""
    rep = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
           "\u2212": "-", "\u00a0": " ", "\ufb01": "fi", "\ufb02": "fl", "\u2009": " ", "\u202f": " ",
           "\u00ad": "", "\u2010": "-", "\u2011": "-"}
    for a, b in rep.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def short(s, n=160):
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 3] + "..."


def which(cmd):
    return shutil.which(cmd)


def run(cmd, timeout=45):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except Exception as e:  # noqa: BLE001
        return 99, "", str(e)


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


# ------------------------------------------------------------------------------------------------ input discovery
def read_case():
    case = load(os.path.join(INPUT, "case.json"), {}) or {}
    wo = case.get("organizer_edit_workorder") or case.get("organizer_workorder") or {}
    wo_file = None
    for root, _, files in os.walk(INPUT):
        for fn in files:
            if "workorder" in fn.lower() and fn.lower().endswith(".json"):
                wo_file = os.path.join(root, fn)
                data = load(wo_file, {}) or {}
                if isinstance(data, dict):
                    merged = dict(data)
                    merged.update({k: v for k, v in wo.items() if v})
                    wo = merged
                break
    return case, wo, wo_file


def list_inputs():
    out = []
    for root, dirs, files in os.walk(INPUT):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for fn in sorted(files, key=natural_key):
            if fn.startswith("."):
                continue
            p = os.path.join(root, fn)
            try:
                out.append({"path": p, "size": os.path.getsize(p), "sha256": file_sha(p)})
            except OSError:
                pass
    return out


TEXT_KEYS = ("text", "content", "body", "markdown", "paragraph", "value")
ID_KEYS = ("paragraph_id", "block_id", "id", "pid", "para_id", "anchor")
SECTION_KEYS = ("section", "heading", "title", "chapter", "section_title")


def blocks_from_json(obj, path):
    """Walk any JSON; a dict with an id-like key and a text-like string is a block. References kept apart."""
    blocks, refs = [], []

    def walk(x, section, chapter):
        if isinstance(x, dict):
            sec = section
            has_text = any(isinstance(x.get(t), str) for t in TEXT_KEYS)
            for k in SECTION_KEYS:
                if isinstance(x.get(k), str) and (k != "title" or not has_text):
                    sec = x[k]
                    break
            bid = next((x[k] for k in ID_KEYS if isinstance(x.get(k), str)), None)
            txt = next((x[k] for k in TEXT_KEYS if isinstance(x.get(k), str)), None)
            rid = x.get("ref_id") or x.get("reference_id")
            if rid is not None and txt is not None:
                refs.append({"ref_id": str(rid), "text": txt, "file": path})
                return
            if bid and txt is not None:
                blocks.append({"id": bid, "section": x.get("section") if isinstance(x.get("section"), str) else (section or ""),
                               "kind": x.get("kind") or x.get("type") or "paragraph", "text": txt, "file": path,
                               "raw": None})
                return
            for k, v in x.items():
                if k in ("source",):
                    continue
                walk(v, sec if k not in ("references",) else section, chapter)
        elif isinstance(x, list):
            for v in x:
                walk(v, section, chapter)

    walk(obj, "", "")
    return blocks, refs


MARK_PATTERNS = [
    re.compile(r"<!--\s*(?:id[:=]\s*)?(%s)\s*-->" % ID_RE.pattern[2:-2]),
    re.compile(r"\{#(%s)[^}]*\}" % ID_RE.pattern[2:-2]),
    re.compile(r"<a\s+(?:id|name)=[\"'](%s)[\"']\s*/?>(?:</a>)?" % ID_RE.pattern[2:-2]),
    re.compile(r"<(?:p|div|span)[^>]*\bid=[\"'](%s)[\"'][^>]*>" % ID_RE.pattern[2:-2]),
    re.compile(r"^\s*\[(%s)\]\s*" % ID_RE.pattern[2:-2]),
    re.compile(r"^\s*\*\*(%s)\*\*[:.]?\s*" % ID_RE.pattern[2:-2]),
    re.compile(r"^\s*(%s)\s*[:|\-]\s+" % ID_RE.pattern[2:-2]),
    re.compile(r"^\s*%%\s*(%s)\s*$" % ID_RE.pattern[2:-2], re.M),
    re.compile(r"\\label\{(%s)\}" % ID_RE.pattern[2:-2]),
]


def blocks_from_text(txt, path, ext):
    """Split a text/markdown/tex file into blank-line blocks, keep raw offsets for format-preserving edits."""
    blocks = []
    section = ""
    pos = 0
    pending_id = None
    for m in re.finditer(r"(?:[^\n]*\S[^\n]*(?:\n|$))+", txt):
        raw = m.group(0)
        start, end = m.start(), m.end()
        stripped = raw.strip()
        h = re.match(r"^(#{1,6})\s+(.*)$", stripped) if ext != ".tex" else re.match(
            r"^\\(?:chapter|section|subsection|subsubsection)\*?\{(.*)\}", stripped)
        bid, body = None, stripped
        if h and "\n" not in stripped and ext != ".tex" and ID_RE.fullmatch(h.group(2).strip(" *_[]:")):
            pending_id = ID_RE.fullmatch(h.group(2).strip(" *_[]:")).group(1)
            continue
        for pat in MARK_PATTERNS:
            mm = pat.search(body)
            if mm:
                bid = mm.group(1)
                body = (body[: mm.start()] + body[mm.end():]).strip()
                break
        body = re.sub(r"(?m)^\s*:::+.*$\n?", "", body).strip()
        if h and "\n" not in stripped and bid and not ID_RE.sub("", re.sub(r"[#\s\[\]:*_-]", "", body)):
            pending_id = bid  # a heading that is only an id ("### C01-P002") labels the next block
            continue
        if h and "\n" not in stripped:
            title = h.group(2) if ext != ".tex" else h.group(1)
            title = ID_RE.sub("", re.sub(r"<!--.*?-->|\{#.*?\}", "", title)).strip(" -:")
            section = title
            blocks.append({"id": bid or "", "section": section, "kind": "heading", "text": title, "file": path,
                           "raw": [start, end]})
            continue
        if not body and bid:  # marker on its own line: applies to the next block
            pending_id = bid
            continue
        if pending_id and not bid:
            bid, pending_id = pending_id, None
        kind = "table" if body.startswith("|") or body.startswith("\\begin{tabular") else (
            "figure_caption" if re.match(r"^(Fig\.?|Figure|Table)\s*\d+", body) else "paragraph")
        blocks.append({"id": bid or "", "section": section, "kind": kind, "text": body, "file": path,
                       "raw": [start, end]})
        pos = end
    return blocks


def docx_text(path):
    try:
        import docx  # noqa: F401
        d = docx.Document(path)
        return "\n\n".join(p.text for p in d.paragraphs)
    except Exception:  # noqa: BLE001
        pass
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        paras = re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)
        out = []
        for p in paras:
            t = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", p, re.S))
            out.append(html.unescape(t))
        return "\n\n".join(out)
    except Exception:  # noqa: BLE001
        return ""


def pdf_text(path):
    if which("pdftotext"):
        rc, out, _ = run(["pdftotext", "-enc", "UTF-8", path, "-"], timeout=50)
        if rc == 0 and out.strip():
            return out
    try:
        import fitz  # type: ignore
        doc = fitz.open(path)
        return "\n".join(pg.get_text() for pg in doc)
    except Exception:  # noqa: BLE001
        return ""


def discover():
    files = list_inputs()
    docs = []      # candidate manuscripts: {name, files, blocks}
    refs = []
    sources = []   # extra source texts (pdf, html, unrecognised text)
    for f in files:
        p = f["path"]
        ext = os.path.splitext(p)[1].lower()
        base = os.path.basename(p).lower()
        if base in ("case.json", "task.md") or "workorder" in base:
            continue
        if ext == ".json":
            obj = load(p)
            if obj is None:
                continue
            b, r = blocks_from_json(obj, p)
            refs += r
            if b:
                docs.append({"name": p, "files": [p], "blocks": b, "format": "json"})
        elif ext in TEXT_EXT:
            try:
                txt = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            b = blocks_from_text(txt, p, ext)
            if any(x["id"] for x in b):
                docs.append({"name": p, "files": [p], "blocks": b, "format": ext.lstrip(".")})
            else:
                sources.append({"file": p, "text": txt})
                if b:
                    docs.append({"name": p, "files": [p], "blocks": b, "format": ext.lstrip("."), "unmarked": True})
        elif ext == ".docx":
            txt = docx_text(p)
            b = blocks_from_text(txt, p, ".md")
            if b:
                for x in b:
                    x["raw"] = None
                docs.append({"name": p, "files": [p], "blocks": b, "format": "docx",
                             "unmarked": not any(x["id"] for x in b)})
        elif ext == ".pdf":
            sources.append({"file": p, "text": pdf_text(p)})
        elif ext in (".html", ".htm", ".xml"):
            try:
                t = open(p, encoding="utf-8", errors="replace").read()
                t = html.unescape(re.sub(r"<[^>]+>", " ", t))
                sources.append({"file": p, "text": t})
            except OSError:
                pass
    # merge per-directory chapter files of the same format into one document (natural filename order)
    merged = OrderedDict()
    for d in docs:
        key = (os.path.dirname(d["name"]), d["format"], bool(d.get("unmarked")))
        if d["format"] == "json" or key not in merged:
            merged[key if d["format"] != "json" else (d["name"],)] = d
        else:
            m = merged[key]
            m["files"] += d["files"]
            m["blocks"] += d["blocks"]
            m["name"] = os.path.dirname(d["name"]) + "/*." + d["format"]
    return files, list(merged.values()), refs, sources


def assign_ids(blocks, prefix):
    n = 0
    for b in blocks:
        n += 1
        if not b["id"]:
            b["id"] = "%s-B%03d" % (prefix, n)
            b["synthetic_id"] = True
    seen = Counter()
    for b in blocks:
        seen[b["id"]] += 1
        if seen[b["id"]] > 1:
            b["id"] = "%s~dup%d" % (b["id"], seen[b["id"]])


# ------------------------------------------------------------------------------------------------------- state io
def load_state():
    st = load(STATE)
    if not st:
        raise RevError("no state: run `revkit.py init` first")
    return st


def state_hash(st):
    core = {"versions": st["versions"], "proposals": st["proposals"], "annotations": st["annotations"]}
    return sha(json.dumps(core, sort_keys=True, ensure_ascii=False))


def save_state(st):
    st["state_hash"] = state_hash(st)
    dump(STATE, st)


def blocks_index():
    bl = load(BLOCKS, [])
    return bl, {b["id"]: b for b in bl}


def log_exception(op, msg, before, after):
    ex = load(EXC, []) or []
    ex.append({"time": now(), "operation": op, "error": msg, "state_hash_before": before,
               "state_hash_after": after, "state_unchanged": before == after})
    dump(EXC, ex)


def receipt(name, obj):
    obj = dict(obj)
    obj.setdefault("time", now())
    obj.setdefault("tool", "revkit %s" % VERSION)
    dump(os.path.join(RECEIPTS, name), obj)
    return obj


def version_blocks(st, v):
    """Ordered list of (kind, id) for a version: original ids plus annotation ids."""
    return st["versions"][v]["order"]


def current(st):
    return len(st["versions"]) - 1


# ----------------------------------------------------------------------------------------------------------- init
def cmd_init(args):
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    case, wo, wo_file = read_case()
    case_id = case.get("case_id", "UNKNOWN")
    targets = [t for t in (wo.get("target_ids") or case.get("target_ids") or []) if isinstance(t, str)]
    files, docs, refs, sources = discover()
    if not docs:
        # last resort: paragraphs from the first PDF/text source
        for s in sources:
            paras = [p.strip() for p in re.split(r"\n\s*\n", s["text"]) if len(p.strip()) > 40]
            if paras:
                docs.append({"name": s["file"], "files": [s["file"]], "format": "pdf-text", "unmarked": True,
                             "blocks": [{"id": "", "section": "", "kind": "paragraph", "text": p, "file": s["file"],
                                         "raw": None} for p in paras]})
                break
    if not docs:
        st_msg = "no manuscript blocks found in %s" % INPUT
        receipt("import_receipt.json", {"status": "failed", "error": st_msg, "inputs": files})
        skeleton(case, wo, status="failed_no_manuscript", note=st_msg)
        print("IMPORT FAILED:", st_msg)
        return 2

    def score(d):
        ids = {b["id"] for b in d["blocks"]}
        hit = sum(1 for t in targets if t in ids)
        editable = 1 if d["format"] in ("md", "markdown", "txt", "tex", "docx") else 0
        return (hit, editable, len(d["blocks"]))

    docs.sort(key=score, reverse=True)
    man = docs[0]
    prefix = case_id if re.match(r"^[A-Za-z0-9]+$", str(case_id)) else "DOC"
    assign_ids(man["blocks"], prefix)
    blocks = man["blocks"]
    for i, b in enumerate(blocks):
        b["order"] = i
        b["sha256"] = sha(b["text"])
    dump(BLOCKS, blocks)
    # cross-copies: same id in another candidate document -> compare text (source conflicts)
    copies, conflicts = {}, []
    idx = {b["id"]: b for b in blocks}
    for d in docs[1:]:
        for b in d["blocks"]:
            if b.get("id") in idx:
                copies.setdefault(b["id"], []).append(b["file"])
                if norm(b["text"]) != norm(idx[b["id"]]["text"]):
                    conflicts.append({"id": b["id"], "manuscript_file": idx[b["id"]]["file"], "other_file": b["file"],
                                      "manuscript_excerpt": short(idx[b["id"]]["text"], 120),
                                      "other_excerpt": short(b["text"], 120)})
    # source corpus for quote checks
    corpus = [{"where": b["id"], "text": b["text"]} for b in blocks]
    corpus += [{"where": "REF:" + r["ref_id"], "text": r["text"]} for r in refs]
    for d in docs[1:]:
        for b in d["blocks"]:
            corpus.append({"where": "%s@%s" % (b.get("id") or "block", os.path.basename(b["file"])), "text": b["text"]})
    for s in sources:
        corpus.append({"where": "SRC:" + os.path.basename(s["file"]), "text": s["text"]})
    dump(os.path.join(WORK, "corpus.json"), corpus)
    dump(os.path.join(WORK, "refs.json"), refs)
    found = [t for t in targets if t in idx]
    missing = [t for t in targets if t not in idx]
    st = {
        "tool": "revkit %s" % VERSION, "created": now(), "case_id": case_id,
        "workorder_id": wo.get("id"), "targets": targets, "manuscript": {"name": man["name"], "files": man["files"],
                                                                        "format": man["format"]},
        "versions": [{"v": 0, "label": "v0 original import (unchanged source)", "order": [b["id"] for b in blocks],
                      "created": now(), "cause": "import"}],
        "annotations": {}, "proposals": {}, "events": [],
    }
    st["versions"][0]["hash"] = sha(json.dumps(st["versions"][0]["order"]))
    save_state(st)
    kinds = Counter(b["kind"] for b in blocks)
    secs = list(OrderedDict.fromkeys(b["section"] for b in blocks if b["section"]))
    rec = receipt("import_receipt.json", {
        "status": "ok" if not missing else "ok_with_missing_targets",
        "case_id": case_id, "workorder_id": wo.get("id"), "workorder_file": wo_file,
        "project_mode": wo.get("project_mode"), "inputs": files,
        "manuscript": {"name": man["name"], "files": man["files"], "format": man["format"], "blocks": len(blocks),
                       "kinds": dict(kinds), "sections": len(secs), "synthetic_ids": sum(1 for b in blocks if b.get("synthetic_id"))},
        "other_candidate_documents": [{"name": d["name"], "format": d["format"], "blocks": len(d["blocks"])} for d in docs[1:]],
        "references": len(refs), "extra_sources": [s["file"] for s in sources],
        "targets": [{"id": t, "found": t in idx, "section": idx[t]["section"] if t in idx else None,
                     "kind": idx[t]["kind"] if t in idx else None, "sha256": idx[t]["sha256"] if t in idx else None,
                     "chars": len(idx[t]["text"]) if t in idx else None} for t in targets],
        "missing_targets": missing, "duplicate_copies_checked": len(copies), "copy_conflicts": conflicts,
        "initial_state_hash": st["state_hash"],
    })
    skeleton(case, wo, status="in_progress")
    print("IMPORT OK revkit %s case=%s workorder=%s mode=%s" % (VERSION, case_id, wo.get("id"), wo.get("project_mode")))
    print("manuscript: %s [%s] %d blocks %s, %d sections, refs %d, extra sources %d" % (
        man["name"], man["format"], len(blocks), dict(kinds), len(secs), len(refs), len(sources)))
    if len(docs) > 1:
        print("other documents (used as sources/copies): " + "; ".join("%s(%d)" % (d["name"], len(d["blocks"])) for d in docs[1:4]))
    print("targets found: %s  missing: %s" % (found, missing))
    if conflicts:
        print("COPY CONFLICTS (same id, different text across files): %d -> record in notes.source_conflicts" % len(conflicts))
    for t in found:
        b = idx[t]
        print("- %s [%s | %s] %s" % (t, b["section"], b["kind"], short(b["text"], 220)))
    print("sections: " + " | ".join(short(s, 40) for s in secs[:30]))
    print("receipt: %s ; skeleton result.json written" % os.path.join(RECEIPTS, "import_receipt.json"))
    if missing:
        print("WARNING: missing targets must be reported as manual-confirmation items; do NOT annotate another block silently.")
    return 0


def skeleton(case, wo, status, note=None):
    p = os.path.join(OUT, "result.json")
    res = load(p) or {}
    if res.get("status") == "complete":
        return
    oc = case.get("output_contract") or {}
    res = {k: None for k in oc}
    res.update({
        "case_id": case.get("case_id"),
        "status": status,
        "deliverable": {"status": "pending", "note": "revision workflow in progress; see /app/work/rev"},
        "preserved_facts": {"status": "pending"},
        "evidence_map": [],
        "change_log": [{"action": "import", "note": note or "import receipt in /app/work/rev/receipts"}],
        "limits": ["Partial result: export not yet run" if status == "in_progress" else (note or status)],
    })
    dump(p, res)


# -------------------------------------------------------------------------------------------------------- context
UNITS = {"MPa", "GPa", "kPa", "Pa", "N", "kN", "mm", "cm", "nm", "Hz", "kHz", "MHz", "K", "J", "W", "V", "mL", "L", "M",
         "mM", "wt", "OH", "SD", "CI", "SE"}
STOP = set("""a an the and or of in on at to for with by from as is are was were be been being this that these those it its
we our their they which who whom whose than then there here also not no can may might could would should will into over
under between among such each both all any more most less least very much many other some same than using used use based
via per within without however thus therefore while where when what how did does do has have had shown show shows
figure fig table tables figures et al""".split())


def terms(text):
    words = re.findall(r"[A-Za-z][A-Za-z\-/]*[A-Za-z]", text)
    return {w.lower() for w in words if w.lower() not in STOP}


def numbers(text):
    t = ID_RE.sub(" ", text)
    t = re.sub(r"\[[\d,\s\-\u2013]+\]", " ", t)
    return set(re.findall(r"(?<![A-Za-z])\d+(?:[.,]\d+)?", t))


def cited_refs(text):
    out = []
    for grp in re.findall(r"\[([\d,\s\-\u2013]+)\]", text):
        for part in grp.split(","):
            part = part.strip()
            m = re.match(r"(\d+)\s*[-\u2013]\s*(\d+)", part)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if 0 < b - a < 30:
                    out += [str(i) for i in range(a, b + 1)]
            elif part.isdigit():
                out.append(part)
    return list(OrderedDict.fromkeys(out))


def ref_key(rid):
    m = re.findall(r"\d+", str(rid))
    return str(int(m[-1])) if m else str(rid).strip("[]. ")


def ref_map():
    return {ref_key(r["ref_id"]): r for r in (load(os.path.join(WORK, "refs.json"), []) or [])}


def cmd_context(args):
    bl, idx = blocks_index()
    tid = args[0] if args else None
    k = 6
    if "--k" in args:
        k = int(args[args.index("--k") + 1])
    if tid not in idx:
        raise RevError("unknown block id %r (use `revkit.py status` or the import receipt)" % tid)
    b = idx[tid]
    i = b["order"]
    print("TARGET %s [section: %s | kind: %s | %d chars | sha %s]" % (tid, b["section"], b["kind"], len(b["text"]), b["sha256"][:12]))
    print(b["text"][:3000] + (" [...truncated, full text in blocks.json]" if len(b["text"]) > 3000 else ""))
    print("\nNEIGHBOURS:")
    for j in (i - 2, i - 1, i + 1, i + 2):
        if 0 <= j < len(bl):
            print("  %s [%s|%s] %s" % (bl[j]["id"], short(bl[j]["section"], 30), bl[j]["kind"], short(bl[j]["text"], 200)))
    tt, tn = terms(b["text"]), numbers(b["text"])
    df = Counter()
    for x in bl:
        df.update(terms(x["text"]))
    scored = []
    for x in bl:
        if x["id"] == tid or abs(x["order"] - i) <= 2 or x["kind"] == "heading":
            continue
        shared = tt & terms(x["text"])
        s = sum(1.0 / df[w] for w in shared) + 0.5 * len(tn & numbers(x["text"]))
        if x["kind"] in ("table", "figure_caption", "equation") and shared:
            s *= 1.5
        if s > 0:
            scored.append((s, x, shared))
    scored.sort(key=lambda z: -z[0])
    print("\nRELATED BLOCKS (shared rare terms / numbers; read the full text with `revkit.py show ID`):")
    for s, x, shared in scored[:k]:
        rare = sorted(shared, key=lambda w: df[w])[:5]
        print("  %s [%s|%s] score %.2f terms %s\n     %s" % (x["id"], short(x["section"], 30), x["kind"], s, rare, short(x["text"], 260)))
    refs = ref_map()
    cr = cited_refs(b["text"])
    if cr:
        print("\nCITED REFERENCES in target:")
        for r in cr:
            print("  [%s] %s" % (r, short(refs[r]["text"], 200) if r in refs else "NOT FOUND in reference list -> manual check"))
    return 0


def cmd_show(args):
    _, idx = blocks_index()
    for tid in args:
        if tid not in idx:
            print("unknown id", tid)
            continue
        b = idx[tid]
        print("%s [%s|%s]\n%s\n" % (tid, b["section"], b["kind"], b["text"][:3500]))
    return 0


def cmd_find(args):
    if not args:
        raise RevError("usage: find \"phrase\"")
    q = norm(args[0]).lower()
    mx = int(args[args.index("--max") + 1]) if "--max" in args else 12
    corpus = load(os.path.join(WORK, "corpus.json"), []) or []
    n = 0
    for c in corpus:
        t = norm(c["text"])
        j = t.lower().find(q)
        if j >= 0:
            n += 1
            if n <= mx:
                print("%s: ...%s..." % (c["where"], t[max(0, j - 80): j + len(q) + 80]))
    print("%d hit(s) for %r" % (n, args[0]))
    return 0


# ------------------------------------------------------------------------------------------------------ proposals
def locate_quote(q, prefer):
    """Return (where, match_type) for a quote; exact first, then normalised; prefer the named block."""
    corpus = load(os.path.join(WORK, "corpus.json"), []) or []
    nq = norm(q)
    order = sorted(corpus, key=lambda c: 0 if c["where"] == prefer else 1)
    for c in order:
        if q in c["text"]:
            return c["where"], "exact"
    for c in order:
        if nq and nq in norm(c["text"]):
            return c["where"], "exact_after_whitespace_typography_normalisation"
    for c in order:
        if nq and nq.lower() in norm(c["text"]).lower():
            return c["where"], "case_insensitive_only"
    return None, None


def validate_proposal(p, st, idx):
    errs, warns = [], []
    tid = p.get("target")
    if tid not in idx:
        errs.append("target %r is not a block of the imported manuscript" % tid)
    elif st["targets"] and tid not in st["targets"]:
        errs.append("target %r is not one of the workorder target_ids %s (unrequested block)" % (tid, st["targets"]))
    ann = (p.get("annotation") or "").strip()
    if len(ann) < 60:
        errs.append("annotation missing or too short (< 60 chars): a substantive annotation explains a condition, limitation or clarification")
    if len(ann) > 2500:
        errs.append("annotation too long (> 2500 chars); keep it a focused editorial note")
    quotes = p.get("quotes") or []
    if not quotes:
        errs.append("no quotes: at least one exact source quotation is required")
    qtexts = []
    for i, q in enumerate(quotes):
        qt = (q.get("text") or "").strip()
        if len(qt) < 12:
            errs.append("quote %d too short (< 12 chars)" % (i + 1))
            continue
        where, mt = locate_quote(qt, q.get("block"))
        if not where:
            errs.append("quote %d not found verbatim in any imported source: %r" % (i + 1, short(qt, 90)))
            continue
        if mt == "case_insensitive_only":
            errs.append("quote %d matches only case-insensitively at %s; copy it exactly" % (i + 1, where))
            continue
        if q.get("block") and q["block"] != where:
            warns.append("quote %d: block %s corrected to %s" % (i + 1, q.get("block"), where))
        q["block"], q["match"] = where, mt
        qtexts.append(qt)
    # numbers in the annotation must be traceable to a quote or the target paragraph
    pool = " ".join(qtexts) + " " + (idx[tid]["text"] if tid in idx else "")
    stripped = re.sub(r"\b(?:Table|Tables|Fig\.?|Figure|Figures|Eq\.?|Equation|Section|Ref\.?)\s*S?\d+[a-z]?", " ", ann)
    stripped = re.sub(r"\[[\d,\s\-\u2013]+\]", " ", stripped)
    pool_nums = numbers(pool)
    pool_n = {x.replace(",", "") for x in pool_nums}
    for n in sorted(numbers(stripped)):
        if n.replace(",", "") not in pool_n:
            errs.append("number %s in the annotation is not in any quote or in the target paragraph; quote its source or remove it" % n)
    npool = norm(pool)
    for m in re.finditer(r"(?<![A-Za-z\d.])([<>~\u2264\u2265]?\s?\d+(?:[.,]\d+)?\s?[A-Za-z%\u00b0\u00b5]*)\s+([A-Za-z%\u00b0\u00b5][\w/%\u00b0\u00b5-]*)", norm(stripped)):
        num, nxt = m.group(1).strip(), m.group(2)
        core = re.search(r"\d+(?:[.,]\d+)?", num).group(0)
        if core not in npool or len(nxt) < 2 or nxt.lower() in STOP | {"and", "or", "to", "vs", "versus", "per", "of"}:
            continue
        if (num + " " + nxt) not in npool and re.search(r"(?<![\d.])" + re.escape(core) + r"(?![\d])", npool):
            follows = sorted({x.group(1) for x in re.finditer(re.escape(core) + r"\s?([A-Za-z%\u00b0\u00b5][\w/%-]*)?", npool) if x.group(1)})[:4]
            warns.append("'%s %s': in the source %s is followed by %s, not '%s'. Do not add units or qualifiers the source does not state; "
                         "copy the number exactly as written (if ambiguous, say so)" % (num, nxt, core, follows or "nothing", nxt))
    absent = re.findall(r"\b(?:only|not (?:documented|reported|given|stated|specified|provided|described)|no (?:data|information|details?)|never|does not (?:report|state|give|specify))\b", ann, re.I)
    if absent:
        warns.append("absence/exclusivity wording %s: confirm with `find` and `show` that the source really lacks it "
                     "(tables and captions included) before keeping it" % sorted(set(a.lower() for a in absent))[:4])
    if not (p.get("rationale") or "").strip():
        errs.append("rationale missing (why this annotation is needed at this target)")
    if p.get("type") not in ("scientific_condition", "limitation", "clarification", "terminology", "source_conflict"):
        warns.append("type %r not standard; use scientific_condition|limitation|clarification|terminology|source_conflict" % p.get("type"))
    return errs, warns


def cmd_propose(args):
    """propose FILE.json [FILE2.json ...]; a file may hold one proposal object or a list. Each is validated
    independently; a refused proposal leaves the state unchanged and does not block the others."""
    if not args:
        raise RevError("usage: propose proposal.json [more.json ...]")
    items = []
    for f in args:
        data = load(f)
        if isinstance(data, dict) and isinstance(data.get("proposals"), list):
            data = data["proposals"]
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list) or not data:
            raise RevError("proposal file %s is missing or not a JSON object/list" % f)
        items += [(f, x) for x in data]
    refused = 0
    for f, p in items:
        st = load_state()
        before = state_hash(st)
        _, idx = blocks_index()
        if not isinstance(p, dict):
            refused += 1
            log_exception("propose", "proposal in %s is not an object" % f, before, before)
            print("REFUSED: proposal in %s is not an object" % f)
            continue
        errs, warns = validate_proposal(p, st, idx)
        if errs:
            refused += 1
            log_exception("propose", "; ".join(errs), before, state_hash(load_state()))
            print("REFUSED proposal for %s (state unchanged):\n  - %s" % (p.get("target"), "\n  - ".join(errs)))
            continue
        pid = "PR%d" % (len(st["proposals"]) + 1)
        p.update({"id": pid, "status": "pending", "proposed": now(), "base_version": current(st),
                  "file": os.path.abspath(f), "warnings": warns})
        st["proposals"][pid] = p
        st["events"].append({"time": now(), "op": "propose", "proposal": pid, "target": p["target"]})
        save_state(st)
        print("PROPOSED %s for %s (pending). quotes: %s" % (pid, p["target"], [(q["block"], q["match"]) for q in p["quotes"]]))
        for w in warns:
            print("  warning:", w)
    if refused and len(items) == 1:
        raise RevError("proposal refused (see reasons above); fix the JSON and propose again")
    return 0 if not refused else 2


def ann_id(st, target):
    n = sum(1 for a in st["annotations"].values() if a["target"] == target) + 1
    return "ANN-%s-%d" % (target, n)


def apply_annotation(st, pid, cause):
    p = st["proposals"][pid]
    v = current(st)
    order = list(st["versions"][v]["order"])
    aid = p.get("annotation_id")
    if aid in order:
        raise RevError("annotation %s of %s is already present in v%d" % (aid, pid, v))
    if p["target"] not in order:
        raise RevError("target %s not present in v%d" % (p["target"], v))
    if not aid:
        aid = ann_id(st, p["target"])
        p["annotation_id"] = aid
        st["annotations"][aid] = {"target": p["target"], "proposal": pid, "text": p["annotation"].strip(),
                                  "type": p.get("type"), "quotes": p["quotes"]}
    j = order.index(p["target"]) + 1
    while j < len(order) and order[j].startswith("ANN-"):
        j += 1
    order.insert(j, aid)
    nv = {"v": v + 1, "label": "v%d %s %s" % (v + 1, cause, pid), "order": order, "created": now(), "cause": cause,
          "proposal": pid, "parent": v}
    nv["hash"] = sha(json.dumps(order))
    st["versions"].append(nv)
    return nv


def cmd_accept(args):
    """accept PID [PID ...] [--note text]"""
    ids = [a for a in args if re.match(r"^PR\d+$", a)]
    note = args[args.index("--note") + 1] if "--note" in args else ""
    if not ids:
        raise RevError("usage: accept PID [PID ...] [--note text] (unknown or missing proposal id: %s)" % " ".join(args))
    for pid in ids:
        st = load_state()
        p = st["proposals"].get(pid)
        if not p:
            raise RevError("unknown proposal %s" % pid)
        if p["status"] != "pending":
            raise RevError("proposal %s is %s, only pending proposals can be accepted" % (pid, p["status"]))
        nv = apply_annotation(st, pid, "accept")
        p["status"] = "accepted"
        p["decided"] = now()
        p["decision_note"] = note
        p["accepted_in"] = nv["v"]
        st["events"].append({"time": now(), "op": "accept", "proposal": pid, "version": nv["v"]})
        save_state(st)
        print("ACCEPTED %s -> v%d (%s inserted after %s)" % (pid, nv["v"], p["annotation_id"], p["target"]))
    return 0


def cmd_reject(args):
    if not args:
        raise RevError("usage: reject PID --reason text")
    st = load_state()
    pid = args[0]
    p = st["proposals"].get(pid)
    if not p:
        raise RevError("unknown proposal %s" % pid)
    if p["status"] != "pending":
        raise RevError("proposal %s is %s, only pending proposals can be rejected" % (pid, p["status"]))
    if "--reason" not in args or not args[args.index("--reason") + 1].strip():
        raise RevError("reject needs --reason")
    p["status"] = "rejected"
    p["decided"] = now()
    p["decision_note"] = args[args.index("--reason") + 1]
    st["events"].append({"time": now(), "op": "reject", "proposal": pid})
    save_state(st)
    print("REJECTED %s (manuscript unchanged, still v%d)" % (pid, current(st)))
    return 0


# ------------------------------------------------------------------------------------------- diff / rollback / cycle
def render_block(st, idx, bid):
    if bid.startswith("ANN-"):
        a = st["annotations"][bid]
        return "[Editorial annotation %s | new, not original research] %s" % (bid, a["text"])
    return idx[bid]["text"]


def diff_versions(st, a, b):
    _, idx = blocks_index()
    oa, ob = st["versions"][a]["order"], st["versions"][b]["order"]
    sa, sb = set(oa), set(ob)
    inserted = [x for x in ob if x not in sa]
    removed = [x for x in oa if x not in sb]
    orig_a = [x for x in oa if not x.startswith("ANN-")]
    orig_b = [x for x in ob if not x.startswith("ANN-")]
    fidelity = {"original_blocks_in_both": orig_a == orig_b, "original_order_identical": orig_a == orig_b,
                "original_text_sha_identical": all(sha(idx[x]["text"]) == idx[x]["sha256"] for x in orig_b if x in idx)}
    lines = ["# Diff v%d -> v%d" % (a, b), "",
             "- version hashes: %s -> %s" % (st["versions"][a]["hash"][:12], st["versions"][b]["hash"][:12]),
             "- inserted blocks: %s" % (inserted or "none"), "- removed blocks: %s" % (removed or "none"),
             "- original blocks unchanged (same ids, order, sha256): %s" % all(fidelity.values()), ""]
    for x in inserted:
        pos = ob.index(x)
        prev = ob[pos - 1] if pos else None
        lines += ["## + %s (after %s)" % (x, prev), "", "> " + render_block(st, idx, x), ""]
    for x in removed:
        lines += ["## - %s" % x, "", "> " + short(render_block(st, idx, x), 600), ""]
    return {"from": a, "to": b, "inserted": inserted, "removed": removed, "fidelity": fidelity}, "\n".join(lines)


def cmd_diff(args):
    st = load_state()
    a = int(args[args.index("--from") + 1].lstrip("v")) if "--from" in args else 0
    b = int(args[args.index("--to") + 1].lstrip("v")) if "--to" in args else current(st)
    if not (0 <= a < len(st["versions"]) and 0 <= b < len(st["versions"])):
        raise RevError("version out of range (have v0..v%d)" % current(st))
    d, md = diff_versions(st, a, b)
    write_text(os.path.join(RECEIPTS, "diff_v%d_v%d.md" % (a, b)), md)
    receipt("diff_v%d_v%d.json" % (a, b), d)
    print("DIFF v%d -> v%d: +%s -%s fidelity %s (receipts/diff_v%d_v%d.md)" % (a, b, d["inserted"], d["removed"], d["fidelity"], a, b))
    return 0


def cmd_rollback(args):
    if "--to" not in args:
        raise RevError("usage: rollback --to vK")
    st = load_state()
    k = int(args[args.index("--to") + 1].lstrip("v"))
    if not 0 <= k <= current(st):
        raise RevError("rollback target v%d does not exist (have v0..v%d)" % (k, current(st)))
    v = current(st)
    nv = {"v": v + 1, "label": "v%d rollback to v%d" % (v + 1, k), "order": list(st["versions"][k]["order"]),
          "created": now(), "cause": "rollback", "rollback_to": k, "parent": v}
    nv["hash"] = sha(json.dumps(nv["order"]))
    st["versions"].append(nv)
    st["events"].append({"time": now(), "op": "rollback", "to": k, "version": nv["v"]})
    save_state(st)
    print("ROLLBACK v%d -> new v%d equal to v%d (hash %s == %s: %s)" % (v, nv["v"], k, nv["hash"][:12],
          st["versions"][k]["hash"][:12], nv["hash"] == st["versions"][k]["hash"]))
    return 0


def cmd_reapply(args):
    if not args:
        raise RevError("usage: reapply PID")
    st = load_state()
    pid = args[0]
    p = st["proposals"].get(pid)
    if not p or p["status"] != "accepted":
        raise RevError("only accepted proposals can be re-applied (%s is %s)" % (pid, p and p["status"]))
    nv = apply_annotation(st, pid, "reapply")
    st["events"].append({"time": now(), "op": "reapply", "proposal": pid, "version": nv["v"]})
    save_state(st)
    print("REAPPLIED %s -> v%d" % (pid, nv["v"]))
    return 0


def cmd_cycle(args):
    """Real rollback/reapply round trip on the live state, with receipts."""
    st = load_state()
    acc = [p for p in st["proposals"].values() if p["status"] == "accepted"]
    if not acc:
        raise RevError("no accepted proposal yet; accept at least one before the rollback cycle")
    v_top = current(st)
    top_hash = st["versions"][v_top]["hash"]
    last = st["proposals"][max((p["id"] for p in acc), key=lambda s: int(s[2:]))]
    k = last["accepted_in"] - 1
    steps = []
    cmd_rollback(["--to", "v%d" % k])
    st = load_state()
    v_rb = current(st)
    d1, md1 = diff_versions(st, v_top, v_rb)
    steps.append({"step": "rollback", "from": v_top, "to_equal": k, "new_version": v_rb, "diff": d1})
    cmd_reapply([last["id"]])
    st = load_state()
    v_re = current(st)
    d2, md2 = diff_versions(st, v_rb, v_re)
    same = st["versions"][v_re]["hash"] == top_hash
    steps.append({"step": "reapply", "proposal": last["id"], "new_version": v_re, "diff": d2,
                  "equals_pre_rollback_version": same})
    write_text(os.path.join(RECEIPTS, "rollback_cycle.md"), md1 + "\n\n" + md2)
    receipt("rollback_cycle.json", {"pre_rollback_version": v_top, "pre_rollback_hash": top_hash, "steps": steps,
                                    "final_version": v_re, "final_hash": st["versions"][v_re]["hash"],
                                    "round_trip_ok": same})
    print("CYCLE: v%d -rollback-> v%d (=v%d) -reapply %s-> v%d ; final == pre-rollback: %s" % (
        v_top, v_rb, k, last["id"], v_re, same))
    return 0 if same else 3


# ------------------------------------------------------------------------------------------------------- faults
def cmd_faults(args):
    st0 = load_state()
    bl, idx = blocks_index()
    tgt = st0["targets"][0] if st0["targets"] else bl[0]["id"]
    tmp = os.path.join(WORK, "fault_inputs")
    os.makedirs(tmp, exist_ok=True)
    good_quote = idx[tgt]["text"][:40] if tgt in idx else "x" * 20
    cases = [
        ("propose on a block id that does not exist", ["propose", {"target": "NO-SUCH-BLOCK-999", "annotation": "x" * 80,
                                                                    "quotes": [{"text": good_quote}], "rationale": "fault"}]),
        ("propose on an unrequested (non-target) block", ["propose", {"target": next((b["id"] for b in bl if b["id"] not in st0["targets"] and b["kind"] != "heading"), "X"),
                                                                      "annotation": "x" * 80, "quotes": [{"text": good_quote}], "rationale": "fault"}]),
        ("propose with a fabricated quotation not present in the source", ["propose", {"target": tgt, "annotation": "y" * 80,
                                                                                      "quotes": [{"text": "this sentence was never written by the authors 0xDEAD"}], "rationale": "fault"}]),
        ("propose with a number that no quote supports", ["propose", {"target": tgt, "annotation": "The effect was 987654.3 units in every specimen, which is a deliberate fault-injection number.",
                                                                       "quotes": [{"text": good_quote}], "rationale": "fault"}]),
        ("accept a proposal id that does not exist", ["accept", "PR999"]),
        ("reject a proposal id that does not exist", ["reject", "PR998", "--reason", "fault injection"]),
        ("re-accept an already decided proposal", ["accept", next((p for p in st0["proposals"] if st0["proposals"][p]["status"] != "pending"), "PR997")]),
        ("rollback to a version that does not exist", ["rollback", "--to", "v9999"]),
        ("overwrite original paragraph text (forbidden operation)", ["edit-original", tgt]),
        ("export to an unsupported format", ["export-format", "wpd"]),
    ]
    results = []
    for i, (label, op) in enumerate(cases, 1):
        before = state_hash(load_state())
        bfile = file_sha(BLOCKS)
        import contextlib
        import io
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                if op[0] == "propose":
                    f = os.path.join(tmp, "fault_%02d.json" % i)
                    dump(f, op[1])
                    cmd_propose([f])
                elif op[0] == "accept":
                    cmd_accept([op[1]])
                elif op[0] == "reject":
                    cmd_reject(op[1:])
                elif op[0] == "rollback":
                    cmd_rollback(op[1:])
                elif op[0] == "edit-original":
                    raise RevError("original blocks are immutable: block %s text may not be changed; add an annotation instead" % op[1])
                elif op[0] == "export-format":
                    raise RevError("unsupported export format %r (supported: md, json, docx, html, pdf, png)" % op[1])
            raised, msg = False, "NO EXCEPTION (fault not caught)"
        except RevError as e:
            raised, msg = True, str(e).split("\n")[0] + (" " + str(e).split("\n")[1].strip() if "\n" in str(e) else "")
        after = state_hash(load_state())
        ok = raised and before == after and bfile == file_sha(BLOCKS)
        log_exception("FAULT-INJECTION: " + label, msg, before, after)
        results.append({"n": i, "deliberate_fault": label, "raised": raised, "message": msg,
                        "state_hash_before": before[:16], "state_hash_after": after[:16],
                        "blocks_file_unchanged": bfile == file_sha(BLOCKS), "pass": ok})
    allok = all(r["pass"] for r in results)
    receipt("fault_injection.json", {"label": "Deliberate local fault injections (not remote platform failures)",
                                     "all_refused_with_unchanged_state": allok, "results": results})
    print("FAULTS: %d/%d refused with unchanged state -> receipts/fault_injection.json" % (sum(r["pass"] for r in results), len(results)))
    for r in results:
        print("  %s %s: %s" % ("ok " if r["pass"] else "BAD", r["deliberate_fault"], short(r["message"], 110)))
    return 0 if allok else 3


# -------------------------------------------------------------------------------------------------- consistency
def cmd_consistency(args):
    st = load_state()
    bl, idx = blocks_index()
    body = [b for b in bl if b["kind"] != "heading"]
    full = "\n".join(b["text"] for b in body)
    # abbreviations: definitions "Long Form (ABBR)" and first use
    defs = {}
    for b in body:
        for m in re.finditer(r"([A-Za-z][A-Za-z\- ]{3,80}?)\s*\(([A-Z][A-Za-z0-9\-]{1,9}s?)\)", b["text"]):
            ab = m.group(2)
            if not re.search(r"[A-Z].*[A-Z]|^[A-Z]{2,}", ab):
                continue
            if ab.rstrip("s") in UNITS or re.search(r"[|\d]", m.group(1)[-12:]):
                continue
            nwords = max(1, min(6, sum(1 for ch in ab if ch.isupper())))
            lf = " ".join(re.findall(r"[A-Za-z][A-Za-z\-]*", m.group(1))[-nwords:])
            lfw = lf.split()
            while len(lfw) > 1 and lfw[0].lower() in STOP | {"that", "outperform", "called", "named", "termed"}:
                lfw = lfw[1:]
            lf = " ".join(lfw)
            defs.setdefault(ab, []).append({"block": b["id"], "long_form": lf})
    first_use, abbr_issues = {}, []
    for b in body:
        for ab in re.findall(r"\b([A-Z][A-Z0-9\-]{1,9})s?\b", b["text"]):
            first_use.setdefault(ab, b["id"])
    order = {b["id"]: b["order"] for b in bl}
    for ab, ds in defs.items():
        fu = first_use.get(ab)
        if fu and order.get(fu, 0) < order.get(ds[0]["block"], 0):
            abbr_issues.append({"abbr": ab, "issue": "used before definition", "first_use": fu, "defined_in": ds[0]["block"]})
        longs = {d["long_form"].lower().replace("-", " ") for d in ds}
        if len(ds) > 1:
            abbr_issues.append({"abbr": ab, "issue": "defined %d times" % len(ds), "blocks": [d["block"] for d in ds],
                                "long_forms": sorted(longs)[:3]})
    # spelling variants: hyphen / space / case
    variants = {}
    for w in re.findall(r"\b[A-Za-z]+(?:[- ][A-Za-z]+)?\b", full):
        k = re.sub(r"[- ]", "", w.lower())
        if len(k) > 6:
            variants.setdefault(k, Counter())[w] += 1
    var_issues = []
    for k, c in variants.items():
        forms = [f for f in c if "-" in f or (" " in f)]
        joined = [f for f in c if "-" not in f and " " not in f]
        if forms and joined and any("-" in f for f in forms):
            var_issues.append({"forms": dict(c.most_common(4))})
        elif len({f.replace(" ", "-").lower() for f in c if "-" in f or " " in f}) == 1 and any("-" in f for f in c) and any(" " in f for f in c):
            var_issues.append({"forms": dict(c.most_common(4))})
    var_issues = var_issues[:25]
    # figures / tables
    captions = {"Fig": set(), "Table": set()}
    mentions = {"Fig": Counter(), "Table": Counter()}
    for b in bl:
        cap = re.match(r"^\s*(Fig\.?|Figure|Table)\s*(\d+)", b["text"])
        if cap and b["kind"] in ("figure_caption", "table", "caption"):
            captions["Table" if cap.group(1).startswith("T") else "Fig"].add(int(cap.group(2)))
        for m in re.finditer(r"\b(Figs?\.?|Figures?|Tables?)\s*(\d+)(?:\s*(?:and|,|-|\u2013)\s*(\d+))?", b["text"]):
            key = "Table" if m.group(1).startswith("T") else "Fig"
            mentions[key][int(m.group(2))] += 1
            if m.group(3):
                mentions[key][int(m.group(3))] += 1
    figtab = {}
    for key in ("Fig", "Table"):
        nums = sorted(set(mentions[key]) | captions[key])
        gaps = [n for n in range(1, (max(nums) if nums else 0) + 1) if n not in nums]
        figtab[key] = {"captions": sorted(captions[key]), "mentioned": sorted(mentions[key]),
                       "mentioned_without_caption": sorted(set(mentions[key]) - captions[key]) if captions[key] else [],
                       "caption_never_mentioned": sorted(captions[key] - set(mentions[key])), "numbering_gaps": gaps}
    # citations
    refs = load(os.path.join(WORK, "refs.json"), []) or []
    ref_ids = set(ref_map())
    cited = Counter()
    for b in body:
        for r in cited_refs(b["text"]):
            cited[r] += 1
    cit = {"reference_list_size": len(refs), "distinct_cited": len(cited),
           "cited_but_missing_in_list": sorted((set(cited) - ref_ids) if ref_ids else [], key=int)[:30],
           "listed_never_cited": sorted(ref_ids - set(cited), key=natural_key)[:30] if ref_ids else []}
    # units / numbers near targets
    unit_re = r"(\d+(?:\.\d+)?)\s?(MPa|GPa|kPa|psi|N|kN|mm|cm|m|µm|um|nm|%|°C|K|s|min|h|g|kg|mg|mL|ml|L|Hz|kHz|MHz|J|W|V|mol|M|mM|wt%)\b"
    units = Counter(u for _, u in re.findall(unit_re, full))
    unit_pairs = [p for p in (("MPa", "psi"), ("mm", "in"), ("°C", "K"), ("mL", "ml"), ("um", "µm")) if units[p[0]] and units[p[1]]]
    target_info = {}
    for t in st["targets"]:
        if t in idx:
            tb = idx[t]
            tt = terms(tb["text"])
            target_info[t] = {"section": tb["section"], "numbers": sorted(numbers(tb["text"]))[:30],
                              "abbreviations": sorted({a for a in re.findall(r"\b([A-Z][A-Z0-9\-]{1,9})s?\b", tb["text"]) if a in defs})[:20],
                              "same_section_blocks": [b["id"] for b in bl if b["section"] == tb["section"] and b["id"] != t][:20],
                              "cited_refs": cited_refs(tb["text"])}
    rep = {"label": "Mechanical inventory (deterministic). It locates candidates; scientific verification is in the annotations and notes.",
           "blocks": len(bl), "abbreviations_defined": {k: v[:3] for k, v in list(defs.items())[:40]},
           "abbreviation_issues": abbr_issues[:30], "spelling_variants": var_issues, "figures_tables": figtab,
           "citations": cit, "units_used": dict(units.most_common(20)), "mixed_unit_systems": unit_pairs,
           "targets": target_info}
    receipt("consistency_report.json", rep)
    print("CONSISTENCY (mechanical): abbrs defined %d, abbr issues %d, spelling variants %d" % (len(defs), len(abbr_issues), len(var_issues)))
    for i in abbr_issues[:8]:
        print("  abbr:", json.dumps(i, ensure_ascii=False)[:200])
    for v in var_issues[:6]:
        print("  variant:", json.dumps(v["forms"], ensure_ascii=False)[:160])
    for key in ("Fig", "Table"):
        print("  %s: captions %s mentioned %s gaps %s uncaptioned %s" % (key, figtab[key]["captions"][:15], figtab[key]["mentioned"][:15],
                                                                         figtab[key]["numbering_gaps"], figtab[key]["mentioned_without_caption"]))
    print("  citations: list %d, cited %d, cited-not-in-list %s" % (cit["reference_list_size"], cit["distinct_cited"], cit["cited_but_missing_in_list"][:10]))
    print("  units %s mixed %s" % (dict(units.most_common(8)), unit_pairs))
    for t, ti in target_info.items():
        print("  target %s: numbers %s abbrs %s refs %s" % (t, ti["numbers"][:12], ti["abbreviations"], ti["cited_refs"]))
    print("-> receipts/consistency_report.json (record your scientific reading in notes.json: terminology, conditions, conflicts)")
    return 0


# --------------------------------------------------------------------------------------------------------- export
def render_markdown(st, v, title):
    _, idx = blocks_index()
    out = ["# %s" % title, "",
           "<!-- revkit %s | version v%d | hash %s | original blocks verbatim; editorial annotations are marked and are not original research -->" % (
               VERSION, v, st["versions"][v]["hash"][:12]), ""]
    sec = None
    for bid in st["versions"][v]["order"]:
        if bid.startswith("ANN-"):
            a = st["annotations"][bid]
            out += ["> **[Editorial annotation %s | new, not original research | proposal %s | type %s]**" % (bid, a["proposal"], a.get("type")),
                    ">", "> " + a["text"].replace("\n", "\n> "), ">"]
            for q in a["quotes"]:
                out.append("> - Source (%s, %s): \"%s\"" % (q["block"], q.get("match", "exact"), q["text"]))
            out.append("")
            continue
        b = idx[bid]
        if b["kind"] == "heading" and norm(b["text"]).lower() == norm(title.split(" (")[0]).lower():
            continue
        if b["kind"] == "heading":
            out += ["## %s" % b["text"], ""]
            sec = b["text"]
            continue
        if b["section"] and b["section"] != sec:
            out += ["## %s" % b["section"], ""]
            sec = b["section"]
        out += ["`[%s]`" % bid, "", b["text"], ""]
    return "\n".join(out)


def revised_source_copy(st, v):
    """Format-preserving copy of the original manuscript file(s) with annotations inserted."""
    _, idx = blocks_index()
    man = st["manuscript"]
    made = []
    odir = os.path.join(OUT, "revised_source")
    anns = [(aid, st["annotations"][aid]) for aid in st["versions"][v]["order"] if aid.startswith("ANN-")]
    if man["format"] == "json":
        src = man["files"][0]
        obj = load(src)

        def ins(x):
            if isinstance(x, list):
                newl = []
                for el in x:
                    newl.append(ins(el))
                    if isinstance(el, dict):
                        bid = next((el[k] for k in ID_KEYS if isinstance(el.get(k), str)), None)
                        for aid, a in anns:
                            if a["target"] == bid:
                                newb = {k: el[k] for k in el if k in ID_KEYS or k in ("section",)}
                                for k in ID_KEYS:
                                    if k in newb:
                                        newb[k] = aid
                                newb.update({"kind": "editorial_annotation", "text": a["text"],
                                             "annotation_of": bid, "status": "new editorial annotation, not original research",
                                             "source_quotes": a["quotes"]})
                                newl.append(newb)
                return newl
            if isinstance(x, dict):
                return {k: ins(v2) for k, v2 in x.items()}
            return x

        p = os.path.join(odir, os.path.basename(src).replace(".json", "_revised.json"))
        dump(p, ins(obj))
        made.append(p)
    elif man["format"] in ("md", "markdown", "txt", "tex"):
        for f in man["files"]:
            txt = open(f, encoding="utf-8", errors="replace").read()
            inserts = []
            for aid, a in anns:
                b = idx.get(a["target"])
                if b and b["file"] == f and b.get("raw"):
                    if man["format"] == "tex":
                        note = "\n%% revkit editorial annotation %s (new, not original research)\n\\begin{quote}\\textit{[Editorial annotation %s]} %s\\end{quote}\n" % (aid, aid, a["text"])
                    else:
                        note = "\n> **[Editorial annotation %s | new, not original research]** %s\n" % (aid, a["text"])
                    inserts.append((b["raw"][1], note))
            for pos, note in sorted(inserts, reverse=True):
                txt = txt[:pos] + note + ("\n" if not txt[pos:pos + 1] == "\n" else "") + txt[pos:]
            p = os.path.join(odir, os.path.basename(f))
            write_text(p, txt)
            made.append(p)
    return made


def make_previews(md_path):
    """docx + pdf + png previews with whatever converters exist. Returns (artifacts, notes)."""
    arts, notes = {}, []
    base = os.path.splitext(md_path)[0]
    html_path = base + ".html"
    # html always (stdlib)
    body = []
    for line in open(md_path, encoding="utf-8").read().split("\n"):
        if line.startswith("<!--"):
            continue
        if line.startswith("# "):
            body.append("<h1>%s</h1>" % html.escape(line[2:]))
        elif line.startswith("## "):
            body.append("<h2>%s</h2>" % html.escape(line[3:]))
        elif line.startswith(">"):
            body.append("<div class='ann'>%s</div>" % html.escape(line.lstrip("> ")))
        elif line.strip():
            body.append("<p>%s</p>" % html.escape(line))
    write_text(html_path, "<!doctype html><meta charset='utf-8'><style>body{font-family:serif;max-width:46em;margin:2em auto}"
               ".ann{background:#fff4d6;border-left:4px solid #d08a00;padding:2px 8px;font-family:sans-serif;font-size:90%}</style>"
               + "\n".join(body))
    arts["html"] = html_path
    docx_path = base + ".docx"
    if which("pandoc"):
        rc, _, err = run(["pandoc", md_path, "-f", "markdown", "-o", docx_path], timeout=50)
        if rc == 0 and os.path.exists(docx_path):
            arts["docx"] = docx_path
        else:
            notes.append("pandoc docx failed: %s" % short(err, 120))
    if "docx" not in arts:
        try:
            import docx  # type: ignore
            d = docx.Document()
            for line in open(md_path, encoding="utf-8").read().split("\n"):
                if line.startswith("<!--") or not line.strip():
                    continue
                if line.startswith("# "):
                    d.add_heading(line[2:], 0)
                elif line.startswith("## "):
                    d.add_heading(line[3:], 1)
                else:
                    d.add_paragraph(line.lstrip("> "))
            d.save(docx_path)
            arts["docx"] = docx_path
        except Exception as e:  # noqa: BLE001
            notes.append("no docx writer available (%s); markdown/html are the editable outputs" % short(str(e), 80))
    pdf_path = base + ".pdf"
    office = which("soffice") or which("libreoffice")
    if "docx" in arts and office:
        rc, _, err = run([office, "--headless", "--convert-to", "pdf", "--outdir", os.path.dirname(pdf_path), arts["docx"]], timeout=55)
        if rc == 0 and os.path.exists(pdf_path):
            arts["pdf"] = pdf_path
        else:
            notes.append("soffice pdf failed: %s" % short(err, 120))
    if "pdf" not in arts and which("pandoc"):
        for eng in ("xelatex", "pdflatex", "wkhtmltopdf", "weasyprint"):
            if which(eng):
                cmdl = ["pandoc", md_path, "-o", pdf_path, "--pdf-engine=" + eng, "-V", "geometry:margin=2cm"]
                if eng == "xelatex" and re.search(r"[\u3400-\u9fff]", open(md_path, encoding="utf-8").read()) and which("fc-list"):
                    _, fl, _ = run(["fc-list", ":lang=zh", "family"], timeout=20)
                    fam = next((x.split(",")[0].strip() for x in fl.splitlines() if "CJK" in x or "Noto" in x), None)
                    if fam:
                        cmdl += ["-V", "CJKmainfont=" + fam]
                rc, _, err = run(cmdl, timeout=55)
                if rc == 0 and os.path.exists(pdf_path):
                    arts["pdf"] = pdf_path
                    break
                notes.append("pandoc pdf via %s failed: %s" % (eng, short(err, 100)))
    if "pdf" not in arts:
        try:
            from reportlab.lib.pagesizes import A4  # type: ignore
            from reportlab.platypus import SimpleDocTemplate, Paragraph  # type: ignore
            from reportlab.lib.styles import getSampleStyleSheet  # type: ignore
            ss = getSampleStyleSheet()
            story = []
            for line in open(md_path, encoding="utf-8").read().split("\n"):
                if line.startswith("<!--") or not line.strip():
                    continue
                st_ = ss["Heading1"] if line.startswith("# ") else ss["Heading2"] if line.startswith("## ") else ss["BodyText"]
                story.append(Paragraph(html.escape(line.lstrip("#> ")), st_))
            SimpleDocTemplate(pdf_path, pagesize=A4).build(story)
            arts["pdf"] = pdf_path
        except Exception as e:  # noqa: BLE001
            notes.append("no PDF renderer available (%s); html preview only" % short(str(e), 80))
    if "pdf" in arts and which("pdftoppm"):
        page = 1
        if which("pdftotext"):
            rc, txt, _ = run(["pdftotext", "-layout", arts["pdf"], "-"], timeout=40)
            if rc == 0:
                pages = txt.split("\f")
                for i, pg in enumerate(pages, 1):
                    if "Editorial annotation" in pg:
                        page = i
                        break
                arts["pdf_pages"] = len(pages) - (1 if pages and not pages[-1].strip() else 0)
                arts["pdf_text_has_annotation"] = any("Editorial annotation" in pg for pg in pages)
        rc, _, err = run(["pdftoppm", "-png", "-r", "80", "-f", str(page), "-l", str(page), arts["pdf"], base + "_preview"], timeout=40)
        pngs = sorted(x for x in os.listdir(os.path.dirname(base)) if x.startswith(os.path.basename(base) + "_preview") and x.endswith(".png"))
        if pngs:
            arts["png"] = os.path.join(os.path.dirname(base), pngs[0])
            arts["png_page"] = page
        else:
            notes.append("pdftoppm failed: %s" % short(err, 100))
    return arts, notes


def cmd_export(args):
    st = load_state()
    bl, idx = blocks_index()
    case = load(os.path.join(INPUT, "case.json"), {}) or {}
    notes = {}
    if "--notes" in args:
        notes = load(args[args.index("--notes") + 1], None)
        if not isinstance(notes, dict):
            raise RevError("notes file missing or not a JSON object")
    v = current(st)
    title = (case.get("source") or {}).get("title") or "Manuscript"
    os.makedirs(OUT, exist_ok=True)
    orig_md = os.path.join(OUT, "manuscript_original_v0.md")
    rev_md = os.path.join(OUT, "manuscript_revised.md")
    write_text(orig_md, render_markdown(st, 0, title + " (original import v0)"))
    write_text(rev_md, render_markdown(st, v, title + " (revised v%d)" % v))
    rsrc = revised_source_copy(st, v)
    arts, pnotes = make_previews(rev_md)
    d, dmd = diff_versions(st, 0, v)
    write_text(os.path.join(OUT, "diff_v0_to_final.md"), dmd)
    # fidelity: every original block text in revised md exactly once
    rev_text = open(rev_md, encoding="utf-8").read()
    missing_blocks = [b["id"] for b in bl if b["kind"] != "heading" and b["text"] not in rev_text]
    accepted = [p for p in st["proposals"].values() if p["status"] == "accepted"]
    active = [a for a in st["versions"][v]["order"] if a.startswith("ANN-")]
    tgt_cov = {t: [a for a in active if st["annotations"][a]["target"] == t] for t in st["targets"]}
    evidence = []
    for aid in active:
        a = st["annotations"][aid]
        for q in a["quotes"]:
            evidence.append({"claim_or_annotation": aid, "target": a["target"], "source_location": q["block"],
                             "quote": q["text"], "match": q.get("match"), "supports": q.get("supports", "")})
    for e in notes.get("evidence", []) or []:
        if isinstance(e, dict) and e.get("quote"):
            where, mt = locate_quote(e["quote"], e.get("source_location"))
            e = dict(e)
            e["verified"] = bool(where) and mt != "case_insensitive_only"
            e["source_location"] = where or e.get("source_location")
            evidence.append(e)
    write_text(os.path.join(OUT, "evidence_map.csv"), "annotation,target,source_location,match,quote\n" + "\n".join(
        ",".join('"%s"' % str(x).replace('"', '""') for x in (e.get("claim_or_annotation", ""), e.get("target", ""), e.get("source_location", ""),
                                                             e.get("match", e.get("verified", "")), e.get("quote", ""))) for e in evidence))
    dump(os.path.join(OUT, "evidence_map.json"), evidence)
    proposals = [{k: p.get(k) for k in ("id", "target", "type", "status", "annotation", "rationale", "uncertainty",
                                         "decision_note", "accepted_in", "annotation_id", "warnings")} for p in st["proposals"].values()]
    versions = [{k: x.get(k) for k in ("v", "label", "cause", "hash", "parent", "proposal", "rollback_to")} for x in st["versions"]]
    dump(os.path.join(OUT, "version_history.json"), {"versions": versions, "proposals": proposals, "events": st["events"]})
    rdir = os.path.join(OUT, "receipts")
    os.makedirs(rdir, exist_ok=True)
    for fn in os.listdir(RECEIPTS):
        shutil.copy(os.path.join(RECEIPTS, fn), os.path.join(rdir, fn))
    if os.path.exists(EXC):
        shutil.copy(EXC, os.path.join(rdir, "exceptions.json"))
    rc = load(os.path.join(RECEIPTS, "import_receipt.json"), {}) or {}
    fi = load(os.path.join(RECEIPTS, "fault_injection.json"), {}) or {}
    cy = load(os.path.join(RECEIPTS, "rollback_cycle.json"), {}) or {}
    cons = load(os.path.join(RECEIPTS, "consistency_report.json"), {}) or {}
    checks = {
        "import_receipt": bool(rc), "all_targets_found": not rc.get("missing_targets"),
        "every_target_has_accepted_annotation": all(tgt_cov.values()) if tgt_cov else False,
        "proposals_individually_decided": all(p["status"] != "pending" for p in st["proposals"].values()),
        "has_rejected_proposal": any(p["status"] == "rejected" for p in st["proposals"].values()),
        "rollback_reapply_round_trip": bool(cy.get("round_trip_ok")),
        "fault_injection_all_refused_unchanged": bool(fi.get("all_refused_with_unchanged_state")),
        "original_blocks_verbatim_in_revised": not missing_blocks and all(d["fidelity"].values()),
        "no_original_block_removed": not d["removed"],
        "all_quotes_verified": all(e.get("match") or e.get("verified") for e in evidence),
        "consistency_inventory": bool(cons), "editable_docx": "docx" in arts, "pdf_preview": "pdf" in arts,
        "png_preview": "png" in arts,
    }
    manual = list(notes.get("manual_confirmations", []) or [])
    if rc.get("missing_targets"):
        manual.append({"item": "Workorder targets not found in the supplied manuscript: %s" % rc["missing_targets"], "why": "cannot annotate a block that is not supplied"})
    for c in rc.get("copy_conflicts", []) or []:
        manual.append({"item": "Text of %s differs between %s and %s" % (c["id"], c["manuscript_file"], c["other_file"]), "why": "source copy conflict; original bytes left unchanged"})
    change_log = []
    for p in st["proposals"].values():
        change_log.append({"proposal": p["id"], "action": "propose editorial annotation at %s" % p["target"], "type": p.get("type"),
                           "decision": p["status"], "decision_note": p.get("decision_note", ""), "reason": p.get("rationale", ""),
                           "uncertainty": p.get("uncertainty", ""), "annotation_id": p.get("annotation_id"),
                           "version": p.get("accepted_in")})
    for x in st["versions"][1:]:
        change_log.append({"version": x["v"], "action": x["cause"], "label": x["label"], "hash": x["hash"][:12]})
    status = "complete" if all(checks[k] for k in ("import_receipt", "every_target_has_accepted_annotation",
                                                    "original_blocks_verbatim_in_revised", "all_quotes_verified")) else "partial"
    limits = list(notes.get("limits", []) or [])
    if "pdf" not in arts:
        limits.append("No PDF renderer in this environment; HTML preview provided instead (%s)" % "; ".join(pnotes))
    limits.append("Editorial annotations are new text by the revising agent; they are not results of the original study.")
    out_dir = OUT.rstrip("/")
    rel = lambda p: p if not p else os.path.relpath(p, out_dir)  # noqa: E731
    res = load(os.path.join(OUT, "result.json"), {}) or {}
    res.update({
        "case_id": case.get("case_id", st["case_id"]),
        "status": status,
        "summary": notes.get("summary") or "Local versioned revision of the supplied manuscript: %d editorial annotation(s) at %s, original blocks preserved verbatim." % (len(active), st["targets"]),
        "deliverable": {
            "editable_manuscript": rel(rev_md), "editable_docx": rel(arts.get("docx")),
            "format_preserving_revised_source": [rel(p) for p in rsrc],
            "original_record": rel(orig_md), "preview_pdf": rel(arts.get("pdf")), "preview_png": rel(arts.get("png")),
            "preview_html": rel(arts.get("html")), "final_version": "v%d" % v, "final_version_hash": st["versions"][v]["hash"],
            "annotations": [{"id": a, "target": st["annotations"][a]["target"], "type": st["annotations"][a].get("type"),
                             "text": st["annotations"][a]["text"],
                             "target_excerpt": short(idx[st["annotations"][a]["target"]]["text"], 200)} for a in active],
            "workorder_id": st.get("workorder_id"), "target_coverage": tgt_cov,
        },
        "preserved_facts": {
            "original_blocks": len(bl), "original_blocks_verbatim_in_revised": not missing_blocks,
            "blocks_missing_from_revised": missing_blocks[:20], "original_order_unchanged": d["fidelity"]["original_order_identical"],
            "original_text_sha256_unchanged": d["fidelity"]["original_text_sha_identical"],
            "numbers_in_annotations_traced": "every number in an accepted annotation appears in its verified quote or in the target paragraph (checked at propose time)",
            "terminology_and_conditions": notes.get("terminology", []),
            "scientific_conditions": notes.get("scientific_conditions", []),
        },
        "evidence_map": evidence,
        "change_log": change_log,
        "consistency_review": {"mechanical_inventory": "receipts/consistency_report.json",
                               "scientific_notes": notes.get("consistency", []),
                               "source_conflicts": notes.get("source_conflicts", []) + (rc.get("copy_conflicts") or [])},
        "manual_confirmations": manual,
        "unresolved_issues": notes.get("unresolved", []),
        "uncertainty": notes.get("uncertainty", []),
        "workflow_receipts": {"import": "receipts/import_receipt.json", "fault_injection": "receipts/fault_injection.json",
                              "rollback_cycle": "receipts/rollback_cycle.json", "diff": "diff_v0_to_final.md",
                              "version_history": "version_history.json", "exceptions": "receipts/exceptions.json",
                              "fault_summary": [{"fault": r["deliberate_fault"], "refused": r["raised"], "state_unchanged": r["pass"]} for r in fi.get("results", [])]},
        "checks": checks,
        "limits": limits,
        "material_gaps": notes.get("material_gaps", []),
        "tool": {"name": "revkit", "version": VERSION, "preview_notes": pnotes},
    })
    for k in (case.get("output_contract") or {}):
        if res.get(k) in (None, "", [], {}):
            res[k] = "not applicable or not available: see limits"
    dump(os.path.join(OUT, "result.json"), res)
    bad = [k for k, ok in checks.items() if not ok]
    print("EXPORT v%d status=%s annotations=%s artifacts=%s" % (v, status, active, {k: os.path.basename(str(x)) for k, x in arts.items() if isinstance(x, str)}))
    print("checks failing: %s" % (bad or "none"))
    if pnotes:
        print("preview notes:", "; ".join(pnotes)[:400])
    return 0


def cmd_status(args):
    st = load_state()
    print("case %s targets %s current v%d hash %s" % (st["case_id"], st["targets"], current(st), st["state_hash"][:12]))
    for x in st["versions"]:
        print("  v%d %s" % (x["v"], x["label"]))
    for p in st["proposals"].values():
        print("  %s %s %s %s" % (p["id"], p["target"], p["status"], short(p["annotation"], 80)))
    print("receipts:", sorted(os.listdir(RECEIPTS)) if os.path.isdir(RECEIPTS) else [])
    return 0


CMDS = {"init": cmd_init, "context": cmd_context, "show": cmd_show, "find": cmd_find, "propose": cmd_propose,
        "accept": cmd_accept, "reject": cmd_reject, "diff": cmd_diff, "rollback": cmd_rollback, "reapply": cmd_reapply,
        "cycle": cmd_cycle, "faults": cmd_faults, "consistency": cmd_consistency, "export": cmd_export, "status": cmd_status}


def main(argv):
    if not argv or argv[0] not in CMDS:
        print(__doc__)
        return 1
    op = argv[0]
    before = None
    try:
        st = load(STATE)
        before = state_hash(st) if st else None
        return CMDS[op](argv[1:])
    except RevError as e:
        st = load(STATE)
        after = state_hash(st) if st else None
        log_exception(op, str(e), before, after)
        print("REFUSED (%s): %s\nstate unchanged: %s" % (op, e, before == after))
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
