"""Map scientific content to native layout slots, including side-by-side comparisons."""
from copy import deepcopy
from pathlib import Path
from pptx.util import Pt
from pptx.enum.text import MSO_AUTO_SIZE, MSO_ANCHOR
from pptx.enum.chart import XL_LEGEND_POSITION
from pptx.oxml.ns import qn
from pptx.dml.color import RGBColor
from category_axis import category_labels
from source_columns import source_bound, display_aliases
from edit_existing import chart_metadata
from master_layout import describe

TYPES_ALLOWED={'BODY','OBJECT','SUBTITLE','TEXT','CHART','TABLE','PICTURE','VERTICAL_BODY','VERTICAL_OBJECT'}


def kind(sh):
    return str(sh.placeholder_format.type).split(' ')[0]


def slots(layout):
    items=[]
    for sh in layout.placeholders:
        typ=kind(sh)
        if typ not in TYPES_ALLOWED:continue
        x,y,w,h=[round((value or 0)/914400,2) for value in (sh.left,sh.top,sh.width,sh.height)]
        items.append((sh.placeholder_format.idx,typ,sh.name,x,y,w,h))
    return items


def place_text(shape, value, pt=None):
    frame=shape.text_frame
    frame.clear()
    frame.word_wrap=True
    frame.auto_size=MSO_AUTO_SIZE.NONE
    entries=[value] if isinstance(value,(str,dict)) else value
    for i,item in enumerate(entries):
        info=item if isinstance(item,dict) else {'text':str(item)}
        par=frame.paragraphs[0] if not i else frame.add_paragraph()
        par.text=info['text']
        if 'level' in info:par.level=int(info['level'])
        size=info.get('pt',pt)
        if size:par.font.size=Pt(float(size))
        if 'bold' in info:par.font.bold=bool(info['bold'])


def attach_placeholder(new, old):
    """Keep the native shape id, name and layout reference on the replacement frame."""
    if old is None:return
    el=new._element
    nv=el[0]
    original=old._element
    marker=original[0].find(qn('p:nvPr')).find(qn('p:ph'))
    ctrl=nv.find(qn('p:nvPr'))
    for node in ctrl.findall(qn('p:ph')):ctrl.remove(node)
    ctrl.insert(0,deepcopy(marker))
    details=nv.find(qn('p:cNvPr'))
    details.set('id',str(old.shape_id))
    details.set('name',old.name)
    original.addprevious(el)
    original.getparent().remove(original)


def lookup(slide, candidates, selector, used):
    unused=[sh for sh in candidates if sh.placeholder_format.idx not in used]
    if selector is None:
        if unused:return unused[0]
        if not candidates and not used:return None
        raise ValueError('No unused native content slot. Inspect the indexed layout before rebuilding.')
    by_idx={s.placeholder_format.idx:s.name for s in slide.slide_layout.placeholders}
    matches=[s for s in unused if str(s.placeholder_format.idx)==str(selector)
             or selector in (s.name,by_idx.get(s.placeholder_format.idx))]
    if len(matches)!=1:
        raise ValueError(f'Select an unused placeholder by native index. Requested {selector!r}, available {slots(slide.slide_layout)!r}')
    return matches[0]


