#!/usr/bin/env python3
"""Deterministic helpers for multi-turn manuscript requests (standard library only).

  turnkit.py plan CASE_JSON                 list turns, attachments, file hashes and paragraph labels
  turnkit.py para FILE LABEL                print one paragraph exactly (text line "P02 ..." or JSON key "P02")
  turnkit.py sents FILE LABEL               number the sentences of that paragraph
  turnkit.py lock FILE LABEL EDITED_FILE    sentence-level comparison: which original sentences survive unchanged
  turnkit.py nums SOURCE_FILE OUTPUT_FILE   numbers/percentages/p-values of the source missing from the output
  turnkit.py record OUT_DIR TURN --op OP --source FILE[#LABEL] --file RESPONSE [--note TEXT]
                                            append one turn to OUT_DIR/result.json (sha256 of source and response)
  turnkit.py finish OUT_DIR CASE_ID STATUS [UNCERTAINTY ...]
                                            set case_id, status and uncertainties; keeps every recorded turn
"""
import hashlib
import json
import re
import sys
from pathlib import Path

LABEL_RE = re.compile(r"^\s*(P\d{1,3})\b[\s:：.、]*")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def paragraphs(path):
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    out = {}
    if p.suffix.lower() == ".json":
        def walk(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if re.fullmatch(r"P\d{1,3}", str(k)) and isinstance(v, str):
                        out.setdefault(k, v)
                    else:
                        walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(json.loads(text))
        return out
    cur = None
    for line in text.splitlines():
        m = LABEL_RE.match(line)
        if m:
            cur = m.group(1)
            out[cur] = line[m.end():]
        elif cur and line.strip():
            out[cur] += "\n" + line
        elif not line.strip():
            cur = None
    return out


def split_sents(t):
    parts = re.findall(r".+?(?:[。！？；]|[.!?](?=\s|$)|$)", t.strip(), flags=re.S)
    return [s.strip() for s in parts if s.strip()]


def need(args, n, usage):
    if len(args) < n:
        sys.exit("usage: " + usage)


def main(argv):
    if not argv:
        sys.exit(__doc__)
    cmd, a = argv[0], argv[1:]
    if cmd == "plan":
        need(a, 1, "plan CASE_JSON")
        case = Path(a[0])
        base = case.parent
        c = json.loads(case.read_text(encoding="utf-8"))
        print("case_id:", c.get("case_id"))
        for m in c.get("materials", []):
            f = base / m
            if f.exists():
                labels = ",".join(paragraphs(f)) if f.suffix in (".txt", ".json", ".md") else ""
                print(f"file {m} sha256={sha(f)[:16]} labels=[{labels}]")
            else:
                print(f"file {m} MISSING")
        rq = c.get("requests")
        if rq and (base / rq).exists():
            data = json.loads((base / rq).read_text(encoding="utf-8"))
            items = data.get("requests", data) if isinstance(data, dict) else data
            for i, r in enumerate(items, 1):
                if isinstance(r, dict):
                    rid = r.get("request_id") or r.get("id") or f"T{i:02d}"
                    print(f"turn {rid} attachments={r.get('attachments', r.get('files', []))}")
                    print("  " + str(r.get("text") or r.get("request") or r.get("content")))
                else:
                    print(f"turn T{i:02d}: {r}")
    elif cmd == "para":
        need(a, 2, "para FILE LABEL")
        ps = paragraphs(a[0])
        if a[1] not in ps:
            sys.exit(f"{a[1]} not found; labels: {list(ps)}")
        sys.stdout.write(ps[a[1]])
    elif cmd == "sents":
        need(a, 2, "sents FILE LABEL")
        for i, s in enumerate(split_sents(paragraphs(a[0])[a[1]]), 1):
            print(f"{i}\t{s}")
    elif cmd == "lock":
        need(a, 3, "lock FILE LABEL EDITED_FILE")
        orig = split_sents(paragraphs(a[0])[a[1]])
        edited = Path(a[2]).read_text(encoding="utf-8")
        ed = re.sub(LABEL_RE, "", edited.strip(), count=1)
        for i, s in enumerate(orig, 1):
            print(f"{i}\t{'UNCHANGED' if s in ed else 'CHANGED  '}\t{s}")
    elif cmd == "nums":
        need(a, 2, "nums SOURCE_FILE OUTPUT_FILE")
        pat = r"\d+(?:\.\d+)?\s*%?"
        src = Path(a[0]).read_text(encoding="utf-8")
        if len(a) > 2:
            src = paragraphs(a[0])[a[2]]
        out = Path(a[1]).read_text(encoding="utf-8")
        have = {re.sub(r"\s", "", x) for x in re.findall(pat, out)}
        miss = sorted({re.sub(r"\s", "", x) for x in re.findall(pat, src)} - have)
        print("missing:", miss if miss else "none")
    elif cmd == "record":
        need(a, 2, "record OUT_DIR TURN --op OP --source FILE[#LABEL] --file RESPONSE [--note TEXT]")
        out_dir, turn = Path(a[0]), a[1]
        opts = dict(zip(a[2::2], a[3::2]))
        res = out_dir / "result.json"
        doc = json.loads(res.read_text(encoding="utf-8")) if res.exists() else {
            "case_id": None, "result": [], "evidence": [], "status": "in_progress", "uncertainties": []}
        src = opts.get("--source", "")
        sp = src.split("#")[0]
        entry = {"request_id": turn, "operation": opts.get("--op"), "source": src,
                 "source_sha256": sha(sp) if sp and Path(sp).exists() else None,
                 "response_file": opts.get("--file"),
                 "response_sha256": sha(opts["--file"]) if Path(opts.get("--file", "")).exists() else None,
                 "note": opts.get("--note")}
        doc["result"] = [e for e in doc["result"] if e.get("request_id") != turn] + [entry]
        res.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("recorded", turn)
    elif cmd == "finish":
        need(a, 3, "finish OUT_DIR CASE_ID STATUS [UNCERTAINTY ...]")
        res = Path(a[0]) / "result.json"
        doc = json.loads(res.read_text(encoding="utf-8")) if res.exists() else {
            "case_id": None, "result": [], "evidence": [], "status": None, "uncertainties": []}
        doc["case_id"], doc["status"] = a[1], a[2]
        doc["uncertainties"] = list(doc.get("uncertainties") or []) + a[3:]
        doc.setdefault("evidence", [])
        res.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("finished", a[1], "turns recorded:", len(doc.get("result") or []))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
