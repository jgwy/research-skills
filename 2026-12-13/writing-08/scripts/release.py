"""Resolve source materials and write glossary files at the case's requested paths."""
import argparse,csv,json,re,shutil,subprocess,sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
NAMES=('terms.json','pending.json','sources.json','evidence.json','changes.json','run-log.json','summary.md')
SECTIONS={'terms.json':('terms','entries'),'pending.json':('terms','pending','items'),'sources.json':('sources','records'),
          'evidence.json':('evidence','records'),'changes.json':('changes','records')}


def save(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def load(p):return json.loads(p.read_text(encoding='utf-8-sig'))


def first(row,keys,default=None):
    return next((row[k] for k in keys if k in row and row[k] not in (None,'')),default)


def rows(data,keys):
    if isinstance(data,list):return data
    if isinstance(data,dict):return next((data[k] for k in keys if isinstance(data.get(k),list)),[])
    return []


def declared_file(base,value,other=None):
    if not isinstance(value,str):return None
    for parent in [base,other]:
        if parent is None:continue
        path=(parent/value).resolve()
        if path.is_file():return path
    return None


def material_files(base,values):
    if isinstance(values,dict):values=list(values.values())
    result=[]
    for v in values or []:
        name=v if isinstance(v,str) else first(v,['path','file','file_path']) if isinstance(v,dict) else None
        p=declared_file(base,name)
        if p and p not in result:result.append(p)
    return result


def passages(path):
    items=[]
    for n,line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(),1):
        if not line.strip():continue
        m=re.match(r'^\s*(?:\[([^\]]{1,45})\]|([\w.-]{1,40})\s*[|\t])\s*(.+)$',line)
        ident=(m[1] or m[2]) if m else 'L'+str(n)
        items.append(dict(excerpt_id=ident,locator=ident,quote=m[3] if m else line.strip(),line=n))
    return items


