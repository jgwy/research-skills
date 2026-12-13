"""Closed-set audit over distinct authority, reference, response and inventory tables."""
import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path


def col(row,*names):
    return next((row[k] for k in names if row.get(k)),'')


def title(value):
    return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',value).casefold()))


def identifiers(row):
    raw=' '.join(col(row,k) for k in ('doi','arxiv','arxiv_id','identifier','identifier_or_note','persistent_id'))
    for doi in re.findall(r'10\.\d{4,9}/[^\s;,]+',raw,re.I):
        yield 'doi',doi.lower().rstrip('.')
    for key in re.findall(r'(?<![\d.])(\d{4}\.\d{4,5})(?:v\d+)?\b',raw,re.I):
        yield 'arxiv',key
    if col(row,'pmid'):
        yield 'pmid',row['pmid']


def choose(gains,prices,budget):
    """Keep the least expensive selection for each attained union."""
    choices={frozenset():(0,0,())}
    for key, delta in sorted(gains.items()):
        if not delta:continue
        for found,(cost,n,chosen) in list(choices.items()):
            candidate=(cost+prices[key],n+1,chosen+(key,))
            if candidate[0]>budget:continue
            full=found|delta
            if full not in choices or candidate<choices[full]:
                choices[full]=candidate
    best=min(choices,key=lambda s:(-len(s),choices[s]))
    return choices[best][0],list(choices[best][2])


