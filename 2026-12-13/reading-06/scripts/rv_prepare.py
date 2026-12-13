#!/usr/bin/env python3
"""Step 1 of repro-verify: inventory the case package, extract anchored text, mine parameters / reported values /
tolerances / availability statements, snapshot the environment, detect runnable candidates, write a draft
result.json and /app/work/digest.md.

usage: rv_prepare.py [--input /input] [--work /app/work] [--out /app/output]
"""
import argparse
import ast
import json
import os
import platform
import re
import sys
import tarfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rv_common as C  # noqa: E402

PARAM_WORDS = (r"learning rate|lr\b|batch size|epoch|iteration|step size|time step|\bdt\b|\bh\s*=|tolerance|tol\b|"
               r"seed|random state|alpha|lambda|regulari[sz]|penalty|max_iter|n_estimators|depth|kernel|grid|mesh|"
               r"resolution|sample size|\bn\s*=|folds?|cross-validation|split|train|test|validation|threshold|"
               r"precision|float32|float64|double|single precision|order|degree|population|generations|"
               r"mutation|crossover|initial|boundary|temperature|pressure|cutoff|basis|"
               r"步长|学习率|迭代|容差|种子|网格|阈值|样本|折|参数|精度|初始|边界")
METRIC_WORDS = (r"error|rmse|mae|mse|r\^?2|r²|accuracy|auc|f1|loss|converge|order of convergence|residual|"
                r"speed-?up|runtime|wall|table\s*\d|fig(?:ure)?\.?\s*\d|achiev|obtain|report|result|"
                r"误差|精度|收敛|准确率|结果|表\s*\d|图\s*\d|耗时|残差")
TOL_WORDS = r"toleran|rtol|atol|within|±|\+/-|容差|允许偏差|误差范围|阈值|pre-?regist|事前"
AVAIL_WORDS = (r"https?://|github|gitlab|zenodo|figshare|doi\.org|available|upon request|on request|license|licen[cs]e|"
               r"MIT|GPL|BSD|Apache|CC[- ]BY|version|v\d+\.\d+|commit|release|repository|supplement|appendix|"
               r"pmlb|dataset|data are|hardware|gpu|cpu|python\s*\d|numpy|scipy|scikit|pytorch|tensorflow|"
               r"代码|数据|仓库|附录|补充材料|许可|版本|申请|公开")


def load_case(inp):
    path = os.path.join(inp, "case.json")
    case = C.read_json(path, None)
    if case is None:
        for root, _, files in os.walk(inp):
            for f in files:
                if f.endswith(".json"):
                    case = C.read_json(os.path.join(root, f), None)
                    if isinstance(case, dict) and "case_id" in case:
                        return case, os.path.join(root, f)
        return {}, None
    return case, path


def unpack_archives(inp, work, inventory):
    extra = []
    for it in list(inventory):
        if it["kind"] != "archive":
            continue
        dest = os.path.join(work, "unpacked", re.sub(r"[^A-Za-z0-9_.-]", "_", it["path"]))
        try:
            src = os.path.join(inp, it["path"])
            if zipfile.is_zipfile(src):
                with zipfile.ZipFile(src) as z:
                    names = [n for n in z.namelist() if not n.startswith("/") and ".." not in n]
                    z.extractall(dest, members=names)
            elif tarfile.is_tarfile(src):
                with tarfile.open(src) as t:
                    mem = [m for m in t.getmembers() if not m.name.startswith("/") and ".." not in m.name
                           and (m.isfile() or m.isdir())]
                    t.extractall(dest, members=mem)
            else:
                continue
            it["unpacked_to"] = dest
            for root, _, files in os.walk(dest):
                for f in files:
                    full = os.path.join(root, f)
                    extra.append({"path": os.path.relpath(full, work), "abs": full, "size": os.path.getsize(full),
                                  "sha256_16": C.sha256_file(full), "kind": C.kind_of(full), "from_archive": it["path"]})
        except Exception as e:  # noqa: BLE001
            it["unpack_error"] = repr(e)
    return extra


