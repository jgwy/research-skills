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
from native_frames import bounds, picture, table
from edit_existing import edit_sequence, chart_metadata, inspect_edit
from category_axis import category_labels
from source_columns import display_aliases
from master_layout import describe, identity, imprint, select_master
from layout_author import fresh_sequence
from slot_author import slots, fill_layout
from handoff import record_source, previews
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
        for master in deck.slide_masters:
            print(f"  Master {identity(master)!r} {master.part.partname}: fixed text={imprint(master)!r}")
            for layout in master.slide_layouts:
                print(f"    {layout.name!r}: {layout.part.partname} | [index, type, name, x/y/w/h inches] {slots(layout)!r}")
        for i, slide in enumerate(deck.slides, 1):
            print(f" {i} [{identity(slide.slide_layout.slide_master)} / {slide.slide_layout.name}] notes={notes(slide)[:400]!r}")
            for sh in slide.shapes:
                if sh.has_chart:
                    detail = "chart " + sh.chart.plots[0]._element.tag.split("}")[-1] + " " + str([s.name for s in sh.chart.series])
                elif sh.has_table:
                    detail = f"table {len(sh.table.rows)} × {len(sh.table.columns)}, heading {[c.text for c in sh.table.rows[0].cells]}"
                elif sh.has_text_frame:
                    detail = repr(sh.text[:140])
                else:
                    detail = str(sh.shape_type)
                print(f"   {sh.name!r} {bounds(sh)} in: {detail}")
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


def apply_chart(sh, path, spec):
    if not sh.has_chart:
        raise ValueError(f'{sh.name} is not a native chart frame.')
    c=sh.chart
    if len(c.plots)==1 and c.plots[0]._element.tag==qn('c:scatterChart'):
        from scatter_slot import update_xy
        return update_xy(sh,path,spec)
    if spec.get('type') in ('scatter','xy') or 'x_column' in spec:
        raise ValueError('A measured X axis requires a native scatter frame or a new scatter layout slot.')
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
    aliases=spec.get('display_names',{})
    styles=dict(spec.get('series_styles') or {})
    old={s.name for s in c.series}
    for name,alias in aliases.items():
        if name not in old and alias in old:styles.setdefault(name,alias)
    replace_keyed(c,data,names,cats,styles)
    quantity=spec.get('quantity')
    unit=spec.get('unit')
    axis_text=spec.get('axis_title') or (f'{quantity} ({unit})' if quantity and unit else unit or quantity)
    if axis_text:
        axis=c.value_axis
        axis.has_title=True
        frame=axis.axis_title.text_frame
        if frame.text!=axis_text:
            if len(frame.paragraphs)==1 and len(frame.paragraphs[0].runs)==1:
                frame.paragraphs[0].runs[0].text=axis_text
            else:frame.text=axis_text
    axis_report=category_labels(c,spec)
    if aliases or quantity or unit:
        record=chart_metadata(c,names,rows[0][0],quantity,unit,path.name)
        record.update(value_axis=axis_report,category_axis=spec.get('category_title') or spec.get('x_axis_title'))
        display_aliases(c,aliases,axis_text or '')
        return record
    return {'source_headers':names,'category':rows[0][0],'value_axis':axis_report,'category_axis':spec.get('category_title') or spec.get('x_axis_title')}


