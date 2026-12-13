"""LibreOffice export compatibility and independent plotted-marker checks."""
import math
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile
from lxml import etree as ET

C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"

def prepare_export(source, dest):
    """Normalize only sparse extent declarations in a private rendering copy."""
    changes = []
    with ZipFile(source) as original, ZipFile(dest, "w") as output:
        for info in original.infolist():
            data = original.read(info)
            if info.filename.startswith("ppt/charts/") and info.filename.endswith(".xml"):
                root = ET.fromstring(data)
                changed = False
                for plot in root.iter(C+"scatterChart"):
                    extents = []
                    for series in plot.findall(C+"ser"):
                        pair = []
                        for axis in ("xVal", "yVal"):
                            node = series.find(C+axis)
                            if node is None: break
                            count = node.find("./"+C+"numRef/"+C+"numCache/"+C+"ptCount")
                            if count is None: count = node.find("./"+C+"numLit/"+C+"ptCount")
                            if count is None: break
                            pair.append(count)
                        if len(pair)!=2:
                            extents=[]; break
                        extents.extend(pair)
                    if not extents: continue
                    n = max(int(item.get("val")) for item in extents)
                    for item in extents:
                        if int(item.get("val")) < n:
                            item.set("val",str(n)); changed=True
                if changed:
                    data = ET.tostring(root,encoding="UTF-8",xml_declaration=True,standalone=True)
                    changes.append(info.filename)
            output.writestr(info,data)
    return changes


def scale_bounds(axis):
    if axis is None: return None
    scaling = axis.find(C+"scaling")
    if scaling is None or scaling.find(C+"logBase") is not None: return None
    a,b = scaling.find(C+"min"),scaling.find(C+"max")
    if a is None or b is None: return None
    lo,hi=float(a.get("val")),float(b.get("val"))
    flip=scaling.find(C+"orientation")
    return (hi,lo) if flip is not None and flip.get("val")=="maxMin" else (lo,hi)


def grid_bounds(drawings, chart_box):
    left,top,right,bottom=chart_box
    spans=defaultdict(list)
    for obj in drawings:
        box=obj["rect"]
        if not obj.get("color") or box.height>.25 or box.width<(right-left)*.25:
            continue
        if left-1<=box.x0<=box.x1<=right+1 and top-1<=box.y0<=bottom+1:
            spans[(round(box.x0,1),round(box.x1,1))].append(round(box.y0,1))
    if spans:
        (a,b),ys=max(spans.items(),key=lambda pair:len(set(pair[1])))
        ys=sorted(set(ys))
        if len(ys)>=3:
            return (a,ys[0],b,ys[-1])
    return None


