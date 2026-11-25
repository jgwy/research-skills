"""Shared helpers for fmtkit (stdlib only)."""
import json, os, re, shutil, subprocess, time

KIT_VERSION = "1.6.3"


def env_path(name, default):
    return os.environ.get(name, default)


def out_dir():
    p = env_path("FMT_OUT", "/app/output")
    os.makedirs(p, exist_ok=True)
    return p


def work_dir():
    p = env_path("FMT_WORK", "/app/work")
    os.makedirs(p, exist_ok=True)
    return p


def find_case():
    """Return (case_json_path, case_dict)."""
    cands = []
    if os.environ.get("FMT_INPUT"):
        cands.append(os.environ["FMT_INPUT"])
    cands += ["/input/case.json"]
    for c in cands:
        if os.path.isfile(c):
            return c, load_json(c)
        if os.path.isdir(c) and os.path.isfile(os.path.join(c, "case.json")):
            p = os.path.join(c, "case.json")
            return p, load_json(p)
    for root in ("/input", os.getcwd()):
        for dp, dn, fn in os.walk(root):
            if "case.json" in fn:
                p = os.path.join(dp, "case.json")
                return p, load_json(p)
    raise SystemExit("case.json not found (set FMT_INPUT)")


def load_json(p, default=None):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        if default is not None:
            return default
        raise


def save_json(p, obj):
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def read_text(p, limit=None):
    with open(p, "rb") as f:
        b = f.read() if limit is None else f.read(limit)
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            return b.decode(enc)
        except Exception:
            continue
    return b.decode("utf-8", "replace")


def write_text(p, s):
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def run(cmd, cwd=None, timeout=25, env=None):
    """Run a command; return (rc, stdout+stderr, seconds). rc=124 on timeout, 127 if missing."""
    t0 = time.time()
    e = dict(os.environ)
    if env:
        e.update(env)
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout, env=e)
        return p.returncode, p.stdout.decode("utf-8", "replace"), time.time() - t0
    except subprocess.TimeoutExpired as ex:
        out = (ex.stdout or b"").decode("utf-8", "replace") if isinstance(ex.stdout, bytes) else ""
        return 124, out + "\n[timeout]", time.time() - t0
    except FileNotFoundError:
        return 127, "missing: %s" % cmd[0], time.time() - t0


def which(name):
    return shutil.which(name)


def rel(p, base):
    try:
        return os.path.relpath(p, base)
    except Exception:
        return p


def clip(s, n):
    s = s or ""
    return s if len(s) <= n else s[: n - 3] + "..."


NUM_RE = re.compile(r"(?<![A-Za-z0-9_.])[-+]?\d+(?:[.,]\d+)*(?:\.\d+)?(?![A-Za-z0-9_])")


def numbers_in(text):
    """Numeric tokens (as strings) in plain text, thousands separators kept."""
    return [m.group(0).lstrip("+") for m in NUM_RE.finditer(text or "")]


def state_path():
    return os.path.join(work_dir(), "fmtkit_state.json")


def load_state():
    return load_json(state_path(), {})


def save_state(st):
    save_json(state_path(), st)