def prepare(case,work):
    spec=load(case);base=case.parent
    files=material_files(base,spec.get('materials') or spec.get('files'))
    # Inspect only enumerated material files and explicit paths in the case.
    declared=declared_file(base,spec.get('source_index'))
    legacy=declared_file(base,spec.get('existing_library'))
    catalog=[];old={};catalog_path=declared
    docs={p:load(p) for p in files if p.suffix.lower()=='.json'}
    if declared:docs[declared]=load(declared)
    if legacy:docs[legacy]=load(legacy)
    for path,doc in docs.items():
        sr=rows(doc,['sources','catalog','documents','records','items'])
        if path==declared or (not declared and sr and all(isinstance(x,dict) and
                    (any(k in x for k in ['path','file','excerpts','passages','source_card','doi','url'])) for x in sr)):
            if catalog_path and path!=catalog_path:raise ValueError('Multiple source catalogs; specify source_index.')
            catalog_path=path;catalog=sr
        tr=rows(doc,['terms','entries','rows','items'])
        if path==legacy or (not legacy and tr and all(isinstance(x,dict) and
                    any(k in x for k in ('zh','en','definition')) for x in tr)):
            if old:raise ValueError('Multiple historical libraries; specify existing_library.')
            old={'library_version':first(doc,['library_version','version','release'],'unspecified') if isinstance(doc,dict) else 'unspecified',
                 'terms':[dict(x,term_id=first(x,['term_id','id','key'])) for x in tr]}
    work.mkdir(parents=True,exist_ok=True)
    sources=[];used=set();used_ids=set()
    for n,s in enumerate(catalog,1):
        sid=str(first(s,['source_id','id','sid'],f'S{n}'));d=dict(s,source_id=sid)
        if sid in used_ids:raise ValueError('Duplicate source identifier: '+sid)
        used_ids.add(sid)
        ref=first(s,['path','file','file_path','source_file'])
        text=declared_file(catalog_path.parent if catalog_path else base,ref,base)
        already=rows(s,['excerpts','passages','quotes'])
        d['work_id']=first(d,['work_id','doi','identifier','doc'],sid)
        if text:used.add(text)
        if already:
            d['excerpts']=already
        elif text and text.suffix.lower() in ('.txt','.md','.csv','.tsv'):
            d['excerpts']=passages(text)
        else:d['excerpts']=[]
        d.setdefault('read_scope',first(d,['reading_scope'],'All supplied local passages in '+str(ref) if d['excerpts'] else 'No readable passage supplied.'))
        if not first(d,['lang','language']):
            sample=' '.join(first(q,['quote','text'],'') for q in d['excerpts'])
            cjk=bool(re.search('[\u3400-\u9fff]',sample));latin=bool(re.search(r'[A-Za-z]{3,}',sample))
            d['language']='mixed' if cjk and latin else 'zh' if cjk else 'en' if latin else 'undetermined'
        if catalog_path:
            named=first(s,['source_card','card_path','card_file'])
            card=declared_file(catalog_path.parent,named,base)
            if not card:
                matches=[f for f in catalog_path.parent.glob('source-cards/*') if f.is_file() and f.stem==sid]
                card=matches[0] if len(matches)==1 else None
            if card and Path(sid).name==sid:
                dst=work/'source-cards'/(sid+'.md');dst.parent.mkdir(exist_ok=True)
                shutil.copyfile(card,dst);d['source_card']='source-cards/'+sid+'.md'
        sources.append(d)
    for path in files:
        if path in used or path.suffix.lower() not in ('.txt','.md'):continue
        if path.name in ('task.md','README.md'):continue
        sid=path.stem
        if sid in used_ids:continue
        sources.append(dict(source_id=sid,work_id=sid,path=path.relative_to(base).as_posix(),language='undetermined',
                            read_scope='All supplied local lines.',excerpts=passages(path)))
    for d in sources:
        if d.get('canonical_id') or not re.search('mirror|镜像|转载',str(first(d,['type','kind','source_type'],'')),re.I):continue
        match=[x for x in sources if x is not d and x['work_id']==d['work_id'] and d.get('version') and x.get('version')==d['version']
               and not re.search('mirror|镜像|转载',str(first(x,['type','kind','source_type'],'')),re.I)]
        if len(match)==1:d['canonical_id']=match[0]['source_id']
    if not sources:raise ValueError('No source passages discovered; inspect the material list or declare source_index.')
    # Keep default C01–C03 semantics of declared inputs, including external
    # evidence and change-request files, after moving the work copy.
    for key in ('evidence_file','change_requests','instructions','output_requirements'):
        p=declared_file(base,spec.get(key))
        if p:spec[key]=str(p)
    if not old and legacy:old=load(legacy)
    work.mkdir(parents=True,exist_ok=True)
    if not spec.get('mode'):spec['mode']='maintain' if old else 'build'
    save(work/'sources.json',dict(sources=sources))
    if old:save(work/'existing.json',old)
    spec['source_index']='sources.json';spec['existing_library']='existing.json' if old else None
    save(work/'input.json',spec)
    return work/'input.json'


def safe_target(value):
    rel=Path(value)
    if rel.is_absolute():
        try:rel=rel.relative_to('/app/output')
        except ValueError:raise ValueError('Output path outside delivery directory: '+value)
    if '..' in rel.parts:raise ValueError('Output path outside delivery directory: '+value)
    return rel


def plan(spec):
    contract=spec.get('output_contract',{})
    fields=contract.get('properties',contract) if isinstance(contract,dict) else {}
    if not isinstance(fields,dict):fields={}
    targets={}
    for key,descriptor in fields.items():
        if isinstance(key,str) and Path(key).name in NAMES:
            targets[Path(key).name]=(safe_target(key),descriptor)
    for key,descriptor in fields.items():
        path=(first(descriptor,['path','filename','file']) if isinstance(descriptor,dict) else
              descriptor if isinstance(descriptor,str) and not re.search(r'\s',descriptor) else None)
        if isinstance(path,str) and Path(path).name in NAMES:
            targets[Path(path).name]=(safe_target(path),descriptor)
    requested=first(spec,['output_directory','output_dir'],'')
    primary=safe_target(requested) if isinstance(requested,str) else Path()
    return {n:targets.get(n,(primary/n,None)) for n in NAMES}


