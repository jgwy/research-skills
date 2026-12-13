#!/usr/bin/env python3
"""Render a calibrated fluorescence montage from a case directory."""
import argparse
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image
from scripts.microfig import render

OUTPUTS = {"png": "figure.png", "svg": "figure.svg", "pdf": "figure.pdf"}
UNITS = {"nm": .001, "nanometer": .001, "nanometre": .001, "um": 1, "micron": 1,
         "micrometer": 1, "micrometre": 1, "mm": 1000, "millimeter": 1000,
         "millimetre": 1000, "m": 1e6}
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#F0E442", "#56B4E9"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def um(value, unit):
    key = str(unit).strip().lower().replace("μ", "u").replace("µ", "u").rstrip("s")
    if key not in UNITS:
        raise ValueError(f"Unknown specimen distance unit {unit!r}")
    converted = float(value) * UNITS[key]
    if not math.isfinite(converted) or converted <= 0:
        raise ValueError(f"Invalid specimen distance {value!r}")
    return converted


def file_in(root, name):
    p = (root / name).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise ValueError(f"Missing input file within the case: {name}")
    return p


def parse_channels(values):
    """Preserve acquisition order; explicit page indices take precedence."""
    if isinstance(values, dict):
        values = [dict(v, name=k) if isinstance(v, dict) else {"name": k, "color": v}
                  for k, v in values.items()]
    out = []
    for value in values or []:
        item = {"name": value} if isinstance(value, str) else dict(value)
        item["name"] = str(item.get("name", item.get("id", "")))
        if not item["name"] or any(c["name"] == item["name"] for c in out):
            raise ValueError("Supply unique acquisition channel names")
        if "page" not in item:
            for key in ("page_index", "ifd"):
                if key in item:
                    item["page"] = int(item[key])
                    break
        if "window" not in item and "display_range" in item:
            item["window"] = item["display_range"]
        if "window" in item:
            bounds = item["window"]
            if isinstance(bounds, dict):
                bounds = [bounds["min"], bounds["max"]]
            if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
                raise ValueError(f"Provide two display bounds for {item['name']}")
            a, b = map(float, bounds)
            if not (math.isfinite(a) and math.isfinite(b) and a < b):
                raise ValueError(f"Invalid display window for {item['name']}")
            item["window"] = [a, b]
        out.append(item)
    return out


def ome_metadata(xml, sample, path):
    tree = ET.fromstring(xml)
    images = tree.findall("{*}Image")
    if sample.get("ome_image"):
        images = [im for im in images if sample["ome_image"] in (im.get("ID"), im.get("Name"))]
    if len(images) != 1:
        raise ValueError("Select one OME Image by ID or Name using ome_image")
    pix = images[0].find("{*}Pixels")
    a = pix.attrib
    axes = a["DimensionOrder"][2:]
    size = {k: int(a["Size" + k]) for k in axes}
    coord = {}
    for k in ("T", "Z"):
        if size[k] > 1 and k.lower() not in sample:
            raise ValueError(f"Multiple {k} planes: set {k.lower()} for {path.name}")
        coord[k] = int(sample.get(k.lower(), 0))
        if not 0 <= coord[k] < size[k]:
            raise ValueError(f"Selected {k} index is outside {path.name}")
    def index(coords):
        stride, i = 1, 0
        for axis in axes:
            i += coords[axis] * stride
            stride *= size[axis]
        return i
    chunks = pix.findall("{*}TiffData")
    pages = {}
    for part in chunks:
        uuid = part.find("{*}UUID")
        if uuid is not None and uuid.get("FileName") and Path(uuid.get("FileName")).name != path.name:
            raise ValueError("Multi-file OME stacks require an explicit local plane mapping")
        start = index({k: int(part.get("First" + k, 0)) for k in axes})
        offset = int(part.get("IFD", 0))
        count = int(part.get("PlaneCount", 1 if "IFD" in part.attrib else math.prod(size.values())))
        for delta in range(count):
            pages[start + delta] = offset + delta
    channels = []
    for n, ch in enumerate(pix.findall("{*}Channel")):
        if int(ch.get("SamplesPerPixel", "1")) != 1:
            raise ValueError("Expected one monochrome sample per channel")
        plane = index(dict(coord, C=n))
        item = {"name": ch.get("Name") or ch.get("ID"), "page": pages[plane] if chunks else plane}
        if ch.get("Color") is not None:
            rgba = int(ch.get("Color")) & 0xffffffff
            item["color"] = f"#{rgba >> 8:06x}"
        channels.append(item)
    if len(channels) != size["C"]:
        raise ValueError("OME channel list does not match SizeC")
    return {"pitch_x_um": um(a["PhysicalSizeX"], a.get("PhysicalSizeXUnit", "um")),
            "pitch_y_um": um(a["PhysicalSizeY"], a.get("PhysicalSizeYUnit", "um")) if a.get("PhysicalSizeY") else None,
            "channels": channels, "declared_bits": a.get("SignificantBits"), "axes": a["DimensionOrder"]}


