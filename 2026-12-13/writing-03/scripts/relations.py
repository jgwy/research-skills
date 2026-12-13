"""Find directly observable changes to comparisons, units and numerical citation scope."""
from collections import Counter
import re
import unicodedata


LIMITS = {
    "<=": r"at most|no more than|not more than|not greater than|less than or equal to|不超过|不大于|至多|≤|<=",
    ">=": r"at least|no less than|not less than|greater than or equal to|不少于|不低于|至少|≥|>=",
    "<": r"strictly below|less than|below|under|小于|低于|<",
    ">": r"more than|greater than|above|超过|大于|高于|>",
    "=": r"equals?|等于|=",
}
LIMIT = re.compile("|".join(f"(?P<op{i}>{v})" for i,v in enumerate(LIMITS.values())),re.I)
UNIT = re.compile(
    r"\s*(?P<unit>(?:[fpnumkMGµμ]?(?:Pa|Hz|mol|m|g|s|L|J|V|A|W|N)|rpm|dB|h|min|K|°C|%|‰)"
    r"(?:[²³]|\^-?[123]|[23])?(?:[/·](?:[numkMGµμ]?(?:mol|m|g|s|L)|h|min)(?:[²³]|\^-?[123]|[23])?)?)(?![A-Za-z])"
)
NUMBER = re.compile(r"(?<![\dA-Za-z.])[-+−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?")
SPLIT = re.compile(r"[;；。!?！？]|\.(?=\s|$)")


def normalized(text):
    return unicodedata.normalize("NFKC",text).replace("−","-").replace("µ","μ")


def measurements(text,citation_re):
    body = citation_re.sub(" ", normalized(text))
    facts=[]
    for number in NUMBER.finditer(body):
        before=body[:number.start()].rstrip()
        # Word boundaries avoid reading the tail of a longer word as a threshold.
        op=""
        for limit in LIMIT.finditer(before[-40:]):
            if limit.end()==len(before[-40:]):
                prefix=before[-40:][:limit.start()]
                if limit[0][0].isascii() and limit[0][0].isalpha() and prefix and prefix[-1].isascii() and prefix[-1].isalpha():
                    continue
                op=list(LIMITS)[int(limit.lastgroup[2:])]
        unit=UNIT.match(body,number.end())
        facts.append((op,number[0],unit["unit"] if unit else ""))
    return facts


def cited_records(text,citation_re):
    # Mask punctuation inside author-year citations before segmenting.
    clean=normalized(text)
    chars=list(clean)
    for citation in citation_re.finditer(clean):
        for i in range(citation.start(),citation.end()):
            if chars[i] in ".;":chars[i]=" "
    records={}
    duplicate=set()
    start=0
    for end in [m.end() for m in SPLIT.finditer("".join(chars))]+[len(clean)]:
        clause=clean[start:end]
        start=end
        citations=citation_re.findall(clause)
        facts=measurements(clause,citation_re)
        if len(citations)!=1 or not facts:
            continue
        key=citations[0]
        if key in records:
            duplicate.add(key)
        else:
            records[key]=facts
    return {key:record for key,record in records.items() if key not in duplicate}


def relation_differences(source,replacement,citation_re):
    """Compare citation-bound bundles independently of the order of entire cited claims."""
    source_facts=measurements(source,citation_re)
    revised_facts=measurements(replacement,citation_re)
    changes=[]
    counts=Counter(x[1] for x in source_facts)
    current=Counter(x[1] for x in revised_facts)
    for before in source_facts:
        value=before[1]
        if counts[value]!=1 or current[value]!=1:
            continue
        after=next(x for x in revised_facts if x[1]==value)
        if before[0] and after[0] and before[0]!=after[0]:
            changes.append({"kind":"comparison","original":" ".join(before).strip(),"revised":" ".join(after).strip()})
        if before[2] and after[2] and before[2]!=after[2]:
            changes.append({"kind":"unit","original":" ".join(before).strip(),"revised":" ".join(after).strip()})
    original=cited_records(source,citation_re)
    revised=cited_records(replacement,citation_re)
    for cite,old in original.items():
        if cite not in revised:continue
        new=revised[cite]
        # A sentence split can move a number into a neighboring sentence. Surface that scope for review.
        if Counter(q[1] for q in old)!=Counter(q[1] for q in new):
            changes.append({"kind":"cited observations","citation":cite,
                            "original":[" ".join(x).strip() for x in old],
                            "revised":[" ".join(x).strip() for x in new]})
    return changes
