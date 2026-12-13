"""Insert a native Excel-backed chart in a reserved shape, or refresh one in place."""
from keyed_chart import replace_keyed
from category_axis import align_axis, axis_state

import argparse
import csv
import json
import math
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE

TYPES={'column': XL_CHART_TYPE.COLUMN_CLUSTERED,'bar': XL_CHART_TYPE.BAR_CLUSTERED,'line': XL_CHART_TYPE.LINE}


def read_csv(source):
    with source.open(encoding='utf-8-sig',newline='') as stream:
        rows=list(csv.reader(stream))
    if len(rows)<2 or len(rows[0])<2 or any(not x.strip() for x in rows[0]) or len(set(rows[0]))!=len(rows[0]):
        raise ValueError('Use one categorical column and one or more distinct named value columns.')
    header=rows[0]
    labels=[]
    values=[[] for _ in header[1:]]
    for rownum,row in enumerate(rows[1:],2):
        if len(row)!=len(header) or not row[0].strip():
            raise ValueError(f'Missing category or unequal column count at row {rownum}')
        labels.append(row[0])
        for index,val in enumerate(row[1:]):
            value=float(val) if val.strip() else None
            if value is not None and not math.isfinite(value):
                raise ValueError(f'Non-finite cell at row {rownum}, column {index+2}')
            values[index].append(value)
    if len(set(labels))!=len(labels):
        raise ValueError('Repeated categorical labels require a unique condition or a different chart type.')
    if any(all(v is None for v in series) for series in values):
        raise ValueError('A series has no observations.')
    data=CategoryChartData()
    data.categories=labels
    for name,series in zip(header[1:],values):
        data.add_series(name,series)
    return data,header,labels,values


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('deck',type=Path)
    parser.add_argument('csv',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--slide',type=int,required=True)
    parser.add_argument('--shape',required=True)
    parser.add_argument('--mode',choices=['insert','refresh'],required=True)
    parser.add_argument('--type',choices=TYPES,default='column')
    parser.add_argument('--unit',required=True)
    parser.add_argument('--source',required=True,help='Original table, figure or dataset locator')
    parser.add_argument('--receipt',type=Path,required=True)
    parser.add_argument('--captions',type=Path,help='JSON array of shape, before, after for source-linked caption updates')
    args=parser.parse_args()
    if args.deck.resolve()==args.output.resolve():
        parser.error('Choose a new presentation filename.')
    prs=Presentation(args.deck)
    if not 1<=args.slide<=len(prs.slides):
        parser.error('Unknown slide number.')
    slide=prs.slides[args.slide-1]
    matches=[s for s in slide.shapes if s.name==args.shape]
    if len(matches)!=1:
        parser.error(f'Found {len(matches)} matching shape names on slide {args.slide}.')
    target=matches[0]
    data,header,labels,values=read_csv(args.csv)
    if args.mode=='refresh':
        if not target.has_chart:
            parser.error('Refresh requires an existing chart.')
        chart=target.chart
        if len(chart.plots)!=1 or chart.chart_type not in TYPES.values():
            parser.error('Use a single category plot: clustered bar/column or line.')
        replace_keyed(chart, data, header[1:], labels)
    else:
        if target.has_chart or target.has_table:
            parser.error('Select a reserved empty shape for chart placement.')
        if target.has_text_frame and target.text.strip():
            parser.error('The reserved shape has text. Confirm and clear it, or choose an empty slot.')
        if target.shape_type not in (1,14,17):
            parser.error('Select an empty text, auto shape or content placeholder.')
        placed=slide.shapes.add_chart(TYPES[args.type],target.left,target.top,target.width,target.height,data)
        placed.name=args.shape
        # Preserve the slot's stacking order relative to the surrounding figure/caption.
        target._element.addprevious(placed._element)
        target._element.getparent().remove(target._element)
        chart=placed.chart
        chart.has_legend=len(header)>2
    original_axis=axis_state(chart)
    chart.value_axis.has_title=True
    chart.value_axis.axis_title.text_frame.text=args.unit
    scales=align_axis(chart,{})
    if scales: scales['before']=original_axis
    caption_changes=[]
    if args.captions:
        for action in json.loads(args.captions.read_text(encoding="utf-8")):
            found=[s for s in slide.shapes if s.name==action['shape'] and s.has_text_frame]
            if len(found)!=1 or not action['before'] or found[0].text.count(action['before'])!=1:
                parser.error('Caption shape or original wording does not match uniquely: '+action['shape'])
            runs=[run for p in found[0].text_frame.paragraphs for run in p.runs if action['before'] in run.text]
            if len(runs)!=1:
                parser.error('Caption correction crosses formatting boundaries. Use a shorter exact anchor.')
            runs[0].text=runs[0].text.replace(action['before'],action['after'],1)
            caption_changes.append(action)
    prs.save(args.output)
    record={'slide':args.slide,'shape':args.shape,'mode':args.mode,'source':args.source,'csv':args.csv.name,
            'unit':args.unit,'value_axis':scales,'category_column':header[0],'series':header[1:],'categories':labels,
            'caption_changes':caption_changes,'missing_cells':sum(v is None for s in values for v in s),'output':args.output.name}
    args.receipt.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':
    main()
