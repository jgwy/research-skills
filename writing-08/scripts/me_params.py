"""Parameter extraction and cross-source alignment for the methods-experiments skill (imported by me_init.py).

extract_params(fname, text, kind) -> list of {name, norm, value, raw, scope, tokens, loc, file, line, src_kind}
  kind: 'yaml' (yaml/yml/ini/cfg/toml/conf/env), 'json', 'log' (key=value lines), 'code' (py/sh/r/ipynb), 'notes'
        (Markdown/plain notes: 'key: value' bullets), 'text' (paper paragraphs: named parameter followed by a value)
align(params) -> (conflicts, agreements): same normalised name, compatible scope, different / equal values.
Stdlib only.
"""
import json
import re

SYN = {
    "lr": "learning_rate", "learningrate": "learning_rate", "learning_rate": "learning_rate", "init_lr": "learning_rate",
    "bs": "batch_size", "batch": "batch_size", "batchsize": "batch_size", "batch_size": "batch_size",
    "per_device_train_batch_size": "batch_size", "train_batch_size": "batch_size",
    "epochs": "epochs", "epoch": "epochs", "num_epochs": "epochs", "n_epochs": "epochs", "max_epochs": "epochs",
    "num_train_epochs": "epochs", "max_len": "max_seq_length", "max_length": "max_seq_length",
    "max_seq_len": "max_seq_length", "max_seq_length": "max_seq_length", "maxlen": "max_seq_length",
    "seq_len": "max_seq_length", "wd": "weight_decay", "weight_decay": "weight_decay", "seed": "seed",
    "random_seed": "seed", "random_state": "seed", "seed_idx": "seed_index", "dropout": "dropout",
    "drop_rate": "dropout", "dropout_rate": "dropout", "lora_dropout": "dropout", "warmup": "warmup",
    "warmup_steps": "warmup_steps", "warmup_ratio": "warmup_ratio", "r": "rank", "lora_r": "rank", "rank": "rank",
    "reduction_factor": "reduction_factor", "optimizer": "optimizer", "optim": "optimizer",
    "n_estimators": "n_estimators", "max_depth": "max_depth", "momentum": "momentum", "gamma": "gamma",
    "temperature": "temperature", "temp": "temperature", "threshold": "threshold", "patience": "patience",
}
# phrases used in prose (paper text, notes) -> normalised name
PHRASES = [
    (r"learning[ -]rates?|学习率", "learning_rate"), (r"batch[ -]sizes?|批大小|批量大小", "batch_size"),
    (r"(?:number of |training )?epochs?|训练轮数", "epochs"), (r"weight[ -]decay|权重衰减", "weight_decay"),
    (r"dropout(?: rate)?", "dropout"), (r"warm-?up(?: steps| ratio)?|预热", "warmup"),
    (r"max(?:imum)?(?: input| sequence)? length|最大(?:序列)?长度", "max_seq_length"),
    (r"random seeds?|随机种子", "seed"), (r"momentum|动量", "momentum"), (r"(?:confidence )?thresholds?|阈值", "threshold"),
]
NUM = r"[-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
VAL_RE = re.compile(r"^\s*(" + NUM + r")\s*(%|[A-Za-z°µμ/]{0,8})?\s*$")
COMMON_TOK = {"common", "default", "defaults", "all", "shared", "global", "base", "general"}


def norm_name(k):
    k0 = re.sub(r"[^a-z0-9]+", "_", str(k).lower()).strip("_")
    if k0 in SYN:
        return SYN[k0]
    k1 = k0.replace("_", "")
    for s, n in SYN.items():
        if k1 == s.replace("_", ""):
            return n
    return k0


def tok(s):
    return re.sub(r"[^a-z0-9一-鿿]+", "", str(s).lower())


def to_num(raw):
    if raw is None:
        return None
    m = VAL_RE.match(str(raw).replace("−", "-"))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def strip_comment(v):
    if v.lstrip().startswith("#"):
        return ""
    v = re.split(r"\s+#", v, 1)[0]
    return v.strip().strip(",").strip()


