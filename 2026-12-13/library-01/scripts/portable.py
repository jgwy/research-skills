"""Turn authorized source registers into a portable, independently readable archive."""
from __future__ import annotations
import argparse
from collections import defaultdict
import csv
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import quote
from custody import relationships,catalog
import zipfile


def inside(root,key):
    key=str(key)
    if not key or Path(key).is_absolute() or '..' in Path(key).parts:
        raise ValueError(f'Expected an archive-relative location, received {key!r}')
    p=root/key
    if p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
        raise ValueError(f'Choose a regular file in the designated tree for {key}')
    return p


def slug(text):
    return re.sub(r'[^\w.\-]+','-',str(text)).strip('.-')[:95] or 'unnamed'


def read_csv(path):
    with path.open(encoding='utf-8-sig',newline='') as stream:
        yield from csv.DictReader(stream,delimiter='\t' if path.suffix.lower()=='.tsv' else ',')


def extract(root,src):
    if isinstance(src,list):return [dict(row) for row in src]
    if isinstance(src,str):src={'file':src}
    path=inside(root,src['file'])
    suffix=path.suffix.lower()
    if suffix in ('.json','.jsonl'):
        text=path.read_text(encoding='utf-8-sig')
        values=[json.loads(v) for v in text.splitlines() if v.strip()] if suffix=='.jsonl' else json.loads(text)
        for k in src.get('key','').split('.'):
            if k:values=values[k]
    elif suffix in ('.db','.sqlite','.sqlite3'):
        table=src['table']
        if not re.fullmatch(r'[\w ]+',table):raise ValueError('Supply the name of a base SQLite table.')
        db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
        try:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                raise ValueError('Unknown source table')
            db.row_factory=sqlite3.Row
            values=[dict(r) for r in db.execute(f'SELECT * FROM "{table}"')]
        finally:db.close()
    else:values=list(read_csv(path))
    rows=[]
    for n,val in enumerate(values,1):
        if not isinstance(val,dict):raise ValueError('Every register entry must be an object.')
        if any(str(val.get(k))!=str(v) for k,v in src.get('where',{}).items()):continue
        row={**src.get('defaults',{})}
        if src.get('map'):
            for k,from_field in src['map'].items():
                if from_field not in val:raise ValueError(f'Missing {from_field!r} in {path.name} row {n}')
                row[k]=val[from_field]
        else:row.update(val)
        row.setdefault('origin',f"{src['file']} record {n}")
        if src.get('state_map'):
            state=row.get('state')
            if state not in src['state_map']:raise ValueError(f"Map source state {state!r} explicitly.")
            row['state']=src['state_map'][state]
        rows.append(row)
    return rows


def table(path,rows):
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,keys)
        w.writeheader()
        for row in rows:w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()})


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for part in iter(lambda:f.read(1<<20),b''):h.update(part)
    return h.hexdigest()


def aliases(edges):
    movement={}
    for x in edges:
        a,b=str(x['old_id']),str(x['new_id'])
        if a in movement and movement[a]!=b:raise ValueError(f'Ambiguous alias {a}')
        movement[a]=b
    def canonical(x):
        x=str(x);seen=set()
        while x in movement:
            if x in seen:raise ValueError('Cyclic accession history')
            seen.add(x);x=movement[x]
        return x
    reverse=defaultdict(list)
    for x in movement:reverse[canonical(x)].append(x)
    return canonical,reverse


