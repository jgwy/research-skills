"""Separate trailing editorial queries from a complete Markdown manuscript without filling scientific gaps."""
import argparse
import re
from pathlib import Path

QUERY = re.compile(
    r"\[(?:TO CONFIRM|AUTHOR QUERY|VERIFY WITH AUTHOR|AUTHOR TO CONFIRM)\s*[:：]\s*([^\[\]\n]+)\]"
    r"|【(?:待确认|待核实|请作者核实|作者核对)\s*[:：]\s*([^【】\n]+)】",
    re.I,
)


def partition(text):
    clean = []
    moved = []
    unresolved = []
    fenced = False
    references = False
    section = "Opening"
    for number, line in enumerate(text.splitlines(keepends=True),1):
        stripped=line.strip()
        if stripped.startswith(("```","~~~")):
            fenced=not fenced
        if not fenced and stripped.startswith("#"):
            section=stripped.lstrip("# ")
            references=bool(re.search(r"references|bibliography|参考文献",section,re.I))
        if fenced or references or stripped.startswith((">","|","#")):
            clean.append(line)
            continue
        newline=line[len(line.rstrip("\r\n")):]
        body=line.rstrip("\r\n")
        while True:
            matches=list(QUERY.finditer(body))
            if not matches:
                break
            last=matches[-1]
            prior=body[:last.start()].rstrip()
            trailing=body[last.end():].strip()
            # Do not conceal a missing or unfinished scientific statement.
            if trailing or not prior.endswith((".","。","?","？","!","！")):
                unresolved.append((number,section,last[0]))
                break
            moved.append((number,section,last[0]))
            body=prior
        clean.append(body+newline)
    return "".join(clean),moved,unresolved


def review_note(moved,unresolved):
    rows=[]
    if moved:
        rows.extend(["## Author queries separated from the reading copy",""])
        rows.extend(f"- {section}, source line {line} — {note}" for line,section,note in moved)
    if unresolved:
        rows.extend(["","## Unresolved in the manuscript",""])
        rows.extend(f"- {section}, source line {line} — {note}" for line,section,note in unresolved)
    return "\n".join(rows).strip()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft",type=Path)
    parser.add_argument("manuscript",type=Path)
    parser.add_argument("log",type=Path)
    a=parser.parse_args()
    if len({a.draft.resolve(),a.manuscript.resolve(),a.log.resolve()})!=3:
        parser.error("Use three distinct files")
    if a.manuscript.exists():
        parser.error("Use a fresh filename for the reading copy")
    text=a.draft.read_bytes().decode("utf-8")
    cleaned,moved,unresolved=partition(text)
    handoff=review_note(moved,unresolved)
    if handoff:
        present=a.log.read_text(encoding="utf-8") if a.log.is_file() else ""
        if handoff not in present:
            a.log.parent.mkdir(parents=True,exist_ok=True)
            a.log.write_text((present.rstrip()+"\n\n"+handoff).strip()+"\n",encoding="utf-8")
    a.manuscript.parent.mkdir(parents=True,exist_ok=True)
    a.manuscript.write_bytes(cleaned.encode("utf-8"))
    print(f"Separated {len(moved)} queries. Incomplete statements still needing attention: {len(unresolved)}.")
    for line,section,note in unresolved:
        print(f"Line {line}, {section}: {note}")


if __name__=="__main__":
    main()
