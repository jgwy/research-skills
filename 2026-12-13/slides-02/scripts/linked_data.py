"""Resolve native chart formulas to actual embedded values before sharing a deck."""
from io import BytesIO
from math import isclose
from pathlib import Path
from zipfile import BadZipFile
import json

from pptx import Presentation
from pptx.oxml.ns import qn


def matching(a,b,numeric):
    if a is None or b is None:
        return a is b
    if not numeric:
        return str(a)==str(b)
    if not isinstance(b,(float,int)) or isinstance(b,bool):
        return False
    try:
        return isclose(float(a),float(b),rel_tol=1e-11,abs_tol=1e-12)
    except (ValueError,TypeError):
        return False


def inspect_range(series, field, book):
    from openpyxl.utils.cell import range_boundaries
    from openpyxl.utils.datetime import to_excel
    from datetime import datetime, date
    data=series._element.find(qn('c:'+field))
    if data is None:
        return
    ref=data.find(qn('c:numRef'))
    numeric=ref is not None
    if not numeric:
        ref=data.find(qn('c:strRef'))
    if ref is None:
        if field=='tx' and data.find(qn('c:v')) is not None:
            return
        raise ValueError(f'{field}: no direct embedded worksheet reference')
    formula=ref.findtext(qn('c:f'))
    cache=ref.find(qn('c:numCache' if numeric else 'c:strCache'))
    if not formula or cache is None:
        raise ValueError(f'{field}: formula or cache missing')
    sheet,coords=formula.rsplit('!',1)
    if sheet.startswith("'") and sheet.endswith("'"):
        sheet=sheet[1:-1].replace("''","'")
    if sheet not in book.sheetnames:
        raise ValueError(f'Cannot resolve sheet {sheet!r}')
    left,top,right,bottom=range_boundaries(coords)
    if (left!=right and top!=bottom) or None in (left,top,right,bottom):
        raise ValueError('Select a single row or column within the workbook.')
    count=(bottom-top+1)*(right-left+1)
    if count>200000:
        raise ValueError('Formula exceeds the supported chart range.')
    rows=book[sheet].iter_rows(min_row=top,max_row=bottom,min_col=left,max_col=right)
    cache_index={int(pt.get('idx')):pt.findtext(qn('c:v')) or None for pt in cache.findall(qn('c:pt'))}
    result={'field':field,'formula':formula,'checked_cells':0,'conflicts':[]}
    for i,cell in enumerate(cell for row in rows for cell in row):
        actual=cell.value
        if isinstance(actual,(datetime,date)):
            actual=to_excel(actual,book.epoch)
        cached=cache_index.get(i)
        result['checked_cells']+=1
        if not matching(cached,actual,numeric):
            result['conflicts'].append({'index':i,'native':cached,'workbook':str(actual)})
    out_of_bounds=[i for i,v in cache_index.items() if v is not None and (i<0 or i>=count)]
    if out_of_bounds:
        result['conflicts'].append({'unreferenced_point_indices':out_of_bounds})
    if count!=result['checked_cells']:
        raise ValueError(f'{formula}: incomplete worksheet range')
    return result


def linked_data(prs):
    """Return row-level discrepancies without changing chart or workbook content."""
    results=[]
    for page_number,page in enumerate(prs.slides,1):
        for shape in page.shapes:
            if not shape.has_chart:
                continue
            item={'page':page_number,'chart':shape.name,'status':'unmeasured','ranges':[]}
            results.append(item)
            try:
                from openpyxl import load_workbook
                chart=shape.chart
                xlsx=chart.part.chart_workbook.xlsx_part
                if xlsx is None:
                    item['reason']='No embedded workbook.'
                    continue
                book=load_workbook(BytesIO(xlsx.blob),data_only=True,read_only=True)
                try:
                    for series in chart.series:
                        for field in ('tx','cat','val','xVal','yVal','bubbleSize'):
                            data=inspect_range(series,field,book)
                            if data:
                                item['ranges'].append({'series':series.name,**data})
                finally:
                    book.close()
                if item['ranges']:
                    item['status']='conflict' if any(x['conflicts'] for x in item['ranges']) else 'consistent'
            except (ImportError,KeyError,ValueError,IndexError,AttributeError,TypeError,BadZipFile,OSError) as exc:
                item['reason']=str(exc)
    return results


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('deck',type=Path)
    print(json.dumps(linked_data(Presentation(parser.parse_args().deck)),ensure_ascii=False,indent=2))
