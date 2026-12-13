"""Inspect report versions, linked observational units and cutoff-specific evidence in a local packet."""
import argparse
import calendar
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

def get(d,*names):
    return next((d[n] for n in names if d.get(n) not in (None,'',[])),None)

def texts(v):
    if v is None:return []
    if isinstance(v,list):return [str(i).strip() for i in v if str(i).strip()]
    return [s.strip() for s in re.split(r'[;|]',str(v)) if s.strip()]

def is_true(value):return value is True or str(value).strip().casefold() in ('yes','true','1')
def dump(p,data):p.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def iso(v):
    if not v:return None
    s=str(v).strip()
    if re.fullmatch(r'\d{4}',s):s+='-12-31'
    elif re.fullmatch(r'\d{4}-\d\d',s):
        try:s+='-'+str(calendar.monthrange(int(s[:4]),int(s[5:]))[1])
        except ValueError:return None
    try:return date.fromisoformat(s[:10]).isoformat()
    except ValueError:return None

def record_rows(doc):
    if isinstance(doc,list):return [x for x in doc if isinstance(x,dict)]
    if not isinstance(doc,dict):return []
    for key in ('reports','records','studies','items','releases','sources','documents'):
        val=doc.get(key)
        if isinstance(val,list):return record_rows(val)
    return record_rows(doc.get('message')) if 'message' in doc else []

def read_rows(path):
    if path.suffix.casefold() in ('.tsv','.csv'):
        with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f,delimiter='\t' if path.suffix.lower()=='.tsv' else ','))
    if path.suffix.casefold()=='.json':return record_rows(json.loads(path.read_text(encoding='utf-8-sig')))
    return []

def work_id(row,rid):
    work=get(row,'work_id','report_family','version_group','study_id','publication_id')
    if work:return str(work)
    arxiv=get(row,'arxiv_id','arxiv','eprint')
    if arxiv:return re.sub(r'v\d+$','',str(arxiv).rstrip('/').rsplit('/',1)[-1],flags=re.I)
    doi=get(row,'doi','DOI')
    return re.sub(r'^https?://(?:dx\.)?doi\.org/|^doi:\s*','',str(doi).strip(),flags=re.I).lower() if doi else rid

def collect(root,case,override):
    materials=case.get('materials') or case.get('files') or []
    if isinstance(materials,dict):materials=list(materials.values())
    paths=[]
    for rec in materials:
        value=rec if isinstance(rec,str) else get(rec,'path','file','filename') if isinstance(rec,dict) else None
        if value and (root/value).is_file():paths.append((root/value).resolve())
    structured=[p for p in paths if p.suffix.lower() in ('.csv','.tsv','.json')]
    if not paths and not structured:
        structured=[p for p in sorted(root.rglob('*')) if p.is_file() and p.name!='case.json' and p.suffix.lower() in ('.csv','.tsv','.json')]
    unique={};conflict_ids=set();numeric=[]
    for path in dict.fromkeys(structured):
        if root not in path.parents:raise ValueError('A material path leaves the case folder.')
        for n,row in enumerate(read_rows(path),1):
            if not any(k in row for k in ('title','work_id','doi','DOI','cohort_id','cohort_ids','report_id','arxiv_id','publication_id','study_id','report_family','sample_id','trial_id','cohort_key','population_id')):continue
            rid=str(get(row,'record_id','report_id','rid','source_id','id') or f'{path.name}#{n}')
            entry=dict(row,record_id=rid,origin=path.relative_to(root).as_posix(),row=n)
            if rid in unique:
                if {k:v for k,v in unique[rid].items() if k not in ('origin','row')}!={k:v for k,v in entry.items() if k not in ('origin','row')}:conflict_ids.add(rid)
                continue
            unique[rid]=entry
    if override:
        raw=json.loads(override.read_text())
        for x in record_rows(raw):
            rid=str(x.get('record_id') or '')
            if not rid:raise ValueError('A crosswalk entry requires record_id.')
            if not x.get('locator') or not x.get('source_path') or not x.get('quote'):
                raise ValueError('A manually mapped record requires source_path, locator and an exact supporting quote.')
            p=(root/x['source_path']).resolve()
            if root not in p.parents or not p.is_file():raise ValueError('Unresolved local source for '+rid)
            content=p.read_text(encoding='utf-8-sig')
            if ' '.join(str(x['quote']).split()) not in ' '.join(content.split()):raise ValueError('Quote not located for '+rid)
            unique[rid]=dict(unique.get(rid,{}),**x)
    for rid,r in unique.items():
        units=texts(get(r,'cohort_ids','cohort_id','observation_units','observation_periods','cohort_key','population_id','sample_id','sample_key','trial_id','trial_registration','registry_id','observing_run','cohort'))
        day=iso(get(r,'revision_date','release_date','version_date','date','published_on','published','publication_date','year'))
        count=get(r,'count','event_count','n_events','observation_count')
        try:count=int(count) if count is not None and float(count).is_integer() else None
        except (ValueError,TypeError):count=None
        numeric.append(dict(id=rid,work=work_id(r,rid),cohorts=units,date=day,
                            indexed=iso(get(r,'indexed_at','indexed_on','first_seen','added_at','available_date','first_available')),
                            journal_date=iso(get(r,'journal_date','journal_publication_date','published_in_journal')),
                            version=str(get(r,'version','revision') or ''),status=str(get(r,'status','publication_status') or '').lower(),
                            withdrawn=is_true(r.get('withdrawn')) or is_true(r.get('retracted')),metric=get(r,'metric','outcome','endpoint'),value=count,
                            eligibility=get(r,'selection_rule','eligibility_rule','definition','cutoff_rule'),
                            supersedes=texts(get(r,'supersedes_work','updates_work','supersedes')),
                            themes=texts(get(r,'themes','theme','topics')),quote=r.get('quote'),locator=get(r,'locator','source_locator') or f"{r.get('origin')} row {r.get('row')}",
                            source_path=get(r,'source_path','url','path'),conflicting_id=rid in conflict_ids))
    return numeric

