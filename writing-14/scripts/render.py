#!/usr/bin/env python3
"""Rendering helpers for finish.py: Gantt chart (SVG/PNG), PDF/PNG previews in a detached worker, and the mapping of
the output_contract keys onto result.json values.

Internal use:  python3 render.py --preview-worker <draft_sha>   (spawned by finish.py; renders previews off the clock)
"""
import glob
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUTPUT_DIR, RP_DIR, read_json, write_json, write_text  # noqa: E402

LABELS = {"zh": {"ms": "里程碑"}, "en": {"ms": "Milestones"}}


def to_int(v, default=None):
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        m = re.search(r"\d+(\.\d+)?", str(v or ""))
        return int(round(float(m.group(0)))) if m else default


def gantt_svg(plan, period, path, lab):
    wps = plan.get("work_packages") or []
    mss = plan.get("milestones") or []
    cp = set(plan.get("_critical_chain") or [])
    cw, rh, left, top = 34, 26, 210, 40
    width = left + cw * period + 20
    height = top + rh * (len(wps) + 1) + 30
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" font-family="Noto Sans CJK SC, SimHei, Arial, sans-serif" font-size="12">' % (width, height),
           '<rect width="100%" height="100%" fill="white"/>']
    for m in range(1, period + 1):
        x = left + (m - 1) * cw
        out.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s" stroke="#ddd"/>' % (x, top - 20, cw, rh * (len(wps) + 1) + 20, "#fafafa" if m % 2 else "white"))
        out.append('<text x="%d" y="%d" text-anchor="middle">M%d</text>' % (x + cw / 2, top - 6, m))
    for i, w in enumerate(wps):
        y = top + i * rh
        s, e = to_int(w.get("start_month"), 1), to_int(w.get("end_month"), 1)
        title = ("%s %s" % (w.get("id", ""), w.get("title", "")))[:26]
        out.append('<text x="6" y="%d">%s</text>' % (y + 17, _x(title)))
        color = "#c0392b" if w.get("id") in cp else "#2e86c1"
        out.append('<rect x="%d" y="%d" width="%d" height="%d" rx="3" fill="%s" opacity="0.85"/>' % (left + (s - 1) * cw + 2, y + 5, max(1, e - s + 1) * cw - 4, rh - 10, color))
    y = top + len(wps) * rh
    for m in mss:
        mo = to_int(m.get("month"))
        if mo:
            x = left + (mo - 0.5) * cw
            out.append('<polygon points="%d,%d %d,%d %d,%d %d,%d" fill="#f39c12"/>' % (x, y + 4, x + 7, y + 12, x, y + 20, x - 7, y + 12))
            out.append('<text x="%d" y="%d" text-anchor="middle" font-size="10">%s</text>' % (x, y + 32, _x(m.get("id", ""))))
    out.append('<text x="6" y="%d">%s</text>' % (y + 17, _x(lab["ms"])))
    out.append("</svg>")
    write_text(path, "\n".join(out))


def _x(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def find_cjk_font():
    try:
        from matplotlib import font_manager
    except Exception:  # noqa: BLE001
        return None
    names = ["Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "SimHei",
             "Microsoft YaHei", "PingFang SC", "Heiti SC", "STHeiti", "Arial Unicode MS", "Droid Sans Fallback", "AR PL UMing CN"]
    avail = {f.name: f.fname for f in font_manager.fontManager.ttflist}
    for n in names:
        if n in avail and os.path.exists(avail[n]):
            return avail[n]
    if shutil.which("fc-list"):
        try:
            out = subprocess.run(["fc-list", ":lang=zh", "file"], capture_output=True, timeout=20).stdout.decode("utf-8", "replace")
            for line in out.splitlines():
                p = line.split(":")[0].strip()
                if p and os.path.exists(p):
                    return p
        except Exception:  # noqa: BLE001
            pass
    return None


def gantt_png(plan, period, path, lab, lang):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
    except Exception as e:  # noqa: BLE001
        return "matplotlib unavailable (%s); gantt.svg only" % e
    font = find_cjk_font() if lang == "zh" else None
    fp = font_manager.FontProperties(fname=font) if font else None
    use_titles = (lang != "zh") or bool(font)
    wps = plan.get("work_packages") or []
    cp = set(plan.get("_critical_chain") or [])
    fig, ax = plt.subplots(figsize=(min(16, 4 + 0.45 * period), 1.2 + 0.45 * (len(wps) + 1)), dpi=110)
    labels = []
    for i, w in enumerate(wps):
        s, e = to_int(w.get("start_month"), 1), to_int(w.get("end_month"), 1)
        ax.barh(i, max(1, e - s + 1), left=s - 0.5, height=0.55, color="#c0392b" if w.get("id") in cp else "#2e86c1", alpha=0.9)
        t = "%s %s" % (w.get("id", ""), w.get("title", "")) if use_titles else str(w.get("id", ""))
        labels.append(t[:28])
    yms = len(wps)
    for m in plan.get("milestones") or []:
        mo = to_int(m.get("month"))
        if mo:
            ax.plot(mo, yms, marker="D", color="#f39c12", markersize=8)
            ax.annotate(str(m.get("id", "")), (mo, yms), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8)
    labels.append(lab["ms"] if use_titles else "Milestones")
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontproperties=fp, fontsize=8)
    ax.invert_yaxis()
    ax.set_xticks(range(1, period + 1))
    ax.set_xticklabels(["M%d" % m for m in range(1, period + 1)], fontsize=7)
    ax.set_xlim(0.5, period + 0.5)
    ax.grid(axis="x", alpha=0.3)
    ax.set_title("Gantt (red = critical path)", fontsize=9)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return None if use_titles else "no CJK font found; PNG labels show ids only (titles are in the table and SVG)"


