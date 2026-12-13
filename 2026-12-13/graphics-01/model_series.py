"""Prepare a bounded image-edit job, ingest the actual response and place approved art in a reusable series."""
import argparse,base64,copy,hashlib,io,json,math,mimetypes,re,shutil
from pathlib import Path
from xml.etree import ElementTree as ET
from PIL import Image,ImageDraw
import numpy as np

S='http://www.w3.org/2000/svg'; X='http://www.w3.org/1999/xlink'
ET.register_namespace('',S);ET.register_namespace('xlink',X)
def tag(n):return '{'+S+'}'+n
def get(p):return json.loads(p.read_text(encoding='utf-8'))
def put(p,d):
    p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
def key(s):
    if not isinstance(s,str) or not re.fullmatch(r'[A-Za-z0-9_-][A-Za-z0-9._-]{0,95}',s) or s in ('.','..'):raise ValueError('Use a filename-safe ID.')
    return s
def rect(b):
    x,y,w,h=map(float,b)
    if w<=0 or h<=0 or not all(math.isfinite(v) for v in (x,y,w,h)):raise ValueError('A box needs finite x,y,width,height with positive dimensions.')
    return [x,y,w,h]
def intersects(a,b,margin=0):
    x,y,w,h=a;u,v,a,b=b
    return x<u+a+margin and u<x+w+margin and y<v+b+margin and v<y+h+margin
def fit(b,ratio):
    x,y,w,h=b;nw=min(w,h*ratio);nh=nw/ratio
    return [x+(w-nw)/2,y+(h-nh)/2,nw,nh]
