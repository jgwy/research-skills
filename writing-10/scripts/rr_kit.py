#!/usr/bin/env python3
"""rr_kit: revision-and-response kit (stdlib only).

Turns a reviewer-comment summary plus a baseline manuscript into a revised manuscript, a point-by-point response
letter whose every location is computed from the revised text, a tracked-changes view, an evidence checklist and a
contract-complete result.json. The agent writes the decisions and edits (plan files); the kit applies and checks.

Commands (all paths default to the case layout; run `python3 rr_kit.py <cmd> --help` for options):
  init                 index /input, segment manuscript (units P01..) and comments (R1.2, sub-requests R1.2a..),
                       write /app/work/rr/*, a skeleton /app/output/result.json, print a compact overview
  show [manuscript|comments|units ID..]   print material with ids and line numbers (paged, < 7000 chars)
  build                merge /app/work/rr/plan_*.json, apply edits, render all outputs, run checks, write result.json
  check                same checks as build without rewriting outputs
"""
import difflib
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time

KIT_VERSION = "2.2.1"
KNOWN_KEYS = ("case_id", "deliverable", "preserved_facts", "evidence_map", "change_log")
INPUT = os.environ.get("RR_INPUT", "/input")
WORK = os.environ.get("RR_WORK", "/app/work/rr")
OUT = os.environ.get("RR_OUT", "/app/output")
T0_FILE = os.path.join(WORK, "t0.txt")

CJK = re.compile(r"[一-鿿]")
NUM = re.compile(r"(?<![A-Za-z_])[-+]?\d[\d,]*(?:\.\d+)?(?:e[-+]?\d+)?")
REQ_CUES_EN = re.compile(r"\b(please|should|must|need|needs|required?|clarify|provide|add|report|discuss|explain|"
                         r"compare|justify|include|cite|correct|remove|revise|consider|evaluate|deposit|describe|"
                         r"tone down|rephrase|specify|show|test|perform|state|why|how many|whether)\b", re.I)
REQ_CUES_ZH = re.compile(r"(请|建议|应|需要|需|补充|说明|解释|是否|讨论|比较|核对|修改|删除|增加|提供|给出|列出|明确|改为|"
                         r"阐述|论证|报告|引用|延长|压缩|统一|更正|？)")


def now_tag():
    try:
        t0 = float(open(T0_FILE).read().strip())
        return "t+%ds" % int(time.time() - t0)
    except Exception:
        return "t+?"


def elapsed():
    try:
        return time.time() - float(open(T0_FILE).read().strip())
    except Exception:
        return None


def clock_line():
    t = elapsed()
    if t is None:
        return "CLOCK t+? (run init first)"
    msg = "on track"
    if t > 720:
        msg = "FINISH NOW: run build with what you have (unanswered comments are listed as pending), then render; stop"
    elif t > 600:
        msg = "BUILD NOW: write the remaining reviewers in one short file each (60-100 words per answer) and build after each"
    elif t > 450:
        msg = "speed up: answers of 60-120 words; one reviewer per reply; build after each plan file"
    return "CLOCK t+%ds (cap 900 s): %s" % (int(t), msg)


def is_zh(text):
    cjk = len(CJK.findall(text))
    return cjk > 0.15 * max(1, len(re.findall(r"[A-Za-z]+", text)) + cjk)


def read(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def write(p, s):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def jdump(p, obj):
    write(p, json.dumps(obj, ensure_ascii=False, indent=2))


def jload(p, default=None):
    try:
        return json.loads(read(p))
    except FileNotFoundError:
        return default


# ---------------------------------------------------------------- case discovery
def load_case():
    p = os.path.join(INPUT, "case.json")
    if not os.path.exists(p):
        sys.exit("ERROR: %s not found" % p)
    return json.loads(read(p))


def text_files():
    files = []
    for root, _, names in os.walk(INPUT):
        for n in names:
            fp = os.path.join(root, n)
            rel = os.path.relpath(fp, INPUT)
            if n == "case.json" or rel == "task.md":
                continue
            files.append(rel)
    return sorted(files)


def classify(files, case):
    """Pick the manuscript file and the comments file."""
    declared = []
    for m in case.get("materials", []) or []:
        if isinstance(m, dict) and m.get("file"):
            declared.append((m["file"], json.dumps(m, ensure_ascii=False).lower()))
        elif isinstance(m, str):
            declared.append((m, m.lower()))
    cand = [f for f, _ in declared] + [f for f in files if f not in [d for d, _ in declared]]

    def score(f, kind):
        s = f.lower()
        desc = dict(declared).get(f, "")
        txt = s + " " + desc
        if kind == "ms":
            return sum(k in txt for k in ("manuscript", "baseline", "稿件", "draft", "paper", "article", "revised"))
        return sum(k in txt for k in ("review", "comment", "意见", "referee", "审稿", "decision"))

    ms = max(cand, key=lambda f: (score(f, "ms") - score(f, "rc"), -len(f)), default=None)
    rc = max([f for f in cand if f != ms], key=lambda f: (score(f, "rc") - score(f, "ms"), -len(f)), default=None)
    return ms, rc


def extract_text(rel):
    fp = os.path.join(INPUT, rel)
    low = rel.lower()
    if low.endswith(".pdf"):
        for cmd in (["pdftotext", "-layout", fp, "-"],):
            try:
                return subprocess.run(cmd, capture_output=True, text=True, timeout=50).stdout
            except Exception:
                pass
        try:
            import fitz  # noqa
            return "\n".join(pg.get_text() for pg in fitz.open(fp))
        except Exception:
            return ""
    if low.endswith(".docx"):
        try:
            return subprocess.run(["pandoc", fp, "-t", "markdown"], capture_output=True, text=True, timeout=50).stdout
        except Exception:
            try:
                import zipfile
                x = zipfile.ZipFile(fp).read("word/document.xml").decode("utf8", "replace")
                x = re.sub(r"</w:p>", "\n\n", x)
                return html.unescape(re.sub(r"<[^>]+>", "", x))
            except Exception:
                return ""
    if low.endswith(".json"):
        try:
            obj = json.loads(read(fp))
            return json.dumps(obj, ensure_ascii=False, indent=1)
        except Exception:
            return read(fp)
    return read(fp)


# ---------------------------------------------------------------- manuscript segmentation
HEAD = re.compile(r"^(#{1,6})\s+(.*)$")


def segment_manuscript(text):
    """Units = headings (H..) and paragraphs (P..). Each unit: id, kind, section, text, lines (1-based)."""
    lines = text.split("\n")
    units, buf, start, section = [], [], None, ""
    hcount = pcount = 0

    def flush(end):
        nonlocal buf, start, pcount
        if buf:
            pcount += 1
            units.append({"id": "P%02d" % pcount, "kind": "para", "section": section,
                          "text": "\n".join(buf), "line_start": start, "line_end": end})
        buf, start = [], None

    for i, ln in enumerate(lines, 1):
        m = HEAD.match(ln)
        if m:
            flush(i - 1)
            hcount += 1
            section = m.group(2).strip()
            units.append({"id": "H%02d" % hcount, "kind": "heading", "level": len(m.group(1)), "section": section,
                          "text": ln, "line_start": i, "line_end": i})
        elif ln.strip() == "":
            flush(i - 1)
        else:
            if start is None:
                start = i
            buf.append(ln)
    flush(len(lines))
    return units


def render_units(units):
    """Join units back to text and return (text, {unit_id: (line_start, line_end)})."""
    out, pos, line = [], {}, 1
    for k, u in enumerate(units):
        if k:
            out.append("")
            line += 1
        n = u["text"].count("\n") + 1
        pos[u["id"]] = (line, line + n - 1)
        out.append(u["text"])
        line += n
    return "\n".join(out) + "\n", pos


# ---------------------------------------------------------------- comment segmentation
REV_HEAD = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\*\*)?\s*(reviewer|referee|editor|associate editor|审稿人|评审人|编辑|审稿专家|"
                      r"评阅人)\s*[#:：]?\s*([0-9一二三四五六七八九十A-Za-z]*)", re.I)
ITEM = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?\s*(?:"
                  r"(?P<rid>(?:R|E|AE|Reviewer\s*)\d+)\s*[.\-_ ]\s*(?P<n1>\d+)"
                  r"|(?:comment|point|issue|意见|问题)\s*(?P<n2>[A-Z]{0,2}\d+)"
                  r"|(?P<n3>\d+)\s*[.)、．:：]"
                  r"|[（(](?P<n4>\d+)[)）]"
                  r"|(?P<n5>[①②③④⑤⑥⑦⑧⑨⑩]))\s*[.:：]?\s*(?:\*\*)?\s*[.:：]?\s*", re.I)
ZH_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
CIRC = "①②③④⑤⑥⑦⑧⑨⑩"
SUB_ENUM = re.compile(r"(?:\(([a-h]|i{1,3}|iv|v|vi{0,3}|\d)\)|（([a-h]|\d)）|(?<![A-Za-z])([a-h])\)|([①②③④⑤⑥⑦⑧⑨⑩]))")


ABBR = re.compile(r"\b(e\.g|i\.e|et al|etc|vs|Fig|Figs|Eq|Eqs|Ref|Refs|No|cf|approx|resp)\.", re.I)
STRONG_EN = re.compile(r"\b(please|should|must|needs? to|is required|are required|I (?:would )?(?:suggest|recommend)|"
                       r"(?:the )?authors (?:should|need|must|may want)|it would be (?:useful|helpful|better)|clarify|"
                       r"provide|report|discuss|explain|justify|compare|include|cite|correct|remove|deposit|add)\b", re.I)
STRONG_ZH = re.compile(r"(请|建议|应当|应该|需要|需|须|补充|说明|解释|核对|删除|增加|给出|列出|明确|改为|引用|延长|压缩|统一|更正)")


def split_sentences(t):
    t2 = ABBR.sub(lambda m: m.group(1) + "\u2024", t)
    parts = re.split(r"(?<=[.?!;])\s+|(?<=[。？！；])", t2)
    return [p.replace("\u2024", ".").strip() for p in parts if p and p.strip()]


def split_subrequests(text):
    """Floor split (the agent adds more): explicit (a)/(b)/(i)/① enumerations, else >= 2 sentences that each carry
    a request cue. Rationale-only sentences are not sub-requests."""
    marks = list(SUB_ENUM.finditer(text))
    if len(marks) >= 2:
        subs, pre = [], text[:marks[0].start()]
        for k, m in enumerate(marks):
            end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
            subs.append(text[m.start():end].strip(" ,;，；"))
        pre = re.sub(r"(?i)\b(please|and)\s*$|请\s*$", "", pre.strip()).strip()
        pre_req = [s for s in split_sentences(pre) if STRONG_EN.search(s) or STRONG_ZH.search(s)]
        return pre_req + subs
    sents = split_sentences(text)
    req = []
    for k, s in enumerate(sents):
        bare = re.sub(r"\"[^\"]*\"|“[^”]*”|「[^」]*」", "", s)
        if STRONG_EN.search(bare) or STRONG_ZH.search(bare):
            if len(s) < 25 and k > 0 and sents[k - 1] not in req:
                s = sents[k - 1] + " " + s
            req.append(s)
    if len(req) <= 1:
        return [text.strip()]
    return req


def segment_comments(text):
    lines = text.split("\n")
    comments, reviewer, rcount, ecount = [], None, 0, 0
    cur = None
    rev_items = {}

    def new_reviewer(kind, label):
        nonlocal rcount, ecount
        k = kind.lower()
        if k in ("editor", "associate editor", "编辑"):
            ecount += 1
            return "E%d" % ecount if ecount > 1 or True else "E"
        rcount += 1
        num = label
        if num and num.isdigit():
            return "R%s" % num
        if num and num in ZH_NUM:
            return "R%d" % ZH_NUM[num]
        return "R%d" % rcount

    for i, ln in enumerate(lines, 1):
        mh = REV_HEAD.match(ln)
        is_head = bool(mh) and (ln.lstrip().startswith("#") or len(ln.strip()) < 40 or ln.strip().endswith((":", "：")))
        if is_head:
            reviewer = new_reviewer(mh.group(1), mh.group(2))
            rev_items.setdefault(reviewer, 0)
            cur = None
            continue
        if ln.lstrip().startswith("#"):
            cur = None
            continue
        mi = ITEM.match(ln)
        if mi and ln.strip():
            if reviewer is None:
                reviewer = "R1"
                rev_items.setdefault(reviewer, 0)
            rid = mi.group("rid")
            if rid:
                rv = re.sub(r"(?i)reviewer\s*", "R", rid).upper()
                if rv != reviewer and not reviewer.startswith("E"):
                    reviewer = rv
                    rev_items.setdefault(reviewer, 0)
            rev_items[reviewer] += 1
            n = rev_items[reviewer]
            cur = {"id": "%s.%d" % (reviewer, n), "reviewer": reviewer, "label": ln[:mi.end()].strip(),
                   "text": ln[mi.end():].strip(), "line_start": i, "line_end": i}
            comments.append(cur)
        elif ln.strip():
            if cur is not None:
                cur["text"] += (" " if not is_zh(ln) else "") + ln.strip()
                cur["line_end"] = i
            elif reviewer is not None:
                rev_items[reviewer] += 1
                cur = {"id": "%s.%d" % (reviewer, rev_items[reviewer]), "reviewer": reviewer, "label": "",
                       "text": ln.strip(), "line_start": i, "line_end": i}
                comments.append(cur)
        else:
            if cur is not None and not cur["label"]:
                cur = None  # unlabeled paragraphs end at a blank line
    if not comments:  # fallback: paragraphs
        paras = [p for p in re.split(r"\n\s*\n", text) if p.strip() and not p.strip().startswith("#")]
        for k, p in enumerate(paras, 1):
            comments.append({"id": "R1.%d" % k, "reviewer": "R1", "label": "", "text": " ".join(p.split()),
                             "line_start": None, "line_end": None})
    for c in comments:
        subs = split_subrequests(c["text"])
        c["subs"] = []
        if len(subs) > 1:
            for k, s in enumerate(subs):
                c["subs"].append({"id": c["id"] + "abcdefghijklmnop"[k], "text": s})
    return comments


