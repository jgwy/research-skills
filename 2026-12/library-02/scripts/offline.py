"""Apply case-defined taxonomy rules and preserve evidence and unresolved ties."""
import re
import unicodedata
from sources import run


def matches(term, text):
    term = unicodedata.normalize("NFKC", term).casefold().strip()
    if not term:
        raise ValueError("Empty taxonomy term")
    text = unicodedata.normalize("NFKC", text).casefold()
    left = r"(?<![a-z0-9_])" if re.match(r"[a-z0-9_]", term) else ""
    right = r"(?![a-z0-9_])" if re.search(r"[a-z0-9_]$", term) else ""
    return re.search(left + re.escape(term) + right, text) is not None

def analyze(model,docs,out):
    decisions=[]
    labels={r['label'] for r in model['rules']}
    if len(labels)!=len(model['rules']):raise ValueError("Each category requires one rule")
    for doc in docs:
        candidates=[]
        if doc['access']!='allowed':
            decisions.append({'id':doc['id'],'decision':'withheld'})
            continue
        for rule in model['rules']:
            hits={}
            exclusions=[]
            for loc,text in doc['units']:
                for term in rule.get('exclude',[]):
                    if matches(term, text):exclusions.append([term,loc])
                for term,weight in rule['terms'].items():
                    if weight<=0:raise ValueError("Rule weights must be positive")
                    if matches(term, text) and term not in hits:hits[term]=[weight,loc]
            candidates.append({'label':rule['label'],'score':sum(v[0] for v in hits.values()),'matches':hits,'matched_term_count':len(hits),'excluded_by':exclusions})
        viable=[x for x in candidates if x['score']>0 and not x['excluded_by']]
        best=max((x['score'] for x in viable),default=0)
        leaders=sorted(x['label'] for x in viable if x['score']==best)
        decisions.append({'id':doc['id'],'decision':leaders[0] if len(leaders)==1 else 'manual review','tied':leaders if len(leaders)>1 else [],'evidence':candidates})
    return {'rule_version':model['rule_version'],'decisions':decisions}
if __name__=="__main__":run(analyze)
