# Make a fluorescence figure

    python3 make_figure.py INPUT_DIR OUTPUT_DIR

Keep make_figure.py and scripts/microfig.py together. The output directory may be outside the input tree. Source image and metadata paths in the plan are relative to INPUT_DIR. Each sample entry supplies a unique id and TIFF file. Optionally supply metadata to select an explicit JSON or OME XML file. Otherwise the reader checks the embedded OME ImageDescription, then a same-stem .json or .xml sidecar. PhysicalSizeX/Y and their units are decoded separately. The following example illustrates common JSON sidecar keys.

    {"pixel_size":{"x":0.4,"y":0.4,"unit":"um"},
     "bit_depth":12, "channels":[{"name":"Marker-A","page":1},{"name":"Marker-B","page":0}]}

This short example illustrates the interface with arbitrary numbers. If page is omitted for a two-dimensional channel stack, list the channels in acquisition plane order. TIFF BitsPerSample is recorded separately from sidecar bit_depth or OME SignificantBits. Keep the recorded physical spacing separate from print DPI. For embedded OME, physical spacing defaults to micrometres only in the absence of its OME unit attribute. A JSON spacing value requires a named unit unless it is supplied as pixel_size_um.

For example, a minimal figure.json can use the following structure.

    {"samples":[{"id":"Field I","file":"scan-i.tif"},{"id":"Field II","file":"scan-ii.tif"}],
     "channels":{"Marker-A":{"color":"cyan","window":[0,2048]},
                 "Marker-B":{"color":"magenta"}},
     "columns":["Marker-A","Marker-B","Merge"],
     "scalebar":{"length":3,"unit":"um","columns":["Merge"]},
     "width_cm":15}

The arbitrary example assumes local TIFFs and matching metadata. Channel windows are absolute measured intensities. An omitted window uses each input plane once to calculate the channel's shared 0.5th and 99.9th percentiles. The same mapping is applied in each corresponding single-channel and merge panel. Color is taken from the plan, then OME metadata, then a fixed display palette. List the case's actual display colors when specified. merge_channels optionally selects and orders the channels contributing to the merge. Listed channels missing from one specimen produce a marked missing panel; remaining channels still contribute to that specimen's merge. The bar is specified by scalebar.um or length and unit; scale_bar_um is a shorthand. Set t and z to zero-based plane indices for samples with multiple time points or depths. ome_image selects a single OME Image by ID or Name.

The renderer embeds image panels as bitmaps and writes SVG text and PNG-scale-bar geometry as editable elements. figure_info.json records source dimensions, bit depth, plane IDs, calibration source, display windows, full bounds, displayed size, and bar lengths derived and remeasured from the rendered pixels. result.json links the outputs and their verification status. Input arrays remain native precision until display mapping. Multi-file OME series, registration between different fields, synthetic image reconstruction and cell counting are outside this workflow. If a figure wraps text or its chosen scale bar exceeds a panel, adjust the physical figure width or approved placement, retaining the specified physical bar length.

## Mapping a second acquisition

An entry may use `name` in place of `id` and `metadata` may declare embedded OME XML or name a local file. An explicit embedded declaration requires an actual OME description in the TIFF. A same-stem JSON file can use `physical_pixel_size` or `pixel_size` with x, y and a unit, and zero-based `page_index`, `ifd` or `page` in each channel. An out-of-bounds page, repeated channel, ambiguous plane or unavailable distance requires correction in the source mapping.

Put ordered sample IDs in `layout.rows` and ordered output names in `layout.columns`, or supply top-level rows and columns. For channel limits use `window` or `display_range` with a lower and upper bound. The bar accepts `length_um` or the original length-and-unit fields. Set `columns` to the list of output column names requiring a scale. A destination described as the merge column only is also supported. For precise placement specify `corner` as lower-right, lower-left, upper-right or upper-left.

Use the saved `row_order`, `column_order`, `scale_bar_columns` and each bar's `length_source_px` to review the montage. For a horizontal bar, physical length divided by horizontal pixel spacing gives the native length. Multiply that by the displayed width divided by the native width and round once to a whole output pixel. The rendered PNG is then measured independently. The source TIFF remains unchanged.

For a different figure configuration schema, see the adapter procedure in SKILL.md. Supply a case-specific figure_plan.json beside a working copy of the scripts; it replaces the layout only and references the original source material. Do not distribute a plan from one study as the default for another.
