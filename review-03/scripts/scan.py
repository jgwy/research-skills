#!/usr/bin/env python3
"""Step 2: deterministic pre-screen of the manuscript. Produces CANDIDATES with locators, never verdicts.

Usage: python3 /skills/weekly-skill/scripts/scan.py            # run all modules, print a compact digest
       python3 /skills/weekly-skill/scripts/show.py --scan MOD  # full detail of one module afterwards

Modules: structure, declarations, numbers, arith, stats, citations, logic, figtab, terms, privacy.
Every item names paragraph ids (pid#sN). A candidate is only a pointer: read the sentence before reporting it.
Writes /app/work/scan.json.
"""
import os
import re
import sys
from collections import defaultdict, Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rvlib import SCAN, load_corpus, load_profile, save_json, norm_ws, split_sentences, clip  # noqa: E402

CANON = [
    ("abstract", r"abstract|summary|摘要"), ("introduction", r"introduction|background|引言|前言"),
    ("statistics", r"statistic|data analysis|analyses"),
    ("methods", r"method|materials|experimental|study design|participants|procedure|patients|方法"), ("results", r"result|findings|结果"),
    ("discussion", r"discussion|讨论"), ("limitations", r"limitation"), ("conclusion", r"conclu|结论"),
    ("references", r"reference|bibliograph|literature cited|参考文献"),
    ("data_availability", r"data availab|availability of data|data access|data sharing"),
    ("ethics", r"ethic|irb|institutional review"), ("funding", r"funding|financial support|grant"),
    ("competing_interests", r"competing|conflicts? of interest|declaration of interest"),
    ("author_contributions", r"author contribution|contributions"), ("acknowledgements", r"acknowledg|致谢"),
]
DECL = {
    "data_availability": r"data availab|availability of (data|materials)|data (are|is|were) (publicly |freely |openly )?available|"
                         r"available (from|upon|on) (the )?(corresponding author|reasonable request|request)|deposited in|"
                         r"accession (number|code)|\b(zenodo|figshare|dryad|github|osf\.io|geo|sra|pdb|dataverse)\b|"
                         r"supporting information files",
    "code_availability": r"code (is |are )?(available|deposited)|source code|github\.com|software (is )?available",
    "ethics_approval": r"ethic\w* (committee|approval|board|review)|institutional review board|\bIRB\b|approved by the|"
                       r"approval (number|no\.?|code)|declaration of helsinki|research ethics",
    "informed_consent": r"informed consent|consent (was|were) obtained|written consent|verbal consent|waive\w* (of )?(the )?consent|"
                        r"assent|parental consent|consent form",
    "animal_welfare": r"\b(IACUC|ARRIVE|animal care|animal ethics|animal welfare|euthan\w+|anim\w+ experiments? (were )?approved)",
    "trial_registration": r"\bNCT\d{8}\b|ISRCTN\d+|ChiCTR[-\w]+|ACTRN\d+|IRCT\w+|CTRI/[\w/]+|trial registration|"
                          r"registered (at|with|in) (clinicaltrials|the)|prospectively registered|retrospectively registered",
    "competing_interests": r"competing interests?|conflicts? of interest|declare(s|d)? (that )?(they have )?no|"
                           r"no (financial|competing)|declaration of interest",
    "funding": r"\bfund(ed|ing)\b|\bgrant(s|ed)?\b (no|number|from)|financial support|supported by (the |a )?grant|"
               r"supported by the [A-Z]|\bfunder",
    "author_contributions": r"author(s')? contributions?|CRediT|conceptuali[sz]ation[,:]|contributed equally",
    "reporting_guideline": r"\b(CONSORT|STROBE|PRISMA|ARRIVE|STARD|TRIPOD|SPIRIT|CARE|SRQR|COREQ|CHEERS|MOOSE|SQUIRE|"
                           r"MIQE|MIAME|EQUATOR)\b",
    "third_party_material": r"reproduced (with|by) permission|reproduced from|redrawn from|modified from|taken from|source: |adapted (with permission )?from|reprinted (with permission )?from|"
                            r"courtesy of|©|copyright|\bCC[- ]BY\b|creative commons|licen[cs]ed under|open access article",
    "preprint_or_version": r"preprint|bioRxiv|medRxiv|arXiv|SSRN|research square|in press|unpublished|personal communication|"
                           r"retract\w*|erratum|corrigendum",
}
DESIGN = {
    "randomized_trial": r"randomi[sz]ed|random allocation|randomly (assigned|allocated)",
    "cross_sectional": r"cross[- ]sectional",
    "cohort_longitudinal": r"\bcohort\b|longitudinal|prospective|follow[- ]up",
    "retrospective": r"retrospective",
    "case_control": r"case[- ]control",
    "observational_correlational": r"observational|correlation(al)?|associat\w+ (between|with)",
    "experimental_lab": r"\bin vitro\b|\bin vivo\b|specimens?|samples were tested|apparatus|experiment(s|al) (were|was)",
    "simulation_model": r"simulat\w+|finite element|numerical model|monte carlo",
    "qualitative": r"interview\w*|focus group|thematic analysis|qualitative",
    "meta_review": r"meta-analys\w+|systematic review",
    "machine_learning": r"\b(neural network|deep learning|machine learning|classifier|training set|test set|benchmark)\b",
}
STAT = {
    "test_names": r"t[- ]test|anova|chi[- ]?squared?|χ2|mann[- ]whitney|wilcoxon|kruskal|fisher'?s exact|"
                  r"(linear|logistic|poisson|cox|multivariable|multiple|mixed[- ]effects?) (regression|model)|"
                  r"pearson|spearman|correlation coefficient|tukey|bonferroni|post[- ]hoc|bootstrap",
    "multiple_comparison": r"bonferroni|holm|benjamini|false discovery|\bFDR\b|multiple (comparison|testing)|tukey|"
                           r"dunnett|sidak|corrected p|adjusted p",
    "power_sample_size": r"power (analysis|calculation)|sample size (calculation|estimation|was calculated|was determined)|"
                         r"G\*?Power|statistical power|\bpower of\b|effect size of",
    "randomization": r"randomi[sz]\w+|random (allocation|assignment|number)|block randomi",
    "blinding": r"blind\w*|mask\w*|allocation concealment",
    "missing_data": r"missing (data|values)|imput\w+|lost to follow|drop[- ]?outs?|withdr[ae]w\w*|excluded (from|because|due)",
    "software": r"\bSPSS\b|\bStata\b|\bSAS\b|\bR (software|version|package)|\bR\s?\d\.\d|python|matlab|graphpad|prism|origin(pro)?",
    "assumption_checks": r"normality|shapiro|kolmogorov|levene|homoscedastic|q-q plot|residual",
    "effect_sizes": r"odds ratio|(?-i:\bOR\b)|hazard ratio|(?-i:\bHR\b)|relative risk|(?-i:\bRR\b)|cohen'?s d|η2|eta squared|β\s*=|"
                    r"beta coefficient|mean difference|\br\s*=\s*-?0?\.\d|(?-i:\bR2\b|R\^2|\bAUC\b)",
    "confidence_intervals": r"95\s?%\s?CI|confidence interval|(?-i:\bCI\b)|credible interval",
    "dispersion": r"±|(?-i:\bSD\b|\bSEM?\b|\bIQR\b)|standard deviation|standard error|interquartile|\brange\b",
    "replication": r"triplicate|duplicate|independent (experiments|replicates)|replicate[sd]?|repeated (\d+|three|five) times|"
                   r"\bn\s*=\s*\d+ (per|for each)",
    "control_group": r"control (group|condition|samples?|arm)|placebo|sham|baseline (group|samples?)|comparator|untreated",
}
CAUSAL = r"\b(caus(e|es|ed|ing|al)|leads? to|led to|results? in|resulted in|effect of|impact of|due to|attribut\w+ to|" \
         r"drives?|driven by|determin(es|ed) by|contribut\w+ to|promot\w+|prevent\w*|protect\w*|improv\w+|reduc\w+|increas\w+)\b"