def _inline_dict(s):
    """Parse a flow mapping '{a: 1, b: [x, y]}' into a list of (key, raw value)."""
    s = s.strip()[1:-1]
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch in "[{(":
            depth += 1
        elif ch in "]})":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    pairs = []
    for part in out:
        if ":" in part:
            k, v = part.split(":", 1)
            pairs.append((k.strip().strip("'\""), v.strip().strip("'\"")))
    return pairs


def _rec(out, fname, line, path, key, raw, src_kind, scope=None):
    raw = str(raw).strip().strip("'\"")
    if raw == "" or len(raw) > 120:
        return
    name = norm_name(key)
    tokens = {tok(p) for p in path if tok(p)}
    out.append({"name": str(key), "norm": name, "raw": raw, "value": to_num(raw),
                "scope": ".".join(list(path)) if path else (scope or ""), "tokens": sorted(tokens | set(scope_tokens(scope))),
                "file": fname, "line": line, "loc": f"{fname}:L{line}", "src_kind": src_kind})


def scope_tokens(scope):
    if not scope:
        return []
    if isinstance(scope, dict):
        toks = []
        for k, v in scope.items():
            if to_num(v) is None:
                toks.append(tok(v))
            toks.append(tok(k) + tok(v))
        return [t for t in toks if t]
    return []


def extract_yaml(fname, text):
    out, stack = [], []  # stack of (indent, key)
    section = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.rstrip()
        if not s.strip() or s.strip().startswith(("#", ";", "//")):
            continue
        m = re.match(r"^\s*\[([^\]]+)\]\s*$", s)  # ini / toml section
        if m:
            section = [x.strip() for x in m.group(1).split(".")]
            stack = []
            continue
        ind = len(s) - len(s.lstrip())
        body = s.strip()
        if body.startswith("- "):
            body = body[2:].strip()
            ind += 2
        m = re.match(r"^([A-Za-z_][\w.\-]*)\s*[:=]\s*(.*)$", body)
        if not m:
            continue
        key, val = m.group(1), strip_comment(m.group(2))
        while stack and stack[-1][0] >= ind:
            stack.pop()
        path = section + [k for _, k in stack]
        if val == "" or val in ("|", ">"):
            stack.append((ind, key))
            continue
        if val.startswith("{") and val.endswith("}"):
            for k2, v2 in _inline_dict(val):
                if v2.startswith("["):
                    v2 = v2.strip("[]").replace(" ", "")
                _rec(out, fname, i, path + [key], k2, v2, "config")
            continue
        if val.startswith("["):
            val = val.strip("[]").replace(" ", "")
        _rec(out, fname, i, path, key, val, "config")
    return out


def extract_json(fname, text):
    out = []
    try:
        obj = json.loads(text)
    except ValueError:
        return extract_yaml(fname, text)
    lines = text.splitlines()

    def line_of(key, start=0):
        for j in range(start, len(lines)):
            if f'"{key}"' in lines[j]:
                return j + 1
        return 1

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, (dict, list)) and not (isinstance(v, list) and all(isinstance(x, (int, float, str)) for x in v)):
                    walk(v, path + [k])
                else:
                    raw = ",".join(map(str, v)) if isinstance(v, list) else v
                    if isinstance(raw, bool) or raw is None:
                        raw = str(raw)
                    _rec(out, fname, line_of(k), path, k, raw, "config")
        elif isinstance(o, list):
            for idx, v in enumerate(o[:50]):
                walk(v, path + [str(idx)])
    walk(obj, [])
    return out


KV_RE = re.compile(r"(?<![\w-])(--?)?([A-Za-z_][\w.\-]*)\s*[=:]\s*([^\s,;|)]+)")