def pdf_pages(path):
    pages = []
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        if doc.needs_pass:
            return None, "encrypted"
        for pg in doc:
            blocks = [b[4] for b in pg.get_text("blocks") if len(b) > 6 and b[6] == 0 and b[4].strip()]
            pages.append("\n\n".join(blocks))
        if any(p.strip() for p in pages):
            return pages, "pymupdf"
    except Exception:  # noqa: BLE001
        pass
    if C.which("pdftotext"):
        rc, out, _ = C.run_cmd(["pdftotext", "-layout", path, "-"], timeout=40)
        if rc == 0 and out.strip():
            return out.split("\f"), "pdftotext"
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            pages = [(p.extract_text() or "") for p in pdf.pages]
        if any(p.strip() for p in pages):
            return pages, "pdfplumber"
    except Exception:  # noqa: BLE001
        pass
    if C.which("pdftoppm") and C.which("tesseract"):
        return None, "no_text_layer(ocr_possible)"
    return None, "no_text_layer"


def docx_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "replace")
        paras = re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S)
        return [re.sub(r"<[^>]+>", "", p) for p in paras]
    except Exception:  # noqa: BLE001
        return []


def extract_units(inv_item):
    """Return list of (anchor, text) units for a document-like file."""
    p, k = inv_item["abs"], inv_item["kind"]
    name = inv_item["path"]
    units = []
    if k == "pdf":
        pages, how = pdf_pages(p)
        inv_item["text_extraction"] = how
        if pages:
            for i, pg in enumerate(pages, 1):
                paras = [x for x in re.split(r"\n\s*\n", pg) if x.strip()]
                for j, para in enumerate(paras, 1):
                    units.append((f"{name}#p{i}.{j}", C.norm_ws(para)))
    elif k == "docx":
        for i, para in enumerate(docx_text(p), 1):
            if para.strip():
                units.append((f"{name}#para{i}", C.norm_ws(para)))
        inv_item["text_extraction"] = "docx-xml"
    elif k == "data" and p.lower().endswith((".csv", ".tsv", ".dat", ".txt")):
        lines = C.read_text(p, limit=2_000_000).splitlines()
        for i, line in enumerate(lines[:6], 1):
            units.append((f"{name}#L{i}", line.rstrip()[:300]))
        if len(lines) > 6:
            units.append((f"{name}#L{len(lines)}", f"[... {len(lines)} lines in total; last line: {lines[-1][:200]}]"))
        inv_item["text_extraction"] = "preview"
    elif k in ("text", "meta", "case") or k.startswith("code:") or (k == "data" and inv_item["size"] < 60000
                                                              and p.lower().endswith(".json")):
        txt = C.read_text(p)
        for i, line in enumerate(txt.splitlines(), 1):
            if line.strip():
                units.append((f"{name}#L{i}", line.rstrip()))
        inv_item["text_extraction"] = "text"
    return units


