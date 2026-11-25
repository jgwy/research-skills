#!/usr/bin/env python3
"""Step 2: validate the findings ledger and assign each finding an evidence tier with allowed wording.

Usage: python3 rd_ledger.py [--work /app/work]
Reads  work/findings.json (written by the agent, schema in templates/findings_schema.md)
Writes work/ledger.json (findings + tier + allowed/banned wording + problems) and work/wording_guide.md
Prints a compact table; fix any ERROR lines in findings.json and rerun before drafting.

Evidence tiers (alpha from findings.json, default 0.05):
  SIG-EXP   test reported, significant, experimental manipulation (randomised/controlled)  -> "X increased Y"
  SIG-OBS   test reported, significant, observational/correlational/unknown design         -> "X was associated with Y"
  NS        test reported, not significant                                                  -> "did not differ significantly"
  NO-TEST   numbers compared but no test reported                                           -> "was numerically higher; no test reported"
  FIG-ONLY  values only readable from a figure (no text/table number)                      -> "approximately", human check
  DESCR     single-group descriptive value (no comparison)                                  -> plain statement of value
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rd_common import DEFAULT_WORK, elapsed_note, parse_numbers, read_json, values_match, write_json, write_text  # noqa: E402

WORDING = {
    "SIG-EXP": {
        "en": ["significantly increased/decreased (test, p = ...)", "was significantly higher in X than Y",
               "Discussion: 'X increased Y in this model'; mechanism still hedged ('may act through')"],
        "zh": ["显著升高/降低（检验名，P = ...）", "X组显著高于Y组",
               "讨论：可写‘在本模型中X使Y升高’，机制仍需‘可能’"],
        "banned": ["proves", "demonstrates conclusively", "证实", "证明"],
    },
    "SIG-OBS": {
        "en": ["was associated with", "was significantly higher in X than in Y (p = ...)", "correlated with (r = ...)",
               "Discussion: 'may contribute to', 'is consistent with'; never causal"],
        "zh": ["与...显著相关", "X组显著高于Y组（P = ...）", "讨论：‘可能与...有关’，不写因果"],
        "banned": ["caused", "led to", "resulted in", "induced", "drives", "due to", "because of",
                   "导致", "引起", "造成", "促使", "由于"],
    },
    "NS": {
        "en": ["did not differ significantly (p = ...)", "was numerically higher but the difference was not significant (p = ...)",
               "no significant association was detected", "Discussion: discuss power / effect size; absence of evidence != evidence of absence"],
        "zh": ["差异无统计学意义（P = ...）", "数值略高，但未达显著水平（P = ...）",
               "讨论：说明检验效能/样本量，不等于‘无效’"],
        "banned": ["significantly", "increased", "decreased", "improved", "trend toward (without p)", "显著升高", "显著降低",
                   "明显", "no effect", "无效", "无影响"],
    },
    "NO-TEST": {
        "en": ["was numerically higher/lower (no statistical test was reported)", "values ranged from ... to ..."],
        "zh": ["数值上高于/低于（材料未报告统计检验）"],
        "banned": ["significant", "significantly", "显著", "clearly", "明显", "caused", "导致"],
    },
    "FIG-ONLY": {
        "en": ["approximately X (read from Fig. N; to be confirmed)", "qualitative: 'higher in A than B in Fig. N'"],
        "zh": ["约为X（由图N读取，待作者确认）", "定性描述：图N显示A高于B"],
        "banned": ["exact values not in the materials", "significant (unless a test is reported)", "显著"],
    },
    "DESCR": {
        "en": ["X was 12.4 +- 1.2 kPa (mean +- SD, n = 23)"],
        "zh": ["X为12.4 ± 1.2 kPa（均值 ± SD，n = 23）"],
        "banned": ["significant", "显著"],
    },
}
EXPERIMENTAL = re.compile(r"random|controlled|experiment|intervention|treat|knock|over-?express|in vitro|in vivo|trial|"
                          r"manipulat|随机|对照|实验|干预|敲除|敲低|过表达|处理组", re.I)
OBSERVATIONAL = re.compile(r"observ|cohort|cross-?section|case-?control|correlat|survey|registry|retrospective|"
                           r"观察|队列|横断面|相关|回顾", re.I)


def parse_p(p):
    """Return (value, comparator) from '0.003', '<0.001', 'p = 0.04', 'ns', None."""
    if p is None or p == "":
        return None, None
    s = str(p).strip().lower().replace("≤", "<=").replace("−", "-")
    if s in ("ns", "n.s.", "not significant", "无显著差异"):
        return 1.0, ">"
    m = re.search(r"(<=|>=|<|>|=)?\s*([0-9.]+(?:e-?\d+)?(?:\s*[x×]\s*10\^?-?\d+)?)", s)
    if not m:
        return None, None
    nums = parse_numbers(m.group(2))
    if not nums:
        return None, None
    return nums[0]["value"], (m.group(1) or "=")


def auto_fid(text, f, facts):
    """Resolve a value text to a fact: prefer facts whose locator/context matches the finding's source, figure or
    statement words; then any fact. Returns None when the number is not in the materials."""
    from rd_check import fact_match  # noqa: E402
    nums = parse_numbers(text)
    if not nums:
        return None
    n = nums[0]
    hits = [x for x in facts.values() if x.get("src_kind") != "draft" and fact_match(n, x)]
    if not hits:
        return None
    keys = [str(f.get(k) or "") for k in ("source", "figure")]
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", str(f.get("statement", "")))]

    def score(x):
        hay = (x.get("loc", "") + " " + x.get("context", "")).lower()
        sc = sum(3 for k in keys if k and (k.lower() in hay or hay.startswith(k.lower().split()[0])))
        sc += sum(1 for w in words if w in hay)
        return (sc, x.get("raw", "") == text.strip(), x.get("src_kind") != "computed")
    return max(hits, key=score)


def tier_of(f, design, alpha):
    pv, cmp_ = parse_p(f.get("p"))
    ci = f.get("ci")
    null = f.get("ci_null", 0)
    sig = None
    if pv is not None:
        sig = pv < alpha if cmp_ in ("=", "<", "<=") else False
        if cmp_ in ("<", "<=") and pv <= alpha:
            sig = True
    elif isinstance(ci, (list, tuple)) and len(ci) == 2:
        try:
            lo, hi = float(ci[0]), float(ci[1])
            sig = not (lo <= float(null) <= hi)
        except (TypeError, ValueError):
            sig = None
    comparative = bool(f.get("groups")) or bool(f.get("comparison"))
    if f.get("from_figure_only"):
        return "FIG-ONLY"
    if sig is None:
        return "NO-TEST" if comparative else "DESCR"
    if not sig:
        return "NS"
    d = (f.get("design") or design or "").lower()
    if EXPERIMENTAL.search(d) and not OBSERVATIONAL.search(d):
        return "SIG-EXP"
    return "SIG-OBS"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", default=DEFAULT_WORK)
    a = ap.parse_args()
    fpath = os.path.join(a.work, "findings.json")
    data = read_json(fpath)
    if data is None:
        print(f"ERROR: {fpath} missing or invalid JSON. See templates/findings_schema.md.")
        sys.exit(2)
    state = read_json(os.path.join(a.work, "rd_state.json"), {}) or {}
    lang = state.get("lang", "en")
    facts = {}
    try:
        with open(os.path.join(a.work, "facts.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                x = __import__("json").loads(line)
                facts[x["fid"]] = x
    except OSError:
        pass
    refs = read_json(os.path.join(a.work, "refs.json"), []) or []
    ref_ids = {str(r.get("rid")) for r in refs if r.get("rid")}
    design = data.get("design", "")
    alpha = float(data.get("alpha", 0.05) or 0.05)
    problems = []
    out_f = []
    for f in data.get("findings", []):
        fid = f.get("id") or f"R{len(out_f) + 1}"
        t = tier_of(f, design, alpha)
        probs = []
        newvals = []
        for v in f.get("values", []) or []:
            if isinstance(v, (str, int, float)):
                v = {"text": str(v)}
            if not v.get("fid") and not v.get("derived"):
                hit = auto_fid(v.get("text", ""), f, facts)
                if hit:
                    v = {**v, "fid": hit["fid"], "auto": True, "loc": hit["loc"]}
            newvals.append(v)
            ref = v.get("fid")
            if ref and ref not in facts:
                probs.append(f"value fid {ref} not in facts.jsonl")
            elif ref:
                nums = parse_numbers(v.get("text", ""))
                if nums and not any(values_match(n["value"], n["decimals"], facts[ref]["value"]) for n in nums):
                    probs.append(f"value text '{v.get('text')}' does not match {ref} raw '{facts[ref]['raw']}'")
            elif not v.get("derived") and not v.get("loc"):
                probs.append(f"value '{v.get('text')}' not matched in the materials: write it exactly as the source does, "
                             f"or mark it computed with {{\"text\", \"derived\": formula}}")
        if not (f.get("figure") or f.get("source")):
            probs.append("no figure/table/source locator")
        if t in ("SIG-EXP", "SIG-OBS", "NS") and not f.get("test"):
            probs.append("p or CI given but test name missing (write 'test not stated' if the source omits it)")
        if f.get("errbar") and str(f.get("errbar")).upper() not in ("SD", "SEM", "SE", "95% CI", "CI", "IQR", "RANGE", "UNDEFINED"):
            probs.append(f"errbar '{f.get('errbar')}' should be SD/SEM/95% CI/IQR/range/UNDEFINED")
        flags = []
        if t in ("NO-TEST", "FIG-ONLY"):
            flags.append("human-confirm")
        if str(f.get("errbar", "")).upper() == "UNDEFINED":
            flags.append("error-bar type undefined in source")
        g = WORDING[t]
        f = {**f, "values": newvals}
        out_f.append({**f, "id": fid, "tier": t, "allowed": g["zh"] if lang == "zh" else g["en"], "banned": g["banned"],
                      "flags": flags, "problems": probs})
        for p in probs:
            problems.append(f"{fid}: {p}")
    out_d = []
    for d in data.get("discussion_points", []) or []:
        probs = []
        lit = [str(x).strip("[]") for x in (d.get("literature") or [])]
        unknown = [x for x in lit if ref_ids and x not in ref_ids]
        if unknown:
            probs.append(f"literature {unknown} not in refs.json (cite only references present in the materials)")
        if lit and not ref_ids:
            probs.append("literature cited but no reference list was found in the materials; mark as 'to be verified'")
        if not d.get("basis") and not lit:
            probs.append("no basis (finding ids) and no literature: unsupported claim")
        typ = (d.get("type") or "").lower()
        if "mechan" in typ or "specul" in typ:
            d.setdefault("hedge_required", True)
        out_d.append({**d, "problems": probs})
        problems += [f"{d.get('id')}: {p}" for p in probs]
    cats = {str(l.get("category", "")).lower() for l in data.get("limitations", []) or []}
    lim_cats = {"sample", "measurement", "method", "statistics", "design", "generalizability", "analysis", "data"}
    if len(cats & lim_cats) < 2:
        problems.append(f"limitations cover {sorted(cats)}; give >= 2 specific categories (sample/measurement/method/"
                        "statistics/design/generalizability) each tied to this study's materials")
    ledger = {**data, "findings": out_f, "discussion_points": out_d, "problems": problems, "lang": lang}
    write_json(os.path.join(a.work, "ledger.json"), ledger)
    lines = ["# Wording guide (generated by rd_ledger.py; follow it when drafting)\n"]
    for f in out_f:
        lines.append(f"## {f['id']} [{f['tier']}] {f.get('figure') or f.get('source', '')}\n{f.get('statement', '')}\n"
                     f"- allowed: " + " | ".join(f["allowed"]) + "\n- banned: " + ", ".join(f["banned"])
                     + (f"\n- flags: {', '.join(f['flags'])}" if f["flags"] else ""))
    write_text(os.path.join(a.work, "wording_guide.md"), "\n".join(lines))
    print(f"{'id':6} {'tier':9} {'figure':14} statement")
    for f in out_f:
        print(f"{f['id']:6} {f['tier']:9} {str(f.get('figure') or '')[:14]:14} {str(f.get('statement', ''))[:70]}")
    tiers = {}
    for f in out_f:
        tiers[f["tier"]] = tiers.get(f["tier"], 0) + 1
    print("tiers:", tiers, "| discussion points:", len(out_d), "| limitations:", len(data.get("limitations", []) or []))
    for p in problems:
        print("ERROR" if "not in facts" in p or "unsupported" in p else "WARN", p)
    print(f"Wrote ledger.json and wording_guide.md. {elapsed_note(a.work)}")
    print("Next: write work/sections/01_results.md and 02_discussion.md (both in ONE step). ERROR lines above: fix in "
          "findings.json only if a value is wrong; WARN lines are advisory. Do not look up fids (values link "
          "automatically) and do not open wording_guide.md unless a tier above looks wrong.")


if __name__ == "__main__":
    main()