def prepare(plan,root,dest):
    edges=extract(root,plan.get('aliases',[]))
    canonical,reverse=aliases(edges)
    sources=extract(root,plan['sources'])
    sources+=plan.get('additional',[])
    for item in sources:
        item['original_id']=str(item['id'])
        item['id']=canonical(item['id'])
        item['revision']=str(item.get('revision',''))
        item['path']=item.get('path') or ''
        if not item['id']:raise ValueError('Every record needs a source identifier.')
        item['former_ids']=' | '.join(reverse[item['id']])
        item['archive_route']=''
        state=item.get('state')
        if state not in ('current','historical','withdrawn','withheld','missing','mirror','review'):
            raise ValueError(f"Specify an explicit state for {item['id']}, got {state!r}")
        if item.get('allow_copy') is False:item['state']='withheld'
    index=defaultdict(list)
    for item in sources:index[item['id'],item['revision']].append(item)
    for key,rows in index.items():
        for override in plan.get('states',[]):
            if (canonical(override['id']),str(override.get('revision','')))==key:
                for row in rows:
                    if row['state']!='withheld' and override['state'] in ('historical','withdrawn','withheld','review'):
                        row['state']=override['state']
                        row['decision']=override.get('reason','')
        if any(r['state']=='withdrawn' for r in rows):
            for row in rows:
                if row['state'] not in ('withheld','missing'):row['state']='withdrawn'
    payloads={}
    copies={}
    current=defaultdict(list)
    for r in sources:
        state=r['state']
        if state in ('missing','withheld') or not r['path']:continue
        p=inside(root,r['path'])
        if not p.is_file():
            r['state']='missing';r['exception']='File absent at the registered path.'
            continue
        h=digest(p)
        if r.get('sha256') and r['sha256'].lower()!=h:
            r['state']='withheld';r['exception']='Supplied checksum differs. Obtain an approved copy.'
            continue
        r['sha256']=h
        if h in copies and plan.get('deduplicate',True):
            r['archive_route']=copies[h]
            r['relationship']='shared physical storage'
        else:
            name='/'.join(['files',slug(r['id']),slug(r['revision']) if r['revision'] else 'primary',p.name])
            if r.get('destination'):name=r['destination']
            if not name.startswith('files/'):raise ValueError('Custom destinations must be under files/.')
            location=inside(dest,name)
            if location.exists():
                location=location.with_name(location.stem+'-'+h[:12]+location.suffix)
                if location.exists():raise ValueError('A destination is repeated. Supply distinct destinations.')
            location.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(p,location)
            name=location.relative_to(dest).as_posix()
            r['archive_route']=name
            copies[h]=name
        payloads[r['archive_route']]=h
        if state=='current':current[r['id']].append(r)
    relationships(sources)
    for key,rows in index.items():
        allowed=[r for r in rows if r['archive_route'] and r['state']!='mirror']
        variants={r['sha256'] for r in allowed}
        if len(variants)>1:
            for r in allowed:r['state']='review';r['exception']='Different files use the same source ID and revision.'
        for r in rows:
            if r['state']=='mirror' and not r.get('copy_of'):
                if r.get('sha256') in variants:r['relationship']='mirror of the registered revision'
                else:r['state']='review';r['exception']='No equivalent primary item for this mirror.'
    selected={}
    for label,matches in current.items():
        available=[r for r in matches if r['state']=='current']
        if len({(r['revision'],r['sha256']) for r in available})>1:
            for r in available:r['state']='review';r['exception']='Multiple current revisions. Await a custodian decision.'
        elif available:selected[label]=available[0]
    notes=extract(root,plan.get('notes',[]))
    text_cache={}
    def count(record,query):
        if not record or not record.get('archive_route') or not query:return 0
        p=dest/record['archive_route']
        if p.suffix.lower() not in ('.txt','.csv','.tsv','.md','.jsonl') or p.stat().st_size>20_000_000:return 0
        if p not in text_cache:text_cache[p]=p.read_text(encoding='utf-8-sig').splitlines()
        return text_cache[p].count(query)
    for item in notes:
        source=canonical(item['source_id'])
        version=str(item.get('revision',''))
        original=next((r for r in index[source,version] if r['archive_route'] and r['state']!='mirror'),None)
        resolved=original
        q=item.get('quote','')
        decision='retained on original revision'
        latest=selected.get(source)
        if original is None:
            decision='review needed, original unavailable'
        elif original['state']=='withdrawn':
            decision='pinned to withdrawn historical evidence'
        elif original['state']=='review':
            decision='review needed, conflicting source records';resolved=None
        elif item.get('policy')=='follow_unique':
            if count(original,q)==1 and count(latest,q)==1:
                resolved=latest
                decision='linked to current revision by unique matching line'
            else:decision='review needed, changed, repeated or missing quotation'
        elif item.get('policy')!='pinned':
            decision='review needed, confirm the migration rule'
        item.update(canonical_source=source,recorded_revision=version,resolved_revision=resolved['revision'] if resolved else '',
                    archive_route=resolved['archive_route'] if resolved else '',decision=decision)
    lookups=[]
    for query in plan.get('lookup',[]):
        for (sid,rev),members in index.items():
            if query.get('ids') and sid not in query['ids']:continue
            record=next((r for r in members if r['state'] in query.get('states',['current','historical']) and r['archive_route']),None)
            if not record or record['state'] not in ('current','historical'):continue
            p=inside(dest,record['archive_route'])
            if p.suffix.lower() not in ('.csv','.tsv'):continue
            for i,r in enumerate(read_csv(p),2):
                if any(str(r.get(k))!=str(v) for k,v in query.get('where',{}).items()):continue
                if query['value'] not in r:continue
                lookups.append(dict(source_id=sid,revision=rev,state=record['state'],register=record.get('register',''),
                    condition=query.get('where',{}),quantity=query['value'],value=r[query['value']],unit=query.get('unit',''),
                    archive_route=record['archive_route'],source_row=i))
    return sources,edges,notes,lookups,payloads