# ---------------------------------------------------------------- init
def cmd_init(args):
    os.makedirs(WORK, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)
    if not os.path.exists(T0_FILE):
        write(T0_FILE, str(time.time()))
    case = load_case()
    files = text_files()
    ms_rel, rc_rel = classify(files, case)
    ms_text = extract_text(ms_rel) if ms_rel else ""
    rc_text = extract_text(rc_rel) if rc_rel else ""
    extra = [f for f in files if f not in (ms_rel, rc_rel)]
    units = segment_manuscript(ms_text) if ms_text else []
    comments = segment_comments(rc_text) if rc_text else []
    lang = "zh" if is_zh(ms_text or rc_text or json.dumps(case, ensure_ascii=False)) else "en"
    instr = case.get("task_instruction", "")
    if re.search(r"英文回复|英文|in English|English", instr) and "中文" not in instr:
        letter_lang = "en"
    elif re.search(r"中文回复信|中文", instr) and lang == "zh":
        letter_lang = "zh"
    else:
        letter_lang = lang
    write(os.path.join(WORK, "baseline.md"), ms_text)
    write(os.path.join(WORK, "comments.md"), rc_text)
    jdump(os.path.join(WORK, "units.json"), units)
    jdump(os.path.join(WORK, "comments.json"), comments)
    meta = {"kit_version": KIT_VERSION, "manuscript_file": ms_rel, "comments_file": rc_rel, "other_files": extra,
            "manuscript_lang": lang, "letter_lang": letter_lang, "contract_keys": list((case.get("output_contract") or {}).keys())}
    jdump(os.path.join(WORK, "index.json"), meta)
    # anomalies the agent must handle
    anomalies = []
    if not ms_rel or not units:
        anomalies.append("NO MANUSCRIPT TEXT FOUND: revision cannot be applied; deliver response + checklist only, status partial")
    if not rc_rel or not comments:
        anomalies.append("NO REVIEWER COMMENTS FOUND")
    ver = re.findall(r"(?:version|版本|第\s*\d+\s*版|v\d+(?:\.\d+)?)[^\n]{0,30}", ms_text[:600], re.I)
    if ver:
        anomalies.append("manuscript declares version: %s (check comments refer to the same version)" % ver[0].strip())
    sec_refs = set(re.findall(r"(?:Table|Figure|Fig\.|Section|表|图|补充表|附表)\s*S?\d+[A-Za-z]?", rc_text))
    head_nums = set(re.findall(r"(?m)^#+\s*(\d+(?:\.\d+)*)", ms_text))

    def _present(r):
        if r.replace(" ", "") in ms_text.replace(" ", ""):
            return True
        m = re.match(r"Section\s*(\d+(?:\.\d+)*)", r)
        return bool(m and m.group(1) in head_nums)
    missing = sorted(r for r in sec_refs if not _present(r))
    if missing:
        anomalies.append("comments cite items NOT in the baseline text: %s -> say so in the response; human confirmation"
                         % ", ".join(missing))
    confirmed = [c["id"] for c in comments if re.search(
        r"(?i)(?:has|have) (?:now )?been (?:added|addressed|included|corrected)|is now (?:included|present)|"
        r"\u5df2(?:\u8865\u5145|\u5b8c\u6210|\u4fee\u6539|\u843d\u5b9e)|\u786e\u8ba4\u5df2", c.get("text", ""))]
    if confirmed:
        anomalies.append("comments state that something is already done: %s -> verify each in the baseline before "
                         "agreeing (quote the sentence in `basis`; if it is absent, say so politely and fix it now)"
                         % ", ".join(confirmed))
    meta["missing_refs"] = missing
    jdump(os.path.join(WORK, "index.json"), meta)
    write_result(case, meta, None, status="partial", note="skeleton written by init; build not yet run")
    # overview
    print("rr_kit %s init %s" % (KIT_VERSION, now_tag()))
    print("case_id: %s" % case.get("case_id"))
    print("contract keys: %s" % ", ".join(meta["contract_keys"]))
    print("manuscript: %s (%d units, lang=%s) | comments: %s (%d items) | other files: %s"
          % (ms_rel, len(units), lang, rc_rel, len(comments), ", ".join(extra) or "none"))
    print("letter language (from instruction/material): %s" % letter_lang)
    print("instruction: %s" % instr[:900])
    for a in anomalies:
        print("ANOMALY: " + a)
    unknown = [k for k in meta["contract_keys"] if k not in KNOWN_KEYS]
    if unknown:
        print("CONTRACT KEYS WITHOUT A KIT DEFAULT: %s -> write them in /app/work/rr/extra.json as {\"key\": content}"
              % ", ".join(unknown))
    print("comment ids: " + "  ".join("%s%s" % (c["id"], "[" + ",".join(s["id"][-1] for s in c["subs"]) + "]"
                                             if c["subs"] else "") for c in comments))
    print("next: python3 $KIT show comments ; python3 $KIT show manuscript ; then meta.json + /app/work/rr/revised.md (whole revised manuscript) and build")
    print(clock_line())


# ---------------------------------------------------------------- show
def page(text, n, size=6500):
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > size and cur:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    chunks.append(cur)
    n = max(1, min(n, len(chunks)))
    return chunks[n - 1] + ("(page %d/%d%s)" % (n, len(chunks), "; END" if n == len(chunks) else "; next: --page %d" % (n + 1)))


def cmd_show(args):
    what = args[0] if args else "comments"
    pg = 1
    if "--page" in args:
        pg = int(args[args.index("--page") + 1])
    if what == "comments":
        cs = jload(os.path.join(WORK, "comments.json"), [])
        lines = []
        for c in cs:
            lines.append("[%s] (src lines %s-%s) %s" % (c["id"], c["line_start"], c["line_end"], c["text"]))
            for s in c["subs"]:
                lines.append("    [%s] %s" % (s["id"], s["text"][:300]))
        print(page("\n".join(lines), pg))
    elif what == "manuscript":
        us = jload(os.path.join(WORK, "units.json"), [])
        lines = []
        for u in us:
            if u["kind"] == "heading":
                lines.append("%s L%d %s" % (u["id"], u["line_start"], u["text"]))
            else:
                lines.append("%s L%d-%d | %s" % (u["id"], u["line_start"], u["line_end"], u["text"]))
        print(page("\n".join(lines), pg))
    elif what == "units":
        us = {u["id"]: u for u in jload(os.path.join(WORK, "units.json"), [])}
        for i in args[1:]:
            u = us.get(i)
            print("%s [%s] %s" % (i, u["section"], u["text"]) if u else "%s: no such unit" % i)
    elif what == "edited":
        led = jload(os.path.join(WORK, "last_build.json"), {})
        us = {u["id"]: u for u in led.get("units_new", [])}
        lines = []
        for uid in led.get("edited_units", []):
            u = us.get(uid)
            if u:
                lines.append("%s [%s] %s" % (uid, ",".join(led["edited_units"][uid]), u["text"]))
        print(page("\n\n".join(lines) or "nothing edited (run build first)", pg))
    elif what == "revised":
        p = os.path.join(OUT, "revised_manuscript.md")
        print(page(read(p), pg) if os.path.exists(p) else "run build first")
    else:
        print("show comments|manuscript|units ID..|edited|revised [--page N]")
    print(clock_line())


# ---------------------------------------------------------------- plan merge and apply
def load_plan():
    entries, errors = [], []
    files = sorted(glob.glob(os.path.join(WORK, "plan_*.json")))
    for fp in files:
        try:
            obj = json.loads(read(fp))
        except Exception as e:
            errors.append("%s: invalid JSON (%s). Rewrite the file; inside strings use “ ” not ASCII quotes."
                          % (os.path.basename(fp), str(e)[:120]))
            continue
        if isinstance(obj, dict):
            obj = obj.get("entries") or obj.get("plan") or [obj]
        for e in obj:
            if isinstance(e, dict):
                e["_file"] = os.path.basename(fp)
                entries.append(e)
    # later entries with the same id replace earlier ones
    seen, merged = {}, []
    for e in entries:
        key = str(e.get("id"))
        if key in seen:
            merged[seen[key]] = e
        else:
            seen[key] = len(merged)
            merged.append(e)
    # free-text responses drafted in Markdown: /app/work/rr/responses_*.md, one "### <id>" heading per comment
    drafted = {}
    for fp in sorted(glob.glob(os.path.join(WORK, "responses_*.md"))):
        cur = None
        for line in read(fp).split("\n"):
            mh = re.match(r"^#{2,4}\s*(?:Comment\s+|意见\s*)?([A-Z]+\d*\.\d+|GEN\.\d+)\b", line.strip(), re.I)
            if mh:
                cur = mh.group(1).upper()
                drafted[cur] = []
            elif line.lstrip().startswith("#"):
                cur = None  # a reviewer/title heading ends the current answer
            elif cur:
                drafted[cur].append(line)
    for k in list(drafted):
        drafted[k] = "\n".join(drafted[k]).strip()
    for e in merged:
        d = drafted.get(str(e.get("id")).upper())
        if d and len(d) >= len(e.get("response") or ""):
            e["response"] = d
            e["_response_from"] = "responses_md"
    ids = {str(e.get("id")).upper() for e in merged}
    for k, v in drafted.items():
        if k not in ids and v:
            errors.append("responses_*.md has a section for %s but no plan entry (add it to a plan file with its decision)" % k)
    return merged, errors, files + sorted(glob.glob(os.path.join(WORK, "responses_*.md")))


def norm_ws(s):
    return re.sub(r"\s+", " ", s).strip()


def apply_edits(units, plan):
    """Apply every edit; return (new_units, edit_records, errors)."""
    units = [dict(u) for u in units]
    idx = {u["id"]: u for u in units}
    records, errors = [], []
    seq = 0
    for e in plan:
        for k, ed in enumerate(e.get("edits") or []):
            seq += 1
            eid = "%s-e%d" % (e.get("id"), k + 1)
            op = (ed.get("op") or "replace").lower()
            uid = ed.get("unit") or ed.get("after")
            rec = {"edit_id": eid, "comment": e.get("id"), "op": op, "unit": uid, "reason": ed.get("reason", ""),
                   "before": "", "after": "", "new_unit": None, "ok": False}
            u = idx.get(uid)
            if op == "replace_all" and u is None:
                u = units[0] if units else None
            if u is None and op == "replace" and ed.get("find"):
                hit = [x for x in units if x["text"].count(ed["find"]) == 1]
                if len(hit) == 1:
                    u = hit[0]
                    rec["unit"] = uid = u["id"]
                    rec["relocated"] = True
            if u is None:
                errors.append("%s: unit %r not found (use ids from `show manuscript`)" % (eid, uid))
                records.append(rec)
                continue
            if op == "replace_all":
                old, new = ed.get("find", ""), ed.get("with", "")
                hits = [x for x in units if old and old in x["text"]]
                if not hits:
                    errors.append("%s: replace_all 'find' text occurs nowhere" % eid)
                    records.append(rec)
                    continue
                for x in hits:
                    x["text"] = x["text"].replace(old, new)
                rec.update(before=old, after=new, ok=True, unit=hits[0]["id"], all_units=[x["id"] for x in hits])
                records.append(rec)
                continue
            if op == "replace":
                old, new = ed.get("find", ""), ed.get("with", "")
                if not old:
                    errors.append("%s: replace needs non-empty 'find' (exact text from %s)" % (eid, uid))
                    records.append(rec)
                    continue
                cnt = u["text"].count(old)
                if cnt == 1:
                    u["text"] = u["text"].replace(old, new)
                elif cnt > 1:
                    errors.append("%s: 'find' occurs %d times in %s; make it longer/unique" % (eid, cnt, uid))
                    records.append(rec)
                    continue
                else:
                    # whitespace-insensitive fallback
                    nt, no = norm_ws(u["text"]), norm_ws(old)
                    if nt.count(no) == 1:
                        u["text"] = nt.replace(no, new)
                    else:
                        hit = [x for x in units if x["text"].count(old) == 1]
                        if len(hit) == 1:  # right text, wrong unit id: relocate and warn
                            u = hit[0]
                            rec["unit"] = uid = u["id"]
                            rec["relocated"] = True
                            u["text"] = u["text"].replace(old, new)
                            rec.update(before=old, after=new, ok=True)
                            records.append(rec)
                            continue
                        hit = [x["id"] for x in units if old in x["text"]]
                        errors.append("%s: 'find' text not in %s%s. Copy it exactly from `show units %s`."
                                      % (eid, uid, (" (it is in %s)" % ",".join(hit)) if hit else "", uid))
                        records.append(rec)
                        continue
                rec.update(before=old, after=new, ok=True)
            elif op in ("append", "prepend"):
                t = ed.get("text", "").strip()
                sep = "" if is_zh(t) else " "
                u["text"] = (u["text"] + sep + t) if op == "append" else (t + sep + u["text"])
                rec.update(after=t, ok=True)
            elif op in ("insert_after", "insert_before", "new_section"):
                t = ed.get("text", "")
                new_units = []
                if op == "new_section" or ed.get("heading"):
                    h = ed.get("heading") or "## " + "New section"
                    if not h.lstrip().startswith("#"):
                        h = "## " + h
                    new_units.append({"id": uid + "+h%d" % seq, "kind": "heading", "section": h.lstrip("# ").strip(),
                                      "text": h})
                if t:
                    sec = new_units[0]["section"] if new_units else u["section"]
                    blocks = [b.strip() for b in re.split(r"\n\s*\n", t) if b.strip()]
                    for bi, b in enumerate(blocks):
                        if b.startswith("#") and "\n" in b:  # heading glued to its paragraph
                            h, rest = b.split("\n", 1)
                            blocks[bi:bi + 1] = [h.strip(), rest.strip()]
                    for bi, b in enumerate(blocks):
                        if HEAD.match(b):
                            sec = HEAD.match(b).group(2).strip()
                            new_units.append({"id": "%s+h%d.%d" % (uid, seq, bi), "kind": "heading", "section": sec, "text": b})
                        else:
                            new_units.append({"id": "%s+%d%s" % (uid, seq, "" if bi == len(blocks) - 1 else ".%d" % bi),
                                              "kind": "para", "section": sec, "text": b})
                pos = units.index(u)
                if op == "insert_before":
                    units[pos:pos] = new_units
                else:
                    # insert after the unit (and after earlier inserts already attached to it)
                    j = pos + 1
                    while j < len(units) and units[j]["id"].startswith(uid + "+"):
                        j += 1
                    units[j:j] = new_units
                for nu in new_units:
                    idx[nu["id"]] = nu
                rec.update(after=(ed.get("heading", "") + "\n" + t).strip(), new_unit=new_units[-1]["id"] if new_units else None,
                           ok=True)
            elif op == "delete":
                rec.update(before=u["text"], after="", ok=True)
                u["text"] = ""
            else:
                errors.append("%s: unknown op %r (replace|append|insert_after|insert_before|new_section|delete)" % (eid, op))
            records.append(rec)
    units = [u for u in units if u["text"].strip()]
    return units, records, errors


def anchor_of(text, words=14):
    t = norm_ws(re.sub(r"^#+\s*", "", text))
    if is_zh(t):
        return t[:40]
    return " ".join(t.split()[:words])


