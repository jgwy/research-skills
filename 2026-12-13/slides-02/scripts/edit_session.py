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
from scatter_export import prepare_export, inspect_pdf
from linked_data import linked_data
from category_axis import axis_state, assess_axes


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
        snapshot={'name':s.name,'values':values}
        xval=s._element.find('{http://schemas.openxmlformats.org/drawingml/2006/chart}xVal')
        if xval is not None:
            snapshot['x_values']=[xval.pt_v(i) for i in range(xval.ptCount_val)]
        series.append(snapshot)
    try:
        labels=[str(c.label) for c in chart.plots[0].categories]
    except (ValueError,AttributeError):
        labels=[]
    return {'chart_type':str(chart.chart_type),'categories':labels,'series':series,'value_axis':axis_state(chart)}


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


def render(deck,out,pdf_name=None):
    executable=shutil.which('soffice') or shutil.which('libreoffice')
    if not executable: return None, [], 'No LibreOffice executable available.'
    target=out/(pdf_name or deck.stem+'.pdf')
    with tempfile.TemporaryDirectory() as td:
        temp=Path(td).resolve()
        source=temp/deck.name
        prepare_export(deck,source)
        result=subprocess.run([executable,'-env:UserInstallation='+(temp/'profile').as_uri(),'--headless','--convert-to','pdf','--outdir',str(temp),str(source)],capture_output=True,timeout=100)
        exported=source.with_suffix('.pdf')
        if result.returncode or not exported.exists(): return None, [], 'PDF export failed: '+result.stderr.decode(errors='replace')[-250:]
        shutil.copyfile(exported,target)
    previews=out/'previews';previews.mkdir(exist_ok=True)
    converter=shutil.which('pdftoppm')
    if converter:
        rendered=subprocess.run([converter,'-png','-r','92',str(target),str(previews/'slide')],capture_output=True,timeout=80)
        if not rendered.returncode:
            return target,sorted(previews.glob('slide-*.png')),None
    return target,[],'Preview renderer unavailable or failed.'


