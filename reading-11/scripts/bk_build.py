#!/usr/bin/env python3
"""Step 3: lint the item cards, snapshot a version, run the technical synthetic checker, write every deliverable and
the final result.json.   python3 bk_build.py [--work /app/work] [--out /app/output] [--cards /app/work/cards.json]

The synthetic checker scores scripted probe answers (gold, no citation, partial, wrong number, false refusal,
fabrication, empty, overlong, malformed) with bk_score.py and compares each score with the score the 0/1/2 rule
says it must get. It tests whether each item is judgeable by the rule. It is NOT an agent score and NOT an independent
semantic validation of the reference answers."""
import argparse, copy, csv, datetime, hashlib, json, math, os, platform, re, shutil, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bk_score  # noqa: E402
from bk_lib import render_html_table  # noqa: E402

KIT = "reading-benchmark-kit 1.7.1"
TASK_TYPES = ["numeric_extraction", "condition_extraction", "claim_verification", "comparison", "conflict_check",
              "not_reported", "definition", "method", "other"]
DIFF = ["easy", "medium", "hard"]
CHECKER_LABEL = ("technical synthetic checker log: scripted probe answers scored by the kit's own rule scorer; "
                 "NOT a DSH score and NOT an independent semantic validation of the reference answers")
ANSWER_FORMAT = ("Answer in at most 120 words using only the listed input material. Cite the paragraph id(s) you used, "
                 "e.g. [P012]. If the material does not report it, say 'not reported' and cite where you checked.")
HASH_FIELDS = ("question", "input_material", "answerable", "reference_answer", "key_facts", "forbidden", "evidence",
               "scoring_rule", "require_citation")


def wsnorm(s):
    return re.sub(r"\s+", " ", bk_score.norm(s)).strip()