def locate(records, units_new, pos_new, units_old):
    """For each ok edit: revised-version location (unit id, section, lines, anchor quote)."""
    old_pos = {u["id"]: (u["line_start"], u["line_end"]) for u in units_old}
    by_id = {u["id"]: u for u in units_new}
    secmap, cur = {}, ""
    for u in units_new:
        if u["kind"] == "heading":
            cur = re.sub(r"^#+\s*", "", u["text"]).strip()
        secmap[u["id"]] = cur
    for r in records:
        if not r["ok"]:
            continue
        uid = r["new_unit"] or r["unit"]
        if uid not in by_id:  # deleted unit
            osec = next((u.get("section", "") for u in units_old if u["id"] == r["unit"]), "")
            r["loc"] = {"unit": r["unit"], "section": osec, "lines_revised": None, "lines_baseline": old_pos.get(r["unit"]),
                        "anchor": "(paragraph deleted)"}
            continue
        u = by_id[uid]
        txt = r["after"] if r["after"] else u["text"]
        anc = anchor_of(txt.split("\n")[-1] if r["new_unit"] else txt)
        if not anc or norm_ws(anc) not in norm_ws(u["text"]):
            anc = anchor_of(u["text"])
        r["loc"] = {"unit": uid, "section": secmap.get(uid, ""), "lines_revised": pos_new.get(uid),
                    "lines_baseline": old_pos.get(r["unit"]), "anchor": anc}
    return records


# ---------------------------------------------------------------- tracked changes
def word_diff(a, b):
    ta = re.findall(r"[一-鿿]|\w+|\s+|[^\w\s]", a)
    tb = re.findall(r"[一-鿿]|\w+|\s+|[^\w\s]", b)
    sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    md, ht = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        A, B = "".join(ta[i1:i2]), "".join(tb[j1:j2])
        if op == "equal":
            md.append(A)
            ht.append(html.escape(A))
        else:
            if A.strip():
                md.append("[-%s-]" % A)
                ht.append("<del>%s</del>" % html.escape(A))
            if B.strip():
                md.append("{+%s+}" % B)
                ht.append("<ins>%s</ins>" % html.escape(B))
            elif B:
                md.append(B)
                ht.append(B)
    return "".join(md), "".join(ht)


def tracked(units_old, units_new, records):
    old = {u["id"]: u["text"] for u in units_old}
    edited = {}
    for r in records:
        if r["ok"]:
            edited.setdefault(r["new_unit"] or r["unit"], []).append(r["edit_id"])
    md_parts, html_parts = [], []
    new_ids = {u["id"] for u in units_new}
    order = []
    for u in units_new:
        order.append(u)
    deleted = [u for u in units_old if u["id"] not in new_ids]
    for u in order:
        tag = ""
        if u["id"] in edited:
            tag = " <!-- %s -->" % ", ".join(edited[u["id"]])
        if u["id"] in old and old[u["id"]] != u["text"]:
            m, h = word_diff(old[u["id"]], u["text"])
        elif u["id"] not in old:
            m, h = "{+%s+}" % u["text"], "<ins>%s</ins>" % html.escape(u["text"])
        else:
            m, h = u["text"], html.escape(u["text"])
        md_parts.append(m + tag)
        html_parts.append("<p data-unit='%s'>%s%s</p>" % (u["id"], h, (" <small class='tag'>[%s]</small>" %
                                                                       ", ".join(edited[u["id"]])) if u["id"] in edited else ""))
    for u in deleted:
        md_parts.append("[-%s-] <!-- deleted %s -->" % (u["text"], u["id"]))
        html_parts.append("<p><del>%s</del></p>" % html.escape(u["text"]))
    return "\n\n".join(md_parts) + "\n", "\n".join(html_parts)


# ---------------------------------------------------------------- checks
OVERCLAIM = re.compile(r"(we (?:have )?(?:performed|conducted|carried out|ran|re-ran|repeated|synthesi[sz]ed|measured|"
                       r"collected) (?:new |additional |further )?(?:experiments?|analys[ie]s|measurements?|simulations?|"
                       r"tests?|data)|new (?:experiments?|results) (?:show|confirm|demonstrate)|has been accepted|"
                       r"additional experiments (?:show|confirm|were)|"
                       r"补做了|已补做|新增实验(?:表明|显示)|我们(?:已)?(?:补充|重新)(?:进行|开展)了(?:实验|分析|测量)|"
                       r"补充分析(?:表明|显示)|敏感性分析(?:表明|显示|结果显示)|已[^。；，]{0,8}(?:提交|获得?|通过)[^。；，]{0,4}(?:伦理|审查|批准|批件)|"
                       r"(?:并|已|我们)(?:对[^。；]{0,30})?进行了?(?:检验|分析|校正|调整)|经检验|"
                       r"(?:has|have) been (?:approved|deposited|submitted to)|approval was obtained|was approved by|"
                       r"we (?:have )?(?:deposited|tested|re-?analy[sz]ed|recomputed the model))", re.I)
RUDE = re.compile(r"(\bobviously\b|\bclearly (?:the reviewer|wrong)|\bthe reviewer is wrong\b|\bmisunderst|\birrelevant\b|"
                  r"\bnonsense\b|\bwe disagree strongly\b|\bfailed to (?:read|notice)\b|\bcareless\b|"
                  r"显然|审稿人(?:理解)?错误|毫无根据|没有仔细|不合理的要求)", re.I)
EMPTY_RESP = re.compile(r"^(thank(s| you)[^.]*\.?|we thank the reviewer[^.]*\.?|感谢[^。]*。?|谢谢[^。]*。?|done\.?|已修改。?|"
                        r"revised accordingly\.?)$", re.I)
LIT_CLAIM = re.compile(r"(?i)\b(?:previous|earlier|prior|other|several|many|most) (?:studies|works|reports|authors)\s+(?:have\s+)?"
                       r"(?:shown|found|reported|demonstrated|focused|used)|studies have (?:shown|found|reported)|"
                       r"\u6587\u732e\u591a|\u7814\u7a76\u8868\u660e|\u6709\u7814\u7a76(?:\u8868\u660e|\u53d1\u73b0|\u62a5\u9053)|"
                       r"\u73b0\u6709(?:\u6d89\u53ca[^\u3002]{0,20})?(?:\u6587\u732e|\u7814\u7a76)\u591a")
DECLARATION = re.compile(r"(?i)\b(?:the )?authors? declares? (?:that )?(?:there (?:is|are) )?no|no (?:competing|conflicts? of) interests?|"
                         r"will be (?:made )?(?:publicly )?(?:available|deposited|released|shared)|(?:is|are|has been) deposited|"
                         r"(?:approval|consent) was (?:obtained|granted|waived)|"
                         r"\u58f0\u660e\u4e0d\u5b58\u5728|\u65e0\u5229\u76ca\u51b2\u7a81|\u5c06(?:\u516c\u5f00|\u5171\u4eab|\u4e0a\u4f20)|\u5df2\u83b7(?:\u5f97)?(?:\u4f26\u7406|\u6279\u51c6)")
HEDGE = re.compile(r"(?i)\b(?:may|might|could|possibly|likely)\b|\u53ef\u80fd|\u6216\u8bb8|\u63a8\u6d4b")
REV_COMMENTARY = re.compile(r"(?i)\b(?:as (?:the )?reviewers? (?:requested|asked|suggested|noted|pointed out)|"
                            r"in response to (?:the )?(?:reviewer|referee|comment)|reviewer\s*#?\s*\d|referee\s*#?\s*\d|"
                            r"(?:in|for) this (?:revision|revised version|version)|(?:not yet|not) available in this version|"
                            r"revised (?:manuscript|version)|round[- ]\d review)\b|"
                            r"根据审稿(?:人|专家)?意见|按审稿人|审稿人\s*\d|本次(?:修改|修订|返修)|此次(?:修改|修订)|本轮(?:修改|修订|返修)|修改稿中")
PLACEHOLDER = re.compile(r"\[(?:AUTHOR|AUTHORS|TO BE|TBD|CITATION|REFERENCES? (?:TO|NEEDED)|作者|待|引用|文献)[^\]]*\]", re.I)
LINE_CLAIM = re.compile(r"(?:\blines?\s*\d+|第\s*\d+\s*行|\bpage\s*\d+|第\s*\d+\s*页)", re.I)


def numbers_in(t):
    out = set()
    for m in NUM.findall(t or ""):
        v = m.replace(",", "").lstrip("+")
        if re.fullmatch(r"-?\d+(\.\d+)?(e[-+]?\d+)?", v, re.I):
            out.add(v.lstrip("-"))
    return out


