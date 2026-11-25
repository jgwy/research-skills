"""Figure spec (line DSL) parser and source verifier for route-figure. Grammar: docs/SPEC_FORMAT.md."""
import json
import re
import unicodedata

NODE_TYPES = {
    # type: (shape, fill, stroke, default legend text)
    "device": ("rect", "#DCEAF7", "#0B5A95", "Device / instrument unit"),
    "vessel": ("vessel", "#E3F1F9", "#2A7FB0", "Vessel / chamber / reservoir"),
    "sensor": ("rect", "#ECE3F3", "#6A3D9A", "Sensor / detector / readout"),
    "control": ("rect", "#F1ECF7", "#6A3D9A", "Controller / software / computer"),
    "material": ("para", "#FCE8D2", "#C25E00", "Material / reagent / sample input"),
    "step": ("round", "#E1F2E6", "#1B7F3B", "Process step / operation"),
    "method": ("round", "#EAF4D9", "#4D7A12", "Method / technique"),
    "decision": ("diamond", "#FFF4C2", "#9A7A00", "Decision / check point"),
    "output": ("stadium", "#E6E6E6", "#3C3C3C", "Output / product / data"),
    "milestone": ("hexagon", "#FBE0E0", "#B2182B", "Milestone / goal"),
    "waste": ("rect", "#F4F4F4", "#7F7F7F", "Waste / discard"),
    "other": ("rect", "#FFFFFF", "#555555", "Other element"),
}
TYPE_ALIAS = {
    "instrument": "device", "unit": "device", "equipment": "device", "apparatus": "device", "pump": "device",
    "component": "device", "module": "device", "chamber": "vessel", "reservoir": "vessel", "container": "vessel",
    "reactor": "vessel", "tank": "vessel", "bottle": "vessel", "detector": "sensor", "readout": "sensor",
    "probe": "sensor", "software": "control", "computer": "control", "controller": "control",
    "reagent": "material", "sample": "material", "input": "material", "medium": "material", "cells": "material",
    "process": "step", "operation": "step", "task": "step", "action": "step", "technique": "method",
    "analysis": "method", "approach": "method", "check": "decision", "qc": "decision", "gate": "decision",
    "product": "output", "result": "output", "data": "output", "deliverable": "output", "goal": "milestone",
    "objective": "milestone", "aim": "milestone", "discard": "waste",
}
EDGE_TYPES = {
    # type: (color, width, dash, legend)
    "material": ("#0B5A95", 1.8, "", "Material / fluid flow"),
    "gas": ("#2A9DB5", 1.4, "6 3", "Gas flow"),
    "energy": ("#C0392B", 1.4, "", "Energy / power / heat / light"),
    "signal": ("#6A3D9A", 1.2, "4 3", "Signal / data / control"),
    "sequence": ("#222222", 1.3, "", "Step order (next)"),
    "recycle": ("#1B7F3B", 1.4, "8 3 2 3", "Recycle / return loop"),
    "waste": ("#7F7F7F", 1.2, "2 3", "To waste"),
    "depends": ("#8C8C8C", 1.1, "5 4", "Dependency / feeds into"),
    "other": ("#555555", 1.1, "", "Other relation"),
}
EDGE_ALIAS = {
    "flow": "material", "fluid": "material", "liquid": "material", "sample": "material", "mass": "material",
    "air": "gas", "power": "energy", "heat": "energy", "light": "energy", "electric": "energy",
    "data": "signal", "info": "signal", "information": "signal", "control": "signal", "next": "sequence",
    "then": "sequence", "order": "sequence", "seq": "sequence", "loop": "recycle", "return": "recycle",
    "feedback": "recycle", "reflux": "recycle", "discard": "waste", "dependency": "depends", "feeds": "depends",
    "input": "depends", "uses": "depends", "supports": "depends",
}

HEADER_KEYS = {"title", "figure_id", "mode", "direction", "language", "width_mm", "height_mm", "dpi", "caption",
               "font", "subtitle", "version", "source_note", "max_width_chars"}


def norm(s):
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = s.replace("µ", "u").replace("μ", "u")
    return "".join(ch for ch in s if ch.isalnum())


NUM_RE = re.compile(r"(?<![A-Za-z0-9.])\d+(?:[.,]\d+)?")


def numbers(s):
    return [n.replace(",", ".") for n in NUM_RE.findall(unicodedata.normalize("NFKC", s or ""))]


