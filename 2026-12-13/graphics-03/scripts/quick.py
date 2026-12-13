"""One-command local revisions for the two common case types; writes every contract file in one go.

  # restore one object (legend, colour bar, panel label...) from an older version into the base
  python3 quick.py restore --from /input/reference.png --target "Legend" [--box L T R B] \
          [--base /input/current.png] [--names r12 r9 r13]

  # replace text labels, one round per edit, each round built on the previous one
  python3 quick.py text --edit "Week 2=>Week 3" --edit "Ctrl=>Control@left" [--base /input/current.png] \
          [--names r6 r7 r8]
      edit syntax: OLD=>NEW[@center|@left|@right][@L,T,R,B]   (box = old label plus a few px of background)

Reads /input/case.json (case_id, output_contract), writes /app/work/plan.json, runs revise.py (which refuses
any change outside the edit boxes), then writes the contract files into the output root: figure(s), comparison,
changes.md (a measured draft: review and complete it) and result.json. Prints a short JSON summary.
`--names` = version ids for base, reference/rounds, result (used in captions and changes.md).
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import probe  # noqa: E402
import os
WORK = Path(os.environ.get("REVISE_WORK", "/app/work"))


def contract(case):
    oc = case.get("output_contract", {})
    keys = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in oc.items()}
    comp = next((k for k, v in keys.items() if re.search(r"compar|before|after", k + str(v), re.I)), None)
    chg = next((k for k, v in keys.items() if str(v).lower().endswith(".md")), None)
    fig = "figure" if "figure" in keys else next((k for k, v in keys.items() if str(v).lower().endswith(".png") and k != comp), None)
    rounds = [k for k, v in keys.items() if k not in (comp, chg, fig) and str(v).lower().endswith(".png")]
    return keys, fig, comp, chg, rounds


def norm(t):
    return re.sub(r"[\s]+", "", (t or "").lower().replace("×", "x"))


def pad(box, n, size):
    return [max(0, box[0] - n), max(0, box[1] - n), min(size[0], box[2] + n), min(size[1], box[3] + n)]


def inter(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def run_revise(plan, out):
    r = subprocess.run([sys.executable, str(HERE / "revise.py"), str(plan), str(out)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("revise.py refused: " + (r.stdout + r.stderr)[-1500:])
    rep = json.loads(r.stdout)
    (WORK / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    return rep


def zh(case):
    t = Path(case.get("task_file", "/input/task.md"))
    try:
        return bool(re.search(r"[一-鿿]", t.read_text()))
    except Exception:
        return False


def finish(case, keys, chg, out, md):
    out.mkdir(parents=True, exist_ok=True)
    if chg:
        (out / keys[chg]).write_text(md)
    res = {"case_id": case.get("case_id")}
    res.update(keys)
    (out / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    for name in ("plan.json", "report.json"):
        src = WORK / name
        if src.exists():
            (out / ("revision_" + name.replace(".json", "") + ".json")).write_text(src.read_text())


def cmd_restore(a):
    case = json.loads(Path(a.case).read_text()); out = Path(a.out or case.get("output_root", "/app/output"))
    keys, fig, comp, chg, rounds = contract(case)
    names = (a.names + ["base", "reference", "result"])[:3] if a.names else ["base", "reference", "result"]
    d = probe.diff_data(a.src, a.base)
    if "regions_largest_first" not in d:
        raise SystemExit(json.dumps({"error": "versions not comparable", "diff": d}, indent=1))
    regs = d["regions_largest_first"]
    size = d["new_size"]; scale = d.get("scale")
    if a.box:
        box = [int(v) for v in a.box]
    else:
        words = [w for w in norm(a.target).split(",") if w] or [norm(a.target)]
        hits = [r for r in regs if any(w in norm(r.get("old_text")) or w in norm(r.get("new_text")) for w in words)]
        if not hits:
            raise SystemExit(json.dumps({"error": f"no changed region mentions {a.target!r}; pass --box",
                                         "regions": [{k: r.get(k) for k in ("box", "old_text", "new_text", "changed_px")} for r in regs]},
                                        ensure_ascii=False, indent=1))
        box = hits[0]["box"]
    box = pad(box, 6, size)
    others = [r for r in regs if not inter(r["box"], box)]
    op = {"op": "copy", "from": "ref", "box": box}
    if scale:
        sx, sy = d["scale_new_over_old"]
        op["src"] = [round(box[0] * d["old_size"][0] / size[0], 3), round(box[1] * d["old_size"][1] / size[1], 3),
                     round(box[2] * d["old_size"][0] / size[0], 3), round(box[3] * d["old_size"][1] / size[1], 3)]
        op["resample"] = True
    locks = [{"box": pad(r["box"], 2, size), "version": "original"} for r in others]
    figname = keys[fig]
    cz = zh(case)
    caps = ([f"修改前：{names[0]}", f"修改后：{names[2]}", f"依据：{names[1]}"] if cz else
            [f"Before: {names[0]}", f"After: {names[2]}", f"Reference: {names[1]}"])
    plan = {"source": a.base, "images": {"ref": a.src},
            "versions": [{"name": "result", "parent": "original", "output": figname, "operations": [op], "locks": locks}]}
    if comp:
        plan["comparison"] = {"versions": ["original", "result", "ref"], "captions": caps, "output": keys[comp],
                              "notes": [("只替换框内区域 %s；框外像素改动 0" if cz else "Only box %s replaced; 0 px changed outside") % box]}
    WORK.mkdir(parents=True, exist_ok=True)
    Path(str(WORK / "plan.json")).write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    rep = run_revise(Path(str(WORK / "plan.json")), out)
    v = rep["versions"][0]
    after = probe.diff_data(a.base, str(out / figname))
    left = probe.diff_data(a.src, str(out / figname))
    import numpy as np
    from PIL import Image
    fin = probe.load(str(out / figname)); refim = probe.load(a.src)
    if refim.size != fin.size:
        refim = refim.resize(fin.size, Image.Resampling.LANCZOS)
    crop = (box[0], box[1], box[2], box[3])
    mae = float(np.abs(np.asarray(fin.crop(crop)).astype(int) - np.asarray(refim.crop(crop)).astype(int)).mean())
    still = [] if mae < (3.0 if scale else 0.5) else [r["box"] for r in left.get("regions_largest_first", []) if inter(r["box"], box)]
    if scale:
        others = sorted(others, key=lambda r: -r["changed_px"])[:5]
    prot = "\n".join(f"| {i+1} | {r['box']} | {r.get('old_text') or ''} -> {r.get('new_text') or ''} | {next((l['changed_px'] for l in v['locks'] if inter(l['box'], r['box'])), 0)} |"
                     for i, r in enumerate(others))
    md = f"""# Changes: {case.get('case_id')} {case.get('title', '')}

