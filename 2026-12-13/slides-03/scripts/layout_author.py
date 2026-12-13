"""Build editable pages on the supplied master's own named layouts."""
import csv
import math
from pathlib import Path
from master_layout import resolve
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE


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


def fresh_sequence(prs,entries,ordered,constraints=None):
    selected=resolve(prs,entries,ordered,constraints or {})
    from palette import sample_colors
    sample_colors(prs,selected,entries)
    # Drop example slides and their relationships; keep the original master, theme,
    # layouts and media. New pages start with actual inherited placeholders.
    for node in list(prs.slides._sldIdLst):
        prs.part.drop_rel(node.rId)
        prs.slides._sldIdLst.remove(node)
    return [prs.slides.add_slide(layout) for layout in selected]
