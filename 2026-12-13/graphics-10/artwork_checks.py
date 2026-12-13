"""Source-to-file geometry, text and sampled-image checks for Matplotlib publication graphics."""
import math
import re
import unicodedata

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import to_rgb
from matplotlib.lines import Line2D
from matplotlib.path import Path
from matplotlib.text import Text
from matplotlib.transforms import Bbox


def compact(value):
    s = unicodedata.normalize("NFKC", str(value)).replace("−", "-")
    return re.sub(r"\s+", "", s)


def displayed_text(fig):
    hidden = set()
    for ax in fig.axes:
        if not ax.get_visible():
            hidden.update(ax.findobj(Text))
        for axis in (ax.xaxis, ax.yaxis):
            if not ax.axison or not axis.get_visible():
                hidden.update(axis.findobj(Text))
                continue
            lo, hi = sorted(axis.get_view_interval())
            tol = (hi-lo) * 1e-10
            for tick in axis.get_major_ticks() + axis.get_minor_ticks():
                if not lo-tol <= tick.get_loc() <= hi+tol:
                    hidden.update((tick.label1, tick.label2))
    return [a for a in fig.findobj(Text) if a not in hidden and a.get_visible() and a.get_text().strip()]


def set_style_and_fit(fig, data_min=None, line_min=None, font_min=None, family=None,
                      native=False, preserve_vectors=False, pad_pt=4.0):
    """Fit the existing artists in the prescribed trim, keeping stored observations untouched."""
    if not hasattr(fig.canvas, "get_renderer"):
        FigureCanvasAgg(fig)
    fig.canvas.draw()
    data = {line for ax in fig.axes for line in ax.lines}
    legends = [ax.get_legend() for ax in fig.axes] + list(fig.legends)
    proxies = {line for legend in legends if legend for line in legend.get_lines()}
    styled_lines = data | proxies
    for a in fig.findobj():
        if isinstance(a, Line2D):
            minimum = max(float(line_min or 0), float(data_min or 0) if a in styled_lines else 0)
            if a.get_linewidth() > 0 and minimum:
                a.set_linewidth(max(minimum, a.get_linewidth()))
            if a in data:
                if preserve_vectors:
                    a.set_rasterized(False)
                a.get_path().should_simplify = False
        if isinstance(a, Text):
            if font_min is not None:
                a.set_fontsize(max(a.get_fontsize(), float(font_min)))
            if family:
                a.set_fontfamily(family)
    for ax in fig.axes:
        if preserve_vectors:
            ax.set_rasterization_zorder(None)
        if native:
            for image in ax.images:
                image.set_interpolation("none")
                image.set_resample(False)
                image.set_rasterized(False)
        if line_min:
            for spine in ax.spines.values():
                if spine.get_linewidth() > 0:
                    spine.set_linewidth(max(float(line_min), spine.get_linewidth()))
            for axis in (ax.xaxis, ax.yaxis):
                for tick in axis.get_major_ticks()+axis.get_minor_ticks():
                    for marker in (tick.tick1line, tick.tick2line):
                        if marker.get_markeredgewidth() > 0:
                            marker.set_markeredgewidth(max(float(line_min), marker.get_markeredgewidth()))

    # Work in display units because text remains the same physical size as the canvas changes.
    for _ in range(3):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        pad = fig.dpi * pad_pt / 72
        frame = fig.bbox.padded(-pad)
        moved = False
        for text in fig.texts:
            if not text.get_visible() or not text.get_text().strip() or text.get_transform() != fig.transFigure:
                continue
            box = text.get_window_extent(renderer)
            dx = max(frame.x0-box.x0, 0) + min(frame.x1-box.x1, 0)
            dy = max(frame.y0-box.y0, 0) + min(frame.y1-box.y1, 0)
            if max(abs(dx), abs(dy)) > .1:
                x, y = text.get_position()
                text.set_position((x+dx/fig.bbox.width, y+dy/fig.bbox.height))
                moved = True
        boxes = [ax.get_tightbbox(renderer) for ax in fig.axes if ax.get_visible()]
        boxes = [box for box in boxes if box is not None and np.isfinite(box.extents).all()]
        if boxes and not fig.get_constrained_layout():
            extent = Bbox.union(boxes)
            left = max(0, frame.x0-extent.x0) / fig.bbox.width
            bottom = max(0, frame.y0-extent.y0) / fig.bbox.height
            sx = 1-left-max(0, extent.x1-frame.x1)/fig.bbox.width
            sy = 1-bottom-max(0, extent.y1-frame.y1)/fig.bbox.height
            if .6 < min(sx, sy) < .9998:
                for ax in fig.axes:
                    x, y, w, h = ax.get_position(original=True).bounds
                    ax.set_position([left+x*sx, bottom+y*sy, w*sx, h*sy])
                moved = True
        if not moved:
            break
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    shown = displayed_text(fig)
    outside = [a.get_text() for a in shown if not all(fig.bbox.contains(*point)
               for point in a.get_window_extent(renderer).get_points())]
    return [a.get_text() for a in shown], outside


