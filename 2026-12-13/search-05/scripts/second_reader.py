"""Produce a portable review copy without modifying the submitted scientific record."""
import json
from pathlib import Path
import re
from evidence_lines import excerpt


def first(row,*keys):
    return next((str(row[k]) for k in keys if isinstance(row.get(k),(str,int,float)) and str(row[k]).strip()),'')


def reasoning(row, judgment):
    """Retain complementary explanations while showing a duplicate reason once."""
    seen = {" ".join(judgment.casefold().split())}
    parts = []
    for key in ('rationale', 'reason', 'basis', 'explanation', 'justification', 'reasoning', 'interpretation'):
        text = first(row, key)
        norm = " ".join(text.casefold().split())
        if norm and norm not in seen:
            seen.add(norm)
            parts.append(text)
    return "\n\n".join(parts)


def reader_anchors(anchors):
    """Show a record named in the index and quoted in detail once per decision."""
    def ident(a):
        return (a.get('file',''),a.get('resolved') or a.get('locator',''),a.get('finding',''))
    quoted = {ident(a) for a in anchors if a.get('quote')}
    seen = set()
    result = []
    for a in anchors:
        item = ident(a)
        signature = (item,a.get('quote',''),a.get('attention',''))
        if signature in seen or (not a.get('quote') and item in quoted):
            continue
        result.append(a)
        seen.add(signature)
    return result


def originals(directory, case):
    from source_scan import inside
    index={}
    def visit(node,study=''):
        if isinstance(node,dict):
            study=first(node,'study','study_id') or study
            key=first(node,'id','claim_id','statement_id','opinion_id','review_id')
            statement=first(node,'statement','assertion','claim','comment','text')
            if key and statement:index[(study,key)]=statement
            for value in node.values():visit(value,study)
        elif isinstance(node,list):
            for item in node:visit(item,study)
    for k in ('reader_statements','reviewer_claims','comments','opinions'):
        obj=case.get(k)
        if isinstance(obj,str):
            doc=inside(directory,obj)
            if doc and doc.is_file() and doc.suffix.lower()=='.json':
                obj=json.loads(doc.read_text(encoding='utf-8-sig'))
        visit(obj)
    for filename in case.get('materials',[]):
        if not isinstance(filename,str) or not filename.endswith('.json'):continue
        file=inside(directory,filename)
        if file is None or not file.is_file() or file.stat().st_size>1_000_000:continue
        try:top=json.loads(file.read_text(encoding='utf-8-sig'))
        except (ValueError,OSError):continue
        if isinstance(top,dict):top=[v for v in top.values() if isinstance(v,dict)]
        if not isinstance(top,list):continue
        for record in top:
            if not isinstance(record,dict):continue
            ref=first(record,'id','statement_id','claim_id')
            if not ref:continue
            for part,body in record.items():
                if isinstance(body,str) and len(body.split())>=3:index.setdefault(('',ref,part),body)
    return index


def make_report(directory,result,case,checks,out,cards=None):
    from source_scan import quote_rows
    cache={}
    if cards is None:cards={}
    assessment={c['target']:c for c in checks}
    originals_by_id=originals(directory,case)
    groups={}
    def walk(node,path='$',study='',owner=None,parent_key='',side=''):
        if isinstance(node,list):
            for i,x in enumerate(node):walk(x,f'{path}[{i}]',study,owner,parent_key,str(i))
            return
        if not isinstance(node,dict):return
        study=first(node,'study','study_id','source_id','paper','article_id','doc_id') or study
        key=first(node,'id','claim_id','statement_id','review_id','item_id','opinion_id')
        domain=first(node,'dimension','domain','criterion','aspect','item')
        judgment=first(node,'judgement','judgment','verdict','decision','determination','rating','risk','grade','overall','disposition')
        rationale=reasoning(node,judgment)
        refs=[k for k in ('evidence','citations','anchors','locations','supports') if k in node]
        title=first(node,'claim','statement','assertion','question') or originals_by_id.get((study,key),'') or originals_by_id.get(('',key),'')
        if not title and parent_key and (judgment or refs):
            title=originals_by_id.get(('',parent_key,side),'')
            if title and not key:key=parent_key+' / '+side
        if judgment and not domain and side and not side.isdigit() and side not in ('a','b'):domain=side
        if 'quote' in node and domain and owner is None:
            key=key or domain
        if judgment or (refs and (key or domain or rationale)):
            owner=path
            groups[path]=dict(key=key or path,study=study,dimension=domain or ('Reader statement' if title else 'Appraisal'),
                              title=title,judgment=judgment,rationale=rationale,anchors=[],path=path)
        if cards.get(path):
            if owner is None:
                owner=path
                groups[owner]=dict(key=key or path,study=study,dimension=domain or 'Quotation',title=title,judgment=judgment,rationale=rationale,anchors=[],path=path)
            groups[owner]['anchors'].extend(cards[path])
        elif ('locator' in node and ('file' in node or 'source_file' in node)) or isinstance(node.get('quote'),str):
            if owner is None:
                owner=path
                groups[owner]=dict(key=key or path,study=study,dimension='Source',title='',judgment='',rationale='',anchors=[],path=path)
            name,loc=first(node,'file','source_file'),first(node,'locator')
            quote=first(node,'quote','verbatim','excerpt','quotation')
            check=assessment.get(path,{})
            finding=check.get('finding','check the requested field names')
            surrounding=excerpt(directory,name,loc,quote,cache) if quote else dict(left='',hit='',right='',attention='missing quotation')
            groups[owner]['anchors'].append(dict(file=name,locator=loc,quote=quote,finding=finding,**surrounding))
        for key_,x in node.items():
            if isinstance(x,(list,dict)):
                if key_=='anchors' and isinstance(x,list) and any(isinstance(a,dict) and a.get('dimension') in node and isinstance(node[a['dimension']],(str,dict)) for a in x):
                    for i,a in enumerate(x):
                        target=f'{path}.{key_}[{i}]'
                        d=a.get('dimension') if isinstance(a,dict) else ''
                        if d and d in node and isinstance(node[d],(str,dict)):
                            t=path+'.'+d
                            sub=node[d]
                            j=sub if isinstance(sub,str) else first(sub,'judgment','judgement','decision','overall','verdict')
                            reason='' if isinstance(sub,str) else reasoning(sub,j)
                            group=groups.setdefault(t,dict(key=t,study=study,dimension=d,title='',judgment=j,rationale=reason,anchors=[],path=t))
                            group['anchors'].extend(cards.get(target,[]))
                        else:walk(a,target,study,owner,key or parent_key,str(i))
                    continue
                walk(x,f'{path}.{key_}',study,owner,key or parent_key,key_)
    walk(result)
    for g in groups.values():
        g['anchors']=reader_anchors(g['anchors'])
        g['attention']=any(q['attention'] or q['finding']!='verified' for q in g['anchors'])
        g['reviewable']=bool(g['anchors'])
    payload={'case_id':result.get('case_id',case.get('case_id','')),'rows':list(groups.values())}
    if not payload['rows']:raise ValueError('No recognisable claim rows. Use the case schema and the original document.')
    template=Path(__file__).with_name('second_reader.html').read_text(encoding='utf-8')
    text=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(template.replace('__EVIDENCE_ROWS__',text),encoding='utf-8')
    return {'file':out.name,'decisions':len(groups),'with_direct_citations':sum(g['reviewable'] for g in groups.values()),
            'attention':sum(g['attention'] for g in groups.values()),'human_reviews':0}
