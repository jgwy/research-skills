"""Refresh a single flat category plot. Match formatting by series and category keys."""
from copy import deepcopy

from pptx.oxml.ns import qn


def remap_points(parent, before, after, query):
    indices = {label: i for i, label in enumerate(after)}
    for node in parent.xpath(query):
        idx = node.find(qn("c:idx"))
        if idx is None:
            continue
        ordinal = int(idx.get("val"))
        label = before[ordinal] if 0 <= ordinal < len(before) else None
        if label not in indices:
            node.getparent().remove(node)
        else:
            idx.set("val", str(indices[label]))


def replace_keyed(chart, data, names, labels):
    plot = chart.plots[0]
    old_labels = [str(c.label) for c in plot.categories]
    if plot.categories.depth > 1 or len(set(old_labels)) != len(old_labels):
        raise ValueError("Unique, flat category labels are required to match individual point styling.")
    originals = {s.name: deepcopy(s._element) for s in chart.series}
    if len(originals) != len(chart.series) or len(set(names)) != len(names):
        raise ValueError("Series names must uniquely identify the source and target.")
    if any(s.xpath(".//c:errBars//c:numRef|.//c:errBars//c:numLit|.//c:dLbl//c:strRef") for s in originals.values()):
        raise ValueError("Provide revised source ranges for custom error bars or linked labels.")
    next_index = 1 + max((s.idx.val for s in originals.values()), default=-1)
    chart.replace_data(data)
    for order, (current, name) in enumerate(zip(list(chart.series), names)):
        current = current._element
        if name in originals:
            fixed = originals[name]
            for tag in ("tx", "cat", "val"):
                fresh = current.find(qn("c:" + tag))
                old = fixed.find(qn("c:" + tag))
                if fresh is not None and old is not None:
                    fixed.replace(old, deepcopy(fresh))
                elif fresh is not None:
                    getattr(fixed, "_insert_" + tag)(deepcopy(fresh))
                elif old is not None:
                    fixed.remove(old)
            remap_points(fixed, old_labels, labels, "./c:dPt|./c:dLbls/c:dLbl")
        else:
            fixed = deepcopy(current)
            for child in list(fixed):
                if child.tag not in {qn("c:" + t) for t in ("idx", "order", "tx", "cat", "val")}:
                    fixed.remove(child)
            fixed.idx.val = next_index
            next_index += 1
        fixed.order.val = order
        current.getparent().replace(current, fixed)
    remap_points(plot._element, old_labels, labels, "./c:dLbls/c:dLbl")
