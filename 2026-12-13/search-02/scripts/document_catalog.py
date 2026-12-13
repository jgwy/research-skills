"""Prepare citable-document membership, provider receipts and a case-shaped working result."""
import argparse
import csv
import json
import os
import re
from pathlib import Path
from collections import defaultdict,Counter
import sklib as L

def pick(row,*keys):
    for k in keys:
        if row.get(k) not in (None,"",[],{}): return k,row[k]
    return "",None

def text(v):
    if isinstance(v,list):return "; ".join(text(x) for x in v if x)
    if isinstance(v,dict):return str(v.get("display_name") or v.get("name") or ", ".join(str(v[k]) for k in ("family","given") if v.get(k)))
    return str(v or "")

def rows_from(body,path="$"):
    if isinstance(body,list):
        yield from ((x,f"{path}[{i}]") for i,x in enumerate(body) if isinstance(x,dict)); return
    if not isinstance(body,dict):return
    for k in ("response","body","message","resultList","results","items","records","documents","entries","data"):
        v=body.get(k)
        if isinstance(v,(dict,list)):
            output=list(rows_from(v,path+"."+k))
            if output:yield from output;return
    if any(k in body for k in ("title","article_title","label","display_name","DOI","doi","publication_id","dc.title")):yield body,path

def read_fields(raw,filename,pointer,source,query):
    if "DOI" in raw or "container-title" in raw or "published-print" in raw:
        rec=L.parse_crossref_item(raw,filename,pointer,str(query or ""))
    elif "authorString" in raw or "journalInfo" in raw:
        rec=L.parse_epmc_item(raw,filename,pointer,str(query or ""))
    elif "authorships" in raw or str(raw.get("id","")).startswith("https://openalex.org/"):
        rec=L.parse_openalex_item(raw,filename,pointer,str(query or ""))
    else:
        normalized=dict(raw)
        for out,keys in {"title":("display_name","label","article_title","dc.title"),"doi":("publication_id","dc.identifier"),
                         "type":("work_type","version","publication_type","dc.type")}.items():
            if not normalized.get(out):
                _,v=pick(raw,*keys)
                if v and (out!="doi" or L.norm_doi(str(v))):normalized[out]=v
        rec=L.parse_generic_item(normalized,filename,pointer,db=source,query=str(query or ""))
    rec['provider']=source
    rid_key,rid=pick(raw,'record_id','native_id','accession','accession_number','local_id','id','key')
    rec['raw_id']=str(rid or rec['locator'])
    if rec['raw_id'].startswith('https://openalex.org/'):rec['raw_id']=rec['raw_id'].rsplit('/',1)[-1]
    fields={}
    for name,aliases in {'title':('title','display_name','label','article_title','dc.title'),'authors':('author','authors','authorships','first_author','authorString','dc.creator'),
        'year':('issued','year','publication_year','pubYear'),'date':('published','issued','publication_date','date','deposited','posted'),
        'venue':('container-title','venue','journalTitle','journal','primary_location','dc.publisher'),
        'doi':('DOI','doi','publication_id','ids','dc.identifier'),'abstract':('abstract','abstractText','abstract_inverted_index','description'),
        'type':('type','work_type','version','doc_type','dc.type')}.items():
        k,v=pick(raw,*aliases)
        if k and rec.get(name):fields[name]=rec['locator']+'.'+k
    rec['physical_fields']=fields
    dates={}
    for k,v in raw.items():
        stem=k.replace('-','_').casefold()
        if stem in ('published_online','online_date','published_print','print_date','issued','first_seen','indexed','indexed_date','created_date','deposited','publication_date','updated_date','posted'):
            value=L._date_parts(v) if isinstance(v,dict) else str(v)
            if value:dates[k]=value
    rec['raw_dates']=dates
    added=list(rec.get('relations') or [])
    for k,v in raw.items():
        if re.fullmatch(r"(is[_-])?(preprint|version|correction|supplement|component)[_-]of|has[_-](preprint|version|correction|supplement)|published[_-]as",k,re.I):
            for target in v if isinstance(v,list) else [v]:
                dest=(target.get('id') or target.get('doi')) if isinstance(target,dict) else target
                if dest:added.append({'type':k.replace('_','-'),'id':str(dest),'id_type':'doi' if L.norm_doi(str(dest)) else 'source_id'})
    rec['relations']=added
    return rec

def summary_meta(content):
    if not isinstance(content,dict):return {}
    out={}
    def visit(obj, prefix,depth):
        if depth>3:return
        for k,v in obj.items():
            s=k.replace('-','_').casefold()
            if isinstance(v,dict) and s in ('request','response','body','meta','message','resultlist','paging','pagination'):
                visit(v,prefix+k+'.',depth+1)
            elif s in ('source','query','queried_at','retrieved_at','url','total','total_results','hitcount','count','next_cursor','request_cursor','cursor','page','status','http_status','retry_after_seconds','complete','exhausted','error') and isinstance(v,(str,int,float,bool)):
                out[k]=v
    visit(content,'',0)
    return out