def posix(p,root):return p.relative_to(root).as_posix()
def local_copy(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    if not src.is_file():raise ValueError('Missing source '+src.name)
    if src.resolve()!=dst.resolve():shutil.copyfile(src,dst)
def read_svg(path):
    if path.suffix.lower()=='.svg':return ET.parse(path).getroot()
    with Image.open(path) as im:w,h=im.size
    root=ET.Element(tag('svg'),viewBox=f'0 0 {w} {h}',width=str(w),height=str(h))
    ET.SubElement(root,tag('image'),{f'{{{X}}}href':data_uri(path),'width':str(w),'height':str(h),'data-origin':'supplied raster background'})
    return root
def data_uri(path):return 'data:'+(mimetypes.guess_type(path)[0] or 'application/octet-stream')+';base64,'+base64.b64encode(path.read_bytes()).decode()
def prepare(plan_file,project,replace=False):
    plan=get(plan_file);base=plan_file.parent;project.mkdir(parents=True,exist_ok=True)
    registry=project/'registry.json'
    cfg=get(registry) if registry.exists() else dict(case_id=plan.get('case_id'),styles=plan.get('styles',{}),delivery=plan.get('delivery',{}),assets={},panels={})
    if cfg.get('case_id')!=plan.get('case_id'):raise ValueError('New case requires a separate project.')
    if 'styles' in plan and cfg.get('styles')!=plan['styles']:raise ValueError('Give changed style tokens a new project edition.')
    for role,source in plan.get('assets',{}).items():
        key(role);job=project/'jobs'/role;job.mkdir(parents=True,exist_ok=True)
        record=dict(source)
        for field in ('draft','reference','approved_file'):
            if record.get(field):
                src=base/source[field];dst=job/(field+src.suffix.lower())
                if role in cfg['assets'] and dst.exists() and src.read_bytes()!=dst.read_bytes():raise ValueError('A registered role changed; create a new edition.')
                local_copy(src,dst);record[field]=posix(dst,project)
        if role in cfg['assets']:
            for k in ('edit','meaning','background','returned_crop'):
                if k in source and cfg['assets'][role].get(k)!=source[k]:raise ValueError('The registered role definition changed; create a new edition.')
            continue
        cfg['assets'][role]=record
        if record.get('approved_file'):record['asset']=record['approved_file'];record['provenance']='supplied approved asset'
        else:
            if not all(record.get(k) for k in ('draft','reference','edit')):raise ValueError('Declare draft, reference and a substantive edit for each model role.')
            desc='Edit the draft using the reference style. '+record['edit']+' Return one isolated role asset. Preserve the scientific geometry and requested counts; leave lettering and connectors to the editable figure.'
            (job/'prompt.txt').write_text(desc+'\n')
            put(job/'request.json',dict(role=role,operation='image edit',ordered_inputs=[record['draft'],record['reference']],prompt=desc))
    for panel in plan.get('panels',[]):
        pid=key(panel['id'])
        if pid in cfg['panels'] and not replace:
            raise ValueError('Existing panel requires --replace-panel or use a new panel ID: '+pid)
        if any(p['role'] not in cfg['assets'] for p in panel['placements']):raise ValueError('Unknown asset role')
        src=base/panel['source'];dst=project/'inputs'/(pid+src.suffix.lower());local_copy(src,dst)
        cfg['panels'][pid]=dict(panel,source=posix(dst,project))
        if panel.get('clean_plate'):
            supplied=base/panel['clean_plate'];plate=project/'inputs'/(pid+'-clean'+supplied.suffix.lower());local_copy(supplied,plate);cfg['panels'][pid]['clean_plate']=posix(plate,project)
    put(registry,cfg)
    return dict(project='registry.json',pending_image_edits=[k for k,v in cfg['assets'].items() if not v.get('asset')],panels=list(cfg['panels']))
def returned_bytes(payload):
    """Accept a specific local provider response file, never scrape unrelated outputs."""
    if payload.suffix.lower()!='.json':return payload.read_bytes()
    obj=get(payload)
    def values(v):
        if isinstance(v,list):
            for x in v:yield from values(x)
        elif isinstance(v,dict):
            if v.get('type')=='image' and isinstance(v.get('data'),str):
                yield base64.b64decode(v['data'],validate=True)
            elif isinstance(v.get('b64_json'),str):
                yield base64.b64decode(v['b64_json'],validate=True)
            else:
                for k,x in v.items():
                    if k in ('image_url','url') and isinstance(x,str) and x.startswith('data:image/') and ';base64,' in x:yield base64.b64decode(x.split(';base64,',1)[1],validate=True)
                    elif k in ('image_path','local_path','output_file','path') and isinstance(x,str) and (payload.parent/x).is_file():yield (payload.parent/x).read_bytes()
                    elif k in ('content','data','outputs','images','result','image_url'):yield from values(x)
    outputs=list(values(obj))
    if len(outputs)!=1:raise ValueError('Select exactly one returned image for this role.')
    return outputs[0]
def ingest(project,role,payload,provider,call_id):
    cfg=get(project/'registry.json');role=key(role);r=cfg['assets'][role];raw=returned_bytes(payload)
    if payload.suffix.lower()=='.json':
        handle=get(payload)
        if isinstance(handle,dict):
            provider=provider or handle.get('provider') or handle.get('tool')
            call_id=call_id or handle.get('operation_id') or handle.get('tool_call_id') or handle.get('call_id')
    if not provider:raise ValueError('Identify the actual image tool with --provider or its returned record.')

    img=Image.open(io.BytesIO(raw));img.load();fmt=img.format.lower()
    if fmt not in ('png','jpeg','webp'):raise ValueError('Use a local PNG, JPEG or WebP model return.')
    job=project/'jobs'/role
    dest=job/('provider-return.'+('jpg' if fmt=='jpeg' else fmt))
    if any(f.read_bytes()!=raw for f in job.glob('provider-return.*')):raise ValueError('This role already has a different raw return. Start a new project edition.')
    dest.write_bytes(raw)
    original_size=img.size;img=img.convert('RGBA')
    if r.get('returned_crop'):
        x,y,w,h=rect(r['returned_crop']);img=img.crop((round(x),round(y),round(x+w),round(y+h)))
    before=np.asarray(img).copy();alpha=before[:,:,3]
    if alpha.min()==255 and r.get('background','edge-connected')=='edge-connected':
        bg=r.get('background_rgb',[255,255,255]);delta=np.max(abs(before[:,:,:3].astype(int)-np.array(bg)),axis=2)
        eligible=(delta<=int(r.get('background_tolerance',18))).astype('uint8')*255
        padded=np.pad(eligible,1,constant_values=255);mask=Image.fromarray(padded).copy()
        ImageDraw.floodfill(mask,(0,0),128)
        for xy in r.get('transparent_holes',[]):
            x,y=map(int,xy)
            if 0<=x<img.width and 0<=y<img.height and mask.getpixel((x+1,y+1))==255:ImageDraw.floodfill(mask,(x+1,y+1),128)
        before[:,:,3][np.asarray(mask)[1:-1,1:-1]==128]=0;img=Image.fromarray(before)
    bbox=img.getchannel('A').getbbox()
    if bbox is None:raise ValueError('Returned asset has no foreground.')
    tile=img.crop(bbox);asset=project/'assets'/(role+'.png');asset.parent.mkdir(exist_ok=True);tile.save(asset)
    receipt=dict(role=role,provider=provider,operation_id=call_id,raw=posix(dest,project),original_dimensions=list(original_size),
                 crop_xyxy=list(bbox),asset=posix(asset,project),asset_dimensions=list(tile.size),raw_sha256=hashlib.sha256(raw).hexdigest(),
                 foreground_policy=r.get('background','edge-connected'))
    put(job/'receipt.json',receipt);r.update(asset=posix(asset,project),provenance='image-model return',receipt=posix(job/'receipt.json',project));put(project/'registry.json',cfg)
    return receipt

def render(svg,png):
    try:
        import fitz
        with fitz.open(stream=svg.read_bytes(),filetype='svg') as f:
            pix=f[0].get_pixmap(alpha=False);pix.save(png)
    except ImportError:
        import cairosvg
        cairosvg.svg2png(url=str(svg),write_to=str(png))
def portable_registry(project,out,cfg):
    try:return project.resolve().relative_to(out.resolve())/'registry.json'
    except ValueError:pass
    dest=out/'reusable-project'
    files={'registry.json'}
    for panel in cfg['panels'].values():
        files.add(panel['source'])
        if panel.get('clean_plate'):files.add(panel['clean_plate'])
    for role,asset in cfg['assets'].items():
        for field in ('draft','reference','approved_file','asset','receipt'):
            if asset.get(field):files.add(asset[field])
        if asset.get('receipt'):
            receipt=get(project/asset['receipt'])
            files.add(receipt['raw'])
            for f in ('prompt.txt','request.json'):
                if (project/'jobs'/role/f).is_file():files.add('jobs/'+role+'/'+f)
    for f in files:local_copy(project/f,dest/f)
    return dest.relative_to(out)/'registry.json'


def compare_regions(source,rendered,boxes,region):
    if not boxes:return []
    if source.suffix.lower()=='.svg':
        try:
            import fitz
            with fitz.open(stream=source.read_bytes(),filetype='svg') as doc:
                pix=doc[0].get_pixmap(alpha=False);orig=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        except ImportError:
            import cairosvg
            orig=Image.open(io.BytesIO(cairosvg.svg2png(url=str(source)))).convert('RGB')
    else:
        layer=Image.open(source).convert('RGBA')
        orig=Image.alpha_composite(Image.new('RGBA',layer.size,'white'),layer).convert('RGB')
    final=Image.open(rendered).convert('RGB')
    if orig.size!=final.size:raise ValueError('Reference and final render sizes differ')
    rx,ry,rw,rh=region
    def pixel(b):
        x,y,w,h=rect(b)
        return (math.floor((x-rx)*orig.width/rw),math.floor((y-ry)*orig.height/rh),
                math.ceil((x+w-rx)*orig.width/rw),math.ceil((y+h-ry)*orig.height/rh))
    results=[]
    for b in boxes:
        mask=np.any(np.asarray(orig.crop(pixel(b)))!=np.asarray(final.crop(pixel(b))),axis=2)
        count=int(mask.sum());results.append({'box':b,'changed_pixels':count})
        if count:raise ValueError('Changed pixels in a protected label or scientific region: '+str(b))
    return results


def raster_backdrop(project,panel,root):
    boxes=panel.get('erase_boxes',[])
    if not boxes:return
    path=project/panel['source']
    if path.suffix.lower()=='.svg':raise ValueError('Use native source IDs to remove SVG artwork.')
    im=Image.open(path).convert('RGBA')
    plate=Image.open(project/panel['clean_plate']).convert('RGBA') if panel.get('clean_plate') else None
    if plate and plate.size!=im.size:raise ValueError('Register the returned cleanup plate to the original source extent first.')
    safe=panel.get('locked_regions',[])
    for box in boxes:
        x,y,w,h=rect(box);coordinates=(int(x),int(y),int(x+w),int(y+h))
        if any(intersects(box,l) for l in safe):raise ValueError('Erase box intersects a protected source region.')
        if min(x,y)<0 or x+w>im.width or y+h>im.height:raise ValueError('Erase box outside source raster.')
        if plate:
            im.paste(plate.crop(coordinates),coordinates);continue
        # Sample the one-pixel collar outside the explicitly authorized erase box.
        a,b,c,d=coordinates;values=[]
        if a>0:values.extend(im.crop((a-1,b,a,d)).getdata())
        if b>0:values.extend(im.crop((a,b-1,c,b)).getdata())
        if d<im.height:values.extend(im.crop((a,d,c,d+1)).getdata())
        if c<im.width:values.extend(im.crop((c,b,c+1,d)).getdata())
        if not values:raise ValueError('Need a clean plate for an edge-to-edge mask.')
        arr=np.asarray(values).astype(int);color=np.median(arr,axis=0).round().astype(int)
        if abs(arr-color).max()>int(panel.get('border_tolerance',5)):raise ValueError('The erase border varies; supply an aligned clean plate for the specified boxes.')
        im.paste(tuple(color.tolist()),coordinates)
    blob=io.BytesIO();im.save(blob,format='PNG')
    root.find(tag('image')).set(f'{{{X}}}href','data:image/png;base64,'+base64.b64encode(blob.getvalue()).decode())


def build(project,out,only):
    cfg=get(project/'registry.json');out.mkdir(parents=True,exist_ok=True)
    ids=[only] if only else list(cfg['panels'])
    reportfile=out/'placement-report.json';report=get(reportfile) if reportfile.exists() else {'panels':{}}
    for pid in ids:
        p=cfg['panels'][pid];root=read_svg(project/p['source'])
        raster_backdrop(project,p,root)
        elements={e.get('id'):e for e in root.iter() if e.get('id')};parents={c:r for r in root.iter() for c in r}
        frozen={k:ET.tostring(elements[k]) for k in p.get('locked_ids',[])}
        locks=[rect(b) for b in p.get('keep_clear',[])]; placements=[];seen=set()
        expected=p.get('required_counts');actual={}
        region=rect([float(v) for v in re.split(r'[ ,]+',root.attrib['viewBox'].strip())])
        roles={}
        for spec in p['placements']:
            role=key(spec['role']);slot=key(spec['id']);r=cfg['assets'][role]
            if slot in seen:raise ValueError('Duplicate occurrence ID: '+slot)
            seen.add(slot)
            if not r.get('asset'):raise ValueError('Image-edit return required for '+role)
            asset=project/r['asset']
            if asset.suffix.lower()=='.svg':
                view=ET.parse(asset).getroot().attrib['viewBox'];_,_,w,h=map(float,re.split('[, ]+',view))
            else:
                with Image.open(asset) as im:w,h=im.size
            roles[role]=(asset,w,h)
            el=elements.get(slot)
            if el is not None:
                if any(n.tag in (tag('text'),tag('tspan')) or n.get('id') in frozen for n in el.iter()):raise ValueError('Placement would remove protected artwork or a label: '+slot)
                if any(n.get('transform') for n in [el,*ancestors(el,parents)]):raise ValueError('Provide panel-coordinate placeholders for transformed input: '+slot)
            authored=spec.get('box')
            if authored is None and el is not None:authored=[el.get(k) for k in ('x','y','width','height')]
            if authored is None or any(z is None for z in authored):raise ValueError('A placement needs box or an existing native rectangle: '+slot)
            base=rect(authored)
            choices=[fit(rect(b),w/h) for b in [base,*spec.get('alternate_boxes',[])]]
            permitted=[b for b in choices if b[0]>=region[0] and b[1]>=region[1] and b[0]+b[2]<=region[0]+region[2] and b[1]+b[3]<=region[1]+region[3] and not any(intersects(b,l) for l in locks)]
            anchor=spec.get('anchor')
            if anchor:
                px,py=map(float,anchor['point'])
                weights={'left':(0,.5),'right':(1,.5),'top':(.5,0),'bottom':(.5,1),'center':(.5,.5)}
                wx,wy=weights[anchor['edge']]
                permitted=[b for b in permitted if math.hypot(b[0]+wx*b[2]-px,b[1]+wy*b[3]-py)<=float(anchor['max_distance'])]
            if not permitted:raise ValueError('No placement satisfies the reserved regions and fixed anchor: '+slot)
            placements.append((slot,role,el,base,permitted,spec));actual[role]=actual.get(role,0)+1
        if expected is not None and {k:int(v) for k,v in expected.items()}!=actual:raise ValueError('Role-count mismatch: '+pid)
        chosen={}
        def solve(i):
            if i==len(placements):return True
            slot,role,el,base,choices,spec=placements[i]
            for b in choices:
                if any(intersects(b,v,float(p.get('spacing',0))) for v in chosen.values()):continue
                chosen[slot]=b
                if solve(i+1):return True
                del chosen[slot]
            return False
        if not solve(0):raise ValueError('Conflicting permissible slots: '+pid)
        for change in p.get('restyle',[]):
            node=elements[change['id']];token=cfg['styles'][change['style']]
            if node.get('id') in frozen or any(parent.get('id') in frozen for parent in ancestors(node,parents)):
                raise ValueError('Style target is inside protected artwork: '+change['id'])
            for attr,value in token.items():
                if attr not in {'fill','stroke','stroke-width','font-family','font-size','font-weight','stroke-linecap','stroke-linejoin','opacity'}:raise ValueError('Unsupported presentation attribute '+attr)
                node.set(attr,str(value))
                parts={k.strip():v.strip() for k,v in [pair.split(':',1) for pair in node.get('style','').split(';') if ':' in pair]}
                if attr in parts:
                    parts[attr]=str(value);node.set('style',';'.join(k+':'+v for k,v in parts.items()))
        defs=ET.Element(tag('defs'));root.insert(0,defs)
        for k,(asset,w,h) in roles.items():
            aid='registered_'+k
            while aid in elements:aid+='_'
            if asset.suffix.lower()=='.svg':
                from series import install_icon
                origin=ET.parse(asset).getroot();vb=list(map(float,re.split('[, ]+',origin.attrib['viewBox'])))
                child_id=aid+'_art'
                while child_id in elements:child_id+='_'
                install_icon(root,project,{'file':posix(asset,project)},child_id)
                sym=ET.SubElement(defs,tag('g'),id=aid)
                ET.SubElement(sym,tag('use'),{f'{{{X}}}href':'#'+child_id,'transform':f'translate({-vb[0]} {-vb[1]})'})
            else:
                ET.SubElement(defs,tag('image'),{'id':aid,'x':'0','y':'0','width':str(w),'height':str(h),f'{{{X}}}href':data_uri(asset)})
            roles[k]=(aid,w,h)
        receipts=[]
        for slot,role,el,base,choices,spec in placements:
            x,y,w,h=chosen[slot];aid,sw,sh=roles[role]
            use=ET.Element(tag('use'),{'id':slot,'data-role':role,'data-occurrence':slot,f'{{{X}}}href':'#'+aid,'transform':f'translate({x:.5f} {y:.5f}) scale({w/sw:.8f} {h/sh:.8f})'})
            if el is not None:
                parent=parents[el];i=list(parent).index(el);parent.remove(el);parent.insert(i,use)
            else:root.append(use)
            receipts.append(dict(id=slot,role=role,requested_box=base,placed_ink_box=chosen[slot],alternates_used=chosen[slot]!=fit(base,sw/sh)))
        if any(ET.tostring(elements[k])!=v for k,v in frozen.items()):raise ValueError('A protected native object changed.')
        filename=key(p.get('output',pid+'.svg'))
        if not filename.endswith('.svg'):raise ValueError('The editable filename must end in .svg.')
        result=out/filename;ET.ElementTree(root).write(result,encoding='utf-8',xml_declaration=True)
        preview=result.with_suffix('.png');render(result,preview)
        report['panels'][pid]={'editable':result.name,'preview':preview.name,'placements':receipts,'counts':actual,'locked_ids':list(frozen),'keep_clear':locks}
        report['panels'][pid]['protected_pixels']=compare_regions(project/p['source'],preview,p.get('locked_regions',[]),region)
    put(reportfile,report)
    registry_path=portable_registry(project,out,cfg)
    delivery=cfg.get('delivery',{})
    style_file=key(delivery.get('style','style-config.json'))
    mapping_file=key(delivery.get('mapping','asset-map.json'))
    put(out/style_file,dict(styles=cfg['styles'],project_registry=registry_path.as_posix()))
    put(out/mapping_file,{'roles':{k:{'meaning':v.get('meaning',k),'asset':(registry_path.parent/v['asset']).as_posix() if v.get('asset') else None,
                     'provenance':v.get('provenance'),'receipt':(registry_path.parent/v['receipt']).as_posix() if v.get('receipt') else None}
                     for k,v in cfg['assets'].items()},'occurrences':{pid:v['placements'] for pid,v in report['panels'].items()}})
    result=dict(case_id=cfg['case_id'],status='complete' if set(report['panels'])==set(cfg['panels']) else 'partial',
                               figures={k:v['editable'] for k,v in report['panels'].items()},previews={k:v['preview'] for k,v in report['panels'].items()},
                               styles=cfg['styles'],mapping=mapping_file,placement_report='placement-report.json',style_configuration=style_file,configuration=registry_path.as_posix(),
                               image_provenance={k:v.get('provenance') for k,v in cfg['assets'].items()})
    result.update({k:v for k,v in delivery.get('additional_fields',{}).items() if k not in result})
    missing=[k for k in delivery.get('required_fields',[]) if k not in result]
    if missing:result.update(status='partial',missing_fields=missing)
    put(out/'result.json',result)
    return report['panels']
def ancestors(el,parents):
    while el in parents:
        el=parents[el];yield el
def os_rel(p,b):
    import os
    return os.path.relpath(p,b)
def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True)
    a=s.add_parser('prepare');a.add_argument('plan',type=Path);a.add_argument('project',type=Path);a.add_argument('--replace-panel',action='store_true')
    a=s.add_parser('ingest');a.add_argument('project',type=Path);a.add_argument('role');a.add_argument('returned',type=Path);a.add_argument('--provider');a.add_argument('--call-id')
    a=s.add_parser('build');a.add_argument('project',type=Path);a.add_argument('out',type=Path);a.add_argument('--only')
    a=p.parse_args()
    if a.cmd=='prepare':v=prepare(a.plan,a.project,a.replace_panel)
    elif a.cmd=='ingest':v=ingest(a.project,a.role,a.returned,a.provider,a.call_id)
    else:v=build(a.project,a.out,a.only)
    print(json.dumps(v,ensure_ascii=False))
if __name__=='__main__':main()
