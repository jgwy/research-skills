"""Select the last dated revision of each explicitly identified work at a declared cutoff."""
from datetime import date

def select(docs,cutoff):
    date.fromisoformat(cutoff)
    families={}
    trace=[]
    for d in docs:
        rec={'id':d['id'],'work':d['work'],'date':d.get('date'),'status':'eligible'}
        trace.append(rec)
        if d['access']!='allowed':
            rec['status']='withheld'
        elif not d.get('date'):
            rec['status']='undated'
        elif date.fromisoformat(d['date'])>date.fromisoformat(cutoff):
            rec['status']='after cutoff'
        else:
            families.setdefault(d['work'],[]).append((d,rec))
    active={}
    for work,group in families.items():
        latest=max(d['date'] for d,rec in group)
        winners=[d for d,rec in group if d['date']==latest]
        for d,rec in group:
            if d['date']!=latest:rec['status']='superseded'
            elif len(winners)>1:rec['status']='ambiguous simultaneous revisions'
            elif d.get('withdrawn'):rec['status']='withdrawn'
            else:
                rec['status']='selected'
                active[d['id']]=d
    return active,trace

def support(edge,active):
    doc=active.get(edge['id'])
    if doc is None:return 'source unavailable as of cutoff'
    text=dict(doc['units']).get(edge['locator'],'')
    return 'located' if edge['quote'].strip() and edge['quote'] in text else 'quote or locator mismatch'
