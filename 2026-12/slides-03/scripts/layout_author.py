"""Build editable pages on the supplied master's own named layouts."""
import csv
import math
from pathlib import Path
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Pt


TYPES={'column':XL_CHART_TYPE.COLUMN_CLUSTERED,'bar':XL_CHART_TYPE.BAR_CLUSTERED,'line':XL_CHART_TYPE.LINE}


def chart_data(spec,folder):
    if 'csv' in spec:
        with (folder/spec['csv']).open(encoding='utf-8-sig',newline='') as stream:table=list(csv.reader(stream))
        if len(table)<2 or len(table[0])<2 or any(len(row)!=len(table[0]) for row in table):
            raise ValueError('Chart needs a rectangular category table.')
        cats=[row[0] for row in table[1:]]
        series={name:[row[j] for row in table[1:]] for j,name in enumerate(table[0][1:],1)}
        if len(series)!=len(table[0])-1:raise ValueError('Duplicate chart series names.')
    else:
        cats=spec['categories'];series=spec['series']
    if not cats or not series or len(set(cats))!=len(cats):raise ValueError('Chart requires unique nonempty category labels and a series.')
    data=CategoryChartData()
    data.categories=cats
    for name,row in series.items():
        if len(row)!=len(cats):raise ValueError('A chart series does not align to the categories.')
        vals=[None if x is None or x=='' else float(x) for x in row]
        if any(v is not None and not math.isfinite(v) for v in vals):raise ValueError('Invalid nonfinite chart cell.')
        data.add_series(name,vals)
    return data


def fresh_sequence(prs,entries,ordered):
    layouts={layout.name:layout for master in prs.slide_masters for layout in master.slide_layouts}
    selected=[]
    if ordered and len(ordered)!=len(entries):raise ValueError('The required layout sequence and manifest differ in length.')
    for i,entry in enumerate(entries):
        label=entry.get('layout') or (ordered[i] if ordered else None)
        if label not in layouts:raise ValueError(f'Choose an available named layout for slide {i+1}: {label!r}')
        if ordered and label!=ordered[i]:raise ValueError(f'Slide {i+1} must use required layout {ordered[i]!r}.')
        selected.append(layouts[label])
    # Drop example slides and their relationships; keep the original master, theme,
    # layouts and media. New pages start with actual inherited placeholders.
    for node in list(prs.slides._sldIdLst):
        prs.part.drop_rel(node.rId)
        prs.slides._sldIdLst.remove(node)
    return [prs.slides.add_slide(layout) for layout in selected]


def set_body(frame,paragraphs):
    frame.clear();frame.word_wrap=True;frame.auto_size=MSO_AUTO_SIZE.NONE
    for j,text in enumerate(paragraphs):
        p=frame.paragraphs[0] if j==0 else frame.add_paragraph()
        p.text=text


def fill_layout(prs,slide,entry,folder):
    title=slide.shapes.title
    if title is None:raise ValueError(f"Layout {slide.slide_layout.name} lacks a native title placeholder.")
    title.text=entry.get('title',entry['claim'])
    title.text_frame.word_wrap=True;title.text_frame.auto_size=MSO_AUTO_SIZE.NONE
    content=[sh for sh in slide.placeholders if sh.shape_id!=title.shape_id and
             str(sh.placeholder_format.type).split(' ')[0] in ('BODY','OBJECT','SUBTITLE','TEXT','CHART','TABLE','PICTURE','VERTICAL_BODY','VERTICAL_OBJECT')]
    content.sort(key=lambda s:(s.top,s.left))
    chosen=entry.get('placeholder')
    if chosen is not None:content=[sh for sh in content if sh.placeholder_format.idx==chosen or sh.name==chosen]
    target=content[0] if content else None
    if target:
        x,y,w,h=target.left,target.top,target.width,target.height
    else:
        x,y,w,h=int(prs.slide_width*.075),max(int(prs.slide_height*.25),title.top+title.height),int(prs.slide_width*.85),int(prs.slide_height*.58)
    body=entry.get('body',[])
    if isinstance(body,str):body=body.splitlines()
    media=[key for key in ('chart','table','image') if key in entry]
    if len(media)>1:raise ValueError('Specify one main chart, table or figure per layout page, or target existing distinct slots.')
    if not media:
        if body:
            sh=target if target is not None and target.has_text_frame else slide.shapes.add_textbox(x,y,w,h)
            set_body(sh.text_frame,body)
        return
    if target is not None:
        el=target._element;el.getparent().remove(el)
    reserve=0
    if body:
        reserve=min(int(h*.38),max(475000,(len(body)+1)*280000))
    media_height=h-reserve
    if 'chart' in entry:
        spec=entry['chart']
        shape=slide.shapes.add_chart(TYPES[spec.get('type','column')],x,y,w,media_height,chart_data(spec,folder))
        chart=shape.chart;chart.has_legend=len(chart.series)>1
        if spec.get('unit'):
            axis=chart.value_axis;axis.has_title=True;axis.axis_title.text_frame.text=spec['unit']
    elif 'table' in entry:
        rows=entry['table']
        if not rows or not rows[0] or any(len(row)!=len(rows[0]) for row in rows):raise ValueError('Table must be rectangular.')
        table=slide.shapes.add_table(len(rows),len(rows[0]),x,y,w,media_height).table
        for i,row in enumerate(rows):
            for j,value in enumerate(row):table.cell(i,j).text='' if value is None else str(value)
    else:
        from PIL import Image
        path=folder/entry['image']
        with Image.open(path) as im:iw,ih=im.size
        f=min(w/iw,media_height/ih);dw,dh=round(f*iw),round(f*ih)
        slide.shapes.add_picture(str(path),x+(w-dw)//2,y+(media_height-dh)//2,dw,dh)
    if body:
        box=slide.shapes.add_textbox(x,y+media_height,w,reserve)
        set_body(box.text_frame,body)
        for p in box.text_frame.paragraphs:p.font.size=Pt(16)