def make(inp,out):
    case=L.load_json(str(inp/'case.json'),{}) or {}
    records=[]; audits=[]; unparsed=[]; raw_files={}
    for p in sorted(inp.rglob('*')):
        if not p.is_file() or p.name in ('case.json','task.md'):continue
        name=p.relative_to(inp).as_posix()
        if p.suffix.lower() in ('.csv','.tsv'):
            try:
                with p.open(encoding='utf-8-sig',newline='') as f:
                    tab=list(csv.DictReader(f,delimiter='\t' if p.suffix.lower()=='.tsv' else ','))
                if tab and any(k.casefold() in ('title','label','display_name','doi','publication_id','article_title') for k in tab[0]):
                    for index,row in enumerate(tab,2):
                        records.append(read_fields(row,name,'row[%d]'%index,p.stem,''))
                    audits.append(dict(file=name,source=p.stem,query=None,returned=len(tab),reported_total=None,status='saved table',metadata={},retry=None))
                else:unparsed.append(name)
            except (OSError,UnicodeError,csv.Error):unparsed.append(name)
            continue
        if p.suffix.lower()!='.json':unparsed.append(name);continue
        obj=L.load_json(str(p),None)
        if obj is None:unparsed.append(name);continue
        raw_files[name]=obj
        meta=summary_meta(obj)
        src=str(meta.get('source') or p.stem)
        extracted=list(rows_from(obj))
        for raw,loc in extracted:
            records.append(read_fields(raw,name,loc,src,meta.get('query')))
        total=next((meta[k] for k in ('total_results','total-results','total','hitCount','count') if k in meta),None)
        fail=any(str(meta.get(k,'')).isdigit() and int(meta[k])>=400 for k in ('status','http_status')) or bool(meta.get('error'))
        if fail:state='request failed'
        elif isinstance(total,int) and total>len(extracted) or meta.get('next_cursor'):state='partial response'
        elif extracted or total==0:state='saved response'
        else:state='auxiliary material'
        if not extracted and state=='auxiliary material':unparsed.append(name)
        audits.append(dict(file=name,source=src,query=meta.get('query') or meta.get('url'),returned=None if fail else len(extracted),reported_total=total,
                           status=state,metadata=meta,retry=("Retry the recorded request cursor after the source-specified wait; record a terminal response or unresolved truncation." if fail else None)))
    # Never treat component/preprint family relationships as membership in this citable bibliography.
    works,_,_=L.cluster(records,merge_versions=False)
    by_loc={r['locator']:r for r in records}
    documents=[]; pending=[]; membership=[]; relations=[]; lookup={}; unresolved_ids={}
    for n,w in enumerate(works,1):
        rows=[by_loc[x] for x in w['records']]
        rows.sort(key=lambda r:('crossref'!=r['db'],-len(r.get('authors') or []),r['locator']))
        did='D%03d'%n
        fld={}
        for k in ('title','authors','year','doi','venue','type','abstract'):
            for r in rows:
                if r.get(k) and r['physical_fields'].get(k):
                    fld[k]={'value':r[k],'raw_id':r['raw_id'],'locator':r['physical_fields'][k]};break
        ids=[r['raw_id'] for r in rows]
        strong=any(w.get(k) for k in ('doi','pmid','pmcid','arxiv','openalex','s2'))
        decided=bool(strong or w.get('title') and w.get('authors') and (w.get('year') or w.get('venue')))
        item={'document_id':did,'raw_record_ids':ids,'title':w.get('title'),'fields':fld,'doi':w.get('doi') or None,
              'dated_events':[{'kind':k,'date':v,'raw_id':r['raw_id'],'locator':r['locator']+'.'+k} for r in rows for k,v in r['raw_dates'].items()],
              'conflicting_fields':w['conflicts'],'identifier_review':w.get('identifier_review',[])}
        if decided:documents.append(item)
        else:
            item['decision']='unresolved';item['reason']='No discriminating identifier or adequate combination of authors and publication metadata; retain for editorial review.'
            pending.append(item)
        for r in rows:
            membership.append({'raw_record_id':r['raw_id'],'source':r['provider'],'locator':r['locator'],'document_id':did,'state':'citable' if decided else 'unresolved'})
            if r.get('doi'):lookup[r['doi']]=did
            unresolved_ids.setdefault(r['raw_id'],set()).add(did)
            for rel in r['relations']:
                dest=rel.get('id','')
                relations.append({'from':r.get('doi') or r['raw_id'],'type':rel.get('type',''),'to':dest,'declaring_document':did,
                                  'raw_record_id':r['raw_id'],'locator':r['locator']})
    for rel in relations:
        did=lookup.get(L.norm_doi(str(rel['to'])))
        if not did:
            candidates=unresolved_ids.get(str(rel['to']),set())
            if len(candidates)==1:did=next(iter(candidates))
        rel['target_document']=did;rel['target_observed']=bool(did)
    for it in pending:
        it['title_candidates']=[v['document_id'] for v in documents if L.title_key(v.get('title'))==L.title_key(it.get('title'))]
    return {'case_id':case.get('case_id') or case.get('id'),'results':{'canonical_documents':documents,'record_to_document_map':membership,'unresolved_records':pending},
            'evidence':{'source_queries':audits,'typed_relationships':relations,'other_material_to_read':unparsed},
            'status':{'code':'partial' if pending or unparsed or any(a['status'] in ('request failed','partial response') for a in audits) else 'complete',
                      'scope':'Retained catalog rows only. A source-reported link does not imply retrieval of its target.'}}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--input',type=Path,default=Path(os.getenv('SK_INPUT','/input')));parser.add_argument('--output',type=Path,default=Path(os.getenv('SK_OUT','/app/output')))
    a=parser.parse_args();a.output.mkdir(exist_ok=True,parents=True);obj=make(a.input,a.output)
    dest=a.output/'result.json';L.dump_json(str(dest),obj)
    members=obj['results']['record_to_document_map']
    with (a.output/'record_map.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['raw_record_id','source','locator','document_id','state']);w.writeheader();w.writerows(members)
    print('%d separately citable documents; %d unresolved rows; %d raw rows. Read case-specific fields before final delivery.'%(len(obj['results']['canonical_documents']),len(obj['results']['unresolved_records']),len(members)))
if __name__=='__main__':main()
