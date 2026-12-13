"""Find disconnected supplements, ambiguous parents and broken catalogue links."""
import collections
import json
from pathlib import Path
import re
import sys


def value(row,names):
    return next((str(row[k]).strip() for k in names if isinstance(row.get(k),(str,int)) and str(row[k]).strip()),'')


def inspect(catalog):
    entries=catalog.get('records',catalog.get('items',catalog.get('documents',[])))
    rels=catalog.get('relations',catalog.get('relationships',catalog.get('edges',[])))
    if isinstance(entries,dict):entries=[dict({'id':k},**r) for k,r in entries.items() if isinstance(r,dict)]
    if not isinstance(entries,list) or not entries:raise ValueError('Supply a populated records, items or documents list.')
    records=collections.defaultdict(list)
    issues=[]
    for row in entries:
        if not isinstance(row,dict):continue
        key=value(row,('accession','receipt','file_id','doc_id','record_id','id'))
        if key:records[key].append(row)
        else:issues.append(dict(issue='missing identifier',title=row.get('title')))
    for key,rows in records.items():
        if len(rows)!=1:issues.append(dict(issue='repeated identifier',record=key))
    parents=collections.defaultdict(set)
    if not isinstance(rels,list):raise ValueError('Provide a directed relationship list.')
    for i,edge in enumerate(rels):
        if not isinstance(edge,dict):continue
        a=value(edge,('from','source','subject','child'))
        b=value(edge,('to','target','object','parent'))
        term=re.sub(r'[^a-z0-9]+',' ',value(edge,('relation','type','predicate','kind')).casefold()).strip()
        if not a or not b:
            if 'unresolved' not in term and 'unknown' not in term:issues.append(dict(issue='incomplete link',edge=i+1))
            continue
        if a not in records or b not in records or a==b:
            issues.append(dict(issue='unresolved or self link',edge=i+1,source=a,target=b));continue
        if re.search(r'\b(has|includes|contains) (a )?(supplement|appendix|attachment|companion)',term):
            parents[b].add(a)
        elif re.search(r'\b(supplement|supplemental|supplementary|supplements|companion|appendix|attachment|part of|attached to|supports article)\b',term):
            parents[a].add(b)
        elif term in ('parent of','parent'):parents[b].add(a)
    reports=[]
    for key,rows in records.items():
        if len(rows)!=1:continue
        r=rows[0]
        kind=value(r,('kind','type','resource_type','doc_type','document_type','category'))
        if not re.search(r'supplement|appendix|companion data|attachment|补充|附件|附录',kind,re.I):continue
        explicit=value(r,('parent_id','article_id','parent_accession','supplement_to','companion_of'))
        if explicit:parents[key].add(explicit)
        found=sorted(p for p in parents[key] if len(records.get(p,[]))==1 and p!=key)
        if len(found)==1:state='linked'
        else:
            state='several possible parents' if found else 'no resolvable parent'
            issues.append(dict(record=key,issue=state))
        reports.append(dict(record=key,parents=found,state=state))
    return dict(records=len(records),relations=len(rels),supplements=reports,review=issues)


if __name__=='__main__':
    print(json.dumps(inspect(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))),ensure_ascii=False,indent=2))
