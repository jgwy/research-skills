---
name: figure-local-revision-with-version-protection
description: "Use for local image-model editing and successive approval rounds on a scientific figure. Identify the named parent, alter only the intended object, preserve previously approved regions, and deliver before/after images and a source-grounded change record."
---

# Local scientific figure revisions

Read the actual work order and its version tree. List the parent, target object, approved regions and required files for each round. A reference image may supply an object’s appearance while a different image supplies the current canvas. Only the explicitly designated parent carries its branch's approved edits.

## Locate and produce the requested changes

1. Inspect the parent and relevant references. Where an image viewer is available, use it. The included `scripts/probe.py info IMAGE`, `diff OLD CURRENT`, `find IMAGE TEXT` and `box IMAGE L T R B` can localize an object, a historical version difference or an existing annotation. Coordinate boxes use the parent canvas, left/top inclusive, right/bottom exclusive. Keep the target mask local, including enough authorized background for a shape or material edit.
2. Invoke the actual image-editing model available to this run on that parent. Supply the mask and replacement/reference art if supported. State the requested object, material, color, shape or replacement, view and lighting. Preserve the source and unaltered tool return in separate files. Record the real tool/request or attachment reference. If access fails, record that outcome and deliver any genuinely finished work.
3. Check the object and the new edges against the request before accepting pixels. A poor replacement needs a revised model edit. A full-frame return at higher or lower resolution can be sampled back onto the parent canvas when unchanged, widely separated landmarks prove registration. A crop, new viewpoint or changed aspect cannot be accepted as a same-frame edit.
4. Write the round JSON in the workspace. Paths inside it are relative to its file:

```json
{"parent_version":"v2","version":"v3","parent_file":"v2.png","returned_file":"model-return.png","edit_mask":"target.png","request":"Replace the selected object using the supplied reference.","edit_provenance":{"tool":"<actual tool>","reference":"<actual return>"},"registration_landmarks":[[20,30,65,50],[320,210,370,245]],"locks":[{"name":"approved annotation","box":[80,60,155,95],"reference_file":"v2.png"}]}
```

Run `python3 /skills/weekly-skill/scripts/accept_edit.py round.json /app/output/figure.png /app/output/acceptance.json /app/output/before-after.png`. Black in the mask is protected, white is editable and gray blends the returned pixels. Named locks always override the target mask. If available, use an independently retained earlier approved frame as a lock reference. Give every round a new saved filename.

5. For changed resolution, choose at least two textured, fixed patches outside the target on separated parts of the figure. The helper checks original aspect, resamples onto the parent and measures local correlation and residual displacement. A failed or shifted landmark requires another aligned return. At unchanged resolution, landmarks are optional when the images already share the same frame. The accepted output always inherits all off-mask pixels from the parent, including its transparency. Record any lock overlap and visually assess whether the allowed remainder suffices.
6. In a later round add `parent_audit` pointing to the earlier acceptance JSON or the earlier `revision_report.json` next to that version's saved image. The helper checks the named version and actual parent pixels. A task may branch back to an older approved version; use its own audit and its locks.

## Restore exact historical components

When the work order requires an object to match an approved source exactly, use the bundled tools to identify and preserve those source pixels. They also support inspection, exact overlays and verification alongside the image-model workflow. The `quick.py` and `revise.py` interfaces are preserved.

- Restore the original box from an authorized reference using `python3 /skills/weekly-skill/scripts/quick.py restore --base PARENT --from REFERENCE --target "object label" --box L T R B --case /input/case.json --out /app/output`. Omit the box to search differing regions by target label. The tool reports any other differing regions that remain protected.
- For a precisely specified correction to an existing label use `quick.py text --base PARENT --edit "OLD=>NEW@left" --case /input/case.json --out /app/output`. Inspect OCR, glyphs, clipping and the recorded before/after result.
- For exact copy, text, patch and restore operations across a branching history, `revise.py PLAN.json OUTPUT_DIR` takes named sources, per-version parents, operation boxes/masks, locks and a comparison specification. Capture its JSON output next to the saved versions to use as `parent_audit`. Its command help is documented at the top of the included file. Keep these pixel operations distinguishable from the actual model call in the change record.

## Deliver the case

Provide the real edited figure, requested intermediate versions, comparison and concise record under the case's filenames. For file-based contracts, `scripts/finish.py CASE.json OUTPUT_DIR AUDIT.json [AUDIT2.json ...] --field figure=figure.png --field comparison=before-after.png --field changes=changes.md --changes changes.md --status complete --review "observed target result and remaining limits"` writes a case-linked result.json and change note. Use the case's own keys, verify each returned file exists and add any required non-file fields to the result. Use partial when a requested edit or its interpretation is unresolved.

Python, Pillow and NumPy are required. OCR in the probe uses Tesseract when available. Scientific observations must come from the supplied data or visible figure. Editing should preserve the meaning and avoid inventing scientific evidence.