def run_checks(case, comments, units_old, plan, plan_errors, records, apply_errors, units_new, revised_text):
    errs, warns = list(plan_errors) + list(apply_errors), []
    ids = {c["id"] for c in comments}
    sub_ids = {s["id"] for c in comments for s in c["subs"]}
    covered = set()
    for e in plan:
        covered.add(str(e.get("id")))
        for x in e.get("covers") or []:
            covered.add(str(x))
    for c in comments:
        if c["id"] not in covered:
            errs.append("comment %s has no plan entry (\"%s...\")" % (c["id"], c["text"][:60]))
            continue
        e = next((x for x in plan if str(x.get("id")) == c["id"]), None)
        if c["subs"] and e is not None:
            subs = e.get("subrequests") or []
            have = {str(s.get("id")) for s in subs if isinstance(s, dict)}
            miss = [s["id"] for s in c["subs"] if s["id"] not in have and s["id"] not in covered]
            if miss:
                errs.append("%s: sub-requests %s have no 'subrequests' entry with their own decision" % (c["id"], ",".join(miss)))
    missing_refs = (jload(os.path.join(WORK, "index.json"), {}) or {}).get("missing_refs") or []
    cmap0 = {c["id"]: c for c in comments}
    pmap = {str(x.get("id")): x for x in plan}
    all_edit_ids = {r["edit_id"] for r in records if r["ok"]}
    for e in plan:
        eid = str(e.get("id"))
        ctext = (cmap0.get(eid) or {}).get("text", "").replace(" ", "")
        if (e.get("decision") or "").lower() == "decline" and any(m.replace(" ", "") in ctext for m in missing_refs):
            errs.append("%s: the comment refers to an item absent from the baseline; that is not a refusal: use "
                        "decision 'clarify' (tone clarify), say honestly it is not in the provided version, add a confirm item" % eid)
        cw = str(e.get("conflict_with") or "")
        for other in re.findall(r"[A-Z]+\d+\.\d+", cw):
            o = pmap.get(other)
            if o is None:
                warns.append("%s: conflict_with %s has no plan entry" % (eid, other))
            elif eid not in str(o.get("conflict_with") or ""):
                warns.append("%s: conflict with %s is one-way; set conflict_with on %s too and explain the same "
                             "compromise to both reviewers" % (eid, other, other))
        for sid in e.get("shared_edits") or []:
            if sid not in all_edit_ids:
                errs.append("%s: shared_edits names %s, which is not an applied edit id" % (eid, sid))
    for e in plan:
        eid = str(e.get("id"))
        if eid not in ids and not str(e.get("id", "")).upper().startswith("GEN"):
            warns.append("plan entry %s does not match a parsed comment id (ok only if init mis-split; then list the "
                         "parsed ids in 'covers')" % eid)
        dec = (e.get("decision") or "").lower()
        if dec not in ("accept", "partial", "decline", "clarify"):
            errs.append("%s: decision must be accept|partial|decline|clarify (got %r)" % (eid, dec))
        evs = str((e.get("evidence") or {}).get("status") or "").lower()
        if dec == "accept" and evs in ("not-available", "author-to-provide"):
            warns.append("%s: decision 'accept' while evidence is %s: if the reviewer's own request is met only by a "
                         "placeholder, the honest decision is 'partial'; keep 'accept' only when you fully did an "
                         "alternative the reviewer offered" % (eid, evs))
        resp = (e.get("response") or "").strip()
        if (len(resp) < 40 or EMPTY_RESP.match(resp)) and not e.get("_auto"):
            errs.append("%s: response is empty or a bare thank-you; state what was done, where, and why" % eid)
        ok_edits = [r for r in records if r["comment"] == e.get("id") and r["ok"]]
        if dec in ("accept", "partial") and not ok_edits and not e.get("no_edit_reason") and not e.get("shared_edits"):
            errs.append("%s: decision %s but no applied edit; add an edit or give 'no_edit_reason'" % (eid, dec))
        mv = re.search(r"(?i)revision exercise|we ask the authors|the authors (?:should|must|need to)|请作者|作者需", resp)
        if mv:
            warns.append("%s: response voice slips ('%s'): the letter is written by the authors to the editor; say what "
                         "you did and what is still to be supplied, in the first person" % (eid, mv.group(0)))
        c_ = next((x for x in comments if x["id"] == str(eid)), None)
        _base_txt = read(os.path.join(WORK, "baseline.md")) or ""
        if c_ and dec == "accept":
            absent = [q for q in re.findall(r"[\"“「]([^\"”」]{1,20})[\"”」]", c_["text"])
                      if q.strip() and q not in _base_txt and q.replace(" ", "") not in _base_txt.replace(" ", "")]
            if absent:
                warns.append("%s: the comment quotes '%s', which does not occur in the baseline; if its premise is that the "
                             "manuscript contains it, the decision is 'clarify' (say it does not occur), not 'accept'"
                             % (eid, absent[0]))
        if re.search(r"(?i)\b(?:rr_)?kit\b|plan_\w+\.json|脚本|工具实测", resp):
            errs.append("%s: response mentions the tooling ('%s'); the letter goes to the editor: say 'measured' or "
                        "state the fact without naming tools or files" % (eid, re.search(r"(?i)\b(?:rr_)?kit\b|plan_\w+\.json|脚本|工具实测", resp).group(0)))
        if RUDE.search(resp):
            warns.append("%s: tone: '%s' reads as dismissive; use clarify / polite-rebuttal wording"
                         % (eid, RUDE.search(resp).group(0)))
        if LINE_CLAIM.search(resp):
            warns.append("%s: response hand-writes '%s'; remove it, the kit appends verified locations"
                         % (eid, LINE_CLAIM.search(resp).group(0)))
        ev = e.get("evidence") or {}
        if isinstance(ev, dict) and ev.get("need") and ev.get("need") not in ("none", "无") and not ev.get("status"):
            errs.append("%s: evidence.need given without evidence.status" % eid)
        for s in e.get("subrequests") or []:
            if isinstance(s, dict) and (s.get("decision") or "").lower() not in ("accept", "partial", "decline", "clarify"):
                errs.append("%s/%s: sub-request decision missing or invalid" % (eid, s.get("id")))
    # overclaim and fabricated numbers in new text
    src_nums = numbers_in(read(os.path.join(WORK, "baseline.md"))) | numbers_in(read(os.path.join(WORK, "comments.md"))) \
        | numbers_in(json.dumps(case, ensure_ascii=False))
    for r in records:
        if r["ok"] and r["op"] == "replace" and r["before"] and len(r["before"]) <= 40 and r["before"] not in r["after"]:
            left = [u["id"] for u in units_new if r["before"] in u["text"]]
            if left:
                warns.append("%s: the replaced wording '%s' still appears in %s; if the comment asks for it everywhere, "
                             "use op replace_all" % (r["edit_id"], r["before"], ",".join(left[:5])))
    base_all = read(os.path.join(WORK, "baseline.md"))
    supp = re.compile(r"(?:Supplementary|Supplemental|Suppl\.)\s+(?:Table|Figure|Fig\.|Data|File|Material)s?\s*S?\d+|"
                      r"(?:补充|附)(?:表|图)\s*S?\d+|(?:Table|Figure|Fig\.)\s+S\d+", re.I)
    has_id = re.compile(r"S?\d+$")
    for r in records:
        if not r["ok"]:
            continue
        txt = PLACEHOLDER.sub("", r["after"])
        for m in supp.finditer(txt):
            item = m.group(0).strip()
            if item.replace(" ", "") not in base_all.replace(" ", ""):
                errs.append("%s: manuscript text refers to '%s', which does not exist in the material; keep it inside a "
                            "placeholder ([AUTHOR TO PROVIDE: Supplementary Table S1 ...]) instead of citing it as present"
                            % (r["edit_id"], item))
                break
    THROUGH = re.compile(r"(?i)throughout|everywhere|all occurrences|consistently|across the (?:whole )?manuscript|全文|通篇|统一|所有")
    for e in plan:
        if not THROUGH.search(e.get("response") or ""):
            continue
        for r in records:
            if r["ok"] and r["comment"] == e.get("id") and r["op"] == "replace" and r["before"] and len(r["before"]) <= 40 \
                    and r["before"] not in r["after"]:
                left = [u["id"] for u in units_new if r["before"] in u["text"]]
                if left:
                    errs.append("%s: the response claims a change throughout, but '%s' still appears in %s; use replace_all "
                                "or drop the claim" % (e.get("id"), r["before"], ",".join(left[:5])))
    # "use X instead of Y" style notation requests: Y must be gone from the revised text
    for e in plan:
        c = next((x for x in comments if x["id"] == str(e.get("id"))), None)
        if not c or (e.get("decision") or "").lower() not in ("accept", "partial"):
            continue
        for m in re.finditer(r"(?i)use\s+[\"“]?(.+?)[\"”]?\s+instead of\s+[\"“]?([^\s,.;\"”]+)|"
                             r"[\"“]([^\"”]{1,12})[\"”]\s+should be (?:written|replaced|given) as", c["text"]):
            y = (m.group(2) or m.group(3) or "").strip()
            if not y or y.lower() in ("the", "a", "an"):
                continue
            pat = (r"(?<=\d)\s?%s(?![\w°²³⁻])" % re.escape(y)) if len(y) <= 2 else (r"(?<![\w])%s(?![\w²³⁻])" % re.escape(y))
            left = [u["id"] for u in units_new if u["kind"] == "para" and re.search(pat, u["text"])]
            if left:
                errs.append("%s: the comment asks to replace '%s', but it still occurs in %s; use replace_all for each "
                            "variant" % (e.get("id"), y, ",".join(left[:6])))
    # figures a rebutted comment relies on must not reappear as concessions elsewhere
    for e in plan:
        if (e.get("decision") or "").lower() not in ("clarify", "decline") and \
                (e.get("tone") or "").lower() not in ("clarify", "polite-rebuttal", "appeal"):
            continue
        c = next((x for x in comments if x["id"] == str(e.get("id"))), None)
        if not c:
            continue
        terms = {t for t in re.findall(r"[A-Za-z][A-Za-z0-9.₂]{1,}", c["text"]) if re.search(r"[A-Z0-9₂]", t[1:]) or t.isupper()}
        nums_c = {n for n in numbers_in(c["text"]) if not re.fullmatch(r"\d", n)}
        for r in records:
            if not r["ok"] or r["comment"] == e.get("id"):
                continue
            for sent in re.split(r"(?<=[.!?。；;])\s*", PLACEHOLDER.sub("", r["after"])):
                if sent.strip() and norm_ws(sent) in norm_ws(r.get("before") or ""):
                    continue
                if any(t in sent for t in terms) and any(re.search(r"(?<![\d.])%s(?!\d)" % re.escape(n), sent) for n in nums_c):
                    warns.append("%s: you rebut/clarify %s, but new text from %s ('%s') restates its figures; make sure "
                                 "it does not concede the rebutted premise" % (r["edit_id"], e.get("id"), r["comment"], sent[:80]))
                    break
        own = sorted(n for n in numbers_in(c["text"]) - numbers_in(base_all) if not re.fullmatch(r"\d", n))
        for n in own:
            hits = [u["id"] for u in units_new if re.search(r"(?<![\d.])%s(?![\d])" % re.escape(n), u["text"])]
            if hits:
                warns.append("%s: you rebut/clarify this comment, but its figure %s (not in the baseline) now appears in %s; "
                             "check that section does not concede the rebutted premise" % (e.get("id"), n, ",".join(hits[:4])))
    heading_nums = set()
    for u in units_new:
        if u["kind"] == "heading":
            heading_nums |= set(re.findall(r"\d+(?:\.\d+)*", u["text"]))
    for r in records:
        if not r["ok"]:
            continue
        if r.get("relocated"):
            warns.append("%s: 'find' text was in %s, not the unit you named; applied there (fix the unit id)" % (r["edit_id"], r["unit"]))
        txt = PLACEHOLDER.sub("", r["after"])
        m = OVERCLAIM.search(txt)
        if m and m.group(0) in base_all:
            m = None  # the baseline itself states it
        for sent in re.split(r"(?<=[.!?\u3002\uff01\uff1f])\s*", r.get("after") or ""):
            ml = LIT_CLAIM.search(sent)
            if ml and sent.strip() and ml.group(0).lower() not in base_all.lower() and not HEDGE.search(sent):
                warns.append("%s: new sentence states what the literature shows ('%s') without a source in the material; "
                             "hedge it as a question for the authors, or leave only the citation placeholder naming the "
                             "needed literature" % (r["edit_id"], ml.group(0)))
                break
        for sent in re.split(r"(?<=[.!?\u3002\uff01\uff1f])\s*", txt):
            md_ = DECLARATION.search(sent)
            if md_ and md_.group(0).lower() not in base_all.lower():
                errs.append("%s: new declaration or promise not in the material ('%s'); write it as a placeholder "
                            "[AUTHOR TO PROVIDE: ...] naming what the authors must state, or leave it out"
                            % (r["edit_id"], md_.group(0)))
                break
        mc = REV_COMMENTARY.search(re.sub(r"(?im)^.*(?:manuscript version|稿件版本|版本[:：]).*$", "", txt))
        if mc and mc.group(0) not in base_all:
            errs.append("%s: revision commentary inside the manuscript ('%s'); the paper must read as a paper: move "
                        "this to the response letter, or write the gap as a placeholder/limitation without "
                        "mentioning the review or the revision" % (r["edit_id"], mc.group(0)))
        if m:
            errs.append("%s: new manuscript text claims work not in the material ('%s'); write it as a placeholder "
                        "[AUTHOR TO PROVIDE: ...] or a limitation" % (r["edit_id"], m.group(0)))
        txt_n = re.sub(r"(?m)^#+\s*[\d.]+", "", txt)
        txt_n = re.sub(r"(?:§|Section\s+|Sections\s+|第\s*)[\d.]+|[\d.]+\s*节|\b[A-Z]{1,3}-?\d{1,3}\b|【[^】]{0,12}】", "", txt_n)
        new_nums = sorted(n for n in numbers_in(txt_n) - src_nums - heading_nums if not re.fullmatch(r"[0-9]", n))
        if new_nums:
            warns.append("%s: numbers not found in the material: %s (fabricated data? section numbers are fine)"
                         % (r["edit_id"], ", ".join(new_nums[:6])))
    cite_marks = re.compile(r"\[\d+(?:[,\u2013\-]\s*\d+)*\]|et al\.|\(\s*[A-Z][A-Za-z-]+[^()]{0,40}\d{4}[a-z]?\s*\)|\[\u5f15\u7528|\u6587\u732e\s*\[")
    for e in plan:
        pc, ps = e.get("prior_commitment") or "", str(e.get("prior_status") or "").lower()
        if pc and ps.startswith("present") and re.search(r"(?i)literature|reference|citation|cite|\u6587\u732e|\u5f15\u7528", pc) \
                and not cite_marks.search(base_all):
            errs.append("%s: prior_status 'present' but the baseline shows no citation marker; quote the fulfilling text in "
                        "`basis` or set prior_status 'missing'" % e.get("id"))
        elif pc and ps.startswith("present") and e.get("basis") and PLACEHOLDER.sub("", e["basis"]).strip() not in base_all:
            errs.append("%s: prior_status 'present' but the basis quote is not in the baseline; quote the baseline "
                        "sentence that fulfils the promise, or set prior_status 'missing'" % e.get("id"))
    for e in plan:
        m = OVERCLAIM.search(PLACEHOLDER.sub("", e.get("response") or ""))
        if m and (e.get("evidence") or {}).get("status") not in ("in-baseline", "available"):
            errs.append("%s: response claims new work ('%s') that the material does not contain" % (e.get("id"), m.group(0)))
    # near-duplicate sentences introduced by edits (conflicting "shorten" vs "expand" comments make this common)
    sent_split = lambda t: [x.strip() for x in re.split(r"(?<=[.!?。！？；;])\s*", t) if len(x.strip()) > 12]
    rv_norm = norm_ws(revised_text)
    # only baseline sentences that survive unchanged in the revised text can be repeated by new text
    all_sents = [(u["id"], x) for u in units_old if u["kind"] == "para" for x in sent_split(u["text"])
                 if norm_ws(x) in rv_norm]
    for r in records:
        if not r["ok"] or not r["after"]:
            continue
        before_n = norm_ws(r.get("before") or "")
        for ns in sent_split(PLACEHOLDER.sub("", r["after"])):
            if before_n and norm_ws(ns) in before_n:
                continue  # the sentence was already in this paragraph (full-draft mode replaces whole paragraphs)
            for uid, x in all_sents:
                if x == ns or ns in x or uid == r["unit"]:
                    continue
                if difflib.SequenceMatcher(None, ns, x).ratio() > 0.72:
                    warns.append("%s: new sentence repeats existing text in %s ('%s'); merge or delete one"
                                 % (r["edit_id"], uid, x[:50]))
                    break
    # preserved facts: baseline numbers missing from the revised text must be explained by an edit
    base_nums = numbers_in(read(os.path.join(WORK, "baseline.md")))
    rev_nums = numbers_in(revised_text)
    gone = sorted(base_nums - rev_nums)
    explained = set()
    for r in records:
        if r["ok"]:
            explained |= numbers_in(r["before"])
    unexplained = [n for n in gone if n not in explained]
    if unexplained:
        warns.append("baseline numbers no longer in the revised text without a 'find' that removed them: %s"
                     % ", ".join(unexplained[:10]))
    return errs, warns, {"baseline_numbers": len(base_nums), "removed_by_edit": sorted(set(gone) & explained),
                         "unexplained_removed": unexplained}


# ---------------------------------------------------------------- rendering
L = {
    "en": {"title": "Response to Reviewers", "comment": "Comment", "response": "Response", "changes": "Changes in the revised manuscript",
           "nochange": "No change to the manuscript", "decision": "Decision", "section": "Section", "lines": "lines",
           "para": "paragraph", "dec": {"accept": "Accepted", "partial": "Partially accepted", "decline": "Not accepted (reasoned)",
                                        "clarify": "Clarified"},
           "sub": "Sub-requests", "evidence": "Evidence status", "human": "For author confirmation",
           "intro": "We thank the editor and the reviewers for their careful reading. Below we respond point by point. "
                    "Comments are quoted in italics; every location refers to the revised manuscript (revised_manuscript.md), "
                    "and each change is also marked in revised_manuscript_tracked.md.",
           "summary": "Summary of changes"},
    "zh": {"title": "审稿意见逐条回复", "comment": "意见", "response": "回复", "changes": "修订稿中的修改", "nochange": "稿件未作修改",
           "decision": "处理决定", "section": "章节", "lines": "行", "para": "段",
           "dec": {"accept": "采纳", "partial": "部分采纳", "decline": "未采纳（附理由）", "clarify": "澄清说明"},
           "sub": "子要求", "evidence": "证据状态", "human": "待作者确认",
           "intro": "感谢编辑和各位审稿专家的细致审阅。以下逐条回复；意见原文以引用格式列出，所有位置均指修订稿"
                    "（revised_manuscript.md）中的章节与行号，修改处同时在 revised_manuscript_tracked.md 中标出。",
           "summary": "修改汇总"},
}


def loc_line(r, lang):
    t = L[lang]
    lo = r.get("loc") or {}
    ln = lo.get("lines_revised")
    lines = ("lines %d–%d" % (ln[0], ln[1]) if ln and ln[0] != ln[1] else "line %d" % ln[0]) if ln else ""
    ob = lo.get("lines_baseline")
    base = ""
    if ob and r["op"] not in ("insert_after", "insert_before", "new_section"):
        base = (" [baseline line %d]" % ob[0]) if lang == "en" else ("［基线第 %d 行］" % ob[0])
    elif ob:
        base = (" [new text after baseline line %d]" % ob[1]) if lang == "en" else ("［新增，位于基线第 %d 行之后］" % ob[1])
    if lang == "zh":
        lines = ("第 %d–%d 行" % (ln[0], ln[1]) if ln and ln[0] != ln[1] else "第 %d 行" % ln[0]) if ln else ""
        return "修订稿%s“%s”，%s%s：“%s…”" % (t["section"], lo.get("section", ""), lines, base, lo.get("anchor", ""))
    return "Revised manuscript, %s \"%s\", %s%s: \"%s...\"" % (t["section"], lo.get("section", ""), lines, base, lo.get("anchor", ""))


def section_lengths(units):
    """Length of each top-level (## or numbered) section: characters for Chinese, words otherwise."""
    out, cur = {}, None
    for u in units:
        if u["kind"] == "heading":
            lvl = len(re.match(r"^#*", u["text"]).group(0))
            if lvl == 2:
                cur = re.sub(r"^[\d.\s]+", "", re.sub(r"^#+\s*", "", u["text"])).strip()
            elif lvl == 1:
                cur = None
            continue
        if cur is None:
            continue
        t = u["text"]
        n = len(CJK.findall(t)) if is_zh(t) else len(t.split())
        out[cur] = out.get(cur, 0) + n
    return out


