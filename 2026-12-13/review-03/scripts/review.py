"""A short source-index, recalculation and contract-shaped delivery route for manuscript review."""
import argparse
from collections import Counter,defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import mean, median
import subprocess
import sys
import rvlib as R


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def opened():
    subprocess.run([sys.executable,str(Path(__file__).with_name('ingest.py')),'--index-only'],check=True)
    c=load(R.CORPUS);case=load(Path(R.INPUT)/'case.json');items=[]
    for s in c.get('sources',[]):
        items.append(f"\n## {s['file']} ({s.get('role','material')})")
        for p in c['paragraphs']:
            if p['source_id']==s['source_id']:
                items.append(f"[{p['pid']} | page {p.get('page','?')}] {p['text']}")
    dest=Path(R.WORK)/'source_passages.md';dest.write_text('\n'.join(items)+'\n')
    contract=case.get('output_contract') or case.get('output_schema') or {}
    print('Requested structure:',json.dumps(contract,ensure_ascii=False)[:3200])
    print('Read task_instruction and supporting material. Full indexed passages:',dest)
    print('Files omitted or requiring other readers:',json.dumps(c.get('skipped_files',[]),ensure_ascii=False))
    # Small packets fit in one tool response; keep larger sections available by path/paragraph.
    print('\n'.join(items)[:3100])


