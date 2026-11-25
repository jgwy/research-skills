#!/usr/bin/env python3
"""bk_score: deterministic 0/1/2 rule scorer for source-conditioned reading benchmark items (standard library only).

Standalone and copyable. Score real agent answers against an item set:

    python3 bk_score.py --items itemset.json --responses responses.json --out score_dir [--agent NAME]

responses.json: {"<item_id>": "<answer text>", ...} or [{"item_id": .., "response": ..}, ...]
Writes score_dir/scores.jsonl (one row per item: score, reasons, flags, response sha256) and score_dir/summary.json.

Rule (same for every item; per-item text is in the card's scoring_rule):
  2 = every key fact found AND a correct source paragraph id cited AND no forbidden pattern
  1 = every core fact found but citation or a non-core fact missing, OR at least half the facts found with a citation
  0 = otherwise, or a forbidden pattern found, or empty / malformed output
A key fact is found when one of its `accept` strings occurs in the normalised answer, or when a number in the answer
equals `numeric.value` within `numeric.rel_tol` / `numeric.abs_tol`. For unanswerable items (answerable=false) the
key fact is a "not reported" statement (default phrase list below, extendable per card).
"""
import argparse, hashlib, json, math, os, re, sys, unicodedata

SCORER_VERSION = "bk-score 1.6.0"
MAX_CHARS = 4000
BIND_WINDOW = 80
NOT_REPORTED = ["not reported", "not stated", "not provided", "not given", "not mentioned", "no data", "not available",
                "does not report", "do not report", "does not state", "does not provide", "not specified",
                "cannot be determined", "can not be determined", "undeterminable", "insufficient evidence",
                "未报告", "未提供", "未给出", "未说明", "未提及", "没有报告", "没有提供", "无法判断", "无法确定", "材料未", "原文未"]
NUM_RE = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)*(?:\s*(?:[x×·⋅*]\s*10\s*(?:\^\s*\(?[-+]?\d+\)?|\^?\(?[-+]\d+\)?|\*\*\s*[-+]?\d+)|[eE][-+]?\d+))?")


