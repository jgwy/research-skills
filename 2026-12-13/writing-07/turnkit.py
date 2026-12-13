#!/usr/bin/env python3
"""Review one manuscript request at a time. All files stay local.

    plan CASE [--turn N] [--out DIR]
    para FILE LABEL
    sents FILE LABEL
    splice FILE LABEL SENTENCE REPLACEMENT_FILE OUTPUT_FILE
    lock FILE LABEL EDITED_FILE [--only SENTENCE]
    nums SOURCE_FILE OUTPUT_FILE [LABEL]
    record OUT_DIR TURN --op ACTION --source FILE[#LABEL] --file RESPONSE [--note TEXT]
    finish OUT_DIR CASE_ID STATUS [UNCERTAINTY ...]

A compound response may include several --source values. A semicolon-separated legacy
source list is supported too. Evidence records stay outside the main response.
"""
from collections import Counter
import difflib
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

LABEL_RE = re.compile(r"^\s*[【\[]?([A-Za-z]{1,8}\d{1,4})[】\]]?(?=[\s:：.、]|$)[ \t:：.、]*")
STOP = re.compile(r"""(?:[。！？!?]+[”’"』）)]*|\.[”’")]*?(?=\s|$))""")
NUM = re.compile(r"(?<![A-Za-z0-9_.])(?:[pP]\s*)?(?:<=|>=|[≤≥<>=])?\s*[−+-]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?:\s*[％%])?")
ABBREV = re.compile(r"(?:\b(?:Fig|Eq|Dr|Prof|al|Ref|vs|approx|No|et al)|\be\.g|\bi\.e)\.$",re.I)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return Path(path).read_bytes().decode('utf-8-sig')


def paragraphs(path):
    p = Path(path)
    found = {}

    def add(label, value):
        if label in found:
            raise ValueError(f"Repeated paragraph {label}. Select the source version or narrow the excerpt.")
        found[label] = value

    def walk(node):
        if isinstance(node,dict):
            for key,value in node.items():
                if re.fullmatch(r"[A-Za-z]{1,8}\d{1,4}",key) and isinstance(value,str):
                    add(key,value)
                else:
                    walk(value)
        elif isinstance(node,list):
            for value in node:
                walk(value)
    if p.suffix.lower()=='.json':
        walk(json.loads(read(p)))
        return found
    current=None
    previous_ending=""
    for record in read(p).splitlines(keepends=True):
        line=record.rstrip("\r\n")
        match=LABEL_RE.match(line)
        if match:
            current=match[1]
            add(current,line[match.end():])
        elif current and line.strip():
            found[current]+=previous_ending+line
        elif not line.strip():
            current=None
        previous_ending=record[len(line):]
    return found


def paragraph(path,label):
    sections=paragraphs(path)
    if label not in sections:
        raise ValueError(f"{label} absent. Available labels: {list(sections)}")
    return sections[label]


def sentence_spans(text):
    start=0
    for m in STOP.finditer(text):
        if ABBREV.search(text[start:m.end()]):
            continue
        lo=start+len(text[start:m.end()])-len(text[start:m.end()].lstrip())
        if lo<m.end():
            yield lo,m.end()
        start=m.end()
    rest=text[start:]
    if rest.strip():
        yield start+len(rest)-len(rest.lstrip()),start+len(rest.rstrip())


def numbered_span(text,which):
    spans=list(sentence_spans(text))
    if not 1<=which<=len(spans):raise ValueError("Sentence number is outside this paragraph.")
    return spans[which-1]


def load_response(out):
    path=Path(out)/'result.json'
    if path.is_file():return json.loads(read(path))
    return {"case_id":None,"result":[],"evidence":[],"status":"in_progress","uncertainties":[]}


def save_response(out,data):
    dest=Path(out)
    dest.mkdir(exist_ok=True,parents=True)
    with NamedTemporaryFile("w",encoding="utf-8",dir=dest,delete=False) as handle:
        json.dump(data,handle,ensure_ascii=False,indent=2)
        handle.write("\n")
    Path(handle.name).replace(dest/'result.json')


def plan(case_path,out,turn):
    case_path=Path(case_path)
    case=json.loads(read(case_path))
    base=case_path.parent
    requests=case.get("requests")
    if isinstance(requests,str):
        requests=json.loads(read(base/requests))
    if isinstance(requests,dict):requests=requests.get("requests",[requests])
    if not requests and case.get("request"):
        requests=[case]
    if not requests:
        print("No bundled turn list. Use the current live request and only the attachments supplied so far.")
        return
    previous=load_response(out)
    if previous["case_id"] not in (None,case.get("case_id")):
        raise ValueError("Use a separate output folder for each case.")
    completed={v["request_id"] for v in previous["result"]}
    visible=[]
    print("case_id:",case.get("case_id"))
    for i, req in enumerate(requests,1):
        r=req if isinstance(req,dict) else {"text":str(req)}
        rid=r.get("request_id") or r.get("id") or f"T{i:02d}"
        attached=r.get("attachments",r.get("files",[]))
        if isinstance(attached,str):attached=[attached]
        for q in attached:
            name=q.get("path") or q.get("filename") if isinstance(q,dict) else q
            if name and name not in visible:visible.append(name)
        if i<turn or not turn and rid in completed:
            if rid not in completed:
                raise ValueError(f"Complete {rid} before opening a later request.")
            continue
        print(f"turn {rid}: " + str(r.get("text") or r.get("request") or r.get("content")))
        print("Current attachments:",attached)
        print("Visible through this turn:",visible)
        return
    print("No further request in this delivery. Wait for the next live turn or finish the completed file order.")


