"""Resolve final artifact paths declared by a presentation task."""
from pathlib import Path


def output_names(case,plan):
    explicit=plan.get('output_files',{})
    if not isinstance(explicit,dict):raise ValueError('output_files must name the pptx, pdf and result files.')
    candidates=[]
    def visit(obj):
        if isinstance(obj,dict):
            for k,v in obj.items():
                visit(k);visit(v)
        elif isinstance(obj,list):
            for v in obj:visit(v)
        elif isinstance(obj,str) and '\n' not in obj and len(obj)<=180:
            candidates.append(obj)
    for k in ('deliverables','output_files','required_files','artifacts'):visit(case.get(k))
    result={}
    for label,ext,default in [('pptx','.pptx','presentation.pptx'),('pdf','.pdf','presentation.pdf'),('result','.json','result.json')]:
        matches=[]
        for name in candidates:
            if name.startswith('/app/output/'):name=name[len('/app/output/'):]
            p=Path(name)
            if name.lower().endswith(ext) and not p.is_absolute() and '..' not in p.parts and (label!='result' or p.name=='result.json'):
                if name not in matches:matches.append(name)
        name=explicit.get(label) or (matches[0] if len(matches)==1 else default)
        if name.startswith('/app/output/'):name=name[len('/app/output/'):]
        if Path(name).is_absolute() or '..' in Path(name).parts or not name.lower().endswith(ext):
            raise ValueError(f'Invalid requested {label} name {name!r}')
        result[label]=name
    return result