def inspect_pdf(deck, preview):
    """Verify explicitly calibrated linear charts with colored markers and frame gridlines."""
    try:import fitz
    except ImportError:return [{"status":"unmeasured","reason":"PyMuPDF unavailable"}]
    from pptx import Presentation
    prs=Presentation(deck);reports=[]
    with fitz.open(preview) as pdf:
        for page_index,slide in enumerate(prs.slides):
            if page_index>=len(pdf): break
            page=pdf[page_index]; drawings=None
            for sh in slide.shapes:
                if not sh.has_chart: continue
                chart=sh.chart
                if len(chart.plots)!=1 or not chart.plots[0]._element.tag.endswith("}scatterChart"): continue
                row={"page":page_index+1,"chart":sh.name,"series":[]}
                reports.append(row)
                if drawings is None:drawings=page.get_drawings()
                sx=page.rect.width/prs.slide_width;sy=page.rect.height/prs.slide_height
                grid=grid_bounds(drawings,(sh.left*sx,sh.top*sy,(sh.left+sh.width)*sx,(sh.top+sh.height)*sy))
                ids=[v.get("val") for v in chart.plots[0]._element.findall(C+"axId")]
                axes={a.find(C+"axId").get("val"):a for a in chart._chartSpace.iter(C+"valAx")}
                bounds=[scale_bounds(axes.get(i)) for i in ids]
                if not grid or len(bounds)!=2 or any(not b or b[0]==b[1] for b in bounds):
                    row.update(status="unmeasured",reason="Need explicit linear bounds and identifiable grid");continue
                l,t,r,b=grid; (xl,xh),(yl,yh)=bounds
                # A partial grid that ends before an axis limit is unsuitable for checking coordinates.
                # Confirm calibration with numeric tick labels on both axes before using it.
                words=page.get_text("words",clip=page.rect)
                def has_ticks(lo,hi,edge0,edge1,horiz):
                    ticks=set()
                    for word in words:
                        try:v=float(word[4].replace("−","-").replace(",",""))
                        except ValueError:continue
                        pos=(word[0]+word[2])/2 if horiz else (word[1]+word[3])/2
                        other=(word[1]+word[3])/2 if horiz else (word[0]+word[2])/2
                        if (horiz and not t-22<=other<=b+22) or (not horiz and not l-30<=other<=r+30):continue
                        if min(lo,hi)<=v<=max(lo,hi) and abs(pos-(edge0+(v-lo)*(edge1-edge0)/(hi-lo)))<3.2:ticks.add(v)
                    return len(ticks)>=2
                if not has_ticks(xl,xh,l,r,True) or not has_ticks(yl,yh,b,t,False):
                    row.update(status="unmeasured",reason="Grid does not match visible tick labels");continue
                for s in chart.series:
                    desc={"name":s.name}
                    row["series"].append(desc)
                    rgb=s._element.xpath("./c:marker/c:spPr/a:solidFill/a:srgbClr")
                    symbol=s._element.xpath("./c:marker/c:symbol")
                    sizes=s._element.xpath("./c:marker/c:size")
                    if not rgb or not sizes or not symbol or symbol[0].get("val") not in {"circle","square","diamond","triangle"}:
                        desc.update(status="unmeasured",reason="No explicit filled marker properties");continue
                    col=tuple(int(rgb[0].get("val")[i:i+2],16)/255 for i in (0,2,4));size=float(sizes[0].get("val"))
                    xs=s._element.find(C+"xVal");ys=s._element.find(C+"yVal")
                    if xs is None or ys is None:
                        desc.update(status="unmeasured",reason="Missing numeric coordinate cache");continue
                    expected=[]
                    for i in range(min(xs.ptCount_val,ys.ptCount_val)):
                        x,y=xs.pt_v(i),ys.pt_v(i)
                        if x is None or y is None:continue
                        a=(x-xl)/(xh-xl);v=(y-yl)/(yh-yl)
                        if 0<=a<=1 and 0<=v<=1:expected.append((l+a*(r-l),b-v*(b-t)))
                    candidates=[]
                    for obj in drawings:
                        box=obj["rect"];ink=obj.get("fill")
                        if not ink or len(ink)!=3 or max(abs(v-w) for v,w in zip(ink,col))>.015:continue
                        if not (size*.48<=box.width<=size*1.5 and size*.48<=box.height<=size*1.5):continue
                        a=(box.x0+box.x1)/2;v=(box.y0+box.y1)/2
                        if l-1.5<=a<=r+1.5 and t-1.5<=v<=b+1.5:candidates.append((a,v))
                    cells=defaultdict(list)
                    for point in candidates:cells[(int(point[0]//2),int(point[1]//2))].append(point)
                    distances=[]
                    for a,v in expected:
                        ix,iy=int(a//2),int(v//2)
                        near=[pt for dx in (-1,0,1) for dy in (-1,0,1) for pt in cells[ix+dx,iy+dy]]
                        if near:
                            pt=min(near,key=lambda p:math.hypot(a-p[0],v-p[1]))
                            dist=math.hypot(a-pt[0],v-pt[1])
                            if dist<=1.8:
                                cells[int(pt[0]//2),int(pt[1]//2)].remove(pt);distances.append(dist)
                    desc.update(expected=len(expected),rendered_at_expected_coordinates=len(distances),
                                detected_inside_plot=len(candidates),max_center_offset_pt=round(max(distances,default=0),3),
                                status="pass" if len(distances)==len(expected) else "incomplete")
                states=[s["status"] for s in row["series"]]
                row["status"]="incomplete" if "incomplete" in states else ("pass" if states and all(s=="pass" for s in states) else "unmeasured")
    return reports
