"""btbase.py: shared state, segmentation units, batch planning, translation parsing and checks for bt.py.

Split out of bt.py (behaviour unchanged) so that no skill file exceeds 40 KB. Not a CLI.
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

VERSION = "1.2.0"
DEFAULT_WORK = "/app/work/bt"
DEFAULT_OUT = "/app/output"
BUDGET_S = 900
LANG_NAME = {"en": "English", "zh": "Chinese"}
# Agent tools may prune output over 8192 chars to head 4 KB + tail 1 KB, so every view this script prints is
# kept under VIEW_LIMIT bytes and a batch's source text under BATCH_VIEW_BYTES.
VIEW_LIMIT = 6000
BATCH_VIEW_BYTES = 3900
# Long documents: batches grow (up to BATCH_VIEW_MAX source bytes, view up to BATCH_VIEW_LIMIT bytes, still under the
# 8192-char prune) so that a full paper needs about TARGET_BATCHES translation requests, not one per 3.9 KB.
BATCH_VIEW_MAX = 5400
BATCH_VIEW_LIMIT = 7600
TARGET_BATCHES = 16
# Budget guard: each bash call that runs bt.py counts as about one model request. Silent while the run is inside
# budget. On the last batch (or once all batches are written) the view says BUDGET = skip check/audit/fix and
# finalize directly, when the calls would pass CALL_SOFT or TIME_SOFT_S has passed. FINALIZE NOW at CALL_HARD calls
# or TIME_HARD_S. Assumed caps: 64 requests, 900 s; at a slow 50-70 tokens/s one batch reply takes 30-60 s, so the
# time limits leave room for the reply in flight, finalize (40 s previews) and the closing summary.
CALL_SOFT = 30
CALL_HARD = 36
TIME_SOFT_S = 360
TIME_HARD_S = 480
# bash calls may time out at 60 s: previews get at most this many seconds in total
RENDER_CAP_S = 40


# ================================================================ state

def wpath(a, *p):
    return Path(a.work).joinpath(*p)


def load_state(a):
    p = wpath(a, "state.json")
    if not p.exists():
        die("no state at %s: run `bt.py prepare` first" % p)
    return json.loads(p.read_text(encoding="utf-8"))


def save_state(a, st):
    p = wpath(a, "state.json")
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=0), encoding="utf-8")
    os.replace(tmp, p)


def die(msg):
    print("ERROR: " + msg)
    sys.exit(2)


def elapsed(st):
    return int(time.time() - st["started_at"])


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


# ================================================================ prepare

CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u2028\u2029\ud800-\udfff]")


def clean_text(t):
    """Source text as safe UTF-8: no NUL/control characters or lone surrogates (they break encoding and JSON)."""
    return CTRL_RE.sub(" ", t if isinstance(t, str) else ("" if t is None else str(t)))


def build_units(blocks, src_lang, translate_refs, scope, mode, draft_blocks):
    for b in list(blocks) + list(draft_blocks or []):
        b["text"] = clean_text(b.get("text"))
    units, paras = [], []
    in_refs = False
    scope_re = re.compile(scope, re.I) if scope else None
    draft_by_index = None
    if draft_blocks:
        if len(draft_blocks) == len(blocks):
            draft_by_index = [d["text"] for d in draft_blocks]
    for bi, b in enumerate(blocks):
        sec = b.get("section") or ""
        if re.search(r"^(references?|bibliography|\u53c2\u8003\u6587\u732e)\b", (b["text"] or "").strip(), re.I) \
                and len(b["text"]) < 40:
            in_refs = True
        typ = btcore.classify_unit(b["text"], sec if sec else ("References" if in_refs else None), b.get("kind"))
        if in_refs and typ == "para" and btcore.REF_ENTRY_RE.match(b["text"]):
            typ = "reference"
        policy = "translate"
        if typ == "equation" and not re.search(r"[A-Za-z]{2,}\d|\d[A-Za-z]{2,}", b["text"]):
            policy = "verbatim"  # clean formula: keep as is; garbled ones (kAexpEaRT) go to the model to rebuild
        if typ == "reference" and not translate_refs:
            policy = "verbatim"
        if typ == "table" and not re.search(r"[A-Za-z\u4e00-\u9fff]{2,}", b["text"]):
            policy = "verbatim"
        if scope_re and not (scope_re.search(sec) or scope_re.search(b["pid"])) and not (typ == "reference" and REFS_IN_SCOPE):
            policy = "out_of_scope"
        para = {"pid": b["pid"], "type": typ, "section": sec, "page": b.get("page"), "file": b.get("file"),
                "policy": policy, "units": [], "ocr": b.get("ocr", False)}
        text = b["text"]
        split = mode == "translate" and typ in ("para", "caption", "meta") and policy == "translate"
        sents = btcore.split_sentences(text, src_lang) if split else [text]
        if not sents:
            continue
        for k, s in enumerate(sents, 1):
            uid = b["pid"] if len(sents) == 1 else "%s#%d" % (b["pid"], k)
            u = {"id": uid, "pid": b["pid"], "k": k, "type": typ, "policy": policy, "src": s}
            if mode == "revise":
                u["base"] = s
            elif draft_by_index is not None:
                u["base"] = draft_by_index[bi]
            units.append(u)
            para["units"].append(uid)
        paras.append(para)
    return units, paras


AUDIT_OK_RE = re.compile(r"\b(consistent|as stated|matches|agrees?|checks out|correct|plausible)\b|"
                         r"\u4e00\u81f4|\u65e0\u8bef|\u543b\u5408|\u6b63\u786e", re.I)
AUDIT_BAD_RE = re.compile(r"inconsisten|not consistent|contradict|conflict|mismatch|differ|error|wrong|discrepan|"
                          r"should be|typo|missing|absent|unclear|ambigu|cannot|not match|does not|doesn't|incorrect|"
                          r"implausible|\u4e0d\u4e00\u81f4|\u77db\u76fe|\u9519|\u6709\u8bef|\u4e0d\u7b26|\u7f3a|"
                          r"\u4e0d\u6e05|\u5b58\u7591", re.I)


def is_audit_ok(n):
    """A SOURCE audit note that reports agreement only (no conflict word) -> passed audit item, not a human check."""
    body = re.sub(r"^note\s*[:\uff1a]\s*", "", n or "", flags=re.I)
    if not re.match(r"SOURCE\s*[:\uff1a]", body, re.I):
        return False
    return bool(AUDIT_OK_RE.search(body)) and not AUDIT_BAD_RE.search(body)


EQ_GREEK = {"alpha": "\u03b1", "beta": "\u03b2", "gamma": "\u03b3", "delta": "\u03b4", "epsilon": "\u03b5",
            "varepsilon": "\u03b5", "theta": "\u03b8", "lambda": "\u03bb", "mu": "\u03bc", "nu": "\u03bd",
            "xi": "\u03be", "pi": "\u03c0", "rho": "\u03c1", "sigma": "\u03c3", "tau": "\u03c4", "phi": "\u03c6",
            "varphi": "\u03c6", "psi": "\u03c8", "omega": "\u03c9", "Delta": "\u0394", "Sigma": "\u03a3",
            "Omega": "\u03a9", "Phi": "\u03a6", "Gamma": "\u0393", "Lambda": "\u039b"}
EQ_OPS = {"/": "division/fraction bar", "\u221a": "square root", "\u00b7": "multiplication dot",
          "\u2044": "fraction (e.g. 1/2)", "^": "exponent", "frac": "fraction", "sqrt": "square root"}


def _eq_norm(t):
    import unicodedata
    t = re.sub(r"\\([A-Za-z]+)", lambda m: EQ_GREEK.get(m.group(1), " %s " % m.group(1) if m.group(1) in
                                                       ("frac", "sqrt") else m.group(1) if m.group(1) in
                                                       ("ln", "log", "exp", "sin", "cos", "tan", "arctan", "max",
                                                        "min", "lim", "sum", "int") else " "), t or "")
    t = unicodedata.normalize("NFKC", t).replace("\u03d5", "\u03c6")
    sym = re.findall(r"[A-Za-z0-9\u0370-\u03ff\u2032\u211b]", re.sub(r"\b(frac|sqrt)\b", " ", t))
    ops = Counter(c for c in re.findall(r"/|\u221a|\u2044|\^", t))  # an explicit product dot is not an inference
    ops.update(re.findall(r"\b(frac|sqrt)\b", t))
    return sym, ops


def eq_repair_flag(src, tgt):
    """Specific, verifiable description of what a formula rebuild changed: (kind, text). kind 'layout' = every
    letter/digit of the flattened source kept in the same order and no operator added; otherwise 'inferred' with
    the exact symbols added or dropped and the operators that the flattened text did not print."""
    import difflib
    s_sym, s_ops = _eq_norm(src)
    t_sym, t_ops = _eq_norm(tgt)
    added, dropped = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, s_sym, t_sym, autojunk=False).get_opcodes():
        if op in ("delete", "replace"):
            dropped.append("".join(s_sym[i1:i2]))
        if op in ("insert", "replace"):
            added.append("".join(t_sym[j1:j2]))
    new_ops = [EQ_OPS.get(o, o) for o in (t_ops - s_ops)]
    if not added and not dropped and not new_ops:
        return "layout", ("layout only: every letter and digit of the flattened source is kept in the same order and "
                          "no operator was added; only sub/superscript placement was restored")
    parts = []
    if new_ops:
        parts.append("operators not printed in the flattened source were inferred: %s" % ", ".join(sorted(set(new_ops))))
    if added:
        parts.append("symbols added: %s" % ", ".join("'%s'" % x for x in added[:6]))
    if dropped:
        parts.append("symbols dropped: %s" % ", ".join("'%s'" % x for x in dropped[:6]))
    return "inferred", "INFERRED structure: " + "; ".join(parts)


def table_rows_match(sl, tl):
    """Body rows must keep their non-empty cells one-to-one. Allowed: a two-row source header merged into one
    target header row (up to 2 leading source rows absorbed) and blank cells added for row-spanned labels."""
    def filled(r):
        return sum(1 for c in r.strip().strip("|").split("|") if c.strip())
    extra = len(sl) - len(tl)
    if extra < 0 or extra > 2 or not tl:
        return False
    if extra == 0 and [r.count("|") for r in sl] == [r.count("|") for r in tl]:
        return True
    return [filled(r) for r in sl[extra + 1:]] == [filled(r) for r in tl[1:]]


# result.json size budget. Results of this size stay easy to read back; a very long paper can
# produce a result.json several times larger (one claim per sentence with source and target text). Above the budget
# the claims are compacted step by step (texts clipped, then one claim per paragraph); the full texts stay in
# translation.md / bilingual.md / alignment.csv, which result.json lists.
RESULT_BUDGET_BYTES = 90000


def _clip_claims(claims, n):
    return [dict(c, evidence=clip(c.get("evidence") or "", n), result=clip(c.get("result") or "", n)) for c in claims]


def _claims_by_paragraph(claims, n):
    out, by = [], OrderedDict()
    for c in claims:
        by.setdefault(c.get("source_id"), []).append(c)
    for pid, cs in by.items():
        loc = cs[0].get("location", "") if len(cs) == 1 else "%s .. %s" % (cs[0].get("location", ""), cs[-1].get("location", ""))
        chk = sorted({x for c in cs for x in (c.get("check") or "pass").split(", ") if x and x != "pass"}) or ["pass"]
        out.append({"kind": "translation_paragraph", "evidence": clip(" ".join(c.get("evidence") or "" for c in cs), n),
                    "source_id": pid, "location": loc, "result": clip("".join(c.get("result") or "" for c in cs), n),
                    "check": ", ".join(chk), "units": len(cs)})
    return out


def fit_result_json(res, post=lambda s: s):
    """Serialise result.json within RESULT_BUDGET_BYTES (never fails: the last step always fits a summary)."""
    def dump(r):
        return post(json.dumps(r, ensure_ascii=False, indent=1))
    txt = dump(res)
    if len(txt.encode("utf-8")) <= RESULT_BUDGET_BYTES or not isinstance(res.get("claims"), list):
        return txt
    claims = res["claims"]
    note = ("result.json kept under %d KB: claims compacted (%s); the full source and target text of every unit is in "
            "bilingual.md, alignment.csv and translation.md")
    steps = [("texts clipped to 400 chars", lambda: _clip_claims(claims, 400)),
             ("texts clipped to 200 chars", lambda: _clip_claims(claims, 200)),
             ("one claim per paragraph, texts clipped to 300 chars", lambda: _claims_by_paragraph(claims, 300)),
             ("one claim per paragraph, texts clipped to 120 chars", lambda: _claims_by_paragraph(claims, 120))]
    for how, f in steps:
        r = OrderedDict(res)
        r["claims"] = f()
        r.setdefault("run_report", {})
        r["run_report"] = dict(r["run_report"], result_json_compaction=note % (RESULT_BUDGET_BYTES // 1000, how))
        txt = dump(r)
        if len(txt.encode("utf-8")) <= RESULT_BUDGET_BYTES:
            return txt
    d = r.get("result")
    if isinstance(d, dict) and isinstance(d.get("translated_text"), str) and len(d["translated_text"]) > 30000:
        r["result"] = dict(d, translated_text=d["translated_text"][:30000] + "\n[truncated to keep result.json small; "
                           "full text in translation.md]")
    return dump(r)


ID_RANGE_RE = re.compile(r"([A-Za-z][\w.]*-[A-Za-z]*\d+)\s*(?:\u81f3|\u5230|~|\uff5e|\u2013|\u2014|-|to|through)\s*"
                         r"([A-Za-z][\w.]*-[A-Za-z]*\d+)", re.I)


REFS_IN_SCOPE = False
REFS_NAMED_RE = re.compile(r"\u53c2\u8003\u6587\u732e|\breferences?\b|\bbibliograph", re.I)


def scope_from_instruction(instruction, blocks, notes):
    """An instruction that names a paragraph-id range ('X01-P014 \u81f3 X01-P022') scopes the run to exactly those
    ids (several ranges and single named ids are united; the title joins only when the instruction mentions it). Returns an anchored id
    regex for build_units, or None when no range of real material ids is named."""
    order = [b["pid"] for b in blocks]
    pos = {pid: i for i, pid in enumerate(order)}
    keep = set()
    for m in ID_RANGE_RE.finditer(instruction or ""):
        i, j = pos.get(m.group(1)), pos.get(m.group(2))
        if i is not None and j is not None and i <= j:
            keep.update(order[i:j + 1])
    if not keep:
        return None
    for m in re.finditer(r"[A-Za-z][\w.]*-[A-Za-z]*\d+", instruction or ""):
        if m.group(0) in pos:
            keep.add(m.group(0))  # a single id named next to the range ('abstract (X01-P001) and X01-P002 to P006')
    global REFS_IN_SCOPE
    if REFS_NAMED_RE.search(instruction or ""):
        REFS_IN_SCOPE = True  # 'A-P014 to A-P022 and the references': reference entries join the scope
        notes.append("the instruction names the references next to the id range: reference entries are in scope")
    if "TITLE" in pos and re.search(r"\u6807\u9898|\btitle\b", instruction or "", re.I):
        keep.add("TITLE")
    ids = [p for p in order if p in keep]
    notes.insert(0, "scope taken from the instruction's id range: %d paragraphs (%s ... %s); everything else is out of "
                 "scope (re-run prepare with --scope to override)" % (len(ids), ids[0], ids[-1]))
    return "^(?:%s)$" % "|".join(re.escape(p) for p in ids)


def unit_view_bytes(u):
    """Bytes one unit costs in a batch view ('@@ id [type]' line + source + CURRENT line)."""
    n = len(u["id"]) + 16 + len(u["src"].encode("utf-8"))
    if "base" in u:
        n += 12 + len((u["base"] or "").encode("utf-8"))
    return n


def plan_batches(units, src_lang, batch_words, max_bytes=BATCH_VIEW_BYTES):
    """Batches of whole paragraphs where possible, capped by words AND by view bytes (tool output >8 KB is pruned
    by agent tools, so a batch view must stay well under it). A paragraph larger than the cap is split between
    sentence units; a single oversized unit gets a batch of its own."""
    batches, cur, words, nbytes, last_pid = [], [], 0, 0, None
    for u in units:
        if u["policy"] != "translate":
            continue
        w = len(u["src"].split()) if src_lang == "en" else int(len(u["src"]) / 1.6)
        b = unit_view_bytes(u)
        over_bytes = nbytes + b > max_bytes
        if cur and (over_bytes or (words + w > batch_words and u["pid"] != last_pid)):
            batches.append(cur)
            cur, words, nbytes = [], 0, 0
        cur.append(u["id"])
        words += w
        nbytes += b
        last_pid = u["pid"]
    if cur:
        batches.append(cur)
    return batches


def plan_batches_balanced(units, src_lang, batch_words, max_bytes=BATCH_VIEW_BYTES):
    """Same number of batches as the greedy plan, but evened out (no 2-unit tail batch costing a whole request)."""
    first = plan_batches(units, src_lang, batch_words, max_bytes)
    n = len(first)
    if n < 2:
        return first
    tr = [u for u in units if u["policy"] == "translate"]
    total_b = sum(unit_view_bytes(u) for u in tr)
    total_w = sum(len(u["src"].split()) if src_lang == "en" else int(len(u["src"]) / 1.6) for u in tr)
    best = first
    for slack in (1.04, 1.10, 1.18):
        mb = min(max_bytes, int(total_b / n * slack) + 1)
        bw = min(batch_words, int(total_w / n * slack) + 1)
        cand = plan_batches(units, src_lang, bw, mb)
        if len(cand) <= n:
            best = cand
            break
    return best


def emit(head, tail=(), limit=VIEW_LIMIT, more=None):
    """Print head + tail lines within `limit` bytes; head lines are dropped from the end first (tail = the batch
    view, never cut). `more` names where the full text is."""
    tail_txt = "\n".join(tail)
    budget = limit - len(tail_txt.encode("utf-8")) - 120
    out, used, cut = [], 0, 0
    for ln in head:
        n = len(ln.encode("utf-8")) + 1
        if used + n > budget:
            cut += 1
            continue
        out.append(ln)
        used += n
    if cut:
        out.append("[... %d line(s) not shown to keep this view under %d bytes%s]" % (
            cut, limit, ("; full text: " + more) if more else ""))
    txt = "\n".join(out)
    if tail_txt:
        txt = (txt + "\n" + tail_txt) if txt else tail_txt
    print(txt)


def load_term_bank():
    p = HERE.parent / "resources" / "term_bank.txt"
    bank = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) >= 2:
                bank.setdefault(cols[0].strip().lower(), []).append(
                    {"zh": cols[1].strip(), "domain": cols[2].strip() if len(cols) > 2 else "",
                     "note": cols[3].strip() if len(cols) > 3 else ""})
    return bank


def short_cand(line):
    """'term (ABBR)\\tcount\\tkind\\tfirst=..[\\tbank: x]' -> 'term (ABBR) x3 [bank: x]'."""
    c = line.split("\t")
    s = c[0] + (" x%s" % c[1] if len(c) > 1 and c[1] else "")
    if len(c) > 4 and c[4].startswith("bank:"):
        s += " [%s]" % c[4]
    return s


def invariants(text):
    nums = btcore.extract_numbers(text)
    cites = btcore.extract_citations(text)
    return {"numbers": [n["raw"] for n in nums], "units": sorted(set(btcore.extract_units(text))),
            "cite_numbers": sorted(cites["numeric"]), "cite_author_year": [" ".join(x) for x in cites["author_year"]]}


# ================================================================ glossary

def load_glossary(st, a):
    entries, conflicts = [], []
    seen = {}
    stale = re.compile(r"legacy|deprecated|obsolete|old|outdated|do not use|avoid|旧|废弃|弃用|不推荐", re.I)
    for s, t, n in st.get("glossary_supplied", []):
        targets = [x.strip() for x in t.split("|") if x.strip()]
        if s.lower() in seen:
            prev = seen[s.lower()]
            if set(targets) != set(prev["targets"]):
                # one supplied glossary gives two renderings: lock one, report the other for human confirmation
                new_wins = bool(stale.search(prev.get("raw_note") or "")) and not stale.search(n or "")
                kept, dropped = (targets, prev["targets"]) if new_wins else (prev["targets"], targets)
                conflicts.append("supplied glossary gives '%s' two renderings %s vs %s (notes: '%s' / '%s'); "
                                 "locked %s, not used %s" % (s, prev["targets"], targets, prev.get("raw_note") or "",
                                                             n or "", kept, dropped))
                if new_wins:
                    prev.update({"targets": targets, "raw_note": n})
            continue
        e = {"source": s, "targets": targets, "keep": False,
             "note": "supplied by case", "origin": "case", "raw_note": n}
        entries.append(e)
        seen[s.lower()] = e
    p = wpath(a, "glossary_work.txt")
    if p.exists():
        for ln, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cols = [c.strip() for c in re.split(r"\t|\s{2,}|\s*->\s*|\s*=>\s*", line, maxsplit=2)]
            if len(cols) < 2 or not cols[0] or not cols[1]:
                continue
            src = re.sub(r"\s*\([A-Z][A-Za-z0-9\-]*\)$", "", cols[0]) if not cols[0].isupper() else cols[0]
            note = cols[2] if len(cols) > 2 else ""
            targets = [x.strip() for x in cols[1].split("|") if x.strip()]
            keep = "keep" in note.lower() or targets == [src]
            if src.lower() in seen:
                prev = seen[src.lower()]
                if prev["origin"] == "case" and set(targets) != set(prev["targets"]):
                    conflicts.append("glossary_work.txt line %d: '%s' -> %s conflicts with supplied %s; supplied kept"
                                     % (ln, src, targets, prev["targets"]))
                    continue
                if set(targets) != set(prev["targets"]):
                    conflicts.append("glossary_work.txt line %d: '%s' defined twice (%s vs %s); later kept"
                                     % (ln, src, prev["targets"], targets))
                    prev.update({"targets": targets, "keep": keep, "note": note})
                continue
            e = {"source": src, "targets": targets, "keep": keep, "note": note, "origin": "glossary_work.txt:%d" % ln}
            entries.append(e)
            seen[src.lower()] = e
    return entries, conflicts


# ================================================================ translations

HDR_RE = re.compile(r"^\s*@@\s*([A-Za-z0-9_\-:.#]+)\s*(.*)$")
TAG_RE = re.compile(r"^\s*\[(?:heading|caption|table|equation|reference|meta|para)\]\s*", re.I)
WAIVE_RE = re.compile(r"^\s*!!\s*([A-Za-z0-9_\-:.#]+)\s+([a-z_]+)\s*:?\s*(.*)$")


def parse_trans(text):
    entries, notes, waivers, order = OrderedDict(), {}, [], []
    cur = None
    for line in text.splitlines():
        m = WAIVE_RE.match(line)
        if m:
            waivers.append({"id": m.group(1), "kind": m.group(2), "reason": m.group(3).strip()})
            continue
        m = HDR_RE.match(line)
        if m:
            cur = m.group(1)
            rest = TAG_RE.sub("", m.group(2))  # a copied view tag ('@@ ID [table]') is not text
            entries[cur] = [rest] if rest.strip() else []
            order.append(cur)
            continue
        if line.lstrip().startswith("%%"):
            if cur:
                notes.setdefault(cur, []).append(line.lstrip()[2:].strip())
            continue
        if cur is not None:
            entries[cur].append(line)
    out = OrderedDict()
    for k, v in entries.items():
        out[k] = "\n".join(v).strip()
    return out, notes, waivers


def resolve_id(uid, known, hint_ids=None):
    if uid in known:
        return uid
    # tolerate lost prefixes / different separators
    cands = [k for k in (hint_ids or known) if k.endswith(uid) or k.replace("#", ".") == uid
             or k.replace("#", "_") == uid]
    return cands[0] if len(cands) == 1 else None


def collect_versions(st, a):
    """versions[uid] = list of {file, text, reasons}; plus notes, waivers, unknown ids."""
    known = {u["id"] for u in st["units"]}
    versions, notes, waivers, unknown = {}, {}, [], []
    files = sorted(wpath(a, "trans").glob("*.txt"), key=lambda p: (0 if p.name.startswith("batch") else 1, p.name))
    for f in files:
        entries, nts, wv = parse_trans(f.read_text(encoding="utf-8", errors="replace"))
        for uid, txt in entries.items():
            rid = resolve_id(uid, known)
            if rid is None:
                unknown.append("%s (%s)" % (uid, f.name))
                continue
            reasons = []
            for n in nts.get(uid, []):
                if re.match(r"(reason|\u539f\u56e0)\s*[:\uff1a]", n, re.I):
                    reasons.append(re.sub(r"^(reason|\u539f\u56e0)\s*[:\uff1a]\s*", "", n, flags=re.I))
                elif re.match(r"^(note|\u5907\u6ce8)?\s*[:\uff1a]?\s*$", n, re.I):
                    continue  # empty note line: ignore
                elif re.match(r"^(note\s*[:\uff1a]\s*)?(-|clear|withdraw(n)?|\u64a4\u56de)\s*$", n, re.I):
                    notes.pop(rid, None)  # '%% note: -' withdraws this unit's earlier notes
                else:
                    notes.setdefault(rid, []).append(n)
            if txt == "" and f.name.startswith("fix"):
                continue
            versions.setdefault(rid, []).append({"file": f.name, "text": txt, "reasons": reasons})
        for w in wv:
            rid = resolve_id(w["id"], known)
            if rid:
                w["id"] = rid
                w["file"] = f.name
                waivers.append(w)
    return versions, notes, waivers, unknown


def current_targets(st, versions):
    """uid -> final target text ('' when missing), plus merged flags."""
    tgt = {}
    for u in st["units"]:
        if u["policy"] in ("verbatim",):
            tgt[u["id"]] = u["src"]
        elif u["policy"] == "out_of_scope":
            tgt[u["id"]] = None
        elif versions.get(u["id"]):
            tgt[u["id"]] = versions[u["id"]][-1]["text"]
        elif "base" in u:
            tgt[u["id"]] = u["base"] if u["k"] == 1 else "="
        else:
            tgt[u["id"]] = ""
    return tgt


def first_targets(st, versions):
    tgt = {}
    for u in st["units"]:
        if u["policy"] == "verbatim":
            tgt[u["id"]] = u["src"]
        elif u["policy"] == "out_of_scope":
            tgt[u["id"]] = None
        elif versions.get(u["id"]):
            tgt[u["id"]] = versions[u["id"]][0]["text"]
        elif "base" in u:
            tgt[u["id"]] = u["base"] if u["k"] == 1 else "="
        else:
            tgt[u["id"]] = ""
    return tgt


# ================================================================ checking

def check_groups(st):
    """Group units so that '=' merges are checked against the combined translation."""
    return [u for u in st["units"]]


def run_checks(st, a, targets, glossary, waivers, only=None):
    """Return list of issues {id, kind, sev, msg} and per-unit glossary hits and fact records."""
    units = st["units"]
    src_l, tgt_l = st["src_lang"], st["tgt_lang"]
    allowed = set()
    for g in glossary:
        allowed.update(g["targets"])
        if g.get("keep"):
            allowed.add(g["source"])
    issues, hits_all, facts = [], [], []
    waived = {(w["id"], w["kind"]) for w in waivers}
    i = 0
    while i < len(units):
        u = units[i]
        grp = [u]
        j = i + 1
        while j < len(units) and units[j]["pid"] == u["pid"] and (targets.get(units[j]["id"]) or "").strip() == "=":
            grp.append(units[j])
            j += 1
        i = j
        if only and not any(g["id"] in only for g in grp):
            continue
        if u["policy"] in ("out_of_scope",):
            continue
        uid = u["id"]
        src = (" " if src_l == "en" else "").join(g["src"] for g in grp)
        tgt = targets.get(uid)
        if u["policy"] == "verbatim":
            continue
        if tgt is None or not tgt.strip() or tgt.strip() == "=":
            issues.append({"id": uid, "kind": "missing", "sev": "error", "msg": "no translation yet"})
            continue
        found, hits = btcore.check_pair(src, tgt, src_l, tgt_l, glossary, allowed)
        if u["type"] == "table":
            sl, tl = src.strip().split("\n"), tgt.strip().split("\n")
            if not table_rows_match(sl, tl):
                found.append(("table_structure", "error", "table rows/cells differ (%d vs %d rows)" % (len(sl), len(tl))))
        if u["type"] == "heading":
            found = [f for f in found if f[0] not in ("length_short", "length_long", "hedge_added")]
        if u["type"] == "equation":  # a rebuilt formula (x², exp) adds digits by design
            found = [f for f in found if f[0] not in ("number_added", "number_format", "length_short", "length_long")]
        for kind, sev, msg in found:
            if (uid, kind) in waived or (uid, "all") in waived:
                sev = "waived"
            issues.append({"id": uid, "kind": kind, "sev": sev, "msg": msg})
        hits_all += [(uid, h[0], h[1]) for h in hits]
        # fact records
        bad_kinds = {f[0] for f in found}
        for n in btcore.extract_numbers(src):
            facts.append({"unit": uid, "kind": "number", "value": n["raw"],
                          "status": "check" if bad_kinds & {"number_missing", "number_changed", "number_sign"}
                          and n["raw"] in " ".join(f[2] for f in found) else "preserved"})
        for un in sorted(set(btcore.extract_units(src))):
            facts.append({"unit": uid, "kind": "unit", "value": un,
                          "status": "check" if any(f[0] == "unit_missing" and "'%s'" % un in f[2] for f in found)
                          else "preserved"})
        c = btcore.extract_citations(src)
        if c["numeric"]:
            facts.append({"unit": uid, "kind": "citation", "value": "[" + ",".join(str(x) for x in sorted(c["numeric"])) + "]",
                          "status": "check" if "citation_missing" in bad_kinds or "citation_added" in bad_kinds
                          else "preserved"})
        for name, year in c["author_year"]:
            facts.append({"unit": uid, "kind": "citation", "value": "%s %s" % (name, year),
                          "status": "check" if "citation_author_year" in bad_kinds else "preserved"})
    return issues, hits_all, facts


def summarize(issues):
    c = Counter((i["sev"], i["kind"]) for i in issues)
    return {"errors": sum(v for (s, k), v in c.items() if s == "error"),
            "warnings": sum(v for (s, k), v in c.items() if s == "warn"),
            "waived": sum(v for (s, k), v in c.items() if s == "waived"),
            "by_kind": {"%s:%s" % (s, k): v for (s, k), v in sorted(c.items())}}


# ================================================================ batches

def batch_status(st, versions):
    done = []
    for b in st["batches"]:
        done.append(all(versions.get(uid) or any(u["id"] == uid and "base" in u for u in st["units"]) for uid in b))
    return done


def batch_view(st, idx, first=False):
    """Lines of the view for batch idx (kept under VIEW_LIMIT by plan_batches); [] + done line when finished."""
    if idx >= len(st["batches"]):
        return ["ALL %d BATCHES WRITTEN. NEXT: python3 %s check" % (len(st["batches"]), script())]
    ids = st["batches"][idx]
    umap = {u["id"]: u for u in st["units"]}
    words = sum(len(umap[i]["src"].split()) if st["src_lang"] == "en" else int(len(umap[i]["src"]) / 1.6)
                for i in ids)
    src_n, tgt_n = LANG_NAME[st["src_lang"]], LANG_NAME[st["tgt_lang"]]
    mode = st["mode"]
    L = ["=== BATCH %d/%d: %d units, ~%d words, %s -> %s, mode=%s, elapsed %ds of %ds ===" % (
        idx + 1, len(st["batches"]), len(ids), words, src_n, tgt_n, mode, elapsed(st), BUDGET_S)]
    # glossary terms present in this batch
    gl = st.get("_glossary_cache") or []
    blob = " ".join(umap[i]["src"] for i in ids)
    present = []
    for g in gl:
        if btcore.term_pattern(g["source"], st["src_lang"]).search(blob):
            alts = list(dict.fromkeys(g["targets"] + ([g["source"]] if g.get("keep") else [])))
            present.append(g["source"] if alts == [g["source"]] else "%s=%s" % (g["source"], "|".join(alts)))
    if present:
        L.append(clip("LOCKED TERMS HERE: " + "; ".join(present), 700))
    if first or idx == 0:
        if mode == "translate":
            L.append("RULES: '@@ ID' line, then the full %s text of that unit; every ID, in order; no summary or omission;"
                     " copy numbers/units/[n]/symbols exactly; keep hedges, negations, association-vs-cause at the same "
                     "strength; use locked terms. Write natural %s academic prose, not English word order: read the whole "
                     "paragraph first, restructure across its sentences and put the merged text on the first unit with '=' "
                     "for the others; every sentence needs a predicate; repair source fragments. Source errors (typos, "
                     "implausible values, missing parts) get '%%%% note: SOURCE: ...'; other doubts '%%%% note: ...'."
                     % (tgt_n, tgt_n))
        else:
            L.append("RULES (%s): write '@@ ID' + revised text ONLY for units you change, each followed by "
                     "'%%%% reason: why'. Unwritten units keep CURRENT. Nothing to change: send NO CHANGES." % mode)
    for i in ids:
        u = umap[i]
        tag = "" if u["type"] in ("para",) else " [%s]" % u["type"]
        L.append("@@ %s%s" % (i, tag))
        L.append(u["src"])
        if "base" in u and u["k"] == 1 and mode != "revise":
            L.append("  CURRENT: " + u["base"].replace("\n", " "))
    L.append("=== END BATCH %d. Submit: python3 %s next <<'BT_END' ... BT_END" % (idx + 1, script()))
    return L


def print_batch(st, idx, first=False, head=()):
    emit(list(head), batch_view(st, idx, first), limit=BATCH_VIEW_LIMIT, more=str(Path(st["work"]) / "qa_last.json"))


def batch_bytes_for(units):
    """Source bytes per batch: 3.9 KB for short texts (unchanged), larger for long ones so the batch count stays
    near TARGET_BATCHES, never above BATCH_VIEW_MAX."""
    total_b = sum(unit_view_bytes(u) for u in units if u["policy"] == "translate")
    return max(BATCH_VIEW_BYTES, min(BATCH_VIEW_MAX, int(total_b / TARGET_BATCHES) + 1))


def count_call(st):
    st["calls"] = int(st.get("calls", 0)) + 1
    return st["calls"]


def budget_line(st, remaining_batches):
    """'' while the run is inside budget (no counts are shown: they only distract); otherwise one instruction line."""
    calls, el = int(st.get("calls", 0)), elapsed(st)
    if calls >= CALL_HARD or el >= TIME_HARD_S:
        return ("FINALIZE NOW (budget guard, ~%ds elapsed): run `python3 %s finalize` as your next call and stop; "
                "untranslated units are reported as pending (status partial)." % (el, script()))
    if remaining_batches <= 1 and (calls + remaining_batches + 3 > CALL_SOFT or el >= TIME_SOFT_S):
        return ("BUDGET (~%ds elapsed): skip `check`/`audit`/`fix`; %s run `python3 %s finalize` (it lists every open "
                "checker flag for human review)." % (el, "after this last batch" if remaining_batches else "now",
                                                     script()))
    return ""


def refuse_reason(st, cmd):
    """Hard enforcement of the budget: '' = run the command; otherwise the one line printed instead of running it."""
    calls, el = int(st.get("calls", 0)), elapsed(st)
    if cmd in ("finalize", "status", "selftest", "prepare"):
        return ""
    if st.get("finalized") and (calls >= CALL_SOFT or el >= TIME_SOFT_S):
        return ("REFUSED (budget guard: %d script calls, ~%ds): the outputs are final. Stop now and reply with a "
                "3-line summary; make no further tool calls." % (calls, el))
    if calls > CALL_HARD or el >= TIME_HARD_S + 120:
        return ("REFUSED (budget guard: %d script calls, ~%ds): run `python3 %s finalize` now, then stop."
                % (calls, el, script()))
    return ""


def tick_calls(a):
    """Count bash calls that use this script (chained commands within 3 s of each other count once); return the
    budget guard's refusal line ('' = go ahead)."""
    try:
        st = load_state(a)
    except SystemExit:
        return ""
    now_ = time.time()
    if now_ - float(st.get("last_call_t", 0)) > 3:
        count_call(st)
    st["last_call_t"] = now_
    save_state(a, st)
    return refuse_reason(st, a.cmd)


def script():
    return str(HERE / "bt.py")  # the CLI entry point (this module was split out of bt.py)


def read_stdin():
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return ""
        r, _, _ = select.select([sys.stdin], [], [], 1.0)
        if not r:
            return ""
        return sys.stdin.read()
    except Exception:  # noqa: BLE001
        return ""


def ingest(a, st, prefix, text):
    if not text.strip():
        return None
    key = "trans_seq" if prefix == "batch" else "fix_seq"
    st[key] = st.get(key, 0) + 1
    p = wpath(a, "trans", "%s_%03d.txt" % (prefix, st[key]))
    atomic_write(p, text)
    return p


def clip(s, n):
    s = (s or "").replace("\n", " / ")
    return s if len(s) <= n else s[:n] + "..."