def extract_log(fname, text):
    """Lines with >= 2 key=value tokens (logs, run summaries); the non-numeric keys become the scope."""
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith(("#",)) and "=" not in line:
            continue
        pairs = [(m.group(2), m.group(3).strip("'\"")) for m in KV_RE.finditer(line) if "://" not in m.group(0)]
        pairs = [(k, v) for k, v in pairs if not re.match(r"^\d", k)]
        if len(pairs) < 2:
            continue
        scope = {k: v for k, v in pairs if to_num(v) is None or norm_name(k) in ("subtask", "task", "fold", "split", "seed_index", "stage", "phase")}
        for k, v in pairs:
            if k in scope and to_num(v) is None:
                continue
            sc = {k2: v2 for k2, v2 in scope.items() if k2 != k}
            _rec(out, fname, i, [], k, v, "log", scope=sc)
            out[-1]["scope"] = " ".join(f"{a}={b}" for a, b in sc.items()) if out and out[-1]["line"] == i else ""
    return out


def extract_code(fname, text):
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        m = re.search(r"add_argument\(\s*['\"]--?([\w\-]+)['\"].*?default\s*=\s*([^,\)]+)", s)
        if m:
            _rec(out, fname, i, ["argparse"], m.group(1), m.group(2), "code")
            continue
        m = re.match(r"^([A-Z][A-Z0-9_]{1,40})\s*=\s*([^#]+)$", s)
        if m and to_num(m.group(2).strip()) is not None:
            _rec(out, fname, i, [], m.group(1), m.group(2).strip(), "code")
            continue
        for m in re.finditer(r"(?<![\w.])([a-z_][a-z0-9_]{1,40})\s*=\s*(" + NUM + r")(?![\w.])", s):
            if s.startswith(("#", "//")):
                break
            _rec(out, fname, i, [], m.group(1), m.group(2), "code")
        for m in re.finditer(r"--([a-z][\w\-]{1,40})(?:=|\s+)(" + NUM + r"|[A-Za-z][\w\-./]{0,40})", s):
            _rec(out, fname, i, ["cli"], m.group(1), m.group(2), "code")
    return out


