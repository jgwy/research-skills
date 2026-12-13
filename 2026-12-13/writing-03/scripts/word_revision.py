"""Apply a text revision inside its existing Word runs, links, fields and note anchors."""
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile
import os

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'
SKIP = {'pPr', 'rPr', 'del', 'moveFrom', 'instrText', 'delText'}
POINTS = {'footnoteReference', 'endnoteReference', 'drawing', 'object'}


def paragraphs(node):
    for child in node:
        if child.tag == W+'p':
            yield child
        elif child.tag in {W+k for k in ('tbl', 'tr', 'tc', 'customXml', 'sdt', 'sdtContent')}:
            yield from paragraphs(child)


def project(para):
    pieces, anchors = [], []
    length = depth = 0

    def visit(node, protected=False):
        nonlocal length, depth
        name = str(node.tag).split('}')[-1]
        if name in SKIP:
            return
        if name == 'fldChar':
            kind = node.get(W+'fldCharType')
            if kind == 'begin':
                depth += 1
            elif kind == 'end':
                depth -= 1
                if depth < 0:
                    raise ValueError('A field crosses this paragraph; edit it in Word.')
            return
        if name in POINTS:
            anchors.append((len(pieces), length, name))
            return
        if name in {'t','tab','br','cr'}:
            text = node.text or '' if name=='t' else ('\t' if name=='tab' else '\n')
            if text:
                pieces.append((node, text, protected or bool(depth) or name!='t'))
                length += len(text)
            return
        for child in node:
            visit(child, protected or name in {'hyperlink','fldSimple','sdt'})

    visit(para)
    if depth:
        raise ValueError('A field crosses this paragraph; edit it in Word.')
    return pieces, anchors


def apply_revision(para, expected, replacement, label_re):
    pieces, anchors = project(para)
    old = ''.join(s for _,s,_ in pieces)
    match = label_re.match(old)
    start = match.end() if match else 0
    start += len(old[start:]) - len(old[start:].lstrip())
    end = len(old.rstrip())
    if old[start:end] != expected:
        raise ValueError('Paragraph text differs from the extracted original.')
    new = old[:start] + replacement + old[end:]
    owners = [j for j,(_,s,_) in enumerate(pieces) for _ in s]
    chunks = ['']*len(pieces)
    matched = {}
    for op,a,b,c,d in SequenceMatcher(None,old,new,autojunk=False).get_opcodes():
        if op=='equal':
            for i in range(a,b):
                chunks[owners[i]] += old[i]
                matched[i] = c+i-a
            continue
        if any(pieces[owners[i]][2] for i in range(a,b)):
            raise ValueError('Requested rewrite changes an active link, field, break or protected control.')
        if c==d:
            continue
        candidates = list(dict.fromkeys(owners[a:b] or owners[max(0,a-1):min(a+1,len(owners))]))
        owner = next((j for j in candidates if not pieces[j][2]),None)
        if owner is None:
            raise ValueError('No editable text run at the insertion.')
        chunks[owner] += new[c:d]
    if ''.join(chunks) != new:
        raise ValueError('The rewrite crosses a protected Word object; split it into local edits.')
    for slot,pos,kind in anchors:
        # Notes are attached to the text on their left. At the start of a paragraph use the right neighbor.
        mapped = matched.get(pos-1)
        if mapped is not None:
            mapped += 1
        elif pos==0:
            mapped = matched.get(0)
        if mapped is None or sum(map(len,chunks[:slot])) != mapped:
            raise ValueError(f'Cannot preserve the source attachment of {kind}.')
    for (node,text,locked),updated in zip(pieces,chunks):
        if text != updated:
            if locked:
                raise ValueError('Protected Word field would change.')
            node.text = updated
            if updated[:1].isspace() or updated[-1:].isspace():
                node.set(XML_SPACE,'preserve')


def write_docx(src,dst,targets,edits,label_re):
    from lxml import etree as et
    src,dst=Path(src),Path(dst)
    if src.resolve()==dst.resolve():
        raise ValueError('Choose a separate revised document.')
    with ZipFile(src) as original:
        root=et.fromstring(original.read('word/document.xml'))
        blocks=list(paragraphs(root.find(W+'body')))
        failures,done=[],0
        for t in targets:
            e=edits.get(t['id'],{});rep=(e.get('replacement') or '').strip()
            if not rep or e.get('kept_unchanged'):
                continue
            try:
                apply_revision(blocks[t['paragraph_index']],t['original'],rep,label_re)
            except (ValueError,IndexError) as err:
                failures.append(f"{t['id']}: {err}")
            else:
                done+=1
        with NamedTemporaryFile(dir=dst.parent,delete=False) as tmp:
            tmpname=tmp.name
        try:
            with ZipFile(tmpname,'w') as revised:
                for item in original.infolist():
                    blob=et.tostring(root,encoding='UTF-8',xml_declaration=True,standalone=True) if item.filename=='word/document.xml' else original.read(item)
                    revised.writestr(item,blob)
            os.replace(tmpname,dst)
        finally:
            Path(tmpname).unlink(missing_ok=True)
    return done,failures
