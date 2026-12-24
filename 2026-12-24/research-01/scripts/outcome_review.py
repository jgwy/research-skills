"""Connect outcome queries to source paragraphs, table rows, and claim-specific citations."""
import csv
import re
from collections import defaultdict



# Keep every candidate passage visible. Suffixes such as "abstract-only" and
# trailing local restrictions do not, by themselves, claim corpus-wide coverage.
BROAD = re.compile(
    r'\b(?:(?<![-‐‑])only(?=\s+\w)|sole|exclusively|consistently|unanimous(?:ly)?|none|never|'
    r'all (?:papers|sources|studies|reports|sites|trials)|no (?:paper|source|study|evidence|data|report))\b'
    r'|仅有|只有|唯一|均未|均显示|一致表明|所有研究|没有研究|从未|暂无证据', re.I)
REFERENCES = re.compile(r'^(?:references|bibliography|acknowledg\w*|参考文献|致谢)\b',re.I)


def ordered(text, fragments):
    start = 0
    for fragment in fragments:
        i = text.find(fragment,start)
        if i < 0:
            return False
        start = i + len(fragment)
    return bool(fragments)


def salient_rows(units, matcher):
    """Surface numerical tables and the following rows of a split header in source order."""
    for i,unit in enumerate(units):
        if unit.get('kind')=='heading' or REFERENCES.search(unit.get('section') or ''):
            continue
        text = unit['text']
        match = matcher.search(text)
        if not match:
            continue
        left = max(0,match.start()-70)
        snippet = text[left:left+210]
        kind = unit.get('kind') or 'passage'
        if kind in ('table','caption') or '|' in text:
            priority = 0
        elif re.search(r'\d',snippet):
            priority = 1
        else:
            priority = 2
        yield priority, i, unit, snippet
        if priority!=0:
            continue
        for j in range(i+1,min(i+4,len(units))):
            neighbor = units[j]
            if neighbor.get('kind')!='table' or neighbor.get('section')!=unit.get('section'):
                break
            if re.search(r'\d',neighbor['text']) and not matcher.search(neighbor['text']):
                yield 0, j, neighbor, neighbor['text'][:210]


def review(corpus, claims, evidence, runs, excluded, out, issues):
    questions = {str(r['id']):r for r in runs if isinstance(r,dict) and r.get('id') is not None}
    ids_by_query = defaultdict(set)
    for key, e in evidence.items():
        for name in re.split(r'[,;\s]+',str(e.get('answers') or '')):
            ids_by_query[name].add(key)
    signatures = {}
    records = []
    for claim in claims:
        cited = [evidence[k] for k in claim['evidence_verified']]
        cid = claim['id']
        query_id = str(claim.get('subquestion') or '')
        candidates = [query_id] if query_id in questions else [
            key for key, ids in ids_by_query.items()
            if key in questions and ids.intersection(claim['evidence_verified'])
        ]
        if not candidates and len(questions)==1:
            candidates = list(questions)
        explicit = claim.get('outcome_terms',[])
        if isinstance(explicit, str):
            explicit = [explicit]
        terms = [re.escape(t.strip()) for t in explicit if isinstance(t,str) and t.strip()]
        queries = [('outcome_terms','|'.join(terms))] if terms else [
            (qid,questions[qid].get('query')) for qid in candidates
        ]
        pending = set()
        cited_sources = {e['source'] for e in cited}
        seen = set()
        for qid,pattern in queries:
            if not pattern:
                continue
            try:
                rx = re.compile(pattern,re.I)
            except re.error:
                continue
            for sid in corpus.docs:
                key = (sid,pattern)
                if key not in signatures:
                    results = list(salient_rows(corpus.units[sid],rx))
                    signatures[key] = sorted(results,key=lambda h:h[:2])
                for priority,pos,unit,excerpt in signatures[key]:
                    loc = (sid,unit['id'])
                    if loc in seen:
                        continue
                    seen.add(loc)
                    linked = [e['id'] for e in cited if loc==(e['source'],e['pid'])]
                    disposition = 'directly cited' if linked else 'other passage in cited source' if sid in cited_sources else 'screened out' if sid in excluded else 'review'
                    if disposition=='review' and priority<=1:
                        pending.add(f"{sid}:{unit['id']}")
                    records.append((cid,qid,sid,unit['id'],unit.get('page') or '',unit.get('kind',''),
                                    disposition,','.join(linked),excerpt))
        if BROAD.search(str(claim.get('text',''))) and pending:
            locs = sorted(pending)
            claim['scope_review'] = {'status':'unresolved','candidate_anchors':locs[:10],
                                     'remaining':max(0,len(locs)-10)}
            issues.append({'where':cid,'check':'cross_source_scope','severity':'error',
                           'problem':'Broad coverage claim needs review of uncited numeric or tabular passages: '+
                                     ', '.join(locs[:6])+'. Inspect the rows, add a verified source, explain the scope, or narrow the claim.'})
    with (out/'outcome_review.csv').open('w',encoding='utf-8',newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['claim','query','source','anchor','page','kind','disposition','evidence_ids','excerpt'])
        writer.writerows(records)
    return {'artifact':'outcome_review.csv','rows':len(records),
            'unresolved_claims':[c['id'] for c in claims if c.get('scope_review',{}).get('status')=='unresolved']}