# ---------------------------------------------------------------- code analysis
def py_params(path, rel):
    out = {"params": [], "imports": [], "seeds": [], "dtypes": [], "reads": [], "main": False, "argparse": [],
           "functions": []}
    src = C.read_text(path)
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        out["syntax_error"] = str(e)
        return out

    def lit(node):
        try:
            return ast.literal_eval(node)
        except Exception:  # noqa: BLE001
            try:
                return ast.unparse(node)[:60]
            except Exception:  # noqa: BLE001
                return "?"

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mod = node.module if isinstance(node, ast.ImportFrom) else None
            names = [mod] if mod else [a.name for a in node.names]
            for n in names:
                if n:
                    out["imports"].append(n.split(".")[0])
        elif isinstance(node, ast.FunctionDef):
            args = node.args
            defs = args.defaults
            pos = args.args[len(args.args) - len(defs):] if defs else []
            out["functions"].append(node.name)
            for a, d in zip(pos, defs):
                out["params"].append({"name": f"{node.name}({a.arg})", "value": lit(d), "where": f"{rel}#L{d.lineno}",
                                      "kind": "function_default"})
            for a, d in zip(args.kwonlyargs, args.kw_defaults):
                if d is not None:
                    out["params"].append({"name": f"{node.name}({a.arg})", "value": lit(d),
                                          "where": f"{rel}#L{d.lineno}", "kind": "function_default"})
        elif isinstance(node, ast.Call):
            fn = ast.unparse(node.func) if hasattr(ast, "unparse") else ""
            if fn.endswith("add_argument"):
                name = next((lit(a) for a in node.args if isinstance(a, ast.Constant)), "?")
                kw = {k.arg: lit(k.value) for k in node.keywords if k.arg}
                out["argparse"].append({"name": name, "default": kw.get("default"), "type": kw.get("type"),
                                        "where": f"{rel}#L{node.lineno}"})
            low = fn.lower()
            if "seed" in low or any(k.arg in ("random_state", "seed") for k in node.keywords if k.arg):
                val = [lit(a) for a in node.args][:1] or [lit(k.value) for k in node.keywords
                                                         if k.arg in ("random_state", "seed")][:1]
                out["seeds"].append({"call": fn, "value": val[0] if val else None, "where": f"{rel}#L{node.lineno}"})
            if any(x in low for x in ("read_csv", "loadtxt", "genfromtxt", "np.load", "open", "fetch_data",
                                      "load_dataset", "read_json")):
                arg0 = lit(node.args[0]) if node.args else None
                out["reads"].append({"call": fn, "arg": arg0, "where": f"{rel}#L{node.lineno}"})
        elif isinstance(node, ast.Assign) and node in tree.body:
            for t in node.targets:
                if isinstance(t, ast.Tuple) and isinstance(node.value, ast.Tuple) and len(t.elts) == len(node.value.elts):
                    for tt, vv in zip(t.elts, node.value.elts):
                        if isinstance(tt, ast.Name):
                            out["params"].append({"name": tt.id, "value": lit(vv), "where": f"{rel}#L{node.lineno}",
                                                  "kind": "module_constant"})
                elif isinstance(t, ast.Name):
                    v = lit(node.value)
                    if isinstance(v, (int, float, str, bool, tuple, list)) and len(str(v)) < 80:
                        out["params"].append({"name": t.id, "value": v, "where": f"{rel}#L{node.lineno}",
                                              "kind": "module_constant"})
        elif isinstance(node, ast.If):
            try:
                if "__main__" in ast.unparse(node.test):
                    out["main"] = True
            except Exception:  # noqa: BLE001
                pass
    for i, line in enumerate(src.splitlines(), 1):
        if re.search(r"float32|float16|single|dtype\s*=|astype\(", line):
            out["dtypes"].append({"line": line.strip()[:100], "where": f"{rel}#L{i}"})
        if re.search(r"\bseed\b|random_state|default_rng|RandomState", line) and not any(
                s["where"].endswith(f"#L{i}") for s in out["seeds"]):
            out["seeds"].append({"call": "line", "value": line.strip()[:100], "where": f"{rel}#L{i}"})
    out["imports"] = sorted(set(out["imports"]))
    return out


def generic_params(path, rel):
    out = {"params": [], "seeds": [], "dtypes": []}
    for i, line in enumerate(C.read_text(path).splitlines(), 1):
        m = re.match(r"\s*(?:const\s+|let\s+|double\s+|int\s+|float\s+|real\s*(?:\(\w+\))?\s*(?:::)?\s*)?"
                     r"([A-Za-z_]\w*)\s*(?:<-|=|:=)\s*([-+]?[\d.]+(?:[eE][-+]?\d+)?)\s*;?\s*(?:#.*|//.*|%.*)?$", line)
        if m:
            out["params"].append({"name": m.group(1), "value": m.group(2), "where": f"{rel}#L{i}", "kind": "assignment"})
        if re.search(r"seed", line, re.I):
            out["seeds"].append({"call": "line", "value": line.strip()[:100], "where": f"{rel}#L{i}"})
        if re.search(r"float32|single|real\*4|float\b", line):
            out["dtypes"].append({"line": line.strip()[:100], "where": f"{rel}#L{i}"})
    return out


STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {"__future__"}