def parse_tail(tail):
    """Parse 'key=val key="v v" (I) @p3.2,p3.3 "quote" || note' -> attrs, refs, quote, note, basis."""
    note = ""
    if "||" in tail:
        tail, note = tail.split("||", 1)
        note = note.strip()
    tail = tail.replace("“", '"').replace("”", '"')
    quote = ""
    attrs, refs, basis = {}, [], ""
    # attrs with quoted values first (key="...")
    for m in re.finditer(r'(\w+)="([^"]*)"', tail):
        attrs[m.group(1)] = m.group(2)
    tail = re.sub(r'(\w+)="([^"]*)"', " ", tail)
    m = re.search(r'"(.+)"', tail)
    if m:
        quote = m.group(1).strip()
        tail = tail[:m.start()] + " " + tail[m.end():]
    for m in re.finditer(r"@([\w.\[\]\-,;]+)", tail):
        refs += [r for r in re.split(r"[,;]", m.group(1)) if r]
    tail = re.sub(r"@([\w.\[\]\-,;]+)", " ", tail)
    for m in re.finditer(r"(\w+)=([^\s]+)", tail):
        attrs[m.group(1)] = m.group(2)
    tail = re.sub(r"(\w+)=([^\s]+)", " ", tail)
    mb = re.search(r"\((F|S|I)\)", tail)
    if mb:
        basis = mb.group(1)
    return attrs, refs, quote, note, basis


def canon_type(t, table, alias):
    t = (t or "").strip().lower()
    if t in table:
        return t
    if t in alias:
        return alias[t]
    for k, v in alias.items():
        if k in t:
            return v
    return "other"


def parse(text):
    spec = {"header": {}, "stages": [], "nodes": [], "edges": [], "gaps": [], "confirm": [], "requirements": [],
            "notes": [], "legend": {}, "parse_errors": []}
    section = "header"
    eid = 0
    for ln_no, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not line.strip() or line.strip().startswith("#") and not line.startswith("##"):
            continue
        if line.startswith("##"):
            section = line.lstrip("#").strip().lower().split()[0] if line.lstrip("#").strip() else "notes"
            continue
        s = line.strip()
        try:
            if section == "header":
                if ":" in s:
                    k, v = s.split(":", 1)
                    spec["header"][k.strip().lower()] = v.strip()
            elif section in ("stages", "stage", "phases", "lanes"):
                parts = [p.strip() for p in s.split("|")]
                sid, label = parts[0], parts[1] if len(parts) > 1 else parts[0]
                sub = parts[2] if len(parts) > 3 else ""
                tail = parts[-1] if len(parts) > 2 else ""
                if len(parts) == 3 and not re.search(r'[@"]|\w=', parts[2]):
                    sub, tail = parts[2], ""
                attrs, refs, quote, note, basis = parse_tail(tail)
                spec["stages"].append({"id": sid, "label": label, "sub": sub, "refs": refs, "quote": quote,
                                       "note": note, "basis": basis, "attrs": attrs, "line": ln_no})
            elif section in ("nodes", "entities", "components"):
                parts = [p.strip() for p in s.split("|", 3)]
                if len(parts) < 2:
                    spec["parse_errors"].append(f"line {ln_no}: node needs 'ID | label | type | ...'")
                    continue
                nid, label = parts[0], parts[1]
                rtype = parts[2] if len(parts) > 2 else "other"
                attrs, refs, quote, note, basis = parse_tail(parts[3] if len(parts) > 3 else "")
                spec["nodes"].append({"id": nid, "label": label, "type": canon_type(rtype, NODE_TYPES, TYPE_ALIAS),
                                      "raw_type": rtype, "attrs": attrs, "refs": refs, "quote": quote,
                                      "note": note, "basis": basis, "line": ln_no})
            elif section in ("edges", "relations", "connections", "flows"):
                m = re.match(r"^(?:(\w+)\s*:\s*)?([\w\-.]+)\s*(<->|->|=>|-->|→)\s*([\w\-.]+)\s*(.*)$", s)
                if not m:
                    spec["parse_errors"].append(f"line {ln_no}: edge must look like 'A -> B | label | type | ...'")
                    continue
                eid += 1
                rest = [p.strip() for p in m.group(5).lstrip("|").split("|", 2)] if m.group(5).strip() else []
                label = rest[0] if rest else ""
                rtype = rest[1] if len(rest) > 1 else "other"
                attrs, refs, quote, note, basis = parse_tail(rest[2] if len(rest) > 2 else "")
                if len(rest) == 1 and re.search(r'[@"]', label):
                    attrs, refs, quote, note, basis = parse_tail(label)
                    label = ""
                spec["edges"].append({"id": m.group(1) or f"E{eid}", "src": m.group(2), "dst": m.group(4),
                                      "both": m.group(3) == "<->", "label": label,
                                      "type": canon_type(rtype, EDGE_TYPES, EDGE_ALIAS), "raw_type": rtype,
                                      "attrs": attrs, "refs": refs, "quote": quote, "note": note, "basis": basis,
                                      "line": ln_no})
            elif section == "legend":
                if "=" in s:
                    k, v = s.split("=", 1)
                    spec["legend"][k.strip().lower()] = v.strip()
            elif section in ("requirements", "requirement"):
                req, ids = (s.split("=>", 1) + [""])[:2]
                spec["requirements"].append({"text": req.strip("- ").strip(),
                                             "ids": [i.strip() for i in re.split(r"[,\s]+", ids) if i.strip()]})
            elif section in ("gaps", "confirm", "notes"):
                item = s.lstrip("- ").strip()
                spec[section].append(item)
            else:
                spec["notes"].append(s.lstrip("- ").strip())
        except Exception as e:  # never die on one bad line
            spec["parse_errors"].append(f"line {ln_no}: {e}")
    h = spec["header"]
    h.setdefault("mode", "route" if spec["stages"] else "process")
    h["mode"] = h["mode"].split()[0].lower()
    if h["mode"] not in ("route", "apparatus", "process"):
        h["mode"] = "process"
    h.setdefault("direction", "TB" if h["mode"] == "route" else "LR")
    if h["mode"] == "route" and spec["stages"]:
        h["direction"] = "TB"  # routes always use stage bands (stages never split across rows)
    h["direction"] = "TB" if h["direction"].upper().startswith("T") else "LR"
    return spec


