"""Register the returned full-canvas image on the original coordinate system."""
import numpy as np
from PIL import Image


def rect(box, size):
    if len(box)!=4 or any(type(v) is not int for v in box):
        raise ValueError(f"Expected four integer pixel boundaries, got {box}")
    x,y,r,b=box
    if not 0<=x<r<=size[0] or not 0<=y<b<=size[1]:
        raise ValueError(f"Invalid bounds {box} for a {size} raster")
    return x,y,r,b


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
        for label in plan.get("labels", []):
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


