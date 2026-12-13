"""Fit a full image in a named frame or open region and edit template table cells."""
from copy import deepcopy

from PIL import Image
from pptx.util import Inches, Pt


def bounds(shape):
    return [round(v/914400,4) if v is not None else None for v in (shape.left,shape.top,shape.width,shape.height)]


def picture(slide, name, spec, folder, prs, find):
    options = {'file':spec} if isinstance(spec,str) else spec
    if 'box' in options:
        if any(sh.name==name for sh in slide.shapes):
            raise ValueError(f'Use an unused name for a new image box or omit box to replace {name}.')
        left,top,width,height = [Inches(v) for v in options['box']]
        if min(left,top)<0 or min(width,height)<=0 or left+width>prs.slide_width or top+height>prs.slide_height:
            raise ValueError(f'{name}: expected left, top, width and height in inches on the slide.')
        old = None
    else:
        old = find(slide,name)
        if old.has_chart or old.has_table:
            raise ValueError('Select a picture or empty text frame for the image.')
        left,top,width,height = old.left,old.top,old.width,old.height
    path = folder/options['file']
    with Image.open(path) as im:
        w,h = im.size
    scale = min(width/w,height/h)
    pw,ph = round(scale*w), round(scale*h)
    pic = slide.shapes.add_picture(str(path),left+(width-pw)//2,top+(height-ph)//2,pw,ph)
    pic.name = name
    if old is not None:
        if old.is_placeholder:
            from slot_author import attach_placeholder
            attach_placeholder(pic,old)
        else:
            pic._element[0][0].set('id',str(old.shape_id))
            old._element.addprevious(pic._element)
            old._element.getparent().remove(old._element)
    if options.get('alt'):
        pic._element[0][0].set('descr',options['alt'])
    return {'file':options['file'],'pixels':[w,h],'box_inches':bounds(pic),
            'crop':[pic.crop_left,pic.crop_top,pic.crop_right,pic.crop_bottom]}


def table(shape, spec):
    if not shape.has_table:
        raise ValueError(f'{shape.name} must be a PowerPoint table.')
    options = {'rows':spec} if isinstance(spec,list) else spec
    rows = options['rows']
    target = shape.table
    nr,nc = len(target.rows),len(target.columns)
    if len(rows)!=nr or any(len(row)!=nc for row in rows):
        raise ValueError(f'{shape.name}: use {nr} rows of {nc} cells including headings, with null to retain a cell.')
    for r,row in enumerate(rows):
        for c,value in enumerate(row):
            if value is None:
                continue
            cell = target.cell(r,c)
            if cell.is_spanned:
                raise ValueError('Use null for cells covered by a merged cell.')
            text = cell.text_frame
            par = text.paragraphs[0]
            run_style = deepcopy(par.runs[0]._r.rPr) if par.runs else None
            text.clear()
            for i,line in enumerate(str(value).split('\n')):
                par = text.add_paragraph() if i else text.paragraphs[0]
                run = par.add_run()
                if run_style is not None:
                    run._r.insert(0,deepcopy(run_style))
                run.text = line
                if 'pt' in options:
                    run.font.size = Pt(float(options['pt']))
                if options.get('font'):
                    run.font.name = options['font']
    return {'box_inches':bounds(shape),'rows':[[cell.text for cell in row.cells] for row in target.rows],
            'sources':options.get('sources'),'derivation':options.get('derivation')}