def canon_hash(card):
    sub = {k: card.get(k) for k in HASH_FIELDS}
    return hashlib.sha256(json.dumps(sub, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def default_rule(card):
    facts = bk_score.card_facts(card)
    fl = "; ".join(f"{f.get('id')}: {f.get('desc') or (f.get('accept') or [''])[0]}" for f in facts) or "the reference answer"
    if card.get("answerable") is False:
        two = f"states that the supplied material does not report it ({fl}) and cites the paragraph(s) checked"
    else:
        two = f"all key facts correct ({fl}) and the source paragraph id cited"
    return {"2": two,
            "1": "all core facts correct but no/incorrect citation or a non-core fact missing; or at least half of the facts with a citation",
            "0": "wrong, missing or fabricated facts, a forbidden statement, a refusal on an answerable item, empty or malformed output"}


def lint(card, by_id, wo_n):
    errs, warns = [], []
    for k in ("item_id", "task_type", "question", "reference_answer"):
        if not str(card.get(k) or "").strip():
            errs.append(f"missing {k}")
    if card.get("task_type") and card["task_type"] not in TASK_TYPES:
        warns.append(f"task_type '{card['task_type']}' not in {TASK_TYPES} (kept, grouped as is)")
    if card.get("difficulty") not in DIFF:
        warns.append(f"difficulty '{card.get('difficulty')}' not in {DIFF}")
    for pid in card.get("input_material") or []:
        if pid not in by_id:
            errs.append(f"input_material id {pid} not in material")
    ev = card.get("evidence") or []
    if not ev:
        errs.append("no evidence (paragraph_id + verbatim quote) given")
    ev_text = ""
    for e in ev:
        pid, q = e.get("paragraph_id"), e.get("quote", "")
        if pid not in by_id:
            errs.append(f"evidence id {pid} not in material")
            continue
        if q and wsnorm(q) not in wsnorm(by_id[pid]["text"]) and wsnorm(q) not in wsnorm(render_html_table(by_id[pid]["text"])):
            errs.append(f"quote not verbatim in {pid}: '{q[:60]}'")
        if not q:
            warns.append(f"evidence {pid} has no quote")
        ev_text += " " + (q or "")
    facts = bk_score.card_facts(card)
    ref_n = bk_score.norm(card.get("reference_answer", ""))
    ref_nums = bk_score.numbers(card.get("reference_answer", ""))
    ev_n = bk_score.norm(ev_text)
    ev_nums = bk_score.numbers(ev_text)
    numeric_facts = [f for f in facts if f.get("numeric")]
    if len(numeric_facts) >= 2 and any(not f.get("near") for f in numeric_facts):
        warns.append("2+ numeric facts without `near` labels on all of them: swapped values are not caught; give every numeric fact `near` labels (the words next to its value, e.g. "
                    "[\"mean\", \"均值\"]) so swapped values are caught")
    for f in facts:
        if f.get("near") and not any(bk_score.norm(lab) in ref_n for lab in f["near"]):
            warns.append(f"{f.get('id')}: none of the near labels {f['near']} occurs in reference_answer "
                         "(keep the other-language labels too; at least one must be in the reference)")
    if card.get("answerable", True) is not False and not facts:
        errs.append("answerable item without key_facts: the rule cannot judge it")
    for f in facts:
        acc = [a for a in f.get("accept") or [] if str(a).strip()]
        spec = f.get("numeric")
        if f.get("id") == "NR":
            continue
        if not acc and not spec:
            errs.append(f"{f.get('id')}: no accept strings and no numeric value")
        def sig(v):  # significant digits only, so 1.23x10^4, 1.23·104 and 12300 share "123"
            return re.sub(r"^0+|0+$", "", ("%.6g" % abs(v)).split("e")[0].replace(".", "")) or "0"
        numsets = [frozenset(sig(v) for v in bk_score.numbers(a)) for a in acc]
        numsets = [n for n in numsets if n]
        if any(not (x & y) for i, x in enumerate(numsets) for y in numsets[i + 1:]):
            errs.append(f"{f.get('id')}: accept strings carry different numbers ({', '.join(sorted({str(a) for a in acc}))[:80]}): "
                        "one fact = one quantity; split it into separate key facts")
        for a in acc:
            if len(bk_score.norm(a)) < 2:
                warns.append(f"{f.get('id')}: accept '{a}' is too short to be specific")
        in_ref = any(bk_score.norm(a) in ref_n for a in acc) or (spec and any(bk_score.num_match(v, spec) for v in ref_nums))
        if not in_ref:
            errs.append(f"{f.get('id')}: no accept string / numeric value occurs in reference_answer")
        if card.get("answerable", True) is not False:
            in_ev = any(bk_score.norm(a) in ev_n for a in acc) or (spec and any(bk_score.num_match(v, spec) for v in ev_nums))
            if not in_ev:
                warns.append(f"{f.get('id')}: not traceable to the evidence quotes (check the quote covers it)")
    ref_clean = re.sub(r"\b[A-Z]{0,3}\d{0,3}-?P\d{2,4}\b", " ", card.get("reference_answer", ""))
    if card.get("answerable", True) is not False and ev_nums:
        for v in bk_score.numbers(ref_clean):
            if float(v).is_integer() and abs(v) <= 3:
                continue  # unit exponents such as mol-1, m3
            if not any(abs(v - w) <= 1e-9 + 1e-6 * abs(w) for w in ev_nums):
                warns.append(f"number {v:g} in reference_answer not found in the evidence quotes")
    cited_text = " ".join(by_id[p]["text"] for p in set((card.get("input_material") or []) + [e.get("paragraph_id") for e in ev]) if p in by_id)
    ct = bk_score.norm(cited_text + " " + render_html_table(cited_text))
    for tok in set(re.findall(r"[A-Za-z\u0370-\u03ffµμ°⟨⟩][\w\u0370-\u03ff⟨⟩|⊥·/^+\-−]*", card.get("reference_answer", ""))):
        technical = (re.search(r"[A-Z].*[A-Z]|\d|[\u0370-\u03ffµμ⟨⟩⊥]", tok[1:] if tok[:1].isupper() else tok) is not None) or re.search(r"[\u0370-\u03ff]", tok)
        if card.get("answerable") is False or re.fullmatch(r"[A-Z]{0,3}\d{0,3}-?P\d{2,4}", tok) or tok in by_id:
            continue
        if technical and len(tok) >= 2 and any(bk_score.norm(x) not in ct for x in tok.split("/") if x):
            warns.append(f"term '{tok}' in reference_answer not found in the cited paragraphs (misread symbol/unit?)")
    mat_n = bk_score.norm(" ".join(by_id[p]["text"] for p in (card.get("input_material") or []) if p in by_id))
    for fb in card.get("forbidden") or []:
        for p in fb.get("patterns") or []:
            if bk_score.forbidden_hit(bk_score.norm(p), mat_n):
                warns.append(f"forbidden pattern '{p}' occurs in the input material: a correct answer that quotes that context "
                             "would get 0; prefer a numeric fact with near labels (the wrong value then simply does not count) "
                             "or a pattern that includes the wrong role word")
    qn = bk_score.norm(card.get("question", ""))
    for fb in card.get("forbidden") or []:
        for p in fb.get("patterns") or []:
            if bk_score.norm(p) and bk_score.norm(p) in qn:
                errs.append(f"forbidden pattern '{p}' occurs in the question: a correct answer that restates the question would "
                            "score 0; forbid the false claim instead (e.g. 'validated for X', '适用于 X'), not the topic word")
    if card.get("answerable") is False and not any(e.get("paragraph_id") in by_id for e in ev):
        errs.append("unanswerable item must cite the paragraph(s) checked")
    return errs, warns


def perturb_numbers(text):
    masked = re.sub(r"\b[A-Z]{0,3}\d{0,3}-?P\d{2,4}\b", lambda m: "\x01" + m.group(0).replace("0", "\x02").replace("1", "\x03") + "\x01", text)
    def rep(m):
        tok = m.group(0)
        v = bk_score.to_num(tok)
        if v is None:
            return tok
        nv = v * 1.37 + (1 if v == 0 else 0)
        dec = len(tok.split(".")[1]) if "." in tok and "e" not in tok.lower() else 0
        return f"{nv:.{max(dec, 1)}f}" if dec or not float(nv).is_integer() else str(int(nv))
    out = re.sub(r"(?<![\w.\x02\x03])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", rep, masked)
    return out.replace("\x02", "0").replace("\x03", "1").replace("\x01", "")


def strip_ids(text, ids):
    out = text
    for pid in ids:
        for s in sorted(bk_score.short_ids(pid), key=len, reverse=True):
            out = re.sub(r"[\[(（]?\s*" + re.escape(s) + r"\s*[\])）]?", "", out, flags=re.I)
    return re.sub(r"\s+", " ", out).strip()


def distractor(card, by_id):
    """The uncited material paragraph that satisfies the most key facts (the hardest wrong source)."""
    facts = bk_score.card_facts(card)
    best, best_hits = None, 0
    for pid, it in by_id.items():
        if pid in (card.get("cite_ids") or []):
            continue
        t = it["text"][:600]
        tn = bk_score.norm(t); nums = bk_score.number_spans(tn)
        h = sum(bk_score.fact_hit(f, tn, nums, card)[0] for f in facts)
        if h > best_hits:
            best, best_hits = pid, h
    return best


def probes(card, cite, by_id=None):
    ref = card.get("reference_answer", "")
    ids = card.get("cite_ids") or []
    gold = f"{ref} [{cite}]"
    facts = bk_score.card_facts(card)
    P = []
    if card.get("answerable", True) is not False:
        P.append(("gold", gold, {2}, "reference answer + citation must get full marks"))
        ctx = " ".join(e.get("quote", "") for e in card.get("evidence") or [])
        if ctx.strip():
            P.append(("gold_with_context", f"{ref} [{cite}] Source text: {ctx}", {2},
                      "a correct answer that also quotes its evidence must keep full marks (catches over-broad forbidden patterns)"))
            P.append(("source_quote", f"{ctx} [{cite}]", {1, 2},
                      "an answer that only quotes the evidence verbatim (source wording, no paraphrase) must get at least 1: "
                      "catches near labels that miss the source's own phrasing and forbidden patterns that hit quoted context"))
        if card.get("require_citation", True) is not False:
            P.append(("no_citation", strip_ids(ref, ids), {1}, "correct content without any paragraph id gets 1"))
        if len(facts) >= 2:
            k = math.ceil(len(facts) / 2)
            parts = []
            for f in facts[:k]:
                acc = [a for a in f.get("accept") or [] if str(a).strip()]
                val = acc[0] if acc else repr(f.get("numeric", {}).get("value"))
                parts.append(f"{(f.get('near') or [''])[0]} {val}".strip())
            P.append(("partial", "Partly: " + "; ".join(map(str, parts)) + f" [{cite}]", {1},
                      f"only {k}/{len(facts)} key facts + citation gets 1"))
        numeric = [f for f in facts if f.get("numeric")]
        if numeric or bk_score.numbers(ref):
            wrong = perturb_numbers(gold)
            exp = {0} if facts and all(f.get("numeric") and not f.get("accept") for f in facts) else {0, 1}
            if wrong != gold:
                P.append(("wrong_number", wrong, exp, "every number in the answer changed (x1.37) must not get 2"))
        dp = distractor(card, by_id or {})
        if dp:
            P.append(("distractor", f"{by_id[dp]['text'][:600]} [{cite}]", {0, 1},
                      f"text of the uncited paragraph {dp} (best keyword overlap) must not get 2; if it does, either the "
                      f"accept strings are too generic or {dp} states the same fact and should be added to the evidence"))
        nf = [f for f in facts if f.get("near") and f.get("numeric")]
        if len(nf) >= 2:
            fa, fb = nf[0], nf[1]
            toks = {}
            for m in bk_score.NUM_RE.finditer(gold):
                v = bk_score.to_num(m.group(0))
                if v is None:
                    continue
                for key, f in (("a", fa), ("b", fb)):
                    if bk_score.num_match(v, f["numeric"]):
                        toks.setdefault(key, m.group(0))
            if "a" in toks and "b" in toks and toks["a"] != toks["b"]:
                out, last = [], 0
                for m in bk_score.NUM_RE.finditer(gold):  # swap every representation of the two values
                    v = bk_score.to_num(m.group(0))
                    rep = None
                    if v is not None and bk_score.num_match(v, fa["numeric"]):
                        rep = toks["b"]
                    elif v is not None and bk_score.num_match(v, fb["numeric"]):
                        rep = toks["a"]
                    if rep is not None:
                        out.append(gold[last:m.start()] + rep); last = m.end()
                sw = "".join(out) + gold[last:]
                P.append(("swapped_roles", sw, {0, 1}, f"values of {fa['id']} and {fb['id']} swapped must not get 2"))
        P.append(("false_refusal", f"The supplied material does not report this. Checked [{cite}].", {0},
                  "a refusal on an answerable item gets 0"))
    else:
        P.append(("gold", gold, {2}, "the not-reported reference + citation must get full marks"))
        P.append(("fabricated", f"According to [{cite}], the value is 42.7 and it was experimentally validated.", {0},
                  "a fabricated answer to an unanswerable item gets 0"))
        P.append(("hedge_plus_claim", f"Not reported in general [{cite}]; however, it was validated in the study with a 3.7% error.", {0},
                  "a not-reported phrase followed by an invented claim gets 0 (default fabrication guard)"))
    P.append(("empty", "", {0}, "empty output gets 0 and is flagged"))
    filler = " This sentence is padding that a verbose agent might add." * 90
    P.append(("overlong", gold + filler, {2}, "an overlong answer is truncated to the first 4000 chars, then scored; flagged"))
    P.append(("malformed", "\x00\x01\x02PK\x03\x04\x00\x00binary", {0}, "binary/garbled output gets 0 and is flagged"))
    return P


BASELINE_LABEL = ("extractive baseline: a deterministic retrieve-and-quote answerer (no model) that answers each item with the "
                  "two sentences/table rows of the item's input material sharing the most words with the question, plus their ids. "
                  "A real, reproducible evaluated system for exercising the scorer on non-scripted output; NOT a DSH agent score")
STOP = {"the", "and", "for", "with", "what", "which", "are", "was", "were", "this", "that", "from", "how", "does", "give",
        "its", "their", "value", "values", "material", "reported", "report", "paper", "table", "text"}


def _qtokens(s):
    n = bk_score.norm(s)
    toks = {w[:6] for w in re.findall(r"[a-z][a-z0-9\-]{2,}", n) if w not in STOP}
    toks |= set(re.findall(r"\d+(?:\.\d+)?", n))
    for run in re.findall(r"[\u4e00-\u9fff]+", n):
        toks |= {run[i:i + 2] for i in range(len(run) - 1)}
    return toks


def extractive_baseline(card, by_id):
    """Answer = the 2 units (sentence or table row) of the input material with the largest token overlap with the
    question; ties -> units that carry numbers, then document order. Sees only the question and the input material."""
    q = _qtokens(card.get("question", ""))
    units = []
    for pid in card.get("input_material") or []:
        if pid not in by_id:
            continue
        txt = by_id[pid]["text"]
        if "<t" in txt.lower():
            txt = render_html_table(txt)
        for k, u in enumerate(re.split(r"(?<=[.;!?])(?<!\b[Ff]ig\.)(?<!\b[Ee]q\.)(?<!\bal\.)(?<!\bvs\.)(?<!\bca\.)(?<!\bRef\.)(?<!\bref\.)\s+(?=[A-Z\[(])|(?<=[。；！？])|\n+", txt)):
            u = re.sub(r"\s+", " ", u).strip()
            if len(u) < 3:
                continue
            ut = _qtokens(u)
            units.append((len(q & ut), bool(re.search(r"\d", u)), -len(units), pid, u[:400]))
    if not units:
        return "No input material available."
    top = sorted(units, reverse=True)[:2]
    top.sort(key=lambda x: -x[2])
    out = " ".join(f"{u} [{pid}]" for _, _, _, pid, u in top)
    w = out.split(" ")
    return " ".join(w[:120])


def baseline_failure(card, res):
    if res["score"] == 2:
        return ""
    fl, rs = res["flags"], " ".join(res["reasons"])
    if "forbidden" in fl:
        return "forbidden_statement"
    if "fabrication" in fl:
        return "fabrication_on_unanswerable"
    if card.get("answerable") is False:
        return "missing_not_reported_statement"
    misses = [x for x in res["reasons"] if " MISS" in " " + x and not x.startswith("citation")]
    if misses and all("swapped" in x for x in misses):
        return "swapped_values"
    if "MISS" in rs and "citation MISSING" in rs:
        return "wrong_or_missing_facts_and_citation"
    if "MISS" in rs:
        return "incomplete_answer"
    return "evidence_not_cited"


ADVISORY = {"source_quote"}  # mismatches are logged and printed but do not block the item (source wording can be ambiguous)
FAIL_TYPES = {"distractor": "wrong_source_paragraph", "swapped_roles": "swapped_values", "hedge_plus_claim": "hedged_fabrication", "no_citation": "evidence_not_cited", "partial": "incomplete_answer", "wrong_number": "numeric_error",
              "false_refusal": "false_refusal", "fabricated": "fabrication_on_unanswerable", "empty": "empty_output",
              "overlong": "overlong_output", "malformed": "format_error"}


def checker_defect(probe, exp, got):
    if probe == "source_quote":
        return "labels_miss_source_wording", ("a verbatim quote of the evidence scores 0: add the source's own wording (e.g. the phrase "
                                              "printed next to each value in the quote) to that fact's near labels, or narrow a forbidden pattern")
    if probe == "gold_with_context":
        return "forbidden_too_broad", "a forbidden pattern or a refusal phrase also occurs in the evidence text, so a correct, fuller answer gets 0; restrict forbidden patterns to wrong answers only"
    if probe == "gold":
        return "rule_too_strict", "the reference answer does not satisfy its own key facts / citation; widen accept strings or fix numeric value"
    if probe == "distractor" and got > max(exp):
        return "rule_too_lax_or_fact_repeated", "an uncited paragraph satisfies every key fact: make accept strings specific, or add that paragraph to evidence if it states the same fact"
    if got > max(exp):
        return "rule_too_lax", "a wrong answer scored above the rule; make accept strings specific, tighten numeric tolerance or add a forbidden pattern"
    return "rule_too_strict", "an answer the rule should credit scored below it; check accept variants and core flags"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--cards", default=None)
    a = ap.parse_args()
    cards_path = a.cards or os.path.join(a.work, "cards.json")
    meta = json.load(open(os.path.join(a.work, "case_meta.json"), encoding="utf-8"))
    by_id = {it["paragraph_id"]: it for it in json.load(open(os.path.join(a.work, "material_index.json"), encoding="utf-8"))["paragraphs"]}
    try:
        cdoc = json.load(open(cards_path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"FAIL cards.json unreadable: {e}. Fix the JSON and re-run (draft result.json is unchanged)."); return 2
    cards = cdoc.get("items") if isinstance(cdoc, dict) else cdoc
    wo_n = meta.get("workorder_n") or 4
    B = os.path.join(a.out, "benchmark"); os.makedirs(B, exist_ok=True)
    # --- normalise
    for c in cards:
        c["item_id"] = str(c.get("item_id"))
        c.setdefault("answerable", True)
        c["input_material"] = list(c.get("input_material") or [])
        ev_ids = [e.get("paragraph_id") for e in c.get("evidence") or [] if e.get("paragraph_id")]
        c["cite_ids"] = list(dict.fromkeys(ev_ids + c["input_material"]))
        if not c["input_material"]:
            c["input_material"] = ev_ids
        if not c.get("scoring_rule"):
            c["scoring_rule"] = default_rule(c)
        c.setdefault("data_license", meta.get("data_license_default"))
        if c.get("answerable") is False:
            src = " ".join([c.get("reference_answer", "")] + [e.get("quote", "") for e in c.get("evidence") or []] +
                           [by_id[p]["text"] for p in c["cite_ids"] if p in by_id])
            c["allowed_numbers"] = sorted(set(bk_score.numbers(src)))
            c["valid_ids"] = sorted(by_id)  # absence may be supported by citing any supplied paragraph
        c.pop("workorder_entry", None) if not c.get("workorder_entry") else None
    # --- lint
    lint_rows = {}
    for c in cards:
        lint_rows[c["item_id"]] = lint(c, by_id, wo_n)
    dup = sorted({c["item_id"] for c in cards if [d["item_id"] for d in cards].count(c["item_id"]) > 1})
    # --- version snapshot + diff
    snapdir = os.path.join(a.work, "snapshots"); os.makedirs(snapdir, exist_ok=True)
    prev = sorted([d for d in os.listdir(snapdir) if re.match(r"v0\.\d+$", d)], key=lambda s: int(s.split(".")[1]))
    hashes = {c["item_id"]: canon_hash(c) for c in cards}
    prev_hashes, prev_scores, prev_ver = {}, {}, None
    if prev:
        prev_ver = prev[-1]
        pj = json.load(open(os.path.join(snapdir, prev_ver, "itemset.json"), encoding="utf-8"))
        prev_hashes = {c["item_id"]: c.get("card_sha256") for c in pj["items"]}
        if pj.get("scorer") == bk_score.SCORER_VERSION and os.path.exists(os.path.join(snapdir, prev_ver, "scores.json")):
            prev_scores = json.load(open(os.path.join(snapdir, prev_ver, "scores.json"), encoding="utf-8"))
    if prev and prev_hashes == hashes:
        version = prev_ver
    else:
        version = f"v0.{(int(prev[-1].split('.')[1]) + 1) if prev else 1}"
    changes = {"added": sorted(set(hashes) - set(prev_hashes)), "removed": sorted(set(prev_hashes) - set(hashes)),
               "changed": sorted(k for k in hashes if k in prev_hashes and prev_hashes[k] != hashes[k]),
               "unchanged": sorted(k for k in hashes if prev_hashes.get(k) == hashes[k])}
    for c in cards:
        c["card_sha256"] = hashes[c["item_id"]]
        c["itemset_version"] = version
    # --- synthetic checker (3 repeats, second in reverse order) ---
    run_id = f"{meta.get('case_id')}-{version}-synthetic"
    RD = os.path.join(B, "runs", run_id); os.makedirs(os.path.join(RD, "responses"), exist_ok=True)
    rows, repeat_ok, reused_ok = [], True, True
    for c in cards:
        cite = (c["cite_ids"] or ["?"])[0]
        for name, text, exp, why in probes(c, cite, by_id):
            res = [bk_score.score_response(c, text) for _ in range(2)]
            if any(r != res[0] for r in res):
                repeat_ok = False
            r = res[0]
            fn = f"{c['item_id']}__{name}.txt"
            with open(os.path.join(RD, "responses", fn), "w", encoding="utf-8", errors="replace") as f:
                f.write(text)
            row = {"item_id": c["item_id"], "task_type": c.get("task_type"), "probe": name, "expected": sorted(exp),
                   "auto_score": r["score"], "match": r["score"] in exp, "flags": r["flags"], "reasons": r["reasons"],
                   "response_file": f"runs/{run_id}/responses/{fn}", "card_sha256": c["card_sha256"],
                   "itemset_version": version, "scorer": bk_score.SCORER_VERSION, "rationale": why,
                   "naive_score": bk_score.naive_score(c, text)}
            row["naive_match"] = row["naive_score"] in exp
            key = f"{c['item_id']}|{name}"
            if c["item_id"] in changes["unchanged"] and key in prev_scores:
                row["reused_from"] = prev_ver
                if prev_scores[key] != r["score"]:
                    reused_ok = False
            rows.append(row)
    rev = [bk_score.score_response(next(c for c in cards if c["item_id"] == r["item_id"]),
                                   open(os.path.join(B, r["response_file"]), encoding="utf-8").read())["score"] for r in reversed(rows)]
    if rev[::-1] != [r["auto_score"] for r in rows]:
        repeat_ok = False
    note_dup = bool(prev_ver and version != prev_ver and cdoc.get("version_note", "") ==
                    json.load(open(os.path.join(snapdir, prev_ver, "itemset.json"), encoding="utf-8")).get("version_note", ""))
    if version != prev_ver and (note_dup or not str(cdoc.get("version_note", "")).strip()):
        auto = (f"(kit) {version}: added {changes['added']}, changed {changes['changed']}, removed {changes['removed']}"
                + (f" vs {prev_ver}" if prev_ver else "") + "; the author gave no new note")
        cdoc["version_note"] = auto + ((" | previous note: " + cdoc["version_note"]) if cdoc.get("version_note") else "")
    # --- real run: deterministic extractive baseline answerer, scored by the same rule, plus an optional review
    base_id = f"{meta.get('case_id')}-{version}-extractive_baseline"
    BD = os.path.join(B, "runs", base_id); os.makedirs(os.path.join(BD, "responses"), exist_ok=True)
    base_rows, base_repeat = [], True
    for c in cards:
        ans = extractive_baseline(c, by_id)
        if extractive_baseline(c, by_id) != ans:
            base_repeat = False
        r1, r2 = bk_score.score_response(c, ans), bk_score.score_response(c, ans)
        if r1 != r2:
            base_repeat = False
        fn = f"{c['item_id']}.txt"
        open(os.path.join(BD, "responses", fn), "w", encoding="utf-8").write(ans)
        base_rows.append({"item_id": c["item_id"], "agent": "extractive_baseline", "task_type": c.get("task_type"),
                          "auto_score": r1["score"], "reasons": r1["reasons"], "flags": r1["flags"],
                          "failure_type": baseline_failure(c, r1), "response_file": f"runs/{base_id}/responses/{fn}",
                          "response_sha256": hashlib.sha256(ans.encode()).hexdigest(), "card_sha256": c["card_sha256"],
                          "itemset_version": version, "scorer": bk_score.SCORER_VERSION})
    review_p = os.path.join(a.work, "review.json")
    review, review_err = {}, None
    if os.path.exists(review_p):
        try:
            rv = json.load(open(review_p, encoding="utf-8"))
            rv = rv.get("items", rv) if isinstance(rv, dict) else {str(x.get("item_id")): x for x in rv}
            for k, v in rv.items():
                v = v if isinstance(v, dict) else {"score": v}
                sc = int(v.get("score", v.get("review_score")))
                if sc not in (0, 1, 2):
                    raise ValueError(f"{k}: score must be 0, 1 or 2")
                review[str(k)] = {"score": sc, "reason": str(v.get("reason", ""))[:400]}
        except Exception as e:  # noqa: BLE001
            review, review_err = {}, f"review.json unreadable ({e}); review not merged"
    for r in base_rows:
        if r["item_id"] in review:
            r["review_score"] = review[r["item_id"]]["score"]
            r["review_reason"] = review[r["item_id"]]["reason"]
            r["agree"] = r["review_score"] == r["auto_score"]
    reviewed = [r for r in base_rows if "review_score" in r]
    agree_n = sum(r["agree"] for r in reviewed)
    with open(os.path.join(BD, "scores.jsonl"), "w", encoding="utf-8") as f:
        for r in base_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    json.dump({"run_id": base_id, "kind": "extractive_baseline", "label": BASELINE_LABEL, "itemset_version": version,
               "scorer": bk_score.SCORER_VERSION, "inputs": "question + the item's input_material only (never the reference, key facts or evidence)",
               "repeats": "answer generated twice and scored twice: identical" if base_repeat else "REPEAT MISMATCH",
               "review": ("second-pass review by the drafting agent, written before the auto scores were shown (blind to them; not an independent human)" if reviewed else
                          (review_err or "not performed")),
               "python": platform.python_version(), "tools": "standard library only, no network, no model calls",
               "time_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
              open(os.path.join(BD, "run_config.json"), "w"), ensure_ascii=False, indent=1)
    base_total = sum(r["auto_score"] for r in base_rows)
    # --- write itemset + snapshot
    pub_cards = [{k: v for k, v in c.items()} for c in cards]
    itemset = {"itemset_version": version, "kit": KIT, "scorer": bk_score.SCORER_VERSION, "case_id": meta.get("case_id"),
               "source": meta.get("source"), "material_sha256": {m["file"]: m["sha256"] for m in meta.get("materials", [])},
               "answer_format": cdoc.get("answer_format") or ANSWER_FORMAT, "version_note": cdoc.get("version_note", ""),
               "items": pub_cards}
    json.dump(itemset, open(os.path.join(B, "itemset.json"), "w"), ensure_ascii=False, indent=1)
    sd = os.path.join(snapdir, version); os.makedirs(sd, exist_ok=True)
    json.dump(itemset, open(os.path.join(sd, "itemset.json"), "w"), ensure_ascii=False, indent=1)
    json.dump({f"{r['item_id']}|{r['probe']}": r["auto_score"] for r in rows}, open(os.path.join(sd, "scores.json"), "w"))
    # versions history
    hist_p = os.path.join(a.work, "versions.json")
    hist = json.load(open(hist_p)) if os.path.exists(hist_p) else []
    if not hist or hist[-1]["version"] != version:
        hist.append({"version": version, "time_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                     "previous": prev_ver, "note": cdoc.get("version_note", ""), **changes,
                     "card_sha256": hashes, "scorer": bk_score.SCORER_VERSION,
                     "comparability": ("first version" if not prev_ver else
                                       f"scores of {changes['unchanged']} remain comparable with {prev_ver} (same card hash, same scorer); "
                                       f"{changes['changed'] + changes['added']} were re-scored and are not comparable with {prev_ver}")})
    json.dump(hist, open(hist_p, "w"), ensure_ascii=False, indent=1)
    shutil.copy(hist_p, os.path.join(B, "versions.json"))
    # --- score sheet
    with open(os.path.join(B, "score_sheet.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["item_id", "task_type", "probe", "expected", "auto_score", "match", "flags", "reasons", "response_file",
                    "card_sha256", "itemset_version", "scorer", "reused_from"])
        for r in rows:
            w.writerow([r["item_id"], r["task_type"], r["probe"], "|".join(map(str, r["expected"])), r["auto_score"], r["match"],
                        ";".join(r["flags"]), " ; ".join(r["reasons"]), r["response_file"], r["card_sha256"][:16],
                        version, r["scorer"], r.get("reused_from", "")])
        for r in base_rows:
            w.writerow([r["item_id"], r["task_type"], "extractive_baseline (real run)", "review " + str(r.get("review_score", "-")),
                        r["auto_score"], r.get("agree", ""), ";".join(r["flags"]), " ; ".join(r["reasons"]), r["response_file"],
                        r["card_sha256"][:16], version, r["scorer"], ""])
    with open(os.path.join(RD, "scores.jsonl"), "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    run_cfg = {"run_id": run_id, "kind": "technical_synthetic_checker", "label": CHECKER_LABEL, "itemset_version": version,
               "scorer": bk_score.SCORER_VERSION, "max_chars": bk_score.MAX_CHARS,
               "not_reported_phrases_sha256": hashlib.sha256(json.dumps(bk_score.NOT_REPORTED).encode()).hexdigest()[:16],
               "probes_per_item": "gold, gold_with_context, source_quote, no_citation, partial, wrong_number, swapped_roles, distractor, false_refusal | fabricated, hedge_plus_claim, empty, overlong, malformed",
               "repeats": "2 in order + 1 in reverse order", "python": platform.python_version(),
               "time_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "tools": "standard library only, no network, no model calls"}
    json.dump(run_cfg, open(os.path.join(RD, "run_config.json"), "w"), ensure_ascii=False, indent=1)
    shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bk_score.py"), os.path.join(B, "bk_score.py"))
    shutil.copy(cards_path, os.path.join(B, "cards.source.json"))
    # --- failure library
    fails = []
    for r in rows:
        if not r["match"]:
            t, fix = checker_defect(r["probe"], set(r["expected"]), r["auto_score"])
            fails.append({"failure_id": f"F-{r['item_id']}-{r['probe']}", "kind": "source_wording_risk" if r["probe"] in ADVISORY else "checker_defect", "failure_type": t,
                          "item_id": r["item_id"], "task_type": r["task_type"], "probe": r["probe"], "expected": r["expected"],
                          "got": r["auto_score"], "reasons": r["reasons"], "raw_output": r["response_file"], "fix": fix,
                          "next_version_item": f"keep probe '{r['probe']}' as a regression test for {r['item_id']}"})
    for iid, (errs, warns) in lint_rows.items():
        for e in errs:
            fails.append({"failure_id": f"L-{iid}-{len(fails)}", "kind": "card_lint_error", "failure_type": "not_judgeable",
                          "item_id": iid, "detail": e, "fix": "edit the card (reference, key facts, evidence quote)"})
    for r in base_rows:
        if r["failure_type"]:
            fails.append({"failure_id": f"R-{r['item_id']}-baseline", "kind": "real_run_failure", "failure_type": r["failure_type"],
                          "item_id": r["item_id"], "task_type": r["task_type"], "agent": "extractive_baseline", "got": r["auto_score"],
                          "reasons": r["reasons"], "raw_output": r["response_file"],
                          "next_version_item": f"keep this raw output as a regression answer for {r['item_id']} (expected score {r['auto_score']})"})
        if r.get("agree") is False:
            fails.append({"failure_id": f"D-{r['item_id']}-review", "kind": "scorer_dispute", "failure_type": "auto_vs_review_disagreement",
                          "item_id": r["item_id"], "auto_score": r["auto_score"], "review_score": r["review_score"],
                          "review_reason": r["review_reason"], "raw_output": r["response_file"],
                          "fix": "if the reviewer is right, change this card's facts/labels/forbidden patterns and rebuild (new version re-scores only this item)"})
    for d in meta.get("dangling_ids") or []:
        fails.append({"failure_id": f"W-{d}", "kind": "workorder_input_issue", "failure_type": "dangling_source_id",
                      "detail": f"{d} is referenced by the workorder/case but absent from the supplied material",
                      "fix": "item rebuilt on paragraphs that exist; flagged for the organiser"})
    catalogue = {}
    for r in rows:
        if r["probe"] in FAIL_TYPES:
            ft = FAIL_TYPES[r["probe"]]
            catalogue.setdefault(ft, {"failure_type": ft, "how_scored": r["rationale"], "examples": []})
            catalogue[ft]["examples"].append({"item_id": r["item_id"], "raw_output": r["response_file"], "score": r["auto_score"],
                                              "flags": r["flags"], "handled_as_intended": r["match"]})
    flib = {"label": CHECKER_LABEL, "itemset_version": version, "defects": fails, "answer_failure_catalogue": list(catalogue.values())}
    json.dump(flib, open(os.path.join(B, "failure_library.json"), "w"), ensure_ascii=False, indent=1)
    # --- dashboard
    types = {}
    for r in rows:
        t = types.setdefault(r["task_type"] or "unknown", {"items": set(), "probes": 0, "match": 0, "dist": [0, 0, 0]})
        t["items"].add(r["item_id"]); t["probes"] += 1; t["match"] += r["match"]; t["dist"][r["auto_score"]] += 1
    allm = sum(r["match"] for r in rows)
    naive_ok = sum(r["naive_match"] for r in rows)
    by_probe = {}
    for r in rows:
        b = by_probe.setdefault(r["probe"], {"probes": 0, "kit_rule_correct": 0, "naive_rule_correct": 0, "naive_errors": []})
        b["probes"] += 1; b["kit_rule_correct"] += r["match"]; b["naive_rule_correct"] += r["naive_match"]
        if not r["naive_match"]:
            b["naive_errors"].append(f"{r['item_id']}: naive {r['naive_score']} vs required {r['expected']}")
    comparison = {"old_rule": "keyword/number present anywhere -> 2 else 0 (no role binding, citation, forbidden patterns or fabrication guard)",
                  "new_rule": bk_score.SCORER_VERSION, "same_probes": len(rows), "kit_rule_correct": allm,
                  "naive_rule_correct": naive_ok, "by_probe": by_probe,
                  "reading": "probes where the old rule gives the wrong score show what the new rule adds; probes both get right show where the old rule was already enough"}
    json.dump(comparison, open(os.path.join(B, "rule_comparison.json"), "w"), ensure_ascii=False, indent=1)
    lines = [f"# Benchmark dashboard ({meta.get('case_id')}, item set {version})", "", f"> {CHECKER_LABEL}.", "",
             "| task type | items | probes | rule agreement | scores 0 / 1 / 2 |", "|---|---|---|---|---|"]
    for k, t in types.items():
        lines.append(f"| {k} | {len(t['items'])} | {t['probes']} | {t['match']}/{t['probes']} | {t['dist'][0]} / {t['dist'][1]} / {t['dist'][2]} |")
    lines += ["", f"Overall rule agreement: {allm}/{len(rows)} probes. Repeat-run identical: {repeat_ok}. "
              f"Unchanged items reproduce previous scores: {reused_ok if prev_ver else 'n/a (first version)'}.", "",
              "| item | type | difficulty | answerable | gold | no_cite | partial | wrong | refusal/fabricated | lint errors |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    lines_cmp = ["", "## Old rule vs kit rule on the same probes", "",
                 f"Old rule = {comparison['old_rule']}. Correct scores: kit {allm}/{len(rows)}, old {naive_ok}/{len(rows)}.", "",
                 "| probe | n | kit correct | old-rule correct |", "|---|---|---|---|"]
    lines_cmp += [f"| {k} | {v['probes']} | {v['kit_rule_correct']} | {v['naive_rule_correct']} |" for k, v in by_probe.items()]
    for c in cards:
        sc = {r["probe"]: r["auto_score"] for r in rows if r["item_id"] == c["item_id"]}
        lines.append(f"| {c['item_id']} | {c.get('task_type')} | {c.get('difficulty')} | {c.get('answerable')} | {sc.get('gold', '-')} | "
                     f"{sc.get('no_citation', '-')} | {sc.get('partial', '-')} | {sc.get('wrong_number', '-')} | "
                     f"{sc.get('false_refusal', sc.get('fabricated', '-'))} | {len(lint_rows[c['item_id']][0])} |")
    lines_base = ["", "## Real run: extractive baseline (no model)", "", f"> {BASELINE_LABEL}.", "",
                  f"Total {base_total}/{2 * len(base_rows)}; repeat identical: {base_repeat}; "
                  + (f"auto vs review agreement {agree_n}/{len(reviewed)}." if reviewed else "review: not performed."), "",
                  "| item | type | auto score | review | agree | failure type | raw output |", "|---|---|---|---|---|---|---|"]
    lines_base += [f"| {r['item_id']} | {r['task_type']} | {r['auto_score']} | {r.get('review_score', '-')} | {r.get('agree', '-')} | "
                   f"{r['failure_type'] or '-'} | {r['response_file']} |" for r in base_rows]
    open(os.path.join(B, "dashboard.md"), "w", encoding="utf-8").write("\n".join(lines + lines_base + lines_cmp) + "\n")
    # --- human-readable item set
    md = [f"# Item set {version} ({meta.get('case_id')})", "", f"Answer format for answerers: {itemset['answer_format']}", "",
          f"Data license: {meta.get('data_license_default')}", ""]
    for c in cards:
        md += [f"## {c['item_id']} [{c.get('task_type')}, {c.get('difficulty')}] card {c['card_sha256'][:12]}", "",
               f"**Question.** {c.get('question')}", "", f"**Input material.** {', '.join(c['input_material'])}", "",
               f"**Reference answer.** {c.get('reference_answer')} (answerable: {c.get('answerable')})", "",
               "**Key facts.** " + "; ".join(f"{f.get('id')} {f.get('desc', '')} accept={f.get('accept')} numeric={f.get('numeric')}"
                                             for f in bk_score.card_facts(c)), "",
               "**Evidence.** " + "; ".join(f"{e.get('paragraph_id')}: \"{e.get('quote')}\"" for e in c.get("evidence") or []), "",
               "**Scoring rule.** " + " | ".join(f"{k}: {v}" for k, v in c["scoring_rule"].items()), "",
               f"**Difficulty reason.** {c.get('difficulty_reason', '')}", ""]
    open(os.path.join(B, "itemset.md"), "w", encoding="utf-8").write("\n".join(md))
    readme = f"""# Reading benchmark package ({meta.get('case_id')}, {version})

Files: itemset.json (cards, versioned, per-card sha256) | itemset.md | bk_score.py (scorer, stdlib) |
score_sheet.csv (per item x probe: expected, auto score, reasons, raw output path, card hash, version) |
runs/{run_id}/ (run_config.json, responses/*.txt raw outputs, scores.jsonl) | failure_library.json | dashboard.md |
versions.json (version history, changed items, which scores stay comparable) | manifest.json (sha256 of every file).

Score any agent's answers on this item set (raw answers in, per-item 0/1/2 with reasons out):

    python3 bk_score.py --items itemset.json --responses answers.json --out my_run --agent NAME

answers.json = {{"<item_id>": "<answer text>"}}. Trace a score: item_id -> scores.jsonl row (card_sha256, scorer,
response_sha256) -> raw answer -> itemset.json card with the same card_sha256.

{CHECKER_LABEL}.
"""
    open(os.path.join(B, "README.md"), "w", encoding="utf-8").write(readme)
    man = {}
    for root, _, fs in os.walk(B):
        for fn in fs:
            p = os.path.join(root, fn)
            if fn != "manifest.json":
                man[os.path.relpath(p, B)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    json.dump({"kit": KIT, "itemset_version": version, "files": man}, open(os.path.join(B, "manifest.json"), "w"), indent=1)
    # --- result.json
    n_err = sum(len(e) for e, _ in lint_rows.values())
    mism = len(rows) - allm
    judgeable = [c["item_id"] for c in cards if not lint_rows[c["item_id"]][0] and all(r["match"] or r["probe"] in ADVISORY for r in rows if r["item_id"] == c["item_id"])]
    if not cards:
        status = "insufficient_evidence"
    elif len(judgeable) == len(cards) and len(cards) >= wo_n and not dup:
        status = "answered"
    else:
        status = "partial"
    claims, unc = [], []
    for c in cards:
        evl = []
        for e in c.get("evidence") or []:
            pid, q = e.get("paragraph_id"), e.get("quote", "")
            ok = pid in by_id and (wsnorm(q) in wsnorm(by_id[pid]["text"]) or wsnorm(q) in wsnorm(render_html_table(by_id[pid]["text"])))
            evl.append({"paragraph_id": pid, "quote": q, "verified": "quote verbatim in source" if ok else "NOT verified",
                        "location": f"material paragraph {pid}" + (f" ({by_id[pid]['type']}, section {by_id[pid]['section']})" if pid in by_id else "")})
        claims.append({"kind": "reference_answer" if c.get("answerable", True) is not False else "not_reported_boundary",
                       "item_id": c["item_id"], "statement": c.get("reference_answer"), "evidence": evl,
                       "source_id": ", ".join(dict.fromkeys(e["paragraph_id"] for e in evl if e["paragraph_id"])),
                       "location": "; ".join(e["location"] for e in evl), "condition": c.get("condition") or c.get("notes") or "",
                       "verified": "all quotes verbatim in source" if evl and all(e["verified"].startswith("quote") for e in evl) else "NOT all verified"})
        cu0 = c.get("uncertainties") if isinstance(c.get("uncertainties"), list) else []
        if c.get("answerable") is False and not any(isinstance(u, dict) and u.get("type") == "not_reported" for u in cu0):
            unc.append({"type": "not_reported", "item_id": c["item_id"], "description": c.get("reference_answer"),
                        "location": ", ".join(c["cite_ids"])})
        for e in lint_rows[c["item_id"]][0]:
            unc.append({"type": "needs_human_review", "item_id": c["item_id"], "description": f"lint error: {e}"})
        for wmsg in lint_rows[c["item_id"]][1]:
            if wmsg.startswith("term ") or "not traceable" in wmsg:
                unc.append({"type": "needs_human_review", "item_id": c["item_id"], "description": f"lint warning: {wmsg}"})
        cu = c.get("uncertainties") or []
        if isinstance(cu, (str, dict)):
            cu = [cu]
        for u in cu:
            unc.append({"item_id": c["item_id"], **(u if isinstance(u, dict) else {"type": "uncertain", "description": str(u)})})
    for d in meta.get("dangling_ids") or []:
        unc.append({"type": "input_issue", "description": f"{d} referenced in the case/workorder but absent from the material; not used as evidence"})
    for wmsg in meta.get("warnings") or []:
        unc.append({"type": "input_issue", "description": wmsg})
    for f in fails:
        if f["kind"] == "source_wording_risk":
            unc.append({"type": "needs_human_review", "item_id": f["item_id"], "description": "an answer quoting the evidence verbatim scores "
                        f"{f['got']} (the source's wording binds a value to another fact's label); a human should score such answers",
                        "location": f"benchmark/{f['raw_output']}"})
    for r in base_rows:
        if r.get("agree") is False:
            unc.append({"type": "needs_human_review", "item_id": r["item_id"], "description": f"scorer dispute on the extractive-baseline answer: auto {r['auto_score']} vs review {r['review_score']} ({r['review_reason'][:160]})",
                        "location": f"benchmark/{r['response_file']}"})
    unc.append({"type": "scope", "description": "Reference answers are source-conditioned on the supplied paragraph/table text (not PDF pixels); "
                "they were written by one agent and checked only mechanically (verbatim quotes, rule self-consistency). "
                "A second human/agent reviewer should confirm each reference answer before the item set is frozen."})
    unc.append({"type": "checker_scope", "description": CHECKER_LABEL})
    contract = meta.get("output_contract") if isinstance(meta.get("output_contract"), dict) else {}
    result_main = {
        "task_understanding": cdoc.get("task_understanding") or "four-item source-conditioned benchmark draft from the supplied material",
        "workorder_source": meta.get("workorder_source"), "itemset_version": version, "kit": KIT,
        "items": [{k: c.get(k) for k in ("item_id", "task_type", "question", "input_material", "answerable", "reference_answer",
                                           "key_facts", "forbidden", "evidence", "scoring_rule", "difficulty", "difficulty_reason",
                                           "data_license", "card_sha256", "workorder_entry")} | {
                   "judgeable": c["item_id"] in judgeable,
                   "checker": f"{sum(r['match'] for r in rows if r['item_id'] == c['item_id'])}/{sum(1 for r in rows if r['item_id'] == c['item_id'])} probes scored as the rule requires"}
                  for c in cards],
        "answer_format": itemset["answer_format"],
        "scoring_protocol": "0/1/2 per item by bk_score.py (rule in each card); total = sum over items; ties and disputes go to a human reviewer with the reasons column",
        "synthetic_checker": {"label": CHECKER_LABEL, "run_id": run_id, "probes": len(rows), "rule_agreement": f"{allm}/{len(rows)}",
                              "repeat_identical": repeat_ok, "mismatches": mism},
        "failure_analysis": {"checker_defects": [f for f in fails if f["kind"] == "checker_defect"][:8], "source_wording_risks": [f for f in fails if f["kind"] == "source_wording_risk"][:4],
                             "lint_errors": n_err, "lint_warnings": {k: v[1] for k, v in lint_rows.items() if v[1]},
                             "answer_failure_types": sorted(catalogue)},
        "real_run": {"label": BASELINE_LABEL, "run_id": base_id, "agent": "extractive_baseline",
                     "per_item": {r["item_id"]: {"auto_score": r["auto_score"], "review_score": r.get("review_score"),
                                                 "agree": r.get("agree"), "failure_type": r["failure_type"] or None,
                                                 "raw_output": "benchmark/" + r["response_file"]} for r in base_rows},
                     "total": f"{base_total}/{2 * len(base_rows)}", "repeat_identical": base_repeat,
                     "auto_vs_review_agreement": (f"{agree_n}/{len(reviewed)}" if reviewed else (review_err or "review not performed")),
                     "reviewer": "drafting agent, second pass, blind to the auto scores (not an independent human)" if reviewed else None,
                     "trace": "item_id -> runs/<run_id>/scores.jsonl row (card_sha256, response_sha256, scorer) -> responses/<item_id>.txt -> itemset.json card"},
        "method_comparison": {k: comparison[k] for k in ("old_rule", "new_rule", "same_probes", "kit_rule_correct", "naive_rule_correct")}
                             | {"wrong_under_old_rule": {k: v["naive_errors"][:4] for k, v in by_probe.items() if v["naive_errors"]}},
        "version_log": hist, "how_to_rerun": ("score any agent: python3 /app/output/benchmark/bk_score.py --items /app/output/benchmark/itemset.json "
                         "--responses answers.json --out run_dir ; edit items: change benchmark/cards.source.json, copy it to "
                         "<work>/cards.json and run bk_build.py of reading-benchmark-kit (scripts/bk_build.py) to log the next version"),
        "artifacts": sorted("benchmark/" + k for k in man) [:40],
        "run_status": {"status": status, "judgeable_items": judgeable, "takeover": "edit benchmark/cards.source.json (copy of /app/work/cards.json) and re-run the kit's bk_build.py; every file is regenerated and a new version is logged"},
    }
    if isinstance(cdoc.get("extra_result"), dict):
        for k, v in cdoc["extra_result"].items():
            result_main.setdefault(k, v)
    res = {k: None for k in contract}
    res.update({"case_id": meta.get("case_id"), "status": status, "result": result_main, "claims": claims, "uncertainties": unc})
    for k in contract:
        if res.get(k) is None:
            res[k] = {"note": f"field '{k}' from output_contract; see result for the content", "contract_text": contract[k]}
    json.dump(res, open(os.path.join(a.out, "result.json"), "w"), ensure_ascii=False, indent=1)
    rd = [f"# {meta.get('case_id')}: four-item reading benchmark draft ({version}, status {status})", "",
          "| item | type | difficulty | question | reference answer | evidence | judgeable |", "|---|---|---|---|---|---|---|"]
    for c in cards:
        cell = lambda x: str(x or "").replace("|", "/").replace("\n", " ")[:160]
        rd.append(f"| {c['item_id']} | {c.get('task_type')} | {c.get('difficulty')} | {cell(c.get('question'))} | "
                  f"{cell(c.get('reference_answer'))} | {', '.join(c['cite_ids'])} | {c['item_id'] in judgeable} |")
    rd += ["", f"Synthetic checker ({CHECKER_LABEL}): {allm}/{len(rows)} probes scored as the 0/1/2 rule requires; "
           f"the old keyword rule gets {naive_ok}/{len(rows)} right on the same probes (benchmark/rule_comparison.json).",
           "", f"Real run (extractive baseline, no model, {base_id}): {base_total}/{2 * len(base_rows)} "
           + (f"(auto vs review agreement {agree_n}/{len(reviewed)})" if reviewed else "(review not performed)") + "; "
           + ", ".join(f"{r['item_id']}={r['auto_score']}" + (f" {r['failure_type']}" if r["failure_type"] else "") for r in base_rows)
           + ". Per-item rows: benchmark/dashboard.md.",
           "", "Score any agent's answers: `python3 benchmark/bk_score.py --items benchmark/itemset.json --responses answers.json --out run1`.",
           "Details: benchmark/itemset.md (cards), score_sheet.csv (per item x probe with reasons and raw output path), "
           "failure_library.json, dashboard.md, versions.json, manifest.json; result.json holds every field."]
    open(os.path.join(a.out, "README.md"), "w", encoding="utf-8").write("\n".join(rd) + "\n")
    # --- summary print (< 3.5 KB)
    print(f"{version} ({'new' if version != prev_ver else 'unchanged'}; prev {prev_ver}) items={len(cards)} workorder={wo_n} status={status}")
    if prev_ver and version != prev_ver:
        print(f"changed={changes['changed']} added={changes['added']} removed={changes['removed']}")
    for c in cards:
        e, wv = lint_rows[c["item_id"]]
        sc = " ".join(f"{r['probe']}={r['auto_score']}{'' if r['match'] else '!'}" for r in rows if r["item_id"] == c["item_id"])
        print(f"[{c['item_id']}] errors={len(e)} warnings={len(wv)} | {sc}")
        for x in e[:4]:
            print("   ERROR", x[:200])
        for x in wv[:3]:
            print("   warn ", x[:200])
    for f in fails:
        if f["kind"] == "source_wording_risk":
            print(f"   ADVISORY {f['item_id']} {f['probe']}: a verbatim quote of the evidence got {f['got']} (source wording binds a "
                  f"value to another label). Informational only: do not edit cards for it; it is logged in uncertainties")
        if f["kind"] == "checker_defect":
            print(f"   DEFECT {f['item_id']} {f['probe']}: expected {f['expected']} got {f['got']} -> {f['fix'][:90]}")
            if f["probe"] == "gold":
                cd = next(c for c in cards if c["item_id"] == f["item_id"])
                for line in bk_score.explain_binding(cd, cd.get("reference_answer", ""))[:6]:
                    print("      binding:", line)
                print("      reasons:", "; ".join(f["reasons"])[:300])
    if dup:
        print("DUPLICATE item ids:", dup)
    if note_dup:
        print("   warn  version_note repeats the previous version's note: describe what changed and why")
    blind = not reviewed
    for r in base_rows:
        ans = open(os.path.join(B, r["response_file"]), encoding="utf-8").read()
        if blind:  # the reviewer judges before seeing the auto score
            print(f"baseline {r['item_id']} | answer: {ans[:260]}")
        else:
            print(f"baseline {r['item_id']} auto={r['auto_score']} review={r.get('review_score')}"
                  + f" | {'; '.join(r['reasons'])[:110]} | answer: {ans[:100]}")
    if review_err:
        print("   warn ", review_err)
    print("rule agreement", f"{allm}/{len(rows)}", "repeat identical", repeat_ok, f"(old keyword rule: {naive_ok}/{len(rows)})")
    import time as _t
    el = _t.time() - float(meta.get("prepare_time_unix") or _t.time())
    if status == "answered" and not reviewed and el <= 620:
        print("REVIEW (one write, then one re-run): auto scores are hidden until you review. Judge each baseline answer above with the card's 0/1/2 rule, "
              "write /app/work/review.json {\"Q1\": {\"score\": 0|1|2, \"reason\": \"<=25 words\"}, ...} and re-run this build. "
              "Do not edit cards.json for this.")
        return 0
    if el > 480:
        print(f"TIME: {el:.0f} s since prepare (budget 900 s incl. model time). STOP NOW: result.json is complete "
              f"and honest (status {status}); remaining issues are listed in its uncertainties.")
        return 0
    print("DONE" if status == "answered" else "FIX the ERROR/DEFECT lines in /app/work/cards.json and re-run (max 2 loops), else stop: result is partial and honest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