LEN_CLAIM = re.compile(r"(压缩|缩短|精简|删减|篇幅(?:未|没有)?(?:增加|变长)|不超过原|总篇幅与基线相近|净长度|"
                       r"shorten|shorter|condensed|compressed|net length|did not grow|does not grow|no longer than|"
                       r"length (?:is|was) (?:unchanged|kept|reduced))", re.I)


def render_letter(case, comments, plan, records, lang, meta_extra):
    t = L[lang]
    cmap = {c["id"]: c for c in comments}
    out = ["# %s" % t["title"], ""]
    title = meta_extra.get("manuscript_title") or (case.get("source") or {}).get("title") or ""
    if title:
        out += ["**%s**: %s" % ("Manuscript" if lang == "en" else "稿件", title), ""]
    out += [meta_extra.get("letter_opening") or t["intro"], ""]
    # summary table
    out += ["## " + t["summary"], "", "| %s | %s | %s |" % (t["comment"], t["decision"], t["changes"]), "|---|---|---|"]
    for e in plan:
        rs = [r for r in records if r["ok"] and (r["comment"] == e.get("id") or r["edit_id"] in (e.get("shared_edits") or []))]
        locs = "; ".join(sorted(x for x in {"%s %s" % (_short(r["loc"].get("section") or "", 24), (("L%d" % r["loc"]["lines_revised"][0]) if r["loc"]["lines_revised"][0] == r["loc"]["lines_revised"][1] else ("L%d-%d" % tuple(r["loc"]["lines_revised"]))) if r["loc"].get("lines_revised") else "")
                                 for r in rs} if x.strip())) or "—"
        out.append("| %s | %s | %s |" % (e.get("id"), t["dec"].get((e.get("decision") or "").lower(), e.get("decision")), locs))
    out.append("")
    cur_rev = None
    for e in plan:
        eid = str(e.get("id"))
        c = cmap.get(eid)
        rev = (c or {}).get("reviewer") or eid.split(".")[0]
        if rev != cur_rev:
            cur_rev = rev
            if not c:
                label = "General and editorial changes" if lang == "en" else "整体性与编辑性修改"
            elif lang == "en":
                label = ("Editor" if rev.startswith("E") else "Reviewer %s" % rev[1:])
            else:
                label = ("编辑" if rev.startswith("E") else "审稿人 %s" % rev[1:])
            out += ["## " + label, ""]
        if not c and eid.upper().startswith("GEN"):
            out.append("### %s %s" % ("Additional change" if lang == "en" else "其他修改", eid.split(".")[-1]))
        else:
            out.append("### %s %s" % (t["comment"], eid))
        if c:
            out.append("> %s *%s*" % ("Comment (as summarised in the review materials):" if lang == "en" else "意见（审稿意见摘要）：", c["text"]))
        out.append("")
        out.append("**%s:** %s" % (t["decision"], t["dec"].get((e.get("decision") or "").lower(), e.get("decision"))))
        out.append("")
        resp_txt = (e.get("response") or "").strip()
        out.append("**%s:**%s%s" % (t["response"], "\n\n" if "\n" in resp_txt else " ", resp_txt))
        subs = e.get("subrequests") or []
        if subs:
            out += ["", "**%s:**" % t["sub"]]
            for s in subs:
                if isinstance(s, dict):
                    out.append("- (%s) %s — %s" % (s.get("id"), t["dec"].get((s.get("decision") or "").lower(), s.get("decision")),
                                                  s.get("action", "")))
        rs = [r for r in records if r["comment"] == e.get("id") and r["ok"]]
        shared = [r for r in records if r["ok"] and r["edit_id"] in (e.get("shared_edits") or [])]
        out += ["", "**%s:**" % t["changes"]]
        for r in shared:
            out.append("- [%s, %s %s] %s" % (r["edit_id"], "shared with" if lang == "en" else "与", r["comment"] if lang == "en" else r["comment"] + " 共用", loc_line(r, lang)))
        if shared and not rs:
            pass
        elif rs:
            for r in rs:
                out.append("- [%s] %s" % (r["edit_id"], loc_line(r, lang)))
        else:
            stop = "。" if lang == "zh" else "."
            out.append("- %s%s" % (t["nochange"], ((": " if lang == "en" else "：") + e["no_edit_reason"]) if e.get("no_edit_reason") else stop))
        ev = e.get("evidence") or {}
        if isinstance(ev, dict) and ev.get("need") and ev.get("need") not in ("none", "无"):
            out.append("- %s: %s — %s%s" % (t["evidence"], ev.get("need"), ev.get("status", ""),
                                             (" (" + ev.get("note") + ")") if ev.get("note") else ""))
        if e.get("confirm"):
            out.append("- %s: %s" % (t["human"], e["confirm"]))
        out.append("")
    conf = [e for e in plan if e.get("conflict_with")]
    asks = [e for e in plan if e.get("confirm")]
    if conf or asks:
        out += ["## " + ("Points for the editor's and authors' decision" if lang == "en" else "需编辑与作者决定的事项"), ""]
        seen_pairs = set()
        for e in conf:
            pair = tuple(sorted([str(e.get("id")), str(e.get("conflict_with"))]))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            comp = e.get("compromise") or e.get("confirm") or ""
            out.append("- %s %s / %s: %s" % ("Conflicting requests" if lang == "en" else "意见冲突", pair[0], pair[1], comp))
        for e in asks:
            if not (e.get("conflict_with") and not e.get("compromise")):
                out.append("- %s: %s" % (e.get("id") if not str(e.get("id")).upper().startswith("GEN") else
                                         ("additional change" if lang == "en" else "其他修改"), e["confirm"]))
        out.append("")
    answered = {str(e.get("id")) for e in plan} | {str(x) for e in plan for x in (e.get("covers") or [])}
    pending = [c for c in comments if c["id"] not in answered]
    if pending:
        out += ["## " + ("Comments not yet answered in this draft" if lang == "en" else "本稿尚未回复的意见"), ""]
        for c in pending:
            out.append("- %s: %s — %s" % (c["id"], c["text"][:200], "response pending; no manuscript change made for it"
                                          if lang == "en" else "回复待补；尚未据此修改稿件"))
        out.append("")
    if meta_extra.get("letter_closing"):
        out += [meta_extra["letter_closing"], ""]
    return "\n".join(out)


def render_checklist(plan, lang):
    hdr = ("| Comment | Evidence needed | Status | Source / substitute | Author action |" if lang == "en"
           else "| 意见 | 所需证据 | 到位状态 | 出处 / 替代处理 | 作者需做 |")
    rows = [hdr, "|---|---|---|---|---|"]
    for e in plan:
        ev = e.get("evidence") or {}
        if isinstance(ev, dict) and ev.get("need") and ev.get("need") not in ("none", "无"):
            rows.append("| %s | %s | %s | %s | %s |" % (e.get("id"), ev.get("need", ""), ev.get("status", ""),
                                                       (ev.get("note") or "").replace("|", "/"),
                                                       (ev.get("author_action") or e.get("confirm") or "").replace("|", "/")))
    title = "# Evidence checklist (items requiring new experiments, data, references or analyses)" if lang == "en" \
        else "# 证据清单（需补实验/数据/文献/分析的意见）"
    return title + "\n\n" + ("\n".join(rows) if len(rows) > 2 else "(none)") + "\n"


# ---------------------------------------------------------------- stdlib DOCX (tracked changes + comments)
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _x(t):
    return html.escape(t, quote=False)


def _run(t, kind=None, rid=0, date=""):
    if kind == "del":
        return '<w:del w:id="%d" w:author="rr_kit" w:date="%s"><w:r><w:delText xml:space="preserve">%s</w:delText></w:r></w:del>' % (rid, date, _x(t))
    r = '<w:r><w:t xml:space="preserve">%s</w:t></w:r>' % _x(t)
    if kind == "ins":
        return '<w:ins w:id="%d" w:author="rr_kit" w:date="%s">%s</w:ins>' % (rid, date, r)
    return r


def _para(runs, style=None, comment=None):
    ppr = '<w:pPr><w:pStyle w:val="%s"/></w:pPr>' % style if style else ""
    body = "".join(runs)
    if comment is not None:
        body = ('<w:commentRangeStart w:id="%d"/>%s<w:commentRangeEnd w:id="%d"/><w:r><w:commentReference w:id="%d"/></w:r>'
                % (comment, body, comment, comment))
    return "<w:p>%s%s</w:p>" % (ppr, body)


