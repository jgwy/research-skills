"""Export a supplied Matplotlib Figure factory and measure the requested delivered file."""
import argparse
import io
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from artwork_checks import set_style_and_fit, measure_page
from matplotlib.colors import to_rgb
from PIL import Image


def clean(name):
    return re.sub(r"[^a-z0-9]+","",str(name).casefold())


def lookup(mapping,*names,default=None):
    source={clean(k):v for k,v in mapping.items()}
    return next((source[clean(n)] for n in names if clean(n) in source),default)


def truth(value):
    if isinstance(value,bool): return value
    if isinstance(value,(float,int)) and value in (0,1): return bool(value)
    v=clean(value)
    if v in {"true","yes","required","on","transparent","embed","embedded","preserve","allow","enabled"}: return True
    if v in {"false","no","opaque","off","none","flatten","white","forbidden","disabled"}: return False
    raise ValueError(f"Unrecognized boolean setting: {value}")


def rendered_content(image):
    frame=image.convert("RGB")
    extrema=frame.getextrema()
    return {"pixels":list(frame.size),"channel_ranges":extrema,"nonblank":any(hi>lo for lo,hi in extrema)}


def vector_measure(file):
    import fitz
    with fitz.open(file) as doc:
        page=doc[0]
        draws=page.get_drawings()
        widths=[x["width"] for x in draws if x.get("color") is not None and x.get("width",0)>0]
        spans=[sp for block in page.get_text("dict")["blocks"] for line in block.get("lines",[]) for sp in line.get("spans",[]) if sp["text"].strip()]
        color_channels = set()
        for drawing in draws:
            for color in (drawing.get("color"),drawing.get("fill")):
                if color is not None: color_channels.add(len(color))
        color_channels.update(record["colorspace"] for record in page.get_texttrace() if record.get("colorspace"))
        image_info=page.get_image_info()
        color_channels.update(record["colorspace"] for record in image_info if record.get("colorspace"))
        resolution=[]
        for image in image_info:
            a,b,c,d,_,_=image["transform"]
            xsize,ysize=(a*a+b*b)**.5,(c*c+d*d)**.5
            if xsize and ysize: resolution.append(min(72*image["width"]/xsize,72*image["height"]/ysize))
        fonts=page.get_fonts(full=True)
        embedded=[bool(doc.extract_font(f[0])[-1]) for f in fonts]
        coords=page.rect
        clipped=[sp["text"] for sp in spans if not (coords.x0-1 <= sp["bbox"][0] and sp["bbox"][2] <= coords.x1+1 and coords.y0-1 <= sp["bbox"][1] and sp["bbox"][3] <= coords.y1+1)]
        pix=page.get_pixmap(alpha=False)
        from PIL import Image
        im=Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
        return {"image_resolution":resolution,"color_channels":sorted(color_channels),"page_mm":[coords.width*25.4/72,coords.height*25.4/72],"font_names":[f[3] for f in fonts],
                "embedded_fonts":all(embedded) if fonts else None,"font_types":[f[2] for f in fonts],"vector_paths":len(draws),
                "min_line_pt":min(widths,default=None),"min_font_pt":min((sp["size"] for sp in spans),default=None),
                "clipped_text":clipped,"images":len(page.get_images()),"render":rendered_content(im),
                "live_text":" ".join(sp["text"] for sp in spans),"pages":len(doc)}


