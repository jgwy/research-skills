"""Preserve unequivocal series colors from a matched template example on the same layout."""
from collections import defaultdict
from copy import deepcopy
from pptx.oxml.ns import qn
from lxml.etree import tostring


def sample_colors(prs,layouts,entries):
    by_layout=defaultdict(list)
    for position,page in enumerate(prs.slides,1):
        for shape in page.shapes:
            if not shape.has_chart:continue
            for series in shape.chart.series:
                name=series.name
                if not name:continue
                sample=series._element.xpath('./c:spPr/a:solidFill | ./c:spPr/a:ln/a:solidFill | ./c:marker/c:spPr/a:solidFill')
                if not sample:continue
                fill=sample[0]
                if len(fill)!=1 or fill[0].tag not in (qn('a:srgbClr'),qn('a:schemeClr')):continue
                by_layout[page.slide_layout.part].append((position,shape.name,name,deepcopy(fill)))
    for layout,entry in zip(layouts,entries):
        options=by_layout.get(layout.part,[])
        if entry.get('template_layout_from'):
            options=[v for v in options if v[0]==entry['template_layout_from']]
        entry['_series_samples']=options


def apply_colors(chart,spec,examples):
    if not examples or spec.get('inherit_colors') is False:return []
    changes=[]
    for series in chart.series:
        label=series.name
        raw=next((k for k,v in (spec.get('display_names') or {}).items() if v==label),label)
        colors=spec.get('colors') or {}
        if not label or label in colors or raw in colors:continue
        styles=spec.get('series_styles') or {}
        wanted=styles.get(raw,styles.get(label,label))
        if raw!=label and label not in styles and raw not in styles and not any(old==label for _,_,old,_ in examples):
            wanted=raw
        if not wanted:continue
        matches=[(p,n,fill) for p,n,old,fill in examples if old.strip().casefold()==str(wanted).strip().casefold()]
        if not matches:continue
        keys={tostring(f[0],method='c14n',exclusive=True) for _,_,f in matches}
        if len(keys)!=1:continue
        slide,shape,fill=matches[0]
        is_line=spec.get('type')=='line'
        targets=[]
        if spec.get('type') in ('scatter','xy'):
            series.marker.format.fill.solid()
            series.marker.format.line.fill.solid()
            targets=series._element.xpath('./c:marker/c:spPr/a:solidFill|./c:marker/c:spPr/a:ln/a:solidFill')
        elif is_line:
            series.format.line.fill.solid()
            targets=series._element.xpath('./c:spPr/a:ln/a:solidFill')
        else:
            series.format.fill.solid()
            targets=series._element.xpath('./c:spPr/a:solidFill')
            targets+=series._element.xpath('./c:marker/c:spPr/a:solidFill')
        for target in targets:target.getparent().replace(target,deepcopy(fill))
        if targets:changes.append({'series':label,'template_slide':slide,'template_chart':shape,'source_series':wanted,
              'color_model':fill[0].tag.rsplit('}',1)[-1],'color_value':fill[0].get('val')})
    return changes
