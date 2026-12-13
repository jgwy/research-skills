"""Write a case-level manifest and concise change record from actual acceptance artifacts."""
import argparse
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("audits",type=Path,nargs="+")
    parser.add_argument("--field",action="append",default=[],metavar="KEY=RELATIVE_FILE")
    parser.add_argument("--changes",default="changes.md")
    parser.add_argument("--status",choices=["complete","partial"],required=True)
    parser.add_argument("--review",required=True,help="Observed outcome and any specific remaining limitation.")
    args=parser.parse_args()
    output=args.output.resolve()
    if not output.is_dir():parser.error("Provide the directory with the actual edited figure and comparison.")
    def local(name):
        path=(output/name).resolve()
        if not path.is_relative_to(output):parser.error("Deliverable must be inside the output directory: "+name)
        return path
    case=json.loads(args.case.read_text())
    log=[]
    for path in args.audits:
        audit=json.loads(path.read_text())
        if "versions" in audit:
            for row in audit["versions"]:
                if row.get("output") and not (path.parent/row["output"]).is_file():
                    parser.error("Missing recorded prior version "+row["output"])
                log.append({"parent":row["parent"],"version":row["version"],"changed":row["changed_px_vs_parent"],
                            "outside":row["changed_outside_op_boxes"],"locks":row.get("locks",[])})
        else:
            if not (path.parent/audit["accepted_file"]).is_file():parser.error("Missing accepted edit in "+str(path))
            log.append({"parent":audit["parent_version"],"version":audit["version"],"request":audit["requested_change"],
                        "changed":audit["accepted_change_px"],"outside":audit["changed_outside_approved"],
                        "locks":audit["locks"],"registration":audit["registration"],"provenance":audit.get("edit_provenance")})
    md=["# Revision record","",args.review,""]
    for event in log:
        md.extend([f"## {event['parent']} to {event['version']}",""])
        if event.get("request"):md.extend([event["request"],""])
        md.extend([f"Changed pixels: {event['changed']}. Changes outside the authorized region: {event['outside']}.",""])
        for lock in event['locks']:
            md.append(f"- {lock.get('name') or lock.get('box')}: {lock.get('changed_px')} changed pixels.")
        if event.get('registration'):md.extend(["",f"Registration: {event['registration']['transform']}."])
        if event.get('provenance'):md.extend(["",f"Edit provenance: {json.dumps(event['provenance'],ensure_ascii=False)}"])
        md.append("")
    change=local(args.changes)
    if change.suffix.lower() not in {'.md','.txt'}:parser.error("The change note must be a text file.")
    result={"case_id":case.get("case_id"),"status":args.status,"review":args.review,"version_history":log}
    for pair in args.field:
        key,sep,name=pair.partition("=")
        if not sep or not key or key in result:parser.error("Supply a distinct case field and its file.")
        dest=local(name)
        if dest!=change and (not dest.is_file() or not dest.stat().st_size):parser.error("Missing output: "+name)
        result[key]=name
    change.parent.mkdir(parents=True,exist_ok=True);change.write_text("\n".join(md)+"\n")
    (output/"result.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")


if __name__=="__main__":main()
