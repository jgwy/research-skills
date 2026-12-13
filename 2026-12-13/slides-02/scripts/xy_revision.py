"""Refresh native scatter coordinates and the slide claims that depend on them."""
import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import XyChartData


def one_shape(slide, name):
    matches = [shape for shape in slide.shapes if shape.name == name]
    if len(matches) != 1:
        raise ValueError(f"Expected one shape named {name!r}, found {len(matches)}")
    return matches[0]


def source_series(spec, directory):
    rows = defaultdict(list)
    with (directory / spec["csv"]).open(encoding="utf-8-sig", newline="") as stream:
        table = csv.DictReader(stream)
        columns = [spec[key] for key in ("series_column", "x_column", "y_column")]
        if not set(columns).issubset(table.fieldnames or []):
            raise ValueError(f"Missing selected columns: {columns}")
        for line, row in enumerate(table, 2):
            name, raw_x, raw_y = [str(row[column] or "").strip() for column in columns]
            if not name or not raw_x:
                raise ValueError(f"Missing numeric X coordinate or series identity on row {line}")
            x = float(raw_x)
            y = float(raw_y) if raw_y else None
            if not math.isfinite(x) or (y is not None and not math.isfinite(y)):
                raise ValueError(f"Nonfinite coordinate on row {line}")
            rows[name].append((x, y))
    return rows


def replace_phrase(frame, old, new):
    if not old or sum(p.text.count(old) for p in frame.paragraphs) != 1:
        raise ValueError(f"Expected one matching phrase in the targeted object: {old!r}")
    paragraph = next(p for p in frame.paragraphs if old in p.text)
    start = paragraph.text.index(old)
    stop = start + len(old)
    from pptx.oxml.ns import qn
    # Paragraph.text contains a vertical tab at each native soft break.
    # Account for that space while leaving the break and fields in place.
    if any(c in old or c in new for c in ('\n','\r','\v')):
        raise ValueError('Use one before/after operation per side of a line break.')
    offset=0
    edits=[]
    runs=iter(paragraph.runs)
    for node in paragraph._p:
        if node.tag==qn('a:r'):
            run=next(runs)
            text=run.text
            end=offset+len(text)
            if offset<stop and start<end:
                edits.append((run,text[:max(0,start-offset)],text[max(0,stop-offset):]))
        elif node.tag in (qn('a:fld'),qn('a:br')):
            size=len(node.findtext(qn('a:t'),'')) if node.tag==qn('a:fld') else 1
            end=offset+size
            if offset<stop and start<end:
                raise ValueError('Select a phrase outside a field and on one side of the break.')
        else:continue
        offset=end
    if offset!=len(paragraph.text) or not edits:raise ValueError('Unresolved native paragraph structure.')
    for i,(run,prefix,suffix) in enumerate(edits):
        run.text=prefix+(new if i==0 else '')+suffix


def get_slide(prs, number):
    if type(number) is not int or not 1 <= number <= len(prs.slides):
        raise ValueError(f"Slide number outside this presentation: {number}")
    return prs.slides[number - 1]


def apply_chart(prs, spec, directory):
    target = one_shape(get_slide(prs, spec["slide"]), spec["shape"])
    if not target.has_chart:
        raise ValueError("Target does not contain a native chart")
    chart = target.chart
    if len(chart.plots) != 1 or not chart.plots[0]._element.tag.endswith("}scatterChart"):
        raise ValueError("Select one existing XY scatter plot")
    source = source_series(spec, directory)
    names = [s.name for s in chart.series]
    if len(set(names)) != len(names) or set(names) != set(source):
        raise ValueError("The CSV series identities must match existing series names exactly")
    if chart.plots[0]._element.xpath(".//c:errBars|.//c:trendline|.//c:dPt|.//c:dLbl|.//c:externalData"):
        raise ValueError("This chart has dependent error bars, trends or point overrides. Update their source ranges or point identities explicitly.")
    data = XyChartData()
    for name in names:
        ser = data.add_series(name)
        for x, y in source[name]:
            ser.add_data_point(x, y)
    chart.replace_data(data)
    return {"slide": spec["slide"], "shape": spec["shape"], "source": spec["source"],
                    "csv": Path(spec["csv"]).name, "change": "Refreshed numeric X/Y caches and linked workbook",
                    "units": {"x": spec["x_unit"], "y": spec["y_unit"]},
                    "rows_per_series": {n: len(source[n]) for n in names}}


def apply(base, plan, dest, receipt):
    if base.resolve() == dest.resolve():
        raise ValueError("Select a distinct output presentation")
    plan_data = json.loads(plan.read_text(encoding="utf-8"))
    spec = plan_data["chart"]
    prs = Presentation(base)
    records = [apply_chart(prs, spec, plan.parent)]
    for edit in plan_data.get("text_edits", []):
        slide = get_slide(prs, edit["slide"])
        if edit.get("target") == "notes":
            frame = slide.notes_slide.notes_text_frame
            label = "Speaker notes"
        else:
            label = edit["shape"]
            frame = one_shape(slide, label).text_frame
        replace_phrase(frame, edit["before"], edit["after"])
        records.append(dict(slide=edit["slide"], shape=label, source=edit["source"],
                            change="Updated source-linked phrase", before=edit["before"], after=edit["after"]))
    dest.parent.mkdir(parents=True, exist_ok=True)
    prs.save(dest)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("base", "plan", "dest", "receipt"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    apply(args.base, args.plan, args.dest, args.receipt)