def finish(case_file,base,edited,receipt,out,names=None,extra_fields=None,structure=None):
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
    if structure:
        origins=structure['origins']
        if [slide.slide_id for slide in updated.slides]!=structure['final_ids']:
            raise ValueError('The saved presentation did not retain the requested native slide identities.')
    else:
        origins=[i if i<=len(before) else None for i in range(1,len(after)+1)]
        if len(before)!=len(after):issues.append('Slide count changed during selective editing.')
    if (original.slide_width,original.slide_height)!=(updated.slide_width,updated.slide_height): issues.append('Slide dimensions changed.')
    out.mkdir(parents=True,exist_ok=True)
    names=names or {'deck':'presentation.pptx','pdf':'presentation.pdf'}
    ppt=out/names['deck']
    if edited.resolve()!=ppt.resolve():shutil.copyfile(edited,ppt)
    versions=out/'versions';versions.mkdir(exist_ok=True)
    shutil.copyfile(base,versions/'original.pptx')
    for origin,new in zip(origins,after):
        old=before[origin-1] if origin else {'objects':[],'notes':''}
        i=new['slide'];source_rows=sources.get(i,[])
        prior={o['id']:o for o in old['objects']};current={o['id']:o for o in new['objects']}
        changed=[(current.get(idx) or prior[idx])['name'] for idx in sorted(prior.keys()|current.keys()) if prior.get(idx)!=current.get(idx)]
        notes_changed=old['notes']!=new['notes']
        style_change=origin is None or original.slides[origin-1]._element.xml!=updated.slides[i-1]._element.xml
        if not source_rows and (changed or notes_changed or style_change):
            issues.append(f'Unrequested page {i} changed; inspect before delivery.')
        locators=[str(row['source']) + (f" ({row['csv']})" if row.get('csv') and row['csv'] not in str(row['source']) else '') for row in source_rows]
        if not locators and origin:locators=[f'{base.name}, slide {origin}']
        locators=list(dict.fromkeys(locators))
        texts=[o for o in new['objects'] if o.get('text','').strip()]
        title=next((o['text'] for o in texts if o['name'].lower().split(' ')[0] in ('title','heading')),texts[0]['text'] if texts else '')
        heading=updated.slides[i-1].shapes.title
        title=' '.join((heading.text if heading is not None and heading.text else title).splitlines())
        records.append({'slide':i,'original_slide':origin,'title':title,'layout':new['layout'],'sources':locators,'speaker_notes':new['notes'],
                        'changed_shapes':changed,'notes_changed':notes_changed})
        if source_rows or origin!=i:
            operation='inserted' if origin is None else 'moved' if origin!=i else 'edited'
            changes.append({'slide':i,'original_slide':origin,'operation':operation,'changed_shapes':changed,
                            'notes_changed':notes_changed,'source_records':source_rows})
    for n in (structure or {}).get('removed',[]):
        changes.append({'slide':None,'original_slide':n,'operation':'removed','changed_shapes':[],
                        'original_source':f'{base.name}, slide {n}'})
    if any(i>len(after) for i in sources):issues.append('A receipt names a slide outside the edited presentation.')
    try:
        pdf,pngs,error=render(ppt,out,names["pdf"])
    except (subprocess.TimeoutExpired,OSError) as exc:
        pdf,pngs,error=None,[],str(exc)
    if error:issues.append(error)
    xy_report=inspect_pdf(ppt,pdf) if pdf else []
    for row in xy_report:
        if row.get('status')=='incomplete':
            issues.append(f"Rendered XY markers missing on slide {row['page']} ({row['chart']}); inspect the PDF.")
    if pngs and len(pngs)!=len(after):issues.append('Rendered page count differs from the native deck.')
    category_checks=assess_axes(updated,pdf,set(sources))
    for check in category_checks:
        if check['scale']=='clipped' or check['projection']=='mismatch':
            issues.append(f"Slide {check['page']}, {check['chart']}: review the category data range and displayed column heights.")
    chart_sources=linked_data(updated)
    for chart in chart_sources:
        if chart['status']=='conflict':
            issues.append(f"Slide {chart['page']}: {chart['chart']} disagrees with its linked workbook.")
    with (out/'content-map.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.writer(f)
        w.writerow(['slide','title','layout','sources','changed_shapes','notes_changed']+(['original_slide'] if structure else []))
        for row in records:w.writerow([row['slide'],row['title'],row['layout'],' | '.join(row['sources']),', '.join(row['changed_shapes']),row['notes_changed']]+([row['original_slide']] if structure else []))
    dump(out/'changes.json',changes)
    dump(out/'edit-receipt.json',receipts)
    result={'case_id':case['case_id'],'status':'partial' if issues else 'complete',
            'editable_source':{'path':ppt.name,'base':base.name,'slides':len(after),'original_version':'versions/original.pptx'},
            'export_artifact':{'pdf':pdf.name if pdf else None,'previews':[str(p.relative_to(out)) for p in pngs]},
            'content_map':records,'compliance_checks':{'actual_slide_count':len(after),'requested_page_receipts':sorted(sources),'rendered_scatter_charts':xy_report,'category_axes':category_checks,'linked_chart_sources':chart_sources,'issues':issues},
            'exceptions':issues,'uncertainty':[],'change_log':changes}
    if structure:
        result['page_history']=structure
        result['compliance_checks']['protected_originals'] = structure['protected']
        dump(out/'page-history.json',structure)
    fields=case.get('output_contract',{})
    aliases={'deck':ppt.name,'presentation':ppt.name,'pptx':ppt.name,'pdf':pdf.name if pdf else None,
             'render':pdf.name if pdf else None,'preview':pdf.name if pdf else None,
             'evidence_map':records,'slides':records,'changes':changes,'sources':records,
             'artifacts':[p.name for p in (ppt,pdf) if p], 'uncertainties':result['uncertainty']}
    for entry in fields:
        key=entry.get('name') or entry.get('key') if isinstance(entry,dict) else entry
        if not isinstance(key,str) or key in result:
            continue
        if key in (extra_fields or {}):
            result[key]=extra_fields[key]
        elif key in aliases:
            result[key]=aliases[key]
        else:
            result[key]=None
            issues.append('Complete case-specific output field: '+key)
    if issues:result['status']='partial'
    dump(out/'result.json',result)
    print(json.dumps({'status':result['status'],'slides':len(after),'changes':[(r['slide'],r['changed_shapes']) for r in changes],
                      'previews':len(pngs),'category_axes':category_checks,'issues':issues},ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest='mode',required=True)
    view=cmds.add_parser('inspect');view.add_argument('deck',type=Path);view.add_argument('--slide',type=int);view.add_argument('--layouts',action='store_true')
    done=cmds.add_parser('finish')
    for key in ('case','base','edited','receipt'):done.add_argument(key,type=Path)
    done.add_argument('--out',type=Path,default=Path('/app/output'))
    args=parser.parse_args()
    if args.mode=='inspect':
        deck=Presentation(args.deck)
        if args.layouts:
            print(json.dumps({'layouts':[layout.name for master in deck.slide_masters for layout in master.slide_layouts]},ensure_ascii=False))
        for row in read_slides(deck):
            if args.slide in (None,row['slide']):
                print(json.dumps(row,ensure_ascii=False)[:7500])
    else:
        finish(args.case,args.base,args.edited,args.receipt,args.out)
if __name__=='__main__':
    main()