OVERCLAIM = r"\b(prove[sdn]?|proof|demonstrat\w+ (conclusively|clearly|unequivocally)|clearly (show|demonstrat)\w*|" \
            r"undoubtedly|definitive\w*|always|never|all (patients|cases|samples|materials)|universal\w*|for the first time|" \
            r"first (study|report|time)|novel|unprecedented|dramatic\w*|remarkabl\w+|robust(ly|ness)?|significantly (better|improv\w+))\b"
AIM = r"\b(we aim\w*|the aim|aims? (of|to|was)|objective\w*|purpose of|we (hypothesi[sz]e|propose|investigate\w*|examine\w*|sought)|" \
      r"hypothes[ie]s|research question|this (study|paper|work) (aims|investigates|examines|presents|reports))"
LIMIT = r"\blimitation\w*|caution|should be interpreted|cannot (be )?(rule|infer|conclude|establish)|generali[sz]ab\w+|bias(es)?\b"
UNCITED_CLAIM = r"\b(it is (well )?(known|established|accepted)|well[- ]known|widely (used|accepted|reported|recognized)|" \
                r"previous (studies|research|work)|studies have (shown|reported|found)|has been (shown|reported|demonstrated)|" \
                r"evidence (suggests|shows|indicates)|according to|is known to|commonly)\b"
