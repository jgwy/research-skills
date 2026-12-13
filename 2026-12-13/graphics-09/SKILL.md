---
name: curve-image-data-recovery
description: "Digitize a scientific chart into the required CSV, editable SVG and result record. Covers line traces, vertical sticks, log and relative axes, and visible gaps or occlusions."
---

# Recover a chart

For a case with one source raster and its associated chart JSON, the command below discovers both by their content and the work order. Make it the first action after loading the skill:

```sh
python3 -B /skills/weekly-skill/digitize.py --case-dir /input --out /app/output
```

The equivalent public interface, suitable for explicit file selection, is:

```sh
python3 -B /skills/weekly-skill/digitize.py IMAGE META OUTPUT
```

The receipt gives the plotted physical value at the image top and bottom, matched printed y tick positions, and the observed foot used for each stick series. Image-space y increases downwards. The labels in the source decide the physical direction. The last stdout line is the delivery receipt. **COMPLETE means the next action is the final answer.** Return the three paths from the receipt, plus the brief gap note if the requester needs it. The files are ready to use. Their measured point counts, editable labels, numerical tick positions, source-ink crossings and observed missing intervals are already recorded in result.json.

**REVIEW** identifies a specific outstanding field, missing series or calibration issue. Resolve only the identified item. For an extra output-contract field, use the existing result and its evidence. When the source warrants a calibration or mask adjustment, prepare a small metadata patch in the working directory and rerun the same command with `--overrides PATCH.json`. Top-level fields in the patch replace the corresponding metadata fields. A disputed or ambiguous trace can be reported as partial with its location.

## Data conventions

- Coordinates refer to the source raster at its original resolution. A supplied box has left, top, right, bottom pixel coordinates. Without a box the tool searches the panel and intersecting axes. Tick values alone can be matched to major marks or pale grid lines; the outermost labeled ticks need not equal plot bounds. Explicit pixel/value anchors and range endpoints are supported. Independently printed numeric labels override an inconsistent log-axis orientation when the glyphs and marks provide a well-spaced fit; result.json records the observed pairs and residual. Vertical sticks with a shared endpoint and varied lengths supply direct evidence of their baseline. Reversed axes can use `direction: reversed`. Height fractions use the full physical panel. Logarithmic scales use positive values.
- An axis can use `x_axis` / `y_axis` or `axes.x` / `axes.y`, horizontal/vertical descriptors or nested chart metadata. Data series may be a list or a legend registry with display name, ink and geometry. Repeated aligned color keys beside neutral text are removed from the sampled data. Optional unit and label text are carried into editable SVG elements. Each tick also retains its numeric value, display string and location in the evidence record.
- Each series supplies name, color and mark type. The CSV contains one row per visible line sample or independently observed stick tip. Baseline values and pixel exclusion rectangles are optional. The SVG uses distinct native groups and keeps every unobserved interval open by default. Only for a work order explicitly requesting estimated display connectors, set `display_interpolation: mark_occluded`. Such connectors are dashed, labeled as estimates in the vector document and excluded from the CSV.
- The gap record separates observed foreground ink, declared masks, contrasting overlay patches, uncovered interruptions and unresolved shorter gaps. Source notes are retained. A fully covered region can conceal a stick or curve; its value cannot be measured from this raster. Ambiguous shared ink, missing tick references or unreadable metadata may need additional source material.
- Standard dependencies are Python 3, NumPy and Pillow. Optional English Tesseract reads an available raster title or tick text. A supplied title takes priority. The command detects its own writes, rereads the native SVG text and structure, and checks the result fields before issuing the receipt.

For figures with a legend inside the plot, verify the legend keys reported in the receipt. Horizontal line specimens and vertical stick specimens may share an aligned text column. The detector looks for neutral glyphs beside the marks and a second aligned entry of another color. It retains vertical observations on the shared baseline, including short ones. A plotted annotation, an unlabeled swatch or a single-series legend may require explicit exclusion boxes. Retain the input order if the legend cannot establish a comparable data group. Do not filter a real peak solely because of its height.