def env_snapshot(imports):
    snap = {"python": sys.version.split()[0], "python_executable": sys.executable,
            "platform": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "env_vars": {k: os.environ.get(k) for k in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS",
                                                         "PYTHONHASHSEED", "CUDA_VISIBLE_DEVICES", "LANG")},
            "packages": {}, "missing_packages": [], "tools": {}}
    try:
        from importlib import metadata
    except ImportError:  # pragma: no cover
        metadata = None
    alias = {"sklearn": "scikit-learn", "cv2": "opencv-python", "PIL": "Pillow", "yaml": "PyYAML",
             "skimage": "scikit-image", "Bio": "biopython", "torch": "torch"}
    want = set(imports) | {"numpy", "scipy", "pandas", "sklearn"}
    for mod in sorted(want):
        if not mod or mod in STDLIB:
            continue
        dist = alias.get(mod, mod)
        ver = None
        if metadata:
            try:
                ver = metadata.version(dist)
            except Exception:  # noqa: BLE001
                ver = None
        if ver is None:
            try:
                import importlib.util
                spec = importlib.util.find_spec(mod)
                ver = "importable(version unknown)" if spec else None
            except Exception:  # noqa: BLE001
                ver = None
        if ver:
            snap["packages"][mod] = ver
        elif mod in imports:
            snap["missing_packages"].append(mod)
    for tool in ("Rscript", "julia", "octave", "gcc", "gfortran", "make", "nvidia-smi", "git", "pip"):
        snap["tools"][tool] = bool(C.which(tool))
    try:
        import numpy as np  # noqa: F401
        cfg = getattr(np, "show_config", None)
        snap["numpy_float_eps"] = float(np.finfo(float).eps)
    except Exception:  # noqa: BLE001
        pass
    rc, out, _ = C.run_cmd(["nvidia-smi", "-L"], timeout=10) if snap["tools"].get("nvidia-smi") else (1, "", "")
    snap["gpu"] = out.strip() if rc == 0 and out.strip() else "none detected"
    return snap


def readme_commands(units):
    cmds = []
    for anchor, text in units:
        t = text.strip().lstrip("$> ").strip("`")
        if re.match(r"(python3?|Rscript|julia|bash|sh|make|octave)\s+\S+", t):
            cmds.append((anchor, t[:160]))
    return cmds


