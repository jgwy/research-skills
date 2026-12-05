"""Fill named text slots in a populated template with text from a source deck."""
import argparse
import json
from copy import deepcopy
from pathlib import Path

from keyed_chart import replace_keyed
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx import Presentation
from pptx.oxml.ns import qn


def slot(deck,page,name,kind):
    if type(page) is not int or not 1<=page<=len(deck.slides):
        raise ValueError(f'Unknown slide {page}')
    hits=[s for s in deck.slides[page-1].shapes if s.name==name]
    if len(hits)!=1 or not (hits[0].has_chart if kind=='chart' else hits[0].has_text_frame):
        raise ValueError(f'Expected one {kind} shape for slide {page}, {name}')
    return hits[0]


def assign(source,target):
    paragraphs=target.text_frame.paragraphs
    styles=[]
    for p in paragraphs:
        if p.runs and len({str(r._r.rPr.xml) if r._r.rPr is not None else '' for r in p.runs})>1:
            raise ValueError('Target has mixed inline styling. Split the template slot or retain it for manual editing.')
        rp=p.runs[0]._r.rPr if p.runs else None
        styles.append((deepcopy(p._p.pPr),deepcopy(rp),deepcopy(p._p.find(qn('a:endParaRPr')))))
    target.text_frame.clear()
    for i,src in enumerate(source.text_frame.paragraphs):
        p=target.text_frame.paragraphs[0] if i==0 else target.text_frame.add_paragraph()
        pprops,rprops,endprops=styles[min(i,len(styles)-1)]
        old=p._p.pPr
        if old is not None:
            p._p.remove(old)
        if pprops is not None:
            p._p.insert(0,deepcopy(pprops))
        if endprops is not None:
            oldend=p._p.find(qn('a:endParaRPr'))
            if oldend is not None:
                p._p.remove(oldend)
            p._p.append(deepcopy(endprops))
        for j,line in enumerate(src.text.split('\v')):
            if j:
                p.add_line_break()
            run=p.add_run()
            run.text=line
            if rprops is not None:
                run._r.insert(0,deepcopy(rprops))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for field in ('source','template','mapping','output','receipt'):
        ap.add_argument(field,type=Path)
    args=ap.parse_args()
    if args.output.resolve() in {args.template.resolve(),args.source.resolve()}:
        ap.error('Choose a distinct destination.')
    src,dst=Presentation(args.source),Presentation(args.template)
    rows=json.loads(args.mapping.read_text(encoding='utf-8'))
    used=set()
    log=[]
    copied_notes=set()
    kinds={XL_CHART_TYPE.COLUMN_CLUSTERED,XL_CHART_TYPE.BAR_CLUSTERED,XL_CHART_TYPE.LINE}
    for entry in rows:
        kind=entry.get('kind','text')
        if kind not in ('text','chart'):
            raise ValueError(f'Unknown mapping type {kind}')
        source=slot(src,*entry['source'],kind)
        target=slot(dst,*entry['target'],kind)
        key=tuple(entry['target'])
        if key in used:
            raise ValueError('Duplicate target '+str(key))
        used.add(key)
        target_slide=dst.slides[key[0]-1]
        item={**entry,'target_layout':target_slide.slide_layout.name}
        if kind=='chart':
            chart=source.chart
            if any(len(c.plots)!=1 or c.chart_type not in kinds for c in (chart,target.chart)):
                raise ValueError('Map a single native categorical line, column or bar plot.')
            if chart.plots[0].categories.depth>1:
                raise ValueError('Multilevel categories require a dedicated workbook mapping.')
            labels=[str(c.label) for c in chart.plots[0].categories]
            if len(labels)!=len(set(labels)):
                raise ValueError('Duplicate source categories require an explicit category mapping.')
            data=CategoryChartData()
            data.categories=labels
            names=[]
            for series in chart.series:
                names.append(series.name)
                data.add_series(series.name,series.values)
            item['categories']=labels
            item['series']=names
            replace_keyed(target.chart,data,names,labels,entry.get("series_styles"))
        else:
            item['old']=target.text
            assign(source,target)
            item['new']=target.text
        pair=(entry['source'][0],key[0])
        if entry.get('notes')=='append' and pair not in copied_notes:
            source_slide=src.slides[pair[0]-1]
            if source_slide.has_notes_slide and source_slide.notes_slide.notes_text_frame is not None:
                note=source_slide.notes_slide.notes_text_frame.text
                frame=target_slide.notes_slide.notes_text_frame
                if note and frame is not None:
                    p=frame.add_paragraph() if frame.text else frame.paragraphs[0]
                    p.text=note
                    item['notes_appended']=True
            copied_notes.add(pair)
        log.append(item)
    dst.save(args.output)
    args.receipt.write_text(json.dumps(log,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':
    main()
