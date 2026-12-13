"""Separate authorized use, version ancestry, backup status and physical storage identity."""
from collections import defaultdict
from pathlib import Path
import json


def relationships(records):
    issued=defaultdict(list)
    for row in records:
        issued[row['original_id']].append(row)
    for row in records:
        # A storage match never creates a directed bibliographic or custodial relationship.
        if row.get('state') in ('missing','withheld'):
            row['sha256']=''
            row['archive_route']=''
        if row.get('copy_of') and row['state']!='mirror':
            row['proposed_copy_link']=row.pop('copy_of')
            row['copy_of']=''
            row['link_decision']='Retained the independent record. A shared object is not a backup designation.'
        if row['state']=='mirror' and row.get('copy_of'):
            original=issued.get(str(row['copy_of']),[])
            candidates=[src for src in original if src is not row and src.get('archive_route')
                        and src['state'] not in ('mirror','review','missing','withheld')
                        and src['sha256']==row.get('sha256')]
            if row.get('target_revision'):
                candidates=[src for src in candidates if src['revision']==str(row['target_revision'])]
            if len(candidates)==1:
                row['relationship']='verified backup of named source'
                row['previous']=''
            else:
                row.update(state='review',exception='Backup requires one named original with identical bytes.')
                row['proposed_copy_link']=row.pop('copy_of')
                row['copy_of']=''
    return issued


def catalog(records,plan,dest,writer):
    rows=[]
    for r in records:
        state=r['state']
        default={'mirror':'duplicate','withheld':'restricted','review':'review'}.get(state,state)
        role=default
        if state=='review' and r.get('role') in ('provisional','proposed') and not r.get('exception'):
            role=r['role']
        rows.append(dict(receipt=r['original_id'],revision=r['revision'],identity=r['id'],
            collection=r.get('collection',r.get('owner','')),origin=r['path'],
            role=role,member=r['archive_route'],sha256=r.get('sha256',''),
            previous=r.get('previous','') if state!='mirror' else '',
            copy_of=r.get('copy_of','') if state=='mirror' else '',
            reason=' '.join(str(v) for v in [r.get('reason'),r.get('exception'),r.get('recovery')] if v),
            authority=r.get('authority') or r.get('register') or r.get('origin') or ''))
    writer(dest/'catalog.csv',rows)
    queries=[]
    for key,request in plan.get('bookmarks',{}).items():
        if isinstance(request,str):request={'receipt':request}
        hits=[r for r in rows if r['receipt']==request['receipt'] and
              ('revision' not in request or r['revision']==str(request['revision']))]
        if len(hits)!=1 or not hits[0]['member']:
            raise ValueError(f'Bookmark {key} requires one unambiguous available receipt and revision.')
        row=hits[0]
        queries.append(dict(key=key,receipt=row['receipt'],revision=row['revision'],role=row['role'],member=row['member']))
    paths={'catalog':'catalog.csv','handoff':'README.md'}
    if queries:
        writer(dest/'bookmarks.csv',queries)
        paths['lookups']='bookmarks.csv'
    return paths
