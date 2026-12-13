"""Describe surgical changes by original slide number and retain everything else."""
from io import BytesIO
from pathlib import Path


def edit_sequence(deck, plan, filename):
    slides=list(deck.slides)
    edits={}
    for e in plan['edits']:
        n=e['slide']
        if type(n) is not int or not 1<=n<=len(slides) or n in edits:
            raise ValueError(f'Edit must identify one unique existing slide, got {n!r}.')
        edits[n]=e
    order=plan.get('order',list(range(1,len(slides)+1)))
    if not isinstance(order,list) or any(type(i) is not int for i in order) or sorted(order)!=list(range(1,len(slides)+1)):
        raise ValueError('order must contain every original slide number exactly once.')
    # Reorder the presentation relationships, leaving slide parts, shapes,
    # chart workbooks, notes, transitions and linked targets intact.
    ids=list(deck.slides._sldIdLst)
    if order!=list(range(1,len(slides)+1)):
        for n in order:deck.slides._sldIdLst.append(ids[n-1])
    sequence=[]
    for n in order:
        item=dict(edits.get(n,{}))
        slide=slides[n-1]
        title=slide.shapes.title
        heading=title.text.strip() if title is not None else ''
        if not heading:
            texts=[s for s in slide.shapes if s.has_text_frame and s.text.strip()]
            titled=[s for s in texts if any(k in s.name.casefold() for k in ('title','headline','heading','标题')) and 'subtitle' not in s.name.casefold()]
            if titled:
                heading=titled[0].text.strip()
            else:
                def largest(s):
                    return max((run.font.size.pt for p in s.text_frame.paragraphs for run in p.runs if run.font.size),default=0)
                heading=max(texts,key=largest).text.strip() if texts else f'Slide {n}'
        if title is not None:heading=item.get('text',{}).get(title.name,heading)
        item.setdefault('claim',heading)
        source=item.get('sources',item.get('source',[]))
        if isinstance(source,str):source=[source]
        item['sources']=list(dict.fromkeys([f'{filename}#slide={n}',*source]))
        item['_original_slide']=n
        item['_edited']=n in edits
        sequence.append(item)
    return sequence


def chart_metadata(chart, headers, category_name, quantity, unit, filename):
    """Attach measurement context to the worksheet referenced by the real value series."""
    from openpyxl import load_workbook
    from openpyxl.utils.cell import range_boundaries
    part=chart.part.chart_workbook.xlsx_part
    wb=load_workbook(BytesIO(part.blob))
    series=list(chart.series)
    f=series[0]._element.xpath('./c:val/c:numRef/c:f/text()')[0]
    sheetname=f.rsplit('!',1)[0].strip("'").replace("''","'")
    ws=wb[sheetname]
    first=series[0]._element.xpath('./c:cat/*/c:f/text()')[0].rsplit('!',1)[1]
    col,row,_,_=range_boundaries(first.replace('$',''))
    ws.cell(row-1,col,category_name)
    side=ws.max_column+2
    for i,(label,value) in enumerate([('Quantity',quantity),('Unit',unit),('Source',Path(filename).name)],1):
        if value:
            ws.cell(i,side,label);ws.cell(i,side+1,value)
    from openpyxl.utils import get_column_letter
    ws.column_dimensions[get_column_letter(side)].width=12
    ws.column_dimensions[get_column_letter(side+1)].width=max(15,min(50,max(len(str(t or '')) for t in (quantity,unit,filename))+1))
    stream=BytesIO();wb.save(stream);part.blob=stream.getvalue()
    return {'worksheet':sheetname,'category':category_name,'source_headers':headers,'quantity':quantity,'unit':unit}


def inspect_edit(folder,case,filenames):
    import csv
    from pptx import Presentation
    print("Task:", case.get('task_instruction') or case.get('task') or case.get('requested') or '')
    print('Deliver:', filenames)
    print('Output fields:',list(case.get('output_contract',{})))
    for p in sorted(folder.rglob('*.pptx')):
        d=Presentation(p);print(f"{p.relative_to(folder)}: {len(d.slides)} pages")
        for i,sl in enumerate(d.slides,1):
            print(f"  {i} [{sl.slide_layout.name}]")
            for sh in sl.shapes:
                if sh.has_chart:
                    c=sh.chart
                    print(f"    {sh.name!r}: chart {c.plots[0]._element.tag.split('}')[-1]}, series {[s.name for s in c.series]}")
                elif sh.has_text_frame and sh.text.strip():
                    print(f"    {sh.name!r}: {' '.join(sh.text.split())[:90]}")
                elif sh.has_table:print(f"    {sh.name!r}: table {len(sh.table.rows)} × {len(sh.table.columns)}")
                elif sh.shape_type==13:print(f"    {sh.name!r}: image")
    for p in sorted(folder.rglob('*.csv')):
        with p.open(encoding='utf-8-sig',newline='') as f:
            rows=csv.reader(f);header=next(rows,[]);preview=[]
            for _ in range(3):
                row=next(rows,None)
                if row is None:break
                preview.append(row)
        print(f"  {p.relative_to(folder)}: {header!r}; first rows {preview!r}")
    print("Use edits for selected existing slides or order for complete native page permutations; use slides + named layouts for a new sequence.")
