"""Verify bibliographic chains for each sub-question, including counterevidence and revision status."""
from sources import run
from timeline import select,support
def analyze(model,docs,out):
    active,history=select(docs,model['cutoff'])
    superseded={r["id"] for r in history if r["status"]=="superseded"}
    by_id={d["id"]:d for d in docs}
    selected_work={d["work"]:d for d in active.values()}
    claims=[]
    for claim in model['claims']:
        edges=[]
        for citation in claim['citations']:
            if citation['role'] not in ('supports','disputes','context'):raise ValueError("Unknown evidence role")
            check=support(citation,active)
            if citation['id'] not in active:
                edge={'id':citation['id'],'role':citation['role'],'check':check}
                old=by_id.get(citation['id'])
                quote=citation['quote']
                if old and old['id'] in superseded and quote.strip() and quote in dict(old['units']).get(citation['locator'],''):
                    replacement=selected_work.get(old['work'])
                    if replacement and replacement['id']!=old['id']:
                        candidates=[loc for loc,text in replacement['units'] if quote in text]
                        edge['revision_review']={'source':replacement['id'],'old_locator':citation['locator'],
                                                 'quote':quote,'matching_locators':candidates,
                                                 'action':'inspect context and reassess evidence role'}
                edges.append(edge)
            else:
                edges.append(dict(citation,check=check))
        roles={e['role'] for e in edges if e['check']=='located'}
        status='mixed' if {'supports','disputes'}<=roles else 'located support' if 'supports' in roles else 'located counterevidence' if 'disputes' in roles else 'unresolved'
        claims.append({'id':claim['id'],'question':claim['question'],'claim':claim['claim'],'status':status,'supporting_independent_works':sorted({active[e['id']]['work'] for e in edges if e['role']=='supports' and e['check']=='located'}),'citations':edges})
    return {'as_of':model['cutoff'],'claims':claims,'version_log':history}
if __name__=='__main__':run(analyze)