Base: `{a.base}` ({names[0]}), {size[0]}x{size[1]} px, kept as the canvas. Source of truth for the target: `{a.src}` ({names[1]}){' (exported at another resolution; resampled x%.4f)' % scale if scale else ''}.

## Edit
| # | version (parent) | object | operation | box [l,t,r,b] | changed px |
|---|---|---|---|---|---|
| 1 | {names[2]} ({names[0]}) | {a.target} | pixel copy from {names[1]}{' (resampled)' if scale else ' (1:1, no redraw)'} | {box} | {v['changed_px_vs_parent']} |

Target text before: "{next((r.get('new_text') for r in regs if r['box'] and inter(r['box'], box)), '')}"; in {names[1]}: "{next((r.get('old_text') for r in regs if inter(r['box'], box)), '')}" (OCR, approximate spelling).

## Protected elements ({'CANDIDATES - ' if scale else ''}other differences between {names[1]} and {names[0]} = later accepted edits, kept from {names[0]})
{'The versions differ in resolution, so tick labels, glyph and bar edges also differ after resampling (rendering residue, not edits). EDIT THIS TABLE: keep only the edits that task.md / versions.json name, give each its name; drop the rest and mention residue in one line.' if scale else ''}
| # | box | OCR {names[1]} -> {names[0]} | changed px in final |
|---|---|---|---|
{prot or '| - | none detected | | |'}

All pixels outside the edit box: {v['changed_outside_op_boxes']} changed (revise.py check).

## Verification (measured)
- `{names[0]}` -> final: changed regions = {[r['box'] for r in after.get('regions_largest_first', [])]}.
- `{names[1]}` -> final inside the edit box: mean abs difference {mae:.2f} / 255 {'(identical: restored)' if mae < 0.5 else ('(resampled copy: restored)' if not still else '(still differs: inspect)')}.
- Canvas unchanged: {size[0]}x{size[1]}.

