"""Resolve local TeX input and figure names on a case-sensitive filesystem."""
import argparse
import json
import re
from pathlib import Path, PurePosixPath

LINK = re.compile(r'\\(input|include|includegraphics|bibliography|addbibresource)\*?\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}')
GRAPHICSPATH = re.compile(r'\\graphicspath\s*\{((?:\s*\{[^{}]*\}\s*)+)\}')
SUFFIXES = {'input':['.tex'],'include':['.tex'],'includegraphics':['.pdf','.png','.jpg','.jpeg','.eps'],
            'bibliography':['.bib'],'addbibresource':['.bib']}


def uncomment(line):
    for index,ch in enumerate(line):
        if ch=='%':
            preceding=line[:index]
            if (len(preceding)-len(preceding.rstrip('\\'))) % 2==0:
                return line[:index]
    return line


def analyze(root,entry):
    files={p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    seen=set()
    records=[]
    def scan(current, graphics_dirs, ancestors):
        if current in ancestors:
            return graphics_dirs
        seen.add(current)
        source=(root/current).read_text(encoding='utf-8')
        source='\n'.join(uncomment(line) for line in source.splitlines())
        commands=sorted([*LINK.finditer(source), *GRAPHICSPATH.finditer(source)], key=lambda m:m.start())
        for match in commands:
            if match.re is GRAPHICSPATH:
                dirs=re.findall(r'\{([^{}]*)\}', match.group(1))
                graphics_dirs=[d for d in dirs if not any(ch in d for ch in ('\\','#','$','~')) and not PurePosixPath(d).is_absolute()]
                continue
            op,value=match.groups()
            names=value.split(',') if op=='bibliography' else [value]
            for raw in names:
                name=raw.strip()
                record={'file':current,'line':source.count('\n',0,match.start())+1,
                        'command':op,'reference':name}
                if any(c in name for c in ('\\','#','$','~')) or name.startswith('/'):
                    record['status']='dynamic_or_external'
                else:
                    paths=[name] if PurePosixPath(name).suffix else [name+ext for ext in SUFFIXES[op]]
                    if op=='includegraphics':
                        paths=[str(PurePosixPath(directory)/path) for directory in ['',*graphics_dirs] for path in paths]
                    expected=[]
                    for path in paths:
                        resolved=(root/path).resolve()
                        if root in resolved.parents:
                            expected.append(resolved.relative_to(root).as_posix())
                    exact=[s for s in expected if s in files]
                    similar=sorted({s for s in files if any(s.casefold()==v.casefold() for v in expected)})
                    if exact:
                        record.update(status='resolved',target=exact[0])
                        if op in ('input','include'):
                            graphics_dirs=scan(exact[0], graphics_dirs, ancestors|{current})
                    elif similar:
                        record.update(status='case_mismatch' if len(similar)==1 else 'ambiguous_case',candidates=similar)
                    else:
                        record['status']='check_search_path'
                records.append(record)
        return graphics_dirs
    scan(entry, [], set())
    return {'entry':entry,'visited':sorted(seen),'links':records}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result=analyze(args.main.parent.resolve(),args.main.name)
    args.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(f"{len(result['visited'])} source files, {len(result['links'])} local references.")

if __name__=='__main__':
    main()
