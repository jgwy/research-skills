"""Read a paper packet once and preserve one actual review at a time in the requested output schema."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata
from source_scan import required_fields, source_rows


def atomic(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp=path.with_name(path.name+'.new')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    tmp.replace(path)


def pdf(path):
    if shutil.which('pdftotext'):
        try:
            s=subprocess.check_output(['pdftotext','-enc','UTF-8',str(path),'-'],timeout=19,stderr=subprocess.DEVNULL)
            pages=s.decode('utf-8','replace').rstrip('\f').split('\f')
            if any(page.strip() for page in pages):return pages
        except (subprocess.SubprocessError,OSError):pass
    try:
        import fitz
        with fitz.open(path) as doc:return [p.get_text() for p in doc]
    except (ImportError,RuntimeError,ValueError,OSError):return []


def compact(s):
    s=unicodedata.normalize('NFC',s).replace('ﬁ','fi').replace('ﬂ','fl').replace('\u00ad','')
    return ' '.join(s.split())


def passages(text):
    value=compact(text)
    return [v.strip() for v in re.split(r'(?<=[.!?。！？])\s+(?=[A-Z0-9“"(])',value) if len(v.strip())>=12]


def page_label(path,number,maps):
    for identifier,items in maps.items():
        if not isinstance(items,list):continue
        if not re.fullmatch(re.escape(identifier)+r'(?:[._ -](?:pages?|excerpt|packet|paper|full[-_ ]?text))?',path.stem,re.I):continue
        matched=[r for r in items if isinstance(r,dict) and str(r.get('packet_page'))==str(number)]
        if len(matched)==1:
            return ' / '.join(k.split('_')[0]+' page '+str(matched[0][k]) for k in ('packet_page','physical_page','printed_page') if matched[0].get(k) is not None)
    return 'file page '+str(number)


def index(root,directory):
    maps={}
    for f in ('page-map.json','page_map.json','pages.json'):
        if not (root/f).is_file():continue
        try:
            data=json.loads((root/f).read_text(encoding='utf-8-sig'))
            if isinstance(data,dict):maps.update(data)
        except (OSError,ValueError):pass
    catalog=[]
    for item in sorted(root.rglob('*')):
        if not item.is_file() or item.is_symlink() or item.name in ('case.json','task.md'):continue
        name=item.relative_to(root).as_posix()
        src=directory/f'source-{len(catalog)+1:02}.json'
        pages=[]
        suffix=item.suffix.lower()
        if suffix=='.pdf':
            for i,t in enumerate(pdf(item),1):
                pages.append({'locator':page_label(item,i,maps),'passages':passages(t)})
        elif suffix in ('.json','.jsonl','.md','.txt','.csv','.tsv') and item.stat().st_size<4_000_000:
            try:
                pages=[dict(locator=k,passages=[compact(v)]) for k,v in source_rows(item) if compact(v)]
            except (ValueError,UnicodeError):pass
        atomic(src,pages)
        catalog.append({'file':name,'cache':src.name,'locations':len(pages),'unreadable':[r['locator'] for r in pages if not r['passages']]})
    return catalog


DOMAINS=[
    r'\b(?:assigned|studied|participants|enrolled|subjects|compared|sites|replicates|collocat\w+|sample\w*|design|measurements?)\b',
    r'(?:\b(?:confidence|estimated|uncertainty|variance|sensitivity|reliability|accuracy|effect|difference|decreased|increased|validation|observed|error|limit)\b|[=±−]|\d+\s*%)',
    r'\b(?:bias\w*|limitations?|missing|exclude\w*|unavailable|limitations?|only|unreported|however|unknown|confound\w*|underrepresent\w*|overrepresent\w*|cannot)\b',
    r'\b(?:available|availability|disclos\w*|fund\w*|conflicts?|data access|software|protocol|registration|code|reproduc\w*)\b']
def show(directory,manifest,choice,query,limit=6900):
    candidates=[c for i,c in enumerate(manifest,1) if choice in (str(i),c['file'])]
    if not candidates:raise ValueError('Choose a source index or the exact source path from open.')
    info=candidates[0];pages=json.loads((directory/info['cache']).read_text())
    print(info['file'],'| exact locations follow. Read original pages if text extraction split a word or a column.')
    if not pages:print('No readable text here. Inspect the original or use the alternate extraction workflow.');return
    selected=[]
    for i,block in enumerate(pages):
        for j,t in enumerate(block['passages']):
            if query and not re.search(query,t,re.I):continue
            selected.append((i,j,block['locator'],t))
    if len(selected)==0:print('No matching passage in this text layer. Verify the source before inferring absence.');return
    if not query and info['file'].lower().endswith('.pdf'):
        pick={}
        for i,block in enumerate(pages):
            rows=[r for r in selected if r[0]==i and 32<=len(r[3])<=670]
            for pattern in DOMAINS:
                hits=[r for r in rows if re.search(pattern,r[3],re.I) and r[:2] not in pick]
                if hits:
                    def weight(r):
                        t=r[3]
                        return min(4,len(re.findall(r'\d+(?:[.,]\d+)?',t)))+2*len(re.findall(pattern,t,re.I))-len(t)/400
                    x=max(hits,key=weight);pick[x[:2]]=x
        if pick:selected=sorted(pick.values())
    if len(selected)>36 and info['file'].lower().endswith('.pdf'):
        step=len(selected)/36;selected=[selected[int(step*k)] for k in range(36)]
    room=max(110,(limit-100)//max(1,len(selected)))
    last='';used=0
    for i,j,loc,t in selected:
        where=loc if loc!=last else '   '
        last=loc
        excerpt=t[:min(630,max(160,room))] if not query else t[:800]
        line=f'{where}  {excerpt}'+(' …' if len(excerpt)<len(t) else '')
        if used+len(line)>limit:print('More in',directory/info['cache']);break
        print(line);used+=len(line)+1


def merge(left,right,tag):
    if isinstance(left,list) and isinstance(right,list):return left+right
    if isinstance(left,dict) and isinstance(right,dict):
        out=dict(left)
        for k,v in right.items():
            if k in out:out[k]=merge(out[k],v,tag+'.'+str(k))
            else:out[k]=v
        return out
    if left!=right:raise ValueError('Conflicting fields in different saved fragments: '+tag+'. Correct the original fragment.')
    return right


def write_result(case,state,path,complete):
    cid=case['case_id'];result={'case_id':cid}
    for part in state['fragments'].values():
        if not isinstance(part,dict):raise ValueError('Supply a top-level JSON object in the requested schema.')
        obj={k:v for k,v in part.items() if k!='status'}
        result=merge(result,obj,'$')
    fields=required_fields(case.get('output_contract',{}))
    missing=[k for k in fields if k!='status' and (k not in result or result[k] is None)]
    status='partial'
    if complete and state['fragments'] and not missing:
        status=next((v['status'] for v in reversed(list(state['fragments'].values())) if 'status' in v),'complete')
    result['status']=status
    if status=='partial' and not state['fragments']:
        result['source_inventory']=[{k:v for k,v in r.items() if k!='cache'} for r in state['catalog']]
        result['uncertainties']=['Sources inventoried. No scientific judgment has been recorded yet.']
    atomic(path,result)
    print(json.dumps({'status':status if isinstance(status,str) else 'see supplied status record','entries':{k:len(v)for k,v in result.items()if isinstance(v,list)},'unsupplied_fields':missing,'file':str(path)},ensure_ascii=False))


def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('action',choices=['open','read','save'])
    a.add_argument('value',nargs='?')
    a.add_argument('--input',type=Path,default=Path('/input'))
    a.add_argument('--work',type=Path,default=Path('/app/work/review'))
    a.add_argument('--result',type=Path,default=Path('/app/output/result.json'))
    a.add_argument('--find');a.add_argument('--next');a.add_argument('--finish',action='store_true')
    opt=a.parse_args()
    folder=opt.work
    case=json.loads((opt.input/'case.json').read_text(encoding='utf-8-sig'))
    memory=folder/'index.json'
    if opt.action=='open':
        if memory.exists():state=json.loads(memory.read_text())
        else:
            if opt.result.exists():raise ValueError('An existing result is present. Read it, or choose a separate --result path.')
            state={'case_id':case['case_id'],'catalog':index(opt.input,folder),'fragments':{}}
            atomic(memory,state);write_result(case,state,opt.result,False)
        if state['case_id']!=case['case_id']:raise ValueError('Choose a clean --work folder for this case.')
        for i,c in enumerate(state['catalog'],1):
            print(i,c['file'],c['locations'],'locations',c['unreadable'][:4] or '',str(folder/c['cache']))
        print('Save one complete scientific row before moving to another source.')
    else:
        state=json.loads(memory.read_text())
        if state['case_id']!=case['case_id']:raise ValueError('This index belongs to another case.')
        if opt.action=='read':
            show(folder,state['catalog'],opt.value,opt.find)
        else:
            source=Path(opt.value)
            part=json.loads(source.read_text(encoding='utf-8-sig'))
            state['fragments'][source.name]=part
            write_result(case,state,opt.result,opt.finish)
            atomic(memory,state)
    if opt.next:show(folder,state['catalog'],opt.next,opt.find)

if __name__=='__main__':main()