## Files
- `{figname}`: final figure. {('`' + keys[comp] + '`: before / after / reference, full views with the edit framed and enlarged detail crops.') if comp else ''}
- `revision_plan.json`, `revision_report.json`: rerun with `python3 revise.py revision_plan.json OUT`.

## Limits
{'Pixels in the box come from the older export resampled to this resolution, so their sharpness can differ slightly from the surroundings.' if scale else 'None known: the box is a 1:1 copy of the reference pixels.'}
"""
    finish(case, keys, chg, out, md)
    print(json.dumps({"box": box, "resampled": bool(scale), "changed_px": v["changed_px_vs_parent"],
                      "outside": v["changed_outside_op_boxes"], "protected_regions": [r["box"] for r in others],
                      "target_mae_vs_reference": round(mae, 2), "target_still_differs_from_reference": still, "files": sorted(p.name for p in out.iterdir()),
                      "next": "read changes.md, check the target and protected lists against the task, fix wording/version ids"},
                     ensure_ascii=False, indent=1))


def expand_label(path, box, found, wanted):
    """OCR may return only part of a label (e.g. 'Week' of 'Week 2'): grow the box along its text line over
    contiguous ink, up to the width the full label should have."""
    import numpy as np
    from PIL import Image
    im = np.asarray(probe.load(path)).astype(int)
    x0, y0, x1, y1 = box
    h = max(y1 - y0, 6)
    band = im[y0:y1]
    ring = np.concatenate([im[max(0, y0 - 3)][x0:x1], im[min(im.shape[0] - 1, y1 + 2)][x0:x1]])
    bg = np.median(ring, 0)
    ink = (np.abs(band - bg).max(2) > 60).any(0)
    per_char = (x1 - x0) / max(len(norm(found)), 1)
    want = per_char * len(norm(wanted)) * 1.4 + h
    gap = int(0.9 * h)
    def grow(x, step):
        last = x
        while 0 <= x + step < ink.shape[0] and abs(x - (x0 if step < 0 else x1)) < want:
            x += step
            if ink[x]:
                last = x
            elif abs(x - last) > gap:
                break
        return last
    nx0, nx1 = grow(x0, -1), grow(x1 - 1, 1) + 1
    return [min(x0, nx0), y0, max(x1, nx1), y1]


def cmd_text(a):
    case = json.loads(Path(a.case).read_text()); out = Path(a.out or case.get("output_root", "/app/output"))
    keys, fig, comp, chg, rounds = contract(case)
    from PIL import Image
    size = Image.open(a.base).size
    edits = []
    for e in a.edit:
        parts = e.split("@")
        old, new = parts[0].split("=>")
        align, box = "center", None
        for p in parts[1:]:
            if p in ("center", "left", "right"):
                align = p
            elif p:
                box = [int(v) for v in p.split(",")]
        if box is None:
            f = probe.find_data(a.base, old)
            hits = [h for h in f["hits"] if norm(old) in norm(h["text"]) or norm(h["text"]) in norm(old)] or f["hits"]
            if not hits:
                raise SystemExit(json.dumps({"error": f"label {old!r} not found by OCR; pass @L,T,R,B"}, ensure_ascii=False))
            box = expand_label(a.base, hits[0]["box"], hits[0]["text"], old)
            box = pad(box, 6, size)
        edits.append({"old": old, "new": new, "align": align, "box": box})
    n = len(edits)
    names = a.names if a.names and len(a.names) >= n + 1 else ["base"] + [f"round{i+1}" for i in range(n)]
    versions = []; parent = "original"
    for i, e in enumerate(edits):
        name = f"r{i+1}"
        outname = keys[fig] if i == n - 1 else (keys[rounds[i]] if i < len(rounds) else None)
        ver = {"name": name, "parent": parent,
               "operations": [{"op": "text", "box": e["box"], "text": e["new"], "old_text": e["old"], "align": e["align"],
                               "font": a.font}],
               "locks": [{"box": edits[j]["box"], "version": f"r{j+1}"} for j in range(i)]}
        if outname:
            ver["output"] = outname
        versions.append(ver); parent = name
    cz = zh(case)
    caps = [("输入：" if cz else "Input: ") + names[0]] + [names[i + 1] for i in range(n)]
    plan = {"source": a.base, "versions": versions}
    if comp:
        plan["comparison"] = {"versions": ["original"] + [f"r{i+1}" for i in range(n)], "captions": caps, "output": keys[comp]}
    WORK.mkdir(parents=True, exist_ok=True)
    Path(str(WORK / "plan.json")).write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    rep = run_revise(Path(str(WORK / "plan.json")), out)
    rows = []
    for i, (e, v) in enumerate(zip(edits, rep["versions"])):
        o = v["ops"][0]
        ocr = (v.get("ocr_after") or [{}])[0].get("text")
        rows.append(f"| {i+1} | {names[i+1]} ({names[i]}) | \"{e['old']}\" -> \"{e['new']}\" | text re-set: DejaVu Sans {o.get('size_px')} px, colour {o.get('color')}, background {o.get('background')}, aligned {e['align']} to the old ink box {o.get('old_ink_box')} | {e['box']} | {v['changed_px_vs_parent']} | {v['changed_outside_op_boxes']} | {ocr} |")
    lockrows = [f"| {names[j+1]} edit kept in {names[i+1]} | {l['box']} | {l['changed_px']} |" for i, v in enumerate(rep["versions"]) for j, l in enumerate(v["locks"])]
    final = rep["versions"][-1]
    md = f"""# Changes: {case.get('case_id')} {case.get('title', '')}

