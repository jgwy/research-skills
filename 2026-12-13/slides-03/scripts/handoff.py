"""Resolve source references on the actual embedded worksheet and preserve rendered evidence."""
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess


def original_names(case):
    names=set()
    def add(x):
        if isinstance(x,list):
            for item in x:add(item)
        elif isinstance(x,dict):
            for k,v in x.items():add(k);add(v)
        elif isinstance(x,str) and re.search(r'\.\w{2,5}$',x):
            names.add(Path(x).name)
    for k in ('inputs','input_files','materials','artifacts_in','sources','data_files'):
        add(case.get(k))
    return names


def record_source(chart,reference,number,name,case,deck,locators):
    """Keep a chart's own range resolvable if its CSV only existed in the work folder."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    table=reference.pop('input_table',None)
    original=original_names(case)
    filename=Path(table).name if table else ''
    generated=not table or bool(reference.get('derivation')) or bool(original and filename not in original)
    if table and Path(table).is_absolute() and '/app/work/' in str(table):generated=True
    source=reference.get('sources') or locators
    if isinstance(source,str):source=[source]
    verified=[]
    for row in source:
        text=str(row)
        if generated and filename and filename in text:continue
        if text not in verified:verified.append(text)
    part=chart.part.chart_workbook.xlsx_part
    wb=load_workbook(BytesIO(part.blob))
    xy_rows=reference.pop('_xy_rows',None)
    x_ranges=[]
    ranges=[]
    for ser in chart.series:
        if xy_rows is not None:
            x_ranges.append(ser._element.xpath('./c:xVal/c:numRef/c:f/text()')[0])
            ranges.append(ser._element.xpath('./c:yVal/c:numRef/c:f/text()')[0])
        else:
            ranges.append(ser._element.xpath('./c:val/c:numRef/c:f/text()')[0])
    sheet_name=ranges[0].rsplit('!',1)[0].strip("'").replace("''","'")
    ws=wb[sheet_name]
    link=f'{deck}#slide={number} / {name} / {sheet_name}'
    meta_title='Evidence'
    if meta_title in wb.sheetnames:
        meta_title='Chart evidence'
        if meta_title in wb.sheetnames:raise ValueError('Name conflict for embedded evidence sheet.')
    if generated:
        for row in ws.iter_rows(max_row=min(6,ws.max_row)):
            for cell in row:
                if (cell.value=='Source' and ws.cell(cell.row,cell.column+1).value==filename):
                    ws.cell(cell.row,cell.column+1).value='See '+meta_title
        if filename:
            locators[:]=[s for s in locators if filename not in str(s)]
        if link not in locators:locators.append(link)
    elif filename and not any(filename in str(v) for v in verified):
        verified.append(filename)
        if filename not in locators:locators.append(filename)
    source_sheet=wb.create_sheet(meta_title)
    source_sheet.column_dimensions['A'].width=23
    source_sheet.column_dimensions['B'].width=88
    rows=[('Chart on page '+str(number),name),('Plotted range',', '.join(ranges))]
    if xy_rows is not None:
        from openpyxl.utils.cell import range_boundaries
        ws.column_dimensions['A'].width=max(19,min(60,len(reference['x_axis'])+4))
        ws.column_dimensions['B'].width=max(19,min(60,max(len(n) for n in reference['series'])+4))
        for binding,xref,yref in zip(reference.get('series_bindings',[]),x_ranges,ranges):
            rows.append((binding['display'], f"Source series {binding['source']} | X {xref} | Y {yref}"))
        for formula in x_ranges:
            address=formula.rsplit('!',1)[1].replace('$','')
            col,row,_,_=range_boundaries(address)
            if row>1:ws.cell(row-1,col,reference['x_axis'])
        rows.extend([('X axis',reference['x_axis']),('Y axis',reference['y_axis']),('Numeric X ranges',', '.join(x_ranges))])
        row_sheet=wb.create_sheet('Source rows')
        columns=['Series','CSV','CSV line','Source X column','Source Y column','X value','Y value','Observation']
        if any(len(r)>8 and r[8] for r in xy_rows):
            columns.append('Original locator')
        row_sheet.append(columns)
        for row_no,source_row in enumerate(xy_rows,2):
            for column,value in enumerate(source_row[:len(columns)],1):
                cell=row_sheet.cell(row_no,column,value)
                if isinstance(value,str):cell.data_type='s'
        row_sheet.freeze_panes='C2'
        for col,width in zip('ABCDEFGHI',(22,32,12,24,24,16,16,18,55)):
            row_sheet.column_dimensions[col].width=width
        reference.update({'x_ranges':x_ranges,'row_evidence_sheet':row_sheet.title})
    if reference.get('quantity'):rows.append(('Quantity',reference['quantity']))
    if reference.get('unit'):rows.append(('Unit',reference['unit']))
    rows+=[('Source',str(s)) for s in verified]
    if reference.get('derivation'):rows.append(('Calculation',reference['derivation']))
    if not verified:rows.append(('Source needed','No external source locator was supplied.'))
    from openpyxl.styles import Font, Alignment, PatternFill
    for i,(key,value) in enumerate(rows,1):
        for j,text in enumerate((key,value),1):
            cell=source_sheet.cell(i,j,str(text));cell.data_type='s'
            cell.font=Font(name='Calibri',size=12,color='FFFFFF' if i==1 else '14354C',bold=(i==1 or j==1))
            cell.fill=PatternFill('solid',fgColor='175B61' if i==1 else ('EDF4F2' if i%2==0 else 'FFFFFF'))
            cell.alignment=Alignment(vertical='center',wrap_text=True)
        source_sheet.row_dimensions[i].height=21*(1+len(str(value))//78)+7
    source_sheet.freeze_panes='B2'
    stream=BytesIO();wb.save(stream);part.blob=stream.getvalue()
    reference.update({'worksheet':sheet_name,'value_ranges':ranges,'source_sheet':meta_title,
                      'sources':verified,'linked_data':link,'intermediate':generated})
    return bool(verified)


def previews(output,pdf,count,record,result):
    """Render every slide from the real PDF and record actual substituted font names."""
    command=shutil.which('pdftoppm')
    if command:
        args=[command,'-scale-to','1050','-png',str(pdf),str(output/'preview')]
        subprocess.run(args,timeout=70,capture_output=True,check=True)
        rendered=sorted(output.glob('preview-*.png'),key=lambda p:int(p.stem.split('-')[-1]))
        rendered=[str(f.relative_to(output)) for f in rendered if 1<=int(f.stem.split('-')[-1])<=count]
        record['previews']=rendered
        result['artifacts'].extend(rendered)
        if len(rendered)!=count:
            result['status']='partial'
            result['uncertainties'].append('Inspect the PDF. Its page previews do not cover the deck.')
    else:record['previews']='pdftoppm unavailable'
    fonts=shutil.which('pdffonts')
    if fonts:
        data=subprocess.check_output([fonts,str(pdf)],text=True,timeout=15)
        record['pdf_fonts']=sorted({re.sub(r'^[A-Z]{6}\+','',line.split()[0]) for line in data.splitlines()[2:] if line.strip()})
