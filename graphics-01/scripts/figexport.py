"""Export an SVG to PDF / PNG / TIFF / EPS and run journal-style checks on the exported files.

Primary path: PyMuPDF (opens SVG, converts to a PDF with embedded fonts, rasterises at a given dpi).
Fallbacks, tried in order and logged: rsvg-convert, cairosvg, inkscape, LibreOffice (soffice), ImageMagick.
Every function returns plain dicts so the caller can put them straight into result.json.
"""
import os
import re
import shutil
import struct
import subprocess
import zlib


def _run(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as ex:  # missing binary, timeout
        return 127, str(ex)


def _fitz():
    try:
        import pymupdf as fitz  # noqa
        return fitz
    except Exception:
        try:
            import fitz  # noqa
            return fitz
        except Exception:
            return None


def svg_to_pdf(svg, pdf, log):
    fz = _fitz()
    if fz:
        try:
            d = fz.open(svg)
            data = d.convert_to_pdf()
            open(pdf, "wb").write(data)
            log.append("pdf: PyMuPDF svg->pdf")
            return True
        except Exception as ex:
            log.append(f"pdf: PyMuPDF failed ({ex})")
    for cmd, name in ((["rsvg-convert", "-f", "pdf", "-o", pdf, svg], "rsvg-convert"),
                      (["inkscape", svg, "--export-type=pdf", f"--export-filename={pdf}"], "inkscape")):
        if shutil.which(cmd[0]) and _run(cmd)[0] == 0 and os.path.exists(pdf):
            log.append(f"pdf: {name}")
            return True
    try:
        import cairosvg  # noqa
        cairosvg.svg2pdf(url=svg, write_to=pdf)
        log.append("pdf: cairosvg")
        return True
    except Exception:
        pass
    if shutil.which("soffice"):
        out = os.path.dirname(pdf)
        rc, _ = _run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", out, svg], timeout=55)
        cand = os.path.join(out, os.path.splitext(os.path.basename(svg))[0] + ".pdf")
        if rc == 0 and os.path.exists(cand):
            if cand != pdf:
                shutil.move(cand, pdf)
            log.append("pdf: LibreOffice (check layout: soffice may rescale)")
            return True
    log.append("pdf: FAILED, no converter worked")
    return False


def _png_set_dpi(path, dpi):
    """Insert/replace the pHYs chunk so viewers and journals read the intended dpi."""
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return
    ppm = int(round(dpi / 0.0254))
    phys = struct.pack(">IIB", ppm, ppm, 1)
    chunk = struct.pack(">I", 9) + b"pHYs" + phys + struct.pack(">I", zlib.crc32(b"pHYs" + phys) & 0xFFFFFFFF)
    out, i = [data[:8]], 8
    inserted = False
    while i < len(data):
        ln = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8]
        blk = data[i:i + 12 + ln]
        i += 12 + ln
        if typ == b"pHYs":
            continue
        out.append(blk)
        if typ == b"IHDR" and not inserted:
            out.append(chunk)
            inserted = True
    open(path, "wb").write(b"".join(out))


def pdf_to_png(pdf, png, dpi, log):
    fz = _fitz()
    if fz:
        try:
            d = fz.open(pdf)
            pix = d[0].get_pixmap(dpi=dpi, alpha=False)
            pix.save(png)
            _png_set_dpi(png, dpi)
            log.append(f"png: PyMuPDF raster at {dpi} dpi")
            return True
        except Exception as ex:
            log.append(f"png: PyMuPDF failed ({ex})")
    if shutil.which("pdftoppm"):
        base = png[:-4]
        rc, _ = _run(["pdftoppm", "-png", "-r", str(dpi), "-singlefile", pdf, base])
        if rc == 0 and os.path.exists(png):
            _png_set_dpi(png, dpi)
            log.append(f"png: pdftoppm at {dpi} dpi")
            return True
    if shutil.which("gs"):
        rc, _ = _run(["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=png16m", f"-r{dpi}",
                      "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4", f"-sOutputFile={png}", pdf])
        if rc == 0 and os.path.exists(png):
            log.append(f"png: ghostscript at {dpi} dpi")
            return True
    log.append("png: FAILED")
    return False


def png_to_tiff(png, tif, dpi, log):
    try:
        from PIL import Image
        im = Image.open(png).convert("RGB")
        im.save(tif, compression="tiff_lzw", dpi=(dpi, dpi))
        log.append("tiff: PIL LZW RGB")
        return True
    except Exception as ex:
        if shutil.which("convert"):
            rc, _ = _run(["convert", png, "-density", str(dpi), "-compress", "lzw", tif])
            if rc == 0:
                log.append("tiff: ImageMagick")
                return True
        log.append(f"tiff: skipped ({ex})")
        return False


def pdf_to_eps(pdf, eps, log):
    for cmd, name in ((["pdftops", "-eps", pdf, eps], "pdftops"),
                      (["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=eps2write", f"-sOutputFile={eps}", pdf], "gs eps2write")):
        if shutil.which(cmd[0]):
            rc, _ = _run(cmd)
            if rc == 0 and os.path.exists(eps) and os.path.getsize(eps) > 0:
                log.append(f"eps: {name}")
                return True
    log.append("eps: skipped (no pdftops/gs)")
    return False