def build(folder, output, plan, work=None):
    case=json.loads((folder/'case.json').read_text())
    filenames=output_names(case,plan)
    template=plan.get('template') or case.get('template')
    if not isinstance(template,str):raise ValueError('Specify the template filename found during inspection.')
    prs=Presentation(folder/template)
    src=Presentation(folder/plan['source_deck']) if plan.get('source_deck') else None
    patch='edits' in plan
    if patch and ('slides' in plan or plan.get('mode')=='layouts'):
        raise ValueError('Use edits for an existing deck or slides for a new sequence.')
    sequence=edit_sequence(prs,plan,template) if patch else plan['slides']
    if not sequence:raise ValueError('No slides in the editorial manifest.')
    ordered=case.get('template_constraints',{}).get('ordered_layouts',[])
    layout_mode=plan.get('mode')=='layouts' or any(entry.get('layout') for entry in sequence)
    if not layout_mode and ordered and [s.slide_layout.name for s in prs.slides]!=ordered:
        layout_mode=True
    if patch and layout_mode:raise ValueError('Patch mode cannot rebuild a required layout. Use an explicit layout manifest.')
    if layout_mode:fresh_sequence(prs,sequence,ordered,case.get('template_constraints',{}))
    elif len(sequence)!=len(prs.slides):raise ValueError('Use mode=layouts and supply a layout name per slide for a new slide sequence.')
    if not layout_mode:
        constraints=case.get('template_constraints',{})
        per_page=constraints.get('ordered_masters') or []
        if per_page and len(per_page)!=len(sequence):raise ValueError('Required master sequence and slide sequence differ in length.')
        for i,(slide,entry) in enumerate(zip(prs.slides,sequence)):
            required=per_page[i] if per_page else constraints.get('master')
            for selector in (required,entry.get('master')):
                if selector is not None and not select_master(slide.slide_layout,selector):
                    raise ValueError(f"Slide {i+1} has a different native master. Use named layouts to move its content or select the proper existing exemplar.")
    refs=[]
    for i,(slide,entry) in enumerate(zip(prs.slides,sequence),1):
        geometry={}
        chart_records={}
        if layout_mode:
            fill_layout(prs,slide,entry,folder)
            chart_records.update(entry.get('_built_charts',{}))
        for name,text in entry.get('text',{}).items():
            target_shape=shape(slide,name)
            changes=correct_text_geometry(target_shape,slide,prs)
            if changes:geometry[name]=changes
            fill(target_shape,text)
        for name,spec in entry.get('charts',{}).items():
            if isinstance(spec,str):spec={'csv':spec}
            csv_file=folder/spec['csv']
            if work is not None and not csv_file.exists() and (work/spec['csv']).is_file():
                csv_file=work/spec['csv']
            chart_records[name]=apply_chart(shape(slide,name),csv_file,spec)
            chart_records[name].update({'input_table':spec['csv'],'derivation':spec.get('derivation'),'sources':spec.get('sources')})
        image_records={name:picture(slide,name,img,folder,prs,shape) for name,img in entry.get('images',{}).items()}
        table_records={name:table(shape(slide,name),spec) for name,spec in entry.get('tables',{}).items()}
        note=entry.get('notes','')
        anchor=entry.get('copy_notes_from')
        if anchor is not None:
            if src is None or not 1<=anchor<=len(src.slides):raise ValueError('Unknown source slide for notes')
            text=notes(src.slides[anchor-1])
            if text:note=text+('\n'+note if note else '')
        if note:
            frame=slide.notes_slide.notes_text_frame
            if frame is None:raise ValueError('Template notes master lacks a body placeholder.')
            if entry.get('notes_mode','append' if patch else 'replace')=='replace':frame.clear()
            for line in note.splitlines():
                par=frame.add_paragraph() if frame.text else frame.paragraphs[0]
                par.text=line
        source=entry.get('sources',entry.get('source'))
        if not isinstance(source,(str,list)) or not source:raise ValueError(f'Missing source for slide {i}')
        locators=[source] if isinstance(source,str) else source
        for key,item in chart_records.items():
            ok=record_source(shape(slide,key).chart,item,i,key,case,filenames['pptx'],locators)
            if not ok:plan.setdefault('uncertainties',[]).append(f'Slide {i}, {key} lacks an external evidence reference.')
        refs.append({'slide':i,'claim':entry['claim'],'slot_bindings':entry.get('_bindings',[]),'source':locators,'sources':locators,'layout':slide.slide_layout.name,'template_binding':describe(slide.slide_layout),'original_slide':entry.get('_original_slide'),'chart_source':chart_records,'image_source':image_records,'table_source':table_records,'source_columns':entry.get('_source_columns'),
                     'operations':{'geometry':geometry,'text':list(entry.get('text',{})), 'charts':entry.get('charts',{}), 'images':entry.get('images',{})}})
    output.mkdir(exist_ok=True,parents=True)
    target=output/filenames['pptx']
    pdf=output/filenames['pdf']
    result_path=output/filenames['result']
    for path in (target,pdf,result_path):path.parent.mkdir(parents=True,exist_ok=True)
    prs.save(target)
    result={**plan.get('contract_fields',{}),'case_id':case['case_id'],'status':'partial',
            'slides':refs,'evidence_map':[{'slide':row['slide'],'claim':row['claim'],'sources':row['sources']} for row in refs],
            'changes':plan.get('changes') or [f"Created slide {row['slide']} on {row['layout']}: {row['claim']}" if layout_mode
                     else f"Updated slide {row['slide']}: {row['claim']}" for row in refs],
            'artifacts':[filenames['pptx']],'render_record':{'renderer':None,'outcome':'pending'},
            'uncertainties':plan.get('uncertainties',[])}
    if patch and not plan.get('changes'):
        result['changes']=[f"Updated original slide {entry['_original_slide']}: {entry['claim']}" for entry in sequence if entry['_edited']]
        if plan.get('order'):result['changes'].append(f"Native slide order: {plan['order']}")
    if 'slide_sources' in case.get('output_contract',{}):
        result.setdefault('slide_sources',result['evidence_map'])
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
                geometry=fit(target,pdf,already_rendered=True,short_titles=titles,editable_slides={i for i,x in enumerate(sequence,1) if x.get('_edited')} if patch else None)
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
    if result['render_record'].get('outcome')=='rendered':
        try:
            previews(output,pdf,len(refs),result['render_record'],result)
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            result['render_record']['preview_limitation']=str(exc)
    if 'limitations' in case.get('output_contract',{}) and 'limitations' not in result:
        result['limitations']=result['uncertainties']
    outstanding=[k for k in case.get('output_contract',{}) if k not in result]
    if outstanding:
        result['status']='partial'
        result['unfilled_fields']=outstanding
    checkpoint()
    print(json.dumps({'status':result['status'],'slides':len(refs),'artifacts':result['artifacts'],'unfilled_fields':outstanding}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['outline','inspect','build'])
    parser.add_argument('--input',type=Path,default=Path('/input'))
    parser.add_argument('--out',type=Path,default=Path('/app/output'))
    parser.add_argument('--plan',type=Path,default=Path('/app/work/adapt.json'))
    a=parser.parse_args()
    if a.action=='outline':
        case=json.loads((a.input/'case.json').read_text())
        inspect_edit(a.input,case,output_names(case,{}))
    elif a.action=='inspect':inspect(a.input)
    else:build(a.input,a.out,json.loads(a.plan.read_text()),work=a.plan.parent)