PRIVACY = {
    "email": r"[\w.+-]+@[\w-]+\.[\w.]+",
    "phone": r"(?<!\d)(\+?\d{1,3}[ -]?)?(\(\d{2,4}\)[ -]?)?\d{3,4}[ -]\d{3,4}[ -]?\d{0,4}(?!\d)",
    "id_number": r"\b(ID|MRN|medical record|patient (no|number|id)|passport|social security|SSN|身份证)\b[^.]{0,30}\d{4,}",
    "date_of_birth": r"(born on|date of birth|DOB)\b",
    "names_initials": r"\b(patient|participant|subject|case)\s+([A-Z]\.\s?){1,3}[A-Z]?\.?|Mr\.|Mrs\.|Ms\.",
    "exact_dates": r"\b(admitted|presented|visited|operated|died) (on|at) [A-Z]?[a-z]* ?\d{1,2}",
    "photos_faces": r"photograph\w* of (the )?(patient|participant|face)|facial (image|photo)|identifiable (image|photo|information)",
    "location_detail": r"\b(village|street|address|household)\b[^.]{0,40}\d",
}
CIT_NUM = re.compile(r"\[(\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)\]|\((\d{1,3}(?:\s*[-–,]\s*\d{1,3})*)\)(?=[\s.,;])")
CIT_AY = re.compile(r"([A-Z][A-Za-z'\-]+)(?: et al\.?| and [A-Z][A-Za-z'\-]+| & [A-Z][A-Za-z'\-]+)?,?\s*\(?((?:19|20)\d\d)[a-z]?\)?")


def sents_of(p):
    t = norm_ws(p["text"])
    return [(i, t[a:b]) for i, (a, b) in enumerate(split_sentences(t), 1)]


def canon(sec):
    s = (sec or "").lower()
    for name, rx in CANON:
        if re.search(rx, s):
            return name
    return None