def export_shape(data,name,desc):
    keys=SECTIONS.get(name)
    if not keys:return data
    if isinstance(data,list):result=data
    else:result=rows(data,keys)
    renamed={'terms.json':[('id','term_id'),('boundary','usage_boundary')],'pending.json':[('id','term_id'),('reason','status_reason')],
             'sources.json':[('id','source_id'),('read_scope','reading_scope')],'evidence.json':[('id','evidence_id')],
             'changes.json':[('id','term_id'),('merge_target','merged_into')]}
    result=[dict(x) for x in result]
    for x in result:
        for dst,src in renamed.get(name,[]):
            if dst not in x and src in x:x[dst]=x[src]
    array=isinstance(data,list) or isinstance(desc,dict) and desc.get('type')=='array' or (
        isinstance(desc,str) and bool(re.search(r'^\s*(?:json\s+)?(?:array|list)\b|数组|列表',desc,re.I)))
    if array:return result
    container=dict(data);key=next((k for k in keys if isinstance(data.get(k),list)),keys[0]);container[key]=result
    return container


def deliver(case,built,out):
    spec=load(case);out=out.resolve();files=plan(spec);prepared={}
    destinations={}
    # Parse the entire release before writing any destination.
    for name,(rel,descriptor) in files.items():
        src=built/name
        if not src.is_file():raise ValueError('Incomplete release: missing '+name)
        obj=export_shape(load(src),name,descriptor) if name.endswith('.json') else src.read_text()
        if name=='run-log.json' and isinstance(obj,dict):
            if obj.get('offline') is True or obj.get('network_used') is False:
                obj.setdefault('execution_mode','offline')
            for dest,aliases in [('new_version',['library_version_after','to_version','output_version']),
                                 ('old_version',['library_version_before','from_version','input_version'])]:
                v=first(obj,[dest,*aliases])
                if v:obj[dest]=v
        prepared[name]=obj
        destinations[name]=rel.as_posix()
    for name,(rel,_) in files.items():
        path=out/rel;path.parent.mkdir(parents=True,exist_ok=True)
        if name.endswith('.json'):save(path,prepared[name])
        else:path.write_text(prepared[name],encoding='utf-8')
    # Retain additional reviewer artifacts once next to the normalized edition.
    primary=(out/files['terms.json'][0]).parent
    for name in ('review.html','terms.csv','redirects.json'):
        src=built/name;dst=primary/name
        if src.is_file() and src.resolve()!=dst.resolve():shutil.copyfile(src,dst)
    if (built/'raw').is_dir() and (built/'raw').resolve()!=(primary/'raw').resolve():
        shutil.copytree(built/'raw',primary/'raw',dirs_exist_ok=True)
    result_path=out/'result.json'
    result=load(result_path) if result_path.is_file() else {}
    if not isinstance(result,dict):result={}
    # A declared filename must point to a real accessible artifact.
    result.update(case_id=spec.get('case_id'),status='complete',output_files=list(destinations.values()),files=destinations)
    for name in spec.get('output_contract',{}):
        if isinstance(name,str) and Path(name).name in destinations:result[name]=destinations[Path(name).name]
    save(result_path,result)
    checks=prepared['run-log.json'].get('checks_open',[]) if isinstance(prepared['run-log.json'],dict) else []
    return {'state':'DELIVERED','case_id':spec.get('case_id'),'files':list(destinations.values()),'open_checks':checks}


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='mode',required=True)
    for mode in ('scan','build','deliver'):
        a=sub.add_parser(mode);a.add_argument('case',type=Path)
        if mode in ('scan','build'):a.add_argument('--work',type=Path,default=Path('/app/work/glossary'))
        if mode in ('build','deliver'):a.add_argument('--out',type=Path,default=Path('/app/output'))
        if mode=='build':a.add_argument('worksheets');a.add_argument('--model',default='not recorded')
        if mode=='deliver':a.add_argument('built',type=Path)
    a=p.parse_args();case=a.case.resolve()
    if a.mode=='deliver':receipt=deliver(case,a.built,a.out)
    else:
        base=a.work.resolve();spec=prepare(case,base/'case')
        if a.mode=='scan':
            subprocess.run([sys.executable,'-B',str(HERE/'scan.py'),str(spec),'--work',str(base)],check=True);return
        built=base/'release'
        subprocess.run([sys.executable,'-B',str(HERE/'build.py'),str(spec),a.worksheets,str(built),'--model',a.model],check=True)
        receipt=deliver(case,built,a.out)
    print(json.dumps(receipt,ensure_ascii=False))

if __name__=='__main__':main()