def fill_layout(prs,slide,entry,folder):
    from layout_author import TYPES, chart_data
    title=slide.shapes.title
    if title is None:raise ValueError(f"Layout {slide.slide_layout.name} lacks a native title placeholder.")
    place_text(title,entry.get('title',entry['claim']),entry.get('title_pt'))
    content=[sh for sh in slide.placeholders if sh.shape_id!=title.shape_id and kind(sh) in TYPES_ALLOWED]
    content.sort(key=lambda s:(s.top or 0,s.left or 0))
    used=set()
    receipt=entry['_bindings']=[]
    records=entry['_built_charts']={}
    items=entry.get('slots')
    if items is None:
        items=[entry] if any(key in entry for key in ('body','chart','image','table')) else []
    elif isinstance(items,dict):items=[dict(v,placeholder=k) for k,v in items.items()]
    for part in items:
        target=lookup(slide,content,part.get('placeholder',part.get('idx')),used)
        if target is not None:
            idx=target.placeholder_format.idx
            x,y,w,h=(target.left,target.top,target.width,target.height)
            if any(t is None for t in [x,y,w,h]) or min(w,h)<=0:
                raise ValueError(f'Layout slot {idx} lacks usable dimensions. Inspect its source layout.')
        else:
            idx=None
            x=int(prs.slide_width*.075)
            y=max(int(prs.slide_height*.25),title.top+title.height)
            w=int(prs.slide_width*.85)
            h=prs.slide_height-y-int(prs.slide_height*.12)
        used.add(idx)
        media=[k for k in ('chart','table','image') if k in part]
        if len(media)>1:raise ValueError('Use separate slots for multiple charts, tables or images.')
        src=part.get('sources') or entry.get('sources') or entry.get('source')
        if isinstance(src,str):src=[src]
        sources=entry.get('sources',entry.get('source',[]))
        if isinstance(sources,str):sources=[sources]
        entry['sources']=list(dict.fromkeys([*sources,*(src or [])]))
        binding={'idx':idx,'type':media[0] if media else 'text','sources':src,
                 'position_inches':[round(v/914400,3) for v in (x,y,w,h)]}
        receipt.append(binding)
        body=part.get('body',part.get('caption',''))
        if not media:
            if not body:raise ValueError('Each text slot needs body content.')
            if target is not None and (not target.has_text_frame or kind(target) in ('CHART','TABLE','PICTURE')):
                raise ValueError(f'Choose an actual text or general content placeholder instead of slot {idx}.')
            shape=target if target is not None else slide.shapes.add_textbox(x,y,w,h)
            place_text(shape,body,part.get('pt'))
            binding['shape']=shape.name
            continue
        reserve=0
        if body:
            lines=body.splitlines() if isinstance(body,str) else body
            chars_per_line=max(10,int(w/(12700*8.7)))
            line_count=sum(max(1,(len(str(t))+chars_per_line-1)//chars_per_line) for t in lines)
            reserve=min(round(h*.4),int(Pt(max(33,23*line_count+10))))
        mh=h-reserve
        if 'chart' in part and part['chart'].get('type') in ('scatter', 'xy'):
            from scatter_slot import add_xy
            shape,record=add_xy(slide,(x,y,w,mh),part['chart'],folder,src)
        elif 'chart' in part:
            spec,bound=source_bound(part['chart'],folder,src)
            if bound:entry['_source_columns']=bound
            typ=TYPES[spec.get('type','column')]
            shape=slide.shapes.add_chart(typ,x,y,w,mh,chart_data(spec,folder))
            chart=shape.chart
            chart.has_legend=spec.get('legend',len(chart.series)>1)
            if chart.has_legend:
                chart.legend.position=XL_LEGEND_POSITION.BOTTOM
                chart.legend.include_in_layout=False
                chart.legend.font.size=Pt(spec.get('legend_pt',15))
            for axis in (chart.category_axis,chart.value_axis):
                axis.tick_labels.font.size=Pt(spec.get('tick_pt',14))
            if spec.get('colors'):
                for series in chart.series:
                    code=spec['colors'].get(series.name)
                    if not code:continue
                    rgb=RGBColor.from_string(code.strip('#').upper())
                    if spec.get('type')=='line':series.format.line.color.rgb=rgb
                    else:series.format.fill.solid();series.format.fill.fore_color.rgb=rgb
            quantity=spec.get('quantity')
            unit=spec.get('unit')
            axis_text=spec.get('axis_title') or (f'{quantity} ({unit})' if quantity and unit else unit or quantity)
            if axis_text:
                axis=chart.value_axis;axis.has_title=True
                axis.axis_title.text_frame.text=axis_text
                for p in axis.axis_title.text_frame.paragraphs:p.font.size=Pt(14)
            if 'csv' in spec:
                import csv
                with (folder/spec['csv']).open(encoding='utf-8-sig',newline='') as f:
                    category=next(csv.reader(f))[0]
            else:category=spec.get('category_label') or spec.get('category_title') or spec.get('x_axis_title') or 'Category'
            record=chart_metadata(chart,[s.name for s in chart.series],category,quantity,unit,spec.get('csv',''))
            record['value_axis']=category_labels(chart,spec)
            record['category_axis']=spec.get('category_title') or spec.get('x_axis_title')
            display_aliases(chart,spec.get('display_names'),axis_text or '')
            record.update({'input_table':spec.get('csv'),'sources':src,'derivation':spec.get('derivation')})
        elif 'table' in part:
            rows=part['table']
            if not rows or not rows[0] or any(len(row)!=len(rows[0]) for row in rows):
                raise ValueError('Table must be rectangular.')
            shape=slide.shapes.add_table(len(rows),len(rows[0]),x,y,w,mh)
            table=shape.table
            if 'widths' in part:
                weights=part['widths']
                if len(weights)!=len(rows[0]) or min(weights)<=0:raise ValueError('Supply one positive width weight per column.')
                for c,fraction in zip(table.columns,weights):c.width=int(w*fraction/sum(weights))
            for i,row in enumerate(rows):
                for j,value in enumerate(row):
                    cell=table.cell(i,j)
                    cell.text='' if value is None else str(value)
                    cell.vertical_anchor=MSO_ANCHOR.MIDDLE
                    for p in cell.text_frame.paragraphs:
                        p.font.size=Pt(part.get('pt',16))
                        if not i:p.font.bold=True
        else:
            from PIL import Image
            path=folder/part['image']
            with Image.open(path) as im:iw,ih=im.size
            scale=min(w/iw,mh/ih)
            dw,dh=round(scale*iw),round(scale*ih)
            shape=slide.shapes.add_picture(str(path),x+(w-dw)//2,y+(mh-dh)//2,dw,dh)
            binding['image_file']=Path(path).name
            binding['image_pixels']=[iw,ih]
        attach_placeholder(shape,target)
        if part.get('shape_name'):shape.name=part['shape_name']
        binding['shape']=shape.name
        if 'chart' in part:
            from palette import apply_colors
            record['series_colors_from_template']=apply_colors(shape.chart,part['chart'],entry.get('_series_samples',[]))
            records[shape.name]=record
        if body:
            cap=slide.shapes.add_textbox(x,y+mh,w,reserve)
            cap.name=f'{shape.name} caption'
            place_text(cap,body,part.get('caption_pt',16))
