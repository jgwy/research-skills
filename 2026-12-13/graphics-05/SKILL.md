---
name: xrd-figure-audit-repair
description: "Audit and repair an existing two-panel XRD SVG, reconcile specimen legends, angular ticks, diffraction peak labels and standard-card references with data.json, and export a matching PNG and issue report."
---

# Edit the source XRD illustration

Read the work order and any element conventions in data.json. Find the folder shared by figure.svg, figure.png, data.json and tools/svg2png.py. Inspect the supplied converter's command line and the original artwork. Keep a separate output directory. Run the installed entry early.

```sh
python3 /skills/weekly-skill/fix_figure.py INPUT_PACKAGE OUTPUT_DIR
```

This writes figure.svg, figure.png, issues.json and result.json. The SVG is the original document with local property edits. Retain its viewBox, column size, groups, clipping, transforms, all experimental path vertices and line paint. Keep tick marks and reference sticks in place. A misprinted legend changes the key. A wrong peak label changes the annotation. Recheck the original specimen and reference identities before changing either.

## Check the evidence for both panels

* Inspect the SVG label text, tspan fragments, swatches and effective paint, including inline styles and inherited color. Compare them with the sample identity in data.json. Sample colors in a measured line can corroborate a keyed legend. A color alone cannot identify an unknown specimen.
* Treat each panel's angular range and tick sequence separately. Distinguish the specimen's measured peak list from the reference card. Use the supplied precision, units, hkl and offset convention. For a detail view, exactly one metadata peak inside its supplied range establishes a unique label. Multiple peaks need another identifying source. Never refit an experimental trace to recover a printed label.
* Look for missing or duplicated annotations. Review the scope of the matches even if the tool reports no unresolved assignments. `checked_bound_fields` counts matched fields. Only changes appear in `issues`. An empty match set requires inspection of the source IDs and data schema.

## Binding a different template

The patcher accepts explicit data bindings, SVG data-source pointers, semantic IDs, panel prefixes and panel group ownership. It supports keyed objects and record arrays. Where the template is different, write one complete binding array in the work directory. Include every supported field that needs review, preserving any required display prefix and suffix. Each row names a native SVG ID, a property and an actual JSON Pointer into data.json. Here are illustrative bindings.

```json
[
  {"id":"specimen-caption","field":"text","source":"/samples/0/name"},
  {"id":"colour-key","role":"legend-swatch","field":"stroke","source":"/samples/0/color"},
  {"id":"angle-label","field":"text","source":"/peaks/0/two_theta","format":"{:.2f}°"}
]
```

Use `@text:3` for an unnamed third text node in document order, counting nodes with IDs as well. Target the exact tspan for a split label. A display formatter may include a literal reference prefix. For a documented first-order Bragg conversion, bind the d spacing and give `wavelength_source` pointing to a wavelength in the same length unit. Set `x` or `y` only on text when the task authorizes a position repair and supplies the target SVG coordinates. Supply an optional `reason` when the chosen correspondence needs explanation.

```sh
python3 /skills/weekly-skill/fix_figure.py INPUT_PACKAGE OUTPUT_DIR --bindings /app/work/bindings.json
```

The explicit array replaces automatic discovery. Original SVG data-source declarations remain active. Conflicting targets stay unchanged. For a required unsupported case, copy both Python files into the work directory and adapt only the relevant binding or annotation logic. Preserve the positional entry point. A missing label needs an authoritative source, a placement rule and a native text element. Record any genuinely unresolved issue in the report.

## Deliver

Read the final four files. Check the issue ledger against actual changed properties, including the original value, corrected value, reason and exact data locator. Confirm the case identity, distinct issue count, output names and required result schema. Apply any prescribed report language or field types. Compare the new PNG against the corrected SVG and confirm its pixel dimensions and the visibility of both panels. Use the trusted supplied converter for the final export. If it fails, the tool records the available fallback and marks the result partial. Resolve missing dependencies or the converter command line and rerun from the original package when the supplied export is required.
