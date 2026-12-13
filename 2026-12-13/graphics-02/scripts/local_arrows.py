"""Prepare a bounded edit mask and validate repaired ends against an authoritative relation list."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageColor, ImageFilter

from g02 import normalise
from registration import registered_plate


def read(path):
    return json.loads(path.read_text())


def mask_at(size, tip, towards, width, head, style):
    dx,dy=towards[0]-tip[0],towards[1]-tip[1]
    length=math.hypot(dx,dy)
    if length<head+2:
        raise ValueError("Use a terminal segment longer than its head; otherwise inspect the bend manually")
    dx,dy=dx/length,dy/length
    x,y=tip
    def point(along,across):
        return round(x+along*dx-across*dy),round(y+along*dy+across*dx)
    mask=Image.new("L",size);d=ImageDraw.Draw(mask)
    d.line([point(0,0),point(head+2,0)],fill=255,width=width)
    if style=="arrow":
        d.polygon([point(0,0),point(head,head*.5),point(head,-head*.5)],fill=255)
    elif style=="bar":
        d.line([point(0,-head*.55),point(0,head*.55)],fill=255,width=width)
    elif style!="none":
        raise ValueError(f"Unknown terminator: {style}")
    return np.asarray(mask)>0


def rectangles(size, boxes):
    result=Image.new("L",size)
    draw=ImageDraw.Draw(result)
    for box in boxes:
        if len(box)!=4 or box[2]<box[0] or box[3]<box[1]:
            raise ValueError("Rectangles use inclusive [left, top, right, bottom]")
        draw.rectangle(box,fill=255)
    return np.asarray(result)>0


def ink_coverage(pixels, color, background):
    """Resolve anti-aliased edges from their distance along the background-to-ink segment."""
    axis=color.astype(float)-background
    contrast=float(axis @ axis)
    if contrast < 40**2:
        return np.max(np.abs(pixels.astype(np.int16)-color),axis=2)<=16
    centered=pixels.astype(float)-background
    alpha=np.clip((centered@axis)/contrast,0,1)
    residual=np.max(np.abs(centered-alpha[:,:,None]*axis),axis=2)
    return (alpha>=0.5)&(residual<=36)


def classify(pixels, color, background, templates, region):
    observed=ink_coverage(pixels, color, background)
    errors={}
    for k, mark in templates.items():
        union=((observed|mark)&region).sum()
        errors[k]=round(float(((observed^mark)&region).sum()/max(1,union)),3)
    best=min(errors,key=errors.get)
    return best if errors[best]<=.28 else "unclear",errors


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--model-image",type=Path,help="An actual edited raster returned from an authorized image tool")
    cli.add_argument("--provider",help="Actual tool/model used; required with --model-image")
    args=cli.parse_args()
    if bool(args.model_image)!=bool(args.provider):
        cli.error("Supply both --model-image and --provider to record an actual image-tool edit")
    cfg=read(args.plan);base=args.plan.parent;out=args.out;out.mkdir(parents=True,exist_ok=True)
    src=Image.open(base/cfg['source']).convert("RGB")
    auth=read(base/cfg['relations']);nodes,relations,_=normalise(auth)
    original=np.array(src);canvas=original.copy()
    model=None
    registration=None
    if args.model_image:
        img=Image.open(args.model_image).convert('RGB')
        aligned,registration=registered_plate(img,src,cfg)
        model=np.asarray(aligned.convert("RGB"))
    locked=rectangles(src.size,cfg.get("protected",[]))
    combined=np.zeros(locked.shape,dtype=bool)
    records=[]
    for e in cfg["edits"]:
        matches=[row for row in relations if (row["source"],row["target"])==(e["source"],e["target"])]
        if len(matches)!=1:
            raise ValueError("Choose one unambiguous directed relation from the supplied list")
        rel=matches[0];pts=e["route"]
        # Coordinates are explicitly ordered from the authoritative source towards its target.
        for key, endpoint in [('source',pts[0]),('target',pts[-1])]:
            box=nodes[rel[key]].get('bbox')
            if box:
                x,y=endpoint;l,t,r,b=box
                if math.hypot(max(l-x,0,x-r),max(t-y,0,y-b))>e['head']:
                    raise ValueError(f"Route endpoint is not adjacent to supplied {key} node bounds")
        if any(e.get(k,rel[k])!=rel[k] for k in ("start","end")):
            raise ValueError("Expected terminator conflicts with the authoritative relation")
        allow=rectangles(src.size,e["allowed"]) & ~locked
        width=int(e["width"]);head=float(e["head"])
        c=np.array(ImageColor.getrgb(e['ink']),dtype=np.int16)
        bg=np.array(ImageColor.getrgb(e["background"]),dtype=np.int16)
        item={'source':rel['source'],'target':rel['target'],'ends':[],'applied':False}
        prepared=[]
        for key,tip,tail in [('start',pts[0],pts[1]),('end',pts[-1],pts[-2])]:
            shapes={s:mask_at(src.size,tip,tail,width,head,s) for s in ('arrow','bar','none')}
            footprint=np.logical_or.reduce(list(shapes.values()))
            idx=ink_coverage(original,c,bg)
            background=np.max(np.abs(original.astype(np.int16)-bg),axis=2)<=28
            # Include antialiased edge fringes when the source is on a known flat background.
            focus=np.asarray(Image.fromarray(footprint).convert("L").filter(ImageFilter.MaxFilter(3)))>0
            old,errors=classify(original,c,bg,shapes,focus)
            goal=rel[key]
            status={'terminal':key,'before':old,'expected':goal,'before_errors':errors}
            item['ends'].append(status)
            if old==goal:
                prepared.append((focus,shapes,goal,np.zeros_like(focus),idx))
                continue
            changes=shapes.get(old,footprint) ^ shapes[goal]
            margin=np.asarray(Image.fromarray(changes).convert("L").filter(ImageFilter.MaxFilter(3)))>0
            if old=="unclear" or np.any(changes & ~allow):
                item['issue']="Terminal is ambiguous or a required pixel is outside authorization"
            if np.any(focus & ~(idx|background)) and model is None:
                item['issue']="Nonuniform or multicolored background requires a masked image edit"
            prepared.append((focus,shapes,goal,margin&focus&allow,idx))
        if 'issue' not in item:
            trial=canvas.copy()
            for focus,shapes,goal,mask,old_ink in prepared:
                if model is None:
                    trial[mask & old_ink]=bg
                    trial[mask & shapes[goal]]=c
                else:
                    trial[mask]=model[mask]
            checks=[]
            for entry,(focus,shapes,goal,mask,_) in zip(item['ends'],prepared):
                found,errors=classify(trial,c,bg,shapes,focus)
                entry.update(candidate=found,candidate_errors=errors)
                checks.append(found==goal)
            if all(checks):
                canvas=trial;item['applied']=True
            else:
                item['issue']="Candidate terminal signature did not match the authoritative relation"
        for _,_,_,mask,_ in prepared:
            combined|=mask
        records.append(item)
    diff=(canvas!=original).any(axis=2)
    Image.fromarray(canvas).save(out/'figure.png')
    Image.fromarray((combined*255).astype('uint8')).save(out/'edit-mask.png')
    audit={'method':('masked external image edit' if model is not None else 'deterministic terminal repair'),
           'provider':args.provider, 'registration':registration, 'source_size':src.size,'changed_pixels':int(diff.sum()),
           'changed_outside_mask':int((diff&~combined).sum()),'changed_in_protected_areas':int((diff&locked).sum()),
           'relations':records}
    (out/'edit_record.json').write_text(json.dumps(audit,indent=2))
    report=[f"Method: {audit['method']}.",f"Changed {audit['changed_pixels']} pixels, including {audit['changed_outside_mask']} outside the allowed region."]
    for e in records:
        ends=', '.join(f"{x['terminal']} {x['before']} to {x['expected']}" for x in e['ends'])
        report.append(f"{e['source']} to {e['target']}: "+(ends if e['applied'] else 'unresolved: '+e['issue']))
    (out/'changes.md').write_text('\n\n'.join(report)+'\n')
    (out/'result.json').write_text(json.dumps({'case_id':cfg['case_id'],'figure':'figure.png','changes':'changes.md',
        'status':'complete' if all(r['applied'] for r in records) and (model is not None or cfg.get('model_required') is False) else 'partial','image_model_status':('accepted' if all(r['applied'] for r in records) else 'unresolved') if model is not None else 'not_run','record':'edit_record.json'},indent=2))
    print(json.dumps({k:v for k,v in audit.items() if k!='relations'}))


if __name__=='__main__':
    main()
