"""Read the accepted text view of a DOCX, including anchors and native comments."""
import argparse
import json
import re
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
TARGET = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]+\d+[-－–]\d+|E\d{2,})(?![A-Za-z0-9])", re.I)


def xml(z, name):
    if name not in z.namelist():
        return None
    return ET.fromstring(z.read(name))


def cut_paragraph(p, open_comments, notes):
    pieces, highlights, comments, references = [], [], {}, []
    position = 0

    def append(value, color):
        nonlocal position
        if not value:
            return
        end = position + len(value)
        pieces.append(value)
        for key in open_comments:
            span = comments.setdefault(key, [position, end])
            span[1] = end
        if color and color != "none":
            if highlights and highlights[-1]["end"] == position and highlights[-1]["color"] == color:
                highlights[-1]["end"] = end
            else:
                highlights.append({"start": position, "end": end, "color": color})
        position = end

    def walk(node, color=None):
        tag = node.tag
        if tag in (W + "pPr", W + "rPr", W + "del", W + "moveFrom", W + "instrText"):
            return
        if tag == W + "commentRangeStart":
            key = node.get(W+"id")
            open_comments.add(key)
            comments.setdefault(key, [position, position])
            return
        if tag == W + "commentRangeEnd":
            open_comments.discard(node.get(W+"id"))
            return
        if tag == W + "commentReference":
            comments.setdefault(node.get(W+"id"), [position, position])
            return
        if tag in (W+"footnoteReference", W+"endnoteReference"):
            key = node.get(W+"id")
            kind = "footnote" if tag == W+"footnoteReference" else "endnote"
            references.append({"at": position, "kind": kind, "id": key, "note": notes.get((kind,key))})
            return
        if tag in (W + "t", M + "t"):
            append(node.text or "", color)
            return
        if tag in (W + "tab", W + "br", W + "cr", W + "noBreakHyphen"):
            append({W+"tab":"\t", W+"noBreakHyphen":"‑"}.get(tag, "\n"), color)
            return
        if tag == W + "r":
            mark = node.find(W+"rPr/"+W+"highlight")
            if mark is not None:
                color = mark.get(W+"val")
        for child in node:
            walk(child, color)

    walk(p)
    text = "".join(pieces)
    for h in highlights:
        h["text"] = text[h["start"]:h["end"]]
    return text, highlights, comments, references


def note_text(node):
    return "\n".join("".join(t.text or "" for t in p.iter(W+"t")) for p in node.iter(W+"p"))


def extract(doc):
    with ZipFile(doc) as z:
        body = xml(z, "word/document.xml").find(W+"body")
        comments_doc = xml(z, "word/comments.xml")
        comments = {n.get(W+"id"):note_text(n) for n in comments_doc} if comments_doc is not None else {}
        notes = {}
        for kind in ("footnote", "endnote"):
            part = xml(z, "word/"+kind+"s.xml")
            if part is not None:
                notes.update({(kind,n.get(W+"id")):note_text(n) for n in part})
        rows = []
        active = set()

        def visit(element, path):
            if element.tag == W+"p":
                text, marks, ranges, refs = cut_paragraph(element, active, notes)
                row = {"p":len(rows)+1,"location":path,"text":text}
                if marks:
                    row["highlights"] = marks
                if ranges:
                    row["comments"] = [{"id":key,"start":start,"end":end,"anchor":text[start:end],
                                        "message":comments.get(key)} for key,(start,end) in ranges.items()]
                if refs:
                    row["note_refs"] = refs
                style = element.find(W+"pPr/"+W+"pStyle")
                if style is not None:
                    row["style"] = style.get(W+"val")
                target_ids = list(dict.fromkeys(TARGET.findall(text+" "+" ".join(comments.get(k,"") for k in ranges))))
                if target_ids:
                    row["possible_ids"] = target_ids
                rows.append(row)
                return
            if element.tag in {W+"del",W+"moveFrom"}:
                return
            counts = {}
            for child in element:
                tag = child.tag.split("}")[-1]
                counts[tag] = counts.get(tag,0)+1
                visit(child, f"{path}/{tag}[{counts[tag]}]")

        visit(body,"body")
        return {"document":doc.name,"paragraphs":rows,"native_comments":comments}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Case JSON or manuscript DOCX")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    doc = args.input
    metadata = {}
    if doc.suffix.lower() == ".json":
        metadata = json.loads(doc.read_text(encoding="utf-8"))
        doc = doc.parent / metadata["material"]["path"]
    result = extract(doc)
    result.update({key:metadata[key] for key in ("case_id","candidate_groups","case_specific_instruction") if key in metadata})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    n = len(result["paragraphs"])
    print(f"{doc.name}: {n} paragraphs, {len(result['native_comments'])} native comments. Marked paragraphs:")
    for row in result["paragraphs"]:
        if row.keys() & {"highlights","comments","possible_ids"}:
            print(f"p{row['p']}  {','.join(row.get('possible_ids',[]))}  {row['text'][:80]}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, ET.ParseError, BadZipFile) as exc:
        sys.exit(f"Cannot read manuscript: {exc}")