Base: `{a.base}` ({names[0]}), {size[0]}x{size[1]} px; every round starts from the previous round.

## Edits
| # | version (parent) | change | how | box [l,t,r,b] | changed px | px changed outside box | OCR after |
|---|---|---|---|---|---|---|---|
{chr(10).join(rows)}

## Protected elements
| element | box | changed px |
|---|---|---|
{chr(10).join(lockrows) if lockrows else ''}
| everything outside the edit boxes (final vs base) | whole canvas | 0 outside the boxes (checked per round) |

(Add the accepted earlier edits named in the task with their boxes; they lie outside the edit boxes and are therefore unchanged.)

## Verification (measured)
- revise.py: changed_outside_op_boxes = 0 in every round; locks of earlier rounds = 0 changed px.
- OCR after each edit is listed above (OCR may render x for the multiplication sign, B for beta, u for mu).
- Canvas unchanged: {size[0]}x{size[1]}.

## Files
- {', '.join('`' + v['output'] + '`' for v in rep['versions'] if v.get('output'))}: round outputs (last = final figure).
{('- `' + keys[comp] + '`: every version side by side, edits framed, enlarged detail crops.') if comp else ''}
- `revision_plan.json`, `revision_report.json`: rerun with `python3 revise.py revision_plan.json OUT`.

## Limits
Re-set text is rendered with DejaVu Sans matched to the old glyph height/width; antialiasing can differ slightly from the original renderer.
"""
    finish(case, keys, chg, out, md)
    print(json.dumps({"edits": edits, "rounds": [{k: v.get(k) for k in ("version", "output", "changed_px_vs_parent", "changed_outside_op_boxes", "ocr_after", "locks")} for v in rep["versions"]],
                      "warnings": [o.get("warning") for v in rep["versions"] for o in v["ops"] if o.get("warning")],
                      "files": sorted(p.name for p in out.iterdir()),
                      "next": "check OCR/warnings; read changes.md and add the task's accepted earlier edits; fix version ids"},
                     ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("restore"); r.add_argument("--from", dest="src", required=True); r.add_argument("--target", default="")
    r.add_argument("--box", nargs=4, type=int); r.add_argument("--base", default="/input/current.png")
    r.add_argument("--names", nargs="*"); r.add_argument("--case", default="/input/case.json"); r.add_argument("--out")
    t = sub.add_parser("text"); t.add_argument("--edit", action="append", required=True)
    t.add_argument("--base", default="/input/current.png"); t.add_argument("--names", nargs="*")
    t.add_argument("--font", default="sans"); t.add_argument("--case", default="/input/case.json"); t.add_argument("--out")
    a = ap.parse_args()
    cmd_restore(a) if a.cmd == "restore" else cmd_text(a)


if __name__ == "__main__":
    main()
