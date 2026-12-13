#!/usr/bin/env python3
"""runlog.py: run records for result.json (stdlib only).

Three top-level lists, all built by the kit from files and events of this run, never written by hand:
  sources         every file under /input: sha256, role, the query and date the file states, record count, use
  uncertainties   the list the kit and the agent collected (cut to a byte budget, full list in run_records.json)
  change_records  what changed and why: edits of agent-written files between two kit runs, kit merges, conflict
                  resolutions, repairs, relabels, cap and size cuts. An empty list means no such event happened.

The full lists go to /app/output/run_records.json; result.json gets the same rows cut to a byte budget.
"""
import hashlib
import json
import os
import re

KEYS = ("sources", "uncertainties", "change_records")
ID_KEYS = ("work", "sid", "ref_id", "run_id", "doc", "pid", "id", "ref", "view", "concept", "name", "claim")
# order in which change rows are kept when the budget is short
KIND_ORDER = ("agent_edit", "relabel", "check_fix", "rerank", "search_rounds", "coverage", "criteria_version", "decision_vs_kit", "arbitration", "override", "repair",
              "conflict_resolution", "exclusion", "merge", "split", "moved", "state_update", "size_cut", "first_version")


# ------------------------------------------------------------------------------------------------ small helpers
def _load(path, default=None):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def sha256(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
    except OSError:
        return ""
    return h.hexdigest()


def clip(x, n=90):
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 3] + "..."


def jsize(x):
    return len(json.dumps(x, ensure_ascii=False, indent=1).encode("utf-8"))


def row(kind, obj, before=None, after=None, reason=None, by="kit", step=None, n=None):
    r = {"kind": kind, "object": clip(obj, 110), "before": before, "after": after, "reason": reason, "by": by,
         "step": step, "n": n}
    return {k: (clip(v, 130) if isinstance(v, (str, list, dict)) else v) for k, v in r.items() if v not in (None, "")}


# ------------------------------------------------------------------------------------------------ events
def _dir(work):
    return os.path.join(work, ".runlog")


def _bump(work, tool):
    st = _load(os.path.join(_dir(work), "counter.json"), {}) or {}
    st[tool] = int(st.get(tool) or 0) + 1
    _save(os.path.join(_dir(work), "counter.json"), st)
    return "%s #%d" % (tool, st[tool])


