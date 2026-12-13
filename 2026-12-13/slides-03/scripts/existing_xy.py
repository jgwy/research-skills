"""Refresh a native scatter frame and retain its series identities and numeric axes."""
from copy import deepcopy
from math import isfinite

from pptx.chart.axis import ValueAxis
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement

from keyed_chart import resolve_styles, remap_points


def xy_axes(chart):
    """Identify the axes by the plot's X and Y references, even with reversed XML order."""
    plot = chart.plots[0]._element
    ids = plot.xpath('./c:axId/@val')
    axes = chart._chartSpace.xpath('./c:chart/c:plotArea/c:valAx')
    by_id = {a.find(qn('c:axId')).get('val'): a for a in axes}
    if len(ids) != 2 or len(set(ids)) != 2 or any(k not in by_id for k in ids):
        raise ValueError('Expected a native scatter plot with two numerical axis references.')
    return [ValueAxis(by_id[k]) for k in ids]


def reconcile_axis(axis, prefix, values, spec):
    """Retain compatible scale settings. Release obsolete template bounds independently."""
    left, right = min(values), max(values)
    saved = [axis.minimum_scale, axis.maximum_scale, axis.major_unit]
    options = [prefix + '_' + name for name in ('min','max','step')]
    low, high, step = [float(spec[k]) if k in spec else value for k,value in zip(options,saved)]
    log_axis = bool(axis._element.xpath('./c:scaling/c:logBase'))
    if not all(isfinite(v) for v in (low,high,step) if v is not None) or (step is not None and step <= 0):
        raise ValueError(f'Provide finite {prefix} bounds and a positive interval.')
    if log_axis and any(v <= 0 for v in (left,low,high) if v is not None):
        raise ValueError(f'A logarithmic {prefix} axis requires strictly positive values.')
    if low is not None and left < low:
        if options[0] in spec:
            raise ValueError(f'{options[0]} would hide the observed minimum {left:g}.')
        low = None
    if high is not None and right > high:
        if options[1] in spec:
            raise ValueError(f'{options[1]} would hide the observed maximum {right:g}.')
        high = None
    if low is not None and high is not None and low >= high:
        raise ValueError(f'{prefix} bounds must increase.')
    if options[2] not in spec and step and not log_axis:
        span = (right if high is None else high) - (left if low is None else low)
        if span > 0 and (span/step < 1 or span/step > 25):
            step = None
    applied = [low,high,step]
    for key,before,after in zip(('minimum_scale','maximum_scale','major_unit'),saved,applied):
        if before != after:
            setattr(axis,key,after)
    if step != saved[2]:
        axis.minor_unit = None
    return {'limits':[left,right],'before_min_max_step':saved,'after_min_max_step':applied}


def gaps(chart):
    """Keep absent Y observations blank on line-connected scatter plots."""
    parent = chart._chartSpace.chart
    element = parent.find(qn('c:dispBlanksAs'))
    if element is None:
        element = OxmlElement('c:dispBlanksAs')
        parent.insert_element_before(element, 'c:showDLblsOverMax', 'c:extLst')
    element.set('val','gap')


def match_points(node, old, points):
    if not node.xpath('./c:dPt|./c:dLbls/c:dLbl'):
        return
    before = {}
    for point in old.xpath('./c:xVal//c:pt'):
        before[int(point.get('idx'))] = float(point.find(qn('c:v')).text)
    after = [x for x,_ in points]
    if not before or len(set(before.values())) != len(before) or len(set(after)) != len(after):
        raise ValueError('Point-specific formatting requires unambiguous numeric X coordinates.')
    remap_points(node,[before.get(i) for i in range(max(before)+1)],after,'./c:dPt|./c:dLbls/c:dLbl')


def replace_xy(chart, data, measurements, labels, spec):
    """Place fresh worksheet links and caches into matched copies of the styled series."""
    plot = chart.plots[0]._element
    originals = {s.name:deepcopy(s._element) for s in chart.series}
    if len(originals) != len(chart.series):
        raise ValueError('The slide uses duplicate series names. Name each visual identity separately.')
    if plot.xpath('.//c:errBars//c:numRef|.//c:errBars//c:numLit|.//c:dLbl//c:tx|.//c:trendlineLbl//c:tx|.//c:extLst//*[local-name()="datalabelsRange"]'):
        raise ValueError('Review linked labels, custom error ranges and trend captions against the new observations first.')
    if plot.xpath('./c:dLbls/c:dLbl'):
        raise ValueError('Chart-wide point labels need individual verification for the new X schedules.')
    overrides = spec.get('series_styles') or {}
    bindings = {}
    for raw, shown in zip(measurements,labels):
        if raw in overrides or shown in overrides:
            bindings[raw] = overrides.get(raw,overrides.get(shown))
        elif raw not in originals and shown in originals:
            bindings[raw] = shown
    if set(overrides) - set(measurements) - set(labels):
        raise ValueError('Each series_styles key must be an input column, group or displayed series.')
    matches = resolve_styles(originals, list(measurements), bindings)
    next_idx = max((el.idx.val for el in originals.values()), default=-1)+1
    chart.replace_data(data)
    report = []
    for i,(fresh,raw,shown) in enumerate(zip(list(chart.series),measurements,labels)):
        node = fresh._element
        old = matches.get(raw)
        if old is not None:
            styled = originals[old]
            match_points(styled,styled,measurements[raw])
            for tag in ('tx','xVal','yVal'):
                getattr(styled,'_remove_'+tag)()
                getattr(styled,'_insert_'+tag)(deepcopy(node.find(qn('c:'+tag))))
        else:
            styled = deepcopy(node)
            for child in list(styled):
                if child.tag not in {qn('c:'+t) for t in ('idx','order','tx','xVal','yVal')}:
                    styled.remove(child)
            styled.idx.val = next_idx
            next_idx += 1
        styled.order.val = i
        node.getparent().replace(node,styled)
        report.append({'source':raw,'display':shown,'template_series':old,'palette_index':styled.idx.val})
    return report


def series_ink(series):
    """Report direct colors and theme references without inferring an RGB conversion."""
    ink = {}
    for key,path in [('line','./c:spPr/a:ln'), ('marker','./c:marker/c:spPr'),
                     ('outline','./c:marker/c:spPr/a:ln')]:
        colors = series._element.xpath(path+'/a:solidFill/*')
        if colors:
            ink[key] = {colors[0].tag.split('}')[-1]: colors[0].get('val')}
    return ink