def load_units(path):
    data = json.load(open(path, encoding="utf8"))
    units = data["units"]
    return units, {u["id"]: i for i, u in enumerate(units)}


def resolve_ref(ref, idx):
    if ref in idx:
        return ref
    r = ref.strip(".")
    for cand in (r, r.lower(), "s" + r.lstrip("sS"), r.replace("P", "p")):
        if cand in idx:
            return cand
    return None


def verify_item(item, units, idx, kind):
    """Check refs + quote + numbers. Returns dict with status and messages."""
    res = {"refs": [], "status": "unsourced", "msgs": [], "pos": None, "anchor": None}
    refs = [resolve_ref(r, idx) for r in item.get("refs", [])]
    bad = [r for r, rr in zip(item.get("refs", []), refs) if rr is None]
    refs = [r for r in refs if r]
    res["refs"] = refs
    if bad:
        res["msgs"].append(("ERROR", f"unknown source id(s) {bad}"))
    q = item.get("quote", "")
    frags = [norm(f) for f in re.split(r"\.\.\.|…", q) if norm(f)]
    if frags:
        def hit(ids):
            for i in ids:
                t = norm(units[idx[i]]["text"])
                if all(f in t for f in frags):
                    return i
            return None
        h = hit(refs)
        if h:
            res["status"], res["anchor"] = "verified", h
        else:
            # cross-unit join (quote spans two consecutive units) then global search
            h2 = None
            for i in refs:
                k = idx[i]
                if k + 1 < len(units):
                    t = norm(units[k]["text"] + units[k + 1]["text"])
                    if all(f in t for f in frags):
                        h2 = i
                        break
            if h2:
                res["status"], res["anchor"] = "verified", h2
            else:
                h3 = hit([u["id"] for u in units])
                if h3:
                    res["status"], res["anchor"] = "re-anchored", h3
                    res["msgs"].append(("WARN", f"quote found in {h3}, not in cited {refs or '-'}; re-anchored"))
                    res["refs"] = [h3] + [r for r in refs if r != h3]
                else:
                    res["status"] = "quote-not-found"
                    res["msgs"].append(("ERROR", f'quote not found verbatim in material: "{q[:60]}"'))
    elif refs:
        res["status"] = "cited"
        res["anchor"] = refs[0]
    if item.get("basis") == "I":
        res["status"] = "inferred" if res["status"] in ("unsourced", "cited") else res["status"]
        if not item.get("note"):
            res["msgs"].append(("WARN", "(I) inferred item without '|| reason'"))
    if res["status"] == "unsourced" and kind != "edge-seq":
        res["msgs"].append(("ERROR", "no @source id and no quote: every element must trace to the material"))
    # numbers in the label must exist in the quote or cited unit text
    label = item.get("label", "") + " " + item.get("sub", "") + " " + " ".join(
        str(v) for k, v in item.get("attrs", {}).items() if k in ("value", "cond", "param", "qty"))
    pool = q + " " + " ".join(units[idx[r]]["text"] for r in res["refs"] if r in idx)
    pool_nums = set(numbers(pool))
    for n in numbers(label):
        if n not in pool_nums and n.rstrip("0").rstrip(".") not in {p.rstrip("0").rstrip(".") for p in pool_nums}:
            if kind == "node" and item.get("attrs", {}).get("step") and n == str(item["attrs"]["step"]):
                continue
            if re.fullmatch(r"\d", n) and kind == "stage":
                continue  # stage ordinal like "Stage 2"
            res["msgs"].append(("ERROR", f"number {n} in label not found in its quote/cited unit"))
    anchor = res["anchor"] or (res["refs"][0] if res["refs"] else None)
    res["pos"] = idx.get(anchor) if anchor else None
    return res


