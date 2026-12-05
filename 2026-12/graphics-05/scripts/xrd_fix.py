#!/usr/bin/env python3
"""One-command audit and repair of an XRD figure case.

    python3 xrd_fix.py run            # first call: inspect inputs, draft spec + findings, render, report, result.json
    python3 xrd_fix.py run            # later calls: re-render from the edited spec.json / findings.json
    python3 xrd_fix.py check          # re-verify outputs and the contract only

Paths: case from /input/case.json (or --case), outputs to output_root (default /app/output), working files to
/app/work/xrd (or --work). Everything is text: the model never needs to look at an image.
"""
import argparse
import ast
import csv
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

FIG_EXT = {".png", ".pdf", ".svg", ".tif", ".tiff", ".jpg", ".jpeg", ".eps"}
WAVELENGTHS = {"Cu Ka1": 1.5406, "Cu Ka(avg)": 1.5418, "Co Ka1": 1.7890, "Mo Ka1": 0.7093, "Fe Ka1": 1.9360,
               "Cr Ka1": 2.2897, "Ag Ka1": 0.5594}
CJK = re.compile(r"[一-鿿]")
HKL = re.compile(r"^\(?\s*-?\d\s*-?\d\s*-?\d\s*\)?$|^\(\s*\d{3,4}\s*\)$")


# ----------------------------------------------------------------------------------------------- small helpers
def jdump(obj, path):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=_np), encoding="utf-8")