def snapshot(records,end):
    families=defaultdict(list);excluded=[];active=[];versions=[]
    for r in records:
        if not r['date'] or r['date']>end or r['conflicting_id']:
            reason='conflicting record ID' if r['conflicting_id'] else 'date unknown' if not r['date'] else 'after cutoff'
            excluded.append(dict(id=r['id'],reason=reason));continue
        if r['indexed'] and r['indexed']>end:
            excluded.append(dict(id=r['id'],reason='already released but outside index at cutoff'));continue
        families[r['work']].append(r)
    for work,group in sorted(families.items()):
        latest=max(r['date'] for r in group);rec=[r for r in group if r['date']==latest]
        if len(rec)!=1:
            excluded.append(dict(work=work,reason='latest revision tied',ids=[r['id'] for r in rec]));continue
        current=rec[0]
        if current['withdrawn'] or current['status'] in ('withdrawn','retracted','excluded'):
            excluded.append(dict(id=current['id'],work=work,reason='latest edition '+(current['status'] or 'withdrawn')));continue
        active.append(current);versions.append(dict(work=work,current=current['id'],history=[r['id'] for r in sorted(group,key=lambda x:x['date']) if r!=current]))
    cohort_map=defaultdict(list);obs_map=defaultdict(list);themes=defaultdict(set);unassigned=[]
    for rec in active:
        for cohort in rec['cohorts']:cohort_map[cohort].append(rec)
        if rec['cohorts'] and rec['metric'] and rec['value'] is not None:
            obs_map[(tuple(sorted(rec['cohorts'])),str(rec['metric']))].append(rec)
        if not rec['themes']:unassigned.append(rec['id'])
        for t in rec['themes']:themes[t].add(rec['work'])
    estimates=[]
    for (cohorts,metric),group in sorted(obs_map.items()):
        replaced={s for x in group for s in x['supersedes']}
        keep=[r for r in group if r['work'] not in replaced and r['id'] not in replaced]
        estimates.append(dict(cohorts=list(cohorts),metric=metric,records=[r['id'] for r in group],active=[r['id'] for r in keep],
                              current_value=keep[0]['value'] if len(keep)==1 else None,rule=keep[0]['eligibility'] if len(keep)==1 else None,
                              status='unique current estimate' if len(keep)==1 else 'competing estimates; no pooling'))
    overlaps=[]
    for i,a in enumerate(active):
        if not a['cohorts']:continue
        for b in active[i+1:]:
            common=set(a['cohorts']) & set(b['cohorts'])
            if common:overlaps.append(dict(reports=[a['id'],b['id']],intersection=sorted(common),
                relation='identical declared unit set' if set(a['cohorts'])==set(b['cohorts']) else 'partial overlap; separate unique components before pooling'))
    return dict(overlaps=overlaps,cutoff=end,
                journal_available_reports=sorted(r['work'] for r in active if r['journal_date'] and r['journal_date']<=end),
                journal_date_unknown=sorted(r['work'] for r in active if not r['journal_date']),
                active_dates={r['work']:{'release':r['date'],'indexed':r['indexed']} for r in active},record_count=sum(map(len,families.values())),report_count=len(active),cohort_count=len(cohort_map),
                active_reports={r['work']:r['id'] for r in active},versions=versions,
                cohorts={c:[r['id'] for r in rs] for c,rs in sorted(cohort_map.items())},
                unknown_cohort=[r['id'] for r in active if not r['cohorts']],excluded=excluded,estimates=estimates,
                themes={t:sorted(ws) for t,ws in sorted(themes.items())},uncoded=unassigned)

