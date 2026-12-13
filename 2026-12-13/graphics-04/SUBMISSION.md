# Scientific figure label repair

## Good task

A figure may contain several near-identical labels while the work order changes one measurement, a minus sign, or a particular panel's language. A single wrong digit can change the scientific meaning even when the rest of the label looks identical. The workflow targets identified inscriptions on an existing raster, using the replacement text and approved terminology supplied by the researcher. It keeps diagram geometry, nearby arrows and original transparency under explicit spatial protection.

## Good work

SKILL.md guides the runtime agent through reading the original figure, choosing the requested language, invoking an available image editor on the reference image and a localized mask, then composing the returned background with exact scientific text. model_edit.py prepares the mask and prompt, reads the actual editing tool's returned raster and discards changes outside the authorized footprint. It fits glyph runs from the specified fonts, records the new label's bounds and reports whether readback was possible. g04.py supplies OCR location, local editing and an independent verification routine. README.md documents plan coordinates, protected regions and the runnable interface.

## Good effect

An offline optical-timing case exercised the post-editor composition path using a deliberately imperfect local clean-plate fixture. The result retained a Latin decimal correction and a bilingual label with a true minus sign and micro unit. The returned fixture contained 69,000 changed pixels outside the allowed regions; none survived composition. OCR read back the corrected English decimal exactly. The local installation lacked Chinese OCR data, so the bilingual record reports the checked font coverage and leaves pixel readback unresolved. In a separate wrong-digit example, the previous verifier accepted the wrong reading at 0.95 similarity. The revised checker flagged the mismatched value and all 2,200 altered pixels outside the authorized box.


A separate live image-edit exercise removed two inscriptions from an original optical timing diagram. The editor returned an enlarged clean plate. The one-step composition tool registered it against four separated landmarks, kept the original protected arrow and restored the approved labels at the source resolution. After scale alignment 252,335 pixels outside the allowed area differed on the proposal and zero differed on the composed output. Independent English OCR read the corrected time. The bilingual wording, minus sign and micro-unit were retained in the glyph plan; automatic mixed-language OCR disagreed and the result was marked for visual review. The exercise used the available image editor separately from the contest runner.