def step_key(s):
    m = re.match(r"^(\d+)([a-z]?)", str(s).strip().lower())
    return (int(m.group(1)), m.group(2)) if m else None


def check(spec, units, idx):
    """Structural + source checks. Returns (verifications, checks list, messages)."""
    msgs = [("ERROR", e) for e in spec["parse_errors"]]
    ver = {}
    node_ids = [n["id"] for n in spec["nodes"]]
    stage_ids = [s["id"] for s in spec["stages"]]
    for coll, kind in (("stages", "stage"), ("nodes", "node"), ("edges", "edge")):
        for it in spec[coll]:
            kk = "edge-seq" if kind == "edge" and it["type"] in ("sequence", "depends") and not it["quote"] \
                and not it["refs"] else kind
            v = verify_item(it, units, idx, kk)
            if kk == "edge-seq" and v["status"] == "unsourced":
                v["status"] = "derived-from-endpoints"
            ver[it["id"]] = v
            for lvl, m in v["msgs"]:
                msgs.append((lvl, f"{kind} {it['id']} (line {it['line']}): {m}"))
    if len(node_ids) > 24:
        msgs.append(("WARN", f"{len(node_ids)} nodes in one panel (> 24): the figure will be taller than a page; group "
                     "consecutive sub-steps or minor parts into one node with value=\"...\" and rebuild"))
    dup = {i for i in node_ids if node_ids.count(i) > 1}
    if dup:
        msgs.append(("ERROR", f"duplicate node ids {sorted(dup)}"))
    if len(set(stage_ids) & set(node_ids)):
        msgs.append(("ERROR", "stage and node ids must differ"))
    for n in spec["nodes"]:
        st = n["attrs"].get("stage")
        if st and st not in stage_ids:
            msgs.append(("ERROR", f"node {n['id']}: stage={st} is not a declared stage"))
        if spec["stages"] and spec["header"]["mode"] == "route" and not st:
            msgs.append(("WARN", f"node {n['id']}: no stage= in route mode (placed in an extra band)"))
    for s in spec["stages"]:
        if not any(n["attrs"].get("stage") == s["id"] for n in spec["nodes"]):
            msgs.append(("WARN", f"stage {s['id']} has no nodes"))
    deg = {i: 0 for i in node_ids}
    pairs = set()
    for e in spec["edges"]:
        for end in (e["src"], e["dst"]):
            if end not in deg:
                msgs.append(("ERROR", f"edge {e['id']} (line {e['line']}): endpoint {end} is not a node (dangling)"))
        if e["src"] == e["dst"]:
            msgs.append(("ERROR", f"edge {e['id']}: self-loop"))
        if (e["src"], e["dst"]) in pairs:
            msgs.append(("WARN", f"edge {e['id']}: duplicate connection {e['src']}->{e['dst']}"))
        pairs.add((e["src"], e["dst"]))
        if e["src"] in deg:
            deg[e["src"]] += 1
        if e["dst"] in deg:
            deg[e["dst"]] += 1
    iso = [i for i, d in deg.items() if d == 0]
    if iso and len(spec["nodes"]) > 1:
        msgs.append(("WARN", f"unconnected nodes {iso} (fine for a parts list, otherwise add the stated link)"))
    # step numbering: contiguous, and in source order
    steps = [(step_key(n["attrs"]["step"]), n) for n in spec["nodes"] if n["attrs"].get("step")]
    steps = [(k, n) for k, n in steps if k]
    step_report = {"numbered": len(steps), "contiguous": True, "source_order": True, "issues": []}
    if steps:
        mains = sorted({k[0] for k, _ in steps})
        if mains != list(range(mains[0], mains[0] + len(mains))) or mains[0] != 1:
            step_report["contiguous"] = False
            step_report["issues"].append(f"step numbers {mains} are not 1..n")
            msgs.append(("ERROR", f"step numbering not contiguous from 1: {mains}"))
        dup_steps = [k for k in {k for k, _ in steps} if sum(1 for kk, _ in steps if kk == k) > 1]
        if dup_steps:
            msgs.append(("ERROR", f"duplicate step numbers {sorted(dup_steps)} (use 3a/3b for parallel branches)"))
        ordered = sorted(steps, key=lambda x: x[0])
        last_pos, last_id = -1, None
        for k, n in ordered:
            p = ver.get(n["id"], {}).get("pos")
            if p is None:
                continue
            if p < last_pos and not n["attrs"].get("order_note"):
                step_report["source_order"] = False
                step_report["issues"].append(f"step {n['attrs']['step']} ({n['id']}) is cited before step of {last_id}")
                msgs.append(("WARN", f"step {n['attrs']['step']} ({n['id']}) cites text that comes BEFORE the previous "
                             f"step's text ({last_id}); check order or add order_note=... with the reason"))
            last_pos, last_id = max(last_pos, p), n["id"]
        smap = {n["id"]: k for k, n in steps}
        for e in spec["edges"]:
            a, b = smap.get(e["src"]), smap.get(e["dst"])
            if a and b and a[0] == b[0] and a[1] and b[1] and e["type"] != "recycle":
                msgs.append(("WARN", f"edge {e['id']} chains parallel siblings {a[0]}{a[1]} -> {b[0]}{b[1]}: parallel "
                             "branches share a predecessor and a merge step; remove this edge unless the text states "
                             "the order"))
        for e in spec["edges"]:
            if e["type"] in ("sequence", "material") and e["src"] in smap and e["dst"] in smap:
                if smap[e["src"]][0] > smap[e["dst"]][0] and e["type"] != "recycle":
                    msgs.append(("ERROR", f"edge {e['id']} {e['src']}->{e['dst']} runs against step order "
                                 f"({smap[e['src']]} -> {smap[e['dst']]}); reverse it or type it recycle"))
    for r in spec["requirements"]:
        miss = [i for i in r["ids"] if i not in node_ids and i not in stage_ids and
                i not in [e["id"] for e in spec["edges"]] and i.lower() not in ("gap", "legend", "export", "edit")]
        if miss:
            msgs.append(("WARN", f"requirement '{r['text'][:40]}' points at unknown ids {miss}"))
    return ver, step_report, msgs