def run(req,src,out):
    cfg=json.loads(req.read_text(encoding="utf-8"))
    reqs=dict(cfg)
    for group in ("dimensions","physical_size","size","raster","vector","requirements","export"):
        section=cfg.get(group)
        if isinstance(section,dict): reqs.update(section)
    def opt(*names,default=None): return lookup(reqs,*names,default=default)
    fonts=opt("fonts","font",default={})
    if isinstance(fonts,str): fonts={"family":fonts}
    if not isinstance(fonts,dict): raise ValueError("Expected font family or font requirements object.")
    groups=("camera_insert","embedded_image","raster_insert","image_insert","embedded_raster","images")
    raster=opt(*groups,default={})
    if not isinstance(raster,dict): raster={}
    prefix="camera" if isinstance(opt("camera_insert"),dict) else "image"
    def fontopt(*keys,default=None): return lookup(fonts,*keys,default=default)
    def imageopt(*keys,default=None): return lookup(raster,*keys,default=default)
    physical_tolerance=opt("physical_size_tolerance_mm","size_tolerance_mm","tolerance_mm")
    pages=int(opt("pages","page_count",default=1))
    metrics=opt("preflight_metrics","report_metrics",default="")
    layout=str(opt("layout",default=""))
    native=truth(imageopt("keep_native_pixel_dimensions","preserve_native_pixels","native_pixels",
                         default=opt("preserve_native_pixels","keep_native_pixel_dimensions",default=False)))
    orient=truth(imageopt("preserve_orientation","keep_orientation",default=False))
    requested_ppi=imageopt("minimum_effective_ppi","min_effective_ppi","minimum_ppi","min_ppi","min_dpi",
                           default=opt("min_effective_ppi","minimum_effective_ppi","min_image_dpi","min_effective_dpi","min_raster_dpi"))
    strict_fonts=truth(fontopt("embedded_truetype_or_cid",default=False))
    fontfamily=fontopt("family","font_family",default=opt("font_family"))
    require_embed=fontopt("embed","embedded","embed_fonts","require_embedded",
                          default=opt("embed_fonts","embedded_fonts","fonts_embedded","font_embedding","require_embedded_fonts"))
    require_text=fontopt("text_selectable","selectable_text","selectable",default=opt("text_selectable","selectable_text"))
    preserve=truth(opt("require_vector","preserve_vector","vector_required","keep_vectors",default=False))
    preserve=preserve or bool(re.search(r"\b(?:vector|vectors|editable|vectorial)\b",layout,re.I))
    name=opt("file_name","filename","output_filename")
    if not isinstance(name,str) or Path(name).name!=name or name in {"",".",".."}: raise ValueError("file_name must be a filename")
    fmt=str(opt("format","file_format",default=Path(name).suffix[1:])).upper()
    fmt="TIFF" if fmt=="TIF" else fmt
    if fmt not in {"TIFF","PDF","EPS"}: raise ValueError(f"Unsupported format {fmt}")
    if Path(name).suffix.lower() not in {"TIFF":{".tif",".tiff"},"PDF":{".pdf"},"EPS":{".eps"}}[fmt]: raise ValueError("file_name and format disagree")
    out.mkdir(parents=True,exist_ok=True);dest=out/name
    src=src.resolve();base=Path.cwd()
    matplotlib.rcParams.update({"pdf.fonttype":42,"ps.fonttype":42,"pdf.use14corefonts":False,"ps.useafm":False})
    sys.path.insert(0,str(src.parent))
    try:
        os.chdir(src.parent)
        ns=runpy.run_path(str(src),run_name="provided_artwork")
        fig=ns["make_figure"]()
    finally:
        os.chdir(base);sys.path.pop(0)
    if not isinstance(fig,Figure): raise ValueError("make_figure() must return a Figure.")
    mm=opt("size_mm","dimensions_mm")
    if isinstance(mm,dict):mm=[mm.get("width"),mm.get("height")]
    if not isinstance(mm,(list,tuple)) or len(mm)!=2:mm=[None,None]
    width=float(opt("width_mm","figure_width_mm",default=mm[0] or fig.get_figwidth()*25.4))
    height=float(opt("height_mm","figure_height_mm",default=mm[1] or fig.get_figheight()*25.4))
    dpi=float(opt("dpi","resolution_dpi","target_dpi","raster_dpi",default=300))
    trans=truth(opt("transparent","transparency","transparent_background",default=False))
    min_line=opt("min_line_pt","min_line_width_pt","min_linewidth_pt","minimum_linewidth_pt")
    min_data=opt("minimum_data_line_pt","min_data_line_pt","min_data_line_width_pt")
    min_font=fontopt("minimum_print_pt","minimum_font_pt","min_font_pt","min_size_pt","minimum_size_pt",
                     default=opt("min_font_pt","min_font_size_pt","minimum_font_size_pt","minimum_font_pt"))
    fig.set_size_inches(width/25.4,height/25.4)
    # Figure factories can change backend defaults, so apply publication settings after creation.
    matplotlib.rcParams.update({"pdf.fonttype":42,"ps.fonttype":42,"pdf.use14corefonts":False,
                                "ps.useafm":False,"savefig.bbox":None,"path.simplify":False})
    if fmt!="TIFF" and (native or orient):
        matplotlib.rcParams["image.composite_image"]=False
    labels,artist_clip=set_style_and_fit(fig, min_data, min_line, min_font, fontfamily,
                                         fmt!="TIFF" and (native or orient), preserve)
    mode_raw=str(opt("mode","color_mode","color_space","colour_mode","colour_space",default="RGB")).upper()
    mode={"GRAY":"L","GREY":"L","GRAYSCALE":"L","GREYSCALE":"L"}.get(mode_raw,mode_raw)
    compress=str(opt("compression","tiff_compression",default="lzw")).lower()
    compress={"lzw":"tiff_lzw","none":"raw","uncompressed":"raw","zip":"tiff_adobe_deflate","deflate":"tiff_adobe_deflate"}.get(compress,compress)
    checks=[]
    observations={}
    def add(metric,required,measured,passed): checks.append({"metric":metric,"required":required,"measured":measured,"pass":bool(passed)})
    render_args={"transparent":trans,"dpi":dpi}
    if not trans: render_args["facecolor"]=str(opt("background","background_color",default="white"))
    if fmt=="TIFF":
        buf=io.BytesIO();fig.savefig(buf,format="png",**render_args);buf.seek(0)
        with Image.open(buf) as im:
            if trans and mode=="RGB":mode="RGBA"
            converted=im.convert(mode);converted.save(dest,format="TIFF",dpi=(dpi,dpi),compression=compress)
        with Image.open(dest) as actual:
            actual.load();actual_dpi=[float(x) for x in actual.info["dpi"]];size_mm=[actual.width*25.4/actual_dpi[0],actual.height*25.4/actual_dpi[1]]
            add("format",fmt,actual.format,actual.format==fmt)
            add("pages",pages,actual.n_frames,pages==actual.n_frames)
            add("resolution_dpi",dpi,list(actual_dpi),all(abs(x-dpi)<0.25 for x in actual_dpi))
            add("color_mode",mode,actual.mode,actual.mode==mode)
            add("compression",compress,actual.info.get("compression"),compress==actual.info.get("compression"))
            alpha=actual.getchannel("A").getextrema() if "A" in actual.getbands() else None
            add("transparent_background",trans,alpha or "no alpha",bool(alpha and alpha[0]<255)==trans)
            image=rendered_content(actual); add("readable_nonblank",True,image,image["nonblank"])
        if min_line is not None or min_font is not None or min_data is not None:
            with tempfile.TemporaryDirectory() as tmp:
                master=Path(tmp)/"layout.pdf";fig.savefig(master,format="pdf",**render_args);metric=vector_measure(master)
                if min_data is not None:
                    import fitz
                    with fitz.open(master) as doc:
                        measured=measure_page(doc,fig,labels)["data_min"]
                    add("minimum_data_line_pt",min_data,{"measured":measured,"basis":"companion vector layout"},measured is not None and measured>=float(min_data)-.01)
                for requested,check in ((min_line,"min_line_pt"),(min_font,"minimum_font_pt")):
                    if requested is not None:
                        measured=metric["min_font_pt" if check=="minimum_font_pt" else check];add(check,requested,{"measured":measured,"basis":"vector capture of the same figure; embedded raster strokes cannot be measured separately"},measured is not None and measured>=float(requested)-.01)
    else:
        fig.savefig(dest,format=fmt.lower(),**render_args)
        with tempfile.TemporaryDirectory() as tmp:
            pdf=dest
            if fmt=="EPS":
                if not shutil.which("gs"): raise RuntimeError("Ghostscript is required to render and inspect EPS.")
                pdf=Path(tmp)/"rendered.pdf"
                subprocess.run(["gs","-q","-dSAFER","-dEPSCrop","-dBATCH","-dNOPAUSE","-sDEVICE=pdfwrite",f"-sOutputFile={pdf}",str(dest.resolve())],check=True)
            m=vector_measure(pdf)
            import fitz
            with fitz.open(pdf) as doc:
                observations=measure_page(doc,fig,labels,strict_fonts)
                bg=doc[0].get_pixmap(alpha=True,colorspace=fitz.csRGB)
                observations["corners_rgba"]=[list(bg.pixel(x,y)) for x,y in ((2,2),(bg.width-3,2),(2,bg.height-3),(bg.width-3,bg.height-3))]
                observations["inspection_basis"]="delivered PDF" if fmt=="PDF" else "Ghostscript interpretation of delivered EPS"
        size_mm=m["page_mm"];magic=dest.read_bytes()[:32]
        observed_format="PDF" if magic.startswith(b"%PDF-") else "EPS" if b"EPSF" in magic else "unknown"
        add("format",fmt,observed_format,observed_format==fmt)
        add("pages",pages,m["pages"],pages==m["pages"])
        add("renderable_nonblank",True,m["render"],m["render"]["nonblank"])
        clear=observations["label_clearance"] and not artist_clip
        if fmt=="PDF" or require_text is not None:
            add("label_clearance",True,clear,clear)
        else:
            add("text_within_page",True,m["clipped_text"],not m["clipped_text"])
        if fmt=="PDF" or require_text is not None:
            text_ok=observations["selectable"]
            need=bool(labels) if require_text is None else truth(require_text)
            if need: add("selectable_text",True,text_ok,text_ok)
        if any(opt(k) is not None for k in ("background","background_color")) and not trans:
            expected_bg=[round(255*z) for z in to_rgb(render_args["facecolor"])]
            samples=observations["corners_rgba"]
            add("background",render_args["facecolor"],samples,all(all(abs(a-b)<=2 for a,b in zip(rgb,expected_bg)) for rgb in samples))
        if fontfamily:
            names=[n.split("+")[-1] for n in m["font_names"]]
            requested=fontfamily if isinstance(fontfamily,list) else [fontfamily]
            add("font_family",fontfamily,names,bool(names) and all(any(clean(name).startswith(clean(f)) for f in requested) for name in names))
        minimum_ppi=requested_ppi
        if minimum_ppi is None:
            minimum_ppi=opt("dpi","resolution_dpi","target_dpi","raster_dpi")
        if minimum_ppi is not None:
            minimum_ppi=float(minimum_ppi)
            levels=m["image_resolution"]
            add("embedded_raster_resolution_dpi",minimum_ppi,levels or "no embedded raster images",
                (bool(levels) or not raster) and all(v+.01>=minimum_ppi for v in levels))
        inserts=observations["inserts"]
        if raster or native or orient or inserts:
            def one_or_many(values):
                return values[0] if len(values)==1 else values
            if not inserts and (native or orient or raster):
                add("embedded_image",True,False,False)
            if inserts:
                for axis in ("width_px","height_px"):
                    values=[r[axis] for r in inserts]
                    targets=[r["source_"+axis] for r in inserts]
                    add(prefix+"_"+axis,one_or_many(targets) if native else "positive pixel count",one_or_many(values),
                        values==targets if native else all(v and v>0 for v in values))
                ppis=[r["effective_ppi"] for r in inserts]
                actual=min(ppis) if all(ppis) else None
                add(prefix+"_effective_ppi",minimum_ppi if minimum_ppi is not None else "measurable",actual,
                    actual is not None and actual+.01>=float(minimum_ppi or 0))
                if orient or native:
                    same=all(r["pixel_match"] is True and r["placement_verified"] for r in inserts)
                    add(prefix+"_orientation_and_detail",True,same,same)
        data=observations["data_strokes"]
        if min_data is not None or (preserve and data):
            matched=bool(data) and all(row["matched"] for row in data)
            measured=observations["data_min"]
            add("editable_data_paths",True,matched,matched)
            if min_data is not None:
                add("minimum_data_line_pt",min_data,measured,measured is not None and measured+.001>=float(min_data))
        if opt("mode","color_mode","color_space","colour_mode","colour_space") is not None:
            allowed={"RGB":{1,3},"CMYK":{1,4},"L":{1}}.get(mode,set())
            observed=set(m["color_channels"])
            add("color_space",mode,{"observed_channel_counts":sorted(observed),"basis":"encoded vector and image colors in inspected PDF" if fmt=="PDF" else "PDF interpretation of EPS"},bool(observed) and observed<=allowed)
        if strict_fonts or require_embed is not None or fmt=="PDF":
            present=observations["embedded"]
            if fmt=="EPS":
                postscript=dest.read_bytes()
                native_font = re.search(rb"%%Begin(?:Resource:\s*font|Font:)",postscript) or (
                    b"/FontType 42" in postscript and re.search(rb"/sfnts\s*\[\s*<[0-9A-Fa-f]",postscript))
                present=bool(native_font) and present is True
            if strict_fonts or (truth(require_embed) if require_embed is not None else bool(labels)):
                add("embedded_fonts",True,present,present)
        if preserve:
            add("vector_content",True,m["vector_paths"],m["vector_paths"]>0)
        if opt("no_type3") is not None and truth(opt("no_type3")):
            add("no_type3",True,m["font_types"],not any("Type3" in f.replace(" ","") for f in m["font_types"]))
        if min_line is not None:
            observed=m["min_line_pt"]
            add("min_line_pt",min_line,observed,observed is not None and observed>=float(min_line)-.01)
        if min_font is not None or (fmt=="PDF" and labels):
            observed=observations["font_min"]
            add("minimum_font_pt",min_font if min_font is not None else "positive",observed,
                observed is not None and observed>0 and observed>=float(min_font or 0)-.01)
        if opt("transparent","transparency","transparent_background") is not None:
            if fmt=="EPS":
                add("transparent_background",trans,"EPS has no live alpha channel",not trans)
            else:
                import fitz
                with fitz.open(dest) as doc:
                    pix=doc[0].get_pixmap(alpha=True)
                    extrema=Image.frombytes("RGBA",(pix.width,pix.height),pix.samples).getchannel("A").getextrema()
                add("transparent_background",trans,list(extrema),(extrema[0]<255)==trans)
    tolerance=float(physical_tolerance) if physical_tolerance is not None else max(.25,25.4/dpi)
    for metric,requested,measured in zip(("width_mm","height_mm"),(width,height),size_mm):
        add(metric,requested,round(measured,6),abs(measured-requested)<=tolerance+1e-5)
    observations["physical_size_tolerance_mm"]=tolerance
    size_limit=opt("max_file_bytes","max_file_size_bytes","max_bytes","file_size_limit_bytes")
    size=dest.stat().st_size
    add("file_bytes",size_limit if size_limit is not None else "positive",size,size>0 and (size_limit is None or size<=int(size_limit)))
    add("layout_text_bounds","all source text inside canvas",artist_clip,not artist_clip)
    maxsize=opt("max_file_size_mb","max_size_mb","max_mb")
    if maxsize is not None: add("size_mb",maxsize,round(dest.stat().st_size/1e6,5),dest.stat().st_size<=float(maxsize)*1e6)
    understood = set(map(clean, """
        fonts font font_family keep_vectors text_selectable selectable_text minimum_font_pt
        camera_insert embedded_image raster_insert image_insert embedded_raster images
        preserve_native_pixels keep_native_pixel_dimensions min_effective_ppi minimum_effective_ppi
        pages page_count physical_size_tolerance_mm size_tolerance_mm tolerance_mm
        max_file_bytes max_file_size_bytes max_bytes file_size_limit_bytes layout preflight_metrics report_metrics
        minimum_data_line_pt min_data_line_pt min_data_line_width_pt
        file_name filename output_filename format file_format dpi resolution_dpi target_dpi raster_dpi
        width_mm figure_width_mm height_mm figure_height_mm size_mm dimensions_mm compression tiff_compression
        transparent transparency transparent_background mode color_mode color_space colour_mode colour_space
        min_line_pt min_line_width_pt min_linewidth_pt minimum_linewidth_pt min_font_pt min_font_size_pt minimum_font_size_pt
        embed_fonts embedded_fonts fonts_embedded font_embedding require_embedded_fonts require_vector preserve_vector vector_required
        no_type3 background background_color max_file_size_mb max_size_mb max_mb min_image_dpi min_effective_dpi min_raster_dpi
        case_id output_contract description notes title case_version dimensions physical_size size raster vector requirements export
    """.split()))
    for field,value in reqs.items():
        if clean(field) not in understood:
            add("unmapped_requirement:"+field,value,"requires case-specific measurement",False)
    for section,values,handled in (
        ("font",fonts,"family font_family minimum_print_pt minimum_font_pt min_font_pt min_size_pt minimum_size_pt embedded_truetype_or_cid embed embedded embed_fonts require_embedded text_selectable selectable_text selectable"),
        ("image",raster,"keep_native_pixel_dimensions preserve_native_pixels native_pixels preserve_orientation keep_orientation minimum_effective_ppi min_effective_ppi minimum_ppi min_ppi min_dpi")):
        known={clean(key) for key in handled.split()}
        for key,value in values.items():
            if clean(key) not in known: add("unmapped_requirement:"+section+"."+key,value,"needs a separate measurement",False)
    if fmt=="TIFF" and (require_text is not None and truth(require_text) or preserve or native or orient or
                        strict_fonts or require_embed is not None and truth(require_embed)):
        add("live_objects","required by supplied specification","TIFF only retains the rendered samples",False)
    available={clean(r["metric"]) for r in checks}
    if isinstance(metrics,list):
        requested_names=[term for term in metrics if isinstance(term,str)]
    else:
        requested_names=re.findall(r"\b[a-zA-Z]+(?:_[a-zA-Z0-9]+)+\b",str(metrics))
    for term in sorted(set(requested_names)):
        if clean(term) not in available and clean(term) not in {"allpass","filename","pagecount","filesizebytes"}:
            add("unmapped_metric:"+term,"requested measurement","needs a separate measurement",False)
    report={"file_name":name,"checks":checks,"observations":observations,"all_pass":all(r["pass"] for r in checks)}
    (out/"preflight.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
    case_path=next((p for p in (req.parent/"case.json",src.parent/"case.json") if p.is_file()),None)
    case=json.loads(case_path.read_text()) if case_path else cfg
    result={"case_id":case.get("case_id"),"artwork":name,"preflight":"preflight.json","all_pass":report["all_pass"],"status":"success" if report["all_pass"] else "partial"}
    result["limitations"]=[r["metric"]+" failed or requires a separate measurement" for r in checks if not r["pass"]]
    contract=case.get("output_contract") or {}
    for k,spec in (contract.items() if isinstance(contract,dict) else []):
        if k not in result:
            for filename in (name,"preflight.json"):
                if filename in str(spec):result[k]=filename;break
    (out/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    plt.close(fig)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("requirements","source","output"):p.add_argument(n,type=Path)
    a=p.parse_args()
    try:
        run(a.requirements,a.source,a.output)
    except Exception as exc:
        # Retain any exported file and clearly mark unfinished preflight when an inspection backend fails.
        a.output.mkdir(exist_ok=True,parents=True)
        try:
            cfg=json.loads(a.requirements.read_text(encoding="utf8"))
            case=next((json.loads(path.read_text(encoding="utf8"))
                       for path in (a.requirements.parent/"case.json",a.source.parent/"case.json") if path.is_file()),cfg)
        except (OSError,ValueError):
            cfg=case={}
        name=lookup(cfg,"file_name","filename","output_filename")
        present=bool(name and Path(name).name==name and (a.output/name).is_file())
        msg=f"{type(exc).__name__}: {exc}"
        pre={"file_name":name,"checks":[{"metric":"completed_inspection","required":True,
               "measured":False,"pass":False}],"all_pass":False,"diagnostic":msg}
        result={"case_id":case.get("case_id"),"artwork":name if present else None,"preflight":"preflight.json",
                "status":"partial" if present else "failed","all_pass":False,"limitations":[msg]}
        for filename,report in (("preflight.json",pre),("result.json",result)):
            (a.output/filename).write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
        raise
