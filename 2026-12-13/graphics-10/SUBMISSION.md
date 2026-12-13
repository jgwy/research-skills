# Good task

Production editors receive Matplotlib plots that combine vector traces, labels and sampled images. A figure that looks correct on screen can lose a run identifier at column width or contain too few native pixels for its printed size. This tool starts with a supplied figure factory and publication specification. It preserves the source data and supplies a named TIFF, PDF or EPS with verifiable measurements. Scientific redesign and recovery of missing source detail are outside its scope.

# Good work

Follow SKILL.md and run `python3 export_artwork.py REQUIREMENTS_JSON PLOT_SCRIPT OUTPUT_DIRECTORY`. The exporter obtains the original figure, applies print settings and reopens the requested artifact. The companion artwork_checks.py compares source segments to vector strokes in physical coordinates and decodes image placements in displayed orientation. This distinguishes data lines from legend handles and an actual image from a flattened page. The preflight reports targets, measurements and decisions. The result file identifies the artwork and outstanding limitations.

# Good effect

In a locally constructed instrument figure the previous export clipped the run identifier and left a 0.32 pt data stroke. The revised PDF retained the label inside the same trim, reached 0.65 pt, preserved the acquisition gap and matched all ten scientific segments. All 21,504 opaque insert pixels matched after the placement transform. The image measured 157.21 ppi at print size. Independent altered files exposed a mirrored image, an invented connecting segment and a shifted observation. A separate original example also produced a 300 dpi CMYK LZW TIFF, a PDF with embedded fonts and an EPS rendered with Ghostscript. These are local observations. Rotated or translucent inserts and unusual font encodings may require additional inspection.