def options(args):
    if len(args)%2:raise ValueError("Supply each named option with one value.")
    flags={}
    for k,v in zip(args[::2],args[1::2]):
        flags.setdefault(k,[]).append(v)
    return flags


def add_record(out,turn,args):
    flags=options(args)
    response=Path(flags['--file'][0])
    action=flags['--op'][0]
    entries=[]
    for value in flags.get('--source',[]):
        for item in value.split(';'):
            path,_,label=item.partition('#')
            filename=Path(path.strip())
            entries.append({"source":item.strip(),"label":label or None,
                            "sha256":digest(filename) if filename.is_file() else None})
    row={"request_id":turn,"operation":action,"source":';'.join(s["source"] for s in entries),
         "source_sha256":entries[0]["sha256"] if len(entries)==1 else None,
         "sources":entries,"response_file":str(response),"response_sha256":digest(response),
         "note":flags.get('--note',[None])[0]}
    data=load_response(out)
    prior=next((r for r in data["result"] if r["request_id"]==turn),None)
    if prior:
        if prior!=row:raise ValueError("A completed response is immutable. Record a revision as a new turn.")
        print("Already recorded",turn)
        return
    for old in data["result"]:
        if Path(old["response_file"]).resolve()==response.resolve():
            raise ValueError("Give each turn its own response file.")
    data["result"].append(row)
    data["evidence"].append({"request_id":turn,"sources":entries,"response_sha256":row['response_sha256']})
    save_response(out,data)
    print("Recorded",turn)


def main(argv):
    if not argv:raise ValueError(__doc__)
    command,*args=argv
    if command=="plan":
        opts=options(args[1:])
        plan(args[0],opts.get('--out',['/app/output'])[0],int(opts.get('--turn',[0])[0]))
    elif command in ('para','sents','lock','splice'):
        text=paragraph(*args[:2])
        if command=="para":
            sys.stdout.buffer.write(text.encode('utf-8'))
        elif command=="sents":
            for n,(s,e) in enumerate(sentence_spans(text),1):print(f"{n}\t{text[s:e]}")
        elif command=="splice":
            s,e=numbered_span(text,int(args[2]))
            replacement=read(args[3]).rstrip("\r\n")
            if not replacement.strip():raise ValueError("Provide the replacement sentence.")
            with Path(args[4]).open("xb") as f:
                f.write((text[:s]+replacement+text[e:]).encode('utf-8'))
        else:
            edited=read(args[2]).rstrip("\r\n")
            prefix=LABEL_RE.match(edited)
            if prefix and prefix[1]==args[1]:
                edited=edited[prefix.end():]
            if '--only' in args:
                start,end=numbered_span(text,int(args[args.index('--only')+1]))
                before,after=text[:start],text[end:]
                if not (edited.startswith(before) and edited.endswith(after) and len(edited)>len(before)+len(after)):
                    raise ValueError("An out-of-scope character changed or the replacement is empty.")
                print("Locked prefix and suffix preserved.")
            else:
                original=[text[i:j] for i,j in sentence_spans(text)]
                candidate=[edited[i:j] for i,j in sentence_spans(edited)]
                aligned=set()
                for block in difflib.SequenceMatcher(None,original,candidate,autojunk=False).get_matching_blocks():
                    aligned.update(range(block.a,block.a+block.size))
                for n,s in enumerate(original):
                    print(f"{n+1}\t{'UNCHANGED' if n in aligned else 'CHANGED'}\t{s}")
    elif command=='nums':
        source=paragraph(args[0],args[2]) if len(args)>2 else read(args[0])
        def measures(s):
            return Counter(re.sub(r"\s+","",m[0]).replace("−","-").replace("％","%").casefold() for m in NUM.finditer(s))
        a,b=measures(source),measures(read(args[1]))
        print("missing:",list((a-b).elements()) or "none")
        print("added:",list((b-a).elements()) or "none")
    elif command=='record':
        add_record(*args[:2],args[2:])
    elif command=='finish':
        out,case_id,status,*notes=args
        data=load_response(out)
        if data['case_id'] not in (None,case_id):raise ValueError("Wrong case ID")
        if not data['result']:raise ValueError("There are no recorded turns.")
        for row in data['result']:
            if digest(row['response_file'])!=row['response_sha256']:
                raise ValueError(f"Earlier response changed: {row['request_id']}")
        data.update(case_id=case_id,status=status,uncertainties=list(dict.fromkeys(data['uncertainties']+notes)))
        save_response(out,data)
        print("Finished",case_id,"turns",len(data['result']))
    else:raise ValueError(__doc__)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (KeyError,IndexError,ValueError,OSError) as error:
        raise SystemExit(str(error))
