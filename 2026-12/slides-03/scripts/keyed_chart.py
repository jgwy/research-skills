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


def resolve_styles(originals, names, overrides):
    """Bind new series names to old visual identities before changing the workbook."""
    old = set(originals)
    matches = {name: name for name in names if name in old}
    if overrides is not None and not isinstance(overrides, dict):
        raise ValueError("series_styles must map new series names to old names or null for a new style.")
    for name, prior in (overrides or {}).items():
        if name not in names or (prior is not None and prior not in old):
            raise ValueError(f"Unknown series in style mapping: {name!r} -> {prior!r}")
        if name in matches and prior != name:
            raise ValueError(f"Existing series {name!r} already has a matching style.")
        matches[name] = prior
    claimed = [prior for prior in matches.values() if prior is not None]
    if len(claimed) != len(set(claimed)):
        raise ValueError("One original series style was assigned to multiple series.")
    remaining_old = old - set(claimed)
    remaining_new = [name for name in names if name not in matches]
    if len(remaining_old) == len(remaining_new) == 1:
        matches[remaining_new[0]] = remaining_old.pop()
    elif remaining_old and remaining_new:
        raise ValueError(f"Ambiguous series rename. Supply series_styles for {remaining_new} "
                         f"using original names {sorted(remaining_old)} or null for a new style.")
    return matches


def replace_keyed(chart, data, names, labels, series_styles=None):
    plot = chart.plots[0]
    old_labels = [str(c.label) for c in plot.categories]
    if plot.categories.depth > 1 or len(set(old_labels)) != len(old_labels):
        raise ValueError("Unique, flat category labels are required to match individual point styling.")
    originals = {s.name: deepcopy(s._element) for s in chart.series}
    if len(originals) != len(chart.series) or len(set(names)) != len(names):
        raise ValueError("Series names must uniquely identify the source and target.")
    if any(s.xpath(".//c:errBars//c:numRef|.//c:errBars//c:numLit|.//c:dLbl//c:strRef") for s in originals.values()):
        raise ValueError("Provide revised source ranges for custom error bars or linked labels.")
    bindings = resolve_styles(originals, names, series_styles)
    next_index = 1 + max((s.idx.val for s in originals.values()), default=-1)
    chart.replace_data(data)
    for order, (current, name) in enumerate(zip(list(chart.series), names)):
        current = current._element
        previous = bindings.get(name)
        if previous is not None:
            fixed = originals[previous]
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