def expand(spec):
    out = set()
    for part in re.split(r"\s*,\s*", spec):
        m = re.match(r"(\d+)\s*[-–]\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < b - a < 60:
                out.update(range(a, b + 1))
        elif part.strip().isdigit():
            out.add(int(part))
    return out



# Compliance register: which elements each declaration carries (element present / not seen in the matched sentences).
ELEMENTS = {
    "ethics_approval": {"committee": r"committee|board|\bIRB\b|\bIACUC\b|\bREC\b|伦理",
                        "approval_id": r"(approval|protocol|reference|ref\.?|permit|license|licence|number|no\.|code|ID)\s*(no\.?|number|#|:)?\s*"
                                       r"[A-Z0-9][\w/\-.]*\d|\b[A-Z]{2,}[-/]\d[\w/\-.]*",
                        "date": r"\b(19|20)\d\d\b"},
    "informed_consent": {"form": r"written|verbal|oral|electronic|online|signed|implied",
                         "who": r"participant|patient|parent|guardian|legal|next of kin|caregiver|respondent|subject",
                         "waiver": r"waive|exempt|not required"},
    "trial_registration": {"registry_id": r"\bNCT\d{8}\b|ISRCTN\d+|ChiCTR[-\w]+|ACTRN\d+|IRCT\w+|CTRI/[\w/]+|DRKS\d+|CRD\d+"},
    "funding": {"grant_id": r"\b(grant|award|project)\s*(no\.?|number|#)?\s*[:]?\s*[A-Z0-9][\w/\-.]*\d|\b[A-Z]{2,}[-/ ]?\d{3,}",
                "funder_role": r"no role|role of the funder|had no (role|influence)|did not (have|play) a role",
                "no_funding": r"no (specific |external )?(funding|grant)|not (receive|funded)"},
    "competing_interests": {"none_declared": r"(declare|have|report)s? (that )?(they have )?no|no (competing|conflicts?)|none declared",
                            "disclosed_ties": r"employ|consult|honorari|stock|share|patent|advisory|speaker|received (fees|grants|funding)"},
    "data_availability": {"repository": r"zenodo|figshare|dryad|github|osf\.io|\bGEO\b|\bSRA\b|dataverse|repository|archive",
                          "identifier": r"\bGSE\d+|\bPRJ\w+|\bSR[APRX]\d+|10\.\d{4,9}/\S+|accession\s*(no\.?|number|code)?\s*:?\s*\w*\d",
                          "on_request": r"request",
                          "within_paper": r"within the (paper|manuscript|article)|supporting information"},
    "animal_welfare": {"guideline": r"ARRIVE|Guide for the Care|2010/63|NIH guide|national (guidelines|regulations)",
                       "committee": r"IACUC|committee|board",
                       "humane_endpoints": r"euthan\w+|anaesthe\w+|anesthe\w+|humane|sacrific\w+"},
    "third_party_material": {"permission": r"permission", "licence": r"licen[cs]|CC[- ]BY|creative commons|public domain"},
    "author_contributions": {"roles": r"conceptuali|methodolog|writing|investigation|formal analysis|supervision|contributed"},
}


def compliance_register(decl):
    reg = {}
    for k, hits in decl.items():
        if k not in ELEMENTS:
            continue
        text = " ".join(h["text"] for h in hits)
        row = {"found_at": [h["loc"] for h in hits[:4]], "elements": {}}
        for el, rx in ELEMENTS[k].items():
            m = re.search(rx, text, re.I)
            row["elements"][el] = m.group(0)[:50] if m else None
        reg[k] = row
    return reg


def main():
    corpus = load_corpus()
    prof = load_profile()
    mans = {s["source_id"] for s in corpus["sources"] if s.get("role") in ("manuscript", None)} or \
        {s["source_id"] for s in corpus["sources"]}
    paras = [p for p in corpus["paragraphs"] if p["source_id"] in mans]
    body = [p for p in paras if p.get("kind") != "reference"]
    refs = [p for p in paras if p.get("kind") == "reference"]
    res = {}

    # structure
    found = defaultdict(list)
    for p in paras:
        c = canon(p.get("section"))
        if c:
            found[c].append(p["pid"])
    for name, rx in CANON:
        if name not in found:
            for p in body:
                if re.match(r"^(\d+(\.\d+)*\.?\s*)?(" + rx + r")\w*\s*[:.]?\s*$", norm_ws(p["text"])[:60], re.I):
                    found[name].append(p["pid"])
    toc, last = [], None
    for p in paras:
        sec = p.get("section") or ""
        if sec != last:
            toc.append({"section": sec, "first": p["pid"], "n": 0, "chars": 0, "page": p.get("page")})
            last = sec
        toc[-1]["n"] += 1
        toc[-1]["chars"] += len(p["text"])
    res["structure"] = {"present": {k: v[:3] for k, v in found.items()},
                        "absent": [n for n, _ in CANON if n not in found], "toc": toc,
                        "n_paragraphs": len(body), "n_reference_entries": len(refs),
                        "note": "absent = no section/heading of that name; a statement may still sit inside another "
                                "section (see declarations)."}

    # declarations
    decl = {}
    for k, rx in DECL.items():
        hits = []
        for p in body:
            for i, s in sents_of(p):
                if re.search(rx, s, re.I):
                    hits.append({"loc": f"{p['pid']}#s{i}", "text": clip(s, 220)})
        decl[k] = hits[:8]
    res["declarations"] = decl
    res["compliance"] = compliance_register(decl)

    # design and statistics vocabulary
    design = {}
    alltext = " ".join(norm_ws(p["text"]) for p in body)
    for k, rx in DESIGN.items():
        n = len(re.findall(rx, alltext, re.I))
        if n:
            design[k] = n
    stat = {}
    for k, rx in STAT.items():
        hits = []
        for p in body:
            for i, s in sents_of(p):
                if re.search(rx, s, re.I):
                    hits.append({"loc": f"{p['pid']}#s{i}", "text": clip(s, 180)})
        stat[k] = {"count": len(hits), "first": hits[:4]}
    pvals, sig_no_p, p_issues = [], [], []
    for p in body:
        for i, s in sents_of(p):
            for m in re.finditer(r"\b[pP]\s*(?:-?value)?\s*(=|<|>|<=|>=|≤|≥)\s*(0?\.\d+|\d(?:\.\d+)?(?:\s*[x×]\s*10\s*[-−]\s*\d+)?|"
                                 r"\d\.\d+e-?\d+)", s):
                v = m.group(2)
                pvals.append({"loc": f"{p['pid']}#s{i}", "p": m.group(0)})
                try:
                    fv = float(v.replace(" ", ""))
                    if fv > 1:
                        p_issues.append({"loc": f"{p['pid']}#s{i}", "issue": f"p value > 1: {m.group(0)}"})
                    if m.group(1) == "=" and fv == 0:
                        p_issues.append({"loc": f"{p['pid']}#s{i}", "issue": f"p reported as exactly 0: {m.group(0)}"})
                except ValueError:
                    pass
            if re.search(r"\bsignifican\w+", s, re.I) and not re.search(r"\b[pP]\s*[=<>≤≥]|CI\b|confidence|non-?signific|not signific",
                                                                       s, re.I):
                sig_no_p.append({"loc": f"{p['pid']}#s{i}", "text": clip(s, 160)})
    ineq_only = sum(1 for x in pvals if re.search(r"<\s*0?\.05\b", x["p"]))
    res["stats"] = {"design_words": design, "vocab": stat, "p_values": {"count": len(pvals), "only_threshold_p<0.05": ineq_only,
                                                                       "list": pvals[:20]},
                    "p_value_anomalies": p_issues, "significant_without_p_or_CI_in_sentence": sig_no_p[:15]}

    # numbers: abstract vs body; k/n (x%) arithmetic; sample sizes
    abstract = [p for p in body if canon(p.get("section")) == "abstract" or p.get("kind") == "abstract"]
    if not abstract and body:
        abstract = body[:1]
    rest_text = " ".join(norm_ws(p["text"]) for p in body if p not in abstract)
    ab_nums = []
    for p in abstract:
        for i, s in sents_of(p):
            for m in re.finditer(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(%|-fold|fold|times|mg|g|kg|ml|mm|cm|MPa|GPa|K|°C|h|days?|years?|"
                                 r"participants|patients|samples|subjects)?", s):
                v = m.group(1)
                if len(v) < 2 and not m.group(2):
                    continue
                if re.fullmatch(r"(19|20)\d\d", v):
                    continue
                if not re.search(r"(?<![\d.])" + re.escape(v) + r"(?![\d])", rest_text):
                    ab_nums.append({"loc": f"{p['pid']}#s{i}", "value": m.group(0).strip(), "context": clip(s, 160)})
    pct = []
    for p in body:
        t = norm_ws(p["text"])
        for m in re.finditer(r"(\d+)\s*/\s*(\d+)\s*\(\s*(\d+(?:\.\d+)?)\s*%\s*\)", t):
            k, n, x = int(m.group(1)), int(m.group(2)), float(m.group(3))
            if n and abs(100 * k / n - x) > 0.6:
                pct.append({"loc": p["pid"], "text": m.group(0), "expected_pct": round(100 * k / n, 1)})
    ns = defaultdict(list)
    for p in body:
        for i, s in sents_of(p):
            for m in re.finditer(r"\b[nN]\s*=\s*(\d[\d,]*)", s):
                ns[m.group(1).replace(",", "")].append(f"{p['pid']}#s{i}")
            for m in re.finditer(r"\b(\d[\d,]{1,6})\s+(participants|patients|subjects|respondents|adolescents|children|adults|"
                                 r"students|pupils|people|persons|families|households|schools|hospitals|sites|plants|mice|rats|animals|samples|"
                                 r"specimens|cells|cases|controls|individuals|women|men|eyes|teeth|images|records)\b", s, re.I):
                ns[m.group(1).replace(",", "") + " " + m.group(2).lower()].append(f"{p['pid']}#s{i}")
    res["numbers"] = {"abstract_numbers_not_found_elsewhere": ab_nums[:20],
                      "count_percent_mismatch": pct[:15],
                      "sample_size_mentions": {k: v[:5] for k, v in sorted(ns.items(), key=lambda kv: -len(kv[1]))[:20]},
                      "note": "an abstract number absent from the body may be a mismatch, a rounding, or a value only in a "
                              "figure; check the result section and tables before reporting."}

    # arithmetic plausibility: estimate outside its CI, t/p mismatch, stated duration vs date span
    arith = []
    MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
    for p in body:
        for i, s in sents_of(p):
            loc = f"{p['pid']}#s{i}"
            for m in re.finditer(r"(-?\d+(?:\.\d+)?)\s*[,;]?\s*\(?\s*(?:95\s?%\s?(?:CI|confidence interval)[:,]?\s*)"
                                 r"\[?(-?\d+(?:\.\d+)?)\s*(?:-|to|,|\u2013)\s*(-?\d+(?:\.\d+)?)", s):
                try:
                    x, a, b = float(m.group(1)), float(m.group(2)), float(m.group(3))
                except ValueError:
                    continue
                lo, hi = min(a, b), max(a, b)
                if not (lo - 1e-9 <= x <= hi + 1e-9):
                    arith.append({"loc": loc, "issue": f"estimate {x} outside its CI [{lo}, {hi}]", "text": clip(s, 160)})
            for m in re.finditer(r"\bt\s*(?:\(\s*\d+\s*\))?\s*=\s*(-?\d+(?:\.\d+)?)\s*[,;]\s*[pP]\s*([=<])\s*(0?\.\d+)", s):
                tv, pv = abs(float(m.group(1))), float(m.group(3))
                if (tv < 1.0 and pv < 0.05) or (tv > 4 and pv > 0.2):
                    arith.append({"loc": loc, "issue": f"t = {m.group(1)} with p {m.group(2)} {m.group(3)} is implausible", "text": clip(s, 160)})
            m = re.search(r"\b(\d{1,3})[- ](month|year|week)s?\b", s, re.I)
            d = re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\.?\s+(\d{4})\s*(?:to|until|through|-|\u2013)\s*"
                          r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\.?\s+(\d{4})", s, re.I)
            if d:
                span = (int(d.group(4)) - int(d.group(2))) * 12 + MONTHS[d.group(3).lower()[:3]] - MONTHS[d.group(1).lower()[:3]] + 1
                arith.append({"loc": loc, "issue": f"date span {d.group(0)} = {span} months"
                              + (f"; sentence also states {m.group(0)}" if m else ""), "text": clip(s, 160)})
    durations = []
    for p in body:
        for i, s in sents_of(p):
            for m in re.finditer(r"\b(\d{1,3})[- ](month|year|week)s?[- ](period|study|follow)", s, re.I):
                durations.append(f"{m.group(0)} @ {p['pid']}#s{i}")
    for p in body:
        t = norm_ws(p["text"])
        if re.search(r"(using|as follows|formula|equation|calculated (as|by)|computed (as|by))\s*:?\s*$", t, re.I):
            arith.append({"loc": p["pid"], "issue": "paragraph ends where a formula/equation should follow (lost in the text?)",
                          "text": clip(t[-160:], 160)})
    res["arith"] = {"flags": arith[:20], "stated_durations": durations[:10],
                    "note": "compare every date span with every stated duration; recompute totals (enrolled - excluded = "
                            "analysed), k/n percentages and group sums yourself"}

    # citations
    cited_num, cited_where, ay = set(), defaultdict(list), []
    uncited_claims = []
    for p in body:
        for i, s in sents_of(p):
            nums = set()
            for m in CIT_NUM.finditer(s):
                nums |= expand(m.group(1) or m.group(2))
            for n in nums:
                if n == 0 or n > 400:
                    continue
                cited_num.add(n)
                cited_where[n].append(f"{p['pid']}#s{i}")
            for m in CIT_AY.finditer(s):
                ay.append((m.group(1), m.group(2), f"{p['pid']}#s{i}"))
            if re.search(UNCITED_CLAIM, s, re.I) and not nums and not CIT_AY.search(s):
                uncited_claims.append({"loc": f"{p['pid']}#s{i}", "text": clip(s, 170)})
    ref_entries = []
    for j, p in enumerate(refs, 1):
        t = norm_ws(p["text"])
        m = re.match(r"^\[?(\d{1,3})[\].)]?\s", t)
        num = int(m.group(1)) if m else j
        ym = re.search(r"\b(19|20)\d\d\b", t)
        doi = re.search(r"10\.\d{4,9}/\S+", t)
        ref_entries.append({"n": num, "pid": p["pid"], "year": ym.group(0) if ym else None, "doi": doi.group(0).rstrip(".") if doi else None,
                            "text": clip(t, 420)})
    ref_nums = {r["n"] for r in ref_entries}
    style = "numeric" if cited_num and len(cited_num) >= len(ay) / 2 else ("author_year" if ay else "none_detected")
    cit = {"style": style, "reference_entries": len(ref_entries), "in_text_numeric_cited": len(cited_num)}
    if style == "numeric" and ref_entries:
        cit["cited_but_not_in_list"] = sorted(n for n in cited_num if n not in ref_nums)[:30]
        cit["listed_but_never_cited"] = sorted(n for n in ref_nums if n not in cited_num)[:30]
    elif style == "author_year" and ref_entries:
        miss = []
        for name, yr, where in ay:
            if not any(name.lower() in r["text"].lower() and yr in r["text"] for r in ref_entries):
                miss.append(f"{name} {yr} @ {where}")
        cit["author_year_not_matched_in_list"] = sorted(set(miss))[:25]
    years = Counter(r["year"] for r in ref_entries if r["year"])
    cit["reference_years"] = dict(sorted(years.items())[-12:])
    cit["refs_without_doi"] = sum(1 for r in ref_entries if not r["doi"])
    cit["preprint_or_retraction_mentions"] = [r for r in ref_entries if re.search(r"preprint|arxiv|biorxiv|medrxiv|retract|in press|"
                                                                                r"unpublished|personal communication", r["text"], re.I)][:10]
    cit["claims_without_citation"] = uncited_claims[:15]
    cit["citing_sentences"] = {str(n): v[:3] for n, v in sorted(cited_where.items())[:80]}
    cit["entries"] = ref_entries[:200]
    res["citations"] = cit

    # logic: aims, causal language, overclaims, limitations, conclusions
    lg = {"aims_hypotheses": [], "causal_language": [], "overclaim_words": [], "limitations_statements": [],
          "conclusion_sentences": []}
    for p in body:
        c = canon(p.get("section"))
        for i, s in sents_of(p):
            loc = f"{p['pid']}#s{i}"
            if re.search(AIM, s, re.I):
                lg["aims_hypotheses"].append({"loc": loc, "text": clip(s, 200)})
            if c in ("abstract", "discussion", "conclusion", "results", None) and re.search(CAUSAL, s, re.I):
                lg["causal_language"].append({"loc": loc, "sec": c, "text": clip(s, 170)})
            if re.search(OVERCLAIM, s, re.I):
                lg["overclaim_words"].append({"loc": loc, "word": re.search(OVERCLAIM, s, re.I).group(0), "text": clip(s, 160)})
            if re.search(LIMIT, s, re.I):
                lg["limitations_statements"].append({"loc": loc, "text": clip(s, 160)})
            if c == "conclusion" or (c == "abstract" and re.match(r"(?i)(conclusions?|in conclusion|overall|these (results|findings))", s)):
                lg["conclusion_sentences"].append({"loc": loc, "text": clip(s, 200)})
    obs = sum(design.get(k, 0) for k in ("cross_sectional", "observational_correlational", "retrospective", "case_control"))
    lg["design_hint"] = ("observational/associational wording dominates: causal verbs in results/discussion/abstract need "
                         "checking" if obs > design.get("randomized_trial", 0) else "check design words in stats.design_words")
    for k in ("causal_language", "overclaim_words", "limitations_statements"):
        lg[k] = lg[k][:25]
    res["logic"] = lg

    # figures and tables
    mentions, captions = defaultdict(list), {}
    for p in body:
        t = norm_ws(p["text"])
        cm = re.match(r"^(Fig\.?|Figure|Table|Tab\.)\s*(S?\d+)", t, re.I)
        if cm or p.get("kind") in ("caption", "figure_caption", "table", "table_caption"):
            if cm:
                key = ("Table" if cm.group(1).lower().startswith("tab") else "Figure") + " " + cm.group(2)
                captions.setdefault(key, p["pid"])
            continue
        for m in re.finditer(r"\b(Fig\.?|Figs\.?|Figure|Figures|Table|Tables)\s*(S?\d+)", t):
            key = ("Table" if m.group(1).lower().startswith("tab") else "Figure") + " " + m.group(2)
            mentions[key].append(p["pid"])
    ft = {"mentioned": {k: v[:4] for k, v in sorted(mentions.items())}, "captions_found": captions,
          "mentioned_without_caption_text": sorted(k for k in mentions if k not in captions),
          "caption_never_mentioned": sorted(k for k in captions if k not in mentions),
          "note": "figures are images the model cannot see; judge them only from captions and text, and say so."}
    res["figtab"] = ft

    # terms: abbreviation definitions
    defs, first_use = defaultdict(set), {}
    order = 0
    for p in body:
        t = norm_ws(p["text"])
        for m in re.finditer(r"([A-Za-z][A-Za-z\- ]{3,60}?)\s*\(([A-Z][A-Za-z0-9\-]{1,9})s?\)", t):
            ab = m.group(2)
            if sum(ch.isupper() for ch in ab) < 2:
                continue
            words = m.group(1).split()[-len(ab) - 1:]
            defs[ab].add(" ".join(words).lower())
        for m in re.finditer(r"\b([A-Z][A-Z0-9\-]{1,9})\b", t):
            order += 1
            first_use.setdefault(m.group(1), (order, p["pid"]))
    multi = {k: sorted(v)[:3] for k, v in defs.items() if len(v) > 1}
    res["terms"] = {"abbreviations_defined": len(defs), "defined_more_than_once_differently": dict(list(multi.items())[:12])}

    # privacy
    pv = {}
    for k, rx in PRIVACY.items():
        hits = []
        for p in body:
            for i, s in sents_of(p):
                m = re.search(rx, s, re.I if k not in ("names_initials",) else 0)
                if m:
                    if k == "phone" and not re.search(r"\b(tel|phone|fax|mobile|contact)\b", s, re.I):
                        continue
                    hits.append({"loc": f"{p['pid']}#s{i}", "match": m.group(0)[:60], "text": clip(s, 140)})
        if hits:
            pv[k] = hits[:6]
    res["privacy"] = pv
    save_json(SCAN, res)

    # digest (kept short; long tool output may be cut)
    out = []
    st = res["structure"]
    out.append("STRUCTURE present: " + ", ".join(f"{k}@{v[0]}" for k, v in st["present"].items()))
    out.append("STRUCTURE absent (as a section): " + ", ".join(st["absent"]))
    out.append(f"paragraphs={st['n_paragraphs']} reference_entries={st['n_reference_entries']}")
    out.append("DECLARATIONS: " + "; ".join(f"{k}={'@' + v[0]['loc'] if v else 'NONE'}" for k, v in decl.items()))
    cr = res["compliance"]
    out.append("COMPLIANCE elements (statement@loc: element=matched text / - not seen; candidates only): " + "; ".join(
        f"{k}@{v['found_at'][0] if v['found_at'] else 'NONE'}"
        + ("[" + ",".join(f"{e}={'-' if x is None else 'y'}" for e, x in v['elements'].items()) + "]" if v['found_at'] else "")
        for k, v in cr.items()))
    out.append("DESIGN words: " + ", ".join(f"{k}:{v}" for k, v in design.items()))
    out.append("STATS vocab counts: " + ", ".join(f"{k}:{v['count']}" for k, v in stat.items()))
    out.append(f"p-values: {len(pvals)} (threshold-only 'p<0.05': {ineq_only}); anomalies: {p_issues[:3]}; "
               f"'significant' without p/CI in the sentence: {len(sig_no_p)} e.g. {[x['loc'] for x in sig_no_p[:5]]}")
    out.append(f"NUMBERS abstract values not found elsewhere: {[(x['value'], x['loc']) for x in ab_nums[:10]]}")
    if pct:
        out.append(f"NUMBERS k/n (x%) arithmetic mismatches: {pct[:5]}")
    if arith or durations:
        out.append(f"ARITH flags: {[(a['issue'], a['loc']) for a in arith[:8]]}; stated durations: {durations[:5]}")
    out.append("sample sizes: " + "; ".join(f"{k} x{len(v)}" for k, v in list(res['numbers']['sample_size_mentions'].items())[:10]))
    c = res["citations"]
    out.append(f"CITATIONS style={c['style']} entries={c['reference_entries']} cited_numbers={c['in_text_numeric_cited']} "
               f"cited_not_listed={c.get('cited_but_not_in_list', c.get('author_year_not_matched_in_list', []))[:10]} "
               f"never_cited={c.get('listed_but_never_cited', [])[:10]} no_doi={c['refs_without_doi']} "
               f"preprint/retraction refs={len(c['preprint_or_retraction_mentions'])}")
    out.append(f"claims phrased as established but without a citation: {[x['loc'] for x in c['claims_without_citation'][:8]]}")
    out.append(f"LOGIC aims/hypotheses at {[x['loc'] for x in lg['aims_hypotheses'][:6]]}; conclusion sentences "
               f"{[x['loc'] for x in lg['conclusion_sentences'][:5]]}; causal verbs {len(lg['causal_language'])}; "
               f"overclaim words {[(x['word'], x['loc']) for x in lg['overclaim_words'][:8]]}; limitation statements "
               f"{len(lg['limitations_statements'])}. {lg['design_hint']}")
    out.append(f"FIG/TAB mentioned={list(ft['mentioned'])[:14]} without caption text={ft['mentioned_without_caption_text'][:8]} "
               f"captions never mentioned={ft['caption_never_mentioned'][:6]}")
    if multi:
        out.append(f"TERMS abbreviations defined differently: {dict(list(multi.items())[:5])}")
    if pv:
        out.append("PRIVACY candidates: " + "; ".join(f"{k}: {[h['loc'] for h in v[:3]]}" for k, v in pv.items()))
    focus = prof.get("scan_focus")
    if focus:
        out.append(f"(profile focus modules: {focus}; details: show.py --scan <module>)")
    txt = "\n".join(out)
    print(txt[:6500])
    print("Candidates are pointers, not findings: open each with show.py --pid before reporting it.")


if __name__ == "__main__":
    main()