def changes(before,after):
    old=before['active_reports'];new=after['active_reports']
    same=set(old)&set(new)
    oldco=set(before['cohorts']);newco=set(after['cohorts'])
    metrics=[]
    prev={(tuple(o['cohorts']),o['metric']):o for o in before['estimates']}
    for a in after['estimates']:
        b=prev.get((tuple(a['cohorts']),a['metric']))
        if not b or b['current_value']==a['current_value'] and b['active']==a['active']:continue
        both=a['current_value'] is not None and b['current_value'] is not None
        diff=a['current_value']-b['current_value'] if both else None
        metrics.append(dict(cohorts=a['cohorts'],metric=a['metric'],before=b['current_value'],after=a['current_value'],reported_delta=diff,
                            comparable_delta=diff if b['rule'] and a['rule']==b['rule'] else None,
                            old_rule=b['rule'],new_rule=a['rule'],old_records=b['active'],new_records=a['active']))
    trend=[]
    for theme in sorted(set(before['themes'])|set(after['themes'])):
        a=set(before['themes'].get(theme,[]));b=set(after['themes'].get(theme,[]))
        if a==b and len(old)==len(new):continue
        a_local=a&same;b_local=b&same
        ca={c for c,recs in before['cohorts'].items() if any(old[w] in recs for w in a)}
        cb={c for c,recs in after['cohorts'].items() if any(new[w] in recs for w in b)}
        trend.append(dict(theme=theme,retained_report_panel={'denominator':len(same),'before':len(a_local),'after':len(b_local)},
                          known_cohorts_with_any_coded_report={'before':[len(ca),len(oldco)],'after':[len(cb),len(newco)]},before=[len(a),len(old)],after=[len(b),len(new)],
                          new_reports=sorted((b-a)-set(old)),reclassified_into=sorted((b-a)&same),
                          reports_leaving=sorted((a-b)-set(new)),reclassified_out=sorted((a-b)&same)))
    return dict(start=before['cutoff'],end=after['cutoff'],
                entered_after_late_indexing=sorted(w for w in set(new)-set(old) if after['active_dates'][w]['release']<=before['cutoff'] and
                                                    (after['active_dates'][w]['indexed'] or '')>before['cutoff']),
                new_works=sorted(set(new)-set(old)),removed_works=sorted(set(old)-set(new)),
                revised_works={w:[old[w],new[w]] for w in sorted(same) if old[w]!=new[w]},
                added_cohorts=sorted(newco-oldco),lost_cohorts=sorted(oldco-newco),metric_revisions=metrics,theme_change=trend)

def claim_coverage(records,latest,claims):
    byid={r['id']:r for r in records};active=set(latest['active_reports'].values())
    result=[]
    for c in claims:
        cited=texts(get(c,'source_ids','record_ids','records'))
        if not cited:continue
        ids=sorted(set(cited)&active);groups=defaultdict(list)
        for rid in ids:
            for k in byid[rid]['cohorts']:groups[k].append(rid)
        result.append(dict(claim_id=get(c,'id','claim_id'),cited_records=cited,active_ids=ids,
                           historical_or_unavailable=sorted(set(cited)-active),
                           unique_active_reports=len({byid[i]['work'] for i in ids}),
                           named_observation_units=sorted(groups),same_observations={k:v for k,v in groups.items() if len(v)>1},
                           unidentified_units=[i for i in ids if not byid[i]['cohorts']]))
    return result