def html_index(root,sections):
    esc=lambda t:html.escape(str(t))
    parts=['''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Research archive</title><style>body{color:#18343d;background:#f5f5ef;margin:30px auto;padding:0 4%;max-width:1420px;font:15px/1.52 Helvetica,Arial,sans-serif}
h1{font:normal 42px Georgia,serif;letter-spacing:-1px}h2{font-size:20px;margin-top:26px}input{font:inherit;width:100%;max-width:590px;border:1px solid #bdceca;border-radius:7px;padding:10px 15px}
a{color:#00695d;text-underline-offset:3px}.box{overflow:auto;max-height:485px;border:1px solid #c6d4cf;border-radius:8px}
table{background:white;width:100%;border-collapse:separate;border-spacing:0;font-size:14px}td,th{padding:9px 12px;text-align:left;vertical-align:top;max-width:490px;min-width:90px;border-bottom:1px solid #e0e6e4}
th{background:#e3edea;font-size:13px;position:sticky;top:0;white-space:nowrap}td{overflow-wrap:anywhere}#count{color:#546768;font-size:13px;margin:6px 0}</style>
<main><h1>Research archive</h1><p>Find an identifier, prior name, observation or comment. Follow an original file link to open the archived version.</p>
<input id="q" aria-label="Search the archive" placeholder="Source ID, version, finding or phrase"><p id="count" aria-live="polite"></p>''']
    for title,rows,preferred in sections:
        if not rows:continue
        cols=list(dict.fromkeys(k for item in rows for k in item))
        cols=[k for k in preferred if k in cols]+[k for k in cols if k not in preferred]
        parts.append('<section><h2>'+esc(title)+'</h2><div class="box"><table><thead><tr>'+''.join('<th>'+esc(k.replace('_',' ').title())+'</th>' for k in cols)+'</tr></thead><tbody>')
        for row in rows:
            parts.append('<tr>')
            for key in cols:
                val=row.get(key,'')
                label=esc(json.dumps(val,ensure_ascii=False) if isinstance(val,(dict,list)) else val)
                if key=='archive_route' and val:label='<a href="'+esc(quote(val))+'">Open original</a> · '+label
                parts.append('<td>'+label+'</td>')
            parts.append('</tr>')
        parts.append('</tbody></table></div></section>')
    parts.append(r'''</main><script>const q=document.getElementById('q'),rows=Array.from(document.querySelectorAll('tbody tr')),values=rows.map(r=>Array.from(r.cells).map(x=>x.textContent).join(' ').toLowerCase());function show(){const words=q.value.toLowerCase().trim().split(/\s+/);let count=0;rows.forEach((r,i)=>{r.hidden=!words.every(w=>values[i].includes(w));if(!r.hidden)count++});for(const s of document.querySelectorAll('section'))s.hidden=!s.querySelector('tbody tr:not([hidden])');document.getElementById('count').textContent=count+' matching records'}q.oninput=show;show()</script></html>''')
    (root/'handoff.html').write_text(''.join(parts),encoding='utf-8')