def _np(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def r3(v):
    return None if v is None else round(float(v), 3)


def two_theta_from_d(d, lam):
    s = lam / (2 * d)
    return None if not (0 < s < 1) else 2 * math.degrees(math.asin(s))


def tokens(s):
    return set(re.findall(r"[a-z]+|\d+", str(s).lower())) - {"c", "deg", "counts", "count", "intensity", "a", "u",
                                                            "csv", "xy", "txt", "dat", "the", "of", "sample", "xrd"}


# ----------------------------------------------------------------------------------------------- reading data
def _num(tok, comma_decimal):
    tok = tok.strip().strip('"')
    if comma_decimal:
        tok = tok.replace(",", ".")
    return float(tok)


def sniff_table(text):
    """Return (delimiter, comma_decimal, header, rows) for a delimited numeric text file."""
    lines = [l for l in text.splitlines() if l.strip()]
    numeric_like = [l for l in lines if re.match(r"^\s*[-+]?\d", l)]
    sample = numeric_like[:50] or lines[:50]
    delim = None
    for cand in [";", "\t", ","]:
        if sample and all(cand in l for l in sample):
            if cand == ",":
                # comma both as delimiter and decimal is ambiguous; prefer delimiter when field counts are stable
                counts = {l.count(",") for l in sample}
                if len(counts) != 1:
                    continue
            delim = cand
            break
    comma_decimal = False
    if delim in (";", "\t", None):
        comma_decimal = any(re.search(r"\d,\d", l) for l in sample) and not any(re.search(r"\d\.\d", l) for l in sample)
    header, rows, comments = None, [], []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if rows:
                rows.append(None)  # discontinuity marker
            continue
        parts = [p for p in (line.split(delim) if delim else line.split())]
        try:
            vals = [_num(p, comma_decimal) for p in parts if p.strip() != ""]
            if not vals:
                raise ValueError
            rows.append(vals)
        except ValueError:
            if not rows:
                if line.startswith(("#", ";", "!", "%", "//")) or len(parts) < 2:
                    comments.append(line)
                else:
                    header = [p.strip().strip('"') for p in parts]
                    comments.append(line)
            continue
    return delim, comma_decimal, header, rows, comments


def read_xrdml(path):
    t = Path(path).read_text(encoding="utf-8", errors="replace")
    m = re.search(r'<positions axis="2Theta"[^>]*>\s*<startPosition>([^<]+)</startPosition>\s*<endPosition>([^<]+)', t)
    yi = re.search(r"<(?:intensities|counts)[^>]*>([^<]+)<", t)
    if not (m and yi):
        return []
    y = np.array([float(v) for v in yi.group(1).split()])
    x = np.linspace(float(m.group(1)), float(m.group(2)), len(y))
    return [{"name": Path(path).stem, "x": x, "y": y, "file": Path(path).name, "column": "intensities", "comments": []}]


def read_series(path):
    p = Path(path)
    if p.suffix.lower() == ".xrdml":
        return read_xrdml(p)
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    delim, cd, header, rows, comments = sniff_table(text)
    good = [r for r in rows if r is not None]
    if len(good) < 30:
        return []
    ncol = max(set(len(r) for r in good), key=[len(r) for r in good].count)
    arr = np.array([r[:ncol] for r in good if len(r) >= ncol], dtype=float)
    if ncol < 2:
        return []
    out = []
    for j in range(1, ncol):
        col = header[j] if header and j < len(header) else f"col{j+1}"
        name = col if ncol > 2 else (header[1] if header and len(header) > 1 and not re.match(r"(?i)^(int|y|counts?|intensity)", header[1] or "") else p.stem)
        out.append({"name": name, "x": arr[:, 0], "y": arr[:, j], "file": p.name, "column": col,
                    "comments": comments[:6], "delimiter": delim or "whitespace", "decimal_comma": cd,
                    "xheader": header[0] if header else None})
    return out


def find_wavelength(texts):
    for t in texts:
        m = re.search(r"(?:λ|lambda|wavelength)\s*[=:：]?\s*([0-9]\.[0-9]{3,5})", t, re.I)
        if m:
            return float(m.group(1)), "stated"
    for t in texts:
        for src, lam in [("Co", 1.7890), ("Mo", 0.7093), ("Cu", 1.5406), ("Fe", 1.9360), ("Cr", 2.2897), ("Ag", 0.5594)]:
            if re.search(src + r"\s*K\s*(α|a|alpha)", t, re.I):
                return lam, f"{src} K-alpha named"
    return 1.5406, "default Cu K-alpha1 (not stated: confirm)"


def _refs_from_records(records, meta, lam):
    out = []
    for r in records:
        if not isinstance(r, dict):
            continue
        low = {k.lower(): v for k, v in r.items()}
        tt = next((low[k] for k in low if re.search(r"two_?theta|2_?theta|2θ|angle|pos", k)), None)
        dd = next((low[k] for k in low if re.match(r"^d(_|$|spacing|_a|\b)", k) or k in ("d", "d_a", "d_spacing_a", "d_spacing")), None)
        hkl = next((low[k] for k in low if "hkl" in k or k in ("plane", "index")), None)
        inten = next((low[k] for k in low if re.match(r"^(i|i_rel|int|intensity|rel|i/i0)", k)), None)
        try:
            tt = float(tt) if tt not in (None, "") else None
            dd = float(dd) if dd not in (None, "") else None
        except (TypeError, ValueError):
            continue
        phase = low.get("phase", meta.get("phase"))
        card = low.get("card", meta.get("card"))
        conv = None
        if tt is None and dd:
            tt = two_theta_from_d(dd, lam)
            conv = f"2θ from d with λ={lam} Å"
        if tt is None:
            continue
        h = str(hkl).strip() if hkl is not None else None
        if h and not h.startswith("("):
            h = f"({h})"
        out.append({"phase": phase or "reference", "card": card, "hkl": h, "two_theta": round(tt, 3),
                    "d": dd, "I_rel": float(inten) if isinstance(inten, (int, float)) or (isinstance(inten, str) and re.match(r"^[\d.]+$", inten)) else None,
                    "converted": conv})
    return out


def read_refs(path, lam):
    p = Path(path)
    t = p.read_text(encoding="utf-8-sig", errors="replace")
    refs = []
    if p.suffix.lower() == ".json":
        try:
            obj = json.loads(t)
        except json.JSONDecodeError:
            return []

        def walk(o, meta):
            if isinstance(o, dict):
                m = dict(meta)
                for k in ("phase", "card", "name", "source", "pdf", "jcpds"):
                    if isinstance(o.get(k), str):
                        m["phase" if k in ("phase", "name") else "card" if k in ("card", "pdf", "jcpds") else k] = o[k]
                for v in o.values():
                    walk(v, m)
            elif isinstance(o, list):
                if o and all(isinstance(x, dict) for x in o):
                    got = _refs_from_records(o, meta, lam)
                    if got:
                        refs.extend(got)
                        return
                for v in o:
                    walk(v, meta)
        walk(obj, {})
    else:
        try:
            rows = list(csv.DictReader(io.StringIO(t)))
        except csv.Error:
            rows = []
        if rows and len(rows[0]) >= 2:
            refs = _refs_from_records(rows, {}, lam)
    return refs


# ----------------------------------------------------------------------------------------------- peaks
def _fp_fallback(y, prominence, distance):
    """Minimal local-maximum finder used when scipy is unavailable."""
    idx = [i for i in range(1, len(y) - 1) if y[i] > y[i - 1] and y[i] >= y[i + 1]]
    keep, proms = [], []
    for i in idx:
        lo = max(0, i - 10 * distance); hi = min(len(y), i + 10 * distance + 1)
        p = y[i] - max(np.min(y[lo:i + 1]), np.min(y[i:hi]))
        if p >= prominence:
            keep.append(i); proms.append(p)
    order = np.argsort(proms)[::-1]
    chosen = []
    for k in order:
        if all(abs(keep[k] - c) >= distance for c in chosen):
            chosen.append(keep[k])
    chosen.sort()
    return np.array(chosen, int), {"prominences": np.array([proms[keep.index(c)] for c in chosen])}


def find_peaks(x, y, n=25):
    try:
        from scipy.signal import find_peaks as fp
    except ImportError:
        fp = lambda yy, prominence, distance: _fp_fallback(yy, prominence, distance)  # noqa: E731
    y = np.asarray(y, float)
    if len(y) < 10:
        return []
    noise = np.median(np.abs(np.diff(y))) * 1.4826 / math.sqrt(2) + 1e-12
    span = np.percentile(y, 99.5) - np.percentile(y, 5)
    idx, prop = fp(y, prominence=max(6 * noise, 0.02 * span), distance=max(1, int(0.08 / max(np.median(np.diff(x)), 1e-6))))
    order = np.argsort(prop["prominences"])[::-1][:n]
    out = []
    for i in sorted(idx[order]):
        if 0 < i < len(y) - 1:  # parabolic refinement
            a, b, c = y[i - 1], y[i], y[i + 1]
            den = a - 2 * b + c
            sh = 0.5 * (a - c) / den if den != 0 else 0
            xp = x[i] + sh * (x[i + 1] - x[i - 1]) / 2
        else:
            xp = x[i]
        k = list(idx).index(i)
        out.append({"two_theta": round(float(xp), 3), "height": float(y[i]), "prominence": float(prop["prominences"][k])})
    return out


def match_refs(peaks, refs, tol):
    rows = []
    for r in refs:
        best = min(peaks, key=lambda p: abs(p["two_theta"] - r["two_theta"]), default=None)
        if best and abs(best["two_theta"] - r["two_theta"]) <= tol:
            rows.append({**r, "observed": best["two_theta"], "delta": round(best["two_theta"] - r["two_theta"], 3)})
        else:
            rows.append({**r, "observed": None, "delta": None})
    assigned = {row["observed"] for row in rows if row["observed"] is not None}
    unassigned = [p for p in peaks if p["two_theta"] not in assigned and all(abs(p["two_theta"] - r["two_theta"]) > tol for r in refs)]
    return rows, unassigned


# ----------------------------------------------------------------------------------------------- draft script probe
PROBE = r'''
import json, sys, os, runpy
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from matplotlib.collections import LineCollection
OUT = sys.argv[2]
state = {"figures": []}
def dump(fig, kw):
    f = {"size_in": list(fig.get_size_inches()), "dpi": kw.get("dpi", fig.dpi), "axes": []}
    for ax in fig.axes:
        a = {"xlabel": ax.get_xlabel(), "ylabel": ax.get_ylabel(), "title": ax.get_title(), "xlim": list(ax.get_xlim()),
             "ylim": list(ax.get_ylim()), "xinverted": bool(ax.xaxis_inverted()),
             "yticklabels_visible": any(t.get_visible() and t.get_text() != "" for t in ax.get_yticklabels()) or len(ax.get_yticks()) > 0 and ax.yaxis.get_visible(),
             "lines": [], "vlines": [], "texts": [], "legend": None}
        for ln in ax.get_lines():
            x = np.asarray(ln.get_xdata(), float); y = np.asarray(ln.get_ydata(), float)
            if len(x) == 2 and x[0] == x[1]:
                a["vlines"].append({"x": float(x[0]), "y0": float(y[0]), "y1": float(y[1]), "color": matplotlib.colors.to_hex(ln.get_color()), "axes_frac": ln.get_transform() != ax.transData})
                continue
            a["lines"].append({"label": ln.get_label(), "color": matplotlib.colors.to_hex(ln.get_color()), "n": len(x),
                               "x": x.tolist(), "y": y.tolist()})
        for c in ax.collections:
            if isinstance(c, LineCollection):
                for seg, col in zip(c.get_segments(), list(c.get_colors()) * len(c.get_segments())):
                    if len(seg) == 2 and abs(seg[0][0] - seg[1][0]) < 1e-9:
                        a["vlines"].append({"x": float(seg[0][0]), "y0": float(seg[0][1]), "y1": float(seg[1][1]), "color": matplotlib.colors.to_hex(col), "axes_frac": False})
        for t in ax.texts:
            xy = getattr(t, "xy", None) or t.get_position()
            a["texts"].append({"text": t.get_text(), "x": float(xy[0]), "y": float(xy[1]), "data_coords": t.get_transform() == ax.transData or hasattr(t, "xy")})
        lg = ax.get_legend()
        if lg:
            hs = getattr(lg, "legend_handles", None) or getattr(lg, "legendHandles", [])
            a["legend"] = [{"text": tx.get_text(), "color": matplotlib.colors.to_hex(h.get_color()) if hasattr(h, "get_color") else None}
                           for tx, h in zip(lg.get_texts(), hs)]
        f["axes"].append(a)
    state["figures"].append(f)
orig = Figure.savefig
def patched(self, *a, **kw):
    dump(self, kw)
    return None
Figure.savefig = patched
plt.show = lambda *a, **k: None
os.chdir(sys.argv[3])
try:
    runpy.run_path(sys.argv[1], run_name="__main__")
    err = None
except SystemExit:
    err = None
except Exception as e:
    err = repr(e)
if not state["figures"]:
    for n in plt.get_fignums():
        dump(plt.figure(n), {})
state["error"] = err
json.dump(state, open(OUT, "w"))
'''


def probe_script(script, inp, work):
    sandbox = work / "draft_run"
    if sandbox.exists():
        shutil.rmtree(sandbox)
    shutil.copytree(inp, sandbox, ignore=shutil.ignore_patterns("*.png", "*.pdf", "*.tif", "*.tiff", "*.jpg"))
    (work / "probe.py").write_text(PROBE, encoding="utf-8")
    out = work / "draft_probe.json"
    try:
        subprocess.run([sys.executable, str(work / "probe.py"), str(sandbox / script.name), str(out), str(sandbox)],
                       timeout=60, capture_output=True, text=True)
        return json.loads(out.read_text())
    except Exception as e:  # noqa
        return {"figures": [], "error": repr(e)}


def static_script_notes(src):
    notes = []
    if re.search(r"asin\s*\(", src) and not re.search(r"2\s*\*\s*(math\.|np\.)?degrees\s*\(\s*(math\.|np\.)?arcsin|2\s*\*\s*(math\.|np\.)?degrees\s*\(\s*(math\.|np\.)?asin", src):
        notes.append("an arcsin(λ/2d) angle conversion is not doubled (gives θ, not 2θ)")
    for m in re.finditer(r"(?:lam|lambda|wavelength|wl)\w*\s*=\s*([0-9.]+)", src, re.I):
        notes.append(f"wavelength constant {m.group(1)} Å in script")
    for kw in ("savgol", "gaussian_filter", "rolling(", "convolve", "smooth", "medfilt"):
        if kw in src:
            notes.append(f"possible smoothing call: {kw}")
    return notes


def analyse_probe(probe, series, refs, lam):
    issues, facts = [], {}
    if not probe.get("figures"):
        return issues, {"error": probe.get("error")}
    fig = probe["figures"][-1]
    facts["size_in"], facts["dpi"] = fig["size_in"], fig["dpi"]
    for ai, ax in enumerate(fig["axes"]):
        tag = f"axes{ai}"
        facts[tag] = {"xlabel": ax["xlabel"], "ylabel": ax["ylabel"], "xlim": ax["xlim"], "xinverted": ax["xinverted"]}
        # identify each drawn line with an input series via linear fit y_draw = a*y + b
        drawn = []
        for ln in ax["lines"]:
            x = np.array(ln["x"]); y = np.array(ln["y"])
            best = None
            for s in series:
                if len(s["x"]) != len(x) or not np.allclose(s["x"], x, atol=1e-6):
                    continue
                A = np.vstack([s["y"], np.ones_like(s["y"])]).T
                coef, *_ = np.linalg.lstsq(A, y, rcond=None)
                pred = A @ coef
                r = np.corrcoef(pred, y)[0, 1] if np.std(y) > 0 else 0
                if best is None or r > best[0]:
                    best = (r, s, coef)
            rec = {"legend_label": ln["label"], "color": ln["color"]}
            if best:
                r, s, (a, b) = best
                rec.update(series=f'{s["file"]}:{s["column"]}', scale=float(a), offset=float(b), corr=float(r),
                           ymin=float(np.min(y)), ymax=float(np.max(y)), base=float(np.percentile(y, 5)))
                lt, st = tokens(ln["label"]), tokens(s["column"] if s["column"] and not s["column"].startswith("col") else s["file"])
                if not ln["label"].startswith("_") and lt and st and not (lt & st):
                    others = [o for o in series if tokens(o["column"]) & lt or tokens(o["file"]) & lt]
                    if others:
                        issues.append({"kind": "legend-data mismatch",
                                       "evidence": f'line labelled "{ln["label"]}" plots data {s["file"]}:{s["column"]}, '
                                                   f'whose name matches another label ({others[0]["column"] or others[0]["file"]})'})
                if r < 0.999:
                    issues.append({"kind": "data altered", "evidence": f'plotted {s["column"]} correlates {r:.4f} with the raw data (smoothing or processing)'})
            drawn.append(rec)
        facts[tag]["traces"] = drawn
        scales = {round(d["scale"], 6) for d in drawn if "scale" in d}
        if len(scales) > 1 and any(abs(sc - 1) < 1e-6 for sc in scales) and any(abs(sc - 1) > 1e-3 for sc in scales):
            issues.append({"kind": "inconsistent normalisation",
                           "evidence": "traces are scaled differently: " + ", ".join(f'{d["series"]} x{d["scale"]:.3g}' for d in drawn if "scale" in d)})
        # stacking overlap: sort by offset, check each trace max vs next trace base
        st = sorted([d for d in drawn if "offset" in d], key=lambda d: d["base"])
        for lo, hi in zip(st, st[1:]):
            if lo["ymax"] > hi["base"]:
                issues.append({"kind": "traces overlap", "evidence": f'{lo["series"]} reaches {lo["ymax"]:.4g} above the baseline of {hi["series"]} ({hi["base"]:.4g})'})
        # reference sticks
        groups = {}
        for v in ax["vlines"]:
            groups.setdefault((v["color"], round(min(v["y0"], v["y1"]), 3)), []).append(round(v["x"], 4))
        facts[tag]["stick_rows"] = []
        for (colr, base), vx in groups.items():
            if not refs:
                break
            best = explain_row(sorted(set(vx)), refs, lam)
            facts[tag]["stick_rows"].append({"color": colr, "baseline": base, "positions": sorted(set(vx)), "explanation": best})
            if best["name"] != "correct":
                issues.append({"kind": "reference sticks misplaced", "evidence": f'stick row ({colr}, {len(vx)} sticks) at '
                               f'{", ".join(f"{q:.2f}" for q in sorted(vx)[:6])}... is best explained as {best["phase"]} '
                               f'"{best["name"]}" (mean |Δ| {best["mad"]:.3f}°); correct {best["phase"]} 2θ at λ={lam} Å: '
                               f'{", ".join(f"{q:.2f}" for q in best["correct"][:6])}...'})
        # annotations
        for t in ax["texts"]:
            txt = t["text"].strip()
            m = re.search(r"\(\s*(-?\d)\s*(-?\d)\s*(-?\d)\s*\)", txt)
            facts.setdefault(tag + "_texts", []).append(t)
            if m:
                key = "(" + "".join(m.groups()) + ")"
                cands = [r for r in refs if r.get("hkl") and r["hkl"].replace(" ", "") == key]
                if cands:
                    best = min(cands, key=lambda r: abs(r["two_theta"] - t["x"]))
                    if abs(best["two_theta"] - t["x"]) > 0.3:
                        near = min(refs, key=lambda r: abs(r["two_theta"] - t["x"]))
                        issues.append({"kind": "hkl label misplaced", "evidence": f'"{txt}" placed at 2θ={t["x"]:.2f}; reference {key} is at '
                                       + ", ".join(f'{r["two_theta"]:.2f} ({r["phase"]})' for r in cands)
                                       + f'; nearest reference to the label is {near["hkl"]} {near["phase"]} at {near["two_theta"]:.2f}'})
                elif not cands and refs:
                    issues.append({"kind": "hkl label without reference", "evidence": f'"{txt}" at 2θ={t["x"]:.2f} has no matching reflection in the supplied references'})
            elif re.search(r"[A-Z][a-z]?\w*\s*\(?\d{3}\)?", txt) and refs:
                pass
        # legend colour check
        if ax["legend"]:
            for item in ax["legend"]:
                lines_same = [d for d in drawn if d["legend_label"] == item["text"]]
                if lines_same and item["color"] and lines_same[0]["color"] != item["color"]:
                    issues.append({"kind": "legend colour mismatch", "evidence": f'legend entry "{item["text"]}" shows {item["color"]} but its line is {lines_same[0]["color"]}'})
        # axis label checks
        issues += label_checks(ax["xlabel"], ax["ylabel"], any("offset" in d and abs(d["offset"]) > 1e-9 for d in drawn) or len(drawn) > 1)
        # range checks
        xl = sorted(ax["xlim"])
        strongest = sorted([r for r in refs if r.get("I_rel")], key=lambda r: -r["I_rel"])
        by_phase = {}
        for r in strongest:
            by_phase.setdefault(r["phase"], r)
        cut = [r for r in by_phase.values() if not (xl[0] <= r["two_theta"] <= xl[1])]
        if cut:
            issues.append({"kind": "x range cuts strongest reflections", "evidence": f'xlim {xl[0]:.1f}-{xl[1]:.1f} excludes ' +
                           ", ".join(f'{r["phase"]} {r["hkl"]} at {r["two_theta"]:.2f}' for r in cut)})
        if series:
            dmin = min(float(np.min(s["x"])) for s in series); dmax = max(float(np.max(s["x"])) for s in series)
            if xl[0] < dmin - 2 or xl[1] > dmax + 2:
                issues.append({"kind": "x range wider than data", "evidence": f'xlim {xl[0]:.1f}-{xl[1]:.1f} but data cover {dmin:.2f}-{dmax:.2f}'})
    if fig.get("dpi") and float(fig["dpi"]) < 300:
        issues.append({"kind": "low export resolution", "evidence": f'draft saved at {fig["dpi"]} dpi, {fig["size_in"][0]*2.54:.1f} x {fig["size_in"][1]*2.54:.1f} cm'})
    return issues, facts


def label_checks(xl, yl, stacked):
    out = []
    x = (xl or "").strip()
    if not x:
        out.append({"kind": "missing x-axis title", "evidence": "x axis has no title"})
    elif re.search(r"theta|θ", x, re.I) and not re.search(r"2\s*θ|2\s*\\theta|2\s*theta|2θ", x, re.I):
        out.append({"kind": "x-axis quantity", "evidence": f'x title "{x}" says θ; the data are 2θ'})
    elif not re.search(r"°|deg|\\circ|degree", x, re.I):
        out.append({"kind": "x-axis unit missing", "evidence": f'x title "{x}" has no degree unit'})
    y = (yl or "").strip()
    if not y:
        out.append({"kind": "missing y-axis title", "evidence": "y axis has no title"})
    elif "%" in y:
        out.append({"kind": "y-axis unit", "evidence": f'y title "{y}" uses %, but the plotted values are not percentages'})
    elif stacked and re.search(r"count|cps", y, re.I):
        out.append({"kind": "y-axis unit on offset stack", "evidence": f'y title "{y}" with offset traces: tick values are not counts of any trace'})
    elif not re.search(r"a\.?\s*u|arb|count|cps|norm|%|\(", y, re.I):
        out.append({"kind": "y-axis unit missing", "evidence": f'y title "{y}" has no unit'})
    return out


def explain_row(vx, refs, lam):
    """Best (phase, hypothesis) for one row of sticks."""
    best = None
    phases = {}
    for r in refs:
        phases.setdefault(r["phase"], []).append(r)
    for ph, rr in phases.items():
        for h in stick_hypotheses(vx, rr, lam):
            if best is None or h["mad"] < best["mad"] - 1e-9:
                best = dict(h, phase=ph, correct=sorted(r["two_theta"] for r in rr))
    return best


def stick_hypotheses(vx, refs, lam):
    ds = [r["d"] if r.get("d") else lam / (2 * math.sin(math.radians(r["two_theta"] / 2))) for r in refs]
    hyps = [("correct", [r["two_theta"] for r in refs])]
    hyps.append(("θ plotted instead of 2θ (arcsin not doubled)", [r["two_theta"] / 2 for r in refs]))
    for name, l2 in WAVELENGTHS.items():
        if abs(l2 - lam) > 1e-3:
            hyps.append((f"converted with {name} λ={l2} Å instead of {lam} Å", [two_theta_from_d(d, l2) or -99 for d in ds]))
    out = []
    v = np.array(vx)
    for name, pos in hyps:
        pos = np.array([p for p in pos if p and p > 0])
        if not len(pos):
            continue
        dev = [np.min(np.abs(pos - x)) for x in v]
        out.append({"name": name, "mad": float(np.mean(dev)), "n": len(v)})
    return sorted(out, key=lambda h: h["mad"])


# ----------------------------------------------------------------------------------------------- raster probe (OCR)
def ocr_words(img_path, rotate=0):
    if not shutil.which("tesseract"):
        return []
    try:
        from PIL import Image
        im = Image.open(img_path).convert("RGB")
        if rotate:
            im = im.rotate(rotate, expand=True)
        w, h = im.size
        scale = 3 if max(w, h) < 1500 else 1
        im = im.resize((w * scale, h * scale))
        tmp = Path(os.environ.get("XRD_WORK", "/tmp")) / f"ocr_{os.getpid()}_{rotate}.png"
        im.save(tmp)
        out = subprocess.run(["tesseract", str(tmp), "stdout", "--psm", "11", "tsv"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=60).stdout.decode("utf-8", "replace")
        tmp.unlink(missing_ok=True)
    except Exception:
        return []
    words = []
    for line in out.splitlines()[1:]:
        f = line.split("\t")
        if len(f) == 12 and f[11].strip() and float(f[10]) > 30:
            l, t, ww, hh = (int(v) / scale for v in f[6:10])
            words.append({"text": f[11].strip(), "x": l + ww / 2, "y": t + hh / 2, "w": ww, "h": hh, "conf": float(f[10])})
    return words


def _ocr_line(im):
    from PIL import Image, ImageOps
    im = ImageOps.expand(im.resize((im.width * 3, im.height * 3), Image.LANCZOS), border=20, fill="white")
    tmp = Path(os.environ.get("XRD_WORK", "/tmp")) / f"line_{os.getpid()}.png"
    im.save(tmp)
    out = subprocess.run(["tesseract", str(tmp), "stdout", "--psm", "7"], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, timeout=30).stdout.decode("utf-8", "replace").strip()
    tmp.unlink(missing_ok=True)
    return out


def _score(t):
    words = 10 * len(re.findall(r"(?i)intens|count|cps|a\.\s*u|arb|norm|强度|theta|2θ|°", t))
    return words + len(re.findall(r"[A-Za-z\u4e00-\u9fff]", t)) + 3 * len(re.findall(r"\([^)]*\)", t)) - 2 * len(re.findall(r"[|_;'’‘]", t))


def axis_titles(img_path, words):
    """OCR the rotated y-axis title (left strip) and the x-axis title (bottom strip)."""
    from PIL import Image
    im = Image.open(img_path).convert("RGB")
    W, H = im.size
    if not shutil.which("tesseract"):
        return "no tesseract", "no tesseract"
    ticks = [w for w in words if re.match(r"^[-—]?\d+(\.\d+)?$", w["text"]) and w["x"] < 0.3 * W]
    edges = sorted({int(min(w["x"] - w["w"] / 2 for w in ticks)) - 1} if ticks else set()) + [int(W * f) for f in (0.035, 0.05, 0.07)]
    best = ""
    for x1 in edges:
        if x1 < 6:
            continue
        for rot in (-90, 90):
            t = _ocr_line(im.crop((0, 0, x1, H)).rotate(rot, expand=True))
            if _score(t) > _score(best):
                best = t
    bt = [w for w in words if re.match(r"^\d+(\.\d+)?$", w["text"]) and w["y"] > 0.6 * H]
    y0 = int(max(w["y"] + w["h"] / 2 for w in bt)) + 1 if bt else int(H * 0.9)
    xt = _ocr_line(im.crop((0, min(y0, H - 5), W, H))) if y0 < H - 4 else ""
    return best, xt


def raster_probe(img_path, refs, lam, series=None):
    """Approximate facts from a raster draft: OCR text, x calibration from tick labels, stick and trace peaks."""
    from PIL import Image
    im = np.asarray(Image.open(img_path).convert("RGB")).astype(int)
    H, W, _ = im.shape
    words = ocr_words(img_path)
    facts = {"size_px": [W, H], "ocr_text": " ".join(w["text"] for w in words)[:600]}
    edge = np.asarray(Image.open(img_path).convert("L"))
    for side, colpix in (("left", edge[int(0.2 * H):int(0.8 * H), :2]), ("right", edge[int(0.2 * H):int(0.8 * H), -2:])):
        if (colpix < 120).sum() >= 3:
            facts["left_edge_ink"] = f"dark pixels touch the {side} image edge (rows 20-80 %): a title or label is cut off"
    facts["ocr_rotated_text"] = ""
    try:
        facts["y_title_ocr"], facts["x_title_ocr"] = axis_titles(img_path, words)
        facts["ocr_rotated_text"] = facts["y_title_ocr"]
    except Exception as e:  # noqa
        facts["y_title_ocr"] = f"unreadable ({e!r})"
    # x calibration: numeric words in the bottom 30% sharing a row
    nums = [w for w in words if re.match(r"^-?\d+(\.\d+)?$", w["text"]) and w["y"] > 0.6 * H]
    rows = {}
    for w in nums:
        rows.setdefault(round(w["y"] / 8), []).append(w)
    calib = None
    for _, ws in sorted(rows.items(), key=lambda kv: -len(kv[1])):
        if len(ws) >= 3:
            xs = np.array([w["x"] for w in ws]); vs = np.array([float(w["text"]) for w in ws])
            a, b = np.polyfit(xs, vs, 1)
            if np.max(np.abs(a * xs + b - vs)) < 0.6 * abs(a) * 20 and a > 0:
                calib = (a, b)
                facts["x_calibration"] = {"deg_per_px": float(a), "ticks": sorted(vs.tolist())}
                break
    if not calib:
        return facts
    gray = np.abs(im - im.mean(axis=2, keepdims=True)).max(axis=2) < 25
    dark = (im.mean(axis=2) < 110) & gray
    colored = ~gray & (im.max(axis=2) - im.min(axis=2) > 60)
    ink = im.min(axis=2) < 200
    # plot frame = longest dark rows/cols (spines); ignore everything outside it and inside OCR word boxes
    colsum, rowsum = dark.sum(axis=0), dark.sum(axis=1)
    lft = int(np.argmax(colsum[: W // 2])); rgt = W // 2 + int(np.argmax(colsum[W // 2:]))
    top = int(np.argmax(rowsum[: H // 2])); bot = H // 2 + int(np.argmax(rowsum[H // 2:]))
    facts["frame_px"] = [lft, top, rgt, bot]
    allowed = np.zeros_like(ink)
    allowed[top + 4: bot - 3, lft + 4: rgt - 3] = True
    for w in words:
        allowed[int(max(0, w["y"] - w["h"] / 2 - 3)): int(w["y"] + w["h"] / 2 + 3), int(max(0, w["x"] - w["w"] / 2 - 3)): int(w["x"] + w["w"] / 2 + 3)] = False
    m = ink & allowed
    # sticks: thin vertical runs, horizontally isolated, with empty pixels below and beside the foot
    sticks = []
    for c in range(lft + 5, rgt - 4):
        col = m[:, c]
        if not col.any():
            continue
        r = top + 4
        while r < bot - 3:
            if col[r]:
                r0 = r
                while r < bot - 3 and col[r]:
                    r += 1
                L = r - r0
                foot = r - 1
                if 3 <= L <= 0.3 * (bot - top) and not m[r0:r, c - 2].any() and not m[r0:r, c + 2].any() \
                        and not m[min(r, H - 1):min(r + 2, H), c - 1:c + 2].any() and not m[foot, c - 3:c - 1].any() and not m[foot, c + 2:c + 4].any():
                    sticks.append((c, r0, foot))
            r += 1
    bottoms = {}
    for c, a0, a1 in sticks:
        bottoms.setdefault(a1 // 6, []).append(c)
    rows_out = []
    for b, cs in sorted(bottoms.items()):
        cs = sorted(set(cs))
        groups = []
        for c in cs:
            if groups and c - groups[-1][-1] <= 1:
                groups[-1].append(c)
            else:
                groups.append([c])
        pos = [round(calib[0] * np.mean(g) + calib[1], 2) for g in groups]
        if len(pos) >= 4:
            rows_out.append({"bottom_px": int(b * 6), "positions_approx": pos,
                             "explanation": explain_row(pos, refs, lam) if refs else None})
    rows_out = [r for r in rows_out if r["explanation"] is None or r["explanation"]["mad"] < 0.3]
    if rows_out:
        facts["stick_rows"] = sorted(rows_out, key=lambda r: r["explanation"]["mad"] if r["explanation"] else 9)[:4]
    # coloured traces: hue clusters -> top envelope -> peaks and best-matching input series
    if colored.any():
        q = (im // 64)
        keyimg = q[:, :, 0] * 16 + q[:, :, 1] * 4 + q[:, :, 2]
        inside = colored & allowed
        keys, counts = np.unique(keyimg[inside], return_counts=True)
        traces = []
        for k in keys[np.argsort(counts)[::-1][:5]]:
            mask = inside & (keyimg == k)
            if mask.sum() < 0.002 * H * W:
                continue
            tp = np.where(mask.any(axis=0), mask.argmax(axis=0), H)
            cols = np.where(tp < H)[0]
            if len(cols) < 0.3 * (rgt - lft):
                continue
            prof = H - tp[cols].astype(float)
            xx = calib[0] * cols + calib[1]
            pk = find_peaks(xx, prof, n=8)
            rec = {"rgb": im[mask].mean(axis=0).astype(int).tolist(), "baseline_row": int(np.median(tp[cols])), "npix": int(mask.sum()),
                   "peaks_2theta": [p["two_theta"] for p in pk]}
            cors = []
            for sr in series or []:
                yi = np.interp(xx, sr["x"], sr["y"], left=np.nan, right=np.nan)
                ok = np.isfinite(yi)
                if ok.sum() > 20:
                    cors.append((float(np.corrcoef(yi[ok], prof[ok])[0, 1]), f'{sr["file"]}:{sr["column"]}'))
            if cors:
                rec["corr_with_series"] = sorted(cors, reverse=True)[:3]
            # peaks that exist in only one input series are the most reliable identity marks
            if series and len(series) > 1:
                plist = {f'{sr["file"]}:{sr["column"]}': [p["two_theta"] for p in find_peaks(sr["x"], sr["y"], n=30)] for sr in series}
                marks = []
                for key, pl in plist.items():
                    others = [q for k2, v in plist.items() if k2 != key for q in v]
                    for q in pl:
                        if all(abs(q - o) > 0.3 for o in others) and any(abs(q - t) < 0.3 for t in [p["two_theta"] for p in find_peaks(xx, prof, n=30)]):
                            marks.append(f"{q:.2f} (only in {key})")
                if marks:
                    rec["unique_peaks_seen"] = marks[:4]
            traces.append(rec)
        # anti-aliased edges of one line form lighter clusters of the same hue at the same height: merge them
        import colorsys
        kept = []
        for t in sorted(traces, key=lambda t: -t["npix"]):
            h = colorsys.rgb_to_hsv(*[c / 255 for c in t["rgb"]])[0]
            dup = False
            for k in kept:
                hk = colorsys.rgb_to_hsv(*[c / 255 for c in k["rgb"]])[0]
                if abs(k["baseline_row"] - t["baseline_row"]) <= 8 and min(abs(h - hk), 1 - abs(h - hk)) < 0.06:
                    dup = True
                    break
            if not dup:
                kept.append(t)
        traces = kept
        # identity: a unique peak decides; otherwise elimination; otherwise correlation with a clear margin
        names = [f'{sr["file"]}:{sr["column"]}' for sr in (series or [])]
        for t in traces:
            if t.get("unique_peaks_seen"):
                t["identified_as"] = re.search(r"only in (.+)\)", t["unique_peaks_seen"][0]).group(1)
                t["identified_by"] = "unique peaks"
        left = [n for n in names if n not in {t.get("identified_as") for t in traces}]
        open_t = [t for t in traces if not t.get("identified_as")]
        if len(left) == 1 and len(open_t) == 1 and len(traces) == len(names):
            open_t[0]["identified_as"], open_t[0]["identified_by"] = left[0], "elimination"
        for t in traces:
            c = t.get("corr_with_series") or []
            if not t.get("identified_as") and c and (len(c) == 1 or c[0][0] - c[1][0] > 0.05):
                t["identified_as"], t["identified_by"] = c[0][1], "correlation"
        facts["colored_traces"] = sorted(traces, key=lambda t: t["baseline_row"])
        # legend: OCR words whose left neighbourhood on the same row holds a coloured swatch
        leg = []
        for w in words:
            if not re.search(r"[A-Za-z\u4e00-\u9fff]", w["text"]):
                continue
            y0, x1 = int(w["y"]), int(w["x"] - w["w"] / 2)
            band = im[max(0, y0 - 2): y0 + 3, max(0, x1 - 40): max(0, x1 - 2)]
            cm = (band.max(axis=2) - band.min(axis=2)) > 60
            if cm.sum() >= 4:
                leg.append({"word": w["text"], "swatch_rgb": band[cm].mean(axis=0).astype(int).tolist()})
        if leg:
            facts["legend_swatches"] = leg
            for l in leg:
                if traces:
                    t = min(traces, key=lambda t: sum(abs(a - b) for a, b in zip(t["rgb"], l["swatch_rgb"])))
                    l["matches_trace_baseline_row"] = t["baseline_row"]
                    l["that_trace_is"] = t.get("identified_as") or "undetermined"
    # hkl-like labels in the raster and their 2θ (from the x calibration)
    labs = []
    for w in words:
        m = re.search(r"[\(\{]\s*([0-9oO]{3})\s*\)", w["text"])
        if m:
            hkl = "(" + m.group(1).replace("o", "0").replace("O", "0") + ")"
            near = [wd["text"] for wd in words if abs(wd["y"] - w["y"]) < 6 and 0 < w["x"] - wd["x"] < 80]
            x2 = float(calib[0] * w["x"] + calib[1])
            lab = {"text": " ".join(near + [hkl]), "hkl": hkl, "two_theta_approx": round(x2, 2)}
            same = [r for r in refs if (r.get("hkl") or "").replace(" ", "") == hkl]
            lab["reference_positions"] = [(r["phase"], r["two_theta"]) for r in same]
            labs.append(lab)
    if labs:
        facts["hkl_labels"] = labs
    return facts


# ----------------------------------------------------------------------------------------------- spec + render
def task_hints(task):
    h = {}
    m = re.search(r"(\d{3,4})\s*dpi", task, re.I)
    h["dpi"] = int(m.group(1)) if m else 300
    m = re.search(r"(?:宽|width|wide)[^0-9]{0,12}(\d+(?:\.\d+)?)\s*cm|(\d+(?:\.\d+)?)\s*cm\s*(?:宽|wide)", task, re.I)
    h["width_cm"] = float(m.group(1) or m.group(2)) if m else 16.0
    m = re.search(r"(?:范围|range|xlim)[^0-9]{0,15}(\d+(?:\.\d+)?)\s*(?:°)?\s*[-–—~～至to]+\s*(\d+(?:\.\d+)?)", task, re.I)
    h["xlim"] = [float(m.group(1)), float(m.group(2))] if m else None
    h["chinese_labels"] = bool(re.search(r"中文|Chinese", task) and re.search(r"坐标轴标题|轴标题|axis", task))
    return h


def default_spec(series, refs, hints, outputs):
    zh = hints["chinese_labels"]
    traces = []
    for s in series:
        traces.append({"file": s["file"], "column": s["column"], "label": s["name"], "color": None,
                       "normalize": False, "offset": None, "label_mode": "legend"})
    phases = []
    for r in refs:
        key = (r["phase"], r.get("card"))
        if key not in phases:
            phases.append(key)
    return {
        "_help": "Edit then rerun `xrd_fix.py run`. traces bottom->top in list order; offset null = automatic "
                 "non-overlapping stack; normalize true = divide by the trace max (only if the task asks). "
                 "label_mode legend|inline. label_headroom: extra space above an annotated trace (fraction of span). annotations: {text, near_2theta, trace (index), window}: placed on the "
                 "local maximum of that trace within window deg. reference_rows: one row per phase below the traces. "
                 "Set language-specific axis titles exactly as the task requires.",
        "xlabel": "2θ (°)", "ylabel": "强度 (a.u.)" if zh else "Intensity (a.u.)",
        "hide_y_ticks": True, "xlim": hints["xlim"], "width_cm": hints["width_cm"], "height_cm": None,
        "dpi": hints["dpi"], "font_size": 8, "line_width": 0.8, "gap_fraction": 0.08,
        "traces": traces,
        "reference_rows": [{"phase": p, "card": c, "label": f"{p} ({c})" if c else p, "color": None} for p, c in phases],
        "annotations": [], "legend_loc": "upper right", "outputs": outputs,
    }


PALETTE = ["#1f4e9c", "#d1495b", "#2a9d8f", "#e9a03b", "#6a4c93", "#3d3d3d", "#8c564b"]


def pick_font(texts):
    import matplotlib
    from matplotlib import font_manager as fm
    need = any(CJK.search(t or "") for t in texts)
    if not need:
        return "DejaVu Sans", True
    for name in ["Noto Sans CJK SC", "Noto Sans CJK JP", "Noto Sans SC", "Source Han Sans SC", "WenQuanYi Zen Hei",
                 "WenQuanYi Micro Hei", "SimHei", "Microsoft YaHei", "PingFang SC", "Heiti SC", "AR PL UMing CN"]:
        try:
            path = fm.findfont(fm.FontProperties(family=name), fallback_to_default=False)
            return name, True
        except Exception:
            continue
    for f in fm.fontManager.ttflist:
        if re.search(r"CJK|Hei|Song|Kai|Ming|Han|WenQuan", f.name):
            return f.name, True
    return "DejaVu Sans", False


def render(spec, series_by_key, refs, case, out_root, work):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    texts = [spec["xlabel"], spec["ylabel"]] + [t.get("label", "") for t in spec["traces"]] + \
            [r.get("label", "") for r in spec["reference_rows"]] + [a.get("text", "") for a in spec["annotations"]]
    font, cjk_ok = pick_font(texts)
    plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": [font, "DejaVu Sans"], "axes.unicode_minus": False,
                         "svg.fonttype": "none", "pdf.fonttype": 42, "ps.fonttype": 42, "font.size": spec["font_size"],
                         "mathtext.default": "regular"})
    W = spec["width_cm"] / 2.54
    H = (spec["height_cm"] / 2.54) if spec.get("height_cm") else W * 0.72
    fig, ax = plt.subplots(figsize=(W, H))
    drawn, verify = [], {"font": font, "cjk_font_ok": cjk_ok, "traces": [], "annotations": [], "sticks": []}
    level = 0.0
    xlim = spec.get("xlim")
    prepared = []
    for i, t in enumerate(spec["traces"]):
        s = series_by_key[(t["file"], t["column"])]
        x, y = np.asarray(s["x"], float), np.asarray(s["y"], float)
        sel = (x >= xlim[0]) & (x <= xlim[1]) if xlim else np.ones_like(x, bool)
        scale = 1.0 / np.max(y[sel]) if t.get("normalize") else 1.0
        prepared.append((t, s, x, y * scale, scale, sel))
    span = max((np.max(yy[sel]) - np.min(yy[sel])) for _, _, _, yy, _, sel in prepared) if prepared else 1
    gap = spec.get("gap_fraction", 0.08) * span
    for i, (t, s, x, yy, scale, sel) in enumerate(prepared):
        if t.get("offset") is not None:
            off = float(t["offset"])
        else:
            # extra headroom above a trace that carries annotations, so labels do not touch the next trace
            below_annot = any(a.get("trace", 0) == i - 1 for a in spec["annotations"])
            off = level - np.min(yy[sel]) + ((gap + (spec.get("label_headroom", 0.14) * span if below_annot else 0)) if i else 0)
        level = off + np.max(yy[sel])
        col = t.get("color") or PALETTE[i % len(PALETTE)]
        ln, = ax.plot(x, yy + off, color=col, lw=spec["line_width"], label=t["label"] if t.get("label_mode", "legend") == "legend" else "_nolegend_")
        if t.get("label_mode") == "inline":
            xr = xlim[1] if xlim else x.max()
            ax.text(xr - 0.01 * (xr - (xlim[0] if xlim else x.min())), off + np.percentile(yy[sel], 50) + 0.12 * span, t["label"],
                    ha="right", va="bottom", color=col)
        drawn.append({"x": x, "y": yy, "off": off, "color": col, "sel": sel})
        verify["traces"].append({"label": t["label"], "data": f'{s["file"]}:{s["column"]}', "points": int(len(x)),
                                 "points_in_view": int(sel.sum()), "scale": scale, "offset": round(off, 6),
                                 "plotted_equals_input": bool(np.array_equal(ln.get_ydata(), yy + off)), "color": col})
    for t0, t1 in zip(drawn, drawn[1:]):
        if np.max(t0["y"][t0["sel"]] + t0["off"]) > np.min(t1["y"][t1["sel"]] + t1["off"]):
            verify.setdefault("overlaps", []).append(f'trace with offset {t0["off"]:.4g} crosses the next trace')
    # reference rows below the traces
    nrows = len(spec["reference_rows"])
    bottom = min(np.min(d["y"][d["sel"]] + d["off"]) for d in drawn) if drawn else 0
    row_h = 0.11 * (level - bottom + 1e-12)
    for k, row in enumerate(spec["reference_rows"]):
        rr = [r for r in refs if r["phase"] == row["phase"] and r.get("card") == row.get("card")]
        y0 = bottom - (k + 1) * row_h * spec.get("row_spacing", 1.9)
        col = row.get("color") or ["#333333", "#9c2f2f", "#2f6f9c", "#6a6a2f"][k % 4]
        imax = max([r["I_rel"] or 100 for r in rr] or [100])
        for r in rr:
            if xlim and not (xlim[0] <= r["two_theta"] <= xlim[1]):
                continue
            h = row_h * (0.25 + 0.75 * ((r["I_rel"] or imax) / imax))
            ax.vlines(r["two_theta"], y0, y0 + h, color=col, lw=0.9)
            verify["sticks"].append({"phase": row["phase"], "hkl": r.get("hkl"), "two_theta": r["two_theta"]})
        xa = xlim[0] if xlim else min(np.min(d["x"]) for d in drawn)
        xb = xlim[1] if xlim else max(np.max(d["x"]) for d in drawn)
        pos = [r["two_theta"] for r in rr]
        left_free = min([p - xa for p in pos] or [xb - xa])
        right_free = min([xb - p for p in pos] or [xb - xa])
        # label sits just above its own row, on the side with more free room
        if left_free >= right_free:
            ax.annotate(row["label"], (xa + 0.005 * (xb - xa), y0 + row_h), xytext=(0, 1), textcoords="offset points",
                        ha="left", va="bottom", color=col, fontsize=spec["font_size"] - 1)
        else:
            ax.annotate(row["label"], (xb - 0.005 * (xb - xa), y0 + row_h), xytext=(0, 1), textcoords="offset points",
                        ha="right", va="bottom", color=col, fontsize=spec["font_size"] - 1)
    # annotations on measured maxima
    for a in spec["annotations"]:
        d = drawn[a.get("trace", 0)]
        w = a.get("window", 0.4)
        m = (d["x"] >= a["near_2theta"] - w) & (d["x"] <= a["near_2theta"] + w)
        rec = {"text": a["text"], "requested": a["near_2theta"], "trace": a.get("trace", 0)}
        if not m.any():
            rec["status"] = "no data in window: not drawn"
        else:
            j = np.argmax(np.where(m, d["y"], -np.inf))
            xp, yp = d["x"][j], d["y"][j] + d["off"]
            ax.annotate(a["text"], (xp, yp), xytext=(0, 4), textcoords="offset points", ha="center", va="bottom",
                        fontsize=spec["font_size"] - 1)
            rec.update(placed_at=round(float(xp), 3), status="on local maximum" if 0 < j < len(d["x"]) - 1 else "window edge")
        verify["annotations"].append(rec)
    ax.set_xlabel(spec["xlabel"]); ax.set_ylabel(spec["ylabel"])
    if xlim:
        ax.set_xlim(xlim)
    top = level + 0.10 * (level - bottom)
    ax.set_ylim(bottom - (nrows * spec.get("row_spacing", 1.9) + 0.15) * row_h if nrows else bottom - 0.05 * span, top)
    if spec.get("hide_y_ticks", True):
        ax.set_yticks([])
    if any(t.get("label_mode", "legend") == "legend" for t in spec["traces"]):
        h, l = ax.get_legend_handles_labels()
        ax.legend(h[::-1], l[::-1], frameon=False, loc=spec.get("legend_loc", "upper right"), fontsize=spec["font_size"] - 0.5)
    fig.tight_layout(pad=0.4)
    # text overlap / clipping check
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    fb = fig.bbox
    boxes = []
    hidden = set()
    lo_, hi_ = sorted(ax.get_xlim())
    for tk, lab in zip(ax.get_xticks(), ax.get_xticklabels()):
        if not (lo_ - 1e-9 <= tk <= hi_ + 1e-9):
            hidden.add(id(lab))
    for t in fig.findobj(matplotlib.text.Text):
        if id(t) in hidden:
            continue
        if t.get_visible() and t.get_text().strip():
            bb = t.get_window_extent(rend)
            boxes.append((t.get_text(), bb))
            if bb.x0 < fb.x0 - 1 or bb.x1 > fb.x1 + 1 or bb.y0 < fb.y0 - 1 or bb.y1 > fb.y1 + 1:
                verify.setdefault("clipped_text", []).append(t.get_text())
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if boxes[i][1].overlaps(boxes[j][1]):
                verify.setdefault("text_overlaps", []).append([boxes[i][0], boxes[j][0]])
    # annotation / inline text crossing a plotted trace
    lines_disp = [ax.transData.transform(np.column_stack([ln.get_xdata(), ln.get_ydata()])) for ln in ax.get_lines()]
    for t in ax.texts:
        if not t.get_text().strip():
            continue
        bb = t.get_window_extent(rend).expanded(1.02, 1.05)
        for ld in lines_disp:
            inside = (ld[:, 0] > bb.x0) & (ld[:, 0] < bb.x1) & (ld[:, 1] > bb.y0) & (ld[:, 1] < bb.y1)
            if inside.sum() > 2:
                verify.setdefault("text_crosses_trace", []).append(t.get_text())
                break
    for coll in ax.collections:
        try:
            cb = coll.get_window_extent(rend)
        except Exception:
            continue
        for segs in [coll.get_segments()]:
            for seg in segs:
                (xa_, ya_), (xb_, yb_) = ax.transData.transform(seg[0]), ax.transData.transform(seg[1])
                for txt, bb in boxes:
                    if bb.x0 <= xa_ <= bb.x1 and min(ya_, yb_) <= bb.y1 and max(ya_, yb_) >= bb.y0:
                        verify.setdefault("text_over_sticks", []).append(txt)
    if verify.get("text_over_sticks"):
        verify["text_over_sticks"] = sorted(set(verify["text_over_sticks"]))
    saved = []
    for key, name in spec["outputs"].items():
        p = out_root / name
        if p.suffix.lower() in FIG_EXT:
            kw = {"dpi": spec["dpi"]}
            if p.suffix.lower() in (".tif", ".tiff"):
                kw["pil_kwargs"] = {"compression": "tiff_lzw"}
            fig.savefig(p, **kw)
            saved.append(str(p))
    plt.close(fig)
    for s in saved:
        if s.lower().endswith((".png", ".tif", ".tiff", ".jpg", ".jpeg")):
            from PIL import Image
            with Image.open(s) as im:
                verify.setdefault("raster", []).append({"file": Path(s).name, "px": list(im.size),
                                                        "width_cm": round(im.size[0] / spec["dpi"] * 2.54, 2), "dpi": spec["dpi"]})
    verify["files"] = saved
    return verify


# ----------------------------------------------------------------------------------------------- report + result
def write_reports(case, findings, verify, spec, out_root, lang_zh):
    written = {}
    findings = json.loads(json.dumps(findings))
    for it in findings["issues"]:
        if it.get("status_after") in (None, "", "auto"):
            it["status_after"] = status_line(it.get("issue", ""), verify, spec)
    for key, name in case["output_contract_values"].items():
        p = out_root / name
        ext = p.suffix.lower()
        if ext in FIG_EXT:
            continue
        if ext == ".json":
            obj = {"case_id": case["case_id"], "issues": findings["issues"], "repair_summary": findings.get("summary", ""),
                   "unresolved": findings.get("unresolved", []),
                   "verification": {k: verify.get(k) for k in ("traces", "sticks", "annotations", "raster", "overlaps",
                                                               "text_overlaps", "clipped_text", "cjk_font_ok")},
                   "figure_spec": {k: v for k, v in spec.items() if not k.startswith("_")}}
            jdump(obj, p)
        elif ext in (".md", ".txt"):
            p.write_text(markdown_report(case, findings, verify, lang_zh), encoding="utf-8")
        elif ext == ".csv":
            with open(p, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(["id", "issue", "evidence", "fix", "status_after"])
                for i, it in enumerate(findings["issues"], 1):
                    w.writerow([i, it.get("issue"), it.get("evidence"), it.get("fix"), it.get("status_after")])
        elif ext == ".py":
            p.write_text(standalone_script(spec), encoding="utf-8")
        else:
            continue
        written[key] = name
    return written


def markdown_report(case, findings, verify, zh):
    L = []
    L.append(f"# {'XRD 图稿自查与修复记录' if zh else 'XRD figure audit and repair'} ({case['case_id']})\n")
    if findings.get("summary"):
        L.append(findings["summary"] + "\n")
    L.append(f"## {'发现的问题与修复' if zh else 'Issues found and fixes'}\n")
    for i, it in enumerate(findings["issues"], 1):
        L.append(f"{i}. **{it.get('issue')}**")
        L.append(f"   - {'依据' if zh else 'Evidence'}: {it.get('evidence')}")
        L.append(f"   - {'修复' if zh else 'Fix'}: {it.get('fix')}")
        if it.get("status_after"):
            L.append(f"   - {'修复后核验' if zh else 'Verified after repair'}: {it.get('status_after')}")
    if findings.get("unresolved"):
        L.append(f"\n## {'需作者确认' if zh else 'Open points for the author'}\n")
        for u in findings["unresolved"]:
            L.append(f"- {u}")
    L.append(f"\n## {'输出核验' if zh else 'Output verification'}\n")
    for t in verify.get("traces", []):
        L.append(f"- {t['label']}: {t['data']}, {t['points']} {'点' if zh else 'points'}, "
                 f"{'绘制值与原始数据一致' if zh else 'plotted values identical to input'}={t['plotted_equals_input']}, scale={t['scale']:.4g}")
    for r in verify.get("raster", []):
        L.append(f"- {r['file']}: {r['px'][0]}x{r['px'][1]} px, {r['dpi']} dpi, {r['width_cm']} cm")
    return "\n".join(L) + "\n"


def standalone_script(spec):
    src = Path(__file__).read_text(encoding="utf-8")
    return src + "\n\n# Reproduce: python3 this_file.py run --case <case dir>/case.json (spec below is the final one)\nFINAL_SPEC = " + \
        json.dumps(spec, ensure_ascii=False, indent=1) + "\n"


def write_result(case, out_root, extra):
    res = {"case_id": case["case_id"]}
    for key, name in case["output_contract_values"].items():
        res[key] = name
    res.update(extra)
    jdump(res, out_root / "result.json")
    missing = [n for n in case["output_contract_values"].values() if not (out_root / n).exists()]
    return missing


# ----------------------------------------------------------------------------------------------- main
def load_case(path):
    case = json.loads(Path(path).read_text(encoding="utf-8"))
    oc = case.get("output_contract", {})
    vals = {}
    for k, v in oc.items():
        if isinstance(v, dict):
            if v.get("type", "path") == "path" and isinstance(v.get("value"), str):
                vals[k] = v["value"]
        elif isinstance(v, str):
            vals[k] = v
    case["output_contract_values"] = vals
    return case


def classify_inputs(inp, case):
    files = [Path(f["path"]).name if isinstance(f, dict) else Path(f).name for f in case.get("input_files", [])]
    files = files or [p.name for p in inp.iterdir() if p.is_file()]
    kinds = {"data": [], "refs": [], "scripts": [], "images": [], "other": []}
    for n in files:
        p = inp / n
        if not p.exists():
            continue
        ext = p.suffix.lower()
        if n in ("case.json", "capability_scope.json", "task.md"):
            continue
        if ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pdf", ".svg"):
            kinds["images"].append(p)
        elif ext in (".py", ".m", ".r", ".ipynb"):
            kinds["scripts"].append(p)
        elif ext in (".csv", ".xy", ".txt", ".dat", ".asc", ".xrdml", ".tsv", ".json", ".uxd", ".raw"):
            kinds["data" if ext != ".json" else "refs"].append(p)
        else:
            kinds["other"].append(p)
    return kinds


FIXES = [
    ("legend", "every trace is labelled from its own data column/file; legend colours are the line colours", "traces"),
    ("overlap", "automatic offsets: each trace starts above the maximum of the trace below", "overlaps"),
    ("sticks", "reference sticks recomputed as 2θ = 2·arcsin(λ/2d) at the case wavelength and drawn in one labelled row per phase", "sticks"),
    ("hkl", "hkl labels placed on the measured maximum of the stated trace next to the reference position", "annotations"),
    ("x-axis", "x-axis title set to the 2θ quantity with degree unit", "labels"),
    ("y-axis", "y-axis title set to arbitrary units; tick values hidden on the offset stack", "labels"),
    ("x range", "x range reset to cover the measured data and the strongest reflections", "labels"),
    ("resolution", "re-exported at the requested size and resolution", "raster"),
    ("normalis", "normalisation made consistent as the task states (or removed)", "traces"),
    ("altered", "raw measured values plotted unchanged", "traces"),
]


def fix_for(kind):
    for key, fix, _ in FIXES:
        if key in kind.lower():
            return fix
    return "corrected in the redrawn figure"


def status_line(kind, verify, spec):
    k = kind.lower()
    if "legend" in k or "altered" in k or "normalis" in k:
        return "; ".join(f'{t["label"]} = {t["data"]} (values identical to input: {t["plotted_equals_input"]}, scale {t["scale"]:.4g})' for t in verify.get("traces", []))
    if "overlap" in k:
        return "no trace crosses the next" if not verify.get("overlaps") else "STILL OVERLAPPING: " + "; ".join(verify["overlaps"])
    if "stick" in k:
        st = verify.get("sticks", [])
        return f'{len(st)} sticks drawn at reference 2θ, e.g. ' + ", ".join(f'{x["hkl"]} {x["two_theta"]:.2f}' for x in st[:4])
    if "hkl" in k:
        return "; ".join(f'{a["text"]} at {a.get("placed_at")} ({a.get("status")})' for a in verify.get("annotations", [])) or "no hkl labels drawn"
    if "axis" in k or "range" in k:
        return f'x: "{spec["xlabel"]}", y: "{spec["ylabel"]}", xlim {spec.get("xlim")}, y ticks hidden: {spec.get("hide_y_ticks")}'
    if "resolution" in k or "export" in k:
        return "; ".join(f'{r["file"]} {r["px"][0]}x{r["px"][1]} px, {r["dpi"]} dpi, {r["width_cm"]} cm' for r in verify.get("raster", []))
    return "see verification block"


def build_findings(auto, raster, unassigned, task_zh):
    issues = []
    for it in auto:
        if it["kind"].startswith("check passed"):
            continue
        issues.append({"issue": it["kind"], "evidence": it["evidence"], "fix": fix_for(it["kind"]), "status_after": "auto"})
    return {"_help": "Edit: keep only real problems, add task-specific ones (reviewer comments, layout, export), "
                     "write fix + status_after from verify.json. unresolved = claims that need the author.",
            "summary": "", "issues": issues,
            "unresolved": [f"unassigned peak near {p['two_theta']:.2f}° (no supplied reference reflection within tolerance)" for p in unassigned]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "check"])
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", default="/app/work/xrd")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    case = load_case(a.case)
    inp = Path(a.case).resolve().parent
    out_root = Path(a.out or case.get("output_root") or "/app/output")
    out_root.mkdir(parents=True, exist_ok=True)
    work = Path(a.work); work.mkdir(parents=True, exist_ok=True)
    os.environ["XRD_WORK"] = str(work.resolve())
    task_path = inp / Path(case.get("task_file", "task.md")).name
    task = task_path.read_text(encoding="utf-8") if task_path.exists() else ""
    zh = len(CJK.findall(task)) > 30
    kinds = classify_inputs(inp, case)

    texts = [task] + [p.read_text(encoding="utf-8", errors="replace")[:3000] for p in kinds["data"][:4] + kinds["refs"][:4]]
    lam, lam_src = find_wavelength(texts)
    series, refs = [], []
    for p in kinds["data"]:
        got = read_series(p)
        if got:
            series += got
        else:
            refs += read_refs(p, lam)
    for p in kinds["refs"]:
        refs += read_refs(p, lam)
    series_by_key = {(s["file"], s["column"]): s for s in series}

    facts_path, spec_path, find_path = work / "facts.json", work / "spec.json", work / "findings.json"
    first = not spec_path.exists()
    if first or a.cmd == "check":
        auto, probe_facts, raster = [], {}, {}
        for sc in kinds["scripts"]:
            if sc.suffix == ".py":
                pr = probe_script(sc, inp, work)
                iss, pf = analyse_probe(pr, series, refs, lam)
                notes = static_script_notes(sc.read_text(encoding="utf-8", errors="replace"))
                auto += iss
                probe_facts[sc.name] = {"facts": pf, "static_notes": notes, "error": pr.get("error")}
        for im in kinds["images"]:
            if im.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
                try:
                    raster[im.name] = raster_probe(im, refs, lam, series)
                except Exception as e:  # noqa
                    raster[im.name] = {"error": repr(e)}
                rf = raster[im.name]
                for l in ([] if kinds["scripts"] else rf.get("legend_swatches", [])):
                    tr = next((t for t in rf.get("colored_traces", []) if t["baseline_row"] == l.get("matches_trace_baseline_row")), None)
                    if not tr:
                        continue
                    ident = tr.get("identified_as")
                    if not ident:
                        continue
                    wt = tokens(l["word"])
                    own = tokens(ident)
                    other = [f'{sr["file"]}:{sr["column"]}' for sr in series if f'{sr["file"]}:{sr["column"]}' != ident and wt & tokens(f'{sr["file"]} {sr["column"]}')]
                    if wt and not (wt & own) and other:
                        auto.append({"kind": "legend-data mismatch (read from pixels)",
                                     "evidence": f'legend entry "{l["word"]}" has swatch rgb {l["swatch_rgb"]}; that colour draws the trace whose peaks identify it as {ident}'
                                                 + (f' (peaks {", ".join(tr.get("unique_peaks_seen", [])[:2])})' if tr.get("unique_peaks_seen") else "")
                                                 + f', but the word names {other[0]}'})
                for lab in ([] if kinds["scripts"] else rf.get("hkl_labels", [])):
                    if not lab["reference_positions"]:
                        auto.append({"kind": "hkl label without supplied reference (read from pixels)",
                                     "evidence": f'"{lab["text"]}" near 2θ≈{lab["two_theta_approx"]}: no reflection {lab["hkl"]} in the supplied references'})
                    elif min(abs(p - lab["two_theta_approx"]) for _, p in lab["reference_positions"]) > 1.0:
                        auto.append({"kind": "hkl label possibly misplaced (read from pixels)",
                                     "evidence": f'"{lab["text"]}" near 2θ≈{lab["two_theta_approx"]}; reference {lab["hkl"]} at {lab["reference_positions"]}'})
                if not kinds["scripts"]:
                    yt, xt = rf.get("y_title_ocr", ""), rf.get("x_title_ocr", "")
                    for it in label_checks(xt if _score(xt) >= 3 else "2θ (°)", yt if _score(yt) >= 3 else "Intensity (a.u.)", len(series) > 1):
                        it["kind"] += " (OCR of the draft)"
                        it["evidence"] += f' [OCR read y title "{yt}", x title "{xt}"]'
                        auto.append(it)
                    if rf.get("left_edge_ink"):
                        auto.append({"kind": "text clipped at the image edge (pixels)", "evidence": rf["left_edge_ink"]})
                    for row in rf.get("stick_rows", []):
                        ex = row.get("explanation")
                        if ex and ex["name"] != "correct" and ex["mad"] < 0.3:
                            auto.append({"kind": "reference sticks misplaced (read from pixels, approximate)",
                                         "evidence": f'sticks read from {im.name} at ≈{", ".join(str(q) for q in row["positions_approx"][:6])}... '
                                                     f'best match {ex["phase"]} "{ex["name"]}" (mean |Δ| {ex["mad"]:.2f}°); correct 2θ: '
                                                     f'{", ".join(f"{q:.2f}" for q in ex["correct"][:6])}...'})
                        elif ex and ex["name"] == "correct":
                            auto.append({"kind": "check passed: reference sticks (pixels)", "evidence": f'stick row at ≈{row["positions_approx"][:4]} matches {ex["phase"]} at λ={lam} Å (mean |Δ| {ex["mad"]:.2f}°)'})
        per_trace = []
        all_unassigned = []
        for s in series:
            pk = find_peaks(s["x"], s["y"])
            step = float(np.median(np.diff(s["x"])))
            rows, un = match_refs(pk, refs, max(0.25, 3 * step)) if refs else ([], pk)
            per_trace.append({"series": f'{s["file"]}:{s["column"]}', "name": s["name"], "points": len(s["x"]),
                              "x_range": [r3(np.min(s["x"])), r3(np.max(s["x"]))], "step": r3(step),
                              "y_range": [r3(np.min(s["y"])), r3(np.max(s["y"]))],
                              "strongest_peaks": sorted(pk, key=lambda p: -p["height"])[:6],
                              "reference_matches": [{k: r[k] for k in ("phase", "hkl", "two_theta", "observed", "delta")} for r in rows if r["observed"] is not None][:20],
                              "unassigned_peaks": [p["two_theta"] for p in sorted(un, key=lambda p: -p["prominence"])[:6]]})
            all_unassigned += [dict(p, series=s["name"]) for p in un if p["prominence"] > 0.02 * (np.max(s["y"]) - np.min(s["y"]))]
        facts = {"case_id": case["case_id"], "wavelength_A": lam, "wavelength_source": lam_src,
                 "inputs": {k: [p.name for p in v] for k, v in kinds.items()},
                 "series": [{"key": [s["file"], s["column"]], "name": s["name"], "comments": s["comments"][:3]} for s in series],
                 "references": refs, "trace_peaks": per_trace, "draft_script_probe": probe_facts,
                 "draft_image_probe": raster, "auto_issues": auto, "contract": case["output_contract_values"]}
        jdump(facts, facts_path)
        if a.cmd == "run":
            hints = task_hints(task)
            if hints["xlim"] is None and series:
                lo = max(float(np.min(s["x"])) for s in series); hi = min(float(np.max(s["x"])) for s in series)
                lo = math.floor(lo) if lo - math.floor(lo) < 0.1 else lo
                hi = math.ceil(hi) if math.ceil(hi) - hi < 0.1 else hi
                hints["xlim"] = [r3(lo), r3(hi)]
            jdump(default_spec(series, refs, hints, case["output_contract_values"]), spec_path)
            # keep only unassigned peaks seen as the most prominent ones
            uniq = {}
            for p in sorted(all_unassigned, key=lambda p: -p["prominence"])[:4]:
                uniq.setdefault(round(p["two_theta"], 1), p)
            jdump(build_findings(auto, raster, list(uniq.values()), zh), find_path)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["outputs"] = case["output_contract_values"]
    findings = json.loads(find_path.read_text(encoding="utf-8"))
    verify = render(spec, series_by_key, refs, case, out_root, work)
    jdump(verify, work / "verify.json")
    write_reports(case, findings, verify, spec, out_root, zh)
    missing = write_result(case, out_root, {})
    todo = sum(1 for it in findings["issues"] if it.get("status_after") == "auto")
    # ---- compact console summary (what the agent reads)
    facts = json.loads(facts_path.read_text(encoding="utf-8"))
    print(f"case {case['case_id']}  λ={facts['wavelength_A']} Å ({facts['wavelength_source']})  inputs={facts['inputs']}")
    for t in facts["trace_peaks"]:
        print(f"- trace {t['series']} ({t['points']} pts {t['x_range']}): strongest "
              + ", ".join(f"{p['two_theta']}" for p in t["strongest_peaks"][:5])
              + f"; unassigned {t['unassigned_peaks'][:4]}")
    print("AUTO-DETECTED DRAFT ISSUES:")
    for it in facts["auto_issues"]:
        print(f"  * {it['kind']}: {it['evidence']}")
    for n, r in facts["draft_image_probe"].items():
        print(f"  image {n}: OCR '{r.get('ocr_text', '')[:220]}' | y-axis title OCR '{r.get('y_title_ocr', '')[:80]}' | x-axis title OCR '{r.get('x_title_ocr', '')[:60]}'"
              + "".join(f" | stick row≈{row['positions_approx'][:6]} -> {(row.get('explanation') or {}).get('phase')}: {(row.get('explanation') or {}).get('name')}" for row in r.get("stick_rows", [])))
        for ct in r.get("colored_traces", [])[:4]:
            print(f"    coloured trace rgb={ct['rgb']} baseline_row={ct['baseline_row']} (smaller = higher) peaks≈{ct['peaks_2theta'][:6]} is={ct.get('identified_as')} (by {ct.get('identified_by')}) unique={ct.get('unique_peaks_seen')}")
        for l in r.get("legend_swatches", []):
            print(f"    legend word '{l['word']}' swatch rgb={l['swatch_rgb']} -> trace row {l.get('matches_trace_baseline_row')} which is {l.get('that_trace_is')}")
    print("RENDER CHECK:", json.dumps({k: verify.get(k) for k in ("raster", "overlaps", "text_overlaps", "text_over_sticks", "text_crosses_trace", "clipped_text", "cjk_font_ok")}, ensure_ascii=False))
    for an in verify["annotations"]:
        print(f"  annotation {an}")
    print(f"result.json written; missing contract files: {missing}; findings still on automatic wording: {todo} (review them)")
    print(f"edit {spec_path} and {find_path}, then rerun: python3 {Path(__file__).resolve()} run")


if __name__ == "__main__":
    main()