def source_strokes(fig):
    """Build one ordered sequence of finite segments per visible data line in PDF point coordinates."""
    result = []
    for ax in fig.axes:
        if not ax.get_visible():
            continue
        for line in ax.lines:
            if not line.get_visible() or not line.get_linewidth() or line.get_linestyle() in ("None", "", " "):
                continue
            if line.get_alpha() == 0:
                continue
            path = line.get_transform().transform_path(line.get_path())
            verts = path.vertices.copy()*72/fig.dpi
            verts[:, 1] = fig.get_figheight()*72 - verts[:, 1]
            if len(verts) < 2:
                continue
            finite = np.isfinite(verts).all(axis=1)
            valid = finite[1:] & finite[:-1]
            if path.codes is not None:
                valid &= path.codes[1:] == Path.LINETO
            rows = np.column_stack((verts[:-1], verts[1:]))[valid]
            if len(rows):
                result.append((to_rgb(line.get_color()), rows))
    return result


def match_strokes(fig, draws, slack=.75):
    """Keep legend handles, ticks and spines out of the scientific stroke minimum."""
    expected = source_strokes(fig)
    candidates = []
    for obj in draws:
        if obj.get("color") is None or obj.get("width") is None:
            continue
        segments = [[a.x, a.y, b.x, b.y] for item, *pts in obj["items"] if item == "l"
                    for a, b in [pts[:2]]]
        if segments:
            candidates.append((obj["color"], np.asarray(segments), obj["width"]))
    matched, widths = [], []
    for index, (color, wanted) in enumerate(expected):
        error = None
        best = None
        for i, (observed, points, width) in enumerate(candidates):
            if points.shape != wanted.shape or len(observed) != 3 or np.max(np.abs(np.subtract(color, observed))) > .025:
                continue
            deviation = float(np.abs(wanted-points).max())
            if error is None or deviation < error:
                error, best = deviation, i
        ok = best is not None and error <= slack
        if ok:
            widths.append(candidates.pop(best)[2])
        matched.append(dict(line=index+1, segments=len(wanted), matched=ok, worst_coordinate_error_pt=error))
    return matched, min(widths) if widths and len(widths) == len(expected) else None


def axis_image(artist):
    """Orient source pixel rows in displayed order, independently of PDF stream encoding."""
    raw = np.asarray(artist.to_rgba(artist.get_array(), bytes=True))
    left, right, bottom, top = artist.get_extent()
    if artist.origin == "lower":
        top, bottom = bottom, top
    position = artist.get_transform().transform([[left, top], [right, bottom]])
    if position[0, 0] > position[1, 0]:
        raw = raw[:, ::-1]
    if position[0, 1] < position[1, 1]:
        raw = raw[::-1]
    return raw


def decoded_image(doc, info):
    """Use the placement matrix as well as the native decoded stream. A reversed stream may paint upright."""
    import fitz
    a, b, c, d, _, _ = info["transform"]
    if not info.get("xref") or abs(b) > .001 or abs(c) > .001:
        return None
    pm = fitz.Pixmap(doc, info["xref"])
    if pm.colorspace is None:
        return None
    if pm.colorspace.n != 3:
        pm = fitz.Pixmap(fitz.csRGB, pm)
    rgb = np.frombuffer(pm.samples, np.uint8).reshape(pm.height, pm.width, pm.n)[:, :, :3]
    if a < 0:
        rgb = rgb[:, ::-1]
    if d < 0:
        rgb = rgb[::-1]
    return rgb