def inspect_stack(root, sample):
    path = file_in(root, sample["file"])
    with Image.open(path) as im:
        shape, count = im.size, im.n_frames
        bits = im.tag_v2.get(258)
        if isinstance(bits, (list, tuple)):
            bits = bits[0]
        xml = im.tag_v2.get(270, "")
    source = sample.get("metadata")
    if isinstance(source, dict):
        source = source.get("file") or source.get("path") or source.get("source") or source.get("type")
    embedded = re.sub(r"[^a-z0-9]", "", str(source).lower()) in {
        "embedded", "embeddedome", "embeddedomexml", "ome", "omexml", "imagedescription", "tiffimagedescription"
    } and not (root / str(source)).is_file()
    if embedded and not ("<OME" in str(xml) or ":OME" in str(xml)):
        raise ValueError(f"{path.name}: the declared embedded OME description is absent")
    side = file_in(root, source) if source and not embedded else None
    if not side and not ("<OME" in str(xml) or ":OME" in str(xml)):
        side = next((p for p in (path.with_suffix(".json"), path.with_suffix(".xml"),
                                  path.with_suffix("").with_suffix(".json")) if p.is_file()), None)
    if side and side.suffix.lower() == ".json":
        m = read(side)
        channels = parse_channels(m.get("channels") or m.get("channel_order"))
        if any("page" not in ch for ch in channels) and len(channels) != count:
            raise ValueError(f"{side.name}: supply an explicit page per channel in a higher-dimensional stack")
        for n, ch in enumerate(channels):
            ch["page"] = int(ch.get("page", n))
        spacing = m.get("pixel_size", m.get("physical_pixel_size", {}))
        if not isinstance(spacing,dict):
            spacing={"x":spacing,"y":spacing}
        unit = spacing.get("unit", m.get("pixel_size_unit",m.get("unit")))
        x = spacing.get("x", m.get("PhysicalSizeX", m.get("pixel_size_x")))
        y = spacing.get("y", m.get("PhysicalSizeY", m.get("pixel_size_y")))
        px = um(m["pixel_size_um"], "um") if "pixel_size_um" in m else um(x, m.get("PhysicalSizeXUnit",unit))
        metadata = {"pitch_x_um":px, "pitch_y_um":um(y,m.get("PhysicalSizeYUnit",unit)) if y is not None else None,
                    "channels":channels,"declared_bits":m.get("bit_depth")}
    else:
        metadata = ome_metadata(side.read_text() if side else xml, sample, path)
    if not metadata["channels"]:
        raise ValueError(f"{path.name}: channel names required")
    if len({ch["name"] for ch in metadata["channels"]}) != len(metadata["channels"]):
        raise ValueError(f"{path.name}: channel names must identify unique grayscale planes")
    if len({ch["page"] for ch in metadata["channels"]}) != len(metadata["channels"]):
        raise ValueError(f"{path.name}: multiple channels point to the same grayscale plane")
    for ch in metadata["channels"]:
        if not 0 <= ch["page"] < count:
            raise ValueError(f"{path.name}: missing page for {ch['name']}")
    return dict(metadata, file=str(path.relative_to(root)), source=str(side.relative_to(root)) if side else "embedded OME-XML",
                width_px=shape[0], height_px=shape[1], stored_bits=bits, plane_count=count)


def bar_spec(raw, columns):
    """Translate a physical length and panel selection without changing the display order."""
    bar = {"um": raw} if isinstance(raw, (int, float)) else dict(raw)
    if "um" in bar or "length_um" in bar:
        bar["um"] = um(bar.get("um", bar.get("length_um")), "um")
    else:
        bar["um"] = um(bar["length"], bar["unit"])
    target = bar.get("columns", bar.get("panels", columns))
    if isinstance(target, str):
        label = re.sub(r"[_-]+", " ", target.casefold()).strip()
        if label in {"all", "all panels", "each", "each panel", "every panel"}:
            target = columns
        else:
            label = re.sub(r"\b(columns?|panels?|only)\b", "", label).strip()
            target = ["Merge" if label == "merged" else label]
    names = {str(c).strip().casefold(): c for c in columns}
    if not isinstance(target, list) or any(str(c).strip().casefold() not in names for c in target):
        raise ValueError("Give the scale bar's destination columns as a list of displayed column names")
    selected = [names[str(c).strip().casefold()] for c in target]
    if "corner" not in bar:
        pos = str(bar.get("location", bar.get("position", ""))).casefold()
        if pos:
            bar["corner"] = ("upper" if "upper" in pos or "top" in pos else "lower") + (
                "-left" if "left" in pos else "-right")
    return bar, selected