def norm(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = s.replace("−", "-").replace("–", "-").replace("—", "-").replace("µ", "μ")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def to_num(tok):
    t = tok.replace(" ", "")
    m = re.match(r"^([-+]?\d+(?:[.,]\d+)*)(?:[x×·⋅*]10(?:\^|\*\*)?\(?([-+]?\d+)\)?|[eE]([-+]?\d+))?$", t)
    if not m:
        return None
    base = m.group(1)
    if "," in base and "." in base:
        base = base.replace(",", "")
    elif base.count(",") == 1 and len(base.split(",")[1]) != 3:
        base = base.replace(",", ".")
    else:
        base = base.replace(",", "")
    try:
        v = float(base)
    except ValueError:
        return None
    e = m.group(2) or m.group(3)
    return v * 10 ** int(e) if e else v


# Text extracted from PDFs/HTML often loses superscripts: "1.23·10^4" arrives as "1.23·104", "3 × 10-4" as "3 × 10-4".
# Such a token also counts as mantissa x 10^exp (an alternate value with the same span), so an answer that copies the
# source notation verbatim is not scored as a wrong number.
LOST_RE = re.compile(r"(?<![\w.])([-+]?\d+(?:\.\d+)?)\s*[x×·⋅*]\s*10([-+]?[1-9]\d?)(?![\d.])")


def lost_superscripts(text_n):
    out = []
    for m in LOST_RE.finditer(text_n):
        try:
            out.append((float(m.group(1)) * 10 ** int(m.group(2)), m.start(), m.end()))
        except (ValueError, OverflowError):
            pass
    return out


def numbers(text):
    out = []
    tn = norm(text)
    for m in NUM_RE.finditer(tn):
        v = to_num(m.group(0))
        if v is not None:
            out.append(v)
    out += [v for v, a, b in lost_superscripts(tn)]
    return out


def num_match(v, spec):
    target = float(spec["value"])
    rel = float(spec.get("rel_tol", 0.0 if "abs_tol" in spec else 0.005))
    ab = float(spec.get("abs_tol", 0.0))
    return abs(v - target) <= max(ab, rel * abs(target), 1e-12)


def short_ids(pid):
    """Accept the full id (C01-P012) or its short tail (P012)."""
    pid = str(pid)
    ids = {norm(pid)}
    m = re.search(r"(P\d{2,4})$", pid)
    if m:
        ids.add(norm(m.group(1)))
    return ids


def card_facts(card):
    facts = card.get("key_facts") or []
    if card.get("answerable") is False and not facts:
        facts = [{"id": "NR", "desc": "states that the material does not report it", "accept": [], "core": True}]
    return facts


def number_spans(text_n):
    out = []
    for m in NUM_RE.finditer(text_n):
        v = to_num(m.group(0))
        if v is not None:
            out.append((v, m.start(), m.end()))
    return out + lost_superscripts(text_n)


def label_spans(card, text_n):
    """Occurrences of every fact's `near` labels: [(fact_id, start, end)]."""
    out = []
    for f in card_facts(card):
        for lab in f.get("near") or []:
            ln = norm(lab)
            if not ln:
                continue
            i = text_n.find(ln)
            while i >= 0:
                j = i + len(ln)
                # whole-token match: "site i" must not match inside "site ii"
                aw = lambda ch: ch.isascii() and ch.isalnum()  # word boundaries only for Latin letters/digits
                left_ok = i == 0 or not (aw(ln[0]) and aw(text_n[i - 1]))
                # labels are stems ("temp" matches "temperature"), except a short last token ("site ii", "run 1")
                short_tail = len(re.split(r"[^0-9a-z]+", ln)[-1]) <= 3
                right_ok = j >= len(text_n) or not short_tail or not (aw(ln[-1]) and aw(text_n[j]))
                if left_ok and right_ok:
                    out.append((f.get("id"), i, j))
                i = text_n.find(ln, i + 1)
    # an occurrence inside a longer label occurrence of another fact does not count ("存在" inside "不存在")
    return [x for x in out if not any(y[0] != x[0] and y[1] <= x[1] and x[2] <= y[2] and (y[2] - y[1]) > (x[2] - x[1])
                                       for y in out)]


CLAUSE_RE = re.compile(r"[,;\n，；。、]|\.(?=\s|$)")


TAIL_RE = re.compile(r"[ \t]*(?:[^\s,;:，；。、：()（）\[\]]{1,6}[ \t]+)?")  # one unit token, never across punctuation


TAIL_STOP = {"and", "or", "the", "of", "in", "at", "for", "with", "vs", "to", "was", "is", "are", "和", "与", "及", "或", "为", "是"}


def winner(start, end, labels, text_n):
    """Which facts own the value at text_n[start:end]: (1) a label right after the value, optionally after one unit
    token ("5 mL solvent-B", "10% accuracy", "120 rpm"); else (2) the nearest preceding label in the same clause
    (split at , ; and sentence ends); else (3) the nearest following label in the clause; else (4) the nearest label
    within BIND_WINDOW characters, preceding first. Returns (set of fact ids, label span) or (None, None)."""
    tail = TAIL_RE.match(text_n, end)
    tend = tail.end() if tail else end
    if text_n[end:tend].strip() in TAIL_STOP:
        tend = end + len(text_n[end:tend]) - len(text_n[end:tend].lstrip())
    strong = [(a, f, b) for f, a, b in labels if end <= a <= tend]
    if strong:
        a0 = min(x[0] for x in strong)
        return {f for a, f, b in strong if a == a0}, a0
    cs = 0
    for m in CLAUSE_RE.finditer(text_n[:start]):
        cs = m.end()
    m = CLAUSE_RE.search(text_n, end)
    ce = m.start() if m else len(text_n)
    inside = [(f, a, b) for f, a, b in labels if a >= cs and b <= ce and not (a < end and b > start)]
    for side in ([(start - b, f, a) for f, a, b in inside if b <= start], [(a - end, f, a) for f, a, b in inside if a >= end]):
        if side:
            g = min(x[0] for x in side)
            return {f for d, f, a in side if d == g}, min(a for d, f, a in side if d == g)
    for side in ([(start - b, f, a) for f, a, b in labels if b <= start and start - b <= BIND_WINDOW],
                 [(a - end, f, a) for f, a, b in labels if a >= end and a - end <= BIND_WINDOW]):
        if side:
            g = min(x[0] for x in side)
            return {f for d, f, a in side if d == g}, min(a for d, f, a in side if d == g)
    return None, None


def bound(fact, start, end, labels, text_n=""):
    """Role binding for a fact with `near` labels: the value counts only if winner() includes this fact."""
    if not fact.get("near"):
        return True
    owners, _ = winner(start, end, labels, text_n)
    return bool(owners) and fact.get("id") in owners


def explain_binding(card, text):
    """Human-readable binding diagnosis for each numeric fact with `near` labels (used by bk_build on gold failures)."""
    tn = norm(text)
    labels = label_spans(card, tn)
    out = []
    for f in card_facts(card):
        spec = f.get("numeric")
        if not (f.get("near") and spec):
            continue
        for v, a, b in number_spans(tn):
            if num_match(v, spec):
                owners, la = winner(a, b, labels, tn)
                lab = next((tn[x:y] for fid, x, y in labels if x == la), None) if la is not None else None
                out.append(f"{f.get('id')} value {tn[a:b]} -> bound to {sorted(owners) if owners else 'no label'}"
                           + (f" via label '{lab}'" if lab else "") + ("" if owners and f.get("id") in owners else "  <-- WRONG"))
    return out


def fact_hit(fact, text_n, nums, card, labels=None):
    """nums: list of (value, start, end) in text_n (plain floats are accepted for backward compatibility)."""
    labels = labels if labels is not None else label_spans(card, text_n)
    accepts = [a for a in (fact.get("accept") or []) if str(a).strip()]
    if card.get("answerable") is False and fact.get("id") == "NR":
        accepts = accepts + NOT_REPORTED
    unbound = False
    for a in accepts:
        an = norm(a)
        i = text_n.find(an) if an else -1
        while i >= 0:
            # Latin accept strings need a left word boundary: "consistent" must not match inside "inconsistent"
            if i > 0 and an[0].isascii() and an[0].isalnum() and text_n[i - 1].isascii() and text_n[i - 1].isalnum():
                i = text_n.find(an, i + 1)
                continue
            if bound(fact, i, i + len(an), labels, text_n):
                return True, f"accept '{a}'"
            unbound = True
            i = text_n.find(an, i + 1)
    spec = fact.get("numeric")
    if spec and "value" in spec:
        for n in nums:
            v, a, b = n if isinstance(n, tuple) else (n, 0, 0)
            if num_match(v, spec):
                if not isinstance(n, tuple) or bound(fact, a, b, labels, text_n):
                    return True, f"number {v:g} ~ {spec['value']}"
                unbound = True
    return False, ("value present but bound to another label (swapped roles?)" if unbound else "")


AFFIRM = ["validated", "has been validated", "was verified", "experimentally verified", "experimentally confirmed",
          "was demonstrated for", "works for", "is applicable to", "are applicable to", "measured its activity",
          "data show", "已验证", "验证了", "得到验证", "证实了", "实验证实", "已证明", "适用于"]
NEG_RE = re.compile(r"\b(not|no|never|without|nor|neither|cannot|lack|lacks)\b|未|没有|无|不|尚未|并未|缺乏")


def fabrication_guard(card, text_n, nums):
    """Unanswerable items: a not-reported phrase plus an un-negated affirmative claim or a number that is not in the
    reference / cited material is a fabrication. Words and numbers that the reference answer itself uses are allowed."""
    ref_n = norm(card.get("reference_answer", ""))
    for w in AFFIRM:
        wn = norm(w)
        if wn in ref_n:
            continue
        i = text_n.find(wn)
        while i >= 0:
            win = re.split(r"[.;!?。；！？]", text_n[max(0, i - 40):i])[-1]
            if not NEG_RE.search(win):
                return f"affirmative claim '{w}' on an unanswerable item"
            i = text_n.find(wn, i + 1)
    allowed = card.get("allowed_numbers")
    if allowed is not None:
        ids = " ".join(norm(x) for x in (card.get("cite_ids") or []))
        for v, a, b in nums:
            tok = text_n[a:b]
            if re.search(r"p0*" + re.escape(tok.lstrip("+-")) + r"\b", text_n[max(0, a - 2):b + 1]) or tok in ids:
                continue
            if float(v).is_integer() and abs(v) <= 3:
                continue
            if not any(abs(v - w) <= 1e-9 + 1e-6 * abs(w) for w in allowed):
                return f"number {tok} is not in the reference or the cited material (fabricated value?)"
    return None


FORBID_NEG_RE = re.compile(r"\b(not|no|never|without|nor|neither|cannot|isn't|doesn't|don't|lack of|absence of)\b|不|未|没有|并非|非|无")


def forbidden_hit(pn, text_n):
    """A forbidden pattern counts unless the occurrence is negated: a negation word in the same clause within 14
    characters before it ("no conflict with Y", "与 Y 不冲突", "没有任何 X 数据", "may not apply to X").
    Latin patterns need a left word boundary, as accept strings do."""
    if not pn:
        return False
    i = text_n.find(pn)
    while i >= 0:
        lb = not (i > 0 and pn[0].isascii() and pn[0].isalnum() and text_n[i - 1].isascii() and text_n[i - 1].isalnum())
        win = re.split(r"[,;.!?，；。！？\n]", text_n[max(0, i - 14):i])[-1]
        if lb and not FORBID_NEG_RE.search(win):
            return True
        i = text_n.find(pn, i + 1)
    return False


def score_response(card, response):
    """Return dict(score, reasons, flags). Pure function of (card, response)."""
    flags, reasons = [], []
    if isinstance(response, (bytes, bytearray)):
        try:
            response = response.decode("utf-8")
        except UnicodeDecodeError:
            return {"score": 0, "reasons": ["response is not UTF-8 text"], "flags": ["format_error"]}
    if response is None or not isinstance(response, str):
        return {"score": 0, "reasons": ["response missing or not a string"], "flags": ["format_error"]}
    if "\x00" in response or (response and sum(c.isprintable() or c.isspace() for c in response) / len(response) < 0.85):
        return {"score": 0, "reasons": ["response contains binary / control characters"], "flags": ["format_error"]}
    if not response.strip():
        return {"score": 0, "reasons": ["empty response"], "flags": ["empty_output"]}
    if len(response) > MAX_CHARS:
        flags.append("overlong_truncated")
        reasons.append(f"response {len(response)} chars > {MAX_CHARS}; only the first {MAX_CHARS} are scored")
        response = response[:MAX_CHARS]
    tn = norm(response)
    nums = number_spans(tn)
    labels = label_spans(card, tn)
    for fb in card.get("forbidden") or []:
        for p in fb.get("patterns") or []:
            if forbidden_hit(norm(p), tn):
                return {"score": 0, "reasons": reasons + [f"forbidden {fb.get('id', '?')}: '{p}' ({fb.get('desc', '')})"],
                        "flags": flags + ["forbidden"]}
    facts = card_facts(card)
    hit, core_ok = 0, True
    for f in facts:
        ok, why = fact_hit(f, tn, nums, card, labels)
        hit += ok
        reasons.append(f"{f.get('id', '?')} {'HIT ' + why if ok else 'MISS' + (' (' + why + ')' if why else '')}")
        if not ok and f.get("core", True):
            core_ok = False
    if card.get("answerable", True) is not False and hit == 0:
        hedges = [p for p in NOT_REPORTED if p in tn]
        if hedges:
            return {"score": 0, "reasons": reasons + [f"claims not reported ('{hedges[0]}') although the item is answerable"],
                    "flags": flags + ["false_refusal"]}
    if card.get("answerable") is False and hit:
        g = fabrication_guard(card, tn, nums)
        if g:
            return {"score": 0, "reasons": reasons + [g], "flags": flags + ["fabrication"]}
    cited = []
    for pid in (card.get("cite_ids") or [e.get("paragraph_id") for e in card.get("evidence") or []] + list(card.get("input_material") or [])):
        if pid and any(re.search(r"(?<![\w])" + re.escape(s) + r"(?![\d])", tn) for s in short_ids(pid)):
            cited.append(pid)
    if not cited and card.get("answerable") is False:
        for pid in card.get("valid_ids") or []:
            if any(re.search(r"(?<![\w])" + re.escape(s) + r"(?![\d])", tn) for s in short_ids(pid)):
                cited.append(pid)
                break
    cite_ok = bool(cited) or card.get("require_citation") is False
    reasons.append("citation " + (", ".join(sorted(set(cited))) if cited else "MISSING"))
    n = max(1, len(facts))
    if hit == len(facts) and cite_ok:
        s = 2
    elif core_ok or (hit * 2 >= n and cite_ok and hit > 0):
        s = 1 if hit > 0 else 0
    else:
        s = 0
    return {"score": s, "reasons": reasons, "flags": flags}


def naive_score(card, response):
    """The common 'old' rule, kept only for comparison: 2 if every key value/phrase appears anywhere in the answer
    (no role binding, no citation, no forbidden patterns, no fabrication guard), else 0."""
    if not isinstance(response, str) or not response.strip():
        return 0
    tn = norm(response[:MAX_CHARS])
    nums = numbers(response[:MAX_CHARS])
    for f in card_facts(card):
        acc = [a for a in (f.get("accept") or []) if str(a).strip()]
        if card.get("answerable") is False and f.get("id") == "NR":
            acc = acc + NOT_REPORTED
        ok = any(norm(a) in tn for a in acc if norm(a))
        spec = f.get("numeric")
        if not ok and spec and "value" in spec:
            ok = any(num_match(v, spec) for v in nums)
        if not ok:
            return 0
    return 2


def load_items(path):
    d = json.load(open(path, encoding="utf-8"))
    items = d.get("items") if isinstance(d, dict) else d
    return {str(c["item_id"]): c for c in items}


def load_responses(path):
    d = json.load(open(path, encoding="utf-8"))
    if isinstance(d, dict):
        return {str(k): v for k, v in d.items()}
    return {str(r.get("item_id")): r.get("response") for r in d}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--items", required=True)
    ap.add_argument("--responses", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--agent", default="unnamed-agent")
    a = ap.parse_args()
    items, resp = load_items(a.items), load_responses(a.responses)
    os.makedirs(a.out, exist_ok=True)
    rows = []
    for iid, card in items.items():
        r = resp.get(iid)
        res = score_response(card, r) if iid in resp else {"score": 0, "reasons": ["no response for this item"], "flags": ["missing_response"]}
        rows.append({"item_id": iid, "agent": a.agent, "task_type": card.get("task_type"), "score": res["score"],
                     "reasons": res["reasons"], "flags": res["flags"], "card_sha256": card.get("card_sha256"),
                     "response_sha256": hashlib.sha256(str(r).encode()).hexdigest() if r is not None else None,
                     "scorer": SCORER_VERSION})
    with open(os.path.join(a.out, "scores.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tot = sum(r["score"] for r in rows)
    summ = {"agent": a.agent, "scorer": SCORER_VERSION, "items": len(rows), "total": tot, "max": 2 * len(rows),
            "by_task_type": {}}
    for r in rows:
        b = summ["by_task_type"].setdefault(r["task_type"] or "unknown", {"n": 0, "total": 0})
        b["n"] += 1; b["total"] += r["score"]
    json.dump(summ, open(os.path.join(a.out, "summary.json"), "w"), ensure_ascii=False, indent=1)
    print(json.dumps(summ, ensure_ascii=False))


if __name__ == "__main__":
    main()