def add_event(work, r):
    """append one row to the run's event file"""
    os.makedirs(_dir(work), exist_ok=True)
    with open(os.path.join(_dir(work), "events.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")


def events(work):
    out = []
    try:
        with open(os.path.join(_dir(work), "events.jsonl"), encoding="utf-8") as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except Exception:
                    continue
    except OSError:
        pass
    return out


def _flatten(x, path, out, depth=0):
    """nested JSON -> {(entry, field): value}; list elements are addressed by their own id when they carry one"""
    if isinstance(x, dict) and depth < 6:
        for k, v in x.items():
            _flatten(v, path + (str(k),), out, depth + 1)
        if not x:
            out[path] = {}
    elif isinstance(x, list) and x and all(isinstance(v, dict) for v in x) and depth < 6:
        seen = {}
        for i, v in enumerate(x):
            idk = next((k for k in ID_KEYS if isinstance(v.get(k), (str, int)) and str(v.get(k)).strip()), None)
            name = str(v[idk]).strip()[:40] if idk else "#%d" % (i + 1)
            seen[name] = seen.get(name, 0) + 1
            if seen[name] > 1:
                name += "(%d)" % seen[name]
            _flatten(v, path + ("[" + name + "]",), out, depth + 1)
    elif x != []:      # an empty list is the absence of entries, not an entry
        out[path] = x
    return out


def _entry(path):
    """the list element a leaf belongs to (innermost id), else its top-level field"""
    ids = [i for i, p in enumerate(path) if p.startswith("[")]
    return path[:ids[-1] + 1] if ids else path[:1]


def _pname(path):
    return ".".join(path).replace(".[", "[")


def diff_rows(name, old, new, step, by="agent"):
    a, b = _flatten(old, (), {}), _flatten(new, (), {})
    ea, eb = {_entry(p) for p in a}, {_entry(p) for p in b}
    rows = []
    restructured = len(eb - ea) >= 8 and len(ea - eb) >= 8
    if restructured:      # most entries moved to other paths: one row instead of two long lists
        rows.append(row("agent_edit", "%s: file restructured" % name, before="%d entries under %s" % (len(ea), ", ".join(
            sorted({p[0] for p in ea}))), after="%d entries under %s" % (len(eb), ", ".join(sorted({p[0] for p in eb}))), by=by, step=step))
    for kind, es in (("added", eb - ea), ("removed", ea - eb)):
        if es and not restructured:
            names = sorted(_pname(e) for e in es)
            rows.append(row("agent_edit", "%s: %d entr%s %s" % (name, len(names), "y" if len(names) == 1 else "ies", kind),
                            after=", ".join(names[:6]) + (" (+%d)" % (len(names) - 6) if len(names) > 6 else ""),
                            by=by, step=step, n=len(names)))
    long_, short, filled = {}, {}, []
    for p in sorted(set(a) | set(b)):
        if _entry(p) not in ea or _entry(p) not in eb or a.get(p) == b.get(p):
            continue
        va, vb = a.get(p), b.get(p)
        sa, sb = ("" if v is None else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for v in (va, vb))
        if not sa:
            filled.append(_pname(p))
        elif len(sa) <= 70 and len(sb) <= 70:
            short.setdefault(p[-1], []).append((_pname(p), sa, sb or "(removed)"))
        else:
            long_.setdefault(p[-1], []).append(_pname(_entry(p)))
    for f, cs in sorted(short.items()):
        if len(cs) > 3:      # the same field edited in many entries: one row with the first as the example
            rows.append(row("agent_edit", "%s: field '%s' changed in %d entries" % (name, f, len(cs)), before=cs[0][1],
                            after="%s (example: %s)" % (cs[0][2], cs[0][0]), by=by, step=step, n=len(cs)))
        else:
            rows += [row("agent_edit", "%s: %s" % (name, n_), before=a_, after=b_, by=by, step=step) for n_, a_, b_ in cs]
    for f, es in sorted(long_.items()):
        es = sorted(set(es))
        rows.append(row("agent_edit", "%s: text of '%s' rewritten" % (name, f),
                        after=", ".join(es[:6]) + (" (+%d)" % (len(es) - 6) if len(es) > 6 else ""), by=by, step=step, n=len(es)))
    if filled:
        rows.append(row("agent_edit", "%s: %d new or empty field%s filled in" % (name, len(filled), "" if len(filled) == 1 else "s"),
                        after=", ".join(filled[:5]) + (" (+%d)" % (len(filled) - 5) if len(filled) > 5 else ""), by=by, step=step, n=len(filled)))
    if len(rows) > 14:
        rows = rows[:13] + [row("agent_edit", "%s: %d further field edits" % (name, len(rows) - 13), by=by, step=step)]
    return rows


def observe(work, tool, paths, drafted_by_kit=False):
    """Compare each agent-editable file with the copy kept at the previous kit run and log the difference.
    drafted_by_kit: the file was just written by the kit as a draft (kept as the copy to compare with)."""
    try:
        return _observe(work, tool, paths, drafted_by_kit)
    except Exception as e:      # the run log never blocks the result
        return "%s (run log error: %s)" % (tool, str(e)[:60])


def _observe(work, tool, paths, drafted_by_kit):
    step = _bump(work, tool)
    for p in paths:
        if not os.path.exists(p):
            continue
        rel = os.path.relpath(p, work).replace(os.sep, "/")
        keep = os.path.join(_dir(work), "copies", re.sub(r"[^A-Za-z0-9._-]", "_", rel))
        new = _load(p, None)
        if new is None:
            add_event(work, row("check_fix", rel, after="not readable as JSON at this run; not used", by="kit check", step=step))
            continue
        old = _load(keep, None)
        if old is None:
            n = len({_entry(q) for q in _flatten(new, (), {})})
            add_event(work, row("first_version", rel, after="%d entries, sha256 %s" % (n, sha256(p)[:12]),
                                by="kit draft" if drafted_by_kit else "agent", step=step))
        elif old != new:
            for r in diff_rows(rel, old, new, step, by="kit draft" if drafted_by_kit else "agent"):
                add_event(work, r)
        else:
            continue
        _save(keep, new)
    return step


# ------------------------------------------------------------------------------------------------ sources
def register(inp, infos):
    """one row per file under the input directory; infos = {relative path: {role, query, retrieved, records, ...}}"""
    out, tail = [], []
    for dp, dn, fn in os.walk(inp):
        dn.sort()
        for f in sorted(fn):
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, inp).replace(os.sep, "/")
            r = {"source": rel, "sha256": sha256(p)}
            try:
                r["bytes"] = os.path.getsize(p)
            except OSError:
                pass
            if rel in ("case.json", "task.md"):
                r["role"] = "case definition" if rel == "case.json" else "task statement"
                tail.append(r)
                continue
            info = infos.get(rel)
            if info is None:
                r["role"] = "other file"
                r["state"] = "listed, not parsed by the kit"
            else:
                r.update({k: v for k, v in info.items() if v not in (None, "", [], {})})
            out.append(r)
    return out + tail


