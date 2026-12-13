"""Build and export a paper talk from a plan, with source and timing records in one pass."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(os.environ.get('SLIDE_WORK','/app/work'))
OUT = Path(os.environ.get('SLIDE_OUT','/app/output'))


def call(tool, *arguments):
    command = [sys.executable, str(HERE/tool), *map(str,arguments)]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log = WORK / (tool.replace('.py','.log'))
    log.write_text(result.stdout, encoding='utf-8')
    if result.returncode:
        raise RuntimeError(result.stdout[-1800:])
    return result.stdout


def resolve(path, roots):
    p = Path(path)
    if p.is_absolute():
        return str(p)
    return str(next((root/p for root in roots if (root/p).is_file()), roots[0]/p))


def output_filename(case, suffix, default):
    structured = case.get('output_contract',{})
    choices=[]
    if isinstance(structured,dict):
        for item in structured.values():
            if isinstance(item,dict):
                item=item.get('value') or item.get('path') or item.get('filename')
            if isinstance(item,str) and item.lower().endswith(suffix) and not any(ch.isspace() for ch in item):
                choices.append(Path(item).name)
    return choices[0] if len(set(choices))==1 else default


def resolve_assets(plan, case_path):
    from paper_chart import table_for_label
    import csv
    material = case_path.parent
    summary = json.loads((WORK/'case_summary.json').read_text())
    figures = json.loads((WORK/'paper/captions.json').read_text()) if (WORK/'paper/captions.json').exists() else []
    indexed = {x['label']:x for x in figures}
    if not plan.get('template'):
        candidates = summary['templates'] or summary['starting_or_other_decks']
        if len(candidates)==1:
            plan['template']=candidates[0]
    if plan.get('template'):
        plan['template']=resolve(plan['template'],[material,WORK])
    for n,spec in enumerate(plan['slides'],1):
        if isinstance(spec.get('sources'),str):
            spec['sources']=[spec['sources']]
        for figure in spec.get('figures') or ([spec['figure']] if spec.get('figure') else []):
            tag=figure.get('label')
            if tag and not figure.get('path'):
                entry=indexed.get(tag,{})
                if not entry.get('image'):
                    raise ValueError(f'Slide {n} needs a supported figure crop for {tag}. Use a source-grounded statement if unavailable.')
                figure['path']=entry['image']
                figure.setdefault('page',entry['page'])
            if figure.get('path'):
                figure['path']=resolve(figure['path'],[WORK/'paper/figs',material,WORK])
        if spec.get('chart',{}).get('csv'):
            chart=spec['chart']
            chart['csv']=resolve(chart['csv'],[material,WORK,WORK/'paper/tables'])
        tbl=spec.get('table')
        if tbl and not tbl.get('rows'):
            path = table_for_label(tbl.get('label'),WORK/'paper')
            if tbl.get('csv'):
                path=Path(resolve(tbl['csv'],[material,WORK,WORK/'paper/tables']))
            if not path:
                raise ValueError(f"Slide {n} needs table header and rows or an identified CSV.")
            with path.open(newline='',encoding='utf-8-sig') as f:
                data=list(csv.reader(f))
            tbl.update(header=data[0],rows=data[1:])
        if 'source' in spec and not spec.get('sources'):
            spec['sources']=[spec['source']]
        notes = spec.get('notes', '').strip()
        references = spec.get('sources') or []
        # Keep the same paper anchors available even when a presenter exports the notes alone.
        if notes and references:
            same = lambda value: re.sub(r'\s+', ' ', value).casefold()
            missing = [ref for ref in references if isinstance(ref, str) and same(ref) not in same(notes)]
            if missing:
                zh = str(plan.get('language','')).lower().startswith(('zh','chinese','中'))
                prefix = '资料来源：' if zh else 'Source — '
                spec['notes'] = notes + '\n\n' + prefix + ' · '.join(missing)


def publish(case_path, plan_path):
    case=json.loads(case_path.read_text(encoding='utf-8'))
    plan=json.loads(plan_path.read_text(encoding='utf-8'))
    if not plan.get('slides'):
        raise ValueError('A slide plan needs a nonempty slides array.')
    if not (WORK/'case_summary.json').is_file():
        call('inspect_case.py',case_path)
    resolve_assets(plan,case_path)
    deck_name=Path(plan.get('output') or output_filename(case,'.pptx','presentation.pptx')).name
    if not deck_name.lower().endswith('.pptx'):
        raise ValueError('Choose a .pptx deck filename.')
    plan['output']=str(OUT/deck_name)
    normalized=WORK/'resolved_plan.json'
    normalized.write_text(json.dumps(plan,indent=2,ensure_ascii=False),encoding='utf-8')
    (WORK/'check_report.json').unlink(missing_ok=True)
    call('build_deck.py',normalized)
    print(f'Saved {deck_name} with {len(plan["slides"])} native slides.',flush=True)
    # Save a useful partial record even if an external converter later stalls.
    call('finalize.py','--case',case_path,'--plan',normalized,'--status','partial')
    check=call('check_deck.py','--plan',normalized,'--pptx',plan['output'])
    audit=call('audit_claims.py','--plan',normalized,'--max','1')
    call('finalize.py','--case',case_path,'--plan',normalized)
    latest=OUT/'result.json'
    result = json.loads(latest.read_text(encoding='utf-8'))
    pdf=Path(plan['output']).with_suffix('.pdf')
    requested=Path(plan.get('pdf') or output_filename(case,'.pdf',pdf.name)).name
    if pdf.is_file() and requested!=pdf.name:
        if not requested.lower().endswith('.pdf'):
            raise ValueError('Choose a .pdf preview filename.')
        shutil.copyfile(pdf,OUT/requested)
        result['deliverables']['requested_pdf']=str(OUT/requested)
        contract = case.get('output_contract')
        if isinstance(contract,dict):
            for key,value in contract.items():
                if isinstance(value,str) and Path(value).name==requested:
                    result[key]=requested
    if isinstance(plan.get('case_fields'),dict):
        for key,val in plan['case_fields'].items():
            if key not in ('case_id','status','deliverables'):
                result[key]=val
    latest.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(check.splitlines()[0], flush=True)
    for line in [r for r in check.splitlines() if r.startswith(('FAIL','WARN'))][:8]:
        print(line[:210])
    print('Claim evidence from the cited pages (read for meaning):')
    print(audit[:2750])
    print('Saved:',', '.join(sorted(x.name for x in OUT.iterdir() if x.is_file())))
    print('Case status:',result.get('status'),'  Full reports:',WORK/'check_report.json',WORK/'claim_audit.json')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('plan',type=Path)
    ap.add_argument('--case',type=Path,default=Path('/input/case.json'))
    args=ap.parse_args()
    WORK.mkdir(parents=True,exist_ok=True)
    OUT.mkdir(parents=True,exist_ok=True)
    publish(args.case.resolve(),args.plan.resolve())


if __name__=='__main__':
    main()
