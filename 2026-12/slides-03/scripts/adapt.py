"""Inspect a populated template and apply a slide-by-slide editorial manifest in place."""
import argparse
import csv
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.text import MSO_AUTO_SIZE, MSO_ANCHOR
from pptx.oxml.ns import qn
from keyed_chart import replace_keyed
from layout_author import fresh_sequence, fill_layout
from delivery_contract import output_names


def shape(slide, name):
    hits = [s for s in slide.shapes if s.name == name]
    if len(hits) != 1:
        raise ValueError(f"Expected exactly one named shape {name!r}, found {len(hits)}.")
    return hits[0]


def notes(slide):
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
        return slide.notes_slide.notes_text_frame.text
    return ''


def inspect(folder):
    case=json.loads((folder/'case.json').read_text())
    print("TASK",json.dumps(case,ensure_ascii=False)[:7500])
    print("OUTPUT PATHS",output_names(case,{}))
    for deckpath in sorted(folder.rglob('*.pptx')):
        deck = Presentation(deckpath)
        print(f"\n{deckpath.relative_to(folder)} ({len(deck.slides)} slides)")
        print("  Available layouts: "+", ".join(layout.name for master in deck.slide_masters for layout in master.slide_layouts))
        for i, slide in enumerate(deck.slides, 1):
            print(f" {i} [{slide.slide_layout.name}] notes={notes(slide)[:400]!r}")
            for sh in slide.shapes:
                if sh.has_chart:
                    detail = "chart " + str([s.name for s in sh.chart.series])
                elif sh.has_text_frame:
                    detail = repr(sh.text[:140])
                else:
                    detail = str(sh.shape_type)
                print(f"   {sh.name!r}: {detail}")
    for file in sorted(folder.rglob('*')):
        if file.suffix.lower() in ('.csv','.md','.txt') and file.name != 'task.md':
            print(f"\n{file.relative_to(folder)}\n{file.read_text(encoding='utf-8-sig',errors='replace')[:3600]}")


def correct_text_geometry(sh, slide, prs):
    if not sh.has_text_frame:
        return []
    actions=[]
    if sh.width<=0 or sh.height<=0:
        # Setting only x/y/width on an inherited PowerPoint placeholder can leave cy=0.
        # Recover a useful box bounded by the next actual content region.
        later=[s.top for s in slide.shapes if s.shape_id!=sh.shape_id and s.top>sh.top and
               s.left<sh.left+max(sh.width,1) and s.left+s.width>sh.left]
        available=max(1, (min(later) if later else prs.slide_height)-sh.top-round(.06*914400))
        inherited=None
        if sh.is_placeholder:
            inherited=next((item for item in slide.slide_layout.placeholders
                            if item.placeholder_format.idx==sh.placeholder_format.idx),None)
        if sh.width<=0:
            sh.width=min(prs.slide_width-sh.left, inherited.width if inherited and inherited.width else prs.slide_width-sh.left)
        if sh.height<=0:
            fallback=round((1.2 if sh==slide.shapes.title else 1.8)*914400)
            sh.height=min(available, inherited.height if inherited and inherited.height else fallback)
        sh.text_frame.vertical_anchor=MSO_ANCHOR.TOP
        actions.append('recovered nonpositive text-frame extent')
    if sh.text_frame.word_wrap is False:
        sh.text_frame.word_wrap=True
        actions.append('wrapped replacement text inside original frame')
    if sh.text_frame.auto_size==MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT:
        sh.text_frame.auto_size=MSO_AUTO_SIZE.NONE
        actions.append('locked frame to template geometry')
    return actions


def fill(sh, value):
    if not sh.has_text_frame:
        raise ValueError(f"{sh.name} has no text frame")
    paras=sh.text_frame.paragraphs
    styles=[]
    for par in paras:
        if len({str(r._r.rPr.xml) if r._r.rPr is not None else '' for r in par.runs})>1:
            raise ValueError(f'{sh.name}: mixed formatting; use a smaller named slot or targeted run editing.')
        rp=par.runs[0]._r.rPr if par.runs else None
        styles.append((deepcopy(par._p.pPr),deepcopy(rp)))
    sh.text_frame.clear()
    for i,line in enumerate(value.split('\n')):
        par=sh.text_frame.paragraphs[0] if i==0 else sh.text_frame.add_paragraph()
        pp,rp=styles[min(i,len(styles)-1)]
        if pp is not None:
            if par._p.pPr is not None:par._p.remove(par._p.pPr)
            par._p.insert(0,deepcopy(pp))
        run=par.add_run()
        if rp is not None:run._r.insert(0,deepcopy(rp))
        run.text=line