# ------------------------------------------------------------------------------------------------ byte budgets
def _fit(rows, budget, size=jsize, see="run_records.json", prefer=None, ladder=((130, 16), (95, 16), (72, 16))):
    """rows cut to the budget: shorter strings first, then fewer rows with an explicit remainder row"""
    for nstr, nsha in ladder:
        cut = []
        for r in rows:
            if isinstance(r, dict):
                cut.append({("sha256_%d" % nsha if k == "sha256" else k): (
                                v[:nsha] if k == "sha256" else clip(v, nstr) if isinstance(v, (str, list, dict)) and
                                k not in ("source", "kind") else v) for k, v in r.items()
                            if not (k == "bytes" and nstr < 130)})
            else:
                cut.append(clip(r, max(nstr * 3, 150)) if isinstance(r, str) else r)
        if size(cut) <= budget:
            return cut
    n = len(cut)
    order = sorted(range(n), key=lambda i: (prefer(rows[i]) if prefer else 0, i))
    while n > 1:
        n -= 1
        keep = set(order[:n])
        left = len(cut) - n
        out = [c for i, c in enumerate(cut) if i in keep]
        more = "%d further rows of %d: see %s" % (left, len(cut), see)
        out.append({"more": more} if isinstance(cut[0], dict) else more)
        if size(out) <= budget:
            return out
    return cut[:1]


PER_KIND = {"agent_edit": 6, "decision_vs_kit": 4, "merge": 2, "conflict_resolution": 3, "first_version": 8, "size_cut": 3}


def _group_tail(rows, per_kind=4):
    """many rows of one kind: keep the first few and count the rest in one row"""
    out, cnt = [], {}
    first = [r for r in rows if r["kind"] == "first_version"]
    if len(first) > 1:      # one row for all files first used in this run (run_records.json has one row each)
        rows = [r for r in rows if r["kind"] != "first_version"] + [dict(
            row("first_version", "work files first used by the kit", after=", ".join(r["object"] for r in first), n=len(first),
                by=" / ".join(sorted({r["by"] for r in first}))), id=first[0].get("id"))]
    for r in rows:
        cnt.setdefault(r["kind"], []).append(r)
    for k, rs in cnt.items():
        lim = PER_KIND.get(k, per_kind)
        lim = lim if len(rs) > lim + 1 else len(rs)
        out += rs[:lim]
        if len(rs) > lim:
            out.append({"kind": k, "more": "%d further rows of %d: see run_records.json" % (len(rs) - lim, len(rs))})
    return out


def build(work, out_dir, sources, uncertainties, kit_rows, budgets=(5000, 5000, 5000), case_id=None, size=jsize):
    """-> {"sources", "uncertainties", "change_records"} cut to the budgets; full lists -> run_records.json.
    sources and kit_rows may be lists or functions returning them; an error leaves the list empty and is reported."""
    unc = list(uncertainties or [])
    for name, f in (("sources", sources), ("change_records", kit_rows)):
        if callable(f):
            try:
                v = f()
            except Exception as e:
                v = []
                unc.append("%s not built by the kit: %s" % (name, str(e)[:100]))
            if name == "sources":
                sources = v
            else:
                kit_rows = v
    try:
        return _build(work, out_dir, sources, unc, kit_rows, budgets, case_id, size)
    except Exception as e:      # never block the result
        return {"sources": sources[:20], "uncertainties": unc + ["run records not written: %s" % str(e)[:100]], "change_records": []}


def _build(work, out_dir, sources, uncertainties, kit_rows, budgets, case_id, size):
    rank = {k: i for i, k in enumerate(KIND_ORDER)}
    seen, full = set(), []
    for r in events(work) + list(kit_rows or []):
        key = json.dumps(r, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            full.append(r)
    full.sort(key=lambda r: rank.get(r.get("kind"), 99))
    full = [dict({"id": "C%02d" % (i + 1)}, **r) for i, r in enumerate(full)]
    unc, useen = [], set()
    for u in uncertainties or []:
        key = json.dumps(u, sort_keys=True, ensure_ascii=False)
        if key not in useen:
            useen.add(key)
            unc.append(u)
    _save(os.path.join(out_dir, "run_records.json"), {
        "case_id": case_id, "note": "full run records of this run: every input file, every uncertainty, every change event "
                                    "(result.json shows the same rows cut to a byte budget)",
        "sources": sources, "uncertainties": unc, "change_records": full})
    short = [{k: v for k, v in r.items()} for r in _group_tail(full)]
    return {"sources": _fit(sources, budgets[0], size, prefer=lambda r: (0 if r.get("in_results") or r.get("used_for") else 1 if r.get("records") else 2)
                            if isinstance(r, dict) else 0),
            "uncertainties": _fit(unc, budgets[1], size),
            "change_records": _fit(short, budgets[2], size, prefer=lambda r: rank.get(r.get("kind"), 99))}


# ------------------------------------------------------------------------------------------------ contract keys
_ALIAS = (("sources", r"(data_|input_)?sources?(_(list|files|used|records?|table))?|来源(清单|列表|记录)?"),
          ("change_records", r"(change|revision|modification)s?(_(records?|logs?|history|list|notes?|trail))|changes_made|"
                             r"(变更|修改|更改)(记录|日志|说明)"))


def contract_alias(key):
    """run-record block a contract key asks for by name, or ''"""
    k = str(key).strip().lower().replace("-", "_").replace(" ", "_")
    for name, rx in _ALIAS:
        if re.fullmatch(rx, k):
            return name
    return ""
