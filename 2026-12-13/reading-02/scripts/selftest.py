#!/usr/bin/env python3
"""Synthetic known-truth benchmark for fig_analyze.py (a reusable question set + scoring sheet).

Usage: python3 selftest.py --out DIR [--quick]
Draws charts with matplotlib from known data, runs the reader, and scores it:
  scale_ok      linear/log10 decision correct for every calibrated axis
  range_err     max |visible range end - truth| / axis span (log axes in decades)
  series_err    median |digitised y - true y| / y span at the sampled x positions (per series, matched by legend
                label when possible, else by nearest curve)
  legend_ok     fraction of legend labels matched to the right colour
  peak_err      |x of highest point - true peak x| in data units (x-only spectrum)
  dual_ok       right axis detected and calibrated (dual-axis chart)
  bars_found    bars matched to their category label; bar_value_err_max / error_bar_halfwidth_err_max as / y span
  points_read   line+marker points read at labelled x ticks; point_err_max as / y span
Prints one row per chart and writes DIR/selftest_report.json. Requires matplotlib (only for drawing the test set).
"""
import argparse, json, os, subprocess, sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def draw(out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cases = []
    x = np.linspace(0, 10, 200)

    def save(fig, name, truth):
        p = os.path.join(out, name + ".png"); fig.savefig(p, dpi=150); plt.close(fig)
        cases.append({"name": name, "png": p, "truth": truth})

    # 1 linear, two coloured series with legend
    fig, ax = plt.subplots(figsize=(6, 4))
    y1, y2 = 2 + 0.5 * x, 8 * np.exp(-x / 4)
    ax.plot(x, y1, color="tab:blue", label="growth"); ax.plot(x, y2, color="tab:red", label="decay")
    ax.set_xlabel("Time (h)"); ax.set_ylabel("Signal (mV)"); ax.legend(); ax.set_xlim(0, 10); ax.set_ylim(0, 10)
    save(fig, "linear_two_series", {"x": ("linear", 0, 10), "y": ("linear", 0, 10), "series": {"growth": (x, y1), "decay": (x, y2)},
                                    "units": {"x": "h", "y": "mV"}})
    # 2 log y
    fig, ax = plt.subplots(figsize=(6, 4))
    y = 10 ** (0.4 * x - 1)
    ax.semilogy(x, y, color="tab:green", label="flux"); ax.set_xlim(0, 10); ax.set_ylim(0.1, 1000)
    ax.set_xlabel("Depth (m)"); ax.set_ylabel("Flux (counts)"); ax.legend()
    save(fig, "log_y", {"x": ("linear", 0, 10), "y": ("log10", 0.1, 1000), "series": {"flux": (x, y)}})
    # 3 log-log
    fig, ax = plt.subplots(figsize=(6, 4))
    xe = np.logspace(1, 3, 200); ye = 5e3 * xe ** -1.5
    ax.loglog(xe, ye, color="tab:purple", label="power law"); ax.set_xlim(10, 1000); ax.set_ylim(0.1, 100)
    ax.set_xlabel("Frequency (Hz)"); ax.set_ylabel("Amplitude (um)"); ax.legend()
    save(fig, "log_log", {"x": ("log10", 10, 1000), "y": ("log10", 0.1, 100), "series": {"power law": (xe, ye)}})
    # 4 dual axis
    fig, ax = plt.subplots(figsize=(6, 4)); ax2 = ax.twinx()
    ax.plot(x, 20 + 3 * x, color="tab:blue", label="temperature"); ax2.plot(x, 0.5 + 0.05 * x, color="tab:orange", label="pressure")
    ax.set_ylim(20, 50); ax2.set_ylim(0.4, 1.1); ax.set_xlim(0, 10)
    ax.set_xlabel("Time (s)"); ax.set_ylabel("T (°C)"); ax2.set_ylabel("P (MPa)")
    save(fig, "dual_axis", {"x": ("linear", 0, 10), "y": ("linear", 20, 50), "y2": ("linear", 0.4, 1.1),
                            "series": {"temperature": (x, 20 + 3 * x)}})
    # 5 x-only spectrum (no y axis), one peak and one trough near 466
    fig, ax = plt.subplots(figsize=(6, 3))
    b = np.linspace(400, 560, 600); d = -(b - 466) * np.exp(-((b - 466) / 5.0) ** 2)
    ax.plot(b, d, color="tab:red"); ax.set_xlim(400, 560); ax.set_yticks([]); ax.spines[["left", "right", "top"]].set_visible(False)
    ax.set_xlabel("Raman shift (cm-1)")
    peak_x = b[np.argmax(d)]
    save(fig, "x_only_spectrum", {"x": ("linear", 400, 560), "peak_x": float(peak_x), "trough_x": float(b[np.argmin(d)])})
    # 6 bar chart on a truncated axis with error bars (category labels under the bars)
    fig, ax = plt.subplots(figsize=(5, 4))
    bv, be = [3.40, 2.85, 3.10], [0.12, 0.20, 0.08]
    ax.bar(["Alpha", "Beta", "Gamma"], bv, yerr=be, capsize=6, color=["tab:olive", "tab:cyan", "tab:pink"], edgecolor="black")
    ax.set_ylim(2.5, 3.7); ax.set_ylabel("Yield (g)")
    save(fig, "bars_truncated", {"y": ("linear", 2.5, 3.7), "bars": {"Alpha": (bv[0], be[0]), "Beta": (bv[1], be[1]), "Gamma": (bv[2], be[2])}})
    # 7 line + marker series sampled at integer x (data points sit on labelled ticks)
    fig, ax = plt.subplots(figsize=(6, 4))
    xp = np.arange(0, 6); ya, yb = np.array([0, 4.1, 6.0, 7.2, 7.9, 8.3]), np.array([0, 2.6, 4.4, 5.5, 6.6, 7.1])
    ax.plot(xp, ya, "s-", color="tab:orange", label="site A"); ax.plot(xp, yb, "o-", color="tab:blue", label="site B")
    ax.set_xlim(0, 5); ax.set_ylim(0, 10); ax.set_xlabel("Load (kN)"); ax.set_ylabel("Strain (%)"); ax.legend(loc="lower right")
    save(fig, "line_markers", {"x": ("linear", 0, 5), "y": ("linear", 0, 10), "points": {"site A": (xp, ya), "site B": (xp, yb)}})
    # 8 photo-like texture (no axes): smooth noise image
    rng = np.random.default_rng(0)
    img = rng.normal(size=(60, 80)).cumsum(0).cumsum(1); img = (img - img.min()) / (img.max() - img.min())
    fig = plt.figure(figsize=(6, 4)); plt.imshow(img, cmap="copper"); plt.axis("off")
    save(fig, "photo_like", {"no_axes": True})
    return cases


def score(case, fa):
    t, r = case["truth"], {"chart": case["name"]}
    panels = fa.get("panels", [])
    if t.get("no_axes"):
        r["verdict_ok"] = not fa.get("quantitative_fields_applicable")
        return r
    if not panels:
        r["error"] = "no panel detected"; return r
    p = max(panels, key=lambda p: (p["frame_px"]["x1"] - p["frame_px"]["x0"]) * (p["frame_px"]["y1"] - p["frame_px"]["y0"]))
    scale_ok, range_err = [], []
    for ax in ("x", "y", "y2"):
        if ax not in t:
            continue
        a = p["axes"].get(ax, {})
        cal = a.get("calibration")
        if not cal:
            scale_ok.append(False); continue
        scale_ok.append(cal["scale"] == t[ax][0])
        lo, hi = a["visible_range"]
        if t[ax][0] == "log10":
            span = np.log10(t[ax][2]) - np.log10(t[ax][1])
            err = max(abs(np.log10(max(lo, 1e-12)) - np.log10(t[ax][1])), abs(np.log10(max(hi, 1e-12)) - np.log10(t[ax][2]))) / span
        else:
            span = t[ax][2] - t[ax][1]
            err = max(abs(lo - t[ax][1]), abs(hi - t[ax][2])) / span
        range_err.append(err)
    r["scale_ok"] = all(scale_ok) if scale_ok else None
    r["range_err_max"] = round(float(max(range_err)), 4) if range_err else None
    if "y2" in t:
        r["dual_ok"] = bool(p["axes"].get("y2", {}).get("calibration"))
    if "series" in t:
        errs, leg_ok = [], []
        logy = t["y"][0] == "log10"
        for name, (tx, ty) in t["series"].items():
            best = None
            for s in p.get("series", []):
                f = os.path.join(case["outdir"], s["csv"])
                rows = np.genfromtxt(f, delimiter=",", names=True)
                if "x" not in rows.dtype.names or "y" not in rows.dtype.names:
                    continue
                ty_i = np.interp(rows["x"], tx, ty)
                if logy:
                    e = np.median(np.abs(np.log10(np.maximum(rows["y"], 1e-12)) - np.log10(ty_i))) / (np.log10(t["y"][2]) - np.log10(t["y"][1]))
                else:
                    e = np.median(np.abs(rows["y"] - ty_i)) / (t["y"][2] - t["y"][1])
                labelled = name in (s.get("legend_label_by_colour") or [])
                key = (not labelled, e)
                if best is None or key < best[0]:
                    best = (key, e, labelled)
            if best:
                errs.append(best[1]); leg_ok.append(best[2])
        r["series_err_median"] = round(float(np.median(errs)), 4) if errs else None
        r["legend_ok"] = f"{sum(leg_ok)}/{len(t['series'])}"
    if "bars" in t:
        got = {(b.get("category_label_ocr") or ""): b for b in p.get("bars", [])}
        ve, ee, found = [], [], 0
        for name, (v, e) in t["bars"].items():
            b = got.get(name)
            if not b:
                continue
            found += 1
            ve.append(abs(b["value_at_top"] - v) / (t["y"][2] - t["y"][1]))
            eb = b.get("error_bar") or {}
            if eb.get("upper_end") is not None:
                ee.append(abs((eb["upper_end"] - eb["lower_end"]) / 2 - e) / (t["y"][2] - t["y"][1]))
        r["bars_found"] = f"{found}/{len(t['bars'])}"
        r["bar_value_err_max"] = round(float(max(ve)), 4) if ve else None
        r["error_bar_halfwidth_err_max"] = round(float(max(ee)), 4) if ee else None
        r["base_flagged_nonzero"] = all(abs(b.get("value_at_base", 0)) > 0.02 for b in p.get("bars", []))
    if "points" in t:
        errs, hit, leg = [], 0, 0
        norm = lambda z: "".join(ch for ch in z.lower() if ch.isalnum())
        span = t["y"][2] - t["y"][1]
        for name, (tx, ty) in t["points"].items():
            best = None  # series matched by legend label (OCR-tolerant), else the series closest to the truth
            for s in p.get("series", []):
                rd = {round(float(q["x"]), 1): q["y"] for q in s.get("y_at_x_tick_labels", []) if isinstance(q["x"], (int, float))}
                e = [abs(rd[round(float(xv), 1)] - yv) / span for xv, yv in zip(tx, ty) if round(float(xv), 1) in rd]
                labelled = any(norm(name) in norm(l) for l in (s.get("legend_label_by_colour") or []))
                key = (not labelled, float(np.median(e)) if e else 9)
                if e and (best is None or key < best[0]):
                    best = (key, e, labelled)
            if best:
                hit += len(best[1]); errs += best[1]; leg += best[2]
        r["points_read"] = f"{hit}/{sum(len(v[0]) for v in t['points'].values())}"
        r["point_err_max"] = round(float(max(errs)), 4) if errs else None
        r["legend_ok"] = f"{leg}/{len(t['points'])}"
    if "peak_x" in t:
        cs = [c for c in p.get("colour_summary", []) if "x_at_top" in c]
        if cs:
            c = max(cs, key=lambda c: c["pixels"])
            r["peak_x_err"] = round(abs(c["x_at_top"] - t["peak_x"]), 3); r["trough_x_err"] = round(abs(c["x_at_bottom"] - t["trough_x"]), 3)
    return r


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    rows = []
    for c in draw(a.out):
        c["outdir"] = os.path.join(a.out, c["name"])
        subprocess.run([sys.executable, os.path.join(HERE, "fig_analyze.py"), c["png"], "--out", c["outdir"]], capture_output=True, timeout=60)
        fa = json.load(open(os.path.join(c["outdir"], "figure_analysis.json")))
        rows.append(score(c, fa))
        print(json.dumps(rows[-1]))
    json.dump(rows, open(os.path.join(a.out, "selftest_report.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
