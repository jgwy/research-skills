"""Shared helpers for the manuscript review kit (Python stdlib only).

Paths can be overridden for local testing: RV_INPUT (default /input), RV_WORK (default /app/work),
RV_OUTPUT (default /app/output).
"""
import json
import os
import re
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
INPUT = os.environ.get("RV_INPUT", "/input")
WORK = os.environ.get("RV_WORK", "/app/work")
OUTPUT = os.environ.get("RV_OUTPUT", "/app/output")
CORPUS = os.path.join(WORK, "corpus.json")
SCAN = os.path.join(WORK, "scan.json")
FIND_DIR = os.path.join(WORK, "findings")
PROFILE = os.path.join(SKILL_DIR, "profile.json")

SEVERITIES = ["critical", "major", "minor", "suggestion"]
SEV_ALIASES = {"high": "major", "severe": "critical", "fatal": "critical", "blocker": "critical", "serious": "major",
               "medium": "minor", "moderate": "minor", "mid": "minor", "low": "minor", "trivial": "suggestion",
               "info": "suggestion", "optional": "suggestion", "advisory": "suggestion", "重大": "major", "严重": "critical",
               "中": "minor", "一般": "minor", "轻微": "minor", "建议": "suggestion"}
NATURES = ["factual_error", "inconsistency", "insufficient_evidence", "method_flaw", "reporting_gap", "norm_issue",
           "suggestion"]
NAT_ALIASES = {"error": "factual_error", "fact_error": "factual_error", "factual": "factual_error",
               "contradiction": "inconsistency", "mismatch": "inconsistency", "unsupported": "insufficient_evidence",
               "overclaim": "insufficient_evidence", "evidence_gap": "insufficient_evidence", "design_flaw": "method_flaw",
               "method": "method_flaw", "missing": "reporting_gap", "incomplete_reporting": "reporting_gap",
               "reporting": "reporting_gap", "norm": "norm_issue", "compliance": "norm_issue", "normative": "norm_issue",
               "advice": "suggestion", "recommendation": "suggestion"}
CHECK_STATUSES = ["pass", "issue", "needs_review", "not_applicable", "not_checked"]
CHECK_ALIASES = {"ok": "pass", "passed": "pass", "fine": "pass", "no_issue": "pass", "problem": "issue", "fail": "issue",
                 "failed": "issue", "finding": "issue", "review": "needs_review", "uncertain": "needs_review",
                 "pending": "needs_review", "unclear": "needs_review", "na": "not_applicable", "n/a": "not_applicable",
                 "skip": "not_checked", "skipped": "not_checked", "unchecked": "not_checked"}


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def norm_enum(v, allowed, aliases):
    if v is None:
        return None
    s = str(v).strip().lower().replace("-", "_").replace(" ", "_")
    if s in allowed:
        return s
    return aliases.get(s) or aliases.get(s.replace("_", " ")) or aliases.get(str(v).strip())


_TRANS = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-",
          " ": " ", " ": " ", " ": " ", "ﬁ": "fi", "ﬂ": "fl", "­": "", "≤": "<=",
          "≥": ">="}


def norm_ws(s):
    s = unicodedata.normalize("NFKC", s or "")
    for a, b in _TRANS.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def norm_alnum(s):
    return re.sub(r"[^0-9a-z一-鿿]+", "", norm_ws(s).lower())


_ABBR = r"(?:et al|Fig|Figs|Eq|Eqs|Ref|Refs|e\.g|i\.e|vs|approx|ca|cf|No|Tab|Sect|al|Dr|St|Inc|Ltd|resp|min|max|wt|n|N)"


def split_sentences(text):
    """Sentence spans (start, end) inside text."""
    spans, start = [], 0
    for m in re.finditer(r"(?<=[.!?;])\s+(?=[A-Z0-9(\[\"'一-鿿])|(?<=[。！？；])|\n+", text):
        end = m.start()
        piece = text[start:end]
        if re.search(r"\b" + _ABBR + r"\.$", piece.strip()) and not m.group(0).startswith("\n"):
            continue
        if piece.strip():
            spans.append((start, end))
        start = m.end()
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans or [(0, len(text))]


def sentences(text):
    return [text[a:b].strip() for a, b in split_sentences(text)]


def locate(quote, para_text):
    """Preserve order, signed measurements, decimal points, inequalities and unit case."""
    text = norm_ws(para_text)
    fragment = norm_ws(quote).strip(" \"'").strip()
    parts = [p.strip() for p in fragment.split("...") if p.strip()]
    if not parts:
        return "empty", -1, -1
    pos, first, mode = 0, None, "verbatim"
    for part in parts:
        # Treat ordinary line-break spaces as equivalent. A leading operator or
        # trailing exponent carries meaning and must survive transcription.
        variants = [part]
        if len(part)>1 and part.endswith("."):
            variants.append(part[:-1])
        match = None
        for candidate in variants:
            pattern = r"\s+".join(re.escape(x) for x in candidate.split())
            if candidate[0].isdigit():
                pattern = r"(?<![\d.+%-])" + pattern
            if candidate[-1].isdigit():
                pattern += r"(?!\d|\.\d)"
            match = re.compile(pattern).search(text,pos)
            if match:
                break
            if not re.search(r"[\d<>=±]", candidate):
                match = re.compile(pattern,re.I).search(text,pos)
                if match:
                    mode = "verbatim_case"
                    break
        if match is None:
            return "not_found", -1, -1
        if first is None:
            first = match.start()
        pos = match.end()
    return ("verbatim_elided" if len(parts)>1 else mode), first, pos


