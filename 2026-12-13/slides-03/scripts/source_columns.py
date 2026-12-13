"""Keep source units with numeric columns in an editable category chart."""
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from pptx.oxml.xmlchemy import OxmlElement


def read_rows(path):
    with path.open(encoding='utf-8-sig',newline='') as stream:
        return list(csv.reader(stream))


def base(label):
    # Strip at most one explicit trailing parenthesis/bracket suffix when
    # comparing a short alias; the original string remains the workbook label.
    return re.sub(r'\s*(?:\([^()]+\)|\[[^\[\]]+\])\s*$','',label).strip()


def same_observations(left,right):
    if len(left)!=len(right) or not left:return False
    try:
        for a,b in zip(left,right):
            if len(a)!=len(b) or a[0]!=b[0]:return False
            for x,y in zip(a[1:],b[1:]):
                if x.strip()==y.strip():continue
                if not x.strip() or not y.strip() or Decimal(x)!=Decimal(y):return False
    except (InvalidOperation,ValueError,IndexError):
        return False
    return True


def source_bound(spec,folder,locators):
    """A staged table can inherit a unique cited source's schema only when all data agree."""
    if 'csv' not in spec:return spec,None
    staged=folder/spec['csv']
    if 'source_csv' in spec:
        paths=[folder/spec['source_csv']]
    else:
        refs=[locators] if isinstance(locators,str) else locators or []
        text='\n'.join(str(x) for x in refs).casefold()
        paths=[p for p in folder.rglob('*.csv') if p.name.casefold() in text and p.resolve()!=staged.resolve()]
    if not paths:return spec,None
    rows=read_rows(staged)
    if not rows:return spec,None
    matches=[]
    for path in paths:
        if not path.is_file():continue
        original=read_rows(path)
        if not original or len(original[0])!=len(rows[0]) or rows[0][0]!=original[0][0]:continue
        if len(set(original[0][1:]))!=len(original[0])-1:continue
        if all(s==o or s==base(o) for s,o in zip(rows[0][1:],original[0][1:])) and same_observations(rows[1:],original[1:]):
            matches.append((path,original[0][1:]))
    if len(matches)!=1:
        if 'source_csv' in spec:raise ValueError('The staged chart table differs from the declared source CSV. Describe derived data and supply its own unit-bearing headers.')
        return spec,None
    path,headers=matches[0]
    return {**spec,'csv':str(path.resolve())},{'source':path.name,'columns':headers,'staged_columns':rows[0][1:]}


def display_aliases(chart,labels,unit):
    """Bind short legend text to cells on the data sheet; keep original measurement headers."""
    if not labels:return
    from io import BytesIO
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    names=[s.name for s in chart.series]
    if not isinstance(labels,dict) or any(k not in names or not isinstance(v,str) or not v.strip() for k,v in labels.items()):
        raise ValueError('display_names keys must match source columns, with nonempty string aliases.')
    display=[labels.get(name,name) for name in names]
    if len(set(display))!=len(display):raise ValueError('Display names must identify distinct series.')
    part=chart.part.chart_workbook.xlsx_part
    wb=load_workbook(BytesIO(part.blob))
    metadata={}
    for ser,old,alias in zip(chart.series,names,display):
        if alias==old:continue
        suffix=old[len(base(old)):].strip().strip('([])').strip()
        if suffix and suffix.casefold() not in str(unit).casefold() and suffix.casefold() not in alias.casefold():
            raise ValueError(f'The display name or value axis must retain unit {suffix!r}.')
        value_formula=ser._element.xpath('./c:val/c:numRef/c:f/text()')[0]
        sheet_name=value_formula.rsplit('!',1)[0].strip("'").replace("''","'")
        sheet=wb[sheet_name]
        if sheet_name not in metadata:
            col=sheet.max_column+2
            sheet.cell(1,col,'Source column');sheet.cell(1,col+1,'Display label')
            sheet.column_dimensions[get_column_letter(col)].width=35
            sheet.column_dimensions[get_column_letter(col+1)].width=22
            metadata[sheet_name]=(col,2)
        col,row=metadata[sheet_name]
        metadata[sheet_name]=(col,row+1)
        sheet.cell(row,col,old);sheet.cell(row,col+1,alias)
        tx=ser._element.xpath('./c:tx')[0]
        for child in list(tx):tx.remove(child)
        ref=OxmlElement('c:strRef');tx.append(ref)
        formula=OxmlElement('c:f');ref.append(formula)
        quoted=sheet_name.replace("'","''")
        formula.text=f"'{quoted}'!${get_column_letter(col+1)}${row}"
        cache=OxmlElement('c:strCache');ref.append(cache)
        n=OxmlElement('c:ptCount');n.set('val','1');cache.append(n)
        point=OxmlElement('c:pt');point.set('idx','0');cache.append(point)
        value=OxmlElement('c:v');value.text=alias;point.append(value)
    stream=BytesIO();wb.save(stream);part.blob=stream.getvalue()
