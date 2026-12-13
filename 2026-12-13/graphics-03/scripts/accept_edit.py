"""Accept the authorized region of an image-edit return against its selected parent."""
import argparse
import json
import os
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageOps
from registration import registered_plate

def read_image(path):
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGBA")

def selection(path, size):
    with Image.open(path) as image:
        image=ImageOps.exif_transpose(image)
        if image.size != size:
            raise ValueError(f"Mask size {image.size} differs from parent size {size}")
        if "A" in image.getbands() and image.getchannel("A").getextrema() != (255,255):
            return image.getchannel("A").copy()
        return image.convert("L")

def box(s, size):
    if len(s)!=4 or not all(isinstance(x,int) for x in s):
        raise ValueError("A lock box uses four integer pixel coordinates")
    l,t,r,b=s
    if not (0<=l<r<=size[0] and 0<=t<b<=size[1]):raise ValueError(f"Invalid lock box: {s}")
    return (l,t,r,b)

def accept(args):
    cfg=json.loads(args.round.read_text())
    base=args.round.parent
    def input_image(key):return read_image(base/cfg[key])
    parent=input_image("parent_file")
    returned=input_image("returned_file")
    mask=selection(base/cfg["edit_mask"],parent.size)
    target=np.asarray(mask)>0
    named_inputs=[base/cfg[key] for key in ("parent_file","returned_file","edit_mask")]
    for lock in cfg.get("locks",[]):
        named_inputs.extend(base/lock[k] for k in ("mask","reference_file") if lock.get(k))
    parent_audit=cfg.get("parent_audit")
    if parent_audit:
        previous_path=base/parent_audit
        previous=json.loads(previous_path.read_text())
        if "versions" in previous:
            entries=[r for r in previous["versions"] if r.get("version")==cfg["parent_version"] and r.get("output")]
            if len(entries)!=1:
                raise ValueError("The history must identify exactly one saved image for this parent version.")
            previous_image=previous_path.parent/entries[0]["output"]
        else:
            if previous.get("version")!=cfg["parent_version"] or not previous.get("accepted_file"):
                raise ValueError("The earlier acceptance record names another parent version.")
            previous_image=previous_path.parent/previous["accepted_file"]
        named_inputs.extend([previous_path,previous_image])
        if not np.array_equal(np.asarray(parent),np.asarray(read_image(previous_image))):
            raise ValueError("The named parent does not match the earlier accepted version and pixels.")
    destinations=[path.resolve() for path in (args.output,args.report,args.comparison)]
    if len(set(destinations))!=3 or set(destinations)&{path.resolve() for path in named_inputs}:
        raise ValueError("Use distinct new paths for the accepted image, audit and comparison; keep referenced inputs intact.")
    for mark in cfg.get("registration_landmarks",[]):
        l,t,r,b=box(mark,parent.size)
        if target[t:b,l:r].any():
            raise ValueError("Choose a fixed registration landmark outside the requested edit.")
    returned,registration=registered_plate(returned,parent,cfg)
    if not target.any():raise ValueError("The edit mask selects no pixels.")
    pl=np.asarray(parent);rp=np.asarray(returned)
    locks=[]; lock_union=np.zeros(target.shape,dtype=bool)
    for entry in cfg.get("locks",[]):
        if "mask" in entry: area=np.asarray(selection(base/entry["mask"],parent.size))>0
        else:
            l,t,r,b=box(entry["box"],parent.size);area=np.zeros(target.shape,dtype=bool);area[t:b,l:r]=True
        if not area.any():raise ValueError("The named lock selects no pixels.")
        reference=read_image(base/entry["reference_file"]) if entry.get("reference_file") else parent
        if reference.size!=parent.size:raise ValueError("Lock reference does not share the parent frame.")
        if (np.any(np.asarray(reference)!=pl,axis=2)&area).any():
            raise ValueError("The named parent differs from the supplied reference in lock "+entry["name"])
        lock_union|=area
        locks.append((entry["name"],area))
    allowed=target&~lock_union; weights=np.array(mask);weights[lock_union]=0
    if not allowed.any():raise ValueError("All selected pixels are locked. Clarify the requested edit.")
    result=Image.composite(returned,parent,Image.fromarray(weights))
    changed=np.any(np.asarray(result)!=pl,axis=2)
    model_changes=np.any(rp!=pl,axis=2)
    report={"parent_version":cfg["parent_version"],"version":cfg["version"],
            "parent_file":Path(cfg["parent_file"]).name,"returned_file":Path(cfg["returned_file"]).name,
            "output":args.output.name,"accepted_file":os.path.relpath(args.output.resolve(),args.report.parent.resolve()),
            "parent_audit":Path(parent_audit).name if parent_audit else None,"registration":registration,
            "edit_provenance":cfg.get("edit_provenance"),"frame_px":list(parent.size),"requested_change":cfg["request"],
            "edit_mask_px":int(target.sum()),"approved_pixels":int(allowed.sum()),
            "protected_overlap_px":int((target&lock_union).sum()),
            "returned_differences_outside_approved":int((model_changes&~allowed).sum()),
            "accepted_change_px":int(changed.sum()),"changed_outside_approved":int((changed&~allowed).sum()),
            "locks":[{"name":name,"changed_px":int((changed&area).sum())} for name,area in locks]}
    if not changed.any():
        raise ValueError("The return leaves the authorized region unchanged. Inspect the target and request a corrected edit.")
    if report["changed_outside_approved"] or any(x["changed_px"] for x in report["locks"]):
        raise RuntimeError("Could not preserve the protected pixels.")
    for p in (args.output,args.report,args.comparison):p.parent.mkdir(parents=True,exist_ok=True)
    result.save(args.output,format="PNG")
    args.report.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
    thumb=parent.copy();thumb.thumbnail((800,650))
    canvas=Image.new("RGB",(2*thumb.width+18,thumb.height+36),"white")
    draw=ImageDraw.Draw(canvas)
    for x,im,title in [(0,parent,"Parent"),(thumb.width+18,result,"Accepted")]:
        preview=im.copy();preview.thumbnail(thumb.size)
        canvas.paste(preview,(x,30),preview.getchannel("A"));draw.text((x+3,8),title,fill="black")
    canvas.save(args.comparison,format="PNG")
    print(json.dumps(report,ensure_ascii=False))
if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for k in ("round","output","report","comparison"):ap.add_argument(k,type=Path)
    accept(ap.parse_args())