def apply_chart(sh, path, series_styles=None):
    c=sh.chart
    types={XL_CHART_TYPE.COLUMN_CLUSTERED, XL_CHART_TYPE.BAR_CLUSTERED, XL_CHART_TYPE.LINE}
    if len(c.plots)!=1 or c.chart_type not in types:
        raise ValueError('Use the specialized source route for a noncategorical or combined plot.')
    with path.open(encoding='utf-8-sig', newline='') as f:rows=list(csv.reader(f))
    if len(rows)<2 or len(rows[0])<2:raise ValueError('Expected a category column and named series.')
    names=rows[0][1:]
    if any(len(row)!=len(names)+1 for row in rows[1:]):raise ValueError('Ragged CSV data')
    cats=[r[0] for r in rows[1:]]
    if len(set(cats))!=len(cats):raise ValueError('Categories must be unique.')
    data=CategoryChartData();data.categories=cats
    for j,n in enumerate(names,1):data.add_series(n,[float(row[j]) if row[j].strip() else None for row in rows[1:]])
    replace_keyed(c,data,names,cats,series_styles)


def apply_image(slide, sh, path):
    from PIL import Image
    with Image.open(path) as im:w,h=im.size
    scale=min(sh.width/w,sh.height/h)
    pw,ph=round(scale*w),round(scale*h)
    pic=slide.shapes.add_picture(str(path),sh.left+(sh.width-pw)//2,sh.top+(sh.height-ph)//2,pw,ph)
    pic.name=sh.name
    sh._element.addprevious(pic._element)
    sh._element.getparent().remove(sh._element)


def build(folder, output, plan):
    case=json.loads((folder/'case.json').read_text())
    filenames=output_names(case,plan)
    template=plan.get('template') or case.get('template')
    if not isinstance(template,str):raise ValueError('Specify the template filename found during inspection.')
    prs=Presentation(folder/template)
    src=Presentation(folder/plan['source_deck']) if plan.get('source_deck') else None
    sequence=plan['slides']
    if not sequence:raise ValueError('No slides in the editorial manifest.')
    ordered=case.get('template_constraints',{}).get('ordered_layouts',[])
    layout_mode=plan.get('mode')=='layouts' or any(entry.get('layout') for entry in sequence)
    if not layout_mode and ordered and [s.slide_layout.name for s in prs.slides]!=ordered:
        layout_mode=True
    if layout_mode:fresh_sequence(prs,sequence,ordered)
    elif len(sequence)!=len(prs.slides):raise ValueError('Use mode=layouts and supply a layout name per slide for a new slide sequence.')
    refs=[]
    for i,(slide,entry) in enumerate(zip(prs.slides,sequence),1):
        geometry={}
        if layout_mode:fill_layout(prs,slide,entry,folder)
        for name,text in entry.get('text',{}).items():
            target_shape=shape(slide,name)
            changes=correct_text_geometry(target_shape,slide,prs)
            if changes:geometry[name]=changes
            fill(target_shape,text)
        for name,spec in entry.get('charts',{}).items():
            if isinstance(spec,str):spec={'csv':spec}
            apply_chart(shape(slide,name),folder/spec['csv'],spec.get('series_styles'))
        for name,img in entry.get('images',{}).items():apply_image(slide,shape(slide,name),folder/img)
        note=entry.get('notes','')
        anchor=entry.get('copy_notes_from')
        if anchor is not None:
            if src is None or not 1<=anchor<=len(src.slides):raise ValueError('Unknown source slide for notes')
            text=notes(src.slides[anchor-1])
            if text:note=text+('\n'+note if note else '')
        if note:
            frame=slide.notes_slide.notes_text_frame
            if frame is None:raise ValueError('Template notes master lacks a body placeholder.')
            for line in note.splitlines():
                par=frame.add_paragraph() if frame.text else frame.paragraphs[0]
                par.text=line
        source=entry.get('sources',entry.get('source'))
        if not isinstance(source,(str,list)) or not source:raise ValueError(f'Missing source for slide {i}')
        locators=[source] if isinstance(source,str) else source
        refs.append({'slide':i,'claim':entry['claim'],'source':source,'sources':locators,'layout':slide.slide_layout.name,
                     'operations':{'geometry':geometry,'text':list(entry.get('text',{})), 'charts':entry.get('charts',{}), 'images':entry.get('images',{})}})
    output.mkdir(exist_ok=True,parents=True)
    target=output/filenames['pptx']
    pdf=output/filenames['pdf']
    result_path=output/filenames['result']
    for path in (target,pdf,result_path):path.parent.mkdir(parents=True,exist_ok=True)
    prs.save(target)
    result={**plan.get('contract_fields',{}),'case_id':case['case_id'],'status':'partial',
            'slides':refs,'evidence_map':[{'slide':row['slide'],'sources':row['sources']} for row in refs],
            'changes':plan.get('changes') or [f"Created slide {row['slide']} on {row['layout']}: {row['claim']}" if layout_mode
                     else f"Updated slide {row['slide']}: {row['claim']}" for row in refs],
            'artifacts':[filenames['pptx']],'render_record':{'renderer':None,'outcome':'pending'},
            'uncertainties':plan.get('uncertainties',[])}
    def checkpoint():result_path.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
    checkpoint()
    binary=shutil.which('soffice') or shutil.which('libreoffice')
    try:
        if not binary:raise RuntimeError('No LibreOffice executable.')
        with tempfile.TemporaryDirectory() as tmp:
            profile=(Path(tmp)/'profile').as_uri()
            render=Path(tmp)/'render';render.mkdir()
            cp=subprocess.run([binary,'-env:UserInstallation='+profile,'--headless','--convert-to','pdf',
                               '--outdir',str(render),str(target.resolve())],capture_output=True,text=True,timeout=45)
            if cp.returncode!=0 or not (render/(target.stem+'.pdf')).exists():raise RuntimeError(cp.stderr[-500:] or 'No output PDF')
            shutil.copyfile(render/(target.stem+'.pdf'),pdf)
        result['artifacts'].append(filenames['pdf'])
        result['status']=plan.get('status','complete')
        result['render_record']={'renderer':'LibreOffice','outcome':'rendered','file':filenames['pdf'],'slide_count':len(refs)}
    except (RuntimeError,subprocess.TimeoutExpired) as exc:
        result['render_record']={'renderer':binary,'outcome':str(exc)}
    if result['render_record']['outcome']=='rendered':
        if shutil.which('pdftohtml'):
            try:
                from render_fit import fit
                titles={i:entry['short_title'] for i,entry in enumerate(sequence,1) if entry.get('short_title')}
                geometry=fit(target,pdf,already_rendered=True,short_titles=titles)
                (output/'title_fit.json').write_text(json.dumps(geometry,ensure_ascii=False,indent=2)+'\n')
                result['artifacts'].append('title_fit.json')
                result['render_record']['title_fit']=geometry['outcome']
                if geometry['outcome']!='clear':
                    result['status']='partial'
                    result['uncertainties'].append('Check the unresolved title locations in title_fit.json.')
            except (RuntimeError,ValueError, OSError,subprocess.SubprocessError) as exc:
                result['status']='partial'
                result['render_record']['title_fit']=str(exc)
        else:
            result['render_record']['title_fit']='not measured: Poppler pdftohtml unavailable'
    checkpoint()
    print(json.dumps({'status':result['status'],'slides':len(refs),'artifacts':result['artifacts']}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['inspect','build'])
    parser.add_argument('--input',type=Path,default=Path('/input'))
    parser.add_argument('--out',type=Path,default=Path('/app/output'))
    parser.add_argument('--plan',type=Path,default=Path('/app/work/adapt.json'))
    a=parser.parse_args()
    if a.action=='inspect':inspect(a.input)
    else:build(a.input,a.out,json.loads(a.plan.read_text()))