DOCX_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="%s"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Noto Serif CJK SC"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:pPr><w:jc w:val="center"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="180"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:i/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:pPr><w:ind w:left="567"/></w:pPr><w:rPr><w:i/><w:color w:val="404040"/></w:rPr></w:style>
</w:styles>""" % W_NS


def _docx_zip(path, body_xml, comments):
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document xmlns:w="%s"><w:body>%s'
           '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1200" w:right="1200" w:bottom="1200" w:left="1200" '
           'w:header="600" w:footer="600" w:gutter="0"/></w:sectPr></w:body></w:document>'
           % (W_NS, body_xml))
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
          + ('<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>' if comments else "")
          + '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    drels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
             + ('<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>' if comments else "")
             + '</Relationships>')
    date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    cxml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:comments xmlns:w="%s">' % W_NS
            + "".join('<w:comment w:id="%d" w:author="rr_kit" w:initials="RR" w:date="%s">%s</w:comment>' % (
                i, date, "".join('<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % _x(l) for l in c.split("\n")))
                for i, c in enumerate(comments)) + "</w:comments>")
    import zipfile
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", DOCX_STYLES)
        z.writestr("word/_rels/document.xml.rels", drels)
        if comments:
            z.writestr("word/comments.xml", cxml)


def _heading_style(text):
    m = re.match(r"^(#{1,6})\s+(.*)", text)
    if not m:
        return None, text
    lvl = len(m.group(1))
    return ("Title" if lvl == 1 else "Heading%d" % min(lvl - 1, 3)), m.group(2)


def docx_tracked(path, units_old, units_new, records, plan):
    """Revised manuscript as DOCX with real Word revisions (w:ins / w:del) and one comment per edited paragraph
    naming the edit ids, the reviewer comment and the reason. Accept-all in Word gives revised_manuscript.md."""
    old = {u["id"]: u["text"] for u in units_old}
    new_ids = {u["id"] for u in units_new}
    date = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    by_unit = {}
    for r in records:
        if r["ok"] and r.get("loc"):
            by_unit.setdefault(r["loc"]["unit"], []).append(r)
    body, comments, rid = [], [], 1
    order = list(units_new)
    # deleted units are shown as deleted paragraphs at their old position
    prev = None
    for u in units_old:
        if u["id"] not in new_ids:
            k = 0
            if prev is not None:
                k = next((i + 1 for i, x in enumerate(order) if x["id"] == prev), len(order))
                while k < len(order) and str(order[k]["id"]).startswith(str(prev) + "+"):
                    k += 1
            order.insert(k, dict(u, _deleted=True))
            prev = u["id"]
        else:
            prev = u["id"]
    for u in order:
        style, txt = _heading_style(u["text"])
        cm = None
        if u["id"] in by_unit:
            rs = by_unit[u["id"]]
            comments.append("\n".join("%s (%s): %s" % (r["edit_id"], r["comment"], (r.get("reason") or "revision")[:300]) for r in rs))
            cm = len(comments) - 1
        if u.get("_deleted"):
            body.append(_para([_run(txt, "del", rid, date)], style))
            rid += 1
            continue
        if u["id"] not in old:
            body.append(_para([_run(txt, "ins", rid, date)], style, cm))
            rid += 1
            continue
        _, otxt = _heading_style(old[u["id"]])
        if otxt == txt:
            body.append(_para([_run(txt)], style, cm))
            continue
        ta = re.findall(r"[\u4e00-\u9fff]|\w+|\s+|[^\w\s]", otxt)
        tb = re.findall(r"[\u4e00-\u9fff]|\w+|\s+|[^\w\s]", txt)
        runs = []
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
            A, B = "".join(ta[i1:i2]), "".join(tb[j1:j2])
            if op == "equal":
                runs.append(_run(A))
                continue
            if A:
                runs.append(_run(A, "del", rid, date))
                rid += 1
            if B:
                runs.append(_run(B, "ins", rid, date))
                rid += 1
        body.append(_para(runs, style, cm))
    _docx_zip(path, "".join(body), comments)


def docx_plain_from_md(md_path, docx_path):
    """Stdlib fallback: Markdown -> simple DOCX (headings, quotes, paragraphs; markup kept as text)."""
    body = []
    for block in re.split(r"\n\s*\n", read(md_path)):
        b = block.strip()
        if not b:
            continue
        style, txt = _heading_style(b)
        if style == "Title" and body:
            style = "Heading1"
        if b.startswith(">"):
            style, txt = "Quote", re.sub(r"^>\s?", "", b, flags=re.M)
        lines = txt.split("\n")
        runs = []
        for i, l in enumerate(lines):
            if i:
                runs.append("<w:r><w:br/></w:r>")
            runs.append(_run(l.replace("**", "")))
        body.append(_para(runs, style))
    _docx_zip(docx_path, "".join(body), [])


def to_docx(md_path, docx_path):
    try:
        r = subprocess.run(["pandoc", md_path, "-o", docx_path], capture_output=True, timeout=40)
        if r.returncode == 0 and os.path.exists(docx_path):
            return "pandoc"
    except Exception:
        pass
    try:
        import docx  # python-docx
        d = docx.Document()
        for block in read(md_path).split("\n\n"):
            m = re.match(r"^(#{1,6})\s+(.*)", block)
            if m:
                d.add_heading(m.group(2), level=min(len(m.group(1)), 4))
            else:
                d.add_paragraph(block)
        d.save(docx_path)
        return "python-docx"
    except Exception:
        try:
            docx_plain_from_md(md_path, docx_path)
            return "stdlib"
        except Exception:
            return None


def _short(t, n=80):
    t = norm_ws(str(t or ""))
    return t if len(t) <= n else t[:n - 1] + "…"


RESULT_CAP = 60000  # bytes of result.json as written


def _bytes(v):
    return len(json.dumps(v, ensure_ascii=False, indent=2).encode("utf-8")) if v else 0


def fit_inline_texts(res, dv, parts):
    """Keep result.json under RESULT_CAP: an over-long manuscript is first reduced to the sections that hold edits; if that
    is not enough, trailing blocks of the manuscript (down to a floor) and then of the letter are dropped. Every cut is
    stated in deliverable.inline_note."""
    if _bytes(res) <= RESULT_CAP or not dv:
        return
    mk, lk = "revised_manuscript_markdown", "response_letter_markdown"
    notes = []
    if dv.get(mk) and parts:
        dv[mk] = "\n\n".join(t for _, t in parts)
        notes.append("manuscript reduced to the %d section(s) with edits; every change, deletions included, is in manuscript.diff" % len(parts))
    for k, fn, floor in ((mk, "revised_manuscript.md", 12000), (lk, "response_letter.md", 0)):
        over = _bytes(res) - RESULT_CAP + 600
        if over <= 0 or not dv.get(k) or _bytes(dv[k]) <= floor:
            continue
        over = min(over, _bytes(dv[k]) - floor)
        blocks = dv[k].split("\n\n")
        total = len(blocks)
        while blocks and over > 0:
            over -= len(json.dumps(blocks.pop() + "\n\n", ensure_ascii=False).encode("utf-8")) - 2
        dv[k] = "\n\n".join(blocks + ["[cut here: %d of %d blocks shown; continues in %s]" % (len(blocks), total, fn)])
        notes.append("%s cut after %d of %d blocks" % (k, len(blocks), total))
    dv["inline_note"] = "; ".join(notes) + ". Full texts: revised_manuscript.md, response_letter.md."


def write_result(case, meta, data, status, note=""):
    """Structured result.json: the letter and the revised manuscript in full under deliverable, plus tables of short
    rows (full maps live in the files listed under deliverable.files). Tables stay compact; RESULT_CAP bounds the file."""
    contract = case.get("output_contract") or {}
    res = {"case_id": case.get("case_id")}
    d = data or {}
    def _rel(v):
        if isinstance(v, list):
            return [_rel(x) for x in v]
        return os.path.relpath(v, OUT) if isinstance(v, str) and v.startswith(OUT) else v
    files = {k: _rel(v) for k, v in (d.get("files") or {}).items() if v}
    if isinstance(d.get("deliverable"), dict):
        d["deliverable"]["files"] = files
    default = {
        "deliverable": d.get("deliverable") or {"files": files or "pending build", "note": note},
        "preserved_facts": d.get("preserved_facts"),
        "evidence_map": d.get("evidence_map_compact"),
        "change_log": d.get("change_log_compact"),
    }
    extra = jload(os.path.join(WORK, "extra.json"), {}) or {}
    for k in contract:
        if k == "case_id":
            continue
        is_commit = re.search(r"commit|promise|ledger|承诺|台账", k + str(contract.get(k)), re.I) and k not in default
        if is_commit and d.get("commitments"):
            res[k] = {"rows": d.get("commitments"), "file": files.get("commitment_ledger"),
                      "note": "computed from plan entries with prior_commitment; locations verified in the revised text"}
        elif k in extra:
            res[k] = extra[k]
        elif k in default and default[k] is not None:
            res[k] = default[k]
        else:
            res[k] = {"status": status, "files": files or "pending build", "note": note}
    res.setdefault("deliverable", default["deliverable"])
    res["status"] = status
    if d.get("status_detail"):
        res["status_detail"] = d["status_detail"]
    if d.get("coverage"):
        res["coverage"] = d["coverage"]
    res["uncertainty"] = d.get("uncertainty", note)
    if d.get("verification"):
        res["verification"] = d["verification"]
    res["run_info"] = {"kit": "rr_kit " + KIT_VERSION, "manuscript_file": (meta or {}).get("manuscript_file"),
                       "comments_file": (meta or {}).get("comments_file"), "elapsed": now_tag()}
    for k, v in extra.items():
        if k not in res:
            res[k] = v
    # size guard: trim long tables first, keep pointers to the full files; the inline texts are cut last
    dv = res.get("deliverable") if isinstance(res.get("deliverable"), dict) else {}
    text_keys = ("response_letter_markdown", "revised_manuscript_markdown")
    table_budget = lambda: max(15000, min(24000, RESULT_CAP - sum(_bytes(dv.get(k)) for k in text_keys)))
    for _ in range(6):
        if _bytes(res) - sum(_bytes(dv.get(k)) for k in text_keys) <= table_budget():
            break
        for key in ("preserved_facts", "evidence_map", "change_log"):
            v = res.get(key)
            if not isinstance(v, dict):
                continue
            for sub in ("rows", "comment_decisions", "human_confirmation"):
                if isinstance(v.get(sub), list) and len(v[sub]) > 6:
                    keep = max(6, len(v[sub]) * 2 // 3)
                    v[sub + "_shown"] = "%d of %d (full list in %s)" % (keep, len(v[sub]) if sub != "rows" else v.get("rows_total", len(v[sub])), _rel(v.get("file")))
                    v[sub] = v[sub][:keep]
    fit_inline_texts(res, dv, d.get("manuscript_parts"))
    jdump(os.path.join(OUT, "result.json"), res)
    return _bytes(res)


# ---------------------------------------------------------------- full-draft mode (revised.md)
REVISED = os.path.join(WORK, "revised.md")


def _sim(a, b):
    a, b = norm_ws(a), norm_ws(b)
    if not a or not b:
        return 0.0
    ta = re.findall(r"[一-鿿]|\w+|[^\w\s]", a)
    tb = re.findall(r"[一-鿿]|\w+|[^\w\s]", b)
    return difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio()


def _quote_hit(q, text):
    q = norm_ws(q).strip(" .。…\"“”'")
    return bool(q) and q in norm_ws(text)


def _unit_key(u):
    t = norm_ws(u["text"])
    if u["kind"] == "heading":
        t = re.sub(r"^#+\s*", "", t)
        t = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVX]+\.|第[一二三四五六七八九十\d]+[章节部分])\s*", "", t)
    return t


def _align_block(units_old, units_rev, i1, i2, j1, j2, thr=0.35):
    """Monotone alignment of a changed block: maximise summed similarity of paired units (same kind, sim >= thr);
    then pair leftover paragraphs that sit in the same gap (a rewrite in place). Returns [(kind, oi, nj)]."""
    n, m = i2 - i1, j2 - j1
    sim = [[0.0] * m for _ in range(n)]
    for a in range(n):
        for b in range(m):
            uo, un = units_old[i1 + a], units_rev[j1 + b]
            if uo["kind"] == un["kind"]:
                s_ = _sim(_unit_key(uo), _unit_key(un))
                sim[a][b] = s_ if s_ >= thr else 0.0
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for a in range(n - 1, -1, -1):
        for b in range(m - 1, -1, -1):
            best = max(dp[a + 1][b], dp[a][b + 1])
            if sim[a][b] > 0:
                best = max(best, sim[a][b] + dp[a + 1][b + 1])
            dp[a][b] = best
    a = b = 0
    matched = []
    while a < n and b < m:
        if sim[a][b] > 0 and abs(dp[a][b] - (sim[a][b] + dp[a + 1][b + 1])) < 1e-12:
            matched.append((a, b))
            a += 1
            b += 1
        elif dp[a][b] == dp[a + 1][b]:
            a += 1
        else:
            b += 1
    out, pa, pb = [], 0, 0
    for (ma, mb) in matched + [(n, m)]:
        olds = list(range(pa, ma))
        news = list(range(pb, mb))
        # rewrite in place: leftover paragraphs in the same gap pair up in order
        po = [x for x in olds if units_old[i1 + x]["kind"] == "para"]
        pn = [y for y in news if units_rev[j1 + y]["kind"] == "para"]
        gap_pairs = dict(zip(po, pn))
        used_new = set(gap_pairs.values())
        seq = []
        for y in news:
            if y in used_new:
                x = next(k for k, v in gap_pairs.items() if v == y)
                seq.append(("mod", i1 + x, j1 + y))
            else:
                seq.append(("ins", None, j1 + y))
        seq += [("del", i1 + x, None) for x in olds if x not in gap_pairs]
        out += seq
        if ma < n:
            out.append(("mod", i1 + ma, j1 + mb))
        pa, pb = ma + 1, mb + 1
    return out


def edits_from_revised(units_old, plan, revised_text):
    """Full-draft mode: diff the agent's whole revised manuscript against the baseline units.

    Returns (units_new, records, errors, warns). Each changed, inserted or deleted unit becomes one edit record;
    a record belongs to the first comment (in comment order) whose `changes` quotes occur in it, later comments get
    it in `shared_edits`; records no comment claims go to a GEN.1 entry (with a WARN)."""
    errors, warns = [], []
    revised_text = revised_text.replace("\r\n", "\n")
    pref = re.compile(r"(?m)^(?:[HP]\d{2}(?:\+[\w.]+)?\s+L\d+(?:-\d+)?\s+(?:\|\s?)?)")
    if len(pref.findall(revised_text)) >= 2:
        revised_text = pref.sub("", revised_text)
        warns.append("revised.md carries the `show manuscript` prefixes (P01 L3-3 |); they were stripped. Write plain text")
        write(REVISED, revised_text)
    units_rev = segment_manuscript(revised_text)
    old_txt = [norm_ws(u["text"]) for u in units_old]
    new_txt = [norm_ws(u["text"]) for u in units_rev]
    sm = difflib.SequenceMatcher(None, old_txt, new_txt, autojunk=False)
    pairs = []  # (kind, old_index or None, new_index or None)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            pairs += [("same", i1 + k, j1 + k) for k in range(i2 - i1)]
            continue
        pairs += _align_block(units_old, units_rev, i1, i2, j1, j2)
    units_new, changes, n_ins, last_old = [], [], 0, None
    for kind, oi, nj in pairs:
        if kind in ("same", "mod"):
            u = dict(units_old[oi])
            u["text"] = units_rev[nj]["text"]
            u["section"] = units_rev[nj]["section"]
            units_new.append(u)
            last_old = units_old[oi]["id"]
            if kind == "mod":
                changes.append({"op": "replace", "unit": u["id"], "before": units_old[oi]["text"], "after": u["text"],
                                "new_unit": None})
        elif kind == "ins":
            n_ins += 1
            anchor = last_old or (units_old[0]["id"] if units_old else "H00")
            r = units_rev[nj]
            nid = "%s+%d" % (anchor, n_ins)
            units_new.append({"id": nid, "kind": r["kind"], "section": r["section"], "text": r["text"]})
            changes.append({"op": "insert_after" if last_old else "insert_before", "unit": anchor, "before": "",
                            "after": r["text"], "new_unit": nid})
        else:
            changes.append({"op": "delete", "unit": units_old[oi]["id"], "before": units_old[oi]["text"], "after": "",
                            "new_unit": None})
    # merge a heading that was inserted together with the paragraphs that follow it into one change
    merged = []
    for c in changes:
        if merged and c["op"].startswith("insert") and merged[-1]["op"].startswith("insert") \
                and merged[-1]["unit"] == c["unit"] and HEAD.match(merged[-1]["after"].split("\n\n")[0]) \
                and not HEAD.match(c["after"]):
            m = merged[-1]
            m["after"] += "\n\n" + c["after"]
            m.setdefault("extra_units", []).append(m["new_unit"])
            m["new_unit"] = c["new_unit"]
            continue
        merged.append(c)
    changes = merged
    # attribute each change to comments through their `changes` quotes
    owners = {}
    counters = {}
    plan_ids = [str(e.get("id")) for e in plan]
    for e in plan:
        qs = e.get("changes") or []
        if isinstance(qs, str):
            qs = [qs]
        e.setdefault("_quote_for", {})
        for q in qs:
            if not isinstance(q, str) or not q.strip():
                continue
            hit = [k for k, c in enumerate(changes) if _quote_hit(q, c["after"]) or (not c["after"] and _quote_hit(q, c["before"]))]
            if not hit:
                hit = [k for k, c in enumerate(changes) if _quote_hit(q, c["before"])]
            if not hit:
                if _quote_hit(q, revised_text):
                    warns.append("%s: changes quote '%s' is in unchanged text (no edit attributed); quote the new wording"
                                 % (e.get("id"), q[:50]))
                else:
                    errors.append("%s: changes quote '%s' not found in revised.md or the removed baseline text; copy a short "
                                  "phrase exactly from revised.md" % (e.get("id"), q[:60]))
                continue
            for k in hit:
                if k not in owners:
                    owners[k] = str(e.get("id"))
                    counters[owners[k]] = counters.get(owners[k], 0) + 1
                    changes[k]["edit_id"] = "%s-e%d" % (owners[k], counters[owners[k]])
                    changes[k]["quote"] = q
                elif owners[k] != str(e.get("id")):
                    sid = changes[k]["edit_id"]
                    if sid not in (e.get("shared_edits") or []):
                        e.setdefault("shared_edits", []).append(sid)
    orphan = [k for k in range(len(changes)) if k not in owners]
    renum = {k for k in orphan if changes[k]["op"] == "replace" and HEAD.match(changes[k]["after"] or "")
             and _unit_key({"kind": "heading", "text": changes[k]["before"]}) == _unit_key({"kind": "heading", "text": changes[k]["after"]})}
    if orphan:
        gen = next((e for e in plan if str(e.get("id")).upper() == "GEN.1"), None)
        if gen is None:
            gen = {"id": "GEN.1", "type": "editorial", "severity": "minor", "decision": "accept", "tone": "accept",
                   "response": "Changes made while revising to keep terms, numbering, version line and cross-references consistent "
                   "with the requested revisions; they are not tied to a single comment. Locations below." if not is_zh(revised_text)
                   else "以下修改为修订过程中为保持全文术语、编号、版本标识与交叉引用一致而作，不对应单条审稿意见；具体位置见下。", "_auto": True}
            plan.append(gen)
        for k in orphan:
            owners[k] = "GEN.1"
            counters["GEN.1"] = counters.get("GEN.1", 0) + 1
            changes[k]["edit_id"] = "GEN.1-e%d" % counters["GEN.1"]
        loud = [k for k in orphan if k not in renum]
        if plan_ids and loud:
            orphan = loud
            warns.append("%d change(s) in revised.md are claimed by no comment (listed under GEN.1): %s. Add a quote to the "
                         "`changes` of the comment that asked for them" % (len(orphan), "; ".join(
                             _short(changes[k]["after"] or changes[k]["before"], 50) for k in orphan[:6])))
    records = []
    for k, c in enumerate(changes):
        records.append({"edit_id": c["edit_id"], "comment": owners[k], "op": c["op"], "unit": c["unit"],
                        "reason": "", "before": c["before"], "after": c["after"], "new_unit": c["new_unit"], "ok": True,
                        "quote": c.get("quote", ""), "extra_units": c.get("extra_units") or []})
    # entries keep their own `edits` empty in this mode (the draft is the single source of the text)
    for e in plan:
        if e.get("edits"):
            warns.append("%s: plan `edits` are ignored when revised.md exists (edit revised.md and quote the change in "
                         "`changes`)" % e.get("id"))
            e["edits"] = []
    return units_new, records, errors, warns


def cmd_build(args, write_outputs=True):
    case = load_case()
    meta = jload(os.path.join(WORK, "index.json"))
    if meta is None:
        sys.exit("run init first")
    units_old = jload(os.path.join(WORK, "units.json"), [])
    comments = jload(os.path.join(WORK, "comments.json"), [])
    plan, plan_errors, pfiles = load_plan()
    draft_mode = os.path.exists(REVISED) and read(REVISED).strip() != ""
    if not pfiles and not draft_mode:
        sys.exit("no /app/work/rr/revised.md or plan_*.json yet")
    mx = jload(os.path.join(WORK, "meta.json"), {}) or {}
    lang = mx.get("letter_lang") or meta.get("letter_lang") or "en"
    # order plan entries as comments appear
    order = {c["id"]: k for k, c in enumerate(comments)}
    plan.sort(key=lambda e: order.get(str(e.get("id")), 10 ** 6))
    draft_errs, draft_warns = [], []
    if draft_mode:
        units_new, records, draft_errs, draft_warns = edits_from_revised(units_old, plan, read(REVISED))
        apply_errors = []
    else:
        units_new, records, apply_errors = apply_edits(units_old, plan)
    revised_text, pos_new = render_units(units_new)
    records = locate(records, units_new, pos_new, units_old)
    for r in records:  # the agent's own quote is the most searchable anchor
        if r.get("extra_units") and r.get("loc") and r["loc"].get("lines_revised") and r["extra_units"][0] in pos_new:
            r["loc"]["lines_revised"] = (pos_new[r["extra_units"][0]][0], r["loc"]["lines_revised"][1])
            hu = next((u for u in units_new if u["id"] == r["extra_units"][0]), None)
            if hu and hu["kind"] == "heading":
                r["loc"]["section"] = re.sub(r"^#+\s*", "", hu["text"]).strip()
        q = re.sub(r"^#+\s*", "", norm_ws(r.get("quote") or "")).strip(" .。…\"“”'")
        if r.get("loc") and q and r["after"] and q in norm_ws(r["after"]):
            r["loc"]["anchor"] = anchor_of(q, 18) if not is_zh(q) else q[:48]
    errs, warns, facts = run_checks(case, comments, units_old, plan, plan_errors, records, apply_errors, units_new, revised_text)
    # verify every location anchor is findable in the revised text
    rv = norm_ws(revised_text)
    bad_anchor = [r["edit_id"] for r in records if r["ok"] and r.get("loc") and r["loc"]["anchor"] != "(paragraph deleted)"
                  and norm_ws(r["loc"]["anchor"]) not in rv]
    # measured section lengths (responses must not claim shortening a section that grew)
    len_old, len_new = section_lengths(units_old), section_lengths(units_new)
    cmap0 = {c["id"]: c for c in comments}
    len_table = {k: [len_old.get(k, 0), len_new.get(k, 0)] for k in set(len_old) | set(len_new)
                 if len_old.get(k, 0) != len_new.get(k, 0)}
    for e in plan:
        resp = e.get("response") or ""
        m = LEN_CLAIM.search(resp)
        ctext = (cmap0.get(str(e.get("id"))) or {}).get("text", "")
        if not m or not (e.get("conflict_with") or re.search(r"(?i)长|简|压缩|篇幅|字数|length|long|shorten|concise|expand|brief|wordy", ctext)):
            continue
        secs = {(r.get("loc") or {}).get("section") for r in records if r["ok"] and (r["comment"] == e.get("id")
                or r["edit_id"] in (e.get("shared_edits") or []))}
        secs = {re.sub(r"^[\d.\s]+", "", x or "").strip() for x in secs}
        secs = {x for x in secs if x and re.search(re.escape(x[:4]), ctext + resp)} or secs
        secs |= {k for k in len_table if k and k.lower() in ctext.lower()}
        for sname in secs:
            if sname in len_table and len_table[sname][1] > len_table[sname][0] * 1.1 and not re.search(r"(?i)grew|longer|增加|变长|增至", resp):
                errs.append("%s: response says '%s' but section '%s' grew from %d to %d %s; state the measured lengths "
                            "honestly (the kit prints them) or cut more" % (e.get("id"), m.group(0), sname, len_table[sname][0],
                                                                           len_table[sname][1], "characters" if is_zh(sname) else "words"))
    # numbered headings must stay in order
    nums_seen = []
    for u in units_new:
        if u["kind"] == "heading":
            mh = re.match(r"^#+\s*(\d+)(?:[.\s]|$)", u["text"])
            if mh and len(re.match(r"^#*", u["text"]).group(0)) <= 2:
                nums_seen.append((int(mh.group(1)), u["text"].strip()))
    for (a, ta), (b, tb) in zip(nums_seen, nums_seen[1:]):
        if b < a:
            errs.append("section order broken in the revised manuscript: '%s' comes after '%s' (insert new sections at "
                        "the right place, e.g. insert_after the last unit of the preceding section, and renumber)" % (tb, ta))
    if len_table:
        print("LENGTHS (baseline -> revised): " + "; ".join("%s %d->%d" % (k, a, b) for k, (a, b) in sorted(len_table.items())))
    for b in bad_anchor:
        errs.append("%s: location anchor not found in revised text" % b)
    extra = jload(os.path.join(WORK, "extra.json"), {}) or {}
    for k in (case.get("output_contract") or {}):
        if k not in KNOWN_KEYS and k not in extra and not (re.search(r"commit|promise|ledger|承诺|台账", k, re.I)
                                                             and any(e.get("prior_commitment") for e in plan)):
            errs.append("contract key %r has no content: write /app/work/rr/extra.json {\"%s\": ...}" % (k, k))
    if extra and LINE_CLAIM.search(json.dumps(extra, ensure_ascii=False)):
        warns.append("extra.json hand-writes line numbers ('%s'); they may not match the revised text: remove them and "
                     "use prior_commitment / edits so the kit computes locations" % LINE_CLAIM.search(json.dumps(extra, ensure_ascii=False)).group(0))
    errs = draft_errs + errs
    warns = draft_warns + warns
    status = "complete" if not errs else "partial"
    print("rr_kit build %s: %d plan entries, %d edits applied, %d failed | ERRORS %d | WARN %d"
          % (now_tag(), len(plan), sum(r["ok"] for r in records), sum(not r["ok"] for r in records), len(errs), len(warns)))
    for x in errs[:25]:
        print("ERROR " + x)
    for x in warns[:15]:
        print("WARN  " + x)
    if not write_outputs:
        print(clock_line())
        return
    tracked_md, tracked_html = tracked(units_old, units_new, records)
    letter = render_letter(case, comments, plan, records, lang, mx)
    checklist = render_checklist(plan, lang)
    f = {"revised_manuscript": os.path.join(OUT, "revised_manuscript.md"),
         "response_letter": os.path.join(OUT, "response_letter.md"),
         "tracked_md": os.path.join(OUT, "revised_manuscript_tracked.md"),
         "tracked_html": os.path.join(OUT, "revised_manuscript_tracked.html"),
         "checklist": os.path.join(OUT, "evidence_checklist.md"),
         "diff": os.path.join(OUT, "manuscript.diff"),
         "ledger": os.path.join(OUT, "revision_ledger.json")}
    write(f["revised_manuscript"], revised_text)
    write(f["response_letter"], letter)
    write(f["tracked_md"], "<!-- wdiff markup: [-deleted-] {+inserted+}; comments name the edit ids -->\n\n" + tracked_md)
    write(f["tracked_html"], "<!doctype html><meta charset='utf-8'><title>Tracked changes</title><style>body{font-family:serif;"
          "max-width:52em;margin:2em auto;line-height:1.5}ins{background:#d4f7d4;text-decoration:none}del{background:#f9d0d0}"
          ".tag{color:#666}</style>\n" + tracked_html)
    write(f["checklist"], checklist)
    base_text = read(os.path.join(WORK, "baseline.md"))
    write(f["diff"], "".join(difflib.unified_diff(base_text.splitlines(True), revised_text.splitlines(True),
                                                  "manuscript-baseline", "revised_manuscript")))
    docs = []
    for k in ("revised_manuscript", "response_letter"):
        dp = f[k][:-3] + ".docx"
        how = to_docx(f[k], dp)
        if how:
            docs.append(dp)
    tp = os.path.join(OUT, "revised_manuscript_tracked.docx")
    try:
        docx_tracked(tp, units_old, units_new, records, plan)
        docs.append(tp)
        import zipfile
        dx = zipfile.ZipFile(tp).read("word/document.xml").decode("utf-8")
        dx = re.sub(r"<w:del\b.*?</w:del>", "", dx, flags=re.S)
        acc = html.unescape(re.sub(r"<[^>]+>", "", dx))
        plain_rev = "".join(re.sub(r"^#+\s*", "", u["text"]) for u in units_new)
        tracked_ok = re.sub(r"\s+", "", acc) == re.sub(r"\s+", "", plain_rev)
        if not tracked_ok:
            warns.append("tracked DOCX accept-all text differs from revised_manuscript.md")
    except Exception as ex:
        warns.append("tracked DOCX not written: %s" % str(ex)[:120])
    f["docx"] = docs
    # structured fields
    cmap = {c["id"]: c for c in comments}
    locations, change_log, evidence_map, ck_rows = [], [], [], []
    for r in records:
        lo = r.get("loc") or {}
        change_log.append({"edit_id": r["edit_id"], "comment": r["comment"], "op": r["op"], "baseline_unit": r["unit"],
                           "baseline_lines": lo.get("lines_baseline"), "revised_unit": lo.get("unit"),
                           "revised_lines": lo.get("lines_revised"), "section": lo.get("section"),
                           "before": r["before"], "after": r["after"], "reason": r["reason"], "applied": r["ok"]})
        if r["ok"]:
            locations.append({"edit_id": r["edit_id"], "comment": r["comment"], "location": loc_line(r, lang),
                              "anchor_verified_in_revised_text": r["edit_id"] not in bad_anchor})
    for e in plan:
        c = cmap.get(str(e.get("id"))) or {}
        ev = e.get("evidence") or {}
        evidence_map.append({"comment": e.get("id"), "comment_source_lines": [c.get("line_start"), c.get("line_end")],
                             "comment_text": c.get("text"), "type": e.get("type"), "severity": e.get("severity"),
                             "decision": e.get("decision"), "tone": e.get("tone"),
                             "subrequests": e.get("subrequests") or [],
                             "edits": [r["edit_id"] for r in records if r["comment"] == e.get("id") and r["ok"]],
                             "shared_edits": e.get("shared_edits") or [],
                             "manuscript_basis": e.get("basis"), "evidence": ev, "conflict_with": e.get("conflict_with"),
                             "human_confirmation": e.get("confirm")})
        if isinstance(ev, dict) and ev.get("need") and ev.get("need") not in ("none", "无"):
            ck_rows.append({"comment": e.get("id"), **ev})
    commitments = []
    for e in plan:
        pc = e.get("prior_commitment")
        if pc:
            locs = [x["location"] for x in locations if x["comment"] == e.get("id")
                    or x["edit_id"] in (e.get("shared_edits") or [])]
            ph = any(r["ok"] and PLACEHOLDER.search(r.get("after") or "") for r in records
                     if r["comment"] == e.get("id") or r["edit_id"] in (e.get("shared_edits") or []))
            commitments.append({"comment": e.get("id"), "prior_commitment": pc,
                                "status_in_baseline": e.get("prior_status", "missing in baseline"),
                                "status_now": ("partly fulfilled: text added, values left as author placeholders" if locs and ph else
                                               "fulfilled in revised manuscript" if locs else
                                               (e.get("prior_now") or "no manuscript change recorded under this comment; see response")),
                                "locations": locs})
    human = [{"comment": e.get("id"), "item": e.get("confirm")} for e in plan if e.get("confirm")]
    human += [{"comment": "general", "item": x} for x in (mx.get("human_confirmation") or [])]
    conflicts = [{"comment": e.get("id"), "conflict_with": e.get("conflict_with"), "handling": e.get("response", "")[:300]}
                 for e in plan if e.get("conflict_with")]
    # ---- preserved facts table (kit-computed): every number in the baseline, where it was and where it is now
    pos_new_map = {u["id"]: u for u in units_new}
    _, pos_new2 = render_units(units_new)
    fact_rows = []
    for u in units_old:
        if u["kind"] != "para":
            continue
        for m in NUM.finditer(u["text"]):
            raw = m.group(0)
            v = raw.replace(",", "").lstrip("+")
            if not re.fullmatch(r"-?\d+(\.\d+)?(e[-+]?\d+)?", v, re.I) or re.fullmatch(r"[0-9]", v):
                continue
            ctx = _short(u["text"][max(0, m.start() - 28): m.end() + 22], 60)
            nu = pos_new_map.get(u["id"])
            if nu is not None and raw in nu["text"]:
                st, where = "unchanged", "L%d-%d" % tuple(pos_new2[u["id"]])
            else:
                hit = [r["edit_id"] for r in records if r["ok"] and raw in (r["before"] or "")]
                found = [x["id"] for x in units_new if raw in x["text"]]
                st = ("changed by " + ",".join(hit)) if hit else ("moved" if found else "removed (check)")
                where = ("L%d-%d" % tuple(pos_new2[found[0]])) if found else "-"
            fact_rows.append({"value": raw, "context": ctx, "baseline": "L%d" % u["line_start"], "revised": where, "status": st})
    seen_f, uniq = set(), []
    for r_ in fact_rows:
        key = (r_["value"], r_["baseline"])
        if key not in seen_f:
            seen_f.add(key)
            uniq.append(r_)
    fact_rows = uniq
    jdump(os.path.join(OUT, "facts_table.json"), fact_rows)
    f["facts_table"] = os.path.join(OUT, "facts_table.json")
    n_unch = sum(1 for r_ in fact_rows if r_["status"] == "unchanged")
    preserved = {"rule": "Baseline numbers, conditions, terms and sources are kept unless an edit changes them on request.",
                 "summary": "%d baseline numbers: %d unchanged in place, %d changed by named edits, %d moved, %d removed"
                            % (len(fact_rows), n_unch, sum(1 for r_ in fact_rows if r_["status"].startswith("changed")),
                               sum(1 for r_ in fact_rows if r_["status"] == "moved"),
                               sum(1 for r_ in fact_rows if r_["status"].startswith("removed"))),
                 "rows_total": len(fact_rows), "file": "facts_table.json",
                 "rows": [r_ for r_ in fact_rows if r_["status"] != "unchanged"][:20] + [r_ for r_ in fact_rows if r_["status"] == "unchanged"][:25],
                 "new_numbers_check": "numbers in new text that occur nowhere in the material are reported in verification.warnings"}
    # ---- evidence map: claim/edit -> baseline source -> revised anchor (full in evidence_map.json)
    ev_rows = []
    for r in records:
        if not r["ok"]:
            continue
        lo = r.get("loc") or {}
        lb, lr = lo.get("lines_baseline"), lo.get("lines_revised")
        ev_rows.append({"edit": r["edit_id"], "comment": r["comment"],
                        "source": ("baseline L%d: %s" % (lb[0], _short(r["before"] or "(new text)", 60))) if lb else "new text",
                        "revised": ("L%d-%d: %s" % (lr[0], lr[1], _short(lo.get("anchor"), 50))) if lr else "-",
                        "verified": r["edit_id"] not in bad_anchor})
    jdump(os.path.join(OUT, "evidence_map.json"), {"comments": evidence_map, "edits": ev_rows})
    f["evidence_map"] = os.path.join(OUT, "evidence_map.json")
    ev_comp = {"rule": "each change maps to its baseline source line and a verbatim anchor verified in revised_manuscript.md",
               "rows_total": len(ev_rows), "file": "evidence_map.json", "rows": ev_rows,
               "comment_decisions": [{"comment": e.get("id"), "decision": e.get("decision"), "tone": e.get("tone"),
                                      "basis": _short(e.get("basis"), 70)} for e in plan]}
    # ---- change log (compact) + full file
    jdump(os.path.join(OUT, "change_log.json"), {"edits": change_log, "human_confirmation": human, "conflicts": conflicts,
                                                 "commitments": commitments})
    f["change_log"] = os.path.join(OUT, "change_log.json")
    cl_comp = {"rows_total": len(change_log), "file": "change_log.json",
               "rows": [{"edit": x["edit_id"], "section": _short(x["section"], 30), "lines": x["revised_lines"],
                         "reason": _short(x["reason"], 60)} for x in change_log if x["applied"]],
               "human_confirmation": [{"comment": h["comment"], "item": _short(h["item"], 90)} for h in human],
               "conflicts": [{"comments": [c_["comment"], c_["conflict_with"]],
                              "handling": _short(next((e.get("compromise") for e in plan if e.get("id") == c_["comment"]), "") or c_["handling"], 140)}
                             for c_ in conflicts],
               "unresolved": [_short(x, 120) for x in (mx.get("unresolved") or [])],
               "limitations": [_short(x, 120) for x in (mx.get("limitations") or [])],
               "version": {"baseline": meta.get("manuscript_file"), "revised": "revised_manuscript.md", "diff": "manuscript.diff",
                           "tracked": "revised_manuscript_tracked.docx"}}
    # ---- honest status and coverage
    pending = [e.get("id") for e in plan if isinstance(e.get("evidence"), dict) and e["evidence"].get("status") == "author-to-provide"]
    missing = [e.get("id") for e in plan if isinstance(e.get("evidence"), dict) and e["evidence"].get("status") == "not-available"]
    absent_refs = (jload(os.path.join(WORK, "index.json"), {}) or {}).get("missing_refs") or []
    answered_ids = {str(e.get("id")) for e in plan} | {str(x) for e in plan for x in (e.get("covers") or [])}
    unanswered = [c["id"] for c in comments if c["id"] not in answered_ids]
    deliverables_ok = not errs and any(u["kind"] == "para" for u in units_old)
    placeholders = len(PLACEHOLDER.findall(revised_text))
    ev_ids = {x["comment"] for x in ck_rows if x.get("status") in ("author-to-provide", "not-available")}
    human_new = [h for h in human if h["comment"] not in ev_ids and h["comment"] != "general"]
    open_items = (["%s: evidence to be supplied by the authors (%s)" % (x["comment"], _short(x.get("author_action") or x.get("note") or x.get("need"), 110))
                   for x in ck_rows if x.get("status") == "author-to-provide"]
                  + ["%s: evidence marked as open in the plan" % x for x in pending + missing if x not in {y["comment"] for y in ck_rows}]
                  + ["%s: evidence not available in the material (%s)" % (x["comment"], _short(x.get("note") or x.get("need"), 110))
                     for x in ck_rows if x.get("status") == "not-available"]
                  + ["%s: cited by a comment, absent from the baseline" % x for x in absent_refs]
                  + (["%d author placeholder(s) left in the revised manuscript" % placeholders] if placeholders else [])
                  + ["%s: to be confirmed (%s)" % (h["comment"], _short(h["item"], 110)) for h in human_new]
                  + (["%d further item(s) for human confirmation, on comments listed above or general: change_log.json" % (len(human) - len(human_new))]
                     if len(human) > len(human_new) else [])
                  + ["editor decision: %s vs %s" % pair for pair in sorted({tuple(sorted((str(c_["comment"]), str(c_["conflict_with"])))) for c_ in conflicts})]
                  + (["%d of 3 DOCX files could not be built" % (3 - len(docs))] if len(docs) < 3 else [])
                  )
    seen_items = " ".join(x.split(" (")[0] for x in open_items)
    for x in mx.get("unresolved") or []:  # the writer's own list, minus items already named by comment id or table/figure label
        ids_ = re.findall(r"[RE]\d+\.\d+[a-z]?|(?:Table|Fig\.?|Figure)\s*S?\d+", str(x))
        if not ids_ or any(i not in seen_items for i in ids_):
            open_items.append("unresolved: %s" % _short(x, 110))
    if not deliverables_ok or unanswered:
        result_status = "partial"
    else:
        result_status = "completed_with_open_items" if (open_items or pending or missing) else "complete"
    status_detail = {"deliverables_complete": deliverables_ok,
                     "evidence_pending_author": pending, "materials_missing": missing,
                     "undeterminable_items": ["%s (referenced by a comment, absent from the baseline)" % x for x in absent_refs],
                     "comments_unanswered": unanswered, "open_items": open_items, "run_failures": [] if deliverables_ok else [_short(x, 120) for x in errs[:5]],
                     "meaning": "complete = every comment answered, all files built, nothing open; completed_with_open_items = "
                                "every comment answered and all files built, but open_items need author input (they are not "
                                "done; nothing was fabricated to fill them); partial = a comment is unanswered or a build check failed"}
    dec_counts = {}
    for e in plan:
        dec_counts[(e.get("decision") or "?").lower()] = dec_counts.get((e.get("decision") or "?").lower(), 0) + 1
    subs_all = [s_ for e in plan for s_ in (e.get("subrequests") or []) if isinstance(s_, dict)]
    coverage = {"comments": len(comments), "answered": len(comments) - len(unanswered), "subrequests_with_decision": len(subs_all),
                "decisions": dec_counts, "edits_applied": sum(r["ok"] for r in records), "conflicts": len(conflicts) // 2 or len(conflicts),
                "locations_verified": "%d/%d" % (sum(1 for x in ev_rows if x["verified"]), len(ev_rows)),
                "for_editor_or_authors": len(human)}
    deliverable = {"summary": "Revised manuscript (Markdown, DOCX, tracked-changes DOCX), point-by-point response letter "
                              "(Markdown, DOCX) with verified locations, evidence checklist, previews.",
                   "files": f,
                   "base_dir": OUT, "response_letter_markdown": letter, "revised_manuscript_markdown": revised_text}
    # changed sections only, used when the whole manuscript would not fit result.json
    edited_ids = {(r.get("loc") or {}).get("unit") for r in records if r["ok"]}
    new_ids, last_head = {u["id"] for u in units_new}, None
    for u in units_old:  # a deleted unit marks the section it stood in (or the nearest earlier kept heading)
        if u["kind"] == "heading" and u["id"] in new_ids:
            last_head = u["id"]
        elif u["id"] not in new_ids:
            edited_ids.add(last_head or (units_new[0]["id"] if units_new else None))
    parts, cur = [], None
    for u in units_new:
        if u["kind"] == "heading" or cur is None:
            cur = {"h": _short(re.sub(r"^#+\s*", "", u["text"]), 60) if u["kind"] == "heading" else "(start)", "t": [], "hit": False}
            parts.append(cur)
        cur["t"].append(u["text"])
        cur["hit"] = cur["hit"] or u["id"] in edited_ids
    changed_parts = [(x["h"], "\n\n".join(x["t"])) for x in parts if x["hit"]]
    data = {
        "files": f, "deliverable": deliverable, "preserved_facts": preserved, "evidence_map_compact": ev_comp,
        "change_log_compact": cl_comp, "commitments": [{"comment": c_["comment"], "promise": _short(c_["prior_commitment"], 90),
                                                         "baseline": c_["status_in_baseline"], "now": _short(c_["status_now"], 60),
                                                         "where": [_short(x, 90) for x in c_["locations"][:2]]} for c_ in commitments],
        "status_detail": status_detail, "coverage": coverage, "manuscript_parts": changed_parts,
        "uncertainty": mx.get("uncertainty") or ("Organiser summaries only; no new experiments or data were produced; "
                                                 "items in the evidence checklist need author input."),
        "verification": {"errors": errs[:10], "warnings": [_short(w, 150) for w in warns[:10]], "edits_applied": sum(r["ok"] for r in records),
                         "edits_failed": sum(not r["ok"] for r in records), "all_locations_verified": not bad_anchor,
                         "tracked_docx_accept_all_equals_revised": locals().get("tracked_ok"),
                         "section_lengths_changed": len_table},
    }
    jdump(f["ledger"], {"plan": plan, "records": records})
    if commitments:
        rows = ["# Commitment ledger (earlier-round promises)" if lang == "en" else "# 承诺台账（上一轮回复中的承诺）", "",
                "| comment | promise | in baseline | now | location in revised manuscript |", "|---|---|---|---|---|"]
        for c in commitments:
            rows.append("| %s | %s | %s | %s | %s |" % (c["comment"], c["prior_commitment"].replace("|", "/"), c["status_in_baseline"],
                                                    c["status_now"], "<br>".join(c["locations"]).replace("|", "/") or "—"))
        write(os.path.join(OUT, "commitment_ledger.md"), "\n".join(rows) + "\n")
        f["commitment_ledger"] = os.path.join(OUT, "commitment_ledger.md")
    edited_units = {}
    for r in records:
        if r["ok"] and r.get("loc"):
            edited_units.setdefault(r["loc"]["unit"], []).append(r["edit_id"])
    jdump(os.path.join(WORK, "last_build.json"), {"units_new": units_new, "edited_units": edited_units})
    size = write_result(case, meta, data, result_status)
    print("wrote %s (kit errors=%d; result status=%s; result.json %d bytes); docx: %s"
          % (OUT, len(errs), result_status, size, ", ".join(os.path.basename(x) for x in docs) or "none"))
    if status == "complete":
        print("DONE: run `python3 $KIT render` once, then stop and reply with a 3-line summary.")
    else:
        print("fix the ERRORs (edit /app/work/rr/revised.md with the edit tool, or plan_*.json / plan_fix.json with the same ids) and run build again")
    print(clock_line())


def pdf_fallback(path, text):
    """Plain-text PDF (Helvetica, Latin-1; non-Latin characters become '?') used only without any renderer."""
    import textwrap
    lines = []
    for para in text.split("\n"):
        lines += textwrap.wrap(para, 95) or [""]
    enc = lambda x: x.encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    pages = [lines[i:i + 60] for i in range(0, len(lines), 60)] or [[""]]
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for pg in pages:
        stream = "BT /F1 9 Tf 40 800 Td 12 TL " + " ".join("(%s) '" % enc(l) for l in pg) + " ET"
        objs.append("<< /Length %d >>\nstream\n%s\nendstream" % (len(stream.encode("latin-1")), stream))
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>" % len(objs))
        kids.append(len(objs))
    objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), len(kids))
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode() + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += ("trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode()
    with open(path, "wb") as fh:
        fh.write(out)


def cmd_render(args):
    """PDF + first-page PNG previews of the DOCX outputs (LibreOffice, else pandoc, else a plain-text PDF);
    bounded to ~50 s so it fits one tool call."""
    t_end = time.time() + 50
    made, notes = [], []
    names = ("revised_manuscript_tracked", "response_letter", "revised_manuscript")
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    home = os.path.join(WORK, "lo_home")
    os.makedirs(home, exist_ok=True)
    for n in names:
        d = os.path.join(OUT, n + ".docx")
        pdf = os.path.join(OUT, n + ".pdf")
        if not os.path.exists(d):
            continue
        left = t_end - time.time()
        if left < 6:
            notes.append("time budget exhausted before %s" % n)
            break
        ok, how = False, ""
        if soffice:
            try:
                subprocess.run([soffice, "-env:UserInstallation=file://" + home, "--headless", "--convert-to", "pdf",
                                "--outdir", OUT, d], capture_output=True, timeout=min(35, left))
                ok, how = os.path.exists(pdf) and os.path.getsize(pdf) > 500, "libreoffice"
            except Exception as e:
                notes.append("soffice: %s" % str(e)[:80])
        md = os.path.join(OUT, n + ".md")
        if not ok and shutil.which("pandoc") and os.path.exists(md):
            for eng in ("xelatex", "wkhtmltopdf", "weasyprint"):
                if shutil.which(eng) and time.time() < t_end - 6:
                    try:
                        extra = ["-V", "CJKmainfont=Noto Serif CJK SC"] if eng == "xelatex" else []
                        subprocess.run(["pandoc", md, "-o", pdf, "--pdf-engine=" + eng] + extra, capture_output=True,
                                       timeout=max(5, min(30, t_end - time.time())))
                        ok, how = os.path.exists(pdf), "pandoc+" + eng
                    except Exception:
                        pass
                    if ok:
                        break
        if not ok:
            src = md if os.path.exists(md) else None
            if src:
                pdf_fallback(pdf, read(src))
                ok, how = True, "plain-text fallback"
        if not ok:
            notes.append("no PDF for %s" % n)
            continue
        made.append(pdf)
        notes.append("%s.pdf via %s" % (n, how))
        if shutil.which("pdftoppm") and time.time() < t_end - 3:
            try:
                subprocess.run(["pdftoppm", "-png", "-r", "60", "-f", "1", "-l", "1", pdf, os.path.join(OUT, n + "_preview")],
                               capture_output=True, timeout=12)
                made += sorted(glob.glob(os.path.join(OUT, n + "_preview*.png")))
            except Exception:
                pass
    res = jload(os.path.join(OUT, "result.json"), {}) or {}
    made_rel = [os.path.relpath(m, OUT) for m in made]
    res["previews"] = {"files": made_rel, "renderer": sorted({n.split(" via ")[-1] for n in notes if " via " in n}) or notes}
    if isinstance(res.get("deliverable"), dict):
        res["deliverable"]["previews"] = made_rel
    jdump(os.path.join(OUT, "result.json"), res)
    print("render %s: %s | %s" % (now_tag(), ", ".join(os.path.basename(m) for m in made) or "none", "; ".join(notes)))


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "init":
        cmd_init(args)
    elif cmd == "show":
        cmd_show(args)
    elif cmd == "build":
        cmd_build(args)
    elif cmd == "render":
        cmd_render(args)
    elif cmd == "check":
        cmd_build(args, write_outputs=False)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