# ----------------------------------------------------------------------------------------------- checks

def pdf_checks(pdf, labels):
    """Page size, embedded fonts, selectable text containing the labels."""
    out = {"file": os.path.basename(pdf)}
    fz = _fitz()
    text = ""
    if fz:
        try:
            d = fz.open(pdf)
            r = d[0].rect
            out["page_mm"] = [round(r.width / 72 * 25.4, 1), round(r.height / 72 * 25.4, 1)]
            text = d[0].get_text()
            fonts = d[0].get_fonts(full=True)
            out["fonts"] = sorted({f[3] for f in fonts})
        except Exception as ex:
            out["error"] = str(ex)
    if not text and shutil.which("pdftotext"):
        rc, t = _run(["pdftotext", pdf, "-"])
        text = t if rc == 0 else ""
    if shutil.which("pdffonts"):
        rc, t = _run(["pdffonts", pdf])
        rows = [l for l in t.splitlines()[2:] if l.strip()]
        emb = []
        for l in rows:
            m = re.search(r"\s(yes|no)\s+(yes|no)\s+(yes|no)\s+\d+\s+\d+\s*$", l)
            if m:
                emb.append(m.group(1) == "yes")
        out["fonts_embedded"] = bool(emb) and all(emb)
        out["pdffonts_rows"] = len(rows)
    else:
        out["fonts_embedded"] = None
    norm = lambda s: re.sub(r"[\s\-‐‑–—]+", "", s).lower()
    nt = norm(text)
    missing = [l for l in labels if l and norm(l) not in nt]
    out["selectable_text"] = bool(text.strip())
    out["labels_found_in_pdf_text"] = f"{len(labels) - len(missing)}/{len(labels)}"
    out["labels_missing_in_pdf_text"] = missing[:20]
    return out


def png_checks(png, want_dpi, width_mm):
    out = {"file": os.path.basename(png)}
    try:
        from PIL import Image
        im = Image.open(png)
        out["pixels"] = list(im.size)
        out["mode"] = im.mode
        dpi = im.info.get("dpi")
        out["dpi_meta"] = [round(float(x)) for x in dpi] if dpi else None
        g = im.convert("L")
        w, h = g.size
        sm = g.resize((max(1, w // 4), max(1, h // 4)))
        px = list(sm.getdata())
        ink = sum(1 for p in px if p < 245)
        out["ink_fraction"] = round(ink / max(len(px), 1), 4)
        bbox = g.point(lambda p: 255 if p < 245 else 0).getbbox()
        out["ink_bbox_px"] = list(bbox) if bbox else None
        if bbox:
            out["margin_px"] = [bbox[0], bbox[1], w - bbox[2], h - bbox[3]]
        rgb = im.convert("RGB").resize((max(1, w // 8), max(1, h // 8)))
        out["distinct_colors_sampled"] = len(set(rgb.getdata()))
        out["effective_dpi"] = round(w / (width_mm / 25.4)) if width_mm else None
        out["blank"] = out["ink_fraction"] < 0.002
    except Exception as ex:
        # stdlib fallback: read IHDR only
        try:
            data = open(png, "rb").read(32)
            w, h = struct.unpack(">II", data[16:24])
            out["pixels"] = [w, h]
            out["effective_dpi"] = round(w / (width_mm / 25.4)) if width_mm else None
            out["note"] = f"PIL unavailable ({ex}); pixel statistics skipped"
        except Exception as ex2:
            out["error"] = str(ex2)
    out["dpi_ok"] = bool(out.get("effective_dpi") and out["effective_dpi"] >= want_dpi * 0.98)
    return out


def export_all(svg, outdir, stem, dpi, formats, labels, width_mm):
    """Export and check. Returns dict with files, log, checks."""
    log, files = [], {"svg": os.path.basename(svg)}
    pdf = os.path.join(outdir, stem + ".pdf")
    png = os.path.join(outdir, stem + ".png")
    ok_pdf = svg_to_pdf(svg, pdf, log)
    res = {"log": log, "files": files, "checks": {}}
    if ok_pdf:
        files["pdf"] = os.path.basename(pdf)
        res["checks"]["pdf"] = pdf_checks(pdf, labels)
        if pdf_to_png(pdf, png, dpi, log):
            files["png"] = os.path.basename(png)
            res["checks"]["png"] = png_checks(png, dpi, width_mm)
            if "tiff" in formats or "tif" in formats:
                tif = os.path.join(outdir, stem + ".tiff")
                if png_to_tiff(png, tif, dpi, log):
                    files["tiff"] = os.path.basename(tif)
        if "eps" in formats:
            eps = os.path.join(outdir, stem + ".eps")
            if pdf_to_eps(pdf, eps, log):
                files["eps"] = os.path.basename(eps)
    else:
        # last resort: matplotlib cannot read SVG; record the failure honestly
        res["checks"]["pdf"] = {"error": "no SVG->PDF converter available"}
    return res