def supplemental(out,ss,ds,records):
    lines=['# Cohort-aware evidence review' if MODE=='review' else '# Trend and coverage accounting','',
           '| Cutoff | Dated records | Active reports | Named observational units | Reports without cohort identity |',
           '|---|---:|---:|---:|---:|']
    for s in ss:
        lines.append(f"| {s['cutoff']} | {s['record_count']} | {s['report_count']} | {s['cohort_count']} | {len(s['unknown_cohort'])} |")
    if ss:
        lines+=['','Journal-only availability (known publication dates): '+', '.join(f"{s['cutoff']}: {len(s['journal_available_reports'])}" for s in ss)+'. An unknown journal date is listed separately in the ledger.']
        lines+=['','## Observational coverage','']
        for unit,ids in ss[-1]['cohorts'].items():lines.append(f"- {unit}: "+', '.join(ids))
        if ss[-1]['unknown_cohort']:lines.append("- Unresolved cohort identity: "+', '.join(ss[-1]['unknown_cohort']))
    lines+=['','## What changed','']
    for d in ds:
        lines.append('### '+d['start']+' to '+d['end'])
        lines.append('')
        for key,label in [('new_works','New reports'),('added_cohorts','Newly covered units'),('lost_cohorts','Units no longer covered'),('revised_works','Revised report versions')]:
            if d[key]:lines.append(f"- {label}: "+', '.join(d[key]))
        for met in d['metric_revisions']:
            lines.append(f"- {met['metric']} for {', '.join(met['cohorts'])}: {met['before']} → {met['after']}. Rules: {met['old_rule']} → {met['new_rule']}. Comparable numerical delta: {met['comparable_delta'] if met['comparable_delta'] is not None else 'unresolved'}.")
        for tr in d['theme_change']:
            p=tr['retained_report_panel']
            lines.append(f"- {tr['theme']}: all reports {tr['before'][0]}/{tr['before'][1]} → {tr['after'][0]}/{tr['after'][1]}; matched reports {p['before']}/{p['denominator']} → {p['after']}/{p['denominator']}.")
        lines.append('')
    lines+=['## Sources and limits','']
    for rec in records:lines.append(f"- {rec['id']} | {rec['locator']} | {rec['source_path'] or 'local packet'}")
    lines+=['','A shared cohort establishes dependence through the same observations; distinct named cohorts still require a design and overlap check. A paper revision or a catalog recoding can change counted evidence without adding observations. Theme shares describe the supplied corpus. Unknown study links and missing publications remain uncertainty.']
    (out/'cohort-report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


MODE='review'


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('input',type=Path);ap.add_argument('--out',type=Path,required=True);ap.add_argument('--crosswalk',type=Path);ap.add_argument('--cutoffs',nargs='*')
    a=ap.parse_args();root=a.input.resolve();case=next((root/p for p in ('case.json','input.json') if (root/p).exists()),None)
    spec=json.loads(case.read_text()) if case else {};records=collect(root,spec,a.crosswalk)
    cuts=a.cutoffs or texts(get(spec,'cutoffs','snapshot_dates','as_of','cutoff')) or [max((r['date'] for r in records if r['date']),default=date.today().isoformat())]
    ends=sorted({iso(v) for v in cuts if iso(v)})
    ss=[snapshot(records,end) for end in ends];ds=[changes(x,y) for x,y in zip(ss,ss[1:])]
    a.out.mkdir(parents=True,exist_ok=True)
    coverage=claim_coverage(records,ss[-1],spec.get('claims',[])) if ss else []
    dump(a.out/'cohort-ledger.json',dict(case_id=spec.get('case_id'),records=records,snapshots=ss,changes=ds,claim_coverage=coverage))
    with (a.out/'cohort-crosswalk.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f);w.writerow(['record','work','release','cohort','outcome','selection rule','value','locator','source'])
        for r in records:w.writerow([r['id'],r['work'],r['date'],'; '.join(r['cohorts']),r['metric'],r['eligibility'],r['value'],r['locator'],r['source_path']])
    supplemental(a.out,ss,ds,records)
    if coverage:
        with (a.out/"cohort-report.md").open("a",encoding="utf-8") as f:
            for c in coverage:f.write(f"\nClaim {c['claim_id']}: {c['unique_active_reports']} active reports, {len(c['named_observation_units'])} named observational units. Shared units: {c['same_observations']}.\n")
    print(json.dumps({'records':len(records),'cutoffs':[{'date':s['cutoff'],'known_records':s['record_count'],'active_reports':s['report_count'],
                      'observed_cohorts':s['cohort_count'],'unknown_cohort':s['unknown_cohort']} for s in ss],
                      'coverage_note':'Explicit cohort metadata available.' if any(r['cohorts'] for r in records) else 'No mapped cohort IDs found. Read the supplied studies; zero mappings do not establish absence of evidence.',
                      'artifacts':['cohort-ledger.json','cohort-crosswalk.csv','cohort-report.md']},ensure_ascii=False))
if __name__=='__main__':main()
