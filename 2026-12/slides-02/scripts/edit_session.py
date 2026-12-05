"""Inspect an existing Office presentation, or finish a selective edit with real artifacts."""
import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from pptx import Presentation


def dump(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def chart_values(chart):
    series=[]
    for s in chart.series:
        try:
            values=list(s.values)
        except (ValueError, AttributeError):
            values=None
        series.append({'name':s.name,'values':values})
    try:
        labels=[str(c.label) for c in chart.plots[0].categories]
    except (ValueError,AttributeError):
        labels=[]
    return {'chart_type':str(chart.chart_type),'categories':labels,'series':series}


def objects(slide):
    items=[]
    for shape in slide.shapes:
        row={'id':shape.shape_id,'name':shape.name,'geometry':[shape.left,shape.top,shape.width,shape.height]}
        if shape.has_text_frame: row['text']=shape.text
        if shape.has_table: row['cells']=[[cell.text for cell in r.cells] for r in shape.table.rows]
        if shape.has_chart: row['chart']=chart_values(shape.chart)
        if hasattr(shape,'image'): row['image_digest']=digest(shape.image.blob)
        items.append(row)
    return items


def read_slides(deck):
    return [{'slide':i,'layout':s.slide_layout.name,'objects':objects(s),
             'notes':s.notes_slide.notes_text_frame.text if s.has_notes_slide else ''}
            for i,s in enumerate(deck.slides,1)]


def render(deck,out):
    executable=shutil.which('soffice') or shutil.which('libreoffice')
    if not executable: return None, [], 'No LibreOffice executable available.'
    target=out/(deck.stem+'.pdf')
    with tempfile.TemporaryDirectory() as td:
        result=subprocess.run([executable,'-env:UserInstallation='+Path(td).resolve().as_uri(),'--headless','--convert-to','pdf','--outdir',str(out),str(deck)],capture_output=True,timeout=100)
    if result.returncode or not target.exists(): return None, [], 'PDF export failed: '+result.stderr.decode(errors='replace')[-250:]
    previews=out/'previews';previews.mkdir(exist_ok=True)
    converter=shutil.which('pdftoppm')
    if converter:
        rendered=subprocess.run([converter,'-png','-r','92',str(target),str(previews/'slide')],capture_output=True,timeout=80)
        if not rendered.returncode:
            return target,sorted(previews.glob('slide-*.png')),None
    return target,[],'Preview renderer unavailable or failed.'


def finish(case_file,base,edited,receipt,out):
    if base.resolve()==edited.resolve():
        raise ValueError('Keep the unmodified starting presentation for comparison.')
    case=json.loads(case_file.read_text(encoding='utf-8'))
    receipts=json.loads(receipt.read_text(encoding='utf-8'))
    if isinstance(receipts,dict): receipts=[receipts]
    sources={}
    for row in receipts:
        index=row['slide']
        if type(index) is not int or index<1 or not row.get('source'):
            raise ValueError('Every receipt needs a one-based slide number and actual source.')
        sources.setdefault(index,[]).append(row)
    original,updated=Presentation(base),Presentation(edited)
    before,after=read_slides(original),read_slides(updated)
    issues=[];records=[];changes=[]
    if len(before)!=len(after): issues.append('Slide count changed during selective editing.')
    if (original.slide_width,original.slide_height)!=(updated.slide_width,updated.slide_height): issues.append('Slide dimensions changed.')
    out.mkdir(parents=True,exist_ok=True)
    ppt=out/'presentation.pptx'
    if edited.resolve()!=ppt.resolve():shutil.copyfile(edited,ppt)
    versions=out/'versions';versions.mkdir(exist_ok=True)
    shutil.copyfile(base,versions/'original.pptx')
    for old,new in zip(before,after):
        i=new['slide'];source_rows=sources.get(i,[])
        prior={o['id']:o for o in old['objects']};current={o['id']:o for o in new['objects']}
        changed=[(current.get(idx) or prior[idx])['name'] for idx in sorted(prior.keys()|current.keys()) if prior.get(idx)!=current.get(idx)]
        notes_changed=old['notes']!=new['notes']
        style_change=(original.slides[i-1]._element.xml!=updated.slides[i-1]._element.xml)
        if not source_rows and (changed or notes_changed or style_change):
            issues.append(f'Unrequested page {i} changed; inspect before delivery.')
        locators=[str(row['source']) + (f" ({row['csv']})" if row.get('csv') and row['csv'] not in str(row['source']) else '') for row in source_rows]
        if not locators:locators=[f'{base.name}, slide {i}']
        title=next((o['text'].splitlines()[0] for o in new['objects'] if o.get('text','').strip()),'')
        records.append({'slide':i,'title':title,'layout':new['layout'],'sources':locators,'speaker_notes':new['notes'],
                        'changed_shapes':changed,'notes_changed':notes_changed})
        if source_rows:
            changes.append({'slide':i,'changed_shapes':changed,'notes_changed':notes_changed,'source_records':source_rows})
    if any(i>len(after) for i in sources):issues.append('A receipt names a slide outside the edited presentation.')
    try:
        pdf,pngs,error=render(ppt,out)
    except (subprocess.TimeoutExpired,OSError) as exc:
        pdf,pngs,error=None,[],str(exc)
    if error:issues.append(error)
    if pngs and len(pngs)!=len(after):issues.append('Rendered page count differs from the native deck.')
    with (out/'content-map.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.writer(f);w.writerow(['slide','title','layout','sources','changed_shapes','notes_changed'])
        for row in records:w.writerow([row['slide'],row['title'],row['layout'],' | '.join(row['sources']),', '.join(row['changed_shapes']),row['notes_changed']])
    dump(out/'changes.json',changes)
    dump(out/'edit-receipt.json',receipts)
    result={'case_id':case['case_id'],'status':'partial' if issues else 'complete',
            'editable_source':{'path':ppt.name,'base':base.name,'slides':len(after),'original_version':'versions/original.pptx'},
            'export_artifact':{'pdf':pdf.name if pdf else None,'previews':[str(p.relative_to(out)) for p in pngs]},
            'content_map':records,'compliance_checks':{'actual_slide_count':len(after),'requested_page_receipts':sorted(sources),'issues':issues},
            'exceptions':issues,'uncertainty':[],'change_log':changes}
    fields=case.get('output_contract',[])
    for key in fields:
        if key not in result:result[key]=None;issues.append('Complete case-specific output field: '+key)
    if issues:result['status']='partial'
    dump(out/'result.json',result)
    print(json.dumps({'status':result['status'],'slides':len(after),'changes':[(r['slide'],r['changed_shapes']) for r in changes],
                      'previews':len(pngs),'issues':issues},ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest='mode',required=True)
    view=cmds.add_parser('inspect');view.add_argument('deck',type=Path);view.add_argument('--slide',type=int)
    done=cmds.add_parser('finish')
    for key in ('case','base','edited','receipt'):done.add_argument(key,type=Path)
    done.add_argument('--out',type=Path,default=Path('/app/output'))
    args=parser.parse_args()
    if args.mode=='inspect':
        for row in read_slides(Presentation(args.deck)):
            if args.slide in (None,row['slide']):
                print(json.dumps(row,ensure_ascii=False)[:7500])
    else:
        finish(args.case,args.base,args.edited,args.receipt,args.out)
if __name__=='__main__':
    main()
