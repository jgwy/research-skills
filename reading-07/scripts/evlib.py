"""Shared helpers for the evidence-verification skill (stdlib only).

Paths can be overridden with environment variables for local testing:
  EV_INPUT (default /input), EV_WORK (default /app/work), EV_OUTPUT (default /app/output).
"""
import json
import os
import re
import unicodedata

INPUT = os.environ.get("EV_INPUT", "/input")
WORK = os.environ.get("EV_WORK", "/app/work")
OUTPUT = os.environ.get("EV_OUTPUT", "/app/output")
CORPUS = os.path.join(WORK, "corpus.json")
CLAIMS = os.path.join(WORK, "claims.json")
VERDICT_DIR = os.path.join(WORK, "verdicts")

VERDICTS = ["supported", "partially_supported", "contradicted", "insufficient_evidence"]
VERDICT_ALIASES = {
    "support": "supported", "supports": "supported", "fully_supported": "supported", "entailed": "supported",
    "partial": "partially_supported", "partially": "partially_supported", "partly_supported": "partially_supported",
    "partially supported": "partially_supported", "mixed": "partially_supported",
    "contradict": "contradicted", "contradicts": "contradicted", "refuted": "contradicted", "not_supported": "contradicted",
    "false": "contradicted",
    "insufficient": "insufficient_evidence", "not_reported": "insufficient_evidence", "unverifiable": "insufficient_evidence",
    "not_enough_info": "insufficient_evidence", "nei": "insufficient_evidence", "cannot_determine": "insufficient_evidence",
    "insufficient evidence": "insufficient_evidence", "unknown": "insufficient_evidence",
}
SUBCLAIM_TYPES = ["fact", "numeric", "comparison", "causal", "scope", "attribution", "significance", "method"]


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def norm_verdict(v):
    if v is None:
        return None
    s = str(v).strip().lower().replace("-", "_")
    if s in VERDICTS:
        return s
    s2 = s.replace("_", " ")
    return VERDICT_ALIASES.get(s, VERDICT_ALIASES.get(s2, VERDICT_ALIASES.get(s.replace(" ", "_"))))


_TRANS = {
    "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "−": "-",
    " ": " ", " ": " ", " ": " ", "ﬁ": "fi", "ﬂ": "fl", "­": "",
}


def norm_ws(s):
    s = unicodedata.normalize("NFKC", s or "")
    for a, b in _TRANS.items():
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def norm_alnum(s):
    return re.sub(r"[^0-9a-z一-鿿]+", "", norm_ws(s).lower())


_ABBR = r"(?:et al|Fig|Figs|Eq|Eqs|Ref|Refs|e\.g|i\.e|vs|approx|ca|cf|No|Tab|Sect|al|Dr|St|Inc|Ltd|resp|min|max|wt)"


def split_sentences(text):
    """Split a paragraph into sentences; returns list of (start, end) character offsets into text."""
    spans = []
    start = 0
    for m in re.finditer(r"(?<=[.!?。！？;])\s+(?=[A-Z0-9(\[\"'一-鿿])|(?<=[。！？])|\n+", text):
        end = m.start()
        piece = text[start:end]
        if re.search(_ABBR + r"\.$", piece.strip()) and not m.group(0).startswith("\n"):
            continue
        if piece.strip():
            spans.append((start, end))
        start = m.end()
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans or [(0, len(text))]


_NUM_RE = re.compile(r"(?<![A-Za-z])[-−]?\d[\d,]*(?:\.\d+)?")


def numbers_in(s):
    out = []
    for m in _NUM_RE.finditer(norm_ws(s)):
        t = m.group(0).replace(",", "").replace("−", "-")
        if re.fullmatch(r"-?\d+(\.\d+)?", t):
            out.append(t.lstrip("-") if t.startswith("-") and len(t) > 1 and False else t)
    return out


def num_variants(t):
    """Equivalent textual forms of a number for matching (5280 ~ 5,280; 32.0 ~ 32)."""
    v = {t}
    try:
        f = float(t)
        if f == int(f):
            v.add(str(int(f)))
            v.add(f"{int(f):,}")
        v.add(("%g" % f))
    except ValueError:
        pass
    return v


STOP = set("""a an the of in on at to for from by with and or as is are was were be been being this that these those it its
than then into over under between among within without about after before during per via which who whom whose what when
where while can could may might will would shall should do does did not no nor only also both either each all any some
such more most less least very much many other same their they them we our us he she his her has have had there here
study paper authors author results result show shows showed shown found find reported report data""".split())


def tokens(s):
    s = norm_ws(s).lower()
    toks = []
    for m in re.finditer(r"[a-z][a-z0-9\-]*|\d[\d,]*(?:\.\d+)?|[一-鿿]+", s):
        w = m.group(0)
        if re.match(r"[一-鿿]", w):
            toks.extend(w[i:i + 2] for i in range(max(1, len(w) - 1)))
            continue
        if w[0].isdigit():
            toks.append("#" + w.replace(",", ""))
            continue
        for part in [w] + (w.split("-") if "-" in w else []):
            if len(part) < 2 or part in STOP:
                continue
            toks.append(stem(part))
    return toks


def stem(w):
    for suf in ("ations", "ation", "ingly", "ness", "ments", "ment", "ities", "ity", "ings", "ing", "ies", "ied", "edly", "ed",
                "ly", "es", "s"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def load_corpus():
    c = load_json(CORPUS)
    if not c:
        raise SystemExit("corpus missing: run scripts/ingest.py first")
    return c


def para_index(corpus):
    return {p["pid"]: p for p in corpus["paragraphs"]}