def image_measurements(fig, page, doc):
    source = [im for ax in fig.axes if ax.get_visible() for im in ax.images if im.get_visible()]
    info = page.get_image_info(xrefs=True)
    # The placement, rather than a PDF object number, determines which source image is being inspected.
    detail = []
    for im in source:
        original = axis_image(im)
        h, w = original.shape[:2]
        bbox = im.get_window_extent()
        center = ((bbox.x0+bbox.x1)*36/fig.dpi, page.rect.height-(bbox.y0+bbox.y1)*36/fig.dpi)
        def distance(row):
            left, top, right, bottom = row["bbox"]
            return math.hypot((left+right)/2-center[0], (top+bottom)/2-center[1])
        record = dict(source_width_px=w, source_height_px=h, width_px=None, height_px=None,
                      effective_ppi=None, native=False, placement_verified=False, pixel_match=None)
        detail.append(record)
        if not info:
            continue
        item = min(info, key=distance)
        info.remove(item)
        a, b, c, d, _, _ = item["transform"]
        pw, ph = math.hypot(a,b), math.hypot(c,d)
        if not pw or not ph:
            continue
        xres = item["width"]*72/pw
        yres = item["height"]*72/ph
        placement_ok = (distance(item) < 1.5 and page.rect.contains(item["bbox"]) and
                        abs(pw-bbox.width*72/fig.dpi) < 1.5 and abs(ph-bbox.height*72/fig.dpi) < 1.5)
        record.update(width_px=item["width"], height_px=item["height"], native=(w,h)==(item["width"], item["height"]),
                      effective_ppi=min(xres, yres), ppi_xy=[xres, yres], placement_verified=bool(placement_ok),
                      placement_pt=list(item["bbox"]))
        actual = decoded_image(doc, item)
        if actual is None or actual.shape[:2] != original.shape[:2]:
            continue
        # Only compare visible pixels. For transparent media report alpha separately.
        opaque = original[:, :, 3] == 255
        if not np.any(opaque):
            continue
        error = np.abs(actual[opaque].astype(np.int16)-original[:, :, :3][opaque])
        record["max_channel_error"] = int(error.max())
        record["pixel_match"] = bool(record["max_channel_error"] <= 1)
        record["opaque_pixels_compared"] = int(opaque.sum())
    return detail


def measure_page(doc, fig, labels, strict_fonts=False):
    import fitz
    page = doc[0]
    full = page.get_text("text", clip=fitz.INFINITE_RECT())
    selectable = compact(page.get_text("text"))
    miss = [s for s in labels if compact(s) not in selectable]
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    spans = [sp for block in page.get_text("dict", flags=flags, clip=fitz.INFINITE_RECT())["blocks"]
             for line in block.get("lines", []) for sp in line.get("spans", []) if sp["text"].strip()]
    inner = page.rect + (1, 1, -1, -1)
    outside = [s["text"] for s in spans if not inner.contains(s["bbox"])]
    drawings = page.get_drawings()
    matches, minimum = match_strokes(fig, drawings)
    fonts = page.get_fonts(full=True)
    font_rows = []
    for f in fonts:
        data = doc.extract_font(f[0]) if f[0] > 0 else None
        embedded = bool(data and data[-1])
        eligible = f[2] in ("TrueType", "Type0", "CIDFontType0", "CIDFontType2")
        font_rows.append(dict(name=f[3], kind=f[2], embedded=embedded, truetype_or_cid=eligible))
    ok = all(f["embedded"] and (not strict_fonts or f["truetype_or_cid"]) for f in font_rows)
    return dict(labels_missing=miss, labels_outside=outside, selectable=bool(selectable) and not miss and "�" not in full,
                label_clearance=not outside and not miss, font_records=font_rows, embedded=bool(fonts) and ok,
                font_min=min((s["size"] for s in spans), default=None), data_strokes=matches, data_min=minimum,
                inserts=image_measurements(fig, page, doc))