def audit(root,plan):
    repairs=[]
    def table(name):
        file=(root/name).resolve()
        if root not in file.parents:raise ValueError('Use files in the input directory')
        with file.open(encoding='utf-8-sig',newline='') as f:
            reader=csv.DictReader(f,delimiter='\t' if file.suffix.lower()=='.tsv' else ',')
            for row in reader:
                rename=plan.get('columns',{}).get(name,{})
                if None in row:
                    # Repair only a unique prose-column split consistent with actual returned IDs.
                    header=reader.fieldnames
                    fields=[rename.get(k.strip(),k.strip().lower()) for k in header]
                    excess=row.pop(None)
                    values=[row[k] for k in header]+excess
                    candidates=[]
                    if name==plan['runs']:
                        for i,label in enumerate(fields):
                            if label not in ('query','notes','description'):continue
                            stop=i+len(excess)+1
                            fixed=values[:i]+[','.join(values[i:stop])]+values[stop:]
                            ids=col(dict(zip(fields,fixed)),'returned_ids','record_ids','returns')
                            tokens=set(re.findall(r'[^,;|\s]+',ids))
                            if tokens and tokens<=set(raw):candidates.append((label,fixed))
                    if len(candidates)!=1:
                        raise ValueError(f'Inspect ambiguous extra columns in {name} line {reader.line_num}')
                    label,corrected=candidates[0]
                    row=dict(zip(header,corrected))
                    repairs.append(dict(file=name,line=reader.line_num,field=label,
                                        reason='Rejoined unquoted prose. Only this split preserves known response identifiers.'))
                yield {rename.get(k.strip(),k.strip().lower()):(v or '').strip() for k,v in row.items()}

    def keyed(file,*cols):
        result={}
        for row in table(file):
            key=col(row,*cols)
            if not key or key in result:raise ValueError('Missing or repeated key in '+file+': '+key)
            result[key]=row
        return result

    catalog=keyed(plan['catalog'],'work_id','handle','work','id')
    keys,titles=defaultdict(set),defaultdict(set)
    for wid,row in catalog.items():
        for key in identifiers(row):keys[key].add(wid)
        t=title(col(row,'title','full_title'))
        if t:titles[t].add(wid)

    def resolve(row):
        sets=[keys[k] for k in identifiers(row) if k in keys]
        named=titles.get(title(col(row,'title','title_field','full_title')),set())
        if len(named)==1:sets.append(named)
        possible=set().union(*sets)
        if len(possible)>1:return None,sorted(possible)
        if len(possible)==1 and (any(k in keys for k in identifiers(row)) or plan.get('allow_title_only')):
            return next(iter(possible)),[]
        return None,[]

    eligible=set(plan['eligible'])
    exclusions=plan.get('excluded',{})
    if (eligible|set(exclusions))-set(catalog) or eligible.intersection(exclusions):
        raise ValueError('Eligibility must use distinct recognized work identifiers')
    unresolved,excluded,pairs,seed_map,first=[],{},[],{},{}
    for key,row in keyed(plan['seeds'],'seed_id','reference_id','id').items():
        wid,conflict=resolve(row)
        seed_map[key]=wid
        if not wid or wid not in eligible and wid not in exclusions:
            unresolved.append(key)
            continue
        if wid in first:pairs.append([first[wid],key])
        else:first[wid]=key
        if wid in exclusions:excluded[key]=exclusions[wid]
    frozen=eligible.intersection(first)
    if not frozen:raise ValueError('No eligible works resolved. Check column names and eligibility.')
    n=len(frozen)
    raw=keyed(plan['returns'],'local_id','record','record_id','id')
    resolved,conflicts={},{}
    for key,row in raw.items():
        wid,conflict=resolve(row)
        if wid:resolved[key]=wid
        if conflict:conflicts[key]=conflict

    searches=keyed(plan['runs'],'run','run_id','query_id','id')
    available,states,raw_ids,sources,baseline,prices={},{},{},{},set(),{}
    for key,row in searches.items():
        phase=col(row,'phase','role','stage').lower()
        if phase in ('probe','diagnostic','inventory'):continue
        if phase in ('baseline','initial','primary'):baseline.add(key)
        elif phase in ('supplement','additional','alternative','supplementary'):
            prices[key]=float(col(row,'credits','cost') or 0)
            if prices[key]<0:raise ValueError('Costs must be nonnegative')
        else:raise ValueError('Classify the phase for '+key)
        states[key]=col(row,'state','status')
        sources[key]=col(row,'source','database')
        ids=set(re.findall(r'[^,;|\s]+',col(row,'returned_ids','record_ids','returns')))
        failed=re.search(r'timeout|fail|error|denied|unavailable|unexecuted|not run|simulation',states[key],re.I)
        raw_ids[key]=set() if failed else ids
        available[key]={resolved[k] for k in raw_ids[key] if k in resolved}

    def union(names):
        return set().union(*(available[x] for x in names))
    base=union(baseline)&frozen
    gains={k:(available[k]&frozen)-base for k in prices}
    cost,selected=choose(gains,prices,float(plan['budget']))
    active=baseline|set(selected)
    pool=union(active)
    hits=pool&frozen
    extra=(pool&eligible)-frozen
    remaining=frozen-hits
    by_work=defaultdict(set)
    for r in baseline:
        for key in raw_ids[r]:
            if resolved.get(key) in frozen:by_work[resolved[key]].add(key)
    duplicates=sorted(x for routes in by_work.values() if len(routes)>1 for x in routes)
    lib={}
    holdings={}
    for db,file in plan.get('inventories',{}).items():
        local=keyed(file,'local_id','record','id')
        lookup={key:resolve(row)[0] for key,row in local.items()}
        indexed=set(lookup.values())&frozen
        holdings[db]=sorted(k for k,w in lookup.items() if w in frozen)
        own=union([r for r in baseline if sources[r]==db])&frozen
        if own-indexed:raise ValueError('A confirmed hit is missing from the complete inventory: '+db)
        lib[db+'_indexed']=sorted(indexed)
        lib[db+'_holdings_fraction']=[len(indexed),n]
        lib[db+'_own_recall']=[len(own),len(indexed)] if indexed else None
        if db in plan.get('predicate',{}):
            ids=plan['predicate'][db]
            if set(ids)-set(lookup):raise ValueError('Unrecognized local predicate IDs in '+db)
            matches={lookup[k] for k in ids}&frozen
            lib[db+'_predicate_capture']=[len(own&matches),len(matches)] if matches else None
            lib[db+'_predicate_matches']=sorted(matches)
    for db,reason in plan.get('incomplete',{}).items():
        if db not in holdings:
            lib[db+'_membership']='unknown'
            lib[db+'_reason']=reason
    missed=[]
    for wid in sorted(frozen-base):
        cause,refs,step=plan.get('diagnoses',{}).get(wid,['Review needed',[],None])
        missed.append(dict(work=wid,cause=cause,anchors=refs,
                           recovered_by=next((k for k in selected if wid in gains[k]),None),
                           next_step=step if wid in remaining else None))
    outcome=dict(selected_actions=selected,credits=cost,hits=sorted(hits),residual=sorted(remaining),
                 recall=[len(hits),n],omission=[len(remaining),n],extra_eligible=sorted(extra),
                 precision=[len(pool&eligible),len(pool)] if pool and not (pool-eligible-set(exclusions)) else None,
                 caveat=plan.get('limits','Recall is conditional on this fixed bibliography.'))
    if 'additional_unretrieved' in plan:
        count=int(plan['additional_unretrieved'])
        if count<0 or count>len(unresolved):raise ValueError('Check the extra unresolved work count')
        outcome['sensitivity']=[len(hits)/(n+count),len(hits)/n]
    all_ids=set().union(*raw_ids.values())
    unknown=sorted(all_ids-set(resolved)-set(conflicts))
    pending=sorted(pool-eligible-set(exclusions))
    if unknown and any(set(unknown)&raw_ids[k] for k in active):outcome['precision']=None
    status='partial' if pending or unknown or any(x['cause']=='Review needed' for x in missed) else 'complete'
    return dict(case_id=json.loads((root/'case.json').read_text())['case_id'],
        reference=dict(eligible=sorted(frozen),duplicate_seed_pairs=pairs,excluded_seeds=excluded,
                       unresolved_seeds=unresolved,basis=plan['basis']),
        baseline=dict(hits=sorted(base),misses=sorted(frozen-base),recall=[len(base),n],omission=[n-len(base),n]),
        library=lib,actions=[dict(id=k,gains=sorted(gains[k]),credits=prices[k],selected=k in selected,state=states[k])
                             for k in prices],
        final=outcome,miss_audit=missed,
        identity=dict(quarantined_rows=sorted(set(conflicts)&all_ids),
                      conflicting_works=sorted({w for key in all_ids for w in conflicts.get(key,[])}),
                      conflicts={k:v for k,v in conflicts.items() if k in all_ids},
                      explanation='Conflicting independently resolved fields prevent credit for that row. Separate clean returns remain usable.',
                      duplicate_return_rows=duplicates),
        evidence=dict(seed_to_work=seed_map,inventory_rows=holdings,parse_repairs=repairs,
                      runs={k:dict(source=sources[k],state=states[k],
                                   rows={v:resolved.get(v) for v in sorted(raw_ids[k])},applied=k in active)
                             for k in states}),
        status=dict(state=status,review_rows=unknown,unchecked_eligibility=pending,limits=plan.get('limits','')))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--input',type=Path,default=Path('/input'))
    parser.add_argument('--out',type=Path,default=Path('/app/output'))
    opts=parser.parse_args()
    doc=audit(opts.input.resolve(),json.loads(opts.plan.read_text()))
    opts.out.mkdir(exist_ok=True,parents=True)
    (opts.out/'result.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:doc[k] for k in ('reference','baseline','library','actions','final','identity','status')},ensure_ascii=False))