def contract_keys(case):
    oc = case.get("output_contract")
    if isinstance(oc, dict):
        return [k for k in oc.keys() if k != "case_id"], oc
    if isinstance(oc, list):
        keys = [x if isinstance(x, str) else (x.get("name") or x.get("field") or str(x)) for x in oc]
        keys = [k for k in keys if k != "case_id"]
        return keys, {k: "" for k in keys}
    return [], {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default=C.WORK)
    ap.add_argument("--out", default=C.OUT)
    a = ap.parse_args()
    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    t0p = os.path.join(a.work, ".t0")
    if not os.path.exists(t0p):
        with open(t0p, "w") as fh:
            fh.write(str(C.T0))
    case, case_path = load_case(a.input)
    if not case_path:
        print("WARNING: no case.json under", a.input)

    # inventory
    inv = []
    for root, dirs, files in os.walk(a.input):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
        for f in sorted(files):
            full = os.path.join(root, f)
            rel = os.path.relpath(full, a.input)
            inv.append({"path": rel, "abs": full, "size": os.path.getsize(full), "sha256_16": C.sha256_file(full),
                        "kind": "task" if rel == "task.md" else ("case" if full == case_path else C.kind_of(full))})
    inv += unpack_archives(a.input, a.work, inv)

    # text units
    units_by_file = {}
    for it in inv:
        if it["kind"] in ("task",) or it["size"] > 30_000_000:
            continue
        u = extract_units(it)
        if u:
            units_by_file[it["path"]] = u
    all_units = [u for f in units_by_file for u in units_by_file[f]]
    C.write_json(os.path.join(a.work, "source_units.json"), {k: v for k, v in all_units})

    # code analysis
    code = {}
    imports = set()
    for it in inv:
        if not it["kind"].startswith("code:"):
            continue
        if it["kind"] == "code:python":
            info = py_params(it["abs"], it["path"])
            imports |= {m for m in info.get("imports", []) if m not in STDLIB}
        else:
            info = generic_params(it["abs"], it["path"])
        code[it["path"]] = info
    local_mods = {os.path.splitext(os.path.basename(p))[0] for p in code}
    imports -= local_mods
    env = env_snapshot(imports)
    C.write_json(os.path.join(a.work, "env_snapshot.json"), env)
    C.write_json(os.path.join(a.work, "code_analysis.json"), code)

    # candidate commands
    cands = []
    for p, info in code.items():
        lang = next((it["kind"] for it in inv if it["path"] == p), "")
        if lang == "code:python" and (info.get("main") or not info.get("functions")):
            cmd = "python3 " + p
            if info.get("argparse"):
                req = [x["name"] for x in info["argparse"] if x.get("default") is None and str(x["name"]).startswith("-")]
                if req:
                    cmd += "  # check args: " + ", ".join(map(str, req))
            cands.append(cmd)
        elif lang == "code:r":
            cands.append("Rscript " + p)
        elif lang == "code:shell":
            cands.append("bash " + p)
        elif lang == "code:julia":
            cands.append("julia " + p)
    rcmds = readme_commands([u for f, us in units_by_file.items() if not f.endswith(".py") for u in us])

    # cue lines from documents (not code)
    doc_units = [(an, tx) for f, us in units_by_file.items() for (an, tx) in us
                 if not any(it["path"] == f and (it["kind"].startswith("code:") or it["kind"] == "case") for it in inv)]
    def cue(pattern, need_num=True, cap=40):
        res = []
        for an, tx in doc_units:
            if re.search(pattern, tx, re.I) and (not need_num or re.search(r"\d", tx)):
                res.append((an, tx[:300]))
        return res[:cap]
    tol_lines = cue(TOL_WORDS, need_num=True, cap=25)
    metric_lines = cue(METRIC_WORDS, need_num=True, cap=40)
    param_lines = cue(PARAM_WORDS, need_num=True, cap=40)
    avail_lines = cue(AVAIL_WORDS, need_num=False, cap=30)

    # case-level fields
    keys, oc = contract_keys(case)
    instr = case.get("task_instruction") or case.get("instruction") or case.get("question") or ""
    other_fields = {k: v for k, v in case.items() if k not in ("output_contract", "task_instruction", "case_id")}

    # chunks for reading (documents first, then code), each < 7 KB
    chunks, cur, size = [], [], 0
    def rank(f):
        k = next((it["kind"] for it in inv if it["path"] == f), "")
        return (2 if k.startswith("code:") else 1 if k == "data" else 0, f)
    order = sorted(units_by_file, key=rank)
    for f in order:
        if f == os.path.relpath(case_path or "", a.input):
            continue
        cur.append(f"\n##### FILE {f}\n")
        size += 40
        for an, tx in units_by_file[f]:
            line = f"[{an.split('#')[1]}] {tx}\n"
            if size + len(line.encode("utf-8")) > 6800 and size > 200:
                chunks.append("".join(cur))
                cur, size = [f"##### FILE {f} (cont.)\n"], 40
            cur.append(line)
            size += len(line.encode("utf-8"))
    if cur:
        chunks.append("".join(cur))
    cdir = os.path.join(a.work, "chunks")
    os.makedirs(cdir, exist_ok=True)
    for fn in os.listdir(cdir):
        os.remove(os.path.join(cdir, fn))
    for i, ch in enumerate(chunks, 1):
        with open(os.path.join(cdir, f"chunk_{i:02d}.md"), "w", encoding="utf-8") as fh:
            fh.write(ch)

    # meta + digest
    meta = {"case_id": case.get("case_id"), "case_path": case_path, "contract_keys": keys, "output_contract": oc,
            "instruction": instr, "language": "zh" if C.is_zh(instr + json.dumps(oc, ensure_ascii=False)) else "en",
            "inventory": [{k: v for k, v in it.items() if k != "abs"} for it in inv],
            "candidate_commands": cands, "readme_commands": rcmds, "n_chunks": len(chunks)}
    C.write_json(os.path.join(a.work, "case_meta.json"), meta)

    L = []
    L.append(f"# Digest for case {case.get('case_id')}  (language: {meta['language']})\n")
    L.append("## Instruction (verbatim)\n" + (instr if isinstance(instr, str) else json.dumps(instr, ensure_ascii=False)))
    L.append("\n## Output contract keys (every key must be filled in result.json)")
    for k in keys:
        L.append(f"- `{k}`: {oc.get(k) if isinstance(oc.get(k), str) else json.dumps(oc.get(k), ensure_ascii=False)}")
    if other_fields:
        s = json.dumps(other_fields, ensure_ascii=False)
        L.append("\n## Other case.json fields\n" + (s[:3000] + (" ...(truncated; see case.json)" if len(s) > 3000 else "")))
    L.append("\n## Inventory (path | kind | size | sha256[:16] | text)")
    for it in inv:
        L.append(f"- {it['path']} | {it['kind']} | {it['size']} | {it['sha256_16']} | {it.get('text_extraction', '-')}"
                 + (f" | unpacked from {it['from_archive']}" if it.get("from_archive") else ""))
    L.append("\n## Environment snapshot (measured now)")
    L.append(f"python {env['python']} | {env['platform']} | cpu_count {env['cpu_count']} | gpu: {env['gpu']}")
    L.append("packages: " + ", ".join(f"{k}={v}" for k, v in env["packages"].items()))
    if env["missing_packages"]:
        L.append("MISSING packages imported by the code: " + ", ".join(env["missing_packages"]))
    L.append("tools: " + ", ".join(k for k, v in env["tools"].items() if v))
    L.append("\n## Code analysis (per file: imports, constants/defaults, argparse, seeds, dtype lines, data reads)")
    for p, info in code.items():
        L.append(f"### {p}")
        if info.get("syntax_error"):
            L.append("SYNTAX ERROR: " + info["syntax_error"])
        if info.get("imports"):
            L.append("imports: " + ", ".join(info["imports"]))
        if info.get("functions"):
            L.append("functions: " + ", ".join(info["functions"][:25]))
        for prm in info.get("params", [])[:30]:
            L.append(f"- param {prm['name']} = {prm['value']!r} ({prm['kind']}) @ {prm['where']}")
        for x in info.get("argparse", [])[:15]:
            L.append(f"- argparse {x['name']} default={x['default']!r} type={x['type']} @ {x['where']}")
        for x in info.get("seeds", [])[:8]:
            L.append(f"- seed {x['call']}: {x['value']!r} @ {x['where']}")
        for x in info.get("dtypes", [])[:8]:
            L.append(f"- dtype `{x['line']}` @ {x['where']}")
        for x in info.get("reads", [])[:8]:
            L.append(f"- reads {x['call']}({x['arg']!r}) @ {x['where']}")
    L.append("\n## Runnable candidates (detected; confirm by reading the code)")
    for c in cands:
        L.append("- " + c)
    for an, c in rcmds[:10]:
        L.append(f"- documented command @ {an}: {c}")
    for title, rows in (("Tolerance / acceptance statements", tol_lines), ("Reported values / metrics", metric_lines),
                        ("Parameter statements", param_lines), ("Availability, versions, licences, hardware",
                                                                avail_lines)):
        L.append(f"\n## {title} (cue lines; anchors are file#p<page>.<para> or file#L<line>)")
        if not rows:
            L.append("(none found)")
        for an, tx in rows:
            L.append(f"- [{an}] {tx}")
    L.append(f"\n## Reading chunks: {len(chunks)} files /app/work/chunks/chunk_NN.md (documents first, then code)")
    # split the digest into parts readable in one call each (8 KB tool-output cap)
    parts, cur, acc = [], [], 0
    for ln in "\n".join(L).split("\n"):
        ln = ln if len(ln.encode("utf-8")) < 1500 else ln[:400] + " ..."
        b = len(ln.encode("utf-8")) + 1
        if acc + b > 6600 and cur:
            parts.append(cur)
            cur, acc = [], 0
        cur.append(ln)
        acc += b
    parts.append(cur)
    for fn in os.listdir(a.work):
        if fn.startswith("digest_") and fn.endswith(".md"):
            os.remove(os.path.join(a.work, fn))
    for i, pl in enumerate(parts):
        name = "digest.md" if i == 0 else f"digest_{i + 1}.md"
        tail = (f"\n\n(digest continues in /app/work/digest_{i + 2}.md - read it next)" if i + 1 < len(parts) else "")
        with open(os.path.join(a.work, name), "w", encoding="utf-8") as fh:
            fh.write("\n".join(pl) + tail)

    # draft result.json (honest partial) so a cut-off run still leaves a contract-complete answer
    draft = {"case_id": case.get("case_id")}
    for k in keys:
        if k == "case_id":
            continue
        draft[k] = ("[draft - not yet verified] see inventory/environment below" if meta["language"] == "en"
                    else "[草稿-尚未完成核验] 见下方材料清单与环境快照")
    draft.update({"status": "partial", "status_reason": "prepare step only; runs and comparisons not done yet",
                  "materials_inventory": meta["inventory"], "environment_snapshot": env,
                  "candidate_commands": cands})
    rp = os.path.join(a.out, "result.json")
    if not os.path.exists(rp) or (C.read_json(rp, {}) or {}).get("status") in (None, "partial"):
        C.write_json(rp, draft)
    print(f"OK prepare: {len(inv)} files, {len(all_units)} text units, {len(code)} code files, {len(chunks)} chunks, "
          f"{len(keys)} contract keys {C.elapsed()}")
    print("NEXT: cat /app/work/digest.md")


if __name__ == "__main__":
    main()