def cjk_family():
    if not shutil.which("fc-list"):
        return None
    try:
        out = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True, timeout=20).stdout.decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return None
    fams = [ln.split(",")[0].strip() for ln in out.splitlines() if ln.strip()]
    for pref in ("Noto Serif CJK SC", "Noto Sans CJK SC", "Source Han Serif SC", "Source Han Sans SC", "WenQuanYi Zen Hei",
                 "WenQuanYi Micro Hei", "AR PL UMing CN", "Songti SC", "Heiti SC", "STSong"):
        if pref in fams:
            return pref
    return fams[0] if fams else None


def find_soffice():
    for n in ("soffice", "libreoffice"):
        p = shutil.which(n)
        if p:
            return p
    for p in glob.glob("/usr/lib/libreoffice/program/soffice") + glob.glob("/opt/libreoffice*/program/soffice") + \
            glob.glob("/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        if os.path.exists(p):
            return p
    return None


def elapsed_since_prep():
    p = os.path.join(RP_DIR, "started_at")
    try:
        return time.time() - float(open(p).read().strip())
    except Exception:  # noqa: BLE001
        return None


def spawn_preview_worker(docx_path, md_path, plan_hash):
    """Copy the rendered files to a private dir and render PDF/PNG there in a detached process, so builds never
    wait on LibreOffice and a newer build cannot be overwritten by an older preview."""
    tmp = os.path.join(RP_DIR, "preview_" + plan_hash)
    try:
        os.makedirs(tmp, exist_ok=True)
        shutil.copy(docx_path, os.path.join(tmp, "proposal.docx"))
        shutil.copy(md_path, os.path.join(tmp, "proposal.md"))
        for f in glob.glob(os.path.join(OUTPUT_DIR, "gantt.*")):
            shutil.copy(f, tmp)
        pidf = os.path.join(RP_DIR, "preview.pid")
        try:
            os.kill(int(open(pidf).read().strip()), 15)
        except Exception:  # noqa: BLE001
            pass
        logf = open(os.path.join(tmp, "worker.log"), "w")
        pr = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--preview-worker", plan_hash], stdout=logf, stderr=logf,
                              stdin=subprocess.DEVNULL, start_new_session=True, env=dict(os.environ))
        write_text(pidf, str(pr.pid))
    except Exception as e:  # noqa: BLE001
        print("note: preview worker not started: %s" % str(e)[:200])


def preview_worker(plan_hash):
    tmp = os.path.join(RP_DIR, "preview_" + plan_hash)
    try:
        made, pnotes = render_previews(os.path.join(tmp, "proposal.docx"), os.path.join(tmp, "proposal.md"), tmp)
    except Exception as e:  # noqa: BLE001
        made, pnotes = [], ["preview rendering failed: %s" % str(e)[:200]]
    rp = os.path.join(OUTPUT_DIR, "result.json")
    res = read_json(rp, {}) or {}
    if ((res.get("checks") or {}).get("plan_sha")) != plan_hash:
        return 0  # a newer build exists; its own worker will place its previews
    for old in glob.glob(os.path.join(OUTPUT_DIR, "proposal_preview-*.png")):
        os.remove(old)
    placed = []
    for f in made:
        dst = os.path.join(OUTPUT_DIR, os.path.basename(f))
        shutil.copy(f, dst)
        placed.append(dst)
    res = read_json(rp, {}) or {}
    if ((res.get("checks") or {}).get("plan_sha")) != plan_hash:
        return 0
    for v in res.values():
        if isinstance(v, dict) and "editable_files" in v:
            v["previews"] = placed
            v.setdefault("files", {}).update({os.path.basename(p): p for p in placed})
    unc = res.get("uncertainty")
    if isinstance(unc, dict):
        unc["render_notes"] = [n for n in unc.get("render_notes") or [] if "background" not in n] + pnotes
    write_json(rp + ".tmp", res)
    os.replace(rp + ".tmp", rp)
    return 0