def extract_notes(fname, text):
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        m = re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)?([A-Za-z一-鿿][\w \-/一-鿿]{0,40}?)\s*[:=：]\s*(" + NUM + r")\s*(%|[A-Za-zµμ°/]{0,8})?\s*(?:$|[,;(（])", s)
        if m:
            _rec(out, fname, i, [], m.group(1), m.group(2) + ((" " + m.group(3)) if m.group(3) else ""), "notes")
        out.extend(extract_text(fname, s, i))
    return out


def extract_text(loc_or_file, text, line=None, pid=None):
    """Named parameters in prose: 'learning rate of 2e-5', 'batch size 24', '学习率为 0.001'."""
    out = []
    for pat, name in PHRASES:
        for m in re.finditer(r"(?i)(" + pat + r")\s*(?:\([^)]{0,20}\)\s*)?(?:of|=|was|were|is|:|为|设为|设置为|取)?\s*(?:set to\s*)?(" + NUM + r")", text):
            raw = m.group(2)
            if to_num(raw) is None:
                continue
            loc = pid or (f"{loc_or_file}:L{line}" if line else loc_or_file)
            out.append({"name": m.group(1), "norm": name, "raw": raw, "value": to_num(raw), "scope": "",
                        "tokens": [], "file": loc_or_file, "line": line, "loc": loc, "src_kind": "text",
                        "context": text[max(0, m.start() - 60):m.end() + 40]})
    return out


def kind_for(fname, text):
    f = fname.lower()
    if re.search(r"\.(ya?ml|ini|cfg|toml|conf|env|properties)$", f):
        return "yaml"
    if f.endswith(".json"):
        return "json"
    if re.search(r"\.(py|sh|bash|r|m|jl|ipynb|cpp|c|java|js|ts)$", f):
        return "code"
    if f.endswith(".log") or re.search(r"log", f):
        return "log"
    lines = [ln for ln in text.splitlines() if ln.strip()]
    kv_lines = sum(1 for ln in lines if len(KV_RE.findall(ln)) >= 2)
    if lines and kv_lines >= max(2, 0.3 * len(lines)):
        return "log"
    return "notes"


def extract_params(fname, text, kind=None):
    kind = kind or kind_for(fname, text)
    fn = {"yaml": extract_yaml, "json": extract_json, "log": extract_log, "code": extract_code,
          "notes": extract_notes}.get(kind, extract_notes)
    try:
        res = fn(fname, text)
    except Exception:  # noqa: BLE001
        res = []
    if kind in ("log", "code", "yaml"):
        res += [p for i, ln in enumerate(text.splitlines(), 1) if ln.strip().startswith(("#", "//", ";"))
                for p in extract_text(fname, ln, i)]
    return res


def _same(a, b):
    if a["value"] is not None and b["value"] is not None:
        x, y = a["value"], b["value"]
        return abs(x - y) <= max(1e-12, 1e-9 * max(abs(x), abs(y)))
    return tok(a["raw"]) == tok(b["raw"])


def _compatible(a, b, vocab):
    ta, tb = set(a["tokens"]), set(b["tokens"])
    if a["src_kind"] == "text" or b["src_kind"] == "text":
        return False  # prose mentions carry no scope: handled separately (unmatched values)
    if ta & COMMON_TOK or tb & COMMON_TOK:
        return True
    for x, y, fy in ((ta, tb, b["file"]), (tb, ta, a["file"])):
        for t in x:
            if t in vocab.get(fy, set()) and t not in y:
                return False
    return True


def align(params):
    """Return (conflicts, agreements, unmatched_text) across files for the same normalised parameter name."""
    vocab = {}
    for p in params:
        vocab.setdefault(p["file"], set()).update(p["tokens"])
    by = {}
    for p in params:
        if p["norm"] in ("", "seed_index"):
            continue
        by.setdefault(p["norm"], []).append(p)
    conflicts, agreements, seen = [], [], set()
    for name, ps in by.items():
        for i, a in enumerate(ps):
            for b in ps[i + 1:]:
                if a["file"] == b["file"] or not _compatible(a, b, vocab):
                    continue
                key = (name, a["loc"], b["loc"])
                if key in seen:
                    continue
                seen.add(key)
                if _same(a, b):
                    agreements.append({"param": name, "a": a["loc"], "b": b["loc"], "value": a["raw"]})
                else:
                    conflicts.append({"param": name, "a_loc": a["loc"], "a_value": a["raw"], "a_scope": a["scope"],
                                      "b_loc": b["loc"], "b_value": b["raw"], "b_scope": b["scope"]})
    # prose values that equal no structured value of the same name
    unmatched = []
    for name, ps in by.items():
        struct = [p for p in ps if p["src_kind"] != "text"]
        for p in ps:
            if p["src_kind"] == "text" and struct and not any(_same(p, q) for q in struct):
                unmatched.append({"param": name, "loc": p["loc"], "value": p["raw"],
                                  "structured_values": sorted({q["raw"] for q in struct})[:8],
                                  "context": p.get("context", "")[:160]})
    # collapse duplicate conflicts (one log line repeated per seed)
    uniq, keys = [], set()
    for c in conflicts:
        k = (c["param"], c["a_value"], c["b_value"], c["a_loc"].split(":")[0], c["b_loc"].split(":")[0], c["b_scope"] if c["a_loc"] < c["b_loc"] else c["a_scope"])
        if k in keys:
            for u in uniq:
                if (u["param"], u["a_value"], u["b_value"]) == k[:3]:
                    u.setdefault("also", []).append(c["b_loc"] if c["b_loc"] != u["b_loc"] else c["a_loc"])
                    break
            continue
        keys.add(k)
        uniq.append(c)
    return uniq, agreements, unmatched