def build(plan,root,out):
    case=json.loads((root/'case.json').read_text(encoding='utf-8-sig'))
    out.mkdir(parents=True,exist_ok=True)
    archive=inside(out,plan.get('folder','archive'))
    zpath=inside(out,plan.get('zip','collection.zip'))
    if zpath.suffix.lower()!='.zip' or zpath.resolve().is_relative_to(archive.resolve()):
        raise ValueError('Place the ZIP next to the unpacked tree and use a .zip suffix.')
    if archive.exists() and any(archive.iterdir()):raise ValueError('Choose an unused folder for the new edition.')
    if zpath.exists():raise ValueError('Choose an unused ZIP filename for this edition.')
    with TemporaryDirectory(dir=out) as tmp:
        dest=Path(tmp)/'payload';dest.mkdir()
        sources,edges,notes,lookups,payloads=prepare(plan,root,dest)
        tables=[('manifest.csv',sources),('aliases.csv',edges),('annotations.csv',notes),('readings.csv',lookups)]
        for name,rows in tables:
            if rows:table(dest/name,rows)
        routes=catalog(sources,plan,dest,table)
        html_index(dest,[('Measurement lookup',lookups,['source_id','revision','state','condition','value','unit','archive_route']),
             ('Sources and versions',sources,['id','revision','state','archive_route','reason','former_ids','register']),
             ('Reader notes',notes,['note_id','canonical_source','decision','body','quote','recorded_revision','resolved_revision','archive_route']),
             ('Identifier changes',edges,['old_id','new_id','basis'])])
        limits=[{k:r.get(k,'') for k in ('id','revision','state','register','reason','exception')} for r in sources if r['state'] in ('missing','withdrawn','review','withheld')]
        limits.extend({'note':r.get('note_id'),'reason':r['decision']} for r in notes if 'review needed' in r['decision'])
        for entry in plan.get('support',[]):
            f=inside(root,entry)
            if any(r['path']==entry and r['state']=='withheld' for r in sources):raise ValueError('Withheld source in support list.')
            target=inside(dest,'registers/'+entry)
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(f,target)
        readme=['# Open the collection','','Extract the entire ZIP to one folder, then open handoff.html in a local browser. All document links are relative. The ZIP and unpacked folder contain the same records.','',
            'Use manifest.csv for source identities, revisions, custody and relative paths. Only current rows represent the approved edition. A mirror points to the same bytes. Keep original and resolved note positions separate.','']
        for name,rows in tables[1:]:
            if rows:readme.append(f'- {name} contains {len(rows)} records.')
        if plan.get('support'):readme+=['','Supporting files are in registers/.']
        readme+=['','Use catalog.csv for entry-specific roles, origins and the payload digest. Distinct current records can share a stored file while retaining independent ownership. The backup field is reserved for a verified, designated copy.']
        if 'lookups' in routes:readme+=['','Use bookmarks.csv to locate each named source directly by its receipt and member path.']
        if plan.get('handoff'):readme+=['',str(plan['handoff'])]
        if plan.get('access'):readme+=['',plan['access']]
        if plan.get('summary'):readme+=['',plan['summary']]
        (dest/'README.md').write_text('\n'.join(readme)+'\n',encoding='utf-8')
        export=dict(sources=sources,aliases=edges,annotations=notes,retrieval=lookups,limits=limits)
        (dest/'catalog.json').write_text(json.dumps(export,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        included=sorted(f for f in dest.rglob('*') if f.is_file())
        z=Path(tmp)/'delivery.zip'
        with zipfile.ZipFile(z,'w',compression=zipfile.ZIP_DEFLATED) as package:
            for f in included:package.write(f,f.relative_to(dest))
        archive.parent.mkdir(parents=True,exist_ok=True)
        zpath.parent.mkdir(parents=True,exist_ok=True)
        dest.replace(archive)
        z.replace(zpath)
    route=archive.relative_to(out).as_posix()
    zipname=zpath.relative_to(out).as_posix()
    result={**plan.get('fields',{}),'case_id':case['case_id'],'status':'partial' if limits else 'complete',
            'archive':route,'artifacts':[route,zipname], 'summary':plan.get('summary',''),
            'sources':sources,'retrieval':lookups,'annotations':notes,'limits':limits,
            'aliases':edges,'opening':route+'/handoff.html','operations':dict(copied=len(payloads),mode='non-destructive copy',members=len(included))}
    if plan.get('catalog_view') or plan.get('bookmarks'):
        result.update(routes,package=route,issues=limits)
    if not result['summary']:result['summary']=f'{len(sources)} records, {len(payloads)} physical objects, {len(notes)} annotations, {len(limits)} limits.'
    (out/'result.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(json.dumps({'status':result['status'],'archive':route,'zip':zipname,'files':len(included),'observations':len(lookups),'notes':len(notes),'limits':len(limits)}))


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('plan',type=Path)
    a.add_argument('--input',type=Path,default=Path('/input'))
    a.add_argument('--out',type=Path,default=Path('/app/output'))
    opt=a.parse_args()
    build(json.loads(opt.plan.read_text(encoding='utf-8-sig')),opt.input,opt.out)