def numeric(args):
    path=Path(args.data)
    delim='\t' if path.suffix.lower()=='.tsv' else ','
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f,delimiter=delim);groups=defaultdict(list);excluded=Counter()
        if args.value not in (reader.fieldnames or []) or args.by not in reader.fieldnames:raise ValueError('Choose present value/group fields.')
        for n,row in enumerate(reader,2):
            ident=str(row.get(args.id_field) or f'row {n}')
            raw=row.get(args.value);g=str(row.get(args.by) or '').strip()
            try:
                v=float(raw)
                if not math.isfinite(v) or not g:raise ValueError()
                if args.cut is not None:
                    number=float(g)
                    if not math.isfinite(number):raise ValueError()
                    lo=number<args.cut if args.equality=='high' else number<=args.cut
                    g='lower' if lo else 'higher'
            except (ValueError,TypeError):
                excluded['missing, censored or nonnumeric value or group']+=1;continue
            groups[g].append((v,ident,n))
    out={'source':str(path.name),'group':args.by,'value':args.value,'cut':args.cut,'equality':args.equality,'excluded':dict(excluded),'groups':{}}
    for k,r in groups.items():
        vals=[z[0] for z in r];mn=min(vals);mx=max(vals)
        out['groups'][k]={'n':len(vals),'mean':mean(vals),'median':median(vals),'minimum':mn,'maximum':mx,
            'minimum_witnesses':[{'id':ident,'csv_line':n} for v,ident,n in r if v==mn][:4],
            'maximum_witnesses':[{'id':ident,'csv_line':n} for v,ident,n in r if v==mx][:4]}
    if 'lower' in groups and 'higher' in groups:
        low=out['groups']['lower'];high=out['groups']['higher']
        out['strict_separation']={'every_higher_value_exceeds_every_lower_value':high['minimum']>low['maximum'],
            'lower_group_maximum':low['maximum'],'lower_witness':low['maximum_witnesses'][0],
            'higher_group_minimum':high['minimum'],'higher_witness':high['minimum_witnesses'][0]}
    (Path(R.WORK)/'numeric_receipt.json').write_text(json.dumps(out,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(out,ensure_ascii=False))


def unwrap_contract(raw):
    if isinstance(raw,dict):
        if isinstance(raw.get("properties"),dict):
            return raw["properties"], set(raw.get("required",raw["properties"].keys()))
        return raw,set(raw)
    if isinstance(raw,list):
        names=[x if isinstance(x,str) else x.get('name',x.get('field')) if isinstance(x,dict) else None for x in raw]
        return {x:None for x in names if x},set(x for x in names if x)
    return {},set()


def compact(args):
    draft=load(args.draft);case=load(Path(R.INPUT)/'case.json')
    if not isinstance(draft,dict):raise ValueError('Draft must be a JSON object.')
    proto,required=unwrap_contract(case.get('output_contract') or case.get('output_schema') or {})
    if not proto:raise ValueError('No top-level field list available; deliver the original work order directly.')
    fields=set(proto)|set(args.extra_key)|{'case_id','status'}
    final={k:v for k,v in draft.items() if k in fields}
    missing=sorted(required-set(final));errors=['missing required field '+k for k in missing]
    if 'case_id' in final and (case.get('case_id') or case.get('id'))!=final['case_id']:
        errors.append('case_id differs from input')
    collection=args.collection
    if not collection:
        for k,v in final.items():
            if isinstance(v,list) and any(isinstance(e,dict) and any(q in e for q in ('quote','claim','verdict','finding','judgment','judgement','revision','recommendation')) for e in v):
                collection=k;break
    rows=final.get(collection,[]) if collection else []
    c=load(R.CORPUS);docs={s['source_id']:s['file'] for s in c.get('sources',[])}
    manuscript=[p for p in c.get('paragraphs',[]) if any(s['source_id']==p.get('source_id') and s.get('role')=='manuscript' for s in c.get('sources',[]))]
    pool=manuscript or c.get('paragraphs',[])
    receipt=[]; seen={}; kept=[]
    exemplar=proto.get(collection) if collection else None
    item_required=set()
    if isinstance(exemplar,list) and exemplar and isinstance(exemplar[0],dict): item_required=set(exemplar[0])
    elif isinstance(exemplar,dict) and isinstance(exemplar.get('items'),dict):item_required=set(exemplar['items'].get('required',[]))
    if collection and not isinstance(rows,list):
        errors.append('expected list in '+collection);rows=[]
    for n,row in enumerate(rows):
        if not isinstance(row,dict):
            errors.append(f'{collection} row {n+1} requires an object');continue
        ident=next((str(row[k]) for k in (args.id_field,'id','claim_id','finding_id','item_id') if k and row.get(k) not in ('',None)),None)
        if ident in seen and ident is not None:
            if row==seen[ident]:continue
            errors.append('competing decisions for '+ident)
        if ident is not None:seen[ident]=row
        absent=item_required-set(row)
        if absent:errors.append((ident or str(n+1))+' missing '+','.join(sorted(absent)))
        kept.append(row)
        quote=next((row[k] for k in (args.quote_field,'quote','verbatim','claim_quote','manuscript_quote','excerpt') if k and isinstance(row.get(k),str) and row[k].strip()),None)
        if not quote:continue
        matches=[]
        for para in pool:
            status,begin,end=R.locate(quote,para['text'])
            if status!='not_found' and begin>=0:
                matches.append({'source':docs.get(para.get('source_id')),'paragraph':para['pid'],'page':para.get('page'),'match':status})
        if not matches:
            for first,second in zip(pool,pool[1:]):
                if first.get("source_id")!=second.get("source_id"):continue
                joined=first["text"]+" "+second["text"]
                status,begin,end=R.locate(quote,joined)
                if begin>=0 and begin<len(R.norm_ws(first["text"]))<end:
                    matches.append({"source":docs.get(first.get("source_id")),"paragraphs":[first["pid"],second["pid"]],
                                    "pages":[first.get("page"),second.get("page")],"match":status})
        if not matches:errors.append('unlocated claim quotation in '+str(ident or n+1))
        receipt.append({'item':ident or n+1,'candidate_locations':matches})
    if collection:final[collection]=kept
    if args.expect_ids:
        expected={x.strip() for x in args.expect_ids.split(',') if x.strip()}
        if set(seen)!=expected:errors.append('item coverage mismatch: missing '+str(sorted(expected-set(seen)))+' extra '+str(sorted(set(seen)-expected)))
    diagnostic={'decision_rows':len(kept),'quote_rows':len(receipt),'locations':receipt,'issues':errors}
    R.save_json(str(Path(R.WORK)/'review_receipt.json'),diagnostic)
    if errors:
        print('Fix the draft before final delivery:',json.dumps(errors,ensure_ascii=False))
        if args.partial and not Path(args.out).exists():
            if isinstance(final.get('status',''),str):final['status']='partial'
            R.save_json(args.out,final)
        return 2
    R.save_json(args.out,final);print(f"Saved {args.out}: {len(final)} top-level fields, {len(kept)} distinct review rows, {len(receipt)} located claim quotes. Working receipt: {R.WORK}/review_receipt.json")
    return 0


def main():
    p=argparse.ArgumentParser(description=__doc__);sp=p.add_subparsers(dest='cmd',required=True)
    sp.add_parser('open')
    c=sp.add_parser('compare');c.add_argument('data');c.add_argument('--value',required=True);c.add_argument('--by',required=True);c.add_argument('--cut',type=float);c.add_argument('--equality',choices=['high','low'],default='high');c.add_argument('--id-field')
    f=sp.add_parser('finish');f.add_argument('draft');f.add_argument('--collection');f.add_argument('--id-field');f.add_argument('--quote-field')
    f.add_argument('--expect-ids');f.add_argument('--extra-key',action='append',default=[]);f.add_argument('--partial',action='store_true');f.add_argument('--out',default=str(Path(R.OUTPUT)/'result.json'))
    args=p.parse_args()
    if args.cmd=='open':opened()
    elif args.cmd=='compare':numeric(args)
    else:return compact(args)
if __name__=='__main__':sys.exit(main())
