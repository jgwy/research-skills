#!/usr/bin/env python3
"""Prepare a mask for an image-editing tool and typeset exact labels on its returned clean plate."""
import argparse
import json
import shutil
import subprocess
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from g04 import cmap_chars, draw_line, exact_readback, font_for, is_cjk, measure_line, missing_glyphs, resolve_fonts, tesseract_lines


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, doc):
    path.write_text(json.dumps(doc,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")


def rect(box, size):
    if len(box)!=4 or any(type(v) is not int for v in box):
        raise ValueError(f"Expected four integer pixel boundaries, got {box}")
    x,y,r,b=box
    if not 0<=x<r<=size[0] or not 0<=y<b<=size[1]:
        raise ValueError(f"Invalid bounds {box} for a {size} raster")
    return x,y,r,b


def region(box, size):
    x,y,r,b = rect(box,size)
    mask=np.zeros((size[1],size[0]),dtype=bool)
    mask[y:b,x:r]=True
    return mask


def load(plan_path):
    plan=read(plan_path);base=plan_path.parent
    with Image.open(base/plan["source"]) as img:
        source=img.convert("RGBA")
    ids=set()
    editable=region([0,0,*source.size],source.size)
    for box in plan.get("protected_boxes",[]):
        editable &= ~region(box,source.size)
    if plan.get("protected_mask"):
        with Image.open(base/plan["protected_mask"]) as mask:
            if mask.size!=source.size:raise ValueError("Protected mask size differs from source.")
            editable &= np.asarray(mask.convert("L"))==0
    occupied=np.zeros_like(editable)
    for target in plan["labels"]:
        key=target["id"]
        if key in ids:raise ValueError(f"Repeated label ID {key}")
        ids.add(key)
        allowed=region(target["authorized_box"],source.size)
        if np.any(occupied & allowed): raise ValueError("Give overlapping requested labels one joint plan item.")
        occupied |= allowed
        erase=region(target["erase_box"],source.size)
        if np.any(erase & ~allowed):raise ValueError(f"{key}: erasing exceeds the authorized box")
        layout=region(target.get("text_box", target["authorized_box"]),source.size)
        if np.any(layout & ~allowed):raise ValueError(f"{key}: text box exceeds the authorized box")
        if erase.any() and not (erase & editable).any():raise ValueError(f"{key}: label fully protected")
    return plan,source,editable,occupied


def authorized(item, source, editable, base):
    allowed=region(item["authorized_box"],source.size) & editable
    if item.get("safe_mask"):
        with Image.open(base/item["safe_mask"]) as m:
            if m.size!=source.size:raise ValueError("Label mask and source dimensions differ.")
            allowed &= np.asarray(m.convert("L"))>0
    return allowed


def read_pixels(image, bbox, texts, available):
    wanted=" ".join(texts)
    languages=["chi_sim","eng"] if any(is_cjk(ch) for ch in wanted) else ["eng"]
    if not set(languages).issubset(available):
        return {"verified":None,"reason":"Required OCR language unavailable","languages":languages}
    x,y,r,b=bbox
    patch=image.crop((max(0,x-5),max(0,y-5),min(image.width,r+5),min(image.height,b+5)))
    lines=tesseract_lines(patch,"+".join(languages),psm=7 if len(texts)==1 else 6,scale=3) or []
    observed=" ".join(line["text"] for line in lines)
    return {"verified":exact_readback(observed)==exact_readback(wanted),"ocr_readback":observed,
            "languages":languages}


def prepare(plan_path, folder):
    plan,source,editable,_=load(plan_path)
    erase=np.zeros_like(editable)
    for item in plan["labels"]:
        erase |= region(item["erase_box"],source.size) & authorized(item,source,editable,plan_path.parent)
    folder.mkdir(parents=True,exist_ok=True)
    Image.fromarray((erase & editable).astype("uint8")*255).save(folder/"edit-mask.png")
    lines=["Edit the supplied original image in place using the mask. White pixels are editable. ",
           "Remove the old letter ink at the specified labels and leave a clean continuation of the actual local background. "
           "Keep canvas, registration, arrows, curves, all other labels, and transparency. Return the clean plate as a lossless raster at source dimensions.",
           "The subsequent native text overlay supplies the final scientific strings. Do not invent new marks or redraw measurements.",
           "Targets:"]
    lines.extend(f'{item["id"]}: {item.get("old_text","")} at {item["erase_box"]}' for item in plan["labels"])
    (folder/"image-edit-prompt.txt").write_text("\n".join(lines)+"\n")
    return folder/"edit-mask.png"


def typeset(item, source, allowed, roles):
    lines=item.get("lines",[])
    if not lines:return None,{"lines":[]}
    lines=[str(v) for v in lines]
    requested=item.get("text","\n".join(lines))
    if "".join(requested.split())!="".join("".join(lines).split()):
        raise ValueError("Line breaks changed the supplied text. Restore all words, numbers and qualifiers.")
    ft={k:font_for(roles.get(item[k+"_font"],item[k+"_font"])) for k in ("latin","cjk")}
    ft["math"]=roles.get("math",ft["latin"])
    maps={k:cmap_chars(s["file"],s.get("index",0)) for k,s in ft.items()}
    if any(cm is None for cm in maps.values()):raise ValueError("Glyph coverage could not be established; install fontTools and readable fonts.")
    unavailable=missing_glyphs("".join(lines),ft,maps)
    if unavailable:raise ValueError(f"Missing glyphs: {unavailable}")
    x,y,r,b=rect(item.get("text_box",item["authorized_box"]),source.size)
    for px in range(int(item["size_px"]),int(item.get("min_size_px",item["size_px"]))-1,-1):
        boxes=[measure_line(line,ft,px,maps)[1] for line in lines]
        lead=max(px*1.22,max(bb[3]-bb[1] for bb in boxes)+2)
        top=min(i*lead+bb[1] for i,bb in enumerate(boxes));bottom=max(i*lead+bb[3] for i,bb in enumerate(boxes))
        if max(bb[2]-bb[0] for bb in boxes)>r-x-2 or bottom-top>b-y-2:continue
        layer=Image.new("RGBA",source.size);d=ImageDraw.Draw(layer)
        for i,(line,bb) in enumerate(zip(lines,boxes)):
            left=(x+r-bb[0]-bb[2])/2 if item.get("align","center")=="center" else x+1-bb[0]
            baseline=(y+b-top-bottom)/2+i*lead
            draw_line(d,(left,baseline),line,ft,px,maps,item.get("color","#111111"))
        alpha=np.asarray(layer.getchannel("A"))!=0
        if np.any(alpha & ~allowed):continue
        return layer,{"lines":lines,"size_px":px,"font_files":{k:Path(v["file"]).name for k,v in ft.items()},
                      "glyph_coverage":"all requested characters present","ink_bbox":layer.getbbox()}
    raise ValueError("Exact label does not fit permitted text box/size without crossing a protection. Request a wider authorized box or an approved wrap.")


def registered_plate(image, source, plan):
    """Accept a uniform scale only when inert landmarks survive the size change."""
    if image.size == source.size and not plan.get("registration_landmarks"):
        return image.convert("RGBA"), {"transform": "native", "input_size": list(image.size)}
    marks=plan.get("registration_landmarks", [])
    if len(marks)<2:
        raise ValueError("A rescaled proposal needs at least two unchanged registration landmarks.")
    sx=image.width/source.width
    sy=image.height/source.height
    if abs(sx/sy-1)>0.01:
        raise ValueError("Model returned a different aspect ratio. Supply a registered full-canvas edit.")
    scaled=image.convert("RGBA").resize(source.size, Image.Resampling.LANCZOS)
    ref=np.asarray(source.convert("L"), dtype=float)
    candidate=np.asarray(scaled.convert("L"), dtype=float)
    measured=[]
    centers=[]
    for mark in marks:
        l,t,r,b=rect(mark,source.size)
        for label in plan["labels"]:
            x0,y0,x1,y1=label["erase_box"]
            if max(l,x0)<min(r,x1) and max(t,y0)<min(b,y1):
                raise ValueError("Choose a registration landmark outside the old ink regions.")
        centers.append(((l+r)/2,(t+b)/2))
        region0=ref[t:b,l:r]
        if region0.std()<5:
            raise ValueError("A blank area cannot establish alignment. Select a protected edge or a fixed label.")
        deviations=[]
        for offset_y in range(-5,6):
            for offset_x in range(-5,6):
                if min(l+offset_x,t+offset_y)<0 or r+offset_x>source.width or b+offset_y>source.height:
                    continue
                patch=candidate[t+offset_y:b+offset_y,l+offset_x:r+offset_x]
                if patch.std()<5:
                    continue
                a=region0-region0.mean()
                b0=patch-patch.mean()
                corr=float(np.mean(a*b0)/(a.std()*b0.std()))
                deviations.append((-corr,offset_x**2+offset_y**2,offset_x,offset_y))
        if not deviations:
            raise ValueError("Registration landmark has disappeared.")
        neg_corr,_,dx,dy=min(deviations)
        measured.append({"box":mark,"offset_px":[dx,dy],"correlation":round(-neg_corr,4)})
        if -neg_corr<0.57 or max(abs(dx),abs(dy))>2:
            raise ValueError("Registration uncertain; the old label area cannot be mapped reliably. "+str(measured[-1]))
    spread=np.ptp(np.array(centers),axis=0)
    if max(spread[0]/source.width,spread[1]/source.height)<0.25:
        raise ValueError("Select landmarks on separated parts of the figure.")
    return scaled, {"transform": "uniform-scale-to-reference", "input_size":list(image.size),
                    "native_size": list(source.size), "landmarks": measured}


def compose(plan_path, plate_path, out, provenance, tool):
    plan,source,editable,occupied=load(plan_path)
    with Image.open(plate_path) as img:
        registered, registration=registered_plate(img,source,plan)
        proposal=np.asarray(registered)
    original=np.asarray(source); result=source.copy();roles=resolve_fonts()
    rows=[]; allowed_union=np.zeros_like(editable)
    available=set(subprocess.run(["tesseract","--list-langs"],capture_output=True,text=True).stdout.splitlines()) if shutil.which("tesseract") else set()
    for item in plan["labels"]:
        row={"id":item["id"],"scope":item["authorized_box"],"requested_text":item.get("text",""),
             "original_text":item.get("old_text",""),"language":item.get("language",plan.get("language")),
             "old_ink_region":item["erase_box"]}
        allowed=authorized(item,source,editable,plan_path.parent)
        allowed_union |= allowed
        try:
            layer,details=typeset(item,source,allowed,roles)
        except ValueError as exc:
            rows.append(dict(row,status="needs_review",reason=str(exc)));continue
        permitted=region(item["erase_box"],source.size) & allowed
        arr=np.array(result)
        arr[permitted]=proposal[permitted]
        result=Image.fromarray(arr)
        if layer is not None:
            result=Image.alpha_composite(result,layer)
            row["pixel_readback"]=read_pixels(result,details["ink_bbox"],details["lines"],available)
        status="typeset_from_literal" if layer else "background_replaced"
        if layer and row["pixel_readback"]["verified"] is not True:
            status="needs_review"
        rows.append(dict(row,**details,status=status))
    diff=np.any(np.asarray(result)!=original,axis=2)
    plate_diff=np.any(proposal!=original,axis=2)
    held=~allowed_union
    out.mkdir(parents=True,exist_ok=True)
    filename=plan.get('figure','figure.png')
    if Path(filename).suffix.lower()!='.png':raise ValueError("Use PNG for a lossless final raster.")
    result.save(out/filename)
    check={"figure":filename,"registration":registration,"canvas":list(source.size),"image_edit_source":provenance,"image_edit_tool":tool,
           "proposal_changed_pixels_outside_scope":int((plate_diff & held).sum()),
           "output_changed_pixels_outside_scope":int((diff & held).sum()),"total_changed_pixels":int(diff.sum()),
           "labels":rows}
    write(out/"labels_check.json",check)
    res={**plan.get("result_fields",{}),"case_id":plan.get("case_id"),"figure":filename,"labels_check":"labels_check.json",
         "status":"partial" if any(it["status"]=="needs_review" for it in rows) or provenance!="tool_output" else "complete",
         "image_edit_source":provenance}
    write(out/"result.json",res)
    return check

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("prepare");a.add_argument("plan",type=Path);a.add_argument("work",type=Path)
    a=sub.add_parser("compose");a.add_argument("plan",type=Path);a.add_argument("plate",type=Path);a.add_argument("output",type=Path)
    a.add_argument("--provenance",choices=["tool_output","supplied_fixture","local_repair"],required=True)
    a.add_argument("--tool",help="Actual invoked image editor name or runtime tool ID")
    args=parser.parse_args()
    if args.cmd=="prepare": print(prepare(args.plan,args.work))
    else:
        if args.provenance=="tool_output" and not args.tool:parser.error("Record the actual invoked image editor name.")
        print(json.dumps(compose(args.plan,args.plate,args.output,args.provenance,args.tool),ensure_ascii=False))