def sentence_no(text, pos):
    t = norm_ws(text)
    for i, (a, b) in enumerate(split_sentences(t), 1):
        if a <= pos < b + 1:
            return i
    return None


def load_corpus():
    c = load_json(CORPUS)
    if not c:
        raise SystemExit("corpus missing: run scripts/ingest.py first")
    return c


def load_profile():
    return load_json(PROFILE, {}) or {}


def para_index(corpus):
    return {p["pid"]: p for p in corpus["paragraphs"]}


def loc_str(p, sent=None):
    bits = [p["pid"] + (f"#s{sent}" if sent else "")]
    if p.get("page"):
        bits.append(f"p.{p['page']}")
    if p.get("section"):
        bits.append(str(p["section"])[:40])
    return " ".join(bits)


def clip(s, n):
    s = norm_ws(s)
    return s if len(s) <= n else s[: n - 3] + "..."


def elapsed():
    """Seconds since ingest.py first ran (None if unknown)."""
    c = load_json(CORPUS, {}) or {}
    t = c.get("started_at")
    if not t:
        return None
    import time
    return int(time.time() - t)


SWEEP = [
    "recompute every results-table statistic and test with stats.py (t2 / paired / prepost / p / chi2 / ci); "
    "report each mismatch with its record id",
    "design: design type vs question, control and allocation, blinding and bias control, endpoints and hypotheses "
    "stated in advance",
    "variables: exposure/outcome/covariate definitions and measurement, cut-points, unit conversions, missing values, "
    "variable type vs model",
    "statistical methods: test vs data structure, distribution and independence; multiple comparisons, repeated "
    "measures, interactions, sensitivity analyses",
    "sample size: basis of the estimate, effect-size source, alpha and power; enrolled vs planned, losses and exclusions",
    "results reporting: effect sizes with CIs, exact p, statistics with df, tables and figures vs text vs abstract; "
    "citation support (OT1) and conclusions vs statistics (OT2)",
]


def pace_line():
    """One line telling the agent where it stands against the 900 s budget."""
    import glob
    e = elapsed()
    if e is None:
        return ""
    n = len(glob.glob(os.path.join(FIND_DIR, "*.json")))
    msg = f"[pace] {e}s since ingest; {n} batch file(s) written."
    if n == 0 and e > 360:
        msg = "!!! " + msg + " OVERDUE: stop investigating. Your NEXT call must write b1 (<= 6 findings + every check status)."
    elif n == 0 and e > 200:
        msg += " WRITE BATCH b1 NOW (checks for every item + the findings you already have), then finalize.py."
    elif e > 790:
        msg += " FINISH NOW: final finalize.py --render and a short reply."
    elif e > 700:
        msg += " Last batch (<= 6 findings): write it, finalize.py --render, finish."
    elif n:
        msg += " Confirm the remaining requested checks, resolve flagged evidence and finalize when complete."
    return msg


# ---------- case.json shape normalisation (output_contract and case id in any common form) ----------
CONTRACT_KEYS = ("output_contract", "outputContract", "expected_output", "expected_outputs", "outputs",
                 "required_outputs", "output_schema", "output_fields", "output_spec")
ID_KEYS = ("case_id", "caseId", "caseID", "case", "id")


def case_id_of(case):
    """(key, value) of the case identifier, value kept with its original type; looks one level deep too."""
    if not isinstance(case, dict):
        return "case_id", None
    for k in ID_KEYS:
        v = case.get(k)
        if v is not None and not isinstance(v, (dict, list)):
            return k, v
    for v in case.values():
        if isinstance(v, dict):
            for k in ID_KEYS[:3]:
                if v.get(k) is not None and not isinstance(v.get(k), (dict, list)):
                    return k, v[k]
    return "case_id", None


def _contract_raw(case):
    for k in CONTRACT_KEYS:
        if k in case and case[k] not in (None, "", [], {}):
            return case[k]
    for v in case.values():
        if isinstance(v, dict):
            for k in CONTRACT_KEYS:
                if k in v and v[k] not in (None, "", [], {}):
                    return v[k]
    return None


def contract_of(case):
    """Normalise output_contract to an ordered {field: spec string}. Accepts a dict, a JSON schema (properties /
    required), a list of strings or of dicts (name|key|field|id), a comma/semicolon/newline string or a JSON string,
    under the usual keys or nested one level deep."""
    raw = _contract_raw(case if isinstance(case, dict) else {})
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            pass
    out = {}

    def add(name, spec=""):
        name = str(name).strip().strip("`'\"")
        if name and name not in out:
            out[name] = spec if isinstance(spec, str) else json.dumps(spec, ensure_ascii=False)
    if isinstance(raw, dict):
        if isinstance(raw.get("properties"), dict):
            for k, v in raw["properties"].items():
                add(k, (v.get("description") or v.get("type") or "") if isinstance(v, dict) else v)
            for k in raw.get("required") or []:
                add(k)
        else:
            for k, v in raw.items():
                add(k, v)
    elif isinstance(raw, list):
        for x in raw:
            if isinstance(x, dict):
                n = x.get("name") or x.get("key") or x.get("field") or x.get("id")
                if n:
                    add(n, x.get("description") or x.get("desc") or x.get("type") or "")
            elif isinstance(x, str):
                n, _, d = x.partition(":")
                add(n, d.strip())
    elif isinstance(raw, str):
        for part in re.split(r"[,;\n，；、]+", raw):
            n, _, d = part.partition(":")
            if n.strip():
                add(n.split()[0] if " " in n.strip() and not d else n, d.strip())
    return out