def create_plan(root, cfg):
    samples = cfg.get("samples")
    if not samples:
        raise ValueError("figure.json needs a samples array with id and file for each stack")
    samples = [({"id":Path(s).stem, "file":s} if isinstance(s,str) else s.copy()) for s in samples]
    for s in samples:
        s["file"] = s.get("file") or s.get("tiff") or s.get("path")
        s["id"] = s.get("id") or s.get("name") or Path(s["file"]).stem
    layout = cfg.get("layout") if isinstance(cfg.get("layout"), dict) else {}
    order = cfg.get("rows", layout.get("rows"))
    if isinstance(order, list):
        lookup = {s["id"]: s for s in samples}
        if len(order) != len(samples) or set(order) != set(lookup):
            raise ValueError("Layout rows must list every sample ID exactly once")
        samples = [lookup[item] for item in order]
    stacks = [inspect_stack(root,s) for s in samples]
    display = parse_channels(cfg.get("channels"))
    names = list(dict.fromkeys(ch["name"] for m in stacks for ch in m["channels"]))
    if not display:
        display = [{"name": n} for n in names]
    conf = {}
    for idx,ch in enumerate(display):
        n = ch["name"]
        if n not in names:
            raise ValueError(f"No input channel named {n}")
        cols = {c["color"] for m in stacks for c in m["channels"] if c["name"] == n and "color" in c and isinstance(c["color"],str)}
        if len(cols)>1 and not ch.get("color"):
            raise ValueError(f"Conflicting colors for {n}; specify display color in figure.json")
        config = dict(ch)
        config["color"] = ch.get("color") or next(iter(cols), PALETTE[idx % len(PALETTE)])
        conf[n] = config
    columns = cfg.get("columns", layout.get("columns", list(conf) + ["Merge"]))
    if not isinstance(columns, list) or not columns or len(set(columns)) != len(columns):
        raise ValueError("Supply a nonempty list of distinct display columns")
    bar = cfg.get("scalebar", cfg.get("scale_bar",cfg.get("scale_bar_um")))
    if not bar:
        raise ValueError("Specify the requested scale bar as scale_bar_um or scalebar.um")
    bar, bar_cols = bar_spec(bar, columns)
    panels = []
    for row,(s,m) in enumerate(zip(samples,stacks)):
        page = {ch["name"]:ch["page"] for ch in m["channels"]}
        for col, title in enumerate(columns):
            keys = cfg.get("merge_channels",list(conf)) if title.lower()=="merge" else [title]
            absent = [k for k in keys if k not in page or k not in conf]
            if any(k not in conf for k in keys):
                raise ValueError(f"Column {title!r} requests a channel not declared for display")
            layers = [{"file":m["file"],"channel":k,"page":page[k],"color":conf[k]["color"]}
                      for k in keys if k in page]
            if not layers:
                panels.append({"id":f"p{row+1}_{col+1}","row":row,"col":col,
                               "missing":", ".join(absent),"sample":s['id']})
                continue
            panel = {"id":f"p{row+1}_{col+1}","row":row,"col":col,"layers":layers,"pitch_um":m["pitch_x_um"],
                     "pitch_y_um":m["pitch_y_um"] or m["pitch_x_um"],"pitch_source":m["source"],
                     "note":f"{s['id']} / {title}"}
            if absent:
                panel["note"] += "; unavailable acquisition channels: " + ", ".join(absent)
            if title in bar_cols: panel["scalebar"] = bar
            panels.append(panel)
    info = {s['id']:m for s,m in zip(samples,stacks)}
    if len(info)!=len(samples):raise ValueError("Sample IDs must be unique")
    return {"dpi":300,"width_cm":cfg.get("width_cm",layout.get("width_cm",18)), "grid":{"rows":len(samples),"cols":len(columns)},
            "row_titles":[s["id"] for s in samples],"col_titles":columns,"channels":conf,"panels":panels,
            "panel_letters":cfg.get("panel_letters",False),"native_aspect":True,
            "record_extra":{"samples":info,"row_order":[s["id"] for s in samples],"column_order":columns,"scale_bar_columns":bar_cols,"field_of_view":"Full native image bounds; square display pixels; native width/height ratio preserved."}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir",type=Path);parser.add_argument("output_dir",type=Path)
    args=parser.parse_args()
    root=args.input_dir.resolve(); output=args.output_dir.resolve()
    cfg=read(root/"figure.json")
    # A case-specific adapter may sit beside a working copy of this script.
    # It contains normalized settings only; the acquired TIFFs stay under input_dir.
    adapter = Path(__file__).resolve().with_name("figure_plan.json")
    if adapter.exists():
        cfg = read(adapter)
    plan=create_plan(root,cfg)
    plan.update(input_dir=str(root),output_dir=str(output),outputs=OUTPUTS,record="figure_info.json",
                result_extra={"artifacts":dict(OUTPUTS,info="figure_info.json")})
    render(plan)
    info=read(output/"figure_info.json")
    result=read(output/"result.json")
    case = read(root/"case.json") if (root/"case.json").exists() else {}
    result["case_id"] = case.get("case_id", cfg.get("case_id", root.name))
    for key, name in dict(OUTPUTS, info="figure_info.json").items():
        result["figure_" + key] = name
    result["status"] = "partial" if info["verification"]["problems"] else "complete"
    (output/"result.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")

if __name__=="__main__":
    main()