def render_previews(docx_path, md_path, out_dir=None):
    out_dir = out_dir or OUTPUT_DIR
    notes, made = [], []
    pdf = os.path.join(out_dir, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
    so = find_soffice()
    if so:
        try:
            env = dict(os.environ, HOME=os.environ.get("HOME") or "/tmp")
            subprocess.run([so, "--headless", "--norestore", "--convert-to", "pdf", "--outdir", out_dir, docx_path],
                           capture_output=True, timeout=40, env=env)
        except Exception as e:  # noqa: BLE001
            notes.append("LibreOffice conversion failed: %s" % e)
    if not os.path.exists(pdf) and shutil.which("pandoc"):
        for eng in ("xelatex", "lualatex"):
            if shutil.which(eng):
                try:
                    cmd = ["pandoc", md_path, "-o", pdf, "--pdf-engine=%s" % eng, "--resource-path", OUTPUT_DIR,
                           "-V", "geometry:margin=2cm"]
                    fam = cjk_family()
                    if fam:
                        cmd += ["-V", "CJKmainfont=%s" % fam]
                    subprocess.run(cmd, capture_output=True, timeout=40)
                except Exception as e:  # noqa: BLE001
                    notes.append("pandoc %s failed: %s" % (eng, e))
                if os.path.exists(pdf):
                    notes.append("PDF rendered from Markdown with pandoc/%s (LibreOffice unavailable)" % eng)
                    break
    if os.path.exists(pdf):
        made.append(pdf)
        if shutil.which("pdftoppm"):
            for old in glob.glob(os.path.join(out_dir, "proposal_preview-*.png")):
                os.remove(old)
            try:
                subprocess.run(["pdftoppm", "-png", "-r", "70", "-f", "1", "-l", "3", pdf,
                                os.path.join(out_dir, "proposal_preview")], capture_output=True, timeout=120)
            except Exception as e:  # noqa: BLE001
                notes.append("pdftoppm failed: %s" % e)
            made += sorted(glob.glob(os.path.join(out_dir, "proposal_preview-*.png")))
        try:
            out = subprocess.run(["pdfinfo", pdf], capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
            m = re.search(r"Pages:\s+(\d+)", out)
            if m:
                notes.append("PDF preview pages: %s" % m.group(1))
        except Exception:  # noqa: BLE001
            pass
    else:
        notes.append("No PDF preview: neither LibreOffice nor pandoc+xelatex produced one. Editable files are still complete.")
    return made, notes


def contract_value(key, desc, ctx):
    k = key.lower()
    if k == "case_id":
        return ctx["case_id"]
    if "deliverable" in k or k in ("result", "draft", "output", "proposal", "manuscript"):
        return ctx["deliverable"]
    if "preserved" in k or "facts" in k:
        return ctx["preserved_facts"]
    if "evidence" in k or "claims" in k or "source" in k or "citation" in k:
        return ctx["evidence_map"]
    if "change" in k or "log" in k or "revision" in k:
        return ctx["change_log"]
    if k == "status":
        opts = [o.strip() for o in str(desc or "").split("|") if o.strip()]
        if len(opts) >= 2:  # the contract defines an enum: map onto it
            if ctx["status"] == "complete":
                return next((o for o in opts if o.lower() in ("answered", "complete", "completed", "done", "success", "ok")), opts[0])
            return next((o for o in opts if "partial" in o.lower()), opts[-1])
        return ctx["status"]
    if "uncertaint" in k or "gap" in k or "confirm" in k or "limit" in k:
        return ctx["uncertainty"]
    return {"note": "mapped to the closest deliverable component", "contract_description": desc, "deliverable": ctx["deliverable"]["files"]}


if __name__ == "__main__":
    if "--preview-worker" in sys.argv:
        sys.exit(preview_worker(sys.argv[sys.argv.index("--preview-worker") + 1]))
