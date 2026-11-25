#!/usr/bin/env python3
"""litqa: evidence-anchored question answering over a paragraph-numbered paper (literature-qa skill).

Subcommands (stdlib only, Python >= 3.8):
  prep  [--input /input] [--work /app/work] [--out /app/output]
        load case + material, build the paragraph index, reading chunks, question parts, digest; write a
        contract-complete skeleton result.json at once.
  read  N [M]          print reading chunk N (or N..M, max ~7 KB) and log the paragraphs as read
  show  ID [ID ...]    print whole paragraphs by id (logged as read)
  grep  REGEX [--max K] search all paragraphs (case-insensitive); prints hits with ids; logs the search
  final [--strict]     merge /app/work/litqa/ans_*.json, verify quotes / numbers / parts / absence searches,
                       repair what can be repaired, write /app/output/result.json (+ answers.md, evidence_check.json)
                       and /app/answers.json.
Every subcommand prints elapsed seconds since prep, so the agent can watch the 900 s budget.
"""
import difflib
import glob
import json
import os
import re
import sys
import time
import unicodedata

WORK = os.environ.get("LITQA_WORK", "/app/work")
OUT = os.environ.get("LITQA_OUT", "/app/output")
INP = os.environ.get("LITQA_INPUT", "/input")
HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
VERSION = "1.0.0"

ID_KEYS = ("paragraph_id", "para_id", "pid", "block_id", "anchor", "id", "uid", "key")
TEXT_KEYS = ("text", "content", "paragraph", "body", "raw", "markdown", "md", "value")
SEC_KEYS = ("section", "section_title", "heading", "section_name", "sec", "part", "chapter")
KIND_KEYS = ("kind", "type", "unit_type", "category", "role")
QID_KEYS = ("question_id", "qid", "id", "qa_id", "number", "no", "key")
QTEXT_KEYS = ("question", "text", "prompt", "content", "query", "q", "问题", "body")
SUBQ_KEYS = ("sub_questions", "subquestions", "sub_question", "parts", "subparts", "items")
QLIST_RE = re.compile(r"(question|问题|quer(y|ies)|qa_items|qa_list|items_to_answer)", re.I)
SKIP_KEYS_RE = re.compile(r"^(output_contract|task_instruction|instruction|evaluation|rubric|scoring|grading|"
                          r"reference[-_]?anchors?|anchors|expected|answers?|whiteboard|license)$", re.I)
MANIFEST_RE = re.compile(r"(manifest|paragraph_ids|paragraph_list|para_list|paragraph_index|段落)", re.I)
SKIP_FILE_RE = re.compile(r"(reference-anchors|anchors|whiteboard|answer|expected|truth|rubric|grading)", re.I)
NUM_RE = re.compile(r"(?<![\w.])[-−+]?\d+(?:[.,]\d+)*")
CHUNK_CHARS = 6000


def now_s():
    try:
        t0 = json.load(open(os.path.join(WORK, "litqa", "t0.json")))["t0"]
        return int(time.time() - t0)
    except Exception:
        return -1


def wdir(*p):
    d = os.path.join(WORK, "litqa")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, *p)