PANEL_RE = re.compile(r"^={2,}\s*panel\s+([A-Za-z0-9]+)\s*[:\-]?\s*(.*?)\s*=*\s*$", re.I)


def parse_multi(text):
    """Split '=== panel A: title ===' sections; header lines before the first panel are shared defaults.
    Returns (merged_spec, panels) where panels is [] for a single-panel spec."""
    lines = text.splitlines()
    starts = [i for i, l in enumerate(lines) if PANEL_RE.match(l.strip())]
    if not starts:
        return parse(text), []
    head = "\n".join(l for l in lines[:starts[0]] if not l.startswith("##"))
    shared = parse(head)["header"]
    panels = []
    for k, st in enumerate(starts):
        m = PANEL_RE.match(lines[st].strip())
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        body = "\n".join(lines[st + 1:end])
        sub_head = "\n".join(f"{kk}: {vv}" for kk, vv in shared.items() if kk not in ("mode", "direction", "title"))
        sp = parse(sub_head + "\n" + body)
        for ln_it in sp["stages"] + sp["nodes"] + sp["edges"]:
            ln_it["line"] += st + 1 - (sub_head.count("\n") + 1)
        sp["letter"] = m.group(1).upper()
        sp["title"] = sp["header"].get("title") or m.group(2)
        panels.append(sp)
    merged = {"header": dict(shared), "stages": [], "nodes": [], "edges": [], "gaps": [], "confirm": [],
              "requirements": [], "notes": [], "legend": {}, "parse_errors": []}
    merged["header"].setdefault("mode", panels[0]["header"]["mode"])
    merged["header"].setdefault("direction", panels[0]["header"]["direction"])
    eids = set()
    for sp in panels:
        for e in sp["edges"]:
            if e["id"] in eids or re.fullmatch(r"E\d+", e["id"]):
                e["id"] = f"{sp['letter']}{e['id']}" if not e["id"].startswith(sp["letter"]) else e["id"]
            eids.add(e["id"])
        for k in ("stages", "nodes", "edges", "gaps", "confirm", "requirements", "notes", "parse_errors"):
            merged[k] += sp[k]
        merged["legend"].update(sp["legend"])
    return merged, panels