def jload(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def jdump(obj, p):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def norm(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("′", "'")
    s = re.sub(r"[‐-―−]", "-", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()


def norm_num(tok):
    t = unicodedata.normalize("NFKC", tok).replace("−", "-").replace(",", "").lstrip("+")
    try:
        return "%.6g" % float(t)
    except ValueError:
        return t


WORDNUM = {w: str(i) for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                            "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
WORDNUM.update({"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80",
                "ninety": "90", "hundred": "100", "thousand": "1000", "single": "1", "twice": "2", "double": "2",
                "triple": "3", "dozen": "12", "half": "0.5", "once": "1"})


def source_numbers(text):
    out = set(numbers_in(text))
    for w in re.findall(r"[A-Za-z]+", text or ""):
        if w.lower() in WORDNUM:
            out.add(norm_num(WORDNUM[w.lower()]))
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*[–-]\s*(\d+(?:\.\d+)?)", text or ""):
        out.update((norm_num(m.group(1)), norm_num(m.group(2))))
    return out


def numbers_in(s):
    return [norm_num(m.group(0)) for m in NUM_RE.finditer(unicodedata.normalize("NFKC", str(s or "")).replace("−", "-"))]


def read_text(path):
    data = open(path, "rb").read()
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def load_any_json(path):
    txt = read_text(path)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        rows = []
        for line in txt.splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
        return rows


def first(d, keys):
    for k in keys:
        v = d.get(k)
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip():
            return str(v).strip()
    return None


def text_of(d):
    txt = None
    for k in TEXT_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            txt = v
            break
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            txt = "\n".join(v)
            break
    rows = d.get("rows") or d.get("cells") or d.get("table")
    if isinstance(rows, list) and rows and all(isinstance(r, list) for r in rows):
        tab = "\n".join(" | ".join(str(c) for c in r) for r in rows)
        txt = (txt + "\n" + tab) if txt and tab not in txt else (txt or tab)
    cap = d.get("caption")
    if isinstance(cap, str) and cap.strip() and (not txt or cap not in txt):
        txt = (cap + "\n" + txt) if txt else cap
    return txt


# ---------------------------------------------------------------- loading
def find_case(inp):
    p = os.path.join(inp, "case.json")
    if os.path.isfile(p):
        return p
    for q in sorted(glob.glob(os.path.join(inp, "**", "*.json"), recursive=True)):
        try:
            d = load_any_json(q)
            if isinstance(d, dict) and "case_id" in d:
                return q
        except Exception:
            continue
    return None


def extract_questions(case):
    """Find the question list anywhere in the case (key name contains question/问题/query)."""
    found = []

    def item_q(i, it, key):
        if isinstance(it, str):
            return {"question_id": f"Q{i+1}", "question": it.strip(), "_id_synth": True}
        if isinstance(it, dict):
            qid = first(it, QID_KEYS)
            qt = first(it, QTEXT_KEYS)
            if not qt:
                return None
            q = {"question_id": qid or f"Q{i+1}", "question": qt}
            if not qid:
                q["_id_synth"] = True
            for sk in SUBQ_KEYS:
                v = it.get(sk)
                if isinstance(v, list) and v:
                    subs = []
                    for j, s in enumerate(v):
                        if isinstance(s, str):
                            subs.append({"part": chr(97 + j), "text": s})
                        elif isinstance(s, dict):
                            subs.append({"part": first(s, ("part", "id", "sub_id", "label")) or chr(97 + j),
                                         "text": first(s, QTEXT_KEYS) or json.dumps(s, ensure_ascii=False)})
                    q["sub_questions"] = subs
            extra = {k: v for k, v in it.items() if k not in QID_KEYS + QTEXT_KEYS + SUBQ_KEYS
                     and isinstance(v, (str, int, float, list)) and k not in ("answer", "answers", "reference")}
            if extra:
                q["meta"] = extra
            return q
        return None

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if SKIP_KEYS_RE.match(str(k)):
                    continue
                if QLIST_RE.search(str(k)) and isinstance(v, list) and v:
                    qs = [item_q(i, it, k) for i, it in enumerate(v)]
                    qs = [q for q in qs if q]
                    if qs:
                        found.append((path + "." + k, qs))
                        continue
                if QLIST_RE.search(str(k)) and isinstance(v, str) and len(v) > 4 and not found:
                    found.append((path + "." + k, [{"question_id": "Q1", "question": v.strip(), "_id_synth": True}]))
                    continue
                if isinstance(v, (dict, list)):
                    walk(v, path + "." + str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")

    walk(case, "")
    if not found:
        return [], None
    found.sort(key=lambda x: -len(x[1]))
    return found[0][1], found[0][0]


def is_question_list_key(k):
    return bool(QLIST_RE.search(str(k)))


def units_from_obj(obj, src):
    units = []

    def walk(o, path, sec):
        if isinstance(o, dict):
            # dict of id -> text
            if o and all(isinstance(v, str) for v in o.values()) and len(o) >= 3 and \
                    sum(1 for k in o if re.search(r"\d", str(k))) >= 0.8 * len(o) and \
                    sum(len(v) for v in o.values()) > 200:
                for k, v in o.items():
                    if v.strip():
                        units.append({"id": str(k), "text": v.strip(), "kind": "paragraph", "section": sec, "src": src})
                return
            txt = text_of(o)
            has_child_list = any(isinstance(v, list) and v and isinstance(v[0], dict) for v in o.values())
            if txt and not has_child_list and (first(o, ID_KEYS) or len(txt) > 40):
                units.append({"id": first(o, ID_KEYS) or path, "text": txt.strip(),
                              "kind": (first(o, KIND_KEYS) or "paragraph").lower(),
                              "section": first(o, SEC_KEYS) or sec, "src": src,
                              "label": o.get("label") if isinstance(o.get("label"), str) else None})
                return
            title = first(o, ("title", "heading", "name", "section_title", "section"))
            new_sec = title if (title and has_child_list and len(title) < 160) else sec
            for k, v in o.items():
                ks = str(k)
                if SKIP_KEYS_RE.match(ks) or is_question_list_key(ks) or MANIFEST_RE.search(ks) or \
                        ks in ("source", "metadata", "meta"):
                    continue
                if isinstance(v, (dict, list)):
                    walk(v, f"{path}.{ks}" if path else ks, new_sec)
        elif isinstance(o, list):
            if o and all(isinstance(x, str) for x in o) and sum(len(x) for x in o) > 300:
                for i, x in enumerate(o):
                    if x.strip():
                        units.append({"id": f"{path}[{i}]", "text": x.strip(), "kind": "paragraph", "section": sec,
                                      "src": src, "_id_synth": True})
                return
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]", sec)

    walk(obj, "", None)
    return units


PID_LINE = re.compile(r"^\s*[\[【(]?([A-Za-z]{0,6}\d{0,4}[-_]?[A-Za-z]{0,3}\d{1,4}[a-z]?)[\]】)]?\s*[:：.\-|]\s*(.*)$")


def units_from_text(path, src):
    txt = read_text(path)
    units, cur, sec = [], None, None
    for line in txt.splitlines():
        h = re.match(r"^\s*#{1,6}\s+(.*)$", line)
        if h:
            sec = h.group(1).strip()
            continue
        m = PID_LINE.match(line)
        if m and re.search(r"\d", m.group(1)) and re.search(r"[A-Za-z]", m.group(1)):
            cur = {"id": m.group(1), "text": m.group(2).strip(), "kind": "paragraph", "section": sec, "src": src}
            units.append(cur)
        elif cur is not None and line.strip():
            cur["text"] += "\n" + line.strip()
        elif not line.strip():
            cur = None if not units or units[-1].get("_blk") is None else cur
    if units:
        return units
    blocks = re.split(r"\n\s*\n", txt)
    ln = 1
    for b in blocks:
        if b.strip():
            units.append({"id": f"L{ln}", "text": b.strip(), "kind": "paragraph", "section": None, "src": src,
                          "_id_synth": True})
        ln += b.count("\n") + 2
    return units


def manifest_ids(case):
    ids = []

    def walk(o, under):
        if isinstance(o, dict):
            for k, v in o.items():
                if SKIP_KEYS_RE.match(str(k)) or is_question_list_key(k):
                    continue
                walk(v, under or bool(MANIFEST_RE.search(str(k))))
        elif isinstance(o, list):
            for v in o:
                if under and isinstance(v, str) and len(v) < 40:
                    ids.append(v)
                elif under and isinstance(v, dict):
                    i = first(v, ID_KEYS)
                    if i:
                        ids.append(i)
                else:
                    walk(v, under)

    walk(case, False)
    return ids


MISSING_REFS = []


def referenced_files(case, inp):
    refs = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if str(k) in ("output_contract",):
                    continue
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and re.search(r"\.(json|jsonl|md|txt|csv|tsv|xml|html)$", o, re.I) and len(o) < 300:
            for cand in (o, os.path.join(inp, o), os.path.join(inp, o.lstrip("/"))):
                if os.path.isfile(cand):
                    refs.append(os.path.abspath(cand))
                    break
            else:
                MISSING_REFS.append(o)
    walk(case)
    return refs


def section_role(sec):
    segs = [x for x in re.split(r"\s*>\s*", sec or "") if x.strip()]
    if len(segs) > 1:
        r = _role(segs[0])
        return r if r != "body" else _role(segs[-1])
    return _role(sec)


def _role(sec):
    s = (sec or "").lower()
    rules = [("abstract", r"abstract|摘要|highlights"), ("references", r"^references|bibliograph|参考文献"),
             ("back_matter", r"acknowledg|funding|author contribution|conflicts? of interest|competing|data availab|"
                             r"associated data|supplementary|supporting information"),
             ("limitations", r"limitation"), ("conclusion", r"conclusion|结论"),
             ("discussion", r"discussion|讨论"), ("results", r"result|结果|evaluation|analysis"),
             ("methods", r"method|material|experiment|preparation|synthes|procedure|setup|model|dataset|方法|实验"),
             ("introduction", r"introduction|background|related work|literature|引言|背景")]
    for role, rx in rules:
        if re.search(rx, s):
            return role
    return "body"


def cmd_prep(args):
    inp = INP
    for i, a in enumerate(args):
        if a == "--input":
            inp = args[i + 1]
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    jdump({"t0": t0}, wdir("t0.json"))
    warnings = []
    case_path = find_case(inp)
    case = {}
    if not case_path:
        warnings.append(f"input_error: no case.json under {inp}")
    else:
        try:
            case = load_any_json(case_path)
            if not isinstance(case, dict):
                warnings.append("input_error: case.json is not a JSON object")
                case = {"_raw": case}
        except Exception as e:
            warnings.append(f"input_error: case.json unreadable ({type(e).__name__}: {e})")
    src = case.get("source") if isinstance(case.get("source"), dict) else {}
    case_id = case.get("case_id") or (os.path.basename(os.path.dirname(case_path)) if case_path else "UNKNOWN")
    questions, qpath = extract_questions(case)
    if not questions:
        warnings.append("input_error: no question list found in the case")
    # material
    units = units_from_obj(case, "case.json") if case else []
    files = referenced_files(case, inp) if case else []
    others = []
    for p in sorted(glob.glob(os.path.join(inp, "**", "*"), recursive=True)):
        if not os.path.isfile(p) or (case_path and os.path.abspath(p) == os.path.abspath(case_path)):
            continue
        b = os.path.basename(p)
        if b in ("task.md",) or SKIP_FILE_RE.search(b):
            continue
        if re.search(r"\.(json|jsonl|md|txt|csv|xml|html)$", b, re.I) and p not in files:
            others.append(os.path.abspath(p))
    for m in MISSING_REFS:
        warnings.append(f"input_gap: material file named in the case is absent: {m}")
    loaded_files = []
    for p in files + (others if len(units) < 5 or files == [] else []):
        try:
            if re.search(r"\.(json|jsonl)$", p, re.I):
                obj = load_any_json(p)
                u = units_from_obj(obj, os.path.relpath(p, inp))
                if isinstance(obj, dict):
                    for k in ("paper_id", "material_version", "version"):
                        if k in obj and isinstance(obj[k], str):
                            src.setdefault("_file_" + k, obj[k])
            else:
                u = units_from_text(p, os.path.relpath(p, inp))
            if u:
                units.extend(u)
                loaded_files.append(os.path.relpath(p, inp))
        except Exception as e:
            warnings.append(f"input_error: material file {os.path.relpath(p, inp)} unreadable ({type(e).__name__})")
    # de-duplicate ids, keep first
    seen, paras = set(), []
    for u in units:
        if u["id"] in seen:
            continue
        seen.add(u["id"])
        u["text"] = re.sub(r"[ \t]+", " ", u["text"]).strip()
        paras.append(u)
    synth = sum(1 for u in paras if u.get("_id_synth"))
    if paras and synth == len(paras):
        warnings.append("paragraph ids are synthesized from positions (material has no paragraph ids)")
    exp = manifest_ids(case) if case else []
    missing = [i for i in exp if i not in seen]
    if exp and missing:
        warnings.append(f"input_gap: {len(missing)} of {len(exp)} manifest paragraph ids have no text in the material: "
                        + ", ".join(missing[:15]) + (" ..." if len(missing) > 15 else ""))
    if not paras:
        warnings.append("input_error: no paragraph text found in the material")
    for u in paras:
        u["role"] = section_role(u.get("section") or ("References" if "ref" in (u.get("kind") or "") else ""))
        if "ref" in (u.get("kind") or ""):
            u["role"] = "references"
    paper = case.get("paper") if isinstance(case.get("paper"), dict) else {}
    paper_id = (case.get("paper_id") or src.get("paper_id") or paper.get("paper_id") or src.get("_file_paper_id")
                or f"{case_id}-PAPER")
    material_version = case.get("material_version") or case.get("case_input_version") or \
        src.get("material_version") or src.get("_file_material_version") or case.get("version") or "unknown"
    # question parts
    for q in questions:
        if q.get("sub_questions"):
            q["parts"] = q["sub_questions"]
        else:
            q["parts"] = split_parts(q["question"])
    # chunks (body first, references excluded)
    body = [u for u in paras if u["role"] != "references"]
    refs = [u for u in paras if u["role"] == "references"]
    chunks, cur, size = [], [], 0
    for u in body:
        line = fmt_unit(u)
        if cur and size + len(line) > CHUNK_CHARS:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(u["id"])
        size += len(line)
    if cur:
        chunks.append(cur)
    index = {"version": VERSION, "case_id": case_id, "paper_id": paper_id, "material_version": material_version,
             "case_path": case_path, "question_path": qpath, "questions": questions,
             "paragraphs": paras, "chunks": chunks, "warnings": warnings, "material_files": loaded_files,
             "manifest_ids": exp, "missing_ids": missing,
             "output_contract": case.get("output_contract") if isinstance(case.get("output_contract"), dict) else {},
             "title": src.get("title") or case.get("title"), "doi": src.get("doi"),
             "task_instruction": case.get("task_instruction") or ""}
    jdump(index, wdir("index.json"))
    if not os.path.exists(wdir("read_log.json")):
        jdump({"read": [], "searches": []}, wdir("read_log.json"))
    # skeleton result so a cut-off run still leaves a contract-complete answer
    finalize(skeleton=True, quiet=True)
    print_digest(index, refs)


def split_parts(q):
    s = q.strip()
    pieces = [p.strip() for p in re.split(r"(?<=[？?；;])\s*", s) if p and p.strip()]
    merged = []
    for p in pieces:
        if merged and len(re.sub(r"\W", "", p)) < 6:
            merged[-1] += p
        else:
            merged.append(p)
    if not merged:
        merged = [s]
    return [{"part": chr(97 + i), "text": t} for i, t in enumerate(merged)]


SEG = 6000


def fmt_unit(u, seg=1):
    tag = u["id"]
    k = u.get("kind") or ""
    if k and k not in ("paragraph", "para"):
        tag += f" {k}"
    t = u["text"]
    nseg = (len(t) + SEG - 1) // SEG
    if nseg > 1:
        body = t[(seg - 1) * SEG: seg * SEG]
        more = f" [segment {seg}/{nseg}; next: litqa.py show {u['id']}@{seg + 1}]" if seg < nseg else f" [segment {seg}/{nseg}]"
        return f"[{tag}] {body}{more}\n"
    return f"[{tag}] {t}\n"


def print_digest(index, refs):
    q = index["questions"]
    paras = index["paragraphs"]
    print(f"litqa {VERSION} prep done in {now_s()} s")
    print(f"case_id={index['case_id']} paper_id={index['paper_id']} material_version={index['material_version']}")
    print(f"title: {index.get('title')}")
    print(f"material: {len(paras)} paragraphs ({len(refs)} reference entries) from {index['material_files'] or ['case.json']}")
    for w in index["warnings"]:
        print("WARNING " + w)
    print("\nQUESTIONS (answer every part; part letters are used in claims):")
    for x in q:
        print(f"- {x['question_id']}: {x['question']}")
        if len(x["parts"]) > 1:
            for p in x["parts"]:
                print(f"    ({p['part']}) {p['text']}")
    print("\nSECTION MAP (id range | role | section):")
    last, start, prev = None, None, None
    rows = []
    for u in paras:
        key = (u.get("section") or "-", u["role"])
        if key != last:
            if last:
                rows.append((start, prev, last))
            last, start = key, u["id"]
        prev = u["id"]
    if last:
        rows.append((start, prev, last))
    for a, b, (sec, role) in rows[:60]:
        print(f"  {a}..{b} | {role} | {str(sec)[:70]}")
    if len(rows) > 60:
        print(f"  ... {len(rows) - 60} more section rows")
    tabs = [u["id"] for u in paras if re.search(r"tab", u.get("kind") or "") or re.match(r"^\s*Table\s*\d", u["text"])]
    figs = [u["id"] for u in paras if re.search(r"fig|caption", u.get("kind") or "") or re.match(r"^\s*(Fig\.?|Figure)\s*\d", u["text"])]
    print(f"\ntables: {', '.join(tabs) or 'none'}\nfigure captions: {', '.join(figs) or 'none'}")
    # abstract/conclusion numbers not found in the body: candidate conflicts to check
    body_nums = set()
    for u in paras:
        if u["role"] not in ("abstract", "conclusion", "references"):
            body_nums.update(numbers_in(u["text"]))
    odd = []
    for u in paras:
        if u["role"] in ("abstract", "conclusion"):
            for m in NUM_RE.finditer(u["text"]):
                n = norm_num(m.group(0))
                if n not in body_nums and not re.fullmatch(r"\d{1,2}", m.group(0)):
                    ctx = u["text"][max(0, m.start() - 40): m.end() + 25].replace("\n", " ")
                    odd.append(f"{u['id']}: ...{ctx}...")
    if odd:
        print("\nCHECK (numbers in abstract/conclusion that never appear in the body; possible conflicts or "
              "rounding; verify before citing):")
        for o in odd[:10]:
            print("  " + o)
    ts = table_sanity(paras)
    if ts:
        print("\nCHECK (table arithmetic inconsistencies; report as conflicts if a question touches them):")
        for t in ts[:8]:
            print("  " + t)
    n = len(index["chunks"])
    print(f"\nREADING: {n} chunks of <= {CHUNK_CHARS} chars (references excluded). Read them in order with "
          f"`litqa.py read 1` ... `litqa.py read {n}` (one chunk per call).")
    print(f"skeleton result written: {OUT}/result.json (status partial until final)")


def smart_rx(pat):
    """ripgrep-style smart case: case-insensitive unless the pattern has an upper-case letter."""
    flags = 0 if re.search(r"[A-Z]", re.sub(r"\\[A-Za-z]", "", pat)) else re.I
    return re.compile(pat, flags)


def table_sanity(paras):
    """Cheap arithmetic checks on table text: F1 must lie between precision and recall (harmonic mean);
    percentage columns within 0-100. Returns human-readable findings."""
    out = []
    for u in paras:
        lines = [l for l in u["text"].splitlines() if "|" in l]
        if len(lines) < 2:
            continue
        head = [c.strip().lower() for c in lines[0].split("|")]
        def col(rx):
            for i, h in enumerate(head):
                if re.search(rx, h):
                    return i
            return None
        ip, ir, i_f = col(r"precision"), col(r"recall|sensitivity"), col(r"\bf1|f-?score|f-?measure")
        if None in (ip, ir, i_f):
            continue
        for l in lines[1:]:
            cells = [c.strip() for c in l.split("|")]
            off = len(head) - len(cells)  # merged leading cells: align from the right
            def val(i):
                j = i - off
                if j < 0 or j >= len(cells):
                    return None
                m = re.match(r"[-+]?\d*\.?\d+", cells[j].replace("−", "-"))
                return float(m.group(0)) if m else None
            P, R, F = val(ip), val(ir), val(i_f)
            if None in (P, R, F):
                continue
            if F > max(P, R) + 0.005 or F < min(P, R) - 0.005:
                out.append(f"{u['id']}: row '{cells[0] if off <= 0 else l[:40]}' has F1 {F} outside precision {P} / "
                           f"recall {R} (F1 is their harmonic mean)")
    return out


def logged(ids=None, search=None):
    log = jload(wdir("read_log.json"), {"read": [], "searches": []})
    if ids:
        s = set(log["read"])
        log["read"].extend(i for i in ids if i not in s)
    if search:
        log["searches"].append(search)
    jdump(log, wdir("read_log.json"))


def need_index():
    idx = jload(wdir("index.json"))
    if not idx:
        sys.exit("no index: run `litqa.py prep` first")
    return idx


def cmd_read(args):
    idx = need_index()
    a = int(args[0]) if args else 1
    b = int(args[1]) if len(args) > 1 else a
    by = {u["id"]: u for u in idx["paragraphs"]}
    out, ids = [], []
    for c in range(a, b + 1):
        if c < 1 or c > len(idx["chunks"]):
            continue
        part = [f"=== chunk {c}/{len(idx['chunks'])} ==="]
        sec = None
        for pid in idx["chunks"][c - 1]:
            u = by[pid]
            if u.get("section") != sec:
                sec = u.get("section")
                part.append(f"## {sec} [{u['role']}]")
            part.append(fmt_unit(u).rstrip())
            ids.append(pid)
        txt = "\n".join(part)
        if out and sum(len(x) for x in out) + len(txt) > 7200:
            print("(stopped before chunk %d to stay under the 8 KB tool-output cut; read it next)" % c)
            break
        out.append(txt)
    print("\n".join(out))
    logged(ids=ids)
    print(f"[read {len(ids)} paragraphs; t={now_s()} s]")


def cmd_show(args):
    idx = need_index()
    by = {u["id"]: u for u in idx["paragraphs"]}
    ids, total = [], 0
    for a in args:
        seg = 1
        if "@" in a:
            a, sg = a.rsplit("@", 1)
            seg = int(sg) if sg.isdigit() else 1
        u = by.get(a)
        if not u:
            cands = [k for k in by if k.lower().endswith(a.lower())]
            u = by.get(cands[0]) if len(cands) == 1 else None
        if not u:
            print(f"[{a}] NOT FOUND (no such paragraph id)")
            continue
        t = fmt_unit(u, seg)
        if total + len(t) > 7200:
            print("(output limit; show the rest in another call)")
            break
        print(f"## {u.get('section')} [{u['role']}]\n{t}")
        total += len(t)
        ids.append(u["id"])
    logged(ids=ids)


def cmd_grep(args):
    idx = need_index()
    mx = 25
    if "--max" in args:
        i = args.index("--max")
        mx = int(args[i + 1])
        args = args[:i] + args[i + 2:]
    pat = " ".join(args)
    try:
        rx = smart_rx(pat)
    except re.error as e:
        sys.exit(f"bad regex: {e}")
    hits = []
    for u in idx["paragraphs"]:
        for m in rx.finditer(u["text"]):
            s = max(0, m.start() - 110)
            hits.append((u["id"], u["role"], u["text"][s: m.end() + 110].replace("\n", " ")))
            break
    print(f"grep /{pat}/: {len(hits)} paragraphs match")
    tot = 0
    for h in hits[:mx]:
        line = f"[{h[0]} {h[1]}] ...{h[2]}..."
        tot += len(line)
        if tot > 7000:
            print("(truncated)")
            break
        print(line)
    logged(search={"pattern": pat, "hits": len(hits), "ids": [h[0] for h in hits[:50]]})


# ---------------------------------------------------------------- finalize
STATUS = ("answered", "partial", "insufficient_evidence", "input_error")
BASIS = {"measured": "reported", "reported": "reported", "author_interpretation": "reported", "author_claim": "reported",
         "cited_prior_work": "reported", "cited": "reported", "reader_inference": "inferred", "inferred": "inferred",
         "inference": "inferred", "calculation": "inferred", "derived": "inferred"}


def find_quote(qn, paras_norm, prefer):
    if prefer in paras_norm and qn and qn in paras_norm[prefer]:
        return prefer
    for pid, t in paras_norm.items():
        if qn and qn in t:
            return pid
    return None


def norm_keep_case(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("′", "'")
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def fuzzy_fix(quote, text):
    """Return the source span that best matches quote (similarity >= 0.86), widened to word boundaries; else None."""
    raw = norm_keep_case(text)
    tn, qn = raw.lower(), norm(quote)
    if len(tn) != len(raw) or not qn or len(qn) < 12:
        tn = norm(text)
        raw = tn
    sm = difflib.SequenceMatcher(None, tn, qn, autojunk=False)
    m = sm.find_longest_match(0, len(tn), 0, len(qn))
    if m.size < 8:
        return None
    start = max(0, m.a - m.b)
    best = (0.0, 0, 0)
    for st in range(max(0, start - 15), min(len(tn), start + 16)):
        for L in range(max(1, len(qn) - 8), len(qn) + 9, 2):
            r = difflib.SequenceMatcher(None, tn[st: st + L], qn, autojunk=False).ratio()
            if r > best[0]:
                best = (r, st, st + L)
    if best[0] < 0.86:
        return None
    st, en = best[1], min(len(raw), best[2])
    while st > 0 and raw[st - 1].isalnum():
        st -= 1
    while en < len(raw) and raw[en].isalnum():
        en += 1
    frag = raw[st:en].strip(" ,;")
    return frag or None


def load_drafts():
    files = sorted(glob.glob(wdir("ans_*.json"))) + ([wdir("answers.json")] if os.path.exists(wdir("answers.json")) else [])
    items, errs = [], []
    for f in files:
        try:
            d = jload(f, None)
            if d is None:
                raise ValueError("invalid JSON")
        except Exception as e:
            errs.append(f"{os.path.basename(f)}: {e}")
            continue
        if isinstance(d, dict) and isinstance(d.get("answers"), list):
            items.extend(d["answers"])
        elif isinstance(d, dict) and d.get("question_id"):
            items.append(d)
        elif isinstance(d, list):
            items.extend(x for x in d if isinstance(x, dict))
        else:
            errs.append(f"{os.path.basename(f)}: no question_id / answers[]")
    return items, errs


def finalize(skeleton=False, quiet=False, strict=False):
    idx = need_index()
    by = {u["id"]: u for u in idx["paragraphs"]}
    pn = {k: norm(u["text"]) for k, u in by.items()}
    log = jload(wdir("read_log.json"), {"read": [], "searches": []})
    drafts, derrs = ([], []) if skeleton else load_drafts()
    dmap = {}
    for d in drafts:
        qid = str(d.get("question_id") or "").strip()
        if qid:
            dmap[qid] = d
    qids = [q["question_id"] for q in idx["questions"]]
    # tolerate suffix ids (Q1 vs C01-Q1)
    for k in list(dmap):
        if k not in qids:
            c = [q for q in qids if q.endswith(k) or k.endswith(q) or re.sub(r"\D", "", q)[-2:] == re.sub(r"\D", "", k)[-2:]]
            if len(c) == 1 and c[0] not in dmap:
                dmap[c[0]] = dmap.pop(k)
    problems, fixes = [], []
    stats = {"claims": 0, "evidence": 0, "verbatim": 0, "id_repaired": 0, "quote_repaired": 0, "unverified": 0,
             "numbers_checked": 0, "numbers_untraced": 0, "absence_checks": 0}
    answers = []
    in_err = [w for w in idx["warnings"] if w.startswith("input_error")]
    for q in idx["questions"]:
        qid = q["question_id"]
        d = dmap.get(qid)
        if d is None:
            st = "input_error" if (in_err and not idx["paragraphs"]) else "partial"
            reason = ("material could not be read: " + "; ".join(in_err)) if st == "input_error" else \
                "not answered in this run (no draft answer was written before the run ended)"
            answers.append({"question_id": qid, "question": q["question"], "status": st,
                            "answer": "未作答 (not answered): " + reason, "conditions": [], "claims": [],
                            "unanswered_parts": [{"part": p["part"], "text": p["text"], "reason": reason} for p in q["parts"]],
                            "conflicts": []})
            if not skeleton and st != "input_error":
                problems.append(f"MISSING answer for {qid}")
            continue
        claims_out = []
        for ci, c in enumerate(d.get("claims") or []):
            if not isinstance(c, dict):
                continue
            stats["claims"] += 1
            basis = str(c.get("basis") or c.get("origin") or "").strip().lower()
            kind = str(c.get("kind") or "").strip().lower()
            if not basis and re.search(r"(未报告|未提供|未给出|没有报告|未见|未进行|未评估|not reported|not provided|no data)",
                                       str(c.get("text") or "")):
                basis = "reader_inference"
            kind = kind if kind in ("reported", "inferred") else BASIS.get(basis or kind, "reported")
            if basis in BASIS and BASIS[basis] == "inferred":
                kind = "inferred"
            ev_out = []
            for e in c.get("evidence") or []:
                if not isinstance(e, dict):
                    continue
                stats["evidence"] += 1
                pid = str(e.get("paragraph_id") or e.get("id") or "").strip()
                quote = str(e.get("quote") or "").strip().strip('"“”')
                quote = re.sub(r"^\.\.\.|\.\.\.$|^…|…$", "", quote).strip()
                rec = {"paper_id": idx["paper_id"], "paragraph_id": pid, "quote": quote}
                if pid not in by:
                    cands = [k for k in by if k.endswith(pid) and pid]
                    if len(cands) == 1:
                        rec["paragraph_id"] = pid = cands[0]
                qn = norm(quote)
                hit = find_quote(qn, pn, pid)
                if hit and hit == pid:
                    rec["verified"] = "verbatim"
                    stats["verbatim"] += 1
                elif hit:
                    fixes.append(f"{qid} claim {ci+1}: quote found in {hit}, not {pid or '(none)'}; id repaired")
                    rec["paragraph_id"], rec["verified"] = hit, "verbatim_id_repaired"
                    stats["id_repaired"] += 1
                else:
                    frag = fuzzy_fix(quote, by[pid]["text"]) if pid in by else None
                    if frag:
                        fixes.append(f"{qid} claim {ci+1}: quote normalised to the exact source text of {pid}")
                        rec["quote"], rec["verified"] = frag, "repaired_to_source"
                        stats["quote_repaired"] += 1
                    else:
                        rec["verified"] = "NOT_FOUND"
                        stats["unverified"] += 1
                        problems.append(f"FAILED {qid} claim {ci+1}: quote not in {pid or '(no id)'}: \"{quote[:90]}\"")
                if rec["paragraph_id"] in by:
                    rec["section"] = by[rec["paragraph_id"]].get("section")
                ev_out.append(rec)
            text = str(c.get("text") or c.get("claim") or "").strip()
            cl = {"claim_id": f"{qid}-C{len(claims_out)+1}", "part": str(c.get("part") or "").strip() or None,
                  "text": text, "kind": kind, "basis": basis or ("reader_inference" if kind == "inferred" else "measured"),
                  "evidence": ev_out}
            # number trace: numbers in a reported claim must occur in the cited paragraphs
            if kind == "reported" and ev_out:
                srcnums = set()
                for e in ev_out:
                    if e["paragraph_id"] in by:
                        srcnums.update(source_numbers(by[e["paragraph_id"]]["text"]))
                untr = []
                for n in numbers_in(text):
                    stats["numbers_checked"] += 1
                    if n not in srcnums and n.lstrip("-") not in srcnums:
                        untr.append(n)
                if untr:
                    stats["numbers_untraced"] += len(untr)
                    cl["untraced_numbers"] = untr
                    problems.append(f"NUMBER {cl['claim_id']}: {', '.join(untr)} not in cited paragraph(s) "
                                    f"{', '.join(e['paragraph_id'] for e in ev_out)}; cite the paragraph that states it, "
                                    f"or mark the claim basis reader_inference if you computed it")
                else:
                    qnums = set()
                    for e in ev_out:
                        qnums |= source_numbers(e.get("quote"))
                    weak = [n for n in dict.fromkeys(numbers_in(text))
                            if n not in qnums and n.lstrip("-") not in qnums and (("." in n) or len(n.lstrip("-")) >= 2)]
                    if weak:
                        stats["numbers_quote_missing"] = stats.get("numbers_quote_missing", 0) + len(weak)
                        problems.append(f"QUOTE {cl['claim_id']}: {', '.join(weak)} is in the cited paragraph but in no "
                                        f"quote; add an evidence item whose quote contains it (e.g. the table row)")
            if not ev_out and kind == "reported":
                problems.append(f"NOEVIDENCE {cl['claim_id']}: reported claim without evidence")
            claims_out.append(cl)
        # parts coverage
        unans = []
        for u in d.get("unanswered_parts") or []:
            if isinstance(u, dict):
                rec = {"part": u.get("part"), "text": u.get("text") or u.get("item") or u.get("what") or "",
                       "reason": u.get("reason") or ""}
                pat = u.get("searched") or u.get("search")
                if pat:
                    rec["searched"] = pat
                    try:
                        rx = smart_rx(pat)
                        hits = [k for k, x in by.items() if rx.search(x["text"]) and x["role"] != "references"]
                        rec["search_hits"] = hits[:12]
                        stats["absence_checks"] += 1
                    except re.error:
                        rec["search_hits"] = "invalid regex"
                unans.append(rec)
            elif isinstance(u, str) and u.strip():
                unans.append({"part": None, "text": u.strip(), "reason": ""})
        absences = []
        for a in d.get("not_reported") or []:
            if isinstance(a, dict):
                pat = a.get("searched") or a.get("search") or ""
                rec = {"part": a.get("part"), "item": a.get("item") or a.get("text") or "", "searched": pat}
                if pat:
                    try:
                        rx = smart_rx(pat)
                        hits = [k for k, x in by.items() if rx.search(x["text"]) and x["role"] != "references"]
                        rec["search_hits"] = hits[:12]
                        stats["absence_checks"] += 1
                    except re.error:
                        rec["search_hits"] = "invalid regex"
                absences.append(rec)
        covered = {c["part"] for c in claims_out if c.get("part")} | {u["part"] for u in unans if u.get("part")} | \
                  {a["part"] for a in absences if a.get("part")}
        missing_parts = [p for p in q["parts"] if p["part"] not in covered] if len(q["parts"]) > 1 else \
            ([] if claims_out or unans or absences else q["parts"])
        for p in missing_parts:
            problems.append(f"PART {qid}({p['part']}) has no claim, not_reported or unanswered_parts entry: {p['text'][:60]}")
        conflicts = []
        for cf in d.get("conflicts") or []:
            if not isinstance(cf, dict):
                continue
            rec = {"what": cf.get("what") or cf.get("item") or "", "resolution": cf.get("resolution") or cf.get("note") or ""}
            for side in ("a", "b"):
                s = cf.get(side) or {}
                if isinstance(s, dict):
                    pid, quote = str(s.get("paragraph_id") or ""), str(s.get("quote") or "")
                    hit = find_quote(norm(quote), pn, pid)
                    rec[side] = {"paragraph_id": hit or pid, "quote": quote,
                                 "verified": "verbatim" if hit else "NOT_FOUND"}
                    if not hit:
                        frag = fuzzy_fix(quote, by[pid]["text"]) if pid in by else None
                        if frag:
                            rec[side].update(quote=frag, verified="repaired_to_source")
                        else:
                            problems.append(f"FAILED {qid} conflict side {side}: quote not in {pid}")
            conflicts.append(rec)
        st = str(d.get("status") or "").strip()
        st = st if st in STATUS else ("answered" if claims_out else "insufficient_evidence")
        notes = []
        if st == "answered" and (unans or missing_parts):
            st, _ = "partial", notes.append("status lowered to partial: unanswered parts listed")
        if st == "answered" and any(e.get("verified") == "NOT_FOUND" for c in claims_out for e in c["evidence"]):
            st, _ = "partial", notes.append("status lowered to partial: an evidence quote could not be verified")
        if st in ("answered", "partial") and not claims_out:
            st = "insufficient_evidence"
        rec = {"question_id": qid, "question": q["question"], "status": st,
               "answer": str(d.get("answer") or "").strip(),
               "conditions": [str(x) for x in (d.get("conditions") or []) if str(x).strip()],
               "claims": claims_out, "unanswered_parts": unans, "not_reported": absences, "conflicts": conflicts}
        if notes:
            rec["status_note"] = "; ".join(notes)
        answers.append(rec)
    # extra drafts for unknown question ids
    for k in dmap:
        if k not in qids:
            problems.append(f"UNKNOWN question_id in drafts: {k} (valid: {', '.join(qids)})")
    for e in derrs:
        problems.append("DRAFT " + e)
    # coverage from the read log
    read = set(log.get("read") or [])
    secs = {}
    for u in idx["paragraphs"]:
        key = u.get("section") or "(no section)"
        s = secs.setdefault(key, {"section": key, "role": u["role"], "ids": [], "read": 0})
        s["ids"].append(u["id"])
        s["read"] += u["id"] in read
    sec_read, sec_part, sec_unread = [], [], []
    for s in secs.values():
        row = {"section": s["section"], "paragraphs": f"{s['ids'][0]}..{s['ids'][-1]}" if len(s["ids"]) > 1 else s["ids"][0],
               "read": s["read"], "total": len(s["ids"])}
        if s["read"] == len(s["ids"]):
            sec_read.append(row)
        elif s["read"]:
            sec_part.append(row)
        else:
            row["reason"] = ("bibliographic entries: not needed to answer; searched by keyword only" if s["role"] == "references"
                             else "back matter: not relevant to the questions" if s["role"] == "back_matter"
                             else "not read in full within the run budget; covered by keyword search only")
            sec_unread.append(row)
    nbody = sum(1 for u in idx["paragraphs"] if u["role"] != "references")
    rbody = sum(1 for u in idx["paragraphs"] if u["role"] != "references" and u["id"] in read)
    coverage = {"read_sections": sec_read, "partially_read_sections": sec_part, "unread_sections": sec_unread,
                "paragraphs_read": f"{rbody}/{nbody} non-reference paragraphs",
                "keyword_searches": [{"pattern": s.get("pattern"), "hits": s.get("hits")} for s in (log.get("searches") or [])][-30:],
                "method": "reading logged by litqa.py read/show; searches by litqa.py grep",
                "material_warnings": idx["warnings"]}
    sts = [a["status"] for a in answers]
    if not answers:
        overall = "input_error"
    elif all(s == "answered" for s in sts):
        overall = "answered"
    elif all(s == "input_error" for s in sts):
        overall = "input_error"
    elif all(s == "insufficient_evidence" for s in sts):
        overall = "insufficient_evidence"
    else:
        overall = "partial"
    if skeleton:
        overall = "input_error" if (in_err and not idx["paragraphs"]) else "partial"
    flat_claims, uncert = [], []
    for a in answers:
        for c in a["claims"]:
            flat_claims.append({"claim_id": c["claim_id"], "question_id": a["question_id"], "text": c["text"],
                                "kind": c["kind"], "basis": c["basis"], "source_id": idx["paper_id"],
                                "location": [e["paragraph_id"] for e in c["evidence"]], "evidence": c["evidence"]})
        for u in a["unanswered_parts"]:
            uncert.append({"type": "unanswered", "question_id": a["question_id"], "part": u.get("part"),
                           "item": u.get("text"), "reason": u.get("reason")})
        for n in a.get("not_reported") or []:
            uncert.append({"type": "not_reported", "question_id": a["question_id"], "part": n.get("part"),
                           "item": n.get("item"), "searched": n.get("searched"), "search_hits": n.get("search_hits")})
        for cf in a["conflicts"]:
            uncert.append({"type": "conflict", "question_id": a["question_id"], "item": cf.get("what"),
                           "a": cf.get("a"), "b": cf.get("b"), "resolution": cf.get("resolution")})
    for w in idx["warnings"]:
        uncert.append({"type": "material", "item": w})
    check = {"skill": "literature-qa", "version": VERSION, "elapsed_s": now_s(), "stats": stats,
             "problems": problems, "repairs": fixes}
    result = {"case_id": idx["case_id"], "paper_id": idx["paper_id"], "material_version": idx["material_version"],
              "status": overall, "answers": answers, "coverage": coverage,
              "result": {"answers": [{"question_id": a["question_id"], "status": a["status"], "answer": a["answer"]}
                                     for a in answers]},
              "claims": flat_claims, "uncertainties": uncert,
              "verification": {"evidence_items": stats["evidence"], "verbatim": stats["verbatim"],
                               "id_repaired": stats["id_repaired"], "quote_repaired": stats["quote_repaired"],
                               "unverified": stats["unverified"], "numbers_checked": stats["numbers_checked"],
                               "numbers_untraced": stats["numbers_untraced"], "absence_checks": stats["absence_checks"],
                               "open_problems": len(problems)},
              "provenance": {"skill": f"literature-qa {VERSION}", "material_files": idx["material_files"] or ["case.json"],
                             "source_title": idx.get("title"), "doi": idx.get("doi"),
                             "note": "answers use only the supplied material; quotes are verbatim and machine-checked"}}
    if skeleton:
        result["provenance"]["note"] = "skeleton written by litqa prep before answering; replaced by litqa final"
    # every output_contract key present
    for k in (idx.get("output_contract") or {}):
        if k not in result:
            kl = k.lower()
            if "uncert" in kl or "gap" in kl:
                result[k] = uncert
            elif "claim" in kl or "evidence" in kl:
                result[k] = flat_claims
            elif "cover" in kl or "scope" in kl:
                result[k] = coverage
            elif "answer" in kl or "result" in kl:
                result[k] = answers
            else:
                result[k] = idx.get(k) if idx.get(k) is not None else None
    os.makedirs(OUT, exist_ok=True)
    jdump(result, os.path.join(OUT, "result.json"))
    alt = os.path.join(os.path.dirname(os.path.abspath(OUT)), "answers.json")  # /app/answers.json (original contract path)
    try:
        jdump(result, alt)
    except Exception:
        alt = None
    jdump(check, os.path.join(OUT, "evidence_check.json"))
    if not skeleton:
        write_md(result, idx, check)
    if not quiet:
        print(f"litqa final: status={overall}; " + ", ".join(f"{a['question_id']}={a['status']}" for a in answers))
        print("evidence: %(evidence)d quotes, %(verbatim)d verbatim, %(id_repaired)d id-repaired, %(quote_repaired)d "
              "quote-repaired, %(unverified)d NOT FOUND; numbers %(numbers_checked)d checked, %(numbers_untraced)d "
              "untraced; absence searches %(absence_checks)d" % stats)
        print(f"coverage: {coverage['paragraphs_read']}")
        for f in fixes[:12]:
            print("repaired: " + f)
        for p in problems[:25]:
            print(p)
        if len(problems) > 25:
            print(f"... {len(problems) - 25} more problems in {OUT}/evidence_check.json")
        print("DONE" if not problems else f"FIX {len(problems)} problem(s) above, then run final again (max 2 loops)")
        print(f"[t={now_s()} s] wrote {OUT}/result.json, {OUT}/answers.md, {OUT}/evidence_check.json" + (f", {alt}" if alt else "") + " (result.json is the deliverable)")
    return problems


def write_md(result, idx, check):
    L = [f"# Literature QA: {idx.get('title') or result['paper_id']}", "",
         f"case_id `{result['case_id']}` | paper_id `{result['paper_id']}` | material_version `{result['material_version']}` "
         f"| overall status **{result['status']}** | literature-qa {VERSION}", ""]
    for a in result["answers"]:
        L += [f"## {a['question_id']} [{a['status']}]", "", f"**Q:** {a['question']}", "", f"**A:** {a['answer']}", ""]
        if a["conditions"]:
            L += ["**Conditions:** " + "; ".join(a["conditions"]), ""]
        for c in a["claims"]:
            ev = "; ".join(f"`{e['paragraph_id']}` \"{e['quote']}\" ({e.get('verified')})" for e in c["evidence"])
            L.append(f"- {c['claim_id']} ({c['kind']}/{c['basis']}{', part ' + c['part'] if c.get('part') else ''}): "
                     f"{c['text']} <- {ev or 'no evidence'}")
        for n in a.get("not_reported") or []:
            L.append(f"- not reported: {n.get('item')} (searched `{n.get('searched')}`; hits {n.get('search_hits')})")
        for u in a["unanswered_parts"]:
            L.append(f"- unanswered: {u.get('text')} - {u.get('reason')}")
        for cf in a["conflicts"]:
            L.append(f"- conflict: {cf.get('what')} | {cf.get('a')} vs {cf.get('b')} | {cf.get('resolution')}")
        L.append("")
    cv = result["coverage"]
    L += ["## Coverage", "", cv["paragraphs_read"], ""]
    for r in cv["unread_sections"]:
        L.append(f"- unread: {r['section']} ({r['paragraphs']}): {r['reason']}")
    L += ["", "## Verification", "", json.dumps(result["verification"], ensure_ascii=False), ""]
    if check["problems"]:
        L += ["Open problems:"] + [f"- {p}" for p in check["problems"]]
    with open(os.path.join(OUT, "answers.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "prep":
        cmd_prep(args)
    elif cmd == "read":
        cmd_read(args)
    elif cmd == "show":
        cmd_show(args)
    elif cmd == "grep":
        cmd_grep(args)
    elif cmd == "final":
        finalize(strict="--strict" in args)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
